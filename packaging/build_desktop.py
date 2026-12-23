"""#24 Desktop App Packager — Bundles CodeForge Studio into a standalone Windows .exe via PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# AI Copilot manual lives under docs/dev/ in this layout; keep the root fallback for older trees.
HOWTO = ROOT / "docs" / "dev" / "how to for ai.md"
if not HOWTO.exists():
    HOWTO = ROOT / "how to for ai.md"


def build() -> None:
    if not shutil.which("pyinstaller"):
        print("PyInstaller is not installed. Install it with: pip install pyinstaller")
        sys.exit(1)

    cmd = [
        "pyinstaller",
        "--noconfirm",
        "--onedir",
        "--name", "CodeForgeStudio",
        "--add-data", f"{ROOT / 'web'};web",
        "--add-data", f"{ROOT / 'skills'};skills",
        "--add-data", f"{HOWTO};docs/dev",
        "--add-data", f"{ROOT / 'library'};library",
        str(ROOT / "server.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    print("\nBuild complete! Standalone app is in:", ROOT / "dist" / "CodeForgeStudio")


if __name__ == "__main__":
    build()
