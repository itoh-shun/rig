"""design-content: a redesign may change how a screen looks, never what it says.

Each case below is a way a redesign quietly breaks a screen — two cards trade numbers, a
status flips, a link loses its target, a menu disappears behind CSS — and has to come back as
a difference. The other half matters as much: markup that only moved around the same content
must come back clean, or people learn to declare everything.
"""

import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

from rig_workbench import design_content as dc

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SAMPLE = REPO_ROOT / "docs" / "examples" / "design-rework"


def _found(before, after):
    return [(d["kind"], d["change"], d["before"], d["after"])
            for d in dc.differences(dc.inventory(before), dc.inventory(after))]


# ── 見た目だけの変更は、違いにならない ─────────────────────────────────────────


@pytest.mark.parametrize(("before", "after"), [
    ("<div>売上 <b>3</b> 件</div>", "<section><span>売上</span><strong>3 件</strong></section>"),
    ("<p>¥128,400</p>", "<p><small>¥</small>128,400</p>"),
    ("<p>貸し出し中の区画</p>", "<p>貸し出し<br>中の区画</p>"),
    ("<table><tr><td>A<td>3</table>", "<ul><li>A</li><li>3</li></ul>"),
    ('<a class="x" href="/a">開く</a>', '<a href="/a"><svg><path d="M0"/></svg><span>開く</span></a>'),
    ("<p>A</p><script>let n = 3</script><style>.a{}</style>", "<p>A</p>"),
])
def test_the_same_content_in_other_markup_is_the_same(before, after):
    assert _found(before, after) == []


# ── 静かに起きる取り違え ─────────────────────────────────────────────────────


def test_two_cards_that_trade_numbers_are_caught():
    # 出てくる数の集まりは同じ。並びを見ないと気付けない。
    found = _found("<p>入金</p><b>42</b><p>欠席</p><b>7</b>", "<p>入金</p><b>7</b><p>欠席</p><b>42</b>")
    assert found
    assert {change for _, change, _, _ in found} == {"moved"}


@pytest.mark.parametrize(("before", "after", "expected"), [
    ("<p>件数 3</p>", "<p>件数 1</p>", ("text", "changed", "3", "1")),
    ("<td>A</td><td>Cleared</td>", "<td>A</td><td>Overdue</td>", ("text", "changed", "Cleared", "Overdue")),
    ("<p>売上</p><p>前月比 5%</p>", "<p>売上</p>", ("text", "missing", "前月比5%", None)),
    ("<p>売上</p>", "<p>売上</p><p>好調です</p>", ("text", "added", None, "好調です")),
    ("<p>A</p><p>メニュー</p>", '<p>A</p><p style="display: none">メニュー</p>', ("text", "hidden", "メニュー", None)),
    ("<p>A</p><p>詳しく</p>", "<p>A</p><details><summary></summary><p>詳しく</p></details>", ("text", "hidden", "詳しく", None)),
])
def test_a_changed_lost_invented_or_hidden_text_is_caught(before, after, expected):
    assert _found(before, after) == [expected]


@pytest.mark.parametrize(("before", "after", "kind"), [
    ('<a href="/a">開く</a>', '<a href="/b">開く</a>', "link"),
    ('<a href="/a">開く</a>', "<span>開く</span>", "link"),
    ('<input name="q" required>', '<input name="q">', "field"),
    ('<input name="n" value="3">', '<input name="n" value="4">', "field"),
    ("<p>x</p><select name=s><option value=1>一<option value=2>二</select>", "<p>x</p><select name=s><option value=1>一</select>", "field"),
    ('<button data-testid="save">保存</button>', "<button>保存</button>", "test-id"),
    ('<button type="submit">保存</button>', '<button type="button">保存</button>', "button"),
    ('<form action="/save" method="post"><p>x</p></form>', '<form action="/save"><p>x</p></form>', "form"),
    ('<p>x</p><img alt="地図">', "<p>x</p><img>", "name"),
    ("<p>x</p><progress value=3 max=5></progress>", "<p>x</p><progress value=4 max=5></progress>", "meter"),
])
def test_a_lost_target_field_or_name_is_caught(before, after, kind):
    assert kind in {k for k, *_ in _found(before, after)}


def test_links_that_trade_targets_are_caught():
    assert _found('<a href="/a">A</a><a href="/b">B</a>', '<a href="/b">A</a><a href="/a">B</a>')


@pytest.mark.parametrize(("before", "after"), [
    ('<i title="遅れ"></i>A<i title="済み"></i>B', '<i title="済み"></i>A<i title="遅れ"></i>B'),
    ('<i title="遅れ"></i>A<i title="済み"></i>B', "<b>済み</b>A<b>遅れ</b>B"),
    ("<label>A</label><input name=a><label>B</label><input name=b>", "<label>A</label><input name=b><label>B</label><input name=a>"),
    ("<button data-testid=a>A</button><button data-testid=b>B</button>", "<button data-testid=b>A</button><button data-testid=a>B</button>"),
    ("<p>A<progress value=1></progress><p>B<progress value=2></progress>", "<p>A<progress value=2></progress><p>B<progress value=1></progress>"),
])
def test_marks_and_fields_that_trade_rows_are_caught(before, after):
    """同じものが同じ数だけある。どの行に付いているかだけが違う。"""
    assert _found(before, after)


