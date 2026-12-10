# 交接记录

<!-- agent 边做边写；每条是哪个 agent、哪个模型加的，由 shiftnote 自动记录。
记代码和 git 看不出来的东西。注明 commit 和证据 ID，例如 [ev-1a2b3c]
（来自 `shiftnote run -- <命令>`，或由 hook 自动记录）。
不要写"已完成""测试通过"：检查结果由 shiftnote 自己记录。 -->

## 当前卡点

- 还没推到 GitHub（RealFoye/shiftnote），等作者决定。

## 下一步

- 在真实的 Claude Code、Codex、Antigravity 里各跑一次完整交接。三家的 hook 只按官方文档用模拟输入测过，真实 payload 可能有出入，尤其是：Codex 的 PostToolUse 输出里怎么写退出码；Antigravity 的 Stop 字段。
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

## 发现与产物

- 三家 hook 的官方文档（2026-12-10 核对）：Claude Code https://code.claude.com/docs/en/hooks ；Codex https://developers.openai.com/codex/hooks ；Antigravity https://antigravity.google/docs/hooks 。字段对照表在 docs/design.zh-CN.md 的"v0.2 修订"。
- 同类项目调研在 docs/landscape.zh-CN.md。
- 项目想法来自 claude.ai 上的会话 session_01AVfETikXXN9PbMoGRNvQjd。
- 端到端演示 examples/demo.sh（模拟 Claude Code 交接给 Codex，人再 review）能跑通 [ev-dd7976]。

## 目标修改提议
