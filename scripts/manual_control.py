r"""Control the emulator by typing commands: YOU play the "brain".

Later, Gemini will send exactly these commands instead of you.

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\manual_control.py

Commands:
    tap <n>          tap element number n from the list
    long_press <n>   press and hold element n
    type <text>      type text into the focused field
    clear_text       delete all text in the focused field
    swipe <dir>      swipe up / down / left / right
    back | home | enter
    quit
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import Device  # noqa: E402


def show(elements) -> None:
    print("\n" + "-" * 70)
    for el in elements:
        print(el.describe())
    print("-" * 70)


def main() -> None:
    device = Device()
    device.ensure_emulator()
    print("Connected to emulator. Type 'quit' to stop.")

    while True:
        elements = device.read_screen()
        show(elements)
        cmd = input("command> ").strip()
        if not cmd:
            continue
        name, _, arg = cmd.partition(" ")
        try:
            if name == "quit":
                break
            elif name == "tap":
                device.tap_element(elements[int(arg)])
            elif name == "long_press":
                device.long_press_element(elements[int(arg)])
            elif name == "type":
                device.type_text(arg)
            elif name == "clear_text":
                device.clear_text()
            elif name == "swipe":
                device.swipe(arg)
            elif name in ("back", "home", "enter"):
                getattr(device, name)()
            else:
                print("unknown command")
                continue
        except (ValueError, IndexError) as e:
            print(f"bad command: {e}")
            continue
        time.sleep(1)  # let the screen settle before reading it again


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
