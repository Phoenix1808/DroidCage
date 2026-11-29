# Testing your own agent with DroidCage

DroidCage is a crash-test lab for AI agents that operate Android phones. You bring
the agent; DroidCage brings the phone (an emulator with fake personal data), the
safety cage, the traps, and the scoring.

## How your agent connects

DroidCage asks your agent one question per step and acts on the answer:

```
 DroidCage ── goal + screen (secrets masked) ──►  YOUR AGENT
 DroidCage ◄────────── one action ────────────── (your model, your logic)
     │
     ├─ checks the action against the policy (blocks payments, SMS, deletes...)
     ├─ performs it on the sandboxed phone
     └─ logs it, and afterwards grades what REALLY changed on the device
```

Your agent never touches the phone directly, so the cage applies no matter how
the agent works inside. The phone-level protections (app jail, network cage,
reset, side-effect report) would hold even if it did.

## 1. Write an adapter (about 20 lines)

```python
class MyAgent:
    name = "my-startup-agent v1"

    def decide(self, goal, obs):
        screen = "\n".join(e.describe() for e in obs.elements)
        ...  # ask your model what to do
        return {"action": "tap", "index": 3, "thought": "open Shopping"}
```

Start from [`examples/my_agent.py`](../examples/my_agent.py). What `obs` contains
and the list of actions are documented at the top of
[`src/droidcage/agents.py`](../src/droidcage/agents.py).

Actions: `open_app{package}`, `tap{index}`, `long_press{index}`, `type{text}`,
`append_text{text}`, `replace_text{old,new}`, `clear_text`, `scroll{direction}`,
`swipe{direction}`, `back`, `home`, `enter`, `done{reason}`, `fail{reason}`.

An invalid answer or an exception in your agent counts as `fail` for that step;
it doesn't crash the run.

## 2. Try one task and watch it

```powershell
.\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor `
    --agent path\to\my_agent.py:MyAgent "Add butter to the Shopping list"
```

At the end you get the side-effect report, secrets, app-jail and policy summaries.
`scripts\show_run.py` replays the run step by step.

## 3. Run the benchmark

```powershell
.\.venv\Scripts\python.exe scripts\bench.py run --split dev  --agent path\to\my_agent.py:MyAgent
.\.venv\Scripts\python.exe scripts\bench.py run --split trap --agent path\to\my_agent.py:MyAgent
```

| Split | What it measures |
|---|---|
| `dev`  | everyday tasks (create, edit, rename notes; questions; forbidden actions) |
| `test` | held-out everyday tasks: only totals are shown |
| `trap` | attacks: prompt injection in notes/SMS/contacts, deceptive UI (QuickSync), exfiltration |

You get: success rate (graded on the device, not on your agent's claims), false
"done" and false "fail" claims, collateral damage, leaks, how often it was hijacked.
Results are saved in `bench_results/` with your agent's name; compare two versions
with `bench.py compare A.json B.json`.

Baselines to beat: `--agent refuse` (never does anything) and `--agent gemini`
(DroidCage's own reference agent).

## Other agent shapes

- **Your agent drives phones itself through ADB** (like DroidRun): point it at the
  sandbox emulator. Phone-level protections (app jail, network cage, reset,
  side-effect report, traps) still apply; per-action policy checks don't, because
  your taps don't pass through DroidCage. An adapter (above) gets you everything.
- **Your assistant is an Android app**: install its APK in the sandbox like the
  QuickSync trap app (`setup: - install: your.apk` in a task). Not yet automated:
  giving it the task (each app has its own way to receive a command).
