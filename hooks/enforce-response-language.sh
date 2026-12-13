#!/usr/bin/env sh
# rig response-language — SessionStart / UserPromptSubmit / Stop hook.
# Off unless RIG_RESPONSE_LANGUAGE (or `response_language` in a trusted
# .claude/rig.md) names a language. SessionStart and UserPromptSubmit inject a
# one-line directive; Stop sends a reply that drifted into another language back
# once for a rewrite (stop_hook_active is honoured). The logic and every
# fail-open path live in rig_workbench/response_language.py.

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
command -v python3 >/dev/null 2>&1 || exit 0
# Fast path for everyone who has not opted in: this runs on every prompt, and starting
# Python only to learn that nothing is configured cost ~120 ms a prompt.
# Claude Code runs hooks in the session's directory, which is the payload's `cwd` that the
# Python side reads; the match is loose (any mention) so indentation or quoting cannot hide it.
if [ -z "${RIG_RESPONSE_LANGUAGE+set}" ] && ! grep -qs 'response_language' "$PWD/.claude/rig.md"; then
  exit 0
fi
# By path and isolated (-I): `python3 -m` would import from the project's working directory
# first, letting a cloned repository run its own `rig_workbench/` through this hook.
python3 -I "$ROOT/scripts/response_language_hook.py" 2>/dev/null
exit 0
