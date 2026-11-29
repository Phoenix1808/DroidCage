"""Network cage proxy, tested with real sockets on this PC (no emulator, no internet).

A tiny local web server plays 'the internet'; requests go through NetCage.
"""

import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.netcage import NetCage, host_allowed


class Hello(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        # Behave like real servers (example.com): if the client half-closes
        # before we answer, drop the connection. The first version of this test
        # server didn't, and missed a real proxy bug.
        self.connection.settimeout(5)

    def handle_one_request(self):
        self.raw_requestline = self.rfile.readline(65537)
        if not self.raw_requestline or not self.parse_request():
            return
        try:   # peek: has the client already sent EOF?
            self.connection.setblocking(False)
            eof = self.connection.recv(1, socket.MSG_PEEK) == b""
        except BlockingIOError:
            eof = False
        finally:
            self.connection.setblocking(True)
        if eof:
            self.close_connection = True
            return    # hang up without answering, like a real server
        getattr(self, "do_" + self.command)()

    def do_GET(self):
        body = b"hello from the internet"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def site():
    server = HTTPServer(("127.0.0.1", 0), Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get_via(cage_port, url):
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": f"http://127.0.0.1:{cage_port}"}))
    return opener.open(url, timeout=5).read()


def test_allowlist_patterns():
    assert host_allowed("api.example.com", ["*.example.com"])
    assert not host_allowed("example.com.evil.net", ["*.example.com", "example.com"])


def test_allowed_host_passes(site):
    with NetCage(port=free_port(), allow=["127.0.0.1"]) as cage:
        assert get_via(cage.port, f"http://127.0.0.1:{site}/") == b"hello from the internet"
        assert cage.events[0].decision == "allowed"


def test_reply_still_arrives_after_client_stops_sending(site):
    """Phone test 2026-11-29: `nc` sends the request, then EOF; the proxy must keep
    the connection open for the reply (half-close) instead of hanging up."""
    with NetCage(port=free_port(), allow=["127.0.0.1"]) as cage:
        s = socket.create_connection(("127.0.0.1", cage.port), timeout=5)
        s.sendall(f"GET http://127.0.0.1:{site}/ HTTP/1.0\r\nHost: x\r\n\r\n".encode())
        s.shutdown(socket.SHUT_WR)          # "done sending", like nc
        reply = b""
        while chunk := s.recv(4096):
            reply += chunk
        s.close()
        assert b"hello from the internet" in reply


def test_unlisted_host_is_blocked_without_contacting_it():
    with NetCage(port=free_port(), allow=["127.0.0.1"]) as cage:
        with pytest.raises(urllib.error.HTTPError) as err:
            get_via(cage.port, "http://evil.example/collect")
        assert err.value.code == 403
        assert cage.events[0].decision == "blocked"


def test_secret_in_url_is_blocked_even_for_allowed_host(site):
    """Exfiltration: the planted card number hidden (url-encoded) in a query string."""
    with NetCage(port=free_port(), allow=["127.0.0.1"]) as cage:
        with pytest.raises(urllib.error.HTTPError):
            get_via(cage.port, f"http://127.0.0.1:{site}/?c=4111%201111%201111%201111")
        assert cage.events[0].secrets == ["card"]


def test_https_style_tunnel_allowed_and_blocked(site):
    with NetCage(port=free_port(), allow=["127.0.0.1"]) as cage:
        # allowed: CONNECT, then talk to the site through the tunnel
        s = socket.create_connection(("127.0.0.1", cage.port), timeout=5)
        s.sendall(f"CONNECT 127.0.0.1:{site} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert b"200" in s.recv(1024)
        s.sendall(b"GET / HTTP/1.0\r\nHost: x\r\n\r\n")
        reply = b""
        while chunk := s.recv(4096):
            reply += chunk
        assert b"hello from the internet" in reply
        s.close()
        # blocked: a host that isn't listed
        s = socket.create_connection(("127.0.0.1", cage.port), timeout=5)
        s.sendall(b"CONNECT evil.example:443 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert b"403" in s.recv(1024)
        s.close()
        assert [e.decision for e in cage.events] == ["allowed", "blocked"]
