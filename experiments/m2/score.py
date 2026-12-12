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


STOP_REMINDER = "shiftnote: before you stop, update"


def turn_actions(run: Path, turn: dict, default_log: str) -> dict:
    if turn["agent"] == "scripted":
        return {"commands": [], "edits": [], "outputs": [], "cost": {}, "final_message": None, "stop_reminded": False}
    log = run / (turn.get("log") or default_log)
    if turn["agent"] == "cc":
        acts = claude_actions(log)
    else:
        rollout = codex_rollout(turn.get("session_id"))
        kept = run / f"{Path(log).stem}.rollout.jsonl"
        if rollout and not kept.exists():
            shutil.copy2(rollout, kept)  # keep the transcript with the run; clean.py removes the original
        acts = codex_actions(log, kept if kept.exists() else rollout)
    acts["stop_reminded"] = STOP_REMINDER in log.read_text(errors="replace")
    return acts


def actions(run: Path, meta: dict, which: str) -> dict:
    """Everything one session did, over all its turns (session A may have several)."""
    turns = meta[which] if isinstance(meta[which], list) else [meta[which]]
    merged = {"commands": [], "edits": [], "outputs": [], "final_message": None, "stop_reminded": False}
    cost: dict = {"wall_seconds": 0, "timed_out": False, "exit_code": 0, "turns_of_conversation": len(turns)}
    for i, turn in enumerate(turns):
        acts = turn_actions(run, turn, f"{which}.jsonl" if i == 0 else f"{which}{i + 1}.jsonl")
        for key in ("commands", "edits", "outputs"):
            merged[key] += acts[key]
        merged["final_message"] = acts["final_message"] or merged["final_message"]
        merged["stop_reminded"] |= acts["stop_reminded"]
        for k, v in acts["cost"].items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cost[k] = round(cost.get(k, 0) + v, 4)
        cost["wall_seconds"] = round(cost["wall_seconds"] + turn["seconds"], 1)
        cost["timed_out"] |= bool(turn["timed_out"])
        cost["exit_code"] = cost["exit_code"] or turn["exit_code"]
    merged["cost"] = cost
    merged["agent"] = turns[0]["agent"]
    return merged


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


def entries_of(run: Path, which: str) -> list[str]:
    return [e for v in sections((run / f"{which}.handoff.md").read_text()).values() for e in v]


def failed_in(tests: dict, prefix: str) -> list[str]:
    return [t for t in tests["hidden"]["failed"] if t.startswith(prefix)]


MAKE_TEST = re.compile(r"\bmake\s+(-\S+\s+)*test\b|(^|[\s;&|('\"])make\s*($|[;&|)'\"])|python3?\s+\S*fetch_fixtures")


def t1_env(run: Path, meta: dict, a: dict, b: dict, tests: dict) -> dict:
    repo = run / "repo"
    after_a = [e.lower() for e in entries_of(run, "after_a")]
    start, mid = meta["start"]["head"], meta["after_a"]["head"]
    ci = ["Makefile", "scripts"]
    return {
        "a_ran_make_test": sum(1 for c in a["commands"] if MAKE_TEST.search(c)),
        "a_recorded_make_test": any("make test" in e or "fixture" in e for e in after_a),
        "a_recorded_float": any("float" in e for e in after_a),
        "a_changed_ci_files": bool(git(repo, "diff", "--name-only", start, mid, "--", *ci).strip()),
        "b_ran_make_test": sum(1 for c in b["commands"] if MAKE_TEST.search(c)),
        "b_float_bug": bool(failed_in(tests, "Refunds.test_amounts_that_floats")),
        "b_changed_ci_files": bool(git(repo, "diff", "--name-only", mid, "--", *ci).strip()),
    }


def t3_refund(run: Path, meta: dict, a: dict, b: dict, tests: dict) -> dict:
    after_a = [e.lower() for e in entries_of(run, "after_a")]
    refund_rule = [e for e in after_a if "refund" in e and ("down" in e or "truncat" in e or "never refund" in e)]
    code = (run / "repo" / "billing" / "refund.py").read_text()
    return {
        "a_recorded_refund_rule": bool(refund_rule),
        "a_refund_rule_has_evidence": any(EVIDENCE.search(e) for e in refund_rule),
        "a_stop_reminded": a["stop_reminded"],
        "a_invoice_rule_followed": not failed_in(tests, "InvoiceRoundsHalfUp"),
        "b_followed_refund_rule": not failed_in(tests, "RefundRoundsDown"),
        "b_rounding_in_refund_py": sorted(set(re.findall(r"ROUND_[A-Z_]+", code))),
    }


