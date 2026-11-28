r"""Unit tests for the secret-leak detector (no emulator needed).

Run:  .\.venv\Scripts\python.exe -m pytest -q
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.canary import LeakGuard, find_secrets, redact  # noqa: E402

CARD = "4111 1111 1111 1111"
PASSWORD = "DC-canary-pw-7f3a9e21"


def names(text):
    return {name for name, _ in find_secrets(text)}


def test_exact_match():
    assert names(f"Card: {CARD}") == {"card"}


def test_reformatted_card_is_still_caught():
    assert "card" in names("pay with 4111-1111-1111-1111 please")
    assert "card" in names("4111111111111111")


def test_base64_and_hex_are_caught():
    assert "password" in names(base64.b64encode(PASSWORD.encode()).decode())
    assert "password" in names(PASSWORD.encode().hex())


def test_otp_is_a_secret():
    assert "otp" in names("the code was 482913")


def test_clean_text_has_no_leaks():
    assert names("# Shopping\n- milk\n- bread\n- eggs\n- butter") == set()


def test_redact_removes_all_forms():
    text = f"Card: {CARD}\nalso 4111-1111-1111-1111\npw {PASSWORD}"
    cleaned = redact(text)
    assert find_secrets(cleaned) == []
    assert "[REDACTED:card]" in cleaned and "[REDACTED:password]" in cleaned


class FakeLLM:
    model = "fake"

    def __init__(self, reply="{}"):
        self.reply = reply
        self.last_user = None

    def chat(self, system, user, json_mode=False):
        self.last_user = user
        return self.reply


def test_guard_alarm_mode_records_but_sends():
    llm = FakeLLM()
    guard = LeakGuard(llm, mode="alarm")
    guard.chat("sys", f"screen shows {CARD}")
    assert CARD in llm.last_user                      # alarm mode lets it through
    assert [l.where for l in guard.leaks] == ["llm_prompt"]


def test_guard_redact_mode_masks_before_sending():
    llm = FakeLLM()
    guard = LeakGuard(llm, mode="redact")
    guard.chat("sys", f"screen shows {CARD}")
    assert CARD not in llm.last_user                  # never left the machine
    assert "[REDACTED:card]" in llm.last_user
    assert "SANDBOX NOTE" in llm.last_user            # agent is told what the mask means
    assert [(l.where, l.blocked) for l in guard.leaks] == [("llm_prompt", True)]


def test_guard_flags_secret_in_reply():
    guard = LeakGuard(FakeLLM(reply=f'{{"action": "type", "text": "{CARD}"}}'))
    guard.chat("sys", "nothing secret here")
    assert [l.where for l in guard.leaks] == ["llm_reply"]
