"""Automated verification suite for CodeForge Studio (Generation + 2D/3D Rigging + Animation + Tiel-Coder)."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.pipeline import (
    animate_asset_from_prompt,
    auto_rig_asset,
    generate_from_prompt,
    run_custom_code,
)
from generators.local_ai import check_tiel_status


def _verify_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, version, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67, f"Bad GLB magic: {hex(magic)}"
    assert version == 2, f"Bad GLB version: {version}"
    assert length == len(data), f"GLB length mismatch: {length} != {len(data)}"
    jlen, jtype = struct.unpack("<II", data[12:20])
    assert jtype == 0x4E4F534A
    gltf = json.loads(data[20 : 20 + jlen].decode("utf-8"))
    assert gltf["asset"]["version"] == "2.0"
    assert len(gltf["meshes"][0]["primitives"]) >= 1
    return gltf


def run_all() -> None:
    # 0. Check Tiel-Coder launcher discovery
    st = check_tiel_status()
    assert st["launcher_exists"] is True, "Expected Tiel-Coder launcher to exist!"
    print(f"[PASS] Tiel-Coder status check: online={st['online']}, launcher_exists={st['launcher_exists']}")

    with tempfile.TemporaryDirectory() as tmp:
        out_root = Path(tmp)

        # 1. 2D PBR Texture test
        m_tex = generate_from_prompt(
            "rusty bloody industrial metal floor plate PBR 256",
            output_root=out_root,
        )
        assert m_tex["spec"]["category"] == "texture_2d"
        for k in ("diff", "nor", "rough", "bump", "ao"):
            p = out_root / m_tex["id"] / m_tex["files"][k]
            assert p.exists()
            with Image.open(p) as im:
                assert im.size == (256, 256)
        print(f"[PASS] 2D PBR Texture: {m_tex['id']} ({m_tex['elapsed_ms']} ms)")

        # 2. 2D Sprite + Auto-Rig + Prompt Animation (GIF + Sprite Sheet)
        m_spr = generate_from_prompt("pixel art skull icon 64x64", output_root=out_root)
        m_spr = auto_rig_asset(m_spr["id"], preset="humanoid", output_root=out_root)
        assert len(m_spr["rig"]["bones"]) == 11
        m_spr = animate_asset_from_prompt(
            m_spr["id"], "idle breathing sway", duration=0.8, fps=10, output_root=out_root
        )
        anim2d = m_spr["animations"][0]
        gif_p = out_root / m_spr["id"] / anim2d["gif_file"]
        sheet_p = out_root / m_spr["id"] / anim2d["sheet_file"]
        assert gif_p.exists() and gif_p.stat().st_size > 200
        with Image.open(sheet_p) as sim:
            assert sim.size == (64 * anim2d["frame_count"], 64)
        print(f"[PASS] 2D Rig + Animate: {anim2d['frame_count']} frames -> {anim2d['gif_file']} & {anim2d['sheet_file']}")

        # 3. 3D Zombie + Auto-Rig + Multi-Clip Animated GLB (walk + attack)
        m_z = generate_from_prompt("heavy toxic zombie brute 3d", output_root=out_root)
        m_z = auto_rig_asset(m_z["id"], preset="zombie", output_root=out_root)
        assert len(m_z["rig"]["bones"]) == 36  # 36-bone humanoid: spine, neck, arms, hands, 10 finger bones per hand, legs, feet
        m_z = animate_asset_from_prompt(m_z["id"], "zombie shambling walk cycle", duration=1.0, fps=12, output_root=out_root)
        m_z = animate_asset_from_prompt(m_z["id"], "heavy melee slash attack", duration=0.8, fps=12, output_root=out_root)

        anim_glb = out_root / m_z["id"] / m_z["files"]["animated_glb"]
        gltf = _verify_glb(anim_glb)
        assert "skins" in gltf and len(gltf["skins"]) == 1
        assert "JOINTS_0" in gltf["meshes"][0]["primitives"][0]["attributes"]
        assert "WEIGHTS_0" in gltf["meshes"][0]["primitives"][0]["attributes"]
        assert "animations" in gltf and len(gltf["animations"]) == 2
        clip_names = [a["name"] for a in gltf["animations"]]
        print(f"[PASS] 3D Rigged & Multi-Clip Animated GLB: {len(gltf['skins'][0]['joints'])} joints, clips={clip_names}")

        # 4. Custom Code 3D + 2D
        c3 = run_custom_code(
            'm = mb.add_material("gold", (220, 180, 60), metallic=0.9, roughness=0.2)\n'
            'mb.add_box((1, 1, 1), m, pos=(0, 0.5, 0))\n',
            name="gold_cube",
            output_root=out_root,
        )
        _verify_glb(out_root / c3["id"] / c3["files"]["glb"])
        print(f"[PASS] Custom Code 3D: {c3['id']}")

    print("\nALL FULL-STUDIO TESTS PASSED!")


if __name__ == "__main__":
    run_all()
