"""validation manifest: manifest value-key checks over `.claude/rig.md` (#341).

Manifest keys are silently swallowed at RESOLVE/COMPOSE time when malformed
(a `default_backend: "manul"` typo falls back to `manual` without a peep),
so this check catches the mechanically-determinable subset before a run:
type/enum/ordering violations, never tier resolution or path existence.

See facets/instructions/validate.md §2 for the canonical spec, which this now
implements in full:

    FAIL  default_backend, default_budget, default_orchestrate,
          worktree.enabled, size_thresholds     type / enum / ordering
    FAIL  default_max_retries                   integer ≥1
    FAIL  default_recipe, default_personas[]    tier resolution (#372)
    WARN  knowledge.context_file / adr_dir /
          design_docs[]                         path existence (#363)

The severity split is the spec's, and it tracks consequence. A malformed
enum or an unresolvable recipe name means the run silently does something
other than what the manifest asked for, so it fails. A missing knowledge path
means the run proceeds with less context than intended — worth saying out
loud, not worth blocking on.
"""

import pathlib
import re
from typing import Protocol, runtime_checkable

from .config import ROOT
from .rig_surfaces import ASSET_RESOLVER
from .state import _emit, parse_frontmatter


@runtime_checkable
class AssetResolver(Protocol):
    """Whether a recipe or persona name resolves in any tier, by the rule COMPOSE uses.

    This check exists because both names fall back silently at run time: an unresolvable
    `default_recipe` drops RESOLVE into interactive mode and an unresolvable persona is
    dropped from the review fan-out, neither of them saying anything. Catching that means
    asking the tier search COMPOSE itself performs — project → user → shipped, with pack
    validation in front of it — and a second search here would answer differently from the
    one that actually runs, which is the only way this check can be worse than useless.

    Stated as what this module needs rather than imported, because `packs.resolver` is not
    one of the three allowances `tests/test_layering_contract.py` grants. The import stayed
    inside the function body before, which looks like a fix and is not: the edge was there,
    it was just invisible to anything reading the module's imports.
    """

    def __call__(self, kind: str, name: str, *, project: pathlib.Path) -> bool:
        ...


# Generic size-aware defaults (§4.1) substituted for unset size_thresholds
# subkeys before the ordering check, so a partial override is still validated
# against its real effective values.
_SIZE_DEFAULTS = {"S_max": 100, "M_max": 200, "L_max": 400}


#: `response_language` values. Mirrors `rig_workbench.response_language.is_valid_setting`,
#: which this pillar may not import (tests/test_layering_contract.py); the two are held
#: equal by tests/test_response_language.py over a shared table of values.
_RESPONSE_LANGUAGE_OFF = {"", "off", "none", "auto", "false", "0"}
_RESPONSE_LANGUAGE_ALIASES = {"jp", "japanese", "日本語", "english", "英語"}
_RESPONSE_LANGUAGE_CODE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8}){0,3}$")
_RESPONSE_LANGUAGE_MAX_LEN = 35


def is_valid_response_language(value: object) -> bool:
    if value is False:  # YAML reads an unquoted `off` as False
        return True
    if not isinstance(value, str):
        return False
    key = value.strip().lower()
    return (key in _RESPONSE_LANGUAGE_OFF or key in _RESPONSE_LANGUAGE_ALIASES
            or (len(key) <= _RESPONSE_LANGUAGE_MAX_LEN
                and bool(_RESPONSE_LANGUAGE_CODE.match(key))))


def _bool_violation(value: object, key: str) -> str | None:
    if isinstance(value, bool):
        return None
    return f"manifest: {key} が不正値です（{value!r}）。有効値: true | false"


