"""design_content — 作り替えの前と後で、画面の中身が同じかを照合する。

見た目を作り替えると、カードの題が隣と入れ替わる、状態の語が変わる、「3」が「1」になる、
リンクの先が落ちる、といったことが静かに起きます。目で見比べると、きれいになった方を信じます。
このコマンドは、前と後の HTML から中身を書き出して突き合わせます。

    rig-wb design-content before.html after.html
    rig-wb design-content before.html                      # 前だけ。中身の一覧を出す
    rig-wb design-content before.html after.html --declared changes.json --json
    rig-wb design-content --collector                      # ブラウザで HTML を取るときの関数を出す

比べるもの:

    - 見えている文字と数、読み上げの名前（aria-label・alt・title）。**読む順のまま 1 本の列にして**比べるので、
      2 つのカードの数や、2 つの行の色の印が入れ替わっても出る
    - 見出し、リンクの先、ボタン、入力欄（名前・種類・値・選択肢・必須など）、フォームの送り先、
      テスト用の ID、進みぐあいの値。それぞれの並び順も見る
    - 隠してある文字（閉じたメニューなど）。無くなったものと、見えていたのに隠れたもの

違いは「変えた」と書いて理由を添えたもの（--declared）だけが通ります。書いたのに実際には
無い違いも落とします。古い宣言が、次の事故を隠すからです。

**見られないもの。** 描画も JavaScript の実行もしません。canvas・画像・iframe の中の数、
addEventListener で付けた動き、撮っていない状態、画面の外や透明で見えない所、
読み上げから外した所（aria-hidden）は分かりません。
CSS のクラスで隠した所は、--collector の関数で取った HTML でだけ見分けられます。

終了コード:

    0   中身が同じ。または、違いがすべて宣言してある。
    1   宣言していない違いか、実際には無い宣言がある。
    2   動かせなかった（ファイルを読めない / 中身が 1 つも取れない / 宣言の形が違う）。
"""
from __future__ import annotations

import argparse
import collections
import difflib
import json
import re
import unicodedata
from html.parser import HTMLParser

from .ports import Presenter
from .ports.local import CONSOLE

SCHEMA = "rig.design-content/v1"
COLLECTED = "data-rig-collected"
HIDDEN = "data-rig-hidden"

# ブラウザの中で動かし、CSS で隠れた所に印を付けた HTML を返す。画面は元に戻す。
COLLECTOR = """() => {
  const root = document.documentElement;
  const undo = [];
  const set = (el, name, value) => {
    const old = el.getAttribute(name);
    undo.push(() => old === null ? el.removeAttribute(name) : el.setAttribute(name, old));
    if (value === null) el.removeAttribute(name); else el.setAttribute(name, value);
  };
  try {
    set(root, "data-rig-collected", "1");
    for (const el of document.body.querySelectorAll("*")) {
      const style = getComputedStyle(el);
      if (style.display === "none") set(el, "data-rig-hidden", "tree");
      else if (style.visibility !== "visible") set(el, "data-rig-hidden", "self");
      else if (style.visibility === "visible" && el.parentElement
               && getComputedStyle(el.parentElement).visibility !== "visible") set(el, "data-rig-hidden", "no");
      if (el.matches("input:not([type=password]):not([type=file])")) {
        if (el.type === "checkbox" || el.type === "radio") set(el, "checked", el.checked ? "" : null);
        else set(el, "value", el.value);
      }
      if (el.matches("option")) set(el, "selected", el.selected ? "" : null);
      if (el.matches("textarea")) set(el, "data-rig-value", el.value);
    }
    return "<!DOCTYPE html>" + root.outerHTML;
  } finally {
    undo.reverse().forEach((back) => back());
  }
}"""

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "template", "noscript", "head"}
UNSEEN = {"canvas": "canvas の中の図と数", "iframe": "iframe の中", "img": "画像の中の文字と数",
          "video": "動画の中", "object": "object の中", "embed": "embed の中"}
# 終わりのタグを省ける要素。同じ仲間が来たら、囲み（値の右）を越えない範囲で閉じる。
IMPLIED = {"li": ({"li"}, {"ul", "ol", "menu"}), "option": ({"option"}, {"select", "datalist"}),
           "td": ({"td", "th"}, {"table"}), "th": ({"td", "th"}, {"table"}),
           "tr": ({"tr"}, {"table"}), **{tag: ({"p"}, {"button", "td", "th", "table"}) for tag in (
               "p", "div", "ul", "ol", "dl", "table", "form", "section", "article", "aside", "header", "footer", "nav",
               "main", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "pre", "fieldset", "details", "figure", "blockquote")},
           "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"})}
