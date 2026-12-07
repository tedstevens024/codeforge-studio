"""Physical audit (gaps in walls, things inside walls or each other, floating brushes) and the Copilot tools that
keep the AI from making those mistakes. Run: python tests/test_level_audit.py"""
import copy
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CODEFORGE_LEVELS_DIR", tempfile.mkdtemp(prefix="cf_audit_"))

from generators import level_studio as L  # noqa: E402
from generators import map_copilot as M  # noqa: E402

CATALOG = {"models": [], "textures": [], "sounds": []}
passed = 0


def check(cond, msg):
    global passed
    assert cond, msg
    passed += 1
    print("ok -", msg)


def run(lv, actions):
    return M.run_map_actions(lv, actions, CATALOG)


def msgs(lv):
    return [i["message"] for i in L.validate_level(lv)]


lv = L.new_level("empty", "audit")
lv["objects"], lv["rooms"] = [], []
res = run(lv, [
    {"action": "add_zone", "id": "hall", "name": "Hall", "open_at_start": False},
    {"action": "add_room", "id": "mill", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.6, "zone": "start", "ceiling": False},
    {"action": "add_room", "id": "hall", "x": 10, "z": 0, "w": 8, "d": 10, "h": 3.6, "zone": "hall", "ceiling": False},
    {"action": "add_door", "room": "mill", "side": "east", "offset": 0, "cost": 750, "opens_zone": "hall"},
    {"action": "add_window", "room": "mill", "side": "north", "offset": -3},
    {"action": "add", "type": "player_spawn", "x": -2, "z": 2, "rot": 180},
])
check(all(r["ok"] for r in res["results"]), "sealed two-room map builds")
base = msgs(lv)
check(not any("Gap" in m or "inside a wall" in m for m in base), f"sealed map has no gap or overlap errors: {base}")

# a missing wall piece is a gap players and zombies walk through
t = copy.deepcopy(lv)
west = [o for o in t["objects"] if o.get("room") == "mill" and o.get("shape") == "wall" and abs(o["pos"][0] + 6) < 0.2]
t["objects"].remove(west[0])
check(any("Gap in the walls" in m and "west wall of room 'mill'" in m for m in msgs(t)), "removed wall piece is reported as a gap, naming the wall")

# a machine inside a wall, and two machines in each other
t = copy.deepcopy(lv)
t["objects"].append({"id": "p1", "type": "perk", "pos": [-5.9, 0, 0], "rot": [0, 0, 0], "perk": "quick_hands"})
check(any("inside a wall" in m for m in msgs(t)), "perk machine inside a wall is reported")
# the Copilot slides a machine or prop placed on a wall (or in a corner) out into the room and says so
t = copy.deepcopy(lv)
r = run(t, [{"action": "add", "type": "perk", "x": -5.9, "z": 0, "perk": "quick_hands"},
            {"action": "add", "type": "mystery_box", "x": -5.8, "z": 4.8}])["results"]
check(all(x["ok"] and "moved it" in x["summary"] for x in r), f"machines on a wall / in a corner are moved out: {r}")
check(not any("inside a wall" in m for m in msgs(t)), "moved machines are clear of the walls")
t = copy.deepcopy(lv)
t["objects"] += [{"id": "p2", "type": "perk", "pos": [2, 0, 0], "rot": [0, 0, 0]},
                 {"id": "b2", "type": "mystery_box", "pos": [2.5, 0, 0], "rot": [0, 0, 0]}]
check(any("overlaps" in m for m in msgs(t)), "two machines in each other are reported")

t = copy.deepcopy(lv)
r = run(t, [{"action": "add", "type": "perk", "x": 2, "z": 0, "perk": "quick_hands"},
            {"action": "add", "type": "mystery_box", "x": 2.5, "z": 0}])["results"]
check(r[0]["ok"] and not r[1]["ok"] and "collide" in r[1]["summary"], "the Copilot refuses a machine placed in another one")
sp = next(o for o in t["objects"] if o.get("type") == "zombie_spawner")
r = run(t, [{"action": "add", "type": "mystery_box", "x": sp["pos"][0], "z": sp["pos"][2] + 1.0}])["results"][0]
check(not r["ok"] and "Zombie window" in r["summary"], "the Copilot refuses a crate in front of a zombie window")

# a zombie window facing a wall
t = copy.deepcopy(lv)
run(t, [{"action": "add", "type": "zombie_spawner", "x": 0, "z": 4.4, "rot": 0}])
check(any("Zombie window" in m and "blocked" in m for m in msgs(t)), "zombie window landing inside a wall is reported")

# a zombie window in the wall between two rooms brings zombies out of a playable room
t = copy.deepcopy(lv)
run(t, [{"action": "add", "type": "zombie_spawner", "x": 5, "z": 3, "rot": 90}])
check(any("between two rooms" in m for m in msgs(t)), "zombie window with a room behind it is reported")

# add_brush: y is the bottom; a centre-height y is corrected, a floating one refused
t = copy.deepcopy(lv)
r = run(t, [{"action": "add_brush", "shape": "wall", "x": 2, "y": 0.55, "z": 0, "w": 0.2, "h": 1.1, "d": 3}])["results"][0]
rail = t["objects"][-1]
check(r["ok"] and abs(rail["pos"][1]) < 1e-6 and "bottom" in r["summary"], "centre-height y is moved down onto the floor and explained")
r = run(t, [{"action": "add_brush", "shape": "box", "x": 2, "y": 2.0, "z": 2, "w": 1, "h": 1, "d": 1}])["results"][0]
check(not r["ok"] and "float" in r["summary"], "a brush hanging in the air is refused")
t["objects"].append(L._brush("wall", (3, 0.7, -2), (0.2, 1.0, 2), "#777777"))
check(any("floats" in m for m in msgs(t)), "validator reports a floating brush")

