# signalbox

![signalbox: a railway signal showing green beside the name, and the line One train per track for your Claude Code sessions](docs/images/banner.png)

One train per track for your Claude Code sessions: signalbox lets several sessions work on
one repository at once, each in its own git worktree, without stepping on each other, and
merges their pull requests one at a time, each checked on the merged result.

> **Status: stable.** From 1.0.0, what [Compatibility](docs/commands.md#compatibility) lists changes only
> in a major release; the [changelog](CHANGELOG.md) says what each release brings.

![signalbox setup: the railway signal, the steps, the features panel and the details of the option under the cursor](docs/images/setup.png)

## The problem it solves

Several Claude Code sessions working on one repository at once, each in its own git
worktree, collide in ways none of them can see from where it stands:

| Without signalbox | With signalbox |
| --- | --- |
| Two sessions change the same file, and each finds out at merge time. | Every session starts with the board's summary: which worktrees change files, which of them share files with it; before each prompt, what changed since the last one. |
| A pull request passes its checks alone, then breaks the base once merged next to another one. | The merge lane runs the repository's own gate on the result of merging the pull request with the current base, one at a time, and merges only the head it checked. |
| A session runs `gh pr merge` and skips every check of the merged result. | The merge guard tells it to use the lane. |
| Merged worktrees and branches pile up, and nobody knows which are safe to remove. | The sweep removes clean worktrees whose branch was merged, and merged branches, sparing whatever is still in use. |
| A change spans an API and the apps that call it, and each repository is merged on its own. | A group shows the other repositories in each brief and merges their pull requests in dependency order. |
| Nobody can tell whether working in parallel pays. | Flow metrics: merges, stale merges, lane waits and failures, merges outside the lane. |
| A feature document grows with every session, until a search in it returns pages. | `signalbox docs` shows each document's size, where its weight is and its open tasks; the brief names the documents over the limit you set. |

It installs once (with Homebrew on macOS, with pipx on Linux), is set up once from a
terminal interface, and links any number of repositories, each with only the features it
needs.

## Requirements

- macOS with [Homebrew](https://brew.sh), or Linux with [pipx](https://pipx.pypa.io):
  Ubuntu 24.04 or later, under WSL2 too.
- Python 3.11 or later. The Homebrew formula installs and uses Homebrew's Python 3.15; on
  Linux pipx uses the system's (3.12 on Ubuntu 24.04).
- git 2.38 or later (the board reads conflicts with `git merge-tree --write-tree`). git is
  looked for in your `PATH`, then in Homebrew's folder (on Linux, in `~/.local/bin` and
  Homebrew on Linux's folder).
- [GitHub CLI](https://cli.github.com) (`gh`), signed in (`gh auth login`), for the merge
  lane and for the pull-request data of the board and the metrics. The repository's
  `origin` must be on GitHub for the merge lane.
- Claude Code, installed on its own, for the session brief and the merge guard: they run as
  Claude Code hooks.

## Install

On macOS, with Homebrew:

```sh
brew install alejandrovdev/signalbox/signalbox
signalbox --version
```

The tap is `alejandrovdev/signalbox`.

On Linux (Ubuntu 24.04 or later, under WSL2 too), with pipx, from a release tag:

```sh
sudo apt install pipx git gh
pipx ensurepath   # adds ~/.local/bin to PATH: open a new terminal after it
pipx install git+https://github.com/alejandrovdev/signalbox@v1.6.0
signalbox --version
```

pipx installs it in a virtual environment of its own with the system's Python, and puts the
command in `~/.local/bin`; it needs no Homebrew and nothing outside your home. Claude Code
installs with `curl -fsSL https://claude.ai/install.sh | bash`. To upgrade, run the same
`pipx install` with `--force` and the newer tag. On Ubuntu 22.04, git (2.34) and Python
(3.10) are too old: see [Troubleshooting](docs/troubleshooting.md#on-linux-and-wsl2).

Either way, installing adds the `signalbox` command and nothing else: no hook is installed
and no repository is touched until you run `signalbox setup` and `signalbox init`. Both run
from a script too: `--yes` answers every screen (see [Commands](docs/commands.md)).

## Quick start

1. Set up this machine once. It checks the prerequisites, chooses the features new projects
   start from, and installs the Claude Code hooks in `~/.claude/settings.json`:

   ```sh
   signalbox setup
   ```

2. Link a repository. Go to its folder (the main checkout or any of its worktrees) and run
   `init`:

   ```sh
   cd ~/Projects/shop
   signalbox init
   ```

3. Look at the board:

   ```sh
   signalbox status
   ```

   ```text
   # Board of shop

   ## Worktrees

   | Branch | Feature documents | Behind | Ahead | Changed files | Conflicts with origin/main | Hours since last commit | Pull request |
   | --- | --- | --- | --- | --- | --- | --- | --- |
   | main |  | 0 | 0 | 0 | no | 3 |  |
   | fix-checkout |  | 2 | 3 | 4 | no | 1 | #41 |
   | add-coupons | coupons | 0 | 5 | 7 | yes | 0 | #42 |

   ## Shared files

   | Branch | File | Also changed by |
   | --- | --- | --- |
   | fix-checkout | src/cart.ts | add-coupons |
   | add-coupons | src/cart.ts | fix-checkout |

   ## Merge lane

   Lock: free.

   | Started | Pull request | Status | Wait (s) | Gate (s) | Attempts |
   | --- | --- | --- | --- | --- | --- |
   | 2026-11-24T16:02:11Z | 40 | merged | 0 | 212 | 1 |
   ```

4. Merge a pull request through the lane:

   ```sh
   signalbox merge 42
   ```

   The gate's output streams while it runs. On success the last line is
   `lane: #42 merged: main <commit> holds the checked tree <tree>.`, followed by what the
   sweep removed.

From then on, every Claude Code session you start in a worktree of `shop` gets the brief,
is told what changed in the other worktrees before each prompt, and is sent to the lane when
it tries `gh pr merge`.

## Features and presets

| Feature | What you get | Needs |
| --- | --- | --- |
| `board` | `signalbox status`: what each worktree changes, behind and ahead, conflicts, shared files, the lane's lock and last runs | git 2.38+ |
| `session-brief` | The board's summary at session start, and the other worktrees' changes before each prompt | `board`, Claude Code |
| `merge-lane` | `signalbox merge <pr>`: one at a time, gated on the merged result, merged only if the head did not move | `gh` signed in, a gate, `origin` on GitHub |
| `merge-guard` | Sessions that try `gh pr merge` are told to use the lane | `merge-lane`, Claude Code |
| `sweep` | Merged, clean worktrees and merged local branches go away by themselves | git |
| `metrics` | `signalbox metrics`: lead time, lane waits and failures, merges outside the lane | `board`; `gh` for the pull-request section |
| `screen-turns` | One session at a time uses Claude in Chrome or computer use; the others are told who has it and when it frees | Claude Code |
| `feature-docs` | `signalbox docs`: each feature document's size, largest section and open tasks; with a limit, the brief names the documents over it | git, `feature_docs` in the project |

The presets are `minimal` (`board`, `sweep`) and `recommended` (all eight). A project that
needs another set lists its features instead of naming a preset (`custom` in the screens is
simply your own checklist).

A feature that is off does nothing: its command refuses with the command that turns it on,
and its hooks stay silent.

```text
signalbox: The project "blog" does not have the merge-lane feature. Turn it on with: signalbox init ~/Projects/blog
```

## How it works

![Several sessions, one repository: three Claude Code sessions, each in its own worktree. The board tells each one what the others change; their pull requests go through the merge lane to main on GitHub, and the merge guard sends gh pr merge to the lane; after the merge, local main catches up and the sweep removes merged worktrees and branches](docs/images/overview.png)

Each session works in its own worktree. The board reads every worktree with git and tells
each session, at its start and before each prompt, what the others change. A pull request
reaches the base only through the merge lane, which runs the project's gate on the result of
merging it with the current base.

![What a session hears: when it starts, the brief; before each prompt, what changed; before a tool call, the merge guard and screen turns; when a turn or the session ends, the screen is freed](docs/images/hooks.png)

![The merge lane: merge with the base in the lane's own worktree, run the gate on the merged result, merge on GitHub only if the head is still the one it checked. A conflict, a failing gate or a moved head refuses the pull request; a base that moved during the gate starts the merge again, 3 attempts at most](docs/images/merge-lane.png)

signalbox keeps no service running: each command, and each Claude Code hook, reads the
configuration file and git, does its work and ends. The board and the brief never fetch;
the merge lane fetches what it merges.

## Documentation

- [Commands](docs/commands.md): what `setup` and `init` ask, every command with its flags,
  the exit codes, how to uninstall, and what stays stable between releases.
- [Configuration](docs/configuration.md): the configuration file and its keys, the
  environment variables, and every file signalbox writes.
- [How signalbox works](docs/how-it-works.md): the merge lane step by step, the sweep's
  rules, what the hooks tell a session, the merge guard, the flow metrics, and repositories
  that depend on each other.
- [Troubleshooting](docs/troubleshooting.md): start with `signalbox doctor`, then the common
  cases.
- [Changelog](CHANGELOG.md): what each release brings.

## Uninstall

Remove the Claude Code hooks first: they run the installed command.

```sh
signalbox uninstall
brew uninstall signalbox            # macOS
brew untap alejandrovdev/signalbox  # macOS
pipx uninstall signalbox            # Linux
```

`signalbox uninstall` keeps the configuration and the logs, and says where they are;
`--purge` removes them too. What each step leaves in place is in
[Uninstall](docs/commands.md#uninstall).

## Contributing

Bug reports and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report a
vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## License

signalbox is released under the [MIT License](LICENSE).
