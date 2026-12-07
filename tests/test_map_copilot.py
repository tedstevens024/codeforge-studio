"""Map Maker Copilot tools: build a two-room, two-floor map through actions only and check the result."""
import math
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CODEFORGE_LEVELS_DIR", tempfile.mkdtemp(prefix="cf_mapcop_"))

from generators import level_studio as L  # noqa: E402
from generators import map_copilot as M  # noqa: E402

# keep test runs out of the real AI memory: failures, auto lessons and wins go to a temp folder
import tempfile as _tf  # noqa: E402
from pathlib import Path as _P  # noqa: E402
import generators.ai_memory as _mem  # noqa: E402
import generators.ai_lessons as _les  # noqa: E402
_tmp = _P(_tf.mkdtemp(prefix="cf_mem_"))
_mem.FAILURE_FILE = _tmp / "fails.jsonl"
_mem.MEMORY_FILE = _tmp / "wins.json"
_les.LESSONS_FILE = _tmp / "auto.md"

CATALOG = {
    "models": [
        {"id": "a1", "name": "curved_sandbag_barricade_wall", "prompt": "curved sandbag barricade wall", "kind": "prop", "glb": "/output/a1/s.glb", "animated_glb": "", "clips": []},
        {"id": "a2", "name": "zombie_3d_gameready", "prompt": "zombie", "kind": "enemy", "glb": "/output/a2/z.glb", "animated_glb": "/output/a2/za.glb", "clips": ["walk", "attack", "death"]},
        {"id": "a3", "name": "ps2_tactical_9mm_semi_pistol", "prompt": "pistol", "kind": "weapon", "glb": "/output/a3/p.glb", "animated_glb": "/output/a3/pa.glb", "clips": ["shoot", "reload"]},
        {"id": "a4", "name": "stacked_pile_of_burlap_grain_sacks", "prompt": "grain sacks", "kind": "prop", "glb": "/output/a4/g.glb", "animated_glb": "", "clips": []},
    ],
    "textures": [{"id": "t1", "name": "weathered_dark_wooden_floor_planks", "prompt": "", "url": "/output/t1/planks.png"}],
    "sounds": [{"id": "s1", "name": "slow_flowing_river_water_ambience", "prompt": "", "url": "/output/s1/r.wav"}],
}

passed = 0


def check(cond, msg):
    global passed
    assert cond, msg
    passed += 1


def run(lv, actions):
    res = M.run_map_actions(lv, actions, CATALOG)
    for r in res["results"]:
        if not r["ok"]:
            raise AssertionError(f"{r['action']} failed: {r['summary']}")
    return res


def walls(lv, room=None):
    return [o for o in lv["objects"] if o.get("type") == "brush" and o.get("shape") == "wall" and (room is None or o.get("room") == room)]


