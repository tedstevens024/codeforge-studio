"""Full Live End-to-End Verification using the user's running Tiel-Coder-35B-A3B model:
  1. Auto-primes Tiel-Coder with 'how to for ai.md'
  2. Generates a 2D Zombie Sprite via Tiel-Coder 35B -> Auto-Rigs -> Animates walking via Tiel-Coder 35B (GIF + Sprite Sheet)
  3. Generates a 3D Zombie via Tiel-Coder 35B (with PBR Bake + LODs) -> Auto-Rigs -> Animates walking via Tiel-Coder 35B (_animated.glb) + 8-Dir Sheet
  4. Generates a 2D Seamless PBR Texture via Tiel-Coder 35B
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.ai_copilot import prime_ai_model
from generators.pipeline import (
    OUTPUT_DIR,
    animate_asset_from_prompt,
    auto_rig_asset,
    generate_from_prompt,
    render_asset_8dir,
)
from generators.local_ai import check_tiel_status


def _check_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, ver, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and length == len(data)
    jlen, _ = struct.unpack("<II", data[12:20])
    return json.loads(data[20 : 20 + jlen].decode("utf-8"))


def main() -> None:
    st = check_tiel_status()
    assert st["online"], f"Tiel-Coder is offline: {st}"
    print(f"[1/5] Tiel-Coder Online: {st['model']} @ {st['url']}")

    # 1. Prime with 'how to for ai.md'
    pr = prime_ai_model(force=True)
    assert pr["primed"], f"Priming failed: {pr}"
    print(f"[PASS] Primed with how to for ai.md ({pr['howto_chars']} chars): {pr.get('ack', '')[:120]}")

    # 2. Live 2D Zombie Sprite + 2D Rig + 2D Walk Animation via Tiel-Coder 35B
    print("\n[2/5] Generating 2D Zombie Sprite via Tiel-Coder 35B...")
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
    print(f"  Auto-rigged 2D Zombie: {len(z2['rig']['bones'])} bones")
    z2 = animate_asset_from_prompt(
        z2["id"],
        prompt="zombie shambling walk cycle",
        duration=1.0,
        fps=12,
        loop=True,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    a2 = z2["animations"][-1]
    assert (OUTPUT_DIR / z2["id"] / a2["gif_file"]).exists()
    assert (OUTPUT_DIR / z2["id"] / a2["sheet_file"]).exists()
    print(f"[PASS] 2D AI Zombie Walk Animation: {a2['frame_count']} frames -> {a2['gif_file']} & {a2['sheet_file']}")

    # 3. Live 3D Zombie + PBR + LODs + 3D Rig + 3D Walk Animation via Tiel-Coder 35B
    print("\n[3/5] Generating 3D Zombie via Tiel-Coder 35B...")
    z3 = generate_from_prompt(
        prompt="zombie shambler 3d character",
        positive_prompt="hunched posture, outstretched arms, green rotten skin, glowing toxic eyes, tattered dark pants",
        negative_prompt="no weapons, no hat",
        mode="model_3d",
        engine="tiel",
        bake_pbr=True,
        generate_lods=True,
        output_root=OUTPUT_DIR,
    )
    print(f"  Generated 3D Zombie: {z3['id']} ({z3['engine']}, {z3['stats']}, {z3['elapsed_ms']} ms)")
    z3 = auto_rig_asset(z3["id"], preset="zombie", output_root=OUTPUT_DIR)
    print(f"  Auto-rigged 3D Zombie: {len(z3['rig']['bones'])} bones")
    z3 = animate_asset_from_prompt(
        z3["id"],
        prompt="zombie shambling walk cycle",
        duration=1.2,
        fps=12,
        loop=True,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    anim_glb = OUTPUT_DIR / z3["id"] / z3["files"]["animated_glb"]
    gltf = _check_glb(anim_glb)
    assert "skins" in gltf and "animations" in gltf and len(gltf["animations"]) >= 1
    print(f"[PASS] 3D AI Zombie Walk GLB: {anim_glb.name} ({len(gltf['skins'][0]['joints'])} joints, clips={[a['name'] for a in gltf['animations']]})")

    # 4. 8-Direction 3D-to-2D Sprite Sheet of the AI 3D Zombie
    md = render_asset_8dir(z3["id"], directions=8, frame_size=128, output_root=OUTPUT_DIR)
    print(f"[PASS] 8-Dir 3D->2D Sheet: {md['multidir']['sheet_file']}")

    # 5. Live 2D Seamless PBR Texture via Tiel-Coder 35B
    print("\n[4/5] Generating 2D Seamless PBR Texture via Tiel-Coder 35B...")
    t2 = generate_from_prompt(
        prompt="rusty cracked bunker concrete wall PBR",
        mode="texture_2d",
        resolution=256,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    for k in ("diff", "nor", "rough", "bump", "ao", "orm"):
        assert k in t2["files"] and (OUTPUT_DIR / t2["id"] / t2["files"][k]).exists()
    print(f"[PASS] 2D AI PBR Texture: {t2['id']} ({t2['engine']}, {t2['elapsed_ms']} ms)")

    print("\n=== [5/5] ALL LIVE TIEL-CODER 35B 2D & 3D RIGGING/ANIMATION TESTS PASSED! ===")


if __name__ == "__main__":
    main()
