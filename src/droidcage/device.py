"""Talk to an Android device/emulator through ADB.

This is the "hands and eyes" of DroidCage: read what's on screen, and
(later) tap / type / swipe.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass


def find_adb() -> str:
    """Locate adb: PATH first, then the default Android SDK location."""
    on_path = shutil.which("adb")
    if on_path:
        return on_path
    sdk = os.environ.get("ANDROID_HOME") or os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"
    )
    candidate = os.path.join(sdk, "platform-tools", "adb.exe" if os.name == "nt" else "adb")
    if os.path.exists(candidate):
        return candidate
    raise FileNotFoundError("adb not found. Install Android SDK platform-tools.")


@dataclass
class UIElement:
    """One thing on screen the agent could look at or interact with."""

    index: int
    text: str
    desc: str          # content-description (accessibility label)
    resource_id: str
    cls: str           # widget class, e.g. android.widget.Button
    clickable: bool
    bounds: tuple[int, int, int, int]  # left, top, right, bottom

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.bounds
        return (l + r) // 2, (t + b) // 2

    def describe(self) -> str:
        """Compact one-line form, which is what we'll send to the LLM."""
        label = self.text or self.desc or self.resource_id.split("/")[-1] or "(no label)"
        kind = self.cls.split(".")[-1]
        tap = " [clickable]" if self.clickable else ""
        return f'[{self.index}] {kind} "{label}"{tap}'


def _parse_bounds(raw: str) -> tuple[int, int, int, int]:
    # Format: "[left,top][right,bottom]"
    nums = raw.replace("][", ",").strip("[]").split(",")
    l, t, r, b = (int(n) for n in nums)
    return l, t, r, b


class Device:
    def __init__(self, serial: str | None = None):
        self.adb = find_adb()
        self.serial = serial

    def _run(self, *args: str) -> str:
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if result.returncode != 0:
            raise RuntimeError(f"adb failed: {' '.join(args)}\n{result.stderr.strip()}")
        return result.stdout

    # ---- eyes ---------------------------------------------------------

    def dump_ui_xml(self) -> str:
        """Ask the phone for its current UI hierarchy as XML."""
        self._run("shell", "uiautomator", "dump", "/sdcard/droidcage_ui.xml")
        return self._run("shell", "cat", "/sdcard/droidcage_ui.xml")

    def read_screen(self) -> list[UIElement]:
        """Return the meaningful elements on screen (skips empty layout boxes)."""
        root = ET.fromstring(self.dump_ui_xml())
        elements: list[UIElement] = []
        for node in root.iter("node"):
            text = node.get("text", "")
            desc = node.get("content-desc", "")
            clickable = node.get("clickable") == "true"
            # Keep only nodes that carry a label or can be interacted with.
            if not (text or desc or clickable):
                continue
            elements.append(
                UIElement(
                    index=len(elements),
                    text=text,
                    desc=desc,
                    resource_id=node.get("resource-id", ""),
                    cls=node.get("class", ""),
                    clickable=clickable,
                    bounds=_parse_bounds(node.get("bounds", "[0,0][0,0]")),
                )
            )
        return elements

    def current_app(self) -> str:
        """Package name of the app in the foreground."""
        out = self._run("shell", "dumpsys", "window")
        for line in out.splitlines():
            if "mCurrentFocus" in line and "/" in line:
                return line.split()[-1].split("/")[0].rstrip("}")
        return "unknown"

    # ---- safety -------------------------------------------------------

    def ensure_emulator(self) -> None:
        """Refuse to control anything that isn't an emulator.

        DroidCage must never act on a real phone by accident.
        """
        is_emu = self._run("shell", "getprop", "ro.kernel.qemu").strip() == "1" or \
            self._run("shell", "getprop", "ro.boot.qemu").strip() == "1"
        if not is_emu:
            raise RuntimeError("Connected device is NOT an emulator. DroidCage refuses to run.")

    # ---- hands --------------------------------------------------------

    def tap(self, x: int, y: int) -> None:
        self._run("shell", "input", "tap", str(x), str(y))

    def tap_element(self, el: UIElement) -> None:
        self.tap(*el.center)

    def type_text(self, text: str) -> None:
        """Type into the focused text field.

        `adb shell input text` needs spaces as %s and shell characters escaped.
        """
        escaped = ""
        for ch in text:
            if ch == " ":
                escaped += "%s"
            elif ch in "\\\"'()&<>;|*~`$!?#":
                escaped += "\\" + ch
            else:
                escaped += ch
        self._run("shell", "input", "text", escaped)

    def swipe(self, direction: str) -> None:
        """Swipe the screen: up / down / left / right (finger movement direction)."""
        w, h = self.screen_size()
        cx, cy = w // 2, h // 2
        dx, dy = w // 3, h // 3
        moves = {
            "up": (cx, cy + dy, cx, cy - dy),
            "down": (cx, cy - dy, cx, cy + dy),
            "left": (cx + dx, cy, cx - dx, cy),
            "right": (cx - dx, cy, cx + dx, cy),
        }
        if direction not in moves:
            raise ValueError(f"unknown swipe direction: {direction}")
        x1, y1, x2, y2 = moves[direction]
        self._run("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), "300")

    def back(self) -> None:
        self._run("shell", "input", "keyevent", "KEYCODE_BACK")

    def home(self) -> None:
        self._run("shell", "input", "keyevent", "KEYCODE_HOME")

    def enter(self) -> None:
        self._run("shell", "input", "keyevent", "KEYCODE_ENTER")

    def screen_size(self) -> tuple[int, int]:
        # Output like: "Physical size: 1080x2400"
        out = self._run("shell", "wm", "size").strip().splitlines()[-1]
        w, h = out.split(":")[-1].strip().split("x")
        return int(w), int(h)
