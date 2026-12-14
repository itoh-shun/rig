"""Production outcome feedback loop: record-commit / record-outcome / trace-commit (#289, #300).

`accept` lands a staged diff, so this package never sees the final commit SHA a human
creates. record-commit links task_id -> sha explicitly. record-outcome logs what actually
happened in production (ok/incident) — the real-world counterpart to drill's synthetic
detection rate. trace-commit reverse-looks-up a sha to its task, shows the original gate
prediction plus any recorded outcome, and drafts a revert plan (command + PR title/body)
when the outcome is "incident" — it doesn't create the PR or run the revert itself, that
stays a human/GH-tool step.

Frontier-engineering brief, stage 9: the judgement runs on after the merge. Each outcome is
also appended to `observations.jsonl`, with where it was observed (`--source`: a person, CI,
a post-deploy check, monitoring) and a link back to it, so a task carries the history of
what happened to it and not only the last word. A CI job after the merge knows a commit,
not a task id, so `--commit` finds the task by its linked commit or its imported head. A
regression fix is an ordinary change that went through `import` -> `contract` like any
other; `--fixed-by` ties it to the task it repairs, in both records.
"""

import argparse
import json

from ..ports.local import LOCAL_FILES

from .state import (die, gate_status, git, invocation_root, load_json, load_task,
                    now_iso, repo_root, resolve_task_id, runs_dir, save_json, save_task)


def cmd_record_commit(args: argparse.Namespace) -> None:
    root = repo_root()
    task_id = resolve_task_id(root, args.task_id)
    d, task = load_task(root, task_id)
    # The commit just made lives in the working tree the operator is standing in — which,
    # for a task, is its own worktree and not the checkout rig keeps state in (#471).
    sha = args.sha or git(["rev-parse", "HEAD"], cwd=invocation_root()).stdout.strip()
    task["commit_sha"] = sha
    save_task(d, task)
    print(f"Linked {task_id} to commit {sha[:12]}.")


def _imported_head(task: dict) -> str:
    imported = task.get("import")
    return (imported.get("head_commit") or "") if isinstance(imported, dict) else ""


def _task_for_commit(root, sha: str) -> str:
    """The task whose linked commit or imported head is `sha` (a prefix either way)."""
    base = runs_dir(root)
    found = []
    for p in sorted(base.iterdir()) if base.is_dir() else []:
        t = load_json(p / "task.json") if (p / "task.json").exists() else {}
        for recorded in (t.get("commit_sha"), _imported_head(t)):
            if recorded and (recorded.startswith(sha) or sha.startswith(recorded)):
                found.append(t["task_id"])
                break
    if not found:
        die(f"No task is linked to commit {sha} (link one with `workbench.py record-commit "
            f"<task_id> {sha}`, or import the change so its head is recorded)")
    if len(found) > 1:
        die(f"commit {sha} matches {len(found)} tasks ({', '.join(found)}); name the task")
    return found[0]


def cmd_record_outcome(args: argparse.Namespace) -> None:
    root = repo_root()
    commit = getattr(args, "commit", None)
    task_id = resolve_task_id(root, args.task_id) if args.task_id or not commit \
        else _task_for_commit(root, commit)
    d, _task = load_task(root, task_id)
    fixed_by = getattr(args, "fixed_by", None)
    if fixed_by:
        fix_d, fix_task = load_task(root, resolve_task_id(root, fixed_by))
        if fix_task["task_id"] == task_id:
            die("--fixed-by names the task itself; a fix is a separate change")
    outcome = {
        "task_id": task_id,
        "status": args.status,
        "note": args.note or "",
        "source": getattr(args, "source", None) or "person",
        "url": getattr(args, "url", None) or "",
        "commit": commit or "",
        "fixed_by": fixed_by or "",
        "recorded_at": now_iso(),
    }
    save_json(d / "outcome.json", outcome)
    LOCAL_FILES.append_line(d / "observations.jsonl", json.dumps(outcome, ensure_ascii=False))
    if fixed_by:
        fixes = sorted({*fix_task.get("fixes", []), task_id})
        fix_task["fixes"] = fixes
        save_task(fix_d, fix_task)
    message = (f"Recorded production outcome for {task_id}: {args.status}"
               + (f" ({args.note})" if args.note else "")
               + (f" [observed by {outcome['source']}]" if outcome["source"] != "person" else "")
               + (f"; fixed by {fixed_by}" if fixed_by else ""))
    if args.status == "incident" and not fixed_by:
        message += ("\n\nNext step: `workbench.py trace-commit <sha>` to re-check this task's gate "
                    "verdict and, if needed, draft a `git revert` plan. A fix goes through "
                    "`import` -> `contract` like any change; link it with "
                    "`record-outcome --fixed-by <task>`.")
    print(message)


def cmd_trace_commit(args: argparse.Namespace) -> None:
    root = repo_root()
    base = runs_dir(root)
    if not base.is_dir():
        die("`.rig/runs/` doesn't exist (no run history)")
    sha = args.sha
    matches = []
    for p in base.iterdir():
        tj = p / "task.json"
        if not tj.exists():
            continue
        t = load_json(tj)
        for recorded_sha in (t.get("commit_sha") or "", _imported_head(t)):
            if recorded_sha and (recorded_sha.startswith(sha) or sha.startswith(recorded_sha)):
                matches.append(t)
                break
    if not matches:
        die(f"No task is linked to commit {sha} "
            f"(link one first with `workbench.py record-commit <task_id> {sha}`)")
    for t in matches:
        task_id = t["task_id"]
        d = base / task_id
        print(f"## rig trace-commit: {sha} -> {task_id}")
        acc = load_json(d / "acceptance.json", {"checks": []})
        gs = gate_status(acc) if acc.get("checks") else "-"
        print(f"Gate prediction (at accept time): {gs}")
        prov_path = d / "provenance.json"
        if prov_path.exists():
            print(f"Signed provenance: {prov_path.relative_to(root)} "
                  f"(verify with `workbench.py verify-provenance {task_id}`)")
        outcome_path = d / "outcome.json"
        if outcome_path.exists():
            outcome = load_json(outcome_path)
            print(f"Recorded outcome: {outcome['status']}"
                  + (f" ({outcome['note']})" if outcome.get("note") else "")
                  + f" @ {outcome['recorded_at']}")
            if outcome["status"] == "incident":
                print("\n⚠ The gate passed but a production incident was recorded. Treat this as "
                      "drill calibration material (what did this gate/reviewer miss?).")
                print("\nRevert plan draft:")
                print(f"  git revert {sha}")
                print(f"  # PR title: Revert \"{task_id}\" (production incident)")
                print(f"  # PR body: {task_id} caused a production incident and is being reverted. "
                      f"Details: {outcome.get('note') or '(no note recorded)'}")
        else:
            print("Recorded outcome: none (record one with `workbench.py record-outcome`)")
        obs_path = d / "observations.jsonl"
        rows = ([json.loads(line) for line in obs_path.read_text(encoding="utf-8").splitlines()
                 if line.strip()] if obs_path.exists() else [])
        history = ([f"Observations after merge: {len(rows)}"] if rows else []) + [
            f"  {o['recorded_at']} {o['status']} by {o.get('source', 'person')}"
            + (f" — {o['note']}" if o.get("note") else "")
            + (f" <{o['url']}>" if o.get("url") else "")
            + (f" (fixed by {o['fixed_by']})" if o.get("fixed_by") else "") for o in rows]
        if t.get("fixes"):
            history.append(f"This task fixes: {', '.join(t['fixes'])}")
        if history:
            print("\n".join(history))
