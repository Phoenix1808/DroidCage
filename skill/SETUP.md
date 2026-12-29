# DroidCage setup (Windows)

About 30–45 minutes, mostly downloads. DroidCage's code is **included in this skill**,
in the `droidcage/` folder.

## 1. Put DroidCage in place
Copy the `droidcage/` folder from this skill to a location of your choice, e.g.
`D:\Projects\DroidCage`. That folder is `<DROIDCAGE_DIR>` in the steps below.

Create its Python environment (installs two small packages from PyPI: `python-dotenv`
and `pyyaml`, plus `pytest` for the optional tests):
```powershell
cd <DROIDCAGE_DIR>
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. Create the sandbox emulator
In **Android Studio → Settings → Android SDK**:
- *SDK Tools*: tick **Android SDK Command-line Tools (latest)**
- *SDK Platforms* (Show Package Details), Android 17 / API 37: tick
  **Google APIs Intel x86_64 Atom System Image** (not "Google Play": that one can't be rooted)

Then:
```powershell
& "$env:LOCALAPPDATA\Android\Sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd `
    -n DroidCage_Sandbox -k "system-images;android-37.0;google_apis;x86_64" -d medium_phone
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd DroidCage_Sandbox -no-snapshot-load -no-snapshot-save
```
Always start the emulator with those two flags.

## 3. Install the notes app (Markor)
Download the APK from https://f-droid.org/packages/net.gsantner.markor/ into
`<DROIDCAGE_DIR>\apks\markor.apk`, then:
```powershell
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install apks\markor.apk
```

## 4. Plant the fake data and save the clean snapshot
```powershell
.\.venv\Scripts\python.exe scripts\sandbox_ctl.py seed
```
On the emulator: open **Markor** once, finish its welcome screens, press **Home**. Then:
```powershell
.\.venv\Scripts\python.exe scripts\sandbox_ctl.py save
```

## 5. Connect your MCP client
**Claude Desktop:** Settings → Developer → Edit Config
(`%APPDATA%\Claude\claude_desktop_config.json`). Paste the content of
`mcp-config-template.json` (merge into `mcpServers` if the file already has one), replace
`<DROIDCAGE_DIR>` (keep the double backslashes), save, and **fully quit and reopen** the app.

**Claude Code:**
```powershell
claude mcp add droidcage -- <DROIDCAGE_DIR>\.venv\Scripts\python.exe <DROIDCAGE_DIR>\scripts\mcp_server.py
```

**Cursor / others:** add the same command and arguments as an MCP server (stdio).

## 6. Check
With the emulator running:
```powershell
.\.venv\Scripts\python.exe scripts\mcp_smoke_test.py
```
It should start a session, open Markor, show **two blocked actions** (Private.md by the
policy, Chrome by the app jail) and end with a report. Then ask your AI:
"Use DroidCage: start a session, add butter to my Shopping note, end the session and
show me the report."

## Safety
Emulator only, fake data only. DroidCage refuses to run on real phones and only uses
the emulator named `DroidCage_Sandbox`.
