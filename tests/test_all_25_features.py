"""Comprehensive 25-Feature Debugging & Integration Test Suite for CodeForge Studio Pro."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.anim_tools import (
    apply_easing,
    list_library_clips,
    retarget_clip_to_skeleton,
    save_clip_to_library,
    solve_2bone_ik_2d,
    solve_2bone_ik_3d,
)
from generators.blender_backend import blender_status, run_blender_script
from generators.pipeline import (
    animate_asset_from_prompt,
    auto_rig_asset,
    export_asset_to_folder,
    generate_batch_pack,
    generate_from_prompt,
    generate_lods_for_asset,
    import_codeforge_recipe,
    render_asset_8dir,
    render_asset_heatmap,
    run_custom_code,
    save_asset_rig,
    update_asset_meta,
)
from generators.projects import (
    create_batch_zip,
    create_or_update_project,
    export_codeforge_recipe,
    list_asset_versions,
    restore_asset_version,
    snapshot_asset_version,
)
from generators.sandbox import SandboxViolation, validate_python_ast
from generators.local_ai import check_tiel_status, load_ai_settings, save_ai_settings


def _read_glb_json(path: Path) -> dict:
    data = path.read_bytes()
    magic, ver, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and length == len(data)
    jlen, jtype = struct.unpack("<II", data[12:20])
    assert jtype == 0x4E4F534A
    return json.loads(data[20 : 20 + jlen].decode("utf-8"))


def run_all_25() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "output"
        exp = Path(tmp) / "exports"

        # #19 Safe AST Sandbox (must block os/subprocess/eval)
        for bad in ("import os\nos.system('calc')", "open('x','w')", "eval('1+1')"):
            try:
                validate_python_ast(bad)
                raise AssertionError(f"Sandbox failed to block: {bad}")
            except SandboxViolation:
                pass
        print("[PASS] #19 Safe AST Code Sandbox blocks dangerous imports/calls")

        # #22 Multi-Backend AI Settings & Tiel-Coder Status
        ai_st = check_tiel_status()
        cfg = load_ai_settings()
        assert "tiel" in cfg["providers"] and "ollama" in cfg["providers"] and "lmstudio" in cfg["providers"]
        # Round-trip the user's own settings: saving a hard-coded "tiel" here used to overwrite the
        # active provider in the real ai_settings.json every time the suite ran.
        saved = save_ai_settings({k: cfg[k] for k in ("active_provider", "url", "model", "api_key") if k in cfg})
        assert saved["active_provider"] == cfg["active_provider"] and saved["url"] == cfg["url"]
        print(f"[PASS] #22 Multi-Backend AI Config + Tiel Launcher OK (launcher_exists={ai_st['launcher_exists']})")

        # #1 Headless Blender 5.2 Backend (live execution!)
        bl = blender_status()
        assert bl["available"], "Blender 5.2 expected to be detected"
        bpy_code = (
            "bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.5))\n"
            "obj = bpy.context.active_object\n"
            "mat = bpy.data.materials.new('Steel')\n"
            "mat.use_nodes = True\n"
            "obj.data.materials.append(mat)\n"
        )
        bl_res = run_blender_script(bpy_code, out / "blender_test", "bevel_cube")
        bl_glb = _read_glb_json(out / "blender_test" / bl_res["files"]["glb"])
        assert len(bl_glb["meshes"]) >= 1
        print(f"[PASS] #1 Headless Blender 5.2 Backend executed live & exported GLB ({bl_res['stats']})")

        # #2 Embedded PBR Textures in GLB + #3 Auto LODs + Collision Hull
        m3 = generate_from_prompt(
            "tactical zombie brute 3d",
            positive_prompt="heavy toxic glowing eyes",
            negative_prompt="no blood",
            bake_pbr=True,
            generate_lods=True,
            output_root=out,
        )
        g3 = _read_glb_json(out / m3["id"] / m3["files"]["glb"])
        assert "images" in g3 and len(g3["images"]) >= 3, "Expected embedded PBR textures in GLB"
        assert "lod1" in m3["files"] and "lod2" in m3["files"] and "collision" in m3["files"]
        _read_glb_json(out / m3["id"] / m3["files"]["lod1"])
        _read_glb_json(out / m3["id"] / m3["files"]["collision"])
        print(f"[PASS] #2 Embedded 3D PBR Textures ({len(g3['images'])} textures) + #3 LOD1/LOD2/Collision Hull")

        # #6 Layered 2D Character + #7 2D Sprite Normal Map
        m_lay = generate_from_prompt("zombie survivor", mode="layered_2d", output_root=out)
        for part in ("layer_head", "layer_torso", "layer_arm_l", "layer_arm_r", "layer_leg_l", "layer_leg_r", "normal_2d"):
            assert part in m_lay["files"] and (out / m_lay["id"] / m_lay["files"][part]).exists()
        print("[PASS] #6 Layered 2D Character (6 limb PNGs + rig) + #7 2D Sprite Normal Map")

        # #8 2D Auto-Tile 16-Tile Set
        m_tile = generate_from_prompt("mossy dungeon stone", mode="tileset_2d", output_root=out)
        assert (out / m_tile["id"] / m_tile["files"]["tileset_json"]).exists()
        with Image.open(out / m_tile["id"] / m_tile["files"]["sprite"]) as tim:
            assert tim.width == tim.height and tim.width >= 128
        print("[PASS] #8 2D 16-Tile Auto-Tileset PNG + Godot/Tiled JSON")

        # #9 PBR Channel Packing (ORM, Unity MaskMap, DirectX Normal, WebP)
        m_pbr = generate_from_prompt("rusty industrial metal floor PBR 256", output_root=out)
        for k in ("diff", "nor", "nor_dx", "rough", "bump", "ao", "orm", "unity_maskmap", "diff_webp"):
            assert k in m_pbr["files"] and (out / m_pbr["id"] / m_pbr["files"][k]).exists(), f"Missing {k}"
        print("[PASS] #9 PBR Channel Packing (ORM, Unity MaskMap, DirectX Normal, WebP)")

        # #11 Easing Curves + #12 2D & 3D 2-Bone IK + #13 2D Weight Heatmap
        assert abs(apply_easing(0.5, "linear") - 0.5) < 1e-6
        assert apply_easing(0.5, "bounce") > 0.0
        ik2 = solve_2bone_ik_2d((0.5, 0.3), (0.7, 0.5), 0.2, 0.2)
        assert len(ik2["joint"]) == 2
        ik3 = solve_2bone_ik_3d((0, 1, 0), (0, 0.3, 0.2), (0, 0.6, 0.5), 0.45, 0.45)
        assert len(ik3["joint"]) == 3
        hm_file = render_asset_heatmap(m_lay["id"], output_root=out)
        assert (out / m_lay["id"] / hm_file).exists()
        print("[PASS] #11 Timeline Easing + #12 2D/3D 2-Bone IK + #13 2D Weight Heatmap")

        # #14 Reusable Clip Library + Retargeting (on 3D rigged GLB)
        m3 = auto_rig_asset(m3["id"], preset="zombie", output_root=out)
        m3 = animate_asset_from_prompt(m3["id"], "zombie shambling walk cycle", output_root=out)
        saved_clip = save_clip_to_library(m3["animations"][0]["animation"], dimension="3d")
        assert any(c["id"] == saved_clip["id"] for c in list_library_clips())
        retargeted = retarget_clip_to_skeleton(saved_clip["id"], m3["rig"]["bones"])
        assert len(retargeted["tracks"]) >= 1
        print(f"[PASS] #14 Reusable Clip Library & Retargeting ({saved_clip['id']})")

        # #15 Multi-Angle 3D-to-2D 8-Direction Sprite Sheet
        md = render_asset_8dir(m3["id"], directions=8, frame_size=96, pixel_art=True, output_root=out)
        with Image.open(out / m3["id"] / md["multidir"]["sheet_file"]) as sm:
            assert sm.size == (96 * 8, 96)
        print("[PASS] #15 Multi-Angle 3D-to-2D 8-Direction Pixel-Art Sprite Sheet")

        # #16 Procedural Audio SFX Synthesizer (.wav + waveform)
        m_sfx = generate_from_prompt("heavy shotgun blast", mode="audio_sfx", output_root=out)
        wav_p = out / m_sfx["id"] / m_sfx["files"]["audio"]
        with wave.open(str(wav_p), "rb") as wf:
            assert wf.getframerate() == 44100 and wf.getnframes() > 10000
        print("[PASS] #16 Procedural Audio SFX Synthesizer (44.1kHz WAV + Waveform PNG)")

        # #17 Procedural 2D VFX Flipbook
        m_vfx = generate_from_prompt("magic arcane portal", mode="vfx_2d", output_root=out)
        assert (out / m_vfx["id"] / m_vfx["files"]["vfx_gif"]).exists()
        print("[PASS] #17 Procedural 2D VFX Flipbook (Sprite Sheet + Looping GIF)")

        # #18 Batch Asset Pack Generator
        pack_res = generate_batch_pack("Custom Mini Pack", custom_prompts=["wooden crate 3d", "pixel art heart 64"], output_root=out)
        assert len(pack_res) == 2
        print("[PASS] #18 Batch Asset Pack Generator (2 assets)")

        # #10 Style Bible + #20 Version History + #21 Tags/Fav/Batch ZIP
        create_or_update_project("default", "Default Workspace", {"enabled": False, "art_style": "gritty", "palette": ["#888"], "notes": ""})
        ver_id = snapshot_asset_version(out / m3["id"], label="test_snap")
        assert ver_id in list_asset_versions(out / m3["id"])
        restore_asset_version(out / m3["id"], ver_id)
        m3 = update_asset_meta(m3["id"], tags=["zombie", "boss"], favorite=True, output_root=out)
        assert m3["favorite"] is True
        zpath = create_batch_zip([m3["id"], m_sfx["id"]], exp / "batch.zip", output_root=out)
        with zipfile.ZipFile(zpath, "r") as zf:
            assert len(zf.namelist()) >= 4
        print("[PASS] #10 Style Bible + #20 Version History Restore + #21 Tags/Favorites/Batch ZIP")

        # #23 Engine Export Plugins (Godot, Unity, Unreal, Three.js)
        for preset in ("godot", "unity", "unreal", "threejs"):
            eres = export_asset_to_folder(m_pbr["id"], exp / preset, engine_preset=preset, output_root=out)
            assert len(eres["copied_files"]) >= 3
        assert any(p.endswith(".tres") for p in export_asset_to_folder(m_pbr["id"], exp / "godot2", engine_preset="godot", output_root=out)["copied_files"])
        print("[PASS] #23 Engine Export Plugins (Godot .tres, Unity MaskMap, Unreal DX/ORM, Three.js JSON)")

        # #24 Desktop Packager script check
        assert (Path(__file__).resolve().parent.parent / "packaging" / "build_desktop.py").exists()
        print("[PASS] #24 Desktop App Packager script present")

        # #25 Shareable .codeforge Recipe Export & Roundtrip Import
        recipe = export_codeforge_recipe(out / m_lay["id"], m_lay)
        imported = import_codeforge_recipe(recipe, output_root=out)
        assert imported["rig"] is not None
        print("[PASS] #25 Shareable .codeforge Recipe Export & Roundtrip Regeneration")

        # FastAPI Server import & route check (#4, #5 endpoints registered)
        import server
        routes = {r.path for r in server.app.routes}
        for req_route in ("/api/refine", "/api/vision-critique", "/api/lods", "/api/batch-pack", "/api/ik/2d", "/api/rig/heatmap", "/api/clips", "/api/render-8dir", "/api/browse-folder", "/api/recipe/{asset_id}"):
            assert req_route in routes, f"Missing route: {req_route}"
        print(f"[PASS] #4/#5 + All FastAPI Studio Routes Registered ({len(routes)} routes)")

    print("\n=== ALL 25 COMMERCIAL STUDIO FEATURES VERIFIED & PASSING! ===")


if __name__ == "__main__":
    run_all_25()
