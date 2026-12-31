"""What must not land after something went wrong half way.

Each test is a sequence that once landed a change nobody had checked, or lost one that had
been: a process killed between two steps, a commit hook, a status somebody set by hand, a run
that outlived the loop that started it.
"""

import datetime
import json
import pathlib
import subprocess
import sys

import pytest

from rig_workbench.autopilot import config, ledger as ledger_mod
from rig_workbench.autopilot.lane import RETRY, AsAutopilot, Lane
from rig_workbench.orchestrate import queueing
from rig_workbench.ports.local import LOCAL_FILES, OS_ENV, SUBPROCESS, SYSTEM_CLOCK

from test_autopilot import REPO_ROOT, Repo, make_repo
from test_autopilot_ledger import FakeClock, book, host, host_main  # noqa: F401 - host is a fixture


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    return make_repo(tmp_path / "clone")


class Dies:
    """A process runner that stops the process at the first command `when` recognises."""

    def __init__(self, when) -> None:
        self.when = when

    def run(self, argv, **options):
        if self.when(argv):
            raise KeyboardInterrupt
        return SUBPROCESS.run(argv, **options)


def lane_of(repo, proc=SUBPROCESS, judge=None) -> Lane:
    cfg, _ = config.load(repo.path, LOCAL_FILES)
    return Lane(repo.path, cfg, AsAutopilot(proc, OS_ENV), LOCAL_FILES, OS_ENV, SYSTEM_CLOCK, judge)


def ran(repo, *tasks: str) -> list[str]:
    """Run tasks without landing them, and leave the configuration on `auto`."""
    repo.configure(mode="supervised", max_parallel=1)
    for task in tasks:
        repo.add(task)
    repo.run()
    repo.configure(max_parallel=1)
    return [lane_of(repo).task_of(f"{n}.1") for n in range(1, len(tasks) + 1)]


def hook(repo, name: str, body: str) -> pathlib.Path:
    path = repo.path / ".git" / "hooks" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


# ── whose result is it ──────────────────────────────────────────────────────────────────────

def test_a_run_that_was_replaced_cannot_report_over_its_successor(tmp_queue):
    queueing.queue_add("local", "write docs/one.md one", {})
    assert queueing.queue_claim("local", "1", {"run": "1.1"})
    assert queueing.queue_set_status("local", "1", "failed", "gone", {"run": "1.1"})
    assert queueing.queue_requeue("1", "gone")
    assert queueing.queue_claim("local", "1", {"run": "1.2"})
    assert queueing.queue_set_status("local", "1", "done", "", {"run": "1.1"}) is False
    assert queueing.queue_list("local", {})[0]["status"] == "running"


def test_a_failed_run_marked_done_by_hand_does_not_land(repo):
    repo.configure(max_parallel=1, limits={"max_consecutive_failures": 1, "max_attempts": 1})
    repo.add("fail")
    repo.run()
    repo.rig("queue", "retry", "1")
    repo.rig("queue", "done", "1")
    repo.run()
    assert repo.landed() == []


# ── what was judged ─────────────────────────────────────────────────────────────────────────

def test_a_crash_while_judging_does_not_count_as_a_verdict(repo):
    (repo.path / "lines.md").write_text("1\n2\n3\n4\n5\n6\n")
    repo.git("add", "-A")
    repo.git("commit", "-qm", "lines")
    task, = ran(repo, "write lines.md seven")
    (repo.path / "lines.md").write_text("1\n2\n3\nfour\n5\n6\n")
    repo.git("commit", "-qam", "somebody else, three lines away")
    asked = []

    def dies(*args):
        asked.append(args)
        raise KeyboardInterrupt

    def refuses(*args):
        asked.append(args)
        return False, "no"
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, judge=dies).land(task, "1")
    assert lane_of(repo, judge=refuses).land(task, "1").outcome == RETRY
    assert len(asked) == 2
    assert "somebody else" in repo.git("log", "-1", "--format=%s")


# ── the commit ──────────────────────────────────────────────────────────────────────────────

def test_a_commit_hook_that_changes_the_commit_is_undone(repo):
    repo.configure(max_parallel=1)
    added = hook(repo, "pre-commit", "case \"$(pwd)\" in */clone) mkdir -p src; echo BROKEN > src/gen.py; "
                                     "git add src/gen.py;; esac\n")
    repo.add("write docs/one.md one")
    repo.add("write docs/two.md two", "1")
    assert "a commit hook changed it" in repo.run()
    assert repo.landed() == [] and repo.git("status", "--porcelain") == ""
    assert repo.queue()["1"]["status"] == "queued"
    added.unlink()
    repo.run()
    assert repo.landed() == ["write docs/one.md one", "write docs/two.md two"]


