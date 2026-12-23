"""User-level settings, for hooks installed once for all projects (``shiftnote install --global``).

``~/.config/shiftnote/config.toml`` (``$XDG_CONFIG_HOME`` respected) says where global hooks act:

- ``folders``: global hooks work only in projects inside these folders. Outside them they do nothing, so a
  repository someone else wrote, with its own ``.shiftnote/config.toml``, never gets its checks run just
  because an agent opened it.
- ``create``: give git projects in those folders a handoff record the first time an agent works in them.
- ``exclude``: projects or folders inside ``folders`` to leave alone.
- ``lang``: language of the templates for new records.

Machine-local state for global hooks (which projects a session works in) lives under
``~/.local/state/shiftnote`` (``$XDG_STATE_HOME`` respected).
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import CONFIG_PATH, LOCAL_DIR
from .util import digest_matches, load_json, now_iso, sha256, text_digest, write_json, write_text_atomic

SCOPE_ENV = "SHIFTNOTE_HOOK_SCOPE"  # "global" in the hooks `shiftnote install --global` writes
STORAGE_ENV = "SHIFTNOTE_LOCAL_STORAGE"  # "repo" (default) or "private" (per-machine state dir)
ENV_LABEL_ENV = "SHIFTNOTE_ENV"  # optional user-chosen environment label (never auto-guessed)
LANGS = ("en", "zh")
STORAGE_MODES = ("repo", "private")
LEGACY_PRIVATE_SUBDIRS = ("commands", "payloads", "sessions", "objects", "events")
SESSION_INDEX_DAYS = 14


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "shiftnote" / "config.toml"


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "shiftnote"


def os_name() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform in ("win32", "cygwin", "msys"):
        return "windows"
    return sys.platform


@dataclass(frozen=True)
class UserConfig:
    folders: tuple[Path, ...] = ()
    exclude: tuple[Path, ...] = ()
    create: bool = True
    lang: str = "en"
    local_storage: str = "repo"
    env_label: str | None = None
    problems: list[str] = field(default_factory=list, compare=False)


def _paths(value: object, key: str, problems: list[str]) -> tuple[Path, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        problems.append(f"{key} must be a list of folder paths")
        return ()
    return tuple(Path(os.path.expanduser(v)).resolve() for v in value)


def load_user_config(path: Path | None = None) -> UserConfig | None:
    """The user's settings, or None when global hooks were never set up."""
    path = path or config_path()
    if not path.is_file():
        return None
    problems: list[str] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return UserConfig(problems=[f"{path} is not valid TOML: {exc}"])
    table = data.get("global") if isinstance(data.get("global"), dict) else {}
    folders = _paths(table.get("folders", []), "folders", problems)
    exclude = _paths(table.get("exclude", []), "exclude", problems)
    create = table.get("create", True)
    if not isinstance(create, bool):
        problems.append("create must be true or false")
        create = False
    lang = table.get("lang", "en")
    if lang not in LANGS:
        problems.append(f"lang must be one of {list(LANGS)}")
        lang = "en"
    local_storage = table.get("local_storage", "repo")
    if local_storage not in STORAGE_MODES:
        problems.append(f"local_storage must be one of {list(STORAGE_MODES)}")
        local_storage = "repo"
    raw_label = table.get("env_label")
    env_label: str | None = None
    if raw_label is not None:
        if not isinstance(raw_label, str):
            problems.append("env_label must be a string")
        elif raw_label.strip():
            env_label = raw_label.strip()
    return UserConfig(
        folders=folders,
        exclude=exclude,
        create=create,
        lang=lang,
        local_storage=local_storage,
        env_label=env_label,
        problems=problems,
    )


def _toml_list(paths: tuple[Path, ...]) -> str:
    return "[" + ", ".join(json.dumps(str(p), ensure_ascii=False) for p in paths) + "]"


