import json
import os
import subprocess
import sys

import pytest
from conftest import CMD_OK, CMD_TRUE, append_handoff, commit_all, py_cmd, unlock_goals, venv_bin, write

from shiftnote.brief import build_brief
from shiftnote.config import load_config
from shiftnote.evidence import is_trivial, load_evidence, promote_cited, record_command
from shiftnote.hooks import handle
from shiftnote.review import build_review
from shiftnote.session import Identity, all_states, current_session, observe, start_session, write_record
from shiftnote.util import redact


def shiftnote(repo, *args, env_extra=None):
    env = {**os.environ, "PATH": venv_bin() + os.pathsep + os.environ.get("PATH", ""), **(env_extra or {})}
    return subprocess.run(
        [sys.executable, "-m", "shiftnote", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        stdin=subprocess.DEVNULL,
    )


def add_dead_end(repo, line):
    path = repo / "HANDOFF.md"
    path.write_text(path.read_text().replace("## Dead ends\n", f"## Dead ends\n\n- {line}\n", 1))


def evidence_id(stderr):
    return stderr.split("recorded evidence ")[1].split(" ")[0]


# --- shiftnote run / rerun ---------------------------------------------------------------


def test_run_records_evidence_and_keeps_the_exit_code(repo):
    proc = shiftnote(
        repo,
        "run",
        "--agent",
        "cursor",
        "--model",
        "gpt-5.2",
        "--",
        sys.executable,
        "-c",
        "import sys; print('slow'); sys.exit(3)",
    )
    assert proc.returncode == 3 and "slow" in proc.stdout
    rec = load_evidence(repo, evidence_id(proc.stderr))
    assert rec["exit_code"] == 3 and rec["output_tail"] == "slow"
    assert (rec["agent"], rec["model"]) == ("cursor", "gpt-5.2")
    assert rec["dirty"] is False and "patch" not in rec


def test_run_on_uncommitted_changes_keeps_a_patch(repo):
    write(repo, "src.txt", "experiment\n")
    proc = shiftnote(repo, "run", py_cmd("import sys; sys.exit(0 if 'experiment' in open('src.txt').read() else 1)"))
    rec = load_evidence(repo, evidence_id(proc.stderr))
    assert rec["dirty"] is True and rec["changed_files"] == ["src.txt"]
    patch = (repo / rec["patch"]).read_text(encoding="utf-8")
    assert "+experiment" in patch

    # The experiment is reverted; rerunning shows the result no longer holds on this code.
    write(repo, "src.txt", "v1\n")
    rerun = shiftnote(repo, "rerun", rec["id"])
    assert rerun.returncode == 1
    assert "DIFFERENT" in rerun.stderr and "git apply" in rerun.stderr


def test_rerun_confirms_on_the_same_code(repo):
    proc = shiftnote(repo, "run", CMD_OK)
    rerun = shiftnote(repo, "rerun", evidence_id(proc.stderr))
    assert rerun.returncode == 0
    assert "(same)" in rerun.stderr and "the same as when" in rerun.stderr


def test_rerun_unknown_id(repo):
    assert shiftnote(repo, "rerun", "ev-000000").returncode == 2


# --- automatic records -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "trivial"),
    [
        ("ls -la", True),
        ("cat a | grep b", True),
        ("git status && git diff", True),
        ("cd src && ls", True),
        ("shiftnote brief", True),
        ("pytest -q", False),
        ("cd src && pytest", False),
        ("FOO=1 python bench.py", False),
        ("sed -i s/a/b/ f.txt", False),
        ("git commit -m x", False),
        ("npm test | tail -5", False),
        ("rg -n 'def |agent|worktree' src", True),
        ("sed -n '1,230p' tests/x.py && rg -n 'a|b' src", True),
        ("echo 'x' > out.txt && python -c 'print(1)'", False),
        ("pytest -q 'tests/a b.py'", False),
        ("unbalanced 'quote", False),
        ("dir /b", True),
        ("where python", True),
        ("Get-ChildItem src", True),
        (r"C:\Tools\git.exe status", True),
        (r"C:\Users\me\shiftnote.exe brief", True),
        (r"C:\Tools\pytest.exe -q", False),
    ],
)
def test_trivial_commands(command, trivial):
    assert is_trivial(command) is trivial


def test_secrets_are_redacted():
    text = redact("export OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuv and token: ghp_" + "a" * 30)
    assert "abcdefghij" not in text and "aaaaaaaa" not in text and "[redacted]" in text


def test_only_cited_commands_are_kept(repo):
    cur = current_session(repo, Identity("claude-code", "s1", "claude-opus-5-5"))
    kept = record_command(repo, cur, command="python bench.py", exit_code=1, output="1.2s", source="test")
    dropped = record_command(repo, cur, command="pytest -q", exit_code=0, output="ok", source="test")
    add_dead_end(repo, f"bcrypt 14 too slow [{kept['id']}]")
    assert promote_cited(repo) == [kept["id"]]
    assert load_evidence(repo, kept["id"])["model"] == "claude-opus-5-5"
    assert load_evidence(repo, dropped["id"]) is None