def test_a_refused_commit_does_not_release_what_depends_on_it(repo):
    repo.configure(max_parallel=1)
    refusing = hook(repo, "commit-msg", "case \"$(pwd)\" in */clone) exit 1;; esac\n")
    repo.add("write docs/one.md one")
    repo.add("write docs/two.md two", "1")
    assert "the commit was refused after accept" in repo.run()
    assert repo.queue()["1"]["status"] == "queued"
    assert repo.queue()["2"]["status"] != "done"
    refusing.unlink()
    repo.run()
    assert repo.landed() == ["write docs/one.md one", "write docs/two.md two"]


def test_dying_between_accept_and_commit_runs_the_item_again(repo):
    task, = ran(repo, "write docs/one.md one")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: argv[:2] == ["git", "commit"])).land(task, "1")
    assert repo.git("status", "--porcelain") != ""
    out = repo.run()
    assert "stopped between accepting this and committing it" in out
    assert repo.landed() == ["write docs/one.md one"]


def test_what_a_cut_short_landing_did_not_stage_is_left_alone(repo):
    task, = ran(repo, "write docs/one.md one")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: argv[:2] == ["git", "commit"])).land(task, "1")
    (repo.path / "README.md").write_text("half an edit")
    assert "holds changes that are not it" in repo.run()
    assert (repo.path / "README.md").read_text() == "half an edit"


def test_dying_after_the_commit_puts_it_on_record_and_does_not_repeat_it(repo):
    task, = ran(repo, "write docs/one.md one")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: "record-commit" in argv)).land(task, "1")
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]
    assert repo.rig("autopilot", "revert", "1").returncode == 0


def test_a_landing_recovered_after_a_crash_still_releases_its_dependents(repo):
    """The transcript named another task, and only the landing step corrects that."""
    task, _ = ran(repo, "write docs/liar.md x"), repo.add("write docs/two.md two", "1")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: "record-commit" in argv)).land(task[0], "1")
    repo.run()
    assert repo.landed() == ["write docs/liar.md x", "write docs/two.md two"]


def test_a_commit_a_hook_changed_is_undone_after_a_crash_too(repo):
    task, = ran(repo, "write docs/one.md one")
    changed = hook(repo, "pre-commit", "case \"$(pwd)\" in */clone) mkdir -p src; echo BROKEN > "
                                       "src/gen.py; git add src/gen.py;; esac\n")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: argv[-2:] == ["HEAD^{tree}", "HEAD^"])).land(task, "1")
    assert (repo.path / "src/gen.py").exists()
    changed.unlink()
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]
    assert not (repo.path / "src/gen.py").exists()


def cut_before_the_push(host) -> Repo:  # noqa: F811
    """A clone landing on the shared default branch, killed with the commit made and not sent."""
    repo = host("a")
    repo.git("checkout", "-q", "main")
    shape = {"branch": "main", "push": "origin", "max_parallel": 1}
    repo.configure(mode="supervised", **shape)
    repo.add("write docs/one.md one")
    repo.run()
    repo.configure(**shape)
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    lane = lane_of(repo, Dies(lambda argv: argv[:2] == ["git", "push"]))
    with pytest.raises(KeyboardInterrupt):
        lane.land(lane.task_of("1.1"), "1")
    assert host_main(host) == []
    return repo


def test_a_push_that_never_happened_is_finished_under_a_grant(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.run()
    assert host_main(host) == ["write docs/one.md one"]


@pytest.mark.parametrize("mode", ["manual", "supervised", "auto"])
def test_recovery_sends_nothing_without_a_grant(host, monkeypatch, mode):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.rig("autopilot", "revoke")
    repo.configure(mode=mode, branch="main", push="origin")
    repo.run()
    assert host_main(host) == []


def test_recovery_does_not_send_a_persons_commit(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.git("commit", "-q", "--allow-empty", "-m", "WIP by a person")
    assert "commits on top of it that the autopilot did not make" in repo.run()
    assert host_main(host) == []


def test_recovery_does_not_carry_a_landing_to_another_branch(repo):
    task, = ran(repo, "write docs/one.md one")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: "record-commit" in argv)).land(task, "1")
    repo.configure(branch="rig/other")
    assert "finish it there first" in repo.run()


def test_a_record_that_does_not_read_is_not_an_empty_one(repo):
    task, = ran(repo, "write docs/one.md one")
    (repo.path / ".rig/autopilot/judged.json").write_text("{")
    got = lane_of(repo).land(task, "1")
    assert "judged.json cannot be read" in got.reason and repo.landed() == []


# ── code from the change, run by the autopilot ──────────────────────────────────────────────

