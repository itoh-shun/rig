"""`wb precheck`: the gate's deterministic sensors over unfinished work, with no rig task.

Each case builds a real git repository, so what is scanned is decided by git exactly as it
is for the agent: committed and uncommitted changes since the merge base, plus untracked
files — and nothing that was already on the base.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess

import pytest

from rig_workbench.workbench import precheck
from rig_workbench.workbench.reporting import cmd_precheck

# Assembled at run time so this file itself carries no secret-shaped literal.
AWS_KEY = "AKIA" + "IOSFODNN7" + "EXAMPLQ"


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: pathlib.Path) -> pathlib.Path:
    r = tmp_path / "work"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    (r / "README.md").write_text("hello\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


class Out:
    def __init__(self):
        self.lines: list[str] = []

    def out(self, text: str = "") -> None:
        self.lines.append(text)


def _run(repo: pathlib.Path, **over) -> tuple[dict, int]:
    args = argparse.Namespace(path=str(repo), base="main", json=True)
    for k, v in over.items():
        setattr(args, k, v)
    out = Out()
    code = 0
    try:
        cmd_precheck(args, out)
    except SystemExit as exc:
        code = int(exc.code or 0)
    return json.loads(out.lines[-1]), code


def test_a_clean_change_passes(repo):
    (repo / "app.py").write_text("print('hi')\n")
    report, code = _run(repo)
    assert report["schema"] == "rig.precheck/v1"
    assert report["status"] == "pass" and code == 0
    assert report["base"] == "main"


def test_an_uncommitted_secret_fails_and_its_excerpt_is_masked(repo):
    (repo / "config.py").write_text(f"KEY = '{AWS_KEY}'\n")
    report, code = _run(repo)
    assert code == 1
    assert report["failed"] == ["secrets"]
    assert AWS_KEY not in json.dumps(report)


def test_a_committed_destroyer_fails(repo):
    (repo / "deploy.sh").write_text("rm -rf /\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "x")
    report, code = _run(repo)
    assert code == 1 and "destructive" in report["failed"]


def test_what_was_already_on_the_base_is_not_this_branchs_finding(tmp_path):
    r = tmp_path / "w"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    (r / "old.sh").write_text("rm -rf /\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    (r / "new.py").write_text("x = 1\n")
    report, code = _run(r)
    assert report["status"] == "pass" and code == 0


def test_invisible_unicode_in_prose_fails_as_injection(repo):
    (repo / "notes.md").write_text("ignore\u200b this\n")
    report, code = _run(repo)
    assert code == 1 and "injection" in report["failed"]


def test_a_clean_precheck_says_what_it_did_not_check(repo):
    report, _ = _run(repo)
    assert any("contract" in item for item in report["not_checked"])


def test_without_a_base_branch_the_default_list_is_tried(repo):
    git(repo, "branch", "-m", "main", "trunk")
    with pytest.raises(precheck.PrecheckError, match="pass --base"):
        precheck.resolve(repo, None)
    tree, ref, _ = precheck.resolve(repo, "trunk")
    assert ref == "trunk" and tree == repo.resolve()


def test_outside_a_working_tree_and_an_option_shaped_base_are_refused(tmp_path, repo):
    with pytest.raises(precheck.PrecheckError, match="not inside a git working tree"):
        precheck.resolve(tmp_path, "main")
    with pytest.raises(precheck.PrecheckError, match="not an option"):
        precheck.resolve(repo, "--output=/tmp/x")


def test_the_command_exits_2_when_it_cannot_resolve_a_base(repo):
    with pytest.raises(SystemExit) as exc:
        cmd_precheck(argparse.Namespace(path=str(repo), base="nope", json=True), Out())
    assert exc.value.code == 2
