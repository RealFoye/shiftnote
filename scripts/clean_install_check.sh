#!/bin/sh
# Install shiftnote from the committed tree only, the way someone cloning the repository gets it, and test it.
#
#   sh scripts/clean_install_check.sh               # uses python3
#   PYTHON=python3.13 sh scripts/clean_install_check.sh
#   KEEP=1 sh scripts/clean_install_check.sh        # keep the temp folder to look around
#
# Steps: export HEAD with `git archive` (uncommitted and ignored files stay behind) into a temp folder, make it a
# fresh git repository, create a new venv, `pip install` the package (not editable), run the test suite against
# the installed package, then smoke-run `shiftnote --version` and `shiftnote doctor`.
# Prints "clean install check: PASS" at the end, or stops at the first failing step with a non-zero exit code.
# Needs git, a Python >= 3.11 with venv, and network access for pip.
set -eu

PY=${PYTHON:-python3}
ROOT=$(git rev-parse --show-toplevel)
COMMIT=$(git -C "$ROOT" rev-parse --short HEAD)
TMP=${TMPDIR:-/tmp}
WORK=$(mktemp -d "${TMP%/}/shiftnote-clean.XXXXXX")
if [ -z "${KEEP:-}" ]; then
  trap 'rm -rf "$WORK"' EXIT
fi

step() { printf '\n== %s\n' "$*"; }

if ! git -C "$ROOT" diff --quiet HEAD 2>/dev/null; then
  echo "note: uncommitted changes are not part of this check; it tests commit $COMMIT only."
fi

step "export $COMMIT to $WORK"
git -C "$ROOT" archive --format=tar HEAD | tar -xf - -C "$WORK"
cd "$WORK"

# Keep the developer's own git config (hooks, templates, signing) out, as the test suite does.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
git init -q -b main
git add -A
git -c user.name=clean-install -c user.email=clean-install@example.invalid commit -qm "export of $COMMIT"

step "fresh venv with $($PY --version 2>&1)"
"$PY" -m venv .venv
export PIP_DISABLE_PIP_VERSION_CHECK=1
.venv/bin/python -m pip install -q . pytest

step "tests, importing the installed package"
# pyproject.toml puts src/ on pytest's path; clearing it makes the tests use what pip installed, so a file missing
# from the package shows up here.
.venv/bin/python -m pytest -q -p no:cacheprovider -o pythonpath=
(cd / && "$WORK/.venv/bin/python" -c '
import os, sys, shiftnote
where, venv = os.path.realpath(shiftnote.__file__), os.path.realpath(sys.prefix)
if not where.startswith(venv + os.sep):
    sys.exit(f"FAIL: shiftnote was imported from {where}, not from the new venv")
print(f"installed package: {where}")
')

step "shiftnote --version"
.venv/bin/shiftnote --version

step "shiftnote doctor"
# Warnings are expected here (no agent has run a hook in this fresh copy); only problems fail the check.
.venv/bin/shiftnote doctor

printf '\nclean install check: PASS (commit %s, %s)\n' "$COMMIT" "$($PY --version 2>&1)"
