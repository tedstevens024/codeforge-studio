"""Inspect and fix the materials of an existing .glb without touching its mesh, skeleton or animations.

Play-testing DEADLINE showed guns whose albedo was 80% pure black (sRGB luminance < 20), so they were unreadable at
night, and a flamethrower whose glow was too strong. Regenerating such a model loses its rig and clips, so this module
rewrites only the material values and the texture images inside the GLB's binary chunk.

    inspect_glb(path) -> {"materials": [{name, albedo_median, albedo_dark_fraction, metallic, roughness, emissive...}], "advice": [...]}
    adjust_glb(path, albedo_floor=40, albedo_gain=1.0, metallic=None, roughness=None, emissive_strength=None)

Values follow physically based rendering: the darkest real materials (black paint, rubber, charcoal) have an sRGB
albedo of about 30-50, never 0-20. A backup of the original file is kept in a .material_backup folder next to it.
"""
from __future__ import annotations

import io
import json
import shutil
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

# sRGB luminance below this counts as "black" in the stats.
DARK = 20
# Recommended darkest albedo (sRGB 0-255) for game assets.
PBR_FLOOR = 40


def _read(path: Path) -> Tuple[Dict[str, Any], bytes]:
    b = path.read_bytes()
    if b[:4] != b"glTF":
        raise ValueError(f"{path.name} is not a binary glTF (.glb)")
    jlen = struct.unpack("<I", b[12:16])[0]
    gltf = json.loads(b[20:20 + jlen].decode("utf-8"))
    rest = b[20 + jlen:]
    bin_chunk = b""
    if len(rest) >= 8:
        blen, btype = struct.unpack("<II", rest[:8])
        if btype == 0x004E4942:
            bin_chunk = rest[8:8 + blen]
    return gltf, bin_chunk


def _write(path: Path, gltf: Dict[str, Any], bin_chunk: bytes) -> None:
    j = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    j += b" " * ((4 - len(j) % 4) % 4)
    binp = bin_chunk + b"\0" * ((4 - len(bin_chunk) % 4) % 4)
    total = 12 + 8 + len(j) + (8 + len(binp) if binp else 0)
    out = io.BytesIO()
    out.write(struct.pack("<4sII", b"glTF", 2, total))
    out.write(struct.pack("<II", len(j), 0x4E4F534A))
    out.write(j)
    if binp:
        out.write(struct.pack("<II", len(binp), 0x004E4942))
        out.write(binp)
    tmp = path.with_suffix(".tmp.glb")
    tmp.write_bytes(out.getvalue())
    tmp.replace(path)


def _image_bytes(gltf: Dict[str, Any], bin_chunk: bytes, image_index: int) -> Optional[bytes]:
    img = gltf.get("images", [])[image_index]
    if "bufferView" not in img:
        return None
    bv = gltf["bufferViews"][img["bufferView"]]
    off = bv.get("byteOffset", 0)
    return bin_chunk[off:off + bv["byteLength"]]


def _tex_image(gltf: Dict[str, Any], tex_info: Optional[Dict[str, Any]]) -> Optional[int]:
    if not tex_info:
        return None
    tex = gltf.get("textures", [])[tex_info["index"]]
    return tex.get("source")


