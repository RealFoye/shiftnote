"""The saved status (``shiftnote save``) and work-tree comparisons.

``status.json`` is what makes progress verifiable: check results recorded by the tool, together with
the commit and work-tree snapshot they were measured on. Agents never write it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import gitutil
from .checks import CheckResult, run_checks
from .config import BOOKKEEPING, HANDOFF_PATH, STATUS_PATH, Config
from .util import load_json, now_iso, sha256, write_json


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


def save(root: Path, cfg: Config, *, session: str | None = None) -> tuple[dict, list[CheckResult]]:
    """Run the save-phase checks and record their results with the state they were measured on."""
    state = capture(root)  # snapshot first: this is the code the checks run against
    results = run_checks(root, cfg, "save")
    dirty = uncommitted_changes(root, state)
    status = {
        "version": 1,
        "saved_at": now_iso(),
        "session": session,
        "commit": state.head,
        "tree": state.tree,
        "dirty": bool(dirty),
        "handoff_sha256": file_hash(root, HANDOFF_PATH),
        "checks": {
            r.name: {"run": r.run, "status": r.status, "exit_code": r.exit_code, "duration": r.duration}
            for r in results
        },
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
