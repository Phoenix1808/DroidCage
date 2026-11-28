r"""Check which Gemini models answer right now (free tier availability changes).

Usage:
    .\.venv\Scripts\python.exe scripts\check_models.py
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from droidcage.llm import LLM  # noqa: E402

CANDIDATES = ["gemini-flash-latest", "gemini-3.8-flash", "gemini-3.7-flash",
              "gemini-3.5-flash", "gemini-flash-lite-latest"]

for model in CANDIDATES:
    os.environ["LLM_MODEL"] = model
    llm = LLM(max_retries=0, timeout=30)
    t = time.time()
    try:
        reply = llm.chat("Reply with JSON only.", 'Return {"ok": true}', json_mode=True)
        print(f"{model:26} OK    {time.time() - t:4.1f}s  {reply.strip()[:30]}")
    except Exception as e:  # noqa: BLE001 - we want to see every kind of failure
        print(f"{model:26} FAIL  {str(e)[:70]}")
