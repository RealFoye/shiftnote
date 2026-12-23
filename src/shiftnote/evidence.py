"""Evidence: command results recorded by the tool, so claims in HANDOFF.md can be checked.

Two ways in:

- Agent hooks record every non-trivial shell command into a machine-local log
  (``.shiftnote/local/commands/``). When HANDOFF.md cites one of those IDs, ``save`` promotes it to
  ``.shiftnote/evidence/<id>.json`` so it travels with the repo. Uncited commands never leave the machine.
- ``shiftnote run -- <command>`` runs a command and records it as evidence straight away.

Each record keeps the commit it ran on and, when there were uncommitted changes, a patch of them, so
a later agent can see, and reproduce, exactly what was tested even if the change was reverted.
"""

from __future__ import annotations

import json
import re
import secrets
import shlex
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from . import gitutil, handoff
from .config import BOOKKEEPING, EVIDENCE_DIR
from .record import capture, work_changes
from .user import current_runtime, local_dir
from .util import decode_output, load_json, now_iso, redact, tail, write_json, write_text_atomic

MAX_PATCH_BYTES = 256 * 1024

# Commands that only look around. Recording them would bury the commands that test something.
_READ_ONLY = {
    "ls", "cat", "pwd", "echo", "printf", "head", "tail", "less", "more", "grep", "rg", "ag", "find", "fd", "wc",
    "which", "whereis", "where", "type", "cd", "tree", "file", "stat", "du", "df", "true", "clear", "sed", "awk",
    "sort", "uniq", "cut", "jq", "diff", "realpath", "dirname", "basename", "date", "whoami", "uname", "open",
    "dir", "get-childitem", "get-content", "get-location", "select-string", "gci", "gc", "gl", "sls",
}  # fmt: skip
_READ_ONLY_GIT = {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "config", "blame",
                  "describe", "shortlog", "reflog", "tag", "stash", "fetch"}  # fmt: skip
_SEPARATORS = {"&&", "||", "|", ";", "&", "|&", ";;"}


def _segments(command: str) -> list[list[str]]:
    """Words of each simple command in a shell line; operators inside quotes don't split."""
    lexer = shlex.shlex(command, posix=False, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes: judge the line as a whole
        return [command.split()]
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in _SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(token)
    return [seg for seg in segments if seg]


def _command_name(token: str) -> str:
    raw = token.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1]
    name = re.split(r"[/\\]", raw)[-1].lower()
    return re.sub(r"\.(?:exe|cmd|bat)$", "", name)


def is_trivial(command: str) -> bool:
    """True when every part of a shell command just reads or navigates."""
    segments = _segments(command)
    if not segments:
        return True
    for words in segments:
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):  # leading VAR=value assignments
            words = words[1:]
        if not words:
            continue
        name = _command_name(words[0])
        if name == "shiftnote":
            return True  # shiftnote records its own runs
        if name == "git" and len(words) > 1 and words[1].strip("\"'").lower() in _READ_ONLY_GIT:
            continue
        if name in _READ_ONLY and not (name == "sed" and "-i" in words):
            continue
        return False
    return True


def new_id(root: Path) -> str:
    while True:
        eid = "ev-" + secrets.token_hex(3)
        if not (root / EVIDENCE_DIR / f"{eid}.json").exists():
            return eid


def _model(cur: dict) -> str | None:
    models = cur.get("models") or []
    return models[-1] if models else None


def _base(cur: dict, root: Path, *, command: str, exit_code: int | None, output: str, source: str, state=None) -> dict:
    state = state or capture(root)
    return {
        "id": new_id(root),
        "command": redact(command),
        "exit_code": exit_code,
        "output_tail": redact(tail(output)),
        "recorded_at": now_iso(),
        "commit": state.head,
        "tree": state.tree,
        "agent": cur.get("agent"),
        "model": _model(cur),
        "session": cur.get("key"),
        "source": source,
        "runtime": cur.get("runtime") or current_runtime(),
    }


def _commands_dir(root: Path) -> Path:
    return local_dir(root) / "commands"


