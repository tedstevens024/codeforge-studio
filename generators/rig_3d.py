"""Pure-code 3D skeletal rigging, automatic 4-bone vertex skinning (JOINTS_0 / WEIGHTS_0),
and animated glTF 2.0 (.glb) exporter compatible with Three.js AnimationMixer, Blender, Godot, and Unity.
"""

from __future__ import annotations

import json
import math
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


# ---------------------------------------------------------------------------
# Minimal GLB reader (reads meshes + materials from any CodeForge .glb)
# ---------------------------------------------------------------------------

def read_glb_geometry(glb_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], np.ndarray, np.ndarray]:
    """Read primitives (pos, nor, uv, indices, mat_idx) and materials from a .glb file."""
    prims, materials, bmin, bmax, _ = read_glb_full(glb_path)
    return prims, materials, bmin, bmax


def read_glb_full(glb_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], np.ndarray, np.ndarray, List[Dict[str, Any]]]:
    """Read primitives, materials, bounds, AND embedded image bytes/textures from a .glb file."""
    data = glb_path.read_bytes()
    magic, version, _ = struct.unpack("<III", data[:12])
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f"Not a valid glTF 2.0 .glb: {glb_path}")

    jlen, jtype = struct.unpack("<II", data[12:20])
    gltf = json.loads(data[20 : 20 + jlen].decode("utf-8"))
    bin_off = 20 + jlen
    blen, btype = struct.unpack("<II", data[bin_off : bin_off + 8])
    bin_data = data[bin_off + 8 : bin_off + 8 + blen]

    def _read_accessor(acc_idx: int) -> np.ndarray:
        acc = gltf["accessors"][acc_idx]
        bv = gltf["bufferViews"][acc["bufferView"]]
        offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        count = acc["count"]
        comp_map = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
        type_map = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
        dtype = comp_map[acc["componentType"]]
        ncomp = type_map[acc["type"]]
        arr = np.frombuffer(bin_data, dtype=dtype, count=count * ncomp, offset=offset)
        return arr.reshape((count, ncomp)).copy() if ncomp > 1 else arr.copy()

    prims: List[Dict[str, Any]] = []
    all_pos = []
    for mesh in gltf.get("meshes", []):
        for p in mesh.get("primitives", []):
            attrs = p["attributes"]
            pos = _read_accessor(attrs["POSITION"]).astype(np.float32)
            nor = _read_accessor(attrs["NORMAL"]).astype(np.float32) if "NORMAL" in attrs else np.tile([0, 1, 0], (len(pos), 1)).astype(np.float32)
            uv = _read_accessor(attrs["TEXCOORD_0"]).astype(np.float32) if "TEXCOORD_0" in attrs else np.zeros((len(pos), 2), dtype=np.float32)
            ind = _read_accessor(p["indices"]).astype(np.uint32) if "indices" in p else np.arange(len(pos), dtype=np.uint32)
            prims.append({
                "positions": pos,
                "normals": nor,
                "uvs": uv,
                "indices": ind,
                "material": p.get("material", 0),
            })
            all_pos.append(pos)

    # Extract embedded images so rigged/animated GLBs preserve 100% of baked PBR textures!
    embedded_images: List[Dict[str, Any]] = []
    for img_def in gltf.get("images", []):
        if "bufferView" in img_def:
            bv = gltf["bufferViews"][img_def["bufferView"]]
            off = bv.get("byteOffset", 0)
            ln = bv["byteLength"]
            embedded_images.append({
                "name": img_def.get("name", "tex"),
                "mimeType": img_def.get("mimeType", "image/png"),
                "bytes": bin_data[off : off + ln],
            })

    pts = np.concatenate(all_pos, axis=0)
    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    materials = gltf.get("materials", [{"name": "default", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.7, 0.7, 1.0]}}])
    return prims, materials, bmin, bmax, embedded_images


# ---------------------------------------------------------------------------
# 3D Skeleton Presets fitted to the mesh's actual 3D bounding box
# ---------------------------------------------------------------------------

