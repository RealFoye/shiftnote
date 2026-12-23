# Changelog

All notable changes to shiftnote are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## 0.5.1 (2026-12-23)

### Long briefs for Claude Code

- Fixed long handoffs not reaching Claude Code. It replaces hook output over 10,000 characters with a file path
  and a 2,000-character preview, and doesn't ask the agent to read the file. A longer brief is now condensed to at
  most 8,000 characters. It opens with the paths of the complete record and tells the agent to read it before
  starting work, then gives each part of the record a share of the space: what needs attention, goals, latest
  progress, decisions (the user's first), rejected options, dead ends, blockers, next steps, proposals, findings
  and the latest check results.
- Nothing is left out silently: shortened entries are marked, headings say how many entries are shown, and each
  keeps its author and up to four evidence IDs. Lengths are counted in UTF-16 code units, so emoji can't push a
  brief over the limit.
- Goals written as headings with no text under them are kept, and evidence that is only on this machine is marked
  `local only`.
- In sessions that can write, briefs of up to 10,000 characters, the briefs for Codex and Antigravity, and the
  output of `shiftnote brief` are unchanged. `HANDOFF.md` and `GOALS.md` are never modified, and no model is called.

### Read-only sessions

- Fixed read-only briefs, for every agent, that asked for writes: updating `HANDOFF.md`, `shiftnote save`,
  `shiftnote run`, `shiftnote approve`. They now ask only to read, verify and report, and say that this ends when
  the user ends read-only mode, for example by approving a plan.
- `shiftnote save` is refused with exit code 2 when `SHIFTNOTE_READ_ONLY=1` is set, before any check runs or
  anything is written.

### Windows

Fixes for things that worked on macOS and Linux but not on Windows. They are covered by tests; real Windows agent
clients are still unverified.

- Fixed false alarms in clones made with Git for Windows, which converts text files to CRLF by default. Untouched
  goals were reported as changed, so checks stopped running by themselves; `HANDOFF.md` was reported as not matching
  the last save; and with the goal lock on, the pre-commit check refused commits right after `shiftnote approve`.
  Digests now ignore the difference between CRLF and LF. Digests saved by earlier versions still match.
- shiftnote now writes its files with LF on every OS. With CRLF, sh could not read the git pre-commit hook, evidence
  patches did not apply, and the session name passed to Claude Code's shell ended in a stray character. Files that
  people edit (`AGENTS.md`, `CLAUDE.md`, agent settings) keep the line endings they have.
- Commands run with Claude Code's `PowerShell` tool are recorded. They were missed, because its hooks matched only
  `Bash`.
- `shiftnote run -- <command>` passes arguments with `&`, `|`, `<`, `>` or `^` on unchanged through cmd.exe, and can
  start programs written with forward slashes, such as `.venv/Scripts/python`.
- Output in the system code page (such as GBK) is recorded readably, and a missing command is reported as unavailable
  instead of failed on Chinese Windows too.
- Global hooks understand Git Bash paths (`/c/Users/...`) and `Set-Location`, so work done from a folder above the
  project is credited to it.
- A file that another process has open for a moment no longer makes a save or a lock fail.
- A byte order mark, which Windows PowerShell 5.1 adds, is ignored in the config, handoff, goals, agent settings and
  hook input.

After upgrading, run `shiftnote install claude-code` or `shiftnote install --global` again to record `PowerShell`
commands, and on Windows `shiftnote install git-hook` if you use the goal lock. `shiftnote doctor` points out a
pre-commit hook with CRLF line endings.

## 0.5.0 (2026-12-22)

Native Windows compatibility (tested in `windows-latest` CI across Python 3.11–3.15; real Windows agent client verification pending) and Windows setup guidance for coding agents.

### Native Windows hooks and CLI compatibility

- Added `shiftnote hook --global <agent> <event>` (equivalent to `SHIFTNOTE_HOOK_SCOPE=global`), allowing
  Windows global hooks to invoke `shiftnote` directly without POSIX `sh -c` or `env` across `cmd.exe`,
  PowerShell, and Git Bash. Existing POSIX hook strings remain unchanged so macOS/Linux Codex users are not
  re-prompted to trust hooks.
- Updated `install`, `doctor`, and `uninstall` to generate and recognize Windows hook commands, detect
  `.venv\Scripts\shiftnote.exe` (and `.venv\Scripts\python.exe` / `python` in `scaffold.py` with proper TOML
  backslash escaping), and support Codex's Windows `command_execution` tool name.
- Forced UTF-8 stdio reconfiguration so non-ASCII handoffs and repository paths do not crash on Windows
  legacy codepages.
- Added Windows missing-command detection (exit code `9009` and `cmd`/PowerShell error text), Windows
  read-only command filtering (`dir`, `where`, `Get-ChildItem`, `.exe` paths), and `cd /d` directory parsing.

### Windows bug fixes caught by CI

- Timeout termination on Windows now kills the full process tree (`taskkill /F /T /PID`) so child processes
  cannot hold check output pipes open past the timeout.
- Interactive terminal detection (`shiftnote approve` and `shiftnote hook`) now verifies a real Windows
  console via `GetConsoleMode`, preventing `NUL`/`DEVNULL` (`isatty() == True` on Windows) from bypassing the
  human-terminal guard.
- `read_fresh_state()` now normalizes CRLF to LF in returned `HANDOFF.md` text to match `Path.read_text()`
  while keeping raw-byte SHA-256 digest comparison consistent.

### CI and agent setup guide

- Added `windows-latest` (Python 3.11–3.15) to `.github/workflows/test.yml` alongside `ubuntu-latest` and
  made the full test suite cross-platform.
- Added a Windows section to `docs/AGENT_START.md` recommending WSL when available and guiding native
  Windows agents to verify each installed client's actual config path (`%USERPROFILE%` vs `%APPDATA%` /
  `%LOCALAPPDATA%` / env vars) and shell on the user's machine.

