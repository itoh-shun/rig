"""design_markup — 画面のキャプチャの上に、どこをどう直すかを描く。

見直しの指摘を文章だけで渡すと、読む人は画面のどこの話かを探すところから始めます。
このコマンドは、指摘を書いた JSON を読み、元のキャプチャに寸法線・枠・円・そろえ線を重ねて、
段ごとに「前・印・後」の画像と、それをまとめた 1 枚の HTML を書きます。

    rig-wb design-markup review.json --out out/
    python3 scripts/design_markup.py review.json --out out/ --font NotoSansCJK.ttc

描くのは JSON に書かれたことだけです。**どこが外れているかは判定しません。** 判定は
`facets/instructions/design-refine-audit`、規則は `facets/knowledge/ui-refinement-passes` と
`ui-rework-passes` が持ちます。かわりに、書かれたことが画像と食い違っていないかを確かめます。

    - 寸法線の長さと、書かれた「今の値」が合っているか（倍率で割って 1.5px 以内）
    - 印が画像の外に出ていないか
    - 段が番号の順に並び、1 つの段に別の段の規則が混ざっていないか（S=1 / F=2 / I=3 / T=4 / C=5 / G=6）
    - 直す先が今の値と同じ「外れ」が無いか
    - 直した後の画像が、撮り直しか想像図かが書かれているか

色だけに頼りません。外れは赤と ×、合っているものは緑と ○、人が決めるものは茶と △ で、
番号は表と対応します。

終了コード:

    0   画像と HTML を書いた。
    1   JSON の内容が画像や規則と食い違う。何も書かない。
    2   動かせなかった（Pillow が無い / JSON や画像を読めない / 書き込めない）。

画像の処理には Pillow を使います（任意の依存。`pip install "rig-workbench[design]"`）。
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os

from .ports import Presenter
from .ports.local import CONSOLE

# 5 と 6 は作り替え（design-rework）だけが使う。
STAGES = {1: "間隔", 2: "角と面", 3: "アイコン", 4: "文字と中身", 5: "色", 6: "図と細部"}
RULE_STAGE = {"S": 1, "F": 2, "I": 3, "T": 4, "C": 5, "G": 6}
SHAPES = {"gap": 4, "box": 4, "corner": 3, "guide": 4}
AFTER_KINDS = {"captured": "直して撮り直した画面", "sketch": "想像図（作図。実際の画面ではない）"}
AFTER_PLAIN = {"captured": "AFTER (CAPTURED)", "sketch": "AFTER (SKETCH, NOT A REAL SCREEN)"}
MEASURED = {"dom": "描画した画面の実測", "image": "画像の上で測った概算"}
TOLERANCE_PX = 1.5
COLORS = {"off": (200, 30, 30), "ok": (0, 120, 60), "ask": (140, 80, 0)}
MARKS = {"off": "×", "ok": "○", "ask": "△"}


class Unusable(Exception):
    """動かせない。JSON の中身の良し悪しではない。"""


def _pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise Unusable('Pillow が無い。`pip install "rig-workbench[design]"` で入る（入れてよいかを先に確かめる）') from exc
    return Image, ImageDraw, ImageFont


def load_spec(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Unusable(f"JSON を読めない: {path}: {exc}") from exc
    if not isinstance(spec, dict):
        raise Unusable(f"JSON の一番外側がオブジェクトではない: {path}")
    return spec


def _open(root: str, name: object):
    image_mod, _, _ = _pillow()
    if not isinstance(name, str) or not name:
        raise Unusable("画像のパスが書かれていない")
    path = name if os.path.isabs(name) else os.path.join(root, name)
    try:
        with image_mod.open(path) as image:
            return image.convert("RGB")
    except (OSError, ValueError) as exc:
        raise Unusable(f"画像を読めない: {path}: {exc}") from exc


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _length(shape: str, at: list) -> float:
    """印そのものの長さ（画像の px）。箱は短い辺、円は半径。"""
    if shape == "corner":
        return at[2]
    width, height = abs(at[2] - at[0]), abs(at[3] - at[1])
    return min(width, height) if shape == "box" else max(width, height)


def check_mark(mark: object, stage: int, size: tuple[int, int], scale: float, label: str) -> list[str]:
    if not isinstance(mark, dict):
        return [f"{label}: 印がオブジェクトではない"]
    problems = []
    shape, at, status, rule = mark.get("shape"), mark.get("at"), mark.get("status"), mark.get("rule")
    if RULE_STAGE.get(str(rule)[:1]) != stage:
        problems.append(f"{label}: 規則 {rule} は段 {stage}（{STAGES[stage]}）のものではない。1 つの段に混ぜない")
    if status not in MARKS:
        problems.append(f"{label}: status は off・ok・ask のどれか（今は {status!r}）")
    if shape not in SHAPES:
        return [*problems, f"{label}: shape は {' / '.join(SHAPES)} のどれか（今は {shape!r}）"]
    if not isinstance(at, list) or len(at) != SHAPES[shape] or not all(_is_number(v) for v in at):
        return [*problems, f"{label}: {shape} の at は数 {SHAPES[shape]} 個"]
    points = [(at[0], at[1])] if shape == "corner" else [(at[0], at[1]), (at[2], at[3])]
    if any(not (0 <= x <= size[0] and 0 <= y <= size[1]) for x, y in points):
        problems.append(f"{label}: 印が画像（{size[0]}×{size[1]}）の外に出ている")
    if shape == "gap" and at[0] != at[2] and at[1] != at[3]:
        problems.append(f"{label}: 寸法線が斜めになっている。横か縦にそろえる")
    now, target = mark.get("now"), mark.get("to")
    if shape in ("gap", "corner") and not _is_number(now):
        problems.append(f"{label}: 今の値（now）を数で書く")
    elif shape != "guide" and _is_number(now) and abs(_length(shape, at) / scale - now) > TOLERANCE_PX:
        drawn = _length(shape, at) / scale
        problems.append(f"{label}: 印の長さは {drawn:g}px なのに、今の値は {now:g}px と書かれている")
    if status == "off":
        if target is None:
            problems.append(f"{label}: 外れには直す先（to）が要る")
        elif target == now:
            problems.append(f"{label}: 直す先が今の値（{now}）と同じ。外れではない")
    return problems


def check(spec: dict, root: str) -> tuple[list[str], list[dict]]:
    """食い違いの一覧と、描く段を返す。読めない画像は Unusable。"""
    problems, stages = [], []
    screen = spec.get("screen")
    if not isinstance(screen, dict):
        return ["screen（画面の名前・幅・倍率・撮り方）が無い"], []
    for key in ("name", "source"):
        if not screen.get(key):
            problems.append(f"screen.{key} が無い")
    if not _is_number(screen.get("width")):
        problems.append("screen.width（撮ったときの画面の幅 px）を数で書く")
    if screen.get("measured_by") not in MEASURED:
        problems.append("screen.measured_by は dom（実測）か image（画像からの概算）")
    scale = screen.get("scale", 1)
    if not _is_number(scale) or scale <= 0:
        problems.append("screen.scale は 0 より大きい数")
        scale = 1
    listed = spec.get("stages")
    if not isinstance(listed, list) or not listed:
        return [*problems, "stages が無い"], []
    numbers = [s.get("stage") if isinstance(s, dict) else None for s in listed]
    if any(n not in STAGES for n in numbers):
        return [*problems, "stage は 1（間隔）2（角と面）3（アイコン）4（文字と中身）5（色）6（図と細部）のどれか"], []
    if numbers != sorted(numbers):
        problems.append("段は番号の順に書く")
    keys = [(s["stage"], s.get("part")) for s in listed]
    if len(set(keys)) != len(keys):
        problems.append("同じ段を分けて書くときは、part（扱うものの名前）を変える")
    for entry in listed:
        number = entry["stage"]
        before = _open(root, entry.get("before"))
        marks = entry.get("marks") or []
        for index, mark in enumerate(marks, 1):
            problems += check_mark(mark, number, before.size, scale, f"段 {number} の {index}")
        after, after_marks = entry.get("after"), []
        has_off = any(isinstance(m, dict) and m.get("status") == "off" for m in marks)
        after_image = None
        if isinstance(after, dict):
            if after.get("kind") not in AFTER_KINDS:
                problems.append(f"段 {number}: after.kind は captured（撮り直し）か sketch（想像図）")
            after_image = _open(root, after.get("image"))
            after_marks = after.get("marks") or []
            for index, mark in enumerate(after_marks, 1):
                problems += check_mark(mark, number, after_image.size, scale, f"段 {number} の後の {index}")
        elif has_off and not entry.get("after_missing"):
            problems.append(f"段 {number}: 外れがあるのに後の画像が無い。作れないなら after_missing に理由を書く")
        stages.append({"entry": entry, "before": before, "marks": marks,
                       "after": after_image, "after_marks": after_marks})
    return problems, stages


class Pen:
    """1 枚の画像に印を描く。座標は元の画像の px で受け、zoom 倍して描く。"""

    def __init__(self, image, zoom: int, font_path: str | None, size: int | None = None):
        image_mod, draw_mod, font_mod = _pillow()
        self.zoom = zoom
        self.image = image.resize((image.width * zoom, image.height * zoom), image_mod.LANCZOS)
        self.draw = draw_mod.Draw(self.image, "RGBA")
        size = size or 9 * zoom
        try:
            self.font = font_mod.truetype(font_path, size) if font_path else font_mod.load_default(size)
        except OSError as exc:
            raise Unusable(f"書体を読めない: {font_path}: {exc}") from exc
        self.taken: list[tuple[float, float, float, float]] = []

    def _tag(self, x: float, y: float, text: str, color, status: str) -> None:
        """番号と値の札。先に置いた札と重なるなら下へずらす。"""
        z = self.zoom
        left, top, right, bottom = self.draw.textbbox((0, 0), text, font=self.font)
        width, height = right - left + 15 * z, bottom - top + 6 * z
        x = min(max(x, 0), self.image.width - width)
        y = min(max(y, 0), self.image.height - height)
        for _ in range(40):
            hit = next((t for t in self.taken if x < t[2] and x + width > t[0] and y < t[3] and y + height > t[1]), None)
            if hit is None or hit[3] + height + 1 > self.image.height:
                break
            y = hit[3] + 1
        self.taken.append((x, y, x + width, y + height))
        self.draw.rounded_rectangle((x, y, x + width, y + height), 2 * z, fill=(*color, 255))
        # 記号は書体に頼らず図形で描く。× と ○ の無い書体でも同じ形になる。
        cx, cy, r = x + 6 * z, y + height / 2, 3 * z
        if status == "ask":
            self.draw.polygon((cx, cy - r, cx + r, cy + r, cx - r, cy + r), outline="white", width=z)
        elif status == "off":
            self.draw.line((cx - r, cy - r, cx + r, cy + r), fill="white", width=z)
            self.draw.line((cx - r, cy + r, cx + r, cy - r), fill="white", width=z)
        else:
            self.draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline="white", width=z)
        self.draw.text((x + 12 * z - left, y + 3 * z - top), text, font=self.font, fill="white")

    def mark(self, number: int, mark: dict) -> None:
        z, status, shape = self.zoom, mark["status"], mark["shape"]
        color, at = COLORS[status], [v * self.zoom for v in mark["at"]]
        text = f"{number}  {caption(mark)}".rstrip()
        if shape == "corner":
            x, y, r = at
            self.draw.ellipse((x - r, y - r, x + r, y + r), outline=(*color, 255), width=z)
            # 角丸の円は小さいので、外に目印の輪を足す。輪の大きさは寸法ではない。
            ring = r + 7 * z
            self.draw.ellipse((x - ring, y - ring, x + ring, y + ring), outline=(*color, 160), width=z)
            self._tag(x + ring + 2 * z, y - 6 * z, text, color, status)
            return
        x1, x2 = sorted((at[0], at[2]))
        y1, y2 = sorted((at[1], at[3]))
        if shape == "box":
            self.draw.rectangle((x1, y1, x2, y2), fill=(*color, 28), outline=(*color, 255), width=z)
            self._tag(x2 - 10 * z, y1 - 8 * z, text, color, status)
            return
        self.draw.line((x1, y1, x2, y2), fill=(*color, 255), width=z)
        if shape == "guide":
            self._tag(x2 + 3 * z, y1 + 3 * z, text, color, status)
            return
        cap = 5 * z
        if x1 == x2:
            self.draw.rectangle((x1 - cap, y1, x1 + cap, y2), fill=(*color, 60))
            for y in (y1, y2):
                self.draw.line((x1 - cap, y, x1 + cap, y), fill=(*color, 255), width=z)
            self._tag(x1 + cap + 3 * z, (y1 + y2) / 2 - 7 * z, text, color, status)
        else:
            self.draw.rectangle((x1, y1 - cap, x2, y1 + cap), fill=(*color, 60))
            for x in (x1, x2):
                self.draw.line((x, y1 - cap, x, y1 + cap), fill=(*color, 255), width=z)
            self._tag((x1 + x2) / 2 - 14 * z, y1 + cap + 3 * z, text, color, status)


def _value(value: object) -> str:
    return f"{value:g}" if _is_number(value) else str(value)


def caption(mark: dict) -> str:
    """画像に書く短い札。日本語の書体が無くても読めるよう、数と記号だけにする。"""
    now, target = mark.get("now"), mark.get("to")
    if mark["status"] == "off":
        text = f"{_value(now)} > {_value(target)}" if now is not None else f"> {_value(target)}"
    else:
        text = "" if now is None else _value(now)
    return text if text.isascii() else ""


def draw(image, marks: list[dict], zoom: int, font: str | None):
    pen = Pen(image, zoom, font)
    for number, mark in enumerate(marks, 1):
        pen.mark(number, mark)
    return pen.image


def titled(image, label: str, plain: str, zoom: int, font_path: str | None):
    """画像の上に名札を付ける。1 枚だけ持ち出しても、想像図が実際の画面に見えないようにする。

    既定の書体には日本語が無いので、--font が無いときは英字の名札にする。"""
    image_mod, _, _ = _pillow()
    height = 22 * zoom
    sheet = image_mod.new("RGB", (image.width, image.height + height), (45, 45, 45))
    sheet.paste(image, (0, height))
    pen = Pen(sheet, 1, font_path, size=11 * zoom)
    pen.draw.text((8 * zoom, 4 * zoom), label if font_path else plain, font=pen.font, fill="white")
    return pen.image


def side_by_side(images: list, gap: int = 24):
    """同じ倍率のまま横に並べる。縮めてそろえると寸法が比べられなくなる。"""
    image_mod, _, _ = _pillow()
    width = sum(i.width for i in images) + gap * (len(images) - 1)
    sheet = image_mod.new("RGB", (width, max(i.height for i in images)), (225, 225, 225))
    x = 0
    for image in images:
        sheet.paste(image, (x, 0))
        x += image.width + gap
    return sheet


def _png(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _rows(marks: list[dict], approx: bool) -> str:
    about = "約 " if approx else ""
    rows = []
    for number, mark in enumerate(marks, 1):
        now, target = mark.get("now"), mark.get("to")
        cells = [
            f"{MARKS[mark['status']]} {number}",
            str(mark["rule"]),
            str(mark.get("what", "")),
            "" if now is None else (about if _is_number(now) else "") + _value(now),
            {"ok": "変えない", "ask": "人が決める"}.get(mark["status"], _value(target)),
            str(mark.get("where", "")),
        ]
        rows.append("<tr class=\"" + mark["status"] + "\">" + "".join(f"<td>{html.escape(c)}</td>" for c in cells) + "</tr>")
    return "".join(rows)


STYLE = """
body{font-family:system-ui,sans-serif;line-height:1.7;margin:0;color:#1f1f1f;background:#fff}
main{max-width:1320px;margin:0 auto;padding:24px 16px}
.shots{display:flex;flex-wrap:wrap;gap:24px;align-items:flex-start}
figure{margin:0;flex:1 1 300px;max-width:420px}
.wide figure{flex-basis:100%;max-width:100%}
img{width:100%;height:auto;border:1px solid #767676}
figcaption{font-weight:700}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;margin:16px 0}
th,td{border:1px solid #ccc;padding:8px;text-align:left;vertical-align:top}
.off td:first-child{color:#a01818;font-weight:700}
.ok td:first-child{color:#005a2d;font-weight:700}
.ask td:first-child{color:#6b3d00;font-weight:700}
"""


def render_html(spec: dict, rendered: list[dict]) -> str:
    screen = spec["screen"]
    title = html.escape(str(spec.get("title") or f"見直し: {screen['name']}"))
    approx = screen["measured_by"] == "image"
    head = (f"<!DOCTYPE html><html lang=\"ja\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>{title}</title>"
            f"<style>{STYLE}</style></head><body><main><h1>{title}</h1>")
    parts = [head,
             "<p>" + html.escape(f"画面: {screen['name']}／幅 {screen['width']:g}px／倍率 {screen.get('scale', 1):g}"
                                 f"／撮り方: {screen['source']}／値: {MEASURED[screen['measured_by']]}") + "</p>",
             "<p>× は外れ、○ は決まりどおり、△ は人が決めるもの。番号は画像と表で同じです。</p>"]
    wide = " wide" if screen["width"] > 700 else ""
    for item in rendered:
        entry = item["entry"]
        off = sum(m["status"] == "off" for m in item["marks"])
        name = STAGES[entry["stage"]] + (f" — {entry['part']}" if entry.get("part") else "")
        parts.append(f"<section><h2>段 {entry['stage']}: {html.escape(name)}（外れ {off} 件）</h2>")
        if entry.get("summary"):
            parts.append(f"<p>{html.escape(str(entry['summary']))}</p>")
        parts.append(f"<div class=\"shots{wide}\">")
        for label, data in item["figures"]:
            encoded = base64.b64encode(data).decode("ascii")
            alt = html.escape(f"{screen['name']} 段 {entry['stage']} {label}")
            parts.append(f"<figure><figcaption>{html.escape(label)}</figcaption>"
                         f"<img alt=\"{alt}\" src=\"data:image/png;base64,{encoded}\"></figure>")
        parts.append("</div>")
        if entry.get("after_missing"):
            parts.append(f"<p>後の画像は無い: {html.escape(str(entry['after_missing']))}</p>")
        if item["marks"]:
            parts.append("<div class=\"scroll\"><table><thead><tr><th>番号</th><th>規則</th><th>場所</th><th>今</th>"
                         f"<th>直す先</th><th>コード</th></tr></thead><tbody>{_rows(item['marks'], approx)}</tbody></table></div>")
        parts.append("</section>")
    for note in spec.get("notes") or []:
        parts.append(f"<p>{html.escape(str(note))}</p>")
    parts.append("</main></body></html>")
    return "".join(parts)


def build(spec: dict, stages: list[dict], zoom: int, font: str | None) -> dict[str, bytes]:
    """書き出すファイルを全部メモリに作る。途中で失敗したときに半端な組を残さない。"""
    files: dict[str, bytes] = {}
    seen: dict[int, int] = {}
    for item in stages:
        number = item["entry"]["stage"]
        seen[number] = seen.get(number, 0) + 1
        stem = f"stage-{number}" if seen[number] == 1 else f"stage-{number}-{seen[number]}"
        shots = [("前", "before", "BEFORE", draw(item["before"], [], zoom, font)),
                 ("印", "marked", "MARKED", draw(item["before"], item["marks"], zoom, font))]
        if item["after"] is not None:
            kind = item["entry"]["after"]["kind"]
            shots.append((f"後 — {AFTER_KINDS[kind]}", "after", AFTER_PLAIN[kind],
                          draw(item["after"], item["after_marks"], zoom, font)))
        item["figures"], sheets = [], []
        for label, name, plain, image in shots:
            sheet = titled(image, label, plain, zoom, font)
            files[f"{stem}-{name}.png"] = _png(sheet)
            sheets.append(sheet)
            item["figures"].append((label, _png(image)))
        files[f"{stem}-compare.png"] = _png(side_by_side(sheets))
    files["review.html"] = render_html(spec, stages).encode("utf-8")
    return files


def main(argv: list[str] | None = None, *, out: Presenter = CONSOLE) -> int:
    parser = argparse.ArgumentParser(prog="rig-wb design-markup", description="キャプチャの上に見直しの印を描く")
    parser.add_argument("spec", help="指摘を書いた JSON（画像のパスは JSON のある場所から）")
    parser.add_argument("--out", required=True, help="画像と review.html を書くディレクトリ")
    parser.add_argument("--zoom", type=int, default=2, choices=(1, 2, 3), help="描くときの拡大（既定 2）")
    parser.add_argument("--font", help="札に使う書体のファイル（省くと Pillow の既定）")
    args = parser.parse_args(argv)
    try:
        spec = load_spec(args.spec)
        problems, stages = check(spec, os.path.dirname(os.path.abspath(args.spec)))
        if problems:
            for problem in problems:
                out.err(problem)
            out.err(f"食い違い {len(problems)} 件。何も書いていない。")
            return 1
        files = build(spec, stages, args.zoom, args.font)
        os.makedirs(args.out, exist_ok=True)
        for name, data in files.items():
            with open(os.path.join(args.out, name), "wb") as handle:
                handle.write(data)
    except Unusable as exc:
        out.err(f"動かせない: {exc}")
        return 2
    except OSError as exc:
        out.err(f"動かせない: 書き込めない: {exc}")
        return 2
    off = sum(m["status"] == "off" for item in stages for m in item["marks"])
    out.out(f"{os.path.join(args.out, 'review.html')} を書いた（段 {len(stages)}・外れ {off} 件・画像 {len(files) - 1} 枚）")
    return 0
