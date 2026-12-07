"""Small GLB rewriting tools (pure Python): downscale embedded textures for a quality tier."""
from __future__ import annotations

import io
import json
import struct
from pathlib import Path
from typing import Dict

from PIL import Image


def _pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
    return b + fill * ((4 - len(b) % 4) % 4)


def downscale_glb_textures(path: Path, max_px: int) -> Dict[str, int]:
    """Resize every embedded image larger than max_px (keeps aspect, PNG stays PNG, JPEG stays JPEG)
    and rewrite the binary chunk. Returns {'images': n, 'resized': k, 'bytes_before': a, 'bytes_after': b}."""
    path = Path(path)
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise ValueError("not a GLB")
    jlen = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + jlen])
    bin_off = 20 + jlen
    if len(data) < bin_off + 8:
        return {"images": 0, "resized": 0, "bytes_before": len(data), "bytes_after": len(data)}
    blen = struct.unpack("<I", data[bin_off:bin_off + 4])[0]
    binchunk = data[bin_off + 8: bin_off + 8 + blen]
    views = gltf.get("bufferViews", [])
    img_views = {}
    resized = 0
    for im in gltf.get("images", []):
        vi = im.get("bufferView")
        if vi is None:
            continue
        v = views[vi]
        raw = binchunk[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]
        try:
            pil = Image.open(io.BytesIO(raw))
            pil.load()
        except Exception:
            continue
        if max(pil.size) > max_px:
            f = max_px / float(max(pil.size))
            pil = pil.resize((max(1, int(pil.width * f)), max(1, int(pil.height * f))), Image.LANCZOS)
            out = io.BytesIO()
            if (im.get("mimeType") or "").endswith("jpeg"):
                pil.convert("RGB").save(out, "JPEG", quality=90)
            else:
                pil.save(out, "PNG", optimize=True)
            img_views[vi] = out.getvalue()
            resized += 1
    if not resized:
        return {"images": len(gltf.get("images", [])), "resized": 0, "bytes_before": len(data), "bytes_after": len(data)}
    # Rebuild the binary chunk view by view, keeping 4-byte alignment
    new_bin = bytearray()
    for i, v in enumerate(views):
        if v.get("buffer", 0) != 0:
            continue
        chunk = img_views.get(i)
        if chunk is None:
            chunk = binchunk[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]
        while len(new_bin) % 4:
            new_bin.append(0)
        v["byteOffset"] = len(new_bin)
        v["byteLength"] = len(chunk)
        new_bin.extend(chunk)
    new_bin = _pad4(bytes(new_bin))
    gltf["buffers"][0]["byteLength"] = len(new_bin)
    js = _pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total = 12 + 8 + len(js) + 8 + len(new_bin)
    out = (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js
           + struct.pack("<I4s", len(new_bin), b"BIN\x00") + new_bin)
    path.write_bytes(out)
    return {"images": len(gltf.get("images", [])), "resized": resized, "bytes_before": len(data), "bytes_after": len(out)}
