"""Running one of the factory's agents with Codex (`codex exec`) instead of Claude Code (`claude -p`).

    from codex_agent import run
    outcome = run(prompt, cwd, writable=[...], env={...}, timeout=2700)
    outcome["result"], outcome["ok"], outcome["cost_usd"], outcome["tokens"], outcome["session_id"]

Codex runs in its `workspace-write` sandbox: it may change the checkout and nothing else (package caches are added,
so builds work), with network access for restoring packages. The person's own Codex settings are left out
(--ignore-user-config), so every developer's agents behave the same; their login, and the organisation's
guardrails in requirements.toml, still apply. The factory's own read guard runs as a hook as well.

Codex reports tokens, not dollars. The cost is an estimate from the tokens, at FACTORY_CODEX_PRICES (US dollars per
million input, cached input and output tokens), so the daily cap works the same for both.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import portable  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
PRICES = [float(p) for p in os.environ.get("FACTORY_CODEX_PRICES", "1.25,0.125,10").split(",")]
CACHES = [".nuget", ".npm", ".cache", ".gradle", ".m2", ".dotnet", ".local/share/pnpm", "Library/pnpm",
          "Library/Caches", "AppData/Local/pnpm", "AppData/Local/NuGet", "AppData/Roaming/npm-cache"]
USAGE = ("usage limit", "rate limit", "quota", "too many requests")


def available():
    return bool(shutil.which("codex"))


def toml_literal(text):
    return "'" + text.replace("'", "") + "'"


def hook_overrides(prompt_guard=False):
    """-c overrides that add the factory's guards as hooks for this session (Codex's own TOML, inline)."""
    def group(matcher, script):
        command = portable.hook(SCRIPTS / script)
        head = "matcher={}, ".format(toml_literal(matcher)) if matcher else ""
        return "{{{}hooks=[{{type=\"command\", command={}, onFailure=\"block\"}}]}}".format(head, toml_literal(command))
    overrides = ["-c", "hooks.PreToolUse=[{}]".format(group("^Bash$", "read_guard.py"))]
    if prompt_guard:
        overrides += ["-c", "hooks.UserPromptSubmit=[{}]".format(group(None, "prompt_guard.py"))]
    return overrides


def base_command(cwd, model=None, writable=()):
    home = Path.home()
    cmd = [portable.program("codex"), "exec", "--json", "--ignore-user-config", "--skip-git-repo-check",
           "--dangerously-bypass-hook-trust",            # the hooks are the factory's own, given on this command line
           "-s", "workspace-write", "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=true",
           "-C", str(cwd)] + hook_overrides()
    for folder in list(writable) + [home / c for c in CACHES]:
        if Path(folder).is_dir():
            cmd += ["--add-dir", str(folder)]
    if model:
        cmd += ["-m", model]
    return cmd


def interactive_command(cwd, instructions, writable=()):
    """An interactive Codex session for vibe mode: the person approves what needs approving, the factory's guards run
    as hooks (messages too), and the session's guidance goes in as developer instructions."""
    cmd = [portable.program("codex"), "-C", str(cwd), "-s", "workspace-write", "-c", 'approval_policy="on-request"',
           "-c", "sandbox_workspace_write.network_access=true", "--dangerously-bypass-hook-trust",
           # JSON's string escapes are TOML's too, so this is a valid TOML string
           "-c", "developer_instructions=" + json.dumps(instructions)] + hook_overrides(prompt_guard=True)
    for folder in list(writable) + [Path.home() / c for c in CACHES]:
        if Path(folder).is_dir():
            cmd += ["--add-dir", str(folder)]
    return cmd


def estimate(usage):
    fresh = max(usage.get("input_tokens", 0) - usage.get("cached_input_tokens", 0), 0)
    cached = usage.get("cached_input_tokens", 0)
    out = usage.get("output_tokens", 0) + usage.get("reasoning_output_tokens", 0)
    return round((fresh * PRICES[0] + cached * PRICES[1] + out * PRICES[2]) / 1_000_000, 4)


def run(prompt, cwd, model=None, writable=(), env=None, timeout=None):
    """Runs one agent to the end. Never raises for the agent's own failure: `ok` and `error` say what happened."""
    with tempfile.TemporaryDirectory() as tmp:
        last = Path(tmp) / "last-message.txt"
        cmd = base_command(cwd, model, writable) + ["-o", str(last), "-"]
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=dict(os.environ, **(env or {})))
        timer = threading.Timer(timeout, proc.kill) if timeout else None
        if timer:
            timer.start()
        try:
            stdout, stderr = proc.communicate(prompt)
        finally:
            if timer:
                timer.cancel()
        usage, session, errors = {}, None, []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "thread.started":
                session = event.get("thread_id")
            elif kind == "turn.completed":
                for key, value in (event.get("usage") or {}).items():
                    usage[key] = usage.get(key, 0) + (value or 0)
            elif kind in ("turn.failed", "error"):
                errors.append(str((event.get("error") or {}).get("message") or event.get("message") or event))
        result = last.read_text() if last.exists() else ""
    timed_out = timeout is not None and proc.returncode not in (0, 1) and not errors and not result
    error = "; ".join(errors) or (stderr.strip()[-1500:] if proc.returncode else "")
    return {"ok": proc.returncode == 0 and not errors, "result": result, "error": error, "timed_out": timed_out,
            "usage_limit": any(word in (error + result).lower() for word in USAGE),
            "tokens": usage, "cost_usd": estimate(usage), "session_id": session}
