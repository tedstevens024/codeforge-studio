"""Phase 7: Map Maker level -> native Bevy scene + Luau survival gameplay.

`convert_level_to_bevy(level_name, ...)` is the single entry point used by:
  - `generators.engine_bridge.import_map_maker_level` (AI copilot `engine_import_map` action)
  - `server.py` POST /api/levels/{name}/to-native (Map Maker "Send to Native 3D Engine" button)
  - `cli.py to-bevy <level>`
  - `tools/mcp_server.py` tool `convert_level_to_bevy`

Into the ACTIVE workspace (or an explicit `workspace_root`, used by tests) it writes:
  scenes/<level>.json                 a SceneManifest matching engine/src/scene.rs
  scripts/<level>_survival.lua        generated Luau gameplay (templates/survival_gamemode.luau)
  assets/data/<level>_gameplay.json   entity metadata the script reads with cf.load_json
  assets/{models,textures,audio}/     every referenced library file, copied and path-rewritten

Division of labour with the Luau script (the engine has no scene kind "player"):
  scene JSON = the persistent world: sun, ambient/sky/fog, ground, brushes (all shapes),
               library props, lamps, ambient sounds, closed buyable doors, gameplay markers.
  script     = everything dynamic: player controller, zombie spawners + boards + rounds,
               door buying, wall weapons, perks, mystery crate, power, overcharger, traps,
               ammo crates, extraction, HUD, drops, restart.
"""
from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import level_studio as _lvl
from .security import get_output_dir
from .workspaces import get_workspace_paths
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "survival_gamemode.luau"

# The gameplay entity types the Luau script owns (visuals + logic spawned at on_start).
SCRIPT_ENTITIES = {
    "zombie_spawner": "spawners", "wall_buy": "wall_buys", "perk": "perks",
    "mystery_box": "mystery_boxes", "power_switch": "power_switches",
    "upgrade_machine": "upgrade_machines", "trap": "traps",
    "ammo_crate": "ammo_crates", "exit": "exits",
}
# Marker kinds for solid script entities so the scene still carries their placement for editors/tools.
LAMP_SCALE = 10.0  # Map Maker lamp intensities are small friendly numbers; the browser runtime multiplies by 10.

_HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_]+")


def _hex_to_rgba(h: Any, alpha: float = 1.0) -> List[float]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if not _HEX_RE.match(s):
        return [0.5, 0.5, 0.5, alpha]
    return [int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, alpha]


def _hex_rgb(h: Any) -> List[float]:
    return _hex_to_rgba(h)[:3]


def _mix_hex_to_white(h: Any, t: float) -> List[float]:
    c = _hex_to_rgba(h)[:3]
    return [ch + (1.0 - ch) * t for ch in c]


def _safe_id(value: Any, fallback: str) -> str:
    s = _SAFE_NAME_RE.sub("_", str(value or "")).strip("_")
    return s or fallback


def _sun_position(elevation_deg: float, azimuth_deg: float, radius: float = 80.0) -> List[float]:
    el = math.radians(elevation_deg)
    az = math.radians(azimuth_deg)
    return [radius * math.cos(el) * math.sin(az), radius * math.sin(el), radius * math.cos(el) * math.cos(az)]