def record_command(
    root: Path,
    cur: dict,
    *,
    command: str,
    exit_code: int | None,
    output: str,
    source: str,
    model: str | None = None,
    cwd: Path | None = None,
) -> dict | None:
    """Log a shell command an agent ran (machine-local). Returns None for read-only commands."""
    if not command.strip() or is_trivial(command):
        return None
    rec = _base(cur, root, command=command, exit_code=exit_code, output=output, source=source)
    if cwd is not None:
        rec["cwd"] = cwd.resolve().relative_to(root.resolve()).as_posix()
    if model:
        rec["model"] = model  # the model the agent reported with this very command
    path = _commands_dir(root) / f"{cur['key']}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def local_commands(root: Path, key: str | None = None) -> list[dict]:
    directory = _commands_dir(root)
    if not directory.is_dir():
        return []
    files = [directory / f"{key}.jsonl"] if key else sorted(directory.glob("*.jsonl"))
    out: list[dict] = []
    for path in files:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def write_evidence(root: Path, rec: dict) -> dict:
    """Store a record as evidence, with a patch of any uncommitted changes it ran on."""
    rec = dict(rec)
    tree, commit = rec.get("tree"), rec.get("commit")
    rec["dirty"] = False
    if tree and not commit:
        rec["dirty"] = True
        rec["patch_skipped"] = "no commit yet, so the patch would be the whole repository"
    elif tree and gitutil.has_object(root, tree):
        base = commit if gitutil.has_object(root, commit) else gitutil.empty_tree(root)
        changed = work_changes(root, base, tree)
        rec["dirty"] = bool(changed)
        if changed:
            patch = gitutil.git(
                root, "diff", "--binary", base, tree, "--", ".", *[f":(exclude){p}" for p in BOOKKEEPING]
            )
            if len(patch.encode()) <= MAX_PATCH_BYTES:
                write_text_atomic(root / EVIDENCE_DIR / f"{rec['id']}.patch", patch)
                rec["patch"] = f"{EVIDENCE_DIR}/{rec['id']}.patch"
            else:
                rec["patch_skipped"] = f"{len(patch.encode()) // 1024} KB, over the {MAX_PATCH_BYTES // 1024} KB limit"
            rec["changed_files"] = changed[:50]
    write_json(root / EVIDENCE_DIR / f"{rec['id']}.json", rec)
    return rec


def load_evidence(root: Path, eid: str) -> dict | None:
    return load_json(root / EVIDENCE_DIR / f"{eid}.json")


def all_evidence(root: Path) -> list[dict]:
    directory = root / EVIDENCE_DIR
    if not directory.is_dir():
        return []
    return sorted(
        (r for p in directory.glob("ev-*.json") if (r := load_json(p))), key=lambda r: r.get("recorded_at", "")
    )


def promote_cited(root: Path) -> list[str]:
    """Turn locally logged commands that HANDOFF.md cites into evidence. Returns the promoted IDs."""
    wanted = [e for e in handoff.cited(handoff.read(root)) if not (root / EVIDENCE_DIR / f"{e}.json").exists()]
    if not wanted:
        return []
    pool = {c.get("id"): c for c in local_commands(root)}
    promoted = []
    for eid in wanted:
        if eid in pool:
            write_evidence(root, pool[eid])
            promoted.append(eid)
    return promoted


def run_and_record(
    root: Path,
    cur: dict,
    command: str,
    *,
    cwd: Path | None = None,
    source: str = "shiftnote run",
    extra: dict | None = None,
):
    """Run a shell command, echo its output live, and record it as evidence. Returns (exit_code, record)."""
    cwd = cwd or Path.cwd()
    rel_cwd = cwd.resolve().relative_to(root.resolve()).as_posix()
    state = capture(root)  # the code the command runs against
    started = time.monotonic()
    lines: deque[str] = deque(maxlen=400)
    proc = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)  # fmt: skip
    assert proc.stdout is not None
    for raw in proc.stdout:
        sys.stdout.buffer.write(raw)
        sys.stdout.flush()
        lines.append(decode_output(raw))
    code = proc.wait()
    rec = _base(cur, root, command=command, exit_code=code, output="".join(lines), source=source, state=state)
    rec["duration"] = round(time.monotonic() - started, 2)
    rec["cwd"] = rel_cwd
    rec.update(extra or {})
    return code, write_evidence(root, rec)


def summary(rec: dict) -> str:
    """One line: command, result, and the code it ran on."""
    code = rec.get("exit_code")
    result = "exit ?" if code is None else f"exit {code}"
    where = (rec.get("commit") or "")[:7] or "no commit yet"
    if rec.get("patch"):
        where += " + uncommitted patch"
    elif rec.get("dirty"):
        where += " + uncommitted changes (patch not kept)"
    who = rec.get("agent") or "unknown"
    if rec.get("model"):
        who += f"/{rec['model']}"
    lines = [ln.strip() for ln in str(rec.get("output_tail") or "").splitlines() if ln.strip()]
    lines = [ln for ln in lines if not re.match(r"(?i)^exit code\b", ln)]
    said = f' ("{lines[-1][:100]}")' if lines else ""
    return f"`{rec.get('command')}` -> {result}{said} on {where}, by {who}, {str(rec.get('recorded_at', ''))[:10]}"
