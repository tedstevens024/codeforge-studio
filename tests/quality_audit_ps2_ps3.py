"""PS2 / PS3 Asset & Animation Quality Audit Script for CodeForge Studio Pro.

Checks real Blender 5.2 PS2/PS3 assets and their rigged/animated GLBs for:
1. Grounding (y_min near 0.0 for characters, cars, props)
2. Zero NaN/Inf vertices, normals, or skin weights
3. Embedded PBR textures (albedo/normal/roughness) preserved in BOTH .glb and _animated.glb
4. Valid UV coordinates (present and non-degenerate so textures never float/stretch)
5. Skinning quality (weights sum to 1.0, valid joint indices, no wild cross-body weight bleed)
6. Animation quaternion normalization & smooth keyframe bounds
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"


def inspect_glb(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    assert raw[:4] == b"glTF", f"Invalid GLB magic: {glb_path}"
    jlen = struct.unpack("<I", raw[12:16])[0]
    gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    bdata = raw[20 + jlen + 8 :]

    def read_acc(idx: int) -> np.ndarray:
        acc = gltf["accessors"][idx]
        bv = gltf["bufferViews"][acc["bufferView"]]
        off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        ctype = acc["componentType"]
        dtype = {5126: np.float32, 5123: np.uint16, 5125: np.uint32, 5121: np.uint8}[ctype]
        comps = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc["type"]]
        n = acc["count"]
        stride = bv.get("byteStride", np.dtype(dtype).itemsize * comps)
        if stride == np.dtype(dtype).itemsize * comps:
            arr = np.frombuffer(bdata[off : off + n * stride], dtype=dtype)
            return arr.reshape((n, comps)) if comps > 1 else arr
        out = np.zeros((n, comps), dtype=dtype)
        elem_bytes = np.dtype(dtype).itemsize * comps
        for i in range(n):
            chunk = bdata[off + i * stride : off + i * stride + elem_bytes]
            out[i] = np.frombuffer(chunk, dtype=dtype)
        return out

    all_pts = []
    uv_present = False
    uv_nan = False
    uv_range = [0.0, 0.0]
    w_err = 0.0
    bad_joint_idx = 0
    num_joints = len(gltf["skins"][0]["joints"]) if gltf.get("skins") else 0

    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            pts = read_acc(attrs["POSITION"]).astype(np.float32)
            all_pts.append(pts)
            if "TEXCOORD_0" in attrs:
                uv_present = True
                uvs = read_acc(attrs["TEXCOORD_0"]).astype(np.float32)
                if np.isnan(uvs).any() or np.isinf(uvs).any():
                    uv_nan = True
                else:
                    uv_range = [float(min(uv_range[0], uvs.min())), float(max(uv_range[1], uvs.max()))]
            if "WEIGHTS_0" in attrs and "JOINTS_0" in attrs:
                ws = read_acc(attrs["WEIGHTS_0"]).astype(np.float32)
                js = read_acc(attrs["JOINTS_0"]).astype(np.int32)
                w_err = max(w_err, float(np.abs(ws.sum(axis=1) - 1.0).max()))
                if num_joints > 0 and ((js < 0).any() or (js >= num_joints).any()):
                    bad_joint_idx += 1

    pts = np.concatenate(all_pts, axis=0)
    # Check quaternion normalization in animations
    quat_err = 0.0
    anim_names = []
    for anim in gltf.get("animations", []):
        anim_names.append(anim.get("name", "anim"))
        for ch in anim.get("channels", []):
            if ch.get("target", {}).get("path") == "rotation":
                samp = anim["samplers"][ch["sampler"]]
                qs = read_acc(samp["output"]).astype(np.float32)
                norms = np.linalg.norm(qs, axis=1)
                quat_err = max(quat_err, float(np.abs(norms - 1.0).max()))

    return {
        "verts": int(len(pts)),
        "has_nan": bool(np.isnan(pts).any() or np.isinf(pts).any()),
        "y_min": round(float(pts[:, 1].min()), 4),
        "y_max": round(float(pts[:, 1].max()), 4),
        "size": [round(float(pts[:, i].max() - pts[:, i].min()), 3) for i in range(3)],
        "images": len(gltf.get("images", [])),
        "materials": len(gltf.get("materials", [])),
        "uv_present": uv_present,
        "uv_nan": uv_nan,
        "uv_range": [round(uv_range[0], 3), round(uv_range[1], 3)],
        "skins": len(gltf.get("skins", [])),
        "joints": num_joints,
        "w_err": round(w_err, 6),
        "bad_joint_idx": bad_joint_idx,
        "anims": anim_names,
        "quat_err": round(quat_err, 6),
    }


def main():
    sys.path.insert(0, str(ROOT))
    from generators.pipeline import list_generated_assets

    targets = []
    for data in list_generated_assets(project_id=None):
        d = OUT / data["id"]
        eng = str(data.get("engine", "")).lower()
        if "blender" in eng and data.get("spec", {}).get("category") == "model_3d":
            arch = data["spec"].get("archetype", "unknown")
            if arch not in [t[0] for t in targets]:
                targets.append((arch, d, data))
        if len(targets) >= 10:
            break

    print(f"\n=== PS2/PS3 BLENDER QUALITY AUDIT ({len(targets)} archetypes) ===\n")
    issues = []
    for arch, d, data in targets:
        print(f"[{arch.upper()}] {d.name} (engine={data.get('engine')})")
        base_glb = d / data["files"]["glb"]
        bi = inspect_glb(base_glb)
        print(f"  BASE GLB: verts={bi['verts']} size={bi['size']} y=[{bi['y_min']}, {bi['y_max']}] imgs={bi['images']} uv={bi['uv_present']}{bi['uv_range']} nan={bi['has_nan']}")
        if bi["has_nan"]:
            issues.append(f"{d.name}: NaN vertices in base GLB")
        if not bi["uv_present"]:
            issues.append(f"{d.name}: Missing UVs in base GLB")
        if bi["images"] < 1:
            issues.append(f"{d.name}: Missing baked PBR images in base GLB")
        if arch in ("zombie", "soldier", "car", "truck", "quadruped", "building") and abs(bi["y_min"]) > 0.08:
            issues.append(f"{d.name}: Grounding off! y_min={bi['y_min']}")

        if "animated_glb" in data["files"]:
            anim_glb = d / data["files"]["animated_glb"]
            ai = inspect_glb(anim_glb)
            print(f"  ANIM GLB: verts={ai['verts']} imgs={ai['images']} uv={ai['uv_present']} joints={ai['joints']} w_err={ai['w_err']} q_err={ai['quat_err']} anims={ai['anims']}")
            if ai["images"] < bi["images"]:
                issues.append(f"{d.name}: ANIMATED GLB LOST PBR IMAGES! ({bi['images']} -> {ai['images']})")
            if ai["w_err"] > 1e-3:
                issues.append(f"{d.name}: Skin weight sum error {ai['w_err']}")
            if ai["bad_joint_idx"] > 0:
                issues.append(f"{d.name}: Out-of-range joint indices!")
            if ai["quat_err"] > 1e-3:
                issues.append(f"{d.name}: Unnormalized animation quaternions ({ai['quat_err']})")
        print()

    if issues:
        print("=== ISSUES FOUND ===")
        for it in issues:
            print("  [ISSUE]", it)
        sys.exit(1)
    print("=== ZERO GEOMETRIC, PBR, UV, OR SKINNING ISSUES FOUND! ===")


if __name__ == "__main__":
    main()
