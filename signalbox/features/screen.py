"""Screen turns: one session at a time acts on the screen, through Claude in Chrome or computer
use, so two sessions never click, type or take screenshots in the same browser or desktop at once.

    acts_on_screen(tool)                  whether a tool is one of those
    claim(host, session, project, folder) take or keep the turn: None, or the holder that keeps it
    release(host, session)                free the turn when the session holds it
    refusal(holder, now)                  what a refused session is told

The turn is one small JSON file beside the session records, read and changed under a `flock`:
{"session": its id, "project": its project, "folder": its worktree, "used": epoch seconds of its
last screen call}. It is free when nobody holds it, when it cannot be read, when the holder's
`claude` process is gone, and IDLE seconds after the holder's last screen call; the Stop and
SessionEnd hooks free it at the end of the holder's turn and session.

Computer use also keeps Claude Code's own lock until its session exits; that one is not changed.
"""

import json

from .. import names
from ..atoms import lock, sessions

TOOLS = ("mcp__claude-in-chrome__", "mcp__computer-use__")  # the prefixes of the tools that act on the screen
MATCHER = "|".join(prefix + ".*" for prefix in TOOLS)  # the same, for the hook's matcher
IDLE = 300  # seconds after its last screen call a turn frees


def acts_on_screen(tool):
    return isinstance(tool, str) and tool.startswith(TOOLS)


def usable(session):
    return isinstance(session, str) and sessions.SESSION_ID.fullmatch(session) is not None


def read(path):
    """The turn, or None when the file is missing or is not one."""
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not usable(data.get("session")) or type(data.get("used")) not in (int, float):
        return None
    if not all(isinstance(data.get(key), str) for key in ("project", "folder")):
        return None
    return data


def gone(host, session):
    """Whether the session's `claude` process is known to be gone; a session without a record,
    or one whose process cannot be checked, is not."""
    record = sessions.read(names.sessions_dir(host.environ) / ("%s.json" % session))
    return record is not None and sessions.running(host, record) is False


def held(host, turn, now):
    return now - turn["used"] < IDLE and not gone(host, turn["session"])


def claim(host, session, project, folder):
    """Give the turn to the session, or keep it for its holder: None when the session has it
    now, the holder's turn when another session keeps it."""
    if not usable(session):
        return None
    path, lock_path = names.screen_turn(host.environ)
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock.take(lock_path):
        now = int(host.clock())
        turn = read(path)
        if turn is not None and turn["session"] != session and held(host, turn, now):
            return turn
        sessions.save(path, {"session": session, "project": project, "folder": folder, "used": now})
        return None


def release(host, session):
    """Free the turn when this session holds it. The usual case, no turn, reads one name."""
    path, lock_path = names.screen_turn(host.environ)
    if not usable(session) or not path.exists():
        return
    with lock.take(lock_path):
        turn = read(path)
        if turn is not None and turn["session"] == session:
            path.unlink()


def ago(seconds):
    seconds = max(0, int(seconds))
    return "%d s" % seconds if seconds < 60 else "%d min" % (seconds // 60)


def refusal(turn, now):
    return (
        "The screen is in use by another session: %s, in %s (last use %s ago). It frees when that "
        "session's turn ends, or %d min after its last use. Meanwhile do work that needs no browser or "
        "computer use, then try again." % (turn["project"], turn["folder"], ago(now - turn["used"]), IDLE // 60)
    )
