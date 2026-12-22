"""Sessions: which agent and which model did what, recorded by the tool for human review.

Each agent session keeps its own machine-local state in ``.shiftnote/local/sessions/``, so agents working
side by side never overwrite each other. Its public record, ``.shiftnote/sessions/<key>.json``, travels
with the repo.

Attribution is by observation. ``.shiftnote/local/seen.json`` holds the HANDOFF.md entries and the HEAD
last seen by any session. Whenever a session's hook (or a shiftnote command it runs) fires, what is new
since then (handoff entries added or removed, commits made) is credited to that session, if it can be its
work: it appeared since the session last looked (since a few minutes ago, for a session back from a break),
and no other session's record already claims it. So commits a merge brings in, work done while the session
sat idle, and changes made before it started, such as a human editing HANDOFF.md, are credited to no one.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import gitutil, handoff
from .config import CONFLICTS_DIR, HANDOFF_PATH, LOCAL_DIR, SESSIONS_DIR
from .record import capture, preserve_pending, resolve_lock_timeout
from .user import current_runtime, format_runtime, local_dir
from .util import LockError, file_lock, load_json, now_iso, sha256, write_json

AGENT_ENV = "SHIFTNOTE_AGENT"
MODEL_ENV = "SHIFTNOTE_MODEL"
SESSION_ENV = "SHIFTNOTE_SESSION"  # set in the agent's shell where the harness allows it (Claude Code)
STATES = f"{LOCAL_DIR}/sessions"
SEEN = f"{LOCAL_DIR}/seen.json"
MAX_COMMITS = 50
# A session untouched for this long is not reused for commands that don't say who runs them.
STALE_AFTER = timedelta(hours=2)
# A session back after STALE_AFTER is credited only with what appeared this recently: what it just did.
RECENT = timedelta(minutes=10)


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


def _states_dir(root: Path) -> Path:
    return local_dir(root) / "sessions"


def save_state(root: Path, st: dict) -> None:
    st["touched_at"] = now_iso()
    write_json(_states_dir(root) / f"{st['key']}.json", st)


def load_state(root: Path, key: str) -> dict | None:
    return load_json(_states_dir(root) / f"{key}.json") if re.fullmatch(r"[\w.-]+", key) else None


def all_states(root: Path) -> list[dict]:
    """Local session states, most recently active first."""
    directory = _states_dir(root)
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
        "runtime": current_runtime(),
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


def _commits(root: Path, start: str | None, head: str | None) -> list[tuple[dict, int]]:
    """Commits in start..head, newest first, each with its committer time (Unix seconds)."""
    if not head or start == head:
        return []
    if start and not gitutil.has_object(root, start):
        return []
    rev = f"{start}..{head}" if start else head
    out = gitutil.git(root, "log", f"-n{MAX_COMMITS}", "--format=%H%x1f%ct%x1f%s", rev)
    commits = []
    for line in out.splitlines():
        sha, when, subject = (line.split("\x1f", 2) + ["", ""])[:3]
        commits.append(({"sha": sha, "subject": subject}, int(when or 0)))
    return commits


def _time(text: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


def _window_start(st: dict, now: datetime) -> datetime:
    """Work that appeared after this moment can be this session's."""
    last = _time(st.get("observed_at") or st.get("touched_at") or st.get("started_at"))
    if last is None or now - last >= STALE_AFTER:
        return now - RECENT
    return last


def _claimed_elsewhere(root: Path, st: dict) -> tuple[set[str], set[str], set[str]]:
    """Commits, added entries and removed entries that other sessions' states or records already claim.

    Records travel with the repo, so a merged branch brings its sessions' claims along.
    """
    shas: set[str] = set()
    added: set[str] = set()
    removed: set[str] = set()
    others = [(s.get("commits"), s.get("handoff_added"), s.get("handoff_removed")) for s in all_states(root)
              if s.get("key") != st.get("key")]  # fmt: skip
    for r in list_records(root):
        if r.get("key") != st.get("key"):
            log = r.get("handoff") or {}
            others.append((r.get("commits"), log.get("added"), log.get("removed")))
    for commits, plus, minus in others:
        shas |= {c.get("sha") for c in commits or [] if isinstance(c, dict)}
        added |= {handoff.normalize(e) for items in (plus or {}).values() for e in items}
        removed |= {handoff.normalize(e) for items in (minus or {}).values() for e in items}
    return shas, added, removed


