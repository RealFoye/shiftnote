"""Sessions: which agent and which model did what, recorded by the tool for human review.

Each agent session keeps its own machine-local state in ``.shiftnote/local/sessions/``, so agents working
side by side never overwrite each other. Its public record, ``.shiftnote/sessions/<key>.json``, travels
with the repo.

Attribution is by observation. ``.shiftnote/local/seen.json`` holds the HANDOFF.md entries and the HEAD
last seen by any session. Whenever a session's hook (or a shiftnote command it runs) fires, anything new
since then (handoff entries added or removed, commits made) is credited to that session. Changes that
happen before a session starts, such as a human editing HANDOFF.md, are credited to no one.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import gitutil, handoff
from .config import LOCAL_DIR, SESSIONS_DIR
from .record import capture
from .util import load_json, now_iso, sha256, write_json

AGENT_ENV = "SHIFTNOTE_AGENT"
MODEL_ENV = "SHIFTNOTE_MODEL"
SESSION_ENV = "SHIFTNOTE_SESSION"  # set in the agent's shell where the harness allows it (Claude Code)
STATES = f"{LOCAL_DIR}/sessions"
SEEN = f"{LOCAL_DIR}/seen.json"
MAX_COMMITS = 50
# A session untouched for this long is not reused for commands that don't say who runs them.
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
    # Time-ordered agent IDs often share their first eight characters in parallel sessions.
    sid = sha256(ident.session_id.encode())[-12:] if ident.session_id else secrets.token_hex(6)
    return f"{started:%Y%m%d-%H%M%S}-{_slug(ident.agent)}-{sid}"


# --- local session state -----------------------------------------------------------------


def save_state(root: Path, st: dict) -> None:
    st["touched_at"] = now_iso()
    write_json(root / STATES / f"{st['key']}.json", st)


def load_state(root: Path, key: str) -> dict | None:
    return load_json(root / STATES / f"{key}.json") if re.fullmatch(r"[\w.-]+", key) else None


def all_states(root: Path) -> list[dict]:
    """Local session states, most recently active first."""
    directory = root / STATES
    states = [s for p in directory.glob("*.json") if (s := load_json(p))] if directory.is_dir() else []
    return sorted(states, key=lambda s: s.get("touched_at") or "", reverse=True)


def _fresh(st: dict) -> bool:
    try:
        touched = datetime.fromisoformat(str(st.get("touched_at") or st.get("started_at")))
    except ValueError:
        return False
    return datetime.now(UTC) - touched < STALE_AFTER


def add_model(st: dict, model: str | None) -> bool:
    if model and model not in st.setdefault("models", []):
        st["models"].append(model)
        return True
    return False


def start_session(root: Path, ident: Identity) -> dict:
    """Begin a session, or resume it if this agent session already has state."""
    if ident.session_id:
        for st in all_states(root):
            if (st.get("agent"), st.get("session_id")) == (ident.agent, ident.session_id):
                add_model(st, ident.model)
                save_state(root, st)
                return st
    state = capture(root)
    started = datetime.now(UTC)
    st = {
        "key": _key(ident, started),
        "agent": ident.agent,
        "session_id": ident.session_id,
        "models": [ident.model] if ident.model else [],
        "started_at": started.isoformat(timespec="milliseconds"),
        "head": state.head,
        "tree": state.tree,
        "commits": [],
        "handoff_added": {},
        "handoff_removed": {},
        "handoff_changes_since_save": 0,
        "turns_since_handoff": 0,
    }
    observe(root, st, attribute=False)  # what changed before this session started is not its work
    save_state(root, st)
    return st


def current_session(root: Path, ident: Identity | None = None) -> dict:
    """The session to credit work to.

    Hooks name their session. A shiftnote command run in an agent's shell uses $SHIFTNOTE_SESSION when the
    harness set it, else the most recently active session (of the named agent, if one is named), as long as
    it is fresh. A session its hooks identified keeps the model they report: what an agent says about itself
    on the command line ("gpt-6") is less exact than what its harness reports ("gpt-6.2-sol").
    """
    if ident is not None and ident.session_id:
        return start_session(root, ident)
    env_key = os.environ.get(SESSION_ENV)
    st = load_state(root, env_key) if env_key else None
    if st is None or (ident is not None and st.get("agent") != ident.agent):
        st = next(
            (s for s in all_states(root) if _fresh(s) and (ident is None or s.get("agent") == ident.agent)),
            None,
        )
    if st is None:
        return start_session(root, ident or Identity())
    if ident is not None and not st.get("session_id"):
        add_model(st, ident.model)
    save_state(root, st)
    return st


# --- attribution by observation ----------------------------------------------------------


def _commits(root: Path, start: str | None, head: str | None) -> list[dict]:
    if not head or start == head:
        return []
    if start and not gitutil.has_object(root, start):
        return []
    rev = f"{start}..{head}" if start else head
    out = gitutil.git(root, "log", f"-n{MAX_COMMITS}", "--format=%H%x1f%s", rev)
    return [dict(zip(("sha", "subject"), line.split("\x1f", 1), strict=False)) for line in out.splitlines() if line]


def _credit(st: dict, added: dict[str, list[str]], removed: dict[str, list[str]]) -> int:
    plus = st.setdefault("handoff_added", {})
    minus = st.setdefault("handoff_removed", {})
    count = 0
    for key, items in added.items():
        mine = plus.setdefault(key, [])
        known = {handoff.normalize(e) for e in mine}
        for entry in items:
            if handoff.normalize(entry) not in known:
                mine.append(entry)
                count += 1
    for key, items in removed.items():
        mine = plus.get(key, [])
        for entry in items:
            match = next((m for m in mine if handoff.normalize(m) == handoff.normalize(entry)), None)
            if match is not None:
                mine.remove(match)  # added and removed again within this session: nothing to report
            else:
                minus.setdefault(key, []).append(entry)
            count += 1
    for table in (plus, minus):
        for key in [k for k, v in table.items() if not v]:
            del table[key]
    return count


def observe(root: Path, st: dict, *, attribute: bool = True) -> int:
    """Credit to this session what changed since any session last looked. Returns the handoff changes."""
    text = handoff.read(root)
    entries = handoff.all_entries(text)
    digest = sha256(text.encode())
    head = gitutil.head(root)
    seen = load_json(root / SEEN)
    count = 0
    if seen is not None and attribute:
        if seen.get("handoff_sha256") != digest:
            added, removed = handoff.diff_entries(seen.get("entries") or {}, entries)
            count = _credit(st, added, removed)
        if head and head != seen.get("head"):
            known = {c["sha"] for c in st.get("commits", [])}
            new = [c for c in _commits(root, seen.get("head"), head) if c["sha"] not in known]
            st["commits"] = new + st.get("commits", [])
    write_json(root / SEEN, {"handoff_sha256": digest, "entries": entries, "head": head})
    st["handoff_changes_since_save"] = st.get("handoff_changes_since_save", 0) + count
    if count:
        st["handoff_changed_this_turn"] = True  # the Stop hook may come after another hook already saw it
    return count


# --- public records ----------------------------------------------------------------------


def record_path(root: Path, key: str) -> Path:
    return root / SESSIONS_DIR / f"{key}.json"


def write_record(root: Path, st: dict, *, status: dict | None = None) -> dict | None:
    """Refresh the session's public record. Sessions that did nothing leave no file."""
    path = record_path(root, st["key"])
    existing = load_json(path) or {}
    record = {
        "version": 1,
        "key": st["key"],
        "agent": st.get("agent"),
        "session_id": st.get("session_id"),
        "models": st.get("models", []),
        "started_at": st.get("started_at"),
        "last_seen_at": now_iso(),
        "start_commit": st.get("head"),
        "end_commit": gitutil.head(root),
        "commits": st.get("commits", []),
        "handoff": {"added": st.get("handoff_added") or {}, "removed": st.get("handoff_removed") or {}},
        "checks": existing.get("checks"),
    }
    if status is not None:
        record["checks"] = {name: c.get("status") for name, c in (status.get("checks") or {}).items()}
        record["saved_at"] = status.get("saved_at")
    elif "saved_at" in existing:
        record["saved_at"] = existing["saved_at"]
    active = record["commits"] or record["handoff"]["added"] or record["handoff"]["removed"] or record["checks"]
    if not (active or path.exists()):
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
