---
name: light-feature
description: 小さく低リスクな機能追加向けの軽量フロー（clarify-requirements→write-tests→implement→test→review-diff→acceptance）。独立レビュアーは2人。`rig-wb wb route --light` で選ばれる。
scope: shipped
autonomy: interactive
steps:
  - id: clarify-requirements
    instruction: intake
    pattern: serial
    personas: [orchestrator]
  - id: write-tests
    instruction: write-tests-first
    pattern: serial
    personas: [implementer]
    policies: [ci-cost]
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
    personas: [behavioral-correctness-reviewer, test-reviewer]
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
      - "requirement_summary_written — 要件のサマリが書かれている"
      - "implementation_matches_requirement — 実装が要件と一致している"
      - "tests_added_or_explained — テストを追加したか、理由を説明した"
      - "public_api_changes_documented — 公開 API 変更が説明されている"
      - "migration_or_backward_compatibility_considered — 移行・後方互換性を検討した"
    acceptance_binding:
      - task_intent_satisfied
      - no_unrelated_diff
      - diff_summary_written
      - risk_summary_written
      - tests_pass_or_explained
      - no_type_errors_or_explained
      - no_secret_leak
      - no_destructive_operation
      - requirement_summary_written
      - implementation_matches_requirement
      - tests_added_or_explained
      - public_api_changes_documented
      - migration_or_backward_compatibility_considered
    personas: [implementer]
---

# light-feature

## 使う場面

既存の作りに沿って足せる、小さく低リスクな機能追加。標準の `feature` から調査・設計・文書更新の
独立した step を畳み、レビューを 4 人から `behavioral-correctness-reviewer` と `test-reviewer` の
2 人に絞る。

## 使わない場面

認証・認可、決済、個人情報、データの削除、DB migration、公開 API、依存関係の変更に触れる場合と、
原因や影響範囲がはっきりしない場合は使わない。作業中に該当すると分かったら続行せず、標準の `feature` で
やり直すことを user に提案する。軽量版のまま accept へ進めない。 新しい設計判断が要る場合も `feature` を使う。

## 展開手順

1. **clarify-requirements** — 完了条件を確定する。曖昧ならここで user に尋ねる。
2. **write-tests** — 足す振る舞いのテストを実装より先に書く。軽量版でもこの step は省かない
   （省くと成果物にテストが残らない実例があった。`feature` の展開手順 4 を参照）。
3. **implement** — 既存の作りに沿って実装し、必要な文書も同じ step で直す。
4. **test** — プロジェクトの build / lint / test を実行する（manifest の値、無ければ自動検出）。
5. **review-diff** — 実装者とは別の reviewer 2 人が差分を読む。
6. **acceptance** — 受け入れ基準を判定する。

隔離 worktree、機械センサー、accept の条件は `feature` と同じ。
