"""Running on another machine, landing on this one.

    worker (a cloud session, many)          lander (one clone)
      claim one item from the ledger
      run it in its own clone
      push the result to its own branch
      deliver: branch and commit id   --->  fetch exactly that commit
      end                                   `wb import` it: rig's own gate starts from nothing
                                            an independent verifier answers the gate
                                            the landing lane, unchanged
                                            push the branch, settle the ledger

A worker takes one item and ends. Nothing has to stay awake between items, so a VM that pauses
when idle has nothing to lose but the one lease it holds.

**The worker's verdict decides nothing.** Its gate result travels as a claim. What lands is
what this clone's gate, verifier and check said about the commit that arrived.
"""

from __future__ import annotations

import json
import pathlib
import re

from ..orchestrate import queueing
from ..orchestrate.batch_surface import LANDING_TASKS
from ..ports import Presenter
from .config import Config, git, git_out
from .judge import judge_task
from .lane import HALT, LANDED, RETRY, Landing, Lane
from .ledger import DELIVERED, Ledger, LedgerError, Refused
from .ledger import LANDED as IN_LEDGER_LANDED
from .loop import Autopilot, read_log, standing

RESULT_PREFIX = "claude/rig-"


def follow(lane: Lane, remote: str) -> None:
    """Put this clone on the landing branch as the remote has it. Fast-forward only."""
    branch = lane.cfg.branch
    git_out(lane.proc, lane.root, "fetch", "--quiet", "--no-tags", remote, f"refs/heads/{branch}")
    if git(lane.proc, lane.root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0]:
        git_out(lane.proc, lane.root, "checkout", "--quiet", "-b", branch, "FETCH_HEAD")
    else:
        git_out(lane.proc, lane.root, "checkout", "--quiet", branch)
        git_out(lane.proc, lane.root, "merge", "--quiet", "--ff-only", "FETCH_HEAD")
    problem = lane.branch_problem()
    if problem:
        raise Refused(problem)


def work_once(lane: Lane, ledger: Ledger, worker: str, lease_minutes: int,
              out: Presenter) -> str:
    """Claim one item, run it, push it, report it. Returns what happened, in one line."""
    cfg = lane.cfg
    most = cfg.limits.max_attempts
    follow(lane, ledger.remote)
    item = ledger.claim(worker, lease_minutes, most)
    if item is None:
        return "nothing to take"
    ident, attempt = str(item["id"]), int(item["attempt"])
    out.out(f"claimed #{ident} (attempt {attempt}): {item['task']}")
    local = queueing.queue_add("local", item["task"], {})
    if item.get("feedback"):
        queueing.queue_requeue(local["id"], item["feedback"])
    queue_run = f"{local['id']}.1"
    # Ends before the lease does, so that this worker is still the one who may say so.
    rc, text = lane.run_item(str(local["id"]), queue_run, timeout=lease_minutes * 54)
    row = next(i for i in queueing._local_load()["items"] if i["id"] == local["id"])
    task_id = lane.task_of(queue_run)
    try:
        if row.get("status") != "done" or not task_id:
            reason = (text if rc == 124 else str(row.get("note") or "")
                      or "the run registered no single rig task")
            ledger.give_up(ident, worker, attempt, reason, most)
            return f"#{ident} did not finish: {reason}"
        head = git_out(lane.proc, lane.root, "rev-parse", f"refs/heads/rig/{task_id}^{{commit}}")
        # A new branch for every attempt, so a late push cannot land on somebody else's.
        branch = f"{RESULT_PREFIX}{ident}-{attempt}"
        git_out(lane.proc, lane.root, "push", "--quiet", ledger.remote,
                f"{head}:refs/heads/{branch}")
        acc = json.loads(lane.files.read_text(lane.root / ".rig" / "runs" / task_id
                                              / "acceptance.json"))
        ledger.deliver(ident, worker, attempt, branch, head, {"gate": str(acc.get("status"))})
        return f"#{ident} delivered on {branch}"
    except Refused as exc:
        return f"#{ident} was not delivered: {exc}"


def collect(lane: Lane, ledger: Ledger, out: Presenter, pilot: Autopilot) -> list[tuple[str, str]]:
    """Land every delivery, one at a time. Returns `(item, what happened)`.

    `pilot` is what a local run answers to: the person's stop and grant, asked before each
    delivery and again just before `accept`, the limits, and the log a landing is undone from.
    """
    follow(lane, ledger.remote)
    results: list[tuple[str, str]] = []
    _, doc = ledger.read()
    rows = read_log(lane)
    undone = {r.get("commit") for r in rows if r.get("event") == LANDED} - {
        r.get("commit") for r in standing(rows).values()}
    for item in doc["items"]:
        if item["status"] == IN_LEDGER_LANDED and item.get("landed") in undone:
            ledger.withdraw(str(item["id"]))  # reverted here, and the queue was not told then
    for item in [i for i in doc["items"] if i["status"] == DELIVERED]:
        ident, attempt = str(item["id"]), int(item["attempt"])
        reason = pilot.may_not_land()
        if reason:
            raise Refused(reason)
        # One session judges the delivery, and one more if joining the tip alters it.
        reason = pilot.limit_problem() or ("" if pilot.sessions_left() > 1 else "limit: sessions")
        if reason:
            out.out(f"#{ident} and what follows it wait for the next collect ({reason})")
            break
        what = _collect_one(lane, ledger, item, pilot)
        pilot.in_a_row = 0 if what.startswith("landed") else pilot.in_a_row + 1
        out.out(f"#{ident} (attempt {attempt}): {what}")
        results.append((ident, what))
        if what.startswith("stopped"):
            break
    return results


