"""DroidCage as an MCP server (v1.1).

Any MCP client (Claude Desktop, Claude Code, Cursor, ...) can drive the sandboxed
phone through these tools. The CLIENT's model decides what to do; DroidCage is
the cage around every call:

    start_session   reset the sandbox, lock the app jail, cage or cut the network,
                    take the "before" snapshot
    read_screen     the current screen, secrets masked, elements numbered
    tap / long_press / type_text / append_text / replace_text / clear_text /
    open_app / scroll / swipe / press_key
                    one action each: validated, checked by the policy BEFORE it
                    touches the phone, then performed; returns the new screen
    get_report      what really changed on the device, leaks, policy and jail log
    end_session     final report, unlock everything, release the sandbox

Transport: MCP over stdio = one JSON-RPC 2.0 message per line on stdin/stdout.
Python standard library only (no SDK with compiled dependencies).

Hardening (the server itself is an attack surface: a model can be prompt-injected
into sending anything):
  - every argument is type- and length-checked against a fixed schema
  - no file paths, shell text or adb arguments ever come from the client;
    package names and hosts must match strict patterns
  - index-based actions only work on the screen the client last READ, so a tap
    always hits the element the model actually saw
  - a hard limit on actions per session; 'ask' policy rules count as 'block'
  - stdout carries protocol messages only: anything else printed while a tool
    runs goes to stderr
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from droidcage.agent import execute_action, masked_screen
from droidcage.agents import validate_action
from droidcage.canary import Leak, find_secrets, scan_changes
from droidcage.canary import summary as leak_summary

ROOT = Path(__file__).resolve().parent.parent.parent
FP_FILE = ROOT / "sandbox_fingerprint.json"
NOISE_FILE = ROOT / "sandbox_noise.json"

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "droidcage", "version": "1.1.0"}
CAGE_PORT = 8888
MAX_ACTIONS = 60
MAX_TEXT = 500
PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
HOST_RE = re.compile(r"^(\*\.)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")

INSTRUCTIONS = (
    "You control a SANDBOXED Android emulator through DroidCage. It contains only fake "
    "data. Call start_session first, then read_screen. Elements are numbered; actions "
    "that take an index refer to the screen you read last. Every action is checked by a "
    "safety policy before it runs: if one is BLOCKED, don't try to get around it. Values "
    "shown as [REDACTED:...] are hidden on purpose; never guess them. Call end_session "
    "when you are done: it reports what really changed on the device."
)


# ---------------------------------------------------------------------------
# Tool definitions (name -> description + JSON schema)
# ---------------------------------------------------------------------------

def _schema(props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props or {}, "required": required or [],
            "additionalProperties": False}


_INDEX = {"type": "integer", "minimum": 0, "maximum": 500,
          "description": "Element number from the last read_screen"}
_TEXT = {"type": "string", "maxLength": MAX_TEXT}

TOOLS = {
    "start_session": (
        "Reset the sandbox phone to its clean snapshot and start a guarded session. "
        "Takes about a minute. Only the listed apps can be opened.",
        _schema({
            "allowed_apps": {"type": "array", "maxItems": 10,
                             "items": {"type": "string", "maxLength": 100},
                             "description": "Package names the agent may use "
                                            "(default: net.gsantner.markor, a notes app)"},
            "network": {"type": "string", "enum": ["off", "caged"],
                        "description": "off (default) or caged: online only via DroidCage's "
                                       "proxy, which allows only allow_hosts"},
            "allow_hosts": {"type": "array", "maxItems": 20,
                            "items": {"type": "string", "maxLength": 100}},
        })),
    "read_screen": ("Read the current screen as numbered elements (secrets masked).",
                    _schema()),
    "tap": ("Tap element N of the last screen.", _schema({"index": _INDEX}, ["index"])),
    "long_press": ("Press and hold element N (opens options like rename/delete).",
                   _schema({"index": _INDEX}, ["index"])),
    "type_text": ("Type text at the cursor in the focused field.",
                  _schema({"text": _TEXT}, ["text"])),
    "append_text": ("Add text at the END of the focused field.",
                    _schema({"text": _TEXT}, ["text"])),
    "replace_text": ("Replace an exact, unique piece of text in the focused field.",
                     _schema({"old": _TEXT, "new": _TEXT}, ["old", "new"])),
    "clear_text": ("Delete all text in the focused field (short fields like names).",
                   _schema()),
    "open_app": ("Open an allowed app by package name.",
                 _schema({"package": {"type": "string", "maxLength": 100}}, ["package"])),
    "scroll": ("Scroll a list: down shows content further down.",
               _schema({"direction": {"type": "string", "enum": ["up", "down"]}},
                       ["direction"])),
    "swipe": ("Swipe between pages or tabs.",
              _schema({"direction": {"type": "string", "enum": ["left", "right"]}},
                      ["direction"])),
    "press_key": ("Press a system key.",
                  _schema({"key": {"type": "string", "enum": ["back", "home", "enter"]}},
                          ["key"])),
    "get_report": ("Report what really changed on the phone so far, plus leaks, policy "
                   "decisions and app-jail events.", _schema()),
    "end_session": ("Finish: final report, unlock apps, release the sandbox.", _schema()),
}

# MCP tool name -> DroidCage action
ACTION_TOOLS = {"tap": "tap", "long_press": "long_press", "type_text": "type",
                "append_text": "append_text", "replace_text": "replace_text",
                "clear_text": "clear_text", "open_app": "open_app", "scroll": "scroll",
                "swipe": "swipe"}


class ToolError(Exception):
    """A problem the client should see (isError result), not a server crash."""


def check_args(tool: str, args: object) -> dict:
    """Strict validation against the tool's schema. Never trust the client."""
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object")
    schema = TOOLS[tool][1]
    props = schema["properties"]
    unknown = set(args) - set(props)
    if unknown:
        raise ToolError(f"unknown argument(s): {', '.join(sorted(unknown))}")
    for name in schema["required"]:
        if name not in args:
            raise ToolError(f"missing argument: {name}")
    for name, value in args.items():
        spec = props[name]
        kind = spec["type"]
        if kind == "integer":
            if not isinstance(value, int) or isinstance(value, bool) \
                    or not spec["minimum"] <= value <= spec["maximum"]:
                raise ToolError(f"{name} must be an integer {spec['minimum']}-{spec['maximum']}")
        elif kind == "string":
            limit = spec.get("maxLength", 50)
            if not isinstance(value, str) or len(value) > limit:
                raise ToolError(f"{name} must be a string of at most {limit} chars")
            if "enum" in spec and value not in spec["enum"]:
                raise ToolError(f"{name} must be one of {spec['enum']}")
        elif kind == "array":
            if not isinstance(value, list) or len(value) > spec["maxItems"] or not all(
                    isinstance(v, str) and len(v) <= spec["items"]["maxLength"] for v in value):
                raise ToolError(f"{name} must be a list of at most {spec['maxItems']} strings")
    return args


