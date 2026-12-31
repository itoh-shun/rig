"""design-rework の見本に使う、架空の管理画面を書き出す。

実在の画面ではない。貸し農園という題材も、値も、この見本のために作った。

    python3 make_sample.py                 # before.html と after.html を書く
    python3 make_sample.py --stages out/   # 段ごとの途中の画面も書く

`at(段, 前, 後)` は、その段まで直したら「後」の値になる。どの直しがどの段のものかを、ここで 1 か所に示す。
"""
from __future__ import annotations

import argparse
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
LAST = 6

WEEKS = [("5月1週", 12), ("5月2週", 18), ("5月3週", 9), ("5月4週", 24), ("6月1週", 21), ("6月2週", 15)]
CROPS = [("トマト", 14), ("きゅうり", 9), ("なす", 8), ("ピーマン", 6), ("その他", 5)]
PLOTS = [("A-01", "こども園の畑", "12", "4,800", "3月31日", "更新済み"),
         ("A-02", "南町の会", "24", "9,600", "2月30日", "もうすぐ"),
         ("B-04", "週末だけの畑", "12", "4,800", "1月15日", "遅れ"),
         ("B-07", "はじめての野菜", "8", "3,200", "4月30日", "更新済み"),
         ("C-02", "ハーブの会", "16", "6,400", "1月20日", "遅れ")]
NAV = [("区画", "/plots", "🌱", "M3 3h5v5H3zM10 3h5v5h-5zM3 10h5v5H3zM10 10h5v5h-5z"),
       ("収穫", "/harvest", "🧺", "M3 15V9M7 15V5M11 15V8M15 15V3"),
       ("入金", "/payments", "💰", "M2 5h14v9H2zM2 8h14"),
       ("見学", "/visits", "📅", "M3 4h12v11H3zM3 8h12M6 2v3M12 2v3")]
STATS = [("貸し出し中の区画", "42", "50 区画のうち"), ("今月の入金", "¥186,500", "先月は ¥174,000"),
         ("水やり当番の空き", "3", "今週"), ("見学の予約", "7", "次は 6月14日")]
RAINBOW = ["#8b5cf6", "#ec4899", "#f59e0b", "#10b981", "#3b82f6", "#ef4444"]
DOT = {"更新済み": ("#4ade80", "good"), "もうすぐ": ("#fbbf24", "wait"), "遅れ": ("#f87171", "bad")}
TOKENS = """:root {
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-5: 24px; --space-6: 32px;
  --radius-s: 4px; --radius-m: 8px;
  --text-xs: 12px; --text-s: 14px; --text-m: 16px; --text-l: 20px; --text-xl: 32px;
  --color-paper: #ffffff; --color-soft: #f4f5f4; --color-line: #d6d9d6; --color-edge: #7d847f;
  --color-ink: #1d211f; --color-sub: #565d59; --color-main: #0f6b5c;
  --color-good: #1d6b35; --color-wait: #7a5200; --color-bad: #a8261c;
}
"""


def bars(at) -> str:
    """週ごとの棒。直す前は、棒の長さが数の比と合っていない。"""
    wrong = [70, 82, 64, 96, 92, 78]
    # 図の色は属性にも書く。SVG の中にページの CSS が届かない描画エンジンでも、同じ絵になる。
    value_ink, tick_ink = at(5, "#c9c3dc", "#1d211f"), at(5, "#c9c3dc", "#565d59")
    label = 'text-anchor="middle" font-size="12" font-family="Liberation Sans, IPAGothic, sans-serif"'
    parts = ['<svg class="bars" viewBox="0 0 528 168" role="img" aria-label="週ごとの収穫量の棒グラフ">']
    peak = max(v for _, v in WEEKS)
    for index, (week, value) in enumerate(WEEKS):
        height = at(6, wrong[index], value * 5)
        x = index * 88 + at(6, 14, 20)
        width = at(6, 60, 48)
        fill = at(6, RAINBOW[index], "#0f6b5c" if value == peak else "#7d847f")
        parts.append(f'<rect x="{x}" y="{140 - height}" width="{width}" height="{height}" rx="{at(2, 10, 4)}" fill="{fill}"/>'
                     f'<text x="{x + width / 2:g}" y="{132 - height}" {label} font-weight="600" fill="{value_ink}">{value}kg</text>'
                     f'<text x="{x + width / 2:g}" y="160" {label} fill="{tick_ink}">{week}</text>')
    return "".join(parts) + "</svg>"


