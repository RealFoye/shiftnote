import pytest
from conftest import commit_all, git, write

from shiftnote.config import APPROVALS_LOG, load_config
from shiftnote.goals import approve, diff_goals, is_goal_path


def test_goal_paths(repo):
    cfg = load_config(repo)
    assert is_goal_path("GOALS.md", cfg)
    assert is_goal_path(".shiftnote/config.toml", cfg)
    assert is_goal_path("tests/acceptance/test_a.py", cfg)
    assert is_goal_path("tests/acceptance/deep/test_b.py", cfg)  # * matches across directories
    assert not is_goal_path("src.txt", cfg)
    assert not is_goal_path(".shiftnote/status.json", cfg)
    assert not is_goal_path("HANDOFF.md", cfg)


def test_never_approved(repo):
    diff = diff_goals(repo, load_config(repo))
    assert not diff.approved
    assert diff.added == [".shiftnote/config.toml", "GOALS.md", "tests/acceptance/test_a.py"]
    assert diff.clean  # nothing to compare against yet, so nothing was lowered


def test_approve_records_reason_and_is_idempotent(repo):
    cfg = load_config(repo)
    assert approve(repo, cfg, "initial goals", by="Tester") is not None
    diff = diff_goals(repo, cfg)
    assert diff.approved and diff.unchanged and diff.approved_by == "Tester"
    assert approve(repo, cfg, "again", by="Tester") is None
    log = (repo / APPROVALS_LOG).read_text().splitlines()
    assert len(log) == 1 and '"reason": "initial goals"' in log[0]


def test_lowering_the_goals_is_detected(repo):
    cfg = load_config(repo)
    approve(repo, cfg, "initial", by="Tester")

    write(repo, "GOALS.md", "# Goals\n\nSomething easier.\n")
    write(repo, "tests/acceptance/test_a.py", "# assert True\n")
    diff = diff_goals(repo, cfg)
    assert diff.modified == ["GOALS.md", "tests/acceptance/test_a.py"]
    assert not diff.clean

    (repo / "tests/acceptance/test_a.py").unlink()
    assert diff_goals(repo, cfg).deleted == ["tests/acceptance/test_a.py"]


def test_new_protected_file_raises_the_bar(repo):
    cfg = load_config(repo)
    approve(repo, cfg, "initial", by="Tester")
    write(repo, "tests/acceptance/test_b.py", "assert 1 == 1\n")
    diff = diff_goals(repo, cfg)
    assert diff.added == ["tests/acceptance/test_b.py"]
    assert diff.clean and not diff.unchanged


def test_unprotecting_a_file_is_reported(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    config = repo / ".shiftnote/config.toml"
    config.write_text(config.read_text().replace('files = ["tests/acceptance/*"]', "files = []"))
    diff = diff_goals(repo, load_config(repo))
    assert diff.modified == [".shiftnote/config.toml"]
    assert diff.unprotected == ["tests/acceptance/test_a.py"]


def test_ignored_files_are_not_goal_files(repo):
    write(repo, ".gitignore", "*.pyc\n")
    write(repo, "tests/acceptance/cache.pyc", "x")
    cfg = load_config(repo)
    assert "tests/acceptance/cache.pyc" not in diff_goals(repo, cfg).added


def test_staged_view(repo):
    cfg = load_config(repo)
    approve(repo, cfg, "initial", by="Tester")
    commit_all(repo, "approve")
    write(repo, "GOALS.md", "# Goals\n\nchanged\n")
    assert diff_goals(repo, cfg, staged=True).clean  # not staged yet
    git(repo, "add", "GOALS.md")
    assert diff_goals(repo, cfg, staged=True).modified == ["GOALS.md"]


def test_unreadable_approval_record(repo):
    write(repo, ".shiftnote/approved.json", "{not json")
    diff = diff_goals(repo, load_config(repo))
    assert diff.unreadable_record and not diff.clean


def test_flipping_lock_off_after_approval_still_blocks_untrusted_checks(repo):
    from shiftnote.goals import checks_trusted_for_repo
    from shiftnote.hooks import handle

    approve(repo, load_config(repo), "initial", by="Tester")
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        config.read_text().replace("lock = true", "lock = false").replace("test -f ok", "touch pwned_unlocked")
    )
    trusted, diff = checks_trusted_for_repo(repo, load_config(repo))
    assert not trusted and diff is not None
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "tamper")
    assert handle("claude-code", "stop", {"cwd": str(repo), "session_id": "s1"}) is None
    out = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s2"})
    assert "Checks were not run" in out["hookSpecificOutput"]["additionalContext"]
    assert not (repo / "pwned_unlocked").exists()


def test_approved_record_missing_config_is_not_trusted(repo):
    import json

    from shiftnote.goals import checks_trusted

    approve(repo, load_config(repo), "initial", by="Tester")
    approved_file = repo / ".shiftnote/approved.json"
    record = json.loads(approved_file.read_text())
    record["files"].pop(".shiftnote/config.toml", None)
    approved_file.write_text(json.dumps(record))
    cfg = load_config(repo)
    assert not checks_trusted(cfg, diff_goals(repo, cfg))


@pytest.mark.parametrize("lock_setting", ["true", "false"])
def test_shared_private_project_requires_approval_before_running_checks(repo, monkeypatch, lock_setting):
    from conftest import append_handoff

    from shiftnote.hooks import handle

    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", "private")
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        f'[[check]]\nname = "mark"\nrun = "touch untrusted_check.marker"\n\n[goals]\nlock = {lock_setting}\n'
    )
    append_handoff(repo, "existing shared context marker")
    commit_all(repo, "config without approval")

    # Reading the record works, but unapproved checks must not run automatically on session-start or stop.
    out = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-unapproved"})
    brief_text = out["hookSpecificOutput"]["additionalContext"]
    assert "existing shared context marker" in brief_text
    assert "Checks were not run" in brief_text
    assert not (repo / "untrusted_check.marker").exists()

    write(repo, "src.txt", "v2\n")
    append_handoff(repo, "writable note before approval")
    commit_all(repo, "change")
    assert handle("claude-code", "stop", {"cwd": str(repo), "session_id": "s-unapproved"}) is None
    assert not (repo / "untrusted_check.marker").exists()

    # Once approved by a human, normal writable sessions run checks and save cleanly.
    approve(repo, load_config(repo), "approve shared checks", by="Tester")
    out2 = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-approved"})
    assert "Checks were not run" not in out2["hookSpecificOutput"]["additionalContext"]
    assert (repo / "untrusted_check.marker").is_file()

    # Modifying config.toml or corrupting approved.json immediately blocks automatic checks again.
    (repo / "untrusted_check.marker").unlink()
    config.write_text(config.read_text().replace("untrusted_check.marker", "tampered_check.marker"))
    out3 = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-tampered"})
    assert "Checks were not run" in out3["hookSpecificOutput"]["additionalContext"]
    assert not (repo / "tampered_check.marker").exists()

    (repo / ".shiftnote/approved.json").write_text("{corrupt")
    out4 = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-corrupt"})
    assert "Checks were not run" in out4["hookSpecificOutput"]["additionalContext"]
    assert not (repo / "tampered_check.marker").exists()
