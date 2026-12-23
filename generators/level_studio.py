"""CodeForge Map Maker: level storage, templates, validation, asset catalog and game export.

A level is one JSON document (format "codeforge-level", version 1):
  settings  sky / fog / light / ground plus "rules" (points, rounds, zombie scaling)
  zones     named areas; a zone becomes active at start or when a door that opens it is bought
  weapons   weapon table (damage, rate, magazine, cost, optional model asset)
  enemies   enemy types (model asset, health/speed multipliers, first round)
  objects   everything placed in the map: brushes, library assets and gameplay entities

The browser runtime (web/js/engine/cf_runtime.js) plays the same document inside the editor,
and export_level() writes a standalone game folder that runs it.
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
LEVEL_FORMAT = "codeforge-level"
LEVEL_VERSION = 1
MAX_LEVEL_BYTES = 8 * 1024 * 1024
MAX_OBJECTS = 5000


def levels_dir() -> Path:
    d = Path(os.environ.get("CODEFORGE_LEVELS_DIR") or (BASE_DIR / "levels"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_level_name(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(name or "")).strip("_")[:64]
    return s or "level"


def _level_path(name: str) -> Path:
    return levels_dir() / f"{safe_level_name(name)}.level.json"


# --------------------------------------------------------------------------------------------
# Gameplay vocabulary (the editor palette and the runtime read these from /api/levels/schema)
# --------------------------------------------------------------------------------------------

ENTITY_TYPES: Dict[str, Dict[str, Any]] = {
    "player_spawn":   {"label": "Player Spawn", "color": "#38bdf8", "fields": {"player": 1}},
    "zombie_spawner": {"label": "Zombie Window (spawner)", "color": "#ef4444", "fields": {"zone": "start", "boards": 5, "outside": 3.0}},
    "door":           {"label": "Buyable Door / Debris", "color": "#f59e0b", "fields": {"cost": 750, "opens_zone": "", "label": "Door", "width": 2.4, "height": 2.8, "depth": 0.3, "asset_glb": ""}},
    "wall_buy":       {"label": "Wall Weapon", "color": "#a3e635", "fields": {"weapon": "smg", "cost": 1000}},
    "perk":           {"label": "Perk Machine", "color": "#e879f9", "fields": {"perk": "iron_hide", "cost": 2500, "requires_power": True, "asset_glb": ""}},
    "mystery_box":    {"label": "Mystery Crate", "color": "#60a5fa", "fields": {"cost": 950, "asset_glb": ""}},
    "power_switch":   {"label": "Power Switch", "color": "#facc15", "fields": {"asset_glb": ""}},
    "upgrade_machine": {"label": "Overcharger (weapon upgrade)", "color": "#c084fc", "fields": {"cost": 5000, "requires_power": True, "asset_glb": ""}},
    "trap":           {"label": "Shock Trap", "color": "#22d3ee", "fields": {"cost": 1000, "requires_power": True, "width": 3.0, "depth": 3.0, "duration": 20.0, "cooldown": 40.0}},
    "light":          {"label": "Light", "color": "#fde68a", "fields": {"color": "#ffd9a0", "intensity": 6.0, "range": 14.0, "flicker": False}},
    "ammo_crate":     {"label": "Ammo Crate", "color": "#fb923c", "fields": {"cost": 400}},
    "exit":           {"label": "Escape / Objective", "color": "#4ade80", "fields": {"cost": 10000, "requires_power": True, "label": "Call the extraction"}},
    "sound":          {"label": "Ambient Sound", "color": "#94a3b8", "fields": {"audio": "", "volume": 0.6, "range": 18.0}},
}

BRUSH_SHAPES = ["box", "wall", "floor", "ramp", "stairs", "cylinder", "pillar"]

PERKS: Dict[str, Dict[str, Any]] = {
    "iron_hide":   {"label": "Iron Hide", "desc": "Max health 100 -> 250", "color": "#ef4444"},
    "quick_hands": {"label": "Quick Hands", "desc": "Reload 50% faster", "color": "#22c55e"},
    "fleet_foot":  {"label": "Fleet Foot", "desc": "Move and sprint 20% faster", "color": "#38bdf8"},
    "rapid_fire":  {"label": "Rapid Fire", "desc": "Fire rate +33%", "color": "#f59e0b"},
    "second_wind": {"label": "Second Wind", "desc": "Get back up once when downed", "color": "#a78bfa"},
}

DEFAULT_WEAPONS: List[Dict[str, Any]] = [
    {"id": "pistol",  "name": "M9 Sidearm",  "damage": 40,  "rate": 4.0,  "mag": 8,   "reserve": 80,  "reload": 1.4, "spread": 0.010, "pellets": 1, "auto": False, "cost": 500,  "in_box": False, "model_glb": ""},
    {"id": "smg",     "name": "Vandal SMG",  "damage": 34,  "rate": 11.0, "mag": 32,  "reserve": 192, "reload": 2.0, "spread": 0.030, "pellets": 1, "auto": True,  "cost": 1000, "in_box": True,  "model_glb": ""},
    {"id": "rifle",   "name": "Ranger AR",   "damage": 58,  "rate": 8.5,  "mag": 30,  "reserve": 180, "reload": 2.3, "spread": 0.018, "pellets": 1, "auto": True,  "cost": 1400, "in_box": True,  "model_glb": ""},
    {"id": "shotgun", "name": "Breacher 12", "damage": 30,  "rate": 1.3,  "mag": 6,   "reserve": 48,  "reload": 2.8, "spread": 0.090, "pellets": 8, "auto": False, "cost": 1500, "in_box": True,  "model_glb": ""},
    {"id": "sniper",  "name": "Longshot",    "damage": 260, "rate": 1.0,  "mag": 5,   "reserve": 40,  "reload": 3.0, "spread": 0.002, "pellets": 1, "auto": False, "cost": 0,    "in_box": True,  "model_glb": ""},
    {"id": "lmg",     "name": "Hammer LMG",  "damage": 64,  "rate": 9.0,  "mag": 100, "reserve": 300, "reload": 4.5, "spread": 0.035, "pellets": 1, "auto": True,  "cost": 0,    "in_box": True,  "model_glb": ""},
]

DEFAULT_ENEMIES: List[Dict[str, Any]] = [
    {"id": "walker", "name": "Walker", "model_glb": "", "health_mult": 1.0, "speed_mult": 1.0, "damage": 30, "from_round": 1, "weight": 10, "scale": 1.0, "color": "#6b7f5a"},
    {"id": "brute",  "name": "Brute",  "model_glb": "", "health_mult": 3.0, "speed_mult": 0.8, "damage": 55, "from_round": 6, "weight": 2,  "scale": 1.3, "color": "#7f5a5a"},
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "sky_top": "#0b1020", "sky_bottom": "#2a2f3a", "fog_color": "#1a1f2a", "fog_density": 0.025,
    "ambient": 0.35, "sun_color": "#9fb4ff", "sun_intensity": 0.6, "sun_elevation": 35.0, "sun_azimuth": 140.0,
    "ground_size": 90.0, "ground_color": "#3a3d36", "ground_texture": "", "ground_tiling": 18.0,
    "music": "", "player_height": 1.7,
    "rules": {
        "start_points": 500, "kill_points": 60, "headshot_points": 100, "hit_points": 10, "board_points": 10,
        "zombies_base": 6, "zombies_per_round": 3, "max_alive": 24,
        "zombie_health_base": 150, "zombie_health_per_round": 100,
        "zombie_speed": 1.6, "run_speed": 3.6, "run_from_round": 4,
        "player_health": 100, "start_weapon": "pistol", "round_break": 8.0, "drop_chance": 0.03,
        "max_rounds": 0,
    },
}


def _uid(prefix: str = "o") -> str:
    return f"{prefix}{int(time.time() * 1000) % 10**9:x}{random.randint(0, 0xFFFF):04x}"


def blank_level(name: str, mode: str = "zombies") -> Dict[str, Any]:
    return {
        "format": LEVEL_FORMAT, "version": LEVEL_VERSION, "name": safe_level_name(name), "mode": mode,
        "description": "", "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
        "settings": copy.deepcopy(DEFAULT_SETTINGS),
        "zones": [{"id": "start", "name": "Start Room", "active_at_start": True}],
        "weapons": copy.deepcopy(DEFAULT_WEAPONS),
        "enemies": copy.deepcopy(DEFAULT_ENEMIES),
        "objects": [],
    }


def normalize_level(data: Dict[str, Any]) -> Dict[str, Any]:
    """Fill in anything missing so older or hand-written levels still load."""
    if not isinstance(data, dict):
        raise ValueError("Level must be a JSON object")
    lv = blank_level(data.get("name") or "level", data.get("mode") or "zombies")
    for k, v in data.items():
        if k == "settings" and isinstance(v, dict):
            rules = {**lv["settings"]["rules"], **(v.get("rules") or {})}
            lv["settings"].update(v)
            lv["settings"]["rules"] = rules
        else:
            lv[k] = v
    lv["format"], lv["version"] = LEVEL_FORMAT, LEVEL_VERSION
    lv["name"] = safe_level_name(lv.get("name"))
    if lv.get("mode") not in ("zombies", "explore"):
        lv["mode"] = "zombies"
    for key in ("zones", "weapons", "enemies", "objects"):
        if not isinstance(lv.get(key), list):
            lv[key] = []
    if not lv["zones"]:
        lv["zones"] = [{"id": "start", "name": "Start Room", "active_at_start": True}]
    if not lv["weapons"]:
        lv["weapons"] = copy.deepcopy(DEFAULT_WEAPONS)
    if not lv["enemies"]:
        lv["enemies"] = copy.deepcopy(DEFAULT_ENEMIES)
    if len(lv["objects"]) > MAX_OBJECTS:
        raise ValueError(f"Too many objects ({len(lv['objects'])} > {MAX_OBJECTS})")
    seen = set()
    for o in lv["objects"]:
        if not isinstance(o, dict):
            raise ValueError("Every object must be a JSON object")
        if not o.get("id") or o["id"] in seen:
            o["id"] = _uid()
        seen.add(o["id"])
        for key, default in (("pos", [0, 0, 0]), ("rot", [0, 0, 0]), ("scale", [1, 1, 1])):
            val = o.get(key)
            if not (isinstance(val, list) and len(val) == 3 and all(isinstance(x, (int, float)) and math.isfinite(x) for x in val)):
                o[key] = list(default)
        o.setdefault("type", "brush")
        if o["type"] in ENTITY_TYPES:
            for fk, fv in ENTITY_TYPES[o["type"]]["fields"].items():
                o.setdefault(fk, copy.deepcopy(fv))
    return lv


# --------------------------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------------------------

def list_levels() -> List[Dict[str, Any]]:
    out = []
    for p in sorted(levels_dir().glob("*.level.json"), key=lambda q: q.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            objs = d.get("objects") or []
            out.append({
                "name": p.name[: -len(".level.json")], "mode": d.get("mode", "zombies"),
                "description": d.get("description", ""), "objects": len(objs),
                "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)),
            })
        except Exception:
            continue
    return out


def load_level(name: str) -> Dict[str, Any]:
    p = _level_path(name)
    if not p.exists():
        raise FileNotFoundError(f"Level '{safe_level_name(name)}' not found")
    return normalize_level(json.loads(p.read_text(encoding="utf-8")))


def save_level(name: str, data: Dict[str, Any]) -> Dict[str, Any]:
    lv = normalize_level({**data, "name": safe_level_name(name)})
    lv["modified_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time()))
    text = json.dumps(lv, indent=1)
    if len(text.encode("utf-8")) > MAX_LEVEL_BYTES:
        raise ValueError("Level is larger than 8 MB")
    p = _level_path(lv["name"])
    if p.exists():  # keep one previous version so a bad save can be undone from disk
        shutil.copy2(p, p.with_suffix(".bak"))
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)
    return {"ok": True, "name": lv["name"], "objects": len(lv["objects"]), "issues": validate_level(lv)}


def delete_level(name: str) -> Dict[str, Any]:
    p = _level_path(name)
    if not p.exists():
        raise FileNotFoundError(f"Level '{safe_level_name(name)}' not found")
    trash = levels_dir() / "_deleted"
    trash.mkdir(exist_ok=True)
    dest = trash / f"{p.name[:-len('.level.json')]}_{time.strftime('%Y%m%d_%H%M%S', time.localtime(time.time()))}.level.json"
    p.replace(dest)  # recoverable: moved, not erased
    return {"ok": True, "moved_to": str(dest)}


def duplicate_level(name: str, new_name: str) -> Dict[str, Any]:
    lv = load_level(name)
    lv["name"] = safe_level_name(new_name)
    if _level_path(lv["name"]).exists():
        raise FileExistsError(f"Level '{lv['name']}' already exists")
    return save_level(lv["name"], lv)


# --------------------------------------------------------------------------------------------
# Validation (like a map compiler: catches what would break play)
# --------------------------------------------------------------------------------------------

def validate_level(lv: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []

    def add(level: str, msg: str, oid: str = "") -> None:
        issues.append({"level": level, "message": msg, "object": oid})

    objs = lv.get("objects") or []
    zones = {z.get("id") for z in lv.get("zones") or []}
    weapons = {w.get("id") for w in lv.get("weapons") or []}
    by_type: Dict[str, List[Dict[str, Any]]] = {}
    for o in objs:
        by_type.setdefault(o.get("type", "brush"), []).append(o)

    if not by_type.get("player_spawn"):
        add("error", "No Player Spawn: the player will start at the map centre.")
    has_floor = any(o.get("type") == "brush" and o.get("shape") == "floor" for o in objs)
    if float((lv.get("settings") or {}).get("ground_size") or 0) <= 0 and not has_floor:
        add("error", "No ground and no floor brush: the player will fall forever.")
    if lv.get("mode") == "zombies":
        sp = by_type.get("zombie_spawner") or []
        if not sp:
            add("error", "Zombies mode needs at least one Zombie Window (spawner).")
        active = {z.get("id") for z in lv.get("zones") or [] if z.get("active_at_start")}
        if sp and not any(s.get("zone") in active for s in sp):
            add("error", "No zombie window is in a zone that is open at the start, so round 1 never spawns.")
        start_w = (lv.get("settings") or {}).get("rules", {}).get("start_weapon")
        if start_w and start_w not in weapons:
            add("error", f"Start weapon '{start_w}' is not in the weapon table.")
        if not any(w.get("in_box") for w in lv.get("weapons") or []) and by_type.get("mystery_box"):
            add("warning", "There is a Mystery Crate but no weapon is marked 'in box'.")
    opened = set()
    for d in by_type.get("door", []):
        z = d.get("opens_zone") or ""
        if not z:
            add("warning", f"Door '{d.get('label') or d['id']}' opens no zone (it will only clear the way).", d["id"])
        elif z not in zones:
            add("error", f"Door '{d.get('label') or d['id']}' opens unknown zone '{z}'.", d["id"])
        else:
            opened.add(z)
    for z in lv.get("zones") or []:
        if not z.get("active_at_start") and z.get("id") not in opened:
            add("warning", f"Zone '{z.get('name') or z.get('id')}' is never opened by any door.")
    for s in by_type.get("zombie_spawner", []):
        if s.get("zone") not in zones:
            add("error", f"Zombie window is in unknown zone '{s.get('zone')}'.", s["id"])
    for w in by_type.get("wall_buy", []):
        if w.get("weapon") not in weapons:
            add("error", f"Wall weapon '{w.get('weapon')}' is not in the weapon table.", w["id"])
    for p in by_type.get("perk", []):
        if p.get("perk") not in PERKS:
            add("error", f"Unknown perk '{p.get('perk')}'.", p["id"])
    needs_power = [o for o in objs if o.get("requires_power")]
    if needs_power and not by_type.get("power_switch"):
        add("warning", f"{len(needs_power)} object(s) need power but there is no Power Switch.")
    for o in objs:
        if o.get("type") == "asset" and not o.get("glb"):
            add("error", "Library asset has no model file.", o["id"])
        y = (o.get("pos") or [0, 0, 0])[1]
        if o.get("type") in ENTITY_TYPES and o.get("type") not in ("light", "sound") and y < -0.5:
            add("warning", f"{ENTITY_TYPES[o['type']]['label']} is below the ground.", o["id"])
    _check_stairs(objs, add)
    from .level_audit import audit_level
    audit_level(lv, add)
    return issues


def _on_surface(objs: List[Dict[str, Any]], x: float, z: float, y: float, skip: Dict[str, Any]) -> bool:
    """True if a solid floor/box top (or the open ground, for y ~ 0) is at height y under (x, z)."""
    if abs(y) < 0.15:
        return True
    for o in objs:
        if o is skip or o.get("type") != "brush" or o.get("solid") is False or o.get("shape") in ("stairs", "ramp", "wall"):
            continue
        sc = [abs(v) for v in (o.get("scale") or [1, 1, 1])]
        pos = o.get("pos") or [0, 0, 0]
        if abs(pos[1] + sc[1] - y) > 0.15:
            continue
        ry = (o.get("rot") or [0, 0, 0])[1]
        dx, dz = x - pos[0], z - pos[2]
        lx, lz = dx * math.cos(ry) - dz * math.sin(ry), dx * math.sin(ry) + dz * math.cos(ry)
        if abs(lx) <= sc[0] / 2 + 0.05 and abs(lz) <= sc[2] / 2 + 0.05:
            return True
    return False


def _check_stairs(objs: List[Dict[str, Any]], add) -> None:
    """Stairs and ramps must start on a floor and land on one: a gap at either end drops players and
    stops zombies from climbing."""
    for o in objs:
        if o.get("type") != "brush" or o.get("shape") not in ("stairs", "ramp"):
            continue
        w, h, d = [abs(v) for v in (o.get("scale") or [1, 1, 1])]
        if h < 0.6:
            continue
        pos = o.get("pos") or [0, 0, 0]
        ry = (o.get("rot") or [0, 0, 0])[1]
        fx, fz = math.sin(ry), math.cos(ry)
        name = "Stairs" if o.get("shape") == "stairs" else "Ramp"
        tx, tz = pos[0] + fx * (d / 2 + 0.2), pos[2] + fz * (d / 2 + 0.2)
        if not _on_surface(objs, tx, tz, pos[1] + h, o):
            add("error", f"{name} at ({pos[0]:.1f}, {pos[2]:.1f}) do not reach a floor at the top (height {pos[1] + h:.2f}): "
                         f"move or lengthen them, or make the floor hole end where they end.", o["id"])
        bx, bz = pos[0] - fx * (d / 2 + 0.2), pos[2] - fz * (d / 2 + 0.2)
        if not _on_surface(objs, bx, bz, pos[1], o):
            add("warning", f"{name} at ({pos[0]:.1f}, {pos[2]:.1f}) do not start on a floor.", o["id"])


# --------------------------------------------------------------------------------------------
# Asset catalog: every 3D model, texture and sound CodeForge has made, plus registered folders
# --------------------------------------------------------------------------------------------

def _sources_path() -> Path:
    return levels_dir() / "_asset_sources.json"


def list_asset_sources() -> List[str]:
    try:
        return [s for s in json.loads(_sources_path().read_text(encoding="utf-8")) if isinstance(s, str)]
    except Exception:
        return []


def add_asset_source(folder: str) -> List[str]:
    p = Path(folder).expanduser().resolve()
    if not p.is_dir():
        raise FileNotFoundError(f"Folder not found: {p}")
    srcs = list_asset_sources()
    if str(p) not in srcs:
        srcs.append(str(p))
    _sources_path().write_text(json.dumps(srcs, indent=1), encoding="utf-8")
    return srcs


def remove_asset_source(folder: str) -> List[str]:
    srcs = [s for s in list_asset_sources() if s != folder]
    _sources_path().write_text(json.dumps(srcs, indent=1), encoding="utf-8")
    return srcs


def resolve_source_file(src_index: int, rel: str) -> Path:
    srcs = list_asset_sources()
    if not (0 <= src_index < len(srcs)):
        raise FileNotFoundError("Unknown asset folder")
    root = Path(srcs[src_index]).resolve()
    p = (root / rel).resolve()
    if root not in p.parents and p != root:
        raise PermissionError("Path escapes the asset folder")
    if not p.is_file():
        raise FileNotFoundError(rel)
    return p


def _guess_kind(name: str) -> str:
    # whole words (or word starts) only: "scar" is not a car, "streetlight" is not a tree
    tokens = re.findall(r"[a-z]+", name.lower())
    table = [
        ("enemy", ("zombie", "ghoul", "monster", "brute", "runner", "crawler", "boss", "juggernaut", "spitter", "hound", "stalker", "boomer", "undead", "mutant")),
        ("weapon", ("pistol", "rifle", "shotgun", "sniper", "smg", "gun", "lmg", "kriss", "vector", "scar", "carbine", "revolver", "knife", "flamethrower", "m4", "ak")),
        ("character", ("soldier", "survivor", "hands", "arms", "character", "human", "player", "ally")),
        ("vehicle", ("car", "truck", "van", "bus", "ambulance", "chopper", "helicopter", "tank", "jeep")),
        ("building", ("house", "store", "station", "bunker", "tower", "watchtower", "shed", "barn", "diner", "building", "church", "warehouse")),
        ("nature", ("tree", "rock", "bush", "grass", "log")),
    ]
    for kind, words in table:
        for t in tokens:
            if t in words or any(len(w) >= 4 and t.startswith(w) for w in words):
                return kind
    return "prop"


def glb_clip_names(path: Path) -> List[str]:
    """Animation names from a .glb's JSON chunk (reads only the header and JSON, not the mesh data)."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
            if len(head) < 20 or head[:4] != b"glTF":
                return []
            jlen = int.from_bytes(head[12:16], "little")
            if head[16:20] != b"JSON" or jlen > 32 * 1024 * 1024:
                return []
            doc = json.loads(f.read(jlen).decode("utf-8", errors="ignore"))
        return [a.get("name", "") for a in doc.get("animations") or [] if isinstance(a, dict)]
    except Exception:
        return []