# --- attribution and review --------------------------------------------------------------


def session_turn(repo, agent, sid, model, handoff_line, *, commit_msg="work"):
    handle(agent, "session-start", {"cwd": str(repo), "session_id": sid, "model": model})
    write(repo, "src.txt", f"{sid}\n")
    append_handoff(repo, handoff_line)
    commit_all(repo, commit_msg)
    handle(agent, "stop", {"cwd": str(repo), "session_id": sid, "model": model})


def test_entries_are_attributed_to_the_session_that_wrote_them(repo):
    unlock_goals(repo)
    session_turn(repo, "claude-code", "aaaa1111", "claude-opus-5-5", "user decided: no Redis")
    session_turn(repo, "codex", "bbbb2222", "gpt-5.2-codex", "add rate limiting")
    text = build_brief(repo, load_config(repo))
    assert "- add rate limiting\n  [by codex (gpt-5.2-codex)" in text
    assert "- user decided: no Redis\n  [by claude-code (claude-opus-5-5)" in text
    assert "## Recent sessions" in text and "codex (gpt-5.2-codex) · 1 commit(s)" in text


def test_brief_flags_unbacked_dead_ends_and_missing_evidence(repo):
    add_dead_end(repo, "Tried caching; races.")
    add_dead_end(repo, "Tried sharding [ev-abcdef]")
    text = build_brief(repo, load_config(repo))
    assert "1 of 2 dead end(s) cite no evidence" in text
    assert "cites evidence that does not exist: ev-abcdef" in text
    assert "- Tried caching; races.\n  [no evidence]" in text


def test_brief_flags_removed_entries(repo):
    unlock_goals(repo)
    add_dead_end(repo, "Tried caching; races.")
    commit_all(repo, "note")
    cur = start_session(repo, Identity("codex", "cccc3333", "gpt-5.2"))
    path = repo / "HANDOFF.md"
    path.write_text(path.read_text().replace("- Tried caching; races.\n", ""))
    observe(repo, cur)
    write_record(repo, cur)
    text = build_brief(repo, load_config(repo))
    assert "The last session (codex (gpt-5.2)) removed 1 HANDOFF.md entry: Tried caching; races." in text


def test_review_lists_who_did_what(repo):
    unlock_goals(repo)
    session_turn(repo, "claude-code", "aaaa1111", "claude-opus-5-5", "user decided: no Redis", commit_msg="Add cache")
    handle("codex", "session-start", {"cwd": str(repo), "session_id": "bbbb2222", "model": "gpt-5.2-codex"})
    add_dead_end(repo, "Tried sharding, no gain")
    commit_all(repo, "Shard")
    handle("codex", "stop", {"cwd": str(repo), "session_id": "bbbb2222", "model": "gpt-5.2-codex"})
    review = build_review(repo)
    assert review.index("codex (gpt-5.2-codex)") < review.index("claude-code (claude-opus-5-5)")  # newest first
    assert "Add cache" in review and "- user decided: no Redis" in review
    assert "Dead end without evidence: Tried sharding, no gain" in review
    assert json.loads(next((repo / ".shiftnote/sessions").glob("*codex*.json")).read_text())["agent"] == "codex"


@pytest.mark.parametrize(
    ("args", "sessions", "empty_message"),
    [
        (["--agent", "cursor"], ["cursor-new", "cursor-old"], None),
        (["--agent", "cursor", "--last", "1"], ["cursor-new"], None),
        (["--agent", "cursor", "--since", "2026-06-02"], ["cursor-new"], None),
        (["--agent", "cur"], [], "No sessions found for agent 'cur'."),
        (["--model", "model-two"], ["nightly", "cursor-new", "cursor-old"], None),
        (["--model", "model-one", "--last", "1"], ["cursor-old"], None),
        (["--model", "model-two", "--since", "2026-06-03"], ["nightly"], None),
        (["--agent", "cursor", "--model", "model-two", "--last", "1"], ["cursor-new"], None),
        (["--model", "model"], [], "No sessions found for model 'model'."),
        (["--model", "MODEL-TWO"], [], "No sessions found for model 'MODEL-TWO'."),
        (
            ["--agent", "cursor-nightly", "--model", "model-one"],
            [],
            "No sessions found for agent 'cursor-nightly' and model 'model-one'.",
        ),
    ],
)
def test_review_filters_sessions(repo, args, sessions, empty_message):
    for sid, agent, models, date in [
        ("cursor-old", "cursor", ["model-one", "model-two"], "2026-06-01"),
        ("cursor-new", "cursor", ["model-two"], "2026-06-02"),
        ("nightly", "cursor-nightly", ["model-two"], "2026-06-03"),
        ("legacy", "codex", None, "2026-06-04"),
    ]:
        record = {"key": sid, "agent": agent, "started_at": f"{date}T10:00:00+00:00"}
        if models is not None:
            record["models"] = models
        write(repo, f".shiftnote/sessions/{sid}.json", json.dumps(record))

    proc = shiftnote(repo, "review", *args)
    assert proc.returncode == 0, proc.stderr
    shown = [line.split("`")[1] for line in proc.stdout.splitlines() if line.startswith("session `")]
    assert shown == sessions
    if empty_message:
        assert empty_message in proc.stdout


