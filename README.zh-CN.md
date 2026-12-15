# shiftnote

**给在 Claude Code、Codex、Antigravity 等 coding agent 之间来回交接的项目，配一份共享的交接记录。说法附上工具记录的证据，没有证据的踩坑会被标出来，每一条都写明是哪个 agent、哪个模型写的。**

[English](README.md) | 简体中文

非官方项目，与 Anthropic、OpenAI、Google 无关。

现在一个项目会在 Claude Code、Codex、Antigravity 之间，以及 Claude、GPT、Gemini 各系列模型之间来回交接。项目文件夹每个 agent 都能看，但对话里发生的事，彼此看不到：

- **试过什么**：新 agent 会把已经失败的尝试再做一遍。
- **决定了什么、否决了什么**：包括用户在对话里拍板的事，比如"不要 Redis""用 SQLite 就行"。
- **说法是不是真的**："试过 bcrypt，太慢"，真的吗？是在哪版代码上试的？
- **谁做了什么**：哪个 agent、哪个模型改了东西、同意了什么、否决了什么，人来 review 时说不清。

靠人每次提醒 agent "记得写交接"，坚持不下来。所以 shiftnote 通过各家 agent 的 hook 自动完成这些事。

## 交给你的 agent 安装

在要装 shiftnote 的项目里打开 Claude Code、Codex、Antigravity 或其他 coding agent，把下面这段复制给它：

```text
在这个项目里装上 shiftnote（https://github.com/RealFoye/shiftnote）。
先读那个仓库里的 docs/AGENT_START.md，按里面的步骤一步步做。
安装或修改任何东西之前，先按说明问我该问的问题，并告诉我你的方案。
装完运行 `shiftnote doctor`，告诉我结果是不是 PASS，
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

- **开工**：agent 拿到一份简报。简报会重跑检查、和上次存档对比，列出每条记录的作者和证据，并标出可疑的地方。
- **每条 shell 命令**：连同退出码和输出末尾，记在本机。`HANDOFF.md` 引用了某条命令的 ID，下次存档时它就会转成仓库里的证据。没被引用的命令不会离开本机。
- **收工前**：提醒 agent 更新 `HANDOFF.md`，每次只提醒一次。触发条件有两个：提交了代码却没写交接；或者每过 10 轮对话。后一个条件保证纯讨论里拍板的事也会被记下。提醒里会列出它跑过的命令，方便直接引用。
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
- **没存档的提交**：上次存档之后又有提交。
- **引用了不存在的证据**。
- **被删掉的条目**：上一个会话删掉了交接条目。
- **待确认的目标修改提议**。

`shiftnote rerun <id>` 在记录的工作目录里重跑命令，分别比较退出码和两次运行前的代码。只重跑你信任的命令。退出码相同，不代表代码相同。如果原来有未提交改动、现在又找不到当时的快照，代码对比会显示 `unknown`。旧记录没有工作目录时，会先提示再沿用当前目录；如果记录的目录已不存在，或命令已被打码，请重新执行 `shiftnote run`。

## 快速开始

需要 Python 3.11+ 和 git，没有其他依赖。

```bash
pip install git+https://github.com/RealFoye/shiftnote   # 还没发布到 PyPI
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

提交的 hook 会先在 PATH 里找 `shiftnote`，找不到再去项目的 `.venv` 里找。如果某个协作者还没装 shiftnote，hook 不会报错，只是什么都不做，等他装好后自然生效。

之后每个人只需做一次设置，以后 hook 都会自动加载：

| agent | 每个人一次性要做的 |
|---|---|
| 所有 | 安装 shiftnote（上面的 `pip install ...`） |
| Claude Code | 第一次打开项目时信任这个文件夹 |
| Codex | 信任这个项目，再在 `/hooks` 里确认 shiftnote 的 hook；hook 一改，Codex 会要求再确认一次 |
| Antigravity | 我们试用时不需要 |

运行 `shiftnote doctor` 可以检查设置。它会列出缺了什么，以及每家 agent 的 hook 在这台电脑上有没有真正触发过，比如 Codex 是不是还在跳过没被确认的 hook。

其他工具（Cursor 等）按 `init` 写进 `AGENTS.md` 的协议执行：用 `shiftnote brief --agent cursor --model gpt-5.2` 报上身份，用 `shiftnote run -- <命令>` 记录证据。

## 命令

