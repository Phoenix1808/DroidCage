# DroidCage – Project Notes

Decisions made while planning the project (Nov 2026). Read this first when
resuming work.

## Goal

Mix of **research + open source + portfolio**. Combine Android internals (my
strength) with AI agents, and learn ML along the way.

## The idea

A sandbox and safety layer for AI agents that operate Android apps.
Existing frameworks (DroidRun, AppAgent, Mobile-Agent, Google's AndroidWorld)
already let AI control phones. What's missing, and what DroidCage focuses on:

1. Policy enforcement (allow / block / ask for approval per action)
2. Prompt-injection defense (malicious text on screen hijacking the agent)
3. Privacy redaction (mask PII before anything goes to an LLM)
4. A benchmark that measures how easily mobile agents get tricked

## Stages

| # | Stage | Notes |
|---|---|---|
| 1 | Agent bridge | UI tree via ADB → LLM → action (tap/type/swipe) |
| 2 | Sandbox | Emulator snapshots, reset per task, fake data |
| 3 | Policy engine | YAML rules, audit log, replay |
| 4 | Eval harness | Tasks + automatic success checks, success rates |
| 5 | On-device brain (later) | Small model, fine-tuned on recorded runs (Colab/Kaggle GPU) |

## Milestone 1 checklist

- [x] Project folder on D:, git, README
- [x] Python 3.12 venv
- [x] Free Gemini API key in `.env`
- [x] Emulator running, `adb devices` sees it
- [x] One F-Droid app installed (Markor – notes)
- [x] Script that reads the screen (UI tree) and prints it
- [x] Send screen to Gemini, get next action
- [x] Execute the action → first working agent ("create a note titled Hello")
      ✅ 2026-11-27: created Hello.md in 6 steps, verified on device at
      /sdcard/Documents/markor/Hello.md

## Lessons so far

- Agents take goals literally: "create a note called Hello" while inside an
  open note → it typed into that note. Starting state matters → snapshots/reset.
- The agent *claims* success; we must *verify* on the device (file exists, DB row).
  This is the core of the future eval harness.
- Gemini free tier: big flash models often return 503 (busy) or 404 (retired).
  `gemini-flash-lite-latest` is fast and reliable → default. Retries built in.
- Windows Smart App Control blocked a compiled DLL in the `openai` package
  (`jiter`). Fix: `llm.py` uses only Python's built-in `urllib`. Avoid
  dependencies with unsigned native extensions where possible.

## Tech stack

- **Python 3.12** – orchestrator, policy engine, evals (AI ecosystem lives here)
- **Kotlin / Jetpack Compose** – on-device companion (AccessibilityService) and trap apps, later
- **ADB + uiautomator dump** – device control
- **LLM** – Gemini free tier via the `openai` client (OpenAI-compatible endpoint);
  one `LLMProvider` interface so local models (LM Studio) can be swapped in later
- **YAML** – policy rules; **JSONL + SQLite** – logs; **pytest** – tests

## Machine & constraints

- Ryzen AI 7 445, Radeon 840M (integrated GPU), 16 GB RAM
- Decision: **no local models for now** – cloud free tier only, to keep the
  laptop load light. Local models (3–4B via LM Studio) are optional, later.
- Emulator: existing "Medium Phone" AVD (Android 17, Play Store image, 2 GB RAM).
  Later we may add a Google APIs (non-Play-Store) AVD for root access.
- Project lives on **D:** (not OneDrive). Backup via Git/GitHub.

## Safety & privacy rules

- Emulators only, fake accounts and fake data only.
- F-Droid open-source apps only (no ToS issues, no accounts).
- Only fake data goes to cloud LLMs (free tiers may use data for training).
- Never commit `.env` / API keys.
