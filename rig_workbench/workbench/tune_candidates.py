"""Where interventions keep recurring, and what kind of fix might stop them (`wb tune`).

Frontier-engineering principle 10 asks, each time an agent goes off course or calls a person
in for nothing, "what would stop this happening again?" — and answers with a steering rule, a
skill, a CLI, an MCP server, a permission, a test or a gate. The brief (pillar F) gives rig the
first half only: point at the places where people keep stepping in, and say which kind of
fix the evidence points to. Building the fix stays a person's job, in the harness's steering
or hooks, so nothing here writes anywhere.

The evidence is the same pull-request record `wb flow` reads (`rig.flow-input/v1`), with two
optional additions `fetch(..., with_paths=True)` collects:

    files            on a pull request: the paths it changed
    files            on a commit: the paths that commit changed
    review_comments  on a pull request: inline review comments ({path, body, author_login})

**Attribution.** An unsigned commit on an agent's pull request (the `wb flow` intervention)
is charged to the paths that commit changed; when the record has no per-commit paths, to the
pull request's paths, and the row says so (`attribution: pull_request`), because a whole PR
is a much blunter pointer than one commit. A changes-requested review is charged to the paths
its inline comments name; with none, to the pull request's paths, likewise marked.

**Modules.** A path is grouped under the directory below the first `features/`, `feature/`,
`packages/`, `apps/`, `modules/` or `services/` segment when there is one (so
`ui/src/features/orders/List.tsx` -> `ui/src/features/orders`), else under its first
`--depth` directories. A module is a candidate when interventions landed in it on at least
`--min-prs` different pull requests: once is an incident, twice is a pattern worth a rule.

**What each kind points to** (a starting point for the person, not a diagnosis):

    unsigned_commit    -> test      people fixed agent output by hand here; a test that pins the
                                    behaviour lets the agent find the mistake itself (principle 4)
                       -> steering  the same hand fix more than once is a convention nobody wrote
                                    down (principle 3)
    changes_requested  -> gate      a reviewer caught what no pre-PR check did; turn the review
                                    point into a precheck sensor or a reviewer persona (principle 7)
                       -> steering  the point the reviewer kept making belongs in the steering

CLI, MCP and permission candidates need evidence a pull request does not hold (what the agent
tried and could not reach, where it stopped for approval). The report lists them under
`not_derived` rather than leaving them out silently.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from . import flow_metrics

SCHEMA = "rig.tune-candidates/v1"

_ANCHORS = ("features", "feature", "packages", "apps", "modules", "services")
_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|e2e)(/|$)|[._-](test|spec)\.[a-z0-9]+$"
                        r"|(^|/)test_[^/]+$|Test\.[a-z]+$")

FIXES = {
    "unsigned_commit": (
        ("test", "pin the behaviour people keep correcting by hand in a test the agent runs, "
                 "so it finds the mistake itself (principle 4)"),
        ("steering", "write the correction down as a rule in the steering the agent reads "
                     "(principle 3)"),
    ),
    "changes_requested": (
        ("gate", "turn the point reviewers keep raising into a precheck sensor or a reviewer "
                 "persona that runs before the pull request (principle 7)"),
        ("steering", "state the expectation reviewers keep enforcing in the steering "
                     "(principle 3)"),
    ),
}
NOT_DERIVED = (
    "cli: what an agent did by hand that a command could have done is not in a pull request",
    "mcp: context an agent lacked is not in a pull request",
    "permission: where an agent stopped for approval is not in a pull request",
)


def module_of(path: str, depth: int = 2) -> str:
    parts = [p for p in str(path).strip("/").split("/") if p]
    dirs = parts[:-1]
    for i, part in enumerate(dirs):
        if part in _ANCHORS and i + 1 < len(dirs):
            return "/".join(dirs[: i + 2])
    return "/".join(dirs[:depth]) or "(root)"


def _modules(paths: Iterable[str], depth: int) -> set[str]:
    return {module_of(p, depth) for p in paths if isinstance(p, str) and p}


def _strings(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _events(pr: dict, pattern: re.Pattern[str], depth: int) -> list[dict]:
    """Each intervention on one pull request, charged to the modules it touched."""
    number = pr.get("number")
    pr_files = _strings(pr.get("files"))
    commits = [c for c in pr.get("commits") or [] if isinstance(c, dict)]
    own = [c for c in commits if flow_metrics.is_authored_here(c, number)]
    events: list[dict] = []
    if any(flow_metrics.is_agent_commit(c, pattern) for c in own):
        for c in own:
            if flow_metrics.is_agent_commit(c, pattern):
                continue
            files = _strings(c.get("files"))
            events.append({
                "kind": "unsigned_commit", "pr": number,
                "ref": str(c.get("sha") or "")[:12],
                "attribution": "commit" if files else "pull_request",
                "modules": _modules(files or pr_files, depth),
                "tests_only": bool(files) and all(_TEST_PATH.search(f) for f in files),
                "note": str(c.get("message") or "").split("\n", 1)[0][:120],
            })
    reviews = [r for r in pr.get("reviews") or [] if isinstance(r, dict)]
    comments = [c for c in pr.get("review_comments") or [] if isinstance(c, dict)]
    commented = _strings([c.get("path") for c in comments])
    for r in reviews:
        if str(r.get("state")).upper() != "CHANGES_REQUESTED":
            continue
        events.append({
            "kind": "changes_requested", "pr": number,
            "ref": str(r.get("author_login") or ""),
            "attribution": "review_comment" if commented else "pull_request",
            "modules": _modules(commented or pr_files, depth),
            "tests_only": False,
            "note": "",
        })
    return events


def build_report(prs: Iterable[dict], *, agent_pattern: str = flow_metrics.DEFAULT_AGENT_PATTERN,
                 min_prs: int = 2, depth: int = 2, source: dict | None = None) -> dict:
    pattern = re.compile(agent_pattern)
    merged = [pr for pr in prs if isinstance(pr, dict) and pr.get("merged_at")]
    touched: dict[str, set] = {}
    for pr in merged:
        for module in _modules(_strings(pr.get("files")), depth):
            touched.setdefault(module, set()).add(pr.get("number"))

    by_module: dict[tuple[str, str], list[dict]] = {}
    unattributed = 0
    for pr in merged:
        for event in _events(pr, pattern, depth):
            if not event["modules"]:
                unattributed += 1
            for module in event["modules"]:
                by_module.setdefault((module, event["kind"]), []).append(event)

    candidates = []
    for (module, kind), events in by_module.items():
        prs_hit = sorted({e["pr"] for e in events}, key=str)
        if len(prs_hit) < min_prs:
            continue
        fixes = [{"where": where, "why": why} for where, why in FIXES[kind]]
        if kind == "unsigned_commit" and all(e["tests_only"] for e in events):
            # People only ever corrected the tests: another test is not the fix, the rule for
            # writing them is.
            fixes = [f for f in fixes if f["where"] != "test"]
        denominator = len(touched.get(module, ()))
        candidates.append({
            "module": module,
            "kind": kind,
            "pull_requests": prs_hit,
            "events": len(events),
            "prs_touching_module": denominator or None,
            "rate": round(len(prs_hit) / denominator, 2) if denominator else None,
            "attribution": sorted({e["attribution"] for e in events}),
            "fixes": fixes,
            "evidence": [{"pr": e["pr"], "ref": e["ref"], "note": e["note"]}
                         for e in events][:10],
        })
    candidates.sort(key=lambda c: (-len(c["pull_requests"]), -c["events"], c["module"], c["kind"]))
    return {
        "schema": SCHEMA,
        "source": source or {},
        "pull_requests": len(merged),
        "min_prs": min_prs,
        "candidates": candidates,
        "unattributed_interventions": unattributed,
        "paths_recorded": any(_strings(pr.get("files")) for pr in merged),
        "not_derived": list(NOT_DERIVED),
        "decides": "a person — rig names where to look; it does not write the fix",
    }


def render_human(report: dict) -> str:
    src = report.get("source") or {}
    where = f" — {src['repo']}" if src.get("repo") else ""
    lines = [f"## rig tune{where}", "",
             f"merged pull requests: {report['pull_requests']}; a module is listed when "
             f"interventions landed in it on {report['min_prs']}+ pull requests", ""]
    if not report["paths_recorded"]:
        lines += ["no changed paths in these records, so no intervention can be placed in a "
                  "module. Fetch with `wb tune --repo` (or `wb flow --repo ... --dump` from a "
                  "rig that records paths).", ""]
    if not report["candidates"]:
        lines.append("no recurring interventions — nothing to tune from this window.")
    for c in report["candidates"]:
        rate = f", {c['rate']:.0%} of the {c['prs_touching_module']} PRs touching it" \
            if c["rate"] is not None else ""
        prs = ", ".join(f"#{n}" for n in c["pull_requests"][:8])
        lines.append(f"### {c['module']} — {c['kind']} on {len(c['pull_requests'])} PRs{rate}")
        lines.append(f"- evidence: {prs} (charged by {', '.join(c['attribution'])})")
        for e in c["evidence"][:3]:
            if e["note"]:
                lines.append(f"  - #{e['pr']} {e['ref']}: {e['note']}")
        for f in c["fixes"]:
            lines.append(f"- candidate fix — {f['where']}: {f['why']}")
        lines.append("")
    if report["unattributed_interventions"]:
        lines.append(f"interventions with no recorded path: {report['unattributed_interventions']}")
    lines += ["not derived from pull requests: " + "; ".join(report["not_derived"]),
              "decides: " + report["decides"]]
    return "\n".join(lines)
