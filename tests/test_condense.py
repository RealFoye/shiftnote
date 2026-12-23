"""Long briefs for Claude Code: condensed to fit its hook limit, with the complete record left alone and pointed to."""

import json
import re
import shutil
import unicodedata
from pathlib import Path

import pytest
from conftest import CMD_TRUE, commit_all, exit_cmd, toml_str, touch_cmd, unlock_goals, write

from shiftnote.brief import build_brief
from shiftnote.cli import main
from shiftnote.condense import MARK, TARGET, Item, Section, condense, share, shorten, size
from shiftnote.config import load_config
from shiftnote.evidence import local_commands, run_and_record
from shiftnote.hooks import handle
from shiftnote.record import save
from shiftnote.scaffold import GOALS as GOALS_TEMPLATE
from shiftnote.session import Identity, current_session

LIMIT = 10_000  # Claude Code's cap on additionalContext
SIZES = [5_000, 9_999, 10_000, 10_001, 30_000, 100_000]
SID = "11111111-2222-3333-4444-555555555555"

GOAL = "目标标记：离线也能用"
KEY_ENTRIES = {
    "决策": "用 SQLite 不用 Postgres（用户拍板：只部署在单机上）",
    "否决的方案": "Redis 缓存：用户否决，不想多一个服务",
    "踩坑": "bcrypt cost 14 每次登录 1.2 秒，超出预算",
    "当前卡点": "等用户提供生产证书",
    "下一步": "给导出接口补分页",
}
HEADINGS = ["当前卡点", "下一步", "决策", "否决的方案", "踩坑", "发现与产物"]


def record(length: int) -> str:
    """A Chinese HANDOFF.md of exactly ``length`` characters. The user's decision is its oldest decision."""
    fill = "这是一条用来占位的历史记录，写了当时的背景、做法和理由。" * 4
    count = 0
    while True:
        parts = ["# 交接记录\n"]
        for heading in HEADINGS:
            old = [f"- 旧记录 {i}：{fill}" for i in range(count)]
            key = [f"- {KEY_ENTRIES[heading]}"] if heading in KEY_ENTRIES else []
            parts.append("\n".join([f"## {heading}\n", *(key + old if heading == "决策" else old + key)]) + "\n")
        text = "\n".join(parts)
        if len(text) + (len(fill) + 12) * len(HEADINGS) > length - 10:
            break
        count += 1
    text += "- 补齐："
    text += "补" * (length - len(text) - 1) + "\n"
    assert len(text) == length
    return text


def claude_start(root: Path, **payload) -> str:
    out = handle("claude-code", "session-start", {"cwd": str(root), "session_id": SID, "source": "startup", **payload})
    return out["hookSpecificOutput"]["additionalContext"]


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def is_condensed(text: str) -> bool:
    return text.startswith("# shiftnote brief (condensed)\n")


def pointed_to(text: str, name: str) -> Path:
    """The file a condensed brief sends the agent to."""
    found = re.search(rf"^- [^\n]*?: (\S[^\n]*{re.escape(name)}) \(([\d,]+) lines, ([\d,]+) characters\)$", text, re.M)
    assert found, text[:1500]
    return Path(found[1])


@pytest.fixture
def project(repo):
    unlock_goals(repo)
    write(repo, "GOALS.md", f"# 目标\n\n## 要做成什么\n\n{GOAL}。\n\n## 验收标准\n\n- 断网时能打开。\n")
    commit_all(repo, "goals")
    save(repo, load_config(repo))
    return repo


# --- the six sizes ---------------------------------------------------------------------------


@pytest.mark.parametrize("length", SIZES)
def test_records_of_every_size_reach_claude_within_its_limit(project, length):
    write(project, "HANDOFF.md", record(length))
    before = (project / "HANDOFF.md").read_bytes()
    text = claude_start(project)
    assert size(text) <= LIMIT
    for heading, marker in KEY_ENTRIES.items():
        # The user's decision is the oldest one. A full brief lists only the latest few, as it always has.
        assert marker in text or (heading == "决策" and "### Decisions (latest 5 of " in text)
    assert GOAL in text
    assert re.search(r"^- `ok`: ", text, re.M)  # the latest check results
    if length >= 30_000:
        assert is_condensed(text)
        assert size(text) <= TARGET
    assert (project / "HANDOFF.md").read_bytes() == before


