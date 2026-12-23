"""CodeForge Studio Pro — 2016 HD Seamless 4-Map PBR Texture Creator (Albedo + Normal + Roughness + AO).

Generates 100% tileable 1024x1024 or 2048x2048 PBR texture packs using periodic 2D trigonometric fBm
and material-specific procedural micro-geometry (cracked wet asphalt, concrete slabs, weathered brick,
brushed diamond-plate steel, cobblestone, and dark wood planks), optionally directed by the local AI.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
from .security import get_output_dir  # honours CODEFORGE_OUTPUT_DIR
OUTPUT_DIR = get_output_dir()

PBR_PRESETS: Dict[str, Dict[str, Any]] = {
    "wet_asphalt": {
        "material_type": "asphalt",
        "base_rgb": [36, 40, 48],
        "secondary_rgb": [54, 58, 66],
        "grime_rgb": [18, 20, 26],
        "roughness_min": 0.16,
        "roughness_max": 0.82,
        "crack_strength": 0.65,
        "wetness": 0.72,
        "bump_strength": 2.4,
        "tile_scale": 6,
    },
    "concrete_slabs": {
        "material_type": "concrete",
        "base_rgb": [108, 112, 118],
        "secondary_rgb": [84, 88, 94],
        "grime_rgb": [42, 44, 40],
        "roughness_min": 0.48,
        "roughness_max": 0.92,
        "crack_strength": 0.55,
        "wetness": 0.35,
        "bump_strength": 2.6,
        "tile_scale": 4,
    },
    "weathered_brick": {
        "material_type": "brick",
        "base_rgb": [128, 56, 44],
        "secondary_rgb": [96, 46, 38],
        "grime_rgb": [62, 60, 56],
        "roughness_min": 0.58,
        "roughness_max": 0.94,
        "crack_strength": 0.45,
        "wetness": 0.25,
        "bump_strength": 3.4,
        "tile_scale": 8,
    },
    "brushed_steel": {
        "material_type": "steel",
        "base_rgb": [112, 118, 126],
        "secondary_rgb": [76, 82, 90],
        "grime_rgb": [88, 52, 34],
        "roughness_min": 0.18,
        "roughness_max": 0.62,
        "crack_strength": 0.30,
        "wetness": 0.40,
        "bump_strength": 2.0,
        "tile_scale": 8,
    },
    "wood_planks": {
        "material_type": "wood",
        "base_rgb": [112, 78, 52],
        "secondary_rgb": [78, 52, 34],
        "grime_rgb": [34, 24, 18],
        "roughness_min": 0.52,
        "roughness_max": 0.88,
        "crack_strength": 0.40,
        "wetness": 0.20,
        "bump_strength": 2.8,
        "tile_scale": 6,
    },
    "cobblestone": {
        "material_type": "cobble",
        "base_rgb": [94, 96, 100],
        "secondary_rgb": [68, 72, 76],
        "grime_rgb": [38, 46, 34],
        "roughness_min": 0.36,
        "roughness_max": 0.88,
        "crack_strength": 0.50,
        "wetness": 0.50,
        "bump_strength": 3.6,
        "tile_scale": 8,
    },
}

SYSTEM_PBR_JSON = """You are the 2016 AAA PBR Material Director for CodeForge Studio Pro.
Given a texture prompt, return ONLY a compact single-line JSON object (no markdown, no explanation) with these exact keys:
{
  "material_type": "asphalt"|"concrete"|"brick"|"steel"|"wood"|"cobble",
  "base_rgb": [r,g,b],
  "secondary_rgb": [r,g,b],
  "grime_rgb": [r,g,b],
  "roughness_min": 0.10..0.75,
  "roughness_max": 0.55..0.98,
  "crack_strength": 0.0..1.0,
  "wetness": 0.0..1.0,
  "bump_strength": 1.2..4.5,
  "tile_scale": 4..10
}
Keep all RGB values 0..255 integers and realistic physically-based albedo values (not overly bright)."""


def _clamp_rgb(v: Any, fb: list) -> np.ndarray:
    if isinstance(v, (list, tuple)) and len(v) == 3:
        return np.array([max(0, min(255, int(float(c)))) for c in v], dtype=np.float32)
    return np.array(fb, dtype=np.float32)


def _periodic_fbm_2d(uu: np.ndarray, vv: np.ndarray, seed: int = 42, octaves: int = 5, base_freq: int = 2) -> np.ndarray:
    """100% tileable periodic 2D fBm using integer wave numbers so left/right & top/bottom edges match seamlessly!"""
    rng = np.random.RandomState(seed)
    acc = np.zeros_like(uu, dtype=np.float32)
    amp = 0.52
    norm = 0.0
    for oct_i in range(octaves):
        f_max = base_freq * (2 ** oct_i)
        layer = np.zeros_like(uu, dtype=np.float32)
        for _ in range(5):
            kx = int(rng.randint(-f_max, f_max + 1)) or 1
            ky = int(rng.randint(-f_max, f_max + 1)) or 1
            ph = float(rng.uniform(0, math.tau))
            layer += np.sin(uu * (kx * math.tau) + vv * (ky * math.tau) + ph)
        layer = (layer / 5.0) * 0.5 + 0.5
        acc += layer * amp
        norm += amp
        amp *= 0.52
    return np.clip(acc / max(norm, 1e-5), 0.0, 1.0)


def _height_to_normal(height: np.ndarray, strength: float = 2.5) -> Image.Image:
    """Compute seamless tangent-space normal map using periodic np.roll Sobel gradients."""
    h = height.astype(np.float32)
    # Periodic Sobel X & Y
    dx = (
        np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)
        + 0.5 * (np.roll(np.roll(h, -1, axis=0), -1, axis=1) - np.roll(np.roll(h, -1, axis=0), 1, axis=1))
        + 0.5 * (np.roll(np.roll(h, 1, axis=0), -1, axis=1) - np.roll(np.roll(h, 1, axis=0), 1, axis=1))
    ) * strength
    dy = (
        np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)
        + 0.5 * (np.roll(np.roll(h, -1, axis=0), -1, axis=1) - np.roll(np.roll(h, 1, axis=0), -1, axis=1))
        + 0.5 * (np.roll(np.roll(h, -1, axis=0), 1, axis=1) - np.roll(np.roll(h, 1, axis=0), 1, axis=1))
    ) * strength

    nx = -dx
    ny = -dy
    nz = np.ones_like(h, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len; ny *= inv_len; nz *= inv_len

    rgb = np.stack([(nx * 0.5 + 0.5) * 255.0, (ny * 0.5 + 0.5) * 255.0, (nz * 0.5 + 0.5) * 255.0], axis=-1)
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")


def _ask_ai_for_pbr_spec(prompt: str, base_spec: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    from .local_ai import chat_completion, _extract_json_block
    try:
        reply = chat_completion(
            system_prompt=SYSTEM_PBR_JSON,
            user_content=f"Design a 2016 HD seamless 4-map PBR texture for: {prompt}",
            temperature=0.30,
            max_tokens=260,
            timeout=90.0,
        )
        parsed = _extract_json_block(reply)
        if isinstance(parsed, dict):
            merged = dict(base_spec)
            merged.update({k: v for k, v in parsed.items() if k in base_spec})
            return merged, "ai-pbr-director (attempt 1)"
    except Exception:
        pass
    return base_spec, "procedural_pbr_hd"


def render_pbr_4map(spec: Dict[str, Any], size: int = 1024, seed: int = 2016) -> Dict[str, Image.Image]:
    """Render seamless Albedo, Normal, Roughness, and AO PIL images."""
    S = max(256, min(2048, int(size)))
    u = np.linspace(0.0, 1.0, S, endpoint=False, dtype=np.float32)
    uu, vv = np.meshgrid(u, u)

    mat_type = str(spec.get("material_type", "asphalt")).lower()
    c_base = _clamp_rgb(spec.get("base_rgb"), [48, 52, 60])
    c_sec = _clamp_rgb(spec.get("secondary_rgb"), [72, 76, 84])
    c_grime = _clamp_rgb(spec.get("grime_rgb"), [20, 22, 26])
    r_min = float(spec.get("roughness_min", 0.20))
    r_max = float(spec.get("roughness_max", 0.88))
    crack_s = float(spec.get("crack_strength", 0.50))
    wetness = float(spec.get("wetness", 0.45))
    bump_s = float(spec.get("bump_strength", 2.6))
    tiles = max(2, min(12, int(spec.get("tile_scale", 6))))

    macro = _periodic_fbm_2d(uu, vv, seed=seed, octaves=4, base_freq=2)
    micro = _periodic_fbm_2d(uu, vv, seed=seed + 31, octaves=4, base_freq=10)
    rng_g = np.random.RandomState(seed + 99)
    grain = rng_g.uniform(0.0, 1.0, size=(S, S)).astype(np.float32)

    # Material-specific periodic heightfield + crevice mask
    crevice = np.zeros((S, S), dtype=np.float32)
    if mat_type == "brick":
        row = np.floor(vv * tiles)
        col = np.floor((uu * (tiles // 2) + (row % 2) * 0.5)) % max(1, tiles // 2)
        brick_var = ((np.sin(row * 12.9898 + col * 78.233 + seed) * 43758.5453) % 1.0).astype(np.float32)
        u_shift = (uu * (tiles // 2) + (row % 2) * 0.5) % 1.0
        v_cell = (vv * tiles) % 1.0
        mortar = ((u_shift < 0.055) | (u_shift > 0.945) | (v_cell < 0.09) | (v_cell > 0.91)).astype(np.float32)
        crevice = mortar
        height = (1.0 - mortar * 0.72) * (0.62 + brick_var * 0.12 + macro * 0.18 + micro * 0.08)
        macro = np.clip(macro * 0.55 + brick_var * 0.45, 0.0, 1.0)
    elif mat_type == "concrete":
        u_c = (uu * tiles) % 1.0
        v_c = (vv * tiles) % 1.0
        joint = ((u_c < 0.018) | (u_c > 0.982) | (v_c < 0.018) | (v_c > 0.982)).astype(np.float32)
        crevice = joint
        height = (1.0 - joint * 0.65) * (0.55 + macro * 0.28 + micro * 0.12 + grain * 0.05)
    elif mat_type == "wood":
        u_p = (uu * tiles) % 1.0
        seam = ((u_p < 0.025) | (u_p > 0.975)).astype(np.float32)
        wood_grain = 0.5 + 0.5 * np.sin((uu * tiles * 5.0 + macro * 1.8) * math.tau)
        crevice = seam
        height = (1.0 - seam * 0.70) * (0.55 + wood_grain * 0.30 + micro * 0.15)
    elif mat_type == "steel":
        # Brushed directional steel + subtle bolted panel seams
        u_p = (uu * (tiles // 2)) % 1.0
        v_p = (vv * (tiles // 2)) % 1.0
        seam = ((u_p < 0.014) | (v_p < 0.014)).astype(np.float32)
        brush = _periodic_fbm_2d(uu * 0.25, vv * 3.0, seed=seed + 7, octaves=3, base_freq=8)
        crevice = seam
        height = (1.0 - seam * 0.55) * (0.60 + brush * 0.28 + micro * 0.12)
    elif mat_type == "cobble":
        gx = np.abs(np.sin(uu * tiles * math.pi))
        gy = np.abs(np.sin(vv * tiles * math.pi))
        stone = np.clip((gx * gy) ** 0.45, 0.0, 1.0)
        crevice = np.clip(1.0 - stone * 1.4, 0.0, 1.0)
        height = stone * (0.72 + micro * 0.20 + grain * 0.08)
    else:  # asphalt
        height = 0.50 + macro * 0.22 + micro * 0.16 + grain * 0.12

    # Sharp procedural cracks (periodic ridge noise!)
    if crack_s > 0.05:
        c_noise = _periodic_fbm_2d(uu, vv, seed=seed + 177, octaves=4, base_freq=3)
        cracks = np.clip(1.0 - np.abs(c_noise - 0.5) * 26.0, 0.0, 1.0) ** 1.8 * crack_s
        crevice = np.clip(crevice + cracks * 0.85, 0.0, 1.0)
        height = np.clip(height - cracks * 0.42, 0.0, 1.0)

    # 1. Albedo
    albedo = c_base * (1.0 - macro[..., None]) + c_sec * macro[..., None]
    albedo = albedo * (0.86 + micro[..., None] * 0.22 + (grain[..., None] - 0.5) * 0.10)
    albedo = albedo * (1.0 - crevice[..., None] * 0.72) + c_grime * (crevice[..., None] * 0.72)

    # Wet rain-puddle darkening & low-roughness patches!
    puddle_mask = np.clip((macro - (0.68 - wetness * 0.36)) / 0.18, 0.0, 1.0) * wetness
    albedo = albedo * (1.0 - puddle_mask[..., None] * 0.30)

    # 2. Roughness (low on wet puddles, high on cracks/aggregate)
    rough = r_min + (r_max - r_min) * np.clip(0.35 + micro * 0.45 + crevice * 0.35 - puddle_mask * 0.75, 0.0, 1.0)
    # 3. Ambient Occlusion (dark in joints/cracks/pores)
    ao = np.clip(1.0 - crevice * 0.72 - (1.0 - height) * 0.28, 0.12, 1.0)

    return {
        "albedo": Image.fromarray(np.clip(albedo, 0, 255).astype(np.uint8), mode="RGB"),
        "normal": _height_to_normal(height, strength=bump_s),
        "roughness": Image.fromarray(np.clip(rough * 255.0, 0, 255).astype(np.uint8), mode="L"),
        "ao": Image.fromarray(np.clip(ao * 255.0, 0, 255).astype(np.uint8), mode="L"),
    }


def generate_pbr_texture_asset(
    prompt: str,
    preset: str = "wet_asphalt",
    size: int = 1024,
    engine: str = "tiel",
    seed: Optional[int] = None,
    project_id: str = "default",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Generate a 2016 HD 4-Map Seamless PBR Texture set, save to output/, and return manifest."""
    from .security import safe_slug
    from .pipeline import _save_manifest

    t0 = time.monotonic()
    if seed is not None:
        sd = int(seed)
    else:
        _digest = hashlib.sha256(f"{prompt.strip().lower()}|{preset}|{size}|pbr_hd".encode("utf-8")).digest()
        sd = (int.from_bytes(_digest[:4], "big") % 99000) + 1000
    base_spec = dict(PBR_PRESETS.get(preset, PBR_PRESETS["wet_asphalt"]))
    used_engine = "procedural_pbr_hd"
    if engine == "tiel" and prompt.strip():
        base_spec, used_engine = _ask_ai_for_pbr_spec(prompt, base_spec)

    slug = safe_slug(prompt or preset, default="pbr_hd")
    aid = f"{time.strftime('%Y%m%d_%H%M%S')}_{slug}_pbrhd"
    adir = output_root / aid
    adir.mkdir(parents=True, exist_ok=True)

    maps = render_pbr_4map(base_spec, size=size, seed=sd)
    fn_alb = f"{slug}_albedo.png"
    fn_nor = f"{slug}_normal.png"
    fn_rgh = f"{slug}_roughness.png"
    fn_ao = f"{slug}_ao.png"
    maps["albedo"].save(adir / fn_alb)
    maps["normal"].save(adir / fn_nor)
    maps["roughness"].save(adir / fn_rgh)
    maps["ao"].save(adir / fn_ao)

    manifest = {
        "id": aid,
        "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        "engine": used_engine,
        "spec": {
            "prompt": prompt or preset,
            "category": "texture_2d",
            "archetype": f"pbr_hd_{base_spec.get('material_type', 'asphalt')}",
            "filename_slug": slug,
            "resolution": size,
            "seed": sd,
            "pbr_params": base_spec,
        },
        "files": {"diff": fn_alb, "nor": fn_nor, "rough": fn_rgh, "ao": fn_ao, "preview": fn_alb},
        "preview_file": fn_alb,
        "stats": {"width": size, "height": size, "maps": 4, "seamless": True},
        "rig": None,
        "animations": [],
        "tags": ["pbr", "hd", "seamless", "4map", preset],
        "favorite": False,
    }
    _save_manifest(adir, manifest)
    return manifest