FIELD_KEYS = ("name", "type", "value", "placeholder", "required", "readonly", "disabled", "checked", "multiple",
              "min", "max", "step", "minlength", "maxlength", "pattern", "accept", "autocomplete", "for", "list")
FLAGS = {"required", "readonly", "disabled", "checked", "multiple", "selected", "open"}
KINDS = {"text": "文字と数", "name": "読み上げの名前", "hidden-text": "隠してある文字", "heading": "見出し", "link": "リンク", "button": "ボタン", "field": "入力欄",
         "form": "フォーム", "test-id": "テスト用の ID", "meter": "進みぐあいの値"}
CHANGES = {"missing": "無くなった", "added": "増えた", "changed": "変わった", "moved": "順番が変わった",
           "hidden": "見えなくなった", "shown": "見える文字になった"}
# 数は 1 つの塊、英字の語も 1 つの塊、ほか（日本語や記号）は 1 文字ずつ。囲み方を変えても同じ並びになる。
TOKEN = re.compile(r"\d+(?:[.,:/\-]\d+)*|[A-Za-z\u00c0-\u024f\u0370-\u052f]+|\S")


class Unusable(Exception):
    """動かせない。中身が違うこととは分ける。"""


def _flat(text: str) -> str:
    return " ".join(text.split())


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text)


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.runs: list[tuple[str, str]] = []  # （文字列, "text" か "name"）。読む順
        self.hidden: list[str] = []
        self.items: list[dict] = []
        self.unseen: collections.Counter = collections.Counter()
        self.collected = False

    # ── 木をたどる ──
    def _state(self) -> dict:
        return self.stack[-1] if self.stack else {"tag": "", "skip": False, "gone": False, "faint": False, "item": None}

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = {k: ("" if v is None else v) for k, v in attrs}
        if tag in IMPLIED:
            self._close_implied(*IMPLIED[tag])
        if tag == "html":
            self.collected = COLLECTED in values
        up = self._state()
        style = re.sub(r"\s", "", values.get("style", "").lower())
        mark = values.get(HIDDEN)
        # 閉じた details は、見出し（summary）だけが見えている。
        folded = up["tag"] == "details" and up.get("closed") and tag != "summary"
        gone = up["gone"] or "hidden" in values or "display:none" in style or mark == "tree" or bool(folded)
        faint = up["faint"]
        if "visibility:hidden" in style or mark == "self":
            faint = True
        elif "visibility:visible" in style or mark == "no":
            faint = False
        state = {"tag": tag, "skip": up["skip"] or tag in SKIP, "gone": gone, "faint": faint, "item": up["item"],
                 "closed": tag == "details" and "open" not in values}
        if not state["skip"]:
            item = self._item(tag, values, gone or faint)
            if item is not None:
                self.items.append(item)
                if "text" in item:
                    state["item"] = item
        if tag not in VOID:
            self.stack.append(state)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self.handle_starttag(tag, attrs)
        # HTML では `<div/>` は閉じない。閉じるのは SVG などの外来の要素だけ。
        if tag not in VOID and any(s["tag"] in ("svg", "math") for s in self.stack):
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                return

    def _close_implied(self, siblings: set, walls: set) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] in walls:
                return
            if self.stack[index]["tag"] in siblings:
                del self.stack[index:]
                return

    # ── 中身を拾う ──
    def _item(self, tag: str, values: dict, hidden: bool) -> dict | None:
        def keep(*keys: str) -> dict:
            return {k: (True if k in FLAGS else _flat(values[k])) for k in keys if k in values}

        for key in ("data-testid", "data-test", "data-test-id", "data-cy"):
            if values.get(key):
                self.items.append({"kind": "test-id", key: values[key]})
        for key in ("aria-label", "alt", "title"):
            if _flat(values.get(key, "")):
                self.hidden.append(_flat(values[key])) if hidden else self.runs.append((_flat(values[key]), "name"))
        if tag in UNSEEN and not hidden:
            self.unseen[tag] += 1
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            return {"kind": "heading", "level": int(tag[1]), "text": ""}
        if tag in ("a", "area") and "href" in values:
            return {"kind": "link", **keep("href", "target", "download"), "text": ""}
        if tag == "button" or (tag == "input" and values.get("type", "").lower() in ("submit", "button", "reset")):
            item = {"kind": "button", **keep("type", "name", "value", "disabled", "onclick", "formaction"), "text": ""}
            return item
        if tag in ("input", "textarea", "select"):
            item = {"kind": "field", "tag": tag, **keep(*FIELD_KEYS)}
            # 合言葉は残さない。隠した欄の値は、読み込むたびに変わる印（CSRF など）なので比べない。
            if values.get("type", "").lower() in ("password", "hidden"):
                item.pop("value", None)
            if tag == "select":
                item["options"] = []
            if tag == "textarea":
                item["value"] = _flat(values.get("data-rig-value", ""))
            return item
        if tag == "form":
            return {"kind": "form", **keep("action", "method", "onsubmit")}
        if tag in ("progress", "meter", "data", "time"):
            item = {"kind": "meter", "tag": tag, **keep("value", "max", "min", "datetime")}
            return item if len(item) > 2 else None
        if tag == "option":
            field = next((i for i in reversed(self.items) if "options" in i), None)
            if field is not None:
                field["options"].append({**keep("value", "disabled", "selected"), "text": ""})
        return None

    def handle_data(self, data: str) -> None:
        state = self._state()
        text = _flat(data)
        if not text or state["skip"]:
            return
        tags = [s["tag"] for s in self.stack]
        if "select" in tags:
            field = next((i for i in reversed(self.items) if "options" in i), None)
            if field and field["options"]:
                field["options"][-1]["text"] = _flat(field["options"][-1]["text"] + " " + text)
            return
        if "textarea" in tags:
            if not self.items[-1].get("value"):
                self.items[-1]["value"] = text
            return
        for owner in {id(s["item"]): s["item"] for s in self.stack if s["item"] is not None}.values():
            owner["text"] = _flat(owner["text"] + " " + text)
        if state["gone"] or state["faint"]:
            self.hidden.append(text)
        else:
            self.runs.append((text, "text"))


