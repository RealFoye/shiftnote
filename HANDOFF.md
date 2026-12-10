# 交接记录

<!-- agent 边做边写；每条是哪个 agent、哪个模型加的，由 shiftnote 自动记录。
记代码和 git 看不出来的东西。注明 commit 和证据 ID，例如 [ev-1a2b3c]
（来自 `shiftnote run -- <命令>`，或由 hook 自动记录）。
不要写"已完成""测试通过"：检查结果由 shiftnote 自己记录。 -->

## 当前卡点

- 还没推到 GitHub（RealFoye/shiftnote），等作者决定。

## 下一步

- 第二轮真实试用，验证这次的修复：Codex 的退出码（对照 `.shiftnote/local/payloads/codex-post-tool-use.json` 里的真实格式）、两个 agent 同时工作时的记功劳、Claude Code 新会话开工时是否把会话写进 `SHIFTNOTE_SESSION`。
- 用本仓库自己吃自己的狗粮：作者用哪个 agent 开发，就给它装上 hook（`shiftnote install claude-code --local` 等）。
- M2 对照实验：对照组是"普通 HANDOFF.md 加一句先跑测试"，实验组是 shiftnote；跑 10–20 条跨 agent 的交接链。指标：说法失实率、无证据说法的比例、B 误信的次数、重复踩坑的次数、完成率和花费。结果不管好坏都写进 README。
- 发布：推到 GitHub（RealFoye/shiftnote），再发 PyPI。

## 决策

- 2026-12-09 走"协议 + 轻量检查器"方向，不做通用记忆服务，也不先做评测或 Spec Kit 扩展。用户拍板。理由：记忆服务已有 ai-memory、agentmemory、Beads 等大项目；"接手先验证"和"谁做的"这块没人做好。
- 2026-12-09 项目名定为 shiftnote（交班记录）。用户拍板。
- 2026-12-10 重心改为：对话里的产物和否决要留下、全自动、尝试要有证据、记清哪个 agent 哪个模型做了什么。目标锁定降为可选，默认关闭。用户拍板。
- 2026-12-10 证据由工具生成：hook 自动记录 shell 命令（只存本机），HANDOFF.md 引用到的才在存档时转成正式证据进 git；也可以用 `shiftnote run` 直接记录。agent 决定。理由：原始命令日志量大，还可能带密钥；只留被引用的那部分。
- 2026-12-10 条目归属由工具判断：比较会话开始和存档时的 HANDOFF.md，新增条目记到这个会话名下。agent 决定。理由：靠 agent 自己署名不可靠。
- 2026-12-10 收工提醒：有新提交但交接记录没更新时提醒；或者连续 10 轮对话没更新时提醒，这样纯讨论的会话也不会丢掉用户拍板的事。每次只拦一次，不会死循环。agent 决定。
- 2026-12-10 Claude Code 的模型名：SessionStart 偶尔会带，其他时候从会话记录（transcript）里读最近一条 model。agent 决定。理由：官方文档说只有 SessionStart 可能带 model，也没有 `$CLAUDE_MODEL` 环境变量。
- 2026-12-10 提交作者仍是作者本人，"哪个 agent 做的"记在 `.shiftnote/sessions/` 里。用户的规则：git 里只能出现作者自己。
- 用户要求给 `shiftnote review` 加 `--agent` 并补测试。Codex 采用记录中的 agent 名称精确匹配，以兼容手动登记的名称。日期和 agent 筛选先于 `--last`，让数量限制针对符合条件的会话。

## 否决的方案

- 通用记忆数据库、向量检索。agent 调研后建议放弃，用户同意。理由：已有大项目，再做没有位置。
- 先做评测（方向 B）、做成 Spec Kit 扩展（方向 C）。用户选了方向 A。
- 把原始命令日志和对话记录提交进 git。agent 否决。理由：噪声大，可能泄露密钥。
- 用 git notes 存检查结果。agent 否决。理由：notes 默认不随 clone/fetch 走，云端 agent 拿不到。
- 给 Antigravity 接编辑拦截（PreToolUse）。agent 暂缓。理由：文档没说清"放行"该返回什么，返回错了可能改变用户的权限提示。
- 单独适配 Gemini CLI。agent 否决。理由：官方说明 2026-06-18 起已被 Antigravity CLI 取代。

