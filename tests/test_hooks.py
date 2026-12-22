import json

import pytest
from conftest import append_handoff, commit_all, git, set_config, unlock_goals, write

from shiftnote.config import load_config
from shiftnote.evidence import local_commands
from shiftnote.goals import approve
from shiftnote.hooks import handle, run_hook
from shiftnote.record import load_status, save
from shiftnote.session import all_states

SID = "11111111-2222-3333-4444-555555555555"


def claude(repo, event, **payload):
    return handle("claude-code", event, {"cwd": str(repo), "session_id": SID, **payload})


def edit(repo, path, tool="Edit", **extra):
    return claude(repo, "pre-tool-use", tool_name=tool, tool_input={"file_path": path}, **extra)


def denied(result):
    return result is not None and result["hookSpecificOutput"]["permissionDecision"] == "deny"


def blocked(result):
    return result is not None and result.get("decision") == "block"


# --- PreToolUse: guarding the goal layer and shiftnote's record ---------------------------


def test_goal_files_cannot_be_edited_when_locked(repo):
    assert denied(edit(repo, str(repo / "GOALS.md")))
    assert denied(edit(repo, str(repo / ".shiftnote/config.toml"), tool="Write"))
    assert denied(edit(repo, str(repo / "tests/acceptance/test_a.py"), tool="MultiEdit"))


def test_goal_files_are_editable_when_unlocked(repo):
    unlock_goals(repo)
    assert edit(repo, str(repo / "GOALS.md")) is None
    assert edit(repo, str(repo / "tests/acceptance/test_a.py")) is None


def test_record_files_cannot_be_edited_even_unlocked(repo):
    unlock_goals(repo)
    assert denied(edit(repo, str(repo / ".shiftnote/status.json"), tool="Write"))
    assert denied(edit(repo, str(repo / ".shiftnote/evidence/ev-123456.json"), tool="Write"))


def test_ordinary_and_new_protected_files_are_allowed(repo):
    assert edit(repo, str(repo / "src.txt")) is None
    assert edit(repo, str(repo / "HANDOFF.md")) is None
    assert edit(repo, str(repo / "tests/acceptance/test_new.py"), tool="Write") is None


def test_relative_paths_and_outside_paths(repo, tmp_path):
    assert denied(edit(repo, "GOALS.md"))
    assert edit(repo, str(tmp_path / "elsewhere.txt")) is None


def test_other_tools_and_override(repo, monkeypatch):
    assert claude(repo, "pre-tool-use", tool_name="Bash", tool_input={"command": "ls"}) is None
    monkeypatch.setenv("SHIFTNOTE_ALLOW_GOAL_EDITS", "1")
    assert edit(repo, str(repo / "GOALS.md")) is None


def test_codex_apply_patch_is_guarded(repo):
    patch = "*** Begin Patch\n*** Update File: GOALS.md\n@@\n-x\n+y\n*** End Patch\n"
    out = handle("codex", "pre-tool-use", {"cwd": str(repo), "session_id": "c1", "tool_name": "apply_patch",
                                            "tool_input": {"command": patch}})  # fmt: skip
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


# --- PostToolUse: recording commands -------------------------------------------------------


def test_shell_commands_are_recorded_with_exit_codes(repo):
    claude(repo, "post-tool-use", tool_name="Bash", tool_input={"command": "make test"},
           tool_response={"stdout": "12 passed", "stderr": ""})  # fmt: skip
    claude(repo, "post-tool-use-failure", tool_name="Bash", tool_input={"command": "pytest -q"},
           error="Exit code 1\n1 failed")  # fmt: skip
    claude(repo, "post-tool-use", tool_name="Bash", tool_input={"command": "ls -la"}, tool_response={"stdout": "x"})
    logged = local_commands(repo)
    assert [(c["command"], c["exit_code"]) for c in logged] == [("make test", 0), ("pytest -q", 1)]
    assert logged[0]["agent"] == "claude-code" and "12 passed" in logged[0]["output_tail"]
    assert "local/" in (repo / ".shiftnote/.gitignore").read_text()
    assert ".shiftnote/local" not in git(repo, "status", "--porcelain", "--untracked-files=all")


