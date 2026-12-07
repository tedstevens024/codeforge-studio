"""Pure-code 2D seamless PBR texture generator using NumPy, SciPy, and Pillow.

Generates 100% tileable PBR texture maps:
  - Albedo / Diffuse (*_diff.png)
  - Tangent-space Normal (*_nor.png)
  - Roughness (*_rough.png)
  - Height / Bump (*_bump.png)
  - Ambient Occlusion (*_ao.png)
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

from .prompt_parser import AssetSpec


# ---------------------------------------------------------------------------
# Periodic (100% seamless tileable) procedural noise primitives
# ---------------------------------------------------------------------------

def _fade(t: np.ndarray) -> np.ndarray:
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def tileable_value_noise(size: int, freq_x: int, freq_y: int, rng: np.random.Generator) -> np.ndarray:
    """Bilinear quintic-interpolated periodic value noise on [0, 1]."""
    size = max(2, int(round(size)))
    freq_x = max(1, int(round(freq_x)))
    freq_y = max(1, int(round(freq_y)))
    grid = rng.random((freq_y, freq_x), dtype=np.float32)
    y = np.linspace(0.0, freq_y, size, endpoint=False, dtype=np.float32)
    x = np.linspace(0.0, freq_x, size, endpoint=False, dtype=np.float32)
    yy, xx = np.meshgrid(y, x, indexing="ij")

    y0 = np.floor(yy).astype(np.int32) % freq_y
    x0 = np.floor(xx).astype(np.int32) % freq_x
    y1 = (y0 + 1) % freq_y
    x1 = (x0 + 1) % freq_x

    ty = _fade(yy - np.floor(yy))
    tx = _fade(xx - np.floor(xx))

    c00 = grid[y0, x0]
    c10 = grid[y0, x1]
    c01 = grid[y1, x0]
    c11 = grid[y1, x1]

    top = c00 * (1.0 - tx) + c10 * tx
    bot = c01 * (1.0 - tx) + c11 * tx
    return top * (1.0 - ty) + bot * ty


def tileable_fbm(
    size: int,
    base_freq: int = 4,
    octaves: int = 5,
    persistence: float = 0.5,
    rng: np.random.Generator | None = None,
    aspect_x: float = 1.0,
    aspect_y: float = 1.0,
    seed: int | None = None,
    **_extra,
) -> np.ndarray:
    if seed is not None:
        rng = np.random.default_rng(int(seed))
    elif rng is None:
        rng = np.random.default_rng(0)
    size = max(2, int(round(size)))
    base_freq = max(1, int(round(base_freq)))
    octaves = max(1, min(8, int(round(octaves))))
    out = np.zeros((size, size), dtype=np.float32)
    amp = 1.0
    total_amp = 0.0
    for i in range(octaves):
        fx = max(2, int(round(base_freq * (2 ** i) * aspect_x)))
        fy = max(2, int(round(base_freq * (2 ** i) * aspect_y)))
        out += tileable_value_noise(size, fx, fy, rng) * amp
        total_amp += amp
        amp *= persistence
    out /= max(total_amp, 1e-6)
    return np.clip(out, 0.0, 1.0)


def tileable_voronoi(
    size: int,
    cells: int = 8,
    rng: np.random.Generator | None = None,
    jitter: float = 0.85,
    seed: int | None = None,
    **_extra,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Periodic Voronoi cellular noise returning (f1, edge_dist, cell_id_norm)."""
    if seed is not None:
        rng = np.random.default_rng(int(seed))
    elif rng is None:
        rng = np.random.default_rng(0)
    size = max(2, int(round(size)))
    cells = max(1, int(round(cells)))
    pts_y = (np.arange(cells)[:, None] + 0.5 + (rng.random((cells, cells)) - 0.5) * jitter) % cells
    pts_x = (np.arange(cells)[None, :] + 0.5 + (rng.random((cells, cells)) - 0.5) * jitter) % cells
    cell_vals = rng.random((cells, cells), dtype=np.float32)

    y = np.linspace(0.0, cells, size, endpoint=False, dtype=np.float32)
    x = np.linspace(0.0, cells, size, endpoint=False, dtype=np.float32)
    yy, xx = np.meshgrid(y, x, indexing="ij")

    cy = np.floor(yy).astype(np.int32)
    cx = np.floor(xx).astype(np.int32)

    f1 = np.full((size, size), 1e9, dtype=np.float32)
    f2 = np.full((size, size), 1e9, dtype=np.float32)
    cid = np.zeros((size, size), dtype=np.float32)

    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            ny = (cy + dy) % cells
            nx = (cx + dx) % cells
            py = pts_y[ny, nx]
            px = pts_x[ny, nx]

            diff_y = np.abs(yy - py)
            diff_y = np.minimum(diff_y, cells - diff_y)
            diff_x = np.abs(xx - px)
            diff_x = np.minimum(diff_x, cells - diff_x)
            dist = np.sqrt(diff_y * diff_y + diff_x * diff_x)

            better1 = dist < f1
            f2 = np.where(better1, f1, np.minimum(f2, dist))
            f1 = np.where(better1, dist, f1)
            cid = np.where(better1, cell_vals[ny, nx], cid)

    edge = np.clip(f2 - f1, 0.0, 1.0)
    return np.clip(f1, 0.0, 1.0), edge, cid


