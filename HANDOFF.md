# 交接记录

<!-- agent 边做边写；每条是哪个 agent、哪个模型加的，由 shiftnote 自动记录。
记代码和 git 看不出来的东西。注明 commit 和证据 ID，例如 [ev-1a2b3c]
（来自 `shiftnote run -- <命令>`，或由 hook 自动记录）。
不要写"已完成""测试通过"：检查结果由 shiftnote 自己记录。 -->

## 当前卡点

- 仓库目前是私有的。公开前还差对照实验的数据（见下一步）。

## 下一步

- 第二轮真实试用，验证这次的修复：Codex 的退出码（对照 `.shiftnote/local/payloads/codex-post-tool-use.json` 里的真实格式）、两个 agent 同时工作时的记功劳、Claude Code 新会话开工时是否把会话写进 `SHIFTNOTE_SESSION`。
- Claude Code 新会话还没试：开工时是否写入 `SHIFTNOTE_SESSION`、`shiftnote run` 的证据是否归到这个新会话。
- M2 对照实验：方案见 docs/experiment.zh-CN.md。先跑试点（8 个 agent 会话），再跑正式实验（96 个）。开跑前要作者确认两件事：额度，以及能否在实验临时仓库里给 `codex exec` 加 `--dangerously-bypass-hook-trust`。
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

- 2026-12-10 第一轮试用的改动按来源分开提交：Codex 的 `review --agent`（a59415a）、Antigravity 的 README 说明（09ce2cb）、Claude Code 的修复（f347f59），最后单独提交记录（52d1e10）。用户同意这样分。
- 2026-12-10 提交信息里不写是哪个 agent 做的，归属看 `.shiftnote/sessions/`。agent 决定。理由：用户规定 git 里不出现 AI 署名。
- 2026-12-10 PostToolUse 在 agent 改文件时也触发（Claude Code 的 Edit/Write、Codex 的 apply_patch、Antigravity 的 edit_file/write_file），这样交接条目当场就记到改它的会话名下（f7a0f39）。agent 决定。理由：只在跑命令或收工时才检查的话，另一个 agent 的 hook 可能先看到这处改动，把功劳记走。
- 用户要求给 `shiftnote review` 加 `--model` 并按完整模型名筛选。Codex 采用区分大小写的匹配，命中会话里的任意一个模型即保留该会话。和 `--agent`、`--since` 一起筛选后再取 `--last`。
- 2026-12-10 推到 GitHub，先建成私有仓库 RealFoye/shiftnote（91b4f18）。agent 建议，用户同意。理由：先有一份备份，也方便云端 agent 接手。公开要等三件事：开源前的改造、个人痕迹的清理、对照实验的数据。
- 2026-12-10 hook 改为共享安装：配置里不写本机路径，提交进仓库；运行时先在 PATH 里找 `shiftnote`，找不到再去项目的 `.venv` 里找，两处都没有就什么都不做（退出码 0）。本仓库自己也换成了共享安装。agent 按用户"按你的推荐来做"的授权决定。理由：别人克隆后不用再手动装 hook，没装 shiftnote 的人也不会看到报错。
- 2026-12-10 装共享版时，自动从 `.claude/settings.local.json` 里删掉旧的 `--local` shiftnote hook，只删这几条，其他设置不动。agent 决定。理由：两份配置里都有的话，每个事件会跑两次。
- 2026-12-10 新增 `shiftnote doctor`：检查设置，并根据本机存下的 hook 原始数据，判断每家 agent 的 hook 有没有真正触发过；Codex 的 hook 改过之后还没触发，它会提醒去 `/hooks` 重新确认。agent 决定。理由：第二轮开工时，Codex 因为 hook 改过就默默跳过了，光看配置文件发现不了。
- 2026-12-10 个人痕迹保留不改。agent 按授权决定。理由：claude.ai 会话 ID 只有作者登录后才打得开，又记录了想法的来源；两条引用临时脚本的证据中，ev-ed5fcb 已由回归测试 `test_snapshot_sees_same_second_same_size_edits` 覆盖，ev-e32d51 读的是作者自己的 agent 日志，换谁也没法重跑。

## 否决的方案

- 通用记忆数据库、向量检索。agent 调研后建议放弃，用户同意。理由：已有大项目，再做没有位置。
- 先做评测（方向 B）、做成 Spec Kit 扩展（方向 C）。用户选了方向 A。
- 把原始命令日志和对话记录提交进 git。agent 否决。理由：噪声大，可能泄露密钥。
- 用 git notes 存检查结果。agent 否决。理由：notes 默认不随 clone/fetch 走，云端 agent 拿不到。
- 给 Antigravity 接编辑拦截（PreToolUse）。agent 暂缓。理由：文档没说清"放行"该返回什么，返回错了可能改变用户的权限提示。
- 单独适配 Gemini CLI。agent 否决。理由：官方说明 2026-06-18 起已被 Antigravity CLI 取代。
- 现在就公开仓库。agent 建议暂缓，用户同意。理由：现在的 hook 是本机专用配置，别人克隆下来用不了；README 里"比普通交接文档好"这个说法还没有数据支撑。

## 踩坑

