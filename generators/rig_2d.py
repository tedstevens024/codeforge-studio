"""Pure-code 2D skeletal rigging, automatic bone weighting, Linear Blend Skinning (LBS),
and sprite-sheet / animated GIF exporter using NumPy, SciPy, and Pillow.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates


# ---------------------------------------------------------------------------
# Skeleton templates (normalized 0..1 coordinates inside opaque bounding box)
# Each bone has: name, parent (or None), head [x, y], tail [x, y]
# ---------------------------------------------------------------------------

def _fit_bbox(img: Image.Image) -> Tuple[float, float, float, float]:
    """Return normalized (x0, y0, x1, y1) bounding box of non-transparent pixels."""
    rgba = np.array(img.convert("RGBA"))
    w, h = img.size
    mask = rgba[..., 3] > 20
    if not np.any(mask):
        return (0.15, 0.1, 0.85, 0.9)
    ys, xs = np.where(mask)
    return (
        float(xs.min()) / w,
        float(ys.min()) / h,
        float(xs.max()) / w,
        float(ys.max()) / h,
    )


def build_2d_skeleton_preset(img: Image.Image, preset: str = "humanoid") -> Dict[str, Any]:
    """Generate a 2D skeleton automatically fitted to the sprite's opaque silhouette."""
    x0, y0, x1, y1 = _fit_bbox(img)
    bw = max(0.1, x1 - x0)
    bh = max(0.1, y1 - y0)

    def pt(u: float, v: float) -> List[float]:
        return [round(x0 + u * bw, 4), round(y0 + v * bh, 4)]

    if preset in ("humanoid", "zombie"):
        hunch = 0.04 if preset == "zombie" else 0.0
        bones = [
            {"name": "root",      "parent": None,        "head": pt(0.50, 0.56), "tail": pt(0.50 + hunch, 0.42)},
            {"name": "spine",     "parent": "root",      "head": pt(0.50 + hunch, 0.42), "tail": pt(0.50 + hunch, 0.24)},
            {"name": "head",      "parent": "spine",     "head": pt(0.50 + hunch, 0.24), "tail": pt(0.50 + hunch, 0.05)},
            {"name": "arm_l",     "parent": "spine",     "head": pt(0.36, 0.28), "tail": pt(0.22, 0.44)},
            {"name": "forearm_l", "parent": "arm_l",     "head": pt(0.22, 0.44), "tail": pt(0.14, 0.58)},
            {"name": "arm_r",     "parent": "spine",     "head": pt(0.64, 0.28), "tail": pt(0.78, 0.44)},
            {"name": "forearm_r", "parent": "arm_r",     "head": pt(0.78, 0.44), "tail": pt(0.86, 0.58)},
            {"name": "leg_l",     "parent": "root",      "head": pt(0.41, 0.56), "tail": pt(0.38, 0.78)},
            {"name": "shin_l",    "parent": "leg_l",     "head": pt(0.38, 0.78), "tail": pt(0.36, 0.98)},
            {"name": "leg_r",     "parent": "root",      "head": pt(0.59, 0.56), "tail": pt(0.62, 0.78)},
            {"name": "shin_r",    "parent": "leg_r",     "head": pt(0.62, 0.78), "tail": pt(0.64, 0.98)},
        ]
    elif preset == "quadruped":
        bones = [
            {"name": "root",      "parent": None,        "head": pt(0.45, 0.50), "tail": pt(0.65, 0.46)},
            {"name": "head",      "parent": "root",      "head": pt(0.65, 0.46), "tail": pt(0.90, 0.34)},
            {"name": "tail",      "parent": "root",      "head": pt(0.45, 0.50), "tail": pt(0.12, 0.42)},
            {"name": "leg_fl",    "parent": "root",      "head": pt(0.62, 0.52), "tail": pt(0.66, 0.95)},
            {"name": "leg_bl",    "parent": "root",      "head": pt(0.36, 0.54), "tail": pt(0.32, 0.95)},
        ]
    elif preset == "weapon":
        bones = [
            {"name": "root",      "parent": None,        "head": pt(0.35, 0.65), "tail": pt(0.52, 0.45)},
            {"name": "barrel",    "parent": "root",      "head": pt(0.52, 0.45), "tail": pt(0.92, 0.42)},
            {"name": "mag",       "parent": "root",      "head": pt(0.54, 0.52), "tail": pt(0.56, 0.80)},
        ]
    else:  # simple / prop / icon
        bones = [
            {"name": "root",      "parent": None,        "head": pt(0.50, 0.82), "tail": pt(0.50, 0.50)},
            {"name": "mid",       "parent": "root",      "head": pt(0.50, 0.50), "tail": pt(0.50, 0.18)},
        ]

    return {"dimension": "2d", "preset": preset, "bones": bones}


# ---------------------------------------------------------------------------
# Procedural Prompt-to-Animation Synthesizer (works offline & as fallback)
# ---------------------------------------------------------------------------

