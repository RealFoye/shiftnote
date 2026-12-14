"""``shiftnote install``: wire the protocol into Claude Code, Codex, Antigravity and git."""

from __future__ import annotations

import json
import shlex
import stat
import sys
from pathlib import Path

from . import gitutil

GIT_HOOK_MARK = "# shiftnote pre-commit hook"
ANTIGRAVITY_KEY = "shiftnote"

# Where shared hooks look for shiftnote: on PATH, else the project's own virtualenv.
VENV_SHIFTNOTE = ".venv/bin/shiftnote"

GIT_HOOK = f"""\
#!/bin/sh
{GIT_HOOK_MARK}: with the goal lock on, refuse commits whose goal-layer files differ from the last approval.
if command -v shiftnote >/dev/null 2>&1; then
  exec shiftnote check --staged
elif [ -x {VENV_SHIFTNOTE} ]; then
  exec {VENV_SHIFTNOTE} check --staged
fi
echo "shiftnote not found; skipping the goal-layer check" >&2
"""


def _command(local: bool) -> str | None:
    """The shiftnote command for --local hooks: this interpreter. Shared hooks resolve it at run time."""
    return f"{shlex.quote(sys.executable)} -m shiftnote" if local else None


def hook_command(cmd: str | None, args: str) -> str:
    """Shell command for one hook.

    Shared hooks are committed and run on every collaborator's machine, so they find shiftnote at run time:
    on PATH, else in the project's .venv. Without either they do nothing and exit 0, so a collaborator who
    has not installed shiftnote sees no hook errors.
    """
    if cmd:
        return f"{cmd} {args}"
    return (
        f"sh -c 'if command -v shiftnote >/dev/null 2>&1; then exec shiftnote {args}; "
        f"elif [ -x {VENV_SHIFTNOTE} ]; then exec {VENV_SHIFTNOTE} {args}; fi'"
    )


def _handler(cmd: str | None, agent: str, event: str, timeout: int | None = None) -> dict:
    handler = {"type": "command", "command": hook_command(cmd, f"hook {agent} {event}")}
    if timeout:
        handler["timeout"] = timeout
    return handler


def claude_code_hooks(cmd: str | None) -> dict[str, list[dict]]:
    a = "claude-code"
    return {
        "SessionStart": [{"hooks": [_handler(cmd, a, "session-start", 900)]}],
        "PreToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit", "hooks": [_handler(cmd, a, "pre-tool-use")]}],
        # Edits fire too, so a handoff change is credited to the session that made it straight away.
        "PostToolUse": [
            {"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit", "hooks": [_handler(cmd, a, "post-tool-use", 60)]}
        ],
        "PostToolUseFailure": [{"matcher": "Bash", "hooks": [_handler(cmd, a, "post-tool-use-failure", 60)]}],
        "Stop": [{"hooks": [_handler(cmd, a, "stop", 900)]}],
    }


def codex_hooks(cmd: str | None) -> dict[str, list[dict]]:
    a = "codex"
    return {
        "SessionStart": [{"hooks": [_handler(cmd, a, "session-start", 900)]}],
        "PreToolUse": [{"matcher": "apply_patch|Edit|Write", "hooks": [_handler(cmd, a, "pre-tool-use", 60)]}],
        "PostToolUse": [{"matcher": "Bash|apply_patch|Edit|Write", "hooks": [_handler(cmd, a, "post-tool-use", 60)]}],
        "Stop": [{"hooks": [_handler(cmd, a, "stop", 900)]}],
    }


def antigravity_hooks(cmd: str | None) -> dict:
    # No PreToolUse guard: Antigravity's "allow" semantics for a pass-through answer are not documented,
    # and a wrong answer could change the user's permission prompts.
    a = "antigravity"
    return {
        "SessionStart": [_handler(cmd, a, "session-start", 900)],
        "PostToolUse": [
            {"matcher": "run_command|edit_file|write_file", "hooks": [_handler(cmd, a, "post-tool-use", 60)]}
        ],
        "Stop": [_handler(cmd, a, "stop", 900)],
    }


def _is_ours(handler: object) -> bool:
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and (
        command.startswith("shiftnote hook ")
        or " -m shiftnote hook " in command
        or (command.startswith("sh -c 'if command -v shiftnote ") and "exec shiftnote hook " in command)
    )


