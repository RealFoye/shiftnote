"""What differs on Windows: line endings, shells, code pages, paths and files that are in use.

Most of it is checked on every OS by standing in for the Windows part. The tests that only mean something on
Windows itself (such as running a line through cmd.exe) run in the windows-latest CI jobs.
"""

from __future__ import annotations

import json
import locale
import os
import subprocess
import sys

import pytest
from conftest import append_handoff, commit_all, git, minimal_path, write

from shiftnote import cli, util
from shiftnote.agents import ADAPTERS
from shiftnote.checks import _unavailable_reason
from shiftnote.config import load_config
from shiftnote.doctor import diagnose, render
from shiftnote.evidence import local_commands, run_and_record
from shiftnote.goals import approve, checks_trusted_for_repo, diff_goals
from shiftnote.hooks import _command_dir, _export_session, run_hook
from shiftnote.install import claude_code_hooks, install_claude_code, install_git_hook
from shiftnote.record import read_fresh_state, save
from shiftnote.scaffold import init
from shiftnote.session import current_session
from shiftnote.user import config_trusted, load_user_config, trust_config, trusted_config_hash


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(util, "WINDOWS", True)


@pytest.fixture
def crlf_clone(repo, tmp_path):
    """An approved and saved project, cloned the way Git for Windows does by default."""
    approve(repo, load_config(repo), "first", by="Tester")
    save(repo, load_config(repo))
    commit_all(repo, "approved and saved")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "-c", "core.autocrlf=true", str(repo), str(clone))
    git(clone, "config", "user.name", "Tester")
    git(clone, "config", "user.email", "tester@example.com")
    assert b"\r\n" in (clone / "GOALS.md").read_bytes()
    return clone


# --- line endings ------------------------------------------------------------------------


def test_a_crlf_checkout_is_not_a_change(crlf_clone):
    cfg = load_config(crlf_clone)
    assert diff_goals(crlf_clone, cfg).unchanged
    assert checks_trusted_for_repo(crlf_clone, cfg)[0]
    assert read_fresh_state(crlf_clone, retries=0)[2] is None


def test_real_changes_in_a_crlf_checkout_are_still_caught(crlf_clone):
    cfg = load_config(crlf_clone)
    goals = crlf_clone / "GOALS.md"
    goals.write_bytes(goals.read_bytes() + b"- one more\r\n")
    append_handoff(crlf_clone, "one more")
    assert diff_goals(crlf_clone, cfg).modified == ["GOALS.md"]
    assert "does not match" in read_fresh_state(crlf_clone, retries=0)[2]

    # Approved from the CRLF file on disk, compared with the LF content git stages: still the same goals.
    approve(crlf_clone, cfg, "more", by="Tester")
    git(crlf_clone, "add", "-A")
    assert diff_goals(crlf_clone, cfg, staged=True).unchanged


def test_digests_saved_before_0_5_1_still_match(crlf_clone):
    cfg = load_config(crlf_clone)
    path = crlf_clone / ".shiftnote/approved.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["files"] = {rel: util.sha256((crlf_clone / rel).read_bytes()) for rel in record["files"]}
    path.write_text(json.dumps(record), encoding="utf-8")
    assert diff_goals(crlf_clone, cfg).unchanged


def test_text_digest_leaves_binary_files_alone():
    assert util.text_digest(b"a\r\nb") == util.text_digest(b"a\nb")
    assert util.text_digest(b"\0a\r\nb") != util.text_digest(b"\0a\nb")
    assert not util.digest_matches(None, util.sha256(b""))


