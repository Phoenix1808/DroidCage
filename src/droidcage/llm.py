"""Send messages to an AI model, get text back.

Uses the OpenAI-compatible chat API, which Gemini, Groq, OpenRouter, LM Studio
and Ollama all support. Switching models = changing settings in .env, not code.

Implemented with Python's built-in urllib (no third-party HTTP/SDK libraries),
so nothing gets blocked by Windows Smart App Control.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

RETRYABLE = {429, 500, 502, 503, 504}  # "slow down" / "server busy"


class LLM:
    def __init__(self, max_retries: int = 3, timeout: int = 60) -> None:
        load_dotenv()
        self.api_key = os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY missing. Put it in the .env file.")
        self.model = os.environ.get("LLM_MODEL", "gemini-flash-lite-latest")
        self.base_url = os.environ.get("LLM_BASE_URL", GEMINI_BASE_URL).rstrip("/") + "/"
        self.max_retries = max_retries
        self.timeout = timeout

    def chat(self, system: str, user: str, json_mode: bool = False) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,  # be as consistent as possible
        }
        if json_mode:
            # Ask the API to guarantee syntactically valid JSON output.
            payload["response_format"] = {"type": "json_object"}
        body = json.dumps(payload).encode("utf-8")

        for attempt in range(self.max_retries + 1):
            request = urllib.request.Request(
                self.base_url + "chat/completions",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"].get("content") or ""
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="replace")[:300]
                if e.code in RETRYABLE and attempt < self.max_retries:
                    wait = 2 ** (attempt + 1)  # 2s, 4s, 8s
                    print(f"   (model busy: HTTP {e.code}, retrying in {wait}s)")
                    time.sleep(wait)
                    continue
                raise RuntimeError(f"LLM request failed: HTTP {e.code}: {detail}") from None
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < self.max_retries:
                    print(f"   (network problem: {e}, retrying)")
                    time.sleep(2)
                    continue
                raise RuntimeError(f"LLM request failed: {e}") from None
        raise RuntimeError("LLM request failed after retries")
