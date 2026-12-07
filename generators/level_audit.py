"""Physical audit of a level, using the same collision rules as the game loader (cf_map.js):

* leaks: a player-sized circle walks out from the spawn. With the doors closed it must stay inside the
  rooms of the zones open at the start; with every door open it must stay inside the map's rooms. A path
  out means a gap in the walls (players walk out of the map, zombies walk in without using a window).
* overlaps: machines, props, doors and spawn points inside walls or inside each other, and zombie windows
  whose landing spot inside is blocked.

Every message names the place in metres so the Map Copilot (and its local AI) can fix it.
"""

from __future__ import annotations

import math
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

WALL_MIN_H = 2.2    # cf_map.js: walls block at least this high
BODY_LOW = 0.56     # anything lower is a step you walk onto (cf_map.js)
STEP = 0.55
PLAYER_R = 0.4
PLAYER_H = 1.8
CELL = 0.25
MAX_CELLS = 120_000

# model fit heights and fallback boxes, as cf_runtime.js builds them
FIT_H = {"perk": 2.0, "mystery_box": 0.9, "upgrade_machine": 2.2, "power_switch": 1.0, "door": 2.8}
FIT_MAX = {"perk": 1.4, "mystery_box": 2.0, "upgrade_machine": 2.0, "power_switch": 1.0}   # widest, as cf_runtime
DEFAULT_BOX = {"perk": (0.9, 2.0, 0.8), "mystery_box": (1.8, 0.8, 0.8), "upgrade_machine": (1.6, 1.4, 1.0),
               "ammo_crate": (0.9, 0.5, 0.6), "exit": (0.5, 1.1, 0.4)}
SOLID_ITEMS = set(DEFAULT_BOX)
NAMES = {"perk": "Perk machine", "mystery_box": "Mystery crate", "upgrade_machine": "Upgrade machine",
         "ammo_crate": "Ammo crate", "exit": "Exit", "asset": "Prop", "door": "Door", "player_spawn": "Player spawn"}


class Box:
    __slots__ = ("cx", "cz", "hx", "hz", "y0", "y1", "c", "s", "src", "kind")

    def __init__(self, cx, cz, ry, hx, hz, y0, y1, src=None, kind=""):
        self.cx, self.cz, self.hx, self.hz, self.y0, self.y1 = cx, cz, hx, hz, y0, y1
        self.c, self.s = math.cos(ry), math.sin(ry)
        self.src, self.kind = src, kind

    def local(self, x, z):
        dx, dz = x - self.cx, z - self.cz
        return dx * self.c - dz * self.s, dx * self.s + dz * self.c

    def dist(self, x, z):
        lx, lz = self.local(x, z)
        return math.hypot(max(abs(lx) - self.hx, 0.0), max(abs(lz) - self.hz, 0.0))

    def corners(self):
        out = []
        for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            lx, lz = sx * self.hx, sz * self.hz
            out.append((self.cx + lx * self.c + lz * self.s, self.cz - lx * self.s + lz * self.c))
        return out


def _overlap_2d(a: Box, b: Box, shrink: float = 0.05) -> bool:
    """Separating-axis test of two rotated rectangles, each shrunk a little (touching is fine)."""
    for box in (a, b):
        for ax, az in ((box.c, -box.s), (box.s, box.c)):
            def proj(o: Box):
                cs = [cx * ax + cz * az for cx, cz in o.corners()]
                return min(cs), max(cs)
            a0, a1 = proj(a)
            b0, b1 = proj(b)
            if a1 - shrink <= b0 or b1 - shrink <= a0:
                return False
    return True


@lru_cache(maxsize=256)
def _glb_bounds(path: str, mtime: float) -> Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]]:
    try:
        from .rig_3d import read_glb_geometry
        _, _, bmin, bmax = read_glb_geometry(Path(path))
        return tuple(float(v) for v in bmin), tuple(float(v) for v in bmax)
    except Exception:
        return None


