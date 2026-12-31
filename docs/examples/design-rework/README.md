# design-rework の見本

`/rig:design --rework` が、1 回の指示で画面を作り替えて見せるときの形。題材の管理画面は架空で、この見本のために作った。

![作り替えの前と後](compare.png)

狭い幅（390px）:

![狭い幅の前と後](compare-narrow.png)

段 6（図と細部）の「前・印・後」。棒の長さが数の比と合っていない所、5 つに分かれる円、右にそろわない金額に印が付く:

![段 6 の前・印・後](marked-charts.png)

## 中身の照合

```bash
rig-wb design-content before.html after.html --declared declared.json
```

文字 88（うち数 56）・読み上げの名前 8・見出しや入力欄など 20 を突き合わせ、**宣言していない違いは 0 件**。宣言した違いは 9 件で、
絵文字をアイコンに替えた 4 件（I1）と、色の丸だけだった状態の語を見える文字にした 5 件（C4）である。

直さずに残した所: 更新日の「2月30日」は元の画面のまま。おかしく見える値は直さず、報告に書く。
狭い幅では、棒の図の数字が縮んで小さい。幅ごとに図を描き分けるかは、人が決めることに回す。

## 作り直すとき

```bash
python3 make_sample.py                                # before.html と after.html
python3 make_sample.py --stages out                   # 段ごとの途中の画面も書く
python3 render.py before.html before.png              # 1280px。WeasyPrint と poppler が要る
python3 render.py after.html after.png --width 390
```

- `make_sample.py` — 段ごとの直しを `at(段, 前, 後)` で 1 か所に書いた元
- `declared.json` — 変えると決めた所と理由
- `render.py` — 前と後を同じ手順で画像にする。**ブラウザではない**ので、hover・focus・影・横送りの帯は写らない
