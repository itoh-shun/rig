"""Where a change reaches for production credentials (frontier-engineering brief, stage 5).

Principle 8 puts the use of production credentials among the operations that cannot be
undone (`operations.DEFAULT_TIERS['use_production_credentials']`). An agent never holds
those credentials, so the boundary worth checking is the change itself: a diff that starts
naming a production secret, or touches a file where production configuration lives, is a
change that would reach production the moment it runs.

rig cannot know what a team calls its production secrets, so the policy declares it:

    "production_credentials": {
        "names": ["PROD_DATABASE_URL", "PAYMENTS_LIVE_KEY"],
        "paths": ["config/production/**", "*.prod.env"]
    }

`names` are identifiers matched as whole words in the added lines; `paths` are globs
matched against the changed files. Layers combine by union: a layer can add a name or a
path, never remove one an upstream layer declared — the same monotonic tightening every
other policy key follows.

Nothing here reads a credential's value. A finding names the identifier or the path, so a
report about a leak never becomes one.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,127}$")
_KEYS = ("names", "paths")


def validate(section: object, where: str) -> dict[str, list[str]]:
    """A layer's `production_credentials` section, or ValueError naming what is wrong."""
    if not isinstance(section, dict):
        raise ValueError(f"{where} must be a mapping with 'names' and/or 'paths'")
    for key in section:
        if key not in _KEYS:
            raise ValueError(f"{where}: unknown key '{key}' (allowed: {', '.join(_KEYS)})")
    out: dict[str, list[str]] = {}
    for key in _KEYS:
        values = section.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise ValueError(f"{where}.{key} must be a list of non-empty strings")
        out[key] = list(values)
    for name in out["names"]:
        if not NAME_RE.match(name):
            raise ValueError(f"{where}.names: '{name[:80]}' is not an identifier")
    for glob in out["paths"]:
        if glob.startswith("/") or ".." in glob.split("/"):
            raise ValueError(f"{where}.paths: '{glob[:80]}' must be relative to the repository")
    return out


def fold(current: dict[str, list[str]], section: dict[str, list[str]]) -> dict[str, list[str]]:
    """`current` with `section` added. Only ever grows."""
    return {key: sorted({*current.get(key, []), *section.get(key, [])}) for key in _KEYS}


def declared(decl: dict[str, list[str]] | None) -> bool:
    return bool(decl and (decl.get("names") or decl.get("paths")))


def scan(added: Iterable[tuple[str, int, str]], changed_paths: Iterable[str],
         decl: dict[str, list[str]]) -> list[dict]:
    """Findings for every added line naming a declared credential and every changed file
    under a declared path. Each finding carries the identifier or the glob, never a value."""
    names = decl.get("names", [])
    pattern = (re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(map(re.escape, names))
                          + r")(?![A-Za-z0-9_])") if names else None)
    findings: list[dict] = []
    if pattern:
        for rel, lineno, text in added:
            for name in sorted({m.group(1) for m in pattern.finditer(text)}):
                findings.append({"path": rel, "line": lineno, "kind": "name", "match": name})
    for rel in sorted(set(changed_paths)):
        for glob in decl.get("paths", []):
            if fnmatch.fnmatchcase(rel, glob):
                findings.append({"path": rel, "line": None, "kind": "path", "match": glob})
                break
    return findings