def _open(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def _rebuild_bin(gltf: Dict[str, Any], bin_chunk: bytes, replace: Dict[int, bytes]) -> bytes:
    """New BIN chunk with some bufferViews replaced; every view keeps its order and gets a fresh 4-aligned offset."""
    views = gltf.get("bufferViews", [])
    order = sorted(range(len(views)), key=lambda i: views[i].get("byteOffset", 0))
    out = bytearray()
    for i in order:
        v = views[i]
        if v.get("buffer", 0) != 0:
            continue
        data = replace.get(i)
        if data is None:
            off = v.get("byteOffset", 0)
            data = bin_chunk[off:off + v["byteLength"]]
        out += b"\0" * ((4 - len(out) % 4) % 4)
        v["byteOffset"] = len(out)
        v["byteLength"] = len(data)
        out += data
    if gltf.get("buffers"):
        gltf["buffers"][0]["byteLength"] = len(out)
    return bytes(out)


def inspect_glb(path: Path) -> Dict[str, Any]:
    path = Path(path)
    gltf, bin_chunk = _read(path)
    mats: List[Dict[str, Any]] = []
    advice: List[str] = []
    for mi, m in enumerate(gltf.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        info: Dict[str, Any] = {"index": mi, "name": m.get("name", f"material_{mi}")}
        factor = pbr.get("baseColorFactor", [1, 1, 1, 1])
        src = _tex_image(gltf, pbr.get("baseColorTexture"))
        if src is not None and _image_bytes(gltf, bin_chunk, src):
            a = np.asarray(_open(_image_bytes(gltf, bin_chunk, src)).convert("RGB")).astype(np.float32)
            a = a * np.array(factor[:3], dtype=np.float32)
            lum = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
            # Ignore the empty atlas background (exact black) when it is a big flat area.
            used = lum[lum > 0.5] if np.mean(lum > 0.5) > 0.2 else lum
            info["albedo_median"] = round(float(np.median(used)), 1)
            info["albedo_dark_fraction"] = round(float(np.mean(used < DARK)), 2)
        else:
            c = [round(x * 255) for x in factor[:3]]
            info["albedo_median"] = round(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2], 1)
            info["albedo_dark_fraction"] = 1.0 if info["albedo_median"] < DARK else 0.0
        mr = _tex_image(gltf, pbr.get("metallicRoughnessTexture"))
        mf, rf = pbr.get("metallicFactor", 1.0), pbr.get("roughnessFactor", 1.0)
        if mr is not None and _image_bytes(gltf, bin_chunk, mr):
            t = np.asarray(_open(_image_bytes(gltf, bin_chunk, mr)).convert("RGB")).astype(np.float32) / 255.0
            info["metallic"] = round(float(np.mean(t[..., 2]) * mf), 2)
            info["roughness"] = round(float(np.mean(t[..., 1]) * rf), 2)
        else:
            info["metallic"], info["roughness"] = round(mf, 2), round(rf, 2)
        ef = m.get("emissiveFactor", [0, 0, 0])
        es = m.get("extensions", {}).get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0)
        info["has_emissive_texture"] = "emissiveTexture" in m
        tex_mean = [1.0, 1.0, 1.0]
        esrc = _tex_image(gltf, m.get("emissiveTexture"))
        if esrc is not None and _image_bytes(gltf, bin_chunk, esrc):
            # A glow texture scales the factor: a black texture means no glow whatever the strength says.
            et = np.asarray(_open(_image_bytes(gltf, bin_chunk, esrc)).convert("RGB")).astype(np.float32) / 255.0
            tex_mean = [float(np.percentile(et[..., c], 99)) for c in range(3)]
        info["emissive"] = [round(x * es * t, 2) for x, t in zip(ef, tex_mean)]
        mats.append(info)
        if info["albedo_dark_fraction"] > 0.4:
            advice.append(f"{info['name']}: {int(info['albedo_dark_fraction'] * 100)}% of the colour is near black (median {info['albedo_median']}). "
                          f"Real black paint/gunmetal is about 30-50: use albedo_floor={PBR_FLOOR} (and albedo_gain 1.2-1.6 if it is still dull).")
        if info["metallic"] > 0.85 and info["albedo_median"] < 60:
            advice.append(f"{info['name']}: fully metallic with a dark colour reflects almost nothing at night: metallic 0.4-0.6.")
        if max(info["emissive"]) > 1.5:
            advice.append(f"{info['name']}: glow strength {max(info['emissive'])} blows out with bloom up close (viewmodels): emissive_strength 0.5-1.0.")
    meshes = len(gltf.get("meshes", []))
    return {"ok": True, "file": path.name, "materials": mats, "meshes": meshes,
            "skins": len(gltf.get("skins", [])), "animations": [a.get("name", "") for a in gltf.get("animations", [])],
            "advice": advice or ["Materials look physically plausible."]}


def _backup_path(path: Path) -> Path:
    return path.parent / ".material_backup" / path.name