def asset_catalog(output_dir: Path) -> Dict[str, Any]:
    models: List[Dict[str, Any]] = []
    textures: List[Dict[str, Any]] = []
    sounds: List[Dict[str, Any]] = []
    if output_dir.exists():
        for sub in sorted(output_dir.iterdir(), reverse=True):
            rec = sub / "recipe.json"
            if not (sub.is_dir() and rec.exists()):
                continue
            try:
                m = json.loads(rec.read_text(encoding="utf-8"))
            except Exception:
                continue
            spec = m.get("spec") or {}
            files = m.get("files") or {}
            cat = spec.get("category")
            base = f"/output/{sub.name}/"
            name = spec.get("filename_slug") or sub.name
            prompt = spec.get("prompt", "")
            if cat == "model_3d" and files.get("glb") and (sub / files["glb"]).exists():
                anim = files.get("animated_glb") if files.get("animated_glb") and (sub / files["animated_glb"]).exists() else ""
                clips = glb_clip_names(sub / anim) if anim else []
                prev = files.get("preview") or m.get("preview_file") or ""
                models.append({
                    "id": sub.name, "name": name, "prompt": prompt, "kind": _guess_kind(name + " " + prompt),
                    "glb": base + files["glb"], "animated_glb": (base + anim) if anim else "",
                    "preview": (base + prev) if prev and (sub / prev).exists() else "",
                    "clips": clips, "triangles": (m.get("stats") or {}).get("triangles"), "source": "library",
                })
            elif cat == "texture_2d":
                diff = files.get("diff") or files.get("albedo") or files.get("texture")
                if diff and (sub / diff).exists():
                    textures.append({"id": sub.name, "name": name, "prompt": prompt, "url": base + diff,
                                     "normal": (base + files["nor"]) if files.get("nor") and (sub / files["nor"]).exists() else ""})
            elif cat == "audio_sfx" and files.get("audio") and (sub / files["audio"]).exists():
                sounds.append({"id": sub.name, "name": name, "prompt": prompt, "url": base + files["audio"]})
    for i, folder in enumerate(list_asset_sources()):
        root = Path(folder)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if len(models) + len(textures) + len(sounds) > 4000:
                break
            if not p.is_file() or "backup" in str(p.parent).lower():
                continue
            rel = p.relative_to(root).as_posix()
            url = f"/api/levels/source-file/{i}/{rel}"
            ext = p.suffix.lower()
            if ext == ".glb":
                clips = glb_clip_names(p)
                models.append({"id": f"src{i}:{rel}", "name": p.stem, "prompt": rel, "kind": _guess_kind(p.stem),
                               "glb": url, "animated_glb": url if clips else "", "preview": "", "clips": clips,
                               "triangles": None, "source": root.name})
            elif ext in (".png", ".jpg", ".jpeg") and any(t in p.stem.lower() for t in ("albedo", "diff", "_col", "texture")):
                textures.append({"id": f"src{i}:{rel}", "name": p.stem, "prompt": rel, "url": url, "normal": ""})
            elif ext in (".wav", ".ogg", ".mp3"):
                sounds.append({"id": f"src{i}:{rel}", "name": p.stem, "prompt": rel, "url": url})
    return {"models": models, "textures": textures, "sounds": sounds, "sources": list_asset_sources()}


