"""Inputs for humanoid_body: joint plans for several heights/styles/builds, their finger points and skeletons,
and every tube_mesh call build_humanoid_body makes (captured with a stub mesh builder), plus edge tubes."""
import json, sys
sys.path.insert(0, ".")
import numpy as np
import generators.humanoid_body as hb
def enc(o):
    if isinstance(o, np.ndarray):
        return enc(o.tolist())  # the recorder does not decode $numpy in inputs; lists behave the same here
    if isinstance(o, tuple): return {"$tuple": [enc(x) for x in o]}
    if isinstance(o, list): return [enc(x) for x in o]
    if isinstance(o, dict): return {k: enc(v) for k, v in o.items()}
    if isinstance(o, (np.floating,)): return float(o)
    return o
calls = []
orig = hb.tube_mesh
def spy(*a, **k):
    calls.append((a, k)); return orig(*a, **k)
hb.tube_mesh = spy
class MB:
    def add_raw(self, *a): pass
    def add_sphere(self, *a, **k): pass
out = []
for H in (1.78, 1.6, 2.1, 0.5, 1, 3.3):
    for style in ("soldier", "zombie", "robot", ""):
        for build in (1.0, 1.3, 0.8):
            out.append({"fn": "humanoid_joints", "args": [H, style, build]})
            J = hb.humanoid_joints(H, style, build)
            for side in ("l", "r"):
                out.append({"fn": "finger_points", "args": [enc(J), side, H]})
            out.append({"fn": "skeleton_from_joints", "args": [enc(J), H]})
            if build == 1.0 and style in ("soldier", "zombie") and H in (1.78, 0.5):
                for hands in ("skin", "hands"):
                    hb.build_humanoid_body(MB(), J, H, {"torso": 0, "pants": 1, "skin": 2, "boots": 3, "hands": 4}, build, hands)
names = ["a", "b", "profile", "segments", "rings", "flat", "thin", "cap_a", "cap_b"]
for a, k in calls[:400]:
    args = list(a) + [k.get(n) for n in names[len(a):]]
    while args and args[-1] is None: args.pop()
    out.append({"fn": "tube_mesh", "args": [enc(x) for x in args]})
edge = [([0, 0, 0], [0, 0, 1], [[0, 0.1], [1, 0.1]]), ([0, 0, 0], [0, 0, 0], [[0, 0.1]]),
        ([1, 2, 3], [1, 2, 3.5], [[0.2, 0.05], [0.8, 0.02]], 5, 3, [0, 0, 1], 0.5),
        ([0, 0, 0], [0, 1, 0], [[0, 0.1], [0.5, 0.2], [1, 0.05]], 8, 4, [0, 1, 0], 0.3, False, True),
        ([0, 0, 0], [0, 1, 0], [[0, 0.1], [1, 0.05]], 3, 2, None, 0.1, False, False),
        ([0, 0, 0], [0, 1, 0], [[0, 0.1], [1, 0.05]], 0, 2), ([0, 0, 0], [0, 1, 0], [[0, 0.1], [1, 0.05]], 4, 0),
        ([0, 0, 0], [0, 1, 0], [[0, 0.1], [1, 0.05]], -1, -1, None, 1.0, False, False),
        ([0, 0, 0], [0, 1, 0], [[0, 0.1], [1, 0.05]], 4, -3, None, 1.0, True, False)]
for e in edge: out.append({"fn": "tube_mesh", "args": [enc(x) for x in e]})
J = hb.humanoid_joints()
out.append({"fn": "finger_points", "args": [enc(J), "x", 1.78]})
out.append({"fn": "skeleton_from_joints", "args": [{"pelvis": [0, 1, 0]}, 1.78]})
for o in out: print(json.dumps(o))
print(len(calls), "tube calls", file=sys.stderr)