def test_trust_survives_a_change_of_line_endings(repo):
    trust_config(repo)
    before = trusted_config_hash(repo)
    config = repo / ".shiftnote/config.toml"
    config.write_bytes(config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert config_trusted(repo)
    trust_config(repo)
    assert trusted_config_hash(repo) == before
    trust_config(repo, util.sha256(config.read_bytes()))  # a raw digest, as 0.5.0 saved it
    assert config_trusted(repo)
    config.write_bytes(config.read_bytes() + b"# edited\r\n")
    assert not config_trusted(repo)


def test_new_files_have_lf_line_endings(tmp_path, monkeypatch):
    root = tmp_path / "new"
    root.mkdir()
    git(root, "init", "-q")
    init(root)
    install_claude_code(root)
    install_git_hook(root)
    save(root, load_config(root))
    env_file = tmp_path / "env"
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(env_file))
    _export_session({"key": "abc"})
    assert env_file.read_bytes() == b"export SHIFTNOTE_SESSION=abc\n"
    written = ["AGENTS.md", "CLAUDE.md", "GOALS.md", "HANDOFF.md", ".claude/settings.json", ".git/hooks/pre-commit"]
    written += [".shiftnote/.gitignore", ".shiftnote/config.toml", ".shiftnote/status.json"]
    assert [rel for rel in written if b"\r" in (root / rel).read_bytes()] == []


def test_files_people_edit_keep_their_line_endings(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "AGENTS.md").write_bytes(b"# Rules\r\n\r\nBe kind.\r\n")
    (tmp_path / "CLAUDE.md").write_bytes(b"# Mine\r\n")
    write(tmp_path, ".claude/settings.json", "")
    (tmp_path / ".claude/settings.json").write_bytes(b'{\r\n  "model": "opus"\r\n}\r\n')
    init(tmp_path)
    install_claude_code(tmp_path)
    for rel in ("AGENTS.md", "CLAUDE.md", ".claude/settings.json"):
        data = (tmp_path / rel).read_bytes()
        assert b"shiftnote" in data or b"@AGENTS.md" in data
        assert data.count(b"\n") == data.count(b"\r\n"), rel


def test_an_evidence_patch_applies_to_the_code_it_was_taken_from(repo):
    write(repo, "src.txt", "v2\n")
    _, rec = run_and_record(repo, current_session(repo), f'"{sys.executable}" -c "pass"', cwd=repo)
    git(repo, "checkout", "-q", "src.txt")
    git(repo, "apply", rec["patch"])
    assert (repo / "src.txt").read_text(encoding="utf-8") == "v2\n"


