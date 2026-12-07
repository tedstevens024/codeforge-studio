"""#11 Tileset & Level Studio — 47-Tile Blob Autotile Atlas + Multi-Terrain Tiled (.tmx) & JSON Level Export."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .security import safe_slug


# Canonical 47-tile RPG Maker / Godot / Tiled 8-bit blob bitmasks (N=1, NE=2, E=4, SE=8, S=16, SW=32, W=64, NW=128)
BLOB47_MASKS: List[int] = [
    0, 1, 4, 5, 7, 16, 17, 20, 21, 23, 28, 29, 31, 64, 65, 68,
    69, 71, 80, 81, 84, 85, 87, 92, 93, 95, 112, 113, 116, 117, 119, 124,
    125, 127, 193, 197, 199, 209, 213, 215, 221, 223, 241, 245, 247, 253, 255,
]


def generate_blob47_tileset_and_tmx(
    prompt: str,
    out_dir: Path,
    tile_size: int = 32,
    seed: int = 42,
) -> Dict[str, Any]:
    """Generate a 47-tile Blob Autotile Atlas PNG (8x6) + multi-terrain Tiled .tmx + .json level map."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = max(16, min(128, int(tile_size)))
    rng = np.random.default_rng(seed)
    slug = safe_slug(prompt, default="tileset")

    # Material-aware texture + seam-matched ragged edges (shared with the 16-tile terrain studio).
    from .tileset_terrain import PALETTE, material_of, _fill_texture, _edge_noise
    text = prompt.lower()
    mat = material_of(text)
    fill, dark, acc = (np.array(c, np.float32) for c in PALETTE[mat])
    if mat in ("grass", "snow"):
        # PALETTE is tuned for side-view (dirt body + grass/snow lip); blob47 is top-down, so the lip colour is the body
        fill, acc = acc.copy(), fill.copy()
        dark = fill * 0.45
    lip = mat in ("grass", "snow", "dirt")
    body = _fill_texture(mat, ts, rng, fill, dark, acc)
    en = _edge_noise(ts, rng)

    cols, rows = 8, 6
    atlas = Image.new("RGBA", (cols * ts, rows * ts), (0, 0, 0, 0))
    yy, xx = np.mgrid[0:ts, 0:ts].astype(np.float32)
    ragged = max(2.0, ts / 14)
    inf = np.full((ts, ts), 1e9, np.float32)
    corner_r = ts * 0.30
    outline = max(1.0, ts / 32)
    rim = ts * 0.22

    def _blob_tile(mask: int) -> np.ndarray:
        N, E, S, W = bool(mask & 1), bool(mask & 4), bool(mask & 16), bool(mask & 64)
        NE, SE, SW, NW = bool(mask & 2), bool(mask & 8), bool(mask & 32), bool(mask & 128)
        dN = yy - en[xx.astype(int)] * ragged if not N else inf
        dS = (ts - 1 - yy) - en[(ts - 1 - xx).astype(int)] * ragged if not S else inf
        dW = xx - en[(ts - 1 - yy).astype(int)] * ragged if not W else inf
        dE = (ts - 1 - xx) - en[yy.astype(int)] * ragged if not E else inf
        ds = [dN, dS, dW, dE]
        # Inner corners: both sides connect but the diagonal is empty -> round notch in that corner
        for has_a, has_b, has_d, cx, cy in ((N, E, NE, ts - 1, 0), (S, E, SE, ts - 1, ts - 1),
                                            (S, W, SW, 0, ts - 1), (N, W, NW, 0, 0)):
            if has_a and has_b and not has_d:
                ds.append(np.hypot(xx - cx, yy - cy) - corner_r)
        d = np.minimum.reduce(ds)
        rgb = body.copy() * (0.62 + 0.38 * np.clip(d / rim, 0, 1))[..., None]
        if lip:
            band = (d >= 0) & (d < ts * 0.16)
            rgb = np.where(band[..., None], acc[None, None, :] * (0.8 + 0.2 * np.clip(d / (ts * 0.16), 0, 1))[..., None], rgb)
        if mat in ("water", "lava"):
            foam = (d >= 0) & (d < ts * 0.08)
            rgb = np.where(foam[..., None], acc[None, None, :], rgb)
        edge = (d >= 0) & (d < outline)
        rgb = np.where(edge[..., None], dark[None, None, :] * 0.5, rgb)
        out = np.zeros((ts, ts, 4), np.uint8)
        out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        out[..., 3] = np.where(d < 0, 0, 255).astype(np.uint8)
        return out

    for idx, mask in enumerate(BLOB47_MASKS):
        r, c = divmod(idx, cols)
        atlas.paste(Image.fromarray(_blob_tile(mask), mode="RGBA"), (c * ts, r * ts))

    atlas_path = out_dir / f"{slug}_blob47_atlas.png"
    atlas.save(atlas_path)

    # Sample level: an organic blob island, each cell's tile picked from its real 8-neighbour mask.
    mw, mh = 16, 12
    cy0, cx0 = (mh - 1) / 2.0, (mw - 1) / 2.0
    gy, gx = np.mgrid[0:mh, 0:mw].astype(np.float32)
    ang = np.arctan2(gy - cy0, gx - cx0)
    wob = 1.0 + 0.22 * np.sin(3 * ang + rng.uniform(0, 6.28)) + 0.12 * np.sin(5 * ang + rng.uniform(0, 6.28))
    solid = ((((gx - cx0) / (mw * 0.36)) ** 2 + ((gy - cy0) / (mh * 0.36)) ** 2) < wob ** 2)
    solid[0, :] = solid[-1, :] = False
    solid[:, 0] = solid[:, -1] = False
    idx_of = {m: i for i, m in enumerate(BLOB47_MASKS)}

    def _at(x, y):
        return 0 <= x < mw and 0 <= y < mh and bool(solid[y, x])

    terrain_grid = [[0] * mw for _ in range(mh)]
    for y in range(mh):
        for x in range(mw):
            if not solid[y, x]:
                continue
            n, e, so, w = _at(x, y - 1), _at(x + 1, y), _at(x, y + 1), _at(x - 1, y)
            m = (1 if n else 0) | (4 if e else 0) | (16 if so else 0) | (64 if w else 0)
            if n and e and _at(x + 1, y - 1): m |= 2
            if so and e and _at(x + 1, y + 1): m |= 8
            if so and w and _at(x - 1, y + 1): m |= 32
            if n and w and _at(x - 1, y - 1): m |= 128
            terrain_grid[y][x] = idx_of.get(m, idx_of[255]) + 1
    collision_grid = [[0 if solid[y, x] else 1 for x in range(mw)] for y in range(mh)]

    # Export valid Tiled .tmx XML
    tmx_map = ET.Element("map", version="1.10", orientation="orthogonal", renderorder="right-down",
                         width=str(mw), height=str(mh), tilewidth=str(ts), tileheight=str(ts))
    tset = ET.SubElement(tmx_map, "tileset", firstgid="1", name=slug, tilewidth=str(ts), tileheight=str(ts), tilecount="47", columns=str(cols))
    ET.SubElement(tset, "image", source=atlas_path.name, width=str(cols * ts), height=str(rows * ts))

    for lid, (lname, grid) in enumerate([("Terrain", terrain_grid), ("Collision", collision_grid)], start=1):
        lyr = ET.SubElement(tmx_map, "layer", id=str(lid), name=lname, width=str(mw), height=str(mh))
        dat = ET.SubElement(lyr, "data", encoding="csv")
        dat.text = "\n" + ",\n".join(",".join(str(v) for v in row) for row in grid) + "\n"

    tmx_path = out_dir / f"{slug}_level.tmx"
    ET.ElementTree(tmx_map).write(tmx_path, encoding="utf-8", xml_declaration=True)

    json_meta = {
        "format": "codeforge-blob47-v1",
        "tile_size": ts,
        "tile_count": 47,
        "columns": cols,
        "rows": rows,
        "masks": BLOB47_MASKS,
        "atlas_file": atlas_path.name,
        "tmx_file": tmx_path.name,
        "layers": {"terrain": terrain_grid, "collision": collision_grid},
    }
    json_path = out_dir / f"{slug}_blob47.json"
    json_path.write_text(json.dumps(json_meta, indent=2), encoding="utf-8")

    return {
        "files": {"sprite": atlas_path.name, "tileset_json": json_path.name, "tmx_level": tmx_path.name},
        "preview_name": atlas_path.name,
        "tile_count": 47,
    }
