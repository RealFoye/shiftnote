# Installing shiftnote: instructions for an agent

You're a coding agent (Claude Code, Codex, Antigravity or similar) and your user wants shiftnote in one of their
projects. Follow these steps in order. Every step says how to tell that it worked and what to do if it didn't.

shiftnote is a command-line tool. In the user's project it adds a shared work record (`HANDOFF.md`, `GOALS.md`,
`.shiftnote/`), a protocol block in `AGENTS.md`, and hooks that make Claude Code, Codex and Antigravity keep that
record. It changes files inside that project only. It never touches the user's global settings (`~/.claude`,
`~/.codex` and the like) or their git identity.

## 1. Ask first, then propose a plan

Don't install or change anything yet. Ask the user:

1. **Which project?** The folder to set up. It must be a git repository.
2. **Which agents do they use there?** Claude Code, Codex, Antigravity, or several.
3. **Shared or local hooks?**
   - **Shared** (the default): the hook config is committed, so everyone who clones the project gets it. The
     hooks do nothing on machines without shiftnote.
   - **Local** (`--local`): this machine only.
4. **Template language:** English (`en`) or Chinese (`zh`).
5. **The test command.** What proves the project works (for example `pytest -q` or `npm test`). shiftnote runs it
   as a check and records the results.
6. **Anything they want to approve themselves:** for example committing, or editing `AGENTS.md`.

Then tell the user exactly what you'll do. List the commands from steps 2–5 and the files they'll create or
change. Wait for their OK.

If the project already has its own rules in `AGENTS.md` or `CLAUDE.md`, say so in the plan. Those files are only
added to: shiftnote inserts one marked block in `AGENTS.md` and one `@AGENTS.md` line in `CLAUDE.md`. Everything
else in them stays as it is.

## 2. Install the command

shiftnote needs Python 3.11 or newer and git. It has no other dependencies.

```sh
python3 --version
git --version
```

Install it with whichever of these the user has. The first two put `shiftnote` on the PATH for every project:

```sh
pipx install shiftnote
uv tool install shiftnote
python3 -m pip install --user shiftnote
```

To keep it inside the project instead, install it into the project's `.venv`:

```sh
.venv/bin/pip install shiftnote
```

These install the latest release from PyPI. Only if the user asks for unreleased changes, install from GitHub
instead: replace `shiftnote` with `git+https://github.com/RealFoye/shiftnote` in the commands above.

The shared hooks look for shiftnote on the PATH first, then in `.venv/bin/shiftnote`.

**Success:** `shiftnote --version` prints `shiftnote 0.2.0` or newer. If you used the `.venv` option, run
`.venv/bin/shiftnote --version` instead.

**If it fails:**

- **Python is older than 3.11:** tell the user. Don't try to work around it.
- **`shiftnote: command not found` after `pip install --user`:** the user-level bin folder isn't on the PATH.
  `python3 -m site --user-base` shows the folder; its `bin` subfolder needs to be on the PATH. Ask the user before
  editing their shell profile.
- **`No matching distribution found for shiftnote`:** check the network and that Python is 3.11 or newer. If
  PyPI can't be reached, install from GitHub as described above.

## 3. Set up the project

Run this at the project's root:

```sh
cd <project>
git rev-parse --show-toplevel
shiftnote init --lang en
```

Use `--lang zh` for Chinese templates. `init` creates `GOALS.md`, `HANDOFF.md`, `.shiftnote/config.toml` and
`.shiftnote/.gitignore`, and adds the protocol block to `AGENTS.md`. Running it again doesn't overwrite existing
files.

**Success:** those files exist, and `AGENTS.md` contains `<!-- shiftnote:start -->`.

**If it fails:**

- **`not inside a git repository`:** ask the user whether to run `git init` here. Don't run it on your own.

Next, set the checks. Open `.shiftnote/config.toml`, look for a `[[check]]` entry with the test command, and
make sure it matches what the user told you in step 1. If the command is commented out (`# run = ...`),
uncomment the whole entry and correct it. Then run:

```sh
shiftnote check
```

**Success:** every check is listed, and they pass or fail as the project's tests do. A failing test is still a
working setup: report it, and don't change tests to make them pass.

## 4. Install the hooks

Install them only for the agents the user named:

```sh
shiftnote install claude-code
shiftnote install codex
shiftnote install antigravity
```

Add `--local` to each for local hooks. Each command prints the files it wrote:

| Agent | File | Also |
|---|---|---|
| Claude Code | `.claude/settings.json` (`--local`: `.claude/settings.local.json`) | adds `@AGENTS.md` to `CLAUDE.md` |
| Codex | `.codex/hooks.json` | |
| Antigravity | `.agents/hooks.json` | |

Hooks that other tools already have in these files are kept.

**Success:** each command prints `wrote ... hooks to <file>`.

**Steps only the user can take** (tell them; you can't do these):

- **Codex** runs project hooks only in trusted projects, and asks for a review of new or changed hooks. The user
  runs `/hooks` in Codex, trusts the shiftnote hooks, and starts a new session.
- **Claude Code** may ask the user to trust the folder the first time.
- **Shared hooks:** commit the files from steps 3 and 4 so collaborators get them, if the user agreed to that in
  step 1:

  ```sh
  git add AGENTS.md CLAUDE.md GOALS.md HANDOFF.md .shiftnote .claude/settings.json .codex/hooks.json .agents/hooks.json
  ```

  Leave out any of these files that don't exist.

## 5. Check the setup

```sh
shiftnote doctor
```

**Success:** the last line starts with `Result: PASS`, and the exit code is 0.

**If the last line is `Result: FAIL`:** follow the `fix:` line under each `[FAIL]` and run `shiftnote doctor`
again.

Right after a fresh install, some warnings are expected. They don't stop shiftnote from working:

- **`hooks installed but never fired here`:** the hooks run from the next agent session onward. The current
  session started before they existed.
- **`... is not committed`:** only matters for shared hooks, until the user commits.
- **`no checks`:** set a check, as described in step 3.

## 6. Report to the user

Tell the user:

1. **Where shiftnote is installed:** the output of `command -v shiftnote`, or `.venv/bin/shiftnote`.
2. **What changed in the project:** the files from steps 3 and 4, and whether they're committed.
3. **The `shiftnote doctor` result:** PASS or FAIL, and any warnings that are left.
4. **What only they can do:** trust the hooks in Codex (`/hooks`), and commit the files, if they haven't yet.
5. **The first thing to try:** start a new session of their agent in this folder. The first thing that session
   receives is the shiftnote brief: goals, check results and the handoff. Later, `shiftnote review` shows who did
   what, session by session.

## Undoing it

- **Remove the hooks:** delete the shiftnote entries from the files in step 4. They're the commands that contain
  `shiftnote hook`. Or restore those files with git.
- **Remove the record:** delete `GOALS.md`, `HANDOFF.md`, `.shiftnote/`, and the block between
  `<!-- shiftnote:start -->` and `<!-- shiftnote:end -->` in `AGENTS.md`.
- **Uninstall the command:** `pipx uninstall shiftnote`, `uv tool uninstall shiftnote`, or
  `python3 -m pip uninstall shiftnote`.

## Not tested

shiftnote is tested on macOS and Linux, with Python 3.11–3.15. It hasn't been tested on Windows.
