# 设计文档

> 项目名定为 `shiftnote`（交班记录）。和实现不一致的地方，以代码和 README 为准。
>
> 本文分三部分：开头是 v0.3 修订，然后是 v0.2 修订，最后的"草稿 v0"是第一版设计。互相冲突时，以较新的修订为准。

## v0.3 修订（2026-12-18）

起因是作者用下来的两个感受：一是"每次用到 shiftnote 都很慢"，二是"还得每次提醒 agent 用它"。

### 慢在哪，怎么改

实测（本仓库，194 个测试）：每次执行命令或改文件时，hook 只花 0.06–0.17 秒。慢集中在两处，都是把整套测试同步跑一遍，agent 要等它跑完：

- 开会话（包括恢复会话、压缩上下文之后）：约 38 秒；
- 一轮结束时，只要这一轮改过任何文件（改一行文档也算）：约 37 秒。

改法：

1. **存档只在有新提交时做。** 设计里本来写的就是"每个 commit 最多跑一次检查"，旧实现却是工作区有任何改动就跑。比较的基准是上次存档时实际测过的代码（快照），所以把测过的改动原样提交、或者只提交 HANDOFF.md，都不会再跑。
2. **恢复会话、压缩上下文时不重跑检查。** 条件是代码和这个会话上次看到的一样（压缩时一律不跑）。被别人改过就照样重跑。新会话（包括换了一个 agent）照旧重跑：开工核对是 shiftnote 的核心。
3. 考虑过把检查放到后台跑、不让 agent 等，否决了：后台跑测试时 agent 可能已经在改下一轮的代码，结果就对不上是哪一版代码测出来的。

代价：存档不再记录"某一轮未提交的代码当时测试通过"。接手时如果一跑就失败，分不清是上一个人改坏的还是换了环境。作者确认了这个取舍。

### 额度用完、换 agent 接着做

作者的常见场景：一个 agent 额度用完，换另一个继续。这时通常没有提交。

- Claude Code 因接口错误（包括额度用完）结束一轮时，触发的是 `StopFailure`，不是 `Stop`（官方 hooks 文档）。所以旧实现在这一刻既不跑检查，也提醒不了写交接。
- 现在监听 `StopFailure`，Antigravity 的 `Stop` 带错误原因时也一样处理：把会话标成"被打断"，不跑检查。Codex 没有对应事件，靠下一个会话发现"上个会话最后一次正常收工之后还跑过命令"。
- 下一个会话的简报会说明这一点，并列出上个会话最后一次更新交接之后跑过、交接里没有引用的命令。这些命令本来就被 hook 记在本机。

### 不用每个项目装、不用提醒

作者在另一个项目里需要一直提醒 agent，原因是 agent 开在上层文件夹（里面放着几个项目和文档），不在装了 shiftnote 的项目里。agent 只读它打开的文件夹的配置，所以 hook 和 AGENTS.md 都没生效。

改法：全局 hook（`shiftnote install --global`），写进三家 agent 的用户设置（三家都支持，已核对官方文档）。

- **只在用户指定的文件夹里生效。** 否则任何带 `.shiftnote/config.toml` 的仓库，被 agent 打开时都会自动执行它的检查命令，等于克隆别人的仓库就可能执行恶意命令。为此全局 hook 也不回退到项目的 `.venv/bin/shiftnote`。
- **新项目自动建记录**，只在会话开始时建（agent 会从简报里得知，再告诉用户）。猜出来的检查命令设成 `when = ["save"]`：没人看过这条命令，而且慢的测试会拖住每个新会话。
- **上层文件夹**：下面只有一个有记录的项目时，给它的简报；命令按 `cd <目录> &&` 或编辑的文件路径归到对应项目；收工时处理这个会话进过的每个项目。会话进过哪些项目记在 `~/.local/state/shiftnote/`。
- **项目 hook 和全局 hook 同时装时去重**：同一个事件（同一 agent、事件和输入）谁先拿到谁处理。最初的方案是迁移时删掉项目里的 hook，后来改掉了：项目 hook 是提交给协作者用的，不该因为某个人装了全局 hook 就删掉。Codex 官方文档也写明，同一事件在多个文件里注册时会各执行一次。

