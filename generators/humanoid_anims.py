"""Hand-authored humanoid clip library (3D and front-view 2D).

Built the way an animator keys a game character: contact and passing poses, anticipation, overlap
(children lag their parents) and settle. The clips scale to the character from its rig.

3D conventions (glTF, the character faces +Z):
  limb rx < 0 swings the limb forward, shin rx > 0 bends the knee, spine/root rx > 0 leans forward,
  head rx > 0 looks down. Positions are metres.
2D conventions (front view, image y down): rot is [0, 0, deg], pos is in normalised image units.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

Key = Dict[str, Any]
Chan = Sequence[Tuple[float, Sequence[float]]]  # (phase 0..1, [rx, ry, rz, dx, dy, dz])

HUMANOID_BONES = {"root", "spine", "head", "arm_l", "arm_r", "leg_l", "leg_r"}


def is_humanoid_rig(names) -> bool:
    return HUMANOID_BONES.issubset(set(names))


class _Words:
    """Word-start matching, so "soldier" never matches "die" and "shooting" still matches "shoot"."""

    def __init__(self, text: str):
        self.t = text.lower()

    def __contains__(self, word: str) -> bool:
        if word in ("die", "run", "hop", "pain", "fire"):
            return re.search(r"\b" + word + r"(?:s|d|ning|ing)?\b", self.t) is not None
        return re.search(r"\b" + re.escape(word), self.t) is not None


def match_humanoid_clip(text: str) -> Optional[str]:
    t = _Words(text)
    zombie = any(k in t for k in ("zombie", "shamble", "undead", "ghoul", "feral"))
    if any(k in t for k in ("claw", "lunge", "bite")) and zombie:
        return None  # the existing feral double-claw attack is kept
    if any(k in t for k in ("death", "die", "dies", "collapse", "killed")):
        return "death"
    if any(k in t for k in ("hit react", "hit_react", "flinch", "stagger", "get hit", "gets hit", "pain")):
        return "hit_react"
    if "reload" in t:
        return "reload"
    if any(k in t for k in ("shoot", "shooting", "fire", "firing", "recoil")):
        return "shoot"
    if any(k in t for k in ("jump", "leap", "hop")):
        return "jump"
    if any(k in t for k in ("slash", "swipe", "punch", "swing", "melee", "attack", "strike")):
        return "melee"
    if any(k in t for k in ("sprint", "run", "charge")):
        return "zombie_sprint" if zombie else "run"
    if any(k in t for k in ("walk", "shamble", "march", "stroll", "move")):
        return "zombie_walk" if zombie else "walk"
    if any(k in t for k in ("idle", "breath", "stand", "wait")):
        return "zombie_idle" if zombie else "idle"
    return None


def _lerp(a, b, f):
    return [x + (y - x) * f for x, y in zip(a, b)]


def _cyclic(chan: Chan, shift: float = 0.0) -> List[Tuple[float, List[float]]]:
    """Phase-shift a looping channel and close it at 0 and 1."""
    pts = sorted((((p + shift) % 1.0), list(v) + [0.0] * (6 - len(v))) for p, v in chan)
    first_p, first_v = pts[0]
    last_p, last_v = pts[-1]
    gap = (1.0 - last_p) + first_p
    edge = _lerp(last_v, first_v, (1.0 - last_p) / gap) if gap > 1e-6 else first_v
    out = [(p, v) for p, v in pts if 1e-6 < p < 1.0 - 1e-6]
    return [(0.0, edge)] + out + [(1.0, edge)]


def _once(chan: Chan) -> List[Tuple[float, List[float]]]:
    return sorted((p, list(v) + [0.0] * (6 - len(v))) for p, v in chan)


def _scale_rig(bones: List[Dict[str, Any]], is_2d: bool) -> Tuple[float, float]:
    """(pelvis height, total height) of the character, in the rig's units."""
    by = {b["name"]: b for b in bones}
    if is_2d:
        ys = [p[1] for b in bones for p in (b.get("head"), b.get("tail")) if p]
        h = (max(ys) - min(ys)) if ys else 0.8
        return h * 0.5, h
    root = by.get("root", {}).get("head") or [0, 0.9, 0]
    ys = [p[1] for b in bones for p in (b.get("head"), b.get("tail")) if p and len(p) > 1]
    top = max(ys) if ys else 1.7
    return max(0.3, float(root[1])), max(0.6, float(top))


