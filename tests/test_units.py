import os
import time

import pytest
from conftest import CMD_TRUE, exit_cmd, py_cmd, sleep_cmd

from shiftnote.checks import run_check
from shiftnote.config import Check, ConfigError, parse_config
from shiftnote.handoff import entries, parse_sections
from shiftnote.scaffold import BLOCK_END, BLOCK_START, upsert_block

# --- checks ------------------------------------------------------------------------------


def test_pass_fail_and_output_tail(tmp_path):
    assert run_check(tmp_path, Check("t", CMD_TRUE)).passed
    result = run_check(tmp_path, Check("f", exit_cmd(3, "boom")))
    assert result.status == "fail" and result.exit_code == 3 and result.output_tail == "boom"


def test_timeout_kills_the_command(tmp_path):
    start = time.monotonic()
    result = run_check(tmp_path, Check("slow", sleep_cmd(30), timeout=1))
    assert result.status == "timeout" and time.monotonic() - start < 10


def test_checks_get_no_stdin(tmp_path):
    assert run_check(tmp_path, Check("stdin", py_cmd("import sys; sys.stdin.read()"))).passed


# --- config ------------------------------------------------------------------------------


def test_defaults():
    cfg = parse_config('[[check]]\nname = "a"\nrun = "true"\n')
    assert cfg.checks[0].when == ("brief", "save") and cfg.checks[0].timeout == 300
    assert cfg.protect == () and cfg.require_update == "on-commit"


@pytest.mark.parametrize(
    "text",
    [
        '[[check]]\nname = "a"\nrun = "x"\n[[check]]\nname = "a"\nrun = "y"\n',
        '[[check]]\nname = "a"\nrun = ""\n',
        '[[check]]\nname = "a"\nrun = "x"\nwhen = ["later"]\n',
        '[[check]]\nname = "a"\nrun = "x"\ntimeout = 0\n',
        '[[check]]\nname = "a"\nrun = "x"\ntimeout = true\n',
        "[protect]\nfiles = [1]\n",
        '[handoff]\nrequire_update = "sometimes"\n',
        "not toml = = =",
    ],
)
def test_invalid_configs(text):
    with pytest.raises(ConfigError):
        parse_config(text)


# --- HANDOFF.md parsing ------------------------------------------------------------------


def test_sections_in_both_languages():
    en = parse_sections("# Handoff\n## Blockers\n- CI is red\n## Next steps\n<!-- hint -->\n- ship\n## Other\n- x\n")
    assert en == {"blockers": "- CI is red", "next": "- ship"}
    zh = parse_sections("# 交接记录\n## 当前卡点\n- 卡在 A\n## 决策（为什么这样做）\n- 用 X\n## 目标修改提议\n")
    assert zh == {"blockers": "- 卡在 A", "decisions": "- 用 X", "proposals": ""}


def test_entries_keep_continuation_lines():
    body = "- first\n  detail\n\n- second\n1. third\nloose text\n"
    assert entries(body) == ["- first\n  detail", "- second", "1. third"]


# --- AGENTS.md block ---------------------------------------------------------------------


def test_upsert_block_replaces_in_place():
    once = upsert_block("# Rules\n\nkeep me\n", "v1")
    assert once == f"# Rules\n\nkeep me\n\n{BLOCK_START}\nv1\n{BLOCK_END}\n"
    twice = upsert_block(once + "\ntrailing\n", "v2")
    assert "v1" not in twice and "v2" in twice and twice.endswith("trailing\n")
    assert upsert_block("", "v1") == f"{BLOCK_START}\nv1\n{BLOCK_END}\n"


# --- v0.2: config, adapters, install --------------------------------------------------------


def test_new_config_keys():
    cfg = parse_config("[handoff]\nremind_after_turns = 0\n[goals]\nlock = true\n")
    assert cfg.remind_after_turns == 0 and cfg.lock_goals is True
    assert parse_config("").lock_goals is False and parse_config("").remind_after_turns == 10
    with pytest.raises(ConfigError):
        parse_config('[goals]\nlock = "yes"\n')
    with pytest.raises(ConfigError):
        parse_config("[handoff]\nremind_after_turns = -1\n")


