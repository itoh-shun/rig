---
name: design-rework
description: 既にある画面を、1 回の指示で実際に作り替えて見せる。隔離 worktree の中で、間隔 → 角と面 → アイコン → 文字 → 色 → 図と細部の順に規則で直し、文字・数・リンク・入力欄が前と同じかを機械で照合し、撮り直した前後の画像を出して UI/UX・a11y で検閲する。元のツリーへの取り込みは人が決める。
scope: shipped
steps:
  - id: audit
    instruction: design-refine-audit
    pattern: serial
    personas: [design/ui-ux-designer]
    policies: [design-constraint-rules]
  - id: baseline
    instruction: design-rework-baseline
    pattern: serial
    personas: [design/ui-ux-designer]
  - id: apply
    instruction: design-rework-apply
    pattern: serial
    personas: [implementer, design/ui-ux-designer]
    policies: [design-constraint-rules, comment-policy]
    output_contract: design-rework
  - id: markup
    instruction: design-refine-markup
    pattern: serial
    personas: [design/ui-ux-designer]
  - id: vet
    instruction: design-vet
    pattern: parallel-fanout
    gate: acceptance-gate
    acceptance:
      - "作り替えの差分がすべて隔離 worktree の中にあり、利用者の作業ツリーが変わっていない"
      - "前と後の画像が、同じ幅・同じ状態・同じ手順で撮った実際の画面である。撮っていない状態は理由が書かれている"
      - "rig-wb design-content が全部の幅と状態で終了コード 0 であり、宣言した違いは理由つきで、許された種類に収まっている"
      - "6 つの段が順に終わり、段ごとの件数が同じ数え方の前後で書かれ、測れなかった規則は 0 件と分けて書かれている"
      - "プロジェクトのテストが変更前と同じか、違いの理由が書かれている。操作の受け口と業務の手順が変わっていない"
      - "機能・並び順・決まりの値を広く変える案は、作り替えに混ざらず『人が決めること』に分かれている"
      - "UI/UX・a11y の両観点で評価済み（ux-reviewer / a11y-reviewer）で、総合 verdict が出ている"
    acceptance_binding:
      - unobserved
      - unobserved
      - unobserved
      - unobserved
      - tests_pass_or_explained
      - unobserved
      - unobserved
    personas: [design/ux-reviewer, design/a11y-reviewer]
    policies: [design-constraint-rules]
    output_contract: design-verdict
autonomy: autonomous
---

# design-rework

> **モード pack 注記**: design pack の作り替え recipe。`design-refine` は案を作って止まる。こちらは同じ規則で実際に直し、前後の画像まで出す。`/rig:design --rework <画面かソースのパス>` から起動する。`--refine` の動きは変えない。

## 使う場面
動いている画面を、中身を変えずに一気に整えたい時。例:
- 「この在庫の一覧を作り替えて、前と後を見せて」
- 「生成したままの管理画面を、うちの決まりに合わせて作り直して。数字は全部そのまま」

直すソースが無い（画像や公開 URL だけ）、または画面を描画できないなら `design-refine` を使う。

## 展開（棚卸し → 控える → 直す → 印 → 検閲）
1. **audit** — `design-refine` と同じ棚卸し。規則の ID ごとに数える。段 5・6 は `ui-rework-passes` の規則で足す。
2. **baseline** — 隔離 worktree を作り、前の画面を撮り、中身を書き出し、変更前のテストを流す。
3. **apply** — 6 つの段を 1 つずつ、測る → 直す → 測り直す → 照合する → 区切る。値はプロジェクトの決まりが先。
4. **markup** — 前・印・後を並べる。後は撮り直した画面である。
5. **vet（並列検閲）** — `ux-reviewer`・`a11y-reviewer`。未達は `apply` へ差し戻す。
6. 前後の画像と照合の結果を示して止まる。取り込みは利用者の返事を待って `rig-wb wb accept`。

- 手順: `facets/instructions/{design-refine-audit,design-rework-baseline,design-rework-apply,design-refine-markup,design-vet}`
- 規則: `facets/knowledge/{ui-refinement-passes,ui-rework-passes}`
- 観点: `facets/knowledge/ui-refinement-principles`

## ガード
- **書き込みは隔離 worktree の中だけ。** 起動の 1 回の指示は作り替えて見せる了承であり、取り込む了承ではない。
  だから途中の step では確認を挟まず（`autonomy: autonomous`）、取り込みの前では必ず止まる。検閲のゲートは外れない。
- **決まりの持ち主はプロジェクトである。** 参考の画面の色・部品・配置を写さない。決まりが無いときだけ既定の値を名前つきで置く。
- **中身は契約である。** 文字・数・リンク・入力欄を、照合を通すために書き換えない。宣言は理由つきで、`design-rework-apply` ③ の 4 種類だけ。
- 見た目の整理を理由に、機能・業務の手順・誤りを防ぐ表示を消さない。元の数が無い図を描かない。
- 前後の画像を撮れないなら作り替えない。想像図で代えない。

## 参考にした考え方
「先に中身を書き出し、1 層ずつ直し、最後に突き合わせる」進め方は、MIT の `yasirnoori/unslop-dashboard` を参考にした。
見た目・CSS・部品・配色は写していない。
