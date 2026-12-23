"""Agent hooks: brief at session start, record shell commands, guard shiftnote's records, ask for a
handoff before the agent stops.

Hooks read the agent's JSON payload on stdin and answer on stdout in that agent's format (see agents.py).
They never fail the agent's session: errors go to stderr and the hook exits 0.

Hooks come in two scopes. Project hooks (``shiftnote install <agent>``) live in the project and act on it.
Global hooks (``shiftnote install --global``) live in the agent's user settings and act on any project inside
the folders named in the user's config (see user.py), set up a record in new projects there, and follow a
session opened in a folder above its project. When both fire for the same event, whichever claims it first
handles it and the other does nothing, so nothing is recorded twice.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from . import gitutil
from .agents import ADAPTERS, Adapter, HookInput, model_from_transcript
from .brief import build_brief
from .config import GOALS_PATH, HANDOFF_PATH, STATE_DIR, Config, is_initialized, load_config
from .evidence import is_trivial, local_commands, promote_cited, record_command
from .goals import checks_trusted_for_repo, is_goal_path
from .handoff import cited, read
from .install import global_file_info
from .record import WorkState, base_ref, capture, changed_since, load_status, needs_save, save, work_changes
from .scaffold import init
from .session import SESSION_ENV, Identity, add_model, current_session, observe, save_state, start_session, write_record
from .user import (
    SCOPE_ENV,
    UserConfig,
    in_scope,
    load_user_config,
    local_dir,
    prune_session_index,
    record_receipt,
    remember_root,
    repo_state_dir,
    session_roots,
)
from .util import LockError, ensure_utf8_stdio, is_interactive_tty, native_path, now_iso, sha256

ALLOW_GOAL_EDITS_ENV = "SHIFTNOTE_ALLOW_GOAL_EDITS"
READ_ONLY_ENV = "SHIFTNOTE_READ_ONLY"
LIST_COMMANDS = 15
CLAIM_SECONDS = 30  # the same event from the other scope arrives within this window
CLAIM_KEEP_SECONDS = 3600


def guard(root: Path, cfg: Config, inp: HookInput) -> str | None:
    """Reason to refuse an edit, or None to let it through."""
    if inp.tool_kind != "edit" or os.environ.get(ALLOW_GOAL_EDITS_ENV) == "1":
        return None
    for raw in inp.paths:
        path = native_path(raw)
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


def _is_read_only(inp: HookInput) -> bool:
    return inp.read_only or os.environ.get(READ_ONLY_ENV) == "1"


def stop(root: Path, cfg: Config, inp: HookInput, cur: dict) -> str | None:
    """Returns a message that makes the agent continue, or None after saving the record."""
    if _is_read_only(inp):
        return None
    changed_handoff = observe(root, cur)
    trusted, _ = checks_trusted_for_repo(root, cfg)
    if not trusted:
        promote_cited(root)
        save_state(root, cur)
        try:
            write_record(root, cur)  # don't run unapproved check commands unattended; the next brief reports it
        except LockError as exc:
            print(f"shiftnote: WARNING: could not save session record ({exc})", file=sys.stderr)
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

    cur["tree_seen"] = state.tree
    if why and not inp.stop_active and inp.may_continue:
        cur["turns_since_handoff"] = 0
        save_state(root, cur)
        return stop_message(root, cur, why, optional=optional)

    promote_cited(root)
    status = None
    save_failed = False
    if needs_save(root, cfg, state):
        try:
            status = save(root, cfg, session=cur["key"])[0]
        except LockError as exc:
            save_failed = True
            print(f"shiftnote: WARNING: save did not complete ({exc})", file=sys.stderr)
    if status is not None:
        cur["handoff_changes_since_save"] = 0
    cur["stopped_at"] = now_iso()
    cur.pop("interrupted", None)  # finished a turn normally after all
    save_state(root, cur)
    if not save_failed:
        try:
            write_record(root, cur, status=status)
        except LockError as exc:
            print(f"shiftnote: WARNING: could not save session record ({exc})", file=sys.stderr)
    return None


def interrupted(root: Path, inp: HookInput, cur: dict) -> None:
    """The turn ended on an error, such as a usage limit: the agent can't write its handoff any more.

    Record that, so the next session's brief says the last steps may be missing from HANDOFF.md and lists
    the commands this session ran after its last handoff update. No checks: nobody waits for them now.
    """
    observe(root, cur)
    cur["tree_seen"] = capture(root).tree
    cur["interrupted"] = {"at": now_iso(), "reason": inp.error or "unknown"}
    promote_cited(root)
    save_state(root, cur)
    try:
        write_record(root, cur)
    except LockError as exc:
        print(f"shiftnote: WARNING: could not save interrupted session record ({exc})", file=sys.stderr)


def _keep_payload(root: Path, agent: str, event: str, payload: dict, *, private_only: bool = False) -> None:
    """Keep the latest raw payload per agent and event (machine-local), to check adapters against reality."""
    try:
        base = repo_state_dir(root) if private_only else local_dir(root)
        path = base / "payloads" / f"{agent}-{event}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2)[:200_000], encoding="utf-8")
    except OSError:
        pass


def _claim_path(root: Path, agent: str, event: str, payload: dict, *, private_only: bool = False) -> Path:
    key = sha256(json.dumps([agent, event, payload], sort_keys=True, ensure_ascii=False).encode())[-32:]
    base = repo_state_dir(root) if private_only else local_dir(root)
    return base / "events" / key


def _claim(root: Path, agent: str, event: str, payload: dict, scope: str, *, private_only: bool = False) -> bool:
    """False if the other scope's hook already handled this very event (same agent, event and payload).

    A project and a global hook both receive the identical payload, at the same moment. A repeat from the
    same scope is a new event that happens to look the same (e.g. two identical stops), so it goes through.
    """
    path = _claim_path(root, agent, event, payload, private_only=private_only)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        try:
            fresh = time.time() - path.stat().st_mtime < CLAIM_SECONDS
            holder = path.read_text(encoding="utf-8")
        except OSError:
            return True
        if fresh and holder != scope:  # an empty file: the other hook is writing its name right now
            return False
        path.write_text(scope, encoding="utf-8")
        return True
    except OSError:
        return True  # can't keep a marker here: handle it rather than lose it
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(scope)
    return True


def _touch_claim(root: Path, agent: str, event: str, payload: dict, *, private_only: bool = False) -> None:
    """Refresh claim mtime on completion so sequential hooks after slow checks still deduplicate."""
    try:
        path = _claim_path(root, agent, event, payload, private_only=private_only)
        if path.is_file():
            os.utime(path, None)
    except OSError:
        pass


def _prune_claims(root: Path) -> None:
    directory = local_dir(root) / "events"
    if not directory.is_dir():
        return
    cutoff = time.time() - CLAIM_KEEP_SECONDS
    for path in directory.iterdir():
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def _receipt_meta(agent: str, scope: str) -> tuple[str | None, str | None]:
    if scope != "global":
        return "project", None
    info = global_file_info().get(agent)
    if not info:
        return None, None
    path = info["path"]
    assert isinstance(path, Path)
    return str(info["source"]), sha256(str(path.resolve()).encode())[-12:]


def _skip_reason(root: Path, inp: HookInput, cur: dict) -> str | None:
    """Why the brief need not re-run the checks, or None to run them.

    A session that was compacted, or that resumes with the code just as it left it, is the same agent
    carrying on: there is no handoff to verify. A new session, another agent included, always verifies.
    """
    if inp.source == "compact":
        return "this session was compacted and carries on, so there is no handoff to verify"
    if inp.source == "resume" and cur.get("tree_seen") and cur["tree_seen"] == capture(root).tree:
        return "this session is resuming and the code is as it left it"
    return None


def _act(adapter: Adapter, inp: HookInput, payload: dict, root: Path, *, scope: str,
         created: list[str] | None = None, note: str | None = None) -> dict | None:  # fmt: skip
    """Handle one event for one initialised project."""
    agent, event = inp.agent, inp.event
    read_only = _is_read_only(inp)
    if event != "pre-tool-use" and not _claim(root, agent, event, payload, scope, private_only=read_only):
        return adapter.nothing()
    try:
        _keep_payload(root, agent, event, payload, private_only=read_only)
        cfg_source, cfg_hash = _receipt_meta(agent, scope)
        record_receipt(root, agent, event, scope=scope, config_source=cfg_source, config_hash=cfg_hash)
        cfg = load_config(root)
        if event == "pre-tool-use":
            reason = guard(root, cfg, inp)
            return adapter.deny(reason) if reason else adapter.nothing()

        if read_only:
            # Read-only session: never write worktree, .git objects, seen.json, or project-local logs.
            if event == "session-start":
                ephemeral = {
                    "agent": inp.agent,
                    "session_id": inp.session_id,
                    "models": [inp.model] if inp.model else [],
                }
                if not ephemeral["models"] and inp.transcript_path and agent == "claude-code":
                    add_model(ephemeral, model_from_transcript(inp.transcript_path))
                text = build_brief(
                    root,
                    cfg,
                    run=False,
                    read_only=True,
                    session=ephemeral,
                    skipped="this session is read-only",
                    note=note,
                    limit=adapter.context_limit,
                )
                return adapter.context(text)
            return adapter.nothing()

        ident = Identity(inp.agent, inp.session_id, inp.model)
        cur = start_session(root, ident) if event == "session-start" else current_session(root, ident)
        if not cur.get("models") and inp.transcript_path and agent == "claude-code":
            add_model(cur, model_from_transcript(inp.transcript_path))  # Claude Code rarely sends the model

        if event == "session-start":
            _prune_claims(root)
            _export_session(cur)
            skip = _skip_reason(root, inp, cur)
            text = build_brief(root, cfg, run=skip is None, session=cur, skipped=skip, created=created, note=note,
                               limit=adapter.context_limit)  # fmt: skip
            cur["tree_seen"] = capture(root).tree  # what this session saw when it (re)started
            save_state(root, cur)
            return adapter.context(text)
        if event in ("post-tool-use", "post-tool-use-failure"):
            observe(root, cur)
            if inp.tool_kind == "shell" and inp.command:
                workdir = inp.cwd or Path.cwd()
                inside = workdir.resolve().is_relative_to(root.resolve())
                record_command(root, cur, command=inp.command, exit_code=inp.exit_code, output=inp.output,
                               source=f"hook:{agent}", model=inp.model, cwd=workdir if inside else None)  # fmt: skip
            save_state(root, cur)
            return adapter.nothing()
        if event == "stop-failure" or (event == "stop" and inp.error):
            interrupted(root, inp, cur)
            return adapter.nothing()
        if event == "stop":
            message = stop(root, cfg, inp, cur)
            return adapter.block_stop(message) if message else adapter.nothing()
        return adapter.nothing()
    finally:
        if event != "pre-tool-use":
            _touch_claim(root, agent, event, payload, private_only=read_only)


def _set_up(root: Path, user: UserConfig) -> list[str]:
    """Give a project in the user's folders its record, the first time an agent works there."""
    return init(root, user.lang, auto=True)