def test_git_can_run_the_pre_commit_hook(repo, monkeypatch):
    """Without shiftnote on the PATH, the hook gets to its last line, so sh could read all of it."""
    install_git_hook(repo)
    write(repo, "src.txt", "v2\n")
    git(repo, "add", "-A")
    monkeypatch.setenv("PATH", minimal_path())
    proc = subprocess.run(["git", "commit", "-m", "x"], cwd=repo, capture_output=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert "skipping the goal-layer check" in proc.stderr


def test_doctor_reports_a_pre_commit_hook_that_sh_cannot_read(repo):
    install_git_hook(repo)
    hook = repo / ".git/hooks/pre-commit"
    assert "CRLF" not in render(diagnose(repo))[0]
    hook.write_bytes(hook.read_bytes().replace(b"\n", b"\r\n"))
    assert "pre-commit check has CRLF line endings" in render(diagnose(repo))[0]
    install_git_hook(repo)
    assert b"\r" not in hook.read_bytes()


# --- byte order marks, which Windows PowerShell 5.1 and some editors add -----------------


def test_a_byte_order_mark_is_ignored(repo, tmp_path):
    bom = b"\xef\xbb\xbf"
    for rel in (".shiftnote/config.toml", "HANDOFF.md", "GOALS.md"):
        (repo / rel).write_bytes(bom + (repo / rel).read_bytes())
    assert [c.name for c in load_config(repo).checks] == ["ok", "env"]
    text = read_fresh_state(repo, retries=0)[1]
    assert text and not text.startswith("\ufeff")

    user = tmp_path / "user.toml"
    user.write_bytes(bom + b'[global]\nlang = "zh"\n')
    assert load_user_config(user).lang == "zh"

    (repo / ".claude").mkdir()
    (repo / ".claude/settings.json").write_bytes(bom + b'{"model": "opus"}')
    install_claude_code(repo)
    assert json.loads((repo / ".claude/settings.json").read_text(encoding="utf-8"))["model"] == "opus"


def test_a_hook_payload_with_a_byte_order_mark_is_read(repo):
    payload = {"session_id": "s1", "cwd": str(repo), "source": "startup"}
    out = run_hook("claude-code", "session-start", "\ufeff" + json.dumps(payload))
    assert out is not None and "shiftnote brief" in out


# --- shells ------------------------------------------------------------------------------


def test_commands_of_the_powershell_tool_are_recorded(repo):
    """Claude Code's PowerShell tool has its own name, which a matcher of `Bash` alone doesn't match."""
    hooks = claude_code_hooks(None)
    for event in ("PostToolUse", "PostToolUseFailure"):
        assert {"Bash", "PowerShell"} <= set(hooks[event][0]["matcher"].split("|"))
    base = {"session_id": "ps", "cwd": str(repo), "tool_name": "PowerShell", "tool_input": {"command": "pytest -q"}}
    run_hook("claude-code", "post-tool-use", json.dumps({**base, "tool_response": {"stdout": "3 passed"}}))
    run_hook("claude-code", "post-tool-use-failure", json.dumps({**base, "error": "Exit code 2\nboom"}))
    assert [(c["command"], c["exit_code"]) for c in local_commands(repo)] == [("pytest -q", 0), ("pytest -q", 2)]


@pytest.mark.parametrize(
    "command",
    [
        "cd {} && pytest",
        'cd /d "{}" && pytest',
        "chdir {}; pytest",
        "Set-Location '{}'; pytest",
        'Set-Location -LiteralPath "{}"; pytest',
        "sl -Path {}; pytest",
    ],
)
def test_the_folder_a_command_changes_to(tmp_path, command):
    target = tmp_path / "proj"
    assert _command_dir(command.format(target), tmp_path) == target


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/c/Users/me/proj", "c:/Users/me/proj"),
        ("/cygdrive/d/work", "d:/work"),
        ("/d", "d:/"),
        ("/code/proj", "/code/proj"),
        ("C:\\Users\\me", "C:\\Users\\me"),
        ("src/a.py", "src/a.py"),
    ],
)
def test_git_bash_paths(raw, expected):
    assert util.windows_path(raw) == expected


def test_git_bash_paths_are_only_converted_on_windows(windows, monkeypatch):
    payload = {"cwd": "/c/proj"}
    assert ADAPTERS["claude-code"].parse("stop", payload).cwd.as_posix() == "c:/proj"
    monkeypatch.setattr(util, "WINDOWS", False)
    assert ADAPTERS["claude-code"].parse("stop", payload).cwd.as_posix() == "/c/proj"


@pytest.mark.parametrize(
    ("parts", "line"),
    [
        (["pytest", "-q"], "pytest -q"),
        ([".venv/Scripts/python", "-m", "pytest", "tests/a.py"], ".venv\\Scripts\\python -m pytest tests/a.py"),
        (["python", "-c", "print(1>2)"], "python -c print(1^>2)"),
        (["python", "-c", "print(1 > 2)"], 'python -c "print(1 > 2)"'),
        (["echo", "a&b", "c|d", "e^f"], "echo a^&b c^|d e^^f"),
        (["python", "-c", 'print("a>b" > "c")'], 'python -c "print(\\"a^>b\\" > \\"c\\")"'),
    ],
)
def test_arguments_survive_cmd_exe(parts, line):
    assert cli._cmd_exe_join(parts) == line


@pytest.mark.skipif(os.name != "nt", reason="needs cmd.exe")
@pytest.mark.parametrize("arg", ["1>2", "a&b", "a|b", "a^b", 'say "a>b" & c', "plain", "two words", 'x"y>z'])
def test_cmd_exe_passes_arguments_on_unchanged(arg):
    line = cli._cmd_exe_join([sys.executable, "-c", "import sys; print(sys.argv[1])", arg])
    proc = subprocess.run(line, shell=True, capture_output=True, encoding="utf-8")
    assert (proc.returncode, proc.stdout.strip()) == (0, arg), proc.stderr


