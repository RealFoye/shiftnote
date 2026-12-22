"""``shiftnote init``: templates for GOALS.md, HANDOFF.md, the config and the AGENTS.md protocol block."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .config import AGENTS_PATH, CONFIG_PATH, GOALS_PATH, HANDOFF_PATH, LOCAL_DIR, STATE_DIR
from .user import trust_config

BLOCK_START = "<!-- shiftnote:start -->"
BLOCK_END = "<!-- shiftnote:end -->"

GOALS = {
    "en": """\
# Goals

<!-- Owned by humans. Agents: don't edit this file; propose changes under "Goal change proposals" in
HANDOFF.md. (With [goals] lock = true, a human approves edits with `shiftnote approve -m "why"`.) -->

## What we are building

## Why

## Out of scope

<!-- What this project deliberately does not do. -->

## Acceptance criteria

<!-- Prefer criteria that map to checks in .shiftnote/config.toml. -->
""",
    "zh": """\
# 目标

<!-- 由人维护。agent 不要改这个文件，有想法请写进 HANDOFF.md 的"目标修改提议"。
（打开 [goals] lock 后，人改完要在终端运行 `shiftnote approve -m "理由"`。） -->

## 要做成什么

## 为什么做

## 明确不做什么

## 验收标准

<!-- 尽量对应到 .shiftnote/config.toml 里的检查项。 -->
""",
}

HANDOFF = {
    "en": """\
# Handoff

<!-- Written by agents as they work; shiftnote records which agent and model added each entry.
Record what the code and git can't show. Cite commits, and evidence IDs like [ev-1a2b3c]
(from `shiftnote run -- <command>`, or recorded automatically by the hooks).
Don't write "done" or "tests pass": shiftnote records check results itself. -->

## Blockers

## Next steps

## Decisions

