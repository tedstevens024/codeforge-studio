"""Bake a rigged, animated 3D asset into 2D sprite sheets for any camera a 2D game uses.

Rows are view directions (8 or 4, or 1 for side-scrollers), columns are animation frames. The mesh is skinned on
the CPU with the same weights the .glb export uses, so the sprites match the 3D asset exactly. Light is fixed to
the camera, so every direction is lit the same way, and scale and pivot are shared by every frame so nothing jitters.

Cameras:
  iso       2:1 pixel-art isometric (26.57 deg pitch), 8 directions
  topdown   3/4 top-down (50 deg pitch), 8 directions
  overhead  straight down (88 deg pitch), 8 directions
  side      side-scroller (0 deg pitch), facing right only
  front     front view (5 deg pitch), 4 directions
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation

from .mesh_builder import _rot_matrix, rasterize
from .rig_3d import compute_skin_for_prims, read_glb_full

CAMERAS: Dict[str, Tuple[float, int]] = {
    "iso": (26.565, 8),
    "topdown": (50.0, 8),
    "overhead": (88.0, 8),
    "side": (0.0, 1),
    "front": (5.0, 4),
}
DIR_NAMES = {8: ["S", "SE", "E", "NE", "N", "NW", "W", "SW"], 4: ["S", "E", "N", "W"], 1: ["E"]}
# Things whose front is -Z (vehicles, animals, guns); characters face +Z.
_FRONT_NEG_Z = ("car", "vehicle", "jeep", "truck", "tank", "quadruped", "wolf", "hound", "pistol", "revolver",
                "shotgun", "rifle", "smg", "sniper", "turret")


def _sample(keys: List[Dict[str, Any]], t: float) -> Tuple[np.ndarray, np.ndarray]:
    if not keys:
        return np.zeros(3), np.zeros(3)
    ks = sorted(keys, key=lambda k: float(k.get("t", 0.0)))

    def vec(v):
        if isinstance(v, (int, float)):
            return np.array([0.0, 0.0, float(v)])
        v = [float(x) for x in (v or [])[:3]]
        return np.array(v + [0.0] * (3 - len(v)))

    if t <= float(ks[0]["t"]):
        return vec(ks[0].get("rot")), vec(ks[0].get("pos"))
    for a, b in zip(ks, ks[1:]):
        ta, tb = float(a["t"]), float(b["t"])
        if ta <= t <= tb:
            f = (t - ta) / max(1e-6, tb - ta)
            f = f * f * (3 - 2 * f)  # ease between keys like the baked .glb curves
            return vec(a.get("rot")) * (1 - f) + vec(b.get("rot")) * f, vec(a.get("pos")) * (1 - f) + vec(b.get("pos")) * f
    return vec(ks[-1].get("rot")), vec(ks[-1].get("pos"))


def _skin_matrices(bones: List[Dict[str, Any]], tracks: Dict[str, Any], t: float) -> List[np.ndarray]:
    """Bone skinning matrices (world pose x inverse bind) in bone order. Bind pose = identity rotations at the heads."""
    by = {b["name"]: b for b in bones}
    world: Dict[str, np.ndarray] = {}
    out = []
    for b in bones:  # parents come first
        rot, pos = _sample(tracks.get(b["name"], []), t)
        L = np.eye(4)
        L[:3, :3] = Rotation.from_euler("xyz", rot, degrees=True).as_matrix()
        head = np.array(b["head"], float)
        par = b.get("parent")
        L[:3, 3] = head - (np.array(by[par]["head"], float) if par in by else 0.0) + pos
        world[b["name"]] = (world[par] @ L) if par in world else L
        inv = np.eye(4)
        inv[:3, 3] = -head
        out.append(world[b["name"]] @ inv)
    return out


def _pose(prims, skin, mats: Optional[List[np.ndarray]]):
    """Skin every primitive. Returns list of (positions, normals)."""
    res = []
    for p, (jnt, wgt) in zip(prims, skin):
        P, N = p["positions"].astype(np.float64), p["normals"].astype(np.float64)
        if mats is None:
            res.append((P, N))
            continue
        M = np.stack(mats)  # (B,4,4)
        Pa = np.c_[P, np.ones(len(P))]
        acc_p = np.zeros((len(P), 3))
        acc_n = np.zeros((len(P), 3))
        for k in range(4):
            w = wgt[:, k:k + 1].astype(np.float64)
            if not np.any(w):
                continue
            Mk = M[jnt[:, k].astype(int)]
            acc_p += w * np.einsum("nij,nj->ni", Mk, Pa)[:, :3]
            acc_n += w * np.einsum("nij,nj->ni", Mk[:, :3, :3], N)
        acc_n /= np.maximum(np.linalg.norm(acc_n, axis=1, keepdims=True), 1e-9)
        res.append((acc_p, acc_n))
    return res


def _base_textures(glb_path: Path) -> Dict[int, np.ndarray]:
    """material index -> base-colour texture as (H, W, 3) sRGB floats, for materials that have one."""
    import io
    import struct
    data = Path(glb_path).read_bytes()
    jlen = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + jlen].decode("utf-8"))
    bin_off = 20 + jlen
    blen = struct.unpack("<I", data[bin_off:bin_off + 4])[0]
    binary = data[bin_off + 8:bin_off + 8 + blen]
    out: Dict[int, np.ndarray] = {}
    cache: Dict[int, np.ndarray] = {}
    for mi, m in enumerate(gltf.get("materials", [])):
        ti = m.get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
        if ti is None:
            continue
        try:
            src = gltf["textures"][ti]["source"]
            if src not in cache:
                bv = gltf["bufferViews"][gltf["images"][src]["bufferView"]]
                raw = binary[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                if max(im.size) > 512:
                    im.thumbnail((512, 512))
                cache[src] = np.asarray(im, dtype=np.float32) / 255.0
            out[mi] = cache[src]
        except (KeyError, IndexError, OSError):
            continue
    return out


def _outline(img: Image.Image, rgb=(16, 14, 20)) -> Image.Image:
    a = np.asarray(img).copy()
    solid = a[..., 3] > 0
    grow = solid.copy()
    grow[1:] |= solid[:-1]
    grow[:-1] |= solid[1:]
    grow[:, 1:] |= solid[:, :-1]
    grow[:, :-1] |= solid[:, 1:]
    ring = grow & ~solid
    a[ring] = (*rgb, 255)
    return Image.fromarray(a, "RGBA")


def bake_sprite_sheet(
    glb_path: Path,
    skeleton: Optional[Dict[str, Any]],
    clip: Optional[Dict[str, Any]],
    out_dir: Path,
    slug: str,
    camera: str = "iso",
    directions: Optional[int] = None,
    frames: int = 8,
    frame_size: int = 128,
    pixel_art: bool = False,
    archetype: str = "",
) -> Dict[str, Any]:
    """Render `clip` (or the rest pose when clip is None) of a .glb into a directions x frames sprite sheet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pitch, default_dirs = CAMERAS.get(camera, CAMERAS["iso"])
    D = int(directions or default_dirs)
    if D not in DIR_NAMES:
        D = 8
    prims, mats_json, _, _, _ = read_glb_full(glb_path)
    bones = (skeleton or {}).get("bones") or []
    tracks = (clip or {}).get("tracks") or {}
    animated = bool(bones and tracks)
    duration = float((clip or {}).get("duration") or 1.0)
    loop = bool((clip or {}).get("loop", True))
    F = max(1, int(frames)) if animated else 1
    skin = compute_skin_for_prims(prims, skeleton) if animated else [(None, None)] * len(prims)
    # Loops wrap (the last frame is not a copy of the first); one-shots include their final pose.
    times = [duration * i / (F if loop else max(1, F - 1)) for i in range(F)]
    posed = [_pose(prims, skin, _skin_matrices(bones, tracks, t) if animated else None) for t in times]

    textures = _base_textures(glb_path)
    items_mat = []
    for p in prims:
        mi = min(p.get("material", 0), len(mats_json) - 1) if mats_json else 0
        m = mats_json[mi] if mats_json else {}
        pbr = m.get("pbrMetallicRoughness", {})
        bc = pbr.get("baseColorFactor", [0.65, 0.65, 0.65, 1.0])
        em = m.get("emissiveFactor", [0.0, 0.0, 0.0])
        items_mat.append({"base": [pow(max(0.0, c), 1 / 2.2) for c in bc[:3]],
                          "emissive": [pow(max(0.0, c), 1 / 2.2) for c in em[:3]],
                          "roughness": float(pbr.get("roughnessFactor", 0.6)), "metallic": float(pbr.get("metallicFactor", 0.0))})
        if mi in textures:
            items_mat[-1]["tex"] = textures[mi]
            items_mat[-1]["uv"] = p["uvs"]

    yaw0 = 180.0 if any(k in archetype.lower() for k in _FRONT_NEG_Z) else 0.0
    # Facing direction d: S faces the viewer, E faces screen-right, going clockwise on screen (S, SE, E, ...).
    yaws = [yaw0 + 360.0 * d / D for d in range(D)] if D > 1 else [yaw0 + 90.0]
    rots = [_rot_matrix(math.radians(pitch), 0.0, 0.0) @ _rot_matrix(0.0, math.radians(y), 0.0) for y in yaws]

    # One scale and pivot for the whole sheet: fit the union of every posed frame in every direction.
    allp = np.vstack([np.vstack([pp for pp, _ in fr]) for fr in posed])
    bmin, bmax = allp.min(0), allp.max(0)
    center = np.array([(bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5, (bmin[2] + bmax[2]) * 0.5])
    lo, hi = np.full(2, np.inf), np.full(2, -np.inf)
    for R_ in rots:
        q = (allp - center) @ R_.T
        lo, hi = np.minimum(lo, q[:, :2].min(0)), np.maximum(hi, q[:, :2].max(0))
    ss = 1 if frame_size <= 96 else 2
    RR = frame_size * ss
    scale = RR * 0.9 / max(float(hi[0] - lo[0]), float(hi[1] - lo[1]), 1e-4)
    off_x = -float(lo[0] + hi[0]) * 0.5 * scale
    off_y = float(lo[1] + hi[1]) * 0.5 * scale

    light = np.array([-0.45, 0.72, 0.52], np.float32)  # top-left key light, fixed to the camera
    light /= np.linalg.norm(light)
    fill = np.array([0.6, 0.2, 0.45], np.float32)
    fill /= np.linalg.norm(fill)

    sheet = Image.new("RGBA", (frame_size * F, frame_size * D), (0, 0, 0, 0))
    rows: List[List[Image.Image]] = []
    for di, R_ in enumerate(rots):
        row = []
        for fi, fr in enumerate(posed):
            items = [dict(items_mat[i], pos=fr[i][0], nor=fr[i][1], ind=prims[i]["indices"]) for i in range(len(prims))]
            color, cover = rasterize(items, R_.astype(np.float32), center, RR, scale, off_x, off_y, light, fill)
            rgba = np.dstack([(color * 255).astype(np.uint8), (cover * 255).astype(np.uint8)])
            im = Image.fromarray(rgba, "RGBA").resize((frame_size, frame_size), Image.Resampling.BOX)
            if pixel_art:
                px = max(16, frame_size // 2)
                small = im.resize((px, px), Image.Resampling.BOX)
                sa = np.asarray(small).copy()
                sa[..., 3] = np.where(sa[..., 3] > 110, 255, 0)
                sa[..., :3] = (sa[..., :3] // 24) * 24 + 12  # small posterised palette
                im = _outline(Image.fromarray(sa, "RGBA")).resize((frame_size, frame_size), Image.Resampling.NEAREST)
            row.append(im)
            sheet.paste(im, (fi * frame_size, di * frame_size))
        rows.append(row)

    tag = f"{camera}_{(clip or {}).get('name', 'rest')}"
    sheet_p = out_dir / f"{slug}_{tag}_sheet.png"
    sheet.save(sheet_p)
    gif_p = out_dir / f"{slug}_{tag}.gif"
    gif_frames = []
    for im in (rows[0] if F > 1 else [r[0] for r in rows]):
        bg = Image.new("RGBA", im.size, (34, 38, 48, 255))
        bg.alpha_composite(im)
        gif_frames.append(bg.convert("P", palette=Image.Palette.ADAPTIVE))
    fps = 12 if F > 1 else 6
    gif_frames[0].save(gif_p, save_all=True, append_images=gif_frames[1:], duration=int(1000 / fps), loop=0)
    # Pivot: where the ground point under the model's centre lands, in frame pixels (for engine origin setup).
    foot = np.array([center[0], bmin[1], center[2]])
    fq = (foot - center) @ rots[0].T
    pivot = [round((RR * 0.5 + off_x + fq[0] * scale) / ss, 1), round((RR * 0.5 + off_y - fq[1] * scale) / ss, 1)]
    meta = {
        "format": "codeforge-sprite-bake-v1", "camera": camera, "pitch_deg": pitch,
        "clip": (clip or {}).get("name", "rest"), "loop": loop, "fps": round(F / duration, 3) if F > 1 else 0,
        "frame_width": frame_size, "frame_height": frame_size, "frames": F, "directions": D,
        "direction_names": DIR_NAMES[D], "layout": "row = direction (in direction_names order), column = frame",
        "pivot_px": pivot, "pixel_art": pixel_art, "sheet_file": sheet_p.name, "gif_file": gif_p.name,
    }
    meta_p = out_dir / f"{slug}_{tag}_sheet.json"
    meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    meta["meta_file"] = meta_p.name
    return meta
