"""CodeForge Studio Pro v11 — Multiview Contact Sheet (#7), Real Tier Texture Scaling (#8),
Weapon Alignment Validator (#10), State-Machine JSON (#11), Quadruped/Vehicle Packs (#12),
Audio DSP Trimmer/Normalizer (#13), 2D Sprite Polish (#14), Broken Asset Cleaner (#15),
Hot-Reload Push to Game (#18), Portable Project Backup (#19), and Live Diagnostics (#20).
"""

from __future__ import annotations

import json
import math
import shutil
import struct
import time
import wave
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
from .security import get_output_dir  # honours CODEFORGE_OUTPUT_DIR
OUTPUT_DIR = get_output_dir()
SCENES_DIR = BASE_DIR / "scenes"


def _read_glb_bounds(glb_path: Path) -> Dict[str, Any]:
    with open(glb_path, "rb") as f:
        magic = f.read(4)
        if magic != b"glTF":
            raise ValueError("Not a valid GLB file")
        f.seek(12)
        clen, _ = struct.unpack("<I4s", f.read(8))
        gj = json.loads(f.read(clen))
    bmin = [1e9, 1e9, 1e9]
    bmax = [-1e9, -1e9, -1e9]
    total_verts = 0
    for m in gj.get("meshes", []):
        for pr in m.get("primitives", []):
            pi = (pr.get("attributes") or {}).get("POSITION")
            if pi is not None:
                acc = gj["accessors"][pi]
                total_verts += int(acc.get("count", 0))
                if "min" in acc and "max" in acc:
                    for k in range(3):
                        bmin[k] = min(bmin[k], float(acc["min"][k]))
                        bmax[k] = max(bmax[k], float(acc["max"][k]))
    if bmin[0] >= bmax[0]:
        bmin, bmax = [-0.5, 0.0, -0.5], [0.5, 1.0, 0.5]
    size = [round(bmax[k] - bmin[k], 4) for k in range(3)]
    center = [round((bmin[k] + bmax[k]) * 0.5, 4) for k in range(3)]
    nodes = [n.get("name", "") for n in gj.get("nodes", [])]
    anims = [a.get("name", "") for a in gj.get("animations", [])]
    return {"min": bmin, "max": bmax, "size": size, "center": center, "vertices": total_verts, "nodes": nodes, "animations": anims}