def test_adapter_helpers(tmp_path):
    from shiftnote.agents import _exit_from_text, model_from_transcript, paths_from_patch

    patch = "*** Begin Patch\n*** Update File: a.py\n*** Add File: b/c.py\n*** Delete File: d.md\n*** End Patch"
    assert paths_from_patch(patch) == ["a.py", "b/c.py", "d.md"]
    assert _exit_from_text("Exit code: 2\nboom") == 2
    assert _exit_from_text("Process exited with code 7") == 7
    assert _exit_from_text("exit status 1") == 1
    assert _exit_from_text("all good") is None
    transcript = tmp_path / "t.jsonl"
    transcript.write_text('{"message":{"model":"claude-sonnet-5-5"}}\n{"message":{"model":"claude-opus-5-5"}}\n')
    assert model_from_transcript(str(transcript)) == "claude-opus-5-5"
    assert model_from_transcript(str(tmp_path / "missing")) is None


def test_install_codex_and_antigravity(tmp_path):
    import json

    from shiftnote.install import install_antigravity, install_codex

    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents/hooks.json").write_text(json.dumps({"my-linter": {"PostToolUse": []}}))
    install_antigravity(tmp_path)
    install_antigravity(tmp_path)
    data = json.loads((tmp_path / ".agents/hooks.json").read_text())
    assert set(data) == {"my-linter", "shiftnote"}
    assert "shiftnote hook antigravity stop" in data["shiftnote"]["Stop"][0]["command"]
    assert "PreToolUse" not in data["shiftnote"]

    install_codex(tmp_path)
    install_codex(tmp_path)
    hooks = json.loads((tmp_path / ".codex/hooks.json").read_text(encoding="utf-8"))["hooks"]
    expected_matcher = (
        "Bash|command_execution|apply_patch|Edit|Write" if os.name == "nt" else "Bash|apply_patch|Edit|Write"
    )
    assert [g["matcher"] for g in hooks["PostToolUse"]] == [expected_matcher]
    assert "shiftnote hook codex pre-tool-use" in hooks["PreToolUse"][0]["hooks"][0]["command"]


def test_sections_include_rejected_and_findings():
    zh = parse_sections("## 否决的方案\n- Redis\n## 发现与产物\n- doc at x\n")
    assert zh == {"rejected": "- Redis", "findings": "- doc at x"}
    en = parse_sections("## Rejected\n- Redis\n## Findings\n- doc at x\n")
    assert en == zh


