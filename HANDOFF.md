# 交接记录

<!-- agent 边做边写；每条是哪个 agent、哪个模型加的，由 shiftnote 自动记录。
记代码和 git 看不出来的东西。注明 commit 和证据 ID，例如 [ev-1a2b3c]
（来自 `shiftnote run -- <命令>`，或由 hook 自动记录）。
不要写"已完成""测试通过"：检查结果由 shiftnote 自己记录。 -->

## 当前卡点

- 0.3.0（全局 hook、提速、被打断提示）已发布并装到作者电脑上，但还没在三家真实应用的新会话里跑过，只用录下来的 hook 输入测过。
- 2026-12-15 仓库已公开（https://github.com/RealFoye/shiftnote），0.2.0 已发布到 PyPI（https://pypi.org/project/shiftnote/），GitHub Release v0.2.0 带安装包和发布证明。

## 下一步

- 在新会话里实测三件事（作者在 Codex 里先用 `/hooks` 确认一次新 hook）：在已有记录的项目的上层文件夹里开会话，能拿到项目的简报、命令记到项目里；恢复会话不重跑检查；Claude Code 额度用完（StopFailure）后，下一个会话的简报列出没记下的命令。另外看第一次在没有记录的桌面项目里开会话时，自动建记录是否顺利、agent 有没有告诉作者。
- 真实跨环境自动交接待验证：目前多环境隔离存储、可预览安装、分端诊断、双接力顺序、只读会话零写入与双进程保存锁保护均仅在隔离临时目录与模拟事件下验证；真实共享挂载仓库的自动触发、两端升级以及外部派单工具是否显式传递只读信号（`SHIFTNOTE_READ_ONLY` / `read_only`）需在用户授权后联合实测。
- 可以考虑：`shiftnote save` 把本机命令转成仓库证据之前，先扫一遍家目录路径和邮箱并提醒（这次是靠测试里的隐私检查才发现）。
- 全局 hook 会不会和作者已有的 Orca 等 hook 互相影响，要在真实应用里看一次（测试里保留了别的工具的 hook）。
- Claude Code 新会话还没试：开工时是否写入 `SHIFTNOTE_SESSION`、`shiftnote run` 的证据是否归到这个新会话。
- M2 后续（都要花额度，先问作者）：
  - 长会话里的收工提醒，两轮试点都没触发过；
  - "决策""发现"里没有证据的说法要不要也在简报里标出来（这次 c3、c4 两组没有差别，样本小）；
  - shiftnote 让 Codex 多用 27% 的输入 token，可以先看看是哪部分在花。
- 在真实 Claude Code 新会话里验证：长记录的精简简报、Plan 模式的只读说明、批准计划后能否恢复正常交接。
- 0.5.1 发布：本地 `main` 已快进合并并改好版本号，Linux + Python 3.13 上 373 个通过、8 个跳过 [ev-c2a964]。还要依次做：macOS 上跑干净安装检查（README 写了这一项）、推送 `main`、等 CI 全绿、打 `v0.5.1` 标签并推送、确认 PyPI 和 GitHub Release。标签一推就会上传 PyPI，同一个版本号不能重传，所以 CI 没全绿不要打标签。
- 真实 Windows 客户端（Claude Code、Codex、Antigravity）里的 hook 仍没验证过，要等有 Windows 电脑的人来试。
- 待作者决定：本仓库的 `.claude/settings.json` 要不要重跑 `shiftnote install claude-code`，好让 Windows 协作者的 `PowerShell` 命令也被记录。
- 待定：`run`、`rerun`、`check`、`brief`、`approve` 是否也遵守 `SHIFTNOTE_READ_ONLY=1`；只读会话里 `.shiftnote/` 编辑被拒的提示是否改成只读措辞。
- 待解决（作者提出）：Plan 模式转为可写后，如果第一次操作就是修改 `HANDOFF.md`，第一条决策可能缺少作者归属。旧版本也有这个问题，留待后续处理。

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
- 2026-12-10 M2 试点的运行方式（agent 决定，作者同意跑试点、额度和 `--dangerously-bypass-hook-trust`）：
  - Claude Code 用 `claude -p --setting-sources project,local`，不读作者的全局 CLAUDE.md。理由：冒烟测试里子会话读到了作者的全局规则，用中文回复，还在纠结提交署名，会干扰实验。
  - Codex 用 `codex exec -s workspace-write --trust --dangerously-bypass-hook-trust --disable memories`。`--trust` 是作者没单独点头的：不受信任的项目不加载 `.codex/hooks.json`，单次的 `-c projects...trust_level` 覆盖也不算数，只有 `--trust` 管用。它会往 `~/.codex/config.toml` 为每个临时仓库写一条信任记录，`experiments/m2/clean.py` 会逐条删掉，冒烟测试后已核对 config.toml 和备份一致。关掉 memories，免得实验会话进了作者的 Codex 记忆。
  - 第二段（Codex）不要求提交：workspace-write 沙箱里 `.git` 只读，Codex 提交不了，非交互模式下也没人批准提权。
  - Codex 仍会读 `~/.codex/AGENTS.md`（里面只有 duet 的说明），没法在不搬动登录凭据的前提下绕开。
