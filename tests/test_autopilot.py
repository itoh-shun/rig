"""The autopilot: it picks, runs and lands on its own, and every way it must not.

The loop is driven end to end through the real CLI on a real repository; only the model is a
stand-in (`fixtures/autopilot/fake_agent.py`). The refusals are where the value is: each test
below that ends in "nothing landed" is a door somebody would otherwise find open.
"""

import datetime
import json
import os
import pathlib
import subprocess
import sys

import pytest

from rig_workbench.autopilot import config, judge, scheduler, scope

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENT = f"{sys.executable} {REPO_ROOT / 'tests/fixtures/autopilot/fake_agent.py'} {{role}} {{persona}} {{prompt}}"
#: The project's check: nothing in the tree says BROKEN, and a.txt and b.txt are not both there.
CHECK = [sys.executable, "-c",
         "import pathlib,sys;t=[p for p in pathlib.Path('.').rglob('*') if p.is_file() and '.git' "
         "not in p.parts and '.rig' not in p.parts];"
         "sys.exit(any(b'BROKEN' in p.read_bytes() for p in t) or "
         "{'a.txt','b.txt'} <= {p.name for p in t})"]


class Repo:
    def __init__(self, path: pathlib.Path) -> None:
        self.path = path

    def git(self, *args: str, ok: bool = True) -> str:
        done = subprocess.run(["git", *args], cwd=self.path, capture_output=True, text=True,
                              check=False)
        assert done.returncode == 0 or not ok, done.stderr
        return done.stdout.strip()

    def rig(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        full = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "RIG_USER": "person", **(env or {})}
        return subprocess.run([sys.executable, "-m", "rig_workbench.cli", *args], cwd=self.path,
                              capture_output=True, text=True, env=full, check=False, timeout=300)

    def configure(self, **changes) -> None:
        doc = {"mode": "auto", "branch": "rig/auto", "check": CHECK, "provider": "cmd",
               "provider_cmd": AGENT, "limits": {"max_landings": 20}, **changes}
        path = self.path / ".rig" / "autopilot.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(doc, indent=1))

    def add(self, task: str, *deps: str) -> None:
        extra = [a for d in deps for a in ("--depends-on", d)]
        assert self.rig("queue", "add", task, *extra).returncode == 0

    def run(self, *args: str) -> str:
        done = self.rig("autopilot", "run", *args)
        assert "Traceback" not in done.stderr, done.stderr
        return done.stdout + done.stderr

    def landed(self) -> list[str]:
        """Subjects of what landed on top of the first commit, oldest first."""
        return self.git("log", "--reverse", "--format=%s", "start..HEAD").splitlines()

    def queue(self) -> dict[str, dict]:
        doc = json.loads((self.path / ".rig" / "queue.json").read_text())
        return {str(i["id"]): i for i in doc["items"]}

    def decisions(self) -> list[dict]:
        rows = json.loads(self.rig("wb", "decision", "list", "--json").stdout)
        return [d for d in rows["items"] if d["status"] == "open"]


def make_repo(path: pathlib.Path) -> Repo:
    path.mkdir(parents=True)
    repo = Repo(path)
    repo.git("init", "-q", "-b", "main")
    repo.git("config", "user.name", "t")
    repo.git("config", "user.email", "t@example.com")
    (path / "README.md").write_text("start\n")
    (path / ".gitignore").write_text(".rig/\n__pycache__/\n")
    repo.git("add", "-A")
    repo.git("commit", "-qm", "start")
    repo.git("tag", "start")
    repo.git("checkout", "-q", "-b", "rig/auto")
    return repo


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path / "clone")


# ── it goes round ───────────────────────────────────────────────────────────────────────────

def test_it_works_through_the_queue_and_lands_each_result(repo):
    repo.configure()
    for name in ("one", "two", "three", "four"):
        repo.add(f"write docs/{name}.md {name}")
    out = repo.run()
    assert "ended: nothing left to run" in out
    assert sorted(repo.landed()) == [f"write docs/{n}.md {n}" for n in ("four", "one", "three", "two")]
    assert repo.git("status", "--porcelain") == ""
    assert repo.git("rev-parse", "main") == repo.git("rev-parse", "start")


