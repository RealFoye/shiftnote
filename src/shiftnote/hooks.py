"""Agent hooks: brief at session start, record shell commands, guard shiftnote's records, ask for a
handoff before the agent stops.

Hooks read the agent's JSON payload on stdin and answer on stdout in that agent's format (see agents.py).
They never fail the agent's session: errors go to stderr and the hook exits 0.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import gitutil
from .agents import ADAPTERS, HookInput, model_from_transcript
from .brief import build_brief
from .config import GOALS_PATH, HANDOFF_PATH, LOCAL_DIR, STATE_DIR, Config, is_initialized, load_config
from .evidence import local_commands, promote_cited, record_command
from .goals import checks_trusted, diff_goals, is_goal_path
from .handoff import cited, read
from .record import WorkState, base_ref, capture, changed_since, load_status, needs_save, save, work_changes
from .session import SESSION_ENV, Identity, add_model, current_session, observe, save_state, start_session, write_record

ALLOW_GOAL_EDITS_ENV = "SHIFTNOTE_ALLOW_GOAL_EDITS"
LIST_COMMANDS = 15


def guard(root: Path, cfg: Config, inp: HookInput) -> str | None:
    """Reason to refuse an edit, or None to let it through."""
    if inp.tool_kind != "edit" or os.environ.get(ALLOW_GOAL_EDITS_ENV) == "1":
        return None
    for raw in inp.paths:
        path = Path(raw)
        if not path.is_absolute():
            path = (inp.cwd or root) / path
        try:
            rel = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            continue  # outside this repository
        if rel == STATE_DIR or rel.startswith(STATE_DIR + "/"):
            return (
                f"shiftnote: {rel} is part of shiftnote's record (evidence, sessions, saved check results). The "
                "shiftnote command writes it, never a person or agent by hand. Record your work in HANDOFF.md, "
                "back claims with `shiftnote run -- <command>`, and run `shiftnote save`."
            )
        if cfg.lock_goals and is_goal_path(rel, cfg) and path.exists():
            what = "GOALS.md" if rel == GOALS_PATH else f"{rel} is a protected file and"
            return (
                f"shiftnote: {what} is part of the human-owned goal layer. Don't edit it. If it looks wrong or "
                f'impossible, add a proposal under "Goal change proposals" in {HANDOFF_PATH} with your reason, '
                "and tell the user. Never weaken a test or check to make it pass. A human applies goal changes "
                "and runs `shiftnote approve`."
            )
    return None


def pending_work(root: Path, cfg: Config, cur: dict, state: WorkState) -> list[str] | None:
    """Work since the last save (or the session start) that the policy counts. None if it can't be told."""
    status = load_status(root)
    baseline = status or {"commit": cur.get("head"), "tree": cur.get("tree")}
    if cfg.require_update == "on-commit":
        base_commit = baseline.get("commit")
        if not state.head:
            return []
        if base_commit is None:
            return work_changes(root, gitutil.empty_tree(root), state.head)
        if not gitutil.has_object(root, base_commit):
            return None
        if gitutil.count_commits(root, base_commit, state.head) == 0:
            return []
        return work_changes(root, base_ref(root, baseline) or base_commit, state.head)
    return changed_since(root, baseline, state)


def stop_message(root: Path, cur: dict, why: str, *, optional: bool) -> str:
    lines = [
        f"shiftnote: before you stop, update {HANDOFF_PATH} so the next agent, or a human reviewer, can pick "
        f"this up. {why}",
        "",
        "Add entries, citing commits and evidence IDs:",
        "- Decisions: what was decided, by whom (the user or you), and why. Include what the user agreed to or "
        "decided in this conversation.",
        "- Rejected: options that were ruled out, by whom, and why, including anything the user turned down.",
        "- Dead ends: what was tried and didn't work, and why. Cite the evidence that showed it, e.g. [ev-1a2b3c].",
        "- Findings: research results, and documents or files produced outside the repo (paths or links).",
        "- Blockers and Next steps.",
        "Don't write that things are done or that tests pass: shiftnote records check results itself.",
        "If nothing new is worth recording, just stop again." if optional else "Then stop again.",
    ]
    already = set(cited(read(root)))
    recent = [c for c in local_commands(root, cur["key"]) if c.get("id") not in already][-LIST_COMMANDS:]
    if recent:
        lines += ["", "Commands recorded in this session (cite the ones that back an entry):"]
        for c in recent:
            code = "?" if c.get("exit_code") is None else c["exit_code"]
            first, *rest = (c.get("command") or "").strip().splitlines() or [""]
            lines.append(f"- {c['id']}  exit {code}  {first[:120]}" + (" ..." if rest or len(first) > 120 else ""))
    return "\n".join(lines)


