"""Characters, creatures and weapon icons for 2D games, drawn as cel-shaded layered shapes.

Each shape is a mask that gets a top-left key light, a soft edge falloff and a dark outline, so the sprite reads
like hand-painted game art at any size (and pixelates cleanly for pixel-art mode).
Characters face the viewer (front view). Use the layered 2D character mode for rigged/animated cut-out characters.
"""
from __future__ import annotations

import re
from typing import Callable, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .prompt_parser import COLOR_KEYWORDS, AssetSpec

RGB = Tuple[int, int, int]


def _words(spec: AssetSpec) -> str:
    return (spec.prompt or "").lower()


def _has(text: str, *words: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)


def _named_color(text: str) -> bool:
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in COLOR_KEYWORDS)


class Painter:
    """Layered cel-shaded painter on an S x S RGBA canvas."""

    def __init__(self, S: int):
        self.S = S
        self.img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
        self.xx, self.yy = xx, yy
        self.ow = max(2, S // 96)  # outline width
        self.ox, self.oy, self.k = 0.0, 0.0, 1.0  # drawing transform (fractions of S)

    def X(self, x):
        return (x * self.k + self.ox) * self.S

    def Y(self, y):
        return (y * self.k + self.oy) * self.S

    def mask(self, fn: Callable[[ImageDraw.ImageDraw], None]) -> Image.Image:
        m = Image.new("L", (self.S, self.S), 0)
        fn(ImageDraw.Draw(m))
        return m

    def paint(self, m: Image.Image, rgb: RGB, outline: bool = True, gloss: float = 0.0, flat: bool = False,
              glow: Optional[RGB] = None) -> None:
        bbox = m.getbbox()
        if not bbox:
            return
        S = self.S
        if glow is not None:
            g = m.filter(ImageFilter.GaussianBlur(S * 0.03))
            layer = Image.new("RGBA", (S, S), glow + (0,))
            layer.putalpha(g.point(lambda v: int(v * 0.8)))
            self.img.alpha_composite(layer)
        if outline:
            dil = m.filter(ImageFilter.MaxFilter(self.ow * 2 + 1))
            dark = tuple(int(c * 0.22) for c in rgb)
            layer = Image.new("RGBA", (S, S), dark + (255,))
            layer.putalpha(dil)
            self.img.alpha_composite(layer)
        x0, y0, x1, y1 = bbox
        u = (self.xx - x0) / max(1.0, x1 - x0)
        v = (self.yy - y0) / max(1.0, y1 - y0)
        if flat:
            shade = np.ones_like(u)
        else:
            shade = 1.2 - 0.5 * (0.55 * u + 0.45 * v)
            edge = np.asarray(m.filter(ImageFilter.GaussianBlur(max(1.0, S * 0.012))), dtype=np.float32) / 255.0
            shade *= 0.72 + 0.28 * edge
            # Three cel bands keep it crisp like game art.
            shade = np.round(shade * 5.0) / 5.0
        col = np.clip(np.array(rgb, np.float32)[None, None, :] * shade[..., None], 0, 255)
        if gloss > 0:
            hl = np.exp(-(((u - 0.3) / 0.16) ** 2 + ((v - 0.25) / 0.12) ** 2)) * gloss * 255
            col = np.clip(col + hl[..., None], 0, 255)
        layer = Image.fromarray(col.astype(np.uint8), "RGB").convert("RGBA")
        layer.putalpha(m)
        self.img.alpha_composite(layer)

    # Shape helpers (coordinates as fractions of S, through the drawing transform)
    def ell(self, cx, cy, rx, ry, rgb, **kw):
        X, Y, k, S = self.X, self.Y, self.k, self.S
        self.paint(self.mask(lambda d: d.ellipse([X(cx) - rx * k * S, Y(cy) - ry * k * S, X(cx) + rx * k * S, Y(cy) + ry * k * S], fill=255)), rgb, **kw)

    def rrect(self, x0, y0, x1, y1, r, rgb, **kw):
        self.paint(self.mask(lambda d: d.rounded_rectangle([self.X(x0), self.Y(y0), self.X(x1), self.Y(y1)], radius=r * self.k * self.S, fill=255)), rgb, **kw)

    def poly(self, pts, rgb, **kw):
        self.paint(self.mask(lambda d: d.polygon([(self.X(x), self.Y(y)) for x, y in pts], fill=255)), rgb, **kw)

    def chord(self, x0, y0, x1, y1, a0, a1, rgb, **kw):
        self.paint(self.mask(lambda d: d.chord([self.X(x0), self.Y(y0), self.X(x1), self.Y(y1)], a0, a1, fill=255)), rgb, **kw)

    def line(self, x0, y0, x1, y1, w, rgb, **kw):
        self.paint(self.mask(lambda d: d.line([(self.X(x0), self.Y(y0)), (self.X(x1), self.Y(y1))], fill=255,
                                              width=max(1, int(w * self.k * self.S)))), rgb, **kw)


# ---------------------------------------------------------------------------
# Weapons and held items (drawn in a local frame, reused by characters and icons)
# ---------------------------------------------------------------------------

def _sword(P: Painter, x, y_hilt, length, angle_deg=0.0, blade=(205, 212, 222), hilt=(120, 82, 40), guard=(200, 160, 60)):
    a = np.radians(angle_deg)
    dx, dy = np.sin(a), -np.cos(a)  # up when angle 0
    px, py = np.cos(a), np.sin(a)
    w = length * 0.075
    tip = (x + dx * length, y_hilt + dy * length)
    base = (x + dx * length * 0.14, y_hilt + dy * length * 0.14)
    P.poly([(base[0] - px * w, base[1] - py * w), (tip[0] - px * w * 0.6 + dx * -0.0, tip[1] - py * w * 0.6),
            tip, (tip[0] + px * w * 0.6, tip[1] + py * w * 0.6), (base[0] + px * w, base[1] + py * w)], blade, gloss=0.5)
    P.line(base[0] - px * w * 2.6, base[1] - py * w * 2.6, base[0] + px * w * 2.6, base[1] + py * w * 2.6, length * 0.06, guard)
    P.line(x - dx * length * 0.12, y_hilt - dy * length * 0.12, base[0], base[1], length * 0.06, hilt)
    P.ell(x - dx * length * 0.15, y_hilt - dy * length * 0.15, length * 0.045, length * 0.045, guard)


def _axe(P: Painter, x, y, length, angle_deg=0.0, head=(170, 176, 184), haft=(118, 80, 44)):
    a = np.radians(angle_deg)
    dx, dy = np.sin(a), -np.cos(a)
    px, py = np.cos(a), np.sin(a)
    top = (x + dx * length, y + dy * length)
    P.line(x, y, top[0], top[1], length * 0.07, haft)
    hc = (x + dx * length * 0.82, y + dy * length * 0.82)
    w = length * 0.34
    P.poly([(hc[0] - dx * w * 0.25, hc[1] - dy * w * 0.25), (hc[0] + px * w - dx * w * 0.5, hc[1] + py * w - dy * w * 0.5),
            (hc[0] + px * w * 1.1, hc[1] + py * w * 1.1), (hc[0] + px * w + dx * w * 0.5, hc[1] + py * w + dy * w * 0.5),
            (hc[0] + dx * w * 0.25, hc[1] + dy * w * 0.25)], head, gloss=0.4)


def _bow(P: Painter, x, y, h, wood=(140, 92, 48)):
    S = P.S
    m = P.mask(lambda d: d.arc([(x - h * 0.25) * S, (y - h * 0.5) * S, (x + h * 0.25) * S, (y + h * 0.5) * S], 90, 270, fill=255, width=max(2, int(h * 0.07 * S))))
    P.paint(m, wood)
    P.line(x, y - h * 0.5, x, y + h * 0.5, 0.006, (230, 225, 210), outline=False, flat=True)


def _staff(P: Painter, x, y, length, orb=(110, 190, 255), wood=(110, 74, 42)):
    P.line(x, y, x, y - length, length * 0.07, wood)
    P.ell(x, y - length - length * 0.06, length * 0.09, length * 0.09, orb, gloss=0.8, glow=orb)


def _dagger(P: Painter, x, y, length, angle_deg=0.0):
    _sword(P, x, y, length, angle_deg, blade=(190, 200, 210), hilt=(60, 40, 30), guard=(150, 150, 160))


def _gun(P: Painter, x, y, length, angle_deg=0.0, metal=(60, 64, 70), wood=(120, 80, 46)):
    a = np.radians(angle_deg)
    dx, dy = np.cos(a), np.sin(a)
    px, py = -np.sin(a), np.cos(a)

    def at(u, v):
        return (x + dx * u * length + px * v * length, y + dy * u * length + py * v * length)

    P.poly([at(-0.5, -0.02), at(-0.15, -0.05), at(-0.15, 0.06), at(-0.48, 0.12)], wood)
    P.poly([at(-0.18, -0.07), at(0.25, -0.07), at(0.25, 0.04), at(-0.18, 0.04)], metal, gloss=0.25)
    P.poly([at(0.24, -0.05), at(0.55, -0.05), at(0.55, -0.01), at(0.24, -0.01)], metal)
    P.poly([at(0.0, 0.04), at(0.08, 0.04), at(0.1, 0.18), at(0.03, 0.18)], (40, 42, 46))
    P.poly([at(-0.12, 0.04), at(-0.05, 0.04), at(-0.08, 0.15), at(-0.15, 0.14)], wood)


def _shield(P: Painter, cx, cy, s, face=(150, 40, 40), rim=(200, 170, 80), emblem=(235, 210, 120)):
    pts = [(cx - s, cy - s * 0.9), (cx + s, cy - s * 0.9), (cx + s, cy + s * 0.1), (cx, cy + s * 1.1), (cx - s, cy + s * 0.1)]
    P.poly(pts, rim)
    k = 0.8
    P.poly([(cx + (x - cx) * k, cy + (y - cy) * k) for x, y in pts], face)
    P.poly([(cx, cy - s * 0.5), (cx + s * 0.18, cy - s * 0.05), (cx, cy + s * 0.45), (cx - s * 0.18, cy - s * 0.05)], emblem, gloss=0.4)


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------

_KINDS = (
    ("knight", ("knight", "paladin", "crusader", "templar", "armored", "armoured")),
    ("mage", ("mage", "wizard", "sorcerer", "sorceress", "witch", "warlock", "necromancer", "magician", "cleric", "priest")),
    ("archer", ("archer", "ranger", "hunter", "elf")),
    ("rogue", ("rogue", "thief", "assassin", "ninja", "bandit")),
    ("soldier", ("soldier", "marine", "trooper", "gunner", "army", "commando")),
    ("zombie", ("zombie", "undead", "ghoul", "walker")),
    ("skeleton", ("skeleton", "bones", "lich")),
    ("orc", ("orc", "goblin", "troll", "ogre")),
    ("robot", ("robot", "android", "cyborg", "mech")),
)


def character_kind(text: str) -> str:
    for kind, words in _KINDS:
        if _has(text, *words):
            return kind
    return "hero"


_PALETTES = {  # main cloth/armour, second cloth, accent, skin
    "knight": ((168, 176, 188), (60, 70, 120), (215, 180, 70), (236, 196, 160)),
    "mage": ((88, 60, 150), (52, 36, 96), (240, 200, 80), (236, 196, 160)),
    "archer": ((60, 120, 64), (110, 80, 50), (200, 170, 90), (230, 190, 150)),
    "rogue": ((52, 52, 64), (110, 40, 40), (180, 180, 190), (226, 186, 150)),
    "soldier": ((80, 98, 64), (60, 66, 50), (150, 120, 80), (220, 176, 140)),
    "zombie": ((80, 90, 120), (110, 80, 60), (200, 40, 40), (132, 168, 110)),
    "skeleton": ((70, 60, 70), (50, 44, 52), (200, 40, 40), (230, 226, 206)),
    "orc": ((120, 84, 52), (80, 60, 40), (200, 200, 200), (110, 160, 80)),
    "robot": ((140, 150, 166), (70, 78, 92), (60, 220, 250), (170, 178, 190)),
    "hero": ((60, 100, 170), (120, 84, 50), (220, 180, 70), (236, 196, 160)),
}


def _draw_head(P: Painter, kind: str, text: str, cx: float, hy: float, main, second, accent, skin, hair, rng) -> None:
    """Head, face and headwear for a character kind (head centre at (cx, hy), radius 0.13)."""
    if kind == "archer" or kind == "rogue":
        P.ell(cx, hy - 0.005, 0.15, 0.15, second if kind == "archer" else main)  # hood back
    P.ell(cx, hy, 0.13, 0.13, skin)
    if kind == "orc":
        for sx in (-1, 1):
            P.poly([(cx + sx * 0.12, hy - 0.02), (cx + sx * 0.22, hy - 0.08), (cx + sx * 0.13, hy + 0.03)], skin)
    # Face
    eye = (30, 26, 30)
    if kind in ("zombie", "skeleton"):
        eye = (230, 40, 30)
    if kind == "skeleton":
        for sx in (-1, 1):
            P.ell(cx + sx * 0.05, hy + 0.0, 0.035, 0.04, (30, 24, 28), outline=False)
            P.ell(cx + sx * 0.05, hy + 0.005, 0.012, 0.012, eye, outline=False, flat=True, glow=eye)
        P.poly([(cx, hy + 0.04), (cx + 0.015, hy + 0.065), (cx - 0.015, hy + 0.065)], (40, 34, 36), outline=False, flat=True)
        for i in range(5):
            P.rrect(cx - 0.05 + i * 0.021, hy + 0.08, cx - 0.035 + i * 0.021, hy + 0.1, 0.002, (240, 236, 220), outline=False, flat=True)
    elif kind == "robot":
        P.rrect(cx - 0.09, hy - 0.03, cx + 0.09, hy + 0.03, 0.02, (20, 24, 30), outline=False)
        P.rrect(cx - 0.07, hy - 0.012, cx + 0.07, hy + 0.012, 0.01, accent, outline=False, flat=True, glow=accent)
    else:
        for sx in (-1, 1):
            P.ell(cx + sx * 0.045, hy + 0.01, 0.022, 0.03, (250, 250, 250), outline=False, flat=True)
            P.ell(cx + sx * 0.045, hy + 0.015, 0.013, 0.018, eye, outline=False, flat=True)
        mouth = (120, 50, 50) if kind != "zombie" else (40, 20, 20)
        P.rrect(cx - 0.03, hy + 0.07, cx + 0.03, hy + 0.082, 0.005, mouth, outline=False, flat=True)
        if kind == "orc":
            for sx in (-1, 1):
                P.poly([(cx + sx * 0.035, hy + 0.08), (cx + sx * 0.045, hy + 0.04), (cx + sx * 0.055, hy + 0.08)], (240, 236, 210), outline=False)
    # Headwear / hair
    if kind == "knight":
        P.chord(cx - 0.145, hy - 0.16, cx + 0.145, hy + 0.12, 180, 360, main, gloss=0.5)
        P.rrect(cx - 0.145, hy - 0.02, cx + 0.145, hy + 0.02, 0.01, main)
        P.rrect(cx - 0.1, hy + 0.0, cx + 0.1, hy + 0.012, 0.004, (20, 20, 24), outline=False, flat=True)
        P.poly([(cx - 0.015, hy - 0.16), (cx + 0.015, hy - 0.16), (cx + 0.05, hy - 0.26), (cx - 0.01, hy - 0.2)], (180, 40, 40))
    elif kind == "mage":
        P.ell(cx, hy - 0.09, 0.2, 0.035, main)
        P.poly([(cx - 0.12, hy - 0.1), (cx + 0.12, hy - 0.1), (cx + 0.06, hy - 0.3), (cx + 0.14, hy - 0.36), (cx - 0.01, hy - 0.28)], main)
        P.rrect(cx - 0.12, hy - 0.12, cx + 0.12, hy - 0.09, 0.01, accent, outline=False)
    elif kind == "soldier":
        P.chord(cx - 0.15, hy - 0.17, cx + 0.15, hy + 0.11, 180, 360, main, gloss=0.3)
        P.rrect(cx - 0.16, hy - 0.04, cx + 0.16, hy - 0.015, 0.01, main)
    elif kind in ("archer", "rogue"):
        P.chord(cx - 0.15, hy - 0.17, cx + 0.15, hy + 0.13, 180, 360, second if kind == "archer" else main)
        if kind == "rogue":
            P.rrect(cx - 0.13, hy + 0.04, cx + 0.13, hy + 0.13, 0.03, second)
    elif kind == "hero":
        P.chord(cx - 0.14, hy - 0.15, cx + 0.14, hy + 0.08, 170, 370, hair)
    elif kind in ("zombie", "orc"):
        for i in range(5):
            x = cx - 0.08 + i * 0.04
            P.line(x, hy - 0.12, x + float(rng.uniform(-0.02, 0.02)), hy - 0.16, 0.012, hair, outline=False)


def spr_character(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    text = _words(spec)
    kind = character_kind(text)
    main, second, accent, skin = _PALETTES[kind]
    if _named_color(text):
        main, second, accent = spec.primary_color, spec.secondary_color, spec.accent_color
    P = Painter(S)
    hair = tuple(int(c) for c in rng.choice([(70, 44, 28), (40, 30, 24), (200, 160, 80), (150, 60, 30), (30, 30, 34)]))
    boots = (70, 50, 36) if kind not in ("knight", "robot") else (110, 116, 126)
    cx = 0.5
    # Behind the body: quiver, cape
    if kind == "archer":
        P.rrect(cx + 0.06, 0.36, cx + 0.15, 0.62, 0.02, (120, 80, 46))
        for i in range(3):
            P.line(cx + 0.08 + i * 0.025, 0.36, cx + 0.07 + i * 0.03, 0.30, 0.012, (220, 220, 210))
    if kind in ("knight", "hero"):
        P.poly([(cx - 0.14, 0.45), (cx + 0.14, 0.45), (cx + 0.2, 0.86), (cx - 0.2, 0.86)], second if kind == "knight" else (150, 40, 40))
    # Legs and boots
    for sx in (-1, 1):
        P.rrect(cx + sx * 0.065 - 0.045, 0.64, cx + sx * 0.065 + 0.045, 0.88, 0.02, second if kind != "knight" else main)
        P.ell(cx + sx * 0.07, 0.895, 0.06, 0.035, boots)
    # Robe for casters
    if kind == "mage":
        P.poly([(cx - 0.13, 0.44), (cx + 0.13, 0.44), (cx + 0.2, 0.9), (cx - 0.2, 0.9)], main)
        P.poly([(cx - 0.03, 0.46), (cx + 0.03, 0.46), (cx + 0.05, 0.9), (cx - 0.05, 0.9)], accent, flat=True)
    # Torso
    torso_col = main
    P.rrect(cx - 0.13, 0.43, cx + 0.13, 0.69, 0.05, torso_col, gloss=0.35 if kind in ("knight", "robot") else 0.0)
    if kind == "zombie":
        for i in range(4):  # torn shirt hem
            x = cx - 0.12 + i * 0.07
            P.poly([(x, 0.66), (x + 0.07, 0.66), (x + 0.035, 0.72)], torso_col, outline=False)
        P.ell(cx + 0.04, 0.53, 0.035, 0.03, (150, 30, 30), outline=False)
    if kind == "skeleton":
        for i in range(4):
            P.rrect(cx - 0.09, 0.47 + i * 0.045, cx + 0.09, 0.485 + i * 0.045, 0.01, skin, outline=False)
    if kind == "knight":
        P.poly([(cx - 0.06, 0.45), (cx + 0.06, 0.45), (cx, 0.62)], accent, outline=False, flat=True)
    if kind == "soldier":
        P.rrect(cx - 0.11, 0.46, cx + 0.11, 0.62, 0.02, second)  # vest
        for sx in (-1, 1):
            P.rrect(cx + sx * 0.055 - 0.03, 0.55, cx + sx * 0.055 + 0.03, 0.6, 0.008, (90, 104, 70))
    # Belt
    if kind not in ("mage", "skeleton", "robot"):
        P.rrect(cx - 0.135, 0.645, cx + 0.135, 0.675, 0.008, (60, 40, 28))
        P.rrect(cx - 0.02, 0.642, cx + 0.02, 0.678, 0.006, accent)
    # Arms
    arm_y0 = 0.45
    arms_forward = kind == "zombie"
    for sx in (-1, 1):
        if arms_forward:
            P.rrect(cx + sx * 0.12 - 0.04, 0.47, cx + sx * 0.12 + 0.04, 0.56, 0.03, torso_col)
            P.ell(cx + sx * 0.12, 0.575, 0.045, 0.04, skin)
            continue
        sleeve = main if kind != "skeleton" else skin
        P.rrect(cx + sx * 0.165 - 0.038, arm_y0, cx + sx * 0.165 + 0.038, 0.64, 0.03, sleeve)
        P.ell(cx + sx * 0.168, 0.655, 0.036, 0.036, skin if kind != "knight" else main)
        if kind in ("knight", "soldier", "robot"):
            P.ell(cx + sx * 0.15, 0.455, 0.06, 0.045, main if kind != "soldier" else second, gloss=0.3)
    _draw_head(P, kind, text, cx, 0.3, main, second, accent, skin, hair, rng)
    # Held items
    if kind == "knight":
        _sword(P, cx + 0.168, 0.66, 0.36, -8)
        _shield(P, cx - 0.17, 0.58, 0.09, face=second, rim=accent, emblem=accent)
    elif kind == "hero":
        _sword(P, cx + 0.168, 0.66, 0.32, -10)
    elif kind == "mage":
        _staff(P, cx + 0.2, 0.86, 0.6, orb=accent if _named_color(text) else (110, 190, 255))
    elif kind == "archer":
        _bow(P, cx - 0.2, 0.55, 0.42)
    elif kind == "rogue":
        _dagger(P, cx + 0.168, 0.66, 0.16, -30)
        _dagger(P, cx - 0.168, 0.66, 0.16, 30)
    elif kind == "soldier":
        _gun(P, cx + 0.02, 0.6, 0.42, -12)
    elif kind == "orc":
        _axe(P, cx + 0.168, 0.7, 0.42, -6)
    elif kind == "skeleton":
        _sword(P, cx + 0.168, 0.66, 0.28, -10, blade=(160, 150, 130))
    return P.img


# ---------------------------------------------------------------------------
# Creatures
# ---------------------------------------------------------------------------

def creature_kind(text: str) -> str:
    for kind, words in (("slime", ("slime", "blob", "ooze", "jelly")), ("bat", ("bat", "vampire bat")),
                        ("ghost", ("ghost", "spirit", "phantom", "wraith", "specter", "spectre")),
                        ("spider", ("spider", "arachnid")), ("eye", ("eye", "beholder", "eyeball")),
                        ("dragon", ("dragon", "wyvern", "drake"))):
        if _has(text, *words):
            return kind
    return "imp"


def spr_creature(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    text = _words(spec)
    kind = creature_kind(text)
    defaults = {"slime": (90, 200, 90), "bat": (90, 70, 110), "ghost": (200, 220, 240), "spider": (60, 50, 60),
                "eye": (220, 120, 140), "dragon": (170, 50, 40), "imp": (190, 70, 60)}
    body = spec.primary_color if _named_color(text) else defaults[kind]
    dark = tuple(int(c * 0.55) for c in body)
    P = Painter(S)
    cx = 0.5

    def eyes(y, sep, r, pupil=(20, 20, 24), white=(250, 250, 250)):
        for sx in (-1, 1):
            P.ell(cx + sx * sep, y, r, r * 1.15, white, outline=False, flat=True)
            P.ell(cx + sx * sep * 0.9, y + r * 0.2, r * 0.55, r * 0.7, pupil, outline=False, flat=True)
            P.ell(cx + sx * sep * 0.9 - r * 0.2, y - r * 0.15, r * 0.18, r * 0.18, (255, 255, 255), outline=False, flat=True)

    if kind == "slime":
        P.ell(cx, 0.88, 0.32, 0.04, (0, 0, 0), outline=False, flat=True)
        P.paint(P.mask(lambda d: (d.chord([0.18 * S, 0.3 * S, 0.82 * S, 1.3 * S], 180, 360, fill=255),
                                  d.rectangle([0.18 * S, 0.79 * S, 0.82 * S, 0.88 * S], fill=255))), body, gloss=0.9)
        P.ell(cx - 0.17, 0.75, 0.05, 0.04, tuple(min(255, int(c * 1.2)) for c in body), outline=False)
        eyes(0.6, 0.1, 0.05)
        P.paint(P.mask(lambda d: d.chord([0.44 * S, 0.66 * S, 0.56 * S, 0.74 * S], 0, 180, fill=255)), (40, 30, 30), outline=False, flat=True)
    elif kind == "bat":
        for sx in (-1, 1):
            P.poly([(cx + sx * 0.08, 0.45), (cx + sx * 0.42, 0.3), (cx + sx * 0.38, 0.48), (cx + sx * 0.3, 0.44),
                    (cx + sx * 0.26, 0.56), (cx + sx * 0.18, 0.5), (cx + sx * 0.1, 0.58)], dark)
            P.poly([(cx + sx * 0.06, 0.32), (cx + sx * 0.12, 0.2), (cx + sx * 0.13, 0.36)], body)
        P.ell(cx, 0.46, 0.13, 0.15, body)
        eyes(0.42, 0.055, 0.035, pupil=(200, 30, 30))
        for sx in (-1, 1):
            P.poly([(cx + sx * 0.02, 0.52), (cx + sx * 0.045, 0.52), (cx + sx * 0.03, 0.57)], (250, 250, 250), outline=False, flat=True)
    elif kind == "ghost":
        pts = [(0.25, 0.85)]
        for i in range(7):
            pts.append((0.25 + i * 0.083 + 0.04, 0.8 if i % 2 == 0 else 0.88))
        pts.append((0.75, 0.85))
        P.paint(P.mask(lambda d: (d.ellipse([0.25 * S, 0.18 * S, 0.75 * S, 0.68 * S], fill=255),
                                  d.polygon([(x * S, y * S) for x, y in [(0.25, 0.43), (0.75, 0.43)] + pts[::-1]], fill=255))),
                body, gloss=0.5, glow=(200, 230, 255))
        for sx in (-1, 1):
            P.ell(cx + sx * 0.08, 0.42, 0.04, 0.06, (30, 30, 50), outline=False, flat=True)
        P.ell(cx, 0.55, 0.04, 0.05, (30, 30, 50), outline=False, flat=True)
    elif kind == "spider":
        for sx in (-1, 1):
            for i in range(4):
                y = 0.5 + i * 0.06
                P.line(cx + sx * 0.1, y, cx + sx * 0.3, y - 0.12 + i * 0.03, 0.022, dark)
                P.line(cx + sx * 0.3, y - 0.12 + i * 0.03, cx + sx * 0.4, y + 0.12, 0.018, dark)
        P.ell(cx, 0.66, 0.17, 0.16, body, gloss=0.6)
        P.ell(cx, 0.46, 0.1, 0.09, body)
        for sx in (-1, 1):
            for k in range(2):
                P.ell(cx + sx * (0.025 + k * 0.035), 0.43 + k * 0.01, 0.016, 0.016, (230, 30, 30), outline=False, flat=True, glow=(255, 40, 40))
    elif kind == "eye":
        for i in range(6):
            a = np.radians(200 + i * 28)
            P.line(cx + np.cos(a) * 0.2, 0.5 + np.sin(a) * 0.2, cx + np.cos(a) * 0.36, 0.5 + np.sin(a) * 0.32, 0.025, dark)
            P.ell(cx + np.cos(a) * 0.36, 0.5 + np.sin(a) * 0.32, 0.03, 0.03, body)
        P.ell(cx, 0.55, 0.26, 0.26, body, gloss=0.4)
        P.ell(cx, 0.55, 0.16, 0.16, (250, 246, 240), outline=False)
        P.ell(cx, 0.56, 0.09, 0.1, (60, 160, 90), outline=False)
        P.ell(cx, 0.56, 0.045, 0.06, (10, 10, 12), outline=False, flat=True)
        P.ell(cx - 0.04, 0.51, 0.02, 0.02, (255, 255, 255), outline=False, flat=True)
    elif kind == "dragon":
        for sx in (-1, 1):
            P.poly([(cx + sx * 0.1, 0.45), (cx + sx * 0.44, 0.2), (cx + sx * 0.4, 0.5), (cx + sx * 0.18, 0.6)], dark)
        P.poly([(cx + 0.12, 0.75), (cx + 0.38, 0.86), (cx + 0.44, 0.8), (cx + 0.16, 0.68)], body)
        P.ell(cx, 0.62, 0.16, 0.2, body, gloss=0.3)
        P.ell(cx, 0.66, 0.09, 0.13, (230, 200, 120), outline=False)
        for sx in (-1, 1):
            P.ell(cx + sx * 0.08, 0.84, 0.06, 0.05, body)
        P.ell(cx, 0.36, 0.12, 0.1, body)
        P.rrect(cx - 0.07, 0.38, cx + 0.07, 0.46, 0.03, body)
        for sx in (-1, 1):
            P.poly([(cx + sx * 0.06, 0.29), (cx + sx * 0.14, 0.18), (cx + sx * 0.1, 0.31)], (230, 220, 190))
        eyes(0.34, 0.05, 0.025, pupil=(200, 150, 20))
    else:  # imp / generic monster
        P.ell(cx, 0.86, 0.22, 0.035, (0, 0, 0), outline=False, flat=True)
        for sx in (-1, 1):
            P.rrect(cx + sx * 0.08 - 0.04, 0.66, cx + sx * 0.08 + 0.04, 0.86, 0.03, dark)
            P.line(cx + sx * 0.16, 0.5, cx + sx * 0.27, 0.68, 0.05, body)
            P.poly([(cx + sx * 0.08, 0.26), (cx + sx * 0.2, 0.08), (cx + sx * 0.15, 0.28)], (240, 230, 200))
        P.ell(cx, 0.5, 0.2, 0.24, body, gloss=0.3)
        eyes(0.42, 0.08, 0.045, pupil=(220, 180, 20))
        P.paint(P.mask(lambda d: d.chord([0.38 * S, 0.5 * S, 0.62 * S, 0.62 * S], 0, 180, fill=255)), (50, 20, 20), outline=False, flat=True)
        for i in range(4):
            x = 0.4 + i * 0.055
            P.poly([(x, 0.56), (x + 0.04, 0.56), (x + 0.02, 0.6)], (250, 250, 240), outline=False, flat=True)
    return P.img


# ---------------------------------------------------------------------------
# Weapon / item icons
# ---------------------------------------------------------------------------

def spr_weapon_icon(S: int, spec: AssetSpec, rng: np.random.Generator) -> Image.Image:
    text = _words(spec)
    P = Painter(S)
    metal = spec.primary_color if _named_color(text) else None
    if _has(text, "axe", "hatchet", "tomahawk"):
        _axe(P, 0.28, 0.88, 0.8, 35, head=metal or (170, 176, 184))
    elif _has(text, "bow", "longbow", "crossbow"):
        _bow(P, 0.5, 0.5, 0.82)
        P.line(0.12, 0.62, 0.86, 0.38, 0.016, (150, 110, 60))
        P.poly([(0.86, 0.38), (0.8, 0.36), (0.83, 0.42)], (180, 186, 196))
    elif _has(text, "staff", "wand", "scepter", "sceptre"):
        _staff(P, 0.5, 0.92, 0.74, orb=metal or (110, 190, 255))
    elif _has(text, "dagger", "knife"):
        _dagger(P, 0.3, 0.75, 0.62, 42)
    elif _has(text, "hammer", "mace", "warhammer"):
        P.line(0.3, 0.86, 0.62, 0.3, 0.05, (118, 80, 44))
        P.poly([(0.48, 0.14), (0.8, 0.32), (0.7, 0.5), (0.38, 0.32)], metal or (150, 156, 166), gloss=0.4)
    elif _has(text, "spear", "lance", "trident"):
        P.line(0.16, 0.9, 0.74, 0.22, 0.03, (118, 80, 44))
        P.poly([(0.7, 0.26), (0.86, 0.08), (0.78, 0.3)], metal or (190, 196, 206), gloss=0.5)
    elif _has(text, "gun", "rifle", "pistol", "shotgun", "blaster"):
        _gun(P, 0.52, 0.5, 0.86, -10, metal=metal or (60, 64, 70))
    elif _has(text, "shield"):
        _shield(P, 0.5, 0.45, 0.32, face=metal or (150, 40, 40))
    else:  # sword
        _sword(P, 0.26, 0.8, 0.82, 42, blade=metal or (205, 212, 222))
    return P.img


def _held_item(P: Painter, kind: str, text: str, hx: float, hy: float, accent) -> None:
    if kind in ("knight", "hero", "skeleton"):
        _sword(P, hx, hy, 0.34, -20)
    elif kind == "mage":
        _staff(P, hx, hy + 0.2, 0.55, orb=accent if _named_color(text) else (110, 190, 255))
    elif kind == "rogue":
        _dagger(P, hx, hy, 0.16, -30)
    elif kind == "soldier":
        _gun(P, hx + 0.05, hy - 0.02, 0.36, -25)
    elif kind == "orc":
        _axe(P, hx, hy + 0.04, 0.4, -15)


def layered_character_layers(S: int, spec: AssetSpec, rng: np.random.Generator):
    """Cut-out character parts on separate full-canvas layers, positioned to match the 2D layered skeleton:
    root (0.5, 0.58), spine to (0.5, 0.33), head to (0.5, 0.12), arms from (0.35/0.65, 0.38) to (0.2/0.8, 0.58),
    legs from (0.42/0.58, 0.6) to (0.41/0.59, 0.92). Each joint has a round overlapping end so rotation leaves no gaps."""
    text = _words(spec)
    kind = character_kind(text)
    main, second, accent, skin = _PALETTES[kind]
    if _named_color(text):
        main, second, accent = spec.primary_color, spec.secondary_color, spec.accent_color
    hair = tuple(int(c) for c in rng.choice([(70, 44, 28), (40, 30, 24), (200, 160, 80), (150, 60, 30), (30, 30, 34)]))
    boots = (70, 50, 36) if kind not in ("knight", "robot") else (110, 116, 126)
    leg_col = second if kind not in ("knight", "robot") else main
    sleeve = main if kind != "skeleton" else skin
    hand = skin if kind not in ("knight", "robot") else main
    layers = {}

    for side, x0, x1 in (("l", 0.415, 0.41), ("r", 0.585, 0.59)):
        P = Painter(S)
        P.ell(x0, 0.6, 0.06, 0.05, leg_col)
        P.rrect(x0 - 0.052, 0.6, x0 + 0.052, 0.88, 0.03, leg_col)
        P.ell(x1 + (0.01 if side == "r" else -0.01), 0.905, 0.075, 0.04, boots)
        layers[f"leg_{side}"] = P.img

    P = Painter(S)
    if kind == "mage":
        P.poly([(0.36, 0.5), (0.64, 0.5), (0.7, 0.8), (0.3, 0.8)], main)
        P.poly([(0.47, 0.5), (0.53, 0.5), (0.55, 0.8), (0.45, 0.8)], accent, flat=True)
    if kind in ("knight", "hero"):
        P.poly([(0.37, 0.36), (0.63, 0.36), (0.69, 0.74), (0.31, 0.74)], second if kind == "knight" else (150, 40, 40))
    P.rrect(0.35, 0.32, 0.65, 0.62, 0.05, main, gloss=0.35 if kind in ("knight", "robot") else 0.0)
    if kind == "knight":
        P.poly([(0.44, 0.35), (0.56, 0.35), (0.5, 0.52)], accent, outline=False, flat=True)
    elif kind == "soldier":
        P.rrect(0.37, 0.35, 0.63, 0.53, 0.02, second)
        for sx in (-1, 1):
            P.rrect(0.5 + sx * 0.06 - 0.035, 0.45, 0.5 + sx * 0.06 + 0.035, 0.51, 0.008, (90, 104, 70))
    elif kind == "skeleton":
        for i in range(4):
            P.rrect(0.4, 0.37 + i * 0.05, 0.6, 0.385 + i * 0.05, 0.01, skin, outline=False)
    elif kind == "zombie":
        P.ell(0.55, 0.44, 0.04, 0.035, (150, 30, 30), outline=False)
    if kind not in ("mage", "skeleton", "robot"):
        P.rrect(0.345, 0.56, 0.655, 0.595, 0.008, (60, 40, 28))
        P.rrect(0.475, 0.555, 0.525, 0.6, 0.006, accent)
    layers["torso"] = P.img

    for side, sx in (("l", -1), ("r", 1)):
        P = Painter(S)
        shx, hx, hy = 0.5 + sx * 0.15, 0.5 + sx * 0.3, 0.58
        if side == "l" and kind == "knight":
            _shield(P, hx - 0.02, hy - 0.02, 0.09, face=second, rim=accent, emblem=accent)
        if side == "l" and kind == "archer":
            _bow(P, hx - 0.03, hy - 0.04, 0.36)
        if side == "l" and kind == "rogue":
            _dagger(P, hx, hy, 0.16, 30)
        P.line(shx, 0.38, hx, hy - 0.02, 0.075, sleeve)
        P.ell(shx, 0.38, 0.05, 0.05, sleeve)
        if kind in ("knight", "soldier", "robot"):
            P.ell(shx, 0.36, 0.065, 0.05, main if kind != "soldier" else second, gloss=0.3)
        P.ell(hx, hy, 0.04, 0.04, hand)
        if side == "r":
            _held_item(P, kind, text, hx, hy + 0.01, accent)
        layers[f"arm_{side}"] = P.img

    P = Painter(S)
    P.ox, P.oy, P.k = 0.0, 0.215 - 0.3 * 0.92, 0.92
    P.ox = 0.5 - 0.5 * 0.92
    P.rrect(0.46, 0.4, 0.54, 0.47, 0.02, skin)  # neck tucks under the head
    _draw_head(P, kind, text, 0.5, 0.3, main, second, accent, skin, hair, rng)
    layers["head"] = P.img
    return layers
