"""Advanced Edit Mode Backend — Blank 2D/3D/Tileset creation, 2D Paint Save,
3D Part Editor (select/transform/add primitive/duplicate/mirror/delete/material/sculpt/subdivide),
and 3D Albedo Texture Painting with replayable recipe operations & automatic re-skinning.
"""

from __future__ import annotations

import base64
import io
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .extras_2d import generate_sprite_normal_map
from .mesh_builder import MeshBuilder, MeshPart
from .pipeline import (
    OUTPUT_DIR,
    _load_manifest,
    _save_manifest,
    render_2d_animation,
)
from .projects import snapshot_asset_version
from .recipe_dsl import manifest_recipe_version
from .rig_3d import export_rigged_animated_glb, read_glb_full


def _bump_manifest_version(manifest: Dict[str, Any], parent_id: Optional[str] = None) -> None:
    """Increment the recipe revision and record lineage (in-place edits parent themselves)."""
    manifest["version"] = manifest_recipe_version(manifest) + 1
    manifest["parent_recipe"] = parent_id or manifest.get("id")


# ---------------------------------------------------------------------------
# 1. Start From Scratch: Blank 2D / Blank 3D / Blank Tileset
# ---------------------------------------------------------------------------

def create_blank_asset(
    kind: str = "2d",  # "2d" | "3d" | "tileset"
    name: str = "custom_asset",
    size: int = 256,
    project_id: str = "default",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Create a fresh blank 2D sprite, 3D model, or 2D tileset ready for Advanced Edit Mode."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    slug = "".join(c if c.isalnum() or c == "_" else "_" for c in name.strip().lower()).strip("_") or f"blank_{kind}"
    aid = f"{stamp}_{slug}_blank"
    asset_dir = output_root / aid
    asset_dir.mkdir(parents=True, exist_ok=True)

    if kind == "3d":
        mb = MeshBuilder()
        m_base = mb.add_material("Base", (140, 150, 165), metallic=0.15, roughness=0.65)
        mb.add_box((0.8, 0.8, 0.8), m_base, pos=(0.0, 0.4, 0.0), name="base_cube")
        glb = mb.export_glb(asset_dir / f"{slug}.glb", bake_pbr_textures=False)
        obj = mb.export_obj(asset_dir / f"{slug}.obj")
        prev = mb.render_preview(asset_dir / f"{slug}_preview.png", size=512)
        manifest = {
            "id": aid,
            "project_id": project_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_ms": 10.0,
            "engine": "advanced_edit_3d",
            "spec": {"prompt": f"[Blank 3D] {name}", "category": "model_3d", "archetype": "prop", "filename_slug": slug, "resolution": 512, "seed": 0},
            "files": {"glb": glb.name, "obj": obj.name, "preview": prev.name},
            "preview_file": prev.name,
            "stats": mb.stats(),
            "rig": None,
            "animations": [],
            "edit_ops": [],
            "tags": ["model_3d", "handmade"],
            "favorite": False,
        }
    else:
        sz = max(32, min(1024, int(size or 256)))
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        p = asset_dir / f"{slug}.png"
        img.save(p)
        nor_p = generate_sprite_normal_map(p, asset_dir / f"{slug}_n.png")
        cat = "sprite_2d"
        arch = "tileset" if kind == "tileset" else "custom_2d"
        manifest = {
            "id": aid,
            "project_id": project_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_ms": 5.0,
            "engine": "advanced_edit_2d",
            "spec": {"prompt": f"[Blank {'Tileset' if kind == 'tileset' else '2D'}] {name}", "category": cat, "archetype": arch, "filename_slug": slug, "resolution": sz, "seed": 0, "pixel_art": sz <= 128},
            "files": {"sprite": p.name, "normal_2d": nor_p.name},
            "preview_file": p.name,
            "stats": {"width": sz, "height": sz},
            "rig": None,
            "animations": [],
            "edit_ops": [],
            "tags": [cat, "handmade"],
            "favorite": False,
        }

    _save_manifest(asset_dir, manifest)
    return manifest



# ---------------------------------------------------------------------------
# 2. Save 2D Painted Asset (Overwrite with Undo Snapshot OR Save as New)
# ---------------------------------------------------------------------------

def save_2d_paint_edit(
    asset_id: str,
    image_data_url: str,
    layers_meta: Optional[List[Dict[str, Any]]] = None,
    save_as_new: bool = False,
    new_name: Optional[str] = None,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Decode painted RGBA PNG from the 2D studio, update normal map & animations, and save."""
    if "," in image_data_url:
        b64 = image_data_url.split(",", 1)[1]
    else:
        b64 = image_data_url
    img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")

    src_dir, src_manifest = _load_manifest(asset_id, output_root)
    if save_as_new:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base_slug = src_manifest["spec"].get("filename_slug", "paint")
        slug = "".join(c if c.isalnum() or c == "_" else "_" for c in (new_name or f"{base_slug}_edit").lower()).strip("_") or "paint_edit"
        new_id = f"{stamp}_{slug}_edit"
        asset_dir = output_root / new_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(json.dumps(src_manifest))
        manifest["id"] = new_id
        manifest["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        manifest["spec"]["filename_slug"] = slug
        manifest["spec"]["category"] = "sprite_2d"
        manifest["animations"] = []
        manifest["files"] = {}
        _bump_manifest_version(manifest, parent_id=src_manifest["id"])
    else:
        asset_dir = src_dir
        manifest = src_manifest
        snapshot_asset_version(asset_dir, label="advanced_2d_paint")
        _bump_manifest_version(manifest)
        slug = manifest["spec"].get("filename_slug", "sprite")

    target_file = manifest["files"].get("sprite") or manifest["files"].get("diff") or f"{slug}.png"
    out_p = asset_dir / target_file
    img.save(out_p)
    manifest["files"]["sprite"] = out_p.name
    manifest["preview_file"] = out_p.name
    nor_p = generate_sprite_normal_map(out_p, asset_dir / f"{slug}_n.png")
    manifest["files"]["normal_2d"] = nor_p.name
    manifest.setdefault("stats", {}).update({"width": img.width, "height": img.height})
    if layers_meta is not None:
        # Persist individual layer PNGs (so 2D multi-part rigid rigging & muzzle-flash FX work cleanly!)
        for old_lp in asset_dir.glob("layer_paint_*.png"):
            try:
                old_lp.unlink()
            except Exception:
                pass
        clean_meta: List[Dict[str, Any]] = []
        for idx, lm in enumerate(layers_meta):
            entry = {k: v for k, v in lm.items() if k != "data_url"}
            durl = lm.get("data_url")
            if isinstance(durl, str) and durl:
                lb64 = durl.split(",", 1)[1] if "," in durl else durl
                limg = Image.open(io.BytesIO(base64.b64decode(lb64))).convert("RGBA")
                limg.save(asset_dir / f"layer_paint_{idx}.png")
                entry["file"] = f"layer_paint_{idx}.png"
            clean_meta.append(entry)
        (asset_dir / "_paint_layers.json").write_text(json.dumps(clean_meta, indent=2), encoding="utf-8")
        manifest["has_paint_layers"] = True

    # Re-render existing 2D animations against the updated painted sprite!
    if manifest.get("rig") and manifest.get("animations"):
        for an in manifest["animations"]:
            if isinstance(an.get("animation"), dict):
                meta = render_2d_animation(
                    out_p, manifest["rig"], an["animation"], asset_dir,
                    pixel_art=bool(manifest["spec"].get("pixel_art", False)),
                )
                an["gif_file"] = meta["gif_file"]
                an["sheet_file"] = meta["sheet_file"]

    _save_manifest(asset_dir, manifest)
    return manifest



# ---------------------------------------------------------------------------
# 3. 3D Part Inspector & Replayable Part Editor (Blender-Lite)
# ---------------------------------------------------------------------------

def _glb_to_editable_parts(glb_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    prims, mats, _, _, _ = read_glb_full(glb_path)
    out_mats: List[Dict[str, Any]] = []
    for i, m in enumerate(mats or []):
        pbr = m.get("pbrMetallicRoughness", {})
        bc = pbr.get("baseColorFactor", [0.65, 0.65, 0.65, 1.0])
        em = m.get("emissiveFactor", [0.0, 0.0, 0.0])
        out_mats.append({
            "name": m.get("name", f"mat_{i}"),
            "rgb": [int(round(max(0.0, min(1.0, c)) * 255)) for c in bc[:3]],
            "metallic": float(pbr.get("metallicFactor", 0.15)),
            "roughness": float(pbr.get("roughnessFactor", 0.65)),
            "emissive_rgb": [int(round(max(0.0, min(1.0, c)) * 255)) for c in em[:3]] if any(c > 0.01 for c in em[:3]) else None,
        })
    if not out_mats:
        out_mats.append({"name": "default", "rgb": [150, 155, 165], "metallic": 0.15, "roughness": 0.65, "emissive_rgb": None})

    parts: List[Dict[str, Any]] = []
    for idx, p in enumerate(prims):
        pos = np.asarray(p["positions"], dtype=np.float32).copy()
        nor = np.asarray(p["normals"], dtype=np.float32).copy()
        ind = np.asarray(p["indices"], dtype=np.uint32).copy()
        uvs = np.asarray(p.get("uvs"), dtype=np.float32).copy() if p.get("uvs") is not None else np.zeros((len(pos), 2), dtype=np.float32)
        parts.append({
            "name": p.get("name") or f"part_{idx}",
            "positions": pos,
            "normals": nor,
            "indices": ind,
            "uvs": uvs,
            "material": min(int(p.get("material", 0)), len(out_mats) - 1),
        })
    return parts, out_mats


def list_3d_asset_parts(asset_id: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("Part listing requires a 3D model.")
    glb_p = asset_dir / manifest["files"]["glb"]
    parts, mats = _glb_to_editable_parts(glb_p)
    summary = []
    for idx, p in enumerate(parts):
        pts = p["positions"]
        mn, mx = pts.min(axis=0), pts.max(axis=0)
        ctr = (mn + mx) * 0.5
        sz = mx - mn
        mat = mats[p["material"]]
        summary.append({
            "index": idx,
            "name": p["name"],
            "verts": int(len(pts)),
            "tris": int(len(p["indices"]) // 3),
            "center": [round(float(x), 4) for x in ctr],
            "size": [round(float(x), 4) for x in sz],
            "material": p["material"],
            "rgb": mat["rgb"],
            "metallic": round(mat["metallic"], 3),
            "roughness": round(mat["roughness"], 3),
            "emissive_rgb": mat["emissive_rgb"],
        })
    return {"asset_id": asset_id, "parts": summary, "materials": mats}


def _recompute_normals(pos: np.ndarray, ind: np.ndarray) -> np.ndarray:
    nor = np.zeros_like(pos, dtype=np.float32)
    tris = ind.reshape(-1, 3)
    v0, v1, v2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    np.add.at(nor, tris[:, 0], fn)
    np.add.at(nor, tris[:, 1], fn)
    np.add.at(nor, tris[:, 2], fn)
    lens = np.linalg.norm(nor, axis=1, keepdims=True)
    nor = np.where(lens > 1e-8, nor / np.maximum(lens, 1e-8), np.array([0.0, 1.0, 0.0], dtype=np.float32))
    return nor.astype(np.float32)


def _build_primitive_part(kind: str, name: str, mat_idx: int, pos=(0, 0.5, 0), size=(0.35, 0.35, 0.35)) -> Dict[str, Any]:
    mb = MeshBuilder()
    m = mb.add_material("tmp", (160, 165, 175))
    sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
    px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
    if kind == "cylinder":
        mb.add_cylinder(sx * 0.5, sx * 0.5, sy, m, segments=18, pos=(px, py, pz), name=name)
    elif kind == "cone":
        mb.add_cylinder(0.004, sx * 0.5, sy, m, segments=18, pos=(px, py, pz), name=name)
    elif kind == "sphere":
        mb.add_sphere(sx * 0.5, m, rings=12, sectors=18, pos=(px, py, pz), scale=(1.0, sy / max(sx, 1e-4), sz / max(sx, 1e-4)), name=name)
    elif kind == "plane":
        mb.add_box((sx, 0.02, sz), m, pos=(px, py, pz), name=name)
    elif kind == "torus":
        # Approximate torus with a 16-segment ring of lathe/cylinders
        R, r = sx * 0.42, max(0.03, sy * 0.18)
        prof = [(R + r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 13)]
        mb.add_lathe(prof, m, segments=20, pos=(px, py, pz), name=name)
    else:
        mb.add_box((sx, sy, sz), m, pos=(px, py, pz), name=name)
    p = mb.parts[0]
    return {
        "name": name,
        "positions": np.asarray(p.positions, dtype=np.float32).copy(),
        "normals": np.asarray(p.normals, dtype=np.float32).copy(),
        "indices": np.asarray(p.indices, dtype=np.uint32).copy(),
        "uvs": np.asarray(p.uvs, dtype=np.float32).copy(),
        "material": mat_idx,
    }


def _apply_one_3d_op(parts: List[Dict[str, Any]], mats: List[Dict[str, Any]], op: Dict[str, Any]) -> None:
    kind = str(op.get("op", "")).strip().lower()
    idx = int(op.get("part_index", 0)) if op.get("part_index") is not None else 0

    if kind == "add_primitive":
        prim_type = str(op.get("primitive", "box")).lower()
        name = str(op.get("name") or f"{prim_type}_{len(parts) + 1}")
        rgb = op.get("rgb", [160, 168, 180])
        mats.append({
            "name": f"mat_{name}",
            "rgb": [int(c) for c in rgb[:3]],
            "metallic": float(op.get("metallic", 0.2)),
            "roughness": float(op.get("roughness", 0.55)),
            "emissive_rgb": op.get("emissive_rgb"),
        })
        parts.append(_build_primitive_part(prim_type, name, len(mats) - 1, pos=op.get("pos", (0, 0.5, 0)), size=op.get("size", (0.35, 0.35, 0.35))))
        return

    if kind == "resize_all":
        factor = max(0.1, min(10.0, float(op.get("scale", 1.0))))
        for p in parts:
            p["positions"] = (p["positions"] * factor).astype(np.float32)
        return

    if not (0 <= idx < len(parts)):
        raise ValueError(f"Part index {idx} out of range (0..{len(parts)-1}).")

    part = parts[idx]

    if kind == "delete":
        if len(parts) <= 1:
            raise ValueError("Cannot delete the last remaining part.")
        parts.pop(idx)
    elif kind == "duplicate":
        off = np.array(op.get("offset", [0.15, 0.0, 0.0]), dtype=np.float32)
        mats.append(dict(mats[part["material"]], name=f"mat_{part['name']}_copy_{len(mats)}"))
        dup = {
            "name": str(op.get("name") or f"{part['name']}_copy"),
            "positions": (part["positions"] + off).astype(np.float32),
            "normals": part["normals"].copy(),
            "indices": part["indices"].copy(),
            "uvs": part["uvs"].copy(),
            "material": len(mats) - 1,
        }
        parts.append(dup)
    elif kind == "mirror":
        axis = {"x": 0, "y": 1, "z": 2}.get(str(op.get("axis", "x")).lower(), 0)
        m_pos = part["positions"].copy()
        m_pos[:, axis] *= -1.0
        m_ind = part["indices"].reshape(-1, 3)[:, ::-1].reshape(-1).copy()
        mats.append(dict(mats[part["material"]], name=f"mat_{part['name']}_mir_{len(mats)}"))
        parts.append({
            "name": str(op.get("name") or f"{part['name']}_mir"),
            "positions": m_pos,
            "normals": _recompute_normals(m_pos, m_ind),
            "indices": m_ind,
            "uvs": part["uvs"].copy(),
            "material": len(mats) - 1,
        })
    elif kind == "transform":
        pts = part["positions"].copy()
        ctr = (pts.min(axis=0) + pts.max(axis=0)) * 0.5
        rel = pts - ctr
        sc = np.array(op.get("scale", [1.0, 1.0, 1.0]), dtype=np.float32)
        rel *= sc
        rot_deg = op.get("rot", [0.0, 0.0, 0.0])
        if any(abs(float(r)) > 1e-4 for r in rot_deg):
            rx, ry, rz = [math.radians(float(r)) for r in rot_deg]
            cx, sx = math.cos(rx), math.sin(rx)
            cy, sy = math.cos(ry), math.sin(ry)
            cz, sz = math.cos(rz), math.sin(rz)
            Rx = np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]], dtype=np.float32)
            Ry = np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]], dtype=np.float32)
            Rz = np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]], dtype=np.float32)
            R = Rz @ Ry @ Rx
            rel = rel @ R.T
        delta = np.array(op.get("pos", [0.0, 0.0, 0.0]), dtype=np.float32)
        part["positions"] = (rel + ctr + delta).astype(np.float32)
        part["normals"] = _recompute_normals(part["positions"], part["indices"])
    elif kind == "set_material":
        # Give this part its own dedicated material so edits don't bleed into unrelated parts
        cur = mats[part["material"]]
        new_mat = {
            "name": f"mat_{part['name']}_{len(mats)}",
            "rgb": [int(c) for c in (op.get("rgb") or cur["rgb"])[:3]],
            "metallic": float(op.get("metallic", cur["metallic"])),
            "roughness": float(op.get("roughness", cur["roughness"])),
            "emissive_rgb": op.get("emissive_rgb", cur["emissive_rgb"]),
        }
        mats.append(new_mat)
        part["material"] = len(mats) - 1
    elif kind == "sculpt_inflate":
        amt = float(op.get("amount", 0.03))
        part["positions"] = (part["positions"] + part["normals"] * amt).astype(np.float32)
        part["normals"] = _recompute_normals(part["positions"], part["indices"])
    elif kind == "sculpt_smooth":
        # Laplacian vertex smoothing pass
        pts = part["positions"].copy()
        tris = part["indices"].reshape(-1, 3)
        acc = np.zeros_like(pts)
        cnt = np.zeros((len(pts), 1), dtype=np.float32)
        for a, b in ((0, 1), (1, 2), (2, 0)):
            np.add.at(acc, tris[:, a], pts[tris[:, b]])
            np.add.at(acc, tris[:, b], pts[tris[:, a]])
            np.add.at(cnt, tris[:, a], 1.0)
            np.add.at(cnt, tris[:, b], 1.0)
        avg = np.where(cnt > 0, acc / np.maximum(cnt, 1.0), pts)
        strength = max(0.05, min(0.9, float(op.get("strength", 0.35))))
        part["positions"] = (pts * (1.0 - strength) + avg * strength).astype(np.float32)
        part["normals"] = _recompute_normals(part["positions"], part["indices"])
    elif kind == "rename":
        new_n = str(op.get("name", "")).strip()
        if new_n:
            part["name"] = new_n
    else:
        raise ValueError(f"Unknown 3D edit op: {kind}")


def apply_3d_edit_ops(
    asset_id: str,
    ops: List[Dict[str, Any]],
    save_as_new: bool = False,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Apply a batch of 3D part/material/sculpt ops, persist in recipe, re-export GLB/OBJ/preview & re-skin."""
    src_dir, src_manifest = _load_manifest(asset_id, output_root)
    if src_manifest["spec"]["category"] != "model_3d":
        raise ValueError("3D part editing requires a 3D model.")

    glb_src = src_dir / src_manifest["files"]["glb"]
    parts, mats = _glb_to_editable_parts(glb_src)
    for op in ops:
        _apply_one_3d_op(parts, mats, op)

    if save_as_new:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        slug = f"{src_manifest['spec']['filename_slug']}_edit"
        new_id = f"{stamp}_{slug}"
        asset_dir = output_root / new_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(json.dumps(src_manifest))
        manifest["id"] = new_id
        manifest["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        manifest["spec"]["filename_slug"] = slug
        manifest["files"] = {}
        _bump_manifest_version(manifest, parent_id=src_manifest["id"])
    else:
        asset_dir = src_dir
        manifest = src_manifest
        snapshot_asset_version(asset_dir, label="advanced_3d_edit")
        _bump_manifest_version(manifest)
        slug = manifest["spec"]["filename_slug"]

    mb = MeshBuilder()
    for m in mats:
        mb.add_material(
            m["name"],
            tuple(m["rgb"]),
            metallic=m["metallic"],
            roughness=m["roughness"],
            emissive_rgb=tuple(m["emissive_rgb"]) if m.get("emissive_rgb") else None,
        )
    for p in parts:
        mb.parts.append(MeshPart(
            name=p["name"],
            positions=p["positions"],
            normals=p["normals"],
            uvs=p["uvs"],
            indices=p["indices"],
            material_index=p["material"],
        ))

    glb_out = mb.export_glb(asset_dir / f"{slug}.glb", bake_pbr_textures=False)
    obj_out = mb.export_obj(asset_dir / f"{slug}.obj")
    prev_out = mb.render_preview(asset_dir / f"{slug}_preview.png", size=512)
    manifest["files"]["glb"] = glb_out.name
    manifest["files"]["obj"] = obj_out.name
    manifest["files"]["preview"] = prev_out.name
    manifest["preview_file"] = prev_out.name
    manifest["stats"] = mb.stats()
    manifest.setdefault("edit_ops", []).extend(ops)

    # Keep rig & animations working after every 3D edit!
    if manifest.get("rig") and manifest["rig"].get("bones"):
        anim_clips = [a["animation"] for a in manifest.get("animations", []) if isinstance(a.get("animation"), dict)]
        res = export_rigged_animated_glb(glb_out, manifest["rig"], anim_clips, asset_dir / f"{slug}_animated.glb")
        manifest["files"]["animated_glb"] = res["glb_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


def save_3d_glb_bytes(
    asset_id: str,
    glb_bytes: bytes,
    save_as_new: bool = False,
    new_name: Optional[str] = None,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Save a directly sculpted/modeled/painted binary .glb from the interactive Three.js 3D studio."""
    if not glb_bytes or glb_bytes[:4] != b"glTF":
        raise ValueError("Invalid binary GLB payload.")

    src_dir, src_manifest = _load_manifest(asset_id, output_root)
    if save_as_new:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base_slug = src_manifest["spec"].get("filename_slug", "model")
        slug = "".join(c if c.isalnum() or c == "_" else "_" for c in (new_name or f"{base_slug}_sculpt").lower()).strip("_") or "model_sculpt"
        new_id = f"{stamp}_{slug}"
        asset_dir = output_root / new_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(json.dumps(src_manifest))
        manifest["id"] = new_id
        manifest["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        manifest["spec"]["filename_slug"] = slug
        manifest["spec"]["category"] = "model_3d"
        manifest["files"] = {}
        _bump_manifest_version(manifest, parent_id=src_manifest["id"])
    else:
        asset_dir = src_dir
        manifest = src_manifest
        snapshot_asset_version(asset_dir, label="advanced_3d_sculpt")
        _bump_manifest_version(manifest)
        slug = manifest["spec"].get("filename_slug", "model")

    glb_out = asset_dir / f"{slug}.glb"
    glb_out.write_bytes(glb_bytes)

    # Re-render studio preview & compute mesh stats from the saved GLB
    parts, mats = _glb_to_editable_parts(glb_out)
    mb = MeshBuilder()
    for m in mats:
        mb.add_material(
            m["name"],
            tuple(m["rgb"]),
            metallic=m["metallic"],
            roughness=m["roughness"],
            emissive_rgb=tuple(m["emissive_rgb"]) if m.get("emissive_rgb") else None,
        )
    for p in parts:
        mb.parts.append(MeshPart(
            name=p["name"],
            positions=p["positions"],
            normals=p["normals"],
            uvs=p["uvs"],
            indices=p["indices"],
            material_index=p["material"],
        ))
    obj_out = mb.export_obj(asset_dir / f"{slug}.obj")
    prev_out = mb.render_preview(asset_dir / f"{slug}_preview.png", size=512)

    manifest["files"]["glb"] = glb_out.name
    manifest["files"]["obj"] = obj_out.name
    manifest["files"]["preview"] = prev_out.name
    manifest["preview_file"] = prev_out.name
    manifest["stats"] = mb.stats()

    # Automatically re-skin rigged animations onto the newly sculpted/edited mesh!
    if manifest.get("rig") and manifest["rig"].get("bones"):
        anim_clips = [a["animation"] for a in manifest.get("animations", []) if isinstance(a.get("animation"), dict)]
        res = export_rigged_animated_glb(glb_out, manifest["rig"], anim_clips, asset_dir / f"{slug}_animated.glb")
        manifest["files"]["animated_glb"] = res["glb_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------
# 4. AI Assist / Refine While Building From Scratch (2D & 3D)
# ---------------------------------------------------------------------------

def ai_assist_2d_edit(
    asset_id: str,
    image_data_url: str,
    instruction: str,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Let local AI refine/finish a hand-drawn 2D canvas (or add shading/outlines/details if stuck)."""
    from PIL import ImageEnhance, ImageFilter
    from .local_ai import _extract_code_block, chat_completion, check_tiel_status
    from .sandbox import execute_sandboxed

    if "," in image_data_url:
        b64_in = image_data_url.split(",", 1)[1]
    else:
        b64_in = image_data_url
    base_img = Image.open(io.BytesIO(base64.b64decode(b64_in))).convert("RGBA")
    W, H = base_img.size
    used = "procedural-assist"

    if check_tiel_status().get("online"):
        try:
            sys_p = (
                "You are a senior 2D game artist refining a user's hand-drawn RGBA PIL image `base_image` (size W x H). "
                "Write concise Python code (inside ```python ... ```) that starts from `out_image = base_image.copy()` and uses "
                "`Image`, `ImageDraw`, `ImageFilter`, `ImageEnhance`, `np`, `math` to add ONLY the requested detail/shading/part "
                "while preserving the user's existing artwork. Always use 3-tone directional lighting (warm top-left highlight, midtone, "
                "cool shadow + subtle rim light), crisp metallic speculars, subtle surface grain, and selective dark outlines (never flat MS-Paint fills). "
                "Assign the final RGBA PIL Image to `out_image`."
            )
            user_content = [
                {
                    "type": "text",
                    "text": (
                        f"Canvas size: {W}x{H}. User request: {instruction}\n"
                        "Refine or add the requested detail onto `base_image` and assign to `out_image`. Return ONLY ```python ... ```."
                    ),
                },
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_in}"}},
            ]
            reply = chat_completion(sys_p, user_content, temperature=0.3, max_tokens=1600)
            code = _extract_code_block(reply, lang="python")
            if code:
                env = execute_sandboxed(
                    code,
                    {"base_image": base_img.copy(), "out_image": None, "Image": Image, "ImageDraw": __import__("PIL.ImageDraw", fromlist=["ImageDraw"]), "ImageFilter": ImageFilter, "ImageEnhance": ImageEnhance, "np": np, "math": math, "W": W, "H": H},
                )
                cand = env.get("out_image")
                if isinstance(cand, Image.Image):
                    base_img = cand.convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
                    used = "local-ai-vision-assist"
        except Exception:
            pass

    if used == "procedural-assist":
        # Smart local enhancement fallback (clean dark outline + directional cel shading + crisp contrast)
        txt = instruction.lower()
        arr = np.asarray(base_img, dtype=np.float32).copy()
        alpha = arr[..., 3] > 20
        if np.any(alpha):
            # Subtle top-left highlight & bottom-right shadow across painted pixels
            yy, xx = np.mgrid[0:H, 0:W]
            ys, xs = np.where(alpha)
            yn = (yy - ys.min()) / max(1.0, float(ys.max() - ys.min()))
            xn = (xx - xs.min()) / max(1.0, float(xs.max() - xs.min()))
            shade = np.clip(1.16 - 0.28 * (0.55 * yn + 0.45 * xn), 0.78, 1.22)
            for c in range(3):
                arr[..., c] = np.where(alpha, np.clip(arr[..., c] * shade, 0, 255), arr[..., c])
            if any(k in txt for k in ("outline", "crisp", "pixel", "clean", "shade", "polish")):
                grow = alpha.copy()
                grow[1:] |= alpha[:-1]; grow[:-1] |= alpha[1:]
                grow[:, 1:] |= alpha[:, :-1]; grow[:, :-1] |= alpha[:, 1:]
                ring = grow & ~alpha
                arr[ring] = [18, 16, 24, 255]
            base_img = Image.fromarray(arr.astype(np.uint8), "RGBA")
        if "bright" in txt or "glow" in txt:
            base_img = ImageEnhance.Brightness(base_img).enhance(1.15)
        if "sharp" in txt or "detail" in txt:
            base_img = base_img.filter(ImageFilter.SHARPEN)

    buf = io.BytesIO()
    base_img.save(buf, format="PNG")
    out_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    manifest = save_2d_paint_edit(asset_id, out_url, save_as_new=False, output_root=output_root)
    return {"manifest": manifest, "image_data_url": out_url, "engine": used}


def ai_assist_3d_edit(
    asset_id: str,
    instruction: str,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Let local AI add/adjust/polish 3D parts on an in-progress scratch or generated 3D asset."""
    from .local_ai import _extract_json_block, chat_completion, check_tiel_status

    info = list_3d_asset_parts(asset_id, output_root=output_root)
    parts_summary = [{"index": p["index"], "name": p["name"], "center": p["center"], "size": p["size"], "rgb": p["rgb"]} for p in info["parts"]]
    ops: List[Dict[str, Any]] = []
    used = "procedural-assist"

    if check_tiel_status().get("online"):
        try:
            sys_p = (
                "You are a 3D game modeler helping a user finish a 3D asset built from parts. "
                "Return ONLY a JSON array of 1 to 6 part operations. Valid ops:\n"
                "- {\"op\":\"add_primitive\",\"primitive\":\"box|cylinder|cone|sphere|torus|plane\",\"name\":\"...\",\"pos\":[x,y,z],\"size\":[sx,sy,sz],\"rgb\":[R,G,B],\"metallic\":0.2,\"roughness\":0.6}\n"
                "- {\"op\":\"transform\",\"part_index\":0,\"pos\":[dx,dy,dz],\"rot\":[rx,ry,rz],\"scale\":[sx,sy,sz]}\n"
                "- {\"op\":\"set_material\",\"part_index\":0,\"rgb\":[R,G,B],\"metallic\":0.5,\"roughness\":0.3}\n"
                "- {\"op\":\"mirror\",\"part_index\":0,\"axis\":\"x\"}\n"
                "- {\"op\":\"sculpt_smooth\",\"part_index\":0,\"strength\":0.35}\n"
                "Game-Ready Rules: Place new parts 100% FLUSH against existing part bounds (ZERO floating gaps!), use readable value contrast "
                "(avoid muddy near-black), and prefix rigid moving parts with slide_/mag_/trigger_/rifle_/helmet_ so the rigger binds them rigidly! "
                "Return ONLY valid JSON array."
            )
            usr_p = f"Current parts: {json.dumps(parts_summary)}\nUser request: {instruction}\nReturn ONLY compact JSON array."
            reply = chat_completion(sys_p, usr_p, temperature=0.25, max_tokens=900, json_mode=False)
            parsed = _extract_json_block(reply)
            if isinstance(parsed, dict) and isinstance(parsed.get("ops"), list):
                parsed = parsed["ops"]
            if isinstance(parsed, list) and parsed:
                ops = [o for o in parsed if isinstance(o, dict) and o.get("op")]
                if ops:
                    used = "local-ai-3d-assist"
        except Exception:
            pass

    if not ops:
        # Smart procedural fallback based on current bounding box + instruction
        p0 = info["parts"][0]
        cx, cy, cz = p0["center"]
        sx, sy, sz = p0["size"]
        txt = instruction.lower()
        if any(k in txt for k in ("scope", "sight", "optic")):
            ops = [{"op": "add_primitive", "primitive": "cylinder", "name": "ai_scope", "pos": [cx, cy + sy * 0.6, cz], "size": [0.06, 0.22, 0.06], "rgb": [45, 48, 55], "metallic": 0.8, "roughness": 0.3}]
        elif any(k in txt for k in ("spike", "horn", "antenna")):
            ops = [{"op": "add_primitive", "primitive": "cone", "name": "ai_spike", "pos": [cx, cy + sy * 0.65, cz], "size": [0.14, 0.28, 0.14], "rgb": [180, 185, 195], "metallic": 0.75, "roughness": 0.35}]
        elif any(k in txt for k in ("smooth", "organic", "round")):
            ops = [{"op": "sculpt_smooth", "part_index": 0, "strength": 0.4}]
        elif any(k in txt for k in ("gold", "metal", "steel", "red", "blue", "green")):
            rgb = [220, 180, 55] if "gold" in txt else ([200, 45, 45] if "red" in txt else ([55, 130, 220] if "blue" in txt else ([55, 185, 90] if "green" in txt else [165, 172, 182])))
            ops = [{"op": "set_material", "part_index": 0, "rgb": rgb, "metallic": 0.8 if ("gold" in txt or "metal" in txt or "steel" in txt) else 0.2, "roughness": 0.32}]
        else:
            ops = [{"op": "add_primitive", "primitive": "box", "name": "ai_detail_part", "pos": [cx, cy + sy * 0.55, cz], "size": [max(0.12, sx * 0.45), max(0.12, sy * 0.35), max(0.12, sz * 0.45)], "rgb": [140, 155, 175], "metallic": 0.35, "roughness": 0.45}]

    manifest = apply_3d_edit_ops(asset_id, ops, save_as_new=False, output_root=output_root)
    return {"manifest": manifest, "ops_applied": ops, "engine": used}


# ---------------------------------------------------------------------------
# 5. Game-Ready 3D PBR Texture Atlas Baker & Sculpt Base Meshes
# ---------------------------------------------------------------------------

def bake_3d_pbr_atlas(
    asset_id: str,
    ps2_style: bool = True,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Consolidate duplicate flat materials and bake procedural PBR textures (albedo + grain + normal + roughness + AO) into the GLB."""
    src_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("PBR baking requires a 3D model.")
    glb_path = src_dir / manifest["files"]["glb"]
    parts, mats = _glb_to_editable_parts(glb_path)
    snapshot_asset_version(src_dir, label="bake_pbr_atlas")
    _bump_manifest_version(manifest)

    # Deduplicate similar flat materials so draw calls drop from 30-50 down to ~4-10 clean PBR materials
    mb = MeshBuilder()
    mat_remap: Dict[int, int] = {}
    seen_keys: Dict[tuple, int] = {}
    for old_idx, m in enumerate(mats):
        rgb = tuple(int(round(c / 10.0) * 10) for c in m["rgb"])
        met = round(float(m.get("metallic", 0.2)), 1)
        rgh = round(float(m.get("roughness", 0.6)), 1)
        em = tuple(int(round(c / 16.0) * 16) for c in m["emissive_rgb"]) if m.get("emissive_rgb") else None
        key = (rgb, met, rgh, em)
        if key not in seen_keys:
            new_idx = mb.add_material(
                m.get("name") or f"pbr_mat_{len(seen_keys)}",
                tuple(m["rgb"]),
                metallic=float(m.get("metallic", 0.2)),
                roughness=float(m.get("roughness", 0.6)),
                emissive_rgb=tuple(m["emissive_rgb"]) if m.get("emissive_rgb") else None,
            )
            seen_keys[key] = new_idx
        mat_remap[old_idx] = seen_keys[key]

    # Ensure every part has planar/box UVs if missing so PBR textures map cleanly without stretching
    for p in parts:
        uvs = p["uvs"]
        if uvs is None or len(uvs) != len(p["positions"]) or float(np.max(np.abs(uvs))) < 1e-4:
            pos = p["positions"]
            nrm = p["normals"]
            abs_n = np.abs(nrm)
            uv = np.zeros((len(pos), 2), dtype=np.float32)
            # Tri-planar projection based on dominant face normal
            dom_x = (abs_n[:, 0] >= abs_n[:, 1]) & (abs_n[:, 0] >= abs_n[:, 2])
            dom_y = (abs_n[:, 1] > abs_n[:, 0]) & (abs_n[:, 1] >= abs_n[:, 2])
            dom_z = ~(dom_x | dom_y)
            uv[dom_x] = pos[dom_x][:, [2, 1]] * 2.5
            uv[dom_y] = pos[dom_y][:, [0, 2]] * 2.5
            uv[dom_z] = pos[dom_z][:, [0, 1]] * 2.5
            uvs = uv
        mb.parts.append(MeshPart(
            name=p["name"],
            positions=p["positions"],
            normals=p["normals"],
            uvs=uvs,
            indices=p["indices"],
            material_index=mat_remap.get(p["material"], 0),
        ))

    slug = manifest["spec"].get("filename_slug", "model")
    glb_out = mb.export_glb(src_dir / f"{slug}.glb", bake_pbr_textures=True)
    obj_out = mb.export_obj(src_dir / f"{slug}.obj")
    prev_out = mb.render_preview(src_dir / f"{slug}_preview.png", size=512)
    manifest["files"]["glb"] = glb_out.name
    manifest["files"]["obj"] = obj_out.name
    manifest["files"]["preview"] = prev_out.name
    manifest["preview_file"] = prev_out.name
    manifest["stats"] = mb.stats()
    manifest["pbr_baked"] = True

    if manifest.get("rig") and manifest["rig"].get("bones"):
        anim_clips = [a["animation"] for a in manifest.get("animations", []) if isinstance(a.get("animation"), dict)]
        res = export_rigged_animated_glb(glb_out, manifest["rig"], anim_clips, src_dir / f"{slug}_animated.glb")
        manifest["files"]["animated_glb"] = res["glb_file"]

    _save_manifest(src_dir, manifest)
    return manifest


def load_3d_base_mesh(
    asset_id: str,
    kind: str = "soldier",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Load a welded, beveled, PBR-textured PS2/PS3 sculpt base mesh (soldier / pistol / rifle) into the 3D Studio."""
    from .models_3d import generate_model_3d
    from .prompt_parser import parse_prompt

    src_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("3D base mesh requires a 3D asset.")
    snapshot_asset_version(src_dir, label=f"load_base_{kind}")
    _bump_manifest_version(manifest)

    prompts = {
        "soldier": "tactical military soldier in olive plate carrier vest helmet boots and armor",
        "zombie": "undead rotting green zombie monster in tattered clothes with glowing toxic eyes",
        "pistol": "black tactical 9mm semi automatic pistol handgun with slide sights and magazine",
        "rifle": "tactical black assault rifle carbine with scope magazine barrel and stock",
    }
    prompt_txt = prompts.get(kind.lower(), prompts["soldier"])
    spec = parse_prompt(prompt_txt)
    spec.category = "model_3d"
    k = kind.lower()
    if k in ("pistol", "rifle", "soldier", "zombie"):
        spec.archetype = k
    slug = manifest["spec"].get("filename_slug", "model")
    spec.filename_slug = slug

    gen = generate_model_3d(spec, src_dir)
    manifest["files"]["glb"] = gen["glb"]
    manifest["files"]["obj"] = gen["obj"]
    manifest["files"]["preview"] = gen["preview"]
    manifest["preview_file"] = gen["preview"]
    if "stats" in gen:
        manifest["stats"] = gen["stats"]
    manifest["spec"]["archetype"] = spec.archetype
    manifest["pbr_baked"] = True

    if manifest.get("rig") and manifest["rig"].get("bones"):
        anim_clips = [a["animation"] for a in manifest.get("animations", []) if isinstance(a.get("animation"), dict)]
        res = export_rigged_animated_glb(src_dir / gen["glb"], manifest["rig"], anim_clips, src_dir / f"{slug}_animated.glb")
        manifest["files"]["animated_glb"] = res["glb_file"]

    _save_manifest(src_dir, manifest)
    return manifest


