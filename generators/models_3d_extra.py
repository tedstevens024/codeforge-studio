"""More procedural 3D builders: vehicles, buildings and four-legged creatures.

Conventions match the rest of the studio: Y up, ground at Y=0, the front of a vehicle or animal faces -Z.
Wheels are separate mesh pieces so the vehicle rig can spin and steer them rigidly.
"""
from __future__ import annotations

import re

import numpy as np

from .humanoid_body import add_tube
from .mesh_builder import MeshBuilder
from .prompt_parser import AssetSpec


def _has(spec: AssetSpec, *words: str) -> bool:
    text = (spec.prompt or "").lower()
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------

def _wheel(mb: MeshBuilder, name: str, x: float, y: float, z: float, r: float, w: float, m_tire: int, m_rim: int) -> None:
    # Tire, hub and rim are one welded group per wheel position (all small, all at the same centre).
    mb.add_cylinder(r, r, w, m_tire, segments=20, pos=(x, y, z), rot=(0, 0, 90), name=name)
    side = 1.0 if x > 0 else -1.0
    mb.add_cylinder(r * 0.58, r * 0.58, w * 0.18, m_rim, segments=14, pos=(x + side * w * 0.5, y, z), rot=(0, 0, 90), name=name + "_rim")
    mb.add_cylinder(r * 0.16, r * 0.16, w * 0.12, m_rim, segments=8, pos=(x + side * (w * 0.5 + w * 0.12), y, z), rot=(0, 0, 90), name=name + "_hub")


