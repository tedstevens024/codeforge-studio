"""#6 Parametric Character Forge — Modular Humanoid & Quadruped Assembly wired into PS2/PS3 Blender Sockets."""

from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .blender_backend import blender_status
from .prompt_parser import parse_prompt
from .ps2_blender import generate_ps2_blender_asset
from .style_enforcer import apply_style_bible_to_spec


def _hex_to_lin(h: str, fallback=(0.45, 0.50, 0.42)) -> list[float]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return [round(int(s[0:2], 16) / 255.0, 3), round(int(s[2:4], 16) / 255.0, 3), round(int(s[4:6], 16) / 255.0, 3)]
        except ValueError:
            pass
    return list(fallback)


def build_character_forge_bpy(params: Dict[str, Any]) -> str:
    body_type = str(params.get("body_type", "zombie")).lower()
    armor_style = str(params.get("armor_style", "tactical")).lower()
    c_prim = _hex_to_lin(params.get("primary_hex", "#5d6e52"))
    c_sec = _hex_to_lin(params.get("secondary_hex", "#3a4048"))
    c_acc = _hex_to_lin(params.get("accent_hex", "#4ade80"))
    glow_eyes = bool(params.get("glowing_eyes", True))
    has_pack = bool(params.get("backpack", True))
    has_helmet = bool(params.get("helmet", False))

    if body_type == "quadruped":
        lines = [
            "obj, vspec = build_ps2_quadruped(kind='hound')",
            f"m_arm = make_handcrafted_material('ForgeArmor', {c_sec}, metallic=0.80, roughness=0.38, tex_kind='metal', edge_wear=0.75)",
            f"m_acc = make_handcrafted_material('ForgeAcc', {c_acc}, metallic=0.1, roughness=0.20, emissive_rgb={c_acc if glow_eyes else None})",
            "attach_to_socket('neck', 'cylinder', (0.14, 0.08), offset=(0, 0, 0), rot_deg=(80, 0, 0), mat=m_arm, bevel_w=0.006, name='SpikeCollar')",
            "attach_to_socket('back', 'box', (0.24, 0.42, 0.08), offset=(0, 0, 0.04), mat=m_arm, bevel_w=0.01, name='BackPlate')",
        ]
        return "\n".join(lines)

    is_z = body_type in ("zombie", "brute", "mutant")
    lines = [
        f"obj, vspec = build_ps2_humanoid(is_zombie={is_z})",
        f"m_p = make_handcrafted_material('ForgePrimary', {c_prim}, metallic=0.72, roughness=0.40, tex_kind='metal', edge_wear=0.72, grime=0.62)",
        f"m_s = make_handcrafted_material('ForgeSecondary', {c_sec}, metallic=0.65, roughness=0.46, tex_kind='leather', edge_wear=0.55)",
        f"m_g = make_handcrafted_material('ForgeGlow', {c_acc}, metallic=0.0, roughness=0.15, emissive_rgb={c_acc if glow_eyes else None}, allow_blood=False)",
    ]
    if armor_style != "none":
        lines.append(f"build_ps2_armor_set(style={armor_style!r}, mat_primary=m_p, mat_accent=m_s)")
    if has_pack:
        lines.append("attach_to_socket('back', 'box', (0.26, 0.14, 0.34), offset=(0, 0.09, 0.0), mat=m_s, bevel_w=0.01, name='ForgePack')")
    if has_helmet:
        lines.append("attach_to_socket('helmet', 'sphere', (0.145, 0.155, 0.135), offset=(0, 0, 0.02), mat=m_p, bevel_w=0, name='ForgeHelmet')")
    if glow_eyes:
        lines.append("attach_to_socket('chest', 'sphere', (0.042,), offset=(0, -0.10, 0.02), mat=m_g, bevel_w=0, name='ForgeCore')")
    return "\n".join(lines)


def _deterministic_forge_seed(params: Dict[str, Any]) -> int:
    """Stable seed derived from the forge parameters so unseeded forges are reproducible."""
    payload = {k: v for k, v in params.items() if k not in ("seed", "randomize", "name")}
    blob = json.dumps(payload, sort_keys=True, default=str) + "|character_forge"
    digest = hashlib.sha256(blob.encode("utf-8")).digest()
    return (int.from_bytes(digest[:4], "big") % 999999) + 1


def forge_character(
    params: Dict[str, Any],
    output_root: Path,
    project_id: str = "default",
    style_bible: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a complete rigged 3D character from parametric Character Forge controls."""
    from .pipeline import _save_manifest, generate_from_prompt

    raw_seed = params.get("seed")
    if raw_seed is None or raw_seed == "" or isinstance(raw_seed, bool):
        raw_seed = random.randint(1, 999999) if params.get("randomize") else _deterministic_forge_seed(params)
    seed = int(raw_seed)
    params = dict(params)
    params["seed"] = seed
    rng = random.Random(seed)
    if params.get("randomize"):
        params = dict(params)
        params["body_type"] = rng.choice(["zombie", "soldier", "brute", "quadruped"])
        params["armor_style"] = rng.choice(["tactical", "spiked", "knight", "riot", "hazmat", "none"])
        params["backpack"] = rng.choice([True, False])
        params["helmet"] = rng.choice([True, False])
        params["glowing_eyes"] = rng.choice([True, False])
        params["primary_hex"] = f"#{rng.randint(50,180):02x}{rng.randint(50,180):02x}{rng.randint(50,180):02x}"
        params["secondary_hex"] = f"#{rng.randint(35,120):02x}{rng.randint(35,120):02x}{rng.randint(35,120):02x}"

    body_type = str(params.get("body_type", "zombie")).lower()
    armor_style = str(params.get("armor_style", "tactical")).lower()
    name = str(params.get("name") or f"forged_{body_type}_{armor_style}").strip()
    prompt = f"{name} {body_type} {armor_style} character"

    if not blender_status().get("available") or params.get("dimension") == "2d":
        return generate_from_prompt(
            prompt=prompt,
            mode="layered_2d" if params.get("dimension") == "2d" else "model_3d",
            seed=seed,
            engine="procedural",
            project_id=project_id,
            output_root=output_root,
        )

    t0 = time.perf_counter()
    spec = parse_prompt(prompt, mode_override="model_3d", resolution_override=int(params.get("resolution") or 512), seed_override=seed)
    spec.archetype = "quadruped" if body_type == "quadruped" else ("zombie" if body_type in ("zombie", "brute") else "soldier")
    apply_style_bible_to_spec(spec, style_bible)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    asset_id = f"{stamp}_{spec.filename_slug}_{seed % 10000:04d}"
    asset_dir = output_root / asset_id
    asset_dir.mkdir(parents=True, exist_ok=True)

    bpy_code = build_character_forge_bpy(params)
    res = generate_ps2_blender_asset(
        spec=spec,
        out_dir=asset_dir,
        tex_size=max(512, min(1024, spec.resolution or 512)),
        ps2_retro=True,
        add_rig_anim=(body_type != "quadruped"),
        custom_bpy=bpy_code,
    )
    manifest: Dict[str, Any] = {
        "id": asset_id,
        "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "engine": "character-forge-ps2-blender",
        "spec": spec.to_dict(),
        "forge_params": params,
        "files": res["files"],
        "preview_file": res["preview_name"],
        "stats": res["stats"],
        "generated_code": bpy_code,
        "rig": None,
        "animations": [],
        "tags": ["model_3d", "character_forge", body_type, armor_style],
        "favorite": False,
    }
    _save_manifest(asset_dir, manifest)
    return manifest
