"""Map Maker Copilot: lets the user's local AI answer Map Maker questions and build or edit levels.

The AI replies in plain text plus <map_action>{...}</map_action> blocks. Each action is a high-level
building tool (rooms, doors, windows, stairs, models, lighting...) that edits the level JSON on disk, so
the model never has to hand-write hundreds of raw objects. Lessons the AI got wrong before live in
skills/map_maker_lessons.md and are sent with every request.
"""
from __future__ import annotations

import copy
import json
import math
import random
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import level_studio as L
from . import level_audit as A
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
LESSONS_FILE = BASE_DIR / "skills" / "map_maker_lessons.md"

SIDES = ("north", "south", "east", "west")
WALL_T = 0.3

# --------------------------------------------------------------------------------------------
# Manual sent to the AI (kept short: local models get a small prompt budget)
# --------------------------------------------------------------------------------------------

MAP_MANUAL = """You are the Map Maker Copilot inside CodeForge Studio, the one-stop shop for game assets and levels of any genre. You help the user build and edit levels and answer questions about the Map Maker. Levels have a mode: zombies (wave survival with doors, windows, perks) or explore (any other game: no zombies; use it for adventure, shooter, horror, showcase or hub levels).

## Answering questions
Map Maker screen: top bar has New, Save (Ctrl+S), Save as, Delete, Play (F5), Export game, Help. Left tabs: Assets (library models; click one then click in the 3D view to drop it, Shift keeps placing, Esc stops; Generate makes a new model with the AI), Build (walls, floors, ramps, stairs, quick room), Gameplay (spawn, zombie windows, doors, wall weapons, perks, crate, power, lights, traps), Objects (list), Copilot (this chat). Select an object to move (W), rotate (E), size (R) or type values on the right; with nothing selected the right panel edits sky, fog, light, round rules, zones, weapons and enemy types. Undo Ctrl+Z, duplicate Ctrl+D, Delete key removes. Export game offers two choices: 'A playable game' writes a standalone game folder (PLAY.bat), and 'A map for my own game' adds the map to an existing three.js game folder (codeforge/maps/<name>/map.json plus the cf_map.js loader that gives the game floors, walls, enemy path finding, spawns, doors and machines; see codeforge/README.md there). DEADLINE plays such a map with index.html?map=<name> or by setting codeforge_map in its level.json.
Rules of a working zombies-mode map: a player_spawn; zombie windows in a zone that is open at start; every other zone opened by a buyable door; weapons and enemies with models from the library (enemies need walk, attack, death clips).

## Building: emit actions
To change the map, put one JSON object per <map_action></map_action> tag. They run in order, then the map is saved and checked. Units are meters. Y is up, floor is y=0. +X is east, -X west, -Z north, +Z south. Angles are degrees (rot 0 faces north/-Z... use the room tools so you rarely need rot). Keep rooms 6-16 m wide, walls 3.2-4 m high, doors 2.4 m wide, windows 1.6 m wide. Leave 1 m clear in front of doors, windows and stairs.

Actions (args shown with defaults):
- {"action":"new_map","name":"blackwater","template":"empty"}  templates: empty, starter, auto, arena, explore. auto also takes "rooms":4,"theme":"farm".
- {"action":"add_zone","id":"loft","name":"Grain Loft","open_at_start":false}
- {"action":"add_room","id":"mill","x":0,"z":0,"w":12,"d":10,"h":3.6,"floor_y":0,"zone":"start","ceiling":true,"wall_texture":"plaster","floor_texture":"planks","wall_color":"#6b6258","floor_color":"#3f3a33","floor_hole":null}
   Builds floor + 4 walls (+ ceiling) centred on x,z. Outdoor yard: "ceiling":false with a low h (0.8-1.6) makes a fenced area. Walls already standing on a side are shared, not doubled. Rooms that touch must share an edge exactly (x +- w/2, z +- d/2). An upper room uses floor_y (e.g. 3.6) and floor_hole {"x":..,"z":..,"w":..,"d":..} where stairs come up; never give the room below a ceiling there.
- {"action":"paint_room","room":"mill","wall_texture":"plaster","floor_texture":"planks","ceiling_texture":"","wall_color":"#ffffff"}  retextures a room that already exists (texture = words from a library texture name).
- {"action":"add_door","room":"mill","side":"east","offset":0,"cost":750,"opens_zone":"boathouse","label":"Clear the debris","model":"debris"}  cost 0 + no opens_zone = open archway. offset is meters from the middle of that wall (+ is east on north/south walls, + is north on east/west walls).
- {"action":"add_door","x":0,"z":3.5,"y":0,"rot":0,"width":2,"cost":1250,"opens_zone":"loft","label":"Clear the stairs"}  a free-standing door/debris pile (no wall needed), e.g. across the foot of stairs to gate an upper floor. rot 0 = facing south/north, 90 = facing east/west.
- {"action":"delete","ids":["o1a2b3"]} or {"action":"delete","type":"zombie_spawner","near":{"x":3,"z":-5,"r":1.5}}  ids come from key_objects in the current map; never invent ids.
- {"action":"move","id":"o1a2b3","room":"mill","side":"east","offset":1}  moves a wall weapon/power switch to another wall spot; other objects: {"action":"move","id":"o1a2b3","x":2,"z":-1}. To fix a misplaced object MOVE it, never add a second copy; deleting a zombie window also seals its hole, so to turn or shift one use move.
- {"action":"add_window","room":"mill","side":"north","offset":-3}  cuts a window with a zombie spawner outside it (zone = room zone).
- {"action":"add_stairs","to_room":"loft","direction":"north"}  EASIEST: stairs up into that upper room's floor hole, placed and sized by the tool (direction = way you walk going up; optional).
- {"action":"add_stairs","x":4,"z":2,"from_y":0,"to_y":3.6,"width":1.6,"length":5,"direction":"north","zone":"start"}  manual: x,z = the bottom step. Refused if the top would not land on a floor.
- {"action":"add_brush","shape":"box","x":0,"y":0,"z":0,"w":1,"h":1,"d":1,"rot":0,"color":"#6e6250","texture":"","zone":"start","walkable":false}  shapes: box, wall, floor, ramp, stairs, cylinder, pillar. y is the BOTTOM of the brush (0 = standing on the ground floor), never its centre. Nothing may float or sit inside a wall or another object.
- {"action":"add","type":"wall_buy","room":"mill","side":"south","offset":2,"weapon":"smg"}  wall-mounted types (wall_buy, power_switch) go on a room wall. Other types use x,z: {"action":"add","type":"perk","x":3,"z":-2,"rot":90,"perk":"quick_hands"}
   types: player_spawn, zombie_spawner, door, wall_buy, perk (iron_hide, quick_hands, fleet_foot, rapid_fire, second_wind), mystery_box, power_switch, upgrade_machine, trap, light (color, intensity, range, flicker), ammo_crate, exit, sound (audio).
- {"action":"place_model","model":"sandbag","x":-8,"z":6,"rot":30,"height":1.0,"solid":true}  model = words from a library model name; height = scale it to this height (0 keeps size).
- {"action":"scatter_models","model":"grain sacks","room":"mill","count":3,"height":1.0}
- {"action":"set_weapon_model","weapon":"pistol","model":"pistol"} / {"action":"set_enemy_model","enemy":"walker","model":"zombie"}
- {"action":"set_lighting","preset":"night"}  presets: night, stormy_night, dusk, fog, day; or fields sky_top, fog_color, fog_density, ambient, sun_intensity, ground_texture, ground_color.
- {"action":"set_rules","start_points":500,"start_weapon":"pistol"}
- {"action":"delete","room":"mill"} or {"ids":[...]} or {"type":"light"} or {"near":{"x":0,"z":0,"r":2}}
- {"action":"generate_asset","prompt":"rusty oil barrel","engine":"tiel"}  makes a new library model with the AI (slow: 1-3 min each).
- {"action":"validate"}
Build in steps: zones, rooms, doors and windows, stairs, gameplay, models, lighting. After building, say in one or two sentences what you did. If the user only asks a question, answer it in plain words with the clicks in the Map Maker (tab, button, panel), never action JSON, emit no actions, and offer to do it for them.
"""

LIGHTING_PRESETS: Dict[str, Dict[str, Any]] = {
    "night": {"sky_top": "#05070d", "sky_bottom": "#141a26", "fog_color": "#0d1118", "fog_density": 0.035, "ambient": 0.22,
              "sun_color": "#7f93c9", "sun_intensity": 0.35, "sun_elevation": 30.0},
    "stormy_night": {"sky_top": "#04060a", "sky_bottom": "#1a1f29", "fog_color": "#11151c", "fog_density": 0.045, "ambient": 0.2,
                     "sun_color": "#8494b8", "sun_intensity": 0.3, "sun_elevation": 25.0},
    "dusk": {"sky_top": "#1d2340", "sky_bottom": "#c07a4a", "fog_color": "#6b5246", "fog_density": 0.02, "ambient": 0.4,
             "sun_color": "#ffb37a", "sun_intensity": 1.0, "sun_elevation": 8.0},
    "fog": {"sky_top": "#5a6068", "sky_bottom": "#8a9096", "fog_color": "#7d8389", "fog_density": 0.06, "ambient": 0.55,
            "sun_color": "#d8dde3", "sun_intensity": 0.5, "sun_elevation": 40.0},
    "day": {"sky_top": "#5b8bd6", "sky_bottom": "#cfe0f5", "fog_color": "#b8c8dc", "fog_density": 0.008, "ambient": 0.6,
            "sun_color": "#fff4e0", "sun_intensity": 1.6, "sun_elevation": 45.0},
}


