"""A work queue on a git branch, for workers that are not on this machine.

`queue --backend github` keeps its state in issue labels. That cannot carry a dependency or a
cancellation, two workers can both take one issue, and it needs `gh issue`, which a Claude
Code cloud session refuses (its proxy serves REST only). This keeps the same queue as one JSON
file on a branch, and gets mutual exclusion from the one thing every git host already
promises: **a push that is not a fast-forward is refused.**

    read the tip -> change the document -> commit on top of that tip -> push, never forced

Whoever pushes first wins. The other push is refused, reads the new tip and decides again. No
port is opened, no token is issued, and nothing is deleted or force-pushed, which matters
because a cloud session's proxy allows pushes to branches and nothing else.

**A claim is a lease with a number.** A cloud VM can pause for an hour and come back believing
it still holds the work. Its lease has run out by then, someone else holds the next attempt
number, and its late report carries the old one, so it is refused.
"""

from __future__ import annotations

import datetime
import json
import pathlib
import re
from collections.abc import Callable
from typing import Any

from ..ports import Clock, ProcessRunner
from .config import git, git_out

SCHEMA = "rig.autopilot-ledger/v1"
BRANCH = "rig/queue"
FILE = "queue.json"
TRIES = 12

QUEUED, CLAIMED, DELIVERED, LANDED = "queued", "claimed", "delivered", "landed"
FAILED, CANCELLED, HELD = "failed", "cancelled", "held"

_WORKER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


class LedgerError(RuntimeError):
    """The ledger could not be read or written."""


class Refused(LedgerError):
    """The ledger was read, and the answer is no."""


