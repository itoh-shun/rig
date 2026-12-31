"""The shared queue on a git branch: many workers, one lander, no server.

A bare repository stands in for the git host. Its rule that a non-fast-forward push is refused
is the only lock there is, so these tests run real pushes from separate clones.
"""

import concurrent.futures as futures
import datetime
import json
import pathlib
import subprocess
import sys

import pytest

from rig_workbench.autopilot import ledger as ledger_mod
from rig_workbench.autopilot.ledger import Ledger, LedgerError, Refused
from rig_workbench.ports.local import SUBPROCESS

from test_autopilot import Repo, make_repo


class FakeClock:
    def __init__(self) -> None:
        self.at = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    def now(self) -> datetime.datetime:
        return self.at


@pytest.fixture
def host(tmp_path):
    """A bare remote holding `main` and `rig/auto`, and a factory for clones of it."""
    seed = make_repo(tmp_path / "seed")
    bare = tmp_path / "host.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed.path), str(bare)], check=True)

    def clone(name: str) -> Repo:
        subprocess.run(["git", "clone", "-q", "-b", "rig/auto", str(bare), str(tmp_path / name)],
                       check=True)
        repo = Repo(tmp_path / name)
        repo.git("config", "user.name", name)
        repo.git("config", "user.email", f"{name}@example.com")
        return repo
    clone.bare = bare
    return clone


def book(repo: Repo, clock: FakeClock) -> Ledger:
    return Ledger(repo.path, SUBPROCESS, clock)


def test_eight_workers_racing_for_three_items_take_each_once(host):
    clock = FakeClock()
    first = book(host("a"), clock)
    for n in range(3):
        first.add(f"task {n}")
    books = [first] + [book(host(f"w{n}"), clock) for n in range(7)]
    with futures.ThreadPoolExecutor(max_workers=8) as pool:
        got = list(pool.map(lambda pair: pair[1].claim(f"w{pair[0]}", 30), enumerate(books)))
    assert sorted(g["id"] for g in got if g) == ["1", "2", "3"]
    items = first.read()[1]["items"]
    assert {i["id"]: i["worker"] for i in items} == {g["id"]: g["worker"] for g in got if g}


def test_the_first_add_from_two_clones_keeps_both(host):
    clock = FakeClock()
    books = [book(host("a"), clock), book(host("b"), clock)]
    with futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda b: b.add("x"), books))
    assert [i["id"] for i in books[0].read()[1]["items"]] == ["1", "2"]


def test_a_worker_that_wakes_up_late_cannot_deliver(host):
    """The paused cloud VM: its lease ran out, somebody else took the item."""
    clock = FakeClock()
    a, b = book(host("a"), clock), book(host("b"), clock)
    a.add("x")
    late = a.claim("a", 30)
    assert b.claim("b", 30) is None
    clock.at += datetime.timedelta(minutes=31)
    again = b.claim("b", 30)
    assert (again["id"], again["attempt"]) == ("1", 2)
    with pytest.raises(Refused, match="no longer a's attempt 1"):
        a.deliver("1", "a", late["attempt"], "claude/rig-1-1", "0" * 40, {})
    b.deliver("1", "b", 2, "claude/rig-1-2", "1" * 40, {})


def test_the_same_worker_name_does_not_get_an_old_attempt_back(host):
    clock = FakeClock()
    a = book(host("a"), clock)
    a.add("x")
    a.claim("a", 30)
    clock.at += datetime.timedelta(minutes=31)
    a.claim("a", 30)
    with pytest.raises(Refused):
        a.deliver("1", "a", 1, "claude/rig-1-1", "0" * 40, {})


def test_attempts_run_out(host):
    clock = FakeClock()
    a = book(host("a"), clock)
    a.add("x")
    a.add("y")
    for _ in range(2):
        assert a.claim("a", 30)["id"] == "1"
        clock.at += datetime.timedelta(minutes=31)
    assert a.claim("a", 30)["id"] == "2"
    assert a.read()[1]["items"][0]["status"] == ledger_mod.FAILED


def test_a_dependency_waits_for_landing_and_not_for_delivery(host):
    a = book(host("a"), FakeClock())
    a.add("base")
    a.add("next", ["1"])
    with pytest.raises(Refused):
        a.add("lost", ["9"])
    a.claim("a", 30)
    a.deliver("1", "a", 1, "claude/rig-1-1", "0" * 40, {})
    assert a.claim("a", 30) is None
    a.settle("1", 1, landed="0" * 40)
    assert a.claim("a", 30)["id"] == "2"


def test_a_cancelled_item_refuses_the_run_that_was_under_way(host):
    a = book(host("a"), FakeClock())
    a.add("x")
    a.claim("a", 30)
    a.cancel("1")
    with pytest.raises(Refused):
        a.deliver("1", "a", 1, "claude/rig-1-1", "0" * 40, {})


def test_a_refused_push_is_an_error_and_not_an_endless_race(host):
    a = book(host("a"), FakeClock())
    hook = pathlib.Path(host.bare) / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho protected >&2\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(LedgerError, match="refused"):
        a.add("x")


def test_a_ledger_that_does_not_read_is_not_replaced(host):
    repo = host("a")
    a = book(repo, FakeClock())
    a.add("x")
    repo.git("fetch", "-q", "origin", "rig/queue")
    repo.git("checkout", "-q", "-b", "broken", "FETCH_HEAD")
    (repo.path / "queue.json").write_text("{")
    repo.git("commit", "-qam", "broken")
    repo.git("push", "-q", "origin", "broken:rig/queue")
    with pytest.raises(LedgerError, match="not JSON"):
        a.add("y")