| 命令 | 作用 |
|---|---|
| `shiftnote init [--lang en\|zh]` | 生成 `GOALS.md`、`HANDOFF.md`、`.shiftnote/config.toml`，并在 `AGENTS.md` 里加入协议说明 |
| `shiftnote brief [--agent A --model M]` | 开始一个会话：核对记录，输出 agent 需要知道的内容 |
| `shiftnote run -- <命令>` | 运行命令，把结果记成证据，并给出证据 ID |
| `shiftnote rerun <id>` | 重跑某条证据背后的命令，对比结果 |
| `shiftnote save` | 保留被引用的证据，记录检查结果和本会话的归属 |
| `shiftnote review [--agent 名称] [--model 名称] [--last N] [--since 日期]` | 按会话列出谁做了什么，`--agent` 和 `--model` 精确匹配记录中的名称 |
| `shiftnote install claude-code\|codex\|antigravity\|git-hook` | 安装 hook（`--local`：只给本机用，不提交） |
| `shiftnote doctor` | 检查设置，以及每家 agent 的 hook 在这台电脑上有没有真正触发 |
| `shiftnote check` | 每个检查都运行一次，包括只在 `brief` 阶段运行的检查。打开目标锁定时也核对目标层，有问题时返回非零，供 CI 使用 |
| `shiftnote approve -m "理由"` | 只给人用，配合目标锁定：签字确认目标改动。没有交互式终端时拒绝运行 |

按 agent 或模型筛选 `shiftnote review`：

```bash
shiftnote review --agent codex                          # 精确匹配记录中的 agent 名称
shiftnote review --model gpt-5.2                        # 精确匹配会话里记录的完整模型名
shiftnote review --agent claude-code --last 5           # 只看 claude-code 最近 5 次会话
shiftnote review --agent codex --model gpt-5.2 --since 2026-12-01  # 组合筛选 agent、模型和日期
shiftnote review --agent cursor --since 2026-12-01      # 同样适用于自定义 agent 名称
```

`--agent` 精确匹配记录中的 agent 名称（包括内置的 `claude-code`、`codex`、`antigravity`，以及通过 `brief`/`save` 手动登记的名称）。`--model` 按完整模型名精确匹配（区分大小写），命中会话里记录的任一模型即保留该会话。`--agent`、`--model` 和 `--since` 都会在 `--last` 之前生效。`--last` 需要正整数；`--since` 需要有效日期，格式是 `YYYY-MM-DD`（按 UTC 计算，含当天）。

## 各家 agent 的支持情况

先按各家官方 hook 文档核对，2026-12-10 又在三家里各真实跑了一次。第一轮发现了 5 个问题，都已修复；下一步是第二轮试用，确认修复有效。

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| 开工简报 | 有 | 有 | 有 |
| 记录 shell 命令 | 有，带退出码 | 有；hook 只给输出，退出码去 Codex 的会话日志里查（尽力而为） | 有，带退出码和输出 |
| 模型名 | 来自 SessionStart 或会话记录 | 每个 hook 都带 | 每个 hook 都带 |
| 收工提醒 | 有 | 有 | 有 |
| 禁止编辑 `.shiftnote/`（锁定时也包括目标文件） | 有 | 有（`apply_patch`） | 暂无 |

## 目标锁定（可选）

在 `.shiftnote/config.toml` 里设 `[goals] lock = true` 后，agent 只能*提议*修改目标。改 `GOALS.md`、改检查项、改受保护的测试（比如为了让测试通过而改松它），都会被标出来，直到人签字为止。

## 隐私

- 原始命令日志只存在 `.shiftnote/local/`，这个目录不进 git。
- 只有被 `HANDOFF.md` 引用的证据，或者用 `shiftnote run` 主动记录的证据，才会进仓库。
- 写入前会把常见的密钥格式打码。
- 即便如此，推送公开仓库前，仍建议看一遍 `.shiftnote/evidence/`。

## 不是什么

- **不是记忆数据库**：没有服务器、索引或向量检索。需要的话可以看 [ai-memory](https://github.com/akitaonrails/ai-memory)、[agentmemory](https://github.com/rohitg00/agentmemory)、[Beads](https://github.com/steveyegge/beads)。
- **不是规格驱动开发流程**：那是 [Spec Kit](https://github.com/github/spec-kit) 做的事。
- **不是沙箱**：它让悄悄发生的偏离变得看得见，但拦不住存心绕过的 agent。
- **不评判代码质量。**

## 状态

Alpha（v0.2）。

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

目前通过的平台：CI 在 Ubuntu 和 macOS 上、Python 3.11、3.12、3.13、3.14、3.15 全部通过；干净安装检查在 macOS、Python 3.12、3.13、3.14 上通过。Windows 还没测过。

## 许可证

MIT