def _height_to_normal(height: np.ndarray, strength: float = 3.5) -> np.ndarray:
    """Convert tileable heightfield [0,1] into OpenGL tangent-space normal map [0,255]."""
    # Periodic central differences (Sobel-like)
    gx = (
        np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)
        + 0.5 * (np.roll(np.roll(height, -1, axis=1), -1, axis=0) - np.roll(np.roll(height, 1, axis=1), -1, axis=0))
        + 0.5 * (np.roll(np.roll(height, -1, axis=1), 1, axis=0) - np.roll(np.roll(height, 1, axis=1), 1, axis=0))
    ) * 0.5
    gy = (
        np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)
        + 0.5 * (np.roll(np.roll(height, -1, axis=0), -1, axis=1) - np.roll(np.roll(height, 1, axis=0), -1, axis=1))
        + 0.5 * (np.roll(np.roll(height, -1, axis=0), 1, axis=1) - np.roll(np.roll(height, 1, axis=0), 1, axis=1))
    ) * 0.5

    nx = -gx * strength
    ny = -gy * strength
    nz = np.ones_like(height)
    length = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx /= length
    ny /= length
    nz /= length

    rgb = np.stack([(nx * 0.5 + 0.5), (ny * 0.5 + 0.5), (nz * 0.5 + 0.5)], axis=-1)
    return np.clip(rgb * 255.0, 0, 255).astype(np.uint8)


def _height_to_ao(height: np.ndarray, radius: float = 4.0) -> np.ndarray:
    """Compute seamless local ambient occlusion from heightfield."""
    blurred = gaussian_filter(height, sigma=radius, mode="wrap")
    cavity = np.clip((height - blurred) * 2.4 + 0.85, 0.25, 1.0)
    return np.clip(cavity * 255.0, 0, 255).astype(np.uint8)


def _rgb_vec(rgb: Tuple[int, int, int]) -> np.ndarray:
    return np.array(rgb, dtype=np.float32) / 255.0


def _lerp_color(c1: np.ndarray, c2: np.ndarray, t: np.ndarray) -> np.ndarray:
    t3 = np.clip(t, 0.0, 1.0)[..., None]
    return c1 * (1.0 - t3) + c2 * t3


# ---------------------------------------------------------------------------
# Archetype material builders -> (albedo_f32, height_f32, roughness_f32)
# ---------------------------------------------------------------------------

