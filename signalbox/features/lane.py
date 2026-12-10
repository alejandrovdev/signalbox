"""The merge lane: merges one pull request into the base, one run at a time per repository,
only after the project's gate passed on the result of merging it with the current base, the
tree GitHub then writes to the base.

    merge(repository, host, out, err, number, dry_run, allow_gate_change, caller, group)
                                     exit code; `group` names the group a run is part of
    read_pull(host, gh, top, number) the pull request as gh pr view reads it, or None
    refusal(pull, base)              why the lane refuses a pull request it read, or None

Steps, in order. The whole run holds the lane's lock in the git common directory (and any
`legacy_locks`), so a second run says it waits and takes its turn; the gate a killed run
left running is stopped first. (1) Read the pull request; refuse it unless it is open, not a
draft, based on the base and from this repository. (2) Fetch the base and the head; the head
is the commit read in (1) from here on. A pull request that changes a file the gate command
names is refused unless `--allow-gate-change`: it would check itself. (3) In the merge
worktree (detached, outside every checkout; made again when gone or left with a stale
`index.lock`), check out the base and merge the head in a commit that is never pushed; a
conflict refuses. (4) Run the gate there, in its own process group, which stops with the
lane; its output reaches the caller and, when it fails, is kept whole in the log folder. (5)
When the base moved meanwhile, start again from (3), 3 attempts in all. (6) Post a commit
status on the head. (7) `gh pr merge --match-head-commit <head>`, so a push after the check
is refused. (8) The base's tree must be the checked one. (9) The local base branch catches
up: the worktree that has it checked out is fast-forwarded when it has no changes to tracked
files, and with none the branch alone moves. (10) Say whether GitHub deletes merged branches,
and sweep.

The caller's working tree, index and branch are never changed, except by (9) when the
caller has the base checked out with no changes to tracked files. Each run that got the lock
is one JSON line in the lane log, best effort: the log never changes the output or the exit.
Exit codes: 0 merged (with dry_run: checked, nothing merged), 1 refused, 130 or 143 stopped.
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path

from .. import names
from .. import repository as repositories
from ..atoms import git as git_atom
from ..atoms import lock, logs, patterns, tools, worktrees
from . import sweep as sweep_feature

MAX_ATTEMPTS = 3
VIEW_FIELDS = "number,state,isDraft,baseRefName,headRefName,headRefOid,isCrossRepository"
STOP_SECONDS = 10  # what a stopped gate gets before SIGKILL
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")
MARK = names.TOOL + "-merge-worktree"  # in the git folder of a merge worktree signalbox made
RUNNER_FILES = {"make": ("Makefile", "makefile", "GNUmakefile")}
PACKAGE_RUNNERS = ("npm", "pnpm", "yarn")
IDENTITY = ("-c", "user.name=merge lane", "-c", "user.email=merge-lane@localhost", "-c", "commit.gpgsign=false")


class Stop(Exception):
    """Ends a run with an exit code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Interrupted(BaseException):
    """A signal that stops the lane: 130 for SIGINT, 143 for SIGTERM."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def read_pull(host, gh, top, number):
    """(the pull request as gh pr view reads it, or None; what gh said on stderr)."""
    done = host.run([gh, "pr", "view", str(number), "--json", VIEW_FIELDS], cwd=top)
    try:
        pull = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        pull = None
    return (pull if isinstance(pull, dict) else None), done.stderr


def refusal(pull, base):
    """Why the lane refuses a pull request: closed, a draft, on another base or from a fork."""
    state = str(pull.get("state", "")).lower()
    if state != "open":
        return "it is %s, not open." % state
    if pull.get("isDraft") is not False:
        return "it is a draft."
    if pull.get("baseRefName") != base:
        return "it is based on %s, not %s." % (pull.get("baseRefName"), base)
    if pull.get("isCrossRepository") is not False:
        return "its head is in another repository."
    return None


class Run:
    def __init__(self, repository, host, out, err, number, dry_run, allow_gate_change, caller, group=None):
        self.repository = repository
        self.project = repository.project
        self.host = host
        self.out = out
        self.err = err
        self.number = number
        self.dry_run = dry_run
        self.allow_gate_change = allow_gate_change
        self.caller = caller
        self.top = repository.top
        self.base = repository.base
        self.remote_base = "refs/remotes/%s/%s" % (repositories.REMOTE, self.base)
        self.started = host.clock()
        configured = self.project.merge_worktree
        self.worktree = Path(os.path.expanduser(configured)) if configured else names.default_merge_worktree(self.project.name, host.environ)
        self.state_file = Path(repository.common_dir) / names.LANE_STATE
        self.record = {
            "version": 1,
            "startedAt": utc(self.started),
            "pullRequest": number,
            "head": None,
            "status": None,
            "waitSeconds": 0,
            "gateSeconds": None,
            "durationSeconds": 0,
            "attempts": 0,
            "baseTip": None,
            "tree": None,
            "mergeCommit": None,
            "failedStep": None,
            "gateLog": None,
            "group": group,
        }
        self.logged = False
        self.gate = None  # the running gate's process

    # git, gh and messages

    def git(self, *args, accepted=(0,)):
        return self.repository.git.run(self.top, *NO_HOOKS, *args, accepted=accepted)

    def lane_git(self, *args, accepted=(0,)):
        return self.repository.git.run(self.worktree, *NO_HOOKS, *IDENTITY, *args, accepted=accepted)

    def gh(self, *args):
        return self.host.run([self.gh_path, *args], cwd=self.top)

    def refuse(self, status, message):
        self.record["status"] = status
        self.err("lane: #%d %s" % (self.number, message))
        raise Stop(1)

    def post_status(self, state, description):
        """The receipt on the head; one that cannot be posted is a warning. A dry run posts nothing."""
        if self.dry_run:
            return
        head = self.record["head"]
        done = self.gh(
            "api",
            "--method",
            "POST",
            "repos/{owner}/{repo}/statuses/" + head,
            "-f",
            "state=" + state,
            "-f",
            "context=" + names.STATUS_CONTEXT,
            "-f",
            "description=" + description,
        )
        if done.returncode != 0:
            self.err("lane: warning: could not post the %s status on %s." % (names.STATUS_CONTEXT, head[:12]))

    def fetch_base(self, *more):
        refspec = "+refs/heads/%s:%s" % (self.base, self.remote_base)
        done = self.host.run(
            [self.repository.git.path, "-C", str(self.top), *NO_HOOKS, "fetch", "--quiet", "--no-write-fetch-head", "origin", refspec, *more]
        )
        if done.returncode != 0:
            what = " and ".join([self.base] + [ref.split("/", 2)[-1] for ref in more])
            if done.stderr.strip():
                self.err(done.stderr.rstrip("\n"))
            self.record["status"] = "error"
            self.err("lane: could not fetch origin %s." % what)
            raise Stop(1)
        return self.git("rev-parse", self.remote_base).stdout.strip()

    # the lock and what a killed run left

    def take_locks(self):
        paths = [Path(self.repository.common_dir) / names.LANE_LOCK]
        paths += [Path(self.repository.common_dir) / legacy for legacy in self.project.legacy_locks]
        held, said = [], False
        try:
            for path in paths:
                taken = lock.take(path, wait=False)
                if taken is None:
                    if not said:
                        self.out("lane: another merge is running; #%d waits for its turn." % self.number)
                        said = True
                    taken = lock.take(path, wait=True)
                held.append(taken)
        except OSError as error:
            for taken in held:
                taken.close()
            self.err("lane: cannot take the lane's lock: %s" % error)
            raise Stop(1)
        return held

    def read_state(self):
        try:
            state = json.loads(self.state_file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def write_state(self, state):
        try:
            if state:
                draft = self.state_file.with_name(self.state_file.name + ".writing")
                draft.write_text(json.dumps(state) + "\n", encoding="utf8")
                os.replace(draft, self.state_file)
            else:
                self.state_file.unlink(missing_ok=True)
        except OSError:
            pass

    def stop_leftover_gate(self):
        """Stop the gate a run killed with SIGKILL left running: the lock is ours, so nothing
        else may run in the merge worktree."""
        gate = self.read_state().get("gate")
        if isinstance(gate, dict) and isinstance(gate.get("pid"), int) and isinstance(gate.get("started"), list):
            pid = gate["pid"]
            # The gate runs as a process group named after its first process. While the group
            # has a member, no new process gets that number: a group whose first process is
            # gone is the gate's; one whose first process runs is the gate's when that process
            # started when the gate did.
            dates = self.host.start_dates(pid) if group_alive(pid) else None
            if dates is not None and (not dates or set(dates) & set(gate["started"])):
                stop_group(pid)
                self.out("lane: stopped the gate a stopped run left running (pid %d)." % pid)
        self.write_state({})

    # the merge worktree and the gate

    def not_ours(self):
        self.record["status"] = "error"
        self.err("lane: %s is not a merge worktree signalbox made: set merge_worktree to a folder of its own." % self.worktree)
        raise Stop(1)

    def own_git_dir(self):
        """The merge worktree's git folder when signalbox made it for this repository, else None."""
        found = self.host.run([self.repository.git.path, "-C", str(self.worktree), "rev-parse", "--absolute-git-dir"])
        if found.returncode != 0:
            return None
        folder = Path(found.stdout.strip())
        mine = os.path.realpath(folder.parent) == os.path.realpath(Path(self.repository.common_dir) / "worktrees")
        return folder if mine and (folder / MARK).exists() else None

    def prepare_worktree(self, tip):
        path = self.worktree
        if (path / ".git").exists():
            git_dir = self.own_git_dir()
            if git_dir is None:
                self.not_ours()  # a checkout or a session's worktree: never reset, never cleaned
            stale = git_dir / "index.lock"
            if stale.exists():
                self.out("lane: the merge worktree held a stale index.lock (a killed git left it); made it again.")
                stale.unlink(missing_ok=True)
                removed = self.host.run([self.repository.git.path, "-C", str(self.top), "worktree", "remove", "--force", "--force", str(path)])
                if removed.returncode != 0:
                    shutil.rmtree(path, ignore_errors=True)
        if not (path / ".git").exists():
            if path.exists() and any(path.iterdir()):
                self.not_ours()
            self.git("worktree", "prune")
            path.parent.mkdir(parents=True, exist_ok=True)
            self.git("worktree", "add", "--quiet", "--detach", str(path), tip)
            git_dir = Path(self.repository.git.line(path, "rev-parse", "--absolute-git-dir"))
            (git_dir / MARK).write_text("The merge worktree of signalbox's lane.\n", encoding="utf8")
        self.lane_git("reset", "--quiet", "--hard")
        self.lane_git("checkout", "--quiet", "--detach", tip)
        self.lane_git("clean", "-d", "--force", "--quiet")

    def file_at(self, commit, path):
        done = self.host.run([self.repository.git.path, "-C", str(self.top), "show", "%s:%s" % (commit, path)])
        return done.stdout if done.returncode == 0 else None

    def package_script(self, commit, name):
        try:
            scripts = json.loads(self.file_at(commit, "package.json") or "{}").get("scripts") or {}
        except (ValueError, AttributeError):
            return None
        return scripts.get(name) if isinstance(scripts, dict) else None

    def gate_files(self, base_tip, head):
        """What of the gate the pull request changes: the files its command names, the
        Makefile of a `make` gate, the package.json script of an npm, pnpm or yarn gate (and
        the files that script names), and the project's `gate_files`."""
        try:
            words = shlex.split(self.project.gate or "")
        except ValueError:
            words = []
        changed = set(git_atom.paths(self.git("diff", "--name-only", "-z", "%s...%s" % (base_tip, head)).stdout))

        def files(named):
            return {word[2:] if word.startswith("./") else word for word in named if word and not word.startswith(("-", "/"))} & changed

        found = files(words)
        runner = os.path.basename(words[0]) if words else ""
        found |= set(RUNNER_FILES.get(runner, ())) & changed
        if runner in PACKAGE_RUNNERS and "package.json" in changed:
            rest = [word for word in words[1:] if not word.startswith("-")]
            name = rest[1] if rest[:1] in (["run"], ["run-script"]) and len(rest) > 1 else (rest[0] if rest else None)
            if name:
                before, after = self.package_script(base_tip, name), self.package_script(head, name)
                if before != after:
                    found.add("package.json scripts.%s" % name)
                try:
                    found |= files(shlex.split(after or ""))
                except ValueError:
                    pass
        found |= {path for path in changed if patterns.any_match(path, self.project.gate_files)}
        return sorted(found)

    def run_gate(self, attempt):
        """Run the gate in the merge worktree; (exit code, its whole output)."""
        environ = dict(self.host.environ, **self.project.gate_environment)
        captured = []
        self.gate = subprocess.Popen(
            ["/bin/sh", "-c", self.project.gate],
            cwd=self.worktree,
            env=environ,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # its own process group, which stops with the lane
        )
        self.write_state({"gate": {"pid": self.gate.pid, "started": self.host.start_dates(self.gate.pid) or []}})
        try:
            for raw in self.gate.stdout:
                line = raw.decode("utf8", "replace")
                captured.append(line)
                self.err(line.rstrip("\n"))
            code = self.gate.wait()
        finally:
            if self.gate.poll() is None:
                stop_group(self.gate.pid)
            self.gate.stdout.close()
            self.gate = None
            self.write_state({})
        return code, "".join(captured)

    def keep_output(self, attempt, text):
        """Keep a failed gate's whole output in the log folder; its path, or None."""
        folder = names.project_logs(self.project.name, self.host.environ) / "gates"
        name = "%s-pr%d-attempt%d.log" % (time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.started)), self.number, attempt)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf8")
        except OSError:
            return None
        return str(folder / name)

    def failed_step(self, text):
        pattern = self.project.gate_failed_step
        if not pattern:
            return None
        found = [match.group("step") for match in re.finditer(pattern, text, re.M)]
        return found[-1] if found else None

    # the run

    def view(self):
        pull, complaint = read_pull(self.host, self.gh_path, self.top, self.number)
        if pull is None:
            if complaint.strip():
                self.err(complaint.rstrip("\n"))
            self.refuse("refused", "refused: gh pr view could not read it.")
        self.record["head"] = pull.get("headRefOid")
        problem = refusal(pull, self.base)
        if problem:
            self.refuse("refused", "refused: " + problem)
        return pull["headRefName"], pull["headRefOid"]

    def attempts(self, head):
        gate_seconds = 0
        while True:
            self.record["attempts"] += 1
            attempt = self.record["attempts"]
            base_tip = self.git("rev-parse", self.remote_base).stdout.strip()
            self.record.update(baseTip=base_tip, tree=None)
            self.prepare_worktree(base_tip)
            merged = self.lane_git(
                "merge", "--quiet", "--no-ff", "--no-edit", "-m", "Merge pull request #%d (merge lane check, never pushed)" % self.number, head, accepted=(0, 1, 2, 128)
            )
            if merged.returncode != 0:
                self.lane_git("merge", "--abort", accepted=(0, 128))
                self.post_status("failure", "conflicts with %s" % self.base)
                self.refuse("conflict", "not merged: it conflicts with %s; update the branch with %s and run again." % (self.base, self.base))
            tree = self.lane_git("rev-parse", "HEAD^{tree}").stdout.strip()
            self.record["tree"] = tree
            began = self.host.clock()
            try:
                code, text = self.run_gate(attempt)
            finally:
                gate_seconds += int(self.host.clock() - began)
                self.record["gateSeconds"] = gate_seconds
            if code in (130, 143):
                raise Interrupted(code)
            if code != 0:
                step = self.failed_step(text)
                self.record["failedStep"] = step
                self.record["gateLog"] = self.keep_output(attempt, text)
                if self.record["gateLog"]:
                    self.err("lane: the gate's whole output is in %s" % self.record["gateLog"])
                if step:
                    self.post_status("failure", 'failed at "%s"' % step)
                    self.refuse("gate_failed", 'not merged: the gate failed at "%s".' % step)
                self.post_status("failure", "the gate failed (exit %d)" % code)
                self.refuse("gate_failed", "not merged: the gate failed (exit %d)." % code)
            if self.fetch_base() == base_tip:
                return base_tip, tree
            if attempt >= MAX_ATTEMPTS:
                self.post_status("failure", "%s moved during each of %d attempts" % (self.base, MAX_ATTEMPTS))
                self.refuse("base_moved", "not merged: %s moved during each of %d attempts; run again." % (self.base, MAX_ATTEMPTS))
            self.out("lane: %s moved during the gate; attempt %d of %d." % (self.base, attempt + 1, MAX_ATTEMPTS))

    def merge(self):
        head_ref, head = self.view()
        self.fetch_base("refs/heads/" + head_ref)
        if not self.repository.git.ok(self.top, "cat-file", "-e", head + "^{commit}"):
            self.record["status"] = "error"
            self.err("lane: #%d: its head %s is no longer on %s; run again." % (self.number, head[:12], head_ref))
            raise Stop(1)
        changed = self.gate_files(self.git("rev-parse", self.remote_base).stdout.strip(), head)
        if changed and not self.allow_gate_change:
            self.refuse(
                "gate_changed",
                "refused: it changes the gate (%s), which would check itself. Review that change, then run again "
                "with --allow-gate-change." % ", ".join(changed),
            )
        base_tip, tree = self.attempts(head)
        if self.dry_run:
            self.record["status"] = "checked"
            self.out("lane: #%d checked: tree %s on %s %s; nothing merged (--dry-run)." % (self.number, tree[:12], self.base, base_tip[:12]))
            return 0
        self.post_status("success", "checked tree %s on %s %s" % (tree[:12], self.base, base_tip[:12]))
        merged = self.gh("pr", "merge", str(self.number), "--" + self.project.merge_method, "--match-head-commit", head)
        if merged.returncode != 0:
            if merged.stderr.strip():
                self.err(merged.stderr.rstrip("\n"))
            self.refuse("merge_failed", "not merged: gh pr merge refused it.")
        merge_commit = self.fetch_base()
        self.record["mergeCommit"] = merge_commit
        written = self.git("rev-parse", merge_commit + "^{tree}").stdout.strip()
        if written != tree:
            self.refuse(
                "tree_mismatch",
                "merged, but %s %s has tree %s, not the checked tree %s." % (self.base, merge_commit[:12], written[:12], tree[:12]),
            )
        self.record["status"] = "merged"
        self.out("lane: #%d merged: %s %s holds the checked tree %s." % (self.number, self.base, merge_commit[:12], tree[:12]))
        self.log()
        self.clean_up()
        return 0

    def catch_up(self):
        """Bring the local base branch to the merged base, so a branch cut from it later starts
        current: the worktree that has it checked out is fast-forwarded when it has no changes
        to tracked files; with none, the branch alone moves. A local base with commits of its
        own, a worktree with changes, a base two worktrees have, or a file git would overwrite
        (an ignored one included) keeps it where it is."""
        merge_commit = self.record["mergeCommit"]
        ref = "refs/heads/" + self.base
        found = self.git("rev-parse", "--verify", "--quiet", ref, accepted=(0, 1))
        local = found.stdout.strip()
        if found.returncode != 0 or not local or local == merge_commit:
            return
        if self.git("merge-base", "--is-ancestor", local, merge_commit, accepted=(0, 1)).returncode != 0:
            self.err("lane: warning: local %s stays at %s: it has commits %s lacks." % (self.base, local[:12], self.base_name()))
            return
        holders = [tree for tree in worktrees.listed(self.repository.git, self.top) if tree.branch == self.base and not tree.prunable]
        if len(holders) > 1:
            self.err("lane: warning: local %s stays at %s: more than one worktree has it." % (self.base, local[:12]))
            return
        if not holders:
            self.git("update-ref", ref, merge_commit, local)
            self.out("lane: local %s moved to %s." % (self.base, merge_commit[:12]))
            return
        holder, git = holders[0], self.repository.git
        if git.out(holder.path, *NO_HOOKS, "status", "--porcelain", "--untracked-files=no").strip():
            self.err("lane: warning: local %s stays at %s: %s has changes." % (self.base, local[:12], holder.path))
            return
        git.run(holder.path, *NO_HOOKS, "merge", "--ff-only", "--no-overwrite-ignore", "--quiet", merge_commit)
        self.out("lane: local %s moved to %s in %s." % (self.base, merge_commit[:12], holder.path))

    def base_name(self):
        return "%s/%s" % (repositories.REMOTE, self.base)

    def clean_up(self):
        """After the run is recorded: an interrupted cleanup is still a merge."""
        try:
            self.catch_up()
        except Exception as error:  # the merge stands
            self.err("lane: warning: could not move local %s: %s" % (self.base, str(error).strip()))
        done = self.gh("api", "repos/{owner}/{repo}")
        try:
            setting = json.loads(done.stdout).get("delete_branch_on_merge") if done.returncode == 0 else None
        except (ValueError, AttributeError):
            setting = None
        if setting is None:
            self.err("lane: warning: could not read whether GitHub deletes merged branches.")
        elif setting is not True:
            self.err(
                'lane: warning: GitHub keeps merged branches; turn on "Automatically delete head branches" in the '
                "repository's settings."
            )
        if not self.project.has("sweep"):
            return
        try:
            fresh = repositories.open(self.project, self.host, self.top)
            sweep_feature.sweep(fresh, self.host, self.out, caller=self.caller)
        except Exception as error:  # the merge stands
            self.err("lane: warning: the sweep of merged worktrees and branches failed: %s" % error)

    def log(self):
        if self.logged:
            return
        self.logged = True
        self.record["durationSeconds"] = int(self.host.clock() - self.started)
        logs.append(names.lane_log(self.project.name, self.host.environ), self.record)

    def run(self):
        self.gh_path = self.host.gh()
        if self.gh_path is None:
            self.err("lane: gh is required but not installed: install it with: " + tools.install_command("gh"))
            return 1
        held = self.take_locks()
        try:
            self.record["waitSeconds"] = int(self.host.clock() - self.started)
            try:
                self.stop_leftover_gate()
                return self.merge()
            except Stop as stop:
                return stop.code
            except Interrupted as interrupted:
                self.record["status"] = "interrupted"
                return interrupted.code
            except KeyboardInterrupt:
                self.record["status"] = "interrupted"
                return 130
            except git_atom.GitError as error:
                self.record["status"] = "error"
                self.err("lane: %s" % error)
                return 1
            finally:
                self.log()
        finally:
            for taken in held:
                taken.close()


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_group(pgid):
    """Stop a process group: SIGTERM, then SIGKILL when some of it still runs after a while."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.time() + STOP_SECONDS
    while time.time() < deadline:
        if not group_alive(pgid):
            return
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def merge(repository, host, out, err, number, dry_run=False, allow_gate_change=False, caller=(), group=None):
    return Run(repository, host, out, err, number, dry_run, allow_gate_change, caller, group).run()
