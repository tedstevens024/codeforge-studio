"""Live stress test for the Rust CodeForge front-door server (`rust/app/target/debug/run_original.exe`).

Starts the Rust front door on a free scratch port with isolated `rust/state/` directories
(never touches :8787 or the user's real workspaces/saves), hammers every wired Rust endpoint
sequentially and concurrently, and verifies 0 errors, 0 panics, and full functionality.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"D:\codeforge engine rust version")
BIN = ROOT / "rust" / "app" / "target" / "debug" / "run_original.exe"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def req(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with OPENER.open(r, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def main() -> int:
    if not BIN.exists():
        print(f"FAIL: Rust server binary not found at {BIN}")
        return 1

    # Reset isolated scratch state
    subprocess.run([sys.executable, str(ROOT / "rust" / "port_tools" / "reset_state.py")], check=True)

    port = free_port()
    env = dict(os.environ)
    env["PORT"] = str(port)
    env["CODEFORGE_BASE_DIR"] = str(ROOT)
    env["CODEFORGE_OUTPUT_DIR"] = str(ROOT / "rust" / "state" / "output")
    env["CODEFORGE_LEVELS_DIR"] = str(ROOT / "rust" / "state" / "levels")
    env["CODEFORGE_AI_SETTINGS"] = str(ROOT / "rust" / "state" / "ai_settings.json")
    env["CODEFORGE_WORKSPACES_DIR"] = str(ROOT / "rust" / "state" / "workspaces")

    proc = subprocess.Popen(
        [str(BIN)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # Wait for ready
        ready = False
        last_err = ""
        for _ in range(160):
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                print(f"FAIL: Rust server exited early ({proc.returncode}):\n{out[-1500:]}")
                return 1
            try:
                st, body = req(port, "GET", "/api/workspaces")
                if st == 200:
                    ready = True
                    break
                last_err = f"HTTP {st}: {str(body)[:200]}"
            except Exception as e:
                last_err = str(e)
            time.sleep(0.25)
        if not ready:
            print(f"FAIL: Rust server did not become ready on /api/workspaces ({last_err})")
            return 1
        print(f"OK: Rust CodeForge server ready on 127.0.0.1:{port}")

        # 1. Functional E2E across all wired Rust units
        checks: list[tuple[str, str, str, dict | None, int]] = [
            ("workspaces list", "GET", "/api/workspaces", None, 200),
            ("workspaces create", "POST", "/api/workspaces/create", {"name": "StressWS", "select": False}, 200),
            ("projects list", "GET", "/api/projects", None, 200),
            ("projects save", "POST", "/api/projects", {"project_id": "stress_proj", "name": "Stress Proj"}, 200),
            ("library rebuild", "POST", "/api/library/rebuild", {}, 200),
            ("library search", "GET", "/api/library/search?q=", None, 200),
            ("library duplicates", "GET", "/api/library/duplicates", None, 200),
            ("library superseded", "GET", "/api/library/superseded", None, 200),
            ("levels list", "GET", "/api/levels", None, 200),
            ("levels schema", "GET", "/api/levels/schema", None, 200),
            ("levels catalog", "GET", "/api/levels/catalog", None, 200),
            ("levels sources", "GET", "/api/levels/sources", None, 200),
            ("levels new starter", "POST", "/api/levels/new", {"name": "stress_map", "template": "starter", "seed": 7}, 200),
            ("levels get", "GET", "/api/levels/stress_map", None, 200),
            ("levels validate", "POST", "/api/levels/validate", {"name": "v", "mode": "explore", "objects": [{"id": "s1", "type": "player_spawn", "pos": [0, 0, 0]}]}, 200),
            ("levels duplicate", "POST", "/api/levels/stress_map/duplicate", {"new_name": "stress_copy"}, 200),
            ("levels delete", "DELETE", "/api/levels/stress_copy", None, 200),
            ("recipe validate", "POST", "/api/recipe/validate", {"format": "codeforge-recipe-v2", "spec": {"prompt": "crate", "category": "model_3d"}}, 200),
            ("engine status", "GET", "/api/engine/status", None, 200),
            ("engine prefabs", "GET", "/api/engine/prefabs", None, 200),
            ("engine assets3d", "GET", "/api/engine/assets3d", None, 200),
            ("engine update-status", "GET", "/api/engine/update-status", None, 200),
            ("ai memory", "GET", "/api/ai/memory", None, 200),
            ("ai failures", "GET", "/api/ai/failures", None, 200),
            ("kit overview", "GET", "/api/kit/overview", None, 200),
            ("kit provenance", "GET", "/api/kit/provenance", None, 200),
            ("kit checklist itch", "GET", "/api/kit/release-checklist/itch", None, 200),
            ("kit lua rules", "POST", "/api/kit/lua-rules", {"name": "test.lua", "content": "function on_update(dt)\n  cf.set_position('p', 1, 2, 3)\nend"}, 200),
            ("ui studio index", "GET", "/", None, 200),
            ("ui 3d scene editor", "GET", "/engine-editor", None, 200),
            ("ui embedded map builder", "GET", "/levels", None, 200),
            ("static three.js vendor", "GET", "/static/vendor/three/build/three.module.js", None, 200),
            ("skybox presets", "GET", "/api/skybox/presets", None, 200),
            ("texture presets", "GET", "/api/texture/presets", None, 200),
            ("ai howto", "GET", "/api/ai/howto", None, 200),
            ("jobs list", "GET", "/api/jobs", None, 200),
        ]
        for label, method, path, body, want in checks:
            st, data = req(port, method, path, body)
            if st != want:
                print(f"FAIL [{label}]: {method} {path} -> {st} (wanted {want}): {str(data)[:200]}")
                return 1
            if path == "/" and isinstance(data, str):
                if "🗺 Map Maker" in data:
                    print("FAIL [ui]: redundant Map Maker button still present in index.html")
                    return 1
                if "🚀 3D Scene Editor" not in data:
                    print("FAIL [ui]: 3D Scene Editor missing from Tools dropdown in index.html")
                    return 1
            if path == "/engine-editor" and isinstance(data, str):
                if 'id="ed-mode-map"' not in data or 'id="ed-map-frame"' not in data:
                    print("FAIL [ui]: merged Map Builder toggle missing in engine_editor.html")
                    return 1
        print(f"OK: All {len(checks)}/{len(checks)} functional E2E & UI checks passed across all 8 wired Rust units!")

        # 2. Concurrent load test: 200 parallel requests across 10 worker threads
        read_paths = [
            "/api/workspaces",
            "/api/projects",
            "/api/library/search?q=",
            "/api/levels",
            "/api/levels/schema",
            "/api/levels/stress_map",
            "/api/engine/status",
            "/api/engine/prefabs",
            "/api/engine/assets3d",
            "/api/ai/memory",
        ]
        t0 = time.perf_counter()
        errors = 0

        def worker(i: int) -> int:
            st, _ = req(port, "GET", read_paths[i % len(read_paths)])
            return st

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            statuses = list(ex.map(worker, range(200)))
        dt = time.perf_counter() - t0
        errors = sum(1 for s in statuses if s != 200)
        rps = 200.0 / max(dt, 1e-6)
        print(f"OK: Concurrent stress test: 200 requests (10 threads) in {dt:.2f}s ({rps:.1f} req/s), errors={errors}")
        if errors > 0:
            return 1
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        subprocess.run([sys.executable, str(ROOT / "rust" / "port_tools" / "reset_state.py")], check=False)


if __name__ == "__main__":
    raise SystemExit(main())
