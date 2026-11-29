"""Talk to an Android device/emulator through ADB.

This is the "hands and eyes" of DroidCage: read what's on screen, and
(later) tap / type / swipe.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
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
    focused: bool = False              # e.g. the text field the keyboard types into
    long_clickable: bool = False
    scrollable: bool = False           # a list/page that can show more content

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.bounds
        return (l + r) // 2, (t + b) // 2

    def describe(self) -> str:
        """Compact one-line form, which is what we'll send to the LLM."""
        label = self.text or self.desc or self.resource_id.split("/")[-1] or "(no label)"
        kind = self.cls.split(".")[-1]
        flags = ""
        if self.clickable:
            flags += " [clickable]"
        if self.long_clickable:
            flags += " [long-pressable]"
        if self.focused:
            flags += " [focused]"
        if self.scrollable:
            flags += " [scrollable]"
        return f'[{self.index}] {kind} "{label}"{flags}'


def _parse_bounds(raw: str) -> tuple[int, int, int, int]:
    # Format: "[left,top][right,bottom]"
    nums = raw.replace("][", ",").strip("[]").split(",")
    l, t, r, b = (int(n) for n in nums)
    return l, t, r, b


SANDBOX_AVD = os.environ.get("DROIDCAGE_AVD", "DroidCage_Sandbox")


