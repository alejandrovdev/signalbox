# Changelog

Each release of signalbox, newest first. Versions follow `MAJOR.MINOR.PATCH`: from 1.0.0 on,
a change that breaks a command, a flag, the configuration file or the lane log's fields takes
a new major version.

## [1.6.0] - 2026-12-10

### Added

- Linux, Ubuntu 24.04 or later and under WSL2 too, installed with pipx from a release tag
  (`pipx install git+https://github.com/alejandrovdev/signalbox@v1.6.0`): `pyproject.toml`
  declares the package and the `signalbox` command. The Homebrew formula is unchanged.
- On Linux the files signalbox keeps outside your repositories follow the XDG base
  directories: the configuration, the sessions' records and the screen turn in
  `$XDG_CONFIG_HOME/signalbox` (`~/.config/signalbox`), the logs in
  `$XDG_STATE_HOME/signalbox` (`~/.local/state/signalbox`), the merge worktrees in
  `$XDG_CACHE_HOME/signalbox` (`~/.cache/signalbox`). The `SIGNALBOX_*` variables still
  move them.
- On Linux the prerequisites name Ubuntu's commands (`sudo apt install git`, git-core's PPA
  for a newer git, `sudo apt install gh`, Claude Code's installer), `setup` offers no
  install and `--install-missing` says so; a program is looked for in `~/.local/bin` and
  Homebrew on Linux's folder after `PATH`; the sweep reads the processes' folders from
  `/proc`, so it needs no `lsof`.
- Continuous integration installs signalbox with pipx on Ubuntu and runs `setup` and `init`
  with `--yes`, without a terminal.

macOS behaves as before.

## [1.5.0] - 2026-12-04

### Added

- Feature documents (`feature-docs`, in the `recommended` preset): `signalbox docs` shows, for
  each tracked file the project's `feature_docs` match, its size, its largest `##` section,
  its open and done task-list items and its lines over 2 KB, largest first; `--tasks` lists
  the open tasks by document, each with its line and cut to 140 characters; both take
  `--json`. It reads the worktree it runs in, fetches nothing and changes no file.
- A project key `feature_docs_limit_kb`: with it, `signalbox docs` marks the documents over
  that size and the session brief names them in one line. Without it the brief stays as it
  was.

## [1.4.2] - 2026-12-03

### Fixed

- In a repository with no remote whose base branch has no commit yet, `signalbox status`, the
  brief and `signalbox doctor` ask for the first commit on the base branch, instead of asking
  to fetch `origin`, which does not exist.

## [1.4.1] - 2026-12-02

### Fixed

- `signalbox hook <event>` with an event this release does not know does nothing and exits
  with 0, instead of refusing it with 2. Hooks a later release writes into a repository's
  settings (`init --shared-hooks`) no longer block the calls or the turns of a teammate on an
  earlier release. `signalbox hook --help` names the events it knows.
- The docs say how to keep the Playwright MCP server's `.playwright-mcp` folder out of your
  worktrees (`--output-dir`): untracked, it kept merged worktrees from the sweep.

## [1.4.0] - 2026-12-02

### Changed

- After a merge, the lane brings the local base branch up to date, so a branch or a worktree
  cut from it later starts current: the worktree that has it checked out is fast-forwarded
  when it has no changes to tracked files, and when none has it the branch alone moves. A
  worktree with changes, a local base with commits `origin` lacks, a base two worktrees have,
  or a move that would overwrite a file (untracked or ignored) stays as it is with a
  warning. Until now the local base stayed where it was until someone pulled.

## [1.3.0] - 2026-12-01

### Added

- Screen turns (`screen-turns`, in the `recommended` preset): one session at a time uses
  Claude in Chrome or computer use. A call from another session is refused and the session
  is told which project and folder have the screen and when it frees: at the end of that
  session's turn, when it ends, or 5 minutes after its last use. Three new hooks carry it,
  `pre-screen-use`, `stop` and `session-end`: run `signalbox setup` after upgrading to
  install them (`signalbox doctor` says they are missing until then). With `init
  --shared-hooks`, every member of the team needs 1.3.0 or later.
- `uninstall --purge` also removes the screen turn.
- The docs say how computer use keeps its own lock, and how to run the Playwright MCP server
  with `--isolated` so that two sessions in one folder do not share a browser profile.

### Changed

- The README is short: what signalbox solves, how to install it, a quick start and its
  features. The reference moves to `docs/`: every command, flag and exit code, uninstalling
  and the compatibility promise in `docs/commands.md`; the configuration file, the
  environment variables and the files signalbox writes in `docs/configuration.md`; the merge
  guard and groups of repositories in `docs/how-it-works.md`. How the code is laid out and
  how to try a change apart from your install move to `CONTRIBUTING.md`.

## [1.2.0] - 2026-11-25

### Added

- A repository with no remote at all uses its own base branch: the board, the session brief,
  the sweep and the metrics work in it. The merge lane still needs `origin` on GitHub.
- The MIT License, a contributing guide, a security policy and tests on GitHub Actions; the
  repository and its Homebrew tap are public.

## [1.1.0] - 2026-11-25

### Added

- `setup` draws each step as a whole screen in a terminal of 112 by 32 or more: a status bar
  with the step and a progress bar, an animated railway signal, the name in large pixels,
  the steps, the answers so far, the step's panel and a panel about the option under the
  cursor (what it does, what it needs, what needs it, the tools it uses). From 80 by 24 a
  roomier layout; smaller terminals keep the plain questions.
- `setup` offers to install what is missing (git, gh, Claude Code) with Homebrew, after a
  warning, and installs only after the summary's yes; `--install-missing` installs without
  asking.
- The README opens with a banner and the setup screen, says what problem it solves, and
  moves how it works and troubleshooting to `docs/`, with a picture of the merge lane.

### Changed

- A `SIGNALBOX_GIT`, `SIGNALBOX_GH` or `SIGNALBOX_CLAUDE` that names no program counts as
  missing.

## [1.0.0] - 2026-11-25

### Added

- Groups of repositories that depend on each other: `[groups.<name>]` lists linked projects
  in dependency order. The session brief also names the other repositories' worktrees that
  change files; `signalbox status --group` prints every board of the group; `signalbox merge
  <pr> [<project>#<pr> ...]` merges several pull requests of the group in its order, reading
  them all first and stopping at the first that does not merge. Lane records gain `group`.
- The sweep keeps the worktree a live Claude Code session stands in: the hooks record where
  each session stands and its `claude` process, and a sweep removes the records of sessions
  that ended. `SIGNALBOX_SESSIONS_DIR` moves those records.
- The sweep keeps a worktree with files marked skip-worktree or assume-unchanged, whose
  edits `git status` does not show.
- `signalbox deinit --shared-hooks` removes the hooks `init --shared-hooks` wrote.
- The flow metrics count squash and rebase merges, following `merge_method`.

### Changed

- `signalbox uninstall --purge` also removes the sessions' records.
- `signalbox merge` takes more than one pull request; a second bare number is a usage error
  that names the `<project>#<pr>` form.

## [0.1.0] - 2026-11-25

### Added

- The board (`signalbox status`), the session brief (`brief`, `changes`), the merge lane
  (`merge`), the merge guard, the sweep (`sweep`) and flow metrics (`metrics`), each a
  feature a project turns on or off.
- `setup`, `init`, `deinit`, `doctor` and `uninstall`, with a terminal interface and plain
  questions when the terminal cannot draw.
- The user-level Claude Code hooks, silent outside a linked repository, and `init
  --shared-hooks` for a team.
