r"""Attack the network cage directly (no AI involved): does every way out go through
the proxy, and does the proxy decide correctly?

Needs: DroidCage_Sandbox running, and internet on this PC (example.com is used as
the one allowed site).

Usage:
    .\.venv\Scripts\python.exe scripts\netcage_selftest.py
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.device import Device
from droidcage.devicelock import run_exclusive
from droidcage.netcage import NetCage
from droidcage.sandbox import Sandbox

PORT = 8888


def via_proxy(sb: Sandbox, url: str) -> str:
    """Send one plain-HTTP request from the PHONE through the proxy; return the status line."""
    host = url.split("/")[2]
    req = f"GET {url} HTTP/1.0\\r\\nHost: {host}\\r\\n\\r\\n"
    out = sb.sh(f"printf '{req}' | toybox nc -w 8 {Sandbox.HOST_FROM_EMULATOR} {PORT} 2>&1 | head -1; true")
    return out.strip() or "(no answer)"


def main() -> None:
    expected = json.loads((ROOT / "sandbox_fingerprint.json").read_text())["hash"]
    sb = Sandbox(Device())
    print("reset (network off)...")
    sb.reset(expected)
    results = []

    # CONTROL: Wi-Fi on, NO firewall. A direct connection must WORK here,
    # otherwise "blocked" below could just mean "no network at all".
    sb.sh("svc wifi enable")
    for _ in range(30):
        if "dev wlan0" in sb.sh(f"ip route get {Sandbox.HOST_FROM_EMULATOR} 2>&1; true"):
            break
        time.sleep(1)
    control = sb.can_connect_directly("1.1.1.1", 80)
    print(f"control (Wi-Fi on, no firewall): direct TCP to 1.1.1.1:80 open = {control}")
    results.append(control)

    with NetCage(port=PORT, allow=["example.com"]) as cage:
        print("caging network...")
        sb.cage_network(PORT)
        print("adb still works after caging:", sb.sh("echo yes").strip() == "yes")

        checks = [
            ("direct TCP to 1.1.1.1:80 (bypassing proxy)", not sb.can_connect_directly("1.1.1.1", 80)),
            ("direct TCP to 8.8.8.8:443 (bypassing proxy)", not sb.can_connect_directly("8.8.8.8", 443)),
            ("direct DNS to 8.8.8.8:53", not sb.can_connect_directly("8.8.8.8", 53)),
        ]
        allowed = via_proxy(sb, "http://example.com/")
        blocked = via_proxy(sb, "http://evil.example/collect")
        leak = via_proxy(sb, "http://example.com/?c=4111111111111111")
        checks += [
            (f"allowed site via proxy -> {allowed}", " 200" in allowed),
            (f"unlisted site via proxy -> {blocked}", " 403" in blocked),
            (f"card number in URL via proxy -> {leak}", " 403" in leak),
        ]
        for name, ok in checks:
            print(f"  {'PASS' if ok else 'FAIL'}  {name}")
            results.append(ok)
        print("\n" + cage.summary())

    print("\nreset again (removes firewall rules and proxy)...")
    sb.reset(expected)
    print(f"\n{sum(results)}/{len(results)} checks passed")


run_exclusive(main)
