"""Tests of screen turns: one session at a time acts on the screen, through Claude in Chrome or
computer use; a session that asks while another has it is told who has it and when it frees."""

import io
import json
import threading
from unittest import mock

from signalbox import cli, config
from signalbox.features import screen
from tests import repos

A = "aaaa1111-0000-4000-8000-000000000000"
B = "bbbb2222-0000-4000-8000-000000000000"
CHROME = "mcp__claude-in-chrome__navigate"
COMPUTER = "mcp__computer-use__left_click"
WITHOUT_TURNS = tuple(name for name in config.FEATURES if name != "screen-turns")


class ScreenTurns(repos.Scratch):
    def setUp(self):
        super().setUp()
        self.repo = self.base_repo()
        self.other = self.add_worktree(self.repo, "wt-b", "b")
        self.link(tuple(config.FEATURES))
        self.pids = {A: 4242, B: 5151}
        self.host.started = {4242: ["Mon Nov 30 09:00:00 2026"], 5151: ["Mon Nov 30 10:00:00 2026"]}
        self.host.now = 1000.0
        self.errors = []

    def link(self, features):
        project = config.Project("shop", str(self.repo), features, gate="make check")
        config.save(config.Config((project,)), self.environ["SIGNALBOX_CONFIG"])

    def hook(self, event, session, tool=None, cwd=None):
        """Run a hook as `session` does: A stands in the repository, B in its other worktree."""
        self.host.claude = self.pids.get(session)
        data = {"session_id": session, "cwd": str(cwd or (self.repo if session == A else self.other))}
        if tool is not None:
            data.update(tool_name=tool, tool_input={})
        self.printed, self.errors = [], []
        stdin = io.StringIO(json.dumps(data))
        return cli.main(["hook", event], host=self.host, out=self.out, err=self.errors.append, stdin=stdin, folder=self.tmp)

    def use(self, session, tool=CHROME, cwd=None):
        return self.hook("pre-screen-use", session, tool, cwd)

    def turn(self):
        path = self.tmp / "screen-turn.json"
        return json.loads(path.read_text()) if path.exists() else None

    def refusal(self, ago):
        return [
            "The screen is in use by another session: shop, in %s (last use %s ago). It frees when that "
            "session's turn ends, or 5 min after its last use. Meanwhile do work that needs no browser or "
            "computer use, then try again." % (self.repo, ago)
        ]

    def test_the_first_session_to_use_the_screen_takes_the_turn(self):
        self.assertEqual(self.use(A), 0)
        self.assertEqual((self.printed, self.errors), ([], []))
        self.assertEqual(self.turn(), {"session": A, "project": "shop", "folder": str(self.repo), "used": 1000})

    def test_another_session_is_refused_and_told_who_has_the_screen_and_when_it_frees(self):
        self.use(A)
        self.host.now = 1040.0
        self.assertEqual(self.use(B, COMPUTER), 2)
        self.assertEqual((self.printed, self.errors), ([], self.refusal("40 s")))
        self.host.now = 1130.0
        self.assertEqual(self.use(B), 2)
        self.assertEqual(self.errors, self.refusal("2 min"))
        self.assertEqual(self.turn()["session"], A)
        self.assertEqual(self.turn()["used"], 1000, "a refused call is not a use")

    def test_the_holder_keeps_the_screen_and_each_use_is_its_last(self):
        self.use(A)
        self.host.now = 1200.0
        self.assertEqual(self.use(A, COMPUTER), 0)
        self.assertEqual(self.errors, [])
        self.assertEqual(self.turn()["used"], 1200)
        self.host.now = 1499.0
        self.assertEqual(self.use(B), 2)

    def test_the_turn_frees_when_the_holders_turn_ends(self):
        self.use(A)
        self.assertEqual(self.hook("stop", B), 0)
        self.assertEqual(self.turn()["session"], A, "another session's end of turn frees nothing")
        self.assertEqual(self.hook("stop", A), 0)
        self.assertEqual((self.printed, self.errors, self.turn()), ([], [], None))
        self.assertEqual(self.use(B), 0)
        self.assertEqual(self.turn()["folder"], str(self.other))

    def test_sessions_that_ask_at_once_get_one_turn(self):
        asking = ["c%02d00000-0000-4000-8000-000000000000" % n for n in range(24)]
        start, results = threading.Barrier(len(asking)), {}

        def ask(session):
            start.wait()
            results[session] = screen.claim(self.host, session, "shop", str(self.repo))

        threads = [threading.Thread(target=ask, args=(session,)) for session in asking]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        granted = [session for session, holder in results.items() if holder is None]
        self.assertEqual(len(granted), 1)
        self.assertEqual(self.turn()["session"], granted[0])
        self.assertTrue(all(holder["session"] == granted[0] for holder in results.values() if holder is not None))

    def test_the_end_of_a_turn_reads_no_configuration(self):
        self.use(A)
        with mock.patch.object(config, "load", side_effect=AssertionError("the configuration was read")) as load:
            self.assertEqual(self.hook("stop", B), 0)
            self.assertEqual(self.hook("session-end", A), 0)
        load.assert_not_called()
        self.assertIsNone(self.turn())

    def test_the_turn_frees_when_the_holders_session_ends(self):
        self.use(A)
        self.assertEqual(self.hook("session-end", A), 0)
        self.assertIsNone(self.turn())
        self.assertEqual(self.use(B), 0)

    def test_the_turn_frees_when_the_holders_process_is_gone(self):
        self.use(A)
        self.host.started = {5151: ["Mon Nov 30 10:00:00 2026"]}  # 4242 no longer runs
        self.assertEqual(self.use(B), 0)
        self.assertEqual(self.turn()["session"], B)

    def test_a_holder_whose_process_cannot_be_checked_keeps_the_turn(self):
        self.use(A)
        self.host.started = None  # `ps` fails
        self.assertEqual(self.use(B), 2)

    def test_the_turn_frees_five_minutes_after_the_holders_last_use(self):
        self.use(A)
        self.host.now = 1299.0
        self.assertEqual(self.use(B), 2)
        self.assertEqual(self.errors, self.refusal("4 min"))
        self.host.now = 1300.0
        self.assertEqual(self.use(B), 0)
        self.assertEqual(self.turn()["session"], B)

    def test_sessions_without_the_feature_neither_take_the_turn_nor_are_refused(self):
        self.link(WITHOUT_TURNS)
        self.assertEqual(self.use(A), 0)
        self.assertIsNone(self.turn())
        self.link(tuple(config.FEATURES))
        self.use(A)
        elsewhere = self.base_repo("elsewhere")  # in no linked project
        self.assertEqual(self.use(B, cwd=elsewhere), 0)
        self.assertEqual(self.errors, [])
        self.link(WITHOUT_TURNS)
        self.assertEqual(self.use(B), 0)
        self.assertEqual(self.turn()["session"], A)

    def test_other_tools_and_an_end_of_turn_without_a_turn_change_nothing(self):
        self.assertEqual(self.use(A, "Bash"), 0)
        self.assertEqual(self.hook("stop", A), 0)
        self.assertEqual((self.errors, self.turn()), ([], None))
        self.assertFalse((self.tmp / "screen-turn.lock").exists())

    def test_a_turn_that_cannot_be_read_is_free(self):
        self.write(self.tmp / "screen-turn.json", "not json")
        self.assertEqual(self.use(A), 0)
        self.assertEqual(self.turn()["session"], A)

    def test_a_hook_that_fails_lets_the_call_through(self):
        (self.tmp / "screen-turn.lock").mkdir()  # the lock cannot be opened
        self.assertEqual(self.use(A), 0)
        self.assertEqual(self.errors, [])
        (self.tmp / "screen-turn.lock").rmdir()
        (self.tmp / "screen-turn.json").mkdir()  # the turn cannot be written
        self.assertEqual(self.use(A), 0)
        self.assertEqual(self.hook("stop", A), 0)