def _model_box(url: str, fit_h: float, scale=(1.0, 1.0, 1.0), fit_max: float = 0.0) -> Optional[Tuple[float, float, float, float, float]]:
    """(centre x, centre z, half x, half z, height) of a library model as the game shows it."""
    if not url:
        return None
    try:
        from .level_studio import resolve_asset_url
        from .security import get_output_dir
        p = resolve_asset_url(url, get_output_dir())
    except Exception:
        p = None
    if not p:
        return None
    b = _glb_bounds(str(p), p.stat().st_mtime)
    if not b:
        return None
    (x0, y0, z0), (x1, y1, z1) = b
    s = fit_h / max(0.01, y1 - y0) if fit_h > 0 else 1.0
    if fit_h > 0 and fit_max > 0:     # as cf_runtime makeAsset: never wider than fit_max across the ground
        s = min(s, fit_max / max(0.01, x1 - x0, z1 - z0))
    sx, sy, sz = (abs(v) for v in scale)
    if fit_h > 0:                      # cf_runtime centres fitted models on their pivot
        return (0.0, 0.0, (x1 - x0) / 2 * s * sx, (z1 - z0) / 2 * s * sz, (y1 - y0) * s * sy)
    return ((x0 + x1) / 2 * s * sx, (z0 + z1) / 2 * s * sz, (x1 - x0) / 2 * s * sx, (z1 - z0) / 2 * s * sz, (y1 - y0) * s * sy)


def _boxes(lv: Dict[str, Any]) -> Tuple[List[Box], List[Box], List[Box]]:
    """(solid scenery boxes, door boxes, solid item/prop boxes)"""
    walls, doors, items = [], [], []
    for o in lv.get("objects") or []:
        t = o.get("type")
        p = o.get("pos") or [0, 0, 0]
        ry = (o.get("rot") or [0, 0, 0])[1] or 0.0
        if t == "brush":
            if o.get("solid") is False or o.get("shape") in ("stairs", "ramp"):
                continue
            w, h, d = (abs(v) for v in (o.get("scale") or [1, 1, 1]))
            if o.get("shape") == "wall" and o.get("part") != "lintel":   # a lintel keeps its height
                h = max(h, WALL_MIN_H)   # as the game: walls block at least this high, so jumps never clear them
            walls.append(Box(p[0], p[2], ry, w / 2, d / 2, p[1], p[1] + h, o, "brush"))
        elif t == "door":
            doors.append(Box(p[0], p[2], ry, (o.get("width") or 2.4) / 2, (o.get("depth") or 0.3) / 2 + 0.05,
                             p[1], p[1] + (o.get("height") or 2.8), o, "door"))
        elif t in SOLID_ITEMS or t == "asset":
            if o.get("solid") is False:
                continue
            if t == "asset":
                mb = _model_box(o.get("glb") or "", float(o.get("fit_height") or 0), o.get("scale") or (1, 1, 1))
            else:
                mb = _model_box(o.get("asset_glb") or "", FIT_H.get(t, 0), fit_max=FIT_MAX.get(t, 0))
            if mb is None:
                if t == "asset":
                    continue
                w, h, d = DEFAULT_BOX[t]
                mb = (0.0, 0.0, w / 2, d / 2, h)
            lcx, lcz, hx, hz, h = mb
            if max(hx, hz) < 0.2 or h < 0.25:
                continue
            c, s = math.cos(ry), math.sin(ry)
            items.append(Box(p[0] + lcx * c + lcz * s, p[2] - lcx * s + lcz * c, ry, hx, hz, p[1], p[1] + h, o, t))
    return walls, doors, items


def _blocking(boxes: List[Box], feet: float) -> List[Box]:
    return [b for b in boxes if not (b.y1 <= feet + BODY_LOW or b.y0 >= feet + PLAYER_H)]


def _room_rects(lv, zones: Optional[set], floor_y: float) -> List[Tuple[float, float, float, float]]:
    out = []
    for r in lv.get("rooms") or []:
        if abs(float(r.get("floor_y", 0)) - floor_y) > 0.3:
            continue
        if zones is not None and r.get("zone") not in zones:
            continue
        out.append((r["x"] - r["w"] / 2, r["x"] + r["w"] / 2, r["z"] - r["d"] / 2, r["z"] + r["d"] / 2))
    return out


