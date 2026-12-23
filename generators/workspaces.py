"""CodeForge Multi-Workspace Manager — Isolated per-project asset, scene, script, shader, prefab, and level folders.

Default workspace ('default') maps to the original root output/, levels/, and engine/ directories so
existing work is preserved untouched. Every additional workspace gets its own isolated directory tree:
    workspaces/<workspace_id>/
        assets/
        scenes/
        scripts/
        shaders/
        prefabs/
        levels/
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, List, Optional

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
WORKSPACES_ROOT = BASE_DIR / "workspaces"
REGISTRY_PATH = BASE_DIR / "workspaces.json"
_INITIAL_OUTPUT_DIR = Path(os.environ.get("CODEFORGE_OUTPUT_DIR") or (BASE_DIR / "output"))
_INITIAL_LEVELS_DIR = Path(os.environ.get("CODEFORGE_LEVELS_DIR") or (BASE_DIR / "levels"))


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return (s[:40] or "workspace")


def _default_registry() -> Dict[str, Any]:
    return {
        "active_workspace": "default",
        "workspaces": {
            "default": {
                "id": "default",
                "name": "Default Studio",
                "description": "Primary CodeForge workspace (output/, levels/, engine/)",
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
                "builtin": True,
            }
        },
    }


def load_workspaces() -> Dict[str, Any]:
    if not REGISTRY_PATH.exists():
        data = _default_registry()
        save_workspaces(data)
        return data
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        if "workspaces" not in data or "default" not in data["workspaces"]:
            data.setdefault("workspaces", {})["default"] = _default_registry()["workspaces"]["default"]
        if data.get("active_workspace") not in data["workspaces"]:
            data["active_workspace"] = "default"
        return data
    except Exception:
        return _default_registry()


def save_workspaces(data: Dict[str, Any]) -> None:
    REGISTRY_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


# Lets one call (a script, a test, a background Copilot run) work in a workspace without changing the
# active workspace the Studio window is using.
_WORKSPACE_OVERRIDE: ContextVar[Optional[str]] = ContextVar("codeforge_workspace_override", default=None)


@contextmanager
def use_workspace(workspace_id: str):
    token = _WORKSPACE_OVERRIDE.set(workspace_id)
    try:
        yield
    finally:
        _WORKSPACE_OVERRIDE.reset(token)


def pinned_workspace() -> Optional[str]:
    """The workspace a use_workspace() block fixed for this call, or None."""
    return _WORKSPACE_OVERRIDE.get()


def get_workspace_paths(workspace_id: Optional[str] = None) -> Dict[str, Path]:
    """Return resolved folder paths for the given (or currently active) workspace."""
    reg = load_workspaces()
    wid = workspace_id or _WORKSPACE_OVERRIDE.get() or reg.get("active_workspace") or "default"
    if wid not in reg["workspaces"]:
        wid = "default"

    if wid == "default":
        out_root = _INITIAL_OUTPUT_DIR
        lvl_root = _INITIAL_LEVELS_DIR
        eng_root = BASE_DIR / "engine"
        paths = {
            "root": BASE_DIR,
            "assets": out_root,
            "scenes": eng_root / "scenes",
            "scripts": eng_root / "scripts",
            "shaders": eng_root / "assets" / "shaders",
            "prefabs": eng_root / "prefabs",
            "levels": lvl_root,
        }
    else:
        wroot = WORKSPACES_ROOT / wid
        paths = {
            "root": wroot,
            "assets": wroot / "assets",
            "scenes": wroot / "scenes",
            "scripts": wroot / "scripts",
            "shaders": wroot / "shaders",
            "prefabs": wroot / "prefabs",
            "levels": wroot / "levels",
        }
    for k, p in paths.items():
        if k != "root":
            p.mkdir(parents=True, exist_ok=True)
    return paths


def _seed_workspace_starters(paths: Dict[str, Path], ws_name: str) -> None:
    """Seed a brand-new workspace with a clean default scene, starter Lua script, and starter WGSL shader."""
    default_scene = paths["scenes"] / "default_scene.json"
    if not default_scene.exists():
        default_scene.write_text(
            json.dumps(
                {
                    "name": f"{ws_name} — Main Scene",
                    "version": 2,
                    "gravity": [0.0, -9.81, 0.0],
                    "ambient_light": 0.45,
                    "sky_color": [0.07, 0.10, 0.16],
                    "fog_density": 0.0,
                    "fog_color": [0.07, 0.10, 0.16],
                    "lua_scripts": ["scripts/game_rules.lua"],
                    "wgsl_shader": "shaders/codeforge_custom.wgsl",
                    "nav_waypoints": [],
                    "entities": [
                        {
                            "name": "ground",
                            "kind": "box",
                            "visible": True,
                            "position": [0.0, -0.5, 0.0],
                            "rotation": [0.0, 0.0, 0.0],
                            "scale": [32.0, 1.0, 32.0],
                            "color": [0.18, 0.21, 0.25, 1.0],
                            "physics": "static",
                            "shader": "standard",
                        },
                        {
                            "name": "player_spawn",
                            "kind": "player",
                            "visible": True,
                            "position": [0.0, 1.7, 6.0],
                            "rotation": [0.0, 0.0, 0.0],
                            "scale": [1.0, 1.0, 1.0],
                            "physics": "character",
                        },
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    starter_lua = paths["scripts"] / "game_rules.lua"
    if not starter_lua.exists():
        starter_lua.write_text(
            f"-- {ws_name} — Luau Gameplay Rules\n"
            "function on_start()\n"
            f'    cf.log("[Lua] {ws_name} started!")\n'
            "end\n\n"
            "function on_update(dt)\n"
            "end\n",
            encoding="utf-8",
        )
    starter_wgsl = paths["shaders"] / "energy_shield.wgsl"
    if not starter_wgsl.exists():
        src = BASE_DIR / "engine" / "assets" / "shaders" / "energy_shield.wgsl"
        if src.exists():
            shutil.copy2(src, starter_wgsl)


def list_workspaces_detailed() -> Dict[str, Any]:
    reg = load_workspaces()
    out: List[Dict[str, Any]] = []
    for wid, meta in reg["workspaces"].items():
        paths = get_workspace_paths(wid)
        asset_cnt = sum(1 for d in paths["assets"].iterdir() if d.is_dir() and (d / "recipe.json").exists()) if paths["assets"].exists() else 0
        scene_cnt = len(list(paths["scenes"].glob("*.json"))) if paths["scenes"].exists() else 0
        out.append({
            **meta,
            "active": wid == reg["active_workspace"],
            "asset_count": asset_cnt,
            "scene_count": scene_cnt,
            "paths": {k: str(v) for k, v in paths.items()},
        })
    return {"active_workspace": reg["active_workspace"], "workspaces": out}


def create_workspace(name: str, description: str = "") -> Dict[str, Any]:
    reg = load_workspaces()
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Workspace name cannot be empty.")
    base_id = _slugify(clean_name)
    wid = base_id
    i = 2
    while wid in reg["workspaces"]:
        wid = f"{base_id}_{i}"
        i += 1
    reg["workspaces"][wid] = {
        "id": wid,
        "name": clean_name,
        "description": (description or "").strip(),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
        "builtin": False,
    }
    reg["active_workspace"] = wid
    save_workspaces(reg)
    paths = get_workspace_paths(wid)
    _seed_workspace_starters(paths, clean_name)
    return {"ok": True, "workspace": reg["workspaces"][wid], "paths": {k: str(v) for k, v in paths.items()}}


def rename_workspace(workspace_id: str, new_name: str) -> Dict[str, Any]:
    reg = load_workspaces()
    if workspace_id not in reg["workspaces"]:
        raise FileNotFoundError(f"Workspace not found: {workspace_id}")
    clean_name = (new_name or "").strip()
    if not clean_name:
        raise ValueError("New workspace name cannot be empty.")
    reg["workspaces"][workspace_id]["name"] = clean_name
    save_workspaces(reg)
    return {"ok": True, "workspace": reg["workspaces"][workspace_id]}


def select_workspace(workspace_id: str) -> Dict[str, Any]:
    reg = load_workspaces()
    if workspace_id not in reg["workspaces"]:
        raise FileNotFoundError(f"Workspace not found: {workspace_id}")
    reg["active_workspace"] = workspace_id
    save_workspaces(reg)
    paths = get_workspace_paths(workspace_id)
    return {"ok": True, "active_workspace": workspace_id, "workspace": reg["workspaces"][workspace_id], "paths": {k: str(v) for k, v in paths.items()}}


def remove_workspace(workspace_id: str, delete_files: bool = False) -> Dict[str, Any]:
    reg = load_workspaces()
    if workspace_id == "default":
        raise ValueError("Cannot remove the built-in Default Studio workspace.")
    if workspace_id not in reg["workspaces"]:
        raise FileNotFoundError(f"Workspace not found: {workspace_id}")
    removed = reg["workspaces"].pop(workspace_id)
    if reg.get("active_workspace") == workspace_id:
        reg["active_workspace"] = "default"
    save_workspaces(reg)
    wdir = WORKSPACES_ROOT / workspace_id
    if delete_files and wdir.exists():
        shutil.rmtree(wdir, ignore_errors=True)
    return {"ok": True, "removed": removed, "active_workspace": reg["active_workspace"], "deleted_files": delete_files}