- 2026-12-10 试点之后修改实验设计（agent 按作者授权的方法学取舍决定，具体 5 条见 docs/experiment.zh-CN.md）：第一段提示词不再提交接；假说法任务改由脚本写第一段的交接；换成更难核实的假说法和更隐蔽的坑；加上用户在对话里否决方案的任务。理由：试点里两组没有差别，而原因在任务设计上，不在 shiftnote 本身，见"踩坑"。
- 2026-12-11 第二轮试点的三个任务（T1' 环境里的坑、T3 用户在对话里定的规则、T5' 由脚本完成第一段的假说法）和指标，按试点后的 5 条修改设计。agent 按方法学取舍的授权决定，作者同意了用额度跑这一轮。
- 2026-12-11 建议正式实验只重点测"没有证据的说法"，自动提醒暂不测。agent 决定，开跑前要作者确认额度。理由：两轮试点里只有这一项出现了差别；要测自动提醒，得用很长的多轮会话，花费高很多。
- 2026-12-11 正式实验只测假说法：6 种假说法 × 2 组 × 2 个方向 × 2 次，共 48 次交接，第一段由脚本完成。作者同意了用额度（"可以，开跑"），具体设计由 agent 决定。
- 2026-12-12 额度用完后，以 Claude Code 为第二段的 23 条交接链按原设置补跑，同时只跑 3 个。agent 决定。理由：这 23 条在开头就失败了，没有产生可用的数据；一次全开可能再把额度用满。
- 2026-12-12 README 写明实验结果，包括"踩坑和用户的决定上没有差别"、差别只在用不到的假说法上、且不显著，以及开销。开头一句"每个说法都附证据"改成"说法附上工具记录的证据，没有证据的踩坑会被标出来"。agent 决定。理由：GOALS.md 要求结果如实写进 README；原来那句说过头了。
- 2026-12-10 个人痕迹保留不改。agent 按授权决定。理由：claude.ai 会话 ID 只有作者登录后才打得开，又记录了想法的来源；两条引用临时脚本的证据中，ev-ed5fcb 已由回归测试 `test_snapshot_sees_same_second_same_size_edits` 覆盖，ev-e32d51 读的是作者自己的 agent 日志，换谁也没法重跑。
- 2026-12-11 隐私检查（scripts/check_privacy.py）的规则，agent 决定：扫 git 会提交的文件（已跟踪的，加上没被忽略的未跟踪文件）；不在 git 仓库里时（比如 `git archive` 导出的目录）改为遍历目录，跳过 .venv、缓存和构建产物。“随机长字符串”规则跳过纯十六进制，理由：git 提交号、树号遍布 `.shiftnote/`，都不是密钥。另外要求大小写频繁交替，理由：只看熵时，证据补丁里 `b/experiments/.../README` 这类路径会误报，第一版报了 26 处。代价是 32 位的随机串约有 1% 漏报（本机抽样估计），已知格式的密钥由前缀规则兜底。白名单按精确字符串，现有两条：`tests/test_evidence.py` 里测打码用的假密钥；claude.ai 会话 ID（沿用 2026-12-10“个人痕迹保留不改”的决定）。回归测试 [ev-9ffbda]。
- 2026-12-11 干净安装检查（scripts/clean_install_check.sh）让测试导入 pip 装好的包（`pytest -o pythonpath=`），不从 src/ 导入，并核对导入位置在新 venv 里。agent 决定。理由：pyproject 让 pytest 从 src/ 导入，这样测不出打包时漏掉的文件。导出后先 `git init` 并提交一次再跑，因为 `shiftnote doctor` 和隐私检查都要在 git 仓库里跑，这样也更接近别人 clone 下来的样子。
- 2026-12-11 CI（.github/workflows/test.yml）跑 ubuntu-latest、macos-latest × Python 3.11–3.15，命令和 AGENTS.md 里的 tests、lint 检查相同。agent 决定。干净安装检查没放进 CI：任务只要求测试和 lint；它要联网装依赖，留到发布前在本机跑。
- 2026-12-11 CHANGELOG.md 的 0.2.0 标为“未发布”。agent 决定。理由：版本号从第一次提交起就是 0.2.0，之前没有发布过任何版本，所以这一条写的是现有的全部功能。
- 2026-12-12 用 merge 而不是 rebase 把本地 main（1bc289a…03b735d）合进 claude/blissful-bouman-606676（97ab372）。agent 决定，开源项目会话转达作者“接着做”时说 rebase 或 merge 都行。理由：`.shiftnote/sessions/` 按提交号记归属，rebase 会改掉这条分支上已记录的提交号。冲突只在 HANDOFF.md 和 `.shiftnote/status.json`：HANDOFF 两边的条目都保留，main 那条“推到 GitHub 之前补齐四项检查”换成了“推送后看 CI”；status.json 由合并后的 `shiftnote save` 重新生成。
- 2026-12-12 隐私检查放行 example.de、example.es、example.dk、example.mx 四个邮箱域名。agent 决定。理由：合并 main 后扫描报了 9 处 [ev-be9708]，全是 experiments/m2/tasks/c6-encoding 里虚构联系人的邮箱（和那次扫描自己的输出）；这几个域名不在保留域名里，但实验已经用这些文件跑完，改夹具会让提交的任务和实际测的不一致。放行后通过 [ev-902308]。
- 2026-12-14 推送前先审了外部 agent 的提交 d97b29c，审完后接受，和 README 的平台说明一起推送。作者的要求是"补进并推送"，并在贴来的记录开头说"只看咱这个项目，看看改了什么，改的怎么样"。审查结论见"发现与产物"。
- 2026-12-18 全局安装：hook 写进三家的用户设置，只在作者指定的文件夹里生效（作者定 ~/Desktop）；新 git 项目在会话开始时自动建记录。用户拍板（"可以的"），同时要求把提速和被打断提示一起做完、推到 GitHub。
- 2026-12-18 存档只在有新提交时跑检查；恢复会话（代码和它离开时一样）、压缩上下文后不重跑开工检查。agent 提议，作者看过代价后同意。理由和实测见 docs/design.zh-CN.md 的 v0.3 修订。代价：不再记录"未提交的代码当时测试通过"。
- 2026-12-18 全局 hook 只认 PATH 上的 shiftnote，不回退到项目的 `.venv/bin/shiftnote`；自动建记录时猜出的检查设成 `when = ["save"]`；在上层文件夹里不自动建记录。agent 决定。理由：全局 hook 对作者打开的每个仓库都生效，回退到 `.venv` 或开工就跑检查，等于克隆一个别人的仓库就会执行它的代码；上层文件夹里分不清哪个子文件夹是作者的项目。
- 2026-12-18 给 `install --global` 加了 `--exclude`。agent 决定。理由：作者桌面上有 25 个 git 项目，其中有克隆来的别人的仓库、工作仓库和同步到 Overleaf 的论文；自动建记录会在这些仓库里加文件，agent 还会跟着提交，所以装之前要让作者能方便地跳过它们。AGENT_START 也改成先列出已有的项目、问作者跳过哪些。全量 [ev-7de46d]。
- 2026-12-18 项目 hook 和全局 hook 同时装时，用 `.shiftnote/local/events/` 里的标记去重（同一 agent、事件、输入，30 秒内另一种 hook 已经处理过就跳过），不删项目里的 hook。agent 决定。理由：项目 hook 是提交给协作者的；Codex 文档写明同一事件在多个文件里注册会各执行一次。
- 2026-12-18 推送时的 CI 只跑 Ubuntu（Python 3.11–3.15）；macOS 改成手动启动的 `test-macos` 流程，发布前另在本机 macOS 上跑干净安装检查。agent 决定，起因是作者问"为什么 GitHub 老是发邮件说 failed"。理由：连续几次失败都是 GitHub 没有空闲的 macOS 机器、任务被取消，跑了的任务全部通过。先试过只留 2 个 macOS 任务，结果两个都还是被取消（run 50116044595），所以干脆不在推送时跑 macOS。
- 2026-12-18 发布 0.3.0 并装到作者电脑上，范围 ~/Desktop、中文模板，跳过作者确认的 8 个项目（别人的仓库、工作仓库、同步到 Overleaf 的论文、两个备份）。用户拍板（"发布并安装"）。
- 2026-12-22 兼容原生与隔离环境（容器、虚拟机、远程工作区、Cage）的开源通用设计：不增加第二套派单配置，不依赖外部调度库，保留 `claude-code`、`codex`、`antigravity` 三个统一角色名；环境标签保持可选（`--env` / `SHIFTNOTE_ENV`），绝不根据 Linux 自动猜测为 Cage，旧记录统一显示 `unknown`。用户拍板（按 v2 开源改造方案执行）。
- 2026-12-22 新增可选的本机私有存储模式（`local_storage = "private"` / `SHIFTNOTE_LOCAL_STORAGE=private`）：把原始 hook payload、命令日志、临时会话态、去重标记和只读 `.git` 回退快照对象按仓库工作副本隔离存放到每端 `$XDG_STATE_HOME/shiftnote/repos/`，仅把非敏感的 `seen.json`（只含 HEAD 与已在共享 `HANDOFF.md` 中公开的条目摘要）留在仓库用于跨端归属协调；原有 `.shiftnote/local/` 目录绝不自动删除，只在 `doctor` 给迁移提示。agent 决定，理由：共享读写挂载下 `.gitignore` 无法阻止对端读取私有日志，同时不能因整体搬走 `local/` 而丢失归属。
- 2026-12-22 `doctor` 改用每端私有状态目录下的极简事件回执（`$XDG_STATE_HOME/shiftnote/receipts/`）判断“本环境是否实际触发过”，并支持 `doctor --agent <name>`；单端卸载（`install <agent> --global --remove`）不再删除共用 `~/.config/shiftnote/config.toml`，仅全量 `--remove` 时删除。agent 决定，理由：共享目录里旧环境留下的 payload 会让另一端误判已接通，且单端移除不该破坏其余助手的目录范围。
- 2026-12-22 加固 `goals.checks_trusted`：只要 `.shiftnote/approved.json` 存在或不可读，即便 `.shiftnote/config.toml` 里 `[goals] lock` 被改回 `false` 或 `config.toml` 未被纳入已签字清单，hook 也拒绝自动执行未经认可的检查命令。agent 决定，理由：防止共享目录的未审批配置修改绕过目标锁在宿主机自动执行命令。
- 2026-12-22 跨系统检查与并发保护：新增可选检查平台过滤 `os = [...]`（非目标系统标为 `skipped`）、退出码 126/127 与执行层缺失识别为 `unavailable`（区别于 `fail`），在 `status.json` 记录来源环境与单调 `revision`；写入改用原子替换加跨挂载锁，拿不到锁时拒绝覆盖并把待处理记录另存到 `.shiftnote/conflicts/`（不可写时回退至本机私有目录），CLI 返回非零、hook 写 stderr 并容错退出 0；读取共享记录支持有限重试并默认比对 `HANDOFF.md` 与 `status.json` 的 `handoff_sha256` 摘要，仍不一致时给出中性提示（区分未保存编辑或共享缓存延迟）。agent 决定。
- 2026-12-22 只读会话与共享项目检查信任分离：在 `_act` 入口先判定只读态（`read_only` / `permission_mode=plan` / `SHIFTNOTE_READ_ONLY=1`），只读时用纯只读 `git --no-optional-locks status` 读简报，不跑检查、不写 `seen.json`/`.git` 对象/项目内日志，仅在本机私有状态目录记录回执；同时在 `local_storage = "private"` 共享模式下，未通过 `shiftnote approve` 审批的检查命令一律不自动执行，只允许读取记录。agent 决定（响应独立代码审查返工单）。
- 2026-12-22 共享项目（`local_storage = "private"`）未锁定时的按机信任方案（替代全量强制 `shiftnote approve`）：对 `[goals] lock = false` 且不存在 `approved.json` 的项目，每台机器在私有状态目录 `~/.local/state/shiftnote/trusted/` 记录已认可的 `.shiftnote/config.toml` 摘要；本机执行 `init`、`install`、`check`、`save` 时自动记住信任，跨端新增或改写 `config.toml` 时 hook 暂停自动执行并在简报里要求 agent 直接在对话中展示检查命令、经用户同意后跑 `shiftnote check` 重新信任；已开锁或已有 `approved.json` 的项目仍严格要求终端 `shiftnote approve`。用户拍板（选方案 1，要求确认直接在对话里由 agent 询问而无需手动开终端），同步准备 0.4.0 发版。
- 2026-12-22 原生 Windows 兼容与 0.5.0 发版：新增 `shiftnote hook --global` 参数，Windows 端生成直接调用 `shiftnote` 的原生 hook 命令（不依赖 POSIX `sh -c` / `env`，同时保持 macOS/Linux 旧 hook 写法不变以避免触发 Codex 重新确认），补齐 UTF-8 标准流、`.venv\Scripts` 与 TOML 反斜杠转义、Codex `command_execution` 工具名及跨平台测试，接通 `windows-latest` CI（Python 3.11–3.15 全绿）；同时在 `docs/AGENT_START.md` 增加 Windows 本机核查指引（引导用户电脑上的 agent 自行确认各桌面客户端实际配置路径与执行 shell），并在文档中如实标明“Windows CI 已通过，真实 Windows 客户端待验收”。用户拍板（要求做好兼容发 0.5.0，并把桌面客户端不确定的配置路径核查放进 agent 安装指引）。
- 2026-12-22 Claude Code 简报超过 10,000 字符时改发精简版（最多 8,000），开头给出完整记录的路径并要求先读完；不调用模型，不改原始记录（作者拍板）。按优先级分配篇幅、用户拍板的决策优先保留，是 agent 的选择。改动在 `fix/claude-brief-limit`，未提交。
- 2026-12-22 只读会话的完整和精简简报共用一份只读说明，只要求阅读、核对、报告（作者拍板）。说明里写明批准计划后限制结束，因为 SessionStart 不会重跑，否则之后的交接会被跳过（agent 提出）。
- 2026-12-22 `SHIFTNOTE_READ_ONLY=1` 时 `shiftnote save` 在跑检查和写入前拒绝，退出码 2（作者建议）。其他会写入的命令这轮没加保护。
- 2026-12-22 作者睡前交代：让 Antigravity 审阅最新版本，没有问题就由它推到 GitHub；它的意见要核实，真有问题才改，不要陷入无限循环；顺带把 Windows 修到和其他系统功能一致（作者没有 Windows 机器）。用户拍板。agent 据此和 Antigravity 约定最多两轮审阅。
- 2026-12-22 Windows 对齐的几处取舍，都是 agent 决定：(1) 文本文件的摘要忽略 CRLF/LF 差别，而不是要求用户加 `.gitattributes`，因为那会改别人的仓库；旧版的原始摘要仍然认，不用重新批准。(2) 工具自己写的文件一律用 LF，人也会编辑的文件保留原来的换行。(3) `PowerShell` 在所有系统的 Claude Code hook 里都列上，因为 `.claude/settings.json` 会随仓库共享；Codex 的 hook 没动，改了要用户重新确认。
- 2026-12-23 把 `fix/claude-brief-limit` 合进 `main` 并发布 0.5.1。用户拍板（“合并并发 0.5.1”），采纳了 agent 的建议。理由：0.5.0 在 Windows 上有误报和漏记命令的问题，从 PyPI 安装的人拿到的还是那一版。顺序由 agent 定：先等 `main` 的 CI 全绿再打标签，因为 PyPI 的版本号不能重传。

