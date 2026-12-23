"""``shiftnote install``: wire the protocol into Claude Code, Codex, Antigravity and git."""

from __future__ import annotations

import json
import os
import platform
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from . import gitutil
from .config import is_initialized, load_config
from .goals import load_approved
from .user import (
    SCOPE_ENV,
    STORAGE_MODES,
    UserConfig,
    config_path,
    current_runtime,
    format_runtime,
    in_scope,
    load_user_config,
    trust_config,
    write_user_config,
)
from .util import newline_of, write_text, write_text_atomic

GIT_HOOK_MARK = "# shiftnote pre-commit hook"
ANTIGRAVITY_KEY = "shiftnote"

# Where shared hooks look for shiftnote: on PATH, else the project's own virtualenv.
VENV_SHIFTNOTE = ".venv/bin/shiftnote"
VENV_SHIFTNOTE_WIN = ".venv/Scripts/shiftnote.exe"

GIT_HOOK = f"""\
#!/bin/sh
{GIT_HOOK_MARK}: with the goal lock on, refuse commits whose goal-layer files differ from the last approval.
if command -v shiftnote >/dev/null 2>&1; then
  exec shiftnote check --staged
elif [ -x {VENV_SHIFTNOTE} ]; then
  exec {VENV_SHIFTNOTE} check --staged
elif [ -x {VENV_SHIFTNOTE_WIN} ]; then
  exec {VENV_SHIFTNOTE_WIN} check --staged
fi
echo "shiftnote not found; skipping the goal-layer check" >&2
"""


def _is_windows(windows: bool | None = None) -> bool:
    return (os.name == "nt") if windows is None else windows


def find_venv_shiftnote(root: Path, *, windows: bool | None = None) -> str | None:
    """Project-local virtualenv executable for shiftnote, if present."""
    candidates = (VENV_SHIFTNOTE_WIN, VENV_SHIFTNOTE) if _is_windows(windows) else (VENV_SHIFTNOTE, VENV_SHIFTNOTE_WIN)
    for rel in candidates:
        if (root / rel).is_file():
            return rel
    return None


def _command(local: bool, *, windows: bool | None = None) -> str | None:
    """The shiftnote command for --local hooks: this interpreter. Shared hooks resolve it at run time."""
    if not local:
        return None
    if _is_windows(windows):
        exe = sys.executable.replace('"', '\\"')
        return f'"{exe}" -m shiftnote'
    return f"{shlex.quote(sys.executable)} -m shiftnote"


def hook_command(cmd: str | None, args: str, *, windows: bool | None = None) -> str:
    """Shell command for one hook.

    On POSIX, shared hooks are wrapped in ``sh -c`` so collaborators without shiftnote see no hook errors and
    ``.venv/bin/shiftnote`` works as a fallback. On Windows, hooks invoke ``shiftnote`` directly so the same
    command runs identically under cmd.exe, PowerShell, and Git Bash without stdin re-encoding.
    """
    if cmd:
        return f"{cmd} {args}"
    if _is_windows(windows):
        return f"shiftnote {args}"
    return (
        f"sh -c 'if command -v shiftnote >/dev/null 2>&1; then exec shiftnote {args}; "
        f"elif [ -x {VENV_SHIFTNOTE} ]; then exec {VENV_SHIFTNOTE} {args}; fi'"
    )


GLOBAL = "global"  # pass as cmd: hooks for the agent's user settings


def global_hook_command(args: str, *, windows: bool | None = None) -> str:
    """Shell command for a global hook: shiftnote on PATH, told it runs as a global hook.

    No fallback to a project's .venv: a global hook runs in every project, and a repository must not be able
    to put its own `shiftnote` in the way.
    """
    if _is_windows(windows):
        return f"shiftnote {args} --global"
    return f"sh -c 'command -v shiftnote >/dev/null 2>&1 && exec env {SCOPE_ENV}=global shiftnote {args}; exit 0'"


def _handler(
    cmd: str | None, agent: str, event: str, timeout: int | None = None, *, windows: bool | None = None
) -> dict:
    args = f"hook {agent} {event}"
    command = global_hook_command(args, windows=windows) if cmd == GLOBAL else hook_command(cmd, args, windows=windows)
    handler = {"type": "command", "command": command}
    if timeout:
        handler["timeout"] = timeout
    return handler


