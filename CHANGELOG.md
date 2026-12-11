# Changelog

All notable changes to shiftnote are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## 0.2.0 (unreleased)

The first version meant for other people. Nothing has been published to PyPI yet, and no earlier version was
released, so this entry describes everything that exists now.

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
- Tested in real Claude Code, Codex and Antigravity sessions (2026-12-10). Fixes from those runs:
  - exit codes are read where each agent really reports them: Codex's session log, looked up by `tool_use_id`,
    and Antigravity's undocumented `result` field. Unknown codes are recorded as unknown, never as 0;
  - agents working side by side keep separate sessions and credit;
  - a model reported by a hook wins over one passed on the command line;
  - quoted `|` is no longer split as a pipe;
  - snapshots see same-size edits made within a second;
  - snapshots work when `.git` is read-only (Codex's workspace-write sandbox), by writing objects to
    `.shiftnote/local/objects`.

### Project

- English and Chinese READMEs, design notes and a survey of related projects (`docs/`), and a two-agent demo
  (`examples/demo.sh`).
- A controlled experiment comparing shiftnote with a plain handoff document is in progress (`experiments/m2/`,
  `docs/experiment.zh-CN.md`). Two pilots have run; the full results are not in yet.
- Checks before pushing or releasing:
  - `scripts/check_privacy.py` scans the files git would commit for home-folder paths, email addresses and API
    keys or tokens, and runs on every `pytest` run (`tests/test_privacy.py`);
  - `scripts/clean_install_check.sh` installs the committed tree into a fresh venv and runs the tests and a smoke
    test against the installed package;
  - GitHub Actions runs the tests and lint on every push and pull request.
- Python 3.11 or newer, standard library only.
