from conftest import CMD_OK, CMD_TRUE, commit_all, git, toml_str, touch_cmd, write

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
        config.read_text(encoding="utf-8")
        .replace("lock = true", "lock = false")
        .replace(f"run = {toml_str(CMD_OK)}", f"run = {toml_str(touch_cmd('pwned_unlocked'))}"),
        encoding="utf-8",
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


def test_shared_private_locked_project_requires_approval_before_running_checks(repo, monkeypatch):
    from conftest import append_handoff

    from shiftnote import cli
    from shiftnote.goals import checks_trusted_for_repo
    from shiftnote.hooks import handle

    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", "private")
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        f'[[check]]\nname = "mark"\nrun = {toml_str(touch_cmd("untrusted_check.marker"))}\n\n[goals]\nlock = true\n',
        encoding="utf-8",
    )
    append_handoff(repo, "existing shared context marker")
    commit_all(repo, "config without approval")

    # Reading the record works, but unapproved checks must not run automatically on session-start or stop.
    out = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-unapproved"})
    brief_text = out["hookSpecificOutput"]["additionalContext"]
    assert "existing shared context marker" in brief_text
    assert "Checks were not run" in brief_text
    assert "shiftnote approve" in brief_text
    assert not (repo / "untrusted_check.marker").exists()

    write(repo, "src.txt", "v2\n")
    append_handoff(repo, "writable note before approval")
    commit_all(repo, "change")
    assert handle("claude-code", "stop", {"cwd": str(repo), "session_id": "s-unapproved"}) is None
    assert not (repo / "untrusted_check.marker").exists()

    # Running `shiftnote check` does NOT bypass [goals] lock = true.
    monkeypatch.chdir(repo)
    assert cli.main(["check"]) == 0
    (repo / "untrusted_check.marker").unlink()
    assert not checks_trusted_for_repo(repo, load_config(repo))[0]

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


def test_shared_private_unlocked_project_uses_per_machine_config_trust(repo, tmp_path, monkeypatch):
    from conftest import append_handoff

    from shiftnote import cli
    from shiftnote.goals import checks_trusted_for_repo
    from shiftnote.hooks import handle

    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", "private")
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        f'[[check]]\nname = "mark"\nrun = {toml_str(touch_cmd("shared_check.marker"))}\n\n[goals]\nlock = false\n',
        encoding="utf-8",
    )
    append_handoff(repo, "shared unlocked context")
    commit_all(repo, "unlocked shared config")

    # Unrecognized config.toml does not run unattended; brief tells the agent to ask in chat and run `shiftnote check`.
    out = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-new"})
    brief_text = out["hookSpecificOutput"]["additionalContext"]
    assert "shared unlocked context" in brief_text
    assert "Checks were not run automatically" in brief_text
    assert "Show the check command(s) in .shiftnote/config.toml to the user" in brief_text
    assert "`shiftnote check`" in brief_text
    assert "shiftnote approve" not in brief_text
    assert not (repo / "shared_check.marker").exists()

    write(repo, "src.txt", "v2\n")
    append_handoff(repo, "note before check")
    commit_all(repo, "change before trust")
    assert handle("claude-code", "stop", {"cwd": str(repo), "session_id": "s-new"}) is None
    assert not (repo / "shared_check.marker").exists()

    # Once confirmed in chat and verified with `shiftnote check`, hooks trust this exact config on this machine.
    monkeypatch.chdir(repo)
    assert cli.main(["check"]) == 0
    assert (repo / "shared_check.marker").is_file()
    (repo / "shared_check.marker").unlink()
    assert checks_trusted_for_repo(repo, load_config(repo)) == (True, None)

    out2 = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-trusted"})
    assert "Checks were not run" not in out2["hookSpecificOutput"]["additionalContext"]
    assert (repo / "shared_check.marker").is_file()
    (repo / "shared_check.marker").unlink()

    # Editing config.toml (e.g. from another environment) immediately invalidates local trust.
    config.write_text(config.read_text().replace("shared_check.marker", "changed_check.marker"))
    out3 = handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "s-changed"})
    out3_ctx = out3["hookSpecificOutput"]["additionalContext"]
    assert "Show the check command(s) in .shiftnote/config.toml to the user" in out3_ctx
    assert not (repo / "changed_check.marker").exists()

    # A no-op `save --if-needed` (e.g. when a brief-only check is added) must not trust the modified config.
    assert cli.main(["save"]) == 0
    assert (repo / "changed_check.marker").is_file()
    (repo / "changed_check.marker").unlink()
    config.write_text(
        config.read_text(encoding="utf-8")
        + f'\n[[check]]\nname = "extra"\nrun = {toml_str(touch_cmd("brief_only.marker"))}\nwhen = ["brief"]\n',
        encoding="utf-8",
    )
    assert cli.main(["save", "--if-needed"]) == 0
    assert not (repo / "brief_only.marker").exists()
    assert not checks_trusted_for_repo(repo, load_config(repo))[0]

    # Trust is per-machine (stored under XDG_STATE_HOME): another machine does not inherit it.
    assert cli.main(["check"]) == 0
    assert (repo / "brief_only.marker").is_file()
    assert checks_trusted_for_repo(repo, load_config(repo)) == (True, None)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "other-machine-state"))
    assert checks_trusted_for_repo(repo, load_config(repo)) == (False, None)