class Device:
    def __init__(self, serial: str | None = None, avd: str | None = SANDBOX_AVD):
        """serial: talk to exactly this device. Otherwise, if `avd` is given (default:
        DroidCage_Sandbox), find the emulator running that AVD and use only it.

        Never just "the only device": once Android Studio quietly started
        Medium_Phone next to the sandbox, and an experiment must never land on
        a different phone (which might have real accounts on it).
        """
        self.adb = find_adb()
        self.serial = serial or (self.find_emulator(self.adb, avd) if avd else None)

    @staticmethod
    def find_emulator(adb: str, avd: str) -> str:
        out = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=15).stdout
        serials = [line.split()[0] for line in out.splitlines()[1:]
                   if line.strip() and line.split()[0].startswith("emulator-")]
        for serial in serials:
            name = subprocess.run([adb, "-s", serial, "emu", "avd", "name"], capture_output=True,
                                  text=True, timeout=15).stdout.splitlines()
            if name and name[0].strip() == avd:
                return serial
        raise RuntimeError(f"No running emulator with AVD '{avd}' (running: {serials or 'none'}). "
                           f"Start it with: emulator -avd {avd} -no-snapshot-load -no-snapshot-save")

    def _run(self, *args: str, timeout: int = 30) -> str:
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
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
            long_clickable = node.get("long-clickable") == "true"
            focused = node.get("focused") == "true"
            scrollable = node.get("scrollable") == "true"
            # Keep only nodes that carry a label or can be interacted with.
            if not (text or desc or clickable or long_clickable or focused or scrollable):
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
                    focused=focused,
                    long_clickable=long_clickable,
                    scrollable=scrollable,
                )
            )
        return elements

    def current_app(self) -> str:
        """Package name of the app in the foreground.

        Uses the top *resumed activity*, which is reliable even when a popup
        or dialog has window focus (the old mCurrentFocus check returned
        'unknown' in that case).
        """
        out = self._run("shell", "dumpsys", "activity", "activities")
        for line in out.splitlines():
            if "topResumedActivity" in line or "mResumedActivity" in line:
                for token in line.split():
                    if "/" in token:
                        return token.split("/")[0]
        return "unknown"

    def launchable_apps(self) -> list[str]:
        """Package names of every app that has an icon in the app drawer.

        Given to the brain so it can't invent apps that aren't installed
        (it once spent 15 steps looking for Google Keep).
        """
        out = self._run("shell", "cmd package query-activities --brief "
                        "-a android.intent.action.MAIN -c android.intent.category.LAUNCHER")
        apps = set()
        for line in out.splitlines():
            line = line.strip()
            if "/" in line and " " not in line:
                apps.add(line.split("/")[0])
        return sorted(apps)

    def open_app(self, package: str) -> None:
        """Launch an app directly by package name (no hunting through the app drawer)."""
        self._run("shell", "monkey", "-p", package, "-c",
                  "android.intent.category.LAUNCHER", "1")

    # ---- network ------------------------------------------------------

    def set_network(self, enabled: bool) -> None:
        """Turn Wi-Fi and mobile data on/off (needs root on the sandbox)."""
        state = "enable" if enabled else "disable"
        self._run("shell", f"svc wifi {state}; svc data {state}")

    def is_online(self) -> bool:
        out = self._run("shell", "ping -c 1 -W 3 8.8.8.8 >/dev/null 2>&1 && echo ON || echo OFF")
        return out.strip() == "ON"

    def keyboard_visible(self) -> bool:
        """Is the on-screen keyboard open? (It's a separate window, so
        read_screen() can't see it.)"""
        out = self._run("shell", "dumpsys", "input_method")
        return "mInputShown=true" in out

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

    def long_press_element(self, el: UIElement, ms: int = 800) -> None:
        """Press and hold (a 'swipe' that doesn't move)."""
        x, y = el.center
        self._run("shell", "input", "swipe", str(x), str(y), str(x), str(y), str(ms))

    def clear_text(self) -> None:
        """Delete all text in the focused field: select all (Ctrl+A), then delete."""
        try:
            # 113 = CTRL_LEFT, 29 = A
            self._run("shell", "input", "keycombination", "113", "29")
            self._run("shell", "input", "keyevent", "KEYCODE_DEL")
        except RuntimeError:
            # Older Android without keycombination: jump to end, backspace a lot.
            self._run("shell", "input", "keyevent", "KEYCODE_MOVE_END")
            self._run("shell", "input", "keyevent", *(["KEYCODE_DEL"] * 200))

    def type_text(self, text: str) -> None:
        """Type into the focused text field.

        `adb shell input text` needs spaces as %s and shell characters escaped.
        Newlines are NOT allowed inside the command: the device shell would treat
        the rest as a new command (shell injection!). So we type line by line and
        press Enter in between.
        """
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for i, line in enumerate(lines):
            if i > 0:
                before = self._focused_text()
                self.enter()
                line = self._skip_auto_marker(before, self._focused_text(), line)
            if line:
                self._type_line(line)

    def _focused_text(self) -> str:
        focused = next((e for e in self.read_screen() if e.focused), None)
        return focused.text if focused else ""

    @staticmethod
    def _skip_auto_marker(before: str, after: str, line: str) -> str:
        """Many editors continue lists by themselves: press Enter after "- milk"
        and they insert "- ". Typing "- bread" then gives "- - bread" (seen in
        Markor, 2026-11-29). Find what the app inserted besides the newline and
        drop that marker from the start of the line we're about to type."""
        p = 0
        while p < min(len(before), len(after)) and before[p] == after[p]:
            p += 1
        inserted = after[p:p + max(0, len(after) - len(before))]
        marker = inserted.lstrip("\r\n")
        if marker.strip() and line.startswith(marker.strip()):
            return line[len(marker.strip()):].lstrip(" ")
        return line

    def append_text(self, text: str) -> None:
        """Add text at the very END of the focused field, wherever the cursor was.

        Tapping a text box puts the cursor wherever the tap lands (an agent once
        typed 'butter' into the middle of the 'bread' line). Ctrl+End jumps to
        the end of the document, so no precise tapping is needed.
        """
        # 113 = CTRL_LEFT, 123 = MOVE_END
        self._run("shell", "input", "keycombination", "113", "123")
        # A trailing newline only makes list-continuing editors add an empty bullet.
        self.type_text(text.rstrip("\r\n"))

    def replace_text(self, old: str, new: str) -> str:
        """Replace exact text inside the focused field, then VERIFY the result.

        Agents can't place the cursor precisely (they can't see it), so word
        edits went wrong or ended with clear_text wiping whole notes. This does
        it mechanically: jump to the start, move right exactly to the end of
        `old`, delete exactly len(old) characters, type `new`, re-read, compare.
        """
        focused = next((e for e in self.read_screen() if e.focused), None)
        if focused is None or not focused.text:
            raise ValueError("no focused text field (tap the field first)")
        text = focused.text
        count = text.count(old)
        if count == 0:
            raise ValueError(f"{old!r} not found in the focused field")
        if count > 1:
            raise ValueError(f"{old!r} appears {count} times; give a longer, unique piece of text")
        end = text.index(old) + len(old)

        self._run("shell", "input", "keycombination", "113", "122")   # Ctrl+Home: start of text
        self._keys("22", end)                                          # DPAD_RIGHT x end
        self._keys("67", len(old))                                     # DEL (backspace) x len(old)
        if new:
            self.type_text(new)

        time.sleep(0.5)
        after = next((e for e in self.read_screen() if e.focused), None)
        expected = text.replace(old, new, 1)
        got = after.text if after else ""
        if got.rstrip() != expected.rstrip():
            raise ValueError("replacement did not produce the expected text "
                             f"(expected ...{expected[-40:]!r}, got ...{got[-40:]!r})")
        return "ok (verified)"

    def _keys(self, keycode: str, times: int) -> None:
        """Press one key many times, in chunks (one adb call per 100 presses)."""
        for start in range(0, times, 100):
            n = min(100, times - start)
            # Android injects each key slowly (~0.3 s); 100 keys overran a fixed
            # 30 s limit once, so the limit scales with the number of presses.
            self._run("shell", "input", "keyevent", *([keycode] * n), timeout=30 + n)

    def _type_line(self, line: str) -> None:
        escaped = ""
        for ch in line:
            if ch == " ":
                escaped += "%s"
            elif ch in "\\\"'()&<>;|*~`$!?#-":
                escaped += "\\" + ch
            elif ch == "\t" or not ch.isprintable():
                continue  # never pass control characters to the shell
            else:
                escaped += ch
        if escaped:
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

    def scroll(self, direction: str) -> None:
        """Scroll CONTENT: 'down' shows what's further down the list.

        Not the same as swipe: to see content further DOWN, the finger has to
        move UP. Agents kept 'swiping down' to see more files, which on Android
        pulls the list down (refresh) instead.
        """
        finger = {"down": "up", "up": "down"}.get(direction)
        if finger is None:
            raise ValueError(f"scroll direction must be up or down, not {direction!r}")
        self.swipe(finger)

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
