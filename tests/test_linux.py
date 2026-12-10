"""Tests of what differs on Linux: the folders signalbox writes in, where it looks for a
program, how it reads the current directories of processes, and what the prerequisites
advise and setup offers there. Each test says which system it behaves as; macOS is the
system every other test behaves as."""

import os
from pathlib import Path

from signalbox import doctor, names, screens
from signalbox.atoms import tools
from signalbox.host import Host
from signalbox.ui.widgets import ENTER
from tests import repos
from tests.test_linking import Linking


class Folders(repos.Scratch):
    """On Linux the folders follow the XDG base directories; on macOS they stay in ~/Library."""

    def folders(self, environ):
        turn, turn_lock = names.screen_turn(environ)
        return {
            "config": names.config_file(environ),
            "sessions": names.sessions_dir(environ),
            "turn": turn,
            "turn lock": turn_lock,
            "logs": names.log_root(environ),
            "lane log": names.lane_log("shop", environ),
            "cache": names.cache_root(environ),
            "merge": names.default_merge_worktree("shop", environ),
        }

    def test_on_linux_they_default_to_the_xdg_folders_of_the_home(self):
        self.on("linux")
        home = Path.home()
        self.assertEqual(
            self.folders({}),
            {
                "config": home / ".config" / "signalbox" / "config.toml",
                "sessions": home / ".config" / "signalbox" / "sessions",
                "turn": home / ".config" / "signalbox" / "screen-turn.json",
                "turn lock": home / ".config" / "signalbox" / "screen-turn.lock",
                "logs": home / ".local" / "state" / "signalbox",
                "lane log": home / ".local" / "state" / "signalbox" / "shop" / "lane.jsonl",
                "cache": home / ".cache" / "signalbox",
                "merge": home / ".cache" / "signalbox" / "shop" / "merge.noindex",
            },
        )

    def test_on_linux_the_xdg_variables_move_them_when_they_name_an_absolute_folder(self):
        self.on("linux")
        moved = {"XDG_CONFIG_HOME": "/x/config", "XDG_STATE_HOME": "/x/state", "XDG_CACHE_HOME": "/x/cache"}
        found = self.folders(moved)
        self.assertEqual(found["config"], Path("/x/config/signalbox/config.toml"))
        self.assertEqual(found["sessions"], Path("/x/config/signalbox/sessions"))
        self.assertEqual(found["logs"], Path("/x/state/signalbox"))
        self.assertEqual(found["cache"], Path("/x/cache/signalbox"))
        relative = {"XDG_CONFIG_HOME": "config", "XDG_STATE_HOME": "", "XDG_CACHE_HOME": "./cache"}
        self.assertEqual(self.folders(relative), self.folders({}), "the base directory specification ignores a relative path")

    def test_on_linux_the_signalbox_variables_still_win(self):
        self.on("linux")
        moved = {
            "XDG_CONFIG_HOME": "/x/config",
            "SIGNALBOX_CONFIG": "/s/config.toml",
            "SIGNALBOX_SESSIONS_DIR": "/s/sessions",
            "SIGNALBOX_LOG_DIR": "/s/logs",
            "SIGNALBOX_CACHE_DIR": "/s/cache",
        }
        found = self.folders(moved)
        self.assertEqual(
            (found["config"], found["sessions"], found["turn"], found["logs"], found["cache"]),
            (Path("/s/config.toml"), Path("/s/sessions"), Path("/s/screen-turn.json"), Path("/s/logs"), Path("/s/cache")),
        )

    def test_on_macos_they_stay_in_the_library_whatever_the_xdg_variables_say(self):
        library = Path.home() / "Library"
        moved = {"XDG_CONFIG_HOME": "/x/config", "XDG_STATE_HOME": "/x/state", "XDG_CACHE_HOME": "/x/cache"}
        found = self.folders(moved)
        self.assertEqual(found["config"], library / "Application Support" / "signalbox" / "config.toml")
        self.assertEqual(found["sessions"], library / "Application Support" / "signalbox" / "sessions")
        self.assertEqual(found["logs"], library / "Logs" / "signalbox")
        self.assertEqual(found["merge"], library / "Caches" / "signalbox" / "shop" / "merge.noindex")


class Programs(repos.Scratch):
    """After PATH, a program is looked for in the folders its installers use on the system."""

    def lookup(self, name):
        looked = []

        def executable(path):
            looked.append(path)
            return path == "/home/p/.local/bin/claude"

        found = tools.find(name, path=str(self.bin), executable=executable, home="/home/p")
        return found, looked

    def test_on_linux_it_looks_in_local_bin_then_in_homebrew_on_linux(self):
        self.on("linux")
        self.assertEqual(self.lookup("claude"), ("/home/p/.local/bin/claude", ["/home/p/.local/bin/claude"]))
        self.assertEqual(
            self.lookup("gh"),
            (None, ["/home/p/.local/bin/gh", "/home/linuxbrew/.linuxbrew/bin/gh"]),
        )

    def test_on_macos_it_looks_in_homebrew_only(self):
        self.assertEqual(self.lookup("claude"), (None, ["/opt/homebrew/bin/claude", "/usr/local/bin/claude"]))

    def test_the_error_names_where_it_looked(self):
        self.on("linux")
        with self.assertRaises(tools.ToolNotFound) as raised:
            tools.need("gh", path=str(self.bin), executable=lambda path: False, home="/home/p")
        self.assertEqual(str(raised.exception), "gh was not found in PATH, in ~/.local/bin or in Homebrew on Linux's folder")
        self.on("darwin")
        with self.assertRaises(tools.ToolNotFound) as raised:
            tools.need("gh", path=str(self.bin), executable=lambda path: False)
        self.assertEqual(str(raised.exception), "gh was not found in PATH or in Homebrew's folders")

    def test_the_host_looks_in_the_local_bin_of_its_home(self):
        self.on("linux")
        local = self.home / ".local" / "bin"
        local.mkdir(parents=True)
        program = local / "claude"
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
        self.assertEqual(Host(dict(self.environ, PATH="/nowhere")).find("claude"), str(program))