@pytest.mark.parametrize("length", SIZES)
def test_only_a_brief_over_the_limit_is_condensed(project, length):
    """The boundary itself: here the brief, not HANDOFF.md, has exactly this many characters."""
    cfg = load_config(project)

    def full_with(padding: int) -> str:
        write(project, "HANDOFF.md", f"# 交接记录\n\n## 下一步\n\n- {'字' * padding}\n")
        return build_brief(project, cfg, run=False)

    full = full_with(1 + length - size(full_with(1)))
    assert size(full) == length
    text = build_brief(project, cfg, run=False, limit=LIMIT)
    if length <= LIMIT:
        assert text == full
    else:
        assert is_condensed(text)
        assert size(text) <= TARGET


@pytest.mark.parametrize("length", SIZES)
def test_read_only_sessions_write_nothing_at_any_size(project, length):
    write(project, "HANDOFF.md", record(length))
    before = tree(project)
    text = claude_start(project, permission_mode="plan")
    assert tree(project) == before
    assert size(text) <= LIMIT
    assert "read-only" in text
    if is_condensed(text):
        assert "read these files directly" in text
        assert "shiftnote brief --no-run" not in text  # that command records the session


@pytest.mark.parametrize("length", SIZES)
def test_codex_and_antigravity_still_get_the_full_brief(project, length):
    write(project, "HANDOFF.md", record(length))
    where = {"cwd": str(project), "read_only": True}
    codex = handle("codex", "session-start", {**where, "session_id": SID})["hookSpecificOutput"]["additionalContext"]
    agy = handle("antigravity", "session-start", {**where, "conversationId": SID})["injectSteps"][0]["systemMessage"]
    for agent, text in (("codex", codex), ("antigravity", agy["systemMessage"])):
        session = {"agent": agent, "session_id": SID, "models": []}
        assert text == build_brief(project, load_config(project), read_only=True, session=session)
        assert not is_condensed(text)
    if length == 100_000:
        assert size(codex) > LIMIT


# --- what a condensed brief says -------------------------------------------------------------


def test_it_opens_by_sending_the_agent_to_the_complete_record(project):
    write(project, "HANDOFF.md", record(30_000))
    text = claude_start(project)
    opening = text[:1_000]
    assert "only a summary" in opening
    assert "MUST read the complete record" in opening
    assert "Do not rely on this summary alone" in opening
    assert pointed_to(text, "HANDOFF.md").read_text(encoding="utf-8") == record(30_000)
    assert GOAL in pointed_to(text, "GOALS.md").read_text(encoding="utf-8")
    assert "30,000 characters" in opening


def test_the_pointer_works_from_a_folder_above_the_project(project):
    config = Path.home() / ".config" / "shiftnote" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"[global]\nfolders = [{json.dumps(str(project.parent))}]\n", encoding="utf-8")
    write(project, "HANDOFF.md", record(30_000))
    payload = {"cwd": str(project.parent), "session_id": SID}
    out = handle("claude-code", "session-start", payload, scope="global")
    text = out["hookSpecificOutput"]["additionalContext"]
    assert is_condensed(text)
    assert "a folder above the project" in text
    assert pointed_to(text, "HANDOFF.md").is_absolute()
    assert pointed_to(text, "HANDOFF.md").read_text(encoding="utf-8") == record(30_000)


def test_the_full_brief_stays_available_on_the_command_line(project, monkeypatch, capsys):
    write(project, "HANDOFF.md", record(100_000))
    monkeypatch.chdir(project)
    assert main(["brief", "--no-run"]) == 0
    full = capsys.readouterr().out
    assert not is_condensed(full)
    assert size(full) > LIMIT


def test_nothing_is_left_out_silently(project):
    write(project, "HANDOFF.md", record(100_000))
    text = claude_start(project)
    total = record(100_000).split("## 决策")[1].split("## ")[0].count("\n- ")
    assert re.search(rf"^## Decisions \(\d+ of {total} shown\)$", text, re.M)


