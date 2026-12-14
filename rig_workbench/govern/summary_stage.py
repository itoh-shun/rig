"""Which stage of human summary a change gets, as a policy declares it (brief, stage 7).

    "summary_stage": {"default": "intro", "paths": {"rig_workbench/registry/**": "mature"}}

`intro` shows a person the whole diff and every reviewer's text; `mature` only the points
a person must judge (`workbench.human_summary`). `intro` is the stricter stage: a layer may
always move something to `intro`, and may move something to `mature` only where no
upstream layer holds `intro`. A change touching any file whose stage is `intro` is
summarised as `intro`.
"""

from __future__ import annotations

import fnmatch

INTRO, MATURE = "intro", "mature"
STAGES = (INTRO, MATURE)
_STRICT = {MATURE: 0, INTRO: 1}


def validate(section: object, where: str) -> dict:
    """A layer's `summary_stage` section, or ValueError naming what is wrong."""
    if not isinstance(section, dict) or set(section) - {"default", "paths"}:
        raise ValueError(f"{where} must be a mapping with 'default' and/or 'paths'")
    default = section.get("default")
    if default is not None and default not in STAGES:
        raise ValueError(f"{where}.default must be one of {', '.join(STAGES)}")
    paths = section.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError(f"{where}.paths must be a mapping of glob -> stage")
    for glob, stage in paths.items():
        if not isinstance(glob, str) or not glob or glob.startswith("/") or ".." in glob.split("/"):
            raise ValueError(f"{where}.paths: '{str(glob)[:80]}' must be a relative glob")
        if stage not in STAGES:
            raise ValueError(f"{where}.paths['{glob}'] must be one of {', '.join(STAGES)}")
    return {"default": default, "paths": dict(paths)}


def fold(current: dict, section: dict, where: str) -> dict:
    """`current` with `section` applied, or ValueError if it relaxes an upstream `intro`."""
    merged = {"default": current.get("default"), "paths": dict(current.get("paths", {}))}

    def apply(before: str | None, after: str, what: str) -> str:
        if before == INTRO and after == MATURE:
            raise ValueError(f"{where}{what}: an upstream layer holds '{INTRO}'; a layer may "
                             f"not relax it to '{MATURE}'")
        return after

    if section.get("default"):
        merged["default"] = apply(merged["default"], section["default"], ".default")
    for glob, stage in section.get("paths", {}).items():
        merged["paths"][glob] = apply(merged["paths"].get(glob), stage, f".paths['{glob}']")
    return merged


def stage_for(paths: list[str], decl: dict | None) -> str:
    """The stage a change is summarised at: the strictest stage of any file it touches."""
    decl = decl or {}
    default = decl.get("default") or INTRO
    globs = decl.get("paths", {})
    if not paths:
        return default
    stages = []
    for rel in paths:
        hits = [stage for glob, stage in globs.items() if fnmatch.fnmatchcase(rel, glob)]
        stages.append(max(hits, key=_STRICT.__getitem__) if hits else default)
    return max(stages, key=_STRICT.__getitem__)