def write_user_config(cfg: UserConfig, path: Path | None = None) -> Path:
    path = path or config_path()
    lines = [
        "# shiftnote user settings, written by `shiftnote install --global`.",
        "",
        "[global]",
        "# Global hooks work only in projects inside these folders.",
        f"folders = {_toml_list(cfg.folders)}",
        "# Give git projects in those folders a handoff record the first time an agent works in them.",
        f"create = {'true' if cfg.create else 'false'}",
        "# Projects or folders inside the ones above to leave alone.",
        f"exclude = {_toml_list(cfg.exclude)}",
        '# Language of the templates for new records: "en" or "zh".',
        f'lang = "{cfg.lang}"',
    ]
    if cfg.local_storage != "repo":
        lines += [
            '# Where raw hook logs and temporary session state live: "repo" or "private".',
            f'local_storage = "{cfg.local_storage}"',
        ]
    if cfg.env_label:
        lines += [
            "# Optional environment label recorded in new sessions and check results.",
            f"env_label = {json.dumps(cfg.env_label, ensure_ascii=False)}",
        ]
    write_text_atomic(path, "\n".join(lines) + "\n")
    return path


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or path.is_relative_to(folder)


def scope_status(path: Path, cfg: UserConfig) -> str:
    """Whether ``path`` is ``in-scope``, ``excluded``, or ``outside`` the user's configured folders."""
    try:
        resolved = path.resolve()
    except OSError:
        return "outside"
    if not any(_inside(resolved, f) for f in cfg.folders):
        return "outside"
    if any(_inside(resolved, e) for e in cfg.exclude):
        return "excluded"
    return "in-scope"


def in_scope(path: Path, cfg: UserConfig) -> bool:
    return scope_status(path, cfg) == "in-scope"


# --- environment metadata & machine-local storage -----------------------------------------


def configured_env_label(user: UserConfig | None = None) -> str | None:
    """Optional user-configured environment label, or None when not set (never auto-guessed)."""
    from_env = os.environ.get(ENV_LABEL_ENV, "").strip()
    if from_env:
        return from_env
    cfg = user if user is not None else load_user_config()
    if cfg is not None and not cfg.problems and cfg.env_label:
        return cfg.env_label
    return None


def current_runtime(user: UserConfig | None = None) -> dict[str, str]:
    """Non-sensitive description of the current execution environment (OS + optional explicit label)."""
    info = {"os": os_name()}
    label = configured_env_label(user)
    if label:
        info["label"] = label
    return info


def format_runtime(runtime: object) -> str:
    if not isinstance(runtime, dict):
        return "unknown"
    os_val = runtime.get("os") if isinstance(runtime.get("os"), str) else ""
    label = runtime.get("label") if isinstance(runtime.get("label"), str) else ""
    os_val, label = os_val.strip(), label.strip()
    if os_val and label:
        return f"{os_val} ({label})"
    return os_val or label or "unknown"


def local_storage_mode(user: UserConfig | None = None) -> str:
    """Where private raw logs/state live: ``repo`` (.shiftnote/local) or ``private`` (per-machine state dir)."""
    from_env = os.environ.get(STORAGE_ENV, "").strip().lower()
    if from_env in STORAGE_MODES:
        return from_env
    cfg = user if user is not None else load_user_config()
    if cfg is not None and not cfg.problems and cfg.local_storage in STORAGE_MODES:
        return cfg.local_storage
    return "repo"


def _git_dir_identity(root: Path) -> str:
    """Resolve the git dir path for ``root`` so linked worktrees get distinct private state directories."""
    dot_git = root / ".git"
    if dot_git.is_dir():
        return str(dot_git.resolve())
    if dot_git.is_file():
        try:
            first = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        except (OSError, IndexError):
            return str(root)
        if first.lower().startswith("gitdir:"):
            raw = first.split(":", 1)[1].strip()
            target = Path(raw)
            if not target.is_absolute():
                target = root / target
            try:
                return str(target.resolve())
            except OSError:
                return str(target)
    return str(root)


def repo_state_key(root: Path) -> str:
    """Stable ASCII key for one repository worktree on this machine."""
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    git_id = _git_dir_identity(resolved)
    digest = sha256(f"{resolved}\0{git_id}".encode())[-16:]
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", resolved.name).strip("-._")[:24] or "repo"
    return f"{slug}-{digest}"


def repo_state_dir(root: Path) -> Path:
    return state_dir() / "repos" / repo_state_key(root)


def local_dir(root: Path, *, mode: str | None = None) -> Path:
    """Base directory for machine-private raw logs, payloads, snapshot objects, and temporary session state."""
    storage = mode or local_storage_mode()
    return repo_state_dir(root) if storage == "private" else root / LOCAL_DIR