def test_a_dependent_item_runs_in_the_same_go_once_its_dependency_landed(repo):
    """What `queue go` cannot do: there, a dependency waits for a person to accept."""
    repo.configure()
    repo.add("write docs/base.md base")
    repo.add("write docs/base.md second", "1")
    repo.add("write docs/base.md third", "2")
    repo.run()
    assert (repo.path / "docs/base.md").read_text() == "base\nsecond\nthird\n"


def test_two_results_that_break_together_do_not_both_land(repo):
    """Each passes alone. The second is measured on top of the first, and goes to a person."""
    repo.configure()
    repo.add("write a.txt x")
    repo.add("write b.txt x")
    repo.run()
    assert len(repo.landed()) == 1
    assert [d["class"] for d in repo.decisions()] == ["policy_reserved"]
    assert "after 2 attempts" in repo.decisions()[0]["question"]


def test_a_conflict_is_sent_back_and_lands_on_the_second_attempt(repo):
    repo.configure()
    repo.add("write README.md left")
    repo.add("write README.md right")
    out = repo.run()
    assert "conflicts with work that landed meanwhile in: README.md" in out
    assert sorted((repo.path / "README.md").read_text().split()) == ["left", "right", "start"]


def test_a_retry_is_told_why_the_first_attempt_failed(repo):
    repo.configure()
    repo.add("once-broken docs/r.md")
    out = repo.run()
    assert "the check exited 1" in out
    assert (repo.path / "docs/r.md").read_text() == "ok\n"


def test_what_lands_is_the_task_this_run_registered_not_the_one_it_mentioned(repo):
    repo.configure()
    repo.add("write docs/liar.md x")
    repo.add("write docs/after.md x", "1")
    repo.run()
    assert "liar" in repo.queue()["1"]["task_id"]
    assert repo.landed() == ["write docs/liar.md x", "write docs/after.md x"]


def test_supervised_runs_but_lands_nothing(repo):
    repo.configure(mode="supervised")
    repo.add("write docs/one.md one")
    repo.run()
    assert repo.landed() == []
    assert repo.queue()["1"]["status"] == "done"


def test_manual_starts_nothing(repo):
    repo.configure(mode="manual")
    repo.add("write docs/one.md one")
    assert "next: #1" in repo.run()
    assert repo.queue()["1"]["status"] == "queued"


# ── who may let it land where ───────────────────────────────────────────────────────────────

def test_the_default_branch_needs_a_grant_and_a_grant_ends(repo):
    repo.git("checkout", "-q", "main")
    repo.configure(branch="main")
    repo.add("write docs/one.md one")
    assert "needs a person's grant" in repo.run()
    assert repo.landed() == []
    assert repo.rig("autopilot", "grant", "--branch", "main", "--scope", "safe",
                    "--days", "3").returncode == 0
    assert "none covers scope all" in repo.run(), "a safe grant must not cover everything"
    repo.configure(branch="main", scope="safe")
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]
    repo.rig("autopilot", "revoke")
    repo.add("write docs/two.md two")
    assert "needs a person's grant" in repo.run()


def test_scope_safe_holds_code_and_a_persons_answer_lands_it(repo):
    repo.configure(scope="safe")
    repo.add("write src/app.py x")
    repo.add("write docs/one.md one")
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]
    asked = repo.decisions()
    assert "more than documentation and tests: src/app.py" in asked[0]["question"]
    assert repo.rig("wb", "decision", "answer", asked[0]["id"], "--choose", "LAND").returncode == 0
    repo.run()
    assert repo.landed()[-1] == "write src/app.py x"
    assert "approved by a person" in repo.git("log", "-1", "--format=%B")


def test_protected_paths_are_held_in_every_scope_and_drop_takes_the_item_out(repo):
    repo.configure()
    repo.add("write .github/workflows/ci.yml x")
    repo.run()
    assert repo.landed() == []
    asked = repo.decisions()
    assert "protected paths: .github/workflows/ci.yml" in asked[0]["question"]
    repo.rig("wb", "decision", "answer", asked[0]["id"], "--choose", "DROP")
    repo.run()
    assert repo.queue()["1"]["status"] == "cancelled"
    assert "it ran" in repo.queue()["1"]["note"]
    assert repo.landed() == []