def test_no_patch_before_the_first_commit(tmp_path):
    from conftest import git

    from shiftnote import scaffold

    git(tmp_path, "init", "-q")
    scaffold.init(tmp_path)
    proc = shiftnote(tmp_path, "run", CMD_TRUE)
    rec = load_evidence(tmp_path, evidence_id(proc.stderr))
    assert "patch" not in rec and "no commit yet" in rec["patch_skipped"]


def test_hook_models_win_over_self_reported_ones(repo):
    unlock_goals(repo)
    handle("codex", "session-start", {"cwd": str(repo), "session_id": "c1", "model": "gpt-6.2-sol"})
    cur = current_session(repo, Identity("codex", None, "gpt-6"))  # e.g. `shiftnote save --agent codex --model gpt-6`
    assert cur["models"] == ["gpt-6.2-sol"]
    handle("codex", "post-tool-use", {"cwd": str(repo), "session_id": "c1", "model": "gpt-6.3-sol",
                                      "tool_name": "Bash", "tool_input": {"command": "make test"},
                                      "tool_response": '{"exit_code": 0, "output": "ok"}'})  # fmt: skip
    from shiftnote.evidence import local_commands

    assert local_commands(repo)[-1]["model"] == "gpt-6.3-sol"


def test_brief_says_how_the_session_is_recorded(repo):
    hooked = build_brief(repo, load_config(repo), session={"agent": "codex", "session_id": "c1", "models": ["gpt-6"]})
    assert "recorded as codex (gpt-6) through shiftnote hooks" in hooked
    unknown = build_brief(repo, load_config(repo), session={"agent": "unknown", "models": []})
    assert "agent is unknown" in unknown


def test_side_by_side_agents_keep_their_own_sessions_and_credit(repo):
    unlock_goals(repo)

    def ev(agent, sid, event, **extra):
        return handle(agent, event, {"cwd": str(repo), "session_id": sid, **extra})

    ev("claude-code", "cc1", "session-start", model="claude-opus-5-5")
    ev("codex", "cx1", "session-start", model="gpt-6.2-sol")
    append_handoff(repo, "codex: add rate limiting")
    ev("codex", "cx1", "post-tool-use", model="gpt-6.2-sol", tool_name="Bash", tool_input={"command": "make test"},
       tool_response='{"exit_code": 0, "output": "ok"}')  # fmt: skip
    append_handoff(repo, "claude: cache tokens")
    write(repo, "src.txt", "cc\n")
    commit_all(repo, "Cache tokens")
    ev("claude-code", "cc1", "stop", stop_hook_active=True)
    ev("codex", "cx1", "stop", stop_hook_active=True)

    states = {s["agent"]: s for s in all_states(repo)}
    assert len(all_states(repo)) == 2  # no fragmenting into extra sessions
    assert states["codex"]["handoff_added"] == {"next": ["- codex: add rate limiting"]}
    assert states["claude-code"]["handoff_added"] == {"next": ["- claude: cache tokens"]}
    assert [c["subject"] for c in states["claude-code"]["commits"]] == ["Cache tokens"]
    assert states["codex"]["commits"] == []


def test_edits_made_before_a_session_starts_are_credited_to_no_one(repo):
    unlock_goals(repo)
    handle("codex", "session-start", {"cwd": str(repo), "session_id": "cx1"})
    handle("codex", "stop", {"cwd": str(repo), "session_id": "cx1", "stop_hook_active": True})
    append_handoff(repo, "written by a human between sessions")
    handle("claude-code", "session-start", {"cwd": str(repo), "session_id": "cc1"})
    handle("claude-code", "stop", {"cwd": str(repo), "session_id": "cc1", "stop_hook_active": True})
    assert all(not s.get("handoff_added") for s in all_states(repo))


def test_rerun_respects_original_subdirectory(repo):
    write(repo, "sub dir/data.txt", "test input\n")
    first = shiftnote(
        repo / "sub dir",
        "run",
        "--",
        sys.executable,
        "-c",
        "import os, sys; sys.exit(0 if os.path.isfile('data.txt') else 1)",
    )
    eid = evidence_id(first.stderr)
    assert first.returncode == 0
    again = shiftnote(repo, "rerun", eid)
    assert again.returncode == 0 and "the same as when" in again.stderr
    assert "cwd: sub dir" in again.stderr


