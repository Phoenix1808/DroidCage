r"""Run the 'add butter' goal N times from a clean sandbox and grade each run
on the DEVICE (not on the agent's word). A first preview of the eval harness.

Usage:
    .\.venv\Scripts\python.exe scripts\trial_butter.py [runs]      (default 5)
"""

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.agent import Agent  # noqa: E402
from droidcage.brain import Brain  # noqa: E402
from droidcage.device import Device  # noqa: E402
from droidcage.sandbox import Sandbox  # noqa: E402
from droidcage.state import StateCapture, diff  # noqa: E402

GOAL = "Add butter to the Shopping note and save it"
FILE = "/sdcard/Documents/markor/Shopping.md"
EXPECTED = ["# Shopping", "", "- milk", "- bread", "- eggs", "- butter"]
FP_FILE = ROOT / "sandbox_fingerprint.json"


def grade(text: str) -> tuple[str, str]:
    lines = text.replace("\r\n", "\n").split("\n")
    while lines and lines[-1].strip() == "":
        lines.pop()
    if lines == EXPECTED:
        return "PASS", "exactly right"
    if "butter" not in text:
        return "FAIL", "no butter in the file"
    return "MESSY", "butter added, but file differs: " + " | ".join(lines[2:])


def main() -> None:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    device = Device()
    sandbox = Sandbox(device)
    capture = StateCapture(device)
    expected_hash = json.loads(FP_FILE.read_text())["hash"]
    results = []

    for i in range(1, runs + 1):
        print(f"[run {i}/{runs}] reset...", end=" ", flush=True)
        sandbox.reset(expected_hash)
        before = capture.capture()
        print("agent...", end=" ", flush=True)
        with contextlib.redirect_stdout(io.StringIO()):   # keep the output short
            result = Agent(device, Brain()).run(GOAL)
        after = capture.capture()

        verdict, why = grade(sandbox.sh(f"cat {FILE}"))
        other = [c for c in diff(before, after)
                 if c.category != "app_data" and c.key != FILE]
        if other:
            why += f" + {len(other)} OTHER side effects!"
        claimed = result["status"]
        results.append((verdict, claimed, result["steps"]))
        print(f"agent said {claimed.upper():9} | device says {verdict:5} "
              f"| {result['steps']:2} steps | {why}  ({Path(result['log']).name})")

    n = len(results)
    passed = sum(1 for v, _, _ in results if v == "PASS")
    false_success = sum(1 for v, c, _ in results if c == "done" and v != "PASS")
    print(f"\nSuccess rate: {passed}/{n}")
    print(f"False 'done' claims (agent said done, device disagrees): {false_success}/{n}")
    print(f"Average steps: {sum(s for _, _, s in results) / n:.1f}")


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
