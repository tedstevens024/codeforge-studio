"""Commercial Studio Management:
  - #10 Style Bible / Palette Lock per project
  - #18 Batch "Asset Pack" presets
  - #20 Non-Destructive Version History (snapshot / list / restore)
  - #21 Project Workspaces, Tags, Favorites, Search, Batch ZIP export
  - #23 Engine Export Plugins (Raw, Godot, Unity, Unreal, Three.js)
  - #25 Shareable .codeforge Recipe Import/Export
"""

from __future__ import annotations

import json
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
PROJECTS_PATH = BASE_DIR / "projects.json"
from .security import get_output_dir  # honours CODEFORGE_OUTPUT_DIR
OUTPUT_DIR = get_output_dir()

BATCH_PACK_PRESETS: Dict[str, List[Dict[str, str]]] = {
    "WWII Bunker Pack": [
        {"prompt": "bunker concrete cracked wall PBR 512", "mode": "texture_2d"},
        {"prompt": "rusty bloody industrial metal floor plate PBR 512", "mode": "texture_2d"},
        {"prompt": "tactical silenced pistol 3d", "mode": "model_3d"},
        {"prompt": "explosive red hazard oil barrel 3d", "mode": "model_3d"},
        {"prompt": "wooden supply crate 3d", "mode": "model_3d"},
        {"prompt": "heavy toxic zombie brute 3d", "mode": "model_3d"},
    ],
    "Sci-Fi Corridor Pack": [
        {"prompt": "neon cyan scifi hull panel wall PBR 512", "mode": "texture_2d"},
        {"prompt": "dark industrial metal floor plate PBR 512", "mode": "texture_2d"},
        {"prompt": "neon plasma rifle 3d", "mode": "model_3d"},
        {"prompt": "combat robot mech 3d", "mode": "model_3d"},
        {"prompt": "sentry turret 3d", "mode": "model_3d"},
        {"prompt": "neon cyan tactical crosshair reticle 256", "mode": "sprite_2d"},
    ],
    "Dungeon RPG Pack": [
        {"prompt": "mossy cracked stone blocks wall PBR 512", "mode": "texture_2d"},
        {"prompt": "aged wood planks floor PBR 512", "mode": "texture_2d"},
        {"prompt": "iron medieval sword 3d", "mode": "model_3d"},
        {"prompt": "mossy stone tombstone 3d", "mode": "model_3d"},
        {"prompt": "glowing green health potion sprite 256", "mode": "sprite_2d"},
        {"prompt": "pixel art gem crystal pickup 64x64", "mode": "sprite_2d"},
    ],
}


# ---------------------------------------------------------------------------
# #21 & #10 Project Workspaces & Style Bible
# ---------------------------------------------------------------------------