def _inside(rects, x, z, margin=0.35) -> bool:
    return any(x0 - margin <= x <= x1 + margin and z0 - margin <= z <= z1 + margin for x0, x1, z0, z1 in rects)


def _flood(start: Tuple[float, float], blockers: List[Box], bounds, allowed: Callable[[float, float], bool]):
    """Breadth-first walk of a player circle on a CELL grid. Returns the first cell outside `allowed` that is
    reachable, with the last allowed cell before it, or None."""
    x0, x1, z0, z1 = bounds
    nx, nz = int((x1 - x0) / CELL) + 1, int((z1 - z0) / CELL) + 1
    if nx * nz > MAX_CELLS:
        return None

    def free(i, j):
        x, z = x0 + i * CELL, z0 + j * CELL
        return all(b.dist(x, z) >= PLAYER_R - 0.02 for b in blockers)

    si, sj = int(round((start[0] - x0) / CELL)), int(round((start[1] - z0) / CELL))
    if not (0 <= si < nx and 0 <= sj < nz) or not free(si, sj):
        return None
    seen = {(si, sj): None}
    q = deque([(si, sj)])
    while q:
        i, j = q.popleft()
        x, z = x0 + i * CELL, z0 + j * CELL
        if not allowed(x, z):
            prev = seen[(i, j)]
            px, pz = (x0 + prev[0] * CELL, z0 + prev[1] * CELL) if prev else (x, z)
            return (round(x, 2), round(z, 2)), (round(px, 2), round(pz, 2))
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            k = (i + di, j + dj)
            if k in seen or not (0 <= k[0] < nx and 0 <= k[1] < nz):
                continue
            if free(*k):
                seen[k] = (i, j)
                q.append(k)
    return None


def _near_wall_text(lv, x, z) -> str:
    best, bd = None, 99.0
    for r in lv.get("rooms") or []:
        for side, d in (("west", abs(x - (r["x"] - r["w"] / 2))), ("east", abs(x - (r["x"] + r["w"] / 2))),
                        ("north", abs(z - (r["z"] - r["d"] / 2))), ("south", abs(z - (r["z"] + r["d"] / 2)))):
            if d < bd:
                best, bd = (r.get("id"), side), d
    return f" (the {best[1]} wall of room '{best[0]}')" if best and bd < 1.2 else ""


def check_leaks(lv: Dict[str, Any], add) -> None:
    rooms = lv.get("rooms") or []
    spawns = [o for o in lv.get("objects") or [] if o.get("type") == "player_spawn"]
    if not rooms or not spawns:
        return
    sp = spawns[0]["pos"]
    feet = float(sp[1])
    walls, doors, items = _boxes(lv)
    xs = [r["x"] - r["w"] / 2 for r in rooms] + [r["x"] + r["w"] / 2 for r in rooms]
    zs = [r["z"] - r["d"] / 2 for r in rooms] + [r["z"] + r["d"] / 2 for r in rooms]
    bounds = (min(xs) - 2.0, max(xs) + 2.0, min(zs) - 2.0, max(zs) + 2.0)
    active = {z.get("id") for z in lv.get("zones") or [] if z.get("active_at_start")}
    is_zombies = lv.get("mode", "zombies") == "zombies"

    # 1) doors closed: the start area must be sealed (except through windows, which zombies climb)
    start_rects = _room_rects(lv, active, feet)
    if start_rects:
        hit = _flood((sp[0], sp[2]), _blocking(walls + doors + items, feet), bounds, lambda x, z: _inside(start_rects, x, z))
        if hit:
            (ox, oz), (ix, iz) = hit
            add("error" if is_zombies else "warning",
                f"Gap in the walls: a player can walk out of the start area without buying a door, from ({ix:g}, {iz:g}) "
                f"to ({ox:g}, {oz:g}){_near_wall_text(lv, ix, iz)}. Close it with a wall (add_brush shape wall) or put "
                f"a door in it; zombies also walk in through such gaps.")
            return
    # 2) every door open: nobody may leave the map's rooms
    roomed = {r.get("zone") for r in rooms}
    if any(o.get("type") == "door" and o.get("opens_zone") and o.get("opens_zone") not in roomed for o in lv.get("objects") or []):
        return   # a door opens onto open ground (an outdoor zone with no room): leaving the rooms is the design
    all_rects = _room_rects(lv, None, feet)
    hit = _flood((sp[0], sp[2]), _blocking(walls + items, feet), bounds, lambda x, z: _inside(all_rects, x, z))
    if hit:
        (ox, oz), (ix, iz) = hit
        add("error" if is_zombies else "warning",
            f"Gap in the outer walls: with the doors open a player can walk out of the map from ({ix:g}, {iz:g}) to "
            f"({ox:g}, {oz:g}){_near_wall_text(lv, ix, iz)}. Close it with a wall or a fence.")