def test_two_workers_run_and_one_lander_lands(host):
    """The whole way round: nothing passes between the machines but branches."""
    lander, one, two = host("lander"), host("one"), host("two")
    for repo in (lander, one, two):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md one", "--type", "documentation")
    lander.rig("autopilot", "queue", "add", "write docs/two.md two", "--type", "documentation")
    with futures.ThreadPoolExecutor(max_workers=2) as pool:
        said = list(pool.map(lambda r: r.rig("autopilot", "work", "--worker", r.path.name), (one, two)))
    assert all("delivered on claude/rig-" in s.stdout for s in said), [s.stderr for s in said]
    done = lander.rig("autopilot", "collect")
    assert done.stdout.count("landed as") == 2, done.stdout + done.stderr
    assert sorted(lander.landed()) == ["write docs/one.md one", "write docs/two.md two"]
    bare = subprocess.run(["git", "rev-parse", "rig/auto"], cwd=host.bare, capture_output=True,
                          text=True, check=True).stdout.strip()
    assert bare == lander.git("rev-parse", "HEAD")
    assert "nothing to take" in one.rig("autopilot", "work", "--worker", "one").stdout
    assert lander.rig("autopilot", "revert", "shared-1").returncode == 0
    # The worker said its gate passed. That is on record, and it is not what let it land.
    run = next((lander.path / ".rig/runs").glob("rig-*"))
    claims = json.loads((run / "task.json").read_text())["import"]
    assert claims["claims_gate_effect"] == "none"


def on_main(repo: Repo, **changes) -> None:
    """The shape a repository gets from `init`: straight onto the default branch, pushed."""
    repo.git("checkout", "-q", "main")
    repo.configure(branch="main", push="origin", **changes)


def host_main(host) -> list[str]:
    done = subprocess.run(["git", "log", "--reverse", "--format=%s", "start..main"], cwd=host.bare,
                          capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


def test_init_lands_on_the_default_branch_and_waits_for_the_grant(host):
    repo = host("a")
    repo.git("remote", "set-head", "origin", "main")
    done = repo.rig("autopilot", "init", "--check", "true", "--push", "origin")
    assert "nothing lands on main until a person allows it" in done.stdout, done.stderr
    doc = json.loads((repo.path / ".rig/autopilot.json").read_text())
    assert (doc["mode"], doc["branch"], doc["scope"]) == ("auto", "main", "all")
    repo.git("checkout", "-q", "main")
    assert "needs a person's grant" in repo.run()


def test_with_a_grant_work_reaches_the_remote_default_branch(host):
    repo = host("a")
    on_main(repo)
    repo.add("write docs/one.md one")
    repo.add("write docs/one.md two", "1")
    repo.run()
    assert host_main(host) == []
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.run()
    assert host_main(host) == ["write docs/one.md one", "write docs/one.md two"]
    repo.rig("autopilot", "revert", "2")
    assert host_main(host)[-1].startswith("Revert ")


def test_what_a_person_pushes_meanwhile_is_built_on_and_not_overwritten(host):
    """The project's check pushes from another clone the first time it runs, which is the
    longest and most likely moment for somebody else to land."""
    repo, other = host("a"), host("b")
    other.git("checkout", "-q", "main")
    script = (f"import pathlib,subprocess,os\n"
              f"flag=pathlib.Path({str(other.path / '.git/pushed')!r})\n"
              f"if pathlib.Path('docs/one.md').exists() and not flag.exists():\n"
              f"    flag.write_text('x')\n"
              f"    pathlib.Path({str(other.path / 'person.md')!r}).write_text('p')\n"
              f"    for a in (['add','-A'],['commit','-qm','a person'],['push','-q','origin','main']):\n"
              f"        subprocess.run(['git',*a],cwd={str(other.path)!r},check=True)\n")
    on_main(repo, check=[sys.executable, "-c", script])
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.add("write docs/one.md one")
    repo.run()
    assert host_main(host) == ["a person", "write docs/one.md one"]


def test_a_push_the_host_refuses_stops_the_loop_and_says_so(host):
    repo = host("a")
    hook = pathlib.Path(host.bare) / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho protected branch >&2\nexit 1\n")
    hook.chmod(0o755)
    on_main(repo, max_parallel=1)
    repo.rig("autopilot", "grant", "--branch", "main", "--scope", "all", "--days", "1")
    repo.add("write docs/one.md one")
    repo.add("write docs/two.md two")
    assert "the push was refused" in repo.run()
    assert repo.queue()["2"]["status"] == "queued"
    assert host_main(host) == []


def test_a_delivered_branch_that_moved_is_sent_back(host):
    lander, one = host("lander"), host("one")
    for repo in (lander, one):
        repo.configure()
    lander.rig("autopilot", "queue", "add", "write docs/one.md one")
    one.rig("autopilot", "work", "--worker", "one")
    one.git("checkout", "-q", "-B", "tmp")
    one.git("commit", "-q", "--allow-empty", "-m", "slipped in later")
    one.git("push", "-q", "-f", "origin", "tmp:claude/rig-1-1")
    assert "not at the commit that was delivered" in lander.rig("autopilot", "collect").stdout
    assert lander.landed() == []