class _AssetCopier:
    """Copies referenced library files into <workspace>/assets/{models,textures,audio} once each.

    Level asset references are Studio URLs ("/output/<id>/<file>" or
    "/api/levels/source-file/<i>/<rel>"); the engine resolves paths relative to its asset root,
    so every copy is rewritten to "models/x.glb" / "textures/x.png" / "audio/x.wav".
    """

    _EXT_DIR = {".glb": "models", ".gltf": "models", ".png": "textures", ".jpg": "textures",
                ".jpeg": "textures", ".webp": "textures", ".wav": "audio", ".ogg": "audio", ".mp3": "audio"}

    def __init__(self, assets_root: Path, output_dir: Path):
        self.assets_root = assets_root
        self.output_dir = output_dir
        self._cache: Dict[str, Optional[str]] = {}
        self._used: Dict[str, str] = {}
        self.copied: List[Dict[str, str]] = []
        self.missing: List[str] = []

    def path(self, url: Any) -> str:
        """Engine-relative asset path for a level URL, or "" when empty/unresolvable."""
        url = str(url or "").strip()
        if not url or url.startswith(("models/", "textures/", "audio/", "data/")):
            return url  # already engine-relative (re-conversion of a converted level)
        if url not in self._cache:
            self._cache[url] = self._copy(url)
        rel = self._cache[url]
        if rel is None and url not in self.missing:
            self.missing.append(url)
        return rel or ""

    def _copy(self, url: str) -> Optional[str]:
        src = _lvl.resolve_asset_url(url, self.output_dir)
        if src is None or not src.is_file():
            return None
        ext = src.suffix.lower()
        sub = self._EXT_DIR.get(ext)
        if sub is None:
            return None
        stem = _safe_id(src.stem, "asset")[:48]
        dest_dir = self.assets_root / sub
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = f"{stem}.{ext}"
        same = dest_dir / name
        if same.exists() and _same_file_content(same, src):
            pass
        elif same.exists():  # different file, same name: disambiguate with a short source hash
            digest = abs(hash(url.replace("\\", "/"))) % 0xFFFFF
            name = f"{stem}_{digest:x}.{ext}"
            same = dest_dir / name
            if same.exists() and not _same_file_content(same, src):
                name = f"{stem}_{abs(hash(url)) % 0xFFFFFFFF:x}.{ext}"
                same = dest_dir / name
        else:
            shutil.copy2(src, same)
        key = f"{sub}/{name}"
        if url not in self._used:
            self._used[url] = key
            self.copied.append({"source": url, "file": key})
        return key