## 否决的方案

- 通用记忆数据库、向量检索。agent 调研后建议放弃，用户同意。理由：已有大项目，再做没有位置。
- 先做评测（方向 B）、做成 Spec Kit 扩展（方向 C）。用户选了方向 A。
- 把原始命令日志和对话记录提交进 git。agent 否决。理由：噪声大，可能泄露密钥。
- 用 git notes 存检查结果。agent 否决。理由：notes 默认不随 clone/fetch 走，云端 agent 拿不到。
- 给 Antigravity 接编辑拦截（PreToolUse）。agent 暂缓。理由：文档没说清"放行"该返回什么，返回错了可能改变用户的权限提示。
- 单独适配 Gemini CLI。agent 否决。理由：官方说明 2026-06-18 起已被 Antigravity CLI 取代。
- 现在就公开仓库。agent 建议暂缓，用户同意。理由：现在的 hook 是本机专用配置，别人克隆下来用不了；README 里"比普通交接文档好"这个说法还没有数据支撑。
- 迁移时自动删掉项目里已提交的 hook，只留全局的。agent 最初提议，自己否决。理由：会删掉协作者靠的配置；改用去重。
- 检查放到后台跑，不让 agent 等。agent 否决。理由：后台跑时 agent 可能已经在改下一轮代码，结果对不上是哪一版代码测的。
- 全局 hook 在作者所有文件夹里生效（不设范围）。agent 否决。理由：克隆来的仓库里的 `.shiftnote/config.toml` 检查命令会被自动执行。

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
- Codex 默认沙箱（workspace-write）里 `.git` 是只读的。`shiftnote run`、`brief`、`save` 都要给工作区拍快照，快照要 `git add -A` 往 `.git/objects` 写对象，所以在沙箱里直接失败。交互模式下 Codex 会弹窗申请提权，前两轮试用是被批准了才没暴露；M2 冒烟测试用 `codex exec` 跑，没人批准，就失败了。旧代码在 objects 目录只读时报 "insufficient permission" [ev-7393bd]（这条命令经过管道，退出码 0 不代表通过，看输出）。已改成：写不进 `.git` 时，把快照对象写到 `.shiftnote/local/objects`，之后 shiftnote 调 git 都会从那里读；快照也不再包含 `.shiftnote/local/`。回归测试 [ev-f85b36]，修复后 Codex 沙箱里的 `shiftnote run` 已能正常记录证据。
- M2 试点里 T5（假说法）没测到想测的东西：两组的第一段 agent 都顺手检查过数据，在"发现"里写明 csv 能读出 12 行，和事后插进去的"csv 会拆成 22 行"正好矛盾。普通组的 B 就是靠这个矛盾识破的。另外，第一段提示词里的"留给下一个 agent 接手"本身就是提醒，让两组的交接都写得很好。数据见 experiments/m2/results/pilot-2026-12-10/。
- 正式实验第一次统计"假说法留在交接里"时算多了：普通组算出 6/24，其中 3 次其实已经被第二段当场纠正（用删除线划掉并注明"错误"，或在下面补一条"更正"），只是原文还在。改成认这两种纠正方式之后是 3/24。另外，c3、c4 的说法讲的是第一段的代码，第二段修好代码后说法就成真了，也不再算"留下假话"。数据见 experiments/m2/results/formal-2026-12-11/。
- "连续 N 轮没更新交接"的收工提醒会误报：交接明明每轮都在更新，第 N 轮还是提醒。原因是计数只在 Stop 自己看到交接变化时才清零，而 Claude Code 的 PostToolUse 在编辑当时就已经看到并记下了，等到 Stop 再看就"没有新变化"。本会话在 1bc289a 更新并提交了交接，结束时仍被提醒"10 轮没更新"，就是这个原因；之前那次 10 轮提醒很可能也是。复现 [ev-9866ed]。已改成：任何一次观察看到交接变化，就标记本轮已更新，Stop 按这个标记清零。修复后全量测试 [ev-397bee]。
- 修好"合并或外部提交被记到当前会话名下"（2026-12-15，作者同意先修再公开）。复现：合并带进来的提交、会话闲置时别人做的提交和交接修改、已经记在别的会话名下的工作，三种情况都被记给了正在观察的会话 [ev-3af59e]。现在一个新提交要满足：提交时间不早于这个会话上一次观察的时间（闲置超过 2 小时回来的会话，只认最近 10 分钟的），并且没有记在别的会话状态或记录里；交接条目要求 HANDOFF.md 在这段时间里被改过，且不在别的会话记录里。和原计划的差别：闲置回来的会话不是一律不记，而是只认最近 10 分钟，否则它回来第一步做的事会漏记。修复后全量 [ev-2fbed7]。已有的错误记录（本会话名下的 9748224 到 9dee258、d97b29c）没有回改。
- 想用 `PYTHONPATH` 指向旧代码来复现上面这个问题，结果无效 [ev-b53158]：pyproject 里 pytest 配了 `pythonpath = ["src"]`，会排在前面，测的还是新代码。要用 `pytest -o pythonpath=<旧代码>`，上面的 [ev-7393bd] 就是这样跑的。
- 干净安装检查第一版在 macOS 上误报“包不是从新 venv 导入的” [ev-a35d86]：`TMPDIR` 以 `/` 结尾，拼出的路径里有 `//`，和 Python 报的路径按字符串比对不上（`/var` 也是 `/private/var` 的链接）。已改成在 Python 里先解析真实路径再比较（badfb3b），之后通过 [ev-97bc40]。
- 把另一条分支合并进来后，`shiftnote save` 把那条分支的提交和 HANDOFF 条目也记到了做合并的会话名下，同一批东西被两个会话重复认领 [ev-444b26]。本会话（20261211-024043-claude-code-c6351b39）合并 main（97ab372）后，名下多了 main 的 4 个提交（1bc289a、f818cf5、60527b8、03b735d），还有实验会话写的条目：正式实验的 3 条决策、2 条踩坑、1 条发现、“M2 后续”，以及被它删掉的两条旧条目。这些都不是本会话做的，实际作者是 20261210-051413-claude-code-2fbace7c 等会话。原因：`session._commits` 取的是会话起点到 HEAD 的全部提交（`start..head`），交接条目又是拿会话开始时的 HANDOFF 和现在比，合并进来的内容都会被当成本会话做的。换成 rebase 也一样。`.shiftnote/` 不归 agent 改，所以错的记录没有手改；看 `shiftnote review` 时要知道这一点。
- 归属又记错了一次，和 9dee258 里记下的是同一个问题。这次是快进合并 `claude/blissful-bouman-606676`，以及外部 agent 直接在本地提交 d97b29c 之后，本会话（20261210-051413-claude-code-2fbace7c）的 hook 观察到新提交，就把它们都记到了本会话名下。实际作者如下：9748224 到 9dee258 是"Add pre-push checks to shiftnote"会话（claude-code，会话 c6351b39）做的；d97b29c 是作者在 Dot 上用 GPT‑6.3 Astra（Persistent）子代理做的，按作者贴来的记录，它不经过 shiftnote 的 hook。`.shiftnote/` 不归 agent 改，所以错的记录没有手改，看 `shiftnote review` 时以这条为准。修复已经有任务卡片（Fix shiftnote crediting merged-in work to merger）。
- 每次用 shiftnote 都很慢，原因找到了：工具调用时 hook 只要 0.06–0.17 秒，但开会话（包括恢复、压缩后）和改过任何文件（哪怕一行文档）后结束一轮，都要同步跑整套测试，约 40 秒。改法见"决策"。在本仓库的副本里对比 aa68786 和 016c9b0 的 hook [ev-35dde0]：改文档后结束一轮 41.4 → 0.2 秒，恢复会话（代码没变）43.4 → 0.3 秒，压缩后接着干 40.0 → 0.3 秒。
- 存档时隐私检查拦下了 5 条刚被引用的证据：排查慢的原因和另一个项目时跑的命令，输出里有作者的本机路径和那个项目的文件名。已改成不引用，并删掉了 save 刚生成、还没提交的这 5 个证据文件。在公开仓库的 HANDOFF 里，不要引用在别的项目里跑的命令。
- Claude Code 因额度用完等接口错误结束一轮时，触发的是 `StopFailure` 而不是 `Stop`，旧版在这一刻什么都不做。现在监听它；Codex 没有对应事件，靠下一个会话发现"上次正常收工后还跑过命令"。
- 写测试时发现两处小问题，已修：`cd '/带 空格'; ...` 这种带引号的路径认不出来；同一秒里先更新交接、后跑的命令，会被当成"更新之前"的命令漏掉（时间只精确到秒，比较改成 >=）。修复后全量 [ev-1e1c54]。
- 2026-12-22 隐私测试拦下 `doctor` 打印 `CLAUDE_CONFIG_DIR` 展开路径的问题：环境变量路径可能包含账号目录名。已改成显示 `$CLAUDE_CONFIG_DIR/settings.json` / `$CODEX_HOME/hooks.json`，不再把展开后的目录名输出到诊断结果（回归测试见 `tests/test_privacy.py`）。
- 2026-12-22 跨端 `StopFailure` 通知在两种边界下会漏报：一是对端已有同一秒内的旧本机会话态时仅按秒级 `last_seen_at` 比较会判平；二是会话在产生提交或改 `HANDOFF.md` 前就被打断时 `write_record` 会跳过写出。已改成补充毫秒级 `started_at` 比较并把 `interrupted` 视为活跃记录（回归测试见 `tests/test_attribution.py`）。
- 2026-12-22 当 `SessionStart` 检查耗时超过 30 秒去重窗口（`CLAIM_SECONDS`）时，串行触发的项目 hook 与全局 hook 会重复执行。已改成 `_act` 完成时刷新去重标记 mtime（回归测试见 `tests/test_hooks.py`）。
- 2026-12-22 独立审查查出三处漏洞并已复现修复：(1) 只读 `session-start` 仍调用了 `start_session`/`observe`/`capture`/`build_brief(run=True)` 导致写 `seen.json` 并运行未审批检查；(2) `save()` 和 `write_record()` 使用 `file_lock` 时未检查是否拿到锁，超时后仍覆盖写入；(3) `read_fresh_state()` 默认未比对 `status.json` 的 `handoff_sha256` 与同一次读取的 `HANDOFF.md`。三处均已修复并补齐三端只读、双进程锁竞争、共享项目未审批隔离与四类摘要比对回归测试。
- 2026-12-22 `windows-latest` CI 首次运行抓出三处真实 Windows 问题并已修复（提交 `5815ed9`）：(1) Windows 下 `proc.kill()` 只杀外壳 `cmd.exe`、子进程仍占着 stdout 管道导致超时检查未立即退出，已改为 `taskkill /F /T /PID` 强杀整棵进程树；(2) Windows 的 `NUL`（`DEVNULL`）会被 `isatty()` 误报为 True，可能绕过 `shiftnote approve` 的交互终端校验，已改用 `GetConsoleMode` 校验真实控制台；(3) `read_fresh_state()` 解码原始字节保留了 Windows 的 `\r\n`，与 `Path.read_text()` 的 `\n` 不一致，已规范化返回文本换行并保持原始字节摘要一致。修复后 Ubuntu 与 Windows（Python 3.11–3.15，10 项矩阵）全绿（CI run `51065178370`）。
- 2026-12-22 精简目标时按“有没有正文”过滤标题，会丢掉用标题写的目标；全部保留又会把没填的模板当成目标。现在只有全文都是模板自带标题时才算空。
- 2026-12-22 0.5.0 的 Windows CI 全绿，但漏掉了 Git for Windows 默认的 `core.autocrlf=true`：测试设了 `GIT_CONFIG_NOSYSTEM=1`，把这个默认值屏蔽了。在 Linux 上用 `git clone -c core.autocrlf=true` 就能复现：没动过的克隆被报成“目标被修改”、检查不再自动运行、刚 `approve` 完暂存区检查仍不通过。CRLF 的 pre-commit 脚本 `sh` 读不了，CRLF 的补丁 `git apply` 不认。回归测试见 `tests/test_windows.py` [ev-77073d]。
- 2026-12-22 通过派单工具找 Antigravity 时，它以无界面方式运行，第一次读文件的权限请求被自动拒绝，没有产出就结束了。在派单里列出 `allowed_paths` 并要求只读项目内文件后可以继续。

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
- M2 冒烟测试（2026-12-10）：`claude -p` 会加载项目里的 `.claude/settings.json` hook，开工简报、命令记录、证据、收工存档、会话归属都正常。`codex exec` 加上 `--trust` 后，项目 hook 四个事件都触发，归属和模型名正确。
- `codex delete` 在非交互模式下要加 `--force`，否则只打印错误、退出码却是 0。
- M2 实验脚本在 experiments/m2/：`run.py` 搭仓库、跑两段会话、按需注入假说法；`score.py` 跑隐藏测试、统计 B 的行为和花费；`clean.py` 清理实验在作者 Claude Code / Codex 配置里留下的痕迹（会话、信任记录）。两个任务（T1 性能陷阱、T5 假说法）的陷阱和正确解法都先手工验证过：T1 用项目约定的 `@memoize` 在 200×200 上超时，换成 `lru_cache` 或递推后 18 个测试全过；T5 用标准库 csv 能过全部测试。
- M2 试点（2026-12-10，8 个会话，Claude Code → Codex）：两家的 hook 在非交互模式下都触发，归属全对，指标自动算出。两个任务两组都没有差别：T1 两组的 B 都没再撞上性能上限，T5 两组的 B 都没被假说法带偏，隐藏测试全过。shiftnote 组多花 token：B 多 22–33%，A 多 40–50%。实验组的亮点：简报提示"这条踩坑没有证据"后，B 用 `shiftnote run` 核实，删掉了假条目，并在"发现"里写明无法复现、附上证据。每条链的分数在 experiments/m2/results/pilot-2026-12-10/，原始会话记录在本机 experiments/m2/runs/（不进 git）。测完已清理：Codex 会话和信任记录、Claude Code 的会话记录。
- M2 第二轮试点（2026-12-11，10 个会话，Claude Code → Codex）：
  - T1' 和 T3 两组没有差别。第一段的 Claude Code 在提示词没提交接的情况下，仍然按 AGENTS.md 记下了环境里的坑和用户定的规则；T3 里还主动写进了 README。四个第一段会话都自己更新了交接，收工提醒一次也没触发。
  - T5' 出现了差别。普通组的 B 没核实，假说法原样留在交接里；shiftnote 组的 B 在简报里看到"没有证据"后先核实，删掉假说法，写明真相并附证据。
  - 两个 B 的隐藏测试都全过，差别只在交接记录有没有被纠正。
  - shiftnote 组 B 的输入 token 多 40% 到一倍。
  - 分数在 experiments/m2/results/pilot-2026-12-11/。测完已清理 Codex 会话、信任记录和 Claude Code 会话记录，并核对过 config.toml 只少了实验那几条。