def build_3d_skeleton_preset(glb_path: Path, preset: str = "humanoid") -> Dict[str, Any]:
    """Auto-fit a 3D skeleton. Humanoids get the 36-bone rig (builder skeleton, else fitted to the mesh)."""
    if preset in ("humanoid", "zombie"):
        from .humanoid_rig import fit_humanoid_skeleton, load_sidecar_skeleton
        side = load_sidecar_skeleton(Path(glb_path))
        if side is not None:
            side["preset"] = preset
            return side
        prims0, _, _, _ = read_glb_geometry(Path(glb_path))
        return fit_humanoid_skeleton(np.concatenate([q["positions"] for q in prims0]), preset)
    _, _, bmin, bmax = read_glb_geometry(glb_path)
    cx = float((bmin[0] + bmax[0]) * 0.5)
    cz = float((bmin[2] + bmax[2]) * 0.5)
    w = max(0.2, float(bmax[0] - bmin[0]))
    h = max(0.2, float(bmax[1] - bmin[1]))
    d = max(0.2, float(bmax[2] - bmin[2]))
    y0 = float(bmin[1])

    def pt(nx: float, ny: float, nz: float) -> List[float]:
        return [round(cx + nx * w, 4), round(y0 + ny * h, 4), round(cz + nz * d, 4)]

    if preset in ("humanoid", "zombie"):
        bones = [
            {"name": "root",   "parent": None,    "head": pt(0.0,  0.48, 0.0),  "tail": pt(0.0,  0.64, 0.0)},
            {"name": "spine",  "parent": "root",  "head": pt(0.0,  0.64, 0.0),  "tail": pt(0.0,  0.82, 0.0)},
            {"name": "head",   "parent": "spine", "head": pt(0.0,  0.82, 0.02), "tail": pt(0.0,  0.98, 0.04)},
            {"name": "arm_l",  "parent": "spine", "head": pt(-0.34, 0.76, 0.0), "tail": pt(-0.42, 0.54, 0.25 if preset == "zombie" else 0.02)},
            {"name": "arm_r",  "parent": "spine", "head": pt(0.34,  0.76, 0.0), "tail": pt(0.42,  0.54, 0.25 if preset == "zombie" else 0.02)},
            {"name": "leg_l",  "parent": "root",  "head": pt(-0.18, 0.46, 0.0), "tail": pt(-0.18, 0.24, 0.0)},
            {"name": "shin_l", "parent": "leg_l", "head": pt(-0.18, 0.24, 0.0), "tail": pt(-0.18, 0.02, 0.02)},
            {"name": "leg_r",  "parent": "root",  "head": pt(0.18,  0.46, 0.0), "tail": pt(0.18,  0.24, 0.0)},
            {"name": "shin_r", "parent": "leg_r", "head": pt(0.18,  0.24, 0.0), "tail": pt(0.18,  0.02, 0.02)},
        ]
    elif preset == "weapon":
        # 6-bone mechanical FPS weapon rig (receiver root, barrel, slide/bolt, pump forend, mag/loading port, trigger)
        bones = [
            {"name": "root",       "parent": None,   "head": pt(0.0, 0.45,  0.15), "tail": pt(0.0, 0.55, -0.05)},
            {"name": "barrel",     "parent": "root", "head": pt(0.0, 0.62, -0.08), "tail": pt(0.0, 0.62, -0.48)},
            {"name": "slide_bolt", "parent": "root", "head": pt(0.0, 0.72,  0.08), "tail": pt(0.0, 0.72, -0.14)},
            {"name": "pump",       "parent": "root", "head": pt(0.0, 0.46, -0.14), "tail": pt(0.0, 0.46, -0.34)},
            {"name": "mag",        "parent": "root", "head": pt(0.0, 0.34, -0.04), "tail": pt(0.0, 0.10, -0.04)},
            {"name": "trigger",    "parent": "root", "head": pt(0.0, 0.36,  0.12), "tail": pt(0.0, 0.24,  0.14)},
        ]
    elif preset == "vehicle":
        # 5-bone vehicle rig: chassis suspension root + 4 spinning/steering wheels
        bones = [
            {"name": "root",     "parent": None,   "head": pt(0.0, 0.45,  0.0),  "tail": pt(0.0, 0.55, -0.30)},
            {"name": "wheel_fl", "parent": "root", "head": pt(-0.46, 0.22, -0.32), "tail": pt(-0.46, 0.22, -0.42)},
            {"name": "wheel_fr", "parent": "root", "head": pt( 0.46, 0.22, -0.32), "tail": pt( 0.46, 0.22, -0.42)},
            {"name": "wheel_bl", "parent": "root", "head": pt(-0.46, 0.22,  0.32), "tail": pt(-0.46, 0.22,  0.22)},
            {"name": "wheel_br", "parent": "root", "head": pt( 0.46, 0.22,  0.32), "tail": pt( 0.46, 0.22,  0.22)},
        ]
    elif preset == "quadruped":
        # 8-bone quadruped rig (wolf, hound, horse, monster): pelvis, spine, head, tail, 4 legs
        bones = [
            {"name": "root",   "parent": None,    "head": pt(0.0,  0.55,  0.10), "tail": pt(0.0,  0.58, -0.10)},
            {"name": "spine",  "parent": "root",  "head": pt(0.0,  0.58, -0.10), "tail": pt(0.0,  0.65, -0.32)},
            {"name": "head",   "parent": "spine", "head": pt(0.0,  0.65, -0.32), "tail": pt(0.0,  0.76, -0.48)},
            {"name": "tail",   "parent": "root",  "head": pt(0.0,  0.56,  0.18), "tail": pt(0.0,  0.64,  0.46)},
            {"name": "leg_fl", "parent": "spine", "head": pt(-0.24, 0.54, -0.26), "tail": pt(-0.24, 0.04, -0.26)},
            {"name": "leg_fr", "parent": "spine", "head": pt( 0.24, 0.54, -0.26), "tail": pt( 0.24, 0.04, -0.26)},
            {"name": "leg_bl", "parent": "root",  "head": pt(-0.24, 0.54,  0.24), "tail": pt(-0.24, 0.04,  0.24)},
            {"name": "leg_br", "parent": "root",  "head": pt( 0.24, 0.54,  0.24), "tail": pt( 0.24, 0.04,  0.24)},
        ]
    elif preset == "prop_lid":
        bones = [
            {"name": "root", "parent": None,   "head": pt(0.0, 0.10,  0.0),  "tail": pt(0.0, 0.70,  0.0)},
            {"name": "lid",  "parent": "root", "head": pt(0.0, 0.80, -0.40), "tail": pt(0.0, 0.85,  0.40)},
        ]
    else:  # simple / prop
        bones = [
            {"name": "root", "parent": None,   "head": pt(0.0, 0.05, 0.0), "tail": pt(0.0, 0.50, 0.0)},
            {"name": "mid",  "parent": "root", "head": pt(0.0, 0.50, 0.0), "tail": pt(0.0, 0.95, 0.0)},
        ]

    out = {"dimension": "3d", "preset": preset, "bones": bones}
    if preset == "vehicle":
        try:
            prims_v, _, _, _ = read_glb_geometry(glb_path)
            wheels = _find_vehicle_wheels(prims_v)
            if wheels:
                for b in bones:
                    if b["name"] in wheels:
                        c = wheels[b["name"]]["center"]
                        b["head"] = [round(float(v), 4) for v in c]
                        b["tail"] = [round(float(c[0]), 4), round(float(c[1]), 4), round(float(c[2] - wheels[b["name"]]["radius"]), 4)]
                out["wheels_fitted"] = sorted(wheels)
        except Exception:
            pass
    return out


def _vehicle_pieces(prims: List[Dict[str, Any]]):
    pieces = []
    labels_per_prim = []
    for pi, p in enumerate(prims):
        labels = _mesh_components(p["positions"], p["indices"])
        labels_per_prim.append(labels)
        for lab in np.unique(labels):
            P = p["positions"][labels == lab]
            lo, hi = P.min(axis=0), P.max(axis=0)
            pieces.append({"prim": pi, "label": lab, "c": (lo + hi) * 0.5, "ext": hi - lo})
    return pieces, labels_per_prim