def _gen_metal_plate(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)

    y, x = np.meshgrid(np.linspace(0, 1, size, endpoint=False), np.linspace(0, 1, size, endpoint=False), indexing="ij")
    # Diamond plate / industrial floor pattern
    tiles = 8
    u = (x * tiles) % 1.0
    v = (y * tiles) % 1.0
    cell_parity = ((np.floor(x * tiles).astype(np.int32) + np.floor(y * tiles).astype(np.int32)) % 2) == 0

    du = np.where(cell_parity, u - 0.5, v - 0.5)
    dv = np.where(cell_parity, v - 0.5, u - 0.5)
    # Angled diamond lug
    a = (du + dv) * 0.7071
    b = (du - dv) * 0.7071
    lug = np.clip(1.0 - np.sqrt((a / 0.24) ** 2 + (b / 0.085) ** 2), 0.0, 1.0)
    lug = np.power(lug, 0.45)

    # Panel seams & rivets
    seam = np.minimum(np.minimum(x, 1.0 - x), np.minimum(y, 1.0 - y))
    seam_mask = np.clip(seam / 0.015, 0.0, 1.0)

    brush = tileable_fbm(size, base_freq=8, octaves=5, rng=rng, aspect_x=3.0, aspect_y=0.5)
    grime = tileable_fbm(size, base_freq=4, octaves=4, rng=rng)

    height = 0.42 + 0.42 * lug + 0.08 * brush
    height *= (0.55 + 0.45 * seam_mask)

    albedo = _lerp_color(c2, c1, 0.55 + 0.35 * lug + 0.15 * brush - 0.2 * grime)
    albedo *= (0.6 + 0.4 * seam_mask)[..., None]
    rough = np.clip(0.32 + 0.35 * grime - 0.18 * lug, 0.12, 0.92)
    return albedo, height, rough


