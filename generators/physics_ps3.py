"""CodeForge Studio Pro — PS3 Rigid-Body & Ragdoll Physics Profile Generator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

PRESETS: Dict[str, Dict[str, Any]] = {
    "crate": {
        "body_type": "dynamic_destructible",
        "mass_kg": 28.0,
        "restitution": 0.32,
        "friction": 0.65,
        "linear_damping": 0.12,
        "angular_damping": 0.22,
        "fracture_hp": 45,
        "debris_count": 7,
    },
    "barrel": {
        "body_type": "dynamic_explosive",
        "mass_kg": 42.0,
        "restitution": 0.25,
        "friction": 0.58,
        "linear_damping": 0.14,
        "angular_damping": 0.25,
        "fracture_hp": 35,
        "explosion_radius": 7.0,
    },
    "vehicle": {
        "body_type": "articulated_vehicle",
        "mass_kg": 2400.0,
        "restitution": 0.12,
        "friction": 0.85,
        "suspension_stiffness": 38.0,
        "wheel_nodes": ["Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"],
    },
    "humanoid_ragdoll": {
        "body_type": "ragdoll_humanoid",
        "mass_kg": 82.0,
        "restitution": 0.22,
        "friction": 0.72,
        "knockback_scale": 1.15,
        "joints": {
            "hips": {"twist_deg": [-25, 25], "swing_deg": 35},
            "spine": {"twist_deg": [-30, 30], "swing_deg": 40},
            "head": {"twist_deg": [-55, 55], "swing_deg": 45},
            "arm_l": {"twist_deg": [-70, 70], "swing_deg": 95},
            "arm_r": {"twist_deg": [-70, 70], "swing_deg": 95},
            "leg_l": {"twist_deg": [-25, 25], "swing_deg": 80},
            "leg_r": {"twist_deg": [-25, 25], "swing_deg": 80},
        },
    },
}


def build_ps3_physics_profile(kind: str, bounds_size=(1.0, 1.0, 1.0)) -> Dict[str, Any]:
    base = dict(PRESETS.get(kind, PRESETS["crate"]))
    sx, sy, sz = [round(float(v), 3) for v in bounds_size]
    base["collider"] = {
        "shape": "box" if kind in ("crate", "vehicle") else ("cylinder" if kind == "barrel" else "capsule"),
        "half_extents": [round(sx * 0.5, 3), round(sy * 0.5, 3), round(sz * 0.5, 3)],
        "radius": round(max(sx, sz) * 0.5, 3),
    }
    return base


def save_ps3_physics_json(kind: str, out_path: Path, bounds_size=(1.0, 1.0, 1.0)) -> Dict[str, Any]:
    prof = build_ps3_physics_profile(kind, bounds_size)
    out_path.write_text(json.dumps(prof, indent=2), encoding="utf-8")
    return prof