def check_overlaps(lv: Dict[str, Any], add) -> None:
    walls, doors, items = _boxes(lv)
    solid_walls = [w for w in walls if w.src.get("shape") != "floor" and (w.y1 - w.y0) > BODY_LOW]

    def label(b: Box) -> str:
        o = b.src
        name = NAMES.get(b.kind, b.kind)
        extra = o.get("perk") or o.get("name") or o.get("label") or ""
        return f"{name}{' ' + str(extra)[:30] if extra else ''} at ({o['pos'][0]:g}, {o['pos'][2]:g})"

    def yhit(a: Box, b: Box) -> bool:
        return a.y0 < b.y1 - 0.05 and b.y0 < a.y1 - 0.05

    reported = set()
    for it in items:
        for w in solid_walls:
            if yhit(it, w) and _overlap_2d(it, w, 0.08):
                add("error", f"{label(it)} is inside a wall: move it at least "
                             f"{max(it.hx, it.hz) + 0.2:.1f} m from the wall centre, into the room.", it.src["id"])
                reported.add(it.src["id"])
                break
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a.src["id"] in reported or b.src["id"] in reported:
                continue
            if yhit(a, b) and _overlap_2d(a, b, 0.05):
                add("error", f"{label(a)} overlaps {label(b)}: move one of them so they stand apart.", a.src["id"])
                reported.add(a.src["id"])
    for d in doors:
        for it in items:
            if yhit(d, it) and _overlap_2d(d, it, 0.05) and it.src["id"] not in reported:
                add("error", f"{label(it)} blocks the door '{d.src.get('label') or d.src['id']}': keep 1 m clear in front of doors.",
                    it.src["id"])
                reported.add(it.src["id"])
    # zombie windows must have a clear landing spot inside, and the player spawn must be free
    for o in lv.get("objects") or []:
        t = o.get("type")
        if t not in ("zombie_spawner", "player_spawn"):
            continue
        p = o.get("pos") or [0, 0, 0]
        ry = (o.get("rot") or [0, 0, 0])[1] or 0.0
        if t == "zombie_spawner":
            x, z = p[0] + math.sin(ry) * 0.9, p[2] + math.cos(ry) * 0.9
            r, what = 0.5, "Zombie window"
            # the side zombies come from must be outside the map, not another playable room
            bx, bz = p[0] - math.sin(ry) * 0.9, p[2] - math.cos(ry) * 0.9
            inside = next((rm for rm in lv.get("rooms") or [] if abs(bx - rm["x"]) < rm["w"] / 2 - 0.1
                           and abs(bz - rm["z"]) < rm["d"] / 2 - 0.1
                           and rm.get("floor_y", 0) - 0.5 <= p[1] <= rm.get("floor_y", 0) + 0.5), None)
            if inside:
                add("error", f"Zombie window at ({p[0]:g}, {p[2]:g}) is in a wall between two rooms: zombies would come "
                             f"out of room '{inside['id']}'. Put zombie windows only in OUTSIDE walls (walls with no "
                             "room behind them) and face them into the room.", o["id"])
        else:
            x, z, r, what = p[0], p[2], PLAYER_R, "Player spawn"
        for b in _blocking(walls + items + doors, float(p[1])):
            if b.src is o:
                continue
            if b.dist(x, z) < r - 0.05:
                blocker = label(b) if b.kind != "brush" else f"a {b.src.get('shape', 'wall')}"
                fix = ("turn the window to face into the room or move what is in front of it" if t == "zombie_spawner"
                       else "move the spawn into open floor")
                add("error", f"{what} at ({p[0]:g}, {p[2]:g}) is blocked by {blocker}: {fix}.", o["id"])
                break


