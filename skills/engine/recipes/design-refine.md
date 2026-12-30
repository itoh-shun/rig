---
name: design-refine
description: 既にある画面を棚卸しし、4 つの目標（揃える・決まりにする・考えさせない・削る）で見直し案（before/after・余白/文字/アイコンの仕様・見直し後の画面）を作って UI/UX・a11y で検閲する。実装はせず、変更の単位に切って渡す。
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
  - id: vet
    instruction: design-vet
    pattern: parallel-fanout
    gate: acceptance-gate
    acceptance:
      - "見た画面と見ていない画面、描画したかコードだけかが書かれている"
      - "余白・文字・色・角の直書きが件数と数え方つきで棚卸しされ、尺度の外の値が分かれている"
      - "大きな変更のすべてに before / after と理由があり、before が実在の場所（file:line か要素）を指している"
      - "余白・文字・アイコンの仕様が値で書かれ、プロジェクトの決まりと違う値は『人が決めること』に分かれている"
      - "機能の削除・業務の流れの変更・決まりの値の広い変更が『変更の単位』に入っていない"
      - "UI/UX・a11y の両観点で評価済み（ux-reviewer / a11y-reviewer）で、総合 verdict が出ている"
    acceptance_binding:
      - unobserved
      - unobserved
      - findings_are_concrete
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
- 「このアプリの UI を棚卸しして、直す単位に切って」

新しく作るなら `design`、採点だけなら `design-audit` を使う。

## 展開（棚卸し → 見直し → 検閲）
1. **audit** — プロジェクトの決まりを先に読んで正とし、直書きの値と部品の書き方を数える。描画できれば画面も見る。読むだけ。
2. **refine** — 先に削り、残ったものを揃えて決まりにし、考えさせない形へ直す。結果は `design-refinement` の形に収める。
3. **vet（並列検閲）** — `ux-reviewer`・`a11y-reviewer`。未達は `refine` へ差し戻す。
4. 通った案の「変更の単位」を、1 つずつ `/rig:go` へ渡す。隔離 worktree と受け入れゲートはそちらが持つ。

手順本体は `facets/instructions/{design-refine-audit,design-refine,design-vet}` に従う。
観点は `facets/knowledge/ui-refinement-principles` が持つ。

## ガード
- **決まりの持ち主はプロジェクトである。** 余白の `4/8/12/16/24/32/48` は、決まりを持たないプロジェクトの既定である。宣言済みの尺度は上書きせず、違いは提案にする。
- 見た目の整理を理由に、機能・業務の手順・誤りを防ぐ表示を消さない。
- リポジトリを変えない。実装・PR・マージはこの recipe の外で行う。
