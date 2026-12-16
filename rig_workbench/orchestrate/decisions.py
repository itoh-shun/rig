"""The decision inbox: questions a run needs a person for, kept outside the conversation.

An orchestrating session that fans work out to parallel workers gets every "which way?"
back as a line in its own transcript. There it competes with progress reports, it is lost
when the context is compacted, and nobody finds it without reading the whole session. The
more work runs in parallel, the more of these there are and the easier each is to miss.

This module takes them out of the conversation. A worker that reaches a decision appends
one record to `.rig/decisions.jsonl` in the main checkout — shared by every worktree — and
names the queue items that cannot go on without it. The orchestrator keeps only the id. A
person answers from `wb decision` or from Mission Control, and the next `queue go`
releases what was waiting and hands the answer to the run that resumes.

**Triage follows the `proceed-on-recommendation` policy.** Every request carries a
recommendation, never a blank question. Its class says what kind of decision it is:

    reversible       can be undone, does not change direction: proceeds on the
                     recommendation at once and is kept for review afterwards
    direction        problem choice, design, an API contract, a dependency
    irreversible     cannot be taken back
    policy_reserved  an operation the policy keeps for a person (merge, publishing, ...)
    unclassified     the worker could not tell

Only `reversible` proceeds on its own. Everything else waits, `unclassified` included: an
operation rig cannot classify is treated as one it cannot undo, as `wb operation` does.
rig cannot check that the worker classified honestly; it records what was declared, and a
person reviewing an auto-proceeded decision can still override it.

**The ledger is append-only.** Each line is an event (`raised`, `answered`,
`acknowledged`, `withdrawn`); the state is the fold of those events. Two people answering
the same decision at once both append, the first answer in the file wins, and the second
is reported as refused rather than silently replacing it. A line that does not parse is
counted and reported, never dropped quietly.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import secrets
from collections.abc import Iterable, Sequence
from typing import Any

from ..ports import Clock, FileStore
from ..ports.local import LOCAL_FILES, SYSTEM_CLOCK

SCHEMA = "rig.decision-inbox/v1"
REQUEST_SCHEMA = "rig.decision-request/v1"

CLASSES = ("reversible", "direction", "irreversible", "policy_reserved", "unclassified")
AUTO_PROCEED = frozenset({"reversible"})

OPEN = "open"
AUTO_PROCEEDED = "auto_proceeded"
ANSWERED = "answered"
WITHDRAWN = "withdrawn"

_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_ID = re.compile(r"^d-[0-9a-f]{8}$")
_QUEUE_ID = re.compile(r"^[0-9]{1,9}$")
MAX_QUESTION = 2000
MAX_LABEL = 300
MAX_EVIDENCE = 20
MAX_NOTE = 2000


class DecisionError(ValueError):
    """A request or answer rig refuses to record."""


def ledger_path(root: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(root) / ".rig" / "decisions.jsonl"


def is_decision_id(value: str) -> bool:
    return bool(_ID.fullmatch(str(value)))


# ---------------------------------------------------------------------------- validation

def parse_option(spec: str) -> dict[str, str]:
    """`KEY=label` from the command line."""
    key, sep, label = str(spec).partition("=")
    if not sep:
        raise DecisionError(f"option {spec!r} must be KEY=label")
    return {"key": key.strip(), "label": label.strip()}


def _options(raw: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for opt in raw:
        key = str(opt.get("key", "")).strip()
        label = str(opt.get("label", "")).strip()
        if not _KEY.fullmatch(key):
            raise DecisionError(f"option key {key!r} must be 1-32 letters, digits, '-' or '_'")
        if not label or len(label) > MAX_LABEL:
            raise DecisionError(f"option {key}: the label must be 1-{MAX_LABEL} characters")
        if key in seen:
            raise DecisionError(f"option key {key!r} appears twice")
        seen.add(key)
        out.append({"key": key, "label": label})
    if len(out) < 2:
        raise DecisionError("a decision needs at least two options; one option is not a choice")
    return out


def _queue_ids(raw: Iterable[str | int]) -> list[str]:
    out: list[str] = []
    for value in raw:
        text = str(value).strip().lstrip("#")
        if not _QUEUE_ID.fullmatch(text):
            raise DecisionError(f"queue id {value!r} must be a local queue number")
        if text not in out:
            out.append(text)
    return out


# ---------------------------------------------------------------------------- writing

def raise_decision(root: pathlib.Path, *, question: str, options: Sequence[dict[str, str]],
                   recommended: str, klass: str, evidence: Sequence[str] = (),
                   blocks_queue: Iterable[str | int] = (), task_id: str | None = None,
                   source: str | None = None, files: FileStore = LOCAL_FILES,
                   clock: Clock = SYSTEM_CLOCK) -> dict[str, Any]:
    """Record a decision request and return its state after triage."""
    question = str(question or "").strip()
    if not question or len(question) > MAX_QUESTION:
        raise DecisionError(f"the question must be 1-{MAX_QUESTION} characters")
    opts = _options(options)
    if recommended not in {o["key"] for o in opts}:
        raise DecisionError(
            f"the recommendation {recommended!r} is not one of the options; a request always "
            f"names the option the worker would take")
    if klass not in CLASSES:
        raise DecisionError(f"class {klass!r} is not one of: {', '.join(CLASSES)}")
    ev = [str(e).strip() for e in evidence if str(e).strip()]
    if len(ev) > MAX_EVIDENCE:
        raise DecisionError(f"at most {MAX_EVIDENCE} evidence lines")
    at = clock.stamp()
    seed = f"{at}\n{question}\n{source or ''}\n{secrets.token_hex(8)}"
    decision_id = "d-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]
    event = {"event": "raised", "schema": REQUEST_SCHEMA, "id": decision_id, "at": at,
             "question": question, "options": opts, "recommended": recommended,
             "class": klass, "evidence": ev, "blocks_queue": _queue_ids(blocks_queue),
             "task_id": task_id or None, "source": source or None}
    files.append_line(ledger_path(root), json.dumps(event, ensure_ascii=False))
    return get(root, decision_id, files=files)


def answer(root: pathlib.Path, decision_id: str, *, choice: str | None = None,
           recommended: bool = False, by: str = "unknown", note: str = "",
           files: FileStore = LOCAL_FILES, clock: Clock = SYSTEM_CLOCK) -> dict[str, Any]:
    """Answer an open decision, or override one that proceeded on its recommendation."""
    current = get(root, decision_id, files=files)
    if current["status"] not in (OPEN, AUTO_PROCEEDED):
        raise DecisionError(f"{decision_id} is {current['status']}; only an open or "
                            f"auto-proceeded decision can be answered")
    if recommended:
        choice = current["recommended"]
    if choice not in {o["key"] for o in current["options"]}:
        raise DecisionError(f"{choice!r} is not an option of {decision_id}: "
                            + ", ".join(o["key"] for o in current["options"]))
    event = {"event": "answered", "id": decision_id, "at": clock.stamp(), "choice": choice,
             "by": by, "note": str(note or "").strip()[:MAX_NOTE]}
    files.append_line(ledger_path(root), json.dumps(event, ensure_ascii=False))
    after = get(root, decision_id, files=files)
    answer_rec = after.get("answer") or {}
    if answer_rec.get("at") != event["at"] or answer_rec.get("by") != by \
            or answer_rec.get("choice") != choice:
        raise DecisionError(f"{decision_id} was answered by {answer_rec.get('by')} "
                            f"({answer_rec.get('choice')}) before this answer landed; "
                            f"theirs stands")
    return after


def acknowledge(root: pathlib.Path, decision_id: str, *, by: str = "unknown",
                files: FileStore = LOCAL_FILES, clock: Clock = SYSTEM_CLOCK) -> dict[str, Any]:
    """Mark an auto-proceeded decision as reviewed, keeping the recommendation."""
    current = get(root, decision_id, files=files)
    if current["status"] != AUTO_PROCEEDED or current["reviewed"]:
        raise DecisionError(f"{decision_id} is not an auto-proceeded decision awaiting review")
    event = {"event": "acknowledged", "id": decision_id, "at": clock.stamp(), "by": by}
    files.append_line(ledger_path(root), json.dumps(event, ensure_ascii=False))
    return get(root, decision_id, files=files)


def withdraw(root: pathlib.Path, decision_id: str, *, by: str = "unknown", note: str = "",
             files: FileStore = LOCAL_FILES, clock: Clock = SYSTEM_CLOCK) -> dict[str, Any]:
    """Take back a question that no longer needs an answer."""
    current = get(root, decision_id, files=files)
    if current["status"] != OPEN:
        raise DecisionError(f"{decision_id} is {current['status']}; only an open one can be withdrawn")
    event = {"event": "withdrawn", "id": decision_id, "at": clock.stamp(), "by": by,
             "note": str(note or "").strip()[:MAX_NOTE]}
    files.append_line(ledger_path(root), json.dumps(event, ensure_ascii=False))
    return get(root, decision_id, files=files)


# ---------------------------------------------------------------------------- reading

def _events(root: pathlib.Path, files: FileStore) -> tuple[list[dict[str, Any]], int]:
    path = ledger_path(root)
    if not files.is_file(path):
        return [], 0
    events, unreadable = [], 0
    for line in files.read_text(path).splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            unreadable += 1
            continue
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            events.append(value)
        else:
            unreadable += 1
    return events, unreadable


def fold(events: Iterable[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], int]:
    """The state of every decision, and how many events referred to an unknown one."""
    states: dict[str, dict[str, Any]] = {}
    orphans = 0
    for ev in events:
        kind, did = ev.get("event"), ev["id"]
        if kind == "raised":
            if did in states:
                orphans += 1
                continue
            klass = ev.get("class") if ev.get("class") in CLASSES else "unclassified"
            auto = klass in AUTO_PROCEED
            states[did] = {
                "schema": REQUEST_SCHEMA, "id": did, "raised_at": ev.get("at"), "question": ev.get("question", ""),
                "options": ev.get("options") or [], "recommended": ev.get("recommended"),
                "class": klass, "evidence": ev.get("evidence") or [],
                "blocks_queue": [str(q) for q in ev.get("blocks_queue") or []],
                "task_id": ev.get("task_id"), "source": ev.get("source"),
                "status": AUTO_PROCEEDED if auto else OPEN,
                "choice": ev.get("recommended") if auto else None,
                "reviewed": False, "answer": None, "overridden": False,
                "late_answers": 0,
            }
            continue
        st = states.get(did)
        if st is None:
            orphans += 1
            continue
        if kind == "answered":
            if st["status"] in (OPEN, AUTO_PROCEEDED) and not st["answer"]:
                st["overridden"] = (st["status"] == AUTO_PROCEEDED
                                    and ev.get("choice") != st["recommended"])
                st["status"] = ANSWERED
                st["choice"] = ev.get("choice")
                st["reviewed"] = True
                st["answer"] = {"choice": ev.get("choice"), "by": ev.get("by"),
                                "at": ev.get("at"), "note": ev.get("note") or ""}
            else:
                st["late_answers"] += 1
        elif kind == "acknowledged" and st["status"] == AUTO_PROCEEDED:
            st["reviewed"] = True
            st["acknowledged"] = {"by": ev.get("by"), "at": ev.get("at")}
        elif kind == "withdrawn" and st["status"] == OPEN:
            st["status"] = WITHDRAWN
            st["withdrawn"] = {"by": ev.get("by"), "at": ev.get("at"), "note": ev.get("note") or ""}
    return states, orphans


def load(root: pathlib.Path, *, files: FileStore = LOCAL_FILES
         ) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    events, unreadable = _events(root, files)
    states, orphans = fold(events)
    return states, {"unreadable_lines": unreadable, "orphan_events": orphans}


def get(root: pathlib.Path, decision_id: str, *, files: FileStore = LOCAL_FILES) -> dict[str, Any]:
    if not is_decision_id(decision_id):
        raise DecisionError(f"{decision_id!r} is not a decision id (d-xxxxxxxx)")
    states, _ = load(root, files=files)
    if decision_id not in states:
        raise DecisionError(f"no decision {decision_id}")
    return states[decision_id]


def open_blocking(root: pathlib.Path, queue_id: str | int, *,
                  files: FileStore = LOCAL_FILES) -> list[dict[str, Any]]:
    """Open decisions that hold this local queue item."""
    qid = str(queue_id)
    states, _ = load(root, files=files)
    return [s for s in states.values() if s["status"] == OPEN and qid in s["blocks_queue"]]


def settled_for(root: pathlib.Path, queue_id: str | int, *,
                files: FileStore = LOCAL_FILES) -> list[dict[str, Any]]:
    """Answered and auto-proceeded decisions raised for this queue item, for its resumed run."""
    qid = str(queue_id)
    states, _ = load(root, files=files)
    return [s for s in states.values()
            if s["status"] in (ANSWERED, AUTO_PROCEEDED) and qid in s["blocks_queue"]]


def _label(state: dict[str, Any], key: str | None) -> str:
    for opt in state.get("options") or []:
        if opt.get("key") == key:
            return str(opt.get("label"))
    return str(key)


def resume_lines(settled: Sequence[dict[str, Any]]) -> list[str]:
    """What a resumed run is told, one line per decision."""
    lines = []
    for s in settled:
        who = "a person" if s["status"] == ANSWERED else "the recommendation (reversible)"
        lines.append(f"{s['id']}: {s['question']} -> {s['choice']} ({_label(s, s['choice'])}), "
                     f"decided by {who}")
    return lines


def inbox(root: pathlib.Path, *, include_all: bool = False,
          files: FileStore = LOCAL_FILES) -> dict[str, Any]:
    """The report `wb decision list` and Mission Control show.

    Open decisions first, the ones holding the most queue items at the top and the oldest
    next; then auto-proceeded ones nobody has reviewed. Settled ones only with `include_all`.
    """
    states, problems = load(root, files=files)
    rows = list(states.values())
    counts = {
        "open": sum(1 for s in rows if s["status"] == OPEN),
        "awaiting_review": sum(1 for s in rows if s["status"] == AUTO_PROCEEDED and not s["reviewed"]),
        "answered": sum(1 for s in rows if s["status"] == ANSWERED),
        "auto_proceeded": sum(1 for s in rows if s["status"] == AUTO_PROCEEDED),
        "withdrawn": sum(1 for s in rows if s["status"] == WITHDRAWN),
    }
    open_rows = sorted((s for s in rows if s["status"] == OPEN),
                       key=lambda s: (-len(s["blocks_queue"]), s.get("raised_at") or ""))
    review_rows = sorted((s for s in rows if s["status"] == AUTO_PROCEEDED and not s["reviewed"]),
                         key=lambda s: s.get("raised_at") or "")
    items = open_rows + review_rows
    if include_all:
        rest = [s for s in rows if s not in items]
        items += sorted(rest, key=lambda s: s.get("raised_at") or "", reverse=True)
    blocked = sorted({q for s in open_rows for q in s["blocks_queue"]}, key=int)
    return {"schema": SCHEMA, "counts": counts, "blocked_queue_items": blocked,
            "items": items, "problems": problems,
            "decides": "a person answers open decisions; rig records the answer and releases "
                       "the queue items that waited on it at the next `queue go`"}


def render_human(report: dict[str, Any]) -> list[str]:
    c = report["counts"]
    lines = [f"decisions: {c['open']} open · {c['awaiting_review']} proceeded on the "
             f"recommendation, awaiting review"]
    if report["blocked_queue_items"]:
        lines.append("  holding queue items: " + ", ".join("#" + q for q in report["blocked_queue_items"]))
    for s in report["items"]:
        lines.append("")
        lines.append(f"[{s['status']}] {s['id']}  ({s['class']})  {s['question']}")
        for opt in s["options"]:
            mark = "*" if opt["key"] == s["recommended"] else " "
            chosen = "  <- chosen" if s.get("choice") == opt["key"] and s["status"] != OPEN else ""
            lines.append(f"   {mark} {opt['key']}: {opt['label']}{chosen}")
        for ev in s["evidence"]:
            lines.append(f"     evidence: {ev}")
        if s["blocks_queue"]:
            lines.append("     holds: " + ", ".join("#" + q for q in s["blocks_queue"]))
        if s.get("task_id"):
            lines.append(f"     task: {s['task_id']}")
    if not report["items"]:
        lines.append("nothing waits on you.")
    p = report["problems"]
    if p["unreadable_lines"] or p["orphan_events"]:
        lines.append(f"\n[WARN] ledger: {p['unreadable_lines']} unreadable line(s), "
                     f"{p['orphan_events']} event(s) for an unknown decision")
    lines.append("\n(* = recommended) answer: rig-wb wb decision answer <id> --choose KEY "
                 "| --recommended")
    return lines
