"""Production credential references (brief stage 5): declared by policy, found in the diff.

The sensor never reads a credential's value. What it checks is the change: an added line
that names a declared production secret, or a changed file under a declared production
path. Without a declaration it says it did not look, rather than reporting a clean pass.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess

import pytest

from rig_workbench.govern import credentials
from rig_workbench.govern.policy import EffectivePolicy, PolicyError, _fold, load_policy_document
from rig_workbench.workbench import precheck, reporting

DECL = {"names": ["PROD_DATABASE_URL"], "paths": ["config/production/**"]}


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
    (r / "app.py").write_text("DATABASE_URL = 'sqlite://'\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


def _base(repo: pathlib.Path) -> str:
    return git(repo, "merge-base", "main", "HEAD")


def _doc(scope: str, section: dict) -> dict:
    doc = {"schema": "rig.policy/v2", "scope": scope, "id": f"{scope}-1", "org": "acme",
           "production_credentials": section}
    if scope == "team":
        doc["team"] = "t1"
    return doc


def _load(tmp_path: pathlib.Path, doc: dict) -> dict:
    path = tmp_path / f"{doc['id']}.json"
    path.write_text(json.dumps(doc))
    return load_policy_document(path)


def test_a_declared_name_in_an_added_line_fails(repo):
    (repo / "app.py").write_text("import os\nURL = os.environ['PROD_DATABASE_URL']\n")
    report = precheck.run(repo, _base(repo), DECL)
    sensor = report["sensors"]["production-credentials"]
    assert sensor["status"] == "fail" and "production-credentials" in report["failed"]
    assert sensor["findings"] == ["app.py:2 [name/fail] PROD_DATABASE_URL"]


def test_a_longer_identifier_that_merely_contains_the_name_passes(repo):
    (repo / "app.py").write_text("NOT_PROD_DATABASE_URL_EXAMPLE = 1\n")
    assert precheck.run(repo, _base(repo), DECL)["sensors"]["production-credentials"][
        "status"] == "pass"


def test_a_name_that_was_already_on_the_base_is_not_the_change(repo):
    (repo / "app.py").write_text("PROD_DATABASE_URL = None\n")
    git(repo, "commit", "-qam", "on base")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "feature")
    git(repo, "checkout", "-q", "-b", "next")
    (repo / "other.py").write_text("x = 1\n")
    assert precheck.run(repo, _base(repo), DECL)["status"] == "pass"


def test_an_untracked_file_under_a_production_path_fails(repo):
    (repo / "config" / "production").mkdir(parents=True)
    (repo / "config" / "production" / "db.yml").write_text("host: db\n")
    findings = precheck.run(repo, _base(repo), DECL)["sensors"]["production-credentials"][
        "findings"]
    assert findings == ["config/production/db.yml [path/fail] config/production/**"]


def test_a_finding_never_carries_the_value(repo):
    (repo / "app.py").write_text("PROD_DATABASE_URL = 'postgres://admin:hunter2@db/prod'\n")
    findings = precheck.run(repo, _base(repo), DECL)["sensors"]["production-credentials"][
        "findings"]
    assert findings and not any("hunter2" in f for f in findings)


def test_without_a_declaration_the_sensor_says_it_did_not_look(repo):
    (repo / "app.py").write_text("PROD_DATABASE_URL = 1\n")
    report = precheck.run(repo, _base(repo), None)
    assert report["sensors"]["production-credentials"]["status"] == "skipped"
    assert report["status"] == "pass"
    assert any("production_credentials" in n for n in report["not_checked"])


def test_layers_only_add_names_and_paths(tmp_path):
    eff = EffectivePolicy()
    _fold(eff, _load(tmp_path, _doc("org", {"names": ["A_KEY"]})), None)
    _fold(eff, _load(tmp_path, _doc("team", {"names": ["B_KEY"], "paths": ["prod/*"]})), None)
    assert eff.production_credentials == {"names": ["A_KEY", "B_KEY"], "paths": ["prod/*"]}


@pytest.mark.parametrize("section", [
    ["PROD"], {"names": "PROD"}, {"names": ["has space"]}, {"paths": ["../etc/*"]},
    {"paths": ["/abs/*"]}, {"values": ["x"]},
])
def test_a_malformed_section_is_refused(tmp_path, section):
    with pytest.raises(PolicyError):
        _load(tmp_path, _doc("org", section))


def test_scan_is_pure_over_its_inputs():
    found = credentials.scan([("a.py", 3, "x = PROD_DATABASE_URL")], ["config/production/x"],
                             DECL)
    assert [f["kind"] for f in found] == ["name", "path"]


def test_the_cli_reads_the_declaration_from_the_policy_and_exits_1(repo, monkeypatch):
    eff = EffectivePolicy()
    eff.production_credentials = DECL
    monkeypatch.setattr(reporting, "effective_policy", lambda root: eff)
    (repo / "app.py").write_text("PROD_DATABASE_URL = 1\n")

    class Out:
        lines: list[str] = []

        def out(self, text: str = "") -> None:
            self.lines.append(text)

    out = Out()
    with pytest.raises(SystemExit) as exc:
        reporting.cmd_precheck(argparse.Namespace(path=str(repo), base="main", json=True), out)
    assert exc.value.code == 1
    assert json.loads(out.lines[-1])["failed"] == ["production-credentials"]