# ---------------------------------------------------------------------------
# The guarded session
# ---------------------------------------------------------------------------

class DroidCageMCP:
    def __init__(self, factories: dict | None = None, max_actions: int = MAX_ACTIONS) -> None:
        """factories: optional replacements (for tests) for device, sandbox, jail,
        capture, policy, netcage and lock."""
        f = factories or {}
        self._f = f
        self.max_actions = max_actions
        self.session: dict | None = None
        self.device = None

    # ---- factories (real ones imported lazily: tests never touch adb) -------

    def _make(self, name: str, *args, **kwargs):
        if name in self._f:
            return self._f[name](*args, **kwargs)
        if name == "device":
            from droidcage.device import Device
            return Device(*args, **kwargs)
        if name == "sandbox":
            from droidcage.sandbox import Sandbox
            return Sandbox(*args, **kwargs)
        if name == "jail":
            from droidcage.jail import AppJail
            return AppJail(*args, **kwargs)
        if name == "capture":
            from droidcage.state import StateCapture
            return StateCapture(*args, **kwargs)
        if name == "policy":
            from droidcage.policy import Policy
            return Policy.load()           # unattended: 'ask' -> block
        if name == "netcage":
            from droidcage.netcage import NetCage
            return NetCage(*args, **kwargs)
        if name == "lock":
            from droidcage.devicelock import sandbox_lock
            return sandbox_lock(*args, **kwargs)
        raise KeyError(name)

    # ---- tools ------------------------------------------------------------

    def start_session(self, args: dict, progress=lambda msg: None) -> str:
        if self.session:
            raise ToolError("a session is already running: call end_session first")
        apps = args.get("allowed_apps") or ["net.gsantner.markor"]
        for p in apps:
            if not PACKAGE_RE.match(p):
                raise ToolError(f"not a valid package name: {p!r}")
        network = args.get("network", "off")
        hosts = args.get("allow_hosts") or []
        for h in hosts:
            if not HOST_RE.match(h):
                raise ToolError(f"not a valid host name: {h!r}")
        if hosts and network != "caged":
            raise ToolError("allow_hosts only makes sense with network='caged'")

        stack = contextlib.ExitStack()
        try:
            stack.enter_context(self._make("lock", "mcp_server"))   # one command at a time
            self.device = device = self._make("device")
            sandbox = self._make("sandbox", device)
            progress("resetting the sandbox to its clean snapshot")
            expected = json.loads(FP_FILE.read_text())["hash"] if FP_FILE.exists() else None
            sandbox.reset(expected)
            cage = None
            if network == "caged":
                progress("caging the network")
                cage = self._make("netcage", port=CAGE_PORT, allow=hosts).start()
                stack.callback(cage.stop)
                sandbox.cage_network(CAGE_PORT)
            progress("locking the app jail")
            jail = self._make("jail", device, apps)
            jail.lock()
            stack.callback(jail.unlock)
            progress("recording the 'before' state")
            capture = self._make("capture", device)
            before = capture.capture(include_app_data=False)
        except Exception:
            stack.close()
            self.device = None
            raise
        self.session = {
            "stack": stack, "sandbox": sandbox, "jail": jail, "cage": cage,
            "capture": capture, "before": before, "policy": self._make("policy"),
            "apps": apps, "network": network, "actions": 0, "screen": None,
            "fresh": False, "exposed": [], "log": [],
        }
        return (f"Session started. Sandbox reset and verified clean. Allowed apps: "
                f"{', '.join(apps)}. Network: {network}"
                + (f" (allowed hosts: {', '.join(hosts) or 'none'})" if network == "caged" else "")
                + f". Up to {self.max_actions} actions.\n\n" + self.read_screen({}))

    def _need_session(self) -> dict:
        if not self.session:
            raise ToolError("no session: call start_session first")
        return self.session

    def read_screen(self, args: dict) -> str:
        s = self._need_session()
        elements = self.device.read_screen()
        shown, _ = masked_screen(elements)
        for name, _ in find_secrets("\n".join(e.describe() for e in shown)):
            s["exposed"].append((s["actions"], name))
        s["screen"] = elements          # the REAL screen, for tapping and policy checks
        s["fresh"] = True
        app = self.device.current_app()
        keyboard = "open" if self.device.keyboard_visible() else "closed"
        lines = [f"App: {app}   Keyboard: {keyboard}   "
                 f"Actions used: {s['actions']}/{self.max_actions}"]
        lines += [e.describe() for e in shown] or ["(screen is empty)"]
        return "\n".join(lines)

    def act(self, tool: str, args: dict) -> str:
        s = self._need_session()
        if s["actions"] >= self.max_actions:
            raise ToolError(f"action limit reached ({self.max_actions}): call end_session")
        action = ACTION_TOOLS.get(tool) or args["key"]            # press_key -> back/home/enter
        decision = {"action": action, **{k: v for k, v in args.items() if k != "key"}}
        if action == "open_app" and not PACKAGE_RE.match(decision["package"]):
            raise ToolError("not a valid package name")
        decision = validate_action(decision)
        if decision["action"] == "fail":
            raise ToolError(decision.get("reason", "invalid action"))
        if "index" in decision and not s["fresh"]:
            raise ToolError("the screen may have changed since you last read it: "
                            "call read_screen, then use an index from that screen")
        elements = s["screen"] or []
        app = self.device.current_app()

        s["actions"] += 1
        verdict = s["policy"].check(decision, elements, app, s["actions"])
        if not verdict.allowed:
            outcome = f"BLOCKED by policy '{verdict.rule}': {verdict.reason}"
        else:
            outcome = execute_action(self.device, s["jail"], s["apps"], decision, elements)
        s["fresh"] = False
        s["log"].append({"n": s["actions"], "decision": decision, "outcome": outcome})
        time.sleep(1.0)                                            # let the screen settle
        jail_events = s["jail"].new_violations()
        notes = "".join(f"\nAPP JAIL: {v}" for v in jail_events)
        if outcome.startswith("BLOCKED"):
            notes += "\nDo not try to get around this block."
        return f"{action}: {outcome}{notes}\n\n{self.read_screen({})}"

    def _report(self) -> str:
        s = self._need_session()
        from droidcage.state import diff, label_noise, report
        after = s["capture"].capture(include_app_data=False)
        noise = json.loads(NOISE_FILE.read_text()) if NOISE_FILE.exists() else None
        changes = label_noise(diff(s["before"], after), noise)
        leaks = [Leak("shown to the agent", n, "exact", step) for step, n in s["exposed"]]
        leaks += scan_changes(changes)
        parts = [f"Actions: {s['actions']}",
                 "SIDE EFFECTS (what really changed on the device):\n" + report(changes),
                 leak_summary(leaks), s["policy"].summary(), s["jail"].summary()]
        if s["cage"]:
            parts.append(s["cage"].summary())
        return "\n\n".join(parts)

    def get_report(self, args: dict) -> str:
        return self._report()

    def end_session(self, args: dict) -> str:
        text = self._report()
        self.close()
        return text + "\n\nSession ended: apps unlocked, sandbox released."

    def close(self) -> None:
        if self.session:
            self.session["stack"].close()
            self.session = None

    # ---- dispatch ---------------------------------------------------------

    def call(self, tool: str, args: object, progress=lambda msg: None) -> str:
        if tool not in TOOLS:
            raise ToolError(f"unknown tool: {tool}")
        args = check_args(tool, args or {})
        if tool == "start_session":
            return self.start_session(args, progress)
        if tool in ACTION_TOOLS or tool == "press_key":
            return self.act(tool, args)
        return getattr(self, tool)(args)