def _collect_one(lane: Lane, ledger: Ledger, item: dict, pilot: Autopilot) -> str:
    cfg: Config = lane.cfg
    ident, attempt, head = str(item["id"]), int(item["attempt"]), str(item["head"])
    proc, root, most = lane.proc, lane.root, cfg.limits.max_attempts

    def stop() -> str:
        """Asked again before `accept`: checking takes long enough for somebody to cancel."""
        try:
            now = next((i for i in ledger.read()[1]["items"] if str(i["id"]) == ident), {})
        except LedgerError as exc:
            return str(exc)  # the delivery stays delivered, for the next collect
        if now.get("status") != DELIVERED or now.get("attempt") != attempt:
            return f"#{ident} is {now.get('status', 'gone')} in the shared queue by now"
        return pilot.may_not_land()
    reason = stop()
    if reason:
        return f"left alone: {reason}"
    earlier = lane.commit_with(f"Rig-Source: {head}", lane.remote_tip())
    if earlier:
        # It landed, and the ledger was not told: that push failed, or the process ended.
        rows = read_log(lane)
        if standing(rows).get(f"shared-{ident}", {}).get("commit") != earlier:
            if any(r.get("event") == LANDED and r.get("commit") == earlier for r in rows):
                ledger.withdraw(ident)
                return "it landed earlier and was reverted since"
            pilot.landed(f"shared-{ident}", "", Landing(LANDED, "", commit=earlier))
        ledger.settle(ident, attempt, landed=earlier)
        return f"landed earlier as {earlier[:12]}"
    git_out(proc, root, "fetch", "--quiet", "--no-tags", ledger.remote,
            f"refs/heads/{item['branch']}")
    if git_out(proc, root, "rev-parse", "FETCH_HEAD") != head:
        ledger.settle(ident, attempt, reason="the branch moved after it was delivered",
                      max_attempts=most)
        return "sent back: the branch is not at the commit that was delivered"
    rc, text = lane.rig("wb", "import", "--head", head, "--base", cfg.branch, "--type",
                        str(item.get("type") or "feature"), "--producer", "rig-autopilot",
                        "--producer-run-id", f"{ident}-{attempt}", "--input", str(item["task"]),
                        "--producer-claim", f"gate={item.get('claims', {}).get('gate')}")
    # The labelled line: `import` also lists similar tasks, and those are other people's work.
    named = re.search(r"^task_id: (\S+)$", text, re.M)
    task_id = named.group(1) if named else ""
    if rc != 0 or not task_id:
        ledger.settle(ident, attempt, reason=f"import refused: {text[-1500:]}", max_attempts=most)
        return "sent back: the change could not be imported"
    task = json.loads(lane.files.read_text(root / ".rig" / "runs" / task_id / "task.json"))
    where = pathlib.Path(task["worktree_path"])
    # From where the worker started, not from today's tip: work that landed meanwhile is not
    # something this change removed.
    pilot.sessions += 1
    ok, reason = judge_task(lane, cfg, task_id, where, LANDING_TASKS.effective_base(root, task))
    if not ok:
        ledger.settle(ident, attempt, reason=reason, max_attempts=most)
        return f"sent back: {reason}"
    got = lane.land(task_id, f"shared-{ident}", stop=stop, source=head)
    pilot.sessions += got.sessions
    if got.commit:
        pilot.landed(f"shared-{ident}", task_id, got)
    if got.outcome == LANDED:
        ledger.settle(ident, attempt, landed=got.commit)
        return f"landed as {got.commit[:12]}"
    if got.outcome == RETRY and got.spent:
        # Nothing is wrong with the delivery. It stays where it is for the next collect.
        return f"stopped: {got.reason}"
    if got.outcome == RETRY:
        ledger.settle(ident, attempt, reason=got.reason, max_attempts=most)
        return f"sent back: {got.reason.splitlines()[0]}"
    if got.outcome == HALT:
        return f"stopped: {got.reason.splitlines()[0]}"
    ledger.hold(ident, attempt, f"{task_id}: {got.reason}")
    return f"waits for a person ({task_id}): {got.reason.splitlines()[0]}"
