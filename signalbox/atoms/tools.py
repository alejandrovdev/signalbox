"""Finding the programs signalbox runs (git, gh, claude), and how a person installs them.

A tool is looked for in PATH first, then in the folders its installers use: on macOS
Homebrew's, which differs between Apple Silicon and Intel; on Linux `~/.local/bin` (Claude
Code's installer, pipx) and Homebrew on Linux's. A background service starts with next to
no PATH, so the fallback is what finds a tool there.
"""

import os
import shutil
from pathlib import Path

from .. import names

HOMEBREW_PREFIXES = ("/opt/homebrew", "/usr/local")  # Apple Silicon, Intel
LINUXBREW = "/home/linuxbrew/.linuxbrew"  # Homebrew on Linux
SYSTEM_FOLDERS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")

# How a person installs each program, as they type it ("newer git" when git is too old): with
# Homebrew on macOS; on Linux with Ubuntu's commands (git-core's PPA has a newer git than
# an older Ubuntu, and Claude Code's own installer puts it in ~/.local/bin).
HOMEBREW_INSTALLS = {
    "git": "brew install git",
    "newer git": "brew install git",
    "gh": "brew install gh",
    "claude": "brew install --cask claude-code",
}
UBUNTU_INSTALLS = {
    "git": "sudo apt install git",
    "newer git": "sudo add-apt-repository ppa:git-core/ppa && sudo apt install git",
    "gh": "sudo apt install gh",
    "claude": "curl -fsSL https://claude.ai/install.sh | bash",
}


class ToolNotFound(Exception):
    """A program signalbox needs is not installed where it looks."""

    def __init__(self, name):
        self.name = name
        where = "or in Homebrew's folders" if names.macos() else "in ~/.local/bin or in Homebrew on Linux's folder"
        super().__init__("%s was not found in PATH%s %s" % (name, "" if names.macos() else ",", where))


def install_command(name):
    """How a person installs a program on this system, as they type it."""
    return (HOMEBREW_INSTALLS if names.macos() else UBUNTU_INSTALLS)[name]


def homebrew_folders():
    return tuple(prefix + "/bin" for prefix in HOMEBREW_PREFIXES)


def fallback_folders(home=None):
    """Where a tool is looked for after PATH: Homebrew's folders on macOS; on Linux the
    home's ~/.local/bin, then Homebrew on Linux's."""
    if names.macos():
        return homebrew_folders()
    return (os.path.join(home or str(Path.home()), ".local", "bin"), LINUXBREW + "/bin")


def search_path(existing=""):
    """The PATH of what signalbox starts: Homebrew, the system, then what was there."""
    folders = list(homebrew_folders() + SYSTEM_FOLDERS)
    folders += [folder for folder in existing.split(":") if folder and folder not in folders]
    return ":".join(folders)


def is_executable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find(name, override="", path=None, executable=is_executable, home=None):
    """Where a tool is, or None. `override` is a place the user named; `path` replaces PATH;
    `home` is the home whose folders are looked in (default: this process's)."""
    if override:
        return override
    found = shutil.which(name, path=path)
    if found:
        return found
    for folder in fallback_folders(home):
        candidate = folder + "/" + name
        if executable(candidate):
            return candidate
    return None


def need(name, override="", path=None, executable=is_executable, home=None):
    found = find(name, override, path, executable, home)
    if found is None:
        raise ToolNotFound(name)
    return found