def build_vehicle(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    kind = "car"
    if _has(spec, "tank"):
        kind = "tank"
    elif _has(spec, "truck", "pickup", "van", "lorry"):
        kind = "truck"
    elif _has(spec, "jeep", "suv", "offroad", "military", "humvee"):
        kind = "jeep"

    m_body = mb.add_material("paint", spec.primary_color, metallic=0.45 if kind == "car" else 0.25, roughness=0.42 if kind == "car" else 0.65)
    m_trim = mb.add_material("trim", spec.secondary_color, metallic=0.3, roughness=0.6)
    m_glass = mb.add_material("glass", (40, 58, 72), metallic=0.1, roughness=0.08)
    m_tire = mb.add_material("tire", (24, 24, 26), metallic=0.0, roughness=0.92)
    m_rim = mb.add_material("rim", spec.accent_color, metallic=0.85, roughness=0.3)
    m_light = mb.add_material("headlight", (255, 240, 200), metallic=0.1, roughness=0.2, emissive_rgb=(255, 236, 190), emissive_strength=1.4)
    m_tail = mb.add_material("taillight", (200, 20, 20), metallic=0.1, roughness=0.3, emissive_rgb=(220, 30, 20), emissive_strength=1.1)

    if kind == "tank":
        L, W = 6.2, 3.2
        # Hull with sloped glacis, tracks as long rounded boxes, turret and gun.
        mb.add_box((W * 0.72, 0.75, L * 0.86), m_body, pos=(0, 0.95, 0), name="hull")
        mb.add_box((W * 0.72, 0.5, 0.9), m_body, pos=(0, 1.05, -L * 0.45), rot=(-28, 0, 0), name="glacis")
        for sx in (-1, 1):
            mb.add_box((0.62, 0.9, L * 0.95), m_tire, pos=(sx * W * 0.4, 0.5, 0), name="track")
            mb.add_box((0.66, 0.08, L * 0.92), m_trim, pos=(sx * W * 0.4, 1.0, 0), name="fender")
            for i in range(6):
                z = -L * 0.38 + i * (L * 0.76 / 5)
                mb.add_cylinder(0.34, 0.34, 0.2, m_rim, segments=14, pos=(sx * (W * 0.4 + 0.32), 0.45, z), rot=(0, 0, 90), name="roadwheel")
        mb.add_cylinder(1.05, 1.2, 0.62, m_body, segments=18, pos=(0, 1.62, 0.3), name="turret")
        mb.add_cylinder(0.12, 0.14, 3.4, m_trim, segments=12, pos=(0, 1.66, 0.3 - 2.6), rot=(90, 0, 0), name="gun")
        mb.add_cylinder(0.2, 0.2, 0.35, m_trim, segments=12, pos=(0, 1.66, 0.3 - 4.2), rot=(90, 0, 0), name="muzzle_brake")
        mb.add_cylinder(0.32, 0.32, 0.22, m_trim, segments=12, pos=(0.35, 2.03, 0.55), name="hatch")
        return

    if kind == "truck":
        L, W, H, r = 5.4, 2.1, 1.0, 0.46
    elif kind == "jeep":
        L, W, H, r = 3.7, 1.75, 0.82, 0.4
    else:
        L, W, H, r = 4.3, 1.8, 0.62, 0.34
    wy = r
    base = r * 0.9
    # Lower body (chassis) and the bonnet/boot.
    mb.add_box((W, H, L * 0.98), m_body, pos=(0, base + H * 0.5, 0), name="body")
    mb.add_box((W * 1.02, 0.12, L * 1.0), m_trim, pos=(0, base + 0.06, 0), name="sill")
    # Bumpers
    for sz in (-1, 1):
        mb.add_box((W * 1.04, 0.22, 0.16), m_trim, pos=(0, base + 0.18, sz * L * 0.5), name="bumper")
    # Cabin
    if kind == "truck":
        cab_len = L * 0.36
        cz = -L * 0.5 + 1.15 + cab_len * 0.5
        mb.add_box((W * 0.96, 1.0, cab_len), m_body, pos=(0, base + H + 0.5, cz), name="cab")
        mb.add_box((W * 0.9, 0.62, 0.05), m_glass, pos=(0, base + H + 0.62, cz - cab_len * 0.5 - 0.01), name="windscreen")
        for sx in (-1, 1):
            mb.add_box((0.05, 0.5, cab_len * 0.6), m_glass, pos=(sx * W * 0.485, base + H + 0.62, cz), name="side_window")
        # Cargo bed walls
        bz0, bz1 = cz + cab_len * 0.5 + 0.08, L * 0.49
        bl = bz1 - bz0
        for sx in (-1, 1):
            mb.add_box((0.08, 0.5, bl), m_trim, pos=(sx * W * 0.48, base + H + 0.25, bz0 + bl * 0.5), name="bed_side")
        mb.add_box((W * 0.96, 0.5, 0.08), m_trim, pos=(0, base + H + 0.25, bz1), name="tailgate")
    elif kind == "jeep":
        cz = 0.25
        # Open top: low windscreen frame, roll bar, seats, spare tyre.
        mb.add_box((W * 0.94, 0.55, 0.06), m_trim, pos=(0, base + H + 0.3, -0.35), rot=(-12, 0, 0), name="windscreen_frame")
        mb.add_box((W * 0.86, 0.42, 0.03), m_glass, pos=(0, base + H + 0.32, -0.36), rot=(-12, 0, 0), name="windscreen")
        mb.add_box((W * 0.9, 0.08, 0.08), m_trim, pos=(0, base + H + 0.85, 0.75), name="rollbar_top")
        for sx in (-1, 1):
            mb.add_box((0.08, 0.85, 0.08), m_trim, pos=(sx * W * 0.45, base + H + 0.42, 0.75), name="rollbar_post")
            mb.add_box((0.55, 0.12, 0.5), m_trim, pos=(sx * 0.42, base + H + 0.06, 0.25), name="seat")
            mb.add_box((0.55, 0.5, 0.1), m_trim, pos=(sx * 0.42, base + H + 0.3, 0.5), name="seat_back")
        mb.add_cylinder(r * 0.95, r * 0.95, 0.28, m_tire, segments=18, pos=(0, base + H * 0.6, L * 0.5 + 0.16), rot=(90, 0, 0), name="spare_tire")
        # Grille slots
        for i in range(7):
            mb.add_box((0.05, H * 0.5, 0.03), m_trim, pos=(-0.45 + i * 0.15, base + H * 0.6, -L * 0.49 - 0.015), name="grille")
        if _has(spec, "military", "army", "ww2", "wwii"):
            mb.add_box((0.5, 0.02, 0.5), (mb.add_material("star", (235, 235, 230), roughness=0.8)), pos=(0, base + H + 0.011, -L * 0.3), name="hood_star")
    else:
        cz = 0.15
        cab_len = L * 0.48
        mb.add_box((W * 0.86, 0.5, cab_len * 0.72), m_body, pos=(0, base + H + 0.25, cz), name="cabin_roof")
        mb.add_box((W * 0.8, 0.44, 0.06), m_glass, pos=(0, base + H + 0.22, cz - cab_len * 0.38), rot=(-35, 0, 0), name="windscreen")
        mb.add_box((W * 0.8, 0.4, 0.06), m_glass, pos=(0, base + H + 0.22, cz + cab_len * 0.38), rot=(35, 0, 0), name="rear_window")
        for sx in (-1, 1):
            mb.add_box((0.04, 0.32, cab_len * 0.6), m_glass, pos=(sx * W * 0.432, base + H + 0.25, cz), name="side_window")
    # Lights
    for sx in (-1, 1):
        mb.add_box((0.26, 0.14, 0.05), m_light, pos=(sx * W * 0.34, base + H * 0.72, -L * 0.495), name="headlight")
        mb.add_box((0.22, 0.12, 0.05), m_tail, pos=(sx * W * 0.38, base + H * 0.72, L * 0.495), name="taillight")
    # Wheels (separate pieces, front at -Z)
    wx = W * 0.5 + 0.02
    wz = L * 0.33
    tw = 0.3 if kind != "car" else 0.24
    for nm, sx, sz in (("wheel_fl", 1, -1), ("wheel_fr", -1, -1), ("wheel_bl", 1, 1), ("wheel_br", -1, 1)):
        _wheel(mb, nm, sx * wx, wy, sz * wz, r, tw, m_tire, m_rim)
        # Wheel arch
        mb.add_box((tw + 0.08, 0.08, r * 2.4), m_trim, pos=(sx * wx, base + H * 0.96, sz * wz), name="arch")


def _gable_prism(mb: MeshBuilder, W: float, half: float, rise: float, y0: float, mat: int) -> None:
    """Triangular prism (flat-shaded) running along X: base 2*half deep at y0, ridge at y0 + rise."""
    hx = W * 0.5
    tri = [(-half, 0.0), (half, 0.0), (0.0, rise)]  # (z, y)
    P, N, UV, I = [], [], [], []

    def quad(a, b, c, d, n):
        k = len(P)
        P.extend([a, b, c, d]); N.extend([n] * 4); UV.extend([(0, 0), (1, 0), (1, 1), (0, 1)])
        I.extend([k, k + 1, k + 2, k, k + 2, k + 3])

    for sx in (-1, 1):  # end triangles
        k = len(P)
        pts = [(sx * hx, y0 + y, z) for z, y in tri]
        if sx < 0:
            pts = pts[::-1]
        P.extend(pts); N.extend([(float(sx), 0.0, 0.0)] * 3); UV.extend([(0, 0), (1, 0), (0.5, 1)])
        I.extend([k, k + 1, k + 2])
    for (za, ya), (zb, yb) in ((tri[1], tri[2]), (tri[2], tri[0])):  # sloped sides
        n = np.array([0.0, zb - za, -(yb - ya)])
        n = n / (np.linalg.norm(n) + 1e-9)
        if (n[2] * (za + zb)) < 0:
            n = -n
        quad((-hx, y0 + ya, za), (hx, y0 + ya, za), (hx, y0 + yb, zb), (-hx, y0 + yb, zb), tuple(n))
    I = np.array(I, dtype=np.uint32)
    P = np.array(P, dtype=np.float32)
    # Make every triangle wind counter-clockwise when seen along its normal.
    Nn = np.array(N, dtype=np.float32)
    t = I.reshape(-1, 3)
    fn = np.cross(P[t[:, 1]] - P[t[:, 0]], P[t[:, 2]] - P[t[:, 0]])
    flip = (fn * Nn[t[:, 0]]).sum(axis=1) < 0
    t[flip] = t[flip][:, [0, 2, 1]]
    mb.add_raw("gable", P, Nn, np.array(UV, dtype=np.float32), t.reshape(-1), mat)


# ---------------------------------------------------------------------------
# Buildings
# ---------------------------------------------------------------------------

def build_building(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    bunker = _has(spec, "bunker", "pillbox")
    tower = _has(spec, "watchtower", "tower")
    m_wall = mb.add_material("wall", spec.primary_color, metallic=0.02, roughness=0.9)
    m_trim = mb.add_material("trim", spec.secondary_color, metallic=0.05, roughness=0.8)
    m_roof = mb.add_material("roof", tuple(int(c * 0.6) for c in spec.secondary_color), metallic=0.1, roughness=0.75)
    m_glass = mb.add_material("window", (60, 80, 96), metallic=0.1, roughness=0.12)
    m_dark = mb.add_material("opening", (14, 14, 16), metallic=0.0, roughness=1.0)

    if bunker:
        W, D, H = 5.0, 4.0, 2.1
        mb.add_box((W, H, D), m_wall, pos=(0, H * 0.5, 0), name="bunker_walls")
        mb.add_box((W + 0.5, 0.45, D + 0.5), m_wall, pos=(0, H + 0.22, 0), name="roof_slab")
        mb.add_box((W * 0.6, 0.22, 0.12), m_dark, pos=(0, H * 0.72, -D * 0.5 - 0.05), name="firing_slit")
        mb.add_box((0.9, 1.6, 0.12), m_dark, pos=(W * 0.3, 0.8, D * 0.5 + 0.05), name="door")
        for i in range(9):  # sandbags along the front
            mb.add_sphere(0.28, m_trim, rings=6, sectors=10, pos=(-W * 0.5 + 0.3 + i * 0.55, 0.2, -D * 0.5 - 0.45), scale=(1.0, 0.55, 0.7))
        return
    if tower:
        H = 6.0
        for sx in (-1, 1):
            for sz in (-1, 1):
                mb.add_box((0.18, H, 0.18), m_trim, pos=(sx * 1.1, H * 0.5, sz * 1.1), rot=(sz * 3, 0, -sx * 3), name="leg")
        for y in (1.6, 3.2):
            for sz in (-1, 1):
                mb.add_box((2.4, 0.1, 0.1), m_trim, pos=(0, y, sz * 1.1), name="brace")
                mb.add_box((0.1, 0.1, 2.4), m_trim, pos=(sz * 1.1, y, 0), name="brace")
        mb.add_box((2.9, 0.15, 2.9), m_wall, pos=(0, H, 0), name="platform")
        for sz in (-1, 1):
            mb.add_box((2.9, 1.0, 0.08), m_wall, pos=(0, H + 0.55, sz * 1.42), name="rail")
            mb.add_box((0.08, 1.0, 2.9), m_wall, pos=(sz * 1.42, H + 0.55, 0), name="rail")
        mb.add_box((3.3, 0.12, 3.3), m_roof, pos=(0, H + 2.2, 0), name="roof")
        for sx in (-1, 1):
            for sz in (-1, 1):
                mb.add_box((0.1, 2.1, 0.1), m_trim, pos=(sx * 1.4, H + 1.1, sz * 1.4), name="roof_post")
        return

    # House / cabin / shed: walls, gable roof, door, windows, chimney.
    W, D, H = 6.0, 5.0, 2.8
    mb.add_box((W, H, D), m_wall, pos=(0, H * 0.5, 0), name="walls")
    mb.add_box((W + 0.2, 0.2, D + 0.2), m_trim, pos=(0, 0.1, 0), name="foundation")
    pitch = 32.0
    half = D * 0.5 + 0.35
    slope_len = half / np.cos(np.radians(pitch))
    rise = half * np.tan(np.radians(pitch))
    for sz in (-1, 1):
        mb.add_box((W + 0.6, 0.12, slope_len), m_roof, pos=(0, H + rise * 0.5, sz * half * 0.5), rot=(sz * pitch, 0, 0), name="roof_side")
    # Solid gable: a triangular prism along X filling the space under the roof.
    _gable_prism(mb, W, D * 0.5, rise, H, m_wall)
    mb.add_box((1.0, 2.0, 0.1), m_trim, pos=(0, 1.0, -D * 0.5 - 0.04), name="door")
    mb.add_sphere(0.05, m_roof, rings=4, sectors=6, pos=(0.35, 1.0, -D * 0.5 - 0.1))
    for x in (-W * 0.3, W * 0.3):
        mb.add_box((1.0, 0.9, 0.06), m_glass, pos=(x, 1.55, -D * 0.5 - 0.03), name="window")
        mb.add_box((1.12, 0.1, 0.12), m_trim, pos=(x, 1.04, -D * 0.5 - 0.05), name="sill")
    for z in (-D * 0.2, D * 0.2):
        mb.add_box((0.06, 0.9, 1.0), m_glass, pos=(W * 0.5 + 0.03, 1.55, z), name="window")
    mb.add_box((0.6, 1.6, 0.6), m_trim, pos=(W * 0.3, H + rise * 0.6, D * 0.18), name="chimney")


# ---------------------------------------------------------------------------
# Four-legged creatures (front faces -Z; proportions fit the quadruped rig)
# ---------------------------------------------------------------------------

def build_quadruped(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    hell = _has(spec, "hellhound", "hell", "demon", "fire")
    m_fur = mb.add_material("fur", spec.primary_color, metallic=0.0, roughness=0.9)
    m_dark = mb.add_material("fur_dark", spec.secondary_color, metallic=0.0, roughness=0.9)
    m_nose = mb.add_material("nose", (20, 18, 18), metallic=0.0, roughness=0.5)
    eye_rgb = (255, 120, 20) if hell else (240, 210, 90)
    m_eye = mb.add_material("eye", eye_rgb, metallic=0.0, roughness=0.3, emissive_rgb=eye_rgb, emissive_strength=1.6 if hell else 0.4)
    H = 0.85
    sh_y, hip_y = 0.6 * H, 0.58 * H
    zf, zb = -0.32, 0.36
    # Torso: deep chest tapering to the waist, then the haunch.
    add_tube(mb, "torso", (0, hip_y + 0.04, zb + 0.06), (0, sh_y + 0.04, zf - 0.08),
             [(0, 0.11), (0.35, 0.12), (0.62, 0.135), (0.85, 0.15), (1, 0.12)], m_fur, segments=14, rings=12, flat=(1, 0, 0), thin=0.8)
    add_tube(mb, "belly", (0, hip_y - 0.03, zb - 0.05), (0, sh_y - 0.06, zf), [(0, 0.06), (0.5, 0.08), (1, 0.09)], m_dark, segments=10, rings=6)
    # Neck and head (muzzle forward)
    neck_a = np.array([0, sh_y + 0.08, zf - 0.12])
    head_c = np.array([0, 0.8 * H, zf - 0.3])
    add_tube(mb, "neck", neck_a, head_c, [(0, 0.09), (1, 0.075)], m_fur, segments=12, rings=5)
    add_tube(mb, "head", head_c + (0, 0, 0.06), head_c + (0, -0.03, -0.12), [(0, 0.085), (0.5, 0.08), (1, 0.06)], m_fur, segments=12, rings=6)
    muzzle_end = head_c + (0, -0.05, -0.27)
    add_tube(mb, "muzzle", head_c + (0, -0.03, -0.1), muzzle_end, [(0, 0.055), (1, 0.035)], m_fur, segments=10, rings=5)
    mb.add_sphere(0.022, m_nose, rings=5, sectors=8, pos=tuple(muzzle_end + (0, 0.012, -0.005)))
    for sx in (-1, 1):
        mb.add_sphere(0.016, m_eye, rings=5, sectors=8, pos=tuple(head_c + (sx * 0.045, 0.03, -0.1)))
        # Ears
        add_tube(mb, "ear", head_c + (sx * 0.05, 0.06, 0.02), head_c + (sx * 0.07, 0.15, 0.04), [(0, 0.028), (1, 0.004)], m_dark, segments=6, rings=3)
    # Legs: thigh, shin, paw, with a backward hock on the hind legs.
    for sx in (-1, 1):
        x = sx * 0.1
        for front in (True, False):
            z = zf if front else zb
            top = np.array([x, (sh_y if front else hip_y) - 0.02, z])
            if front:
                knee = np.array([x, 0.3 * H, z + 0.02])
                ankle = np.array([x, 0.07, z - 0.01])
            else:
                knee = np.array([x, 0.36 * H, z - 0.08])
                ankle = np.array([x, 0.1, z + 0.06])
            add_tube(mb, "thigh", top, knee, [(0, 0.06 if front else 0.075), (1, 0.038)], m_fur, segments=10, rings=5)
            add_tube(mb, "shin", knee, ankle, [(0, 0.036), (1, 0.026)], m_fur, segments=8, rings=5)
            add_tube(mb, "paw", ankle, np.array([x, 0.02, ankle[2] - 0.07]), [(0, 0.03), (1, 0.034)], m_dark, segments=8, rings=3)
    # Tail
    add_tube(mb, "tail", (0, hip_y + 0.05, zb + 0.1), (0, hip_y + 0.12, zb + 0.42), [(0, 0.04), (0.6, 0.035), (1, 0.008)], m_dark, segments=8, rings=6)
    if hell:
        m_fire = mb.add_material("embers", (255, 90, 10), metallic=0.0, roughness=0.6, emissive_rgb=(255, 80, 10), emissive_strength=1.5)
        for i in range(5):
            z = zf + 0.1 + i * 0.13
            add_tube(mb, "spine_spike", (0, sh_y + 0.13, z), (0, sh_y + 0.23, z + 0.05), [(0, 0.022), (1, 0.002)], m_fire, segments=6, rings=2)
