"""Recorded inputs for glb_tools: paths that return without rewriting (max_px at or above every texture, not-a-GLB,
no BIN chunk, unreadable/absent images, missing file). The rewrite path is checked by check_glb_tools.py (ADR-020)."""
import json, struct
from pathlib import Path
st = Path("rust/state").resolve(); qa = st / "qa_assets"; d = st / "glb_inputs"; d.mkdir(parents=True, exist_ok=True)
def glb(name, g, bin_=None):
    j = json.dumps(g).encode(); j += b" " * (-len(j) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j
    if bin_ is not None: body += struct.pack("<II", len(bin_), 0x004E4942) + bin_
    p = d / name; p.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body); return p
files = [glb("nobin.glb", {"images": [{"bufferView": 0}], "bufferViews": [{"byteLength": 4}]}),
         glb("noimages.glb", {"buffers": [{"byteLength": 4}], "bufferViews": [{"byteLength": 4}]}, b"abcd"),
         glb("ext.glb", {"images": [{"uri": "a.png"}, {"bufferView": None}], "buffers": [{"byteLength": 0}]}, b""),
         glb("junkimg.glb", {"images": [{"bufferView": 0, "mimeType": "image/png"}], "bufferViews": [{"byteOffset": 0, "byteLength": 8}],
                             "buffers": [{"byteLength": 8}]}, b"notapng!")]
(d / "notglb.glb").write_bytes(b"PK\x03\x04 zip not glb"); files.append(d / "notglb.glb")
(d / "short.glb").write_bytes(b"glTF\x02\x00"); files.append(d / "short.glb")
files.append(d / "missing.glb")
out = []
for f in sorted(qa.rglob("*.glb"))[:40]: out += [{"fn": "downscale_glb_textures", "args": [{"$path": str(f)}, mp]} for mp in (4096, 100000)]
for f in files: out += [{"fn": "downscale_glb_textures", "args": [{"$path": str(f)}, mp]} for mp in (0, 1, 64, 4096)]
for o in out: print(json.dumps(o))
