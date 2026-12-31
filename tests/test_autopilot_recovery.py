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
from rig_workbench.autopilot.ledger import Ledger
from rig_workbench.orchestrate import queueing
from rig_workbench.ports.local import LOCAL_FILES, OS_ENV, SUBPROCESS, SYSTEM_CLOCK

from test_autopilot import REPO_ROOT, Repo, make_repo
from test_autopilot_ledger import FakeClock, book, host, host_main, on_main  # noqa: F401 - host is a fixture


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
    assert "it was accepted and is not on the branch" in out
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


def test_a_commit_a_hook_changed_is_left_to_a_person_after_a_crash(repo):
    task, = ran(repo, "write docs/one.md one")
    changed = hook(repo, "pre-commit", "case \"$(pwd)\" in */clone) mkdir -p src; echo BROKEN > "
                                       "src/gen.py; git add src/gen.py;; esac\n")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: argv[-2:] == ["HEAD^{tree}", "HEAD^"])).land(task, "1")
    changed.unlink()
    # A hook or a person: from here nobody can tell, so nothing is thrown away.
    assert "is not what was checked" in repo.run()
    assert (repo.path / "src/gen.py").exists()
    repo.git("reset", "-q", "--hard", "HEAD~1")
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


def test_recovery_does_not_send_what_todays_rules_would_hold(host, monkeypatch):  # noqa: F811
    """The grant is good and the commit is ours. What the grant covers has changed."""
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.configure(branch="main", push="origin", max_parallel=1, protected=["docs/**"])
    repo.run()
    assert host_main(host) == []
    assert "protected paths: docs/one.md" in repo.decisions()[0]["question"]


def person_pushes(host, name: str) -> None:  # noqa: F811
    other = host(name)
    other.git("checkout", "-q", "main")
    (other.path / f"{name}.md").write_text("p\n")
    other.git("add", "-A")
    other.git("commit", "-qm", f"by {name}")
    other.git("push", "-q", "origin", "main")