def _projects_below(folder: Path, user: UserConfig) -> list[Path]:
    """Projects with a record directly inside a folder that is not itself a project."""
    try:
        children = sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []
    return [p for p in children if (p / ".git").exists() and is_initialized(p) and in_scope(p, user)]


_CD = re.compile(
    r"""^\s*(?:cd|chdir|sl|set-location)(?:\s+(?:/d|-(?:literal)?path))?\s+('[^']*'|"[^"]*"|[^\s;&]+)\s*(?:&&|;)""",
    re.I,
)


def _command_dir(command: str, where: Path) -> Path | None:
    """The folder a shell command works in, when it starts with `cd <dir> &&`, or a cmd or PowerShell equivalent."""
    match = _CD.match(command)
    if not match:
        return None
    raw = match.group(1)
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1]
    if not raw:
        return None
    target = native_path(os.path.expanduser(raw))
    return target if target.is_absolute() else where / target


def _root_of(path: Path) -> Path | None:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if probe.is_file():
        probe = probe.parent
    try:
        return gitutil.find_root(probe)
    except OSError:
        return None


def _above(adapter: Adapter, inp: HookInput, payload: dict, where: Path, user: UserConfig) -> dict | None:
    """A global hook in a folder that is not a project, such as one holding several projects.

    The session gets the brief of the single project below it. Its edits and commands are credited to the
    project they touch, and its stop is handled in every project it worked in.
    """
    agent, event, sid = inp.agent, inp.event, inp.session_id
    projects = _projects_below(where, user)
    if event == "session-start":
        prune_session_index()
        if len(projects) == 1:
            remember_root(agent, sid, projects[0])
            records = "." if _is_read_only(inp) else "; shiftnote records the work you do there."
            note = (f"This session runs in {where}, a folder above the project. This brief is for "
                    f"{projects[0].name}/{records}")  # fmt: skip
            return _act(adapter, inp, payload, projects[0], scope="global", note=note)
        if projects:
            names = ", ".join(f"{p.name}/" for p in projects)
            if _is_read_only(inp):
                advice = (f"This session is read-only: before you look into one, read its {HANDOFF_PATH} and "
                          f"{GOALS_PATH} directly, and don't change anything there.")  # fmt: skip
            else:
                advice = ("Before you work in one, run `shiftnote brief` there and read it. "
                          "shiftnote records your work in the project it touches.")  # fmt: skip
            return adapter.context(
                f"# shiftnote\n\nThis session runs in {where}, which holds several projects with a handoff "
                f"record: {names}. {advice}\n"
            )
        return adapter.nothing()

    if event in ("stop", "stop-failure"):
        answer = adapter.nothing()
        for root in session_roots(agent, sid):
            if root.is_dir() and is_initialized(root) and in_scope(root, user):
                result = _act(adapter, inp, payload, root, scope="global")
                if result and result != adapter.nothing() and answer == adapter.nothing():
                    answer = result  # ask once; the other projects get their turn at the next stop
        return answer

    # A tool call: find the project it touches.
    targets: list[Path] = []
    workdir = None
    if inp.tool_kind == "edit":
        targets = [where / native_path(p) for p in inp.paths]
    elif inp.tool_kind == "shell" and inp.command and not is_trivial(inp.command):
        workdir = _command_dir(inp.command, where)
        if workdir is not None:
            targets = [workdir]
        elif len(projects) == 1:
            targets = [projects[0]]  # ran in a work directory the hook can't see; the only project here
    # Only projects that have a record: a new one gets its record when a session starts in it.
    roots = {r for t in targets if (r := _root_of(t)) is not None and is_initialized(r) and in_scope(r, user)}
    answer = adapter.nothing()
    for root in sorted(roots):
        if event != "pre-tool-use":
            remember_root(agent, sid, root)
        if inp.tool_kind == "shell":
            inp.cwd = workdir  # None when unknown: the command is recorded without a work directory
        result = _act(adapter, inp, payload, root, scope="global")
        if result and result != adapter.nothing():
            answer = result
    return answer