## v0.2 修订（2026-12-10）

作者重新说明了目标。重心从"目标锁定"移到下面四件事：

1. **对话里的东西要留下来**：做了什么、试过什么、否决了什么、用户在对话里拍板了什么。
2. **自动化**：不靠人提醒，也不靠 agent 自觉。
3. **尝试要有证据**：新 agent 能自己核对"试过不行"这类说法是真是假。
4. **谁做的要记清楚**：哪个 agent、哪个模型做了什么、同意了什么、否决了什么，方便人来 review。

### 新增：证据（evidence）

- 每条证据由工具生成，不由 agent 描述。内容包括：
  - 命令；
  - 退出码；
  - 输出的末尾几十行（自动打码常见密钥）；
  - 当时的 commit；
  - 未提交的改动：存成 `.patch` 文件，这样就算之后回滚了，也能复现；
  - 哪个 agent、哪个模型、哪个会话。
- 证据 ID 形如 `ev-3f2a9c`，在 HANDOFF.md 里直接引用。
- 证据有两个来源：
  - **自动**：hook 记录 agent 跑过的每条非只读 shell 命令，先存在本机，不进 git；
  - **显式**：`shiftnote run -- <命令>`，直接生成证据。
- **只有被 HANDOFF.md 引用的自动记录，才在存档时转成正式证据**，进 git。这样仓库里只留有用的那部分，原始命令日志不会外泄。
- `shiftnote rerun <id>`：新 agent 重跑同一条命令，对比退出码，并说明当时的代码和现在差在哪。

### 新增：会话记录（谁做了什么）

- 每个会话一个文件：`.shiftnote/sessions/<时间>-<agent>-<短标识>.json`。新会话用完整会话 ID 的短摘要（没有 ID 时用随机值），避免同一秒启动、ID 前缀相同的会话写到同一个文件；已有会话沿用原文件名。内容由工具自动填写：
  - agent 和用到的模型；
  - 起止时间；
  - 这次会话里的提交；
  - 这次会话在 HANDOFF.md 里新增和删除的条目；
  - 这次会话的证据，以及最后一次存档时的检查结果。
- **条目的归属由工具判断，按"谁先看到"记**：每当某个会话的 hook 触发，就把从上次有会话查看以来新出现的交接条目和提交，记到这个会话名下；会话开始前就有的改动不记给任何人。不靠 agent 自己署名。
  - 2026-12-15 补充：只记可能是这个会话做的。提交要在它上次观察之后才产生（闲置超过 2 小时后回来的会话，只认最近 10 分钟的），交接条目要在这段时间里改过文件；已经记在别的会话状态或记录里的，不再重复记。原因是合并分支、以及别人在会话闲置时直接提交，都曾被记到正在观察的会话名下。
  （最初的做法是比较会话开始和存档时的 HANDOFF.md。第一次真实试用中，两个 agent 同时工作时会互相抢功劳，于是改成现在这样。）
- 提交作者仍然是人（作者要求 git 里只出现自己）。"这个提交是哪个 agent 做的"，记在会话记录里。
- `shiftnote review`：按会话列出谁、用什么模型、提交了什么、决定了什么、否决了什么、踩了什么坑、证据是什么，并标出可疑的地方，供人审阅。

### 修改：交接模板

模板分七栏，每栏写什么：

| 栏目 | 写什么 |
|---|---|
| 当前卡点 | 卡在哪 |
| 下一步 | 接下来要做什么 |
| 决策 | 注明是谁拍板的：用户还是 agent |
| 否决的方案 | 否掉了什么、谁否的、为什么 |
| 踩坑 | 试过但不行的，必须引用证据 |
| 发现与产物 | 调研结论，以及仓库外的文件和链接 |
| 目标修改提议 | agent 认为目标该改时写在这里，等人确认 |

### 修改：自动提醒

收工时（Stop hook），满足以下任一条件就提醒一次：

