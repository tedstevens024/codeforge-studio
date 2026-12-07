"""Live End-to-End Verification: Universal Animations (Shotgun Shoot/Reload, Car Driving/Drifting),
PS2 Vehicle Generation (Bonsai 27B + Blender 5.2), Game Physics Profiles, and Vehicle SFX.
"""

from __future__ import annotations

import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from generators.pipeline import (
    OUTPUT_DIR,
    animate_asset_from_prompt,
    auto_rig_asset,
    generate_from_prompt,
    generate_physics_for_asset,
)


def inspect_glb(glb_path: Path) -> dict:
    data = glb_path.read_bytes()
    jlen, _ = struct.unpack("<II", data[12:20])
    gltf = json.loads(data[20 : 20 + jlen].decode("utf-8"))
    return {
        "images": len(gltf.get("images", [])),
        "joints": len(gltf["skins"][0]["joints"]) if gltf.get("skins") else 0,
        "clips": [a.get("name") for a in gltf.get("animations", [])],
    }


def main() -> None:
    print("=== 1. SHOTGUN SHOOT + RELOAD ANIMATION + BALLISTICS PHYSICS (LIVE BONSAI 27B) ===")
    # Make a fresh shotgun instead of relying on an asset id from someone's output folder.
    shotgun_id = generate_from_prompt("weathered trench shotgun tactical", mode="model_3d", seed=5885, output_root=OUTPUT_DIR)["id"]
    m_sg = auto_rig_asset(shotgun_id, preset="weapon", output_root=OUTPUT_DIR)
    print("  Shotgun bones:", [b["name"] for b in m_sg["rig"]["bones"]])
    assert len(m_sg["rig"]["bones"]) == 6

    t0 = time.time()
    m_sg = animate_asset_from_prompt(
        shotgun_id,
        "shotgun heavy shooting recoil with pump rack",
        duration=0.9,
        fps=12,
        loop=False,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    print(f"  Bonsai Shoot Anim ({time.time()-t0:.2f}s):", m_sg["animations"][-1]["name"])

    t0 = time.time()
    m_sg = animate_asset_from_prompt(
        shotgun_id,
        "shotgun tactical reload tilt and pump",
        duration=1.4,
        fps=12,
        loop=False,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    print(f"  Bonsai Reload Anim ({time.time()-t0:.2f}s):", m_sg["animations"][-1]["name"])

    sg_info = inspect_glb(OUTPUT_DIR / shotgun_id / m_sg["files"]["animated_glb"])
    print("  Shotgun Animated GLB:", sg_info)
    assert sg_info["images"] >= 3, f"Expected >=3 baked PBR maps, got {sg_info['images']}"
    assert sg_info["joints"] == 6
    assert len(sg_info["clips"]) >= 2

    m_sg = generate_physics_for_asset(shotgun_id, "12-gauge combat shotgun heavy recoil", output_root=OUTPUT_DIR)
    assert m_sg["physics"]["physics_type"] == "weapon_ballistics"
    print("  Shotgun Physics OK:", m_sg["physics"]["physics_type"], "| recoil_impulse:", m_sg["physics"]["ballistics"]["recoil_impulse"])

    print("\n=== 2. PS2 CAR GENERATION + 5-BONE VEHICLE RIG + DRIVING/DRIFTING + PHYSICS (LIVE BONSAI 27B) ===")
    t0 = time.time()
    m_car = generate_from_prompt(
        prompt="gritty weathered PS2 muscle sports car with dark metallic paint and headlights",
        mode="model_3d",
        resolution=512,
        engine="tiel",
        bake_pbr=True,
        ps2_retro=True,
        output_root=OUTPUT_DIR,
    )
    car_id = m_car["id"]
    print(f"  PS2 Car Generated ({time.time()-t0:.2f}s): {car_id} | engine={m_car['engine']} | preview={m_car['preview_file']}")

    m_car = auto_rig_asset(car_id, preset="auto", output_root=OUTPUT_DIR)
    car_bones = [b["name"] for b in m_car["rig"]["bones"]]
    print("  Auto-detected Car Rig:", car_bones)
    assert car_bones == ["root", "wheel_fl", "wheel_fr", "wheel_bl", "wheel_br"]

    t0 = time.time()
    m_car = animate_asset_from_prompt(
        car_id,
        "car driving forward with wheel spin and suspension bounce",
        duration=1.0,
        fps=12,
        loop=True,
        engine="tiel",
        output_root=OUTPUT_DIR,
    )
    print(f"  Bonsai Car Drive Anim ({time.time()-t0:.2f}s):", m_car["animations"][-1]["name"])

    m_car = animate_asset_from_prompt(
        car_id,
        "car high speed drift cornering",
        duration=1.0,
        fps=12,
        loop=True,
        engine="procedural",
        output_root=OUTPUT_DIR,
    )
    print("  Car Drift Anim:", m_car["animations"][-1]["name"])

    car_info = inspect_glb(OUTPUT_DIR / car_id / m_car["files"]["animated_glb"])
    print("  Car Animated GLB:", car_info)
    # Blender path merges into 3 maps; the procedural fallback bakes 3 maps per material (7 materials = 21).
    # albedo + normal + roughness, plus a metalness map since the 4-map bake
    assert car_info["images"] >= 3, f"Expected baked PBR maps on car, got {car_info['images']}"
    assert car_info["joints"] == 5
    assert len(car_info["clips"]) >= 2

    m_car = generate_physics_for_asset(car_id, "muscle car rear wheel drive drift physics", output_root=OUTPUT_DIR)
    assert m_car["physics"]["physics_type"] == "vehicle_raycast"
    assert len(m_car["physics"]["vehicle"]["wheels"]) == 4
    print("  Car Physics OK:", m_car["physics"]["physics_type"], "| mass:", m_car["physics"]["rigid_body"]["mass_kg"], "kg | wheels:", len(m_car["physics"]["vehicle"]["wheels"]))

    print("\n=== 3. VEHICLE AUDIO SFX (ENGINE + TIRE SCREECH) ===")
    m_eng = generate_from_prompt("car engine revving aggressively", mode="audio_sfx", output_root=OUTPUT_DIR)
    m_skid = generate_from_prompt("tire screech drifting on asphalt", mode="audio_sfx", output_root=OUTPUT_DIR)
    print("  Engine SFX:", m_eng["files"]["audio"], "| kind:", m_eng["stats"]["kind"])
    print("  Screech SFX:", m_skid["files"]["audio"], "| kind:", m_skid["stats"]["kind"])
    assert m_eng["stats"]["kind"] == "car_engine"
    assert m_skid["stats"]["kind"] == "tire_screech"

    print(f"\nPREVIEW_PATH={OUTPUT_DIR / car_id / m_car['preview_file']}")
    print("=== ALL UNIVERSAL ANIMATION, VEHICLE, PHYSICS & SFX TESTS PASSED! ===")


if __name__ == "__main__":
    main()
