"""Jointed humanoid body + matching skeleton (one source of truth for both).

Limbs are lathed tubes between joint points with edge loops every few centimetres and rounded,
overlapping ends, so elbows, knees, wrists and finger knuckles deform instead of shearing a box.

Coordinates: glTF, Y up, the character faces +Z, feet on Y = 0. Side suffix "_l" is the character's left, the +X side.
Skeleton (36 bones): root, spine, neck, head; per side arm, forearm, hand, leg, shin, foot;
per hand thumb1/2, index1/2, middle1/2, ring1/2, pinky1/2 (e.g. "index1_l").
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

V3 = np.ndarray
FINGERS = ("thumb", "index", "middle", "ring", "pinky")
SIDES = (("l", 1.0), ("r", -1.0))  # character faces +Z, so its left side is +X


def _n(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    return v / (np.linalg.norm(v) + 1e-9)


# ---------------------------------------------------------------------------
# Geometry: a tube between two points
# ---------------------------------------------------------------------------

def tube_mesh(a, b, profile: Sequence[Tuple[float, float]], segments: int = 12, rings: int = 10,
              flat: Optional[Sequence[float]] = None, thin: float = 1.0, cap_a: bool = True, cap_b: bool = True):
    """Positions/normals/uvs/indices for a tube from a to b.

    profile: (t, radius) points, t in 0..1 along a->b (interpolated).
    flat/thin: the cross-section is squashed to `thin` along the `flat` direction (palms, feet, torso depth).
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    d = b - a
    L = float(np.linalg.norm(d)) + 1e-9
    d = d / L
    if flat is not None:
        f = np.asarray(flat, dtype=np.float64)
        f = f - d * float(f @ d)
        if np.linalg.norm(f) < 1e-6:
            flat = None
    if flat is None:
        ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        f = np.cross(d, ref)
        thin = 1.0
    v = _n(f)                      # squashed axis
    u = np.cross(v, d)             # full-width axis
    ts = np.array([p[0] for p in profile])
    rs = np.array([p[1] for p in profile])

    def rad(t):
        return float(np.interp(t, ts, rs))

    # Ring stations: caps (hemispherical) + body rings.
    stations: List[Tuple[float, float, float]] = []  # (axial position in metres, radius, axial normal weight)
    if cap_a:
        r0 = rad(0.0)
        for k in (4, 3, 2, 1):
            ph = k / 4 * (math.pi / 2)
            stations.append((-r0 * math.sin(ph) * 0.85, r0 * math.cos(ph), -math.sin(ph)))
    for i in range(rings + 1):
        t = i / rings
        stations.append((t * L, rad(t), 0.0))
    if cap_b:
        r1 = rad(1.0)
        for k in (1, 2, 3, 4):
            ph = k / 4 * (math.pi / 2)
            stations.append((L + r1 * math.sin(ph) * 0.85, r1 * math.cos(ph), math.sin(ph)))

    seg = segments
    pos, nor, uv = [], [], []
    for si, (ax, r, nw) in enumerate(stations):
        c = a + d * ax
        for j in range(seg + 1):
            th = j / seg * 2 * math.pi
            ct, st = math.cos(th), math.sin(th)
            p = c + r * (ct * u + st * thin * v)
            radial = _n(ct * u + (st / max(thin, 0.2)) * v)
            nn = _n(radial * math.sqrt(max(0.0, 1 - nw * nw)) + d * nw)
            pos.append(p)
            nor.append(nn)
            uv.append((j / seg, si / max(1, len(stations) - 1)))
    idx = []
    row = seg + 1
    for si in range(len(stations) - 1):
        for j in range(seg):
            a0 = si * row + j
            b0 = a0 + row
            idx += [a0, b0, a0 + 1, a0 + 1, b0, b0 + 1]
    return (np.array(pos, np.float32), np.array(nor, np.float32), np.array(uv, np.float32), np.array(idx, np.uint32))