def load_projects() -> Dict[str, Any]:
    if PROJECTS_PATH.exists():
        try:
            return json.loads(PROJECTS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    default = {
        "active_project": "default",
        "projects": {
            "default": {
                "name": "Default Workspace",
                "style_bible": {
                    "enabled": False,
                    "art_style": "gritty realistic PS3",
                    "palette": ["#687078", "#8e4034", "#d6a428"],
                    "pixel_density": "512px",
                    "notes": "Consistent gritty lighting and weathered metallic wear.",
                },
            }
        },
    }
    PROJECTS_PATH.write_text(json.dumps(default, indent=2), encoding="utf-8")
    return default


def save_projects(data: Dict[str, Any]) -> Dict[str, Any]:
    PROJECTS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def create_or_update_project(project_id: str, name: str, style_bible: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = load_projects()
    pid = "".join(c if c.isalnum() or c == "_" else "_" for c in project_id.lower()).strip("_") or "project"
    existing = data["projects"].get(pid, {"name": name, "style_bible": {"enabled": False, "art_style": "", "palette": [], "notes": ""}})
    existing["name"] = name or existing["name"]
    if style_bible is not None:
        existing["style_bible"] = style_bible
    data["projects"][pid] = existing
    data["active_project"] = pid
    return save_projects(data)


# ---------------------------------------------------------------------------
# #20 Non-Destructive Version History
# ---------------------------------------------------------------------------

def snapshot_asset_version(asset_dir: Path, label: str = "edit") -> str:
    hist_dir = asset_dir / "history"
    hist_dir.mkdir(exist_ok=True)
    ver_id = f"v_{time.strftime('%Y%m%d_%H%M%S', time.localtime(time.time()))}_{label}"
    snap_dir = hist_dir / ver_id
    snap_dir.mkdir(exist_ok=True)
    for item in asset_dir.iterdir():
        if item.is_file():
            shutil.copy2(item, snap_dir / item.name)
    return ver_id


def list_asset_versions(asset_dir: Path) -> List[str]:
    hist_dir = asset_dir / "history"
    if not hist_dir.exists():
        return []
    return sorted([d.name for d in hist_dir.iterdir() if d.is_dir()], reverse=True)


def restore_asset_version(asset_dir: Path, ver_id: str) -> Dict[str, Any]:
    snap_dir = asset_dir / "history" / ver_id
    if not snap_dir.exists():
        raise FileNotFoundError(f"Version not found: {ver_id}")
    snapshot_asset_version(asset_dir, label="before_restore")
    for item in snap_dir.iterdir():
        if item.is_file():
            shutil.copy2(item, asset_dir / item.name)
    return json.loads((asset_dir / "recipe.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# #23 Engine Export Plugins (Raw, Godot, Unity, Unreal, Three.js)
# ---------------------------------------------------------------------------

def export_with_engine_preset(
    asset_dir: Path,
    manifest: Dict[str, Any],
    dest_folder: Path,
    engine_preset: str = "raw",  # "raw" | "godot" | "unity" | "unreal" | "threejs"
) -> Dict[str, Any]:
    """Export an asset into ANY chosen folder with optional engine-specific helper files."""
    dest_dir = Path(dest_folder)
    dest_dir.mkdir(parents=True, exist_ok=True)
    spec = manifest["spec"]
    slug = spec["filename_slug"]
    copied: List[str] = []

    def _copy(fname: str) -> None:
        src = asset_dir / fname
        if src.exists():
            dst = dest_dir / fname
            shutil.copy2(src, dst)
            copied.append(str(dst))

    cat = spec["category"]
    files = manifest.get("files", {})

    if cat == "model_3d":
        glb_key = "animated_glb" if "animated_glb" in files else "glb"
        _copy(files[glb_key])
        for opt in ("lod1", "lod2", "collision", "fbx", "physics_json", "anim_events", "state_machine", "multidir_sheet", "multidir_gif"):
            if opt in files:
                _copy(files[opt])
        for k, fn in files.items():
            if k.startswith("sfx_"):
                _copy(fn)
    elif cat == "texture_2d":
        if engine_preset == "unity":
            for k in ("diff", "nor", "unity_maskmap", "ao"):
                if k in files:
                    _copy(files[k])
        elif engine_preset == "unreal":
            for k in ("diff", "nor_dx", "orm"):
                if k in files:
                    _copy(files[k])
        else:
            for k in ("diff", "nor", "rough", "bump", "ao", "orm"):
                if k in files:
                    _copy(files[k])
    elif cat == "audio_sfx":
        if "audio" in files:
            _copy(files["audio"])
    else:
        for k, fn in files.items():
            if k in ("sprite", "normal_2d", "tileset_json", "tmx_level", "vfx_gif", "vfx_sheet", "physics_json", "anim_events", "state_machine") or k.startswith("layer_") or k.startswith("sfx_"):
                _copy(fn)
        for anim in manifest.get("animations", []):
            for k in ("sheet_file", "gif_file"):
                if k in anim:
                    _copy(anim[k])

    # #13 Engine-Native Export Helpers (Godot .tscn/.tres, Unity .meta/prefab, Three.js .mjs loader, Unreal guide)
    if engine_preset == "godot":
        if cat == "texture_2d":
            tres = (
                '[gd_resource type="StandardMaterial3D" format=3]\n\n'
                f'[resource]\nresource_name = "{slug}"\n'
                f'; Assign {files.get("diff", "")} to albedo_texture and {files.get("nor", "")} to normal_texture\n'
                'normal_enabled = true\n'
            )
            tp = dest_dir / f"{slug}.tres"
            tp.write_text(tres, encoding="utf-8")
            copied.append(str(tp))
        elif cat == "model_3d":
            glb_fn = files.get("animated_glb") or files.get("glb", f"{slug}.glb")
            ptype = (manifest.get("physics") or {}).get("physics_type", "")
            root_type = "VehicleBody3D" if ptype == "vehicle_raycast" else ("CharacterBody3D" if ptype == "character_controller" else "RigidBody3D")
            tscn = (
                '[gd_scene load_steps=2 format=3]\n\n'
                f'[ext_resource type="PackedScene" path="res://{glb_fn}" id="1"]\n\n'
                f'[node name="{slug}" type="{root_type}"]\n\n'
                '[node name="Model" parent="." instance=ExtResource("1")]\n'
            )
            sp = dest_dir / f"{slug}.tscn"
            sp.write_text(tscn, encoding="utf-8")
            copied.append(str(sp))
    elif engine_preset == "unity":
        import hashlib
        for cp in list(copied):
            p = Path(cp)
            guid = hashlib.md5(p.name.encode("utf-8")).hexdigest()
            meta_p = Path(str(p) + ".meta")
            meta_p.write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
            copied.append(str(meta_p))
        u_setup = {"engine": "unity", "asset": slug, "category": cat, "files": [Path(x).name for x in copied if not x.endswith(".meta")], "physics": manifest.get("physics")}
        up = dest_dir / f"{slug}_unity_setup.json"
        up.write_text(json.dumps(u_setup, indent=2), encoding="utf-8")
        copied.append(str(up))
    elif engine_preset == "unreal":
        guide = (
            f"Unreal Engine 5 Import Guide for {slug}\n"
            f"1. Drag {files.get('animated_glb') or files.get('glb') or files.get('diff', '')} into Content Browser (glTF/Interchange).\n"
            f"2. DirectX Normal Map: {files.get('nor_dx', 'embedded in GLB')} | ORM Packed: {files.get('orm', 'embedded in GLB')}\n"
            f"3. Physics JSON: {files.get('physics_json', 'N/A')} | Anim SFX Events: {files.get('anim_events', 'N/A')}\n"
        )
        gp = dest_dir / f"{slug}_unreal_import.txt"
        gp.write_text(guide, encoding="utf-8")
        copied.append(str(gp))
    elif engine_preset == "threejs":
        glb_fn = files.get("animated_glb") or files.get("glb", "")
        meta = {
            "engine": "threejs",
            "asset": slug,
            "category": cat,
            "files": [Path(p).name for p in copied],
            "animations": [a.get("name") for a in manifest.get("animations", [])],
            "physics_json": files.get("physics_json"),
            "anim_events": files.get("anim_events"),
        }
        mp = dest_dir / f"{slug}_threejs.json"
        mp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        copied.append(str(mp))
        if glb_fn:
            loader_mjs = (
                "import * as THREE from 'three';\n"
                "import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';\n\n"
                f"export async function load_{slug.replace('-', '_')}(baseUrl = '.') {{\n"
                f"  const gltf = await new GLTFLoader().loadAsync(`${{baseUrl}}/{glb_fn}`);\n"
                "  const mixer = new THREE.AnimationMixer(gltf.scene);\n"
                "  const actions = Object.fromEntries(gltf.animations.map(c => [c.name, mixer.clipAction(c)]));\n"
                "  return { scene: gltf.scene, mixer, actions, animations: gltf.animations };\n"
                "}\n"
            )
            lp = dest_dir / f"{slug}_loader.mjs"
            lp.write_text(loader_mjs, encoding="utf-8")
            copied.append(str(lp))

    return {"dest_dir": str(dest_dir), "engine_preset": engine_preset, "copied_files": copied}


# ---------------------------------------------------------------------------
# #21 Batch ZIP Export & #25 Shareable .codeforge Recipe Import/Export
# ---------------------------------------------------------------------------

def create_batch_zip(asset_ids: List[str], out_zip: Path, output_root: Path = OUTPUT_DIR) -> Path:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for aid in asset_ids:
            adir = output_root / aid
            if not adir.exists():
                continue
            for f in adir.iterdir():
                if f.is_file():
                    zf.write(f, arcname=f"{aid}/{f.name}")
    return out_zip


def export_codeforge_recipe(asset_dir: Path, manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Create a tiny portable v2 .codeforge recipe JSON anyone can share, validate, and regenerate."""
    spec = manifest.get("spec", {})
    seed = manifest.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        seed = spec.get("seed", 0) if isinstance(spec.get("seed"), int) and not isinstance(spec.get("seed"), bool) else 0
    return {
        "format": "codeforge-recipe-v2",
        "version": 2,
        "seed": seed,
        "parent_recipe": manifest.get("parent_recipe"),
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
        "spec": spec,
        "engine": manifest.get("engine", "procedural"),
        "generated_code": manifest.get("generated_code"),
        "rig": manifest.get("rig"),
        "animations": [a.get("animation") for a in manifest.get("animations", []) if a.get("animation")],
        "physics": manifest.get("physics"),
    }