def _size_thresholds_violation(value: dict) -> str | None:
    effective: dict[str, object] = dict(_SIZE_DEFAULTS)
    is_default = {"S_max": True, "M_max": True, "L_max": True}
    for key in ("S_max", "M_max", "L_max"):
        if key in value:
            effective[key] = value[key]
            is_default[key] = False

    for key in ("S_max", "M_max", "L_max"):
        raw = effective[key]
        if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
            return f"manifest size_thresholds: {key} は正の整数である必要があります（実際: {raw!r}）"

    if effective["S_max"] < effective["M_max"] < effective["L_max"]:
        return None

    def fmt(key: str) -> str:
        suffix = "(既定)" if is_default[key] else ""
        return f"{key}={effective[key]}{suffix}"

    return (
        "manifest size_thresholds: "
        f"{fmt('S_max')} < {fmt('M_max')} < {fmt('L_max')} を満たしません — "
        "size-aware 判定が機能しません。"
        f"実効値: {fmt('S_max')} / {fmt('M_max')} / {fmt('L_max')}"
    )


def _max_retries_violation(value: object) -> str | None:
    # bool is an int subclass in Python; `default_max_retries: true` is a typo,
    # not the number 1.
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return f"manifest: default_max_retries が不正値です（{value!r}）。有効値: 1以上の整数"
    return None


def _resolve(kind: str, name: str, project: pathlib.Path, *,
             resolver: AssetResolver = ASSET_RESOLVER) -> bool:
    """Ask the resolver COMPOSE uses whether a name resolves in any tier.

    The lazy import this used to open with now sits in `rig_surfaces._resolve_asset`,
    together with the reason it is lazy and the `ImportError` answer. So does the catch-all
    that used to be here, narrowed on the way: this answered `True` — "resolves fine" — to
    every exception there was, and measured, exactly one of them means that. A malformed
    installed pack is `check_packs_catalog`'s finding and naming it here would point at the
    wrong file, so the adapter keeps that case as `except PackError`, where the name of
    another pillar's exception is allowed to be spoken.

    Everything else was a failure reported as success, and the reproduction is in
    `tests/test_validation_forwarded_ports.py`: with `OsEnv` disarmed for a whole run,
    `packs`' own `Env` default raised, this swallowed it, and two selftest scenarios went
    quietly from FAIL to no-FAIL with the trap that should have fired saying nothing. So
    there is no `except` left here at all — a resolver that cannot answer surfaces as the
    `check_manifest` FAIL `cli.py` already wraps every check in.
    """
    return resolver(kind, name, project=project)


def _tier_violations(fm: dict, project: pathlib.Path, *,
                     resolver: AssetResolver = ASSET_RESOLVER) -> tuple[list[str], int]:
    """default_recipe / default_personas[] — resolvable in some tier? (#372)

    Both fall back silently at run time: an unresolvable `default_recipe` drops
    RESOLVE into interactive mode, and an unresolvable persona is dropped from
    the review fan-out. Neither says anything, so the typo survives.
    """
    violations: list[str] = []
    checked = 0

    recipe = fm.get("default_recipe")
    if isinstance(recipe, str) and recipe and recipe != "interactive":
        checked += 1
        if not _resolve("recipe", recipe, project, resolver=resolver):
            violations.append(
                f"manifest: default_recipe {recipe!r} はどの tier にも見つかりません"
                "（project → user → shipped）。RESOLVE が黙って interactive にフォールバックします"
            )

    personas = fm.get("default_personas")
    if isinstance(personas, list):
        for entry in personas:
            if not isinstance(entry, str) or not entry:
                continue
            checked += 1
            if not (_resolve("persona", entry, project, resolver=resolver)
                    or _resolve("agent", entry, project, resolver=resolver)):
                violations.append(
                    f"manifest: default_personas[] の {entry!r} は persona facet にも agents/ にも"
                    "見つかりません。COMPOSE が黙ってこの reviewer を落とします"
                )
    return violations, checked


