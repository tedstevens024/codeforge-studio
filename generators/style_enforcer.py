"""#15 Real Style Bible Enforcement — Compiles palette & style constraints directly into generators
and scores generated preview images for palette consistency.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .prompt_parser import AssetSpec


def _hex_to_rgb(h: str) -> Optional[Tuple[int, int, int]]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return None


def apply_style_bible_to_spec(spec: AssetSpec, style_bible: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Mutate AssetSpec colors & modifiers directly from an enabled Style Bible."""
    if not style_bible or not style_bible.get("enabled"):
        return {"enforced": False, "palette_rgb": [], "warnings": []}

    palette_rgb = [rgb for h in (style_bible.get("palette") or []) if (rgb := _hex_to_rgb(h)) is not None]
    if len(palette_rgb) >= 1:
        spec.primary_color = palette_rgb[0]
    if len(palette_rgb) >= 2:
        spec.secondary_color = palette_rgb[1]
    if len(palette_rgb) >= 3:
        spec.accent_color = palette_rgb[2]

    art_style = str(style_bible.get("art_style", "")).lower()
    if "pixel" in art_style or "retro" in art_style:
        if "pixel_art" not in spec.modifiers:
            spec.modifiers.append("pixel_art")
    if any(k in art_style for k in ("gritty", "horror", "dark", "weathered", "ps2")):
        if "dirty" not in spec.modifiers:
            spec.modifiers.append("dirty")

    return {"enforced": True, "palette_rgb": palette_rgb, "art_style": style_bible.get("art_style", ""), "warnings": []}


def score_image_against_style_bible(image_path: Path, style_bible: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute a 0..100 palette consistency score of a rendered preview against the Style Bible."""
    if not style_bible or not style_bible.get("enabled") or not image_path.exists():
        return {"enforced": False, "score": None, "warnings": []}

    palette_rgb = [rgb for h in (style_bible.get("palette") or []) if (rgb := _hex_to_rgb(h)) is not None]
    if not palette_rgb:
        return {"enforced": True, "score": 100.0, "warnings": []}

    with Image.open(image_path) as im:
        arr = np.asarray(im.convert("RGBA").resize((64, 64)), dtype=np.float32)
    mask = arr[..., 3] > 24
    # Ignore near-black studio background pixels
    rgb = arr[..., :3][mask]
    fg = rgb[rgb.mean(axis=1) > 22.0]
    if len(fg) == 0:
        return {"enforced": True, "score": 80.0, "warnings": ["Image mostly dark/transparent"]}

    pal = np.array(palette_rgb, dtype=np.float32)  # (K, 3)
    dists = np.linalg.norm(fg[:, None, :] - pal[None, :, :], axis=2).min(axis=1)
    mean_dist = float(np.mean(dists))
    # Max Euclidean RGB distance is ~441; score cleanly in [0, 100]
    score = round(max(0.0, min(100.0, 100.0 * (1.0 - mean_dist / 220.0))), 1)
    warnings = []
    if score < 55.0:
        warnings.append(f"Low palette match ({score}%) — consider enabling Style Bible colors or refining material hues.")
    return {"enforced": True, "score": score, "warnings": warnings}