def _same_file_content(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


# --------------------------------------------------------------------------------------------
# Scene building
# --------------------------------------------------------------------------------------------

def _brush_uv(o: Dict[str, Any], w: float, h: float, d: float) -> Optional[List[float]]:
    """Box-projected UVs like the browser runtime: world metres / tiling -> texture repeats."""
    if not o.get("texture"):
        return None
    tile = max(0.1, float(o.get("tiling") or 2))
    if o.get("shape") in ("floor",):
        return [max(1.0, round(w / tile, 2)), max(1.0, round(d / tile, 2))]
    return [max(1.0, round(w / tile, 2)), max(1.0, round(h / tile, 2))]


def _brush_entities(o: Dict[str, Any], idx: int, copier: _AssetCopier) -> List[Dict[str, Any]]:
    """One brush -> one or more scene entities. `pos.y` is the BOTTOM of the brush (browser semantics)."""
    shape = str(o.get("shape") or "box")
    p = o.get("pos") or [0.0, 0.0, 0.0]
    rot = o.get("rot") or [0.0, 0.0, 0.0]
    ry = float(rot[1]) if len(rot) > 1 else 0.0
    scale = o.get("scale") or [1.0, 1.0, 1.0]
    w, h, d = (max(0.02, abs(float(v))) for v in scale)
    x, y, z = float(p[0]), float(p[1]), float(p[2])
    color = _hex_to_rgba(o.get("color") or "#888888")
    physics = "static" if o.get("solid", True) is not False else "none"
    texture = copier.path(o.get("texture") or "")
    base: Dict[str, Any] = {"color": color, "physics": physics, "rotation": [0.0, ry, 0.0]}
    if texture:
        base["texture"] = texture
        uv = _brush_uv(o, w, h, d)
        if uv:
            base["uv_repeat"] = uv
    if o.get("emissive"):
        base["emissive"] = _hex_to_rgba(o["emissive"])
        base["emissive_strength"] = 1.0
    name = _safe_id(o.get("id"), f"brush_{idx}")
    fx, fz = math.sin(ry), math.cos(ry)  # local +Z in world space (stairs/ramps rise toward +Z)

    if shape in ("cylinder", "pillar"):
        ent = dict(base, name=f"{shape}_{name}", kind="cylinder", position=[x, y + h / 2, z],
                   scale=[1.0, 1.0, 1.0], radius=round(w / 2, 4), height=round(h, 4), tags=["brush", shape])
        return [ent]
    if shape == "ramp":
        # A slab rotated about X whose TOP face matches the browser wedge slope (front -Z low, back +Z high).
        alpha = math.atan2(h, d)
        length = math.sqrt(h * h + d * d)
        thickness = 0.3
        cy = y + h / 2 - (thickness / 2) * math.cos(alpha)
        cz = z + (thickness / 2) * math.sin(alpha) * fz
        cx = x + (thickness / 2) * math.sin(alpha) * fx
        ent = dict(base, name=f"ramp_{name}", kind="box",
                   position=[round(cx, 4), round(cy, 4), round(cz, 4)],
                   rotation=[round(-alpha, 5), ry, 0.0], scale=[round(w, 4), thickness, round(length, 4)],
                   tags=["brush", "ramp"])
        return [ent]
    if shape == "stairs":
        steps = max(2, min(24, int(round(h / 0.2))))
        sh_total, sd = h / steps, d / steps
        out = []
        for i in range(steps):
            sh = sh_total * (i + 1)
            lz = -d / 2 + sd * (i + 0.5)
            out.append(dict(base, name=f"stairs_{name}_{i}", kind="box",
                            position=[round(x + fx * lz, 4), round(y + sh / 2, 4), round(z + fz * lz, 4)],
                            rotation=[0.0, ry, 0.0], scale=[round(w, 4), round(sh, 4), round(sd, 4)],
                            tags=["brush", "stairs"]))
        return out
    # box / wall / floor (and anything unknown): bottom-aligned box
    ent = dict(base, name=f"{shape}_{name}", kind="box", position=[x, y + h / 2, z],
               scale=[w, h, d], tags=["brush", shape])
    if o.get("part") == "lintel":
        ent["tags"].append("lintel")
    return [ent]


def _prop_entity(o: Dict[str, Any], idx: int, copier: _AssetCopier, warnings: List[str]) -> Optional[Dict[str, Any]]:
    glb = copier.path(o.get("glb") or "")
    if not glb:
        warnings.append(f"Object '{o.get('name') or o.get('id') or idx}': GLB '{o.get('glb')}' not found in the library - skipped.")
        return None
    p = o.get("pos") or [0.0, 0.0, 0.0]
    rot = o.get("rot") or [0.0, 0.0, 0.0]
    ent: Dict[str, Any] = {
        "name": f"prop_{_safe_id(o.get('id'), f'asset_{idx}')}",
        "kind": "glb", "glb_path": glb,
        "position": [float(p[0]), float(p[1]), float(p[2])],
        "rotation": [float(rot[0]) if len(rot) > 0 else 0.0, float(rot[1]) if len(rot) > 1 else 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "physics": "static" if o.get("solid", True) is not False else "none",
        "tags": ["prop"],
    }
    fit = float(o.get("fit_height") or 0.0)
    if fit > 0:
        ent["fit_height"] = round(fit, 3)
        ent["ground"] = True
    else:
        sc = o.get("scale") or [1.0, 1.0, 1.0]
        ent["scale"] = [float(sc[0]), float(sc[1]), float(sc[2])]
    return ent


def _door_entity(o: Dict[str, Any], copier: _AssetCopier) -> Dict[str, Any]:
    """A closed buyable door: visual + static collider in the scene; the script despawns it on purchase."""
    p = o.get("pos") or [0.0, 0.0, 0.0]
    rot = o.get("rot") or [0.0, 0.0, 0.0]
    ry = float(rot[1]) if len(rot) > 1 else 0.0
    width = float(o.get("width") or 2.4)
    height = float(o.get("height") or 2.8)
    depth = float(o.get("depth") or 0.3)
    name = f"door_{_safe_id(o.get('id'), 'door')}"
    glb = copier.path(o.get("asset_glb") or "")
    if glb:
        return {"name": name, "kind": "glb", "glb_path": glb,
                "position": [float(p[0]), float(p[1]), float(p[2])], "rotation": [0.0, ry, 0.0],
                "scale": [1.0, 1.0, 1.0], "fit_height": height, "fit_max": width + 0.2, "ground": True,
                "physics": "static", "tags": ["door", str(o.get("id") or "")]}
    return {"name": name, "kind": "box", "position": [float(p[0]), float(p[1]) + height / 2, float(p[2])],
            "rotation": [0.0, ry, 0.0], "scale": [width, height, depth],
            "color": _hex_to_rgba("#6b4a2f"), "physics": "static", "tags": ["door", str(o.get("id") or "")]}


def _marker_entity(o: Dict[str, Any]) -> Dict[str, Any]:
    """Invisible placement marker for a script-owned gameplay entity (the script draws the real visual)."""
    p = o.get("pos") or [0.0, 0.0, 0.0]
    rot = o.get("rot") or [0.0, 0.0, 0.0]
    return {"name": f"{o['type']}_{_safe_id(o.get('id'), 'ent')}", "kind": "empty",
            "position": [float(p[0]), float(p[1]), float(p[2])],
            "rotation": [0.0, float(rot[1]) if len(rot) > 1 else 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0], "visible": False, "hit": False,
            "tags": ["gameplay", str(o["type"]), str(o.get("id") or "")]}


def build_scene(lv: Dict[str, Any], copier: _AssetCopier, warnings: List[str]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (scene_manifest_dict, gameplay_metadata_dict) for a normalized level."""
    settings = lv.get("settings") or {}
    rules = settings.get("rules") or {}
    entities: List[Dict[str, Any]] = []
    gameplay: Dict[str, Any] = {k: [] for k in SCRIPT_ENTITIES.values()}
    gameplay.update({"doors": [], "lights": [], "flicker_lights": []})

    # ---- sky / fog / light (light_units "three" keeps the browser runtime's numbers) -------------
    ambient = float(settings.get("ambient") if settings.get("ambient") is not None else 0.35)
    ambient_color = _mix_hex_to_white(settings.get("sky_top") or "#0b1020", 0.5)
    scene: Dict[str, Any] = {
        "name": f"Map: {lv.get('name') or 'level'}",
        "version": 3,
        "gravity": [0.0, -9.81, 0.0],
        "light_units": "three",
        "ambient_light": round(ambient * 1.6, 4),          # the browser fill light is ambient * 1.6
        "ambient_color": [round(c, 4) for c in ambient_color],
        "sky_color": _hex_rgb(settings.get("sky_top") or "#0b1020"),
        "fog_color": _hex_rgb(settings.get("fog_color") or "#1a1f2a"),
        "fog_density": float(settings.get("fog_density") if settings.get("fog_density") is not None else 0.025),
        "exposure": 1.2,
        "bloom": 0.06,
        "camera_fov": 72.0, "camera_near": 0.05, "camera_far": 400.0,
        "window_title": str(lv.get("name") or "CodeForge Map"),
        "default_hud": False,                              # the gameplay script draws its own HUD
        "fly_camera": False,
        "entities": entities,
    }

    # ---- sun / moon ------------------------------------------------------------------------------
    entities.append({
        "name": "map_sun", "kind": "directional_light",
        "position": [round(v, 3) for v in _sun_position(float(settings.get("sun_elevation") or 35.0),
                                                        float(settings.get("sun_azimuth") or 140.0))],
        "color": _hex_to_rgba(settings.get("sun_color") or "#9fb4ff"),
        "light_intensity": float(settings.get("sun_intensity") if settings.get("sun_intensity") is not None else 0.6),
        "light_shadows": True,
    })

    # ---- ground ----------------------------------------------------------------------------------
    gsize = float(settings.get("ground_size") or 90.0)
    ground: Dict[str, Any] = {"name": "map_ground", "kind": "box", "position": [0.0, -0.5, 0.0],
                              "scale": [gsize, 1.0, gsize], "color": _hex_to_rgba(settings.get("ground_color") or "#3a3d36"),
                              "physics": "static", "roughness": 0.95}
    gtex = copier.path(settings.get("ground_texture") or "")
    if gtex:
        tiling = float(settings.get("ground_tiling") or 18.0)
        ground["texture"] = gtex
        ground["uv_repeat"] = [tiling, tiling]
    entities.append(ground)

    # ---- objects ---------------------------------------------------------------------------------
    spawn = {"x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0}
    for idx, o in enumerate(lv.get("objects") or []):
        otype = str(o.get("type") or "brush")
        if otype == "brush":
            entities.extend(_brush_entities(o, idx, copier))
        elif otype == "asset":
            ent = _prop_entity(o, idx, copier, warnings)
            if ent:
                entities.append(ent)
        elif otype == "player_spawn":
            if int(o.get("player") or 1) == 1:
                p = o.get("pos") or [0.0, 0.0, 0.0]
                rot = o.get("rot") or [0.0, 0.0, 0.0]
                spawn = {"x": float(p[0]), "y": float(p[1]), "z": float(p[2]),
                         "yaw": (float(rot[1]) if len(rot) > 1 else 0.0) + math.pi}  # spawn faces its +Z
        elif otype == "light":
            p = o.get("pos") or [0.0, 2.4, 0.0]
            name = f"light_{_safe_id(o.get('id'), f'lamp_{idx}')}"
            intensity = float(o.get("intensity") if o.get("intensity") is not None else 1.5) * LAMP_SCALE
            entities.append({"name": name, "kind": "point_light",
                             "position": [float(p[0]), float(p[1]) + 2.4, float(p[2])],
                             "color": _hex_to_rgba(o.get("color") or "#ffd9a0"),
                             "light_intensity": round(intensity, 2),
                             "light_range": float(o.get("range") or 14.0)})
            gameplay["lights"].append({"name": name, "base": round(intensity, 2),
                                       "hex": str(o.get("color") or "#ffd9a0"),
                                       "range": float(o.get("range") or 14.0),
                                       "flicker": bool(o.get("flicker"))})
            if o.get("flicker"):
                gameplay["flicker_lights"].append(name)
        elif otype == "sound":
            audio = copier.path(o.get("audio") or "")
            if not audio:
                if o.get("audio"):
                    warnings.append(f"Sound object '{o.get('id')}': audio '{o.get('audio')}' not found - skipped.")
                continue
            p = o.get("pos") or [0.0, 0.0, 0.0]
            entities.append({"name": f"sound_{_safe_id(o.get('id'), f'amb_{idx}')}", "kind": "audio_source",
                             "position": [float(p[0]), float(p[1]), float(p[2])],
                             "audio_path": audio, "audio_volume": float(o.get("volume") or 0.6),
                             "audio_loop": True, "audio_spatial": True, "hit": False})
        elif otype == "door":
            entities.append(_door_entity(o, copier))
            gameplay["doors"].append({
                "name": f"door_{_safe_id(o.get('id'), 'door')}",
                "pos": [float(v) for v in (o.get("pos") or [0, 0, 0])],
                "rot_y": float((o.get("rot") or [0, 0, 0])[1]) if len(o.get("rot") or []) > 1 else 0.0,
                "cost": float(o.get("cost") or 0), "opens_zone": str(o.get("opens_zone") or ""),
                "label": str(o.get("label") or "Door"),
                "width": float(o.get("width") or 2.4), "height": float(o.get("height") or 2.8),
                "depth": float(o.get("depth") or 0.3)})
        elif otype in SCRIPT_ENTITIES:
            marker = _marker_entity(o)
            entities.append(marker)
            entry: Dict[str, Any] = {"name": marker["name"],
                                     "pos": [float(v) for v in (o.get("pos") or [0, 0, 0])],
                                     "rot_y": float((o.get("rot") or [0, 0, 0])[1]) if len(o.get("rot") or []) > 1 else 0.0}
            fields = _lvl.ENTITY_TYPES[otype]["fields"]
            for fk in fields:
                if fk in ("asset_glb",):
                    entry[fk] = copier.path(o.get(fk) or "")
                elif fk in entry:
                    continue
                else:
                    entry[fk] = o.get(fk, fields[fk])
            gameplay[SCRIPT_ENTITIES[otype]].append(entry)
        else:
            warnings.append(f"Unknown object type '{otype}' (id {o.get('id')}) - skipped.")

    if not any(str(o.get("type")) == "player_spawn" and int(o.get("player") or 1) == 1 for o in lv.get("objects") or []):
        warnings.append("No player spawn placed - the script uses the default spawn point (0, 0, 6).")
        spawn = {"x": 0.0, "y": 0.0, "z": 6.0, "yaw": 0.0}

    # ---- gameplay metadata -------------------------------------------------------------------------
    weapons, enemies = [], []
    for wdef in lv.get("weapons") or []:
        w = dict(wdef)
        w["model_glb"] = copier.path(w.get("model_glb") or "")
        weapons.append(w)
    for edef in lv.get("enemies") or []:
        e = dict(edef)
        e["model_glb"] = copier.path(e.get("model_glb") or "")
        enemies.append(e)
    gameplay_meta = {
        "level": lv.get("name"), "mode": lv.get("mode") or "zombies",
        "generated_by": "codeforge level_to_bevy", "rules": rules,
        "zones": lv.get("zones") or [], "weapons": weapons, "enemies": enemies,
        "perks": {pid: {"label": p["label"], "color": p["color"]} for pid, p in _lvl.PERKS.items()},
        "spawn": spawn,
        "ambient": {"color": [round(c, 4) for c in ambient_color], "brightness": round(ambient * 1.6, 4),
                    "hex": "#{:02x}{:02x}{:02x}".format(*[max(0, min(255, int(round(c * 255)))) for c in ambient_color])},
        "entities": gameplay,
    }
    return scene, gameplay_meta


# --------------------------------------------------------------------------------------------
# Script generation + public entry point
# --------------------------------------------------------------------------------------------

def script_file_name(level_name: str) -> str:
    return f"{_safe_id(level_name, 'level')}_survival.lua"


def render_script(level_name: str) -> str:
    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(f"Survival script template missing: {TEMPLATE_PATH}")
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    data_file = f"{_safe_id(level_name, 'level')}_gameplay.json"
    return template.replace("__LEVEL__", str(level_name)).replace("__DATA_FILE__", data_file)


def convert_level_to_bevy(level_name: str, scene_name: Optional[str] = None, write_script: bool = True,
                          output_dir: Optional[Path] = None, workspace_root: Optional[Path] = None) -> Dict[str, Any]:
    """Convert a Map Maker level into a native scene (+ Luau survival script + gameplay data).

    Raises FileNotFoundError when the level does not exist, ValueError on unusable input.
    """
    lv = _lvl.load_level(level_name)  # normalized; raises FileNotFoundError
    out_dir = Path(output_dir) if output_dir else get_output_dir()

    if workspace_root is not None:
        root = Path(workspace_root).resolve()
        scenes_dir, scripts_dir = root / "scenes", root / "scripts"
    else:
        paths = get_workspace_paths()
        root = paths["scenes"].resolve().parent  # the engine resolves project-relative paths from the scenes/ parent
        scenes_dir, scripts_dir = paths["scenes"], paths["scripts"]
    assets_dir = root / "assets"
    for d in (scenes_dir, scripts_dir, assets_dir / "models", assets_dir / "textures", assets_dir / "audio", assets_dir / "data"):
        d.mkdir(parents=True, exist_ok=True)

    warnings: List[str] = [f"[{i['level']}] {i['message']}" for i in _lvl.validate_level(lv) if i.get("level") == "error"]
    copier = _AssetCopier(assets_dir, out_dir)
    scene, gameplay = build_scene(lv, copier, warnings)

    raw = str(scene_name or lv.get("name") or "level")
    stem = raw[: -len(".json")] if raw.lower().endswith(".json") else raw
    fn = _safe_id(stem, "level") + ".json"

    script_file, data_file = None, None
    if write_script:
        script_file = script_file_name(lv.get("name") or fn[:-5])
        scene["lua_scripts"] = [f"scripts/{script_file}"]

    scene_path = scenes_dir / fn
    scene_path.write_text(json.dumps(scene, indent=2), encoding="utf-8")

    if write_script:
        (scripts_dir / script_file).write_text(render_script(lv.get("name") or fn[:-5]), encoding="utf-8")
        data_name = f"{_safe_id(lv.get('name') or fn[:-5], 'level')}_gameplay.json"
        (assets_dir / "data" / data_name).write_text(json.dumps(gameplay, indent=1), encoding="utf-8")
        data_file = f"data/{data_name}"

    return {
        "ok": True,
        "level": lv.get("name"),
        "scene_file": scene_path.name,
        "scene_path": str(scene_path),
        "script_file": script_file,
        "script_path": str(scripts_dir / script_file) if script_file else None,
        "gameplay_data": data_file,
        "entity_count": len(scene.get("entities") or []),
        "gameplay_counts": {k: len(v) for k, v in (gameplay.get("entities") or {}).items()},
        "copied_assets": copier.copied,
        "missing_assets": copier.missing,
        "warnings": warnings,
        "scene": scene,
        "workspace": str(root),
    }