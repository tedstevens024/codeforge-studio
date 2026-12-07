"""Advanced 2D Asset Generators:
  - #6 Layered 2D Character Builder (separate limb PNGs for zero-stretch cutout rigging)
  - #7 2D Sprite Normal Map Generator (_n.png for dynamic 2D lighting)
  - #8 2D Auto-Tile / Tilemap Set Generator (16-tile terrain sheet + Godot/Tiled JSON)
  - #9 PBR Channel Packing (ORM, Unity MaskMap, DirectX Normal flip, WebP/JPG)
  - #17 Procedural 2D VFX Flipbook Generator (fire, smoke, explosion, blood_burst, electric, portal)
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy.ndimage import distance_transform_edt, gaussian_filter

from .prompt_parser import AssetSpec
from .sprites_2d import _pixelate_with_outline, _shade
from .textures_2d import _height_to_normal, tileable_fbm


# ---------------------------------------------------------------------------
# #7 2D Sprite Normal Map Generator (_n.png)
# ---------------------------------------------------------------------------

def generate_sprite_normal_map(sprite_path: Path, out_path: Path, bevel_px: float = 12.0) -> Path:
    """Compute a smooth tangent-space 2D normal map from an RGBA sprite's alpha silhouette + luminance."""
    with Image.open(sprite_path) as im:
        rgba = np.array(im.convert("RGBA"), dtype=np.float32)

    alpha = rgba[..., 3] / 255.0
    mask = alpha > 0.1
    # Distance inside silhouette creates rounded 3D-like pillow bevel
    dist = distance_transform_edt(mask).astype(np.float32)
    bevel = np.clip(dist / max(bevel_px, 1.0), 0.0, 1.0)
    bevel = np.sqrt(np.clip(2.0 * bevel - bevel * bevel, 0.0, 1.0))

    lum = (0.299 * rgba[..., 0] + 0.587 * rgba[..., 1] + 0.114 * rgba[..., 2]) / 255.0
    height = gaussian_filter(bevel * 0.78 + lum * 0.22 * mask, sigma=1.2)
    nor = _height_to_normal(height, strength=3.5)

    # Neutral flat normal (128, 128, 255) outside sprite
    out = np.zeros((rgba.shape[0], rgba.shape[1], 4), dtype=np.uint8)
    out[..., :3] = np.where(mask[..., None], nor, np.array([128, 128, 255], dtype=np.uint8))
    out[..., 3] = np.clip(rgba[..., 3], 0, 255).astype(np.uint8)
    Image.fromarray(out, mode="RGBA").save(out_path)
    return out_path


# ---------------------------------------------------------------------------
# #6 Layered 2D Character Builder (separate limb PNGs + composite + exact rig)
# ---------------------------------------------------------------------------