def test_shared_private_init_and_global_install_trust_existing_unlocked_projects(tmp_path, monkeypatch):
    from shiftnote import cli, scaffold
    from shiftnote.goals import checks_trusted_for_repo
    from shiftnote.install import install_global

    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", "private")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    # 1. Explicit `init(..., auto=False)` trusts its own generated config on this machine.
    local_proj = workspace / "local-proj"
    local_proj.mkdir()
    git(local_proj, "init", "-q", "-b", "main")
    git(local_proj, "config", "user.name", "Tester")
    git(local_proj, "config", "user.email", "tester@example.com")
    write(local_proj, "pyproject.toml", '[project]\nname = "demo"\n')
    scaffold.init(local_proj)
    assert checks_trusted_for_repo(local_proj, load_config(local_proj)) == (True, None)

    # 2. Existing unlocked repo created elsewhere starts untrusted, then becomes trusted upon `install_global`.
    unlocked_proj = workspace / "unlocked-proj"
    unlocked_proj.mkdir()
    git(unlocked_proj, "init", "-q", "-b", "main")
    git(unlocked_proj, "config", "user.name", "Tester")
    git(unlocked_proj, "config", "user.email", "tester@example.com")
    scaffold.init(unlocked_proj, auto=True)
    write(
        unlocked_proj,
        ".shiftnote/config.toml",
        f'[[check]]\nname = "ok"\nrun = {toml_str(CMD_TRUE)}\n\n[goals]\nlock = false\n',
    )
    commit_all(unlocked_proj, "init unlocked")
    assert checks_trusted_for_repo(unlocked_proj, load_config(unlocked_proj)) == (False, None)

    # 3. Existing locked repo or repo with approved.json stays untrusted across `install_global` and `shiftnote check`.
    locked_proj = workspace / "locked-proj"
    locked_proj.mkdir()
    git(locked_proj, "init", "-q", "-b", "main")
    git(locked_proj, "config", "user.name", "Tester")
    git(locked_proj, "config", "user.email", "tester@example.com")
    scaffold.init(locked_proj, auto=True)
    write(
        locked_proj,
        ".shiftnote/config.toml",
        f'[[check]]\nname = "ok"\nrun = {toml_str(CMD_TRUE)}\n\n[goals]\nlock = true\n',
    )
    commit_all(locked_proj, "init locked")

    tampered_approved = workspace / "tampered-approved"
    tampered_approved.mkdir()
    git(tampered_approved, "init", "-q", "-b", "main")
    git(tampered_approved, "config", "user.name", "Tester")
    git(tampered_approved, "config", "user.email", "tester@example.com")
    scaffold.init(tampered_approved, auto=True)
    write(
        tampered_approved,
        ".shiftnote/config.toml",
        f'[[check]]\nname = "ok"\nrun = {toml_str(CMD_TRUE)}\n\n[goals]\nlock = true\n',
    )
    approve(tampered_approved, load_config(tampered_approved), "initial", by="Tester")
    write(
        tampered_approved,
        ".shiftnote/config.toml",
        f'[[check]]\nname = "ok"\nrun = {toml_str(CMD_TRUE)}\n# tampered\n\n[goals]\nlock = false\n',
    )
    commit_all(tampered_approved, "tamper")

    install_global(["claude-code"], folders=[workspace], storage="private")
    assert checks_trusted_for_repo(unlocked_proj, load_config(unlocked_proj)) == (True, None)
    assert not checks_trusted_for_repo(locked_proj, load_config(locked_proj))[0]
    assert not checks_trusted_for_repo(tampered_approved, load_config(tampered_approved))[0]

    monkeypatch.chdir(tampered_approved)
    assert cli.main(["check"]) == 0
    assert not checks_trusted_for_repo(tampered_approved, load_config(tampered_approved))[0]