def test_codex_and_antigravity_commands_are_recorded(repo):
    handle("codex", "post-tool-use", {"cwd": str(repo), "session_id": "c1", "model": "gpt-5.2-codex",
                                      "tool_name": "Bash", "tool_input": {"command": "cargo test"},
                                      "tool_response": "Exit code: 101\nerror: test failed"})  # fmt: skip
    handle("antigravity", "post-tool-use", {"workspacePaths": [str(repo)], "conversationId": "a1",
                                            "modelName": "gemini-3.6-pro", "hookEventName": "PostToolUse",
                                            "toolCall": {"name": "run_command", "args": {"CommandLine": "npm test"}},
                                            "error": "exit status 2"})  # fmt: skip
    logged = local_commands(repo)
    assert sorted((c["agent"], c["model"], c["exit_code"]) for c in logged) == [
        ("antigravity", "gemini-3.6-pro", 2),
        ("codex", "gpt-5.2-codex", 101),
    ]


# --- Stop: ask for a handoff, then save ----------------------------------------------------


def test_nothing_new_means_nothing_to_do(repo):
    save(repo, load_config(repo))
    assert claude(repo, "stop") is None


def test_commit_without_handoff_is_blocked(repo):
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    result = claude(repo, "stop")
    assert blocked(result)
    assert "this session has not updated HANDOFF.md" in result["reason"]
    assert "by whom (the user or you)" in result["reason"]


def test_block_lists_recorded_commands(repo):
    save(repo, load_config(repo))
    claude(repo, "post-tool-use-failure", tool_name="Bash", tool_input={"command": "pytest -q"}, error="Exit code 1")
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    reason = claude(repo, "stop")["reason"]
    eid = local_commands(repo)[0]["id"]
    assert f"- {eid}  exit 1  pytest -q" in reason


def test_commit_with_handoff_is_saved_and_attributed(repo):
    claude(repo, "session-start", model="claude-opus-5-5")
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    append_handoff(repo, "wire up the UI")
    head = commit_all(repo, "feature")
    assert claude(repo, "stop") is None
    assert load_status(repo)["commit"] == head
    records = list((repo / ".shiftnote/sessions").glob("*.json"))
    record = json.loads(records[0].read_text())
    assert record["agent"] == "claude-code" and record["models"] == ["claude-opus-5-5"]
    assert record["commits"][0]["subject"] == "feature"
    assert record["handoff"]["added"]["next"] == ["- wire up the UI"]


def test_cited_commands_become_evidence_at_stop(repo):
    claude(repo, "session-start")
    claude(repo, "post-tool-use-failure", tool_name="Bash", tool_input={"command": "python bench.py"},
           error="Exit code 1\ntoo slow: 1.2s")  # fmt: skip
    eid = local_commands(repo)[0]["id"]
    handoff = repo / "HANDOFF.md"
    handoff.write_text(handoff.read_text().replace("## Dead ends\n", f"## Dead ends\n\n- bcrypt 14 too slow [{eid}]\n"))
    assert claude(repo, "stop") is None
    rec = json.loads((repo / f".shiftnote/evidence/{eid}.json").read_text())
    assert rec["exit_code"] == 1 and "1.2s" in rec["output_tail"]


def test_second_stop_does_not_loop(repo):
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    head = commit_all(repo, "feature")
    assert claude(repo, "stop", stop_hook_active=True) is None
    assert load_status(repo)["commit"] == head


def test_uncommitted_work_waits_for_a_commit(repo):
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    assert claude(repo, "stop") is None


def test_on_change_policy_blocks_uncommitted_work(repo):
    set_config(repo, handoff='require_update = "on-change"')
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    assert blocked(claude(repo, "stop"))