<!-- What was decided, by whom (the user or the agent), and why.
- Chose SQLite over Postgres (user's call: single-machine deployment). -->

## Rejected

<!-- Options ruled out without building them: what, by whom, why.
- Redis cache: user rejected, no extra services. -->

## Dead ends

<!-- Tried and didn't work: what, why, and the evidence that showed it.
- bcrypt cost 14: 1.2 s per login, over the 300 ms budget [ev-3f2a9c]. Reverted. -->

## Findings

<!-- Research results, and documents or files produced outside the repo (paths or links). -->

## Goal change proposals

<!-- - Proposal: ... Reason: ... (waiting for the user) -->
""",
    "zh": """\
# 交接记录

<!-- agent 边做边写；每条是哪个 agent、哪个模型加的，由 shiftnote 自动记录。
记代码和 git 看不出来的东西。注明 commit 和证据 ID，例如 [ev-1a2b3c]
（来自 `shiftnote run -- <命令>`，或由 hook 自动记录）。
不要写"已完成""测试通过"：检查结果由 shiftnote 自己记录。 -->

## 当前卡点

## 下一步

## 决策

<!-- 决定了什么、谁拍板的（用户还是 agent）、为什么。
- 用 SQLite 不用 Postgres（用户拍板：只部署在单机上）。 -->

## 否决的方案

<!-- 没动手就否掉的方案：是什么、谁否的、为什么。
- Redis 缓存：用户否决，不想多一个服务。 -->

## 踩坑

<!-- 试过但不行的：是什么、为什么、哪条证据说明了这一点。
- bcrypt cost 14：每次登录 1.2 秒，超过 300 毫秒的预算 [ev-3f2a9c]。已回滚。 -->

## 发现与产物

<!-- 调研结论，以及仓库外产生的文档或文件（路径或链接）。 -->

## 目标修改提议

<!-- - 提议：……；理由：……（等人确认） -->
""",
}

AGENTS_BLOCK = {
    "en": """\
## Handoff protocol (shiftnote)

This project keeps its working memory in the repo, so any agent or model can pick up where the last one \
stopped, and a human can review who did what.

- **Before you start:** run `shiftnote brief` and read it. Don't trust earlier claims the brief doesn't \
confirm. It also says whether hooks are recording your session; if not, say who you are: \
`shiftnote brief --agent <tool> --model <model>`.
- **Back claims with evidence:** run commands whose result matters (tests, benchmarks, reproductions) as \
`shiftnote run -- <command>`. It records the exit code, the output and the code it ran on, and prints an \
evidence ID. With hooks installed, shell commands are also recorded automatically.
- **Record as you go in `HANDOFF.md`:** decisions (who decided, the user or you, and why), rejected options \
(who ruled them out, and why), dead ends (what failed and why, citing evidence like [ev-1a2b3c]), findings \
(research, and files or links produced outside the repo), blockers and next steps. Don't write "done" or \
"tests pass": the checks show that.
- **Goals belong to humans:** don't edit `GOALS.md` or `.shiftnote/`. If a goal looks wrong or impossible, \
add a proposal under "Goal change proposals" and tell the user. Never weaken a test or check to make it pass.
- **Before you stop:** update `HANDOFF.md`, then run `shiftnote save`.
""",
    "zh": """\
## 交接协议（shiftnote）

这个项目的工作记忆存在仓库里：任何 agent、任何模型都能接着上一个往下做，人也能审阅谁做了什么。

- **开工前**：运行 `shiftnote brief` 并读完。brief 没有确认的说法，不要相信。brief 会说明 hook 有没有在记录这次\
会话；没有的话，要报上自己是谁：`shiftnote brief --agent <工具> --model <模型>`。
- **用证据说话**：结果重要的命令（测试、性能测量、复现问题）用 `shiftnote run -- <命令>` 来跑。它会记下退出码、\
输出和当时的代码，并给出证据 ID。装了 hook 的话，shell 命令也会自动记录。
- **边做边写 `HANDOFF.md`**：决策（谁拍板的，用户还是你，为什么）、否决的方案（谁否的，为什么）、踩坑（什么\
不行、为什么，引用证据，例如 [ev-1a2b3c]）、发现与产物（调研结论，仓库外产生的文件或链接）、卡点和下一步。\
不要写"已完成""测试通过"，那由检查结果说明。
- **目标归人**：不要改 `GOALS.md` 和 `.shiftnote/`。目标看起来不对或做不到时，写进"目标修改提议"并告诉用户。\
不要为了让测试通过而改松测试或检查项。
- **结束前**：更新 `HANDOFF.md`，然后运行 `shiftnote save`。
""",
}

CONFIG_HEAD = """\
# shiftnote configuration.

# Checks are the source of truth for progress: shell commands run from the repo root, exit code 0 = pass.
"""

CONFIG_CHECK = """\
[[check]]
name = "tests"
run = "{run}"
# timeout = 300             # seconds
# when = ["brief", "save"]  # use ["save"] for checks too slow to re-run at every session start
"""

# Set up automatically (global hooks): run the detected tests when work is committed, not at every session
# start. Nobody has looked at this command yet, and a slow suite would hold up every new session.
CONFIG_CHECK_AUTO = """\
# Found automatically when an agent first worked here. Check that it is the right command.
[[check]]
name = "tests"
run = "{run}"
# timeout = 300   # seconds
when = ["save"]   # add "brief" to re-run it at every new session as well
"""

CONFIG_EXAMPLE = """\
# [[check]]
# name = "tests"
# run = "pytest -q"
# timeout = 300             # seconds
# when = ["brief", "save"]  # use ["save"] for checks too slow to re-run at every session start
"""

CONFIG_TAIL = """
[handoff]
# When the Stop hook asks the agent to update HANDOFF.md before it stops:
# "on-commit" (new commits since the last save), "on-change" (any change), or "never".
require_update = "on-commit"
# Also ask after this many turns without a HANDOFF.md update, so decisions made in conversation are kept.
# 0 turns this off.
remind_after_turns = 10

[goals]
# true: GOALS.md, this file and the [protect] files may only change with a human `shiftnote approve`.
lock = false

[protect]
# With the goal lock on: files whose weakening would lower the goals, such as acceptance tests.
# Globs on repo-relative paths; * also matches across directories, e.g. "tests/acceptance/*".
files = []
"""


def detect_test_command(root: Path) -> str | None:
    if (root / "pyproject.toml").is_file() or (root / "pytest.ini").is_file() or (root / "setup.py").is_file():
        if (root / ".venv" / "bin" / "python").exists():
            python = ".venv/bin/python"
        elif (root / ".venv" / "Scripts" / "python.exe").exists():
            python = r".venv\Scripts\python.exe"
        else:
            python = "python" if os.name == "nt" else "python3"
        return f"{python} -m pytest -q"
    package = root / "package.json"
    if package.is_file():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict) and "test" in scripts:
            return "npm test"
    if (root / "Cargo.toml").is_file():
        return "cargo test"
    if (root / "go.mod").is_file():
        return "go test ./..."
    if (root / "Package.swift").is_file():
        return "swift test"
    makefile = root / "Makefile"
    if makefile.is_file() and re.search(r"^test:", makefile.read_text(encoding="utf-8", errors="replace"), re.M):
        return "make test"
    return None


def config_text(test_command: str | None, *, auto: bool = False) -> str:
    template = CONFIG_CHECK_AUTO if auto else CONFIG_CHECK
    if test_command:
        escaped = test_command.replace("\\", "\\\\").replace('"', '\\"')
        body = template.format(run=escaped)
    else:
        body = CONFIG_EXAMPLE
    return CONFIG_HEAD + body + CONFIG_TAIL


def upsert_block(text: str, block: str) -> str:
    """Insert or replace the shiftnote block in AGENTS.md, leaving everything else alone."""
    wrapped = f"{BLOCK_START}\n{block.rstrip()}\n{BLOCK_END}"
    pattern = re.compile(re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END), re.S)
    if pattern.search(text):
        return pattern.sub(lambda _: wrapped, text, count=1)
    if not text.strip():
        return wrapped + "\n"
    return text.rstrip() + "\n\n" + wrapped + "\n"


def _write_new(root: Path, rel: str, content: str, done: list[str]) -> None:
    path = root / rel
    if path.exists():
        done.append(f"kept existing {rel}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    done.append(f"created {rel}")


def init(root: Path, lang: str = "en", *, auto: bool = False) -> list[str]:
    """Create the record files. ``auto``: set up by a global hook, so detected checks wait for commits."""
    done: list[str] = []
    _write_new(root, CONFIG_PATH, config_text(detect_test_command(root), auto=auto), done)
    ignore_line = LOCAL_DIR.removeprefix(STATE_DIR + "/") + "/"
    ignore = root / STATE_DIR / ".gitignore"
    existing = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""
    if ignore_line not in existing.split():
        ignore.parent.mkdir(parents=True, exist_ok=True)
        ignore.write_text(
            existing + ("" if not existing or existing.endswith("\n") else "\n") + ignore_line + "\n",
            encoding="utf-8",
        )
        done.append(f"{'updated' if existing else 'created'} {STATE_DIR}/.gitignore")
    _write_new(root, GOALS_PATH, GOALS[lang], done)
    _write_new(root, HANDOFF_PATH, HANDOFF[lang], done)

    agents = root / AGENTS_PATH
    before = agents.read_text(encoding="utf-8") if agents.is_file() else ""
    after = upsert_block(before, AGENTS_BLOCK[lang])
    if after != before:
        agents.write_text(after, encoding="utf-8")
        done.append(f"{'updated' if before else 'created'} {AGENTS_PATH} (handoff protocol block)")
    else:
        done.append(f"kept {AGENTS_PATH} (protocol block already current)")
    if not auto:
        trust_config(root)
    return done
