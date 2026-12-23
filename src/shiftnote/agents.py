"""Per-agent hook adapters: turn each agent's hook payload into one shape, and answer in its format.

Field names and output formats follow each agent's hook documentation (checked 2026-12-10):
Claude Code (code.claude.com/docs/en/hooks), Codex (developers.openai.com/codex/hooks) and
Antigravity (antigravity.google/docs/hooks).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .util import native_path

EVENTS = ("session-start", "pre-tool-use", "post-tool-use", "post-tool-use-failure", "stop", "stop-failure")


@dataclass
class HookInput:
    agent: str
    event: str
    cwd: Path | None = None
    session_id: str | None = None
    model: str | None = None
    transcript_path: str | None = None
    tool_kind: str | None = None  # "shell", "edit" or None
    command: str | None = None
    paths: list[str] = field(default_factory=list)
    exit_code: int | None = None
    output: str = ""
    stop_active: bool = False  # this stop already follows a hook-requested continuation
    may_continue: bool = True  # False when asking the agent to continue would be wrong (e.g. user cancelled)
    source: str | None = None  # why the session started: startup, resume, clear, compact or fork
    error: str | None = None  # the turn ended on an error, e.g. a rate or usage limit (rate_limit)
    read_only: bool = False  # read-only dispatch or plan mode: must not force repo edits to stop


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = [value.get(k) for k in ("stdout", "stderr", "output", "aggregated_output", "formatted_output")]
        joined = "\n".join(p for p in parts if isinstance(p, str) and p)
        return joined or str(value)
    if isinstance(value, list):
        return "\n".join(_text(v) for v in value)
    return "" if value is None else str(value)


_EXIT = re.compile(r"(?i)(?:exit(?:ed with)? (?:code|status)|process exited with code)[:\s]+(-?\d+)")


def _exit_from_text(text: str) -> int | None:
    match = _EXIT.search(text)
    return int(match.group(1)) if match else None


def model_from_transcript(path: str | None) -> str | None:
    """Most recent model named in a Claude Code transcript (JSONL). Best effort: the format is internal."""
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 512 * 1024))
            data = fh.read().decode(errors="replace")
    except OSError:
        return None
    models = [m for m in re.findall(r'"model"\s*:\s*"([^"]+)"', data) if not m.startswith("<")]
    return models[-1] if models else None


_EXIT_KEY = re.compile(r'"exit_?code"\s*:\s*(-?\d+)', re.I)
_OUTPUT_KEYS = ("output", "stdout", "stderr", "aggregated_output", "formatted_output")


def _json_fragments(text: str, limit: int = 20) -> list[object]:
    """JSON values embedded in text, e.g. a result object after an "Output:" line."""
    decoder, found, pos = json.JSONDecoder(), [], 0
    while len(found) < limit:
        starts = [i for i in (text.find("{", pos), text.find("[", pos)) if i >= 0]
        if not starts:
            break
        start = min(starts)
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(value, (dict, list)):
            found.append(value)
        pos = end
    return found


def tool_result(response: object) -> tuple[int | None, str]:
    """Exit code and command output from a tool response of unknown shape (Codex reports JSON inside text)."""
    code: int | None = None
    outputs: list[str] = []
    texts: list[str] = []

    def walk(value: object, depth: int = 0) -> None:
        nonlocal code
        if depth > 8:
            return
        if isinstance(value, dict):
            for key in ("exit_code", "exitCode"):
                if isinstance(value.get(key), int) and not isinstance(value.get(key), bool):
                    code = value[key]
            for key, item in value.items():
                if key in _OUTPUT_KEYS and isinstance(item, str) and item.strip()[:1] not in ("{", "["):
                    outputs.append(item)
                else:
                    walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
        elif isinstance(value, str):
            fragments = _json_fragments(value)
            for fragment in fragments:
                walk(fragment, depth + 1)
            if not fragments:
                texts.append(value)
            if code is None:
                match = _EXIT_KEY.search(value)
                code = int(match.group(1)) if match else _exit_from_text(value)

    walk(response)
    output = "\n".join(o for o in outputs if o) or "\n".join(t for t in texts if t)
    return code, output


def codex_exit_from_rollout(path: str | None, call_id: str | None, tries: int = 3) -> int | None:
    """Exit code of a Codex command from its session log (rollout), matched by the hook's tool_use_id.

    Codex's hook payload has only the command output (checked with Codex 0.175.0), but its rollout logs an
    ``item_completed`` event with the exit code just before the hook runs. The rollout format is internal to
    Codex, so this is best effort: anything unexpected gives None ("unknown"), never a guess.
    """
    if not path or not call_id:
        return None
    for attempt in range(tries):
        try:
            with open(path, "rb") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 2 * 1024 * 1024))
                lines = fh.read().decode(errors="replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            if call_id not in line or "item_completed" not in line:
                continue
            try:
                item = (json.loads(line).get("payload") or {}).get("item") or {}
            except (json.JSONDecodeError, AttributeError):
                continue
            code = item.get("exit_code")
            if item.get("id") == call_id and isinstance(code, int) and not isinstance(code, bool):
                return code
        if attempt + 1 < tries:
            time.sleep(0.1)  # the log line is written a moment before the hook; give it a beat if it lags
    return None


_AG_EXIT = re.compile(r"Command exited with code (-?\d+)")


def antigravity_result(result: str, error: str) -> tuple[int | None, str]:
    """Exit code and output from Antigravity's run_command result text.

    The result reads "Command exited with code N." followed by "Command output:" (seen in Antigravity CLI
    1.5.27). The documented ``error`` field stays empty when a command merely exits non-zero.
    """
    match = _AG_EXIT.search(result)
    _, sep, after = result.partition("Command output:")
    output = after.strip() if sep else result.strip()
    if match:
        return int(match.group(1)), output
    if error:
        return _exit_from_text(error), error
    return None, output  # no exit code reported: unknown, not success


_PATCH_PATH = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)


def paths_from_patch(patch: str) -> list[str]:
    return [(a or b).strip() for a, b in _PATCH_PATH.findall(patch)]


class Adapter:
    name = ""
    settings_hint = ""
    context_limit: int | None = None  # most characters of session-start context the agent takes, if it has a limit

    def parse(self, event: str, payload: dict) -> HookInput:
        raise NotImplementedError

    def context(self, text: str) -> dict:
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}

    def deny(self, reason: str) -> dict:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }

    def block_stop(self, reason: str) -> dict:
        return {"decision": "block", "reason": reason}

    def nothing(self) -> dict | None:
        return None


class ClaudeCode(Adapter):
    name = "claude-code"
    # Longer additionalContext is replaced by a file path and a 2,000-character preview, and Claude isn't asked to
    # read the file (code.claude.com/docs/en/hooks, checked 2026-12-22).
    context_limit = 10_000
    edit_tools = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

    def parse(self, event: str, payload: dict) -> HookInput:
        inp = HookInput(
            agent=self.name,
            event=event,
            cwd=native_path(payload["cwd"]) if _str(payload.get("cwd")) else None,
            session_id=_str(payload.get("session_id")),
            model=_str(payload.get("model")),
            transcript_path=_str(payload.get("transcript_path")),
            stop_active=bool(payload.get("stop_hook_active")),
            source=_str(payload.get("source")),
            read_only=bool(payload.get("read_only")) or payload.get("permission_mode") == "plan",
        )
        if event == "stop-failure":  # StopFailure: the turn ended on an API error, such as a usage limit
            inp.error = _str(payload.get("error")) or "unknown"
            inp.may_continue = False
        tool, args = payload.get("tool_name"), payload.get("tool_input") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            inp.paths = [p for p in (_str(args.get("file_path")), _str(args.get("notebook_path"))) if p]
        elif tool in ("Bash", "PowerShell"):
            inp.tool_kind, inp.command = "shell", _str(args.get("command"))
            if event == "post-tool-use":
                inp.exit_code, inp.output = 0, _text(payload.get("tool_response"))
            elif event == "post-tool-use-failure":
                error = _text(payload.get("error"))
                inp.exit_code = None if payload.get("is_interrupt") else _exit_from_text(error.split("\n", 1)[0])
                inp.output = error
        if event in ("stop", "stop-failure") and not inp.model:
            inp.model = model_from_transcript(inp.transcript_path)
        return inp


class Codex(Adapter):
    name = "codex"
    edit_tools = {"apply_patch", "Edit", "Write"}

    def parse(self, event: str, payload: dict) -> HookInput:
        inp = HookInput(
            agent=self.name,
            event=event,
            cwd=native_path(payload["cwd"]) if _str(payload.get("cwd")) else None,
            session_id=_str(payload.get("session_id")),
            model=_str(payload.get("model")),
            transcript_path=_str(payload.get("transcript_path")),
            stop_active=bool(payload.get("stop_hook_active")),
            source=_str(payload.get("source")),
            read_only=bool(payload.get("read_only")),
        )
        tool, args = payload.get("tool_name"), payload.get("tool_input") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            direct = _str(args.get("file_path")) or _str(args.get("path"))
            inp.paths = [direct] if direct else paths_from_patch(_text(args.get("command") or args.get("input")))
        elif tool in ("Bash", "command_execution"):
            inp.tool_kind, inp.command = "shell", _str(args.get("command"))
            if event == "post-tool-use":
                inp.exit_code, inp.output = tool_result(payload.get("tool_response"))
                if inp.exit_code is None:
                    inp.exit_code = codex_exit_from_rollout(inp.transcript_path, _str(payload.get("tool_use_id")))
        return inp


# Stop reasons that mean the run was cut off rather than finished (antigravity.google/docs/hooks).
ANTIGRAVITY_ERRORS = {"ERROR", "MAX_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED"}


class Antigravity(Adapter):
    name = "antigravity"
    edit_tools = {"edit_file", "write_file"}

    def parse(self, event: str, payload: dict) -> HookInput:
        workspaces = payload.get("workspacePaths") or []
        cwd = _str(payload.get("cwd")) or (workspaces[0] if workspaces and isinstance(workspaces[0], str) else None)
        reason = payload.get("terminationReason")
        inp = HookInput(
            agent=self.name,
            event=event,
            cwd=native_path(cwd) if cwd else None,
            session_id=_str(payload.get("conversationId")),
            model=_str(payload.get("modelName")),
            transcript_path=_str(payload.get("transcriptPath")),
            stop_active=bool(payload.get("continuationActive")),
            may_continue=reason in (None, "", "NO_TOOL_CALL") and payload.get("fullyIdle") is not False,
            read_only=bool(payload.get("read_only")),
        )
        if event == "stop" and reason in ANTIGRAVITY_ERRORS:
            inp.error = reason.lower()  # e.g. "error" (with the message in "error"), "max_token_budget_exceeded"
        call = payload.get("toolCall") or {}
        tool, args = call.get("name"), call.get("args") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            inp.paths = [p for p in (_str(args.get("Path")),) if p]
        elif tool == "run_command":
            inp.tool_kind, inp.command = "shell", _str(args.get("CommandLine"))
            if event == "post-tool-use":
                inp.exit_code, inp.output = antigravity_result(
                    _text(payload.get("result")), _text(payload.get("error"))
                )
        return inp

    def context(self, text: str) -> dict:
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}

    def deny(self, reason: str) -> dict:
        return {"decision": "deny", "reason": reason}

    def block_stop(self, reason: str) -> dict:
        return {"decision": "continue", "reason": reason}

    def nothing(self) -> dict:
        return {}


ADAPTERS: dict[str, Adapter] = {a.name: a for a in (ClaudeCode(), Codex(), Antigravity())}
