"""``shiftnote review``: who did what, session by session, for a human to read."""

from __future__ import annotations

from pathlib import Path

from . import handoff
from .evidence import all_evidence, summary
from .session import label, list_records, runtime_label

ORDER = ("decisions", "rejected", "dead_ends", "findings", "proposals", "blockers", "next")


def _matches_env(record: dict, env: str) -> bool:
    rt = record.get("runtime")
    if not isinstance(rt, dict):
        return env == "unknown"
    os_val = rt.get("os") if isinstance(rt.get("os"), str) else ""
    env_lbl = rt.get("label") if isinstance(rt.get("label"), str) else ""
    if env == "unknown":
        return not os_val and not env_lbl
    return env in (os_val, env_lbl, runtime_label(record))


def build_review(
    root: Path,
    *,
    agent: str | None = None,
    model: str | None = None,
    env: str | None = None,
    last: int | None = None,
    since: str | None = None,
) -> str:
    records = list_records(root)
    filters = []
    if agent is not None:
        records = [r for r in records if (r.get("agent") or "unknown") == agent]
        filters.append(f"agent {agent!r}")
    if model is not None:
        records = [r for r in records if model in (r.get("models") or [])]
        filters.append(f"model {model!r}")
    if env is not None:
        records = [r for r in records if _matches_env(r, env)]
        filters.append(f"env {env!r}")
    if since:
        records = [r for r in records if str(r.get("started_at", "")) >= since]
        filters.append(f"since {since}")
    if last is not None:
        records = records[:last]
    out = ["# shiftnote review", ""]
    if not records:
        out.append(f"No sessions found for {' and '.join(filters)}." if filters else "No sessions recorded yet.")
        return "\n".join(out) + "\n"

    evidence_by_session: dict[str, list[dict]] = {}
    for rec in all_evidence(root):
        evidence_by_session.setdefault(rec.get("session") or "", []).append(rec)

    out.append(
        f"{len(records)} session(s), newest first. Handoff entries and commits are credited to the session whose "
        "hooks first saw them appear while it was at work, unless another session's record already claims them; "
        "evidence is recorded by the tool, not written by the agent."
    )
    for record in records:
        start = str(record.get("started_at", ""))[:16].replace("T", " ")
        end = str(record.get("last_seen_at", ""))[11:16]
        out += ["", f"## {start}–{end} · {label(record)}"]
        meta = [f"session `{record.get('session_id') or record.get('key')}`", f"env: {runtime_label(record)}"]
        checks = record.get("checks") or {}
        if checks:
            meta.append("checks at last save: " + ", ".join(f"{k} {v}" for k, v in checks.items()))
        out.append(" · ".join(meta))

        flags: list[str] = []
        commits = record.get("commits") or []
        if commits:
            out += ["", "### Commits"] + [f"- {c.get('sha', '')[:7]} {c.get('subject', '')}" for c in commits]

        added = (record.get("handoff") or {}).get("added") or {}
        for key in ORDER:
            items = added.get(key) or []
            if not items:
                continue
            out += ["", f"### {handoff.TITLES[key]}"]
            for entry in items:
                out.append(entry)
                if key == "dead_ends" and not handoff.cited(entry):
                    flags.append(f"Dead end without evidence: {handoff.normalize(entry.splitlines()[0])[:100]}")

        removed = (record.get("handoff") or {}).get("removed") or {}
        if removed:
            out += ["", "### Removed from HANDOFF.md"]
            for key in ORDER:
                for entry in removed.get(key) or []:
                    out.append(f"- ({handoff.TITLES[key]}) {handoff.normalize(entry.splitlines()[0])}")
            flags.append("This session removed handoff entries; check they were obsolete.")

        evidence = evidence_by_session.get(record.get("key") or "", [])
        if evidence:
            out += ["", "### Evidence"] + [f"- {e['id']}: {summary(e)}" for e in evidence]

        if commits and not added:
            flags.append("Committed work without adding anything to HANDOFF.md.")
        if flags:
            out += ["", "### Check these"] + [f"- {f}" for f in flags]
    return "\n".join(out) + "\n"