# --------------------------------------------------------------------------------------------
# Templates and the auto map builder
# --------------------------------------------------------------------------------------------

def _brush(shape: str, pos, scale, color: str, rot_y: float = 0.0, **kw) -> Dict[str, Any]:
    o = {"id": _uid(), "type": "brush", "shape": shape, "pos": [round(p, 3) for p in pos], "rot": [0, round(rot_y, 4), 0],
         "scale": [round(s, 3) for s in scale], "color": color, "texture": "", "tiling": 1.0, "solid": True,
         "walkable": shape in ("floor", "ramp", "stairs"), "zone": kw.pop("zone", "start")}
    o.update(kw)
    return o


def _ent(etype: str, pos, rot_y: float = 0.0, **fields) -> Dict[str, Any]:
    o = {"id": _uid(), "type": etype, "pos": [round(p, 3) for p in pos], "rot": [0, round(rot_y, 4), 0], "scale": [1, 1, 1]}
    o.update(copy.deepcopy(ENTITY_TYPES[etype]["fields"]))
    o.update(fields)
    return o


def _room(cx: float, cz: float, w: float, d: float, h: float, zone: str, wall_color: str, floor_color: str,
          openings: Dict[str, List[Tuple[float, float, str]]]) -> List[Dict[str, Any]]:
    """Four walls (with door/window gaps) plus a floor slab. openings: side -> [(offset, gap_width, 'door'|'window')]."""
    t = 0.3
    out = [_brush("floor", (cx, -0.08, cz), (w, 0.1, d), floor_color, zone=zone)]
    sides = {
        "north": ((cx, cz - d / 2), w, 0.0), "south": ((cx, cz + d / 2), w, 0.0),
        "west": ((cx - w / 2, cz), d, math.pi / 2), "east": ((cx + w / 2, cz), d, math.pi / 2),
    }
    for side, ((sx, sz), length, ry) in sides.items():
        gaps = sorted(openings.get(side, []))
        cursor = -length / 2
        segments = []
        for off, gw, kind in gaps:
            a, b = off - gw / 2, off + gw / 2
            if a > cursor:
                segments.append((cursor, a))
            cursor = max(cursor, b)
            # lintel above every gap (and a sill under windows) so openings look built-in
            segments.append(("lintel", off, gw, 2.2 if kind == "window" else 2.8))
            if kind == "window":
                segments.append(("sill", off, gw, 0.8))
        if cursor < length / 2:
            segments.append((cursor, length / 2))
        for seg in segments:
            if seg[0] in ("lintel", "sill"):
                kind, off, gw, y = seg
                lx = sx + (math.cos(ry) * off)
                lz = sz - (math.sin(ry) * off)
                if kind == "lintel":
                    out.append(_brush("wall", (lx, y, lz), (gw, h - y, t), wall_color, ry, zone=zone))
                else:
                    out.append(_brush("wall", (lx, 0.0, lz), (gw, y, t), wall_color, ry, zone=zone))
                continue
            a, b = seg
            mid, ln = (a + b) / 2, b - a
            if ln < 0.05:
                continue
            px = sx + math.cos(ry) * mid
            pz = sz - math.sin(ry) * mid
            out.append(_brush("wall", (px, 0.0, pz), (ln, h, t), wall_color, ry, zone=zone))
    return out


