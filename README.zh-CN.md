# shiftnote

**给在 Claude Code、Codex、Antigravity 等 coding agent 之间来回交接的项目，配一份共享的交接记录。说法附上工具记录的证据，没有证据的踩坑会被标出来，每一条都写明是哪个 agent、哪个模型写的。**

[English](README.md) | 简体中文

非官方项目，与 Anthropic、OpenAI、Google 无关。

现在一个项目会在 Claude Code、Codex、Antigravity 之间，以及 Claude、GPT、Gemini 各系列模型之间来回交接。项目文件夹每个 agent 都能看，但对话里发生的事，彼此看不到：

- **试过什么**：新 agent 会把已经失败的尝试再做一遍。
- **决定了什么、否决了什么**：包括用户在对话里拍板的事，比如"不要 Redis""用 SQLite 就行"。
- **说法是不是真的**："试过 bcrypt，太慢"，真的吗？是在哪版代码上试的？
- **谁做了什么**：哪个 agent、哪个模型改了东西、同意了什么、否决了什么，人来 review 时说不清。

靠人每次提醒 agent "记得写交接"，坚持不下来。所以 shiftnote 通过各家 agent 的 hook 自动完成这些事。在电脑上装一次，你指定的文件夹里的所有项目就都生效了：不用每个项目单独装，也不用提醒 agent。

## 交给你的 agent 安装

打开 Claude Code、Codex、Antigravity 或其他 coding agent，把下面这段复制给它（单机原生和隔离环境如容器、虚拟机、远程工作区、Cage 都适用）：

```text
在这个环境里装好（或升级）shiftnote（https://github.com/RealFoye/shiftnote）。
先读那个仓库里的 docs/AGENT_START.md，按里面的步骤一步步做。
安装或修改任何东西之前，先按说明问我该问的问题，用 --dry-run 预览全局改动，并告诉我你的方案。
装完运行 `shiftnote doctor`（单助手环境运行 `shiftnote doctor --agent <agent>`），告诉我结果是不是 PASS，
再告诉我改了哪些文件、shiftnote 装在哪、第一件可以试的事是什么。
```

