"""Where a change's time goes, and how often a person had to step in (`wb flow`).

The frontier-engineering brief (docs/frontier-engineering-design-brief.ja.md, stage 1) makes
"human interventions per change" rig's headline number and asks where lead time is spent
before anything is made faster. Neither can be read off rig's own run records: the work it is
meant to measure is increasingly done by agents rig did not start (T3 Code, Claude Code,
Codex). So this reads the one record every producer leaves behind — the pull request — and
derives both from it.

**Phases** of one merged pull request, each measured only when both ends are known:

    waiting_to_start   linked issue opened      -> first commit
    implementation     first commit             -> pull request opened
    review             pull request opened      -> first approval (or merge, if none)
    merge_wait         first approval           -> merged
    release_wait       merged                   -> first tag containing the merge commit

**Interventions**, counted per pull request:

    changes_requested  a review that requested changes
    unsigned_commit    on a pull request an agent signed, a commit no agent signed

A commit is an agent's when its message carries an agent trailer (`Co-Authored-By:` naming
Claude, Codex, Copilot, Anthropic or OpenAI, or a `Claude-Session:` line), or its author is a
bot account. The pattern is a flag, because teams sign agent work differently.

`unsigned_commit` is an upper bound on commits a person made, not a count of them: an agent
that does not sign its commits (a T3 Code thread, Codex with no trailer configured) lands
here too. It drops toward the true number as the team signs agent work. Two kinds of commit
are left out of every count, because nobody wrote them on this pull request: merge commits
(two parents, or a `Merge ...` subject when parents are unknown) and commits whose subject
ends in another pull request's number (`... (#123)`), which a stacked branch carries in.

What is deliberately *not* counted yet: time a person spent waiting on an agent inside a
session (no record outside the session holds it) and rig's own `not-acceptable` verdicts on
imported changes (stage 5 of the brief wires `contract` into CI; until then there is no
per-PR record to read). The report says so rather than showing a zero.

The linked issue is read only from closing keywords in the body (`Closes #12`, `Fixes #12`,
`Resolves #12`) and `Refs #12` — a declaration by whoever wrote the PR, never a guess from a
mention, for the reason `issue_link.py` gives.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import pathlib
import re
import statistics
import time
from collections.abc import Iterable, Sequence
from typing import Any

from ..ports import ProcessRunner
from ..ports.local import SUBPROCESS

SCHEMA = "rig.flow/v1"
INPUT_SCHEMA = "rig.flow-input/v1"

PHASES = ("waiting_to_start", "implementation", "review", "merge_wait", "release_wait")
PHASE_LABELS = {
    "waiting_to_start": "waiting to start (issue -> first commit)",
    "implementation": "implementation (first commit -> PR opened)",
    "review": "review (PR opened -> first approval, else merge)",
    "merge_wait": "merge wait (approval -> merged)",
    "release_wait": "release wait (merged -> tagged)",
}
INTERVENTIONS = ("changes_requested", "unsigned_commit")

DEFAULT_AGENT_PATTERN = (
    r"(?im)^\s*(co-authored-by:.*\b(claude|codex|copilot|anthropic|openai)\b"
    r"|claude-session:)"
)
_ISSUE_REF = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s*:?\s+#(\d{1,10})\b")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


# ── pure core ───────────────────────────────────────────────────────────────────────────────

def parse_time(value: object) -> datetime.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.timezone.utc)


def is_agent_commit(commit: dict, pattern: re.Pattern[str]) -> bool:
    login = str(commit.get("author_login") or "")
    return login.endswith("[bot]") or bool(pattern.search(str(commit.get("message") or "")))


_MERGE_SUBJECT = re.compile(r"^Merge (?:branch|remote-tracking branch|pull request|commit) ")
_FOREIGN_PR = re.compile(r"\(#(\d{1,10})\)\s*$")


def is_authored_here(commit: dict, number: object) -> bool:
    """False for a merge commit or a commit another pull request made (carried in by a stack)."""
    parents = commit.get("parents")
    subject = str(commit.get("message") or "").split("\n", 1)[0].strip()
    if isinstance(parents, int) and parents > 1:
        return False
    if not isinstance(parents, int) and _MERGE_SUBJECT.match(subject):
        return False
    foreign = _FOREIGN_PR.search(subject)
    return not (foreign and str(foreign.group(1)) != str(number))


def linked_issue(body: object) -> int | None:
    match = _ISSUE_REF.search(body) if isinstance(body, str) else None
    return int(match.group(1)) if match else None


def _span(start: datetime.datetime | None, end: datetime.datetime | None) -> float | None:
    if start is None or end is None or end < start:
        return None
    return (end - start).total_seconds()


def measure_pr(pr: dict, pattern: re.Pattern[str]) -> dict:
    """One pull request's phases (seconds, or None when unknown) and interventions."""
    commits = [c for c in pr.get("commits") or [] if isinstance(c, dict)]
    reviews = [r for r in pr.get("reviews") or [] if isinstance(r, dict)]
    commit_times = sorted(t for t in (parse_time(c.get("authored_at")) for c in commits) if t)
    first_commit = commit_times[0] if commit_times else None
    opened = parse_time(pr.get("created_at"))
    merged = parse_time(pr.get("merged_at"))
    approvals = sorted(t for t in (parse_time(r.get("submitted_at")) for r in reviews
                                   if str(r.get("state")).upper() == "APPROVED") if t)
    approved = approvals[0] if approvals else None

    implementation = _span(first_commit, opened)
    if implementation is None and first_commit is not None and opened is not None:
        implementation = 0.0  # the PR was opened before the first commit (a draft opened early)

    phases = {
        "waiting_to_start": _span(parse_time(pr.get("issue_created_at")), first_commit),
        "implementation": implementation,
        "review": _span(opened, approved or merged),
        "merge_wait": _span(approved, merged) if approved else None,
        "release_wait": _span(merged, parse_time(pr.get("released_at"))),
    }
    own = [c for c in commits if is_authored_here(c, pr.get("number"))]
    agent_commits = [c for c in own if is_agent_commit(c, pattern)]
    agent_pr = bool(agent_commits)
    interventions = {
        "changes_requested": sum(1 for r in reviews
                                 if str(r.get("state")).upper() == "CHANGES_REQUESTED"),
        "unsigned_commit": (len(own) - len(agent_commits)) if agent_pr else 0,
    }
    return {
        "number": pr.get("number"),
        "title": str(pr.get("title") or "")[:120],
        "producer": "agent" if agent_pr else "human",
        "phases": phases,
        "interventions": interventions,
        "lead_time": _span(first_commit, merged),
    }


