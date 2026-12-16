---
name: issue-supply
description: 着手待ちを縮めるため、既にある証拠（wb tune の候補・修正の結び付いていない障害・Issue の無い TODO）から Issue の下書きを作る recipe。開いている Issue と重複を除き、別の担い手が根拠の無い記述を落とす。起票はしない。採否と起票は人が決める。
scope: shipped
steps:
  - id: collect
    instruction: issue-supply
    pattern: serial
    personas: [planner]
  - id: draft
    instruction: issue-supply
    pattern: serial
    personas: [planner]
    output_contract: issue-draft
  - id: verify
    instruction: issue-supply
    pattern: serial
    personas: [finding-verifier]
    output_contract: issue-draft
    policies: [independent-verification]
    gate: acceptance-gate
    acceptance:
      - "各下書きが issue-candidates の候補 1 件に対応し、key 行を本文の末尾に持つ"
      - "各下書きの根拠がすべて候補の evidence にあり、足した事実が無い"
      - "各下書きの受け入れ基準が、コマンド・テスト・観察のどれかで確かめられる"
      - "duplicate の候補から下書きを作っていない。related の候補は同じ場所の Issue を名指している"
      - "GitHub に Issue を作っていない"
    acceptance_binding: [unobserved, unobserved, unobserved, unobserved, unobserved]
autonomy: interactive
---

# issue-supply

> 設計ブリーフ §12「律速と打ち手」の「Issue の供給」を受け持つ recipe。PB-SaaS/joy-pla-one の実測では、
> Issue の作成から最初のコミットまでが中央値 23 時間で、実装（中央値 16 分）よりはるかに長かった。
> エージェントが下書きを用意し、人は採否だけを決める形で、この待ちを縮める。

## 使う場面

通常の開発の流れ（bugfix・feature など）の中では使わない。手元の作業を進める recipe ではなく、
次に着手する作業を用意する recipe である。

- 定期の棚卸し: 週に 1 回、リリースの直後、計画を立てる前。
- 着手できる Issue の在庫が少ないとき。
- `rig-wb wb tune` を回し、介入が繰り返す場所の候補が出たとき。
- `record-outcome` で障害を記録し、修正がまだ結び付いていないとき。

## 展開

1. **collect** — `rig-wb wb issue-candidates --repo <owner/name> [--tune <wb tune --json の出力>] --json` を回す。
   根拠は決定的に集め、開いている Issue と突き合わせる。エージェントは候補を足さない。
2. **draft** — `duplicate` 以外の候補ごとに、`output-contracts/issue-draft` の形で下書きを書く。
   書く場所は run の `issues/` の下で、1 件 1 ファイルとする。
3. **verify** — 生成した担い手とは別の担い手が、受け入れ基準を照合する。
4. **人の採否** — 下書きの一覧を示して終える。起票は人が行う。人に頼まれて起票する場合も、
   外への公開にあたるので、起票する下書きを示して確かめてから行う。

手順本体は `facets/instructions/issue-supply`、形は `output-contracts/issue-draft` に従う。

## ガード

- 根拠は `issue-candidates` の evidence だけ。原因の推測は「推測」と書き、事実の欄に入れない。
- `related` は同じ場所を扱う開いている Issue があるという印であり、重複とは限らない。捨てずに関連 Issue として名指し、既に覆われているかの判断を人に渡す。
- 方向性（どの問題を解くか）を決めるのは人である。下書きは提案であり、優先度を決めない。