给 agent 看的安装说明在 [docs/AGENT_START.md](docs/AGENT_START.md)（英文）。想自己动手装，看下面的[快速开始](#快速开始)。

## 怎么做的

| | 内容 | 位置 | 谁来写 |
|---|---|---|---|
| **交接记录** | 决策（以及谁拍板的）、否决的方案、踩坑、发现与产物、卡点、下一步 | `HANDOFF.md` | agent，由 hook 提醒 |
| **证据** | 命令、退出码、输出、当时的 commit，以及未提交改动的补丁 | `.shiftnote/evidence/` | 工具 |
| **归属** | 每个会话的 agent、模型、提交，以及它在 HANDOFF.md 里新增和删除的条目 | `.shiftnote/sessions/` | 工具 |
| **进度** | 检查结果，绑定 commit，下一个 agent 会重跑 | `.shiftnote/status.json` | 工具 |
| **规则和目标** | 怎么构建和测试；项目要做成什么 | `AGENTS.md`、`GOALS.md` | 人 |

hook 自动完成的事：

- **开工**：agent 拿到一份简报。简报会重跑检查、和上次存档对比，列出每条记录的作者和证据，并标出可疑的地方。如果是恢复之前的会话、代码和它离开时一样，或者只是上下文被压缩后接着干，就不重跑检查：这时没有交接需要核对。
- **记录很长时**：hook 输出超过 10,000 字符时，Claude Code 只会给 agent 一小段预览。所以简报超过这个长度时，给 Claude Code 的是精简版（最多 8,000 字符）。精简版开头就写明完整记录在哪些文件里，要求 agent 先读完再动手；接着是目标、最新进度、决策（用户拍板的优先）、否决的方案、踩坑、卡点、下一步和最近的检查结果。被缩短的条目会标出来，标题写明显示了几条，每条最多保留 4 个证据 ID，还没随项目保存的会标上 `local only`。整个过程不调用模型，也不改动交接记录本身；`shiftnote brief` 仍然输出完整简报。
- **每条 shell 命令**：连同退出码和输出末尾，记在本机。`HANDOFF.md` 引用了某条命令的 ID，下次存档时它就会转成仓库里的证据。没被引用的命令不会离开本机。
- **收工前**：提醒 agent 更新 `HANDOFF.md`，每次只提醒一次。触发条件有两个：提交了代码却没写交接；或者每过 10 轮对话。后一个条件保证纯讨论里拍板的事也会被记下。提醒里会列出它跑过的命令，方便直接引用。如果这一轮提交了代码，会跑检查，并把结果和这次提交一起存档。还没提交的改动等提交时再说，所以普通的一轮结束时不会跑整套测试。
- **中途被打断**：一轮对话因为报错结束（比如额度用完，Claude Code 和 Antigravity 会报告），或者会话在一轮中间悄无声息地停了（Codex），下一个会话的简报会说明它最后几步可能没写进 `HANDOFF.md`，并列出它最后一次更新交接之后跑过的命令。一个 agent 额度用完、换另一个接着做时，丢的东西更少。
- **归属**：每当某个 agent 的 hook 触发，就把"从上次有会话查看以来"新出现的交接条目和提交，记到这个会话名下，前提是它们可能是这个会话做的：出现在它工作期间，而且没有记在别的会话名下。这样两个 agent 同时工作也不会抢对方的功劳。会话开始前就有的改动（比如你手动改的）、会话闲置期间别人做的工作、合并带进来的提交，不记给它：要么不记给任何人，要么留在原来做它的会话名下。agent 不需要自己署名，git 提交的作者仍然只有你。

## 下一个 agent 会看到什么

以下来自 `examples/demo.sh`：Claude Code 试了 bcrypt，记下决策，然后结束会话。Codex 开工时拿到的简报（有删节）：

```
## Recent sessions
- 2026-12-10 04:44 · claude-code (claude-opus-5-5) · 1 commit(s) · +1 decisions · +1 rejected · +1 dead ends

### Rejected (don't redo these without a new reason)
- Redis session cache: rejected by the user, no extra services.
  [by claude-code (claude-opus-5-5), 2026-12-10]
### Dead ends (check the evidence before retrying)
- bcrypt cost 14: too slow for the 300 ms budget [ev-bc1e60]. Reverted.
  [by claude-code (claude-opus-5-5), 2026-12-10]
  [ev-bc1e60: `BCRYPT_COST=14 python3 bench.py` -> exit 1 ("1.21 s per login, budget is 0.30 s") on 6c077ba, ...]
```

接着 Codex 没跑任何命令，就写下"argon2id 也慢"。人运行 `shiftnote review` 时，会按会话分开查看，这一条会被单独标出来："Dead end without evidence"。

简报还会标出这些情况：

- **CONTRADICTED**：上次存档时检查通过，现在同样的代码却失败了。
- **REGRESSED**：上次存档时通过，代码改过之后失败了。
- **UNAVAILABLE**：当前环境缺少检查命令或二进制不兼容（区别于测试失败和按 `os` 跳过的 `skipped`）。
- **没存档的提交**：上次存档之后又有提交。
- **交接正文与上次存档摘要不一致**：`HANDOFF.md` 与 `.shiftnote/status.json` 记录的摘要不同（可能是正常未保存编辑，也可能是共享目录缓存延迟）。
- **并发保存冲突**：两端同时保存或锁超时后保留在 `.shiftnote/conflicts/` 下的记录。
- **引用了不存在的证据**。
- **被删掉的条目**：上一个会话删掉了交接条目。
- **待确认的目标修改提议**。

`shiftnote rerun <id>` 在记录的工作目录里重跑命令，分别比较退出码和两次运行前的代码。只重跑你信任的命令。退出码相同，不代表代码相同。如果原来有未提交改动、现在又找不到当时的快照，代码对比会显示 `unknown`。旧记录没有工作目录时，会先提示再沿用当前目录；如果记录的目录已不存在，或命令已被打码，请重新执行 `shiftnote run`。

## 快速开始

需要 Python 3.11+ 和 git，没有其他依赖。

### 一次装好，所有项目都生效

```bash
pipx install shiftnote          # 或者：pip install --user shiftnote（升级：pipx upgrade shiftnote）
shiftnote install --global --folder ~/Projects --lang zh   # 新项目用中文模板
```

这会把 hook 写进各家 agent 的用户设置（`~/.claude/settings.json`、`~/.codex/hooks.json`、`~/.gemini/config/hooks.json`，每个都先留一份备份），把你的选择写进 `~/.config/shiftnote/config.toml`。之后在你指定的文件夹里的每个 git 项目：

- 第一次有 agent 在里面开会话时，自动建好交接记录：`GOALS.md`、`HANDOFF.md`、`.shiftnote/`，以及 `AGENTS.md` 里的一段协议。简报会告诉 agent，agent 再告诉你。shiftnote 猜出来的测试命令在提交代码时才跑，不是每次开会话都跑。
- 每个会话都会拿到简报、记录命令、在收工时处理交接。不用每个项目单独装。
- 在项目上层的文件夹里打开的会话（比如一个放着几个项目和你的笔记的文件夹），会拿到下面那个项目的简报，它在哪个项目里干活，就记到哪个项目里。

这些文件夹以外的项目一律不碰，用 `--exclude 目录` 跳过的文件夹（比如克隆来的别人的仓库）也不碰：你刚从别人那里克隆的仓库，除非放进你的文件夹，全局 hook 不会去跑它的检查命令。Codex 会请你在 `/hooks` 里确认一次新 hook。可以先加 `--dry-run` 预览而不写入，用 `--add-folder 目录` 追加目录而不覆盖原范围；撤销单个助手：`shiftnote install <agent> --global --remove`（保留共用配置与其他助手），撤销全部：`shiftnote install --global --remove`。全局 hook 需要 PATH 上的 shiftnote 是 0.3.0+；`--dry-run`、`--add-folder`、`--storage private`、`--env`、`doctor --agent` 和单端安全卸载需要 0.4.0+；原生 Windows hook 支持需要 0.5.0+。

### 在隔离环境中使用（可选：容器、虚拟机、远程工作区或 Cage）

如果你在隔离的 Linux 环境（例如容器、虚拟机、远程工作区或 Cage）里运行某个助手，同时在宿主机原生运行其他助手，并通过共享 Git 项目目录交接：

- 在每个环境里各自用本环境的 Python 3.11+ 安装 0.4.0+ 版本的 shiftnote，并确保非交互 shell 的 `PATH` 能找到 `shiftnote`；只给当前环境实际运行的助手安装全局 hook。
- 加上 `--storage private`，让原始 hook 事件、命令日志、临时会话状态和回退快照对象保存在各端私有的状态目录（`~/.local/state/shiftnote/`），避免在共享挂载目录的 `.shiftnote/local/` 中互相暴露原始日志；共享的 `HANDOFF.md`、`GOALS.md`、`.shiftnote/status.json`、`sessions/` 和已引用的 `evidence/` 仍保持同一份记录。
- 先用 `--dry-run` 预览（如果本地克隆了 shiftnote 仓库，也可用默认只预览的辅助脚本 [scripts/install_agent_global.sh](scripts/install_agent_global.sh)，加 `--apply` 写入）：

```bash
# 在隔离环境的共享 Git 项目根目录执行：
ROOT="$(git rev-parse --show-toplevel)"
shiftnote install claude-code --global --folder "$ROOT" --no-create --storage private --dry-run
# 确认预览无误后去掉 --dry-run（可选 --env <标签> 标记运行环境，默认不猜测）：
shiftnote install claude-code --global --folder "$ROOT" --no-create --storage private
shiftnote doctor --agent claude-code
```

若设置了 `CLAUDE_CONFIG_DIR` 或 `CODEX_HOME`，安装和诊断只操作当前生效的配置文件，不会遍历其他账号，并保留已有第三方 hook 与 `.shiftnote-backup` 备份。开启 `--storage private` 时，hook 可以直接读取共享交接记录，在本机初始化或全局安装时已存在的未锁定项目也会自动记住信任；如果 `.shiftnote/config.toml` 是新出现的或被另一端修改过，hook 会暂停自动执行检查命令，并提示 agent 在对话里把检查命令展示给你确认，经你同意后由 agent 运行 `shiftnote check` 重新验证并记住信任（开启 `[goals] lock = true` 或已有 `.shiftnote/approved.json` 的项目仍需在终端运行 `shiftnote approve`）。只读会话（`permission_mode = "plan"`、`read_only = true` 或 `SHIFTNOTE_READ_ONLY=1`）只读简报，不跑检查、不写入仓库文件。原生与隔离环境的 Claude Code 记录仍统一归在 `claude-code` 角色下，可用 `shiftnote review --env <系统或标签>` 区分（旧记录显示 `env: unknown`）。如果某种非交互调用不触发 hook，按手动流程执行：`shiftnote brief --agent <工具> --model <模型>`、更新 `HANDOFF.md`、用 `shiftnote run -- <命令>` 记证据、结束前运行 `shiftnote save`。

回退时运行 `shiftnote install <agent> --global --remove`（或用同目录的 `.shiftnote-backup` 恢复原配置文件），只撤本次新增的 hook，保留项目记录和其他助手的配置。

### 只装一个项目，参与项目的人都能用

项目 hook 跟着项目一起提交，协作者也能拿到：

```bash
cd your-project
shiftnote init --lang zh        # 生成中文模板
```

然后给你用的每个 agent 装上 hook：

```bash
shiftnote install claude-code   # 写入 .claude/settings.json
shiftnote install codex         # 写入 .codex/hooks.json，然后在 Codex 里用 /hooks 确认信任
shiftnote install antigravity   # 写入 .agents/hooks.json
```

把这些文件提交进仓库，参与项目的每个人就都有了这套 hook：

```bash
git add AGENTS.md CLAUDE.md GOALS.md HANDOFF.md .shiftnote .claude/settings.json .codex/hooks.json .agents/hooks.json
```

提交的 hook 会先在 PATH 里找 `shiftnote`，找不到再去项目的 `.venv` 里找。如果某个协作者还没装 shiftnote，hook 不会报错，只是什么都不做，装好之后自然生效。

之后每个人只需做一次设置，以后 hook 都会自动加载：

| agent | 每个人一次性要做的 |
|---|---|
| 所有 | 安装 shiftnote（上面的 `pip install ...`） |
| Claude Code | 第一次打开项目时信任这个文件夹 |
| Codex | 信任这个项目，再在 `/hooks` 里确认 shiftnote 的 hook；hook 一改，Codex 会要求再确认一次 |
| Antigravity | 我们试用时不需要 |

项目 hook 和全局 hook 可以同时装：同一个事件只处理一次，谁先拿到谁处理。

运行 `shiftnote doctor` 可以检查设置。它会列出缺了什么，以及每家 agent 的 hook 在这台电脑上有没有真正触发过，比如 Codex 是不是还在跳过没被确认的 hook。在项目以外运行时，检查的是全局 hook。

其他工具（Cursor 等）按 `init` 写进 `AGENTS.md` 的协议执行：用 `shiftnote brief --agent cursor --model gpt-5.2` 报上身份，用 `shiftnote run -- <命令>` 记录证据。

## 命令

| 命令 | 作用 |
|---|---|
| `shiftnote init [--lang en\|zh]` | 生成 `GOALS.md`、`HANDOFF.md`、`.shiftnote/config.toml`，并在 `AGENTS.md` 里加入协议说明 |
| `shiftnote brief [--agent A --model M]` | 开始一个会话：核对记录，输出 agent 需要知道的内容 |
| `shiftnote run -- <命令>` | 运行命令，把结果记成证据，并给出证据 ID |
| `shiftnote rerun <id>` | 重跑某条证据背后的命令，对比结果 |
| `shiftnote save` | 保留被引用的证据，记录检查结果和本会话的归属 |
| `shiftnote review [--agent 名称] [--model 名称] [--env 环境] [--last N] [--since 日期]` | 按会话列出谁做了什么，`--agent` 和 `--model` 精确匹配名称，`--env` 按系统、标签或 `unknown` 筛选 |
| `shiftnote install claude-code\|codex\|antigravity\|git-hook` | 在这个项目里安装 hook（`--local`：只给本机用，不提交） |
| `shiftnote install [AGENT] --global --folder 目录 [--add-folder 目录] [--exclude 目录] [--storage repo\|private] [--env 标签] [--dry-run] [--lang zh] [--no-create]` | 在用户设置里装一次全局 hook；`--remove` 撤销单个助手（保留共用配置）或全部 |
| `shiftnote doctor [--agent 名称]` | 检查设置、配置来源、目录范围、交接可读性，以及本环境是否实际触发过 hook |
| `shiftnote check` | 每个检查都运行一次，包括只在 `brief` 阶段运行的检查。打开目标锁定时也核对目标层，有问题时返回非零，供 CI 使用 |
| `shiftnote approve -m "理由"` | 只给人用，配合目标锁定：签字确认目标改动。没有交互式终端时拒绝运行 |

按 agent、模型或运行环境筛选 `shiftnote review`：

```bash
shiftnote review --agent codex                          # 精确匹配记录中的 agent 名称
shiftnote review --model gpt-5.2                        # 精确匹配会话里记录的完整模型名
shiftnote review --agent claude-code --env linux        # 按运行系统或显式 --env 标签筛选
shiftnote review --env unknown                          # 只看旧版未记录运行环境的会话
shiftnote review --agent claude-code --last 5           # 只看 claude-code 最近 5 次会话
shiftnote review --agent codex --model gpt-5.2 --since 2026-12-01  # 组合筛选 agent、模型和日期
shiftnote review --agent cursor --since 2026-12-01      # 同样适用于自定义 agent 名称
```

`--agent` 精确匹配记录中的 agent 名称（包括内置的 `claude-code`、`codex`、`antigravity`，以及通过 `brief`/`save` 手动登记的名称）。`--model` 按完整模型名精确匹配（区分大小写），命中会话里记录的任一模型即保留该会话。`--env` 匹配记录中的系统名（`macos`、`linux`、`windows`）、用户显式配置的 `--env` 标签，或 `unknown`（旧记录，绝不凭 Linux 自动猜测为 Cage）。`--agent`、`--model`、`--env` 和 `--since` 都会在 `--last` 之前生效。`--last` 需要正整数；`--since` 需要有效日期，格式是 `YYYY-MM-DD`（按 UTC 计算，含当天）。

## 各家 agent 的支持情况

先按各家官方 hook 文档核对，2026-12-10 又在三家里各真实跑了一次。第一轮发现了 5 个问题，都已修复；下一步是第二轮试用，确认修复有效。

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| 开工简报 | 有；超过 10,000 字符时给精简版 | 有 | 有 |
| 记录 shell 命令 | 有，带退出码 | 有；hook 只给输出，退出码去 Codex 的会话日志里查（尽力而为） | 有，带退出码和输出 |
| 模型名 | 来自 SessionStart 或会话记录 | 每个 hook 都带 | 每个 hook 都带 |
| 收工提醒 | 有 | 有 | 有 |
| 禁止编辑 `.shiftnote/`（锁定时也包括目标文件） | 有 | 有（`apply_patch`） | 暂无 |
| 只读会话（`read_only`、`plan` 或 `SHIFTNOTE_READ_ONLY=1`） | 零写入简报，只要求阅读、核对和报告；不跑检查、不拦截收工 | 相同 | 相同 |
| 一轮因报错（比如额度用完）中断 | 有（`StopFailure`） | 没有对应的 hook 事件；下一个简报会发现那一轮没结束 | 有（带错误原因的 `Stop`） |
| 全局 hook，装一次全部生效 | `~/.claude/settings.json`（识别 `$CLAUDE_CONFIG_DIR`） | `~/.codex/hooks.json`（识别 `$CODEX_HOME`），在 `/hooks` 里确认一次 | `~/.gemini/config/hooks.json` |

全局 hook（v0.3）、隔离环境与本机私有存储和只读零写入（v0.4），以及原生 Windows 支持（v0.5）均已通过自动化测试与跨环境模拟验证（含 `windows-latest` CI），但尚未在各家真实客户端——尤其是真实 Windows 客户端——里做端到端验收。Windows 用户把仓库发给 agent 安装时，[docs/AGENT_START.md](docs/AGENT_START.md) 会引导 agent 自行核对本机各客户端的实际配置路径与执行 shell。

## 配置

```toml
# .shiftnote/config.toml
[[check]]
name = "tests"
run = "python3 -m pytest -q"
# timeout = 300, when = ["brief", "save"]；太慢的检查用 ["save"]
# os = ["macos", "linux"]      # 可选：限定只在指定系统运行，其他系统自动跳过

[handoff]
require_update = "on-commit"   # 或 "on-change" / "never"
remind_after_turns = 10        # 0 = 关闭

[goals]
lock = false                   # true：GOALS.md、检查项和 [protect] 文件要 `shiftnote approve` 签字

[protect]
files = []                     # 打开锁定时用，例如 ["tests/acceptance/*"]
```

全局 hook 在建记录时猜出来的检查命令带 `when = ["save"]`：提交代码时才跑，不是每次开会话都跑。确认命令没问题后，可以加上 `"brief"`。

`shiftnote install --global` 写下的个人设置：

```toml
# ~/.config/shiftnote/config.toml
[global]
folders = ["~/Projects"]       # 全局 hook 只在这些文件夹里的项目生效
create = true                  # 这里的新 git 项目，开会话时自动建记录
exclude = []                   # 这些文件夹里不想管的项目或子文件夹
lang = "zh"                    # 新记录用的模板："en" 或 "zh"
# local_storage = "private"    # 可选：把原始日志和临时状态存在 ~/.local/state/shiftnote/，避免留在共享目录
# env_label = "isolated"       # 可选：显式标记当前环境，不会根据系统自动猜测
```

## 目标锁定（可选）

在 `.shiftnote/config.toml` 里设 `[goals] lock = true` 后，agent 只能*提议*修改目标。改 `GOALS.md`、改检查项、改受保护的测试（比如为了让测试通过而改松它），都会被标出来，直到人签字为止。

## 隐私

- 默认情况下，原始命令日志、hook 原始数据和临时会话状态存在 `.shiftnote/local/`，这个目录不进 git。
- 开启 `--storage private`（`local_storage = "private"`）后，这些本机原始文件会移到各端自己的 `~/.local/state/shiftnote/repos/`，避免在共享挂载目录里互相暴露原始日志（仓库内仅保留不含敏感信息的 `seen.json` 用于跨端归属协调）。
- 只有被 `HANDOFF.md` 引用的证据，或者用 `shiftnote run` 主动记录的证据，才会进仓库。
- 写入前会把常见的密钥格式打码。
- 每端 hook 回执（`~/.local/state/shiftnote/receipts/`）和全局会话索引（`~/.local/state/shiftnote/sessions/`）只留在本机，不存提示词、完整事件、账号名或凭据；`shiftnote doctor` 输出环境变量配置路径时脱敏为 `$CLAUDE_CONFIG_DIR/settings.json` / `$CODEX_HOME/hooks.json`。
- 即便如此，推送公开仓库前，仍建议看一遍 `.shiftnote/evidence/`。

## 不是什么

- **不是记忆数据库**：没有服务器、索引或向量检索。需要的话可以看 [ai-memory](https://github.com/akitaonrails/ai-memory)、[agentmemory](https://github.com/rohitg00/agentmemory)、[Beads](https://github.com/steveyegge/beads)。
- **不是规格驱动开发流程**：那是 [Spec Kit](https://github.com/github/spec-kit) 做的事。
- **不是沙箱**：它让悄悄发生的偏离变得看得见，但拦不住存心绕过的 agent。
- **不评判代码质量。**

## 状态

Alpha（v0.5）。

**真实 agent**：在真实的 Claude Code、Codex、Antigravity 会话里跑了两轮，一共发现并修复了 8 个问题，第二轮也确认了第一轮的修复有效。搭下面这个实验时又发现一个：Codex 沙箱里 `.git` 是只读的，shiftnote 在里面会失败。这个也已修复。

**比普通交接文档好吗？** 我们拿它和一份普通的 `HANDOFF.md` 对比：栏目一样，AGENTS.md 里的要求也一样，只是没有 shiftnote 的证据、归属、开工简报和 hook。设计、两轮试点和全部结果见 [docs/experiment.zh-CN.md](docs/experiment.zh-CN.md)。

- **踩过的坑、用户在对话里做的决定：没有差别。** 在短会话里，Claude Code 把这些写进普通交接文档也写得一样好。两组里，接手的 agent（Codex）都避开了坑，也遵守了用户的决定。
- **假说法：有差别，但范围很窄。** 一共 48 次交接，每次在交接记录里埋一条假说法（共 6 种；接手的 agent 一半是 Claude Code，一半是 Codex）。两组都没有 agent 按照它要依赖的假说法去做，这类说法它们无论如何都会核实。差别出在接手的 agent 自己任务用不到的说法上：用普通交接文档时，24 次里有 3 次把这样的假说法原样传了下去；用 shiftnote 时，24 次里一次都没有。原因是简报会标出没有证据的踩坑，agent 看到后会去核实，并把记录改正。在这个样本量下，差别没有统计显著性（p = 0.23）。
- **开销。** 用 shiftnote 时，接手的 agent 输入 token 多用约 18%（Codex 多 27%，Claude Code 多 1%），耗时多约 4 秒。

所以目前测到的好处很窄：没有证据的说法不会再被一路传下去。实验任务都很小，而且是我们自己设计的。长会话还没有测过；在长会话里 agent 可能会忘了记录，那时 shiftnote 的提醒才可能起作用。

## 开发

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q                       # 测试，包括隐私检查
.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
```

推送或发布前的检查：

- **隐私检查**：`python3 scripts/check_privacy.py` 扫描 git 会提交的文件（已跟踪的文件，加上没被忽略的未跟踪文件），找家目录路径（比如 `/Users/<名字>/`）、邮箱（GitHub 的 noreply 地址和保留的示例域名不算）、API 密钥和令牌。每次跑 `pytest` 都会执行。已知无害的命中写在脚本的白名单里，每条都注明理由。
- **干净安装**：`sh scripts/clean_install_check.sh` 用 `git archive` 导出最近一次提交，装进全新的 venv，用装好的包跑测试，再试跑 `shiftnote --version` 和 `shiftnote doctor`。用 `PYTHON=python3.13` 指定解释器。
- **更新日志**：每个版本改了什么，写在 [CHANGELOG.md](CHANGELOG.md)。
- **自动测试**：每次推送和 pull request，GitHub Actions 都会跑测试和 lint（`.github/workflows/test.yml`）。

0.5.1 通过的平台：CI 在 Ubuntu（`ubuntu-latest`）和 Windows（`windows-latest`）上 Python 3.11、3.12、3.13、3.14、3.15 全部通过，发布前在本机 macOS 上通过干净安装检查。每次推送在 Ubuntu 和 Windows 上跑 CI：GitHub 的 macOS 机器经常排不上，排不上的任务会被取消导致整次失败，因此 macOS CI 保持手动启动（`test-macos` 流程）。**Windows 说明**：Windows CI 已全部通过，但真实 Windows 桌面/CLI 客户端里的端到端 hook 行为仍待验收。

## 许可证

MIT
