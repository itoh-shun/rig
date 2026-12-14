"""What a person is shown beside rig's verdict, by stage (frontier-engineering brief, stage 7).

Principle 7 has people read AI output line by line at first, to learn where a model is
strong and where it is not, and later hand the first rounds to AI reviewers and keep for
themselves what only they should judge. The summary follows the same two stages:

    intro    the contract, the whole diff and every reviewer's full text
    mature   the contract and four points only: design and architecture, upstream and
             downstream impact, security boundaries, and operations that are hard to undo

A team switches a module to `mature` in the govern policy's `summary_stage`
(`govern.summary_stage`), from the intervention record (`wb flow`), never rig on its own.

The four points say where to look, not what to conclude. Each carries the evidence rig has
(reviewer verdicts, failed checks, deleted and renamed files, paths that look like a
migration or a deployment) and `needs_judgement`, which is true when that evidence is
there. `needs_judgement: false` means rig found nothing to point at, not that a person
need not look.
"""

from __future__ import annotations

import re

from ..govern.summary_stage import INTRO, MATURE, STAGES, stage_for  # noqa: F401 — re-exported

SCHEMA = "rig.human-summary/v1"

#: Paths whose change is one of the operations `govern.operations` classifies.
_OPERATION_PATHS = (
    ("apply_shared_migration", re.compile(
        r"(^|/)(migrations?|migrate|db/migrate|flyway)(/|$)|(^|/)V\d+(?:[._]\d+)*__[^/]*\.sql$")),
    ("deploy_production", re.compile(
        r"(^|/)(deploy|deployment|k8s|kubernetes|helm|terraform)(/|$)|(^|/)Dockerfile[^/]*$|"
        r"^\.github/workflows/[^/]*(deploy|release)[^/]*\.ya?ml$")),
)
_SECURITY_CHECK = re.compile(r"secret|injection|destructive|security|credential|permission")


def parse_name_status(text: str) -> list[dict]:
    """`git diff --name-status` lines as {status, path, from}."""
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0]:
            continue
        status = parts[0][0]
        if status in "RC" and len(parts) >= 3:
            rows.append({"status": status, "path": parts[2], "from": parts[1]})
        else:
            rows.append({"status": status, "path": parts[1], "from": None})
    return rows


def _verdicts(reviews: list[dict], persona_hint: str) -> list[str]:
    return [f"{r['persona']}: {r['verdict']}" for r in reviews
            if persona_hint in r["persona"] and r["verdict"] != "APPROVE"]


def points(changes: list[dict], reviews: list[dict], checks: list[dict],
           classify) -> list[dict]:
    """The four points a person judges, each with the evidence rig has for it.

    `classify(kind)` answers an operation's tier (`govern.operations.classify` bound to
    the policy), so the irreversible point uses the tiers the team declared."""
    added = [c["path"] for c in changes if c["status"] == "A"]
    deleted = [c["path"] for c in changes if c["status"] == "D"]
    renamed = [f"{c['from']} -> {c['path']}" for c in changes if c["status"] == "R"]
    failed_security = [f"{c['name']}: {c.get('status')}" for c in checks
                       if _SECURITY_CHECK.search(c.get("name", ""))
                       and c.get("status") not in ("passed", "skipped")]
    operations = []
    for c in changes:
        for kind, rx in _OPERATION_PATHS:
            if rx.search(c["path"]):
                tier = classify(kind)["tier"]
                if tier != "reversible":
                    operations.append(f"{c['path']}: {kind} ({tier})")
                break

    def point(topic: str, evidence: list[str]) -> dict:
        return {"topic": topic, "needs_judgement": bool(evidence), "evidence": evidence}

    return [
        point("design", _verdicts(reviews, "design")
              + [f"new file: {p}" for p in added]),
        point("impact", [f"deleted: {p}" for p in deleted] + [f"renamed: {r}" for r in renamed]
              + _verdicts(reviews, "api-compat")),
        point("security", _verdicts(reviews, "security") + failed_security),
        point("irreversible", operations),
    ]


def build(contract: dict, stage: str, changes: list[dict], reviews: list[dict],
          checks: list[dict], diff_text: str, classify) -> dict:
    result = {
        "schema": SCHEMA,
        "task_id": contract.get("task_id"),
        "stage": stage,
        "contract": {k: contract.get(k) for k in ("status", "final_status", "gate_status",
                                                   "reason") if k in contract},
        "changed_files": len(changes),
    }
    if stage == INTRO:
        result["diff"] = diff_text
        result["reviews"] = reviews
    else:
        result["points"] = points(changes, reviews, checks, classify)
        result["not_shown"] = ("the full diff and the reviewers' text — "
                               "`wb summary --stage intro` shows them")
    return result


def render_human(summary: dict) -> str:
    c = summary["contract"]
    lines = [f"## rig summary: {summary['task_id']} ({summary['stage']})",
             f"contract: {c.get('status')}"
             + (f" — {c['reason']}" if c.get("reason") else ""),
             f"changed files: {summary['changed_files']}", ""]
    if summary["stage"] == INTRO:
        for r in summary["reviews"]:
            lines.append(f"### {r['persona']}: {r['verdict']}")
            if r.get("body"):
                lines += [r["body"].rstrip(), ""]
        lines += ["### diff", summary["diff"].rstrip() or "(no changes)"]
    else:
        for p in summary["points"]:
            mark = "look" if p["needs_judgement"] else "nothing found"
            lines.append(f"- {p['topic']}: {mark}")
            lines += [f"    {e}" for e in p["evidence"]]
        lines += ["", f"not shown: {summary['not_shown']}"]
    return "\n".join(lines)