class MapActionError(ValueError):
    pass


# --------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------

def _num(args: Dict[str, Any], key: str, default: float) -> float:
    v = args.get(key, default)
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise MapActionError(f"'{key}' must be a number (got {v!r})")
    if not math.isfinite(f):
        raise MapActionError(f"'{key}' must be a finite number")
    return f


def _tokens(s: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if t not in ("the", "a", "of", "with", "and", "ps2", "3d", "glb")]


def _find_named(items: List[Dict[str, Any]], query: str, kind: Optional[str] = None,
                text_of: Callable[[Dict[str, Any]], str] = lambda m: f"{m.get('name', '')} {m.get('prompt', '')}") -> Optional[Dict[str, Any]]:
    q = _tokens(query)
    if not q:
        return None
    best, best_score = None, 0.0
    for i, m in enumerate(items):
        if kind and m.get("kind") != kind:
            continue
        name_t = set(_tokens(m.get("name", "")))
        text_t = set(_tokens(text_of(m)))
        score = sum(3 if t in name_t else (1.5 if t in text_t else 0) for t in q)
        if not score:
            # partial word match ("sandbag" vs "sandbags")
            score = sum(1 for t in q for w in text_t if len(t) > 3 and (t in w or w in t))
        if not score:
            continue
        score += 0.6 * len(m.get("clips") or []) ** 0.5 - i * 0.0005   # catalog is newest first
        if score > best_score:
            best, best_score = m, score
    return best


def _suggest(items: List[Dict[str, Any]], n: int = 8) -> str:
    seen, out = set(), []
    for m in items:
        if m.get("name") not in seen:
            seen.add(m.get("name"))
            out.append(m.get("name"))
        if len(out) >= n:
            break
    return ", ".join(out)


def _room_of(lv: Dict[str, Any], rid: str) -> Dict[str, Any]:
    for r in lv.get("rooms") or []:
        if r.get("id") == rid:
            return r
    names = ", ".join(r.get("id", "?") for r in lv.get("rooms") or []) or "none yet"
    raise MapActionError(f"Unknown room '{rid}'. Rooms: {names}")


def _room_at(lv: Dict[str, Any], x: float, z: float, y: float = 0.0) -> Optional[Dict[str, Any]]:
    # the highest room floor at or below y whose footprint contains (x, z)
    best = None
    for r in lv.get("rooms") or []:
        inside = abs(x - r["x"]) <= r["w"] / 2 and abs(z - r["z"]) <= r["d"] / 2
        if inside and r["floor_y"] <= y + 0.5 and (best is None or r["floor_y"] > best["floor_y"]):
            best = r
    return best


def _zone_check(lv: Dict[str, Any], zone: str) -> str:
    zone = zone or "start"
    if zone not in {z.get("id") for z in lv.get("zones") or []}:
        raise MapActionError(f"Unknown zone '{zone}'. Add it first with add_zone. Zones: {', '.join(z.get('id') for z in lv['zones'])}")
    return zone


def _side_line(r: Dict[str, Any], side: str) -> Tuple[float, float, float, float]:
    """(sx, sz, ry, length) of a room side, matching level_studio._room's conventions."""
    cx, cz, w, d = r["x"], r["z"], r["w"], r["d"]
    if side == "north":
        return cx, cz - d / 2, 0.0, w
    if side == "south":
        return cx, cz + d / 2, 0.0, w
    if side == "west":
        return cx - w / 2, cz, math.pi / 2, d
    if side == "east":
        return cx + w / 2, cz, math.pi / 2, d
    raise MapActionError(f"side must be one of {', '.join(SIDES)} (got {side!r})")


def _line_t(sx: float, sz: float, ry: float, px: float, pz: float) -> Tuple[float, float]:
    """Project a point onto a wall line: (t along the line, perpendicular distance)."""
    ux, uz = math.cos(ry), -math.sin(ry)
    dx, dz = px - sx, pz - sz
    return dx * ux + dz * uz, abs(-dx * uz + dz * ux)


def _same_dir(a: float, b: float) -> bool:
    d = (a - b) % math.pi
    return d < 0.02 or d > math.pi - 0.02


def _walls_on_line(lv: Dict[str, Any], sx: float, sz: float, ry: float, y0: float, t0: float, t1: float,
                   include_parts: bool = False) -> List[Tuple[Dict[str, Any], float, float]]:
    out = []
    for o in lv["objects"]:
        if o.get("type") != "brush" or o.get("shape") != "wall":
            continue
        if not _same_dir(float(o["rot"][1]), ry):
            continue
        part = o.get("part")
        if part and not include_parts:
            continue
        if not part and abs(float(o["pos"][1]) - y0) > 0.06:
            continue
        if part and not (y0 - 0.06 <= float(o["pos"][1]) <= y0 + 6):
            continue
        t, dist = _line_t(sx, sz, ry, o["pos"][0], o["pos"][2])
        if dist > 0.2:
            continue
        half = abs(float(o["scale"][0])) / 2
        a, b = t - half, t + half
        if b <= t0 + 0.01 or a >= t1 - 0.01:
            continue
        out.append((o, a, b))
    return out


def _wall_at(sx, sz, ry, t, length, y, h, proto: Dict[str, Any], **extra) -> Dict[str, Any]:
    px = sx + math.cos(ry) * t
    pz = sz - math.sin(ry) * t
    o = L._brush("wall", (px, y, pz), (length, h, WALL_T), proto.get("color", "#6b6258"), ry, zone=proto.get("zone", "start"))
    for k in ("texture", "tiling"):
        if proto.get(k):
            o[k] = proto[k]
    o.update(extra)
    return o


def _resolve_texture(ctx: "Ctx", query: str) -> str:
    if not query:
        return ""
    if query.startswith("/"):
        return query
    t = _find_named(ctx.catalog.get("textures", []), query)
    if not t:
        # A missing texture must not throw away the wall/floor the AI asked for: build it with its colour and say so.
        ctx.notes.append(f"no texture matches '{query}', used the plain colour (textures: "
                         f"{_suggest(ctx.catalog.get('textures', [])) or 'none in the library'})")
        return ""
    return t["url"]


def _resolve_model(ctx: "Ctx", query: str, kind: Optional[str] = None) -> Dict[str, Any]:
    models = ctx.catalog.get("models", [])
    m = _find_named(models, query, kind) or (_find_named(models, query) if kind else None)
    if not m:
        pool = [x for x in models if not kind or x.get("kind") == kind] or models
        raise MapActionError(f"No library model matches '{query}'. Some models: {_suggest(pool)}")
    return m


class Ctx:
    def __init__(self, lv: Dict[str, Any], catalog: Dict[str, Any], output_root: Optional[Path]):
        self.lv = lv
        self.catalog = catalog
        self.output_root = output_root
        self.rng = random.Random(len(lv.get("objects") or []) * 7919 + 13)
        self.new_name: Optional[str] = None
        self.notes: List[str] = []


# --------------------------------------------------------------------------------------------
# Building operations
# --------------------------------------------------------------------------------------------

def cut_opening(lv: Dict[str, Any], sx: float, sz: float, ry: float, y0: float, t: float, width: float,
                kind: str = "door", door_h: float = 2.8) -> Dict[str, Any]:
    """Cut a gap into the full-height walls standing on a line and add a lintel (and a sill for windows)."""
    a, b = t - width / 2, t + width / 2
    parts = [(o, s0, s1) for o, s0, s1 in _walls_on_line(lv, sx, sz, ry, y0, a - 0.3, b + 0.3, include_parts=True) if o.get("part")]
    if parts:
        o, s0, s1 = parts[0]
        raise MapActionError(f"There is already a window or door opening in that wall around offset {(s0 + s1) / 2:g}: keep openings "
                             f"at least 0.3 m apart (pick another offset), or delete that window first (deleting its zombie "
                             f"window closes the hole again).")
    hits = _walls_on_line(lv, sx, sz, ry, y0, a, b)
    if not hits:
        raise MapActionError("There is no wall at that spot to cut the opening into.")
    proto = hits[0][0]
    wall_h = float(proto["scale"][1])
    for o, s0, s1 in hits:
        lv["objects"].remove(o)
        for p0, p1 in ((s0, a), (b, s1)):
            if p1 - p0 > 0.05:
                keep = {"room": o["room"]} if o.get("room") else {}
                lv["objects"].append(_wall_at(sx, sz, ry, (p0 + p1) / 2, p1 - p0, y0, float(o["scale"][1]), o, **keep))
    top = 2.2 if kind == "window" else min(door_h, wall_h - 0.2)
    keep = {"room": proto["room"]} if proto.get("room") else {}
    if wall_h - top > 0.05:
        lv["objects"].append(_wall_at(sx, sz, ry, t, width, y0 + top, wall_h - top, proto, part="lintel", **keep))
    if kind == "window":
        lv["objects"].append(_wall_at(sx, sz, ry, t, width, y0, 0.8, proto, part="sill", **keep))
    return proto


