"""LLM client retry behaviour, with the network faked (no real API calls)."""

import http.client
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import droidcage.llm as llm_module  # noqa: E402


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_retries_when_server_drops_connection(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = {"n": 0}

    def fake_urlopen(request, timeout):
        calls["n"] += 1
        if calls["n"] == 1:   # first attempt: the bug we hit on 2026-11-29
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        body = {"choices": [{"message": {"content": '{"action": "done"}'}}]}
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: None)   # don't actually wait

    reply = llm_module.LLM().chat("sys", "user")
    assert reply == '{"action": "done"}'
    assert calls["n"] == 2   # failed once, retried once, succeeded


def test_survives_a_longer_internet_outage(monkeypatch):
    """4 failures in a row (like 'getaddrinfo failed' on 2026-11-29) must not end the run."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = {"n": 0}
    waited = []

    def fake_urlopen(request, timeout):
        calls["n"] += 1
        if calls["n"] <= 4:
            raise llm_module.urllib.error.URLError("[Errno 11001] getaddrinfo failed")
        body = {"choices": [{"message": {"content": "ok"}}]}
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(llm_module.time, "sleep", waited.append)

    assert llm_module.LLM().chat("sys", "user") == "ok"
    assert waited == [2, 5, 10, 20]   # patient back-off, ~37 s of waiting in real life