def inventory(source: str) -> dict:
    """HTML から中身を書き出す。順番は読む順。"""
    parser = _Collector()
    parser.feed(source)
    parser.close()
    return {"schema": SCHEMA, "collected": parser.collected, "reading": parser.runs, "hidden": parser.hidden,
            "items": parser.items, "unseen": dict(parser.unseen)}


def _split(runs: list) -> list[tuple[str, int]]:
    return [(token, index) for index, (run, _) in enumerate(runs) for token in tokens(run)]


def _pieces(found: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """続いた塊を、元の文字列ごとにまとめ直す。"""
    grouped: list[tuple[str, int]] = []
    for token, index in found:
        if grouped and grouped[-1][1] == index:
            glue = " " if token[0].isascii() and grouped[-1][0][-1].isascii() and token[0].isalnum() else ""
            grouped[-1] = (grouped[-1][0] + glue + token, index)
        else:
            grouped.append((token, index))
    return grouped


def _near(runs: list, index: int) -> str:
    return " / ".join(run for run, _ in runs[max(0, index - 1):index + 2])


def _reading_differences(before: list, after: list) -> list[dict]:
    """文字と読み上げの名前を、読む順の 1 本の列として比べる。

    名前も同じ列に入れるのは、色の丸のような「文字の無い印」がどの行のものかを、並びで確かめるため。"""
    old, new = _split(before), _split(after)
    words = [t for t, _ in old], [t for t, _ in new]
    blocks = ([("equal", 0, len(old), 0, len(new))] if words[0] == words[1]
              else difflib.SequenceMatcher(None, *words, autojunk=False).get_opcodes())
    gone: list[dict] = []
    came: list[dict] = []
    result: list[dict] = []
    for op, a1, a2, b1, b2 in blocks:
        if op == "equal":
            turned: dict[str, list] = {"shown": [], "hidden": []}
            for (token, i), (_, j) in zip(old[a1:a2], new[b1:b2], strict=True):
                if before[i][1] != after[j][1]:
                    turned["shown" if after[j][1] == "text" else "hidden"].append((token, i))
            for change, found in turned.items():
                result += [{"kind": "name" if change == "shown" else "text", "change": change, "before": text,
                            "after": text, "near": _near(before, index)} for text, index in _pieces(found)]
            continue
        left, right = _pieces(old[a1:a2]), _pieces(new[b1:b2])
        pair = len(left) == len(right)
        for side, runs, pieces in ((gone, before, left), (came, after, right)):
            side += [{"text": text, "kind": runs[index][1], "near": _near(runs, index), "slot": (a1, spot) if pair else None}
                     for spot, (text, index) in enumerate(pieces)]
    for change, same in (("moved", lambda x, y: x["text"] == y["text"]),
                         ("changed", lambda x, y: x["slot"] is not None and x["slot"] == y["slot"])):
        for left in list(gone):
            twin = next((c for c in came if c["kind"] == left["kind"] and same(left, c)), None)
            if twin is not None:
                gone.remove(left)
                came.remove(twin)
                near = f"{left['near']} → {twin['near']}" if change == "moved" else left["near"]
                result.append({"kind": left["kind"], "change": change, "before": left["text"], "after": twin["text"],
                               "near": near})
    result += [{"kind": g["kind"], "change": "missing", "before": g["text"], "after": None, "near": g["near"]} for g in gone]
    result += [{"kind": c["kind"], "change": "added", "before": None, "after": c["text"], "near": c["near"]} for c in came]
    return result


def _words(text: str) -> str:
    """操作の名前から空白と絵文字を除く。絵文字の違いは「文字と数」で 1 度だけ出す。"""
    return "".join(c for c in text if not c.isspace() and unicodedata.category(c) not in ("So", "Mn", "Cf"))


def _label(item: dict) -> str:
    """報告に出す 1 行。宣言にはこの文字列をそのまま写す。"""
    shown = {k: (_words(v) if k == "text" else v) for k, v in item.items() if k != "kind" and v not in ("", [])}
    return json.dumps(shown, ensure_ascii=False, sort_keys=True)


def _item_differences(before: list[str], after: list[str], kind: str) -> list[dict]:
    left, right = collections.Counter(before), collections.Counter(after)
    found = [{"kind": kind, "change": "missing", "before": x, "after": None, "near": ""} for x in (left - right).elements()]
    found += [{"kind": kind, "change": "added", "before": None, "after": x, "near": ""} for x in (right - left).elements()]
    # 順番は、両方にあるものだけで比べる。増減を宣言したときに、一緒に起きた入れ替わりを見落とさない。
    shared = []
    for side, extra in ((before, left - right), (after, right - left)):
        shared.append([x for x in side if not extra[x] or extra.subtract([x])])
    for op, a1, a2, _, _ in difflib.SequenceMatcher(None, *shared, autojunk=False).get_opcodes():
        if op in ("delete", "replace"):
            found += [{"kind": kind, "change": "moved", "before": x, "after": x, "near": ""} for x in shared[0][a1:a2]]
    return found


def differences(before: dict, after: dict) -> list[dict]:
    found = _reading_differences(before["reading"], after["reading"])
    # 隠してある文字は順番を見ない。後で見えるようになったものは、上の「増えた」に出る。
    tucked = {"".join(run.split()) for run in after["hidden"]}
    for entry in found:
        if entry["change"] == "missing" and "".join(entry["before"].split()) in tucked:
            entry["change"] = "hidden"
    kept = collections.Counter(after["hidden"] + [run for run, _ in after["reading"]])
    for text in (collections.Counter(before["hidden"]) - kept):
        found.append({"kind": "hidden-text", "change": "missing", "before": text, "after": None, "near": ""})
    for kind in KINDS:
        found += _item_differences(*([_label(i) for i in side["items"] if i["kind"] == kind] for side in (before, after)), kind)
    return found


def read_inventory(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            found = inventory(handle.read())
    except (OSError, UnicodeDecodeError) as exc:
        raise Unusable(f"読めない: {path}: {exc}") from exc
    if not found["reading"] and not found["items"]:
        raise Unusable(f"中身が 1 つも取れない: {path}（描画した後の HTML を渡す。アプリの入口の HTML は空のことがある）")
    return found


def read_declared(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Unusable(f"宣言を読めない: {path}: {exc}") from exc
    listed = data.get("changes") if isinstance(data, dict) else None
    if not isinstance(listed, list):
        raise Unusable(f'宣言の形が違う: {path}: {{"changes": [...]}} と書く')
    for index, entry in enumerate(listed, 1):
        if not isinstance(entry, dict) or entry.get("kind") not in KINDS or entry.get("change") not in CHANGES:
            raise Unusable(f"宣言 {index}: kind と change を、報告に出たとおりに書く")
        if not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
            raise Unusable(f"宣言 {index}: reason（変えた理由）が無い")
        times = entry.get("count", 1)
        if not isinstance(times, int) or isinstance(times, bool) or times < 1:
            raise Unusable(f"宣言 {index}: count（同じ違いの数）は 1 以上の整数")
    return [entry for entry in listed for _ in range(entry.get("count", 1))]


def settle(found: list[dict], declared: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """違いを、宣言済み・宣言なしに分ける。相手の無い宣言も返す。"""
    def key(entry: dict) -> tuple:
        return entry["kind"], entry["change"], entry.get("before"), entry.get("after")

    left = list(found)
    agreed, stale = [], []
    for entry in declared:
        match = next((f for f in left if key(f) == key(entry)), None)
        if match is None:
            stale.append(entry)
        else:
            left.remove(match)
            agreed.append({**match, "reason": entry["reason"]})
    return left, agreed, stale


def counts(found: dict) -> dict:
    texts = [run for run, origin in found["reading"] if origin == "text"]
    numbers = sum(t[0].isdigit() for run in texts for t in tokens(run))
    tally = collections.Counter(i["kind"] for i in found["items"])
    return {"text": len(texts), "name": len(found["reading"]) - len(texts), "numbers": numbers, "hidden-text": len(found["hidden"]),
            **{k: tally[k] for k in KINDS if tally[k]}}


def _describe(entry: dict) -> str:
    parts = [f"{KINDS[entry['kind']]}が{CHANGES[entry['change']]}:"]
    if entry["change"] == "changed":
        parts.append(f"{entry['before']} → {entry['after']}")
    else:
        parts.append(str(entry["before"] if entry["before"] is not None else entry["after"]))
    if entry.get("near"):
        parts.append(f"（{entry['near']}）")
    return " ".join(parts)


def _limits(*sides: dict) -> list[str]:
    notes = [f"見ていない: {UNSEEN[tag]}（{max(s['unseen'].get(tag, 0) for s in sides)} か所）"
             for tag in UNSEEN if any(s["unseen"].get(tag) for s in sides)]
    if not all(s["collected"] for s in sides):
        notes.append("見ていない: CSS のクラスで隠した所（--collector の関数で取った HTML なら見分けられる）")
    return notes


def main(argv: list[str] | None = None, *, out: Presenter = CONSOLE) -> int:
    parser = argparse.ArgumentParser(prog="rig-wb design-content", description="作り替えの前と後で中身が同じかを照合する")
    parser.add_argument("before", nargs="?", help="前の画面の HTML（描画した後のもの）")
    parser.add_argument("after", nargs="?", help="後の画面の HTML。省くと前の中身の一覧だけを出す")
    parser.add_argument("--declared", help="変えると決めた所を理由つきで書いた JSON")
    parser.add_argument("--json", action="store_true", help="結果を JSON で出す")
    parser.add_argument("--collector", action="store_true", help="ブラウザで HTML を取るときの関数を出して終わる")
    args = parser.parse_args(argv)
    if args.collector:
        out.out(COLLECTOR)
        return 0
    if not args.before:
        out.err("動かせない: 前の画面の HTML を渡す")
        return 2
    try:
        before = read_inventory(args.before)
        if not args.after:
            result = {**before, "counts": counts(before)}
            code, lines = 0, [f"{KINDS.get(k, '数')}: {v}" for k, v in result["counts"].items()]
            lines += _limits(before)
        else:
            after = read_inventory(args.after)
            declared = read_declared(args.declared) if args.declared else []
            left, agreed, stale = settle(differences(before, after), declared)
            code = 1 if left or stale else 0
            result = {"schema": SCHEMA, "status": "differs" if code else "same", "before": counts(before),
                      "after": counts(after), "undeclared": left, "declared": agreed, "stale": stale,
                      "unseen": _limits(before, after)}
            lines = [f"× {_describe(e)}" for e in left]
            lines += [f"× 宣言にあるが、実際には無い違い: {_describe(e)}" for e in stale]
            lines += [f"△ {_describe(e)} — 理由: {e['reason']}" for e in agreed]
            tally = counts(before)
            lines.append(f"照合したもの: 文字 {tally['text']}・数 {tally['numbers']}・"
                         f"読み上げの名前 {tally['name']}・見出しと操作など {len(before['items'])}・隠してある文字 {tally['hidden-text']}")
            lines += _limits(before, after)
            lines.append(f"宣言していない違い {len(left)} 件・相手の無い宣言 {len(stale)} 件・宣言した違い {len(agreed)} 件")
        text = json.dumps(result, ensure_ascii=False, indent=2)
    except Unusable as exc:
        out.err(f"動かせない: {exc}")
        return 2
    out.out(text if args.json else "\n".join(lines))
    return code