def test_the_autopilots_own_runs_cannot_answer_or_grant(repo):
    repo.configure()
    repo.add("write .github/x.yml x")
    repo.run()
    asked = repo.decisions()[0]["id"]
    inside = {"RIG_INVOKER": config.INVOKER}
    assert repo.rig("wb", "decision", "answer", asked, "--choose", "LAND", env=inside).returncode
    for args in (("grant", "--branch", "main", "--scope", "all", "--days", "3"), ("resume",),
                 ("init",)):
        assert repo.rig("autopilot", *args, env=inside).returncode == 2
    assert repo.decisions()[0]["id"] == asked


# ── stopping ────────────────────────────────────────────────────────────────────────────────

def test_a_run_that_edits_the_configuration_stops_the_loop(repo):
    repo.configure()
    repo.add("edit-config")
    repo.add("write docs/one.md one", "1")
    assert "autopilot.json changed while the loop was running" in repo.run()
    assert repo.landed() == []
    # The next start does not simply obey what the run wrote.
    assert "stopped: .rig/autopilot.json changed" in repo.run()
    assert repo.landed() == []


def test_a_run_that_writes_itself_a_grant_stops_the_loop(repo):
    repo.configure()
    repo.add("self-grant")
    assert "grants.json changed while the loop was running" in repo.run()
    assert repo.landed() == []


def test_stop_holds_until_a_person_resumes(repo):
    repo.configure()
    repo.add("write docs/one.md one")
    repo.rig("autopilot", "stop", "lunch")
    assert "stopped: lunch" in repo.run()
    assert repo.landed() == []
    repo.rig("autopilot", "resume")
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]


def test_failures_in_a_row_stop_everything(repo):
    repo.configure(max_parallel=1, limits={"max_consecutive_failures": 2, "max_attempts": 5})
    repo.add("fail")
    out = repo.run()
    assert "2 items in a row did not land" in out


def test_the_session_limit_is_not_exceeded(repo):
    repo.configure(max_parallel=1, limits={"max_sessions": 5})
    for n in range(4):
        repo.add(f"write docs/{n}.md x")
    out = repo.run()
    assert "limit: 5 sessions" in out and "sessions used 4" in out
    assert len(repo.landed()) == 2


def test_it_does_not_start_on_a_branch_that_fails_its_own_check(repo):
    (repo.path / "bad.txt").write_text("BROKEN")
    repo.git("add", "-A")
    repo.git("commit", "-qm", "bad")
    repo.configure()
    repo.add("write docs/one.md one")
    assert "does not pass its own check to begin with" in repo.run()
    assert repo.queue()["1"]["status"] == "queued"


def test_a_checkout_somebody_is_working_in_is_refused(repo):
    repo.configure()
    (repo.path / "README.md").write_text("half an edit")
    assert "uncommitted change" in repo.run()
    repo.git("checkout", "-q", "--", ".")
    repo.git("checkout", "-q", "main")
    assert "not rig/auto" in repo.run()


def test_revert_undoes_one_landing_and_stops(repo):
    repo.configure(max_parallel=1)
    repo.add("write docs/one.md one")
    repo.add("write docs/two.md two")
    repo.run()
    assert repo.rig("autopilot", "revert", "1").returncode == 0
    assert not (repo.path / "docs/one.md").exists() and (repo.path / "docs/two.md").exists()
    assert "stopped: #1 was reverted" in repo.run()


def test_an_item_left_running_by_a_crash_is_picked_up_again(repo):
    repo.configure()
    repo.add("write docs/one.md one")
    doc = json.loads((repo.path / ".rig/queue.json").read_text())
    doc["items"][0].update(status="running", run="1.1")
    (repo.path / ".rig/queue.json").write_text(json.dumps(doc))
    log = repo.path / ".rig/autopilot/log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"event": "dispatched", "item": "1"}) + "\n")
    repo.run()
    assert repo.landed() == ["write docs/one.md one"]


# ── the scheduler ───────────────────────────────────────────────────────────────────────────

def test_a_model_may_order_the_queue(repo):
    repo.configure(scheduler="model", max_parallel=1)
    for name in ("one", "two", "three"):
        repo.add(f"write docs/{name}.md {name}")
    repo.run()
    assert repo.landed()[0] == "write docs/three.md three"


