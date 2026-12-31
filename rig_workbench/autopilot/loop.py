"""The loop, and every reason it stops.

One thread decides and lands; the runs are separate processes it waits on. Landing is serial
because there is one lander, not because of a lock somebody has to remember to take.

It stops, rather than carrying on with a guess, when: a person said stop, a limit was reached,
several items failed in a row, the branch or the configuration changed under it, or there is
nothing left it may do. Each stop is written to the log with its reason.
"""

from __future__ import annotations

import concurrent.futures as futures
import contextlib
import datetime
import json
import pathlib
import time
from collections.abc import Callable, Iterator

try:
    import fcntl  # POSIX
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

from ..orchestrate import decisions, queueing
from ..orchestrate.batch_surface import LANDING_TASKS
from ..orchestrate.providers import run_provider
from ..ports import Presenter
from . import config, scheduler
from .config import ConfigError
from .lane import HALT, HELD, LANDED, Landing, Lane, as_autopilot
from .ledger import DELIVERED, Ledger
from .lane import RETRY as AGAIN  # here RETRY is a person's answer

#: The two questions the loop puts in the decision inbox, and what each answer does.
LAND = "LAND"
RETRY = "RETRY"
DROP = "DROP"


#: A run has the permissions of whoever started the loop, so it could write these files. The
#: loop ends, and stays ended: otherwise the next start would simply obey the new text.
CHANGED = ".rig/{} changed while the loop was running; read it before `autopilot resume`"


#: A landing that was on record and is not on the branch after all.
WITHDRAWN = "withdrawn"
REVERTED = "reverted"


#: How `landed` marks a queue item, and how it tells its own mark from a person's.
LANDED_NOTE = "landed as "


def standing(rows: list[dict]) -> dict[str, dict]:
    """The landings that are still there, by item, oldest first."""
    found: dict[str, dict] = {}
    for row in rows:
        item = str(row.get("item"))
        if row.get("event") in (LANDED, WITHDRAWN, REVERTED):
            found.pop(item, None)
        if row.get("event") == LANDED:
            found[item] = row
    return found


def log_path(root: pathlib.Path) -> pathlib.Path:
    return config.state_dir(root) / "log.jsonl"


def stop_path(root: pathlib.Path) -> pathlib.Path:
    return config.state_dir(root) / "STOP"


def read_log(lane: Lane) -> list[dict]:
    path = log_path(lane.root)
    if not lane.files.is_file(path):
        return []
    rows = []
    for line in lane.files.read_text(path).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


