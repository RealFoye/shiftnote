"""``shiftnote doctor``: is everything wired up, and are the hooks actually firing?

"Installed" is not "working": an agent may skip hooks it has not been told to trust, or a collaborator may
not have shiftnote installed. The hooks keep each agent's latest payload in .shiftnote/local/payloads/,
so the time of the last call shows whether an agent really runs them.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import gitutil
from .config import AGENTS_PATH, LOCAL_DIR, STATE_DIR, ConfigError, load_config
from .install import VENV_SHIFTNOTE, global_files, is_global_hook
from .scaffold import BLOCK_START
from .user import config_path, in_scope, load_user_config

PAYLOADS = f"{LOCAL_DIR}/payloads"

AGENT_CONFIGS = {
    "claude-code": (".claude/settings.json", ".claude/settings.local.json"),
    "codex": (".codex/hooks.json",),
    "antigravity": (".agents/hooks.json",),
}
NEVER_FIRED_FIX = {
    "claude-code": "start a new Claude Code session in this folder (and trust the folder if asked)",
    "codex": "in Codex, run /hooks and trust the shiftnote hooks, then start a new session",
    "antigravity": "start a new Antigravity session here; /hooks lists what it loaded",
}


@dataclass
class Finding:
    level: str  # ok | warn | fail | off
    text: str
    fix: str = ""


def _ago(when: datetime) -> str:
    seconds = int((datetime.now(UTC) - when).total_seconds())
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{seconds // 60} min ago"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC)


def _agent(root: Path, agent: str, tracked: set[str], covered: bool) -> list[Finding]:
    configs = [rel for rel in AGENT_CONFIGS[agent] if (root / rel).is_file()
               and f"shiftnote hook {agent}" in (root / rel).read_text(encoding="utf-8", errors="replace")]  # fmt: skip
    found: list[Finding] = []
    if not configs and not covered:
        return [Finding("off", f"{agent}: hooks not installed", f"shiftnote install {agent}, or --global")]
    if not configs:
        found.append(Finding("ok", f"{agent}: covered by your global hooks"))
        return found + _fired(root, agent, [])
    for rel in configs:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        local = " -m shiftnote hook " in text
        mode = "this machine only (--local)" if local else "shared"
        found.append(Finding("ok", f"{agent}: hooks in {rel}, {mode}"))
        if not local and rel not in tracked and not rel.endswith(".local.json"):
            found.append(Finding("warn", f"{agent}: {rel} is not committed, so collaborators won't get these hooks",
                                 f"git add {rel}"))  # fmt: skip
    if len(configs) > 1:
        found.append(Finding("warn", f"{agent}: installed in {' and '.join(configs)}, so every event runs twice",
                             f"remove the shiftnote hooks from {configs[-1]}"))  # fmt: skip
    return found + _fired(root, agent, configs)


def _fired(root: Path, agent: str, configs: list[str]) -> list[Finding]:
    found: list[Finding] = []
    payloads = sorted((root / PAYLOADS).glob(f"{agent}-*.json"), key=lambda p: p.stat().st_mtime)
    if not payloads:
        found.append(Finding("warn", f"{agent}: hooks installed but never fired here", NEVER_FIRED_FIX[agent]))
        return found
    last = _mtime(payloads[-1])
    events = ", ".join(sorted(p.stem.removeprefix(f"{agent}-") for p in payloads))
    found.append(Finding("ok", f"{agent}: last hook call {_ago(last)} (seen: {events})"))
    changed = max((_mtime(root / rel) for rel in configs), default=last)
    if agent == "codex" and changed > last:
        found.append(Finding("warn", "codex: the hooks changed after they last fired; Codex skips changed hooks "
                             "until you trust them again", NEVER_FIRED_FIX["codex"]))  # fmt: skip
    return found


def _global(root: Path | None) -> tuple[list[Finding], set[str]]:
    """Findings about the global hooks, and the agents they cover in this project."""
    user = load_user_config()
    files = global_files()
    installed = []
    for agent, path in files.items():
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if any(is_global_hook(line) for line in text.splitlines() if f"hook {agent} " in line):
            installed.append(agent)
    if user is None and not installed:
        return [Finding("off", "global hooks: not installed", "shiftnote install --global --folder <dir>")], set()
    found: list[Finding] = []
    if user is None:
        found.append(Finding("fail", f"global hooks installed for {', '.join(installed)}, but {config_path()} is "
                             "missing, so they do nothing", "shiftnote install --global --folder <dir>"))  # fmt: skip
        return found, set()
    if user.problems:
        found.append(Finding("fail", f"{config_path()}: {'; '.join(user.problems)}", "fix that file"))
        return found, set()
    folders = ", ".join(str(f) for f in user.folders) or "none"
    found.append(Finding("ok", f"global hooks for {', '.join(installed) or 'no agent'}; folders: {folders}"
                         + ("; new projects get a record" if user.create else "")))  # fmt: skip
    missing = [a for a in files if a not in installed]
    if missing:
        found.append(Finding("off", f"global hooks not installed for {', '.join(missing)}",
                             "shiftnote install --global"))  # fmt: skip
    if installed and not shutil.which("shiftnote"):
        found.append(Finding("fail", "shiftnote is not on PATH, so the global hooks do nothing",
                             "pipx install shiftnote (or pip install --user) and put its folder on PATH"))  # fmt: skip
    if root is None:
        return found, set()
    if in_scope(root, user):
        found.append(Finding("ok", "this project is inside your folders, so the global hooks act here"))
        return found, set(installed)
    fix = "add its folder with shiftnote install --global --folder <dir>, or install project hooks"
    found.append(Finding("off", "this project is outside your folders: global hooks leave it alone", fix))
    return found, set()


def diagnose(root: Path | None, *, initialized: bool = True) -> list[Finding]:
    """Findings for a project, or for the global hooks alone when ``root`` is None."""
    findings, covered = _global(root)
    if root is None:
        return findings
    if not initialized:
        findings.append(Finding("warn", "this repository has no handoff record yet",
                                "start an agent session here (inside your folders) or run shiftnote init"))  # fmt: skip
        return findings
    on_path = shutil.which("shiftnote")
    if on_path:
        findings.append(Finding("ok", f"shiftnote found on PATH: {on_path}"))
    elif (root / VENV_SHIFTNOTE).is_file():
        findings.append(Finding("ok", f"shiftnote found in {VENV_SHIFTNOTE} (shared hooks fall back to it)"))
    else:
        findings.append(Finding("fail", "shiftnote is neither on PATH nor in .venv: shared hooks will do nothing",
                                "pip install shiftnote"))  # fmt: skip

    try:
        cfg = load_config(root)
    except ConfigError as exc:
        findings.append(Finding("fail", f"config: {exc}", "fix .shiftnote/config.toml"))
        cfg = None
    if cfg is not None:
        if cfg.checks:
            findings.append(
                Finding("ok", f"config: {len(cfg.checks)} check(s): {', '.join(c.name for c in cfg.checks)}")
            )
        else:
            findings.append(Finding("warn", "config: no checks, so progress can't be verified",
                                    "add [[check]] entries to .shiftnote/config.toml"))  # fmt: skip

    agents_md = root / AGENTS_PATH
    if agents_md.is_file() and BLOCK_START in agents_md.read_text(encoding="utf-8", errors="replace"):
        findings.append(Finding("ok", "AGENTS.md has the handoff protocol"))
    else:
        findings.append(Finding("fail", "AGENTS.md lacks the handoff protocol block", "shiftnote init"))

    ignore = root / STATE_DIR / ".gitignore"
    if not (ignore.is_file() and "local/" in ignore.read_text(encoding="utf-8").split()):
        findings.append(Finding("fail", ".shiftnote/local/ is not git-ignored, so raw command logs could be "
                                "committed", "shiftnote init"))  # fmt: skip

    tracked = set(gitutil.list_files(root, staged=True))
    for agent in AGENT_CONFIGS:
        findings += _agent(root, agent, tracked, agent in covered)
    if any(f.text.startswith("claude-code: hooks in") for f in findings):
        claude_md = root / "CLAUDE.md"
        if not (claude_md.is_file() and "@AGENTS.md" in claude_md.read_text(encoding="utf-8", errors="replace")):
            findings.append(Finding("warn", "CLAUDE.md doesn't include @AGENTS.md, so Claude Code may not read the "
                                    "protocol", "shiftnote install claude-code"))  # fmt: skip
    if cfg is not None and cfg.lock_goals:
        hooks_dir = Path(gitutil.git(root, "rev-parse", "--git-path", "hooks").strip())
        hook = (hooks_dir if hooks_dir.is_absolute() else root / hooks_dir) / "pre-commit"
        if not (hook.is_file() and "shiftnote" in hook.read_text(encoding="utf-8", errors="replace")):
            findings.append(Finding("warn", "goal lock is on but the git pre-commit check is not installed",
                                    "shiftnote install git-hook"))  # fmt: skip
    return findings


MARKS = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL", "off": "--  "}


def render(findings: list[Finding]) -> tuple[str, int]:
    lines = ["shiftnote doctor", ""]
    for f in findings:
        lines.append(f"[{MARKS[f.level]}] {f.text}")
        if f.fix and f.level != "ok":
            lines.append(f"       fix: {f.fix}")
    problems = sum(f.level == "fail" for f in findings)
    warnings = sum(f.level == "warn" for f in findings)
    lines += ["", f"{problems} problem(s), {warnings} warning(s)."]
    if problems:
        lines.append("Result: FAIL. Fix the [FAIL] lines above, then run `shiftnote doctor` again.")
    else:
        lines.append("Result: PASS. [WARN] lines are steps still to take or things to know; shiftnote works meanwhile.")
    return "\n".join(lines) + "\n", 1 if problems else 0
