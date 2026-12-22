import json

from conftest import CMD_OK, CMD_TRUE, commit_all, git, toml_str, write

from shiftnote.brief import build_brief
from shiftnote.config import STATUS_PATH, load_config
from shiftnote.goals import approve
from shiftnote.record import needs_save, save
from shiftnote.session import all_states, current_session


def brief(repo):
    return build_brief(repo, load_config(repo))


def check_line(text, name):
    return next(line for line in text.splitlines() if line.startswith(f"- `{name}`"))


def test_first_brief_is_a_baseline(repo):
    text = brief(repo)
    assert "No earlier save" in text
    assert "never been approved" in text
    assert "passes now (no earlier record" in check_line(text, "ok")


def test_save_records_results_with_the_commit(repo):
    status, results = save(repo, load_config(repo))
    assert status["commit"] == git(repo, "rev-parse", "HEAD").strip()
    assert status["dirty"] is False
    assert status["checks"]["ok"]["status"] == "pass"
    assert json.loads((repo / STATUS_PATH).read_text())["checks"]["env"]["status"] == "pass"
    assert [r.name for r in results] == ["ok", "env"]


def test_confirmed_after_save(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    save(repo, load_config(repo))
    commit_all(repo, "record")
    text = brief(repo)
    assert "confirmed" in check_line(text, "ok")
    assert "Nothing unusual" in text


def test_same_code_different_result_is_contradicted(repo, monkeypatch):
    save(repo, load_config(repo))
    monkeypatch.setenv("SHIFTNOTE_TEST_ENV", "broken")
    text = brief(repo)
    assert "CONTRADICTED" in check_line(text, "env")
    assert "Check `env` CONTRADICTED" in text


def test_forged_status_is_contradicted(repo):
    (repo / "ok").unlink()
    commit_all(repo, "break ok")
    # A previous agent claims the check passes on this exact code.
    save(repo, load_config(repo))
    status = json.loads((repo / STATUS_PATH).read_text())
    status["checks"]["ok"]["status"] = "pass"
    (repo / STATUS_PATH).write_text(json.dumps(status))
    assert "CONTRADICTED" in check_line(brief(repo), "ok")


def test_regression_after_code_change(repo):
    save(repo, load_config(repo))
    commit_all(repo, "record")
    (repo / "ok").unlink()
    commit_all(repo, "oops")
    text = brief(repo)
    assert "REGRESSED" in check_line(text, "ok")
    assert "never saved" in text


def test_unsaved_commits_are_flagged(repo):
    save(repo, load_config(repo))
    commit_all(repo, "record")
    write(repo, "src.txt", "v2\n")
    commit_all(repo, "feature")
    text = brief(repo)
    assert "never saved" in text
    assert "feature" in text  # listed under "Since last save"


def test_status_only_commit_is_not_work(repo):
    save(repo, load_config(repo))
    commit_all(repo, "record status")
    assert "never saved" not in brief(repo)


def test_goal_changes_and_proposals_need_attention(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    write(repo, "GOALS.md", "# Goals\n\nLess.\n")
    handoff = repo / "HANDOFF.md"
    handoff.write_text(handoff.read_text() + "\n- Proposal: drop feature X. Reason: impossible.\n")
    text = brief(repo)
    assert "Goal layer changed without human approval: GOALS.md (modified)" in text
    assert "CHANGED since the last approval" in text
    assert "drop feature X" in text and "goal change proposals waiting" in text


def test_dead_ends_are_shown(repo):
    handoff = repo / "HANDOFF.md"
    text = handoff.read_text().replace("## Dead ends\n", "## Dead ends\n\n- Tried caching; races.\n  (commit abc)\n")
    handoff.write_text(text)
    out = brief(repo)
    assert "- Tried caching; races.\n  (commit abc)" in out


def test_session_marker_is_local(repo):
    current_session(repo)
    assert all_states(repo)[0]["head"] == git(repo, "rev-parse", "HEAD").strip()
    assert ".shiftnote/local" not in git(repo, "status", "--porcelain", "--untracked-files=all")


def test_slow_checks_are_not_rerun_at_brief(repo):
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            f"run = {toml_str(CMD_OK)}", f'run = {toml_str(CMD_OK)}\nwhen = ["save"]'
        ),
        encoding="utf-8",
    )
    save(repo, load_config(repo))
    assert "not re-run here; last save: pass" in check_line(brief(repo), "ok")


def test_needs_save(repo):
    cfg = load_config(repo)
    assert needs_save(repo, cfg)
    save(repo, cfg)
    assert not needs_save(repo, cfg)
    write(repo, "src.txt", "v2\n")
    assert not needs_save(repo, cfg)  # uncommitted edits wait for a commit
    commit_all(repo, "v2")
    assert needs_save(repo, cfg)
    save(repo, cfg)
    write(repo, "HANDOFF.md", "notes only\n")
    commit_all(repo, "handoff")
    assert not needs_save(repo, cfg)  # a commit of bookkeeping alone is not new work
    write(repo, "src.txt", "v3\n")
    save(repo, cfg)  # saved with the edit still uncommitted ...
    commit_all(repo, "v3")
    assert not needs_save(repo, cfg)  # ... so committing that same code needs no new run
    config = repo / ".shiftnote/config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(f"run = {toml_str(CMD_OK)}", f"run = {toml_str(CMD_TRUE)}"),
        encoding="utf-8",
    )
    assert needs_save(repo, load_config(repo))


def test_brief_does_not_reassure_about_a_still_failing_check(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    (repo / "ok").unlink()
    commit_all(repo, "break check")
    save(repo, load_config(repo))
    text = brief(repo)
    assert "Check `ok` still failing" in text
    assert "Nothing unusual" not in text


def test_brief_does_not_claim_verification_when_checks_were_skipped(repo):
    approve(repo, load_config(repo), "initial", by="Tester")
    save(repo, load_config(repo))
    text = build_brief(repo, load_config(repo), run=False)
    assert "checks agree" not in text
    assert "No checks were run" in text
