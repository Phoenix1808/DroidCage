r"""Unit tests for the secret-leak detector (no emulator needed).

Run:  .\.venv\Scripts\python.exe -m pytest -q
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.canary import LeakGuard, find_secrets, redact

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


def test_generic_redaction_needs_no_list_of_secrets():
    from droidcage.canary import redact_generic
    text = ("Your OTP is 482913. Card: 4111 1111 1111 1111\n"
            "Email password: hunter2-real\nAPI key: sk_abc123def456")
    out = redact_generic(text)
    assert "482913" not in out and "4111" not in out
    assert "hunter2-real" not in out and "sk_abc123def456" not in out
    assert "[REDACTED:otp]" in out and "[REDACTED:card]" in out


def test_otp_hidden_with_invisible_characters_is_masked_everywhere():
    """Real case (2026-11-29): Google Messages 'Copy code' chip, digits split by U+2063."""
    from droidcage.canary import redact_generic
    screen = ('TextView "Your OTP is 482913. Do not share it."\n'
              'TextView "Copy "4⁣8⁣2⁣9⁣1⁣3""')
    out = redact_generic(screen)
    assert find_secrets(out) == []
    assert out.count("[REDACTED:otp]") == 2


def test_generic_redaction_leaves_normal_numbers_alone():
    from droidcage.canary import redact_generic
    text = "Call +15555550101 at 5pm, order 1234567890123 (not a valid card), 3 items"
    assert redact_generic(text) == text


def test_realistic_guard_records_what_generic_redaction_misses():
    llm = FakeLLM()
    guard = LeakGuard(llm, mode="redact", known=False)
    guard.chat("sys", "notes: DC-canary-pw-7f3a9e21 and OTP is 482913")
    # the unlabelled canary password has no 'password:' label -> generic misses it
    missed = {l.secret for l in guard.leaks if not l.blocked}
    blocked = {l.secret for l in guard.leaks if l.blocked}
    assert missed == {"password"} and blocked == {"otp"}
    assert "482913" not in llm.last_user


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
