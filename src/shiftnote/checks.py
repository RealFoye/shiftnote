"""Running checks: named shell commands whose exit code is the source of truth for progress."""

from __future__ import annotations

import errno
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Check, Config
from .user import current_runtime
from .util import decode_output

TAIL_LINES = 20
_UNAVAILABLE_RE = re.compile(
    r"(?i)(?:exec format error|cannot execute binary file|bad interpreter|command not found|"
    r"is not recognized as an internal or external command|not recognized as the name of a cmdlet|"
    r"the system cannot find the (?:file|path) specified|"
    # The same messages on Chinese Windows, where cmd.exe and PowerShell are localized.
    r"不是内部或外部命令|不是內部或外部命令|系统找不到指定的(?:文件|路径)|系統找不到指定的(?:檔案|路徑)|"
    r"项识别为 cmdlet|詞彙是否為 cmdlet)"
)


@dataclass
class CheckResult:
    name: str
    run: str
    status: str  # pass | fail | unavailable | skipped | timeout | error
    exit_code: int | None
    duration: float
    output_tail: str = ""
    reason: str = ""
    runtime: dict[str, str] | None = None

    @property
    def passed(self) -> bool:
        return self.status == "pass"

    @property
    def ok(self) -> bool:
        return self.status in ("pass", "skipped")

    def describe(self) -> str:
        if self.status == "pass":
            return "pass"
        if self.status == "fail":
            return f"FAIL (exit {self.exit_code})"
        if self.status == "unavailable":
            detail = self.reason or (f"exit {self.exit_code}" if self.exit_code is not None else "missing dependency")
            return f"UNAVAILABLE ({detail})"
        if self.status == "skipped":
            return f"skipped ({self.reason or 'not configured for this OS'})"
        if self.status == "timeout":
            return "TIMEOUT"
        return "ERROR"


def _unavailable_reason(code: int | None, text: str) -> str | None:
    if code == 127 or (os.name == "nt" and code == 9009):
        return "command not found in this environment"
    if code == 126:
        return "command cannot execute in this environment"
    if code and _UNAVAILABLE_RE.search(text):
        return "command or runtime unavailable in this environment"
    return None


def _kill(proc: subprocess.Popen[bytes], posix: bool) -> None:
    try:
        if posix:
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            # On Windows, proc.kill() terminates only cmd.exe and leaves grandchild processes holding stdout open.
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


def run_check(root: Path, check: Check) -> CheckResult:
    rt = current_runtime()
    if check.os and rt["os"] not in check.os:
        return CheckResult(
            check.name,
            check.run,
            "skipped",
            None,
            0.0,
            reason=f"only runs on {', '.join(check.os)} (current: {rt['os']})",
            runtime=rt,
        )
    posix = os.name == "posix"
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            check.run,
            shell=True,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=posix,
        )
    except OSError as exc:
        status = "unavailable" if exc.errno in (errno.ENOENT, errno.ENOEXEC, errno.EACCES) else "error"
        return CheckResult(check.name, check.run, status, None, 0.0, str(exc), reason=str(exc), runtime=rt)
    reason = ""
    try:
        out, _ = proc.communicate(timeout=check.timeout)
        code: int | None = proc.returncode
        status = "pass" if code == 0 else "fail"
    except subprocess.TimeoutExpired:
        _kill(proc, posix)
        out, _ = proc.communicate()
        status, code = "timeout", None
    text = decode_output(out or b"").rstrip()
    tail = "\n".join(text.splitlines()[-TAIL_LINES:])
    if status == "fail":
        why = _unavailable_reason(code, tail)
        if why is not None:
            status = "unavailable"
            reason = why
    return CheckResult(check.name, check.run, status, code, round(time.monotonic() - start, 2), tail, reason, rt)


def run_checks(root: Path, cfg: Config, phase: str | None = None) -> list[CheckResult]:
    """Run each check once. Only automatic brief/save runs are filtered by phase."""
    return [run_check(root, check) for check in cfg.checks if phase is None or phase in check.when]
