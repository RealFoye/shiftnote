from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from shiftnote import scaffold

CONFIG = """\
[[check]]
name = "ok"
run = "test -f ok"

[[check]]
name = "env"
run = 'test "$SHIFTNOTE_TEST_ENV" != "broken"'

[goals]
lock = true

[protect]
files = ["tests/acceptance/*"]
"""


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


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
    monkeypatch.setenv("HOME", str(home))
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
    (root / "src.txt").write_text("v1\n")
    (root / "ok").write_text("")
    (root / "tests" / "acceptance").mkdir(parents=True)
    (root / "tests" / "acceptance" / "test_a.py").write_text("assert True\n")
    scaffold.init(root)
    (root / ".shiftnote" / "config.toml").write_text(CONFIG)
    commit_all(root, "init")
    return root


@pytest.fixture
def in_repo(repo, monkeypatch) -> Path:
    monkeypatch.chdir(repo)
    return repo


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def append_handoff(root: Path, line: str) -> None:
    path = root / "HANDOFF.md"
    path.write_text(path.read_text().replace("## Next steps\n", f"## Next steps\n\n- {line}\n", 1))


def venv_bin() -> str:
    return str(Path(sys.executable).parent)


def set_config(root: Path, **tables: str) -> None:
    """Append extra TOML tables to the fixture config, e.g. set_config(repo, handoff='require_update = "never"')."""
    config = root / ".shiftnote" / "config.toml"
    text = config.read_text()
    for name, body in tables.items():
        text += f"\n[{name}]\n{body}\n"
    config.write_text(text)


def unlock_goals(root: Path) -> None:
    config = root / ".shiftnote" / "config.toml"
    config.write_text(config.read_text().replace("lock = true", "lock = false"))
