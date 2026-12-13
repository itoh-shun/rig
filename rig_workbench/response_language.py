"""Response-language enforcement for the plugin hooks.

A model asked to answer in Japanese still drifts into English now and then, most often after
a long run of English tool output, an English subagent report or a compaction. A sentence in
CLAUDE.md is a request; it loses recency as the turn grows and nothing checks that it held.
This module turns the request into a guide and a sensor:

- guide: ``SessionStart`` and ``UserPromptSubmit`` inject one short directive in the target
  language, so it sits next to the prompt the model is answering;
- sensor: ``Stop`` measures the prose of the reply that is about to end the turn. When it is
  plainly in another language, the hook blocks the stop once and asks for the same content
  rewritten. ``stop_hook_active`` is honoured, so a reply is sent back at most once.

The setting is read from, in order:

1. ``RIG_RESPONSE_LANGUAGE`` in the environment (a person's own setting; put it in the ``env``
   block of ``~/.claude/settings.json`` to apply it everywhere);
2. ``response_language`` in the project manifest ``.claude/rig.md``, only when the manifest is
   trusted (the same consent gate every other manifest key passes).

``off`` (or an empty value, or no setting at all) disables everything, and every failure path
is silent: a hook that cannot read its input must not break the session it runs in.

The sensor only judges ``ja`` and ``en``. Any other code still gets the directive, but the
Stop check stays silent rather than guess at a script it has no rule for.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys
from dataclasses import dataclass
from typing import Protocol

from .ports.local import OS_ENV

ENV_KEY = "RIG_RESPONSE_LANGUAGE"
MANIFEST_KEY = "response_language"
TAG = "[rig response-language]"

#: Codes the Stop sensor can judge. Others get the directive only.
MEASURED = ("ja", "en")

_ALIASES = {
    "ja": "ja", "jp": "ja", "japanese": "ja", "日本語": "ja", "ja-jp": "ja",
    "en": "en", "english": "en", "英語": "en", "en-us": "en", "en-gb": "en",
}
_OFF = {"", "off", "none", "auto", "false", "0"}
_CODE_RE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8}){0,3}$")
#: BCP 47 tags in practice stay well under this; the cap keeps a value from carrying prose.
MAX_CODE_LEN = 35

_DIRECTIVES = {
    "ja": (f"{TAG} ユーザーへの応答は必ず日本語で書く。ツールの出力・サブエージェントの報告・"
           "資料が英語でも、説明・要約・質問・報告は日本語にする。コード・コマンド・識別子・"
           "ファイルパス・引用は原文のまま残す。"),
    "en": (f"{TAG} Always write your replies to the user in English, even when tool output, "
           "subagent reports or source material are in another language. Keep code, commands, "
           "identifiers, file paths and quotations as they are."),
}

_REWRITE = {
    "ja": (f"{TAG} 直前の応答が日本語で書かれていませんでした。同じ内容を日本語で書き直して、"
           "もう一度応答してください。コード・コマンド・識別子・ファイルパス・引用は原文のまま"
           "残してください。"),
    "en": (f"{TAG} Your last reply was not written in English. Rewrite the same content in "
           "English and reply again. Keep code, commands, identifiers, file paths and "
           "quotations as they are."),
}


def normalize(value: object) -> str | None:
    """A language code, or None when the value switches enforcement off or is unusable.

    YAML reads an unquoted `off` / `no` as False, so False is the off switch too.
    """
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    if key in _OFF:
        return None
    if key in _ALIASES:
        return _ALIASES[key]
    return key if len(key) <= MAX_CODE_LEN and _CODE_RE.match(key) else None


def is_valid_setting(value: object) -> bool:
    """True for a value `normalize` accepts, including an explicit off switch."""
    if value is False:
        return True
    return isinstance(value, str) and (value.strip().lower() in _OFF or normalize(value) is not None)


def directive(lang: str) -> str:
    return _DIRECTIVES.get(lang) or (
        f"{TAG} Always write your replies to the user in the language with the code "
        f"'{lang}'. Keep code, commands, identifiers, file paths and quotations as they are.")


def rewrite_request(lang: str) -> str:
    return _REWRITE.get(lang) or (
        f"{TAG} Your last reply was not in the language with the code '{lang}'. Rewrite it.")


# ── measuring prose ────────────────────────────────────────────────────────────────────────

_FENCE_RE = re.compile(r"(```|~~~).*?(\1|\Z)", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
# Paths and URLs are matched over printable ASCII only. Japanese has no spaces, so `\S`
# would swallow the whole sentence around a single `/` and erase the prose being judged.
_URL_RE = re.compile(r"\b(?:https?|file|ssh)://[\x21-\x7e]+")
_LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")
_TAG_RE = re.compile(r"<[^>\n]{1,200}>")
_PATHLIKE_RE = re.compile(r"[\x21-\x7e]*[/\\][\x21-\x7e]*")
_QUOTE_LINE_RE = re.compile(r"^[ \t]*>.*$", re.MULTILINE)
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_JA_CHAR_RE = re.compile(r"[぀-ヿㇰ-ㇿ㐀-䶿一-鿿ｦ-ﾟ]")


@dataclass(frozen=True)
class ProseCount:
    ja_chars: int
    latin_words: int


def strip_non_prose(text: str) -> str:
    """Remove what keeps its original language on purpose: code, quotes, URLs, paths, markup."""
    for pattern in (_FENCE_RE, _INLINE_CODE_RE, _QUOTE_LINE_RE, _URL_RE, _LINK_TARGET_RE,
                    _TAG_RE, _PATHLIKE_RE):
        text = pattern.sub(" ", text)
    return text


def count_prose(text: str) -> ProseCount:
    prose = strip_non_prose(text)
    return ProseCount(len(_JA_CHAR_RE.findall(prose)), len(_LATIN_WORD_RE.findall(prose)))


#: Below this many English words the reply is too short to judge ("OK", a lone command name).
MIN_LATIN_WORDS = 10
#: Below this many Japanese characters an English reply is not judged as drifting.
MIN_JA_CHARS = 20


def drifted(text: str, lang: str) -> bool:
    """True when the prose of `text` is plainly not in `lang`.

    Deliberately one-sided. A Japanese reply full of English identifiers is still Japanese,
    so for ``ja`` the reply has to carry at least MIN_LATIN_WORDS English words *and* fewer
    than half as many Japanese characters as English words. A Japanese sentence carries 15
    or more characters, so a reply that explains itself in Japanese stays on the right side
    even around quoted English. A one-word Japanese lead-in to an English paragraph does not:
    that reply is in English, which is what the person asked not to get.
    """
    count = count_prose(text)
    if lang == "ja":
        return count.latin_words >= MIN_LATIN_WORDS and count.ja_chars * 2 < count.latin_words
    if lang == "en":
        return count.ja_chars >= MIN_JA_CHARS and count.latin_words * 2 < count.ja_chars
    return False


# ── reading the setting ──────────────────────────────────────────────────────────────────────

class _Silent:
    def out(self, text: str = "") -> None:
        pass

    def err(self, text: str = "") -> None:
        pass


def _already_trusted(path: pathlib.Path) -> bool:
    """Whether the manifest's current bytes were consented to before. Reads the trust store only.

    `ensure_manifest_trusted` would also *record* consent when RIG_ALLOW_PROJECT_MANIFEST=1
    is set. A hook that fires on every prompt must not turn a variable meant for one command
    into a permanent, silent grant: the pre-push hook later runs that manifest's commands.
    """
    import hashlib

    from .orchestrate.recipes import _load_trust_store
    resolved = path.resolve()
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    return _load_trust_store().get(str(resolved)) == digest


def manifest_setting(project: pathlib.Path) -> object:
    """`response_language` from an already-trusted `.claude/rig.md`, else None.

    Never prints, never exits, never records consent.
    """
    path = project / ".claude" / "rig.md"
    if not path.is_file():
        return None
    try:
        from .orchestrate.recipes import parse_frontmatter
        if not _already_trusted(path):
            return None
        data = parse_frontmatter(path, out=_Silent())
    except BaseException:  # noqa: BLE001 — a hook must fail open, SystemExit included
        return None
    return data.get(MANIFEST_KEY) if isinstance(data, dict) else None


class _Getter(Protocol):
    """The one method of the `Env` port this module uses (a plain dict satisfies it too)."""

    def get(self, name: str, default: str | None = None) -> str | None:
        ...


def resolve(env: _Getter, project: pathlib.Path) -> str | None:
    value = env.get(ENV_KEY)
    if value is not None:
        return normalize(value)
    return normalize(manifest_setting(project))


# ── reading the reply ────────────────────────────────────────────────────────────────────────

def _text_blocks(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b.get("text", "") for b in content
                if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    return []


def _is_user_prompt(entry: dict) -> bool:
    if entry.get("type") != "user":
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        return not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return isinstance(content, str)


#: Only the tail of the transcript is read; the reply being judged is at its end.
TRANSCRIPT_TAIL_BYTES = 2 * 1024 * 1024


def _tail(path: pathlib.Path) -> str:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - TRANSCRIPT_TAIL_BYTES))
        data = handle.read()
    text = data.decode("utf-8", errors="replace")
    return text.split("\n", 1)[1] if size > TRANSCRIPT_TAIL_BYTES and "\n" in text else text


def last_reply(transcript: pathlib.Path) -> str:
    """The assistant text written since the last user prompt in a Claude Code transcript.

    Reads only the last TRANSCRIPT_TAIL_BYTES, dropping the first (possibly cut) line.
    """
    texts: list[str] = []
    for line in _tail(transcript).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if _is_user_prompt(entry):
            texts = []
        elif entry.get("type") == "assistant":
            texts.extend(_text_blocks((entry.get("message") or {}).get("content")))
    return "\n".join(texts)


# ── the hook ─────────────────────────────────────────────────────────────────────────────────

def _context(event: str, text: str) -> str:
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                      ensure_ascii=False)


def handle(payload: dict, *, env: _Getter, project: pathlib.Path,
           host: str) -> str:
    """The hook's stdout for one event ('' for nothing). `host` is 'claude' or 'codex'."""
    lang = resolve(env, project)
    if lang is None:
        return ""
    event = payload.get("hook_event_name")
    if event in ("SessionStart", "UserPromptSubmit"):
        return _context(event, directive(lang))
    if event != "Stop" or host != "claude" or lang not in MEASURED:
        return ""
    if payload.get("stop_hook_active"):
        return ""
    reply = payload.get("last_assistant_message")
    if not isinstance(reply, str):
        transcript = payload.get("transcript_path")
        if not isinstance(transcript, str) or not os.path.isfile(transcript):
            return ""
        reply = last_reply(pathlib.Path(transcript))
    if not drifted(reply, lang):
        return ""
    return json.dumps({"decision": "block", "reason": rewrite_request(lang)}, ensure_ascii=False)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "null")
        if not isinstance(payload, dict):
            return 0
        host = "codex" if OS_ENV.get("PLUGIN_ROOT") else "claude"
        project = pathlib.Path(payload.get("cwd") or os.getcwd())
        out = handle(payload, env=OS_ENV, project=project, host=host)
    except Exception:  # noqa: BLE001 — fail open; a broken hook must not break the session
        return 0
    if out:
        sys.stdout.write(out + "\n")
    return 0