def add_tube(mb, name: str, a, b, profile, mat: int, segments: int = 12, rings: int = 10,
             flat=None, thin: float = 1.0, cap_a: bool = True, cap_b: bool = True) -> None:
    p, n, uv, ind = tube_mesh(a, b, profile, segments, rings, flat, thin, cap_a, cap_b)
    mb.add_raw(name, p, n, uv, ind, mat)


# ---------------------------------------------------------------------------
# Joint plan
# ---------------------------------------------------------------------------

def humanoid_joints(height: float = 1.78, style: str = "soldier", build: float = 1.0) -> Dict[str, np.ndarray]:
    """Anatomical joint positions (feet at Y = 0, facing +Z)."""
    H = height
    zombie = style == "zombie"
    J: Dict[str, np.ndarray] = {}
    lean = 0.05 * H if zombie else 0.0
    J["pelvis"] = np.array([0.0, 0.53 * H, 0.0])
    J["spine0"] = np.array([0.0, 0.62 * H, 0.006 * H])
    J["neck0"] = np.array([0.0, 0.815 * H, lean])
    J["head0"] = np.array([0.0, 0.868 * H, lean + (0.035 * H if zombie else 0.004 * H)])
    J["head1"] = np.array([0.0, 0.99 * H, lean + (0.05 * H if zombie else 0.008 * H)])
    for side, s in SIDES:
        sh = np.array([s * 0.122 * H * build, 0.80 * H, lean * 0.9])
        if zombie:
            up_dir = _n([s * 0.22, -0.18, 1.0])
            fo_dir = _n([s * 0.06, -0.05, 1.0])
            palm_n = np.array([0.0, -1.0, 0.0])       # palms face down
            thumb_side = np.array([-s, 0.0, 0.0])      # thumbs toward the body centre
        else:
            ang = math.radians(38)
            up_dir = _n([s * math.sin(ang), -math.cos(ang), 0.04])
            fo_dir = _n(up_dir + np.array([0.0, 0.0, 0.2]))
            palm_n = np.array([-s, 0.0, 0.0])          # palms face the thighs
            thumb_side = np.array([0.0, 0.0, 1.0])     # thumbs forward
        J[f"shoulder_{side}"] = sh
        J[f"elbow_{side}"] = sh + up_dir * 0.168 * H
        J[f"wrist_{side}"] = J[f"elbow_{side}"] + fo_dir * 0.146 * H
        J[f"handdir_{side}"] = fo_dir
        J[f"palm_{side}"] = palm_n
        J[f"thumbside_{side}"] = thumb_side
        stag = (0.035 * H * s) if zombie else 0.0  # zombie: left foot forward
        bend = 0.02 * H if zombie else 0.008 * H
        J[f"hip_{side}"] = np.array([s * 0.056 * H * build, 0.50 * H, stag * 0.3])
        J[f"knee_{side}"] = np.array([s * 0.06 * H * build, 0.275 * H, stag + bend])
        J[f"ankle_{side}"] = np.array([s * 0.062 * H * build, 0.05 * H, stag - 0.004 * H])
        J[f"toe_{side}"] = np.array([s * 0.066 * H * build, 0.014 * H, stag + 0.085 * H])
    return J


def _hand_frame(J, side):
    d = _n(J[f"handdir_{side}"])
    pn = np.asarray(J[f"palm_{side}"], dtype=np.float64)
    pn = _n(pn - d * float(pn @ d))
    w = np.asarray(J[f"thumbside_{side}"], dtype=np.float64)
    w = w - d * float(w @ d) - pn * float(w @ pn)
    w = _n(w) if np.linalg.norm(w) > 1e-6 else _n(np.cross(d, pn))
    return d, pn, w


