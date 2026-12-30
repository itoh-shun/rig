"""design-markup の見本に使う、架空の画面を描く。

実在の画面ではない。図書室の貸し出しという題材も、値も、この見本のために作った。

    python3 make_sample.py --font <日本語の書体>
    rig-wb design-markup review.json --out out --font <日本語の書体>
"""
from __future__ import annotations

import argparse
import pathlib

from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
INK, SUB, LINE, MAIN, BACK = "#222222", "#666666", "#d5d5d5", "#1f5f8b", "#ffffff"


def screen(font_path: str, block: int, label: int, inset: int, button: int, radius: int) -> Image.Image:
    """幅 360 の画面を描く。引数は、段ごとに直す値だけ。"""
    image = Image.new("RGB", (360, 420), BACK)
    draw = ImageDraw.Draw(image)

    def text(x: int, y: int, body: str, size: int, fill: str = INK) -> None:
        draw.text((x, y), body, font=ImageFont.truetype(font_path, size), fill=fill)

    text(16, 24, "貸し出しを登録しました", 20)
    y = 48 + block
    for x, name, value in ((16, "冊数", "3冊"), (120, "返す日", "1月20日")):
        text(x, y, name, 12, SUB)
        text(x, y + 14 + label, value, 20)
    y += 14 + label + 24 + block
    draw.rounded_rectangle((16, y, 344, y + 160), radius, outline=LINE)
    for row, title in enumerate(("星の観察ノート", "はじめての編み物", "川の生きもの図鑑")):
        top = y + 1 + row * 53
        if row:
            draw.line((17, top, 343, top), fill=LINE)
        text(16 + inset, top + 18, title, 15)
        text(286, top + 19, "開く", 14, MAIN)
    draw.rounded_rectangle((16, 352, 344, 352 + button), 8, fill=MAIN)
    text(140, 352 + button // 2 - 8, "続けて登録", 16, "#ffffff")
    return image


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--font", required=True)
    font = parser.parse_args().font
    screen(font, 20, 2, 14, 36, 6).save(HERE / "before.png")
    screen(font, 16, 4, 12, 36, 6).save(HERE / "after-spacing.png")
    screen(font, 16, 4, 12, 44, 6).save(HERE / "after-touch.png")
    screen(font, 16, 4, 12, 44, 8).save(HERE / "after-corner.png")


if __name__ == "__main__":
    main()
