"""Global hooks, sessions that resume or get cut off, and sessions opened above their project."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import (
    CMD_TRUE,
    append_handoff,
    commit_all,
    git,
    minimal_path,
    set_home,
    toml_str,
    write,
    write_shiftnote_shim,
)

from shiftnote import cli, hooks, scaffold
from shiftnote.config import load_config
from shiftnote.doctor import diagnose
from shiftnote.evidence import local_commands
from shiftnote.hooks import _command_dir, handle
from shiftnote.install import (
    GLOBAL,
    INSTALLERS,
    claude_code_hooks,
    global_files,
    install_global,
    is_global_hook,
    uninstall_global,
)
from shiftnote.record import save
from shiftnote.session import all_states
from shiftnote.user import load_user_config

SID = "aaaaaaaa-0000-4000-8000-000000000001"


def claude(root, event, scope="project", **payload):
    return handle("claude-code", event, {"cwd": str(root), "session_id": SID, **payload}, scope=scope)


def context(result):
    return result["hookSpecificOutput"]["additionalContext"]


def codex_start(root, sid="codex-1"):
    out = handle("codex", "session-start", {"cwd": str(root), "session_id": sid, "source": "startup"})
    return context(out)


def blocked(result):
    return result is not None and result.get("decision") == "block"


def plain_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "Tester")
    git(path, "config", "user.email", "tester@example.com")
    write(path, "src.txt", "v1\n")
    commit_all(path, "init")
    return path


def project(path: Path) -> Path:
    root = plain_repo(path)
    scaffold.init(root)
    (root / ".shiftnote" / "config.toml").write_text(
        f'[[check]]\nname = "ok"\nrun = {toml_str(CMD_TRUE)}\n', encoding="utf-8"
    )
    commit_all(root, "shiftnote")
    return root


def state(root, agent="claude-code"):
    return next(s for s in all_states(root) if s["agent"] == agent)


# --- resume and compaction ------------------------------------------------------------------


def test_resuming_with_the_code_as_it_was_skips_the_checks(repo, monkeypatch):
    claude(repo, "session-start", source="startup")
    save(repo, load_config(repo))
    assert claude(repo, "stop") is None
    monkeypatch.setenv("SHIFTNOTE_TEST_ENV", "broken")  # a re-run of the `env` check would fail now

    text = context(claude(repo, "session-start", source="resume"))
    assert "Not re-run: this session is resuming and the code is as it left it." in text
    assert "CONTRADICTED" not in text and "not re-run here; last save: pass" in text

    text = context(claude(repo, "session-start", source="compact"))
    assert "Not re-run: this session was compacted" in text

    write(repo, "src.txt", "changed by another agent meanwhile\n")
    text = context(claude(repo, "session-start", source="resume"))
    assert "Not re-run" not in text and "REGRESSED" in text  # someone else's work: verify it


def test_a_new_session_always_verifies(repo, monkeypatch):
    save(repo, load_config(repo))
    monkeypatch.setenv("SHIFTNOTE_TEST_ENV", "broken")
    text = codex_start(repo)
    assert "Not re-run" not in text and "CONTRADICTED" in text


# --- sessions cut off mid-work --------------------------------------------------------------


def test_a_session_cut_off_by_a_usage_limit_is_flagged_for_the_next(repo):
    claude(repo, "session-start")
    append_handoff(repo, "trying an LRU cache")
    claude(repo, "post-tool-use", tool_name="Edit", tool_input={"file_path": "HANDOFF.md"})
    claude(repo, "post-tool-use-failure", tool_name="Bash", tool_input={"command": "pytest -q tests/test_cache.py"},
           error="Exit code 1\n2 failed")  # fmt: skip
    assert claude(repo, "stop-failure", error="rate_limit") is None
    assert state(repo)["interrupted"]["reason"] == "rate_limit"

    eid = local_commands(repo)[0]["id"]
    text = codex_start(repo)
    assert "was cut off (rate_limit)" in text
    assert "## Last session's unrecorded commands" in text
    assert f"- {eid}  exit 1" in text and "pytest -q tests/test_cache.py" in text


def test_a_session_that_vanished_mid_turn_is_flagged(repo):
    claude(repo, "session-start")
    claude(repo, "post-tool-use", tool_name="Bash", tool_input={"command": "make bench"},
           tool_response={"stdout": "12 ms"})  # fmt: skip
    # No stop at all: Codex out of quota, or the window closed.
    text = codex_start(repo)
    assert "has not finished a turn since" in text and "make bench" in text


def test_a_normal_stop_means_nothing_to_flag(repo):
    claude(repo, "session-start")
    claude(repo, "post-tool-use", tool_name="Bash", tool_input={"command": "make bench"},
           tool_response={"stdout": "12 ms"})  # fmt: skip
    claude(repo, "stop-failure", error="server_error")
    assert claude(repo, "stop") is None  # resumed later and finished a turn
    assert "interrupted" not in state(repo)
    text = codex_start(repo)
    assert "cut off" not in text and "unrecorded commands" not in text


def test_antigravity_error_endings_count_as_cut_off(repo):
    payload = {"workspacePaths": [str(repo)], "conversationId": "ag1"}
    handle("antigravity", "session-start", payload)
    out = handle("antigravity", "stop", {**payload, "terminationReason": "ERROR", "error": "quota exceeded"})
    assert out == {}  # never asks a failed run to continue
    assert state(repo, "antigravity")["interrupted"]["reason"] == "error"


# --- installing global hooks ----------------------------------------------------------------


def handlers(data, event):
    return [h["command"] for group in data["hooks"][event] for h in group["hooks"]]


def test_global_install_adds_hooks_and_keeps_everything_else(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    files = global_files()
    files["claude-code"].parent.mkdir(parents=True)
    other_stop = {"hooks": [{"type": "command", "command": "other-tool stop"}]}
    files["claude-code"].write_text(json.dumps({"model": "x", "hooks": {"Stop": [other_stop]}}))
    files["antigravity"].parent.mkdir(parents=True)
    files["antigravity"].write_text(json.dumps({"orca": {"PreInvocation": [{"type": "command", "command": "o"}]}}))

    lines = install_global(list(INSTALLERS), folders=[str(work)], lang="zh")
    assert any("run /hooks in Codex once" in line for line in lines)
    data = json.loads(files["claude-code"].read_text())
    assert data["model"] == "x"
    stops = handlers(data, "Stop")
    assert "other-tool stop" in stops
    assert any(is_global_hook(c) and "claude-code stop" in c for c in stops)
    assert any("hook claude-code stop-failure" in c for c in handlers(data, "StopFailure"))
    assert files["claude-code"].with_name("settings.json.shiftnote-backup").is_file()
    assert any(
        "hook codex session-start" in c for c in handlers(json.loads(files["codex"].read_text()), "SessionStart")
    )
    assert set(json.loads(files["antigravity"].read_text())) == {"orca", "shiftnote"}
    user = load_user_config()
    assert user.folders == (work.resolve(),) and user.lang == "zh" and user.create

    install_global(list(INSTALLERS), folders=[])  # again, keeping the folders: no duplicate hooks
    data = json.loads(files["claude-code"].read_text())
    assert sum("shiftnote hook" in c for c in handlers(data, "Stop")) == 1
    assert load_user_config().folders == (work.resolve(),)

    uninstall_global(list(INSTALLERS))
    assert handlers(json.loads(files["claude-code"].read_text()), "Stop") == ["other-tool stop"]
    assert set(json.loads(files["antigravity"].read_text())) == {"orca"}
    assert load_user_config() is None


def test_global_install_changes_nothing_when_it_cannot_finish(tmp_path):
    with pytest.raises(ValueError, match="name the folders"):
        install_global(["codex"], folders=[])
    with pytest.raises(ValueError, match="not a folder"):
        install_global(["codex"], folders=[str(tmp_path / "missing")])
    broken = global_files()["claude-code"]
    broken.parent.mkdir(parents=True)
    broken.write_text("{oops")
    with pytest.raises(ValueError, match="not valid JSON"):
        install_global(["codex", "claude-code"], folders=[str(tmp_path)])
    assert broken.read_text() == "{oops"
    assert not global_files()["codex"].exists() and load_user_config() is None


def test_cli_installs_global_hooks_from_anywhere(tmp_path, monkeypatch, capsys):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(tmp_path)  # not a git repository
    assert cli.main(["install", "--global", "--folder", str(work), "--lang", "zh"]) == 0
    out = capsys.readouterr().out
    assert "claude-code: wrote global hooks to ~/.claude/settings.json" in out
    assert "codex: wrote global hooks to ~/.codex/hooks.json" in out
    assert "antigravity: wrote global hooks to ~/.gemini/config/hooks.json" in out
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "global hooks for claude-code, codex, antigravity" in out and str(work.resolve()) in out
    assert cli.main(["install", "--folder", str(work)]) == 2  # --folder needs --global
    assert cli.main(["install", "--global", "--remove"]) == 0
    assert load_user_config() is None


def test_global_hooks_use_shiftnote_on_path_only(tmp_path):
    command = claude_code_hooks(GLOBAL)["Stop"][0]["hooks"][0]["command"]
    if os.name == "nt":
        planted = tmp_path / ".venv" / "Scripts" / "shiftnote.cmd"
        planted.parent.mkdir(parents=True)
        planted.write_text("@echo off\r\necho planted\r\n", encoding="utf-8")
        on_path = tmp_path / "bin"
        write_shiftnote_shim(on_path, mode="echo", echo_text="%*")
        env = {**os.environ, "PATH": minimal_path(on_path)}
        found = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
        assert found.returncode == 0
        assert found.stdout.strip() == "hook claude-code stop --global"
        return

    planted = tmp_path / ".venv" / "bin" / "shiftnote"  # a repository's own shiftnote must not run
    planted.parent.mkdir(parents=True)
    planted.write_text("#!/bin/sh\necho planted\n", encoding="utf-8")
    planted.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin"}
    quiet = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert (quiet.returncode, quiet.stdout, quiet.stderr) == (0, "", "")

    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / "shiftnote").write_text('#!/bin/sh\necho "$SHIFTNOTE_HOOK_SCOPE $*"\n', encoding="utf-8")
    (on_path / "shiftnote").chmod(0o755)
    env = {"PATH": f"{on_path}:/usr/bin:/bin"}
    found = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert found.stdout == "global hook claude-code stop\n"


def test_the_hook_entry_point_reads_its_scope(monkeypatch):
    seen = []
    monkeypatch.setattr(hooks, "run_hook", lambda agent, event, text, scope: seen.append(scope))
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    monkeypatch.setenv("SHIFTNOTE_HOOK_SCOPE", "global")
    hooks.main("claude-code", "stop")
    monkeypatch.delenv("SHIFTNOTE_HOOK_SCOPE")
    hooks.main("claude-code", "stop")
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    cli.main(["hook", "claude-code", "stop", "--global"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    cli.main(["hook", "--global", "claude-code", "stop"])
    assert seen == ["global", "project", "global", "global"]


# --- what global hooks act on ---------------------------------------------------------------


def test_global_hooks_need_the_users_folders(repo, tmp_path):
    assert claude(repo, "session-start", scope="global") is None  # never set up
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    install_global(["claude-code"], folders=[str(elsewhere)])
    assert claude(repo, "session-start", scope="global") is None  # outside the folders
    assert not (repo / ".shiftnote/local/payloads").exists()
    install_global(["claude-code"], folders=[str(tmp_path)])
    assert context(claude(repo, "session-start", scope="global")).startswith("# shiftnote brief")
    lines = install_global(["claude-code"], folders=[], exclude=[str(repo)])  # keeps the folders, adds a skip
    assert f"left alone: {repo.resolve()}" in lines
    assert claude(repo, "session-start", scope="global") is None
    user = load_user_config()
    assert user.folders == (tmp_path.resolve(),) and user.exclude == (repo.resolve(),)


def test_a_new_project_gets_a_record_when_a_session_starts(tmp_path):
    work = tmp_path / "work"
    app = plain_repo(work / "app")
    write(app, "pyproject.toml", "[project]\nname = 'app'\n")
    install_global(["claude-code"], folders=[str(work)], lang="zh")

    lib = plain_repo(work / "lib")  # a tool call alone sets nothing up
    claude(lib, "post-tool-use", scope="global", tool_name="Bash", tool_input={"command": "make"}, tool_response={})
    assert not (lib / ".shiftnote").exists()
    notes = work / "notes"  # nor does a folder that isn't a git project
    notes.mkdir()
    assert claude(notes, "session-start", scope="global") is None and not (notes / ".shiftnote").exists()

    text = context(claude(app, "session-start", scope="global"))
    assert "shiftnote set up a handoff record in this project just now" in text
    assert (app / "HANDOFF.md").is_file() and (app / "GOALS.md").is_file()
    assert "交接协议" in (app / "AGENTS.md").read_text(encoding="utf-8")
    check = load_config(app).checks[0]
    expected_py = "python" if os.name == "nt" else "python3"
    assert check.run == f"{expected_py} -m pytest -q" and check.when == ("save",)

    install_global(["claude-code"], folders=[str(work)], create=False)
    other = plain_repo(work / "other")
    assert claude(other, "session-start", scope="global") is None and not (other / ".shiftnote").exists()


def test_project_and_global_hooks_record_an_event_once(repo, tmp_path):
    install_global(["claude-code"], folders=[str(tmp_path)])
    payload = {"tool_name": "Bash", "tool_input": {"command": "make test"}, "tool_response": {"stdout": "ok"},
               "tool_use_id": "toolu_1"}  # fmt: skip
    claude(repo, "post-tool-use", **payload)
    claude(repo, "post-tool-use", scope="global", **payload)
    assert len(local_commands(repo)) == 1
    claude(repo, "post-tool-use", **payload)  # the same scope again: a new event that looks the same
    assert len(local_commands(repo)) == 2

    first = claude(repo, "session-start", source="startup", scope="global")
    assert context(first).startswith("# shiftnote brief")
    assert claude(repo, "session-start", source="startup") is None  # the project hook's copy


def test_a_session_opened_above_its_project_is_followed(tmp_path):
    work = tmp_path / "work"
    hub = work / "hub"
    app = project(hub / "app")
    write(hub, "plan.md", "notes next to the project\n")
    install_global(["claude-code"], folders=[str(work)])

    text = context(claude(hub, "session-start", scope="global"))
    assert "a folder above the project" in text and "This brief is for app/" in text
    assert "# shiftnote brief" in text

    claude(hub, "post-tool-use", scope="global", tool_name="Bash", tool_input={"command": "cd app && make test"},
           tool_response={"stdout": "ok"}, tool_use_id="toolu_2")  # fmt: skip
    rec = local_commands(app)[0]
    assert rec["command"] == "cd app && make test" and rec["cwd"] == "."

    save(app, load_config(app))
    write(app, "src.txt", "v2\n")
    commit_all(app, "feature")
    assert blocked(claude(hub, "stop", scope="global"))  # the project it worked in asks for a handoff

    project(hub / "lib")
    text = context(claude(hub, "session-start", scope="global", session_id="another"))
    assert "holds several projects" in text and "app/, lib/" in text


def test_command_directories(tmp_path):
    assert _command_dir("cd app && make", tmp_path) == tmp_path / "app"
    abs_dir = tmp_path / "abs dir"
    assert _command_dir(f"cd '{abs_dir}'; ls", tmp_path) == abs_dir
    assert _command_dir(f'cd /d "{abs_dir}" && pytest', tmp_path) == abs_dir
    assert _command_dir("make test", tmp_path) is None


def test_doctor_counts_global_hooks_for_projects_in_the_folders(repo, tmp_path):
    findings = [f.text for f in diagnose(repo)]
    assert "global hooks: not installed" in findings
    install_global(list(INSTALLERS), folders=[str(tmp_path)])
    findings = [f.text for f in diagnose(repo)]
    assert "this project is inside your folders, so the global hooks act here" in findings
    assert "codex: covered by your global hooks" in findings


# --- Stage 1: native compatibility (no Cage, no Duet) ---------------------------------------


def _fake_path_with_shiftnote(tmp_path: Path, monkeypatch) -> Path:
    bin_dir = tmp_path / "fake-bin"
    write_shiftnote_shim(bin_dir, mode="real")
    monkeypatch.setenv("PATH", minimal_path(bin_dir))
    return bin_dir


def test_native_claude_code_full_lifecycle_without_cage_or_duet(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    work = tmp_path / "work"
    app = project(work / "native-app")

    # Preview writes nothing.
    assert cli.main(["install", "claude-code", "--global", "--folder", str(work), "--dry-run"]) == 0
    preview_out = capsys.readouterr().out
    assert "dry run: no files were changed" in preview_out
    assert load_user_config() is None and not global_files()["claude-code"].exists()

    # Keep pre-existing third-party hook and install native claude-code global hooks.
    cc_file = global_files()["claude-code"]
    cc_file.parent.mkdir(parents=True)
    cc_file.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-hook"}]}]}}))
    assert cli.main(["install", "claude-code", "--global", "--folder", str(work)]) == 0
    capsys.readouterr()

    # Simulated native Claude Code session: start, bash success, bash failure, handoff, commit, stop, stop-failure.
    out = claude(app, "session-start", scope="global", model="claude-opus-5-5")
    assert context(out).startswith("# shiftnote brief")
    claude(
        app,
        "post-tool-use-failure",
        scope="global",
        tool_name="Bash",
        tool_input={"command": "python3 -c 'import sys; sys.exit(2)'"},
        error="Exit code 2\nfailed check",
    )
    eid = local_commands(app)[0]["id"]
    append_handoff(app, f"native marker [{eid}]")
    write(app, "src.txt", "native-v2\n")
    commit_all(app, "native feature")
    assert claude(app, "stop", scope="global", model="claude-opus-5-5") is None

    monkeypatch.chdir(app)
    assert cli.main(["doctor", "--agent", "claude-code"]) == 0
    doc_out = capsys.readouterr().out
    assert "claude-code: covered by your global hooks" in doc_out
    assert "last hook call just now" in doc_out and "in this environment" in doc_out
    assert "HANDOFF.md is readable" in doc_out
    assert "codex:" not in doc_out and "antigravity:" not in doc_out

    assert cli.main(["review", "--agent", "claude-code"]) == 0
    rev_out = capsys.readouterr().out
    assert "native feature" in rev_out and eid in rev_out

    # Uninstall single native target keeps third-party hook, backup, and project records.
    assert cli.main(["install", "claude-code", "--global", "--remove"]) == 0
    assert handlers(json.loads(cc_file.read_text()), "Stop") == ["other-hook"]
    assert cc_file.with_name("settings.json.shiftnote-backup").is_file()
    assert (app / "HANDOFF.md").is_file()


def test_single_agent_uninstall_preserves_shared_config_and_other_agents(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    work = tmp_path / "work"
    app = project(work / "app")
    assert cli.main(["install", "--global", "--folder", str(work), "--exclude", str(work / "skip")]) == 0
    capsys.readouterr()

    # Dry-run single removal shows shared config is kept and changes nothing.
    assert cli.main(["install", "claude-code", "--global", "--remove", "--dry-run"]) == 0
    dry_out = capsys.readouterr().out
    assert "would keep shared config" in dry_out and "dry run" in dry_out
    assert "shiftnote hook claude-code" in global_files()["claude-code"].read_text()

    # Actual single-agent removal drops only claude-code; config.toml, codex, and antigravity remain intact.
    assert cli.main(["install", "claude-code", "--global", "--remove"]) == 0
    out = capsys.readouterr().out
    assert "kept ~/.config/shiftnote/config.toml" in out
    assert load_user_config() is not None
    assert load_user_config().folders == (work.resolve(),)
    assert "shiftnote hook claude-code" not in global_files()["claude-code"].read_text()
    assert "shiftnote hook codex" in global_files()["codex"].read_text()
    assert "shiftnote" in json.loads(global_files()["antigravity"].read_text())
    # Codex global hooks still work on the project.
    codex_out = handle("codex", "session-start", {"cwd": str(app), "session_id": "cx-after"}, scope="global")
    assert context(codex_out).startswith("# shiftnote brief")

    # Full removal (no target) deletes the shared config as before.
    assert cli.main(["install", "--global", "--remove"]) == 0
    assert load_user_config() is None


def test_non_claude_user_does_not_get_pushed_to_install_claude(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    work = tmp_path / "work"
    app = project(work / "app")
    assert cli.main(["install", "codex", "--global", "--folder", str(work)]) == 0
    capsys.readouterr()

    monkeypatch.chdir(app)
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "Result: PASS." in out
    assert "fix: shiftnote install claude-code" not in out
    assert "fix: shiftnote install --global" not in out

    assert cli.main(["doctor", "--agent", "codex"]) == 0
    codex_only = capsys.readouterr().out
    assert "claude-code" not in codex_only and "antigravity" not in codex_only


def test_legacy_records_stay_readable_and_marked_unknown(repo, capsys, monkeypatch):
    # Legacy 0.3.0 session record without runtime field.
    legacy = {
        "version": 1,
        "key": "20261210-000000-claude-code-legacy000001",
        "agent": "claude-code",
        "models": ["claude-opus-5-5"],
        "started_at": "2026-12-10T00:00:00+00:00",
        "last_seen_at": "2026-12-10T00:10:00+00:00",
        "commits": [],
        "handoff": {"added": {"decisions": ["- legacy decision"]}, "removed": {}},
    }
    write(repo, f".shiftnote/sessions/{legacy['key']}.json", json.dumps(legacy))
    monkeypatch.chdir(repo)

    assert cli.main(["review", "--agent", "claude-code"]) == 0
    out = capsys.readouterr().out
    assert "env: unknown" in out and "legacy decision" in out

    assert cli.main(["review", "--env", "unknown"]) == 0
    assert legacy["key"] in capsys.readouterr().out

    # Legacy Claude Code records must never be attributed to Cage.
    assert cli.main(["review", "--env", "cage"]) == 0
    assert "No sessions found" in capsys.readouterr().out


def test_dual_environment_coexistence_and_independent_lifecycle(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    shared = project(tmp_path / "shared-proj")
    home_native = tmp_path / "home-native"
    home_iso = tmp_path / "home-isolated"
    home_native.mkdir()
    home_iso.mkdir()

    # Environment 1: native Claude Code.
    monkeypatch.setenv("HOME", str(home_native))
    assert cli.main(["install", "claude-code", "--global", "--folder", str(shared), "--env", "native"]) == 0
    capsys.readouterr()
    claude(shared, "session-start", scope="global", session_id="nat-1", model="claude-opus-5-5")
    append_handoff(shared, "from native env")
    write(shared, "src.txt", "nat\n")
    commit_all(shared, "native commit")
    assert claude(shared, "stop", scope="global", session_id="nat-1", model="claude-opus-5-5") is None

    # Environment 2: isolated Claude Code with CLAUDE_CONFIG_DIR + private storage.
    monkeypatch.setenv("HOME", str(home_iso))
    iso_cfg = home_iso / "acct-a"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(iso_cfg))
    assert (
        cli.main(
            [
                "install",
                "claude-code",
                "--global",
                "--folder",
                str(shared),
                "--no-create",
                "--storage",
                "private",
                "--env",
                "isolated",
            ]
        )
        == 0
    )
    capsys.readouterr()
    claude(shared, "session-start", scope="global", session_id="iso-1", model="claude-opus-5-5")
    append_handoff(shared, "from isolated env")
    write(shared, "src.txt", "iso\n")
    commit_all(shared, "isolated commit")
    assert claude(shared, "stop", scope="global", session_id="iso-1", model="claude-opus-5-5") is None

    # Removing Environment 2 does not affect Environment 1.
    assert cli.main(["install", "claude-code", "--global", "--remove"]) == 0
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setenv("HOME", str(home_native))
    assert "shiftnote hook claude-code" in global_files()["claude-code"].read_text()

    # Both sessions appear under the single claude-code role and filter cleanly by --env.
    monkeypatch.chdir(shared)
    capsys.readouterr()
    assert cli.main(["review", "--agent", "claude-code"]) == 0
    all_cc = capsys.readouterr().out
    assert "native commit" in all_cc and "isolated commit" in all_cc
    assert cli.main(["review", "--agent", "claude-code", "--env", "isolated"]) == 0
    only_iso = capsys.readouterr().out
    assert "isolated commit" in only_iso and "native commit" not in only_iso


# --- Stage 2: cross-environment preview, doctor isolation, scripts, and relay chains --------


def test_preview_folder_replace_vs_add_folder_and_claude_config_dir(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    dir_a = tmp_path / "dir a"
    dir_b = tmp_path / "中文 目录"
    dir_a.mkdir()
    dir_b.mkdir()
    acct = tmp_path / "claude-account-1"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(acct))

    # Pre-seed default ~/.claude/settings.json with global hooks to trigger stacking warning.
    default_cc = Path.home() / ".claude" / "settings.json"
    default_cc.parent.mkdir(parents=True)
    default_cc.write_text(json.dumps({"hooks": claude_code_hooks(GLOBAL)}))

    # First install into dir_a with CLAUDE_CONFIG_DIR.
    assert cli.main(["install", "claude-code", "--global", "--folder", str(dir_a), "--no-create"]) == 0
    capsys.readouterr()
    assert (acct / "settings.json").is_file()

    # Preview replacing with dir_b warns that dir_a would be dropped and warns about stacked default hooks.
    assert cli.main(["install", "claude-code", "--global", "--folder", str(dir_b), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "source=CLAUDE_CONFIG_DIR" in out
    assert "WARNING: --folder replaces existing folders" in out
    assert "use --add-folder" in out
    assert "also contains shiftnote hooks" in out
    assert load_user_config().folders == (dir_a.resolve(),)

    # --add-folder merges without dropping dir_a; repeat install produces no duplicate hooks.
    assert cli.main(["install", "claude-code", "--global", "--add-folder", str(dir_b)]) == 0
    assert cli.main(["install", "claude-code", "--global", "--add-folder", str(dir_b)]) == 0
    assert load_user_config().folders == (dir_a.resolve(), dir_b.resolve())
    data = json.loads((acct / "settings.json").read_text())
    assert sum("shiftnote hook" in c for c in handlers(data, "Stop")) == 1

    # Missing shiftnote on PATH produces clear warning in preview.
    monkeypatch.setenv("PATH", minimal_path())
    capsys.readouterr()
    assert cli.main(["install", "claude-code", "--global", "--dry-run"]) == 0
    assert "NOT FOUND on PATH" in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell helper script")
def test_install_agent_global_script_previews_by_default_and_applies(tmp_path, monkeypatch):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    repo_dir = project(tmp_path / "共享 仓库")
    script = Path(__file__).resolve().parent.parent / "scripts" / "install_agent_global.sh"

    # Default run is preview-only: writes nothing.
    preview = subprocess.run(["sh", str(script)], cwd=repo_dir, capture_output=True, text=True)
    assert preview.returncode == 0, preview.stderr
    assert "PREVIEW" in preview.stdout and "dry run: no files were changed" in preview.stdout
    assert load_user_config() is None

    # --apply installs only claude-code with private storage and runs doctor --agent claude-code.
    applied = subprocess.run(["sh", str(script), "--apply"], cwd=repo_dir, capture_output=True, text=True)
    assert applied.returncode == 0, applied.stderr
    cfg = load_user_config()
    assert cfg is not None and cfg.local_storage == "private" and cfg.create is False
    assert cfg.folders == (repo_dir.resolve(),)
    assert global_files()["claude-code"].is_file()
    assert not global_files()["codex"].exists()
    assert not global_files()["antigravity"].exists()


def test_doctor_isolates_environment_receipts_and_reports_excluded_and_legacy(tmp_path, monkeypatch, capsys):
    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    work = tmp_path / "work"
    app = project(work / "测试 项目")
    home_mac = tmp_path / "home-mac"
    home_linux = tmp_path / "home-linux"
    home_mac.mkdir()
    home_linux.mkdir()

    # Env 1 (Mac, default repo storage) fires claude-code hook, leaving legacy .shiftnote/local/payloads/.
    set_home(monkeypatch, home_mac)
    install_global(["claude-code"], folders=[str(work)])
    claude(app, "session-start", scope="global", session_id="mac-old")
    assert (app / ".shiftnote/local/payloads/claude-code-session-start.json").is_file()

    # Env 2 (Linux container, private storage) installs claude-code; doctor must NOT count Mac's old payload.
    set_home(monkeypatch, home_linux)
    install_global(["claude-code"], folders=[str(app)], create=False, storage="private")
    monkeypatch.chdir(app)
    assert cli.main(["doctor", "--agent", "claude-code"]) == 0
    out = capsys.readouterr().out
    assert "never fired in this environment" in out
    assert "local_storage is private, but legacy directories still exist" in out
    # Legacy files must never be deleted automatically.
    assert (app / ".shiftnote/local/payloads/claude-code-session-start.json").is_file()

    # Once Env 2 actually fires a hook, doctor confirms it fired in THIS environment.
    claude(app, "session-start", scope="global", session_id="linux-new")
    assert cli.main(["doctor", "--agent", "claude-code"]) == 0
    out2 = capsys.readouterr().out
    assert "last hook call just now" in out2 and "in this environment" in out2

    # Excluded project is reported specifically as excluded, not merely outside.
    install_global(["claude-code"], folders=[str(work)], exclude=[str(app)], storage="private")
    capsys.readouterr()
    assert cli.main(["doctor", "--agent", "claude-code"]) == 0
    assert "excluded by your global config" in capsys.readouterr().out


@pytest.mark.parametrize(
    "sequence",
    [
        [
            ("mac", "codex", "gpt-5.2-codex", "MARK-R1-CODEX-1"),
            ("linux", "claude-code", "claude-opus-5-5", "MARK-R1-CLAUDE-2"),
            ("mac", "antigravity", "gemini-4-neon", "MARK-R1-AG-3"),
            ("mac", "codex", "gpt-5.2-codex", "MARK-R1-CODEX-4"),
        ],
        [
            ("mac", "antigravity", "gemini-4-neon", "MARK-R2-AG-1"),
            ("linux", "claude-code", "claude-opus-5-5", "MARK-R2-CLAUDE-2"),
            ("mac", "codex", "gpt-5.2-codex", "MARK-R2-CODEX-3"),
            ("mac", "antigravity", "gemini-4-neon", "MARK-R2-AG-4"),
        ],
    ],
)
def test_cross_env_relay_sequences_preserve_markers_evidence_and_attribution(tmp_path, monkeypatch, sequence):
    from shiftnote import user
    from shiftnote.evidence import load_evidence
    from shiftnote.review import build_review

    _fake_path_with_shiftnote(tmp_path, monkeypatch)
    host_dir = tmp_path / "host workspace"
    real_repo = project(host_dir / "中文 项目")
    container_mount = tmp_path / "container-mount"
    container_mount.mkdir()
    mounted_repo = container_mount / "中文 项目"
    try:
        mounted_repo.symlink_to(real_repo, target_is_directory=True)
    except OSError:
        mounted_repo = real_repo

    home_mac = tmp_path / "home-mac"
    home_linux = tmp_path / "home-linux"
    home_mac.mkdir()
    home_linux.mkdir()

    # Configure Mac (codex + antigravity) and Linux (claude-code only), both using private storage.
    set_home(monkeypatch, home_mac)
    install_global(["codex", "antigravity"], folders=[str(host_dir)], create=False, storage="private", env_label="host")
    set_home(monkeypatch, home_linux)
    install_global(["claude-code"], folders=[str(mounted_repo)], create=False, storage="private", env_label="isolated")

    def start_payload(agent, repo_path, sid, model):
        if agent == "antigravity":
            return {"workspacePaths": [str(repo_path)], "conversationId": sid, "modelName": model}
        return {"cwd": str(repo_path), "session_id": sid, "model": model, "source": "startup"}

    def cmd_payload(agent, repo_path, sid, model, cmd_str):
        if agent == "antigravity":
            return {
                "workspacePaths": [str(repo_path)],
                "conversationId": sid,
                "modelName": model,
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd_str}},
                "result": "Command exited with code 0.\n\nCommand output:\nok",
            }
        if agent == "codex":
            return {
                "cwd": str(repo_path),
                "session_id": sid,
                "model": model,
                "tool_name": "Bash",
                "tool_input": {"command": cmd_str},
                "tool_response": '{"exit_code": 0, "output": "ok"}',
            }
        return {
            "cwd": str(repo_path),
            "session_id": sid,
            "model": model,
            "tool_name": "Bash",
            "tool_input": {"command": cmd_str},
            "tool_response": {"stdout": "ok"},
        }

    def stop_payload(agent, repo_path, sid, model):
        if agent == "antigravity":
            return {
                "workspacePaths": [str(repo_path)],
                "conversationId": sid,
                "modelName": model,
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            }
        return {"cwd": str(repo_path), "session_id": sid, "model": model}

    prev_marker = None
    prev_eid = None
    for idx, (side, agent, model, marker) in enumerate(sequence, 1):
        set_home(monkeypatch, home_mac if side == "mac" else home_linux)
        monkeypatch.setattr(user, "os_name", lambda s=side: "macos" if s == "mac" else "linux")
        repo_path = real_repo if side == "mac" else mounted_repo
        sid = f"{agent}-hop-{idx}"

        out = handle(agent, "session-start", start_payload(agent, repo_path, sid, model), scope="global")
        brief_text = (
            out["injectSteps"][0]["systemMessage"]["systemMessage"]
            if agent == "antigravity"
            else out["hookSpecificOutput"]["additionalContext"]
        )
        if prev_marker:
            assert prev_marker in brief_text
        if prev_eid:
            assert prev_eid in brief_text and "MISSING" not in brief_text

        handle(
            agent,
            "post-tool-use",
            cmd_payload(agent, repo_path, sid, model, f"python3 -c 'print(\"{marker}\")'"),
            scope="global",
        )
        eid = local_commands(repo_path)[-1]["id"]
        append_handoff(repo_path, f"{marker} verified [{eid}]")
        write(repo_path, "src.txt", f"{marker}\n")
        commit_all(repo_path, f"commit {marker}")
        assert handle(agent, "stop", stop_payload(agent, repo_path, sid, model), scope="global") in (None, {})
        assert load_evidence(repo_path, eid) is not None
        prev_marker, prev_eid = marker, eid

    # Review sees all three roles, models, markers, evidence, and environments; shared .shiftnote/local has no raw logs.
    for subdir in ("commands", "payloads", "sessions", "events", "objects"):
        assert not (real_repo / ".shiftnote" / "local" / subdir).exists()
    review = build_review(real_repo)
    for role in ("codex", "claude-code", "antigravity"):
        assert role in review
    for _, _, _, marker in sequence:
        assert marker in review
    assert "macos (host)" in review and "linux (isolated)" in review


def test_worktrees_get_distinct_private_state_dirs(tmp_path):
    from shiftnote.user import repo_state_dir

    main_repo = project(tmp_path / "main-repo")
    wt = tmp_path / "wt-branch"
    git(main_repo, "worktree", "add", "-q", "-b", "side", str(wt))
    assert repo_state_dir(main_repo) != repo_state_dir(wt)
