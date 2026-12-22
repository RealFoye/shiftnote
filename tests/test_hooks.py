import json

import pytest
from conftest import (
    CMD_FALSE,
    CMD_OK,
    CMD_TRUE,
    append_handoff,
    commit_all,
    exit_cmd,
    git,
    set_config,
    sleep_cmd,
    toml_str,
    touch_cmd,
    unlock_goals,
    write,
)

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
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            f"run = {toml_str(CMD_OK)}", f"run = {toml_str(touch_cmd('pwned'))}"
        ),
        encoding="utf-8",
    )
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
        f"""\
[[check]]
name = "mac-only"
run = {toml_str(CMD_TRUE)}
os = ["macos"]

[[check]]
name = "missing-tool"
run = "shiftnote_no_such_command_xyz_999"

[[check]]
name = "real-fail"
run = {toml_str(exit_cmd(3, "broken"))}
""",
        encoding="utf-8",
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
    config.write_text(f'[[check]]\nname = "mac-only"\nrun = {toml_str(CMD_FALSE)}\nos = ["macos"]\n', encoding="utf-8")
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


def _snapshot_tree_bytes(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.mark.parametrize("agent", ["claude-code", "codex", "antigravity"])
@pytest.mark.parametrize("storage", ["repo", "private"])
def test_read_only_sessions_have_zero_repo_side_effects_for_all_agents(repo, tmp_path, monkeypatch, agent, storage):
    from shiftnote.evidence import run_and_record
    from shiftnote.install import install_global
    from shiftnote.session import Identity, start_session
    from shiftnote.user import list_receipts

    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", storage)
    # Seed an existing handoff entry, saved evidence, and a check that creates a marker file if executed.
    cur = start_session(repo, Identity("codex", "seed-1", "gpt-5.2-codex"))
    _, ev = run_and_record(repo, cur, CMD_TRUE, cwd=repo)
    append_handoff(repo, f"existing context backed by [{ev['id']}]")
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        f'[[check]]\nname = "mark"\nrun = {toml_str(touch_cmd("check_ran.marker"))}\n\n[goals]\nlock = true\n',
        encoding="utf-8",
    )
    commit_all(repo, "seed")
    # Remove any local dir files created during seeding so seen.json absence is also verified.
    seen_file = repo / ".shiftnote/local/seen.json"
    if seen_file.exists():
        seen_file.unlink()

    def base_payload(sid, extra=None):
        if agent == "antigravity":
            data = {"workspacePaths": [str(repo)], "conversationId": sid, "modelName": "gemini-4-neon"}
        else:
            model = "claude-opus-5-5" if agent == "claude-code" else "gpt-5.2"
            data = {"cwd": str(repo), "session_id": sid, "model": model}
        if extra:
            data.update(extra)
        return data

    ro_extra = {"permission_mode": "plan", "read_only": True} if agent == "claude-code" else {"read_only": True}
    before = _snapshot_tree_bytes(repo)

    start_out = handle(agent, "session-start", base_payload("ro-1", ro_extra))
    brief_text = (
        start_out["injectSteps"][0]["systemMessage"]["systemMessage"]
        if agent == "antigravity"
        else start_out["hookSpecificOutput"]["additionalContext"]
    )
    assert f"existing context backed by [{ev['id']}]" in brief_text
    assert "Not re-run: this session is read-only" in brief_text
    assert "This session is read-only" in brief_text

    if agent == "antigravity":
        tool_extra = {
            **ro_extra,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "python3 -c 'print(1)'"}},
            "result": "Command exited with code 0.\n\nCommand output:\n1",
        }
    else:
        tool_extra = {
            **ro_extra,
            "tool_name": "Bash",
            "tool_input": {"command": "python3 -c 'print(1)'"},
            "tool_response": {"stdout": "1"},
        }
    assert handle(agent, "post-tool-use", base_payload("ro-1", tool_extra)) in (None, {})
    if agent == "claude-code":
        fail_payload = base_payload("ro-1", {**tool_extra, "error": "Exit code 1"})
        assert handle(agent, "post-tool-use-failure", fail_payload) is None
        assert handle(agent, "stop-failure", base_payload("ro-1", {**ro_extra, "error": "rate_limit"})) is None
    assert handle(agent, "stop", base_payload("ro-1", ro_extra)) in (None, {})

    assert not (repo / "check_ran.marker").exists()
    assert not seen_file.exists()
    assert _snapshot_tree_bytes(repo) == before
    # Per-machine private receipts still record that this environment saw the hook.
    assert list_receipts(repo, agent)

    # Uninitialized repo: read-only global hooks leave it completely untouched (no auto-init).
    fresh = tmp_path / f"fresh-{agent}-{storage}"
    fresh.mkdir()
    git(fresh, "init", "-q", "-b", "main")
    install_global([agent], folders=[str(tmp_path)], storage=storage)
    before_fresh = _snapshot_tree_bytes(fresh)
    fresh_payload = (
        {"workspacePaths": [str(fresh)], "conversationId": "ro-fresh", **ro_extra}
        if agent == "antigravity"
        else {"cwd": str(fresh), "session_id": "ro-fresh", **ro_extra}
    )
    assert handle(agent, "session-start", fresh_payload, scope="global") in (None, {})
    assert handle(agent, "stop", fresh_payload, scope="global") in (None, {})
    assert not (fresh / ".shiftnote").exists()
    assert _snapshot_tree_bytes(fresh) == before_fresh

    # Next normal writable session (after human approval) still runs checks and saves cleanly.
    approve(repo, load_config(repo), "approve for writable session", by="Tester")
    commit_all(repo, "approved")
    w_out = handle(agent, "session-start", base_payload("rw-1"))
    assert w_out is not None
    assert (repo / "check_ran.marker").is_file()
    append_handoff(repo, f"writable follow-up by {agent}")
    write(repo, "src.txt", f"writable-{agent}-{storage}\n")
    head = commit_all(repo, "writable work")
    assert handle(agent, "stop", base_payload("rw-1")) in (None, {})
    assert load_status(repo)["commit"] == head