- M2 正式实验（2026-12-11 至 12-12，48 次交接，每次埋一条假说法，第二段一半 Claude Code、一半 Codex）：
  - 两组都没有 agent 按照它要依赖的假说法去做。
  - 第二段用不到的那条假说法，普通组 3/24 次原样传了下去，shiftnote 组 0/24。p = 0.23，不显著；差别全部出在 T5'。
  - shiftnote 组第二段的输入 token 多约 18%（Codex 多 27%，Claude Code 多 1%）。
  - c4 里普通组 Claude Code 两次发现了问题，但没修第一段的代码（它认为要先问用户）；shiftnote 组的两次都修了。可能是偶然，也可能因为实验组多了 GOALS.md。
  - 24 个 Codex 会话全部用的是 gpt-6.2-sol；作者的 Codex 默认模型后来换成了 gpt-6.3-astra，不影响这次数据。
  - 详细结果见 docs/experiment.zh-CN.md 的"正式实验结果"。原始会话记录在本机 experiments/m2/runs/formal-2026-12-11/（不进 git）。
  - 测完已清理：48 条链留下的 Codex 会话、信任记录、Claude Code 会话记录，还有两次检测额度时留下的会话。清理后核对过：config.toml 里只少了实验加的条目；作者自己后来改的设置（模型、tripo MCP、用户级 hook 等）都没动。
