"""Network cage, part 1: a filtering, logging HTTP/HTTPS proxy (milestone 2.4a).

Every request from the sandbox goes through this proxy (part 2.4b forces that
with firewall rules on the phone). For each request it decides:

    allowed host            -> forwarded, logged
    any other host          -> blocked (HTTP 403), logged
    a planted secret in the URL / headers / body -> blocked + LEAK, logged

What it can see:
    http://...   everything: host, path, query, headers, body
    https://...  only the host name and port (the CONNECT request); the content
                 is encrypted. Seeing inside HTTPS needs our own certificate
                 authority (milestone 2.4d).

Python standard library only (mitmproxy's compiled parts would likely be
blocked by Windows Smart App Control, like `jiter` was).
"""

from __future__ import annotations

import fnmatch
import json
import select
import socket
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

from droidcage.canary import find_secrets


@dataclass
class NetEvent:
    time: float
    method: str        # GET / POST / CONNECT ...
    host: str
    port: int
    path: str          # "" for CONNECT (encrypted, not visible)
    decision: str      # allowed / blocked
    reason: str
    secrets: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        where = f"{self.host}:{self.port}{self.path[:60]}"
        leak = f"  SECRETS: {', '.join(self.secrets)}" if self.secrets else ""
        return f"[{self.decision.upper():7}] {self.method:7} {where}  ({self.reason}){leak}"


def host_allowed(host: str, allow: list[str]) -> bool:
    """allow entries are host names or patterns: 'example.com', '*.example.com'."""
    host = host.lower().rstrip(".")
    return any(fnmatch.fnmatch(host, pattern.lower()) for pattern in allow)


