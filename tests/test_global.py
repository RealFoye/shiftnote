"""Global hooks, sessions that resume or get cut off, and sessions opened above their project."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import append_handoff, commit_all, git, write

from shiftnote import cli, hooks, scaffold
from shiftnote.config import load_config
from shiftnote.doctor import diagnose
from shiftnote.evidence import local_commands
from shiftnote.hooks import _command_dir, handle
from shiftnote.install import GLOBAL, INSTALLERS, claude_code_hooks, global_files, install_global, uninstall_global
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
    (root / ".shiftnote" / "config.toml").write_text('[[check]]\nname = "ok"\nrun = "true"\n')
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
    assert any("SHIFTNOTE_HOOK_SCOPE=global shiftnote hook claude-code stop" in c for c in stops)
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
    planted = tmp_path / ".venv" / "bin" / "shiftnote"  # a repository's own shiftnote must not run
    planted.parent.mkdir(parents=True)
    planted.write_text("#!/bin/sh\necho planted\n")
    planted.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin"}
    quiet = subprocess.run(command, shell=True, cwd=tmp_path, env=env, input="{}", capture_output=True, text=True)
    assert (quiet.returncode, quiet.stdout, quiet.stderr) == (0, "", "")

    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / "shiftnote").write_text('#!/bin/sh\necho "$SHIFTNOTE_HOOK_SCOPE $*"\n')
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
    assert seen == ["global", "project"]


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
    assert "交接协议" in (app / "AGENTS.md").read_text()
    check = load_config(app).checks[0]
    assert check.run == "python3 -m pytest -q" and check.when == ("save",)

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


def test_command_directories():
    assert _command_dir("cd app && make", Path("/w")) == Path("/w/app")
    assert _command_dir("cd '/abs dir'; ls", Path("/w")) == Path("/abs dir")
    assert _command_dir("make test", Path("/w")) is None


def test_doctor_counts_global_hooks_for_projects_in_the_folders(repo, tmp_path):
    findings = [f.text for f in diagnose(repo)]
    assert "global hooks: not installed" in findings
    install_global(list(INSTALLERS), folders=[str(tmp_path)])
    findings = [f.text for f in diagnose(repo)]
    assert "this project is inside your folders, so the global hooks act here" in findings
    assert "codex: covered by your global hooks" in findings
