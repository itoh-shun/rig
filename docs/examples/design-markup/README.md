# design-markup の見本

`/rig:design --refine` が、画面のどこをどう直すかを見せるときの形。題材の画面は架空で、この見本のために描いた。

![前・印・後を並べた画像](compare.png)

作り直すとき（日本語の書体のファイルが要る）:

```bash
python3 make_sample.py --font <書体>
rig-wb design-markup review.json --out out --font <書体>
```

- `review.json` — 指摘を書いた入力。書き方は `skills/engine/facets/instructions/design-refine-markup.md`
- `compare.png` — 出力のうち、段 1（余白）の 1 枚
