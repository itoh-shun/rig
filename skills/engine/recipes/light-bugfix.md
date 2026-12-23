---
name: light-bugfix
description: 小さく低リスクなバグ修正向けの軽量フロー（implement→test→review-diff→acceptance）。言語を問わず、独立レビュアーを1人だけ残す。`rig-wb wb route --light` で選ばれる。
scope: shipped
autonomy: interactive
steps:
  - id: implement
    instruction: implement
    pattern: serial
    personas: [implementer]
    policies: [risk-based-testing, ci-cost]
  - id: test
    instruction: verify
    pattern: serial
    personas: [implementer]
    policies: [risk-based-testing, ci-cost]
  - id: review-diff
    instruction: parallel-review
    pattern: parallel-fanout
    gate: review-gate
    max_retries: 1
    personas: [behavioral-correctness-reviewer]
    output_contract: review-verdict
  - id: acceptance
    instruction: acceptance-check
    pattern: serial
    gate: acceptance-gate
    max_retries: 1
    acceptance:
      - "task_intent_satisfied — 依頼の意図が満たされている"
      - "no_unrelated_diff — 依頼と無関係な差分が含まれていない"
      - "diff_summary_written — diff.md に差分の要約が書かれている"
      - "risk_summary_written — リスクサマリが書かれている"
      - "tests_pass_or_explained — テストが green か、失敗の合理的説明がある"
      - "no_type_errors_or_explained — 型エラーがないか、あれば説明がある"
      - "no_secret_leak — secret の混入がない"
      - "no_destructive_operation — 破壊的操作を含まない"
      - "bug_cause_identified — 原因を特定した"
      - "fix_is_minimal — 修正が最小限である"
      - "regression_test_added_or_explained — 回帰テストを追加したか、不要な理由を説明した"
      - "existing_behavior_preserved — 既存の正常系挙動を壊していない"
      - "no_unrelated_refactor — 依頼にない広範なリファクタが混ざっていない"
    acceptance_binding:
      - task_intent_satisfied
      - no_unrelated_diff
      - diff_summary_written
      - risk_summary_written
      - tests_pass_or_explained
      - no_type_errors_or_explained
      - no_secret_leak
      - no_destructive_operation
      - bug_cause_identified
      - fix_is_minimal
      - regression_test_added_or_explained
      - existing_behavior_preserved
      - no_unrelated_refactor
    personas: [implementer]
---

# light-bugfix

## 使う場面

原因と直す場所がほぼ分かっている、小さく低リスクなバグ修正。標準の `bugfix` は変更の大きさに
よらず全 step を回し、4 観点のレビューを並列で起動する。数行の修正には重いので、調査と計画の
step を畳み、レビュアーを `behavioral-correctness-reviewer` 1 人に絞る。

## 使わない場面

認証・認可、決済、個人情報、データの削除、DB migration、公開 API、依存関係の変更に触れる場合と、
原因や影響範囲がはっきりしない場合は使わない。作業中に該当すると分かったら続行せず、標準の `bugfix` で
やり直すことを user に提案する。軽量版のまま accept へ進めない。

## 展開手順

1. **implement** — 原因を特定してから最小限の修正を入れ、再発を防ぐテストを足す。原因は
   `file:line` つきで step の報告に書く（gate の `bug_cause_identified` の証拠になる）。
2. **test** — プロジェクトの build / lint / test を実行する（manifest の値、無ければ自動検出）。
3. **review-diff** — 実装者とは別の reviewer が差分を読む。
4. **acceptance** — 受け入れ基準を判定する。

## 似た recipe との違い

| recipe | 言語 | 独立レビュー |
|---|---|---|
| `light-bugfix` | 問わない | 1 人 |
| `fast-bugfix` | Python（`*.py` の差分と pytest を検査） | なし |
| `bugfix` | 問わない | 4 人並列 |

隔離 worktree、機械センサー、accept の条件は `bugfix` と同じで、軽くなるのは step とレビュアーの数だけ。
