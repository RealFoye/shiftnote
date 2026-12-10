# 同类项目调研（2026-12-09）

想法来源：claude.ai 会话 `session_01AVfETikXXN9PbMoGRNvQjd`。核心观点有三条：
1. 项目记忆应该跟着项目走，不锁在某个 agent 里。
2. 进度要看能验证的证据（commit、测试），不能只信 agent 自己的描述。
3. 意图分两层：目标层由人掌握，方案层 agent 可以自己改；agent 只能"提议"改目标。

下面按这三条对照现有项目。星数是 2026-12-09 用 `gh api` 查的。

## 1. 记忆 / 交接层：已有大项目

| 项目 | 规模 | 做法 | 和我们想法的差距 |
|---|---|---|---|
| [ai-memory](https://github.com/akitaonrails/ai-memory) | 16.9K★，Rust，活跃 | 以 git 里的 markdown wiki 为准，支持 20 多种 agent，有带类型的交接（停在哪、什么失败了、还有什么没做） | 交接内容由 agent 写，没看到"接手时重新验证"的机制；需要跑一个服务 |
| [agentmemory](https://github.com/rohitg00/agentmemory) | 30.8K★，TypeScript | 持久记忆服务，MCP + hooks，有 session_handoff | 偏检索和记忆压缩，不管验证和目标 |
| [Beads](https://github.com/steveyegge/beads) | 29.5K★ | 给 agent 用的 issue tracker，存进 git（现在用 Dolt） | 管任务，不管验证和目标 |
| Egregore | Show HN，2026-04 | git 仓库做团队记忆，有 `/handoff` 命令 | 主要支持 Claude Code |

## 2. 意图 / 规格层：已有超大项目

- [GitHub Spec Kit](https://github.com/github/spec-kit)：154.7K★。有 constitution / spec / plan / tasks 四类文件，`/speckit-converge` 检查实现是否符合规格，还有 100 多个扩展。
  - 差距：规格文件 agent 可以随便改，没有"目标归人、agent 只能提议"这层保护。
- [AGENTS.md](https://agents.md)：稳定规则这一层已经是事实标准，直接沿用就行，不用自己做。

## 3. 验证 / 防作弊层：很多小项目，几乎都是 0★

**验证交接里的说法：**
- [handoff-check](https://github.com/ek-projects/handoff-check)：拿文件和 git 历史核对交接里的说法，但不执行测试命令。
- [AgentProof](https://github.com/bzwei58/agentproof)：记录命令结果，标出说法和证据之间的缺口。
- [handoffgraph](https://github.com/arbazkhan971/handoffgraph)：跨 Claude Code / Codex / Pi 的"带证据的交接"。这是和我们想法最接近的一个。
- Upheld：搜索结果里有，但仓库现在 404。

**防止改松测试：**
- [tamperproof](https://github.com/Mattbusel/tamperproof)
- [assertguard](https://github.com/Jackzigen/assertguard)
- [agent-gate](https://github.com/HuzaifaAnsari/agent-gate)
- [nocap](https://github.com/MusabPalaz/nocap)
- [caught](https://github.com/SanyamWadhwa07/caught)
- [agent-guard](https://github.com/hahahahahahahahah6/agent-guard)
- [code-quality-skill](https://github.com/smixs/code-quality-skill)

这一层的工具做起来容易，所以做的人多，但都没起量。单独再做一个类似的小工具，很难被注意到。

## 4. 相关研究

- Anthropic, [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)：用进度文件加 git log 交接；功能清单用 JSON，agent 只能改 `passes` 字段；每次开工先跑一遍基本测试。和我们"先验证再开干"的协议很接近，可以作为依据。
- [Asymmetric Goal Drift in Coding Agents](https://arxiv.org/abs/2603.03456)：研究 agent 的目标漂移。
- ESAA-Conversational（arXiv 2606.23752）：给不同 agent 共用的、事件溯源式交接层。
- MemDev-Bench（arXiv 2610.27524）：在真实仓库历史上评测记忆系统。

## 结论

我们想法里的每一块都已经有人做了。目前没看到有人把"接手先验证"和"目标归人"合成一套跟 agent 无关的协议，但单独的小工具已经很多。所以这个项目要想有存在感，靠的不能是"又一个工具"，而是定位或者证据。方向选项见对话。