def test_a_push_somebody_else_won_is_done_again_on_top_of_theirs(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    person_pushes(host, "b")
    repo.run()
    assert host_main(host) == ["by b", "write docs/one.md one"]


def test_a_race_lost_at_the_push_itself_is_not_a_dead_end(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = host("a")
    on_main(repo, max_parallel=1)
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    other = host("b")
    other.git("checkout", "-q", "main")
    hook(repo, "pre-push", f"[ -e {other.path}/done ] && exit 0\ntouch {other.path}/done\n"
                           f"cd {other.path} && unset GIT_DIR && git add -A && "
                           "git commit -qm 'by b' && git push -q origin main\n")
    repo.add("write docs/one.md one")
    assert "somebody pushed to main first" in repo.run()
    assert host_main(host) == ["by b", "write docs/one.md one"]


def test_what_a_person_did_to_an_unsent_landing_stays(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    (repo.path / "docs/one.md").write_text("# header\none\n")
    repo.git("commit", "-qa", "--amend", "--no-edit")
    assert "is not what was checked" in repo.run()
    assert (repo.path / "docs/one.md").read_text() == "# header\none\n"
    repo.git("push", "-q", "origin", "main")
    repo.run()
    assert host_main(host) == ["write docs/one.md one"]
    assert (repo.path / "docs/one.md").read_text() == "# header\none\n"


def test_a_landing_rebased_by_a_person_does_not_land_twice(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    person_pushes(host, "b")
    repo.git("pull", "-q", "--rebase", "origin", "main")
    repo.git("push", "-q", "origin", "main")
    repo.run()
    assert host_main(host) == ["by b", "write docs/one.md one"]
    assert (repo.path / "docs/one.md").read_text() == "one\n"


def test_a_landing_the_host_will_never_take_can_be_closed(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    guard = pathlib.Path(host.bare) / "hooks" / "pre-receive"
    guard.write_text("#!/bin/sh\nexit 1\n")
    guard.chmod(0o755)
    assert "origin refused it" in repo.run()
    assert "origin refused it" in repo.run(), "a second start says the same, and records once"
    repo.add("write docs/two.md two", "1")
    assert repo.rig("autopilot", "resume", "--keep",
                    env={"RIG_INVOKER": config.INVOKER}).returncode == 2
    # Still here and nowhere else: neither landed nor given up.
    assert "put the branch back" in repo.rig("autopilot", "resume", "--keep").stderr
    repo.git("reset", "-q", "--hard", "origin/main")
    assert "will not be landed" in repo.rig("autopilot", "resume", "--keep").stdout
    guard.unlink()
    assert "nothing left to run" in repo.run()
    assert repo.landed() == [], "what was given up does not come back, nor what builds on it"
    assert "landed 0" in repo.rig("autopilot", "status").stdout


def test_a_delivery_given_up_does_not_come_back(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/auto ]\n')
    guard.chmod(0o755)
    lander.rig("autopilot", "collect")
    lander.git("reset", "-q", "--hard", "origin/rig/auto")
    # The shared queue cannot be told: nothing is forgotten, and the same command works later.
    guard.write_text("#!/bin/sh\nexit 1\n")
    assert lander.rig("autopilot", "resume", "--keep").returncode == 2
    guard.unlink()
    assert "will not be landed" in lander.rig("autopilot", "resume", "--keep").stdout
    assert "nothing was delivered" in lander.rig("autopilot", "collect").stdout
    assert "[cancelled]" in lander.rig("autopilot", "queue", "list").stdout


def lose_the_answer(repo) -> None:
    """The remote takes the next push, and the connection drops before it can say so."""
    script, lost = repo.path / ".git" / "lossy", repo.path / ".git" / "lost"
    script.write_text(f"""#!{sys.executable}
import os, subprocess, sys
if os.path.exists({str(lost)!r}):
    os.execvp("git-receive-pack", ["git-receive-pack", *sys.argv[1:]])
real = subprocess.Popen(["git-receive-pack", *sys.argv[1:]], stdout=subprocess.PIPE)
while True:
    size = real.stdout.read(4)
    sys.stdout.buffer.write(size)
    if int(size, 16) == 0:
        break
    sys.stdout.buffer.write(real.stdout.read(int(size, 16) - 4))
sys.stdout.buffer.flush()
real.stdout.read()
real.wait()
open({str(lost)!r}, "w").close()
sys.exit(1)
""")
    script.chmod(0o755)
    lost.unlink(missing_ok=True)
    repo.git("config", "remote.origin.receivepack", str(script))


def test_a_push_whose_answer_was_lost_is_a_push(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    lose_the_answer(repo)
    repo.run()
    assert host_main(host) == ["write docs/one.md one"]
    lose_the_answer(repo)
    repo.add("write docs/two.md two")
    repo.run()
    assert host_main(host) == ["write docs/one.md one", "write docs/two.md two"]
    assert "landed 2" in repo.rig("autopilot", "status").stdout
    lose_the_answer(repo)
    assert repo.rig("autopilot", "revert", "2").returncode == 0
    assert host_main(host)[-1].startswith("Revert ")
    assert "landed 1" in repo.rig("autopilot", "status").stdout


def test_a_push_nobody_can_answer_for_is_not_taken_back(host, monkeypatch):  # noqa: F811
    """The answer is lost and the remote cannot be asked either, until the next start."""
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    lose_the_answer(repo)
    down = []

    class Drops:
        def run(self, argv, **options):
            if argv[:2] == ["git", "push"]:
                down.append(1)
            if argv[:2] == ["git", "fetch"] and len(down) == 1:
                down.append(1)  # the first question after the push fails, later ones do not
                return subprocess.CompletedProcess(argv, 128, "", "network is down")
            return SUBPROCESS.run(argv, **options)
    intent, got = lane_of(repo, Drops()).recover()
    assert len(down) == 2 and got.outcome == "halt" and got.commit
    assert repo.landed() == ["write docs/one.md one"]
    repo.run()
    assert host_main(host) == ["write docs/one.md one"]
    assert "landed 1" in repo.rig("autopilot", "status").stdout


def test_a_policy_somebody_pushes_during_a_run_stops_it(host):  # noqa: F811
    repo = host("a")
    (repo.path / ".gitignore").write_text(".rig/*\n!.rig/policy/\n__pycache__/\n")
    repo.git("commit", "-qam", "share the policy")
    repo.git("push", "-q", "origin", "HEAD:main", "HEAD:rig/auto")
    repo.git("fetch", "-q", "origin")
    repo.git("branch", "-f", "main", "origin/main")
    other = host("b")
    other.git("checkout", "-q", "main")
    body = json.dumps({"operations": {"merge_default_branch": "irreversible"}})
    on_main(repo, max_parallel=1, check=[sys.executable, "-c", (
        "import pathlib,subprocess\n"
        f"o=pathlib.Path({str(other.path)!r}); p=o/'.rig/policy/p.json'\n"
        "if pathlib.Path('docs/one.md').exists() and not p.exists():\n"
        f"    p.parent.mkdir(parents=True); p.write_text({body!r})\n"
        "    for a in (['pull','-q','origin','main'],['add','-A'],['commit','-qm','POLICY'],"
        "['push','-q','origin','main']):\n"
        "        subprocess.run(['git',*a],cwd=o,check=True)\n")])
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.add("write docs/one.md one")
    out = repo.run()
    assert "a person lands" in out, out
    assert host_main(host)[-1] == "POLICY"


def test_a_delivery_cancelled_while_it_is_checked_does_not_land(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    one.configure()
    cancel = (f"import pathlib,subprocess,sys,os\nif pathlib.Path('docs/one.md').exists():\n"
              f"    subprocess.run([sys.executable,'-m','rig_workbench.cli','autopilot','queue',"
              f"'cancel','1'],cwd={str(lander.path)!r},env={{**os.environ,'PYTHONPATH':"
              f"{str(REPO_ROOT)!r}}},check=True)\n")
    lander.configure(check=[sys.executable, "-c", cancel])
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    assert "is cancelled in the shared queue" in lander.rig("autopilot", "collect").stdout
    assert lander.landed() == []


def test_a_delivery_cancelled_after_a_refused_push_does_not_come_back(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/auto ]\n')
    guard.chmod(0o755)
    lander.rig("autopilot", "collect")
    assert "cancelled" in lander.rig("autopilot", "queue", "cancel", "1").stdout
    guard.unlink()
    out = lander.rig("autopilot", "collect").stdout
    assert "[dropped] #shared-1" in out and "nothing was delivered" in out
    assert lander.landed() == [] and "landed 0" in lander.rig("autopilot", "status").stdout


def test_an_item_cancelled_after_a_crash_does_not_come_back(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.rig("queue", "retry", "1")
    repo.rig("queue", "cancel", "1")
    assert "is cancelled in its queue" in repo.run()
    assert host_main(host) == [] and repo.landed() == []


def test_an_item_a_person_settled_after_a_crash_is_not_sent(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.rig("queue", "done", "1")
    repo.run()
    assert host_main(host) == [] and repo.landed() == []


def test_a_later_attempt_does_not_let_the_earlier_one_through(host, monkeypatch):  # noqa: F811
    """Another clone sent the first delivery back, and a worker delivered again."""
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/auto ]\n')
    guard.chmod(0o755)
    lander.rig("autopilot", "collect")
    Ledger(host("other").path, SUBPROCESS, SYSTEM_CLOCK).settle("1", 1, reason="no")
    assert "delivered on" in one.rig("autopilot", "work", "--worker", "one").stdout
    guard.unlink()
    out = lander.rig("autopilot", "collect").stdout
    assert "[dropped] #shared-1" in out and "#1 (attempt 2): landed as" in out
    assert lander.landed() == ["write docs/one.md x"]


def test_a_queue_that_does_not_answer_leaves_the_delivery_for_the_next_collect(host):  # noqa: F811
    """The check takes the network away, and it is back for the next command."""
    lander, one = host("lander"), host("one")
    one.configure()
    off = pathlib.Path(str(host.bare) + ".off")
    lander.configure(check=[sys.executable, "-c", (
        "import os\n"
        f"if os.path.exists('docs/one.md') and not os.path.exists({str(off)!r} + '.once'):\n"
        f"    open({str(off)!r} + '.once', 'w'); os.rename({str(host.bare)!r}, {str(off)!r})\n")])
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    assert "stopped" in lander.rig("autopilot", "collect").stdout
    off.rename(host.bare)
    assert "[delivered]" in lander.rig("autopilot", "queue", "list").stdout
    assert "landed as" in lander.rig("autopilot", "collect").stdout


def test_nothing_builds_on_a_landing_that_was_reverted(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure(max_parallel=1)
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    lander.rig("autopilot", "queue", "add", "write docs/two.md x", "--depends-on", "1")
    one.rig("autopilot", "work", "--worker", "one")
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/queue ]\n')
    guard.chmod(0o755)
    lander.rig("autopilot", "collect")
    assert lander.rig("autopilot", "revert", "shared-1").returncode != 0  # the queue is not told
    guard.unlink()
    lander.rig("autopilot", "resume")
    assert "was reverted since" in lander.rig("autopilot", "collect").stdout
    assert "landed 0" in lander.rig("autopilot", "status").stdout
    assert "nothing to take" in one.rig("autopilot", "work", "--worker", "one").stdout


def test_a_revert_the_shared_queue_missed_is_told_later(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    assert "landed as" in lander.rig("autopilot", "collect").stdout
    guard = pathlib.Path(host.bare) / "hooks" / "update"
    guard.write_text('#!/bin/sh\n[ "$1" != refs/heads/rig/queue ]\n')
    guard.chmod(0o755)
    assert "is undone" in lander.rig("autopilot", "revert", "shared-1").stderr
    guard.unlink()
    lander.rig("autopilot", "resume")
    lander.rig("autopilot", "collect")
    assert "[cancelled]" in lander.rig("autopilot", "queue", "list").stdout


def test_nothing_local_builds_on_a_landing_that_was_reverted(repo):
    repo.configure(max_parallel=1)
    repo.add("write docs/one.md one")
    repo.run()
    repo.add("write docs/two.md two", "1")
    repo.rig("autopilot", "revert", "1")
    repo.rig("autopilot", "resume")
    repo.run()
    assert not (repo.path / "docs/two.md").exists()


def test_an_unsent_landing_a_person_renamed_does_not_land_twice(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    repo.git("commit", "-q", "--amend", "-m", "better words")
    repo.git("push", "-q", "origin", "main")
    assert "names it now" in repo.run()
    assert host_main(host) == ["better words"]
    repo.rig("autopilot", "resume", "--keep")
    assert "nothing left to run" in repo.run()
    assert host_main(host) == ["better words"]


def test_recovery_reads_the_operation_policy_first(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    policy = repo.path / ".rig/policy/p.json"
    policy.parent.mkdir(exist_ok=True)
    policy.write_text("{")
    assert "a person lands" in repo.run()
    assert host_main(host) == []


def test_a_landing_taken_back_is_not_counted_as_one(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    guard = pathlib.Path(host.bare) / "hooks" / "pre-receive"
    guard.write_text("#!/bin/sh\nexit 1\n")
    guard.chmod(0o755)
    repo.run()
    assert "landed 1" in repo.rig("autopilot", "status").stdout
    guard.unlink()
    repo.configure(branch="main", push="origin", max_parallel=1, protected=["docs/**"])
    repo.run()
    assert "landed 0" in repo.rig("autopilot", "status").stdout
    assert "not a landing" in repo.rig("autopilot", "revert", "1").stderr


def test_half_a_record_can_be_closed_too(repo):
    repo.configure()
    path = repo.path / ".rig/autopilot/landing.json"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert "landing.json cannot be read" in repo.rig("autopilot", "run").stderr
    repo.rig("autopilot", "resume", "--keep")
    assert "nothing left to run" in repo.run()


# ── undoing ─────────────────────────────────────────────────────────────────────────────────

def test_revert_sends_the_undo_and_nothing_beside_it(host):  # noqa: F811
    repo = host("a")
    on_main(repo, max_parallel=1)
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.add("write docs/one.md one")
    repo.run()
    person_pushes(host, "b")
    (repo.path / "wip.md").write_text("w")
    repo.git("add", "-A")
    repo.git("commit", "-qm", "WIP by a person")
    done = repo.rig("autopilot", "revert", "1")
    assert done.returncode == 2 and "WIP by a person" in done.stderr
    assert host_main(host) == ["write docs/one.md one", "by b"]
    repo.git("reset", "-q", "--hard", "HEAD~1")
    assert repo.rig("autopilot", "revert", "1").returncode == 0
    assert host_main(host)[-1].startswith("Revert ")
    repo.rig("autopilot", "resume")
    assert "nothing left to run" in repo.run()


def test_a_revert_the_host_refuses_is_not_reported_as_done(host):  # noqa: F811
    repo = host("a")
    on_main(repo, max_parallel=1)
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.add("write docs/one.md one")
    repo.run()
    guard = pathlib.Path(host.bare) / "hooks" / "pre-receive"
    guard.write_text("#!/bin/sh\nexit 1\n")
    guard.chmod(0o755)
    done = repo.rig("autopilot", "revert", "1")
    assert done.returncode == 2 and "nothing was undone" in done.stderr
    assert repo.git("rev-parse", "HEAD") == repo.git("rev-parse", "origin/main")
    guard.unlink()
    assert repo.rig("autopilot", "revert", "1").returncode == 0


def test_revert_waits_for_a_landing_that_is_not_finished(host, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT))
    repo = cut_before_the_push(host)
    log = repo.path / ".rig/autopilot/log.jsonl"
    commit = repo.git("rev-parse", "HEAD")
    with log.open("a") as f:
        f.write(json.dumps({"event": "landed", "item": "1", "commit": commit, "push": "origin"}) + "\n")
    assert "is not finished" in repo.rig("autopilot", "revert", "1").stderr
    assert host_main(host) == []


def test_recovery_does_not_carry_a_landing_to_another_branch(repo):
    task, = ran(repo, "write docs/one.md one")
    with pytest.raises(KeyboardInterrupt):
        lane_of(repo, Dies(lambda argv: "record-commit" in argv)).land(task, "1")
    repo.configure(branch="rig/other")
    assert "not where this lands now" in repo.run()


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


def test_a_killed_check_leaves_nothing_behind_after_the_next_start(repo):
    repo.configure()
    lane = lane_of(repo, Dies(lambda argv: argv[0] == sys.executable or "remove" in argv))
    with pytest.raises(KeyboardInterrupt):
        lane.check("HEAD")
    left = [pathlib.Path(line.split()[0]) for line in repo.git("worktree", "list").splitlines()[1:]]
    left[0].mkdir(parents=True, exist_ok=True)  # a real kill does not clean up after itself
    (left[0] / ".git").write_text(f"gitdir: {repo.path}/.git/worktrees/{left[0].name}\n")
    repo.run()
    assert "rig-check-" not in repo.git("worktree", "list")
    assert not left[0].parent.exists()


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


def test_collect_does_not_blame_a_delivery_for_what_this_clone_never_pushed(host):  # noqa: F811
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.add("write docs/local.md x")
    lander.run()
    lander.rig("autopilot", "queue", "add", "write docs/one.md x", "--type", "documentation")
    one.rig("autopilot", "work", "--worker", "one")
    for _ in range(2):
        assert "has commits origin/rig/auto does not" in lander.rig("autopilot", "collect").stderr
    assert "[delivered]" in lander.rig("autopilot", "queue", "list").stdout
    lander.git("push", "-q", "origin", "rig/auto")
    assert "landed as" in lander.rig("autopilot", "collect").stdout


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
