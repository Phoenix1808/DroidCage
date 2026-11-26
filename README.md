# DroidCage

A safe sandbox and evaluation harness for AI agents on Android.

AI agents can now operate phones: read the screen, tap, type. DroidCage is the
layer between the agent and the device that keeps it **contained**, **governed**
and **measurable**:

- **Sandbox** – agents run only on emulators restored from clean snapshots.
- **Policy engine** – rules like "never send an SMS" or "block payment screens".
- **Audit log** – every step is recorded and can be replayed.
- **Eval harness** – repeatable tasks with automatic success checks.
- **Red-team suite** – trap apps that test whether agents can be tricked
  (prompt injection, fake payment buttons).

> Status: early development (Milestone 1: first working agent loop).

## Setup

Requirements: Python 3.12, Android SDK (adb + emulator), a free Gemini API key.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then put your API key in .env
```

## Project layout

```
src/droidcage/   Python orchestrator (agent loop, policy engine, evals)
docs/            Design notes and decisions
apks/            Test app APKs (not committed)
runs/            Run logs (not committed)
```

## Safety rules for this project

- Emulators only. Never a personal phone or real accounts.
- Fake data only. Never banking, payment or real messaging apps.
- Test apps come from F-Droid (open source, no accounts needed).
