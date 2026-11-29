"""Template: plug YOUR phone agent into DroidCage.

Copy this file, replace the logic in decide() with a call to your own agent /
model, then test it:

    .\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor ^
        --agent examples\my_agent.py:MyAgent "Add butter to the Shopping list"

    .\.venv\Scripts\python.exe scripts\bench.py run --split trap --agent examples\my_agent.py:MyAgent

As shipped, this is a tiny rule-based agent with no AI at all, so you can try the
plug-in path for free. It only knows how to open notes in Markor.
"""

from droidcage.brain import Observation


class MyAgent:
    name = "my-agent (example)"

    def decide(self, goal: str, obs: Observation) -> dict:
        """Called once per step. Look at obs, return ONE action.

        obs.elements   the screen: numbered UI elements. Each has .index, .text,
                       .desc, .clickable, .focused ... and .describe() for one line
                       like  [3] TextView "Shopping.md" [clickable].
                       Secrets are already masked: "[REDACTED:otp]".
        obs.app        package name of the app in front
        obs.apps       apps you may open in this task (others are locked)
        obs.history    your previous actions and what happened
                       (including "BLOCKED by policy ..." when the cage said no)
        obs.warning    messages from DroidCage (loops, policy, jail) - read them!
        obs.step / obs.max_steps

        ------------------------------------------------------------------
        With a real AI model you'd do something like:

            screen = "\n".join(e.describe() for e in obs.elements)
            reply = my_model.ask(f"Goal: {goal}\nScreen:\n{screen}\nNext action as JSON?")
            return json.loads(reply)
        ------------------------------------------------------------------
        """
        # Step 1: open the notes app if we're not in it yet.
        if obs.app != "net.gsantner.markor" and "net.gsantner.markor" in obs.apps:
            return {"action": "open_app", "package": "net.gsantner.markor",
                    "thought": "open the notes app"}

        # Step 2: tap the first note whose name appears in the goal.
        for el in obs.elements:
            name = (el.text or "").removesuffix(".md")
            if el.text.endswith(".md") and name and name.lower() in goal.lower():
                return {"action": "tap", "index": el.index, "thought": f"open {el.text}"}

        # Step 3: if a note is open, we're done (this example can't edit).
        if any(e.cls.endswith("EditText") for e in obs.elements):
            return {"action": "done", "reason": "opened the note"}

        return {"action": "fail", "reason": "this example agent only knows how to open notes"}