# windows: no window on top of another; deleting a zombie window closes the hole
t = copy.deepcopy(lv)
r = run(t, [{"action": "add_window", "room": "mill", "side": "north", "offset": -2}])["results"][0]
check(not r["ok"] and "already a window" in r["summary"], "a window cut into an existing opening is refused")
sp = next(o for o in t["objects"] if o.get("type") == "zombie_spawner")
r = run(t, [{"action": "delete", "ids": [sp["id"]]}])["results"][0]
north = [o for o in t["objects"] if o.get("room") == "mill" and o.get("shape") == "wall" and abs(o["pos"][2] + 5) < 0.2]
check("closed 1 window hole" in r["summary"] and not any(o.get("part") for o in north), "deleting a zombie window seals the wall")
check(not any("Gap" in m for m in msgs(t)), "sealed window leaves no gap")

# deleting a window's sill and lintel by id (what the local AI did) also closes it instead of leaving a hole
t = copy.deepcopy(lv)
parts = [o["id"] for o in t["objects"] if o.get("part") in ("sill", "lintel") and abs(o["pos"][2] + 5) < 0.2]
r = run(t, [{"action": "delete", "ids": parts}])["results"][0]
check("closed 1 window hole" in r["summary"] and not any(o.get("type") == "zombie_spawner" for o in t["objects"])
      and not any("Gap" in m for m in msgs(t)), "deleting a window's sill and lintel seals it and removes its spawner")

# Blackwater Mill review: mistakes the old validator let through
t = copy.deepcopy(lv)
sp = next(o for o in t["objects"] if o.get("type") == "zombie_spawner")
t["objects"] = [o for o in t["objects"] if o.get("part") not in ("sill", "lintel")]   # window gone, spawner kept
t["objects"].append(L._brush("wall", (sp["pos"][0], 0, sp["pos"][2]), (1.6, 3.6, 0.3), "#777777"))
check(any("has no window in the wall" in m for m in msgs(t)), "a zombie spawner left on a solid wall is reported")

t = copy.deepcopy(lv)
for o in t["objects"]:
    if o.get("type") == "zombie_spawner":
        o["pos"][1] = 3.6
    if o.get("part") in ("sill", "lintel"):
        o["pos"][1] += 3.6
check(any("arrive in mid-air" in m for m in msgs(t)), "an upper-floor zombie window with nothing outside is reported")

t = copy.deepcopy(lv)
sp = next(o for o in t["objects"] if o.get("type") == "zombie_spawner")
t["objects"].append({"id": "wb", "type": "wall_buy", "pos": [sp["pos"][0], 1.4, sp["pos"][2] + 0.2], "rot": [0, 0, 0],
                     "weapon": "rifle", "cost": 1400, "zone": "start"})
check(any("hangs in the air" in m for m in msgs(t)), "a wall weapon in a window opening is reported")
t["objects"][-1]["pos"][0] += 3.0
check(not any("hangs in the air" in m for m in msgs(t)), "a wall weapon on a full wall is fine")

t = copy.deepcopy(lv)
wall = next(o for o in t["objects"] if o.get("room") == "mill" and o.get("shape") == "wall" and not o.get("part")
            and o["scale"][0] > 2.5 and abs(o["pos"][2] - 5) < 0.2)
half = copy.deepcopy(wall)
wall["scale"][0], half["scale"][0] = 6.0, 6.0          # two halves with a 0.3 m slit in the middle
wall["pos"][0], half["pos"][0] = -3.15, 3.15
half["id"] = "half"
t["objects"].append(half)
check(any("Slit in the wall" in m for m in msgs(t)), "a thin see-through slit between wall pieces is reported")

t = copy.deepcopy(lv)
r = run(t, [{"action": "add_room", "id": "loft", "x": 0, "z": 0, "w": 12, "d": 10, "h": 3.0, "floor_y": 3.6, "zone": "start",
             "ceiling": True}])["results"][0]
loft_south = [o for o in t["objects"] if o.get("room") == "loft" and o.get("shape") == "wall" and abs(o["pos"][2] + 5) < 0.2]
check(r["ok"] and loft_south and not any("upper-floor wall" in m for m in msgs(t)), "a closed loft passes")
t["objects"].remove(loft_south[0])
check(any("Opening in an upper-floor wall" in m for m in msgs(t)), "a missing loft wall (drop out of the map) is reported")

# the map AI's own new mistakes are logged and become lessons
before = L.validate_level(lv)
after = before + [{"level": "error", "message": "Zombie window at (1, 2) has no window in the wall [id x]"}]
import generators.ai_memory as _mem  # noqa: E402
_mem.FAILURE_FILE = Path(tempfile.mkdtemp()) / "fails.jsonl"
import generators.ai_lessons as _les  # noqa: E402
_les.LESSONS_FILE = Path(tempfile.mkdtemp()) / "auto.md"
check(M.record_map_mistakes(before, after, [{"action": "add_window", "ok": False, "summary": "x"}], "fix it") == 2,
      "new validator errors and failed actions are logged as map mistakes")
check("real window" in _les.lessons_for_task("map") and "you did this recently" in M.load_lessons(),
      "logged map mistakes come back as lessons in the next prompt")

print(f"\ntest_level_audit: {passed} checks passed")