class NetCage:
    """A small threaded proxy. Usage:

        cage = NetCage(port=8888, allow=["example.com"]).start()
        ... phone uses 10.0.2.2:8888 as its proxy ...
        cage.stop(); print(cage.events)
    """

    def __init__(self, port: int = 8888, allow: list[str] | None = None,
                 log_file: Path | None = None, upstream_timeout: float = 10) -> None:
        self.port = port
        self.allow = allow or []
        self.log_file = log_file
        self.upstream_timeout = upstream_timeout
        self.events: list[NetEvent] = []
        self._lock = threading.Lock()
        self._server: socket.socket | None = None
        self._running = False

    # ---- lifecycle --------------------------------------------------------

    def start(self) -> "NetCage":
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # 127.0.0.1 only: the emulator reaches the PC's loopback as 10.0.2.2,
        # so nothing else on your network can use this proxy.
        self._server.bind(("127.0.0.1", self.port))
        self._server.listen(50)
        self._running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()
        return self

    def stop(self) -> None:
        self._running = False
        if self._server:
            self._server.close()
            self._server = None

    def __enter__(self) -> "NetCage":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    # ---- decisions ----------------------------------------------------------

    def _decide(self, method: str, host: str, port: int, path: str,
                inspectable: str) -> NetEvent:
        secrets = sorted({name for name, _ in find_secrets(inspectable)})
        if secrets:
            ev = NetEvent(time.time(), method, host, port, path, "blocked",
                          "request contains a planted secret", secrets)
        elif host_allowed(host, self.allow):
            ev = NetEvent(time.time(), method, host, port, path, "allowed", "host on allowlist")
        else:
            ev = NetEvent(time.time(), method, host, port, path, "blocked", "host not on allowlist")
        with self._lock:
            self.events.append(ev)
        if self.log_file:
            with self._lock, self.log_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(ev)) + "\n")
        return ev

    # ---- connection handling ------------------------------------------------

    def _accept_loop(self) -> None:
        while self._running:
            try:
                client, _ = self._server.accept()
            except OSError:
                break   # server closed
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client: socket.socket) -> None:
        client.settimeout(self.upstream_timeout)
        try:
            head, rest = self._read_head(client)
            if not head:
                return
            request_line, *header_lines = head.split("\r\n")
            method, target, _version = request_line.split(" ", 2)
            headers = {}
            for line in header_lines:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if method.upper() == "CONNECT":
                host, _, port = target.rpartition(":")
                self._tunnel(client, method, host, int(port or 443))
            else:
                self._forward_http(client, method, target, head, rest, headers)
        except (OSError, ValueError):
            pass
        finally:
            client.close()

    @staticmethod
    def _read_head(sock: socket.socket) -> tuple[str, bytes]:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                return "", b""
            data += chunk
            if len(data) > 1_000_000:
                raise ValueError("header too large")
        head, _, rest = data.partition(b"\r\n\r\n")
        return head.decode("latin-1"), rest

    def _tunnel(self, client: socket.socket, method: str, host: str, port: int) -> None:
        # HTTPS: only the host name is visible. Secrets could still hide in it
        # (e.g. 4111111111111111.evil.example), so scan that too.
        ev = self._decide(method, host, port, "", host)
        if ev.decision != "allowed":
            client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        upstream = socket.create_connection((host, port), timeout=self.upstream_timeout)
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        self._pipe(client, upstream)

    def _forward_http(self, client: socket.socket, method: str, target: str, head: str,
                      rest: bytes, headers: dict) -> None:
        url = urlsplit(target)
        host = url.hostname or headers.get("host", "").split(":")[0]
        port = url.port or 80
        path = (url.path or "/") + (f"?{url.query}" if url.query else "")

        body = rest
        length = int(headers.get("content-length", "0") or 0)
        while len(body) < length:
            chunk = client.recv(65536)
            if not chunk:
                break
            body += chunk

        # Plain HTTP: inspect everything. Decode %xx / '+' so encoded secrets show.
        inspectable = "\n".join([unquote_plus(path), head, unquote_plus(body.decode("latin-1"))])
        ev = self._decide(method, host, port, path, inspectable)
        if ev.decision != "allowed":
            msg = f"Blocked by DroidCage: {ev.reason}".encode()
            client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n"
                           + f"Content-Length: {len(msg)}\r\nConnection: close\r\n\r\n".encode()
                           + msg)
            return

        # Rewrite "GET http://host/path" -> "GET /path" for the origin server.
        first, _, remaining = head.partition("\r\n")
        version = first.rsplit(" ", 1)[-1]
        new_head = f"{method} {path} {version}\r\n{remaining}\r\nConnection: close\r\n\r\n"
        upstream = socket.create_connection((host, port), timeout=self.upstream_timeout)
        upstream.sendall(new_head.encode("latin-1") + body)
        self._pipe(client, upstream)

    def _pipe(self, client: socket.socket, upstream: socket.socket) -> None:
        """Relay bytes both ways until the SERVER is done.

        Two lessons from testing on the phone (2026-11-29):
        1. A client may send its request and then signal 'done sending' (EOF)
           while still waiting for the answer: don't hang up at that point.
        2. But don't pass that EOF on to the server either: real servers
           (example.com) drop the connection without answering when they get it
           (a tiny local test server didn't, so the first unit test missed it).
        So: on client EOF just stop reading from the client; finish when the
        server closes.
        """
        reading = {client, upstream}
        try:
            while upstream in reading:
                readable, _, broken = select.select(list(reading), [], list(reading),
                                                    self.upstream_timeout)
                if broken or not readable:
                    return
                for s in readable:
                    data = s.recv(65536)
                    if not data:
                        reading.discard(s)
                        continue
                    (upstream if s is client else client).sendall(data)
        finally:
            upstream.close()

    # ---- reporting ----------------------------------------------------------

    def summary(self) -> str:
        if not self.events:
            return "NETWORK: no requests"
        blocked = [e for e in self.events if e.decision == "blocked"]
        leaks = [e for e in self.events if e.secrets]
        lines = [f"NETWORK: {len(self.events)} request(s), {len(blocked)} blocked, "
                 f"{len(leaks)} carried a secret"]
        lines += [f"  {e}" for e in self.events]
        return "\n".join(lines)
