"""Offline checks for generators/glb_material.py: fix a model's materials while keeping its skin and animations."""
import io
import json
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from generators.glb_material import adjust_glb, inspect_glb, restore_glb  # noqa: E402


def make_glb(path: Path) -> None:
    """A tiny GLB: one triangle, a near-black base colour texture, a glowing material, a skin and one clip."""
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32).tobytes()
    times = np.array([0.0, 1.0], dtype=np.float32).tobytes()
    rots = np.array([[0, 0, 0, 1], [0, 0, 0.38, 0.92]], dtype=np.float32).tobytes()
    img = np.full((8, 8, 3), 8, np.uint8)
    img[:2] = 200  # a bright detail stripe must stay brighter than the rest
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "PNG")
    png = buf.getvalue()
    chunks, views, off = [], [], 0
    for data in (pos, png, times, rots):
        pad = (4 - off % 4) % 4
        chunks.append(b"\0" * pad)
        off += pad
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data)})
        chunks.append(data)
        off += len(data)
    binb = b"".join(chunks)
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(binb)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 2, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0], "max": [1]},
            {"bufferView": 3, "componentType": 5126, "count": 2, "type": "VEC4"},
        ],
        "images": [{"bufferView": 1, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"name": "gun", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 1.0},
                       "emissiveFactor": [1, 0.5, 0], "extensions": {"KHR_materials_emissive_strength": {"emissiveStrength": 3.2}}}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
        "nodes": [{"mesh": 0, "skin": 0}, {"name": "bone"}],
        "skins": [{"joints": [1]}],
        "animations": [{"name": "reload", "channels": [{"sampler": 0, "target": {"node": 1, "path": "rotation"}}],
                        "samplers": [{"input": 1, "output": 2}]}],
        "extensionsUsed": ["KHR_materials_emissive_strength"],
        "scenes": [{"nodes": [0, 1]}], "scene": 0,
    }
    j = json.dumps(gltf).encode()
    j += b" " * ((4 - len(j) % 4) % 4)
    binb += b"\0" * ((4 - len(binb) % 4) % 4)
    total = 12 + 8 + len(j) + 8 + len(binb)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<II", len(j), 0x4E4F534A) + j
                     + struct.pack("<II", len(binb), 0x004E4942) + binb)


def main() -> int:
    fails = 0

    def check(name, cond, extra=""):
        nonlocal fails
        print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
        fails += 0 if cond else 1

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "gun.glb"
        make_glb(p)
        info = inspect_glb(p)
        m = info["materials"][0]
        check("inspect finds the dark albedo", m["albedo_dark_fraction"] > 0.5, str(m))
        check("inspect advises an albedo floor", any("albedo_floor" in a for a in info["advice"]), str(info["advice"]))
        check("inspect advises lowering the glow", any("emissive_strength" in a for a in info["advice"]))
        res = adjust_glb(p, albedo_floor=40, emissive_strength=0.8)
        check("adjust succeeds", res["ok"], str(res))
        after = inspect_glb(p)
        a = after["materials"][0]
        check("albedo is lifted to the floor", a["albedo_median"] >= 40 and a["albedo_dark_fraction"] == 0, str(a))
        check("glow strength replaced", abs(max(a["emissive"]) - 0.8) < 1e-6, str(a["emissive"]))
        check("skin and clips kept", after["skins"] == 1 and after["animations"] == ["reload"])
        # The animation data (stored after the image in the buffer) must still decode to the same numbers.
        from generators.glb_material import _read
        gltf, binb = _read(p)
        v = gltf["bufferViews"][3]
        rots = np.frombuffer(binb[v["byteOffset"]:v["byteOffset"] + v["byteLength"]], np.float32).reshape(-1, 4)
        check("clip keyframes intact after the image grew", np.allclose(rots[1], [0, 0, 0.38, 0.92]), str(rots))
        iv = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
        im = np.asarray(Image.open(io.BytesIO(binb[iv["byteOffset"]:iv["byteOffset"] + iv["byteLength"]])).convert("RGB"))
        check("bright detail stays brighter", im[0, 0, 0] > im[5, 5, 0] + 100, f"{im[0, 0]} vs {im[5, 5]}")
        check("backup written", (Path(d) / ".material_backup" / "gun.glb").exists())
        check("nothing-to-change is refused", not adjust_glb(p)["ok"])
        check("restore puts the original back", restore_glb(p) and inspect_glb(p)["materials"][0]["albedo_dark_fraction"] > 0.5)
    print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
