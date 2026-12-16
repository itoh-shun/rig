"""`wb issue-candidates`: the evidence the issue-supply recipe drafts from, and nothing more.

Each source is checked for what it turns into a candidate and what it leaves out, and the
duplicate check for the three answers it can give. A candidate that appears with no evidence,
or an issue filed twice because the key line was not recognised, moves a result here.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess

import pytest

from rig_workbench.workbench import issue_candidates as ic
from rig_workbench.workbench.reporting import cmd_issue_candidates

TUNE = {"schema": "rig.tune-candidates/v1", "candidates": [{
    "module": "ui/src/features/orders", "kind": "unsigned_commit", "pull_requests": [3, 7],
    "evidence": [{"pr": 3, "ref": "abc", "note": "fix: by hand"}],
    "fixes": [{"where": "test", "why": "x"}, {"where": "steering", "why": "y"}]}]}


# ── sources ─────────────────────────────────────────────────────────────────────────────────

def test_a_tune_candidate_becomes_a_recurring_intervention_with_its_evidence():
    [c] = ic.from_tune(TUNE)
    assert c["kind"] == "recurring_intervention"
    assert c["key"] == "tune:ui/src/features/orders:unsigned_commit"
    assert c["evidence"][:2] == ["PR #3", "PR #7"] and "abc: fix: by hand" in c["evidence"]
    assert c["suggested_fixes"] == ["test", "steering"]


def test_anything_but_a_tune_report_is_refused():
    with pytest.raises(ic.CollectError):
        ic.from_tune({"schema": "rig.flow/v1"})


def _run(root: pathlib.Path, task_id: str, outcome: dict, task: dict | None = None):
    d = root / ".rig" / "runs" / task_id
    d.mkdir(parents=True)
    (d / "outcome.json").write_text(json.dumps(outcome))
    (d / "task.json").write_text(json.dumps(task or {"input": "fix login"}))


def test_only_an_incident_no_fix_was_linked_to_is_a_candidate(tmp_path):
    _run(tmp_path, "t-open", {"status": "incident", "note": "500 on login", "fixed_by": ""})
    _run(tmp_path, "t-fixed", {"status": "incident", "fixed_by": "t-fix"})
    _run(tmp_path, "t-ok", {"status": "ok"})
    found = ic.from_incidents(tmp_path)
    assert [c["key"] for c in found] == ["incident:t-open"]
    assert "500 on login" in found[0]["title"]
    assert "task input: fix login" in found[0]["evidence"]


def test_no_runs_directory_is_no_incidents(tmp_path):
    assert ic.from_incidents(tmp_path) == []


class GrepRunner:
    def __init__(self, stdout: str = "", code: int = 0, issues=None):
        self.stdout, self.code, self.issues = stdout, code, issues or []
        self.calls: list[list[str]] = []

    def run(self, argv, **_):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.CompletedProcess(argv, self.code, self.stdout, "boom")
        page = next(a.split("=", 1)[1] for a in argv if a.startswith("page="))
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.issues if page == "1" else []), "")


GREP = "\n".join([
    "src/app/a.py:1:# TODO tidy",
    "src/app/b.py:2:# FIXME race",
    "src/app/c.py:3:# HACK for now",
    "src/app/d.py:4:# TODO see #12",                 # names an issue: tracked already
    "src/app/e.py:5:x = 'TODOS'",                     # not a marker word
    "lib/x.py:9:# TODO one-off",                       # below --min-markers
])


def test_markers_that_name_no_issue_are_grouped_by_module_from_min_markers():
    [c] = ic.from_markers(pathlib.Path("."), GrepRunner(GREP), min_markers=3)
    assert c["key"] == "marker:src/app" and len(c["evidence"]) == 3
    assert not any("#12" in e for e in c["evidence"])


def test_grep_finding_nothing_is_no_candidate_and_a_failure_is_an_error():
    assert ic.from_markers(pathlib.Path("."), GrepRunner("", code=1)) == []
    with pytest.raises(ic.CollectError):
        ic.from_markers(pathlib.Path("."), GrepRunner("", code=128))


# ── already filed ───────────────────────────────────────────────────────────────────────────

def _candidates():
    return ic.from_tune(TUNE) + [{"kind": "open_incident", "key": "incident:t-1",
                                  "locator": "t-1", "title": "t", "evidence": [],
                                  "suggested_fixes": []},
                                 {"kind": "untracked_marker", "key": "marker:lib",
                                  "locator": "lib", "title": "m", "evidence": [],
                                  "suggested_fixes": []}]


def test_the_key_line_is_a_duplicate_the_locator_a_possible_one_and_the_rest_new():
    issues = [
        {"number": 40, "title": "x", "body": "...\n<!-- rig-issue-candidate: incident:t-1 -->"},
        {"number": 43, "title": "lib cleanup", "body": "lib is old"},  # `lib` is too broad
        {"number": 41, "title": "Orders screen", "body": "see ui/src/features/orders/List.tsx"},
        {"number": 42, "title": "pr", "body": "", "pull_request": {}},
    ]
    runner = GrepRunner(issues=issues)
    report = ic.build_report(_candidates(), issues=ic.open_issues("o/r", runner), source={})
    status = {c["key"]: (c["duplicate"]["status"], c["duplicate"]["issues"])
              for c in report["candidates"]}
    assert status == {
        "tune:ui/src/features/orders:unsigned_commit": ("related", [41]),
        "incident:t-1": ("duplicate", [40]),
        "marker:lib": ("new", []),
    }
    assert report["counts"] == {"new": 1, "related": 1, "duplicate": 1, "unchecked": 0}


def test_a_broad_locator_or_a_word_that_merely_contains_it_is_not_a_related():
    broad = {"kind": "untracked_marker", "key": "marker:ui", "locator": "ui", "title": "m",
             "evidence": [], "suggested_fixes": []}
    deep = {"kind": "untracked_marker", "key": "marker:a/b/c", "locator": "a/b/c",
            "title": "m", "evidence": [], "suggested_fixes": []}
    issues = [{"number": 1, "title": "ui is slow", "body": "see ui/src/x.ts"},
              {"number": 2, "title": "t", "body": "touches xa/b/c and a/b/cd only"}]
    report = ic.build_report([broad, deep], issues=issues, source={})
    by_key = {c["key"]: c["duplicate"] for c in report["candidates"]}
    assert by_key["marker:ui"] == {"status": "new", "issues": [], "compared_by": ["key"]}
    assert by_key["marker:a/b/c"]["status"] == "new"
    issues.append({"number": 3, "title": "t", "body": "see a/b/c/d.py"})
    report = ic.build_report([deep], issues=issues, source={})
    assert report["candidates"][0]["duplicate"]["issues"] == [3]


def test_without_open_issues_every_candidate_is_unchecked_and_the_report_says_so():
    report = ic.build_report(_candidates(), issues=None, source={})
    assert {c["duplicate"]["status"] for c in report["candidates"]} == {"unchecked"}
    assert "no --repo" in ic.render_human(report)
    assert all(c["key_line"] == f"rig-issue-candidate: {c['key']}" for c in report["candidates"])


def test_the_report_names_what_it_does_not_collect_and_who_decides():
    report = ic.build_report([], issues=None, source={})
    assert report["schema"] == "rig.issue-candidates/v1"
    assert len(report["not_collected"]) == 3 and report["decides"].startswith("a person")


@pytest.mark.parametrize("repo", ["o", "o/r/x", "-o/r", "o/r;rm"])
def test_open_issues_refuses_anything_but_owner_slash_name(repo):
    with pytest.raises(ic.CollectError):
        ic.open_issues(repo, GrepRunner())


# ── command ─────────────────────────────────────────────────────────────────────────────────

class Out:
    def __init__(self):
        self.lines: list[str] = []

    def out(self, text: str = "") -> None:
        self.lines.append(text)


def _args(**over):
    base = {"tune": None, "repo": None, "path": None, "min_markers": 3, "no_markers": True,
            "no_incidents": True, "json": True}
    base.update(over)
    return argparse.Namespace(**base)


def test_the_command_turns_a_saved_tune_report_into_candidates(tmp_path):
    saved = tmp_path / "tune.json"
    saved.write_text(json.dumps(TUNE))
    out = Out()
    cmd_issue_candidates(_args(tune=str(saved)), out)
    report = json.loads(out.lines[-1])
    assert [c["kind"] for c in report["candidates"]] == ["recurring_intervention"]
    assert report["source"] == {"tune": str(saved)}


@pytest.mark.parametrize("over", [{"min_markers": 0}, {"tune": "/nonexistent.json"}])
def test_the_command_refuses_an_invalid_flag_or_an_unreadable_report(over):
    with pytest.raises(SystemExit) as exc:
        cmd_issue_candidates(_args(**over), Out(), runner=GrepRunner())
    assert exc.value.code == 2
