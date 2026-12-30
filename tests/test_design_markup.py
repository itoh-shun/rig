"""design-markup: it draws what it was told, and refuses what the image contradicts.

The command judges nothing about a design. What it can get wrong is showing a person a
picture that says something the capture does not — a dimension line labelled 16 over a gap of
20, two kinds of fix in one image, a drawing passed off as a screen. Those are the refusals
pinned here, together with the one property a reader depends on: a mark is told apart by its
shape, not only by its colour.
"""

import copy
import json
import pathlib
import subprocess
import sys

import pytest

from rig_workbench import design_markup as dm

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SAMPLE = REPO_ROOT / "docs" / "examples" / "design-markup" / "review.json"

GAP = {"rule": "S1", "what": "見出しの下", "shape": "gap", "at": [50, 10, 50, 30],
       "now": 20, "to": 16, "status": "off", "where": "a.tsx:1"}


def _problems(mark, stage=1, size=(100, 100), scale=1):
    return dm.check_mark(mark, stage, size, scale, "x")


def test_a_mark_that_matches_the_image_has_no_problem():
    assert _problems(GAP) == []


@pytest.mark.parametrize(("change", "words"), [
    ({"now": 12}, "印の長さは 20px なのに"),
    ({"at": [50, 90, 50, 110]}, "外に出ている"),
    ({"at": [50, 10, 60, 30]}, "斜め"),
    ({"at": [50, 10, 50]}, "数 4 個"),
    ({"at": [50, 10, 50, True]}, "数 4 個"),
    ({"to": 20}, "外れではない"),
    ({"to": None}, "直す先"),
    ({"rule": "F1"}, "混ぜない"),
    ({"rule": None}, "混ぜない"),
    ({"status": "bad"}, "off・ok・ask"),
    ({"shape": "star"}, "shape"),
    ({"now": "広い"}, "数で書く"),
])
def test_a_mark_the_image_or_the_rules_contradict_is_refused(change, words):
    assert any(words in p for p in _problems({**GAP, **change})), _problems({**GAP, **change})


def test_the_scale_of_the_capture_is_taken_out_before_comparing():
    doubled = {**GAP, "at": [50, 10, 50, 50]}
    assert _problems(doubled, scale=2) == []
    assert _problems(doubled, scale=1) != []


def test_a_question_for_a_person_needs_no_target():
    assert _problems({**GAP, "rule": "I1", "shape": "box", "at": [1, 1, 9, 9], "now": "塗り",
                      "to": None, "status": "ask"}, stage=3) == []


def test_labels_drawn_on_the_image_stay_readable_without_a_japanese_font():
    assert dm.caption(GAP) == "20 > 16"
    assert dm.caption({**GAP, "status": "ok"}) == "20"
    assert dm.caption({**GAP, "now": "塗り", "status": "ask"}) == ""


def test_an_unreadable_spec_is_could_not_run(tmp_path, capsys):
    broken = tmp_path / "r.json"
    broken.write_text("{", encoding="utf-8")
    assert dm.main([str(broken), "--out", str(tmp_path / "out")]) == 2
    assert "JSON を読めない" in capsys.readouterr().err


def test_without_pillow_it_says_so_and_does_not_report_success(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "PIL", None)
    assert dm.main([str(SAMPLE), "--out", str(tmp_path / "out")]) == 2
    assert "Pillow が無い" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


# ── 画像を扱うもの ───────────────────────────────────────────────────────────


@pytest.fixture
def spec(tmp_path):
    image = pytest.importorskip("PIL.Image", reason="Pillow is the optional `design` extra")
    image.new("RGB", (100, 100), "white").save(tmp_path / "before.png")
    image.new("RGB", (100, 100), "white").save(tmp_path / "after.png")
    return {
        "screen": {"name": "一覧", "width": 100, "scale": 1, "source": "見本", "measured_by": "image"},
        "stages": [{"stage": 1, "before": "before.png", "marks": [GAP],
                    "after": {"image": "after.png", "kind": "sketch",
                              "marks": [{**GAP, "at": [50, 10, 50, 26], "now": 16, "to": None, "status": "ok"}]}}],
    }


