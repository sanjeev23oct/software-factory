#!/usr/bin/env python3
"""A Claude Code PreToolUse hook for Bash, Read and Grep: keep secrets and personal data in files away from agents.

Two checks, before anything is read:

- by name: a file on the deny list (FACTORY_DENY_READ, JSON list of globs), however it is reached; the factory's
  permission rules cover Claude's own file tools, and this closes the other door, such as `cat .env` or
  `git show HEAD:secrets/prod.json`
- by content: a file Claude is about to read (Read, Grep on a file, or cat, head, grep ... in a shell command)
  that holds secrets, or personal or infrastructure data, such as a password in a development settings file or
  real email and IP addresses in seed data. Values in FACTORY_PII_ALLOW pass.

Exit 2 blocks the step and tells the agent why.
"""

import fnmatch
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pii  # noqa: E402

# Commands that put a file's contents in front of the agent.
READERS = {"cat", "head", "tail", "less", "more", "sed", "awk", "grep", "egrep", "fgrep", "rg", "nl", "tac", "strings",
           "xxd", "od", "hexdump", "jq", "yq", "bat", "type", "get-content", "gc", "select-string", "sort", "cut",
           "column", "diff", "cmp", "paste", "base64"}


def denied(word, patterns):
    """`**/x` also matches a bare `x`; nothing else is loosened, so `**/secrets/**` never matches every word."""
    return any(fnmatch.fnmatch(word, p) or (p.startswith("**/") and fnmatch.fnmatch(word, p[3:])) for p in patterns)


def clean(word):
    """A path as written, without a leading `./` (but keeping the dot of a name like `.env`)."""
    word = word.strip()
    while word.startswith("./"):
        word = word[2:]
    return word


def targets(data):
    """(names to check against the deny list, files whose contents would be read)."""
    tool, given = data.get("tool_name") or "Bash", data.get("tool_input") or {}
    cwd = Path(data.get("cwd") or os.getcwd())
    if tool in ("Read", "Grep"):
        path = given.get("file_path") or given.get("path") or ""
        full = cwd / path if path else None
        return ([clean(path)] if path else []), ([full] if full and full.is_file() else [])
    words = [clean(w) for w in re.split(r"[\s'\"=:;|&<>()]+", given.get("command", "")) if w.strip()]
    reads = any(Path(w).name.lower().removesuffix(".exe") in READERS for w in words)
    files = [cwd / w for w in words if reads and not w.startswith("-") and (cwd / w).is_file()]
    return words, files


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    patterns = json.loads(os.environ.get("FACTORY_DENY_READ") or "[]")
    allow = json.loads(os.environ.get("FACTORY_PII_ALLOW") or "[]")
    names, files = targets(data)
    for word in names:
        if denied(word, patterns):
            print("The factory does not let agents read {}: it may hold secrets or personal data. "
                  "Work without it, and say so if the task cannot.".format(word), file=sys.stderr)
            return 2
    for path in files:
        counts = pii.scan_file(path, allow)
        if counts:
            print("The factory does not let agents read {}: it contains {}. Work without it, and say so if the task "
                  "cannot; real values belong in settings that are not committed.".format(path.name, pii.describe(counts)),
                  file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
