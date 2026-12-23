"""Unified Commercial Studio Pipeline tying together all 25 CodeForge Studio features."""

from __future__ import annotations

import json
import re
import math
import shutil
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy.ndimage import gaussian_filter

from .anim_tools import (
    apply_easing,
    generate_synced_sfx_events,
    list_library_clips,
    render_2d_weight_heatmap,
    render_3d_to_2d_multidir_sheet,
    retarget_clip_to_skeleton,
    save_clip_to_library,
    solve_2bone_ik_2d,
    solve_2bone_ik_3d,
)
from .audio_sfx import execute_custom_audio_code, generate_sfx_wav
from .blender_backend import blender_status, generate_lods_and_collision, run_blender_script
from .ps2_blender import generate_ps2_blender_asset
from .extras_2d import (
    generate_autotile_set,
    generate_layered_character_2d,
    generate_sprite_normal_map,
    generate_vfx_flipbook,
    pack_pbr_channels,
)
from .mesh_builder import MeshBuilder
from .models_3d import generate_model_3d
from .physics import generate_physics_profile
from .projects import (
    BATCH_PACK_PRESETS,
    create_batch_zip,
    export_codeforge_recipe,
    export_with_engine_preset,
    list_asset_versions,
    load_projects,
    restore_asset_version,
    snapshot_asset_version,
)
from .prompt_parser import AssetSpec, parse_prompt
from .rig_2d import build_2d_skeleton_preset, render_2d_animation, synthesize_procedural_animation
from .rig_3d import build_3d_skeleton_preset, export_rigged_animated_glb
from .sprite_bake import bake_sprite_sheet
from .sandbox import execute_sandboxed
from .sprites_2d import _pixelate_with_outline, generate_sprite_2d
from .textures_2d import (
    _height_to_ao,
    _height_to_normal,
    generate_texture_pbr,
    tileable_fbm,
    tileable_voronoi,
)
from .local_ai import (
    TIEL_DEFAULT_URL,
    generate_animation_with_tiel,
    generate_asset_code_with_tiel,
    generate_audio_code_with_ai,
    refine_asset_code_with_ai,
    vision_critique_and_refine,
)

from .asset_library import upsert_asset_index
from .claymation import build_state_machine_json, fill_claymation_inbetweens, suggest_next_claymation_pose
from .recipe_dsl import manifest_recipe_version, migrate_recipe, normalize_manifest_versioning, validate_recipe
from .security import BASE_DIR, get_default_export_dir, get_output_dir, safe_asset_id, safe_resolve_under
from .style_enforcer import apply_style_bible_to_spec, score_image_against_style_bible
from .tileset_studio import generate_blob47_tileset_and_tmx

OUTPUT_DIR = get_output_dir()
DEFAULT_GAME_DIR = get_default_export_dir()


def _load_manifest(asset_id: str, output_root: Path = OUTPUT_DIR) -> Tuple[Path, Dict[str, Any]]:
    aid = safe_asset_id(asset_id)
    asset_dir = safe_resolve_under(output_root, aid)
    rec_path = asset_dir / "recipe.json"
    if not rec_path.exists():
        raise FileNotFoundError(f"Asset not found: {aid}")
    return asset_dir, json.loads(rec_path.read_text(encoding="utf-8"))


