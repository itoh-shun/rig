"""`wb flow`: the lead-time breakdown and intervention counts over merged pull requests.

Every expectation here is computed by hand from the fixture times, so a phase that is
measured from the wrong end, or a commit counted on the wrong side, moves a number.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import subprocess

import pytest

from rig_workbench.workbench import flow_metrics as fm
from rig_workbench.workbench.reporting import cmd_flow

AGENT = re.compile(fm.DEFAULT_AGENT_PATTERN)
SIGNED = "feat: x\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>"


def commit(at: str, message: str = "fix: y", login: str = "alice", parents: int | None = 1):
    return {"sha": "a" * 40, "authored_at": at, "author_login": login, "message": message,
            "parents": parents}


def pr(number: int = 10, **over):
    base = {
        "number": number, "title": "t",
        "issue_created_at": "2026-12-01T00:00:00Z",
        "created_at": "2026-12-02T02:00:00Z",
        "merged_at": "2026-12-02T06:00:00Z",
        "released_at": "2026-12-03T06:00:00Z",
        "commits": [commit("2026-12-02T00:00:00Z", SIGNED)],
        "reviews": [],
    }
    base.update(over)
    return base


# ── phases ──────────────────────────────────────────────────────────────────────────────────

def test_each_phase_is_measured_between_its_own_two_ends():
    row = fm.measure_pr(pr(reviews=[{"state": "APPROVED", "submitted_at": "2026-12-02T05:00:00Z"}]),
                        AGENT)
    hours = {k: v / 3600 for k, v in row["phases"].items()}
    assert hours == {"waiting_to_start": 24, "implementation": 2, "review": 3,
                     "merge_wait": 1, "release_wait": 24}
    assert row["lead_time"] / 3600 == 6


def test_without_an_approval_review_runs_to_the_merge_and_merge_wait_is_unknown():
    row = fm.measure_pr(pr(), AGENT)
    assert row["phases"]["review"] / 3600 == 4
    assert row["phases"]["merge_wait"] is None


def test_a_missing_end_leaves_the_phase_unknown_rather_than_zero():
    row = fm.measure_pr(pr(issue_created_at=None, released_at=None), AGENT)
    assert row["phases"]["waiting_to_start"] is None
    assert row["phases"]["release_wait"] is None


def test_a_pull_request_opened_before_its_first_commit_spent_no_time_in_implementation():
    row = fm.measure_pr(pr(created_at="2026-12-01T12:00:00Z"), AGENT)
    assert row["phases"]["implementation"] == 0.0


# ── interventions ───────────────────────────────────────────────────────────────────────────

def test_an_unsigned_commit_on_an_agent_pull_request_is_counted():
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z", SIGNED),
                                    commit("2026-12-02T01:00:00Z")]), AGENT)
    assert row["producer"] == "agent"
    assert row["interventions"]["unsigned_commit"] == 1


def test_a_pull_request_no_agent_signed_is_a_persons_and_has_no_unsigned_commit_intervention():
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z")]), AGENT)
    assert row["producer"] == "human"
    assert row["interventions"]["unsigned_commit"] == 0


@pytest.mark.parametrize("carried", [
    commit("2026-12-02T01:00:00Z", "Merge branch 'main' into feat", parents=2),
    commit("2026-12-02T01:00:00Z", "Merge branch 'main' into feat", parents=None),
    commit("2026-12-02T01:00:00Z", "fix: other change (#9)"),
])
def test_merge_commits_and_another_pull_requests_commits_are_not_anyones_intervention(carried):
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z", SIGNED), carried]), AGENT)
    assert row["interventions"]["unsigned_commit"] == 0


def test_a_subject_ending_in_this_pull_requests_own_number_is_still_its_own_commit():
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z", SIGNED),
                                    commit("2026-12-02T01:00:00Z", "fix: z (#10)")]), AGENT)
    assert row["interventions"]["unsigned_commit"] == 1


def test_a_merge_subject_with_a_single_parent_is_an_ordinary_commit():
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z", SIGNED),
                                    commit("2026-12-02T01:00:00Z", "Merge branch x", parents=1)]),
                        AGENT)
    assert row["interventions"]["unsigned_commit"] == 1


def test_a_bot_author_is_an_agent_and_a_changes_requested_review_is_an_intervention():
    row = fm.measure_pr(pr(commits=[commit("2026-12-02T00:00:00Z", login="renovate[bot]")],
                           reviews=[{"state": "CHANGES_REQUESTED",
                                     "submitted_at": "2026-12-02T03:00:00Z"}]), AGENT)
    assert row["producer"] == "agent"
    assert row["interventions"] == {"changes_requested": 1, "unsigned_commit": 0}


def test_a_claude_session_trailer_alone_marks_an_agent_commit():
    assert fm.is_agent_commit(commit("x", "fix\n\nClaude-Session: https://claude.ai/code/s"), AGENT)
    assert not fm.is_agent_commit(commit("x", "fix: mention claude in prose"), AGENT)


@pytest.mark.parametrize(("body", "issue"), [
    ("Closes #12", 12), ("fixes: #7", 7), ("Refs #3 and #4", 3),
    ("see #12 for context", None), (None, None),
])
def test_the_linked_issue_is_read_only_from_a_declaration(body, issue):
    assert fm.linked_issue(body) == issue


# ── report ──────────────────────────────────────────────────────────────────────────────────

def test_the_report_splits_by_producer_and_names_the_slowest_measured_phase():
    report = fm.build_report([pr(1), pr(2, commits=[commit("2026-12-02T00:00:00Z")]),
                              {"number": 3, "merged_at": None}])
    assert report["schema"] == "rig.flow/v1"
    assert report["overall"]["pull_requests"] == 2
    assert report["by_producer"]["agent"]["pull_requests"] == 1
    assert report["by_producer"]["human"]["pull_requests"] == 1
    assert report["bottleneck"] in {"waiting_to_start", "release_wait"}  # both 24h
    assert report["overall"]["phases"]["merge_wait"]["n"] == 0
    assert report["not_measured"]
    text = fm.render_human(report)
    assert "<- bottleneck" in text and "not measured yet" in text


def test_nothing_measured_names_no_bottleneck():
    assert fm.build_report([])["bottleneck"] is None


# ── fetching ────────────────────────────────────────────────────────────────────────────────

class FakeRunner:
    """Answers `gh api -X GET <path>` from a table; records every argv."""

    def __init__(self, table: dict[str, object]):
        self.table = table
        self.calls: list[list[str]] = []

    def run(self, argv, **_):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.CompletedProcess(argv, 0, "2026-12-05T00:00:00+00:00\n", "")
        path = argv[4]
        page = next((a.split("=", 1)[1] for a in argv if a.startswith("page=")), "1")
        body = self.table.get(path, []) if page == "1" else []
        return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")


def _gh_table():
    return {
        "repos/o/r/pulls": [
            {"number": 5, "title": "new", "body": "Closes #2", "html_url": "u",
             "created_at": "2026-12-10T01:00:00Z", "merged_at": "2026-12-10T02:00:00Z",
             "updated_at": "2026-12-10T02:00:00Z", "merge_commit_sha": "b" * 40},
            {"number": 4, "title": "closed unmerged", "merged_at": None,
             "updated_at": "2026-12-09T00:00:00Z"},
            {"number": 3, "title": "too old", "merged_at": "2026-11-01T00:00:00Z",
             "updated_at": "2026-11-01T00:00:00Z"},
        ],
        "repos/o/r/pulls/5/commits": [
            {"sha": "c" * 40, "parents": [{}],
             "commit": {"message": SIGNED, "author": {"date": "2026-12-10T00:00:00Z"}},
             "author": {"login": "alice"}},
        ],
        "repos/o/r/pulls/5/reviews": [],
        "repos/o/r/issues/2": {"created_at": "2026-12-09T00:00:00Z"},
    }


def test_fetch_keeps_only_pull_requests_merged_inside_the_window():
    runner = FakeRunner(_gh_table())
    since = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    records = fm.fetch("o/r", since=since, runner=runner, tags_from=pathlib.Path("/clone"))
    assert [r["number"] for r in records] == [5]
    only = records[0]
    assert only["issue"] == 2 and only["issue_created_at"] == "2026-12-09T00:00:00Z"
    assert only["released_at"] == "2026-12-05T00:00:00+00:00"
    assert only["commits"][0]["parents"] == 1
    assert all(c[:4] == ["gh", "api", "-X", "GET"] or c[0] == "git" for c in runner.calls)


def test_concurrent_fetch_keeps_the_listing_order_and_reads_a_shared_issue_once():
    table = {"repos/o/r/pulls": [
        {"number": n, "body": "Refs #2", "created_at": "2026-12-10T01:00:00Z",
         "merged_at": "2026-12-10T02:00:00Z", "updated_at": "2026-12-10T02:00:00Z"}
        for n in range(20, 0, -1)],
        "repos/o/r/issues/2": {"created_at": "2026-12-09T00:00:00Z"}}
    runner = FakeRunner(table)
    since = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    records = fm.fetch("o/r", since=since, runner=runner, workers=6)
    assert [r["number"] for r in records] == list(range(20, 0, -1))
    assert {r["issue_created_at"] for r in records} == {"2026-12-09T00:00:00Z"}
    assert sum(1 for c in runner.calls if c[4] == "repos/o/r/issues/2") == 1


class FlakyRunner:
    """Fails each path's first call with `stderr`, then answers like FakeRunner."""

    def __init__(self, table, stderr):
        self.inner, self.stderr, self.seen = FakeRunner(table), stderr, set()

    def run(self, argv, **kw):
        if argv[4] not in self.seen:
            self.seen.add(argv[4])
            return subprocess.CompletedProcess(argv, 1, "", self.stderr)
        return self.inner.run(argv, **kw)


