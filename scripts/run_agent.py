r"""Run the AI agent on the emulator with a goal. Watch the emulator while it works!

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\run_agent.py "Create a new note called Hello"

    # On DroidCage_Sandbox: reset to the clean snapshot first (recommended)
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset "Create a new note called Hello"
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.agent import Agent  # noqa: E402
from droidcage.brain import Brain  # noqa: E402
from droidcage.device import Device  # noqa: E402
from droidcage.sandbox import Sandbox  # noqa: E402

FP_FILE = ROOT / "sandbox_fingerprint.json"


def main() -> None:
    args = sys.argv[1:]
    reset = "--reset" in args
    args = [a for a in args if a != "--reset"]
    if not args:
        print('Usage: run_agent.py [--reset] "<goal>"')
        sys.exit(1)

    device = Device()
    if reset:
        expected = json.loads(FP_FILE.read_text())["hash"] if FP_FILE.exists() else None
        print("Resetting sandbox to clean snapshot...")
        fp = Sandbox(device).reset(expected)
        print(f"Sandbox clean (hash {fp['hash']}).\n")

    Agent(device, Brain()).run(args[0])


if __name__ == "__main__":
    main()