def _hours(seconds: float) -> float:
    return round(seconds / 3600, 2)


def _summary(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "median_hours": None, "p90_hours": None}
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]
    return {"n": len(values), "median_hours": _hours(statistics.median(values)),
            "p90_hours": _hours(p90)}


def _group(rows: list[dict]) -> dict:
    phases = {name: _summary([r["phases"][name] for r in rows
                              if r["phases"][name] is not None]) for name in PHASES}
    counts = {kind: sum(r["interventions"][kind] for r in rows) for kind in INTERVENTIONS}
    total = sum(counts.values())
    return {
        "pull_requests": len(rows),
        "lead_time": _summary([r["lead_time"] for r in rows if r["lead_time"] is not None]),
        "phases": phases,
        "interventions": counts,
        "interventions_per_pr": round(total / len(rows), 2) if rows else None,
        "prs_without_intervention": sum(1 for r in rows if not any(r["interventions"].values())),
    }


def bottleneck(phases: dict) -> str | None:
    """The phase with the largest median, among those measured at all."""
    measured = [(v["median_hours"], k) for k, v in phases.items() if v["median_hours"] is not None]
    return max(measured)[1] if measured else None


def build_report(prs: Iterable[dict], *, agent_pattern: str = DEFAULT_AGENT_PATTERN,
                 source: dict | None = None) -> dict:
    pattern = re.compile(agent_pattern)
    rows = [measure_pr(pr, pattern) for pr in prs if isinstance(pr, dict) and pr.get("merged_at")]
    overall = _group(rows)
    return {
        "schema": SCHEMA,
        "source": source or {},
        "overall": overall,
        "bottleneck": bottleneck(overall["phases"]),
        "by_producer": {p: _group([r for r in rows if r["producer"] == p])
                        for p in ("agent", "human")},
        "not_measured": [
            "time a person waited on an agent inside a session",
            "rig contract verdicts on imported changes (brief stage 5)",
        ],
        "pull_requests": rows,
    }


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:g}h"