def _spans_opening(objs, w) -> bool:
    """True if wall brush w rests on walls at its ends (a lintel over a door or window)."""
    p, sc = w["pos"], [abs(v) for v in w["scale"]]
    ry = (w.get("rot") or [0, 0, 0])[1] or 0.0
    c, s = math.cos(ry), math.sin(ry)
    for o in objs:
        if o is w or o.get("type") != "brush" or o.get("shape") != "wall":
            continue
        q, qs = o["pos"], [abs(v) for v in o["scale"]]
        if not (q[1] <= p[1] + 0.05 and q[1] + qs[1] >= p[1] + 0.1):
            continue
        dx, dz = q[0] - p[0], q[2] - p[2]
        along, across = dx * c - dz * s, dx * s + dz * c
        if abs(across) < 0.4 and abs(along) <= (sc[0] + qs[0]) / 2 + 0.3:
            return True
    return False


def check_floating(lv: Dict[str, Any], add) -> None:
    """Free-standing brushes (walls, rails, boxes, pillars added by hand) must stand on something."""
    from .level_studio import _on_surface
    objs = lv.get("objects") or []
    for o in objs:
        if o.get("type") != "brush" or o.get("room") or o.get("part") or o.get("shape") in ("floor", "stairs", "ramp"):
            continue
        p = o.get("pos") or [0, 0, 0]
        if p[1] <= 0.05 or _on_surface(objs, p[0], p[2], p[1], o):
            continue
        if o.get("shape") == "wall" and _spans_opening(objs, o):
            continue   # a lintel over a doorway, held by the walls at its ends
        add("error", f"A {o.get('shape', 'brush')} at ({p[0]:g}, {p[2]:g}) floats {p[1]:g} m up with nothing under it: "
                     f"brush y is its bottom, so set y to the floor it stands on (0 on the ground floor).", o["id"])


def check_wall_overlaps(lv: Dict[str, Any], add) -> None:
    """Two parallel walls in the same place flicker (z-fighting) and look broken."""
    walls = [o for o in lv.get("objects") or [] if o.get("type") == "brush" and o.get("shape") == "wall"]
    done = 0
    for i, a in enumerate(walls):
        for b in walls[i + 1:]:
            ra, rb = (a.get("rot") or [0, 0, 0])[1] or 0.0, (b.get("rot") or [0, 0, 0])[1] or 0.0
            if abs(math.sin(ra - rb)) > 0.05:
                continue   # corners and T-junctions are fine
            pa, pb = a["pos"], b["pos"]
            sa, sb = [abs(v) for v in a["scale"]], [abs(v) for v in b["scale"]]
            if not (pa[1] < pb[1] + sb[1] - 0.05 and pb[1] < pa[1] + sa[1] - 0.05):
                continue
            c, s = math.cos(ra), math.sin(ra)
            dx, dz = pb[0] - pa[0], pb[2] - pa[2]
            along, across = dx * c - dz * s, dx * s + dz * c
            ov_along = (sa[0] + sb[0]) / 2 - abs(along)
            ov_across = (sa[2] + sb[2]) / 2 - abs(across)
            if ov_along > 0.4 and ov_across > 0.05:
                add("warning", f"Two walls overlap at ({pb[0]:g}, {pb[2]:g}) over {ov_along:.1f} m: delete one (they flicker).", b["id"])
                done += 1
                if done >= 6:
                    return



def _walkable_at(lv: Dict[str, Any], x: float, z: float, y: float, tol: float = 0.45) -> bool:
    """Is there something to stand on at (x, z) about height y: the ground plane, a floor, stairs or a ramp top."""
    st = lv.get("settings") or {}
    gs = float(st.get("ground_size") or 0)
    if abs(y) <= tol and gs > 0 and abs(x) <= gs / 2 and abs(z) <= gs / 2:
        return True
    for o in lv.get("objects") or []:
        if o.get("type") != "brush" or o.get("shape") not in ("floor", "box", "stairs", "ramp", "platform"):
            continue
        if o.get("shape") == "box" and not o.get("walkable"):
            continue
        p = o.get("pos") or [0, 0, 0]
        w, h, d = (abs(v) for v in (o.get("scale") or [1, 1, 1]))
        b = Box(p[0], p[2], (o.get("rot") or [0, 0, 0])[1] or 0.0, w / 2, d / 2, p[1], p[1] + h)
        if b.dist(x, z) <= 0.05 and (o.get("shape") in ("stairs", "ramp") or abs(p[1] + h - y) <= tol):
            return True
    return False


