#!/usr/bin/env python3
"""A Claude Code PreToolUse hook: refuse a shell command that names a file agents may not read.

The factory denies Read on these paths through Claude Code's own permissions; this closes the
other door, a command such as `cat .env` or `git show HEAD:secrets/prod.json`. The patterns come
from FACTORY_DENY_READ (JSON list of globs). Exit 2 blocks the command and tells the agent why.
"""

import fnmatch
import json
import os
import re
import sys


def denied(word, patterns):
    """`**/x` also matches a bare `x`; nothing else is loosened, so `**/secrets/**` never matches every word."""
    return any(fnmatch.fnmatch(word, p) or (p.startswith("**/") and fnmatch.fnmatch(word, p[3:])) for p in patterns)


def clean(word):
    """A path as written, without a leading `./` (but keeping the dot of a name like `.env`)."""
    word = word.strip()
    while word.startswith("./"):
        word = word[2:]
    return word


def main():
    patterns = json.loads(os.environ.get("FACTORY_DENY_READ") or "[]")
    try:
        command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    except ValueError:
        return 0
    for word in re.split(r"[\s'\"=:;|&<>()]+", command):
        word = clean(word)
        if word and denied(word, patterns):
            print("The factory does not let agents read {}: it may hold secrets or personal data. "
                  "Work without it, and say so if the task cannot.".format(word), file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
