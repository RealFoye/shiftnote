"""The saved status (``shiftnote save``) and work-tree comparisons.

``status.json`` is what makes progress verifiable: check results recorded by the tool, together with
the commit and work-tree snapshot they were measured on. Agents never write it.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from . import gitutil, handoff
from .checks import CheckResult, run_checks
from .config import BOOKKEEPING, CONFLICTS_DIR, HANDOFF_PATH, SESSIONS_DIR, STATE_DIR, STATUS_PATH, Config
from .user import current_runtime
from .util import file_lock, load_json, now_iso, sha256, write_json


@dataclass
class WorkState:
    head: str | None
    tree: str  # snapshot of the work tree, uncommitted changes included


def capture(root: Path) -> WorkState:
    return WorkState(head=gitutil.head(root), tree=gitutil.snapshot_tree(root))


def file_hash(root: Path, rel: str) -> str | None:
    path = root / rel
    return sha256(path.read_bytes()) if path.is_file() else None


def load_status(root: Path) -> dict | None:
    return load_json(root / STATUS_PATH)


def list_conflicts(root: Path) -> list[Path]:
    directory = root / CONFLICTS_DIR
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


def _status_digest(status: dict | None) -> str | None:
    if status is None:
        return None
    return sha256(json.dumps(status, sort_keys=True, ensure_ascii=False).encode())


def _revision(status: dict | None) -> int:
    raw = (status or {}).get("revision")
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0


def _newest_session_saved_at(root: Path) -> str | None:
    directory = root / SESSIONS_DIR
    if not directory.is_dir():
        return None
    newest = ""
    for path in directory.glob("*.json"):
        rec = load_json(path)
        saved_at = (rec or {}).get("saved_at")
        if isinstance(saved_at, str) and saved_at > newest:
            newest = saved_at
    return newest or None


def read_fresh_state(
    root: Path,
    *,
    expected_revision: int | None = None,
    expected_marker: str | None = None,
    retries: int = 3,
    delay: float = 0.05,
) -> tuple[dict | None, str, str | None]:
    """Read status.json and HANDOFF.md with bounded retries when a shared mount cache lags.

    Returns ``(status, handoff_text, stale_warning)``. ``stale_warning`` is None when consistent.
    """
    status: dict | None = None
    handoff_text = ""
    warning: str | None = None
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        status_file = root / STATUS_PATH
        status = load_status(root)
        handoff_text = handoff.read(root)
        reasons: list[str] = []
        if status_file.is_file() and status is None:
            reasons.append(f"{STATUS_PATH} exists but could not be parsed (possible in-flight write or stale cache)")
        if expected_revision is not None:
            seen_rev = _revision(status)
            if status is None or seen_rev < expected_revision:
                reasons.append(
                    f"expected save revision >= {expected_revision}, but saw {seen_rev if status else 'none'}"
                )
        if expected_marker and expected_marker not in handoff_text:
            reasons.append(f"expected handoff marker {expected_marker!r} is not visible in {HANDOFF_PATH} yet")
        newest_saved = _newest_session_saved_at(root)
        status_saved = str((status or {}).get("saved_at") or "")
        if newest_saved and status_saved and newest_saved > status_saved:
            reasons.append(
                f"{STATUS_PATH} (saved_at {status_saved}) is older than a newer session record ({newest_saved})"
            )
        if not reasons:
            return status, handoff_text, None
        warning = (
            "Shared directory cache may be stale after bounded retries ("
            + "; ".join(reasons)
            + "). Refresh or sync the shared folder before editing or saving to avoid overwriting newer work."
        )
        if attempt + 1 < attempts:
            time.sleep(delay)
    return status, handoff_text, warning


def base_ref(root: Path, record: dict | None) -> str | None:
    """Best object to diff against for a saved record: its work-tree snapshot, else its commit.

    The snapshot tree only exists in the clone that wrote it; other clones fall back to the commit.
    """
    if not record:
        return None
    for key in ("tree", "commit", "head"):
        ref = record.get(key)
        if isinstance(ref, str) and gitutil.has_object(root, ref):
            return ref
    return None


def work_changes(root: Path, a: str, b: str) -> list[str]:
    """Files that changed between two refs, ignoring shiftnote's own records."""
    return gitutil.changed_files(root, a, b, exclude=BOOKKEEPING)


