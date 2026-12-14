"""The light gate an agent runs on its own unfinished work (`wb precheck`).

The frontier-engineering brief (stage 2) asks that the checks rig applies at the acceptance
gate be callable by the agent while it is still working (principle 4: a tool you use to
verify output, the agent should be able to use too). The acceptance gate needs a rig task;
an agent working in a T3 Code thread, a Codex session or a plain branch has none. So this
runs the gate's three deterministic sensors over exactly what the gate would see — the
added lines and untracked files of the current working tree against the merge base with a
base branch — with no task, no `.rig/` and nothing written:

    secrets       every finding fails (scan-secrets)
    destructive   unambiguous destroyers fail, context-dependent ones warn (scan-destructive)
    injection     invisible unicode fails, suspicious phrases warn (scan-injection)
    production-credentials
                  a declared production credential named in an added line, or a changed
                  file under a declared production path, fails (stage 5; only when the
                  govern policy declares `production_credentials`)
    contract-tests
                  a marked contract test file deleted, weakened (fewer test/assert lines)
                  or skipped fails (stage 8; only when the policy declares `contract_tests`)

A clean precheck is not acceptance. The gate also runs the reviewers, the recipe's checks
and the acceptance criteria, and only `contract` says whether a change is acceptable. What
this buys is that the cheap, deterministic failures are found while the agent can still fix
them, instead of at the gate after the work is handed over.
"""

from __future__ import annotations

import pathlib

from ..ports import ProcessRunner
from ..ports.local import SUBPROCESS
from ..govern import contract_tests, credentials
from . import destructive, injection, secrets

SCHEMA = "rig.precheck/v1"
SENSORS = ("secrets", "destructive", "injection", "production-credentials", "contract-tests")
_DEFAULT_BASES = ("origin/HEAD", "origin/main", "origin/master", "main", "master")


class PrecheckError(RuntimeError):
    pass


def _git(runner: ProcessRunner, cwd: pathlib.Path, *args: str) -> str | None:
    result = runner.run(["git", "-C", str(cwd), *args], timeout=60)
    return (result.stdout or "").strip() if result.returncode == 0 else None


def resolve(cwd: pathlib.Path, base: str | None,
            runner: ProcessRunner = SUBPROCESS) -> tuple[pathlib.Path, str, str]:
    """(working tree top level, base ref used, merge-base commit)."""
    top = _git(runner, cwd, "rev-parse", "--show-toplevel")
    if not top:
        raise PrecheckError(f"{cwd} is not inside a git working tree")
    tree = pathlib.Path(top)
    if base is not None and base.startswith("-"):
        raise PrecheckError(f"--base must be a ref, not an option: {base[:80]}")
    candidates = (base,) if base else _DEFAULT_BASES
    for ref in candidates:
        commit = _git(runner, tree, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if not commit:
            continue
        merge_base = _git(runner, tree, "merge-base", commit, "HEAD")
        if merge_base:
            return tree, ref, merge_base
        raise PrecheckError(f"{ref} and HEAD share no history")
    tried = base or ", ".join(_DEFAULT_BASES)
    raise PrecheckError(f"no base to compare against (tried {tried}); pass --base <ref>")


def _credential_findings(tree: pathlib.Path, merge_base: str,
                         decl: dict[str, list[str]]) -> list[dict]:
    diff = secrets.worktree_diff_text(tree, merge_base)
    added = list(secrets.iter_added_lines(diff))
    untracked = secrets.untracked_files(tree)
    for f, rel in untracked:
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        added += [(rel, i, line) for i, line in enumerate(text.splitlines(), 1)]
    changed = {rel for rel, _, _ in added} | {rel for _, rel in untracked}
    return [dict(f, grade="fail") for f in credentials.scan(added, changed, decl)]


def run(tree: pathlib.Path, merge_base: str,
        production_credentials: dict[str, list[str]] | None = None,
        contract_test_paths: dict[str, list[str]] | None = None) -> dict:
    """Each sensor's findings over the tree's changes since `merge_base`, graded.

    `production_credentials` is the govern policy's declaration. Without one that sensor
    is `skipped` — rig does not guess which secrets are production's — and says so."""
    declared = credentials.declared(production_credentials)
    contracts = contract_tests.declared(contract_test_paths)
    found = {
        "secrets": [dict(f, grade="fail") for f in secrets.scan_worktree_diff(tree, merge_base)],
        "destructive": destructive.scan_task_diff(tree, merge_base)[0],
        "injection": injection.scan_task_surfaces(tree, merge_base),
        "production-credentials": (_credential_findings(tree, merge_base, production_credentials)
                                   if declared else []),
        "contract-tests": ([dict(f, grade="fail") for f in contract_tests.scan(
            secrets.worktree_diff_text(tree, merge_base), contract_test_paths)]
                           if contracts else []),
    }
    lines = {
        "secrets": [f"{f['path']}:{f['line']} [{f['kind']}/fail] {f['masked_excerpt']}"
                    for f in found["secrets"]],
        "destructive": destructive.format_findings(found["destructive"]),
        "injection": [f"{f['path']}:{f['line']} [{f['kind']}/{f['grade']}] {f['excerpt']}"
                      for f in found["injection"]],
        "production-credentials": [
            f"{f['path']}{'' if f['line'] is None else ':' + str(f['line'])} "
            f"[{f['kind']}/fail] {f['match']}" for f in found["production-credentials"]],
        "contract-tests": [
            f"{f['path']}{'' if f['line'] is None else ':' + str(f['line'])} "
            f"[{f['kind']}/fail] {f['detail']}" for f in found["contract-tests"]],
    }
    sensors = {}
    for name in SENSORS:
        grades = [f.get("grade") for f in found[name]]
        status = "fail" if "fail" in grades else ("warn" if grades else "pass")
        sensors[name] = {"status": status, "findings": lines[name]}
    not_checked = ["reviewers, recipe checks and acceptance criteria (the gate; see `contract`)"]
    if not declared:
        sensors["production-credentials"]["status"] = "skipped"
        not_checked.append("production credential references (the govern policy declares no "
                           "`production_credentials`)")
    if not contracts:
        sensors["contract-tests"]["status"] = "skipped"
        not_checked.append("contract tests (the govern policy declares no `contract_tests`)")
    failed = [n for n in SENSORS if sensors[n]["status"] == "fail"]
    return {
        "schema": SCHEMA,
        "status": "fail" if failed else ("warn" if any(
            sensors[n]["status"] == "warn" for n in SENSORS) else "pass"),
        "failed": failed,
        "sensors": sensors,
        "not_checked": not_checked,
    }


def render_human(report: dict, tree: pathlib.Path, ref: str, merge_base: str) -> str:
    lines = [f"## rig precheck: {tree} vs {ref} ({merge_base[:12]})", ""]
    for name in SENSORS:
        s = report["sensors"][name]
        lines.append(f"- {name}: {s['status']}")
        lines += [f"    {f}" for f in s["findings"]]
    lines += ["", f"result: {report['status']}"
              + (f" — fix {', '.join(report['failed'])} before handing the work over"
                 if report["failed"] else ""),
              "not checked here: " + "; ".join(report["not_checked"])]
    return "\n".join(lines)