def _unclaimed(changes: dict[str, list[str]], claimed: set[str]) -> dict[str, list[str]]:
    kept = {key: [e for e in items if handoff.normalize(e) not in claimed] for key, items in changes.items()}
    return {key: items for key, items in kept.items() if items}


def _modified_since(path: Path, moment: datetime) -> bool:
    try:
        return path.stat().st_mtime >= int(moment.timestamp())
    except FileNotFoundError:
        return True  # deleted just now, as far as anyone can tell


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


def _load_seen(root: Path) -> dict | None:
    shared = load_json(root / SEEN)
    if shared is not None:
        return shared
    return load_json(local_dir(root) / "seen.json")


def _write_seen(root: Path, data: dict) -> None:
    """Persist non-sensitive handoff/HEAD coordination baseline.

    Contains only HEAD commit SHA and entries already shared in HANDOFF.md (no commands, payloads, or paths),
    so keeping it in ``.shiftnote/local/seen.json`` preserves cross-environment attribution while raw logs stay
    private. Falls back to the machine-local state dir if the repo's local dir is not writable.
    """
    try:
        write_json(root / SEEN, data)
    except OSError:
        try:
            write_json(local_dir(root) / "seen.json", data)
        except OSError:
            pass


def observe(root: Path, st: dict, *, attribute: bool = True) -> int:
    """Credit to this session what changed since any session last looked and can be its work.

    Returns the number of handoff changes credited.
    """
    now = datetime.now(UTC)
    text = handoff.read(root)
    entries = handoff.all_entries(text)
    digest = sha256(text.encode())
    head = gitutil.head(root)
    seen = _load_seen(root)
    count = 0
    if seen is not None and attribute:
        since = _window_start(st, now)
        claimed, claimed_added, claimed_removed = _claimed_elsewhere(root, st)
        if seen.get("handoff_sha256") != digest and _modified_since(root / HANDOFF_PATH, since):
            added, removed = handoff.diff_entries(seen.get("entries") or {}, entries)
            count = _credit(st, _unclaimed(added, claimed_added), _unclaimed(removed, claimed_removed))
        if head and head != seen.get("head"):
            known = {c["sha"] for c in st.get("commits", [])} | claimed
            fresh = int(since.timestamp())
            new = [c for c, when in _commits(root, seen.get("head"), head) if c["sha"] not in known and when >= fresh]
            st["commits"] = new + st.get("commits", [])
    _write_seen(root, {"handoff_sha256": digest, "entries": entries, "head": head})
    st["observed_at"] = now.isoformat(timespec="seconds")
    st["handoff_changes_since_save"] = st.get("handoff_changes_since_save", 0) + count
    if count:
        st["handoff_changed_this_turn"] = True  # the Stop hook may come after another hook already saw it
        st["handoff_touched_at"] = st["observed_at"]
    return count


# --- public records ----------------------------------------------------------------------


def record_path(root: Path, key: str) -> Path:
    return root / SESSIONS_DIR / f"{key}.json"


def _merge_commits(base: list[dict], extra: list[dict]) -> list[dict]:
    seen = {c.get("sha") for c in base if isinstance(c, dict)}
    merged = list(base)
    for item in extra:
        if isinstance(item, dict) and item.get("sha") not in seen:
            merged.append(item)
            seen.add(item.get("sha"))
    return merged


def _merge_handoff_map(base: dict[str, list[str]], extra: dict[str, list[str]]) -> dict[str, list[str]]:
    merged: dict[str, list[str]] = {k: list(v) for k, v in base.items() if v}
    for key, items in extra.items():
        bucket = merged.setdefault(key, [])
        known = {handoff.normalize(e) for e in bucket}
        for entry in items:
            if handoff.normalize(entry) not in known:
                bucket.append(entry)
                known.add(handoff.normalize(entry))
    return {k: v for k, v in merged.items() if v}