## 0.4.0 (2026-12-22)

Compatible with native and isolated environments (containers, VMs, remote workspaces, and Cage), safer global install/uninstall, and stronger cross-environment handoff guarantees.

### Safe per-environment install and uninstall

- Fixed single-agent global uninstall (`shiftnote install <agent> --global --remove`) deleting shared
  `~/.config/shiftnote/config.toml`; removing one agent now preserves shared settings, other agents' hooks,
  third-party hooks, backups, and project records. Full removal (`shiftnote install --global --remove`) still
  removes the shared config.
- Added `--dry-run` (zero-write preview of OS, Python, target agent(s), active config source, non-interactive
  `PATH` resolution, and folder scope diff), `--add-folder` (append without replacing existing folders),
  `--storage repo|private`, and optional `--env LABEL` to `shiftnote install --global`, plus a
  preview-by-default setup helper (`scripts/install_agent_global.sh`).

### Per-environment diagnostics and optional runtime metadata

- Added `shiftnote doctor --agent <agent>` with separate reporting for config source (`$CLAUDE_CONFIG_DIR` /
  `$CODEX_HOME` masked without leaking account directory names), folder scope vs `exclude`, git root
  read/write access, handoff readability, per-environment hook receipts (`~/.local/state/shiftnote/receipts/`),
  and migration hints for legacy `.shiftnote/local/` files when using `local_storage = "private"`.
- Added optional runtime metadata (`os` and explicit `env_label`, never auto-guessed from Linux; legacy
  records show `unknown`) to sessions, check results, and evidence, plus `shiftnote review --env <env>`.

### Private local storage, read-only safety, cross-OS checks, and lock protection

- Added optional per-machine private storage (`local_storage = "private"` / `SHIFTNOTE_LOCAL_STORAGE=private`)
  so raw hook payloads, command logs, temporary session states, dedup claims, and fallback snapshot objects
  stay under `~/.local/state/shiftnote/repos/` while keeping cross-environment attribution and saved evidence
  intact. Legacy `.shiftnote/local/` directories are never deleted automatically.
- Made read-only hook sessions (`permission_mode = "plan"`, `read_only = true`, or `SHIFTNOTE_READ_ONLY=1`)
  strictly zero-write on both initialized and uninitialized repositories: no checks run, no `seen.json`,
  project logs, or git objects are written, and `Stop` never forces edits.
