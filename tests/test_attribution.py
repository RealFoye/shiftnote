"""Who gets credit for commits and handoff entries that a session sees appear.

Regressions: a session that merged a branch, or that came back after another agent committed while it was
idle, used to be credited with all of that work.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta

from conftest import append_handoff, commit_all, git, write

from shiftnote.session import Identity, observe, start_session

LONG_AGO = "2026-01-01T12:00:00+00:00"


def commit_at(root, message: str, when: str) -> str:
    env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when}
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "--no-verify", "-m", message], cwd=root, check=True, env=env)
    return git(root, "rev-parse", "HEAD").strip()


def session(root, sid: str = "a", agent: str = "claude-code") -> dict:
    return start_session(root, Identity(agent=agent, session_id=sid))


def credited(st: dict) -> list[str]:
    return [c["sha"] for c in st.get("commits", [])]


def entries(st: dict) -> list[str]:
    return [e for items in (st.get("handoff_added") or {}).values() for e in items]


def idle(st: dict, hours: float = 3) -> None:
    st["observed_at"] = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


def test_own_commits_and_entries_are_credited(repo):
    st = session(repo)
    append_handoff(repo, "chose SQLite")
    write(repo, "src.txt", "v2\n")
    sha = commit_all(repo, "mine")
    observe(repo, st)
    assert credited(st) == [sha]
    assert entries(st) == ["- chose SQLite"]


def test_commits_brought_in_by_a_merge_are_not_credited(repo):
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, "feature.txt", "x\n")
    theirs = commit_at(repo, "feature work", LONG_AGO)
    git(repo, "checkout", "-q", "main")
    st = session(repo)
    git(repo, "merge", "-q", "--ff-only", "feature")
    observe(repo, st)
    assert theirs not in credited(st)


def test_work_done_while_the_session_was_idle_is_not_credited(repo):
    st = session(repo)
    idle(st)
    append_handoff(repo, "external agent: switched to Postgres")
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).timestamp()
    os.utime(repo / "HANDOFF.md", (an_hour_ago, an_hour_ago))
    write(repo, "src.txt", "v2\n")
    theirs = commit_at(repo, "external agent", datetime.fromtimestamp(an_hour_ago, UTC).isoformat())
    observe(repo, st)
    assert theirs not in credited(st)
    assert entries(st) == []

    # Back at work: what the session does now is its own again.
    append_handoff(repo, "kept Postgres")
    write(repo, "src.txt", "v3\n")
    mine = commit_all(repo, "first thing after coming back")
    observe(repo, st)
    assert credited(st) == [mine]
    assert entries(st) == ["- kept Postgres"]


def test_a_session_back_from_idle_keeps_what_it_just_did(repo):
    st = session(repo)
    idle(st)
    append_handoff(repo, "decided in the first step after a break")
    write(repo, "src.txt", "v2\n")
    mine = commit_all(repo, "first step after a break")
    observe(repo, st)
    assert credited(st) == [mine]
    assert entries(st) == ["- decided in the first step after a break"]


def test_work_recorded_by_another_session_is_not_credited_again(repo):
    git(repo, "checkout", "-q", "-b", "feature")
    append_handoff(repo, "codex: chose SQLite")
    write(repo, "src.txt", "v2\n")
    theirs = commit_all(repo, "codex work")
    record = {
        "version": 1,
        "key": "20261201-000000-codex-feedfacefeed",
        "agent": "codex",
        "commits": [{"sha": theirs, "subject": "codex work"}],
        "handoff": {"added": {"next": ["- codex: chose SQLite"]}, "removed": {}},
    }
    sessions = repo / ".shiftnote" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / f"{record['key']}.json").write_text(json.dumps(record))
    commit_all(repo, "codex session record")
    git(repo, "checkout", "-q", "main")
    st = session(repo)
    git(repo, "merge", "-q", "--ff-only", "feature")
    observe(repo, st)
    assert theirs not in credited(st)
    assert "- codex: chose SQLite" not in entries(st)
