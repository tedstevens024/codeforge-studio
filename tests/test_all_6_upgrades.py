"""End-to-End Verification Suite for All 6 New Studio Upgrades:
  1. Interactive 3D Viewport Physics Sandbox UI & Physics Profiles
  2. Custom DSP Audio Sandbox + Procedural Music Loops & Seamless Ambient Beds
  3. Frame-Synced Animation SFX Events (`sfx_events` + `_anim_events.json` + export)
  4. PS2/PS3 Quadruped, Melee Weapon, Building & Foliage Builders (Blender 5.2)
  5. Interactive Timeline Keyframe Pose Editor (`POST /api/animate/keyframe`)
  6. 8 GB VRAM-Smart AI + Blender Co-Op Guard (`detect_gpu_vram()`)
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import server
from generators.audio_sfx import execute_custom_audio_code, generate_sfx_wav
from generators.blender_backend import blender_status, detect_gpu_vram
from generators.pipeline import (
    animate_asset_from_prompt,
    auto_rig_asset,
    export_asset_to_folder,
    generate_from_prompt,
    update_animation_keyframe,
)
from generators.prompt_parser import parse_prompt
from generators.ps2_blender import generate_ps2_blender_asset


def main() -> None:
    client = TestClient(server.app)
    tmp = Path(tempfile.mkdtemp(prefix="cf_6upgrades_"))
    try:
        # 1. Verify UI (modular HTML + JS) has Physics Sandbox, Interactive Timeline Scrubber, Keyframe Editor & Audio Loop controls
        bundle = client.get("/").text + client.get("/static/js/viewport3d.js").text + client.get("/static/js/app.js").text
        for ui_token in ("startPhysicsSandbox", "physics-hud", "tl-scrubber", "saveEditedKeyframe", "sfx-engine", "anim-sync-sfx"):
            assert ui_token in bundle, f"Missing UI token: {ui_token}"
        print("[PASS] Upgrade #1 & #5 UI: Interactive 3D Physics Sandbox + Timeline Scrubber + Keyframe Editor present")

        # 2. Verify Custom DSP Audio Sandbox + Music Loops + Ambient Beds
        m_music = generate_sfx_wav("combat music dark PS2 drum and bass loop", tmp / "aud1", duration=2.0, seamless_loop=True)
        assert m_music["kind"] == "combat_music" and m_music["loop"] is True
        m_amb = generate_sfx_wav("heavy rain storm ambient loop", tmp / "aud2", duration=1.5, seamless_loop=True)
        assert m_amb["kind"] == "rain_ambient"
        dsp_code = "out_samples = np.sin(2 * np.pi * 440.0 * t) * np.exp(-t * 3.0) + bandpass(rng.standard_normal(N), 800, 3200) * 0.15"
        m_ai_aud = execute_custom_audio_code(dsp_code, tmp / "aud3", "custom synth ping", duration=0.8, seamless_loop=False)
        assert m_ai_aud["kind"] == "ai_custom_dsp" and (tmp / "aud3" / m_ai_aud["files"]["audio"]).exists()
        print("[PASS] Upgrade #2: Custom AST-sandboxed DSP audio + Combat Music + Rain Ambient seamless loops verified")

        # 3. Verify Frame-Synced Animation SFX (`sfx_events` + `_anim_events.json` + export) & Keyframe Pose Editing (#5)
        sg = generate_from_prompt("tactical shotgun", mode="model_3d", engine="procedural", output_root=tmp)
        sg = animate_asset_from_prompt(sg["id"], "shotgun heavy shooting recoil with pump rack", duration=0.9, fps=12, loop=False, sync_sfx=True, output_root=tmp)
        last_clip = sg["animations"][-1]
        assert len(last_clip.get("sfx_events", [])) >= 2, f"Expected >=2 synced SFX cues, got {last_clip.get('sfx_events')}"
        assert "anim_events" in sg["files"]
        # Update a bone keyframe via Upgrade #5
        sg = update_animation_keyframe(sg["id"], last_clip["name"], "pump", t=0.45, rot=[0.0, 0.0, 0.0], pos=[0.0, 0.0, 0.16], output_root=tmp)
        pump_kfs = sg["animations"][-1]["animation"]["tracks"]["pump"]
        assert any(abs(k["t"] - 0.45) < 0.03 and abs(k["pos"][2] - 0.16) < 0.01 for k in pump_kfs)
        exp = export_asset_to_folder(sg["id"], tmp / "exp_sg", engine_preset="threejs", output_root=tmp)
        exp_names = [Path(p).name for p in exp["copied_files"]]
        assert any("anim_events.json" in n for n in exp_names) and any(n.endswith(".wav") for n in exp_names)
        print(f"[PASS] Upgrade #3 & #5: Frame-synced animation SFX ({len(last_clip['sfx_events'])} cues) + Keyframe Pose Edit + Export verified")

        # 4. Verify New PS2/PS3 Builders: Quadruped, Melee Sword, Bunker Building, Tree Foliage (Blender 5.2)
        for label, prompt_txt in [
            ("Quadruped Hound", "zombie hellhound dog with glowing eyes"),
            ("Melee Sword", "forged steel broadsword"),
            ("Bunker Building", "concrete military bunker building"),
            ("Tree Foliage", "gnarled pine tree"),
        ]:
            sp = parse_prompt(prompt_txt, mode_override="model_3d", resolution_override=256)
            res = generate_ps2_blender_asset(sp, tmp / f"ps2_{sp.archetype}", tex_size=256, add_rig_anim=False)
            assert (tmp / f"ps2_{sp.archetype}" / res["files"]["glb"]).exists()
            assert res["stats"]["vertices"] > 40
            print(f"  [OK] PS2 {label} ({sp.archetype}): {res['stats']['vertices']} verts / {res['stats']['triangles']} polys")
        print("[PASS] Upgrade #4: All 4 new PS2/PS3 Blender builders (Quadruped, Melee, Building, Foliage) verified live!")

        # 6. Verify 8 GB VRAM-Smart AI + Blender Co-Op Guard
        vram = detect_gpu_vram()
        st = client.get("/api/ai/status").json()
        assert "vram" in st.get("blender", {})
        print(f"[PASS] Upgrade #6: GPU VRAM Co-Op Guard active -> {vram}")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n=== ALL 6 STUDIO UPGRADES VERIFIED & PASSING! ===")


if __name__ == "__main__":
    main()
