# shiftnote

**A shared handoff record for projects that move between coding agents such as Claude Code, Codex and Antigravity. Claims point to recorded evidence, dead ends without it are flagged, and every entry shows which agent and which model wrote it.**

English | [简体中文](https://github.com/RealFoye/shiftnote/blob/main/README.zh-CN.md)

An unofficial project, not affiliated with Anthropic, OpenAI or Google.

A project now passes between Claude Code, Codex and Antigravity, and between Claude, GPT and Gemini models. Every agent can read the project folder. What none of them can see is what happened in the others' conversations:

- **What was tried.** The next agent repeats the experiment that already failed.
- **What was decided and ruled out**, including what the user settled in chat ("no Redis", "SQLite is fine").
- **Whether a claim holds.** "Tried bcrypt, too slow": is that true? On what code?
- **Who did what.** Which agent and which model made a change, agreed to something or rejected it. A human reviewer can't tell.

Reminding every agent to "write a handoff note" by hand doesn't last, so shiftnote does it automatically through each agent's hooks. Install it once on your computer and every project in the folders you name is covered: no setup per project, nothing to tell the agent.

## Install it with your agent

Copy this to Claude Code, Codex, Antigravity or another coding agent (works for both native single-machine setups and isolated environments such as containers, VMs, remote workspaces, or Cage):

```text
Set up (or upgrade) shiftnote (https://github.com/RealFoye/shiftnote) in this environment.
First read docs/AGENT_START.md in that repository and follow it step by step.
Before you install or change anything, ask me what it asks you to ask, preview global changes with --dry-run, and tell me your plan.
When you're done, run `shiftnote doctor` (or `shiftnote doctor --agent <agent>` for a single agent),
tell me whether it says PASS, and tell me what changed, where shiftnote is installed, and what to try first.
```

The agent's instructions are in [docs/AGENT_START.md](https://github.com/RealFoye/shiftnote/blob/main/docs/AGENT_START.md). To install it yourself, see [Quick start](#quick-start).

## How it works

| | What | Where | Written by |
|---|---|---|---|
| **Record** | Decisions (and who made them), rejected options, dead ends, findings, blockers, next steps | `HANDOFF.md` | agents, prompted by hooks |
| **Evidence** | Commands with their exit code, output, the commit they ran on, and a patch of any uncommitted changes | `.shiftnote/evidence/` | the tool |
| **Attribution** | Per session: agent, model(s), commits, handoff entries added or removed | `.shiftnote/sessions/` | the tool |
| **Progress** | Check results tied to a commit, re-run by the next agent | `.shiftnote/status.json` | the tool |
| **Rules and goals** | How to build and test; what the project is for | `AGENTS.md`, `GOALS.md` | humans |

What the hooks do automatically:

- **Session start:** the agent gets a brief. It re-runs the checks, compares them with the last save, shows the record with the author and evidence of each entry, and flags anything suspicious. A session that resumes with the code as it left it, or carries on after its context was compacted, skips the re-run: there is no handoff to verify.
- **Long records:** Claude Code cuts hook output over 10,000 characters down to a short preview. When a brief is longer than that, Claude Code gets a condensed one instead (8,000 characters at most). It opens by telling the agent where the complete record is and that it must read it before starting work. Then come the goals, latest progress, decisions (the user's first), rejected options, dead ends, blockers, next steps and latest check results. Shortened entries are marked, headings say how many entries are shown, and each entry keeps up to four evidence IDs, with `local only` on those not yet saved with the project. No model is called, the record itself is never changed, and `shiftnote brief` still prints everything.
- **Every shell command** is logged locally with its exit code and output tail. When `HANDOFF.md` cites a logged command's ID, the next save turns it into evidence in the repo. Commands nobody cites never leave the machine.
- **Before the agent stops:** it is asked once to update `HANDOFF.md`. This happens when it committed work without doing so, or every 10 turns, so decisions made purely in conversation are kept too. The reminder lists the commands it ran, so it can cite them. If the turn committed work, the checks run and their result is saved with that commit. Edits not yet committed wait for their commit, so ordinary turns end without running the test suite.
- **Cut off mid-work:** when a turn ends on an error such as a usage limit (Claude Code and Antigravity report it), or a session stops mid-turn without a word (Codex), the next session's brief says its last steps may be missing from `HANDOFF.md` and lists the commands it ran after its last update. Switching to another agent when one runs out of quota loses less.
- **Attribution:** whenever an agent's hook fires, the handoff entries and commits that appeared since any session last looked are credited to that session, as long as they could be its work: they appeared while it was at work, and no other session's record already claims them. Agents working side by side don't take each other's credit. Changes made before a session starts (say, by you), work done while it sat idle, and commits a merge brings in are credited to no one, or stay with the session that made them. Agents never sign their own work; git commits stay authored by you.

## What the next agent sees

From `examples/demo.sh`. Claude Code tries bcrypt, records the decisions, and stops. Codex starts with this brief (shortened):

```
## Recent sessions (`shiftnote review` for details)
- 2026-12-10 04:44 · claude-code (claude-opus-5-5) · 1 commit(s) · +1 decisions · +1 rejected · +1 dead ends

### Rejected (don't redo these without a new reason)
- Redis session cache: rejected by the user, no extra services.
  [by claude-code (claude-opus-5-5), 2026-12-10]
### Dead ends (check the evidence before retrying)
- bcrypt cost 14: too slow for the 300 ms budget [ev-bc1e60]. Reverted.
  [by claude-code (claude-opus-5-5), 2026-12-10]
  [ev-bc1e60: `BCRYPT_COST=14 python3 bench.py` -> exit 1 ("1.21 s per login, budget is 0.30 s") on 6c077ba, ...]
### Decisions
- SQLite, not Postgres: the user's call, it runs on one machine.
  [by claude-code (claude-opus-5-5), 2026-12-10]
```

Codex then writes "argon2id: also slow" without running anything. The human's `shiftnote review` shows each session separately and flags that entry:

```
## 2026-12-10 04:44–04:44 · codex (gpt-5.2-codex)
### Dead ends
- argon2id: also slow.
### Check these
- Dead end without evidence: argon2id: also slow.
```

The brief also flags these:

- **CONTRADICTED**: a check passed at the last save but fails now on the same code.
- **REGRESSED**: a check passed at the last save and fails now after the code changed.
- **UNAVAILABLE**: a check command or runtime is missing/incompatible in this environment (distinct from a test failure or an OS-`skipped` check).
- **Unsaved commits**: work committed after the last save.
- **Handoff digest mismatch**: `HANDOFF.md` differs from the digest recorded in `.shiftnote/status.json` (may be a normal unsaved edit or a shared-mount cache delay).
- **Concurrent save conflicts**: preserved snapshots under `.shiftnote/conflicts/` when two environments saved concurrently or a save lock timed out.
- **Cited evidence that doesn't exist.**
- **Removed entries**: handoff entries the previous session deleted.
- **Pending proposals**: goal changes waiting for the user.

`shiftnote rerun <id>` replays the command from its recorded directory and compares exit codes separately from the two pre-run code snapshots. Only rerun commands you trust. A matching exit code doesn’t mean the code matched. If the original dirty snapshot isn’t available, the code comparison is `unknown`. For older records without a directory, rerun warns and uses the current directory. If the recorded directory is gone or the command has been redacted, record a fresh run instead.

## Quick start

Requires Python 3.11+ and git. No other dependencies.

### Once for all your projects

```bash
pipx install shiftnote          # or: pip install --user shiftnote (upgrade: pipx upgrade shiftnote)
shiftnote install --global --folder ~/Projects   # --lang zh for Chinese templates
```

This writes hooks into each agent's user settings (`~/.claude/settings.json`, `~/.codex/hooks.json`, `~/.gemini/config/hooks.json`, keeping a backup of each) and your choices into `~/.config/shiftnote/config.toml`. From then on, in every git project inside the folders you named:

- The first agent session there sets up the record: `GOALS.md`, `HANDOFF.md`, `.shiftnote/` and a block in `AGENTS.md`. The brief tells the agent, so it tells you. The test command shiftnote guesses runs when work is committed, not at every session start.
- Every session gets the brief, its commands are recorded, and its stops are handled. Nothing to install per project.
- A session opened in a folder above a project, say one holding several projects and your notes, gets that project's brief and is followed into the project it works in.

Projects outside those folders are left alone, and so are those inside a folder you skip with `--exclude DIR`, such as clones of other people's repositories: a global hook never runs the checks of a repository you just cloned from someone else, unless you put it in your folders. Codex asks you once to trust the new hooks in `/hooks`. Use `--dry-run` to preview changes without writing, `--add-folder DIR` to add folders without replacing existing ones, `shiftnote install <agent> --global --remove` to remove hooks for a single agent while keeping shared settings, or `shiftnote install --global --remove` to undo all global hooks. Global hooks need shiftnote 0.3.0 or later on PATH; `--dry-run`, `--add-folder`, `--storage private`, `--env`, `doctor --agent`, and safe single-agent removal need 0.4.0 or later; native Windows hook support needs 0.5.0 or later.

### Isolated environments (optional: containers, VMs, remote workspaces, or Cage)

If you run one agent inside an isolated Linux environment (such as a container, VM, remote workspace, or Cage) and other agents natively on your host over a shared git repository:

- Install shiftnote 0.4.0+ independently inside each environment (with that environment's own Python 3.11+ on PATH), and configure hooks only for the agent(s) running there.
- Use `--storage private` so raw hook payloads, command logs, temporary session states, and fallback snapshot objects stay in each environment's own state directory (`~/.local/state/shiftnote/`) instead of `.shiftnote/local/` inside the shared directory. Shared handoff records (`HANDOFF.md`, `GOALS.md`, `.shiftnote/status.json`, `sessions/`, and cited `evidence/`) still live in the repo.
- Preview before writing with `--dry-run` (in a cloned shiftnote repo, [scripts/install_agent_global.sh](https://github.com/RealFoye/shiftnote/blob/main/scripts/install_agent_global.sh) wraps the same preview-first flow):

```bash
# Inside the isolated environment, at the shared git repository root:
ROOT="$(git rev-parse --show-toplevel)"
shiftnote install claude-code --global --folder "$ROOT" --no-create --storage private --dry-run
# After reviewing the preview, drop --dry-run (optionally add --env <label> to tag sessions):
shiftnote install claude-code --global --folder "$ROOT" --no-create --storage private
shiftnote doctor --agent claude-code
```

`CLAUDE_CONFIG_DIR` and `CODEX_HOME` are respected when set, and only that active config file is modified. In `--storage private` mode, hooks read the shared handoff record immediately and trust unlocked projects initialized or installed on this machine; if `.shiftnote/config.toml` is new or modified by another environment, hooks skip running check commands automatically and instruct the agent to show them to you in chat and run `shiftnote check` once you confirm (projects with `[goals] lock = true` or an existing `.shiftnote/approved.json` continue to require interactive `shiftnote approve`). Read-only sessions (`permission_mode = "plan"`, `read_only = true`, or `SHIFTNOTE_READ_ONLY=1`) read the brief without running checks or writing to the repository. Native and isolated Claude Code sessions both appear under the `claude-code` role in `shiftnote review`, and can be filtered with `--env <os-or-label>` (older records without environment metadata show `env: unknown`). If a non-interactive invocation does not trigger hooks, fall back to the manual protocol: `shiftnote brief --agent <tool> --model <model>`, update `HANDOFF.md`, record key commands with `shiftnote run -- <cmd>`, and finish with `shiftnote save`.

To roll back a single environment's global hooks without touching project records or other agents, run `shiftnote install <agent> --global --remove` (or restore the `.shiftnote-backup` copy next to the agent's settings file).

### One project, for everyone who works on it

Project hooks are committed with the project, so collaborators get them too:

```bash
cd your-project
shiftnote init                  # --lang zh for Chinese templates
```

Then install the hooks for each agent you use:

```bash
shiftnote install claude-code   # .claude/settings.json
shiftnote install codex         # .codex/hooks.json; then trust the hooks with /hooks in Codex
shiftnote install antigravity   # .agents/hooks.json
```

Commit these files, so everyone who works on the project gets the hooks:

```bash
git add AGENTS.md CLAUDE.md GOALS.md HANDOFF.md .shiftnote .claude/settings.json .codex/hooks.json .agents/hooks.json
```

The committed hooks look for `shiftnote` on PATH, then in the project's `.venv`. A collaborator who hasn't installed shiftnote gets no hook errors; the hooks simply do nothing until it is installed.

After that, each person sets things up once, and the hooks load by themselves from then on:

| Agent | One-time step per person |
|---|---|
| all | install shiftnote (`pip install ...` above) |
| Claude Code | trust the folder when Claude Code first opens it |
| Codex | trust the project, then trust the shiftnote hooks in `/hooks`; Codex asks again whenever the hooks change |
| Antigravity | none needed in our runs |

Project hooks and global hooks can both be installed: each event is handled once, by whichever hook gets it first.

Run `shiftnote doctor` to check the setup. It reports what is missing and whether each agent's hooks have actually fired on this machine, for example that Codex is skipping hooks it hasn't been told to trust yet. Outside a project, it checks the global hooks.

Other agents (Cursor and so on) follow the protocol block that `init` writes into `AGENTS.md`. They identify themselves with `shiftnote brief --agent cursor --model gpt-5.2` and record evidence with `shiftnote run -- <command>`.

## Commands

| Command | What it does |
|---|---|
| `shiftnote init [--lang en\|zh]` | Create `GOALS.md`, `HANDOFF.md`, `.shiftnote/config.toml`, and the protocol block in `AGENTS.md` |
| `shiftnote brief [--agent A --model M]` | Start a session: verify the record and print what the agent needs to know |
| `shiftnote run -- <command>` | Run a command and record the result as evidence; prints an evidence ID |
| `shiftnote rerun <id>` | Re-run the command behind an evidence ID and compare the result |
| `shiftnote save` | Keep cited evidence, record check results and this session's attribution |
| `shiftnote review [--agent NAME] [--model NAME] [--env ENV] [--last N] [--since DATE]` | Who did what, session by session. `--agent` and `--model` match recorded names exactly; `--env` matches OS, label, or `unknown`. |
| `shiftnote install claude-code\|codex\|antigravity\|git-hook` | Install hooks in this project (`--local`: this machine only, not for committing) |
| `shiftnote install [AGENT] --global --folder DIR [--add-folder DIR] [--exclude DIR] [--storage repo\|private] [--env LABEL] [--dry-run] [--lang zh] [--no-create]` | Install hooks once in user settings for projects inside DIR. `--remove` undoes one agent (keeping shared config) or all agents |
| `shiftnote doctor [--agent AGENT]` | Check the setup, config source, scope, handoff readability, and whether hooks fired in this environment |
| `shiftnote check` | Run every configured check once, including brief-only checks, and verify the goal lock if on. Non-zero exit on problems, for CI. |
| `shiftnote approve -m "why"` | Humans only, goal lock: approve goal changes. Refuses to run without an interactive terminal |

Filtering `shiftnote review` by agent, model, or runtime environment:

```bash
shiftnote review --agent codex                          # exact match on the recorded agent name
shiftnote review --model gpt-5.2                        # exact match on any model recorded in a session
shiftnote review --agent claude-code --env linux        # filter by runtime OS or explicit --env label
shiftnote review --env unknown                          # legacy sessions recorded without runtime metadata
shiftnote review --agent claude-code --last 5           # latest 5 sessions from claude-code
shiftnote review --agent codex --model gpt-5.2 --since 2026-12-01  # combine agent, model and date filters
shiftnote review --agent cursor --since 2026-12-01      # also works with custom agent names
```

`--agent` matches the recorded agent name exactly (including built-in names like `claude-code`, `codex`, `antigravity`, and custom names passed to `brief` or `save`). `--model` matches any model recorded in a session by its exact full name (case-sensitive). `--env` matches the recorded OS (`macos`, `linux`, `windows`), an explicit user-chosen `--env` label, or `unknown` for legacy records without runtime metadata (shiftnote never guesses a label such as Cage from Linux). `--agent`, `--model`, `--env` and `--since` filter sessions before `--last` is applied. Use a positive integer for `--last` and a calendar date in `YYYY-MM-DD` format for `--since` (inclusive, UTC).

## Agent support

Checked against each agent's hook documentation, then run for real with all three on 2026-12-10. That first run found five problems, all fixed; a second round to confirm the fixes is next.

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Brief at session start | yes; condensed when over 10,000 characters | yes | yes |
| Shell commands recorded | yes, with exit codes | yes; the hook gives only output, so the exit code is looked up in Codex's session log (best effort) | yes, with exit codes and output |
| Model name | from SessionStart or the transcript | in every hook | in every hook |
| Handoff reminder before stopping | yes | yes | yes |
| Guards `.shiftnote/` (and goal files when locked) from edits | yes | yes (`apply_patch`) | not yet |
| Read-only sessions (`read_only`, `plan`, or `SHIFTNOTE_READ_ONLY=1`) | zero-write brief that asks only to read, verify and report; no checks run, no stop block | same | same |
| Turn cut off by an error, e.g. a usage limit | yes (`StopFailure`) | no hook event; the next brief notices the unfinished turn | yes (`Stop` with an error reason) |
| Global hooks, once for all projects | `~/.claude/settings.json` (`$CLAUDE_CONFIG_DIR` respected) | `~/.codex/hooks.json` (`$CODEX_HOME` respected), trusted once in `/hooks` | `~/.gemini/config/hooks.json` |

Global hooks (v0.3), isolated-environment support, private local storage, and read-only zero-write hooks (v0.4), and native Windows hooks/CLI compatibility (v0.5) pass the automated test suite (including `windows-latest` CI), while end-to-end verification inside every real agent app — especially real Windows desktop/CLI clients — is pending. For Windows installs, [docs/AGENT_START.md](https://github.com/RealFoye/shiftnote/blob/main/docs/AGENT_START.md) guides the agent to verify each local app's actual config path and shell on the user's machine.

## Configuration

```toml
# .shiftnote/config.toml
[[check]]
name = "tests"
run = "python3 -m pytest -q"
# timeout = 300, when = ["brief", "save"]; use ["save"] for slow checks
# os = ["macos", "linux"]      # optional: restrict an OS-specific check so other OSes skip it cleanly

[handoff]
require_update = "on-commit"   # or "on-change" / "never"
remind_after_turns = 10        # 0 = off

[goals]
lock = false                   # true: GOALS.md, checks and [protect] files need `shiftnote approve`

[protect]
files = []                     # with the lock on: e.g. ["tests/acceptance/*"]
```

Checks that a global hook guessed when it set up a project have `when = ["save"]`: they run when work is committed, not at every session start. Add `"brief"` once you've checked the command.

Your own settings, written by `shiftnote install --global`:

```toml
# ~/.config/shiftnote/config.toml
[global]
folders = ["~/Projects"]       # global hooks act only on projects in here
create = true                  # new git projects here get a record when a session starts
exclude = []                   # projects or folders in there to leave alone
lang = "en"                    # templates for new records: "en" or "zh"
# local_storage = "private"    # optional: keep raw hook logs/state in ~/.local/state/shiftnote/ instead of .shiftnote/local/
# env_label = "isolated"       # optional: explicit label shown in sessions and review (never auto-guessed)
```

The **goal lock** is optional. With it on, agents can only *propose* goal changes. Editing `GOALS.md`, the checks, or a protected test (weakening a test to make it pass) is flagged until a human approves it.

## Privacy

- By default, raw command logs, hook payloads, and temporary session state stay in `.shiftnote/local/`, which is git-ignored.
- With `--storage private` (`local_storage = "private"`), those raw machine-local files move out of the repository into each environment's own `~/.local/state/shiftnote/repos/` directory so a shared mounted directory never exposes raw logs or payloads across environments (only the non-sensitive `seen.json` baseline remains in `.shiftnote/local/` for attribution).
- Only evidence that `HANDOFF.md` cites, or that you record with `shiftnote run`, goes into the repo.
- Common credential formats are redacted from commands and output before they are written.
- Per-environment hook receipts (`~/.local/state/shiftnote/receipts/`) and global session indexes (`~/.local/state/shiftnote/sessions/`) stay on this machine only and store no prompts, full payloads, account names, or credentials. `shiftnote doctor` displays env-var config paths as `$CLAUDE_CONFIG_DIR/settings.json` / `$CODEX_HOME/hooks.json` rather than printing expanded account directory names.
- Still, review `.shiftnote/evidence/` before pushing a public repository.

## What it is not

- **Not a memory database:** no server, index or embeddings. See [ai-memory](https://github.com/akitaonrails/ai-memory), [agentmemory](https://github.com/rohitg00/agentmemory) or [Beads](https://github.com/steveyegge/beads).
- **Not a spec workflow:** see [Spec Kit](https://github.com/github/spec-kit).
- **Not a sandbox:** it makes silent drift visible. It can't stop a determined agent.
- **Not a judge of code quality.**

## Status

Alpha (v0.5).

**Real agents.** Two rounds in real Claude Code, Codex and Antigravity sessions found and fixed eight problems, and the second round confirmed the first round's fixes. Setting up the experiment below found one more: shiftnote failed inside Codex's sandbox, where `.git` is read-only. That is fixed too.

**Is it better than a plain handoff file?** We compared it with a plain `HANDOFF.md` that has the same sections and the same instructions in `AGENTS.md`, without shiftnote's evidence, attribution, brief or hooks. The design, both pilots and all the results are in [docs/experiment.zh-CN.md](https://github.com/RealFoye/shiftnote/blob/main/docs/experiment.zh-CN.md) (in Chinese).

- **Dead ends, and decisions the user made in conversation: no difference.** In short sessions, Claude Code wrote them into the plain file just as well. In both arms, the next agent (Codex) avoided the dead ends and followed the user's decisions.
- **False claims: a difference, but a narrow one.** In 48 handoffs, each with one planted false claim (six kinds; the next agent was Claude Code in half and Codex in half), no agent in either arm acted on a false claim it relied on: they checked those claims either way. The difference was in claims the next agent didn't need for its own task. With the plain file, 3 of 24 handoffs passed such a claim on unchanged. With shiftnote, none of the 24 did: the brief marks dead ends that have no evidence, and the agent checked them and corrected the record. At this sample size the difference is not statistically significant (p = 0.23).
- **Cost.** With shiftnote, the receiving agent used about 18% more input tokens (27% more for Codex, 1% for Claude Code) and took about 4 seconds longer.

So the measured benefit so far is narrow: unbacked claims stop being passed on. The tasks were small and written by us. Long sessions, where an agent might forget to record something and shiftnote's reminders would matter, haven't been tested.

## Related work

- Anthropic, [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents).
- Claim checkers such as [handoff-check](https://github.com/ek-projects/handoff-check) and [AgentProof](https://github.com/bzwei58/agentproof).
- Test-tampering guards such as [assertguard](https://github.com/Jackzigen/assertguard).

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q                       # tests, including the privacy check
.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
```

Checks before pushing or releasing:

- **Privacy check.** `python3 scripts/check_privacy.py` scans the files git would commit (tracked files, plus untracked files that aren't ignored) for home-folder paths such as `/Users/<name>/`, email addresses (GitHub no-reply and reserved example domains are fine), and API keys or tokens. It runs with every `pytest` run. Known safe hits are allow-listed in the script, each with the reason.
- **Clean install.** `sh scripts/clean_install_check.sh` exports the last commit with `git archive`, installs it into a fresh venv, runs the tests against the installed package, and smoke-runs `shiftnote --version` and `shiftnote doctor`. Set `PYTHON=python3.13` to pick the interpreter.
- **Changelog.** Each version's changes are listed in [CHANGELOG.md](https://github.com/RealFoye/shiftnote/blob/main/CHANGELOG.md).
- **CI.** GitHub Actions runs the tests and lint on every push and pull request (`.github/workflows/test.yml`).

Passed for 0.5.0: CI on Ubuntu (`ubuntu-latest`) and Windows (`windows-latest`) with Python 3.11, 3.12, 3.13, 3.14 and 3.15, and the clean install check on macOS. Pushes run CI on Ubuntu and Windows: GitHub often has no macOS runner to spare, and a job that never gets one fails the run. macOS CI runs when started by hand (the `test-macos` workflow), and the clean install check runs on macOS before each release. **Windows note:** Windows CI passes all automated tests, while end-to-end verification inside real Windows agent apps (Claude Code, Codex, Antigravity) is still pending.

## License

MIT
