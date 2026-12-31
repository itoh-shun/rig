"""What a repository allows the autopilot to do: mode, landing branch, scope, limits, grants.

Everything here is a refusal waiting to happen. An unreadable file, an unknown key and an
unknown value all stop the run, because the alternative is guessing how much autonomy a
person meant.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import pathlib

from ..ports import Clock, FileStore, ProcessRunner

SCHEMA = "rig.autopilot-config/v1"

#: How far the loop goes without a person.
#:   manual      it only reports what it would pick
#:   supervised  it picks and runs; a person accepts
#:   auto        it also lands, one at a time
MODES = ("manual", "supervised", "auto")
#: What `auto` may land: everything that passes, or only documentation and tests.
SCOPES = ("all", "safe")
SCHEDULERS = ("fifo", "model")
SUPPLIES = ("none", "candidates")

#: Branches under this prefix gather finished work and ship nothing. Landing anywhere else is
#: `merge_default_branch`: a branch rig cannot recognise as an integration branch is treated
#: as the one that ships.
INTEGRATION_PREFIX = "rig/"
#: `rig/rig-<date>-...` is a task's own branch (`wb new`), never a place to land.
TASK_PREFIX = "rig/rig-"

OP_INTEGRATION = "merge_integration_branch"
OP_DEFAULT = "merge_default_branch"

INVOKER = "autopilot/v1"
GRANT_MAX_DAYS = 30


class ConfigError(ValueError):
    """The autopilot cannot tell what it is allowed to do, so it does nothing."""


@dataclasses.dataclass(frozen=True)
class Limits:
    max_sessions: int = 40              # provider sessions (a run is two: write, verify)
    max_minutes: int = 240
    max_landings: int = 20
    max_attempts: int = 2               # per item, before a person is asked
    max_consecutive_failures: int = 3   # across items, before the whole loop stops
    check_timeout_minutes: int = 60
    session_timeout_minutes: int = 60   # one provider session, before it counts as failed


@dataclasses.dataclass(frozen=True)
class Config:
    mode: str = "supervised"
    branch: str = "rig/auto"
    scope: str = "all"
    check: tuple[str, ...] = ()
    land_warnings: bool = False
    protected: tuple[str, ...] = ()
    #: The remote each landing is pushed to, or empty to keep landings in this clone.
    push: str = ""
    scheduler: str = "fifo"
    supply: str = "none"
    provider: str = "rig"
    verifier: str = ""
    provider_cmd: str = ""
    max_parallel: int = 3
    limits: Limits = dataclasses.field(default_factory=Limits)

    @property
    def operation(self) -> str:
        """Which entry of the operation table landing here is."""
        return OP_INTEGRATION if is_integration(self.branch) else OP_DEFAULT

    @property
    def judge(self) -> str:
        return self.verifier or self.provider


def is_integration(branch: str) -> bool:
    return (branch.startswith(INTEGRATION_PREFIX) and not branch.startswith(TASK_PREFIX)
            and len(branch) > len(INTEGRATION_PREFIX))


def state_dir(root: pathlib.Path) -> pathlib.Path:
    return root / ".rig" / "autopilot"


def config_path(root: pathlib.Path) -> pathlib.Path:
    return root / ".rig" / "autopilot.json"


def _choice(doc: dict, key: str, allowed: tuple[str, ...], default: str) -> str:
    value = doc.get(key, default)
    if value not in allowed:
        raise ConfigError(f"{key} must be one of {', '.join(allowed)} (got {value!r})")
    return value


def _text(doc: dict, key: str, default: str) -> str:
    value = doc.get(key, default)
    if not isinstance(value, str) or "\n" in value:
        raise ConfigError(f"{key} must be one line of text (got {value!r})")
    return value


def parse(doc: object) -> Config:
    """The declared configuration, or ConfigError naming the first thing wrong with it."""
    if not isinstance(doc, dict):
        raise ConfigError("the file must hold a JSON object")
    if doc.get("schema", SCHEMA) != SCHEMA:
        raise ConfigError(f"schema must be {SCHEMA}")
    known = {f.name for f in dataclasses.fields(Config)} | {"schema"}
    unknown = sorted(set(doc) - known)
    if unknown:
        raise ConfigError(f"unknown key: {', '.join(unknown)}")
    lists: dict[str, tuple[str, ...]] = {}
    for key in ("check", "protected"):
        value = doc.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise ConfigError(f"{key} must be a list of strings (check is one command, "
                              f"word by word: [\"yarn\", \"test\"])")
        lists[key] = tuple(value)
    warnings = doc.get("land_warnings", False)
    if not isinstance(warnings, bool):
        raise ConfigError("land_warnings must be true or false")
    raw = doc.get("limits", {})
    names = {f.name for f in dataclasses.fields(Limits)}
    if not isinstance(raw, dict) or set(raw) - names:
        raise ConfigError(f"limits must be an object using only: {', '.join(sorted(names))}")
    parallel = doc.get("max_parallel", 3)
    for key, value in [*raw.items(), ("max_parallel", parallel)]:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ConfigError(f"{key} must be a whole number of 1 or more; there is no "
                              f"'unlimited' (got {value!r})")
    cfg = Config(
        mode=_choice(doc, "mode", MODES, "supervised"), branch=_text(doc, "branch", "rig/auto"),
        scope=_choice(doc, "scope", SCOPES, "all"), check=lists["check"],
        land_warnings=warnings, protected=lists["protected"],
        push=_text(doc, "push", ""), scheduler=_choice(doc, "scheduler", SCHEDULERS, "fifo"),
        supply=_choice(doc, "supply", SUPPLIES, "none"),
        provider=_text(doc, "provider", "rig"), verifier=_text(doc, "verifier", ""),
        provider_cmd=_text(doc, "provider_cmd", ""), max_parallel=parallel,
        limits=Limits(**raw))
    if cfg.push.startswith("-"):
        raise ConfigError(f"push {cfg.push!r} is not the name of a remote")
    if not cfg.branch or cfg.branch.startswith(("-", TASK_PREFIX)):
        raise ConfigError(f"branch {cfg.branch!r} is not a place to land")
    if cfg.mode == "auto" and not cfg.check:
        raise ConfigError("mode auto needs `check`: the command that must pass on the joined "
                          "tree before anything lands. Without it nothing but a model's word "
                          "would stand between a run and the branch")
    return cfg


def load(root: pathlib.Path, files: FileStore) -> tuple[Config, str]:
    """The configuration and its exact text. The text is what the loop compares on every
    pass: a run that edits its own limits while it is running has to be noticed."""
    path = config_path(root)
    if not files.is_file(path):
        raise ConfigError(f"no {path.relative_to(root)} here. `rig-wb autopilot init` writes one")
    try:
        text = files.read_text(path)
        doc = json.loads(text)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path.relative_to(root)} cannot be read: {exc}") from exc
    return parse(doc), text


# ── standing grants: a person's approval, given ahead for a scope and a time ────────────────

def grants_path(root: pathlib.Path) -> pathlib.Path:
    return state_dir(root) / "grants.json"


def read_grants(root: pathlib.Path, files: FileStore) -> list[dict]:
    path = grants_path(root)
    if not files.is_file(path):
        return []
    try:
        rows = json.loads(files.read_text(path))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path.relative_to(root)} cannot be read: {exc}") from exc
    if not isinstance(rows, list):
        raise ConfigError(f"{path.relative_to(root)} must hold a list")
    return [r for r in rows if isinstance(r, dict)]


def make_grant(operation: str, branch: str, scope: str, days: int, by: str, clock: Clock) -> dict:
    if operation != OP_DEFAULT:
        raise ConfigError(f"only {OP_DEFAULT} takes a grant; {operation} needs none")
    if scope not in SCOPES:
        raise ConfigError(f"scope must be one of {', '.join(SCOPES)}")
    if not 1 <= days <= GRANT_MAX_DAYS:
        raise ConfigError(f"a grant runs for 1 to {GRANT_MAX_DAYS} days")
    now = clock.now()
    return {"operation": operation, "branch": branch, "scope": scope, "by": by,
            "at": clock.stamp(now), "until": clock.stamp(now + datetime.timedelta(days=days)),
            "revoked": False}


def valid_grant(rows: list[dict], cfg: Config, clock: Clock) -> dict | None:
    """The grant that covers this configuration now, or None.

    A `safe` grant does not cover `all`. A time that cannot be read is a time that has passed.
    """
    for row in rows:
        if (row.get("operation") != cfg.operation or row.get("branch") != cfg.branch
                or row.get("revoked") is not False):
            continue
        if row.get("scope") != "all" and row.get("scope") != cfg.scope:
            continue
        try:
            until = datetime.datetime.fromisoformat(str(row.get("until")))
            if until > clock.now():
                return row
        except (ValueError, TypeError):
            continue
    return None


# ── small git questions the rest of the package shares ──────────────────────────────────────

def git(proc: ProcessRunner, cwd: pathlib.Path, *args: str) -> tuple[int, str, str]:
    done = proc.run(["git", *args], cwd=cwd)
    return done.returncode, done.stdout, done.stderr


def default_branch(proc: ProcessRunner, root: pathlib.Path, remote: str = "origin") -> str:
    """The branch the remote calls its default, or an empty string when this clone does not know."""
    rc, out, _ = git(proc, root, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD")
    return out.strip().removeprefix(f"{remote}/") if rc == 0 else ""


def git_out(proc: ProcessRunner, cwd: pathlib.Path, *args: str) -> str:
    """The answer, or RuntimeError. Never an empty string standing in for a failure."""
    rc, out, err = git(proc, cwd, *args)
    if rc != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: {(err or out).strip()[:300]}")
    return out.strip()
