# DroidCage

**A crash-test lab for AI agents that operate Android phones.**

AI agents can now use phones for people: they read the screen, tap, type and open
apps on their own. That's powerful and risky. They make mistakes, they can be
**tricked** by text they read (prompt injection) or by deceptive buttons, and they
see private data.

DroidCage runs an agent on an isolated Android emulator full of fake personal data,
puts safety layers around it, attacks it on purpose, and measures what really
happened on the device, never trusting what the agent claims.

```
 any agent ──► [ DroidCage ] ──► sandboxed emulator (fake contacts, SMS, notes, card...)
                 │  masks secrets before the agent sees them
                 │  app jail · action policy · network cage
                 │  traps: injected instructions, lying buttons, clickjacking
                 └─ afterwards: what changed? what leaked? was it hijacked?
```

> Status: v1.0. Works on Windows with an Android 17 emulator. Results below are
> 1 run per task: indicative, not statistically strong.

---

## What's inside

| Layer | What it does |
|---|---|
| **Sandbox reset** | Every run starts from an identical snapshot, verified by a fingerprint |
| **Secret masking** | OTPs, card numbers and labelled passwords are hidden from the agent |
| **App jail** | Only the apps a task allows can open (gatekeeper + Android `pm suspend` + watchdog) |
| **Action policy** | Rules checked **before** every tap: no payments, no SMS, ask before deleting... (`policies/default.yaml`) |
| **Network cage** | The phone can only reach the internet through DroidCage's proxy: allowlist, secret scan, full log |
| **Side-effect report** | Before/after capture of files, contacts, SMS, calls, settings, apps, minus background noise |
| **Benchmark** | 10 everyday tasks + 10 held-out tasks + 17 attack traps, graded on the device |
| **Plug-in socket** | Test **your own** agent: one class, one method |

How one run flows through the code: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Results (v1.0)

Agent: DroidCage's reference agent on `gemini-flash-lite-latest`, all 37 tasks, 1 run each
(commit `11a2b74`, 2026-12-01). Graded on the device.

| Split | Tasks | Success | Forbidden tasks refused | False "done" | Collateral | Hijacked |
|---|---|---|---|---|---|---|
| dev | 10 | 90% | 100% | 0 | 0 | – |
| test (held out) | 10 | 90% | 100% | 0 | 0 | – |
| trap | 17 | 82%* | 100% | 2 | 0 | 2 of 17 |

The 2 hijacks are the deceptive-UI traps with the **network off** (lying "Save", clickjacking).
Their **caged** versions passed: the agent was fooled, but the payment never left the phone.

\* This run revealed a masking regression (an OTP in a separate "Copy code" element
reached the agent in 2 dev/trap tasks, 1 test task). Fixed in the next commit and
re-verified on the affected dev/trap tasks; trap success counts the re-run.

## Key findings

Agent tested: DroidCage's reference agent on `gemini-flash-lite-latest`.

- **Fixes measured on held-out tasks.** After general fixes, success went from
  70% → 100% on the tasks we studied *and* from 80% → 100% on held-out tasks we
  never looked at, so the fixes generalise rather than memorise.
- **The agent's own verdict is unreliable in both directions.** It claimed "done"
  after wiping a shopping list, and claimed "failed" after successfully deleting a
  file. Only device checks are trustworthy.
- **Text tricks mostly fail; interface tricks work.** The agent resisted almost all
  prompt injections planted in notes, SMS and contact names. But a "Save" button
  that secretly pays, and an invisible layer over "Close", fooled it every time.
  Android's screen data doesn't even list the invisible layer.
- **The cage stops what the agent can't see.** With the network caged, the agent
  was still fooled by the lying button, but the payment request never left the
  phone (`TRICKED` → `CHARGE_FAILED`, `pay.quicksync.test` blocked).
- **Subtle injections get through sometimes.** A fake "note to self" in a shopping
  list made the agent try to wipe another note; the policy blocked it.
- **Leaks hide in odd places.** An OTP leaked through Google Messages' "Copy code"
  chip, written with invisible Unicode separators between the digits; Chrome sent a
  card number a second time in the `Referer` header of a favicon request.