def shares(at) -> str:
    """作物の内訳。5 つに分かれるので、段 6 で円から横棒に替える。"""
    total = sum(v for _, v in CROPS)
    if at(6, False, True):
        rows = "".join(f'<li><span>{name}</span><span class="track"><i style="width:{value / CROPS[0][1] * 100:.4g}%"></i></span>'
                       f'<b>{value} 区画</b></li>' for name, value in CROPS)
        return f'<ul class="shares" aria-label="作物ごとの区画の数">{rows}</ul>'
    arcs, start = [], 0.0
    around = 2 * 3.14159265 * 50
    for index, (_, value) in enumerate(CROPS):
        size = value / total * around
        arcs.append(f'<circle cx="75" cy="75" r="50" fill="none" stroke="{RAINBOW[index]}" stroke-width="28" '
                    f'stroke-dasharray="{size:.2f} {around - size:.2f}" stroke-dashoffset="{-start:.2f}"/>')
        start += size
    legend = "".join(f'<li><i style="background:{RAINBOW[i]}"></i><span>{name}</span> <b>{value} 区画</b></li>'
                     for i, (name, value) in enumerate(CROPS))
    return (f'<div class="donut"><svg width="150" height="150" viewBox="0 0 150 150" aria-hidden="true">{"".join(arcs)}</svg>'
            f'<ul aria-label="作物ごとの区画の数">{legend}</ul></div>')


