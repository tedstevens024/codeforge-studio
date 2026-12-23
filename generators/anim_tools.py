"""Advanced Rigging & Animation Tools:
  - #11 Keyframe Easing Curves (linear, ease_in_out, bounce, snappy)
  - #12 2D & 3D Two-Bone Analytical Inverse Kinematics (IK)
  - #13 2D Bone Weight Heatmap Renderer
  - #14 Shared Reusable Animation Clip Library & Retargeting
  - #15 Multi-Angle 3D-to-2D 8-Direction / Isometric Sprite Sheet Renderer
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .mesh_builder import _rot_matrix
from .rig_2d import _compute_2d_skin_weights
from .rig_3d import read_glb_geometry
from .sprites_2d import _pixelate_with_outline
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
CLIP_LIB_DIR = BASE_DIR / "library" / "clips"


# ---------------------------------------------------------------------------
# #11 Easing Curves
# ---------------------------------------------------------------------------

def apply_easing(u: float, mode: str = "ease_in_out") -> float:
    u = max(0.0, min(1.0, float(u)))
    if mode == "linear":
        return u
    if mode == "snappy":
        return 1.0 - (1.0 - u) ** 3
    if mode == "bounce":
        if u < 1.0 / 2.75:
            return 7.5625 * u * u
        elif u < 2.0 / 2.75:
            u -= 1.5 / 2.75
            return 7.5625 * u * u + 0.75
        elif u < 2.5 / 2.75:
            u -= 2.25 / 2.75
            return 7.5625 * u * u + 0.9375
        else:
            u -= 2.625 / 2.75
            return 7.5625 * u * u + 0.984375
    # default: smooth cosine ease_in_out
    return 0.5 - 0.5 * math.cos(u * math.pi)


# ---------------------------------------------------------------------------
# #12 Two-Bone Analytical Inverse Kinematics (2D & 3D)
# ---------------------------------------------------------------------------

def solve_2bone_ik_2d(
    root_xy: Tuple[float, float],
    target_xy: Tuple[float, float],
    len1: float,
    len2: float,
    bend_dir: float = 1.0,
) -> Dict[str, Any]:
    """Analytical 2-bone IK in 2D. Returns joint_xy, end_xy, and angles in degrees."""
    rx, ry = root_xy
    tx, ty = target_xy
    dx, dy = tx - rx, ty - ry
    dist = math.hypot(dx, dy)
    max_reach = max(1e-5, len1 + len2 - 1e-4)
    min_reach = abs(len1 - len2) + 1e-4
    clamped = max(min_reach, min(max_reach, dist))

    base_ang = math.atan2(dy, dx)
    cos_a = max(-1.0, min(1.0, (len1 * len1 + clamped * clamped - len2 * len2) / max(2.0 * len1 * clamped, 1e-6)))
    ang_a = math.acos(cos_a)
    theta1 = base_ang + bend_dir * ang_a

    jx = rx + math.cos(theta1) * len1
    jy = ry + math.sin(theta1) * len1
    theta2 = math.atan2(ty - jy, tx - jx)
    ex = jx + math.cos(theta2) * len2
    ey = jy + math.sin(theta2) * len2

    return {
        "joint": [round(jx, 4), round(jy, 4)],
        "end": [round(ex, 4), round(ey, 4)],
        "angle1_deg": round(math.degrees(theta1), 2),
        "angle2_deg": round(math.degrees(theta2 - theta1), 2),
    }


def solve_2bone_ik_3d(
    root_xyz: Tuple[float, float, float],
    target_xyz: Tuple[float, float, float],
    pole_xyz: Tuple[float, float, float],
    len1: float,
    len2: float,
) -> Dict[str, Any]:
    """Analytical 2-bone IK in 3D using a pole vector to define the bend plane."""
    r = np.array(root_xyz, dtype=np.float32)
    t = np.array(target_xyz, dtype=np.float32)
    p = np.array(pole_xyz, dtype=np.float32)

    rt = t - r
    dist = float(np.linalg.norm(rt))
    if dist < 1e-6:
        rt_dir = np.array([0.0, -1.0, 0.0], dtype=np.float32)
        dist = 1e-4
    else:
        rt_dir = rt / dist

    clamped = max(abs(len1 - len2) + 1e-4, min(len1 + len2 - 1e-4, dist))
    cos_a = max(-1.0, min(1.0, (len1 * len1 + clamped * clamped - len2 * len2) / max(2.0 * len1 * clamped, 1e-6)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

    # Bend axis orthogonal to rt_dir in the pole plane
    pole_vec = p - r
    proj = pole_vec - np.dot(pole_vec, rt_dir) * rt_dir
    plen = float(np.linalg.norm(proj))
    bend_dir = proj / plen if plen > 1e-5 else np.array([0.0, 0.0, 1.0], dtype=np.float32)

    joint = r + rt_dir * (len1 * cos_a) + bend_dir * (len1 * sin_a)
    end = r + rt_dir * clamped
    return {
        "joint": [round(float(x), 4) for x in joint],
        "end": [round(float(x), 4) for x in end],
    }


# ---------------------------------------------------------------------------
# #13 2D Bone Weight Heatmap Visualizer
# ---------------------------------------------------------------------------

def render_2d_weight_heatmap(
    sprite_path: Path,
    bones: List[Dict[str, Any]],
    out_path: Path,
    selected_bone_idx: Optional[int] = None,
) -> Path:
    """Render a color-coded bone influence heatmap overlaid on the 2D sprite."""
    with Image.open(sprite_path) as im:
        rgba = np.array(im.convert("RGBA"))
    h, w = rgba.shape[:2]
    weights = _compute_2d_skin_weights(w, h, bones)
    alpha_mask = rgba[..., 3] > 20

    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    if selected_bone_idx is not None and 0 <= selected_bone_idx < len(bones):
        # Single-bone heat map (blue -> green -> yellow -> red)
        wb = weights[selected_bone_idx]
        r = np.clip(wb * 2.2 * 255, 0, 255).astype(np.uint8)
        g = np.clip((1.0 - np.abs(wb - 0.5) * 2.0) * 255, 0, 255).astype(np.uint8)
        b = np.clip((1.0 - wb * 1.8) * 255, 0, 255).astype(np.uint8)
        overlay[..., 0] = r; overlay[..., 1] = g; overlay[..., 2] = b
    else:
        # Dominant bone color per pixel
        palette = np.array([
            [56, 189, 248], [34, 197, 94], [245, 158, 11], [239, 68, 68],
            [168, 85, 247], [236, 72, 153], [20, 184, 166], [234, 179, 8],
            [99, 102, 241], [249, 115, 22], [132, 204, 22], [244, 63, 94],
        ], dtype=np.uint8)
        dom = np.argmax(weights, axis=0) % len(palette)
        overlay[..., :3] = palette[dom]

    overlay[..., 3] = np.where(alpha_mask, 165, 0).astype(np.uint8)
    blended = Image.alpha_composite(Image.fromarray(rgba, mode="RGBA"), Image.fromarray(overlay, mode="RGBA"))
    blended.save(out_path)
    return out_path


# ---------------------------------------------------------------------------
# #14 Shared Reusable Animation Clip Library & Retargeting
# ---------------------------------------------------------------------------

def save_clip_to_library(clip_data: Dict[str, Any], dimension: str = "3d") -> Dict[str, Any]:
    CLIP_LIB_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-z0-9_]+", "_", str(clip_data.get("name", "clip")).lower()).strip("_") or "clip"
    clip_id = f"{dimension}_{name}"
    record = {"id": clip_id, "dimension": dimension, "clip": clip_data}
    (CLIP_LIB_DIR / f"{clip_id}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def list_library_clips() -> List[Dict[str, Any]]:
    if not CLIP_LIB_DIR.exists():
        return []
    out = []
    for p in sorted(CLIP_LIB_DIR.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def retarget_clip_to_skeleton(clip_id: str, target_bones: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Load a saved library clip and retarget its tracks onto any target skeleton's matching bones."""
    p = CLIP_LIB_DIR / f"{clip_id}.json"
    if not p.exists():
        raise FileNotFoundError(f"Library clip not found: {clip_id}")
    rec = json.loads(p.read_text(encoding="utf-8"))
    clip = json.loads(json.dumps(rec["clip"]))
    valid_names = {b["name"] for b in target_bones}
    filtered = {k: v for k, v in clip.get("tracks", {}).items() if k in valid_names}
    if not filtered and target_bones:
        # Fallback: map root track to first bone
        first_track = next(iter(clip.get("tracks", {}).values()), None)
        if first_track:
            filtered[target_bones[0]["name"]] = first_track
    clip["tracks"] = filtered
    return clip