@contextlib.contextmanager
def single(root: pathlib.Path) -> Iterator[None]:
    """One autopilot per clone. A second one is refused, not queued."""
    path = config.state_dir(root)
    path.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        raise ConfigError("the autopilot needs a POSIX file lock")
    with (path / "lock").open("a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ConfigError("another autopilot is running in this clone") from exc
        yield


class Autopilot:
    def __init__(self, lane: Lane, config_text: str, out: Presenter,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.lane, self.cfg, self.out, self.sleep = lane, lane.cfg, out, sleep
        self.root = lane.root
        self.config_text = config_text
        self.grants = config.read_grants(self.root, lane.files)
        self.started = lane.clock.now()
        self.sessions = self.landings = self.in_a_row = 0
        self.expected_tip = ""
        self.halted = ""
        rows = read_log(lane)
        #: Attempts survive a restart: an item does not get a fresh allowance because the
        #: process did.
        self.attempts: dict[str, int] = {}
        #: The same count, never reset, so that two runs never share a name.
        self.attempts_ever: dict[str, int] = {}
        #: Dispatched, and no record of the end. The lock says no other autopilot has them.
        self.open_runs: list[str] = []
        #: item -> (decision id, the patch the person was shown)
        self.asked: dict[str, tuple[str, str]] = {}
        for row in rows:
            self._replay(row)

    def _replay(self, row: dict) -> None:
        item = str(row.get("item") or "")
        event = row.get("event")
        if event == "dispatched":
            self.attempts[item] = self.attempts.get(item, 0) + 1
            self.attempts_ever[item] = self.attempts_ever.get(item, 0) + 1
            self.open_runs.append(item)
        elif event == "ran":
            self.open_runs = [i for i in self.open_runs if i != item]
        elif event == "asked":
            self.asked[item] = (str(row.get("decision")), str(row.get("patch") or ""))
        elif event in ("answered", LANDED):
            self.asked.pop(item, None)
            if row.get("choice") == RETRY:
                self.attempts[item] = 0

    def record(self, event: str, **fields: object) -> None:
        row = {"at": self.lane.clock.stamp(), "event": event, **fields}
        path = log_path(self.root)
        self.lane.files.mkdir(path.parent)
        self.lane.files.append_line(path, json.dumps(row, ensure_ascii=False))
        self._replay(row)
        item = f" #{fields['item']}" if fields.get("item") else ""
        reason = str(fields.get("reason") or "").splitlines()
        self.out.out(f"[{event}]{item}" + (f" {reason[0]}" if reason else ""))

    # ── why to stop ─────────────────────────────────────────────────────────────────────
    def authority_problem(self) -> str:
        """The person's side: a stop, a changed configuration, a grant that ran out."""
        files = self.lane.files
        if files.is_file(stop_path(self.root)):
            return "stopped: " + files.read_text(stop_path(self.root)).strip()[:200]
        try:
            _, text = config.load(self.root, files)
            if text != self.config_text:
                return CHANGED.format("autopilot.json")
            if config.read_grants(self.root, files) != self.grants:
                return CHANGED.format("autopilot/grants.json")
            if self.cfg.mode == "auto" and self.cfg.operation == config.OP_DEFAULT:
                if not config.valid_grant(config.read_grants(self.root, files), self.cfg,
                                          self.lane.clock):
                    return (f"landing on {self.cfg.branch} needs a person's grant, and none "
                            f"covers scope {self.cfg.scope} now (`rig-wb autopilot grant`)")
        except ConfigError as exc:
            return str(exc)
        return ""

    def limit_problem(self) -> str:
        lim = self.cfg.limits
        minutes = (self.lane.clock.now() - self.started) / datetime.timedelta(minutes=1)
        if minutes >= lim.max_minutes:
            return f"limit: {lim.max_minutes} minutes"
        if self.landings >= lim.max_landings:
            return f"limit: {lim.max_landings} landings"
        if self.in_a_row >= lim.max_consecutive_failures:
            return f"{self.in_a_row} items in a row did not land"
        return ""

    def sessions_left(self) -> int:
        return self.cfg.limits.max_sessions - self.sessions

    def preflight(self) -> str:
        """What has to be true before the first run, so that a later failure means something."""
        problem = (self.may_not_land() or self.finish_interrupted() or self.lane.branch_problem())
        if not problem and self.cfg.push:
            problem = self.lane.follow()
        if problem:
            return problem
        self.lane.sweep()
        if self.cfg.mode == "auto":
            state, reason = self.lane.check("HEAD")
            if state != "passed":
                return (f"{self.cfg.branch} does not pass its own check to begin with (it runs in "
                        f"a fresh checkout, so it has to install what it needs). {reason}")
        self.expected_tip = self.lane.tip()
        return ""

    def finish_interrupted(self) -> str:
        """A landing the last process did not see through: put on record, or given back.

        Asked after `may_not_land`, and only in the mode that lands: finishing a push is
        landing, whoever started it.
        """
        if self.cfg.mode != "auto":
            return ""
        intent, got = self.lane.recover(self._unwanted)
        if got is None:
            return ""
        item = str(intent["item"])
        if got.commit and got.commit != intent.get("recorded"):
            self.landed(item, str(intent["task_id"]), got, bool(intent["approved"]))
        if got.outcome == HALT:
            return got.reason
        if got.outcome != LANDED and intent.get("recorded"):
            self.record(WITHDRAWN, item=item)
        if got.outcome == AGAIN and self._item(item) and queueing.queue_requeue(item, got.reason):
            self.record("requeued", item=item, reason=got.reason)
        elif got.outcome == HELD:
            self.record("dropped", item=item, reason=got.reason)
        self.lane.forget_intent()
        return ""

    def _unwanted(self, intent: dict) -> str:
        """Why the item of a landing that was cut short is no longer to land, if it is not: a
        person cancelled it or sent it back meanwhile. LedgerError when that cannot be read."""
        item, task_id = str(intent["item"]), str(intent["task_id"])
        if item.startswith("shared-"):
            ident = item.removeprefix("shared-")
            ledger = Ledger(self.root, self.lane.proc, self.lane.clock, str(intent["push"]))
            row = next((i for i in ledger.read()[1]["items"] if str(i["id"]) == ident), {})
            # This delivery, not a later attempt another clone sent for.
            wanted = row.get("status") == DELIVERED and row.get("head") == intent["source"]
        else:
            row = self._item(item) or {}
            # `queue done` by hand keeps the task and changes the note.
            wanted = row.get("status") == "done" and (
                row.get("run") == self._run_name(item)
                or (row.get("task_id") == task_id
                    and str(row.get("note")).startswith(LANDED_NOTE)))
        return "" if wanted else f"#{item} is {row.get('status', 'gone')} in its queue by now"

    def may_not_land(self) -> str:
        """Everything a person may have changed since the last landing. The operation policy is
        a file in the branch, so somebody can push a new one while the loop runs."""
        return self.authority_problem() or self.policy_problem()

    def keep(self, tell: Callable[[str, str], None]) -> tuple[str, bool]:
        """A person closes a landing that was cut short: `(item, whether it did land)`.

        `tell(item, remote)` takes a delivery that will not land out of the shared queue. It
        goes first: were it to fail after the landing is forgotten, the item would come back.
        """
        intent, there = self.lane.close()
        item = str(intent.get("item") or "")
        if item and not there and not self._item(item):
            tell(item, str(intent["push"]))
        if item and there:
            if self._item(item):
                queueing.queue_set_status("local", item, "done", "closed by a person", {},
                                          str(intent["task_id"]))
        elif item:
            if intent.get("recorded"):
                self.record(WITHDRAWN, item=item)
            if self._item(item):  # cancelled, so that nothing that depends on it starts
                self._drop(item)
        self.record("closed", item=item)
        self.lane.forget_intent()
        return item, there

    def policy_problem(self) -> str:
        """What this repository's own operation table says about landing here."""
        if self.cfg.mode != "auto":
            return ""
        tier, source = self._tier()
        if self.cfg.operation == config.OP_INTEGRATION and tier != "reversible":
            return (f"this repository's policy makes {self.cfg.operation} {tier} ({source}), "
                    "so a person lands here")
        if tier == "irreversible":
            return f"{self.cfg.operation} is irreversible here ({source}); a person lands"
        return ""

    def _tier(self) -> tuple[str, str]:
        rc, text = self.lane.rig("wb", "operation", self.cfg.operation, "--json")
        try:
            row = json.loads(text)
            return str(row["tier"]), str(row["source"])
        except (ValueError, KeyError, TypeError):
            return "irreversible", f"the policy could not be read (exit {rc})"

    # ── asking a person ─────────────────────────────────────────────────────────────────
    def ask(self, item: str, question: str, options: list[dict[str, str]], recommended: str,
            evidence: list[str], patch: str = "", task_id: str = "") -> None:
        if item in self.asked:
            return
        state = decisions.raise_decision(
            self.root, question=question[:decisions.MAX_QUESTION], options=options,
            recommended=recommended, klass="policy_reserved", evidence=evidence,
            blocks_queue=[item], task_id=task_id or None, source=config.INVOKER)
        self.record("asked", item=item, decision=state["id"], patch=patch, reason=question)

    def read_answers(self) -> None:
        """Act on what people answered since the last pass."""
        for item, (did, patch) in list(self.asked.items()):
            try:
                state = decisions.get(self.root, did)
            except decisions.DecisionError:
                continue
            if state["status"] == decisions.OPEN:
                continue
            choice = state["choice"] if state["status"] == decisions.ANSWERED else DROP
            if choice == LAND and self.cfg.mode != "auto":
                continue  # nothing lands in this mode; the answer keeps
            self.record("answered", item=item, decision=did, choice=choice,
                        by=(state.get("answer") or {}).get("by"))
            if choice == LAND:
                row = self._item(item)
                if row and self._ours(row) and self._steady():
                    self.settle(row, approved_patch=patch)
                if self.halted:
                    return
            elif choice == RETRY:
                queueing.queue_requeue(item, (self._item(item) or {}).get("feedback") or "")
            else:
                self._drop(item)

    def gone(self, item: str) -> None:
        """A person undid this landing. What depends on it must not start as if it were there."""
        if self._item(item):
            self._drop(item)

    def _drop(self, item: str) -> None:
        if (self._item(item) or {}).get("status") == "done":
            # It ran, and a person said its result does not land. `cancel` keeps "never ran"
            # and "ran" apart, so the item is moved to the state that says it ran.
            queueing.queue_set_status("local", item, "failed", "a person chose not to land it", {})
        queueing.queue_cancel("local", item, {})
        self.record("dropped", item=item)

    # ── the queue ───────────────────────────────────────────────────────────────────────
    def _items(self) -> list[dict]:
        return [i for i in queueing._local_load()["items"] if isinstance(i, dict)]

    def _item(self, item: str) -> dict | None:
        return next((i for i in self._items() if str(i.get("id")) == item), None)

    def _run_name(self, item: str) -> str:
        """This item's current attempt, as `wb new` records it on the task it creates."""
        return f"{item}.{self.attempts_ever.get(item, 0)}"

    def _landed(self, row: dict) -> bool:
        task_id = self.lane.task_of(self._run_name(str(row.get("id"))))
        path = self.root / ".rig" / "runs" / task_id / "task.json"
        if not task_id or not self.lane.files.is_file(path):
            return False
        try:
            return json.loads(self.lane.files.read_text(path)).get("status") in (
                "accepted", "discarded")
        except (OSError, ValueError):
            return False

    def _ours(self, row: dict) -> bool:
        """Whether this status is what the item's latest attempt reported. A status somebody
        set by hand, or that belongs to an attempt since replaced, carries no such name."""
        item = str(row.get("id"))
        return (item in self.attempts and item not in self.open_runs
                and row.get("run") == self._run_name(item))

    def _run_ended(self, item: str, note: str) -> None:
        """Our run is over and said nothing. The queue refuses this if the item is not ours."""
        if (self._item(item) or {}).get("status") == "running":
            queueing.queue_set_status("local", item, "failed", note, {"run": self._run_name(item)})

    def finished(self) -> list[dict]:
        """Items this autopilot ran, whose result nobody has settled yet.

        Only its own: an item a person ran or marked by hand is theirs to accept. Results are
        landed in `auto` alone; a failed run is sent back in every mode that runs things.
        """
        states = ("done", "failed") if self.cfg.mode == "auto" else ("failed",)
        return [i for i in self._items() if i.get("status") in states
                and self._ours(i) and str(i.get("id")) not in self.asked and not self._landed(i)]

    def recover(self) -> None:
        """Items an earlier autopilot started and never saw the end of."""
        for item in self.open_runs:
            self._run_ended(item, "the autopilot that ran this stopped before it ended")
            self.record("ran", item=item, reason="recovered after a restart")

    def again(self, row: dict, reason: str) -> None:
        """Another attempt with the reason attached, or a person once the allowance is used."""
        item = str(row["id"])
        self.in_a_row += 1
        if self.attempts.get(item, 0) < self.cfg.limits.max_attempts:
            if queueing.queue_requeue(item, reason):
                self.record("requeued", item=item, reason=reason)
            return
        queueing.queue_requeue(item, reason)
        self.ask(item, f"#{item} did not land after {self.attempts.get(item, 0)} attempts: "
                       f"{str(row.get('task'))[:200]}. What now?",
                 [{"key": RETRY, "label": "try again with a fresh allowance"},
                  {"key": DROP, "label": "take it out of the queue"}], RETRY,
                 [reason[:500]])

    def landed(self, item: str, task_id: str, got: Landing, by_person: bool = False) -> None:
        """Put a landing on record. One the remote refused stays open, to be finished later."""
        self.landings += 1
        self.expected_tip = got.commit
        if self._item(item):
            # A dependent reads this link to see whether the result was accepted, so it has to
            # name the task that landed, whatever the transcript last mentioned.
            queueing.queue_set_status("local", item, "done", f"{LANDED_NOTE}{got.commit[:12]}", {},
                                      task_id)
        self.record(LANDED, item=item, task_id=task_id, commit=got.commit, patch=got.patch,
                    branch=self.cfg.branch, push=self.cfg.push, operation=self.cfg.operation)
        LANDING_TASKS.audit(self.root, {
            "ts": self.lane.clock.stamp(), "action": "autopilot_landed", "task_id": task_id,
            "commit": got.commit, "branch": self.cfg.branch, "scope": self.cfg.scope,
            "operation": self.cfg.operation, "approved_by_person": by_person})
        if got.outcome == LANDED:
            self.lane.forget_intent()
        else:
            self.lane.recorded(got.commit)

    def settle(self, row: dict, approved_patch: str = "") -> None:
        """Decide one finished item: land it, send it back, or ask."""
        item = str(row["id"])
        if row.get("status") == "failed":
            self.again(row, str(row.get("note") or "the run failed verification"))
            return
        task_id = self.lane.task_of(self._run_name(item))

        def stop() -> str:
            taken = not self._ours(self._item(item) or {})
            return self.may_not_land() or (f"#{item} was changed by hand meanwhile" if taken else "")
        got: Landing = self.lane.land(task_id, item, approved_patch, stop=stop)
        self.sessions += got.sessions
        if got.outcome == LANDED:
            self.in_a_row = 0
            self.landed(item, task_id, got, bool(approved_patch))
        elif got.outcome == HALT:
            self.halted = got.reason
            if got.commit:  # committed here, refused by the remote: on record, and not hidden
                self.landed(item, task_id, got, bool(approved_patch))
            elif got.spent and queueing.queue_requeue(item, got.reason):
                self.record("requeued", item=item, reason=got.reason)
        elif got.outcome == HELD:
            self.ask(item, f"#{item} may not land on its own: {got.reason[:400]}",
                     [{"key": LAND, "label": "land it: I have read this change"},
                      {"key": DROP, "label": "do not land it, and take it out of the queue"}],
                     DROP, [f"task {task_id}", f"read it with `rig-wb wb diff {task_id}`"],
                     patch=got.patch, task_id=task_id)
        else:
            self.again(row, got.reason)

    # ── choosing and running ────────────────────────────────────────────────────────────
    def pick(self, slots: int, running: list[str]) -> list[dict]:
        runnable, held = queueing.resolve_dependencies()
        runnable = [r for r in runnable if str(r["id"]) not in running]
        if not runnable or slots < 1:
            return []
        by_id = {str(i["id"]): i for i in self._items()}
        held = [{**by_id.get(str(h["id"]), {}), **h} for h in held]
        brief = scheduler.brief(runnable, running, held, read_log(self.lane)[-15:], slots,
                                self.sessions_left())
        ids = scheduler.fifo(brief)
        if self.cfg.scheduler == "model" and len(runnable) > 1:
            self.sessions += 1
            rc, text = run_provider(self.cfg.judge, "verifier", scheduler.prompt(brief),
                                    {"provider_cmd": self.cfg.provider_cmd,
                                     "env": as_autopilot(self.lane.env),
                                     "timeout": self.cfg.limits.session_timeout_minutes * 60},
                                    persona="scheduler")
            chosen, problem = scheduler.parse_orders(text, brief)
            if rc != 0 or problem:
                self.record("schedule_fallback", reason=problem or f"the scheduler exited {rc}")
            else:
                ids = chosen
        return [by_id[i] for i in ids]

    def supply(self) -> bool:
        """Turn collected evidence into queue items, when the repository asked for that."""
        if self.cfg.supply != "candidates":
            return False
        rc, text = self.lane.rig("wb", "issue-candidates", "--json")
        try:
            rows = json.loads(text)["candidates"] if rc == 0 else []
        except (ValueError, KeyError, TypeError):
            rows = []
        known = " ".join(str(i.get("task")) for i in self._items())
        added = 0
        for row in rows:
            key = str(row.get("key") or "")
            if not key or f"[{key}]" in known or added >= self.cfg.max_parallel:
                continue
            evidence = "; ".join(str(e) for e in (row.get("evidence") or [])[:5])
            made = queueing.queue_add("local", f"[{key}] {row.get('title')} (evidence: {evidence})"
                                      [:1000], {})
            self.record("supplied", item=str(made["id"]), reason=key)
            added += 1
        return added > 0

    # ── the loop ────────────────────────────────────────────────────────────────────────
    def run(self, watch: bool = False, poll_seconds: float = 30.0) -> str:
        """Run until there is a reason to stop, and return it."""
        problem = self.preflight()
        if problem:
            self.record("refused", reason=problem)
            return problem
        if self.cfg.mode == "manual":
            picks = self.pick(self.cfg.max_parallel, [])
            for row in picks:
                self.out.out(f"next: #{row['id']} {row.get('task')}")
            return "manual: nothing was started"
        self.recover()
        self.record("started", mode=self.cfg.mode, branch=self.cfg.branch, scope=self.cfg.scope)
        running: dict[futures.Future, str] = {}
        why = ""
        with futures.ThreadPoolExecutor(max_workers=self.cfg.max_parallel) as pool:
            while True:
                why = why or self.halted or self.authority_problem() or self.limit_problem()
                if not why:
                    self.read_answers()
                    self._settle_finished()
                    why = self.halted
                if not why and not self.limit_problem():
                    # A run is two sessions; one that cannot be verified is not started.
                    room = min(self.cfg.max_parallel - len(running),
                               self.sessions_left() // 2)
                    picks = self.pick(room, list(running.values()))
                    if not picks and not running and room > 0 and self.supply():
                        continue
                    for row in picks:
                        item = str(row["id"])
                        self.sessions += 2
                        self.record("dispatched", item=item, reason=str(row.get("task"))[:200])
                        running[pool.submit(self.lane.run_item, item, self._run_name(item))] = item
                    if not running and not picks and not self.halted:
                        if self.sessions_left() < 2:
                            why = f"limit: {self.cfg.limits.max_sessions} sessions"
                        elif not watch:
                            why = "nothing left to run"
                        else:
                            self.sleep(poll_seconds)
                            continue
                if not running:
                    if why or self.halted or self.limit_problem():
                        why = why or self.halted or self.limit_problem()
                        break
                    continue
                # Work already started is allowed to finish; nothing new starts after a stop.
                done, _ = futures.wait(running, timeout=5.0,
                                       return_when=futures.FIRST_COMPLETED)
                for future in done:
                    item = running.pop(future)
                    error = future.exception()
                    self._run_ended(item, "the run ended without a result")
                    self.record("ran", item=item, reason=str(error)[:300] if error else "")
        if "changed while the loop was running" in why:
            self.lane.files.write_text(stop_path(self.root), why + "\n")
        self.record("stopped", reason=why, landings=self.landings, sessions=self.sessions)
        return why

    def _settle_finished(self) -> None:
        for row in self.finished():
            if (self.halted or self.authority_problem() or self.limit_problem()
                    or not self._steady()):
                return
            self.settle(row)

    def _steady(self) -> bool:
        """Whether the branch is where the loop left it. If not, `halted` says why."""
        if self.cfg.push:
            # Other people land here too. What the remote says is where this clone goes, and
            # anything this clone has that the remote does not stops the loop.
            self.halted = self.lane.follow()
            if self.halted:
                return False
            self.expected_tip = self.lane.tip()
        tip = self.lane.tip()
        if self.cfg.mode == "auto" and tip != self.expected_tip:
            self.halted = f"{self.cfg.branch} moved to {tip[:12]} and the autopilot did not move it"
        return not self.halted
