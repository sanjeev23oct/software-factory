"""The factory's commands start the same way on macOS, Linux and Windows."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "factory" / "scripts"))
import portable  # noqa: E402


class PortableTest(unittest.TestCase):
    def test_python3_becomes_this_python_everywhere(self):
        self.assertEqual([sys.executable, "lint.py"], portable.command(["python3", "lint.py"]))

    def test_on_windows_a_shell_script_runs_through_gits_bash(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = Path(tmp) / "Git" / "cmd" / "git.exe"
            bash = Path(tmp) / "Git" / "bin" / "bash.exe"
            for path in (git, bash):
                path.parent.mkdir(parents=True)
                path.write_text("")
            presubmit = Path(tmp) / "presubmit"
            presubmit.write_text("#!/bin/sh\n")
            with patch.object(portable, "WINDOWS", True), \
                    patch.object(portable.shutil, "which", side_effect=lambda name: str(git) if name == "git" else None):
                self.assertEqual([str(bash.resolve()), str(presubmit)], portable.command([str(presubmit)]))
                self.assertEqual([str(bash.resolve()), "-c", "grep -c x f"], portable.shell("grep -c x f"))

    def test_never_wsls_bash(self):
        with patch.object(portable, "WINDOWS", True), \
                patch.object(portable.shutil, "which", side_effect=lambda name: r"C:\Windows\System32\bash.exe" if name == "bash" else None):
            with self.assertRaises(RuntimeError):
                portable.bash()

    def test_wrappers_like_claude_cmd_are_found(self):
        with patch.object(portable.shutil, "which", return_value=r"C:\Users\a\AppData\Roaming\npm\claude.cmd"):
            self.assertEqual(r"C:\Users\a\AppData\Roaming\npm\claude.cmd", portable.program("claude"))

    def test_elsewhere_scripts_run_as_they_are(self):
        with tempfile.TemporaryDirectory() as tmp:
            presubmit = Path(tmp) / "presubmit"
            presubmit.write_text("#!/bin/sh\n")
            with patch.object(portable, "WINDOWS", False):
                self.assertEqual(str(presubmit), portable.command([str(presubmit)])[0].replace("\\\\", "\\\\"))

    def test_hook_commands_use_this_python_and_forward_slashes(self):
        command = portable.hook(Path("C:/Program Files/x/prompt_guard.py"))
        self.assertTrue(command.startswith('"' + Path(sys.executable).as_posix() + '"'))
        self.assertTrue(command.endswith('/prompt_guard.py"'))
