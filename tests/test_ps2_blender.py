"""Live Blender 5.2 Verification Suite for all 6 PS2/Early-PS3 High-Detail Pipeline Upgrades."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.pipeline import OUTPUT_DIR, generate_from_prompt


def _read_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, ver, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and length == len(data)
    jlen, _ = struct.unpack("<II", data[12:20])
    return json.loads(data[20 : 20 + jlen].decode("utf-8"))


def main() -> None:
    # 1. PS2 Organic Zombie (Skin + Subsurf + Displace + Decimate + Cycles AO Bake + ARMATURE_AUTO + Walk Action + EEVEE Preview)
    print("[1/3] Building PS2 Organic Rigged & Animated Zombie in Blender 5.2...")
    mz = generate_from_prompt(
        prompt="ps2 zombie shambler",
        positive_prompt="heavy bloody toxic green decayed skin, dark tattered clothes",
        mode="model_3d",
        resolution=512,
        engine="ps2_blender",
        ps2_retro=True,
        generate_lods=True,
        output_root=OUTPUT_DIR,
    )
    glb_z = OUTPUT_DIR / mz["id"] / mz["files"]["glb"]
    gz = _read_glb(glb_z)
    assert "images" in gz and len(gz["images"]) >= 1, "Expected baked PS2 albedo texture inside GLB!"
    assert "skins" in gz and len(gz["skins"]) >= 1, "Expected Blender ARMATURE_AUTO skin inside GLB!"
    assert "animations" in gz and len(gz["animations"]) >= 1, "Expected baked walk cycle animation inside GLB!"
    prev_z = OUTPUT_DIR / mz["id"] / mz["files"]["preview"]
    with Image.open(prev_z) as im:
        assert im.size == (512, 512)
    print(f"[PASS] PS2 Zombie: {mz['id']} | {mz['stats']} | images={len(gz['images'])} skins={len(gz['skins'])} anims={len(gz['animations'])} ({mz['elapsed_ms']} ms)")

    # 2. PS2 Beveled Tactical Shotgun (with AO + Edge-Wear Gunmetal Bake)
    print("[2/3] Building PS2 Tactical Shotgun in Blender 5.2...")
    mg = generate_from_prompt(
        prompt="ps2 tactical scoped shotgun",
        positive_prompt="weathered gunmetal steel, dark wood stock",
        mode="model_3d",
        resolution=512,
        engine="ps2_blender",
        ps2_retro=True,
        output_root=OUTPUT_DIR,
    )
    gg = _read_glb(OUTPUT_DIR / mg["id"] / mg["files"]["glb"])
    assert "images" in gg and len(gg["images"]) >= 1
    print(f"[PASS] PS2 Shotgun: {mg['id']} | {mg['stats']} | images={len(gg['images'])} ({mg['elapsed_ms']} ms)")

    # 3. PS2 Explosive Oil Barrel (with AO + Edge-Wear Bake)
    print("[3/3] Building PS2 Explosive Oil Barrel in Blender 5.2...")
    mb = generate_from_prompt(
        prompt="explosive red hazard oil barrel",
        mode="model_3d",
        resolution=512,
        engine="ps2_blender",
        ps2_retro=True,
        output_root=OUTPUT_DIR,
    )
    gb = _read_glb(OUTPUT_DIR / mb["id"] / mb["files"]["glb"])
    assert "images" in gb and len(gb["images"]) >= 1
    print(f"[PASS] PS2 Oil Barrel: {mb['id']} | {mb['stats']} | images={len(gb['images'])} ({mb['elapsed_ms']} ms)")

    print("\n=== ALL PS2/PS3 BLENDER 5.2 PIPELINE TESTS PASSED! ===")


if __name__ == "__main__":
    main()
