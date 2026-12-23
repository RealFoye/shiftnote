"""``shiftnote brief``: what the incoming agent needs to know, verified before it is trusted."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import gitutil, handoff
from .checks import CheckResult, run_check
from .condense import TARGET, Item, Section, condense, shorten, size
from .config import BOOKKEEPING, CONFIG_PATH, GOALS_PATH, HANDOFF_PATH, SESSIONS_DIR, STATUS_PATH, Check, Config
from .evidence import load_evidence, local_commands, summary
from .goals import GoalDiff, checks_trusted_for_repo
from .record import (
    base_ref,
    capture,
    changed_since,
    list_conflicts,
    read_fresh_state,
    uncommitted_changes,
    work_changes,
)
from .scaffold import GOALS as GOALS_TEMPLATES
from .session import all_states, attribution, label, list_records
from .user import format_runtime

GOALS_MAX_LINES = 60
SECTION_MAX_LINES = 40
LIST_MAX = 10
RECENT_SESSIONS = 3

PROTOCOL = [
    "Don't trust claims this brief does not confirm. Progress is what the checks show; a dead end is only as "
    "good as its evidence.",
    "Back claims with evidence: run commands whose result matters as `shiftnote run -- <command>` (with hooks, "
    "shell commands are recorded automatically) and cite the evidence ID in HANDOFF.md.",
    "Record as you go in HANDOFF.md: decisions (who decided, the user or you, and why), rejected options, dead "
    "ends with evidence, findings, blockers and next steps. shiftnote attributes each entry to your session.",
    "GOALS.md and .shiftnote/ are not yours to edit. If a goal looks wrong, add a goal change proposal and tell "
    "the user. Never weaken a test or check to make it pass.",
    "Before you stop: update HANDOFF.md, then run `shiftnote save`.",
]

# The protocol in a condensed brief. AGENTS.md has it in full.
SHORT_PROTOCOL = [
    "Read the complete record first. Don't trust claims that the checks or the evidence don't confirm.",
    "Record decisions, rejected options, dead ends (with evidence IDs), findings, blockers and next steps in "
    "HANDOFF.md as you go. GOALS.md and .shiftnote/ are not yours to edit.",
    "Before you stop: update HANDOFF.md, then run `shiftnote save`.",
]

# The protocol in a read-only session, full brief or condensed. A session can stop being read-only without a new
# brief (Claude Code after a plan is approved), so it also says when it ends.
READ_ONLY_PROTOCOL = [
    "This session is read-only: read, verify and report to the user. Include anything HANDOFF.md should say, so that "
    "a later session can write it down.",
    "Don't trust claims that the checks or the evidence don't confirm. Verify them by reading the code, the saved "
    "check results and the evidence.",
    "Do not edit HANDOFF.md, GOALS.md, .shiftnote/ or anything else in the project, and do not use the shiftnote "
    "commands that write (`brief`, `run`, `rerun`, `check`, `save`, `approve`), even where AGENTS.md or the record "
    "asks for it.",
    "If the user ends read-only mode, for example by approving a plan, these limits end too: follow AGENTS.md from "
    "then on.",
]

# (section, heading, how many of the latest entries to show; 0 = all)
HANDOFF_VIEW = (
    ("blockers", "Blockers", 0),
    ("next", "Next steps", 0),
    ("proposals", "Goal change proposals", 0),
    ("rejected", "Rejected (don't redo these without a new reason)", 10),
    ("dead_ends", "Dead ends (check the evidence before retrying)", 8),
    ("decisions", "Decisions", 5),
    ("findings", "Findings", 5),
)

# How a condensed brief shares its space, in the order it shows the sections: (section, weight).
CONDENSED_VIEW = (
    ("decisions", 17),
    ("rejected", 11),
    ("dead_ends", 13),
    ("blockers", 10),
    ("next", 12),
    ("proposals", 4),
    ("findings", 4),
)
META_IDS = 4
UNRECORDED_HEADING = "## Last session's unrecorded commands (this machine only; cite them to keep them)"
UNRECORDED_HEADING_READ_ONLY = "## Last session's unrecorded commands (this machine only)"
_TEMPLATE_HEADINGS = {line for text in GOALS_TEMPLATES.values() for line in text.splitlines() if line.startswith("#")}
# Decisions a person made come before the agent's own when there isn't room for all. This only ranks entries.
_BY_A_PERSON = re.compile(r"用户|作者|拍板|\b(?:user|human|owner|author|maintainer)\b", re.I)


@dataclass
class CheckRow:
    check: Check
    saved: dict | None  # this check's entry in status.json, if it is comparable
    now: CheckResult | None  # None when not re-run
    verdict: str

    @property
    def alarming(self) -> bool:
        if self.now is not None:
            return not self.now.ok
        return bool(self.saved and self.saved.get("status") in {"fail", "unavailable", "timeout", "error"})

    def describe(self, code_changed: bool | None) -> str:
        before = self.saved.get("status") if self.saved else None
        saved_rt = format_runtime(self.saved.get("runtime")) if self.saved and self.saved.get("runtime") else None
        now_rt = format_runtime(self.now.runtime) if self.now and self.now.runtime else None
        saved_where = f" on {saved_rt}" if saved_rt and saved_rt != "unknown" else ""
        diff_env = f" [last save: {saved_rt}, now: {now_rt}]" if saved_rt and now_rt and saved_rt != now_rt else ""
        now = self.now.describe() if self.now else None
        reason = self.now.reason if self.now else ""
        return {
            "confirmed": "confirmed: passed at last save and passes now",
            "contradicted": "CONTRADICTED: passed at last save, fails now on the same code "
            "(the save was wrong, the check is flaky, or this environment differs)" + diff_env,
            "regressed": "REGRESSED: passed at last save, fails now"
            + ("; code changed since" if code_changed else "")
            + diff_env,
            "fixed": f"fixed since last save: was {before}{saved_where}, passes now",
            "still-failing": f"still failing: {before}{saved_where} at last save, {now} now",
            "new-pass": "passes now (no earlier record to compare)",
            "new-fail": f"{now} now (no earlier record to compare)",
            "skipped": f"not run here ({reason or 'not configured for this OS'}); "
            f"last save: {before or 'no record'}{saved_where}",
            "unavailable": f"UNAVAILABLE in this environment ({reason or 'command/dependency missing'}); "
            f"last save: {before or 'no record'}{saved_where}",
            "not-rerun": f"not re-run here; last save: {before or 'no record'}{saved_where}",
        }[self.verdict]


def compare(check: Check, saved: dict | None, now: CheckResult | None, code_changed: bool | None) -> str:
    before = saved.get("status") if saved else None
    if now is None:
        return "not-rerun"
    if now.status == "skipped":
        return "skipped"
    if now.status == "unavailable":
        return "unavailable"
    if before is None:
        return "new-pass" if now.passed else "new-fail"
    if before == "pass":
        if now.passed:
            return "confirmed"
        return "contradicted" if code_changed is False else "regressed"
    return "fixed" if now.passed else "still-failing"


def _short(sha: str | None) -> str:
    return sha[:7] if sha else "none"


def _names(paths: list[str]) -> str:
    shown = ", ".join(paths[:LIST_MAX])
    return shown + (f" (+{len(paths) - LIST_MAX} more)" if len(paths) > LIST_MAX else "")


def _first_line(entry: str, width: int = 120) -> str:
    line = handoff.normalize(entry.splitlines()[0])
    return line if len(line) <= width else line[: width - 3] + "..."


def _goal_attention(diff: GoalDiff, root: Path, *, read_only: bool = False) -> list[str]:
    items = []
    if diff.unreadable_record:
        items.append(
            ".shiftnote/approved.json is unreadable, so the goal layer cannot be verified. "
            + ("Tell the user." if read_only else "Ask the user to re-approve with `shiftnote approve`.")
        )
    elif not diff.approved and (root / GOALS_PATH).is_file():
        items.append(
            "The goals have never been approved by a human. "
            + (
                "Tell the user."
                if read_only
                else "Ask the user to review GOALS.md and .shiftnote/config.toml, then run `shiftnote approve` in a "
                "terminal."
            )
        )
    if diff.lowered:
        items.append(
            f"Goal layer changed without human approval: {_names(diff.lowered)}. Checks may pass only "
            "because of this. Don't build on these changes; ask the user to review them."
        )
    if diff.approved and diff.added:
        items.append(f"New goal-layer files not yet approved: {_names(diff.added)}.")
    return items


def _session_line(record: dict) -> str:
    added = (record.get("handoff") or {}).get("added") or {}
    parts = [f"{len(record.get('commits') or [])} commit(s)"]
    parts += [f"+{len(v)} {handoff.TITLES[k].lower()}" for k, v in added.items() if v]
    removed = sum(len(v) for v in ((record.get("handoff") or {}).get("removed") or {}).values())
    if removed:
        parts.append(f"-{removed} handoff entries")
    checks = record.get("checks") or {}
    if checks:
        parts.append("checks: " + ", ".join(f"{k} {v}" for k, v in checks.items()))
    when = str(record.get("started_at", ""))[:16].replace("T", " ")
    return f"- {when} · {label(record)} · " + " · ".join(parts)


def _cut_off(root: Path, session: dict | None, text: str) -> tuple[list[str], list[str]]:
    """Attention lines and command lines about the last other session, if it stopped mid-work.

    An agent that runs out of quota (or is closed) can't write up its last steps. Its hooks still recorded
    its commands on this machine: list the ones after its last HANDOFF.md update that HANDOFF.md doesn't cite.
    """
    current = (session or {}).get("key")
    last = next((s for s in all_states(root) if s.get("key") != current), None)
    record = next((r for r in list_records(root) if r.get("key") != current), None)
    record_when = str((record or {}).get("last_seen_at") or (record or {}).get("started_at") or "")
    local_when = str((last or {}).get("touched_at") or (last or {}).get("started_at") or "")
    record_started = str((record or {}).get("started_at") or "")
    local_started = str((last or {}).get("started_at") or "")
    newer_public = (
        record is not None
        and last is not None
        and record.get("key") != last.get("key")
        and (record_when > local_when or (record_when >= local_when and record_started > local_started))
    )
    if last is None or newer_public:
        cut = (record or {}).get("interrupted")
        if not cut:
            return [], []
        return [f"The last session ({label(record)}) was cut off ({cut.get('reason')}) at {cut.get('at')}. "
                "Its last steps may be missing from HANDOFF.md."], []  # fmt: skip
    since = str(last.get("handoff_touched_at") or "")
    known = set(handoff.cited(text))
    later = [c for c in local_commands(root, last["key"])
             if str(c.get("recorded_at") or "") >= since and c.get("id") not in known]  # fmt: skip
    cut = last.get("interrupted")
    unfinished = later and str(later[-1].get("recorded_at") or "") > str(last.get("stopped_at") or "")
    if not cut and not unfinished:
        return [], []
    who = label(last)
    if cut:
        head = (f"The last session ({who}) was cut off ({cut.get('reason')}) at {cut.get('at')}. Its last steps "
                "may be missing from HANDOFF.md.")  # fmt: skip
    else:
        head = (f"The last session ({who}) ran commands after its last HANDOFF.md update and has not finished a "
                "turn since: it may still be at work, or it ran out of quota or was closed, in which case its last "
                "steps are missing from HANDOFF.md.")  # fmt: skip
    if later:
        head += ' See "Last session\'s unrecorded commands" below and check what they showed before redoing them.'
    lines = []
    for c in later[-LIST_MAX:]:
        code = "?" if c.get("exit_code") is None else c["exit_code"]
        first = ((c.get("command") or "").strip().splitlines() or [""])[0]
        when = str(c.get("recorded_at") or "")[:16].replace("T", " ")
        lines.append(f"- {c.get('id')}  exit {code}  {when}  {first[:120]}")
    return [head], lines


def build_brief(
    root: Path,
    cfg: Config,
    *,
    run: bool = True,
    read_only: bool = False,
    session: dict | None = None,
    skipped: str | None = None,
    created: list[str] | None = None,
    note: str | None = None,
    expected_revision: int | None = None,
    expected_marker: str | None = None,
    retries: int = 3,
    retry_delay: float = 0.05,
    limit: int | None = None,
) -> str:
    """The brief. ``skipped``: why checks were not re-run. ``created``: what a global hook just set up here.
    ``note``: a line about where the session runs, e.g. above the project. ``read_only`` avoids writing git
    objects or running any check commands. ``limit``: the most characters the agent takes from a hook; a longer
    brief is condensed, and tells the agent to read the complete record."""
    if read_only:
        run = False
        skipped = skipped or "this session is read-only"
    head = gitutil.head(root) if read_only else None
    state = None if read_only else capture(root)
    current_head = head if read_only else state.head
    trusted, goal_diff = checks_trusted_for_repo(root, cfg)
    untrusted = not trusted
    run = run and not untrusted
    status, text, stale_warning = read_fresh_state(
        root,
        expected_revision=expected_revision,
        expected_marker=expected_marker,
        retries=retries,
        delay=retry_delay,
        read_only=read_only,
    )
    uncommitted = (
        gitutil.uncommitted_paths(root, exclude=BOOKKEEPING) if read_only else uncommitted_changes(root, state)
    )
    if read_only:
        if status is None or status.get("dirty"):
            code_changed: bool | None = None
        elif status.get("commit") and current_head and gitutil.has_object(root, status["commit"]):
            code_changed = bool(work_changes(root, status["commit"], current_head)) or bool(uncommitted)
        else:
            code_changed = None
    else:
        since = changed_since(root, status, state)
        code_changed = None if since is None else bool(since)

    saved_checks = (status or {}).get("checks") or {}
    rows: list[CheckRow] = []
    for check in cfg.checks:
        saved = saved_checks.get(check.name)
        if saved is not None and saved.get("run") != check.run:
            saved = None  # the command changed: the old result says nothing about this one
        now = run_check(root, check) if run and "brief" in check.when else None
        rows.append(CheckRow(check, saved, now, compare(check, saved, now, code_changed)))

    attention = _goal_attention(goal_diff, root, read_only=read_only) if goal_diff else []
    if stale_warning:
        attention.append(stale_warning)
    conflicts = list_conflicts(root)
    if conflicts:
        attention.append(
            f"Concurrent save conflict(s) preserved under .shiftnote/conflicts/ ({len(conflicts)} file(s)). "
            + ("Tell the user; leave them in place." if read_only else "Review both sides before removing them.")
        )
    if created:
        made = [line.removeprefix("created ").removeprefix("updated ") for line in created
                if line.startswith(("created", "updated"))]  # fmt: skip
        attention.append(
            "shiftnote set up a handoff record in this project just now (" + ", ".join(made) + "). Tell the "
            "user: GOALS.md is theirs to fill in, and the check in .shiftnote/config.toml was guessed. Commit "
            "these files with your next commit."
        )
    if untrusted and not read_only:
        if goal_diff is None:
            attention.append(
                f"Checks were not run automatically: {CONFIG_PATH} is new or changed since this machine last "
                "trusted it. Show the check command(s) in .shiftnote/config.toml to the user and ask whether "
                "to run `shiftnote check` to verify and trust them on this machine."
            )
        elif not goal_diff.approved and not goal_diff.unreadable_record:
            attention.append(
                f"Checks were not run: {CONFIG_PATH} has not been approved by a human yet "
                "(run `shiftnote approve` in a terminal before automatic checks run here)."
            )
        else:
            attention.append(
                f"Checks were not run: {CONFIG_PATH} changed without human approval, so its commands are "
                "not trusted to run automatically."
            )
    commit = (status or {}).get("commit")
    committed: list[str] = []
    changes_section: list[str] = []
    if status is None:
        attention.append("No earlier save to verify against: the check results below are the first baseline.")
    elif commit and not gitutil.has_object(root, commit):
        attention.append(
            f"The last save refers to commit {_short(commit)}, which is not in this clone's history "
            "(rebased, or not fetched), so results cannot be tied to code."
        )
    elif commit and current_head:
        # Against the code the last save ran on: committing exactly what was saved is not unsaved work.
        committed = work_changes(root, base_ref(root, status) or commit, current_head)
        count = gitutil.count_commits(root, commit, current_head)
        if count:
            stat = gitutil.shortstat(root, commit, current_head, BOOKKEEPING)
            changes_section.append(f"- {count} commit(s) since {_short(commit)}" + (f": {stat}" if stat else ""))
            changes_section += [f"  - {line}" for line in gitutil.log_oneline(root, commit, current_head, LIST_MAX)]
    if committed:
        attention.append(
            f"Work was committed after the last save and never saved ({len(committed)} file(s)). "
            "Whoever made it did not run `shiftnote save`, so nothing about it is verified."
        )
    if status and status.get("dirty"):
        attention.append("The last save was taken with uncommitted changes, so its results may not match any commit.")
    for row in rows:
        if row.alarming:
            attention.append(f"Check `{row.check.name}` {row.describe(code_changed)}.")
    if uncommitted:
        changes_section.append(f"- Uncommitted changes: {_names(uncommitted)}")

    # The handoff, with who wrote each entry and what backs it.
    sections = handoff.parse_sections(text)
    authors = attribution(root)
    pool = {c.get("id"): c for c in local_commands(root)}

    def lookup(eid: str) -> tuple[dict | None, bool]:
        rec = load_evidence(root, eid)
        return (rec, True) if rec else (pool.get(eid), False)

    dead_ends = handoff.entries(sections.get("dead_ends", ""))
    unbacked = [e for e in dead_ends if not handoff.cited(e)]
    if unbacked:
        attention.append(
            f"{len(unbacked)} of {len(dead_ends)} dead end(s) cite no evidence. Treat them as "
            "unverified claims and re-check before relying on them."
        )
    missing = [eid for eid in handoff.cited(text) if lookup(eid)[0] is None]
    if missing:
        attention.append(f"HANDOFF.md cites evidence that does not exist: {', '.join(missing)}.")
    current_key = (session or {}).get("key")
    previous = [r for r in list_records(root) if r.get("key") != current_key]
    if previous:
        removed = [e for v in ((previous[0].get("handoff") or {}).get("removed") or {}).values() for e in v]
        if removed:
            shown = "; ".join(_first_line(e, 80) for e in removed[:3])
            attention.append(
                f"The last session ({label(previous[0])}) removed {len(removed)} HANDOFF.md "
                f"entr{'y' if len(removed) == 1 else 'ies'}: {shown}. Make sure they were not still "
                "needed."
            )
    if sections.get("proposals"):
        attention.append("HANDOFF.md has goal change proposals waiting for the user. Raise them.")
    cut_heads, cut_commands = _cut_off(root, session, text)
    attention += cut_heads

    intro: list[str] = []
    if session:
        models = ", ".join(session.get("models") or []) or "model unknown"
        who = f"{session.get('agent')} ({models})"
        if read_only:
            intro += [
                f"This session is read-only ({who}): checks were not re-run and no repository files were modified.",
            ]
        elif session.get("session_id"):
            intro += [f"This session is recorded as {who} through shiftnote hooks. Shell commands are logged "
                    "automatically; you don't need --agent or --model."]  # fmt: skip
        elif session.get("agent") in (None, "unknown"):
            intro += ["This session's agent is unknown. Run `shiftnote brief --agent <tool> --model <model>` so your "
                    "work is attributed to you."]  # fmt: skip
        else:
            intro += [f"This session is recorded as {who}. There are no hooks logging commands, so back claims with "
                    "`shiftnote run -- <command>`."]  # fmt: skip
    if note:
        intro += [note]
    out: list[str] = ["# shiftnote brief", ""]
    for line in intro:
        out += [line, ""]
    out.append("## Needs attention")
    if not attention:
        if not rows or all(row.now is None for row in rows):
            attention.append("No checks were run. See Checks below for the last recorded results.")
        elif all(row.verdict == "confirmed" for row in rows):
            attention.append("Nothing unusual: the checks agree with the last save.")
        else:
            attention.append("All checks run here passed. See Checks below for skipped checks and comparisons.")
    out += [f"- {item}" for item in attention]

    out += ["", _goals_heading(goal_diff)]
    goals_path = root / GOALS_PATH
    goals = goals_path.read_text(encoding="utf-8-sig") if goals_path.is_file() else None
    out.append("(no GOALS.md)" if goals is None else handoff.clip(handoff.strip_comments(goals), GOALS_MAX_LINES))

    if status:
        rt_note = f" on {format_runtime(status.get('runtime'))}" if status.get("runtime") else ""
        rev_note = f" (rev {status['revision']})" if status.get("revision") else ""
        saved_at = f"{_short(commit)} at {status.get('saved_at')}{rt_note}{rev_note}"
    else:
        saved_at = "none"
    checks_heading = f"## Checks (last save: {saved_at})"
    out += ["", checks_heading]
    if skipped and rows:
        out.append(f"Not re-run: {skipped}.")
    if not rows:
        out.append("(no checks defined in .shiftnote/config.toml)")
    for row in rows:
        out.append(f"- `{row.check.name}`: {row.describe(code_changed)}")
        if row.now and not row.now.ok and row.now.output_tail:
            out += ["  ```", *[f"  {line}" for line in row.now.output_tail.splitlines()], "  ```"]

    if changes_section:
        out += ["", "## Since last save" if status else "## Work tree", *changes_section]

    unrecorded_heading = UNRECORDED_HEADING_READ_ONLY if read_only else UNRECORDED_HEADING
    if cut_commands:
        out += ["", unrecorded_heading, *cut_commands]

    recent = [_session_line(r) for r in previous[:RECENT_SESSIONS]]
    if recent:
        out += ["", "## Recent sessions (`shiftnote review` for details)", *recent]

    out += ["", "## Handoff (HANDOFF.md)"]
    if not (root / HANDOFF_PATH).is_file():
        out.append("(no HANDOFF.md)")
    elif not sections:
        out.append(handoff.clip(handoff.strip_comments(text), SECTION_MAX_LINES) or "(empty)")
    else:
        for key, title, keep in HANDOFF_VIEW:
            items = handoff.entries(sections.get(key, ""))
            body = sections.get(key, "")
            if not items:
                out += [f"### {title}", handoff.clip(body, SECTION_MAX_LINES) if body else "(none)"]
                continue
            shown = items[-keep:] if keep else items
            note = f" (latest {len(shown)} of {len(items)})" if len(shown) < len(items) else ""
            out.append(f"### {title}{note}")
            for entry in shown:
                out.append(entry)
                out += _entry_meta(entry, key, authors, lookup)

    out += ["", "## Protocol", *[f"- {line}" for line in (READ_ONLY_PROTOCOL if read_only else PROTOCOL)]]
    full = "\n".join(out) + "\n"
    if limit is None or size(full) <= limit:
        return full

    progress = recent[:1] + (["\n".join(changes_section)] if changes_section else []) + recent[1:]
    parts = [
        Section("## Needs attention", [Item(f"- {item}") for item in attention], 16),
        Section(_goals_heading(goal_diff), _goal_items(goals or ""), 14,
                empty="(no GOALS.md)" if goals is None else "(nothing written in GOALS.md yet)"),
        Section("## Latest progress", [Item(line) for line in progress], 10, empty="(no earlier session recorded)"),
    ]  # fmt: skip
    if cut_commands:
        newest_first = range(len(cut_commands) - 1, -1, -1)
        parts.append(Section(unrecorded_heading, [Item(line) for line in cut_commands], 6, newest_first))
    if sections:
        titles = {key: title for key, title, _ in HANDOFF_VIEW}
        for key, weight in CONDENSED_VIEW:
            body = sections.get(key, "")
            items = [Item(e, _short_meta(e, key, authors, lookup)) for e in handoff.entries(body)]
            rank = _rank(key, items)
            parts.append(Section(f"## {titles[key]}", items or ([Item(body)] if body else []), weight, rank))
    else:
        body = handoff.strip_comments(text)
        empty = "(empty)" if (root / HANDOFF_PATH).is_file() else "(no HANDOFF.md)"
        parts.append(Section("## Handoff (HANDOFF.md)", [Item(body)] if body else [], 60, empty=empty))
    alarming_first = sorted(range(len(rows)), key=lambda i: not rows[i].alarming)
    parts.append(Section(checks_heading, [_check_item(row, code_changed) for row in rows], 9, alarming_first,
                         empty="(no checks defined in .shiftnote/config.toml)"))  # fmt: skip
    head = "\n".join([*_condensed_notice(root, size(full), limit, text, goals, read_only=read_only), *intro])
    protocol = READ_ONLY_PROTOCOL if read_only else SHORT_PROTOCOL
    foot = "\n".join(["## Protocol", *[f"- {line}" for line in protocol]])
    return condense(head, parts, foot, target=min(TARGET, limit))


def _condensed_notice(
    root: Path, length: int, limit: int, text: str, goals: str | None, *, read_only: bool
) -> list[str]:
    """What a condensed brief says first: that it is not the whole record, and where the whole record is."""

    def measure(content: str) -> str:
        return f"{len(content.splitlines()):,} lines, {len(content):,} characters"

    lines = [
        "# shiftnote brief (condensed)",
        "",
        f"IMPORTANT: this is only a summary. The full brief is {length:,} characters, over this agent's "
        f"{limit:,}-character limit for hook output. Before you start work you MUST read the complete record "
        "yourself, to the end, in parts if your tools return only part of a file. Do not rely on this summary alone.",
    ]
    if (root / HANDOFF_PATH).is_file():
        lines.append(f"- Handoff, every entry in full: {root / HANDOFF_PATH} ({measure(text)})")
    if goals is not None:
        lines.append(f"- Goals: {root / GOALS_PATH} ({measure(goals)})")
    lines.append(f"- Saved check results and past sessions, in the project folder: {STATUS_PATH}, {SESSIONS_DIR}/")
    if read_only:
        lines.append("- This session is read-only: read these files directly.")
    else:
        lines.append("- Full brief, with authors and evidence: run `shiftnote brief --no-run` in the project folder.")
    return [*lines, ""]


def _goal_items(goals: str) -> list[Item]:
    """GOALS.md by heading, so that every part of the goals keeps some space. A heading can be a goal by itself, but
    the template's own headings with nothing added are not: then there are no goals yet."""
    blocks: list[list[str]] = [[]]
    for line in handoff.strip_comments(goals).splitlines():
        if line.startswith("#"):
            blocks.append([])
        if line.strip():
            blocks[-1].append(line)
    if all(line.strip() in _TEMPLATE_HEADINGS for b in blocks for line in b):
        return []
    return [Item("\n".join(b)) for b in blocks if b]


