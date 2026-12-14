"""Human summary by stage (brief stage 7): everything at first, only the four points later.

The stage is the team's decision, declared in the policy; the stricter stage wins whenever
a change touches a file that is still at `intro`. The four points say where to look and
carry the evidence, and an empty point says rig found nothing — not that nobody need look.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from rig_workbench.govern import operations, summary_stage
from rig_workbench.govern.policy import EffectivePolicy, PolicyError, _fold, load_policy_document
from rig_workbench.workbench import human_summary


def classify(kind: str) -> dict:
    return operations.classify(kind)


CONTRACT = {"task_id": "t1", "status": "pending", "final_status": "in-progress",
            "gate_status": "pending", "reason": "gate pending", "receipt": "x"}


def test_a_change_with_any_intro_file_is_summarised_at_intro():
    decl = {"default": "mature", "paths": {"core/**": "intro"}}
    assert summary_stage.stage_for(["docs/a.md"], decl) == "mature"
    assert summary_stage.stage_for(["docs/a.md", "core/x.py"], decl) == "intro"


def test_without_a_policy_everything_is_intro():
    assert summary_stage.stage_for(["a.py"], None) == "intro"


def test_intro_shows_the_whole_diff_and_every_review():
    reviews = [{"persona": "design-reviewer", "verdict": "APPROVE", "body": "fine\n"}]
    s = human_summary.build(CONTRACT, "intro", [], reviews, [], "+line\n", classify)
    assert s["diff"] == "+line\n" and s["reviews"] == reviews and "points" not in s
    assert "fine" in human_summary.render_human(s)


def test_mature_shows_only_the_four_points():
    s = human_summary.build(CONTRACT, "mature", [], [], [], "+secret diff\n", classify)
    assert [p["topic"] for p in s["points"]] == ["design", "impact", "security", "irreversible"]
    assert "diff" not in s and "reviews" not in s
    assert not any(p["needs_judgement"] for p in s["points"])


def test_each_point_carries_its_evidence():
    changes = human_summary.parse_name_status(
        "A\tsrc/new.py\nD\tsrc/old.py\nR100\tsrc/a.py\tsrc/b.py\n"
        "A\tdb/migrations/V2__add.sql\nM\tDockerfile\n")
    reviews = [{"persona": "security-reviewer", "verdict": "REJECT", "body": None},
               {"persona": "design-reviewer", "verdict": "APPROVE_WITH_CONDITIONS", "body": None}]
    checks = [{"name": "no_secret_leak", "status": "failed"}, {"name": "tests_pass",
                                                               "status": "failed"}]
    points = {p["topic"]: p for p in human_summary.points(changes, reviews, checks, classify)}
    assert points["design"]["evidence"][0] == "design-reviewer: APPROVE_WITH_CONDITIONS"
    assert "new file: src/new.py" in points["design"]["evidence"]
    assert points["impact"]["evidence"] == ["deleted: src/old.py", "renamed: src/a.py -> src/b.py"]
    assert points["security"]["evidence"] == ["security-reviewer: REJECT",
                                              "no_secret_leak: failed"]
    assert points["irreversible"]["evidence"] == [
        "db/migrations/V2__add.sql: apply_shared_migration (hard-to-reverse)",
        "Dockerfile: deploy_production (irreversible)"]
    assert all(p["needs_judgement"] for p in points.values())


def test_the_irreversible_point_uses_the_tiers_the_team_declared():
    changes = human_summary.parse_name_status("M\tdb/migrations/V3__x.sql\n")
    declared = {"apply_shared_migration": "irreversible"}
    pts = human_summary.points(changes, [], [],
                               lambda k: operations.classify(k, declared, {}))
    assert pts[3]["evidence"] == ["db/migrations/V3__x.sql: apply_shared_migration (irreversible)"]


def _load(tmp_path: pathlib.Path, scope: str, section: object) -> dict:
    doc = {"schema": "rig.policy/v2", "scope": scope, "id": f"{scope}-1", "org": "acme",
           "summary_stage": section}
    if scope == "team":
        doc["team"] = "t1"
    path = tmp_path / f"{scope}.json"
    path.write_text(json.dumps(doc))
    return load_policy_document(path)


def test_a_layer_may_not_relax_an_upstream_intro(tmp_path):
    eff = EffectivePolicy()
    _fold(eff, _load(tmp_path, "org", {"paths": {"core/**": "intro"}}), None)
    with pytest.raises(PolicyError, match="may not relax"):
        _fold(eff, _load(tmp_path, "team", {"paths": {"core/**": "mature"}}), None)


def test_a_layer_may_move_a_path_to_mature_where_nothing_upstream_holds_intro(tmp_path):
    eff = EffectivePolicy()
    _fold(eff, _load(tmp_path, "org", {"default": "intro"}), None)
    _fold(eff, _load(tmp_path, "team", {"paths": {"docs/**": "mature"}}), None)
    assert eff.summary_stage == {"default": "intro", "paths": {"docs/**": "mature"}}


@pytest.mark.parametrize("section", [["intro"], {"default": "later"}, {"paths": {"x": "y"}},
                                     {"paths": {"../x": "intro"}}, {"stage": "intro"}])
def test_a_malformed_section_is_refused(tmp_path, section):
    with pytest.raises(PolicyError):
        _load(tmp_path, "org", section)
