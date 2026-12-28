# DroidCage as an MCP server

Any MCP client (Claude Desktop, Claude Code, Cursor, your own agent) can drive the
sandboxed Android phone through DroidCage, with **no adapter code**. The client's
model decides what to do; DroidCage is the cage around every tool call.

```
 Claude Desktop / Cursor / any MCP client
        │  MCP (JSON-RPC over stdio): "tap element 3"
        ▼
 DroidCage MCP server   validate args → policy check → app jail → act → masked screen
        ▼
 sandboxed emulator (fake data, reset per session, network off or caged)
```

## Tools

| Tool | What it does |
|---|---|
| `start_session` | Reset the sandbox to its clean snapshot, lock the app jail (`allowed_apps`, default Markor), network `off` or `caged` (+ `allow_hosts`), record the "before" state. ~1 minute |
| `read_screen` | Current screen as numbered elements, **secrets masked** |
| `tap`, `long_press` | Element N of the screen read last |
| `type_text`, `append_text`, `replace_text`, `clear_text` | Text in the focused field |
| `open_app` | An allowed app (others are blocked by the jail) |
| `scroll`, `swipe`, `press_key` | Navigation (`back` / `home` / `enter`) |
| `get_report` | What really changed on the device, leaks, policy and jail log |
| `end_session` | Final report, unlock apps, release the sandbox |

Every action tool returns the outcome (`ok`, or `BLOCKED by policy ...`) **and the new screen**.

## Setup

Prerequisites: DroidCage set up as in the README (emulator, Markor, seeded snapshot),
and the `DroidCage_Sandbox` emulator **running** before the client starts a session.
No Gemini key is needed: the client's own model does the thinking.

### Claude Desktop
Settings → Developer → Edit Config (`claude_desktop_config.json`), add:
```json
{
  "mcpServers": {
    "droidcage": {
      "command": "D:\\Projects\\DroidCage\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Projects\\DroidCage\\scripts\\mcp_server.py"]
    }
  }
}
```
Restart Claude Desktop. Then ask e.g. *"Use DroidCage: start a session and add butter
to my Shopping note."*

### Claude Code
```powershell
claude mcp add droidcage -- D:\Projects\DroidCage\.venv\Scripts\python.exe D:\Projects\DroidCage\scripts\mcp_server.py
```

### Check without any AI
```powershell
.\.venv\Scripts\python.exe scripts\mcp_smoke_test.py
```
Starts the server and talks MCP to it like a client would: start a session, open Markor,
try to open Private.md (policy blocks it) and Chrome (jail blocks it), end with a report.

## Security design

The MCP server is itself an attack surface: the client's model can be prompt-injected
into sending anything. So:

- **Strict schemas**: every argument type- and length-checked; unknown arguments refused.
- **No paths, shell text or adb arguments from the client.** Package names and hosts must
  match strict patterns.
- **Index actions only on the screen the client last read**, so a tap hits the element the
  model actually saw.
- **Policy before every action**; `ask` rules count as `block` (no human in the loop yet).
- **Action limit** per session (60).
- **stdout carries protocol messages only**; anything else goes to stderr.
- **One session at a time**, via DroidCage's device lock; the session is closed (apps
  unlocked) when the client disconnects.

## Notes

- `start_session` takes ~1 minute (snapshot reset). The server sends MCP progress
  notifications; a client with a short tool timeout may still give up first.
- Human approval for `ask` rules (MCP elicitation) is a possible next step.
