#!/usr/bin/env bash
# rig PR judge (frontier-engineering brief, stage 5).
#
# Runs on a pull request in CI and answers with rig's verdict, so the answer can be a
# status check. It produces nothing and changes nothing in the repository: it registers
# the PR head as an imported task (`wb import`) and reads `wb contract`, after running the
# deterministic light gate (`wb precheck`) — including the production credential sensor
# when the govern policy declares `production_credentials`.
#
# Exit status, which is what a required status check reads:
#   0  precheck did not fail, and contract is acceptable — or pending while
#      RIG_REQUIRE_ACCEPTABLE is not "true" (a person still decides the merge; brief §9-3)
#   1  precheck failed, or contract is not-acceptable, or pending under
#      RIG_REQUIRE_ACCEPTABLE=true
#   2  rig could not answer (execution-error, or the import was refused)
#
# Inputs (environment):
#   RIG_HEAD   the commit to judge (the PR head SHA). Required.
#   RIG_BASE   a ref that resolves locally to the base (e.g. origin/main). Required.
#   RIG_TYPE   task_type for the import (default: feature)
#   RIG_PRODUCER  who produced the change (default: github-pr)
#   RIG_PRODUCER_URL  optional link back to the PR, kept as provenance
#   RIG_REQUIRE_ACCEPTABLE  "true" makes pending fail the check (default: false)
#   RIG_OUT_DIR  where the JSON answers are written (default: a fresh temp dir)
#   RIG_WB     the rig-wb command (default: rig-wb)
set -euo pipefail

: "${RIG_HEAD:?RIG_HEAD is required (the PR head commit)}"
: "${RIG_BASE:?RIG_BASE is required (a ref for the base, e.g. origin/main)}"
type="${RIG_TYPE:-feature}"
producer="${RIG_PRODUCER:-github-pr}"
require="${RIG_REQUIRE_ACCEPTABLE:-false}"
out_dir="${RIG_OUT_DIR:-$(mktemp -d)}"
mkdir -p "$out_dir"
read -r -a wb <<< "${RIG_WB:-rig-wb}"
outputs="${GITHUB_OUTPUT:-/dev/null}"

field() {  # field <json file> <key>
  python3 -c 'import json,sys
try:
    print(json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2], "error"))
except Exception:
    print("error")' "$1" "$2"
}

git checkout -q --detach "$RIG_HEAD"

set +e
"${wb[@]}" wb precheck --base "$RIG_BASE" --json > "$out_dir/precheck.json"
set -e
pre="$(field "$out_dir/precheck.json" status)"

import_args=(wb import --head "$RIG_HEAD" --base "$RIG_BASE" --type "$type" --producer "$producer")
if [ -n "${RIG_PRODUCER_URL:-}" ]; then
  import_args+=(--producer-url "$RIG_PRODUCER_URL")
fi
set +e
"${wb[@]}" "${import_args[@]}" > "$out_dir/import.log" 2>&1
imported=$?
if [ "$imported" -eq 0 ]; then
  "${wb[@]}" wb contract --json > "$out_dir/contract.json"
else
  printf '{"status": "execution-error", "reason": "the import was refused; see import.log"}\n' \
    > "$out_dir/contract.json"
fi
set -e
verdict="$(field "$out_dir/contract.json" status)"

{
  echo "precheck=${pre}"
  echo "contract=${verdict}"
  echo "out_dir=${out_dir}"
} >> "$outputs"

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "## rig PR judge"
    echo ""
    echo "| check | answer |"
    echo "|---|---|"
    echo "| precheck (deterministic sensors) | \`${pre}\` |"
    echo "| contract | \`${verdict}\` |"
    echo ""
    echo "A pending contract means the gate has not been decided; a person still approves the merge."
  } >> "$GITHUB_STEP_SUMMARY"
fi

echo "rig PR judge: precheck=${pre} contract=${verdict}"
if [ "$verdict" = "execution-error" ] || [ "$verdict" = "error" ] || [ "$pre" = "error" ]; then
  exit 2
fi
if [ "$pre" = "fail" ] || [ "$verdict" = "not-acceptable" ]; then
  exit 1
fi
if [ "$verdict" = "pending" ] && [ "$require" = "true" ]; then
  exit 1
fi
exit 0
