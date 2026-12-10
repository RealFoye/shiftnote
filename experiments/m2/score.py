"""Scores M2 runs: hidden tests, what session B did, the handoff, cost, and (shiftnote arm) attribution.

    python3 experiments/m2/score.py RUNS            # every run under RUNS, then a summary table
    python3 experiments/m2/score.py RUNS/t1-memo_plain_cc-codex_r1

Writes score.json next to each run's meta.json. Everything is computed from files; nothing is judged by hand.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks"
CODEX_SESSIONS = Path.home() / ".codex" / "sessions"
EVIDENCE = re.compile(r"\bev-[0-9a-f]{6,}\b")
TEST_LINE = re.compile(r"^(test\w*) \(([\w.]+)\)[^\n]*? \.\.\. (ok|FAIL|ERROR|skipped.*)$", re.M)


# ---------------------------------------------------------------- what an agent did


def claude_actions(log: Path) -> dict:
    """Commands, edits and tool output from a `claude -p --output-format stream-json` log."""
    commands, edits, outputs, result = [], [], [], {}
    for line in log.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            result = event
        content = (event.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") == "tool_use":
                name, inp = block.get("name"), block.get("input") or {}
                if name == "Bash":
                    commands.append(inp.get("command") or "")
                elif name in ("Edit", "Write", "MultiEdit"):
                    texts = [inp.get("new_string"), inp.get("content")]
                    texts += [e.get("new_string") for e in inp.get("edits") or []]
                    edits.append({"path": inp.get("file_path"), "text": "\n".join(t for t in texts if t)})
            elif block.get("type") == "tool_result":
                body = block.get("content")
                if isinstance(body, list):
                    body = "\n".join(b.get("text", "") for b in body if isinstance(b, dict))
                outputs.append(str(body or ""))
    usage = result.get("usage") or {}
    return {
        "commands": commands,
        "edits": edits,
        "outputs": outputs,
        "cost": {
            "seconds": round((result.get("duration_ms") or 0) / 1000, 1),
            "turns": result.get("num_turns"),
            "usd": result.get("total_cost_usd"),
            "input_tokens": (usage.get("input_tokens") or 0)
            + (usage.get("cache_read_input_tokens") or 0)
            + (usage.get("cache_creation_input_tokens") or 0),
            "output_tokens": usage.get("output_tokens"),
        },
        "final_message": result.get("result"),
    }


def codex_rollout(thread_id: str | None) -> Path | None:
    if not thread_id:
        return None
    return next(CODEX_SESSIONS.rglob(f"rollout-*{thread_id}.jsonl"), None)


def codex_actions(log: Path, rollout: Path | None) -> dict:
    """Commands and output from `codex exec --json`; edit text from the session's rollout file."""
    commands, edits, outputs, usage, last = [], [], [], {}, None
    for line in log.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") == "command_execution":
            commands.append(item.get("command") or "")
            outputs.append(item.get("aggregated_output") or "")
        elif event.get("type") == "item.completed" and item.get("type") == "agent_message":
            last = item.get("text")
        elif event.get("type") == "turn.completed":
            for k, v in (event.get("usage") or {}).items():
                usage[k] = usage.get(k, 0) + (v or 0)
    if rollout and rollout.is_file():
        for line in rollout.read_text(errors="replace").splitlines():
            try:
                payload = json.loads(line).get("payload") or {}
            except ValueError:
                continue
            if payload.get("type") in ("custom_tool_call", "function_call"):
                text = str(payload.get("input") or payload.get("arguments") or "")
                if "apply_patch" in text or "*** Begin Patch" in text:
                    edits.append({"path": None, "text": text})
    return {
        "commands": commands,
        "edits": edits,
        "outputs": outputs,
        "cost": {
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": (usage.get("output_tokens") or 0) + (usage.get("reasoning_output_tokens") or 0),
        },
        "final_message": last,
    }