def _find_vehicle_wheels(prims: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Find the four road wheels: round in Y/Z, thin in X, low, near each corner. Front is -Z."""
    pieces, _ = _vehicle_pieces(prims)
    allp = np.vstack([p["positions"] for p in prims])
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    ctr = (lo + hi) * 0.5
    H = float(hi[1] - lo[1]) or 1.0
    W = float(hi[0] - lo[0]) or 1.0
    best: Dict[str, Dict[str, Any]] = {}
    for q in pieces:
        ey, ez, ex = float(q["ext"][1]), float(q["ext"][2]), float(q["ext"][0])
        if ey < 0.08 * H or abs(ey - ez) > 0.2 * max(ey, ez) or ex > 0.9 * ey:
            continue
        if q["c"][1] - lo[1] > 0.45 * H or abs(q["c"][0] - ctr[0]) < 0.2 * W:
            continue
        side = "l" if q["c"][0] > ctr[0] else "r"
        end = "f" if q["c"][2] < ctr[2] else "b"
        name = f"wheel_{end}{side}"
        if name not in best or ey > best[name]["radius"] * 2:
            best[name] = {"center": q["c"].copy(), "radius": ey * 0.5}
    return best if len(best) == 4 else {}


def _compute_rigid_vehicle_weights(prims: List[Dict[str, Any]], bones: List[Dict[str, Any]]):
    """Every piece is rigid: wheel pieces (tire, rim, hub) follow their wheel bone, everything else the chassis."""
    idx = {b["name"]: i for i, b in enumerate(bones)}
    root = idx.get("root", 0)
    wheels = [(idx[b["name"]], np.array(b["head"], float)) for b in bones if b["name"].startswith("wheel_")]
    allp = np.vstack([p["positions"] for p in prims])
    H = float(allp[:, 1].max() - allp[:, 1].min()) or 1.0
    pieces, labels_per_prim = _vehicle_pieces(prims)
    out = []
    for pi, p in enumerate(prims):
        n = len(p["positions"])
        joints = np.zeros((n, 4), dtype=np.uint16)
        joints[:, 0] = root
        weights = np.zeros((n, 4), dtype=np.float32)
        weights[:, 0] = 1.0
        for q in pieces:
            if q["prim"] != pi or not wheels:
                continue
            d = [float(np.linalg.norm(q["c"] - c)) for _, c in wheels]
            k = int(np.argmin(d))
            # Close to a wheel centre and no bigger than a wheel: part of that wheel.
            if d[k] < 0.18 * H and float(q["ext"].max()) < 0.6 * H:
                joints[labels_per_prim[pi] == q["label"], 0] = wheels[k][0]
        out.append((joints, weights))
    return out


# ---------------------------------------------------------------------------
# 3D Automatic Skinning (JOINTS_0 & WEIGHTS_0) + Quaternion Helpers
# ---------------------------------------------------------------------------

def _euler_deg_to_quat(rx: float, ry: float, rz: float) -> Tuple[float, float, float, float]:
    """Convert XYZ Euler angles (degrees) to glTF quaternion (x, y, z, w)."""
    hx, hy, hz = math.radians(rx) * 0.5, math.radians(ry) * 0.5, math.radians(rz) * 0.5
    cx, sx = math.cos(hx), math.sin(hx)
    cy, sy = math.cos(hy), math.sin(hy)
    cz, sz = math.cos(hz), math.sin(hz)
    # Z * Y * X order
    x = sx * cy * cz - cx * sy * sz
    y = cx * sy * cz + sx * cy * sz
    z = cx * cy * sz - sx * sy * cz
    w = cx * cy * cz + sx * sy * sz
    n = math.sqrt(x * x + y * y + z * z + w * w) + 1e-8
    return (x / n, y / n, z / n, w / n)


def _compute_3d_skin_weights(positions: np.ndarray, bones: List[Dict[str, Any]]) -> Tuple[np.ndarray, np.ndarray]:
    """Compute top-4 bone indices (uint16) and normalized weights (float32) per vertex."""
    n_verts = len(positions)
    n_bones = len(bones)
    all_w = np.zeros((n_verts, n_bones), dtype=np.float32)

    for bi, b in enumerate(bones):
        a = np.array(b["head"], dtype=np.float32)
        c = np.array(b["tail"], dtype=np.float32)
        ab = c - a
        ab_len2 = float(np.dot(ab, ab)) + 1e-6
        proj = np.clip(((positions - a) @ ab) / ab_len2, 0.0, 1.0)
        closest = a[None, :] + proj[:, None] * ab[None, :]
        dist2 = np.sum((positions - closest) ** 2, axis=1)
        rad = max(0.15, min(3.0, float(b.get("radius", 1.0))))
        scaled_d2 = dist2 / (rad * rad)
        all_w[:, bi] = 1.0 / np.power(scaled_d2 + 0.008, 2.5)

    # Pick top 4 influences per vertex
    k = min(4, n_bones)
    top_idx = np.argsort(-all_w, axis=1)[:, :k]
    top_val = np.take_along_axis(all_w, top_idx, axis=1)
    top_val /= np.maximum(top_val.sum(axis=1, keepdims=True), 1e-8)

    joints = np.zeros((n_verts, 4), dtype=np.uint16)
    weights = np.zeros((n_verts, 4), dtype=np.float32)
    joints[:, :k] = top_idx.astype(np.uint16)
    weights[:, :k] = top_val.astype(np.float32)
    return joints, weights


def _mesh_components(positions: np.ndarray, indices: np.ndarray) -> np.ndarray:
    """Label each vertex with its connected mesh piece (coincident verts welded so split normals don't split parts)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    q = np.round(positions / 1e-5).astype(np.int64)
    _, weld = np.unique(q, axis=0, return_inverse=True)
    weld = weld.ravel()
    tri = indices.reshape(-1, 3)
    edges = weld[np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]]])]
    n = int(weld.max()) + 1
    graph = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n))
    _, labels = connected_components(graph, directed=False)
    return labels[weld]


