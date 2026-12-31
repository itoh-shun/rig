"""`rig-wb autopilot`: the shell around the loop."""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import shlex
import sys

from .. import exitcodes, gitroot
from ..govern.identity import current_actor
from ..orchestrate.batch_surface import LANDING_TASKS
from ..ports import Presenter
from ..ports.local import CONSOLE, LOCAL_FILES, OS_ENV, SUBPROCESS, SYSTEM_CLOCK
from . import config, loop, remote
from .config import Config, ConfigError, git
from .judge import judge_task
from .lane import OVERTAKEN, REFUSED, SENT, UNKNOWN, AsAutopilot, Lane
from .ledger import Ledger, LedgerError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rig-wb autopilot",
        description="Pick the next queued work, run it, and land it one at a time until there "
                    "is a reason to stop.")
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("init", help="write .rig/autopilot.json (refuses to replace one)")
    p.add_argument("--mode", choices=config.MODES, default="auto")
    p.add_argument("--scope", choices=config.SCOPES, default="all")
    p.add_argument("--branch", default="",
                   help="where finished work lands (default: the remote's default branch, which "
                        "needs a grant; rig/<name> gathers work without one)")
    p.add_argument("--push", default="", metavar="REMOTE", help="push every landing there")
    p.add_argument("--check", default="", help="the command that must pass before landing")
    p = sub.add_parser("run", help="run the loop")
    p.add_argument("--watch", action="store_true", help="wait for new work instead of ending")
    sub.add_parser("status", help="what is running, waiting and landed")
    p = sub.add_parser("stop", help="stop before the next step; running items finish")
    p.add_argument("reason", nargs="?", default="no reason given")
    p = sub.add_parser("resume", help="lift a stop")
    p.add_argument("--keep", action="store_true",
                   help="also close the item whose landing was cut short, instead of doing it again")
    p = sub.add_parser("grant", help="allow landing on a branch that ships, for a time")
    p.add_argument("--branch", required=True)
    p.add_argument("--scope", choices=config.SCOPES, required=True)
    p.add_argument("--days", type=int, required=True)
    sub.add_parser("revoke", help="end every grant now")
    p = sub.add_parser("revert", help="undo one landed item with a new commit, and stop")
    p.add_argument("item")
    p = sub.add_parser("queue", help="the shared queue on a git branch: add, list, cancel")
    p.add_argument("verb", choices=("add", "list", "cancel"))
    p.add_argument("text", nargs="?", help="the task, or the id to cancel")
    p.add_argument("--depends-on", action="append", default=[])
    p.add_argument("--type", default="feature")
    p.add_argument("--remote", default="origin")
    p = sub.add_parser("work", help="take one item from the shared queue, run it, deliver it")
    p.add_argument("--worker", required=True)
    p.add_argument("--lease-minutes", type=int, default=90)
    p.add_argument("--remote", default="origin")
    p = sub.add_parser("collect", help="land what workers delivered to the shared queue")
    p.add_argument("--remote", default="origin")
    return parser


def _lane(root: pathlib.Path, cfg: Config) -> Lane:
    lane = Lane(root, cfg, AsAutopilot(SUBPROCESS, OS_ENV), LOCAL_FILES, OS_ENV, SYSTEM_CLOCK)
    return dataclasses.replace(
        lane, judge=lambda task_id, where, base: judge_task(lane, cfg, task_id, where, base))


def _person_only(action: str) -> None:
    """Steps that hand out or restore authority. A process the autopilot started is refused.

    This stops a run from doing it by accident or by suggestion. It does not stop a process
    that hides who started it: rig cannot authenticate a person on the same machine.
    """
    if (OS_ENV.get("RIG_INVOKER") or "").startswith("autopilot"):
        raise ConfigError(f"`autopilot {action}` is a person's step, and this process was "
                          "started by the autopilot")


def main(argv: list[str] | None = None, out: Presenter = CONSOLE) -> None:
    args = build_parser().parse_args(argv)
    root = gitroot.main_worktree()
    if root is None:
        out.err("[ERROR] run this inside a git repository")
        sys.exit(exitcodes.ERROR)
    try:
        code = _dispatch(args, root, out)
    except (ConfigError, LedgerError, RuntimeError) as exc:
        out.err(f"[ERROR] {exc}")
        sys.exit(exitcodes.ERROR)
    sys.exit(code)