def _visual_walls(lv: Dict[str, Any]) -> List[Box]:
    """Wall and box brushes at their real height (collision raises every wall to WALL_MIN_H, so a 0.8 m sill
    would look like it fills a window)."""
    out = []
    for o in lv.get("objects") or []:
        if o.get("type") != "brush" or o.get("shape") not in ("wall", "box") or o.get("solid") is False:
            continue
        p = o.get("pos") or [0, 0, 0]
        w, h, d = (abs(v) for v in (o.get("scale") or [1, 1, 1]))
        out.append(Box(p[0], p[2], (o.get("rot") or [0, 0, 0])[1] or 0.0, w / 2, d / 2, p[1], p[1] + h, o, "brush"))
    return out


def _solid_at(boxes: List[Box], x: float, z: float, y: float, tol: float = 0.02) -> bool:
    return any(b.dist(x, z) <= tol and b.y0 - 0.01 <= y <= b.y1 + 0.01 for b in boxes)


def check_spawners(lv: Dict[str, Any], add) -> None:
    """Every zombie window must be a real window (a sill in the wall at that spot) and zombies must have ground to
    stand on outside it. A window that was deleted but kept its spawner, or a first-floor window above thin air,
    breaks the round: zombies wait outside forever or climb in through solid wall."""
    objs = lv.get("objects") or []
    sills = [o for o in objs if o.get("type") == "brush" and o.get("part") == "sill"]
    for sp in (o for o in objs if o.get("type") == "zombie_spawner"):
        p = sp.get("pos") or [0, 0, 0]
        ry = (sp.get("rot") or [0, 0, 0])[1] or 0.0
        fx, fz = math.sin(ry), math.cos(ry)
        near = [q for q in sills if math.hypot(q["pos"][0] - p[0], q["pos"][2] - p[2]) <= 0.6
                and abs(q["pos"][1] - p[1]) <= 0.3]
        vis = _visual_walls(lv)
        ax, az = math.cos(ry), -math.sin(ry)   # along the wall
        blocked = any(_solid_at(vis, p[0] + ax * t, p[2] + az * t, float(p[1]) + 1.2, 0.05) for t in (-0.3, 0.0, 0.3))
        if not near and blocked:
            add("error", f"Zombie window at ({p[0]:g}, {p[2]:g}) has no window in the wall (no sill there), so zombies "
                         f"climb through a solid wall or a gap. Move it to the middle of a window, or delete it "
                         f"[id {sp.get('id')}].", sp.get("id", ""))
        out = float(sp.get("outside") or 3)
        ox, oz = p[0] - fx * out, p[2] - fz * out
        if not _walkable_at(lv, ox, oz, float(p[1])):
            add("error", f"Zombies arrive in mid-air outside the window at ({p[0]:g}, {p[1]:g}, {p[2]:g}): there is no "
                         f"ground at ({ox:g}, {oz:g}) at height {p[1]:g}. Upper-floor windows need a roof, balcony or "
                         f"ramp outside; otherwise put the window on the ground floor [id {sp.get('id')}].", sp.get("id", ""))


def check_wall_mounts(lv: Dict[str, Any], add) -> None:
    """Wall weapons and power switches hang on a wall: there must be solid wall right behind them at their height
    (not a window, door or gap)."""
    walls = _visual_walls(lv)
    for o in lv.get("objects") or []:
        if o.get("type") not in ("wall_buy", "power_switch"):
            continue
        p = o.get("pos") or [0, 0, 0]
        ry = (o.get("rot") or [0, 0, 0])[1] or 0.0
        fx, fz = math.sin(ry), math.cos(ry)
        bx, bz, y = p[0] - fx * 0.3, p[2] - fz * 0.3, float(p[1])
        ok = any(b.dist(bx, bz) <= 0.12 and b.y0 - 0.05 <= y <= b.y1 + 0.05 for b in walls)
        if not ok:
            what = "Wall weapon" if o.get("type") == "wall_buy" else "Power switch"
            add("error", f"{what} at ({p[0]:g}, {p[1]:g}, {p[2]:g}) hangs in the air: there is no solid wall behind "
                         f"it (it is in a window, door or gap). Move it onto a full wall piece [id {o.get('id')}].",
                o.get("id", ""))


