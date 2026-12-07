"""Material-aware 16-tile terrain autotiles (4-bit N/E/S/W masks) with organic, seam-matched edges.

Side view (platformers): exposed tops get a lip (grass, snow, moss) and the body gets a dark rim.
Top view (RPG / top-down / isometric ground): every exposed side gets the same rim treatment.
Also renders a sample map built from the tiles, so the preview shows how the set actually looks in a level.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image

from .prompt_parser import COLOR_KEYWORDS, AssetSpec
from .textures_2d import tileable_fbm

MATERIALS = (
    ("lava", ("lava", "magma", "molten")),
    ("water", ("water", "ocean", "sea", "lake", "river", "pond")),
    ("snow", ("snow", "snowy", "ice", "icy", "frozen", "winter", "arctic")),
    ("sand", ("sand", "desert", "beach", "dune")),
    ("wood", ("wood", "wooden", "plank", "planks", "bridge", "deck")),
    ("metal", ("metal", "steel", "iron", "industrial", "sci-fi", "scifi", "factory")),
    ("brick", ("brick", "bricks", "castle", "wall")),
    ("stone", ("stone", "dungeon", "rock", "cave", "cobble", "cobblestone", "flagstone", "ruins")),
    ("grass", ("grass", "grassy", "meadow", "forest", "jungle", "field", "hill")),
    ("dirt", ("dirt", "mud", "soil", "earth", "ground")),
)

# fill, dark, lip/accent
PALETTE = {
    "grass": ((122, 86, 56), (70, 46, 30), (86, 168, 64)),
    "dirt": ((128, 92, 60), (74, 52, 34), (150, 112, 74)),
    "stone": ((128, 128, 132), (66, 66, 74), (156, 156, 160)),
    "brick": ((150, 74, 56), (82, 44, 36), (196, 190, 176)),
    "sand": ((222, 196, 140), (166, 138, 90), (240, 220, 170)),
    "snow": ((112, 118, 128), (60, 64, 74), (240, 246, 252)),
    "wood": ((150, 104, 62), (84, 56, 32), (176, 128, 80)),
    "metal": ((120, 128, 140), (60, 64, 74), (180, 186, 196)),
    "water": ((50, 120, 190), (28, 64, 120), (190, 230, 250)),
    "lava": ((230, 90, 20), (120, 30, 10), (255, 220, 90)),
}


def material_of(text: str) -> str:
    for mat, words in MATERIALS:
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in words):
            return mat
    return "grass"


def _fill_texture(mat: str, T: int, rng: np.random.Generator, fill: np.ndarray, dark: np.ndarray, acc: np.ndarray) -> np.ndarray:
    """Seamless T x T RGB float texture for the tile body."""
    n1 = tileable_fbm(T, base_freq=4, octaves=4, rng=rng)
    n2 = tileable_fbm(T, base_freq=8, octaves=3, rng=rng)
    yy, xx = np.mgrid[0:T, 0:T].astype(np.float32)
    base = fill[None, None, :] * (0.82 + 0.3 * n1[..., None])
    if mat in ("grass", "dirt", "sand", "snow"):
        # Pebbles / grains
        pebbles = (n2 > 0.78).astype(np.float32)
        base = base * (1 - 0.25 * pebbles[..., None]) + acc[None, None, :] * 0.0
        if mat == "sand":
            base *= (0.94 + 0.08 * np.sin((yy + n1 * 6) * (2 * np.pi * 3 / T)))[..., None]
    elif mat in ("stone", "brick"):
        rows = 4 if mat == "brick" else 2
        rh = T / rows
        r = np.floor(yy / rh)
        cols = 2 if mat == "brick" else 2
        cw = T / cols
        xs = (xx + (r % 2) * cw * 0.5) % T
        mortar_w = max(1.0, T / 32)
        my = np.minimum(yy % rh, rh - (yy % rh))
        mx = np.minimum(xs % cw, cw - (xs % cw))
        mortar = (np.minimum(my, mx) < mortar_w).astype(np.float32)
        # Per-block tint
        bid = (r * 7 + np.floor(xs / cw) * 3) % 5
        tint = 0.88 + 0.06 * bid
        block = fill[None, None, :] * (tint * (0.85 + 0.25 * n1))[..., None]
        bevel = np.clip(np.minimum(my, mx) / (mortar_w * 3), 0, 1)
        block *= (0.8 + 0.2 * bevel)[..., None]
        mcol = (acc if mat == "brick" else dark)[None, None, :] * (0.7 + 0.3 * n2[..., None])
        base = block * (1 - mortar[..., None]) + mcol * mortar[..., None]
    elif mat == "wood":
        ph = T / 4
        r = np.floor(yy / ph)
        gap = (np.minimum(yy % ph, ph - yy % ph) < max(1.0, T / 48)).astype(np.float32)
        grain = 0.9 + 0.12 * np.sin(xx * (2 * np.pi * 2 / T) + n1 * 8 + r * 1.7)
        base = fill[None, None, :] * (grain * (0.9 + 0.08 * (r % 3)))[..., None]
        base = base * (1 - gap[..., None]) + dark[None, None, :] * gap[..., None]
    elif mat == "metal":
        pw = T / 2
        seam = (np.minimum(np.minimum(yy % pw, pw - yy % pw), np.minimum(xx % pw, pw - xx % pw)) < max(1.0, T / 64)).astype(np.float32)
        base = fill[None, None, :] * (0.9 + 0.12 * n2[..., None])
        for cx in (pw * 0.15, pw * 0.85, pw * 1.15, pw * 1.85):
            for cy in (pw * 0.15, pw * 0.85, pw * 1.15, pw * 1.85):
                d = np.hypot(xx - cx, yy - cy)
                base = np.where((d < T / 40)[..., None], acc[None, None, :], base)
        base = base * (1 - seam[..., None]) + dark[None, None, :] * seam[..., None]
    elif mat in ("water", "lava"):
        waves = np.sin((xx * 0.7 + yy) * (2 * np.pi * 2 / T) + n1 * 5)
        base = fill[None, None, :] * (0.85 + 0.15 * waves[..., None]) + acc[None, None, :] * (np.clip(waves - 0.75, 0, 1) * 1.6)[..., None]
    return np.clip(base, 0, 255)


def _edge_noise(T: int, rng: np.random.Generator) -> np.ndarray:
    """Periodic 1D noise (length T) in 0..1, identical for every tile so neighbouring edges line up."""
    t = np.arange(T) / T
    v = np.zeros(T)
    for k, amp in ((2, 0.5), (4, 0.3), (8, 0.2)):
        ph = rng.uniform(0, 2 * np.pi)
        v += amp * (0.5 + 0.5 * np.sin(2 * np.pi * k * t + ph))
    return v


def _tile(mask: int, T: int, body: np.ndarray, mat: str, side_view: bool, fill, dark, acc, en: np.ndarray, blades: np.ndarray) -> np.ndarray:
    has = {"N": bool(mask & 1), "E": bool(mask & 2), "S": bool(mask & 4), "W": bool(mask & 8)}
    yy, xx = np.mgrid[0:T, 0:T].astype(np.float32)
    inf = np.full((T, T), 1e9, np.float32)
    ragged = max(2.0, T / 14)
    # Ragged distance to each exposed side (noise indexed along the side, so edges match between tiles).
    dN = yy - en[xx.astype(int)] * ragged if not has["N"] else inf
    dS = (T - 1 - yy) - en[(T - 1 - xx).astype(int)] * ragged if not has["S"] else inf
    dW = xx - en[(T - 1 - yy).astype(int)] * ragged if not has["W"] else inf
    dE = (T - 1 - xx) - en[yy.astype(int)] * ragged if not has["E"] else inf
    if side_view:
        # Sides and bottom stay straighter in side view (solid ground under a grass lip).
        dS = (T - 1 - yy) - en[(T - 1 - xx).astype(int)] * ragged * 0.4 if not has["S"] else inf
    d = np.minimum.reduce([dN, dS, dW, dE])
    rgb = body.copy()
    alpha = np.ones((T, T), np.float32)
    outline = max(1.0, T / 32)
    rim = T * 0.22
    # Interior darkening toward exposed edges (ambient occlusion)
    shade = 0.62 + 0.38 * np.clip(d / rim, 0, 1)
    rgb *= shade[..., None]
    lip_mat = mat in ("grass", "snow") or (mat == "dirt")
    if lip_mat and not has["N"]:
        lip_depth = T * (0.28 if mat != "dirt" else 0.12)
        lip_edge = lip_depth + (blades[xx.astype(int)] - 0.5) * T * 0.14
        in_lip = (dN < lip_edge) & (dN >= 0)
        lip_col = acc[None, None, :] * (0.85 + 0.3 * np.clip(1 - dN / lip_depth, 0, 1))[..., None]
        rgb = np.where(in_lip[..., None], lip_col, rgb)
        under = (dN >= lip_edge) & (dN < lip_edge + outline * 1.5)
        rgb = np.where(under[..., None], acc[None, None, :] * 0.45, rgb)
    if not side_view and lip_mat:
        for dd, ok in ((dS, not has["S"]), (dW, not has["W"]), (dE, not has["E"])):
            if ok:
                band = (dd >= 0) & (dd < T * 0.16)
                rgb = np.where(band[..., None], acc[None, None, :] * (0.8 + 0.2 * np.clip(dd / (T * 0.16), 0, 1))[..., None], rgb)
    if mat in ("water", "lava") and not side_view:
        foam = (d >= 0) & (d < T * 0.08)
        rgb = np.where(foam[..., None], acc[None, None, :], rgb)
    # Outline and cut-out outside the ragged edge
    edge = (d >= 0) & (d < outline)
    rgb = np.where(edge[..., None], dark[None, None, :] * 0.5, rgb)
    alpha[d < 0] = 0.0
    out = np.zeros((T, T, 4), np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[..., 3] = (alpha * 255).astype(np.uint8)
    return out


def _sample_map(rng: np.random.Generator, W: int = 14, H: int = 9, side_view: bool = True) -> np.ndarray:
    g = np.zeros((H, W), bool)
    if side_view:
        heights = np.clip(np.round(3 + np.cumsum(rng.integers(-1, 2, W)) * 0.6), 2, H - 3).astype(int)
        for x, h in enumerate(heights):
            g[H - h:, x] = True
        # Floating platforms
        for _ in range(2):
            px, py, pw = int(rng.integers(1, W - 5)), int(rng.integers(1, 3)), int(rng.integers(3, 5))
            g[py, px:px + pw] = True
    else:
        yy, xx = np.mgrid[0:H, 0:W]
        for _ in range(3):
            cx, cy, r = rng.uniform(3, W - 3), rng.uniform(2, H - 2), rng.uniform(2.0, 3.4)
            g |= ((xx - cx) ** 2 / 1.4 + (yy - cy) ** 2) < r * r
    return g


def generate_terrain_tileset(spec: AssetSpec, out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    text = (spec.prompt or "").lower()
    mat = material_of(text)
    side_view = bool(re.search(r"\b(platformer|platform|side|sidescroller|side-scroller|metroidvania)\b", text)) or (
        not re.search(r"\b(top.?down|rpg|overworld|isometric|top view|birds.?eye)\b", text) and mat in ("grass", "dirt", "snow"))
    T = max(16, min(128, spec.resolution // 4 if spec.resolution >= 64 else 32))
    if spec.pixel_art:
        T = min(T, 32)
    rng = np.random.default_rng(spec.seed)
    fill, dark, acc = (np.array(c, np.float32) for c in PALETTE[mat])
    if any(re.search(rf"\b{re.escape(k)}\b", text) for k in COLOR_KEYWORDS):
        fill = np.array(spec.primary_color, np.float32)
        acc = np.array(spec.accent_color, np.float32)
    body = _fill_texture(mat, T, rng, fill, dark, acc)
    en = _edge_noise(T, rng)
    blades = np.clip(_edge_noise(T, rng) + rng.uniform(-0.25, 0.25, T), 0, 1)

    sheet = Image.new("RGBA", (T * 4, T * 4), (0, 0, 0, 0))
    tiles: Dict[int, Image.Image] = {}
    meta: List[Dict[str, Any]] = []
    for mask in range(16):
        im = Image.fromarray(_tile(mask, T, body, mat, side_view, fill, dark, acc, en, blades), "RGBA")
        if mat == "lava":
            glow = im.copy()
        tiles[mask] = im
        gx, gy = mask % 4, mask // 4
        sheet.paste(im, (gx * T, gy * T))
        meta.append({"bitmask": mask, "grid_x": gx, "grid_y": gy, "N": bool(mask & 1), "E": bool(mask & 2),
                     "S": bool(mask & 4), "W": bool(mask & 8)})
    slug = spec.filename_slug
    sheet_path = out_dir / f"{slug}_tileset.png"
    sheet.save(sheet_path)

    # Sample level made from the tiles.
    g = _sample_map(rng, side_view=side_view)
    H, W = g.shape
    bg = (118, 170, 220) if side_view else tuple(int(c * 0.45) for c in dark)
    if mat in ("stone", "brick", "metal") and side_view:
        bg = (40, 38, 50)
    prev = Image.new("RGBA", (W * T, H * T), bg + (255,))
    for y in range(H):
        for x in range(W):
            if not g[y, x]:
                continue
            m = (1 if y > 0 and g[y - 1, x] else 0) | (2 if x < W - 1 and g[y, x + 1] else 0) | \
                (4 if y < H - 1 and g[y + 1, x] else 0) | (8 if x > 0 and g[y, x - 1] else 0)
            prev.alpha_composite(tiles[m], (x * T, y * T))
    scale = max(1, 512 // (W * T))
    if scale > 1:
        prev = prev.resize((W * T * scale, H * T * scale), Image.Resampling.NEAREST)
    prev_path = out_dir / f"{slug}_tileset_preview.png"
    prev.save(prev_path)

    info = {"tile_size": T, "columns": 4, "rows": 4, "format": "4bit_nesw_autotile", "material": mat,
            "view": "side" if side_view else "top_down",
            "bit_order": "N=1, E=2, S=4, W=8 (bit set = same terrain on that side); index = bitmask; grid_x = mask % 4, grid_y = mask // 4",
            "tiles": meta}
    meta_path = out_dir / f"{slug}_tileset.json"
    meta_path.write_text(json.dumps(info, indent=2), encoding="utf-8")

    # Tiled (.tmx) level of the sample map: gid = bitmask + 1 (0 = empty).
    rows = []
    for y in range(H):
        row = []
        for x in range(W):
            if not g[y, x]:
                row.append("0")
                continue
            m = (1 if y > 0 and g[y - 1, x] else 0) | (2 if x < W - 1 and g[y, x + 1] else 0) | \
                (4 if y < H - 1 and g[y + 1, x] else 0) | (8 if x > 0 and g[y, x - 1] else 0)
            row.append(str(m + 1))
        rows.append(",".join(row))
    tmx = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<map version="1.10" orientation="orthogonal" renderorder="right-down" width="{W}" height="{H}" '
           f'tilewidth="{T}" tileheight="{T}" infinite="0">\n'
           f' <tileset firstgid="1" name="{slug}" tilewidth="{T}" tileheight="{T}" tilecount="16" columns="4">\n'
           f'  <image source="{sheet_path.name}" width="{T * 4}" height="{T * 4}"/>\n </tileset>\n'
           f' <layer id="1" name="Terrain" width="{W}" height="{H}">\n  <data encoding="csv">\n'
           + ",\n".join(rows) + "\n  </data>\n </layer>\n</map>\n")
    tmx_path = out_dir / f"{slug}_level.tmx"
    tmx_path.write_text(tmx, encoding="utf-8")
    return {"files": {"sprite": sheet_path.name, "tileset_json": meta_path.name, "preview": prev_path.name, "tmx_level": tmx_path.name},
            "preview_name": prev_path.name, "stats": {"material": mat, "view": info["view"], "tile_size": T}}
