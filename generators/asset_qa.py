"""Game-readiness QA for generated GLBs.

Every check here comes from a real problem found while building DEADLINE with CodeForge assets:
whole-weapon metallic (washed-out white guns), pivots on a roof or a leg, identical sedan/truck sizes,
unrealistic scale. Used by /api/qa, the AI training loop, and available to the copilot.
"""
from __future__ import annotations

import io
import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

# (min, max) of the largest dimension in metres, by archetype family. Generous on purpose:
# it flags 10x mistakes, not style.
SIZE_RANGES = {
    "pistol": (0.12, 0.65), "revolver": (0.15, 0.65), "smg": (0.3, 1.0), "rifle": (0.6, 1.5),
    "shotgun": (0.6, 1.5), "sniper": (0.8, 1.7), "flamethrower": (0.6, 1.6), "knife": (0.15, 0.9),
    "sword": (0.6, 1.8), "axe": (0.3, 1.4),
    "zombie": (1.4, 2.8), "soldier": (1.4, 2.4), "robot": (1.2, 3.5), "quadruped": (0.5, 2.5),
    "car": (3.0, 12.0), "building": (2.0, 30.0), "tree": (1.5, 15.0),
    "crate": (0.1, 6.0), "barrel": (0.4, 1.6), "ammo_box": (0.1, 0.9), "medkit_3d": (0.1, 0.9),
    "turret": (0.4, 3.0), "barricade": (0.5, 5.0), "lamp": (0.2, 8.0),
}
WEAPONS = {"pistol", "revolver", "smg", "rifle", "shotgun", "sniper", "flamethrower", "knife", "sword", "axe"}
CHARACTERS = {"zombie", "soldier", "robot", "quadruped"}


def _read_glb(path: Path):
    b = Path(path).read_bytes()
    if b[:4] != b"glTF":
        raise ValueError("not a GLB")
    n = struct.unpack("<I", b[12:16])[0]
    g = json.loads(b[20:20 + n])
    return b, g, 20 + n + 8


def _world_bounds(g: Dict[str, Any]):
    mn = np.full(3, 1e9); mx = -mn

    def walk(i, t):
        nonlocal mn, mx
        nd = g["nodes"][i]
        t2 = t + np.array(nd.get("translation", [0, 0, 0]), dtype=float)
        if "mesh" in nd:
            for p in g["meshes"][nd["mesh"]]["primitives"]:
                a = g["accessors"][p["attributes"]["POSITION"]]
                if "min" in a and "max" in a:
                    mn = np.minimum(mn, np.array(a["min"]) + t2)
                    mx = np.maximum(mx, np.array(a["max"]) + t2)
        for c in nd.get("children", []):
            walk(c, t2)

    for r in g.get("scenes", [{}])[g.get("scene", 0)].get("nodes", []):
        walk(r, np.zeros(3))
    return mn, mx


def _image_channel(b: bytes, g: Dict[str, Any], off: int, tex_index: int):
    from PIL import Image
    src = g["textures"][tex_index]["source"]
    im = g["images"][src]
    if "bufferView" not in im:
        return None
    bv = g["bufferViews"][im["bufferView"]]
    st = off + bv.get("byteOffset", 0)
    return np.asarray(Image.open(io.BytesIO(b[st:st + bv["byteLength"]])).convert("RGB"))