def stop(root: Path, cfg: Config, inp: HookInput, cur: dict) -> str | None:
    """Returns a message that makes the agent continue, or None after saving the record."""
    changed_handoff = observe(root, cur)
    if cfg.lock_goals and not checks_trusted(cfg, diff_goals(root, cfg)):
        save_state(root, cur)
        write_record(root, cur)  # don't run unapproved check commands unattended; the next brief reports it
        return None

    state = capture(root)
    # Always consume the flag, including when this Stop was the first to notice the edit.
    touched = cur.pop("handoff_changed_this_turn", False) or changed_handoff
    cur["turns_since_handoff"] = 0 if touched else cur.get("turns_since_handoff", 0) + 1

    why, optional = None, False
    if cfg.require_update != "never":
        changes = pending_work(root, cfg, cur, state)
        if changes and not cur.get("handoff_changes_since_save"):
            what = "Work was committed" if cfg.require_update == "on-commit" else "Work changed"
            why = (
                f"{what} since the last save ({len(changes)} file(s)) and this session has not updated {HANDOFF_PATH}."
            )
    if why is None and cfg.remind_after_turns and cur["turns_since_handoff"] >= cfg.remind_after_turns:
        why = f"{HANDOFF_PATH} has not been updated in the last {cur['turns_since_handoff']} turns."
        optional = True

    if why and not inp.stop_active and inp.may_continue:
        cur["turns_since_handoff"] = 0
        save_state(root, cur)
        return stop_message(root, cur, why, optional=optional)

    promote_cited(root)
    status = save(root, cfg, session=cur["key"])[0] if needs_save(root, cfg, state) else None
    if status is not None:
        cur["handoff_changes_since_save"] = 0
    save_state(root, cur)
    write_record(root, cur, status=status)
    return None


def _keep_payload(root: Path, agent: str, event: str, payload: dict) -> None:
    """Keep the latest raw payload per agent and event (machine-local), to check adapters against reality."""
    try:
        path = root / LOCAL_DIR / "payloads" / f"{agent}-{event}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2)[:200_000], encoding="utf-8")
    except OSError:
        pass


def handle(agent: str, event: str, payload: dict) -> dict | None:
    adapter = ADAPTERS[agent]
    inp = adapter.parse(event, payload)
    try:
        root = gitutil.find_root(inp.cwd or Path.cwd())
    except OSError:
        return adapter.nothing()
    if root is None or not is_initialized(root):
        return adapter.nothing()
    _keep_payload(root, agent, event, payload)
    cfg = load_config(root)
    ident = Identity(inp.agent, inp.session_id, inp.model)

    if event == "pre-tool-use":
        reason = guard(root, cfg, inp)
        return adapter.deny(reason) if reason else adapter.nothing()

    cur = start_session(root, ident) if event == "session-start" else current_session(root, ident)
    if not cur.get("models") and inp.transcript_path and agent == "claude-code":
        add_model(cur, model_from_transcript(inp.transcript_path))  # Claude Code rarely sends the model

    if event == "session-start":
        _export_session(cur)
        save_state(root, cur)
        return adapter.context(build_brief(root, cfg, session=cur))
    if event in ("post-tool-use", "post-tool-use-failure"):
        observe(root, cur)
        if inp.tool_kind == "shell" and inp.command:
            record_command(root, cur, command=inp.command, exit_code=inp.exit_code, output=inp.output,
                           source=f"hook:{agent}", model=inp.model, cwd=inp.cwd or Path.cwd())  # fmt: skip
        save_state(root, cur)
        return adapter.nothing()
    if event == "stop":
        message = stop(root, cfg, inp, cur)
        return adapter.block_stop(message) if message else adapter.nothing()
    return adapter.nothing()


def _export_session(cur: dict) -> None:
    """Claude Code sources $CLAUDE_ENV_FILE into its shell, so `shiftnote run` there knows its session."""
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return
    try:
        with open(env_file, "a", encoding="utf-8") as fh:
            fh.write(f"export {SESSION_ENV}={cur['key']}\n")
    except OSError:
        pass


def run_hook(agent: str, event: str, stdin_text: str) -> str | None:
    """Handle one hook call. Returns the JSON to print, if any."""
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    out = handle(agent, event, payload)
    return json.dumps(out, ensure_ascii=False) if out is not None else None


def main(agent: str, event: str) -> int:
    stdin_text = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
    try:
        out = run_hook(agent, event, stdin_text)
    except Exception as exc:  # a broken hook must never break the agent's session
        print(f"shiftnote hook {agent} {event}: {exc}", file=sys.stderr)
        fallback = ADAPTERS[agent].nothing() if agent in ADAPTERS else None
        out = json.dumps(fallback) if fallback is not None else None
    if out:
        print(out)
    return 0
