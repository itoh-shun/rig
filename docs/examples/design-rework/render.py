"""見本の HTML を画像にする。前も後も同じ手順で描く。

    python3 render.py <画面.html> <出力.png> [--width 1280] [--scale 1]

WeasyPrint（HTML と CSS を描く文書用の描画エンジン）と poppler の `pdftoppm` を使う。**ブラウザではない。**
hover・focus・JavaScript・影は描かれない。画面の幅で切り替わる指定を読まないので、狭い幅のときは
`@media (max-width: …)` の中身を常に効かせてから描く。実際の製品では、ブラウザで撮る。
"""
from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import tempfile

from weasyprint import CSS, HTML


def layout(source: str, width: int):
    """`width` px の 1 ページに描く。高さは中身に合わせる。"""
    narrow = re.sub(r"@media \(max-width: (\d+)px\)", lambda m: "@media all" if width <= int(m[1]) else "@media not all", source)

    def draw(height: int):
        return HTML(string=narrow).render(stylesheets=[CSS(string=f"@page {{ size: {width}px {height}px; margin: 0 }}")])

    body = next(b for b in draw(6000).pages[0]._page_box.descendants() if b.element_tag == "body")
    return draw(int(body.height + 0.999))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=pathlib.Path)
    parser.add_argument("image", type=pathlib.Path)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        pdf = pathlib.Path(work) / "page.pdf"
        layout(args.source.read_text(encoding="utf-8"), args.width).write_pdf(pdf)
        subprocess.run(["pdftoppm", "-png", "-singlefile", "-r", str(96 * args.scale), str(pdf),
                        str(args.image.with_suffix(""))], check=True)


if __name__ == "__main__":
    main()
