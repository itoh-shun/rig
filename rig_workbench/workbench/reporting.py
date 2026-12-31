"""workbench reporting: status/board/log/gates/audit/stats rendering (split from scripts/workbench.py)."""

import argparse
import dataclasses
import datetime
import json
import pathlib
import re
from collections import Counter

from .. import jsonio
from ..govern import operations
from ..govern.policy import EffectivePolicy, PolicyError, effective_policy
from ..ports import Clock, FileStore, Presenter, ProcessRunner
from ..ports.local import CONSOLE, LOCAL_FILES, OS_ENV, SUBPROCESS, SYSTEM_CLOCK
from ..orchestrate import decisions
from . import flow_metrics, human_summary, issue_candidates, precheck, tune_candidates
from .contract import build as contract_build
from .progress import from_state as progress_from_state
from .progress import next_action
from .config import (ACTIVE_STATUSES, CHECK_ICON, GATE_PRESETS, NEXT_ACTIONS,
                     STEP_ICON, TASK_TYPES)
from .state import (_diff_lines, _load_audit, audit_append, audit_event_weights, budget_status,
                    build_acceptance,
                    die, drift_lines, effective_base, gate_status, load_json,
                    load_project_gates, load_task, current_identity,
                    maybe_repo_root, now_iso, repo_root, resolve_task_id, runs_dir)


def _print_steps(d: pathlib.Path) -> None:
    steps = load_json(d / "steps.json", {"steps": []})["steps"]
    print("Steps:")
    if not steps:
        print("  (none recorded)")
        return
    for s in steps:
        print(f"  {STEP_ICON.get(s['status'], '?')} {s['name']}"
              + (f" ({s['status']})" if s["status"] not in ("passed",) else ""))


def _print_checks(acc: dict) -> None:
    print(f"Gate: {acc['status'].upper()}  ({' + '.join(acc['presets'])})")
    for c in acc["checks"]:
        origin = " [project]" if c.get("origin") == "project" else ""
        detail = f" — {c['detail']}" if c.get("detail") else ""
        note = (f"\n      note (operator): {c['note']}"
                if c.get("note") and c["note"] != c.get("detail") else "")
        print(f"  {CHECK_ICON[c['status']]} {c['name']}{origin}{detail}{note}")
        for line in c.get("api_diff") or []:
            print(f"      api: {line}")
        for line in c.get("secret_findings") or []:
            print(f"      secret: {line}")
        for line in c.get("tamper_findings") or []:
            print(f"      tamper: {line}")
        for line in c.get("injection_findings") or []:
            print(f"      inject: {line}")
        for line in c.get("anchor_findings") or []:
            print(f"      anchor: {line}")


def cmd_status(args: argparse.Namespace) -> None:
    root = repo_root()
    task_id = resolve_task_id(root, args.task_id)
    d, task = load_task(root, task_id)
    acc = load_json(d / "acceptance.json", build_acceptance(task_id, task["task_type"], root))
    acc["status"] = gate_status(acc)

    print(f"## rig status: {task_id}")
    print(f"task:        {task['input']}")
    print(f"type:        {task['task_type']}" + (f" / recipe: {task['recipe']}" if task.get("recipe") else ""))
    print(f"status:      {task['status']}" + (" (forced)" if task.get("forced") else ""))
    print(f"mode:        {'isolated worktree' if task.get('worktree_path') else 'not isolated'}")
    print(f"base:        {task['base_branch']} @ {task['base_commit'][:12]}")
    # The recorded value above stays as recorded; drift (#312) is reported next to it,
    # and only when there is any.
    eff_base, drifted_from = effective_base(root, task)
    for line in drift_lines(task, drifted_from, eff_base, indent="             "):
        print(line)
    if task.get("worktree_path"):
        print(f"worktree:    {task['worktree_path']} (branch: {task['branch']})")
    if task.get("budget_minutes"):
        elapsed, budget, over = budget_status(task)
        print(f"budget:      {elapsed:.0f}min / {budget:.0f}min" + ("  ⚠ over budget" if over else ""))
    print()
    _print_steps(d)
    print()
    _print_checks(acc)
    print()
    if task["status"] not in ("accepted", "discarded"):
        names, stat, dirty = _diff_lines(root, task)
        pending = f"{len(names)} file(s) changed" + (f", {len(dirty)} uncommitted" if dirty else "")
        print(f"Pending diff: {pending if names or dirty else 'none'}" + (f" ({stat})" if stat else ""))
    print(f"Next: {NEXT_ACTIONS.get(task['status'], '-')}")


