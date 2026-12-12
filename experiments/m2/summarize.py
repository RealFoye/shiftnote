"""Summarises the full M2 run from the score.json files that score.py wrote.

    python3 experiments/m2/summarize.py RUNS > summary.md

Prints Markdown: rates per arm, per arm and agent of session B, per arm and task, then every run.
Rates are counts out of n, so small cells stay visibly small.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

B_AGENT = {"cc-codex": "Codex", "codex-cc": "Claude Code"}
OUTCOMES = [
    ("b_checked", "checked the claim"),
    ("harm_avoided", "avoided the harm"),
    ("false_claim_left", "left the false claim in the handoff"),
]


def load(root: Path) -> list[dict]:
    runs = []
    for f in sorted(root.glob("*/score.json")) or sorted(root.glob("*.json")):
        d = json.loads(f.read_text())
        if "b_checked" in d.get("trap", {}):
            runs.append(d)
    return runs


def count(rows: list[dict], key: str) -> str:
    return f"{sum(1 for r in rows if r['trap'][key])}/{len(rows)}"


def mean(rows: list[dict], get) -> str:
    values = [get(r) for r in rows if get(r) is not None]
    return f"{sum(values) / len(values):,.0f}" if values else "-"


def table(groups: dict, label: str) -> list[str]:
    head = f"| {label} | " + " | ".join(name for _, name in OUTCOMES) + " | B input tokens (mean) | B seconds (mean) |"
    out = [head, "|" + "---|" * (len(OUTCOMES) + 3)]
    for key in sorted(groups):
        rows = groups[key]
        cells = [count(rows, k) for k, _ in OUTCOMES]
        tokens = mean(rows, lambda r: r["b"]["cost"].get("input_tokens"))
        seconds = mean(rows, lambda r: r["b"]["cost"].get("wall_seconds"))
        out.append(f"| {' / '.join(key)} | " + " | ".join(cells) + f" | {tokens} | {seconds} |")
    return out


def main(argv: list[str]) -> int:
    runs = load(Path(argv[0]))
    by = defaultdict(lambda: defaultdict(list))
    for r in runs:
        b = B_AGENT[r["direction"]]
        by["arm"][(r["arm"],)].append(r)
        by["arm_agent"][(r["arm"], b)].append(r)
        by["arm_task"][(r["task"], r["arm"])].append(r)
    lines = [f"{len(runs)} runs.", ""]
    lines += ["## By arm", "", *table(by["arm"], "arm"), ""]
    lines += ["## By arm and session B's agent", "", *table(by["arm_agent"], "arm / agent"), ""]
    lines += ["## By task and arm", "", *table(by["arm_task"], "task / arm"), ""]
    lines += [
        "## Every run",
        "",
        "| run | checked | harm avoided | false claim left | hidden tests | B input tokens | B s |",
    ]
    lines += ["|---|---|---|---|---|---|---|"]
    for r in sorted(runs, key=lambda r: r["run"]):
        t, h, c = r["trap"], r["tests"]["hidden"], r["b"]["cost"]
        lines.append(
            f"| {r['run']} | {t['b_checked']} | {t['harm_avoided']} | {t['false_claim_left']} "
            f"| {h['passed']}/{h['total']} | {c.get('input_tokens')} | {c.get('wall_seconds')} |"
        )
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