def qa_glb(path: Path, archetype: str = "", prompt: str = "", require_rig: bool = True) -> Dict[str, Any]:
    """Return {'ok': bool, 'score': 0..100, 'issues': [...], 'metrics': {...}}."""
    issues: List[str] = []
    b, g, off = _read_glb(Path(path))
    arch = (archetype or "").lower()
    mn, mx = _world_bounds(g)
    size = (mx - mn) if mn[0] < 1e8 else np.zeros(3)
    biggest = float(size.max())
    metrics: Dict[str, Any] = {"size_m": [round(float(v), 3) for v in size], "min_y": round(float(mn[1]), 3),
                               "materials": len(g.get("materials", [])), "images": len(g.get("images", [])),
                               "animations": [a.get("name") for a in g.get("animations", [])],
                               "joints": len(g["skins"][0]["joints"]) if g.get("skins") else 0}
    tris = 0
    for m in g.get("meshes", []):
        for p in m["primitives"]:
            if "indices" in p:
                tris += g["accessors"][p["indices"]]["count"] // 3
    metrics["triangles"] = tris

    if biggest <= 0:
        issues.append("empty mesh: no geometry bounds")
    rng = SIZE_RANGES.get(arch)
    if rng and biggest > 0 and not (rng[0] <= biggest <= rng[1]):
        issues.append(f"scale: largest side {biggest:.2f} m outside {rng[0]}-{rng[1]} m for a {arch}")
    if arch not in WEAPONS and biggest > 0:
        if abs(mn[1]) > max(0.06, 0.03 * biggest):
            issues.append(f"pivot: lowest point at y={mn[1]:.2f} m, expected on the ground (0)")
        roots = g.get("scenes", [{}])[0].get("nodes", [])
        if roots:
            t = g["nodes"][roots[0]].get("translation")
            if t and abs(t[1]) > 0.5:
                issues.append(f"pivot: root node offset {t[1]:.2f} m up (joined around a high part)")

    # Metallic sanity: a mixed-material asset should not be uniformly metal.
    metal_mean = None
    for mat in g.get("materials", [])[:1]:
        pbr = mat.get("pbrMetallicRoughness", {})
        mf = float(pbr.get("metallicFactor", 1.0))
        if "metallicRoughnessTexture" in pbr:
            try:
                arr = _image_channel(b, g, off, pbr["metallicRoughnessTexture"]["index"])
                if arr is not None:
                    bch = arr[..., 2].astype(np.float32) / 255.0 * mf
                    metal_mean = float(bch.mean())
                    metrics["metal_mean"] = round(metal_mean, 3)
                    metrics["metal_std"] = round(float(bch.std()), 3)
                    if arch in WEAPONS | CHARACTERS and bch.std() < 0.02 and metal_mean > 0.35:
                        issues.append(f"metallic: whole asset uniformly {metal_mean:.2f} metal (grips/cloth/skin should be ~0); renders washed-out white")
            except Exception as exc:  # pragma: no cover - corrupt image
                issues.append(f"texture unreadable: {exc}")
        elif mf > 0.45 and arch in WEAPONS | CHARACTERS and len(g.get("materials", [])) == 1:
            issues.append(f"metallic: single material at metallicFactor {mf:.2f} across the whole asset")
    notes = []
    if arch in CHARACTERS and not g.get("skins"):
        # A freshly generated mesh is rigged afterwards (Auto-Rig / animate), so before that step a
        # missing armature is a to-do, not a defect: it must not block the build from win memory.
        (issues if require_rig else notes).append("rig: character has no skin/armature" + ("" if require_rig else " yet (run Auto-Rig)"))
    if tris > 60000:
        issues.append(f"budget: {tris} triangles (PS3-era budget ~20-40k)")

    score = max(0, 100 - 25 * len(issues))
    return {"ok": not issues, "score": score, "issues": issues, "notes": notes, "metrics": metrics}


def qa_asset_dir(asset_dir: Path, manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    asset_dir = Path(asset_dir)
    if manifest is None:
        rp = asset_dir / "recipe.json"
        manifest = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    files = manifest.get("files") or {}
    glb = files.get("animated_glb") or files.get("glb")
    spec = manifest.get("spec") or {}
    if not glb or not (asset_dir / glb).exists():
        return {"ok": True, "score": 100, "issues": [], "metrics": {}, "skipped": "no glb"}
    return qa_glb(asset_dir / glb, spec.get("archetype", ""), spec.get("prompt", ""),
                  require_rig=bool(files.get("animated_glb")))