def render_human(report: dict) -> str:
    overall = report["overall"]
    src = report.get("source") or {}
    repo = f" — {src['repo']}" if src.get("repo") else ""
    days = f" (last {src['since_days']} days)" if src.get("since_days") else ""
    by = report["by_producer"]
    lead = overall["lead_time"]
    lines = [f"## rig flow{repo}{days}",
             "",
             (f"merged pull requests: {overall['pull_requests']} "
              f"(agent {by['agent']['pull_requests']}, human {by['human']['pull_requests']})"),
             (f"lead time (first commit -> merged): median {_fmt(lead['median_hours'])}, "
              f"p90 {_fmt(lead['p90_hours'])}"),
             "",
             "### where the time goes (median / p90 / n)"]
    for name in PHASES:
        s = overall["phases"][name]
        mark = "  <- bottleneck" if name == report["bottleneck"] else ""
        lines.append(f"- {PHASE_LABELS[name]}: {_fmt(s['median_hours'])} / "
                     f"{_fmt(s['p90_hours'])} / {s['n']}{mark}")
    lines += ["", "### human interventions"]
    for scope in ("overall", "agent", "human"):
        g = overall if scope == "overall" else report["by_producer"][scope]
        if not g["pull_requests"]:
            continue
        kinds = ", ".join(f"{k} {g['interventions'][k]}" for k in INTERVENTIONS)
        lines.append(f"- {scope}: {g['interventions_per_pr']} per PR ({kinds}); "
                     f"{g['prs_without_intervention']}/{g['pull_requests']} PRs had none")
    lines += ["", "not measured yet: " + "; ".join(report["not_measured"])]
    return "\n".join(lines)


# ── fetching (GitHub through `gh api`, local git for tags) ─────────────────────────────────

class FetchError(RuntimeError):
    pass


#: A failure worth another try: the network or GitHub hiccuped, the request itself was fine.
#: A 404 or a permission error is not here — asking again gives the same answer.
_TRANSIENT = re.compile(r"(?i)connection reset|timed? ?out|unexpected EOF|TLS handshake"
                        r"|HTTP 5\d\d|HTTP 429|secondary rate limit")
_RETRY_DELAYS = (1.0, 3.0, 9.0)
_sleep = time.sleep


def _gh(runner: ProcessRunner, path: str, params: Sequence[tuple[str, str]] = ()) -> Any:
    argv = ["gh", "api", "-X", "GET", path]
    for key, value in params:
        argv += ["-f", f"{key}={value}"]
    result = runner.run(argv, timeout=120)
    for delay in _RETRY_DELAYS:
        if result.returncode == 0 or not _TRANSIENT.search(result.stderr or ""):
            break
        _sleep(delay)
        result = runner.run(argv, timeout=120)
    if result.returncode != 0:
        raise FetchError(f"gh api {path} failed: {(result.stderr or '').strip()[:300]}")
    try:
        return json.loads(result.stdout or "null")
    except ValueError as exc:
        raise FetchError(f"gh api {path} returned something that is not JSON") from exc


def _pages(runner: ProcessRunner, path: str, params: Sequence[tuple[str, str]] = (),
           limit: int = 20) -> list[dict]:
    items: list[dict] = []
    for page in range(1, limit + 1):
        batch = _gh(runner, path, [*params, ("per_page", "100"), ("page", str(page))])
        if not isinstance(batch, list) or not batch:
            break
        items += [b for b in batch if isinstance(b, dict)]
        if len(batch) < 100:
            break
    return items


def _release_time(runner: ProcessRunner, git_dir: pathlib.Path, sha: str) -> str | None:
    if not re.fullmatch(r"[0-9a-f]{7,64}", sha or ""):
        return None
    result = runner.run(["git", "-C", str(git_dir), "tag", "--contains", sha,
                         "--sort=creatordate", "--format=%(creatordate:iso-strict)"], timeout=60)
    if result.returncode != 0:
        return None
    first = (result.stdout or "").strip().splitlines()
    return first[0] if first else None


def _paths(runner: ProcessRunner, repo: str, record: dict, pattern: re.Pattern[str]) -> None:
    """Add what `wb tune` charges interventions to: the PR's changed paths, each unsigned
    commit's paths on an agent's PR, and the inline comments of a PR with a changes-requested
    review. Signed commits and reviews without a change request cost no call."""
    number = record["number"]
    record["files"] = [f.get("filename") for f in
                       _pages(runner, f"repos/{repo}/pulls/{number}/files", limit=30)
                       if isinstance(f.get("filename"), str)]
    own = [c for c in record["commits"] if is_authored_here(c, number)]
    if any(is_agent_commit(c, pattern) for c in own):
        for c in own:
            sha = str(c.get("sha") or "")
            if is_agent_commit(c, pattern) or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
                continue
            data = _gh(runner, f"repos/{repo}/commits/{sha}")
            files = data.get("files") if isinstance(data, dict) else None
            c["files"] = [f.get("filename") for f in files or []
                          if isinstance(f, dict) and isinstance(f.get("filename"), str)]
    if any(str(r.get("state")).upper() == "CHANGES_REQUESTED" for r in record["reviews"]):
        record["review_comments"] = [{
            "path": c.get("path"),
            "body": str(c.get("body") or "")[:500],
            "author_login": (c.get("user") or {}).get("login"),
        } for c in _pages(runner, f"repos/{repo}/pulls/{number}/comments")]