def build_humanoid_clip(clip_id: str, bones: List[Dict[str, Any]], dimension: str = "3d",
                        duration: float = 1.0) -> Dict[str, Any]:
    names = {b["name"] for b in bones}
    is_2d = dimension == "2d"
    pelvis, height = _scale_rig(bones, is_2d)
    s = height / 1.75  # metres per "average human"
    tracks: Dict[str, List[Key]] = {}

    def put(bone: str, chan, loop: bool = True, shift: float = 0.0):
        if bone not in names:
            return
        pts = _cyclic(chan, shift) if loop else _once(chan)
        keys = []
        for p, v in pts:
            rx, ry, rz, dx, dy, dz = v
            if is_2d:
                keys.append({"t": round(p * duration, 4), "rot": [0.0, 0.0, round(rz, 2)],
                             "pos": [round(dx, 4), round(dy, 4), 0.0]})
            else:
                keys.append({"t": round(p * duration, 4), "rot": [round(rx, 2), round(ry, 2), round(rz, 2)],
                             "pos": [round(dx * s, 4), round(dy * s, 4), round(dz * s, 4)]})
        tracks[bone] = keys

    loop = clip_id in ("idle", "zombie_idle", "walk", "zombie_walk", "run", "zombie_sprint")
    reach = 0.0 if is_2d else _rest_reach_deg(bones)  # arms modelled reaching forward already

    if is_2d:
        _build_2d(clip_id, put)
    elif clip_id in ("walk", "run", "zombie_walk", "zombie_sprint"):
        _build_locomotion_3d(clip_id, put, reach)
    elif clip_id in ("idle", "zombie_idle"):
        z = clip_id == "zombie_idle"
        lean = 16 if z else 0
        put("root", [(0, [0, 0, -1, 0, 0, 0]), (0.5, [0, 0, 1, 0, -0.008, 0])])
        put("spine", [(0, [lean + 1.5, 0, 0]), (0.5, [lean - 1.0, 0, 0])], shift=0.08)
        put("head", [(0, [8 if z else 0, 0, 10 if z else 0]), (0.3, [6 if z else 1, 7, 12 if z else 0]),
                     (0.55, [8 if z else 0, 5, 8 if z else 0]), (0.8, [6 if z else -1, -5, 10 if z else 0])])
        arm = (-70 + reach) if z else 0
        put("arm_l", [(0, [arm, 0, 0]), (0.5, [arm - 4, 0, 0])], shift=0.12)
        put("arm_r", [(0, [arm + 6, 0, 0]), (0.5, [arm + 1, 0, 0])], shift=0.3)
        put("leg_l", [(0, [0, 0, 0]), (0.5, [-1.5, 0, 0])])
        put("shin_l", [(0, [3, 0, 0]), (0.5, [5, 0, 0])])
    elif clip_id == "shoot":
        aim_r, aim_l = (-72, 0, 0), (-82, 22, 0)
        put("spine", [(0, [4, -10, 0]), (0.07, [0, -12, 0]), (0.22, [5, -9, 0]), (1, [4, -10, 0])], loop=False)
        put("head", [(0, [6, 8, 0]), (0.1, [3, 9, 0]), (0.3, [6, 8, 0]), (1, [6, 8, 0])], loop=False)
        put("arm_r", [(0, list(aim_r)), (0.06, [aim_r[0] - 9, 0, 0]), (0.2, [aim_r[0] + 2, 0, 0]), (0.4, list(aim_r)), (1, list(aim_r))], loop=False)
        put("arm_l", [(0, list(aim_l)), (0.07, [aim_l[0] - 8, 22, 0]), (0.22, [aim_l[0] + 2, 22, 0]), (0.42, list(aim_l)), (1, list(aim_l))], loop=False)
        put("root", [(0, [0, 0, 0, 0, 0, 0]), (0.06, [-1.5, 0, 0, 0, 0, -0.025]), (0.3, [0.4, 0, 0, 0, 0, 0.004]), (1, [0, 0, 0, 0, 0, 0])], loop=False)
    elif clip_id == "reload":
        aim_r, aim_l = [-72, 0, 0], [-82, 22, 0]
        put("arm_r", [(0, aim_r), (0.15, [-48, -10, 0]), (0.6, [-50, -12, 0]), (0.66, [-54, -12, 0]), (0.9, [-52, -8, 0]), (1, aim_r)], loop=False)
        put("arm_l", [(0, aim_l), (0.14, [-60, 15, 0]), (0.3, [-12, 5, 8]), (0.4, [-14, 5, 8]), (0.55, [-58, 20, 0]),
                      (0.62, [-64, 22, 0]), (0.74, [-70, -10, 0]), (0.8, [-58, -16, 0]), (0.9, [-76, 18, 0]), (1, aim_l)], loop=False)
        put("spine", [(0, [4, -10, 0]), (0.15, [10, -18, 0]), (0.62, [13, -16, 0]), (0.8, [9, -12, 0]), (1, [4, -10, 0])], loop=False)
        put("head", [(0, [6, 8, 0]), (0.18, [22, -4, 0]), (0.6, [24, -6, 0]), (0.82, [14, 0, 0]), (1, [6, 8, 0])], loop=False)
        put("root", [(0, [0] * 6), (0.62, [0, 0, 0, 0, -0.01, 0]), (0.66, [0] * 6), (0.8, [0, 0, 0, 0, -0.008, 0]), (1, [0] * 6)], loop=False)
    elif clip_id == "jump":
        put("root", [(0, [0] * 6), (0.15, [12, 0, 0, 0, -0.14, 0]), (0.3, [-4, 0, 0, 0, 0.12, 0.04]), (0.5, [2, 0, 0, 0, 0.45, 0.1]),
                     (0.72, [0, 0, 0, 0, 0.18, 0.16]), (0.82, [14, 0, 0, 0, -0.15, 0.2]), (0.92, [4, 0, 0, 0, -0.03, 0.2]), (1, [0, 0, 0, 0, 0, 0.2])], loop=False)
        for side, off in (("l", 0.0), ("r", 0.02)):
            put(f"leg_{side}", [(0, [0, 0, 0]), (0.15 + off, [-38, 0, 0]), (0.3 + off, [6, 0, 0]), (0.5 + off, [-42 if side == "l" else -18, 0, 0]),
                                (0.74, [-14, 0, 0]), (0.82 + off, [-42, 0, 0]), (1, [0, 0, 0])], loop=False)
            put(f"shin_{side}", [(0, [3, 0, 0]), (0.15 + off, [62, 0, 0]), (0.3 + off, [6, 0, 0]), (0.5 + off, [78 if side == "l" else 38, 0, 0]),
                                 (0.74, [14, 0, 0]), (0.82 + off, [70, 0, 0]), (1, [3, 0, 0])], loop=False)
            put(f"arm_{side}", [(0, [0, 0, 0]), (0.15 + off, [32, 0, 0]), (0.32 + off, [-95, 0, 0]), (0.5 + off, [-80, 0, 0]),
                                (0.82 + off, [-28, 0, 0]), (0.9 + off, [-10, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.15, [18, 0, 0]), (0.32, [-6, 0, 0]), (0.5, [4, 0, 0]), (0.84, [20, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.18, [-10, 0, 0]), (0.36, [6, 0, 0]), (0.86, [-12, 0, 0]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "death":
        drop = -(pelvis - 0.13) / s  # put into "average human" units, `put` rescales
        put("root", [(0, [0] * 6), (0.1, [-10, 6, 0, 0, 0.01, -0.06]), (0.35, [14, 10, 4, 0, drop * 0.42, -0.04]),
                     (0.62, [78, 8, 8, 0, drop * 0.92, 0.32]), (0.72, [92, 6, 9, 0, drop * 1.02, 0.4]),
                     (0.82, [86, 6, 9, 0, drop * 0.96, 0.41]), (1, [90, 6, 9, 0, drop, 0.42])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.1, [-16, 8, 0]), (0.35, [26, 4, 0]), (0.62, [10, -4, 0]), (0.75, [-4, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.13, [-24, 10, 0]), (0.4, [32, 0, 6]), (0.65, [-18, 0, 10]), (0.78, [6, 18, 14]), (1, [2, 24, 16])], loop=False)
        for side, off in (("l", 0.0), ("r", 0.04)):
            put(f"leg_{side}", [(0, [0, 0, 0]), (0.35 + off, [-62, 0, 0]), (0.62 + off, [-20, 0, 0]), (1, [-6 if side == "l" else 4, 0, 0])], loop=False)
            put(f"shin_{side}", [(0, [3, 0, 0]), (0.35 + off, [95, 0, 0]), (0.62 + off, [45, 0, 0]), (1, [18 if side == "l" else 30, 0, 0])], loop=False)
            put(f"arm_{side}", [(0, [0, 0, 0]), (0.12 + off, [-35, 0, 0]), (0.4 + off, [-20, 0, 0]), (0.62 + off, [-120, 0, 0]),
                                (0.74 + off, [-150, 0, 0]), (1, [-158 if side == "l" else -140, 0, 0])], loop=False)
    elif clip_id == "hit_react":
        put("root", [(0, [0] * 6), (0.15, [-6, 8, 0, 0, 0, -0.05]), (0.55, [1, -2, 0, 0, 0, -0.03]), (1, [0] * 6)], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.17, [-14, 12, 0]), (0.55, [3, -3, 0]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.2, [-18, 10, 6]), (0.6, [4, -2, 0]), (1, [0, 0, 0])], loop=False)
        put("arm_l", [(0, [0, 0, 0]), (0.2, [-28, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("arm_r", [(0, [0, 0, 0]), (0.22, [-20, 0, 0]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "stagger_heavy":
        # PS3 heavy shotgun/headshot stagger: violent backward torso recoil, stumbling step, head whip, recovery
        put("root", [(0, [0] * 6), (0.14, [-18, 12, 4, 0, -0.06, -0.22]), (0.42, [-24, -10, -5, 0, -0.10, -0.34]), (0.72, [-8, 4, 2, 0, -0.03, -0.12]), (1, [0] * 6)], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.16, [-28, 16, 6]), (0.45, [-18, -12, -4]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.12, [-38, 22, 10]), (0.48, [16, -14, -8]), (1, [0, 0, 0])], loop=False)
        put("arm_l", [(0, [0, 0, 0]), (0.18, [-18, 0, 42]), (0.55, [12, 0, 18]), (1, [0, 0, 0])], loop=False)
        put("arm_r", [(0, [0, 0, 0]), (0.18, [-22, 0, -46]), (0.55, [10, 0, -16]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "roar":
        # Intimidating Boss / Riot Zombie spawn & enrage howl (chest heave, head thrown back, arms spread!)
        put("root", [(0, [0] * 6), (0.22, [-6, 0, 0, 0, -0.05, 0]), (0.52, [-12, 0, 0, 0, 0.03, 0]), (0.78, [-8, 0, 0, 0, 0.01, 0]), (1, [0] * 6)], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.22, [14, 0, 0]), (0.50, [-26, 0, 0]), (0.75, [-20, 3, 0]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.24, [10, 0, 0]), (0.48, [-34, -8, 6]), (0.72, [-30, 8, -6]), (1, [0, 0, 0])], loop=False)
        put("arm_l", [(0, [0, 0, 0]), (0.24, [10, 0, -12]), (0.50, [-14, 0, 36]), (0.78, [-10, 0, 28]), (1, [0, 0, 0])], loop=False)
        put("arm_r", [(0, [0, 0, 0]), (0.24, [10, 0, 12]), (0.50, [-14, 0, -36]), (0.78, [-10, 0, -28]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "melee":
        put("root", [(0, [0] * 6), (0.3, [-4, -14, 0, 0, -0.02, -0.03]), (0.42, [8, 18, 0, 0, -0.04, 0.12]), (0.6, [6, 22, 0, 0, -0.03, 0.1]), (1, [0] * 6)], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.3, [-6, -32, 0]), (0.42, [12, 34, 0]), (0.6, [10, 38, 0]), (1, [0, 0, 0])], loop=False)
        put("arm_r", [(0, [0, 0, 0]), (0.3, [-110, -55, 0]), (0.36, [-115, -62, 0]), (0.45, [-80, 50, 0]), (0.62, [-50, 62, 0]), (1, [0, 0, 0])], loop=False)
        put("arm_l", [(0, [0, 0, 0]), (0.3, [-40, 20, 0]), (0.45, [10, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.32, [4, -10, 0]), (0.47, [6, 16, 0]), (1, [0, 0, 0])], loop=False)
        put("leg_l", [(0, [0, 0, 0]), (0.3, [-8, 0, 0]), (0.42, [-30, 0, 0]), (0.7, [-22, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("shin_l", [(0, [3, 0, 0]), (0.42, [24, 0, 0]), (1, [3, 0, 0])], loop=False)
        put("leg_r", [(0, [0, 0, 0]), (0.42, [14, 0, 0]), (1, [0, 0, 0])], loop=False)

    if not is_2d and {"forearm_l", "forearm_r"} <= names:
        _arms_3d(clip_id, put, bones, loop)
    if not is_2d:
        _secondary_3d(clip_id, put, bones, tracks, loop)
    return {"duration": float(duration), "loop": loop, "tracks": tracks, "clip_id": clip_id}


def finger_curl_rotations(bones: List[Dict[str, Any]], side: str, curl: float, thumb: Optional[float] = None) -> Dict[str, List[float]]:
    """Euler XYZ (degrees) per finger bone that curls the fingers toward the palm by `curl` degrees per joint."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    by = {b["name"]: b for b in bones}
    need = (f"hand_{side}", f"index1_{side}", f"pinky1_{side}", f"arm_{side}", "root")
    if not all(k in by for k in need):
        return {}
    h = np.array(by[f"hand_{side}"]["tail"]) - np.array(by[f"hand_{side}"]["head"])
    w = np.array(by[f"index1_{side}"]["head"]) - np.array(by[f"pinky1_{side}"]["head"])
    d = h / (np.linalg.norm(h) + 1e-9)
    w = w - d * float(w @ d)
    w /= np.linalg.norm(w) + 1e-9
    sgn = 1.0 if by[f"arm_{side}"]["head"][0] > by["root"]["head"][0] else -1.0
    pn = -sgn * np.cross(w, d)
    out = {}
    for f in ("thumb", "index", "middle", "ring", "pinky"):
        amt = curl if f != "thumb" else (thumb if thumb is not None else curl * 0.6)
        for seg in (1, 2):
            b = by.get(f"{f}{seg}_{side}")
            if not b:
                continue
            fd = np.array(b["tail"]) - np.array(b["head"])
            fd /= np.linalg.norm(fd) + 1e-9
            k = np.cross(fd, pn)
            if np.linalg.norm(k) < 1e-6:
                continue
            k /= np.linalg.norm(k)
            e = Rotation.from_rotvec(k * np.radians(amt * (1.15 if seg == 2 else 1.0))).as_euler("xyz", degrees=True)
            out[b["name"]] = [round(float(x), 2) for x in e]
    return out


def _arm_dirs(s: float, pitch: float, out: float, bend: float, out2: Optional[float] = None):
    """Body-space directions for the upper arm and forearm.

    pitch: degrees forward from hanging straight down (90 = pointing ahead, 180 = straight up, < 0 = behind).
    out: degrees away from the body sideways (negative = across the chest). bend: elbow flex in degrees.
    out2: the forearm's own sideways angle (defaults to half of `out`).
    """
    import numpy as np
    o, p = np.radians(out), np.radians(pitch)
    up = np.array([s * np.sin(o), -np.cos(o) * np.cos(p), np.cos(o) * np.sin(p)])
    o2 = np.radians(out * 0.5 if out2 is None else out2)
    p2 = np.radians(pitch + bend)
    fo = np.array([s * np.sin(o2), -np.cos(o2) * np.cos(p2), np.cos(o2) * np.sin(p2)])
    return up / np.linalg.norm(up), fo / np.linalg.norm(fo)


def _min_rot(a, b):
    import numpy as np
    from scipy.spatial.transform import Rotation
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    ax = np.cross(a, b)
    sn, cs = np.linalg.norm(ax), float(a @ b)
    if sn < 1e-8:
        return Rotation.identity() if cs > 0 else Rotation.from_rotvec(np.array([1.0, 0, 0]) * np.pi)
    return Rotation.from_rotvec(ax / sn * np.arctan2(sn, cs))


def arm_pose_euler(bones, side: str, pitch: float, out: float, bend: float, out2: Optional[float] = None):
    """Local Euler XYZ (degrees) for arm_<side> and forearm_<side> that put the arm in the given body-space pose,
    whatever the rig's rest pose is (A-pose, T-pose, arms reaching forward)."""
    import numpy as np
    by = {b["name"]: b for b in bones}
    ua, fa = by[f"arm_{side}"], by[f"forearm_{side}"]
    s = 1.0 if ua["head"][0] > by["root"]["head"][0] else -1.0
    rest_u = np.array(ua["tail"], float) - np.array(ua["head"], float)
    rest_f = np.array(fa["tail"], float) - np.array(fa["head"], float)
    up, fo = _arm_dirs(s, pitch, out, bend, out2)
    R_u = _min_rot(rest_u, up)
    R_fw = _min_rot(R_u.apply(rest_f), fo) * R_u
    R_fl = R_u.inv() * R_fw
    e_u = R_u.as_euler("xyz", degrees=True)
    e_f = R_fl.as_euler("xyz", degrees=True)
    return [round(float(x), 2) for x in e_u], [round(float(x), 2) for x in e_f]


# Arm poses per clip: side -> [(phase, pitch, out, bend, out2)]. "r" is the right (trigger) hand.
_ARM_POSES = {
    "idle": {"l": [(0, 4, 10, 12, None), (0.5, 6, 11, 17, None)], "r": [(0.25, 5, 10, 14, None), (0.75, 3, 11, 10, None)]},
    "walk": {"l": [(0, -17, 9, 12, None), (0.5, 21, 9, 32, None)], "r": [(0, 21, 9, 32, None), (0.5, -17, 9, 12, None)]},
    "run": {"l": [(0, -32, 11, 82, None), (0.5, 48, 9, 100, None)], "r": [(0, 48, 9, 100, None), (0.5, -32, 11, 82, None)]},
    "zombie_idle": {"l": [(0, 78, 6, 10, None), (0.5, 72, 7, 18, None)], "r": [(0.2, 70, 8, 14, None), (0.7, 76, 6, 8, None)]},
    "zombie_walk": {"l": [(0, 82, 6, 8, None), (0.5, 72, 8, 16, None)], "r": [(0.15, 68, 9, 20, None), (0.6, 80, 5, 10, None)]},
    "zombie_sprint": {"l": [(0, 98, 10, 14, None), (0.5, 68, 6, 26, None)], "r": [(0, 68, 6, 26, None), (0.5, 98, 10, 14, None)]},
    "shoot": {"r": [(0, 45, 35, 70, -35), (0.06, 52, 35, 64, -35), (0.25, 44, 35, 71, -35), (1, 45, 35, 70, -35)],
              "l": [(0, 66, -4, 34, -24), (0.07, 73, -4, 29, -24), (0.25, 65, -4, 35, -24), (1, 66, -4, 34, -24)]},
    "reload": {"r": [(0, 45, 35, 70, -35), (0.15, 30, 25, 82, -30), (0.62, 32, 25, 80, -30), (0.66, 34, 25, 78, -30),
                     (0.9, 40, 30, 74, -33), (1, 45, 35, 70, -35)],
               "l": [(0, 66, -4, 34, -24), (0.14, 50, 0, 50, -10), (0.3, 8, 10, 45, 5), (0.4, 10, 10, 45, 5),
                     (0.55, 52, -6, 72, -30), (0.62, 58, -6, 64, -30), (0.74, 50, -12, 92, -40), (0.8, 42, -8, 104, -36),
                     (0.9, 64, -4, 38, -24), (1, 66, -4, 34, -24)]},
    "jump": {"l": [(0, 4, 10, 12, None), (0.15, -36, 12, 22, None), (0.32, 125, 15, 30, None), (0.5, 105, 18, 45, None),
                   (0.82, 40, 22, 32, None), (1, 4, 10, 12, None)],
             "r": [(0, 4, 10, 12, None), (0.17, -36, 12, 22, None), (0.34, 125, 15, 30, None), (0.52, 105, 18, 45, None),
                   (0.84, 40, 22, 32, None), (1, 4, 10, 12, None)]},
    "death": {"l": [(0, 4, 10, 12, None), (0.12, 42, 32, 40, None), (0.4, 18, 24, 18, None), (0.62, 150, 22, 15, None),
                    (0.74, 170, 26, 10, None), (1, 172, 30, 18, None)],
              "r": [(0, 4, 10, 12, None), (0.15, 30, 38, 50, None), (0.44, 14, 26, 22, None), (0.66, 140, 24, 18, None),
                    (0.78, 162, 30, 12, None), (1, 160, 36, 24, None)]},
    "hit_react": {"l": [(0, 4, 10, 12, None), (0.2, 36, 22, 52, None), (1, 4, 10, 12, None)],
                  "r": [(0, 4, 10, 12, None), (0.22, 28, 26, 40, None), (1, 4, 10, 12, None)]},
    "melee": {"r": [(0, 4, 10, 12, None), (0.3, -22, 38, 110, None), (0.36, -26, 40, 115, None), (0.44, 88, 8, 8, -4),
                    (0.6, 80, 4, 18, None), (1, 4, 10, 12, None)],
              "l": [(0, 4, 10, 12, None), (0.3, 60, 5, 118, -30), (0.45, 40, 10, 100, -20), (1, 4, 10, 12, None)]},
}


def _arms_3d(clip_id: str, put, bones, loop: bool) -> None:
    poses = _ARM_POSES.get(clip_id)
    if not poses:
        return
    for side, keys in poses.items():
        ua, fa = [], []
        for ph, pitch, out, bend, out2 in keys:
            e_u, e_f = arm_pose_euler(bones, side, pitch, out, bend, out2)
            ua.append((ph, e_u))
            fa.append((ph, e_f))
        put(f"arm_{side}", ua, loop=loop)
        put(f"forearm_{side}", fa, loop=loop)


def _secondary_3d(clip_id: str, put, bones, tracks, loop: bool) -> None:
    """Elbows, feet, neck and fingers on top of the primary clip (only bones the clip left alone)."""
    names = {b["name"] for b in bones}

    def free(b):
        return b in names and b not in tracks

    def hold(bone, v):
        if free(bone):
            put(bone, [(0, v), (1, v)] if not loop else [(0, v)], loop=loop)

    def fingers(curl_val, thumb=None, keys=None):
        for side in ("l", "r"):
            if keys:  # [(phase, curl)]
                per = {}
                for ph, c in keys:
                    for bn, e in finger_curl_rotations(bones, side, c, thumb).items():
                        per.setdefault(bn, []).append((ph, e))
                for bn, ch in per.items():
                    if free(bn):
                        put(bn, ch, loop=loop)
            else:
                for bn, e in finger_curl_rotations(bones, side, curl_val, thumb).items():
                    hold(bn, e)

    # Neck carries part of the head motion.
    if "head" in tracks and free("neck"):
        hk = tracks["head"]
        tracks["neck"] = [{"t": k["t"], "rot": [round(r * 0.4, 2) for r in k["rot"]], "pos": [0.0, 0.0, 0.0]} for k in hk]

    if clip_id in ("walk", "run"):
        run = clip_id == "run"
        if free("forearm_l"):
            put("forearm_l", [(0, [-75 if run else -12, 0, 0]), (0.5, [-95 if run else -30, 0, 0])], shift=0.1)
            put("forearm_r", [(0, [-95 if run else -30, 0, 0]), (0.5, [-75 if run else -12, 0, 0])], shift=0.1)
        foot = [(0, [-16 if run else -14, 0, 0]), (0.1, [0, 0, 0]), (0.42, [6, 0, 0]), (0.55, [34 if run else 26, 0, 0]),
                (0.7, [-4, 0, 0]), (0.9, [-12, 0, 0])]
        if free("foot_l"):
            put("foot_l", foot)
            put("foot_r", foot, shift=0.5)
        fingers(28 if run else 14)
    elif clip_id in ("zombie_walk", "zombie_sprint"):
        hold("forearm_l", [-6, 0, 0])
        if free("forearm_r"):
            put("forearm_r", [(0, [-4, 0, 0]), (0.5, [-14, 0, 0])], shift=0.2)
        foot = [(0, [-6, 0, 0]), (0.15, [0, 0, 0]), (0.55, [18, 0, 0]), (0.75, [4, 0, 0])]
        if free("foot_l"):
            put("foot_l", foot)
            put("foot_r", [(0, [10, 0, 0]), (0.4, [6, 0, 0]), (0.6, [14, 0, 0])], shift=0.5)  # dragged foot stays toe-down
        fingers(0, keys=[(0, 30), (0.5, 48)])  # clawing
    elif clip_id in ("idle", "zombie_idle"):
        z = clip_id == "zombie_idle"
        if free("forearm_l"):
            put("forearm_l", [(0, [-10, 0, 0]), (0.5, [-14, 0, 0])], shift=0.15)
            put("forearm_r", [(0, [-12, 0, 0]), (0.5, [-8, 0, 0])], shift=0.35)
        fingers(0, keys=[(0, 35 if z else 14), (0.5, 50 if z else 20)])
    elif clip_id in ("shoot", "reload"):
        hold("forearm_r", [-38, 0, 0])
        if clip_id == "shoot":
            hold("forearm_l", [-30, 0, 0])
            fingers(68, thumb=40)
        else:
            if free("forearm_l"):
                put("forearm_l", [(0, [-30, 0, 0]), (0.3, [-70, 0, 0]), (0.45, [-60, 0, 0]), (0.62, [-40, 0, 0]),
                                  (0.8, [-75, 0, 0]), (1, [-30, 0, 0])], loop=False)
            fingers(0, keys=[(0, 68), (0.28, 35), (0.42, 75), (0.6, 60), (0.78, 80), (1, 68)])
    elif clip_id == "jump":
        if free("forearm_l"):
            for sd in ("l", "r"):
                put(f"forearm_{sd}", [(0, [-10, 0, 0]), (0.15, [-30, 0, 0]), (0.5, [-55, 0, 0]), (0.82, [-25, 0, 0]), (1, [-10, 0, 0])], loop=False)
        if free("foot_l"):
            for sd in ("l", "r"):
                put(f"foot_{sd}", [(0, [0, 0, 0]), (0.15, [-10, 0, 0]), (0.3, [35, 0, 0]), (0.55, [20, 0, 0]),
                                   (0.78, [-15, 0, 0]), (0.84, [0, 0, 0]), (1, [0, 0, 0])], loop=False)
        fingers(0, keys=[(0, 14), (0.3, 5), (0.82, 30), (1, 14)])
    elif clip_id == "death":
        if free("forearm_l"):
            for sd in ("l", "r"):
                put(f"forearm_{sd}", [(0, [0, 0, 0]), (0.12, [-40, 0, 0]), (0.62, [-10, 0, 0]), (1, [-22, 0, 0])], loop=False)
        if free("foot_l"):
            for sd in ("l", "r"):
                put(f"foot_{sd}", [(0, [0, 0, 0]), (0.62, [30, 0, 0]), (1, [45, 0, 0])], loop=False)
        fingers(0, keys=[(0, 14), (0.12, 0), (0.7, 40), (1, 28)])
    elif clip_id == "hit_react":
        if free("forearm_l"):
            put("forearm_l", [(0, [0, 0, 0]), (0.2, [-35, 0, 0]), (1, [0, 0, 0])], loop=False)
        fingers(0, keys=[(0, 14), (0.2, 2), (1, 14)])
    elif clip_id == "melee":
        if free("forearm_r"):
            put("forearm_r", [(0, [-10, 0, 0]), (0.3, [-100, 0, 0]), (0.45, [-15, 0, 0]), (0.62, [-25, 0, 0]), (1, [-10, 0, 0])], loop=False)
            put("forearm_l", [(0, [-10, 0, 0]), (0.3, [-60, 0, 0]), (1, [-10, 0, 0])], loop=False)
        fingers(0, keys=[(0, 14), (0.25, 95), (0.7, 95), (1, 14)])


def _rest_reach_deg(bones) -> float:
    """How far (degrees) the rest-pose upper arms already point forward from hanging straight down."""
    import math
    by = {b["name"]: b for b in bones}
    vals = []
    for side in ("l", "r"):
        b = by.get(f"arm_{side}")
        if b and b.get("head") and len(b["head"]) == 3:
            dy = b["tail"][1] - b["head"][1]
            dz = b["tail"][2] - b["head"][2]
            vals.append(math.degrees(math.atan2(max(dz, 0.0), max(-dy, 1e-6))))
    return float(sum(vals) / len(vals)) if vals else 0.0


def _build_locomotion_3d(clip_id: str, put, reach: float = 0.0) -> None:
    run = clip_id in ("run", "zombie_sprint")
    zombie = clip_id.startswith("zombie")
    amp = 40.0 if run else 26.0
    knee = 88.0 if run else 55.0
    bob = 0.06 if run else 0.03
    lean = (24 if run else 18) if zombie else (12 if run else 3)

    # Hip swing: contact (forward) at 0, passing at ~0.25, push-off (back) at 0.5, swing through at 0.75.
    leg = [(0, [-amp, 0, 0]), (0.25, [amp * 0.1, 0, 0]), (0.5, [amp, 0, 0]), (0.75, [-amp * 0.35, 0, 0])]
    shin = [(0, [5, 0, 0]), (0.1, [14 if not run else 30, 0, 0]), (0.25, [6, 0, 0]), (0.5, [12, 0, 0]),
            (0.65, [knee, 0, 0]), (0.8, [knee * 0.55, 0, 0]), (0.92, [10, 0, 0])]
    if zombie and not run:
        # The right leg drags: shorter stride, stiff knee, a late plant.
        drag_leg = [(0, [-amp * 0.55, 0, 6]), (0.3, [0, 0, 6]), (0.55, [amp * 0.7, 0, 4]), (0.82, [-amp * 0.2, 0, 6])]
        drag_shin = [(0, [8, 0, 0]), (0.3, [10, 0, 0]), (0.6, [12, 0, 0]), (0.72, [24, 0, 0]), (0.9, [12, 0, 0])]
        put("leg_l", leg)
        put("shin_l", shin)
        put("leg_r", drag_leg, shift=0.5)
        put("shin_r", drag_shin, shift=0.5)
        put("root", [(0, [0, 0, -4, 0, -0.04, 0]), (0.25, [0, 3, -1, 0, 0.015, 0]), (0.5, [0, 0, 5, 0, -0.055, 0]),
                     (0.62, [0, -2, 6, 0, -0.045, 0]), (0.8, [0, -3, 1, 0, 0.01, 0])])
        put("spine", [(0, [lean, 4, 3]), (0.5, [lean + 3, -3, -5])], shift=0.06)
        put("head", [(0, [10, 6, 12]), (0.3, [6, 2, 16]), (0.55, [12, -4, 9]), (0.85, [7, 3, 14])], shift=0.12)
        put("arm_l", [(0, [-72 + reach, 0, 0]), (0.5, [-62 + reach, 0, 0])], shift=0.1)
        put("arm_r", [(0, [-60 + reach, 0, 0]), (0.35, [-74 + reach, 0, 0]), (0.7, [-66 + reach, 0, 0])], shift=0.2)
        return

    put("leg_l", leg)
    put("shin_l", shin)
    put("leg_r", leg, shift=0.5)
    put("shin_r", shin, shift=0.5)
    flight = 0.02 if run else 0.0
    put("root", [(0, [0, -3, -2, 0, -bob, 0]), (0.25, [0, 0, 0, 0, bob * 0.6 + flight, 0]),
                 (0.5, [0, 3, 2, 0, -bob, 0]), (0.75, [0, 0, 0, 0, bob * 0.6 + flight, 0])])
    put("spine", [(0, [lean, 5, 0]), (0.25, [lean - 1, 0, 0]), (0.5, [lean, -5, 0]), (0.75, [lean - 1, 0, 0])], shift=0.04)
    put("head", [(0, [-lean * 0.5, -3, 0]), (0.5, [-lean * 0.5, 3, 0])], shift=0.08)
    if zombie:
        put("arm_l", [(0, [-82 + reach, 0, 0]), (0.5, [-62 + reach, 0, 0])], shift=0.08)
        put("arm_r", [(0, [-62 + reach, 0, 0]), (0.5, [-86 + reach, 0, 0])], shift=0.08)
        return
    arm_amp = 34 if run else 16
    base = -18 if run else 0
    # Arms swing opposite their own-side leg and lag it by a few frames.
    put("arm_l", [(0, [base + arm_amp, 0, 0]), (0.5, [base - arm_amp, 0, 0])], shift=0.05)
    put("arm_r", [(0, [base - arm_amp, 0, 0]), (0.5, [base + arm_amp, 0, 0])], shift=0.05)


def _build_2d(clip_id: str, put) -> None:
    """Front-view cutout: bob, weight shift and leg lifts instead of side-view leg scissoring."""
    if clip_id in ("walk", "run", "zombie_walk", "zombie_sprint"):
        run = clip_id in ("run", "zombie_sprint")
        zombie = clip_id.startswith("zombie")
        lift = 0.035 if run else 0.018
        bob = 0.022 if run else 0.012
        put("root", [(0, [0, 0, -2, 0, bob, 0]), (0.25, [0, 0, 0, 0, -bob * 0.5, 0]), (0.5, [0, 0, 2, 0, bob, 0]), (0.75, [0, 0, 0, 0, -bob * 0.5, 0])])
        put("spine", [(0, [0, 0, 2 + (5 if zombie else 0)]), (0.5, [0, 0, -2 + (5 if zombie else 0)])], shift=0.05)
        put("head", [(0, [0, 0, -3 + (10 if zombie else 0)]), (0.5, [0, 0, 3 + (10 if zombie else 0)])], shift=0.1)
        put("leg_l", [(0, [0, 0, 3, 0, 0, 0]), (0.25, [0, 0, 1, 0, 0, 0]), (0.5, [0, 0, -2, 0, -lift * 0.3, 0]), (0.75, [0, 0, 4, 0, -lift, 0])])
        put("leg_r", [(0, [0, 0, -3, 0, 0, 0]), (0.25, [0, 0, -1, 0, 0, 0]), (0.5, [0, 0, 2, 0, -lift * 0.3, 0]), (0.75, [0, 0, -4, 0, -lift, 0])], shift=0.5)
        put("shin_l", [(0, [0, 0, 0]), (0.75, [0, 0, -8 if run else -5])])
        put("shin_r", [(0, [0, 0, 0]), (0.75, [0, 0, 8 if run else 5])], shift=0.5)
        a = 18 if run else 9
        za = -55 if zombie else 0
        put("arm_l", [(0, [0, 0, za + a]), (0.5, [0, 0, za - a * 0.4])], shift=0.06)
        put("arm_r", [(0, [0, 0, -za + a * 0.4]), (0.5, [0, 0, -za - a])], shift=0.06)
        put("forearm_l", [(0, [0, 0, 6]), (0.5, [0, 0, 14])], shift=0.12)
        put("forearm_r", [(0, [0, 0, -14]), (0.5, [0, 0, -6])], shift=0.12)
    elif clip_id in ("idle", "zombie_idle"):
        put("root", [(0, [0, 0, 0, 0, 0, 0]), (0.5, [0, 0, 0, 0, 0.006, 0])])
        put("spine", [(0, [0, 0, -1.5]), (0.5, [0, 0, 1.5])], shift=0.08)
        put("head", [(0, [0, 0, 2]), (0.35, [0, 0, -3]), (0.7, [0, 0, 1])], shift=0.15)
        put("arm_l", [(0, [0, 0, 3]), (0.5, [0, 0, 6])], shift=0.1)
        put("arm_r", [(0, [0, 0, -3]), (0.5, [0, 0, -6])], shift=0.1)
    elif clip_id == "jump":
        put("root", [(0, [0] * 6), (0.15, [0, 0, 0, 0, 0.05, 0]), (0.3, [0, 0, 0, 0, -0.04, 0]), (0.5, [0, 0, 0, 0, -0.09, 0]),
                     (0.75, [0, 0, 0, 0, -0.03, 0]), (0.84, [0, 0, 0, 0, 0.05, 0]), (1, [0] * 6)], loop=False)
        for side, sg in (("l", 1), ("r", -1)):
            put(f"arm_{side}", [(0, [0, 0, 0]), (0.15, [0, 0, -15 * sg]), (0.35, [0, 0, 110 * sg]), (0.6, [0, 0, 95 * sg]), (0.86, [0, 0, 20 * sg]), (1, [0, 0, 0])], loop=False)
            put(f"leg_{side}", [(0, [0, 0, 0]), (0.15, [0, 0, 6 * sg]), (0.5, [0, 0, 12 * sg, 0, -0.03, 0]), (0.84, [0, 0, 8 * sg]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "shoot":
        put("arm_r", [(0, [0, 0, -80]), (0.07, [0, 0, -92]), (0.25, [0, 0, -78]), (0.45, [0, 0, -80]), (1, [0, 0, -80])], loop=False)
        put("forearm_r", [(0, [0, 0, 0]), (0.07, [0, 0, -10]), (0.3, [0, 0, 2]), (1, [0, 0, 0])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.08, [0, 0, 3]), (0.4, [0, 0, 0]), (1, [0, 0, 0])], loop=False)
        put("root", [(0, [0] * 6), (0.07, [0, 0, 0, 0.008, 0, 0]), (0.4, [0] * 6), (1, [0] * 6)], loop=False)
    elif clip_id == "reload":
        put("arm_r", [(0, [0, 0, -30]), (0.15, [0, 0, -20]), (0.85, [0, 0, -22]), (1, [0, 0, -30])], loop=False)
        put("arm_l", [(0, [0, 0, 20]), (0.25, [0, 0, -5]), (0.4, [0, 0, -8]), (0.6, [0, 0, 35]), (0.66, [0, 0, 30]), (0.8, [0, 0, 40]), (1, [0, 0, 20])], loop=False)
        put("forearm_l", [(0, [0, 0, 0]), (0.25, [0, 0, 25]), (0.6, [0, 0, 60]), (0.8, [0, 0, 70]), (1, [0, 0, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.2, [0, 0, 8]), (0.75, [0, 0, 6]), (1, [0, 0, 0])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.62, [0, 0, 3]), (0.68, [0, 0, 0]), (1, [0, 0, 0])], loop=False)
    elif clip_id == "melee":
        put("arm_r", [(0, [0, 0, 0]), (0.3, [0, 0, -140]), (0.36, [0, 0, -150]), (0.45, [0, 0, 30]), (0.62, [0, 0, 40]), (1, [0, 0, 0])], loop=False)
        put("forearm_r", [(0, [0, 0, 0]), (0.3, [0, 0, -40]), (0.45, [0, 0, 20]), (1, [0, 0, 0])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.3, [0, 0, -8]), (0.45, [0, 0, 10]), (1, [0, 0, 0])], loop=False)
        put("root", [(0, [0] * 6), (0.3, [0, 0, 0, 0.01, 0.01, 0]), (0.45, [0, 0, 0, -0.02, 0, 0]), (1, [0] * 6)], loop=False)
    elif clip_id == "death":
        put("root", [(0, [0] * 6), (0.12, [0, 0, 6, 0, 0, 0]), (0.35, [0, 0, -10, 0, 0.08, 0]), (0.65, [0, 0, -82, 0.05, 0.22, 0]),
                     (0.75, [0, 0, -92, 0.06, 0.25, 0]), (0.85, [0, 0, -87, 0.06, 0.24, 0]), (1, [0, 0, -90, 0.06, 0.25, 0])], loop=False)
        put("head", [(0, [0, 0, 0]), (0.15, [0, 0, 15]), (0.7, [0, 0, -20]), (1, [0, 0, -12])], loop=False)
        for side, sg in (("l", 1), ("r", -1)):
            put(f"arm_{side}", [(0, [0, 0, 0]), (0.15, [0, 0, 30 * sg]), (0.7, [0, 0, -40 * sg]), (1, [0, 0, -30 * sg])], loop=False)
            put(f"leg_{side}", [(0, [0, 0, 0]), (0.35, [0, 0, 10 * sg]), (1, [0, 0, 4 * sg])], loop=False)
    elif clip_id == "hit_react":
        put("root", [(0, [0] * 6), (0.15, [0, 0, 6, 0.015, 0, 0]), (0.6, [0, 0, -1, 0, 0, 0]), (1, [0] * 6)], loop=False)
        put("head", [(0, [0, 0, 0]), (0.2, [0, 0, 12]), (0.6, [0, 0, -2]), (1, [0, 0, 0])], loop=False)
        put("spine", [(0, [0, 0, 0]), (0.17, [0, 0, 6]), (1, [0, 0, 0])], loop=False)