def test_save_lock_timeout_release_retry_creation_failure_and_multiprocess_contention(repo, monkeypatch, capsys):
    import os
    import subprocess
    import sys

    from shiftnote import hooks
    from shiftnote.user import repo_state_dir

    cfg = load_config(repo)
    s1, _ = save(repo, cfg, session="initial")
    assert s1["revision"] == 1
    env = {**os.environ, "SHIFTNOTE_LOCK_TIMEOUT": "0.25"}

    # 1. Hold .save.lock in another subprocess past timeout: CLI fails non-zero, preserves pending, keeps rev 1.
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import os, sys; p = sys.argv[1]; "
                "fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644); "
                "os.write(fd, b'holder\\n'); os.close(fd); "
                "print('LOCKED', flush=True); sys.stdin.read(); os.unlink(p)"
            ),
            str(repo / ".shiftnote/.save.lock"),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "LOCKED"
        blocked_cli = subprocess.run(
            [sys.executable, "-m", "shiftnote", "save", "--agent", "codex"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
        )
        assert blocked_cli.returncode != 0
        assert "could not acquire save lock" in blocked_cli.stderr
        assert "Retry" in blocked_cli.stderr
        assert load_status(repo)["revision"] == 1
        assert load_status(repo)["session"] == "initial"
        pending_files = list((repo / ".shiftnote/conflicts").glob("pending-status-*.json"))
        assert pending_files

        # Hook stop while locked must stay exit-0 resilient, warn on stderr, and NOT overwrite status.json.
        write(repo, "src.txt", "hook-locked\n")
        append_handoff(repo, "note while locked")
        commit_all(repo, "locked commit")
        monkeypatch.setenv("SHIFTNOTE_LOCK_TIMEOUT", "0.2")
        stop_stdin = json.dumps({"cwd": str(repo), "session_id": "hk1", "stop_hook_active": True})
        monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(stop_stdin))
        assert hooks.main("claude-code", "stop") == 0
        assert "save did not complete" in capsys.readouterr().err
        assert load_status(repo)["revision"] == 1
    finally:
        holder.stdin.close()
        holder.wait(timeout=5)

    # 2. After lock release, retry succeeds and advances revision cleanly.
    retried = subprocess.run(
        [sys.executable, "-m", "shiftnote", "save", "--agent", "codex"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )
    assert retried.returncode == 0, retried.stderr
    assert load_status(repo)["revision"] == 2

    # 3. Lock creation failure (unwritable .shiftnote + conflicts): CLI fails non-zero, rev 2 stays, fallback saved.
    state_dir = repo / ".shiftnote"
    conflicts_dir = state_dir / "conflicts"
    if os.name == "posix":
        conflicts_dir.chmod(0o555)
        state_dir.chmod(0o555)
        try:
            unwritable = subprocess.run(
                [sys.executable, "-m", "shiftnote", "save", "--agent", "codex"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        finally:
            state_dir.chmod(0o755)
            conflicts_dir.chmod(0o755)
    else:
        # On Windows NTFS, chmod(0o555) does not block directory writes; simulate lock/conflicts creation errors.
        import shutil

        lock_dir = state_dir / ".save.lock"
        lock_dir.mkdir()
        shutil.rmtree(conflicts_dir)
        conflicts_dir.write_text("blocker", encoding="utf-8")
        try:
            unwritable = subprocess.run(
                [sys.executable, "-m", "shiftnote", "save", "--agent", "codex"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        finally:
            lock_dir.rmdir()
            conflicts_dir.unlink()
            conflicts_dir.mkdir()
    assert unwritable.returncode != 0
    assert "could not acquire save lock" in unwritable.stderr
    assert load_status(repo)["revision"] == 2
    assert list((repo_state_dir(repo) / "pending").glob("pending-status-*.json"))

    # 4. Normal two-process contention: lock serializes writes, revision increments, both sides stay recoverable.
    (repo / ".shiftnote/config.toml").write_text(
        f'[[check]]\nname = "slow"\nrun = {toml_str(sleep_cmd(0.35))}\n', encoding="utf-8"
    )
    contend_env = {**os.environ, "SHIFTNOTE_LOCK_TIMEOUT": "5.0"}
    p1 = subprocess.Popen(
        [sys.executable, "-m", "shiftnote", "save", "--agent", "codex"],
        cwd=repo,
        env=contend_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p2 = subprocess.Popen(
        [sys.executable, "-m", "shiftnote", "save", "--agent", "antigravity"],
        cwd=repo,
        env=contend_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = p1.communicate(timeout=15)
    out2, err2 = p2.communicate(timeout=15)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2
    final_status = load_status(repo)
    assert final_status["revision"] == 4
    displaced = list((repo / ".shiftnote/conflicts").glob("status-rev3-*.json"))
    assert displaced, f"expected displaced rev3 conflict file; stdout1={out1!r}, stdout2={out2!r}"
    preserved_rec = json.loads(displaced[0].read_text())["preserved_record"]
    assert preserved_rec["revision"] == 3
    assert preserved_rec["session"] != final_status["session"]


def test_write_record_lock_timeout_does_not_overwrite_and_preserves_pending(repo):
    from shiftnote.session import Identity, start_session, write_record
    from shiftnote.util import LockError

    st = start_session(repo, Identity("codex", "wr-lock-1", "gpt-5.2-codex"))
    st["commits"] = [{"sha": "a" * 40, "subject": "first"}]
    first = write_record(repo, st)
    assert first is not None

    lock_file = repo / ".shiftnote/sessions" / f".{st['key']}.lock"
    lock_file.write_text("99999\n")
    st["commits"].append({"sha": "b" * 40, "subject": "second"})
    try:
        with pytest.raises(LockError) as exc_info:
            write_record(repo, st, lock_timeout=0.15)
        assert exc_info.value.pending_path
        assert (repo / exc_info.value.pending_path).is_file()
        # Existing public session record must remain untouched.
        on_disk = json.loads((repo / ".shiftnote/sessions" / f"{st['key']}.json").read_text())
        assert [c["subject"] for c in on_disk["commits"]] == ["first"]
    finally:
        lock_file.unlink(missing_ok=True)

    # After lock release, retry succeeds and merges both commits.
    updated = write_record(repo, st, lock_timeout=0.5)
    assert [c["subject"] for c in updated["commits"]] == ["first", "second"]


def test_read_fresh_state_default_handoff_digest_four_cases(repo, monkeypatch):
    from shiftnote import record

    # Case 1: Legacy status.json without handoff_sha256 -> no false mismatch warning.
    save(repo, load_config(repo))
    status_file = repo / ".shiftnote/status.json"
    legacy = json.loads(status_file.read_text())
    del legacy["handoff_sha256"]
    status_file.write_text(json.dumps(legacy))
    _, _, warn_legacy = record.read_fresh_state(repo, retries=1, delay=0.0)
    assert warn_legacy is None

    # Case 2: Normal unsaved HANDOFF.md edit -> neutral warning, never overwrites HANDOFF.md.
    save(repo, load_config(repo))
    append_handoff(repo, "local unsaved edit")
    expected_text = (repo / "HANDOFF.md").read_text()
    _, got_text, warn_edit = record.read_fresh_state(repo, retries=1, delay=0.0)
    assert got_text == expected_text
    assert (repo / "HANDOFF.md").read_text() == expected_text
    assert warn_edit is not None and "unsaved handoff edit" in warn_edit and "cache delay" in warn_edit

    # Case 3: Mount sees new status.json first, old HANDOFF.md lags.
    old_text = (repo / "HANDOFF.md").read_text()
    new_text = old_text + "\n- MOUNT-NEW-HANDOFF\n"
    (repo / "HANDOFF.md").write_text(new_text)
    save(repo, load_config(repo))
    # 3a: stays old after bounded retries -> warns by default (no explicit markers passed).
    (repo / "HANDOFF.md").write_text(old_text)
    _, _, warn_old_handoff = record.read_fresh_state(repo, retries=1, delay=0.0)
    assert warn_old_handoff is not None and "does not match the digest" in warn_old_handoff
    # 3b: HANDOFF.md catches up on attempt 2 -> retries and clears warning.
    orig_load = record.load_status
    calls = {"n": 0}

    def refresh_handoff_on_second(root):
        calls["n"] += 1
        if calls["n"] == 2:
            (root / "HANDOFF.md").write_text(new_text)
        return orig_load(root)

    monkeypatch.setattr(record, "load_status", refresh_handoff_on_second)
    _, synced_text, warn_recovered = record.read_fresh_state(repo, retries=2, delay=0.0)
    assert calls["n"] == 2 and warn_recovered is None and "MOUNT-NEW-HANDOFF" in synced_text
    monkeypatch.setattr(record, "load_status", orig_load)

    # Case 4: Mount sees new HANDOFF.md first, old status.json lags.
    old_status = status_file.read_text()
    newer_text = new_text + "\n- MOUNT-NEWER-BODY\n"
    (repo / "HANDOFF.md").write_text(newer_text)
    save(repo, load_config(repo))
    new_status = status_file.read_text()
    # 4a: status.json stays old -> default check warns.
    status_file.write_text(old_status)
    _, _, warn_old_status = record.read_fresh_state(repo, retries=1, delay=0.0)
    assert warn_old_status is not None and "does not match the digest" in warn_old_status
    # 4b: status.json catches up on attempt 2 -> retries and clears warning.
    calls2 = {"n": 0}

    def refresh_status_on_second(root):
        calls2["n"] += 1
        if calls2["n"] == 2:
            status_file.write_text(new_status)
        return orig_load(root)

    monkeypatch.setattr(record, "load_status", refresh_status_on_second)
    _, _, warn_recovered2 = record.read_fresh_state(repo, retries=2, delay=0.0)
    assert calls2["n"] == 2 and warn_recovered2 is None
