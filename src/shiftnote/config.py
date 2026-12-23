"""File layout and the ``.shiftnote/config.toml`` schema."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

STATE_DIR = ".shiftnote"
CONFIG_PATH = f"{STATE_DIR}/config.toml"
APPROVED_PATH = f"{STATE_DIR}/approved.json"
APPROVALS_LOG = f"{STATE_DIR}/approvals.jsonl"
STATUS_PATH = f"{STATE_DIR}/status.json"
EVIDENCE_DIR = f"{STATE_DIR}/evidence"
SESSIONS_DIR = f"{STATE_DIR}/sessions"
CONFLICTS_DIR = f"{STATE_DIR}/conflicts"
LOCAL_DIR = f"{STATE_DIR}/local"  # machine-local, git-ignored: the current session and raw command logs
COMMANDS_DIR = f"{LOCAL_DIR}/commands"
GOALS_PATH = "GOALS.md"
HANDOFF_PATH = "HANDOFF.md"
AGENTS_PATH = "AGENTS.md"

# Records that shiftnote writes, plus the handoff itself. Changes to them are not "work" when deciding
# whether the code moved since the last save.
BOOKKEEPING = (
    STATUS_PATH,
    APPROVED_PATH,
    APPROVALS_LOG,
    HANDOFF_PATH,
    EVIDENCE_DIR,
    SESSIONS_DIR,
    CONFLICTS_DIR,
    LOCAL_DIR,
)

UPDATE_POLICIES = ("on-commit", "on-change", "never")
PHASES = ("brief", "save")
PLATFORMS = ("macos", "linux", "windows")
DEFAULT_TIMEOUT = 300
DEFAULT_REMIND_TURNS = 10


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Check:
    name: str
    run: str
    timeout: int = DEFAULT_TIMEOUT
    when: tuple[str, ...] = PHASES
    os: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    checks: tuple[Check, ...] = ()
    protect: tuple[str, ...] = ()
    require_update: str = "on-commit"
    remind_after_turns: int = DEFAULT_REMIND_TURNS  # 0 turns the turn-based reminder off
    lock_goals: bool = False


def is_initialized(root: Path) -> bool:
    return (root / CONFIG_PATH).is_file()


def load_config(root: Path) -> Config:
    path = root / CONFIG_PATH
    if not path.is_file():
        return Config()
    return parse_config(path.read_text(encoding="utf-8-sig"))


def parse_config(text: str) -> Config:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_PATH}: {exc}") from exc

    checks: list[Check] = []
    items = raw.get("check", [])
    if not isinstance(items, list):
        raise ConfigError(f"{CONFIG_PATH}: use [[check]] tables for checks")
    for i, item in enumerate(items, 1):
        where = f"{CONFIG_PATH}: check #{i}"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a table")
        name, run = item.get("name"), item.get("run")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{where} needs a non-empty name")
        if not isinstance(run, str) or not run.strip():
            raise ConfigError(f"{where} ({name}) needs a non-empty run command")
        if any(c.name == name for c in checks):
            raise ConfigError(f"{where}: duplicate check name {name!r}")
        timeout = item.get("timeout", DEFAULT_TIMEOUT)
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise ConfigError(f"{where} ({name}): timeout must be a positive number of seconds")
        when = item.get("when", list(PHASES))
        if not isinstance(when, list) or not when or any(w not in PHASES for w in when):
            raise ConfigError(f"{where} ({name}): when must be a non-empty list drawn from {list(PHASES)}")
        platforms = item.get("os", [])
        if not isinstance(platforms, list) or any(p not in PLATFORMS for p in platforms):
            raise ConfigError(f"{where} ({name}): os must be a list drawn from {list(PLATFORMS)}")
        checks.append(Check(name=name, run=run, timeout=timeout, when=tuple(when), os=tuple(platforms)))

    protect_table = raw.get("protect", {})
    files = protect_table.get("files", []) if isinstance(protect_table, dict) else None
    if not isinstance(files, list) or any(not isinstance(f, str) or not f.strip() for f in files):
        raise ConfigError(f"{CONFIG_PATH}: [protect] files must be a list of glob patterns")
    protect = tuple(f.strip().removeprefix("./") for f in files)

    handoff_table = raw.get("handoff", {})
    if not isinstance(handoff_table, dict):
        raise ConfigError(f"{CONFIG_PATH}: [handoff] must be a table")
    policy = handoff_table.get("require_update", "on-commit")
    if policy not in UPDATE_POLICIES:
        raise ConfigError(f"{CONFIG_PATH}: [handoff] require_update must be one of {list(UPDATE_POLICIES)}")
    turns = handoff_table.get("remind_after_turns", DEFAULT_REMIND_TURNS)
    if isinstance(turns, bool) or not isinstance(turns, int) or turns < 0:
        raise ConfigError(f"{CONFIG_PATH}: [handoff] remind_after_turns must be a whole number (0 = off)")

    goals_table = raw.get("goals", {})
    lock = goals_table.get("lock", False) if isinstance(goals_table, dict) else None
    if not isinstance(lock, bool):
        raise ConfigError(f"{CONFIG_PATH}: [goals] lock must be true or false")

    return Config(
        checks=tuple(checks), protect=protect, require_update=policy, remind_after_turns=turns, lock_goals=lock
    )
