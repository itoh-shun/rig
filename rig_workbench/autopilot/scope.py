"""Which changes may land without a person, decided from the paths a change touches.

Two lists. **Protected** paths never land unattended in any scope: they are the things that
decide what lands (rig's own state and policy, CI, hooks, agent instructions) or that cannot
be taken back by a revert (database migrations, infrastructure). A loop that could edit those
could widen its own permission. **Safe** paths are documentation and tests, for `scope: safe`.

A path is judged by its name only. Moving a protected file counts as touching it, because the
caller lists both ends of a rename.
"""

from __future__ import annotations

import fnmatch

PROTECTED = (
    ".rig/*", "*/.rig/*", ".github/*", ".gitlab-ci.yml", ".circleci/*", ".githooks/*", ".husky/*",
    ".claude/*", "*/.claude/*", ".codex/*", ".cursor/*", "CLAUDE.md", "*/CLAUDE.md", "AGENTS.md",
    "*/AGENTS.md", ".gitattributes", "*/.gitattributes", ".gitmodules", "CODEOWNERS", "*/CODEOWNERS",
    "*/migrations/*", "migrations/*", "*/migration/*", "migration/*", "schema/*", "*/schema/*.sql",
    "*.tf", "*.tfvars", "terraform/*", "*/terraform/*",
    ".env", ".env.*", "*/.env", "*/.env.*", "*.pem", "*.key",
)

SAFE = (
    "docs/*", "*.md", "*.rst", "*.txt", "tests/*", "*/tests/*", "*/__tests__/*", "*/src/test/*",
    "test_*.py", "*/test_*.py", "*_test.py", "*_test.go", "*.test.ts", "*.test.tsx", "*.test.js",
    "*.spec.ts", "*.spec.tsx", "*.spec.js",
)
#: Named like text, read by a build.
NOT_SAFE = ("requirements*.txt", "*/requirements*.txt", "CMakeLists.txt", "*/CMakeLists.txt",
            "constraints*.txt", "*/constraints*.txt", "*conftest.py")


def _any(path: str, patterns: tuple[str, ...]) -> bool:
    lowered = path.lower()
    return any(fnmatch.fnmatchcase(lowered, p.lower()) for p in patterns)


def protected_paths(paths: list[str], extra: tuple[str, ...] = ()) -> list[str]:
    return [p for p in paths if _any(p, PROTECTED + extra)]


def unsafe_paths(paths: list[str]) -> list[str]:
    return [p for p in paths if _any(p, NOT_SAFE) or not _any(p, SAFE)]


def refusal(paths: list[str], scope: str, extra: tuple[str, ...] = ()) -> str:
    """Why these paths need a person, or an empty string."""
    if not paths:
        return "the change touches no file, so there is nothing to land"
    hit = protected_paths(paths, extra)
    if hit:
        return f"touches protected paths: {_some(hit)}"
    if scope == "safe":
        hit = unsafe_paths(paths)
        if hit:
            return f"touches more than documentation and tests: {_some(hit)}"
    return ""


def _some(paths: list[str], limit: int = 5) -> str:
    more = f" and {len(paths) - limit} more" if len(paths) > limit else ""
    return ", ".join(paths[:limit]) + more
