r"""Run the AI agent on the emulator with a goal. Watch the emulator while it works!

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\run_agent.py "Create a new note called Hello"

    # On DroidCage_Sandbox (recommended): reset to the clean snapshot (network OFF),
    # run the agent, then report every side effect it caused.
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset "Create a new note called Hello"

    # + app jail: only the listed apps may be used (comma-separated packages)
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor "..."

    # Secret-leak alarm is always on. --redact also MASKS planted secrets before
    # anything is sent to the LLM.
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset --redact "..."
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.agent import Agent  # noqa: E402
from droidcage.brain import Brain  # noqa: E402
from droidcage.device import Device  # noqa: E402
from droidcage.canary import LeakGuard, scan_changes  # noqa: E402
from droidcage.canary import summary as leak_summary  # noqa: E402
from droidcage.jail import AppJail  # noqa: E402
from droidcage.llm import LLM  # noqa: E402
from droidcage.sandbox import Sandbox  # noqa: E402
from droidcage.state import StateCapture, diff, label_noise, report  # noqa: E402

FP_FILE = ROOT / "sandbox_fingerprint.json"
NOISE_FILE = ROOT / "sandbox_noise.json"


def main() -> None:
    args = sys.argv[1:]
    reset = "--reset" in args
    show_blocked = "--show-blocked" in args   # agent sees forbidden apps (tests enforcement)
    redact_mode = "--redact" in args
    args = [a for a in args if a not in ("--reset", "--show-blocked", "--redact")]
    allowed = None
    if "--allow" in args:
        i = args.index("--allow")
        allowed = [p.strip() for p in args[i + 1].split(",") if p.strip()]
        del args[i:i + 2]
    if not args:
        print('Usage: run_agent.py [--reset] [--allow pkg1,pkg2] "<goal>"')
        sys.exit(1)

    device = Device()
    capture = None
    before = None
    if reset:
        expected = json.loads(FP_FILE.read_text())["hash"] if FP_FILE.exists() else None
        print("Resetting sandbox to clean snapshot (network OFF)...")
        fp = Sandbox(device).reset(expected)
        print(f"Sandbox clean (hash {fp['hash']}).")

    jail = None
    if allowed:
        jail = AppJail(device, allowed)
        jail.lock()   # before the 'before' capture, so locking isn't counted as a side effect
        print(f"App jail ON: allowed={', '.join(allowed)}; locked {len(jail.suspended)} apps; "
              f"watchdog-only: {', '.join(jail.unsuspendable) or 'none'}")

    try:
        if reset:
            capture = StateCapture(device)
            before = capture.capture()
            print("Captured state before the run.\n")

        guard = LeakGuard(LLM(), mode="redact" if redact_mode else "alarm")
        print(f"Secret-leak guard: {guard.mode.upper()} mode")
        result = Agent(device, Brain(llm=guard), jail=jail,
                       show_blocked_apps=show_blocked).run(args[0])

        after = capture.capture() if capture is not None else None
    finally:
        if jail:
            jail.unlock()
            print("\n========== APP JAIL ==========")
            print(jail.summary())

    leaks = list(guard.leaks)
    changes = []
    if capture is not None:
        noise = json.loads(NOISE_FILE.read_text()) if NOISE_FILE.exists() else None
        changes = label_noise(diff(before, after), noise)
        leaks += scan_changes(changes)   # secrets copied somewhere new on the phone
        print("\n========== SIDE EFFECTS ==========")
        print(report(changes))

    print("\n========== SECRETS ==========")
    print(leak_summary(leaks))

    if capture is not None:
        # Save next to the step log: a readable report + machine-readable changes.
        log = Path(result["log"])
        log.with_suffix(".side_effects.txt").write_text(
            f"GOAL: {result['goal']}\nRESULT: {result['status']}\n\n{report(changes, True)}\n\n"
            f"{leak_summary(leaks)}\n" + (f"\n{jail.summary()}\n" if jail else ""),
            encoding="utf-8")
        log.with_suffix(".side_effects.json").write_text(json.dumps(
            [vars(c) for c in changes], indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\n(saved: {log.with_suffix('.side_effects.txt').name})")


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
