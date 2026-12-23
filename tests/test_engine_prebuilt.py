"""Phase 3 guard: prebuilt-binary lookup, toolchain-free export, and the release workflow.

Run with: python -m pytest tests/test_engine_prebuilt.py -q
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generators import engine_bridge  # noqa: E402

BIN_NAME = engine_bridge.engine_binary_name()
WORKFLOW = ROOT / ".github" / "workflows" / "release-engine.yml"
PREBUILT_README = ROOT / "engine" / "PREBUILT_README.txt"


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture()
def fake_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An isolated engine/ folder; CODEFORGE_ENGINE_BIN is unset unless a test sets it."""
    eng = tmp_path / "engine"
    eng.mkdir()
    monkeypatch.setattr(engine_bridge, "ENGINE_DIR", eng)
    monkeypatch.delenv(engine_bridge.ENGINE_BIN_ENV, raising=False)
    monkeypatch.setattr(engine_bridge, "_RUNNING_PROC", None)
    return eng


@pytest.fixture()
def isolated_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch workspace so export never touches the real workspace registry."""
    ws = tmp_path / "workspace"
    dirs = {
        "root": ws,
        "assets": ws / "assets",
        "scenes": ws / "scenes",
        "scripts": ws / "scripts",
        "shaders": ws / "assets" / "shaders",
        "prefabs": ws / "prefabs",
        "levels": ws / "levels",
    }
    for key in ("assets", "scenes", "scripts", "shaders", "prefabs", "levels"):
        dirs[key].mkdir(parents=True, exist_ok=True)
    _write(dirs["scenes"] / "wave.json", json.dumps({"version": 3, "entities": []}).encode())
    _write(dirs["scripts"] / "game_rules.lua", b"function on_start() end\n")
    _write(dirs["shaders"] / "fx.wgsl", b"// workspace shader\n")
    monkeypatch.setattr(engine_bridge, "_active_paths", lambda: dirs)
    monkeypatch.setattr(engine_bridge, "SHADERS_DIR", dirs["shaders"])
    monkeypatch.setattr(engine_bridge, "MODELS_DIR", ws / "engine_models")
    return ws


def _forbid_toolchain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if anything tries to shell out to cargo/rustup during export."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)

    def _boom(*args, **kwargs):
        raise AssertionError(f"no toolchain process may be spawned: {args!r}")

    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(subprocess, "Popen", _boom)


# ---------- binary lookup ----------


def test_prebuilt_binary_wins_over_cargo_target(fake_engine: Path) -> None:
    rel = _write(fake_engine / "target" / "release" / BIN_NAME, b"release")
    dbg = _write(fake_engine / "target" / "debug" / BIN_NAME, b"debug")
    now = time.time()
    os.utime(rel, (now + 600, now + 600))
    os.utime(dbg, (now, now))
    assert engine_bridge.get_engine_binary() == rel

    prebuilt = _write(fake_engine / BIN_NAME, b"prebuilt")
    assert engine_bridge.get_engine_binary() == prebuilt

    prebuilt.unlink()
    in_bin = _write(fake_engine / "bin" / BIN_NAME, b"bin")
    assert engine_bridge.get_engine_binary() == in_bin

    in_bin.unlink()
    in_prebuilt = _write(fake_engine / "prebuilt" / BIN_NAME, b"prebuilt-dir")
    assert engine_bridge.get_engine_binary() == in_prebuilt


def test_cargo_target_fallback_prefers_newer_debug(fake_engine: Path) -> None:
    assert engine_bridge.get_engine_binary() is None
    rel = _write(fake_engine / "target" / "release" / BIN_NAME, b"release")
    assert engine_bridge.get_engine_binary() == rel
    dbg = _write(fake_engine / "target" / "debug" / BIN_NAME, b"debug")
    # A debug build within a minute of release does not hide the optimised build.
    assert engine_bridge.get_engine_binary() == rel
    old = time.time() - 600
    os.utime(rel, (old, old))
    assert engine_bridge.get_engine_binary() == dbg


def test_engine_bin_env_accepts_file_folder_and_quotes(
    fake_engine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = _write(tmp_path / "downloads" / BIN_NAME, b"custom")
    monkeypatch.setenv(engine_bridge.ENGINE_BIN_ENV, str(custom))
    assert engine_bridge.get_engine_binary() == custom

    quoted = f'"{custom}"'
    monkeypatch.setenv(engine_bridge.ENGINE_BIN_ENV, quoted)
    assert engine_bridge.get_engine_binary() == custom

    # A folder holding the binary is accepted too.
    folder = tmp_path / "release-folder"
    in_folder = _write(folder / BIN_NAME, b"folder")
    monkeypatch.setenv(engine_bridge.ENGINE_BIN_ENV, str(folder))
    assert engine_bridge.get_engine_binary() == in_folder

    # A stale override never blocks an installed engine/<binary>.
    stale = tmp_path / "missing-engine.exe"
    monkeypatch.setenv(engine_bridge.ENGINE_BIN_ENV, str(stale))
    assert engine_bridge.get_engine_binary() is None
    msg = engine_bridge._engine_binary_missing_message()
    assert "does not point to a file" in msg and str(stale) in msg
    installed = _write(fake_engine / BIN_NAME, b"installed")
    assert engine_bridge.get_engine_binary() == installed


def test_missing_binary_message_is_actionable(fake_engine: Path) -> None:
    assert engine_bridge.get_engine_binary() is None
    msg = engine_bridge._engine_binary_missing_message()
    for needle in (
        "Native engine binary not found",
        "GitHub Releases",
        "CODEFORGE_ENGINE_BIN",
        "cargo build --release",
        BIN_NAME,
    ):
        assert needle in msg, f"{needle!r} missing from: {msg}"


# ---------- export without a Rust toolchain ----------


def test_export_standalone_with_only_prebuilt_binary_needs_no_toolchain(
    fake_engine: Path, isolated_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _forbid_toolchain(monkeypatch)
    payload = b"MZ-prebuilt-engine-bytes"
    prebuilt = _write(fake_engine / BIN_NAME, payload)
    dest = tmp_path / "exported_demo"

    res = engine_bridge.export_standalone_game("wave.json", "demo", str(dest))

    assert res["ok"] is True
    assert Path(res["export_dir"]) == dest.resolve()
    assert (dest / BIN_NAME).read_bytes() == payload
    assert (dest / "scenes" / "wave.json").is_file()
    assert (dest / "scripts" / "game_rules.lua").is_file()
    assert (dest / "assets" / "shaders" / "fx.wgsl").is_file()
    bat = (dest / "PLAY_GAME.bat").read_text(encoding="utf-8")
    assert f'"{BIN_NAME}" --scene "scenes\\wave.json"' in bat
    assert res["launcher"] == str(dest / "PLAY_GAME.bat")

    # The same export works when the binary comes from CODEFORGE_ENGINE_BIN outside engine/.
    prebuilt.unlink()
    elsewhere = _write(tmp_path / "release" / BIN_NAME, payload)
    monkeypatch.setenv(engine_bridge.ENGINE_BIN_ENV, str(elsewhere))
    dest2 = tmp_path / "exported_demo_2"
    res2 = engine_bridge.export_standalone_game("wave.json", "demo2", str(dest2))
    assert res2["ok"] is True
    assert (dest2 / BIN_NAME).read_bytes() == payload


def test_export_without_any_binary_explains_the_fix(
    fake_engine: Path, isolated_workspace: Path, tmp_path: Path
) -> None:
    with pytest.raises(FileNotFoundError) as excinfo:
        engine_bridge.export_standalone_game("wave.json", "demo", str(tmp_path / "exp"))
    msg = str(excinfo.value)
    assert "Native engine binary not found" in msg
    assert "GitHub Releases" in msg and "CODEFORGE_ENGINE_BIN" in msg


def test_launch_native_engine_runs_prebuilt_with_scene_arg(
    fake_engine: Path, isolated_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prebuilt = _write(fake_engine / BIN_NAME, b"bin")
    calls: list[dict] = []

    class FakeProc:
        pid = 4242

        def poll(self):
            return None

        def terminate(self):
            calls.append({"terminated": True})

        def wait(self, timeout=None):
            return 0

    def fake_popen(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return FakeProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    res = engine_bridge.launch_native_engine("wave.json")
    assert res == {"ok": True, "pid": 4242, "scene": "wave.json"}
    assert calls[0]["argv"] == [str(prebuilt), "--scene", str((isolated_workspace / "scenes" / "wave.json"))]
    assert calls[0]["cwd"] == str(fake_engine)


def test_launch_native_engine_missing_binary_message(fake_engine: Path) -> None:
    with pytest.raises(FileNotFoundError) as excinfo:
        engine_bridge.launch_native_engine()
    assert "Native engine binary not found" in str(excinfo.value)


def test_trigger_engine_update_without_cargo_reports_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = dict(engine_bridge._UPDATE_STATE)
    try:
        engine_bridge._UPDATE_STATE.update({"status": "idle", "message": "Ready"})
        monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
        res = engine_bridge.trigger_engine_update()
        assert res["status"] == "error"
        assert "rustup.rs" in res["message"]
        assert "GitHub Releases" in res["message"]
    finally:
        engine_bridge._UPDATE_STATE.clear()
        engine_bridge._UPDATE_STATE.update(saved)


# ---------- release workflow + archive README ----------


def test_release_workflow_builds_both_platforms_and_publishes_archives() -> None:
    yaml = pytest.importorskip("yaml")
    assert WORKFLOW.is_file(), "missing .github/workflows/release-engine.yml"
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # YAML 1.1 parsers read the bare `on:` key as boolean True.
    triggers = doc.get("on") or doc.get(True)
    assert "v*" in triggers["push"]["tags"]
    assert triggers["workflow_dispatch"]["inputs"]["tag"]["required"] is True
    assert doc.get("permissions", {}).get("contents") == "read"

    build = doc["jobs"]["build"]
    matrix = build["strategy"]["matrix"]["include"]
    targets = {row["target"]: row for row in matrix}
    assert set(targets) == {"x86_64-pc-windows-msvc", "x86_64-unknown-linux-gnu"}
    archives = {row["archive"] for row in matrix}
    assert archives == {
        "codeforge-engine-windows-x86_64.zip",
        "codeforge-engine-linux-x86_64.tar.gz",
    }

    steps = build["steps"]
    uses = [s.get("uses", "") for s in steps]
    assert "actions/checkout@v4" in uses
    assert "dtolnay/rust-toolchain@stable" in uses
    assert "Swatinem/rust-cache@v2" in uses
    assert "actions/upload-artifact@v4" in uses
    cache = next(s for s in steps if s.get("uses") == "Swatinem/rust-cache@v2")
    assert cache["with"]["workspaces"] == "engine -> target"
    assert "matrix.target" in str(cache["with"]["key"])

    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    rust_steps = [s for s in steps if "cargo build" in str(s.get("run", ""))]
    assert rust_steps, "workflow must build the engine with cargo"
    assert "--release" in rust_steps[0]["run"] and "--locked" in rust_steps[0]["run"]
    assert "engine/Cargo.toml" in rust_steps[0]["run"]
    assert "--validate-wgsl" in workflow_text
    for pkg in (
        "libasound2-dev",
        "libudev-dev",
        "pkg-config",
        "libx11-dev",
        "libxkbcommon-dev",
        "libwayland-dev",
    ):
        assert pkg in workflow_text, f"Linux apt dependency {pkg} missing"
    assert "apt-get install" in workflow_text

    release = doc["jobs"]["release"]
    assert release["needs"] == "build"
    assert release["permissions"]["contents"] == "write"
    rel_steps = release["steps"]
    rel_uses = [s.get("uses", "") for s in rel_steps]
    assert "actions/download-artifact@v4" in rel_uses
    publish = next(s for s in rel_steps if str(s.get("uses", "")).startswith("softprops/action-gh-release@v2"))
    files = publish["with"]["files"]
    for archive in archives:
        assert archive in files, f"{archive} not attached to the release"
    assert publish["with"]["fail_on_unmatched_files"] is True
    assert "inputs.tag" in str(publish["with"]["tag_name"])
    assert "github.ref_name" in str(publish["with"]["tag_name"])
    assert publish["with"]["target_commitish"] == "${{ github.sha }}"


def test_prebuilt_readme_explains_install_and_env_override() -> None:
    text = PREBUILT_README.read_text(encoding="utf-8")
    for needle in ("CODEFORGE_ENGINE_BIN", "--validate-wgsl", "--scene", "PLAY_GAME.bat", "engine/"):
        assert needle in text, f"{needle!r} missing from engine/PREBUILT_README.txt"
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "PREBUILT_README.txt" in workflow
    assert re.search(r"engine/PREBUILT_README\.txt", workflow)
