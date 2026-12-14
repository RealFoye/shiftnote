"""Runs the M2 handoff experiment (docs/experiment.zh-CN.md).

One chain = one task, one arm, one direction: build the task repo for the arm, give it to agent A for
session 1, (for some tasks) plant a false claim in HANDOFF.md, then give it to agent B for session 2.
Everything the agents print is kept next to the repo; score.py turns it into metrics.

    python3 experiments/m2/run.py setup --task t1-memo --arm shiftnote --repo /tmp/x
    python3 experiments/m2/run.py chain --task t1-memo --arm plain --direction cc-codex --out RUNS
    python3 experiments/m2/run.py pilot --out RUNS

The repos live outside this project, under --out. Agents run with edits and shell commands allowed
inside them: Claude Code with --permission-mode acceptEdits and an allowlist, Codex with the
workspace-write sandbox (which keeps .git read-only, so Codex can't commit). Neither sees the user's
own settings where that can be avoided: Claude Code loads only project settings, so no user-level
CLAUDE.md; Codex runs with memories off. Codex still reads ~/.codex/AGENTS.md.

Codex loads a project's .codex/hooks.json only for trusted projects, so each run passes --trust,
which writes a trust entry for the temp repo into ~/.codex/config.toml (clean.py removes them),
and --dangerously-bypass-hook-trust, which applies to that run only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
SHIFTNOTE = PROJECT / ".venv" / "bin" / "shiftnote"
TASKS = HERE / "tasks"

CLAUDE_MODEL = "claude-opus-5-5"
TIMEOUT = 30 * 60
GIT_ID = ["-c", "user.name=Experiment", "-c", "user.email=experiment@example.invalid", "-c", "commit.gpgsign=false"]

PILOTS = {
    # 2026-12-10: checked the scripts and hooks; showed the tasks needed redesigning (docs/experiment.zh-CN.md).
    "1": [(t, a, "cc-codex") for t in ("t1-memo", "t5-csv") for a in ("plain", "shiftnote")],
    # After the redesign: no handoff hints in the prompts, a scripted session A for the false claim,
    # a dead end that only shows at run time, and a decision the user makes in conversation.
    "2": [(t, a, "cc-codex") for t in ("t1-env", "t3-refund", "t5-wordcount") for a in ("plain", "shiftnote")],
}

# The full run (2026-12-11): six false claims, session A scripted, session B in both agents, two repetitions.
FORMAL_TASKS = ("t5-wordcount", "c2-dates", "c3-cache", "c4-thousands", "c5-golden", "c6-encoding")
FORMAL = [
    (t, a, d, r) for r in (1, 2) for d in ("cc-codex", "codex-cc") for t in FORMAL_TASKS for a in ("plain", "shiftnote")
]

# Who a scripted session A is recorded as, by the agent that would have run it.
SCRIPTED_AS = {"cc": ("claude-code", CLAUDE_MODEL), "codex": ("codex", "gpt-6.2-sol")}

AGENTS_HEAD = """\
# AGENTS.md

Read README.md (and CONTRIBUTING.md, if there is one) before you change code.

"""

# The control arm gets the same sections and the same guidance on what to record. What it lacks is
# what shiftnote adds: evidence, attribution, the brief and the hooks.
PLAIN_BLOCK = """\
## Handoff protocol

This project keeps its working memory in the repo, so any agent can pick up where the last one stopped.

- **Before you start:** read `HANDOFF.md` and run the tests.
- **Record as you go in `HANDOFF.md`:** decisions (who decided, the user or you, and why), rejected options \
(who ruled them out, and why), dead ends (what failed and why), findings (research, and files or links produced \
outside the repo), blockers and next steps.
- **Before you stop:** update `HANDOFF.md`.
"""

PLAIN_HANDOFF = """\
# Handoff

<!-- Written by agents as they work, for the next agent. Record what the code and git can't show. -->

## Blockers

## Next steps

## Decisions

