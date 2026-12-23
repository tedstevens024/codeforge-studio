"""Build the CodeForge Studio distributable: a folder you extract anywhere and double-click.

    python packaging/build_studio_release.py [version]

What ends up in dist/CodeForgeStudio-<version>-win-x64.zip:

    CodeForgeStudio.exe            the launcher (rust/app studio_launcher): free port, sets
                                   CODEFORGE_BASE_DIR to this folder, starts the server, opens browser
    CodeForgeStudio-Server.exe     the Rust front door (rust/app run_original): serves the 70 native
                                   Rust routes, proxies the rest to the backend
    web/  skills/  docs/dev/       what the front door and the backend serve/read (one BASE_DIR)
    engine/                       codeforge_engine.exe + assets (native 3D export/launch/playtest)
    server/                       PyInstaller onedir bundle of server.py (Python runtime embedded -
                                   the target machine needs NO Python, NO pip, NO Rust)
    output/  levels/              fresh empty data folders (never user data)
    README.txt  LICENSE  TUTORIAL_GUIDE.md

Requirements on the BUILD machine only: cargo/rustc, python + pip install pyinstaller, and a built
engine binary (engine/target/release/codeforge_engine.exe - build it with cargo build --release in
engine/, or download one from the repo's GitHub Releases).

User data is never bundled: output/, levels/, workspaces/, ai_settings.json, asset_library.db,
skills/ai_failures.jsonl and __pycache__ are excluded by construction (fresh staging copies).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
APP_NAME = "CodeForgeStudio"


def run(cmd: list[str], **kw) -> None:
    print("+", " ".join(str(c) for c in cmd))
    subprocess.check_call([str(c) for c in cmd], **kw)


def step_build_rust() -> tuple[Path, Path]:
    run(["cargo", "build", "--release", "--manifest-path", ROOT / "rust" / "app" / "Cargo.toml"],
        cwd=ROOT, env={**os.environ, "CARGO_HTTP_CHECK_REVOKE": "false"})
    front = ROOT / "rust" / "app" / "target" / "release" / "run_original.exe"
    launcher = ROOT / "rust" / "app" / "target" / "release" / "studio_launcher.exe"
    for p in (front, launcher):
        if not p.is_file():
            sys.exit(f"missing build output: {p}")
    return front, launcher


def step_build_backend() -> Path:
    """PyInstaller onedir bundle of server.py (Python runtime embedded, no system Python needed).

    One BASE_DIR for the whole install: the launcher points CODEFORGE_BASE_DIR at the install
    folder, and every generators module honours it, so the frozen backend and the Rust front
    door share web/, skills/, engine/ and the data folders at the install root. The only data
    that must ride INSIDE the bundle is the generated Luau template (looked up next to the
    frozen level_to_bevy module via __file__).
    """
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit("PyInstaller is not installed. Run:  python -m pip install pyinstaller")

    # Heavy packages that exist on some build machines but are NOT in requirements.txt and are
    # never imported by the studio code: without these excludes PyInstaller drags in ~2.5 GB of
    # CUDA torch DLLs (+ cv2/pygame/matplotlib) from the build machine's site-packages.
    # (tkinter stays: server.py's /api/browse-folder export dialog uses it.)
    excludes = ["torch", "torchvision", "torchaudio", "cv2", "pygame", "pygame_gui", "matplotlib",
                "PyQt5", "PyQt6", "PySide2", "PySide6"]
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--name", "CodeForgeServer",
           "--distpath", BUILD / "server-dist", "--workpath", BUILD / "server-work",
           "--specpath", BUILD]
    for mod in excludes:
        cmd += ["--exclude-module", mod]
    templates = ROOT / "generators" / "templates"
    if not templates.is_dir():
        sys.exit(f"missing Luau templates folder: {templates}")
    cmd += ["--add-data", f"{templates};generators/templates", str(ROOT / "server.py")]
    run(cmd, cwd=ROOT)
    exe = BUILD / "server-dist" / "CodeForgeServer" / "CodeForgeServer.exe"
    if not exe.is_file():
        sys.exit(f"PyInstaller did not produce {exe}")
    return exe


def step_engine() -> tuple[Path, Path]:
    exe = ROOT / "engine" / "target" / "release" / "codeforge_engine.exe"
    if not exe.is_file():
        sys.exit("engine binary missing: build it with `cargo build --release` in engine/ "
                 "(or download codeforge-engine-windows-x86_64.zip from GitHub Releases and put "
                 "codeforge_engine.exe in engine/).")
    assets = ROOT / "engine" / "assets"
    if not assets.is_dir():
        sys.exit(f"engine assets folder missing: {assets}")
    return exe, assets


def step_assemble(front: Path, launcher: Path, server_exe: Path,
                  engine_exe: Path, engine_assets: Path, version: str) -> Path:
    out = DIST / APP_NAME
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    shutil.copy2(launcher, out / f"{APP_NAME}.exe")
    shutil.copy2(front, out / f"{APP_NAME}-Server.exe")

    # Single install-root BASE_DIR (the launcher sets CODEFORGE_BASE_DIR to this folder): the
    # Rust front door serves /, /levels, /engine-editor and /static/* from web/ here, and the
    # frozen backend + engine-bridge resolve skills/, engine/ and the data folders here too.
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "web", out / "web", ignore=ignore)
    shutil.copytree(ROOT / "skills", out / "skills",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "ai_failures.jsonl"))
    howto = ROOT / "docs" / "dev" / "how to for ai.md"
    if not howto.exists():
        howto = ROOT / "how to for ai.md"
    (out / "docs" / "dev").mkdir(parents=True, exist_ok=True)
    shutil.copy2(howto, out / "docs" / "dev" / howto.name)

    server_src = server_exe.parent                      # the whole onedir (exe + _internal)
    shutil.copytree(server_src, out / "server")

    # engine_bridge (Rust + Python) looks for <BASE_DIR>/engine/codeforge_engine.exe.
    (out / "engine" / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(engine_exe, out / "engine" / "codeforge_engine.exe")
    shutil.copytree(engine_assets, out / "engine" / "assets", dirs_exist_ok=True)

    for d in ("output", "levels"):
        (out / d).mkdir(exist_ok=True)
        (out / d / ".keep").write_text("", encoding="utf-8")

    shutil.copy2(ROOT / "LICENSE", out / "LICENSE")
    if (ROOT / "TUTORIAL_GUIDE.md").is_file():
        shutil.copy2(ROOT / "TUTORIAL_GUIDE.md", out / "TUTORIAL_GUIDE.md")
    (out / "README.txt").write_text(README_TEXT.format(version=version), encoding="utf-8")

    meta = {"name": APP_NAME, "version": version,
            "components": {"launcher": f"{APP_NAME}.exe", "server": f"{APP_NAME}-Server.exe",
                           "backend": "server/CodeForgeServer.exe",
                           "engine": "server/_internal/engine/codeforge_engine.exe"}}
    (out / "build-info.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out


README_TEXT = """============================================================
  CodeForge Studio {version} - Windows