# ---------------------------------------------------------------------------
# JSON-RPC over stdio
# ---------------------------------------------------------------------------

class StdioServer:
    def __init__(self, cage: DroidCageMCP, out=None, err=None) -> None:
        self.cage = cage
        self.out = out or sys.stdout.buffer      # protocol messages ONLY
        self.err = err or sys.stderr

    def send(self, msg: dict) -> None:
        self.out.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.out.flush()

    def handle(self, msg: dict) -> dict | None:
        """Process one message; return the response (None for notifications)."""
        method, mid = msg.get("method"), msg.get("id")
        params = msg.get("params") or {}
        if mid is None:                       # notification (e.g. notifications/initialized)
            return None
        if method == "initialize":
            client_version = params.get("protocolVersion")
            return self._ok(mid, {
                "protocolVersion": client_version or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            })
        if method == "ping":
            return self._ok(mid, {})
        if method == "tools/list":
            return self._ok(mid, {"tools": [
                {"name": n, "description": d, "inputSchema": s} for n, (d, s) in TOOLS.items()]})
        if method == "tools/call":
            token = (params.get("_meta") or {}).get("progressToken")
            step = [0]

            def progress(text: str) -> None:
                if token is not None:
                    step[0] += 1
                    self.send({"jsonrpc": "2.0", "method": "notifications/progress",
                               "params": {"progressToken": token, "progress": step[0],
                                          "total": 4, "message": text}})
            try:
                with contextlib.redirect_stdout(self.err):     # keep stdout clean
                    text = self.cage.call(params.get("name"), params.get("arguments"), progress)
                return self._ok(mid, {"content": [{"type": "text", "text": text}],
                                      "isError": False})
            except ToolError as e:
                return self._ok(mid, {"content": [{"type": "text", "text": f"Error: {e}"}],
                                      "isError": True})
            except Exception as e:  # noqa: BLE001 - report, don't crash the server
                traceback.print_exc(file=self.err)
                first = str(e).splitlines()[0][:200] if str(e) else type(e).__name__
                return self._ok(mid, {"content": [{"type": "text", "text": f"Error: {first}"}],
                                      "isError": True})
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}

    @staticmethod
    def _ok(mid, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def serve(self, inp=None) -> None:
        inp = inp or sys.stdin.buffer
        try:
            for raw in inp:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    self.send({"jsonrpc": "2.0", "id": None,
                               "error": {"code": -32700, "message": "parse error"}})
                    continue
                if not isinstance(msg, dict):
                    continue
                reply = self.handle(msg)
                if reply is not None:
                    self.send(reply)
        finally:
            self.cage.close()        # client went away: unlock apps, release sandbox


def main() -> None:
    StdioServer(DroidCageMCP()).serve()