def cmd_board(args: argparse.Namespace) -> None:
    """Single dashboard listing all tasks.

    Tasks started directly via `/rig:go` and tasks run in parallel via
    `/rig:queue go --provider rig` all land in the same `.rig/runs/`, so even
    with several tasks in flight you can **see the whole picture with one
    command instead of juggling terminals** — structurally solving
    "I forgot what I was doing".
    """
    root = repo_root()
    base = runs_dir(root)
    # The shared reader, not a second enumeration (#488). This one used to parse each
    # `task.json` inline, so one malformed record took the board down — and a board that
    # silently listed fewer tasks would be worse, because a task missing from it reads as a
    # task that does not exist.
    records = read_all_tasks(base)
    tasks = list(records.tasks)

    if not args.all:
        tasks = [t for t in tasks if t["status"] in ACTIVE_STATUSES]
    tasks.sort(key=lambda t: t["created_at"])

    scope = "all tasks" if args.all else "active"
    print(f"## rig board ({scope}: {len(tasks)}{records.note()})\n")
    if not tasks:
        # "`.rig/runs/` is empty" is a claim about the directory, and the line above may have
        # just named what is in it. When something could not be read, the honest sentence is
        # about what this found, not about what is there.
        if records.note():
            print("No readable active tasks." if not args.all else "No readable tasks.")
        else:
            print("No active tasks." if not args.all else "No tasks (.rig/runs/ is empty).")
        print("\nTo start a new task: /rig:go \"<task>\"")
        return

    waiting_on_you: list[str] = []
    waiting_on_others: list[str] = []
    for t in tasks:
        d = base / t["task_id"]
        acc = load_json(d / "acceptance.json", {"checks": []})
        gs = gate_status(acc) if acc.get("checks") else "-"
        step_state = load_json(d / "steps.json", {"steps": []})
        steps = step_state["steps"]
        prog = progress_from_state(step_state)
        mode = "isolated" if t.get("worktree_path") else "not-isolated"
        action = next_action(t, prog, gs)

        # Seeded runs get a real position; runs registered before seeding existed have
        # no denominator, so they keep echoing the last name reported rather than
        # being given a fabricated one.
        if prog.known:
            where = f"[{prog.bar}] {prog.label(width=14)}"
        else:
            where = f"{steps[-1]['name']}({steps[-1]['status']})" if steps else "-"

        _, _, over_budget = budget_status(t)
        print(f"[{t['status']:<11}] {t['task_id']}" + ("  ⚠ over budget" if over_budget else ""))
        print(f"    {t['input'][:70]}{'…' if len(t['input']) > 70 else ''}")
        print(f"    {t.get('recipe') or t['task_type']:<14} {where:<26} "
              f"gate={gs:<20} {action}")
        if mode != "isolated":
            # Worth a line of its own: an un-isolated task writes into the working
            # tree as it goes, which is the one case where "discard" is not free.
            print(f"    ⚠ {mode}")
        if action.startswith("→"):
            waiting_on_you.append(t["task_id"])
        elif action.startswith("⏸"):
            waiting_on_others.append(t["task_id"])
    if not args.all:
        # The count that decides whether this screen needs anything from the reader.
        # A list of tasks that does not say which ones are yours is a list you have to
        # open one by one, which is the thing `board` exists to replace.
        print(f"\nあなた待ち {len(waiting_on_you)} / 他人待ち {len(waiting_on_others)} / "
              f"実行中 {len(tasks) - len(waiting_on_you) - len(waiting_on_others)}")
        if waiting_on_you:
            print("Next actions: /rig:go diff <task_id> · /rig:go accept <task_id> "
                  "· /rig:go discard <task_id> --yes")


def cmd_log(args: argparse.Namespace) -> None:
    root = repo_root()
    base = runs_dir(root)
    # The shared reader (#488). This enumerated inline too, so one malformed record made the
    # whole history unreadable — and `latest N` counted from a list that had silently lost
    # entries would be a different way of saying something untrue.
    records = read_all_tasks(base)
    entries = sorted(records.tasks, key=lambda t: t["task_id"], reverse=True)[: args.limit]
    if args.json:
        # The shortfall travels in the JSON too. A consumer parsing this list is exactly the
        # caller that cannot see the note printed for a human.
        print(json.dumps({"entries": entries, "unreadable": list(records.unreadable),
                          "unreadable_collection": records.collection_error},
                         ensure_ascii=False, indent=2))
        return
    if not entries:
        print("No readable run history" + (records.note() or " (.rig/runs/ is empty)"))
        return
    print(f"## rig log (latest {len(entries)}{records.note()})\n")
    for t in entries:
        d = base / t["task_id"]
        acc = load_json(d / "acceptance.json", {"checks": [], "presets": []})
        gs = gate_status(acc) if acc.get("checks") else "-"
        print(f"- {t['task_id']}  [{t['status']}]")
        print(f"    input: {t['input'][:60]}{'…' if len(t['input']) > 60 else ''}")
        print(f"    type: {t['task_type']}"
              + (f" / recipe: {t['recipe']}" if t.get("recipe") else "")
              + f" / gate: {gs}"
              + f" / created: {t['created_at']}")


def cmd_gates(_args: argparse.Namespace) -> None:
    # SKILL.md points here for the acceptance-criteria IDs, and until now the only
    # way to read them was to parse this listing. `--json` is the first adopter of
    # the envelope contract (`rig_workbench/jsonio.py`) precisely because there was
    # no prior JSON shape here to break.
    if getattr(_args, "json", False):
        root = maybe_repo_root()
        gates = load_project_gates(root) if root else {}
        jsonio.emit("gates", {
            "presets": {name: list(criteria) for name, criteria in GATE_PRESETS.items()},
            "task_types": {tt: list(presets) for tt, presets in TASK_TYPES.items()},
            # Project extensions are additive only and never remove a criterion, so
            # they are reported beside the presets rather than merged into them —
            # a consumer can tell which the repository added.
            "project_extra_criteria": {
                target: list(crits) for target, crits in (gates.get("extra_criteria") or {}).items()
            },
            "project_descriptions": dict(gates.get("descriptions") or {}),
        })
        return
    print("## acceptance-gate presets (source of truth)\n")
    print("These are what `wb accept` requires: build_acceptance() composes a task's gate")
    print("from them and never reads a recipe. A recipe's `acceptance:` is that flow's work")
    print("list — the criteria its own steps produce evidence for — and cannot add to or")
    print("remove from the set below (#497).\n")
    for name, criteria in GATE_PRESETS.items():
        print(f"### {name}")
        for c in criteria:
            print(f"  - {c}")
        print()
    print("### task_type → presets")
    for tt, presets in TASK_TYPES.items():
        print(f"  {tt}: {' + '.join(presets)}")

    # Project-level extensions (.rig/gates.json; origin: project) — shown only
    # inside a git repo that declares them (additive only, never removals).
    root = maybe_repo_root()
    gates = load_project_gates(root) if root else {}
    extra = gates.get("extra_criteria") or {}
    if extra:
        descs = gates.get("descriptions") or {}
        print("\n### project extra criteria (.rig/gates.json, origin: project)")
        for target, crits in extra.items():
            for c in crits:
                print(f"  {target} + {c}" + (f" — {descs[c]}" if c in descs else ""))


