"""
rig workbench — deterministic runner for a quality-assured AI work environment

Behind the unified `/rig "<task>"` entry point (facets/instructions/workbench.md),
this code enforces **state management, isolated worktrees, acceptance-gate
verdicts, and accept/discard safety**. Task classification remains the model's
job; recipe/capability routing is resolved by workbench.capabilities, while
implementation and review stay with the execution harness. State, routing, and
safety are code-owned (the workbench version of the "code holds the helm"
philosophy from patterns/computational-orchestration).

State is persisted under `<repo>/.rig/runs/<task-id>/`:
  task.json        canonical task metadata (input, classification, base branch, worktree path, status)
  steps.json       progress state of executed steps
  acceptance.json  acceptance-gate criteria and verdicts ({task_id, status, checks[]})
  review.json      per-persona verdicts for review tasks (used by stats for rubber-stamp detection; optional)
  reviews/<persona>.md   that reviewer's full text, recorded by `review --body` (keeps the
                         file:line evidence anchors the verdict label drops; optional)
  plan.md / diff.md / log.md / final.md   prose artifacts written by the model (this script doesn't touch them.
                                          If diff.md has `## Summary` / `## Risk` / `## Tests` /
                                          `## Unrelated diff` headings, `diff` renders them structured)

Exit codes: 0=success / 1=rig judged the work and said no (a failed acceptance gate, a
governance block, an actor without permission to accept) / 2=rig could not produce an
answer (bad usage, a task id that is not there, unreadable state, a git command that
failed). `state.die` is the second; `state.reject` is the first.
Dependencies: the installed rig-workbench runtime package
"""

import argparse
import sys

from .. import context_meter

from ..gh_requirement import advise_gh
from .accept import cmd_accept, cmd_diff, cmd_discard, cmd_gc, cmd_verify_provenance
from .anchors import cmd_scan_anchors
from ..assurance.assurance import cmd_receipt
from .cockpit import cmd_cockpit
from ..assurance.assurance_target import cmd_assurance_target
from ..assurance.assurance_wiring import cmd_assurance_derive
from ..assurance.contract import cmd_contract
from ..assurance.development_loop import cmd_dev_loop
from ..assurance.assurance_budget import cmd_budget_plan
from ..assurance.production_outcome import cmd_production_outcome
from ..assurance.provenance_graph import cmd_provenance
from ..assurance.synthesis import cmd_synthesis
from ..assurance.team_routing import cmd_route_team
from ..assurance.workflow_effectiveness import cmd_workflow_effectiveness
from ..assurance.intent import cmd_intent
from ..assurance.intent_wiring import cmd_derive
from ..assurance.knowledge_candidate import cmd_knowledge_candidate
from ..assurance.change_graph import cmd_change_graph
from ..assurance.anomaly_trigger import cmd_anomaly_trigger
from .config import (TASK_TYPES, VALID_CRITERION_STATUS, VALID_STEP_STATUS,
                     VALID_VERDICT)
from .confidence import cmd_confidence
from ..assurance.compose_options import cmd_compose_options, non_negative_diff
from .context_report import cmd_context, cmd_wakeups
from .destructive import cmd_scan_destructive
from .detection_corpus import cmd_drill_corpus
from .digest import cmd_digest
from .feedback import cmd_record_commit, cmd_record_outcome, cmd_trace_commit
from ..assurance.import_task import cmd_import
from .injection import cmd_scan_injection
from .instincts import (_INSTINCT_CONFIDENCE_THRESHOLD, _INSTINCT_DECAY_DAYS,
                        cmd_instincts)
from .lifecycle import cmd_gate, cmd_new, cmd_note, cmd_review, cmd_step
from .reporting import (cmd_audit, cmd_board, cmd_decision, cmd_flow, cmd_gates, cmd_log,
                        cmd_issue_candidates, cmd_operation, cmd_precheck, cmd_stats,
                        cmd_status, cmd_summary, cmd_tune)
from .ja_prose import cmd_scan_ja_prose
from .secrets import cmd_scan_secrets
from .stale_refs import cmd_stale_refs
from .streaming import cmd_stream_checks
from .route_cli import add_context_arguments as _add_route_context_arguments
from .route_cli import cmd_route


# Sub-commands that mention a missing `gh` / github/gh-stack. It is one stderr
# line and never a refusal — the tools are optional (see
# rig_workbench/gh_requirement.py). `new` is the front door of every rig task and
# the point where someone would still choose a stacked-PR flow, so that is where
# the note is worth reading; on status / board / log / diff / gate / stats /
# audit / the scanners it would be noise, so those say nothing.
_GH_ADVISORY_COMMANDS = {"new"}


