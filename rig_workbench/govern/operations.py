"""How hard an operation is to undo, as a policy declares it (frontier-engineering brief, stage 4).

Principle 8 asks that people stop approving every step and approve only what cannot be
undone. Before rig moves a single approval, it has to be able to say which operation falls
where, and a team has to be able to say so differently. This module holds the three tiers,
rig's defaults, and the rule a policy layer follows when it changes them:

    reversible        a push to a work branch, a draft pull request, a local test run
    hard-to-reverse   a merge to the default branch, a release tag, a shared migration
    irreversible      a production deploy, a change to production data, sending outside

A layer may only move an operation **up** — towards irreversible — never down, the same
monotonic tightening every other policy key follows. An operation nobody classified is
treated as irreversible: guessing "reversible" about something unknown is the one mistake
this table exists to prevent.

Nothing here stops anything. Stage 4 declares and records; stage 5 is where a tier starts
deciding what must happen before the operation runs. `would_require` says what the brief's
introductory stage asks for each tier, so a person can read what *will* be enforced.
"""

from __future__ import annotations

import re

SCHEMA = "rig.operation-classification/v1"

REVERSIBLE = "reversible"
HARD_TO_REVERSE = "hard-to-reverse"
IRREVERSIBLE = "irreversible"
TIERS = (REVERSIBLE, HARD_TO_REVERSE, IRREVERSIBLE)
_RANK = {tier: i for i, tier in enumerate(TIERS)}

DEFAULT_TIERS: dict[str, str] = {
    "push_work_branch": REVERSIBLE,
    "open_draft_pr": REVERSIBLE,
    "run_local_tests": REVERSIBLE,
    # A branch that gathers finished work and ships nothing by itself. What leaves it for the
    # default branch is `merge_default_branch`, which keeps its tier.
    "merge_integration_branch": REVERSIBLE,
    "merge_default_branch": HARD_TO_REVERSE,
    "create_release_tag": HARD_TO_REVERSE,
    "apply_shared_migration": HARD_TO_REVERSE,
    "deploy_production": IRREVERSIBLE,
    "change_production_data": IRREVERSIBLE,
    "send_external": IRREVERSIBLE,
    "use_production_credentials": IRREVERSIBLE,
}

#: What the brief's introductory stage (pillar C) puts in front of each tier.
WOULD_REQUIRE: dict[str, list[str]] = {
    REVERSIBLE: [],
    HARD_TO_REVERSE: ["rig contract: acceptable", "a person approves"],
    IRREVERSIBLE: ["rig contract: acceptable", "a person approves",
                   "a govern approval, chained into the audit ledger"],
}

KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def validate(section: object, where: str) -> dict[str, str]:
    """A layer's `operations` mapping, or ValueError naming what is wrong with it."""
    if not isinstance(section, dict):
        raise ValueError(f"{where} must be a mapping of operation -> tier")
    for kind, tier in section.items():
        if not isinstance(kind, str) or not KIND_RE.match(kind):
            raise ValueError(f"{where}: '{kind}' is not an operation slug (^[a-z][a-z0-9_]*$)")
        if tier not in TIERS:
            raise ValueError(f"{where}['{kind}']: tier must be one of {', '.join(TIERS)} "
                             f"(got {tier!r})")
    return dict(section)


def fold(current: dict[str, str], section: dict[str, str], where: str) -> dict[str, str]:
    """`current` with `section` applied, or ValueError if it moves anything down."""
    merged = dict(current)
    for kind, tier in section.items():
        before = merged.get(kind, DEFAULT_TIERS.get(kind))
        if before is not None and _RANK[tier] < _RANK[before]:
            raise ValueError(
                f"{where}['{kind}']: {tier} is below {before}, which the upstream layer or "
                "rig's default already holds. A layer may only move an operation towards "
                "irreversible")
        merged[kind] = tier
    return merged


def classify(kind: str, declared: dict[str, str] | None = None,
             origin: dict[str, str] | None = None) -> dict:
    """The tier of one operation, and where that answer came from."""
    declared = declared or {}
    if kind in declared:
        tier, source = declared[kind], f"policy ({(origin or {}).get(kind, 'a layer')})"
    elif kind in DEFAULT_TIERS:
        tier, source = DEFAULT_TIERS[kind], "rig default"
    else:
        tier, source = IRREVERSIBLE, "unclassified — treated as irreversible"
    return {
        "schema": SCHEMA,
        "operation": kind,
        "tier": tier,
        "source": source,
        "would_require": WOULD_REQUIRE[tier],
        "enforced": False,
    }
