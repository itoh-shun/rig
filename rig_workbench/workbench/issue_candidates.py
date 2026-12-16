"""The raw material for issue drafts, collected without judgement (`wb issue-candidates`).

The frontier-engineering measurement on PB-SaaS/joy-pla-one put the largest wait before the
work, not in it: a median of 23 hours from an issue being opened to its first commit, against
16 minutes of implementation. The `issue-supply` recipe works on the supply side of that
wait. An agent drafts issues from evidence that already exists, and a person only decides
which to adopt. This module is the deterministic half: it gathers the evidence and removes
what is already filed, so the drafting agent neither invents a problem nor files one twice.

**Sources**, each optional, each naming its evidence:

    recurring_intervention  a `wb tune` report (`--tune FILE`, rig.tune-candidates/v1): a module
                            where people kept stepping in on agent work
    open_incident           `.rig/runs/<task>/outcome.json` whose latest status is `incident`
                            and that no fix has been linked to (`record-outcome --fixed-by`)
    untracked_marker        TODO / FIXME / HACK / XXX comments in tracked files that name no
                            issue (`#123` or an issue URL), grouped by module; a module is a
                            candidate from `--min-markers` (default 3) markers

**Already filed.** With `--repo`, open issues are read through `gh api`. A candidate whose key
appears in an open issue (`rig-issue-candidate: <key>`, the line a draft carries) is
`duplicate`. One whose locator (a task id, or a module path of at least three segments) appears
as a whole path in an open issue's title or body is `related`: an issue about the same
place, which the draft names so a person can tell whether it already covers the problem. A broader locator is compared by key only, and `compared_by` says so. Without `--repo`, every candidate is
`unchecked`, and the report says the check was not made rather than calling them new.

What is not collected — lint output, failing CI on the default branch, dependency advisories —
is listed under `not_collected`. Nothing here creates an issue: filing is a person's call,
because it publishes outside the repository.
"""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Iterable, Sequence
from typing import Any

from ..ports import FileStore, ProcessRunner
from ..ports.local import LOCAL_FILES, SUBPROCESS

SCHEMA = "rig.issue-candidates/v1"
TUNE_SCHEMA = "rig.tune-candidates/v1"
KEY_LINE = "rig-issue-candidate: {key}"

_MARKER = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
_TRACKED = re.compile(r"#\d{1,10}\b|/issues/\d+")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_ANCHORS = ("features", "feature", "packages", "apps", "modules", "services")

NOT_COLLECTED = (
    "lint and type-check output (run the project's own linters; their findings are not read here)",
    "failing CI on the default branch",
    "dependency advisories",
)


class CollectError(RuntimeError):
    pass


def module_of(path: str, depth: int = 2) -> str:
    """The same grouping `wb tune` uses: below a features/ (etc.) segment, else `depth` dirs."""
    dirs = [p for p in str(path).strip("/").split("/") if p][:-1]
    for i, part in enumerate(dirs):
        if part in _ANCHORS and i + 1 < len(dirs):
            return "/".join(dirs[: i + 2])
    return "/".join(dirs[:depth]) or "(root)"


# ── sources ─────────────────────────────────────────────────────────────────────────────────

def from_tune(report: dict) -> list[dict]:
    if not isinstance(report, dict) or report.get("schema") != TUNE_SCHEMA:
        raise CollectError(f"--tune: expected {TUNE_SCHEMA}")
    found = []
    for c in report.get("candidates") or []:
        if not isinstance(c, dict) or not c.get("module") or not c.get("kind"):
            continue
        prs = [p for p in c.get("pull_requests") or [] if isinstance(p, (int, str))]
        found.append({
            "kind": "recurring_intervention",
            "key": f"tune:{c['module']}:{c['kind']}",
            "locator": c["module"],
            "title": f"Recurring {c['kind'].replace('_', ' ')} in {c['module']} ({len(prs)} PRs)",
            "evidence": [f"PR #{p}" for p in prs[:10]]
                        + [f"{e.get('ref')}: {e.get('note')}" for e in c.get("evidence") or []
                           if isinstance(e, dict) and e.get("note")][:5],
            "suggested_fixes": [f.get("where") for f in c.get("fixes") or [] if isinstance(f, dict)],
        })
    return found


def from_incidents(root: pathlib.Path, files: FileStore = LOCAL_FILES) -> list[dict]:
    found = []
    runs = root / ".rig" / "runs"
    if not files.is_dir(runs):
        return found
    for outcome_path in sorted(files.glob(runs, "*/outcome.json")):
        try:
            outcome = json.loads(files.read_text(outcome_path))
        except (OSError, ValueError):
            continue
        if not isinstance(outcome, dict):
            continue
        if outcome.get("status") != "incident" or outcome.get("fixed_by"):
            continue
        task_id = outcome_path.parent.name
        try:
            task = json.loads(files.read_text(outcome_path.parent / "task.json"))
        except (OSError, ValueError):
            task = {}
        found.append({
            "kind": "open_incident",
            "key": f"incident:{task_id}",
            "locator": task_id,
            "title": f"Regression after {task_id}: {str(outcome.get('note') or 'incident')[:80]}",
            "evidence": [e for e in (
                f"task input: {str(task.get('input') or '')[:160]}" if task.get("input") else "",
                f"observed by {outcome.get('source') or 'person'} at {outcome.get('recorded_at') or '?'}",
                f"commit {outcome.get('commit')}" if outcome.get("commit") else "",
                str(outcome.get("url") or ""),
            ) if e],
            "suggested_fixes": ["test"],
        })
    return found