def test_snapshot_sees_same_second_same_size_edits(tmp_path):
    """Regression: copying the index with a fresh mtime made git trust stale stats (racy git)."""
    import subprocess
    import time

    from shiftnote.gitutil import snapshot_tree

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    time.sleep(1.01 - time.time() % 1)  # start just after a second boundary
    (tmp_path / "src.txt").write_text("v1\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
    (tmp_path / "src.txt").write_text("v2\n")  # same size, same second as the commit
    time.sleep(1.1)  # the snapshot happens a second later
    assert snapshot_tree(tmp_path) != git("rev-parse", "HEAD^{tree}").strip()


def test_snapshot_when_git_dir_is_read_only(tmp_path, monkeypatch):
    """Codex's workspace-write sandbox makes .git read-only; snapshots and diffs against them must still work."""
    import subprocess

    from shiftnote import gitutil
    from shiftnote.gitutil import changed_files, snapshot_tree

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    (tmp_path / "a.txt").write_text("v1\n", encoding="utf-8")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
    (tmp_path / "a.txt").write_text("v2\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("new\n", encoding="utf-8")

    objects = tmp_path / ".git" / "objects"
    if os.name == "posix":
        dirs = [objects, *(p for p in objects.rglob("*") if p.is_dir())]
        for d in dirs:
            d.chmod(0o555)
        try:
            before = sorted(p.name for p in objects.rglob("*"))
            tree = snapshot_tree(tmp_path)
            assert sorted(p.name for p in objects.rglob("*")) == before
            assert changed_files(tmp_path, "HEAD", tree) == ["a.txt", "b.txt"]
        finally:
            for d in dirs:
                d.chmod(0o755)
    else:
        # Windows NTFS ignores directory chmod(0o555); simulate a read-only .git error on the initial add.
        orig_git = gitutil.git

        def fail_unredirected_add(root, *args, env=None):
            if args and args[0] == "add" and (not env or "GIT_OBJECT_DIRECTORY" not in env):
                raise gitutil.GitError("simulated read-only .git/objects")
            return orig_git(root, *args, env=env)

        monkeypatch.setattr(gitutil, "git", fail_unredirected_add)
        before = sorted(p.name for p in objects.rglob("*"))
        tree = snapshot_tree(tmp_path)
        assert sorted(p.name for p in objects.rglob("*")) == before
        assert changed_files(tmp_path, "HEAD", tree) == ["a.txt", "b.txt"]
    assert os.listdir(tmp_path / ".shiftnote" / "local" / "objects")
    assert snapshot_tree(tmp_path) == tree


def test_codex_tool_results_in_the_shapes_seen_in_practice():
    import json

    from shiftnote.agents import tool_result

    inner = [
        {
            "status": "fulfilled",
            "value": {"chunk_id": "554fe4", "exit_code": 1, "output": "1 file would be reformatted"},
        }
    ]
    # The shape Codex shows the model: text items, the result JSON inside the second one.
    items = [{"type": "input_text", "text": "Script completed\nWall time 0.2 seconds\nOutput:\n"},
             {"type": "input_text", "text": json.dumps(inner)}]  # fmt: skip
    assert tool_result(items) == (1, "1 file would be reformatted")
    # The same flattened into one string.
    assert tool_result("Script completed\nOutput:\n" + json.dumps(inner)) == (1, "1 file would be reformatted")
    # A command still running in a background session has no exit code yet.
    assert tool_result('{"chunk_id": "c37c0a", "session_id": 30441, "output": ""}')[0] is None
    assert tool_result({"exit_code": 0, "stdout": "ok"}) == (0, "ok")
    assert tool_result("Exit code: 2\nboom")[0] == 2


# --- round two of real use: exit codes as the agents actually report them -----------------


def test_antigravity_exit_code_comes_from_the_result_text():
    from shiftnote.agents import antigravity_result

    failed = (
        "Created At: 2026-12-10T14:17:10+08:00\nCompleted At: 2026-12-10T14:17:13+08:00\n"
        "Command exited with code 128.\n\nCommand output:\nfatal: Unable to create '.git/index.lock'\r\n"
    )
    assert antigravity_result(failed, "") == (128, "fatal: Unable to create '.git/index.lock'")
    assert antigravity_result("Command exited with code 0.\n\nNo output from the command.", "")[0] == 0
    assert antigravity_result("", "exit status 2") == (2, "exit status 2")
    assert antigravity_result("Command is still running in the background.", "")[0] is None  # unknown, not success


def test_codex_exit_code_comes_from_its_rollout(tmp_path):
    import json

    from shiftnote.agents import ADAPTERS, codex_exit_from_rollout

    rollout = tmp_path / "rollout.jsonl"
    events = [
        {"type": "event_msg", "payload": {"type": "item_completed",
                                          "item": {"type": "CommandExecution", "id": "exec-1", "exit_code": 4}}},
        {"type": "event_msg", "payload": {"type": "item_completed",
                                          "item": {"type": "CommandExecution", "id": "exec-2", "exit_code": 0}}},
    ]  # fmt: skip
    rollout.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    assert codex_exit_from_rollout(str(rollout), "exec-1") == 4
    assert codex_exit_from_rollout(str(rollout), "exec-9", tries=1) is None
    assert codex_exit_from_rollout(str(tmp_path / "missing.jsonl"), "exec-1") is None
    # The hook payload of Codex 0.175.0: plain output text, no exit code.
    payload = {
        "session_id": "s",
        "transcript_path": str(rollout),
        "tool_name": "Bash",
        "tool_use_id": "exec-1",
        "tool_input": {"command": "pytest -q tests/missing.py"},
        "tool_response": "ERROR: file not found",
    }
    inp = ADAPTERS["codex"].parse("post-tool-use", payload)
    assert (inp.exit_code, inp.output) == (4, "ERROR: file not found")


def test_stop_message_shows_first_line_of_commands(repo):
    from shiftnote.evidence import record_command
    from shiftnote.hooks import stop_message
    from shiftnote.session import Identity, current_session

    cur = current_session(repo, Identity("claude-code", "s1"))
    record_command(repo, cur, command="python3 - <<'EOF'\nprint(1)\nEOF", exit_code=0, output="", source="t")
    message = stop_message(repo, cur, "why", optional=False)
    assert "exit 0  python3 - <<'EOF' ..." in message and "print(1)" not in message


@pytest.mark.skipif(os.name == "nt", reason="POSIX sh -c shared hook wrapper")
def test_shared_hooks_find_shiftnote_or_do_nothing(tmp_path):
    import subprocess

    from shiftnote.install import claude_code_hooks

    command = claude_code_hooks(None, windows=False)["Stop"][0]["hooks"][0]["command"]
    assert "shiftnote hook claude-code stop" in command
    env = {"PATH": "/usr/bin:/bin"}  # no shiftnote on PATH
    quiet = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert (quiet.returncode, quiet.stdout, quiet.stderr) == (0, "", "")

    stub = tmp_path / ".venv" / "bin" / "shiftnote"
    stub.parent.mkdir(parents=True)
    stub.write_text('#!/bin/sh\necho "venv shiftnote $*"; cat\n', encoding="utf-8")
    stub.chmod(0o755)
    found = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert found.stdout == "venv shiftnote hook claude-code stop\n{}"

    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / "shiftnote").write_text('#!/bin/sh\necho "path shiftnote $*"\n', encoding="utf-8")
    (on_path / "shiftnote").chmod(0o755)
    env = {"PATH": f"{on_path}{os.pathsep}/usr/bin:/bin"}
    preferred = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert preferred.stdout == "path shiftnote hook claude-code stop\n"


def test_windows_hook_generation_recognition_and_helpers(tmp_path):
    import json
    import sys

    from shiftnote.agents import ADAPTERS
    from shiftnote.checks import _unavailable_reason
    from shiftnote.install import (
        GLOBAL,
        _command,
        _is_ours,
        _remove_ours_file,
        claude_code_hooks,
        codex_hooks,
        find_venv_shiftnote,
        global_hook_command,
        has_global_hooks,
        hook_command,
        is_global_hook,
    )
    from shiftnote.scaffold import config_text, detect_test_command

    # Windows hook commands avoid POSIX `sh -c` and `env`.
    win_global = global_hook_command("hook claude-code stop", windows=True)
    assert win_global == "shiftnote hook claude-code stop --global"
    assert _is_ours({"command": win_global})
    assert is_global_hook(win_global)

    win_shared = hook_command(None, "hook codex session-start", windows=True)
    assert win_shared == "shiftnote hook codex session-start"
    assert _is_ours({"command": win_shared})
    assert not is_global_hook(win_shared)

    win_local = _command(True, windows=True)
    assert win_local == f'"{sys.executable}" -m shiftnote'
    assert _is_ours({"command": f"{win_local} hook claude-code stop"})

    # Codex Windows hooks include command_execution while POSIX preserves its existing matcher.
    assert codex_hooks(GLOBAL, windows=True)["PostToolUse"][0]["matcher"] == (
        "Bash|command_execution|apply_patch|Edit|Write"
    )
    assert codex_hooks(GLOBAL, windows=False)["PostToolUse"][0]["matcher"] == "Bash|apply_patch|Edit|Write"
    inp = ADAPTERS["codex"].parse(
        "post-tool-use",
        {
            "session_id": "win-1",
            "tool_name": "command_execution",
            "tool_input": {"command": "pytest -q"},
            "tool_response": '{"exit_code": 0, "output": "ok"}',
        },
    )
    assert (inp.tool_kind, inp.command, inp.exit_code, inp.output) == ("shell", "pytest -q", 0, "ok")

    # has_global_hooks and _remove_ours_file handle Windows hooks cleanly while preserving third-party hooks.
    settings = tmp_path / "settings.json"
    hooks_data = claude_code_hooks(GLOBAL, windows=True)
    hooks_data["Stop"].insert(0, {"hooks": [{"type": "command", "command": "other-tool stop"}]})
    settings.write_text(json.dumps({"hooks": hooks_data}, indent=2), encoding="utf-8")
    assert has_global_hooks("claude-code", settings)
    assert _remove_ours_file(settings, "settings.json")
    remaining = json.loads(settings.read_text(encoding="utf-8"))["hooks"]
    assert list(remaining) == ["Stop"]
    assert remaining["Stop"] == [{"hooks": [{"type": "command", "command": "other-tool stop"}]}]
    assert not has_global_hooks("claude-code", settings)

    # .venv\Scripts\python.exe and shiftnote.exe detection + valid TOML backslash escaping.
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    win_scripts = tmp_path / ".venv" / "Scripts"
    win_scripts.mkdir(parents=True)
    (win_scripts / "python.exe").write_text("", encoding="utf-8")
    (win_scripts / "shiftnote.exe").write_text("", encoding="utf-8")
    assert find_venv_shiftnote(tmp_path, windows=True) == ".venv/Scripts/shiftnote.exe"
    guessed = detect_test_command(tmp_path)
    assert guessed == r".venv\Scripts\python.exe -m pytest -q"
    parsed = parse_config(config_text(guessed))
    assert parsed.checks[0].run == r".venv\Scripts\python.exe -m pytest -q"

    # Windows missing-command detection.
    assert _unavailable_reason(1, "'foo' is not recognized as an internal or external command") is not None
    assert _unavailable_reason(1, "The term 'foo' is not recognized as the name of a cmdlet") is not None
