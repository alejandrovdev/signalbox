"""Every name signalbox creates, from its own identifier and a project's name.

Nothing here belongs to one machine or to one repository.

    configuration  ~/Library/Application Support/<tool>/config.toml
    sessions       ~/Library/Application Support/<tool>/sessions/<session id>.json
    screen turn    ~/Library/Application Support/<tool>/screen-turn.json, and its .lock
    logs           ~/Library/Logs/<tool>/<project>/
    merge worktree ~/Library/Caches/<tool>/<project>/merge.noindex
    on Linux (any system but macOS), the XDG base directories stand for those folders:
    Application Support is $XDG_CONFIG_HOME (~/.config), Logs $XDG_STATE_HOME
    (~/.local/state) and Caches $XDG_CACHE_HOME (~/.cache)
    in a repository's git common directory: <tool>-lane.lock, <tool>-lane.json;
    in each worktree's git directory: <tool>-changes.json
    variables      <TOOL>_CONFIG, <TOOL>_LOG_DIR, <TOOL>_CACHE_DIR, <TOOL>_SESSIONS_DIR,
                   <TOOL>_CLAUDE_SETTINGS, <TOOL>_CLAUDE_PROJECTS, and <TOOL>_GIT, <TOOL>_GH, <TOOL>_CLAUDE,
                   <TOOL>_BREW for a tool
"""

import os
import re
import sys
from pathlib import Path

TOOL = "signalbox"
LABEL = "io.github.alejandrovdev." + TOOL  # the address the tool is published at, reversed
MARKER = "." + TOOL  # the file in a folder the tool made
PROJECT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
LANE_LOCK = TOOL + "-lane.lock"  # in the git common directory: one lane run at a time
LANE_STATE = TOOL + "-lane.json"  # in the git common directory: the gate a lane runs
CHANGES_STATE = TOOL + "-changes.json"  # in a worktree's git directory: what `changes` saw
STATUS_CONTEXT = TOOL + "/merge-lane"  # the commit status the lane posts
PLATFORM = sys.platform  # the system: its folders, where its programs are, how they install

# Each folder of macOS's Library signalbox writes in, and what stands for it elsewhere: the
# XDG base directory's variable and the folder of the home it defaults to.
XDG = {
    "Application Support": ("XDG_CONFIG_HOME", ".config"),
    "Logs": ("XDG_STATE_HOME", ".local/state"),
    "Caches": ("XDG_CACHE_HOME", ".cache"),
}


def command(*words):
    """A command of the tool as a person types it."""
    return " ".join((TOOL,) + words)


def no_project():
    """What a command says when the configuration has no project."""
    return "No project is linked. Link one from its folder with: " + command("init")


def variable(name):
    """The environment variable that moves a folder or names a tool."""
    return "%s_%s" % (TOOL.upper(), name.upper())


def chosen(name, environ=None):
    """What the environment says for a variable; empty when it says nothing."""
    return (os.environ if environ is None else environ).get(variable(name), "")


def macos():
    return PLATFORM == "darwin"


def library(folder, *parts, environ=None):
    """A folder of ~/Library on macOS; elsewhere, the XDG base directory that stands for it,
    from its variable when that names an absolute folder (a relative one is ignored)."""
    if macos():
        return Path.home().joinpath("Library", folder, *parts)
    variable, default = XDG[folder]
    base = (os.environ if environ is None else environ).get(variable, "")
    return (Path(base) if os.path.isabs(base) else Path.home() / default).joinpath(*parts)


def config_file(environ=None):
    return Path(chosen("config", environ) or library("Application Support", TOOL, "config.toml", environ=environ))


def log_root(environ=None):
    return Path(chosen("log_dir", environ) or library("Logs", TOOL, environ=environ))


def cache_root(environ=None):
    return Path(chosen("cache_dir", environ) or library("Caches", TOOL, environ=environ))


def sessions_dir(environ=None):
    """Where the hooks record where each Claude Code session stands, one file a session."""
    return Path(chosen("sessions_dir", environ) or library("Application Support", TOOL, "sessions", environ=environ))


def screen_turn(environ=None):
    """Which session acts on the screen: beside the sessions folder, with its lock."""
    folder = sessions_dir(environ).parent
    return folder / "screen-turn.json", folder / "screen-turn.lock"


def project_logs(project_name, environ=None):
    return log_root(environ) / project_name


def lane_log(project_name, environ=None):
    """One JSON line per lane run: what the metrics read."""
    return project_logs(project_name, environ) / "lane.jsonl"


def default_merge_worktree(project_name, environ=None):
    """The detached worktree the lane merges in; `.noindex` keeps it out of Spotlight."""
    return cache_root(environ) / project_name / "merge.noindex"


def claude_settings(environ=None):
    """The person's Claude Code settings, where the user-level hooks go."""
    return Path(chosen("claude_settings", environ) or Path.home() / ".claude" / "settings.json")


def claude_projects(environ=None):
    """Where Claude Code keeps each session's records, its agents' among them."""
    return Path(chosen("claude_projects", environ) or Path.home() / ".claude" / "projects")
