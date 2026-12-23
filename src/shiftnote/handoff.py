"""Reading HANDOFF.md: the part of the record only prose can hold (why, what was ruled out, dead ends)."""

from __future__ import annotations

import re
from pathlib import Path

from . import gitutil
from .config import HANDOFF_PATH

# Section key -> heading aliases (lower-case prefixes), English and Chinese.
SECTIONS: dict[str, tuple[str, ...]] = {
    "blockers": ("blockers", "blocker", "当前卡点", "卡点"),
    "next": ("next steps", "next", "下一步"),
    "decisions": ("decisions", "决策"),
    "rejected": ("rejected", "否决"),
    "dead_ends": ("dead ends", "dead-ends", "踩坑"),
    "findings": ("findings", "发现"),
    "proposals": ("goal change proposals", "proposals", "目标修改提议"),
}
TITLES = {
    "blockers": "Blockers",
    "next": "Next steps",
    "decisions": "Decisions",
    "rejected": "Rejected",
    "dead_ends": "Dead ends",
    "findings": "Findings",
    "proposals": "Goal change proposals",
}
# Sections whose entries are claims about what happened; these get attributed and checked for evidence.
RECORD_SECTIONS = ("decisions", "rejected", "dead_ends", "findings", "proposals", "blockers", "next")

EVIDENCE_RE = re.compile(r"\bev-[0-9a-f]{6}\b")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_BULLET = re.compile(r"^[-*+] |^\d+[.)] ")


def strip_comments(text: str) -> str:
    text = _COMMENT.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _section_key(heading: str) -> str | None:
    title = heading.strip().lower()
    for key, aliases in SECTIONS.items():
        if any(title.startswith(alias) for alias in aliases):
            return key
    return None


def parse_sections(text: str) -> dict[str, str]:
    """Bodies of the known ``## `` sections, comments removed. Unknown sections are ignored."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = _section_key(line[3:])
            if current is not None:
                sections.setdefault(current, [])
            continue
        if line.startswith("# "):
            current = None
            continue
        if current is not None:
            sections[current].append(line)
    return {key: strip_comments("\n".join(lines)) for key, lines in sections.items()}


def entries(body: str) -> list[str]:
    """Top-level list items, each with its indented continuation lines."""
    items: list[list[str]] = []
    for line in body.splitlines():
        if _BULLET.match(line):
            items.append([line])
        elif items and line.strip() and line[:1].isspace():
            items[-1].append(line)
    return ["\n".join(item) for item in items]


def all_entries(text: str) -> dict[str, list[str]]:
    sections = parse_sections(text)
    return {key: entries(sections.get(key, "")) for key in RECORD_SECTIONS}


def normalize(entry: str) -> str:
    """Comparison key for an entry: whitespace and bullet style don't matter."""
    text = _BULLET.sub("", entry.strip(), count=1)
    return re.sub(r"\s+", " ", text).strip()


def cited(text: str) -> list[str]:
    """Evidence IDs cited in the text, ignoring HTML comments (the templates carry example IDs)."""
    return list(dict.fromkeys(EVIDENCE_RE.findall(_COMMENT.sub("", text))))


def read(root: Path) -> str:
    path = root / HANDOFF_PATH
    return path.read_text(encoding="utf-8-sig") if path.is_file() else ""


def read_at(root: Path, commit: str | None) -> str:
    if not commit:
        return ""
    try:
        return gitutil.git(root, "show", f"{commit}:{HANDOFF_PATH}")
    except gitutil.GitError:
        return ""


def diff_entries(before: dict[str, list[str]], after: dict[str, list[str]]) -> tuple[dict, dict]:
    """Entries added and removed between two parsed handoffs, per section."""
    added: dict[str, list[str]] = {}
    removed: dict[str, list[str]] = {}
    for key in RECORD_SECTIONS:
        old = {normalize(e): e for e in before.get(key, [])}
        new = {normalize(e): e for e in after.get(key, [])}
        plus = [e for k, e in new.items() if k not in old]
        minus = [e for k, e in old.items() if k not in new]
        if plus:
            added[key] = plus
        if minus:
            removed[key] = minus
    return added, removed


def clip(text: str, max_lines: int) -> str:
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines] + [f"... ({len(lines) - max_lines} more lines)"])
