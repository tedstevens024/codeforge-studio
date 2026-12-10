"""Inputs for humanoid_anims: real rigs fitted to D:\asset generator models (read only) and 2D presets."""
import json, sys, random
from pathlib import Path
sys.path.insert(0, ".")
from PIL import Image
from generators.rig_3d import build_3d_skeleton_preset
from generators.rig_2d import build_2d_skeleton_preset

M = Path(r"D:\asset generator\engine\assets\models")
rigs3 = []
for name, preset in [("ally_soldier_animated.glb", "humanoid"), ("boss_zombie_animated.glb", "zombie"),
                     ("boomer_zombie_animated.glb", "zombie"), ("20261205_215338_dark_crimson_rotting_zombie_9623.glb", "zombie"),
                     ("ally_soldier_animated.glb", "quadruped"), ("boss_zombie_animated.glb", "humanoid")]:
    try:
        rigs3.append(build_3d_skeleton_preset(M / name, preset=preset)["bones"])
    except Exception as e:
        print("skip", name, preset, e, file=sys.stderr)
img = Image.new("RGBA", (64, 96), (0, 0, 0, 0))
for y in range(10, 90):
    for x in range(20, 44):
        img.putpixel((x, y), (200, 100, 50, 255))
rigs2 = [build_2d_skeleton_preset(img, p)["bones"] for p in ("humanoid", "zombie")]
CLIPS = ["idle", "zombie_idle", "walk", "zombie_walk", "run", "zombie_sprint", "shoot", "reload", "jump", "death",
         "hit_react", "stagger_heavy", "roar", "melee", "dance", ""]
out = []
add = lambda fn, *a: out.append({"fn": fn, "args": list(a)})
rnd = random.Random(7)
for bones in rigs3:
    for c in CLIPS:
        add("build_humanoid_clip", c, bones, "3d", 1.0)
    for c in ("walk", "death", "shoot", "zombie_idle"):
        add("build_humanoid_clip", c, bones, "3d", 2)
        add("build_humanoid_clip", c, bones, "3d", 0.73)
    names = [b["name"] for b in bones]
    add("is_humanoid_rig", names)
    for side in ("l", "r"):
        for _ in range(6):
            add("arm_pose_euler", bones, side, rnd.choice([0, 4, 45, 90, 125, -32, 172]), rnd.choice([0, 10, 35, -4]),
                rnd.choice([0, 12, 70, 118]), rnd.choice([None, -35, 5]))
        for curl in (0, 14, 30, 68, 95):
            add("finger_curl_rotations", bones, side, curl, None)
            add("finger_curl_rotations", bones, side, curl, 40)
    # partial rigs: drop bones so free()/missing branches run
    for drop in (["forearm_l", "forearm_r"], ["neck"], ["foot_l", "foot_r"], ["head"], ["shin_r"], names[len(names)//2:]):
        sub = [b for b in bones if b["name"] not in drop]
        for c in ("walk", "run", "zombie_walk", "idle", "shoot", "reload", "jump", "death", "hit_react", "melee"):
            add("build_humanoid_clip", c, sub, "3d", 1.0)
for bones in rigs2:
    for c in CLIPS:
        add("build_humanoid_clip", c, bones, "2d", 1.0)
        add("build_humanoid_clip", c, bones, "2d", 3)
texts = ["zombie claw attack", "soldier walking", "dies", "die", "he dies slowly", "hit react", "gets hit", "reload rifle",
         "shooting", "fires", "firing range", "jump", "hops", "slash", "sprint", "zombie run", "running", "runs", "walk",
         "shamble", "undead idle", "breathing", "nothing", "", "feral sprint", "pain", "painful", "zombie bite", "Leap!",
         "stand still", "March", "strike", "STROLL", "collapse", "killed", "recoil", "Charge!", "ghoul waits", "fire", "firework"]
for t in texts:
    add("match_humanoid_clip", t)
for f in out:
    print(json.dumps(f))
