r"""Ask Gemini what it WOULD do on the current screen. Nothing gets tapped.

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\ask_brain.py "Create a note called Hello"
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.brain import Brain, Observation, format_screen  # noqa: E402
from droidcage.device import Device  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: ask_brain.py "<goal>"')
        sys.exit(1)
    goal = sys.argv[1]

    device = Device()
    device.ensure_emulator()
    elements = device.read_screen()

    print("SCREEN THE BRAIN SEES:")
    print(format_screen(elements))
    print(f"\nGOAL: {goal}\nAsking {Brain().llm.model}...\n")

    obs = Observation(elements, app=device.current_app(), keyboard_open=device.keyboard_visible())
    decision = Brain().decide(goal, obs)
    print("DECISION:")
    print(json.dumps(decision, indent=2))


if __name__ == "__main__":
    main()