- Hardened `checks_trusted`: locked projects (`[goals] lock = true` or any existing `.shiftnote/approved.json`)
  always enforce human approval (`shiftnote approve`) even if `[goals] lock` is flipped off; unlocked
  projects in `local_storage = "private"` mode track trusted `.shiftnote/config.toml` digests per machine
  (recorded automatically on `init`, `install`, `check`, and `save`), pausing unattended hook checks when a
  config is new or modified by another environment so the agent asks the user in chat before running
  `shiftnote check`.
- Added optional per-check `os = ["macos"|"linux"|"windows"]` filtering (`skipped`), distinct `unavailable`
  detection for missing/incompatible binaries (exit 126/127), atomic writes with strict cross-process lock
  checking (`LockError` + pending record preservation instead of overwriting on timeout), concurrent save
  conflict preservation under `.shiftnote/conflicts/`, and bounded stale-cache retries with default
  `HANDOFF.md` vs `status.json` digest verification.
- Refreshed dedup claim timestamps on hook completion so slow `SessionStart`/`Stop` checks do not trigger
  duplicate runs across project and global hooks.

### CI

- Pushes run CI on Ubuntu only. Even two macOS jobs were cancelled for lack of a runner, failing the run; macOS
  CI is now the `test-macos` workflow, started by hand.

## 0.3.0 (2026-12-18)

Install once for all projects, and less waiting.

### Install once, for every project

- `shiftnote install --global --folder DIR [--lang zh] [--no-create]` writes hooks into each agent's user
  settings (`~/.claude/settings.json`, `~/.codex/hooks.json`, `~/.gemini/config/hooks.json`, keeping a backup of
  each) and the user's choices into `~/.config/shiftnote/config.toml`. `--remove` undoes it.
- Global hooks act only on git projects inside the named folders. Outside them they do nothing, so a repository
  someone else wrote never gets its checks run just because an agent opened it. `--exclude DIR` skips projects
  inside those folders.