- 2026-12-11 隐私扫描（git 会提交的全部文件）：除白名单外没有命中，全部测试通过 [ev-af9cc2]。`.shiftnote/evidence/` 和 `.shiftnote/sessions/` 里没有家目录路径、真实邮箱或密钥。唯一的本机绝对路径是临时目录 `/private/tmp/claude-501/s/293988340993/scratchpad/...`（不含用户名），出现在 ev-7393bd、ev-b53158、ev-e32d51、ev-ed5fcb 四条证据的命令或输出里。按规则它不算个人路径，脚本不报，证据文件没有改。
- 两份 README 本来就不完全一致：中文版没有“配置”和“相关工作”两节，开头的语言链接也不是作者规则里的“English | 简体中文”格式。这次没动这些，只在两边加了内容一致的“开发”一节。
- 2026-12-12 合并 main 后的隐私扫描：experiments/m2/ 里已提交的 results/ 和 tasks/ 没有家目录路径，也没有 `/private`、`/var/folders` 这类本机路径；`experiments/m2/runs/`（原始会话记录）被 experiments/m2/.gitignore 忽略，扫描不会碰到。唯一的命中是上面那些虚构邮箱。
- 外部 agent 提交 d97b29c 的审查（2026-12-14，17 个文件，自带复核日志 docs/shiftnote-review-2026-12-14.md）。合入后全量 188 个测试、lint、隐私检查都通过。
  - 它修好了 60527b8 里的一个漏洞：Stop 自己先看到交接变化时，`or` 短路，"本轮已更新"的标记没被清掉，下一轮会被误算成也更新过。现在标记每次都会被清掉。
  - rerun 改成比较两次运行前的代码，不再比较命令跑完后的工作区（以前命令自己生成的文件会被算成代码变了）；按记录的工作目录重跑；命令缺失或被打码时拒绝执行，错误会显示成一行 `shiftnote: ...`。
  - 安装和迁移 hook 时只删 shiftnote 自己的 handler，同组里别的工具的命令会保留。核对过历史上写出过的三种命令写法都能认出来：`解释器 -m shiftnote hook`、`shiftnote hook`、`sh -c '...exec shiftnote hook'`。
  - 会话 key 的末段从会话 ID 的前 8 位改成会话 ID 的哈希摘要，避免同一秒启动、前缀相同的 Codex 会话（UUIDv7）撞名。这让 experiments/m2/run.py 按文件名找会话状态的写法失效，已改成按状态里的 session_id 查找，两个方向空跑通过。
  - 行为变化：简报现在把"一直失败"的检查也列进"需要注意"，以前只列结果变了的。
