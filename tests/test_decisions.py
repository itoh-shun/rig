"""The decision inbox (`wb decision`, rig.decision-inbox/v1).

What is under test is narrower than "a list of questions": a question raised by a parallel
run must outlive the conversation it came from, hold exactly the queue items it names, and
release them only when a person has answered. Only a reversible choice proceeds on its own.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from rig_workbench.orchestrate import queueing
from rig_workbench.orchestrate.queueing import (_build_queue_task_prompt, _held_lines,
                                                _local_load, queue_add, resolve_dependencies)
from rig_workbench.orchestrate import decisions as dec

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _raise(root, *, klass="direction", blocks=(), question="v2 を分けるか", recommended="A"):
    return dec.raise_decision(root, question=question,
                              options=[{"key": "A", "label": "分ける"},
                                       {"key": "B", "label": "分けない"}],
                              recommended=recommended, klass=klass,
                              evidence=["呼び出し元 14 か所"], blocks_queue=blocks)


# ── 1. what a request must carry ─────────────────────────────────────────────
@pytest.mark.parametrize("kwargs, message", [
    ({"options": [{"key": "A", "label": "x"}]}, "at least two options"),
    ({"recommended": "C"}, "not one of the options"),
    ({"klass": "maybe"}, "class"),
    ({"question": "  "}, "question"),
    ({"options": [{"key": "A", "label": "x"}, {"key": "A", "label": "y"}]}, "twice"),
    ({"options": [{"key": "a b", "label": "x"}, {"key": "B", "label": "y"}]}, "option key"),
    ({"blocks_queue": ["abc"]}, "queue id"),
])
def test_a_request_without_a_real_choice_or_recommendation_is_refused(tmp_path, kwargs, message):
    args = {"question": "q", "options": [{"key": "A", "label": "x"}, {"key": "B", "label": "y"}],
            "recommended": "A", "klass": "direction"}
    args.update(kwargs)
    with pytest.raises(dec.DecisionError, match=message):
        dec.raise_decision(tmp_path, **args)
    assert not dec.ledger_path(tmp_path).exists()


def test_parse_option_requires_key_and_label():
    assert dec.parse_option("A=分ける") == {"key": "A", "label": "分ける"}
    with pytest.raises(dec.DecisionError):
        dec.parse_option("A")


# ── 2. triage ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("klass", ["direction", "irreversible", "policy_reserved", "unclassified"])
def test_only_reversible_proceeds_and_everything_else_waits(tmp_path, klass):
    assert _raise(tmp_path, klass=klass)["status"] == dec.OPEN


def test_a_reversible_choice_proceeds_on_the_recommendation_and_waits_for_review(tmp_path):
    st = _raise(tmp_path, klass="reversible")
    assert st["status"] == dec.AUTO_PROCEEDED
    assert st["choice"] == "A" and st["reviewed"] is False
    assert dec.inbox(tmp_path)["counts"]["awaiting_review"] == 1


# ── 3. answering ──────────────────────────────────────────────────────────────
def test_an_answer_is_recorded_once_and_a_second_is_refused(tmp_path):
    st = _raise(tmp_path)
    done = dec.answer(tmp_path, st["id"], choice="B", by="alice")
    assert done["status"] == dec.ANSWERED and done["choice"] == "B"
    assert done["answer"]["by"] == "alice"
    with pytest.raises(dec.DecisionError, match="answered"):
        dec.answer(tmp_path, st["id"], choice="A", by="bob")


def test_an_answer_must_name_an_option(tmp_path):
    st = _raise(tmp_path)
    with pytest.raises(dec.DecisionError, match="not an option"):
        dec.answer(tmp_path, st["id"], choice="Z")


def test_recommended_takes_the_recommendation(tmp_path):
    st = _raise(tmp_path, recommended="B")
    assert dec.answer(tmp_path, st["id"], recommended=True)["choice"] == "B"


def test_when_two_answers_race_the_first_in_the_ledger_stands(tmp_path):
    """Both appends land; the fold keeps the first and counts the other, never replacing it."""
    st = _raise(tmp_path)
    path = dec.ledger_path(tmp_path)
    for who, choice in (("alice", "A"), ("bob", "B")):
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"event": "answered", "id": st["id"], "at": "t", "choice": choice,
                                "by": who}) + "\n")
    final = dec.get(tmp_path, st["id"])
    assert final["choice"] == "A" and final["answer"]["by"] == "alice"
    assert final["late_answers"] == 1


def test_overriding_an_auto_proceeded_choice_is_visible(tmp_path):
    st = _raise(tmp_path, klass="reversible")
    after = dec.answer(tmp_path, st["id"], choice="B")
    assert after["status"] == dec.ANSWERED and after["overridden"] is True


def test_acknowledging_keeps_the_recommendation(tmp_path):
    st = _raise(tmp_path, klass="reversible")
    after = dec.acknowledge(tmp_path, st["id"], by="alice")
    assert after["status"] == dec.AUTO_PROCEEDED and after["reviewed"] is True
    assert dec.inbox(tmp_path)["items"] == []
    with pytest.raises(dec.DecisionError):
        dec.acknowledge(tmp_path, st["id"])


def test_only_an_open_decision_can_be_withdrawn(tmp_path):
    st = _raise(tmp_path)
    assert dec.withdraw(tmp_path, st["id"], note="不要")["status"] == dec.WITHDRAWN
    with pytest.raises(dec.DecisionError):
        dec.withdraw(tmp_path, st["id"])


def test_an_unknown_or_malformed_id_is_refused(tmp_path):
    with pytest.raises(dec.DecisionError, match="not a decision id"):
        dec.get(tmp_path, "../etc")
    with pytest.raises(dec.DecisionError, match="no decision"):
        dec.get(tmp_path, "d-00000000")


# ── 4. the inbox ──────────────────────────────────────────────────────────────
def test_the_inbox_puts_what_holds_the_most_work_first(tmp_path):
    one = _raise(tmp_path, blocks=[1], question="one")
    three = _raise(tmp_path, blocks=[1, 2, 3], question="three")
    _raise(tmp_path, klass="reversible", question="rev")
    report = dec.inbox(tmp_path)
    assert report["schema"] == dec.SCHEMA
    assert [s["id"] for s in report["items"][:2]] == [three["id"], one["id"]]
    assert report["items"][2]["status"] == dec.AUTO_PROCEEDED
    assert report["blocked_queue_items"] == ["1", "2", "3"]


def test_settled_decisions_appear_only_with_all(tmp_path):
    st = _raise(tmp_path)
    dec.answer(tmp_path, st["id"], choice="A")
    assert dec.inbox(tmp_path)["items"] == []
    assert [s["id"] for s in dec.inbox(tmp_path, include_all=True)["items"]] == [st["id"]]


def test_an_unreadable_line_is_reported_not_dropped_quietly(tmp_path):
    _raise(tmp_path)
    with dec.ledger_path(tmp_path).open("a", encoding="utf-8") as f:
        f.write("{not json\n")
        f.write(json.dumps({"event": "answered", "id": "d-ffffffff", "choice": "A"}) + "\n")
    report = dec.inbox(tmp_path)
    assert report["problems"] == {"unreadable_lines": 1, "orphan_events": 1}
    assert any("unreadable" in line for line in dec.render_human(report))


def test_the_human_view_marks_the_recommendation_and_says_when_nothing_waits(tmp_path):
    assert "nothing waits on you." in dec.render_human(dec.inbox(tmp_path))
    _raise(tmp_path, blocks=[4])
    text = "\n".join(dec.render_human(dec.inbox(tmp_path)))
    assert "* A: 分ける" in text and "holds: #4" in text


# ── 5. the queue holds and releases ───────────────────────────────────────────
@pytest.fixture
def queue_root(tmp_path, monkeypatch):
    """A scratch repository laid out as the real one is: `<root>/.rig/queue.json`, so the
    ledger beside it is `<root>/.rig/decisions.jsonl` and no other test can see it."""
    qpath = tmp_path / "repo" / ".rig" / "queue.json"
    (qpath.parent / "runs").mkdir(parents=True)
    monkeypatch.setattr(queueing, "QUEUE_PATH", qpath)
    assert queueing._decision_root() == tmp_path / "repo"
    return queueing._decision_root()


def _status(item_id):
    return next(it for it in _local_load()["items"] if str(it["id"]) == str(item_id))


def test_an_open_decision_holds_the_item_it_names_and_nothing_else(queue_root):
    a = queue_add("local", "api", {})
    b = queue_add("local", "ui", {})
    st = _raise(queue_root, blocks=[a["id"]])
    runnable, held = resolve_dependencies()
    assert [it["id"] for it in runnable] == [b["id"]]
    assert held[0]["id"] == a["id"] and st["id"] in held[0]["reason"]
    assert _status(a["id"])["status"] == "waiting"
    assert any("decision list" in line for line in _held_lines(held))
    assert not any("accept" in line.lower() and "depend" in line for line in _held_lines(held))


def test_an_answer_releases_the_item(queue_root):
    a = queue_add("local", "api", {})
    st = _raise(queue_root, blocks=[a["id"]])
    resolve_dependencies()
    dec.answer(queue_root, st["id"], choice="B")
    runnable, held = resolve_dependencies()
    assert [it["id"] for it in runnable] == [a["id"]] and held == []
    assert _status(a["id"])["status"] == "queued"


def test_a_reversible_decision_never_holds_the_queue(queue_root):
    a = queue_add("local", "api", {})
    _raise(queue_root, klass="reversible", blocks=[a["id"]])
    runnable, _ = resolve_dependencies()
    assert [it["id"] for it in runnable] == [a["id"]]


def test_a_withdrawn_decision_releases_the_item(queue_root):
    a = queue_add("local", "api", {})
    st = _raise(queue_root, blocks=[a["id"]])
    dec.withdraw(queue_root, st["id"])
    runnable, _ = resolve_dependencies()
    assert [it["id"] for it in runnable] == [a["id"]]


def test_a_run_that_raises_a_decision_waits_instead_of_failing(queue_root, monkeypatch):
    """The run ends on a question it may not answer. GO does not call that a failure, the
    item waits, and the resumed run is told the answer."""
    a = queue_add("local", "api", {})
    prompts = []

    def fake_provider(name, role, prompt, cfg, **kw):
        if role == "generator":
            prompts.append(prompt)
            if len(prompts) == 1:
                _raise(queue_root, blocks=[a["id"]])
            return 0, "STATUS: done"
        return 0, "VERDICT: PASS"

    monkeypatch.setattr(queueing, "run_provider", fake_provider)
    with pytest.raises(SystemExit) as first:
        queueing.cmd_queue(["go", "--provider", "mock"])
    assert first.value.code == 0
    assert _status(a["id"])["status"] == "waiting"
    assert f"queue item #{a['id']}" in prompts[0] and "--blocks-queue" in prompts[0]

    open_id = dec.inbox(queue_root)["items"][0]["id"]
    dec.answer(queue_root, open_id, choice="B")
    with pytest.raises(SystemExit) as second:
        queueing.cmd_queue(["go", "--provider", "mock"])
    assert second.value.code == 0
    assert _status(a["id"])["status"] == "done"
    assert "Decisions already made" in prompts[1] and "-> B (分けない)" in prompts[1]


def test_the_prompt_without_a_queue_id_is_unchanged():
    assert "decision" not in _build_queue_task_prompt("x", "rig")


# ── 6. the command ────────────────────────────────────────────────────────────
def _git_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@e",
                    "commit", "-q", "--allow-empty", "-m", "i"], check=True)
    return tmp_path


def _wb(root, *argv):
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "RIG_USER": "alice"}
    return subprocess.run([sys.executable, "-m", "rig_workbench.cli", "wb", "decision", *argv],
                          cwd=root, env=env, capture_output=True, text=True, timeout=60)


def test_the_command_raises_lists_and_answers(tmp_path):
    root = _git_repo(tmp_path)
    raised = _wb(root, "raise", "--question", "v2 を分けるか", "--option", "A=分ける",
                 "--option", "B=分けない", "--recommend", "A", "--class", "direction", "--json")
    assert raised.returncode == 0, raised.stderr
    did = json.loads(raised.stdout)["id"]
    listed = json.loads(_wb(root, "list", "--json").stdout)
    assert listed["schema"] == "rig.decision-inbox/v1" and listed["counts"]["open"] == 1
    answered = _wb(root, "answer", did, "--choose", "B")
    assert answered.returncode == 0 and f"{did}: answered → B" in answered.stdout
    again = _wb(root, "answer", did, "--choose", "A")
    assert again.returncode != 0 and "answered" in (again.stdout + again.stderr)
    audit = (root / ".rig" / "audit.jsonl").read_text(encoding="utf-8")
    assert '"decision_answer"' in audit and '"by": "alice"' in audit


def test_the_command_requires_a_choice_and_one_id_for_choose(tmp_path):
    root = _git_repo(tmp_path)
    assert _wb(root, "answer", "d-00000000").returncode != 0
    assert _wb(root, "answer", "d-00000000", "d-11111111", "--choose", "A").returncode != 0


# ── 7. Mission Control ────────────────────────────────────────────────────────
def test_mission_control_builds_only_validated_argv():
    from rig_workbench import mission_server as ms
    assert ms.decision_argv("answer", {"choice": "B"}, "d-0123abcd") == [
        "wb", "decision", "answer", "d-0123abcd", "--choose", "B"]
    assert ms.decision_argv("answer", {"recommended": True}, "d-0123abcd")[-1] == "--recommended"
    assert ms.decision_argv("answer-recommended", {"ids": ["d-0123abcd", "d-89abcdef"]}) == [
        "wb", "decision", "answer", "d-0123abcd", "d-89abcdef", "--recommended"]
    for bad in ({"choice": "--force"}, {"choice": "a b"}, {}):
        with pytest.raises(ValueError):
            ms.decision_argv("answer", bad, "d-0123abcd")
    with pytest.raises(ValueError):
        ms.decision_argv("answer", {"choice": "A"}, "../x")
    with pytest.raises(ValueError):
        ms.decision_argv("answer-recommended", {"ids": []})
    with pytest.raises(ValueError):
        ms.decision_argv("answer-recommended", {"ids": ["all"]})


def test_the_page_renders_the_inbox_with_escaped_text():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from rig_workbench.mission_ui import JS_TEMPLATE
    decisions = {"counts": {"open": 1, "awaiting_review": 0}, "blocked_queue_items": ["3"],
                 "items": [{"id": "d-0123abcd", "status": "open", "class": "direction",
                            "question": "<img src=x onerror=alert(1)>", "recommended": "A",
                            "options": [{"key": "A", "label": "<b>分ける</b>"},
                                        {"key": "B", "label": "分けない"}],
                            "evidence": ["<script>"], "blocks_queue": ["3"], "choice": None}]}
    snapshot = {"operations": {"tasks_active": 0, "tasks_total": 0, "gate_counts": {}},
                "production": {"incident_rate_pct": None, "incidents": 0, "outcomes_recorded": 0,
                               "outcome_coverage_pct": None, "accepted_tasks": 0},
                "core": [], "live": {"tasks": [], "task_types": []},
                "jobs": {"worker": {}, "items": [], "counts": {}, "providers": []},
                "decisions": decisions}
    harness = r"""
