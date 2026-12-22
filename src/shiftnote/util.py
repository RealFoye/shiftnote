"""Small shared helpers."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TAIL_LINES = 40
TAIL_CHARS = 6000

# Common credential shapes. Recorded output and commands go into git, so mask them before writing.
_SECRETS = [
    re.compile(r"\b(sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,})"),
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,})"),
    re.compile(r"\b(github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(r"\b(xox[abprs]-[A-Za-z0-9\-]{10,})"),
    re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,})"),
    re.compile(r"(?i)\b((?:api[_-]?key|secret|token|password|passwd|authorization)\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-]{12,})"),
]


def redact(text: str) -> str:
    for pattern in _SECRETS:
        if pattern.groups == 2:
            text = pattern.sub(lambda m: m.group(1) + "[redacted]", text)
        else:
            text = pattern.sub("[redacted]", text)
    return text


def tail(text: str, lines: int = TAIL_LINES, chars: int = TAIL_CHARS) -> str:
    kept = "\n".join(text.rstrip().splitlines()[-lines:])
    return kept[-chars:]


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def ensure_utf8_stdio() -> None:
    """Force UTF-8 on standard streams so non-ASCII handoffs and paths work on Windows codepages."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                if (getattr(stream, "encoding", "") or "").lower() != "utf-8":
                    reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def is_interactive_tty(stream: object | None) -> bool:
    """True only when ``stream`` is attached to a real interactive terminal (not Windows NUL / DEVNULL)."""
    if stream is None:
        return False
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty) or not isatty():
        return False
    if os.name == "nt":
        try:
            fileno = stream.fileno()
        except (AttributeError, OSError, ValueError):
            return True  # e.g. a mocked stream in unit tests
        try:
            import ctypes
            import msvcrt

            handle = msvcrt.get_osfhandle(fileno)
            mode = ctypes.c_uint32()
            if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)) == 0:
                return False
        except (OSError, ValueError, AttributeError):
            return False
    return True


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_text_atomic(path: Path, text: str) -> None:
    """Write a UTF-8 file atomically via temp file + fsync + replace in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_json(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


class LockError(RuntimeError):
    """Raised when a cross-process write lock cannot be acquired."""

    def __init__(self, message: str, *, lock_path: Path, pending_path: str | None = None, reason: str = "") -> None:
        super().__init__(message)
        self.lock_path = lock_path
        self.pending_path = pending_path
        self.reason = reason


@dataclass(frozen=True)
class LockResult:
    acquired: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.acquired


@contextlib.contextmanager
def file_lock(path: Path, *, timeout: float = 5.0, stale_after: float = 60.0) -> Iterator[LockResult]:
    """Cross-process and shared-mount lock using O_CREAT|O_EXCL. Yields a LockResult."""
    acquired = False
    reason = ""
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        yield LockResult(False, f"cannot create lock directory: {exc}")
        return
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
                if age > stale_after:
                    path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                reason = f"timed out waiting for lock {path.name} after {timeout:.2f}s"
                break
            time.sleep(0.05)
        except OSError as exc:
            reason = f"cannot create lock {path.name}: {exc}"
            break
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"{os.getpid()}\n")
            acquired = True
            break
    try:
        yield LockResult(acquired, reason)
    finally:
        if acquired:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
