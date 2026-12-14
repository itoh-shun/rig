"""The PR judge (brief stage 5): rig's verdict on a pull request, as a status check's exit code.

Each case runs the real script against a real git repository with the real CLI, because
what matters is the exit code a required check would read: a deterministic failure or a
refusal must be red, an undecided gate must not be silently green once a team requires
acceptance, and rig being unable to answer must not look like either.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rig-pr-judge.sh"
ACTION = ROOT / "judge" / "action.yml"


def _rig_wb(tmp_path: pathlib.Path) -> pathlib.Path:
    """A `rig-wb` on PATH that runs this checkout, as `pip install` would provide in CI."""
    exe = tmp_path / "bin" / "rig-wb"
    exe.parent.mkdir(exist_ok=True)
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} -c 'import sys; sys.argv[0] = \"rig-wb\"; "
                   "from rig_workbench.cli import main; main()' \"$@\"\n")
    exe.chmod(0o755)
    return exe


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
    (r / "app.txt").write_text("hello\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    git(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(r, "checkout", "-q", "-b", "pr")
    return r


def _commit(repo: pathlib.Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"feat: {name}")
    return git(repo, "rev-parse", "HEAD")


def _judge(repo: pathlib.Path, head: str, tmp_path: pathlib.Path, **env) -> tuple[int, dict]:
    out_dir = tmp_path / "out"
    outputs = tmp_path / "github_output"
    run_env = {**os.environ, "RIG_HEAD": head, "RIG_BASE": "origin/main", "RIG_WB": str(_rig_wb(tmp_path)),
               "RIG_OUT_DIR": str(out_dir), "GITHUB_OUTPUT": str(outputs),
               "PYTHONPATH": str(ROOT), **env}
    run_env.pop("GITHUB_STEP_SUMMARY", None)
    proc = subprocess.run([str(SCRIPT)], cwd=repo, env=run_env, capture_output=True, text=True,
                          timeout=180)
    answers = dict(line.split("=", 1) for line in outputs.read_text().splitlines())
    return proc.returncode, answers


def test_an_undecided_gate_passes_while_a_person_still_decides_the_merge(repo, tmp_path):
    head = _commit(repo, "app.txt", "hello world\n")
    code, answers = _judge(repo, head, tmp_path)
    assert (code, answers["precheck"], answers["contract"]) == (0, "pass", "pending")


def test_an_undecided_gate_fails_once_acceptance_is_required(repo, tmp_path):
    head = _commit(repo, "app.txt", "hello world\n")
    code, answers = _judge(repo, head, tmp_path, RIG_REQUIRE_ACCEPTABLE="true")
    assert (code, answers["contract"]) == (1, "pending")


def test_a_deterministic_failure_is_red_whatever_the_contract_says(repo, tmp_path):
    head = _commit(repo, "key.txt", "key = " + "AKIA" + "IOSFODNN7" + "EXAMPLQ" + "\n")
    code, answers = _judge(repo, head, tmp_path)
    assert (code, answers["precheck"]) == (1, "fail")


def test_a_refused_import_is_rig_unable_to_answer_not_a_verdict(repo, tmp_path):
    head = git(repo, "rev-parse", "origin/main")
    code, answers = _judge(repo, head, tmp_path)
    assert (code, answers["contract"]) == (2, "execution-error")
    contract = json.loads((tmp_path / "out" / "contract.json").read_text())
    assert "import was refused" in contract["reason"]


def test_the_action_wires_every_input_to_the_script():
    action = yaml.safe_load(ACTION.read_text())
    assert action["runs"]["using"] == "composite"
    env = action["runs"]["steps"][-1]["env"]
    for name in ("head", "base", "type", "producer", "require_acceptable"):
        assert f"inputs.{name}" in env[f"RIG_{name.upper()}"]
    assert set(action["outputs"]) == {"precheck", "contract"}
    assert os.access(SCRIPT, os.X_OK)