def _rank(key: str, items: list[Item]) -> list[int]:
    """Entry indexes, most important first. New entries go at the end of a section, so the latest come first."""
    latest = list(range(len(items) - 1, -1, -1))
    if key == "decisions":
        rest = latest[1:]
        return latest[:1] + sorted(rest, key=lambda i: not _BY_A_PERSON.search(items[i].text))
    if key in ("blockers", "next"):
        # Lists of open work: the first may be the most urgent and the last the most recent. Take from both ends.
        both = [i for pair in zip(range(len(items)), latest, strict=True) for i in pair]
        return list(dict.fromkeys(both))
    return latest


def _short_meta(entry: str, key: str, authors: dict, lookup) -> str:
    """Who wrote an entry and what backs it, in one line. Evidence IDs survive when the entry is shortened."""
    parts = []
    record = authors.get(handoff.normalize(entry))
    if record:
        parts.append(f"{record.get('agent') or 'unknown'}, {str(record.get('started_at', ''))[:10]}")
    ids = handoff.cited(entry)
    for eid in ids[:META_IDS]:
        rec, saved = lookup(eid)
        if rec is None:
            parts.append(f"{eid}: MISSING")
        else:
            code = "?" if rec.get("exit_code") is None else rec["exit_code"]
            parts.append(f"{eid}: exit {code}{'' if saved else ', local only'}")
    if len(ids) > META_IDS:
        parts.append(f"+{len(ids) - META_IDS} more evidence ID(s)")
    if key == "dead_ends" and not ids:
        parts.append("no evidence")
    return f"  [{'; '.join(parts)}]" if parts else ""


