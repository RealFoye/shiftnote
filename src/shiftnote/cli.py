"""Command line interface."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import __version__, gitutil, hooks
from .agents import ADAPTERS, EVENTS
from .brief import build_brief
from .checks import run_checks
from .config import APPROVALS_LOG, APPROVED_PATH, ConfigError, is_initialized, load_config
from .doctor import diagnose, render
from .evidence import load_evidence, promote_cited, run_and_record, summary
from .goals import GoalDiff, approve, diff_goals, load_approved
from .install import (
    INSTALLERS,
    install_git_hook,
    install_global,
    preview_global,
    preview_uninstall_global,
    uninstall_global,
)
from .record import WorkState, changed_since, needs_save, save
from .review import build_review
from .scaffold import init
from .session import Identity, current_session, identity_from_env, observe, save_state, write_record
from .user import STORAGE_MODES, trust_config
from .util import LockError, ensure_utf8_stdio, is_interactive_tty

NOT_A_TTY = (
    "shiftnote approve must be run by a human in an interactive terminal.\n"
    'Agents: propose goal changes under "Goal change proposals" in HANDOFF.md instead.'
)


def _who(p: argparse.ArgumentParser) -> None:
    p.add_argument("--agent", help="who is running this, for agents without shiftnote hooks (e.g. cursor)")
    p.add_argument("--model", help="the model in use (e.g. gpt-5.2)")


def _positive_count(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("expected a positive session count")
    return count


def _review_date(value: str) -> str:
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a valid calendar date (YYYY-MM-DD)")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shiftnote",
        description="A handoff record that lives in the repo: evidence-backed, attributed to the agent and model "
        "that wrote it, and verified by the next agent before it is trusted.",
    )
    parser.add_argument("--version", action="version", version=f"shiftnote {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("init", help="create GOALS.md, HANDOFF.md, .shiftnote/config.toml and the AGENTS.md block")
    p.add_argument("--lang", choices=["en", "zh"], default="en", help="language of the templates (default: en)")

    p = sub.add_parser("brief", help="start a session: verify the record and print what the agent needs to know")
    p.add_argument("--no-run", action="store_true", help="don't re-run checks")
    p.add_argument("--expect-revision", type=_positive_count, metavar="N",
                   help="warn if status.json has not reached save revision N after bounded retries")  # fmt: skip
    p.add_argument("--expect-marker", metavar="TEXT",
                   help="warn if TEXT is not yet visible in HANDOFF.md after bounded retries")  # fmt: skip
    _who(p)

    p = sub.add_parser("run", help="run a command and record its result as evidence")
    p.add_argument("cmd", nargs=argparse.REMAINDER, help="the command (after --), or one quoted shell string")
    _who(p)

    p = sub.add_parser("rerun", help="re-run the command behind an evidence ID and compare the result")
    p.add_argument("id", help="evidence ID, e.g. ev-3f2a9c")
    _who(p)

    p = sub.add_parser("save", help="record check results, cited evidence and this session's attribution")
    p.add_argument(
        "--if-needed", action="store_true", help="skip the checks unless work was committed since the last save"
    )
    _who(p)

    p = sub.add_parser("review", help="who did what, session by session, for a human reviewer")
    p.add_argument("--agent", help="only sessions matching this agent name exactly (e.g. codex)")
    p.add_argument("--model", help="only sessions matching this model name exactly (e.g. gpt-5.2)")
    p.add_argument("--env", help="only sessions matching this runtime OS or label (e.g. linux, or 'unknown')")
    p.add_argument("--last", type=_positive_count, metavar="N", help="only the latest N sessions (N > 0)")
    p.add_argument("--since", type=_review_date, metavar="YYYY-MM-DD", help="sessions started on or after this date")

    p = sub.add_parser("doctor", help="check the setup and whether each agent's hooks actually fire (outside a "
                       "project: the global hooks only)")  # fmt: skip
    p.add_argument("--agent", choices=sorted(ADAPTERS), help="check only this agent (default: all three)")

    p = sub.add_parser("approve", help="(humans only) approve the current goal layer")
    p.add_argument("-m", "--message", help="why the goals changed")

    p = sub.add_parser("check", help="verify the goal layer and run every check; non-zero exit on problems")
    p.add_argument("--goals-only", action="store_true", help="only verify the goal layer")
    p.add_argument("--staged", action="store_true", help="verify the staged goal layer (implies --goals-only)")

    p = sub.add_parser(
        "install",
        help="install hooks for an agent in this project, the git pre-commit hook, or (--global) hooks for every "
        "project in your folders",
    )
    p.add_argument("target", nargs="?", choices=[*INSTALLERS, "git-hook"],
                   help="with --global: only this agent (default: all three)")  # fmt: skip
    p.add_argument("--local", action="store_true",
                   help="call this Python interpreter instead of `shiftnote` on PATH (claude-code: and write "
                        ".claude/settings.local.json)")  # fmt: skip
    p.add_argument("--global", dest="global_", action="store_true",
                   help="install once in each agent's user settings; acts on projects inside --folder")  # fmt: skip
    p.add_argument(
        "--folder",
        action="append",
        default=[],
        metavar="DIR",
        help="with --global: replace watched folders with these (repeatable; default: keep existing)",
    )
    p.add_argument("--add-folder", action="append", default=[], metavar="DIR",
                   help="with --global: add a folder to the existing watched folders (repeatable)")  # fmt: skip
    p.add_argument("--exclude", action="append", default=[], metavar="DIR",
                   help="with --global: leave projects inside this folder alone (repeatable)")  # fmt: skip
    p.add_argument("--lang", choices=["en", "zh"], help="with --global: language of new records' templates")
    p.add_argument("--no-create", action="store_true",
                   help="with --global: don't create records in new projects, only follow existing ones")  # fmt: skip
    p.add_argument("--storage", choices=STORAGE_MODES,
                   help="with --global: where raw hook logs/state live: repo (default) or private")  # fmt: skip
    p.add_argument("--env", dest="env_label", metavar="LABEL",
                   help="with --global: optional environment label to record on new sessions")  # fmt: skip
    p.add_argument("--dry-run", action="store_true",
                   help="with --global: preview what would change without writing any files")  # fmt: skip
    p.add_argument("--remove", action="store_true",
                   help="with --global: remove the global hooks (all agents: also removes shared config)")  # fmt: skip

    p = sub.add_parser("hook", help="entry point for agent hooks (reads the hook payload on stdin)")
    p.add_argument("agent", choices=sorted(ADAPTERS))
    p.add_argument("event", choices=EVENTS)
    p.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="run as a global hook (equivalent to SHIFTNOTE_HOOK_SCOPE=global)",
    )
    return parser


def _print_goal_diff(diff: GoalDiff) -> None:
    for label, paths in (
        ("added", diff.added),
        ("modified", diff.modified),
        ("deleted", diff.deleted),
        ("no longer protected", diff.unprotected),
    ):
        if paths:
            print(f"  {label + ':':<21}{', '.join(paths)}")


def cmd_approve(root: Path, message: str | None) -> int:
    if not is_interactive_tty(sys.stdin):
        print(NOT_A_TTY, file=sys.stderr)
        return 2
    cfg = load_config(root)
    if not cfg.lock_goals:
        print("Note: the goal lock is off ([goals] lock = false), so approvals are recorded but not enforced.")
    diff = diff_goals(root, cfg)
    if diff.approved and diff.unchanged:
        print("Nothing to approve: the goal layer matches the last approval.")
        return 0
    print("Goal-layer changes since the last approval:" if diff.approved else "First approval of the goal layer:")
    _print_goal_diff(diff)
    who = gitutil.identity(root)
    if not message:
        message = input("Why? (recorded in .shiftnote/approvals.jsonl): ").strip()
        if not message:
            print("A reason is required.", file=sys.stderr)
            return 1
    if input(f"Approve as {who}? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Not approved.")
        return 1
    approve(root, cfg, message, by=who)
    print(f"Approved. Commit {APPROVED_PATH} and {APPROVALS_LOG} together with the goal changes.")
    return 0


def cmd_check(root: Path, *, goals_only: bool, staged: bool) -> int:
    cfg = load_config(root)
    problems = 0
    where = "staged goal layer" if staged else "goal layer"
    if not cfg.lock_goals:
        print("shiftnote: the goal lock is off; not checking the goal layer.")
    else:
        diff = diff_goals(root, cfg, staged=staged)
        if diff.unreadable_record:
            print(f"shiftnote: {APPROVED_PATH} is unreadable; ask a human to run `shiftnote approve`.")
            problems += 1
        elif not diff.approved:
            print(f"shiftnote: the {where} has never been approved (run `shiftnote approve` in a terminal).")
        elif diff.lowered:
            print(f"shiftnote: the {where} changed without human approval:")
            for item in diff.lowered:
                print(f"  {item}")
            print("Propose the change in HANDOFF.md, or have a human run `shiftnote approve` and stage its files.")
            problems += 1
        elif diff.added:
            print(f"shiftnote: new goal-layer files not yet approved: {', '.join(diff.added)}")
        else:
            print(f"shiftnote: {where} matches the approval of {diff.approved_at}.")
    if not (goals_only or staged):
        if not cfg.lock_goals and load_approved(root) == (None, False):
            trust_config(root)
        for result in run_checks(root, cfg):
            print(f"  {result.name}: {result.describe()} ({result.duration}s)")
            if not result.ok:
                problems += 1
    return 1 if problems else 0


def _command_string(parts: list[str]) -> str:
    if parts and parts[0] == "--":
        parts = parts[1:]
    if len(parts) == 1:
        return parts[0]  # a single argument is taken as a shell string: shiftnote run "pytest -q | tail"
    return _cmd_exe_join(parts) if os.name == "nt" else shlex.join(parts)


def _cmd_exe_join(parts: list[str]) -> str:
    """Arguments as one cmd.exe line that passes them on unchanged, as ``shlex.join`` does for sh.

    ``list2cmdline`` quotes for the program but not for cmd.exe, which would take the ``>`` in ``print(1>2)`` as a
    redirect. cmd.exe also can't start ``.venv/Scripts/python``: it reads the slashes as options.
    """
    if not parts:
        return ""
    line = subprocess.list2cmdline([parts[0].replace("/", "\\"), *parts[1:]])
    out, quoted = [], False
    for char in line:
        if char == '"':
            quoted = not quoted  # cmd.exe doesn't know \" as an escape, so every quote counts
        out.append("^" + char if char in "&|<>^" and not quoted else char)
    return "".join(out)


def cmd_run(root: Path, parts: list[str], ident: Identity | None) -> int:
    command = _command_string(parts)
    if not command.strip():
        print("shiftnote run: give a command, e.g. `shiftnote run -- pytest -q`", file=sys.stderr)
        return 2
    cur = current_session(root, ident)
    observe(root, cur)
    code, rec = run_and_record(root, cur, command)
    save_state(root, cur)
    print(f"\nshiftnote: recorded evidence {rec['id']} (exit {code}). Cite it in HANDOFF.md as [{rec['id']}].",
          file=sys.stderr)  # fmt: skip
    return code


def _rerun_cwd(root: Path, old: dict) -> Path:
    if "cwd" not in old:
        # Legacy hook records have no cwd. Keep their caller-relative behavior, but don't imply certainty.
        print("shiftnote: no original working directory recorded; using the current directory.", file=sys.stderr)
        return Path.cwd()
    rel = old["cwd"]
    if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
        raise ValueError("invalid recorded working directory; expected a path relative to the repository")
    cwd = (root / rel).resolve()
    if not cwd.is_relative_to(root.resolve()) or not cwd.is_dir():
        raise ValueError(f"recorded working directory is missing or outside the repository: {rel!r}")
    return cwd


def cmd_rerun(root: Path, eid: str, ident: Identity | None) -> int:
    old = load_evidence(root, eid)
    if old is None:
        print(f"shiftnote: no evidence {eid} (only evidence cited in HANDOFF.md and saved is kept).", file=sys.stderr)
        return 2
    command = old.get("command")
    if not isinstance(command, str) or not command.strip() or "[redacted]" in command:
        raise ValueError("original command is missing or redacted; record a fresh run instead")
    cwd = _rerun_cwd(root, old)
    cur = current_session(root, ident)
    observe(root, cur)
    rel = cwd.relative_to(root.resolve()).as_posix()
    print(f"shiftnote: re-running {eid} (cwd: {rel}): {summary(old)}", file=sys.stderr)
    code, new = run_and_record(root, cur, command, cwd=cwd, source="shiftnote rerun", extra={"reruns": eid})
    save_state(root, cur)
    same_result = code == old.get("exit_code")
    # Compare the two inputs, not HEAD alone or files the command itself generated.
    changes = changed_since(root, old, WorkState(head=new["commit"], tree=new["tree"]))
    lines = [
        "",
        f"shiftnote: rerun recorded as {new['id']}.",
        f"  result: exit {code} now vs exit {old.get('exit_code')} then ({'same' if same_result else 'DIFFERENT'})",
    ]
    if changes is None:
        lines.append("  code: unknown (the original snapshot is unavailable here)")
    elif not changes:
        lines.append("  code: the same as when the evidence was recorded")
    else:
        lines.append(f"  code: differs. The original ran on {(old.get('commit') or '')[:7] or 'no commit yet'}"
                     + (" plus uncommitted changes" if old.get("dirty") else "") + ".")  # fmt: skip
    if (changes is None or changes) and old.get("patch"):
        lines.append(
            f"  To inspect the original code, use a separate checkout of {old.get('commit')} and git apply "
            f"with the patch from this checkout: {old['patch']}"
        )
    print("\n".join(lines), file=sys.stderr)
    return 0 if same_result else 1


def cmd_save(root: Path, *, if_needed: bool, ident: Identity | None) -> int:
    if os.environ.get(hooks.READ_ONLY_ENV) == "1":
        print(
            f"shiftnote: not saved: {hooks.READ_ONLY_ENV}=1 makes this session read-only. "
            "No checks were run and nothing was written.",
            file=sys.stderr,
        )
        return 2
    cfg = load_config(root)
    cur = current_session(root, ident)
    observe(root, cur)
    promoted = promote_cited(root)
    status = None
    if not if_needed or needs_save(root, cfg):
        status, results = save(root, cfg, session=cur["key"])
        if not cfg.lock_goals and load_approved(root) == (None, False):
            trust_config(root)
        where = (status["commit"] or "")[:7] or "no commit yet"
        print(f"shiftnote: saved at {where}" + (" (with uncommitted changes)" if status["dirty"] else ""))
        for r in results:
            print(f"  {r.name}: {r.describe()} ({r.duration}s)")
        conflict = status.get("conflict")
        if isinstance(conflict, dict) and conflict.get("preserved"):
            print(f"shiftnote: WARNING: concurrent save detected; previous status preserved at {conflict['preserved']}")
    else:
        print("shiftnote: code unchanged since the last save; checks not re-run.")
    if promoted:
        print(f"shiftnote: kept cited evidence {', '.join(promoted)}")
    if status is not None:
        cur["handoff_changes_since_save"] = 0
    save_state(root, cur)
    record = write_record(root, cur, status=status)
    if record:
        added = sum(len(v) for v in record["handoff"]["added"].values())
        print(f"shiftnote: session {record['key']}: {len(record['commits'])} commit(s), {added} new handoff "
              "entr" + ("y" if added == 1 else "ies"))  # fmt: skip
    return 0


def cmd_install_global(args: argparse.Namespace) -> int:
    if args.target == "git-hook" or args.local:
        print("shiftnote: --global installs agent hooks only (not git-hook or --local)", file=sys.stderr)
        return 2
    agents = [args.target] if args.target else list(INSTALLERS)
    remove_config = args.target is None
    try:
        if args.remove and args.dry_run:
            lines = preview_uninstall_global(agents, remove_config=remove_config)
        elif args.remove:
            lines = uninstall_global(agents, remove_config=remove_config)
        elif args.dry_run:
            lines = preview_global(
                agents,
                folders=args.folder,
                add_folders=args.add_folder,
                exclude=args.exclude,
                lang=args.lang,
                create=False if args.no_create else None,
                storage=args.storage,
                env_label=args.env_label,
            )
        else:
            lines = install_global(
                agents,
                folders=args.folder,
                add_folders=args.add_folder,
                exclude=args.exclude,
                lang=args.lang,
                create=False if args.no_create else None,
                storage=args.storage,
                env_label=args.env_label,
            )
    except (ValueError, OSError) as exc:
        print(f"shiftnote: {exc}", file=sys.stderr)
        return 2
    for line in lines:
        print(f"shiftnote: {line}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = _parser().parse_args(argv)
    if args.command == "hook":
        return hooks.main(args.agent, args.event, scope="global" if args.global_scope else None)
    if args.command == "install" and args.global_:
        return cmd_install_global(args)
    if args.command == "install":
        global_only = (
            args.folder
            or args.add_folder
            or args.exclude
            or args.lang
            or args.no_create
            or args.storage
            or args.env_label
            or args.dry_run
            or args.remove
        )
        if global_only:
            print(
                "shiftnote: --folder, --add-folder, --exclude, --lang, --no-create, --storage, --env, --dry-run and "
                "--remove go with --global",
                file=sys.stderr,
            )
            return 2
        if not args.target:
            print("shiftnote: name what to install (claude-code, codex, antigravity, git-hook), or use --global",
                  file=sys.stderr)  # fmt: skip
            return 2

    root = gitutil.find_root(Path.cwd())
    if root is None and args.command == "doctor":
        text, code = render(diagnose(None, agent=args.agent))
        sys.stdout.write(text)
        return code
    if root is None:
        print("shiftnote: not inside a git repository (run `git init` first).", file=sys.stderr)
        return 2
    if args.command == "init":
        for line in init(root, args.lang):
            print(f"shiftnote: {line}")
        print(
            "\nNext:\n"
            "  1. Fill in GOALS.md and the checks in .shiftnote/config.toml.\n"
            "  2. Install hooks for the agents you use: `shiftnote install claude-code` (or codex, antigravity).\n"
            "  3. Optional: set [goals] lock = true, approve with `shiftnote approve`, and run\n"
            "     `shiftnote install git-hook`."
        )
        return 0
    if not is_initialized(root):
        if args.command == "doctor":
            text, code = render(diagnose(root, initialized=False, agent=args.agent))
            sys.stdout.write(text)
            return code
        print("shiftnote: this repository is not set up yet (run `shiftnote init`).", file=sys.stderr)
        return 2

    try:
        if args.command == "doctor":
            text, code = render(diagnose(root, agent=args.agent))
            sys.stdout.write(text)
            return code
        if args.command == "review":
            sys.stdout.write(
                build_review(root, agent=args.agent, model=args.model, env=args.env, last=args.last, since=args.since)
            )
            return 0
        ident = identity_from_env(getattr(args, "agent", None), getattr(args, "model", None))
        if args.command == "brief":
            cur = current_session(root, ident)
            observe(root, cur)
            save_state(root, cur)
            sys.stdout.write(
                build_brief(
                    root,
                    load_config(root),
                    run=not args.no_run,
                    session=cur,
                    expected_revision=args.expect_revision,
                    expected_marker=args.expect_marker,
                )
            )
            return 0
        if args.command == "run":
            return cmd_run(root, args.cmd, ident)
        if args.command == "rerun":
            return cmd_rerun(root, args.id, ident)
        if args.command == "save":
            return cmd_save(root, if_needed=args.if_needed, ident=ident)
        if args.command == "approve":
            return cmd_approve(root, args.message)
        if args.command == "check":
            return cmd_check(root, goals_only=args.goals_only, staged=args.staged)
        if args.command == "install":
            if args.target == "git-hook":
                lines = install_git_hook(root)
            else:
                lines = INSTALLERS[args.target](root, local=args.local)
                cfg = load_config(root)
                if not cfg.lock_goals and load_approved(root) == (None, False):
                    trust_config(root)
            for line in lines:
                print(f"shiftnote: {line}")
            return 0
    except (ConfigError, ValueError, gitutil.GitError, LockError) as exc:
        print(f"shiftnote: {exc}", file=sys.stderr)
        return 2
    return 0