def from_markers(root: pathlib.Path, runner: ProcessRunner, *, min_markers: int = 3,
                 depth: int = 2) -> list[dict]:
    result = runner.run(["git", "-C", str(root), "grep", "-n", "-I", "-E",
                         r"\b(TODO|FIXME|HACK|XXX)\b"], timeout=120)
    if result.returncode not in (0, 1):  # 1: nothing matched
        raise CollectError(f"git grep failed: {(result.stderr or '').strip()[:300]}")
    by_module: dict[str, list[str]] = {}
    for line in (result.stdout or "").splitlines():
        path, _, rest = line.partition(":")
        lineno, _, text = rest.partition(":")
        if not _MARKER.search(text) or _TRACKED.search(text):
            continue
        by_module.setdefault(module_of(path, depth), []).append(
            f"{path}:{lineno}: {text.strip()[:140]}")
    return [{
        "kind": "untracked_marker",
        "key": f"marker:{module}",
        "locator": module,
        "title": f"{len(lines)} TODO/FIXME markers with no issue in {module}",
        "evidence": lines[:10],
        "suggested_fixes": [],
    } for module, lines in sorted(by_module.items()) if len(lines) >= min_markers]


# ── already filed ───────────────────────────────────────────────────────────────────────────

def open_issues(repo: str, runner: ProcessRunner = SUBPROCESS) -> list[dict]:
    if not _REPO.fullmatch(repo):
        raise CollectError(f"--repo must be owner/name: {repo[:100]}")
    issues: list[dict] = []
    for page in range(1, 11):
        result = runner.run(["gh", "api", "-X", "GET", f"repos/{repo}/issues",
                             "-f", "state=open", "-f", "per_page=100", "-f", f"page={page}"],
                            timeout=120)
        if result.returncode != 0:
            raise CollectError(f"gh api repos/{repo}/issues failed: "
                               f"{(result.stderr or '').strip()[:300]}")
        try:
            batch = json.loads(result.stdout or "[]")
        except ValueError as exc:
            raise CollectError("gh api returned something that is not JSON") from exc
        if not isinstance(batch, list) or not batch:
            break
        issues += [{"number": i.get("number"), "title": str(i.get("title") or ""),
                    "body": str(i.get("body") or "")}
                   for i in batch if isinstance(i, dict) and "pull_request" not in i]
        if len(batch) < 100:
            break
    return issues


#: A locator must name this many path segments before a mention of it in an issue counts as
#: a related issue. `ui` or `server/core` appear in nearly every issue of a project laid
#: out that way (measured on PB-SaaS/joy-pla-one: 28 of 36 candidates flagged), which turns
#: the comparison into noise; a feature directory does not.
MIN_LOCATOR_SEGMENTS = 3


def _comparable(candidate: dict) -> bool:
    if candidate["kind"] == "open_incident":
        return True  # a task id is specific by construction
    return len([p for p in candidate["locator"].split("/") if p]) >= MIN_LOCATOR_SEGMENTS


def _mentions(text: str, locator: str) -> bool:
    """`locator` as a whole path (or a prefix of one), not as part of a longer word."""
    return re.search(r"(?<![\w./-])" + re.escape(locator) + r"(?![\w.-])", text) is not None


def mark_duplicates(candidates: list[dict], issues: Sequence[dict] | None) -> None:
    for c in candidates:
        if issues is None:
            c["duplicate"] = {"status": "unchecked", "issues": [], "compared_by": []}
            continue
        exact = [i["number"] for i in issues if KEY_LINE.format(key=c["key"]) in i["body"]]
        by_locator = _comparable(c)
        near = [i["number"] for i in issues if by_locator and i["number"] not in exact
                and _mentions(f"{i['title']}\n{i['body']}", c["locator"])]
        status = "duplicate" if exact else "related" if near else "new"
        c["duplicate"] = {"status": status, "issues": exact or near,
                          "compared_by": ["key", "locator"] if by_locator else ["key"]}


def build_report(candidates: Iterable[dict], *, issues: Sequence[dict] | None,
                 source: dict) -> dict:
    found = list(candidates)
    mark_duplicates(found, issues)
    for c in found:
        c["key_line"] = KEY_LINE.format(key=c["key"])
    counts = {s: sum(1 for c in found if c["duplicate"]["status"] == s)
              for s in ("new", "related", "duplicate", "unchecked")}
    return {
        "schema": SCHEMA,
        "source": source,
        "counts": counts,
        "candidates": found,
        "not_collected": list(NOT_COLLECTED),
        "decides": "a person — rig drafts nothing here and files nothing; adopting and filing "
                   "an issue publishes outside the repository",
    }


def render_human(report: dict) -> str:
    counts = report["counts"]
    lines = ["## rig issue candidates", "",
             ", ".join(f"{k} {v}" for k, v in counts.items() if v) or "no candidates", ""]
    if counts.get("unchecked"):
        lines += ["not compared with open issues (no --repo): every candidate is unchecked.", ""]
    for c in report["candidates"]:
        dup = c["duplicate"]
        mark = "" if dup["status"] in ("new", "unchecked") else \
            f" [{dup['status']}: {', '.join(f'#{n}' for n in dup['issues'])}]"
        lines.append(f"### {c['title']}{mark}")
        lines.append(f"- kind: {c['kind']}; key: {c['key']}")
        lines += [f"- {e}" for e in c["evidence"][:5]]
        lines.append("")
    lines += ["not collected: " + "; ".join(report["not_collected"]),
              "decides: " + report["decides"]]
    return "\n".join(lines)


def load_json_file(path: pathlib.Path, files: FileStore = LOCAL_FILES) -> Any:
    try:
        return json.loads(files.read_text(path))
    except (OSError, ValueError) as exc:
        raise CollectError(f"cannot read {path}: {exc}") from exc
