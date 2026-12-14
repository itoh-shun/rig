"""Contract tests (brief stage 8): marked by policy, and a change may not weaken them.

Each case builds a real git repository and runs the precheck sensor, so what counts as the
change is what git says changed since the merge base.
"""

from __future__ import annotations

import json
import pathlib
import subprocess

import pytest

from rig_workbench.govern import contract_tests
from rig_workbench.govern.policy import EffectivePolicy, PolicyError, _fold, load_policy_document
from rig_workbench.workbench import precheck

DECL = {"paths": ["tests/contract/**"]}
BASE_TEST = (
    "def test_total_is_sum():\n"
    "    assert total([1, 2]) == 3\n"
    "\n"
    "def test_total_of_nothing():\n"
    "    assert total([]) == 0\n"
)


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: pathlib.Path) -> pathlib.Path:
    r = tmp_path / "work"
    (r / "tests" / "contract").mkdir(parents=True)
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    (r / "tests" / "contract" / "test_total.py").write_text(BASE_TEST)
    (r / "tests" / "test_unit.py").write_text("def test_x():\n    assert True\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


def _sensor(repo: pathlib.Path, decl=DECL) -> dict:
    report = precheck.run(repo, git(repo, "merge-base", "main", "HEAD"), None, decl)
    return report["sensors"]["contract-tests"]


def test_deleting_a_contract_test_file_fails(repo):
    git(repo, "rm", "-q", "tests/contract/test_total.py")
    sensor = _sensor(repo)
    assert sensor["status"] == "fail"
    assert sensor["findings"] == ["tests/contract/test_total.py [deleted/fail] "
                                  "a contract test file is removed"]


def test_dropping_an_assertion_fails(repo):
    (repo / "tests" / "contract" / "test_total.py").write_text(BASE_TEST.replace(
        "    assert total([]) == 0\n", "    total([])\n"))
    assert _sensor(repo)["findings"] == ["tests/contract/test_total.py [weakened/fail] "
                                         "1 test/assert lines removed, 0 added"]


def test_adding_a_skip_marker_fails_with_its_line(repo):
    (repo / "tests" / "contract" / "test_total.py").write_text(
        "import pytest\n\n@pytest.mark.skip\n" + BASE_TEST)
    assert _sensor(repo)["findings"] == ["tests/contract/test_total.py:3 [skipped/fail] "
                                         "a skip or disable marker is added"]


def test_rewriting_an_assertion_in_place_passes(repo):
    (repo / "tests" / "contract" / "test_total.py").write_text(BASE_TEST.replace(
        "== 3", "== 1 + 2"))
    assert _sensor(repo)["status"] == "pass"


def test_adding_contract_tests_passes(repo):
    (repo / "tests" / "contract" / "test_more.py").write_text(
        "def test_more():\n    assert 1\n")
    (repo / "tests" / "contract" / "test_total.py").write_text(
        BASE_TEST + "\ndef test_neg():\n    assert total([-1]) == -1\n")
    git(repo, "add", "-A")
    assert _sensor(repo)["status"] == "pass"


def test_tests_that_are_not_marked_may_be_thrown_away(repo):
    git(repo, "rm", "-q", "tests/test_unit.py")
    assert _sensor(repo)["status"] == "pass"


def test_a_removed_line_that_looks_like_a_header_is_still_content(repo):
    (repo / "tests" / "contract" / "test_total.py").write_text(
        BASE_TEST + "# -- notes\n")
    git(repo, "commit", "-qam", "notes")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "feature")
    git(repo, "checkout", "-q", "-b", "next")
    (repo / "tests" / "contract" / "test_total.py").write_text(BASE_TEST)
    assert _sensor(repo)["status"] == "pass"


def test_without_a_declaration_the_sensor_says_it_did_not_look(repo):
    git(repo, "rm", "-q", "tests/contract/test_total.py")
    report = precheck.run(repo, git(repo, "merge-base", "main", "HEAD"))
    assert report["sensors"]["contract-tests"]["status"] == "skipped"
    assert any("contract_tests" in n for n in report["not_checked"])


def _load(tmp_path: pathlib.Path, scope: str, section: object) -> dict:
    doc = {"schema": "rig.policy/v2", "scope": scope, "id": f"{scope}-1", "org": "acme",
           "contract_tests": section}
    if scope == "team":
        doc["team"] = "t1"
    path = tmp_path / f"{scope}.json"
    path.write_text(json.dumps(doc))
    return load_policy_document(path)


def test_layers_only_mark_more_tests(tmp_path):
    eff = EffectivePolicy()
    _fold(eff, _load(tmp_path, "org", {"paths": ["e2e/**"]}), None)
    _fold(eff, _load(tmp_path, "team", {"paths": ["tests/contract/**"]}), None)
    assert eff.contract_tests == {"paths": ["e2e/**", "tests/contract/**"]}


@pytest.mark.parametrize("section", [["e2e"], {"paths": "e2e"}, {"paths": ["../x"]},
                                     {"names": ["x"]}])
def test_a_malformed_section_is_refused(tmp_path, section):
    with pytest.raises(PolicyError):
        _load(tmp_path, "org", section)


def test_scan_recognises_other_languages():
    diff = ("diff --git a/e2e/a.spec.ts b/e2e/a.spec.ts\n--- a/e2e/a.spec.ts\n"
            "+++ b/e2e/a.spec.ts\n@@ -1,2 +1,1 @@\n-  expect(x).toBe(1)\n"
            "@@ -5 +4 @@\n+  it.skip('works', () => {})\n")
    kinds = [f["kind"] for f in contract_tests.scan(diff, {"paths": ["e2e/**"]})]
    assert kinds == ["weakened", "skipped"]
