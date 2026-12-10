"""Thin wrappers around the git command line."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path


class GitError(RuntimeError):
    pass


def _run(cwd: Path, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, env=env, stdin=subprocess.DEVNULL)


def git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = _run(root, list(args), env)
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout.decode(errors="replace")


def find_root(start: Path) -> Path | None:
    """Top level of the work tree containing ``start``, or None outside a repository."""
    proc = _run(start, ["rev-parse", "--show-toplevel"])
    if proc.returncode != 0:
        return None
    return Path(proc.stdout.decode().strip())


def head(root: Path) -> str | None:
    proc = _run(root, ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"])
    return proc.stdout.decode().strip() if proc.returncode == 0 else None


def has_object(root: Path, sha: str | None) -> bool:
    return bool(sha) and _run(root, ["cat-file", "-e", str(sha)]).returncode == 0


def empty_tree(root: Path) -> str:
    return git(root, "hash-object", "-t", "tree", os.devnull).strip()


def list_files(root: Path, *, staged: bool = False) -> list[str]:
    """Repo-relative paths: the index if ``staged``, else tracked plus untracked-but-not-ignored files on disk."""
    if staged:
        out = git(root, "ls-files", "-z")
        return sorted({p for p in out.split("\0") if p})
    out = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({p for p in out.split("\0") if p and (root / p).is_file()})


def read_staged(root: Path, rel: str) -> bytes | None:
    proc = _run(root, ["cat-file", "blob", f":{rel}"])
    return proc.stdout if proc.returncode == 0 else None


def snapshot_tree(root: Path) -> str:
    """Tree id of the work tree as it is now (tracked and untracked files, .gitignore respected).

    Uses a throwaway copy of the index, so the real index and HEAD are left alone.
    """
    index = Path(git(root, "rev-parse", "--git-path", "index").strip())
    if not index.is_absolute():
        index = root / index
    with tempfile.TemporaryDirectory(prefix="shiftnote-") as tmp:
        tmp_index = Path(tmp) / "index"
        if index.is_file():
            # copy2 keeps the index's mtime. Git trusts cached file stats only for files older than the index
            # file, so a fresh mtime on the copy would hide same-size edits made in the second of the last write.
            shutil.copy2(index, tmp_index)
        env = {**os.environ, "GIT_INDEX_FILE": str(tmp_index)}
        git(root, "add", "-A", env=env)
        return git(root, "write-tree", env=env).strip()


def _excludes(paths: Iterable[str]) -> list[str]:
    return [f":(exclude){p}" for p in paths]


def changed_files(root: Path, a: str, b: str, exclude: Iterable[str] = ()) -> list[str]:
    """Paths that differ between two commits or trees, ignoring ``exclude``."""
    out = git(root, "diff", "--name-only", "--no-renames", "-z", a, b, "--", ".", *_excludes(exclude))
    return [p for p in out.split("\0") if p]


def shortstat(root: Path, a: str, b: str, exclude: Iterable[str] = ()) -> str:
    return git(root, "diff", "--shortstat", a, b, "--", ".", *_excludes(exclude)).strip()


def count_commits(root: Path, a: str, b: str) -> int:
    return int(git(root, "rev-list", "--count", f"{a}..{b}").strip() or 0)


def log_oneline(root: Path, a: str, b: str, limit: int = 10) -> list[str]:
    out = git(root, "log", "--oneline", "--no-decorate", f"-n{limit}", f"{a}..{b}")
    return [line for line in out.splitlines() if line.strip()]


def identity(root: Path) -> str:
    def get(key: str) -> str:
        proc = _run(root, ["config", key])
        return proc.stdout.decode().strip() if proc.returncode == 0 else ""

    name, email = get("user.name"), get("user.email")
    if name and email:
        return f"{name} <{email}>"
    return name or email or "unknown"
