"""The landing lane: one finished task at a time, onto one branch, through `wb accept`.

What this adds to `accept` is only what a person used to do around it: join the current tip,
measure again, and commit. The order is what makes a parallel loop safe. Two tasks can each be
right and still break together, so nothing lands on a verdict that was given before the other
one landed:

    1. the change is one the scope allows, and touches no protected path
    2. the current tip is merged into the task's branch
    3. if that altered the change itself, the change is judged again
    4. the gate's sensors run again on the joined commit
    5. the project's own check runs in a fresh checkout of the joined commit
    6. `wb accept`, never with `--force`
    7. the tree that was committed is the tree that was checked, or it is undone and
       everything stops

**A refusal is one of three things**, and the caller treats them differently: `retry` (the
work is stale or fails the check; another attempt can fix it), `held` (a person has to look)
and `halt` (the branch is not what the lane left there, so nothing more may land).
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import pathlib
import re
import sys
import tempfile
from collections.abc import Callable

from ..orchestrate.batch_surface import LANDING_TASKS
from ..ports import Clock, Env, FileStore, ProcessRunner
from . import scope as scope_mod
from .config import INVOKER, Config, git, git_out, state_dir

LANDED = "landed"
RETRY = "retry"
HELD = "held"
HALT = "halt"
#: Somebody else moved the remote branch while this change was being checked. Internal: the
#: lane starts that change again on the new tip, and gives up into `retry`.
STALE = "stale"
REMOTE_TRIES = 3

#: What became of a push: it is there, the remote said no, somebody else's got there first, or
#: neither the answer nor the remote could be read.
SENT, REFUSED, OVERTAKEN, UNKNOWN = "sent", "refused", "overtaken", "unknown"

#: How a person settles a landing that was cut short. Both halves have to be true.
WAY_OUT = ("Push what should stay, or put {branch} back to {tip}. After that `rig-wb autopilot run` "
           "carries on, and does an item again that is not on the branch; `rig-wb autopilot "
           "resume --keep` closes that item instead")

CHECK_TAIL = 3000
_TASK_ID = re.compile(r"^rig-\d{8}-\d{6}-[a-z0-9][a-z0-9-]*$")


def as_autopilot(env: Env) -> dict[str, str]:
    """The environment of everything the autopilot starts. `RIG_INVOKER` is what lets the
    commands a person alone may run (`decision answer`, `autopilot grant`) refuse it."""
    return {**env.snapshot(), "RIG_INVOKER": INVOKER}


@dataclasses.dataclass(frozen=True)
class AsAutopilot:
    """A process runner whose every child can be told from a person: the project's check and a
    git hook run code from the change being landed, just as a session does."""
    proc: ProcessRunner
    env: Env

    def run(self, argv, **options):
        options.setdefault("env", as_autopilot(self.env))
        return self.proc.run(argv, **options)


@dataclasses.dataclass(frozen=True)
class Landing:
    outcome: str
    reason: str
    commit: str = ""
    patch: str = ""
    sessions: int = 0
    #: `accept` took the task and no commit came of it. The item needs a new run: left as it
    #: is, the queue would call it accepted and let its dependents start without it.
    spent: bool = False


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
        """Run a rig command as the autopilot."""
        env = as_autopilot(self.env)
        if queue_run:
            env["RIG_QUEUE_RUN"] = queue_run
        try:
            done = self.proc.run([sys.executable, "-m", "rig_workbench.cli", *args],
                                 cwd=self.root, env=env, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - a timeout is an answer here, not a crash
            return 124, f"rig {args[0]} did not finish: {type(exc).__name__}"
        return done.returncode, (done.stdout + done.stderr)

    def run_item(self, item: str, queue_run: str,
                 timeout: float | None = None) -> tuple[int, str]:
        """Write and verify one queued item: two provider sessions, in its own worktree."""
        args = ["queue", "go", "--only", item, "--max-parallel", "1", "--provider",
                self.cfg.provider, "--verifier-provider", self.cfg.judge, "--timeout",
                str(self.cfg.limits.session_timeout_minutes * 60)]
        if self.cfg.provider_cmd:
            args += ["--provider-cmd", self.cfg.provider_cmd]
        return self.rig(*args, queue_run=queue_run, timeout=timeout)

    # ── what the lane writes down ───────────────────────────────────────────────────────
    def _note(self, name: str) -> dict:
        """RuntimeError when it is there and cannot be read: a verdict that was lost is not
        the same as one that was never needed."""
        path = state_dir(self.root) / name
        try:
            value = json.loads(self.files.read_text(path)) if self.files.is_file(path) else {}
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"{path.relative_to(self.root)} cannot be read: {exc}") from exc
        if not isinstance(value, dict):
            raise RuntimeError(f"{path.relative_to(self.root)} is not an object")
        return value

    def _keep(self, name: str, value: dict) -> None:
        path = state_dir(self.root) / name
        self.files.mkdir(path.parent)
        # Whole or not at all: half a record would stop every later run.
        half = path.with_suffix(".tmp")
        self.files.write_text(half, json.dumps(value, indent=1))
        half.replace(path)

    # ── a landing that was cut short ────────────────────────────────────────────────────
    def forget_intent(self) -> None:
        """The landing under way is over: on record, and where it was going."""
        self._keep("landing.json", {})

    def unfinished(self) -> bool:
        return bool(self._note("landing.json"))

    def close(self) -> tuple[dict, bool]:
        """What the landing under way was, and whether its commit is where it was going. Refuses
        while the commit is on the branch here and nowhere else: that is not settled yet."""
        try:
            intent = self._note("landing.json")
        except RuntimeError:
            return {}, False
        if not intent:
            return {}, False
        trailer, branch = f"Rig-Task: {intent['task_id']}", f"refs/heads/{intent['branch']}"
        here = bool(self.commit_with(trailer, f"{intent['tip']}..{branch}"))
        if not intent["push"]:
            return intent, here
        to = dataclasses.replace(self, cfg=dataclasses.replace(
            self.cfg, branch=intent["branch"], push=intent["push"]))
        there = bool(self.commit_with(trailer, f"{intent['tip']}..{to.remote_tip()}"))
        if here and not there:
            raise RuntimeError(f"it is on {intent['branch']} here and not on {intent['push']}. "
                               f"Push it, or put the branch back to {intent['tip'][:12]}, first")
        return intent, there

    def recorded(self, commit: str) -> None:
        """The landing under way is on record, and the remote does not have it yet."""
        self._keep("landing.json", {**self._note("landing.json"), "recorded": commit})

    def rules(self) -> list:
        """What a landing was allowed by. A person may have changed it since."""
        c = self.cfg
        return [c.scope, list(c.protected), list(c.check), c.land_warnings]

    def recover(self, unwanted: Callable[[dict], str] = lambda intent: "",
                ) -> tuple[dict, Landing | None]:
        """What became of a landing the last process did not see to its end, or `({}, None)`.

        `accept`, the commit and the push are three steps, and a process can die between them.
        Only three answers act: it is where it was going (`landed`), it is exactly what the
        lane made and may still be sent, or it is exactly that and may not, so it is taken back
        to be done again. Whatever differs from what the lane made is a person's to settle.
        `unwanted` says why nobody wants the item any more; such a one is taken back for good
        (`held`), unless it is already where it was going.
        """
        intent = self._note("landing.json")
        if not intent:
            return {}, None
        task, tip = str(intent["task_id"]), str(intent["tip"])

        def answer(outcome: str, why: str = "", commit: str = "") -> tuple[dict, Landing]:
            return intent, Landing(outcome, why, commit=commit, patch=str(intent["patch"]))

        def person(why: str) -> tuple[dict, Landing]:
            return answer(HALT, f"the landing of {task} was cut short, and {why}. "
                          + WAY_OUT.format(branch=intent["branch"], tip=tip[:12]))
        rc, branch, _ = git(self.proc, self.root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if rc != 0 or branch.strip() != intent["branch"] or self.cfg.branch != intent["branch"]:
            return answer(HALT, f"the landing of {task} was cut short on {intent['branch']}, "
                          "which is not where this lands now. Go back to that branch and "
                          "configuration to finish it")
        if intent["push"] != self.cfg.push:
            return answer(HALT, f"the landing of {task} was cut short on its way to "
                          f"{intent['push'] or 'this clone only'}, which is not where this lands "
                          "now. Finish it with the command that started it (`collect` always "
                          "pushes, `run` only when `push` is set)")
        trailer, remote = f"Rig-Task: {task}", ""
        if self.cfg.push:
            remote = self.remote_tip()
            there = self.commit_with(trailer, f"{tip}..{remote}")
            if there:
                return answer(LANDED, commit=there)
        commit = self.commit_with(trailer, f"{tip}..HEAD")
        if not commit:
            if self.tip() != tip:
                return answer(HALT, f"the landing of {task} was cut short, and no commit on "
                              f"{intent['branch']} names it now. If its change is there under "
                              "another message, or is not wanted, `rig-wb autopilot resume --keep` "
                              "closes it. Only if it is not there, put the branch back to "
                              f"{tip[:12]}, and `rig-wb autopilot run` does it again")
            if self._dirty():
                if (git_out(self.proc, self.root, "write-tree") != intent["tree"]
                        or git(self.proc, self.root, "diff", "--quiet")[0] != 0):
                    return person("this checkout holds changes that are not it")
                git_out(self.proc, self.root, "reset", "--quiet", "--hard", "HEAD")
            why = unwanted(intent)
            return answer(HELD if why else RETRY,
                          why or "it was accepted and is not on the branch")
        made = git_out(self.proc, self.root, "rev-parse", f"{commit}^{{tree}}", f"{commit}^")
        if made.split() != [intent["tree"], tip]:
            return person(f"{commit[:12]} is not what was checked: a commit hook or a person "
                          "changed it")
        if not self.cfg.push:
            return answer(LANDED, commit=commit)
        if self.tip() != commit:
            return person("there are commits on top of it that the autopilot did not make")
        why = unwanted(intent)
        if not why and remote == tip and intent["rules"] == self.rules():
            state, said = self.publish()
            if state == SENT:
                return answer(LANDED, commit=commit)
            if state != OVERTAKEN:
                return answer(HALT, f"{commit[:12]} landed here and {self.cfg.push} refused it or "
                                    f"did not answer: {said}. "
                              + WAY_OUT.format(branch=intent["branch"], tip=tip[:12]), commit)
        if self._dirty():
            return person("this checkout holds changes that are not it")
        git_out(self.proc, self.root, "reset", "--quiet", "--hard", tip)
        return answer(HELD if why else RETRY, why or "it was never sent, and since then the branch "
                      "moved or the rules it was allowed by changed")

    def commit_with(self, trailer: str, where: str = "HEAD") -> str:
        """The commit whose message carries that line, or an empty string."""
        return git_out(self.proc, self.root, "log", "-n", "1", "--format=%H", "--basic-regexp",
                       f"--grep=^{trailer}$", where)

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
        return self._dirty()

    def _dirty(self) -> str:
        dirty = [line for line in
                 git_out(self.proc, self.root, "status", "--porcelain").splitlines()
                 if not line.strip().startswith("?? .rig/")]
        if dirty:
            return (f"{len(dirty)} uncommitted change(s) in this checkout. The autopilot needs a "
                    f"clone nobody else is working in")
        return ""

    # ── the remote, when landings are pushed ────────────────────────────────────────────
    def remote_tip(self) -> str:
        """The remote branch's commit, fetched. RuntimeError when it cannot be read."""
        git_out(self.proc, self.root, "fetch", "--quiet", "--no-tags", self.cfg.push,
                f"refs/heads/{self.cfg.branch}")
        return git_out(self.proc, self.root, "rev-parse", "FETCH_HEAD")

    def follow(self) -> str:
        """Bring this clone's branch up to the remote's. Fast-forward only; returns a problem."""
        name, there = self.cfg.branch, f"{self.cfg.push}/{self.cfg.branch}"
        try:
            remote = self.remote_tip()
            extra = git_out(self.proc, self.root, "log", "--format=%h %s", f"{remote}..HEAD")
            if extra:
                return (f"{name} here has commits {there} does not, starting with "
                        f"{extra.splitlines()[-1][:100]}. The autopilot sends only its own: push "
                        "them, or put the branch back")
            git_out(self.proc, self.root, "merge", "--quiet", "--ff-only", remote)
        except RuntimeError as exc:
            return f"{name} cannot follow {there}: {exc}"
        return ""

    def publish(self) -> tuple[str, str]:
        """Push the branch, never forced: `(what became of it, what git said)`.

        A push can arrive and its answer get lost, so after a failure what counts is what the
        remote has. When that cannot be read either, nobody knows, and nothing may be undone.
        """
        rc, out, err = git(self.proc, self.root, "push", "--quiet", self.cfg.push,
                           f"HEAD:refs/heads/{self.cfg.branch}")
        if rc == 0:
            return SENT, ""
        said = (err or out).strip()[:400] or f"git push exited {rc}"
        try:
            remote = self.remote_tip()
        except RuntimeError:
            return UNKNOWN, said
        if git(self.proc, self.root, "merge-base", "--is-ancestor", "HEAD", remote)[0] == 0:
            return SENT, ""
        behind = git(self.proc, self.root, "merge-base", "--is-ancestor", remote, "HEAD")[0] == 0
        return (REFUSED if behind else OVERTAKEN), said

    # ── the check, and what it has already answered ─────────────────────────────────────
    def check(self, commit: str) -> tuple[str, str]:
        """Run the project's check on a commit, unless its tree already passed this command.
        Returns `passed`, `failed` or `dirty`, and why.

        It runs in a checkout made for it and thrown away. The worktree the change was written
        in keeps its ignored files, and so does this clone, whose `node_modules` a tool would
        find from any directory below it; a check that passes there may be passing on something
        that never lands. The price is that the command has to install what it needs.

        Only a pass is remembered, and only for a whole tree. Skipping the parts a change did
        not touch would need to know what each test reads; the tree is the one key that needs
        no such guess.
        """
        tree = git_out(self.proc, self.root, "rev-parse", f"{commit}^{{tree}}")
        key = json.dumps(self.cfg.check)
        seen = self._note("checked-trees.json")
        if seen.get(tree) == key:
            return "passed", f"tree {tree[:12]} already passed"
        with tempfile.TemporaryDirectory(prefix="rig-check-", ignore_cleanup_errors=True) as made:
            where = pathlib.Path(made).resolve() / self.root.name
            git_out(self.proc, self.root, "worktree", "add", "--quiet", "--detach", str(where),
                    commit)
            try:  # `sweep` clears this up when the process does not live to
                ok, reason = self._run_check(where)
                left = git_out(self.proc, where, "status", "--porcelain") if ok else ""
            finally:
                git(self.proc, self.root, "worktree", "remove", "--force", str(where))
        git(self.proc, self.root, "worktree", "prune")
        if not ok:
            return "failed", reason
        if left:
            return "dirty", ("the check changes files that are not ignored, so what it measured "
                             f"is not what would land: {left.splitlines()[0]}")
        self._keep("checked-trees.json", dict([*seen.items(), (tree, key)][-200:]))
        return "passed", ""

    def sweep(self) -> None:
        """Remove the checkouts of checks that were killed. Only what git says is a worktree of
        this clone, in the place and under the name `check` uses."""
        temp = pathlib.Path(tempfile.gettempdir()).resolve()
        for line in git_out(self.proc, self.root, "worktree", "list", "--porcelain").splitlines():
            where = pathlib.Path(line.removeprefix("worktree "))
            if (line.startswith("worktree ") and where.parent.parent == temp
                    and where.parent.name.startswith("rig-check-")):
                git(self.proc, self.root, "worktree", "remove", "--force", str(where))
                with contextlib.suppress(OSError):
                    where.parent.rmdir()

    def _run_check(self, where: pathlib.Path) -> tuple[bool, str]:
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
        return True, ""

    # ── which changes a verifier has seen ───────────────────────────────────────────────
    def _judged(self, task_id: str, patch: str) -> bool:
        """Whether a verifier passed this change. The first one asked about is the one the run
        itself had verified.

        Written down, because joining the tip moves the base a change is measured from: after
        a crash the altered change would otherwise look like the original.
        """
        seen = self._note("judged.json")
        if task_id not in seen:
            self._keep("judged.json", dict([*seen.items(), (task_id, [patch])][-500:]))
            return True
        return patch in seen[task_id]

    def _record_judged(self, task_id: str, patch: str) -> None:
        seen = self._note("judged.json")
        self._keep("judged.json", {**seen, task_id: [*seen.get(task_id, []), patch]})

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
             stop: Callable[[], str] = lambda: "", source: str = "") -> Landing:
        """Land one task, or say which kind of no it is.

        `approved_patch` is a person's answer to an earlier `held`: it lifts the scope, the
        protected paths and the warnings for exactly the change they were shown, and nothing
        about the gate, the check or `accept`. `source` is the commit another machine
        delivered, kept in the message so that the same delivery never lands twice.
        """
        if not _TASK_ID.match(task_id):
            return Landing(HELD, "the run did not register exactly one rig task, so there is no single "
                                 "result to verify")
        problem = self.branch_problem()
        if problem:
            return Landing(HALT, problem)
        try:
            sessions = 0
            for _ in range(REMOTE_TRIES):
                problem = self.follow() if self.cfg.push else ""
                if problem:
                    return Landing(HALT, problem, sessions=sessions)
                got = self._land(task_id, item_id, approved_patch, stop, source)
                sessions += got.sessions
                if got.outcome != STALE:
                    return dataclasses.replace(got, sessions=sessions)
            return Landing(RETRY, f"{self.cfg.branch} moved on {self.cfg.push} every time this "
                                  "change had been checked", patch=got.patch, sessions=sessions)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            return Landing(HELD, f"could not read or prepare the task: {exc}"[:600])

    def _land(self, task_id: str, item_id: str, approved_patch: str,
              stop: Callable[[], str], source: str) -> Landing:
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
        self._judged(task_id, patch)  # before the merge below moves the base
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
        # 3. did joining alter the change, now or before a crash?
        joined = self._patch(where, tip)
        if not self._judged(task_id, joined) and not (approved and joined == patch):
            if self.judge is None:
                return Landing(HELD, "joining the current tip altered the change, and no "
                                     "verifier is configured to judge it again", patch=joined)
            sessions += 1
            ok, reason = self.judge(task_id, where, tip)
            if not ok:
                return Landing(RETRY, f"after joining the current tip: {reason}", patch=joined,
                               sessions=sessions)
            self._record_judged(task_id, joined)
            approved = False  # the person was shown the change as it was
            why = scope_mod.refusal(self._paths(where, tip), self.cfg.scope, self.cfg.protected)
            if why:
                return Landing(HELD, why, patch=joined, sessions=sessions)
        # 4. the gate, on the joined commit
        rc, text = self.rig("wb", "gate", task_id)
        acceptance = self._load(task_id, "acceptance.json")
        status = LANDING_TASKS.gate_status(acceptance)
        if status not in ("passed", "passed_with_warnings"):
            return Landing(RETRY, f"the acceptance gate is {status}:\n{text[-CHECK_TAIL:]}",
                           patch=joined, sessions=sessions)
        if status == "passed_with_warnings" and not (self.cfg.land_warnings or approved):
            warned = [f"{c.get('name')} ({c.get('detail') or 'no reason given'})"
                      for c in acceptance.get("checks", []) if c.get("status") == "warning"]
            return Landing(HELD, "the acceptance gate passed with warnings: " + "; ".join(warned),
                           patch=joined, sessions=sessions)
        # 5. the project's check, on the joined commit
        head = git_out(self.proc, where, "rev-parse", "HEAD")
        state, reason = self.check(head)
        if state != "passed":
            return Landing(HELD if state == "dirty" else RETRY, reason, patch=joined,
                           sessions=sessions)
        tree = git_out(self.proc, self.root, "rev-parse", f"{head}^{{tree}}")
        reason = stop()
        if reason:
            return Landing(HALT, reason, patch=joined, sessions=sessions)
        # Checking can take an hour, and the branch is not ours alone. Asking again here
        # leaves seconds, not the length of the check, for somebody else to get in between.
        try:
            moved = bool(self.cfg.push) and self.remote_tip() != tip
        except RuntimeError as exc:  # nothing is wrong with the change; the next start goes on
            return Landing(HALT, str(exc), patch=joined, sessions=sessions)
        if moved:
            return Landing(STALE, "", patch=joined, sessions=sessions)
        # 6. accept
        self._keep("landing.json", {"item": item_id, "task_id": task_id, "tip": tip,
                                    "tree": tree, "patch": joined, "approved": approved,
                                    "branch": self.cfg.branch, "push": self.cfg.push,
                                    "rules": self.rules(), "source": source})
        rc, text = self.rig("wb", "accept", task_id)
        if rc != 0:
            self.forget_intent()
            return Landing(HELD, f"`wb accept` refused (exit {rc}):\n{text[-CHECK_TAIL:]}",
                           patch=joined, sessions=sessions)
        # 7. commit exactly what was measured
        staged = git_out(self.proc, self.root, "write-tree")
        if staged != tree or self.tip() != tip:
            return self._undo("HEAD", f"what accept staged ({staged[:12]}) is not what was "
                              f"checked ({tree[:12]}); nothing was committed", joined, sessions)
        subject = " ".join(str(task.get("input") or task_id).split())[:72]
        message = (f"{subject}\n\nRig-Queue: {item_id}\nRig-Task: {task_id}\n"
                   + (f"Rig-Source: {source}\n" if source else "") +
                   f"Rig-Landed-By: {INVOKER} ({self.cfg.scope}"
                   + (", approved by a person" if approved else "") + ")\n")
        done = self.proc.run(["git", "commit", "--quiet", "-F", "-"], cwd=self.root, input=message)
        if done.returncode != 0:
            return self._undo("HEAD", "the commit was refused after accept: "
                              + (done.stderr or done.stdout)[-600:], joined, sessions)
        commit = self.tip()
        # A commit hook may add to what it is given. What nobody checked is not kept, and it
        # has not been pushed.
        made = git_out(self.proc, self.root, "rev-parse", "HEAD^{tree}", "HEAD^")
        if made.split() != [tree, tip]:
            return self._undo(tip, "the commit is not what was checked: a commit hook changed "
                                   "it, so it was undone", joined, sessions)
        self.rig("wb", "record-commit", task_id, commit)
        if self.cfg.push:
            state, said = self.publish()
            if state == OVERTAKEN:
                return dataclasses.replace(
                    self._undo(tip, f"somebody pushed to {self.cfg.branch} first", joined,
                               sessions), outcome=RETRY)
            if state != SENT:
                return Landing(HALT, f"{commit[:12]} landed in this clone and the push was "
                                     f"refused, or not answered: {said}", commit=commit, patch=joined,
                               sessions=sessions)
        return Landing(LANDED, "", commit=commit, patch=joined, sessions=sessions)

    def _undo(self, to: str, why: str, patch: str, sessions: int) -> Landing:
        """Put the branch back after `accept`. The work itself is still on the task's branch."""
        git(self.proc, self.root, "reset", "--hard", to)
        self.forget_intent()
        return Landing(HALT, why, patch=patch, sessions=sessions, spent=True)
