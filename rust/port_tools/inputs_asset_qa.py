"""Inputs for asset_qa: real generated asset folders copied (read-only source) into rust/state/qa_assets,
plus hand-made GLBs for the edge branches (no GLB magic, root offset, single metal material, big budget)."""
import json, shutil, struct, sys
from pathlib import Path
src = Path(r"D:\asset generator\output")
dst = Path("rust/state/qa_assets").resolve(); dst.mkdir(parents=True, exist_ok=True)
seen = {}
for rp in sorted(src.glob("*/recipe.json")):
    try: m = json.loads(rp.read_text(encoding="utf-8"))
    except Exception: continue
    files = m.get("files") or {}; spec = m.get("spec") or {}
    glb = files.get("animated_glb") or files.get("glb")
    if not glb or not (rp.parent / glb).exists() or (rp.parent / glb).stat().st_size > 4_000_000: continue
    k = (spec.get("archetype"), bool(files.get("animated_glb")))
    if seen.get(k, 0) >= 2: continue
    seen[k] = seen.get(k, 0) + 1
    d = dst / rp.parent.name
    if not d.exists():
        d.mkdir(); shutil.copy2(rp, d / "recipe.json")
        for f in {files.get("animated_glb"), files.get("glb")} - {None}:
            if (rp.parent / f).exists(): (d / f).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(rp.parent / f, d / f)
    if len(seen) >= 60: break
def glb(name, g, bin_=b""):
    j = json.dumps(g).encode(); j += b" " * (-len(j) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(bin_), 0x004E4942) + bin_
    p = dst / "synthetic" / name; p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body); return p
acc = lambda lo, hi: {"min": lo, "max": hi, "count": 300000}
syn = [
  glb("empty.glb", {"scenes": [{"nodes": []}], "nodes": []}),
  glb("noscene.glb", {"nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}], "accessors": [acc([0, 0, 0], [1, 2, 1])]}),
  glb("offset.glb", {"scenes": [{"nodes": [0]}], "nodes": [{"translation": [0, 1.7, 0], "children": [1]}, {"mesh": 0, "translation": [0.5, -0.2, 0]}],
      "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 0}]}], "accessors": [acc([-0.5, -1, -0.5], [0.5, 1, 0.5])],
      "materials": [{"pbrMetallicRoughness": {"metallicFactor": 0.9}}]}),
  glb("metal.glb", {"scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
      "accessors": [{"min": [0, 0, 0], "max": [0.3, 0.1, 0.05]}], "materials": [{"pbrMetallicRoughness": {}}],
      "animations": [{"name": "fire"}, {}], "skins": [{"joints": [0, 1, 2]}]}),
  glb("ext_image.glb", {"scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
      "accessors": [acc([0, 0.2, 0], [2, 2, 2])], "textures": [{"source": 0}], "images": [{"uri": "x.png"}],
      "materials": [{"pbrMetallicRoughness": {"metallicRoughnessTexture": {"index": 0}}}]}),
]
(dst / "synthetic" / "notglb.glb").write_bytes(b"hello world, not a glb at all")
syn.append(dst / "synthetic" / "notglb.glb")
out = []
dirs = sorted(p for p in dst.iterdir() if p.is_dir() and p.name != "synthetic")
for d in dirs:
    out.append({"fn": "qa_asset_dir", "args": [{"$path": str(d)}, None]})
    m = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
    f = m.get("files") or {}
    for key in ("glb", "animated_glb"):
        if f.get(key) and (d / f[key]).exists():
            for arch in [m["spec"].get("archetype", ""), "", "PISTOL", "zombie", "car", "crate"]:
                for rig in (True, False):
                    out.append({"fn": "qa_glb", "args": [{"$path": str(d / f[key])}, arch, "p", rig]})
for p in syn:
    for arch in ["", "pistol", "zombie", "soldier", "building", "rifle"]:
        for rig in (True, False):
            out.append({"fn": "qa_glb", "args": [{"$path": str(p)}, arch, "", rig]})
for man in [{}, {"files": {}}, {"files": {"glb": "nope.glb"}}, {"files": None, "spec": None},
            {"files": {"glb": "offset.glb"}, "spec": {"archetype": "Zombie", "prompt": "z"}},
            {"files": {"animated_glb": "offset.glb", "glb": "x"}, "spec": {"archetype": None}},
            {"files": {"glb": "metal.glb"}, "spec": {"archetype": "rifle"}}]:
    out.append({"fn": "qa_asset_dir", "args": [{"$path": str(dst / "synthetic")}, man]})
out.append({"fn": "qa_asset_dir", "args": [{"$path": str(dst / "missing_dir")}, None]})
out.append({"fn": "qa_glb", "args": [{"$path": str(dst / "missing.glb")}, "", "", True]})
for o in out: print(json.dumps(o))
print(len(dirs), "dirs", file=sys.stderr)