def uncommitted_changes(root: Path, state: WorkState) -> list[str]:
    return work_changes(root, state.head or gitutil.empty_tree(root), state.tree)


def changed_since(root: Path, record: dict | None, state: WorkState) -> list[str] | None:
    """Work changes since a saved record, or None if the record is missing or not in this clone's history."""
    ref = base_ref(root, record)
    if ref is None or (record and record.get("dirty") and ref != record.get("tree")):
        # A commit is not a reliable fallback for an unavailable uncommitted snapshot.
        return None
    return work_changes(root, ref, state.tree)


def _check_entry(r: CheckResult) -> dict[str, object]:
    entry: dict[str, object] = {
        "run": r.run,
        "status": r.status,
        "exit_code": r.exit_code,
        "duration": r.duration,
    }
    if r.reason:
        entry["reason"] = r.reason
    if r.runtime:
        entry["runtime"] = r.runtime
    return entry


def save(root: Path, cfg: Config, *, session: str | None = None) -> tuple[dict, list[CheckResult]]:
    """Run the save-phase checks and record their results with the state they were measured on.

    Uses atomic writes and conflict detection: if another session saved concurrently while checks ran,
    the displaced status snapshot is preserved under ``.shiftnote/conflicts/`` instead of being lost.
    """
    before = load_status(root)
    before_digest = _status_digest(before)
    state = capture(root)  # snapshot first: this is the code the checks run against
    results = run_checks(root, cfg, "save")
    dirty = uncommitted_changes(root, state)
    rt = current_runtime()
    with file_lock(root / STATE_DIR / ".save.lock"):
        current = load_status(root)
        current_digest = _status_digest(current)
        revision = max(_revision(before), _revision(current)) + 1
        status: dict[str, object] = {
            "version": 1,
            "revision": revision,
            "saved_at": now_iso(),
            "session": session,
            "runtime": rt,
            "commit": state.head,
            "tree": state.tree,
            "dirty": bool(dirty),
            "handoff_sha256": file_hash(root, HANDOFF_PATH),
            "checks": {r.name: _check_entry(r) for r in results},
        }
        if current is not None and current_digest != before_digest:
            name = f"status-rev{_revision(current)}-{secrets.token_hex(4)}.json"
            conflict_rel = f"{CONFLICTS_DIR}/{name}"
            write_json(
                root / conflict_rel,
                {
                    "kind": "status-conflict",
                    "detected_at": now_iso(),
                    "displaced_by_session": session,
                    "displaced_by_runtime": rt,
                    "preserved_record": current,
                },
            )
            status["conflict"] = {
                "preserved": conflict_rel,
                "displaced_session": current.get("session"),
                "displaced_saved_at": current.get("saved_at"),
            }
        write_json(root / STATUS_PATH, status)
    return status, results


def needs_save(root: Path, cfg: Config, state: WorkState | None = None) -> bool:
    """True when the checks should run again: new committed work since the last save, or redefined checks.

    Uncommitted edits don't count. Saving at every turn that touched a file ran the whole test suite while
    the agent waited, for a result the next session's brief re-runs anyway; commits are the unit of work.
    """
    status = load_status(root)
    if status is None:
        return True
    saved = status.get("checks") or {}
    if any(c.name not in saved or saved[c.name].get("run") != c.run for c in cfg.checks if "save" in c.when):
        return True
    head = (state or capture(root)).head
    if head is None or head == status.get("commit"):
        return False
    ref = base_ref(root, status)
    if ref is None or (status.get("dirty") and ref != status.get("tree")):
        return True  # can't tell what the last save ran on
    # Compare with the code the checks last ran on: committing exactly what was saved needs no new run.
    return bool(work_changes(root, ref, head))