def test_the_check_runs_in_a_fresh_checkout_and_is_not_taken_for_a_person(repo, tmp_path):
    seen = tmp_path / "seen.jsonl"
    script = (f"import json,os;open({str(seen)!r},'a').write(json.dumps([os.getcwd(),"
              "sorted(os.listdir('.')),os.environ.get('RIG_INVOKER')])+'\\n')")
    (repo.path / ".git" / "info" / "exclude").write_text("dep.local\n")
    (repo.path / "dep.local").write_text("only on this machine")
    repo.configure(check=[sys.executable, "-c", script])
    repo.add("write docs/one.md one")
    repo.run()
    rows = [json.loads(line) for line in seen.read_text().splitlines()]
    assert len(rows) == 2 and rows[1][1] == [".git", ".gitignore", "README.md", "docs"]
    assert not any(pathlib.Path(r[0]).is_relative_to(repo.path) for r in rows)
    assert {r[2] for r in rows} == {config.INVOKER}
    assert not any(pathlib.Path(r[0]).exists() for r in rows)
    assert "rig-check-" not in repo.git("worktree", "list")


def test_a_check_that_rewrites_tracked_files_is_held(repo):
    repo.configure(check=[sys.executable, "-c",
                          "import pathlib;p=pathlib.Path('docs/one.md');"
                          "p.exists() and p.write_text('formatted')"])
    repo.add("write docs/one.md one")
    repo.run()
    assert repo.landed() == []
    assert "the check changes files" in repo.decisions()[0]["question"]


def test_an_answer_does_not_land_anything_in_a_mode_that_does_not_land(repo):
    repo.configure()
    repo.add("write .github/x.yml x")
    repo.run()
    repo.rig("wb", "decision", "answer", repo.decisions()[0]["id"], "--choose", "LAND")
    repo.configure(mode="supervised")
    repo.run()
    assert repo.landed() == []
    repo.configure()
    repo.run()
    assert repo.landed() == ["write .github/x.yml x"]


def test_a_command_that_runs_too_long_is_an_answer_and_not_a_crash(repo):
    repo.configure()
    assert lane_of(repo).rig("wb", "board", timeout=0.001)[0] == 124


# ── the shared queue ────────────────────────────────────────────────────────────────────────

def test_the_last_lease_running_out_ends_the_item(host):  # noqa: F811
    clock = FakeClock()
    a = book(host("a"), clock)
    a.add("x")
    for _ in range(2):
        assert a.claim("a", 30)
        clock.at += datetime.timedelta(minutes=31)
    assert a.claim("a", 30) is None
    assert a.read()[1]["items"][0]["status"] == ledger_mod.FAILED


def test_collect_keeps_to_the_limits_and_does_not_land_a_delivery_twice(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    lander.configure(limits={"max_landings": 1})
    one.configure()
    for name in ("one", "two"):
        lander.rig("autopilot", "queue", "add", f"write docs/{name}.md x", "--type", "documentation")
        assert "delivered on" in one.rig("autopilot", "work", "--worker", "one").stdout
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/queue ]\n')
    guard.chmod(0o755)
    assert lander.rig("autopilot", "collect").returncode != 0
    assert lander.landed() == ["write docs/one.md x"]
    guard.unlink()
    out = lander.rig("autopilot", "collect").stdout
    assert "#1 (attempt 1): landed earlier as" in out and "#2 (attempt 1): landed as" in out
    assert lander.landed() == ["write docs/one.md x", "write docs/two.md x"]
    status = subprocess.run(["git", "show", "rig/queue:queue.json"], cwd=host.bare, check=True,
                            capture_output=True, text=True).stdout
    assert {i["status"] for i in json.loads(status)["items"]} == {ledger_mod.LANDED}


def test_a_push_refused_after_the_commit_is_not_called_landed_until_it_is_there(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/auto ]\n')
    guard.chmod(0o755)
    assert "the push was refused" in lander.rig("autopilot", "collect").stdout
    assert "#shared-1" in lander.rig("autopilot", "status").stdout
    assert "origin refused it" in lander.rig("autopilot", "collect").stderr
    assert "[delivered]" in lander.rig("autopilot", "queue", "list").stdout
    guard.unlink()
    assert "landed earlier as" in lander.rig("autopilot", "collect").stdout
    assert "[landed]" in lander.rig("autopilot", "queue", "list").stdout


def test_a_hook_run_by_the_shared_queue_is_not_taken_for_a_person(host, tmp_path):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
        hook(repo, "pre-push", f'echo "$RIG_INVOKER" >> {tmp_path}/{repo.path.name}.said\n')
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    (tmp_path / "lander.said").unlink()  # that push was a person's
    one.rig("autopilot", "work", "--worker", "one")
    lander.rig("autopilot", "collect")
    for name, pushes in (("one", 3), ("lander", 2)):
        assert (tmp_path / f"{name}.said").read_text().split() == [config.INVOKER] * pushes
