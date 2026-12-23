"""Generate the checked-in placeholder images referenced by README.md.

Run from the repository root:

    python tools/make_media_placeholders.py

Each image is a clearly labelled placeholder so the README never shows a broken
image before real captures are recorded. Replace the files in docs/media/ with
real captures following docs/media/CAPTURE_GUIDE.md.
"""

from __future__ import annotations

from pathlib import Path
import math
import random

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "docs" / "media"

BG = (11, 15, 22)
PANEL = (18, 25, 36)
PANEL_2 = (23, 33, 47)
PANEL_3 = (29, 41, 58)
BORDER = (40, 55, 75)
TEXT = (232, 239, 248)
MUTED = (139, 158, 183)
ORANGE = (255, 159, 67)
TEAL = (79, 209, 197)
PURPLE = (167, 139, 250)
GREEN = (74, 222, 128)
RED = (248, 113, 113)
BLUE = (96, 165, 250)
YELLOW = (250, 204, 21)

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    name = "consolab.ttf" if mono and bold else "consola.ttf" if mono else "segoeuib.ttf" if bold else "segoeui.ttf"
    key = (name, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    for base in (Path(r"C:\Windows\Fonts"), Path("/usr/share/fonts/truetype/dejavu")):
        path = base / name
        if path.exists():
            f = ImageFont.truetype(str(path), size)
            _FONT_CACHE[key] = f
            return f
    f = ImageFont.load_default(size=size)
    _FONT_CACHE[key] = f
    return f


def rr(draw: ImageDraw.ImageDraw, box, fill, outline=None, radius=10, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def label(draw, xy, text, size=22, color=TEXT, bold=False, mono=False, anchor="la"):
    draw.text(xy, text, font=font(size, bold=bold, mono=mono), fill=color, anchor=anchor)


def btn(draw, xywh, text, primary=False, accent=None, size=18, text_color=None):
    x, y, w, h = xywh
    fill = accent or (ORANGE if primary else PANEL_3)
    outline = None if (primary or accent) else BORDER
    rr(draw, (x, y, x + w, y + h), fill, outline=outline, radius=8)
    col = text_color or (BG if (primary or accent) else TEXT)
    label(draw, (x + w / 2, y + h / 2), text, size=size, color=col, bold=True, anchor="mm")


def vertical_gradient(size, top, bottom):
    w, h = size
    img = Image.new("RGB", size, top)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        d.line([(0, y), (w, y)], fill=col)
    return img


def viewport_grid(draw, box, horizon_ratio=0.42, accent=TEAL):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    draw.rectangle(box, fill=(13, 20, 30))
    horizon = y0 + int(h * horizon_ratio)
    # sky gradient band
    for i in range(28):
        t = i / 27
        col = (int(22 + 30 * t), int(34 + 32 * t), int(52 + 38 * t))
        draw.rectangle((x0, y0 + int((horizon - y0) * i / 28), x1, y0 + int((horizon - y0) * (i + 1) / 28) + 1), fill=col)
    draw.rectangle((x0, horizon, x1, y1), fill=(11, 17, 25))
    # perspective floor grid
    cx = (x0 + x1) // 2
    for i in range(-9, 10):
        draw.line([(cx + i * (w // 22), horizon), (cx + i * (w // 4.2), y1)], fill=(28, 43, 60), width=1)
    for i in range(1, 13):
        t = (i / 12) ** 1.9
        yy = horizon + int((y1 - horizon) * t)
        draw.line([(x0, yy), (x1, yy)], fill=(27, 41, 58), width=1)
    draw.line([(x0, horizon), (x1, horizon)], fill=(52, 74, 98), width=2)


def draw_cube(draw, cx, cy, s, color=ORANGE, wire=None):
    wire = wire or (255, 210, 150)
    front = [(cx - s, cy - s * 0.55), (cx + s * 0.35, cy - s * 0.55), (cx + s * 0.35, cy + s * 0.65), (cx - s, cy + s * 0.65)]
    top = [(cx - s, cy - s * 0.55), (cx - s * 0.55, cy - s * 1.05), (cx + s * 0.8, cy - s * 1.05), (cx + s * 0.35, cy - s * 0.55)]
    side = [(cx + s * 0.35, cy - s * 0.55), (cx + s * 0.8, cy - s * 1.05), (cx + s * 0.8, cy + s * 0.15), (cx + s * 0.35, cy + s * 0.65)]
    draw.polygon(top, fill=tuple(min(255, int(c * 1.15)) for c in color), outline=wire)
    draw.polygon(side, fill=tuple(int(c * 0.68) for c in color), outline=wire)
    draw.polygon(front, fill=tuple(int(c * 0.9) for c in color), outline=wire)


def gallery_thumb(draw, x, y, w, h, kind: str, tint):
    rr(draw, (x, y, x + w, y + h), (15, 23, 34), outline=BORDER, radius=6)
    cx, cy = x + w / 2, y + h / 2
    if kind == "cube":
        draw_cube(draw, cx, cy + 3, min(w, h) * 0.27, tint)
    elif kind == "sprite":
        draw.ellipse((cx - w * 0.2, cy - h * 0.28, cx + w * 0.2, cy + h * 0.24), fill=tint, outline=(255, 255, 255))
        draw.rectangle((cx - w * 0.09, cy - h * 0.36, cx + w * 0.09, cy - h * 0.2), fill=tint)
    elif kind == "tex":
        for i in range(4):
            for j in range(3):
                col = tuple(int(c * (0.55 + 0.12 * ((i + j) % 3))) for c in tint)
                draw.rectangle((x + 6 + i * (w - 12) / 4, y + 6 + j * (h - 12) / 3,
                                x + 6 + (i + 1) * (w - 12) / 4 - 2, y + 6 + (j + 1) * (h - 12) / 3 - 2), fill=col)
    elif kind == "audio":
        rnd = random.Random(7)
        pts = []
        for i in range(20):
            pts.append((x + 8 + i * (w - 16) / 19, cy + rnd.uniform(-h * 0.26, h * 0.26)))
        draw.line(pts, fill=tint, width=3)


def badge(draw, xy, text, fill=PANEL_3, fg=TEXT, size=16):
    tw = draw.textlength(text, font=font(size, bold=True))
    x, y = xy
    rr(draw, (x, y, x + tw + 24, y + size + 14), fill, outline=BORDER, radius=14)
    label(draw, (x + 12, y + 6), text, size=size, color=fg, bold=True)


def top_bar(draw, W, title, subtitle, buttons, active=None, tabs=None):
    draw.rectangle((0, 0, W, 68), fill=(13, 19, 28))
    draw.line((0, 68, W, 68), fill=BORDER, width=1)
    # logo mark
    cx, cy = 36, 34
    draw.polygon([(cx, cy - 15), (cx + 14, cy - 7), (cx + 14, cy + 8), (cx, cy + 16), (cx - 14, cy + 8), (cx - 14, cy - 7)], fill=ORANGE)
    draw.polygon([(cx, cy - 7), (cx + 7, cy - 3), (cx + 7, cy + 4), (cx, cy + 8), (cx - 7, cy + 4), (cx - 7, cy - 3)], fill=(24, 32, 46))
    label(draw, (60, 20), title, size=23, bold=True)
    if subtitle:
        label(draw, (60, 44), subtitle, size=13, color=MUTED)
    x = W - 24
    for b in reversed(buttons):
        text = b if isinstance(b, str) else b[0]
        is_primary = (not isinstance(b, str)) and any(part == "primary" for part in b[1:])
        tw = draw.textlength(text, font=font(16, bold=True)) + 28
        x -= int(tw)
        btn(draw, (x, 18, tw, 34), text, primary=is_primary, size=15)
        x -= 10
    if tabs:
        tx = 370
        for t in tabs:
            on = t == active
            tw = int(draw.textlength(t, font=font(17, bold=on))) + 30
            if on:
                rr(draw, (tx, 20, tx + tw, 50), PANEL_3, outline=BORDER, radius=8)
            label(draw, (tx + tw / 2, 35), t, size=17, color=TEXT if on else MUTED, bold=on, anchor="mm")
            tx += tw + 4


def placeholder_ribbon(draw, W, H, name, size_text):
    """Draw a labelled placeholder strip along the bottom edge (never hides UI content)."""
    draw.rectangle((0, H - 38, W, H), fill=(9, 13, 19))
    draw.line((0, H - 38, W, H - 38), fill=BORDER, width=1)
    label(draw, (24, H - 25), "Placeholder art - replace with a real CodeForge capture: docs/media/CAPTURE_GUIDE.md",
          size=15, color=MUTED)
    tag = f"PLACEHOLDER  |  {name}  |  {size_text}"
    tw = int(draw.textlength(tag, font=font(14, bold=True)))
    rr(draw, (W - tw - 52, H - 30, W - 20, H - 8), (48, 35, 15), outline=(120, 84, 32), radius=10)
    label(draw, (W - 36, H - 28), tag, size=14, color=ORANGE, bold=True, anchor="ra")


def render_studio(W=1600, H=900) -> Image.Image:
    img = vertical_gradient((W, H), (10, 14, 21), (13, 19, 29))
    d = ImageDraw.Draw(img)
    top_bar(d, W, "CodeForge Studio", "Local game asset studio", [
        ("AI", "primary"), ("Map Maker"), ("Engine"), ("3D Editor"),
    ], tabs=["Generate", "Rig & IK", "Animate", "Audio SFX", "Code Lab"])
    # status pill (kept left of the action buttons)
    rr(d, (W - 700, 20, W - 480, 50), PANEL_3, outline=BORDER, radius=15)
    d.ellipse((W - 686, 29, W - 672, 43), fill=GREEN)
    label(d, (W - 662, 35), "Local AI ready", size=15, color=MUTED, anchor="lm")
    # left controls
    lx, ly, lw = 24, 92, 360
    rr(d, (lx, ly, lx + lw, H - 60), PANEL, outline=BORDER, radius=14)
    label(d, (lx + 20, ly + 18), "Generate", size=24, bold=True)
    modes = [("2D", False), ("3D", True), ("Tileset", False), ("Audio", False)]
    mx = lx + 20
    for name, on in modes:
        bw = 74
        btn(d, (mx, ly + 58, bw, 34), name, primary=on, size=16)
        mx += bw + 8
    label(d, (lx + 20, ly + 116), "PROMPT", size=13, color=MUTED, bold=True)
    rr(d, (lx + 20, ly + 138, lx + lw - 20, ly + 248), (12, 18, 28), outline=BORDER, radius=10)
    label(d, (lx + 34, ly + 154), "heavy toxic zombie brute 3d", size=21, bold=True)
    label(d, (lx + 34, ly + 186), "weathered armor, ember eyes, PBR 1024", size=16, color=MUTED)
    label(d, (lx + 34, ly + 214), "style: gritty low fantasy", size=16, color=MUTED)
    label(d, (lx + 20, ly + 272), "SEED", size=13, color=MUTED, bold=True)
    rr(d, (lx + 20, ly + 292, lx + 210, ly + 336), (12, 18, 28), outline=(88, 66, 34), radius=8)
    label(d, (lx + 34, ly + 300), "481203", size=21, color=ORANGE, bold=True, mono=True)
    btn(d, (lx + 220, ly + 292, 120, 44), "Randomize", size=16)
    # Lock seed & tweak toggle (on)
    rr(d, (lx + 20, ly + 352, lx + lw - 20, ly + 402), (16, 34, 38), outline=(42, 104, 102), radius=10)
    rr(d, (lx + 34, ly + 366, lx + 76, ly + 388), TEAL, radius=11)
    d.ellipse((lx + 56, ly + 368, lx + 74, ly + 386), fill=(9, 24, 30))
    label(d, (lx + 90, ly + 367), "Lock Seed & Tweak", size=18, bold=True)
    label(d, (lx + 90, ly + 392), "re-roll details, keep the same base seed", size=13, color=MUTED)
    # settings rows
    label(d, (lx + 20, ly + 428), "DETAIL", size=13, color=MUTED, bold=True)
    for i, (name, val) in enumerate([("Engine", "Procedural"), ("Resolution", "1024 px"), ("PBR bake", "On"), ("LODs", "LOD1 + LOD2")]):
        yy = ly + 454 + i * 42
        label(d, (lx + 24, yy), name, size=17, color=MUTED)
        rr(d, (lx + 172, yy - 5, lx + lw - 24, yy + 25), (12, 18, 28), outline=BORDER, radius=6)
        label(d, (lx + 184, yy), val, size=16)
    btn(d, (lx + 20, H - 116, lw - 40, 46), "Generate Asset", primary=True, size=20)
    label(d, (lx + lw / 2, H - 56), "Estimated: ~4 s on CPU", size=14, color=MUTED, anchor="mm")

    # center viewport
    vx, vy, vw = lx + lw + 20, 92, W - (lx + lw + 20) - 340
    vh = H - 92 - 156
    rr(d, (vx, vy, vx + vw, vy + vh), PANEL, outline=BORDER, radius=14)
    vp = (vx + 12, vy + 12, vx + vw - 12, vy + vh - 62)
    viewport_grid(d, vp, horizon_ratio=0.47, accent=ORANGE)
    # soft light pool
    d.ellipse((vp[0] + vw * 0.28, vp[3] - 210, vp[0] + vw * 0.7, vp[3] + 20), fill=(22, 30, 38))
    # character silhouette built from primitives
    cx = vp[0] + (vp[2] - vp[0]) * 0.5
    base_y = vp[3] - 185
    d.ellipse((cx - 68, base_y - 250, cx + 68, base_y - 106), fill=(74, 94, 86), outline=(117, 150, 132), width=3)
    d.rectangle((cx - 86, base_y - 112, cx + 86, base_y + 40), fill=(58, 78, 78), outline=(101, 134, 126), width=3)
    d.rectangle((cx - 122, base_y - 96, cx - 82, base_y + 30), fill=(50, 68, 70), outline=(101, 134, 126), width=2)
    d.rectangle((cx + 82, base_y - 96, cx + 122, base_y + 30), fill=(50, 68, 70), outline=(101, 134, 126), width=2)
    d.rectangle((cx - 78, base_y + 40, cx - 14, base_y + 170), fill=(45, 60, 64), outline=(91, 122, 116), width=2)
    d.rectangle((cx + 14, base_y + 40, cx + 78, base_y + 170), fill=(45, 60, 64), outline=(91, 122, 116), width=2)
    for ex in (-30, 30):
        d.ellipse((cx + ex - 11, base_y - 194, cx + ex + 11, base_y - 172), fill=ORANGE)
        d.ellipse((cx + ex - 5, base_y - 188, cx + ex + 2, base_y - 181), fill=(255, 244, 200))
    d.arc((cx - 22, base_y - 152, cx + 22, base_y - 126), 15, 165, fill=(30, 42, 42), width=4)
    # viewport chrome
    badge(d, (vp[0] + 16, vp[1] + 16), "PERSPECTIVE", fill=(15, 23, 34), fg=MUTED, size=14)
    stats = "Tris 4,812  |  2 materials  |  GLB"
    sw = int(d.textlength(stats, font=font(14, bold=True, mono=True))) + 28
    rr(d, (vp[2] - sw - 16, vp[1] + 16, vp[2] - 16, vp[1] + 46), (12, 18, 28), outline=BORDER, radius=15)
    label(d, (vp[2] - sw - 2, vp[1] + 23), stats, size=14, color=MUTED, bold=True, mono=True)
    for i, c in enumerate([ORANGE, TEAL, PURPLE, GREEN]):
        d.ellipse((vp[2] - 102 + i * 23, vp[3] - 34, vp[2] - 88 + i * 23, vp[3] - 20), fill=c)
    # bottom bar of viewport - tabs
    for i, t in enumerate(["Preview", "Wireframe", "UV", "History"]):
        label(d, (vp[0] + 16 + i * 100, vp[3] - 37), t, size=16, color=TEXT if i == 0 else MUTED, bold=(i == 0))

    # right gallery
    gx, gw = vx + vw + 18, W - (vx + vw + 18) - 24
    rr(d, (gx, vy, gx + gw, H - 60), PANEL, outline=BORDER, radius=14)
    label(d, (gx + 18, vy + 18), "Assets (12)", size=22, bold=True)
    rr(d, (gx + 18, vy + 54, gx + gw - 18, vy + 88), (12, 18, 28), outline=BORDER, radius=8)
    label(d, (gx + 30, vy + 63), "Search assets or tags...", size=15, color=MUTED)
    items = [
        ("toxic_brute", "3D", "cube", (106, 148, 122)),
        ("blood_metal", "PBR", "tex", (142, 86, 62)),
        ("medkit_icon", "2D", "sprite", (220, 80, 80)),
        ("heavy_shotgun", "3D", "cube", (146, 150, 164)),
        ("shotgun_fire", "SFX", "audio", ORANGE),
        ("ember_knight", "3D", "cube", (188, 122, 72)),
        ("dungeon_floor", "TILE", "tex", (84, 132, 100)),
        ("hellhound", "3D", "cube", (138, 92, 84)),
    ]
    row_h = (H - 60 - (vy + 100) - 16) // 8
    for i, (name, tag, kind, tint) in enumerate(items):
        yy = vy + 100 + i * row_h
        if i == 0:
            rr(d, (gx + 10, yy, gx + gw - 10, yy + row_h - 6), (24, 35, 50), outline=(80, 110, 138), radius=10)
        gallery_thumb(d, gx + 20, yy + 6, row_h - 24, row_h - 20, kind, tint)
        label(d, (gx + row_h + 6, yy + 12), name, size=16, bold=True)
        label(d, (gx + row_h + 6, yy + 36), f"{tag}  -  procedural", size=13, color=MUTED)
        badge(d, (gx + gw - 64, yy + 14), "seed", fill=(14, 25, 34), fg=TEAL, size=12)

    # bottom recipe strip
    by = H - 142
    rr(d, (vx, by, W - 24, H - 52), PANEL, outline=BORDER, radius=14)
    label(d, (vx + 20, by + 14), "RECIPE  toxic_brute_zombie_4812", size=15, color=ORANGE, bold=True, mono=True)
    labels = [("seed", "481203"), ("version", "2"), ("parent", "toxic_brute_zombie_4811"), ("engine", "procedural")]
    xx = vx + 20
    for k, v in labels:
        label(d, (xx, by + 48), k.upper(), size=12, color=MUTED, bold=True)
        label(d, (xx, by + 66), v, size=15, mono=True)
        xx += 210
    placeholder_ribbon(d, W, H, "studio-generator.png", f"{W}x{H}")
    return img


def render_map_maker(W=1600, H=900) -> Image.Image:
    img = vertical_gradient((W, H), (10, 14, 21), (14, 18, 27))
    d = ImageDraw.Draw(img)
    top_bar(d, W, "CodeForge Map Maker", "blackwater_mill  -  wave survival", [
        ("Save"), ("Play"), ("Export game"), ("Send to Native 3D Engine", "primary"),
    ])
    # left palette
    lx, ly, lw = 24, 90, 292
    rr(d, (lx, ly, lx + lw, H - 64), PANEL, outline=BORDER, radius=14)
    tabs = ["Assets", "Build", "Gameplay", "Objects"]
    tx = lx + 12
    for i, t in enumerate(tabs):
        on = i == 1
        tw = int(d.textlength(t, font=font(13, bold=True))) + 18
        btn(d, (tx, ly + 14, tw, 32), t, primary=on, size=13)
        tx += tw + 5
    label(d, (lx + 18, ly + 62), "BRUSHES", size=13, color=MUTED, bold=True)
    for i, (name, sub, tint) in enumerate([
        ("Floor slab", "walkable - 4 x 0.2 x 4", (96, 112, 132)),
        ("Wall block", "solid - 4 x 3 x 0.4", (134, 98, 76)),
        ("Ramp", "walkable - 3 x 1.6 x 4", (84, 124, 112)),
        ("Stairs", "walkable - 2.4 x 2.4 x 4", (110, 104, 140)),
    ]):
        yy = ly + 90 + i * 68
        rr(d, (lx + 14, yy, lx + lw - 14, yy + 58), PANEL_2, outline=BORDER, radius=9)
        gallery_thumb(d, lx + 22, yy + 7, 44, 44, "cube" if i < 2 else "tex", tint)
        label(d, (lx + 78, yy + 10), name, size=17, bold=True)
        label(d, (lx + 78, yy + 34), sub, size=13, color=MUTED)
    label(d, (lx + 18, ly + 388), "GAMEPLAY", size=13, color=MUTED, bold=True)
    ents = [("Player spawn", TEAL), ("Zombie window", RED), ("Door + cost", YELLOW), ("Wall buy", ORANGE), ("Perk machine", PURPLE), ("Power switch", BLUE)]
    for i, (name, col) in enumerate(ents):
        yy = ly + 416 + i * 48
        d.ellipse((lx + 22, yy + 11, lx + 40, yy + 29), fill=col)
        label(d, (lx + 54, yy + 8), name, size=17)
        label(d, (lx + lw - 28, yy + 8), "+", size=20, color=MUTED, bold=True, anchor="ra")
    label(d, (lx + 18, H - 110), "Level: blackwater_mill", size=14, color=MUTED, mono=True)

    # viewport
    vx, vy = lx + lw + 20, 90
    vw, vh = W - vx - 336 - 24, H - 90 - 64
    rr(d, (vx, vy, vx + vw, vy + vh), PANEL, outline=BORDER, radius=14)
    vp = (vx + 10, vy + 10, vx + vw - 10, vy + vh - 44)
    viewport_grid(d, vp, horizon_ratio=0.35)
    # isometric-ish map layout
    mx0, my0 = vp[0] + 150, vp[1] + 95
    # floor tiles
    for row in range(7):
        for col in range(9):
            px = mx0 + col * 92 - row * 18
            py = my0 + row * 48 + (col % 2) * 3
            colr = (27 + (row + col) % 2 * 5, 36 + (row + col) % 3 * 3, 50)
            d.polygon([(px, py), (px + 84, py), (px + 72, py + 42), (px - 12, py + 42)], fill=colr, outline=(45, 62, 84))
    # walls
    def wall_block(px, py, w=142, h=92, face=(102, 76, 58), top=(150, 114, 84)):
        d.polygon([(px, py + 28), (px + w, py + 28), (px + w, py + 28 + h), (px, py + 28 + h)], fill=face, outline=(54, 42, 34))
        d.polygon([(px, py), (px + w, py), (px + w - 16, py + 28), (px - 16, py + 28)], fill=top, outline=(54, 42, 34))
        d.polygon([(px + w, py), (px + w + 20, py - 6), (px + w + 20, py + 28 + h - 6), (px + w, py + 28 + h)], fill=tuple(int(c * 0.7) for c in face))
    wall_block(mx0 - 30, my0 - 58, 330, 104)
    wall_block(mx0 + 440, my0 + 30, 290, 104)
    wall_block(mx0 + 120, my0 + 200, 330, 96)
    wall_block(mx0 + 520, my0 + 250, 150, 96)
    # markers
    def marker(px, py, col, txt):
        d.ellipse((px - 18, py - 18, px + 18, py + 18), fill=col, outline=(255, 255, 255), width=2)
        label(d, (px, py), txt[:1], size=16, color=BG, bold=True, anchor="mm")
    marker(mx0 + 90, my0 + 92, TEAL, "P")
    marker(mx0 + 320, my0 + 136, RED, "Z")
    marker(mx0 + 428, my0 + 82, YELLOW, "D")
    marker(mx0 + 228, my0 + 250, ORANGE, "W")
    marker(mx0 + 592, my0 + 168, PURPLE, "K")
    marker(mx0 + 640, my0 + 304, BLUE, "B")
    # selection box
    d.rectangle((mx0 + 432, my0 + 52, mx0 + 510, my0 + 118), outline=ORANGE, width=3)
    badge(d, (vp[0] + 16, vp[1] + 16), "TOP / PERSPECTIVE", fill=(15, 23, 34), fg=MUTED, size=14)
    # viewport bottom strip
    label(d, (vx + 18, vy + vh - 34), "Objects 42   |   Walkable nodes 118   |   Validation: OK", size=15, color=MUTED, mono=True)
    label(d, (vx + vw - 18, vy + vh - 34), "grid 1 m", size=15, color=TEAL, bold=True, anchor="ra")
    placeholder_ribbon(d, W, H, "map-maker-survival.png", f"{W}x{H}")

    # right panel
    rx, rw = vx + vw + 18, W - (vx + vw + 18) - 24
    rr(d, (rx, vy, rx + rw, H - 64), PANEL, outline=BORDER, radius=14)
    label(d, (rx + 18, vy + 16), "Door - buyable", size=21, bold=True)
    label(d, (rx + 18, vy + 46), "object  door_02  -  zone: yard", size=13, color=MUTED, mono=True)
    label(d, (rx + 18, vy + 82), "TRANSFORM", size=12, color=MUTED, bold=True)
    for i, (axis, val, col) in enumerate([("X", "6.0", RED), ("Y", "0.0", GREEN), ("Z", "4.0", BLUE)]):
        yy = vy + 104 + i * 42
        label(d, (rx + 22, yy + 4), axis, size=16, color=col, bold=True)
        rr(d, (rx + 46, yy, rx + rw - 22, yy + 32), (12, 18, 28), outline=BORDER, radius=6)
        label(d, (rx + 58, yy + 5), val, size=16, mono=True)
    label(d, (rx + 18, vy + 244), "GAMEPLAY", size=12, color=MUTED, bold=True)
    for i, (k, v) in enumerate([("Cost", "750"), ("Opens zone", "yard"), ("Label", "Yard Door"), ("Width", "2.4 m"), ("Height", "2.8 m"), ("Model", "door_plank.glb")]):
        yy = vy + 268 + i * 38
        label(d, (rx + 22, yy), k, size=15, color=MUTED)
        label(d, (rx + rw - 22, yy), v, size=15, anchor="ra", mono=(i in (0, 3, 4)))
    rr(d, (rx + 16, vy + 516, rx + rw - 16, vy + 590), (16, 34, 38), outline=(42, 104, 102), radius=10)
    label(d, (rx + 28, vy + 528), "Native engine ready", size=16, color=TEAL, bold=True)
    label(d, (rx + 28, vy + 552), "Scene + Luau survival script", size=13, color=MUTED)
    label(d, (rx + 28, vy + 570), "will be written to scenes/ + scripts/", size=13, color=MUTED)
    btn(d, (rx + 16, H - 118, rw - 32, 42), "Send to Native 3D Engine", primary=True, size=16)
    return img


def render_bevy_editor(W=1600, H=900) -> Image.Image:
    img = vertical_gradient((W, H), (10, 14, 21), (13, 18, 28))
    d = ImageDraw.Draw(img)
    top_bar(d, W, "CodeForge 3D Scene Editor", "Native Rust / Bevy 0.20 / Rapier3D / Luau", [
        ("Save scene"), ("Lua smoke"), ("Play"), ("Export game", "primary"),
    ])
    # hierarchy
    lx, ly, lw = 24, 90, 270
    rr(d, (lx, ly, lx + lw, H - 64), PANEL, outline=BORDER, radius=14)
    label(d, (lx + 16, ly + 16), "SCENE GRAPH", size=13, color=MUTED, bold=True)
    tree = [
        (0, "main (scene)", TEAL, True),
        (1, "lighting / sun", YELLOW, False),
        (1, "lighting / player_torch", ORANGE, False),
        (1, "world / floor", MUTED, False),
        (2, "wall_north_01", MUTED, False),
        (2, "wall_east_01", MUTED, False),
        (1, "props / crate_01", BLUE, False),
        (1, "player / start", GREEN, True),
        (1, "enemies / zombie_01", RED, False),
        (2, "zombie_mesh", RED, False),
        (1, "ui / hud", PURPLE, False),
    ]
    for i, (depth, name, col, on) in enumerate(tree):
        yy = ly + 52 + i * 38
        if on:
            rr(d, (lx + 10, yy - 4, lx + lw - 10, yy + 28), PANEL_3, outline=(78, 106, 138), radius=7)
        x = lx + 22 + depth * 20
        d.ellipse((x, yy + 6, x + 11, yy + 17), fill=col)
        label(d, (x + 20, yy), name, size=15, color=TEXT if on else (196, 210, 226), bold=on)
    label(d, (lx + 16, H - 164), "SCENE FILE", size=12, color=MUTED, bold=True)
    rr(d, (lx + 14, H - 140, lx + lw - 14, H - 82), (12, 18, 28), outline=BORDER, radius=8)
    label(d, (lx + 26, H - 130), "scenes/blackwater_mill.json", size=13, mono=True)
    label(d, (lx + 26, H - 108), "format v3 - physics: rapier3d", size=12, color=MUTED, mono=True)

    # viewport
    vx, vy = lx + lw + 20, 90
    vw, vh = W - vx - 336 - 24, H - 90 - 200
    rr(d, (vx, vy, vx + vw, vy + vh), PANEL, outline=BORDER, radius=14)
    vp = (vx + 10, vy + 10, vx + vw - 10, vy + vh - 10)
    viewport_grid(d, vp, horizon_ratio=0.38)
    # scene shapes: buildings and crates placed inside the viewport
    bx = vp[0] + 150
    for ox, w, h, bottom_margin, col in [
        (0, 190, 175, 52, (56, 78, 98)), (300, 150, 140, 64, (64, 86, 96)),
        (150, 110, 86, 70, (94, 72, 54)), (520, 86, 70, 76, (86, 68, 52)),
    ]:
        x = bx + ox
        y = vp[3] - bottom_margin - h
        d.rectangle((x, y, x + w, y + h), fill=col, outline=(130, 162, 188), width=2)
        d.polygon([(x, y), (x + 24, y - 24), (x + w + 24, y - 24), (x + w, y)], fill=tuple(min(255, c + 24) for c in col), outline=(130, 162, 188))
        d.polygon([(x + w, y), (x + w + 24, y - 24), (x + w + 24, y + h - 24), (x + w, y + h)], fill=tuple(int(c * 0.66) for c in col), outline=(104, 130, 152))
    # sun + light shaft
    sun_x, sun_y = vp[2] - 200, vp[1] + 86
    d.ellipse((sun_x - 26, sun_y - 26, sun_x + 26, sun_y + 26), fill=(255, 213, 128))
    d.line([(sun_x - 20, sun_y + 34), (vp[0] + 330, vp[3] - 150)], fill=(120, 103, 70), width=2)
    # selected object gizmo on the middle crate
    gx, gy = bx + 150 + 55, vp[3] - 70 - 43
    d.rectangle((gx - 60, gy - 44, gx + 60, gy + 44), outline=ORANGE, width=3)
    d.line([(gx - 86, gy), (gx - 8, gy)], fill=RED, width=4)
    d.line([(gx, gy + 64), (gx, gy - 10)], fill=GREEN, width=4)
    d.line([(gx + 10, gy + 8), (gx + 70, gy + 56)], fill=BLUE, width=4)
    for p, c in [((gx - 86, gy), RED), ((gx, gy - 10), GREEN), ((gx + 70, gy + 56), BLUE)]:
        d.ellipse((p[0] - 6, p[1] - 6, p[0] + 6, p[1] + 6), fill=c)
    badge(d, (vp[0] + 16, vp[1] + 16), "EDITOR VIEWPORT  |  60 FPS", fill=(15, 23, 34), fg=GREEN, size=14)
    # gizmo toolbar
    for i, (t, on) in enumerate([("Move", True), ("Rotate", False), ("Scale", False)]):
        btn(d, (vp[2] - 268 + i * 86, vp[1] + 14, 80, 32), t, primary=on, size=14)

    # timeline / lua console strip
    cy = vy + vh + 14
    rr(d, (vx, cy, vx + vw, H - 64), PANEL, outline=BORDER, radius=14)
    label(d, (vx + 18, cy + 12), "LUAU CONSOLE", size=13, color=MUTED, bold=True)
    lines = [
        (TEAL, "[on_start]  loaded scripts/blackwater_mill_survival.lua"),
        (GREEN, "[on_update] wave 1 started - 6 shamblers queued"),
        (MUTED, "cf.load_scene -> 31 entities, 4 lights, 2 materials"),
    ]
    for i, (col, text) in enumerate(lines):
        label(d, (vx + 18, cy + 40 + i * 27), text, size=15, color=col, mono=True)
    # frame timeline bar on right
    tx = vx + vw - 360
    label(d, (tx, cy + 12), "FRAME 148 / 60 HZ", size=13, color=MUTED, bold=True)
    for i in range(22):
        hh = 12 + int(18 * abs(math.sin(i * 0.9 + 0.4)))
        d.rectangle((tx + i * 15, cy + 92 - hh, tx + i * 15 + 9, cy + 92), fill=TEAL if i < 15 else (44, 68, 86))

    # inspector
    rx = vx + vw + 18
    rw = W - rx - 24
    rr(d, (rx, vy, rx + rw, H - 64), PANEL, outline=BORDER, radius=14)
    label(d, (rx + 18, vy + 16), "Inspector", size=22, bold=True)
    badge(d, (rx + rw - 92, vy + 16), "box", fill=PANEL_3, fg=TEAL, size=14)
    label(d, (rx + 18, vy + 54), "prop_crate_01", size=15, color=MUTED, mono=True)
    label(d, (rx + 18, vy + 92), "TRANSFORM", size=12, color=MUTED, bold=True)
    for i, (axis, val, col) in enumerate([("X", "4.50", RED), ("Y", "0.60", GREEN), ("Z", "-2.00", BLUE)]):
        yy = vy + 114 + i * 42
        label(d, (rx + 22, yy + 4), axis, size=16, color=col, bold=True)
        rr(d, (rx + 46, yy, rx + rw - 22, yy + 32), (12, 18, 28), outline=BORDER, radius=6)
        label(d, (rx + 58, yy + 6), val, size=15, mono=True)
    label(d, (rx + 18, vy + 256), "COMPONENTS", size=12, color=MUTED, bold=True)
    for i, (k, v) in enumerate([("kind", "box"), ("material", "wood_crate"), ("texture", "textures/crate_diff.png"), ("collider", "rapier / cuboid"), ("rigid_body", "fixed"), ("cast_shadow", "true")]):
        yy = vy + 280 + i * 38
        label(d, (rx + 22, yy), k, size=15, color=MUTED)
        label(d, (rx + rw - 22, yy), v, size=14, anchor="ra", mono=True)
    rr(d, (rx + 16, vy + 524, rx + rw - 16, vy + 636), (15, 24, 36), outline=BORDER, radius=10)
    label(d, (rx + 28, vy + 536), "Graphics preset", size=14, color=MUTED)
    label(d, (rx + 28, vy + 558), "high  -  SMAA, SSAO, bloom", size=16, bold=True)
    label(d, (rx + 28, vy + 584), "shadows: 2 cascades", size=13, color=MUTED, mono=True)
    btn(d, (rx + 16, H - 118, rw - 32, 42), "Lua smoke test", accent=TEAL, text_color=BG, size=16)
    placeholder_ribbon(d, W, H, "bevy-3d-editor.png", f"{W}x{H}")
    return img


def render_play_frame(W=1600, H=900, flash=False) -> Image.Image:
    img = vertical_gradient((W, H), (8, 12, 18), (17, 22, 31))
    d = ImageDraw.Draw(img)
    # full-screen game viewport with HUD
    vp = (0, 0, W, H)
    viewport_grid(d, vp, horizon_ratio=0.47)
    # moon / sky glow
    d.ellipse((W - 360, 90, W - 260, 190), fill=(178, 196, 214))
    # game world: buildings silhouette + zombies
    for ox, oy, w, h, col in [(90, 420, 260, 260, (30, 42, 56)), (430, 480, 190, 200, (35, 46, 58)), (980, 450, 300, 230, (32, 43, 55))]:
        d.rectangle((ox, oy, ox + w, oy + h), fill=col, outline=(70, 92, 116), width=2)
        for wx in range(ox + 26, ox + w - 30, 54):
            d.rectangle((wx, oy + 40, wx + 24, oy + 80), fill=(250, 204, 90) if (wx + ox) % 3 else (80, 116, 138))
    # zombies approaching
    rnd = random.Random(41)
    for i in range(5):
        zx = 500 + i * 120 + rnd.randint(-18, 18)
        zy = 565 + rnd.randint(-18, 30)
        zs = 0.9 + (i % 2) * 0.14
        d.rectangle((zx - 18 * zs, zy - 46 * zs, zx + 18 * zs, zy + 38 * zs), fill=(58, 78, 68), outline=(108, 142, 118), width=2)
        d.ellipse((zx - 17 * zs, zy - 84 * zs, zx + 17 * zs, zy - 48 * zs), fill=(72, 96, 82), outline=(112, 148, 124), width=2)
        for ex in (-8, 8):
            d.ellipse((zx + ex * zs - 4, zy - 70 * zs, zx + ex * zs + 4, zy - 61 * zs), fill=ORANGE)
        d.line([(zx - 16 * zs, zy - 30 * zs), (zx - 40 * zs, zy - 18 * zs)], fill=(72, 96, 82), width=7)
        d.line([(zx + 16 * zs, zy - 30 * zs), (zx + 40 * zs, zy - 22 * zs)], fill=(72, 96, 82), width=7)
    # first-person weapon viewmodel
    wx, wy = W // 2 + 170, H - 40
    d.polygon([(wx, wy), (wx + 170, wy - 180), (wx + 260, wy - 136), (wx + 96, wy + 20)], fill=(42, 48, 58), outline=(120, 136, 156), width=3)
    d.polygon([(wx + 170, wy - 180), (wx + 216, wy - 262), (wx + 246, wy - 248), (wx + 260, wy - 136)], fill=(58, 66, 78), outline=(140, 156, 176), width=3)
    if flash:
        fx, fy = wx + 232, wy - 256
        d.ellipse((fx - 58, fy - 58, fx + 58, fy + 58), fill=(255, 214, 120))
        d.ellipse((fx - 32, fy - 32, fx + 32, fy + 32), fill=(255, 250, 220))
        for ang in range(0, 360, 40):
            r = 88
            d.line([(fx, fy), (fx + int(r * math.cos(math.radians(ang))), fy + int(r * math.sin(math.radians(ang))))], fill=ORANGE, width=5)
    # crosshair + hitmarker
    cx, cy = W // 2, H // 2
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        d.line([(cx + dx * 10, cy + dy * 10), (cx + dx * 24, cy + dy * 24)], fill=(240, 248, 255), width=3)
    if flash:
        for dx, dy in [(1, 1), (-1, -1), (1, -1), (-1, 1)]:
            d.line([(cx + dx * 13, cy + dy * 13), (cx + dx * 28, cy + dy * 28)], fill=RED, width=4)
    # HUD: bottom left health / armor, bottom right ammo, top left wave, top right points
    rr(d, (34, H - 142, 170, H - 42), (10, 14, 20), outline=BORDER, radius=12)
    label(d, (50, H - 132), "HEALTH", size=13, color=MUTED, bold=True)
    label(d, (50, H - 108), "100", size=36, bold=True)
    rr(d, (118, H - 104, 156, H - 64), (26, 40, 56), radius=6)
    d.rectangle((118, H - 84, 156, H - 64), fill=TEAL)
    rr(d, (W - 260, H - 156, W - 34, H - 42), (10, 14, 20), outline=BORDER, radius=12)
    label(d, (W - 244, H - 144), "M9 SIDEARM", size=13, color=MUTED, bold=True)
    label(d, (W - 244, H - 124), "12", size=46, bold=True)
    label(d, (W - 116, H - 110), "/ 48", size=24, color=MUTED)
    rr(d, (34, 96, 246, 148), (10, 14, 20), outline=BORDER, radius=12)
    d.ellipse((48, 112, 68, 132), fill=RED)
    label(d, (80, 106), "WAVE 1  -  SHAMBLERS", size=17, bold=True)
    rr(d, (W - 210, 96, W - 34, 142), (10, 14, 20), outline=BORDER, radius=12)
    label(d, (W - 122, 119), "POINTS 500", size=17, color=YELLOW, bold=True, anchor="mm")
    # top compass strip
    label(d, (W // 2, 26), "W    NW    N    NE    E", size=16, color=MUTED, mono=True, anchor="mm")
    d.polygon([(W // 2, 40), (W // 2 - 8, 54), (W // 2 + 8, 54)], fill=ORANGE)
    # title band
    rr(d, (W // 2 - 300, H - 240, W // 2 + 300, H - 180), (9, 13, 19), outline=(92, 66, 32), radius=14)
    label(d, (W // 2, H - 210), "NATIVE ENGINE PLAYTEST  -  blackwater_mill", size=20, color=ORANGE, bold=True, anchor="mm")
    # placeholder footer overlay (overrides viewport only add ribbon)
    placeholder_ribbon(d, W, H, "demo-overview.gif (frame)", f"{W}x{H}")
    return img


def add_step_overlay(img: Image.Image, step: str, caption: str) -> Image.Image:
    W, H = img.size
    frame = img.copy()
    d = ImageDraw.Draw(frame, "RGBA")
    # darken top-left region slightly for readability
    d.rounded_rectangle((22, 78, 650, 196), radius=16, fill=(8, 12, 18, 225), outline=(92, 66, 32, 255), width=2)
    d.rounded_rectangle((38, 92, 214, 124), radius=16, fill=(255, 159, 67, 255))
    d.text((50, 100), step, font=font(16, bold=True), fill=(11, 15, 22, 255))
    d.text((40, 134), caption, font=font(22, bold=True), fill=(238, 244, 252, 255))
    # progress dots
    for i in range(4):
        x = W - 132 + i * 28
        fill = ORANGE if str(i + 1) == step[:1] else (64, 82, 104)
        d.ellipse((x, 104, x + 14, 118), fill=fill + (255,))
    return frame.convert("RGB")


def main() -> None:
    MEDIA.mkdir(parents=True, exist_ok=True)
    studio = render_studio()
    maker = render_map_maker()
    editor = render_bevy_editor()
    studio.save(MEDIA / "studio-generator.png", optimize=True)
    maker.save(MEDIA / "map-maker-survival.png", optimize=True)
    editor.save(MEDIA / "bevy-3d-editor.png", optimize=True)

    steps = [
        (studio, "1 / 4", "Generate assets and lock a seed", 2200),
        (maker, "2 / 4", "Build the wave-survival map in Map Maker", 2200),
        (editor, "3 / 4", "Send to the Native 3D Engine and check the scene", 2200),
        (render_play_frame(flash=False), "4 / 4", "Playtest the native Bevy build", 1700),
        (render_play_frame(flash=True), "4 / 4", "Playtest the native Bevy build", 1100),
    ]
    gif_frames = []
    for src, step, caption, ms in steps:
        small = src.resize((960, 540), Image.Resampling.LANCZOS)
        gif_frames.append(add_step_overlay(small, step, caption))
    gif_frames[0].save(
        MEDIA / "demo-overview.gif",
        save_all=True,
        append_images=gif_frames[1:],
        duration=[ms for *_, ms in steps],
        loop=0,
        optimize=True,
        disposal=2,
    )
    for name in ("demo-overview.gif", "studio-generator.png", "map-maker-survival.png", "bevy-3d-editor.png"):
        p = MEDIA / name
        print(f"{name}: {p.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
