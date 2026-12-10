"""Sessions: which agent and which model did what, recorded by the tool for human review.

The current session lives in ``.shiftnote/local/current.json`` (machine-local). Its public record,
``.shiftnote/sessions/<key>.json``, travels with the repo and lists the session's commits and the
HANDOFF.md entries it added or removed. Attribution comes from comparing HANDOFF.md at the start of
the session with what it holds now, so agents never have to sign their own entries.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import gitutil, handoff
from .config import CURRENT_PATH, HANDOFF_PATH, SESSIONS_DIR
from .record import capture, file_hash
from .util import load_json, now_iso, write_json

AGENT_ENV = "SHIFTNOTE_AGENT"
MODEL_ENV = "SHIFTNOTE_MODEL"
MAX_COMMITS = 50
# A current session untouched for this long is not reused for unidentified commands: they may come from
# a different agent that did not say who it is.
STALE_AFTER = timedelta(hours=2)


@dataclass
class Identity:
    agent: str = "unknown"
    session_id: str | None = None
    model: str | None = None


def identity_from_env(agent: str | None = None, model: str | None = None) -> Identity | None:
    """Identity given on the command line or in the environment, or None if nothing was given."""
    agent = agent or os.environ.get(AGENT_ENV)
    model = model or os.environ.get(MODEL_ENV)
    if not agent and not model:
        return None
    return Identity(agent=agent or "unknown", model=model)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "unknown"


def _key(ident: Identity, started: datetime) -> str:
    sid = re.sub(r"[^A-Za-z0-9]", "", ident.session_id or "")[:8] or secrets.token_hex(4)
    return f"{started:%Y%m%d-%H%M%S}-{_slug(ident.agent)}-{sid}"


def load_current(root: Path) -> dict | None:
    return load_json(root / CURRENT_PATH)


def save_current(root: Path, cur: dict) -> None:
    write_json(root / CURRENT_PATH, cur)


def add_model(cur: dict, model: str | None) -> bool:
    if model and model not in cur.setdefault("models", []):
        cur["models"].append(model)
        return True
    return False


def start_session(root: Path, ident: Identity) -> dict:
    """Begin a session, or continue it if the same agent session is resuming."""
    cur = load_current(root)
    if cur and ident.session_id and (cur.get("agent"), cur.get("session_id")) == (ident.agent, ident.session_id):
        if add_model(cur, ident.model):
            save_current(root, cur)
        return cur
    state = capture(root)
    started = datetime.now(UTC)
    handoff_hash = file_hash(root, HANDOFF_PATH)
    cur = {
        "key": _key(ident, started),
        "agent": ident.agent,
        "session_id": ident.session_id,
        "models": [ident.model] if ident.model else [],
        "started_at": started.isoformat(timespec="milliseconds"),
        "head": state.head,
        "tree": state.tree,
        "handoff_sha256": handoff_hash,
        "handoff_entries": handoff.all_entries(handoff.read(root)),
        "handoff_seen": handoff_hash,
        "turns_since_handoff": 0,
        "touched_at": started.isoformat(timespec="seconds"),
    }
    save_current(root, cur)
    return cur


def _fresh(cur: dict) -> bool:
    try:
        touched = datetime.fromisoformat(str(cur.get("touched_at") or cur.get("started_at")))
    except ValueError:
        return False
    return datetime.now(UTC) - touched < STALE_AFTER


def _touch(root: Path, cur: dict) -> dict:
    cur["touched_at"] = now_iso()
    save_current(root, cur)
    return cur


def current_session(root: Path, ident: Identity | None = None) -> dict:
    """The session to attribute work to.

    Hooks identify their session, so a different agent session starts a new record. Commands run by hand
    reuse the current session only while it is fresh and, if they name an agent, only the same agent.
    """
    cur = load_current(root)
    if cur is not None:
        if ident is None:
            if _fresh(cur):
                return _touch(root, cur)
        elif cur.get("agent") == ident.agent and (
            cur.get("session_id") == ident.session_id if ident.session_id else _fresh(cur)
        ):
            add_model(cur, ident.model)
            return _touch(root, cur)
    return start_session(root, ident or Identity())


def _commits(root: Path, start: str | None, head: str | None) -> list[dict]:
    if not head or start == head:
        return []
    if start and not gitutil.has_object(root, start):
        return []
    rev = f"{start}..{head}" if start else head
    out = gitutil.git(root, "log", f"-n{MAX_COMMITS}", "--format=%H%x1f%s", rev)
    return [dict(zip(("sha", "subject"), line.split("\x1f", 1), strict=False)) for line in out.splitlines() if line]


def record_path(root: Path, key: str) -> Path:
    return root / SESSIONS_DIR / f"{key}.json"


def write_record(root: Path, cur: dict, *, status: dict | None = None) -> dict | None:
    """Refresh the session's public record. Sessions that did nothing leave no file."""
    path = record_path(root, cur["key"])
    existing = load_json(path) or {}
    head = gitutil.head(root)
    added, removed = handoff.diff_entries(cur.get("handoff_entries") or {}, handoff.all_entries(handoff.read(root)))
    record = {
        "version": 1,
        "key": cur["key"],
        "agent": cur.get("agent"),
        "session_id": cur.get("session_id"),
        "models": cur.get("models", []),
        "started_at": cur.get("started_at"),
        "last_seen_at": now_iso(),
        "start_commit": cur.get("head"),
        "end_commit": head,
        "commits": _commits(root, cur.get("head"), head),
        "handoff": {"added": added, "removed": removed},
        "checks": existing.get("checks"),
    }
    if status is not None:
        record["checks"] = {name: c.get("status") for name, c in (status.get("checks") or {}).items()}
        record["saved_at"] = status.get("saved_at")
    active = record["commits"] or added or removed or record["checks"] or path.exists()
    if not active:
        return None
    write_json(path, record)
    return record


def list_records(root: Path) -> list[dict]:
    """All session records, newest first."""
    directory = root / SESSIONS_DIR
    records = [r for p in directory.glob("*.json") if (r := load_json(p))] if directory.is_dir() else []
    return sorted(records, key=lambda r: r.get("started_at") or "", reverse=True)


def label(record: dict) -> str:
    models = ", ".join(record.get("models") or []) or "model unknown"
    return f"{record.get('agent') or 'unknown'} ({models})"


def attribution(root: Path) -> dict[str, dict]:
    """Normalized HANDOFF.md entry -> the session record that first added it."""
    index: dict[str, dict] = {}
    for record in reversed(list_records(root)):  # oldest first: the first author wins
        for entries in ((record.get("handoff") or {}).get("added") or {}).values():
            for entry in entries:
                index.setdefault(handoff.normalize(entry), record)
    return index