const payload=__PAYLOAD__;const elements=new Map();
function element(){return {innerHTML:'',textContent:'',value:'',dataset:{},hidden:false,classList:{add(){},remove(){}}};}
global.document={querySelector(q){if(!elements.has(q))elements.set(q,element());return elements.get(q);},querySelectorAll(){return [];}};
global.fetch=async()=>({ok:true,status:200,json:async()=>payload});
global.confirm=()=>false;global.setInterval=()=>0;
__PAGE_JS__
setImmediate(()=>process.stdout.write(JSON.stringify({html:document.querySelector('#decisions').innerHTML,badge:document.querySelector('#decision-count').textContent})));
"""
    script = harness.replace("__PAYLOAD__", json.dumps(snapshot)).replace(
        "__PAGE_JS__", JS_TEMPLATE.replace("__CSRF__", json.dumps("t")))
    proc = subprocess.run([node, "-"], input=script, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert "<img" not in out["html"] and "&lt;img" in out["html"]
    assert "<script>" not in out["html"] and "&lt;b&gt;" in out["html"]
    assert "★ A:" in out["html"] and "holds #3" in out["html"]
    assert out["badge"] == "1"


def test_the_snapshot_carries_the_inbox(tmp_path, monkeypatch):
    from rig_workbench import mission_server
    from rig_workbench.orchestrate import config
    monkeypatch.setattr(config, "GLOBAL_RUNS_PATH", tmp_path / "none.jsonl")
    root = _git_repo(tmp_path / "repo")
    _raise(root)
    snap = mission_server.live_snapshot(root)
    assert snap["decisions"]["counts"]["open"] == 1