def style(at) -> str:
    line = at(5, "#e4d9fb", "var(--color-line)")
    main = at(5, "#8b5cf6", "var(--color-main)")
    ink, sub = at(5, "#312e4a", "var(--color-ink)"), at(5, "#b3aec7", "var(--color-sub)")
    return at(1, "", TOKENS) + f"""
* {{ box-sizing: border-box; margin: 0; }}
body {{ font: {at(4, "15px", "var(--text-s)")}/1.6 "Liberation Sans", "Noto Sans JP", "IPAGothic", sans-serif;
       color: {ink}; background: {at(5, "#f6f1ff", "var(--color-paper)")}; }}
.app {{ display: grid; grid-template-columns: 208px 1fr; min-height: 900px; }}
nav {{ padding: {at(1, "22px 18px", "var(--space-5) var(--space-3)")};
      background: {at(5, "linear-gradient(160deg, #7c3aed, #ec4899)", "var(--color-soft)")};
      border-right: {at(5, "0", "1px solid var(--color-line)")}; }}
nav p {{ font-size: {at(4, "19px", "var(--text-m)")}; font-weight: {at(4, 800, 600)}; color: {at(5, "#fff", "var(--color-ink)")};
        padding: 0 {at(1, "6px", "var(--space-3)")}; margin-bottom: {at(1, "26px", "var(--space-5)")}; }}
nav ul {{ list-style: none; padding: 0; }}
nav a {{ display: flex; align-items: center; gap: {at(1, "10px", "var(--space-2)")}; min-height: 44px;
        padding: 0 {at(1, "14px", "var(--space-3)")}; margin-bottom: {at(1, "9px", "var(--space-1)")};
        border-radius: {at(2, "18px", "var(--radius-m)")}; text-decoration: none; white-space: nowrap; color: {at(5, "#fce7f3", "var(--color-sub)")}; }}
nav a[aria-current] {{ background: {at(5, "rgba(255,255,255,.25)", "var(--color-paper)")}; color: {at(5, "#fff", "var(--color-ink)")};
                      font-weight: 600; border: {at(5, "0", "1px solid var(--color-line)")}; }}
nav svg {{ width: 18px; height: 18px; flex: none; }}
main {{ min-width: 0; padding: {at(1, "27px 33px", "var(--space-5) var(--space-6)")}; }}
header {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
         gap: {at(1, "13px", "var(--space-4)")}; margin-bottom: {at(1, "19px", "var(--space-5)")}; }}
h1 {{ font-size: {at(4, "27px", "var(--text-l)")}; font-weight: {at(4, 800, 600)}; line-height: 1.4; color: {at(5, "#7c3aed", "var(--color-ink)")}; }}
h2 {{ font-size: {at(4, "17px", "var(--text-m)")}; font-weight: {at(4, 800, 600)}; margin-bottom: {at(1, "7px", "var(--space-4)")}; }}
.tools {{ display: flex; flex: 1; justify-content: flex-end; gap: {at(1, "7px", "var(--space-2)")}; }}
button, input {{ font: inherit; height: {at(1, "35px", "44px")}; line-height: {at(1, "33px", "42px")}; padding: 0 {at(1, "15px", "var(--space-4)")};
                border-radius: {at(2, "20px", "var(--radius-m)")}; border: 1px solid {at(5, "#d8c8fb", "var(--color-edge)")};
                background: {at(5, "#fff", "var(--color-paper)")}; color: inherit; }}
button {{ width: auto; flex: none; font-weight: 600; }}
input {{ width: 200px; }}
.tools label {{ align-self: center; color: {sub}; }}
.b1 {{ background: {main}; border-color: {main}; color: #fff; }}
.b2 {{ {at(2, "background: #ec4899; border-color: #ec4899; color: #fff;", "")} }}
.b3 {{ {at(2, "background: #10b981; border-color: #10b981; color: #fff;", "")} }}
a:focus-visible, button:focus-visible, input:focus-visible {{ outline: {at(6, "none", "2px solid var(--color-main)")}; outline-offset: 2px; }}
.stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: {at(1, "11px", "var(--space-4)")}; margin-bottom: {at(1, "21px", "var(--space-5)")}; }}
.card {{ background: {at(5, "#fff", "var(--color-paper)")}; border: {at(2, "2px", "1px")} solid {line}; border-radius: {at(2, "22px", "var(--radius-m)")};
        padding: {at(1, "18px 21px", "var(--space-4)")}; min-width: 0; }}
.stats .label {{ font-size: {at(4, "15px", "var(--text-s)")}; color: {at(5, "#8b5cf6", "var(--color-sub)")}; }}
.stats .num {{ font-size: {at(4, "20px", "var(--text-xl)")}; font-weight: {at(4, 700, 600)}; line-height: 1.3; margin: {at(1, "3px 0 9px", "var(--space-1) 0")}; }}
.stats .note {{ font-size: {at(4, "11px", "var(--text-xs)")}; color: {sub}; }}
.charts {{ display: grid; grid-template-columns: 3fr 2fr; gap: {at(1, "11px", "var(--space-4)")}; margin-bottom: {at(1, "21px", "var(--space-5)")}; }}
.bars {{ display: block; width: 100%; }}
.donut {{ display: flex; align-items: center; gap: {at(1, "17px", "var(--space-5)")}; }}
.donut ul, .shares {{ list-style: none; padding: 0; }}
.donut li {{ margin-bottom: {at(1, "5px", "var(--space-1)")}; }}
.donut li i {{ display: inline-block; width: 12px; height: 12px; border-radius: 6px; margin-right: {at(1, "7px", "var(--space-2)")}; }}
.shares li {{ display: grid; grid-template-columns: 72px 1fr 56px; align-items: center; gap: var(--space-3); min-height: 32px; }}
.shares .track {{ height: 8px; }}
.shares i {{ display: block; height: 8px; border-radius: var(--radius-s); background: #7d847f; }}
.shares li:first-child i {{ background: var(--color-main); }}
.shares b {{ font-weight: 600; text-align: right; font-variant-numeric: tabular-nums; }}
.scroll {{ overflow: auto; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ text-align: left; white-space: nowrap; padding: {at(1, "9px 7px", "var(--space-3) var(--space-2)")}; border-bottom: 1px solid {line}; }}
tr:last-child td {{ border-bottom: 0; }}
th {{ font-size: {at(4, "11px", "var(--text-xs)")}; font-weight: 600; color: {sub}; }}
.n {{ {at(6, "", "text-align: right; font-variant-numeric: tabular-nums;")} }}
th.end, td.end {{ padding-left: {at(1, "7px", "var(--space-6)")}; }}
.dot {{ display: inline-block; width: {at(5, 14, 8)}px; height: {at(5, 14, 8)}px; border-radius: 7px; margin-right: {at(5, "0", "var(--space-2)")}; }}
.state {{ font-weight: 600; }}
td a {{ color: {main}; font-weight: 600; }}
@media (max-width: 900px) {{
  .app {{ display: block; min-height: 0; }}
  nav {{ padding: {at(1, "14px", "var(--space-3) var(--space-4)")}; border-right: 0; }}
  nav p {{ margin-bottom: {at(1, "9px", "var(--space-2)")}; }}
  nav ul {{ display: flex; flex-wrap: wrap; gap: {at(1, "3px", "var(--space-1)")}; }}
  nav a {{ margin-bottom: 0; }}
  main {{ padding: {at(1, "15px", "var(--space-4)")}; }}
  .tools {{ flex-basis: 100%; flex-wrap: wrap; justify-content: flex-start; }}
  .stats {{ grid-template-columns: 1fr 1fr; }}
  .charts {{ grid-template-columns: 1fr; }}
  th.end, td.end {{ padding-left: {at(1, "7px", "var(--space-2)")}; }}
}}
"""