def synthesize_procedural_animation(
    prompt: str,
    bones: List[Dict[str, Any]],
    dimension: str = "2d",
    duration: float = 1.0,
    fps: int = 12,
    loop: bool = True,
) -> Dict[str, Any]:
    """Generate smooth, expressive keyframe tracks from a natural-language animation prompt."""
    text = prompt.lower().strip()
    names = {b["name"] for b in bones}
    tracks: Dict[str, List[Dict[str, Any]]] = {}

    def _kf(t: float, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0):
        return {"t": round(t * duration, 4), "rot": [round(rx, 2), round(ry, 2), round(rz, 2)], "pos": [round(dx, 4), round(dy, 4), round(dz, 4)]}

    is_2d = (dimension == "2d")
    slug = re.sub(r"[^a-z0-9]+", "_", text).strip("_")[:32] or "anim"

    # 3D FPS weapon rigs get the dedicated hand-authored viewmodel clip set.
    if not is_2d:
        from .fps_weapon_anims import build_fps_clip, is_weapon_rig, match_fps_clip
        clip_id = match_fps_clip(text) if is_weapon_rig(names) else None
        if clip_id:
            kind = next((k for k in ("shotgun", "sniper", "rifle", "smg", "revolver", "pistol") if k in text), "pistol")
            if "heavy pistol" in text:
                kind = "heavy_pistol"
            anim = build_fps_clip(clip_id, bones, duration=duration, weapon_kind=kind)
            anim.update({"name": slug, "prompt": prompt, "loop": bool(loop)})
            return anim

    # Humanoid rigs (3D, and front-view 2D cutouts) get the hand-authored character clip library.
    from .humanoid_anims import build_humanoid_clip, is_humanoid_rig, match_humanoid_clip
    if is_humanoid_rig(names):
        hclip = match_humanoid_clip(text)
        if hclip:
            anim = build_humanoid_clip(hclip, bones, dimension=dimension, duration=duration)
            return {"name": slug, "prompt": prompt, "duration": float(duration), "fps": int(fps),
                    "loop": bool(anim["loop"]) if hclip in ("death", "jump", "shoot", "reload", "melee", "hit_react") else bool(loop),
                    "tracks": anim["tracks"]}

    # Determine motion archetype
    if any(k in text for k in ("walk", "run", "shamble", "march", "sprint", "move")):
        amp = 32.0 if ("run" in text or "sprint" in text) else 22.0
        shamble = "shamble" in text or "zombie" in text
        bounce = 0.03 if is_2d else 0.06
        if "root" in names:
            tracks["root"] = [
                _kf(0.0, dy=0.0, rz=-2 if shamble else 0),
                _kf(0.25, dy=-bounce if is_2d else bounce, rz=2 if shamble else 0),
                _kf(0.5, dy=0.0, rz=-2 if shamble else 0),
                _kf(0.75, dy=-bounce if is_2d else bounce, rz=2 if shamble else 0),
                _kf(1.0, dy=0.0, rz=-2 if shamble else 0),
            ]
        if "spine" in names:
            lean = 10.0 if shamble else 4.0
            tracks["spine"] = [
                _kf(0.0, rx=lean if not is_2d else 0, rz=-3),
                _kf(0.5, rx=lean if not is_2d else 0, rz=3),
                _kf(1.0, rx=lean if not is_2d else 0, rz=-3),
            ]
        if "head" in names:
            tracks["head"] = [_kf(0.0, rz=-4), _kf(0.5, rz=4), _kf(1.0, rz=-4)]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            leg = f"leg_{side}"
            arm = f"arm_{side}"
            shin = f"shin_{side}"
            if leg in names:
                if is_2d:
                    tracks[leg] = [_kf(0.0, rz=amp * sign), _kf(0.5, rz=-amp * sign), _kf(1.0, rz=amp * sign)]
                else:
                    tracks[leg] = [_kf(0.0, rx=amp * sign), _kf(0.5, rx=-amp * sign), _kf(1.0, rx=amp * sign)]
            if shin in names:
                if is_2d:
                    tracks[shin] = [_kf(0.0, rz=-8 * sign), _kf(0.25, rz=14), _kf(0.5, rz=8 * sign), _kf(0.75, rz=14), _kf(1.0, rz=-8 * sign)]
                else:
                    tracks[shin] = [_kf(0.0, rx=6), _kf(0.25, rx=28 if sign > 0 else 6), _kf(0.5, rx=6), _kf(0.75, rx=6 if sign > 0 else 28), _kf(1.0, rx=6)]
            if arm in names:
                a_amp = amp * (0.45 if shamble else 0.9)
                if is_2d:
                    tracks[arm] = [_kf(0.0, rz=-a_amp * sign), _kf(0.5, rz=a_amp * sign), _kf(1.0, rz=-a_amp * sign)]
                else:
                    base_x = -65.0 if shamble else 0.0
                    tracks[arm] = [_kf(0.0, rx=base_x - a_amp * sign), _kf(0.5, rx=base_x + a_amp * sign), _kf(1.0, rx=base_x - a_amp * sign)]

    elif any(k in text for k in ("drive", "driving", "drift", "brake", "car", "wheel", "steer", "accelerate")):
        # Dedicated Vehicle Driving / Drifting / Suspension Animation!
        steer = 24.0 if "drift" in text or "turn" in text else 0.0
        roll = 6.0 if "drift" in text else 1.5
        if "root" in names:
            tracks["root"] = [
                _kf(0.0, dy=0.0, rx=-1.5 if not is_2d else 0, rz=-roll),
                _kf(0.25, dy=0.04 if not is_2d else -0.02, rx=1.5 if not is_2d else 0, rz=roll),
                _kf(0.5, dy=0.0, rx=-1.5 if not is_2d else 0, rz=-roll),
                _kf(0.75, dy=0.04 if not is_2d else -0.02, rx=1.5 if not is_2d else 0, rz=roll),
                _kf(1.0, dy=0.0, rx=-1.5 if not is_2d else 0, rz=-roll),
            ]
        for wname in ("wheel_fl", "wheel_fr", "wheel_bl", "wheel_br"):
            if wname in names:
                is_front = wname.endswith("fl") or wname.endswith("fr")
                sy = steer if is_front else 0.0
                # Spin 360 deg smoothly across loop
                tracks[wname] = [
                    _kf(0.0, rx=0, ry=sy),
                    _kf(0.25, rx=-90, ry=sy),
                    _kf(0.5, rx=-180, ry=sy),
                    _kf(0.75, rx=-270, ry=sy),
                    _kf(1.0, rx=-360, ry=sy),
                ]

    elif any(k in text for k in ("reload", "load")) or (
        any(k in text for k in ("cock", "rack", "pump"))
        and not any(k in text for k in ("shoot", "fire", "recoil", "blast"))
    ):
        # Dedicated FPS Weapon Reload & 3rd-Person Humanoid Tactical Reload!
        if "pump" in names or "slide_bolt" in names or "mag" in names:
            if "root" in names:
                tracks["root"] = [
                    _kf(0.0, rx=0, ry=0, rz=0),
                    _kf(0.22, rx=14 if not is_2d else 0, ry=-12 if not is_2d else 0, rz=32),
                    _kf(0.65, rx=16 if not is_2d else 0, ry=-10 if not is_2d else 0, rz=34),
                    _kf(0.85, rx=-6 if not is_2d else 0, ry=0, rz=-4),
                    _kf(1.0, rx=0, ry=0, rz=0),
                ]
            if "mag" in names:
                tracks["mag"] = [
                    _kf(0.0, dy=0),
                    _kf(0.25, dy=-0.16 if not is_2d else 0.14),
                    _kf(0.50, dy=-0.22 if not is_2d else 0.18),
                    _kf(0.70, dy=0.01),
                    _kf(1.0, dy=0),
                ]
            if "pump" in names:
                tracks["pump"] = [
                    _kf(0.0, dz=0),
                    _kf(0.65, dz=0),
                    _kf(0.78, dz=0.14 if not is_2d else 0, dx=-0.08 if is_2d else 0),
                    _kf(0.92, dz=0),
                    _kf(1.0, dz=0),
                ]
            if "slide_bolt" in names:
                tracks["slide_bolt"] = [_kf(0.0, dz=0), _kf(0.76, dz=0.10), _kf(0.90, dz=0), _kf(1.0, dz=0)]
        else:
            # 3rd-Person Character Tactical Reload (two-handed mag swap + bolt rack)
            if "spine" in names:
                tracks["spine"] = [_kf(0.0), _kf(0.25, rx=8 if not is_2d else 0, ry=-14 if not is_2d else 0), _kf(0.75, rx=6 if not is_2d else 0, ry=10 if not is_2d else 0), _kf(1.0)]
            if "arm_r" in names:
                tracks["arm_r"] = [_kf(0.0, rx=-55 if not is_2d else 0), _kf(0.3, rx=-72 if not is_2d else 0, rz=24), _kf(0.7, rx=-68 if not is_2d else 0, rz=18), _kf(1.0, rx=-55 if not is_2d else 0)]
            if "arm_l" in names:
                tracks["arm_l"] = [_kf(0.0, rx=-55 if not is_2d else 0), _kf(0.25, rx=-25 if not is_2d else 0, rz=-20), _kf(0.55, rx=-80 if not is_2d else 0, rz=-30), _kf(0.82, rx=-68 if not is_2d else 0, rz=-12), _kf(1.0, rx=-55 if not is_2d else 0)]
            if "head" in names:
                tracks["head"] = [_kf(0.0), _kf(0.35, rx=16 if not is_2d else 0), _kf(0.8, rx=4 if not is_2d else 0), _kf(1.0)]

    elif any(k in text for k in ("open", "lid", "chest", "unlock")):
        loop = False
        if "lid" in names:
            tracks["lid"] = [_kf(0.0, rx=0), _kf(0.35, rx=-65), _kf(0.75, rx=-105), _kf(1.0, rx=-98)]
        if "root" in names:
            tracks["root"] = [_kf(0.0), _kf(0.2, dy=0.02), _kf(1.0)]

    elif any(k in text for k in ("attack", "slash", "swipe", "punch", "shoot", "fire", "recoil", "swing", "blast")):
        if "pump" in names or "slide_bolt" in names:
            # Mechanical gun shooting + recoil + optional shotgun pump rack
            if "root" in names:
                tracks["root"] = [
                    _kf(0.0, rx=0, dz=0),
                    _kf(0.14, rx=18 if not is_2d else 0, dz=0.09 if not is_2d else 0, rz=-16 if is_2d else 0),
                    _kf(0.38, rx=-3 if not is_2d else 0, dz=0.01, rz=3 if is_2d else 0),
                    _kf(0.65, rx=6 if not is_2d else 0, dz=0.02, rz=-5 if is_2d else 0),
                    _kf(1.0, rx=0, dz=0, rz=0),
                ]
            if "trigger" in names:
                tracks["trigger"] = [_kf(0.0, rx=0), _kf(0.10, rx=-28), _kf(0.28, rx=0), _kf(1.0, rx=0)]
            if "slide_bolt" in names:
                tracks["slide_bolt"] = [_kf(0.0, dz=0), _kf(0.12, dz=0.10), _kf(0.30, dz=0), _kf(1.0, dz=0)]
            if "pump" in names and ("shotgun" in text or "pump" in text):
                tracks["pump"] = [_kf(0.0, dz=0), _kf(0.45, dz=0), _kf(0.64, dz=0.14), _kf(0.84, dz=0), _kf(1.0, dz=0)]
        elif any(k in text for k in ("zombie", "claw", "feral", "lunge", "bite", "cod")):
            # Call of Duty Zombies-grade feral lunging double-arm claw swipe across all bones!
            if "root" in names:
                tracks["root"] = [
                    _kf(0.0, rx=10 if not is_2d else 0, dy=-0.04 if not is_2d else 0, dz=0),
                    _kf(0.22, rx=-8 if not is_2d else 0, ry=-22 if not is_2d else 0, dy=-0.09 if not is_2d else 0, dz=0.14 if not is_2d else 0, rz=-10 if is_2d else 0),
                    _kf(0.45, rx=24 if not is_2d else 0, ry=28 if not is_2d else 0, dy=0.05 if not is_2d else 0, dz=-0.26 if not is_2d else 0, rz=16 if is_2d else 0),
                    _kf(0.70, rx=18 if not is_2d else 0, ry=-24 if not is_2d else 0, dy=-0.03 if not is_2d else 0, dz=-0.20 if not is_2d else 0, rz=-12 if is_2d else 0),
                    _kf(1.0, rx=10 if not is_2d else 0, dy=-0.04 if not is_2d else 0, dz=0, rz=0),
                ]
            if "spine" in names:
                tracks["spine"] = [
                    _kf(0.0, rx=12 if not is_2d else 0),
                    _kf(0.22, rx=-14 if not is_2d else 0, ry=-30 if not is_2d else 0, rz=-14),
                    _kf(0.45, rx=28 if not is_2d else 0, ry=36 if not is_2d else 0, rz=18),
                    _kf(0.70, rx=20 if not is_2d else 0, ry=-32 if not is_2d else 0, rz=-16),
                    _kf(1.0, rx=12 if not is_2d else 0),
                ]
            if "head" in names:
                tracks["head"] = [
                    _kf(0.0, rx=-8 if not is_2d else 0, rz=6),
                    _kf(0.22, rx=-22 if not is_2d else 0, ry=18 if not is_2d else 0, rz=-14),
                    _kf(0.45, rx=16 if not is_2d else 0, ry=-18 if not is_2d else 0, rz=18),
                    _kf(0.70, rx=10 if not is_2d else 0, ry=22 if not is_2d else 0, rz=-16),
                    _kf(1.0, rx=-8 if not is_2d else 0, rz=6),
                ]
            if "arm_r" in names:
                tracks["arm_r"] = [
                    _kf(0.0, rx=-35 if not is_2d else 0, rz=-12),
                    _kf(0.22, rx=-135 if not is_2d else 0, ry=-25 if not is_2d else 0, rz=-48),
                    _kf(0.45, rx=38 if not is_2d else 0, ry=42 if not is_2d else 0, rz=55),
                    _kf(0.70, rx=-45 if not is_2d else 0, rz=-20),
                    _kf(1.0, rx=-35 if not is_2d else 0, rz=-12),
                ]
            if "arm_l" in names:
                tracks["arm_l"] = [
                    _kf(0.0, rx=-35 if not is_2d else 0, rz=12),
                    _kf(0.22, rx=-55 if not is_2d else 0, rz=35),
                    _kf(0.45, rx=-125 if not is_2d else 0, ry=22 if not is_2d else 0, rz=45),
                    _kf(0.70, rx=35 if not is_2d else 0, ry=-40 if not is_2d else 0, rz=-52),
                    _kf(1.0, rx=-35 if not is_2d else 0, rz=12),
                ]
            if "leg_l" in names:
                tracks["leg_l"] = [_kf(0.0), _kf(0.22, rx=-28 if not is_2d else 0), _kf(0.45, rx=-46 if not is_2d else 0), _kf(0.70, rx=22 if not is_2d else 0), _kf(1.0)]
            if "shin_l" in names:
                tracks["shin_l"] = [_kf(0.0), _kf(0.22, rx=38 if not is_2d else 0), _kf(0.45, rx=48 if not is_2d else 0), _kf(0.70, rx=16 if not is_2d else 0), _kf(1.0)]
            if "leg_r" in names:
                tracks["leg_r"] = [_kf(0.0), _kf(0.22, rx=24 if not is_2d else 0), _kf(0.45, rx=36 if not is_2d else 0), _kf(0.70, rx=-42 if not is_2d else 0), _kf(1.0)]
            if "shin_r" in names:
                tracks["shin_r"] = [_kf(0.0), _kf(0.22, rx=22 if not is_2d else 0), _kf(0.45, rx=28 if not is_2d else 0), _kf(0.70, rx=46 if not is_2d else 0), _kf(1.0)]
        else:
            if "root" in names:
                tracks["root"] = [_kf(0.0, dz=0), _kf(0.3, dz=0.08 if not is_2d else 0, rz=-6), _kf(0.55, dz=-0.12 if not is_2d else 0, rz=10), _kf(1.0, dz=0, rz=0)]
            if "spine" in names:
                tracks["spine"] = [_kf(0.0), _kf(0.3, ry=-18 if not is_2d else 0, rz=-10), _kf(0.55, ry=24 if not is_2d else 0, rz=14), _kf(1.0)]
            if "arm_r" in names:
                tracks["arm_r"] = [
                    _kf(0.0, rx=0, rz=0),
                    _kf(0.3, rx=-85 if not is_2d else 0, rz=-55),
                    _kf(0.55, rx=45 if not is_2d else 0, rz=65),
                    _kf(1.0, rx=0, rz=0),
                ]
            if "forearm_r" in names:
                tracks["forearm_r"] = [_kf(0.0), _kf(0.3, rz=-25), _kf(0.55, rz=35), _kf(1.0)]
            if "barrel" in names:
                tracks["barrel"] = [_kf(0.0), _kf(0.18, rz=-14, dx=-0.05), _kf(0.45, rz=4), _kf(1.0)]
            if "mid" in names:
                tracks["mid"] = [_kf(0.0), _kf(0.25, rz=-28), _kf(0.55, rz=36), _kf(1.0)]

    elif any(k in text for k in ("jump", "hop", "leap", "bounce")):
        h = 0.14 if is_2d else 0.45
        if "root" in names:
            tracks["root"] = [
                _kf(0.0, dy=0),
                _kf(0.2, dy=0.04 if is_2d else -0.08),
                _kf(0.5, dy=-h if is_2d else h),
                _kf(0.85, dy=0.03 if is_2d else -0.06),
                _kf(1.0, dy=0),
            ]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            if f"arm_{side}" in names:
                tracks[f"arm_{side}"] = [_kf(0.0), _kf(0.5, rx=-75 if not is_2d else 0, rz=-45 * sign), _kf(1.0)]
            if f"leg_{side}" in names:
                tracks[f"leg_{side}"] = [_kf(0.0), _kf(0.5, rx=30 if not is_2d else 0, rz=18 * sign), _kf(1.0)]

    elif any(k in text for k in ("death", "die", "fall", "collapse")):
        loop = False
        if "root" in names:
            tracks["root"] = [
                _kf(0.0, rx=0, rz=0, dy=0),
                _kf(0.4, rx=-35 if not is_2d else 0, rz=-35, dy=0.05 if is_2d else -0.15),
                _kf(1.0, rx=-88 if not is_2d else 0, rz=-86, dy=0.22 if is_2d else -0.78),
            ]
        if "head" in names:
            tracks["head"] = [_kf(0.0), _kf(0.5, rz=-20), _kf(1.0, rz=-30)]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            if f"arm_{side}" in names:
                tracks[f"arm_{side}"] = [_kf(0.0), _kf(1.0, rx=-25 if not is_2d else 0, rz=-40 * sign)]

    elif any(k in text for k in ("wave", "cheer", "taunt", "hello")):
        if "arm_r" in names:
            tracks["arm_r"] = [_kf(0.0, rx=-120 if not is_2d else 0, rz=-60), _kf(0.25, rx=-120 if not is_2d else 0, rz=-90), _kf(0.5, rx=-120 if not is_2d else 0, rz=-55), _kf(0.75, rx=-120 if not is_2d else 0, rz=-90), _kf(1.0, rx=-120 if not is_2d else 0, rz=-60)]
        if "forearm_r" in names:
            tracks["forearm_r"] = [_kf(0.0, rz=-20), _kf(0.25, rz=25), _kf(0.5, rz=-20), _kf(0.75, rz=25), _kf(1.0, rz=-20)]
        if "head" in names:
            tracks["head"] = [_kf(0.0, rz=-6), _kf(0.5, rz=6), _kf(1.0, rz=-6)]

    else:
        # Default: smooth idle breathing / sway / float
        bob = 0.025 if is_2d else 0.04
        if "root" in names:
            tracks["root"] = [_kf(0.0, dy=0, rz=-2), _kf(0.5, dy=-bob if is_2d else bob, rz=2), _kf(1.0, dy=0, rz=-2)]
        if "spine" in names:
            tracks["spine"] = [_kf(0.0, rz=-3), _kf(0.5, rz=3), _kf(1.0, rz=-3)]
        if "head" in names:
            tracks["head"] = [_kf(0.0, rz=4), _kf(0.5, rz=-4), _kf(1.0, rz=4)]
        if "mid" in names:
            tracks["mid"] = [_kf(0.0, rz=-8), _kf(0.5, rz=8), _kf(1.0, rz=-8)]
        for side, sign in (("l", 1.0), ("r", -1.0)):
            if f"arm_{side}" in names:
                tracks[f"arm_{side}"] = [_kf(0.0, rz=5 * sign), _kf(0.5, rz=-5 * sign), _kf(1.0, rz=5 * sign)]

    return {
        "name": slug,
        "prompt": prompt,
        "duration": float(duration),
        "fps": int(fps),
        "loop": bool(loop),
        "tracks": tracks,
    }


