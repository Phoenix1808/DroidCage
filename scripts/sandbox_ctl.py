r"""Manage the DroidCage sandbox emulator.

Usage (from the project folder, with DroidCage_Sandbox running):
    .\.venv\Scripts\python.exe scripts\sandbox_ctl.py seed       plant fake data (once)
    .\.venv\Scripts\python.exe scripts\sandbox_ctl.py save       save the clean snapshot + its fingerprint
    .\.venv\Scripts\python.exe scripts\sandbox_ctl.py reset      restore the clean snapshot and verify it
    .\.venv\Scripts\python.exe scripts\sandbox_ctl.py status     show the current fingerprint
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.sandbox import Sandbox  # noqa: E402

FP_FILE = ROOT / "sandbox_fingerprint.json"


def show(fp: dict) -> None:
    print(f"  notes:    {len(fp['notes'])} files")
    for n in fp["notes"]:
        print(f"            {n}")
    print(f"  contacts: {fp['contacts']}")
    print(f"  sms:      {fp['sms']}")
    print(f"  apps:     {', '.join(p.removeprefix('package:') for p in fp['packages'])}")
    print(f"  hash:     {fp['hash']}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    sb = Sandbox()

    if cmd == "seed":
        sb.seed()
        print("Seeded fake data:")
        show(sb.fingerprint())
    elif cmd == "save":
        sb.root()
        fp = sb.fingerprint()
        sb.save_snapshot()
        FP_FILE.write_text(json.dumps(fp, indent=2))
        print("Saved clean snapshot. Fingerprint:")
        show(fp)
    elif cmd == "reset":
        expected = json.loads(FP_FILE.read_text())["hash"] if FP_FILE.exists() else None
        fp = sb.reset(expected)
        print("Reset OK, sandbox verified clean:" if expected else "Reset done (no saved fingerprint to compare):")
        show(fp)
    elif cmd == "status":
        sb.root()
        show(sb.fingerprint())
    else:
        print(__doc__)


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
