"""Pure-code 2D sprite, icon, decal, and HUD/UI generator using Pillow & NumPy.

Produces crisp RGBA transparent PNGs with procedural shading, bevels, glows,
and optional pixel-art quantization + outline passes.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .prompt_parser import AssetSpec, seed_varied_spec


RGBA = Tuple[int, int, int, int]


def _shade(rgb: Tuple[int, int, int], factor: float, alpha: int = 255) -> RGBA:
    return (
        max(0, min(255, int(rgb[0] * factor))),
        max(0, min(255, int(rgb[1] * factor))),
        max(0, min(255, int(rgb[2] * factor))),
        alpha,
    )


def _add_glow(img: Image.Image, color: Tuple[int, int, int], radius: float = 10.0, intensity: float = 0.75) -> Image.Image:
    alpha = img.split()[3]
    glow_mask = alpha.filter(ImageFilter.GaussianBlur(radius=radius))
    glow_layer = Image.new("RGBA", img.size, (color[0], color[1], color[2], 0))
    arr = np.array(glow_mask, dtype=np.float32) * intensity
    glow_layer.putalpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)))
    return Image.alpha_composite(glow_layer, img)


def _pixelate_with_outline(img: Image.Image, target_size: int) -> Image.Image:
    """Downsample cleanly with nearest-neighbor and add a crisp 1px dark outline."""
    small = img.resize((target_size, target_size), Image.Resampling.BILINEAR)
    arr = np.array(small)
    alpha = arr[..., 3] > 96
    # Quantize RGB to crisp retro palette
    rgb = (np.round(arr[..., :3] / 28.0) * 28.0).clip(0, 255).astype(np.uint8)
    out = np.zeros_like(arr)
    out[alpha, :3] = rgb[alpha]
    out[alpha, 3] = 255

    # 4-neighbor outline
    padded = np.pad(alpha, 1, mode="constant", constant_values=False)
    neighbor = padded[:-2, 1:-1] | padded[2:, 1:-1] | padded[1:-1, :-2] | padded[1:-1, 2:]
    outline = neighbor & (~alpha)
    out[outline] = (18, 16, 22, 255)
    return Image.fromarray(out, mode="RGBA")


# ---------------------------------------------------------------------------
# Sprite builders (rendered at working canvas size S, then finalized)
# ---------------------------------------------------------------------------

def _spr_crosshair(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = S // 2, S // 2
    c1 = _shade(spec.primary_color, 1.0)
    c2 = _shade(spec.accent_color, 1.0)
    outline = (10, 12, 16, 220)
    w = max(2, S // 48)
    gap = S // 10
    arm = S // 4

    # Outer tactical ring
    r = int(S * 0.34)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=outline, width=w + 4)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c1, width=w)

    # 4 ticks
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        x0, y0 = cx + dx * gap, cy + dy * gap
        x1, y1 = cx + dx * (gap + arm), cy + dy * (gap + arm)
        d.line([x0, y0, x1, y1], fill=outline, width=w + 4)
        d.line([x0, y0, x1, y1], fill=c1, width=w)

    # Center dot
    dr = max(2, S // 42)
    d.ellipse([cx - dr - 2, cy - dr - 2, cx + dr + 2, cy + dr + 2], fill=outline)
    d.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=c2)
    return _add_glow(img, spec.primary_color, radius=S * 0.025, intensity=0.55)


def _spr_medkit(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(S * 0.14)
    top = int(S * 0.24)
    bot = int(S * 0.86)

    # Handle
    hx0, hx1 = int(S * 0.36), int(S * 0.64)
    d.rounded_rectangle([hx0, int(S * 0.12), hx1, top + 12], radius=S // 24, outline=_shade(spec.accent_color, 0.7), width=max(4, S // 22))

    # Main body with bevel shadow
    d.rounded_rectangle([pad, top, S - pad, bot], radius=S // 16, fill=_shade(spec.primary_color, 0.72), outline=(28, 30, 36, 255), width=max(3, S // 64))
    d.rounded_rectangle([pad + 6, top + 6, S - pad - 10, bot - 12], radius=S // 18, fill=_shade(spec.primary_color, 1.0))

    # Metallic latches
    for lx in (int(S * 0.26), int(S * 0.70)):
        d.rectangle([lx, top - 4, lx + int(S * 0.06), top + int(S * 0.08)], fill=_shade(spec.accent_color, 1.1), outline=(25, 25, 30, 255), width=2)

    # Red/secondary cross
    cx, cy = S // 2, (top + bot) // 2
    cw, ch = int(S * 0.08), int(S * 0.20)
    d.rectangle([cx - cw, cy - ch, cx + cw, cy + ch], fill=_shade(spec.secondary_color, 1.0))
    d.rectangle([cx - ch, cy - cw, cx + ch, cy + cw], fill=_shade(spec.secondary_color, 1.0))
    return img


def _spr_ammo_icon(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    brass = (214, 174, 72)
    tip = (196, 118, 62)

    for i, ox in enumerate([-0.22, 0.0, 0.22]):
        cx = int(S * (0.5 + ox))
        w = int(S * 0.14)
        top = int(S * 0.18)
        mid = int(S * 0.42)
        bot = int(S * 0.84)
        # Copper bullet tip
        d.pieslice([cx - w // 2, top, cx + w // 2, mid + (mid - top)], 180, 360, fill=_shade(tip, 1.0), outline=(28, 22, 18, 255), width=max(2, S // 96))
        # Brass casing
        d.rectangle([cx - w // 2, mid, cx + w // 2, bot], fill=_shade(brass, 0.92), outline=(28, 22, 18, 255), width=max(2, S // 96))
        # Specular stripe
        d.rectangle([cx - w // 4, mid + 6, cx - w // 8, bot - 6], fill=_shade(brass, 1.32))
        # Rim
        d.rectangle([cx - w // 2 - 4, bot - int(S * 0.05), cx + w // 2 + 4, bot], fill=_shade(brass, 0.72), outline=(28, 22, 18, 255), width=2)
    return img


def _spr_potion(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = S // 2

    # Bottle neck & cork
    nw = int(S * 0.16)
    d.rectangle([cx - nw // 2 + 4, int(S * 0.10), cx + nw // 2 - 4, int(S * 0.22)], fill=_shade(spec.accent_color, 0.95), outline=(28, 22, 18, 255), width=3)
    d.rectangle([cx - nw // 2, int(S * 0.20), cx + nw // 2, int(S * 0.36)], fill=(195, 228, 242, 210), outline=(36, 46, 54, 255), width=3)

    # Flask body
    r = int(S * 0.28)
    cy = int(S * 0.62)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(185, 224, 240, 175), outline=(32, 42, 52, 255), width=max(3, S // 64))

    # Liquid inside
    lr = int(r * 0.84)
    d.pieslice([cx - lr, cy - lr, cx + lr, cy + lr], 10, 170, fill=_shade(spec.primary_color, 1.0))
    d.ellipse([cx - lr, cy - int(lr * 0.22), cx + lr, cy + int(lr * 0.22)], fill=_shade(spec.primary_color, 1.25))

    # Bubbles & glass highlight
    for bx, by, br in [(-0.18, 0.12, 0.05), (0.14, 0.22, 0.04), (0.02, 0.32, 0.035)]:
        d.ellipse([cx + int(bx * S) - int(br * S), cy + int(by * S) - int(br * S),
                   cx + int(bx * S) + int(br * S), cy + int(by * S) + int(br * S)], fill=(255, 255, 255, 165))
    d.arc([cx - int(r * 0.78), cy - int(r * 0.78), cx + int(r * 0.78), cy + int(r * 0.78)], 200, 260, fill=(255, 255, 255, 210), width=max(3, S // 42))

    if "glowing" in spec.modifiers or "neon" in spec.modifiers or "toxic" in spec.modifiers:
        img = _add_glow(img, spec.primary_color, radius=S * 0.05, intensity=0.8)
    return img


def _spr_skull(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = S // 2
    bone = spec.primary_color
    dark = spec.secondary_color

    # Cranium
    d.ellipse([int(S * 0.20), int(S * 0.14), int(S * 0.80), int(S * 0.68)], fill=_shade(bone, 0.95), outline=(24, 22, 20, 255), width=max(3, S // 60))
    # Jaw
    d.rounded_rectangle([int(S * 0.30), int(S * 0.54), int(S * 0.70), int(S * 0.84)], radius=S // 16, fill=_shade(bone, 0.86), outline=(24, 22, 20, 255), width=max(3, S // 60))
    # Merge cranium over jaw
    d.ellipse([int(S * 0.22), int(S * 0.16), int(S * 0.78), int(S * 0.66)], fill=_shade(bone, 1.0))

    # Eye sockets
    er = int(S * 0.095)
    ey = int(S * 0.44)
    for ex in (int(S * 0.37), int(S * 0.63)):
        d.ellipse([ex - er, ey - er, ex + er, ey + er], fill=_shade(dark, 0.75))
        if "glowing" in spec.modifiers or "bloody" in spec.modifiers or "toxic" in spec.modifiers:
            gr = er // 2
            d.ellipse([ex - gr, ey - gr, ex + gr, ey + gr], fill=_shade(spec.accent_color, 1.15))

    # Nose triangle
    d.polygon([(cx, int(S * 0.50)), (cx - int(S * 0.05), int(S * 0.61)), (cx + int(S * 0.05), int(S * 0.61))], fill=_shade(dark, 0.8))

    # Teeth grooves
    for tx in np.linspace(0.37, 0.63, 5):
        x = int(S * tx)
        d.line([x, int(S * 0.70), x, int(S * 0.83)], fill=_shade(dark, 0.75), width=max(2, S // 64))
    return img


def _spr_heart(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    y, x = np.meshgrid(np.linspace(-1.35, 1.25, S), np.linspace(-1.3, 1.3, S), indexing="ij")
    # Implicit heart equation: (x^2 + y^2 - 1)^3 - x^2 * (-y)^3 <= 0
    yy = -y
    val = (x * x + yy * yy - 0.85) ** 3 - (x * x) * (yy ** 3) * 1.15
    mask = val <= 0
    edge = (val <= 0.06) & (~mask)

    dist = np.clip(-val * 1.8, 0.0, 1.0)
    light = np.clip(0.55 + 0.55 * (-x * 0.55 - y * 0.65), 0.25, 1.35)
    spec_hl = np.exp(-(((x + 0.35) / 0.25) ** 2 + ((y + 0.32) / 0.20) ** 2)) * 0.65

    c = np.array(spec.primary_color, dtype=np.float32) / 255.0
    rgb = np.clip(c * light[..., None] + spec_hl[..., None], 0.0, 1.0) * 255.0

    rgba = np.zeros((S, S, 4), dtype=np.uint8)
    rgba[mask, :3] = rgb[mask].astype(np.uint8)
    rgba[mask, 3] = 255
    rgba[edge] = (32, 12, 16, 255)
    return Image.fromarray(rgba, mode="RGBA")


def _spr_muzzle_flash(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    y, x = np.meshgrid(np.linspace(-1.0, 1.0, S), np.linspace(-1.0, 1.0, S), indexing="ij")
    r = np.sqrt(x * x + y * y) + 1e-6
    ang = np.arctan2(y, x)

    spikes = 6 + int(rng.integers(0, 4))
    phase = rng.uniform(0, 2 * math.pi)
    star = np.power(0.5 + 0.5 * np.cos(ang * spikes + phase), 3.0)
    star2 = np.power(0.5 + 0.5 * np.cos(ang * (spikes * 2 - 1) - phase), 5.0)
    ray = np.clip(1.0 - r / (0.32 + 0.58 * star + 0.25 * star2), 0.0, 1.0)
    core = np.exp(-r * r * 14.0)
    intensity = np.clip(ray * 0.85 + core * 1.2, 0.0, 1.0)

    c_outer = np.array(spec.secondary_color, dtype=np.float32) / 255.0
    c_mid = np.array(spec.primary_color, dtype=np.float32) / 255.0
    c_core = np.array([1.0, 0.99, 0.94], dtype=np.float32)

    col = c_outer * (1.0 - intensity[..., None]) + c_mid * intensity[..., None]
    col = col * (1.0 - core[..., None]) + c_core * core[..., None]

    rgba = np.zeros((S, S, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(col * 255.0, 0, 255).astype(np.uint8)
    rgba[..., 3] = np.clip(np.power(intensity, 0.75) * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")


def _spr_blood_splatter(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = S // 2, S // 2
    c1 = _shade(spec.primary_color, 1.0)
    c2 = _shade(spec.secondary_color, 1.0)

    # Central irregular blotches
    for _ in range(18):
        ox = int(rng.normal(0, S * 0.09))
        oy = int(rng.normal(0, S * 0.09))
        rad = int(rng.uniform(S * 0.05, S * 0.16))
        d.ellipse([cx + ox - rad, cy + oy - rad, cx + ox + rad, cy + oy + rad], fill=c1)

    # Radial streaks & droplets
    for _ in range(32):
        ang = rng.uniform(0, 2 * math.pi)
        dist = rng.uniform(S * 0.14, S * 0.44)
        rad = int(rng.uniform(S * 0.008, S * 0.032))
        px = int(cx + math.cos(ang) * dist)
        py = int(cy + math.sin(ang) * dist)
        d.line([cx, cy, px, py], fill=c1, width=max(1, rad // 2))
        d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=c2 if rng.random() < 0.4 else c1)

    return img.filter(ImageFilter.GaussianBlur(radius=max(0.5, S / 256.0)))


def _spr_gem(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = S // 2, S // 2

    top = (cx, int(S * 0.12))
    bot = (cx, int(S * 0.88))
    ul = (int(S * 0.24), int(S * 0.34))
    ur = (int(S * 0.76), int(S * 0.34))
    ll = (int(S * 0.28), int(S * 0.64))
    lr = (int(S * 0.72), int(S * 0.64))
    c_mid = (cx, cy)

    facets = [
        ([top, ul, c_mid], 1.25),
        ([top, c_mid, ur], 1.05),
        ([ul, ll, c_mid], 0.95),
        ([ur, c_mid, lr], 0.72),
        ([ll, bot, c_mid], 0.65),
        ([lr, c_mid, bot], 0.50),
    ]
    for pts, shade in facets:
        d.polygon(pts, fill=_shade(spec.primary_color, shade), outline=(22, 28, 42, 255))

    # Inner sparkle
    d.polygon([top, (cx - S // 12, cy - S // 12), c_mid, (cx + S // 16, cy - S // 10)], fill=_shade(spec.accent_color, 1.15, 190))
    return _add_glow(img, spec.primary_color, radius=S * 0.04, intensity=0.6)


def _spr_shield_badge(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = S // 2

    outer = [
        (int(S * 0.20), int(S * 0.16)),
        (int(S * 0.80), int(S * 0.16)),
        (int(S * 0.76), int(S * 0.56)),
        (cx, int(S * 0.88)),
        (int(S * 0.24), int(S * 0.56)),
    ]
    inner = [
        (int(S * 0.27), int(S * 0.23)),
        (int(S * 0.73), int(S * 0.23)),
        (int(S * 0.70), int(S * 0.53)),
        (cx, int(S * 0.79)),
        (int(S * 0.30), int(S * 0.53)),
    ]
    d.polygon(outer, fill=_shade(spec.primary_color, 1.0), outline=(20, 22, 28, 255))
    d.polygon(inner, fill=_shade(spec.secondary_color, 1.0), outline=_shade(spec.primary_color, 0.7))

    # Center 5-point star
    pts = []
    cy = int(S * 0.46)
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = S * (0.14 if i % 2 == 0 else 0.06)
        pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    d.polygon(pts, fill=_shade(spec.accent_color, 1.05))
    return img


def _spr_weapon_icon(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c1 = _shade(spec.primary_color, 1.0)
    c2 = _shade(spec.secondary_color, 1.0)
    # Stylized tactical rifle/pistol HUD silhouette
    # Stock
    d.polygon([(int(S * 0.08), int(S * 0.42)), (int(S * 0.28), int(S * 0.40)), (int(S * 0.28), int(S * 0.52)), (int(S * 0.10), int(S * 0.58))], fill=c2, outline=(16, 18, 22, 255))
    # Receiver
    d.rounded_rectangle([int(S * 0.26), int(S * 0.36), int(S * 0.66), int(S * 0.52)], radius=6, fill=c1, outline=(16, 18, 22, 255), width=3)
    # Barrel
    d.rectangle([int(S * 0.65), int(S * 0.39), int(S * 0.92), int(S * 0.45)], fill=_shade(spec.primary_color, 1.25), outline=(16, 18, 22, 255), width=2)
    # Grip
    d.polygon([(int(S * 0.34), int(S * 0.52)), (int(S * 0.43), int(S * 0.52)), (int(S * 0.38), int(S * 0.72)), (int(S * 0.29), int(S * 0.70))], fill=c2, outline=(16, 18, 22, 255))
    # Magazine
    d.polygon([(int(S * 0.50), int(S * 0.52)), (int(S * 0.59), int(S * 0.52)), (int(S * 0.63), int(S * 0.74)), (int(S * 0.54), int(S * 0.75))], fill=_shade(spec.primary_color, 0.8), outline=(16, 18, 22, 255))
    return img


def _spr_ui_panel(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(S * 0.08)
    cut = int(S * 0.10)
    poly = [
        (pad + cut, pad),
        (S - pad - cut, pad),
        (S - pad, pad + cut),
        (S - pad, S - pad - cut),
        (S - pad - cut, S - pad),
        (pad + cut, S - pad),
        (pad, S - pad - cut),
        (pad, pad + cut),
    ]
    d.polygon(poly, fill=_shade(spec.secondary_color, 0.85, 230), outline=_shade(spec.primary_color, 1.15))
    # Corner accent brackets
    bw = max(3, S // 48)
    acc = _shade(spec.accent_color, 1.1)
    d.line([(pad + cut, pad + 4), (pad + cut + S // 5, pad + 4)], fill=acc, width=bw)
    d.line([(S - pad - cut - S // 5, S - pad - 4), (S - pad - cut, S - pad - 4)], fill=acc, width=bw)
    return img


from .sprites_2d_extra import spr_character, spr_creature, spr_weapon_icon  # noqa: E402

SPRITE_BUILDERS = {
    "crosshair": _spr_crosshair,
    "medkit": _spr_medkit,
    "ammo_icon": _spr_ammo_icon,
    "potion": _spr_potion,
    "skull": _spr_skull,
    "heart": _spr_heart,
    "muzzle_flash": _spr_muzzle_flash,
    "blood_splatter": _spr_blood_splatter,
    "gem": _spr_gem,
    "shield_badge": _spr_shield_badge,
    "weapon_icon": spr_weapon_icon,
    "character": spr_character,
    "creature": spr_creature,
    "ui_panel": _spr_ui_panel,
}


def generate_sprite_2d(spec: AssetSpec, out_dir: Path) -> Dict[str, str]:
    """Generate a transparent RGBA 2D sprite/icon/UI PNG."""
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = seed_varied_spec(spec)
    rng = np.random.default_rng(spec.seed)
    target = max(16, min(1024, spec.resolution))
    work_size = max(256, target)

    builder = SPRITE_BUILDERS.get(spec.archetype, _spr_shield_badge)
    img = builder(work_size, spec, rng)

    if spec.pixel_art:
        img = _pixelate_with_outline(img, min(target, 128))
        if target > img.width:
            img = img.resize((target, target), Image.Resampling.NEAREST)
    elif img.width != target:
        img = img.resize((target, target), Image.Resampling.LANCZOS)

    out_path = out_dir / f"{spec.filename_slug}.png"
    img.save(out_path)
    return {"sprite": str(out_path)}