def handle(agent: str, event: str, payload: dict, *, scope: str = "project") -> dict | None:
    adapter = ADAPTERS[agent]
    inp = adapter.parse(event, payload)
    where = inp.cwd or Path.cwd()
    user = None
    if scope == "global":
        user = load_user_config()
        if user is None or user.problems or not in_scope(where, user):
            return adapter.nothing()  # outside the user's folders: global hooks stay out of it
    try:
        root = gitutil.find_root(where)
    except OSError:
        return adapter.nothing()
    if root is None:
        return _above(adapter, inp, payload, where, user) if user is not None else adapter.nothing()
    if user is not None and not in_scope(root, user):
        return adapter.nothing()
    created = None
    if not is_initialized(root):
        # A global hook gives a project in the user's folders its record when a session starts there.
        if user is None or not user.create or event != "session-start" or _is_read_only(inp):
            return adapter.nothing()
        created = _set_up(root, user)
    return _act(adapter, inp, payload, root, scope=scope, created=created)


def _export_session(cur: dict) -> None:
    """Claude Code sources $CLAUDE_ENV_FILE into its shell, so `shiftnote run` there knows its session."""
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return
    try:
        with open(env_file, "a", encoding="utf-8", newline="\n") as fh:  # a \r would end up in the value
            fh.write(f"export {SESSION_ENV}={cur['key']}\n")
    except OSError:
        pass


def run_hook(agent: str, event: str, stdin_text: str, *, scope: str = "project") -> str | None:
    """Handle one hook call. Returns the JSON to print, if any."""
    try:
        stdin_text = stdin_text.lstrip("\ufeff")  # PowerShell can add a byte order mark
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    out = handle(agent, event, payload, scope=scope)
    return json.dumps(out, ensure_ascii=False) if out is not None else None


def main(agent: str, event: str, *, scope: str | None = None) -> int:
    ensure_utf8_stdio()
    stdin_text = "" if sys.stdin is None or is_interactive_tty(sys.stdin) else sys.stdin.read()
    resolved_scope = scope or ("global" if os.environ.get(SCOPE_ENV) == "global" else "project")
    try:
        out = run_hook(agent, event, stdin_text, scope=resolved_scope)
    except Exception as exc:  # a broken hook must never break the agent's session
        print(f"shiftnote hook {agent} {event}: {exc}", file=sys.stderr)
        fallback = ADAPTERS[agent].nothing() if agent in ADAPTERS else None
        out = json.dumps(fallback) if fallback is not None else None
    if out:
        print(out)
    return 0
