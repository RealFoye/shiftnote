"""``shiftnote install``: wire the protocol into Claude Code, Codex, Antigravity and git."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import sys
from pathlib import Path

from . import gitutil
from .user import SCOPE_ENV, UserConfig, config_path, load_user_config, write_user_config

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


GLOBAL = "global"  # pass as cmd: hooks for the agent's user settings


def global_hook_command(args: str) -> str:
    """Shell command for a global hook: shiftnote on PATH, told it runs as a global hook.

    No fallback to a project's .venv: a global hook runs in every project, and a repository must not be able
    to put its own `shiftnote` in the way. Without shiftnote on PATH it does nothing and exits 0.
    """
    return f"sh -c 'command -v shiftnote >/dev/null 2>&1 && exec env {SCOPE_ENV}=global shiftnote {args}; exit 0'"


def _handler(cmd: str | None, agent: str, event: str, timeout: int | None = None) -> dict:
    args = f"hook {agent} {event}"
    handler = {"type": "command", "command": global_hook_command(args) if cmd == GLOBAL else hook_command(cmd, args)}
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
        # The turn ended on an API error such as a usage limit: note it for the next session's brief.
        "StopFailure": [{"hooks": [_handler(cmd, a, "stop-failure", 60)]}],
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
        or (command.startswith("sh -c 'command -v shiftnote ") and " shiftnote hook " in command)
    )


def is_global_hook(command: str) -> bool:
    return f"{SCOPE_ENV}=global shiftnote hook " in command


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
    _nested_file(root / rel, rel, ours)


def _nested_file(path: Path, rel: str, ours: dict[str, list[dict]]) -> None:
    data = _load(path, rel)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"'hooks' in {rel} is not an object; nothing was changed")
    merge_hooks(hooks, ours)
    _dump(path, data)


def _remove_ours(root: Path, rel: str) -> bool:
    """Drop shiftnote's hook groups from a Claude Code settings file, keeping everything else in it."""
    return _remove_ours_file(root / rel, rel)


def _remove_ours_file(path: Path, rel: str) -> bool:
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
    done = [f"wrote SessionStart, PreToolUse, PostToolUse, PostToolUseFailure, Stop and StopFailure hooks to {rel}"]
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


# --- global hooks: installed once in each agent's user settings ---------------------------------


def global_files() -> dict[str, Path]:
    """Where each agent reads user-level hooks (checked against their docs 2026-12-18)."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return {
        "claude-code": claude / "settings.json",
        "codex": codex / "hooks.json",
        "antigravity": Path.home() / ".gemini" / "config" / "hooks.json",
    }


def _shown(path: Path) -> str:
    home = Path.home()
    return "~/" + path.relative_to(home).as_posix() if path.is_relative_to(home) else str(path)


def _backup(path: Path) -> str | None:
    """Keep a copy of a user's settings file the first time shiftnote changes it."""
    copy = path.with_name(path.name + ".shiftnote-backup")
    if path.is_file() and not copy.exists():
        shutil.copy2(path, copy)
        return _shown(copy)
    return None


def _write_global(agent: str, path: Path) -> None:
    rel = _shown(path)
    if agent == "antigravity":
        data = _load(path, rel)
        data[ANTIGRAVITY_KEY] = antigravity_hooks(GLOBAL)
        _dump(path, data)
    else:
        _nested_file(path, rel, claude_code_hooks(GLOBAL) if agent == "claude-code" else codex_hooks(GLOBAL))


def _remove_global(agent: str, path: Path) -> bool:
    if not path.is_file():
        return False
    rel = _shown(path)
    if agent != "antigravity":
        return _remove_ours_file(path, rel)
    data = _load(path, rel)
    if ANTIGRAVITY_KEY not in data:
        return False
    del data[ANTIGRAVITY_KEY]
    _dump(path, data)
    return True


def install_global(
    agents: list[str],
    *,
    folders: list[str],
    exclude: list[str] = (),
    lang: str | None = None,
    create: bool | None = None,
) -> list[str]:
    """Hooks for every project inside ``folders`` but not in ``exclude``, in each agent's user settings.

    Folders and exclusions given again are kept; changes nothing else.
    """
    files = global_files()
    old = load_user_config()
    if old is not None and old.problems:
        raise ValueError(f"{config_path()}: {'; '.join(old.problems)}; fix it first, nothing was changed")
    chosen = _paths(folders) or (old.folders if old else ())
    if not chosen:
        raise ValueError("name the folders whose projects shiftnote should follow, e.g. --folder ~/Projects")
    missing = [str(f) for f in chosen if not f.is_dir()]
    if missing:
        raise ValueError(f"not a folder: {', '.join(missing)}; nothing was changed")
    for agent in agents:  # check every file before changing any
        _load(files[agent], _shown(files[agent]))
    cfg = UserConfig(
        folders=chosen,
        exclude=tuple(dict.fromkeys((old.exclude if old else ()) + _paths(exclude))),
        create=create if create is not None else (old.create if old else True),
        lang=lang or (old.lang if old else "en"),
    )
    done = [f"wrote {_shown(write_user_config(cfg))}: shiftnote follows projects in {', '.join(map(str, chosen))}"]
    if cfg.exclude:
        done.append(f"left alone: {', '.join(map(str, cfg.exclude))}")
    if cfg.create:
        done.append("git projects there get a handoff record the first time an agent session starts in them")
    for agent in agents:
        path = files[agent]
        backup = _backup(path)
        _write_global(agent, path)
        done.append(f"{agent}: wrote global hooks to {_shown(path)}" + (f" (backup: {backup})" if backup else ""))
    if "codex" in agents:
        done.append("codex: run /hooks in Codex once and trust the shiftnote hooks; it asks again only if they change")
    if not shutil.which("shiftnote"):
        done.append("WARNING: shiftnote is not on PATH, so the global hooks will do nothing. Install it with pipx "
                    "or pip --user and make sure that folder is on PATH.")  # fmt: skip
    done.append("start new agent sessions to load the hooks; sessions already open keep their old settings")
    return done


def _paths(names) -> tuple[Path, ...]:
    return tuple(Path(os.path.expanduser(n)).resolve() for n in names)


def uninstall_global(agents: list[str]) -> list[str]:
    files = global_files()
    done = []
    for agent in agents:
        if _remove_global(agent, files[agent]):
            done.append(f"{agent}: removed the global hooks from {_shown(files[agent])}")
    path = config_path()
    if path.is_file():
        path.unlink()
        done.append(f"removed {_shown(path)}")
    return done or ["no global shiftnote hooks were installed"]