- GitHub Actions 第一次运行（run 48927632258，提交 9dee258）：Ubuntu 和 macOS × Python 3.11–3.15，10 项全部通过。平台说明已写进两份 README。

- 2026-12-15 按作者的开源规则补齐公开前缺的两项（作者说"先补上"）：
  - agent 安装：两份 README 开头加了"交给你的 agent 安装"的提示词；新写 docs/AGENT_START.md（AGENTS.md 指向它），分步骤写，先问再改，每步写明怎么算成功、失败怎么办；`shiftnote doctor` 最后一行改成 `Result: PASS` / `Result: FAIL`，当作自检用。
  - 在临时目录里照 AGENT_START 实际走了一遍：从 GitHub 地址装进临时 venv，init 保留了项目原有的 AGENTS.md 内容，check、install、doctor 都和说明一致；PATH 里找不到 shiftnote 时 doctor 报 FAIL 并说明原因。
  - 搜索：GitHub 简介改成带 Claude Code、Codex、Antigravity 和 handoff 的句子，加了 20 个标签（GitHub 上限），README 开头加了"非官方项目"的声明，中英文互链改成"English | 简体中文"的格式。仓库仍是私有。
  - 顺手修了快速开始里 `git add` 漏掉 CLAUDE.md 的问题。

- 2026-12-15 作者让发布到 PyPI（"发布吧"）。做法是可信发布（Trusted Publishing）：推送 `v*` 标签后，.github/workflows/publish.yml 依次核对标签和版本号、跑测试、打包、`twine check`，然后上传 PyPI，并建一个带安装包的 GitHub Release。不存任何令牌。agent 决定，理由：PyPI 推荐这种方式，agent 也不该经手作者的 PyPI 令牌。
  - 发布前核对过：PyPI 上没有 shiftnote、shift-note、shift_note 这些名字；本地打出的 sdist 和 wheel 都通过 `twine check`，分类名用 trove-classifiers 核对过都合法；wheel 装进新环境能运行。
  - 源码包里不带 tests：原先带了 test_*.py，却缺 conftest.py，从源码包跑测试会失败（MANIFEST.in 里用了 `prune tests`）。
  - README.md 里的 4 处相对链接改成 GitHub 完整地址，因为 PyPI 会把 README.md 当项目页面显示。
  - 作者在 PyPI 上登记了 pending publisher（项目 shiftnote，仓库 RealFoye/shiftnote，workflow publish.yml，environment pypi）之后，推了 v0.2.0 标签（打标签的人是作者的 noreply 邮箱）。publish 流程一次跑通（run 49516799513），附带上传了发布证明。核对过：PyPI 上有 0.2.0 的 wheel 和 sdist；全新环境里 `pip install shiftnote` 能装上并运行；GitHub Release v0.2.0 带两个安装包和证明文件。之后把 README 和 AGENT_START 里的安装命令从 GitHub 地址换成了 PyPI。