def _save_manifest(asset_dir: Path, manifest: Dict[str, Any]) -> None:
    # Every recipe.json carries seed / version / parent_recipe (legacy files without them read as v1).
    normalize_manifest_versioning(manifest)
    (asset_dir / "recipe.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    try:
        upsert_asset_index(manifest, output_root=asset_dir.parent)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Sandboxed Pure-Code Asset Execution (#19) + Bulletproof LLM Pillow Shim
# ---------------------------------------------------------------------------

class _SafeDraw:
    """Thin wrapper around PIL.ImageDraw.ImageDraw that auto-fixes common LLM Pillow quirks
    (swapped x0>x1 / y0>y1 coords, duplicate radius args in rounded_rectangle, float coords).
    """
    def __init__(self, draw_obj):
        self._d = draw_obj

    @staticmethod
    def _norm_box(xy):
        if isinstance(xy, (list, tuple)):
            if len(xy) == 4 and all(isinstance(v, (int, float)) for v in xy):
                x0, y0, x1, y1 = xy
                return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
            if len(xy) == 2 and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in xy):
                (x0, y0), (x1, y1) = xy
                return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        return xy

    def rounded_rectangle(self, xy, *args, **kwargs):
        xy = self._norm_box(xy)
        # Fix LLM calling rounded_rectangle(xy, radius, radius=...) or rounded_rectangle(xy, fill_color, radius=...)
        if args:
            if "radius" in kwargs:
                if isinstance(args[0], (tuple, list, str)) and "fill" not in kwargs:
                    kwargs["fill"] = args[0]
                args = args[1:]
            elif isinstance(args[0], (tuple, list, str)) and "fill" not in kwargs:
                kwargs["fill"] = args[0]
                args = args[1:]
        return self._d.rounded_rectangle(xy, *args, **kwargs)

    def rectangle(self, xy, *args, **kwargs):
        return self._d.rectangle(self._norm_box(xy), *args, **kwargs)

    def ellipse(self, xy, *args, **kwargs):
        return self._d.ellipse(self._norm_box(xy), *args, **kwargs)

    def arc(self, xy, *args, **kwargs):
        return self._d.arc(self._norm_box(xy), *args, **kwargs)

    def pieslice(self, xy, *args, **kwargs):
        return self._d.pieslice(self._norm_box(xy), *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._d, name)


class _SafeImageDrawModule:
    @staticmethod
    def Draw(im, mode=None):
        return _SafeDraw(ImageDraw.Draw(im, mode))


# Make Image.Filter alias ImageFilter so LLM typos like Image.Filter.GaussianBlur work seamlessly
if not hasattr(Image, "Filter"):
    Image.Filter = ImageFilter  # type: ignore[attr-defined]


def check_sprite_quality(img: Image.Image) -> None:
    """Reject AI sprites that ran without error but drew (almost) nothing, so the self-heal loop retries.

    The classic cause: `d = ImageDraw.Draw(out_image)`, then `out_image = Image.alpha_composite(...)`, so every
    later stroke lands on the discarded image.
    """
    a = np.asarray(img.convert("RGBA"), dtype=np.float32)
    solid = a[..., 3] > 127
    coverage = float(solid.mean())
    if coverage < 0.04:
        raise ValueError(
            f"Sprite is nearly empty ({coverage:.1%} of pixels are solid). If you called Image.alpha_composite, it returns a NEW "
            "image: recreate the drawer right after (d = ImageDraw.Draw(out_image)) or composite shadows/glows last.")
    if float(a[..., :3][solid].std()) < 4.0:
        raise ValueError("Sprite is one flat colour. Draw the subject on a transparent background with a light side, "
                         "a shadow side, highlights and an outline.")
    from scipy.ndimage import label
    lab, n = label(solid)
    if n > 1:
        sizes = np.sort(np.bincount(lab.ravel())[1:])[::-1]
        if sizes[1] > 0.08 * sizes.sum():
            raise ValueError(
                f"Sprite falls apart into {n} separate pieces (the second biggest is {sizes[1] / sizes.sum():.0%} of the drawing). "
                "Parts must overlap: the neck/head must touch the torso, limbs must start inside the body. "
                "Easiest fix: build it with `studio_sprite(...)` or the Painter helpers.")


def check_color_match(img: Image.Image, prompt: str) -> None:
    """Reject AI output that ignores the colour the prompt asks for (e.g. 'red barrel' rendered black)."""
    import colorsys
    import re as _re
    from .prompt_parser import COLOR_KEYWORDS, main_color_words
    text = (prompt or "").lower()
    want = None
    words = main_color_words(text)   # part colours ("red dot sight", "wooden stock") are not the asset's colour
    if words:
        kw = max(words, key=len)
        want = (kw, COLOR_KEYWORDS[kw])
    if not want:
        return
    h0, s0, v0 = colorsys.rgb_to_hsv(*[c / 255.0 for c in want[1]])
    if s0 < 0.3:
        return  # black / white / grey / metal names: no hue to check
    a = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    rgb = a[..., :3]
    fg = a[..., 3] > 0.5
    corner = rgb[:4, :4].reshape(-1, 3).mean(axis=0)
    fg &= np.abs(rgb - corner).sum(axis=-1) > 0.08  # previews have an opaque backdrop
    px = rgb[fg]
    if len(px) < 50:
        return
    mx, mn = px.max(axis=1), px.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    r, g, b = px[:, 0], px[:, 1], px[:, 2]
    hue = np.zeros(len(px))
    d = np.maximum(mx - mn, 1e-6)
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6.0
    dh = np.minimum(np.abs(hue - h0), 1 - np.abs(hue - h0))
    match = (dh < 0.07) & (sat > 0.25) & (mx > 0.12)
    if float(match.mean()) < 0.06:
        raise ValueError(
            f"The prompt asks for {want[0]} but almost none of the result is {want[0]} ({match.mean():.0%} of the visible pixels). "
            f"Give the main body/material the colour {want[1]} (RGB 0-255) and keep it bright enough to read under lighting.")


def _studio_2d_helpers(resolution: int, seed: int) -> Dict[str, Any]:
    """Drawing tools the local model may use instead of raw ImageDraw (they make clean, cel-shaded game art)."""
    from .sprites_2d_extra import Painter, _axe, _bow, _dagger, _gun, _shield, _staff, _sword

    def studio_sprite(description: str, size: Optional[int] = None):
        """A finished studio sprite for a description (character, creature, weapon icon, potion, gem, ...) as RGBA."""
        from .sprites_2d import SPRITE_BUILDERS, _spr_shield_badge
        sp = parse_prompt(description, mode_override="sprite_2d", seed_override=seed)
        S = int(size or max(256, resolution))
        return SPRITE_BUILDERS.get(sp.archetype, _spr_shield_badge)(S, sp, np.random.default_rng(seed)).convert("RGBA")

    return {"Painter": Painter, "studio_sprite": studio_sprite, "draw_sword": _sword, "draw_axe": _axe, "draw_bow": _bow,
            "draw_staff": _staff, "draw_dagger": _dagger, "draw_gun": _gun, "draw_shield": _shield}


def _execute_asset_code(
    code: str,
    category: str,
    slug: str,
    resolution: int,
    seed: int,
    pixel_art: bool,
    asset_dir: Path,
    bake_pbr: bool = False,
) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    mb = MeshBuilder()
    env: Dict[str, Any] = {
        "mb": mb,
        "MeshBuilder": MeshBuilder,
        "np": np,
        "math": math,
        "rng": rng,
        "Image": Image,
        "ImageDraw": _SafeImageDrawModule,
        "ImageFilter": ImageFilter,
        "gaussian_filter": gaussian_filter,
        "tileable_fbm": tileable_fbm,
        "tileable_voronoi": tileable_voronoi,
        **_studio_2d_helpers(resolution, seed),
        "SIZE": resolution,
        "PIXEL_ART": pixel_art,
        "out_image": None,
        "out_layers": None,
        "out_albedo": None,
        "out_height": None,
        "out_rough": None,
    }
    env = execute_sandboxed(code, env)

    files: Dict[str, str] = {}
    stats: Dict[str, Any] = {}
    preview_name = ""

    if category == "texture_2d" or (env.get("out_albedo") is not None):
        if env.get("out_albedo") is None:
            raise ValueError("Texture code must assign `out_albedo` with shape (SIZE, SIZE, 3).")
        albedo = np.clip(np.asarray(env["out_albedo"], dtype=np.float32), 0.0, 1.0)
        if albedo.ndim != 3 or albedo.shape[2] != 3:
            raise ValueError(f"out_albedo must have shape (H, W, 3), got {albedo.shape}")
        h_raw = env.get("out_height")
        if h_raw is None or np.asarray(h_raw).ndim != 2:
            height = np.clip(0.299 * albedo[..., 0] + 0.587 * albedo[..., 1] + 0.114 * albedo[..., 2], 0.0, 1.0).astype(np.float32)
        else:
            height = np.clip(np.asarray(h_raw, dtype=np.float32), 0.0, 1.0)
        r_raw = env.get("out_rough")
        if r_raw is None or np.asarray(r_raw).ndim != 2:
            rough = np.clip(0.85 - 0.35 * height, 0.15, 0.96).astype(np.float32)
        else:
            rough = np.clip(np.asarray(r_raw, dtype=np.float32), 0.0, 1.0)

        diff_p = asset_dir / f"{slug}_diff.png"
        nor_p = asset_dir / f"{slug}_nor.png"
        rough_p = asset_dir / f"{slug}_rough.png"
        bump_p = asset_dir / f"{slug}_bump.png"
        ao_p = asset_dir / f"{slug}_ao.png"

        Image.fromarray((albedo * 255).astype(np.uint8), mode="RGB").save(diff_p)
        Image.fromarray(_height_to_normal(height, strength=4.0), mode="RGB").save(nor_p)
        Image.fromarray((rough * 255).astype(np.uint8), mode="L").save(rough_p)
        Image.fromarray((height * 255).astype(np.uint8), mode="L").save(bump_p)
        Image.fromarray(_height_to_ao(height, radius=max(2.0, resolution / 128.0)), mode="L").save(ao_p)

        files = {"diff": diff_p.name, "nor": nor_p.name, "rough": rough_p.name, "bump": bump_p.name, "ao": ao_p.name}
        files.update(pack_pbr_channels(asset_dir, files, slug))
        preview_name = diff_p.name
        category = "texture_2d"

    elif (env.get("out_image") is not None and isinstance(env["out_image"], Image.Image)) or isinstance(env.get("out_layers"), dict):
        saved_layers = []
        if isinstance(env.get("out_layers"), dict) and env["out_layers"]:
            import re as _re
            comp = Image.new("RGBA", (resolution, resolution), (0, 0, 0, 0))
            for idx_l, (role_raw, l_img) in enumerate(env["out_layers"].items()):
                if not isinstance(l_img, Image.Image):
                    continue
                role = _re.sub(r"[^a-z0-9_]+", "_", str(role_raw).lower()).strip("_") or f"layer_{idx_l}"
                rgba_l = l_img.convert("RGBA")
                if rgba_l.size != (resolution, resolution):
                    rgba_l = rgba_l.resize((resolution, resolution), Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS)
                fname_l = f"layer_paint_{role}.png"
                rgba_l.save(asset_dir / fname_l)
                saved_layers.append({"name": role.title(), "role": role, "file": fname_l, "visible": True, "opacity": 1.0})
                if role != "muzzle_flash":
                    comp = Image.alpha_composite(comp, rgba_l)
            if saved_layers:
                (asset_dir / "_paint_layers.json").write_text(json.dumps({"layers": saved_layers}, indent=2), encoding="utf-8")
            if env.get("out_image") is None:
                env["out_image"] = comp
        img = env["out_image"].convert("RGBA")
        check_sprite_quality(img)
        if pixel_art:
            img = _pixelate_with_outline(img, min(resolution, 128))
            if resolution > img.width:
                img = img.resize((resolution, resolution), Image.Resampling.NEAREST)
        p = asset_dir / f"{slug}.png"
        img.save(p)
        nor_p = generate_sprite_normal_map(p, asset_dir / f"{slug}_n.png")
        files = {"sprite": p.name, "normal_2d": nor_p.name}
        preview_name = p.name
        category = "sprite_2d"

    elif mb.parts:
        glb = mb.export_glb(asset_dir / f"{slug}.glb", bake_pbr_textures=bake_pbr)
        obj = mb.export_obj(asset_dir / f"{slug}.obj")
        prev = mb.render_preview(asset_dir / f"{slug}_preview.png", size=512)
        files = {"glb": glb.name, "obj": obj.name, "preview": prev.name}
        preview_name = prev.name
        stats = mb.stats()
        category = "model_3d"
    else:
        raise ValueError("Generated code did not produce 3D geometry on `mb`, `out_image`, or `out_albedo`.")

    return {"category": category, "files": files, "preview_name": preview_name, "stats": stats}


# ---------------------------------------------------------------------------
# Main Prompt Generation (Supports ALL modes + Tiel AI + Blender + PBR Bake + LODs)
# ---------------------------------------------------------------------------

def generate_from_prompt(
    prompt: str,
    mode: Optional[str] = None,  # auto | model_3d | sprite_2d | texture_2d | layered_2d | tileset_2d | vfx_2d | audio_sfx
    resolution: Optional[int] = None,
    seed: Optional[int] = None,
    engine: str = "procedural",  # procedural | tiel | blender_ai
    tiel_url: Optional[str] = None,
    output_root: Path = OUTPUT_DIR,
    positive_prompt: str = "",
    negative_prompt: str = "",
    bake_pbr: bool = True,
    generate_lods: bool = False,
    ps2_retro: bool = True,
    project_id: Optional[str] = None,
    audio_duration: Optional[float] = None,
    audio_loop: bool = False,
    parent_recipe_id: Optional[str] = None,
    parent_version: int = 0,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    proj_data = load_projects()
    pid = project_id or proj_data.get("active_project", "default")
    style_bible = proj_data.get("projects", {}).get(pid, {}).get("style_bible")

    # Handle specialized modes directly
    spec = parse_prompt(
        prompt=prompt,
        mode_override=mode if mode in ("texture_2d", "sprite_2d", "model_3d") else None,
        resolution_override=resolution,
        seed_override=seed,
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
    )
    # #15 Compile Style Bible palette & style directly into AssetSpec constraints!
    apply_style_bible_to_spec(spec, style_bible)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    asset_id = f"{stamp}_{spec.filename_slug}_{spec.seed % 10000:04d}"
    asset_dir = output_root / asset_id
    asset_dir.mkdir(parents=True, exist_ok=True)

    stats: Dict[str, Any] = {}
    generated_code: Optional[str] = None
    used_engine = engine
    rel_files: Dict[str, str] = {}
    preview_name = ""
    rig_data: Optional[Dict[str, Any]] = None
    run_procedural = False
    ai_fallback_error: Optional[str] = None

    if mode == "audio_sfx":
        spec.category = "audio_sfx"
        spec.archetype = "sfx"
        dur_val = float(audio_duration) if audio_duration else 1.0
        if engine in ("tiel", "blender_ai"):
            last_err_a: Optional[str] = None
            last_code_a: Optional[str] = None
            for attempt in range(3):
                try:
                    acode = generate_audio_code_with_ai(
                        prompt=prompt, duration=dur_val, seamless_loop=audio_loop,
                        base_url=tiel_url, error_feedback=last_err_a, previous_code=last_code_a,
                    )
                    last_code_a = acode
                    res = execute_custom_audio_code(acode, asset_dir, prompt, duration=dur_val, seed=spec.seed, seamless_loop=audio_loop)
                    generated_code = acode
                    used_engine = f"ai-dsp-audio (attempt {attempt + 1})"
                    break
                except Exception as exc:
                    last_err_a = f"{exc}\n{traceback.format_exc(limit=-3)}"
                    if "cannot reach ai server" in str(exc).lower() or "timed out" in str(exc).lower():
                        ai_fallback_error = str(exc)[:400]
                        break
            else:
                ai_fallback_error = (last_err_a or "AI audio failed").strip().splitlines()[0][:400]
            if not generated_code:
                res = generate_sfx_wav(prompt, asset_dir, duration=dur_val, seed=spec.seed, seamless_loop=audio_loop)
                used_engine = "procedural_audio (fallback)"
        else:
            res = generate_sfx_wav(prompt, asset_dir, duration=dur_val, seed=spec.seed, seamless_loop=audio_loop)
            used_engine = "procedural_audio"
        rel_files = res["files"]
        preview_name = res["preview_name"]
        stats = {"kind": res["kind"], "duration": res["duration"], "sample_rate": res["sample_rate"], "loop": bool(res.get("loop"))}

    elif mode == "layered_2d":
        spec.category = "sprite_2d"
        spec.archetype = "layered_character"
        res = generate_layered_character_2d(spec, asset_dir)
        rel_files = res["files"]
        preview_name = res["preview_name"]
        rig_data = res["rig"]
        (asset_dir / "rig.json").write_text(json.dumps(rig_data, indent=2), encoding="utf-8")
        used_engine = "layered_2d_builder"

    elif mode == "tileset_2d":
        spec.category = "sprite_2d"
        spec.archetype = "autotile_set"
        res = generate_autotile_set(spec, asset_dir)
        rel_files = res["files"]
        preview_name = res["preview_name"]
        stats = dict(res.get("stats", {}))
        used_engine = "autotile_2d_builder"

    elif mode == "vfx_2d":
        spec.category = "sprite_2d"
        spec.archetype = "vfx_flipbook"
        res = generate_vfx_flipbook(prompt, asset_dir, slug=spec.filename_slug, frame_size=min(256, spec.resolution or 128), seed=spec.seed)
        rel_files = res["files"]
        preview_name = res["preview_name"]
        stats = {"kind": res["kind"], "frames": res["frame_count"], "fps": res["fps"]}
        used_engine = "vfx_flipbook_builder"

    elif engine == "ps2_blender":
        spec.category = "model_3d"
        res = generate_ps2_blender_asset(
            spec=spec,
            out_dir=asset_dir,
            tex_size=max(256, min(1024, spec.resolution or 512)),
            ps2_retro=ps2_retro,
            add_rig_anim=True,
        )
        rel_files = res["files"]
        preview_name = res["preview_name"]
        stats = res["stats"]
        used_engine = "ps2-blender-5.2-baked"

    elif engine in ("tiel", "blender_ai"):
        # PS2/PS3 Blender 5.2 3-Map Baked pipeline is the DEFAULT base engine whenever AI generates 3D assets!
        use_blender = (spec.category == "model_3d" and blender_status().get("available", False))
        last_err: Optional[str] = None
        last_code: Optional[str] = None
        qa_keep_dir = asset_dir.parent / f".{asset_dir.name}_qa_keep"
        qa_kept = None
        for attempt in range(3):
            try:
                code = generate_asset_code_with_tiel(
                    prompt=spec.prompt,
                    category=spec.category,
                    resolution=spec.resolution,
                    pixel_art=spec.pixel_art,
                    base_url=tiel_url,
                    error_feedback=last_err,
                    previous_code=last_code,
                    positive_prompt=spec.positive_prompt,
                    negative_prompt=spec.negative_prompt,
                    use_blender=use_blender,
                    style_bible=style_bible,
                )
                last_code = code
                if use_blender:
                    res = generate_ps2_blender_asset(
                        spec=spec,
                        out_dir=asset_dir,
                        tex_size=max(512, min(1024, spec.resolution or 512)),
                        ps2_retro=ps2_retro,
                        add_rig_anim=True,
                        custom_bpy=code,
                    )
                    rel_files = res["files"]
                    preview_name = res["preview_name"]
                    stats = res["stats"]
                else:
                    res = _execute_asset_code(
                        code=code, category=spec.category, slug=spec.filename_slug,
                        resolution=spec.resolution, seed=spec.seed, pixel_art=spec.pixel_art,
                        asset_dir=asset_dir, bake_pbr=bake_pbr,
                    )
                    rel_files = res["files"]
                    preview_name = res["preview_name"]
                    stats = res["stats"]
                if preview_name and spec.category in ("model_3d", "sprite_2d"):
                    check_color_match(Image.open(asset_dir / preview_name), spec.prompt)
                generated_code = code
                used_engine = f"{'ai-ps2-blender' if use_blender else 'ai-code'} (attempt {attempt + 1})"
                # QA feedback loop: code that runs but builds the wrong size (or nothing) gets one more try
                # with the measured problem. The working result is kept in case the retry is worse.
                qa_fix = _qa_retry_feedback(spec, asset_dir, rel_files) if attempt < 2 and spec.category == "model_3d" else ""
                if qa_fix:
                    _snapshot_dir(asset_dir, qa_keep_dir)
                    qa_kept = (rel_files, preview_name, stats, generated_code, used_engine)
                    raise _QARetry(qa_fix)
                break
            except _QARetry as qexc:
                last_err = str(qexc)
                try:
                    from .ai_memory import record_ai_failure
                    record_ai_failure(spec.category, spec.prompt, "QA: " + str(qexc), last_code or "", attempt + 1)
                except Exception:
                    pass
                continue
            except Exception as exc:
                last_err = f"{exc}\n{traceback.format_exc(limit=-4)}"
                try:
                    from .ai_memory import record_ai_failure
                    record_ai_failure(spec.category, spec.prompt, str(exc), last_code or "", attempt + 1)
                except Exception:
                    pass
                if "cannot reach ai server" in str(exc).lower() or "timed out" in str(exc).lower():
                    # Stop retrying a slow/unreachable model, but let the fallback below choose the Blender
                    # builder (DEADLINE's sniper dropped to flat MeshBuilder geometry after one AI timeout).
                    shutil.rmtree(asset_dir, ignore_errors=True)
                    asset_dir.mkdir(parents=True, exist_ok=True)
                    last_err = str(exc)
                    generated_code = None
                    break
        else:
            if qa_kept is not None and qa_keep_dir.exists():
                # Retries after a QA note did not do better: keep the working AI asset.
                _snapshot_dir(qa_keep_dir, asset_dir)
                rel_files, preview_name, stats, generated_code, used_engine = qa_kept
                used_engine = used_engine + " (kept after QA retry)"
        shutil.rmtree(qa_keep_dir, ignore_errors=True)
        if generated_code is None and not run_procedural:
            # The local model could not produce working code: build the asset procedurally instead of failing.
            shutil.rmtree(asset_dir, ignore_errors=True)
            asset_dir.mkdir(parents=True, exist_ok=True)
            ai_fallback_error = (last_err or "unknown error").strip().splitlines()[0][:400]
            run_procedural = True
            if use_blender:
                # The hand-built Blender builders (rigged, per-part PBR bake) beat MeshBuilder by a wide margin;
                # DEADLINE's fallback zombie came out unrigged from MeshBuilder.
                try:
                    res = generate_ps2_blender_asset(spec=spec, out_dir=asset_dir,
                                                     tex_size=max(512, min(1024, spec.resolution or 512)),
                                                     ps2_retro=ps2_retro, add_rig_anim=True, custom_bpy="")
                    rel_files = res["files"]; preview_name = res["preview_name"]; stats = res["stats"]
                    used_engine = "ps2-blender (AI fallback after 3 failed attempts)"
                    run_procedural = False
                except Exception:
                    shutil.rmtree(asset_dir, ignore_errors=True)
                    asset_dir.mkdir(parents=True, exist_ok=True)
    else:
        run_procedural = True
    if run_procedural:
        if spec.category == "texture_2d":
            files = generate_texture_pbr(spec, asset_dir)
            rel_files = {k: Path(v).name for k, v in files.items()}
            rel_files.update(pack_pbr_channels(asset_dir, rel_files, spec.filename_slug))
            preview_name = rel_files["diff"]
        elif spec.category == "sprite_2d":
            files = generate_sprite_2d(spec, asset_dir)
            rel_files = {k: Path(v).name for k, v in files.items()}
            nor_p = generate_sprite_normal_map(asset_dir / rel_files["sprite"], asset_dir / f"{spec.filename_slug}_n.png")
            rel_files["normal_2d"] = nor_p.name
            preview_name = rel_files["sprite"]
        else:
            res = generate_model_3d(spec, asset_dir)
            stats = res.pop("stats", {})
            rel_files = {k: Path(v).name for k, v in res.items()}
            preview_name = rel_files["preview"]
            # Optional baked PBR textures directly inside the .glb
            if bake_pbr:
                from .blender_backend import _glb_to_meshbuilder
                from .rig_3d import read_glb_geometry
                prims, mats, _, _ = read_glb_geometry(asset_dir / rel_files["glb"])
                mb_pbr = _glb_to_meshbuilder(prims, mats)
                mb_pbr.export_glb(asset_dir / rel_files["glb"], bake_pbr_textures=True, tex_size=256)

    if ai_fallback_error:
        if not str(used_engine).startswith("ps2-blender (AI fallback"):
            used_engine = "procedural (AI fallback after 3 failed attempts)"
        stats["ai_fallback_error"] = ai_fallback_error

    # Optional automatic LOD1/LOD2 + Collision hull (#3)
    if generate_lods and spec.category == "model_3d" and "glb" in rel_files:
        lod_res = generate_lods_and_collision(asset_dir / rel_files["glb"], asset_dir, spec.filename_slug)
        rel_files.update(lod_res["files"])
        stats["lods"] = lod_res["stats"]

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    manifest: Dict[str, Any] = {
        "id": asset_id,
        "project_id": pid,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": elapsed_ms,
        "engine": used_engine,
        "spec": spec.to_dict(),
        "files": rel_files,
        "preview_file": preview_name,
        "stats": stats,
        "rig": rig_data,
        "animations": [],
        "tags": [spec.category, spec.archetype],
        "favorite": False,
        "seed": int(spec.seed),
        "version": (int(parent_version or 0) + 1) if parent_recipe_id else 1,
        "parent_recipe": parent_recipe_id or None,
    }
    if generated_code:
        manifest["generated_code"] = generated_code
    if style_bible and style_bible.get("enabled") and preview_name:
        manifest["style_audit"] = score_image_against_style_bible(asset_dir / preview_name, style_bible)
    _save_manifest(asset_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------
# #4 Iterative Edit/Refine & #5 Vision Self-Critique
# ---------------------------------------------------------------------------

def refine_asset_via_ai(asset_id: str, instruction: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    code = manifest.get("generated_code")
    if not code:
        raise ValueError("This asset has no AI/custom Python source code to refine. Generate with Local AI or Code Lab first.")
    snapshot_asset_version(asset_dir, label="before_refine")

    eng_str = str(manifest.get("engine", "")).lower()
    is_ps2_blender = "ai-ps2-blender" in eng_str
    use_blender = "blender" in eng_str
    cat = manifest["spec"]["category"]
    new_code = refine_asset_code_with_ai(code, instruction, cat, use_blender=use_blender)

    if is_ps2_blender:
        spec_obj = parse_prompt(
            prompt=manifest["spec"].get("prompt", "asset"),
            mode_override=cat,
            resolution_override=manifest["spec"].get("resolution"),
            seed_override=manifest["spec"].get("seed"),
            positive_prompt=manifest["spec"].get("positive_prompt", ""),
            negative_prompt=manifest["spec"].get("negative_prompt", ""),
        )
        spec_obj.filename_slug = manifest["spec"]["filename_slug"]
        res = generate_ps2_blender_asset(
            spec=spec_obj,
            out_dir=asset_dir,
            tex_size=max(512, min(1024, spec_obj.resolution or 512)),
            ps2_retro=True,
            add_rig_anim=True,
            custom_bpy=new_code,
        )
    elif use_blender:
        res = run_blender_script(new_code, asset_dir, manifest["spec"]["filename_slug"])
    else:
        res = _execute_asset_code(
            new_code, cat, manifest["spec"]["filename_slug"],
            manifest["spec"].get("resolution", 512), manifest["spec"].get("seed", 0),
            bool(manifest["spec"].get("pixel_art", False)), asset_dir,
        )
    manifest["files"].update(res["files"])
    manifest["preview_file"] = res["preview_name"]
    manifest["stats"] = res.get("stats", manifest.get("stats", {}))
    manifest["generated_code"] = new_code
    manifest["version"] = manifest_recipe_version(manifest) + 1
    manifest["parent_recipe"] = manifest.get("id")
    _save_manifest(asset_dir, manifest)
    return manifest


def vision_critique_asset(
    asset_id: str,
    output_root: Path = OUTPUT_DIR,
    reference_image_path: Optional[Path] = None,
) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    code = manifest.get("generated_code")
    if not code:
        raise ValueError("Vision critique requires an asset generated with code (Local AI or Code Lab).")
    snapshot_asset_version(asset_dir, label="before_vision")

    eng_str = str(manifest.get("engine", "")).lower()
    is_ps2_blender = "ai-ps2-blender" in eng_str
    use_blender = "blender" in eng_str
    cat = manifest["spec"]["category"]
    prev_path = asset_dir / manifest["preview_file"]
    vc = vision_critique_and_refine(
        prev_path,
        code,
        manifest["spec"]["prompt"],
        cat,
        use_blender=use_blender,
        reference_image_path=reference_image_path,
    )

    if is_ps2_blender:
        spec_obj = parse_prompt(
            prompt=manifest["spec"].get("prompt", "asset"),
            mode_override=cat,
            resolution_override=manifest["spec"].get("resolution"),
            seed_override=manifest["spec"].get("seed"),
            positive_prompt=manifest["spec"].get("positive_prompt", ""),
            negative_prompt=manifest["spec"].get("negative_prompt", ""),
        )
        spec_obj.filename_slug = manifest["spec"]["filename_slug"]
        res = generate_ps2_blender_asset(
            spec=spec_obj,
            out_dir=asset_dir,
            tex_size=max(512, min(1024, spec_obj.resolution or 512)),
            ps2_retro=True,
            add_rig_anim=True,
            custom_bpy=vc["code"],
        )
    elif use_blender:
        res = run_blender_script(vc["code"], asset_dir, manifest["spec"]["filename_slug"])
    else:
        res = _execute_asset_code(
            vc["code"], cat, manifest["spec"]["filename_slug"],
            manifest["spec"].get("resolution", 512), manifest["spec"].get("seed", 0),
            bool(manifest["spec"].get("pixel_art", False)), asset_dir,
        )
    manifest["files"].update(res["files"])
    manifest["preview_file"] = res["preview_name"]
    manifest["stats"] = res.get("stats", manifest.get("stats", {}))
    manifest["generated_code"] = vc["code"]
    manifest["last_vision_critique"] = vc["critique"]
    manifest["version"] = manifest_recipe_version(manifest) + 1
    manifest["parent_recipe"] = manifest.get("id")
    _save_manifest(asset_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------
# Upload, Auto-Rig, Save Rig, Animate, Clip Library, 8-Dir 3D->2D, Heatmap
# ---------------------------------------------------------------------------

def import_uploaded_sprite(filename: str, data: bytes, project_id: str = "default", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    stem = "".join(c if c.isalnum() or c == "_" else "_" for c in Path(filename).stem.lower()).strip("_") or "sprite"
    asset_id = f"{stamp}_{stem}_upload"
    asset_dir = output_root / asset_id
    asset_dir.mkdir(parents=True, exist_ok=True)

    raw_path = asset_dir / f"{stem}_raw{Path(filename).suffix or '.png'}"
    raw_path.write_bytes(data)
    with Image.open(raw_path) as im:
        rgba = im.convert("RGBA")
        if max(rgba.size) > 512:
            rgba.thumbnail((512, 512), Image.Resampling.LANCZOS)
        out_p = asset_dir / f"{stem}.png"
        rgba.save(out_p)
        res = max(rgba.size)
    raw_path.unlink(missing_ok=True)
    nor_p = generate_sprite_normal_map(out_p, asset_dir / f"{stem}_n.png")

    manifest: Dict[str, Any] = {
        "id": asset_id,
        "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": 0.0,
        "engine": "uploaded_image",
        "spec": {
            "prompt": f"[Uploaded] {filename}",
            "category": "sprite_2d",
            "archetype": "uploaded_sprite",
            "filename_slug": stem,
            "resolution": res,
            "seed": 0,
            "pixel_art": False,
        },
        "files": {"sprite": out_p.name, "normal_2d": nor_p.name},
        "preview_file": out_p.name,
        "stats": {},
        "rig": None,
        "animations": [],
        "tags": ["sprite_2d", "uploaded"],
        "favorite": False,
    }
    _save_manifest(asset_dir, manifest)
    return manifest


def auto_rig_asset(asset_id: str, preset: str = "auto", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    cat = manifest["spec"]["category"]
    arch = manifest["spec"].get("archetype", "")
    if preset == "auto":
        if arch == "zombie":
            preset = "zombie"
        elif arch == "quadruped":
            preset = "quadruped"
        elif arch in ("soldier", "robot", "skull", "layered_character"):
            preset = "humanoid"
        elif arch in ("car", "truck", "vehicle", "tank"):
            preset = "vehicle"
        elif arch in ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "sword", "axe", "knife", "weapon_icon"):
            preset = "weapon"
        elif arch in ("crate", "ammo_box", "medkit_3d"):
            preset = "prop_lid"
        elif cat == "sprite_2d":
            preset = "humanoid"
        else:
            preset = "simple"

    if cat == "model_3d":
        skeleton = build_3d_skeleton_preset(asset_dir / manifest["files"]["glb"], preset=preset)
        if preset == "weapon":
            text = f"{arch} {manifest['spec'].get('prompt', '')}".lower()
            skeleton["weapon_kind"] = next(
                (k for k in ("shotgun", "sniper", "rifle", "smg", "revolver", "pistol", "sword", "axe", "knife") if k in text), "pistol")
            if skeleton["weapon_kind"] == "pistol" and re.search(r"desert eagle|deagle|\.50|50 ae|hand ?cannon|heavy pistol|magnum pistol|big bore", text):
                skeleton["weapon_kind"] = "heavy_pistol"   # .50 hand cannon: harder muzzle flip, deeper sounds
            from .rig_3d import fit_weapon_mechanism_bones
            skeleton = fit_weapon_mechanism_bones(asset_dir / manifest["files"]["glb"], skeleton)
    elif cat == "sprite_2d":
        with Image.open(asset_dir / manifest["files"]["sprite"]) as im:
            skeleton = build_2d_skeleton_preset(im, preset=preset)
    else:
        raise ValueError("Select a 2D Sprite or 3D Model to rig.")

    (asset_dir / "rig.json").write_text(json.dumps(skeleton, indent=2), encoding="utf-8")
    manifest["rig"] = skeleton
    _save_manifest(asset_dir, manifest)
    return manifest


def save_asset_rig(asset_id: str, skeleton: Dict[str, Any], output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    snapshot_asset_version(asset_dir, label="rig_save")
    (asset_dir / "rig.json").write_text(json.dumps(skeleton, indent=2), encoding="utf-8")
    manifest["rig"] = skeleton

    # Automatically re-skin 3D GLB with the customized bone hierarchy (preserving PBR maps & animations!)
    if manifest["spec"]["category"] == "model_3d" and skeleton.get("bones") and "glb" in manifest.get("files", {}):
        existing_anims = [a["animation"] for a in manifest.get("animations", []) if a.get("animation")]
        if not existing_anims:
            existing_anims = [{
                "name": "bind_pose",
                "duration": 1.0,
                "fps": 12,
                "loop": True,
                "tracks": {
                    b["name"]: [
                        {"t": 0.0, "rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]},
                        {"t": 1.0, "rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]},
                    ]
                    for b in skeleton["bones"]
                },
            }]
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"],
            skeleton,
            existing_anims,
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


def animate_asset_from_prompt(
    asset_id: str,
    prompt: str,
    duration: float = 1.0,
    fps: int = 12,
    loop: bool = True,
    engine: str = "procedural",
    tiel_url: Optional[str] = None,
    anim_override: Optional[Dict[str, Any]] = None,
    output_root: Path = OUTPUT_DIR,
    sync_sfx: bool = True,
    clip_name: Optional[str] = None,
) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    cat = manifest["spec"]["category"]
    if cat not in ("model_3d", "sprite_2d"):
        raise ValueError("Cannot animate this asset type. Select a 2D Sprite or 3D Model.")
    if not manifest.get("rig"):
        manifest = auto_rig_asset(asset_id, preset="auto", output_root=output_root)

    skeleton = manifest["rig"]
    dim = "3d" if cat == "model_3d" else "2d"
    bones = skeleton["bones"]

    if anim_override is not None:
        anim_data = anim_override
    elif engine == "tiel":
        try:
            anim_data = generate_animation_with_tiel(prompt, bones, dim, duration, fps, loop, base_url=tiel_url)
            anim_data["engine"] = "local-ai"
        except Exception:
            anim_data = synthesize_procedural_animation(prompt, bones, dim, duration, fps, loop)
            anim_data["engine"] = "procedural (ai-fallback)"
    else:
        anim_data = synthesize_procedural_animation(prompt, bones, dim, duration, fps, loop)
        anim_data["engine"] = "procedural"

    if clip_name and clip_name.strip():
        clean_cn = "".join(c if c.isalnum() or c == "_" else "_" for c in clip_name.strip().lower()).strip("_")
        if clean_cn:
            anim_data["name"] = clean_cn

    sfx_events: List[Dict[str, Any]] = []
    if sync_sfx:
        sfx_events = generate_synced_sfx_events(prompt, float(anim_data.get("duration", duration)), asset_dir,
                                                context=str(manifest.get("spec", {}).get("prompt", "")),
                                                weapon_kind=str(skeleton.get("weapon_kind", "") if skeleton.get("preset") == "weapon" else ""))
        for ev in sfx_events:
            manifest["files"][f"sfx_{ev['event']}"] = ev["file"]

    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    if dim == "2d":
        meta = render_2d_animation(
            asset_dir / manifest["files"]["sprite"], skeleton, anim_data, asset_dir,
            pixel_art=bool(manifest["spec"].get("pixel_art", False)),
        )
        meta["sfx_events"] = sfx_events
        meta["animation"] = anim_data  # keep the keyframes so recipes and clip edits can rebuild this clip
        anims = [a for a in anims if a.get("name") != meta["name"]]
        anims.append(meta)
        manifest["animations"] = anims
        manifest["files"][f"gif_{meta['name']}"] = meta["gif_file"]
        manifest["files"][f"sheet_{meta['name']}"] = meta["sheet_file"]
    else:
        clip_entry = {
            "name": anim_data.get("name", "anim"),
            "dimension": "3d",
            "duration": float(anim_data.get("duration", duration)),
            "fps": int(anim_data.get("fps", fps)),
            "loop": bool(anim_data.get("loop", loop)),
            "animation": anim_data,
            "sfx_events": sfx_events,
        }
        anims = [a for a in anims if a.get("name") != clip_entry["name"]]
        anims.append(clip_entry)
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], skeleton, [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["animations"] = anims
        manifest["files"]["animated_glb"] = res["glb_file"]

    if any(a.get("sfx_events") for a in manifest.get("animations", [])):
        ev_path = asset_dir / f"{manifest['spec']['filename_slug']}_anim_events.json"
        ev_payload = {a["name"]: a.get("sfx_events", []) for a in manifest["animations"] if a.get("sfx_events")}
        ev_path.write_text(json.dumps(ev_payload, indent=2), encoding="utf-8")
        manifest["files"]["anim_events"] = ev_path.name

    # #9 Export Animation State Machine JSON whenever 1+ clips exist
    manifest["files"]["state_machine"] = build_state_machine_json(manifest, asset_dir)

    _save_manifest(asset_dir, manifest)
    return manifest


ANIMATION_PACKS: Dict[str, List[Dict[str, Any]]] = {
    # Full first-person weapon set. "{gun}" is replaced with the asset's weapon type (pistol, rifle, shotgun...).
    "gun_pack": [
        {"name": "idle",         "prompt": "{gun} idle subtle breathing sway, held ready", "duration": 2.0, "loop": True},
        {"name": "equip",        "prompt": "{gun} equip: draw and raise into ready position, slide snaps forward", "duration": 0.6, "loop": False},
        {"name": "holster",      "prompt": "{gun} holster: lower and drop out of view", "duration": 0.5, "loop": False},
        {"name": "fire",         "prompt": "{gun} fire: single shot recoil, slide cycles, trigger pull and reset", "duration": 0.25, "loop": False},
        {"name": "fire_ads",     "prompt": "{gun} ads fire: aimed shot, tighter recoil", "duration": 0.2, "loop": False},
        {"name": "ads_in",       "prompt": "{gun} ads in: raise to aim down sights", "duration": 0.25, "loop": False},
        {"name": "ads_out",      "prompt": "{gun} ads out: lower from aim back to hip", "duration": 0.25, "loop": False},
        {"name": "reload",       "prompt": "{gun} tactical reload: tilt, eject magazine, insert fresh magazine", "duration": 1.8, "loop": False},
        {"name": "reload_empty", "prompt": "{gun} empty reload: slide locked, swap magazine, slide release", "duration": 2.2, "loop": False},
        {"name": "inspect",      "prompt": "{gun} inspect: show left side, right side, check chamber", "duration": 2.5, "loop": False},
        {"name": "walk",         "prompt": "{gun} walk bob figure-eight sway", "duration": 1.0, "loop": True},
        {"name": "sprint",       "prompt": "{gun} sprint: gun tilted down and inward, strong bob", "duration": 0.7, "loop": True},
        {"name": "melee",        "prompt": "{gun} melee pistol whip strike", "duration": 0.6, "loop": False},
        {"name": "dry_fire",     "prompt": "{gun} dry fire: trigger click on empty chamber, slide forward", "duration": 0.3, "loop": False},
    ],
    "zombie_pack": [
        {"name": "idle",     "prompt": "zombie idle breathing sway", "duration": 2.0, "loop": True},
        {"name": "walk",     "prompt": "zombie shambling walk cycle", "duration": 1.1, "loop": True},
        {"name": "sprint",   "prompt": "zombie fast sprint run cycle", "duration": 0.75, "loop": True},
        {"name": "attack_1", "prompt": "call of duty zombie feral lunging double claw attack", "duration": 0.95, "loop": False},
        {"name": "attack_2", "prompt": "heavy melee slash swipe attack", "duration": 0.85, "loop": False},
        {"name": "death",    "prompt": "death collapse backward", "duration": 1.0, "loop": False},
    ],
    "character_pack": [
        {"name": "idle",    "prompt": "idle breathing sway", "duration": 1.2, "loop": True},
        {"name": "walk",    "prompt": "walk cycle", "duration": 1.0, "loop": True},
        {"name": "run",     "prompt": "fast sprint run cycle", "duration": 0.75, "loop": True},
        {"name": "jump",    "prompt": "jump and land", "duration": 0.9, "loop": False},
        {"name": "shoot",   "prompt": "3rd person soldier rifle shooting recoil", "duration": 0.7, "loop": False},
        {"name": "reload",  "prompt": "3rd person soldier tactical weapon reload", "duration": 1.2, "loop": False},
    ],
    "vehicle_pack": [
        {"name": "idle",  "prompt": "car engine idle subtle suspension hum", "duration": 1.0, "loop": True},
        {"name": "drive", "prompt": "car driving forward with suspension bounce", "duration": 1.0, "loop": True},
        {"name": "drift", "prompt": "car high speed drift cornering tire screech", "duration": 1.0, "loop": True},
    ],
}


def generate_animation_pack(
    asset_id: str,
    pack_id: str,
    engine: str = "procedural",
    sync_sfx: bool = True,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Generate a complete game-ready multi-clip animation set into ONE single _animated.glb."""
    entries = ANIMATION_PACKS.get(pack_id)
    if not entries:
        raise ValueError(f"Unknown animation pack: {pack_id}")
    _, base_manifest = _load_manifest(asset_id, output_root)
    spec_text = f"{base_manifest['spec'].get('archetype', '')} {base_manifest['spec'].get('prompt', '')}".lower()
    gun = next((k for k in ("shotgun", "sniper", "rifle", "smg", "revolver", "pistol") if k in spec_text), "pistol")
    if gun == "pistol" and re.search(r"desert eagle|deagle|\.50|50 ae|hand ?cannon|heavy pistol|magnum pistol|big bore", spec_text):
        gun = "heavy pistol"
    manifest = None
    for item in entries:
        manifest = animate_asset_from_prompt(
            asset_id=asset_id,
            prompt=item["prompt"].replace("{gun}", gun),
            duration=float(item["duration"]),
            fps=30,
            loop=bool(item["loop"]),
            engine=engine,
            sync_sfx=sync_sfx,
            clip_name=item["name"],
            output_root=output_root,
        )
    assert manifest is not None
    return manifest


def rename_animation_clip(
    asset_id: str,
    old_name: str,
    new_name: str,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Rename one animation clip inside the asset and re-pack _animated.glb."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    clean_new = "".join(c if c.isalnum() or c == "_" else "_" for c in new_name.strip().lower()).strip("_")
    if not clean_new:
        raise ValueError("Invalid new clip name.")
    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    target = next((a for a in anims if a.get("name") == old_name), None)
    if not target:
        raise ValueError(f"Clip '{old_name}' not found.")
    if any(a.get("name") == clean_new and a is not target for a in anims):
        raise ValueError(f"Clip '{clean_new}' already exists.")
    snapshot_asset_version(asset_dir, label=f"rename_clip_{old_name}")
    target["name"] = clean_new
    if isinstance(target.get("animation"), dict):
        target["animation"]["name"] = clean_new
    if manifest["spec"]["category"] == "model_3d" and manifest.get("rig"):
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], manifest["rig"], [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]
    manifest["files"]["state_machine"] = build_state_machine_json(manifest, asset_dir)
    _save_manifest(asset_dir, manifest)
    return manifest


def delete_animation_clip(
    asset_id: str,
    clip_name: str,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Delete one animation clip from the asset and re-pack _animated.glb."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    remaining = [a for a in anims if a.get("name") != clip_name]
    if len(remaining) == len(anims):
        raise ValueError(f"Clip '{clip_name}' not found.")
    snapshot_asset_version(asset_dir, label=f"delete_clip_{clip_name}")
    manifest["animations"] = remaining
    if manifest["spec"]["category"] == "model_3d" and manifest.get("rig"):
        if remaining:
            res = export_rigged_animated_glb(
                asset_dir / manifest["files"]["glb"], manifest["rig"], [a["animation"] for a in remaining],
                asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
            )
            manifest["files"]["animated_glb"] = res["glb_file"]
        else:
            manifest["files"].pop("animated_glb", None)
    manifest["files"]["state_machine"] = build_state_machine_json(manifest, asset_dir)
    _save_manifest(asset_dir, manifest)
    return manifest


def create_manual_claymation_clip(
    asset_id: str,
    name: str = "claymation_custom",
    duration: float = 1.0,
    fps: int = 12,
    loop: bool = True,
    easing: str = "stepped_claymation",
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Create a blank manual stop-motion / claymation clip with neutral Frame 0 & End keyframes ready for hand posing."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if not manifest.get("rig"):
        manifest = auto_rig_asset(asset_id, preset="auto", output_root=output_root)
    bones = manifest["rig"]["bones"]
    tracks = {
        b["name"]: [
            {"t": 0.0, "rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]},
            {"t": round(float(duration), 3), "rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]},
        ]
        for b in bones
    }
    anim_data = {
        "name": name,
        "prompt": f"[Manual Claymation] {name}",
        "duration": float(duration),
        "fps": int(fps),
        "loop": bool(loop),
        "easing": easing,
        "manual_claymation": True,
        "tracks": tracks,
    }
    return animate_asset_from_prompt(asset_id, name, duration=duration, fps=fps, loop=loop, anim_override=anim_data, sync_sfx=False, output_root=output_root)


def apply_claymation_ai_assist(
    asset_id: str,
    clip_name: str,
    mode: str = "inbetween",  # "inbetween" | "suggest_next"
    instruction: str = "",
    t: float = 0.5,
    easing: str = "ease_in_out",
    use_ai: bool = True,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """AI-assisted claymation: fill smooth/stepped in-betweens from hand-posed frames OR suggest a pose at time `t`."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    anims = manifest.get("animations", [])
    target = next((a for a in anims if a.get("name") == clip_name), None)
    if not target:
        raise ValueError(f"Clip '{clip_name}' not found.")
    bones = manifest["rig"]["bones"]

    if mode in ("suggest_next", "refine_frame"):
        cur_pose: Optional[Dict[str, Any]] = None
        if mode == "refine_frame":
            cur_pose = {}
            for bname, kfs in (target["animation"].get("tracks") or {}).items():
                if not kfs:
                    continue
                nearest = min(kfs, key=lambda k: abs(float(k.get("t", 0.0)) - float(t)))
                cur_pose[bname] = {
                    "rot": list(nearest.get("rot", [0.0, 0.0, 0.0]))[:3],
                    "pos": list(nearest.get("pos", [0.0, 0.0, 0.0]))[:3],
                }
        pose_map = suggest_next_claymation_pose(
            instruction or "dynamic pose",
            bones,
            t,
            use_ai=use_ai,
            current_pose=cur_pose,
            clip_prompt=str(target["animation"].get("prompt") or clip_name),
        )
        return stamp_full_pose_frame(asset_id, clip_name, t, pose_map, output_root=output_root)

    snapshot_asset_version(asset_dir, label="before_claymation_assist")
    updated_anim = fill_claymation_inbetweens(target["animation"], bones, easing=easing, use_ai=use_ai, ai_instruction=instruction)
    target["animation"] = updated_anim
    if manifest["spec"]["category"] == "model_3d":
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], manifest["rig"], [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]
    else:
        meta = render_2d_animation(asset_dir / manifest["files"]["sprite"], manifest["rig"], updated_anim, asset_dir, pixel_art=bool(manifest["spec"].get("pixel_art", False)))
        target["gif_file"] = meta["gif_file"]
        target["sheet_file"] = meta["sheet_file"]
    _save_manifest(asset_dir, manifest)
    return manifest


def update_animation_keyframe(
    asset_id: str,
    clip_name: str,
    bone_name: str,
    t: float,
    rot: List[float],
    pos: Optional[List[float]] = None,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Insert or update a single bone keyframe at timestamp `t` and re-export the animated asset."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    target_anim = next((a for a in anims if a.get("name") == clip_name), None)
    if not target_anim:
        raise ValueError(f"Animation clip '{clip_name}' not found.")

    snapshot_asset_version(asset_dir, label="keyframe_edit")
    anim_data = target_anim["animation"]
    tracks = anim_data.setdefault("tracks", {})
    b_kfs: List[Dict[str, Any]] = tracks.setdefault(bone_name, [])

    t_clamped = round(max(0.0, min(float(anim_data.get("duration", 1.0)), float(t))), 3)
    new_kf = {
        "t": t_clamped,
        "rot": [round(float(x), 2) for x in (rot + [0.0, 0.0, 0.0])[:3]],
        "pos": [round(float(x), 4) for x in ((pos or [0.0, 0.0, 0.0]) + [0.0, 0.0, 0.0])[:3]],
    }
    replaced = False
    for i, kf in enumerate(b_kfs):
        if abs(float(kf.get("t", 0.0)) - t_clamped) < 0.025:
            b_kfs[i] = new_kf
            replaced = True
            break
    if not replaced:
        b_kfs.append(new_kf)
    b_kfs.sort(key=lambda k: float(k.get("t", 0.0)))

    skeleton = manifest["rig"]
    if manifest["spec"]["category"] == "model_3d":
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], skeleton, [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]
    else:
        meta = render_2d_animation(
            asset_dir / manifest["files"]["sprite"], skeleton, anim_data, asset_dir,
            pixel_art=bool(manifest["spec"].get("pixel_art", False)),
        )
        target_anim["gif_file"] = meta["gif_file"]
        target_anim["sheet_file"] = meta["sheet_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


def stamp_full_pose_frame(
    asset_id: str,
    clip_name: str,
    t: float,
    poses: Dict[str, Dict[str, List[float]]],
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Atomically stamp a whole-body multi-bone pose at timestamp `t` and re-bake _animated.glb."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    target_anim = next((a for a in anims if a.get("name") == clip_name), None)
    if not target_anim:
        raise ValueError(f"Animation clip '{clip_name}' not found.")

    snapshot_asset_version(asset_dir, label="stamp_pose")
    anim_data = target_anim["animation"]
    tracks = anim_data.setdefault("tracks", {})
    dur = float(anim_data.get("duration", 1.0))
    t_clamped = round(max(0.0, min(dur, float(t))), 3)

    for bone_name, vals in (poses or {}).items():
        if not isinstance(vals, dict):
            continue
        rot = vals.get("rot", [0.0, 0.0, 0.0])
        pos = vals.get("pos", [0.0, 0.0, 0.0])
        new_kf = {
            "t": t_clamped,
            "rot": [round(float(x), 2) for x in (list(rot) + [0.0, 0.0, 0.0])[:3]],
            "pos": [round(float(x), 4) for x in (list(pos) + [0.0, 0.0, 0.0])[:3]],
        }
        b_kfs: List[Dict[str, Any]] = tracks.setdefault(bone_name, [])
        replaced = False
        for i, kf in enumerate(b_kfs):
            if abs(float(kf.get("t", 0.0)) - t_clamped) < 0.025:
                b_kfs[i] = new_kf
                replaced = True
                break
        if not replaced:
            b_kfs.append(new_kf)
        b_kfs.sort(key=lambda k: float(k.get("t", 0.0)))

    skeleton = manifest["rig"]
    if manifest["spec"]["category"] == "model_3d":
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], skeleton, [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]
    else:
        meta = render_2d_animation(
            asset_dir / manifest["files"]["sprite"], skeleton, anim_data, asset_dir,
            pixel_art=bool(manifest["spec"].get("pixel_art", False)),
        )
        target_anim["gif_file"] = meta["gif_file"]
        target_anim["sheet_file"] = meta["sheet_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


def delete_pose_frame(
    asset_id: str,
    clip_name: str,
    t: float,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Delete all bone keyframes near timestamp `t` (keeping at least 1 keyframe per bone)."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    anims: List[Dict[str, Any]] = manifest.get("animations", [])
    target_anim = next((a for a in anims if a.get("name") == clip_name), None)
    if not target_anim:
        raise ValueError(f"Animation clip '{clip_name}' not found.")

    tracks = target_anim["animation"].get("tracks", {})
    for bone_name, b_kfs in tracks.items():
        if len(b_kfs) <= 1:
            continue
        filtered = [kf for kf in b_kfs if abs(float(kf.get("t", 0.0)) - float(t)) >= 0.025]
        if filtered:
            tracks[bone_name] = filtered

    skeleton = manifest["rig"]
    if manifest["spec"]["category"] == "model_3d":
        res = export_rigged_animated_glb(
            asset_dir / manifest["files"]["glb"], skeleton, [a["animation"] for a in anims],
            asset_dir / f"{manifest['spec']['filename_slug']}_animated.glb",
        )
        manifest["files"]["animated_glb"] = res["glb_file"]
    else:
        meta = render_2d_animation(
            asset_dir / manifest["files"]["sprite"], skeleton, target_anim["animation"], asset_dir,
            pixel_art=bool(manifest["spec"].get("pixel_art", False)),
        )
        target_anim["gif_file"] = meta["gif_file"]
        target_anim["sheet_file"] = meta["sheet_file"]

    _save_manifest(asset_dir, manifest)
    return manifest


def render_asset_8dir(asset_id: str, directions: int = 8, frame_size: int = 128, pixel_art: bool = False, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("8-direction 3D-to-2D rendering requires a 3D model.")
    glb_p = asset_dir / manifest["files"]["glb"]
    meta = render_3d_to_2d_multidir_sheet(glb_p, asset_dir, manifest["spec"]["filename_slug"], frame_size, directions, pixel_art)
    manifest["files"]["multidir_sheet"] = meta["sheet_file"]
    manifest["files"]["multidir_gif"] = meta["gif_file"]
    _save_manifest(asset_dir, manifest)
    return {"manifest": manifest, "multidir": meta}


def bake_asset_sprites(
    asset_id: str,
    clip_name: Optional[str] = None,
    camera: str = "iso",
    directions: Optional[int] = None,
    frames: int = 8,
    frame_size: int = 96,
    pixel_art: bool = False,
    output_root: Path = OUTPUT_DIR,
) -> Dict[str, Any]:
    """Bake a 3D asset (rest pose or animated clip) into a multi-direction 2D sprite sheet + GIF + pivot JSON."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("3D-to-2D sprite baking requires a 3D model.")
    glb_p = asset_dir / manifest["files"]["glb"]
    skeleton = manifest.get("rig")
    anims = manifest.get("animations") or []
    chosen = None
    if clip_name:
        chosen = next((a for a in anims if a.get("name") == clip_name), None)
    elif anims:
        chosen = anims[-1]
    clip_dict = None
    if chosen and isinstance(chosen.get("animation"), dict):
        clip_dict = dict(
            chosen["animation"],
            name=chosen.get("name", "clip"),
            duration=float(chosen.get("duration", chosen["animation"].get("duration", 1.0))),
            loop=bool(chosen.get("loop", chosen["animation"].get("loop", True))),
        )
    meta = bake_sprite_sheet(
        glb_path=glb_p,
        skeleton=skeleton,
        clip=clip_dict,
        out_dir=asset_dir,
        slug=manifest["spec"]["filename_slug"],
        camera=camera,
        directions=directions,
        frames=frames,
        frame_size=frame_size,
        pixel_art=pixel_art,
        archetype=manifest["spec"].get("archetype", ""),
    )
    tag = f"{camera}_{meta['clip']}"
    manifest["files"][f"bake_sheet_{tag}"] = meta["sheet_file"]
    manifest["files"][f"bake_gif_{tag}"] = meta["gif_file"]
    manifest["files"][f"bake_meta_{tag}"] = meta["meta_file"]
    manifest["files"]["multidir_sheet"] = meta["sheet_file"]
    manifest["files"]["multidir_gif"] = meta["gif_file"]
    _save_manifest(asset_dir, manifest)
    return {"manifest": manifest, "bake": meta}


def render_asset_heatmap(asset_id: str, selected_bone_idx: Optional[int] = None, output_root: Path = OUTPUT_DIR) -> str:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "sprite_2d" or not manifest.get("rig"):
        raise ValueError("Weight heatmap requires a rigged 2D sprite.")
    out_p = asset_dir / "_weight_heatmap.png"
    render_2d_weight_heatmap(asset_dir / manifest["files"]["sprite"], manifest["rig"]["bones"], out_p, selected_bone_idx)
    return out_p.name


def generate_lods_for_asset(asset_id: str, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if manifest["spec"]["category"] != "model_3d":
        raise ValueError("LODs & collision hulls require a 3D model.")
    lod_res = generate_lods_and_collision(asset_dir / manifest["files"]["glb"], asset_dir, manifest["spec"]["filename_slug"])
    manifest["files"].update(lod_res["files"])
    manifest["stats"]["lods"] = lod_res["stats"]
    _save_manifest(asset_dir, manifest)
    return manifest


def generate_batch_pack(pack_name: str, custom_prompts: Optional[List[str]] = None, project_id: str = "default", output_root: Path = OUTPUT_DIR) -> List[Dict[str, Any]]:
    items = [{"prompt": p, "mode": "auto"} for p in custom_prompts if p.strip()] if custom_prompts else BATCH_PACK_PRESETS.get(pack_name, [])
    if not items:
        raise ValueError(f"Unknown or empty batch pack: {pack_name}")
    results = []
    for entry in items:
        results.append(generate_from_prompt(prompt=entry["prompt"], mode=entry.get("mode", "auto"), project_id=project_id, output_root=output_root))
    return results


def import_codeforge_recipe(recipe: Dict[str, Any], project_id: str = "default", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    if isinstance(recipe, dict) and "format" not in recipe and isinstance(recipe.get("spec"), dict):
        # An asset's own recipe.json (the manifest) was given: convert it to a portable recipe first.
        recipe = {
            "format": "codeforge-recipe-v2", "version": 2, "spec": recipe["spec"],
            "engine": recipe.get("engine", "procedural"), "generated_code": recipe.get("generated_code"),
            "rig": recipe.get("rig"), "animations": recipe.get("animations", []), "physics": recipe.get("physics"),
        }
    ok, errs = validate_recipe(recipe)
    if not ok:
        raise ValueError("Invalid .codeforge recipe: " + "; ".join(errs))
    recipe = migrate_recipe(recipe)
    spec = recipe.get("spec", {})
    rec_eng = str(recipe.get("engine", "")).lower()
    if recipe.get("generated_code"):
        if "ai-ps2-blender" in rec_eng and blender_status().get("available"):
            stamp = time.strftime("%Y%m%d_%H%M%S")
            slug = spec.get("filename_slug", "imported")
            asset_id = f"{stamp}_{slug}_imported"
            asset_dir = output_root / asset_id
            asset_dir.mkdir(parents=True, exist_ok=True)
            spec_obj = parse_prompt(
                prompt=spec.get("prompt", slug),
                mode_override=spec.get("category", "model_3d"),
                resolution_override=spec.get("resolution", 512),
                seed_override=spec.get("seed", 0),
            )
            spec_obj.filename_slug = slug
            res = generate_ps2_blender_asset(spec=spec_obj, out_dir=asset_dir, custom_bpy=recipe["generated_code"])
            manifest = {
                "id": asset_id, "project_id": project_id, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "elapsed_ms": 0.0, "engine": "ai-ps2-blender (imported)", "spec": spec_obj.to_dict(),
                "files": res["files"], "preview_file": res["preview_name"], "stats": res["stats"],
                "generated_code": recipe["generated_code"], "rig": None, "animations": [], "tags": ["model_3d", "imported"], "favorite": False,
            }
            _save_manifest(asset_dir, manifest)
        else:
            use_bl = ("blender" in rec_eng) and bool(blender_status().get("available"))
            manifest = run_custom_code(recipe["generated_code"], name=spec.get("filename_slug", "imported"), use_blender=use_bl, project_id=project_id, output_root=output_root)
    else:
        manifest = generate_from_prompt(
            prompt=spec.get("prompt", "crate"),
            mode=spec.get("category", "auto"),
            resolution=spec.get("resolution"),
            seed=spec.get("seed"),
            positive_prompt=spec.get("positive_prompt", ""),
            negative_prompt=spec.get("negative_prompt", ""),
            project_id=project_id,
            output_root=output_root,
        )
    if recipe.get("rig"):
        manifest = save_asset_rig(manifest["id"], recipe["rig"], output_root=output_root)
    for anim in recipe.get("animations", []):
        if isinstance(anim, dict) and "tracks" not in anim and isinstance(anim.get("animation"), dict):
            anim = anim["animation"]  # manifest clip entry -> the clip itself (no double nesting)
        if anim and anim.get("tracks"):
            manifest = animate_asset_from_prompt(manifest["id"], anim.get("prompt") or anim.get("name", "anim"),
                                                 duration=float(anim.get("duration", 1.0)), fps=int(anim.get("fps", 12)),
                                                 loop=bool(anim.get("loop", True)), anim_override=anim, sync_sfx=False,
                                                 output_root=output_root)
    if recipe.get("physics"):
        manifest = generate_physics_for_asset(manifest["id"], output_root=output_root)
    return manifest


def generate_physics_for_asset(asset_id: str, physics_prompt: str = "", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    """Generate rigid-body, collider, vehicle suspension, weapon ballistics, or ragdoll physics JSON + collision mesh."""
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    res = generate_physics_profile(
        asset_dir=asset_dir,
        manifest=manifest,
        physics_prompt=physics_prompt,
    )
    manifest["files"].update(res["files"])
    manifest["physics"] = res["profile"]
    if "physics" not in manifest.get("tags", []):
        manifest.setdefault("tags", []).append("physics")
    _save_manifest(asset_dir, manifest)
    return manifest


def list_generated_assets(output_root: Path = OUTPUT_DIR, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if not output_root.exists():
        return []
    items: List[Dict[str, Any]] = []
    for sub in sorted(output_root.iterdir(), reverse=True):
        rec = sub / "recipe.json"
        if sub.is_dir() and rec.exists():
            try:
                m = json.loads(rec.read_text(encoding="utf-8"))
                if project_id and project_id != "all" and m.get("project_id", "default") != project_id:
                    continue
                items.append(m)
            except Exception:
                continue
    return items


def update_asset_meta(asset_id: str, tags: Optional[List[str]] = None, favorite: Optional[bool] = None, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    if tags is not None:
        manifest["tags"] = tags
    if favorite is not None:
        manifest["favorite"] = bool(favorite)
    _save_manifest(asset_dir, manifest)
    return manifest


def export_asset_to_folder(asset_id: str, dest_folder: Path, engine_preset: str = "raw", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    asset_dir, manifest = _load_manifest(asset_id, output_root)
    return export_with_engine_preset(asset_dir, manifest, dest_folder, engine_preset=engine_preset)


def export_asset_to_game(asset_id: str, game_dir: Path = DEFAULT_GAME_DIR, subfolder_override: Optional[str] = None, output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    target = Path(game_dir) / subfolder_override if subfolder_override else Path(game_dir)
    return export_asset_to_folder(asset_id, target, output_root=output_root)


def run_custom_code(code: str, name: str = "custom_asset", use_blender: bool = False, project_id: str = "default", output_root: Path = OUTPUT_DIR) -> Dict[str, Any]:
    t0 = time.perf_counter()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    slug = "".join(c if c.isalnum() or c == "_" else "_" for c in name.lower()).strip("_") or "custom"
    asset_id = f"{stamp}_{slug}_code"
    asset_dir = output_root / asset_id
    asset_dir.mkdir(parents=True, exist_ok=True)

    if use_blender:
        res = run_blender_script(code, asset_dir, slug)
        cat = "model_3d"
    else:
        res = _execute_asset_code(code, "auto", slug, 512, 0, False, asset_dir)
        cat = res["category"]

    manifest = {
        "id": asset_id,
        "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "engine": "blender_code" if use_blender else "custom_code",
        "spec": {"prompt": f"[Custom Code] {name}", "category": cat, "archetype": "custom_code", "filename_slug": slug, "resolution": 512, "seed": 0},
        "files": res["files"],
        "preview_file": res["preview_name"],
        "stats": res.get("stats", {}),
        "generated_code": code,
        "rig": None,
        "animations": [],
        "tags": [cat, "custom_code"],
        "favorite": False,
    }
    _save_manifest(asset_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------
# QA feedback for the local-AI retry loop
# ---------------------------------------------------------------------------
class _QARetry(Exception):
    """AI code ran, but the asset failed a hard QA check; carries the feedback for the next attempt."""


def _snapshot_dir(src: Path, dst: Path) -> None:
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)


def _qa_retry_feedback(spec: AssetSpec, asset_dir: Path, rel_files: Dict[str, Any]) -> str:
    """Return retry feedback for hard failures only (wrong scale by a wide margin, empty mesh).
    Pivot and metallic are fixed by the generator itself, so they never cost an AI retry."""
    try:
        from .asset_qa import qa_glb
        glb = (rel_files or {}).get("glb")
        if not glb or not (asset_dir / glb).exists():
            return ""
        q = qa_glb(asset_dir / glb, spec.archetype, spec.prompt)
        hard = [i for i in q.get("issues", []) if i.startswith("scale:") or i.startswith("empty mesh")]
        if not hard:
            return ""
        size = q.get("metrics", {}).get("size_m")
        return ("Your code ran, but the built asset failed game-readiness QA: " + "; ".join(hard)
                + f". Measured size (x, y, z metres): {size}. Build it at real-world scale in metres "
                  "(pistol ~0.2, rifle ~1.0, human 1.8, car 4.4 long, house 6-8 wide) and return the full corrected code.")
    except Exception:
        return ""