# ---------------------------------------------------------------------------
# #15 Multi-Angle 3D-to-2D 8-Direction / Isometric Sprite Sheet Renderer
# ---------------------------------------------------------------------------

def render_3d_to_2d_multidir_sheet(
    glb_path: Path,
    out_dir: Path,
    slug: str,
    frame_size: int = 128,
    directions: int = 8,
    pixel_art: bool = False,
) -> Dict[str, Any]:
    """Render any 3D .glb across 8 compass directions (or 4 isometric) into a 2D sprite sheet PNG."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prims, mats, bmin, bmax = read_glb_geometry(glb_path)
    center = (bmin + bmax) * 0.5
    extent = float(np.linalg.norm(bmax - bmin))
    scale = (frame_size * 0.72) / max(extent, 1e-4)

    light_dir = np.array([0.42, 0.76, 0.48], dtype=np.float32)
    light_dir /= np.linalg.norm(light_dir)

    dir_names = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"][:directions]
    sheet = Image.new("RGBA", (frame_size * directions, frame_size), (0, 0, 0, 0))
    frames: List[Image.Image] = []

    for di in range(directions):
        yaw = (di / directions) * 360.0
        rot = _rot_matrix(math.radians(26.0), math.radians(yaw), 0.0)
        img = Image.new("RGBA", (frame_size, frame_size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        tri_list = []
        for p in prims:
            mat = mats[min(p.get("material", 0), len(mats) - 1)]
            pbr = mat.get("pbrMetallicRoughness", {})
            bc = pbr.get("baseColorFactor", [0.65, 0.65, 0.65, 1.0])
            base_srgb = np.array([pow(max(0.0, c), 1.0 / 2.2) for c in bc[:3]], dtype=np.float32)
            em = mat.get("emissiveFactor", [0.0, 0.0, 0.0])
            em_srgb = np.array([pow(max(0.0, c), 1.0 / 2.2) for c in em[:3]], dtype=np.float32)

            pts = (p["positions"] - center) @ rot.T
            tris = p["indices"].reshape(-1, 3)
            p0, p1, p2 = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
            fn = np.cross(p1 - p0, p2 - p0)
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-6)
            vis = fn[:, 2] > -0.05
            p0, p1, p2, fn = p0[vis], p1[vis], p2[vis], fn[vis]
            if len(p0) == 0:
                continue

            z_mid = (p0[:, 2] + p1[:, 2] + p2[:, 2]) / 3.0
            shade = 0.30 + 0.70 * np.clip(fn @ light_dir, 0.0, 1.0)
            for k in range(len(p0)):
                col = np.clip(base_srgb * shade[k] + em_srgb * 0.9, 0.0, 1.0) * 255.0
                rgb = (int(col[0]), int(col[1]), int(col[2]), 255)
                poly = [
                    (frame_size * 0.5 + float(p0[k, 0]) * scale, frame_size * 0.52 - float(p0[k, 1]) * scale),
                    (frame_size * 0.5 + float(p1[k, 0]) * scale, frame_size * 0.52 - float(p1[k, 1]) * scale),
                    (frame_size * 0.5 + float(p2[k, 0]) * scale, frame_size * 0.52 - float(p2[k, 1]) * scale),
                ]
                tri_list.append((float(z_mid[k]), poly, rgb))

        tri_list.sort(key=lambda t: t[0])
        for _, poly, rgb in tri_list:
            draw.polygon(poly, fill=rgb)

        if pixel_art:
            img = _pixelate_with_outline(img, min(frame_size, 64)).resize((frame_size, frame_size), Image.Resampling.NEAREST)

        frames.append(img)
        sheet.paste(img, (di * frame_size, 0))

    sheet_p = out_dir / f"{slug}_{directions}dir_sheet.png"
    gif_p = out_dir / f"{slug}_{directions}dir_turntable.gif"
    meta_p = out_dir / f"{slug}_{directions}dir_meta.json"
    sheet.save(sheet_p)
    frames[0].save(gif_p, save_all=True, append_images=frames[1:], duration=140, loop=0, disposal=2)
    meta = {
        "directions": directions,
        "direction_names": dir_names,
        "frame_width": frame_size,
        "frame_height": frame_size,
        "sheet_file": sheet_p.name,
        "gif_file": gif_p.name,
    }
    meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


# ---------------------------------------------------------------------------
# Animation + Audio Sync: Automatic Keyframe SFX Event Generator
# ---------------------------------------------------------------------------

def _gun_sounds(context: str, weapon_kind: str) -> Dict[str, str]:
    """Sound prompts that fit the gun: a Desert Eagle used to fire a "rifle gunshot" and rack a "shotgun pump"."""
    c = f"{context} {weapon_kind}".lower()
    heavy = any(k in c for k in (".50", "50 ae", "desert eagle", "deagle", "hand cannon", "magnum", "heavy pistol", ".44"))
    if "shotgun" in c:
        return {"fire": "heavy shotgun blast", "load": "shotgun shell loading click", "rack": "shotgun pump cock click"}
    if "revolver" in c:
        return {"fire": "magnum revolver gunshot boom", "load": "revolver cylinder close click", "rack": "revolver hammer cock click"}
    if "pistol" in c or "handgun" in c or heavy:
        return {"fire": "heavy 50 caliber hand cannon gunshot boom" if heavy else "9mm pistol gunshot",
                "load": "pistol magazine insert click", "rack": "pistol slide rack release"}
    if "sniper" in c:
        return {"fire": "sniper rifle gunshot crack", "load": "rifle magazine insert click", "rack": "bolt action rifle cycling"}
    return {"fire": "rifle gunshot", "load": "rifle magazine insert click", "rack": "rifle charging handle rack"}


def generate_synced_sfx_events(prompt: str, duration: float, out_dir: Path, context: str = "",
                               weapon_kind: str = "") -> List[Dict[str, Any]]:
    """Synthesize frame-accurate WAV sound effects matching an animation prompt & return event triggers.
    context = the asset's own prompt, weapon_kind = the rig's gun kind, so a pistol gets pistol sounds."""
    from .audio_sfx import generate_sfx_wav

    text = prompt.lower()
    dur = max(0.2, float(duration))
    cues: List[Tuple[float, str, str, float]] = []  # (time_s, event_label, sfx_prompt, sfx_dur)
    is_gun = bool(weapon_kind) or any(k in f"{text} {context}".lower() for k in ("gun", "pistol", "rifle", "shotgun", "smg", "sniper", "revolver"))
    gs = _gun_sounds(f"{context} {text}", weapon_kind)

    if is_gun and any(k in text for k in ("dry", "empty click")):
        cues.append((0.04, "dry_fire", "empty gun dry fire hammer click", 0.25))
    elif is_gun and any(k in text for k in ("melee", "bash", "whip", "strike")):
        cues.append((round(dur * 0.30, 3), "swing_whoosh", "fast arm swing whoosh", 0.3))
        cues.append((round(dur * 0.50, 3), "impact_hit", "heavy hit impact", 0.35))
    elif is_gun and any(k in text for k in ("equip", "draw", "holster")):
        cues.append((0.06, "weapon_draw", "weapon holster draw cloth rustle", 0.3))
    elif is_gun and any(k in text for k in ("shoot", "fire", "blast", "recoil")):
        cues.append((0.03, "weapon_fire", gs["fire"], 0.7 if "boom" in gs["fire"] else 0.55))
        if "shotgun" in gs["fire"] and dur >= 0.45:
            cues.append((round(dur * 0.58, 3), "pump_rack", gs["rack"], 0.35))
    elif is_gun and any(k in text for k in ("reload", "cock", "chamber", "pump", "inspect")):
        cues.append((round(dur * 0.25, 3), "mag_or_shell_load", gs["load"], 0.35))
        if dur >= 0.5:
            cues.append((round(dur * 0.72, 3), "bolt_or_pump_rack", gs["rack"], 0.38))
    elif any(k in text for k in ("shotgun", "shoot", "fire", "blast", "recoil")):
        is_sg = "shotgun" in text or "pump" in text or "blast" in text
        cues.append((0.03, "weapon_fire", "heavy shotgun blast" if is_sg else "rifle gunshot", 0.55))
        if is_sg and dur >= 0.45:
            cues.append((round(dur * 0.58, 3), "pump_rack", "tactical weapon reload click", 0.35))
    elif any(k in text for k in ("reload", "cock", "chamber", "pump")):
        cues.append((round(dur * 0.25, 3), "mag_or_shell_load", "tactical weapon reload click", 0.35))
        if dur >= 0.5:
            cues.append((round(dur * 0.72, 3), "bolt_or_pump_rack", "shotgun pump cock click", 0.38))
    elif any(k in text for k in ("drift", "skid", "corner")):
        cues.append((0.02, "tire_screech", "tire screech drifting on asphalt", min(1.2, dur)))
    elif any(k in text for k in ("drive", "driving", "car", "accel", "wheel")):
        cues.append((0.0, "engine_loop", "car engine revving aggressively", min(1.5, dur)))
    elif any(k in text for k in ("walk", "run", "sprint", "shamble", "jog")):
        cues.append((0.02, "footstep_left", "boot footstep on gravel", 0.28))
        cues.append((round(dur * 0.50, 3), "footstep_right", "boot footstep on gravel", 0.28))
    elif any(k in text for k in ("attack", "slash", "swing", "strike", "melee", "bite")):
        cues.append((round(dur * 0.30, 3), "swing_whoosh", "sword slash whoosh", 0.35))
        cues.append((round(dur * 0.52, 3), "impact_hit", "heavy hit impact", 0.35))
    elif any(k in text for k in ("jump", "leap", "hop")):
        cues.append((0.04, "jump_takeoff", "sword slash whoosh", 0.28))
        cues.append((round(dur * 0.80, 3), "jump_land", "boot footstep on gravel", 0.32))
    elif any(k in text for k in ("death", "die", "collapse", "fall")):
        cues.append((0.04, "death_vocal", "scary zombie monster groan", 0.65))
        cues.append((round(dur * 0.72, 3), "body_thud", "heavy hit impact", 0.40))
    elif any(k in text for k in ("open", "lid", "chest", "crate")):
        cues.append((0.06, "latch_open", "tactical weapon reload click", 0.32))

    events: List[Dict[str, Any]] = []
    sfx_sub = out_dir
    for idx, (t_sec, label, sfx_p, sfx_d) in enumerate(cues):
        res = generate_sfx_wav(sfx_p, sfx_sub, duration=sfx_d, seed=1000 + idx * 37)
        wav_name = res["files"]["audio"]
        events.append({
            "t": round(min(dur - 0.01, max(0.0, t_sec)), 3),
            "event": label,
            "prompt": sfx_p,
            "file": wav_name,
        })
    return events
