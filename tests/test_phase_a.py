"""Phase A Pytest Verification Harness (#1 Modular UI, #14 SQLite Library, #18 Async Job Queue, #19 Security, #20 Determinism & Perf)."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import server
from generators.asset_library import (
    duplicate_asset,
    find_duplicate_groups,
    rebuild_library_index,
    search_library,
    upsert_asset_index,
)
from generators.job_queue import StudioJobQueue
from generators.pipeline import generate_from_prompt
from generators.sandbox import SandboxViolation, run_code_in_subprocess
from generators.security import safe_asset_id, safe_resolve_under, safe_slug, verify_auth_token


def test_modular_ui_static_assets() -> None:
    client = TestClient(server.app)
    r_html = client.get("/")
    assert r_html.status_code == 200
    assert "/static/css/studio.css" in r_html.text
    assert "/static/js/viewport3d.js" in r_html.text
    assert "/static/js/app.js" in r_html.text
    assert "splitter-left" in r_html.text and "job-bar" in r_html.text
    assert client.get("/static/css/studio.css").status_code == 200
    assert client.get("/static/js/viewport3d.js").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200


def test_security_path_traversal_and_auth() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_sec_"))
    try:
        assert safe_slug("CON") == "asset_con"
        assert safe_slug("../evil/path.png") == "evil_path_png"
        for bad in ("../secret", "a/b", "a\\b", "C:drive", "bad\x00id"):
            try:
                safe_asset_id(bad)
                assert False, f"Should reject {bad}"
            except ValueError:
                pass
        try:
            safe_resolve_under(tmp, "..", "outside.txt")
            assert False, "Should block traversal"
        except ValueError:
            pass
        # Subprocess sandbox executes safe math and blocks os import
        ok = run_code_in_subprocess("x = 6 * 7")
        assert ok["ok"] and ok["out"]["x"] == 42
        try:
            run_code_in_subprocess("import os; os.system('echo hi')")
            assert False, "Should block import os"
        except SandboxViolation:
            pass
        # Optional auth token check
        os.environ["CODEFORGE_AUTH_TOKEN"] = "secret123"
        try:
            assert verify_auth_token("secret123") is True
            assert verify_auth_token("wrong") is False
            client = TestClient(server.app)
            assert client.get("/api/assets").status_code == 401
            assert client.get("/api/assets", headers={"X-CodeForge-Token": "secret123"}).status_code == 200
        finally:
            os.environ.pop("CODEFORGE_AUTH_TOKEN", None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_sqlite_asset_library_and_duplicate() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_lib_"))
    try:
        m1 = generate_from_prompt("rusty metal barrel", mode="model_3d", seed=101, output_root=tmp)
        m2 = generate_from_prompt("bunker concrete wall PBR", mode="texture_2d", resolution=128, seed=202, output_root=tmp)
        hits = search_library(query="barrel", output_root=tmp)
        assert len(hits) == 1 and hits[0]["id"] == m1["id"]
        dup = duplicate_asset(m1["id"], output_root=tmp)
        assert dup["id"] != m1["id"]
        dups = find_duplicate_groups(output_root=tmp)
        assert len(dups) >= 1 and dups[0]["count"] == 2
        rebuilt = rebuild_library_index(output_root=tmp)
        assert rebuilt["indexed"] == 3
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_async_job_queue_and_cancel() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_jq_"))
    try:
        jq = StudioJobQueue(db_path=tmp / "jobs.db", max_workers=2)
        job = jq.submit("test_fast", {"a": 1}, lambda rep, is_c: (rep(50, "half"), {"ok": True})[1])
        for _ in range(40):
            cur = jq.get_job(job["id"])
            if cur and cur["status"] == "done":
                break
            time.sleep(0.05)
        assert jq.get_job(job["id"])["status"] == "done"
        assert jq.get_job(job["id"])["result"] == {"ok": True}

        # Cancellation test
        def _slow(rep, is_c):
            for i in range(40):
                if is_c():
                    return {"cancelled": True}
                rep(i * 2, "working")
                time.sleep(0.05)
            return {"done": True}

        j2 = jq.submit("test_slow", {}, _slow)
        time.sleep(0.08)
        jq.cancel(j2["id"])
        time.sleep(0.15)
        assert jq.get_job(j2["id"])["status"] == "cancelled"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_determinism_and_perf_budget() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_det_"))
    try:
        t0 = time.perf_counter()
        a = generate_from_prompt("tactical shotgun", mode="model_3d", seed=777, bake_pbr=False, output_root=tmp / "r1")
        elapsed = time.perf_counter() - t0
        b = generate_from_prompt("tactical shotgun", mode="model_3d", seed=777, bake_pbr=False, output_root=tmp / "r2")
        ha = hashlib.sha256((tmp / "r1" / a["id"] / a["files"]["glb"]).read_bytes()).hexdigest()
        hb = hashlib.sha256((tmp / "r2" / b["id"] / b["files"]["glb"]).read_bytes()).hexdigest()
        assert ha == hb, "Same prompt + seed must produce identical GLB bytes!"
        assert elapsed < 5.0, f"Procedural 3D generation exceeded 5s perf budget: {elapsed:.2f}s"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_modular_ui_static_assets()
    print("[PASS] #1 Modular UI Split (CSS + JS ES modules + Splitters + Job Bar)")
    test_security_path_traversal_and_auth()
    print("[PASS] #19 Security, Path Traversal, Subprocess Sandbox & Optional Auth Token")
    test_sqlite_asset_library_and_duplicate()
    print("[PASS] #14 SQLite Asset Library Search, Duplicate, Dedupe & Rebuild")
    test_async_job_queue_and_cancel()
    print("[PASS] #18 Persistent Async Job Queue, Progress & Cancellation")
    test_determinism_and_perf_budget()
    print("[PASS] #20 Same-Seed Byte-Hash Determinism & Performance Budget")
    print("\n=== PHASE A VERIFICATION PASSED 100%! ===")