def test_a_person_s_decision_outranks_newer_ones_but_the_latest_stays(project):
    decisions = [
        "- Use SQLite (user's call: one machine)",
        *[f"- Agent choice {i}: {'because ' * 400}" for i in range(60)],
    ]
    write(project, "HANDOFF.md", "# Handoff\n\n## Decisions\n\n" + "\n".join(decisions) + "\n")
    text = build_brief(project, load_config(project), run=False, limit=LIMIT)
    assert "Use SQLite (user's call: one machine)" in text
    assert "Agent choice 59" in text
    assert "Agent choice 0:" not in text


def test_open_work_is_taken_from_both_ends(project):
    steps = [f"- step {i:02}: {'detail ' * 60}" for i in range(60)]
    write(project, "HANDOFF.md", "# Handoff\n\n## Next steps\n\n" + "\n".join(steps) + "\n")
    text = claude_start(project)
    assert "step 00" in text
    assert "step 59" in text


def test_evidence_ids_survive_shortening(project):
    long = "很长的经过。" * 1_000
    write(
        project,
        "HANDOFF.md",
        f"# 交接记录\n\n## 踩坑\n\n- 试过方案甲：{long}[ev-abc123]\n- 没证据：{long}\n" + "\n" * 5,
    )
    text = build_brief(project, load_config(project), run=False, limit=LIMIT)
    assert is_condensed(text)
    assert MARK in text
    assert "ev-abc123: MISSING" in text
    assert "no evidence" in text


def test_a_failing_check_and_its_last_output_are_kept(project):
    config = project / ".shiftnote" / "config.toml"
    config.write_text(f'[[check]]\nname = "unit"\nrun = {toml_str(CMD_TRUE)}\n', encoding="utf-8")
    save(project, load_config(project))
    config.write_text(f'[[check]]\nname = "unit"\nrun = {toml_str(exit_cmd(1, "3 tests failed"))}\n', encoding="utf-8")
    write(project, "HANDOFF.md", record(30_000))
    text = claude_start(project)
    assert is_condensed(text)
    line = next(ln for ln in text.splitlines() if ln.startswith("- `unit`"))
    assert "FAIL (exit 1)" in line
    assert "last output: 3 tests failed" in text


def test_records_without_known_sections_or_with_prose_only(project):
    write(project, "HANDOFF.md", "# Notes\n\n" + "Just prose, no sections. " * 1_000)
    text = claude_start(project)
    assert is_condensed(text)
    assert "Just prose" in text
    write(project, "HANDOFF.md", "# 交接\n\n## 当前卡点\n\n" + "没有列表，只有一大段话。" * 2_000)
    text = claude_start(project)
    assert is_condensed(text)
    assert "没有列表，只有一大段话。" in text
    (project / "HANDOFF.md").unlink()
    write(project, "GOALS.md", f"# 目标\n\n{'很长的目标。' * 2_000}\n")
    text = claude_start(project)
    assert is_condensed(text)
    assert "(no HANDOFF.md)" in text


@pytest.mark.parametrize("limit", [2_500, 5_000, 20_000])
def test_other_limits_are_kept_too(project, limit):
    write(project, "HANDOFF.md", record(100_000))
    text = build_brief(project, load_config(project), run=False, limit=limit)
    assert is_condensed(text)
    assert size(text) <= min(limit, TARGET)


def test_the_worst_record_still_fits(project):
    emoji = "👩‍👩‍👧‍👦" * 3_000
    cites = " ".join(f"[ev-{i:06x}]" for i in range(2_000))
    body = "".join(f"## {h}\n\n- {emoji}\n- {cites}\n" + "- 短\n" * 2_000 + "\n" for h in HEADINGS)
    write(project, "HANDOFF.md", "# 交接记录\n\n" + body)
    write(project, "GOALS.md", "# 目标\n\n" + "".join(f"## 目标 {i}\n\n{'长' * 500}\n\n" for i in range(200)))
    text = claude_start(project)
    assert is_condensed(text)
    assert size(text) <= TARGET
    assert text.endswith("run `shiftnote save`.\n")


def test_private_storage_keeps_raw_logs_out_of_the_project(project, monkeypatch):
    monkeypatch.setenv("SHIFTNOTE_LOCAL_STORAGE", "private")
    write(project, "HANDOFF.md", record(100_000))
    before = set(tree(project))
    assert is_condensed(claude_start(project))
    new = {p for p in set(tree(project)) - before if not p.startswith(".git/")}
    assert new <= {".shiftnote/local/seen.json"}