def _without_ours(groups: list) -> list:
    """A matcher group may include another tool's handlers next to ours."""
    kept = []
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list) or not any(_is_ours(h) for h in handlers):
            kept.append(group)
            continue
        others = [h for h in handlers if not _is_ours(h)]
        if others:
            kept.append({**group, "hooks": others})
    return kept


def merge_hooks(hooks: dict, ours: dict[str, list[dict]]) -> dict:
    """Replace earlier shiftnote hook groups with ``ours``; leave every other hook untouched."""
    for event, groups in ours.items():
        existing = hooks.get(event, [])
        if not isinstance(existing, list):
            raise ValueError(f"hooks.{event} is not a list")
        hooks[event] = _without_ours(existing) + groups
    return hooks


def _load(path: Path, rel: str) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"{rel} is not valid JSON ({exc}); fix it first, nothing was changed") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{rel} is not a JSON object; nothing was changed")
    return data


def _dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _nested(root: Path, rel: str, ours: dict[str, list[dict]]) -> None:
    """Claude Code and Codex: {"hooks": {Event: [matcher groups]}}."""
    path = root / rel
    data = _load(path, rel)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"'hooks' in {rel} is not an object; nothing was changed")
    merge_hooks(hooks, ours)
    _dump(path, data)


def _remove_ours(root: Path, rel: str) -> bool:
    """Drop shiftnote's hook groups from a Claude Code settings file, keeping everything else in it."""
    path = root / rel
    data = _load(path, rel)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        remaining = _without_ours(groups)
        if remaining != groups:
            changed = True
            if remaining:
                hooks[event] = remaining
            else:
                del hooks[event]
    if not changed:
        return False
    if not hooks:
        del data["hooks"]
    _dump(path, data)
    return True


def install_claude_code(root: Path, *, local: bool = False) -> list[str]:
    rel = ".claude/settings.local.json" if local else ".claude/settings.json"
    _nested(root, rel, claude_code_hooks(_command(local)))
    done = [f"wrote SessionStart, PreToolUse, PostToolUse, PostToolUseFailure and Stop hooks to {rel}"]
    if not local and _remove_ours(root, ".claude/settings.local.json"):
        done.append("removed the earlier --local shiftnote hooks from .claude/settings.local.json (no double runs)")
    # Claude Code reads CLAUDE.md; point it at the protocol in AGENTS.md.
    claude_md = root / "CLAUDE.md"
    text = claude_md.read_text(encoding="utf-8") if claude_md.is_file() else ""
    if "@AGENTS.md" not in text:
        claude_md.write_text((text.rstrip() + "\n\n" if text.strip() else "") + "@AGENTS.md\n", encoding="utf-8")
        done.append(f"{'added @AGENTS.md to' if text else 'created'} CLAUDE.md")
    return done


def install_codex(root: Path, *, local: bool = False) -> list[str]:
    _nested(root, ".codex/hooks.json", codex_hooks(_command(local)))
    return [
        "wrote SessionStart, PreToolUse, PostToolUse and Stop hooks to .codex/hooks.json",
        "Codex loads project hooks only in trusted projects, and asks you to review new hooks: run /hooks in Codex.",
    ]


def install_antigravity(root: Path, *, local: bool = False) -> list[str]:
    rel = ".agents/hooks.json"
    path = root / rel
    data = _load(path, rel)
    data[ANTIGRAVITY_KEY] = antigravity_hooks(_command(local))
    _dump(path, data)
    return [
        f'wrote SessionStart, PostToolUse and Stop hooks to {rel} (under "{ANTIGRAVITY_KEY}")',
        "Antigravity reads AGENTS.md as a workspace rule, so the protocol text applies there too.",
    ]


def install_git_hook(root: Path) -> list[str]:
    hooks_dir = Path(gitutil.git(root, "rev-parse", "--git-path", "hooks").strip())
    if not hooks_dir.is_absolute():
        hooks_dir = root / hooks_dir
    path = hooks_dir / "pre-commit"
    if path.exists() and GIT_HOOK_MARK not in path.read_text(encoding="utf-8", errors="replace"):
        return [
            f"left existing {path} alone; add this line to it to check the goal layer before each commit:",
            "  shiftnote check --staged || exit 1",
        ]
    hooks_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(GIT_HOOK, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return [f"wrote {path}"]


INSTALLERS = {
    "claude-code": install_claude_code,
    "codex": install_codex,
    "antigravity": install_antigravity,
}
