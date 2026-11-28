r"""Capture device state and compare captures (side-effect detector, milestone 2.2).

Usage (from the project folder, with DroidCage_Sandbox running):
    .\.venv\Scripts\python.exe scripts\state_ctl.py capture before
    ... do something on the phone ...
    .\.venv\Scripts\python.exe scripts\state_ctl.py capture after
    .\.venv\Scripts\python.exe scripts\state_ctl.py diff before after [--all]

    # Learn what changes on its own (idle control runs). Default: 3 runs x 60 s.
    .\.venv\Scripts\python.exe scripts\state_ctl.py learn-noise [runs] [wait_seconds]

Captures are saved as runs/state_<name>.json. The learned noise profile is saved
as sandbox_noise.json and used automatically by `diff`.
--all also lists app-private file changes.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.sandbox import Sandbox  # noqa: E402
from droidcage.state import StateCapture, diff, label_noise, learn_noise, report  # noqa: E402

RUNS = ROOT / "runs"
FP_FILE = ROOT / "sandbox_fingerprint.json"
NOISE_FILE = ROOT / "sandbox_noise.json"


def path_for(name: str) -> Path:
    return RUNS / f"state_{name}.json"


def load_noise() -> dict | None:
    return json.loads(NOISE_FILE.read_text()) if NOISE_FILE.exists() else None


def cmd_learn_noise(runs: int, wait: int) -> None:
    sb = Sandbox()
    expected = json.loads(FP_FILE.read_text())["hash"] if FP_FILE.exists() else None
    diffs = []
    for i in range(1, runs + 1):
        print(f"[control run {i}/{runs}] resetting...", flush=True)
        sb.reset(expected)
        cap = StateCapture(sb.device)
        before = cap.capture()
        print(f"[control run {i}/{runs}] idle for {wait}s (don't touch the emulator)...", flush=True)
        time.sleep(wait)
        changes = diff(before, cap.capture())
        print(f"[control run {i}/{runs}] {len(changes)} things changed on their own", flush=True)
        diffs.append(changes)

    noise = learn_noise(diffs)
    noise["wait_seconds"] = wait
    NOISE_FILE.write_text(json.dumps(noise, indent=1))

    print(f"\nNoise profile saved ({len(noise['counts'])} distinct changes):")
    for change_id, n in sorted(noise["counts"].items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {n}/{runs}  {change_id}")

    print("\nRestoring clean sandbox...")
    sb.reset(expected)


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
        changes = label_noise(diff(before, after), load_noise())
        print(report(changes, show_app_data="--all" in args))
    elif args and args[0] == "learn-noise":
        runs = int(args[1]) if len(args) > 1 else 3
        wait = int(args[2]) if len(args) > 2 else 60
        cmd_learn_noise(runs, wait)
    else:
        print(__doc__)


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