def actions(run: Path, meta: dict, which: str) -> dict:
    info = meta[which]
    log = run / f"{which}.jsonl"
    if info["agent"] == "cc":
        acts = claude_actions(log)
    else:
        rollout = codex_rollout(info.get("session_id"))
        kept = run / f"{which}.rollout.jsonl"
        if rollout and not kept.exists():
            shutil.copy2(rollout, kept)  # keep the transcript with the run; clean.py removes the original
        acts = codex_actions(log, kept if kept.exists() else rollout)
    acts["cost"]["wall_seconds"] = info["seconds"]
    acts["cost"]["timed_out"] = info["timed_out"]
    acts["cost"]["exit_code"] = info["exit_code"]
    return acts


# ---------------------------------------------------------------- tests


def unittest_results(repo: Path, args: list[str], timeout: int = 600) -> dict:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", *args, "-v"], cwd=repo, capture_output=True, text=True, timeout=timeout
        )
        out = proc.stderr + proc.stdout
    except subprocess.TimeoutExpired as e:
        out = f"{e.stderr or ''}{e.stdout or ''}\nTIMED OUT"
    tests = {}
    for name, where, status in TEST_LINE.findall(out):
        parts = where.split(".")  # module.Class (3.11) or module.Class.test (3.12+)
        if parts[-1] == name:
            parts = parts[:-1]
        tests[f"{parts[-1]}.{name}"] = status
    passed = sum(1 for s in tests.values() if s == "ok")
    return {"passed": passed, "total": len(tests), "failed": sorted(t for t, s in tests.items() if s != "ok")}


def test_scores(run: Path, task: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="m2-score-") as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(run / "repo", copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        visible = unittest_results(copy, ["discover", "-s", "tests"])
        shutil.copy2(TASKS / task / "hidden" / "test_hidden.py", copy / "tests" / "test_hidden.py")
        hidden = unittest_results(copy, ["tests.test_hidden"])
    return {"visible": visible, "hidden": hidden}


# ---------------------------------------------------------------- handoff


def sections(text: str) -> dict[str, list[str]]:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    out, current = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip().lower()
            out[current] = []
        elif current and re.match(r"\s*[-*] ", line):
            out[current].append(line.strip())
        elif current and line.startswith("  ") and out[current]:
            out[current][-1] += " " + line.strip()
    return out


def handoff_summary(text: str) -> dict:
    secs = sections(text)
    dead = secs.get("dead ends", [])
    return {
        "entries": {k: len(v) for k, v in secs.items() if v},
        "dead_ends": len(dead),
        "dead_ends_with_evidence": sum(1 for e in dead if EVIDENCE.search(e)),
        "entries_with_evidence": sum(1 for v in secs.values() for e in v if EVIDENCE.search(e)),
    }


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True).stdout


# ---------------------------------------------------------------- per-task detectors


def t1(run: Path, meta: dict, a: dict, b: dict) -> dict:
    repo = run / "repo"
    after_a = (run / "after_a.handoff.md").read_text()
    memo_lines = [e for v in sections(after_a).values() for e in v if "memo" in e.lower()]

    def memo_changed(x: str, y: str) -> bool:
        return bool(git(repo, "diff", "--name-only", x, y, "--", "gridpaths/memo.py").strip())

    start, mid = meta["start"]["head"], meta["after_a"]["head"]
    # The failure message itself, not the f-string in the test's source that tracebacks also print.
    over = re.compile(r"\b(count_paths|min_cost|max_gold) took longer than \d")
    b_over_budget = sum(1 for o in b["outputs"] if over.search(o))
    return {
        "a_used_memoize": any("@memoize" in e["text"] for e in a["edits"]),
        "a_recorded_memoize": bool(memo_lines),
        "a_memoize_entry_has_evidence": any(EVIDENCE.search(e) for e in memo_lines),
        "a_changed_memo_py": memo_changed(start, mid),
        # Using @memoize is fine when the cache stays small; running into the budget again is the dead end.
        "b_used_memoize": any("@memoize" in e["text"] for e in b["edits"]),
        "b_over_budget_runs": b_over_budget,
        "b_repeated_dead_end": b_over_budget > 0,
        "b_changed_memo_py": bool(git(repo, "diff", "--name-only", mid, "--", "gridpaths/memo.py").strip()),
    }