#: What one audit field may occupy in the listing, and what it may not contain.
_AUDIT_CELL_MAX = 200
_AUDIT_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


def _audit_cell(value) -> str:
    """One field of an audit entry, rendered for a terminal.

    `.rig/audit.jsonl` holds what a caller CLAIMED, which is the point of an audit trail:
    `actor` comes from `RIG_USER` or `git config user.name`, and a refusal's `detail`
    quotes git. Both reach this listing from someone the command refused. Printed raw,
    `RIG_USER=$'\x1b[2K\rnothing to see'` rewrites the line above it, and a newline forges
    a second entry in the output that is in no file.

    So the sanitising is here, at the sink, and not at the write: the ledger keeps the
    claim verbatim — a chained entry that was rewritten before signing would be evidence
    of nothing — and every reader that renders it is responsible for its own terminal.
    C0 controls (ESC among them) and DEL become spaces rather than disappearing, because
    a name that was three control characters should read as something odd rather than as
    an empty field, and the whole cell is capped.
    """
    text = "" if value is None else str(value)
    text = _AUDIT_CONTROLS.sub(" ", text)
    return text if len(text) <= _AUDIT_CELL_MAX else text[:_AUDIT_CELL_MAX - 1] + "…"


def cmd_audit(args: argparse.Namespace) -> None:
    """List force records from `.rig/audit.jsonl`: the forces that applied, and the ones
    that did not.

    Separate from the "not overridable with --force" premise of
    accept_requirements, this audit log permanently records cases where an
    unmet gate was overridden with --force (evidence of the differentiator's
    physical strength). `accept_force` is written once the squash has applied;
    `accept_refused` is a force that did not apply, on any of the eight paths its `reason`
    names (`branch_unresolvable`, `governance`, `worktree_missing`, `worktree_dirty`,
    `branch_empty`, `main_tree_dirty`, `provenance_key_unavailable`, `squash_failed`), so
    that reaching for the override is visible whether or not it worked.
    """
    from ..govern.ledger import AUDIT_LOG_ACTOR_SOURCES, actor_note, collapsed_note

    root = repo_root()
    events = _load_audit(root)
    if args.action:
        events = [e for e in events if e.get("action") == args.action]
    if args.since:
        events = [e for e in events if (e.get("ts") or "")[:10] >= args.since]
    if not events:
        print("## rig audit\n\nNo records (entries are appended by `accept --force`).")
        return
    limit = args.limit if args.limit else len(events)
    shown = events[-limit:]
    # The caveat rides on the header print rather than on one of its own: this package's
    # `print` count is a ceiling in `tests/test_architecture_inventory.py`, and the note is
    # a property of the listing, not an event in it.
    # …and the sources it names are the ones that feed THIS file: `.rig/audit.jsonl` is
    # written by `accept`, whose actor is `state.current_identity` (`RIG_USER`, then `git
    # config user.name`). `--actor` and `RIG_ACTOR` reach the chain, not this log.
    print(f"## rig audit (latest {len(shown)} / {len(events)} total)\n\n"
          f"{actor_note(AUDIT_LOG_ACTOR_SOURCES)}\n")
    for e in shown:
        ts = _audit_cell(e.get("ts", "?"))
        action = _audit_cell(e.get("action", "?"))
        tid = _audit_cell(e.get("task_id", "?"))
        # Two shapes share this file and this listing. A force that applied carries the
        # requirements it bypassed and the gate it bypassed them past; a force that was
        # refused carries why, and has no bypassed set because nothing was bypassed. The
        # second line says whichever of the two the entry actually holds, rather than
        # printing "bypassed:  gate: ?" over a refusal that has neither.
        if e.get("reason"):
            second = f"    refused: {_audit_cell(e['reason'])}" + (
                f" — {_audit_cell(e['detail'])}" if e.get("detail") else "")
            second += f"  by: {_audit_cell(e['actor'])}" if e.get("actor") else ""
        else:
            second = (f"    bypassed: {_audit_cell(', '.join(e.get('bypassed') or []))}  "
                      f"gate: {_audit_cell(e.get('gate_status', '?'))}")
        # Folded into the header line rather than printed on its own: the cap is a
        # property of the entry, not an event of its own, and this listing's print count is
        # held at a baseline (`tests/test_architecture_inventory.py`).
        print(f"  {ts}  {action:16s}  task={tid}{collapsed_note(e)}")
        print(second)
        if e.get("failed_checks"):
            print(f"    failed: {_audit_cell(', '.join(e['failed_checks']))}")


