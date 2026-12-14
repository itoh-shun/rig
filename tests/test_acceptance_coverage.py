"""`contract`'s `acceptance_coverage`: which recipe acceptance lines this task's gate judges.

Built against shipped recipes, so a recipe that changes its bindings changes these counts on
purpose: the coverage is a statement about the catalogue, and the catalogue is the fixture.
"""

from __future__ import annotations

import json
import pathlib

from rig_workbench.assurance.contract import acceptance_coverage
from rig_workbench.workbench.progress import recipe_acceptance_lines


def _run(tmp_path: pathlib.Path, recipe: str, gate: list[str]) -> pathlib.Path:
    run = tmp_path / "run"
    run.mkdir()
    (run / "task.json").write_text(json.dumps({"recipe": recipe}))
    (run / "acceptance.json").write_text(json.dumps(
        {"checks": [{"name": n, "status": "pending"} for n in gate]}))
    return run


def test_an_id_form_line_is_bound_to_the_criterion_it_leads_with():
    lines = recipe_acceptance_lines("bugfix")
    assert lines and all(line["bound"] for line in lines)
    assert any(line["bound"] == "no_secret_leak" for line in lines)


def test_a_line_declared_unobserved_is_bound_to_nothing():
    lines = recipe_acceptance_lines("brainstorm")
    assert lines and all(line["bound"] is None for line in lines)


def test_an_unknown_recipe_is_unreadable_not_empty():
    assert recipe_acceptance_lines("no-such-recipe") is None
    assert recipe_acceptance_lines("") is None


def test_every_line_bound_to_a_criterion_on_the_gate_is_observed(tmp_path):
    names = sorted({line["bound"] for line in recipe_acceptance_lines("bugfix")})
    coverage = acceptance_coverage(_run(tmp_path, "bugfix", names))
    assert coverage["readable"] and coverage["unobserved"] == []
    assert coverage["observed"] == coverage["lines"]


def test_a_line_bound_to_a_criterion_this_gate_lacks_is_listed_with_why(tmp_path):
    coverage = acceptance_coverage(_run(tmp_path, "bugfix", ["no_secret_leak"]))
    assert coverage["observed"] == 1
    assert len(coverage["unobserved"]) == coverage["lines"] - 1
    assert all("not on this task's gate" in item["reason"] for item in coverage["unobserved"])


def test_a_line_bound_to_nothing_says_so(tmp_path):
    coverage = acceptance_coverage(_run(tmp_path, "brainstorm", ["no_secret_leak"]))
    assert coverage["observed"] == 0
    assert all("binds no gate criterion" in item["reason"] for item in coverage["unobserved"])


def test_an_unreadable_recipe_is_reported_as_unknown_not_as_fully_judged(tmp_path):
    coverage = acceptance_coverage(_run(tmp_path, "no-such-recipe", []))
    assert coverage["readable"] is False and "unknown" in coverage["reason"]
    assert "unobserved" not in coverage
