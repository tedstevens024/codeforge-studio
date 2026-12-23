"""Phase 6 verification: serialized GPU task queue, Low-VRAM Mode (8 GB GPUs), unload hooks,
server endpoints and Studio UI wiring.

Run with: python -m pytest tests/test_gpu_queue.py -q
"""

from __future__ import annotations

import json
import re
import subprocess as real_subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

import server
from generators import local_ai as la
from generators.gpu_queue import (
    GLOBAL_GPU_QUEUE,
    GPUTaskQueue,
    get_gpu_queue_status,
    run_unload_hooks,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def ai_settings_file(tmp_path, monkeypatch):
    """Point local_ai at a fresh temp settings file and reset per-server caches."""
    p = tmp_path / "ai_settings.json"
    monkeypatch.setattr(la, "SETTINGS_PATH", p)

    def _reset():
        la._KIND_CACHE.clear()
        la._MODEL_CACHE.clear()
        la._NO_RESPONSE_FORMAT.clear()
        la._NO_KEEP_ALIVE.clear()

    _reset()
    yield p
    _reset()


def _start_capture_server():
    """HTTP server that records POSTed JSON bodies (the unload webhook target)."""
    received, received_at = [], []

    class Capture(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(n)
            received.append(json.loads(raw.decode("utf-8")))
            received_at.append(time.monotonic())
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, received, received_at


def _marker_command(tmp_path: Path, marker: Path) -> str:
    """Unload command that increments a marker file so we can count how often it ran."""
    script = tmp_path / "unload_cmd.py"
    script.write_text(
        "from pathlib import Path\n"
        f"p = Path({str(marker)!r})\n"
        "n = int(p.read_text()) if p.exists() else 0\n"
        "p.write_text(str(n + 1))\n",
        encoding="utf-8",
    )
    return f'"{sys.executable}" "{script}"'


class _FakeAIServer:
    """Fake local AI server: Ollama-like (/api/tags) or llama.cpp-like (/props), plus chat + SSE."""

    def __init__(self):
        state = {"kind": "ollama", "reject_keep_alive": False, "calls": []}
        self.state = state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/props":
                    if state["kind"] == "llamacpp":
                        self._send(200, {"total_slots": 1, "default_generation_settings": {}})
                    else:
                        self._send(404, {"error": "not found"})
                elif self.path == "/api/tags":
                    self._send(200, {"models": [{"name": "test-model"}]})
                elif self.path == "/v1/models":
                    self._send(200, {"object": "list", "data": [{"id": "test-model"}]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0") or 0)
                req = json.loads(self.rfile.read(n).decode("utf-8"))
                state["calls"].append(req)
                if state["reject_keep_alive"] and "keep_alive" in req:
                    self._send(400, {"error": {"message": "unknown field keep_alive"}})
                    return
                if req.get("stream"):
                    body = (
                        'data: {"choices":[{"delta":{"content":"O"}}]}\n\n'
                        'data: {"choices":[{"delta":{"content":"K"}}]}\n\n'
                        "data: [DONE]\n\n"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self._send(200, {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


# ---------------------------------------------------------------------------
# 1. FIFO serialization + live status
# ---------------------------------------------------------------------------

def test_queue_serializes_in_fifo_order_and_reports_status():
    q = GPUTaskQueue("t", unload_idle_delay=0.0, settings_getter=lambda: {})
    order = []

    def worker(label):
        with q.slot(label):
            order.append(label)
            time.sleep(0.02)

    def wait_for(pred, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = q.status()
            if pred(st):
                return st
            time.sleep(0.005)
        return q.status()

    t_b = threading.Thread(target=worker, args=("B",))
    t_c = threading.Thread(target=worker, args=("C",))
    with q.slot("A"):
        order.append("A")
        st = q.status()
        assert st["busy"] is True and st["active_task"] == "A" and st["waiting"] == 0 and st["queue_depth"] == 1
        t_b.start()
        st = wait_for(lambda s: s["waiting"] == 1)
        assert st["waiting"] == 1 and st["queue_depth"] == 2 and order == ["A"]
        t_c.start()
        st = wait_for(lambda s: s["waiting"] == 2)
        assert st["waiting"] == 2 and st["queue_depth"] == 3 and order == ["A"], "C must wait behind A and B"
        # nothing else has run while A holds the slot
        time.sleep(0.03)
        assert order == ["A"]
    t_b.join(2.0)
    t_c.join(2.0)
    assert order == ["A", "B", "C"], f"FIFO order broken: {order}"
    st = q.status()
    assert st["busy"] is False and st["active_task"] is None and st["waiting"] == 0 and st["queued"] == 0
    assert st["total_served"] == 3
    recent = st["recent"]
    assert [r["task"] for r in recent] == ["A", "B", "C"]
    assert all("seconds" in r and "waited_s" in r and "finished_at" in r for r in recent)


def test_queue_status_shape_includes_low_vram_and_unload(ai_settings_file):
    st = get_gpu_queue_status()
    for key in ("busy", "active_task", "active_for_s", "waiting", "queued", "queue_depth",
                "total_served", "recent", "low_vram_mode", "unload"):
        assert key in st, key
    assert st["low_vram_mode"] is False
    assert st["unload"]["configured"] is False and st["unload"]["running"] is False
    assert set(st["unload"]) >= {"configured", "webhook", "command", "running", "last"}
    la.save_ai_settings({"low_vram_mode": True})
    assert get_gpu_queue_status()["low_vram_mode"] is True


# ---------------------------------------------------------------------------
# 2. AI settings: Low-VRAM flag + unload hook fields
# ---------------------------------------------------------------------------

def test_ai_settings_low_vram_and_hook_fields_persist(ai_settings_file):
    fresh = la.load_ai_settings()
    assert fresh["low_vram_mode"] is False and fresh["unload_webhook"] == "" and fresh["unload_command"] == ""

    saved = la.save_ai_settings({
        "low_vram_mode": "yes",
        "unload_webhook": "  http://127.0.0.1:9000/unload  ",
        "unload_command": "  echo done  ",
        "providers": {"junk": {}},
        "unknown_field": 123,
    })
    assert saved["low_vram_mode"] is True
    assert saved["unload_webhook"] == "http://127.0.0.1:9000/unload"
    assert saved["unload_command"] == "echo done"
    stored = json.loads(ai_settings_file.read_text(encoding="utf-8"))
    assert stored["low_vram_mode"] is True
    assert stored["unload_webhook"] == "http://127.0.0.1:9000/unload"
    assert "providers" not in stored and "unknown_field" not in stored

    # string "false" / null values in an existing file normalise cleanly
    ai_settings_file.write_text(json.dumps({
        "url": "http://127.0.0.1:11434", "low_vram_mode": "false", "unload_webhook": None, "unload_command": None,
    }), encoding="utf-8")
    back = la.load_ai_settings()
    assert back["low_vram_mode"] is False
    assert back["unload_webhook"] == "" and back["unload_command"] == ""


def test_ai_settings_and_gpu_queue_api(ai_settings_file):
    client = TestClient(server.app)
    r = client.post("/api/ai/settings", json={
        "low_vram_mode": True,
        "unload_webhook": "http://127.0.0.1:9/hook",
        "unload_command": "",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["low_vram_mode"] is True and body["unload_webhook"] == "http://127.0.0.1:9/hook"
    assert client.get("/api/ai/settings").json()["low_vram_mode"] is True

    g = client.get("/api/gpu-queue/status").json()
    assert g["low_vram_mode"] is True
    assert g["unload"]["configured"] is True and g["unload"]["webhook"] is True
    assert g["unload"]["command"] is False

    r2 = client.post("/api/ai/settings", json={"low_vram_mode": False, "unload_webhook": ""})
    assert r2.status_code == 200 and r2.json()["low_vram_mode"] is False
    g2 = client.get("/api/gpu-queue/status").json()
    assert g2["low_vram_mode"] is False and g2["unload"]["configured"] is False


# ---------------------------------------------------------------------------
# 3. Ollama keep_alive only when Low-VRAM Mode is on
# ---------------------------------------------------------------------------

def test_keep_alive_sent_only_for_low_vram_ollama(ai_settings_file):
    fake = _FakeAIServer()
    try:
        url = fake.url
        calls = fake.state["calls"]

        la.save_ai_settings({"url": url, "model": "auto", "low_vram_mode": False})
        calls.clear()
        assert la.chat_completion("sys", "hi", base_url=url) == "OK"
        assert len(calls) == 1 and "keep_alive" not in calls[0]

        la.save_ai_settings({"low_vram_mode": True})
        calls.clear()
        assert la.chat_completion("sys", "hi", base_url=url) == "OK"
        assert calls[-1].get("keep_alive") == 0, f"expected keep_alive: 0, got {calls[-1]}"

        # live streaming path sends it too
        calls.clear()
        chunks = list(la.chat_completion_stream("sys", "hi", base_url=url))
        assert "".join(chunks) == "OK"
        assert calls[-1].get("stream") is True and calls[-1].get("keep_alive") == 0

        # a server that rejects keep_alive: retried without it and remembered
        fake.state["reject_keep_alive"] = True
        calls.clear()
        assert la.chat_completion("sys", "hi", base_url=url) == "OK"
        assert len(calls) == 2
        assert "keep_alive" in calls[0] and "keep_alive" not in calls[1]
        assert url in la._NO_KEEP_ALIVE
        calls.clear()
        assert la.chat_completion("sys", "hi", base_url=url) == "OK"
        assert len(calls) == 1 and "keep_alive" not in calls[0]
        fake.state["reject_keep_alive"] = False

        # llama-server (llama.cpp) never gets keep_alive; it gets the thinking-off switch instead
        fake.state["kind"] = "llamacpp"
        la.save_ai_settings({"low_vram_mode": True})  # clears the kind cache
        calls.clear()
        assert la.chat_completion("sys", "hi", base_url=url) == "OK"
        assert "keep_alive" not in calls[-1]
        assert "chat_template_kwargs" in calls[-1]
    finally:
        fake.close()


# ---------------------------------------------------------------------------
# 4. Blender bake settings: Low-VRAM -> CPU bake, 512px, fewer samples
# ---------------------------------------------------------------------------

def test_ps2_bake_settings_and_script_flags():
    from generators.ps2_blender import BLENDER_PS2_SCRIPT, ps2_bake_settings

    gpu_ready = {"detected": True, "usage_pct": 12.0, "co_op_cpu_bake": False}
    gpu_busy = {"detected": True, "usage_pct": 91.0, "co_op_cpu_bake": True}

    low = ps2_bake_settings(1024, low_vram=True, vram_info=gpu_ready)
    assert low == {"tex_size": 512, "use_gpu_bake": False, "bake_samples": 8,
                   "ao_samples": 6, "bake_margin": 4, "low_vram_mode": True}
    normal = ps2_bake_settings(1024, low_vram=False, vram_info=gpu_ready)
    assert normal == {"tex_size": 1024, "use_gpu_bake": True, "bake_samples": 16,
                      "ao_samples": 12, "bake_margin": 6, "low_vram_mode": False}
    busy = ps2_bake_settings(1024, low_vram=False, vram_info=gpu_busy)
    assert busy["use_gpu_bake"] is False and busy["tex_size"] == 1024
    capped = ps2_bake_settings(2048, low_vram=False, vram_info={"detected": False})
    assert capped["tex_size"] == 1024 and capped["use_gpu_bake"] is False
    legacy = ps2_bake_settings(512, low_vram=False, vram_info={"detected": True, "used_pct": 10.0, "co_op_cpu_bake": False})
    assert legacy["use_gpu_bake"] is True, "old `used_pct` key is still read"

    for token, default in (("AO_SAMPLES", 12), ("BAKE_SAMPLES", 16), ("BAKE_MARGIN", 6)):
        assert f'{token} = int(CFG.get("{token.lower()}", {default}))' in BLENDER_PS2_SCRIPT, token
    assert "ao.samples = AO_SAMPLES" in BLENDER_PS2_SCRIPT
    assert "scene.cycles.samples = BAKE_SAMPLES" in BLENDER_PS2_SCRIPT
    assert "scene.render.bake.margin = BAKE_MARGIN" in BLENDER_PS2_SCRIPT


def test_ps2_blender_runs_in_gpu_queue_with_low_vram_cfg(tmp_path, monkeypatch, ai_settings_file):
    from generators import ps2_blender
    from generators.prompt_parser import AssetSpec

    captured = {}

    class FakeProc:
        returncode = 0
        stdout = "PS2_BLENDER_OK 123 45"
        stderr = ""

    def fake_run(cmd, **kw):
        captured["active_task"] = GLOBAL_GPU_QUEUE.status()["active_task"]
        cfg = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        captured["cfg"] = cfg
        Path(cfg["out_glb"]).write_bytes(b"glTF\x02\x00\x00\x00")
        return FakeProc()

    monkeypatch.setattr(ps2_blender, "find_blender_exe", lambda: "blender.exe")
    monkeypatch.setattr(ps2_blender, "detect_gpu_vram",
                        lambda: {"detected": True, "usage_pct": 5.0, "co_op_cpu_bake": False})
    monkeypatch.setattr(ps2_blender, "subprocess", SimpleNamespace(run=fake_run))

    spec = AssetSpec(
        prompt="hunched toxic zombie brute 3d", category="model_3d", archetype="zombie",
        filename_slug="ps2_zombie", resolution=512, seed=7,
        primary_color=(80, 120, 70), secondary_color=(50, 50, 55), accent_color=(220, 210, 60),
    )

    la.save_ai_settings({"low_vram_mode": True})
    res = ps2_blender.generate_ps2_blender_asset(spec, tmp_path / "low")
    assert captured["active_task"] == "Blender PS2 bake"
    cfg = captured["cfg"]
    assert cfg["tex_size"] == 512 and cfg["use_gpu_bake"] is False
    assert (cfg["bake_samples"], cfg["ao_samples"], cfg["bake_margin"]) == (8, 6, 4)
    assert cfg["low_vram_mode"] is True
    assert res["files"]["glb"] == "ps2_zombie.glb"
    assert res["stats"]["vertices"] == 123 and res["stats"]["triangles"] == 45
    assert GLOBAL_GPU_QUEUE.status()["active_task"] is None

    la.save_ai_settings({"low_vram_mode": False})
    ps2_blender.generate_ps2_blender_asset(spec, tmp_path / "normal")
    cfg2 = captured["cfg"]
    assert cfg2["tex_size"] == 1024 and cfg2["use_gpu_bake"] is True
    assert (cfg2["bake_samples"], cfg2["ao_samples"], cfg2["bake_margin"]) == (16, 12, 6)
    assert cfg2["low_vram_mode"] is False


def test_blender_backend_script_holds_gpu_slot(tmp_path, monkeypatch):
    from generators import blender_backend as bb

    seen = {}

    class FakeProc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kw):
        seen["active_task"] = GLOBAL_GPU_QUEUE.status()["active_task"]
        script = Path(cmd[-1]).read_text(encoding="utf-8")
        m = re.search(r'filepath=r"([^"]+)"', script)
        assert m, "wrapper should contain the GLB output path"
        Path(m.group(1)).write_bytes(b"glTF")
        return FakeProc()

    class StopAfterSubprocess(Exception):
        pass

    def fake_read(p):
        raise StopAfterSubprocess()

    code = 'import bpy\nbpy.ops.mesh.primitive_cube_add(size=2)\n'
    assert "primitive_cube_add" in code
    bb.validate_python_ast(code, allow_bpy=True)  # sanity: the sandbox allows ordinary bpy scripts

    monkeypatch.setattr(bb, "find_blender_exe", lambda: "blender.exe")
    monkeypatch.setattr(bb, "subprocess", SimpleNamespace(run=fake_run))
    monkeypatch.setattr(bb, "read_glb_geometry", fake_read)

    with pytest.raises(StopAfterSubprocess):
        bb.run_blender_script(code, tmp_path / "out", "cube")
    assert seen["active_task"] == "Blender script"
    assert GLOBAL_GPU_QUEUE.status()["active_task"] is None


# ---------------------------------------------------------------------------
# 5. Engine bridge: headless / lua smoke / screenshot / launch hold the GPU slot
# ---------------------------------------------------------------------------

def test_engine_bridge_operations_serialize(tmp_path, monkeypatch):
    from generators import engine_bridge as eb

    root = tmp_path / "ws"
    paths = {k: root / k for k in ("scenes", "scripts", "shaders", "prefabs")}
    paths["root"] = root
    paths["models"] = root / "assets" / "models"
    for d in paths.values():
        d.mkdir(parents=True, exist_ok=True)
    (paths["scenes"] / "default_scene.json").write_text(
        json.dumps({"name": "Test", "entities": []}), encoding="utf-8")
    fake_exe = tmp_path / "codeforge_engine.exe"
    fake_exe.write_bytes(b"MZ")

    seen = []

    def fake_run(cmd, **kw):
        seen.append(GLOBAL_GPU_QUEUE.status()["active_task"])
        if "--headless-test" in cmd:
            return SimpleNamespace(returncode=0, stdout='log line\n{"ok": true, "frames": 2}\n', stderr="")
        if "--lua-smoke" in cmd:
            return SimpleNamespace(returncode=0, stdout='{"ok": true, "errors": []}\n', stderr="")
        if "--screenshot" in cmd:
            out = Path(cmd[cmd.index("--screenshot") + 1])
            out.write_bytes(b"\x89PNG\r\n\x1a\n")
            return SimpleNamespace(returncode=0, stdout='{"ok": true}\n', stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    launched = []

    class FakeProc:
        def __init__(self, pid):
            self.pid = pid
            self._alive = True

        def poll(self):
            return None if self._alive else 0

        def terminate(self):
            self._alive = False

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self._alive = False

    def fake_popen(cmd, **kw):
        launched.append(GLOBAL_GPU_QUEUE.status()["active_task"])
        return FakeProc(4321)

    monkeypatch.setattr(eb, "_active_paths", lambda: paths)
    monkeypatch.setattr(eb, "get_engine_binary", lambda: fake_exe)
    monkeypatch.setattr(eb, "_RUNNING_PROC", None)
    monkeypatch.setattr(eb, "subprocess", SimpleNamespace(
        run=fake_run, Popen=fake_popen,
        TimeoutExpired=real_subprocess.TimeoutExpired, CompletedProcess=real_subprocess.CompletedProcess,
    ))

    r1 = eb.run_headless_check("default_scene.json")
    assert r1 == {"ok": True, "frames": 2}
    r2 = eb.run_lua_smoke("default_scene.json", frames=30)
    assert r2["ok"] is True
    r3 = eb.screenshot_scene("default_scene.json", out_name="shot.png", shot_time=1.0)
    assert r3["ok"] is True and (root / "screenshots" / "shot.png").exists()
    assert seen == ["Engine headless test", "Engine Lua smoke", "Engine screenshot"]

    r4 = eb.launch_native_engine("default_scene.json")
    assert r4 == {"ok": True, "pid": 4321, "scene": "default_scene.json"}
    assert launched == ["Native engine launch"]
    assert eb._RUNNING_PROC is not None
    assert eb.stop_native_engine() == {"ok": True, "stopped": True}
    assert eb._RUNNING_PROC is None
    assert GLOBAL_GPU_QUEUE.status()["active_task"] is None


# ---------------------------------------------------------------------------
# 6. Unload hooks (standalone queue + debounce + validation)
# ---------------------------------------------------------------------------

def test_unload_hooks_run_once_per_drained_batch(tmp_path, ai_settings_file):
    srv, received, _ = _start_capture_server()
    marker = tmp_path / "unload_marker.txt"
    try:
        settings = {
            "unload_webhook": f"http://127.0.0.1:{srv.server_address[1]}/unload",
            "unload_command": _marker_command(tmp_path, marker),
        }
        q = GPUTaskQueue("t", unload_idle_delay=0.05, settings_getter=lambda: settings)
        for i in range(3):
            with q.slot(f"job{i}"):
                time.sleep(0.08)  # longer than the idle delay: all three are one batch
        assert q.wait_unload_idle(8.0) is True
        assert len(received) == 1, f"one unload per batch, got {len(received)}"
        ev = received[0]
        assert ev["event"] == "gpu_queue_idle" and ev["reason"] == "batch_complete" and "timestamp" in ev
        assert marker.read_text(encoding="utf-8") == "1"
        st = q.unload_state()
        assert st["configured"] is True and st["webhook"] is True and st["command"] is True and st["running"] is False
        last = st["last"]
        assert last["ok"] is True and last["reason"] == "batch_complete"
        assert last["webhook"]["status"] == 200 and last["command"]["returncode"] == 0
        assert q.status()["total_served"] == 3

        time.sleep(0.15)  # queue stays idle: no extra hook
        assert len(received) == 1

        with q.slot("jobB"):
            pass
        assert q.wait_unload_idle(8.0) is True
        assert len(received) == 2
        assert marker.read_text(encoding="utf-8") == "2"
    finally:
        srv.shutdown()
        srv.server_close()


def test_unload_hook_debounces_new_work(tmp_path, ai_settings_file):
    srv, received, received_at = _start_capture_server()
    try:
        settings = {"unload_webhook": f"http://127.0.0.1:{srv.server_address[1]}/unload", "unload_command": ""}
        q = GPUTaskQueue("t", unload_idle_delay=0.3, settings_getter=lambda: settings)
        with q.slot("first"):
            pass
        time.sleep(0.08)  # well inside the 0.3s debounce
        assert len(received) == 0, "hook must wait for the idle delay"
        with q.slot("second"):
            pass
        second_end = time.monotonic()
        assert q.wait_unload_idle(8.0) is True
        assert len(received) == 1, f"new work should reset the debounce, got {len(received)} hooks"
        assert received[0]["reason"] == "batch_complete"
        gap = received_at[0] - second_end
        assert gap >= 0.18, f"hook fired {gap:.3f}s after the second job ended (expected >= 0.18s)"
    finally:
        srv.shutdown()
        srv.server_close()


def test_run_unload_hooks_validation(ai_settings_file):
    none_cfg = run_unload_hooks()
    assert none_cfg["configured"] is False and none_cfg["ok"] is False and "error" in none_cfg

    bad = run_unload_hooks(webhook="ftp://example.com/unload")
    assert bad["configured"] is True and bad["ok"] is False
    assert bad["webhook"]["ok"] is False and "http" in bad["webhook"]["error"].lower()


# ---------------------------------------------------------------------------
# 7. Global queue + server endpoints (auto batch hook, manual unload)
# ---------------------------------------------------------------------------

def test_global_queue_auto_hook_and_manual_unload_api(ai_settings_file):
    srv, received, _ = _start_capture_server()
    client = TestClient(server.app)
    try:
        hook = f"http://127.0.0.1:{srv.server_address[1]}/hook"
        r = client.post("/api/ai/settings", json={"unload_webhook": hook, "unload_command": ""})
        assert r.status_code == 200

        before = GLOBAL_GPU_QUEUE.status()["total_served"]
        with GLOBAL_GPU_QUEUE.slot("unit-test-task"):
            st = client.get("/api/gpu-queue/status").json()
            assert st["busy"] is True and st["active_task"] == "unit-test-task"
            assert st["low_vram_mode"] is False
        assert GLOBAL_GPU_QUEUE.wait_unload_idle(8.0) is True
        assert len(received) == 1 and received[0]["reason"] == "batch_complete"

        st = client.get("/api/gpu-queue/status").json()
        assert st["busy"] is False and st["total_served"] == before + 1
        assert st["recent"][-1]["task"] == "unit-test-task"
        assert st["unload"]["configured"] is True and st["unload"]["last"]["ok"] is True

        r2 = client.post("/api/gpu-queue/unload")
        assert r2.status_code == 200, r2.text
        assert r2.json()["reason"] == "manual" and r2.json()["ok"] is True
        assert len(received) == 2 and received[1]["reason"] == "manual"

        r3 = client.post("/api/ai/settings", json={"unload_webhook": "", "unload_command": ""})
        assert r3.status_code == 200
        r4 = client.post("/api/gpu-queue/unload")
        assert r4.status_code == 400
        assert client.get("/api/gpu-queue/status").json()["unload"]["configured"] is False
    finally:
        GLOBAL_GPU_QUEUE.wait_unload_idle(2.0)
        client.post("/api/ai/settings", json={"unload_webhook": "", "unload_command": "", "low_vram_mode": False})
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 8. Studio UI wiring
# ---------------------------------------------------------------------------

def test_ui_wiring_for_gpu_queue_and_low_vram():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for needle in ('id="gpu-pill"', 'id="gpu-status-text"', 'id="ai-lowvram-in"',
                   'id="ai-unload-webhook-in"', 'id="ai-unload-command-in"',
                   "Low-VRAM Mode (8GB GPU)", 'onclick="pollGpuQueue(true)"'):
        assert needle in html, needle
    low_idx = html.index('id="ai-lowvram-in"')
    details_start = html.index('<details class="aic-more">')
    details_end = html.index("</details>", details_start)
    assert low_idx < details_start, "Low-VRAM checkbox must be visible outside More options"
    assert details_start < html.index('id="ai-unload-webhook-in"') < details_end
    assert details_start < html.index('id="ai-unload-command-in"') < details_end

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "/api/gpu-queue/status" in app_js
    assert "async function pollGpuQueue" in app_js
    assert "setInterval(pollGpuQueue" in app_js
    assert "gpu-status-text" in app_js

    ai_js = (ROOT / "web" / "js" / "ai_connect.js").read_text(encoding="utf-8")
    for key in ("low_vram_mode", "unload_webhook", "unload_command",
                "ai-lowvram-in", "ai-unload-webhook-in", "ai-unload-command-in"):
        assert key in ai_js, key

    css = (ROOT / "web" / "css" / "studio.css").read_text(encoding="utf-8")
    assert ".pill-status.busy" in css