def _record(runner: ProcessRunner, repo: str, pr: dict, tags_from: pathlib.Path | None,
            with_paths: bool, pattern: re.Pattern[str]) -> dict:
    """One merged pull request as a rig.flow-input record (the linked issue's time is filled
    in afterwards, once per issue)."""
    number = pr["number"]
    commits = _pages(runner, f"repos/{repo}/pulls/{number}/commits")
    reviews = _pages(runner, f"repos/{repo}/pulls/{number}/reviews")
    record = {
        "number": number,
        "title": pr.get("title"),
        "url": pr.get("html_url"),
        "head_ref": (pr.get("head") or {}).get("ref"),
        "created_at": pr.get("created_at"),
        "merged_at": pr.get("merged_at"),
        "issue": linked_issue(pr.get("body")),
        "issue_created_at": None,
        "released_at": (_release_time(runner, tags_from, pr.get("merge_commit_sha") or "")
                        if tags_from else None),
        "commits": [{
            "sha": c.get("sha"),
            "authored_at": ((c.get("commit") or {}).get("author") or {}).get("date"),
            "author_login": (c.get("author") or {}).get("login"),
            "message": (c.get("commit") or {}).get("message"),
            "parents": len(c.get("parents") or []),
        } for c in commits],
        "reviews": [{
            "state": r.get("state"),
            "submitted_at": r.get("submitted_at"),
            "author_login": (r.get("user") or {}).get("login"),
        } for r in reviews],
    }
    if with_paths:
        _paths(runner, repo, record, pattern)
    return record


#: Pull requests fetched at once. Each is a handful of sequential `gh api` calls that spend
#: their time waiting on the network, so threads are enough; eight stays well inside
#: GitHub's secondary rate limit on concurrent requests.
FETCH_WORKERS = 8


def fetch(repo: str, *, since: datetime.datetime, runner: ProcessRunner = SUBPROCESS,
          tags_from: pathlib.Path | None = None, with_paths: bool = False,
          agent_pattern: str = DEFAULT_AGENT_PATTERN,
          workers: int = FETCH_WORKERS) -> list[dict]:
    """Merged pull requests of `repo` merged at or after `since`, as rig.flow-input records.

    `with_paths` also records changed paths and review comments (see `_paths`), which
    `wb tune` needs and `wb flow` does not; it costs one to a few more calls per PR.
    Pull requests are fetched `workers` at a time; the records keep the listing's order."""
    if not _REPO.fullmatch(repo):
        raise FetchError(f"--repo must be owner/name: {repo[:100]}")
    pattern = re.compile(agent_pattern)
    listed: list[dict] = []
    for page in range(1, 21):
        batch = _gh(runner, f"repos/{repo}/pulls",
                    [("state", "closed"), ("sort", "updated"), ("direction", "desc"),
                     ("per_page", "100"), ("page", str(page))])
        if not isinstance(batch, list) or not batch:
            break
        for pr in batch:
            merged = parse_time(pr.get("merged_at"))
            if merged is not None and merged >= since:
                listed.append(pr)
        oldest = parse_time(batch[-1].get("updated_at"))
        if len(batch) < 100 or (oldest is not None and oldest < since):
            break

    def issue_time(issue: int) -> str | None:
        data = _gh(runner, f"repos/{repo}/issues/{issue}")
        return data.get("created_at") if isinstance(data, dict) else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        records = list(pool.map(
            lambda pr: _record(runner, repo, pr, tags_from, with_paths, pattern), listed))
        issues = sorted({r["issue"] for r in records if r["issue"] is not None})
        issue_times = dict(zip(issues, pool.map(issue_time, issues)))
    for record in records:
        if record["issue"] is not None:
            record["issue_created_at"] = issue_times.get(record["issue"])
    return records
