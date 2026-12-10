"""Decoded-content check (ADR-020) for glb-tools-rs: Python and the port each rewrite a copy of the same GLB;
returns must match except bytes_after, the glTF JSON must match except buffer offsets/lengths, resized images must
decode to the same pixels, and every other buffer view must keep its bytes."""
import copy, io, json, shutil, struct, sys
from pathlib import Path
import numpy as np
from PIL import Image
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root)); sys.path.insert(0, str(root / "rust" / "glb-tools-rs" / "python"))
from generators.glb_tools import downscale_glb_textures as py_fn
from glb_tools_rs import downscale_glb_textures as rs_fn
work = root / "rust" / "state" / "glb_check"; shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
def parse(p):
    b = p.read_bytes(); n = struct.unpack("<I", b[12:16])[0]; g = json.loads(b[20:20 + n])
    bl = struct.unpack("<I", b[20 + n:24 + n])[0] if len(b) >= 28 + n else 0
    return g, b[28 + n:28 + n + bl]
def strip(g):
    g = copy.deepcopy(g)
    for v in g.get("bufferViews", []): v.pop("byteOffset", None); v.pop("byteLength", None)
    if g.get("buffers"): g["buffers"][0].pop("byteLength", None)
    return g
def view(g, b, i):
    v = g["bufferViews"][i]; o = v.get("byteOffset", 0); return b[o:o + v["byteLength"]]
src = sorted((root / "rust" / "state" / "qa_assets").rglob("*.glb"))
bad = n = 0
for k, f in enumerate(src):
    for mp in (16, 64, 200, 1000):
        a, c = work / f"py{k}_{mp}.glb", work / f"rs{k}_{mp}.glb"; shutil.copy(f, a); shutil.copy(f, c)
        try: pr = py_fn(a, mp)
        except Exception as e: pr = ("err", type(e).__name__)
        try: rr = rs_fn(c, mp)
        except Exception as e: rr = ("err", type(e).__name__)
        n += 1; why = None
        if isinstance(pr, tuple) or isinstance(rr, tuple):
            if pr != rr: why = f"errors {pr} vs {rr}"
        else:
            if {**pr, "bytes_after": 0} != {**rr, "bytes_after": 0}: why = f"returns {pr} vs {rr}"
            else:
                gp, bp = parse(a); gr, br = parse(c)
                if strip(gp) != strip(gr): why = "json differs"
                else:
                    imgv = {im.get("bufferView") for im in gp.get("images", [])}
                    for i in range(len(gp.get("bufferViews", []))):
                        x, y = view(gp, bp, i), view(gr, br, i)
                        if i in imgv and x != y:
                            ix, iy = Image.open(io.BytesIO(x)), Image.open(io.BytesIO(y))
                            if ix.size != iy.size or not np.array_equal(np.asarray(ix.convert("RGBA")), np.asarray(iy.convert("RGBA"))):
                                why = f"image view {i} pixels differ"; break
                        elif i not in imgv and x != y: why = f"view {i} bytes differ"; break
        if why:
            bad += 1
            if bad < 8: print("MISMATCH", f.parent.name, mp, why)
print(f"glb_tools: {n - bad}/{n} decoded-identical" + ("" if bad else " OK"))
shutil.rmtree(work, ignore_errors=True)
