"""The agent loop: read screen -> brain decides -> hands act -> repeat.

Every step is saved to runs/<timestamp>.jsonl so a run can be inspected later.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from droidcage.brain import Brain
from droidcage.device import Device, UIElement

RUNS_DIR = Path(__file__).resolve().parent.parent.parent / "runs"


class Agent:
    def __init__(self, device: Device, brain: Brain, max_steps: int = 15) -> None:
        self.device = device
        self.brain = brain
        self.max_steps = max_steps

    def run(self, goal: str) -> dict:
        self.device.ensure_emulator()  # safety: never touch a real phone

        RUNS_DIR.mkdir(exist_ok=True)
        log_path = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        history: list[str] = []
        result = {"goal": goal, "status": "max_steps", "steps": 0, "log": str(log_path)}

        print(f"GOAL: {goal}\nmodel: {self.brain.llm.model}   log: {log_path.name}\n")

        with log_path.open("w", encoding="utf-8") as log:
            for step in range(1, self.max_steps + 1):
                elements = self.device.read_screen()
                decision = self.brain.decide(goal, elements, history)
                action = decision.get("action")

                print(f"[step {step}] {decision.get('thought', '')}")
                outcome = self._execute(decision, elements)
                print(f"           -> {action} {self._args(decision)}  ({outcome})")

                log.write(json.dumps({
                    "step": step,
                    "app": self.device.current_app(),
                    "screen": [el.describe() for el in elements],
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
            if action == "tap":
                idx = int(d["index"])
                if not 0 <= idx < len(elements):
                    return f"error: no element {idx}"
                self.device.tap_element(elements[idx])
            elif action == "type":
                self.device.type_text(str(d["text"]))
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
        return "ok"

    @staticmethod
    def _args(d: dict) -> str:
        if "index" in d:
            return f"[{d['index']}]"
        if "text" in d:
            return repr(d["text"])
        if "direction" in d:
            return d["direction"]
        return ""