def _gen_bricks(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    rows, cols = 8, 4
    y, x = np.meshgrid(np.linspace(0, rows, size, endpoint=False), np.linspace(0, cols, size, endpoint=False), indexing="ij")
    row_idx = np.floor(y).astype(np.int32) % rows
    x_shifted = (x + (row_idx % 2) * 0.5) % cols
    col_idx = np.floor(x_shifted).astype(np.int32) % cols

    fy = y - np.floor(y)
    fx = x_shifted - np.floor(x_shifted)

    mortar_y = 0.08
    mortar_x = 0.045
    edge_y = np.minimum(fy, 1.0 - fy)
    edge_x = np.minimum(fx, 1.0 - fx)
    brick_mask = np.clip(np.minimum(edge_y / mortar_y, edge_x / mortar_x), 0.0, 1.0)
    brick_mask = np.power(brick_mask, 0.45)

    # Per-brick color variation
    brick_var = rng.random((rows, cols), dtype=np.float32)
    per_brick = brick_var[row_idx, col_idx]

    n_coarse = tileable_fbm(size, base_freq=6, octaves=5, rng=rng)
    n_fine = tileable_fbm(size, base_freq=24, octaves=3, rng=rng)

    brick_col = _lerp_color(c3, c1, per_brick * 0.7 + n_coarse * 0.3)
    brick_col *= (0.85 + 0.25 * n_fine)[..., None]
    mortar_col = c2 * (0.75 + 0.3 * n_fine)[..., None]

    albedo = _lerp_color(mortar_col[..., 0:1] * 0 + mortar_col, brick_col, brick_mask)
    albedo = mortar_col * (1.0 - brick_mask[..., None]) + brick_col * brick_mask[..., None]
    height = 0.18 + 0.65 * brick_mask + 0.12 * n_coarse + 0.05 * n_fine
    rough = np.clip(0.88 - 0.16 * brick_mask + 0.12 * n_fine, 0.45, 0.98)
    return albedo, height, rough


def _gen_tiles(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)

    grid = 6
    y, x = np.meshgrid(np.linspace(0, grid, size, endpoint=False), np.linspace(0, grid, size, endpoint=False), indexing="ij")
    ry = np.floor(y).astype(np.int32) % grid
    rx = np.floor(x).astype(np.int32) % grid
    fy = y - np.floor(y)
    fx = x - np.floor(x)

    grout = 0.055
    mask = np.clip(np.minimum(np.minimum(fy, 1.0 - fy), np.minimum(fx, 1.0 - fx)) / grout, 0.0, 1.0)
    mask = np.power(mask, 0.35)

    tile_var = rng.random((grid, grid), dtype=np.float32)[ry, rx]
    noise = tileable_fbm(size, base_freq=8, octaves=4, rng=rng)
    fine = tileable_fbm(size, base_freq=24, octaves=3, rng=rng)

    tile_col = c1 * (0.78 + 0.26 * tile_var + 0.14 * noise)[..., None]
    grout_col = c2 * (0.65 + 0.3 * fine)[..., None]
    albedo = grout_col * (1.0 - mask[..., None]) + tile_col * mask[..., None]

    height = 0.2 + 0.68 * mask + 0.06 * noise
    rough = np.clip(0.85 * (1.0 - mask) + (0.28 + 0.22 * noise) * mask, 0.12, 0.96)
    return albedo, height, rough


def _gen_concrete(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    n1 = tileable_fbm(size, base_freq=4, octaves=6, persistence=0.55, rng=rng)
    n2 = tileable_fbm(size, base_freq=16, octaves=4, persistence=0.5, rng=rng)
    _, edge, _ = tileable_voronoi(size, cells=6, rng=rng)
    pitting = np.clip((n2 - 0.62) * 3.5, 0.0, 1.0)

    albedo = _lerp_color(c2, c1, n1)
    albedo = _lerp_color(albedo, c3, np.clip((n2 - 0.5) * 0.7, 0.0, 0.35))
    albedo *= (1.0 - 0.18 * pitting)[..., None]

    height = 0.55 * n1 + 0.35 * n2 - 0.2 * pitting + 0.1 * np.clip(edge, 0, 0.5)
    height = np.clip(height, 0.0, 1.0)
    rough = np.clip(0.72 + 0.22 * n2 + 0.1 * pitting, 0.5, 0.98)
    return albedo, height, rough


def _gen_wood_planks(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    planks = 6
    y, x = np.meshgrid(np.linspace(0, planks, size, endpoint=False), np.linspace(0, 1, size, endpoint=False), indexing="ij")
    p_idx = np.floor(y).astype(np.int32) % planks
    fy = y - np.floor(y)

    # Staggered vertical joints
    offsets = rng.random(planks, dtype=np.float32)
    fx = (x + offsets[p_idx]) % 1.0

    seam_y = np.clip(np.minimum(fy, 1.0 - fy) / 0.04, 0.0, 1.0)
    seam_x = np.clip(np.minimum(fx, 1.0 - fx) / 0.012, 0.0, 1.0)
    plank_mask = np.minimum(seam_y, seam_x)

    # Wood grain (stretched along X)
    warp = tileable_fbm(size, base_freq=4, octaves=4, rng=rng)
    grain_raw = tileable_fbm(size, base_freq=4, octaves=5, rng=rng, aspect_x=0.5, aspect_y=6.0)
    rings = 0.5 + 0.5 * np.sin((grain_raw * 14.0 + warp * 5.0) * np.pi)
    fine = tileable_fbm(size, base_freq=16, octaves=3, rng=rng, aspect_x=0.5, aspect_y=4.0)

    plank_tone = rng.uniform(0.78, 1.15, size=planks).astype(np.float32)[p_idx]
    albedo = _lerp_color(c2, c1, rings * 0.7 + fine * 0.3)
    albedo = _lerp_color(albedo, c3, np.clip(rings - 0.65, 0.0, 1.0) * 0.6)
    albedo *= (plank_tone * (0.35 + 0.65 * plank_mask))[..., None]

    height = (0.2 + 0.6 * plank_mask) + 0.14 * rings + 0.06 * fine
    height = np.clip(height, 0.0, 1.0)
    rough = np.clip(0.62 + 0.25 * (1.0 - rings) + 0.15 * (1.0 - plank_mask), 0.35, 0.95)
    return albedo, height, rough


def _gen_stone_blocks(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    f1, edge, cid = tileable_voronoi(size, cells=7, rng=rng, jitter=0.75)
    n1 = tileable_fbm(size, base_freq=8, octaves=5, rng=rng)
    stone_mask = np.clip(edge / 0.08, 0.0, 1.0)

    stone_col = _lerp_color(c2, c1, cid * 0.65 + n1 * 0.35)
    stone_col = _lerp_color(stone_col, c3, np.clip(n1 - 0.55, 0.0, 0.45))
    mortar_col = c2 * 0.45
    albedo = mortar_col * (1.0 - stone_mask[..., None]) + stone_col * stone_mask[..., None]

    height = 0.15 + 0.65 * stone_mask * (1.0 - 0.25 * f1) + 0.18 * n1
    rough = np.clip(0.78 + 0.18 * n1 - 0.1 * stone_mask, 0.45, 0.98)
    return albedo, np.clip(height, 0, 1), rough


def _gen_grass(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    macro = tileable_fbm(size, base_freq=4, octaves=5, rng=rng)
    blades = tileable_fbm(size, base_freq=28, octaves=4, rng=rng, aspect_x=1.6, aspect_y=0.7)
    tufts = tileable_fbm(size, base_freq=12, octaves=3, rng=rng)

    albedo = _lerp_color(c2, c1, macro * 0.6 + blades * 0.4)
    albedo = _lerp_color(albedo, c3, np.clip((blades * tufts - 0.28) * 2.5, 0.0, 0.7))
    height = np.clip(0.35 * macro + 0.45 * blades + 0.2 * tufts, 0.0, 1.0)
    rough = np.clip(0.78 + 0.18 * (1.0 - blades), 0.6, 0.98)
    return albedo, height, rough


def _gen_dirt(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    n1 = tileable_fbm(size, base_freq=5, octaves=6, persistence=0.58, rng=rng)
    f1, _, cid = tileable_voronoi(size, cells=16, rng=rng)
    pebbles = np.clip((0.38 - f1) * 3.0, 0.0, 1.0)

    albedo = _lerp_color(c2, c1, n1)
    albedo = _lerp_color(albedo, c3, pebbles * (0.4 + 0.5 * cid))
    height = np.clip(0.55 * n1 + 0.45 * pebbles, 0.0, 1.0)
    rough = np.clip(0.84 + 0.14 * n1 - 0.15 * pebbles, 0.6, 0.98)
    return albedo, height, rough


def _gen_hazard_stripes(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)

    y, x = np.meshgrid(np.linspace(0, 1, size, endpoint=False), np.linspace(0, 1, size, endpoint=False), indexing="ij")
    stripes = 6
    phase = ((x + y) * stripes) % 1.0
    stripe_mask = (phase < 0.5).astype(np.float32)
    stripe_mask = gaussian_filter(stripe_mask, sigma=0.7, mode="wrap")

    wear = tileable_fbm(size, base_freq=8, octaves=5, rng=rng)
    scratches = tileable_fbm(size, base_freq=20, octaves=3, rng=rng, aspect_x=3.0, aspect_y=0.5)
    chipped = np.clip((wear - 0.64) * 4.0, 0.0, 1.0)

    paint = _lerp_color(c2, c1, stripe_mask)
    bare_metal = np.array([0.42, 0.44, 0.47], dtype=np.float32)
    albedo = _lerp_color(paint, bare_metal, chipped * 0.75) * (0.85 + 0.2 * scratches)[..., None]

    height = np.clip(0.55 - 0.25 * chipped + 0.15 * scratches, 0.0, 1.0)
    rough = np.clip(0.42 + 0.35 * wear - 0.22 * chipped, 0.18, 0.92)
    return albedo, height, rough


def _gen_scifi_panel(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    y, x = np.meshgrid(np.linspace(0, 1, size, endpoint=False), np.linspace(0, 1, size, endpoint=False), indexing="ij")

    # Outer frame & inset sub-panels
    border = np.minimum(np.minimum(x, 1.0 - x), np.minimum(y, 1.0 - y))
    seam_outer = np.clip(border / 0.02, 0.0, 1.0)

    sub_x = np.abs(x - 0.5)
    sub_y = np.abs(y - 0.5)
    cross_seam = np.clip(np.minimum(sub_x, sub_y) / 0.015, 0.0, 1.0)

    panel_mask = np.minimum(seam_outer, cross_seam)

    # Emissive tech strips
    strip = ((np.abs(y - 0.25) < 0.016) | (np.abs(y - 0.75) < 0.016)) & (np.abs(x - 0.5) < 0.36)
    strip_f = gaussian_filter(strip.astype(np.float32), sigma=1.2, mode="wrap")

    noise = tileable_fbm(size, base_freq=10, octaves=4, rng=rng)
    albedo = _lerp_color(c2, c1, panel_mask * (0.75 + 0.25 * noise))
    albedo = _lerp_color(albedo, c3, np.clip(strip_f * 1.4, 0.0, 1.0))

    height = np.clip(0.25 + 0.55 * panel_mask + 0.1 * noise + 0.1 * strip_f, 0.0, 1.0)
    rough = np.clip(0.26 + 0.3 * (1.0 - panel_mask) + 0.15 * noise - 0.2 * strip_f, 0.1, 0.9)
    return albedo, height, rough


def _gen_organic_flesh(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    f1, edge, _ = tileable_voronoi(size, cells=8, rng=rng)
    n1 = tileable_fbm(size, base_freq=6, octaves=5, rng=rng)
    veins = np.exp(-edge * 18.0)

    albedo = _lerp_color(c2, c1, np.clip(1.0 - f1 * 0.7 + n1 * 0.3, 0.0, 1.0))
    albedo = _lerp_color(albedo, c3, veins * 0.7)
    height = np.clip(0.6 * (1.0 - f1) + 0.25 * n1 + 0.25 * veins, 0.0, 1.0)
    rough = np.clip(0.28 + 0.35 * n1 - 0.15 * veins, 0.15, 0.85)
    return albedo, height, rough


def _gen_camo(size: int, spec: AssetSpec, rng: np.random.Generator):
    c1 = _rgb_vec(spec.primary_color)
    c2 = _rgb_vec(spec.secondary_color)
    c3 = _rgb_vec(spec.accent_color)

    n1 = tileable_fbm(size, base_freq=4, octaves=4, rng=rng)
    n2 = tileable_fbm(size, base_freq=6, octaves=4, rng=rng)
    weave = tileable_fbm(size, base_freq=32, octaves=2, rng=rng, aspect_x=2.0, aspect_y=2.0)

    albedo = np.where((n1 > 0.54)[..., None], c1, c2)
    albedo = np.where((n2 > 0.62)[..., None], c3, albedo)
    albedo = albedo * (0.88 + 0.22 * weave)[..., None]

    height = np.clip(0.45 + 0.35 * weave + 0.1 * n1, 0.0, 1.0)
    rough = np.clip(0.84 + 0.12 * weave, 0.7, 0.98)
    return albedo, height, rough


ARCHETYPE_BUILDERS = {
    "metal_plate": _gen_metal_plate,
    "bricks": _gen_bricks,
    "tiles": _gen_tiles,
    "concrete": _gen_concrete,
    "wood_planks": _gen_wood_planks,
    "stone_blocks": _gen_stone_blocks,
    "grass": _gen_grass,
    "dirt": _gen_dirt,
    "hazard_stripes": _gen_hazard_stripes,
    "scifi_panel": _gen_scifi_panel,
    "organic_flesh": _gen_organic_flesh,
    "camo": _gen_camo,
}


# ---------------------------------------------------------------------------
# Post-process modifiers (rust, blood, cracks, moss, grime, neon)
# ---------------------------------------------------------------------------

def _apply_modifiers(
    albedo: np.ndarray,
    height: np.ndarray,
    rough: np.ndarray,
    spec: AssetSpec,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    size = height.shape[0]
    mods = set(spec.modifiers)

    if "rusty" in mods:
        r_noise = tileable_fbm(size, base_freq=5, octaves=5, rng=rng)
        rust_mask = np.clip((r_noise - 0.46) * 2.8, 0.0, 1.0) * (1.0 - 0.35 * height)
        rust_col = np.array([0.48, 0.20, 0.09], dtype=np.float32)
        albedo = _lerp_color(albedo, rust_col, rust_mask * 0.85)
        rough = np.clip(rough + 0.35 * rust_mask, 0.0, 1.0)
        height = np.clip(height - 0.08 * rust_mask, 0.0, 1.0)

    if "mossy" in mods:
        m_noise = tileable_fbm(size, base_freq=6, octaves=5, rng=rng)
        moss_mask = np.clip((m_noise - 0.50) * 3.0, 0.0, 1.0) * np.clip(1.1 - height, 0.2, 1.0)
        moss_col = np.array([0.18, 0.34, 0.13], dtype=np.float32)
        albedo = _lerp_color(albedo, moss_col, moss_mask * 0.85)
        rough = np.clip(rough + 0.25 * moss_mask, 0.0, 1.0)
        height = np.clip(height + 0.08 * moss_mask, 0.0, 1.0)

    if "cracked" in mods or "damaged" in mods:
        _, edge, _ = tileable_voronoi(size, cells=5, rng=rng)
        c_noise = tileable_fbm(size, base_freq=8, octaves=3, rng=rng)
        crack = np.clip((0.038 - edge) / 0.038, 0.0, 1.0) * (c_noise > 0.35)
        albedo *= (1.0 - 0.65 * crack)[..., None]
        height = np.clip(height - 0.42 * crack, 0.0, 1.0)
        rough = np.clip(rough + 0.25 * crack, 0.0, 1.0)

    if "dirty" in mods or "burnt" in mods:
        g_noise = tileable_fbm(size, base_freq=4, octaves=5, rng=rng)
        strength = 0.55 if "burnt" in mods else 0.32
        albedo *= (1.0 - strength * np.clip((g_noise - 0.35) * 1.6, 0.0, 1.0))[..., None]
        rough = np.clip(rough + 0.15 * g_noise, 0.0, 1.0)

    if "bloody" in mods:
        b_noise = tileable_fbm(size, base_freq=4, octaves=5, rng=rng)
        b_detail = tileable_fbm(size, base_freq=14, octaves=3, rng=rng)
        blood_mask = np.clip(((b_noise * 0.7 + b_detail * 0.3) - 0.56) * 5.0, 0.0, 1.0)
        blood_col = np.array([0.38, 0.03, 0.04], dtype=np.float32)
        albedo = _lerp_color(albedo, blood_col, blood_mask * 0.9)
        rough = np.clip(rough * (1.0 - 0.65 * blood_mask) + 0.14 * blood_mask, 0.08, 1.0)

    if "clean" in mods:
        rough = np.clip(rough * 0.72, 0.08, 0.95)

    if "pixel_art" in mods:
        # Quantize colors slightly for retro style
        albedo = np.round(albedo * 12.0) / 12.0

    return np.clip(albedo, 0.0, 1.0), np.clip(height, 0.0, 1.0), np.clip(rough, 0.0, 1.0)


def generate_texture_pbr(spec: AssetSpec, out_dir: Path) -> Dict[str, str]:
    """Generate a full seamless PBR texture set and return map_name -> filepath."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(spec.seed)
    size = max(64, min(2048, spec.resolution))

    builder = ARCHETYPE_BUILDERS.get(spec.archetype, _gen_concrete)
    albedo, height, rough = builder(size, spec, rng)
    albedo, height, rough = _apply_modifiers(albedo, height, rough, spec, rng)

    diff_u8 = np.clip(albedo * 255.0, 0, 255).astype(np.uint8)
    bump_u8 = np.clip(height * 255.0, 0, 255).astype(np.uint8)
    rough_u8 = np.clip(rough * 255.0, 0, 255).astype(np.uint8)
    nor_u8 = _height_to_normal(height, strength=4.0)
    ao_u8 = _height_to_ao(height, radius=max(2.0, size / 128.0))

    slug = spec.filename_slug
    files: Dict[str, str] = {}

    diff_path = out_dir / f"{slug}_diff.png"
    nor_path = out_dir / f"{slug}_nor.png"
    rough_path = out_dir / f"{slug}_rough.png"
    bump_path = out_dir / f"{slug}_bump.png"
    ao_path = out_dir / f"{slug}_ao.png"

    Image.fromarray(diff_u8, mode="RGB").save(diff_path)
    Image.fromarray(nor_u8, mode="RGB").save(nor_path)
    Image.fromarray(rough_u8, mode="L").save(rough_path)
    Image.fromarray(bump_u8, mode="L").save(bump_path)
    Image.fromarray(ao_u8, mode="L").save(ao_path)

    files["diff"] = str(diff_path)
    files["nor"] = str(nor_path)
    files["rough"] = str(rough_path)
    files["bump"] = str(bump_path)
    files["ao"] = str(ao_path)
    return files
