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
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .util import load_json, sha256, write_json

SCOPE_ENV = "SHIFTNOTE_HOOK_SCOPE"  # "global" in the hooks `shiftnote install --global` writes
LANGS = ("en", "zh")
SESSION_INDEX_DAYS = 14


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "shiftnote" / "config.toml"


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "shiftnote"


@dataclass(frozen=True)
class UserConfig:
    folders: tuple[Path, ...] = ()
    exclude: tuple[Path, ...] = ()
    create: bool = True
    lang: str = "en"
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
        data = tomllib.loads(path.read_text(encoding="utf-8"))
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
    return UserConfig(folders=folders, exclude=exclude, create=create, lang=lang, problems=problems)


def _toml_list(paths: tuple[Path, ...]) -> str:
    return "[" + ", ".join(json.dumps(str(p), ensure_ascii=False) for p in paths) + "]"


def write_user_config(cfg: UserConfig, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# shiftnote user settings, written by `shiftnote install --global`.\n"
        "\n"
        "[global]\n"
        "# Global hooks work only in projects inside these folders.\n"
        f"folders = {_toml_list(cfg.folders)}\n"
        "# Give git projects in those folders a handoff record the first time an agent works in them.\n"
        f"create = {'true' if cfg.create else 'false'}\n"
        "# Projects or folders inside the ones above to leave alone.\n"
        f"exclude = {_toml_list(cfg.exclude)}\n"
        '# Language of the templates for new records: "en" or "zh".\n'
        f'lang = "{cfg.lang}"\n',
        encoding="utf-8",
    )
    return path


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or path.is_relative_to(folder)


def in_scope(path: Path, cfg: UserConfig) -> bool:
    try:
        path = path.resolve()
    except OSError:
        return False
    return any(_inside(path, f) for f in cfg.folders) and not any(_inside(path, e) for e in cfg.exclude)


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