# --- code pages --------------------------------------------------------------------------


def test_output_in_the_system_code_page_is_readable(windows, monkeypatch):
    monkeypatch.setattr(locale, "getencoding", lambda: "gbk")
    mixed = "测试通过\r\n".encode("gbk") + "用时 1 秒\n".encode()
    assert util.decode_output(mixed) == "测试通过\r\n用时 1 秒\n"
    monkeypatch.setattr(util, "WINDOWS", False)
    assert "\ufffd" in util.decode_output(mixed)


@pytest.mark.parametrize(
    "message",
    [
        "'foo' 不是内部或外部命令，也不是可运行的程序\n或批处理文件。",
        "系统找不到指定的路径。",
        "無法辨識 'foo' 詞彙是否為 Cmdlet、函數、指令檔或可執行程式的名稱。",
        "无法将“foo”项识别为 cmdlet、函数、脚本文件或可运行程序的名称。",
    ],
)
def test_a_missing_command_is_unavailable_on_chinese_windows(message):
    assert _unavailable_reason(1, message) is not None


# --- files another process has open ------------------------------------------------------


def _refuse(times, real):
    """``real``, after refusing access ``times`` times, as Windows does while another process has the file."""
    left = [times]

    def call(*args, **kwargs):
        if left[0] > 0:
            left[0] -= 1
            raise PermissionError(13, "Access is denied")
        return real(*args, **kwargs)

    return call


def test_a_busy_file_is_retried_on_windows(tmp_path, windows, monkeypatch):
    path = tmp_path / "busy" / "a.json"
    util.write_json(path, {"v": 1})
    monkeypatch.setattr(util.os, "replace", _refuse(3, os.replace))
    util.write_json(path, {"v": 2})
    assert util.load_json(path) == {"v": 2}
    assert [p.name for p in path.parent.iterdir()] == ["a.json"]


def test_a_file_that_stays_busy_is_an_error(tmp_path, windows, monkeypatch):
    monkeypatch.setattr(util, "BUSY_SECONDS", 0.05)
    monkeypatch.setattr(util.os, "replace", _refuse(10**9, os.replace))
    with pytest.raises(PermissionError):
        util.write_json(tmp_path / "busy" / "a.json", {})
    assert list((tmp_path / "busy").iterdir()) == []


def test_a_lock_that_is_being_deleted_is_waited_for_on_windows(tmp_path, windows, monkeypatch):
    monkeypatch.setattr(util.os, "open", _refuse(3, os.open))
    path = tmp_path / ".lock"
    with util.file_lock(path) as lock:
        assert lock.acquired and path.exists()
    assert not path.exists()


def test_a_lock_held_for_long_is_still_waited_for_while_it_is_deleted(tmp_path, windows, monkeypatch):
    """The wait for a lock being deleted starts when access is first refused, not when the lock was first tried."""
    monkeypatch.setattr(util, "BUSY_SECONDS", 0.1)
    path, real = tmp_path / ".lock", os.open
    answers = [FileExistsError(17, "File exists")] * 5 + [PermissionError(13, "Access is denied")]

    def busy(*args, **kwargs):
        if answers:
            raise answers.pop(0)
        return real(*args, **kwargs)

    monkeypatch.setattr(util.os, "open", busy)
    with util.file_lock(path) as lock:
        assert lock.acquired


def test_a_lock_that_cannot_be_created_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "BUSY_SECONDS", 0.05)
    real = os.open
    for on_windows in (True, False):
        monkeypatch.setattr(util, "WINDOWS", on_windows)
        monkeypatch.setattr(util.os, "open", _refuse(10**9, real))
        with util.file_lock(tmp_path / ".lock") as lock:
            assert not lock.acquired and "cannot create lock" in lock.reason