# ---------------------------------------------------------------------------
# 2D Forward Kinematics & Linear Blend Skinning (LBS) Renderer
# ---------------------------------------------------------------------------

def _kf_vals_2d(k: Dict[str, Any]) -> Tuple[float, float, float]:
    r = k.get("rot", [0.0, 0.0, 0.0])
    rz = float(r) if isinstance(r, (int, float)) else (float(r[2]) if len(r) >= 3 else (float(r[0]) if len(r) >= 1 else 0.0))
    p = k.get("pos", [0.0, 0.0, 0.0])
    if isinstance(p, (list, tuple)) and len(p) >= 2:
        dx, dy = float(p[0]), float(p[1])
    else:
        dx, dy = 0.0, 0.0
    return rz, dx, dy


def _sample_track(kfs: List[Dict[str, Any]], t: float) -> Tuple[float, float, float]:
    """Interpolate (rz_deg, dx, dy) at time t with smooth cosine easing."""
    if not kfs:
        return 0.0, 0.0, 0.0
    kfs_sorted = sorted(kfs, key=lambda k: float(k.get("t", 0.0)))
    if t <= float(kfs_sorted[0].get("t", 0.0)):
        return _kf_vals_2d(kfs_sorted[0])
    if t >= float(kfs_sorted[-1].get("t", 0.0)):
        return _kf_vals_2d(kfs_sorted[-1])
    for i in range(len(kfs_sorted) - 1):
        a, b = kfs_sorted[i], kfs_sorted[i + 1]
        ta, tb = float(a.get("t", 0.0)), float(b.get("t", 0.0))
        if ta <= t <= tb:
            span = max(1e-6, tb - ta)
            u = (t - ta) / span
            s = 0.5 - 0.5 * math.cos(u * math.pi)
            arza, adx, ady = _kf_vals_2d(a)
            brzb, bdx, bdy = _kf_vals_2d(b)
            return float(arza * (1 - s) + brzb * s), float(adx * (1 - s) + bdx * s), float(ady * (1 - s) + bdy * s)
    return 0.0, 0.0, 0.0


