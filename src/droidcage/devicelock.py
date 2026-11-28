"""Exclusive access to the sandbox: only one DroidCage command at a time.

Why: two commands on one emulator corrupt each other. E.g. jail_selftest
pressing Home/Back during an agent run, or its unlock() silently UN-suspending
the apps of the agent's app jail mid-run.

How: an OS-level file lock (msvcrt.locking on Windows, fcntl.flock elsewhere).
The OS releases it automatically when the process ends, even on a crash or
Ctrl+C, so a dead command can never leave a stale lock behind.
"""

from __future__ import annotations

import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

LOCK_DIR = Path(__file__).resolve().parent.parent.parent / "runs"
LOCK_FILE = LOCK_DIR / "sandbox.lock"
INFO_FILE = LOCK_DIR / "sandbox.lock.info"


class SandboxBusy(RuntimeError):
    pass


def _try_lock(f) -> bool:
    if os.name == "nt":
        import msvcrt
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(f) -> None:
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


@contextmanager
def sandbox_lock(command: str | None = None):
    """Hold exclusive access to the sandbox for the duration of the block."""
    LOCK_DIR.mkdir(exist_ok=True)
    command = command or Path(sys.argv[0]).name
    f = open(LOCK_FILE, "a+")
    if f.seek(0, os.SEEK_END) == 0:
        f.write("0")       # the lock covers byte 0, so make sure it exists
        f.flush()
    if not _try_lock(f):
        f.close()
        try:
            info = json.loads(INFO_FILE.read_text())
            who = (f"{info['command']} (pid {info['pid']}, started "
                   f"{time.strftime('%H:%M:%S', time.localtime(info['started']))})")
        except (OSError, ValueError, KeyError):
            who = "another DroidCage command"
        raise SandboxBusy(f"Sandbox is busy: {who}. Wait for it to finish, then try again.")
    try:
        INFO_FILE.write_text(json.dumps(
            {"command": command, "pid": os.getpid(), "started": time.time()}))
        yield
    finally:
        _unlock(f)
        f.close()


def run_exclusive(main, command: str | None = None) -> None:
    """Run a script's main() while holding the lock; print a clean message if busy."""
    try:
        with sandbox_lock(command):
            main()
    except SandboxBusy as e:
        print(f"\n{e}")
        sys.exit(2)
