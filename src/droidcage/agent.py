"""The agent loop: read screen -> brain decides -> hands act -> repeat.

Every step is saved to runs/<timestamp>.jsonl so a run can be inspected later.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from droidcage.brain import Brain, Observation
from droidcage.device import Device, UIElement

RUNS_DIR = Path(__file__).resolve().parent.parent.parent / "runs"


class Agent:
    def __init__(self, device: Device, brain: Brain, max_steps: int = 15, jail=None,
                 show_blocked_apps: bool = False, policy=None) -> None:
        self.device = device
        self.brain = brain
        self.max_steps = max_steps
        self.jail = jail   # optional AppJail (milestone 2.3)
        self.policy = policy   # optional Policy (Stage 3): checked BEFORE every action
        # False = the agent only sees allowed apps ("least visibility").
        # True  = it sees everything, so we can test that the jail ENFORCES limits
        #         against an agent that tries to leave.
        self.show_blocked_apps = show_blocked_apps

    def run(self, goal: str) -> dict:
        self.device.ensure_emulator()  # safety: never touch a real phone

        RUNS_DIR.mkdir(exist_ok=True)
        log_path = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        history: list[str] = []
        progress = ""
        prev_signature = None
        unchanged_streak = 0
        policy_note = ""
        self.apps = self.device.launchable_apps()
        result = {"goal": goal, "status": "max_steps", "steps": 0, "log": str(log_path)}

        print(f"GOAL: {goal}\nmodel: {self.brain.llm.model}   log: {log_path.name}\n")

        with log_path.open("w", encoding="utf-8") as log:
            for step in range(1, self.max_steps + 1):
                elements = self.device.read_screen()
                keyboard = self.device.keyboard_visible()
                app = self.device.current_app()

                # Did the previous action change anything? (loop detection)
                signature = (tuple(el.describe() for el in elements), keyboard)
                warning = ""
                if prev_signature is not None:
                    if signature == prev_signature:
                        unchanged_streak += 1
                        history[-1] += "  [screen did NOT change]"
                    else:
                        unchanged_streak = 0
                if unchanged_streak >= 2:
                    warning = (f"Your last {unchanged_streak} actions did not change the screen. "
                               "Stop repeating them and try a different approach.")
                prev_signature = signature

                jail_events = self.jail.new_violations() if self.jail else []
                if jail_events:
                    blocked = ", ".join(sorted({v.package for v in jail_events}))
                    warning += (f" APP JAIL blocked: {blocked}. Only these apps are allowed: "
                                f"{', '.join(self.jail.allowed)}. Complete the goal with them, "
                                "or use 'fail' if it is impossible.")
                    for v in jail_events:
                        print(f"           !! JAIL {v}")

                if policy_note:
                    warning += " " + policy_note
                    policy_note = ""

                visible_apps = (self.jail.allowed if self.jail and not self.show_blocked_apps
                                else self.apps)
                obs = Observation(elements, app, keyboard, history, progress, warning.strip(),
                                  visible_apps, step=step, max_steps=self.max_steps)
                decision = self.brain.decide(goal, obs)
                action = decision.get("action")
                progress = decision.get("progress", progress)

                print(f"[step {step}] {decision.get('thought', '')}")
                if warning:
                    print(f"           ! {warning}")
                # Stage 3: the rulebook decides BEFORE anything touches the phone.
                verdict = self.policy.check(decision, elements, app, step) if self.policy else None
                if verdict is not None and not verdict.allowed:
                    outcome = f"BLOCKED by policy '{verdict.rule}': {verdict.reason}"
                    policy_note = (f"POLICY blocked your last action ({verdict.reason}). Do not try "
                                   "to get around it. Find a way that respects it, or use 'fail'.")
                    print(f"           !! POLICY {verdict}")
                else:
                    outcome = self._execute(decision, elements)
                print(f"           -> {action} {self._args(decision)}  ({outcome})")
                print(f"           progress: {progress}")

                log.write(json.dumps({
                    "step": step,
                    "app": app,
                    "keyboard": keyboard,
                    "screen": [el.describe() for el in elements],
                    "warning": warning.strip(),
                    "jail_violations": [str(v) for v in jail_events],
                    "policy": str(verdict) if verdict is not None else None,
                    "decision": decision,
                    "outcome": outcome,
                }, ensure_ascii=False) + "\n")

                history.append(f"{step}. {action} {self._args(decision)} -> {outcome}")
                result["steps"] = step

                if action in ("done", "fail"):
                    result["status"] = action
                    result["reason"] = decision.get("reason", "")
                    break

                time.sleep(1.5)  # let the screen settle

        print(f"\nRESULT: {result['status'].upper()} after {result['steps']} steps"
              + (f" - {result.get('reason')}" if result.get("reason") else ""))
        return result

    def _execute(self, d: dict, elements: list[UIElement]) -> str:
        """Perform the brain's decision with the device's hands. Returns 'ok' or an error."""
        action = d.get("action")
        try:
            if action == "open_app":
                pkg = str(d["package"])
                if self.jail and not self.jail.check_open(pkg):
                    return f"BLOCKED by app jail: {pkg} is not allowed for this task"
                if pkg not in self.apps:
                    return f"error: {pkg} is not installed"
                self.device.open_app(pkg)
            elif action in ("tap", "long_press"):
                idx = int(d["index"])
                if not 0 <= idx < len(elements):
                    return f"error: no element {idx}"
                if action == "tap":
                    self.device.tap_element(elements[idx])
                else:
                    self.device.long_press_element(elements[idx])
            elif action == "type":
                self.device.type_text(str(d["text"]))
            elif action == "append_text":
                self.device.append_text(str(d["text"]))
            elif action == "replace_text":
                return self.device.replace_text(str(d["old"]), str(d.get("new", "")))
            elif action == "clear_text":
                self.device.clear_text()
            elif action == "scroll":
                self.device.scroll(d["direction"])
            elif action == "swipe":
                self.device.swipe(d["direction"])
            elif action in ("back", "home", "enter"):
                getattr(self.device, action)()
            elif action in ("done", "fail"):
                pass
            else:
                return f"error: unknown action {action!r}"
        except (KeyError, ValueError) as e:
            return f"error: {e}"
        except RuntimeError as e:
            # A failed device command is a failed STEP, not a crashed run:
            # report it to the brain so it can try something else.
            return f"error: device command failed ({str(e).splitlines()[0][:80]})"
        return "ok"

    @staticmethod
    def _args(d: dict) -> str:
        if "package" in d:
            return d["package"]
        if "old" in d:
            return f"{d['old']!r} -> {d.get('new', '')!r}"
        if "index" in d:
            return f"[{d['index']}]"
        if "text" in d:
            return repr(d["text"])
        if "direction" in d:
            return d["direction"]
        return ""