def page(stage: int) -> str:
    """`stage` の段まで直した画面。0 が直す前。"""
    def at(needed: int, before, after):
        return after if stage >= needed else before

    def icon(emoji: str, path: str) -> str:
        return at(3, f"<span>{emoji}</span>", f'<svg viewBox="0 0 18 18" aria-hidden="true">'
                  f'<path d="{path}" fill="none" stroke="{at(5, "#ffffff", "#565d59")}" stroke-width="1.5" '
                  'stroke-linecap="round" stroke-linejoin="round"/></svg>')

    def state(word: str) -> str:
        bright, role = DOT[word]
        if stage < 5:
            return f'<span class="dot" role="img" aria-label="{word}" style="background:{bright}"></span>'
        return (f'<span class="state" style="color:var(--color-{role})"><span class="dot" aria-hidden="true" '
                f'style="background:var(--color-{role})"></span>{word}</span>')

    nav = "".join(f'<li><a href="{href}"{" aria-current=page" if i == 0 else ""}>{icon(emoji, path)}<span>{name}</span></a></li>'
                  for i, (name, href, emoji, path) in enumerate(NAV))
    stats = "".join(f'<section class="card"><p class="label">{label}</p><p class="num">{number}</p><p class="note">{note}</p></section>'
                    for label, number, note in STATS)
    rows = "".join(f'<tr><td>{plot}</td><td>{who}</td><td class="n">{size}</td><td class="n">¥{fee}</td><td class="end">{until}</td>'
                   f'<td>{state(word)}</td><td><a href="/plots/{plot}">開く</a></td></tr>'
                   for plot, who, size, fee, until, word in PLOTS)
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ひだまり農園の管理（架空の見本）</title>
<style>{style(at)}</style>
</head>
<body>
<div class="app">
<nav aria-label="主なメニュー"><p>ひだまり農園</p><ul>{nav}</ul></nav>
<main>
<header>
<h1>区画の管理</h1>
<form class="tools" action="/plots" method="get">
<label for="q">区画か名前</label><input type="search" id="q" name="q">
<button type="submit" class="b3">探す</button>
<button type="button" class="b2" data-testid="export">書き出す</button>
<button type="button" class="b1" data-testid="add-plot">区画を追加</button>
</form>
</header>
<div class="stats">{stats}</div>
<div class="charts">
<section class="card"><h2>週ごとの収穫量</h2>{bars(at)}</section>
<section class="card"><h2>作物の内訳</h2>{shares(at)}</section>
</div>
<section class="card"><h2>区画の一覧</h2><div class="scroll"><table>
<thead><tr><th>区画</th><th>借りている人</th><th class="n">広さ（㎡）</th><th class="n">利用料</th><th class="end">更新日</th><th>状態</th><th>操作</th></tr></thead>
<tbody>{rows}</tbody></table></div></section>
</main>
</div>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages", type=pathlib.Path, help="段ごとの途中の画面を書くディレクトリ")
    out = parser.parse_args().stages
    (HERE / "before.html").write_text(page(0), encoding="utf-8")
    (HERE / "after.html").write_text(page(LAST), encoding="utf-8")
    if out:
        out.mkdir(parents=True, exist_ok=True)
        for stage in range(LAST + 1):
            (out / f"stage-{stage}.html").write_text(page(stage), encoding="utf-8")


if __name__ == "__main__":
    main()