def _knowledge_warnings(fm: dict, project: pathlib.Path) -> tuple[list[str], int]:
    """knowledge.* — do the declared paths exist? (#363, spec'd in #14)

    WARN rather than FAIL: a missing knowledge path costs the run context, not
    correctness. The run still completes, which is exactly why nobody notices.
    """
    knowledge = fm.get("knowledge")
    if not isinstance(knowledge, dict):
        return [], 0

    warnings: list[str] = []
    checked = 0

    context_file = knowledge.get("context_file")
    if isinstance(context_file, str) and context_file:
        checked += 1
        if not (project / context_file).is_file():
            warnings.append(
                f"manifest: knowledge.context_file が見つかりません（{context_file!r}）。"
                "ドメイン知識注入が無効化されます"
            )

    adr_dir = knowledge.get("adr_dir")
    if isinstance(adr_dir, str) and adr_dir:
        checked += 1
        if not (project / adr_dir).is_dir():
            warnings.append(
                f"manifest: knowledge.adr_dir が見つかりません（{adr_dir!r}）。"
                "ADR の注入が無効化されます"
            )

    design_docs = knowledge.get("design_docs")
    if isinstance(design_docs, list):
        for entry in design_docs:
            if not isinstance(entry, str) or not entry:
                continue
            checked += 1
            if not (project / entry).is_file():
                warnings.append(
                    f"manifest: knowledge.design_docs[] の {entry!r} が見つかりません。"
                    "この設計文書は注入されません"
                )
    return warnings, checked


def check_manifest(manifest_path: pathlib.Path | None = None, *,
                   resolver: AssetResolver = ASSET_RESOLVER) -> None:
    path = manifest_path if manifest_path is not None else ROOT / ".claude" / "rig.md"
    if not path.exists():
        return  # manifest is optional (§4.1) — no PASS/WARN/FAIL when absent

    fm, _ = parse_frontmatter(path)
    if fm is None:
        _emit("FAIL", f"manifest {path} — frontmatter did not parse as YAML")
        return
    if not isinstance(fm, dict):
        return

    violations: list[str] = []
    checked = 0

    if "default_backend" in fm:
        checked += 1
        value = fm["default_backend"]
        if value not in ("manual", "workflow"):
            violations.append(
                f"manifest: default_backend が不正値です（{value!r}）。有効値: manual | workflow"
            )

    if "default_budget" in fm:
        checked += 1
        value = fm["default_budget"]
        if value not in ("low", "mid"):
            violations.append(
                f"manifest: default_budget が不正値です（{value!r}）。有効値: low | mid"
            )

    if "response_language" in fm:
        checked += 1
        value = fm["response_language"]
        if not is_valid_response_language(value):
            violations.append(
                f"manifest: response_language が不正値です（{value!r}）。"
                "有効値: ja | en | off、または ISO 639 の言語コード（例 ko, zh-tw）"
            )

    if "default_orchestrate" in fm:
        checked += 1
        violation = _bool_violation(fm["default_orchestrate"], "default_orchestrate")
        if violation:
            violations.append(violation)

    worktree = fm.get("worktree")
    if isinstance(worktree, dict) and "enabled" in worktree:
        checked += 1
        violation = _bool_violation(worktree["enabled"], "worktree.enabled")
        if violation:
            violations.append(violation)

    if isinstance(fm.get("size_thresholds"), dict):
        checked += 1
        violation = _size_thresholds_violation(fm["size_thresholds"])
        if violation:
            violations.append(violation)

    if "default_max_retries" in fm:
        checked += 1
        violation = _max_retries_violation(fm["default_max_retries"])
        if violation:
            violations.append(violation)

    # The manifest describes the project it sits in, so paths and tier lookups
    # resolve against its directory, not the checker's cwd.
    project = path.parent.parent if path.parent.name == ".claude" else path.parent
    tier_violations, tier_checked = _tier_violations(fm, project, resolver=resolver)
    violations.extend(tier_violations)
    checked += tier_checked

    warnings, knowledge_checked = _knowledge_warnings(fm, project)
    checked += knowledge_checked

    if not checked:
        return  # manifest present but none of the checkable keys are set

    for warning in warnings:
        _emit("WARN", warning)

    if violations:
        for violation in violations:
            _emit("FAIL", violation)
        return
    _emit("PASS", f"manifest: {checked} value key(s) checked — all valid ({path})")