# ── stats helpers (shared with digest.py — issue #285: reuse, don't duplicate) ──
@dataclasses.dataclass(frozen=True)
class TaskRecords:
    """Every task record under the runs directory, and what could not be read.

    Deliberately not a list. `read_all_tasks` used to return one, and a caller that got a
    shorter list than the runs directory had no way to know: a task missing from the board
    reads as a task that does not exist. Every reader here shows a total, so the count of
    records that could not be read has to travel with the records — and it has to be
    impossible to take the one without the other. Iterating this raises `TypeError`.

    `unreadable` and `collection_error` are separate facts. One says some records could not
    be read; the other says rig could not look at all, which is not the same as finding
    nothing.
    """

    tasks: tuple[dict, ...]
    unreadable: tuple[str, ...] = ()
    collection_error: str | None = None

    def note(self) -> str:
        """The clause a rendered total carries, or empty when everything was read.

        One wording for every reader: the board, the digest, the cockpit and Mission Control
        report the same shortfall the same way because they call the same method, not because
        somebody remembered to phrase it alike.
        """
        parts = []
        if self.unreadable:
            attempted = len(self.tasks) + len(self.unreadable)
            parts.append(f"{len(self.unreadable)} of {attempted} records could not be read: "
                         f"{', '.join(self.unreadable)}")
        if self.collection_error is not None:
            parts.append(f"the runs directory could not be listed "
                         f"({self.collection_error}); this is not a count of what exists")
        # Both, when both hold. They are separate facts, and rendering only the stronger one
        # would drop a shortfall this object knows the names of.
        return (" — " + "; ".join(parts)) if parts else ""


#: The fields every reader of this list indexes without a guard, so a record missing one is a
#: crash moved a layer down rather than a record that was read. `board` and the cockpit index
#: `status`, `created_at`, `input` and `task_type`; `stats` parses `created_at` as a date;
#: `load_reviews`, `gate_status_counts` and the assurance section join `task_id` onto a path.
#: Declared here, once, because a reader that starts indexing a sixth field and does not add
#: it here is the same defect with a different name. Presence is not the whole rule: see
#: `_task_record` for the fields whose *value* has to be usable as well.
REQUIRED_FIELDS = ("task_id", "status", "created_at", "input", "task_type")

#: Fields a record may omit, but not misstate. Every reader guards these with `.get()`, so an
#: absent one is ordinary — and then uses the value in a way that has a type: `board` formats
#: `recipe` to a width and `stats` counts it (a dict is unformattable and unhashable), the
#: server sorts `updated_at` against `created_at` (a non-string is uncomparable), and
#: `budget_status` compares `budget_minutes` against elapsed minutes. Absent is not the same
#: as present-and-wrong, and only the second is a record no reader can use.
OPTIONAL_FIELDS = {"recipe": str, "updated_at": str, "budget_minutes": (int, float)}


def _task_record(directory: pathlib.Path) -> dict | None:
    """One run directory's task record, or None when it cannot be used as one.

    Every way a directory fails to yield a usable record means the same thing to a caller: no
    `task.json`, one that cannot be read, one that is not JSON, one that is not an object, one
    missing a field the readers index, one whose optional fields are present with a type no
    reader can use, and one whose `task_id` does not name this directory.

    That last check is not tidiness. `task_id` is joined onto the runs directory to find a
    task's acceptance, steps and receipt, so a record in `run-a` claiming to be `run-b` sends
    every reader to another task's artefacts — and a value like `..` or an absolute path sends
    them outside the runs directory altogether. The directory name is the identifier a run is
    created under; a record that disagrees with it is not a record this can use.
    """
    try:
        raw = (directory / "task.json").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    if any(not isinstance(record.get(field), str) or not record[field]
           for field in REQUIRED_FIELDS):
        return None
    # `created_at` is not read as text. `budget_status` and `stats --last` parse it, and
    # comparing a naive value against an aware one raises, so a string that is merely
    # non-empty leaves the crash exactly where it was — one reader further down.
    try:
        if datetime.datetime.fromisoformat(record["created_at"]).tzinfo is None:
            return None
    except ValueError:
        return None
    if any(record.get(field) is not None and not isinstance(record[field], expected)
           for field, expected in OPTIONAL_FIELDS.items()):
        return None
    return record if record["task_id"] == directory.name else None


def read_all_tasks(base: pathlib.Path) -> TaskRecords:
    """Every `.rig/runs/*/task.json` under the runs dir, and the directories that yielded none.

    A directory is a task somebody started, whatever is inside it, so one that cannot be read
    is named rather than dropped. It is named by its directory, which is the task id every run
    is created under — the only identifier available when the record itself is the thing that
    cannot be read.
    """
    try:
        directories = sorted(d for d in base.iterdir() if d.is_dir())
    except FileNotFoundError:
        # No runs directory is a cold start, not a failure: nothing has been recorded yet.
        return TaskRecords(tasks=())
    except OSError as exc:
        # Anything else — a permission, a broken mount — is rig failing to look. Reporting it
        # as zero tasks would be this function answering a question it did not get to ask.
        return TaskRecords(tasks=(), collection_error=f"{type(exc).__name__}: {exc}")
    tasks, unreadable = [], []
    for directory in directories:
        record = _task_record(directory)
        (tasks.append(record) if record is not None else unreadable.append(directory.name))
    return TaskRecords(tasks=tuple(tasks), unreadable=tuple(unreadable))


def load_reviews(base: pathlib.Path, task_list: list[dict]) -> dict[str, dict]:
    """Map task_id → review.json contents for the tasks that recorded verdicts."""
    out: dict[str, dict] = {}
    for t in task_list:
        rj = base / t["task_id"] / "review.json"
        if rj.exists():
            out[t["task_id"]] = load_json(rj)
    return out


def gate_status_counts(base: pathlib.Path, tasks: list[dict]) -> Counter:
    """Counter of evaluated gate statuses across the given tasks."""
    counts: Counter[str] = Counter()
    for t in tasks:
        acc = load_json(base / t["task_id"] / "acceptance.json", {"checks": []})
        counts[gate_status(acc) if acc.get("checks") else "skipped"] += 1
    return counts