# --- read-only sessions: nothing in the brief may ask for a write ------------------------------

# Steps that write: shiftnote commands that record something, and edits to the record.
WRITES = re.compile(
    r"`shiftnote (?:save|run|rerun|check|approve|init|brief)\b|\b(?:update|add|cite|record)\b[^.:]*\bHANDOFF\.md"
    r"|\brecord as you go\b|\bcite them\b|\bproposal and\b|\bbefore (?:removing|editing|saving)\b|\bcommit these\b",
    re.I,
)
FORBIDS = re.compile(r"\b(?:don't|do not)\b", re.I)


def write_steps(text: str) -> list[str]:
    """Sentences that send the agent to a step that writes, leaving out those that forbid one."""
    sentences = [s for line in text.splitlines() for s in re.split(r"(?<=[.;])\s+", line)]
    return [s for s in sentences if WRITES.search(s) and not FORBIDS.search(s)]


def start(agent: str, root: Path, **payload) -> str:
    where = {"workspacePaths": [str(root)], "conversationId": SID} if agent == "antigravity" else {"cwd": str(root)}
    out = handle(agent, "session-start", {**where, "session_id": SID, **payload})
    if agent == "antigravity":
        return out["injectSteps"][0]["systemMessage"]["systemMessage"]
    return out["hookSpecificOutput"]["additionalContext"]


@pytest.fixture
def troubled(repo):
    """A project where every warning that can suggest a write shows up: goals never approved, a save conflict, a
    handoff edited since the last save, and a session that stopped without writing up its last command."""
    config = repo / ".shiftnote" / "config.toml"
    config.write_text(
        f'[[check]]\nname = "mark"\nrun = {toml_str(touch_cmd("check_ran.marker"))}\n\n[goals]\nlock = true\n',
        encoding="utf-8",
    )
    commit_all(repo, "config")
    save(repo, load_config(repo))
    (repo / "check_ran.marker").unlink()
    write(repo, ".shiftnote/conflicts/status-rev1-abcd.json", "{}\n")
    last = {"cwd": str(repo), "session_id": "last", "model": "gpt-6"}
    handle("codex", "session-start", last)
    tool = {"tool_name": "Bash", "tool_input": {"command": "make bench"}, "tool_response": "Exit code: 0\nok"}
    handle("codex", "post-tool-use", {**last, **tool})
    return repo


READ_ONLY = [
    ("claude-code", "plan"),
    ("claude-code", "read_only"),
    ("claude-code", "env"),
    ("codex", "read_only"),
    ("codex", "env"),
    ("antigravity", "read_only"),
    ("antigravity", "env"),
]


@pytest.mark.parametrize("length", [2_000, 30_000])
@pytest.mark.parametrize(("agent", "how"), READ_ONLY)
def test_a_read_only_brief_never_asks_for_a_write(troubled, monkeypatch, agent, how, length):
    write(troubled, "HANDOFF.md", record(length))
    if how == "env":
        monkeypatch.setenv("SHIFTNOTE_READ_ONLY", "1")
    extra = {"plan": {"permission_mode": "plan"}, "read_only": {"read_only": True}, "env": {}}[how]
    before = tree(troubled)
    text = start(agent, troubled, **extra)
    tool = {"tool_name": "Bash", "tool_input": {"command": "make x"}, "tool_response": "ok"}
    where = {"cwd": str(troubled), "session_id": SID, "workspacePaths": [str(troubled)], "conversationId": SID}
    handle(agent, "post-tool-use", {**where, **tool, **extra})
    handle(agent, "stop", {**where, **extra})
    assert tree(troubled) == before
    assert is_condensed(text) is (agent == "claude-code" and length == 30_000)

    assert write_steps(text) == []
    protocol = text.split("\n## Protocol\n")[1]
    assert "read, verify and report" in protocol
    assert "AGENTS.md" in protocol  # it asks for saves too, so the brief has to say that they don't apply
    # The warnings themselves are still there.
    assert "never been approved by a human" in text
    assert "Concurrent save conflict" in text
    assert "does not match the digest" in text
    assert "make bench" in text