def claude_code_hooks(cmd: str | None, *, windows: bool | None = None) -> dict[str, list[dict]]:
    a = "claude-code"
    return {
        "SessionStart": [{"hooks": [_handler(cmd, a, "session-start", 900, windows=windows)]}],
        "PreToolUse": [
            {
                "matcher": "Edit|Write|MultiEdit|NotebookEdit",
                "hooks": [_handler(cmd, a, "pre-tool-use", windows=windows)],
            }
        ],
        # Edits fire too, so a handoff change is credited to the session that made it straight away.
        # PowerShell is a tool of its own on Windows. It is listed on every OS: teammates share this file.
        "PostToolUse": [
            {
                "matcher": "Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit",
                "hooks": [_handler(cmd, a, "post-tool-use", 60, windows=windows)],
            }
        ],
        "PostToolUseFailure": [
            {"matcher": "Bash|PowerShell", "hooks": [_handler(cmd, a, "post-tool-use-failure", 60, windows=windows)]}
        ],
        "Stop": [{"hooks": [_handler(cmd, a, "stop", 900, windows=windows)]}],
        # The turn ended on an API error such as a usage limit: note it for the next session's brief.
        "StopFailure": [{"hooks": [_handler(cmd, a, "stop-failure", 60, windows=windows)]}],
    }


def codex_hooks(cmd: str | None, *, windows: bool | None = None) -> dict[str, list[dict]]:
    a = "codex"
    post_matcher = (
        "Bash|command_execution|apply_patch|Edit|Write" if _is_windows(windows) else "Bash|apply_patch|Edit|Write"
    )
    return {
        "SessionStart": [{"hooks": [_handler(cmd, a, "session-start", 900, windows=windows)]}],
        "PreToolUse": [
            {"matcher": "apply_patch|Edit|Write", "hooks": [_handler(cmd, a, "pre-tool-use", 60, windows=windows)]}
        ],
        "PostToolUse": [{"matcher": post_matcher, "hooks": [_handler(cmd, a, "post-tool-use", 60, windows=windows)]}],
        "Stop": [{"hooks": [_handler(cmd, a, "stop", 900, windows=windows)]}],
    }


def antigravity_hooks(cmd: str | None, *, windows: bool | None = None) -> dict:
    # No PreToolUse guard: Antigravity's "allow" semantics for a pass-through answer are not documented,
    # and a wrong answer could change the user's permission prompts.
    a = "antigravity"
    return {
        "SessionStart": [_handler(cmd, a, "session-start", 900, windows=windows)],
        "PostToolUse": [
            {
                "matcher": "run_command|edit_file|write_file",
                "hooks": [_handler(cmd, a, "post-tool-use", 60, windows=windows)],
            }
        ],
        "Stop": [_handler(cmd, a, "stop", 900, windows=windows)],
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
    return f"{SCOPE_ENV}=global shiftnote hook " in command or ("shiftnote hook " in command and " --global" in command)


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
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"{rel} is not valid JSON ({exc}); fix it first, nothing was changed") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{rel} is not a JSON object; nothing was changed")
    return data


