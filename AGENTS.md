# AGENTS.md

**Installing shiftnote, for all your projects or one?** Follow [docs/AGENT_START.md](docs/AGENT_START.md). This file holds
the rules for developing shiftnote itself. 要安装 shiftnote（所有项目或单个项目），照 docs/AGENT_START.md 做；本文件是开发 shiftnote 本身的规则。

shiftnote 的开发规则，所有 agent 和人都按这里来。

## 环境和命令

- 准备环境：`python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"`
- 测试：`.venv/bin/python -m pytest -q`
- 代码检查：`.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests`
- 演示：`PATH="$PWD/.venv/bin:$PATH" PYTHON=.venv/bin/python sh examples/demo.sh`

## 代码约定

- 只用 Python 标准库，不加运行时依赖。最低支持 Python 3.11。
- 代码在 `src/shiftnote/`，测试在 `tests/`。测试在临时 git 仓库里跑，不碰开发者自己的 git 配置。
- hook 永远不能让 agent 的会话崩掉：出错时写到 stderr，退出码为 0。
- 面向 agent 的输出（brief、hook 消息）用英文；模板提供中英文两套。
- 设计说明在 `docs/design.zh-CN.md`，同类项目调研在 `docs/landscape.zh-CN.md`。

## 提交

- 小步提交，commit message 用英文，写清楚改了什么、为什么改。
- 作者用 `196607306+RealFoye@users.noreply.github.com`。提交信息和 PR 描述里不加任何 AI 署名（例如 `Co-Authored-By: Claude`）。

<!-- shiftnote:start -->
## 交接协议（shiftnote）

这个项目的工作记忆存在仓库里：任何 agent、任何模型都能接着上一个往下做，人也能审阅谁做了什么。

- **开工前**：运行 `shiftnote brief` 并读完。brief 没有确认的说法，不要相信。brief 会说明 hook 有没有在记录这次会话；没有的话，要报上自己是谁：`shiftnote brief --agent <工具> --model <模型>`。
- **用证据说话**：结果重要的命令（测试、性能测量、复现问题）用 `shiftnote run -- <命令>` 来跑。它会记下退出码、输出和当时的代码，并给出证据 ID。装了 hook 的话，shell 命令也会自动记录。
- **边做边写 `HANDOFF.md`**：决策（谁拍板的，用户还是你，为什么）、否决的方案（谁否的，为什么）、踩坑（什么不行、为什么，引用证据，例如 [ev-1a2b3c]）、发现与产物（调研结论，仓库外产生的文件或链接）、卡点和下一步。不要写"已完成""测试通过"，那由检查结果说明。
- **目标归人**：不要改 `GOALS.md` 和 `.shiftnote/`。目标看起来不对或做不到时，写进"目标修改提议"并告诉用户。不要为了让测试通过而改松测试或检查项。
- **结束前**：更新 `HANDOFF.md`，然后运行 `shiftnote save`。
<!-- shiftnote:end -->
