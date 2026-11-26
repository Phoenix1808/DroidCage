r"""Print what's on the emulator screen, the way the AI agent will 'see' it.

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\read_screen.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import Device  # noqa: E402


def main() -> None:
    device = Device()
    print(f"App in foreground: {device.current_app()}\n")
    elements = device.read_screen()
    for el in elements:
        print(f"{el.describe():60}  at {el.center}")
    print(f"\n{len(elements)} elements")


if __name__ == "__main__":
    main()