def _run(spec, tmp_path, *extra):
    (tmp_path / "r.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return dm.main([str(tmp_path / "r.json"), "--out", str(tmp_path / "out"), *extra])


def test_it_writes_before_marked_after_and_one_page(spec, tmp_path):
    assert _run(spec, tmp_path) == 0
    assert {p.name for p in (tmp_path / "out").iterdir()} == {
        "stage-1-before.png", "stage-1-marked.png", "stage-1-after.png", "stage-1-compare.png", "review.html"}
    page = (tmp_path / "out" / "review.html").read_text(encoding="utf-8")
    assert "想像図（作図。実際の画面ではない）" in page
    assert "約 20" in page
    assert "a.tsx:1" in page
    assert 'src="http' not in page


def test_measured_values_are_not_called_approximate(spec, tmp_path):
    spec["screen"]["measured_by"] = "dom"
    assert _run(spec, tmp_path) == 0
    assert "約 20" not in (tmp_path / "out" / "review.html").read_text(encoding="utf-8")


def test_text_from_a_screen_cannot_become_markup(spec, tmp_path):
    spec["stages"][0]["marks"][0] = {**GAP, "what": "<script>x</script>"}
    assert _run(spec, tmp_path) == 0
    assert "<script>" not in (tmp_path / "out" / "review.html").read_text(encoding="utf-8")


def _drop_after(spec):
    del spec["stages"][0]["after"]


def _unlabelled_after(spec):
    spec["stages"][0]["after"]["kind"] = "real"


def _out_of_order(spec):
    later = copy.deepcopy(spec["stages"][0])
    later.update(stage=2, marks=[], after=None)
    spec["stages"].insert(0, later)


def _twice(spec):
    spec["stages"].append(copy.deepcopy(spec["stages"][0]))


@pytest.mark.parametrize(("break_it", "words"), [
    (_drop_after, "後の画像が無い"),
    (_unlabelled_after, "captured"),
    (_out_of_order, "1 → 4 の順"),
    (_twice, "part"),
])
def test_a_set_that_would_mislead_writes_nothing(spec, tmp_path, capsys, break_it, words):
    break_it(spec)
    assert _run(spec, tmp_path) == 1
    assert words in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_a_missing_after_with_a_reason_is_accepted_and_the_reason_is_shown(spec, tmp_path):
    del spec["stages"][0]["after"]
    spec["stages"][0]["after_missing"] = "画面を動かせない"
    assert _run(spec, tmp_path) == 0
    assert "画面を動かせない" in (tmp_path / "out" / "review.html").read_text(encoding="utf-8")


def test_a_missing_capture_is_could_not_run(spec, tmp_path, capsys):
    spec["stages"][0]["before"] = "nowhere.png"
    assert _run(spec, tmp_path) == 2
    assert "画像を読めない" in capsys.readouterr().err


def test_off_ok_and_ask_differ_without_colour(spec):
    """赤と緑を見分けにくい人にも、印の形だけで違いが伝わる。"""
    image = pytest.importorskip("PIL.Image")
    shapes = set()
    for status in dm.MARKS:
        pen = dm.Pen(image.new("RGB", (100, 60), "white"), 1, None)
        pen._tag(10, 10, "1", (0, 0, 0), status)
        shapes.add(pen.image.convert("1").tobytes())
    assert len(shapes) == len(dm.MARKS)


def test_two_labels_in_the_same_place_do_not_cover_each_other(spec):
    image = pytest.importorskip("PIL.Image")
    pen = dm.Pen(image.new("RGB", (200, 200), "white"), 1, None)
    pen._tag(10, 10, "1", (0, 0, 0), "off")
    pen._tag(12, 12, "2", (0, 0, 0), "off")
    first, second = pen.taken
    assert second[1] >= first[3]


def test_the_shipped_sample_still_draws(tmp_path):
    pytest.importorskip("PIL.Image")
    result = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "design_markup.py"), str(SAMPLE),
                             "--out", str(tmp_path / "out")], capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 0, result.stderr
    assert len(list((tmp_path / "out").glob("*-compare.png"))) == 3