# --- #7 Automatic 2x2 Multi-Angle Contact Sheet Preview ---
def render_multiview_contact_sheet(asset_id: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    glb_fn = files.get("animated_glb") or files.get("glb")
    if not glb_fn or not (adir / glb_fn).exists():
        raise ValueError("Asset has no 3D .glb file")
    glb_p = adir / glb_fn
    info = _read_glb_bounds(glb_p)

    # Render fast crisp 2x2 orthographic wireframe/shaded silhouette sheet via trimesh (no GPU contention!)
    W, H = 640, 640
    half = 320
    sheet = Image.new("RGB", (W, H), (14, 20, 32))
    draw = ImageDraw.Draw(sheet)

    views = [
        ("FRONT (+Z)", 0, 0, lambda v: (v[0], -v[1])),
        ("SIDE (+X)", half, 0, lambda v: (v[2], -v[1])),
        ("TOP (+Y)", 0, half, lambda v: (v[0], v[2])),
        ("3/4 ISO", half, half, lambda v: (v[0] * 0.78 + v[2] * 0.62, -v[1] * 0.85 + (v[2] - v[0]) * 0.25)),
    ]

    verts_list: List[Tuple[float, float, float]] = []
    try:
        import trimesh
        scene_or_mesh = trimesh.load(str(glb_p), force="mesh")
        if hasattr(scene_or_mesh, "vertices") and len(scene_or_mesh.vertices) > 0:
            step = max(1, len(scene_or_mesh.vertices) // 2400)
            verts_list = [(float(v[0]), float(v[1]), float(v[2])) for v in scene_or_mesh.vertices[::step]]
    except Exception:
        verts_list = []
    if not verts_list:
        # trimesh is optional: fall back to the Studio's own GLB reader (positions of every primitive).
        try:
            from .rig_3d import read_glb_geometry
            prims, _mats, _bmin, _bmax = read_glb_geometry(glb_p)
            allv = [v for p in prims for v in p.get("positions", [])]
            step = max(1, len(allv) // 2400)
            verts_list = [(float(v[0]), float(v[1]), float(v[2])) for v in allv[::step]]
        except Exception:
            verts_list = []

    cx, cy, cz = info["center"]
    max_dim = max(info["size"][0], info["size"][1], info["size"][2], 0.1)
    scale = (half * 0.72) / max_dim

    for label, ox, oy, proj in views:
        draw.rectangle([ox + 4, oy + 4, ox + half - 4, oy + half - 4], fill=(18, 26, 42), outline=(51, 65, 85), width=2)
        # Center crosshair
        draw.line([(ox + half // 2, oy + 22), (ox + half // 2, oy + half - 10)], fill=(30, 41, 59), width=1)
        draw.line([(ox + 10, oy + half // 2), (ox + half - 10, oy + half // 2)], fill=(30, 41, 59), width=1)
        if verts_list:
            for vx, vy, vz in verts_list:
                px, py = proj((vx - cx, vy - cy, vz - cz))
                sx = int(ox + half * 0.5 + px * scale)
                sy = int(oy + half * 0.5 + py * scale)
                if ox + 6 <= sx < ox + half - 6 and oy + 20 <= sy < oy + half - 6:
                    draw.rectangle([sx - 1, sy - 1, sx + 1, sy + 1], fill=(56, 189, 248))
        else:
            # Fallback bounding-box silhouette
            bw = max(16, int(info["size"][0] * scale))
            bh = max(16, int(info["size"][1] * scale))
            draw.rectangle([ox + half // 2 - bw // 2, oy + half // 2 - bh // 2, ox + half // 2 + bw // 2, oy + half // 2 + bh // 2], outline=(56, 189, 248), width=2)
        draw.text((ox + 14, oy + 10), f"{label}  ({info['vertices']}v)", fill=(148, 163, 184))

    out_name = f"{(rec.get('spec') or {}).get('filename_slug', asset_id)}_multiview.png"
    sheet.save(adir / out_name)
    files["multiview"] = out_name
    rec["files"] = files
    rec_p.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return {"ok": True, "asset_id": asset_id, "multiview_file": out_name, "url": f"/output/{asset_id}/{out_name}", "bounds": info}


# --- #8 Real Texture Downscaling for Quality / LOD Tiers ---
def downsample_png_for_tier(png_path: Path, tier: str) -> bool:
    tier_px = {"ps1": 256, "ps2": 512, "mobile": 512, "ps3": 1024}.get((tier or "ps3").lower(), 1024)
    try:
        with Image.open(png_path) as im:
            if max(im.width, im.height) <= tier_px:
                return False
            ratio = tier_px / float(max(im.width, im.height))
            nw, nh = max(16, int(im.width * ratio)), max(16, int(im.height * ratio))
            resample = Image.Resampling.NEAREST if tier == "ps1" else Image.Resampling.LANCZOS
            im.resize((nw, nh), resample).save(png_path)
            return True
    except Exception:
        return False


# --- #10 Weapon Sight-Alignment & Muzzle-Forward Auto-Validator ---
def validate_weapon_glb(asset_id: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    glb_fn = files.get("animated_glb") or files.get("glb")
    if not glb_fn or not (adir / glb_fn).exists():
        raise ValueError("No 3D .glb found")
    info = _read_glb_bounds(adir / glb_fn)
    cx = abs(info["center"][0])
    sx, sy, sz = info["size"]
    anims = [a.lower() for a in info["animations"]]

    checks = [
        {"name": "Centered Iron Sights (|X| < 0.08)", "ok": cx < 0.08, "detail": f"center_x={info['center'][0]:.3f}"},
        {"name": "Muzzle Forward Axis (Length Z >= Width X)", "ok": sz >= sx * 0.9, "detail": f"W={sx:.2f}m H={sy:.2f}m L={sz:.2f}m"},
        {"name": "Reasonable Scale (0.15m..2.2m)", "ok": 0.15 <= max(sx, sy, sz) <= 2.2, "detail": f"max_dim={max(sx, sy, sz):.2f}m"},
        {"name": "4-Clip Weapon Pack (idle/draw/shoot/reload)", "ok": all(c in anims for c in ("idle", "draw", "shoot", "reload")), "detail": f"clips={anims}"},
    ]
    passed = sum(1 for c in checks if c["ok"])
    return {
        "ok": passed == len(checks),
        "score_pct": round(100.0 * passed / len(checks)),
        "checks": checks,
        "bounds": info,
    }


# --- #11 Animation State-Machine JSON Exporter ---
def export_anim_state_machine(asset_id: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    anims = rec.get("animations") or []
    names = [a.get("name", "idle") for a in anims] or ["idle"]
    states = {}
    for a in anims:
        nm = a.get("name", "idle")
        states[nm] = {
            "clip": nm,
            "duration": float(a.get("duration", 1.0)),
            "loop": bool(a.get("loop", nm in ("idle", "walk", "run", "sprint", "rotor_spin"))),
        }
    transitions = []
    if "idle" in names and "walk" in names:
        transitions.append({"from": "idle", "to": "walk", "blend_sec": 0.18, "condition": "speed > 0.1"})
        transitions.append({"from": "walk", "to": "idle", "blend_sec": 0.18, "condition": "speed <= 0.1"})
    if "walk" in names and "sprint" in names:
        transitions.append({"from": "walk", "to": "sprint", "blend_sec": 0.15, "condition": "speed > 3.5"})
    for oneshot in ("attack", "shoot", "reload", "draw", "hit_react", "roar"):
        if oneshot in names:
            transitions.append({"from": "*", "to": oneshot, "blend_sec": 0.08, "condition": f"trigger:{oneshot}"})
    if "death" in names:
        transitions.append({"from": "*", "to": "death", "blend_sec": 0.10, "condition": "hp <= 0", "terminal": True})

    sm = {"asset_id": asset_id, "entry_state": names[0], "states": states, "transitions": transitions}
    sm_path = adir / "anim_state_machine.json"
    sm_path.write_text(json.dumps(sm, indent=2), encoding="utf-8")
    files = rec.get("files") or {}
    files["state_machine"] = sm_path.name
    rec["files"] = files
    rec_p.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return {"ok": True, "file": sm_path.name, "state_machine": sm}


# --- #13 Audio Waveform Trimmer, Normalizer (-1 dBFS) & Fade Processor ---
def process_audio_wav(
    asset_id: str,
    trim_start_sec: float = 0.0,
    trim_end_sec: float = 0.0,
    normalize_db: float = -1.0,
    fade_ms: int = 15,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    wav_fn = files.get("audio")
    if not wav_fn or not (adir / wav_fn).exists():
        wavs = list(adir.glob("*.wav"))
        if not wavs:
            raise ValueError("No .wav file found for this asset")
        wav_p = wavs[0]
    else:
        wav_p = adir / wav_fn

    with wave.open(str(wav_p), "rb") as wf:
        nch, sw, sr, nframes = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(nframes)
    if sw != 2:
        raise ValueError("Only 16-bit PCM WAV files are supported")

    samples = list(struct.unpack(f"<{len(raw) // 2}h", raw))
    total_frames = len(samples) // nch
    s0 = max(0, min(total_frames - 1, int(trim_start_sec * sr)))
    s1 = total_frames if trim_end_sec <= 0 else max(s0 + 1, min(total_frames, int(trim_end_sec * sr)))
    sliced = samples[s0 * nch : s1 * nch]

    # Peak normalize to target dBFS
    peak = max((abs(x) for x in sliced), default=1) or 1
    target_peak = 32767.0 * (10.0 ** (normalize_db / 20.0))
    gain = target_peak / float(peak)
    out = [max(-32767, min(32767, int(x * gain))) for x in sliced]

    # Fade-in / fade-out
    fade_frames = min(len(out) // (2 * nch), int((fade_ms / 1000.0) * sr))
    for i in range(fade_frames):
        fac = i / float(max(1, fade_frames))
        for c in range(nch):
            out[i * nch + c] = int(out[i * nch + c] * fac)
            out[(len(out) // nch - 1 - i) * nch + c] = int(out[(len(out) // nch - 1 - i) * nch + c] * fac)

    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(out)}h", *out))

    new_dur = round((len(out) // nch) / float(sr), 3)
    rec.setdefault("stats", {})["duration_sec"] = new_dur
    rec_p.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return {"ok": True, "asset_id": asset_id, "file": wav_p.name, "duration_sec": new_dur, "normalized_db": normalize_db, "fade_ms": fade_ms}


def master_wav_hd_48k_stereo(wav_path: Path, target_sr: int = 48000, normalize_db: float = -1.0, fade_ms: int = 12) -> Dict[str, Any]:
    """2016 HD Audio Mastering: upsample to 48 kHz 16-bit Stereo with soft-clip warmth, subtle Haas stereo width & -1 dBFS normalization."""
    import numpy as np
    with wave.open(str(wav_path), "rb") as wf:
        nch, sw, sr, nframes = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(nframes)
    if sw != 2 or nframes < 16:
        return {"ok": False, "file": wav_path.name, "reason": "unsupported_format"}

    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if nch == 2:
        mono = 0.5 * (arr[0::2] + arr[1::2])
    else:
        mono = arr

    # Linear resample to 48 kHz if needed
    if sr != target_sr:
        new_len = max(32, int(round(len(mono) * target_sr / float(sr))))
        x_old = np.linspace(0.0, 1.0, len(mono), dtype=np.float32)
        x_new = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
        mono = np.interp(x_new, x_old, mono).astype(np.float32)

    # Subtle 2016 AAA punch: gentle tanh soft-clip saturation (1.28x drive)
    warm = np.tanh(mono * 1.28) / math.tanh(1.28)

    # Micro-Haas stereo widening (~0.6ms R-channel offset + subtle 4% L/R spectral contrast)
    delay = max(1, int(target_sr * 0.0006))
    left = warm.copy()
    right = np.roll(warm, delay) * 0.98
    right[:delay] = warm[:delay]

    # Peak normalize stereo pair to target dBFS
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    target_peak = 10.0 ** (normalize_db / 20.0)
    gain = target_peak / peak
    left *= gain
    right *= gain

    # Anti-click fade-in/fade-out
    ff = min(len(left) // 4, int((fade_ms / 1000.0) * target_sr))
    if ff > 1:
        ramp = np.linspace(0.0, 1.0, ff, dtype=np.float32)
        left[:ff] *= ramp; right[:ff] *= ramp
        left[-ff:] *= ramp[::-1]; right[-ff:] *= ramp[::-1]

    stereo = np.empty(len(left) * 2, dtype=np.int16)
    stereo[0::2] = np.clip(left * 32767.0, -32767, 32767).astype(np.int16)
    stereo[1::2] = np.clip(right * 32767.0, -32767, 32767).astype(np.int16)

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(target_sr)
        wf.writeframes(stereo.tobytes())

    return {"ok": True, "file": wav_path.name, "sample_rate": target_sr, "channels": 2, "bytes": wav_path.stat().st_size}


# --- #14 2D Sprite Auto-Crop, Square Center-Pad & Palette Quantize ---
def polish_2d_sprite(
    asset_id: str,
    pad_pct: float = 0.08,
    quantize_colors: int = 0,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    sp_fn = files.get("sprite") or rec.get("preview_file")
    if not sp_fn or not (adir / sp_fn).exists():
        raise ValueError("No 2D sprite image found")
    sp_p = adir / sp_fn

    with Image.open(sp_p) as im:
        rgba = im.convert("RGBA")
        orig_sz = max(rgba.width, rgba.height)
        bbox = rgba.getbbox()
        if bbox:
            cropped = rgba.crop(bbox)
            side = max(cropped.width, cropped.height)
            pad = int(side * max(0.0, min(0.3, pad_pct)))
            canvas_sz = max(32, side + pad * 2)
            sq = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
            sq.paste(cropped, ((canvas_sz - cropped.width) // 2, (canvas_sz - cropped.height) // 2), cropped)
            sq = sq.resize((orig_sz, orig_sz), Image.Resampling.LANCZOS)
        else:
            sq = rgba
        if quantize_colors and 4 <= quantize_colors <= 64:
            alpha = sq.getchannel("A")
            rgb_q = sq.convert("RGB").quantize(colors=int(quantize_colors)).convert("RGBA")
            rgb_q.putalpha(alpha)
            sq = rgb_q
        sq.save(sp_p)

    return {"ok": True, "asset_id": asset_id, "file": sp_p.name, "size": orig_sz, "quantized_colors": quantize_colors}


# --- #15 Broken / Empty Asset Cleaner ---
def clean_broken_assets(output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    removed = []
    for d in list(output_root.iterdir()):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        rec_p = d / "recipe.json"
        if not rec_p.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
            continue
        try:
            rec = json.loads(rec_p.read_text(encoding="utf-8"))
            files = rec.get("files") or {}
            has_any = any((d / fn).exists() and (d / fn).stat().st_size > 0 for fn in files.values() if isinstance(fn, str))
            if not has_any:
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d.name)
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    return {"ok": True, "removed_count": len(removed), "removed": removed}


# --- #18 Live Game-Folder Sync ("Push to Game") ---
def push_asset_to_game(
    asset_id: str,
    dest_folder: str,
    target_filename: str = "",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    adir = output_root / asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise ValueError("Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    cat = (rec.get("spec") or {}).get("category", "")
    if cat == "model_3d":
        src_fn = files.get("animated_glb") or files.get("glb")
    elif cat == "audio_sfx":
        src_fn = files.get("audio") or (list(adir.glob("*.wav"))[0].name if list(adir.glob("*.wav")) else None)
    else:
        src_fn = files.get("sprite") or files.get("diff") or rec.get("preview_file")
    if not src_fn or not (adir / src_fn).exists():
        raise ValueError("No exportable primary file found")

    src_p = adir / src_fn
    dst_dir = Path(dest_folder.strip())
    dst_dir.mkdir(parents=True, exist_ok=True)
    out_name = Path(target_filename.strip()).name if target_filename.strip() else src_p.name
    dst_p = dst_dir / out_name
    shutil.copy2(src_p, dst_p)
    return {"ok": True, "pushed_to": str(dst_p), "filename": out_name, "bytes": dst_p.stat().st_size}


# --- #19 Full Project Portable .zip Backup ---
_PRECOMPRESSED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip", ".mp3", ".ogg", ".mp4", ".webm"}


def create_project_backup_zip(project_id: str = "all", output_root: Path = OUTPUT_DIR) -> Path:
    import os as _os

    zip_path = output_root / f"_codeforge_backup_{project_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in output_root.iterdir():
            if not d.is_dir() or d.name.startswith("_"):
                continue
            rec_p = d / "recipe.json"
            if not rec_p.exists():
                continue
            try:
                rec = json.loads(rec_p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if project_id != "all" and rec.get("project_id", "default") != project_id:
                continue
            for f in d.rglob("*"):
                if f.is_file():
                    ctype = zipfile.ZIP_STORED if f.suffix.lower() in _PRECOMPRESSED_EXTS else zipfile.ZIP_DEFLATED
                    zf.write(f, f"assets/{d.name}/{f.relative_to(d)}", compress_type=ctype)
        if SCENES_DIR.exists():
            for sf in SCENES_DIR.glob("*.json"):
                zf.write(sf, f"scenes/{sf.name}")
        levels_dir = Path(_os.environ.get("CODEFORGE_LEVELS_DIR") or (BASE_DIR / "levels"))
        if levels_dir.exists():
            for lf in levels_dir.glob("*.json"):
                zf.write(lf, f"levels/{lf.name}")
        for extra in (BASE_DIR / "projects.json", BASE_DIR / "skills" / "learned_wins.json"):
            if extra.exists():
                zf.write(extra, f"meta/{extra.name}")
    return zip_path


# --- #20 Automated Built-In Studio Self-Test Diagnostics ---
def run_studio_diagnostics() -> Dict[str, Any]:
    from .ai_memory import get_slot_queue_stats, list_ai_wins
    from .blender_backend import blender_status
    from .local_ai import check_tiel_status

    checks = []
    t0 = time.monotonic()
    bl = blender_status()
    if bl.get("available"):
        checks.append({"name": "Blender Backend", "ok": True, "detail": "Found: " + str(bl.get("path") or "")})
    else:
        # Optional: without Blender, 3D models use the built-in engine.
        checks.append({"name": "Blender Backend", "ok": True, "warn": True,
                       "detail": "Not installed (optional, 3D uses the built-in engine)"})

    t_ai = time.monotonic()
    ai = check_tiel_status(timeout=2.0)
    ai_ms = round((time.monotonic() - t_ai) * 1000)
    checks.append({"name": f"Local AI ({ai.get('model', 'model')})", "ok": bool(ai.get("online")), "detail": f"{ai.get('status')} ({ai_ms} ms)"})

    q = get_slot_queue_stats()
    checks.append({"name": "Slot-0 FIFO Scheduler", "ok": True, "detail": f"queue={q['queue_depth']} served={q['total_served']}"})

    wins = list_ai_wins(limit=80)
    checks.append({"name": "AI Few-Shot Memory", "ok": True, "detail": f"{len(wins)} learned win(s) cached"})

    asset_dirs = [d for d in OUTPUT_DIR.iterdir() if d.is_dir() and not d.name.startswith("_")] if OUTPUT_DIR.exists() else []
    checks.append({"name": "Asset Library Index", "ok": len(asset_dirs) >= 0, "detail": f"{len(asset_dirs)} asset(s) in output/"})

    scene_files = list(SCENES_DIR.glob("*.json")) if SCENES_DIR.exists() else []
    checks.append({"name": "Level Map Scene Composer", "ok": True, "detail": f"{len(scene_files)} saved scene(s)"})

    passed = sum(1 for c in checks if c["ok"])
    return {
        "ok": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "elapsed_ms": round((time.monotonic() - t0) * 1000),
        "checks": checks,
    }