- A project there gets its record the first time an agent session starts in it. The brief says so, and the test
  command shiftnote guesses (now also `swift test`, and the project's own `.venv` for Python) runs when work is
  committed, not at every session start.
- A session opened in a folder above a project (one holding several projects and notes, say) gets that project's
  brief, and its edits, commands and stops are handled in the project they touch.
- With project hooks and global hooks both installed, each event is handled once.
- `shiftnote doctor` reports the global hooks, and works outside a project.

### Less waiting

- The checks run at the end of a turn only when work was committed. Before, any uncommitted edit made the Stop
  hook run the whole test suite at the end of the turn (about 40 seconds on this repository), for a result the
  next session re-runs anyway. Committing exactly the code that was already checked doesn't run them again, nor
  does a commit of `HANDOFF.md` alone. `shiftnote save --if-needed` follows the same rule.
- A session that resumes with the code as it left it, or carries on after its context was compacted, gets its
  brief without re-running the checks. A new session, or a resumed one whose code someone else changed,
  still re-runs them.

### Sessions cut off mid-work

- Claude Code's `StopFailure` hook (a turn ended on an API error such as a usage limit) and Antigravity stops with
  an error reason mark the session as cut off. The next session's brief says its last steps may be missing from
  `HANDOFF.md` and lists the commands it ran after its last handoff update. A session that just stopped mid-turn
  (Codex has no such event) is flagged the same way.
- Project hooks for Claude Code now include `StopFailure`. Run `shiftnote install claude-code` again to add it.

### Other

- CI runs on macOS with Python 3.11 and 3.15 only (all five versions still run on Ubuntu). GitHub often had no
  macOS runner to spare for the other jobs, cancelled them, and reported the whole run as failed.

## 0.2.0 (2026-12-15)

The first release, and the first on PyPI. No earlier version was released, so this entry describes everything
that exists now.

### The handoff record

- `shiftnote init [--lang en|zh]` creates `GOALS.md`, `HANDOFF.md`, `.shiftnote/config.toml` and a protocol block
  in `AGENTS.md`, with English or Chinese templates.
- `shiftnote brief` starts a session: it re-runs the checks, compares them with the last save (flagging results
  that are now contradicted), and prints the goals, the handoff with the author and evidence of every entry, and
  what changed since the last save. Dead ends that cite no evidence are flagged as unverified.
- `shiftnote run -- <command>` records a command's exit code, output, commit and uncommitted patch as evidence
  and prints an evidence ID to cite in `HANDOFF.md`. `shiftnote rerun <id>` runs it again and compares.
- `shiftnote save` keeps only the evidence that `HANDOFF.md` cites, records the check results, and credits each
  handoff entry added or removed, and each commit, to the session (agent and model) that made it.
- `shiftnote review [--agent] [--model] [--last] [--since]` lists who did what, session by session, for a human
  reviewer. `--agent` and `--model` match recorded names exactly and filter before `--last`.
- `shiftnote check` runs the checks for CI. Optional goal lock: with `[goals] lock = true`, edits to `GOALS.md`,
  the checks or protected tests are flagged until a human runs `shiftnote approve` in a terminal.
- Common credential formats are redacted from recorded commands and output. Raw command logs stay in the
  git-ignored `.shiftnote/local/`.

### Agent hooks

- `shiftnote install claude-code|codex|antigravity|git-hook`. The hooks print the brief at session start, record
  shell commands, credit file edits to the editing session right away, and ask for a handoff update before the
  agent stops (after new commits, or after 10 turns without one).
- Committed (shared) hooks find shiftnote on PATH or in the project's `.venv` and do nothing when neither exists,
  so collaborators without shiftnote see no errors. `--local` installs hooks for one machine only.
- `shiftnote doctor` checks the setup and, from the payloads the hooks keep locally, whether each agent's hooks
  actually fire, including Codex hooks that changed and need to be trusted again.
- Tested in real Claude Code, Codex and Antigravity sessions (2026-12-10) and while running the experiment below.
  Fixes from those runs:
  - exit codes are read where each agent really reports them: Codex's session log, looked up by `tool_use_id`,
    and Antigravity's undocumented `result` field. Unknown codes are recorded as unknown, never as 0;
  - agents working side by side keep separate sessions and credit;
  - a model reported by a hook wins over one passed on the command line;
  - quoted `|` is no longer split as a pipe;
  - snapshots see same-size edits made within a second;
  - snapshots work when `.git` is read-only (Codex's workspace-write sandbox), by writing objects to
    `.shiftnote/local/objects`;
  - the "N turns without a handoff update" reminder no longer fires when the handoff was updated every turn but
    the edit was already seen by an earlier hook in the same turn.
  - a session is no longer credited with commits a merge brings in, with work another agent did while it sat
    idle, or with commits and entries another session's record already claims.

### Project

- English and Chinese READMEs, design notes and a survey of related projects (`docs/`), and a two-agent demo
  (`examples/demo.sh`).
- A controlled experiment compared shiftnote with a plain handoff document that has the same sections
  (`experiments/m2/`, results in `docs/experiment.zh-CN.md` and the README's Status section). Two pilots found no
  difference for dead ends or decisions the user made in conversation. In 48 handoffs with one planted false claim
  each, no agent in either arm acted on a false claim it relied on; claims the next agent didn't need were passed
  on unchanged in 3 of 24 plain handoffs and 0 of 24 with shiftnote (p = 0.23, not significant). The next agent
  used about 18% more input tokens with shiftnote.
- Checks before pushing or releasing:
  - `scripts/check_privacy.py` scans the files git would commit for home-folder paths, email addresses and API
    keys or tokens, and runs on every `pytest` run (`tests/test_privacy.py`);
  - `scripts/clean_install_check.sh` installs the committed tree into a fresh venv and runs the tests and a smoke
    test against the installed package;
  - GitHub Actions runs the tests and lint on every push and pull request.
- Installing with an agent: both READMEs open with a prompt to paste into a coding agent, and
  `docs/AGENT_START.md` (linked from `AGENTS.md`) walks it through asking the user first, installing,
  setting up the project and hooks, and checking the result. `shiftnote doctor` now ends with
  `Result: PASS` or `Result: FAIL`, so an agent can tell whether the setup works.
- Releases: pushing a `v*` tag runs the tests, publishes to PyPI through Trusted Publishing (no stored token) and
  creates a GitHub release with the built files (`.github/workflows/publish.yml`).
- Python 3.11 or newer, standard library only.