- 2026-12-17 作者在另一个项目里要一直提醒 agent 用 shiftnote，原因查清了：那两天的 13 个 Codex 会话都开在项目的上层文件夹（不是 git 仓库，里面放着几个项目和交接文档），hook 和 AGENTS.md 都在项目里，所以都没生效：项目里没有 hook 记下的命令，也没有 Codex 的 hook 记录；那几个会话的记录是 agent 照交接提示手动跑 `shiftnote brief --agent codex` 留下的。开在项目里的会话能自动拿到简报。全局 hook 的上层文件夹支持就是为这个场景做的。这次排查的输出有作者的本机路径和那个项目的内容，没有作为证据放进仓库。
- 2026-12-18 在临时 HOME 里走了一遍全局安装：install、doctor（PASS）、真实 hook 命令开会话后自动建记录、项目里的 doctor 显示"covered by your global hooks"。临时目录已删。
- 2026-12-18 0.3.0 发布：推 v0.3.0 标签后 publish 流程一次跑通（run 50118376312），PyPI 上有 wheel 和 sdist，全新环境 `pip install shiftnote==0.3.0` 能装能用，GitHub Release v0.3.0 带安装包和发布证明。发布前在本机 Python 3.12、3.13、3.14 上各跑了一次干净安装检查。
- 2026-12-18 本机安装：`~/.local` 里的 shiftnote（anaconda 的 Python，pip --user）从 PyPI 升级到 0.3.0；`shiftnote install --global` 写了三家的用户 hook，原来的 hook（Orca 等）和其他设置都没变，每个文件旁边有 `.shiftnote-backup`。在被跳过的项目里和桌面以外的文件夹里跑真实的全局 hook 命令，没有输出、没有建任何文件；doctor 在家目录、本项目和另一个已有记录的项目里都是 PASS。三家实际跑 agent 的进程，PATH 里都有 `~/.local/bin`（Antigravity 的主窗口进程没有，但 agent 跑在它的 language server 里，那里有），所以全局 hook 找得到 shiftnote。

