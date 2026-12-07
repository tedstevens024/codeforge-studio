"""Game Physics, Collider & Rigid-Body Profile Generator for CodeForge Studio Pro.

Generates engine-ready physics profiles (<slug>_physics.json) + tight collision meshes (_col.glb)
for Three.js/Rapier/Cannon, Godot 4, Unity, and Unreal Engine across:
  - Vehicles (wheel raycasts, suspension stiffness/damping, engine torque, steer angle, tire grip)
  - Weapons / Ballistics (muzzle velocity, recoil impulse, spread, shell eject velocity)
  - Characters (capsule radius/height, move speeds, jump impulse, step height, ragdoll joint limits)
  - Props / Destructibles (mass, friction, restitution, HP, explosion blast radius & impulse)
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .mesh_builder import MeshBuilder
from .rig_3d import read_glb_geometry


def generate_physics_profile(
    asset_dir: Path,
    manifest: Dict[str, Any],
    physics_prompt: str = "",
) -> Dict[str, Any]:
    """Compute exact mesh bounds and build an engine-ready physics & collider JSON + _col.glb."""
    spec = manifest["spec"]
    slug = spec["filename_slug"]
    arch = spec.get("archetype", "prop")
    cat = spec.get("category", "model_3d")
    text = f"{spec.get('prompt', '')} {physics_prompt}".lower()

    # Measure real 3D bounds if a .glb exists
    bmin = [-0.5, 0.0, -0.5]
    bmax = [0.5, 1.0, 0.5]
    if cat == "model_3d" and "glb" in manifest.get("files", {}):
        glb_p = asset_dir / manifest["files"]["glb"]
        if glb_p.exists():
            _, _, mn, mx = read_glb_geometry(glb_p)
            bmin = [round(float(x), 4) for x in mn]
            bmax = [round(float(x), 4) for x in mx]

    sx = max(0.05, round(bmax[0] - bmin[0], 4))
    sy = max(0.05, round(bmax[1] - bmin[1], 4))
    sz = max(0.05, round(bmax[2] - bmin[2], 4))
    cx = round((bmin[0] + bmax[0]) * 0.5, 4)
    cy = round((bmin[1] + bmax[1]) * 0.5, 4)
    cz = round((bmin[2] + bmax[2]) * 0.5, 4)

    # Determine physics domain (word-boundary regex so 'scary' never matches 'car'!)
    is_vehicle = arch in ("car", "truck", "tank", "vehicle") or bool(re.search(r"\b(car|truck|vehicle|sedan|jeep|tank)\b", text))
    is_weapon = arch in ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "sword", "axe", "knife") or bool(re.search(r"\b(gun|shotgun|pistol|rifle|smg|sniper|revolver)\b", text))
    is_char = arch in ("zombie", "soldier", "robot") or bool(re.search(r"\b(zombie|soldier|character|humanoid|player|monster|brute)\b", text))
    is_explosive = bool(re.search(r"\b(explosive|barrel|grenade|c4|mine)\b", text))

    profile: Dict[str, Any] = {
        "format": "codeforge-physics-v1",
        "asset": slug,
        "bounds": {"min": bmin, "max": bmax, "size": [sx, sy, sz], "center": [cx, cy, cz]},
    }

    if is_vehicle:
        mass = 1800.0 if ("truck" in text or "tank" in text) else 1350.0
        wheel_r = round(max(0.28, sy * 0.24), 3)
        profile.update({
            "physics_type": "vehicle_raycast",
            "rigid_body": {"mass_kg": mass, "center_of_mass": [cx, round(bmin[1] + sy * 0.32, 3), cz], "linear_damping": 0.06, "angular_damping": 0.25, "friction": 0.45, "restitution": 0.08},
            "collider": {"shape": "box", "size": [sx, round(sy * 0.72, 3), sz], "offset": [cx, round(bmin[1] + sy * 0.54, 3), cz]},
            "vehicle": {
                "wheel_radius": wheel_r,
                "suspension_rest_length": round(wheel_r * 0.65, 3),
                "suspension_stiffness": 34.0,
                "suspension_damping_compression": 4.2,
                "suspension_damping_relaxation": 4.8,
                "max_engine_torque_nm": 2800.0 if "sport" in text else 2100.0,
                "max_brake_force": 120.0,
                "max_steer_deg": 32.0,
                "tire_friction_slip": 2.4 if "drift" not in text else 1.45,
                "wheels": [
                    {"name": "wheel_fl", "steerable": True,  "driven": False, "offset": [round(-sx * 0.46, 3), wheel_r, round(-sz * 0.32, 3)]},
                    {"name": "wheel_fr", "steerable": True,  "driven": False, "offset": [round( sx * 0.46, 3), wheel_r, round(-sz * 0.32, 3)]},
                    {"name": "wheel_bl", "steerable": False, "driven": True,  "offset": [round(-sx * 0.46, 3), wheel_r, round( sz * 0.32, 3)]},
                    {"name": "wheel_br", "steerable": False, "driven": True,  "offset": [round( sx * 0.46, 3), wheel_r, round( sz * 0.32, 3)]},
                ],
            },
        })
    elif is_weapon:
        is_shotgun = "shotgun" in text or arch == "shotgun"
        profile.update({
            "physics_type": "weapon_ballistics",
            "rigid_body": {"mass_kg": 3.4 if is_shotgun else 1.4, "center_of_mass": [cx, cy, cz], "linear_damping": 0.15, "angular_damping": 0.35, "friction": 0.6, "restitution": 0.12},
            "collider": {"shape": "box", "size": [sx, sy, sz], "offset": [cx, cy, cz]},
            "ballistics": {
                "pellets_per_shot": 8 if is_shotgun else 1,
                "muzzle_velocity_mps": 410.0 if is_shotgun else 780.0,
                "spread_deg": 5.5 if is_shotgun else 1.1,
                "recoil_impulse": [0.0, 4.2 if is_shotgun else 1.6, 8.5 if is_shotgun else 3.2],
                "recoil_pitch_deg": 14.0 if is_shotgun else 5.5,
                "gravity_scale": 1.0,
                "shell_eject_velocity": [1.8, 1.4, 0.4],
                "fire_rate_rpm": 75 if is_shotgun else 420,
            },
        })
    elif is_char:
        rad = round(max(0.22, min(sx, sz) * 0.42), 3)
        profile.update({
            "physics_type": "character_controller",
            "rigid_body": {"mass_kg": 95.0 if "heavy" in text or "boss" in text else 75.0, "center_of_mass": [cx, round(sy * 0.52, 3), cz], "friction": 0.85, "restitution": 0.0},
            "collider": {"shape": "capsule", "radius": rad, "height": sy, "offset": [cx, cy, cz]},
            "character": {
                "walk_speed_mps": 2.4 if "zombie" in text else 4.2,
                "sprint_speed_mps": 4.6 if "zombie" in text else 7.2,
                "jump_impulse": 6.2,
                "step_height_m": 0.35,
                "max_slope_deg": 45.0,
                "ragdoll_enabled": True,
                "joint_limits_deg": {"spine": [-25, 35], "head": [-40, 40], "knee": [0, 125], "elbow": [0, 130]},
            },
        })
    else:
        mass = 45.0 if "barrel" in text else (25.0 if "crate" in text else 12.0)
        profile.update({
            "physics_type": "destructible_prop" if (is_explosive or "crate" in text) else "static_or_dynamic_prop",
            "rigid_body": {"mass_kg": mass, "center_of_mass": [cx, cy, cz], "linear_damping": 0.12, "angular_damping": 0.25, "friction": 0.72, "restitution": 0.15},
            "collider": {"shape": "cylinder" if "barrel" in text else "box", "size": [sx, sy, sz], "offset": [cx, cy, cz]},
            "destructible": {
                "enabled": bool(is_explosive or "crate" in text),
                "max_hp": 40.0 if is_explosive else 60.0,
                "explosive": is_explosive,
                "blast_radius_m": 6.5 if is_explosive else 0.0,
                "blast_impulse": 950.0 if is_explosive else 0.0,
                "fragment_count": 8 if (is_explosive or "crate" in text) else 0,
            },
        })

    # Save physics JSON + tight collision hull GLB
    phys_path = asset_dir / f"{slug}_physics.json"
    phys_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")

    files = {"physics_json": phys_path.name}
    if cat == "model_3d":
        mb_col = MeshBuilder()
        m_col = mb_col.add_material("physics_collider", (45, 225, 130), metallic=0.0, roughness=0.9)
        if profile["collider"]["shape"] == "cylinder":
            mb_col.add_cylinder(sx * 0.5, sx * 0.5, sy, m_col, segments=16, pos=(cx, cy, cz), name=f"{slug}_col")
        else:
            c_sz = profile["collider"].get("size", [sx, sy, sz])
            c_off = profile["collider"].get("offset", [cx, cy, cz])
            mb_col.add_box(tuple(c_sz), m_col, pos=tuple(c_off), name=f"{slug}_col")
        col_p = mb_col.export_glb(asset_dir / f"{slug}_col.glb")
        files["collision"] = col_p.name

    return {"profile": profile, "files": files}
