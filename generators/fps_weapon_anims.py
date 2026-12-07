"""Hand-authored first-person weapon animation set (gun-only viewmodel clips).

Works on the 6-bone weapon rig (root, barrel, slide_bolt, pump, mag, trigger) produced by
build_3d_skeleton_preset("weapon"). Every clip is authored in normalized time (0..1) and
scaled to the measured gun length, so a 22 cm pistol slide travels ~3 cm while a rifle bolt
travels ~8 cm.

Axes (glTF, as exported by CodeForge): muzzle points -Z, so "back toward the shooter" is +Z,
up is +Y. Root rx > 0 = muzzle climbs. Trigger rx < 0 = trigger pulled.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

WEAPON_BONES = {"root", "slide_bolt", "mag", "trigger"}

# clip id -> (default duration s, loop, keyword triggers)
FPS_CLIPS: Dict[str, Tuple[float, bool, Tuple[str, ...]]] = {
    "idle": (2.0, True, ("idle", "breath", "sway")),
    "equip": (0.6, False, ("equip", "draw", "raise", "pull out")),
    "holster": (0.5, False, ("holster", "put away", "lower and drop", "unequip")),
    "fire": (0.25, False, ("fire", "shoot", "shot", "recoil", "blast")),
    "fire_ads": (0.2, False, ("ads fire", "aimed shot", "aim down sights shot", "fire_ads", "ads shot")),
    "ads_in": (0.25, False, ("ads in", "aim down", "raise to aim", "ads_in")),
    "ads_out": (0.25, False, ("ads out", "lower from aim", "ads_out")),
    "reload": (1.8, False, ("reload", "mag swap", "magazine")),
    "reload_empty": (2.2, False, ("empty reload", "reload empty", "reload_empty", "slide release", "slide locked")),
    "inspect": (2.5, False, ("inspect", "check chamber", "look at")),
    "walk": (1.0, True, ("walk", "strafe", "move")),
    "sprint": (0.7, True, ("sprint", "run")),
    "melee": (0.6, False, ("melee", "pistol whip", "bash", "butt strike")),
    "dry_fire": (0.3, False, ("dry fire", "dry_fire", "click empty", "out of ammo")),
    "pump_rack": (0.6, False, ("pump", "rack", "chamber a round")),
}

# Order of the full game-ready set produced by the "fps_weapon_full" pack.
FPS_FULL_SET = [
    "idle", "equip", "holster", "fire", "fire_ads", "ads_in", "ads_out", "reload",
    "reload_empty", "inspect", "walk", "sprint", "melee", "dry_fire",
]


def is_weapon_rig(bone_names) -> bool:
    return WEAPON_BONES.issubset(set(bone_names))


def match_fps_clip(prompt: str) -> Optional[str]:
    """Map a free-text prompt to a clip id. Longest, most specific phrases win."""
    text = prompt.lower()
    # A pack prompt names its clip before the colon ("pistol dry fire: trigger click, slide locked back"). Match that
    # label first so words in the description ("slide locked") cannot pick a different clip.
    if ":" in text:
        head = text.split(":", 1)[0]
        if head.strip() and head.strip() != text.strip():
            got = match_fps_clip(head)
            if got:
                return got
    best, best_len = None, 0
    for cid, (_, _, words) in FPS_CLIPS.items():
        for w in words:
            if w in text and len(w) > best_len:
                best, best_len = cid, len(w)
    # "empty" anywhere next to reload means the empty variant; "ads/aim" + fire means ADS fire.
    if best == "reload" and "empty" in text:
        best = "reload_empty"
    if best == "fire" and any(k in text for k in ("ads", "aim down", "aimed")):
        best = "fire_ads"
    return best


def _gun_length(bones: List[Dict[str, Any]]) -> float:
    zs: List[float] = []
    for b in bones:
        for key in ("head", "tail"):
            p = b.get(key)
            if isinstance(p, (list, tuple)) and len(p) >= 3:
                zs.append(float(p[2]))
    # Weapon preset bones span 63% of the model depth (root head +0.15 .. barrel tail -0.48).
    return ((max(zs) - min(zs)) / 0.63) if len(zs) >= 2 else 0.25


def _mag_axis(bones: List[Dict[str, Any]]) -> Tuple[float, float, float]:
    """Unit drop direction of the magazine: mag bone head -> tail, or straight down if that is unusable."""
    for b in bones:
        if b.get("name") == "mag":
            h, t = b.get("head"), b.get("tail")
            if isinstance(h, (list, tuple)) and isinstance(t, (list, tuple)) and len(h) >= 3 and len(t) >= 3:
                v = [float(t[k]) - float(h[k]) for k in range(3)]
                n = sum(c * c for c in v) ** 0.5
                if n > 1e-6 and v[1] / n < -0.5:
                    return (v[0] / n, v[1] / n, v[2] / n)
    return (0.0, -1.0, 0.0)


def build_fps_clip(
    clip_id: str,
    bones: List[Dict[str, Any]],
    duration: Optional[float] = None,
    weapon_kind: str = "pistol",
) -> Dict[str, Any]:
    """Return an animation dict {name, duration, fps, loop, tracks} for one FPS weapon clip."""
    if clip_id not in FPS_CLIPS:
        raise ValueError(f"Unknown FPS clip '{clip_id}'. Known: {sorted(FPS_CLIPS)}")
    d_default, loop, _ = FPS_CLIPS[clip_id]
    dur = float(duration or d_default)
    names = {b["name"] for b in bones}
    kind = (weapon_kind or "pistol").lower()
    is_heavy = kind in ("heavy_pistol", "hand_cannon", "magnum_pistol", "revolver")
    is_pistol = kind in ("pistol", "revolver", "handgun") or is_heavy or _gun_length(bones) < 0.35
    is_pump = kind == "shotgun"

    L = max(0.15, _gun_length(bones))
    s = L / 0.22  # scale relative to a 22 cm pistol
    slide = (0.028 if is_pistol else 0.075) * max(1.0, s ** 0.5)  # slide/bolt travel
    mag_drop = 0.10 * max(1.0, s ** 0.6)
    recoil_rx = 9.0 if is_pistol else 5.5
    kick = 0.018 * max(1.0, s ** 0.5)
    if is_heavy:  # a .50 hand cannon flips much harder than a 9 mm and pushes further back into the hand
        recoil_rx, kick = 15.0, kick * 1.5
    lift = 0.06 * max(1.0, s ** 0.6)  # how far the gun moves for draw/holster/ADS (relative)

    def kf(t, rx=0.0, ry=0.0, rz=0.0, dx=0.0, dy=0.0, dz=0.0):
        return {"t": round(t * dur, 4), "rot": [round(rx, 3), round(ry, 3), round(rz, 3)],
                "pos": [round(dx, 5), round(dy, 5), round(dz, 5)]}

    T: Dict[str, List[Dict[str, Any]]] = {}

    if clip_id == "idle":
        T["root"] = [kf(0), kf(0.25, rx=0.6, rz=0.4, dy=0.002), kf(0.5, rx=0.2, rz=-0.3, dy=-0.001),
                     kf(0.75, rx=-0.4, rz=0.2, dy=0.0015), kf(1.0)]
    elif clip_id == "equip":
        T["root"] = [kf(0, rx=-55, ry=8, rz=25, dy=-3.5 * lift, dz=0.5 * lift), kf(0.55, rx=6, rz=-4, dy=0.2 * lift),
                     kf(0.8, rx=-1.5, rz=1), kf(1.0)]
        T["slide_bolt"] = [kf(0), kf(0.6, dz=slide), kf(0.75, dz=0), kf(1.0)]
    elif clip_id == "holster":
        T["root"] = [kf(0), kf(0.2, rx=4, rz=-2, dy=0.2 * lift), kf(1.0, rx=-55, ry=8, rz=25, dy=-3.5 * lift, dz=0.5 * lift)]
    elif clip_id in ("fire", "fire_ads"):
        k = 0.55 if clip_id == "fire_ads" else 1.0
        T["root"] = [kf(0), kf(0.12, rx=recoil_rx * k, ry=1.2 * k, dz=kick * k), kf(0.35, rx=-1.2 * k, dz=-0.15 * kick * k),
                     kf(0.6, rx=0.4 * k), kf(1.0)]
        T["slide_bolt"] = [kf(0), kf(0.1, dz=slide), kf(0.3, dz=0), kf(1.0)]
        T["trigger"] = [kf(0), kf(0.06, rx=-22), kf(0.4, rx=-22), kf(0.65), kf(1.0)]
        if is_pump:
            T["pump"] = [kf(0), kf(0.45), kf(0.62, dz=0.6 * slide * 1.8), kf(0.82), kf(1.0)]
    elif clip_id == "ads_in":
        T["root"] = [kf(0), kf(0.6, rx=-1.0, dx=-0.9 * lift, dy=0.5 * lift, dz=0.4 * lift),
                     kf(1.0, dx=-lift, dy=0.55 * lift, dz=0.45 * lift)]
    elif clip_id == "ads_out":
        T["root"] = [kf(0, dx=-lift, dy=0.55 * lift, dz=0.45 * lift), kf(0.4, rx=1.0, dx=-0.1 * lift, dy=0.05 * lift), kf(1.0)]
    elif clip_id in ("reload", "reload_empty"):
        empty = clip_id == "reload_empty"
        # tilt -> mag out -> new mag in & seat (bump) -> (empty: slide release) -> return
        T["root"] = [kf(0), kf(0.15, rx=12, ry=-14, rz=30), kf(0.42, rx=14, ry=-12, rz=34),
                     kf(0.58, rx=17, ry=-12, rz=34, dy=0.012), kf(0.62, rx=13, ry=-12, rz=33),
                     kf(0.82 if empty else 0.78, rx=6, ry=-4, rz=10), kf(1.0)]
        # The magazine leaves along its own axis (mag bone head -> tail, fitted to the real magazine), so a raked
        # pistol magazine slides out of the grip instead of cutting through its side; it is then swapped for a new one
        # that goes back in along the same line and seats with a small bump.
        ax = _mag_axis(bones)

        def mk(t, d, side=0.0):
            return kf(t, dx=ax[0] * d + side, dy=ax[1] * d, dz=ax[2] * d)

        T["mag"] = [kf(0), kf(0.18), mk(0.32, mag_drop * 1.6), mk(0.33, mag_drop * 1.6, side=0.3 * mag_drop),
                    mk(0.42, mag_drop * 0.9), mk(0.55, 0.04 * mag_drop), kf(0.58), kf(1.0)]
        if empty:
            T["slide_bolt"] = [kf(0, dz=slide), kf(0.7, dz=slide), kf(0.74, dz=0), kf(1.0)]
        if is_pump:
            T["pump"] = [kf(0), kf(0.84), kf(0.9, dz=1.8 * slide), kf(0.96), kf(1.0)]
    elif clip_id == "inspect":
        T["root"] = [kf(0), kf(0.18, rx=8, ry=-35, rz=55, dx=-0.3 * lift, dy=0.4 * lift), kf(0.42, rx=8, ry=-38, rz=60, dx=-0.3 * lift, dy=0.4 * lift),
                     kf(0.58, rx=-6, ry=30, rz=-40, dx=0.2 * lift, dy=0.3 * lift), kf(0.72, rx=-6, ry=32, rz=-42, dx=0.2 * lift, dy=0.3 * lift),
                     kf(0.85, rx=4, ry=-8, rz=12), kf(1.0)]
        T["slide_bolt"] = [kf(0), kf(0.74), kf(0.78, dz=0.45 * slide), kf(0.84, dz=0.45 * slide), kf(0.88), kf(1.0)]
    elif clip_id == "walk":
        T["root"] = [kf(0), kf(0.25, rx=0.8, rz=1.2, dx=0.004, dy=-0.006), kf(0.5, dy=0.002),
                     kf(0.75, rx=0.8, rz=-1.2, dx=-0.004, dy=-0.006), kf(1.0)]
    elif clip_id == "sprint":
        T["root"] = [kf(0, rx=-18, ry=28, rz=30, dx=0.5 * lift, dy=-0.6 * lift), kf(0.25, rx=-15, ry=30, rz=34, dx=0.55 * lift, dy=-0.75 * lift),
                     kf(0.5, rx=-18, ry=28, rz=30, dx=0.5 * lift, dy=-0.6 * lift), kf(0.75, rx=-21, ry=26, rz=27, dx=0.45 * lift, dy=-0.75 * lift),
                     kf(1.0, rx=-18, ry=28, rz=30, dx=0.5 * lift, dy=-0.6 * lift)]
    elif clip_id == "melee":
        T["root"] = [kf(0), kf(0.3, rx=-10, ry=18, rz=-20, dx=0.3 * lift, dz=0.8 * lift), kf(0.45, rx=14, ry=-12, rz=35, dx=-0.6 * lift, dz=-1.6 * lift),
                     kf(0.6, rx=10, ry=-8, rz=28, dx=-0.5 * lift, dz=-1.2 * lift), kf(1.0)]
    elif clip_id == "dry_fire":
        T["root"] = [kf(0), kf(0.2, rx=0.6), kf(1.0)]
        T["trigger"] = [kf(0), kf(0.15, rx=-22), kf(0.45, rx=-22), kf(0.7), kf(1.0)]
        # the hammer only falls with the slide home: a slide locked back would block the trigger, so no click
        T["slide_bolt"] = [kf(0), kf(1.0)]
    elif clip_id == "pump_rack":
        T["root"] = [kf(0), kf(0.3, rx=3, rz=-6), kf(1.0)]
        target = "pump" if (is_pump and "pump" in names) else "slide_bolt"
        T[target] = [kf(0), kf(0.3, dz=1.8 * slide if target == "pump" else slide), kf(0.6), kf(1.0)]

    # Every clip keys every moving part: a bone a clip leaves out keeps its last pose in many players, so the magazine
    # would stay dropped after a reload or the slide stay back after a dry fire.
    for b in ("root", "barrel", "slide_bolt", "pump", "mag", "trigger"):
        if b in names and b not in T:
            T[b] = [kf(0), kf(1.0)]
    tracks = {b: k for b, k in T.items() if b in names}
    if loop:
        for keys in tracks.values():
            keys[-1] = {"t": round(dur, 4), "rot": list(keys[0]["rot"]), "pos": list(keys[0]["pos"])}
    return {"name": clip_id, "duration": dur, "fps": 30, "loop": loop, "tracks": tracks}