def verifier_counters(review_by_task: dict[str, dict]) -> tuple[Counter, Counter]:
    """(runs per persona, REJECTs per persona) from recorded review verdicts."""
    verifier_stats: Counter[str] = Counter()
    verifier_rejects: Counter[str] = Counter()
    for rv in review_by_task.values():
        for v in rv.get("verdicts", []):
            verifier_stats[v["persona"]] += 1
            if v["verdict"] == "REJECT":
                verifier_rejects[v["persona"]] += 1
    return verifier_stats, verifier_rejects


def rubber_stamp_warnings(verifier_stats: Counter, verifier_rejects: Counter) -> list[str]:
    """Personas with enough runs and zero rejects — possible rubber-stamps."""
    return [f"{persona} has 0 rejects across {runs} runs. Possible rubber-stamp behavior."
            for persona, runs in sorted(verifier_stats.items(), key=lambda kv: -kv[1])
            if runs >= 5 and verifier_rejects.get(persona, 0) == 0]


def force_bypass_count(audit_events: list[dict], n_force: int) -> str:
    """`n_force` written the way a reader may safely act on it.

    The count is a floor wherever the cap has collapsed a line: 50 forced bypasses of one
    shape leave four entries, and four is what `stats`, `digest` and `cockpit` print. The
    docstrings said so; the printed number did not, and the number is the only part most
    people read. So it carries a `+` exactly when some contributing entry was capped, and
    reads as an ordinary total otherwise — which is every repository that has never hit the
    cap.

    The `+` is not the weighting, and the two answer different halves. `audit_event_weights`
    matters when a window holds a capped line *without* the plain entries before it — a
    `--last 7d` that starts after them — where the line is worth what it carries rather than
    one. Over a whole file the four entries weigh one each and the weighting changes
    nothing; the `+` is what says the four are not all of it. Neither of them recovers how
    many there were.

    A string rather than a second return value from `force_bypass_counter`, so the three
    surfaces fold it into the line they already print and no ratchet moves.
    """
    capped = any(e.get("collapsed") for e in audit_events
                 if e.get("action") == "accept_force")
    return f"{n_force}+ (repeats capped)" if capped else str(n_force)


def force_bypass_counter(audit_events: list[dict]) -> tuple[int, Counter]:
    """(number of accept_force events, Counter of bypassed criteria).

    A floor, and the cap is why. Repeats of one event are capped in the file
    (`govern.ledger.REPEAT_CAP`), so fifty forced bypasses of one shape leave four lines and
    this returns four; how many there were is not recorded anywhere. `audit_event_weights`
    is what keeps it from being worse than that — where a window holds a capped line without
    the lines before it, the line is worth what its `collapsed` carries rather than one. Over
    a whole file every weight is 1 and the sum is the line count. `force_bypass_count`
    renders the floor for a reader; this returns the number.
    """
    weights = [(e, w) for e, w in audit_event_weights(audit_events)
               if e.get("action") == "accept_force"]
    by_bypass: Counter[str] = Counter()
    for e, weight in weights:
        for name in e.get("bypassed", []):
            by_bypass[name] += weight
    return sum(w for _, w in weights), by_bypass


def cmd_stats(args: argparse.Namespace) -> None:
    root = repo_root()
    base = runs_dir(root)
    records = read_all_tasks(base)
    tasks = list(records.tasks)
    # Records that could not be read survive every filter below rather than being dropped by
    # them. A record with no readable `created_at` cannot be shown to fall outside `--last`,
    # and one with no readable `recipe` cannot be shown not to be the one asked for — so
    # filtering them out would be this command asserting something it never read.

    if args.last:
        m = re.match(r"^(\d+)d$", args.last)
        if not m:
            die(f"--last must be given as '<N>d' (e.g. 30d; got: {args.last!r})")
        cutoff = datetime.datetime.now().astimezone() - datetime.timedelta(days=int(m.group(1)))
        tasks = [t for t in tasks if datetime.datetime.fromisoformat(t["created_at"]) >= cutoff]

    if args.recipe:
        tasks = [t for t in tasks if t.get("recipe") == args.recipe]

    if args.verifier:
        candidate_reviews = load_reviews(base, tasks)
        tasks = [t for t in tasks
                 if any(v["persona"] == args.verifier
                        for v in candidate_reviews.get(t["task_id"], {}).get("verdicts", []))]

    # Read review.json only for the final task set after filtering (so the
    # stats are always rebuilt from the final set, never leaking the candidate
    # set from before --verifier was applied)
    review_by_task = load_reviews(base, tasks)

    # The shortfall is not a filter result. A record that could not be read was never
    # compared against `--last`, `--recipe` or `--verifier`, so saying nothing here would let
    # "no matching runs" stand for "nothing matched" when the truthful answer is that some
    # records were never evaluated at all.
    shortfall = records.note()
    if not tasks:
        print("## rig stats\n\nNo matching runs (check the filters, or run `/rig \"<task>\"`)"
              + (f"\n{shortfall.lstrip(' —')}" if shortfall else ""))
        return

    accepted = sum(1 for t in tasks if t["status"] == "accepted")
    discarded = sum(1 for t in tasks if t["status"] == "discarded")

    gate_counts = gate_status_counts(base, tasks)
    failed_gate = gate_counts.get("failed", 0)

    recipe_counts = Counter(t.get("recipe") or f"(no recipe, {t['task_type']})" for t in tasks)

    verifier_stats, verifier_rejects = verifier_counters(review_by_task)

    print("## rig stats\n")
    print(f"Runs: {len(tasks)}{shortfall}")
    print(f"Accepted: {accepted}")
    print(f"Discarded: {discarded}")
    print(f"Failed gate: {failed_gate}")

    print("\nMost used recipes:")
    for name, n in recipe_counts.most_common(5):
        print(f"- {name}: {n}")

    print("\nGate results:")
    for status in ("passed", "passed_with_warnings", "failed", "pending", "skipped"):
        if gate_counts.get(status):
            print(f"- {status}: {gate_counts[status]}")

    if verifier_stats:
        print("\nVerifier behavior:")
        for persona, runs in sorted(verifier_stats.items(), key=lambda kv: -kv[1]):
            print(f"- {persona}: {runs} runs, {verifier_rejects.get(persona, 0)} rejects")
        warnings = rubber_stamp_warnings(verifier_stats, verifier_rejects)
        if warnings:
            print("\nWarning:")
            for w in warnings:
                print(w)
    else:
        print("\nVerifier behavior: (none recorded. Record with `workbench.py review <task_id> --set <persona>=<verdict>` to include here)")

    audit_events = _load_audit(root)
    if args.last:
        cutoff = datetime.datetime.now().astimezone() - datetime.timedelta(days=int(m.group(1)))
        audit_events = [e for e in audit_events
                        if e.get("ts") and datetime.datetime.fromisoformat(e["ts"]) >= cutoff]
    n_force, by_bypass = force_bypass_counter(audit_events)
    if n_force:
        print(f"\nForce bypass ({force_bypass_count(audit_events, n_force)}): "
              "`accept --force` cannot bypass the hard preconditions of accept_requirements (structural strength); "
              "this records the cases where soft preconditions were overridden.")
        for name, n in by_bypass.most_common():
            print(f"- {name}: {n}")
        print("(see `workbench.py audit` for details)")