def _side_point(cx, cz, w, d, side, off, inset=0.0):
    if side == "north":
        return cx + off, cz - d / 2 + inset, 0.0
    if side == "south":
        return cx + off, cz + d / 2 - inset, math.pi
    if side == "west":
        return cx - w / 2 + inset, cz - off, math.pi / 2
    return cx + w / 2 - inset, cz - off, -math.pi / 2


def _pick_props(catalog: Optional[Dict[str, Any]], theme: str, rng: random.Random, n: int) -> List[Dict[str, Any]]:
    if not catalog:
        return []
    models = [m for m in catalog.get("models", []) if m.get("kind") in ("prop", "vehicle", "nature")]
    words = [w for w in re.findall(r"[a-z]+", theme.lower()) if len(w) > 2]
    scored = []
    for m in models:
        text = (m.get("name", "") + " " + m.get("prompt", "")).lower()
        score = sum(2 for w in words if w in text) + rng.random()
        scored.append((score, m))
    scored.sort(key=lambda s: -s[0])
    pool = [m for _, m in scored[: max(6, n)]]
    return [rng.choice(pool) for _ in range(n)] if pool else []


def _best_model(catalog: Optional[Dict[str, Any]], kind: str, words: Tuple[str, ...] = ()) -> Optional[Dict[str, Any]]:
    if not catalog:
        return None
    cands = [m for m in catalog.get("models", []) if m.get("kind") == kind]
    if words:
        named = [m for m in cands if any(w in (m["name"] + m["prompt"]).lower() for w in words)]
        cands = named or cands
    def score(m):
        clips = " ".join(m.get("clips") or []).lower()
        sc = len(m.get("clips") or [])
        if kind == "enemy":
            sc += 6 * sum(1 for w in ("walk", "attack", "death") if w in clips)
        if kind == "weapon":
            sc += 4 * sum(1 for w in ("shoot", "fire", "reload") if w in clips)
        core = [t for t in re.findall(r"[a-z]+", m.get("name", "").lower()) if t not in ("animated", "anim", "ps", "glb")]
        if words and core and core[0] in words and len(core) == 1:
            sc += 20  # "zombie_animated" is the plain zombie
        return sc
    return max(cands, key=score) if cands else None


