r"""Build the Agensi skill package: dist\droidcage-skill.zip

Marketplaces require a skill to CONTAIN the code it runs (no git clone), so the zip is:
    SKILL.md, SETUP.md, mcp-config-template.json   (from skill/)
    droidcage/                                       (DroidCage's code, only git-tracked files)

Excluded on purpose: secrets (.env), the venv, logs/results, APKs, the Android Studio
project of the trap app, tests. The script refuses to build if anything secret-looking
slipped in.

Usage:
    .\.venv\Scripts\python.exe scripts\build_skill.py
"""

import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "droidcage-skill.zip"

INCLUDE_PREFIXES = ("src/", "scripts/", "policies/", "benchmark/", "examples/", "docs/",
                    "trapapp/MainActivity.kt", "trapapp/README.md")
INCLUDE_FILES = {"requirements.txt", ".env.example", "LICENSE", "README.md",
                 "sandbox_fingerprint.json", "sandbox_noise.json"}
EXCLUDE = (re.compile(r"(^|/)\.env$"), re.compile(r"\.(apk|keystore|jks|pem)$"),
           re.compile(r"^docs/PROJECT_NOTES\.md$"))
SECRET = re.compile(rb"AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}")


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.splitlines()
    keep = [f for f in out
            if (f in INCLUDE_FILES or f.startswith(INCLUDE_PREFIXES))
            and not any(p.search(f) for p in EXCLUDE)]
    return sorted(keep)


def main() -> None:
    files = tracked_files()
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("SKILL.md", "SETUP.md", "mcp-config-template.json"):
            z.write(ROOT / "skill" / name, name)
        for f in files:
            data = (ROOT / f).read_bytes()
            if SECRET.search(data):
                raise SystemExit(f"refusing to build: {f} looks like it contains a secret")
            z.writestr(f"droidcage/{f}", data)
    size = OUT.stat().st_size / 1e6
    print(f"built {OUT.relative_to(ROOT)}: {len(files) + 3} files, {size:.2f} MB")


if __name__ == "__main__":
    main()
