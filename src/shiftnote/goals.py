"""The goal layer: GOALS.md, the check definitions and protected files, owned by humans.

Optional (``[goals] lock = true``). A human approves the goal layer with ``shiftnote approve``; that
records a hash of every goal-layer file in ``.shiftnote/approved.json``. Anything that differs from that
record afterwards was changed without approval.
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import gitutil
from .config import APPROVALS_LOG, APPROVED_PATH, CONFIG_PATH, GOALS_PATH, STATE_DIR, Config
from .user import config_file_hash, local_storage_mode, trust_config, trusted_config_hash
from .util import now_iso, sha256

ALWAYS_GOALS = (GOALS_PATH, CONFIG_PATH)


def is_goal_path(rel: str, cfg: Config) -> bool:
    if rel in ALWAYS_GOALS:
        return True
    if rel == STATE_DIR or rel.startswith(STATE_DIR + "/"):
        return False  # shiftnote's own state is guarded separately
    return any(fnmatch.fnmatchcase(rel, pattern) for pattern in cfg.protect)


def current_goal_files(root: Path, cfg: Config, *, staged: bool = False) -> dict[str, str]:
    """Hash of every goal-layer file, read from the index if ``staged`` else from disk."""
    hashes: dict[str, str] = {}
    for rel in gitutil.list_files(root, staged=staged):
        if not is_goal_path(rel, cfg):
            continue
        data = gitutil.read_staged(root, rel) if staged else (root / rel).read_bytes()
        if data is not None:
            hashes[rel] = sha256(data)
    return hashes


def load_approved(root: Path, *, staged: bool = False) -> tuple[dict | None, bool]:
    """The approval record and whether one exists but cannot be read.

    In the staged view the record comes from the index; a record approved on disk but not staged yet
    still counts, so staging a goal change never slips past an approval that exists locally.
    """
    path = root / APPROVED_PATH
    data = gitutil.read_staged(root, APPROVED_PATH) if staged else None
    if data is None:
        data = path.read_bytes() if path.is_file() else None
    if data is None:
        return None, False
    try:
        record = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, True
    if not isinstance(record, dict) or not isinstance(record.get("files"), dict):
        return None, True
    return record, False


@dataclass
class GoalDiff:
    approved: bool  # an approval record exists
    added: list[str] = field(default_factory=list)  # new goal-layer files: raises the bar, still needs approval
    modified: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unprotected: list[str] = field(default_factory=list)  # still on disk, no longer covered by [protect]
    approved_at: str | None = None
    approved_by: str | None = None
    unreadable_record: bool = False

    @property
    def lowered(self) -> list[str]:
        """Changes that can lower the goals."""
        return (
            [f"{p} (modified)" for p in self.modified]
            + [f"{p} (deleted)" for p in self.deleted]
            + [f"{p} (no longer protected)" for p in self.unprotected]
        )

    @property
    def clean(self) -> bool:
        return not self.lowered and not self.unreadable_record

    @property
    def unchanged(self) -> bool:
        return self.clean and not self.added


def checks_trusted(cfg: Config, diff: GoalDiff, *, require_approval: bool = False) -> bool:
    """Whether check commands may run unattended (from a hook).

    Refuses when .shiftnote/approved.json is unreadable, or when .shiftnote/config.toml differs from an
    existing human approval (including turning [goals] lock off or adding an unapproved config.toml).
    When ``require_approval`` is True (shared/private-storage projects), also refuses when no human
    approval record exists yet.
    """
    if diff.unreadable_record:
        return False
    if diff.approved:
        if CONFIG_PATH in diff.modified or CONFIG_PATH in diff.deleted or CONFIG_PATH in diff.unprotected:
            return False
        if CONFIG_PATH in diff.added:
            return False
        return True
    if require_approval and cfg.checks:
        return False
    if not cfg.lock_goals:
        return True
    return CONFIG_PATH not in diff.modified and CONFIG_PATH not in diff.deleted


def checks_trusted_for_repo(
    root: Path, cfg: Config, *, require_approval: bool | None = None
) -> tuple[bool, GoalDiff | None]:
    """Trust check for unattended hooks, catching unapproved edits and untrusted shared configs.

    - When ``[goals] lock = true`` (or ``.shiftnote/approved.json`` exists/is unreadable): enforces human
      approval via ``approved.json``.
    - Otherwise in ``private`` (shared) storage mode: trusts checks whose exact ``.shiftnote/config.toml``
      digest was already recognized on this machine (via ``init``, ``install``, ``check``, or ``save``),
      and blocks unattended execution when a config is new or modified by another environment.
    """
    strict = (local_storage_mode() == "private") if require_approval is None else require_approval
    if cfg.lock_goals:
        diff = diff_goals(root, cfg)
        return checks_trusted(cfg, diff, require_approval=strict), diff
    record, unreadable = load_approved(root)
    if record is None and not unreadable:
        if strict and cfg.checks:
            current_hash = config_file_hash(root)
            if current_hash and trusted_config_hash(root) == current_hash:
                return True, None
            return False, None
        return True, None
    diff = diff_goals(root, cfg)
    trusted = checks_trusted(cfg, diff, require_approval=strict)
    return trusted, None if trusted else diff


def diff_goals(root: Path, cfg: Config, *, staged: bool = False) -> GoalDiff:
    current = current_goal_files(root, cfg, staged=staged)
    record, unreadable = load_approved(root, staged=staged)
    if record is None:
        return GoalDiff(approved=False, added=sorted(current), unreadable_record=unreadable)
    approved: dict[str, str] = record["files"]
    present = set(gitutil.list_files(root, staged=staged))
    removed = sorted(set(approved) - set(current))
    return GoalDiff(
        approved=True,
        added=sorted(set(current) - set(approved)),
        modified=sorted(p for p in current if p in approved and approved[p] != current[p]),
        deleted=[p for p in removed if p not in present],
        unprotected=[p for p in removed if p in present],
        approved_at=record.get("approved_at"),
        approved_by=record.get("by"),
    )


def approve(root: Path, cfg: Config, reason: str, *, by: str) -> GoalDiff | None:
    """Record the current goal layer as approved. Returns the approved diff, or None if nothing changed."""
    diff = diff_goals(root, cfg)
    if diff.approved and diff.unchanged:
        return None
    stamp = now_iso()
    record = {
        "version": 1,
        "approved_at": stamp,
        "by": by,
        "files": dict(sorted(current_goal_files(root, cfg).items())),
    }
    (root / APPROVED_PATH).parent.mkdir(parents=True, exist_ok=True)
    (root / APPROVED_PATH).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    entry = {
        "approved_at": stamp,
        "by": by,
        "reason": reason,
        "added": diff.added,
        "modified": diff.modified,
        "deleted": diff.deleted,
        "unprotected": diff.unprotected,
    }
    with (root / APPROVALS_LOG).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    trust_config(root)
    return diff