def main():
    lv = L.blank_level("t")
    run(lv, [
        {"action": "add_zone", "id": "boathouse", "name": "Boathouse"},
        {"action": "add_zone", "id": "loft", "name": "Loft"},
        {"action": "add_room", "id": "mill", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.6, "zone": "start", "ceiling": False, "floor_texture": "planks"},
        {"action": "add_room", "id": "boat", "x": 10, "z": 0, "w": 8, "d": 10, "h": 3.6, "zone": "boathouse"},
    ])
    check(len(lv["rooms"]) == 2, "two rooms recorded")
    # boat's west wall is mill's east wall: it must not be built twice
    east_line = [o for o in walls(lv) if abs(o["pos"][0] - 6) < 0.05 and abs(o["rot"][1] - math.pi / 2) < 0.01]
    check(len(east_line) == 1, f"shared wall built once (got {len(east_line)})")
    mill_floor = next(o for o in lv["objects"] if o.get("room") == "mill" and o.get("shape") == "floor")
    check(mill_floor["texture"] == "/output/t1/planks.png", "floor texture resolved by name")

    run(lv, [{"action": "add_door", "room": "mill", "side": "east", "offset": 0, "cost": 750, "opens_zone": "boathouse", "label": "Clear debris"}])
    line = sorted([o for o in walls(lv) if abs(o["pos"][0] - 6) < 0.05], key=lambda o: o["pos"][2])
    full = [o for o in line if not o.get("part")]
    check(len(full) == 2 and any(o.get("part") == "lintel" for o in line), "door cut the shared wall into two pieces + lintel")
    gap = abs(full[1]["pos"][2] - full[0]["pos"][2]) - (full[0]["scale"][0] + full[1]["scale"][0]) / 2
    check(abs(gap - 2.4) < 0.01, f"door gap is 2.4 m (got {gap:.2f})")
    door = next(o for o in lv["objects"] if o.get("type") == "door")
    check(abs(door["pos"][0] - 6) < 0.01 and door["opens_zone"] == "boathouse", "door entity sits in the wall and opens the zone")

    run(lv, [{"action": "add_window", "room": "mill", "side": "north", "offset": -3},
             {"action": "add_window", "room": "mill", "side": "west", "offset": 2}])
    sp = [o for o in lv["objects"] if o.get("type") == "zombie_spawner"]
    check(len(sp) == 2 and all(s["zone"] == "start" for s in sp), "windows add spawners in the room's zone")
    north_sp = next(s for s in sp if abs(s["pos"][2] + 5) < 0.01)
    check(abs(north_sp["pos"][0] + 3) < 0.01, "north window offset -3 is 3 m west")
    west_sp = next(s for s in sp if abs(s["pos"][0] + 6) < 0.01)
    check(abs(west_sp["pos"][2] + 2) < 0.01, "west window offset +2 is 2 m north (z = -2)")

    # upstairs loft over the mill with a stair hole; stairs rise north into it
    run(lv, [
        {"action": "add_room", "id": "loft", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.0, "floor_y": 3.6, "zone": "loft",
         "floor_hole": {"x": 4, "z": -1.5, "w": 2, "d": 5}},
        {"action": "add_stairs", "x": 4, "z": 1.5, "from_y": 0, "to_y": 3.6, "width": 1.6, "length": 5.2, "direction": "north", "zone": "start"},
        {"action": "add_door", "x": 4, "z": 2.0, "y": 0, "rot": 0, "width": 2, "cost": 1000, "opens_zone": "loft"},
    ])
    slabs = [o for o in lv["objects"] if o.get("room") == "loft" and o.get("shape") == "floor"]
    check(len(slabs) == 4, f"upper floor split around the stair hole (got {len(slabs)} slabs)")
    check(all(abs(s["pos"][1] + s["scale"][1] - 3.62) < 0.01 for s in slabs), "upper floor top is at floor_y")
    st = next(o for o in lv["objects"] if o.get("shape") == "stairs")
    # asked for 5.2 m, but the hole's far edge is 5.5 m away: the stairs are fitted to meet the loft floor
    check(abs(st["scale"][2] - 5.5) < 0.01, f"stairs fitted to the floor-hole edge (length {st['scale'][2]})")
    check(abs(st["rot"][1] - math.pi) < 0.01 and abs(st["pos"][2] - (1.5 - 2.75)) < 0.01, "stairs centred along their run, facing north")
    check(st["stair_link"]["top"][1] == 3.6, "stairs record where they land")
    loft_walls = walls(lv, "loft")
    check(len(loft_walls) == 4 and all(abs(w["pos"][1] - 3.6) < 0.01 for w in loft_walls), "loft walls stand on the loft floor")

    run(lv, [
        {"action": "add", "type": "player_spawn", "x": 0, "z": 2, "rot": 180},
        {"action": "add", "type": "wall_buy", "room": "mill", "side": "west", "offset": -2, "weapon": "smg"},
        {"action": "add", "type": "perk", "x": -4, "z": 3, "rot": 90, "perk": "quick_hands"},
        {"action": "add", "type": "light", "x": 0, "z": 0, "intensity": 6},
        {"action": "add", "type": "light", "x": 0, "z": 0, "y": 6.2, "intensity": 5},
        {"action": "place_model", "model": "sandbag", "x": 0, "z": 8, "height": 1.0},
        {"action": "scatter_models", "model": "grain sacks", "room": "loft", "count": 3},
        {"action": "set_weapon_model", "weapon": "pistol", "model": "pistol"},
        {"action": "set_enemy_model", "enemy": "walker", "model": "zombie"},
        {"action": "set_lighting", "preset": "night", "ground_texture": "planks"},
    ])
    wb = next(o for o in lv["objects"] if o.get("type") == "wall_buy")
    check(abs(wb["pos"][0] - (-6 + 0.2)) < 0.01 and abs(wb["pos"][1] - 1.4) < 0.01, "wall buy hangs on the inside of the west wall")
    sacks = [o for o in lv["objects"] if o.get("type") == "asset" and o["name"].startswith("stacked")]
    check(len(sacks) == 3 and all(abs(o["pos"][1] - 3.6) < 0.01 and o["zone"] == "loft" for o in sacks), "scattered props sit on the loft floor")
    check(all(abs(o["pos"][0] - 4) > 0.9 + 1.0 or abs(o["pos"][2] + 1.5) > 2.5 + 0.8 for o in sacks), "props avoid the stair hole")
    check(lv["weapons"][0]["model_glb"] == "/output/a3/pa.glb", "weapon gets the animated model")
    check(lv["enemies"][0]["model_glb"] == "/output/a2/za.glb", "enemy gets the animated model")
    check(lv["settings"]["fog_density"] == 0.035, "night preset applied")

    # bad actions are reported and leave the map untouched
    before = len(lv["objects"])
    res = M.run_map_actions(lv, [
        {"action": "add_door", "room": "mill", "side": "north", "offset": 7},
        {"action": "add_room", "id": "x", "zone": "nowhere"},
        {"action": "place_model", "model": "spaceship"},
        {"action": "add", "type": "wall_buy", "x": 1, "z": 1},
        {"action": "fly"},
    ], CATALOG)
    check(all(not r["ok"] for r in res["results"]) and len(lv["objects"]) == before, "bad actions fail cleanly")
    check("past the end" in res["results"][0]["summary"] and "sandbag" in res["results"][2]["summary"].lower() or "Some models" in res["results"][2]["summary"],
          "errors explain what to do")

    issues = [i for i in L.validate_level(lv) if i["level"] == "error"]
    check(not issues, f"finished map has no errors: {issues}")
    # a stair that stops short of its floor is reported
    gap = L.blank_level("gap")
    run(gap, [{"action": "add_room", "id": "up", "x": 0, "z": 0, "w": 8, "d": 8, "h": 3, "floor_y": 3.6, "zone": "start"},
              {"action": "add_brush", "shape": "stairs", "x": 0, "y": 0, "z": 6, "w": 1.6, "h": 3.6, "d": 3, "rot": 180, "walkable": True}])
    check(any("do not reach a floor" in i["message"] for i in L.validate_level(gap)), "validator flags stairs that miss their floor")
    saved = L.save_level("copilot_test", lv)
    back = L.load_level("copilot_test")
    check(len(back["rooms"]) == 3 and saved["objects"] == len(back["objects"]), "rooms survive save and load")

    # parsing: tags, arrays, trailing commas, bad JSON
    reply, acts = M.parse_map_actions('Building.<map_action>{"action":"add_zone","id":"a",}</map_action>'
                                      '<map_action>[{"action":"validate"},{"action":"validate"}]</map_action><map_action>{oops</map_action>')
    check(reply == "Building." and [a["action"] for a in acts] == ["add_zone", "validate", "validate", "__bad_json__"], f"parser: {acts}")

    reply, acts = M.parse_map_actions('Fixing it.\n{"action":"validate"}\n```json\n[{"action":"add_zone","id":"b"}]\n```')
    check([x["action"] for x in acts] == ["validate", "add_zone"] and reply == "Fixing it.", f"bare actions without tags are run: {acts} {reply!r}")
    res = M.run_map_actions(lv, [{"action": "delete", "ids": ["stairs_1"]}], CATALOG)
    check(not res["results"][0]["ok"] and "key_objects" in res["results"][0]["summary"], "deleting an invented id fails and says where real ids are")
    check(any(k["type"] == "stairs" for k in M.level_summary(lv, CATALOG)["key_objects"]), "the AI sees stairs/doors/windows with their ids")

    # the chat loop with a fake AI
    def fake_ai(system_prompt, user_content, **kw):
        assert "Map Maker Copilot" in system_prompt and "copilot_test" in system_prompt
        return 'Added a light.<map_action>{"action":"add","type":"light","x":2,"z":2}</map_action>'
    out = M.map_copilot_chat("copilot_test", [{"role": "user", "content": "add a light"}], Path(tempfile.mkdtemp()), chat_fn=fake_ai)
    check(out["changed"] and out["actions"][0]["ok"] and out["reply"] == "Added a light.", f"chat loop: {out}")
    check(sum(1 for o in L.load_level("copilot_test")["objects"] if o.get("type") == "light") == 3, "chat result saved")
    # Blackwater Mill fix round: move, auto-facing zombie windows, height-aware window sealing, soft texture miss
    t = L.blank_level("mv")
    run(t, [{"action": "add_room", "id": "mill", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.6, "zone": "start", "ceiling": False},
            {"action": "add", "type": "wall_buy", "room": "mill", "side": "south", "offset": 2, "weapon": "smg"}])
    wb = next(o for o in t["objects"] if o["type"] == "wall_buy")
    run(t, [{"action": "move", "id": wb["id"], "room": "mill", "side": "east", "offset": 1}])
    wbs = [o for o in t["objects"] if o["type"] == "wall_buy"]
    check(len(wbs) == 1 and wbs[0]["id"] == wb["id"] and abs(wbs[0]["pos"][0] - 5.8) < 0.3,
          "move puts a wall weapon on the new wall and keeps one copy with the same id")
    run(t, [{"action": "add", "type": "zombie_spawner", "x": 0, "z": -5, "rot": 180, "zone": "start"}])
    sp = [o for o in t["objects"] if o["type"] == "zombie_spawner"][-1]
    check(abs(sp["rot"][1]) < 0.01, "a zombie window on a wall line is turned to face into the room (AI gave rot 180)")
    run(t, [{"action": "move", "id": sp["id"], "x": -6, "z": 2}])
    check(abs(sp["rot"][1] - math.pi / 2) < 0.01, "a moved zombie window turns to face into the room again")
    r = M.run_map_actions(t, [{"action": "add_brush", "shape": "box", "x": 2, "y": 0, "z": 2, "w": 1, "h": 1, "d": 1,
                               "texture": "plaster"}], CATALOG)["results"][0]
    check(r["ok"] and "plain colour" in r["summary"], "an unknown texture builds the brush with its colour instead of failing")
    t2 = L.blank_level("seal")
    run(t2, [{"action": "add_room", "id": "mill", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.6, "zone": "start", "ceiling": False},
             {"action": "add_window", "room": "mill", "side": "north", "offset": 0}])
    lint = {"id": "up_lintel", "type": "brush", "shape": "wall", "part": "lintel", "pos": [0, 6.4, -5], "rot": [0, 0, 0],
            "scale": [2.4, 0.2, 0.3], "color": "#777777", "zone": "start"}
    t2["objects"].append(lint)
    run(t2, [{"action": "delete", "ids": ["up_lintel"]}])
    check(any(o.get("part") == "sill" for o in t2["objects"]) and any(o["type"] == "zombie_spawner" for o in t2["objects"]),
          "deleting a lintel one floor up leaves the ground-floor window below it alone")
    print(f"test_map_copilot: {passed} checks passed")


if __name__ == "__main__":
    main()