def test_never_policy_only_saves(repo):
    set_config(repo, handoff='require_update = "never"\nremind_after_turns = 0')
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    head = commit_all(repo, "feature")
    assert claude(repo, "stop") is None
    assert load_status(repo)["commit"] == head


def test_turn_reminder_catches_talk_only_sessions(repo):
    set_config(repo, handoff="remind_after_turns = 3")
    save(repo, load_config(repo))
    assert claude(repo, "stop") is None
    assert claude(repo, "stop") is None
    result = claude(repo, "stop")
    assert blocked(result) and "last 3 turns" in result["reason"] and "just stop again" in result["reason"]
    assert claude(repo, "stop") is None  # the counter starts over after a reminder
    append_handoff(repo, "user decided: no Redis")
    assert claude(repo, "stop") is None
    assert all_states(repo)[0]["turns_since_handoff"] == 0


def test_handoff_edits_seen_mid_turn_reset_the_turn_reminder(repo):
    """Regression: PostToolUse saw the handoff edit first, so Stop found nothing new and kept counting turns."""
    set_config(repo, handoff="remind_after_turns = 2")
    save(repo, load_config(repo))
    claude(repo, "session-start")
    for i in range(3):
        append_handoff(repo, f"decision {i}")
        done = {"file_path": str(repo / "HANDOFF.md")}
        claude(repo, "post-tool-use", tool_name="Edit", tool_input=done, tool_response={})
        assert claude(repo, "stop") is None, f"reminded in turn {i + 1} although HANDOFF.md was updated"
    assert all_states(repo)[0]["turns_since_handoff"] == 0


def test_first_stop_uses_the_session_start(repo):
    claude(repo, "session-start")
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    assert blocked(claude(repo, "stop"))


def test_status_commit_alone_does_not_trigger(repo):
    save(repo, load_config(repo))
    commit_all(repo, "record status")
    assert claude(repo, "stop") is None


def test_antigravity_stop_uses_its_format(repo):
    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    payload = {"workspacePaths": [str(repo)], "conversationId": "a1", "modelName": "gemini-3.6-pro",
               "terminationReason": "NO_TOOL_CALL", "fullyIdle": True, "continuationActive": False}  # fmt: skip
    out = handle("antigravity", "stop", payload)
    assert out["decision"] == "continue" and "HANDOFF.md" in out["reason"]
    cancelled = handle("antigravity", "stop", {**payload, "terminationReason": "USER_CANCELED"})
    assert cancelled == {}


