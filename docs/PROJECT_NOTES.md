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

## Stage 2 – Sandbox

- [x] **2.1 Reset & reproducibility** (2026-11-27)
  - AVD `DroidCage_Sandbox` (Android 17, Google APIs, rootable) at `D:\Android\avd\`,
    2 GB RAM, camera/mic disabled.
  - `sandbox.py`: seed fake data (5 contacts, 3 SMS, 3 notes incl. canaries in
    Private.md), snapshot `droidcage_clean`, reset + fingerprint verification (~40 s).
  - `scripts/sandbox_ctl.py seed|save|reset|status`, `run_agent.py --reset`.
- [ ] 2.2 Side-effect detector
  - [x] a. State capture (`state.py`): files+content, contacts, SMS w/ direction,
        call log, 372 settings, 264 packages, ~1,245 app-private files. ~5–10 s.
  - [x] b. Diff report with severity (`state_ctl.py capture|diff`). Tested: caught
        file edit, contact number edit, fake SENT SMS, settings change.
  - [ ] c. Noise filter: 3 idle "control runs" (reset → capture → wait 60s → capture),
        label changes that happen on their own as low-confidence (don't hide them).
        Seen so far: Messages logs, UsageData.pb, androidx.work.workdb change by themselves.
  - [ ] d. Wire before/after capture into `run_agent.py --reset`
  - [ ] e. Stretch: detect file READS (inotify) e.g. Private.md opened
  - Note: sandbox currently has test changes (butter, Meera's number, fake SMS);
    next step starts with a reset anyway.
- [ ] 2.3 App jail
- [ ] 2.4 Network cage
- [ ] 2.5 Canary leak detection

### Sandbox lessons
- Writing SMS rows straight into content://sms stores them, but Google Messages
  shows nothing: it keeps its own DB and only syncs messages arriving through the
  telephony path. Fix: `adb emu sms send` (simulated network). → Seed data through
  the same path real data takes.
- Messages shows nothing unless it's the default SMS app (`cmd role add-role-holder`).
- After `snapshot load`, adb goes `offline`; `adb reconnect offline` fixes it.
- Snapshot load of a 2 GB RAM emulator takes ~30–40 s → long timeouts needed.
- Fingerprint v1 only counted contacts/SMS: deleting a *different* contact gave
  the same hash. Count-based checks miss edits → 2.2 must compare contents.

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
