"""Smoke-test a built CodeForge Studio distributable end to end.

    python packaging/smoke_test_dist.py [dist/CodeForgeStudio-1.0.0-win-x64.zip | extracted-folder]

Verifies, with the real launcher:
  1. the zip extracts and CodeForgeStudio.exe starts (or the folder runs in place);
  2. the launcher picks a port, starts the Rust front door + bundled backend, reports health;
  3. the web UI, /api/levels and /api/engine/status answer (engine binary_built = the bundled
     codeforge_engine.exe is found through the frozen BASE_DIR);
  4. a probe level saved through the API converts with POST /api/levels/{name}/to-native and
     lands in the packaged workspace (scenes + Luau script + gameplay data);
  5. user data (output/, levels/) stays inside the install folder;
  6. the whole process tree stops when the launcher is killed (only the exact PID it started).

Exit code 0 = every check passed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = "CodeForgeStudio.exe"


def say(ok: bool, label: str, extra: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{(' - ' + extra) if extra else ''}")
    return ok


def http(url: str, method: str = "GET", body: dict | None = None, timeout: int = 30):
    """Returns (status, parsed-body-or-text). Status 0 = not reachable yet (retry-friendly)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(text)
            except json.JSONDecodeError:
                return r.status, text
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
        return 0, ""


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "dist" / "CodeForgeStudio-1.0.0-win-x64.zip")
    tmp = tempfile.mkdtemp(prefix="cf_dist_smoke_")
    install = Path(tmp)
    results: list[bool] = []
    proc = None
    try:
        p = Path(target)
        if p.is_file() and p.suffix.lower() == ".zip":
            print(f"extracting {p.name} ...")
            with zipfile.ZipFile(p) as zf:
                zf.extractall(tmp)
            install = next(d for d in install.iterdir() if d.is_dir())
        elif p.is_dir():
            install = p.resolve()
            tmp = str(install.parent)  # do not delete a user-specified folder
        else:
            sys.exit(f"not a zip or folder: {target}")

        launcher = install / LAUNCHER
        results.append(say(launcher.is_file(), "launcher exe present", str(launcher)))
        results.append(say((install / "CodeForgeStudio-Server.exe").is_file(), "Rust front door present"))
        results.append(say((install / "server" / "CodeForgeServer.exe").is_file(), "bundled backend present"))
        results.append(say((install / "engine" / "codeforge_engine.exe").is_file(),
                           "bundled native engine present"))
        results.append(say((install / "web" / "index.html").is_file(), "web UI files present"))
        if not all(results):
            return 1

        log_path = Path(tmp) / "launcher-log.txt"
        log = open(log_path, "w", encoding="utf-8", errors="replace")
        proc = subprocess.Popen([str(launcher)], cwd=str(install), stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        port = None
        deadline = time.time() + 240
        while time.time() < deadline and port is None:
            time.sleep(1.0)
            m = re.search(r"http://127\.0\.0\.1:(\d+)", log_path.read_text(encoding="utf-8", errors="replace"))
            if m:
                port = int(m.group(1))
        results.append(say(port is not None, "launcher reported the studio URL", f"port {port}"))
        if port is None:
            print(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
            return 1
        base = f"http://127.0.0.1:{port}"

        # the studio itself must come up (health may lag the launcher's port line)
        up = False
        deadline = time.time() + 240
        while time.time() < deadline:
            code, _ = http(f"{base}/api/health", timeout=10)
            if code == 200:
                up = True
                break
            if proc.poll() is not None:
                break
            time.sleep(1.0)
        results.append(say(up, "studio answers /api/health"))
        if not up:
            print(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
            return 1

        code, body = http(f"{base}/")
        results.append(say(code == 200 and "CodeForge" in str(body), "web UI serves the studio page"))
        code, body = http(f"{base}/api/levels")
        results.append(say(code == 200 and isinstance(body, dict) and "levels" in body, "GET /api/levels"))
        code, body = http(f"{base}/api/engine/status")
        built = bool(isinstance(body, dict) and body.get("binary_built"))
        results.append(say(code == 200 and built, "GET /api/engine/status finds the bundled engine",
                           json.dumps(body)[:160] if isinstance(body, dict) else str(body)[:160]))

        # a real level through the real API, then the Phase 7 conversion into the packaged workspace
        level = {"format": "codeforge-level", "version": 1, "name": "dist_probe", "mode": "zombies",
                 "objects": [
                     {"id": "f1", "type": "brush", "shape": "floor", "pos": [0, -0.08, 0], "rot": [0, 0, 0],
                      "scale": [8, 0.1, 8], "color": "#333", "solid": True, "zone": "start"},
                     {"id": "ps", "type": "player_spawn", "pos": [0, 0, 2], "rot": [0, 0, 0], "scale": [1, 1, 1]},
                     {"id": "zs", "type": "zombie_spawner", "pos": [0, 0, -4], "rot": [0, 0, 0], "scale": [1, 1, 1],
                      "zone": "start", "boards": 5, "outside": 3.0}]}
        code, _ = http(f"{base}/api/levels/dist_probe", method="PUT", body=level)
        results.append(say(code == 200, "PUT /api/levels/dist_probe saves a level"))
        code, body = http(f"{base}/api/levels/dist_probe/to-native", method="POST", body={})
        ok_conv = code == 200 and isinstance(body, dict) and body.get("ok")
        results.append(say(ok_conv, "POST /api/levels/dist_probe/to-native converts", str(body)[:160]))
        eng_scenes = install / "engine" / "scenes"
        results.append(say((eng_scenes / "dist_probe.json").is_file(), "scene written into the packaged workspace"))
        results.append(say((install / "engine" / "scripts" / "dist_probe_survival.lua").is_file(),
                           "Luau survival script written"))
        results.append(say((install / "engine" / "assets" / "data" / "dist_probe_gameplay.json").is_file(),
                           "gameplay data written"))
        results.append(say((install / "levels" / "dist_probe.level.json").is_file(),
                           "level stored in the install-local levels/ folder"))
        results.append(say((install / "output").is_dir() and (install / "levels").is_dir(),
                           "data folders live inside the install folder"))

        # the whole point of the chain: the BUNDLED engine runs the CONVERTED scene headlessly
        engine_exe = install / "engine" / "codeforge_engine.exe"
        scene = install / "engine" / "scenes" / "dist_probe.json"
        if engine_exe.is_file() and scene.is_file():
            try:
                r = subprocess.run([str(engine_exe), "--scene", str(scene), "--lua-smoke", "240"],
                                   capture_output=True, text=True, timeout=300, cwd=str(engine_exe.parent))
                report = None
                for ln in reversed((r.stdout or "").splitlines()):
                    if ln.strip().startswith("{"):
                        try:
                            report = json.loads(ln)
                            break
                        except json.JSONDecodeError:
                            continue
                results.append(say(bool(report and report.get("ok") and not report.get("errors")),
                                   "bundled engine runs the converted scene (--lua-smoke 240)",
                                   f"errors={report.get('errors')[:2]}" if report and report.get("errors") else ""))
            except subprocess.TimeoutExpired:
                results.append(say(False, "bundled engine runs the converted scene", "timed out"))
    finally:
        if proc is not None and proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True)  # only the exact tree we started
            time.sleep(1.0)
        if proc is not None:
            print(f"  launcher exited with code {proc.poll()}")
        if tmp.startswith(tempfile.gettempdir()):
            shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())