def add_room(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    rid = str(a.get("id") or f"room{len(lv.get('rooms') or []) + 1}")
    if any(r.get("id") == rid for r in lv.get("rooms") or []):
        raise MapActionError(f"Room '{rid}' already exists; pick another id or delete it first.")
    x, z = _num(a, "x", 0), _num(a, "z", 0)
    w, d = _num(a, "w", 10), _num(a, "d", 10)
    h, fy = _num(a, "h", 3.6), _num(a, "floor_y", 0)
    if not (2 <= w <= 80 and 2 <= d <= 80):
        raise MapActionError("Room w and d must be between 2 and 80 m.")
    roofless = a.get("ceiling") is False or str(a.get("ceiling")).lower() == "false"
    if not ((0.8 if roofless else 2.2) <= h <= 20):
        raise MapActionError("Room h (wall height) must be between 2.2 and 20 m (0.8 m and up for an outdoor yard with "
                             "\"ceiling\":false, e.g. a 1.2 m fence).")
    zone = _zone_check(lv, str(a.get("zone") or "start"))
    wall_col = str(a.get("wall_color") or "#6b6258")
    floor_col = str(a.get("floor_color") or "#3f3a33")
    wall_tex = _resolve_texture(ctx, str(a.get("wall_texture") or ""))
    floor_tex = _resolve_texture(ctx, str(a.get("floor_texture") or ""))
    room = {"id": rid, "x": x, "z": z, "w": w, "d": d, "h": h, "floor_y": fy, "zone": zone}

    # floor (an upper floor is a thick slab, split around an optional stair hole)
    th = 0.1 if fy < 0.05 else 0.3
    slabs = [(x, z, w, d)]
    hole = a.get("floor_hole")
    if isinstance(hole, dict) and fy >= 0.05:
        hx, hz, hw, hd = _num(hole, "x", x), _num(hole, "z", z), _num(hole, "w", 2), _num(hole, "d", 4)
        x0, x1, z0, z1 = x - w / 2, x + w / 2, z - d / 2, z + d / 2
        hx0, hx1 = max(x0, hx - hw / 2), min(x1, hx + hw / 2)
        hz0, hz1 = max(z0, hz - hd / 2), min(z1, hz + hd / 2)
        if hx1 - hx0 < 0.5 or hz1 - hz0 < 0.5:
            raise MapActionError("floor_hole must lie inside the room.")
        slabs = []
        for (ax0, ax1, az0, az1) in ((x0, x1, z0, hz0), (x0, x1, hz1, z1), (x0, hx0, hz0, hz1), (hx1, x1, hz0, hz1)):
            if ax1 - ax0 > 0.05 and az1 - az0 > 0.05:
                slabs.append(((ax0 + ax1) / 2, (az0 + az1) / 2, ax1 - ax0, az1 - az0))
        room["floor_hole"] = {"x": hx, "z": hz, "w": hw, "d": hd}
    for sx_, sz_, sw, sd in slabs:
        f = L._brush("floor", (sx_, fy - th + 0.02, sz_), (sw, th, sd), floor_col, zone=zone, room=rid)
        if floor_tex:
            f["texture"], f["tiling"] = floor_tex, 2.0
        lv["objects"].append(f)

    # walls: skip a side whose line already has walls (shared with a neighbour)
    shared = []
    for side in SIDES:
        sx, sz, ry, length = _side_line(room, side)
        existing = _walls_on_line(lv, sx, sz, ry, fy, -length / 2, length / 2, include_parts=True)
        covered = sum(min(b, length / 2) - max(a_, -length / 2) for o, a_, b in existing if not o.get("part"))
        if covered >= length * 0.5 or any(o.get("part") for o, _, _ in existing):
            shared.append(side)
            continue
        proto = {"color": wall_col, "zone": zone, "texture": wall_tex, "tiling": 2.0 if wall_tex else 0}
        lv["objects"].append(_wall_at(sx, sz, ry, 0.0, length + (WALL_T if side in ("north", "south") else 0), fy, h, proto, room=rid))
    if a.get("ceiling", True):
        c = L._brush("box", (x, fy + h, z), (w + WALL_T, 0.2, d + WALL_T), wall_col, zone=zone, room=rid, walkable=False)
        lv["objects"].append(c)
        room["ceiling"] = True
    lv.setdefault("rooms", []).append(room)
    for dr in a.get("doors") or []:
        add_door(ctx, {**dr, "room": rid})
    for wn in a.get("windows") or []:
        add_window(ctx, {**wn, "room": rid})
    extra = f" (shares the {', '.join(shared)} wall)" if shared else ""
    return f"Room '{rid}' {w:g}x{d:g} m at ({x:g}, {z:g}), floor {fy:g} m, zone {zone}{extra}"


def _opening_point(room: Dict[str, Any], side: str, offset: float, inset: float = 0.0) -> Tuple[float, float, float]:
    x, z, ry = L._side_point(room["x"], room["z"], room["w"], room["d"], side, offset, inset)
    return x, z, ry


def _check_offset(room: Dict[str, Any], side: str, offset: float, width: float) -> None:
    length = room["w"] if side in ("north", "south") else room["d"]
    if abs(offset) + width / 2 > length / 2 - 0.2:
        raise MapActionError(f"offset {offset:g} puts a {width:g} m opening past the end of the {length:g} m {side} wall (keep |offset| <= {length / 2 - width / 2 - 0.2:.1f}).")


def add_door(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    if not a.get("room") and "x" in a and "z" in a:
        # free-standing: debris across stairs, a gate in a fence... no wall is cut
        x, z, y = _num(a, "x", 0), _num(a, "z", 0), _num(a, "y", 0)
        opens = str(a.get("opens_zone") or "")
        if opens:
            _zone_check(lv, opens)
        room = _room_at(lv, x, z, y)
        cost, width, door_h = int(_num(a, "cost", 750)), _num(a, "width", 2.4), _num(a, "height", 2.8)
        fields = {"cost": max(0, cost), "opens_zone": opens, "label": str(a.get("label") or (f"Open {opens}" if opens else "Door")),
                  "width": width, "height": door_h, "depth": 0.3, "zone": str(a.get("zone") or (room["zone"] if room else "start"))}
        if a.get("model"):
            fields["asset_glb"] = _resolve_model(ctx, str(a["model"]))["glb"]
        lv["objects"].append(L._ent("door", (x, y, z), math.radians(_num(a, "rot", 0)), **fields))
        return f"Free-standing door ({cost} pts, opens {opens or 'nothing'}) at ({x:g}, {z:g})"
    room = _room_of(lv, str(a.get("room", "")))
    side = str(a.get("side", "")).lower()
    sx, sz, ry, _ = _side_line(room, side)
    off, width = _num(a, "offset", 0), _num(a, "width", 2.4)
    _check_offset(room, side, off, width)
    t = off   # wall lines and _side_point both measure + as east (north/south walls) or north (east/west walls)
    door_h = _num(a, "height", 2.8)
    cut_opening(lv, sx, sz, ry, room["floor_y"], t, width, "door", door_h)
    cost = int(_num(a, "cost", 750))
    opens = str(a.get("opens_zone") or "")
    if opens:
        _zone_check(lv, opens)
    if cost <= 0 and not opens:
        return f"Open archway in the {side} wall of '{room['id']}'"
    x, zz, ery = _opening_point(room, side, off)
    fields = {"cost": max(0, cost), "opens_zone": opens, "label": str(a.get("label") or (f"Open {opens}" if opens else "Door")),
              "width": width, "height": door_h, "depth": 0.3, "zone": room["zone"]}
    if a.get("model"):
        fields["asset_glb"] = _resolve_model(ctx, str(a["model"]))["glb"]
    lv["objects"].append(L._ent("door", (x, room["floor_y"], zz), ery, **fields))
    return f"Door ({cost} pts, opens {opens or 'nothing'}) in the {side} wall of '{room['id']}'"


def add_window(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    room = _room_of(lv, str(a.get("room", "")))
    side = str(a.get("side", "")).lower()
    sx, sz, ry, _ = _side_line(room, side)
    off, width = _num(a, "offset", 0), _num(a, "width", 1.6)
    _check_offset(room, side, off, width)
    t = off
    cut_opening(lv, sx, sz, ry, room["floor_y"], t, width, "window")
    if a.get("spawner", True):
        x, zz, ery = _opening_point(room, side, off)
        lv["objects"].append(L._ent("zombie_spawner", (x, room["floor_y"], zz), ery, zone=room["zone"],
                                    boards=int(_num(a, "boards", 5)), outside=_num(a, "outside", 3.0)))
    return f"Window with zombie spawner in the {side} wall of '{room['id']}'"


def add_stairs(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    if a.get("to_room"):
        # the easy way: stairs up into an upper room's floor hole, placed by the tool
        up = _room_of(lv, str(a["to_room"]))
        hole = up.get("floor_hole")
        if not hole:
            raise MapActionError(f"Room '{up['id']}' has no floor_hole for stairs to come up through: add the room with floor_hole first.")
        a = dict(a)
        a.setdefault("to_y", up["floor_y"])
        below = _room_at(lv, hole["x"], hole["z"], up["floor_y"] - 1.0)
        a.setdefault("from_y", below["floor_y"] if below else 0)
        d = str(a.get("direction") or ("north" if hole["d"] >= hole["w"] else "east")).lower()
        a["direction"] = d
        a.setdefault("width", min(1.6, (hole["w"] if d in ("north", "south") else hole["d"]) - 0.2))
        a["x"], a["z"] = hole["x"], hole["z"]   # any point on the hole's centre line; the fitting below sets the bottom
        a["length"] = round((_num(a, "to_y", 3.6) - _num(a, "from_y", 0)) * 1.45, 2)
    x, z = _num(a, "x", 0), _num(a, "z", 0)
    y0, y1 = _num(a, "from_y", 0), _num(a, "to_y", 3.6)
    width, length = _num(a, "width", 1.6), _num(a, "length", 0)
    rise = y1 - y0
    if rise <= 0.3:
        raise MapActionError("to_y must be above from_y.")
    if length <= 0:
        length = round(rise * 1.45, 2)   # ~35 degree climb
    if length < rise * 0.9:
        raise MapActionError(f"Stairs {length:g} m long rising {rise:g} m are too steep: use length >= {rise * 1.2:.1f}.")
    direction = str(a.get("direction", "north")).lower()
    vec = {"north": (0, -1, math.pi), "south": (0, 1, 0.0), "east": (1, 0, math.pi / 2), "west": (-1, 0, -math.pi / 2)}
    if direction not in vec:
        raise MapActionError("direction must be north, south, east or west.")
    dx, dz, ry = vec[direction]
    # stairs that come up through a floor hole end exactly at the hole's far edge, so the top step
    # meets the floor (a gap there drops players and stops zombies climbing). If the asked length is
    # off, the length is fitted; if that would be too steep, the bottom moves back instead.
    adjusted = ""
    for r in lv.get("rooms") or []:
        hole = r.get("floor_hole")
        if not hole or abs(float(r.get("floor_y", 0)) - y1) > 0.3:
            continue
        hx, hz, hw, hd = hole["x"], hole["z"], hole["w"], hole["d"]
        if dx:   # running east/west: across must be inside the hole's z span, far edge is an x edge
            if abs(z - hz) > hd / 2 - width / 2 + 0.05:
                continue
            far = hx + hw / 2 * dx
            need = (far - x) * dx
        else:
            if abs(x - hx) > hw / 2 - width / 2 + 0.05:
                continue
            far = hz + hd / 2 * dz
            need = (far - z) * dz
        if need <= 0.3:
            continue   # starts past the hole: not these stairs
        if abs(need - length) > 0.02:
            if need < rise * 0.9:
                nl = round(rise * 1.45, 2)
                nx, nz = (far - dx * nl, z) if dx else (x, far - dz * nl)
                if not _room_at(lv, nx, nz, y0):
                    raise MapActionError(f"The floor hole's far edge is only {need:.2f} m from ({x:g}, {z:g}) and there is no room to start the "
                                         f"stairs {nl:g} m back: move the hole or turn the stairs.")
                x, z, length = round(nx, 3), round(nz, 3), nl
                adjusted = f" (moved the bottom to ({x:g}, {z:g}) so the {nl:g} m climb ends on the floor-hole edge)"
            else:
                adjusted = f" (length set to {need:.2f} m so the top step meets the floor-hole edge)"
                length = round(need, 3)
        break
    cx, cz = x + dx * length / 2, z + dz * length / 2
    room = _room_at(lv, x, z, y0)
    zone = _zone_check(lv, str(a.get("zone") or (room["zone"] if room else "start")))
    o = L._brush("stairs", (cx, y0, cz), (width, rise, length), str(a.get("color") or "#5d5a52"), ry, zone=zone)
    tex = _resolve_texture(ctx, str(a.get("texture") or ""))
    if tex:
        o["texture"], o["tiling"] = tex, 1.0
    o["stair_link"] = {"bottom": [x, y0, z], "top": [x + dx * length, y1, z + dz * length]}
    if y1 > 0.5 and not L._on_surface(lv["objects"], x + dx * (length + 0.2), z + dz * (length + 0.2), y1, o):
        uppers = [r["id"] for r in lv.get("rooms") or [] if r.get("floor_hole") and abs(r["floor_y"] - y1) < 0.3]
        hint = f' Use {{"action":"add_stairs","to_room":"{uppers[0]}"}} and the tool places them in its floor hole.' if uppers else             " Add the upper room (with a floor_hole) first, or end the stairs on a floor."
        raise MapActionError(f"These stairs would end at ({x + dx * length:g}, {z + dz * length:g}) with no floor at {y1:g} m there.{hint}")
    lv["objects"].append(o)
    return f"Stairs from ({x:g}, {z:g}) at {y0:g} m up to {y1:g} m going {direction}, top lands at ({x + dx * length:g}, {z + dz * length:g}){adjusted}"


def add_brush(ctx: Ctx, a: Dict[str, Any]) -> str:
    shape = str(a.get("shape", "box"))
    if shape not in L.BRUSH_SHAPES:
        raise MapActionError(f"shape must be one of {', '.join(L.BRUSH_SHAPES)}")
    x, y, z = _num(a, "x", 0), _num(a, "y", 0), _num(a, "z", 0)
    w, h, d = _num(a, "w", 1), _num(a, "h", 1), _num(a, "d", 1)
    note = ""
    if shape not in ("floor",) and y > 0.05 and not L._on_surface(ctx.lv["objects"], x, z, y, None):
        # y is the BOTTOM of the brush. Models often give the centre (a 1.1 m rail at y 0.55), which leaves it
        # floating; if the centre reading lands it on a floor, use that and say so.
        if L._on_surface(ctx.lv["objects"], x, z, y - h / 2, None):
            note = f" (y is the bottom, not the centre: moved it down to y {y - h / 2:g} so it stands on the floor)"
            y = round(y - h / 2, 3)
        else:
            raise MapActionError(f"A {shape} with its bottom at y {y:g} would float in the air at ({x:g}, {z:g}): y is the BOTTOM "
                                 "of the brush (0 = on the ground floor, the floor_y of an upper room), not its centre.")
    zone = _zone_check(ctx.lv, str(a.get("zone") or ((_room_at(ctx.lv, x, z, y) or {}).get("zone") or "start")))
    o = L._brush(shape, (x, y, z), (w, h, d), str(a.get("color") or "#6e6250"), math.radians(_num(a, "rot", 0)), zone=zone)
    if "walkable" in a:
        o["walkable"] = bool(a["walkable"])
    if "solid" in a:
        o["solid"] = bool(a["solid"])
    tex = _resolve_texture(ctx, str(a.get("texture") or ""))
    if tex:
        o["texture"], o["tiling"] = tex, float(a.get("tiling") or 2.0)
    if a.get("emissive"):
        o["emissive"] = str(a["emissive"])
    ctx.lv["objects"].append(o)
    return f"{shape} brush {w:g}x{h:g}x{d:g} at ({x:g}, {y:g}, {z:g}){note}"


WALL_MOUNTED = {"wall_buy": 1.4, "power_switch": 1.2}


def _face_into_room(lv: Dict[str, Any], x: float, z: float, y: float) -> Optional[float]:
    """Rotation that makes a zombie window standing on a room's wall line face INTO that room, or None."""
    for rm in lv.get("rooms") or []:
        if abs(rm.get("floor_y", 0) - y) > 0.5:
            continue
        hw, hd = rm["w"] / 2, rm["d"] / 2
        dx, dz = x - rm["x"], z - rm["z"]
        if abs(abs(dz) - hd) < 0.45 and abs(dx) <= hw:
            return 0.0 if dz < 0 else math.pi
        if abs(abs(dx) - hw) < 0.45 and abs(dz) <= hd:
            return math.pi / 2 if dx < 0 else -math.pi / 2
    return None


def add_entity(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    et = str(a.get("type", ""))
    if et not in L.ENTITY_TYPES:
        raise MapActionError(f"Unknown type '{et}'. Types: {', '.join(L.ENTITY_TYPES)}")
    fields = {k: v for k, v in a.items() if k in L.ENTITY_TYPES[et]["fields"]}
    if et == "wall_buy":
        wid = str(a.get("weapon", "smg"))
        wp = next((w for w in lv["weapons"] if w["id"] == wid), None)
        if not wp:
            raise MapActionError(f"Unknown weapon '{wid}'. Weapons: {', '.join(w['id'] for w in lv['weapons'])}")
        fields.setdefault("cost", wp.get("cost") or 1000)
    if et == "perk" and str(a.get("perk", "iron_hide")) not in L.PERKS:
        raise MapActionError(f"Unknown perk. Perks: {', '.join(L.PERKS)}")
    if a.get("model") and "asset_glb" in L.ENTITY_TYPES[et]["fields"]:
        fields["asset_glb"] = _resolve_model(ctx, str(a["model"]))["glb"]
    if et == "sound" and a.get("audio") and not str(a["audio"]).startswith("/"):
        snd = _find_named(ctx.catalog.get("sounds", []), str(a["audio"]))
        if not snd:
            raise MapActionError(f"No sound matches '{a['audio']}'. Sounds: {_suggest(ctx.catalog.get('sounds', []))}")
        fields["audio"] = snd["url"]
    if a.get("room") and a.get("side"):
        room = _room_of(lv, str(a["room"]))
        side = str(a["side"]).lower()
        _side_line(room, side)
        off = _num(a, "offset", 0)
        _check_offset(room, side, off, 1.2)
        x, z, ry = _opening_point(room, side, off, inset=0.2 if et in WALL_MOUNTED else 0.9)
        y = room["floor_y"] + (WALL_MOUNTED.get(et, 0.0))
        zone = room["zone"]
    else:
        x, z = _num(a, "x", 0), _num(a, "z", 0)
        room = _room_at(lv, x, z, _num(a, "y", 0))
        base = room["floor_y"] if room else 0.0
        default_y = (base + 3.0) if et == "light" else base + WALL_MOUNTED.get(et, 0.0)
        y = _num(a, "y", default_y)
        ry = math.radians(_num(a, "rot", 0))
        zone = str(a.get("zone") or (room["zone"] if room else "start"))
        if et in WALL_MOUNTED:
            raise MapActionError(f"{et} goes on a wall: give room, side and offset instead of x, z.")
    if et in ("zombie_spawner",):
        fields["zone"] = _zone_check(lv, str(a.get("zone") or zone))
        if not (a.get("room") and a.get("side")):
            face = _face_into_room(lv, x, z, y)
            if face is not None:
                ry = face   # the AI's rot was often backwards (zombies climbing OUT of the room)
    o = L._ent(et, (x, y, z), ry, **fields)
    if et not in ("zombie_spawner",):
        o["zone"] = _zone_check(lv, zone)
    if et == "player_spawn":
        lv["objects"] = [p for p in lv["objects"] if not (p.get("type") == "player_spawn" and p.get("player", 1) == o.get("player", 1))]
    lv["objects"].append(o)
    note = _clear_walls(lv, o) if et in A.SOLID_ITEMS else ""
    return f"{L.ENTITY_TYPES[et]['label']} at ({o['pos'][0]:.1f}, {y:.1f}, {o['pos'][2]:.1f}){note}"


def _model_obj(m: Dict[str, Any], x: float, y: float, z: float, ry: float, height: float, scale: float, solid: bool, zone: str) -> Dict[str, Any]:
    return {"id": L._uid(), "type": "asset", "asset_id": m["id"], "name": m["name"], "glb": m["glb"],
            "pos": [round(x, 3), round(y, 3), round(z, 3)], "rot": [0, round(ry, 4), 0], "scale": [scale, scale, scale],
            "fit_height": max(0.0, height), "solid": solid, "zone": zone}


def place_model(ctx: Ctx, a: Dict[str, Any]) -> str:
    m = _resolve_model(ctx, str(a.get("model", "")))
    x, z = _num(a, "x", 0), _num(a, "z", 0)
    room = _room_at(ctx.lv, x, z, _num(a, "y", 0))
    y = _num(a, "y", room["floor_y"] if room else 0.0)
    zone = _zone_check(ctx.lv, str(a.get("zone") or (room["zone"] if room else "start")))
    solid = bool(a.get("solid", m.get("kind") not in ("enemy", "character", "weapon")))
    o = _model_obj(m, x, y, z, math.radians(_num(a, "rot", 0)), _num(a, "height", 0), _num(a, "scale", 1), solid, zone)
    ctx.lv["objects"].append(o)
    note = _clear_walls(ctx.lv, o) if solid else ""
    return f"Placed '{m['name']}' at ({o['pos'][0]:g}, {y:g}, {o['pos'][2]:g}){note}"


def _clear_walls(lv: Dict[str, Any], o: Dict[str, Any]) -> str:
    """Things placed 'against a wall' at the wall's own x/z end up inside it: slide them out and say so, so the AI
    learns where 'against the wall' really is."""
    def overlap_errors():
        out: List[str] = []
        A.check_overlaps(lv, lambda lvl, msg, oid="": out.append(msg) if lvl == "error" else None)
        return out
    lv["objects"].remove(o)
    before = set(overlap_errors())
    lv["objects"].append(o)
    try:
        moved = A.push_out_of_walls(lv, o)
    except ValueError as exc:
        lv["objects"].remove(o)
        raise MapActionError(f"Not placed: {exc}.")
    new = [m for m in overlap_errors() if m not in before]
    if new:
        lv["objects"].remove(o)
        raise MapActionError("Not placed, it would collide: " + " ".join(new[:2]) + " Pick open floor at least 1.5 m "
                             "from other objects, windows and doors.")
    return (f" (that spot was inside a wall: moved it {moved:.1f} m into the room; next time keep it that far from the "
            "wall centre)") if moved > 0.01 else ""


def scatter_models(ctx: Ctx, a: Dict[str, Any]) -> str:
    m = _resolve_model(ctx, str(a.get("model", "")))
    room = _room_of(ctx.lv, str(a.get("room", "")))
    count = max(1, min(int(_num(a, "count", 3)), 30))
    margin = _num(a, "margin", 1.2)
    height = _num(a, "height", 0)
    placed: List[Tuple[float, float]] = []
    # keep clear of doors, windows and stairs in this room
    keep_out = [(o["pos"][0], o["pos"][2]) for o in ctx.lv["objects"]
                if o.get("type") in ("door", "zombie_spawner", "player_spawn", "mystery_box", "perk", "wall_buy")
                or (o.get("type") == "brush" and o.get("shape") == "stairs")]
    hole = room.get("floor_hole")
    for _ in range(count * 30):
        if len(placed) >= count:
            break
        x = room["x"] + ctx.rng.uniform(-room["w"] / 2 + margin, room["w"] / 2 - margin)
        z = room["z"] + ctx.rng.uniform(-room["d"] / 2 + margin, room["d"] / 2 - margin)
        if any(math.hypot(x - px, z - pz) < 1.6 for px, pz in placed):
            continue
        if any(math.hypot(x - kx, z - kz) < 2.0 for kx, kz in keep_out):
            continue
        if hole and abs(x - hole["x"]) < hole["w"] / 2 + 0.8 and abs(z - hole["z"]) < hole["d"] / 2 + 0.8:
            continue
        placed.append((x, z))
        ctx.lv["objects"].append(_model_obj(m, x, room["floor_y"], z, ctx.rng.uniform(0, math.tau), height, 1.0,
                                            bool(a.get("solid", True)), room["zone"]))
    if not placed:
        raise MapActionError(f"No free space left in room '{room['id']}' for '{m['name']}'.")
    return f"Scattered {len(placed)} x '{m['name']}' in '{room['id']}'"


def set_weapon_model(ctx: Ctx, a: Dict[str, Any]) -> str:
    wid = str(a.get("weapon", ""))
    wp = next((w for w in ctx.lv["weapons"] if w["id"] == wid), None)
    if not wp:
        raise MapActionError(f"Unknown weapon '{wid}'. Weapons: {', '.join(w['id'] for w in ctx.lv['weapons'])}")
    m = _resolve_model(ctx, str(a.get("model") or wid), "weapon")
    wp["model_glb"] = m.get("animated_glb") or m["glb"]
    for k in ("name", "damage", "rate", "mag", "reserve", "cost", "in_box"):
        if k in a:
            wp[k] = a[k]
    return f"Weapon '{wid}' uses model '{m['name']}'"


def set_enemy_model(ctx: Ctx, a: Dict[str, Any]) -> str:
    eid = str(a.get("enemy", ""))
    en = next((e for e in ctx.lv["enemies"] if e["id"] == eid), None)
    if not en:
        raise MapActionError(f"Unknown enemy '{eid}'. Enemies: {', '.join(e['id'] for e in ctx.lv['enemies'])}")
    animated = [m for m in ctx.catalog.get("models", []) if m.get("kind") == "enemy" and m.get("animated_glb")]
    m = _find_named(animated, str(a.get("model") or "zombie")) or _resolve_model(ctx, str(a.get("model") or "zombie"), "enemy")
    en["model_glb"] = m.get("animated_glb") or m["glb"]
    for k in ("name", "health_mult", "speed_mult", "damage", "from_round", "weight", "scale"):
        if k in a:
            en[k] = a[k]
    clips = " ".join(m.get("clips") or []).lower()
    missing = [c for c in ("walk", "attack", "death") if c not in clips]
    warn = f" (warning: no {', '.join(missing)} clip)" if missing else ""
    return f"Enemy '{eid}' uses model '{m['name']}'{warn}"


def set_lighting(ctx: Ctx, a: Dict[str, Any]) -> str:
    s = ctx.lv["settings"]
    preset = str(a.get("preset") or "")
    if preset:
        if preset not in LIGHTING_PRESETS:
            raise MapActionError(f"preset must be one of {', '.join(LIGHTING_PRESETS)}")
        s.update(LIGHTING_PRESETS[preset])
    for k in ("sky_top", "sky_bottom", "fog_color", "fog_density", "ambient", "sun_color", "sun_intensity",
              "sun_elevation", "sun_azimuth", "ground_color", "ground_size", "ground_tiling"):
        if k in a:
            s[k] = a[k]
    if a.get("ground_texture"):
        s["ground_texture"] = _resolve_texture(ctx, str(a["ground_texture"]))
    if a.get("music"):
        snd = _find_named(ctx.catalog.get("sounds", []), str(a["music"]))
        if snd:
            s["music"] = snd["url"]
    return f"Lighting {preset or 'updated'}"


def set_rules(ctx: Ctx, a: Dict[str, Any]) -> str:
    rules = ctx.lv["settings"]["rules"]
    changed = []
    for k, v in a.items():
        if k in rules and k != "action":
            rules[k] = v
            changed.append(k)
    for k in ("description", "mode"):
        if k in a:
            ctx.lv[k] = a[k]
            changed.append(k)
    if not changed:
        raise MapActionError(f"No known rule given. Rules: {', '.join(rules)}")
    return "Rules: " + ", ".join(changed)


def add_zone(ctx: Ctx, a: Dict[str, Any]) -> str:
    zid = re.sub(r"[^a-z0-9_]", "_", str(a.get("id") or "").lower()).strip("_")
    if not zid:
        raise MapActionError("add_zone needs an id.")
    zones = ctx.lv["zones"]
    if any(z["id"] == zid for z in zones):
        z = next(z for z in zones if z["id"] == zid)
        z["name"] = str(a.get("name") or z["name"])
        if "open_at_start" in a:
            z["active_at_start"] = bool(a["open_at_start"])
        return f"Zone '{zid}' updated"
    zones.append({"id": zid, "name": str(a.get("name") or zid.title()), "active_at_start": bool(a.get("open_at_start", False))})
    return f"Zone '{zid}' added"


def _seal_windows(lv: Dict[str, Any], removed: List[Dict[str, Any]]) -> int:
    """Deleting any piece of a zombie window (its spawner, sill or lintel) closes the whole window: the sill grows back
    into a full wall piece, the lintel and the spawner go. The AI once deleted a sill and lintel and left a hole."""
    sealed = 0
    spots = []
    for o in removed:
        if o.get("type") == "zombie_spawner" or o.get("part") in ("sill", "lintel"):
            x, y, z = o["pos"]
            # a removed lintel only belongs to a window whose sill is at most 2.2 m below it: deleting a LOFT lintel
            # once closed the ground-floor window under it (same x, z; 3.6 m lower)
            lintel_y = y if o.get("part") == "lintel" else None
            base = None if lintel_y is not None else y
            if not any(math.hypot(x - sx, z - sz) < 0.6 and sb == base and sl == lintel_y for sx, sz, sb, sl in spots):
                spots.append((x, z, base, lintel_y))
    for x, z, base, lintel_y in spots:
        def near(o):
            return math.hypot(o["pos"][0] - x, o["pos"][2] - z) < 0.6
        parts = [o for o in lv["objects"] + removed if o.get("type") == "brush" and o.get("part") in ("sill", "lintel") and near(o)]
        sills = [o for o in parts if o["part"] == "sill"]
        if base is not None:
            sills = [o for o in sills if abs(o["pos"][1] - base) < 0.5]
        else:
            sills = [o for o in sills if 0 <= lintel_y - (o["pos"][1] + abs(o["scale"][1])) <= 2.2]
        sill = sills[0] if sills else None
        if not sill:
            continue
        sill_top = sill["pos"][1] + abs(sill["scale"][1])
        lintel = next((o for o in parts if o["part"] == "lintel" and 0 <= o["pos"][1] - sill_top <= 2.2), None)
        if sill not in lv["objects"]:
            lv["objects"].append(sill)
        top = (lintel["pos"][1] + abs(lintel["scale"][1])) if lintel else sill["pos"][1] + 3.6
        sill["scale"][1] = round(top - sill["pos"][1], 3)
        sill.pop("part", None)
        lv["objects"] = [o for o in lv["objects"] if o is not lintel and not (
            o.get("type") == "zombie_spawner" and near(o) and abs(o["pos"][1] - sill["pos"][1]) < 0.5)]
        sealed += 1
    return sealed


def delete_objects(ctx: Ctx, a: Dict[str, Any]) -> str:
    before_objs = list(ctx.lv["objects"])
    msg = _delete_objects(ctx, a)
    keep = {id(o) for o in ctx.lv["objects"]}
    sealed = _seal_windows(ctx.lv, [o for o in before_objs if id(o) not in keep])
    return msg + (f" and closed {sealed} window hole(s) with wall" if sealed else "")


def _delete_objects(ctx: Ctx, a: Dict[str, Any]) -> str:
    lv = ctx.lv
    before = len(lv["objects"])
    if a.get("ids"):
        ids = set(a["ids"] if isinstance(a["ids"], list) else [a["ids"]])
        known = {o["id"] for o in lv["objects"]}
        unknown = sorted(ids - known)
        if unknown:
            raise MapActionError(f"No object has id {', '.join(unknown)}. Use the ids in 'key_objects' of the current map, "
                                 "or delete by type + near, e.g. {\"action\":\"delete\",\"type\":\"stairs\"}.")
        lv["objects"] = [o for o in lv["objects"] if o["id"] not in ids]
    elif a.get("room"):
        room = _room_of(lv, str(a["room"]))
        lv["objects"] = [o for o in lv["objects"] if o.get("room") != room["id"] and not (
            abs(o["pos"][0] - room["x"]) <= room["w"] / 2 - 0.2 and abs(o["pos"][2] - room["z"]) <= room["d"] / 2 - 0.2
            and room["floor_y"] - 0.3 <= o["pos"][1] < room["floor_y"] + room["h"] - 0.1 and o.get("type") != "brush")]
        lv["rooms"] = [r for r in lv["rooms"] if r["id"] != room["id"]]
    elif a.get("type"):
        t = a["type"]
        near = a.get("near") if isinstance(a.get("near"), dict) else None

        def hit(o):
            if o.get("type") != t and o.get("shape") != t:
                return False
            if near:
                return math.hypot(o["pos"][0] - _num(near, "x", 0), o["pos"][2] - _num(near, "z", 0)) <= _num(near, "r", 1.5)
            return True
        lv["objects"] = [o for o in lv["objects"] if not hit(o)]
    elif isinstance(a.get("near"), dict):
        n = a["near"]
        x, z, r = _num(n, "x", 0), _num(n, "z", 0), _num(n, "r", 1.5)
        lv["objects"] = [o for o in lv["objects"] if math.hypot(o["pos"][0] - x, o["pos"][2] - z) > r]
    else:
        raise MapActionError("delete needs ids, room, type or near.")
    return f"Deleted {before - len(lv['objects'])} object(s)"


def new_map(ctx: Ctx, a: Dict[str, Any]) -> str:
    name = L.safe_level_name(str(a.get("name") or "new_map"))
    template = str(a.get("template") or "empty")
    if template not in L.TEMPLATES:
        raise MapActionError(f"template must be one of {', '.join(L.TEMPLATES)}")
    lv = L.new_level(template, name, theme=str(a.get("theme") or ""), rooms=int(_num(a, "rooms", 4)), catalog=ctx.catalog)
    if template == "empty":
        lv["objects"] = []
    lv["rooms"] = []
    ctx.lv.clear()
    ctx.lv.update(lv)
    ctx.new_name = name
    return f"New map '{name}' ({template})"


def paint_room(ctx: Ctx, a: Dict[str, Any]) -> str:
    """Retexture / recolour a room that already exists (its walls, window and door parts, floor and ceiling)."""
    room = _room_of(ctx.lv, str(a.get("room", "")))
    rid = room["id"]
    wall_tex = _resolve_texture(ctx, str(a.get("wall_texture") or ""))
    floor_tex = _resolve_texture(ctx, str(a.get("floor_texture") or ""))
    ceil_tex = _resolve_texture(ctx, str(a.get("ceiling_texture") or ""))
    n = 0
    for o in ctx.lv["objects"]:
        if o.get("type") != "brush" or o.get("room") != rid:
            continue
        shape = o.get("shape")
        is_ceiling = shape == "box" and abs((o.get("scale") or [1, 1, 1])[1]) <= 0.25
        if shape == "wall":
            tex, col = wall_tex, a.get("wall_color")
        elif shape == "floor":
            tex, col = floor_tex, a.get("floor_color")
        elif is_ceiling:
            tex, col = ceil_tex or wall_tex, a.get("ceiling_color") or a.get("wall_color")
        else:
            continue
        if tex:
            o["texture"], o["tiling"] = tex, float(a.get("tiling", 2.0))
        if col:
            o["color"] = str(col)
        if tex or col:
            n += 1
    if not n:
        raise MapActionError("Nothing to paint: give wall_texture, floor_texture, ceiling_texture or a *_color.")
    return f"Painted {n} surface(s) of room '{rid}'"


def move_object(ctx: Ctx, a: Dict[str, Any]) -> str:
    """Move one object by id. Without this the AI could only add a second copy and leave the bad one standing
    (Blackwater Mill: asked to move the LMG out of a window, it added another LMG)."""
    lv = ctx.lv
    oid = str(a.get("id") or (a.get("ids") or [""])[0])
    obj = next((o for o in lv["objects"] if o.get("id") == oid), None)
    if not obj:
        raise MapActionError(f"No object with id '{oid}'. Use an id from key_objects in the current map.")
    et = str(obj.get("type", ""))
    if et in WALL_MOUNTED or (a.get("room") and a.get("side")):
        if not (a.get("room") and a.get("side")):
            raise MapActionError(f"{et} goes on a wall: give room, side and offset (meters from the middle of that wall).")
        new = {k: v for k, v in obj.items() if k not in ("id", "pos", "rot", "zone", "scale")}
        new.update({k: a[k] for k in ("room", "side", "offset") if k in a})
        idx = lv["objects"].index(obj)
        lv["objects"].remove(obj)
        summary = add_entity(ctx, new)
        moved = lv["objects"].pop()          # keep the old id and list position: other objects may refer to it
        moved["id"] = oid
        lv["objects"].insert(idx, moved)
        return f"Moved {oid}: {summary}"
    pos = list(obj.get("pos") or [0, 0, 0])
    for i, k in enumerate(("x", "y", "z")):
        if k in a:
            pos[i] = _num(a, k, pos[i])
    obj["pos"] = pos
    if et == "zombie_spawner" and "rot" not in a:
        face = _face_into_room(lv, pos[0], pos[2], pos[1])
        if face is not None:
            obj["rot"] = [0, round(face, 4), 0]
    if "rot" in a:
        rot = list(obj.get("rot") or [0, 0, 0])
        rot[1] = math.radians(_num(a, "rot", 0))
        obj["rot"] = rot
    return f"Moved {oid} to ({pos[0]:g}, {pos[1]:g}, {pos[2]:g})"


ACTIONS: Dict[str, Callable[[Ctx, Dict[str, Any]], str]] = {
    "paint_room": paint_room,
    "new_map": new_map, "add_zone": add_zone, "add_room": add_room, "add_door": add_door, "add_window": add_window,
    "add_stairs": add_stairs, "add_brush": add_brush, "add": add_entity, "add_entity": add_entity,
    "place_model": place_model, "scatter_models": scatter_models, "set_weapon_model": set_weapon_model,
    "set_enemy_model": set_enemy_model, "set_lighting": set_lighting, "set_rules": set_rules, "delete": delete_objects,
    "move": move_object, "move_object": move_object,
    "validate": lambda ctx, a: "Checked the map",
}


# --------------------------------------------------------------------------------------------
# Parsing, execution and the chat loop
# --------------------------------------------------------------------------------------------

def _collect_bare(text: str, actions: List[Dict[str, Any]]) -> str:
    """Pull bare {"action": ...} objects (or arrays of them) out of text written without <map_action> tags."""
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "{[":
            depth, j, in_str, esc = 0, i, False, False
            while j < n:
                c = text[j]
                if in_str:
                    esc = (c == "\\" and not esc)
                    if c == '"' and not esc:
                        in_str = False
                elif c == '"':
                    in_str = True
                elif c in "{[":
                    depth += 1
                elif c in "}]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            chunk = text[i:j + 1]
            obj = None
            for cand in (chunk, re.sub(r",\s*([}\]])", r"\1", chunk)):
                try:
                    obj = json.loads(cand)
                    break
                except Exception:
                    pass
            items = obj if isinstance(obj, list) else [obj]
            if obj is not None and all(isinstance(it, dict) and it.get("action") for it in items):
                actions.extend(items)
                i = j + 1
                continue
        out.append(ch)
        i += 1
    return re.sub(r"```(?:json)?\s*```", "", "".join(out))


def parse_map_actions(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE).strip()
    actions: List[Dict[str, Any]] = []
    errors: List[str] = []

    def _collect(match: re.Match) -> str:
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", match.group(2).strip(), flags=re.IGNORECASE).strip()
        try:
            obj = json.loads(raw)
        except Exception:
            # tolerate trailing commas and single quotes, common in small models
            try:
                obj = json.loads(re.sub(r",\s*([}\]])", r"\1", raw))
            except Exception:
                errors.append(raw[:120])
                return ""
        for item in obj if isinstance(obj, list) else [obj]:
            if isinstance(item, dict) and item.get("action"):
                actions.append(item)
        return ""

    visible = re.sub(r"<(map_action|studio_action)>(.*?)</\1>", _collect, cleaned, flags=re.DOTALL | re.IGNORECASE)
    if not actions and not errors and '"action"' in visible:
        visible = _collect_bare(visible, actions)
    visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
    if errors:
        actions.append({"action": "__bad_json__", "raw": errors})
    return visible, actions


def run_map_actions(lv: Dict[str, Any], actions: List[Dict[str, Any]], catalog: Dict[str, Any],
                    output_root: Optional[Path] = None, catalog_refresh: Optional[Callable[[], Dict[str, Any]]] = None
                    ) -> Dict[str, Any]:
    """Apply actions to a level dict in place. Returns per-action results; a failed action leaves the level as it was before it."""
    ctx = Ctx(lv, catalog, output_root)
    lv.setdefault("rooms", [])
    results: List[Dict[str, Any]] = []
    for act in actions:
        name = str(act.get("action", ""))
        args = act.get("args") if isinstance(act.get("args"), dict) else {k: v for k, v in act.items() if k != "action"}
        if name == "__bad_json__":
            results.append({"action": "parse", "ok": False, "summary": "Could not read an action (not valid JSON): " + "; ".join(act["raw"])})
            continue
        if name == "generate_asset":
            try:
                from .ai_copilot import execute_studio_actions
                res = execute_studio_actions([{"action": "generate_asset", "args": {"engine": "tiel", "mode": "model_3d", **args}}],
                                             output_root=output_root) if output_root else {"actions_executed": [{"ok": False, "summary": "No library folder"}]}
                r0 = (res.get("actions_executed") or [{}])[0]
                results.append({"action": name, "ok": bool(r0.get("ok")), "summary": r0.get("summary", "")})
                if r0.get("ok") and catalog_refresh:
                    ctx.catalog = catalog_refresh()
            except Exception as exc:
                results.append({"action": name, "ok": False, "summary": f"Error: {exc}"})
            continue
        fn = ACTIONS.get(name)
        if not fn:
            results.append({"action": name or "?", "ok": False, "summary": f"Unknown action '{name}'. Actions: {', '.join(sorted(ACTIONS))}"})
            continue
        backup = copy.deepcopy(lv)
        try:
            ctx.notes = []
            summary = fn(ctx, args)
            if ctx.notes:
                summary = f"{summary} (note: {'; '.join(ctx.notes)})"
            results.append({"action": name, "ok": True, "summary": summary})
        except MapActionError as exc:
            lv.clear(); lv.update(backup)
            results.append({"action": name, "ok": False, "summary": str(exc)})
        except Exception as exc:  # a bug in a tool must not lose the map
            lv.clear(); lv.update(backup)
            results.append({"action": name, "ok": False, "summary": f"Error: {exc}"})
    return {"results": results, "new_name": ctx.new_name}


def load_lessons(max_chars: int = 3200) -> str:
    """Hand-written lessons plus the ones learned from this AI's own recent map mistakes (auto lessons first:
    they are the mistakes it is still making). The file grew past the old 1800-character cap, so the oldest
    lessons were silently dropped; the budget is now bigger and the auto block is kept short."""
    try:
        text = LESSONS_FILE.read_text(encoding="utf-8")
    except OSError:
        text = ""
    learned = ""
    try:
        from .ai_lessons import lessons_for_task
        learned = lessons_for_task("map").replace("### Recent mistakes to avoid (auto lessons)\n", "")
    except Exception:
        learned = ""
    lines = [ln for ln in text.splitlines() if ln.strip().startswith("- ")]
    learned_lines = [ln for ln in learned.splitlines() if ln.strip().startswith("- ") and ln not in lines]
    out, total = [], 0
    for ln in learned_lines:
        out.append(ln + "  (you did this recently)")
        total += len(ln) + 25
    tail = []
    for ln in reversed(lines):          # newest lessons first if we must cut
        if total + len(ln) > max_chars:
            break
        tail.append(ln)
        total += len(ln) + 1
    return "\n".join(out + list(reversed(tail)))


def _issue_kind(msg: str) -> str:
    """A validator message without its numbers and ids, so the same mistake in another spot counts as the same."""
    return re.sub(r"\[id [^\]]*\]|-?\d+(\.\d+)?(e-?\d+)?", "#", msg)[:90]


def record_map_mistakes(before: List[Dict[str, str]], after: List[Dict[str, str]],
                        results: List[Dict[str, Any]], request: str) -> int:
    """Log what this turn's actions broke (new validator errors) and which actions failed, then rebuild the
    auto lessons, so the next request is told about the mistakes this AI keeps making."""
    try:
        from .ai_memory import record_ai_failure
        from .ai_lessons import write_lessons
    except Exception:
        return 0
    old = {_issue_kind(i.get("message", "")) for i in before if i.get("level") == "error"}
    n = 0
    for i in after:
        if i.get("level") in ("error", "warning") and _issue_kind(i.get("message", "")) not in old:
            record_ai_failure("map_copilot", request, i.get("message", ""))
            n += 1
    for r in results:
        if not r.get("ok"):
            record_ai_failure("map_copilot", request, f"{r.get('action')}: {r.get('summary', '')}")
            n += 1
    if n:
        try:
            write_lessons(min_count=1)
        except Exception:
            pass
    return n


def add_lesson(text: str) -> None:
    text = " ".join(str(text).split())
    if not text:
        return
    LESSONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not LESSONS_FILE.exists():
        LESSONS_FILE.write_text("# Map Maker lessons (sent to the AI with every Map Maker Copilot request)\n\n", encoding="utf-8")
    existing = LESSONS_FILE.read_text(encoding="utf-8")
    if text in existing:
        return
    with LESSONS_FILE.open("a", encoding="utf-8") as f:
        f.write(f"- {text}\n")


def level_summary(lv: Dict[str, Any], catalog: Dict[str, Any]) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    for o in lv.get("objects") or []:
        k = o.get("type", "brush")
        if k == "brush":
            k = "brush:" + str(o.get("shape"))
        counts[k] = counts.get(k, 0) + 1
    names: List[str] = []
    seen = set()
    for m in catalog.get("models", []):
        label = f"{m['name']} ({m['kind']}{', anim' if m.get('clips') else ''})"
        if m["name"] in seen:
            continue
        seen.add(m["name"])
        names.append(label)
        if len(names) >= 45:
            break
    issues = L.validate_level(lv)
    key = []
    for o in lv.get("objects") or []:
        if o.get("type") == "brush" and o.get("shape") not in ("stairs", "ramp"):
            continue
        k = o.get("shape") if o.get("type") == "brush" else o.get("type")
        e = {"id": o["id"], "type": k, "at": [round(v, 1) for v in (o.get("pos") or [0, 0, 0])]}
        for f in ("zone", "opens_zone", "label", "weapon", "perk", "name"):
            if o.get(f):
                e[f] = o[f][:40] if isinstance(o[f], str) else o[f]
        key.append(e)
        if len(key) >= 60:
            break
    return {
        "map": lv.get("name"), "mode": lv.get("mode"), "description": lv.get("description", ""),
        "zones": [f"{z['id']}{' (open at start)' if z.get('active_at_start') else ''}" for z in lv.get("zones") or []],
        "rooms": [{k: r[k] for k in ("id", "x", "z", "w", "d", "h", "floor_y", "zone")} for r in lv.get("rooms") or []],
        "object_counts": counts,
        "key_objects": key,
        "weapons": [w["id"] + (" (model set)" if w.get("model_glb") else "") for w in lv.get("weapons") or []],
        "enemies": [e["id"] + (" (model set)" if e.get("model_glb") else "") for e in lv.get("enemies") or []],
        "problems": [i["message"] + (f" [id {i['object']}]" if i.get("object") else "")
                     for i in sorted(issues, key=lambda i: i.get("level") != "error")][:10],
        "library_models": names,
        "library_textures": [t["name"] for t in catalog.get("textures", [])][:14],
        "library_sounds": [s["name"] for s in catalog.get("sounds", [])][:12],
    }


def ascii_plan(lv: Dict[str, Any], lo: float = -1.0, hi: float = 2.0, max_cells: int = 1600) -> str:
    """1 character = 1 metre top-down plan of the objects whose base is between lo and hi, so a text-only AI
    can see where things are. North is up."""
    objs = [o for o in lv.get("objects") or [] if lo <= (o.get("pos") or [0, 0, 0])[1] < hi
            and not (o.get("room") and o.get("shape") == "box" and abs((o.get("scale") or [1, 1, 1])[1]) <= 0.25)]   # ceilings
    if not objs:
        return ""
    xs = [o["pos"][0] for o in objs]
    zs = [o["pos"][2] for o in objs]
    x0, x1 = math.floor(min(xs)) - 2, math.ceil(max(xs)) + 2
    z0, z1 = math.floor(min(zs)) - 2, math.ceil(max(zs)) + 2
    while (x1 - x0 + 1) * (z1 - z0 + 1) > max_cells:
        x0, x1, z0, z1 = x0 + 1, x1 - 1, z0 + 1, z1 - 1
    W, H = x1 - x0 + 1, z1 - z0 + 1
    g = [[" "] * W for _ in range(H)]

    def put(x, z, ch, keep=""):
        i, j = int(round(x - x0)), int(round(z - z0))
        if 0 <= i < W and 0 <= j < H and g[j][i] not in keep:
            g[j][i] = ch

    def cells(o):
        sx, _, sz = [abs(v) for v in o.get("scale", [1, 1, 1])]
        ry = (o.get("rot") or [0, 0, 0])[1]
        c, sn = math.cos(ry), math.sin(ry)
        n = max(1, int(max(sx, sz) * 2))
        for a in range(n + 1):
            for b in range(n + 1):
                lx, lz = -sx / 2 + sx * a / n, -sz / 2 + sz * b / n
                yield o["pos"][0] + lx * c + lz * sn, o["pos"][2] - lx * sn + lz * c

    for o in objs:
        if o.get("type") == "brush" and o.get("shape") == "floor":
            for x, z in cells(o):
                put(x, z, ".", "#")
    for o in objs:
        if o.get("type") != "brush":
            continue
        if o.get("shape") in ("stairs", "ramp"):
            for x, z in cells(o):
                put(x, z, "S")
        elif o.get("shape") == "wall" and not o.get("part"):
            for x, z in cells(o):
                put(x, z, "#")
        elif o.get("shape") not in ("floor", "wall"):
            for x, z in cells(o):
                put(x, z, "=", "#S")
    sym = {"door": "D", "zombie_spawner": "W", "player_spawn": "P", "wall_buy": "G", "perk": "K", "mystery_box": "B",
           "power_switch": "E", "upgrade_machine": "U", "ammo_crate": "A", "trap": "T", "exit": "X", "light": "*", "asset": "o"}
    for o in objs:
        ch = sym.get(o.get("type"))
        if ch and ch not in "*o":
            put(o["pos"][0], o["pos"][2], ch)
        elif ch:
            put(o["pos"][0], o["pos"][2], ch, "#SDWPGKBEUATX")
    rows = ["".join(r).rstrip() for r in g]
    head = f"x from {x0} (first column) to {x1}; z from {z0} (top row, north) to {z1} (bottom row, south)"
    return head + "\n" + "\n".join(f"{z0 + j:>4} |{r}" for j, r in enumerate(rows))


def build_system_prompt(lv: Dict[str, Any], catalog: Dict[str, Any]) -> str:
    lessons = load_lessons()
    state = level_summary(lv, catalog)
    parts = [MAP_MANUAL]
    if lessons:
        parts.append("## Lessons (mistakes made before; follow these)\n" + lessons)
    parts.append("## Current map\n```json\n" + json.dumps(state, separators=(",", ":")) + "\n```")
    legend = ("# wall, . floor, S stairs, = other solid, D door, W zombie window, P player spawn, G wall weapon, K perk, "
              "B crate, E power, U upgrade, A ammo, o prop, * light")
    for title, lo, hi in (("Ground floor plan", -1.0, 2.0), ("Upper floor plan", 2.0, 99.0)):
        plan = ascii_plan(lv, lo, hi)
        if plan:
            parts.append(f"## {title} (1 character = 1 m; {legend})\n```\n{plan}\n```")
    return "\n\n".join(parts)


def map_copilot_chat(level_name: str, messages: List[Dict[str, str]], output_root: Path,
                     chat_fn: Optional[Callable[..., str]] = None) -> Dict[str, Any]:
    """One Copilot turn: ask the AI, run its map actions on the saved level, save, and report."""
    from .ai_copilot import _set_copilot_status
    from .local_ai import chat_completion

    chat_fn = chat_fn or chat_completion
    catalog = L.asset_catalog(output_root)
    lv = L.load_level(level_name)
    _set_copilot_status(True, "thinking", "Asking your AI about the map...")
    try:
        system_prompt = build_system_prompt(lv, catalog)
        convo = "\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages[-10:])
        raw = chat_fn(system_prompt=system_prompt, user_content=convo, temperature=0.3, max_tokens=3000, timeout=360.0)
        reply, actions = parse_map_actions(raw)
        result: Dict[str, Any] = {"reply": reply, "actions": [], "level": level_name, "changed": False, "issues": []}
        if actions:
            _set_copilot_status(True, "executing", f"Building: {len(actions)} step(s)...", 0, len(actions))
            try:
                before = L.validate_level(lv)
            except Exception:
                before = []
            run = run_map_actions(lv, actions, catalog, output_root, lambda: L.asset_catalog(output_root))
            result["actions"] = run["results"]
            if any(r["ok"] for r in run["results"]):
                name = run["new_name"] or level_name
                saved = L.save_level(name, lv)
                result.update({"level": saved["name"], "changed": True, "issues": saved["issues"]})
            last_user = next((m.get("content", "") for m in reversed(messages) if m.get("role", "user") == "user"), "")
            result["mistakes_logged"] = record_map_mistakes(before, result.get("issues") or [], run["results"], last_user)
        if not reply:
            ok = sum(1 for r in result["actions"] if r["ok"])
            reply = f"Done: {ok} of {len(result['actions'])} step(s) worked." if result["actions"] else "(no reply)"
            result["reply"] = reply
        result["raw_chars"] = len(raw or "")
        return result
    finally:
        _set_copilot_status(False, "idle", "")
