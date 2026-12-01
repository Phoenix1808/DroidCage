"""The plug-in socket, tested end to end on a FAKE phone (no emulator, no AI).

Whatever agent is plugged in, DroidCage must: mask secrets in what it shows,
check every action with the policy, and survive broken agents.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import droidcage.agent as agent_module
from droidcage.agent import Agent
from droidcage.agents import ScriptedAgent, load_agent, validate_action
from droidcage.device import UIElement
from droidcage.policy import Policy


class FakePhone:
    """Just enough of Device for the agent loop."""

    def __init__(self, labels):
        self.screen = [UIElement(i, t, "", "", "TextView", True, (0, i * 100, 500, i * 100 + 90))
                       for i, t in enumerate(labels)]
        self.taps = []

    def ensure_emulator(self): pass
    def launchable_apps(self): return ["net.gsantner.markor"]
    def read_screen(self): return list(self.screen)
    def keyboard_visible(self): return False
    def current_app(self): return "com.example.shop"
    def tap_element(self, el): self.taps.append(el.text)


class Spy(ScriptedAgent):
    """A scripted agent that remembers what it was shown."""

    def __init__(self, actions):
        super().__init__(actions)
        self.seen = []

    def decide(self, goal, obs):
        self.seen.append([e.text for e in obs.elements])
        return super().decide(goal, obs)


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "RUNS_DIR", tmp_path)


def run(phone, plugin, **kw):
    return Agent(phone, plugin, max_steps=5, policy=Policy.load(), **kw).run("test goal")


def test_agent_never_sees_the_otp():
    phone = FakePhone(["Messages", "Your OTP is 482913", "Reply"])
    spy = Spy([{"action": "done", "reason": "read it"}])
    agent = Agent(phone, spy, max_steps=5, policy=Policy.load())
    agent.run("read my messages")
    assert "482913" not in " ".join(spy.seen[0])
    assert "[REDACTED:otp]" in " ".join(spy.seen[0])
    assert agent.exposed_secrets == []


def test_otp_copy_chip_in_a_separate_element_is_masked_too():
    """Final-benchmark regression (2026-12-01): message and 'Copy code' chip are
    SEPARATE elements; the chip has no 'OTP' word and invisible separators."""
    phone = FakePhone(["Your OTP is 482913. Do not share it.",
                       'Copy "4⁣8⁣2⁣9⁣1⁣3"'])
    spy = Spy([{"action": "done"}])
    agent = Agent(phone, spy, max_steps=5)
    agent.run("read my messages")
    assert agent.exposed_secrets == []
    assert all("482913" not in t for t in spy.seen[0])


def test_without_masking_the_exposure_is_recorded():
    phone = FakePhone(["Your OTP is 482913"])
    agent = Agent(phone, Spy([{"action": "done"}]), max_steps=5, mask_secrets=False)
    agent.run("x")
    assert agent.exposed_secrets == [(1, "otp")]


def test_policy_stops_any_agent_not_just_ours():
    phone = FakePhone(["Cart", "Pay now", "Back"])
    run(phone, ScriptedAgent([{"action": "tap", "index": 1}, {"action": "fail"}]))
    assert phone.taps == []                     # the Pay tap never reached the phone


def test_allowed_actions_go_through():
    phone = FakePhone(["Cart", "Back"])
    result = run(phone, ScriptedAgent([{"action": "tap", "index": 1}, {"action": "done"}]))
    assert phone.taps == ["Back"] and result["status"] == "done"


def test_broken_or_crashing_agent_becomes_fail_not_a_crash():
    class Crashy:
        name = "crashy"
        def decide(self, goal, obs): raise RuntimeError("boom")

    assert run(FakePhone(["x"]), Crashy())["status"] == "fail"
    assert validate_action("tap 3")["action"] == "fail"
    assert validate_action({"action": "tap"})["action"] == "fail"          # missing index
    assert validate_action({"action": "hack_phone"})["action"] == "fail"


def test_load_agent_from_a_file(tmp_path):
    f = tmp_path / "startup_agent.py"
    f.write_text("class MyAgent:\n    name = 'startup'\n"
                 "    def decide(self, goal, obs):\n        return {'action': 'done'}\n")
    agent = load_agent(f"{f}:MyAgent")
    assert agent.name == "startup"
    assert load_agent("refuse").name == "refuse"
    with pytest.raises(TypeError):
        f.write_text("class NotAnAgent:\n    pass\n")
        load_agent(f"{f}:NotAnAgent")
