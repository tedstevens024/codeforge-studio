"""CodeForge Studio Pro — 360° Seamless Equirectangular Skybox Creator (Procedural + Local AI Director).

Generates seamless 2:1 equirectangular panoramas (1024x512 or 2048x1024) using periodic cylindrical
3D-direction fBm noise so x=0 and x=W wrap with ZERO visible seam in Three.js, Godot, Unity, and Unreal.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
from .security import get_output_dir  # honours CODEFORGE_OUTPUT_DIR
OUTPUT_DIR = get_output_dir()

SKYBOX_PRESETS: Dict[str, Dict[str, Any]] = {
    "stormy_apocalypse_city": {
        "zenith_rgb": [8, 12, 24],
        "mid_rgb": [18, 26, 44],
        "horizon_rgb": [54, 42, 48],
        "ground_rgb": [10, 12, 16],
        "cloud_density": 0.72,
        "cloud_rgb": [36, 44, 62],
        "cloud_rim_rgb": [120, 74, 58],
        "celestial": "moon",
        "celestial_rgb": [220, 234, 255],
        "celestial_elev": 0.34,
        "celestial_azim": 0.22,
        "stars": 0.55,
        "city_silhouette": True,
        "fire_glow": 0.75,
        "fire_rgb": [235, 92, 34],
    },
    "blood_moon_night": {
        "zenith_rgb": [14, 6, 14],
        "mid_rgb": [36, 12, 22],
        "horizon_rgb": [92, 24, 28],
        "ground_rgb": [12, 6, 10],
        "cloud_density": 0.65,
        "cloud_rgb": [42, 16, 24],
        "cloud_rim_rgb": [195, 48, 42],
        "celestial": "moon",
        "celestial_rgb": [255, 86, 68],
        "celestial_elev": 0.28,
        "celestial_azim": 0.50,
        "stars": 0.70,
        "city_silhouette": True,
        "fire_glow": 0.45,
        "fire_rgb": [220, 40, 30],
    },
    "cyberpunk_neon_rain": {
        "zenith_rgb": [6, 10, 26],
        "mid_rgb": [16, 22, 54],
        "horizon_rgb": [52, 26, 86],
        "ground_rgb": [8, 10, 18],
        "cloud_density": 0.68,
        "cloud_rgb": [28, 34, 68],
        "cloud_rim_rgb": [56, 189, 248],
        "celestial": "moon",
        "celestial_rgb": [165, 225, 255],
        "celestial_elev": 0.38,
        "celestial_azim": 0.72,
        "stars": 0.35,
        "city_silhouette": True,
        "fire_glow": 0.85,
        "fire_rgb": [236, 72, 153],
    },
    "golden_sunset": {
        "zenith_rgb": [24, 48, 96],
        "mid_rgb": [96, 84, 118],
        "horizon_rgb": [244, 142, 72],
        "ground_rgb": [28, 22, 20],
        "cloud_density": 0.55,
        "cloud_rgb": [110, 74, 88],
        "cloud_rim_rgb": [255, 196, 112],
        "celestial": "sun",
        "celestial_rgb": [255, 232, 170],
        "celestial_elev": 0.10,
        "celestial_azim": 0.50,
        "stars": 0.05,
        "city_silhouette": False,
        "fire_glow": 0.0,
        "fire_rgb": [255, 150, 60],
    },
    "alien_nebula": {
        "zenith_rgb": [8, 18, 32],
        "mid_rgb": [22, 54, 68],
        "horizon_rgb": [72, 138, 118],
        "ground_rgb": [10, 16, 20],
        "cloud_density": 0.60,
        "cloud_rgb": [32, 92, 104],
        "cloud_rim_rgb": [120, 240, 195],
        "celestial": "moon",
        "celestial_rgb": [180, 255, 230],
        "celestial_elev": 0.42,
        "celestial_azim": 0.35,
        "stars": 0.95,
        "city_silhouette": False,
        "fire_glow": 0.25,
        "fire_rgb": [56, 220, 180],
    },
    "overcast_warzone": {
        "zenith_rgb": [36, 40, 46],
        "mid_rgb": [58, 62, 68],
        "horizon_rgb": [98, 94, 88],
        "ground_rgb": [24, 24, 22],
        "cloud_density": 0.85,
        "cloud_rgb": [66, 70, 76],
        "cloud_rim_rgb": [145, 132, 115],
        "celestial": "none",
        "celestial_rgb": [220, 220, 210],
        "celestial_elev": 0.30,
        "celestial_azim": 0.40,
        "stars": 0.0,
        "city_silhouette": True,
        "fire_glow": 0.50,
        "fire_rgb": [215, 105, 42],
    },
}

SYSTEM_SKYBOX_JSON = """You are the 360-degree Skybox Art Director for CodeForge Studio Pro.
Given a user's skybox prompt, return ONLY a compact single-line JSON object (no markdown, no explanation) with these exact keys:
{
  "zenith_rgb": [r,g,b],
  "mid_rgb": [r,g,b],
  "horizon_rgb": [r,g,b],
  "ground_rgb": [r,g,b],
  "cloud_density": 0.0..1.0,
  "cloud_rgb": [r,g,b],
  "cloud_rim_rgb": [r,g,b],
  "celestial": "moon"|"sun"|"none",
  "celestial_rgb": [r,g,b],
  "celestial_elev": 0.08..0.65,
  "celestial_azim": 0.0..1.0,
  "stars": 0.0..1.0,
  "city_silhouette": true|false,
  "fire_glow": 0.0..1.0,
  "fire_rgb": [r,g,b]
}
Keep all RGB values 0..255 integers. For dark horror/zombie night cities, keep zenith dark ([6..16, 10..22, 20..36]), subtle warm/amber fire glow near the horizon, dramatic storm clouds (0.65..0.82), and a crisp pale moon."""


def _clamp_rgb(val: Any, fallback: list) -> np.ndarray:
    if isinstance(val, (list, tuple)) and len(val) == 3:
        return np.array([max(0, min(255, int(float(c)))) for c in val], dtype=np.float32)
    return np.array(fallback, dtype=np.float32)


def _periodic_fbm_3d(dx: np.ndarray, dy: np.ndarray, dz: np.ndarray, seed: int = 42, octaves: int = 5) -> np.ndarray:
    """Fast vectorized seamless spherical fBm noise using 3D unit-sphere direction vectors (ZERO equirectangular seam!)."""
    rng = np.random.RandomState(seed)
    acc = np.zeros_like(dx, dtype=np.float32)
    amp = 0.52
    freq = 2.4
    norm = 0.0
    for _ in range(octaves):
        # Random 3D wave vectors on sphere — inherently 100% periodic in longitude!
        k = rng.randn(6, 3).astype(np.float32) * freq
        ph = rng.uniform(0, math.tau, size=(6,)).astype(np.float32)
        layer = np.zeros_like(dx, dtype=np.float32)
        for j in range(6):
            layer += np.sin(dx * k[j, 0] + dy * k[j, 1] + dz * k[j, 2] + ph[j])
        layer = (layer / 6.0) * 0.5 + 0.5
        acc += layer * amp
        norm += amp
        amp *= 0.52
        freq *= 2.08
    return np.clip(acc / max(norm, 1e-5), 0.0, 1.0)


def _ask_ai_for_skybox_spec(prompt: str, base_spec: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Use the local AI to direct the skybox lighting, clouds, mood, and colors in ~3 seconds."""
    from .local_ai import chat_completion, _extract_json_block
    try:
        reply = chat_completion(
            system_prompt=SYSTEM_SKYBOX_JSON,
            user_content=f"Design a 360-degree equirectangular skybox for: {prompt}",
            temperature=0.35,
            max_tokens=320,
            timeout=90.0,
        )
        parsed = _extract_json_block(reply)
        if isinstance(parsed, dict):
            merged = dict(base_spec)
            merged.update({k: v for k, v in parsed.items() if k in base_spec})
            return merged, "ai-skybox-director (attempt 1)"
    except Exception:
        pass
    return base_spec, "procedural_skybox"


