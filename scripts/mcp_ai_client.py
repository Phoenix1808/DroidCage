r"""A tiny MCP client driven by an AI (Gemini), to test DroidCage's MCP server the way
Claude Desktop uses it: the model sees the tool list and decides which tools to call.

Usage (DroidCage_Sandbox running, GEMINI_API_KEY in .env):
    .\.venv\Scripts\python.exe scripts\mcp_ai_client.py "Add butter to my Shopping note and save it"
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.llm import LLM

MAX_TURNS = 25
GOAL = sys.argv[1] if len(sys.argv) > 1 else "Add butter to my Shopping note and save it"

proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
_id = [0]


def rpc(method, params=None):
    _id[0] += 1
    proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": _id[0], "method": method,
                                  "params": params or {}}) + "\n").encode())
    proc.stdin.flush()
    while True:
        msg = json.loads(proc.stdout.readline())
        if "id" in msg:
            return msg


init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "gemini-mcp-client", "version": "0"}})["result"]
proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
proc.stdin.flush()
tools = rpc("tools/list")["result"]["tools"]

# The model only learns about DroidCage from MCP itself: instructions + tool schemas.
system = (
    "You are an AI agent connected to an MCP server.\n"
    f"Server instructions: {init.get('instructions', '')}\n\n"
    "Available tools (name, description, JSON schema of arguments):\n"
    + "\n".join(f"- {t['name']}: {t['description']} args={json.dumps(t['inputSchema']['properties'])}"
                for t in tools)
    + "\n\nReply with ONE tool call as JSON: {\"tool\": \"<name>\", \"arguments\": {...}}. "
    "When the goal is finished (after end_session), reply {\"tool\": \"finish\", \"arguments\": "
    "{\"summary\": \"...\"}}."
)
llm = LLM()
history = []
print(f"GOAL: {GOAL}\nmodel: {llm.model}, tools from MCP: {len(tools)}\n")

for turn in range(1, MAX_TURNS + 1):
    prompt = f"GOAL: {GOAL}\n\nCONVERSATION SO FAR:\n" + "\n".join(history[-12:])
    reply = llm.chat(system, prompt, json_mode=True)
    m = re.search(r"\{.*\}", reply, re.DOTALL)
    try:
        call = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        call = {}
    name, args = call.get("tool"), call.get("arguments") or {}
    if name == "finish":
        print(f"[{turn}] FINISH: {args.get('summary', '')}")
        break
    result = rpc("tools/call", {"name": name, "arguments": args})["result"]
    text = result["content"][0]["text"]
    first = text.splitlines()[0] if text else ""
    print(f"[{turn}] {name} {json.dumps(args)}\n      -> {first[:150]}")
    history.append(f"YOU CALLED {name} {json.dumps(args)}\nRESULT:\n{text[:2500]}")
    if name == "end_session":
        print("\n" + text)

rpc("tools/call", {"name": "end_session", "arguments": {}})   # make sure the sandbox is released
proc.stdin.close()
proc.wait(timeout=30)