def build_parser() -> argparse.ArgumentParser:
    """The subcommand wiring, built without parsing anything.

    Separate from `main` so a check can ask argparse what this CLI dispatches instead of
    reading how the registrations are spelled: `validation.catalog.check_workbench_routing`
    compares `sub.choices` against the route table, and a registration moved into a helper
    or a loop still shows up there. `check_workbench_catalog` asks the same question of
    SKILL.md §2 — whether the brick catalog a session reads names the surface at all.
    """
    parser = argparse.ArgumentParser(description="rig workbench — run-state / worktree / acceptance-gate manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("new", help="register a task and create an isolated worktree")
    p.add_argument("input", help="the user's natural-language task")
    p.add_argument("--type", required=True, help=f"task_type ({', '.join(TASK_TYPES)})")
    p.add_argument("--slug", help="short English slug for the task-id (derived from input if omitted)")
    p.add_argument("--base", help="explicit base branch name (defaults to the current branch)")
    _add_route_context_arguments(p)
    p.add_argument("--reason", help="reason for the recipe choice (for the banner and log)")
    p.add_argument("--no-worktree", action="store_true", help="skip worktree creation (read-only runs such as review)")
    p.add_argument("--runtime", choices=("auto", "native", "orca"), default="auto",
                   help="worktree runtime (default: auto; explicit orca never downgrades)")
    p.add_argument("--agent", metavar="ID",
                   help="start this agent (claude, codex, ...) in a fresh session inside the "
                        "new worktree, handing it a rig task package rather than this "
                        "session's transcript (#460). Orca runtime only: native creates a "
                        "directory and starts nothing, and says so rather than ignoring this")
    p.add_argument("--budget-minutes", type=float,
                   help="estimated time in minutes. NOT a limit: nothing stops or fails when a "
                        "task goes over — status/board flag it and the run continues (#281). The "
                        "word 'budget' reads as a cap, so this says outright that it is not one")
    p.add_argument("--caller",
                   help="name the harness invoking rig, recorded on the task for its assurance "
                        "receipt (#416, #428). This is a declaration; without it rig records only "
                        "what it can infer from the environment, marked as an inference")
    p.add_argument("--issue", metavar="REF",
                   help="the issue this run is against (#123, or owner/repo#123), recorded on "
                        "the task and mirrored into the cross-project log so the board can group "
                        "runs by issue (#548). A declaration: rig never reads a reference out of "
                        "the task text, because mentioning an issue is not working on one")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("import", help="register a change rig did not produce — an external "
                                      "orchestrator's immutable commit — as an ordinary task, so "
                                      "rig's isolation / sensors / gate / governance rule on it (#429)")
    p.add_argument("--head", required=True,
                   help="the change to verify. A commit SHA names an object that cannot move and "
                        "is preferred; a branch or tag is accepted and recorded as the movable "
                        "name it is")
    p.add_argument("--base", help="base branch the change is measured against (defaults to the current branch)")
    p.add_argument("--type", required=True, help=f"task_type ({', '.join(TASK_TYPES)})")
    p.add_argument("--producer", required=True,
                   help="who produced the change (an orchestrator, a CI job, a person). A "
                        "declaration: rig verifies the commit, never the account of its origin")
    p.add_argument("--producer-runtime", help="the runtime/model the producer ran on, if stated")
    p.add_argument("--producer-run-id", help="the producer's own run identifier, kept as provenance")
    p.add_argument("--producer-url", help="a link back to the producing run, kept as provenance")
    p.add_argument("--producer-claim", action="append", metavar="NAME=VALUE",
                   help="something the producer reports about its own work (e.g. tests=passed). "
                        "Recorded next to rig's verdict and never as part of it — every claim "
                        "carries gate_effect: none, and no code path leads from one to the gate "
                        "(repeatable)")
    p.add_argument("--summary", metavar="FILE",
                   help="an authored diff summary. Without it rig derives one from the imported "
                        "commit messages and labels it as derived, because `accept` requires a "
                        "summary and a headless producer writes none")
    p.add_argument("--input", help="the task description (defaults to the imported commit's subject)")
    p.add_argument("--slug", help="short English slug for the task-id (derived from the input if omitted)")
    p.add_argument("--reason", help="reason for the recipe choice (for the banner and log)")
    p.add_argument("--budget-minutes", type=float,
                   help="estimated time in minutes. NOT a limit — going over is flagged, never "
                        "stopped (#281)")
    p.add_argument("--caller", help="name the harness invoking rig (#416, #428)")
    p.add_argument("--runtime", choices=("auto", "native", "orca"), default="auto",
                   help="worktree runtime (default: auto; explicit orca never downgrades)")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("contract", help="the machine answer an external orchestrator acts on: "
                                        "acceptable / not-acceptable / pending / execution-error, "
                                        "with an exit code per status (#429)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--json", action="store_true",
                   help="emit rig.assurance-contract/v1 as JSON")
    p.set_defaults(func=cmd_contract)

    p = sub.add_parser("intent", help="validate an executable intent contract and report what "
                                      "it leaves unchecked or undeclared (#435)")
    p.add_argument("file", help="path to a rig.intent-contract/v1 JSON document")
    p.add_argument("--json", action="store_true", help="emit the summary as JSON")
    p.set_defaults(func=cmd_intent)

    p = sub.add_parser("intent-derive",
                       help="derive a workflow floor or an assurance target from an intent "
                            "contract's declared requirements (#476)")
    p.add_argument("file", help="path to a rig.intent-contract/v1 JSON document")
    p.add_argument("--against", required=True,
                   help="path to a JSON array: the component catalog for --floor, the gate's "
                        "criteria for --target")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--floor", action="store_true",
                      help="the steps declared requirements put on a workflow's floor")
    what.add_argument("--target", action="store_true",
                      help="the assurance target declared requirements ask for")
    p.add_argument("--json", action="store_true", help="emit the result as JSON")
    p.set_defaults(func=cmd_derive)

    p = sub.add_parser("assurance-derive",
                       help="derive the workflow floor an assurance target needs, from a "
                            "declared axis-value to steps mapping (#479)")
    p.add_argument("target", help="path to a rig.assurance-target/v1 JSON document")
    p.add_argument("--requires", required=True,
                   help="path to a JSON object {axis: {value: [{id, source, reason}, ...]}}: "
                        "which steps reach each outcome. Declared by you, not by rig — an "
                        "axis-value pair it does not cover is refused, not skipped")
    p.add_argument("--against", required=True,
                   help="path to a JSON array: the component catalog")
    p.add_argument("--json", action="store_true", help="emit the result as JSON")
    p.set_defaults(func=cmd_assurance_derive)

    p = sub.add_parser("assurance-target",
                       help="compare a machine-readable assurance target against what a "
                            "task's receipt recorded; never downgrades quietly (#434)")
    p.add_argument("task_id")
    p.add_argument("target", help="path to a rig.assurance-target/v1 JSON document")
    p.add_argument("--json", action="store_true", help="emit the comparison as JSON")
    p.set_defaults(func=cmd_assurance_target)

    p = sub.add_parser(
        "knowledge-candidate",
        help="check whether a submitted knowledge candidate is explicitly supported by every "
             "record it cites (#440)")
    p.add_argument("candidate", nargs="?",
                   help="path to a rig.knowledge-candidate/v1 JSON document (assess it, or "
                        "--register it into the promotion lifecycle)")
    p.add_argument("--json", action="store_true",
                   help="emit the rig.knowledge-candidate-assessment/v1 result")
    # The promotion lifecycle (#440 stage 2) rides on this subcommand rather than adding
    # one: candidate → evaluated → approved → active → deprecated, one step at a time,
    # recorded in the append-only .rig/org-knowledge.jsonl.
    p.add_argument("--register", action="store_true",
                   help="enter a *supported* candidate into the lifecycle at `candidate`")
    p.add_argument("--promote", metavar="ID", help="move a registered record one step")
    p.add_argument("--to", metavar="STATE",
                   help="the next state: evaluated | approved | active | deprecated | rolled_back")
    p.add_argument("--actor", help="who is approving (required from `approved` on; never inferred)")
    p.add_argument("--reason", help="why (required from `approved` on)")
    p.add_argument("--list", action="store_true", dest="list_records",
                   help="every registered record with its current state")
    p.add_argument("--state", help="filter --list by state")
    p.add_argument("--history", metavar="ID", help="one record's full path through the ledger")
    p.add_argument("--active", action="store_true",
                   help="only the active rules, with their citations, as a consumer would read them")
    p.set_defaults(func=cmd_knowledge_candidate)

    p = sub.add_parser(
        "change-graph",
        help="check whether a caller-authored cross-repository change graph admits an "
             "execution order under its declared dependencies (#441)")
    p.add_argument("graph", help="path to a rig.change-graph/v1 JSON document")
    p.add_argument("--json", action="store_true",
                   help="emit the rig.change-graph-assessment/v1 result")
    p.set_defaults(func=cmd_change_graph)

    p = sub.add_parser(
        "anomaly-trigger",
        help="check whether an external anomaly event declares enough supported material to "
             "start investigation (#442)")
    p.add_argument("event", help="path to a rig.production-anomaly-event/v1 JSON document")
    p.add_argument("--json", action="store_true",
                   help="emit the rig.production-anomaly-trigger-assessment/v1 result")
    p.set_defaults(func=cmd_anomaly_trigger)

    p = sub.add_parser("synthesise",
                       help="validate a proposed workflow against the component catalog and "
                            "the policy floor a planner may not shrink (#432)")
    p.add_argument("workflow", help="path to a rig.resolved-workflow/v1 JSON document")
    p.add_argument("catalog", help="path to a JSON array of registered component ids")
    p.add_argument("--required", help="path to a JSON object mapping a mandatory step id to "
                                      "why it is required — a string for a policy step, or "
                                      "{\"source\": ..., \"reason\": ...} to record who "
                                      "requires it (e.g. operator-requested)")
    p.add_argument("--json", action="store_true",
                   help="emit the resolution report as JSON (the workflow is nested under "
                        "'workflow')")
    p.set_defaults(func=cmd_synthesis)

    p = sub.add_parser("dev-loop",
                       help="judge an autonomous development loop against its bounds and its "
                            "handoff against the receipt (#431)")
    p.add_argument("task", nargs="?", help="task id (default: the active one)")
    p.add_argument("cycles", help="path to a rig.development-cycles/v1 JSON document")
    p.add_argument("--max-cycles", type=int, help="cycles before the loop must stop")
    p.add_argument("--repeated-failure", type=int,
                   help="consecutive identical failures before the loop must stop")
    p.add_argument("--no-progress", type=int,
                   help="consecutive cycles ending with the same product before it must stop")
    p.add_argument("--json", action="store_true", help="emit the handoff judgement as JSON")
    p.set_defaults(func=cmd_dev_loop)

    p = sub.add_parser("route-team",
                       help="check an agent-team routing record against the hard constraints "
                            "a policy states (#438)")
    p.add_argument("routing", help="path to a rig.team-routing/v1 JSON document")
    p.add_argument("--constraints", required=True,
                   help="path to a JSON object with 'identity' (required) and optionally "
                        "'approved', 'capable', 'measured' (who may take an assurance role), "
                        "'also_independent', 'required' and 'task' (which change these were "
                        "chosen for)")
    p.add_argument("--json", action="store_true", help="emit the check as JSON")
    p.set_defaults(func=cmd_route_team)

    p = sub.add_parser("budget-plan",
                       help="choose among candidate plans that clear the assurance floor, "
                            "within a budget (#439)")
    p.add_argument("plans", help="path to a rig.assurance-budget/v1 JSON document")
    p.add_argument("--budget", required=True,
                   help="path to a JSON object stating 'required' (the assurance floor) and "
                        "'task' (which change it was chosen for), and optionally 'max_cost', "
                        "'max_latency_seconds', 'optimisation' and 'seconds_per_unit_cost' "
                        "(needed by, and only by, 'balanced')")
    p.add_argument("--json", action="store_true", help="emit the choice as JSON")
    p.set_defaults(func=cmd_budget_plan)

    p = sub.add_parser("provenance",
                       help="trace why a node exists and what supports it, with confirmed and "
                            "inferred relations kept apart (#436)")
    p.add_argument("graph", help="path to a rig.provenance-graph/v1 JSON document")
    p.add_argument("node", help="the node id to trace from")
    p.add_argument("--direction", choices=("up", "down", "both"), default="both",
                   help="follow edges out of the node, into it, or both (default: both)")
    p.add_argument("--no-resolve", action="store_true",
                   help="do not look up whether each confirmed authority exists; the answer "
                        "then says so")
    p.add_argument("--json", action="store_true", help="emit the trace as JSON")
    p.set_defaults(func=cmd_provenance)

    p = sub.add_parser("expected-outcome",
                       help="compare a declared expected production outcome against measured "
                            "observations: `record-outcome` records the ok/incident flag, "
                            "this judges a declared metric against its baseline, target and "
                            "window (#437). An objective declares baseline/target and the "
                            "'direction' improvement runs in; a guardrail declares one bound "
                            "named after the side it holds — 'at_most' is a ceiling, "
                            "'at_least' a floor — and has no direction")
    p.add_argument("expected", help="path to a rig.expected-outcome/v1 JSON document")
    p.add_argument("--observed", required=True,
                   help="path to a rig.production-observation/v1 JSON document. It states "
                        "values, never targets: the bar is declared in the expectation, and "
                        "'target'/'baseline'/'at_most'/'at_least'/'status' are refused by "
                        "name here")
    p.add_argument("--as-of", required=True,
                   help="ISO 8601 timestamp with an offset: when the window is judged. "
                        "Required, because defaulting to now would silently declare every "
                        "observation window closed")
    p.add_argument("--task", help="run id: cross-check the change against the receipt, print "
                                  "the assurance status and the recorded ok/incident flag "
                                  "beside the production one (never combined with it), and "
                                  "record the comparison under the run")
    p.add_argument("--json", action="store_true", help="emit the comparison as JSON")
    p.set_defaults(func=cmd_production_outcome)

    p = sub.add_parser("effectiveness",
                       help="derive only recorded workflow metrics and caller-bounded failure "
                            "patterns (#433 §1–2)")
    p.add_argument("--query", required=True,
                   help="closed JSON query defining recurrence, lateness, and repair limits")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_workflow_effectiveness)

    p = sub.add_parser("route", help="resolve a task capability without installing or writing")
    p.add_argument("--type", required=True, help=f"task_type ({', '.join(TASK_TYPES)})")
    _add_route_context_arguments(p)
    p.add_argument("--json", action="store_true", help="emit the exact route record")
    p.set_defaults(func=cmd_route)

    p = sub.add_parser("compose-options", help="derive the five deterministic choices for interactive composition")
    p.add_argument("--type", required=True, choices=tuple(TASK_TYPES), help="classified task type")
    p.add_argument("--diff", type=non_negative_diff,
                   help="non-negative added plus removed lines; omit when unobservable")
    p.add_argument("--json", action="store_true", help="emit rig.compose-options/v1")
    p.set_defaults(func=cmd_compose_options)

    p = sub.add_parser("step", help="record step progress")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--set", action="append", required=True, metavar="STEP=STATUS",
                   help=f"status: {', '.join(VALID_STEP_STATUS)} (repeatable)")
    p.set_defaults(func=cmd_step)

    p = sub.add_parser("gate", help="record and evaluate acceptance-gate criteria")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--set", action="append", metavar="CRITERION=STATUS[:DETAIL]",
                   help=f"status: {', '.join(VALID_CRITERION_STATUS)} (append DETAIL after a colon)")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("diff", help="show the diff against base in a structured format")
    p.add_argument("task_id", nargs="?")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("accept", help="check accept_requirements and the gate, then squash-apply into the main working tree")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--force", action="store_true", help="apply despite an unmet gate (recorded; missing structural preconditions cannot be overridden)")
    p.set_defaults(func=cmd_accept)

    p = sub.add_parser("confidence", help="show reviewer confidence from drill-measured detection rate (#301)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--persona", help="(reserved for future single-persona lookup; unused)")
    p.set_defaults(func=cmd_confidence)

    p = sub.add_parser("drill-corpus", help="/rig:drill fixture corpus: list the pre-built cases, "
                       "materialize one into a throwaway git repo, or score reviews against the answer key")
    p.add_argument("action", choices=("list", "materialize", "score", "calibrate-judge"))
    p.add_argument("case", nargs="?", help="with materialize: which case id")
    p.add_argument("--cases", nargs="+", help="restrict to these case ids (default: all)")
    p.add_argument("--into", help="with materialize: target directory (default: a fresh temp dir)")
    p.add_argument("--reviews", metavar="PATH",
                   help="with score: JSON of {case-id: {persona: review text or @path}}")
    p.add_argument("--append", metavar="PATH",
                   help="with score: append the scored row to this jsonl (e.g. .rig/drill-results.jsonl)")
    p.add_argument("--judge", metavar="PROVIDER", default=None,
                   help="with score: adjudicate each credited finding's direction with "
                        "this provider (drill instruction 3-b; default judge: codex, a "
                        "different model family from the reviewers being scored). "
                        "Without it the row is written `adjudicated: false` and yields "
                        "no detection rate")
    p.add_argument("--judge-model", metavar="MODEL", default=None,
                   help="with --judge: model for the judge provider")
    p.add_argument("--judge-ledger", metavar="PATH", default=None,
                   help="with --judge: JSONL of judge verdicts, keyed by content hash. "
                        "Read before calling, appended after, so a replay is "
                        "deterministic and only new content reaches a provider")
    p.add_argument("--judge-offline", action="store_true",
                   help="with --judge-ledger: answer only from the ledger and never "
                        "call a provider; pairs it has not seen stay unadjudicated")
    p.add_argument("--workspace", metavar="CASE=DIR", action="append", default=[],
                   help="with score: the directory a case was materialized into, so a "
                        "reviewer's absolute `file:line` anchors resolve (repeatable)")
    p.add_argument("--json", action="store_true", help="with list: machine-readable output")
    p.set_defaults(func=cmd_drill_corpus)

    p = sub.add_parser("record-commit", help="link the final commit SHA of an accepted change to its task (#289, #300)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("sha", nargs="?", help="defaults to the current HEAD")
    p.set_defaults(func=cmd_record_commit)

    p = sub.add_parser("record-outcome", help="record a production outcome for a task (#289, #300)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--status", required=True, choices=("ok", "incident"), help="what actually happened")
    p.add_argument("--note", help="free-text detail")
    p.add_argument("--source", choices=("person", "ci", "deploy-check", "monitor"),
                   default="person", help="where the outcome was observed (default: person)")
    p.add_argument("--url", help="a link to what was observed (a CI run, a check, an alert)")
    p.add_argument("--commit", metavar="SHA",
                   help="find the task by its linked commit or imported head instead of its id "
                        "(what a job after the merge knows)")
    p.add_argument("--fixed-by", metavar="TASK_ID",
                   help="the task that repairs this one, linked in both records")
    p.set_defaults(func=cmd_record_outcome)

    p = sub.add_parser("trace-commit", help="reverse-look-up a commit SHA to its task, gate prediction, and recorded outcome (#289, #300)")
    p.add_argument("sha", help="the commit SHA to look up")
    p.set_defaults(func=cmd_trace_commit)

    p = sub.add_parser("receipt", help="build the task's portable Assurance Receipt "
                                       "(rig.assurance-receipt/v1) — a projection of the "
                                       "recorded gate/provenance/approvals, judging nothing (#428)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--json", action="store_true", help="print the receipt as JSON")
    p.add_argument("--markdown", action="store_true", help="print the human-readable rendering")
    p.add_argument("--verify", action="store_true",
                   help="check a previously built receipt still matches the files it "
                        "projected; exits non-zero when it is stale")
    p.set_defaults(func=cmd_receipt)

    p = sub.add_parser("verify-provenance", help="verify an accepted task's signed provenance record (#299)")
    p.add_argument("task_id", nargs="?")
    p.set_defaults(func=cmd_verify_provenance)

    p = sub.add_parser("discard", help="discard the worktree and branch (keeps the run log)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--yes", action="store_true", help="final confirmation for discarding")
    p.add_argument("--local-cleanup", action="store_true",
                   help="the worktree belongs to a runtime that is not usable here (#463): "
                        "remove the checkout with git anyway, and record on the task that its "
                        "runtime never saw the disposal. Never automatic — dropping to a "
                        "different runtime silently would delete a directory rig no longer "
                        "owns and report success")
    p.set_defaults(func=cmd_discard)

    p = sub.add_parser("status", help="show the run state of the current (or given) task")
    p.add_argument("task_id", nargs="?")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("board", help="dashboard listing all tasks (active only by default)")
    p.add_argument("--all", action="store_true", help="show all tasks including accepted/discarded")
    p.set_defaults(func=cmd_board)

    p = sub.add_parser("log", help="list past run logs")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("cockpit", help="read-only Mission Control aggregating board/gate/drill/cost/audit onto one screen (#307)")
    p.set_defaults(func=cmd_cockpit)

    p = sub.add_parser("gates", help="show the acceptance-gate preset definitions")
    p.add_argument("--json", action="store_true",
                   help="emit the presets as a rig.gates/v1 envelope (rig_workbench/jsonio.py)")
    p.set_defaults(func=cmd_gates)

    p = sub.add_parser("gc", help="age-based disposal of temporary visual-verification images (visual/) (patterns/visual-artifacts), "
                                    "and Codex brokers left running by removed rig worktrees")
    p.add_argument("--older-than", help="remove items older than this many days (e.g. 14d; default 14d)")
    p.add_argument("--dry-run", action="store_true", help="only show candidates, without deleting")
    p.set_defaults(func=cmd_gc)

    p = sub.add_parser("review", help="record per-persona verdicts for review tasks (for stats)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--set", action="append", required=True, metavar="PERSONA=VERDICT",
                   help=f"verdict: {', '.join(VALID_VERDICT)} (repeatable)")
    p.add_argument("--body", action="append", metavar="PERSONA=@PATH",
                   help="persist that reviewer's full text (read from PATH) to "
                        ".rig/runs/<task_id>/reviews/<persona>.md, keeping its file:line "
                        "evidence anchors (optional, repeatable; the persona needs a --set verdict)")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("note", help="attach a hand-off note to a run: what a later run touching "
                                    "the named artifacts should know (#548)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("text", help="the note, at most 2000 characters; a record of what this run "
                                "knew, not a message to anyone in particular")
    p.add_argument("--about", action="append", metavar="PATH",
                   help="a relative path inside the task the note is about (repeatable); the "
                        "subject of a hand-off is an artifact, so a later run can open it")
    p.set_defaults(func=cmd_note)

    p = sub.add_parser("scan-secrets", help="deterministic secret scan (machine backing for no_secret_leak; findings are always masked)")
    p.add_argument("paths", nargs="*", help="files/directories to scan (default: current directory)")
    p.add_argument("--diff", metavar="TASK_ID", help="scan only the task worktree's diff vs its base commit")
    p.set_defaults(func=cmd_scan_secrets)

    p = sub.add_parser("scan-ja-prose", help="diff-scoped textlint-ja-style lint of the added Japanese "
                       "prose in a task (machine backing for ja_lint_clean; the companion "
                       "ja_prose_ai_smell_reviewed reads the ai-smell-reviewer verdict, never a score)")
    p.add_argument("task_id", nargs="?", help="task id (default: the most recent task)")
    p.set_defaults(func=cmd_scan_ja_prose)

    p = sub.add_parser("scan-injection", help="deterministic prompt-injection-marker scan "
                       "(machine backing for no_injection_markers; invisible Unicode is fail-grade, "
                       "override phrases warning-grade)")
    p.add_argument("paths", nargs="*", help="files/directories to scan "
                   "(default: the repo's prose surfaces — .claude/rig.md, .claude/rig/knowledge, "
                   ".claude/rig/personas, .rig/recipes/*.md)")
    p.add_argument("--diff", metavar="TASK_ID",
                   help="scan the task worktree's diff vs base + its prose surfaces (what the gate sensor sees)")
    p.add_argument("--deps", action="store_true",
                   help="scan dependency trees' prose files (node_modules/vendor/third_party "
                        "*.md/*.rst/*.txt) for agent-directed hidden instructions — explicit "
                        "opt-in, never part of the default surfaces (#320)")
    p.set_defaults(func=cmd_scan_injection)

    p = sub.add_parser("scan-anchors", help="deterministic evidence-anchor check over reviewer "
                       "bodies (machine backing for the opt-in evidence_anchors_resolve; "
                       "does every `file.py:42` a reviewer cited point at a line that exists?)")
    p.add_argument("paths", nargs="*", help="reviewer body files, or directories whose *.md are "
                   "bodies; anchors resolve against the repo root with no base commit")
    p.add_argument("--diff", metavar="TASK_ID",
                   help="scan the bodies recorded for a task (.rig/runs/<task-id>/reviews/*.md) "
                        "against its worktree and base commit (what the gate sensor sees)")
    p.set_defaults(func=cmd_scan_anchors)

    p = sub.add_parser("stream-checks", help="mid-implementation lightweight checks — fast "
                       "secret/injection/destructive/evidence-anchor sensors as hints; "
                       "never blocks the gate (#302)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--watch", action="store_true",
                   help="poll and re-scan when the diff or a recorded review body changes")
    p.add_argument("--interval", type=float, default=5.0, help="poll interval seconds (with --watch; default 5)")
    p.add_argument("--max-passes", type=int, default=None, help="stop after N passes (with --watch; default unbounded)")
    p.set_defaults(func=cmd_stream_checks)

    p = sub.add_parser("stale-refs", help="stale path-reference check over the manifest and "
                       "project knowledge (WARN-only, exit 0; backtick-quoted relative paths only) (#316)")
    p.add_argument("paths", nargs="*", help="files/directories to scan "
                   "(default: .claude/rig.md + .claude/rig/knowledge/**/*.md)")
    p.set_defaults(func=cmd_stale_refs)

    p = sub.add_parser("scan-destructive", help="deterministic destructive-command scan "
                       "(machine backing for no_destructive_operation; rm -rf / mkfs / dd / DROP DATABASE "
                       "are fail-grade, context-dependent patterns warning-grade) (#315)")
    p.add_argument("paths", nargs="*", help="files/directories to scan (default: current directory)")
    p.add_argument("--diff", metavar="TASK_ID", help="scan only the task worktree's diff vs its base commit")
    p.set_defaults(func=cmd_scan_destructive)

    p = sub.add_parser("digest", help="periodic telemetry digest in Markdown (runs / gates / force-accepts / rubber-stamps / drills)")
    p.add_argument("--period", choices=("week", "month"), default="week",
                   help="rolling window: week = last 7 days (default), month = last 30 days")
    p.add_argument("--out", metavar="PATH", help="write the Markdown to this file instead of stdout")
    p.set_defaults(func=cmd_digest)

    p = sub.add_parser("stats", help="aggregate past runs (by recipe, by gate, verifier rubber-stamp detection)")
    p.add_argument("--recipe", help="filter by recipe name")
    p.add_argument("--verifier", help="filter by persona name (only runs recorded in review.json)")
    p.add_argument("--last", help="restrict to the last N days (e.g. 30d)")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("instincts", help="list/manage the continuous cross-session instinct-learning layer (#306)")
    p.add_argument("--add", metavar="TEXT", help="record an instinct candidate "
                   "(300 chars max; rejected if it contains a secret/local path)")
    p.add_argument("--evidence", help="with --add: a short explanation of why this is believed")
    p.add_argument("--task-id", help="with --add: the task_id this candidate came from")
    p.add_argument("--confidence", type=float, default=0.5, help="with --add: initial confidence (default 0.5)")
    p.add_argument("--supersedes", help="with --add: explicitly mute this id, replacing it with the new one")
    p.add_argument("--mute", metavar="ID", help="mute the given id (stops being injected)")
    p.add_argument("--expire", metavar="ID", help="set the given id to expired")
    p.add_argument("--promote", metavar="ID",
                   help="move the given id to the host tier (~/.rig/instincts.jsonl) so it is "
                        "injected in every repo. For facts about the harness or the machine, "
                        "not about this codebase — one record at a time, never a whole store")
    p.add_argument("--demote", metavar="ID",
                   help="move the given id back from the host tier into this repo (undoes --promote)")
    p.add_argument("--generate-checks", action="store_true",
                   help="convert instincts this tool recognizes into `checks:` entries and write "
                        "them into a project recipe (.rig/recipes/<name>.md). Instincts it does "
                        "not recognize are reported, not silently skipped")
    p.add_argument("--recipe", default="bugfix", metavar="NAME",
                   help="with --generate-checks: which project recipe to edit (default: bugfix)")
    p.add_argument("--step", metavar="ID",
                   help="with --generate-checks: which step to attach the checks to (default: the last)")
    p.add_argument("--min-confidence", type=float, metavar="F",
                   help="with --generate-checks: floor on instinct confidence "
                        f"(default: the injection threshold, {_INSTINCT_CONFIDENCE_THRESHOLD})")
    p.add_argument("--dry-run", action="store_true",
                   help="with --generate-checks: report what would be written and stop")
    p.add_argument("--decay", action="store_true",
                   help=f"decay active instincts whose last_seen hasn't refreshed in {_INSTINCT_DECAY_DAYS}+ days")
    p.add_argument("--inject-preview", action="store_true",
                   help="preview what would actually be injected at the next session start")
    p.add_argument("--json", action="store_true",
                   help="with --inject-preview: machine-readable JSON (for hooks/inject-instincts.sh)")
    p.set_defaults(func=cmd_instincts)

    p = sub.add_parser("context", help="how much of the parent session's context rig's own "
                       "output has consumed (`.rig/context.jsonl`) — the measurement "
                       "context-minimal never had")
    p.add_argument("--since-days", type=int, help="restrict to the last N days (default: all)")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("wakeups", help="count task-notification wake-ups that carried nothing "
                       "new, in Claude Code transcripts; optionally judge them against a "
                       "down-only ceiling")
    p.add_argument("--transcripts", nargs="+", metavar="PATH", required=True,
                   help="Claude Code session transcripts: jsonl files or directories "
                        "(non-recursive *.jsonl)")
    p.add_argument("--since-days", type=int,
                   help="only files whose mtime is within the last N days (default: all)")
    p.add_argument("--json", action="store_true", help="machine-readable output (rig.wakeups/v1)")
    p.add_argument("--ratchet", metavar="FILE",
                   help="judge against the ceiling in FILE (suggested: .rig/wakeups-ceiling.json): "
                        "exit 1 over it, 3 when the sample cannot be judged")
    p.add_argument("--init", action="store_true",
                   help="with --ratchet: create FILE at the measured value; refuses an existing FILE")
    p.add_argument("--tighten", action="store_true",
                   help="with --ratchet: lower the ceiling to the measured value; never raises it")
    p.set_defaults(func=cmd_wakeups)

    p = sub.add_parser("summary", help="what a person is shown beside the contract: the "
                                       "whole diff and reviews (intro) or only the four points "
                                       "a person judges (mature), as the policy's "
                                       "summary_stage sets (brief stage 7)")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--stage", choices=("intro", "mature"),
                   help="override the stage the policy sets for this change")
    p.add_argument("--json", action="store_true", help="emit rig.human-summary/v1 as JSON")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("operation", help="how hard an operation is to undo (reversible / "
                       "hard-to-reverse / irreversible), as rig's defaults and the govern policy "
                       "declare it; recorded to .rig/audit.jsonl, not enforced yet "
                       "(frontier-engineering brief, stage 4)")
    p.add_argument("kind", nargs="?", help="the operation, e.g. merge_default_branch "
                   "(omit to list every known operation by tier)")
    p.add_argument("--no-record", action="store_true",
                   help="classify without writing to .rig/audit.jsonl")
    p.add_argument("--json", action="store_true",
                   help="machine-readable output (rig.operation-classification/v1)")
    p.set_defaults(func=cmd_operation)

    p = sub.add_parser("decision", help="the decision inbox: a question a run needs a person "
                       "for, kept in .rig/decisions.jsonl instead of a conversation; open "
                       "decisions hold the queue items they name until answered")
    p.add_argument("action", choices=["raise", "list", "answer", "ack", "withdraw"],
                   help="raise a request, list the inbox, answer, acknowledge an auto-proceeded "
                        "one, or withdraw one that is no longer needed")
    p.add_argument("ids", nargs="*", help="decision ids (answer / ack / withdraw)")
    p.add_argument("--question", help="raise: what has to be decided")
    p.add_argument("--option", action="append", metavar="KEY=label",
                   help="raise: one option (repeat; at least two)")
    p.add_argument("--recommend", metavar="KEY", help="raise: the option the worker would take")
    p.add_argument("--class", dest="klass", default="unclassified",
                   choices=["reversible", "direction", "irreversible", "policy_reserved",
                            "unclassified"],
                   help="raise: only reversible proceeds on the recommendation; the rest wait "
                        "(default: unclassified, which waits)")
    p.add_argument("--evidence", action="append", metavar="TEXT",
                   help="raise: what the recommendation rests on (repeatable)")
    p.add_argument("--blocks-queue", action="append", metavar="ID",
                   help="raise: a local queue item that must wait for the answer (repeatable)")
    p.add_argument("--task", help="raise: the workbench task that asked")
    p.add_argument("--source", help="raise: who asked (a session, a worker)")
    p.add_argument("--choose", metavar="KEY", help="answer: the option chosen")
    p.add_argument("--recommended", action="store_true",
                   help="answer: take each named decision's recommendation")
    p.add_argument("--note", help="answer / withdraw: a note kept with the record")
    p.add_argument("--all", action="store_true", help="list: include settled decisions")
    p.add_argument("--json", action="store_true",
                   help="machine-readable output (list: rig.decision-inbox/v1)")
    p.set_defaults(func=cmd_decision)

    p = sub.add_parser("precheck", help="run the gate's deterministic sensors (secrets, destructive "
                       "commands, injection markers) over the current branch's unfinished work — "
                       "no rig task needed, nothing written (frontier-engineering brief, stage 2)")
    p.add_argument("--base", metavar="REF",
                   help="compare against the merge base with REF (default: the first of "
                        "origin/HEAD, origin/main, origin/master, main, master that exists)")
    p.add_argument("--path", metavar="DIR", help="a directory inside the working tree (default: .)")
    p.add_argument("--json", action="store_true", help="machine-readable output (rig.precheck/v1)")
    p.set_defaults(func=cmd_precheck)

    p = sub.add_parser("flow", help="where merged pull requests spend their lead time, and how "
                       "often a person had to step in (frontier-engineering brief, stage 1)")
    p.add_argument("--repo", metavar="OWNER/NAME", help="fetch merged pull requests through `gh api`")
    p.add_argument("--from", dest="input", metavar="FILE",
                   help="read rig.flow-input/v1 records instead of fetching (see --dump)")
    p.add_argument("--since-days", type=int, default=14,
                   help="with --repo: pull requests merged in the last N days (default 14)")
    p.add_argument("--tags-from", metavar="PATH",
                   help="with --repo: a local clone to date releases from (first tag containing "
                        "the merge commit); without it the release-wait phase is not measured")
    p.add_argument("--dump", metavar="FILE", help="with --repo: also write the fetched records")
    p.add_argument("--agent-pattern",
                   help="regex over a commit message marking it as an agent's (default: "
                        "Co-Authored-By naming Claude/Codex/Copilot/Anthropic/OpenAI, or "
                        "Claude-Session:); bot authors always count")
    p.add_argument("--json", action="store_true", help="machine-readable output (rig.flow/v1)")
    p.set_defaults(func=cmd_flow)

    p = sub.add_parser("tune", help="modules where people keep stepping in on agent work, and "
                       "the kind of fix each points to (test / steering / gate); rig names where "
                       "to look, a person writes the fix (frontier-engineering principle 10)")
    p.add_argument("--repo", metavar="OWNER/NAME",
                   help="fetch merged pull requests, their changed paths and review comments "
                        "through `gh api`")
    p.add_argument("--from", dest="input", metavar="FILE",
                   help="read rig.flow-input/v1 records saved by `wb tune --dump`")
    p.add_argument("--since-days", type=int, default=28,
                   help="with --repo: pull requests merged in the last N days (default 28)")
    p.add_argument("--dump", metavar="FILE", help="with --repo: also write the fetched records")
    p.add_argument("--min-prs", type=int, default=2,
                   help="list a module once interventions landed in it on this many pull "
                        "requests (default 2)")
    p.add_argument("--depth", type=int, default=2,
                   help="directories that name a module when no features/ packages/ apps/ "
                        "modules/ services/ segment does (default 2)")
    p.add_argument("--agent-pattern",
                   help="regex over a commit message marking it as an agent's (as `wb flow`)")
    p.add_argument("--json", action="store_true",
                   help="machine-readable output (rig.tune-candidates/v1)")
    p.set_defaults(func=cmd_tune)

    p = sub.add_parser("issue-candidates", help="collect evidence for issue drafts (wb tune "
                       "report, unfixed incidents, TODO/FIXME with no issue) and mark what open "
                       "issues already cover; files nothing (the issue-supply recipe drafts, a "
                       "person adopts)")
    p.add_argument("--tune", metavar="FILE", help="a `wb tune --json` report (rig.tune-candidates/v1)")
    p.add_argument("--repo", metavar="OWNER/NAME",
                   help="compare with this repository's open issues through `gh api`; without "
                        "it every candidate is reported unchecked")
    p.add_argument("--path", metavar="DIR", help="the working tree to scan for markers (default: .)")
    p.add_argument("--min-markers", type=int, default=3,
                   help="markers a module needs to become a candidate (default 3)")
    p.add_argument("--no-markers", action="store_true", help="skip the TODO/FIXME scan")
    p.add_argument("--no-incidents", action="store_true",
                   help="skip incidents recorded with `record-outcome`")
    p.add_argument("--json", action="store_true",
                   help="machine-readable output (rig.issue-candidates/v1)")
    p.set_defaults(func=cmd_issue_candidates)

    p = sub.add_parser("audit", help="list the audit log of `accept --force` etc. (`.rig/audit.jsonl`)")
    p.add_argument("--limit", type=int, help="show only the latest N entries")
    p.add_argument("--action", help="filter by action name (e.g. accept_force)")
    p.add_argument("--since", help="show only entries since YYYY-MM-DD")
    p.set_defaults(func=cmd_audit)

    return parser


def main() -> None:
    args = build_parser().parse_args()
    # Installed after parsing so `--help` and usage errors, which argparse writes and
    # exits on, are not counted as run output.
    context_meter.install(f"wb {args.cmd}", sys.argv[1:])
    if args.cmd in _GH_ADVISORY_COMMANDS:
        advise_gh(f"workbench {args.cmd}")
    args.func(args)


if __name__ == "__main__":
    main()
