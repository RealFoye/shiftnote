import json
import os
import subprocess
import sys

import pytest
from conftest import (
    CMD_FALSE,
    CMD_OK,
    commit_all,
    git,
    minimal_path,
    toml_str,
    touch_cmd,
    venv_bin,
    write,
    write_shiftnote_shim,
)

from shiftnote import cli
from shiftnote.config import APPROVED_PATH
from shiftnote.scaffold import BLOCK_START, init


def shiftnote(repo, *args, stdin=subprocess.DEVNULL):
    env = {**os.environ, "PATH": venv_bin() + os.pathsep + os.environ.get("PATH", "")}
    return subprocess.run(
        [sys.executable, "-m", "shiftnote", *args],
        cwd=repo,
        stdin=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


@pytest.fixture
def tty(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")


def test_approve_refuses_without_a_terminal(repo):
    proc = shiftnote(repo, "approve", "-m", "sneaky")
    assert proc.returncode == 2
    assert "interactive terminal" in proc.stderr
    assert not (repo / APPROVED_PATH).exists()


def test_approve_in_a_terminal(in_repo, tty, capsys):
    assert cli.main(["approve", "-m", "initial goals"]) == 0
    assert (in_repo / APPROVED_PATH).is_file()
    assert cli.main(["approve", "-m", "again"]) == 0
    assert "Nothing to approve" in capsys.readouterr().out


def test_approve_can_be_declined(in_repo, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert cli.main(["approve", "-m", "x"]) == 1
    assert not (in_repo / APPROVED_PATH).exists()


def test_check_exit_codes(in_repo, tty):
    cli.main(["approve", "-m", "initial"])
    assert cli.main(["check"]) == 0
    write(in_repo, "GOALS.md", "# Goals\n\nless\n")
    assert cli.main(["check", "--goals-only"]) == 1
    assert cli.main(["check", "--staged"]) == 0  # the change is not staged
    git(in_repo, "add", "GOALS.md")
    assert cli.main(["check", "--staged"]) == 1


def test_check_fails_on_failing_check(in_repo):
    (in_repo / "ok").unlink()
    assert cli.main(["check"]) == 1


def test_save_and_brief_commands(repo):
    saved = shiftnote(repo, "save")
    assert saved.returncode == 0 and "ok: pass" in saved.stdout
    assert "checks not re-run" in shiftnote(repo, "save", "--if-needed").stdout
    out = shiftnote(repo, "brief", "--no-run").stdout
    assert out.startswith("# shiftnote brief") and "not re-run here; last save: pass" in out


@pytest.mark.parametrize("storage", ["repo", "private"])
@pytest.mark.parametrize("args", [["save"], ["save", "--if-needed"]])
def test_save_is_refused_when_the_environment_is_read_only(repo, tmp_path, monkeypatch, storage, args):
    """Before any check runs or anything is written, in the project, its .git or this machine's own state."""
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", storage)
    config = f'[[check]]\nname = "mark"\nrun = {toml_str(touch_cmd("check_ran.marker"))}\n'
    write(repo, ".shiftnote/config.toml", config)
    commit_all(repo, "config")
    write(repo, "HANDOFF.md", "# Handoff\n\n## Next steps\n\n- not saved yet\n")

    def files():
        return {str(p): p.read_bytes() for top in (repo, state) for p in top.rglob("*") if p.is_file()}

    before = files()
    monkeypatch.setenv("SHIFTNOTE_READ_ONLY", "1")
    refused = shiftnote(repo, *args)
    assert refused.returncode == 2
    assert refused.stdout == ""
    assert "not saved" in refused.stderr and "SHIFTNOTE_READ_ONLY=1" in refused.stderr
    assert files() == before

    monkeypatch.delenv("SHIFTNOTE_READ_ONLY")
    assert shiftnote(repo, *args).returncode == 0
    assert (repo / "check_ran.marker").is_file() and (repo / ".shiftnote/status.json").is_file()


def test_commands_need_init(tmp_path):
    git(tmp_path, "init", "-q")
    proc = shiftnote(tmp_path, "brief")
    assert proc.returncode == 2 and "shiftnote init" in proc.stderr


def test_init_is_idempotent_and_keeps_agents_md(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "AGENTS.md").write_text("# Rules\n\nUse tabs.\n", encoding="utf-8")
    init(tmp_path, "zh")
    init(tmp_path, "zh")
    agents = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.startswith("# Rules\n\nUse tabs.") and agents.count(BLOCK_START) == 1
    assert "交接协议" in agents and "## 当前卡点" in (tmp_path / "HANDOFF.md").read_text(encoding="utf-8")
    assert "[[check]]" not in (tmp_path / ".shiftnote/config.toml").read_text(encoding="utf-8").replace(
        "# [[check]]", ""
    )


def test_install_claude_code_merges_and_is_idempotent(in_repo):
    settings = in_repo / ".claude/settings.json"
    write(
        in_repo,
        ".claude/settings.json",
        json.dumps(
            {
                "model": "x",
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]},
            }
        ),
    )
    assert cli.main(["install", "claude-code"]) == 0
    assert cli.main(["install", "claude-code"]) == 0
    data = json.loads(settings.read_text())
    assert data["model"] == "x"
    stop_commands = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
    assert stop_commands[0] == "say done" and len(stop_commands) == 2
    assert "shiftnote hook claude-code stop" in stop_commands[1]
    for event in ("SessionStart", "PreToolUse", "PostToolUse", "PostToolUseFailure"):
        assert len(data["hooks"][event]) == 1
    assert (in_repo / "CLAUDE.md").read_text() == "@AGENTS.md\n"


def test_install_claude_code_refuses_broken_settings(in_repo):
    write(in_repo, ".claude/settings.json", "{oops")
    assert cli.main(["install", "claude-code"]) == 2
    assert (in_repo / ".claude/settings.json").read_text() == "{oops"


def test_git_hook_blocks_unapproved_goal_commits(in_repo, tty):
    cli.main(["approve", "-m", "initial"])
    commit_all(in_repo, "approve")
    assert cli.main(["install", "git-hook"]) == 0
    env = {**os.environ, "PATH": venv_bin() + os.pathsep + os.environ.get("PATH", "")}

    def commit(message):
        git(in_repo, "add", "-A")
        return subprocess.run(["git", "commit", "-qm", message], cwd=in_repo, env=env, capture_output=True, text=True)

    write(in_repo, "src.txt", "v2\n")
    assert commit("ordinary change").returncode == 0
    write(in_repo, "tests/acceptance/test_a.py", "# assert True\n")
    blocked = commit("weaken the test")
    assert blocked.returncode != 0 and "without human approval" in blocked.stdout + blocked.stderr


def test_git_hook_leaves_foreign_hooks_alone(in_repo):
    hook = in_repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 0\n")
    assert cli.main(["install", "git-hook"]) == 0
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


def test_doctor_reports_what_is_missing_and_what_fires(in_repo, capsys):
    import os

    from shiftnote.hooks import handle

    cli.main(["doctor"])  # its exit code depends on whether shiftnote is on PATH here
    out = capsys.readouterr().out
    assert "claude-code: hooks not installed" in out and "fix: shiftnote install claude-code" in out

    cli.main(["install", "claude-code"])
    cli.main(["install", "codex"])
    capsys.readouterr()
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "claude-code: hooks in .claude/settings.json, shared" in out
    assert ".claude/settings.json is not committed" in out
    assert "codex: hooks installed but never fired here" in out and "/hooks" in out

    handle("codex", "session-start", {"cwd": str(in_repo), "session_id": "c1", "model": "gpt-6.2-sol"})
    hooks_file = in_repo / ".codex/hooks.json"
    later = hooks_file.stat().st_mtime + 5
    os.utime(hooks_file, (later, later))  # the hooks change after they last fired
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "codex: last hook call just now (seen: session-start)" in out
    assert "the hooks changed after they last fired" in out

    cli.main(["install", "claude-code", "--local"])
    capsys.readouterr()
    cli.main(["doctor"])
    assert "every event runs twice" in capsys.readouterr().out


def test_doctor_fails_without_the_protocol_block(in_repo, capsys):
    (in_repo / "AGENTS.md").write_text("# Rules\n")
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "AGENTS.md lacks the handoff protocol block" in out
    assert out.rstrip().endswith("Result: FAIL. Fix the [FAIL] lines above, then run `shiftnote doctor` again.")


def test_doctor_ends_with_a_verdict_an_agent_can_read(in_repo, capsys, monkeypatch, tmp_path):
    bin_dir = tmp_path / "bin"
    write_shiftnote_shim(bin_dir, mode="noop")
    monkeypatch.setenv("PATH", minimal_path(bin_dir))
    assert cli.main(["doctor"]) == 0
    assert capsys.readouterr().out.rstrip().splitlines()[-1].startswith("Result: PASS.")


def test_shared_install_replaces_local_claude_hooks_but_keeps_other_settings(in_repo):
    write(in_repo, ".claude/settings.local.json", json.dumps({"permissions": {"allow": ["Bash(make test)"]}}))
    cli.main(["install", "claude-code", "--local"])
    cli.main(["install", "claude-code"])
    local = json.loads((in_repo / ".claude/settings.local.json").read_text())
    assert local == {"permissions": {"allow": ["Bash(make test)"]}}
    assert "shiftnote hook claude-code stop" in (in_repo / ".claude/settings.json").read_text()


def test_ci_runs_each_check_once_even_when_limited_to_brief(repo):
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            f"run = {toml_str(CMD_OK)}", f'run = {toml_str(CMD_FALSE)}\nwhen = ["brief"]'
        ),
        encoding="utf-8",
    )
    result = shiftnote(repo, "check")
    assert result.returncode == 1 and "ok: FAIL" in result.stdout
    assert result.stdout.count("env: pass") == 1
    assert "ok:" not in shiftnote(repo, "save").stdout


