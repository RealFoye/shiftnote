#!/bin/sh
# Two agents hand a project over: Claude Code works first, Codex picks up, a human reviews.
#
#   sh examples/demo.sh        # needs `shiftnote` on PATH, git and python3
#
# The agents are simulated by sending their hook payloads to `shiftnote hook ...`, exactly as
# Claude Code and Codex do once `shiftnote install claude-code|codex` has been run.
set -eu
DIR=$(mktemp -d "${TMPDIR:-/tmp}/shiftnote-demo.XXXXXX")
cd "$DIR"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

git init -q -b main
git config user.name Alice
git config user.email alice@example.com
printf 'def login(user, password):\n    return password == "pw"\n' > app.py
printf 'import time\nfrom app import login\nt = time.time(); login("a", "pw")\nprint("ok")\n' > bench.py
shiftnote init > /dev/null
cat > .shiftnote/config.toml <<'EOF'
[[check]]
name = "bench"
run = "python3 bench.py"
EOF
printf '# Goals\n\n## What we are building\nA login service. Logins must take under 300 ms.\n' > GOALS.md
git add -A && git commit -qm "Login service"

hook() {  # hook <agent> <event> <json>
  printf '%s' "$3" | shiftnote hook "$1" "$2" > /dev/null
}
add_entry() {  # add_entry <heading> <line>
  python3 - "$1" "$2" <<'EOF'
import sys
heading, line = sys.argv[1], sys.argv[2]
s = open("HANDOFF.md").read()
open("HANDOFF.md", "w").write(s.replace(f"## {heading}\n", f"## {heading}\n\n- {line}\n", 1))
EOF
}

# --- Session 1: Claude Code (claude-opus-5-5) ---------------------------------------------
CC='"cwd": "'"$DIR"'", "session_id": "7d1f0c2a-claude"'
hook claude-code session-start "{$CC, \"model\": \"claude-opus-5-5\"}"
# The agent tries bcrypt with cost 14; the harness reports the failing benchmark to the hook.
hook claude-code post-tool-use-failure "{$CC, \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"BCRYPT_COST=14 python3 bench.py\"}, \"error\": \"Exit code 1\\n1.21 s per login, budget is 0.30 s\"}"
EV=$(ls .shiftnote/local/commands/*.jsonl | head -1 | xargs tail -1 | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
add_entry "Decisions" "SQLite, not Postgres: the user's call, it runs on one machine."
add_entry "Rejected" "Redis session cache: rejected by the user, no extra services."
add_entry "Dead ends" "bcrypt cost 14: too slow for the 300 ms budget [$EV]. Reverted."
add_entry "Next steps" "Try argon2id with low memory settings."
git add -A && git commit -qm "Hash passwords with bcrypt cost 12"
hook claude-code stop "{$CC}"
git add -A && git commit -qm "Record handoff"

# --- Session 2: Codex (gpt-5.2-codex) arrives ----------------------------------------------
CX='"cwd": "'"$DIR"'", "session_id": "019b-codex-5e6f", "model": "gpt-5.2-codex"'
echo "=================== What Codex is told at session start ==================="
printf '%s' "{$CX}" | shiftnote hook codex session-start \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["additionalContext"])'

add_entry "Dead ends" "argon2id: also slow."   # a claim with no evidence behind it
git add -A && git commit -qm "Try argon2id"
hook codex stop "{$CX}"

echo "=================== What the human reviews: shiftnote review ==================="
shiftnote review
