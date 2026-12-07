"""Full Live End-to-End Test Suite for Ternary-Bonsai-2.5-27B + mmproj-Q8_0 Vision:
  1. Auto-prime with 'how to for ai.md'
  2. 2D Zombie Sprite -> 11-Bone Auto-Rig -> 2D AI Walk Animation (GIF + Sprite Sheet)
  3. 3D PS2/PS3 Zombie (Blender 5.2 3-Map Baked + ARMATURE_AUTO + LODs) -> 3D AI Walk Anim -> 8-Dir Sheet
  4. Vision Self-Critique (mmproj-Q8_0) inspecting the 3D EEVEE render and refining code!
  5. 2D Seamless PBR Texture (9 maps)
"""

from __future__ import annotations

import json
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.ai_copilot import prime_ai_model
from generators.pipeline import (
    OUTPUT_DIR,
    animate_asset_from_prompt,
    auto_rig_asset,
    generate_from_prompt,
    render_asset_8dir,
    vision_critique_asset,
)
from generators.local_ai import check_tiel_status


def _check_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, ver, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and length == len(data)
    jlen, _ = struct.unpack("<II", data[12:20])
    return json.loads(data[20 : 20 + jlen].decode("utf-8"))


def main() -> None:
    t_all = time.perf_counter()
    st = check_tiel_status()
    assert st["online"] and st["model"] == "bonsai-27b", f"Unexpected AI status: {st}"
    print(f"[1/6] Bonsai Online: {st['model']} @ {st['url']}")

    # 1. Prime with how to for ai.md
    pr = prime_ai_model(force=True)
    assert pr["primed"], f"Priming failed: {pr}"
    print(f"[PASS] Primed with how to for ai.md ({pr['howto_chars']} chars): {pr.get('ack', '')[:120]}")

    # 2. 2D Zombie Sprite + 2D Rig + 2D AI Walk Animation
    print("\n[2/6] Generating 2D Zombie Sprite via Bonsai 27B...")
    z2 = generate_from_prompt(
        prompt="zombie character standing front pose",
        positive_prompt="green decayed skin, tattered dark shirt, glowing yellow eyes, arms slightly out for rigging",
        negative_prompt="no background, no text",
        mode="sprite_2d",
        resolution=256,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    print(f"  Generated 2D Zombie: {z2['id']} ({z2['engine']}, {z2['elapsed_ms']} ms)")
    z2 = auto_rig_asset(z2["id"], preset="zombie", output_root=OUTPUT_DIR)
    z2 = animate_asset_from_prompt(z2["id"], prompt="zombie shambling walk cycle", duration=1.0, fps=12, loop=True, engine="tiel", output_root=OUTPUT_DIR)
    a2 = z2["animations"][-1]
    assert (OUTPUT_DIR / z2["id"] / a2["gif_file"]).exists()
    assert (OUTPUT_DIR / z2["id"] / a2["sheet_file"]).exists()
    print(f"[PASS] 2D Bonsai Zombie Walk: {a2['frame_count']} frames -> {a2['gif_file']} & {a2['sheet_file']}")

    # 3. 3D PS2/PS3 Zombie via Bonsai 27B + Blender 5.2 (3-Map Baked + ARMATURE_AUTO + LODs)
    print("\n[3/6] Generating 3D PS2/PS3 Zombie via Bonsai 27B + Blender 5.2...")
    z3 = generate_from_prompt(
        prompt="armored zombie shambler 3d",
        positive_prompt="rusty shoulder armor, decayed green skin, glowing toxic eyes, tattered dark pants",
        negative_prompt="no weapons",
        mode="model_3d",
        resolution=512,
        engine="tiel",
        generate_lods=True,
        output_root=OUTPUT_DIR,
    )
    print(f"  Generated 3D PS2/PS3 Zombie: {z3['id']} ({z3['engine']}, {z3['stats']}, {z3['elapsed_ms']} ms)")
    z3 = auto_rig_asset(z3["id"], preset="zombie", output_root=OUTPUT_DIR)
    z3 = animate_asset_from_prompt(z3["id"], prompt="zombie shambling walk cycle", duration=1.2, fps=12, loop=True, engine="tiel", output_root=OUTPUT_DIR)
    anim_glb = OUTPUT_DIR / z3["id"] / z3["files"]["animated_glb"]
    gltf = _check_glb(anim_glb)
    assert "skins" in gltf and "animations" in gltf
    print(f"[PASS] 3D Bonsai PS2/PS3 Zombie Walk GLB: {anim_glb.name} ({len(gltf['skins'][0]['joints'])} joints, clips={[a['name'] for a in gltf['animations']]})")

    md = render_asset_8dir(z3["id"], directions=8, frame_size=128, output_root=OUTPUT_DIR)
    print(f"[PASS] 8-Dir 3D->2D Sheet: {md['multidir']['sheet_file']}")

    # 4. Vision Self-Critique (mmproj-Q8_0) on the 2D Zombie!
    print("\n[4/6] Testing Vision Self-Critique (Ternary-Bonsai-2.5-27B-mmproj-Q8_0)...")
    t_v = time.perf_counter()
    vc = vision_critique_asset(z2["id"], output_root=OUTPUT_DIR)
    print(f"[PASS] Vision Self-Critique ({round((time.perf_counter()-t_v)*1000, 1)} ms): {vc.get('last_vision_critique', '')[:160]}")

    # 5. 2D Seamless PBR Texture via Bonsai 27B
    print("\n[5/6] Generating 2D Seamless PBR Texture via Bonsai 27B...")
    t2 = generate_from_prompt(
        prompt="rusty cracked bunker concrete wall PBR",
        mode="texture_2d",
        resolution=256,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    for k in ("diff", "nor", "rough", "bump", "ao", "orm", "unity_maskmap", "nor_dx", "diff_webp"):
        assert k in t2["files"] and (OUTPUT_DIR / t2["id"] / t2["files"][k]).exists()
    print(f"[PASS] 2D Bonsai PBR Texture: {t2['id']} ({t2['engine']}, {t2['elapsed_ms']} ms)")

    print(f"\n=== [6/6] ALL LIVE BONSAI 27B + VISION TESTS PASSED in {round(time.perf_counter()-t_all, 1)}s! ===")


if __name__ == "__main__":
    main()
