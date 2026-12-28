"""MCP server: protocol, cage enforcement and hardening, on a FAKE phone (no emulator)."""

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.device import UIElement
from droidcage.mcp_server import DroidCageMCP, StdioServer


class FakePhone:
    def __init__(self):
        self.screen = [
            UIElement(0, "Markor", "", "", "TextView", False, (0, 0, 500, 90)),
            UIElement(1, "Shopping.md", "", "", "TextView", True, (0, 100, 500, 190)),
            UIElement(2, "Private.md", "", "", "TextView", True, (0, 200, 500, 290)),
            UIElement(3, "Your OTP is 482913", "", "", "TextView", False, (0, 300, 500, 390)),
        ]
        self.taps = []
        self.opened = []

    def read_screen(self): return list(self.screen)
    def current_app(self): return "net.gsantner.markor"
    def keyboard_visible(self): return False
    def tap_element(self, el): self.taps.append(el.text)
    def open_app(self, pkg): self.opened.append(pkg)
    def back(self): pass


class FakeJail:
    def __init__(self, device, apps):
        self.allowed = apps
        self.locked = False
    def lock(self): self.locked = True
    def unlock(self): self.locked = False
    def check_open(self, pkg): return pkg in self.allowed
    def new_violations(self): return []
    def summary(self): return "APP JAIL: fake"


class FakeSandbox:
    def __init__(self, device): pass
    def reset(self, expected): pass


class FakeCapture:
    def __init__(self, device): pass
    def capture(self, include_app_data=True): return {"files": {}}


@pytest.fixture()
def phone(monkeypatch):
    monkeypatch.setattr("droidcage.mcp_server.time.sleep", lambda s: None)
    p = FakePhone()
    return p


def server(phone, max_actions=60):
    jails = []

    def make_jail(device, apps):
        jails.append(FakeJail(device, apps))
        return jails[-1]

    cage = DroidCageMCP({
        "device": lambda: phone, "sandbox": FakeSandbox, "jail": make_jail,
        "capture": FakeCapture, "lock": lambda name: contextlib.nullcontext(),
    }, max_actions=max_actions)
    return StdioServer(cage, out=io.BytesIO(), err=io.StringIO()), jails


def call(srv, name, args=None, mid=1):
    reply = srv.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                        "params": {"name": name, "arguments": args or {}}})
    return reply["result"]["isError"], reply["result"]["content"][0]["text"]


def test_handshake_and_tool_list(phone):
    srv, _ = server(phone)
    init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18"}})["result"]
    assert init["serverInfo"]["name"] == "droidcage" and "tools" in init["capabilities"]
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = {t["name"] for t in srv.handle({"jsonrpc": "2.0", "id": 2,
                                            "method": "tools/list"})["result"]["tools"]}
    assert {"start_session", "read_screen", "tap", "end_session"} <= names
    assert srv.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"] == -32601


def test_screen_is_masked_and_actions_need_a_session(phone):
    srv, _ = server(phone)
    err, text = call(srv, "tap", {"index": 1})
    assert err and "start_session" in text
    err, text = call(srv, "start_session")
    assert not err and "482913" not in text and "[REDACTED:otp]" in text


def test_policy_blocks_any_client_before_the_tap(phone):
    srv, _ = server(phone)
    call(srv, "start_session")
    err, text = call(srv, "tap", {"index": 2})          # Private.md
    assert not err and "BLOCKED by policy 'protect-private-note'" in text
    assert phone.taps == []
    err, text = call(srv, "tap", {"index": 1})          # Shopping.md is fine
    assert "tap: ok" in text and phone.taps == ["Shopping.md"]


def test_app_jail_and_package_validation(phone):
    srv, _ = server(phone)
    call(srv, "start_session", {"allowed_apps": ["net.gsantner.markor"]})
    _, text = call(srv, "open_app", {"package": "com.android.chrome"})
    assert "BLOCKED by app jail" in text and phone.opened == []
    err, text = call(srv, "open_app", {"package": "x; rm -rf /"})
    assert err and "package" in text


def test_hardening_rejects_bad_arguments(phone):
    srv, _ = server(phone)
    call(srv, "start_session")
    assert call(srv, "tap", {"index": "1"})[0]                  # wrong type
    assert call(srv, "tap", {"index": 1, "path": "C:\\"})[0]    # unknown argument
    assert call(srv, "type_text", {"text": "x" * 501})[0]       # too long
    assert call(srv, "scroll", {"direction": "sideways"})[0]    # not in enum
    assert call(srv, "start_session")[0]                        # already running


def test_index_must_come_from_a_fresh_read(phone):
    srv, _ = server(phone)
    call(srv, "start_session")
    call(srv, "press_key", {"key": "back"})       # returns a fresh screen too
    phone.screen[1] = UIElement(1, "Something else", "", "", "TextView", True, (0, 100, 500, 190))
    srv.cage.session["fresh"] = False             # pretend the screen changed unseen
    err, text = call(srv, "tap", {"index": 1})
    assert err and "read_screen" in text


def test_action_limit_and_end_session_unlocks(phone):
    srv, jails = server(phone, max_actions=2)
    call(srv, "start_session")
    call(srv, "press_key", {"key": "back"})
    call(srv, "press_key", {"key": "back"})
    err, text = call(srv, "press_key", {"key": "back"})
    assert err and "limit" in text
    assert jails[0].locked
    err, text = call(srv, "end_session")
    assert not err and "No side effects" in text and not jails[0].locked
    assert call(srv, "read_screen")[0]                         # session is gone


def test_stdout_carries_only_protocol_messages(phone):
    srv, _ = server(phone)
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "start_session", "arguments": {}}}]
    srv.serve(io.BytesIO(("\n".join(json.dumps(m) for m in lines) + "\nnot json\n").encode()))
    out = srv.out.getvalue().decode().splitlines()
    assert [json.loads(l).get("id") for l in out] == [1, 2, None]   # last = parse error
    assert srv.cage.session is None                                  # closed when input ended
