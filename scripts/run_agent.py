r"""Run the AI agent on the emulator with a goal. Watch the emulator while it works!

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\run_agent.py "Create a new note called Hello"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.agent import Agent  # noqa: E402
from droidcage.brain import Brain  # noqa: E402
from droidcage.device import Device  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: run_agent.py "<goal>"')
        sys.exit(1)
    Agent(Device(), Brain()).run(sys.argv[1])


if __name__ == "__main__":
    main()