- 签字记录（approved.json）被算成"工作改动"，导致存档后一提交就被判为"有未存档的工作"。已改成和 status.json 一样不计入。本仓库启用 shiftnote 之前发现的，没有证据 ID，回归测试见 tests/test_brief.py。
- 提交前检查只读暂存区里的签字记录，签了字但没暂存时会漏判。已改成退回读磁盘上的。同样早于启用 shiftnote，回归测试见 tests/test_cli.py。
- 交接模板的注释里有示例证据 ID，曾被当成真引用，报"证据不存在"。已改成解析引用时跳过注释。回归测试见 tests/test_evidence.py。
- 工作区快照复制 git 索引时没保留时间戳，git 因此信任了过期的文件状态，同一秒内、大小不变的改动会被漏记。Codex 开工时报的 `test_on_change_policy_blocks_uncommitted_work` 偶发失败就是它。复现：原做法 6 次漏 6 次，保留时间戳后 0 次 [ev-ed5fcb]。已修，回归测试 [ev-c6357c]。
- 只有一个"当前会话"标记：Claude Code 和 Antigravity 同时在仓库里工作时互相抢，会话被拆成多段，Antigravity 写的交接条目没记到它名下。已改成每个会话各自一份状态，谁的 hook 先看到改动就记给谁；会话开始前的改动不记给任何人。回归测试 [ev-c6357c]。
- Codex 的退出码按文档猜成 `Exit code: N` 文本，实际是嵌在输出 JSON 里的 `"exit_code"` 字段，试用中 13 条命令有 12 条记成"未知"。已按实际格式解析，回归测试 [ev-c6357c]。
- 引号里的 `|` 被当成管道拆开，`rg 'a|b'` 这类只读命令被误记成了证据候选。已改用 shlex 分词。
- Codex 照 AGENTS.md 手动传了 `--model gpt-6`，盖过了 hook 给的准确名称 `gpt-6.2-sol`。已改成 hook 报的模型优先，简报也会告诉 agent 它已经被 hook 记录，不用再传 `--agent`/`--model`。
- Antigravity 在沙箱里失败（退出码 128）的 `git add` 和 `git commit` 被记成了 exit 0 [ev-2492ff] [ev-70bf1f]。原因是按文档读的 `error` 字段只在工具调用本身出错时才有内容，命令返回非零时它是空的。真实数据里有一个文档没写的 `result` 字段，内容是 "Command exited with code N." 加命令输出。已改成读它，读不到时记"未知"，不再当成 0。Antigravity 自己在交接记录里报了这个问题。
- Codex 0.175.0 的 hook 数据里只有命令输出的纯文本，没有退出码，第二轮记下的命令全是"未知" [ev-0599aa]。第一轮看到的 `exit_code` 来自给模型看的那层包装，不在 hook 数据里。已改成用 hook 给的 `tool_use_id` 去 Codex 的会话日志（rollout）里查 `item_completed` 事件。这个格式是 Codex 内部的，查不到就记"未知"。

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
- 2026-12-10 Claude Code 的收工提醒在真实会话里生效了：本会话提交 f7a0f39 后没更新交接记录，结束前被 Stop hook 拦下，要求补写。这份补写就是被拦之后写的。
- 按用户要求试跑 `.venv/bin/python -m pytest -q tests/没有这个文件.py`。pytest 报文件不存在，未运行测试，退出码为 4 [ev-8bd1f4]。
- `review --model` 的 CLI 用例覆盖同一会话记录多个模型、旧记录缺少模型字段、无匹配，以及与 `--agent`、`--since`、`--last` 组合使用。全量检查见 [ev-88a214]。
- 在 README.md 和 README.zh-CN.md 的 `shiftnote review` 命令表与筛选示例里补充了 `--model` 用法（单独使用及与 `--agent`、`--since` 组合，说明区分大小写的完整模型名匹配及先于 `--last` 生效），提交为 78651b5。
- 2026-12-10 Antigravity 的收工提醒在真实会话里生效了：本会话提交 78651b5 后按要求先未更新交接记录，结束前被 Stop hook 拦下要求补写，本条与上一条均在被拦后补写。同时观察到沙箱内返回退出码 128 的 `git add` 与 `git commit` 在收工提醒的命令列表里仍被记为 `exit 0`，可对照 `.shiftnote/local/payloads/` 核对 Antigravity PostToolUse 的退出状态字段。
- 第二轮真实试用（2026-12-10）：Codex（gpt-6.2-sol）加了 `review --model`（72358ea），Antigravity（gemini-4-neon-high）补了 README（78651b5）。归属全部正确：模型名没再被自报覆盖，提交和交接条目都记到了各自名下。Antigravity 提交后没写交接，被 Stop hook 拦下补写，`decision: continue` 在真实环境里生效。
- 用两家第二轮的真实日志验证新的退出码读取：Codex 会话日志里 33 条命令全部查对（含 1 和 4），Antigravity 的 128 和 0 都读对 [ev-e32d51]。
- 别人克隆项目后，hook 是否需要每次提醒才生效（回答作者的提问，2026-12-10）：不需要，一次性设置之后会自动加载。
  - Claude Code：项目里的 `.claude/settings.json`，在信任这个文件夹之后自动加载。
  - Codex：项目要受信任，hook 还要在 `/hooks` 里逐个确认；hook 内容一改就要重新确认。第二轮开工时就碰到了：hook 没有运行，直到作者重新确认。
  - Antigravity：在这两轮试用里，`.agents/hooks.json` 打开就生效，没有确认这一步。
  - 前提是：配置要用共享安装（不写本机路径），而且每个人都装好了 shiftnote。
- Codex 从 0.172 升到 0.175 后，hook 数据的格式变了：PostToolUse 的 `tool_response` 从带包装的输出，变成了纯文本。今后 Codex 升级时，要对照 `.shiftnote/local/payloads/` 里保存的原始数据重新核对一遍。

## 目标修改提议
