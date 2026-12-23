"""The light bugfix/feature flows: fewer steps and reviewers, the same gate.

The default flows run every step at any size, so a five-line fix used to cost seven steps and
four parallel reviewers. `--light` is how a caller says the change is small and low-risk. What
has to hold is that it only ever makes the *flow* lighter: the gate, the isolation and the
default route stay as they are.
"""

import argparse
import re
import subprocess
import sys

import pytest

from rig_workbench.orchestrate.recipes import resolve_effective
from rig_workbench.packs.resolver import resolve_asset
from rig_workbench.workbench.capabilities import RouteResolutionError, resolve_task_route
from rig_workbench.workbench.route_cli import add_context_arguments, route_context
from tests.conftest import REPO_ROOT


def _steps(recipe, tmp_path):
    asset = resolve_asset("recipe", recipe, project=tmp_path, shared=tmp_path)
    return resolve_effective(asset.path, diff_lines=5, manifest={})["steps"]


def _reviewers(steps):
    return [persona for step in steps if step.get("gate") == "review-gate"
            for persona in step["personas"]]


@pytest.mark.parametrize("task_type, light", [
    ("bugfix", "light-bugfix"), ("feature", "light-feature"),
])
def test_light_changes_the_recipe_and_keeps_the_isolation(tmp_path, task_type, light):
    default = resolve_task_route(task_type, {}, tmp_path)
    chosen = resolve_task_route(task_type, {"light": True}, tmp_path)
    assert default["recipe"] == task_type, "the default route must not move"
    assert (chosen["status"], chosen["recipe"], chosen["tier"]) == ("ready", light, "core")
    assert chosen["worktree"] is default["worktree"] is True


@pytest.mark.parametrize("task_type, light", [
    ("bugfix", "light-bugfix"), ("feature", "light-feature"),
])
def test_a_light_flow_is_lighter_but_still_reviewed_and_gated(tmp_path, task_type, light):
    full, small = _steps(task_type, tmp_path), _steps(light, tmp_path)
    assert len(small) < len(full)
    assert 0 < len(_reviewers(small)) < len(_reviewers(full))
    assert set(_reviewers(small)) <= set(_reviewers(full))
    assert small[-1]["gate"] == "acceptance-gate"
    assert "test" in [step["id"] for step in small]
    # A light flow has to run in any language; `fast-bugfix` is the one tied to Python.
    assert not any(step["checks"] for step in small)


def test_light_is_refused_where_it_has_no_meaning(tmp_path):
    with pytest.raises(RouteResolutionError, match="no light flow"):
        resolve_task_route("refactor", {"light": True}, tmp_path)
    with pytest.raises(RouteResolutionError, match="both choose the recipe"):
        resolve_task_route("bugfix", {"light": True, "recipe": "bugfix"}, tmp_path)


def test_the_flag_reaches_the_route_context():
    parser = argparse.ArgumentParser()
    add_context_arguments(parser)
    assert route_context(parser.parse_args(["--light"]))["light"] is True
    assert route_context(parser.parse_args([]))["light"] is False


def test_new_registers_a_light_task_with_the_full_gate(tmp_path):
    """Through the real command, because `new` builds its own route context."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=tmp_path, check=True, capture_output=True)

    repo_script = REPO_ROOT / "scripts" / "workbench.py"
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "init")
    done = subprocess.run(
        [sys.executable, str(repo_script), "new", "fix it", "--type", "bugfix", "--light",
         "--slug", "light", "--no-worktree"],
        cwd=tmp_path, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    assert "recipe: light-bugfix" in done.stdout
    assert "gate: standard + bugfix" in done.stdout
    assert "flow: 4 steps" in done.stdout


# ── what loads on every /rig:go ──────────────────────────────────────────────
#: Upper bounds in bytes for the two documents every `/rig:go` loads whole. They stood at
#: 23,762 and 55,706 before the subcommand detail, the flag list and §7 moved to files that are
#: read when wanted. Raising one is a decision to charge every task for the addition.
_ENTRY_BUDGET = {"commands/go.md": 13_000, "skills/engine/SKILL.md": 41_000}


@pytest.mark.parametrize("path, limit", _ENTRY_BUDGET.items())
def test_an_entry_document_stays_within_its_budget(path, limit):
    size = len((REPO_ROOT / path).read_bytes())
    assert size <= limit, (
        f"{path} is {size} bytes (budget {limit}); move what a first turn does not need to a "
        f"file that is read when wanted")


def test_every_routed_subcommand_keeps_its_full_description():
    """`go.md` keeps a short row to match on; the detail it used to carry lives one file over."""
    def names(text):
        return {re.sub(r"[ \\[(<].*", "", cell) for cell in re.findall(r"(?m)^\| `([^`]+)`", text)}

    short = names((REPO_ROOT / "commands" / "go.md").read_text(encoding="utf-8"))
    full = names((REPO_ROOT / "skills" / "engine" / "WORKBENCH-COMMANDS.md")
                 .read_text(encoding="utf-8"))
    assert len(short) > 40
    assert short == full