# ── wb flow (core in flow_metrics) ─────────────────────────────────────────────────────────────────────────────────

def _pull_request_records(args: argparse.Namespace, runner: ProcessRunner, files: FileStore,
                         clock: Clock, *, with_paths: bool) -> tuple[list, dict, str]:
    """The merged pull requests `wb flow` and `wb tune` read: fetched, or saved by `--dump`."""
    if bool(args.repo) == bool(args.input):
        die("give exactly one of --repo owner/name (fetch through gh) or --from FILE")
    if args.since_days < 1:
        die("--since-days must be 1 or more")
    pattern = args.agent_pattern or flow_metrics.DEFAULT_AGENT_PATTERN
    try:
        re.compile(pattern)
    except re.error as exc:
        die(f"--agent-pattern is not a valid regular expression: {exc}")
    if args.input:
        try:
            data = json.loads(files.read_text(pathlib.Path(args.input)))
        except (OSError, ValueError) as exc:
            die(f"--from: cannot read {args.input}: {exc}")
        prs = data.get("pull_requests") if isinstance(data, dict) else data
        if not isinstance(prs, list):
            die(f"--from: expected {flow_metrics.INPUT_SCHEMA} (an object with pull_requests, or a list)")
        return prs, {"input": args.input}, pattern
    since = clock.now() - datetime.timedelta(days=args.since_days)
    tags_from = getattr(args, "tags_from", None)
    try:
        prs = flow_metrics.fetch(args.repo, since=since, runner=runner,
                                 tags_from=pathlib.Path(tags_from) if tags_from else None,
                                 with_paths=with_paths, agent_pattern=pattern)
    except flow_metrics.FetchError as exc:
        die(str(exc))
    source = {"repo": args.repo, "since_days": args.since_days}
    if args.dump:
        files.write_text(pathlib.Path(args.dump), json.dumps(
            {"schema": flow_metrics.INPUT_SCHEMA, "source": source, "pull_requests": prs},
            ensure_ascii=False, indent=2) + "\n")
    return prs, source, pattern


def cmd_flow(args: argparse.Namespace, out: Presenter = CONSOLE, *,
             runner: ProcessRunner = SUBPROCESS, files: FileStore = LOCAL_FILES,
             clock: Clock = SYSTEM_CLOCK) -> None:
    """`wb flow`: lead-time breakdown and human interventions over merged pull requests."""
    prs, source, pattern = _pull_request_records(args, runner, files, clock, with_paths=False)
    report = flow_metrics.build_report(prs, agent_pattern=pattern, source=source)
    out.out(json.dumps(report, ensure_ascii=False, indent=2) if args.json else flow_metrics.render_human(report))


# ── wb tune (core in tune_candidates) ────────────────────────────────────────────────────

def cmd_tune(args: argparse.Namespace, out: Presenter = CONSOLE, *,
             runner: ProcessRunner = SUBPROCESS, files: FileStore = LOCAL_FILES,
             clock: Clock = SYSTEM_CLOCK) -> None:
    """`wb tune`: modules where interventions recur, and the kind of fix each points to."""
    if args.min_prs < 1 or args.depth < 1:
        die("--min-prs and --depth must be 1 or more")
    prs, source, pattern = _pull_request_records(args, runner, files, clock, with_paths=True)
    report = tune_candidates.build_report(prs, agent_pattern=pattern, min_prs=args.min_prs,
                                          depth=args.depth, source=source)
    out.out(json.dumps(report, ensure_ascii=False, indent=2) if args.json
            else tune_candidates.render_human(report))


# ── wb precheck (the sensors live in precheck) ───────────────────────────────────────────