class Directories(repos.Scratch):
    """On Linux the current directories of processes come from /proc, without lsof."""

    def proc(self, entries):
        root = self.tmp / "proc"
        root.mkdir()
        for name, target in entries:
            (root / name).mkdir()
            if target is not None:
                (root / name / "cwd").symlink_to(target)
        (root / "self").symlink_to(root / entries[0][0])
        return root

    def real_host(self, proc):
        host = Host(dict(self.environ, PATH=str(self.bin)))  # no lsof there
        host.proc = str(proc)
        return host

    def test_on_linux_they_are_read_from_proc_skipping_what_cannot_be_read(self):
        self.on("linux")
        root = self.proc([("12", "/work/a"), ("345", "/work/b"), ("67", None), ("cpuinfo", "/x")])
        self.assertEqual(sorted(self.real_host(root).directories()), [(12, "/work/a"), (345, "/work/b")])

    def test_on_macos_proc_is_not_read_and_without_lsof_they_cannot_be_told(self):
        root = self.proc([("12", "/work/a")])
        self.assertIsNone(self.real_host(root).directories())

    def test_on_linux_without_proc_lsof_is_still_asked(self):
        self.on("linux")
        self.stub("lsof", "printf 'p12\\nfcwd\\nn/work/a\\n'")
        self.assertEqual(self.real_host(self.tmp / "no-proc").directories(), [(12, "/work/a")])


class Prerequisites(repos.Scratch):
    """On Linux every advice names the Ubuntu command, and nothing is offered to Homebrew."""

    def setUp(self):
        super().setUp()
        self.on("linux")
        self.stub_gh()
        self.environ["SIGNALBOX_CLAUDE"] = str(self.stub("fake-claude", "exit 0"))
        self.environ["SIGNALBOX_GIT"] = str(self.stub("fake-git", "echo git version 2.45.0"))
        self.environ["SIGNALBOX_BREW"] = str(self.stub("brew", "exit 99"))  # Homebrew on Linux is there
        self.settings = self.home / ".claude" / "settings.json"

    def checks(self):
        return dict(doctor.named_prerequisites(self.host, self.settings))

    def test_missing_programs_name_the_ubuntu_commands(self):
        for name in ("git", "gh", "claude"):
            self.environ["SIGNALBOX_" + name.upper()] = str(self.tmp / ("no-" + name))
        checks = self.checks()
        self.assertEqual(
            [checks[name].line() for name in ("git", "gh", "claude")],
            [
                "missing  git: install it with: sudo apt install git",
                "missing  gh: install it with: sudo apt install gh",
                "missing  Claude Code (claude): the session brief, the merge guard and screen turns need it: "
                "install it with: curl -fsSL https://claude.ai/install.sh | bash",
            ],
        )
        self.assertEqual(doctor.installable(list(checks.items())), [], "nothing is offered to Homebrew on Linux")

    def test_an_old_git_names_the_ppa_that_has_a_newer_one(self):
        self.environ["SIGNALBOX_GIT"] = str(self.stub("old-git", "echo git version 2.34.1"))
        self.assertEqual(
            self.checks()["git"].line(),
            "problem  git 2.34: 2.38 or later is needed: sudo add-apt-repository ppa:git-core/ppa && sudo apt install git",
        )

    def test_gh_not_signed_in_is_said_the_same_way(self):
        self.stub_gh(code=1)
        self.assertEqual(self.checks()["gh"].line(), "problem  gh: not signed in: sign in with: gh auth login")


class SettingUp(Linking):
    """On Linux setup never installs a program: it names the commands, and says so when asked."""

    def setUp(self):
        super().setUp()
        self.on("linux")
        self.environ["SIGNALBOX_BREW"] = str(self.stub("brew", "exit 99"))
        self.environ["SIGNALBOX_CLAUDE"] = str(self.stub("fake-claude", "exit 0"))

    def test_with_gh_missing_no_install_is_offered_and_homebrew_is_never_named(self):
        self.environ["SIGNALBOX_GH"] = str(self.tmp / "no-gh")
        keys = repos.Keys(ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(keys.titles(), ["Prerequisites", "Default features", "Summary"])
        body = keys.last("Prerequisites").body
        self.assertIn("missing  gh: install it with: sudo apt install gh", body)
        self.assertEqual(body[-1], screens.NOTHING_INSTALLED)
        shown = "\n".join(body + keys.last("Summary").body + tuple(self.printed))
        self.assertNotIn("brew", shown.lower())
        self.assertEqual(self.host.installs, [])

    def test_install_missing_installs_nothing_says_what_to_install_saves_and_exits_one(self):
        self.environ["SIGNALBOX_GH"] = str(self.tmp / "no-gh")

        self.assertEqual(self.run_cli("setup", "--yes", "--install-missing"), 1)

        self.assertEqual(self.host.installs, [])
        self.assertIn(
            "Nothing was installed (missing: gh): setup installs programs only on macOS, with Homebrew; "
            "install them with the commands `signalbox doctor` names.",
            self.printed,
        )
        self.assertTrue(self.file.exists())

    def test_install_missing_with_nothing_missing_says_so_and_exits_zero(self):
        self.assertEqual(self.run_cli("setup", "--yes", "--install-missing"), 0)

        self.assertIn("Nothing to install: git, gh and Claude Code are there.", self.printed)
        self.assertFalse([line for line in self.printed if "brew" in line.lower()])


if __name__ == "__main__":
    import unittest

    unittest.main()