def adjust_glb(path: Path, albedo_floor: Optional[float] = None, albedo_gain: Optional[float] = None,
               metallic: Optional[float] = None, roughness: Optional[float] = None,
               emissive_strength: Optional[float] = None, material: Optional[str] = None,
               backup: bool = True) -> Dict[str, Any]:
    """Change material values in place. albedo_floor (0-120, sRGB) lifts the darkest colours to at least that value
    while keeping the hue; albedo_gain multiplies the colour; metallic/roughness 0-1 replace the factors (a texture
    keeps its pattern, scaled to the new average); emissive_strength replaces the glow strength (0 = no glow)."""
    path = Path(path)
    gltf, bin_chunk = _read(path)
    before = inspect_glb(path)
    if backup:
        orig = _backup_path(path)
        if not orig.exists():
            orig.parent.mkdir(exist_ok=True)
            shutil.copy2(path, orig)
    replace_views: Dict[int, bytes] = {}
    done_images: set = set()
    changed: List[str] = []
    for mi, m in enumerate(gltf.get("materials", [])):
        if material and material not in (m.get("name"), str(mi)):
            continue
        pbr = m.setdefault("pbrMetallicRoughness", {})
        if albedo_floor is not None or albedo_gain is not None:
            floor = float(np.clip(albedo_floor or 0.0, 0.0, 120.0))
            gain = float(np.clip(albedo_gain or 1.0, 0.3, 3.0))
            src = _tex_image(gltf, pbr.get("baseColorTexture"))
            if src is not None and src not in done_images and _image_bytes(gltf, bin_chunk, src):
                im = _open(_image_bytes(gltf, bin_chunk, src))
                mode = im.mode
                rgba = np.asarray(im.convert("RGBA")).astype(np.float32)
                rgb = np.clip(rgba[..., :3] * gain, 0, 255)
                rgb = floor + rgb * (255.0 - floor) / 255.0
                rgba[..., :3] = rgb
                out = Image.fromarray(np.clip(rgba, 0, 255).astype(np.uint8), "RGBA")
                if mode in ("RGB", "P", "L"):
                    out = out.convert("RGB")
                buf = io.BytesIO()
                out.save(buf, "PNG", optimize=True)
                img = gltf["images"][src]
                img["mimeType"] = "image/png"
                replace_views[img["bufferView"]] = buf.getvalue()
                done_images.add(src)
            elif src is None:
                f = pbr.get("baseColorFactor", [1, 1, 1, 1])
                pbr["baseColorFactor"] = [min(1.0, floor / 255 + c * gain * (1 - floor / 255)) for c in f[:3]] + [f[3] if len(f) > 3 else 1]
            changed.append(f"{m.get('name')}: albedo floor {floor:g}, gain {gain:g}")
        cur = next((x for x in before["materials"] if x["index"] == mi), {})
        if metallic is not None:
            avg = max(0.01, cur.get("metallic", 1.0) / max(pbr.get("metallicFactor", 1.0), 1e-3))
            pbr["metallicFactor"] = round(float(np.clip(metallic / avg if pbr.get("metallicRoughnessTexture") else metallic, 0, 1)), 3)
            changed.append(f"{m.get('name')}: metallic about {metallic:g}")
        if roughness is not None:
            avg = max(0.01, cur.get("roughness", 1.0) / max(pbr.get("roughnessFactor", 1.0), 1e-3))
            pbr["roughnessFactor"] = round(float(np.clip(roughness / avg if pbr.get("metallicRoughnessTexture") else roughness, 0, 1)), 3)
            changed.append(f"{m.get('name')}: roughness about {roughness:g}")
        if emissive_strength is not None:
            es = max(0.0, float(emissive_strength))
            if es == 0:
                m["emissiveFactor"] = [0, 0, 0]
                m.get("extensions", {}).pop("KHR_materials_emissive_strength", None)
            else:
                m.setdefault("extensions", {})["KHR_materials_emissive_strength"] = {"emissiveStrength": es}
                used = gltf.setdefault("extensionsUsed", [])
                if "KHR_materials_emissive_strength" not in used:
                    used.append("KHR_materials_emissive_strength")
            changed.append(f"{m.get('name')}: glow strength {es:g}")
    if not changed:
        return {"ok": False, "error": "Nothing to change: give albedo_floor, albedo_gain, metallic, roughness or emissive_strength"
                + (f" (no material named {material})" if material else "")}
    if replace_views:
        bin_chunk = _rebuild_bin(gltf, bin_chunk, replace_views)
    if not gltf.get("extensions", {}) and "extensions" in gltf:
        gltf.pop("extensions")
    _write(path, gltf, bin_chunk)
    after = inspect_glb(path)
    return {"ok": True, "file": path.name, "changed": changed, "before": before["materials"], "after": after["materials"],
            "skins": after["skins"], "animations": after["animations"]}


def restore_glb(path: Path) -> bool:
    path = Path(path)
    orig = _backup_path(path)
    if orig.exists():
        shutil.copy2(orig, path)
        return True
    return False