def finger_points(J: Dict[str, np.ndarray], side: str, H: float) -> Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """base, middle and tip point of each finger."""
    d, pn, w = _hand_frame(J, side)
    wr = J[f"wrist_{side}"]
    palm_len = 0.056 * H
    knuckle_line = wr + d * palm_len
    out = {}
    spread = {"index": 0.016, "middle": 0.0055, "ring": -0.0055, "pinky": -0.0155}
    length = {"index": 0.046, "middle": 0.051, "ring": 0.047, "pinky": 0.037}
    for f in ("index", "middle", "ring", "pinky"):
        base = knuckle_line + w * spread[f] * H - d * (0.004 * H if f == "pinky" else 0.0)
        fd = _n(d + w * spread[f] * 0.6 + pn * 0.12)    # fingers curl slightly toward the palm at rest
        mid = base + fd * length[f] * H * 0.55
        tip = mid + _n(fd + pn * 0.12) * length[f] * H * 0.45
        out[f] = (base, mid, tip)
    tb = wr + d * 0.016 * H + w * 0.02 * H + pn * 0.006 * H
    td = _n(d * 0.75 + w * 0.6 + pn * 0.25)
    tm = tb + td * 0.03 * H
    tt = tm + _n(td + d * 0.3) * 0.026 * H
    out["thumb"] = (tb, tm, tt)
    return out


def skeleton_from_joints(J: Dict[str, np.ndarray], H: float) -> List[Dict]:
    def p(v):
        return [round(float(x), 4) for x in v]

    bones = [
        {"name": "root", "parent": None, "head": p(J["pelvis"]), "tail": p(J["spine0"])},
        {"name": "spine", "parent": "root", "head": p(J["spine0"]), "tail": p(J["neck0"])},
        {"name": "neck", "parent": "spine", "head": p(J["neck0"]), "tail": p(J["head0"])},
        {"name": "head", "parent": "neck", "head": p(J["head0"]), "tail": p(J["head1"])},
    ]
    for side, _ in SIDES:
        hand_tip = J[f"wrist_{side}"] + _n(J[f"handdir_{side}"]) * 0.056 * H
        bones += [
            {"name": f"arm_{side}", "parent": "spine", "head": p(J[f"shoulder_{side}"]), "tail": p(J[f"elbow_{side}"])},
            {"name": f"forearm_{side}", "parent": f"arm_{side}", "head": p(J[f"elbow_{side}"]), "tail": p(J[f"wrist_{side}"])},
            {"name": f"hand_{side}", "parent": f"forearm_{side}", "head": p(J[f"wrist_{side}"]), "tail": p(hand_tip)},
        ]
        for f, (b0, b1, b2) in finger_points(J, side, H).items():
            bones += [
                {"name": f"{f}1_{side}", "parent": f"hand_{side}", "head": p(b0), "tail": p(b1)},
                {"name": f"{f}2_{side}", "parent": f"{f}1_{side}", "head": p(b1), "tail": p(b2)},
            ]
        bones += [
            {"name": f"leg_{side}", "parent": "root", "head": p(J[f"hip_{side}"]), "tail": p(J[f"knee_{side}"])},
            {"name": f"shin_{side}", "parent": f"leg_{side}", "head": p(J[f"knee_{side}"]), "tail": p(J[f"ankle_{side}"])},
            {"name": f"foot_{side}", "parent": f"shin_{side}", "head": p(J[f"ankle_{side}"]), "tail": p(J[f"toe_{side}"])},
        ]
    return bones


# ---------------------------------------------------------------------------
# Body
# ---------------------------------------------------------------------------