def test_a_swap_is_still_caught_beside_an_added_field():
    found = _found("<p>A</p><input name=a><input name=b>", "<p>A</p><input name=c><input name=b><input name=a>")
    assert {(kind, change) for kind, change, *_ in found} == {("field", "added"), ("field", "moved")}


def test_a_heading_restyled_into_a_plain_box_is_caught():
    assert {k for k, *_ in _found("<h2>一覧</h2>", "<div>一覧</div>")} == {"heading"}


def test_a_visible_word_left_only_to_the_screen_reader_is_caught():
    assert _found("<p>A</p><b>遅れ</b>", '<p>A</p><i aria-label="遅れ"></i>') == [("text", "hidden", "遅れ", "遅れ")]


def test_an_unclosed_hidden_paragraph_does_not_swallow_the_next_one():
    assert dc.inventory("<p hidden>秘<p>見")["reading"] == [("見", "text")]


def test_a_closed_menu_may_open_but_not_vanish():
    closed = '<p>A</p><ul hidden><li>複製</li></ul>'
    assert ("hidden-text", "missing", "複製", None) in _found(closed, "<p>A</p>")
    assert _found(closed, "<p>A</p><ul><li>複製</li></ul>") == [("text", "added", None, "複製")]


def test_a_colour_only_status_given_its_word_is_one_difference():
    before = '<td>A</td><td><i role="img" aria-label="遅れ"></i></td>'
    assert _found(before, "<td>A</td><td><i aria-hidden=true></i>遅れ</td>") == [("name", "shown", "遅れ", "遅れ")]


def test_a_password_and_a_per_load_token_are_never_kept():
    held = json.dumps(dc.inventory('<p>x</p><input type="password" name="p" value="s3cret">'
                                   '<input type="hidden" name="csrf" value="t0ken">'))
    assert "s3cret" not in held
    assert "t0ken" not in held
    assert "csrf" in held


# ── 宣言と終了コード ─────────────────────────────────────────────────────────


@pytest.fixture
def screens(tmp_path):
    def write(before, after, changes=None):
        (tmp_path / "b.html").write_text(before, encoding="utf-8")
        (tmp_path / "a.html").write_text(after, encoding="utf-8")
        args = [str(tmp_path / "b.html"), str(tmp_path / "a.html")]
        if changes is not None:
            (tmp_path / "d.json").write_text(json.dumps({"changes": changes}), encoding="utf-8")
            args += ["--declared", str(tmp_path / "d.json")]
        return args
    return write


CHANGE = {"kind": "text", "change": "changed", "before": "3", "after": "1", "reason": "本人が直すと言った"}


def test_only_a_declared_change_with_a_reason_passes(screens, capsys):
    assert dc.main(screens("<p>件数 3</p>", "<p>件数 1</p>")) == 1
    assert "3 → 1" in capsys.readouterr().out
    assert dc.main(screens("<p>件数 3</p>", "<p>件数 1</p>", [CHANGE])) == 0
    assert "本人が直すと言った" in capsys.readouterr().out


def test_a_declaration_nothing_matches_fails(screens, capsys):
    """直し戻した後に残った宣言は、次に同じ所が壊れたときにそれを通してしまう。"""
    assert dc.main(screens("<p>件数 3</p>", "<p>件数 3</p>", [CHANGE])) == 1
    assert "実際には無い違い" in capsys.readouterr().out


def test_one_declaration_does_not_cover_two_changes(screens):
    pair = ("<p>A 3</p><p>B 3</p>", "<p>A 1</p><p>B 1</p>")
    assert dc.main(screens(*pair, [CHANGE])) == 1
    assert dc.main(screens(*pair, [{**CHANGE, "count": 2}])) == 0


@pytest.mark.parametrize("broken", [
    {**CHANGE, "reason": " "}, {**CHANGE, "kind": "色"}, {**CHANGE, "count": 0}, {**CHANGE, "count": True}, "3"])
def test_a_malformed_declaration_is_could_not_run(screens, broken):
    assert dc.main(screens("<p>件数 3</p>", "<p>件数 1</p>", [broken])) == 2


def test_an_empty_application_shell_is_not_reported_as_the_same(screens, capsys):
    shell = '<div id="root"></div><script src="/app.js"></script>'
    assert dc.main(screens(shell, shell)) == 2
    assert "中身が 1 つも取れない" in capsys.readouterr().err