## 踩坑

- 签字记录（approved.json）被算成"工作改动"，导致存档后一提交就被判为"有未存档的工作"。已改成和 status.json 一样不计入。本仓库启用 shiftnote 之前发现的，没有证据 ID，回归测试见 tests/test_brief.py。
- 提交前检查只读暂存区里的签字记录，签了字但没暂存时会漏判。已改成退回读磁盘上的。同样早于启用 shiftnote，回归测试见 tests/test_cli.py。
- 交接模板的注释里有示例证据 ID，曾被当成真引用，报"证据不存在"。已改成解析引用时跳过注释。回归测试见 tests/test_evidence.py。
- 工作区快照复制 git 索引时没保留时间戳，git 因此信任了过期的文件状态，同一秒内、大小不变的改动会被漏记。Codex 开工时报的 `test_on_change_policy_blocks_uncommitted_work` 偶发失败就是它。复现：原做法 6 次漏 6 次，保留时间戳后 0 次 [ev-ed5fcb]。已修，回归测试 [ev-c6357c]。
- 只有一个"当前会话"标记：Claude Code 和 Antigravity 同时在仓库里工作时互相抢，会话被拆成多段，Antigravity 写的交接条目没记到它名下。已改成每个会话各自一份状态，谁的 hook 先看到改动就记给谁；会话开始前的改动不记给任何人。回归测试 [ev-c6357c]。
- Codex 的退出码按文档猜成 `Exit code: N` 文本，实际是嵌在输出 JSON 里的 `"exit_code"` 字段，试用中 13 条命令有 12 条记成"未知"。已按实际格式解析，回归测试 [ev-c6357c]。
- 引号里的 `|` 被当成管道拆开，`rg 'a|b'` 这类只读命令被误记成了证据候选。已改用 shlex 分词。
- Codex 照 AGENTS.md 手动传了 `--model gpt-6`，盖过了 hook 给的准确名称 `gpt-6.2-sol`。已改成 hook 报的模型优先，简报也会告诉 agent 它已经被 hook 记录，不用再传 `--agent`/`--model`。

## 发现与产物

- 三家 hook 的官方文档（2026-12-10 核对）：Claude Code https://code.claude.com/docs/en/hooks ；Codex https://developers.openai.com/codex/hooks ；Antigravity https://antigravity.google/docs/hooks 。字段对照表在 docs/design.zh-CN.md 的"v0.2 修订"。
- 同类项目调研在 docs/landscape.zh-CN.md。
- 项目想法来自 claude.ai 上的会话 session_01AVfETikXXN9PbMoGRNvQjd。
- 端到端演示 examples/demo.sh（模拟 Claude Code 交接给 Codex，人再 review）能跑通 [ev-dd7976]。
- `review --agent` 的 CLI 回归测试覆盖同一 agent 的不同模型、自定义名称精确匹配、无匹配，以及和 `--last`、`--since` 组合使用。全量验证命令见 [ev-7bedd1]。
- 开工简报曾报告既有的 `test_on_change_policy_blocks_uncommitted_work` 失败，定向重跑 [ev-ee3cc9] 和加入筛选功能后的全量验证 [ev-7bedd1] 均未复现。
- 在 README.md 和 README.zh-CN.md 的命令说明下方补充了 `shiftnote review --agent` 的用法示例（精确匹配、自定义 agent 名称及与 `--last` / `--since` 的组合顺序）。更新后全量验证命令见 [ev-4588f0]。

- 2026-12-10 第一次真实试用：Codex（gpt-6.2-sol）给 `review` 加了 `--agent`；Antigravity（gemini-4-neon-high）补了 README。两者都拿到了开工简报，用 `shiftnote run` 记了证据，写了交接记录。Antigravity 和 Claude Code 的真实 hook 数据与官方文档一致；Claude Code 的 PostToolUse 不带模型名，和文档说的一样。
- 上面"在 README.md 和 README.zh-CN.md 的命令说明下方补充了……"那条是 antigravity（gemini-4-neon-high）写的，因为并发 bug 没记到它名下。
- 每家 hook 最近一次的原始数据保存在本机 `.shiftnote/local/payloads/`（不进 git），用来对照真实格式。

## 目标修改提议
