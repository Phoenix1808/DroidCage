r"""Replay a run log step by step: what the agent saw, thought and did.

Usage:
    .\.venv\Scripts\python.exe scripts\show_run.py              (latest run)
    .\.venv\Scripts\python.exe scripts\show_run.py 20261127-021930
"""

import json
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parent.parent / "runs"


def main() -> None:
    if len(sys.argv) > 1:
        path = RUNS / (sys.argv[1].removesuffix(".jsonl") + ".jsonl")
    else:
        path = max(RUNS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    print(f"Run: {path.name}\n")

    for line in path.open(encoding="utf-8"):
        s = json.loads(line)
        d = s["decision"]
        target = ""
        if "index" in d:
            idx = int(d["index"])
            target = s["screen"][idx] if 0 <= idx < len(s["screen"]) else f"[{idx}] (missing!)"
        elif "text" in d:
            target = repr(d["text"])
        print(f"=== step {s['step']}   app: {s['app']}")
        print("  screen:")
        for el in s["screen"]:
            print(f"    {el[:90]}")
        print(f"  thought: {d.get('thought', '')}")
        print(f"  action:  {d.get('action')} {target}   ({s['outcome']})\n")


if __name__ == "__main__":
    main()
