"""Offline tests for the Map Maker backend (generators/level_studio.py). Run: python tests/test_level_studio.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="cf_levels_"))
os.environ["CODEFORGE_LEVELS_DIR"] = str(TMP / "levels")

from generators import level_studio as L  # noqa: E402

passed = 0


def check(cond, msg):
    global passed
    if not cond:
        raise AssertionError(msg)
    passed += 1


def fake_library(root: Path) -> Path:
    """A tiny output/ folder with one model, one texture and one sound."""
    out = root / "output"
    glb = b"glTF" + (2).to_bytes(4, "little") + (0).to_bytes(4, "little")
    doc = json.dumps({"asset": {"version": "2.0"}, "animations": [{"name": "walk"}, {"name": "attack"}, {"name": "death"}]}).encode()
    doc += b" " * ((4 - len(doc) % 4) % 4)
    glb = b"glTF" + (2).to_bytes(4, "little") + (12 + 8 + len(doc)).to_bytes(4, "little") + len(doc).to_bytes(4, "little") + b"JSON" + doc
    for name, cat, files in [
        ("20260101_000000_zombie_walker_0001", "model_3d", {"glb": "zombie.glb", "animated_glb": "zombie_animated.glb"}),
        ("20260101_000001_oil_barrel_0002", "model_3d", {"glb": "barrel.glb"}),
        ("20260101_000002_brick_wall_0003", "texture_2d", {"diff": "brick_diff.png"}),
        ("20260101_000003_groan_0004", "audio_sfx", {"audio": "groan.wav"}),
    ]:
        d = out / name
        d.mkdir(parents=True)
        for fn in files.values():
            (d / fn).write_bytes(glb if fn.endswith(".glb") else b"x")
        (d / "recipe.json").write_text(json.dumps({"id": name, "spec": {"category": cat, "filename_slug": name.split("_", 2)[2], "prompt": name}, "files": files}))
    return out


def main():
    out = fake_library(TMP)
    cat = L.asset_catalog(out)
    check(len(cat["models"]) == 2 and len(cat["textures"]) == 1 and len(cat["sounds"]) == 1, f"catalog counts {[(k, len(v)) for k, v in cat.items()]}")
    zom = next(m for m in cat["models"] if m["kind"] == "enemy")
    check(zom["clips"] == ["walk", "attack", "death"], f"clip names read from the GLB: {zom['clips']}")
    check(L._guess_kind("ps3_scar_anim") == "weapon" and L._guess_kind("streetlight") == "prop", "kind guessing uses whole words")

    # every template saves, reloads and passes validation (empty is expected to need a spawner)
    for t in L.TEMPLATES:
        lv = L.new_level(t, f"t_{t}", catalog=cat, seed=1)
        res = L.save_level(lv["name"], lv)
        errors = [i for i in res["issues"] if i["level"] == "error"]
        if t == "empty":
            check(any("spawner" in e["message"].lower() for e in errors), "empty zombies map flags the missing spawner")
        else:
            check(not errors, f"template {t} has errors: {errors}")
        again = L.load_level(lv["name"])
        check(len(again["objects"]) == len(lv["objects"]), f"template {t} round-trips")
    auto = L.load_level("t_auto")
    check(auto["enemies"][0]["model_glb"].endswith("zombie_animated.glb"), "auto map uses the animated zombie")
    types = {o["type"] for o in auto["objects"]}
    for need in ("player_spawn", "zombie_spawner", "door", "wall_buy", "perk", "mystery_box", "power_switch", "upgrade_machine"):
        check(need in types, f"auto map contains {need}")

    # windows never open into a neighbouring room: each spawn point (outside) must not be inside any floor
    big = L.new_level("auto", "t_big", rooms=7, catalog=cat, seed=4)
    floors = [o for o in big["objects"] if o["type"] == "brush" and o["shape"] == "floor"]
    import math
    for s in (o for o in big["objects"] if o["type"] == "zombie_spawner"):
        ry = s["rot"][1]
        ox, oz = s["pos"][0] - math.sin(ry) * 3.0, s["pos"][2] - math.cos(ry) * 3.0
        inside = any(abs(ox - f["pos"][0]) < f["scale"][0] / 2 and abs(oz - f["pos"][2]) < f["scale"][2] / 2 for f in floors)
        check(not inside, f"spawner {s['id']} spawns zombies inside a room at ({ox:.1f},{oz:.1f})")

    # validation catches broken references
    bad = L.blank_level("bad")
    bad["objects"] = [
        {"id": "d1", "type": "door", "opens_zone": "nowhere", "pos": [0, 0, 0]},
        {"id": "w1", "type": "wall_buy", "weapon": "laser", "pos": [0, 1, 0]},
        {"id": "s1", "type": "zombie_spawner", "zone": "ghost", "pos": [0, 0, 0]},
    ]
    msgs = " | ".join(i["message"] for i in L.validate_level(L.normalize_level(bad)))
    for frag in ("unknown zone 'nowhere'", "'laser' is not in the weapon table", "unknown zone 'ghost'", "No Player Spawn"):
        check(frag in msgs, f"validation reports {frag!r}: {msgs}")

    # names are sanitised, delete is recoverable, duplicate refuses to overwrite
    res = L.save_level("../../evil name", L.blank_level("x"))
    check(res["name"] == "evil_name" and (TMP / "levels" / "evil_name.level.json").exists(), f"unsafe name sanitised: {res['name']}")
    L.duplicate_level("t_arena", "t_arena_copy")
    try:
        L.duplicate_level("t_arena", "t_arena_copy")
        check(False, "duplicate over an existing level should fail")
    except FileExistsError:
        check(True, "")
    moved = L.delete_level("t_arena_copy")
    check(Path(moved["moved_to"]).exists() and not (TMP / "levels" / "t_arena_copy.level.json").exists(), "delete moves to _deleted")

    # extra asset folders: listed, served only inside the folder
    src = TMP / "game_assets"
    src.mkdir()
    (src / "crate.glb").write_bytes(b"glTF")
    L.add_asset_source(str(src))
    check(any(m["name"] == "crate" for m in L.asset_catalog(out)["models"]), "source folder models are listed")
    check(L.resolve_source_file(0, "crate.glb").name == "crate.glb", "source file resolves")
    for evil in ("../levels/t_auto.level.json", "..\\..\\x"):
        try:
            L.resolve_source_file(0, evil)
            check(False, f"path escape allowed: {evil}")
        except (PermissionError, FileNotFoundError):
            check(True, "")

    # export writes a playable folder with every referenced file copied and paths rewritten
    lv = L.load_level("t_auto")
    lv["objects"][0]["texture"] = "/output/20260101_000002_brick_wall_0003/brick_diff.png"
    lv["settings"]["sounds"] = {"zombie": "/output/20260101_000003_groan_0004/groan.wav"}
    L.save_level("t_auto", lv)
    ex = L.export_level("t_auto", str(TMP / "games"), out)
    gd = Path(ex["folder"])
    for fn in ("index.html", "level.json", "engine/cf_runtime.js", "play_server.py", "PLAY.bat"):
        check((gd / fn).exists(), f"export has {fn}")
    check(not ex["missing"], f"no missing files: {ex['missing']}")
    exported = (gd / "level.json").read_text(encoding="utf-8")
    check("/output/" not in exported, "exported level has no /output/ paths left")
    check(ex["copied"] >= 3, f"copied model + texture + sound ({ex['copied']})")
    import ast
    ast.parse((gd / "play_server.py").read_text(encoding="utf-8"))
    check(True, "")
    print(f"test_level_studio: {passed} checks passed")


if __name__ == "__main__":
    main()
