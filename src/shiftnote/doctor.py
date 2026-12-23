"""``shiftnote doctor``: is everything wired up, and are the hooks actually firing?

"Installed" is not "working": an agent may skip hooks it has not been told to trust, or a collaborator may
not have shiftnote installed. The hooks keep each agent's latest payload in .shiftnote/local/payloads/,
so the time of the last call shows whether an agent really runs them.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import gitutil, handoff
from .config import AGENTS_PATH, HANDOFF_PATH, LOCAL_DIR, STATE_DIR, STATUS_PATH, ConfigError, load_config
from .install import find_venv_shiftnote, global_file_info, has_global_hooks, non_interactive_shiftnote
from .record import list_conflicts, load_status
from .scaffold import BLOCK_START
from .session import list_records
from .user import (
    config_path,
    current_runtime,
    format_runtime,
    legacy_local_items,
    list_receipts,
    load_user_config,
    local_storage_mode,
    scope_status,
)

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


def _shown(path: Path) -> str:
    home = Path.home()
    return "~/" + path.relative_to(home).as_posix() if path.is_relative_to(home) else str(path)


def _config_display(source: str, path: Path) -> str:
    """Show the config location without expanding account-specific directory names from env vars."""
    return f"${source}/{path.name}" if source != "default" else _shown(path)


def _is_writable_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    try:
        fd, tmp = tempfile.mkstemp(prefix=".shiftnote-rw-", dir=path)
    except OSError:
        return False
    try:
        os.close(fd)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return True


def _agent(
    root: Path,
    agent: str,
    tracked: set[str],
    covered: bool,
    *,
    global_info: dict[str, object],
    has_any_global: bool,
    targeted: bool,
) -> list[Finding]:
    configs = [rel for rel in AGENT_CONFIGS[agent] if (root / rel).is_file()
               and f"shiftnote hook {agent}" in (root / rel).read_text(encoding="utf-8", errors="replace")]  # fmt: skip
    found: list[Finding] = []
    source = str(global_info["source"])
    gpath = global_info["path"]
    assert isinstance(gpath, Path)
    source_note = f" (source: {source})" if source != "default" else ""
    if not configs and not covered:
        fix = "" if (has_any_global and not targeted) else f"shiftnote install {agent}, or --global"
        return [Finding("off", f"{agent}: hooks not installed", fix)]
    if not configs:
        found.append(Finding("ok", f"{agent}: covered by your global hooks{source_note}"))
        return found + _fired(root, agent, [], global_path=gpath)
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
    return found + _fired(root, agent, configs, global_path=gpath if covered else None)


def _fired(root: Path, agent: str, configs: list[str], *, global_path: Path | None = None) -> list[Finding]:
    found: list[Finding] = []
    receipts = list_receipts(root, agent)
    if not receipts:
        shared_payloads = sorted((root / PAYLOADS).glob(f"{agent}-*.json"))
        if shared_payloads:
            found.append(
                Finding(
                    "warn",
                    f"{agent}: hooks installed, never fired in this environment "
                    "(shared payloads in .shiftnote/local/payloads/ may come from another env or older version)",
                    NEVER_FIRED_FIX[agent],
                )
            )
        else:
            found.append(Finding("warn", f"{agent}: hooks installed but never fired here", NEVER_FIRED_FIX[agent]))
        return found
    last_path, _last_data = receipts[-1]
    last = _mtime(last_path)
    events = ", ".join(sorted(str(d.get("event") or p.stem.removeprefix(f"{agent}-")) for p, d in receipts))
    found.append(Finding("ok", f"{agent}: last hook call {_ago(last)} (seen: {events}) in this environment"))
    watched = [root / rel for rel in configs]
    if global_path is not None and global_path.is_file():
        watched.append(global_path)
    changed = max((_mtime(p) for p in watched if p.is_file()), default=last)
    if agent == "codex" and changed > last:
        found.append(Finding("warn", "codex: the hooks changed after they last fired; Codex skips changed hooks "
                             "until you trust them again", NEVER_FIRED_FIX["codex"]))  # fmt: skip
    return found


def _global(root: Path | None, *, agent: str | None = None) -> tuple[list[Finding], set[str], bool]:
    """Findings about the global hooks, the agents they cover in this project, and whether any global hooks exist."""
    user = load_user_config()
    info = global_file_info()
    target_agents = [agent] if agent else list(info)
    installed_all = [a for a, meta in info.items() if has_global_hooks(a, meta["path"])]  # type: ignore[arg-type]
    installed = [a for a in target_agents if a in installed_all]
    if user is None and not installed_all:
        fix = (
            f"shiftnote install {agent} --global --folder <dir>"
            if agent
            else "shiftnote install --global --folder <dir>"
        )
        return [Finding("off", "global hooks: not installed", fix)], set(), False
    found: list[Finding] = []
    if user is None:
        found.append(Finding("fail", f"global hooks installed for {', '.join(installed_all)}, but {config_path()} is "
                             "missing, so they do nothing", "shiftnote install --global --folder <dir>"))  # fmt: skip
        return found, set(), bool(installed_all)
    if user.problems:
        found.append(Finding("fail", f"{config_path()}: {'; '.join(user.problems)}", "fix that file"))
        return found, set(), bool(installed_all)
    folders = ", ".join(str(f) for f in user.folders) or "none"
    found.append(Finding("ok", f"global hooks for {', '.join(installed) or 'no agent'}; folders: {folders}"
                         + ("; new projects get a record" if user.create else "")))  # fmt: skip
    for a in installed:
        meta = info[a]
        gpath = meta["path"]
        default_path = meta["default_path"]
        source = str(meta["source"])
        assert isinstance(gpath, Path) and isinstance(default_path, Path)
        found.append(Finding("ok", f"{a}: global config source is {source} ({_config_display(source, gpath)})"))
        if source != "default" and gpath.resolve() != default_path.resolve() and has_global_hooks(a, default_path):
            found.append(
                Finding(
                    "warn",
                    f"{a}: both {source} ({_config_display(source, gpath)}) and default ({_shown(default_path)}) "
                    "have shiftnote hooks; check whether your environment stacks both files",
                )
            )
    missing = [a for a in target_agents if a not in installed]
    if missing:
        fix = f"shiftnote install {agent} --global --folder <dir>" if agent else ""
        found.append(Finding("off", f"global hooks not installed for {', '.join(missing)}", fix))
    if installed and not non_interactive_shiftnote():
        found.append(Finding("fail", "shiftnote is not on PATH, so the global hooks do nothing",
                             "pipx install shiftnote (or pip install --user) and put its folder on PATH"))  # fmt: skip
    if root is None:
        return found, set(), bool(installed_all)
    status = scope_status(root, user)
    if status == "in-scope":
        found.append(Finding("ok", "this project is inside your folders, so the global hooks act here"))
        return found, set(installed), bool(installed_all)
    if status == "excluded":
        found.append(
            Finding(
                "off",
                "this project is excluded by your global config (exclude): global hooks leave it alone",
                "remove it from exclude in ~/.config/shiftnote/config.toml if you want global hooks here",
            )
        )
        return found, set(), bool(installed_all)
    fix = "add its folder with shiftnote install --global --add-folder <dir>, or install project hooks"
    found.append(Finding("off", "this project is outside your folders: global hooks leave it alone", fix))
    return found, set(), bool(installed_all)


def _handoff_readability(root: Path) -> list[Finding]:
    """Check whether the latest handoff record and status can be read cleanly without leaking content."""
    found: list[Finding] = []
    handoff_file = root / HANDOFF_PATH
    if not handoff_file.is_file():
        found.append(Finding("warn", f"handoff: {HANDOFF_PATH} is missing", "shiftnote init"))
    else:
        try:
            text = handoff_file.read_text(encoding="utf-8-sig")
            sections = handoff.all_entries(text)
            total = sum(len(items) for items in sections.values())
            found.append(Finding("ok", f"handoff: {HANDOFF_PATH} is readable ({total} entry/entries across sections)"))
        except OSError as exc:
            found.append(Finding("fail", f"handoff: cannot read {HANDOFF_PATH}: {exc}", "check file permissions"))
    status_file = root / STATUS_PATH
    if status_file.is_file():
        status = load_status(root)
        if status is None:
            found.append(
                Finding(
                    "fail",
                    f"handoff: {STATUS_PATH} exists but is not valid JSON",
                    "check or re-run shiftnote save",
                )
            )
        else:
            rt = format_runtime(status.get("runtime"))
            rev = status.get("revision")
            rev_note = f", rev {rev}" if rev else ""
            found.append(
                Finding(
                    "ok",
                    f"handoff: latest status readable (saved {status.get('saved_at')}, env: {rt}{rev_note})",
                )
            )
    records = list_records(root)
    if records:
        latest = records[0]
        found.append(
            Finding(
                "ok",
                f"handoff: {len(records)} session record(s) readable "
                f"(latest: {latest.get('agent') or 'unknown'}, env: {format_runtime(latest.get('runtime'))})",
            )
        )
    conflicts = list_conflicts(root)
    if conflicts:
        found.append(
            Finding(
                "warn",
                f"handoff: {len(conflicts)} concurrent save conflict file(s) preserved under .shiftnote/conflicts/",
                "inspect .shiftnote/conflicts/ and remove resolved copies",
            )
        )
    return found


def diagnose(root: Path | None, *, initialized: bool = True, agent: str | None = None) -> list[Finding]:
    """Findings for a project, or for the global hooks alone when ``root`` is None."""
    if agent is not None and agent not in AGENT_CONFIGS:
        raise ValueError(f"unknown agent {agent!r}; expected one of {', '.join(AGENT_CONFIGS)}")
    findings = [
        Finding("ok", f"environment: {format_runtime(current_runtime())}; local storage: {local_storage_mode()}")
    ]
    global_findings, covered, has_any_global = _global(root, agent=agent)
    findings += global_findings
    if root is None:
        return findings
    writable = _is_writable_dir(root / STATE_DIR if initialized else root)
    if writable:
        findings.append(Finding("ok", f"project: git root {root} is readable and writable"))
    else:
        findings.append(
            Finding(
                "fail",
                f"project: git root {root} is not writable from this environment",
                "check directory mount permissions",
            )
        )
    if not initialized:
        findings.append(Finding("warn", "this repository has no handoff record yet",
                                "start an agent session here (inside your folders) or run shiftnote init"))  # fmt: skip
        return findings
    on_path = non_interactive_shiftnote()
    if on_path:
        findings.append(Finding("ok", f"shiftnote found on PATH: {on_path}"))
    elif venv_cmd := find_venv_shiftnote(root):
        findings.append(Finding("ok", f"shiftnote found in {venv_cmd} (shared hooks fall back to it)"))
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

    if local_storage_mode() == "private":
        legacy = legacy_local_items(root)
        if legacy:
            findings.append(
                Finding(
                    "warn",
                    "local_storage is private, but legacy directories still exist in the repo: "
                    + ", ".join(legacy)
                    + " (not deleted automatically)",
                    "remove those old .shiftnote/local/ subdirectories manually once no longer needed",
                )
            )

    findings += _handoff_readability(root)

    tracked = set(gitutil.list_files(root, staged=True))
    info = global_file_info()
    target_agents = [agent] if agent else list(AGENT_CONFIGS)
    for target in target_agents:
        findings += _agent(
            root,
            target,
            tracked,
            target in covered,
            global_info=info[target],
            has_any_global=has_any_global,
            targeted=agent is not None,
        )
    if (agent is None or agent == "claude-code") and any(f.text.startswith("claude-code: hooks in") for f in findings):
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
        elif b"\r\n" in hook.read_bytes():  # as 0.5.0 wrote it on Windows
            findings.append(Finding("warn", "the git pre-commit check has CRLF line endings, which sh can't read",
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
