"""The privacy check (scripts/check_privacy.py): this repository is clean, and the check finds what it should.

Sample secrets and paths are built by concatenation so that this file does not trip the check itself.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import set_home

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_privacy.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_privacy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_privacy"] = module
    spec.loader.exec_module(module)
    return module


cp = load_checker()


def kinds(text: str) -> list[str]:
    return [hit.kind for hit in cp.scan_text("f.txt", text)]


def test_repository_has_no_private_data():
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(REPO)], capture_output=True, text=True)
    assert proc.returncode == 0, "private data in files git would commit:\n" + proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "text",
    [
        "cd /Us" + "ers/alice/projects/app",
        '"cwd": "/ho' + 'me/bob/work"',
        r"C:\Us" + r"ers\carol\AppData",
        '"C:\\\\Us' + 'ers\\\\dave\\\\x"',
        "C:/Us" + "ers/erin/x",
    ],
)
def test_finds_home_folders(text):
    assert kinds(text) == ["personal path"]


@pytest.mark.parametrize(
    "text",
    [
        "/Us" + "ers/<name>/project",
        "/Us" + "ers/runner/work/shiftnote",  # GitHub Actions on macOS
        "/ho" + "me/user/x",
        "~/.codex/config.toml",
        "/private/tmp/scratch/x.py",
        "src/Users/model.py",
    ],
)
def test_leaves_placeholder_and_relative_paths_alone(text):
    assert kinds(text) == []


def test_finds_emails_but_not_reserved_or_noreply_ones():
    assert kinds("mail me at jane.doe" + "@gmail.com") == ["email"]
    assert kinds("author 1234+someone" + "@users.noreply.github.com") == []
    for safe in ("t" + "@example.com", "x" + "@example.invalid", "y" + "@mail.test", "z" + "@sub.example.org"):
        assert kinds(safe) == [], safe


def test_decorators_and_includes_are_not_emails():
    assert kinds("+@pytest.mark.parametrize") == []
    assert kinds("@AGENTS.md") == []


@pytest.mark.parametrize(
    "secret",
    [
        "sk-" + "ant-api03-" + "Q" * 24,
        "gh" + "p_" + "A1b2C3d4" * 4,
        "AK" + "IA" + "ABCDEFGHIJKLMNOP",
        "AI" + "za" + "SyA-1234567890abcdefghijklmnopqrstu",
        "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
    ],
)
def test_finds_known_key_formats(secret):
    hits = cp.scan_text("f.txt", f"token = {secret}")
    assert hits and hits[0].kind != "high-entropy string"
    assert secret[8:] not in hits[0].show(), "the report must not print the whole key"


def test_finds_random_looking_strings():
    assert kinds("password: " + "q8ZfL2xWv9TbN4mK" + "s7YdR1hJc6GpA3eU") == ["high-entropy string"]


@pytest.mark.parametrize(
    "text",
    [
        "commit 1f2e3d4c5b6a79881f2e3d4c5b6a79881f2e3d4c",  # git ids are hex
        "b/experiments/m2/tasks/t1-memo/repo/CONTRIBUTING",
        "test_codex_tool_results_in_the_shapes_seen_in_practice",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "6f1c2a7e-0b3d-4e8f-9a1b-2c3d4e5f6a7b",
    ],
)
def test_ordinary_long_words_are_not_secrets(text):
    assert kinds(text) == []


def test_allow_list_is_exact():
    allowed = next(iter(cp.ALLOWED))
    assert cp.scan_text("f.txt", allowed) == []
    assert cp.scan_text("f.txt", allowed[:-1] + "Z") != []


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_scans_what_git_would_commit(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("ignored.txt\n")
    (tmp_path / "tracked.txt").write_text("/Us" + "ers/alice/a\n")
    git(tmp_path, "add", "tracked.txt")
    (tmp_path / "untracked.txt").write_text("/Us" + "ers/bob/b\n")
    (tmp_path / "ignored.txt").write_text("/Us" + "ers/carol/c\n")
    (tmp_path / "blob.bin").write_bytes(b"\0/Us" + b"ers/dave/d")
    assert sorted(hit.path for hit in cp.scan(tmp_path)) == ["tracked.txt", "untracked.txt"]


def test_walks_a_folder_without_git(tmp_path):
    (tmp_path / "a.txt").write_text("/Us" + "ers/alice/a\n")
    for skipped in (".venv/lib", "src/pkg.egg-info", "__pycache__", ".shiftnote/local"):
        (tmp_path / skipped).mkdir(parents=True)
        (tmp_path / skipped / "x.txt").write_text("/Us" + "ers/bob/b\n")
    assert [hit.path for hit in cp.scan(tmp_path)] == ["a.txt"]


def test_exit_codes(tmp_path):
    (tmp_path / "clean.txt").write_text("nothing here\n")
    run = [sys.executable, str(SCRIPT), "--root", str(tmp_path)]
    assert subprocess.run(run, capture_output=True).returncode == 0
    (tmp_path / "dirty.txt").write_text("/ho" + "me/alice/x\n")
    proc = subprocess.run(run, capture_output=True, text=True)
    assert proc.returncode == 1 and "dirty.txt:1: personal path" in proc.stdout


def test_private_storage_keeps_fake_secrets_out_of_shared_repo_and_doctor(repo, tmp_path, monkeypatch):
    from shiftnote.doctor import diagnose, render
    from shiftnote.hooks import handle
    from shiftnote.install import install_global
    from shiftnote.review import build_review

    fake_prompt = "PRIVATE_PROMPT_" + "MARKER_9911"
    fake_output = "PRIVATE_OUTPUT_" + "MARKER_8822"
    fake_acct = "acct_" + "SECRET_TOKEN_7733"

    home = tmp_path / "isolated-home"
    home.mkdir()
    set_home(monkeypatch, home)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude-accounts" / fake_acct))
    install_global(["claude-code"], folders=[str(repo)], create=False, storage="private", env_label="isolated")

    payload = {
        "cwd": str(repo),
        "session_id": "priv-1",
        "model": "claude-opus-5-5",
        "prompt": fake_prompt,
        "transcript_path": str(home / fake_acct / "transcript.jsonl"),
    }
    handle("claude-code", "session-start", payload, scope="global")
    handle(
        "claude-code",
        "post-tool-use",
        {
            **payload,
            "tool_name": "Bash",
            "tool_input": {"command": f"echo {fake_output}"},
            "tool_response": {"stdout": fake_output},
        },
        scope="global",
    )
    handle("claude-code", "stop", {**payload, "stop_hook_active": True}, scope="global")

    # Raw private directories must not be created inside the shared repo.
    for subdir in ("commands", "payloads", "sessions", "events", "objects"):
        assert not (repo / ".shiftnote" / "local" / subdir).exists()

    # None of the fake markers may appear in any shared repo file or diagnostic/review output.
    shared_text = "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in repo.rglob("*")
        if p.is_file() and ".git" not in p.parts
    )
    doctor_text, _ = render(diagnose(repo, agent="claude-code"))
    review_text = build_review(repo)
    for marker in (fake_prompt, fake_output, fake_acct):
        assert marker not in shared_text
        assert marker not in doctor_text
        assert marker not in review_text
