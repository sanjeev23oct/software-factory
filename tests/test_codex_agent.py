"""The factory's agents can run with Codex instead of Claude Code; allowed values don't resurface as smaller ones."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "factory"))
sys.path.insert(0, str(ROOT / "factory" / "scripts"))
import codex_agent  # noqa: E402
import factory as core  # noqa: E402
import pii  # noqa: E402


class CodexTest(unittest.TestCase):
    def test_codex_runs_sandboxed_with_the_factorys_guard_and_without_personal_settings(self):
        cmd = codex_agent.base_command(Path("/work/checkout"))
        self.assertEqual(["exec", "--json", "--ignore-user-config"], cmd[1:4])
        self.assertIn("workspace-write", cmd)
        self.assertIn("read_guard.py", " ".join(cmd))

    def test_the_engine_hands_each_agent_to_codex_when_asked(self):
        out = {"ok": True, "result": "done", "error": "", "timed_out": False, "usage_limit": False,
               "tokens": {}, "cost_usd": 0.02, "session_id": "t1"}
        with patch.object(core, "AGENT", "codex"), patch.object(codex_agent, "run", return_value=out):
            self.assertEqual(0.02, core.run_headless({"agent": "spec", "prompt": "x", "cwd": "/tmp"}))

    def test_an_allowed_value_does_not_come_back_as_a_smaller_match_inside_it(self):
        self.assertEqual([], pii.find("card 4539 1488 0343 6467", allow=[r"^4539 1488 0343 6467$"]))
