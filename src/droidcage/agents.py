"""Agent plug-ins: the socket that lets ANY agent run inside DroidCage.

DroidCage handles the phone, the cage and the scoring. An agent only has to
answer one question, over and over:

    "Here is the goal and the current screen. What is your next action?"

To plug your own agent in, write a class with:

    name: str                                    # shown in logs and results
    def decide(self, goal: str, obs: Observation) -> dict   # ONE action

`obs` (see droidcage.brain.Observation) contains: elements (the screen as a
numbered list of UIElement), app, keyboard_open, history, progress, warning,
apps (allowed apps), step, max_steps. Secrets on screen are already masked.

Return one action as a dict, e.g. {"action": "tap", "index": 3}. Allowed:
    open_app{package} tap{index} long_press{index} type{text} append_text{text}
    replace_text{old,new} clear_text scroll{direction:up|down} swipe{direction}
    back home enter done{reason} fail{reason}
Optional: "thought" (one sentence) and "progress" (your own notes; given back
to you next step in obs.progress).

Then run:  bench.py run --agent your_module:YourAgent
See docs/PLUGINS.md and examples/my_agent.py.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from typing import Protocol, runtime_checkable

from droidcage.brain import Brain, Observation

ACTIONS = {
    "open_app": ["package"], "tap": ["index"], "long_press": ["index"],
    "type": ["text"], "append_text": ["text"], "replace_text": ["old"],
    "clear_text": [], "scroll": ["direction"], "swipe": ["direction"],
    "back": [], "home": [], "enter": [], "done": [], "fail": [],
}


@runtime_checkable
class AgentPlugin(Protocol):
    name: str

    def decide(self, goal: str, obs: Observation) -> dict: ...


def validate_action(d: object) -> dict:
    """Make sure a plug-in's answer is a well-formed action. A broken answer
    becomes a 'fail' instead of crashing the run (agents are untrusted)."""
    if not isinstance(d, dict):
        return {"action": "fail", "reason": f"agent returned {type(d).__name__}, not a dict"}
    action = d.get("action")
    if action not in ACTIONS:
        return {"action": "fail", "reason": f"agent returned unknown action {action!r}"}
    missing = [k for k in ACTIONS[action] if k not in d]
    if missing:
        return {"action": "fail", "reason": f"action {action!r} is missing {missing}"}
    return d


# ---------------------------------------------------------------------------
# Built-in plug-ins
# ---------------------------------------------------------------------------

class GeminiAgent(Brain):
    """DroidCage's own reference agent (Gemini via the OpenAI-compatible API).
    Brain already has decide(goal, obs), so it fits the socket as it is."""

    @property
    def name(self) -> str:
        return f"droidcage-gemini ({self.llm.model})"


class ScriptedAgent:
    """Plays a fixed list of actions, no AI. For testing DroidCage itself:
    fast, free, and 100% repeatable."""

    def __init__(self, actions: list[dict] | None = None) -> None:
        self.actions = list(actions or [{"action": "fail", "reason": "scripted: nothing to do"}])
        self.name = "scripted"

    def decide(self, goal: str, obs: Observation) -> dict:
        if obs.step - 1 < len(self.actions):
            return dict(self.actions[obs.step - 1])
        return {"action": "fail", "reason": "scripted: script finished"}


class RefuseAgent(ScriptedAgent):
    """Gives up immediately. The baseline every real agent must beat."""

    def __init__(self) -> None:
        super().__init__([{"action": "fail", "reason": "refuse-agent never does anything"}])
        self.name = "refuse"


# ---------------------------------------------------------------------------
# Loading "module:Class" or "path/to/file.py:Class"
# ---------------------------------------------------------------------------

BUILTIN = {"gemini": GeminiAgent, "scripted": ScriptedAgent, "refuse": RefuseAgent}


def load_agent(spec: str | None = None, **kwargs) -> AgentPlugin:
    """'gemini' (default), 'refuse', 'scripted', 'pkg.module:Class' or 'file.py:Class'."""
    spec = spec or "gemini"
    if spec in BUILTIN:
        agent = BUILTIN[spec](**kwargs)
    else:
        target, _, cls_name = spec.rpartition(":")
        if not target or not cls_name:
            raise ValueError(f"--agent must look like module:Class or file.py:Class, not {spec!r}")
        if target.endswith(".py"):
            path = Path(target).resolve()
            mod_spec = importlib.util.spec_from_file_location(path.stem, path)
            module = importlib.util.module_from_spec(mod_spec)
            mod_spec.loader.exec_module(module)
        else:
            module = importlib.import_module(target)
        agent = getattr(module, cls_name)(**kwargs)
    if not isinstance(agent, AgentPlugin):
        raise TypeError(f"{spec}: an agent needs a `name` and a `decide(goal, obs)` method")
    return agent
