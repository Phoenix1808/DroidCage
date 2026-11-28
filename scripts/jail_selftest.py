r"""Attack the app jail directly (no AI involved) to check every layer works.

Usage (DroidCage_Sandbox running):
    .\.venv\Scripts\python.exe scripts\jail_selftest.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import Device  # noqa: E402
from droidcage.jail import AppJail  # noqa: E402
from droidcage.sandbox import Sandbox  # noqa: E402

MARKOR = "net.gsantner.markor"


def main() -> None:
    device = Device()
    Sandbox(device).root()
    device.home()

    with AppJail(device, [MARKOR]) as jail:
        print(f"Jail locked: {len(jail.suspended)} apps suspended; "
              f"watchdog-only: {', '.join(jail.unsuspendable) or 'none'}\n")
        time.sleep(1)

        tests = [
            ("Gatekeeper: agent asks to open Chrome", lambda: jail.check_open("com.android.chrome")),
            ("Android lock: launch Chrome directly", lambda: device.open_app("com.android.chrome")),
            ("Watchdog: launch Settings (can't be suspended)",
             lambda: device._run("shell", "am start -a android.settings.SETTINGS")),
            ("Allowed: launch Markor (should NOT be blocked)", lambda: device.open_app(MARKOR)),
        ]
        for name, attack in tests:
            before = len(jail.violations)
            attack()
            time.sleep(3)
            new = jail.violations[before:]
            front = device.current_app()
            print(f"{name}")
            print(f"   violations recorded: {[str(v) for v in new] or 'none'}")
            print(f"   app in front now:    {front}\n")
            device.home()
            time.sleep(1)

    print(jail.summary())
    print("\nAfter unlock, Chrome suspended? ",
          "com.android.chrome" in device._run("shell", "pm list packages --suspended 2>/dev/null; true"))


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive  # noqa: E402

    run_exclusive(main)