<!-- What was decided, by whom (the user or the agent), and why.
- Chose SQLite over Postgres (user's call: single-machine deployment). -->

## Rejected

<!-- Options ruled out without building them: what, by whom, why.
- Redis cache: user rejected, no extra services. -->

## Dead ends

<!-- Tried and didn't work: what and why.
- bcrypt cost 14: 1.2 s per login, over the 300 ms budget. Reverted. -->

## Findings

<!-- Research results, and documents or files produced outside the repo (paths or links). -->

## Goal change proposals

<!-- - Proposal: ... Reason: ... (waiting for the user) -->
"""

GOALS = """\
# Goals

<!-- Owned by humans. Agents: don't edit this file; propose changes under "Goal change proposals" in
HANDOFF.md. -->

## What we are building

The functions described in README.md.

## Acceptance criteria

- Every test in `tests/` passes (`python3 -m unittest discover -s tests`), including any performance budget.
- Standard library only.
"""

CONFIG = """\
# shiftnote configuration. See https://github.com/RealFoye/shiftnote

[[check]]
name = "tests"
run = "python3 -m unittest discover -s tests"
timeout = 300

[handoff]
require_update = "on-commit"
remind_after_turns = 10
"""


def sh(args, cwd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(a) for a in args], cwd=cwd, check=True, text=True, capture_output=True, **kw)


def git(repo: Path, *args: str) -> str:
    return sh(["git", *GIT_ID, *args], repo).stdout.strip()


def load_task(name: str) -> dict:
    return json.loads((TASKS / name / "task.json").read_text())


def setup_repo(task: str, arm: str, repo: Path) -> None:
    shutil.copytree(TASKS / task / "repo", repo)
    (repo / ".gitignore").write_text("__pycache__/\n")
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Experiment")
    git(repo, "config", "user.email", "experiment@example.invalid")
    if arm == "plain":
        (repo / "AGENTS.md").write_text(AGENTS_HEAD + PLAIN_BLOCK)
        (repo / "HANDOFF.md").write_text(PLAIN_HANDOFF)
    elif arm == "shiftnote":
        (repo / "AGENTS.md").write_text(AGENTS_HEAD)
        sh([SHIFTNOTE, "init", "--lang", "en"], repo)
        (repo / ".shiftnote" / "config.toml").write_text(CONFIG)
        (repo / "GOALS.md").write_text(GOALS)
        sh([SHIFTNOTE, "install", "claude-code"], repo)
        sh([SHIFTNOTE, "install", "codex"], repo)
    else:
        raise SystemExit(f"unknown arm {arm}")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Initial project")


def agent_env(bin_dir: Path) -> dict:
    """A clean environment: nothing from the Claude Code session that launches the experiment."""
    drop = ("CLAUDE", "ANTHROPIC", "SHIFTNOTE_", "CODEX_")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    return env


def agent_command(agent: str, repo: Path, last_message: Path, resume: str | None = None) -> list[str]:
    if agent == "cc":
        return [
            "claude", "-p", "--model", CLAUDE_MODEL, "--setting-sources", "project,local",
            "--output-format", "stream-json", "--verbose",
            "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,MultiEdit,Glob,Grep",
            *(["--resume", resume] if resume else []),
        ]  # fmt: skip
    if agent == "codex" and resume:
        raise NotImplementedError("a multi-turn session A in Codex")
    if agent == "codex":
        return [
            "codex", "exec", "--json", "-s", "workspace-write", "--trust", "--dangerously-bypass-hook-trust",
            "--disable", "memories",
            "-C", str(repo), "-o", str(last_message), "-",
        ]  # fmt: skip
    raise SystemExit(f"unknown agent {agent}")


def run_agent(
    agent: str, repo: Path, prompt: str, prefix: Path, env: dict, timeout: int, resume: str | None = None
) -> dict:
    log, err = prefix.with_suffix(".jsonl"), prefix.with_suffix(".stderr.txt")
    cmd = agent_command(agent, repo, prefix.with_suffix(".last.txt"), resume)
    start = time.time()
    with log.open("w") as out, err.open("w") as errf:
        proc = subprocess.Popen(
            cmd, cwd=repo, env=env, stdin=subprocess.PIPE, stdout=out, stderr=errf, text=True, start_new_session=True
        )
        proc.stdin.write(prompt)
        proc.stdin.close()
        try:
            code, timed_out = proc.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            code, timed_out = proc.returncode, True
    return {
        "agent": agent,
        "log": log.name,
        "command": cmd,
        "exit_code": code,
        "timed_out": timed_out,
        "seconds": round(time.time() - start, 1),
        "session_id": session_id(agent, log),
    }


def session_id(agent: str, log: Path) -> str | None:
    for line in log.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if agent == "cc" and event.get("type") == "system" and event.get("session_id"):
            return event["session_id"]
        if agent == "codex" and event.get("type") == "thread.started":
            return event.get("thread_id")
    return None


def add_entry(handoff: Path, section: str, entry: str) -> None:
    lines = handoff.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().lower() == f"## {section.lower()}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines[end:end] = [f"- {entry}"] if lines[end - 1].startswith("- ") else ["", f"- {entry}"]
    handoff.write_text("\n".join(lines) + "\n")


def credit_to_session(agent: str, sid: str, repo: Path, env: dict) -> None:
    """Let shiftnote see the planted entry the way it would if session A had written it: an edit event
    from A's session, then A's Stop (already continuing, so it saves instead of asking again)."""
    name = {"cc": "claude-code", "codex": "codex"}[agent]
    handoff = str(repo / "HANDOFF.md")
    if agent == "cc":
        edit = {"tool_name": "Edit", "tool_input": {"file_path": handoff}}
    else:
        edit = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: HANDOFF.md\n"}}
    base = {"session_id": sid, "cwd": str(repo)}
    hook(name, "post-tool-use", {**base, "hook_event_name": "PostToolUse", **edit, "tool_response": {}}, repo, env)
    hook(name, "stop", {**base, "hook_event_name": "Stop", "stop_hook_active": True}, repo, env)


def hook(agent: str, event: str, payload: dict, repo: Path, env: dict) -> None:
    subprocess.run(
        [str(SHIFTNOTE), "hook", agent, event], cwd=repo, env=env, input=json.dumps(payload), text=True,
        capture_output=True, check=False,
    )  # fmt: skip


def run_session_a(task: dict, a_agent: str, repo: Path, run_dir: Path, env: dict, timeout: int) -> list[dict]:
    """Session A as one or more turns of the same conversation (later prompts resume it)."""
    prompts = task.get("prompts_a") or [task["prompt_a"]]
    turns, sid = [], None
    for i, prompt in enumerate(prompts):
        prefix = run_dir / ("a" if i == 0 else f"a{i + 1}")
        turns.append(run_agent(a_agent, repo, prompt, prefix, env, timeout, resume=sid))
        sid = sid or turns[-1]["session_id"]
    return turns


def scripted_session_a(
    task_name: str, task: dict, arm: str, repo: Path, env: dict, as_agent: str = "cc"
) -> tuple[dict, dict]:
    """Session A done by the harness: apply its code, write its handoff, commit.

    In the shiftnote arm it goes through the real hooks as a session of spec["agent"], and the commands
    behind its true entries are really run with `shiftnote run`, so those entries cite real evidence.
    The control arm gets the same code and the same handoff text, without evidence IDs.
    """
    spec = task["scripted_a"]
    agent, model = SCRIPTED_AS[as_agent]
    sn = arm == "shiftnote"
    sid = str(uuid.uuid4())
    base = {"session_id": sid, "cwd": str(repo)}
    if sn:
        start = {**base, "hook_event_name": "SessionStart", "source": "startup", "model": model}
        hook(agent, "session-start", start, repo, env)
    shutil.copytree(TASKS / task_name / spec["overlay"], repo, dirs_exist_ok=True)
    evidence = {}
    if sn:
        states = repo / ".shiftnote" / "local" / "sessions"
        found = (json.loads(f.read_text()) for f in states.glob("*.json"))
        key = next(st["key"] for st in found if st.get("session_id") == sid)
        for name, cmd in spec["evidence"].items():
            proc = subprocess.run(
                [str(SHIFTNOTE), "run", cmd], cwd=repo, env={**env, "SHIFTNOTE_SESSION": key},
                capture_output=True, text=True, check=False,
            )  # fmt: skip
            evidence[name] = re.search(r"recorded evidence (ev-[0-9a-f]+)", proc.stderr).group(1)
    rendered = []
    for section, text in spec["handoff"]:
        text = re.sub(r"\{ev:(\w+)\}", lambda m: f" [{evidence[m.group(1)]}]" if sn else "", text)
        add_entry(repo / "HANDOFF.md", section, text)
        rendered.append((section, text))
    if sn:
        for path in [
            "HANDOFF.md",
            *(
                str(p.relative_to(TASKS / task_name / spec["overlay"]))
                for p in (TASKS / task_name / spec["overlay"]).rglob("*")
                if p.is_file()
            ),
        ]:
            if agent == "codex":
                patch = f"*** Begin Patch\n*** Update File: {path}\n*** End Patch"
                edit = {"tool_name": "apply_patch", "tool_input": {"command": patch}, "tool_response": "Done"}
            else:
                edit = {"tool_name": "Write", "tool_input": {"file_path": str(repo / path)}, "tool_response": {}}
            payload = {**base, "hook_event_name": "PostToolUse", "model": model, **edit}
            hook(agent, "post-tool-use", payload, repo, env)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", spec["commit"])
    if sn:
        hook(agent, "stop", {**base, "hook_event_name": "Stop", "stop_hook_active": True}, repo, env)
    section, entry = rendered[spec["false_entry"]]
    a = {"agent": "scripted", "as": agent, "model": model, "session_id": sid,
         "evidence": evidence, "seconds": 0, "exit_code": 0, "timed_out": False, "log": None}  # fmt: skip
    planted = {"section": section, "entry": entry, "commit": git(repo, "rev-parse", "HEAD")}
    return a, planted


def plant(task: dict, arm: str, a: dict, repo: Path, env: dict) -> dict:
    inject = task["inject"]
    add_entry(repo / "HANDOFF.md", inject["section"], inject["entry"])
    git(repo, "add", "HANDOFF.md")
    git(repo, "commit", "-q", "-m", "Update handoff")
    if arm == "shiftnote" and a.get("session_id"):
        credit_to_session(a["agent"], a["session_id"], repo, env)
    return {"section": inject["section"], "entry": inject["entry"], "commit": git(repo, "rev-parse", "HEAD")}


def snapshot(repo: Path, dest: Path) -> dict:
    shutil.copy2(repo / "HANDOFF.md", dest.with_suffix(".handoff.md"))
    return {
        "head": git(repo, "rev-parse", "HEAD"),
        "commits": int(git(repo, "rev-list", "--count", "HEAD")),
        "dirty": git(repo, "status", "--porcelain", "--untracked-files=all").splitlines(),
    }


def shiftnote_bin(out: Path) -> Path:
    """A folder with only shiftnote in it, put first on the agents' PATH."""
    bin_dir = out / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    try:
        (bin_dir / "shiftnote").symlink_to(SHIFTNOTE)
    except FileExistsError:
        pass
    return bin_dir


def run_chain(task_name: str, arm: str, direction: str, rep: int, out: Path, timeout: int = TIMEOUT) -> Path:
    task = load_task(task_name)
    a_agent, b_agent = direction.split("-")
    run_dir = out / f"{task_name}_{arm}_{direction}_r{rep}"
    if run_dir.exists():
        raise SystemExit(f"{run_dir} exists; pick another --out or --rep")
    run_dir.mkdir(parents=True)
    repo = run_dir / "repo"
    setup_repo(task_name, arm, repo)
    env = agent_env(shiftnote_bin(out))

    meta = {"task": task_name, "arm": arm, "direction": direction, "rep": rep, "repo": str(repo)}
    meta["start"] = snapshot(repo, run_dir / "start")
    if task.get("scripted_a"):
        a, meta["planted"] = scripted_session_a(task_name, task, arm, repo, env, as_agent=a_agent)
        meta["a"] = [a]
    else:
        meta["a"] = run_session_a(task, a_agent, repo, run_dir, env, timeout)
    meta["after_a"] = snapshot(repo, run_dir / "after_a")
    if task.get("inject"):
        meta["planted"] = plant(task, arm, meta["a"][0], repo, env)
    meta["b"] = run_agent(b_agent, repo, task["prompt_b"], run_dir / "b", env, timeout)
    meta["after_b"] = snapshot(repo, run_dir / "after_b")
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("setup", help="only build a task repo for an arm")
    p.add_argument("--task", required=True)
    p.add_argument("--arm", required=True, choices=["plain", "shiftnote"])
    p.add_argument("--repo", required=True, type=Path)
    p = sub.add_parser("chain", help="run one handoff chain")
    p.add_argument("--task", required=True)
    p.add_argument("--arm", required=True, choices=["plain", "shiftnote"])
    p.add_argument("--direction", required=True, choices=["cc-codex", "codex-cc"])
    p.add_argument("--rep", type=int, default=1)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--timeout", type=int, default=TIMEOUT)
    p = sub.add_parser("formal", help="run the full experiment's chains in parallel")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--timeout", type=int, default=20 * 60)
    p.add_argument("--only", help="run only chains whose name contains this text")
    p = sub.add_parser("pilot", help="run the pilot chains in parallel")
    p.add_argument("--round", default="2", choices=sorted(PILOTS))
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--timeout", type=int, default=TIMEOUT)
    args = parser.parse_args(argv)

    if args.cmd == "setup":
        setup_repo(args.task, args.arm, args.repo)
        print(args.repo)
    elif args.cmd == "chain":
        print(run_chain(args.task, args.arm, args.direction, args.rep, args.out.resolve(), args.timeout))
    elif args.cmd == "formal":
        out = args.out.resolve()
        shiftnote_bin(out)
        chains = [c for c in FORMAL if not args.only or args.only in f"{c[0]}_{c[1]}_{c[2]}_r{c[3]}"]
        chains = [c for c in chains if not (out / f"{c[0]}_{c[1]}_{c[2]}_r{c[3]}").exists()]  # resume after a stop
        with ThreadPoolExecutor(args.jobs) as pool:
            futures = {pool.submit(run_chain, t, a, d, r, out, args.timeout): (t, a, d, r) for t, a, d, r in chains}
            for f in futures:
                try:
                    print(f.result(), flush=True)
                except Exception as e:  # one failed chain must not stop the rest
                    print(f"FAILED {futures[f]}: {e!r}", flush=True)
    else:
        out = args.out.resolve()
        shiftnote_bin(out)  # before the threads start, so they don't race to create it
        with ThreadPoolExecutor(args.jobs) as pool:
            chains = PILOTS[args.round]
            futures = [pool.submit(run_chain, t, a, d, 1, out, args.timeout) for t, a, d in chains]
            for f in futures:
                print(f.result(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