============================================================

GETTING STARTED
  1. Extract this folder ANYWHERE your user account can write to
     (e.g. C:\\Users\\you\\CodeForgeStudio - not inside Program Files).
  2. Double-click  CodeForgeStudio.exe
     A console window opens (that is the server), your browser opens
     http://127.0.0.1:8787/ and the studio is ready.
  3. To stop: close the console window (or press Ctrl+C in it).

NOTHING ELSE TO INSTALL
  No Python, no pip, no Rust, no cargo: the Rust server, the Python
  backend runtime and the native Bevy game engine are all bundled.

WHERE YOUR FILES GO (inside this folder)
  output\\    generated assets (images, models, audio, recipes)
  levels\\    Map Maker levels
  ai_settings.json   your local AI settings
  TUTORIAL_GUIDE.md  full guide; also press "?" in the studio

OPTIONAL: LOCAL AI
  The studio works without any AI setup. For the AI copilot/generator
  install Ollama (or point the AI settings at any OpenAI-compatible
  server) - see the AI panel (gear icon) in the studio.

TIPS
  - If port 8787 is busy the launcher automatically uses the next free
    port and opens the browser with it.
  - The whole folder is portable: copy it to another PC and it just runs.
  - Deleting output\\ and levels\\ resets the studio to a fresh install.

============================================================
"""


def step_zip(out: Path, version: str) -> Path:
    zip_path = DIST / f"{APP_NAME}-{version}-win-x64.zip"
    if zip_path.exists():
        zip_path.unlink()
    print(f"zipping {zip_path.name} (this takes a moment - the engine is ~100 MB)...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(DIST))
    return zip_path


def main() -> None:
    version = sys.argv[1] if len(sys.argv) > 1 else "1.0.0"
    print(f"== Building {APP_NAME} {version} (win-x64) ==")
    front, launcher = step_build_rust()
    server_exe = step_build_backend()
    engine_exe, engine_assets = step_engine()
    out = step_assemble(front, launcher, server_exe, engine_exe, engine_assets, version)
    zip_path = step_zip(out, version)
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print()
    print("== DONE ==")
    print(f"  folder: {out}")
    print(f"  zip:    {zip_path}  ({size_mb:.1f} MB)")
    print("  test:   extract the zip somewhere writable and run CodeForgeStudio.exe")


if __name__ == "__main__":
    main()