@pytest.mark.parametrize("length", [2_000, 30_000])
def test_a_writable_brief_still_asks_for_the_handoff(troubled, length):
    """The same project in an ordinary session, which also shows that write_steps() finds what it looks for."""
    write(troubled, "HANDOFF.md", record(length))
    steps = "\n".join(write_steps(claude_start(troubled)))
    for step in ("update HANDOFF.md, then run `shiftnote save`", "`shiftnote approve`", "before removing", "cite them"):
        assert step in steps


def test_a_read_only_session_above_its_projects_is_not_sent_to_write_either(project):
    above = project.parent
    config = Path.home() / ".config" / "shiftnote" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"[global]\nfolders = [{json.dumps(str(above))}]\n", encoding="utf-8")

    def opened(**payload) -> str:
        payload = {"cwd": str(above), "session_id": SID, **payload}
        return handle("claude-code", "session-start", payload, scope="global")["hookSpecificOutput"][
            "additionalContext"
        ]

    one = opened(permission_mode="plan")
    assert "a folder above the project" in one
    assert write_steps(one) == []
    assert "shiftnote records the work" not in one
    assert "shiftnote records the work you do there" in opened()

    shutil.copytree(project, above / "second")
    before = tree(above)
    several = opened(permission_mode="plan")
    assert "holds several projects" in several and "read-only" in several
    assert write_steps(several) == []
    assert tree(above) == before
    assert "run `shiftnote brief` there" in opened()


def test_the_read_only_protocol_says_when_it_ends(project):
    """Approving a plan makes the same session writable without a new brief. Its handoff must still happen."""
    text = claude_start(project, permission_mode="plan")
    assert "by approving a plan, these limits end too: follow AGENTS.md" in text
    handle("claude-code", "post-tool-use", {"cwd": str(project), "session_id": SID, "permission_mode": "default"})
    write(project, "src.txt", "after the plan\n")
    commit_all(project, "work")
    out = handle("claude-code", "stop", {"cwd": str(project), "session_id": SID, "permission_mode": "default"})
    assert out["decision"] == "block" and "HANDOFF.md" in out["reason"]


def test_full_and_condensed_read_only_briefs_have_the_same_protocol(project):
    texts = []
    for length in (2_000, 30_000):
        write(project, "HANDOFF.md", record(length))
        texts.append(claude_start(project, permission_mode="plan"))
    assert [is_condensed(t) for t in texts] == [False, True]
    assert texts[0].split("\n## Protocol\n")[1] == texts[1].split("\n## Protocol\n")[1]


def test_an_unreadable_approval_is_only_reported_when_read_only(troubled):
    write(troubled, ".shiftnote/approved.json", "not json")
    text = claude_start(troubled, permission_mode="plan")
    assert "approved.json is unreadable" in text
    assert write_steps(text) == []
    assert "re-approve with `shiftnote approve`" in claude_start(troubled)


# --- goals and evidence in a condensed brief ---------------------------------------------------


def goals_in_condensed(root: Path, goals: str) -> str:
    write(root, "GOALS.md", goals)
    write(root, "HANDOFF.md", f"# 交接记录\n\n## 下一步\n\n- {'很长的下一步。' * 1_800}\n")
    text = claude_start(root)
    assert is_condensed(text)
    return "## Goals" + text.split("\n## Goals")[1].split("\n## Latest progress")[0]


def test_goals_written_as_headings_are_kept(project):
    shown = goals_in_condensed(project, "# 目标\n## 不上传任何用户数据\n## 仅支持离线运行\n")
    assert "## 不上传任何用户数据" in shown
    assert "## 仅支持离线运行" in shown
    assert "nothing written" not in shown


def test_a_heading_without_text_is_kept_next_to_one_with_text(project):
    shown = goals_in_condensed(project, "# 目标\n## 不上传任何用户数据\n## 仅支持离线运行\n断网时也能打开。\n")
    assert "## 不上传任何用户数据" in shown
    assert "## 仅支持离线运行\n断网时也能打开。" in shown


def test_goals_that_do_not_fit_are_counted(project):
    shown = goals_in_condensed(project, "# 目标\n" + "".join(f"## 要求 {i}：{'必须做到' * 20}\n" for i in range(300)))
    assert "## 要求 0：" in shown
    assert re.match(r"## Goals \(GOALS\.md\) \(\d+ of 301 shown\)\n", shown)


