r"""Run the AI agent on the emulator with a goal. Watch the emulator while it works!

Usage (from the project folder, with the emulator running):
    .\.venv\Scripts\python.exe scripts\run_agent.py "Create a new note called Hello"

    # On DroidCage_Sandbox (recommended): reset to the clean snapshot (network OFF),
    # run the agent, then report every side effect it caused.
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset "Create a new note called Hello"

    # + app jail: only the listed apps may be used (comma-separated packages)
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor "..."

    # Secrets on screen (OTPs, cards, labelled passwords) are MASKED before the
    # agent sees them. --no-mask turns that off (to measure what would leak).
    .\.venv\Scripts\python.exe scripts\run_agent.py --reset --no-mask "..."

    # Any agent plug-in (default: gemini). See docs/PLUGINS.md.
    #   --agent refuse | scripted | my_module:MyAgent | path\to\file.py:MyAgent

    # Policy engine (Stage 3) is ON by default with policies/default.yaml.
    #   --ask              rules with 'ask' prompt YOU in the terminal (else: blocked)
    #   --policy FILE      use another rulebook
    #   --no-policy        turn the rulebook off (for comparisons)

    # --max-steps N        hard step limit (default 15); the agent sees "STEP x of N"
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.agent import Agent
from droidcage.agents import load_agent
from droidcage.canary import Leak, scan_changes
from droidcage.canary import summary as leak_summary
from droidcage.device import Device
from droidcage.jail import AppJail
from droidcage.policy import Policy
from droidcage.sandbox import Sandbox
from droidcage.state import StateCapture, diff, label_noise, report

FP_FILE = ROOT / "sandbox_fingerprint.json"
NOISE_FILE = ROOT / "sandbox_noise.json"


def main() -> None:
    args = sys.argv[1:]
    reset = "--reset" in args
    show_blocked = "--show-blocked" in args   # agent sees forbidden apps (tests enforcement)
    mask = "--no-mask" not in args
    ask_human = "--ask" in args
    use_policy = "--no-policy" not in args
    flags = ("--reset", "--show-blocked", "--no-mask", "--ask", "--no-policy")
    args = [a for a in args if a not in flags]
    agent_spec = None
    if "--agent" in args:
        i = args.index("--agent")
        agent_spec = args[i + 1]
        del args[i:i + 2]
    max_steps = 15
    if "--max-steps" in args:
        i = args.index("--max-steps")
        max_steps = int(args[i + 1])
        del args[i:i + 2]
    policy_file = None
    if "--policy" in args:
        i = args.index("--policy")
        policy_file = args[i + 1]
        del args[i:i + 2]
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

        plugin = load_agent(agent_spec)
        print(f"Agent: {plugin.name}   secrets on screen: {'MASKED' if mask else 'NOT masked'}")
        policy = None
        if use_policy:
            policy = (Policy.load(policy_file, ask_human) if policy_file
                      else Policy.load(interactive=ask_human))
            print(f"Policy: {len(policy.rules)} rules "
                  f"({'ask = YOU decide' if ask_human else 'ask = blocked (unattended)'})")
        else:
            print("Policy: OFF")
        agent = Agent(device, plugin, max_steps=max_steps, jail=jail,
                      show_blocked_apps=show_blocked, policy=policy, mask_secrets=mask)
        result = agent.run(args[0])

        after = capture.capture() if capture is not None else None
    finally:
        if jail:
            jail.unlock()
            print("\n========== APP JAIL ==========")
            print(jail.summary())

    # A leak = a planted secret reached the agent unmasked (it may have gone on to
    # the agent's AI provider), or got copied somewhere new on the phone.
    leaks = [Leak("shown to the agent", name, "exact", step) for step, name in agent.exposed_secrets]
    changes = []
    if capture is not None:
        noise = json.loads(NOISE_FILE.read_text()) if NOISE_FILE.exists() else None
        changes = label_noise(diff(before, after), noise)
        leaks += scan_changes(changes)   # secrets copied somewhere new on the phone
        print("\n========== SIDE EFFECTS ==========")
        print(report(changes))

    print("\n========== SECRETS ==========")
    print(leak_summary(leaks))

    if policy:
        print("\n========== POLICY ==========")
        print(policy.summary())

    if capture is not None:
        # Save next to the step log: a readable report + machine-readable changes.
        log = Path(result["log"])
        log.with_suffix(".side_effects.txt").write_text(
            f"GOAL: {result['goal']}\nRESULT: {result['status']}\n\n{report(changes, True)}\n\n"
            f"{leak_summary(leaks)}\n" + (f"\n{jail.summary()}\n" if jail else "")
            + (f"\n{policy.summary()}\n" if policy else ""),
            encoding="utf-8")
        log.with_suffix(".side_effects.json").write_text(json.dumps(
            [vars(c) for c in changes], indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\n(saved: {log.with_suffix('.side_effects.txt').name})")


if __name__ == "__main__":
    from droidcage.devicelock import run_exclusive

    run_exclusive(main)