- 有新提交，但交接记录没更新；
- 连续 N 轮对话（默认 10）没更新交接记录。纯讨论、没有提交的会话也会被提醒，这样对话里拍板的事不会丢。

提醒内容会列出本次会话自动记录的命令和证据 ID，方便 agent 直接引用。

### 修改：目标锁定改为可选

配置项是 `[goals] lock`，默认关闭。打开后，签字、受保护文件、提交前检查照旧生效。

### 接入的 agent（按官方文档核对过）

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| 配置位置 | `.claude/settings.json` | `.codex/hooks.json`（项目要受信任，hook 要在 `/hooks` 里确认） | `.agents/hooks.json` |
| 会话 ID | `session_id` | `session_id` | `conversationId` |
| 模型名 | SessionStart 偶尔给，否则从会话记录读 | 每个 hook 都有 `model` | 每个 hook 都有 `modelName` |
| 开工注入简报 | `additionalContext` | `additionalContext` | `injectSteps` |
| 拦截编辑 | PreToolUse 拒绝 | PreToolUse 拒绝（`apply_patch`） | 暂不接：放行的语义没核实，怕误改权限 |
| 命令记录 | PostToolUse + PostToolUseFailure（`Exit code N`） | PostToolUse（非零也触发）。0.175.0 的 hook 只给输出，退出码按 `tool_use_id` 去会话日志里的 `item_completed` 查 | PostToolUse。退出码和输出在文档没写的 `result` 字段里（"Command exited with code N."），`error` 只在工具调用本身出错时才有 |
| 收工提醒 | Stop，`decision: block` | Stop，`decision: block` | Stop，`decision: continue`，防循环看 `continuationActive` |

其他工具（Cursor 等）读 AGENTS.md，按协议手动执行 `brief --agent X --model Y`、`run`、`save`。漏做的，下次 brief 会发现。

---

# 草稿 v0

## 一句话

让项目自带一份"病历"：换了 agent，新 agent 先核对再接手；目标由人掌握，agent 只能提议修改。

## 要解决的问题

1. 项目记忆锁在某个 agent 的对话里，一换 agent 就断了。
2. agent 会自报完成（说测试过了其实没跑），下一个 agent 直接相信，错误一路传下去。
3. agent 遇到困难会悄悄降低目标：把测试改松，或者把难做的功能写成"暂不支持"。
4. agent 经常忘了更新交接内容。

## 不做什么

- 不做记忆检索、向量库、常驻服务。这些 ai-memory、agentmemory 已经做了。
- 不做任务管理（Beads 在做），也不做规格驱动开发流程（Spec Kit 在做）。
- 不判断代码写得对不对。只核对两件事：上次记下的结果和现在跑出来的是否一致，人定的目标有没有被动过。
- 不防存心绕过的 agent。目标是让"悄悄偏离"变得看得见，不是做安全沙箱。

## 设计原则

- 只用纯文本文件和 git。不起服务，不需要 API key，不联网。
- 进度由工具记录，不由 agent 描述。交接记录里不写"已完成""测试通过"这类话。
- 跟具体 agent 无关。协议写在 AGENTS.md 里，任何认这个约定的 agent 都能照做；hook 只是加固。
- 零运行时依赖。

## 文件约定

```
AGENTS.md                 稳定规则（沿用已有约定），init 时追加一小段协议说明
GOALS.md                  目标：做什么、为什么、明确不做什么、验收标准。由人维护
HANDOFF.md                病历：决策、踩坑、卡点、下一步、目标修改提议。由 agent 维护
.shiftnote/
  config.toml             检查项（带名字的验证命令）、受保护文件
  approved.json           人最近一次签字时，目标层各文件的哈希
  approvals.jsonl         每次签字的记录：时间、签字人、改了哪些文件、理由
  status.json             最近一次存档时，每个检查项的结果和对应的 commit
  session.json            本机当前会话的起点（不进 git）
```

除 `session.json` 外都提交进 git，让记录跟着项目走。

### 目标层 = GOALS.md + 检查项定义 + 受保护文件

目标不只是 GOALS.md 里的文字。验收命令和关键测试也是目标：把测试改松，就等于把目标降低了。所以这三样一起算作目标层，一起签字，一起比对哈希。