@pytest.mark.parametrize("target,settings", [("claude-code", ".claude/settings.json"), ("codex", ".codex/hooks.json")])
def test_reinstall_preserves_unrelated_handlers_inside_a_shared_group(repo, target, settings):
    file = repo / settings
    assert shiftnote(repo, "install", target).returncode == 0
    conf = json.loads(file.read_text())
    custom = {"type": "command", "command": "say done"}
    conf["hooks"]["Stop"][0]["hooks"].insert(0, custom)
    file.write_text(json.dumps(conf))
    assert shiftnote(repo, "install", target).returncode == 0
    groups = json.loads(file.read_text())["hooks"]["Stop"]
    handlers = [h for g in groups for h in g["hooks"]]
    assert handlers[0] == custom and len(handlers) == 2


def test_migrating_local_settings_preserves_other_handlers(repo):
    assert shiftnote(repo, "install", "claude-code", "--local").returncode == 0
    file = repo / ".claude/settings.local.json"
    conf = json.loads(file.read_text())
    group = conf["hooks"]["PostToolUse"][0]
    custom = {"type": "command", "command": "say done"}
    group["hooks"].append(custom)
    file.write_text(json.dumps(conf))
    assert shiftnote(repo, "install", "claude-code").returncode == 0
    assert json.loads(file.read_text())["hooks"] == {"PostToolUse": [{**group, "hooks": [custom]}]}


@pytest.mark.parametrize(
    "args",
    [
        ["--last", "0"],
        ["--last", "-1"],
        ["--since", "2026-02-30"],
        ["--since", "2026-1-1"],
        ["--since", "yesterday"],
    ],
)
def test_review_rejects_invalid_ranges(repo, args):
    result = shiftnote(repo, "review", *args)
    assert result.returncode == 2 and args[0] in result.stderr


def test_review_explains_empty_date_filter(repo):
    result = shiftnote(repo, "review", "--since", "2026-12-14")
    assert result.returncode == 0 and "since 2026-12-14" in result.stdout