def build_auto_map(name: str, rooms: int = 4, theme: str = "abandoned town", seed: Optional[int] = None,
                   catalog: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A playable zombies map: a chain of rooms joined by buyable doors, windows on outer walls,
    wall weapons, perks behind power, a mystery crate, an Overcharger, and props from the library."""
    if seed is None:
        import hashlib
        _digest = hashlib.sha256(f"{name.strip().lower()}|{int(rooms)}|{theme.strip().lower()}|auto_map".encode("utf-8")).digest()
        seed = int.from_bytes(_digest[:4], "big") & 0x7FFFFFFF
    rng = random.Random(seed)
    rooms = max(1, min(int(rooms), 9))
    lv = blank_level(name)
    lv["description"] = f"Auto-built {rooms}-room map ({theme})"
    lv["zones"] = []
    wall_col = rng.choice(["#6b6258", "#5d6670", "#74695a", "#59605a"])
    floor_col = rng.choice(["#3f3a33", "#40443f", "#3b3f46"])
    size = 14.0
    gap = size  # rooms tile edge to edge
    # snake layout on a 3-wide grid
    cells = []
    for i in range(rooms):
        row, col = divmod(i, 3)
        if row % 2:
            col = 2 - col
        cells.append((col, row))
    centers = [((c - 1) * gap, -r * gap) for c, r in cells]
    openings: List[Dict[str, List[Tuple[float, float, str]]]] = [dict() for _ in range(rooms)]
    doors = []
    for i in range(1, rooms):
        (c0, r0), (c1, r1) = cells[i - 1], cells[i]
        if r0 == r1:
            side_a, side_b = ("east", "west") if c1 > c0 else ("west", "east")
        else:
            side_a, side_b = "north", "south"
        openings[i - 1].setdefault(side_a, []).append((0.0, 2.4, "door"))
        openings[i].setdefault(side_b, []).append((0.0, 2.4, "door"))
        doors.append((i - 1, side_a, i))
    zone_names = ["Start Room", "Hallway", "Yard", "Workshop", "Garage", "Upstairs", "Cellar", "Chapel", "Lab"]
    for i in range(rooms):
        lv["zones"].append({"id": "start" if i == 0 else f"zone{i}", "name": zone_names[i % len(zone_names)], "active_at_start": i == 0})
    # windows on walls that face outside
    occupied = set(cells)
    step = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}  # rows grow toward -Z (north)
    # sides that touch another room (with or without a door) never get windows: zombies would spawn inside it
    used_sides = [set(o.keys()) | {sd for sd, (dc, dr) in step.items() if (cells[i][0] + dc, cells[i][1] + dr) in occupied}
                  for i, o in enumerate(openings)]
    windows = []
    for i in range(rooms):
        free = [s for s in ("north", "south", "east", "west") if s not in used_sides[i]]
        rng.shuffle(free)
        for s in free[: 2 if i else 2]:
            off = rng.choice([-3.5, 3.5])
            openings[i].setdefault(s, []).append((off, 1.6, "window"))
            windows.append((i, s, off))
    for i, (cx, cz) in enumerate(centers):
        zid = lv["zones"][i]["id"]
        lv["objects"] += _room(cx, cz, size, size, 3.6, zid, wall_col, floor_col, openings[i])
    for a, side, b in doors:
        cx, cz = centers[a]
        x, z, ry = _side_point(cx, cz, size, size, side, 0.0)
        cost = 750 + 250 * (b - 1)
        lv["objects"].append(_ent("door", (x, 0.0, z), ry, cost=cost, opens_zone=lv["zones"][b]["id"], label=f"To {lv['zones'][b]['name']}"))
    for i, side, off in windows:
        cx, cz = centers[i]
        x, z, ry = _side_point(cx, cz, size, size, side, off)
        # spawner faces into the room: its forward is the room's inward normal
        lv["objects"].append(_ent("zombie_spawner", (x, 0.0, z), ry, zone=lv["zones"][i]["id"]))
    sx, sz = centers[0]
    lv["objects"].append(_ent("player_spawn", (sx, 0.0, sz + 3), math.pi, player=1))
    # gameplay pieces spread through the rooms
    buys = ["smg", "shotgun", "rifle"]
    for i, (cx, cz) in enumerate(centers):
        free = [s for s in ("north", "south", "east", "west") if s not in used_sides[i]]
        side = free[0] if free else "south"
        x, z, ry = _side_point(cx, cz, size, size, side, -1.0 if i % 2 else 1.0, inset=0.25)
        if i < len(buys):
            w = next(wp for wp in lv["weapons"] if wp["id"] == buys[i])
            lv["objects"].append(_ent("wall_buy", (x, 1.4, z), ry, weapon=w["id"], cost=w["cost"]))
        lv["objects"].append(_ent("light", (cx, 3.2, cz), 0, intensity=7.0, range=16.0, flicker=rng.random() < 0.3))
    perk_ids = list(PERKS.keys())
    rng.shuffle(perk_ids)
    last = rooms - 1
    lx, lz = centers[last]
    lv["objects"].append(_ent("power_switch", (lx + size / 2 - 0.4, 1.2, lz), -math.pi / 2))
    for i in range(min(rooms, 4)):
        cx, cz = centers[i]
        lv["objects"].append(_ent("perk", (cx - size / 2 + 1.0, 0.0, cz - 4.5), math.pi / 2, perk=perk_ids[i],
                                  cost=[2500, 2000, 3000, 2000][i], requires_power=(i != 0)))
    mx, mz = centers[min(1, last)]
    lv["objects"].append(_ent("mystery_box", (mx + 3, 0.0, mz + 4.5), 0))
    lv["objects"].append(_ent("upgrade_machine", (lx - 3, 0.0, lz - 4.5), 0))
    lv["objects"].append(_ent("ammo_crate", (sx - 4.5, 0.0, sz + 4.5), 0))
    if rooms >= 3:
        tx, tz = centers[rooms // 2]
        lv["objects"].append(_ent("trap", (tx, 0.0, tz), 0))
    # library props
    for prop in _pick_props(catalog, theme, rng, rooms * 3):
        i = rng.randrange(rooms)
        cx, cz = centers[i]
        lv["objects"].append({"id": _uid(), "type": "asset", "asset_id": prop["id"], "name": prop["name"], "glb": prop["glb"],
                              "pos": [round(cx + rng.uniform(-4.5, 4.5), 2), 0.0, round(cz + rng.uniform(-4.5, 4.5), 2)],
                              "rot": [0, round(rng.uniform(0, 6.283), 3), 0], "scale": [1, 1, 1], "fit_height": 0.0,
                              "solid": True, "zone": lv["zones"][i]["id"]})
    zom = _best_model(catalog, "enemy", ("zombie", "walker"))
    if zom:
        lv["enemies"][0]["model_glb"] = zom.get("animated_glb") or zom["glb"]
    brute = _best_model(catalog, "enemy", ("brute", "boss", "juggernaut", "heavy"))
    if brute:
        lv["enemies"][1]["model_glb"] = brute.get("animated_glb") or brute["glb"]
    for w in lv["weapons"]:
        mdl = _best_model(catalog, "weapon", (w["id"],))
        if mdl and w["id"] in (mdl["name"] + mdl["prompt"]).lower():
            w["model_glb"] = mdl.get("animated_glb") or mdl["glb"]
    lv["settings"]["ground_size"] = max(60.0, size * 3 + 30)
    lv = normalize_level(lv)
    # Deterministic object ids so the same name/rooms/theme/seed rebuilds the exact same map
    for idx, obj in enumerate(lv.get("objects", [])):
        if isinstance(obj, dict):
            obj["id"] = f"oa{seed & 0xFFFFFFFF:08x}{idx:04x}"
    return lv


TEMPLATES = {
    "empty": {"label": "Empty map", "desc": "Flat ground, one spawn. Build everything yourself."},
    "starter": {"label": "Zombies starter (3 rooms)", "desc": "Start room, two buyable rooms, windows, perks, power, crate."},
    "auto": {"label": "Auto-build from my assets", "desc": "Pick a room count and theme; props come from your CodeForge library."},
    "arena": {"label": "Open arena", "desc": "Fenced open area with cover, windows all round. Good for survival."},
    "explore": {"label": "Walkaround / showcase", "desc": "No zombies. Walk around and look at your assets in place."},
}


def new_level(template: str, name: str, theme: str = "", rooms: int = 4, seed: Optional[int] = None,
              catalog: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    name = safe_level_name(name)
    if template == "starter":
        lv = build_auto_map(name, rooms=3, theme=theme or "abandoned house", seed=seed if seed is not None else 7, catalog=catalog)
        lv["description"] = "Zombies starter map"
    elif template == "auto":
        lv = build_auto_map(name, rooms=rooms, theme=theme or "abandoned town", seed=seed, catalog=catalog)
    elif template == "arena":
        lv = blank_level(name)
        lv["description"] = "Open arena"
        half = 22.0
        col = "#5d5a52"
        for i in range(4):
            ry = i * math.pi / 2
            cx, cz = math.sin(ry) * half, math.cos(ry) * half
            for off, ln in ((-8.0, 28.4), (15.0, 14.4)):  # one window gap at +6..+8
                px = cx + math.cos(ry) * off
                pz = cz - math.sin(ry) * off
                lv["objects"].append(_brush("wall", (px, 0, pz), (ln, 3.0, 0.4), col, ry))
            wx, wz = cx + math.cos(ry) * 7.0, cz - math.sin(ry) * 7.0
            lv["objects"].append(_ent("zombie_spawner", (wx, 0, wz), ry + math.pi, zone="start"))
        rng = random.Random(seed or 3)
        for _ in range(10):
            lv["objects"].append(_brush("box", (rng.uniform(-15, 15), 0, rng.uniform(-15, 15)), (rng.uniform(1, 3), rng.uniform(0.9, 1.4), rng.uniform(1, 3)), "#6e6250", rng.uniform(0, 3)))
        lv["objects"].append(_ent("player_spawn", (0, 0, 0), 0))
        lv["objects"].append(_ent("mystery_box", (0, 0, -8), 0))
        lv["objects"].append(_ent("wall_buy", (-21.6, 1.4, 4), math.pi / 2, weapon="smg", cost=1000))
        lv["objects"].append(_ent("perk", (18, 0, -18), -math.pi / 4, perk="iron_hide", requires_power=False))
        lv["objects"].append(_ent("light", (0, 8, 0), 0, intensity=14.0, range=40.0))
        for prop in _pick_props(catalog, theme or "barrel crate car", rng, 6):
            lv["objects"].append({"id": _uid(), "type": "asset", "asset_id": prop["id"], "name": prop["name"], "glb": prop["glb"],
                                  "pos": [round(rng.uniform(-16, 16), 2), 0.0, round(rng.uniform(-16, 16), 2)],
                                  "rot": [0, round(rng.uniform(0, 6.283), 3), 0], "scale": [1, 1, 1], "fit_height": 0.0,
                                  "solid": True, "zone": "start"})
        zom = _best_model(catalog, "enemy", ("zombie",))
        if zom:
            lv["enemies"][0]["model_glb"] = zom.get("animated_glb") or zom["glb"]
    elif template == "explore":
        lv = blank_level(name, mode="explore")
        lv["description"] = "Walkaround showcase"
        lv["settings"].update({"sky_top": "#5b8bd6", "sky_bottom": "#cfe0f5", "fog_color": "#b8c8dc", "fog_density": 0.008,
                               "ambient": 0.6, "sun_color": "#fff4e0", "sun_intensity": 1.6, "ground_color": "#5f7a45"})
        lv["objects"].append(_ent("player_spawn", (0, 0, 8), math.pi))
        rng = random.Random(seed or 5)
        models = (catalog or {}).get("models", [])[:16]
        for i, m in enumerate(models):
            ang = i / max(1, len(models)) * math.tau
            lv["objects"].append({"id": _uid(), "type": "asset", "asset_id": m["id"], "name": m["name"], "glb": m["glb"],
                                  "pos": [round(math.sin(ang) * 14, 2), 0.0, round(math.cos(ang) * 14, 2)],
                                  "rot": [0, round(ang + math.pi, 3), 0], "scale": [1, 1, 1], "fit_height": 0.0,
                                  "solid": True, "zone": "start"})
    else:
        lv = blank_level(name)
        lv["objects"].append(_ent("player_spawn", (0, 0, 0), 0))
    lv["name"] = name
    return normalize_level(lv)


# --------------------------------------------------------------------------------------------
# Export a standalone game folder
# --------------------------------------------------------------------------------------------

PLAY_SERVER = '''"""Serve this folder and open the game (browsers block ES modules from file://).
Usage: python play_server.py [port] [--no-browser]"""
import http.server, socketserver, webbrowser, os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
args = [a for a in sys.argv[1:] if not a.startswith("--")]
port = int(args[0]) if args else 8900


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".glb": "model/gltf-binary", ".json": "application/json", ".wav": "audio/wav"}

    def log_message(self, *a):
        pass


httpd = None
for p in range(port, port + 20):
    try:
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", p), Handler)
        break
    except OSError:
        continue
if httpd is None:
    sys.exit("No free port found")
url = f"http://127.0.0.1:{p}/index.html"
print("Playing at", url, "- close this window to stop.", flush=True)
if "--no-browser" not in sys.argv:
    webbrowser.open(url)
httpd.serve_forever()
'''

GAME_HTML = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>html,body{{margin:0;height:100%;background:#000;overflow:hidden;font-family:system-ui,sans-serif}}#game{{position:fixed;inset:0}}</style>
<script type="importmap">{{"imports":{{"three":"./engine/vendor/three/build/three.module.js","three/addons/":"./engine/vendor/three/examples/jsm/","three-mesh-bvh":"./engine/vendor/three-mesh-bvh/build/index.module.js"}}}}</script>
</head><body><div id="game"></div>
<script type="module">
import {{ startGame }} from './engine/cf_runtime.js';
const level = await (await fetch('./level.json')).json();
startGame(document.getElementById('game'), level, {{ standalone: true }});
</script></body></html>
'''


def _collect_urls(lv: Dict[str, Any]) -> List[str]:
    urls = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str) and (v.startswith("/output/") or v.startswith("/api/levels/source-file/")):
            urls.append(v)  # any field that points at a CodeForge file (models, textures, sounds, music)
    walk(lv)
    return sorted(set(urls))


def resolve_asset_url(url: str, output_dir: Path) -> Optional[Path]:
    if url.startswith("/output/"):
        p = (output_dir / url[len("/output/"):]).resolve()
        return p if p.is_file() and output_dir.resolve() in p.parents else None
    m = re.match(r"^/api/levels/source-file/(\d+)/(.+)$", url)
    if m:
        try:
            return resolve_source_file(int(m.group(1)), m.group(2))
        except Exception:
            return None
    return None


def export_level(name: str, dest_folder: str, output_dir: Path) -> Dict[str, Any]:
    lv = load_level(name)
    issues = [i for i in validate_level(lv) if i["level"] == "error"]
    dest = Path(dest_folder).expanduser().resolve()
    game_dir = dest if dest.name == lv["name"] else dest / lv["name"]
    (game_dir / "assets").mkdir(parents=True, exist_ok=True)
    (game_dir / "engine").mkdir(exist_ok=True)
    mapping, missing = {}, []
    for url in _collect_urls(lv):
        src = resolve_asset_url(url, output_dir)
        if not src:
            missing.append(url)
            continue
        if url.startswith("/output/"):
            tag = f"{src.parent.name}_{src.name}"
        else:
            m = re.match(r"^/api/levels/source-file/(\d+)/(.+)$", url)
            tag = f"src{m.group(1)}_{m.group(2)}" if m else src.name
        fn = re.sub(r"[^a-zA-Z0-9_.-]+", "_", tag)[-120:]
        shutil.copy2(src, game_dir / "assets" / fn)
        mapping[url] = f"assets/{fn}"

    def rewrite(v):
        if isinstance(v, dict):
            return {k: rewrite(x) for k, x in v.items()}
        if isinstance(v, list):
            return [rewrite(x) for x in v]
        if isinstance(v, str) and v in mapping:
            return mapping[v]
        return v
    out = rewrite(lv)
    (game_dir / "level.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    shutil.copy2(WEB_DIR / "js" / "engine" / "cf_runtime.js", game_dir / "engine" / "cf_runtime.js")
    # three.js ships with the game, so it plays offline
    if (game_dir / "engine" / "vendor").exists():
        shutil.rmtree(game_dir / "engine" / "vendor")
    shutil.copytree(WEB_DIR / "vendor", game_dir / "engine" / "vendor")
    title = (lv.get("description") or lv["name"]).replace("<", "").replace(">", "")
    (game_dir / "index.html").write_text(GAME_HTML.format(title=f"{lv['name']} - CodeForge"), encoding="utf-8")
    (game_dir / "play_server.py").write_text(PLAY_SERVER, encoding="utf-8")
    (game_dir / "PLAY.bat").write_text('@echo off\r\ncd /d "%~dp0"\r\npython play_server.py\r\npause\r\n', encoding="utf-8")
    return {"ok": True, "folder": str(game_dir), "copied": len(mapping), "missing": missing,
            "errors": issues, "play": str(game_dir / "PLAY.bat"), "title": title}


MAP_README = """# CodeForge maps for this game

Made with the CodeForge Map Maker ("Export to my game"). Each map is in maps/<name>/: map.json plus
copies of the models, textures and sounds it uses (assets/). Re-exporting a map replaces its folder.

Load one in a three.js game (r160 or newer):

1. Add three-mesh-bvh to the page's import map, next to "three":
     "three-mesh-bvh": "./codeforge/vendor/three-mesh-bvh/build/index.module.js"
2. In the game code:
     import { loadCodeForgeMap } from './codeforge/cf_map.js';
     const map = await loadCodeForgeMap('./codeforge/maps/<name>/map.json', { scene });

`map` gives you the spawn point, groundAt() for floors/stairs, collide() for walls, nav.steer() for
enemy path finding (climbs stairs), the zombie windows, the buyable doors and the machines. The
comment at the top of cf_map.js shows the per-frame calls. The game keeps its own rules and HUD.
"""


def export_map_for_game(name: str, game_folder: str, output_dir: Path) -> Dict[str, Any]:
    """Adds a map to an existing three.js game: <game>/codeforge/maps/<name>/map.json + assets, and
    the loader (cf_map.js, which builds the scenery with cf_runtime.js) next to them."""
    lv = load_level(name)
    issues = [i for i in validate_level(lv) if i["level"] == "error"]
    game = Path(game_folder).expanduser().resolve()
    if not game.is_dir():
        raise FileNotFoundError(f"game folder not found: {game}")
    cf = game / "codeforge"
    map_dir = cf / "maps" / lv["name"]
    if map_dir.exists():
        shutil.rmtree(map_dir)
    (map_dir / "assets").mkdir(parents=True)
    mapping, missing = {}, []
    for url in _collect_urls(lv):
        src = resolve_asset_url(url, output_dir)
        if not src:
            missing.append(url)
            continue
        if url.startswith("/output/"):
            tag = f"{src.parent.name}_{src.name}"
        else:
            m = re.match(r"^/api/levels/source-file/(\d+)/(.+)$", url)
            tag = f"src{m.group(1)}_{m.group(2)}" if m else src.name
        fn = re.sub(r"[^a-zA-Z0-9_.-]+", "_", tag)[-120:]
        shutil.copy2(src, map_dir / "assets" / fn)
        mapping[url] = f"assets/{fn}"

    def rewrite(v):
        if isinstance(v, dict):
            return {k: rewrite(x) for k, x in v.items()}
        if isinstance(v, list):
            return [rewrite(x) for x in v]
        if isinstance(v, str) and v in mapping:
            return mapping[v]
        return v
    out = rewrite(lv)
    out["format"] = "codeforge-map/1"
    (map_dir / "map.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for fn in ("cf_runtime.js", "cf_map.js"):
        shutil.copy2(WEB_DIR / "js" / "engine" / fn, cf / fn)
    bvh = cf / "vendor" / "three-mesh-bvh"
    if bvh.exists():
        shutil.rmtree(bvh)
    shutil.copytree(WEB_DIR / "vendor" / "three-mesh-bvh", bvh)
    (cf / "README.md").write_text(MAP_README, encoding="utf-8")
    return {"ok": True, "folder": str(map_dir), "map_url": f"./codeforge/maps/{lv['name']}/map.json",
            "copied": len(mapping), "missing": missing, "errors": issues}