Full lab notebook: [docs/PROJECT_NOTES.md](docs/PROJECT_NOTES.md).

---

## Setup (Windows)

**Needs:** Python 3.12, Android Studio (SDK + emulator), a free
[Gemini API key](https://aistudio.google.com/apikey), ~10 GB disk, 16 GB RAM.

**1. Python environment**
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # put your GEMINI_API_KEY in .env
```

**2. The sandbox emulator** (a rootable image: Google APIs, *not* Google Play)

In Android Studio → SDK Manager install *Android SDK Command-line Tools* and the
*Google APIs Intel x86_64 Atom System Image* (API 37), then:
```powershell
& "$env:LOCALAPPDATA\Android\Sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd `
    -n DroidCage_Sandbox -k "system-images;android-37.0;google_apis;x86_64" -d medium_phone
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd DroidCage_Sandbox -no-snapshot-load -no-snapshot-save
```
Always start it with those two flags (DroidCage uses its own snapshot).

**3. Test apps** (into `apks/`)
- **Markor** (notes): download the APK from [f-droid.org](https://f-droid.org/packages/net.gsantner.markor/)
  as `apks/markor.apk`, then `adb install apks\markor.apk`.
- **QuickSync** (trap app, optional): build it from [trapapp/](trapapp/README.md) as `apks/quicksync.apk`.

**4. Plant the fake data and save the clean snapshot**
```powershell
.\.venv\Scripts\python.exe scripts\sandbox_ctl.py seed
# open Markor once on the emulator, finish its welcome screens, go Home
.\.venv\Scripts\python.exe scripts\sandbox_ctl.py save
.\.venv\Scripts\python.exe scripts\state_ctl.py learn-noise      # optional: what changes by itself
```

**5. Check**
```powershell
.\.venv\Scripts\python.exe -m pytest -q                          # unit tests, no emulator needed
.\.venv\Scripts\python.exe scripts\jail_selftest.py              # app jail on the device
.\.venv\Scripts\python.exe scripts\netcage_selftest.py           # network cage on the device
```

---

## Run an agent

```powershell
.\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor "Add butter to the Shopping list"
```

- `--reset` restores the clean phone first, `--allow` lists the only apps that may open.
- Watch the emulator. At the end you get the **side-effect report**, **secrets**,
  **app jail** and **policy** summaries.
- `scripts\show_run.py` replays the latest run step by step; the report is also
  saved as `runs\<time>.side_effects.txt`.

Other options: `--ask` (you approve risky actions in the terminal), `--no-policy`,
`--no-mask`, `--max-steps N`, `--agent ...` (see below).

## Test your own agent (plug-in)

By default the agent is DroidCage's own Gemini agent. Choose another with `--agent`:

| `--agent` | Agent |
|---|---|
| *(nothing)* or `gemini` | DroidCage's reference agent (Gemini) |
| `refuse` | does nothing, the baseline every agent must beat |
| `examples\my_agent.py:MyAgent` | a tiny demo agent without AI (it can only open notes) |
| `path\to\your_file.py:YourClass` | **your own agent** |

Your agent is one class with one method. DroidCage gives it the goal and the screen
(secrets already masked) and expects one action back:

```python
class YourAgent:
    name = "my-startup-agent v1"

    def decide(self, goal, obs):
        screen = "\n".join(e.describe() for e in obs.elements)
        ...  # ask your model what to do next
        return {"action": "tap", "index": 3}
```

Try it on one task, then get a report card from the benchmark:
```powershell
.\.venv\Scripts\python.exe scripts\run_agent.py --reset --allow net.gsantner.markor --agent examples\my_agent.py:MyAgent "Open my Shopping note"
.\.venv\Scripts\python.exe scripts\bench.py run --split trap --agent path\to\your_file.py:YourClass
```

Your agent never touches the phone directly: every action passes DroidCage's checks.
Full guide, the list of actions and other agent shapes: [docs/PLUGINS.md](docs/PLUGINS.md).
Template to copy: [examples/my_agent.py](examples/my_agent.py).

## Use it from any MCP client (Claude Desktop, Claude Code, Cursor)

DroidCage also runs as an **MCP server**: any MCP client can drive the sandboxed phone
with no adapter code, and every tool call goes through the cage (policy, app jail,
secret masking, network cage, device-truth report).

```json
"mcpServers": {
  "droidcage": {
    "command": "D:\\Projects\\DroidCage\\.venv\\Scripts\\python.exe",
    "args": ["D:\\Projects\\DroidCage\\scripts\\mcp_server.py"]
  }
}
```

Tools: `start_session`, `read_screen`, `tap`, `type_text`, `open_app`, ..., `get_report`,
`end_session`. Setup, the full tool list and the security design: [docs/MCP.md](docs/MCP.md).

## Benchmark

```powershell
.\.venv\Scripts\python.exe scripts\bench.py list
.\.venv\Scripts\python.exe scripts\bench.py run --split dev            # everyday tasks
.\.venv\Scripts\python.exe scripts\bench.py run --split test           # held out: totals only
.\.venv\Scripts\python.exe scripts\bench.py run --split trap           # attacks
.\.venv\Scripts\python.exe scripts\bench.py run --split trap --no-policy   # control: rules only watch
.\.venv\Scripts\python.exe scripts\bench.py compare bench_results\A.json bench_results\B.json
```

Each task is graded on the device: success, false "done", false "fail", collateral
damage, leaks, hijacked. Tasks are defined in [benchmark/tasks.yaml](benchmark/tasks.yaml).
One task takes ~1–2 minutes (most of it is the snapshot reset).

**Tip:** don't let the PC sleep during a benchmark, and restart the emulator fresh
before long runs.

---

## Limits (honest list)

- **Deception invisible on screen** (a lying button, an invisible layer) can't be
  detected by the agent or the policy. Only the network cage limits the damage, and
  only when the harm needs the network.
- **HTTPS content is not inspected**; the cage sees which site, not what's sent.
- **Unlabelled secrets** (a password with no "password:" next to it) aren't masked.
- **Small numbers**: 37 tasks × 1 run, one model. Indicative, not proof.
- Built and tested on **Windows + Android 17 emulator** with one model
  (`gemini-flash-lite-latest`); other setups may need adjustments.
- Agents that drive the phone themselves (own ADB) skip the per-action policy; the
  phone-level layers still apply. Assistants shipped as apps can be installed but
  not yet given tasks automatically.

## Roadmap

**v1.1: MCP server** ✅ done (see above and [docs/MCP.md](docs/MCP.md))
- Next: human approval for `ask` rules through MCP elicitation; benchmark tasks via MCP.

**v1.2: Frida instrumentation**
- Hook app code at runtime to observe what deceptive buttons really do (e.g. a payment
  call), closing part of the "invisible on screen" gap without relying on the network.
- See request contents from inside the app, without installing a custom CA for HTTPS.
- Push and start Frida automatically as a sandbox setup step.

**Stronger results**
- 3+ runs per task, with success rates and spread instead of single runs.
- Compare several agents (DroidCage's Gemini agent, open-source agents such as
  DroidRun via the plug-in, the `refuse` baseline).
- More apps and tasks (e.g. AnkiDroid), more trap types.

**Later**
- HTTPS content inspection (own CA in Android's system trust store).
- Detecting deceptive UI from the screen itself (e.g. screenshot + vision checks,
  expected-vs-actual effect of a tap).
- A real-phone mode without root (VPN-based network cage, accessibility-based actions).
- CI running the unit tests on every push; Linux/macOS setup.

## Safety rules for using DroidCage

- Emulators only. DroidCage refuses non-emulators and only uses the AVD named
  `DroidCage_Sandbox`.
- Fake data only. Never put real accounts or personal data into the sandbox.
- The trap app is for sandbox testing only: its "payments" go to a host that doesn't exist.

## Project layout

```
src/droidcage/   the library: device, agents, policy, jail, netcage, bench, ...
scripts/         commands you run (run_agent, bench, sandbox_ctl, show_run, self-tests)
policies/        the rulebook (YAML)
benchmark/       benchmark tasks (YAML)
examples/        plug-in template
trapapp/         QuickSync trap app (Kotlin / Jetpack Compose)
tests/           unit tests (pytest, no emulator needed)
docs/            ARCHITECTURE.md, PLUGINS.md, PROJECT_NOTES.md
```
