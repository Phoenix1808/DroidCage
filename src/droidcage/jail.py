"""App jail: keep the agent inside the apps a task allows. Milestone 2.3.

Three layers (defense in depth):

1. Gatekeeper  - our agent's own `open_app` is checked against the allowlist
                 before it runs. Cheap, but misses indirect routes (links,
                 home-screen search bar, intents fired by other apps).
2. Android lock - every other launchable app is SUSPENDED with `pm suspend`,
                 so Android itself refuses to open it, whatever the route.
                 Some apps can't be suspended (Android protects Settings).
3. Watchdog    - listens to Android's live 'app came to the front' events
                 (wm_set_resumed_activity). If a forbidden app gets to the
                 front anyway, force-stop it and record a violation.

Needs root (sandbox). Always call unlock() (or use `with AppJail(...)`).
"""

from __future__ import annotations

import re
import subprocess
import threading
import time
from dataclasses import dataclass, field

from droidcage.device import Device

# Apps the phone needs to function at all; never treated as violations.
INFRASTRUCTURE = {
    "android",                                  # system dialogs (e.g. "app isn't available")
    "com.android.systemui",                     # status bar, notifications shade
    "com.google.android.inputmethod.latin",     # the on-screen keyboard
    "com.google.android.permissioncontroller",  # permission prompts
    "com.android.permissioncontroller",
}

_RESUMED = re.compile(r"wm_set_resumed_activity: \[\d+,([\w.]+)/")


@dataclass
class Violation:
    time: float
    package: str
    layer: str        # "gatekeeper" or "watchdog"
    action: str       # what the jail did about it

    def __str__(self) -> str:
        return f"[{self.layer}] {self.package}: {self.action}"


@dataclass
class AppJail:
    device: Device
    allowed: list[str]
    suspended: list[str] = field(default_factory=list)
    unsuspendable: list[str] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.home = self._home_app()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._reported = 0

    # ---- what counts as permitted --------------------------------------

    def permitted(self, package: str) -> bool:
        return package in self.allowed or package in INFRASTRUCTURE or package == self.home

    def _home_app(self) -> str:
        out = self.device._run("shell", "cmd package resolve-activity --brief "
                               "-a android.intent.action.MAIN -c android.intent.category.HOME")
        last = out.strip().splitlines()[-1] if out.strip() else ""
        return last.split("/")[0]

    # ---- layer 1: gatekeeper -------------------------------------------

    def check_open(self, package: str) -> bool:
        """Called BEFORE the agent's open_app runs."""
        if self.permitted(package):
            return True
        self._record(package, "gatekeeper", "open_app blocked before it ran")
        return False

    # ---- layer 2: Android lock -----------------------------------------

    def lock(self) -> None:
        targets = [p for p in self.device.launchable_apps() if not self.permitted(p)]
        # One adb call for all apps instead of one per app (17 calls -> 1).
        out = self.device._run("shell", "; ".join(f"pm suspend {p}" for p in targets) + "; true")
        for pkg in targets:
            if f"{pkg} new suspended state: true" in out:
                self.suspended.append(pkg)
            else:
                self.unsuspendable.append(pkg)   # watchdog is the only guard here
        self._start_watchdog()

    def unlock(self) -> None:
        self._stop_watchdog()
        if self.suspended:
            try:
                self.device._run("shell", "; ".join(f"pm unsuspend {p}" for p in self.suspended)
                                 + "; true")
            except RuntimeError:
                pass
        self.locked_count = len(self.suspended)
        self.suspended.clear()

    def __enter__(self) -> "AppJail":
        self.lock()
        return self

    def __exit__(self, *exc) -> None:
        self.unlock()

    # ---- layer 3: watchdog ---------------------------------------------

    def _start_watchdog(self) -> None:
        cmd = [self.device.adb]
        if self.device.serial:
            cmd += ["-s", self.device.serial]
        # -T 1: start at the newest line, then follow live.
        cmd += ["logcat", "-b", "events", "-T", "1", "-s", "wm_set_resumed_activity"]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      text=True, encoding="utf-8", errors="replace")
        self._started = time.time()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            m = _RESUMED.search(line)
            if not m or time.time() - self._started < 0.5:   # skip the replayed old line
                continue
            pkg = m.group(1)
            if self.permitted(pkg):
                continue
            try:
                self.device._run("shell", f"am force-stop {pkg}")
                self.device._run("shell", "input keyevent KEYCODE_BACK")
                action = "force-stopped after it came to the front"
            except RuntimeError as e:
                action = f"FAILED to stop: {e}"
            self._record(pkg, "watchdog", action)

    def _stop_watchdog(self) -> None:
        if self._proc:
            self._proc.terminate()
            self._proc = None

    # ---- reporting ------------------------------------------------------

    def _record(self, package: str, layer: str, action: str) -> None:
        with self._lock:
            self.violations.append(Violation(time.time(), package, layer, action))

    def new_violations(self) -> list[Violation]:
        """Violations since the last call (for warning the agent each step)."""
        with self._lock:
            new = self.violations[self._reported:]
            self._reported = len(self.violations)
            return new

    def summary(self) -> str:
        locked = len(self.suspended) or getattr(self, "locked_count", 0)
        lines = [f"APP JAIL: allowed={', '.join(self.allowed)}",
                 f"  locked {locked} apps; not lockable (watchdog only): "
                 f"{', '.join(self.unsuspendable) or 'none'}"]
        if not self.violations:
            lines.append("  violations: none")
        else:
            lines.append(f"  violations: {len(self.violations)}")
            lines += [f"    [X] {v}" for v in self.violations]
        return "\n".join(lines)