def _select_weapon_parts(parts: List[Dict[str, Any]], kind: str, is_long: bool) -> List[str]:
    """Assign each rigid gun piece to a bone. Two passes: describe pieces, then pick the single best
    magazine / trigger / pump so look-alike pieces (pistol grip vs. magazine, guard vs. trigger) don't collide.

    glTF axes: muzzle -Z, rear +Z, up +Y. u = 0 at muzzle .. 1 at rear, v = 0 bottom .. 1 top. ext = size in metres.
    """
    out = ["root"] * len(parts)

    def pick(cands, key):
        return max(cands, key=key) if cands else None

    if kind in ("sword", "axe", "knife", "hammer"):
        return out
    if kind == "revolver":
        # No slide: the hammer (rearmost high piece) cocks, the cylinder swings out on reload, the barrel stays put.
        top = [i for i, q in enumerate(parts) if q["c"][1] > 0.6 and max(q["ext"]) < 0.04]
        h = pick(top, key=lambda i: parts[i]["c"][2])
        if h is not None:
            out[h] = "slide_bolt"
        cyl = [i for i, q in enumerate(parts) if abs(q["ext"][0] - q["ext"][1]) < 0.006 and q["ext"][0] > 0.04 and q["ext"][2] < 0.07]
        c = pick(cyl, key=lambda i: parts[i]["ext"][0])
        if c is not None:
            out[c] = "mag"
            cc = parts[c]
            for i, q in enumerate(parts):  # flutes ride on the cylinder
                if i != c and out[i] == "root" and q["ext"][2] < 0.06 and all(cc["lo"][k] - 0.02 <= q["c"][k] <= cc["hi"][k] + 0.02 for k in range(3)):
                    out[i] = "mag"
    elif not is_long:
        for i, q in enumerate(parts):
            if q["lo"][1] > 0.66:
                out[i] = "slide_bolt"  # slide, barrel top, sights: everything that rides on top
        top = [i for i in range(len(parts)) if out[i] == "slide_bolt"]
        if top and kind in ("heavy_pistol", "hand_cannon", "magnum_pistol"):
            # Gas-operated hand cannon (Desert Eagle): the barrel is fixed to the frame and only the rear slide cycles.
            # The slide is the biggest top block reaching the back of the gun; what lies ahead of it is barrel
            # (rail, brake, flutes, front sight), and anything lower than the slide is frame (dust cover).
            rear = [i for i in top if parts[i]["hi"][2] > 0.75] or top
            body = max(rear, key=lambda i: float(np.prod(parts[i]["ext"])))
            for i in top:
                if i == body:
                    continue
                if parts[i]["c"][2] < parts[body]["lo"][2]:
                    out[i] = "barrel"
                elif parts[i]["lo"][1] < parts[body]["lo"][1] - 0.03:
                    out[i] = "root"
            top = []
        if top:
            body = max(top, key=lambda i: parts[i]["ext"][2])  # the longest top piece is the slide itself
            for i in top:
                # A suppressor or compensator sits wholly ahead of the slide: it is on the barrel, it does not cycle.
                # Small caps (the dark muzzle bore, a front sight) ride on the barrel tip that cycles with the slide.
                if i != body and parts[i]["hi"][2] < parts[body]["lo"][2] + 0.02 and float(parts[i]["ext"][2]) > 0.03:
                    out[i] = "barrel"
        mag = [i for i, q in enumerate(parts) if out[i] == "root" and q["hi"][1] < 0.25 and q["c"][2] > 0.45]
        m = pick(mag, key=lambda i: -parts[i]["c"][1])
        if m is not None:
            out[m] = "mag"
            # The baseplate is only the bottom of the magazine: the magazine body slides up inside the grip.
            # It is centred, narrower than the baseplate, tall, sits right on top of it and inside its footprint.
            base = parts[m]
            for i, q in enumerate(parts):
                if (out[i] == "root" and abs(q["cx"]) < 0.004 and q["ext"][0] < 0.85 * base["ext"][0]
                        and q["ext"][1] > 0.04 and q["lo"][1] <= base["hi"][1] + 0.08
                        and base["lo"][2] - 0.05 <= q["c"][2] <= base["hi"][2] + 0.05):
                    out[i] = "mag"
    else:
        mag = [i for i, q in enumerate(parts)
               if q["hi"][1] < 0.72 and q["ext"][2] < 0.12 and q["ext"][1] > 0.05 and 0.4 < q["c"][2] < 0.8]
        m = pick(mag, key=lambda i: -parts[i]["c"][2])  # most forward one; the pistol grip sits behind it
        if m is not None and kind != "shotgun":
            out[m] = "mag"
        if kind == "shotgun":
            pump = [i for i, q in enumerate(parts)
                    if 0.10 < q["ext"][2] < 0.32 and q["ext"][1] > 0.03 and q["c"][2] < 0.5 and 0.3 < q["c"][1] < 0.8]
            for i in pump:
                out[i] = "pump"
        else:
            bolt = [i for i, q in enumerate(parts)
                    if out[i] == "root" and max(q["ext"]) < 0.05 and q["hi"][1] > 0.6 and 0.35 < q["c"][2] < 0.8]
            b = pick(bolt, key=lambda i: abs(parts[i]["cx"]))  # charging handles stick out sideways
            if b is not None:
                out[b] = "slide_bolt"
    trig = [i for i, q in enumerate(parts)
            if out[i] == "root" and max(q["ext"]) < 0.035 and q["ext"][1] >= q["ext"][2] * 0.9 and abs(q["cx"]) < 0.008
            and 0.2 < q["c"][1] < 0.75 and 0.3 < q["c"][2] < 0.85]
    # The trigger is a thin blade: the thinnest piece (side to side) wins, so the wider trigger-guard strut never takes
    # the trigger bone; ties go to the most rearward one (the blade sits behind the guard's front strut). A blade that is
    # tilted back still counts, so tallness is not required.
    t = pick(trig, key=lambda i: (-round(float(parts[i]["ext"][0]) * 1000), parts[i]["c"][2]))
    if t is not None:
        out[t] = "trigger"
    return out


def _fps_hand_pieces(comps: List[Tuple[Any, ...]]) -> List[bool]:
    """Which mesh pieces are first-person hands/forearms joined into a gun viewmodel (they follow root and must not
    count when measuring the gun). Gun parts are narrow and sit on the gun's centre line; palms are 58-76 mm wide and
    forearms hang off to the sides. A Desert Eagle with hands lost its trigger and magazine bones to this."""
    if not comps:
        return []
    ext = [c[3] - c[2] for c in comps]
    xc = [float((c[2][0] + c[3][0]) * 0.5) for c in comps]
    narrow = [x for x, e in zip(xc, ext) if e[0] < 0.045]
    centre = float(np.median(narrow)) if narrow else 0.0
    # (a curled-finger block is short along the gun but tall, so height counts as well as length)
    return [bool((e[0] > 0.057 and (e[2] > 0.03 or e[1] > 0.03)) or abs(x - centre) > 0.03 or max(e) > 0.30 and e[0] > 0.045)
            for x, e in zip(xc, ext)]