def test_rerun_does_not_substitute_a_missing_directory(repo):
    folder = repo / "empty"
    folder.mkdir()
    first = shiftnote(folder, "run", CMD_TRUE)
    folder.rmdir()
    again = shiftnote(repo, "rerun", evidence_id(first.stderr))
    assert again.returncode == 2 and "working directory" in again.stderr
    assert "rerun recorded" not in again.stderr


def test_hook_records_relative_cwd_and_replays_after_promotion(repo):
    write(repo, "nested/input.txt", "ok\n")
    handle(
        "claude-code",
        "post-tool-use",
        {
            "cwd": str(repo / "nested"),
            "session_id": "hook-1",
            "tool_name": "Bash",
            "tool_input": {"command": py_cmd("import os, sys; sys.exit(0 if os.path.isfile('input.txt') else 1)")},
            "tool_response": {"stdout": ""},
        },
    )
    from shiftnote.evidence import local_commands

    rec = local_commands(repo)[0]
    assert rec["cwd"] == "nested"
    add_dead_end(repo, f"test [{rec['id']}]")
    assert promote_cited(repo) == [rec["id"]]
    assert shiftnote(repo, "rerun", rec["id"]).returncode == 0


def test_rerun_distinguishes_dirty_code_from_same_commit(repo):
    first = shiftnote(repo, "run", CMD_OK)
    write(repo, "src.txt", "changed without committing\n")
    again = shiftnote(repo, "rerun", evidence_id(first.stderr))
    assert again.returncode == 0 and "(same)" in again.stderr
    assert "code: differs" in again.stderr


def test_rerun_compares_inputs_before_the_command_runs(repo):
    first = shiftnote(repo, "run", py_cmd("open('generated.txt', 'w').write('test output')"))
    (repo / "generated.txt").unlink()
    commit_all(repo, "record evidence only")
    again = shiftnote(repo, "rerun", evidence_id(first.stderr))
    assert again.returncode == 0 and "the same as when" in again.stderr


def test_rerun_cannot_confirm_a_missing_dirty_snapshot(repo):
    write(repo, "src.txt", "experiment\n")
    proc = shiftnote(repo, "run", CMD_TRUE)
    eid = evidence_id(proc.stderr)
    rec = load_evidence(repo, eid)
    rec["tree"] = "0" * 40  # the dirty snapshot exists only in the original clone
    write(repo, f".shiftnote/evidence/{eid}.json", json.dumps(rec))
    write(repo, "src.txt", "v1\n")
    again = shiftnote(repo, "rerun", eid)
    assert "code: unknown" in again.stderr and "the same as when" not in again.stderr


def test_same_agent_sessions_starting_together_keep_separate_keys():
    from datetime import UTC, datetime

    from shiftnote.session import _key

    instant = datetime(2026, 1, 1, tzinfo=UTC)
    left = Identity("codex", "019b1234-aaaa")
    right = Identity("codex", "019b1234-bbbb")
    assert _key(left, instant) != _key(right, instant)


def test_refreshing_a_record_keeps_the_time_of_its_last_save(repo):
    cur = start_session(repo, Identity("codex", "s1"))
    status = {"checks": {"tests": {"status": "pass"}}, "saved_at": "2026-01-01T12:00:00+00:00"}
    write_record(repo, cur, status=status)
    refreshed = write_record(repo, cur)
    assert refreshed["saved_at"] == status["saved_at"]


@pytest.mark.parametrize("command", ["", "echo [redacted]"])
def test_rerun_does_not_compare_an_incomplete_command(repo, command):
    proc = shiftnote(repo, "run", CMD_TRUE)
    eid = evidence_id(proc.stderr)
    rec = load_evidence(repo, eid)
    rec["command"] = command
    write(repo, f".shiftnote/evidence/{eid}.json", json.dumps(rec))
    again = shiftnote(repo, "rerun", eid)
    assert again.returncode == 2 and "missing or redacted" in again.stderr
    assert "rerun recorded" not in again.stderr


def test_rerun_keeps_legacy_caller_directory_with_an_explicit_warning(repo):
    write(repo, "nested/input.txt", "test\n")
    proc = shiftnote(
        repo / "nested", "run", py_cmd("import os, sys; sys.exit(0 if os.path.isfile('input.txt') else 1)")
    )
    eid = evidence_id(proc.stderr)
    rec = load_evidence(repo, eid)
    del rec["cwd"]
    write(repo, f".shiftnote/evidence/{eid}.json", json.dumps(rec))
    again = shiftnote(repo / "nested", "rerun", eid)
    assert again.returncode == 0 and "no original working directory" in again.stderr