def _compute_2d_skin_weights(w: int, h: int, bones: List[Dict[str, Any]]) -> np.ndarray:
    """Compute smooth normalized skin weights (N_bones, H, W) using point-to-segment distances."""
    yy, xx = np.meshgrid(np.linspace(0.0, 1.0, h, dtype=np.float32), np.linspace(0.0, 1.0, w, dtype=np.float32), indexing="ij")
    n = len(bones)
    weights = np.zeros((n, h, w), dtype=np.float32)

    for i, b in enumerate(bones):
        ax, ay = float(b["head"][0]), float(b["head"][1])
        bx, by = float(b["tail"][0]), float(b["tail"][1])
        abx, aby = bx - ax, by - ay
        ab_len2 = abx * abx + aby * aby + 1e-6
        proj = np.clip(((xx - ax) * abx + (yy - ay) * aby) / ab_len2, 0.0, 1.0)
        cx = ax + proj * abx
        cy = ay + proj * aby
        dist2 = (xx - cx) ** 2 + (yy - cy) ** 2
        # Inverse-distance falloff
        weights[i] = 1.0 / np.power(dist2 + 0.0025, 2.2)

    w_sum = np.sum(weights, axis=0, keepdims=True) + 1e-8
    weights /= w_sum
    return weights


def _eval_bone_transforms_2d(
    bones: List[Dict[str, Any]],
    tracks: Dict[str, List[Dict[str, Any]]],
    t: float,
    w: int,
    h: int,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Compute world-space 2D affine transforms (R_2x2, t_2) relative to bind pose for each bone."""
    by_name = {b["name"]: b for b in bones}
    world_angle: Dict[str, float] = {}
    world_head: Dict[str, np.ndarray] = {}
    bind_head: Dict[str, np.ndarray] = {}

    for b in bones:
        bind_head[b["name"]] = np.array([b["head"][0] * w, b["head"][1] * h], dtype=np.float32)

    def resolve(name: str) -> None:
        if name in world_angle:
            return
        b = by_name[name]
        rz_deg, dx, dy = _sample_track(tracks.get(name, []), t)
        local_ang = math.radians(rz_deg)
        local_disp = np.array([dx * w, dy * h], dtype=np.float32)

        parent = b.get("parent")
        if parent and parent in by_name:
            resolve(parent)
            p_ang = world_angle[parent]
            p_head = world_head[parent]
            p_bind = bind_head[parent]
            offset = bind_head[name] - p_bind
            c, s = math.cos(p_ang), math.sin(p_ang)
            rot_off = np.array([c * offset[0] - s * offset[1], s * offset[0] + c * offset[1]], dtype=np.float32)
            world_head[name] = p_head + rot_off + local_disp
            world_angle[name] = p_ang + local_ang
        else:
            world_head[name] = bind_head[name] + local_disp
            world_angle[name] = local_ang

    for b in bones:
        resolve(b["name"])

    # For inverse mapping (dest -> src): p_src = R^T * (p_dst - world_head) + bind_head
    inv_xforms: List[Tuple[np.ndarray, np.ndarray]] = []
    for b in bones:
        nm = b["name"]
        ang = world_angle[nm]
        c, s = math.cos(-ang), math.sin(-ang)
        r_inv = np.array([[c, -s], [s, c]], dtype=np.float32)
        wh = world_head[nm]
        bh = bind_head[nm]
        inv_xforms.append((r_inv, bh - r_inv @ wh))
    return inv_xforms


def render_2d_animation(
    sprite_path: Path,
    skeleton: Dict[str, Any],
    anim_data: Dict[str, Any],
    out_dir: Path,
    pixel_art: bool = False,
) -> Dict[str, Any]:
    """Render an animated GIF and horizontal sprite sheet from a rigged 2D sprite."""
    out_dir.mkdir(parents=True, exist_ok=True)
    src_img = Image.open(sprite_path).convert("RGBA")
    w, h = src_img.size
    src_arr = np.array(src_img, dtype=np.float32)

    bones = skeleton.get("bones", [])
    if not bones:
        raise ValueError("Skeleton has no bones.")

    duration = max(0.2, float(anim_data.get("duration", 1.0)))
    fps = max(4, min(30, int(anim_data.get("fps", 12))))
    n_frames = max(4, int(round(duration * fps)))
    tracks = anim_data.get("tracks", {})

    weights = _compute_2d_skin_weights(w, h, bones)
    yy, xx = np.meshgrid(np.arange(h, dtype=np.float32), np.arange(w, dtype=np.float32), indexing="ij")

    frames: List[Image.Image] = []
    order = 0 if pixel_art else 1

    # #8 Per-Part Bone Binding (Zero Weight Bleeding for Layered 2D Characters & Weapons!)
    layer_order = [("leg_l", "leg_l"), ("leg_r", "leg_r"), ("arm_l", "arm_l"), ("torso", "spine"), ("arm_r", "arm_r"), ("head", "head")]
    bone_idx_by_name = {b["name"]: bi for bi, b in enumerate(bones)}
    part_layers: List[Tuple[int, np.ndarray, str]] = []
    for part_name, bone_name in layer_order:
        lp = out_dir / f"layer_{part_name}.png"
        if lp.exists():
            bi = bone_idx_by_name.get(bone_name, bone_idx_by_name.get("root", 0))
            la = np.array(Image.open(lp).convert("RGBA").resize((w, h), Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS), dtype=np.float32)
            part_layers.append((bi, la, "part"))

    # Also support user-painted multi-layer 2D Studio files (_paint_layers.json + layer_paint_*.png)
    paint_meta_p = out_dir / "_paint_layers.json"
    if not part_layers and paint_meta_p.exists():
        try:
            p_layers = json.loads(paint_meta_p.read_text(encoding="utf-8"))
            if isinstance(p_layers, list) and len(p_layers) >= 2:
                for idx, lm in enumerate(p_layers):
                    if not lm.get("visible", True):
                        continue
                    lp = out_dir / f"layer_paint_{idx}.png"
                    if not lp.exists():
                        continue
                    role = str(lm.get("role") or "body").lower()
                    if role == "weapon":
                        bi = bone_idx_by_name.get("arm_r", bone_idx_by_name.get("root", 0))
                    elif role == "slide":
                        bi = bone_idx_by_name.get("slide_bolt", bone_idx_by_name.get("root", 0))
                    elif role == "muzzle_flash":
                        bi = bone_idx_by_name.get("arm_r", bone_idx_by_name.get("root", 0))
                    elif role == "head":
                        bi = bone_idx_by_name.get("head", bone_idx_by_name.get("spine", 0))
                    else:
                        bi = bone_idx_by_name.get("spine", bone_idx_by_name.get("root", 0))
                    la = np.array(Image.open(lp).convert("RGBA").resize((w, h), Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS), dtype=np.float32)
                    part_layers.append((bi, la, role))
        except Exception:
            part_layers = []

    use_per_part = len(part_layers) >= 2

    # Detect peak recoil frames so "slide" layers kick back & "muzzle_flash" layers flash ONLY on firing frames!
    frame_motion: List[float] = []
    for fi in range(n_frames):
        t = (fi / n_frames) * duration if anim_data.get("loop", True) else (fi / max(1, n_frames - 1)) * duration
        inv_x = _eval_bone_transforms_2d(bones, tracks, t, w, h)
        mag = sum(float(np.hypot(r_inv[0, 1], t_inv[0] / max(1.0, w)) + abs(t_inv[1] / max(1.0, h))) for r_inv, t_inv in inv_x)
        frame_motion.append(mag)
    max_motion = max(frame_motion) if frame_motion else 0.0

    for fi in range(n_frames):
        t = (fi / n_frames) * duration if anim_data.get("loop", True) else (fi / max(1, n_frames - 1)) * duration
        inv_xforms = _eval_bone_transforms_2d(bones, tracks, t, w, h)
        is_fire_frame = max_motion > 0.05 and frame_motion[fi] >= max_motion * 0.65

        if use_per_part:
            comp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            for bi, la, role in part_layers:
                if role == "muzzle_flash" and not is_fire_frame:
                    continue
                r_inv, t_inv = inv_xforms[bi]
                bx = r_inv[0, 0] * xx + r_inv[0, 1] * yy + t_inv[0]
                by = r_inv[1, 0] * xx + r_inv[1, 1] * yy + t_inv[1]
                if role == "slide" and is_fire_frame:
                    # Crisp mechanical slide blowback without bending!
                    bx = bx + max(4.0, w * 0.055)
                coords = np.array([by, bx])
                part_fr = np.zeros((h, w, 4), dtype=np.uint8)
                for ch in range(4):
                    part_fr[..., ch] = np.clip(map_coordinates(la[..., ch], coords, order=order, mode="constant", cval=0.0), 0, 255).astype(np.uint8)
                comp.alpha_composite(Image.fromarray(part_fr, mode="RGBA"))
            frames.append(comp)
        else:
            src_x = np.zeros((h, w), dtype=np.float32)
            src_y = np.zeros((h, w), dtype=np.float32)
            for bi, (r_inv, t_inv) in enumerate(inv_xforms):
                wb = weights[bi]
                bx = r_inv[0, 0] * xx + r_inv[0, 1] * yy + t_inv[0]
                by = r_inv[1, 0] * xx + r_inv[1, 1] * yy + t_inv[1]
                src_x += wb * bx
                src_y += wb * by

            out_frame = np.zeros((h, w, 4), dtype=np.uint8)
            coords = np.array([src_y, src_x])
            for ch in range(4):
                sampled = map_coordinates(src_arr[..., ch], coords, order=order, mode="constant", cval=0.0)
                out_frame[..., ch] = np.clip(sampled, 0, 255).astype(np.uint8)

            frames.append(Image.fromarray(out_frame, mode="RGBA"))

    anim_name = re.sub(r"[^a-z0-9_]+", "_", anim_data.get("name", "anim").lower()).strip("_") or "anim"
    sheet_path = out_dir / f"anim_{anim_name}_sheet.png"
    gif_path = out_dir / f"anim_{anim_name}.gif"
    json_path = out_dir / f"anim_{anim_name}.json"

    # Build horizontal sprite sheet
    sheet = Image.new("RGBA", (w * n_frames, h), (0, 0, 0, 0))
    for i, fr in enumerate(frames):
        sheet.paste(fr, (i * w, 0))
    sheet.save(sheet_path)

    # Save animated GIF (with dark transparent disposal)
    frame_ms = int(round(1000.0 / fps))
    frames[0].save(
        gif_path,
        save_all=True,
        append_images=frames[1:],
        duration=frame_ms,
        loop=0 if anim_data.get("loop", True) else 1,
        disposal=2,
    )

    meta = {
        "name": anim_name,
        "dimension": "2d",
        "frame_width": w,
        "frame_height": h,
        "frame_count": n_frames,
        "fps": fps,
        "duration": duration,
        "loop": bool(anim_data.get("loop", True)),
        "gif_file": gif_path.name,
        "sheet_file": sheet_path.name,
        "per_part_binding": use_per_part,
        "animation": anim_data,
    }
    json_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta
