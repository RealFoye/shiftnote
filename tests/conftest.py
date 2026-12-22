from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from shiftnote import scaffold


def py_cmd(code: str) -> str:
    """Cross-platform shell command that runs a short Python snippet (works in POSIX sh and Windows cmd.exe)."""
    assert '"' not in code, "use single quotes inside py_cmd snippets for cmd.exe compatibility"
    return f'"{sys.executable}" -c "{code}"'


def toml_str(value: str) -> str:
    """Encode a string as a TOML basic string (safely escaping Windows backslashes and double quotes)."""
    return json.dumps(value)


CMD_OK = py_cmd("import os, sys; sys.exit(0 if os.path.isfile('ok') else 1)")
CMD_ENV = py_cmd("import os, sys; sys.exit(0 if os.environ.get('SHIFTNOTE_TEST_ENV') != 'broken' else 1)")
CMD_TRUE = py_cmd("pass")
CMD_FALSE = py_cmd("import sys; sys.exit(1)")


def touch_cmd(filename: str) -> str:
    return py_cmd(f"open({filename!r}, 'w').close()")


def exit_cmd(code: int, message: str = "") -> str:
    if message:
        return py_cmd(f"import sys; print({message!r}); sys.exit({code})")
    return py_cmd(f"import sys; sys.exit({code})")


def sleep_cmd(seconds: float) -> str:
    return py_cmd(f"import time; time.sleep({seconds})")


def minimal_path(extra: Path | None = None) -> str:
    """A minimal PATH with git available but without any real shiftnote installed, on POSIX and Windows."""
    parts: list[str] = [str(extra)] if extra is not None else []
    if os.name == "nt":
        sysroot = os.environ.get("SystemRoot") or r"C:\Windows"
        parts.append(str(Path(sysroot) / "System32"))
        git_bin = shutil.which("git")
        if git_bin:
            git_dir = str(Path(git_bin).parent)
            if git_dir not in parts:
                parts.append(git_dir)
        return os.pathsep.join(parts)
    parts.extend(["/usr/bin", "/bin"])
    return os.pathsep.join(parts)


def write_shiftnote_shim(bin_dir: Path, *, mode: str = "real", echo_text: str | None = None) -> Path:
    """Write a cross-platform `shiftnote` executable shim inside ``bin_dir``."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        cmd = bin_dir / "shiftnote.cmd"
        if mode == "real":
            cmd.write_text(f'@echo off\r\n"{sys.executable}" -m shiftnote %*\r\n', encoding="utf-8")
        elif mode == "echo":
            assert echo_text is not None
            cmd.write_text(f"@echo off\r\necho {echo_text}\r\n", encoding="utf-8")
        elif mode == "noop":
            cmd.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        else:
            raise ValueError(mode)
        return cmd
    cmd = bin_dir / "shiftnote"
    if mode == "real":
        cmd.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m shiftnote "$@"\n', encoding="utf-8")
    elif mode == "echo":
        assert echo_text is not None
        cmd.write_text(f'#!/bin/sh\necho "{echo_text}"\n', encoding="utf-8")
    elif mode == "noop":
        cmd.write_text("#!/bin/sh\n", encoding="utf-8")
    else:
        raise ValueError(mode)
    cmd.chmod(0o755)
    return cmd


def set_home(monkeypatch, path: Path) -> None:
    """Point Path.home() and ~ expansion at ``path`` on both POSIX and Windows."""
    monkeypatch.setenv("HOME", str(path))
    if os.name == "nt":
        monkeypatch.setenv("USERPROFILE", str(path))


CONFIG = f"""\
[[check]]
name = "ok"
run = {toml_str(CMD_OK)}

[[check]]
name = "env"
run = {toml_str(CMD_ENV)}

[goals]
lock = true

[protect]
files = ["tests/acceptance/*"]
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace"
    ).stdout


def commit_all(root: Path, message: str = "wip") -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--no-verify", "-m", message)
    return git(root, "rev-parse", "HEAD").strip()


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch, tmp_path):
    # Keep the developer's global git config (hooks, signing, templates) out of the tests.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("SHIFTNOTE_ALLOW_GOAL_EDITS", raising=False)
    monkeypatch.delenv("SHIFTNOTE_TEST_ENV", raising=False)
    # And the developer's own agent settings: global hooks read and write ~/.claude, ~/.codex, ~/.gemini
    # and ~/.config/shiftnote, so every test gets an empty home of its own.
    home = tmp_path / "home"
    home.mkdir()
    set_home(monkeypatch, home)
    for var in (
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "CLAUDE_CONFIG_DIR",
        "CODEX_HOME",
        "SHIFTNOTE_HOOK_SCOPE",
        "SHIFTNOTE_LOCAL_STORAGE",
        "SHIFTNOTE_ENV",
        "SHIFTNOTE_READ_ONLY",
        "SHIFTNOTE_LOCK_TIMEOUT",
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def repo(tmp_path) -> Path:
    """An initialised project with one passing check, a protected acceptance test, and one commit."""
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Tester")
    git(root, "config", "user.email", "tester@example.com")
    (root / "src.txt").write_text("v1\n", encoding="utf-8")
    (root / "ok").write_text("", encoding="utf-8")
    (root / "tests" / "acceptance").mkdir(parents=True)
    (root / "tests" / "acceptance" / "test_a.py").write_text("assert True\n", encoding="utf-8")
    scaffold.init(root)
    (root / ".shiftnote" / "config.toml").write_text(CONFIG, encoding="utf-8")
    commit_all(root, "init")
    return root


@pytest.fixture
def in_repo(repo, monkeypatch) -> Path:
    monkeypatch.chdir(repo)
    return repo


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def append_handoff(root: Path, line: str) -> None:
    path = root / "HANDOFF.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("## Next steps\n", f"## Next steps\n\n- {line}\n", 1),
        encoding="utf-8",
    )


def venv_bin() -> str:
    return str(Path(sys.executable).parent)


def set_config(root: Path, **tables: str) -> None:
    """Append extra TOML tables to the fixture config, e.g. set_config(repo, handoff='require_update = "never"')."""
    config = root / ".shiftnote" / "config.toml"
    text = config.read_text(encoding="utf-8")
    for name, body in tables.items():
        text += f"\n[{name}]\n{body}\n"
    config.write_text(text, encoding="utf-8")


def unlock_goals(root: Path) -> None:
    config = root / ".shiftnote" / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("lock = true", "lock = false"), encoding="utf-8")