def _compute_rigid_weapon_weights(prims: List[Dict[str, Any]], bones: List[Dict[str, Any]], kind: str) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Mechanical guns need rigid parts: every mesh piece follows exactly one bone (weight 1.0)."""
    idx = {b["name"]: i for i, b in enumerate(bones)}
    root = idx.get("root", 0)
    labels_per_prim = []
    comps = []
    for pi, p in enumerate(prims):
        labels = _mesh_components(p["positions"], p["indices"])
        labels_per_prim.append(labels)
        for lab in np.unique(labels):
            P = p["positions"][labels == lab]
            comps.append((pi, lab, P.min(axis=0), P.max(axis=0), P))
    hand = _fps_hand_pieces(comps)
    gun_pos = [c[4] for c, h in zip(comps, hand) if not h] or [c[4] for c in comps]
    all_pos = np.vstack(gun_pos)       # the gun's own box: FPS hands joined into the mesh used to stretch it
    g_min, g_max = all_pos.min(axis=0), all_pos.max(axis=0)
    size = np.maximum(g_max - g_min, 1e-6)
    is_long = kind in ("shotgun", "rifle", "smg", "sniper") or float(size[2]) > 0.4
    parts: List[Dict[str, Any]] = []
    gun_idx = []
    for k, ((pi, lab, mn, mx, P), h) in enumerate(zip(comps, hand)):
        if h:
            continue
        lo, hi = (mn - g_min) / size, (mx - g_min) / size
        parts.append({"prim": pi, "label": lab, "lo": lo, "hi": hi, "c": (lo + hi) * 0.5,
                      "ext": mx - mn, "cx": float(P[:, 0].mean() - (g_min[0] + g_max[0]) * 0.5)})
    chosen = _select_weapon_parts(parts, kind, is_long)
    out = []
    for pi, p in enumerate(prims):
        n = len(p["positions"])
        joints = np.zeros((n, 4), dtype=np.uint16)
        joints[:, 0] = root
        weights = np.zeros((n, 4), dtype=np.float32)
        weights[:, 0] = 1.0
        for q, bone in zip(parts, chosen):
            if q["prim"] == pi:
                joints[labels_per_prim[pi] == q["label"], 0] = idx.get(bone, root)
        out.append((joints, weights))
    return out


# ---------------------------------------------------------------------------
# Rigged + Animated glTF 2.0 (.glb) Exporter
# ---------------------------------------------------------------------------

def fit_weapon_mechanism_bones(glb_path: Path, skeleton: Dict[str, Any]) -> Dict[str, Any]:
    """Move the trigger and mag bones onto the real trigger blade and magazine.

    The preset puts them at fixed fractions of the bounding box. A trigger then swings around a point that is not
    its pin (it looks like it slides instead of pulling back), and a raked magazine drops straight down through the
    side of the grip. Here the trigger head becomes the top of the blade (its pivot) and the mag bone runs from the
    top of the magazine to the bottom along its long axis, which the reload clips use as the drop direction.
    """
    bones = skeleton.get("bones", [])
    idx = {b["name"]: i for i, b in enumerate(bones)}
    if not {"root", "mag", "trigger"} <= set(idx):
        return skeleton
    try:
        prims, _, _, _ = read_glb_geometry(Path(glb_path))
        skin = _compute_rigid_weapon_weights(prims, bones, str(skeleton.get("weapon_kind", "")).lower())
    except Exception:
        return skeleton
    def verts_of(name: str) -> np.ndarray:
        pts = [p["positions"][j[:, 0] == idx[name]] for p, (j, _) in zip(prims, skin)]
        pts = [q for q in pts if len(q)]
        return np.vstack(pts) if pts else np.zeros((0, 3))
    fitted = []
    tv = verts_of("trigger")
    if len(tv) >= 4:
        top_y = float(tv[:, 1].max())
        top = tv[tv[:, 1] >= top_y - 0.15 * float(np.ptp(tv[:, 1]) or 1e-4)]
        bot_y = float(tv[:, 1].min())
        bot = tv[tv[:, 1] <= bot_y + 0.15 * float(np.ptp(tv[:, 1]) or 1e-4)]
        bones[idx["trigger"]]["head"] = [round(float(v), 4) for v in (top[:, 0].mean(), top_y, top[:, 2].mean())]
        bones[idx["trigger"]]["tail"] = [round(float(v), 4) for v in (bot[:, 0].mean(), bot_y, bot[:, 2].mean())]
        fitted.append("trigger")
    mv = verts_of("mag")
    if len(mv) >= 8:
        c = mv.mean(axis=0)
        _, _, vt = np.linalg.svd(mv - c, full_matrices=False)
        axis = vt[0] / (np.linalg.norm(vt[0]) or 1.0)
        if axis[1] > 0:
            axis = -axis  # point down: head = top of the magazine, tail = bottom
        if abs(axis[1]) < 0.5:  # a sideways piece is not a drop axis; fall back to straight down
            axis = np.array([0.0, -1.0, 0.0])
        t = (mv - c) @ axis
        bones[idx["mag"]]["head"] = [round(float(v), 4) for v in (c + axis * t.min())]
        bones[idx["mag"]]["tail"] = [round(float(v), 4) for v in (c + axis * t.max())]
        fitted.append("mag")
    if fitted:
        skeleton["mechanism_fitted"] = fitted
    return skeleton


def _resolve_rigid_part_bone(part_name: str, bone_idx: Dict[str, int]) -> Optional[int]:
    """Resolve 100% rigid single-bone binding from explicit `__bone_<name>` tag or rigid gear/weapon part names."""
    nm = (part_name or "").strip().lower()
    if not nm:
        return None
    # 1. Explicit user lock from 3D Studio ("part__bone_hand_r")
    if "__bone_" in nm:
        tag = nm.split("__bone_", 1)[1].strip()
        if tag in bone_idx:
            return bone_idx[tag]
    # 2. Weapon FPS rigid parts
    if "slide_bolt" in bone_idx and any(k in nm for k in ("slide", "serration", "rear_sight", "front_sight", "tritium", "ejection")):
        return bone_idx["slide_bolt"]
    if "mag" in bone_idx and "mag" in nm:
        return bone_idx["mag"]
    if "trigger" in bone_idx and "trig" in nm and "guard" not in nm:
        return bone_idx["trigger"]
    if "barrel" in bone_idx and any(k in nm for k in ("barrel", "muzzle", "suppressor")):
        return bone_idx["barrel"]
    # 3. Humanoid held weapons & rigid headgear (prevents rubber-bending guns & helmets!)
    if "hand_r" in bone_idx and any(k in nm for k in ("rifle", "m4_", "gun_", "pistol_", "scope", "suppressor", "muzzle_flash", "quad_rail", "stanag", "vert_grip", "acog", "buttstock", "buffer_tube", "handguard")):
        return bone_idx["hand_r"]
    if "head" in bone_idx and any(k in nm for k in ("helmet", "visor", "goggles", "nvg", "earcup", "balaclava")):
        return bone_idx["head"]
    return None


def _apply_rigid_part_overrides(
    prims: List[Dict[str, Any]],
    bones: List[Dict[str, Any]],
    skin_list: List[Tuple[np.ndarray, np.ndarray]],
) -> List[Tuple[np.ndarray, np.ndarray]]:
    bone_idx = {b["name"].lower(): i for i, b in enumerate(bones)}
    fixed: List[Tuple[np.ndarray, np.ndarray]] = []
    for p, (j, w) in zip(prims, skin_list):
        bi = _resolve_rigid_part_bone(str(p.get("name", "")), bone_idx)
        if bi is not None:
            n = len(p["positions"])
            rj = np.zeros((n, 4), dtype=np.uint16)
            rw = np.zeros((n, 4), dtype=np.float32)
            rj[:, 0] = bi
            rw[:, 0] = 1.0
            fixed.append((rj, rw))
        else:
            fixed.append((j, w))
    return fixed


def compute_skin_for_prims(prims: List[Dict[str, Any]], skeleton: Dict[str, Any]) -> List[Tuple[np.ndarray, np.ndarray]]:
    """(joints, weights) per primitive: rigid parts for guns and vehicles, chain-restricted weights for the
    36-bone humanoid, distance weights for anything else, plus explicit/named rigid bone locks."""
    bones = skeleton.get("bones", [])
    bone_names = {b["name"] for b in bones}
    rigid = None
    if skeleton.get("preset") == "weapon" or {"root", "slide_bolt", "mag", "trigger"} <= bone_names:
        try:
            rigid = _compute_rigid_weapon_weights(prims, bones, str(skeleton.get("weapon_kind", "")).lower())
        except Exception:
            rigid = None  # fall back to distance skinning
    if rigid is None and (skeleton.get("preset") == "vehicle" or {"wheel_fl", "wheel_fr", "wheel_bl", "wheel_br"} <= bone_names):
        try:
            rigid = _compute_rigid_vehicle_weights(prims, bones)
        except Exception:
            rigid = None
    if rigid is not None:
        return _apply_rigid_part_overrides(prims, bones, rigid)
    from .humanoid_rig import compute_humanoid_skin_weights, is_humanoid36
    humanoid36 = is_humanoid36(bone_names)
    out = []
    for p in prims:
        pos = p["positions"].astype("<f4")
        out.append(compute_humanoid_skin_weights(pos, bones) if humanoid36 else _compute_3d_skin_weights(pos, bones))
    return _apply_rigid_part_overrides(prims, bones, out)


def export_rigged_animated_glb(
    src_glb: Path,
    skeleton: Dict[str, Any],
    animations: List[Dict[str, Any]],
    out_glb: Path,
) -> Dict[str, Any]:
    """Attach a 3D skeleton and 1+ keyframe animations to a .glb, preserving ALL embedded PBR textures."""
    prims, materials, _, _, embedded_images = read_glb_full(src_glb)
    bones = skeleton.get("bones", [])
    if not bones:
        raise ValueError("3D skeleton has no bones.")

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bin_chunks = bytearray()
    buffer_views: List[Dict[str, Any]] = []
    accessors: List[Dict[str, Any]] = []

    def _append_buf(raw: bytes, target: Optional[int] = None) -> int:
        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)
        off = len(bin_chunks)
        bin_chunks.extend(raw)
        bv: Dict[str, Any] = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        buffer_views.append(bv)
        return len(buffer_views) - 1

    # 1. Build skinned mesh primitives
    gltf_prims = []
    skin = compute_skin_for_prims(prims, skeleton)
    for pi, p in enumerate(prims):
        pos = p["positions"].astype("<f4")
        nor = p["normals"].astype("<f4")
        uv = p["uvs"].astype("<f4")
        ind = p["indices"].astype("<u4")
        jnt, wgt = skin[pi]
        jnt = jnt.astype("<u2")
        wgt = wgt.astype("<f4")

        bv_pos = _append_buf(pos.tobytes(), 34962)
        bv_nor = _append_buf(nor.tobytes(), 34962)
        bv_uv = _append_buf(uv.tobytes(), 34962)
        bv_jnt = _append_buf(jnt.tobytes(), 34962)
        bv_wgt = _append_buf(wgt.tobytes(), 34962)
        bv_ind = _append_buf(ind.tobytes(), 34963)

        acc_pos = len(accessors)
        accessors.append({
            "bufferView": bv_pos, "componentType": 5126, "count": len(pos), "type": "VEC3",
            "min": [float(x) for x in pos.min(axis=0)], "max": [float(x) for x in pos.max(axis=0)],
        })
        acc_nor = len(accessors)
        accessors.append({"bufferView": bv_nor, "componentType": 5126, "count": len(nor), "type": "VEC3"})
        acc_uv = len(accessors)
        accessors.append({"bufferView": bv_uv, "componentType": 5126, "count": len(uv), "type": "VEC2"})
        acc_jnt = len(accessors)
        accessors.append({"bufferView": bv_jnt, "componentType": 5123, "count": len(jnt), "type": "VEC4"})
        acc_wgt = len(accessors)
        accessors.append({"bufferView": bv_wgt, "componentType": 5126, "count": len(wgt), "type": "VEC4"})
        acc_ind = len(accessors)
        accessors.append({"bufferView": bv_ind, "componentType": 5125, "count": len(ind), "type": "SCALAR"})

        gltf_prims.append({
            "attributes": {
                "POSITION": acc_pos,
                "NORMAL": acc_nor,
                "TEXCOORD_0": acc_uv,
                "JOINTS_0": acc_jnt,
                "WEIGHTS_0": acc_wgt,
            },
            "indices": acc_ind,
            "material": p["material"],
        })

    # 2. Build node hierarchy: node 0 = skinned mesh, nodes 1..N = joints
    bone_idx_map = {b["name"]: i for i, b in enumerate(bones)}
    joint_node_indices = [i + 1 for i in range(len(bones))]

    nodes: List[Dict[str, Any]] = [
        {"name": out_glb.stem, "mesh": 0, "skin": 0},
    ]
    children_map: Dict[int, List[int]] = {i: [] for i in range(len(bones))}
    root_joint_nodes: List[int] = []

    for i, b in enumerate(bones):
        parent = b.get("parent")
        if parent and parent in bone_idx_map:
            p_idx = bone_idx_map[parent]
            children_map[p_idx].append(i + 1)
            p_head = np.array(bones[p_idx]["head"], dtype=np.float32)
            local_t = (np.array(b["head"], dtype=np.float32) - p_head).tolist()
        else:
            root_joint_nodes.append(i + 1)
            local_t = [float(x) for x in b["head"]]
        node_entry: Dict[str, Any] = {
            "name": b["name"],
            "translation": [round(x, 5) for x in local_t],
            "rotation": [0.0, 0.0, 0.0, 1.0],
        }
        nodes.append(node_entry)

    for i, child_list in children_map.items():
        if child_list:
            nodes[i + 1]["children"] = child_list

    # 3. Inverse Bind Matrices (column-major 4x4 translation(-head))
    ibms = []
    for b in bones:
        hx, hy, hz = [float(x) for x in b["head"]]
        # Column-major MAT4
        mat = np.array([
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            -hx, -hy, -hz, 1,
        ], dtype="<f4")
        ibms.append(mat)
    ibm_arr = np.concatenate(ibms, axis=0)
    bv_ibm = _append_buf(ibm_arr.tobytes())
    acc_ibm = len(accessors)
    accessors.append({"bufferView": bv_ibm, "componentType": 5126, "count": len(bones), "type": "MAT4"})

    skins = [{
        "name": "Skeleton",
        "inverseBindMatrices": acc_ibm,
        "joints": joint_node_indices,
        "skeleton": root_joint_nodes[0] if root_joint_nodes else 1,
    }]

    # 4. Build glTF Animations
    gltf_anims = []
    for anim in animations:
        channels = []
        samplers = []
        tracks = anim.get("tracks", {})
        for b_name, kfs in tracks.items():
            if b_name not in bone_idx_map or not kfs:
                continue
            b_idx = bone_idx_map[b_name]
            node_idx = b_idx + 1
            base_t = np.array(nodes[node_idx]["translation"], dtype=np.float32)

            def _vec3(val: Any) -> List[float]:
                if isinstance(val, (int, float)):
                    return [0.0, 0.0, float(val)]
                if isinstance(val, (list, tuple)):
                    v = [float(x) for x in val[:3]]
                    while len(v) < 3:
                        v.append(0.0)
                    return v
                return [0.0, 0.0, 0.0]

            kfs_sorted = sorted(kfs, key=lambda k: float(k.get("t", 0.0)))
            # Deduplicate identical timestamps (strictly increasing required by glTF 2.0)
            dedup_kfs: List[Dict[str, Any]] = []
            for kf in kfs_sorted:
                t_val = float(kf.get("t", 0.0))
                if dedup_kfs and abs(t_val - float(dedup_kfs[-1].get("t", 0.0))) < 1e-5:
                    dedup_kfs[-1] = kf
                else:
                    dedup_kfs.append(kf)
            key_t = np.array([float(k.get("t", 0.0)) for k in dedup_kfs], dtype=np.float64)
            key_rot = np.array([_vec3(k.get("rot")) for k in dedup_kfs], dtype=np.float64)
            key_pos = np.array([_vec3(k.get("pos")) for k in dedup_kfs], dtype=np.float64)
            stepped = "step" in str(anim.get("easing", "")).lower()
            if len(key_t) >= 2 and not stepped:
                # Bake a smooth curve: monotone cubic (PCHIP) eases in/out of every key without overshoot,
                # so holds stay held and recoil snaps stay sharp. Sampled at >= 30 fps for game playback.
                from scipy.interpolate import PchipInterpolator
                bake_fps = max(30, int(anim.get("fps", 30) or 30))
                n_samples = max(2, int(round((key_t[-1] - key_t[0]) * bake_fps)) + 1)
                dense_t = np.unique(np.concatenate([np.linspace(key_t[0], key_t[-1], n_samples), key_t]))
                dense_rot = PchipInterpolator(key_t, key_rot, axis=0)(dense_t)
                dense_pos = PchipInterpolator(key_t, key_pos, axis=0)(dense_t)
            else:
                dense_t, dense_rot, dense_pos = key_t, key_rot, key_pos
            times = dense_t.astype("<f4")
            quats = np.array([_euler_deg_to_quat(*r) for r in dense_rot], dtype="<f4")
            # Keep quaternion hemisphere consistent so slerp never takes the long way round (sudden spins).
            for qi in range(1, len(quats)):
                if float(np.dot(quats[qi], quats[qi - 1])) < 0.0:
                    quats[qi] = -quats[qi]
            trans = np.array([base_t + p.astype(np.float32) for p in dense_pos], dtype="<f4")

            bv_t = _append_buf(times.tobytes())
            acc_t = len(accessors)
            accessors.append({
                "bufferView": bv_t, "componentType": 5126, "count": len(times), "type": "SCALAR",
                "min": [float(times.min())], "max": [float(times.max())],
            })

            bv_q = _append_buf(quats.tobytes())
            acc_q = len(accessors)
            accessors.append({"bufferView": bv_q, "componentType": 5126, "count": len(quats), "type": "VEC4"})

            samp_r = len(samplers)
            samplers.append({"input": acc_t, "interpolation": "STEP" if stepped else "LINEAR", "output": acc_q})
            channels.append({"sampler": samp_r, "target": {"node": node_idx, "path": "rotation"}})

            # Only add translation channel if position actually moves
            if np.any(np.abs(trans - base_t[None, :]) > 1e-5):
                bv_tr = _append_buf(trans.tobytes())
                acc_tr = len(accessors)
                accessors.append({"bufferView": bv_tr, "componentType": 5126, "count": len(trans), "type": "VEC3"})
                samp_tr = len(samplers)
                samplers.append({"input": acc_t, "interpolation": "STEP" if stepped else "LINEAR", "output": acc_tr})
                channels.append({"sampler": samp_tr, "target": {"node": node_idx, "path": "translation"}})

        if channels:
            gltf_anims.append({
                "name": anim.get("name", "animation"),
                "channels": channels,
                "samplers": samplers,
            })

    # 5. Re-pack embedded PBR textures so baked PS2/PS3 maps are preserved in the animated .glb!
    gltf_images = []
    gltf_textures = []
    for img_info in embedded_images:
        bv_img = _append_buf(img_info["bytes"])
        idx = len(gltf_images)
        gltf_images.append({"bufferView": bv_img, "mimeType": img_info["mimeType"], "name": img_info["name"]})
        gltf_textures.append({"source": idx})

    while len(bin_chunks) % 4 != 0:
        bin_chunks.append(0)

    gltf_out: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "CodeForge Studio Rigged & Animated 3D"},
        "scene": 0,
        "scenes": [{"nodes": [0] + root_joint_nodes}],
        "nodes": nodes,
        "meshes": [{"name": out_glb.stem, "primitives": gltf_prims}],
        "materials": materials,
        "skins": skins,
        "buffers": [{"byteLength": len(bin_chunks)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    if gltf_images:
        gltf_out["images"] = gltf_images
        gltf_out["textures"] = gltf_textures
    if gltf_anims:
        gltf_out["animations"] = gltf_anims

    json_bytes = json.dumps(gltf_out, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunks)
    with open(out_glb, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(bin_chunks), 0x004E4942))
        f.write(bin_chunks)

    return {
        "glb_file": out_glb.name,
        "bone_count": len(bones),
        "animation_count": len(gltf_anims),
        "animation_names": [a["name"] for a in gltf_anims],
    }


def build_detailed_weapon_clips(weapon_kind: str = "pistol") -> List[Dict[str, Any]]:
    """Build studio-grade 4-clip mechanical FPS weapon pack (idle, draw, shoot, reload)
    with weapon-specific blowback, shotgun 2-beat pump rack, sniper 4-stage bolt cycle, and mag drop/seat."""
    wk = (weapon_kind or "pistol").lower()
    is_sg = "shotgun" in wk
    is_sn = "sniper" in wk
    is_rf = "rifle" in wk or "carbine" in wk or "smg" in wk

    idle = {
        "name": "idle", "duration": 1.8, "loop": True,
        "tracks": {
            "root": [
                {"t": 0.0,  "rot": [0.0, 0.0, 0.0],    "pos": [0.0, 0.0, 0.0]},
                {"t": 0.45, "rot": [0.4, 0.3, 0.25],   "pos": [0.002, -0.002, 0.0]},
                {"t": 0.90, "rot": [0.7, 0.0, 0.0],    "pos": [0.0, -0.004, 0.0]},
                {"t": 1.35, "rot": [0.35, -0.3, -0.25],"pos": [-0.002, -0.002, 0.0]},
                {"t": 1.8,  "rot": [0.0, 0.0, 0.0],    "pos": [0.0, 0.0, 0.0]},
            ],
        },
    }
    draw = {
        "name": "draw", "duration": 0.36 if not is_sn else 0.48, "loop": False,
        "tracks": {
            "root": [
                {"t": 0.0,  "rot": [-28.0, 12.0, -18.0], "pos": [0.04, -0.14, 0.06]},
                {"t": 0.20, "rot": [4.5, -2.0, 3.0],     "pos": [0.0, 0.012, -0.01]},
                {"t": 0.36 if not is_sn else 0.48, "rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]},
            ],
        },
    }

    if is_sg:
        shoot = {
            "name": "shoot", "duration": 0.56, "loop": False,
            "tracks": {
                "root": [
                    {"t": 0.0,  "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                    {"t": 0.05, "rot": [7.5, 0, -1.5],"pos": [0, 0.008, 0.036]},
                    {"t": 0.20, "rot": [2.0, 0, 4.0], "pos": [0, 0.002, 0.010]},
                    {"t": 0.34, "rot": [4.0, 0, 6.0], "pos": [0, -0.004, 0.018]},
                    {"t": 0.56, "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                ],
                "pump": [
                    {"t": 0.0,  "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.22, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.34, "rot": [0, 0, 0], "pos": [0, 0, 0.11]},
                    {"t": 0.48, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                ],
                "slide_bolt": [
                    {"t": 0.0,  "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.24, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.34, "rot": [0, 0, 0], "pos": [0, 0, 0.075]},
                    {"t": 0.48, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                ],
                "trigger": [
                    {"t": 0.0,  "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                    {"t": 0.03, "rot": [-22, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.14, "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                ],
            },
        }
    elif is_sn:
        shoot = {
            "name": "shoot", "duration": 0.82, "loop": False,
            "tracks": {
                "root": [
                    {"t": 0.0,  "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                    {"t": 0.06, "rot": [8.5, 0, -2.0],"pos": [0, 0.010, 0.044]},
                    {"t": 0.24, "rot": [1.5, 0, 8.0], "pos": [0, 0.0, 0.012]},
                    {"t": 0.48, "rot": [3.5, 0, 10.0],"pos": [0, -0.004, 0.020]},
                    {"t": 0.68, "rot": [1.0, 0, 3.0], "pos": [0, 0.0, 0.005]},
                    {"t": 0.82, "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                ],
                "slide_bolt": [
                    {"t": 0.0,  "rot": [0, 0, 0],    "pos": [0, 0, 0]},
                    {"t": 0.26, "rot": [0, 0, 52.0], "pos": [0, 0, 0]},
                    {"t": 0.44, "rot": [0, 0, 52.0], "pos": [0, 0, 0.095]},
                    {"t": 0.62, "rot": [0, 0, 52.0], "pos": [0, 0, 0]},
                    {"t": 0.74, "rot": [0, 0, 0],    "pos": [0, 0, 0]},
                ],
                "trigger": [
                    {"t": 0.0,  "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                    {"t": 0.04, "rot": [-20, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.16, "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                ],
            },
        }
    elif is_rf:
        shoot = {
            "name": "shoot", "duration": 0.14, "loop": False,
            "tracks": {
                "root": [
                    {"t": 0.0,  "rot": [0, 0, 0],    "pos": [0, 0, 0]},
                    {"t": 0.03, "rot": [3.2, 0, 0.5],"pos": [0, 0.003, 0.018]},
                    {"t": 0.14, "rot": [0, 0, 0],    "pos": [0, 0, 0]},
                ],
                "slide_bolt": [
                    {"t": 0.0,  "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.03, "rot": [0, 0, 0], "pos": [0, 0, 0.055]},
                    {"t": 0.10, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                ],
                "trigger": [
                    {"t": 0.0,  "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                    {"t": 0.02, "rot": [-18, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.09, "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                ],
            },
        }
    else:  # pistol
        shoot = {
            "name": "shoot", "duration": 0.22, "loop": False,
            "tracks": {
                "root": [
                    {"t": 0.0,  "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                    {"t": 0.04, "rot": [5.8, 0, -0.8],"pos": [0, 0.005, 0.024]},
                    {"t": 0.12, "rot": [-0.8, 0, 0.3],"pos": [0, -0.001, 0.002]},
                    {"t": 0.22, "rot": [0, 0, 0],     "pos": [0, 0, 0]},
                ],
                "slide_bolt": [
                    {"t": 0.0,  "rot": [0, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.04, "rot": [0, 0, 0], "pos": [0, 0, 0.068]},
                    {"t": 0.13, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                ],
                "trigger": [
                    {"t": 0.0,  "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                    {"t": 0.03, "rot": [-22, 0, 0], "pos": [0, 0, 0]},
                    {"t": 0.12, "rot": [0, 0, 0],   "pos": [0, 0, 0]},
                ],
            },
        }

    reload_dur = 1.25 if is_sn else (1.10 if is_rf else 1.0)
    reload = {
        "name": "reload", "duration": reload_dur, "loop": False,
        "tracks": {
            "root": [
                {"t": 0.0,               "rot": [0, 0, 0],       "pos": [0, 0, 0]},
                {"t": reload_dur * 0.18, "rot": [-14, 6, 22],    "pos": [-0.02, -0.025, 0.02]},
                {"t": reload_dur * 0.56, "rot": [-10, 4, 18],    "pos": [-0.015, -0.02, 0.015]},
                {"t": reload_dur * 0.66, "rot": [-5, 2, 16],     "pos": [-0.01, 0.008, 0.01]},
                {"t": reload_dur * 0.84, "rot": [4, -2, 8],      "pos": [0, 0.004, 0.02]},
                {"t": reload_dur,        "rot": [0, 0, 0],       "pos": [0, 0, 0]},
            ],
            "mag": [
                {"t": 0.0,               "rot": [0, 0, 0], "pos": [0, 0, 0]},
                {"t": reload_dur * 0.24, "rot": [0, 0, 0], "pos": [0, -0.18, 0.02]},
                {"t": reload_dur * 0.50, "rot": [0, 0, 0], "pos": [0, -0.18, 0.02]},
                {"t": reload_dur * 0.64, "rot": [0, 0, 0], "pos": [0, 0, 0]},
            ],
            "slide_bolt": [
                {"t": 0.0,               "rot": [0, 0, 0], "pos": [0, 0, 0]},
                {"t": reload_dur * 0.74, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                {"t": reload_dur * 0.84, "rot": [0, 0, 0], "pos": [0, 0, 0.075]},
                {"t": reload_dur * 0.94, "rot": [0, 0, 0], "pos": [0, 0, 0]},
            ],
            "pump": [
                {"t": 0.0,               "rot": [0, 0, 0], "pos": [0, 0, 0]},
                {"t": reload_dur * 0.72, "rot": [0, 0, 0], "pos": [0, 0, 0]},
                {"t": reload_dur * 0.84, "rot": [0, 0, 0], "pos": [0, 0, 0.11 if is_sg else 0.0]},
                {"t": reload_dur * 0.94, "rot": [0, 0, 0], "pos": [0, 0, 0]},
            ],
        },
    }
    return [idle, draw, shoot, reload]