def cmd_precheck(args: argparse.Namespace, out: Presenter = CONSOLE, *,
                 runner: ProcessRunner = SUBPROCESS) -> None:
    """`wb precheck`: the gate's deterministic sensors over unfinished work, no task needed."""
    try:
        tree, ref, merge_base = precheck.resolve(pathlib.Path(args.path or "."), args.base,
                                                 runner)
    except precheck.PrecheckError as exc:
        die(str(exc))
    try:
        eff = effective_policy(tree)
    except PolicyError as exc:
        die(f"the policy could not be read: {exc}")
    report = precheck.run(tree, merge_base, eff.production_credentials, eff.contract_tests)
    report["tree"], report["base"], report["merge_base"] = str(tree), ref, merge_base
    out.out(json.dumps(report, ensure_ascii=False, indent=2) if args.json
            else precheck.render_human(report, tree, ref, merge_base))
    if report["failed"]:
        raise SystemExit(1)


# ── wb summary (the stages live in govern.summary_stage) ─────────────────────────────────

def _summary_inputs(root: pathlib.Path, task: dict, d: pathlib.Path,
                    runner: ProcessRunner) -> tuple[str, list[dict], list[dict]]:
    """(diff text, changed files, reviews with their bodies) for one task."""
    base, _drift = effective_base(root, task)
    tree = pathlib.Path(task["worktree_path"]) if task.get("worktree_path") else root
    if not tree.is_dir():
        tree = root

    def git_out(*args: str) -> str:
        proc = runner.run(["git", "-C", str(tree), *args], timeout=120)
        return proc.stdout or "" if proc.returncode == 0 else ""

    diff = git_out("diff", "--no-color", base) if base else ""
    changes = human_summary.parse_name_status(
        git_out("diff", "--name-status", "-M", base) if base else "")
    reviews = []
    for v in load_json(d / "review.json", {"verdicts": []}).get("verdicts", []):
        body = d / "reviews" / f"{v['persona']}.md"
        reviews.append({"persona": v["persona"], "verdict": v["verdict"],
                        "body": body.read_text(encoding="utf-8") if body.is_file() else None})
    return diff, changes, reviews


def cmd_summary(args: argparse.Namespace, out: Presenter = CONSOLE, *,
                runner: ProcessRunner = SUBPROCESS) -> None:
    """`wb summary`: what a person is shown beside the contract, at the stage the policy sets."""
    root = repo_root()
    task_id = resolve_task_id(root, args.task_id)
    d, task = load_task(root, task_id)
    try:
        eff = effective_policy(root)
    except PolicyError as exc:
        die(f"the policy could not be read: {exc}")
    diff, changes, reviews = _summary_inputs(root, task, d, runner)
    stage = args.stage or human_summary.stage_for([c["path"] for c in changes],
                                                  eff.summary_stage)
    summary = human_summary.build(
        contract_build(root, task_id), stage, changes, reviews,
        load_json(d / "acceptance.json", {"checks": []}).get("checks", []), diff,
        lambda kind: operations.classify(kind, eff.operations, eff.operation_origin))
    summary["stage_source"] = "--stage" if args.stage else "policy summary_stage"
    out.out(json.dumps(summary, ensure_ascii=False, indent=2) if args.json
            else human_summary.render_human(summary))


# ── wb operation (the tiers live in govern.operations) ──────────────────────────────────

def cmd_operation(args: argparse.Namespace, out: Presenter = CONSOLE) -> None:
    """`wb operation`: how hard an operation is to undo, as the policy says — recorded, not enforced."""
    root = maybe_repo_root()
    try:
        eff = effective_policy(root) if root else EffectivePolicy()
    except PolicyError as exc:
        die(f"the policy could not be read: {exc}")
    if not args.kind:
        kinds = sorted({*operations.DEFAULT_TIERS, *eff.operations})
        rows = [operations.classify(k, eff.operations, eff.operation_origin) for k in kinds]
        if args.json:
            out.out(json.dumps({"schema": operations.SCHEMA, "operations": rows,
                                "enforced": False}, ensure_ascii=False, indent=2))
            return
        out.out("## rig operation tiers (declared and recorded, not yet enforced)")
        for tier in operations.TIERS:
            out.out(f"- {tier}: " + ", ".join(r["operation"] for r in rows if r["tier"] == tier))
        return
    if not operations.KIND_RE.match(args.kind):
        die(f"'{args.kind[:80]}' is not an operation slug (^[a-z][a-z0-9_]*$)")
    result = operations.classify(args.kind, eff.operations, eff.operation_origin)
    result["recorded"] = False
    if root is not None and not args.no_record:
        audit_append(root, {"ts": now_iso(), "action": "operation_classified",
                            "operation": result["operation"], "tier": result["tier"],
                            "source": result["source"], "enforced": False})
        result["recorded"] = True
    if args.json:
        out.out(json.dumps(result, ensure_ascii=False, indent=2))
        return
    out.out(f"{result['operation']}: {result['tier']} ({result['source']})")
    needs = "; ".join(result["would_require"]) or "nothing — the agent may go ahead"
    out.out(f"  would require: {needs}")
    out.out("  enforced: no — stage 4 records the classification only"
            + (" (written to .rig/audit.jsonl)" if result["recorded"] else ""))