def generate_layered_character_2d(spec: AssetSpec, out_dir: Path) -> Dict[str, Any]:
    """Generate a 2D character as separate transparent limb layers + composite + pre-fitted skeleton."""
    out_dir.mkdir(parents=True, exist_ok=True)
    S = max(256, min(512, spec.resolution))
    c1, c2, c3 = spec.primary_color, spec.secondary_color, spec.accent_color
    outline = (20, 22, 26, 255)
    lw = max(3, S // 64)

    from .sprites_2d_extra import layered_character_layers
    layers: Dict[str, Image.Image] = layered_character_layers(S, spec, np.random.default_rng(spec.seed))

    # Composite in proper draw order
    composite = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    files: Dict[str, str] = {}
    for part_name in ("leg_l", "leg_r", "arm_l", "torso", "arm_r", "head"):
        lyr = layers[part_name]
        if spec.pixel_art:
            lyr = _pixelate_with_outline(lyr, min(spec.resolution, 128))
            if S > lyr.width:
                lyr = lyr.resize((S, S), Image.Resampling.NEAREST)
        composite = Image.alpha_composite(composite, lyr)
        p = out_dir / f"layer_{part_name}.png"
        lyr.save(p)
        files[f"layer_{part_name}"] = p.name

    comp_path = out_dir / f"{spec.filename_slug}.png"
    composite.save(comp_path)
    files["sprite"] = comp_path.name

    # Auto-generate 2D normal map too!
    nor_path = generate_sprite_normal_map(comp_path, out_dir / f"{spec.filename_slug}_n.png")
    files["normal_2d"] = nor_path.name

    # Pre-fitted exact skeleton
    skeleton = {
        "dimension": "2d",
        "preset": "layered_humanoid",
        "bones": [
            {"name": "root",  "parent": None,    "head": [0.50, 0.58], "tail": [0.50, 0.45]},
            {"name": "spine", "parent": "root",  "head": [0.50, 0.45], "tail": [0.50, 0.33]},
            {"name": "head",  "parent": "spine", "head": [0.50, 0.33], "tail": [0.50, 0.12]},
            {"name": "arm_l", "parent": "spine", "head": [0.35, 0.38], "tail": [0.20, 0.58]},
            {"name": "arm_r", "parent": "spine", "head": [0.65, 0.38], "tail": [0.80, 0.58]},
            {"name": "leg_l", "parent": "root",  "head": [0.42, 0.60], "tail": [0.41, 0.92]},
            {"name": "leg_r", "parent": "root",  "head": [0.58, 0.60], "tail": [0.59, 0.92]},
        ],
    }
    return {"files": files, "preview_name": comp_path.name, "rig": skeleton}


# ---------------------------------------------------------------------------
# #8 2D Auto-Tile / Tilemap Set Generator (4x4 16-tile terrain sheet + JSON)
# ---------------------------------------------------------------------------

def generate_autotile_set(spec: AssetSpec, out_dir: Path) -> Dict[str, Any]:
    """Generate a 4x4 (16-tile) 2D terrain auto-tileset PNG + JSON metadata + a sample-map preview."""
    from .tileset_terrain import generate_terrain_tileset
    return generate_terrain_tileset(spec, out_dir)


def _generate_autotile_set_legacy(spec: AssetSpec, out_dir: Path) -> Dict[str, Any]:
    """Original flat-colour 16-tile set (kept for reference)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tile_sz = max(32, min(128, spec.resolution // 4 if spec.resolution >= 256 else 64))
    rng = np.random.default_rng(spec.seed)

    # Synthesize seamless ground & top-crust textures
    fbm = tileable_fbm(tile_sz, base_freq=4, octaves=4, rng=rng)
    c_fill = np.array(spec.primary_color, dtype=np.float32) / 255.0
    c_edge = np.array(spec.accent_color, dtype=np.float32) / 255.0
    c_dark = np.array(spec.secondary_color, dtype=np.float32) / 255.0

    fill_rgb = np.clip((c_dark * 0.4 + c_fill * (0.6 + 0.45 * fbm[..., None])) * 255, 0, 255).astype(np.uint8)
    edge_rgb = np.clip((c_edge * (0.75 + 0.35 * fbm[..., None])) * 255, 0, 255).astype(np.uint8)

    sheet = Image.new("RGBA", (tile_sz * 4, tile_sz * 4), (0, 0, 0, 0))
    tile_meta: List[Dict[str, Any]] = []
    border = max(4, tile_sz // 6)

    # 4-bit bitmask: N=1, E=2, S=4, W=8 (1 = neighbor present, 0 = exposed edge)
    for mask in range(16):
        gx, gy = mask % 4, mask // 4
        tile = np.zeros((tile_sz, tile_sz, 4), dtype=np.uint8)
        tile[..., :3] = fill_rgb
        tile[..., 3] = 255

        has_n = bool(mask & 1)
        has_e = bool(mask & 2)
        has_s = bool(mask & 4)
        has_w = bool(mask & 8)

        if not has_n:
            tile[:border, :, :3] = edge_rgb[:border, :]
        if not has_s:
            tile[-border:, :, :3] = (fill_rgb[-border:, :] * 0.55).astype(np.uint8)
        if not has_w:
            tile[:, :border, :3] = (fill_rgb[:, :border] * 0.75).astype(np.uint8)
        if not has_e:
            tile[:, -border:, :3] = (fill_rgb[:, -border:] * 0.75).astype(np.uint8)

        sheet.paste(Image.fromarray(tile, mode="RGBA"), (gx * tile_sz, gy * tile_sz))
        tile_meta.append({"bitmask": mask, "grid_x": gx, "grid_y": gy, "N": has_n, "E": has_e, "S": has_s, "W": has_w})

    sheet_path = out_dir / f"{spec.filename_slug}_tileset.png"
    sheet.save(sheet_path)
    meta = {"tile_size": tile_sz, "columns": 4, "rows": 4, "format": "4bit_nesw_autotile", "tiles": tile_meta}
    meta_path = out_dir / f"{spec.filename_slug}_tileset.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return {"files": {"sprite": sheet_path.name, "tileset_json": meta_path.name}, "preview_name": sheet_path.name}


# ---------------------------------------------------------------------------
# #9 PBR Channel Packing (ORM, Unity MaskMap, DirectX Normal Flip, WebP/JPG)
# ---------------------------------------------------------------------------

def pack_pbr_channels(asset_dir: Path, files: Dict[str, str], slug: str, metallic_val: float = 0.2) -> Dict[str, str]:
    """Pack AO/Roughness/Metallic into glTF/Unreal ORM, Unity MaskMap, DirectX Normal, and WebP."""
    extra: Dict[str, str] = {}
    if "diff" not in files or "rough" not in files:
        return extra

    with Image.open(asset_dir / files["rough"]) as im_r:
        rough = np.array(im_r.convert("L"), dtype=np.uint8)
    h, w = rough.shape

    if "ao" in files and (asset_dir / files["ao"]).exists():
        with Image.open(asset_dir / files["ao"]) as im_a:
            ao = np.array(im_a.convert("L").resize((w, h)), dtype=np.uint8)
    else:
        ao = np.full((h, w), 255, dtype=np.uint8)

    metal = np.full((h, w), int(np.clip(metallic_val * 255, 0, 255)), dtype=np.uint8)

    # glTF / Unreal ORM: R=AO, G=Roughness, B=Metallic
    orm_path = asset_dir / f"{slug}_orm.png"
    Image.fromarray(np.stack([ao, rough, metal], axis=-1), mode="RGB").save(orm_path)
    extra["orm"] = orm_path.name

    # Unity URP/HDRP MaskMap: R=Metallic, G=AO, B=Detail(0), A=Smoothness(1-Roughness)
    smooth = (255 - rough).astype(np.uint8)
    detail = np.zeros((h, w), dtype=np.uint8)
    mask_path = asset_dir / f"{slug}_unity_maskmap.png"
    Image.fromarray(np.stack([metal, ao, detail, smooth], axis=-1), mode="RGBA").save(mask_path)
    extra["unity_maskmap"] = mask_path.name

    # DirectX Normal Map (flip Green channel)
    if "nor" in files and (asset_dir / files["nor"]).exists():
        with Image.open(asset_dir / files["nor"]) as im_n:
            nor = np.array(im_n.convert("RGB"), dtype=np.uint8)
        nor_dx = nor.copy()
        nor_dx[..., 1] = 255 - nor_dx[..., 1]
        dx_path = asset_dir / f"{slug}_nor_dx.png"
        Image.fromarray(nor_dx, mode="RGB").save(dx_path)
        extra["nor_dx"] = dx_path.name

    # WebP Albedo for ultra-light web games
    with Image.open(asset_dir / files["diff"]) as im_d:
        webp_path = asset_dir / f"{slug}_diff.webp"
        im_d.save(webp_path, format="WEBP", quality=88)
        extra["diff_webp"] = webp_path.name

    return extra


# ---------------------------------------------------------------------------
# #17 Procedural 2D VFX Flipbook Generator (fire, smoke, explosion, electric, portal)
# ---------------------------------------------------------------------------

def generate_vfx_flipbook(
    prompt: str,
    out_dir: Path,
    slug: str = "vfx",
    frame_size: int = 128,
    n_frames: int = 8,
    fps: int = 12,
    seed: int = 42,
) -> Dict[str, Any]:
    """Generate a looping transparent 2D VFX sprite sheet + animated GIF."""
    out_dir.mkdir(parents=True, exist_ok=True)
    text = prompt.lower()
    rng = np.random.default_rng(seed)

    if any(k in text for k in ("smoke", "fog", "cloud", "dust")):
        kind = "smoke"
    elif any(k in text for k in ("explosion", "blast", "boom", "burst")):
        kind = "explosion"
    elif any(k in text for k in ("blood", "gore", "splat")):
        kind = "blood_burst"
    elif any(k in text for k in ("electric", "lightning", "spark", "shock", "arc")):
        kind = "electric"
    elif any(k in text for k in ("portal", "magic", "vortex", "arcane", "plasma")):
        kind = "portal"
    else:
        kind = "fire"

    y, x = np.meshgrid(np.linspace(-1.0, 1.0, frame_size), np.linspace(-1.0, 1.0, frame_size), indexing="ij")
    r = np.sqrt(x * x + y * y) + 1e-6
    ang = np.arctan2(y, x)

    base_noise = tileable_fbm(frame_size, base_freq=4, octaves=4, rng=rng)
    frames: List[Image.Image] = []

    for fi in range(n_frames):
        phase = fi / n_frames
        shift = int(round(phase * frame_size))
        n_roll = np.roll(base_noise, -shift, axis=0)
        rgba = np.zeros((frame_size, frame_size, 4), dtype=np.uint8)

        if kind == "fire":
            flame = np.clip(1.0 - np.abs(x) * (1.8 + 0.9 * (1.0 - (y + 1.0) * 0.5)) - (1.0 - y) * 0.35 + (n_roll - 0.45) * 0.8, 0.0, 1.0)
            flame *= np.clip(1.0 - r * 0.85, 0.0, 1.0)
            rgba[..., 0] = np.clip(flame * 2.2 * 255, 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip(np.power(flame, 1.4) * 1.9 * 255, 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip(np.power(flame, 2.8) * 1.6 * 255, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.clip(np.power(flame, 0.65) * 255, 0, 255).astype(np.uint8)
        elif kind == "smoke":
            puff = np.clip((1.0 - r * (0.9 + 0.35 * phase)) + (n_roll - 0.5) * 0.7, 0.0, 1.0) * (1.0 - 0.45 * phase)
            val = np.clip((0.45 + 0.45 * puff) * 255, 0, 255).astype(np.uint8)
            rgba[..., 0] = val; rgba[..., 1] = val; rgba[..., 2] = np.clip(val * 1.05, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.clip(puff * 220, 0, 255).astype(np.uint8)
        elif kind == "explosion":
            rad = 0.25 + 0.72 * phase
            ring = np.clip(1.0 - np.abs(r - rad) * 3.8 + (n_roll - 0.5) * 0.5, 0.0, 1.0)
            core = np.clip(1.0 - r / max(rad, 0.1), 0.0, 1.0) * (1.0 - phase * 0.85)
            val = np.clip(ring * 0.8 + core, 0.0, 1.0)
            rgba[..., 0] = np.clip(val * 2.4 * 255, 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip(np.power(val, 1.6) * 2.0 * 255, 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip(np.power(val, 3.0) * 255, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.clip(val * (1.0 - 0.4 * phase) * 255, 0, 255).astype(np.uint8)
        elif kind == "blood_burst":
            rad = 0.22 + 0.70 * phase
            splat = np.clip((rad - r) * 3.0 + (n_roll - 0.48) * 1.1, 0.0, 1.0) * (1.0 - 0.35 * phase)
            rgba[..., 0] = np.clip((0.55 + 0.35 * splat) * 255, 0, 255).astype(np.uint8)
            rgba[..., 1] = 18; rgba[..., 2] = 22
            rgba[..., 3] = np.clip(splat * 255, 0, 255).astype(np.uint8)
        elif kind == "electric":
            bolt = np.exp(-np.abs(np.sin(ang * 5.0 + phase * 6.28 + n_roll * 5.0)) * 7.0) * np.clip(1.0 - r, 0.0, 1.0)
            rgba[..., 0] = np.clip(bolt * 160, 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip(bolt * 240, 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip(np.power(bolt, 0.5) * 255, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.clip(np.power(bolt, 0.6) * 255, 0, 255).astype(np.uint8)
        else:  # portal
            swirl = 0.5 + 0.5 * np.sin(ang * 4.0 + r * 10.0 - phase * 2.0 * math.pi + n_roll * 3.0)
            ring = np.exp(-((r - 0.55) ** 2) * 14.0) * (0.4 + 0.6 * swirl)
            rgba[..., 0] = np.clip((0.35 + 0.65 * swirl) * ring * 255, 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip(0.35 * ring * 255, 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip(1.3 * ring * 255, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.clip(np.power(ring, 0.6) * 255, 0, 255).astype(np.uint8)

        frames.append(Image.fromarray(rgba, mode="RGBA"))

    sheet = Image.new("RGBA", (frame_size * n_frames, frame_size), (0, 0, 0, 0))
    for i, fr in enumerate(frames):
        sheet.paste(fr, (i * frame_size, 0))
    sheet_p = out_dir / f"{slug}_vfx_sheet.png"
    gif_p = out_dir / f"{slug}_vfx.gif"
    sheet.save(sheet_p)
    frames[0].save(gif_p, save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0, disposal=2)
    return {
        "kind": kind,
        "frame_size": frame_size,
        "frame_count": n_frames,
        "fps": fps,
        "files": {"sprite": sheet_p.name, "vfx_gif": gif_p.name},
        "preview_name": gif_p.name,
    }