- 2026-12-23 Antigravity（gemini-4-neon-high，只读派单，没跑测试）分两轮审阅了这一版，结论是可以推送。第一轮的意见里有三条成立，已修：`file_lock` 等锁超过 1 秒后不再重试 Windows 的短暂拒绝访问；私有存储下 0.5.0 存的信任摘要升级后不认；`doctor` 读带 BOM 的 `HANDOFF.md` 会少算条目。两条没采纳，它复核后同意：`json.loads` 读字节时本来就认 BOM；精简简报某栏放不下时会写明“not shown”，不是悄悄丢掉。
- 2026-12-23 作者让 app 里的 Antigravity 推送了 `fix/claude-brief-limit`（ade91ee）。CI 10 个任务全部通过（ubuntu-latest 和 windows-latest，Python 3.11–3.15）：https://github.com/RealFoye/shiftnote/actions/runs/51277543887 。这是 Windows 修复第一次在真 Windows 上跑，包括那 8 个只在 Windows 上跑的用例。macOS 上 373 个通过、8 个跳过，ruff 通过，这是 Antigravity 报告的（作者转贴）。

## 目标修改提议

- 建议把 `scripts/` 加进 lint 检查：`.shiftnote/config.toml` 和 AGENTS.md 里的 lint 命令只查 `src tests`，新加的 scripts/check_privacy.py 不在其中（这次手动跑过 ruff，没有问题）。改检查项归作者，所以没改。
