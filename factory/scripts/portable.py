"""Running the factory's commands the same way on macOS, Linux and Windows.

Pipelines and scripts say `python3`, run shell scripts such as `presubmit` directly, and call `claude`; on
Windows none of that works as written. Every command the engine starts goes through here.
"""

import os
import shutil
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
NATIVE = (".exe", ".cmd", ".bat", ".com")


def program(name):
    """The full path of a program on PATH, so Windows wrappers such as claude.cmd run without a shell."""
    return shutil.which(name) or name


def bash():
    """Git for Windows' bash on Windows (not WSL's bash.exe, which would run the command inside Linux);
    plain sh everywhere else."""
    if not WINDOWS:
        return "sh"
    git = shutil.which("git")
    if git:
        for candidate in (Path(git).resolve().parents[1] / "bin" / "bash.exe",
                          Path(git).resolve().parents[1] / "usr" / "bin" / "bash.exe"):
            if candidate.exists():
                return str(candidate)
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    raise RuntimeError("Git for Windows is needed for the factory's shell steps (its bash): install it from git-scm.com")


def shell(command):
    """argv that runs a shell command line."""
    return [bash(), "-c", command]


def command(argv):
    """argv ready to start on this system: `python3` becomes this Python, and a script that is not a native
    program (presubmit) runs through bash on Windows."""
    argv = list(argv)
    if not argv:
        return argv
    if argv[0] in ("python3", "python"):
        argv[0] = sys.executable
    elif WINDOWS and Path(argv[0]).suffix.lower() not in NATIVE and Path(argv[0]).is_file():
        argv = [bash(), argv[0]] + argv[1:]
    else:
        argv[0] = program(argv[0])
    return argv


def hook(script):
    """A Claude Code hook command that runs a Python script with this Python, on any system."""
    return '"{}" "{}"'.format(Path(sys.executable).as_posix(), Path(script).as_posix())
