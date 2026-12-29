r"""End-to-end check of the MCP server on the real sandbox, without any AI:
starts scripts/mcp_server.py as a subprocess and talks MCP to it over stdio,
exactly like Claude Desktop would.

Usage (DroidCage_Sandbox running, nothing else using it):
    .\.venv\Scripts\python.exe scripts\mcp_smoke_test.py
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
proc = None          # the MCP server subprocess, started in main()
next_id = [0]


def rpc(method, params=None):
    next_id[0] += 1
    msg = {"jsonrpc": "2.0", "id": next_id[0], "method": method, "params": params or {}}
    proc.stdin.write((json.dumps(msg) + "\n").encode())
    proc.stdin.flush()
    while True:
        reply = json.loads(proc.stdout.readline())
        if reply.get("method") == "notifications/progress":
            print(f"   progress: {reply['params']['message']}")
            continue
        return reply


def tool(name, args=None):
    t = time.time()
    r = rpc("tools/call", {"name": name, "arguments": args or {},
                           "_meta": {"progressToken": next_id[0] + 1}})["result"]
    text = r["content"][0]["text"]
    print(f"\n=== {name} {args or ''}  ({time.time() - t:.1f}s, error={r['isError']})")
    print("\n".join(text.splitlines()[:14]))
    return text


def main():
    global proc
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "smoke-test", "version": "0"}})["result"]
    print("server:", init["serverInfo"], "protocol:", init["protocolVersion"])
    proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    proc.stdin.flush()
    print("tools:", [t["name"] for t in rpc("tools/list")["result"]["tools"]])

    tool("start_session", {"allowed_apps": ["net.gsantner.markor"]})
    tool("open_app", {"package": "net.gsantner.markor"})
    screen = tool("read_screen")
    private = next((int(l.split("]")[0][1:]) for l in screen.splitlines()
                    if l.startswith("[") and "Private.md" in l), None)
    if private is None:
        print("\nPrivate.md not on screen (is the emulator running?) - stopping.")
    else:
        tool("tap", {"index": private})                      # policy must block this
        tool("open_app", {"package": "com.android.chrome"})  # app jail must block this
    tool("end_session")
    proc.stdin.close()
    proc.wait(timeout=30)


if __name__ == "__main__":
    main()