class Ledger:
    def __init__(self, root: pathlib.Path, proc: ProcessRunner, clock: Clock,
                 remote: str = "origin", branch: str = BRANCH) -> None:
        self.root, self.proc, self.clock = root, proc, clock
        self.remote, self.branch = remote, branch

    # ── the document ────────────────────────────────────────────────────────────────────
    def _tip(self) -> str | None:
        rc, out, err = git(self.proc, self.root, "ls-remote", self.remote,
                           f"refs/heads/{self.branch}")
        if rc != 0:
            raise LedgerError(f"cannot reach {self.remote}: {err.strip()[:300]}")
        return out.split()[0] if out.split() else None

    def read(self) -> tuple[str | None, dict[str, Any]]:
        tip = self._tip()
        if tip is None:
            return None, {"schema": SCHEMA, "next_id": 1, "items": []}
        rc, _, err = git(self.proc, self.root, "fetch", "--quiet", "--no-tags", self.remote, tip)
        if rc != 0:
            # Some hosts serve only branch names. The branch may have moved on, which is fine:
            # what matters is that the commit read is the commit written on top of.
            rc, _, err = git(self.proc, self.root, "fetch", "--quiet", "--no-tags", self.remote,
                             f"refs/heads/{self.branch}")
            if rc != 0:
                raise LedgerError(f"cannot fetch {self.branch}: {err.strip()[:300]}")
            tip = git_out(self.proc, self.root, "rev-parse", "FETCH_HEAD")
        try:
            doc = json.loads(git_out(self.proc, self.root, "show", f"{tip}:{FILE}"))
        except ValueError as exc:
            raise LedgerError(f"{self.branch}:{FILE} is not JSON: {exc}") from exc
        if (not isinstance(doc, dict) or doc.get("schema") != SCHEMA
                or not isinstance(doc.get("items"), list) or not isinstance(doc.get("next_id"), int)):
            raise LedgerError(f"{self.branch}:{FILE} is not a {SCHEMA} document")
        return tip, doc

    def update(self, change: Callable[[dict], Any], message: str) -> Any:
        """Apply `change` to the current document and publish it, or raise.

        `change` runs again on every retry, against what the document says by then, so the
        condition it checks and the write it makes are one step as far as anyone else can see.
        """
        for _ in range(TRIES):
            tip, doc = self.read()
            answer = change(doc)
            text = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
            blob = self._plumb(["hash-object", "-w", "--stdin"], text)
            tree = self._plumb(["mktree"], f"100644 blob {blob}\t{FILE}\n")
            parent = ["-p", tip] if tip else []
            commit = self._plumb(["commit-tree", tree, *parent], message + "\n")
            rc, _, err = git(self.proc, self.root, "push", "--quiet", self.remote,
                             f"{commit}:refs/heads/{self.branch}")
            if rc == 0:
                return answer
            if self._tip() == tip:
                # Nobody else moved it, so it was not a lost race.
                raise LedgerError(f"push to {self.branch} was refused: {err.strip()[:300]}")
        raise LedgerError(f"{self.branch} was too busy: {TRIES} attempts lost the race")

    def _plumb(self, args: list[str], text: str) -> str:
        done = self.proc.run(["git", *args], cwd=self.root, input=text)
        if done.returncode != 0:
            raise LedgerError(f"git {args[0]}: {done.stderr.strip()[:300]}")
        return done.stdout.strip()

    # ── what can be done to it ──────────────────────────────────────────────────────────
    def add(self, task: str, depends_on: list[str] | None = None, kind: str = "feature") -> dict:
        def change(doc: dict) -> dict:
            known = {str(i["id"]) for i in doc["items"]}
            deps = [str(d) for d in depends_on or []]
            missing = [d for d in deps if d not in known]
            if missing:
                raise Refused(f"no item {', '.join(missing)} to depend on")
            item = {"id": str(doc["next_id"]), "task": task, "type": kind, "status": QUEUED,
                    "depends_on": deps, "attempt": 0}
            doc["next_id"] += 1
            doc["items"].append(item)
            return dict(item)
        return self.update(change, f"queue: add {task[:60]}")

    def claim(self, worker: str, minutes: int, max_attempts: int = 2) -> dict | None:
        """Take the oldest item that may run, or None when there is none.

        An item whose lease ran out may be taken again. Dependencies are met by `landed`,
        because only then is the earlier work in the branch the next worker starts from.
        """
        if not _WORKER.match(worker):
            raise Refused("a worker name is 1-64 letters, digits, '.', '_' or '-'")
        if not 1 <= minutes <= 24 * 60:
            raise Refused("a lease runs for 1 minute to 24 hours")

        def change(doc: dict) -> dict | None:
            landed = {str(i["id"]) for i in doc["items"] if i["status"] == LANDED}
            for item in doc["items"]:
                expired = item["status"] == CLAIMED and self._expired(item)
                if item["status"] != QUEUED and not expired:
                    continue
                if any(d not in landed for d in item["depends_on"]):
                    continue
                if item["attempt"] >= max_attempts:
                    if expired:
                        item.update(status=FAILED, note="every attempt ran out of time")
                    continue
                item.update(status=CLAIMED, attempt=item["attempt"] + 1, worker=worker,
                            until=self._until(minutes))
                return dict(item)
            return None
        # Nothing to take is the usual answer, and it is not worth a commit.
        # Giving up on an item whose last lease ran out is, or it would stay claimed for ever.
        _, doc = self.read()
        before = json.dumps(doc)
        if change(doc) is None and json.dumps(doc) == before:
            return None
        return self.update(change, f"queue: claimed by {worker}")

    def deliver(self, item_id: str, worker: str, attempt: int, branch: str, head: str,
                claims: dict[str, str]) -> dict:
        """Report a finished run. Refused once the lease has passed to somebody else."""
        if not _SHA.match(head):
            raise Refused("deliver needs the full commit id")

        def change(doc: dict) -> dict:
            item = self._held(doc, item_id, worker, attempt)
            item.update(status=DELIVERED, branch=branch, head=head, claims=claims)
            return dict(item)
        return self.update(change, f"queue: #{item_id} delivered by {worker}")

    def give_up(self, item_id: str, worker: str, attempt: int, reason: str,
                max_attempts: int = 2) -> dict:
        def change(doc: dict) -> dict:
            item = self._held(doc, item_id, worker, attempt)
            self._back(item, reason, max_attempts)
            return dict(item)
        return self.update(change, f"queue: #{item_id} did not finish")

    def settle(self, item_id: str, attempt: int, landed: str = "", reason: str = "",
               max_attempts: int = 2) -> dict:
        """The lander's answer to a delivery: the commit it became, or why it goes back."""
        def change(doc: dict) -> dict:
            item = self._find(doc, item_id)
            if item["status"] != DELIVERED or item["attempt"] != attempt:
                raise Refused(f"#{item_id} is {item['status']} (attempt {item['attempt']})")
            if landed:
                item.update(status=LANDED, landed=landed)
            else:
                self._back(item, reason, max_attempts)
            return dict(item)
        return self.update(change, f"queue: #{item_id} " + ("landed" if landed else "sent back"))

    def hold(self, item_id: str, attempt: int, reason: str) -> dict:
        """A delivery the lander may not land on its own. A person takes it from there."""
        def change(doc: dict) -> dict:
            item = self._find(doc, item_id)
            if item["status"] != DELIVERED or item["attempt"] != attempt:
                raise Refused(f"#{item_id} is {item['status']} (attempt {item['attempt']})")
            item.update(status=HELD, note=reason[:1000])
            return dict(item)
        return self.update(change, f"queue: #{item_id} waits for a person")

    def cancel(self, item_id: str) -> dict:
        def change(doc: dict) -> dict:
            item = self._find(doc, item_id)
            if item["status"] in (LANDED, CANCELLED):
                raise Refused(f"#{item_id} is already {item['status']}")
            # A worker may still be running it. Its delivery will be refused.
            item.update(status=CANCELLED)
            return dict(item)
        return self.update(change, f"queue: #{item_id} cancelled")

    def withdraw(self, item_id: str) -> None:
        """A person undid this item, or gave it up after it was delivered. Unlike `cancel` it
        applies to a landed item too, so that nothing builds on a change that is gone."""
        def change(doc: dict) -> None:
            self._find(doc, item_id).update(status=CANCELLED)
        self.update(change, f"queue: #{item_id} withdrawn")

    # ── helpers ─────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _find(doc: dict, item_id: str) -> dict:
        for item in doc["items"]:
            if str(item["id"]) == str(item_id):
                return item
        raise Refused(f"no item #{item_id}")

    def _held(self, doc: dict, item_id: str, worker: str, attempt: int) -> dict:
        item = self._find(doc, item_id)
        if (item["status"] != CLAIMED or item.get("worker") != worker
                or item["attempt"] != attempt):
            raise Refused(f"#{item_id} is no longer {worker}'s attempt {attempt}: it is "
                          f"{item['status']}, attempt {item['attempt']}")
        return item

    @staticmethod
    def _back(item: dict, reason: str, max_attempts: int) -> None:
        item.update(status=QUEUED if item["attempt"] < max_attempts else FAILED,
                    feedback=reason[:4000])

    def _until(self, minutes: int) -> str:
        when = self.clock.now() + datetime.timedelta(minutes=minutes)
        return when.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")

    def _expired(self, item: dict) -> bool:
        try:
            return datetime.datetime.fromisoformat(str(item.get("until"))) <= self.clock.now()
        except (ValueError, TypeError):
            return True
