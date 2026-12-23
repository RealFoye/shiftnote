# Installing shiftnote: instructions for an agent

You're a coding agent (Claude Code, Codex, Antigravity or similar) and your user wants shiftnote. Follow these
steps in order. Every step says how to tell that it worked and what to do if it didn't.

shiftnote is a command-line tool. In a project it keeps a shared work record (`HANDOFF.md`, `GOALS.md`,
`.shiftnote/`) and a protocol block in `AGENTS.md`, and hooks make Claude Code, Codex and Antigravity keep that
record without being told. There are two ways to install the hooks:

- **Once for all projects** (global, recommended for one person): hooks go into each agent's user settings, and
  work in every git project inside the folders the user names. A project gets its record the first time an
  agent session starts in it. Nothing to install per project.
- **One project** (shared with a team): hooks are committed into the project, so everyone who clones it gets them.

Both can be used together; each hook event is then handled once. shiftnote never changes the user's git identity
or their global rules (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and the like).

## 1. Ask first, then propose a plan

Don't install or change anything yet. Ask the user:

1. **All their projects, or one?** If unsure, recommend "all projects" unless they want the hooks committed for
   a team.
2. **Which agents do they use, and where does each run?** Claude Code, Codex, Antigravity, or several — and
   whether all of them run natively on this computer, or one runs in an isolated environment (such as Cage, a
   container, VM, or remote workspace) sharing a git repository with the host.
   - If the current environment is isolated (or only runs some of the user's agents), configure hooks **only
     for the agent(s) running here**. Do not touch the other environment or iterate over other accounts.
3. **For all projects: which folders hold their projects?** For example `~/Projects` or `~/Desktop` (or the
   shared git repo root in an isolated environment). The global hooks act only on git projects inside these
   folders, and leave everything else alone. List the git projects already in them
   (`find <folder> -maxdepth 3 -name .git` on macOS/Linux, or `Get-ChildItem <folder> -Directory -Depth 2 -Hidden -Filter .git` in Windows PowerShell) and point out that with automatic creation enabled, each would get
   a record the first time a session starts there. Ask which to skip: typically clones of other people's
   repositories, work or client repositories, and anything synced elsewhere (an Overleaf project, say).
4. **For all projects: should new projects get a record automatically?** The default is yes (`--create`): the
   first session in a project creates `GOALS.md`, `HANDOFF.md`, `.shiftnote/` and a block in `AGENTS.md`. With
   no (`--no-create`, recommended in isolated/shared environments), only projects that already have a record
   are followed.
5. **For shared/isolated environments: private local storage and optional environment label.** Recommend
   `--storage private` so raw hook logs, payloads, temporary session states, and fallback snapshot objects stay
   in this environment's own `~/.local/state/shiftnote/` instead of `.shiftnote/local/` in the shared directory.
   Ask whether they want an explicit `--env <label>` (optional; never guess a label from the OS).
6. **For one project: which project, shared or local hooks, and the test command** (for example `pytest -q`).
   Shared hooks are committed; local ones (`--local`) are for this machine only.
7. **Template language:** English (`en`) or Chinese (`zh`).
8. **Anything they want to approve themselves:** for example committing, or editing `AGENTS.md`.

Then tell the user exactly what you'll do: the commands from the steps below and the files they create or change.
For the global install, name the agent settings files it changes (step 3A), note that you will preview with
`--dry-run` before writing, and say that a backup of each is kept and other tools' hooks stay. Wait for their OK.

## 2. Install the command

shiftnote needs Python 3.11 or newer and git. It has no other dependencies.

```sh
python3 --version          # on Windows: python --version  (or: py -3 --version)
git --version
```

Install (or upgrade) it so that `shiftnote` is on the PATH, with whichever of these the user has:

```sh
pipx install shiftnote                  # upgrade: pipx upgrade shiftnote
uv tool install shiftnote               # upgrade: uv tool upgrade shiftnote
python3 -m pip install --user -U shiftnote  # on Windows: python -m pip install --user -U shiftnote
```

Global hooks find shiftnote only on the PATH (verify with `sh -c 'command -v shiftnote'` on macOS/Linux, or `where.exe shiftnote` / `Get-Command shiftnote` on Windows). For one project,
installing into the project's `.venv` also works (`.venv/bin/pip install shiftnote` on macOS/Linux, `.venv\Scripts\pip install shiftnote` on Windows); POSIX shared hooks look for
`.venv/bin/shiftnote` when it isn't on the PATH, and on Windows `.venv\Scripts\shiftnote.exe` is detected by `doctor` while hooks invoke `shiftnote` from PATH (or `--local`).

**Success:** `shiftnote --version` prints `0.5.1` or newer, and `shiftnote install --help` mentions `--global`,
`--storage`, and `--dry-run` (global hooks need `0.3.0+`; `--storage private`, `--dry-run`, `--add-folder`,
`doctor --agent`, and safe single-agent removal need `0.4.0+`; native Windows hooks need `0.5.0+`, and recording
Claude Code's `PowerShell` commands needs `0.5.1+`). If a needed flag or version is missing, upgrade or install from
GitHub instead, replacing `shiftnote` with
`git+https://github.com/RealFoye/shiftnote` in the command you used (with pipx, add `--force`).

**If it fails:**

- **Python is older than 3.11:** tell the user. Don't try to work around it.
- **`shiftnote: command not found` after `pip install --user`:** the user-level bin folder isn't on the PATH.
  `python3 -m site --user-base` shows the folder; its `bin` subfolder needs to be on the PATH. Ask the user before
  editing their shell profile.
- **`No matching distribution found for shiftnote`:** check the network and that Python is 3.11 or newer. If
  PyPI can't be reached, install from GitHub as described above.

## 3A. All projects: install the global hooks

```sh
shiftnote install --global --folder <folder> --lang en
```

Repeat `--folder` to set the watched folders, `--add-folder` to add folders without replacing existing ones, and `--exclude` for each project or folder to skip. Use `--lang zh` for Chinese templates, `--no-create` if the user doesn't want records created automatically, `--storage private` to keep raw logs and temporary state in `~/.local/state/shiftnote/` (recommended for shared host/container/VM/Cage mounts), and `--dry-run` to preview every planned change before writing. To install for only one agent, name it: `shiftnote install claude-code --global --folder <folder>`.

### Isolated environments (optional: Cage, containers, VMs, remote workspaces)

If the user runs one agent inside an isolated environment (such as Cage or a container) and other agents on the host over a shared git repository:

1. Install shiftnote inside the isolated environment with that environment's own Python 3.11+ on PATH, and confirm `sh -c 'command -v shiftnote'` finds it.
2. Preview first without writing (uses the active `CLAUDE_CONFIG_DIR` / `CODEX_HOME` if set, never iterates other accounts, and works with any `pipx`/`pip` install):

   ```sh
   ROOT="$(git rev-parse --show-toplevel)"
   shiftnote install claude-code --global --folder "$ROOT" --no-create --storage private --dry-run
   ```

   If the user already has a `~/.config/shiftnote/config.toml` and wants to keep existing folders, use `--add-folder "$ROOT"` instead of `--folder "$ROOT"`. (In a cloned shiftnote repository, `sh scripts/install_agent_global.sh` wraps the same preview-by-default flow; pass `--apply` to write.)
3. After the user confirms the preview, drop `--dry-run` (optionally add `--env <label>` if the user wants an explicit environment tag), then verify only that target with `shiftnote doctor --agent claude-code`.
4. Remind the user how check trust works in `--storage private` mode: hooks read the shared handoff record immediately, and already-initialized unlocked projects in scope are trusted on this machine during install. If `.shiftnote/config.toml` is new or edited by another environment, hooks skip running checks automatically and instruct the agent to show the check commands in chat and ask whether to run `shiftnote check` to verify and trust them on this machine. Projects with `[goals] lock = true` (or an existing `.shiftnote/approved.json`) still require `shiftnote approve` in an interactive terminal.
5. To undo only that agent later while keeping shared settings and other agents intact: `shiftnote install claude-code --global --remove`.

### Windows notes (verify local client paths and shell on this machine)

If the user is on Windows:

1. **WSL first:** ask whether they do their coding inside WSL. If yes, install and configure shiftnote inside WSL as Linux.
2. **Native Windows defaults (`0.5.0+`):** shiftnote writes native hook commands (`shiftnote hook <agent> <event> --global`, with no POSIX `sh -c` or `env`) into `%USERPROFILE%\.claude\settings.json` (`%CLAUDE_CONFIG_DIR%` if set), `%USERPROFILE%\.codex\hooks.json` (`%CODEX_HOME%` if set), `%USERPROFILE%\.gemini\config\hooks.json`, and `%USERPROFILE%\.config\shiftnote\config.toml`.
3. **Verify each installed app's actual config path on this PC:** real Windows desktop apps, portable installs, or custom launchers may store settings in `%APPDATA%`, `%LOCALAPPDATA%`, or a custom `CLAUDE_CONFIG_DIR` / `CODEX_HOME` instead of `%USERPROFILE%\.<tool>`. Check on the user's machine where each agent they use actually reads its hooks (inspect existing config folders or the client's `/hooks` / settings screen). If a client reads a different path, tell the user and ask before setting `CLAUDE_CONFIG_DIR` / `CODEX_HOME` or placing the shiftnote hook entries in that path.
4. **Verify that hooks actually fire:** after starting a new session, run `shiftnote doctor`. If `doctor` still reports `never fired here`, check whether that client executes hooks via `cmd.exe`, PowerShell, or Git Bash, whether `shiftnote` is on that shell's `PATH`, and whether the client read a different config file. Never patch shiftnote's installed Python package files; adjust only hook config paths or `PATH` (or fall back to the manual `AGENTS.md` protocol) with the user's OK.
5. **After upgrading from `0.5.0`:** run the same `shiftnote install` command again, so that commands run with Claude Code's `PowerShell` tool are recorded too. If the project uses the goal lock, also run `shiftnote install git-hook`: `0.5.0` wrote the pre-commit hook with CRLF line endings on Windows, which `sh` can't read (`shiftnote doctor` points it out).

It writes:

| Agent | File |
|---|---|
| Claude Code | `~/.claude/settings.json` (`$CLAUDE_CONFIG_DIR` if set) |
| Codex | `~/.codex/hooks.json` (`$CODEX_HOME` if set) |
| Antigravity | `~/.gemini/config/hooks.json` |
| shiftnote's own settings | `~/.config/shiftnote/config.toml` |

Before changing an agent's file for the first time, it keeps a copy next to it, ending in `.shiftnote-backup`.
Hooks other tools have in those files are kept. If a file isn't valid JSON, nothing is changed: tell the user.

**Success:** it prints `wrote global hooks to ...` for each agent, and no `WARNING` line. A warning that shiftnote
isn't on the PATH means the hooks will do nothing: go back to step 2.

**Steps only the user can take** (tell them; you can't do these):

- **Codex** asks for a review of new hooks. The user runs `/hooks` in Codex once and trusts the shiftnote hooks.
  Codex asks again only if the hooks change.
- **Projects with `[goals] lock = true` (optional):** if the user enables the goal lock, they run
  `shiftnote approve` in an interactive terminal after changing `GOALS.md`, checks, or protected files. (For
  unlocked `--storage private` projects, no terminal step is needed: if `.shiftnote/config.toml` is new or
  changed by another environment, the agent asks in chat and runs `shiftnote check` once confirmed.)
- **Every agent** loads hooks when a session starts. Sessions already open, this one included, keep their old
  settings.

Then go to step 4.

## 3B. One project: set it up and install its hooks

Run this at the project's root:

```sh
cd <project>
git rev-parse --show-toplevel
shiftnote init --lang en
```

`init` creates `GOALS.md`, `HANDOFF.md`, `.shiftnote/config.toml` and `.shiftnote/.gitignore`, and adds the
protocol block to `AGENTS.md`. Running it again doesn't overwrite existing files. Everything else in `AGENTS.md`
stays as it is.

**Success:** those files exist, and `AGENTS.md` contains `<!-- shiftnote:start -->`.

**If it fails:** `not inside a git repository`: ask the user whether to run `git init` here. Don't run it on your
own.

Next, set the checks. Open `.shiftnote/config.toml`, look for a `[[check]]` entry with the test command, and
make sure it matches what the user told you in step 1. If the command is commented out (`# run = ...`),
uncomment the whole entry and correct it. Then run `shiftnote check`.

**Success:** every check is listed, and they pass or fail as the project's tests do. A failing test is still a
working setup: report it, and don't change tests to make them pass.

Install the hooks for the agents the user named:

```sh
shiftnote install claude-code
shiftnote install codex
shiftnote install antigravity
```

Add `--local` to each for local hooks.

| Agent | File | Also |
|---|---|---|
| Claude Code | `.claude/settings.json` (`--local`: `.claude/settings.local.json`) | adds `@AGENTS.md` to `CLAUDE.md` |
| Codex | `.codex/hooks.json` | |
| Antigravity | `.agents/hooks.json` | |

**Success:** each command prints `wrote ... hooks to <file>`.

**Steps only the user can take:**

- **Codex** runs project hooks only in trusted projects and asks for a review of new or changed hooks: `/hooks`.
- **Claude Code** may ask the user to trust the folder the first time.
- **Shared hooks:** commit the files so collaborators get them, if the user agreed to that in step 1:

  ```sh
  git add AGENTS.md CLAUDE.md GOALS.md HANDOFF.md .shiftnote .claude/settings.json .codex/hooks.json .agents/hooks.json
  ```

  Leave out any of these files that don't exist.

## 4. Check the setup

```sh
shiftnote doctor                    # all agents
shiftnote doctor --agent claude-code  # when configuring only one agent / isolated environment
```

Run it outside any project to check the global hooks, and inside a project to check that project too.

**Success:** the last line starts with `Result: PASS`, and the exit code is 0. For the global install, the output
names the agents, active config source (`default`, `$CLAUDE_CONFIG_DIR`, or `$CODEX_HOME`), storage mode, and
folders; inside a project in those folders it says the global hooks act there and that `HANDOFF.md` is readable.

**If the last line is `Result: FAIL`:** follow the `fix:` line under each `[FAIL]` and run `shiftnote doctor`
again.

Right after a fresh install, some warnings are expected. They don't stop shiftnote from working:

- **`hooks installed but never fired here`** (or **`never fired in this environment`**): the hooks run from the
  next agent session onward; shared payloads written by another environment are deliberately not counted for this
  environment.
- **`this repository has no handoff record yet`:** with the global install (unless `--no-create`), it gets one
  when a session starts.
- **`local_storage is private, but legacy directories still exist`:** old `.shiftnote/local/` subdirectories were
  left intact on purpose; remove them manually once no longer needed.
- **`... is not committed`:** only matters for shared hooks, until the user commits.
- **`no checks`:** set a check, as described in step 3B.

## 5. Report to the user

Tell the user:

1. **Where shiftnote is installed:** the output of `command -v shiftnote` and `shiftnote --version`.
2. **What changed:** for the global install, the agent settings files (and config source such as `default` or
   `$CLAUDE_CONFIG_DIR`), their backups, `~/.config/shiftnote/config.toml`, the folders/exclusions it covers,
   and `local_storage` (`repo` or `private`); for one project, the files from step 3B and whether they're
   committed.
3. **The `shiftnote doctor` result:** PASS or FAIL, and any warnings that are left.
4. **What only they can do:** trust the hooks in Codex (`/hooks`), start new agent sessions, commit project
   files if any, and run `shiftnote approve` in a terminal if they opt into `[goals] lock = true`.
5. **The first thing to try:** start a new agent session in a project inside those folders. The first thing it
   receives is the shiftnote brief. In a project without a record, the brief says one was just set up: `GOALS.md`
   is theirs to fill in, and the guessed test command in `.shiftnote/config.toml` is worth a look. Later,
   `shiftnote review` shows who did what, session by session.

## Undoing it

- **Global hooks (one agent):** `shiftnote install <agent> --global --remove`. Removes only that agent's global hooks and keeps `~/.config/shiftnote/config.toml`, other agents' hooks, `.shiftnote-backup` copies, and project records.
- **Global hooks (all agents):** `shiftnote install --global --remove`. It removes the shiftnote hooks from all agents' files and deletes `~/.config/shiftnote/config.toml`. The `.shiftnote-backup` copies stay until you delete them.
- **Project hooks:** delete the shiftnote entries from the project files in step 3B (the commands that contain
  `shiftnote hook`), or restore those files with git.
- **A project's record:** delete `GOALS.md`, `HANDOFF.md`, `.shiftnote/`, and the block between
  `<!-- shiftnote:start -->` and `<!-- shiftnote:end -->` in `AGENTS.md`.
- **The command:** `pipx uninstall shiftnote`, `uv tool uninstall shiftnote`, or
  `python3 -m pip uninstall shiftnote`.

## Not tested

shiftnote is tested in CI on Ubuntu Linux and Windows (`windows-latest`) with Python 3.11–3.15, and on macOS
with Python 3.11–3.15 (plus a clean install check on macOS before each release). Windows passes the full CI test
suite, but end-to-end hook execution inside real Windows desktop/CLI agent apps (Claude Code, Codex, Antigravity)
has not been verified yet; the same applies to global hooks, isolated-environment setups (`--storage private`),
and read-only session propagation, which are tested with simulated hook payloads and cross-environment replay.