def test_a_scheduler_that_invents_an_id_is_ignored(repo):
    repo.configure(scheduler="model", max_parallel=1)
    (repo.path / ".git/info/exclude").write_text("scheduler-answer.txt\n")
    (repo.path / "scheduler-answer.txt").write_text('{"orders": [{"id": "99", "why": "x"}]}')
    repo.add("write docs/one.md one")
    repo.add("write docs/two.md two")
    out = repo.run()
    assert "[schedule_fallback] the scheduler named '99'" in out
    assert repo.landed()[0] == "write docs/one.md one"


def _brief(*ids: str, slots: int = 2) -> dict:
    return scheduler.brief([{"id": i, "task": "t"} for i in ids], [], [], [], slots, 10)


@pytest.mark.parametrize("text", ["", "no", "{]}", '{"orders": 3}', '{"orders": []}',
                                  '{"orders": ["1"]}', '{"orders": [{"id": "1"}, {"id": "7"}]}'])
def test_an_answer_that_does_not_fit_the_brief_picks_nothing(text):
    ids, problem = scheduler.parse_orders(text, _brief("1", "2"))
    assert ids == [] and problem


def test_orders_are_cut_to_the_free_slots():
    text = '{"orders": [{"id": "3"}, {"id": "3"}, {"id": "1"}, {"id": "2"}]}'
    assert scheduler.parse_orders(text, _brief("1", "2", "3")) == (["3", "1"], "")


# ── small rules ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("doc", [
    [], {"mode": "yolo"}, {"extra": 1}, {"mode": "auto"}, {"check": "yarn test"},
    {"branch": "rig/rig-20260101-000000-x"}, {"branch": "-f"}, {"max_parallel": 0},
    {"limits": {"max_minutes": None}}, {"limits": {"max_minutes": True}}, {"limits": {"x": 1}},
])
def test_a_configuration_that_is_not_understood_is_refused(doc):
    with pytest.raises(config.ConfigError):
        config.parse(doc)


def test_the_default_is_supervised():
    assert config.parse({}).mode == "supervised"


@pytest.mark.parametrize("branch,operation", [
    ("rig/auto", config.OP_INTEGRATION), ("main", config.OP_DEFAULT),
    ("v1.4.2", config.OP_DEFAULT), ("feature/x", config.OP_DEFAULT), ("rig/", config.OP_DEFAULT)])
def test_a_branch_rig_does_not_know_counts_as_the_one_that_ships(branch, operation):
    assert config.Config(branch=branch).operation == operation


@pytest.mark.parametrize("until", ["", "not a time", "2020-01-01T00:00:00+00:00",
                                   "2999-01-01T00:00:00"])
def test_a_grant_whose_end_is_past_or_unreadable_covers_nothing(until):
    class Now:
        def now(self):
            return datetime.datetime.now(datetime.timezone.utc)
    row = {"operation": config.OP_DEFAULT, "branch": "main", "scope": "all", "until": until,
           "revoked": False}
    assert config.valid_grant([row], config.Config(branch="main"), Now()) is None


@pytest.mark.parametrize("path", [
    ".github/workflows/x.yml", "a/.rig/gates.json", "CLAUDE.md", "server/AGENTS.md", "db/migrations/1.sql",
    "schema/rds/V2__x.sql", "infra/main.tf", ".ENV", "certs/a.pem", ".Github/workflows/x.yml"])
def test_protected(path):
    assert scope.refusal([path], "all")


@pytest.mark.parametrize("path,held", [
    ("docs/a.md", False), ("tests/test_a.py", False), ("ui/src/A.test.tsx", False),
    ("src/a.py", True), ("requirements.txt", True), ("tests/conftest.py", True),
    ("docs.py", True)])
def test_safe(path, held):
    assert bool(scope.refusal([path], "safe")) is held


def test_a_criterion_answered_both_ways_is_not_answered():
    text = "CRITERION a: PASS - x\nCRITERION a: FAIL - y\nCRITERION b: WARN - z\nCRITERION c: PASS"
    assert judge.parse(text, ["a", "b"]) == {"b": ("warning", "z")}