def check_wall_slits(lv: Dict[str, Any], add) -> None:
    """Thin gaps between wall pieces on the same wall line: too narrow to walk through, but you see outside
    through them and they look broken. Usually left over after moving or deleting a window."""
    _, doors, _ = _boxes(lv)
    walls = _visual_walls(lv)
    pieces = [b for b in walls if (b.src or {}).get("shape") == "wall"]
    groups: Dict[Tuple, List[Box]] = {}
    for b in pieces:
        ang = round(math.atan2(b.s, b.c) % math.pi, 2)
        horiz = abs(math.sin(ang)) < 0.5          # wall runs along x
        perp = b.cz if horiz else b.cx
        groups.setdefault((horiz, round(perp * 4) / 4, round(b.y0, 1)), []).append(b)
    reported = 0
    for (horiz, perp, y0), bs in groups.items():
        spans = sorted(((b.cx if horiz else b.cz) - max(b.hx, b.hz), (b.cx if horiz else b.cz) + max(b.hx, b.hz)) for b in bs)
        merged = [list(spans[0])]
        for a, c in spans[1:]:
            if a <= merged[-1][1] + 0.01:
                merged[-1][1] = max(merged[-1][1], c)
            else:
                merged.append([a, c])
        y = y0 + 1.2
        for (a0, a1), (b0, b1) in zip(merged, merged[1:]):
            if not (0.03 < b0 - a1 < 1.7):
                continue
            # walk the gap in 5 cm steps and collect the stretches nothing covers (a pillar can split one gap)
            runs, cur = [], None
            n = max(2, int((b0 - a1) / 0.05))
            for k in range(n + 1):
                t = a1 + (b0 - a1) * k / n
                x, z = (t, perp) if horiz else (perp, t)
                free = not _solid_at(walls + doors, x, z, y, 0.03)
                if free and cur is None:
                    cur = [t, t]
                elif free:
                    cur[1] = t
                elif cur is not None:
                    runs.append(cur)
                    cur = None
            if cur is not None:
                runs.append(cur)
            for r0, r1 in runs:
                w = r1 - r0 + 0.05
                if not (0.03 < w < 0.75):
                    continue
                mid = (r0 + r1) / 2
                x, z = (mid, perp) if horiz else (perp, mid)
                add("warning", f"Slit in the wall at ({x:g}, {z:g}): a {w:.2f} m gap between wall pieces that you can "
                               f"see through. Stretch a neighbouring wall piece over it or add a small wall piece.")
                reported += 1
                if reported >= 6:
                    return