def test_a_dropped_connection_is_retried_and_a_not_found_is_not(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(fm, "_sleep", slept.append)
    since = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    reset = FlakyRunner(_gh_table(), "read tcp: connection reset by peer")
    assert [r["number"] for r in fm.fetch("o/r", since=since, runner=reset)] == [5]
    assert slept and set(slept) == {1.0}
    with pytest.raises(fm.FetchError, match="HTTP 404"):
        fm.fetch("o/r", since=since, runner=FlakyRunner(_gh_table(), "HTTP 404: Not Found"))


@pytest.mark.parametrize("repo", ["o", "o/r/x", "-o/r", "o/r;rm"])
def test_fetch_refuses_anything_but_owner_slash_name(repo):
    with pytest.raises(fm.FetchError):
        fm.fetch(repo, since=datetime.datetime.now(datetime.timezone.utc), runner=FakeRunner({}))


# ── command ─────────────────────────────────────────────────────────────────────────────────

class Out:
    def __init__(self):
        self.lines: list[str] = []

    def out(self, text: str = "") -> None:
        self.lines.append(text)


def _args(**over):
    base = {"repo": None, "input": None, "since_days": 14, "tags_from": None, "dump": None,
            "agent_pattern": None, "json": True}
    base.update(over)
    return argparse.Namespace(**base)


def test_the_command_reads_saved_records_and_emits_the_json_report(tmp_path):
    saved = tmp_path / "in.json"
    saved.write_text(json.dumps({"schema": fm.INPUT_SCHEMA, "pull_requests": [pr()]}))
    out = Out()
    cmd_flow(_args(input=str(saved)), out)
    report = json.loads(out.lines[-1])
    assert report["overall"]["pull_requests"] == 1
    assert report["source"] == {"input": str(saved)}


@pytest.mark.parametrize("over", [
    {}, {"repo": "o/r", "input": "x"}, {"repo": "o/r", "since_days": 0},
    {"repo": "o/r", "agent_pattern": "("},
])
def test_the_command_refuses_contradictory_or_invalid_flags(over):
    with pytest.raises(SystemExit) as exc:
        cmd_flow(_args(**over), Out(), runner=FakeRunner({}))
    assert exc.value.code == 2