def legacy_local_items(root: Path) -> list[str]:
    """Existing non-empty legacy private subdirectories inside ``.shiftnote/local/`` (for migration hints only)."""
    base = root / LOCAL_DIR
    if not base.is_dir():
        return []
    found: list[str] = []
    for name in LEGACY_PRIVATE_SUBDIRS:
        sub = base / name
        try:
            if sub.is_dir() and any(sub.iterdir()):
                found.append(f"{LOCAL_DIR}/{name}")
        except OSError:
            continue
    return found


def _receipts_dir(root: Path) -> Path:
    return state_dir() / "receipts" / repo_state_key(root)


def record_receipt(
    root: Path,
    agent: str,
    event: str,
    *,
    scope: str,
    config_source: str | None = None,
    config_hash: str | None = None,
) -> None:
    """Record a minimal non-sensitive hook receipt in this environment's private state directory."""
    try:
        data: dict[str, object] = {
            "agent": agent,
            "event": event,
            "at": now_iso(),
            "scope": scope,
            "runtime": current_runtime(),
        }
        if config_source:
            data["config_source"] = config_source
        if config_hash:
            data["config_hash"] = config_hash
        write_json(_receipts_dir(root) / f"{agent}-{event}.json", data)
    except OSError:
        pass


def list_receipts(root: Path, agent: str) -> list[tuple[Path, dict]]:
    """Hook receipts recorded in this environment for ``agent`` on ``root``, oldest first."""
    directory = _receipts_dir(root)
    if not directory.is_dir():
        return []
    items: list[tuple[Path, dict]] = []
    for path in directory.glob(f"{agent}-*.json"):
        data = load_json(path)
        if data is not None:
            items.append((path, data))
    return sorted(items, key=lambda pair: pair[0].stat().st_mtime)


def _trusted_config_path(root: Path) -> Path:
    return state_dir() / "trusted" / f"{repo_state_key(root)}.json"


def config_file_hash(root: Path) -> str | None:
    path = root / CONFIG_PATH
    try:
        return text_digest(path.read_bytes()) if path.is_file() else None
    except OSError:
        return None


def trusted_config_hash(root: Path) -> str | None:
    """The .shiftnote/config.toml digest last trusted on this machine, or None."""
    data = load_json(_trusted_config_path(root)) or {}
    val = data.get("config_sha256")
    return val if isinstance(val, str) and val else None


def config_trusted(root: Path) -> bool:
    """Whether the current .shiftnote/config.toml is the one last trusted on this machine."""
    path = root / CONFIG_PATH
    try:
        return digest_matches(path.read_bytes() if path.is_file() else None, trusted_config_hash(root))
    except OSError:
        return False


def trust_config(root: Path, digest: str | None = None) -> None:
    """Record this machine's trust in the current .shiftnote/config.toml (stored privately per machine)."""
    digest = digest or config_file_hash(root)
    if not digest:
        return
    try:
        write_json(_trusted_config_path(root), {"config_sha256": digest, "trusted_at": now_iso()})
    except OSError:
        pass


# --- which projects a session works in, for sessions opened above any project -------------


def _index_path(agent: str, session_id: str) -> Path:
    return state_dir() / "sessions" / f"{agent}-{sha256(session_id.encode())[-16:]}.json"


def session_roots(agent: str, session_id: str | None) -> list[Path]:
    if not session_id:
        return []
    data = load_json(_index_path(agent, session_id)) or {}
    return [Path(p) for p in data.get("roots") or [] if isinstance(p, str)]


def remember_root(agent: str, session_id: str | None, root: Path) -> None:
    if not session_id:
        return
    roots = session_roots(agent, session_id)
    if root in roots:
        return
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    write_json(_index_path(agent, session_id), {"roots": [str(r) for r in [*roots, root]], "touched_at": stamp})


def prune_session_index(now: datetime | None = None) -> None:
    """Forget sessions untouched for two weeks."""
    directory = state_dir() / "sessions"
    if not directory.is_dir():
        return
    cutoff = (now or datetime.now(UTC)) - timedelta(days=SESSION_INDEX_DAYS)
    for path in directory.glob("*.json"):
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff:
                path.unlink()
        except OSError:
            pass
