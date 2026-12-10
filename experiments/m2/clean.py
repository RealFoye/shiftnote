"""Removes what M2 runs left in the user's agent setups, for every repo under ROOT.

    python3 experiments/m2/clean.py ROOT            # show what would go
    python3 experiments/m2/clean.py ROOT --apply    # remove it

- Codex: sessions whose working folder is under ROOT (`codex delete`, after copying each transcript to
  ROOT/codex-transcripts/), and the trust entries `--trust` added to ~/.codex/config.toml.
- Claude Code: ~/.claude/projects/<ROOT's folders> (transcripts) and ~/.claude/session-env/<session>.

The task repos themselves stay under ROOT; delete ROOT when the results are no longer needed.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
CODEX_CONFIG = HOME / ".codex" / "config.toml"
CODEX_STATE = HOME / ".codex" / "state_5.sqlite"
CLAUDE_PROJECTS = HOME / ".claude" / "projects"
CLAUDE_SESSION_ENV = HOME / ".claude" / "session-env"


def codex_threads(root: Path) -> list[tuple[str, str]]:
    if not CODEX_STATE.exists():
        return []
    con = sqlite3.connect(f"file:{CODEX_STATE}?mode=ro", uri=True)
    try:
        rows = con.execute("select id, rollout_path from threads where cwd like ?", (f"{root}/%",)).fetchall()
    finally:
        con.close()
    return [(r[0], r[1] or "") for r in rows]


def trust_sections(text: str, root: Path) -> list[str]:
    """Whole `[projects."<path under root>"]` / `[hooks.state."<path under root>..."]` tables."""
    found = []
    for m in re.finditer(r'(?m)^\[(projects|hooks\.state)\."([^"]+)"\]\n(?:(?!\[)[^\n]*\n)*', text):
        if m.group(2).startswith(f"{root}/"):
            found.append(m.group(0))
    return found


def claude_dirs(root: Path) -> list[Path]:
    prefix = re.sub(r"[^A-Za-z0-9]", "-", str(root))
    return sorted(p for p in CLAUDE_PROJECTS.glob(f"{prefix}*") if p.is_dir())


def main(argv: list[str]) -> int:
    root = Path(argv[0]).resolve()
    apply = "--apply" in argv
    say = print if apply else (lambda *a: print("would", *a))

    threads = codex_threads(root)
    keep = root / "codex-transcripts"
    for tid, rollout in threads:
        if apply:
            keep.mkdir(exist_ok=True)
            if rollout and Path(rollout).is_file():
                shutil.copy2(rollout, keep / Path(rollout).name)
            proc = subprocess.run(["codex", "delete", "--force", tid], check=False, capture_output=True, text=True)
            if proc.returncode or "Error" in proc.stderr + proc.stdout:
                print(f"codex delete {tid} failed: {(proc.stderr or proc.stdout).strip()}")
        say(f"delete Codex session {tid}")

    if CODEX_CONFIG.exists():
        text = CODEX_CONFIG.read_text()
        sections = trust_sections(text, root)
        for s in sections:
            say(f"remove from {CODEX_CONFIG}: {s.splitlines()[0]}")
        if apply and sections:
            current = CODEX_CONFIG.read_text()  # re-read just before writing; Codex may have touched it
            for s in trust_sections(current, root):
                current = current.replace(s, "", 1)
            tmp = CODEX_CONFIG.with_suffix(".toml.m2-tmp")
            tmp.write_text(re.sub(r"\n{3,}", "\n\n", current))
            tmp.replace(CODEX_CONFIG)

    for d in claude_dirs(root):
        for t in d.glob("*.jsonl"):
            env = CLAUDE_SESSION_ENV / t.stem
            if env.exists():
                say(f"remove {env}")
                if apply:
                    shutil.rmtree(env, ignore_errors=True)
        say(f"remove {d}")
        if apply:
            shutil.rmtree(d, ignore_errors=True)

    claude_json = HOME / ".claude.json"
    if claude_json.exists():
        projects = json.loads(claude_json.read_text()).get("projects", {})
        for k in projects:
            if k.startswith(f"{root}/"):
                print(f"note: {claude_json} has an entry for {k}; Claude Code rewrites this file, so it is left alone")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
