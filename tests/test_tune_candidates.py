"""`wb tune`: where interventions recur, and which kind of fix each points to (principle 10).

Each expectation is worked out by hand from the fixture: which commit is unsigned, which
paths it touched, how many pull requests that makes per module. A commit charged to the
wrong module, or a one-off counted as a pattern, moves a number here.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess

import pytest

from rig_workbench.workbench import flow_metrics as fm
from rig_workbench.workbench import tune_candidates as tc
from rig_workbench.workbench.reporting import cmd_tune

SIGNED = "feat: x\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>"


def commit(message: str = SIGNED, files=None, sha: str = "a" * 40):
    c = {"sha": sha, "authored_at": "2026-12-02T00:00:00Z", "author_login": "alice",
         "message": message, "parents": 1}
    if files is not None:
        c["files"] = files
    return c


def pr(number: int, *, commits, files, reviews=(), comments=None):
    record = {"number": number, "created_at": "2026-12-02T01:00:00Z",
              "merged_at": "2026-12-02T02:00:00Z", "commits": list(commits),
              "reviews": list(reviews), "files": list(files)}
    if comments is not None:
        record["review_comments"] = comments
    return record


ORDERS = "ui/src/features/orders/List.tsx"
STOCK = "server/core/src/main/kotlin/jp/features/stock/Repo.kt"


# ── modules ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, module", [
    (ORDERS, "ui/src/features/orders"),
    (STOCK, "server/core/src/main/kotlin/jp/features/stock"),
    ("docs/a/b/c.md", "docs/a"),
    ("README.md", "(root)"),
    ("features/x.ts", "features"),  # an anchor with nothing below it names no module of its own
])
def test_a_path_is_grouped_below_its_feature_segment_or_by_depth(path, module):
    assert tc.module_of(path) == module


# ── recurrence and attribution ──────────────────────────────────────────────────────────────

def test_an_unsigned_commit_on_two_prs_in_one_module_is_a_candidate_and_a_one_off_is_not():
    prs = [
        pr(1, commits=[commit(), commit("fix: by hand", [ORDERS])], files=[ORDERS, STOCK]),
        pr(2, commits=[commit(), commit("fix: again", [ORDERS])], files=[ORDERS]),
        pr(3, commits=[commit(), commit("fix: once", [STOCK])], files=[STOCK]),
        pr(4, commits=[commit()], files=[ORDERS]),
    ]
    report = tc.build_report(prs)
    assert [(c["module"], c["kind"]) for c in report["candidates"]] == [
        ("ui/src/features/orders", "unsigned_commit")]
    only = report["candidates"][0]
    assert only["pull_requests"] == [1, 2]
    assert only["prs_touching_module"] == 3 and only["rate"] == 0.67
    assert only["attribution"] == ["commit"]
    assert [f["where"] for f in only["fixes"]] == ["test", "steering"]


def test_a_commit_charged_by_its_own_paths_does_not_spill_into_the_rest_of_the_pr():
    prs = [pr(n, commits=[commit(), commit("fix", [ORDERS])], files=[ORDERS, STOCK])
           for n in (1, 2)]
    modules = {c["module"] for c in tc.build_report(prs)["candidates"]}
    assert modules == {"ui/src/features/orders"}


def test_without_per_commit_paths_the_whole_pr_is_charged_and_the_row_says_so():
    prs = [pr(n, commits=[commit(), commit("fix")], files=[ORDERS]) for n in (1, 2)]
    only = tc.build_report(prs)["candidates"][0]
    assert only["attribution"] == ["pull_request"]


def test_a_pull_request_nobody_signed_is_a_persons_and_has_nothing_to_tune():
    prs = [pr(n, commits=[commit("fix: mine", [ORDERS])], files=[ORDERS]) for n in (1, 2)]
    assert tc.build_report(prs)["candidates"] == []


def test_people_only_correcting_tests_points_at_steering_not_at_another_test():
    test_path = "ui/src/features/orders/List.test.tsx"
    prs = [pr(n, commits=[commit(), commit("test: fix", [test_path])], files=[test_path])
           for n in (1, 2)]
    only = tc.build_report(prs)["candidates"][0]
    assert [f["where"] for f in only["fixes"]] == ["steering"]


def test_changes_requested_is_charged_to_the_commented_paths_and_points_at_a_gate():
    review = {"state": "CHANGES_REQUESTED", "author_login": "bob"}
    prs = [pr(n, commits=[commit()], files=[ORDERS, STOCK], reviews=[review],
              comments=[{"path": STOCK, "body": "lock order"}]) for n in (1, 2)]
    report = tc.build_report(prs)
    assert [(c["module"], c["kind"]) for c in report["candidates"]] == [
        ("server/core/src/main/kotlin/jp/features/stock", "changes_requested")]
    only = report["candidates"][0]
    assert only["attribution"] == ["review_comment"]
    assert [f["where"] for f in only["fixes"]] == ["gate", "steering"]


def test_min_prs_one_lists_every_intervention_and_unmerged_prs_are_ignored():
    prs = [pr(1, commits=[commit(), commit("fix", [STOCK])], files=[STOCK]),
           {**pr(2, commits=[commit(), commit("fix", [ORDERS])], files=[ORDERS]),
            "merged_at": None}]
    report = tc.build_report(prs, min_prs=1)
    assert report["pull_requests"] == 1
    assert [c["module"] for c in report["candidates"]] == [
        "server/core/src/main/kotlin/jp/features/stock"]


def test_records_without_paths_say_so_rather_than_reporting_nothing_to_tune():
    prs = [{**pr(n, commits=[commit(), commit("fix")], files=[]), "files": None}
           for n in (1, 2)]
    report = tc.build_report(prs)
    assert report["paths_recorded"] is False
    assert report["unattributed_interventions"] == 2
    assert "no changed paths" in tc.render_human(report)


def test_the_report_names_what_it_cannot_derive_and_who_decides():
    report = tc.build_report([])
    assert {line.split(":")[0] for line in report["not_derived"]} == {"cli", "mcp", "permission"}
    assert report["decides"].startswith("a person")
    assert report["schema"] == "rig.tune-candidates/v1"


# ── fetching paths ──────────────────────────────────────────────────────────────────────────

class FakeRunner:
    def __init__(self, table: dict[str, object]):
        self.table = table
        self.calls: list[str] = []

    def run(self, argv, **_):
        path = argv[4]
        self.calls.append(path)
        page = next((a.split("=", 1)[1] for a in argv if a.startswith("page=")), "1")
        body = self.table.get(path, []) if page == "1" else []
        return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")


def _table(review_state: str):
    signed = {"sha": "c" * 40, "parents": [{}], "author": {"login": "a"},
              "commit": {"message": SIGNED, "author": {"date": "2026-12-10T00:00:00Z"}}}
    unsigned = {"sha": "d" * 40, "parents": [{}], "author": {"login": "a"},
                "commit": {"message": "fix: hand", "author": {"date": "2026-12-10T00:30:00Z"}}}
    return {
        "repos/o/r/pulls": [{"number": 5, "body": "", "created_at": "2026-12-10T01:00:00Z",
                             "merged_at": "2026-12-10T02:00:00Z",
                             "updated_at": "2026-12-10T02:00:00Z"}],
        "repos/o/r/pulls/5/commits": [signed, unsigned],
        "repos/o/r/pulls/5/reviews": [{"state": review_state, "user": {"login": "b"}}],
        "repos/o/r/pulls/5/files": [{"filename": ORDERS}, {"filename": STOCK}],
        f"repos/o/r/commits/{'d' * 40}": {"files": [{"filename": ORDERS}]},
        "repos/o/r/pulls/5/comments": [{"path": STOCK, "body": "no", "user": {"login": "b"}}],
    }


def test_fetch_with_paths_reads_unsigned_commits_and_comments_only_when_needed():
    since = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    runner = FakeRunner(_table("CHANGES_REQUESTED"))
    record = fm.fetch("o/r", since=since, runner=runner, with_paths=True)[0]
    assert record["files"] == [ORDERS, STOCK]
    assert [c.get("files") for c in record["commits"]] == [None, [ORDERS]]
    assert record["review_comments"] == [{"path": STOCK, "body": "no", "author_login": "b"}]
    assert f"repos/o/r/commits/{'c' * 40}" not in runner.calls  # a signed commit costs no call

    quiet = FakeRunner(_table("APPROVED"))
    record = fm.fetch("o/r", since=since, runner=quiet, with_paths=True)[0]
    assert "review_comments" not in record and "repos/o/r/pulls/5/comments" not in quiet.calls


def test_fetch_without_paths_makes_no_extra_call():
    since = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    runner = FakeRunner(_table("CHANGES_REQUESTED"))
    record = fm.fetch("o/r", since=since, runner=runner)[0]
    assert "files" not in record
    assert not any(c.endswith(("/files", "/comments")) or "/commits/" in c for c in runner.calls)


# ── command ─────────────────────────────────────────────────────────────────────────────────

class Out:
    def __init__(self):
        self.lines: list[str] = []

    def out(self, text: str = "") -> None:
        self.lines.append(text)


def _args(**over):
    base = {"repo": None, "input": None, "since_days": 28, "dump": None, "min_prs": 2,
            "depth": 2, "agent_pattern": None, "json": True}
    base.update(over)
    return argparse.Namespace(**base)


def test_the_command_reads_saved_records_and_emits_candidates(tmp_path):
    saved = tmp_path / "in.json"
    saved.write_text(json.dumps({"schema": fm.INPUT_SCHEMA, "pull_requests": [
        pr(n, commits=[commit(), commit("fix", [ORDERS])], files=[ORDERS]) for n in (1, 2)]}))
    out = Out()
    cmd_tune(_args(input=str(saved)), out)
    report = json.loads(out.lines[-1])
    assert report["candidates"][0]["module"] == "ui/src/features/orders"
    assert report["source"] == {"input": str(saved)}


@pytest.mark.parametrize("over", [
    {}, {"repo": "o/r", "input": "x"}, {"repo": "o/r", "min_prs": 0},
    {"repo": "o/r", "depth": 0}, {"repo": "o/r", "agent_pattern": "("},
])
def test_the_command_refuses_contradictory_or_invalid_flags(over):
    with pytest.raises(SystemExit) as exc:
        cmd_tune(_args(**over), Out(), runner=FakeRunner({}))
    assert exc.value.code == 2