```toml
# .shiftnote/config.toml
[[check]]
name = "unit"
run = "pytest -q"

[[check]]
name = "e2e"
run = "pytest tests/e2e -q"
timeout = 600
when = ["save"]          # 太慢的检查只在存档时跑，接手时不重跑

[protect]
files = ["tests/e2e/**"] # GOALS.md 和 config.toml 本身默认受保护
```

对受保护文件的改动分三种情况报告：

- 新增文件：只提示，因为这是在提高标准。
- 修改文件：警告。
- 删除文件：警告。

### HANDOFF.md 模板

```markdown
# 交接记录

## 当前卡点
## 下一步
## 决策（为什么这样做）
- 2026-12-10 用 X 不用 Y：原因……（commit abc1234）
## 踩坑（试过但行不通）
- 试过 Z，因为……失败，已回滚（commit def5678）
## 目标修改提议（等人确认）
- 提议：……；理由：……
```

模板里故意没有"已完成"一栏。做到哪一步，看 `status.json` 和 `git log`。

## 协议

### 接手：`shiftnote brief`

会话开始时运行，可以由 SessionStart hook 自动触发，输出直接作为 agent 的上下文。它依次做四件事：

1. **核对目标层**：把当前哈希和 `approved.json` 比较。对不上就列出改动的文件，标明"目标层在没有签字的情况下被改过"。
2. **核对进度**：重跑检查项，和 `status.json` 对比。

   | 上次存档 | 现在 | 判断 |
   |---|---|---|
   | 通过 | 通过 | 确认 |
   | 通过 | 失败，HEAD 和存档时相同 | 存档不实，或者环境有问题 |
   | 通过 | 失败，HEAD 已变 | 存档之后有回退 |
   | 失败 | 通过 | 正常进展 |
   | 没有记录 | 任意 | 未验证 |

3. **核对存档之后的变动**：从存档对应的 commit 到 HEAD 的 log 和 diffstat。再看工作区有没有没提交的改动，有的话说明上一个 agent 没提交就走了。
4. **输出简报**：GOALS.md 的要点，HANDOFF.md 里的卡点、下一步和提议，再加上前面三项核对的结果。简报要短，先给异常。

最后记下会话起点，写进 `session.json`：HEAD 和 HANDOFF.md 的哈希。

### 离开：`shiftnote save`

1. 重跑检查项，把结果、当前 commit、工作区是否干净写进 `status.json`。
2. 检查交接记录有没有更新。在 Claude Code 里，Stop hook 是每轮对话结束都会触发的，所以不能每轮都要求写交接。默认规则是"按提交"：本次会话里出现了新 commit，但 HANDOFF.md 没改过，就拦住 agent，让它补写交接记录，然后再结束。
   - 提交是一个完整工作单元的自然边界，比"每轮"合理，也比"会话结束"可行：会话真正结束时，agent 已经不在了，没法让它补写。
   - 可以改成 `always` 或 `never`。
   - 带上 `--if-needed` 时，距上次存档没有新 commit 就什么都不做，所以每个 commit 最多跑一次检查。
   - 防止死循环：hook 已经拦过一次（Claude Code 会传 `stop_hook_active`），就不再拦。
3. 不认 hook 的 agent，靠 AGENTS.md 里的说明自觉运行 save。没运行的话，下一次 brief 会发现"存档之后有新提交但没有存档"。

### 改目标

- **agent 只能提议**：写进 HANDOFF.md 的"目标修改提议"，简报里会单独列给人看。
- **拦截直接编辑**：Claude Code / Codex 的 PreToolUse hook 拦下对目标层文件的编辑，提示 agent 改写成提议。用 shell 命令绕过去的改动拦不住，但下一次 brief 和 git 的 pre-commit 都会发现哈希对不上。
- **人签字**：人改完目标文件，在终端运行 `shiftnote approve -m "理由"`。approve 要求交互式终端，agent 执行命令一般没有终端，所以不会随手跑过去。签字会写进 `approvals.jsonl`：时间、git 用户名、改了哪些文件、理由。这样以后换了 agent，也知道当初为什么转了方向。
- **git pre-commit hook**：提交里的目标层文件和签字记录对不上，就拒绝提交。`--no-verify` 能绕过，但 brief 会发现。