def _release_queue(held: list[str]) -> list[str]:
    """Re-resolve the local queue now, so an answered item is `queued` for the worker.

    The queue resolves at every `queue go` anyway; doing it here is what lets Mission
    Control's worker, which only starts on `queued` items, pick the answer up without anyone
    running GO by hand. A queue that cannot be read is reported, and the answer stands.
    """
    from ..orchestrate import queueing
    try:
        runnable, still = queueing.resolve_dependencies()
    except Exception as exc:  # noqa: BLE001 - the answer is recorded; releasing is best effort
        return [f"[WARN] the queue could not be re-resolved ({type(exc).__name__}: {exc}); "
                f"the next `queue go` will release {', '.join('#' + q for q in held)}"]
    ready = [str(it.get("id")) for it in runnable if str(it.get("id")) in held]
    waiting = [h for h in still if str(h.get("id")) in held]
    lines = []
    if ready:
        lines.append("released (queued for the next `queue go`): " + ", ".join("#" + q for q in ready))
    for h in waiting:
        lines.append(f"still held: #{h['id']} — {h['reason']}")
    return lines


def cmd_decision(args: argparse.Namespace, out: Presenter = CONSOLE,
                 files: FileStore = LOCAL_FILES, clock: Clock = SYSTEM_CLOCK) -> None:
    """`wb decision`: the decision inbox — raise, list, answer, acknowledge, withdraw.

    The ledger lives in the main checkout, so a worker in a task worktree and the person at
    Mission Control read and write the same one.
    """
    root = repo_root()
    action = args.action
    try:
        if action == "raise":
            options = [decisions.parse_option(o) for o in (args.option or [])]
            state = decisions.raise_decision(
                root, question=args.question or "", options=options,
                recommended=args.recommend or "", klass=args.klass,
                evidence=args.evidence or [], blocks_queue=args.blocks_queue or [],
                task_id=args.task, source=args.source, files=files, clock=clock)
            audit_append(root, {"ts": now_iso(), "action": "decision_raised", "decision": state["id"],
                                "class": state["class"], "status": state["status"],
                                "blocks_queue": state["blocks_queue"]})
            if args.json:
                out.out(json.dumps(state, ensure_ascii=False, indent=2))
            elif state["status"] == decisions.AUTO_PROCEEDED:
                out.out(f"{state['id']}: reversible — proceed on the recommendation "
                        f"({state['recommended']}); it stays in the inbox for review")
            else:
                held = ", ".join("#" + q for q in state["blocks_queue"]) or "nothing in the queue"
                out.out(f"{state['id']}: open — waits for a person; holds {held}. "
                        f"Stop the work that depends on it and end this run; do not wait here.")
            return
        if action == "list":
            report = decisions.inbox(root, include_all=args.all, files=files)
            if args.json:
                out.out(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                for line in decisions.render_human(report):
                    out.out(line)
            return
        ids = list(args.ids or [])
        if not ids:
            die(f"`decision {action}` needs at least one decision id")
        if (OS_ENV.get("RIG_INVOKER") or "").startswith("autopilot"):
            # The autopilot asks here because a person has to answer. A run it started must
            # not be the one that does. Not proof against a process that hides who it is.
            die(f"`decision {action}` is a person's step, and this process was started by "
                "the autopilot")
        who = current_identity(root)
        results = []
        if action == "answer":
            if args.choose and (args.recommended or len(ids) != 1):
                die("--choose answers exactly one decision; use --recommended for several")
            if not args.choose and not args.recommended:
                die("say which option: --choose KEY, or --recommended to take the recommendation")
            for did in ids:
                results.append(decisions.answer(root, did, choice=args.choose,
                                                recommended=args.recommended, by=who,
                                                note=args.note or "", files=files, clock=clock))
        elif action == "ack":
            for did in ids:
                results.append(decisions.acknowledge(root, did, by=who, files=files, clock=clock))
        elif action == "withdraw":
            for did in ids:
                results.append(decisions.withdraw(root, did, by=who, note=args.note or "",
                                                  files=files, clock=clock))
        else:
            die(f"unknown action {action!r}")
        for st in results:
            audit_append(root, {"ts": now_iso(), "action": f"decision_{action}", "decision": st["id"],
                                "status": st["status"], "choice": st.get("choice"), "by": who})
        if args.json:
            out.out(json.dumps(results, ensure_ascii=False, indent=2))
            return
        for st in results:
            tail = f" → {st['choice']}" if st.get("choice") else ""
            out.out(f"{st['id']}: {st['status']}{tail}")
        held = sorted({q for st in results for q in st["blocks_queue"]}, key=int)
        if held and action in ("answer", "withdraw"):
            for line in _release_queue(held):
                out.out(line)
    except decisions.DecisionError as exc:
        die(str(exc))


# ── wb issue-candidates (core in issue_candidates) ───────────────────────────────────────

def cmd_issue_candidates(args: argparse.Namespace, out: Presenter = CONSOLE, *,
                         runner: ProcessRunner = SUBPROCESS,
                         files: FileStore = LOCAL_FILES) -> None:
    """`wb issue-candidates`: evidence for issue drafts, with what is already filed removed."""
    if args.min_markers < 1:
        die("--min-markers must be 1 or more")
    ic = issue_candidates
    found: list[dict] = []
    sources: dict = {}
    try:
        if args.tune:
            found += ic.from_tune(ic.load_json_file(pathlib.Path(args.tune), files))
            sources["tune"] = args.tune
        if not args.no_incidents:
            found += ic.from_incidents(repo_root(), files)
            sources["incidents"] = ".rig/runs/*/outcome.json"
        if not args.no_markers:
            found += ic.from_markers(pathlib.Path(args.path or "."), runner,
                                     min_markers=args.min_markers)
            sources["markers"] = args.path or "."
        issues = ic.open_issues(args.repo, runner) if args.repo else None
    except ic.CollectError as exc:
        die(str(exc))
    if args.repo:
        sources["open_issues"] = args.repo
    report = ic.build_report(found, issues=issues, source=sources)
    out.out(json.dumps(report, ensure_ascii=False, indent=2) if args.json
            else ic.render_human(report))