def build_humanoid_body(mb, J: Dict[str, np.ndarray], H: float, mats: Dict[str, int], build: float = 1.0,
                        hands: str = "skin") -> None:
    """Add the jointed body. mats keys: torso, pants, skin, boots, hands (optional)."""
    m_torso, m_pants, m_skin, m_boot = mats["torso"], mats["pants"], mats["skin"], mats["boots"]
    m_hand = mats.get(hands, m_skin)
    b = build

    # Torso: crotch -> neck base, deep-flattened, with hips, waist, chest and shoulder shape.
    crotch = np.array([0.0, 0.455 * H, J["spine0"][2]])
    add_tube(mb, "torso", crotch, J["neck0"] + np.array([0, 0.01 * H, 0]),
             [(0.0, 0.07 * H * b), (0.12, 0.098 * H * b), (0.38, 0.086 * H * b), (0.68, 0.108 * H * b),
              (0.88, 0.112 * H * b), (1.0, 0.055 * H)],
             mat=m_torso, segments=16, rings=14, flat=[0, 0, 1], thin=0.6)
    add_tube(mb, "neck", J["neck0"] - np.array([0, 0.012 * H, 0]), J["head0"] + np.array([0, 0.012 * H, 0]),
             [(0, 0.034 * H), (1, 0.03 * H)], mat=m_skin, segments=12, rings=4)
    hc = (J["head0"] + J["head1"]) * 0.5 + np.array([0, -0.006 * H, 0.008 * H])
    mb.add_sphere(0.066 * H, m_skin, rings=12, sectors=16, pos=tuple(hc), scale=(0.88, 1.08, 1.0), name="head")

    for side, s in SIDES:
        sh, el, wr = J[f"shoulder_{side}"], J[f"elbow_{side}"], J[f"wrist_{side}"]
        mb.add_sphere(0.043 * H * b, m_torso, rings=8, sectors=12, pos=tuple(sh + np.array([s * -0.006 * H, 0, 0])),
                      name=f"deltoid_{side}")
        add_tube(mb, f"upperarm_{side}", sh, el, [(0, 0.037 * H * b), (0.35, 0.034 * H * b), (1, 0.027 * H * b)],
                 mat=m_torso, rings=9)
        add_tube(mb, f"forearm_{side}", el, wr, [(0, 0.028 * H * b), (0.3, 0.029 * H * b), (1, 0.019 * H * b)],
                 mat=m_skin if m_torso != m_skin and hands == "skin" else m_hand, rings=9)
        d, pn, w = _hand_frame(J, side)
        add_tube(mb, f"palm_{side}", wr, wr + d * 0.058 * H, [(0, 0.021 * H), (0.6, 0.026 * H), (1, 0.024 * H)],
                 mat=m_hand, segments=10, rings=4, flat=pn, thin=0.42)
        for f, (b0, b1, b2) in finger_points(J, side, H).items():
            r = 0.0068 * H if f == "thumb" else (0.006 * H if f != "pinky" else 0.0052 * H)
            add_tube(mb, f"{f}1_{side}", b0, b1, [(0, r), (1, r * 0.92)], mat=m_hand, segments=6, rings=3)
            add_tube(mb, f"{f}2_{side}", b1, b2, [(0, r * 0.92), (1, r * 0.78)], mat=m_hand, segments=6, rings=3)

        hp, kn, an, to = J[f"hip_{side}"], J[f"knee_{side}"], J[f"ankle_{side}"], J[f"toe_{side}"]
        add_tube(mb, f"thigh_{side}", hp + np.array([0, 0.02 * H, 0]), kn,
                 [(0, 0.056 * H * b), (0.4, 0.05 * H * b), (1, 0.034 * H * b)], mat=m_pants, rings=11)
        add_tube(mb, f"shin_{side}", kn, an + np.array([0, 0.012 * H, 0]),
                 [(0, 0.035 * H * b), (0.28, 0.037 * H * b), (1, 0.024 * H * b)], mat=m_pants, rings=11)
        heel = np.array([an[0], 0.022 * H, an[2] - 0.03 * H])
        add_tube(mb, f"foot_{side}", heel, np.array([to[0], 0.02 * H, to[2] + 0.01 * H]),
                 [(0, 0.024 * H), (0.5, 0.03 * H), (1, 0.022 * H)], mat=m_boot, segments=12, rings=6,
                 flat=[0, 1, 0], thin=0.62)
        add_tube(mb, f"ankle_{side}", an + np.array([0, 0.03 * H, 0]), np.array([an[0], 0.026 * H, an[2]]),
                 [(0, 0.027 * H), (1, 0.03 * H)], mat=m_boot, segments=12, rings=3)


def ground_body(mb) -> None:
    """Put the lowest vertex on Y = 0 (caps can dip a few millimetres)."""
    lo = min(float(p.positions[:, 1].min()) for p in mb.parts)
    if abs(lo) > 1e-4:
        for p in mb.parts:
            p.positions = (p.positions - np.array([0, lo, 0], np.float32)).astype(np.float32)
