"""Per-agent hook adapters: turn each agent's hook payload into one shape, and answer in its format.

Field names and output formats follow each agent's hook documentation (checked 2026-12-10):
Claude Code (code.claude.com/docs/en/hooks), Codex (developers.openai.com/codex/hooks) and
Antigravity (antigravity.google/docs/hooks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

EVENTS = ("session-start", "pre-tool-use", "post-tool-use", "post-tool-use-failure", "stop")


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


_PATCH_PATH = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)


def paths_from_patch(patch: str) -> list[str]:
    return [(a or b).strip() for a, b in _PATCH_PATH.findall(patch)]


class Adapter:
    name = ""
    settings_hint = ""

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
    edit_tools = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

    def parse(self, event: str, payload: dict) -> HookInput:
        inp = HookInput(
            agent=self.name,
            event=event,
            cwd=Path(payload["cwd"]) if _str(payload.get("cwd")) else None,
            session_id=_str(payload.get("session_id")),
            model=_str(payload.get("model")),
            transcript_path=_str(payload.get("transcript_path")),
            stop_active=bool(payload.get("stop_hook_active")),
        )
        tool, args = payload.get("tool_name"), payload.get("tool_input") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            inp.paths = [p for p in (_str(args.get("file_path")), _str(args.get("notebook_path"))) if p]
        elif tool == "Bash":
            inp.tool_kind, inp.command = "shell", _str(args.get("command"))
            if event == "post-tool-use":
                inp.exit_code, inp.output = 0, _text(payload.get("tool_response"))
            elif event == "post-tool-use-failure":
                error = _text(payload.get("error"))
                inp.exit_code = None if payload.get("is_interrupt") else _exit_from_text(error.split("\n", 1)[0])
                inp.output = error
        if event == "stop" and not inp.model:
            inp.model = model_from_transcript(inp.transcript_path)
        return inp


class Codex(Adapter):
    name = "codex"
    edit_tools = {"apply_patch", "Edit", "Write"}

    def parse(self, event: str, payload: dict) -> HookInput:
        inp = HookInput(
            agent=self.name,
            event=event,
            cwd=Path(payload["cwd"]) if _str(payload.get("cwd")) else None,
            session_id=_str(payload.get("session_id")),
            model=_str(payload.get("model")),
            transcript_path=_str(payload.get("transcript_path")),
            stop_active=bool(payload.get("stop_hook_active")),
        )
        tool, args = payload.get("tool_name"), payload.get("tool_input") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            direct = _str(args.get("file_path")) or _str(args.get("path"))
            inp.paths = [direct] if direct else paths_from_patch(_text(args.get("command") or args.get("input")))
        elif tool == "Bash":
            inp.tool_kind, inp.command = "shell", _str(args.get("command"))
            if event == "post-tool-use":
                response = payload.get("tool_response")
                inp.output = _text(response)
                code = None
                if isinstance(response, dict):
                    for key in ("exit_code", "exitCode"):
                        if isinstance(response.get(key), int):
                            code = response[key]
                inp.exit_code = code if code is not None else _exit_from_text(inp.output)
        return inp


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
            cwd=Path(cwd) if cwd else None,
            session_id=_str(payload.get("conversationId")),
            model=_str(payload.get("modelName")),
            transcript_path=_str(payload.get("transcriptPath")),
            stop_active=bool(payload.get("continuationActive")),
            may_continue=reason in (None, "", "NO_TOOL_CALL") and payload.get("fullyIdle") is not False,
        )
        call = payload.get("toolCall") or {}
        tool, args = call.get("name"), call.get("args") or {}
        if tool in self.edit_tools:
            inp.tool_kind = "edit"
            inp.paths = [p for p in (_str(args.get("Path")),) if p]
        elif tool == "run_command":
            inp.tool_kind, inp.command = "shell", _str(args.get("CommandLine"))
            if event == "post-tool-use":
                error = _text(payload.get("error"))
                inp.output = error
                inp.exit_code = 0 if not error else _exit_from_text(error)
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