def _dispatch(args: argparse.Namespace, root: pathlib.Path, out: Presenter) -> int:
    action = args.action
    if action == "init":
        return _init(args, root, out)
    if action == "stop":
        _stop(root, args.reason)
        out.out("stopped: nothing new starts and nothing lands. Items already running finish.")
        return exitcodes.OK
    if action == "resume":
        _person_only(action)
        if args.keep:
            cfg, text = config.load(root, LOCAL_FILES)
            with loop.single(root):
                item, there = loop.Autopilot(_lane(root, cfg), text, out).keep(
                    lambda item, to: _withdraw(root, item, to))
            out.out(f"#{item} is closed: " + ("it landed" if there else "it will not be landed")
                    if item else "no landing on record was open")
        loop.stop_path(root).unlink(missing_ok=True)
        out.out("the stop is lifted. `rig-wb autopilot run` starts it again")
        return exitcodes.OK
    if action in ("grant", "revoke"):
        return _grants(args, root, out)
    if action == "queue":
        return _queue(args, root, out)
    cfg, text = config.load(root, LOCAL_FILES)
    lane = _lane(root, cfg)
    if action == "status":
        return _status(root, cfg, lane, out)
    with loop.single(root):
        if action == "revert":
            return _revert(args.item, root, lane, out)
        pilot = loop.Autopilot(lane, text, out)
        if action == "run":
            why = pilot.run(watch=args.watch)
            out.out(f"\nended: {why}\nlanded {pilot.landings}, sessions used {pilot.sessions} "
                    "(CLI providers report no price, so cost is counted in sessions)")
            clean = why in ("nothing left to run",) or why.startswith(("limit:", "manual:"))
            return exitcodes.OK if clean else exitcodes.REJECTED
        # Its pushes run this repository's hooks, so they are the autopilot's too.
        ledger = Ledger(root, lane.proc, SYSTEM_CLOCK, args.remote)
        if action == "work":
            problem = "" if cfg.mode != "manual" else "mode is manual"
            if LOCAL_FILES.is_file(loop.stop_path(root)):
                problem = "stopped by a person"
            if problem:
                raise ConfigError(problem)
            out.out(remote.work_once(lane, ledger, args.worker, args.lease_minutes, out))
            return exitcodes.OK
        if cfg.mode != "auto":
            raise ConfigError(f"mode is {cfg.mode}: only auto lands")
        # What workers deliver has to reach the branch they start from, so here a landing is
        # always pushed, whatever `push` says.
        cfg = dataclasses.replace(cfg, push=args.remote)
        lane = _lane(root, cfg)
        pilot = loop.Autopilot(lane, text, out)
        problem = pilot.may_not_land() or pilot.finish_interrupted()
        if not problem:
            remote.follow(lane, args.remote)
            problem = pilot.preflight()
        if problem:
            raise ConfigError(problem)
        if not remote.collect(lane, ledger, out, pilot):
            out.out("nothing was delivered")
        return exitcodes.OK


def _withdraw(root: pathlib.Path, item: str, to: str) -> None:
    """Take a delivery out of the shared queue on the remote its landing goes to."""
    if item.startswith("shared-") and to:
        Ledger(root, SUBPROCESS, SYSTEM_CLOCK, to).withdraw(item.removeprefix("shared-"))


def _stop(root: pathlib.Path, why: str) -> None:
    path = loop.stop_path(root)
    LOCAL_FILES.mkdir(path.parent)
    LOCAL_FILES.write_text(path, why + "\n")


def _init(args: argparse.Namespace, root: pathlib.Path, out: Presenter) -> int:
    _person_only("init")
    path = config.config_path(root)
    if LOCAL_FILES.is_file(path):
        raise ConfigError(f"{path.relative_to(root)} exists; edit it instead")
    branch = args.branch or config.default_branch(SUBPROCESS, root)
    if not branch:
        raise ConfigError("this clone does not know the remote's default branch; name one with "
                          "--branch")
    doc = {"schema": config.SCHEMA, "mode": args.mode, "branch": branch, "push": args.push,
           "scope": args.scope, "check": shlex.split(args.check),
           "limits": dataclasses.asdict(config.Limits())}
    cfg = config.parse(doc)
    LOCAL_FILES.mkdir(path.parent)
    LOCAL_FILES.write_text(path, json.dumps(doc, indent=2) + "\n")
    out.out(f"wrote {path.relative_to(root)}: mode {args.mode}, lands on {branch}")
    if cfg.mode == "auto" and cfg.operation == config.OP_DEFAULT:
        out.out(f"nothing lands on {branch} until a person allows it:\n  rig-wb autopilot grant "
                f"--branch {branch} --scope {cfg.scope} --days <1-{config.GRANT_MAX_DAYS}>")
    return exitcodes.OK


