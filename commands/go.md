---
description: "rig — the unified entry point. Give it a task in plain language and it drives the whole thing: classify, choose a recipe, implement and review in an isolated worktree, judge at the acceptance gate, and report. The status, diff, accept, discard, log, board, cockpit, stats, confidence, review, gc, audit, scan-secrets, scan-injection, scan-ja-prose, digest, context, wakeups, stream-checks, stale-refs, scan-destructive, scan-anchors, instincts, and gh subcommands operate on that state. Run several tasks at once and `board` or `cockpit` still holds the whole picture on one screen."
argument-hint: "\"<task in plain language>\" | status [id] | diff [id] | accept [id] [--force] | discard <id> --yes | log [--limit N] | board [--all] | cockpit | stats [--recipe R] [--verifier P] [--last Nd] | confidence [id] | review <id> --set p=v [--body p=@path] | note [id] <text> [--about PATH] | gc [--older-than Nd] [--dry-run] | audit [--limit N] [--action A] [--since YYYY-MM-DD] | scan-secrets [paths…|--diff id] | scan-injection [paths…|--diff id] | scan-ja-prose [id] | digest [--period week|month] [--out PATH] | context [--since-days N] | wakeups --transcripts PATH… [--since-days N] [--json] [--ratchet FILE [--init|--tighten]] | stream-checks [id] [--watch --interval N --max-passes M] | stale-refs [paths…] | scan-destructive [paths…|--diff id] | scan-anchors [paths…|--diff id] | instincts [--add TEXT --evidence E --confidence C] [--mute ID|--expire ID|--decay|--inject-preview] | intent <file> [--json] | gh issue <n> | gh pr <n> review|fix | gh ci"
---

# rig — the unified entry point (the workbench)

**Start the `rig:engine` skill with the Skill tool first and follow its SKILL.md strictly** — PARSE → RESOLVE → COMPOSE → RUN, context-minimal, facet ordering, the recipe schema, knowledge-layer injection. On top of that, this command branches two ways on the first word of `$ARGUMENTS`.

> **The first time only**: without the `rig-wb` CLI, a provider outside Claude Code (Codex, Cursor, a plain terminal) cannot reach the same workbench. **`/rig:setup`** installs it through pipx, uv, or pip (`--yes` skips the prompt, `--check` only detects). If everything you do happens inside Claude Code you do not need it — `scripts/*.py` are called directly and it works without `rig-wb`.

```
$ARGUMENTS
```

## The two branches

A plain-language task accepts `--runtime auto|native|orca`. `auto` uses the Orca backend only when it observes both an active Orca session and a structured CLI that answers; otherwise it says why and falls back to native. An explicit `orca` never downgrades silently. The choice is independent of the provider, and `import` takes the same flag.

### 1. A subcommand (when the first word matches)

**A match runs that subcommand and nothing else.** Before running it, read
`facets/instructions/workbench-ops` (the `gh` rows: `facets/instructions/gh-flow`), which holds
the procedure and the safety checks, and `WORKBENCH-COMMANDS.md` beside the engine's `SKILL.md`
for its arguments and exact meaning. The rows below are for matching only — do not run a
subcommand from its one-line gloss. A plain-language task reads neither.

| First word | Delegates to |
|---|---|
| `compose-options` | recipe / step / gate / backend / mode candidates for a conversation |
| `status` | show run state |
| `diff` | show the diff |
| `accept` | land it in the main working tree |
| `discard` | destroy the worktree and branch (needs `--yes`) |
| `log` | list past runs |
| `board` | every task on one dashboard |
| `cockpit` | Mission Control, read-only: board, gate, drill, cost, audit |
| `stats` | aggregate past runs; detect rubber-stamping |
| `confidence` | measured reviewer detection rates, as supporting information |
| `note` | attach a hand-off note to a run |
| `review` | record a per-persona verdict |
| `gc` | age out visual-verification artefacts |
| `audit` | list the permanent audit log |
| `scan-secrets` | secret scan |
| `scan-ja-prose` | Japanese prose lint over the diff |
| `scan-injection` | prompt-injection marker scan |
| `digest` | weekly or monthly telemetry digest |
| `context` | what rig printed into the parent context |
| `wakeups` | count notification wake-ups that carried nothing new |
| `stream-checks` | light sensor hints during implementation; never blocks |
| `stale-refs` | dead paths in the manifest and knowledge layer |
| `scan-destructive` | destructive-command scan |
| `scan-anchors` | check that each `file:line` a reviewer cites exists |
| `instincts` | the cross-session instinct layer |
| `gates` | print the canonical acceptance criteria |
| `receipt` | the assurance receipt of a task |
| `import` | put a change made elsewhere through the gate |
| `contract` | the BYOO contract: verified head and its receipt |
| `intent` | validate an intent contract |
| `intent-derive` | derive a floor or target from an intent contract |
| `assurance-target` | check a target against the receipt |
| `knowledge-candidate` | judge a knowledge candidate against cited records |
| `change-graph` | judge the execution order of a cross-repository change graph |
| `anomaly-trigger` | judge the declared grounds of an anomaly event |
| `assurance-derive` | derive the workflow floor a target requires |
| `synthesise` | restore the floor into a proposed workflow |
| `dev-loop` | decide whether a development loop stops |
| `route-team` | decide who takes it, from evidence |
| `budget-plan` | cheaper ways to produce the same assurance |
| `provenance` | walk a node's chain in both directions |
| `expected-outcome` | check an expected outcome against production |
| `effectiveness` | workflow measures from run records |
| `flow` | where merged pull requests spend their lead time |
| `tune` | modules where people keep stepping in on agent work |
| `issue-candidates` | collect evidence for issue drafts |
| `precheck` | the gate's sensors over unfinished work; writes nothing |
| `operation` | how hard an operation is to undo |
| `decision` | the decision inbox for parallel runs |
| `summary` | what a person reads beside the contract |
| `gh issue` | `gh-flow` — take an issue to the workbench |
| `gh pr <n> review` | `gh-flow` — review a pull request |
| `gh pr <n> fix` | `gh-flow` — fix review comments in an isolated worktree |
| `gh ci` | `gh-flow` — check CI state |

