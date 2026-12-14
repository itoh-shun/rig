"""Contract tests a change may not weaken (frontier-engineering brief, stage 8).

Principle 6 treats code as disposable: an agent may throw an implementation away and write
it again. What must survive the rewrite is the yardstick that says whether the rewrite is
right — the end-to-end, property and load tests a team keeps whatever the code looks like.
An agent that may rewrite the code must not also be free to rewrite the measure of it.

The policy marks which tests are contract tests:

    "contract_tests": {"paths": ["tests/e2e/**", "tests/contract/**"]}

and a change is refused when, in one of those files, it

    deletes the file                                     kind: deleted
    removes more test definitions or assertions
      than it adds                                       kind: weakened
    adds a skip / disable marker                         kind: skipped

Layers combine by union, like every other policy key: a layer can mark more tests as
contract tests, never unmark one an upstream layer marked. The rule is about the diff, not
about what the tests mean: a refactor that moves assertions between two contract files is
fine, and one that drops them from the set is not — which is exactly the move a person,
not an agent, should make.
"""

from __future__ import annotations

import fnmatch
import re

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")
#: A line that defines a test or asserts something, in the languages rig meets most.
_TEST_LINE = re.compile(
    r"^\s*(?:async\s+)?def\s+test_|^\s*(?:it|test|describe)\s*\(|^\s*@Test\b|^\s*fun\s+`|"
    r"\bassert\w*\s*[(\s]|\bexpect\s*\(|\bshould\w*\s*[(\s]|\bverify\s*\(")
#: A marker that turns a test off without removing it.
_SKIP_LINE = re.compile(
    r"pytest\.mark\.(?:skip|xfail)|pytest\.skip\s*\(|@unittest\.skip|"
    r"\b(?:it|test|describe)\.(?:skip|todo)\s*\(|\bx(?:it|test|describe)\s*\(|"
    r"@Disabled\b|@Ignore\b|\bt\.Skip\s*\(")


def validate(section: object, where: str) -> dict[str, list[str]]:
    """A layer's `contract_tests` section, or ValueError naming what is wrong."""
    if not isinstance(section, dict) or set(section) - {"paths"}:
        raise ValueError(f"{where} must be a mapping with only 'paths'")
    paths = section.get("paths", [])
    if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths):
        raise ValueError(f"{where}.paths must be a list of non-empty strings")
    for glob in paths:
        if glob.startswith("/") or ".." in glob.split("/"):
            raise ValueError(f"{where}.paths: '{glob[:80]}' must be relative to the repository")
    return {"paths": list(paths)}


def fold(current: dict[str, list[str]], section: dict[str, list[str]]) -> dict[str, list[str]]:
    """`current` with `section` added. Only ever grows."""
    return {"paths": sorted({*current.get("paths", []), *section.get("paths", [])})}


def declared(decl: dict[str, list[str]] | None) -> bool:
    return bool(decl and decl.get("paths"))


def _marked(rel: str, decl: dict[str, list[str]]) -> bool:
    return any(fnmatch.fnmatchcase(rel, glob) for glob in decl.get("paths", []))


def scan(diff_text: str, decl: dict[str, list[str]]) -> list[dict]:
    """Findings over a `git diff --unified=0` of the change, for the marked files only."""
    files: dict[str, dict] = {}
    old = new = None
    lineno = 0
    in_header = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            in_header, old, new = True, None, None
            continue
        if in_header and line.startswith("--- "):
            old = line[6:] if line.startswith("--- a/") else None
            continue
        if in_header and line.startswith("+++ "):
            new = line[6:] if line.startswith("+++ b/") else None
            path = new or old
            if path and _marked(path, decl):
                files.setdefault(path, {"deleted": new is None, "removed": 0, "added": 0,
                                        "skips": []})
            continue
        m = _HUNK_RE.match(line)
        if m:
            in_header = False
            lineno = int(m.group(1))
            continue
        if in_header:
            continue
        path = new or old
        entry = files.get(path) if path else None
        if line.startswith("-") and entry is not None:
            entry["removed"] += bool(_TEST_LINE.search(line[1:]))
        elif line.startswith("+"):
            if entry is not None:
                entry["added"] += bool(_TEST_LINE.search(line[1:]))
                if _SKIP_LINE.search(line[1:]):
                    entry["skips"].append(lineno)
            lineno += 1
    findings: list[dict] = []
    for path in sorted(files):
        f = files[path]
        if f["deleted"]:
            findings.append({"path": path, "line": None, "kind": "deleted",
                             "detail": "a contract test file is removed"})
            continue
        if f["removed"] > f["added"]:
            findings.append({"path": path, "line": None, "kind": "weakened",
                             "detail": f"{f['removed']} test/assert lines removed, "
                                       f"{f['added']} added"})
        findings += [{"path": path, "line": n, "kind": "skipped",
                      "detail": "a skip or disable marker is added"} for n in f["skips"]]
    return findings
