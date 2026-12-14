"""Operation tiers (brief stage 4): declared by policy, only ever tightened, recorded, not enforced."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess

import pytest

from rig_workbench.govern import operations
from rig_workbench.govern.policy import EffectivePolicy, PolicyError, _fold, load_policy_document
from rig_workbench.workbench import reporting


def _doc(scope: str, ops: dict, **extra) -> dict:
    doc = {"schema": "rig.policy/v2", "scope": scope, "id": f"{scope}-1", "org": "acme",
           "operations": ops, **extra}
    if scope == "team":
        doc["team"] = "t1"
    return doc


def _write(tmp_path: pathlib.Path, doc: dict) -> pathlib.Path:
    path = tmp_path / f"{doc['id']}.json"
    path.write_text(json.dumps(doc))
    return path


def test_defaults_put_each_example_from_the_brief_in_its_tier():
    assert operations.classify("push_work_branch")["tier"] == "reversible"
    assert operations.classify("merge_default_branch")["tier"] == "hard-to-reverse"
    assert operations.classify("deploy_production")["tier"] == "irreversible"


def test_an_unclassified_operation_is_treated_as_irreversible():
    result = operations.classify("drop_everything")
    assert result["tier"] == "irreversible" and "unclassified" in result["source"]


def test_nothing_is_enforced_and_each_tier_says_what_it_would_require():
    for kind in ("push_work_branch", "merge_default_branch", "deploy_production"):
        result = operations.classify(kind)
        assert result["enforced"] is False
    assert operations.classify("push_work_branch")["would_require"] == []
    assert "a person approves" in operations.classify("merge_default_branch")["would_require"]


def test_a_layer_may_move_an_operation_up(tmp_path):
    eff = EffectivePolicy()
    doc = load_policy_document(_write(tmp_path, _doc("org", {"push_work_branch": "hard-to-reverse",
                                                             "rotate_keys": "irreversible"})))
    _fold(eff, doc, None)
    result = operations.classify("push_work_branch", eff.operations, eff.operation_origin)
    assert result["tier"] == "hard-to-reverse" and "org:org-1" in result["source"]


def test_a_layer_may_not_move_a_default_down(tmp_path):
    eff = EffectivePolicy()
    doc = load_policy_document(_write(tmp_path, _doc("org", {"deploy_production": "reversible"})))
    with pytest.raises(PolicyError, match="towards irreversible"):
        _fold(eff, doc, None)


def test_a_child_layer_may_not_undo_what_its_parent_raised(tmp_path):
    eff = EffectivePolicy()
    _fold(eff, load_policy_document(_write(tmp_path, _doc("org", {"run_local_tests": "irreversible"}))), None)
    child = load_policy_document(_write(tmp_path, _doc("team", {"run_local_tests": "hard-to-reverse"})))
    with pytest.raises(PolicyError, match="below irreversible"):
        _fold(eff, child, None)


@pytest.mark.parametrize("ops", [{"Bad-Name": "reversible"}, {"x": "maybe"}, ["x"]])
def test_a_malformed_operations_section_is_refused(tmp_path, ops):
    with pytest.raises(PolicyError):
        load_policy_document(_write(tmp_path, _doc("org", ops)))


class Out:
    def __init__(self):
        self.lines: list[str] = []

    def out(self, text: str = "") -> None:
        self.lines.append(text)


def test_classifying_records_to_the_audit_log_and_exits_zero(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo)
    out = Out()
    reporting.cmd_operation(argparse.Namespace(kind="merge_default_branch", no_record=False,
                                               json=True), out)
    result = json.loads(out.lines[-1])
    assert result["recorded"] is True and result["enforced"] is False
    events = [json.loads(line) for line in (repo / ".rig" / "audit.jsonl").read_text().splitlines()]
    assert events[-1]["action"] == "operation_classified"
    assert events[-1]["tier"] == "hard-to-reverse"


def test_no_record_writes_nothing(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo)
    reporting.cmd_operation(argparse.Namespace(kind="send_external", no_record=True, json=True), Out())
    assert not (repo / ".rig" / "audit.jsonl").exists()


def test_an_option_shaped_or_malformed_kind_is_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        reporting.cmd_operation(argparse.Namespace(kind="--rm", no_record=True, json=True), Out())
    assert exc.value.code == 2