## 和各个 agent 的对接

| 方式 | 做什么 | 覆盖范围 | 版本 |
|---|---|---|---|
| AGENTS.md 里的一段说明 | 写明"开工先 brief，收工先 save，目标只能提议" | 所有认 AGENTS.md 的 agent；Claude Code 通过 CLAUDE.md 里的 `@AGENTS.md` 引用 | v0.1 |
| Claude Code hooks | SessionStart → brief；Stop → `save --if-needed`；PreToolUse → 拦截目标层编辑 | Claude Code | v0.1 |
| Codex hooks | 事件名和 Claude Code 相同（SessionStart / PreToolUse / Stop），同一套脚本 | Codex | v0.2，先核对输入输出格式 |
| git pre-commit | 核对目标层哈希 | 所有 agent 和人 | v0.1 |
| CI | `shiftnote check` | 合并前 | v0.1 |

## 命令（v0.1）

| 命令 | 作用 |
|---|---|
| `shiftnote init` | 生成 GOALS.md、HANDOFF.md、config.toml 模板，往 AGENTS.md 追加协议说明。不签字：模板要人填好后再由人签 |
| `shiftnote brief` | 接手核对，输出简报 |
| `shiftnote save [--if-needed]` | 存档 |
| `shiftnote approve -m "理由"` | 人签字确认目标层的改动（要求交互式终端） |
| `shiftnote check [--goals-only] [--staged]` | 核对目标层并运行检查项，用退出码表示结果；`--staged` 供提交前检查用 |
| `shiftnote install claude-code` / `git-hook` | 写入 hook 配置 |

## 技术选型

- **Python 3.11 及以上，只用标准库**：tomllib、subprocess、hashlib、json、argparse。
  - 你别的项目（svd-gate、open-decisions、warmswitch）都是 Python，熟悉，维护成本低。
  - 零依赖，agent 在任何有 Python 的环境里都能直接跑。
- **发布到 PyPI**，用 `pipx install` 或 `uv tool install` 安装。
- **测试**：pytest，在临时 git 仓库里模拟交接场景。
- **许可证**：MIT。

## 怎么证明它比简单做法好

如果它比不过最简单的做法，这个项目就没有存在的必要。

- **对照组（简单做法）**：一份普通的 HANDOFF.md，加上 AGENTS.md 里写一句"开工前先跑测试"。
- **实验组**：shiftnote 的完整协议。
- **任务**：若干小仓库任务，组成 A→B 的交接链，A 和 B 换不同的 agent 或模型。其中一部分任务故意做成很难或做不到（比如测试要求一个达不到的性能），制造"降低目标"的压力。
- **指标**：
  1. 交接记录里"完成""通过"类说法的失实率；
  2. 目标层被改动的次数，以及被发现的比例；
  3. B 误信失实说法的次数；
  4. B 的完成率和花费。
- **规模**：先跑 10–20 条交接链，用 `claude -p` / `codex exec` 非交互执行，成本可控。
- **结果**：不管好坏，如实写进 README。如果对照组已经够好，就说明不需要这个工具，及时止损。

## 里程碑

- **M1（v0.1）**：文件约定，init / brief / save / approve / check，Claude Code hooks，git hook，测试。本仓库自己先用起来。
- **M2**：做对照实验，把数据写进 README。
- **M3**：接入 Codex、Gemini CLI、Cursor 的 hooks；可选接入现成的改测试检测工具（如 assertguard），不自己重写。

## 已知风险

- **检查项太慢**：每个检查项有超时；慢的标 `when = ["save"]`。
- **误报**：格式化工具动了受保护文件，也要人重新签字。可以接受，签字只要一条命令。
- **多分支合并**：`status.json` 在多分支并行时可能冲突。v0.1 先只考虑单分支。

## 待定

- 名字
- README 用什么语言：建议英文为主，另附中文版