def write_record(root: Path, st: dict, *, status: dict | None = None, lock_timeout: float | None = None) -> dict | None:
    """Refresh the session's public record. Sessions that did nothing leave no file."""
    path = record_path(root, st["key"])
    lock_path = root / SESSIONS_DIR / f".{st['key']}.lock"
    timeout = resolve_lock_timeout(lock_timeout)
    with file_lock(lock_path, timeout=timeout) as lock:
        if not lock.acquired:
            candidate = {
                "version": 1,
                "key": st["key"],
                "agent": st.get("agent"),
                "session_id": st.get("session_id"),
                "models": st.get("models") or [],
                "runtime": st.get("runtime") or current_runtime(),
                "started_at": st.get("started_at"),
                "last_seen_at": now_iso(),
                "start_commit": st.get("head"),
                "end_commit": gitutil.head(root),
                "commits": st.get("commits") or [],
                "handoff": {"added": st.get("handoff_added") or {}, "removed": st.get("handoff_removed") or {}},
                "checks": (
                    {name: c.get("status") for name, c in (status.get("checks") or {}).items()}
                    if status is not None
                    else None
                ),
            }
            if st.get("interrupted"):
                candidate["interrupted"] = st["interrupted"]
            if status is not None:
                candidate["saved_at"] = status.get("saved_at")
            active = (
                candidate["commits"]
                or candidate["handoff"]["added"]
                or candidate["handoff"]["removed"]
                or candidate["checks"]
                or candidate.get("interrupted")
            )
            if not (active or path.exists()):
                return None
            pending_rel = preserve_pending(
                root,
                f"pending-session-{st['key']}",
                {
                    "kind": "pending-session",
                    "detected_at": now_iso(),
                    "reason": lock.reason,
                    "pending_record": candidate,
                },
            )
            where = f"; pending data preserved at {pending_rel}" if pending_rel else ""
            raise LockError(
                f"could not acquire session lock ({lock.reason}); {SESSIONS_DIR}/{st['key']}.json was not "
                f"overwritten{where}. Retry once the other write finishes.",
                lock_path=lock_path,
                pending_path=pending_rel,
                reason=lock.reason,
            )
        existing = load_json(path) or {}
        models = list(dict.fromkeys([*(existing.get("models") or []), *(st.get("models") or [])]))
        commits = _merge_commits(st.get("commits") or [], existing.get("commits") or [])
        old_handoff = existing.get("handoff") or {}
        added = _merge_handoff_map(st.get("handoff_added") or {}, old_handoff.get("added") or {})
        removed = _merge_handoff_map(st.get("handoff_removed") or {}, old_handoff.get("removed") or {})
        runtime = st.get("runtime") or existing.get("runtime") or current_runtime()
        if existing.get("runtime") and st.get("runtime") and existing["runtime"] != st["runtime"]:
            conflict_rel = f"{CONFLICTS_DIR}/session-{st['key']}-{secrets.token_hex(4)}.json"
            write_json(
                root / conflict_rel,
                {
                    "kind": "session-conflict",
                    "detected_at": now_iso(),
                    "preserved_record": existing,
                },
            )
        record = {
            "version": 1,
            "key": st["key"],
            "agent": st.get("agent"),
            "session_id": st.get("session_id"),
            "models": models,
            "runtime": runtime,
            "started_at": st.get("started_at"),
            "last_seen_at": now_iso(),
            "start_commit": st.get("head"),
            "end_commit": gitutil.head(root),
            "commits": commits,
            "handoff": {"added": added, "removed": removed},
            "checks": existing.get("checks"),
        }
        if st.get("interrupted"):
            record["interrupted"] = st["interrupted"]  # cut off by an error such as a usage limit; see brief
        if status is not None:
            record["checks"] = {name: c.get("status") for name, c in (status.get("checks") or {}).items()}
            record["saved_at"] = status.get("saved_at")
        elif "saved_at" in existing:
            record["saved_at"] = existing["saved_at"]
        active = (
            record["commits"]
            or record["handoff"]["added"]
            or record["handoff"]["removed"]
            or record["checks"]
            or record.get("interrupted")
        )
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


def runtime_label(record: dict) -> str:
    """Human-readable runtime environment for a session record, or ``unknown`` for legacy records."""
    return format_runtime(record.get("runtime"))


def attribution(root: Path) -> dict[str, dict]:
    """Normalized HANDOFF.md entry -> the session record that first added it."""
    index: dict[str, dict] = {}
    for record in reversed(list_records(root)):  # oldest first: the first author wins
        for entries in ((record.get("handoff") or {}).get("added") or {}).values():
            for entry in entries:
                index.setdefault(handoff.normalize(entry), record)
    return index
