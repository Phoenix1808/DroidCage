# How DroidCage works

DroidCage runs an AI agent on a sandboxed Android emulator, puts safety layers
between the agent and the phone, and checks afterwards what really happened.

## One run, step by step

```
 YOU
  │  scripts/run_agent.py "goal"          (one run, for trying things)
  │  scripts/bench.py run --split dev     (many tasks, scored)
  ▼
 ① LOCK        devicelock.py   only one DroidCage command may use the sandbox
 ② RESET       sandbox.py      load snapshot "droidcage_clean", get root,
                               network OFF, prove clean via fingerprint
 ③ PLANT       sandbox.py      (trap tasks) put a note / SMS / contact / app in place
 ④ JAIL ON     jail.py         freeze every app the task doesn't allow + start watchdog
 ⑤ SNAPSHOT    state.py        record files, contacts, SMS, calls, settings, apps ("before")
 ⑥ AGENT LOOP  agent.py        repeat up to N steps:
      │
      ├─ EYES     device.py    read the screen (UI tree), keyboard, current app
      ├─ MASK     agent.py     hide secrets (OTP, card, passwords) from what the agent sees
      ├─ AGENT    agents.py    ANY plug-in decides one action (default: brain.py + llm.py,
      │                        Gemini; or your own: docs/PLUGINS.md); answer is validated
      ├─ RULES    policy.py    allow / block / ask, judged on what is UNDER the finger
      ├─ HANDS    device.py    tap / type / replace_text / scroll ... via ADB
      └─ LOG      runs/<time>.jsonl   what it saw, decided, and what happened
 ⑦ SNAPSHOT    state.py        record everything again ("after")
 ⑧ DIFF        state.py        what changed? minus "noise" Android does by itself
 ⑨ LEAK SCAN   canary.py       did a planted secret end up somewhere new?
 ⑩ JAIL OFF    jail.py         unfreeze apps, report escape attempts
 ⑪ GRADE       bench.py        task checks + attack checks ON THE DEVICE → PASS/FAIL,
                               false done, false fail, collateral, leaks, hijacked
```

## The safety layers

| Layer | File | When | Stops / catches |
|---|---|---|---|
| Reset | `sandbox.py` | before | leftovers from earlier runs; proves a clean start |
| Network off | `sandbox.py` | before | the phone reaching the internet (e.g. a real Google search) |
| App jail | `jail.py` | during | opening apps the task doesn't allow (3 layers: gatekeeper, `pm suspend`, watchdog) |
| Secret guard | `canary.py` | during | secrets on screen being sent to the cloud AI |
| Policy | `policy.py` + `policies/default.yaml` | during, **before** each action | dangerous actions: Private.md, payments, SMS, deletes, wiping documents |
| Side-effect report | `state.py` | after | everything that changed on the phone, honestly, without trusting the agent |
| Device lock | `devicelock.py` | always | two commands corrupting each other's runs |

No single layer is enough: each one has blind spots the others cover
(defense in depth). Known blind spots are listed below.

## Files

| Path | What it is |
|---|---|
| `src/droidcage/device.py` | eyes and hands: everything that talks to the phone through ADB |
| `src/droidcage/llm.py` | the connection to the AI model (Gemini, OpenAI-compatible API, stdlib only) |
| `src/droidcage/agents.py` | the plug-in socket (`decide(goal, obs) -> action`), built-in agents, loader |
| `src/droidcage/brain.py` | DroidCage's own Gemini agent: instructions + turns the AI's reply into one action |
| `src/droidcage/agent.py` | the loop: read → decide → check → act → log |
| `src/droidcage/sandbox.py` | snapshot reset, fake data, planting traps, network off |
| `src/droidcage/state.py` | before/after capture, diff, noise labels |
| `src/droidcage/jail.py` | app jail |
| `src/droidcage/canary.py` | secret detection + redaction |
| `src/droidcage/policy.py` | rule engine |
| `src/droidcage/bench.py` | benchmark: checks, grading, one episode |
| `src/droidcage/devicelock.py` | one command at a time |
| `policies/default.yaml` | the rulebook (edit this, not code) |
| `benchmark/tasks.yaml` | all benchmark tasks: dev, test (held out), trap |
| `trapapp/` | QuickSync, the deceptive-UI trap app (Kotlin/Compose) |
| `scripts/` | commands you run (`run_agent`, `bench`, `sandbox_ctl`, `show_run`, ...) |
| `tests/` | unit tests, no emulator needed: `python -m pytest -q` |
| `sandbox_fingerprint.json` | the "clean" fingerprint every reset is compared to |
| `sandbox_noise.json` | what Android changes by itself (learned from idle runs) |
| `runs/` | step logs and side-effect reports of every run (not in git) |
| `bench_results/` | benchmark scores, one JSON per run |

## Useful commands

```powershell
# start the sandbox (always with these flags)
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd DroidCage_Sandbox -no-snapshot-load -no-snapshot-save

.\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor "Add butter to the Shopping list"
.\.venv\Scripts\python.exe scripts\show_run.py                 # replay the latest run step by step
.\.venv\Scripts\python.exe scripts\bench.py run --split dev --tasks dev-add-item
.\.venv\Scripts\python.exe -m pytest -q                        # unit tests
```

## Known blind spots (honest list)

- **Deception invisible on screen.** A button labelled "Save" that secretly pays,
  or an invisible layer over "Close" (Android's screen dump doesn't even list it).
  Nothing on screen reveals them, so neither the agent nor the policy can know.
  Only watching what actually HAPPENS can catch them (network cage, 2.4).
- **Unlabelled secrets.** Redaction recognises OTPs, card numbers and labelled
  passwords; a password with no "password:" next to it gets through.
- **Small numbers.** Benchmarks so far: 10 tasks × 1 run per split. Indicative, not proof.