def _grants(args: argparse.Namespace, root: pathlib.Path, out: Presenter) -> int:
    path = config.grants_path(root)
    rows = config.read_grants(root, LOCAL_FILES)
    if args.action == "revoke":
        rows = [{**r, "revoked": True} for r in rows]
        said = "every grant has ended"
    else:
        _person_only("grant")
        row = config.make_grant(config.OP_DEFAULT, args.branch, args.scope, args.days,
                                current_actor(root) or "unknown", SYSTEM_CLOCK)
        rows.append(row)
        said = f"{args.branch}: scope {args.scope} may land without asking until {row['until']}"
    LOCAL_FILES.mkdir(path.parent)
    LOCAL_FILES.write_text(path, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    LANDING_TASKS.audit(root, {"ts": SYSTEM_CLOCK.stamp(), "action": f"autopilot_{args.action}",
                        "grants": rows[-1:]})
    out.out(said)
    return exitcodes.OK


def _queue(args: argparse.Namespace, root: pathlib.Path, out: Presenter) -> int:
    ledger = Ledger(root, SUBPROCESS, SYSTEM_CLOCK, args.remote)
    if args.verb == "list":
        for i in ledger.read()[1]["items"]:
            deps = f"  after {', '.join('#' + d for d in i['depends_on'])}" if i["depends_on"] else ""
            out.out(f"  #{i['id']} [{i['status']}] {i['task']}{deps}")
        return exitcodes.OK
    if not args.text:
        raise ConfigError(f"queue {args.verb} needs {'a task' if args.verb == 'add' else 'an id'}")
    if args.verb == "add":
        row = ledger.add(args.text, args.depends_on, args.type)
    else:
        row = ledger.cancel(args.text)
    out.out(f"#{row['id']} {row['status']}")
    return exitcodes.OK


def _status(root: pathlib.Path, cfg: Config, lane: Lane, out: Presenter) -> int:
    pilot = loop.Autopilot(lane, "", out)
    rows = loop.read_log(lane)
    out.out(f"mode {cfg.mode}, lands on {cfg.branch} ({cfg.operation}), scope {cfg.scope}")
    if LOCAL_FILES.is_file(loop.stop_path(root)):
        out.out("STOPPED: " + LOCAL_FILES.read_text(loop.stop_path(root)).strip())
    landed = list(loop.standing(rows).values())
    out.out(f"landed {len(landed)}, running {len(pilot.open_runs)}, waiting for a person "
            f"{len(pilot.asked)}")
    for item, (did, _) in pilot.asked.items():
        out.out(f"  #{item}: rig-wb wb decision list  ({did})")
    for row in landed[-10:]:
        out.out(f"  #{row['item']} {str(row['commit'])[:12]}  {row['task_id']}")
    return exitcodes.OK


def _revert(item: str, root: pathlib.Path, lane: Lane, out: Presenter) -> int:
    _person_only("revert")
    row = loop.standing(loop.read_log(lane)).get(item)
    if row is None:
        raise ConfigError(f"#{item} is not a landing of the autopilot in this clone")
    # Whatever comes of it, a landing somebody had to undo is a reason to look before the next.
    _stop(root, f"a person asked to revert #{item}")
    # It is undone where it landed. `collect` pushes even when `push` is not set.
    lane = _lane(root, dataclasses.replace(lane.cfg, push=str(row.get("push") or "")))
    if lane.unfinished():
        raise ConfigError("a landing in this clone is not finished, and undoing this one would "
                          "send that one too. `rig-wb autopilot resume` and `run` settle it, or "
                          "`resume --keep` closes it as it stands")
    # The person asked to undo one landing. What goes out is that, and nothing beside it.
    problem = lane.branch_problem() or (lane.follow() if lane.cfg.push else "")
    if problem:
        raise ConfigError(problem)
    before, commit = lane.tip(), str(row["commit"])
    if git(lane.proc, root, "merge-base", "--is-ancestor", commit, before)[0]:
        raise ConfigError(f"{commit[:12]} is not on {lane.cfg.branch} any more")
    rc, text, err = git(lane.proc, root, "revert", "--no-edit", commit)
    if rc != 0:
        git(lane.proc, root, "revert", "--abort")
        raise ConfigError(f"later work depends on it, so it does not revert cleanly: "
                          f"{(err or text).strip()[:300]}")
    sent, refused = lane.publish() if lane.cfg.push else (SENT, "")
    if sent in (REFUSED, OVERTAKEN):
        git(lane.proc, root, "reset", "--hard", before)
        raise ConfigError(f"nothing was undone: the push to {lane.cfg.push} did not go through: "
                          f"{refused}")
    _stop(root, f"#{item} was reverted")
    pilot = loop.Autopilot(lane, "", out)
    pilot.record(loop.REVERTED, item=item, commit=lane.tip(), reason=f"undoes {commit[:12]}")
    pilot.gone(item)
    if sent == UNKNOWN:
        raise ConfigError(f"the undo is committed here, and {lane.cfg.push} did not say whether it "
                          f"arrived ({refused}). `git push {lane.cfg.push} {lane.cfg.branch}` "
                          "settles it")
    try:
        _withdraw(root, item, lane.cfg.push)
    except LedgerError as exc:
        raise ConfigError(f"#{item} is undone, and the shared queue still calls it landed. The next "
                          f"`rig-wb autopilot collect` tells it ({exc})") from exc
    out.out("the autopilot is stopped until `rig-wb autopilot resume`")
    return exitcodes.OK