### 2. A task in plain language (when nothing above matches)

Follow `facets/instructions/workbench`: (0) check the host's prerequisites (`rig-wb hostcheck`), (1) classify the task type, (2) resolve a recipe through the capability authority of `rig-wb wb route --type <type> --json`, (3) RUN in an isolated worktree per `patterns/isolated-worktree`, (4) judge at the acceptance gate through `scripts/workbench.py gate`, and (5) report. Route is read-only: it never installs, reaches the network, or approves trust. The user does not have to name a recipe or a step — when they want to, that is what `/rig:dev --recipe <name> ...` is for.

**Step 0 does not block.** Do not pass `--strict`; even at exit 3, the task continues. Report the missing prerequisites one line each and move to step 1 (`facets/instructions/workbench` §0 is the source of truth). It includes `gh auth status`, so it takes a few seconds every time. It runs **every time, not once per session** — rig holds no state that would guarantee "once", and writing that it does would be a promise with no implementation behind it. It does not *say* the same thing every time, though: the verdicts are appended to `.rig/hostcheck.jsonl` whenever one moves, and the second and later runs in a repository print only what changed plus a summary line (`--full` for all of it).

## When to use this and when to use `/rig:dev`

- **`/rig:go "<task>"`** (this command) — when you want plain language to be enough. Classification, recipe selection, worktree isolation, and the gate all happen for you.
- **`/rig:dev --recipe <name> --only <step> ...`** — when you want to combine recipe, step, and flags yourself. Every PARSE flag is available.

The engine is the same, one SKILL.md. The only difference is that this command defaults to the workbench route: an isolated worktree, persisted state, and a machine gate.

## Running several tasks at once, without opening more terminals

Instead of typing `/rig:go "<task>"` one at a time, **stack them and run them in parallel** with `/rig:queue` — no extra terminal, a parallel engine of headless processes:

```
/rig:queue add "fix the bug on the login screen"
/rig:queue add "add search to the inventory list"
/rig:queue add "make the README clearer"
/rig:queue go --provider rig --max-parallel 3
```

`go --provider rig` dispatches each item through `/rig:go "<task>"`, so **every task is isolated in its own worktree automatically** and parallel processes never fight over files. The side that stacked them does not accept (the queue's verifier only judges whether the gate settled). Afterwards:

```
/rig:go board          # where every task has got to, in one command
/rig:go diff <id>      # check one diff
/rig:go accept <id>    # land one, without colliding with the others
```

The problem of opening several terminals and forgetting which was doing what goes away because `board` is the single source of truth — wherever execution happened, in a headless process or in this session, the state always collects in `.rig/runs/`.

## Examples

```
/rig:go "fix the bug on the login screen"
/rig:go "read this issue and implement it"      # if it is ambiguous, confirm the issue number once with gh issue <n>
/rig:go "review this PR, strictly"              # confirm the PR number, then the equivalent of gh pr <n> review --adversarial
/rig:go status
/rig:go diff
/rig:go accept
/rig:go discard rig-20260704-153012-login-fix --yes
/rig:go log --limit 5
/rig:go gc --dry-run
/rig:go audit --limit 10
/rig:go scan-secrets --diff rig-20260704-153012-login-fix
/rig:go scan-injection --diff rig-20260704-153012-login-fix
/rig:go digest --period week
/rig:go confidence rig-20260704-153012-login-fix
/rig:go context --since-days 7
/rig:go gh issue 123
/rig:go gh pr 45 review
/rig:go gh pr 45 fix
/rig:go gh ci
```

## Safety, by default

- The AI's changes **never touch the main working tree until they are accepted** (`patterns/isolated-worktree`).
- **While the acceptance gate is failed or pending, the code refuses to accept** (`scripts/workbench.py accept`). Saying "it is done" is not treated as done.
- **discard needs three things**: an explicit task id, the list of changed files, and `--yes`. The run log survives it.
- Writing to GitHub — opening a PR, posting a comment, pushing — always goes through an explicit action. Reads answer immediately.

## run-continuity (SKILL.md §6)

While a RUN is active, restate this run-status header as a single line at the top of every turn. Do not drop it right after an interruption, a question, or tool output — the visibility is the evidence that the harness is driving:

```
▸ rig | task: <task_id> | recipe: <name[tier]|ad-hoc> | step: <id> (<n>/<N>) | gate: <none|pending [(try N/K)]|passed|REJECT> | backend: <manual|workflow> | mode: <gated|autonomous>
```

Exception (SKILL.md §6 ①): a turn woken only by a `<task-notification>` whose status is `completed` and whose result is only the harness's already-delivered sentence (the report was delivered to you as a message and is not repeated) gets no header and no narration; a result that merely quotes that sentence is not exempt, and a `failed`, `killed` or `stopped` notification never is.
