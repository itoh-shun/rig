"""The landing lane: one finished task at a time, onto one branch, through `wb accept`.

What this adds to `accept` is only what a person used to do around it: join the current tip,
measure again, and commit. The order is what makes a parallel loop safe. Two tasks can each be
right and still break together, so nothing lands on a verdict that was given before the other
one landed:

    1. the change is one the scope allows, and touches no protected path
    2. the current tip is merged into the task's branch
    3. if that altered the change itself, the change is judged again
    4. the gate's sensors run again on the joined commit
    5. the project's own check runs on the joined tree
    6. `wb accept`, never with `--force`
    7. the tree about to be committed is the tree that was checked, or everything stops

**A refusal is one of three things**, and the caller treats them differently: `retry` (the
work is stale or fails the check; another attempt can fix it), `held` (a person has to look)
and `halt` (the branch is not what the lane left there, so nothing more may land).
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import re
import sys
from collections.abc import Callable

from ..orchestrate.batch_surface import LANDING_TASKS
from ..ports import Clock, Env, FileStore, ProcessRunner
from . import scope as scope_mod
from .config import INVOKER, Config, git, git_out, state_dir

LANDED = "landed"
RETRY = "retry"
HELD = "held"
HALT = "halt"

CHECK_TAIL = 3000
_TASK_ID = re.compile(r"^rig-\d{8}-\d{6}-[a-z0-9][a-z0-9-]*$")


@dataclasses.dataclass(frozen=True)
class Landing:
    outcome: str
    reason: str
    commit: str = ""
    patch: str = ""
    sessions: int = 0


#: `(task_id, worktree, base) -> (passed, reason)`: an independent verifier judging one change.
Judge = Callable[[str, pathlib.Path, str], tuple[bool, str]]


@dataclasses.dataclass(frozen=True)
class Lane:
    root: pathlib.Path
    cfg: Config
    proc: ProcessRunner
    files: FileStore
    env: Env
    clock: Clock
    judge: Judge | None = None

    # ── rig's own commands, as separate processes ───────────────────────────────────────
    def rig(self, *args: str, queue_run: str = "",
            timeout: float | None = None) -> tuple[int, str]:
        """Run a rig command as the autopilot. `RIG_INVOKER` is what lets the commands a
        person alone may run (`decision answer`, `autopilot grant`) refuse this process and
        everything it starts."""
        env = {**self.env.snapshot(), "RIG_INVOKER": INVOKER}
        if queue_run:
            env["RIG_QUEUE_RUN"] = queue_run
        done = self.proc.run([sys.executable, "-m", "rig_workbench.cli", *args],
                             cwd=self.root, env=env, timeout=timeout)
        return done.returncode, (done.stdout + done.stderr)

    def task_of(self, queue_run: str) -> str:
        """The task that run registered, or an empty string when it is not exactly one.

        Read from what `wb new` recorded and not from what the provider printed: a transcript
        that ends by mentioning another task would otherwise land that one under this item.
        """
        found = []
        for path in self.files.glob(self.root / ".rig" / "runs", "*/task.json"):
            try:
                task = json.loads(self.files.read_text(path))
            except (OSError, ValueError):
                continue
            if isinstance(task, dict) and task.get("queue_run") == queue_run:
                found.append(str(task.get("task_id") or ""))
        return found[0] if len(found) == 1 else ""

    # ── the branch ──────────────────────────────────────────────────────────────────────
    def tip(self) -> str:
        return git_out(self.proc, self.root, "rev-parse", "HEAD")

    def branch_problem(self) -> str:
        """Why this checkout cannot be landed into, or an empty string."""
        rc, name, _ = git(self.proc, self.root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if rc != 0 or name.strip() != self.cfg.branch:
            return (f"this checkout is on {name.strip() or 'no branch'}, not {self.cfg.branch}. "
                    f"Give the autopilot a clone of its own with {self.cfg.branch} checked out")
        dirty = [line for line in
                 git_out(self.proc, self.root, "status", "--porcelain").splitlines()
                 if not line.strip().startswith("?? .rig/")]
        if dirty:
            return (f"{len(dirty)} uncommitted change(s) in this checkout. The autopilot needs a "
                    f"clone nobody else is working in")
        return ""

    # ── the check, and what it has already answered ─────────────────────────────────────
    def _checked(self) -> dict:
        path = state_dir(self.root) / "checked-trees.json"
        try:
            value = json.loads(self.files.read_text(path)) if self.files.is_file(path) else {}
        except (OSError, ValueError):
            value = {}
        return value if isinstance(value, dict) else {}

    def check(self, where: pathlib.Path) -> tuple[bool, str]:
        """Run the project's check, unless this exact tree already passed this exact command.

        Only a pass is remembered, and only for a whole tree. Skipping the parts a change did
        not touch would need to know what each test reads; the tree is the one key that needs
        no such guess.
        """
        tree = git_out(self.proc, where, "rev-parse", "HEAD^{tree}")
        key = json.dumps(self.cfg.check)
        seen = self._checked()
        if seen.get(tree) == key:
            return True, f"tree {tree[:12]} already passed"
        try:
            done = self.proc.run(list(self.cfg.check), cwd=where,
                                 timeout=self.cfg.limits.check_timeout_minutes * 60)
            code, text = done.returncode, done.stdout + done.stderr
        except FileNotFoundError:
            return False, f"the check could not start: {self.cfg.check[0]} not found"
        except Exception as exc:  # noqa: BLE001 - a timeout or a spawn error is "not passed"
            return False, f"the check did not finish: {type(exc).__name__}"
        if code != 0:
            return False, f"the check exited {code}:\n{text[-CHECK_TAIL:]}"
        path = state_dir(self.root) / "checked-trees.json"
        self.files.mkdir(path.parent)
        self.files.write_text(path, json.dumps(dict([*seen.items(), (tree, key)][-200:]), indent=1))
        return True, ""

    # ── reading one task ────────────────────────────────────────────────────────────────
    def _load(self, task_id: str, name: str) -> dict:
        path = self.root / ".rig" / "runs" / task_id / name
        value = json.loads(self.files.read_text(path))
        if not isinstance(value, dict):
            raise ValueError(f"{name} is not an object")
        return value

    def _patch(self, where: pathlib.Path, base: str) -> str:
        """An identity for the change itself, whatever it sits on. Same patch, same verdict."""
        diff = self.proc.run(["git", "diff", "--no-ext-diff", "--binary", base, "HEAD"], cwd=where)
        if diff.returncode != 0:
            raise RuntimeError("git diff failed while identifying the change")
        done = self.proc.run(["git", "patch-id", "--stable"], cwd=where, input=diff.stdout)
        return done.stdout.split()[0] if done.stdout.split() else ""

    def _paths(self, where: pathlib.Path, base: str) -> list[str]:
        out = git_out(self.proc, where, "diff", "--name-only", "--no-renames", "-z", base, "HEAD")
        return [p for p in out.split("\0") if p]

    # ── landing ─────────────────────────────────────────────────────────────────────────
    def land(self, task_id: str, item_id: str, approved_patch: str = "",
             stop: Callable[[], str] = lambda: "") -> Landing:
        """Land one task, or say which kind of no it is.

        `approved_patch` is a person's answer to an earlier `held`: it lifts the scope, the
        protected paths and the warnings for exactly the change they were shown, and nothing
        about the gate, the check or `accept`.
        """
        if not _TASK_ID.match(task_id):
            return Landing(HELD, "the run did not register exactly one rig task, so there is no single "
                                 "result to verify")
        problem = self.branch_problem()
        if problem:
            return Landing(HALT, problem)
        try:
            return self._land(task_id, item_id, approved_patch, stop)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            return Landing(HELD, f"could not read or prepare the task: {exc}"[:600])

    def _land(self, task_id: str, item_id: str, approved_patch: str,
              stop: Callable[[], str]) -> Landing:
        task = self._load(task_id, "task.json")
        if task.get("status") in ("accepted", "discarded"):
            return Landing(HELD, f"the task is already {task['status']}")
        if task.get("base_branch") != self.cfg.branch:
            return Landing(HELD, f"the task was started from {task.get('base_branch')}, not "
                                 f"{self.cfg.branch}")
        where = pathlib.Path(task.get("worktree_path") or "")
        if not task.get("worktree_path") or not where.is_dir():
            return Landing(HELD, "the task has no worktree")
        if git_out(self.proc, where, "status", "--porcelain"):
            return Landing(RETRY, "the run left uncommitted changes in its worktree")
        base = LANDING_TASKS.effective_base(self.root, task)
        patch = self._patch(where, base)
        paths = self._paths(where, base)
        approved = bool(approved_patch) and approved_patch == patch
        why = scope_mod.refusal(paths, self.cfg.scope, self.cfg.protected)
        if why and not (approved and paths):
            return Landing(HELD, why, patch=patch)

        # 2. join the tip
        tip, sessions = self.tip(), 0
        rc, _, _ = git(self.proc, where, "merge-base", "--is-ancestor", tip, "HEAD")
        if rc != 0:
            rc, out, err = git(self.proc, where, "merge", "--no-edit", tip)
            if rc != 0:
                files = git(self.proc, where, "diff", "--name-only", "--diff-filter=U")[1].split()
                git(self.proc, where, "merge", "--abort")
                if files:
                    return Landing(RETRY, "conflicts with work that landed meanwhile in: "
                                   + ", ".join(files[:10]), patch=patch)
                return Landing(HELD, f"the current tip could not be merged: {(err or out)[:300]}",
                               patch=patch)
        # 3. did joining alter the change?
        joined = self._patch(where, tip)
        if joined != patch:
            if self.judge is None:
                return Landing(HELD, "joining the current tip altered the change, and no "
                                     "verifier is configured to judge it again", patch=joined)
            sessions += 1
            ok, reason = self.judge(task_id, where, tip)
            if not ok:
                return Landing(RETRY, f"after joining the current tip: {reason}", patch=joined,
                               sessions=sessions)
            approved = False  # the person was shown the change as it was
            why = scope_mod.refusal(self._paths(where, tip), self.cfg.scope, self.cfg.protected)
            if why:
                return Landing(HELD, why, patch=joined, sessions=sessions)
        # 4. the gate, on the joined commit
        rc, text = self.rig("wb", "gate", task_id)
        status = LANDING_TASKS.gate_status(self._load(task_id, "acceptance.json"))
        if status not in ("passed", "passed_with_warnings"):
            return Landing(RETRY, f"the acceptance gate is {status}:\n{text[-CHECK_TAIL:]}",
                           patch=joined, sessions=sessions)
        if status == "passed_with_warnings" and not (self.cfg.land_warnings or approved):
            return Landing(HELD, "the acceptance gate passed with warnings", patch=joined,
                           sessions=sessions)
        # 5. the project's check, on the joined tree
        ok, reason = self.check(where)
        if not ok:
            return Landing(RETRY, reason, patch=joined, sessions=sessions)
        if git_out(self.proc, where, "status", "--porcelain"):
            return Landing(HELD, "the check wrote files that are not ignored, so what it "
                                 "measured is not what would land", patch=joined, sessions=sessions)
        tree = git_out(self.proc, where, "rev-parse", "HEAD^{tree}")
        reason = stop()
        if reason:
            return Landing(HALT, reason, patch=joined, sessions=sessions)
        # 6. accept
        rc, text = self.rig("wb", "accept", task_id)
        if rc != 0:
            return Landing(HELD, f"`wb accept` refused (exit {rc}):\n{text[-CHECK_TAIL:]}",
                           patch=joined, sessions=sessions)
        # 7. commit exactly what was measured
        staged = git_out(self.proc, self.root, "write-tree")
        if staged != tree or self.tip() != tip:
            git(self.proc, self.root, "reset", "--hard", "HEAD")
            return Landing(HALT, f"what accept staged ({staged[:12]}) is not what was checked "
                                 f"({tree[:12]}); nothing was committed", patch=joined,
                           sessions=sessions)
        subject = " ".join(str(task.get("input") or task_id).split())[:72]
        message = (f"{subject}\n\nRig-Queue: {item_id}\nRig-Task: {task_id}\n"
                   f"Rig-Landed-By: {INVOKER} ({self.cfg.scope}"
                   + (", approved by a person" if approved else "") + ")\n")
        done = self.proc.run(["git", "commit", "--quiet", "-F", "-"], cwd=self.root, input=message)
        if done.returncode != 0:
            git(self.proc, self.root, "reset", "--hard", "HEAD")
            return Landing(HALT, "the commit was refused after accept: "
                                 + (done.stderr or done.stdout)[-600:], patch=joined,
                           sessions=sessions)
        commit = self.tip()
        self.rig("wb", "record-commit", task_id, commit)
        return Landing(LANDED, "", commit=commit, patch=joined, sessions=sessions)