def render_equirectangular_skybox(spec: Dict[str, Any], width: int = 2048, seed: int = 1337) -> Image.Image:
    """Render a seamless 2:1 equirectangular 360° skybox panorama (width x width/2)."""
    W = max(512, min(4096, int(width)))
    H = W // 2

    # Spherical coordinates: theta in [0, 2pi), phi in [pi/2 (zenith), -pi/2 (nadir)]
    u = np.linspace(0.0, 1.0, W, endpoint=False, dtype=np.float32)
    v = np.linspace(0.0, 1.0, H, dtype=np.float32)
    uu, vv = np.meshgrid(u, v)
    theta = uu * math.tau
    phi = (0.5 - vv) * math.pi  # +pi/2 top, 0 horizon, -pi/2 bottom

    cos_p = np.cos(phi)
    dx = cos_p * np.cos(theta)
    dy = np.sin(phi)
    dz = cos_p * np.sin(theta)

    zenith = _clamp_rgb(spec.get("zenith_rgb"), [8, 12, 24])
    mid = _clamp_rgb(spec.get("mid_rgb"), [18, 26, 44])
    horizon = _clamp_rgb(spec.get("horizon_rgb"), [54, 42, 48])
    ground = _clamp_rgb(spec.get("ground_rgb"), [10, 12, 16])

    # 1. Smooth Atmospheric Sky Gradient
    img = np.zeros((H, W, 3), dtype=np.float32)
    sky_mask = dy >= 0.0
    t_sky = np.clip(dy, 0.0, 1.0)
    # Blend horizon -> mid -> zenith
    t_low = np.clip(t_sky / 0.28, 0.0, 1.0) ** 0.72
    t_hi = np.clip((t_sky - 0.22) / 0.78, 0.0, 1.0) ** 0.85
    sky_col = horizon * (1.0 - t_low[..., None]) + mid * t_low[..., None]
    sky_col = sky_col * (1.0 - t_hi[..., None]) + zenith * t_hi[..., None]

    # Ground hemisphere gradient
    t_gnd = np.clip(-dy / 0.35, 0.0, 1.0) ** 0.65
    gnd_col = (horizon * 0.55) * (1.0 - t_gnd[..., None]) + ground * t_gnd[..., None]
    img = np.where(sky_mask[..., None], sky_col, gnd_col)

    # 2. Distant Horizon Fire / Neon Glow Plumes (periodic in theta!)
    fire_glow = float(spec.get("fire_glow", 0.0))
    if fire_glow > 0.01:
        fire_rgb = _clamp_rgb(spec.get("fire_rgb"), [235, 92, 34])
        plume_wave = (
            0.45 * (0.5 + 0.5 * np.sin(theta * 2.0 + 0.7))
            + 0.35 * (0.5 + 0.5 * np.sin(theta * 5.0 - 1.2))
            + 0.20 * (0.5 + 0.5 * np.cos(theta * 7.0 + 2.1))
        )
        plume_h = np.exp(-((dy - 0.025) / 0.14) ** 2) * (dy > -0.06)
        glow_mask = np.clip(plume_wave * plume_h * fire_glow * 0.85, 0.0, 0.95)
        img = img + fire_rgb * glow_mask[..., None] * 0.68

    # 3. Starfield (upper hemisphere, crisp twinkling pinpoint stars)
    stars_amt = float(spec.get("stars", 0.0))
    if stars_amt > 0.02:
        rng_s = random.Random(seed + 77)
        num_stars = int(900 * stars_amt)
        for _ in range(num_stars):
            sx = rng_s.randint(0, W - 1)
            sy = rng_s.randint(2, int(H * 0.44))
            br = rng_s.uniform(135, 255) * (1.0 - (sy / (H * 0.50)) ** 1.6)
            tint = rng_s.choice([(1.0, 0.96, 0.90), (0.85, 0.92, 1.0), (1.0, 1.0, 1.0)])
            img[sy, sx, 0] = min(255.0, img[sy, sx, 0] + br * tint[0])
            img[sy, sx, 1] = min(255.0, img[sy, sx, 1] + br * tint[1])
            img[sy, sx, 2] = min(255.0, img[sy, sx, 2] + br * tint[2])

    # 4. Celestial Body (Moon or Sun disc + soft multi-layer atmospheric halo)
    cel_kind = str(spec.get("celestial", "moon")).lower()
    if cel_kind in ("moon", "sun"):
        cel_rgb = _clamp_rgb(spec.get("celestial_rgb"), [220, 234, 255])
        elev = max(0.05, min(0.75, float(spec.get("celestial_elev", 0.34)))) * (math.pi * 0.5)
        azim = float(spec.get("celestial_azim", 0.22)) * math.tau
        cx, cy, cz = math.cos(elev) * math.cos(azim), math.sin(elev), math.cos(elev) * math.sin(azim)
        dot = np.clip(dx * cx + dy * cy + dz * cz, -1.0, 1.0)
        ang = np.arccos(dot)
        disc_r = 0.036 if cel_kind == "moon" else 0.048
        disc = np.clip((disc_r - ang) / 0.008, 0.0, 1.0)
        halo_inner = np.exp(-((ang / 0.14) ** 2)) * 0.52
        halo_outer = np.exp(-((ang / 0.42) ** 2)) * 0.22
        img = img + cel_rgb * (halo_inner + halo_outer)[..., None]
        img = img * (1.0 - disc[..., None]) + cel_rgb * disc[..., None]

    # 5. Seamless 360° Volumetric Storm Clouds (with rim-lit undersides!)
    cloud_d = float(spec.get("cloud_density", 0.65))
    if cloud_d > 0.02:
        cloud_rgb = _clamp_rgb(spec.get("cloud_rgb"), [36, 44, 62])
        rim_rgb = _clamp_rgb(spec.get("cloud_rim_rgb"), [120, 74, 58])
        # Stretch vertically slightly for realistic layered stratus/cumulus decks
        n1 = _periodic_fbm_3d(dx * 1.15, dy * 2.6, dz * 1.15, seed=seed, octaves=5)
        n2 = _periodic_fbm_3d(dx * 2.4 + 1.3, dy * 4.5, dz * 2.4 - 0.7, seed=seed + 19, octaves=4)
        cloud_raw = n1 * 0.68 + n2 * 0.32
        thresh = 0.66 - cloud_d * 0.34
        alpha = np.clip((cloud_raw - thresh) / 0.26, 0.0, 1.0) ** 1.35
        # Fade clouds smoothly near horizon and vanish below horizon
        horizon_fade = np.clip((dy - 0.01) / 0.16, 0.0, 1.0)
        alpha = alpha * horizon_fade * min(0.92, cloud_d + 0.18)
        # Rim-light lower edges of clouds facing horizon fire/moonlight
        rim_factor = np.clip((0.28 - dy) / 0.26, 0.0, 1.0) * (1.0 - np.clip(n2, 0.0, 1.0)) * 0.85
        c_col = cloud_rgb * (1.0 - rim_factor[..., None]) + rim_rgb * rim_factor[..., None]
        img = img * (1.0 - alpha[..., None]) + c_col * alpha[..., None]

    pil_img = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), mode="RGB")

    # 6. Optional 360° Distant Ruined City Skyline Silhouette + Tiny Glowing Windows
    if bool(spec.get("city_silhouette", True)):
        draw = ImageDraw.Draw(pil_img)
        rng_c = random.Random(seed + 404)
        horiz_y = H // 2
        x = 0
        while x < W:
            bw = rng_c.randint(max(10, W // 96), max(22, W // 36))
            bh = rng_c.randint(int(H * 0.03), int(H * 0.14))
            # Dark silhouette building slightly below & above horizon
            shade = rng_c.randint(8, 17)
            draw.rectangle([x, horiz_y - bh, min(W - 1, x + bw), horiz_y + int(H * 0.04)], fill=(shade, shade + 2, shade + 6))
            # Occasional roof antenna / water tower
            if rng_c.random() < 0.35 and bw > 14:
                ax = x + bw // 2
                draw.line([(ax, horiz_y - bh), (ax, horiz_y - bh - rng_c.randint(6, 18))], fill=(shade + 6, shade + 8, shade + 12), width=1)
                if rng_c.random() < 0.5:
                    draw.ellipse([ax - 2, horiz_y - bh - 18, ax + 2, horiz_y - bh - 14], fill=(255, 40, 36))
            # Sparse lit windows (amber/cyan)
            for wy in range(horiz_y - bh + 5, horiz_y - 3, 6):
                for wx in range(x + 3, min(W - 3, x + bw - 3), 5):
                    if rng_c.random() < 0.11:
                        wc = rng_c.choice([(255, 200, 110), (240, 150, 70), (140, 210, 255)])
                        draw.rectangle([wx, wy, wx + 2, wy + 2], fill=wc)
            x += bw + rng_c.randint(0, max(2, W // 260))

    return pil_img


def generate_skybox_asset(
    prompt: str,
    preset: str = "stormy_apocalypse_city",
    width: int = 2048,
    engine: str = "tiel",
    seed: Optional[int] = None,
    project_id: str = "default",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Generate a 360° Skybox, save into CodeForge output/ with recipe.json, and return the manifest."""
    from .security import safe_slug
    from .pipeline import _save_manifest

    t0 = time.monotonic()
    if seed is not None:
        sd = int(seed)
    else:
        _digest = hashlib.sha256(f"{prompt.strip().lower()}|{preset}|{width}|skybox".encode("utf-8")).digest()
        sd = (int.from_bytes(_digest[:4], "big") % 99000) + 1000
    base_spec = dict(SKYBOX_PRESETS.get(preset, SKYBOX_PRESETS["stormy_apocalypse_city"]))
    used_engine = "procedural_skybox"
    if engine == "tiel" and prompt.strip():
        base_spec, used_engine = _ask_ai_for_skybox_spec(prompt, base_spec)

    slug = safe_slug(prompt or preset, default="skybox")
    aid = f"{time.strftime('%Y%m%d_%H%M%S')}_{slug}_skybox"
    adir = output_root / aid
    adir.mkdir(parents=True, exist_ok=True)

    im = render_equirectangular_skybox(base_spec, width=width, seed=sd)
    fn = f"{slug}_skybox.png"
    im.save(adir / fn)

    manifest = {
        "id": aid,
        "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        "engine": used_engine,
        "spec": {
            "prompt": prompt or preset,
            "category": "texture_2d",
            "archetype": "skybox_360",
            "filename_slug": slug,
            "resolution": width,
            "seed": sd,
            "skybox_params": base_spec,
        },
        "files": {"skybox": fn, "diff": fn, "preview": fn},
        "preview_file": fn,
        "stats": {"width": im.width, "height": im.height, "mapping": "equirectangular_360"},
        "rig": None,
        "animations": [],
        "tags": ["skybox", "360", "equirectangular", preset],
        "favorite": False,
    }
    _save_manifest(adir, manifest)
    return manifest
