r"""Start DroidCage as an MCP server (stdio). Normally an MCP client starts this,
not you. Example client config (Claude Desktop / Claude Code):

    "droidcage": {
      "command": "D:\\Projects\\DroidCage\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Projects\\DroidCage\\scripts\\mcp_server.py"]
    }

See docs/MCP.md.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.mcp_server import main

if __name__ == "__main__":
    main()