def _check_item(row: CheckRow, code_changed: bool | None) -> Item:
    said = [line.strip() for line in row.now.output_tail.splitlines() if line.strip()] if row.now else []
    failed = row.now is not None and not row.now.ok
    tail = f"  last output: {shorten(said[-1], 200)}" if failed and said else ""
    return Item(f"- `{row.check.name}`: {row.describe(code_changed)}", tail)


def _entry_meta(entry: str, key: str, authors: dict, lookup) -> list[str]:
    meta = []
    record = authors.get(handoff.normalize(entry))
    if record:
        meta.append(f"  [by {label(record)}, {str(record.get('started_at', ''))[:10]}]")
    ids = handoff.cited(entry)
    for eid in ids:
        rec, saved = lookup(eid)
        if rec is None:
            meta.append(f"  [{eid}: MISSING]")
        else:
            meta.append(f"  [{eid}: {summary(rec)}{'' if saved else ' (local only until the next save)'}]")
    if key == "dead_ends" and not ids:
        meta.append("  [no evidence]")
    return meta


def _goals_heading(diff: GoalDiff | None) -> str:
    if diff is None:
        return "## Goals (GOALS.md)"
    if diff.approved and diff.clean:
        return f"## Goals (GOALS.md, approved {diff.approved_at} by {diff.approved_by})"
    if diff.approved:
        return "## Goals (GOALS.md, CHANGED since the last approval)"
    return "## Goals (GOALS.md, not yet approved)"
