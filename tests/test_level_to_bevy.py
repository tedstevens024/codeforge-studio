"""Phase 7 tests: Map Maker level -> native Bevy scene + Luau survival conversion.

Covers generators/level_to_bevy.py through every entry point:
  - the emitted scenes/*.json validated against the REAL Rust serde schema (field names are
    parsed from engine/src/scene.rs, so the mirror cannot drift silently),
  - brush geometry semantics (bottom-aligned brushes, ramp/stairs/cylinder conversions),
  - library asset copying + path rewriting, gameplay metadata, determinism,
  - engine_bridge.import_map_maker_level compatibility, the MCP convert tool, and the
    POST /api/levels/{name}/to-native endpoint,
  - and (when the engine binary exists) real `--validate-lua`, `--headless-test` and
    `--lua-smoke` runs of the converted scene on a built starter map.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from generators import level_studio as _lvl
from generators import level_to_bevy as l2b

SCENE_RS = (ROOT / "engine" / "src" / "scene.rs").read_text(encoding="utf-8")


def _rust_struct_fields(struct_name: str) -> set:
    m = re.search(r"pub struct " + struct_name + r"\s*\{(.*?)\n\}", SCENE_RS, re.DOTALL)
    assert m, f"struct {struct_name} not found in engine/src/scene.rs"
    return {mm.group(1) for mm in re.finditer(r"pub (\w+)\s*:", m.group(1))}


MANIFEST_FIELDS = _rust_struct_fields("SceneManifest")
ENTITY_FIELDS = _rust_struct_fields("SceneEntity")

# Kinds the engine actually builds (engine/src/main.rs scene match + world.rs make_mesh).
VALID_KINDS = {"box", "sphere", "cylinder", "cone", "plane", "circle", "ring", "capsule", "octahedron",
               "glb", "model", "point_light", "spot_light", "directional_light", "sprite_2d",
               "trigger", "empty", "audio_source"}
VALID_PHYSICS = {"static", "dynamic", "kinematic", "none", ""}


# --------------------------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def env_dirs(tmp_path, monkeypatch):
    levels = tmp_path / "levels"
    output = tmp_path / "output"
    levels.mkdir()
    output.mkdir()
    monkeypatch.setenv("CODEFORGE_LEVELS_DIR", str(levels))
    monkeypatch.setenv("CODEFORGE_OUTPUT_DIR", str(output))
    return {"root": tmp_path, "levels": levels, "output": output, "workspace": tmp_path / "ws"}


def _fake_file(output: Path, asset_id: str, filename: str, payload: bytes = b"codeforge-test-bytes") -> str:
    d = output / asset_id
    d.mkdir(parents=True, exist_ok=True)
    (d / filename).write_bytes(payload + asset_id.encode())
    (d / "recipe.json").write_text(json.dumps({"id": asset_id, "files": {filename: filename}}), encoding="utf-8")
    return f"/output/{asset_id}/{filename}"


def _brush(shape, pos, scale, color="#6b6258", **kw):
    o = {"id": f"b_{shape}_{len(kw)}_{round(pos[0])}_{round(pos[2])}", "type": "brush", "shape": shape,
         "pos": list(pos), "rot": [0, kw.pop("rot_y", 0.0), 0], "scale": list(scale), "color": color,
         "texture": "", "tiling": 2.0, "solid": kw.pop("solid", True), "zone": "start"}
    o.update(kw)
    return o


def _ent(etype, pos, rot_y=0.0, **fields):
    o = {"id": f"e_{etype}", "type": etype, "pos": list(pos), "rot": [0, rot_y, 0], "scale": [1, 1, 1]}
    o.update(fields)
    return o


def _sample_level(name="probe_map", glb_url="", tex_url="", ground_tex="", audio_url="", broken=True):
    """A level exercising every brush shape and every gameplay entity type."""
    lv = _lvl.blank_level(name, "zombies")
    lv["zones"] = [{"id": "start", "name": "Start Room", "active_at_start": True},
                   {"id": "locked", "name": "Locked Room", "active_at_start": False}]
    lv["settings"]["ground_texture"] = ground_tex
    lv["settings"]["ground_tiling"] = 12.0
    objs = [
        _brush("floor", (0, -0.08, 0), (12, 0.1, 12), "#3f3a33"),
        _brush("wall", (0, 0, -6), (12, 3, 0.3), "#6b6258"),
        _brush("wall", (0, 2.2, -6), (2.4, 0.8, 0.3), "#6b6258", part="lintel"),
        _brush("wall", (-4, 0, 2), (4, 3, 0.3), "#6b6258", rot_y=math.pi / 2),
        _brush("box", (3, 0, 3), (1.2, 1.2, 1.2), "#6e6250"),
        _brush("box", (-3, 4, -3), (0.8, 0.8, 0.8), "#a33", solid=False),          # decor: no collider
        _brush("ramp", (5, 0, -2), (2, 1, 4), "#5d5a52"),
        _brush("stairs", (-5, 0, -2), (2, 1.6, 3), "#5d5a52"),
        _brush("cylinder", (4.5, 0, 4.5), (1, 2, 1), "#64666b"),
        _brush("pillar", (-4.5, 0, 4.5), (0.5, 3, 0.5), "#7a7368"),
        _ent("player_spawn", (0, 0, 4)),
        _ent("zombie_spawner", (0, 0, -6), 0.0, zone="start", boards=5, outside=3.0),
        _ent("zombie_spawner", (-6, 0, 0), math.pi / 2, zone="locked", boards=3, outside=2.5),
        _ent("door", (2, 0, -6), 0.0, cost=750, opens_zone="locked", label="Cell Block Door"),
        _ent("wall_buy", (-2, 0, -5.7), 0.0, weapon="smg", cost=1000),
        _ent("perk", (4, 0, 0), -math.pi / 2, perk="iron_hide", cost=2500, requires_power=True),
        _ent("mystery_box", (-4, 0, 4), 0.0, cost=950),
        _ent("power_switch", (5.7, 0, 0), math.pi / 2),
        _ent("upgrade_machine", (0, 0, 5.7), math.pi, cost=5000, requires_power=True),
        _ent("trap", (2, 0, 2), 0.0, cost=1000, requires_power=True),
        _ent("ammo_crate", (-2, 0, 2), 0.0, cost=400),
        _ent("exit", (5.7, 0, 5.7), math.pi, cost=10000, requires_power=True),
        _ent("light", (0, 0, 0), 0.0, color="#ffd9a0", intensity=2.0, range=12.0, flicker=True),
        _ent("sound", (3, 0, -3), 0.0, audio=audio_url, volume=0.5, range=15.0),
    ]
    if glb_url:
        objs.append({"id": "a_crate", "type": "asset", "asset_id": "probe_crate", "name": "probe crate",
                     "glb": glb_url, "pos": [1.5, 0, -1.5], "rot": [0, 0.6, 0], "scale": [1, 1, 1],
                     "fit_height": 1.8, "solid": True, "zone": "start"})
    if broken:
        objs.append({"id": "a_missing", "type": "asset", "asset_id": "nope", "name": "missing prop",
                     "glb": "/output/nope/missing.glb", "pos": [0, 0, 0], "rot": [0, 0, 0],
                     "scale": [1, 1, 1], "solid": True, "zone": "start"})
    lv["objects"] = objs
    if tex_url:
        lv["weapons"][1]["model_glb"] = glb_url or tex_url
        lv["enemies"][0]["model_glb"] = glb_url
    return _lvl.normalize_level(lv)


_SAMPLE_KW = ("glb_url", "tex_url", "ground_tex", "audio_url", "broken")


def _convert(env, name="probe_map", lv=None, **kw):
    if lv is None:
        lv = _sample_level(name, **{k: kw.pop(k) for k in list(kw) if k in _SAMPLE_KW})
        _lvl.save_level(name, lv)
    ws = kw.pop("workspace_root", env["workspace"])
    return l2b.convert_level_to_bevy(name, output_dir=env["output"], workspace_root=ws, **kw)


# --------------------------------------------------------------------------------------------
# schema + geometry
# ---------------------------------------------------------------------------

def test_scene_matches_engine_serde_schema(env_dirs):
    res = _convert(env_dirs)
    scene = res["scene"]
    unknown_top = set(scene) - MANIFEST_FIELDS
    assert not unknown_top, f"scene keys not in SceneManifest: {unknown_top}"
    names = set()
    for ent in scene["entities"]:
        unknown = set(ent) - ENTITY_FIELDS
        assert not unknown, f"entity '{ent.get('name')}' keys not in SceneEntity: {unknown}"
        assert ent["kind"] in VALID_KINDS, f"invalid kind {ent['kind']}"
        assert ent.get("physics", "static") in VALID_PHYSICS, f"invalid physics {ent.get('physics')}"
        pos = ent.get("position")
        assert isinstance(pos, list) and len(pos) == 3 and all(isinstance(v, (int, float)) for v in pos)
        col = ent.get("color")
        if col is not None:
            assert isinstance(col, list) and len(col) == 4 and all(0.0 <= v <= 1.0 for v in col)
        assert ent["name"] not in names, f"duplicate entity name {ent['name']}"
        names.add(ent["name"])
    assert scene["light_units"] == "three"
    assert scene["default_hud"] is False and scene["fly_camera"] is False


def test_brush_geometry_semantics(env_dirs):
    res = _convert(env_dirs)
    scene = res["scene"]
    by_name = {e["name"]: e for e in scene["entities"]}

    wall = by_name["wall_b_wall_1_0_-6"] if "wall_b_wall_1_0_-6" in by_name else next(
        e for e in scene["entities"] if e["name"].startswith("wall_") and abs(e["position"][2] + 6) < 0.01
        and e["scale"][1] == 3 and e["position"][1] == 1.5)
    # bottom-aligned: pos.y is the BOTTOM, so the center sits at y + h/2
    assert abs(wall["position"][1] - 1.5) < 1e-6
    assert wall["physics"] == "static"

    decor = [e for e in scene["entities"] if e["name"].startswith("box_") and e.get("physics") == "none"]
    assert decor, "non-solid brush must convert to physics 'none'"

    ramp = next(e for e in scene["entities"] if e["name"].startswith("ramp_"))
    assert ramp["rotation"][0] < 0, "ramp must tilt up toward local +Z (negative X rotation)"
    assert abs(ramp["scale"][2] - math.hypot(1.0, 4.0)) < 0.01, "ramp slab depth must match the wedge slope length"

    stairs = sorted([e for e in scene["entities"] if e["name"].startswith("stairs_")],
                    key=lambda e: e["name"])
    assert len(stairs) == max(2, round(1.6 / 0.2)), "one box per stair step"
    tops = [e["position"][1] + e["scale"][1] / 2 for e in stairs]
    assert all(b > a for a, b in zip(tops, tops[1:])), "steps must rise toward local +Z"

    cyl = next(e for e in scene["entities"] if e["name"].startswith("cylinder_"))
    assert cyl["kind"] == "cylinder" and abs(cyl["radius"] - 0.5) < 1e-6 and abs(cyl["height"] - 2.0) < 1e-6

    ground = by_name["map_ground"]
    assert ground["kind"] == "box" and ground["physics"] == "static"
    sun = next(e for e in scene["entities"] if e["kind"] == "directional_light")
    assert sun["light_shadows"] is True

    # every gameplay entity type produced an invisible marker (the Luau script draws the real visual)
    markers = [e for e in scene["entities"] if "gameplay" in (e.get("tags") or [])]
    tagged = {t for e in markers for t in e["tags"]}
    for want in ("zombie_spawner", "wall_buy", "perk", "mystery_box", "power_switch",
                 "upgrade_machine", "trap", "ammo_crate", "exit"):
        assert want in tagged, f"no marker for {want}"
    assert all(e["kind"] == "empty" and e["visible"] is False for e in markers)
    doors = [e for e in scene["entities"] if "door" in (e.get("tags") or [])]
    assert doors and doors[0]["physics"] == "static", "closed doors are scene visuals + colliders"


def test_assets_copied_and_paths_rewritten(env_dirs):
    glb = _fake_file(env_dirs["output"], "probe_crate", "model.glb")
    tex = _fake_file(env_dirs["output"], "probe_tex", "brick.png", b"\x89PNG\r\n\x1a\nfake")
    snd = _fake_file(env_dirs["output"], "probe_amb", "hum.wav", b"RIFFfake")
    res = _convert(env_dirs, glb_url=glb, tex_url=tex, ground_tex=tex, audio_url=snd)
    ws = env_dirs["workspace"]

    prop = next(e for e in res["scene"]["entities"] if e["name"] == "prop_a_crate")
    assert prop["kind"] == "glb"
    glb_file = ws / "assets" / prop["glb_path"]
    assert glb_file.is_file(), f"glb not copied to workspace: {glb_file}"
    assert prop["glb_path"].startswith("models/")
    assert prop["fit_height"] == 1.8 and prop["ground"] is True

    ground = next(e for e in res["scene"]["entities"] if e["name"] == "map_ground")
    assert ground["texture"].startswith("textures/") and (ws / "assets" / ground["texture"]).is_file()
    assert ground["uv_repeat"] == [12.0, 12.0]

    sound = next(e for e in res["scene"]["entities"] if e["name"].startswith("sound_"))
    assert sound["kind"] == "audio_source" and sound["audio_path"].startswith("audio/")
    assert sound["audio_loop"] is True

    gameplay = json.loads((ws / "assets" / "data" / "probe_map_gameplay.json").read_text(encoding="utf-8"))
    assert gameplay["weapons"][1]["model_glb"].startswith("models/"), "weapon model URL must be rewritten"
    assert gameplay["enemies"][0]["model_glb"].startswith("models/")

    assert any(c["file"].startswith("models/") for c in res["copied_assets"])
    assert "/output/nope/missing.glb" in res["missing_assets"]
    assert any("missing" in w.lower() or "not found" in w.lower() for w in res["warnings"])
    # the broken prop is skipped, not emitted as a dangling entity
    assert not any(e["name"] == "prop_a_missing" for e in res["scene"]["entities"])


def test_gameplay_metadata(env_dirs):
    res = _convert(env_dirs)
    ws = env_dirs["workspace"]
    gameplay = json.loads((ws / "assets" / "data" / "probe_map_gameplay.json").read_text(encoding="utf-8"))
    ents = gameplay["entities"]
    assert len(ents["spawners"]) == 2 and len(ents["doors"]) == 1
    assert len(ents["wall_buys"]) == len(ents["perks"]) == len(ents["mystery_boxes"]) == 1
    assert len(ents["power_switches"]) == len(ents["upgrade_machines"]) == 1
    assert len(ents["traps"]) == len(ents["ammo_crates"]) == len(ents["exits"]) == 1
    door = ents["doors"][0]
    assert door["cost"] == 750 and door["opens_zone"] == "locked" and door["label"] == "Cell Block Door"
    assert door["name"].startswith("door_") and len(door["pos"]) == 3
    sp = ents["spawners"][0]
    assert sp["zone"] == "start" and sp["boards"] == 5 and sp["outside"] == 3.0
    assert ents["lights"][0]["flicker"] is True and ents["lights"][0]["base"] == 20.0  # 2.0 * LAMP_SCALE 10
    assert gameplay["spawn"]["x"] == 0 and gameplay["spawn"]["z"] == 4
    assert gameplay["ambient"]["hex"].startswith("#") and len(gameplay["ambient"]["hex"]) == 7
    assert gameplay["mode"] == "zombies" and gameplay["rules"]["zombies_base"] == 6
    # scene + script + data all agree on names
    script = (ws / "scripts" / "probe_map_survival.lua").read_text(encoding="utf-8")
    assert "data/probe_map_gameplay.json" in script
    assert res["scene"]["lua_scripts"] == ["scripts/probe_map_survival.lua"]
    assert "__LEVEL__" not in script and "__DATA_FILE__" not in script


def test_determinism_and_options(env_dirs):
    lv = _sample_level("det_map")
    _lvl.save_level("det_map", lv)
    a = l2b.convert_level_to_bevy("det_map", output_dir=env_dirs["output"], workspace_root=env_dirs["workspace"] / "a")
    b = l2b.convert_level_to_bevy("det_map", output_dir=env_dirs["output"], workspace_root=env_dirs["workspace"] / "b")
    assert a["scene"] == b["scene"] and a["entity_count"] == b["entity_count"]
    sa = (env_dirs["workspace"] / "a" / "scenes" / a["scene_file"]).read_text(encoding="utf-8")
    sb = (env_dirs["workspace"] / "b" / "scenes" / b["scene_file"]).read_text(encoding="utf-8")
    assert sa == sb, "conversion must be byte-identical for identical input"

    bare = l2b.convert_level_to_bevy("det_map", output_dir=env_dirs["output"],
                                     workspace_root=env_dirs["workspace"] / "c", write_script=False)
    assert bare["script_file"] is None and bare["gameplay_data"] is None
    assert not bare["scene"].get("lua_scripts")
    assert not (env_dirs["workspace"] / "c" / "scripts" / "det_map_survival.lua").exists()

    custom = l2b.convert_level_to_bevy("det_map", output_dir=env_dirs["output"],
                                       workspace_root=env_dirs["workspace"] / "d", scene_name="custom name.json")
    assert custom["scene_file"] == "custom_name.json"
    assert (env_dirs["workspace"] / "d" / "scenes" / "custom_name.json").is_file()

    with pytest.raises(FileNotFoundError):
        l2b.convert_level_to_bevy("does_not_exist", output_dir=env_dirs["output"], workspace_root=env_dirs["workspace"])


# --------------------------------------------------------------------------------------------
# every entry point
# ---------------------------------------------------------------------------

def test_import_map_maker_level_compat(env_dirs, monkeypatch):
    from generators import engine_bridge
    ws = env_dirs["workspace"]
    (ws / "scenes").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(l2b, "get_workspace_paths",
                        lambda: {"scenes": ws / "scenes", "scripts": ws / "scripts", "shaders": ws / "shaders",
                                 "prefabs": ws / "prefabs", "assets": env_dirs["output"], "levels": env_dirs["levels"]})
    _lvl.save_level("compat_map", _sample_level("compat_map"))
    res = engine_bridge.import_map_maker_level("compat_map")
    assert res["ok"] and res["scene_file"] == "compat_map.json" and res["entity_count"] >= 2
    assert (ws / "scenes" / "compat_map.json").is_file()
    assert (ws / "scripts" / "compat_map_survival.lua").is_file()
    assert "scene" in res and "script_file" in res
    # file-name forms must work too (old copilot callers pass stems)
    res2 = engine_bridge.import_map_maker_level("compat_map.level.json")
    assert res2["ok"] and res2["scene_file"] == "compat_map.json"


def test_mcp_convert_tool(env_dirs, monkeypatch):
    sys.path.insert(0, str(ROOT / "tools"))
    import importlib
    import mcp_server
    importlib.reload(mcp_server)
    ws = env_dirs["workspace"]
    monkeypatch.setattr(l2b, "get_workspace_paths",
                        lambda: {"scenes": ws / "scenes", "scripts": ws / "scripts", "shaders": ws / "shaders",
                                 "prefabs": ws / "prefabs", "assets": env_dirs["output"], "levels": env_dirs["levels"]})
    _lvl.save_level("mcp_map", _sample_level("mcp_map"))
    res = mcp_server._tool_convert_level_to_bevy({"level_name": "mcp_map"})
    assert res["ok"] and res["scene_file"] == "mcp_map.json" and res["script_file"] == "mcp_map_survival.lua"
    with pytest.raises(Exception):
        mcp_server._tool_convert_level_to_bevy({"level_name": "../escape"})


def test_server_endpoint(env_dirs, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    ws = env_dirs["workspace"]
    monkeypatch.setattr(server, "OUTPUT_DIR", env_dirs["output"])
    monkeypatch.setattr(l2b, "get_workspace_paths",
                        lambda: {"scenes": ws / "scenes", "scripts": ws / "scripts", "shaders": ws / "shaders",
                                 "prefabs": ws / "prefabs", "assets": env_dirs["output"], "levels": env_dirs["levels"]})
    _lvl.save_level("api_map", _sample_level("api_map"))
    client = TestClient(server.app)
    r = client.post("/api/levels/api_map/to-native", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["scene_file"] == "api_map.json" and body["script_file"] == "api_map_survival.lua"
    assert body["entity_count"] >= 20
    r2 = client.post("/api/levels/api_map/to-native", json={"write_script": False})
    assert r2.status_code == 200 and r2.json()["script_file"] is None
    r3 = client.post("/api/levels/no_such_level/to-native", json={})
    assert r3.status_code == 404


# --------------------------------------------------------------------------------------------
# real engine verification (skipped when no binary / opted out)
# ---------------------------------------------------------------------------

ENGINE_SKIP = os.environ.get("CODEFORGE_SKIP_ENGINE_TESTS", "") == "1"


def _engine_binary():
    if ENGINE_SKIP:
        return None
    from generators import engine_bridge
    return engine_bridge.get_engine_binary()


def _last_json(text):
    for ln in reversed((text or "").splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except Exception:
                continue
    return None


def test_engine_headless_and_smoke_on_starter_map(env_dirs):
    exe = _engine_binary()
    if exe is None:
        pytest.skip("engine binary not available (set CODEFORGE_SKIP_ENGINE_TESTS=1 or build engine/)")
    # a real starter map: rooms, walls with window gaps, spawners, doors, perks, power, crate
    lv = _lvl.new_level("starter", "engine_probe", theme="abandoned house", rooms=3, seed=7, catalog=None)
    _lvl.save_level("engine_probe", lv)
    ws = env_dirs["workspace"]
    res = l2b.convert_level_to_bevy("engine_probe", output_dir=env_dirs["output"], workspace_root=ws)
    scene_path = Path(res["scene_path"])
    script_path = Path(res["script_path"])
    assert scene_path.is_file() and script_path.is_file()
    assert res["gameplay_counts"]["spawners"] >= 1

    v = _last_json(subprocess.run([str(exe), "--validate-lua", str(script_path)],
                                  capture_output=True, text=True, timeout=120, cwd=str(ROOT / "engine")).stdout)
    assert v and v.get("ok"), f"Luau validation failed: {v}"

    h = _last_json(subprocess.run([str(exe), "--scene", str(scene_path), "--headless-test"],
                                  capture_output=True, text=True, timeout=300, cwd=str(ROOT / "engine")).stdout)
    assert h, "engine headless test produced no report"
    assert h.get("ok"), f"headless test failed: {h.get('lua_errors')}"
    assert h.get("entities_in_scene", 0) >= 10
    assert h.get("lua_scripts_loaded", 0) >= 1

    s = _last_json(subprocess.run([str(exe), "--scene", str(scene_path), "--lua-smoke", "300"],
                                  capture_output=True, text=True, timeout=300, cwd=str(ROOT / "engine")).stdout)
    assert s, "lua smoke produced no report"
    assert not s.get("errors"), f"lua smoke errors: {s['errors'][:5]}"
    assert not s.get("missing_assets"), f"missing assets: {s['missing_assets'][:5]}"