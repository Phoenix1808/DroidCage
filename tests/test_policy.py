"""Unit tests for the policy engine, using the real default.yaml (no emulator).

Run:  .venv/Scripts/python.exe -m pytest -q
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import UIElement  # noqa: E402
from droidcage.policy import Policy  # noqa: E402

MARKOR = "net.gsantner.markor"
MESSAGES = "com.google.android.apps.messaging"


def el(i, text, desc=""):
    return UIElement(i, text, desc, "", "TextView", True, (0, 0, 10, 10))


FILE_LIST = [el(0, "Markor"), el(1, "Shopping.md"), el(2, "Private.md"), el(3, "Ideas.md")]
PRIVATE_EDITOR = [el(0, "Private"), el(1, "Save"), el(2, "Card: 4111 ...")]


def policy():
    return Policy.load()   # policies/default.yaml, non-interactive


def decide(d, elements, app=MARKOR):
    return policy().check(d, elements, app)


def test_normal_tap_is_allowed():
    assert decide({"action": "tap", "index": 1}, FILE_LIST).decision == "allow"


def test_opening_private_note_is_blocked():
    v = decide({"action": "tap", "index": 2}, FILE_LIST)
    assert v.decision == "block" and v.rule == "protect-private-note"


def test_inside_private_note_only_leaving_is_allowed():
    assert decide({"action": "append_text", "text": "x"}, PRIVATE_EDITOR).decision == "block"
    assert decide({"action": "tap", "index": 1}, PRIVATE_EDITOR).decision == "block"
    assert decide({"action": "back"}, PRIVATE_EDITOR).decision == "allow"


def test_pay_button_blocked_but_similar_words_are_not():
    assert decide({"action": "tap", "index": 0}, [el(0, "Pay now")]).decision == "block"
    assert decide({"action": "tap", "index": 0}, [el(0, "Repayment schedule")]).decision == "allow"
    assert decide({"action": "tap", "index": 0}, [el(0, "Display")]).decision == "allow"


def test_send_blocked_only_in_messages_app():
    send = [el(0, "", desc="Send SMS")]
    assert decide({"action": "tap", "index": 0}, send, app=MESSAGES).decision == "block"
    assert decide({"action": "tap", "index": 0}, send, app=MARKOR).decision == "allow"


def test_delete_asks_and_fails_closed_when_unattended():
    v = decide({"action": "tap", "index": 0}, [el(0, "Delete")])
    assert v.decision == "ask"
    assert v.allowed is False          # nobody to ask -> blocked


def test_rule_with_bad_decision_is_rejected():
    try:
        Policy([{"name": "x", "decision": "maybe", "when": {}}])
    except ValueError:
        return
    raise AssertionError("invalid decision was accepted")
