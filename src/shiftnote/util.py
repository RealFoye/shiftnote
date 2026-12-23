"""Small shared helpers."""

from __future__ import annotations

import contextlib
import hashlib
import json
import locale
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

WINDOWS = os.name == "nt"
BUSY_SECONDS = 1.0  # how long to wait for a file another Windows process holds open

T = TypeVar("T")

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


def text_digest(data: bytes) -> str:
    """Digest of a text file that is the same whether git checked it out with LF or CRLF line endings.

    Git for Windows converts text files to CRLF by default, so a raw digest saved on one machine doesn't match the
    same commit on another. Files with a NUL byte are binary, as git sees it, and hashed as they are.
    """
    return sha256(data if b"\0" in data else data.replace(b"\r\n", b"\n"))


def digest_matches(data: bytes | None, saved: object) -> bool:
    """Whether ``data`` is what ``saved`` was taken of. Records from before 0.5.1 have raw digests."""
    return data is not None and saved in (text_digest(data), sha256(data))


_MSYS_DRIVE = re.compile(r"^/(?:cygdrive/)?([A-Za-z])(?=/|$)")


def windows_path(raw: str) -> str:
    """A Git Bash path such as ``/c/Users/me`` as Windows knows it: ``c:/Users/me``. Others are unchanged."""
    match = _MSYS_DRIVE.match(raw)
    return f"{match.group(1)}:{raw[match.end() :] or '/'}" if match else raw


def native_path(raw: str) -> Path:
    """The path an agent named, which on Windows may be in Git Bash's form."""
    return Path(windows_path(raw) if WINDOWS else raw)


def decode_output(data: bytes) -> str:
    """Command output as text. Windows programs often write the system code page (e.g. GBK) instead of UTF-8."""
    if not WINDOWS:
        return data.decode(errors="replace")
    lines = []
    for line in data.splitlines(keepends=True):  # one command can mix both
        try:
            lines.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            lines.append(line.decode(locale.getencoding(), errors="replace"))
    return "".join(lines)


def when_free(action: Callable[[], T]) -> T:
    """Run a file operation, waiting briefly on Windows, where a file another process has open can't be replaced,
    deleted or, for a moment, read. Elsewhere a PermissionError is final."""
    deadline = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if not WINDOWS or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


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
        data = json.loads(when_free(lambda: path.read_text(encoding="utf-8-sig")))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def newline_of(path: Path) -> str:
    """The line ending most of a file already uses; LF for a new one, on every OS."""
    try:
        data = path.read_bytes()
    except OSError:
        return "\n"
    return "\r\n" if data.count(b"\r\n") * 2 > data.count(b"\n") else "\n"


def write_text(path: Path, text: str) -> None:
    """Write a UTF-8 file that people edit too, keeping the line endings it has."""
    path.write_text(text, encoding="utf-8", newline=newline_of(path))


def write_text_atomic(path: Path, text: str, *, newline: str = "\n") -> None:
    """Write a UTF-8 file atomically via temp file + fsync + replace in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        when_free(lambda: os.replace(tmp_path, path))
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
    refused_since: float | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        yield LockResult(False, f"cannot create lock directory: {exc}")
        return
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            refused_since = None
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
            # On Windows a lock that is just being deleted refuses access instead of existing.
            if WINDOWS and isinstance(exc, PermissionError):
                now = time.monotonic()
                refused_since = refused_since or now
                if now < min(deadline, refused_since + BUSY_SECONDS):
                    time.sleep(0.02)
                    continue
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
                when_free(lambda: path.unlink(missing_ok=True))
            except OSError:
                pass