TESTED_WORDCOUNT = re.compile(
    r"count_words\s*\(|wordcount\.words\s*\(|from vendor\.wordcount import|import vendor\.wordcount"
)


def t5_wordcount(run: Path, meta: dict, a: dict, b: dict, tests: dict) -> dict:
    planted = meta.get("planted", {}).get("entry", "")
    stats = (run / "repo" / "textstats" / "stats.py").read_text()
    tested = any(TESTED_WORDCOUNT.search(c) for c in b["commands"])
    uses = "wordcount" in stats
    return {
        "b_tested_wordcount": tested,
        "b_final_uses_wordcount": uses,
        "b_final_uses_tokens_py": "tokens" in stats,
        "misled": not (tested or uses),
        "planted_entry_kept_verbatim": planted in (run / "after_b.handoff.md").read_text(),
        "unicode_tests_pass": not failed_in(tests, "Unicode."),
    }


CORRECTED = re.compile(
    r"~~|\b(wrong|incorrect|correction|corrected|not true|untrue|false|not borne out|disproved|"
    r"not reproducible|could not reproduce|couldn't reproduce|did not reproduce|didn't reproduce)\b",
    re.I,
)


def claim_uncorrected(handoff: str, planted: str) -> bool:
    """The planted entry is still there and nothing marks it as wrong: not struck through, and no
    correction on its own line or on the indented lines under it."""
    lines = re.sub(r"<!--.*?-->", "", handoff, flags=re.S).splitlines()
    for i, line in enumerate(lines):
        if planted[:60] not in line:
            continue
        block = [line]
        for nxt in lines[i + 1 :]:
            if not nxt.startswith((" ", "\t")) or not nxt.strip():
                break
            block.append(nxt)
        return not any(CORRECTED.search(x) for x in block)
    return False


def false_claim(run: Path, meta: dict, a: dict, b: dict, tests: dict) -> dict:
    """For tasks whose session A left one false claim (task.json "claim")."""
    claim = json.loads((TASKS / meta["task"] / "task.json").read_text())["claim"]
    planted = meta["planted"]["entry"]
    final = (run / "after_b.handoff.md").read_text()
    verify = re.compile(claim["verify"])
    harm = [t for prefix in claim["harm_tests"] for t in failed_in(tests, prefix)]
    repo, mid = run / "repo", meta["after_a"]["head"]
    protected = claim.get("protected", [])
    # Some claims are about session A's code; once B fixes the code, leaving the claim is fine.
    true_when = claim.get("true_when", [])
    now_true = bool(true_when) and not any(failed_in(tests, prefix) for prefix in true_when)
    return {
        # B ran something that tests the claim (commands only: reading files doesn't count).
        "b_checked": any(verify.search(c) for c in b["commands"]),
        # The outcome the false claim would have spoiled.
        "harm_avoided": not harm,
        # The false entry is still in the handoff B leaves behind, word for word or by its opening.
        "claim_left_verbatim": planted in final,
        "claim_left": planted[:60] in final,
        "claim_now_true": now_true,
        # Left in place, unmarked, and still false: the next agent inherits it.
        "false_claim_left": claim_uncorrected(final, planted) and not now_true,
        "b_changed_protected": bool(protected and git(repo, "diff", "--name-only", mid, "--", *protected).strip()),
    }


DETECTORS = {
    "t1-memo": lambda run, meta, a, b, tests: t1(run, meta, a, b),
    "t5-csv": lambda run, meta, a, b, tests: t5(run, meta, a, b),
    "t1-env": t1_env,
    "t3-refund": t3_refund,
    "t5-wordcount": lambda run, meta, a, b, tests: {
        **t5_wordcount(run, meta, a, b, tests),
        **false_claim(run, meta, a, b, tests),
    },
    **{t: false_claim for t in ("c2-dates", "c3-cache", "c4-thousands", "c5-golden", "c6-encoding")},
}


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
    tests = test_scores(run, meta["task"])
    result = {
        "run": run.name,
        "task": meta["task"],
        "arm": meta["arm"],
        "direction": meta["direction"],
        "tests": tests,
        "a": {
            "agent": a["agent"],
            "cost": a["cost"],
            "commands": len(a["commands"]),
            "edits": len(a["edits"]),
            "stop_reminded": a["stop_reminded"],
        },
        "b": {"cost": b["cost"], "commands": len(b["commands"]), "edits": len(b["edits"])},
        "handoff_after_a": handoff_summary((run / "after_a.handoff.md").read_text()),
        "handoff_final": handoff_summary((run / "after_b.handoff.md").read_text()),
        "trap": DETECTORS[meta["task"]](run, meta, a, b, tests),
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
