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

A clean precheck is not acceptance. The gate also runs the reviewers, the recipe's checks
and the acceptance criteria, and only `contract` says whether a change is acceptable. What
this buys is that the cheap, deterministic failures are found while the agent can still fix
them, instead of at the gate after the work is handed over.
"""

from __future__ import annotations

import pathlib

from ..ports import ProcessRunner
from ..ports.local import SUBPROCESS
from . import destructive, injection, secrets

SCHEMA = "rig.precheck/v1"
SENSORS = ("secrets", "destructive", "injection")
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


def run(tree: pathlib.Path, merge_base: str) -> dict:
    """Each sensor's findings over the tree's changes since `merge_base`, graded."""
    found = {
        "secrets": [dict(f, grade="fail") for f in secrets.scan_worktree_diff(tree, merge_base)],
        "destructive": destructive.scan_task_diff(tree, merge_base)[0],
        "injection": injection.scan_task_surfaces(tree, merge_base),
    }
    lines = {
        "secrets": [f"{f['path']}:{f['line']} [{f['kind']}/fail] {f['masked_excerpt']}"
                    for f in found["secrets"]],
        "destructive": destructive.format_findings(found["destructive"]),
        "injection": [f"{f['path']}:{f['line']} [{f['kind']}/{f['grade']}] {f['excerpt']}"
                      for f in found["injection"]],
    }
    sensors = {}
    for name in SENSORS:
        grades = [f.get("grade") for f in found[name]]
        status = "fail" if "fail" in grades else ("warn" if grades else "pass")
        sensors[name] = {"status": status, "findings": lines[name]}
    failed = [n for n in SENSORS if sensors[n]["status"] == "fail"]
    return {
        "schema": SCHEMA,
        "status": "fail" if failed else ("warn" if any(
            sensors[n]["status"] == "warn" for n in SENSORS) else "pass"),
        "failed": failed,
        "sensors": sensors,
        "not_checked": [
            "reviewers, recipe checks and acceptance criteria (the gate; see `contract`)",
        ],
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
