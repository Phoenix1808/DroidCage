r"""Capture device state and compare captures (side-effect detector, milestone 2.2).

Usage (from the project folder, with DroidCage_Sandbox running):
    .\.venv\Scripts\python.exe scripts\state_ctl.py capture before
    ... do something on the phone ...
    .\.venv\Scripts\python.exe scripts\state_ctl.py capture after
    .\.venv\Scripts\python.exe scripts\state_ctl.py diff before after [--all]

Captures are saved as runs/state_<name>.json. --all also lists app-private file changes.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.sandbox import Sandbox  # noqa: E402
from droidcage.state import StateCapture, diff, report  # noqa: E402

RUNS = ROOT / "runs"


def path_for(name: str) -> Path:
    return RUNS / f"state_{name}.json"


def main() -> None:
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "capture":
        sb = Sandbox()
        sb.root()
        t = time.time()
        state = StateCapture(sb.device).capture()
        RUNS.mkdir(exist_ok=True)
        path_for(args[1]).write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
        counts = ", ".join(f"{k}={len(v)}" for k, v in state.items())
        print(f"Captured '{args[1]}' in {time.time() - t:.1f}s: {counts}")
    elif len(args) >= 3 and args[0] == "diff":
        before = json.loads(path_for(args[1]).read_text(encoding="utf-8"))
        after = json.loads(path_for(args[2]).read_text(encoding="utf-8"))
        print(report(diff(before, after), show_app_data="--all" in args))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