def check_upper_floor_edges(lv: Dict[str, Any], add) -> None:
    """Upper floors (a loft, a first floor) must not have an opening in their outer walls that drops a player
    off the map. Only the start floor was checked before, so a loft doorway to nowhere passed."""
    rooms = lv.get("rooms") or []
    levels = sorted({round(float(r.get("floor_y", 0)), 2) for r in rooms if float(r.get("floor_y", 0)) > 0.5})
    if not levels:
        return
    walls, doors, items = _boxes(lv)
    xs = [r["x"] - r["w"] / 2 for r in rooms] + [r["x"] + r["w"] / 2 for r in rooms]
    zs = [r["z"] - r["d"] / 2 for r in rooms] + [r["z"] + r["d"] / 2 for r in rooms]
    bounds = (min(xs) - 2.0, max(xs) + 2.0, min(zs) - 2.0, max(zs) + 2.0)
    for fy in levels:
        rects = _room_rects(lv, None, fy)
        start = None
        for r in rooms:
            if abs(float(r.get("floor_y", 0)) - fy) > 0.3:
                continue
            for fxr in (0.25, 0.75, 0.5):
                for fzr in (0.25, 0.75, 0.5):
                    x = r["x"] - r["w"] / 2 + r["w"] * fxr
                    z = r["z"] - r["d"] / 2 + r["d"] * fzr
                    if _walkable_at(lv, x, z, fy, tol=0.3) and all(
                            b.dist(x, z) >= PLAYER_R + 0.05 for b in _blocking(walls + items, fy)):
                        start = (x, z)
                        break
                if start:
                    break
            if start:
                break
        if not start:
            continue
        hit = _flood(start, _blocking(walls + items, fy), bounds, lambda x, z: _inside(rects, x, z))
        if hit:
            (ox, oz), (ix, iz) = hit
            add("error", f"Opening in an upper-floor wall (floor at {fy:g} m): a player walks off the edge from "
                         f"({ix:g}, {iz:g}) to ({ox:g}, {oz:g}){_near_wall_text(lv, ix, iz)} and drops out of the map. "
                         f"Close it with a wall piece, or build the balcony/room it should lead to.")


def push_out_of_walls(lv: Dict[str, Any], obj: Dict[str, Any], max_move: float = 1.6) -> float:
    """Slide a just-placed solid item or prop out of any wall it sits in, straight away from each wall face (corners
    get both). Returns how far it moved (0 if it was clear); raises ValueError if it cannot be cleared within
    max_move. Used by the Copilot so 'against the wall' placements stand beside the wall, not inside it."""
    x0, z0 = obj["pos"][0], obj["pos"][2]
    for _ in range(6):
        walls, _doors, items = _boxes(lv)
        me = next((b for b in items if b.src is obj), None)
        if me is None:
            return 0.0
        hit = [w for w in _blocking(walls, me.y0) if w.y0 < me.y1 and _overlap_2d(me, w, 0.0)]
        if not hit:
            break
        w = hit[0]
        ax, az = ((w.c, -w.s) if w.hx < w.hz else (w.s, w.c))
        thin = min(w.hx, w.hz)
        reach = me.hx * abs(ax * me.c - az * me.s) + me.hz * abs(ax * me.s + az * me.c)
        d = (me.cx - w.cx) * ax + (me.cz - w.cz) * az
        side = 1.0 if d > 0.01 else -1.0 if d < -0.01 else 0.0
        if side == 0.0:      # dead centre on the wall: go towards the room the item belongs to
            rm = next((r for r in lv.get("rooms") or [] if abs(x0 - r["x"]) <= r["w"] / 2 + 0.3 and abs(z0 - r["z"]) <= r["d"] / 2 + 0.3), None)
            side = 1.0 if rm is None or (rm["x"] - w.cx) * ax + (rm["z"] - w.cz) * az >= 0 else -1.0
        move = thin + reach - abs(d) + 0.03
        obj["pos"][0] = round(obj["pos"][0] + ax * side * move, 3)
        obj["pos"][2] = round(obj["pos"][2] + az * side * move, 3)
    moved = math.hypot(obj["pos"][0] - x0, obj["pos"][2] - z0)
    if moved > max_move or any(_overlap_2d(b, w, 0.0) for b in _boxes(lv)[2] if b.src is obj
                               for w in _blocking(_boxes(lv)[0], b.y0) if w.y0 < b.y1):
        obj["pos"][0], obj["pos"][2] = x0, z0
        raise ValueError(f"it is inside a wall at ({x0:g}, {z0:g}) and there is no room beside the wall; pick open floor")
    return moved


def audit_level(lv: Dict[str, Any], add) -> None:
    for fn in (check_floating, check_wall_overlaps, check_spawners, check_wall_mounts, check_wall_slits,
               check_upper_floor_edges):
        try:
            fn(lv, add)
        except Exception as exc:
            add("warning", f"{fn.__name__} skipped: {exc}")
    try:
        check_overlaps(lv, add)
    except Exception as exc:   # an audit must never break saving or the editor
        add("warning", f"Overlap check skipped: {exc}")
    try:
        check_leaks(lv, add)
    except Exception as exc:
        add("warning", f"Wall gap check skipped: {exc}")
