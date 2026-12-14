"""Running checks: named shell commands whose exit code is the source of truth for progress."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Check, Config

TAIL_LINES = 20


@dataclass
class CheckResult:
    name: str
    run: str
    status: str  # pass | fail | timeout | error
    exit_code: int | None
    duration: float
    output_tail: str = ""

    @property
    def passed(self) -> bool:
        return self.status == "pass"

    def describe(self) -> str:
        if self.status == "pass":
            return "pass"
        if self.status == "fail":
            return f"FAIL (exit {self.exit_code})"
        if self.status == "timeout":
            return "TIMEOUT"
        return "ERROR"


def _kill(proc: subprocess.Popen[bytes], posix: bool) -> None:
    try:
        if posix:
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass


def run_check(root: Path, check: Check) -> CheckResult:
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
        return CheckResult(check.name, check.run, "error", None, 0.0, str(exc))
    try:
        out, _ = proc.communicate(timeout=check.timeout)
        status = "pass" if proc.returncode == 0 else "fail"
        code: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        _kill(proc, posix)
        out, _ = proc.communicate()
        status, code = "timeout", None
    text = (out or b"").decode(errors="replace").rstrip()
    tail = "\n".join(text.splitlines()[-TAIL_LINES:])
    return CheckResult(check.name, check.run, status, code, round(time.monotonic() - start, 2), tail)


def run_checks(root: Path, cfg: Config, phase: str | None = None) -> list[CheckResult]:
    """Run each check once. Only automatic brief/save runs are filtered by phase."""
    return [run_check(root, check) for check in cfg.checks if phase is None or phase in check.when]
