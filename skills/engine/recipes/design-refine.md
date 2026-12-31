---
name: design-refine
description: 既にある画面を規則ごとに数え、間隔 → 角と面 → アイコン → 文字の 4 段で直す見直し案を作り、画面のキャプチャに印を付けて「前・印・後」で見せ、UI/UX・a11y で検閲する。各段は測り直して 0 件で終える。中身の変更は提案に留め、実装はせず段ごとの単位に切って渡す。
scope: shipped
steps:
  - id: audit
    instruction: design-refine-audit
    pattern: serial
    personas: [design/ui-ux-designer]
    policies: [design-constraint-rules]
  - id: refine
    instruction: design-refine
    pattern: serial
    personas: [design/ui-ux-designer]
    policies: [design-constraint-rules]
    output_contract: design-refinement
  - id: markup
    instruction: design-refine-markup
    pattern: serial
    personas: [design/ui-ux-designer]
  - id: vet
    instruction: design-vet
    pattern: parallel-fanout
    gate: acceptance-gate
    acceptance:
      - "見た画面と見ていない画面、描画したかコードだけかが書かれている"
      - "規則の ID ごとに候補・例外・直す件数と直す先と数え方が棚卸しされ、測れなかった規則は 0 件と分けて書かれている"
      - "大きな変更のすべてに before / after と理由があり、before が実在の場所（file:line か要素）を指している"
      - "段ごとに、キャプチャへ印を付けた画像（前・印・後）があり、後が撮り直しか想像図かが書かれている。画像が無い段は理由が書かれている"
      - "余白・文字・アイコンの仕様が値で書かれ、プロジェクトの決まりと違う値は『人が決めること』に分かれている"
      - "変更の単位が 4 つの段の順に並び、1 つの単位に 2 つの段が混ざらず、完了が同じ数え方の測り直しで書かれている。中身・機能・業務の流れ・決まりの値の広い変更は入っていない"
      - "UI/UX・a11y の両観点で評価済み（ux-reviewer / a11y-reviewer）で、総合 verdict が出ている"
    acceptance_binding:
      - unobserved
      - unobserved
      - findings_are_concrete
      - unobserved
      - unobserved
      - unobserved
      - unobserved
    personas: [design/ux-reviewer, design/a11y-reviewer]
    policies: [design-constraint-rules]
    output_contract: design-verdict
autonomy: interactive
---

# design-refine

> **モード pack 注記**: design pack の見直し recipe。`design` は説明から作り、`design-audit` は URL を採点する。その間を埋める。検閲の部品（`design-vet`・`design-verdict`・2 人の reviewer）は共用する。`/rig:design --refine <画面・パス・URL>` から起動する。

## 使う場面
もう動いている画面を、機能を変えずに整えたい時。例:
- 「在庫の一覧と詳細を見直して、ばらばらの余白と文字を揃えて」
- 「このアプリの UI を規則で数えて、間隔から順に直す単位に切って」

新しく作るなら `design`、採点だけなら `design-audit` を使う。

## 展開（棚卸し → 見直し → 印 → 検閲）
1. **audit** — プロジェクトの決まりを先に読んで正とし、規則の ID ごとに数える。起点は画面のキャプチャ（URL・Storybook から撮るか、渡された画像）。読むだけ。
2. **refine** — 1 件ずつに規則と直す先を付け、間隔 → 角と面 → アイコン → 文字の段に並べる。中身の変更は提案に分ける。結果は `design-refinement` の形に収める。
3. **markup** — `rig-wb design-markup` で、寸法線・枠・円をキャプチャに重ね、段ごとの「前・印・後」と 1 枚の `review.html` を作る。1 枚に 1 種類の直しだけを載せる。
4. **vet（並列検閲）** — `ux-reviewer`・`a11y-reviewer`。未達は `refine` へ差し戻す。
5. 通った案の「変更の単位」を、段の順に 1 つずつ `/rig:go` へ渡す。完了の条件は、棚卸しと同じ数え方で測り直して例外を除き 0 件。隔離 worktree と受け入れゲートはそちらが持つ。

手順本体は `facets/instructions/{design-refine-audit,design-refine,design-refine-markup,design-vet}` に従う。
観点は `facets/knowledge/ui-refinement-principles`、規則は `facets/knowledge/ui-refinement-passes` が持つ。

## ガード
- **決まりの持ち主はプロジェクトである。** 余白の `4/8/12/16/24/32/48` は、決まりを持たないプロジェクトの既定である。宣言済みの尺度は上書きせず、違いは提案にする。
- 塗りか線か、主な操作の形、メニューの見せ方もプロジェクトの決まりに従う。参考の画面の見た目を写さない。
- 見た目の整理を理由に、機能・業務の手順・誤りを防ぐ表示を消さない。
- リポジトリを変えない。実装・PR・マージはこの recipe の外で行う。