def test_what_it_cannot_see_is_said_even_when_the_rest_is_the_same(screens, capsys):
    page = "<p>x</p><canvas></canvas>"
    assert dc.main(screens(page, page)) == 0
    out = capsys.readouterr().out
    assert "見ていない: canvas" in out
    assert "CSS のクラスで隠した所" in out


def test_the_result_and_the_listing_are_json(screens, capsys):
    before, after = screens("<p>件数 3</p>", "<p>件数 1</p>")
    assert dc.main([before, after, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["undeclared"][0]["before"] == "3"
    assert dc.main([before, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["numbers"] == 1


# ── ブラウザで取るときの関数 ───────────────────────────────────────────────────

FAKE_DOM = """
const el = (tag, style, attrs = {}, kids = [], props = {}) => {
  const node = { tag, style, attrs: {...attrs}, kids, ...props,
    getAttribute: (k) => k in node.attrs ? node.attrs[k] : null,
    setAttribute: (k, v) => { node.attrs[k] = String(v); }, removeAttribute: (k) => { delete node.attrs[k]; },
    matches: (s) => s.startsWith("input") ? tag === "input" && props.type !== "password" : s === tag,
    querySelectorAll: () => kids.flatMap((k) => [k, ...k.querySelectorAll()]) };
  kids.forEach((k) => { k.parentElement = node; });
  Object.defineProperty(node, "outerHTML", { get: () => `<${tag}${Object.entries(node.attrs).map(([k, v]) => ` ${k}="${v}"`).join("")}>`
    + (props.text || "") + kids.map((k) => k.outerHTML).join("") + (tag === "input" ? "" : `</${tag}>`) });
  return node;
};
const seen = { display: "block", visibility: "visible" }, veiled = { display: "block", visibility: "hidden" };
const body = el("body", seen, {}, [
  el("nav", { display: "none", visibility: "visible" }, {}, [], { text: "隠れたメニュー" }),
  el("div", veiled, {}, [el("p", seen, {}, [], { text: "見える" })], { text: "見えない" }),
  el("input", seen, { name: "q", value: "old" }, [], { type: "text", value: "typed" }),
  el("input", seen, { name: "p" }, [], { type: "password", value: "s3cret" })]);
const root = el("html", seen, {}, [body]);
globalThis.document = { documentElement: root, body };
globalThis.getComputedStyle = (node) => node.style;
const before = root.outerHTML;
const taken = eval("(" + require("fs").readFileSync(0, "utf8") + ")")();
console.log(JSON.stringify({ taken, restored: before === root.outerHTML }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_the_collector_marks_what_css_hides_and_puts_the_page_back(capsys):
    assert dc.main(["--collector"]) == 0
    run = subprocess.run(["node", "-e", FAKE_DOM], input=capsys.readouterr().out,
                         capture_output=True, text=True, encoding="utf-8", check=True)
    result = json.loads(run.stdout)
    held = dc.inventory(result["taken"])
    assert result["restored"]
    assert held["collected"]
    assert held["reading"] == [("見える", "text")]
    assert held["hidden"] == ["隠れたメニュー", "見えない"]
    assert [i.get("value") for i in held["items"]] == ["typed", None]
    assert "s3cret" not in result["taken"]


# ── 見本 ───────────────────────────────────────────────────────────────────


def _sample():
    spec = importlib.util.spec_from_file_location("design_rework_sample", SAMPLE / "make_sample.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_shipped_sample_is_what_its_script_writes():
    sample = _sample()
    assert (SAMPLE / "before.html").read_text(encoding="utf-8") == sample.page(0)
    assert (SAMPLE / "after.html").read_text(encoding="utf-8") == sample.page(sample.LAST)


def test_the_shipped_sample_keeps_its_content():
    run = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "design_content.py"), str(SAMPLE / "before.html"),
                          str(SAMPLE / "after.html"), "--declared", str(SAMPLE / "declared.json"), "--json"],
                         capture_output=True, text=True, encoding="utf-8", check=False)
    assert run.returncode == 0, run.stdout + run.stderr
    result = json.loads(run.stdout)
    assert result["before"]["numbers"] == result["after"]["numbers"] > 50
    assert len(result["declared"]) == 9


def test_only_icons_and_status_words_change_the_sample_and_only_in_their_stage():
    sample = _sample()
    first = dc.inventory(sample.page(0))
    counts = [len(dc.differences(first, dc.inventory(sample.page(stage)))) for stage in range(sample.LAST + 1)]
    assert counts == [0, 0, 0, 4, 4, 9, 9]


def test_the_two_added_stages_are_known_to_the_markup_command():
    from rig_workbench import design_markup as dm

    rules = (REPO_ROOT / "skills/engine/facets/knowledge/ui-rework-passes.md").read_text(encoding="utf-8")
    for letter, stage in (("C", 5), ("G", 6)):
        assert dm.RULE_STAGE[letter] == stage
        assert f"## 段 {stage}: {dm.STAGES[stage]}" in rules
        assert f"| {letter}1 " in rules
