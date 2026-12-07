"""Pure-code procedural 3D game asset builders (weapons, characters, props).

Every builder constructs multi-part PBR geometry with proper grounding (Y=0)
and exports .glb (glTF 2.0 binary), .obj, and a rendered 3D preview PNG.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict

import numpy as np

from .mesh_builder import MeshBuilder
from .prompt_parser import AssetSpec, seed_varied_spec, seed_scale_jitter
from .humanoid_body import add_tube, build_humanoid_body, humanoid_joints, skeleton_from_joints
from .models_3d_extra import build_building, build_quadruped, build_vehicle


# ---------------------------------------------------------------------------
# Weapons (FPS viewmodel-ready, muzzle pointing -Z, grip down -Y)
# ---------------------------------------------------------------------------

def _build_pistol(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    mods = set(spec.modifiers)
    m_slide = mb.add_material("slide", spec.primary_color, metallic=0.82, roughness=0.32)
    m_frame = mb.add_material("frame", spec.secondary_color, metallic=0.25, roughness=0.68)
    m_grip = mb.add_material("grip", spec.accent_color, metallic=0.05, roughness=0.85)
    m_glow = mb.add_material("sight_glow", spec.accent_color, metallic=0.1, roughness=0.3,
                             emissive_rgb=(60, 245, 110) if "neon" not in mods else spec.accent_color, emissive_strength=1.2)

    # Slide (bevelled top) with rear cocking serrations and an ejection port
    mb.add_box((0.036, 0.042, 0.21), m_slide, pos=(0, 0.045, -0.02), taper_top=(0.8, 1.0), name="slide")
    for k in range(5):
        for sx in (-1, 1):
            mb.add_box((0.003, 0.026, 0.004), m_frame, pos=(sx * 0.0175, 0.047, 0.045 + k * 0.009), name=f"serration_{k}_{sx}")
    mb.add_box((0.004, 0.016, 0.042), m_frame, pos=(0.016, 0.054, -0.01), name="ejection_port")
    # Lower receiver / dust cover
    mb.add_box((0.032, 0.024, 0.19), m_frame, pos=(0, 0.014, -0.015), name="frame")
    # Barrel
    mb.add_cylinder(0.009, 0.009, 0.05, m_slide, segments=14, pos=(0, 0.046, -0.13), rot=(90, 0, 0), name="barrel")
    # Ergonomic angled grip
    mb.add_box((0.030, 0.115, 0.048), m_frame, pos=(0, -0.045, 0.052), rot=(-14, 0, 0), name="grip_core")
    mb.add_box((0.034, 0.092, 0.040), m_grip, pos=(0, -0.045, 0.052), rot=(-14, 0, 0), name="grip_panels")
    # Beavertail and front strap
    mb.add_box((0.026, 0.010, 0.016), m_frame, pos=(0, 0.016, 0.084), rot=(-20, 0, 0), name="beavertail")
    if "tactical" not in mods and "neon" not in mods:
        mb.add_box((0.022, 0.008, 0.06), m_frame, pos=(0, -0.002, -0.075), name="accessory_rail")
    # Magazine baseplate
    mb.add_box((0.030, 0.014, 0.046), m_slide, pos=(0, -0.105, 0.066), rot=(-14, 0, 0), name="mag_base")
    # Trigger guard & trigger
    mb.add_box((0.012, 0.008, 0.055), m_frame, pos=(0, -0.025, 0.002), name="trigger_guard_bot")
    mb.add_box((0.012, 0.030, 0.008), m_frame, pos=(0, -0.010, -0.025), name="trigger_guard_front")
    mb.add_box((0.007, 0.024, 0.007), m_slide, pos=(0, -0.008, 0.010), rot=(18, 0, 0), name="trigger")
    # Iron sights
    mb.add_box((0.006, 0.010, 0.010), m_glow, pos=(0, 0.070, -0.112), name="front_sight")
    mb.add_box((0.008, 0.009, 0.010), m_glow, pos=(-0.010, 0.070, 0.072), name="rear_sight_l")
    mb.add_box((0.008, 0.009, 0.010), m_glow, pos=(0.010, 0.070, 0.072), name="rear_sight_r")

    if "silenced" in mods:
        mb.add_cylinder(0.017, 0.017, 0.16, m_frame, segments=16, pos=(0, 0.046, -0.215), rot=(90, 0, 0), name="suppressor")
    if "tactical" in mods or "neon" in mods:
        mb.add_box((0.022, 0.018, 0.055), m_frame, pos=(0, -0.005, -0.085), name="laser_module")
        mb.add_cylinder(0.005, 0.005, 0.012, m_glow, segments=10, pos=(0, -0.005, -0.115), rot=(90, 0, 0), name="laser_lens")


def _build_revolver(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_steel = mb.add_material("steel", spec.primary_color, metallic=0.88, roughness=0.25)
    m_wood = mb.add_material("wood_grip", spec.secondary_color, metallic=0.05, roughness=0.78)
    m_dark = mb.add_material("dark_metal", spec.accent_color, metallic=0.75, roughness=0.4)

    # Frame
    mb.add_box((0.032, 0.052, 0.11), m_steel, pos=(0, 0.035, 0.01), name="frame")
    # Rotating cylinder
    mb.add_cylinder(0.026, 0.026, 0.052, m_dark, segments=18, pos=(0, 0.038, -0.01), rot=(90, 0, 0), name="cylinder")
    # Heavy barrel & underlug
    mb.add_cylinder(0.013, 0.013, 0.18, m_steel, segments=14, pos=(0, 0.048, -0.135), rot=(90, 0, 0), name="barrel")
    mb.add_box((0.016, 0.020, 0.17), m_steel, pos=(0, 0.034, -0.130), name="underlug")
    # Curved wood grip
    mb.add_box((0.030, 0.105, 0.044), m_wood, pos=(0, -0.038, 0.072), rot=(-24, 0, 0), taper_top=(0.85, 0.85), name="grip")
    # Hammer & front sight
    mb.add_box((0.010, 0.022, 0.016), m_dark, pos=(0, 0.068, 0.062), rot=(-30, 0, 0), name="hammer")
    mb.add_box((0.006, 0.014, 0.018), m_dark, pos=(0, 0.064, -0.212), name="front_sight")
    # Trigger guard, trigger blade, top strap and ejector rod
    mb.add_box((0.012, 0.007, 0.052), m_steel, pos=(0, -0.018, 0.015), name="trigger_guard")
    mb.add_box((0.007, 0.026, 0.007), m_dark, pos=(0, -0.002, 0.022), rot=(14, 0, 0), name="trigger")
    mb.add_box((0.020, 0.010, 0.07), m_steel, pos=(0, 0.064, 0.0), name="top_strap")
    mb.add_cylinder(0.004, 0.004, 0.06, m_dark, segments=8, pos=(0, 0.018, -0.07), rot=(90, 0, 0), name="ejector_rod")
    for k in range(6):  # cylinder flutes
        ang = k * math.pi / 3
        mb.add_box((0.006, 0.006, 0.046), m_steel, pos=(math.cos(ang) * 0.024, 0.038 + math.sin(ang) * 0.024, -0.01), name=f"flute_{k}")


def _build_shotgun(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    mods = set(spec.modifiers)
    m_metal = mb.add_material("receiver", spec.primary_color, metallic=0.80, roughness=0.38)
    m_wood = mb.add_material("wood", spec.secondary_color, metallic=0.05, roughness=0.76)
    m_brass = mb.add_material("brass", spec.accent_color, metallic=0.88, roughness=0.28)

    # Receiver
    mb.add_box((0.048, 0.064, 0.22), m_metal, pos=(0, 0.035, 0.04), name="receiver")
    # Upper barrel + lower magazine tube
    mb.add_cylinder(0.015, 0.015, 0.56, m_metal, segments=16, pos=(0, 0.052, -0.35), rot=(90, 0, 0), name="barrel")
    mb.add_cylinder(0.013, 0.013, 0.48, m_metal, segments=14, pos=(0, 0.022, -0.31), rot=(90, 0, 0), name="mag_tube")
    # Pump forend
    mb.add_cylinder(0.024, 0.024, 0.19, m_wood, segments=14, pos=(0, 0.022, -0.26), rot=(90, 0, 0), name="pump_grip")
    # Wooden stock
    mb.add_box((0.042, 0.088, 0.30), m_wood, pos=(0, 0.002, 0.28), rot=(8, 0, 0), taper_top=(0.9, 1.0), name="stock")
    mb.add_box((0.044, 0.095, 0.018), m_metal, pos=(0, -0.015, 0.43), name="buttplate")
    # Trigger guard + trigger, loading port, ejection port and pistol-grip wrist
    mb.add_box((0.012, 0.007, 0.07), m_metal, pos=(0, -0.012, 0.11), name="trigger_guard")
    mb.add_box((0.007, 0.030, 0.007), m_metal, pos=(0, 0.0, 0.115), rot=(14, 0, 0), name="trigger")
    mb.add_box((0.022, 0.006, 0.07), m_metal, pos=(0, 0.0, -0.01), name="loading_port")
    mb.add_box((0.004, 0.022, 0.07), m_metal, pos=(0.025, 0.048, 0.03), name="ejection_port")
    for k in range(5):  # pump grooves
        mb.add_cylinder(0.0255, 0.0255, 0.008, m_metal, segments=14, pos=(0, 0.022, -0.20 - k * 0.03), rot=(90, 0, 0), name=f"pump_ring_{k}")
    # Brass bead front sight & shell holder accents
    mb.add_sphere(0.006, m_brass, rings=6, sectors=8, pos=(0, 0.070, -0.61), name="bead_sight")
    for k in range(4):
        mb.add_cylinder(0.008, 0.008, 0.045, m_brass, segments=10, pos=(0.029, 0.035, -0.02 + k * 0.024), name=f"shell_{k}")

    if "silenced" in mods:
        mb.add_box((0.038, 0.046, 0.16), m_metal, pos=(0, 0.048, -0.70), name="shotgun_suppressor")


def _build_rifle_or_smg(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator, variant: str = "rifle") -> None:
    """Rifle / SMG / bolt sniper. Moving parts are separate pieces so the weapon rig can find them:
    magazine (mag), charging handle or bolt handle (slide_bolt, sticks out on the right), trigger blade (trigger)."""
    mods = set(spec.modifiers)
    is_smg = variant == "smg"
    is_sniper = variant == "sniper"
    L = 0.72 if is_smg else (1.35 if is_sniper else 1.0)

    m_body = mb.add_material("body", spec.primary_color, metallic=0.72, roughness=0.40)
    m_dark = mb.add_material("polymer", spec.secondary_color, metallic=0.18, roughness=0.74)
    m_acc = mb.add_material("accent", spec.accent_color, metallic=0.45, roughness=0.55)
    m_steel = mb.add_material("bare_steel", (58, 60, 64), metallic=0.9, roughness=0.3)
    m_glow = mb.add_material("optic_glow", spec.accent_color, metallic=0.1, roughness=0.2,
                             emissive_rgb=spec.accent_color, emissive_strength=1.1)

    rz0, rz1 = -0.12 * L, 0.16 * (1.0 if not is_smg else 0.85)  # receiver front / rear
    rc, rl = (rz0 + rz1) * 0.5, rz1 - rz0
    # Upper receiver (bevelled top) and lower receiver with magwell
    mb.add_box((0.046, 0.040, rl), m_body, pos=(0, 0.056, rc), taper_top=(0.82, 1.0), name="upper_receiver")
    mb.add_box((0.042, 0.034, rl * 0.86), m_body, pos=(0, 0.020, rc + rl * 0.04), name="lower_receiver")
    mb.add_box((0.044, 0.030, 0.075 if not is_smg else 0.05), m_body, pos=(0, -0.004, -0.045), name="magwell")
    # Ejection port (dark slot on the right) and dust cover hinge
    mb.add_box((0.004, 0.016, 0.065), m_steel, pos=(0.024, 0.058, rc + 0.01), name="ejection_port")
    # Charging handle / bolt (right side, the rig's slide_bolt)
    if is_sniper:
        # Handle and knob in one turned piece (one rigid part for the bolt bone); revolved around Y, laid along +X
        mb.add_lathe([(0.0, 0.0), (0.006, 0.0), (0.006, 0.028), (0.010, 0.033), (0.011, 0.040), (0.007, 0.046), (0.0, 0.048)],
                     m_steel, segments=10, pos=(0.02, 0.062, rz1 - 0.05), rot=(0, 0, -90), name="bolt_handle")
    else:
        mb.add_box((0.022, 0.012, 0.018), m_steel, pos=(0.032, 0.066, rz1 - 0.07), name="charging_handle")

    # Handguard: octagonal tube with vent slots, then the barrel and front sight block
    hg_len = 0.26 * L if not is_sniper else 0.34
    hg_c = rz0 - hg_len * 0.5
    mb.add_cylinder(0.026, 0.026, hg_len, m_dark, segments=8, pos=(0, 0.044, hg_c), rot=(90, 0, 0), name="handguard")
    for k in range(3 if not is_smg else 2):
        zz = hg_c - hg_len * 0.3 + k * hg_len * 0.3
        for sx in (-1, 1):
            mb.add_box((0.004, 0.010, 0.055), m_steel, pos=(sx * 0.025, 0.044, zz), name=f"vent_{k}_{sx}")
    bar_len = 0.42 * L if not is_smg else 0.16
    bar_c = rz0 - hg_len - bar_len * 0.5 + 0.02
    mb.add_cylinder(0.010, 0.012, bar_len, m_steel, segments=14, pos=(0, 0.045, bar_c), rot=(90, 0, 0), name="barrel")
    muzzle_z = bar_c - bar_len * 0.5
    if "silenced" in mods:
        mb.add_cylinder(0.021, 0.021, 0.20, m_dark, segments=16, pos=(0, 0.045, muzzle_z - 0.10), rot=(90, 0, 0), name="suppressor")
    else:
        mb.add_cylinder(0.016, 0.014, 0.06, m_body, segments=12, pos=(0, 0.045, muzzle_z - 0.02), rot=(90, 0, 0), name="muzzle_brake")
        mb.add_box((0.034, 0.004, 0.03), m_steel, pos=(0, 0.06, muzzle_z - 0.02), name="brake_ports")
    if not is_sniper:
        fs_z = rz0 - hg_len - 0.02
        mb.add_box((0.026, 0.022, 0.024), m_body, pos=(0, 0.060, fs_z), name="front_sight_block")
        mb.add_box((0.005, 0.034, 0.006), m_body, pos=(0, 0.088, fs_z), name="front_sight_post")

    # Top rail with cross-slots
    rail_len = rl + (hg_len if not is_sniper else 0.0)
    rail_c = rz1 - rail_len * 0.5
    mb.add_box((0.024, 0.010, rail_len), m_body, pos=(0, 0.080, rail_c), name="top_rail")
    for k in range(int(rail_len / 0.03)):
        mb.add_box((0.026, 0.004, 0.008), m_steel, pos=(0, 0.087, rail_z := rail_c - rail_len * 0.5 + 0.015 + k * 0.03), name=f"rail_slot_{k}")

    # Pistol grip (stippled panels), trigger guard and trigger blade
    mb.add_box((0.032, 0.11, 0.044), m_dark, pos=(0, -0.045, 0.095 * (1 if not is_smg else 0.85)), rot=(-18, 0, 0), taper_top=(1.0, 0.85), name="pistol_grip")
    gz = 0.095 * (1 if not is_smg else 0.85)
    mb.add_box((0.010, 0.006, 0.075), m_body, pos=(0, -0.018, gz - 0.07), name="trigger_guard")
    mb.add_box((0.006, 0.026, 0.006), m_steel, pos=(0, -0.004, gz - 0.065), rot=(14, 0, 0), name="trigger")

    # Magazine: one piece (the rig's mag bone). Rifles get the forward curve, SMGs a straight stick.
    if is_sniper:
        mb.add_box((0.030, 0.07, 0.07), m_acc, pos=(0, -0.045, -0.045), name="magazine")
    elif is_smg:
        mb.add_box((0.026, 0.18, 0.034), m_acc, pos=(0, -0.10, -0.045), rot=(6, 0, 0), name="magazine")
    else:
        mb.add_box((0.028, 0.17, 0.058), m_acc, pos=(0, -0.095, -0.06), rot=(20, 0, 0), taper_top=(1.0, 0.82), name="magazine")

    # Stock
    if is_smg:
        # Folding wire stock: two struts and a butt pad
        for sx in (-1, 1):
            mb.add_box((0.006, 0.008, 0.22), m_steel, pos=(sx * 0.018, 0.045 - 0.018 * (sx > 0), rz1 + 0.11), name=f"stock_strut_{sx}")
        mb.add_box((0.044, 0.07, 0.014), m_dark, pos=(0, 0.03, rz1 + 0.225), name="butt_pad")
    else:
        sl = 0.30 if not is_sniper else 0.34
        mb.add_box((0.040, 0.075, sl), m_dark, pos=(0, 0.024, rz1 + sl * 0.5), rot=(4, 0, 0), taper_top=(0.9, 1.0), name="stock")
        mb.add_box((0.034, 0.022, sl * 0.55), m_dark, pos=(0, 0.070, rz1 + sl * 0.6), name="cheek_rest")
        mb.add_box((0.044, 0.092, 0.016), m_steel if not is_sniper else m_dark, pos=(0, 0.018, rz1 + sl + 0.004), name="butt_pad")
        mb.add_cylinder(0.006, 0.006, 0.01, m_steel, segments=8, pos=(0.022, 0.03, rz1 + sl * 0.85), rot=(0, 0, 90), name="sling_swivel")

    # Optics: sniper scope with bells and turrets, red dot for tactical, flip-up iron sight otherwise
    if is_sniper or "scoped" in mods:
        scope_l = 0.30 if is_sniper else 0.18
        sy = 0.122
        mb.add_cylinder(0.016, 0.016, scope_l, m_dark, segments=16, pos=(0, sy, rz1 - 0.12), rot=(90, 0, 0), name="scope_tube")
        mb.add_cylinder(0.026, 0.018, 0.07, m_dark, segments=16, pos=(0, sy, rz1 - 0.12 - scope_l * 0.5 - 0.02), rot=(90, 0, 0), name="scope_objective")
        mb.add_cylinder(0.018, 0.021, 0.05, m_dark, segments=16, pos=(0, sy, rz1 - 0.12 + scope_l * 0.5 + 0.02), rot=(90, 0, 0), name="scope_ocular")
        mb.add_cylinder(0.023, 0.023, 0.006, m_glow, segments=16, pos=(0, sy, rz1 - 0.12 - scope_l * 0.5 - 0.058), rot=(90, 0, 0), name="scope_lens")
        mb.add_cylinder(0.009, 0.009, 0.022, m_body, segments=10, pos=(0, sy + 0.024, rz1 - 0.12), name="turret_top")
        mb.add_cylinder(0.009, 0.009, 0.022, m_body, segments=10, pos=(0.024, sy, rz1 - 0.12), rot=(0, 0, 90), name="turret_side")
        for dz in (-0.07, 0.05):
            mb.add_box((0.022, 0.034, 0.018), m_body, pos=(0, 0.098, rz1 - 0.12 + dz), name="scope_ring")
    elif "tactical" in mods or "neon" in mods:
        mb.add_box((0.030, 0.030, 0.05), m_dark, pos=(0, 0.103, rz1 - 0.08), name="red_dot_body")
        mb.add_cylinder(0.011, 0.011, 0.004, m_glow, segments=12, pos=(0, 0.106, rz1 - 0.106), rot=(90, 0, 0), name="red_dot_lens")
    else:
        mb.add_box((0.022, 0.026, 0.024), m_body, pos=(0, 0.096, rz1 - 0.03), name="rear_sight")

    if is_sniper:
        # Folded bipod under the handguard
        for sx in (-1, 1):
            mb.add_cylinder(0.005, 0.005, 0.20, m_steel, segments=8, pos=(sx * 0.014, 0.012, hg_c - 0.06), rot=(90, 0, 0), name=f"bipod_leg_{sx}")
    if "neon" in mods or "scifi" in mods:
        mb.add_box((0.054, 0.008, hg_len * 0.8), m_glow, pos=(0, 0.048, hg_c), name="neon_strip")


def _build_melee(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator, kind: str = "sword") -> None:
    mods = set(spec.modifiers)
    m_blade = mb.add_material("blade", spec.primary_color, metallic=0.92, roughness=0.22)
    m_hilt = mb.add_material("hilt", spec.secondary_color, metallic=0.35, roughness=0.65)
    m_accent = mb.add_material("guard", spec.accent_color, metallic=0.80, roughness=0.35)

    if kind == "axe":
        mb.add_cylinder(0.022, 0.024, 0.78, m_hilt, segments=12, pos=(0, 0.39, 0), name="shaft")
        mb.add_box((0.024, 0.16, 0.20), m_blade, pos=(0, 0.68, -0.08), taper_top=(0.6, 1.15), name="axe_head")
        mb.add_box((0.036, 0.08, 0.06), m_accent, pos=(0, 0.68, 0.02), name="axe_collar")
    else:
        scale = 0.42 if kind == "knife" else 1.0
        # Handle + pommel
        mb.add_cylinder(0.018, 0.020, 0.22 * scale, m_hilt, segments=12, pos=(0, 0.11 * scale, 0), name="handle")
        mb.add_sphere(0.026 * max(0.7, scale), m_accent, rings=8, sectors=12, pos=(0, 0.01, 0), name="pommel")
        # Crossguard
        mb.add_box((0.18 * scale, 0.024, 0.038), m_accent, pos=(0, 0.23 * scale, 0), name="crossguard")
        # Blade
        mb.add_box((0.045, 0.78 * scale, 0.014), m_blade, pos=(0, 0.23 * scale + 0.39 * scale, 0), taper_top=(0.15, 0.3), name="blade")
        if "bloody" in mods:
            m_blood = mb.add_material("blood", (135, 16, 18), metallic=0.1, roughness=0.25)
            mb.add_box((0.047, 0.22 * scale, 0.016), m_blood, pos=(0, 0.23 * scale + 0.62 * scale, 0), taper_top=(0.25, 0.35), name="blood_tip")


# ---------------------------------------------------------------------------
# Characters & Enemies (grounded at Y=0, ~1.8m tall, facing +Z)
# ---------------------------------------------------------------------------

def _build_zombie(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    """Jointed shambler: hunched spine, head pushed forward, arms reaching, staggered stance, 36-bone skeleton."""
    mods = set(spec.modifiers)
    is_brute = "heavy" in mods
    build = 1.3 if is_brute else 1.0
    H = 1.72 * (1.12 if is_brute else 1.0)

    m_skin = mb.add_material("zombie_skin", spec.primary_color, metallic=0.05, roughness=0.86)
    m_cloth = mb.add_material("tattered_cloth", spec.secondary_color, metallic=0.02, roughness=0.92)
    m_pants = mb.add_material("pants", (48, 52, 58), metallic=0.02, roughness=0.90)
    m_boot = mb.add_material("shoes", (38, 32, 28), metallic=0.03, roughness=0.8)
    m_gore = mb.add_material("gore", (128, 18, 22), metallic=0.05, roughness=0.35)
    eye_col = (115, 245, 52) if "toxic" in mods else spec.accent_color
    m_eye = mb.add_material("eyes", eye_col, metallic=0.0, roughness=0.2, emissive_rgb=eye_col, emissive_strength=1.5)

    J = humanoid_joints(H, "zombie", build)
    build_humanoid_body(mb, J, H, {"torso": m_cloth, "pants": m_pants, "skin": m_skin, "boots": m_boot}, build)
    # Torn shirt hem, chest wound, sunken glowing eyes, a jaw.
    mb.add_box((0.09 * H * build, 0.07 * H, 0.012 * H), m_gore,
               pos=(0.02 * H, 0.7 * H, J["neck0"][2] * 0.6 + 0.066 * H), rot=(12, 0, 4), name="chest_wound")
    hc = (J["head0"] + J["head1"]) * 0.5
    for sx in (-0.024, 0.024):
        mb.add_sphere(0.011 * H, m_eye, rings=6, sectors=8, pos=(hc[0] + sx * H, hc[1] + 0.008 * H, hc[2] + 0.058 * H), name="eye")
    mb.add_box((0.07 * H, 0.022 * H, 0.05 * H), m_skin, pos=(hc[0], hc[1] - 0.05 * H, hc[2] + 0.03 * H), rot=(18, 0, 0), name="jaw")
    mb.skeleton_hint = skeleton_from_joints(J, H)


def _build_soldier(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    """Jointed soldier in an A-pose: uniform, boots, gloves, vest, belt, backpack, helmet; 36-bone skeleton."""
    H = 1.78
    m_uni = mb.add_material("uniform", spec.primary_color, metallic=0.05, roughness=0.85)
    m_gear = mb.add_material("gear", spec.secondary_color, metallic=0.25, roughness=0.68)
    m_skin = mb.add_material("skin", spec.accent_color, metallic=0.02, roughness=0.78)
    m_boot = mb.add_material("boots", (32, 30, 28), metallic=0.08, roughness=0.6)
    m_visor = mb.add_material("visor", (45, 185, 220), metallic=0.85, roughness=0.18)

    J = humanoid_joints(H, "soldier", 1.0)
    build_humanoid_body(mb, J, H, {"torso": m_uni, "pants": m_uni, "skin": m_skin, "boots": m_boot, "gloves": m_gear},
                        hands="gloves")
    # Vest and webbing over the chest, belt, backpack.
    add_tube(mb, "vest", (0, 0.6 * H, 0.006 * H), (0, 0.795 * H, 0.006 * H),
             [(0, 0.098 * H), (0.5, 0.116 * H), (0.85, 0.119 * H), (1, 0.1 * H)], m_gear, segments=16, rings=6, cap_a=False, cap_b=False,
             flat=[0, 0, 1], thin=0.66)
    for sx in (-0.05, 0.05):
        mb.add_box((0.04 * H, 0.05 * H, 0.02 * H), m_gear, pos=(sx * H, 0.66 * H, 0.075 * H), name="pouch")
    add_tube(mb, "belt", (0, 0.54 * H, 0.004 * H), (0, 0.572 * H, 0.004 * H), [(0, 0.1 * H), (1, 0.098 * H)],
             m_gear, segments=16, rings=2, flat=[0, 0, 1], thin=0.66, cap_a=False, cap_b=False)
    mb.add_box((0.17 * H, 0.2 * H, 0.08 * H), m_gear, pos=(0, 0.71 * H, -0.11 * H), name="backpack")
    hc = (J["head0"] + J["head1"]) * 0.5
    mb.add_sphere(0.075 * H, m_gear, rings=10, sectors=16, pos=(hc[0], hc[1] + 0.03 * H, hc[2] - 0.004 * H),
                  scale=(1.04, 0.72, 1.1), name="helmet")
    mb.add_box((0.095 * H, 0.026 * H, 0.02 * H), m_visor, pos=(hc[0], hc[1] + 0.012 * H, hc[2] + 0.062 * H), name="visor")
    mb.skeleton_hint = skeleton_from_joints(J, H)


def _build_robot(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_armor = mb.add_material("armor", spec.primary_color, metallic=0.85, roughness=0.28)
    m_joint = mb.add_material("joint", spec.secondary_color, metallic=0.70, roughness=0.45)
    m_glow = mb.add_material("core_glow", spec.accent_color, metallic=0.1, roughness=0.2, emissive_rgb=spec.accent_color, emissive_strength=1.5)

    for sx in (-0.18, 0.18):
        mb.add_box((0.16, 0.72, 0.18), m_armor, pos=(sx, 0.40, 0), name="leg")
        mb.add_box((0.22, 0.12, 0.28), m_joint, pos=(sx, 0.06, 0.03), name="foot")
    mb.add_box((0.56, 0.58, 0.34), m_armor, pos=(0, 1.08, 0), taper_top=(1.15, 1.05), name="chassis")
    mb.add_cylinder(0.08, 0.08, 0.04, m_glow, segments=16, pos=(0, 1.12, 0.18), rot=(90, 0, 0), name="reactor_core")
    mb.add_box((0.28, 0.24, 0.26), m_armor, pos=(0, 1.54, 0), name="head")
    mb.add_box((0.24, 0.06, 0.04), m_glow, pos=(0, 1.56, 0.13), name="visor")
    mb.add_cylinder(0.012, 0.016, 0.22, m_joint, segments=8, pos=(0.11, 1.75, 0), name="antenna")
    for sx in (-0.39, 0.39):
        mb.add_sphere(0.12, m_armor, rings=8, sectors=12, pos=(sx, 1.32, 0), name="pauldron")
        mb.add_box((0.13, 0.52, 0.14), m_joint, pos=(sx, 1.00, 0.04), name="arm")


def _build_turret(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_steel = mb.add_material("steel", spec.primary_color, metallic=0.82, roughness=0.35)
    m_dark = mb.add_material("dark", spec.secondary_color, metallic=0.6, roughness=0.55)
    m_eye = mb.add_material("sensor", (245, 45, 45), metallic=0.1, roughness=0.2, emissive_rgb=(245, 45, 45), emissive_strength=1.5)

    # Tripod legs
    for i in range(3):
        ang = i * 120.0
        rad = math.radians(ang)
        mb.add_cylinder(0.035, 0.045, 0.78, m_dark, segments=10,
                        pos=(math.cos(rad) * 0.24, 0.34, math.sin(rad) * 0.24),
                        rot=(math.sin(rad) * 28, 0, -math.cos(rad) * 28), name=f"tripod_{i}")
    # Pedestal + turret head
    mb.add_cylinder(0.14, 0.18, 0.22, m_dark, segments=14, pos=(0, 0.72, 0), name="pedestal")
    mb.add_box((0.36, 0.24, 0.44), m_steel, pos=(0, 0.96, 0), name="turret_head")
    # Twin barrels
    for sx in (-0.08, 0.08):
        mb.add_cylinder(0.028, 0.032, 0.52, m_dark, segments=12, pos=(sx, 0.96, -0.42), rot=(90, 0, 0), name="barrel")
    # Sensor lens & ammo drum
    mb.add_sphere(0.048, m_eye, rings=8, sectors=12, pos=(0, 1.06, -0.22), name="sensor")
    mb.add_cylinder(0.11, 0.11, 0.16, m_dark, segments=14, pos=(0.24, 0.94, 0.04), rot=(0, 0, 90), name="ammo_drum")


# ---------------------------------------------------------------------------
# Props & Environment (grounded cleanly at Y=0)
# ---------------------------------------------------------------------------

def _build_barrel(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    mods = set(spec.modifiers)
    m_body = mb.add_material("barrel_metal", spec.primary_color, metallic=0.72, roughness=0.42)
    m_band = mb.add_material("hazard_band", spec.secondary_color, metallic=0.35, roughness=0.55)
    m_cap = mb.add_material("cap", spec.accent_color, metallic=0.82, roughness=0.35)

    # Lathe profile with rolled ribs
    profile = [
        (0.0, 0.0), (0.30, 0.0), (0.31, 0.03), (0.295, 0.06),
        (0.295, 0.30), (0.318, 0.33), (0.295, 0.36),
        (0.295, 0.62), (0.318, 0.65), (0.295, 0.68),
        (0.295, 0.91), (0.31, 0.94), (0.285, 0.96), (0.285, 0.93), (0.0, 0.93),
    ]
    mb.add_lathe(profile, m_body, segments=24, name="barrel_body")
    # Center hazard band
    mb.add_cylinder(0.301, 0.301, 0.22, m_band, segments=24, pos=(0, 0.49, 0), name="band")
    # Bung caps on top
    mb.add_cylinder(0.036, 0.036, 0.03, m_cap, segments=12, pos=(0.14, 0.945, 0.06), name="cap_big")
    mb.add_cylinder(0.018, 0.018, 0.025, m_cap, segments=10, pos=(-0.12, 0.942, -0.08), name="cap_small")

    if "toxic" in mods or "glowing" in mods:
        m_ooze = mb.add_material("toxic_ooze", (105, 245, 50), metallic=0.05, roughness=0.2, emissive_rgb=(105, 245, 50), emissive_strength=1.3)
        mb.add_cylinder(0.26, 0.26, 0.02, m_ooze, segments=18, pos=(0, 0.935, 0), name="ooze")


def _build_crate(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_wood = mb.add_material("crate_wood", spec.primary_color, metallic=0.05, roughness=0.82)
    m_frame = mb.add_material("crate_frame", spec.secondary_color, metallic=0.08, roughness=0.78)
    m_iron = mb.add_material("iron_braces", spec.accent_color, metallic=0.82, roughness=0.40)

    # Inner body
    mb.add_box((0.92, 0.92, 0.92), m_wood, pos=(0, 0.50, 0), name="crate_core")
    # Outer frame rails (12 edges)
    t = 0.09
    for sy in (0.06, 0.94):
        for sz in (-0.455, 0.455):
            mb.add_box((1.0, t, t), m_frame, pos=(0, sy, sz), name="rail_x")
        for sx in (-0.455, 0.455):
            mb.add_box((t, t, 1.0), m_frame, pos=(sx, sy, 0), name="rail_z")
    for sx in (-0.455, 0.455):
        for sz in (-0.455, 0.455):
            mb.add_box((t, 0.98, t), m_frame, pos=(sx, 0.50, sz), name="post_y")
            # Corner metal brackets
            for sy in (0.06, 0.94):
                mb.add_box((0.12, 0.12, 0.12), m_iron, pos=(sx, sy, sz), name="corner")
    # Diagonal cross braces on front/back
    for sz in (-0.46, 0.46):
        mb.add_box((1.12, 0.08, 0.04), m_frame, pos=(0, 0.50, sz), rot=(0, 0, 45), name="diag")


def _build_ammo_box(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_case = mb.add_material("ammo_steel", spec.primary_color, metallic=0.68, roughness=0.48)
    m_dark = mb.add_material("latch", spec.secondary_color, metallic=0.80, roughness=0.38)
    m_stencil = mb.add_material("stencil", spec.accent_color, metallic=0.1, roughness=0.6)

    mb.add_box((0.36, 0.22, 0.18), m_case, pos=(0, 0.11, 0), name="case_body")
    mb.add_box((0.38, 0.04, 0.20), m_case, pos=(0, 0.23, 0), name="lid")
    # Handle
    mb.add_box((0.14, 0.016, 0.022), m_dark, pos=(0, 0.285, 0), name="handle_top")
    for sx in (-0.065, 0.065):
        mb.add_box((0.016, 0.04, 0.022), m_dark, pos=(sx, 0.265, 0), name="handle_post")
    # Clasp & yellow stencil stripe
    mb.add_box((0.036, 0.08, 0.026), m_dark, pos=(-0.185, 0.18, 0), name="clasp")
    mb.add_box((0.22, 0.035, 0.184), m_stencil, pos=(0, 0.12, 0), name="stencil_band")


def _build_lamp(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_metal = mb.add_material("lamp_metal", spec.primary_color, metallic=0.82, roughness=0.38)
    m_chain = mb.add_material("chain", spec.secondary_color, metallic=0.78, roughness=0.45)
    m_bulb = mb.add_material("bulb", spec.accent_color, metallic=0.0, roughness=0.15, emissive_rgb=spec.accent_color, emissive_strength=1.8)

    # Hanging industrial shade (lathe)
    profile = [(0.05, 0.56), (0.07, 0.52), (0.12, 0.44), (0.28, 0.34), (0.30, 0.31), (0.28, 0.30), (0.06, 0.46)]
    mb.add_lathe(profile, m_metal, segments=24, name="shade")
    # Rod / chain + ceiling canopy
    mb.add_cylinder(0.015, 0.015, 0.42, m_chain, segments=10, pos=(0, 0.77, 0), name="rod")
    mb.add_cylinder(0.08, 0.05, 0.05, m_metal, segments=16, pos=(0, 0.98, 0), name="canopy")
    # Glowing bulb
    mb.add_sphere(0.075, m_bulb, rings=10, sectors=14, pos=(0, 0.35, 0), name="bulb")


def _build_medkit_3d(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_box = mb.add_material("white_case", (230, 232, 236), metallic=0.15, roughness=0.45)
    m_cross = mb.add_material("red_cross", (205, 34, 38), metallic=0.05, roughness=0.45)
    m_trim = mb.add_material("trim", (64, 68, 76), metallic=0.7, roughness=0.4)

    mb.add_box((0.38, 0.28, 0.14), m_box, pos=(0, 0.14, 0), name="case")
    mb.add_box((0.14, 0.025, 0.03), m_trim, pos=(0, 0.32, 0), name="handle")
    for sx in (-0.065, 0.065):
        mb.add_box((0.022, 0.05, 0.03), m_trim, pos=(sx, 0.295, 0), name="handle_leg")
    # Raised cross on front & back
    for sz in (-0.074, 0.074):
        mb.add_box((0.05, 0.15, 0.012), m_cross, pos=(0, 0.14, sz), name="cross_v")
        mb.add_box((0.15, 0.05, 0.012), m_cross, pos=(0, 0.14, sz), name="cross_h")


def _build_barricade(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_wood = mb.add_material("planks", spec.primary_color, metallic=0.05, roughness=0.86)
    m_metal = mb.add_material("steel", spec.secondary_color, metallic=0.75, roughness=0.45)
    m_stripe = mb.add_material("hazard", (228, 182, 28), metallic=0.1, roughness=0.6)

    for sx in (-0.65, 0.65):
        mb.add_box((0.10, 1.05, 0.10), m_metal, pos=(sx, 0.48, -0.18), rot=(18, 0, 0), name="leg_f")
        mb.add_box((0.10, 1.05, 0.10), m_metal, pos=(sx, 0.48, 0.18), rot=(-18, 0, 0), name="leg_b")
    for i, y in enumerate([0.36, 0.62, 0.86]):
        mat = m_stripe if i == 2 else m_wood
        mb.add_box((1.75, 0.16, 0.06), mat, pos=(0, y, 0), rot=(0, 0, rng.uniform(-1.5, 1.5)), name=f"plank_{i}")


def _build_pillar(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_stone = mb.add_material("stone", spec.primary_color, metallic=0.05, roughness=0.86)
    m_trim = mb.add_material("trim", spec.secondary_color, metallic=0.1, roughness=0.78)
    mb.add_box((0.76, 0.22, 0.76), m_trim, pos=(0, 0.11, 0), name="plinth")
    mb.add_cylinder(0.28, 0.31, 2.36, m_stone, segments=16, pos=(0, 1.40, 0), name="shaft")
    mb.add_box((0.78, 0.22, 0.78), m_trim, pos=(0, 2.69, 0), name="capital")


def _build_fence(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_iron = mb.add_material("wrought_iron", spec.primary_color, metallic=0.85, roughness=0.45)
    for sx in (-0.95, 0.95):
        mb.add_box((0.08, 1.48, 0.08), m_iron, pos=(sx, 0.74, 0), name="post")
        mb.add_sphere(0.06, m_iron, rings=6, sectors=10, pos=(sx, 1.52, 0), name="finial")
    for y in (0.28, 1.18):
        mb.add_box((1.90, 0.04, 0.04), m_iron, pos=(0, y, 0), name="rail")
    for x in np.linspace(-0.76, 0.76, 9):
        mb.add_cylinder(0.014, 0.014, 1.32, m_iron, segments=8, pos=(float(x), 0.70, 0), name="picket")
        mb.add_cylinder(0.0, 0.028, 0.10, m_iron, segments=6, pos=(float(x), 1.40, 0), name="spear")


def _build_tombstone(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_stone = mb.add_material("granite", spec.primary_color, metallic=0.05, roughness=0.88)
    m_moss = mb.add_material("moss", (58, 96, 48), metallic=0.02, roughness=0.95)
    mb.add_box((0.74, 0.16, 0.34), m_stone, pos=(0, 0.08, 0), name="base")
    mb.add_box((0.58, 0.88, 0.18), m_stone, pos=(0, 0.60, 0), rot=(0, 0, rng.uniform(-3.0, 3.0)), taper_top=(0.86, 0.9), name="slab")
    mb.add_cylinder(0.25, 0.25, 0.18, m_stone, segments=16, pos=(0, 1.02, 0), rot=(90, 0, 0), name="arch")
    if "mossy" in spec.modifiers:
        mb.add_sphere(0.14, m_moss, rings=6, sectors=10, pos=(-0.22, 0.20, 0.10), scale=(1.2, 0.6, 0.8), name="moss_patch")


def _build_tree(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_bark = mb.add_material("bark", (96, 64, 38), metallic=0.02, roughness=0.92)
    foliage_col = spec.primary_color if spec.primary_color != (124, 132, 142) else (48, 108, 44)
    m_leaf = mb.add_material("foliage", foliage_col, metallic=0.02, roughness=0.88)

    mb.add_cylinder(0.14, 0.24, 1.6, m_bark, segments=10, pos=(0, 0.8, 0), name="trunk")
    # Layered pine/stylized canopy tiers
    for i, (r, h, y) in enumerate([(1.05, 1.15, 1.75), (0.82, 1.05, 2.45), (0.55, 0.92, 3.05)]):
        mb.add_cylinder(0.02, r, h, m_leaf, segments=10, pos=(0, y, 0), name=f"canopy_{i}")


def _build_rock(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_rock = mb.add_material("rock", spec.primary_color, metallic=0.06, roughness=0.90)
    mb.add_sphere(0.55, m_rock, rings=9, sectors=12, pos=(0, 0.36, 0), scale=(1.25, 0.78, 1.05), noise_amp=0.28, rng=rng, name="boulder_main")
    mb.add_sphere(0.32, m_rock, rings=7, sectors=10, pos=(0.45, 0.20, 0.22), scale=(1.1, 0.75, 0.9), noise_amp=0.24, rng=rng, name="boulder_sub")


def _build_table(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_top = mb.add_material("table_top", spec.primary_color, metallic=0.08, roughness=0.72)
    m_leg = mb.add_material("table_legs", spec.secondary_color, metallic=0.65, roughness=0.45)
    mb.add_box((1.50, 0.08, 0.80), m_top, pos=(0, 0.78, 0), name="top")
    for sx in (-0.66, 0.66):
        for sz in (-0.32, 0.32):
            mb.add_box((0.08, 0.74, 0.08), m_leg, pos=(sx, 0.37, sz), name="leg")


def _build_bottle_3d(mb: MeshBuilder, spec: AssetSpec, rng: np.random.Generator) -> None:
    m_glass = mb.add_material("bottle_glass", spec.primary_color, metallic=0.12, roughness=0.15,
                              emissive_rgb=spec.primary_color if "glowing" in spec.modifiers else None, emissive_strength=0.6)
    m_cap = mb.add_material("cap", spec.accent_color, metallic=0.75, roughness=0.35)
    profile = [(0.0, 0.0), (0.075, 0.0), (0.08, 0.02), (0.08, 0.20), (0.065, 0.25), (0.028, 0.31), (0.028, 0.39), (0.033, 0.40), (0.024, 0.40)]
    mb.add_lathe(profile, m_glass, segments=20, name="bottle")
    mb.add_cylinder(0.032, 0.032, 0.022, m_cap, segments=16, pos=(0, 0.41, 0), name="cap")


def generate_model_3d(spec: AssetSpec, out_dir: Path) -> Dict[str, str]:
    """Generate a 3D procedural asset (.glb, .obj, and preview PNG)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = seed_varied_spec(spec)
    rng = np.random.default_rng(spec.seed)
    mb = MeshBuilder()

    arch = spec.archetype
    if arch == "pistol":
        _build_pistol(mb, spec, rng)
    elif arch == "revolver":
        _build_revolver(mb, spec, rng)
    elif arch == "shotgun":
        _build_shotgun(mb, spec, rng)
    elif arch in ("smg", "rifle", "sniper"):
        _build_rifle_or_smg(mb, spec, rng, variant=arch)
    elif arch in ("sword", "axe", "knife"):
        _build_melee(mb, spec, rng, kind=arch)
    elif arch == "zombie":
        _build_zombie(mb, spec, rng)
    elif arch == "soldier":
        _build_soldier(mb, spec, rng)
    elif arch == "robot":
        _build_robot(mb, spec, rng)
    elif arch == "turret":
        _build_turret(mb, spec, rng)
    elif arch == "barrel":
        _build_barrel(mb, spec, rng)
    elif arch == "crate":
        _build_crate(mb, spec, rng)
    elif arch == "ammo_box":
        _build_ammo_box(mb, spec, rng)
    elif arch == "lamp":
        _build_lamp(mb, spec, rng)
    elif arch == "medkit_3d":
        _build_medkit_3d(mb, spec, rng)
    elif arch == "barricade":
        _build_barricade(mb, spec, rng)
    elif arch == "pillar":
        _build_pillar(mb, spec, rng)
    elif arch == "fence":
        _build_fence(mb, spec, rng)
    elif arch == "tombstone":
        _build_tombstone(mb, spec, rng)
    elif arch == "tree":
        _build_tree(mb, spec, rng)
    elif arch == "rock":
        _build_rock(mb, spec, rng)
    elif arch == "table":
        _build_table(mb, spec, rng)
    elif arch == "bottle_3d":
        _build_bottle_3d(mb, spec, rng)
    elif arch == "car":
        build_vehicle(mb, spec, rng)
    elif arch == "building":
        build_building(mb, spec, rng)
    elif arch == "quadruped":
        build_quadruped(mb, spec, rng)
    else:
        _build_crate(mb, spec, rng)

    # Per-seed proportions, so seed 1 and seed 2 of the same prop are not the same mesh.
    sx, sy, sz = seed_scale_jitter(spec.seed, arch)
    for part in mb.parts:
        part.positions = (part.positions * np.array([sx, sy, sz], dtype=np.float32)).astype(np.float32)

    slug = spec.filename_slug
    files_extra: Dict[str, str] = {}
    hint = getattr(mb, "skeleton_hint", None)
    if hint:
        # The builder knows exactly where its joints are: save them so auto-rig uses them instead of guessing.
        k = np.array([sx, sy, sz])
        for b in hint:
            b["head"] = [round(float(v), 4) for v in np.asarray(b["head"]) * k]
            b["tail"] = [round(float(v), 4) for v in np.asarray(b["tail"]) * k]
        skel_path = out_dir / f"{slug}_skeleton.json"
        skel_path.write_text(json.dumps({"dimension": "3d", "preset": "humanoid", "bones": hint}, indent=1), encoding="utf-8")
        files_extra["skeleton"] = str(skel_path)
    glb_path = mb.export_glb(out_dir / f"{slug}.glb")
    obj_path = mb.export_obj(out_dir / f"{slug}.obj")
    preview_path = mb.render_preview(out_dir / f"{slug}_preview.png", size=512)

    return {
        "glb": str(glb_path),
        "obj": str(obj_path),
        "preview": str(preview_path),
        "stats": mb.stats(),
        **files_extra,
    }