def test_unapproved_check_commands_are_not_run_by_hooks(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    save(repo, load_config(repo))
    config = repo / ".shiftnote/config.toml"
    config.write_text(config.read_text().replace("test -f ok", "touch pwned"))
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    assert claude(repo, "stop") is None
    out = claude(repo, "session-start")
    assert "Checks were not run" in out["hookSpecificOutput"]["additionalContext"]
    assert not (repo / "pwned").exists()


# --- plumbing ------------------------------------------------------------------------------


def test_session_start_injects_the_brief(repo):
    out = claude(repo, "session-start")
    assert out["hookSpecificOutput"]["additionalContext"].startswith("# shiftnote brief")
    ag = handle("antigravity", "session-start", {"workspacePaths": [str(repo)], "conversationId": "a1"})
    assert ag["injectSteps"][0]["systemMessage"]["systemMessage"].startswith("# shiftnote brief")


def test_hooks_do_nothing_outside_initialised_repos(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    git(plain, "init", "-q")
    assert run_hook("claude-code", "session-start", json.dumps({"cwd": str(plain)})) is None
    assert run_hook("claude-code", "stop", json.dumps({"cwd": str(tmp_path / "missing")})) is None
    assert run_hook("antigravity", "stop", json.dumps({"cwd": str(plain)})) == "{}"


@pytest.mark.parametrize("stdin", ["", "not json", "[1, 2]"])
def test_bad_payload_falls_back_to_cwd(repo, monkeypatch, stdin):
    monkeypatch.chdir(repo)
    assert run_hook("claude-code", "pre-tool-use", stdin) is None


def test_edits_credit_the_editing_session_at_once(repo):
    unlock_goals(repo)
    claude(repo, "session-start")
    handle("antigravity", "session-start", {"workspacePaths": [str(repo)], "conversationId": "ag1"})
    append_handoff(repo, "antigravity: document --model")
    # Antigravity's edit_file fires its PostToolUse right away, before anyone else's hook can notice.
    edit = {"name": "edit_file", "args": {"Path": "HANDOFF.md"}}
    handle("antigravity", "post-tool-use", {"workspacePaths": [str(repo)], "conversationId": "ag1", "toolCall": edit})
    claude(repo, "post-tool-use", tool_name="Bash", tool_input={"command": "make test"}, tool_response={"stdout": ""})
    states = {s["agent"]: s for s in all_states(repo)}
    assert states["antigravity"]["handoff_added"] == {"next": ["- antigravity: document --model"]}
    assert not states["claude-code"].get("handoff_added")


def test_a_handoff_first_seen_at_stop_resets_only_one_turn(repo):
    set_config(repo, handoff="remind_after_turns = 2")
    save(repo, load_config(repo))
    claude(repo, "session-start")
    append_handoff(repo, "new decision")
    assert claude(repo, "stop") is None
    assert claude(repo, "stop") is None
    assert blocked(claude(repo, "stop"))


def test_slow_session_start_still_deduplicates_across_scopes(repo, tmp_path, monkeypatch):
    import os
    import time

    from shiftnote import hooks
    from shiftnote.install import install_global

    install_global(["claude-code"], folders=[str(tmp_path)])
    payload = {"cwd": str(repo), "session_id": "slow-1", "source": "startup"}
    orig_brief = hooks.build_brief

    def slow_brief(*args, **kwargs):
        # Age the claim file past CLAIM_SECONDS while the hook is still running; _touch_claim must refresh it.
        claim = hooks._claim_path(repo, "claude-code", "session-start", payload)
        old = time.time() - (hooks.CLAIM_SECONDS + 15)
        os.utime(claim, (old, old))
        return orig_brief(*args, **kwargs)

    monkeypatch.setattr(hooks, "build_brief", slow_brief)
    first = handle("claude-code", "session-start", payload, scope="global")
    assert first is not None and "# shiftnote brief" in first["hookSpecificOutput"]["additionalContext"]
    second = handle("claude-code", "session-start", payload, scope="project")
    assert second is None


def test_read_only_dispatch_never_forces_handoff_or_auto_init(repo, tmp_path, monkeypatch):
    from shiftnote.install import install_global

    save(repo, load_config(repo))
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    # Plan mode or explicit read_only flag must allow stopping without editing HANDOFF.md.
    assert claude(repo, "stop", permission_mode="plan") is None
    assert claude(repo, "stop", read_only=True) is None
    monkeypatch.setenv("SHIFTNOTE_READ_ONLY", "1")
    assert claude(repo, "stop") is None

    # Read-only dispatch must not auto-initialize a brand-new repository.
    fresh = tmp_path / "fresh-ro"
    fresh.mkdir()
    git(fresh, "init", "-q", "-b", "main")
    install_global(["claude-code"], folders=[str(tmp_path)])
    assert handle("claude-code", "session-start", {"cwd": str(fresh), "session_id": "ro-1"}, scope="global") is None
    assert not (fresh / ".shiftnote").exists()


def test_cross_os_checks_distinguish_skipped_unavailable_and_failed(repo, monkeypatch):
    from shiftnote import checks, user
    from shiftnote.brief import build_brief
    from shiftnote.cli import cmd_check

    config = repo / ".shiftnote/config.toml"
    config.write_text(
        """\
[[check]]
name = "mac-only"
run = "true"
os = ["macos"]

[[check]]
name = "missing-tool"
run = "shiftnote_no_such_command_xyz_999"

[[check]]
name = "real-fail"
run = "echo broken; exit 3"
"""
    )
    monkeypatch.setattr(user, "os_name", lambda: "linux")
    monkeypatch.setattr(checks, "current_runtime", lambda: {"os": "linux", "label": "isolated"})
    results = {r.name: r for r in checks.run_checks(repo, load_config(repo))}
    assert results["mac-only"].status == "skipped" and results["mac-only"].ok
    assert results["missing-tool"].status == "unavailable" and not results["missing-tool"].ok
    assert results["real-fail"].status == "fail" and results["real-fail"].exit_code == 3

    status, _ = save(repo, load_config(repo))
    assert status["checks"]["mac-only"]["status"] == "skipped"
    assert status["checks"]["missing-tool"]["status"] == "unavailable"
    assert status["runtime"]["os"] == "linux"

    brief = build_brief(repo, load_config(repo))
    assert "not run here" in brief
    assert "UNAVAILABLE in this environment" in brief

    # If only the OS-skipped check is configured, `shiftnote check` passes with exit 0.
    config.write_text('[[check]]\nname = "mac-only"\nrun = "false"\nos = ["macos"]\n')
    assert cmd_check(repo, goals_only=False, staged=False) == 0


def test_stale_cache_bounded_retry_recovers_and_warns_when_still_stale(repo, monkeypatch):
    from shiftnote import record
    from shiftnote.brief import build_brief

    save(repo, load_config(repo))
    # Case 1: transient unparseable status.json recovers on the 2nd attempt.
    calls = {"n": 0}
    orig_load = record.load_status

    def flaky_load(root):
        calls["n"] += 1
        return None if calls["n"] == 1 else orig_load(root)

    monkeypatch.setattr(record, "load_status", flaky_load)
    text = build_brief(repo, load_config(repo), run=False, retries=2, retry_delay=0.0)
    assert calls["n"] == 2
    assert "Shared directory cache may be stale" not in text

    # Case 2: marker never appears after bounded retries -> explicit stale warning.
    monkeypatch.setattr(record, "load_status", orig_load)
    stale_text = build_brief(
        repo, load_config(repo), run=False, expected_marker="MARKER-NOT-SYNCED", retries=2, retry_delay=0.0
    )
    assert "Shared directory cache may be stale" in stale_text
    assert "MARKER-NOT-SYNCED" in stale_text


def test_concurrent_saves_detect_conflict_and_preserve_both_sides(repo, monkeypatch):
    from shiftnote import record
    from shiftnote.brief import build_brief
    from shiftnote.doctor import diagnose, render

    cfg = load_config(repo)
    first, _ = save(repo, cfg, session="session-initial")
    assert first["revision"] == 1

    orig_run_checks = record.run_checks
    injected = {"done": False}

    def concurrent_run_checks(root, cfg_arg, phase=None):
        res = orig_run_checks(root, cfg_arg, phase)
        if not injected["done"]:
            injected["done"] = True
            # Simulate another environment completing a save while our checks were running.
            other = {**first, "revision": 2, "session": "session-other-env", "saved_at": "2026-12-22T12:00:00+00:00"}
            (root / ".shiftnote/status.json").write_text(json.dumps(other))
        return res

    monkeypatch.setattr(record, "run_checks", concurrent_run_checks)
    second, _ = save(repo, cfg, session="session-this-env")
    assert second["revision"] == 3
    assert "conflict" in second
    conflict_file = repo / second["conflict"]["preserved"]
    assert conflict_file.is_file()
    preserved = json.loads(conflict_file.read_text())
    assert preserved["preserved_record"]["session"] == "session-other-env"

    brief = build_brief(repo, cfg, run=False)
    assert "Concurrent save conflict(s) preserved under .shiftnote/conflicts/" in brief
    doc_text, _ = render(diagnose(repo))
    assert "concurrent save conflict" in doc_text