def _dump(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", newline=newline_of(path))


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
        write_text(claude_md, (text.rstrip() + "\n\n" if text.strip() else "") + "@AGENTS.md\n")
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
    path.write_text(GIT_HOOK, encoding="utf-8", newline="\n")  # sh can't read a script with CRLF line endings
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return [f"wrote {path}"]


INSTALLERS = {
    "claude-code": install_claude_code,
    "codex": install_codex,
    "antigravity": install_antigravity,
}


# --- global hooks: installed once in each agent's user settings ---------------------------------


def global_file_info() -> dict[str, dict[str, object]]:
    """Resolved user-level hook path and config source for each agent."""
    home = Path.home()
    default_claude = home / ".claude" / "settings.json"
    default_codex = home / ".codex" / "hooks.json"
    default_ag = home / ".gemini" / "config" / "hooks.json"
    claude_env = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    codex_env = os.environ.get("CODEX_HOME", "").strip()
    return {
        "claude-code": {
            "path": (Path(claude_env) / "settings.json") if claude_env else default_claude,
            "source": "CLAUDE_CONFIG_DIR" if claude_env else "default",
            "default_path": default_claude,
        },
        "codex": {
            "path": (Path(codex_env) / "hooks.json") if codex_env else default_codex,
            "source": "CODEX_HOME" if codex_env else "default",
            "default_path": default_codex,
        },
        "antigravity": {
            "path": default_ag,
            "source": "default",
            "default_path": default_ag,
        },
    }


def global_files() -> dict[str, Path]:
    """Where each agent reads user-level hooks (checked against their docs 2026-12-18)."""
    return {agent: info["path"] for agent, info in global_file_info().items()}  # type: ignore[misc]


def has_global_hooks(agent: str, path: Path) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    return any(is_global_hook(line) for line in text.splitlines() if f"hook {agent} " in line)


def _has_other_hooks(agent: str, path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        data = _load(path, _shown(path))
    except ValueError:
        return False
    if agent == "antigravity":
        return any(k != ANTIGRAVITY_KEY for k in data)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    return any(_without_ours(groups) for groups in hooks.values() if isinstance(groups, list))


def non_interactive_shiftnote() -> str | None:
    """Resolve ``shiftnote`` the same way global hooks do: ``shutil.which`` on Windows, POSIX ``sh -c`` elsewhere."""
    if os.name == "nt":
        return shutil.which("shiftnote")
    try:
        proc = subprocess.run(
            ["sh", "-c", "command -v shiftnote"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
    except OSError:
        return shutil.which("shiftnote")
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return None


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


def _resolve_global_plan(
    agents: list[str],
    *,
    folders: list[str],
    add_folders: list[str] = (),
    exclude: list[str] = (),
    lang: str | None = None,
    create: bool | None = None,
    storage: str | None = None,
    env_label: str | None = None,
) -> tuple[UserConfig | None, UserConfig, dict[str, dict[str, object]], tuple[Path, ...]]:
    if folders and add_folders:
        raise ValueError("use either --folder (replace folders) or --add-folder (keep existing folders), not both")
    if storage is not None and storage not in STORAGE_MODES:
        raise ValueError(f"--storage must be one of {', '.join(STORAGE_MODES)}")
    info = global_file_info()
    old = load_user_config()
    if old is not None and old.problems:
        raise ValueError(f"{config_path()}: {'; '.join(old.problems)}; fix it first, nothing was changed")
    old_folders = old.folders if old else ()
    if add_folders:
        chosen = tuple(dict.fromkeys(old_folders + _paths(add_folders)))
    elif folders:
        chosen = tuple(dict.fromkeys(_paths(folders)))
    else:
        chosen = old_folders
    if not chosen:
        raise ValueError("name the folders whose projects shiftnote should follow, e.g. --folder ~/Projects")
    missing = [str(f) for f in chosen if not f.is_dir()]
    if missing:
        raise ValueError(f"not a folder: {', '.join(missing)}; nothing was changed")
    for agent in agents:  # check every file before changing any
        path = info[agent]["path"]
        assert isinstance(path, Path)
        _load(path, _shown(path))
    replaced = tuple(f for f in old_folders if f not in chosen) if folders and old_folders else ()
    resolved_label = env_label.strip() if isinstance(env_label, str) else (old.env_label if old else None)
    if resolved_label == "":
        resolved_label = None
    cfg = UserConfig(
        folders=chosen,
        exclude=tuple(dict.fromkeys((old.exclude if old else ()) + _paths(exclude))),
        create=create if create is not None else (old.create if old else True),
        lang=lang or (old.lang if old else "en"),
        local_storage=storage or (old.local_storage if old else "repo"),
        env_label=resolved_label,
    )
    return old, cfg, info, replaced


def preview_global(
    agents: list[str],
    *,
    folders: list[str],
    add_folders: list[str] = (),
    exclude: list[str] = (),
    lang: str | None = None,
    create: bool | None = None,
    storage: str | None = None,
    env_label: str | None = None,
) -> list[str]:
    """Preview what ``install_global`` would change, without writing any files."""
    old, cfg, info, replaced = _resolve_global_plan(
        agents,
        folders=folders,
        add_folders=add_folders,
        exclude=exclude,
        lang=lang,
        create=create,
        storage=storage,
        env_label=env_label,
    )
    py_ver = ".".join(map(str, sys.version_info[:3]))
    rt = format_runtime(current_runtime(cfg))
    resolved_cmd = non_interactive_shiftnote()
    untouched = [a for a in INSTALLERS if a not in agents]
    cfg_file = config_path()
    cfg_source = "XDG_CONFIG_HOME" if os.environ.get("XDG_CONFIG_HOME") else "default"

    resolve_label = "PATH" if os.name == "nt" else "`sh -c 'command -v shiftnote'`"
    lines = [
        f"preview: system={platform.system()} ({platform.machine()}), python={sys.executable} ({py_ver}), env={rt}",
        f"preview: target agent(s): {', '.join(agents)}"
        + (f" (leaving untouched: {', '.join(untouched)})" if untouched else ""),
        f"preview: command resolution ({resolve_label}): "
        + (resolved_cmd if resolved_cmd else "NOT FOUND on PATH (global hooks will not run)"),
        f"preview: user config ({cfg_source}): {_shown(cfg_file)} "
        + ("(update)" if cfg_file.is_file() else "(create)"),
        f"preview: folders: {', '.join(map(str, old.folders)) if old and old.folders else '(none)'} "
        f"-> {', '.join(map(str, cfg.folders))}",
        f"preview: exclude: {', '.join(map(str, old.exclude)) if old and old.exclude else '(none)'} "
        f"-> {', '.join(map(str, cfg.exclude)) if cfg.exclude else '(none)'}",
        f"preview: create={cfg.create}, lang={cfg.lang}, local_storage={cfg.local_storage}, "
        f"env_label={cfg.env_label or '(unknown)'}",
    ]
    if replaced:
        lines.append(
            "WARNING: --folder replaces existing folders and would drop: "
            + ", ".join(map(str, replaced))
            + " (use --add-folder to keep existing folders)"
        )
    for agent in agents:
        entry = info[agent]
        path = entry["path"]
        default_path = entry["default_path"]
        source = str(entry["source"])
        assert isinstance(path, Path) and isinstance(default_path, Path)
        already = has_global_hooks(agent, path)
        others = _has_other_hooks(agent, path)
        backup = path.with_name(path.name + ".shiftnote-backup")
        action = (
            "update existing shiftnote hooks (idempotent)"
            if already
            else ("merge into existing file" if path.is_file() else "create file")
        )
        notes = [f"source={source}"]
        if others:
            notes.append("preserves other hooks")
        if path.is_file() and not backup.exists():
            notes.append(f"backup={_shown(backup)}")
        lines.append(f"preview: {agent}: {_shown(path)} ({action}; {', '.join(notes)})")
        if source != "default" and path.resolve() != default_path.resolve() and has_global_hooks(agent, default_path):
            lines.append(
                f"WARNING: {agent}: default {_shown(default_path)} also contains shiftnote hooks; "
                "only the active target above will be modified, check for stacked hooks"
            )
    if not resolved_cmd:
        lines.append(
            "WARNING: shiftnote is not on PATH for non-interactive shells, so global hooks will do nothing "
            "until it is installed on PATH."
        )
    lines.append("dry run: no files were changed")
    return lines


def preview_uninstall_global(agents: list[str], *, remove_config: bool | None = None) -> list[str]:
    """Preview what ``uninstall_global`` would remove, without changing any files."""
    info = global_file_info()
    drop_config = (set(agents) >= set(INSTALLERS)) if remove_config is None else remove_config
    untouched = [a for a in INSTALLERS if a not in agents]
    lines = [
        f"preview: remove global hooks for: {', '.join(agents)}"
        + (f" (leaving untouched: {', '.join(untouched)})" if untouched else ""),
    ]
    for agent in agents:
        path = info[agent]["path"]
        source = str(info[agent]["source"])
        assert isinstance(path, Path)
        if has_global_hooks(agent, path):
            extra = "; preserves other hooks and backups" if _has_other_hooks(agent, path) else "; keeps backups"
            lines.append(f"preview: {agent}: would remove shiftnote hooks from {_shown(path)} (source={source}{extra})")
        else:
            lines.append(f"preview: {agent}: no shiftnote global hooks in {_shown(path)} (source={source})")
    cfg_file = config_path()
    if cfg_file.is_file():
        if drop_config:
            lines.append(f"preview: would remove shared config {_shown(cfg_file)}")
        else:
            lines.append(f"preview: would keep shared config {_shown(cfg_file)} (single-target removal)")
    lines.append("dry run: no files were changed")
    return lines


def _trust_existing_projects(cfg: UserConfig) -> None:
    """Remember current config.toml hashes for already-initialized unlocked projects in ``cfg.folders``."""
    candidates: list[Path] = []
    for folder in cfg.folders:
        if (folder / ".git").exists():
            candidates.append(folder)
        try:
            for child in folder.iterdir():
                if child.is_dir() and not child.name.startswith(".") and (child / ".git").exists():
                    candidates.append(child)
        except OSError:
            continue
    for proj in candidates:
        if not is_initialized(proj) or not in_scope(proj, cfg):
            continue
        try:
            proj_cfg = load_config(proj)
        except ValueError:
            continue
        if proj_cfg.lock_goals:
            continue
        record, unreadable = load_approved(proj)
        if record is None and not unreadable:
            trust_config(proj)


def install_global(
    agents: list[str],
    *,
    folders: list[str],
    add_folders: list[str] = (),
    exclude: list[str] = (),
    lang: str | None = None,
    create: bool | None = None,
    storage: str | None = None,
    env_label: str | None = None,
) -> list[str]:
    """Hooks for every project inside ``folders`` but not in ``exclude``, in each agent's user settings.

    Exclusions given again are kept; use ``add_folders`` to append to existing folders instead of replacing.
    """
    _old, cfg, info, replaced = _resolve_global_plan(
        agents,
        folders=folders,
        add_folders=add_folders,
        exclude=exclude,
        lang=lang,
        create=create,
        storage=storage,
        env_label=env_label,
    )
    done = [f"wrote {_shown(write_user_config(cfg))}: shiftnote follows projects in {', '.join(map(str, cfg.folders))}"]
    _trust_existing_projects(cfg)
    if replaced:
        done.append(f"note: replaced previous folder scope (dropped: {', '.join(map(str, replaced))})")
    if cfg.exclude:
        done.append(f"left alone: {', '.join(map(str, cfg.exclude))}")
    if cfg.local_storage == "private":
        done.append("local_storage = private: raw hook logs and temp session state stay in this machine's state dir")
    if cfg.env_label:
        done.append(f"env_label = {cfg.env_label}")
    if cfg.create:
        done.append("git projects there get a handoff record the first time an agent session starts in them")
    for agent in agents:
        path = info[agent]["path"]
        source = str(info[agent]["source"])
        assert isinstance(path, Path)
        backup = _backup(path)
        _write_global(agent, path)
        src_note = f", source: {source}" if source != "default" else ""
        done.append(
            f"{agent}: wrote global hooks to {_shown(path)}"
            + (f" (backup: {backup}{src_note})" if backup else (f" ({src_note.lstrip(', ')})" if src_note else ""))
        )
    if "codex" in agents:
        done.append("codex: run /hooks in Codex once and trust the shiftnote hooks; it asks again only if they change")
    if not non_interactive_shiftnote():
        done.append("WARNING: shiftnote is not on PATH, so the global hooks will do nothing. Install it with pipx "
                    "or pip --user and make sure that folder is on PATH.")  # fmt: skip
    done.append("start new agent sessions to load the hooks; sessions already open keep their old settings")
    return done


def _paths(names) -> tuple[Path, ...]:
    return tuple(Path(os.path.expanduser(n)).resolve() for n in names)


def uninstall_global(agents: list[str], *, remove_config: bool | None = None) -> list[str]:
    """Remove global hooks for ``agents``.

    Only deletes the shared user config file when removing all global agents (or when ``remove_config=True``),
    so removing one agent never breaks the remaining agents' folder scope.
    """
    files = global_files()
    drop_config = (set(agents) >= set(INSTALLERS)) if remove_config is None else remove_config
    done = []
    for agent in agents:
        if _remove_global(agent, files[agent]):
            done.append(f"{agent}: removed the global hooks from {_shown(files[agent])}")
    path = config_path()
    if path.is_file():
        if drop_config:
            path.unlink()
            done.append(f"removed {_shown(path)}")
        else:
            done.append(f"kept {_shown(path)} (shared settings preserved for other agents)")
    return done or ["no global shiftnote hooks were installed"]
