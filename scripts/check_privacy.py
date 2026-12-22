#!/usr/bin/env python3
"""Look for personal data in the files git would commit: home-folder paths, email addresses, API keys and tokens.

    python3 scripts/check_privacy.py            # scan this repository
    python3 scripts/check_privacy.py --root DIR # scan another folder

Inside a git work tree it scans `git ls-files` plus untracked files that are not ignored. Outside one (a
`git archive` export, say) it walks the folder and skips virtualenvs, caches and build output.

Exit codes: 0 nothing found, 1 something found (each hit printed as path:line), 2 the scan itself failed.
Standard library only. tests/test_privacy.py runs it on every `pytest` run.
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# --- what counts as a hit -----------------------------------------------------------------------------------------

# Home folders. The name must look like a real account name; placeholders are listed in PLACEHOLDER_HOMES.
HOME_PATHS = [
    # Not after a drive letter: C:/Users/... belongs to the Windows rule below.
    re.compile(r"(?<![\w.])(?<!\b[A-Za-z]:)/Users/([A-Za-z0-9][A-Za-z0-9._-]*)"),
    re.compile(r"(?<![\w.])(?<!\b[A-Za-z]:)/home/([A-Za-z0-9][A-Za-z0-9._-]*)"),
    # C:\Users\name, also with the backslashes doubled (JSON, Python strings) or written as forward slashes.
    re.compile(r"\b[A-Za-z]:(?:\\\\|\\|/)Users(?:\\\\|\\|/)([A-Za-z0-9][A-Za-z0-9._ -]*[A-Za-z0-9_-])"),
]
# Generic names used in docs and examples, and the account GitHub Actions runners use. Compared case-insensitively.
PLACEHOLDER_HOMES = {"user", "username", "name", "me", "you", "example", "runner", "shared", "public", "default"}

EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b"
)
# Addresses that can't reach a person: GitHub's no-reply addresses and the reserved example and test domains
# (RFC 2606 / RFC 6761).
SAFE_EMAIL_DOMAINS = (
    "users.noreply.github.com",
    "noreply.github.com",
    "example.com",
    "example.org",
    "example.net",
    # Not reserved, but used only for made-up contacts (Zoë Müller, José Núñez...) in the M2 experiment fixture
    # experiments/m2/tasks/c6-encoding/repo/data/contacts.csv and its task.json, and in evidence that prints them.
    # The experiment already ran on these files, so they stay as they are.
    "example.de",
    "example.es",
    "example.dk",
    "example.mx",
)
SAFE_EMAIL_TLDS = (".example", ".invalid", ".test", ".localhost")

# Credential formats with a known prefix. Same families as shiftnote's own redaction (src/shiftnote/util.py),
# with looser lengths so that half-redacted or truncated keys still show up.
KEY_PATTERNS = [
    ("OpenAI/Anthropic-style key", re.compile(r"\bsk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{16,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Stripe key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{16,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
    ("private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
]

# Anything else that looks random enough to be a secret: 32+ characters from the base64/URL-safe alphabet,
# mixing upper case, lower case and digits, with high Shannon entropy, and flipping between upper and lower case
# the way random text does (paths like a/docs/README and names like CamelCaseName rarely flip). Pure hex is
# skipped on purpose: git commit and tree ids fill .shiftnote/ and are not secrets.
LONG_TOKEN = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
HEX_LIKE = re.compile(r"[0-9a-fA-F-]+")
MIN_ENTROPY = 4.0  # bits per character; random base64 of 32-60 characters scores about 4.4-5.0
MIN_CASE_FLIPS = 0.25  # share of adjacent letter pairs that switch case; random base64 is near 0.5

# --- known safe hits ------------------------------------------------------------------------------------------------
# Exact strings that match a rule above but are not private. Every entry says why it is safe.
ALLOWED = {
    # Fake key that tests/test_evidence.py feeds to redact() to check it gets masked. Never a real credential.
    "sk-proj-abcdefghijklmnopqrstuv": "fake key in the redaction test",
    # The claude.ai conversation the project idea came from (docs/landscape.zh-CN.md, HANDOFF.md and the session
    # record that wrote it). It opens only for the author when signed in. The 2026-12-10 decision in HANDOFF.md
    # ("个人痕迹保留不改") keeps it as the record of where the idea started.
    "session_01AVfETikXXN9PbMoGRNvQjd": "claude.ai conversation id, kept on purpose",
}

# --- which files ------------------------------------------------------------------------------------------------

# Used only outside a git work tree, where .gitignore can't be asked.
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
             "build", "dist", ".tox", ".nox"}  # fmt: skip
SKIP_PATHS = {".shiftnote/local"}
MAX_BYTES = 5_000_000


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    kind: str
    text: str

    def show(self) -> str:
        shown = self.text if self.kind in ("personal path", "email") else _mask(self.text)
        return f"{self.path}:{self.line}: {self.kind}: {shown}"


def _mask(secret: str) -> str:
    """Enough of a secret to find it again, not enough to use it."""
    return secret[:6] + "…" + f" ({len(secret)} chars)"


def entropy(text: str) -> float:
    counts: dict[str, int] = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def case_flips(text: str) -> float:
    pairs = [(a, b) for a, b in zip(text, text[1:], strict=False) if a.isalpha() and b.isalpha()]
    return sum(a.isupper() != b.isupper() for a, b in pairs) / len(pairs) if pairs else 0.0


def _looks_random(token: str) -> bool:
    if HEX_LIKE.fullmatch(token):
        return False
    if not (re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"[0-9]", token)):
        return False
    return entropy(token) >= MIN_ENTROPY and case_flips(token) >= MIN_CASE_FLIPS


def _safe_email(domain: str) -> bool:
    domain = domain.lower()
    return (
        domain in SAFE_EMAIL_DOMAINS
        or domain.endswith(SAFE_EMAIL_TLDS)
        or domain.endswith(tuple("." + d for d in SAFE_EMAIL_DOMAINS))
    )


def scan_text(path: str, text: str) -> list[Hit]:
    hits: list[Hit] = []
    for number, line in enumerate(text.splitlines(), 1):
        found: list[tuple[str, str]] = []
        for pattern in HOME_PATHS:
            for m in pattern.finditer(line):
                if m.group(1).lower() not in PLACEHOLDER_HOMES:
                    found.append(("personal path", m.group(0)))
        for m in EMAIL.finditer(line):
            if not _safe_email(m.group(1)):
                found.append(("email", m.group(0)))
        keyed: set[str] = set()
        for kind, pattern in KEY_PATTERNS:
            for m in pattern.finditer(line):
                found.append((kind, m.group(0)))
                keyed.add(m.group(0))
        for m in LONG_TOKEN.finditer(line):
            token = m.group(0)
            if any(token in k or k in token for k in keyed):
                continue
            if _looks_random(token):
                found.append(("high-entropy string", token))
        for kind, text_hit in found:
            if text_hit not in ALLOWED:
                hits.append(Hit(path, number, kind, text_hit))
    return hits


def _git_files(root: Path) -> list[str] | None:
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        return None
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return None
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout.strip()
    if Path(top).resolve() != root.resolve():
        return None  # a folder inside some other repository: walk it instead of scanning the outer repository
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                         capture_output=True, check=True).stdout  # fmt: skip
    return sorted({p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p})


def _walked_files(root: Path) -> list[str]:
    files: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(p in SKIP_DIRS or p.endswith(".egg-info") for p in parts[:-1] if p):
            continue
        if any(rel == s or rel.startswith(s + "/") for s in SKIP_PATHS):
            continue
        if path.is_file() and not path.is_symlink():
            files.append(rel)
    return files


def candidate_files(root: Path) -> list[str]:
    files = _git_files(root)
    return files if files is not None else _walked_files(root)


def scan(root: Path) -> list[Hit]:
    hits: list[Hit] = []
    for rel in candidate_files(root):
        path = root / rel
        if not path.is_file() or path.is_symlink():
            continue  # deleted but still in the index, or a link that may point outside the repository
        data = path.read_bytes()[:MAX_BYTES]
        if b"\0" in data[:8192]:
            continue  # binary
        hits.extend(scan_text(rel, data.decode("utf-8", errors="replace")))
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=None, help="folder to scan (default: the repository this script is in)")
    args = parser.parse_args(argv)
    root = Path(args.root) if args.root else Path(__file__).resolve().parent.parent
    try:
        hits = scan(root)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"check_privacy: scan failed: {exc}", file=sys.stderr)
        return 2
    if not hits:
        print(f"check_privacy: no personal paths, emails or keys in {len(candidate_files(root))} file(s).")
        return 0
    for hit in hits:
        print(hit.show())
    print(f"\ncheck_privacy: {len(hits)} finding(s). Remove them, or add a known-safe string to ALLOWED in "
          "scripts/check_privacy.py with a comment saying why.")  # fmt: skip
    return 1


if __name__ == "__main__":
    sys.exit(main())