@pytest.mark.parametrize("goals", ["", "\n \n", "<!-- 只有注释 -->\n", "<!-- # 标题\n## 也在注释里 -->\n"])
def test_goals_that_are_empty_or_only_comments_count_as_empty(project, goals):
    assert "(nothing written in GOALS.md yet)" in goals_in_condensed(project, goals)


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_the_unfilled_goals_template_counts_as_empty(project, lang):
    assert "(nothing written in GOALS.md yet)" in goals_in_condensed(project, GOALS_TEMPLATE[lang])


def test_a_goal_keeps_the_heading_it_is_under(project):
    """Without "明确不做什么" above it, this one would read as something to build."""
    goals = GOALS_TEMPLATE["zh"].replace("## 明确不做什么\n", "## 明确不做什么\n\n### 上传用户数据\n")
    assert "## 明确不做什么\n### 上传用户数据" in goals_in_condensed(project, goals)


def test_where_evidence_lives_is_shown(project):
    cur = current_session(project, Identity("codex", "seed", "gpt-6"))
    _, saved = run_and_record(project, cur, CMD_TRUE, cwd=project)
    tool = {"tool_name": "Bash", "tool_input": {"command": "make secret-bench"}, "tool_response": "RAW-OUTPUT"}
    handle("codex", "post-tool-use", {"cwd": str(project), "session_id": "seed", **tool, "tool_use_id": "t"})
    local = local_commands(project)[-1]["id"]
    assert local != saved["id"]
    more = " ".join(f"[ev-{i:06x}]" for i in range(3))
    long = "很长的经过。" * 1_000
    write(
        project,
        "HANDOFF.md",
        f"# 交接记录\n\n## 踩坑\n\n- 甲：{long}[{saved['id']}] [{local}] [ev-abc123]\n"
        f"- 乙：{long}[{local}] {more} [{saved['id']}]\n",
    )
    text = claude_start(project, permission_mode="plan")
    assert is_condensed(text)
    first, second = (ln for ln in text.splitlines() if ln.startswith("  [") and "ev-" in ln)
    assert re.search(rf"{saved['id']}: exit 0(?!, local)", first)
    assert re.search(rf"{local}: exit (?:0|\?), local only", first)
    assert "ev-abc123: MISSING" in first
    assert len(re.findall(r"ev-[0-9a-f]{6}", second)) == 4
    assert "+1 more evidence ID(s)" in second
    assert "RAW-OUTPUT" not in text


# --- the pieces ------------------------------------------------------------------------------


def test_size_counts_like_javascript():
    assert size("abc") == 3
    assert size("交接") == 2
    assert size("🙂") == 2


@pytest.mark.parametrize("text", ["word " * 100, "中文内容，没有空格。" * 40, "👩‍👩‍👧‍👦" * 40, "e\u0301" * 200])
def test_shorten_fits_marks_and_keeps_characters_whole(text):
    for width in range(len(MARK) + 1, 120):
        cut = shorten(text, width)
        assert size(cut) <= width
        assert cut.endswith(MARK)
        kept = cut.removesuffix(MARK)
        assert text.startswith(kept)
        rest = text[len(kept) :].lstrip()
        assert not unicodedata.combining(rest[0])
        assert rest[0] not in "\u200d\ufe0f"
        assert not kept.endswith("\u200d")
    assert shorten(text, size(text)) == text


def test_shorten_prefers_the_end_of_a_sentence():
    assert shorten("第一句话说完了。第二句话很长很长很长很长很长很长", 22) == "第一句话说完了。" + MARK


def test_share_gives_what_is_not_needed_to_the_others():
    assert share([10, 1_000, 1_000], [1, 1, 1], 310) == [10, 150, 150]
    assert share([1_000, 1_000], [1, 3], 400) == [100, 300]
    assert share([5, 5], [1, 1], 100) == [5, 5]
    assert share([5, 0], [1, 1], 0) == [0, 0]


def test_a_head_longer_than_the_target_is_cut_last():
    text = condense("HEAD " * 100, [Section("## A", [Item("- a" * 500)], 1)], "foot", target=300)
    assert text.startswith("HEAD HEAD")
    assert size(text) <= 300
