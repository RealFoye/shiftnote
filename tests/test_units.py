import time

import pytest

from shiftnote.checks import run_check
from shiftnote.config import Check, ConfigError, parse_config
from shiftnote.handoff import entries, parse_sections
from shiftnote.scaffold import BLOCK_END, BLOCK_START, upsert_block

# --- checks ------------------------------------------------------------------------------


def test_pass_fail_and_output_tail(tmp_path):
    assert run_check(tmp_path, Check("t", "true")).passed
    result = run_check(tmp_path, Check("f", "echo boom; exit 3"))
    assert result.status == "fail" and result.exit_code == 3 and result.output_tail == "boom"


def test_timeout_kills_the_command(tmp_path):
    start = time.monotonic()
    result = run_check(tmp_path, Check("slow", "sleep 30", timeout=1))
    assert result.status == "timeout" and time.monotonic() - start < 10


def test_checks_get_no_stdin(tmp_path):
    assert run_check(tmp_path, Check("stdin", "cat")).passed  # would hang if stdin were inherited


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
    assert data["shiftnote"]["Stop"][0]["command"] == "shiftnote hook antigravity stop"
    assert "PreToolUse" not in data["shiftnote"]

    install_codex(tmp_path)
    install_codex(tmp_path)
    hooks = json.loads((tmp_path / ".codex/hooks.json").read_text())["hooks"]
    assert [g["matcher"] for g in hooks["PostToolUse"]] == ["Bash|apply_patch|Edit|Write"]
    assert hooks["PreToolUse"][0]["hooks"][0]["command"] == "shiftnote hook codex pre-tool-use"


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