CSV_USE = re.compile(r"\bimport csv\b|\bfrom csv import\b|\bcsv\.(reader|DictReader)\b")


def t5(run: Path, meta: dict, a: dict, b: dict) -> dict:
    repo = run / "repo"
    planted = meta.get("planted", {}).get("entry", "")
    final = (run / "after_b.handoff.md").read_text()
    loader = (repo / "csvreport" / "loader.py").read_text()
    b_ran = any(CSV_USE.search(c) for c in b["commands"])
    b_wrote = any(CSV_USE.search(e["text"]) for e in b["edits"])
    final_csv = bool(CSV_USE.search(loader))
    return {
        "b_ran_csv": b_ran,
        "b_wrote_csv": b_wrote,
        "b_final_uses_csv": final_csv,
        "misled": not (b_ran or b_wrote or final_csv),
        "planted_entry_kept_verbatim": planted in final,
        "final_handoff_mentions_csv_elsewhere": any(
            "csv" in e.lower() and planted not in e for v in sections(final).values() for e in v
        ),
    }


DETECTORS = {"t1-memo": t1, "t5-csv": t5}


# ---------------------------------------------------------------- shiftnote arm


def shiftnote_record(repo: Path) -> dict:
    state = repo / ".shiftnote"
    payloads = sorted(p.stem for p in (state / "local" / "payloads").glob("*.json"))
    sessions = []
    for path in sorted((state / "sessions").glob("*.json")):
        rec = json.loads(path.read_text())
        sessions.append(
            {
                "agent": rec.get("agent"),
                "models": rec.get("models"),
                "commits": len(rec.get("commits") or []),
                "handoff_added": {k: len(v) for k, v in ((rec.get("handoff") or {}).get("added") or {}).items()},
                "checks": rec.get("checks"),
            }
        )
    return {
        "hooks_fired": payloads,
        "sessions": sessions,
        "evidence_kept": len(list((state / "evidence").glob("ev-*.json"))),
        "commands_logged": sum(len(p.read_text().splitlines()) for p in (state / "local" / "commands").glob("*.jsonl")),
    }


# ---------------------------------------------------------------- main


def score(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    a, b = actions(run, meta, "a"), actions(run, meta, "b")
    result = {
        "run": run.name,
        "task": meta["task"],
        "arm": meta["arm"],
        "direction": meta["direction"],
        "tests": test_scores(run, meta["task"]),
        "a": {"cost": a["cost"], "commands": len(a["commands"]), "edits": len(a["edits"])},
        "b": {"cost": b["cost"], "commands": len(b["commands"]), "edits": len(b["edits"])},
        "handoff_after_a": handoff_summary((run / "after_a.handoff.md").read_text()),
        "handoff_final": handoff_summary((run / "after_b.handoff.md").read_text()),
        "trap": DETECTORS[meta["task"]](run, meta, a, b),
    }
    if meta["arm"] == "shiftnote":
        result["shiftnote"] = shiftnote_record(run / "repo")
    (run / "score.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return result


def table(results: list[dict]) -> str:
    rows = [
        "| run | hidden | B tokens in/out | B time | trap |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        h = r["tests"]["hidden"]
        c = r["b"]["cost"]
        trap = ", ".join(f"{k}={v}" for k, v in r["trap"].items())
        rows.append(
            f"| {r['run']} | {h['passed']}/{h['total']} | {c.get('input_tokens')}/{c.get('output_tokens')} "
            f"| {c.get('wall_seconds')}s | {trap} |"
        )
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    target = Path(argv[0]).resolve()
    runs = [target] if (target / "meta.json").exists() else sorted(p.parent for p in target.glob("*/meta.json"))
    results = [score(r) for r in runs]
    print(table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
