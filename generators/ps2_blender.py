"""Pro Hand-Crafted PS2 / Early-PS3 Blender 5.2 Pipeline (Zero-Floating-Parts Edition):
  1. Refined PS2/PS3 anatomy (molded combat boots, sculpted palms+fingers, refined face/jaw/brow/teeth)
  2. Anatomical Socket System (`SOCKETS` + `attach_to_socket()` + `build_ps2_armor_set()`) so AI models
     NEVER guess floating XYZ coordinates or oversized blocks!
  3. Automatic BVHTree Floating-Island Snapper: guarantees ZERO floating disconnected parts!
  4. Real 3-Map Cycles Baking (1024px Albedo+AO+Z-Dirt+EdgeWear + Tangent Normal + Roughness packed in .glb)
  5. Blender Armature + ARMATURE_AUTO + Unweighted-Vertex Repair (guarantees ZERO frozen/shifting parts when walking!)
  6. High-Contrast 3-Point Key + Cool Rim EEVEE Studio Render + Post-Bake UnsharpMask
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image, ImageEnhance, ImageFilter

from .blender_backend import detect_gpu_vram, find_blender_exe
from .gpu_queue import gpu_slot, is_low_vram_mode
from .prompt_parser import AssetSpec


BLENDER_PS2_SCRIPT = r'''
import bpy, bmesh, math, json, os, sys
from mathutils import Vector, Euler
from mathutils.bvhtree import BVHTree

argv = sys.argv
cfg_path = argv[argv.index("--") + 1]
with open(cfg_path, "r", encoding="utf-8") as f:
    CFG = json.load(f)

OUT_GLB = CFG["out_glb"]
OUT_PREVIEW = CFG["out_preview"]
OUT_ALBEDO = CFG["out_albedo"]
OUT_NORMAL = CFG["out_normal"]
OUT_ROUGH = CFG["out_rough"]
ARCH = CFG["archetype"]
PROMPT = str(CFG.get("prompt", ""))
MODS = set(CFG.get("modifiers", []))
C1 = [c / 255.0 for c in CFG["primary_color"]]
C2 = [c / 255.0 for c in CFG["secondary_color"]]
C3 = [c / 255.0 for c in CFG["accent_color"]]
TEX_SIZE = int(CFG.get("tex_size", 1024))
BAKE_SAMPLES = int(CFG.get("bake_samples", 16))
AO_SAMPLES = int(CFG.get("ao_samples", 12))
BAKE_MARGIN = int(CFG.get("bake_margin", 6))
ADD_RIG_ANIM = bool(CFG.get("add_rig_anim", True))
USE_GPU_BAKE = bool(CFG.get("use_gpu_bake", False))
CUSTOM_BPY = CFG.get("custom_bpy", "")

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# Global socket registry populated by build_ps2_humanoid() / build_ps2_weapon() / build_ps2_quadruped()
SOCKETS = {}
# (max offset from socket, max part size) in metres. Humanoid scale by default; weapons shrink it.
SOCKET_LIMITS = (0.12, 0.42)
_MAIN_BODY_OBJ = None


def srgb_to_lin(c):
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]


def make_handcrafted_material(
    name,
    base_rgb,
    metallic=0.1,
    roughness=0.72,
    tex_kind="skin",
    edge_wear=0.45,
    grime=0.60,
    bump_strength=0.45,
    emissive_rgb=None,
    allow_blood=True,
):
    """Build a sharp, directional PS2/PS3 shader with Z-dirt gradient, AO crevices, edge-wear Pointiness, and bump."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    if tex_kind == "wood":
        mapping.inputs["Scale"].default_value = (1.5, 10.0, 2.0)
    elif tex_kind == "metal":
        mapping.inputs["Scale"].default_value = (12.0, 2.5, 12.0)
    elif tex_kind == "cloth":
        mapping.inputs["Scale"].default_value = (18.0, 18.0, 18.0)
    else:
        mapping.inputs["Scale"].default_value = (6.0, 6.0, 6.0)
    nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])

    n_macro = nt.nodes.new("ShaderNodeTexNoise")
    n_macro.inputs["Scale"].default_value = 6.5 if tex_kind in ("skin", "cloth") else 9.0
    n_macro.inputs["Detail"].default_value = 10.0
    n_macro.inputs["Roughness"].default_value = 0.72
    nt.links.new(mapping.outputs["Vector"], n_macro.inputs["Vector"])

    n_micro = nt.nodes.new("ShaderNodeTexNoise")
    n_micro.inputs["Scale"].default_value = 38.0 if tex_kind == "cloth" else 28.0
    n_micro.inputs["Detail"].default_value = 12.0
    n_micro.inputs["Roughness"].default_value = 0.78
    nt.links.new(mapping.outputs["Vector"], n_micro.inputs["Vector"])

    lin_base = srgb_to_lin(base_rgb)
    # Painted metal: a saturated colour (red barrel, yellow generator, police car) is a paint layer, which is
    # dielectric. Left at metallic 0.7 it only tints reflections of the dark environment and renders muddy
    # brown/purple (the AI's "red fuel barrel" was 1% red and failed the colour check 3 times). Keep bare
    # steel greys metallic; give paints low metal and a lighter noise floor so the hue survives.
    _mx, _mn = max(base_rgb), min(base_rgb)
    _sat = (_mx - _mn) / max(_mx, 1e-6)
    painted = _sat > 0.35 and _mx > 0.15 and emissive_rgb is None
    if painted and metallic > 0.3:
        metallic = 0.18
    lin_dark = [v * (0.6 if painted else 0.35) for v in lin_base]
    mix_var = nt.nodes.new("ShaderNodeMix")
    mix_var.data_type = "RGBA"
    mix_var.inputs["A"].default_value = (*lin_dark, 1.0)
    mix_var.inputs["B"].default_value = (*lin_base, 1.0)
    nt.links.new(n_macro.outputs["Fac"], mix_var.inputs["Factor"])

    # Vertical Z-height dirt/mud gradient
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    z_ramp = nt.nodes.new("ShaderNodeValToRGB")
    z_ramp.color_ramp.elements[0].position = 0.0
    z_ramp.color_ramp.elements[0].color = (0.38, 0.34, 0.30, 1.0)
    z_ramp.color_ramp.elements[1].position = 0.45
    z_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(sep.outputs["Z"], z_ramp.inputs["Fac"])

    mix_z = nt.nodes.new("ShaderNodeMix")
    mix_z.data_type = "RGBA"
    mix_z.blend_type = "MULTIPLY"
    mix_z.inputs["Factor"].default_value = 0.4 if painted else 0.65
    nt.links.new(mix_var.outputs["Result"], mix_z.inputs["A"])
    nt.links.new(z_ramp.outputs["Color"], mix_z.inputs["B"])

    # AO crevice darkening
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = AO_SAMPLES
    ao.inputs["Distance"].default_value = 0.24
    nt.links.new(mix_z.outputs["Result"], ao.inputs["Color"])

    mix_ao = nt.nodes.new("ShaderNodeMix")
    mix_ao.data_type = "RGBA"
    mix_ao.blend_type = "MULTIPLY"
    mix_ao.inputs["Factor"].default_value = grime
    nt.links.new(mix_z.outputs["Result"], mix_ao.inputs["A"])
    nt.links.new(ao.outputs["AO"], mix_ao.inputs["B"])

    # Edge-wear highlight
    geom = nt.nodes.new("ShaderNodeNewGeometry")
    eramp = nt.nodes.new("ShaderNodeValToRGB")
    # Low-poly cylinders/spheres have Pointiness ~0.52-0.56 on every vertex, so the old 0.505-0.585 ramp marked
    # whole barrels and pipes as "worn edge" and painted them mostly silver (red barrel baked to beige).
    eramp.color_ramp.elements[0].position = 0.565
    eramp.color_ramp.elements[0].color = (0, 0, 0, 1)
    eramp.color_ramp.elements[1].position = 0.64
    eramp.color_ramp.elements[1].color = (1, 1, 1, 1)
    nt.links.new(geom.outputs["Pointiness"], eramp.inputs["Fac"])

    mix_edge = nt.nodes.new("ShaderNodeMix")
    mix_edge.data_type = "RGBA"
    wear_col = (0.68, 0.70, 0.74, 1.0) if tex_kind == "metal" else (min(1.0, lin_base[0]*1.85+0.12), min(1.0, lin_base[1]*1.85+0.12), min(1.0, lin_base[2]*1.85+0.12), 1.0)
    mix_edge.inputs["B"].default_value = wear_col
    nt.links.new(mix_ao.outputs["Result"], mix_edge.inputs["A"])

    # Patchy chips instead of a uniform rim: wear only where the micro noise is high
    chip = nt.nodes.new("ShaderNodeMapRange")
    chip.inputs["From Min"].default_value = 0.45
    chip.inputs["From Max"].default_value = 0.62
    nt.links.new(n_micro.outputs["Fac"], chip.inputs["Value"])
    edge_chip = nt.nodes.new("ShaderNodeMath")
    edge_chip.operation = "MULTIPLY"
    nt.links.new(eramp.outputs["Color"], edge_chip.inputs[0])
    nt.links.new(chip.outputs["Result"], edge_chip.inputs[1])
    edge_mul = nt.nodes.new("ShaderNodeMath")
    edge_mul.operation = "MULTIPLY"
    edge_mul.inputs[1].default_value = edge_wear
    nt.links.new(edge_chip.outputs["Value"], edge_mul.inputs[0])
    nt.links.new(edge_mul.outputs["Value"], mix_edge.inputs["Factor"])

    col_out = mix_edge.outputs["Result"]

    r_map = nt.nodes.new("ShaderNodeMapRange")
    r_map.inputs["From Min"].default_value = 0.25
    r_map.inputs["From Max"].default_value = 0.78
    r_map.inputs["To Min"].default_value = max(0.12, roughness - 0.22)
    r_map.inputs["To Max"].default_value = min(0.98, roughness + 0.18)
    nt.links.new(n_macro.outputs["Fac"], r_map.inputs["Value"])
    rough_out = r_map.outputs["Result"]

    if allow_blood and "bloody" in MODS:
        bn = nt.nodes.new("ShaderNodeTexNoise")
        bn.inputs["Scale"].default_value = 6.2
        bn.inputs["Detail"].default_value = 8.0
        nt.links.new(tc.outputs["Object"], bn.inputs["Vector"])
        br = nt.nodes.new("ShaderNodeValToRGB")
        br.color_ramp.elements[0].position = 0.59
        br.color_ramp.elements[0].color = (0, 0, 0, 1)
        br.color_ramp.elements[1].position = 0.635
        br.color_ramp.elements[1].color = (1, 1, 1, 1)
        nt.links.new(bn.outputs["Fac"], br.inputs["Fac"])

        mix_b = nt.nodes.new("ShaderNodeMix")
        mix_b.data_type = "RGBA"
        mix_b.inputs["B"].default_value = (0.12, 0.006, 0.006, 1.0)
        nt.links.new(col_out, mix_b.inputs["A"])
        nt.links.new(br.outputs["Color"], mix_b.inputs["Factor"])
        col_out = mix_b.outputs["Result"]

        mix_br = nt.nodes.new("ShaderNodeMix")
        mix_br.data_type = "FLOAT"
        mix_br.inputs["B"].default_value = 0.16
        nt.links.new(rough_out, mix_br.inputs["A"])
        nt.links.new(br.outputs["Color"], mix_br.inputs["Factor"])
        rough_out = mix_br.outputs["Result"]

    nt.links.new(col_out, bsdf.inputs["Base Color"])
    nt.links.new(rough_out, bsdf.inputs["Roughness"])
    bsdf.inputs["Metallic"].default_value = metallic
    # PS3-Grade Specular & Clearcoat rim sheen on metals, vehicles & wet surfaces!
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.62 if tex_kind in ("metal", "skin") else 0.50
    if "Coat Weight" in bsdf.inputs and (metallic > 0.45 or roughness < 0.35):
        bsdf.inputs["Coat Weight"].default_value = 0.35
        if "Coat Roughness" in bsdf.inputs:
            bsdf.inputs["Coat Roughness"].default_value = 0.14

    b_add = nt.nodes.new("ShaderNodeMath")
    b_add.operation = "ADD"
    nt.links.new(n_macro.outputs["Fac"], b_add.inputs[0])
    b_scale = nt.nodes.new("ShaderNodeMath")
    b_scale.operation = "MULTIPLY"
    b_scale.inputs[1].default_value = 0.65
    nt.links.new(n_micro.outputs["Fac"], b_scale.inputs[0])
    nt.links.new(b_scale.outputs["Value"], b_add.inputs[1])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.015
    nt.links.new(b_add.outputs["Value"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    if emissive_rgb is not None:
        lin_em = srgb_to_lin(emissive_rgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*lin_em, 1.0)
            bsdf.inputs["Emission Strength"].default_value = 3.2

    return mat


def add_part(name, kind, size, loc, rot_deg=(0, 0, 0), mat=None, bevel_w=0.005, segs=16,
             emissive_rgb=None, base_rgb=None, color=None, metallic=None, roughness=None, **_ignored):
    # The local model sometimes passes material settings straight to add_part
    # ("unexpected keyword argument 'emissive_rgb'" failed a build): turn them into a material.
    if mat is None and (emissive_rgb is not None or base_rgb is not None or color is not None):
        def _unit(c3):
            c3 = list(c3)[:3]
            return [v / 255.0 for v in c3] if max(c3) > 1.0 else c3
        _rgb = _unit(base_rgb or color or emissive_rgb)
        emissive_rgb = _unit(emissive_rgb) if emissive_rgb is not None else None
        mat = make_handcrafted_material(f"{name}_mat", list(_rgb)[:3], metallic=0.1 if metallic is None else metallic,
                                        roughness=0.5 if roughness is None else roughness, tex_kind="metal",
                                        emissive_rgb=emissive_rgb, allow_blood=False)
    if _ignored:
        print(f"[add_part] ignored unknown arguments: {sorted(_ignored)}")
    if isinstance(size, (int, float)):
        size = (float(size), float(size), float(size)) if kind == "box" else (float(size), float(size)) if kind in ("cylinder", "cone") else (float(size),)
    if kind == "box":
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        obj = bpy.context.active_object
        obj.scale = size
    elif kind == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=size[0], depth=size[1], location=loc)
        obj = bpy.context.active_object
    elif kind == "cone":
        bpy.ops.mesh.primitive_cone_add(vertices=segs, radius1=size[0], radius2=0.002, depth=size[1], location=loc)
        obj = bpy.context.active_object
    elif kind == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=max(8, segs//2), radius=size[0], location=loc)
        obj = bpy.context.active_object
        if len(size) == 3:
            obj.scale = (1.0, size[1]/max(size[0], 1e-4), size[2]/max(size[0], 1e-4))
    else:
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        obj = bpy.context.active_object
        obj.scale = size

    obj.name = name
    obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    if bevel_w > 0 and kind in ("box", "cylinder"):
        bev = obj.modifiers.new(name="Bevel", type="BEVEL")
        bev.width = min(bevel_w, min(size) * 0.25 if isinstance(size, (list, tuple)) else bevel_w)
        bev.segments = 2
        bpy.ops.object.modifier_apply(modifier=bev.name)

    if mat is not None:
        obj.data.materials.append(mat)
    return obj


# ---------------------------------------------------------------------------
# ANATOMICAL SOCKET ATTACHMENT API (Prevents Floating & Oversized Parts!)
# ---------------------------------------------------------------------------

_BBOX_SOCKET_ALIASES = {"head": "top", "roof": "top", "lid": "top", "crown": "top", "bottom": "base", "feet": "base",
                        "ground": "base", "chest": "front", "face": "front", "rear": "back", "spine": "back",
                        "hand_l": "left", "hand_r": "right", "body": "center", "torso": "center", "core": "center"}


def _bbox_sockets():
    """Props, buildings, vehicles and foliage have no anatomy, but the local model reaches for
    attach_to_socket('head'/'back'/...) on them anyway (hydrant and watchtower both failed attempt 1 on it).
    Give such assets bounding-box sockets so the natural call works: top, base, front (+Y, the glTF -Z
    forward), back, left (+X), right, center, plus anatomy-style aliases. Limits scale with the asset."""
    global SOCKET_LIMITS
    import mathutils
    pts = [o.matrix_world @ mathutils.Vector(c) for o in bpy.data.objects if o.type == "MESH" for c in o.bound_box]
    if not pts:
        return
    mn = [min(p[i] for p in pts) for i in range(3)]
    mx = [max(p[i] for p in pts) for i in range(3)]
    cx, cy, cz = ((mn[i] + mx[i]) * 0.5 for i in range(3))
    SOCKETS.update({
        "top": (cx, cy, mx[2]), "base": (cx, cy, mn[2]), "center": (cx, cy, cz),
        "front": (cx, mx[1], cz), "back": (cx, mn[1], cz), "left": (mx[0], cy, cz), "right": (mn[0], cy, cz),
    })
    for alias, real in _BBOX_SOCKET_ALIASES.items():
        SOCKETS.setdefault(alias, SOCKETS[real])
    dim = max(mx[i] - mn[i] for i in range(3))
    SOCKET_LIMITS = (max(0.12, dim * 0.5), max(0.42, dim * 0.6))


def _resolve_socket(name):
    """The local model guesses socket names ('shoulder_l' on a truck, 'blade' on a knife: 3 failed builds in
    one training run). Map a guess to a real socket: close spelling first, then the side suffix, then a
    keyword family, then the top of the asset. Returns None only when there are no sockets at all."""
    import difflib
    n = str(name).lower().strip()
    keys = sorted(SOCKETS)
    if not keys:
        return None
    hit = difflib.get_close_matches(n, keys, n=1, cutoff=0.75)
    if hit:
        return hit[0]
    parts = [k for k in keys if n in k or k in n]
    side = "_l" if n.endswith(("_l", "left", ".l")) else ("_r" if n.endswith(("_r", "right", ".r")) else "")
    if side:
        same = [k for k in parts if k.endswith(side)] or [k for k in keys if k.endswith(side)]
        if same:
            return same[0]
        if ("left" if side == "_l" else "right") in SOCKETS:
            return "left" if side == "_l" else "right"
    if parts:
        return parts[0]
    families = (("muzzle", ("blade", "tip", "barrel", "muzzle", "point", "nose", "edge")),
                ("top", ("top", "head", "turret", "roof", "lid", "crown", "cap", "antenna", "sight", "scope", "rail")),
                ("base", ("base", "bottom", "foot", "feet", "leg", "wheel", "ground")),
                ("front", ("front", "face", "chest", "grille", "hood", "headlight")),
                ("back", ("back", "rear", "spine", "tail", "exhaust")),
                ("grip", ("grip", "handle", "hilt", "pommel", "guard")))
    for target, words in families:
        if any(w in n for w in words):
            for cand in (target, "top" if target == "muzzle" else None):
                if cand and cand in SOCKETS:
                    return cand
    for fallback in ("top", "center", "chest", "head"):
        if fallback in SOCKETS:
            return fallback
    return keys[0]


def attach_to_socket(socket_name, kind="box", size=(0.12, 0.12, 0.12), offset=(0, 0, 0), rot_deg=(0, 0, 0), mat=None, bevel_w=0.008, segs=16, name=None):
    """Attach any custom gear/armor/spike/horn FLUSH onto a named anatomical body socket with safe bounds."""
    if socket_name not in SOCKETS and not SOCKETS:
        _bbox_sockets()
    if socket_name not in SOCKETS and SOCKETS:
        resolved = _resolve_socket(socket_name)
        if resolved:
            print(f"[sockets] '{socket_name}' -> '{resolved}'")
            socket_name = resolved
    if socket_name not in SOCKETS:
        if not SOCKETS:
            raise ValueError(
                f"attach_to_socket('{socket_name}') failed: this asset has no sockets. Sockets only exist after "
                "build_ps2_humanoid / build_ps2_weapon / build_ps2_quadruped. For props use add_part(name, kind, size, location, ...) "
                "with explicit coordinates instead."
            )
        raise ValueError(f"Unknown socket '{socket_name}'. Available sockets for this asset: {sorted(SOCKETS)}")
    base = SOCKETS[socket_name]
    max_off, max_size = SOCKET_LIMITS
    # Clamp offset so parts can never float far off the body!
    ox = max(-max_off, min(max_off, float(offset[0])))
    oy = max(-max_off, min(max_off, float(offset[1])))
    oz = max(-max_off, min(max_off, float(offset[2])))
    # Clamp size so an AI never spawns giant cubes on a shoulder or a pistol slide!
    if isinstance(size, (int, float)):
        clamped_size = (max(0.002, min(max_size * 0.67, float(size))),)
    else:
        clamped_size = tuple(max(0.002, min(max_size, float(v))) for v in size)
    loc = (base[0] + ox, base[1] + oy, base[2] + oz)
    return add_part(name or f"Att_{socket_name}", kind, clamped_size, loc, rot_deg=rot_deg, mat=mat, bevel_w=bevel_w, segs=segs)


def build_ps2_armor_set(style="spiked", mat_primary=None, mat_accent=None):
    """Kitbash flush, game-ready PS2/PS3 armor directly onto SOCKETS (zero floating parts!)."""
    if not SOCKETS:
        return []
    m1 = mat_primary or make_handcrafted_material("ArmorSteel", [0.34, 0.36, 0.38], metallic=0.85, roughness=0.35, tex_kind="metal", edge_wear=0.75)
    m2 = mat_accent or make_handcrafted_material("ArmorTrim", [0.55, 0.32, 0.18], metallic=0.72, roughness=0.42, tex_kind="metal", edge_wear=0.65)
    created = []

    # Sculpted contoured shoulder pauldrons (embedded snugly into shoulders)
    for side, sgn in (("l", -1), ("r", 1)):
        sname = f"shoulder_{side}"
        created.append(attach_to_socket(sname, "sphere", (0.115, 0.13, 0.095), offset=(sgn*0.02, 0.0, 0.025), rot_deg=(0, sgn*-18, 0), mat=m1, bevel_w=0, segs=16, name=f"Pauldron_{side}"))
        if style == "spiked":
            for si, (ox, oz, ry) in enumerate([(sgn*0.05, 0.09, sgn*-22), (sgn*0.09, 0.05, sgn*-48), (sgn*0.02, 0.10, sgn*-6)]):
                created.append(attach_to_socket(sname, "cone", (0.018, 0.085), offset=(ox, 0.0, oz), rot_deg=(0, ry, 0), mat=m2, bevel_w=0, segs=10, name=f"Spike_{side}_{si}"))

    # Contoured chestplate & backplate
    created.append(attach_to_socket("chest", "box", (0.34, 0.24, 0.28), offset=(0, -0.02, -0.04), mat=m1, bevel_w=0.022, name="ChestPlate"))
    created.append(attach_to_socket("chest", "box", (0.24, 0.04, 0.08), offset=(0, -0.12, 0.02), mat=m2, bevel_w=0.008, name="ChestEmblem"))

    # Forearm bracers & knee guards
    for side, sgn in (("l", -1), ("r", 1)):
        created.append(attach_to_socket(f"forearm_{side}", "cylinder", (0.068, 0.14), offset=(0, 0, 0), rot_deg=(75 if "zombie" in ARCH else 10, 0, 0), mat=m1, bevel_w=0.008, segs=14, name=f"Bracer_{side}"))
        created.append(attach_to_socket(f"knee_{side}", "sphere", (0.072, 0.055, 0.085), offset=(0, -0.045, 0), mat=m1, bevel_w=0, segs=12, name=f"KneeGuard_{side}"))

    if style in ("tactical", "riot", "knight"):
        created.append(attach_to_socket("helmet", "sphere", (0.142, 0.158, 0.115), offset=(0, 0, 0.02), mat=m1, bevel_w=0, segs=18, name="HelmetDome"))
        created.append(attach_to_socket("face", "box", (0.19, 0.06, 0.055), offset=(0, -0.04, 0.01), mat=m2, bevel_w=0.008, name="HelmetVisor"))
    if style in ("tactical", "hazmat"):
        created.append(attach_to_socket("back", "box", (0.26, 0.14, 0.32), offset=(0, 0.08, -0.04), mat=m2, bevel_w=0.018, name="TacticalPack"))
    return created


# ---------------------------------------------------------------------------
# Refined PS2/PS3 Character Base Mesh + Molded Boots + Real Hands
# ---------------------------------------------------------------------------

def build_ps2_humanoid(is_zombie=True):
    global _MAIN_BODY_OBJ
    is_brute = "heavy" in MODS or "boss" in ARCH
    w_sc = 1.22 if is_brute else 1.0
    h_sc = 1.10 if is_brute else 1.0
    hunch = 0.13 if is_zombie else 0.02

    mesh = bpy.data.meshes.new("BodyBase")
    obj = bpy.data.objects.new("PS2_Character", mesh)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    verts_spec = [
        (0.0, 0.0, 0.92 * h_sc, 0.155 * w_sc, 0.115 * w_sc),
        (0.0, -hunch*0.4, 1.18 * h_sc, 0.165 * w_sc, 0.125 * w_sc),
        (0.0, -hunch*0.9, 1.40 * h_sc, 0.205 * w_sc, 0.135 * w_sc),
        (0.0, -hunch*1.1, 1.54 * h_sc, 0.072, 0.072),
        (0.0, -hunch*1.15, 1.66 * h_sc, 0.08, 0.08),
        (-0.23 * w_sc, -hunch*0.8, 1.40 * h_sc, 0.082 * w_sc, 0.082 * w_sc),
        (-0.31 * w_sc, -0.26 if is_zombie else -0.04, 1.24 * h_sc if is_zombie else 1.14 * h_sc, 0.062 * w_sc, 0.062 * w_sc),
        (-0.29 * w_sc, -0.50 if is_zombie else -0.06, 1.18 * h_sc if is_zombie else 0.90 * h_sc, 0.046 * w_sc, 0.046 * w_sc),
        (0.23 * w_sc, -hunch*0.8, 1.40 * h_sc, 0.082 * w_sc, 0.082 * w_sc),
        (0.31 * w_sc, -0.24 if is_zombie else -0.04, 1.22 * h_sc if is_zombie else 1.14 * h_sc, 0.062 * w_sc, 0.062 * w_sc),
        (0.29 * w_sc, -0.46 if is_zombie else -0.06, 1.12 * h_sc if is_zombie else 0.90 * h_sc, 0.046 * w_sc, 0.046 * w_sc),
        (-0.12 * w_sc, 0.0, 0.88 * h_sc, 0.095 * w_sc, 0.095 * w_sc),
        (-0.13 * w_sc, -0.04, 0.48 * h_sc, 0.072 * w_sc, 0.072 * w_sc),
        (-0.13 * w_sc, 0.02, 0.09, 0.062 * w_sc, 0.072 * w_sc),
        (-0.13 * w_sc, -0.10, 0.06, 0.062 * w_sc, 0.048),
        (0.12 * w_sc, 0.0, 0.88 * h_sc, 0.095 * w_sc, 0.095 * w_sc),
        (0.13 * w_sc, 0.02, 0.48 * h_sc, 0.072 * w_sc, 0.072 * w_sc),
        (0.13 * w_sc, 0.04, 0.09, 0.062 * w_sc, 0.072 * w_sc),
        (0.13 * w_sc, -0.08, 0.06, 0.062 * w_sc, 0.048),
    ]
    edges = [
        (0,1),(1,2),(2,3),(3,4),
        (2,5),(5,6),(6,7),
        (2,8),(8,9),(9,10),
        (0,11),(11,12),(12,13),(13,14),
        (0,15),(15,16),(16,17),(17,18),
    ]
    mesh.from_pydata([(v[0], v[1], v[2]) for v in verts_spec], edges, [])
    mesh.update()

    skin = obj.modifiers.new("Skin", "SKIN")
    skin.use_smooth_shade = True
    for i, sv in enumerate(obj.data.skin_vertices[0].data):
        sv.radius = (verts_spec[i][3], verts_spec[i][4])
        if i == 0:
            sv.use_root = True

    sub = obj.modifiers.new("Subsurf", "SUBSURF")
    sub.levels = 2
    sub.render_levels = 2

    tex = bpy.data.textures.new("SculptWrinkles", type="CLOUDS")
    tex.noise_scale = 0.16
    disp = obj.modifiers.new("Disp", "DISPLACE")
    disp.texture = tex
    disp.strength = 0.020 if is_zombie else 0.010

    dec = obj.modifiers.new("PS2Dec", "DECIMATE")
    dec.ratio = 0.55

    for mod in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=mod.name)

    skin_rgb = C1
    shirt_rgb = C2 if (not is_zombie or max(C2) > 0.15) else [0.24, 0.27, 0.23]
    m_skin = make_handcrafted_material("PS2_Skin", skin_rgb, metallic=0.02, roughness=0.76, tex_kind="skin", bump_strength=0.55)
    m_cloth = make_handcrafted_material("PS2_Cloth", shirt_rgb, metallic=0.04, roughness=0.92, tex_kind="cloth", bump_strength=0.65)
    m_pants = make_handcrafted_material("PS2_Pants", [0.17, 0.18, 0.21], metallic=0.03, roughness=0.92, tex_kind="cloth", bump_strength=0.60)
    m_leather = make_handcrafted_material("PS2_Leather", [0.15, 0.11, 0.09], metallic=0.14, roughness=0.55, tex_kind="leather", edge_wear=0.55, bump_strength=0.45)
    m_brass = make_handcrafted_material("PS2_Brass", [0.76, 0.60, 0.24], metallic=0.88, roughness=0.30, tex_kind="metal", edge_wear=0.70, allow_blood=False)
    m_teeth = make_handcrafted_material("PS2_Teeth", [0.82, 0.78, 0.64], metallic=0.0, roughness=0.35, tex_kind="skin", allow_blood=False)
    m_socket = make_handcrafted_material("PS2_Socket", [0.06, 0.05, 0.05], metallic=0.0, roughness=0.9, tex_kind="skin", allow_blood=False)
    eye_col = [0.45, 0.98, 0.22] if "toxic" in MODS else [0.95, 0.22, 0.12]
    m_eye = make_handcrafted_material("PS2_Eyes", eye_col, metallic=0.0, roughness=0.12, emissive_rgb=eye_col if is_zombie else None, allow_blood=False)

    for _m in (m_skin, m_cloth, m_pants, m_leather):
        obj.data.materials.append(_m)
    for poly in obj.data.polygons:
        zc, xc = poly.center.z, abs(poly.center.x)
        if zc < 0.24:
            poly.material_index = 3
        elif zc < 0.91 * h_sc:
            poly.material_index = 2
        elif zc < 1.48 * h_sc and xc < 0.27 * w_sc:
            poly.material_index = 1
        else:
            poly.material_index = 0

    extras = []
    hc_y = -hunch * 1.15
    hc_z = 1.68 * h_sc

    # Sculpted Head
    extras.append(add_part("Cranium", "sphere", (0.122*w_sc, 0.138*w_sc, 0.132*w_sc), (0, hc_y, hc_z), mat=m_skin, bevel_w=0, segs=18))
    extras.append(add_part("Jaw", "box", (0.132*w_sc, 0.128*w_sc, 0.102*w_sc), (0, hc_y - 0.024, hc_z - 0.086), rot_deg=(8, 0, 3 if is_zombie else 0), mat=m_skin, bevel_w=0.03))
    extras.append(add_part("BrowRidge", "box", (0.168*w_sc, 0.06, 0.028), (0, hc_y - 0.098*w_sc, hc_z + 0.036), mat=m_skin, bevel_w=0.011))
    extras.append(add_part("NoseBridge", "box", (0.028, 0.052, 0.048), (0, hc_y - 0.125*w_sc, hc_z - 0.010), rot_deg=(-18, 0, 0), mat=m_skin, bevel_w=0.008))
    for sx in (-1, 1):
        extras.append(add_part("Ear", "box", (0.024, 0.042, 0.060), (sx * 0.118*w_sc, hc_y + 0.01, hc_z - 0.01), mat=m_skin, bevel_w=0.01))
        extras.append(add_part("EyeSocket", "sphere", (0.026,), (sx * 0.046*w_sc, hc_y - 0.110*w_sc, hc_z + 0.005), mat=m_socket, bevel_w=0, segs=10))
        extras.append(add_part("Eye", "sphere", (0.015,), (sx * 0.046*w_sc, hc_y - 0.124*w_sc, hc_z + 0.005), mat=m_eye, bevel_w=0, segs=10))

    if is_zombie:
        extras.append(add_part("MouthCavity", "box", (0.082*w_sc, 0.048, 0.042), (0, hc_y - 0.102*w_sc, hc_z - 0.070), mat=m_socket, bevel_w=0.006))
        for tx in (-0.024, -0.008, 0.008, 0.024):
            extras.append(add_part("Tooth", "box", (0.011, 0.012, 0.015), (tx*w_sc, hc_y - 0.122*w_sc, hc_z - 0.058), mat=m_teeth, bevel_w=0.002))
        # Tattered open jacket lapels + exposed dark gore wound on zombie chest
        for sx in (-1, 1):
            extras.append(add_part("TatteredLapel", "box", (0.055*w_sc, 0.035, 0.34*h_sc), (sx * 0.115*w_sc, -hunch*0.55 - 0.125*w_sc, 1.22*h_sc), rot_deg=(8, 0, sx * 10), mat=m_cloth, bevel_w=0.008))
        m_gore = make_handcrafted_material("PS2_Gore", [0.36, 0.05, 0.04], metallic=0.08, roughness=0.32, tex_kind="skin", bump_strength=0.6)
        extras.append(add_part("ChestWound", "sphere", (0.082*w_sc, 0.032, 0.075), (0.02*w_sc, -hunch*0.55 - 0.140*w_sc, 1.24*h_sc), mat=m_gore, bevel_w=0, segs=12))

    # Clothing & Gear (flush!)
    extras.append(add_part("Collar", "cylinder", (0.120*w_sc, 0.052), (0, -hunch*0.95, 1.49*h_sc), rot_deg=(12, 0, 0), mat=m_cloth, bevel_w=0.008, segs=16))
    extras.append(add_part("ShirtHem", "cylinder", (0.180*w_sc, 0.062), (0, -hunch*0.2, 0.99*h_sc), mat=m_cloth, bevel_w=0.010, segs=16))
    extras.append(add_part("SleeveL", "cylinder", (0.084*w_sc, 0.14), (-0.26*w_sc, -0.17 if is_zombie else -0.02, 1.32*h_sc), rot_deg=(60 if is_zombie else 15, 12, 0), mat=m_cloth, bevel_w=0.01, segs=14))
    extras.append(add_part("SleeveR", "cylinder", (0.086*w_sc, 0.09), (0.25*w_sc, -0.13 if is_zombie else -0.02, 1.35*h_sc), rot_deg=(55 if is_zombie else -15, -12, 0), mat=m_cloth, bevel_w=0.01, segs=14))
    extras.append(add_part("Belt", "cylinder", (0.178*w_sc, 0.062), (0, -hunch*0.15, 0.93*h_sc), mat=m_leather, bevel_w=0.007, segs=18))
    extras.append(add_part("BeltBuckle", "box", (0.062, 0.028, 0.054), (0, -hunch*0.15 - 0.175*w_sc, 0.93*h_sc), mat=m_brass, bevel_w=0.005))
    extras.append(add_part("HipPouch", "box", (0.058, 0.080, 0.095), (0.182*w_sc, -0.02, 0.89*h_sc), mat=m_leather, bevel_w=0.010))
    extras.append(add_part("KneePadL", "sphere", (0.068*w_sc, 0.048, 0.080), (-0.13*w_sc, -0.082, 0.50*h_sc), mat=m_leather, bevel_w=0, segs=12))

    # Molded Combat Boots (rounded toe + heel + boot cuff, no flat slab sticking out!)
    for sx in (-0.13*w_sc, 0.13*w_sc):
        extras.append(add_part("BootCuff", "cylinder", (0.078*w_sc, 0.065), (sx, 0.02, 0.24), mat=m_leather, bevel_w=0.008, segs=14))
        extras.append(add_part("BootToe", "sphere", (0.072*w_sc, 0.115, 0.052), (sx, -0.055, 0.055), mat=m_leather, bevel_w=0, segs=14))
        extras.append(add_part("BootHeel", "cylinder", (0.068*w_sc, 0.060), (sx, 0.025, 0.045), mat=m_leather, bevel_w=0.008, segs=14))

    # Molded Palms + Fingers embedded directly into wrists
    for (hx, hy, hz, sgn) in [
        (-0.29*w_sc, -0.50 if is_zombie else -0.06, 1.18*h_sc if is_zombie else 0.90*h_sc, -1),
        (0.29*w_sc, -0.46 if is_zombie else -0.06, 1.12*h_sc if is_zombie else 0.90*h_sc, 1),
    ]:
        extras.append(add_part("Palm", "box", (0.072, 0.075, 0.032), (hx, hy - 0.025, hz), rot_deg=(12, 0, 0), mat=m_skin, bevel_w=0.010))
        for fi in (-0.024, -0.008, 0.008, 0.024):
            extras.append(add_part("Finger", "box", (0.014, 0.055, 0.016), (hx + fi, hy - 0.065, hz - 0.012), rot_deg=(24, 0, 0), mat=m_skin, bevel_w=0.004))

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    for e in extras:
        e.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.join()

    min_z = min((obj.matrix_world @ v.co).z for v in obj.data.vertices)
    obj.location.z -= min_z
    bpy.ops.object.transform_apply(location=True)

    # Populate exact anatomical SOCKETS (adjusted for Z=0 grounding!)
    def s_pt(x, y, z):
        return (x, y, z - min_z)

    SOCKETS.clear()
    SOCKETS.update({
        "pelvis":      s_pt(0.0, 0.0, 0.92 * h_sc),
        "waist":       s_pt(0.0, -hunch*0.2, 0.98 * h_sc),
        "chest":       s_pt(0.0, -hunch*0.8, 1.28 * h_sc),
        "back":        s_pt(0.0, -hunch*0.5 + 0.12, 1.28 * h_sc),
        "neck":        s_pt(0.0, -hunch*1.1, 1.54 * h_sc),
        "head":        s_pt(0.0, hc_y, hc_z),
        "helmet":      s_pt(0.0, hc_y, hc_z + 0.05),
        "face":        s_pt(0.0, hc_y - 0.10*w_sc, hc_z),
        "shoulder_l":  s_pt(-0.23*w_sc, -hunch*0.8, 1.40 * h_sc),
        "shoulder_r":  s_pt(0.23*w_sc, -hunch*0.8, 1.40 * h_sc),
        "forearm_l":   s_pt(-0.30*w_sc, -0.36 if is_zombie else -0.05, 1.21*h_sc if is_zombie else 1.02*h_sc),
        "forearm_r":   s_pt(0.30*w_sc, -0.34 if is_zombie else -0.05, 1.17*h_sc if is_zombie else 1.02*h_sc),
        "hand_l":      s_pt(-0.29*w_sc, -0.52 if is_zombie else -0.06, 1.18*h_sc if is_zombie else 0.88*h_sc),
        "hand_r":      s_pt(0.29*w_sc, -0.48 if is_zombie else -0.06, 1.12*h_sc if is_zombie else 0.88*h_sc),
        "hip_l":       s_pt(-0.15*w_sc, 0.0, 0.88 * h_sc),
        "hip_r":       s_pt(0.15*w_sc, 0.0, 0.88 * h_sc),
        "knee_l":      s_pt(-0.13*w_sc, -0.05, 0.48 * h_sc),
        "knee_r":      s_pt(0.13*w_sc, 0.0, 0.48 * h_sc),
        "boot_l":      s_pt(-0.13*w_sc, 0.0, 0.14),
        "boot_r":      s_pt(0.13*w_sc, 0.0, 0.14),
    })
    _MAIN_BODY_OBJ = obj
    return obj, verts_spec


def build_ps2_weapon(kind="shotgun"):
    m_steel = make_handcrafted_material("PS2_Gunmetal", C1, metallic=0.88, roughness=0.28, tex_kind="metal", edge_wear=0.78, grime=0.45, bump_strength=0.40)
    m_wood = make_handcrafted_material("PS2_Wood", C2, metallic=0.05, roughness=0.72, tex_kind="wood", edge_wear=0.35, grime=0.50, bump_strength=0.55)
    m_brass = make_handcrafted_material("PS2_Brass", C3, metallic=0.88, roughness=0.25, tex_kind="metal", edge_wear=0.65)
    m_bore = make_handcrafted_material("PS2_Bore", [0.03, 0.03, 0.03], metallic=0.2, roughness=0.95, allow_blood=False)

    parts = []
    if kind in ("rifle", "smg"):
        # Modern PS2/PS3 M4A1 / Tactical Carbine (distinct from shotgun: curved STANAG mag, pistol grip, quad-rail, open reflex red-dot!)
        m_poly = make_handcrafted_material("PS2_Polymer", [0.12, 0.13, 0.14], metallic=0.14, roughness=0.62, tex_kind="leather", edge_wear=0.38, grime=0.40, bump_strength=0.42)
        m_dot = make_handcrafted_material("PS2_RedDot", [1.0, 0.12, 0.12], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.12, 0.12], allow_blood=False)
        L = 0.72 if kind == "smg" else 0.92
        # Upper + Lower Receiver + Ejection port + Charging handle
        parts.append(add_part("UpperReceiver", "box", (0.046, 0.24, 0.056), (0, 0.01, 0.095), mat=m_steel, bevel_w=0.004))
        parts.append(add_part("LowerReceiver", "box", (0.044, 0.18, 0.044), (0, 0.02, 0.058), mat=m_poly, bevel_w=0.004))
        parts.append(add_part("EjectionPort", "box", (0.007, 0.068, 0.022), (0.023, -0.01, 0.100), mat=m_bore, bevel_w=0.001))
        parts.append(add_part("ChargingHandle", "box", (0.032, 0.020, 0.012), (0, 0.135, 0.112), mat=m_steel, bevel_w=0.002))
        # Quad-rail tactical handguard + barrel + birdcage flash hider
        parts.append(add_part("QuadRail", "box", (0.052, 0.28*L, 0.054), (0, -0.25*L, 0.095), mat=m_poly, bevel_w=0.005))
        for k in range(6):
            parts.append(add_part(f"RailVent_{k}", "box", (0.056, 0.014, 0.014), (0, -0.15*L - k*0.038, 0.095), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("Barrel", "cylinder", (0.011, 0.56*L), (0, -0.44*L, 0.096), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.002, segs=18))
        parts.append(add_part("FlashHider", "cylinder", (0.015, 0.055), (0, -0.71*L, 0.096), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.002, segs=16))
        parts.append(add_part("MuzzleBore", "cylinder", (0.008, 0.016), (0, -0.735*L, 0.096), rot_deg=(90, 0, 0), mat=m_bore, bevel_w=0, segs=12))
        # Angled Pistol Grip + Trigger Guard + Curved 30-rd STANAG Magazine
        parts.append(add_part("PistolGrip", "box", (0.032, 0.048, 0.115), (0, 0.088, 0.005), rot_deg=(-20, 0, 0), mat=m_poly, bevel_w=0.004))
        parts.append(add_part("TriggerGuard", "box", (0.014, 0.058, 0.007), (0, 0.040, 0.022), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("Trigger", "box", (0.006, 0.009, 0.022), (0, 0.046, 0.036), rot_deg=(22, 0, 0), mat=m_brass, bevel_w=0.001))
        parts.append(add_part("MagUpper", "box", (0.026, 0.062, 0.095), (0, -0.050, 0.008), rot_deg=(6, 0, 0), mat=m_steel, bevel_w=0.003))
        parts.append(add_part("MagLower", "box", (0.025, 0.060, 0.092), (0, -0.064, -0.072), rot_deg=(16, 0, 0), mat=m_steel, bevel_w=0.003))
        # Collapsible Buffer Tube + Downward-Sloped M4 Buttstock (clean ADS sight picture!)
        parts.append(add_part("BufferTube", "cylinder", (0.017, 0.22), (0, 0.23, 0.078), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.002, segs=16))
        parts.append(add_part("M4Stock", "box", (0.040, 0.19, 0.095), (0, 0.31, 0.038), rot_deg=(-10, 0, 0), mat=m_poly, bevel_w=0.006))
        parts.append(add_part("Buttplate", "box", (0.042, 0.016, 0.098), (0, 0.405, 0.020), rot_deg=(-10, 0, 0), mat=m_steel, bevel_w=0.002))
        # Top Picatinny Rail + Open Reflex Red-Dot Sight (symmetric at X=0!)
        for k in range(10):
            parts.append(add_part(f"TopRail_{k}", "box", (0.024, 0.014, 0.008), (0, 0.10 - k*0.028, 0.126), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("ReflexBase", "box", (0.030, 0.064, 0.010), (0, 0.02, 0.133), mat=m_steel, bevel_w=0.002))
        for sx in (-0.014, 0.014):
            parts.append(add_part("ReflexPost", "box", (0.004, 0.028, 0.028), (sx, 0.01, 0.150), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("ReflexTopArch", "box", (0.032, 0.024, 0.004), (0, 0.01, 0.165), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("ReflexDot", "sphere", (0.0032,), (0, 0.01, 0.150), mat=m_dot, bevel_w=0, segs=10))
        parts.append(add_part("FrontPost", "box", (0.005, 0.012, 0.024), (0, -0.58*L, 0.128), mat=m_steel, bevel_w=0.001))
    elif kind in ("shotgun", "sniper"):
        L = 0.88 if kind == "shotgun" else (1.15 if kind == "sniper" else 0.96)
        parts.append(add_part("Receiver", "box", (0.054, 0.28, 0.074), (0, 0.02, 0.082), mat=m_steel, bevel_w=0.005))
        parts.append(add_part("EjectionPort", "box", (0.008, 0.085, 0.028), (0.026, -0.01, 0.092), mat=m_bore, bevel_w=0.001))
        parts.append(add_part("BoltHandle", "cylinder", (0.007, 0.035), (0.038, 0.01, 0.092), rot_deg=(0, 90, 0), mat=m_brass, bevel_w=0.002))
        parts.append(add_part("Barrel", "cylinder", (0.015, 0.56*L), (0, -0.45*L, 0.098), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.002, segs=20))
        parts.append(add_part("MuzzleBore", "cylinder", (0.010, 0.015), (0, -0.45*L - 0.28*L, 0.098), rot_deg=(90, 0, 0), mat=m_bore, bevel_w=0, segs=14))
        parts.append(add_part("MagTube", "cylinder", (0.013, 0.48*L), (0, -0.40*L, 0.068), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.002, segs=16))
        parts.append(add_part("Handguard", "cylinder", (0.026, 0.24*L), (0, -0.32*L, 0.068), rot_deg=(90, 0, 0), mat=m_wood, bevel_w=0.004, segs=16))
        for k in range(6):
            parts.append(add_part("GripRib", "cylinder", (0.028, 0.012), (0, -0.24*L - k*0.032, 0.068), rot_deg=(90, 0, 0), mat=m_wood, bevel_w=0.002, segs=16))
        for k in range(8):
            parts.append(add_part("RailTooth", "box", (0.026, 0.014, 0.010), (0, 0.11 - k*0.028, 0.123), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("Stock", "box", (0.042, 0.28, 0.078), (0, 0.28, 0.028), rot_deg=(-12, 0, 0), mat=m_wood, bevel_w=0.008))
        parts.append(add_part("Buttplate", "box", (0.044, 0.018, 0.084), (0, 0.42, -0.002), rot_deg=(-12, 0, 0), mat=m_steel, bevel_w=0.003))
        parts.append(add_part("TriggerGuard", "box", (0.014, 0.068, 0.008), (0, 0.08, 0.024), mat=m_steel, bevel_w=0.002))
        parts.append(add_part("Trigger", "box", (0.007, 0.010, 0.028), (0, 0.085, 0.040), rot_deg=(20, 0, 0), mat=m_brass, bevel_w=0.001))
        if kind == "sniper" or ("scoped" in MODS and kind != "shotgun"):
            parts.append(add_part("ScopeTube", "cylinder", (0.022, 0.24), (0, -0.01, 0.162), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.003, segs=18))
            parts.append(add_part("ScopeBell", "cylinder", (0.028, 0.06), (0, -0.14, 0.162), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.003, segs=18))
            for my in (-0.05, 0.04):
                parts.append(add_part("ScopeMount", "box", (0.024, 0.022, 0.034), (0, my, 0.138), mat=m_steel, bevel_w=0.002))
        else:
            # Clean shotgun / rifle ghost-ring iron sights + crisp front bead sight (NO sniper scope!)
            m_trit = make_handcrafted_material("PS2_Tritium", [0.15, 0.95, 0.35], metallic=0.1, roughness=0.2, emissive_rgb=[0.15, 0.95, 0.35], allow_blood=False)
            for sx in (-0.010, 0.010):
                parts.append(add_part("RearSightPost", "box", (0.005, 0.014, 0.016), (sx, 0.10, 0.134), mat=m_steel, bevel_w=0.001))
            parts.append(add_part("FrontSightBase", "box", (0.006, 0.016, 0.014), (0, -0.71*L, 0.118), mat=m_steel, bevel_w=0.001))
            parts.append(add_part("FrontBead", "sphere", (0.004,), (0, -0.71*L, 0.128), mat=m_trit, bevel_w=0, segs=10))
    elif kind == "vector":
        # 2016 AAA KRISS Vector .45 Tactical SMG (angled Super-V recoil housing, holographic reflex, underbarrel laser sight, fluted shroud, folding stock!)
        L = 0.88
        m_poly = make_handcrafted_material("Vec_Polymer", [0.10, 0.11, 0.13], metallic=0.18, roughness=0.42, tex_kind="metal", edge_wear=0.45, grime=0.25)
        m_tan = make_handcrafted_material("Vec_Accent", [0.22, 0.25, 0.28], metallic=0.72, roughness=0.30, tex_kind="metal", edge_wear=0.68)
        m_laser = make_handcrafted_material("Vec_Laser", [1.0, 0.06, 0.08], metallic=0.0, roughness=0.05, emissive_rgb=[1.0, 0.06, 0.08], allow_blood=False)
        m_holo = make_handcrafted_material("Vec_CyanDot", [0.12, 0.96, 1.0], metallic=0.0, roughness=0.05, emissive_rgb=[0.12, 0.96, 1.0], allow_blood=False)
        parts.append(add_part("Vec_Upper", "box", (0.046, 0.36, 0.064), (0, -0.02, 0.112), mat=m_poly, bevel_w=0.006))
        parts.append(add_part("Vec_SuperV", "box", (0.044, 0.13, 0.155), (0, -0.14, 0.030), rot_deg=(12, 0, 0), mat=m_poly, bevel_w=0.006))
        parts.append(add_part("Vec_TopRail", "box", (0.028, 0.34, 0.012), (0, -0.02, 0.148), mat=m_tan, bevel_w=0.002))
        parts.append(add_part("Vec_Shroud", "cylinder", (0.020, 0.24), (0, -0.30, 0.098), rot_deg=(90, 0, 0), mat=m_tan, bevel_w=0.003, segs=24))
        parts.append(add_part("Vec_LaserPod", "box", (0.026, 0.085, 0.024), (0, -0.26, 0.064), mat=m_tan, bevel_w=0.003))
        parts.append(add_part("Vec_LaserLens", "sphere", (0.006,), (0, -0.305, 0.064), mat=m_laser, segs=10))
        # Centered X=0 Holographic Reflex Sight (cyan reticle!)
        parts.append(add_part("Vec_OpticBase", "box", (0.034, 0.068, 0.016), (0, 0.0, 0.160), mat=m_tan, bevel_w=0.003))
        for hx in (-0.015, 0.015):
            parts.append(add_part("Vec_OpticSide", "box", (0.005, 0.052, 0.032), (hx, 0.0, 0.180), mat=m_tan, bevel_w=0.001))
        parts.append(add_part("Vec_OpticTop", "box", (0.035, 0.052, 0.005), (0, 0.0, 0.197), mat=m_tan, bevel_w=0.001))
        parts.append(add_part("Vec_Reticle", "sphere", (0.0035,), (0, 0.0, 0.180), mat=m_holo, segs=10))
        # Angled Stick Mag + Grip + Skeleton Folding Stock
        parts.append(add_part("Vec_Mag", "box", (0.026, 0.042, 0.22), (0, -0.15, -0.095), rot_deg=(14, 0, 0), mat=m_tan, bevel_w=0.003))
        parts.append(add_part("Vec_Grip", "box", (0.032, 0.050, 0.115), (0, 0.11, 0.025), rot_deg=(-22, 0, 0), mat=m_poly, bevel_w=0.005))
        parts.append(add_part("Vec_StockTop", "box", (0.024, 0.22, 0.022), (0, 0.26, 0.112), mat=m_poly, bevel_w=0.004))
        parts.append(add_part("Vec_StockBot", "box", (0.020, 0.22, 0.018), (0, 0.26, 0.052), rot_deg=(-8, 0, 0), mat=m_poly, bevel_w=0.003))
        parts.append(add_part("Vec_Buttpad", "box", (0.034, 0.028, 0.095), (0, 0.37, 0.078), mat=m_poly, bevel_w=0.005))
    elif kind == "scar":
        # PS3-Grade FN SCAR-H Tactical Battle Rifle (FDE Tan upper, gunmetal lower, suppressor, EOTech holo sight, angled foregrip, picatinny rails!)
        L = 1.06
        m_fde = make_handcrafted_material("SCAR_FDE", [0.64, 0.54, 0.38], metallic=0.22, roughness=0.44, tex_kind="metal", edge_wear=0.62, grime=0.35)
        m_sup = make_handcrafted_material("SCAR_Suppressor", [0.12, 0.13, 0.15], metallic=0.84, roughness=0.32, tex_kind="metal", edge_wear=0.72)
        m_holo = make_handcrafted_material("SCAR_HoloReticle", [1.0, 0.14, 0.10], metallic=0.0, roughness=0.08, emissive_rgb=[1.0, 0.14, 0.10], allow_blood=False)
        parts.append(add_part("SCAR_Upper", "box", (0.048, 0.44, 0.068), (0, -0.06, 0.098), mat=m_fde, bevel_w=0.006))
        parts.append(add_part("SCAR_Lower", "box", (0.044, 0.24, 0.048), (0, 0.04, 0.056), mat=m_steel, bevel_w=0.005))
        parts.append(add_part("SCAR_TopRail", "box", (0.028, 0.42, 0.014), (0, -0.06, 0.138), mat=m_steel, bevel_w=0.002))
        parts.append(add_part("SCAR_Barrel", "cylinder", (0.012, 0.28), (0, -0.38, 0.104), rot_deg=(90, 0, 0), mat=m_steel, segs=22))
        parts.append(add_part("SCAR_Suppressor", "cylinder", (0.024, 0.22), (0, -0.60, 0.104), rot_deg=(90, 0, 0), mat=m_sup, bevel_w=0.003, segs=24))
        parts.append(add_part("SCAR_GasBlock", "box", (0.026, 0.055, 0.044), (0, -0.30, 0.114), mat=m_steel, bevel_w=0.003))
        # EOTech Holographic Optic centered on X=0
        parts.append(add_part("SCAR_HoloBase", "box", (0.036, 0.078, 0.018), (0, -0.02, 0.152), mat=m_steel, bevel_w=0.003))
        for hx in (-0.016, 0.016):
            parts.append(add_part("SCAR_HoloWall", "box", (0.006, 0.062, 0.034), (hx, -0.02, 0.174), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("SCAR_HoloTop", "box", (0.038, 0.062, 0.006), (0, -0.02, 0.192), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("SCAR_HoloDot", "sphere", (0.0038,), (0, -0.02, 0.174), mat=m_holo, segs=10))
        # Mag, Angled Foregrip, Pistol Grip & Folding Boot Stock
        parts.append(add_part("SCAR_Mag", "box", (0.032, 0.068, 0.165), (0, -0.06, -0.045), rot_deg=(6, 0, 0), mat=m_fde, bevel_w=0.004))
        parts.append(add_part("SCAR_Foregrip", "box", (0.032, 0.11, 0.036), (0, -0.22, 0.052), rot_deg=(-14, 0, 0), mat=m_steel, bevel_w=0.004))
        parts.append(add_part("SCAR_Grip", "box", (0.034, 0.052, 0.120), (0, 0.10, -0.005), rot_deg=(-20, 0, 0), mat=m_steel, bevel_w=0.005))
        parts.append(add_part("SCAR_Stock", "box", (0.038, 0.25, 0.088), (0, 0.28, 0.072), mat=m_fde, bevel_w=0.008))
        parts.append(add_part("SCAR_CheekRest", "box", (0.042, 0.14, 0.024), (0, 0.26, 0.120), mat=m_fde, bevel_w=0.005))
    elif kind == "flamethrower":
        # Military M2 Tactical Flamethrower (centered X=0 perforated barrel shroud, twin pressurized fuel canister, brass gauge, glowing pilot flame!)
        L = 1.05
        m_fuel = make_handcrafted_material("Flame_FuelRed", [0.76, 0.14, 0.10], metallic=0.55, roughness=0.38, tex_kind="metal", edge_wear=0.68, grime=0.50)
        m_pilot = make_handcrafted_material("Flame_Pilot", [1.0, 0.48, 0.08], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.45, 0.06], allow_blood=False)
        parts.append(add_part("FT_Receiver", "box", (0.068, 0.34, 0.092), (0, 0.02, 0.086), mat=m_steel, bevel_w=0.008))
        parts.append(add_part("FT_Shroud", "cylinder", (0.036, 0.56), (0, -0.36, 0.102), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.004, segs=18))
        parts.append(add_part("FT_Nozzle", "cylinder", (0.022, 0.16), (0, -0.68, 0.102), rot_deg=(90, 0, 0), mat=m_brass, bevel_w=0.003, segs=16))
        parts.append(add_part("FT_PilotIgniter", "cylinder", (0.008, 0.07), (0, -0.71, 0.074), rot_deg=(78, 0, 0), mat=m_brass, segs=10))
        parts.append(add_part("FT_PilotFlame", "sphere", (0.014,), (0, -0.74, 0.082), mat=m_pilot, segs=10))
        parts.append(add_part("FT_Tank", "cylinder", (0.056, 0.36), (0, -0.22, 0.010), rot_deg=(90, 0, 0), mat=m_fuel, bevel_w=0.008, segs=18))
        parts.append(add_part("FT_TankClampF", "cylinder", (0.060, 0.024), (0, -0.34, 0.010), rot_deg=(90, 0, 0), mat=m_steel, segs=16))
        parts.append(add_part("FT_TankClampR", "cylinder", (0.060, 0.024), (0, -0.10, 0.010), rot_deg=(90, 0, 0), mat=m_steel, segs=16))
        parts.append(add_part("FT_Gauge", "cylinder", (0.022, 0.014), (0.044, -0.02, 0.115), rot_deg=(0, 90, 0), mat=m_brass, segs=14))
        parts.append(add_part("FT_TopHandle", "box", (0.026, 0.18, 0.020), (0, -0.04, 0.162), mat=m_steel, bevel_w=0.004))
        parts.append(add_part("FT_HandleF", "box", (0.024, 0.024, 0.040), (0, -0.12, 0.142), mat=m_steel, bevel_w=0.003))
        parts.append(add_part("FT_HandleR", "box", (0.024, 0.024, 0.040), (0, 0.04, 0.142), mat=m_steel, bevel_w=0.003))
        parts.append(add_part("FT_Grip", "box", (0.036, 0.056, 0.125), (0, 0.12, 0.005), rot_deg=(-18, 0, 0), mat=m_wood, bevel_w=0.005))
        parts.append(add_part("FT_Stock", "box", (0.042, 0.24, 0.072), (0, 0.26, 0.058), mat=m_steel, bevel_w=0.008))
    elif kind in ("heavy_pistol", "hand_cannon", "magnum_pistol"):
        # Heavy .50-calibre gas-operated hand cannon, laid out from a side photo of the real gun: 266 mm long,
        # 159 mm tall (rear sight to baseplate), 32 mm wide. Brushed stainless upper and frame; black sights, trigger,
        # hammer, safety, pins, under-rail and baseplate; black stippled rubber wrap-around grip.
        # Upper: one block (fixed barrel in front, slide behind) with a slotted muzzle brake, square rail teeth on top,
        # a long side flute and slanted cocking serrations. Big rounded guard, swept beavertail.
        # The magazine is narrower than the grip and the trigger is the thinnest centred piece, so the rigger finds both.
        m_ss = make_handcrafted_material("PS2_BrushedStainless", C1, metallic=0.72, roughness=0.36, tex_kind="metal", edge_wear=0.35, grime=0.18, bump_strength=0.22)
        m_black = make_handcrafted_material("PS2_BlackSteel", [0.045, 0.045, 0.05], metallic=0.45, roughness=0.48, tex_kind="metal", edge_wear=0.25, grime=0.2, bump_strength=0.3)
        m_rubber = make_handcrafted_material("PS2_StippledRubber", [0.05, 0.05, 0.055], metallic=0.02, roughness=0.88, tex_kind="leather", edge_wear=0.15, grime=0.3, bump_strength=0.7)
        # upper: the fixed barrel block in front (it carries the rail, brake and flutes and never moves) and the slide
        # behind it (serrations, ejection port, rear sight), which is the only part that cycles back when it fires
        parts.append(add_part("BarrelBlock", "box", (0.032, 0.149, 0.034), (0, -0.0905, 0.133), mat=m_ss, bevel_w=0.003))
        parts.append(add_part("Slide", "box", (0.032, 0.089, 0.034), (0, 0.0305, 0.133), mat=m_ss, bevel_w=0.003))
        parts.append(add_part("RailBase", "box", (0.016, 0.150, 0.004), (0, -0.090, 0.152), mat=m_ss, bevel_w=0.0008))
        for k in range(9):
            parts.append(add_part(f"RailTooth_{k}", "box", (0.018, 0.005, 0.004), (0, -0.155 + k * 0.0105, 0.156), mat=m_ss, bevel_w=0.0006))
        parts.append(add_part("SlideTopRear", "box", (0.022, 0.090, 0.004), (0, 0.025, 0.152), mat=m_ss, bevel_w=0.001))
        # muzzle brake: four vertical ports through both sides near the top front, then the big .50 bore
        for k in range(4):
            for sx in (-0.0162, 0.0162):
                parts.append(add_part(f"BrakePort_{k}", "box", (0.002, 0.0028, 0.016), (sx, -0.160 + k * 0.0058, 0.140), mat=m_black, bevel_w=0.0003))
        parts.append(add_part("MuzzleBore", "cylinder", (0.0068, 0.004), (0, -0.1665, 0.126), rot_deg=(90, 0, 0), mat=m_black, bevel_w=0, segs=16))
        # long flute along the barrel side + slanted serrations on the slide (top leans toward the muzzle)
        for sx in (-0.0162, 0.0162):
            parts.append(add_part("SideFlute", "box", (0.0016, 0.150, 0.003), (sx, -0.070, 0.141), mat=m_black, bevel_w=0.0003))
            for k in range(11):
                parts.append(add_part(f"Serration_{k}", "box", (0.0016, 0.0018, 0.022), (sx, -0.012 + k * 0.0042, 0.130), rot_deg=(16, 0, 0), mat=m_black, bevel_w=0.0002))
        parts.append(add_part("EjectionPort", "box", (0.002, 0.040, 0.012), (0.0162, 0.020, 0.140), mat=m_black, bevel_w=0.0005))
        # sights, ambidextrous safety lever, hammer
        parts.append(add_part("FrontSight", "box", (0.005, 0.010, 0.008), (0, -0.160, 0.154), mat=m_black, bevel_w=0.001))
        for sx in (-0.007, 0.007):
            parts.append(add_part("RearSight", "box", (0.006, 0.010, 0.008), (sx, 0.045, 0.155), mat=m_black, bevel_w=0.001))
        for sx in (-0.0175, 0.0175):
            parts.append(add_part("SafetyLever", "box", (0.004, 0.030, 0.009), (sx, 0.042, 0.141), rot_deg=(8, 0, 0), mat=m_black, bevel_w=0.001))
        parts.append(add_part("Hammer", "box", (0.009, 0.010, 0.016), (0, 0.078, 0.140), rot_deg=(-22, 0, 0), mat=m_black, bevel_w=0.0015))
        # frame: dust cover with a black picatinny under-rail, main frame, swept beavertail, pins and slide stop
        parts.append(add_part("DustCover", "box", (0.030, 0.110, 0.010), (0, -0.104, 0.109), mat=m_ss, bevel_w=0.002))
        parts.append(add_part("UnderRail", "box", (0.020, 0.106, 0.005), (0, -0.104, 0.1035), mat=m_black, bevel_w=0.001))
        for k in range(9):
            parts.append(add_part(f"UnderRailTooth_{k}", "box", (0.022, 0.005, 0.004), (0, -0.152 + k * 0.0115, 0.0995), mat=m_black, bevel_w=0.0005))
        parts.append(add_part("Frame", "box", (0.030, 0.132, 0.014), (0, 0.016, 0.109), mat=m_ss, bevel_w=0.002))
        parts.append(add_part("Beavertail", "box", (0.026, 0.040, 0.008), (0, 0.082, 0.108), rot_deg=(8, 0, 0), mat=m_ss, bevel_w=0.002))
        for sx in (-0.0165, 0.0165):
            for (py, pz) in ((-0.040, 0.110), (-0.040, 0.099), (0.002, 0.081)):
                parts.append(add_part("Pin", "cylinder", (0.0028, 0.008), (sx, py, pz), rot_deg=(0, 90, 0), mat=m_black, bevel_w=0.0004, segs=10))
        parts.append(add_part("SlideStop", "box", (0.004, 0.040, 0.007), (-0.0175, -0.010, 0.1045), mat=m_black, bevel_w=0.001))
        # rounded trigger guard (front strut, lower bar, chamfer) + thin black curved trigger
        parts.append(add_part("GuardFront", "box", (0.012, 0.008, 0.030), (0, -0.045, 0.087), mat=m_ss, bevel_w=0.003))
        parts.append(add_part("GuardChamfer", "box", (0.012, 0.012, 0.008), (0, -0.040, 0.0725), rot_deg=(45, 0, 0), mat=m_ss, bevel_w=0.002))
        parts.append(add_part("GuardBottom", "box", (0.012, 0.050, 0.007), (0, -0.012, 0.0705), mat=m_ss, bevel_w=0.002))
        parts.append(add_part("Trigger", "box", (0.006, 0.008, 0.022), (0, -0.014, 0.090), rot_deg=(16, 0, 0), mat=m_black, bevel_w=0.001))
        # grip: stainless front/back straps, black stippled rubber wrap-around panels, magazine on its black baseplate
        parts.append(add_part("GripCore", "box", (0.030, 0.056, 0.104), (0, 0.035, 0.057), rot_deg=(10, 0, 0), mat=m_ss, bevel_w=0.004))
        for gx in (-0.0165, 0.0165):
            parts.append(add_part("GripPanel", "box", (0.006, 0.048, 0.094), (gx, 0.036, 0.058), rot_deg=(10, 0, 0), mat=m_rubber, bevel_w=0.002))
        parts.append(add_part("MagBaseplate", "box", (0.032, 0.054, 0.008), (0, 0.044, 0.003), rot_deg=(10, 0, 0), mat=m_black, bevel_w=0.0015))
        parts.append(add_part("Magazine", "box", (0.022, 0.042, 0.098), (0, 0.035, 0.057), rot_deg=(10, 0, 0), mat=m_ss, bevel_w=0.002))

    else:
        # AAA PS2/PS3 Tactical Handgun (M1911 / Beretta / Glock silhouette — 22+ flush-fitted parts, zero floating pieces!)
        m_polymer = make_handcrafted_material("PS2_Polymer", [0.11, 0.115, 0.125], metallic=0.12, roughness=0.68, tex_kind="leather", edge_wear=0.32, grime=0.35, bump_strength=0.45)
        # Main beveled slide + top bevel strip + ejection port + rear cocking serrations
        parts.append(add_part("Slide", "box", (0.032, 0.210, 0.036), (0, -0.015, 0.118), mat=m_steel, bevel_w=0.004))
        parts.append(add_part("SlideTop", "box", (0.024, 0.206, 0.008), (0, -0.015, 0.138), mat=m_steel, bevel_w=0.002))
        parts.append(add_part("EjectionPort", "box", (0.006, 0.044, 0.016), (0.014, -0.005, 0.126), mat=m_bore, bevel_w=0.001))
        for k in range(6):
            parts.append(add_part(f"Serration_{k}", "box", (0.034, 0.004, 0.022), (0, 0.044 + k * 0.007, 0.118), mat=m_bore, bevel_w=0.0005))
        # Iron sights (front blade + dual rear notch)
        parts.append(add_part("FrontSight", "box", (0.005, 0.012, 0.009), (0, -0.106, 0.145), mat=m_brass, bevel_w=0.001))
        for sx in (-0.008, 0.008):
            parts.append(add_part("RearSight", "box", (0.005, 0.012, 0.009), (sx, 0.078, 0.145), mat=m_steel, bevel_w=0.001))
        # Barrel + hollow dark muzzle bore + recoil spring guide rod
        parts.append(add_part("Barrel", "cylinder", (0.0085, 0.032), (0, -0.128, 0.120), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.001, segs=18))
        parts.append(add_part("MuzzleBore", "cylinder", (0.0055, 0.008), (0, -0.142, 0.120), rot_deg=(90, 0, 0), mat=m_bore, bevel_w=0, segs=14))
        parts.append(add_part("GuideRod", "cylinder", (0.0045, 0.018), (0, -0.121, 0.101), rot_deg=(90, 0, 0), mat=m_steel, bevel_w=0.001, segs=12))
        # Lower receiver frame + picatinny under-rail + beavertail + hammer + slide stop
        parts.append(add_part("Frame", "box", (0.028, 0.196, 0.024), (0, -0.008, 0.092), mat=m_polymer, bevel_w=0.003))
        for k in range(3):
            parts.append(add_part(f"RailSlot_{k}", "box", (0.022, 0.008, 0.006), (0, -0.095 + k * 0.016, 0.078), mat=m_steel, bevel_w=0.001))
        parts.append(add_part("Beavertail", "box", (0.024, 0.028, 0.014), (0, 0.092, 0.097), rot_deg=(-12, 0, 0), mat=m_steel, bevel_w=0.002))
        parts.append(add_part("Hammer", "box", (0.008, 0.016, 0.018), (0, 0.094, 0.116), rot_deg=(-28, 0, 0), mat=m_steel, bevel_w=0.002))
        parts.append(add_part("SlideStop", "box", (0.005, 0.032, 0.008), (-0.016, 0.018, 0.098), mat=m_steel, bevel_w=0.001))
        # Flush-joined Trigger Guard loop (front strut + bottom bar + trigger)
        parts.append(add_part("GuardFront", "box", (0.014, 0.008, 0.034), (0, -0.036, 0.068), rot_deg=(12, 0, 0), mat=m_polymer, bevel_w=0.002))
        parts.append(add_part("GuardBottom", "box", (0.014, 0.066, 0.008), (0, -0.004, 0.052), mat=m_polymer, bevel_w=0.002))
        parts.append(add_part("Trigger", "box", (0.006, 0.009, 0.024), (0, 0.004, 0.072), rot_deg=(24, 0, 0), mat=m_brass, bevel_w=0.001))
        # Angled ergonomic Grip + dual side Grip Panels + flush Magazine Baseplate
        parts.append(add_part("GripCore", "box", (0.028, 0.050, 0.112), (0, 0.056, 0.036), rot_deg=(-16, 0, 0), mat=m_polymer, bevel_w=0.004))
        for gx in (-0.014, 0.014):
            parts.append(add_part("GripPanel", "box", (0.005, 0.040, 0.092), (gx, 0.056, 0.036), rot_deg=(-16, 0, 0), mat=m_wood, bevel_w=0.002))
        parts.append(add_part("MagBaseplate", "box", (0.030, 0.052, 0.012), (0, 0.041, -0.019), rot_deg=(-16, 0, 0), mat=m_steel, bevel_w=0.002))
        # The magazine body itself rides inside the grip on the baseplate, so a reload pulls a whole magazine out
        # (not just the baseplate). Narrower than the grip so the rigger can tell the two apart.
        parts.append(add_part("Magazine", "box", (0.022, 0.038, 0.104), (0, 0.0545, 0.031), rot_deg=(-16, 0, 0), mat=m_steel, bevel_w=0.002))

    # Weapon-local sockets so AI code can add rails, optics, lights, suppressors and grips flush to the gun.
    global SOCKET_LIMITS
    prev_hand_r = SOCKETS.get("hand_r")
    SOCKETS.clear()
    if kind in ("shotgun", "rifle", "smg", "sniper", "flamethrower", "scar", "vector"):
        SOCKETS.update({
            "top_rail": (0, 0.02, 0.13), "muzzle": (0, -0.73 * L, 0.098), "under_rail": (0, -0.32 * L, 0.04),
            "grip": (0, 0.09, 0.01), "mag_well": (0, -0.02, 0.035), "stock": (0, 0.29, 0.052),
            "side_l": (-0.03, 0.02, 0.082), "side_r": (0.03, 0.02, 0.082), "rear": (0, 0.44, 0.06),
        })
        SOCKET_LIMITS = (0.10, 0.30)
    elif kind in ("heavy_pistol", "hand_cannon", "magnum_pistol"):
        SOCKETS.update({
            "top_rail": (0, -0.090, 0.158), "muzzle": (0, -0.168, 0.126), "under_rail": (0, -0.104, 0.098),
            "grip": (0, 0.035, 0.057), "mag_well": (0, 0.044, 0.001), "side_l": (-0.018, -0.03, 0.132),
            "side_r": (0.018, -0.03, 0.132), "rear": (0, 0.086, 0.135),
        })
        SOCKET_LIMITS = (0.05, 0.15)
    else:
        SOCKETS.update({
            "top_rail": (0, -0.015, 0.142), "muzzle": (0, -0.146, 0.120), "under_rail": (0, -0.08, 0.074),
            "grip": (0, 0.056, 0.036), "mag_well": (0, 0.041, -0.02), "side_l": (-0.017, -0.015, 0.118),
            "side_r": (0.017, -0.015, 0.118), "rear": (0, 0.095, 0.118),
        })
        SOCKET_LIMITS = (0.04, 0.12)

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    # If a humanoid was already built in this scene, automatically mount the weapon cleanly in the character's right hand
    # instead of leaving it lying on the floor at (0, 0, 0)!
    if prev_hand_r is not None:
        hx, hy, hz = prev_hand_r
        dx, dy, dz = hx - 0.02, hy - 0.14, hz + 0.06
        parts[0].location = (dx, dy, dz)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        for sk in ("top_rail", "muzzle", "under_rail", "grip", "mag_well", "stock", "side_l", "side_r", "rear"):
            if sk in SOCKETS:
                sx, sy, sz = SOCKETS[sk]
                SOCKETS[sk] = (sx + dx, sy + dy, sz + dz)
    if prev_hand_r is None and any(k in PROMPT.lower() for k in ("fps", "viewmodel", "first person", "first-person", "with hands")):
        hands_obj = build_ps2_fps_hands("pistol" if kind in ("pistol", "revolver", "heavy_pistol", "hand_cannon", "magnum_pistol") else "shotgun")
        bpy.ops.object.select_all(action="DESELECT")
        parts[0].select_set(True)
        hands_obj.select_set(True)
        bpy.context.view_layer.objects.active = parts[0]
        bpy.ops.object.join()
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return parts[0], None


def build_ps2_fps_hands(weapon_kind="pistol"):
    """Build first-person tactical sleeved forearms + gloved hands gripping a pistol or long gun."""
    m_sleeve = make_handcrafted_material("FPS_Sleeve", [0.22, 0.27, 0.20], metallic=0.05, roughness=0.85, tex_kind="cloth", edge_wear=0.45, grime=0.5, bump_strength=0.55)
    m_glove = make_handcrafted_material("FPS_Glove", [0.14, 0.15, 0.17], metallic=0.15, roughness=0.62, tex_kind="leather", edge_wear=0.55, grime=0.45, bump_strength=0.45)
    parts = []
    # Right shooting hand gripping grip + forearm extending back toward camera (+Y in Blender)
    parts.append(add_part("FPS_ForearmR", "cylinder", (0.038, 0.34), (0.065, 0.24, -0.08), rot_deg=(72, 0, -14), mat=m_sleeve, bevel_w=0.005, segs=16))
    parts.append(add_part("FPS_WristR", "cylinder", (0.034, 0.055), (0.032, 0.095, -0.015), rot_deg=(76, 0, -12), mat=m_glove, bevel_w=0.004, segs=14))
    parts.append(add_part("FPS_PalmR", "box", (0.058, 0.068, 0.068), (0.018, 0.052, 0.024), rot_deg=(14, 0, 0), mat=m_glove, bevel_w=0.012))
    is_pistol = weapon_kind in ("pistol", "revolver", "heavy_pistol", "hand_cannon", "magnum_pistol")
    if is_pistol:
        # curled fingers closed round the front of the grip, under the trigger guard (wide enough that the rigger
        # still sees them as hand, not gun)
        parts.append(add_part("FPS_FingersR", "box", (0.060, 0.020, 0.060), (0.004, 0.022, 0.026), rot_deg=(10, 0, 0), mat=m_glove, bevel_w=0.008))
    # Support left hand cupping pistol grip / rifle handguard
    if is_pistol:
        parts.append(add_part("FPS_ForearmL", "cylinder", (0.036, 0.34), (-0.085, 0.22, -0.09), rot_deg=(70, 0, 22), mat=m_sleeve, bevel_w=0.005, segs=16))
        parts.append(add_part("FPS_PalmL", "box", (0.054, 0.066, 0.064), (-0.024, 0.048, 0.018), rot_deg=(12, 0, 12), mat=m_glove, bevel_w=0.012))
    else:
        parts.append(add_part("FPS_ForearmL", "cylinder", (0.036, 0.34), (-0.068, -0.09, -0.022), rot_deg=(76, 0, 18), mat=m_sleeve, bevel_w=0.005, segs=16))
        parts.append(add_part("FPS_WristL", "cylinder", (0.032, 0.065), (-0.028, -0.24, 0.024), rot_deg=(78, 0, 14), mat=m_glove, bevel_w=0.004, segs=14))
        parts.append(add_part("FPS_PalmL", "box", (0.060, 0.072, 0.054), (-0.012, -0.28, 0.042), rot_deg=(10, 0, 10), mat=m_glove, bevel_w=0.012))
    # The hands above are laid out round a compact 9 mm grip at (0, 0.056, 0.036). Other pistols have their grip
    # elsewhere (the .50 hand cannon's is higher and further forward), so move both hands onto this gun's own grip.
    if is_pistol and "grip" in SOCKETS:
        gx, gy, gz = SOCKETS["grip"]
        d = Vector((gx - 0.0, gy - 0.056, gz - 0.036))
        for p in parts:
            p.location = p.location + d
        bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return parts[0]


def build_ps2_vehicle(kind="car"):
    """Build a beveled PS2/PS3 car/truck with chassis, cabin, tinted glass, bumpers, lights, and 4 detailed wheels."""
    m_paint = make_handcrafted_material("CarPaint", C1, metallic=0.65, roughness=0.28, tex_kind="metal", edge_wear=0.60, grime=0.45, bump_strength=0.20)
    m_trim = make_handcrafted_material("CarTrim", [0.16, 0.17, 0.19], metallic=0.55, roughness=0.45, tex_kind="metal", edge_wear=0.55)
    m_glass = make_handcrafted_material("CarGlass", [0.08, 0.12, 0.16], metallic=0.2, roughness=0.10, tex_kind="metal", allow_blood=False)
    m_tire = make_handcrafted_material("CarTire", [0.09, 0.09, 0.10], metallic=0.04, roughness=0.88, tex_kind="leather", bump_strength=0.60)
    m_rim = make_handcrafted_material("CarRim", [0.76, 0.78, 0.82], metallic=0.92, roughness=0.22, tex_kind="metal", allow_blood=False)
    m_head = make_handcrafted_material("Headlight", [1.0, 0.96, 0.82], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.96, 0.82], allow_blood=False)
    m_tail = make_handcrafted_material("Taillight", [0.95, 0.10, 0.08], metallic=0.0, roughness=0.15, emissive_rgb=[0.95, 0.10, 0.08], allow_blood=False)

    parts = []
    if kind == "helicopter":
        # Military UH-60 / Huey Extraction Helicopter with SEPARATE animated MainRotor & TailRotor child nodes!
        m_heli = make_handcrafted_material("HeliOlive", [0.18, 0.24, 0.17], metallic=0.58, roughness=0.42, tex_kind="metal", edge_wear=0.65, grime=0.50)
        m_rot = make_handcrafted_material("HeliRotor", [0.10, 0.11, 0.13], metallic=0.72, roughness=0.35, tex_kind="metal")
        m_tip = make_handcrafted_material("HeliBladeTip", [0.95, 0.80, 0.15], metallic=0.25, roughness=0.35, tex_kind="metal", allow_blood=False)
        m_nav_g = make_handcrafted_material("HeliNavG", [0.12, 0.95, 0.30], metallic=0.0, roughness=0.1, emissive_rgb=[0.12, 0.95, 0.30], allow_blood=False)
        m_nav_r = make_handcrafted_material("HeliNavR", [1.0, 0.12, 0.10], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.12, 0.10], allow_blood=False)
        parts.append(add_part("HeliBody", "box", (1.95, 4.40, 1.55), (0, -0.20, 1.45), mat=m_heli, bevel_w=0.18))
        parts.append(add_part("HeliNose", "box", (1.65, 1.25, 1.15), (0, -2.55, 1.25), rot_deg=(-18, 0, 0), mat=m_glass, bevel_w=0.14))
        parts.append(add_part("HeliTailBoom", "box", (0.58, 3.80, 0.56), (0, 3.60, 1.75), mat=m_heli, bevel_w=0.08))
        parts.append(add_part("HeliTailFin", "box", (0.16, 0.85, 1.45), (0, 5.35, 2.25), rot_deg=(16, 0, 0), mat=m_heli, bevel_w=0.04))
        parts.append(add_part("HeliRotorMast", "cylinder", (0.14, 0.65), (0, -0.15, 2.45), mat=m_rot, segs=14))
        for sx in (-1.05, 1.05):
            parts.append(add_part("HeliSkid", "cylinder", (0.065, 3.8), (sx, -0.2, 0.12), rot_deg=(90, 0, 0), mat=m_rot, segs=12))
            for sy in (-1.2, 0.8):
                parts.append(add_part("HeliStrut", "cylinder", (0.05, 0.72), (sx * 0.88, sy, 0.48), rot_deg=(0, 18 if sx < 0 else -18, 0), mat=m_rot, segs=10))
        parts.append(add_part("HeliNavL", "sphere", (0.09,), (-1.02, -0.8, 1.45), mat=m_nav_r, segs=10))
        parts.append(add_part("HeliNavR", "sphere", (0.09,), ( 1.02, -0.8, 1.45), mat=m_nav_g, segs=10))
        bpy.ops.object.select_all(action="DESELECT")
        for p in parts: p.select_set(True)
        bpy.context.view_layer.objects.active = parts[0]
        bpy.ops.object.join()
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        body = parts[0]
        body.name = "HeliBody"

        # Separate MainRotor child object with exact centered hub pivot at (0, -0.15, 2.75) + yellow safety blade tips
        mr_parts = [
            add_part("MainRotor", "cylinder", (0.24, 0.16), (0, 0, 0), mat=m_rot, segs=12),
            add_part("HeliBladeX", "box", (7.8, 0.26, 0.05), (0, 0, 0.02), mat=m_rot, bevel_w=0.01),
            add_part("HeliBladeY", "box", (0.26, 7.8, 0.05), (0, 0, 0.02), mat=m_rot, bevel_w=0.01),
            add_part("TipX1", "box", (0.42, 0.27, 0.055), ( 3.70, 0, 0.02), mat=m_tip, bevel_w=0.005),
            add_part("TipX2", "box", (0.42, 0.27, 0.055), (-3.70, 0, 0.02), mat=m_tip, bevel_w=0.005),
            add_part("TipY1", "box", (0.27, 0.42, 0.055), (0,  3.70, 0.02), mat=m_tip, bevel_w=0.005),
            add_part("TipY2", "box", (0.27, 0.42, 0.055), (0, -3.70, 0.02), mat=m_tip, bevel_w=0.005),
        ]
        bpy.ops.object.select_all(action="DESELECT")
        for p in mr_parts: p.select_set(True)
        bpy.context.view_layer.objects.active = mr_parts[0]
        bpy.ops.object.join()
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        main_rotor = mr_parts[0]
        main_rotor.name = "MainRotor"
        main_rotor.parent = body
        main_rotor.location = (0.0, -0.15, 2.76)

        # Separate TailRotor child object with exact centered hub pivot at (0.20, 5.42, 2.55)
        tr_parts = [
            add_part("TailRotor", "cylinder", (0.10, 0.12), (0, 0, 0), rot_deg=(0, 90, 0), mat=m_rot, segs=10),
            add_part("TailBladeA", "box", (0.05, 1.35, 0.14), (0, 0, 0), mat=m_rot, bevel_w=0.01),
            add_part("TailBladeB", "box", (0.05, 0.14, 1.35), (0, 0, 0), mat=m_rot, bevel_w=0.01),
        ]
        bpy.ops.object.select_all(action="DESELECT")
        for p in tr_parts: p.select_set(True)
        bpy.context.view_layer.objects.active = tr_parts[0]
        bpy.ops.object.join()
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        tail_rotor = tr_parts[0]
        tail_rotor.name = "TailRotor"
        tail_rotor.parent = body
        tail_rotor.location = (0.20, 5.42, 2.55)

        # Keyframe built-in looping 360-deg rotor_spin animation in Blender so GLB plays out-of-the-box too!
        bpy.context.scene.frame_start = 1
        bpy.context.scene.frame_end = 25
        for f, ang in [(1, 0.0), (13, math.pi), (25, math.tau)]:
            main_rotor.rotation_euler = (0.0, 0.0, ang)
            main_rotor.keyframe_insert(data_path="rotation_euler", frame=f)
            tail_rotor.rotation_euler = (ang * 2.0, 0.0, 0.0)
            tail_rotor.keyframe_insert(data_path="rotation_euler", frame=f)
        for obj in (main_rotor, tail_rotor):
            if obj.animation_data and obj.animation_data.action:
                obj.animation_data.action.name = "rotor_spin"
                try:
                    for fc in obj.animation_data.action.fcurves:
                        for kp in fc.keyframe_points:
                            kp.interpolation = "LINEAR"
                except Exception:
                    pass
        return body, None

    # Main lower chassis + hood + trunk (faces -Y in Blender -> +Z in glTF!)
    parts.append(add_part("Chassis", "box", (1.82, 4.20, 0.56), (0, 0.0, 0.62), mat=m_paint, bevel_w=0.08))
    parts.append(add_part("Cabin", "box", (1.58, 2.05, 0.54), (0, 0.18, 1.12), mat=m_paint, bevel_w=0.09))
    parts.append(add_part("WindshieldF", "box", (1.46, 0.10, 0.44), (0, -0.78, 1.12), rot_deg=(-26, 0, 0), mat=m_glass, bevel_w=0.015))
    parts.append(add_part("WindshieldR", "box", (1.46, 0.10, 0.42), (0, 1.14, 1.12), rot_deg=(24, 0, 0), mat=m_glass, bevel_w=0.015))
    parts.append(add_part("SideWindows", "box", (1.60, 1.65, 0.36), (0, 0.18, 1.13), mat=m_glass, bevel_w=0.02))
    # Front/Rear bumpers + grille
    parts.append(add_part("BumperF", "box", (1.88, 0.24, 0.24), (0, -2.10, 0.42), mat=m_trim, bevel_w=0.03))
    parts.append(add_part("BumperR", "box", (1.88, 0.24, 0.24), (0, 2.10, 0.42), mat=m_trim, bevel_w=0.03))
    parts.append(add_part("Grille", "box", (1.05, 0.08, 0.22), (0, -2.10, 0.66), mat=m_trim, bevel_w=0.01))
    # Headlights & Taillights
    for sx in (-0.66, 0.66):
        parts.append(add_part("Headlight", "box", (0.28, 0.08, 0.14), (sx, -2.10, 0.68), mat=m_head, bevel_w=0.015))
        parts.append(add_part("Taillight", "box", (0.30, 0.08, 0.14), (sx, 2.10, 0.68), mat=m_tail, bevel_w=0.015))
    # #5 Separate articulated Wheel_FL/FR/RL/RR child nodes parented to Chassis (exact axle pivots!)
    wheel_specs = [
        ("Wheel_FL", -0.92, -1.32),
        ("Wheel_FR",  0.92, -1.32),
        ("Wheel_RL", -0.92,  1.32),
        ("Wheel_RR",  0.92,  1.32),
    ]

    if kind == "police":
        # Flashing red/blue rooftop police lightbar!
        m_bar = make_handcrafted_material("PolBar", [0.15, 0.16, 0.18], metallic=0.7, roughness=0.35, tex_kind="metal")
        m_red = make_handcrafted_material("PolRed", [1.0, 0.10, 0.10], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.10, 0.10], allow_blood=False)
        m_blu = make_handcrafted_material("PolBlue", [0.12, 0.45, 1.0], metallic=0.0, roughness=0.1, emissive_rgb=[0.12, 0.45, 1.0], allow_blood=False)
        parts.append(add_part("LightbarBase", "box", (1.10, 0.24, 0.08), (0, 0.12, 1.44), mat=m_bar, bevel_w=0.015))
        parts.append(add_part("LightbarRed", "box", (0.44, 0.20, 0.11), (-0.30, 0.12, 1.50), mat=m_red, bevel_w=0.015))
        parts.append(add_part("LightbarBlue", "box", (0.44, 0.20, 0.11), (0.30, 0.12, 1.50), mat=m_blu, bevel_w=0.015))
    elif kind == "swat_van":
        # PS3 Armored SWAT Tactical Riot Van (beveled navy/charcoal armor plating, ballistic louvers, red/blue roof lightbar, 4 articulated wheels!)
        m_swat = make_handcrafted_material("SWAT_Armor", [0.10, 0.13, 0.18], metallic=0.68, roughness=0.30, tex_kind="metal", edge_wear=0.72, grime=0.42)
        m_red = make_handcrafted_material("SWAT_Red", [1.0, 0.10, 0.10], metallic=0.0, roughness=0.08, emissive_rgb=[1.0, 0.10, 0.10], allow_blood=False)
        m_blu = make_handcrafted_material("SWAT_Blue", [0.12, 0.48, 1.0], metallic=0.0, roughness=0.08, emissive_rgb=[0.12, 0.48, 1.0], allow_blood=False)
        parts.append(add_part("SWAT_Hull", "box", (2.15, 3.10, 1.48), (0, 0.55, 1.48), mat=m_swat, bevel_w=0.08))
        parts.append(add_part("SWAT_RoofHatch", "box", (0.95, 0.95, 0.14), (0, 0.65, 2.26), mat=m_trim, bevel_w=0.02))
        parts.append(add_part("SWAT_Ram", "box", (2.05, 0.32, 0.48), (0, -2.28, 0.58), mat=m_trim, bevel_w=0.03))
        parts.append(add_part("SWAT_BarBase", "box", (1.28, 0.24, 0.08), (0, -0.55, 2.26), mat=m_trim, bevel_w=0.015))
        parts.append(add_part("SWAT_BarRed", "box", (0.52, 0.20, 0.12), (-0.34, -0.55, 2.34), mat=m_red, bevel_w=0.015))
        parts.append(add_part("SWAT_BarBlue", "box", (0.52, 0.20, 0.12), ( 0.34, -0.55, 2.34), mat=m_blu, bevel_w=0.015))
    elif kind == "truck":
        # Pickup truck: raised cab roof, open cargo bed walls + tailgate, bull bar. Distinct silhouette
        # from the sedan (DEADLINE's truck.glb exported with the exact same 2.10 x 1.39 x 4.44 box as city_car).
        parts.append(add_part("TruckCabTop", "box", (1.62, 1.30, 0.40), (0, -0.30, 1.52), mat=m_paint, bevel_w=0.07))
        parts.append(add_part("TruckCabGlass", "box", (1.64, 1.10, 0.26), (0, -0.30, 1.50), mat=m_glass, bevel_w=0.015))
        for sx in (-0.88, 0.88):
            parts.append(add_part("TruckBedWall", "box", (0.08, 1.70, 0.44), (sx, 1.20, 1.10), mat=m_paint, bevel_w=0.015))
        parts.append(add_part("TruckTailgate", "box", (1.80, 0.08, 0.44), (0, 2.08, 1.10), mat=m_paint, bevel_w=0.015))
        parts.append(add_part("TruckBullBar", "box", (1.70, 0.12, 0.52), (0, -2.26, 0.74), mat=m_trim, bevel_w=0.03))
        parts.append(add_part("TruckRoofLamps", "box", (1.10, 0.14, 0.08), (0, -0.85, 1.76), mat=m_head, bevel_w=0.01))
    elif kind == "ambulance":
        # Boxy white & red emergency ambulance rear medical compartment + flashing red beacons!
        m_amb_w = make_handcrafted_material("AmbWhite", [0.90, 0.91, 0.93], metallic=0.25, roughness=0.35, tex_kind="metal", edge_wear=0.40, grime=0.45)
        m_amb_r = make_handcrafted_material("AmbRed", [0.88, 0.10, 0.10], metallic=0.20, roughness=0.32, tex_kind="metal")
        m_red = make_handcrafted_material("AmbBeacon", [1.0, 0.12, 0.10], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.12, 0.10], allow_blood=False)
        parts.append(add_part("AmbBox", "box", (1.92, 2.55, 1.42), (0, 0.82, 1.48), mat=m_amb_w, bevel_w=0.06))
        parts.append(add_part("AmbStripe", "box", (1.96, 2.58, 0.22), (0, 0.82, 1.38), mat=m_amb_r, bevel_w=0.01))
        for sx in (-0.65, 0.65):
            parts.append(add_part("AmbLight", "box", (0.34, 0.20, 0.14), (sx, -0.35, 2.22), mat=m_red, bevel_w=0.015))

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    chassis = parts[0]
    chassis.name = "VehicleBody"
    for wname, wx, wy in wheel_specs:
        wt = add_part(wname, "cylinder", (0.36, 0.24), (0, 0, 0), rot_deg=(0, 90, 0), mat=m_tire, bevel_w=0.03, segs=22)
        wr = add_part(wname + "_Rim", "cylinder", (0.22, 0.26), (0, 0, 0), rot_deg=(0, 90, 0), mat=m_rim, bevel_w=0.01, segs=16)
        bpy.ops.object.select_all(action="DESELECT")
        wt.select_set(True); wr.select_set(True)
        bpy.context.view_layer.objects.active = wt
        bpy.ops.object.join()
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        wt.name = wname
        wt.parent = chassis
        wt.location = (wx, wy, 0.36)
    return chassis, None



def build_ps2_prop(kind="barrel"):
    m_main = make_handcrafted_material("PS2_Main", C1, metallic=0.72 if kind in ("barrel", "ammo_box") else 0.06, roughness=0.42, tex_kind="metal" if kind == "barrel" else "wood", edge_wear=0.72, grime=0.60, bump_strength=0.50)
    m_sec = make_handcrafted_material("PS2_Sec", C2, metallic=0.65, roughness=0.45, tex_kind="metal", edge_wear=0.65, bump_strength=0.45)
    parts = []
    if kind == "barrel":
        parts.append(add_part("Drum", "cylinder", (0.30, 0.94), (0, 0, 0.47), mat=m_main, bevel_w=0.012, segs=24))
        for z in (0.03, 0.30, 0.64, 0.92):
            parts.append(add_part("Rib", "cylinder", (0.318, 0.036), (0, 0, z), mat=m_sec, bevel_w=0.008, segs=24))
        parts.append(add_part("CapBig", "cylinder", (0.042, 0.032), (0.14, 0.05, 0.955), mat=m_sec, bevel_w=0.004, segs=14))
        parts.append(add_part("CapSmall", "cylinder", (0.022, 0.026), (-0.12, -0.08, 0.952), mat=m_sec, bevel_w=0.003, segs=12))
    elif kind == "supply_drop":
        m_olive = make_handcrafted_material("Drop_Olive", [0.24, 0.32, 0.20], metallic=0.58, roughness=0.46, tex_kind="metal", edge_wear=0.72, grime=0.45)
        m_haz = make_handcrafted_material("Drop_Hazard", [0.92, 0.72, 0.14], metallic=0.25, roughness=0.40, tex_kind="metal", edge_wear=0.45)
        m_flare = make_handcrafted_material("Drop_Beacon", [1.0, 0.18, 0.12], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.16, 0.10], allow_blood=False)
        parts.append(add_part("DropBody", "box", (1.28, 1.08, 0.92), (0, 0, 0.48), mat=m_olive, bevel_w=0.025))
        parts.append(add_part("DropLid", "box", (1.34, 1.14, 0.12), (0, 0, 0.96), mat=m_olive, bevel_w=0.018))
        parts.append(add_part("DropStripe", "box", (1.30, 1.10, 0.12), (0, 0, 0.50), mat=m_haz, bevel_w=0.006))
        for sx in (-0.64, 0.64):
            for sy in (-0.54, 0.54):
                parts.append(add_part("DropCorner", "box", (0.12, 0.12, 0.98), (sx, sy, 0.50), mat=m_sec, bevel_w=0.01))
        parts.append(add_part("DropBeaconBase", "cylinder", (0.14, 0.08), (0, 0, 1.05), mat=m_sec, segs=14))
        parts.append(add_part("DropBeaconGlow", "sphere", (0.11,), (0, 0, 1.14), mat=m_flare, segs=12))
    elif kind == "generator":
        m_yel = make_handcrafted_material("Gen_Yellow", [0.88, 0.66, 0.14], metallic=0.55, roughness=0.42, tex_kind="metal", edge_wear=0.72, grime=0.55)
        m_lamp = make_handcrafted_material("Gen_FloodGlow", [0.95, 0.98, 1.0], metallic=0.0, roughness=0.08, emissive_rgb=[0.92, 0.96, 1.0], allow_blood=False)
        m_panel = make_handcrafted_material("Gen_PanelLED", [0.18, 0.95, 0.42], metallic=0.0, roughness=0.1, emissive_rgb=[0.18, 0.95, 0.42], allow_blood=False)
        parts.append(add_part("GenSkid", "box", (1.55, 0.98, 0.14), (0, 0, 0.07), mat=m_sec, bevel_w=0.015))
        parts.append(add_part("GenEngine", "box", (1.36, 0.82, 0.92), (0, 0, 0.58), mat=m_yel, bevel_w=0.025))
        parts.append(add_part("GenPanel", "box", (0.42, 0.06, 0.36), (0.28, -0.43, 0.66), mat=m_sec, bevel_w=0.008))
        parts.append(add_part("GenLED", "box", (0.16, 0.03, 0.08), (0.28, -0.46, 0.72), mat=m_panel, bevel_w=0.004))
        parts.append(add_part("GenExhaust", "cylinder", (0.06, 0.55), (-0.48, 0.25, 1.25), mat=m_sec, segs=12))
        parts.append(add_part("GenMast", "cylinder", (0.065, 3.2), (0, 0.18, 2.55), mat=m_sec, segs=14))
        parts.append(add_part("GenCrossbar", "box", (1.10, 0.10, 0.10), (0, 0.18, 4.10), mat=m_sec, bevel_w=0.01))
        for lx in (-0.38, 0.38):
            parts.append(add_part("GenFloodHead", "box", (0.34, 0.18, 0.24), (lx, 0.12, 4.24), rot_deg=(-14, 0, 0), mat=m_sec, bevel_w=0.015))
            parts.append(add_part("GenFloodLens", "box", (0.28, 0.06, 0.18), (lx, 0.02, 4.22), rot_deg=(-14, 0, 0), mat=m_lamp, bevel_w=0.006))
    elif kind == "medkit":
        m_case = make_handcrafted_material("Med_Case", [0.88, 0.90, 0.92], metallic=0.15, roughness=0.35, tex_kind="metal", edge_wear=0.35, grime=0.25)
        m_red = make_handcrafted_material("Med_Red", [0.82, 0.12, 0.12], metallic=0.10, roughness=0.40, tex_kind="metal", edge_wear=0.30)
        m_cross = make_handcrafted_material("Med_Cross", [0.15, 0.95, 0.35], metallic=0.0, roughness=0.15, emissive_rgb=[0.15, 0.95, 0.35], allow_blood=False)
        parts.append(add_part("MedBody", "box", (0.46, 0.34, 0.18), (0, 0, 0.09), mat=m_case, bevel_w=0.015))
        parts.append(add_part("MedRim", "box", (0.48, 0.36, 0.035), (0, 0, 0.11), mat=m_red, bevel_w=0.006))
        parts.append(add_part("MedCrossH", "box", (0.18, 0.055, 0.02), (0, 0, 0.185), mat=m_cross, bevel_w=0.003))
        parts.append(add_part("MedCrossV", "box", (0.055, 0.18, 0.02), (0, 0, 0.185), mat=m_cross, bevel_w=0.003))
        parts.append(add_part("MedHandle", "box", (0.16, 0.03, 0.04), (0, -0.19, 0.09), mat=m_sec, bevel_w=0.005))
    elif kind == "ammo_box":
        m_olive = make_handcrafted_material("Ammo_Olive", [0.22, 0.30, 0.18], metallic=0.68, roughness=0.48, tex_kind="metal", edge_wear=0.70, grime=0.55)
        m_brass = make_handcrafted_material("Ammo_Brass", [0.85, 0.68, 0.22], metallic=0.88, roughness=0.28, tex_kind="metal", emissive_rgb=[0.45, 0.35, 0.08])
        parts.append(add_part("AmmoBody", "box", (0.42, 0.24, 0.28), (0, 0, 0.14), mat=m_olive, bevel_w=0.010))
        parts.append(add_part("AmmoLid", "box", (0.44, 0.26, 0.045), (0, 0, 0.29), mat=m_olive, bevel_w=0.008))
        parts.append(add_part("AmmoClasp", "box", (0.06, 0.025, 0.09), (0, -0.13, 0.24), mat=m_sec, bevel_w=0.003))
        parts.append(add_part("AmmoStripe", "box", (0.28, 0.25, 0.045), (0, 0, 0.15), mat=m_brass, bevel_w=0.002))
        parts.append(add_part("AmmoHandle", "box", (0.18, 0.028, 0.035), (0, 0, 0.325), mat=m_sec, bevel_w=0.005))
    elif kind == "grenade":
        m_olive = make_handcrafted_material("Gren_Olive", [0.24, 0.32, 0.18], metallic=0.55, roughness=0.48, tex_kind="metal", edge_wear=0.65, grime=0.50)
        m_brass = make_handcrafted_material("Gren_Brass", [0.85, 0.70, 0.24], metallic=0.88, roughness=0.26, tex_kind="metal")
        m_led = make_handcrafted_material("Gren_LED", [1.0, 0.12, 0.08], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.12, 0.08], allow_blood=False)
        parts.append(add_part("GrenBody", "sphere", (0.055,), (0, 0, 0.062), mat=m_olive, segs=18))
        for rz in (0.042, 0.062, 0.082):
            parts.append(add_part("GrenBand", "cylinder", (0.056, 0.008), (0, 0, rz), mat=m_sec, bevel_w=0.002, segs=18))
        parts.append(add_part("GrenFuse", "cylinder", (0.018, 0.032), (0, 0, 0.122), mat=m_brass, bevel_w=0.003, segs=14))
        parts.append(add_part("GrenSpoon", "box", (0.014, 0.022, 0.075), (0.042, 0, 0.095), rot_deg=(0, 14, 0), mat=m_sec, bevel_w=0.002))
        parts.append(add_part("GrenPin", "cylinder", (0.016, 0.005), (-0.024, 0, 0.130), rot_deg=(90, 0, 0), mat=m_brass, segs=12))
        parts.append(add_part("GrenLED", "sphere", (0.009,), (0, -0.048, 0.085), mat=m_led, segs=10))
    elif kind == "streetlight":
        m_pole = make_handcrafted_material("Lamp_Steel", [0.18, 0.20, 0.23], metallic=0.78, roughness=0.42, tex_kind="metal", edge_wear=0.65, grime=0.50)
        m_bulb = make_handcrafted_material("Lamp_Bulb", [1.0, 0.85, 0.52], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.82, 0.45], allow_blood=False)
        parts.append(add_part("LampBase", "cylinder", (0.16, 0.45), (0, 0, 0.225), mat=m_pole, bevel_w=0.012, segs=16))
        parts.append(add_part("LampPole", "cylinder", (0.075, 4.8), (0, 0, 2.60), mat=m_pole, bevel_w=0.006, segs=16))
        parts.append(add_part("LampArm", "box", (0.09, 1.35, 0.09), (0, -0.62, 4.92), rot_deg=(-8, 0, 0), mat=m_pole, bevel_w=0.01))
        parts.append(add_part("LampHood", "box", (0.34, 0.52, 0.12), (0, -1.24, 4.84), mat=m_pole, bevel_w=0.015))
        parts.append(add_part("LampGlow", "box", (0.26, 0.42, 0.06), (0, -1.24, 4.76), mat=m_bulb, bevel_w=0.008))
    elif kind == "dumpster":
        m_dump = make_handcrafted_material("Dump_Green", [0.16, 0.34, 0.20], metallic=0.62, roughness=0.52, tex_kind="metal", edge_wear=0.72, grime=0.68)
        m_lid = make_handcrafted_material("Dump_Lid", [0.10, 0.11, 0.12], metallic=0.15, roughness=0.75, tex_kind="leather", edge_wear=0.40, grime=0.60)
        parts.append(add_part("DumpBody", "box", (1.65, 1.15, 1.12), (0, 0, 0.62), mat=m_dump, bevel_w=0.018))
        parts.append(add_part("DumpRim", "box", (1.74, 1.24, 0.09), (0, 0, 1.18), mat=m_dump, bevel_w=0.010))
        parts.append(add_part("DumpLid", "box", (1.66, 1.18, 0.08), (0, 0.02, 1.26), rot_deg=(-6, 0, 0), mat=m_lid, bevel_w=0.012))
        for sx in (-0.86, 0.86):
            parts.append(add_part("DumpPocket", "box", (0.14, 0.32, 0.18), (sx, 0, 0.72), mat=m_sec, bevel_w=0.008))
    elif kind == "hydrant":
        m_hyd = make_handcrafted_material("Hyd_Red", [0.80, 0.12, 0.10], metallic=0.65, roughness=0.40, tex_kind="metal", edge_wear=0.70, grime=0.45)
        parts.append(add_part("HydBase", "cylinder", (0.19, 0.14), (0, 0, 0.07), mat=m_hyd, bevel_w=0.01, segs=16))
        parts.append(add_part("HydBody", "cylinder", (0.13, 0.62), (0, 0, 0.42), mat=m_hyd, bevel_w=0.01, segs=16))
        parts.append(add_part("HydCap", "sphere", (0.14,), (0, 0, 0.74), mat=m_hyd, segs=14))
        parts.append(add_part("HydTopNut", "cylinder", (0.04, 0.08), (0, 0, 0.88), mat=m_sec, segs=8))
        parts.append(add_part("HydNozzleX", "cylinder", (0.055, 0.36), (0, 0, 0.56), rot_deg=(0, 90, 0), mat=m_sec, segs=12))
        parts.append(add_part("HydNozzleF", "cylinder", (0.065, 0.12), (0, -0.14, 0.52), rot_deg=(90, 0, 0), mat=m_sec, segs=12))
    elif kind == "barrier":
        m_conc = make_handcrafted_material("Bar_Conc", [0.56, 0.57, 0.58], metallic=0.05, roughness=0.88, tex_kind="cloth", edge_wear=0.65, grime=0.72)
        m_warn = make_handcrafted_material("Bar_Warn", [0.92, 0.72, 0.10], metallic=0.10, roughness=0.45, tex_kind="metal", edge_wear=0.50)
        parts.append(add_part("BarFoot", "box", (2.20, 0.62, 0.24), (0, 0, 0.12), mat=m_conc, bevel_w=0.02))
        parts.append(add_part("BarWall", "box", (2.16, 0.30, 0.72), (0, 0, 0.56), mat=m_conc, bevel_w=0.025))
        for bx in (-0.75, 0.0, 0.75):
            parts.append(add_part("BarStripe", "box", (0.34, 0.32, 0.16), (bx, 0, 0.76), mat=m_warn, bevel_w=0.005))
    elif kind == "bench":
        m_wood_b = make_handcrafted_material("Bench_Wood", [0.46, 0.30, 0.18], metallic=0.04, roughness=0.78, tex_kind="wood", edge_wear=0.45, grime=0.50)
        for sx in (-0.72, 0.72):
            parts.append(add_part("BenchLegF", "box", (0.08, 0.08, 0.46), (sx, -0.22, 0.23), mat=m_sec, bevel_w=0.006))
            parts.append(add_part("BenchLegB", "box", (0.08, 0.08, 0.88), (sx, 0.22, 0.44), mat=m_sec, bevel_w=0.006))
        parts.append(add_part("BenchSeat", "box", (1.68, 0.52, 0.07), (0, 0.0, 0.46), mat=m_wood_b, bevel_w=0.008))
        parts.append(add_part("BenchBack", "box", (1.68, 0.07, 0.34), (0, 0.24, 0.74), rot_deg=(10, 0, 0), mat=m_wood_b, bevel_w=0.008))
    elif kind == "traffic_light":
        m_pole = make_handcrafted_material("Traf_Pole", [0.18, 0.19, 0.22], metallic=0.78, roughness=0.40, tex_kind="metal", edge_wear=0.60)
        m_box = make_handcrafted_material("Traf_Box", [0.85, 0.65, 0.10], metallic=0.35, roughness=0.45, tex_kind="metal")
        m_r = make_handcrafted_material("Traf_Red", [1.0, 0.10, 0.08], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.10, 0.08], allow_blood=False)
        m_y = make_handcrafted_material("Traf_Yel", [1.0, 0.75, 0.08], metallic=0.0, roughness=0.1, emissive_rgb=[0.85, 0.60, 0.05], allow_blood=False)
        m_g = make_handcrafted_material("Traf_Grn", [0.10, 0.95, 0.35], metallic=0.0, roughness=0.1, emissive_rgb=[0.10, 0.95, 0.35], allow_blood=False)
        parts.append(add_part("TrafBase", "cylinder", (0.20, 0.40), (0, 0, 0.20), mat=m_pole, bevel_w=0.015, segs=16))
        parts.append(add_part("TrafPole", "cylinder", (0.09, 5.2), (0, 0, 2.80), mat=m_pole, bevel_w=0.008, segs=16))
        parts.append(add_part("TrafArm", "box", (0.12, 3.2, 0.12), (0, -1.55, 5.25), mat=m_pole, bevel_w=0.01))
        parts.append(add_part("TrafHead", "box", (0.34, 0.30, 0.96), (0, -2.85, 4.75), mat=m_box, bevel_w=0.015))
        for lz, lmat in [(5.04, m_r), (4.75, m_y), (4.46, m_g)]:
            parts.append(add_part("TrafLens", "sphere", (0.095,), (0, -3.00, lz), mat=lmat, segs=12))
    elif kind == "turret":
        # Deployable Automated Tactical Sentry Turret (tripod legs + armored swivel head + twin barrels + cyan targeting laser!)
        m_tur = make_handcrafted_material("Tur_Steel", [0.22, 0.25, 0.29], metallic=0.80, roughness=0.34, tex_kind="metal", edge_wear=0.72, grime=0.45)
        m_bar = make_handcrafted_material("Tur_Barrel", [0.14, 0.15, 0.18], metallic=0.90, roughness=0.25, tex_kind="metal")
        m_eye = make_handcrafted_material("Tur_Sensor", [0.12, 0.88, 1.0], metallic=0.0, roughness=0.1, emissive_rgb=[0.12, 0.88, 1.0], allow_blood=False)
        for ang_d in (0, 120, 240):
            rad = math.radians(ang_d)
            lx, ly = math.sin(rad) * 0.24, math.cos(rad) * 0.24
            parts.append(add_part("TurLeg", "cylinder", (0.032, 0.82), (lx, ly, 0.36), rot_deg=(math.cos(rad)*22, -math.sin(rad)*22, 0), mat=m_tur, segs=12))
        parts.append(add_part("TurHub", "cylinder", (0.14, 0.20), (0, 0, 0.72), mat=m_tur, bevel_w=0.01, segs=16))
        parts.append(add_part("TurHead", "box", (0.34, 0.44, 0.26), (0, 0.02, 0.96), mat=m_tur, bevel_w=0.015))
        parts.append(add_part("TurAmmoDrum", "cylinder", (0.11, 0.16), (0.22, 0.04, 0.94), rot_deg=(0, 90, 0), mat=m_sec, segs=14))
        for bx in (-0.07, 0.07):
            parts.append(add_part("TurBarrel", "cylinder", (0.022, 0.56), (bx, -0.44, 0.95), rot_deg=(90, 0, 0), mat=m_bar, segs=14))
        parts.append(add_part("TurSensor", "sphere", (0.045,), (0, -0.22, 1.04), mat=m_eye, segs=12))
    else:
        parts.append(add_part("CrateCore", "box", (0.90, 0.90, 0.90), (0, 0, 0.47), mat=m_main, bevel_w=0.015))
        for z in (0.06, 0.88):
            parts.append(add_part("Trim", "box", (1.0, 1.0, 0.10), (0, 0, z), mat=m_sec, bevel_w=0.008))
        for sx in (-0.46, 0.46):
            for sy in (-0.46, 0.46):
                parts.append(add_part("Post", "box", (0.10, 0.10, 0.94), (sx, sy, 0.47), mat=m_sec, bevel_w=0.008))
    if kind == "police":
        # Flashing red/blue rooftop police lightbar!
        m_bar = make_handcrafted_material("PolBar", [0.15, 0.16, 0.18], metallic=0.7, roughness=0.35, tex_kind="metal")
        m_red = make_handcrafted_material("PolRed", [1.0, 0.10, 0.10], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.10, 0.10], allow_blood=False)
        m_blu = make_handcrafted_material("PolBlue", [0.12, 0.45, 1.0], metallic=0.0, roughness=0.1, emissive_rgb=[0.12, 0.45, 1.0], allow_blood=False)
        parts.append(add_part("LightbarBase", "box", (1.10, 0.24, 0.08), (0, 0.12, 1.44), mat=m_bar, bevel_w=0.015))
        parts.append(add_part("LightbarRed", "box", (0.44, 0.20, 0.11), (-0.30, 0.12, 1.50), mat=m_red, bevel_w=0.015))
        parts.append(add_part("LightbarBlue", "box", (0.44, 0.20, 0.11), (0.30, 0.12, 1.50), mat=m_blu, bevel_w=0.015))
    elif kind == "swat_van":
        # PS3 Armored SWAT Tactical Riot Van (beveled navy/charcoal armor plating, ballistic louvers, red/blue roof lightbar, 4 articulated wheels!)
        m_swat = make_handcrafted_material("SWAT_Armor", [0.10, 0.13, 0.18], metallic=0.68, roughness=0.30, tex_kind="metal", edge_wear=0.72, grime=0.42)
        m_red = make_handcrafted_material("SWAT_Red", [1.0, 0.10, 0.10], metallic=0.0, roughness=0.08, emissive_rgb=[1.0, 0.10, 0.10], allow_blood=False)
        m_blu = make_handcrafted_material("SWAT_Blue", [0.12, 0.48, 1.0], metallic=0.0, roughness=0.08, emissive_rgb=[0.12, 0.48, 1.0], allow_blood=False)
        parts.append(add_part("SWAT_Hull", "box", (2.15, 3.10, 1.48), (0, 0.55, 1.48), mat=m_swat, bevel_w=0.08))
        parts.append(add_part("SWAT_RoofHatch", "box", (0.95, 0.95, 0.14), (0, 0.65, 2.26), mat=m_trim, bevel_w=0.02))
        parts.append(add_part("SWAT_Ram", "box", (2.05, 0.32, 0.48), (0, -2.28, 0.58), mat=m_trim, bevel_w=0.03))
        parts.append(add_part("SWAT_BarBase", "box", (1.28, 0.24, 0.08), (0, -0.55, 2.26), mat=m_trim, bevel_w=0.015))
        parts.append(add_part("SWAT_BarRed", "box", (0.52, 0.20, 0.12), (-0.34, -0.55, 2.34), mat=m_red, bevel_w=0.015))
        parts.append(add_part("SWAT_BarBlue", "box", (0.52, 0.20, 0.12), ( 0.34, -0.55, 2.34), mat=m_blu, bevel_w=0.015))
    elif kind == "ambulance":
        # Boxy white & red emergency ambulance rear medical compartment + flashing red beacons!
        m_amb_w = make_handcrafted_material("AmbWhite", [0.90, 0.91, 0.93], metallic=0.25, roughness=0.35, tex_kind="metal", edge_wear=0.40, grime=0.45)
        m_amb_r = make_handcrafted_material("AmbRed", [0.88, 0.10, 0.10], metallic=0.20, roughness=0.32, tex_kind="metal")
        m_red = make_handcrafted_material("AmbBeacon", [1.0, 0.12, 0.10], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.12, 0.10], allow_blood=False)
        parts.append(add_part("AmbBox", "box", (1.92, 2.55, 1.42), (0, 0.82, 1.48), mat=m_amb_w, bevel_w=0.06))
        parts.append(add_part("AmbStripe", "box", (1.96, 2.58, 0.22), (0, 0.82, 1.38), mat=m_amb_r, bevel_w=0.01))
        for sx in (-0.65, 0.65):
            parts.append(add_part("AmbLight", "box", (0.34, 0.20, 0.14), (sx, -0.35, 2.22), mat=m_red, bevel_w=0.015))

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return parts[0], None


def build_ps2_quadruped(kind="hound"):
    """Continuous organic 4-legged PS2/PS3 beast/hound (Skin + Subsurf + Displace) grounded at Z=0."""
    global _MAIN_BODY_OBJ
    m_hide = make_handcrafted_material("PS2_BeastHide", C1, metallic=0.04, roughness=0.78, tex_kind="skin", edge_wear=0.35, grime=0.72, bump_strength=0.52)
    m_claw = make_handcrafted_material("PS2_BeastBone", [0.76, 0.72, 0.62], metallic=0.08, roughness=0.45, tex_kind="wood", edge_wear=0.55, bump_strength=0.35)
    m_eye = make_handcrafted_material("PS2_BeastEye", C3, metallic=0.1, roughness=0.18, emissive_rgb=C3 if ("glowing" in MODS or "toxic" in MODS) else [0.85, 0.18, 0.08])

    # Spine along Y (-Y = head/front, +Y = rump/tail), legs down to Z=0.04
    verts = [
        (0.0,  0.42, 0.56),  # 0 pelvis/rump
        (0.0,  0.05, 0.58),  # 1 mid-ribcage
        (0.0, -0.34, 0.62),  # 2 shoulders/chest
        (0.0, -0.54, 0.74),  # 3 neck
        (0.0, -0.74, 0.76),  # 4 skull
        (0.0, -0.94, 0.70),  # 5 snout tip
        (0.0,  0.66, 0.64),  # 6 tail mid
        (0.0,  0.86, 0.58),  # 7 tail tip
        # Front Left Leg (8..10)
        (-0.17, -0.32, 0.54), (-0.18, -0.35, 0.28), (-0.18, -0.38, 0.05),
        # Front Right Leg (11..13)
        ( 0.17, -0.32, 0.54), ( 0.18, -0.35, 0.28), ( 0.18, -0.38, 0.05),
        # Back Left Leg (14..16)
        (-0.18,  0.38, 0.52), (-0.19,  0.44, 0.27), (-0.19,  0.40, 0.05),
        # Back Right Leg (17..19)
        ( 0.18,  0.38, 0.52), ( 0.19,  0.44, 0.27), ( 0.19,  0.40, 0.05),
    ]
    edges = [
        (0,1), (1,2), (2,3), (3,4), (4,5), (0,6), (6,7),
        (2,8), (8,9), (9,10), (2,11), (11,12), (12,13),
        (0,14), (14,15), (15,16), (0,17), (17,18), (18,19),
    ]
    radii = [
        (0.16, 0.17), (0.18, 0.20), (0.20, 0.22), (0.13, 0.14), (0.14, 0.14), (0.08, 0.08),
        (0.05, 0.05), (0.025, 0.025),
        (0.085, 0.085), (0.06, 0.06), (0.055, 0.065),
        (0.085, 0.085), (0.06, 0.06), (0.055, 0.065),
        (0.095, 0.095), (0.065, 0.065), (0.055, 0.065),
        (0.095, 0.095), (0.065, 0.065), (0.055, 0.065),
    ]
    me = bpy.data.meshes.new("QuadBody")
    me.from_pydata(verts, edges, [])
    body = bpy.data.objects.new("PS2_Quadruped", me)
    scene.collection.objects.link(body)
    sk = body.modifiers.new("Skin", "SKIN")
    for i, (rx, ry) in enumerate(radii):
        body.data.skin_vertices[0].data[i].radius = (rx, ry)
    sub = body.modifiers.new("Subsurf", "SUBSURF")
    sub.levels = 2; sub.render_levels = 2
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.modifier_apply(modifier=sk.name)
    bpy.ops.object.modifier_apply(modifier=sub.name)
    body.data.materials.append(m_hide)

    # Ground feet cleanly at Z=0
    min_z = min(v.co.z for v in body.data.vertices)
    for v in body.data.vertices:
        v.co.z -= min_z

    parts = [body]
    # Ears, eyes, lower jaw & fangs (flush!)
    for sx in (-1.0, 1.0):
        parts.append(add_part("Ear", "cone", (0.045, 0.13), (0.09 * sx, -0.70, 0.90), rot_deg=(-18, 12 * sx, 0), mat=m_hide))
        parts.append(add_part("Eye", "sphere", 0.024, (0.075 * sx, -0.81, 0.80), mat=m_eye, segs=12))
        parts.append(add_part("Fang", "cone", (0.016, 0.055), (0.045 * sx, -0.90, 0.66), rot_deg=(180, 0, 0), mat=m_claw, segs=10))
    for px, py in [(-0.18, -0.40), (0.18, -0.40), (-0.19, 0.38), (0.19, 0.38)]:
        parts.append(add_part("PawPad", "box", (0.11, 0.14, 0.05), (px, py, 0.025), mat=m_hide, bevel_w=0.01))

    SOCKETS.clear()
    SOCKETS.update({
        "head": (0.0, -0.74, 0.84), "neck": (0.0, -0.52, 0.76),
        "back": (0.0, 0.02, 0.76), "chest": (0.0, -0.38, 0.62), "tail": (0.0, 0.66, 0.66),
    })
    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
    _MAIN_BODY_OBJ = body
    return body, None


def build_ps2_melee(kind="sword"):
    """Forged PS2/PS3 melee weapon (sword, katana, axe, knife, hammer) with zero floating parts."""
    global _MAIN_BODY_OBJ
    m_steel = make_handcrafted_material("PS2_BladeSteel", [0.74, 0.77, 0.81], metallic=0.88, roughness=0.26, tex_kind="metal", edge_wear=0.78, grime=0.38, bump_strength=0.30)
    m_guard = make_handcrafted_material("PS2_GuardMetal", C2, metallic=0.78, roughness=0.38, tex_kind="metal", edge_wear=0.68, grime=0.52, bump_strength=0.42)
    m_grip = make_handcrafted_material("PS2_GripLeather", [0.26, 0.16, 0.10], metallic=0.05, roughness=0.82, tex_kind="leather", edge_wear=0.40, grime=0.65, bump_strength=0.55)

    parts = []
    # Vertical orientation (pommel near Z=0, tip up +Z) for crisp silhouette & easy hand socket mounting
    parts.append(add_part("Pommel", "sphere", 0.036, (0, 0, 0.04), mat=m_guard, segs=14))
    parts.append(add_part("Grip", "cylinder", (0.022, 0.22), (0, 0, 0.16), mat=m_grip, bevel_w=0.004, segs=16))
    if kind in ("axe", "hatchet", "hammer"):
        parts.append(add_part("Shaft", "cylinder", (0.024, 0.68), (0, 0, 0.56), mat=m_grip, bevel_w=0.005, segs=16))
        parts.append(add_part("Collar", "box", (0.065, 0.065, 0.12), (0, 0, 0.80), mat=m_guard, bevel_w=0.006))
        parts.append(add_part("AxeHead", "box", (0.032, 0.26, 0.19), (0, -0.09, 0.81), mat=m_steel, bevel_w=0.008))
        parts.append(add_part("BackSpike", "cone", (0.028, 0.11), (0, 0.09, 0.81), rot_deg=(-90, 0, 0), mat=m_steel, segs=12))
    else:
        blade_len = 0.28 if kind == "knife" else 0.76
        guard_w = 0.11 if kind == "knife" else 0.22
        parts.append(add_part("Crossguard", "box", (0.042, guard_w, 0.034), (0, 0, 0.28), mat=m_guard, bevel_w=0.006))
        parts.append(add_part("Blade", "box", (0.014, 0.056, blade_len), (0, 0, 0.29 + blade_len * 0.5), mat=m_steel, bevel_w=0.003))
        parts.append(add_part("BladeTip", "cone", (0.029, 0.10), (0, 0, 0.29 + blade_len + 0.045), mat=m_steel, segs=4))

    if any(k in PROMPT.lower() for k in ("fps", "viewmodel", "first person", "first-person", "with hands")):
        m_sleeve = make_handcrafted_material("FPS_KnifeSleeve", [0.22, 0.27, 0.20], metallic=0.05, roughness=0.85, tex_kind="cloth", edge_wear=0.45, grime=0.5)
        m_glove = make_handcrafted_material("FPS_KnifeGlove", [0.14, 0.15, 0.17], metallic=0.15, roughness=0.62, tex_kind="leather", edge_wear=0.55, grime=0.45)
        parts.append(add_part("FPS_KnifePalm", "box", (0.072, 0.078, 0.11), (0.012, 0.018, 0.16), mat=m_glove, bevel_w=0.014))
        parts.append(add_part("FPS_KnifeWrist", "cylinder", (0.038, 0.07), (0.035, 0.08, 0.09), rot_deg=(58, 0, -18), mat=m_glove, bevel_w=0.005, segs=14))
        parts.append(add_part("FPS_KnifeForearm", "cylinder", (0.044, 0.34), (0.085, 0.24, -0.02), rot_deg=(64, 0, -18), mat=m_sleeve, bevel_w=0.006, segs=16))

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    _MAIN_BODY_OBJ = parts[0]
    return parts[0], None


def build_ps2_building(kind="bunker"):
    """Weathered PS2/PS3 architectural structure (bunker, house, watchtower) grounded at Z=0."""
    global _MAIN_BODY_OBJ
    m_wall = make_handcrafted_material("PS2_ConcreteWall", C1, metallic=0.04, roughness=0.88, tex_kind="cloth", edge_wear=0.55, grime=0.72, bump_strength=0.62)
    m_trim = make_handcrafted_material("PS2_MetalTrim", C2, metallic=0.65, roughness=0.48, tex_kind="metal", edge_wear=0.68, grime=0.58, bump_strength=0.45)
    m_win = make_handcrafted_material("PS2_WindowGlow", [0.16, 0.22, 0.28], metallic=0.85, roughness=0.15, emissive_rgb=[0.35, 0.28, 0.14])

    parts = []
    if kind == "watchtower":
        m_beacon = make_handcrafted_material("PS2_TowerBeacon", [1.0, 0.15, 0.08], metallic=0.0, roughness=0.1, emissive_rgb=[1.0, 0.15, 0.08], allow_blood=False)
        # 4 tall steel corner stilts + cross-braces + elevated guard cabin + roof + red warning beacon
        for sx in (-1.05, 1.05):
            for sy in (-1.05, 1.05):
                parts.append(add_part("TowerLeg", "box", (0.20, 0.20, 4.4), (sx, sy, 2.2), mat=m_trim, bevel_w=0.015))
        for hz in (1.2, 2.6, 3.8):
            parts.append(add_part("BraceX", "box", (2.2, 0.12, 0.12), (0, -1.05, hz), mat=m_trim, bevel_w=0.008))
            parts.append(add_part("BraceX2", "box", (2.2, 0.12, 0.12), (0, 1.05, hz), mat=m_trim, bevel_w=0.008))
            parts.append(add_part("BraceY", "box", (0.12, 2.2, 0.12), (-1.05, 0, hz), mat=m_trim, bevel_w=0.008))
            parts.append(add_part("BraceY2", "box", (0.12, 2.2, 0.12), (1.05, 0, hz), mat=m_trim, bevel_w=0.008))
        parts.append(add_part("DeckFloor", "box", (2.6, 2.6, 0.20), (0, 0, 4.35), mat=m_trim, bevel_w=0.02))
        parts.append(add_part("CabinLower", "box", (2.3, 2.3, 1.05), (0, 0, 4.95), mat=m_wall, bevel_w=0.02))
        parts.append(add_part("CabinGlass", "box", (2.18, 2.18, 0.65), (0, 0, 5.75), mat=m_win, bevel_w=0.01))
        parts.append(add_part("TowerRoof", "box", (2.85, 2.85, 0.22), (0, 0, 6.22), mat=m_trim, bevel_w=0.02))
        parts.append(add_part("BeaconPole", "cylinder", (0.05, 0.45), (0, 0, 6.52), mat=m_trim, segs=12))
        parts.append(add_part("BeaconLight", "sphere", (0.14,), (0, 0, 6.80), mat=m_beacon, segs=14))
    elif kind in ("house", "store", "warehouse"):
        # EXPLORABLE HOLLOW BUILDING with wide open front & back doorways, interior floor, ceiling lamp, and roof!
        m_floor = make_handcrafted_material("PS2_IntFloor", [0.34, 0.26, 0.20], metallic=0.04, roughness=0.80, tex_kind="wood", edge_wear=0.35, grime=0.55)
        m_sign = make_handcrafted_material("PS2_ShopSign", [0.12, 0.72, 0.88] if kind == "store" else [0.85, 0.55, 0.16], metallic=0.1, roughness=0.2, emissive_rgb=[0.18, 0.82, 0.96] if kind == "store" else [0.90, 0.60, 0.18])
        W, D, H = 6.2, 5.4, 3.2
        t = 0.28
        # Floor slab & Roof slab
        parts.append(add_part("IntFloor", "box", (W, D, 0.14), (0, 0, 0.07), mat=m_floor, bevel_w=0.01))
        parts.append(add_part("RoofSlab", "box", (W + 0.45, D + 0.45, 0.26), (0, 0, H + 0.13), mat=m_trim, bevel_w=0.02))
        # Left & Right solid side walls
        parts.append(add_part("WallL", "box", (t, D, H), (-W * 0.5 + t * 0.5, 0, H * 0.5), mat=m_wall, bevel_w=0.015))
        parts.append(add_part("WallR", "box", (t, D, H), ( W * 0.5 - t * 0.5, 0, H * 0.5), mat=m_wall, bevel_w=0.015))
        # Front (-Y) & Back (+Y) walls split with a wide 2.2m WALK-THROUGH DOORWAY in the center!
        seg_w = (W - 2.2) * 0.5
        for wy in (-D * 0.5 + t * 0.5, D * 0.5 - t * 0.5):
            parts.append(add_part("WallDoorL", "box", (seg_w, t, H), (-W * 0.5 + seg_w * 0.5, wy, H * 0.5), mat=m_wall, bevel_w=0.015))
            parts.append(add_part("WallDoorR", "box", (seg_w, t, H), ( W * 0.5 - seg_w * 0.5, wy, H * 0.5), mat=m_wall, bevel_w=0.015))
            parts.append(add_part("DoorLintel", "box", (2.3, t + 0.04, 0.65), (0, wy, H - 0.325), mat=m_trim, bevel_w=0.012))
        # Exterior glowing shopfront sign + interior ceiling light fixture
        parts.append(add_part("FrontSign", "box", (2.8, 0.12, 0.46), (0, -D * 0.5 - 0.08, H + 0.08), mat=m_sign, bevel_w=0.012))
        parts.append(add_part("IntLamp", "box", (0.75, 0.26, 0.10), (0, 0, H - 0.06), mat=m_win, bevel_w=0.01))
    elif kind == "gas_station":
        # Open Walk-Through Gas Station Canopy + Glowing Red/Amber Trim + Twin Fuel Pumps!
        m_can = make_handcrafted_material("Gas_Canopy", [0.86, 0.88, 0.90], metallic=0.35, roughness=0.40, tex_kind="metal", edge_wear=0.45, grime=0.50)
        m_red = make_handcrafted_material("Gas_Red", [0.88, 0.14, 0.12], metallic=0.25, roughness=0.32, tex_kind="metal", emissive_rgb=[0.75, 0.10, 0.08])
        m_pump = make_handcrafted_material("Gas_Pump", [0.78, 0.16, 0.14], metallic=0.50, roughness=0.38, tex_kind="metal", edge_wear=0.55)
        parts.append(add_part("CanopyRoof", "box", (7.4, 5.2, 0.48), (0, 0, 4.10), mat=m_can, bevel_w=0.03))
        parts.append(add_part("CanopyTrim", "box", (7.52, 5.32, 0.18), (0, 0, 4.14), mat=m_red, bevel_w=0.01))
        for sx in (-2.9, 2.9):
            for sy in (-1.8, 1.8):
                parts.append(add_part("CanopyPillar", "box", (0.38, 0.38, 4.0), (sx, sy, 2.0), mat=m_trim, bevel_w=0.02))
        # Twin Fuel Pump Islands in center
        parts.append(add_part("PumpIsland", "box", (4.2, 1.1, 0.18), (0, 0, 0.09), mat=m_wall, bevel_w=0.02))
        for px in (-1.2, 1.2):
            parts.append(add_part("FuelPump", "box", (0.68, 0.56, 1.55), (px, 0, 0.95), mat=m_pump, bevel_w=0.02))
            parts.append(add_part("PumpScreen", "box", (0.44, 0.58, 0.34), (px, 0, 1.32), mat=m_win, bevel_w=0.01))
    else:
        # Foundation + Main structure + Overhang roof + Doorway + Windows + Corner pillars
        parts.append(add_part("Foundation", "box", (3.4, 2.8, 0.22), (0, 0, 0.11), mat=m_trim, bevel_w=0.02))
        parts.append(add_part("MainWalls", "box", (3.1, 2.5, 2.2), (0, 0, 1.30), mat=m_wall, bevel_w=0.02))
        parts.append(add_part("RoofSlab", "box", (3.45, 2.85, 0.24), (0, 0, 2.48), mat=m_trim, bevel_w=0.02))
        # Heavy recessed front door (-Y face)
        parts.append(add_part("DoorFrame", "box", (0.96, 0.16, 1.68), (0, -1.26, 1.04), mat=m_trim, bevel_w=0.012))
        parts.append(add_part("BlastDoor", "box", (0.78, 0.10, 1.54), (0, -1.22, 0.98), mat=m_trim, bevel_w=0.01))
        # Framed slit/bunker windows
        for sx in (-1.02, 1.02):
            parts.append(add_part("WinFrame", "box", (0.64, 0.14, 0.52), (sx, -1.26, 1.58), mat=m_trim, bevel_w=0.01))
            parts.append(add_part("WinPane", "box", (0.52, 0.08, 0.38), (sx, -1.23, 1.58), mat=m_win, bevel_w=0.005))
        # 4 corner buttress pillars
        for sx in (-1.52, 1.52):
            for sy in (-1.22, 1.22):
                parts.append(add_part("Pillar", "box", (0.24, 0.24, 2.32), (sx, sy, 1.26), mat=m_trim, bevel_w=0.015))

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    _MAIN_BODY_OBJ = parts[0]
    return parts[0], None


def build_ps2_foliage(kind="tree"):
    """Organic PS2/PS3 tree / dead tree (gnarled Skin trunk + layered foliage clusters) grounded at Z=0."""
    global _MAIN_BODY_OBJ
    m_bark = make_handcrafted_material("PS2_Bark", [0.26, 0.18, 0.12], metallic=0.02, roughness=0.92, tex_kind="wood", edge_wear=0.35, grime=0.72, bump_strength=0.68)
    m_leaf = make_handcrafted_material("PS2_Leaves", [0.16, 0.34, 0.15], metallic=0.02, roughness=0.84, tex_kind="cloth", edge_wear=0.25, grime=0.45, bump_strength=0.52)

    verts = [
        (0.0, 0.0, 0.02), (0.02, -0.02, 0.85), (-0.03, 0.03, 1.65), (0.0, 0.0, 2.35),
        (-0.55, -0.25, 2.25), (0.58, 0.22, 2.15), (0.12, -0.52, 2.45),
    ]
    edges = [(0,1), (1,2), (2,3), (2,4), (2,5), (3,6)]
    radii = [(0.26, 0.26), (0.18, 0.18), (0.13, 0.13), (0.08, 0.08), (0.06, 0.06), (0.06, 0.06), (0.05, 0.05)]
    me = bpy.data.meshes.new("TreeTrunk")
    me.from_pydata(verts, edges, [])
    trunk = bpy.data.objects.new("PS2_Tree", me)
    scene.collection.objects.link(trunk)
    sk = trunk.modifiers.new("Skin", "SKIN")
    for i, (rx, ry) in enumerate(radii):
        trunk.data.skin_vertices[0].data[i].radius = (rx, ry)
    sub = trunk.modifiers.new("Subsurf", "SUBSURF")
    sub.levels = 1; sub.render_levels = 1
    bpy.context.view_layer.objects.active = trunk
    bpy.ops.object.modifier_apply(modifier=sk.name)
    bpy.ops.object.modifier_apply(modifier=sub.name)
    trunk.data.materials.append(m_bark)
    min_z = min(v.co.z for v in trunk.data.vertices)
    for v in trunk.data.vertices:
        v.co.z -= min_z

    parts = [trunk]
    if "dead" not in MODS and kind != "dead_tree":
        for loc, rad in [((0, 0, 2.65), 0.72), ((-0.52, -0.22, 2.32), 0.52), ((0.54, 0.20, 2.22), 0.50), ((0.10, -0.48, 2.52), 0.46)]:
            parts.append(add_part("Canopy", "sphere", rad, loc, mat=m_leaf, segs=12))

    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = trunk
    bpy.ops.object.join()
    _MAIN_BODY_OBJ = trunk
    return trunk, None


# ---------------------------------------------------------------------------
# AUTOMATIC FLOATING-PART SNAPPER (Zero-Floating-Parts Guarantee!)
# ---------------------------------------------------------------------------

def snap_floating_objects_to_body(main_obj, extra_objs):
    """Ensure EVERY accessory/extra mesh is physically embedded into main_obj — ZERO floating parts!"""
    if not extra_objs:
        return
    deps = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(main_obj, deps)
    mw_inv = main_obj.matrix_world.inverted()

    for eo in extra_objs:
        if eo == main_obj or eo.type != "MESH" or not eo.data.vertices:
            continue
        # Compute world-space center of accessory
        pts = [eo.matrix_world @ v.co for v in eo.data.vertices]
        center = sum(pts, Vector((0, 0, 0))) / len(pts)
        # Find nearest point on main body
        loc_local, normal, _, dist = bvh.find_nearest(mw_inv @ center)
        if loc_local is None:
            continue
        nearest_world = main_obj.matrix_world @ loc_local
        # Check minimum vertex distance to main body
        min_v_dist = min((bvh.find_nearest(mw_inv @ p)[3] or 0.0) for p in pts[::max(1, len(pts)//24)])
        if min_v_dist > 0.012:
            # Move accessory straight toward nearest body surface so it embeds cleanly by 0.015m!
            vec = nearest_world - center
            vlen = vec.length
            if vlen > 1e-5:
                shift = vec.normalized() * (min_v_dist + 0.015)
                eo.location += shift
                bpy.context.view_layer.update()


# ---------------------------------------------------------------------------
# 3-Map Cycles Baking + Rigging with Unweighted-Vertex Repair
# ---------------------------------------------------------------------------

def bake_three_maps(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.015)
    bpy.ops.object.mode_set(mode="OBJECT")

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    if USE_GPU_BAKE:
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            for ctype in ("OPTIX", "CUDA"):
                try:
                    prefs.compute_device_type = ctype
                    prefs.get_devices()
                    for dev in prefs.devices:
                        dev.use = True
                    scene.cycles.device = "GPU"
                    break
                except Exception:
                    continue
        except Exception:
            scene.cycles.device = "CPU"
    scene.cycles.samples = BAKE_SAMPLES
    scene.cycles.use_denoising = False
    scene.render.bake.margin = BAKE_MARGIN

    def _bake_pass(name, filepath, bake_type, colorspace="sRGB"):
        img = bpy.data.images.new(name, width=TEX_SIZE, height=TEX_SIZE)
        img.colorspace_settings.name = colorspace
        img.filepath_raw = filepath
        img.file_format = "PNG"
        for slot in obj.material_slots:
            if not slot.material or not slot.material.use_nodes:
                continue
            nt = slot.material.node_tree
            for n in nt.nodes:
                n.select = False
            tn = nt.nodes.new("ShaderNodeTexImage")
            tn.image = img
            tn.select = True
            nt.nodes.active = tn
        if bake_type == "DIFFUSE":
            scene.render.bake.use_pass_direct = False
            scene.render.bake.use_pass_indirect = False
            scene.render.bake.use_pass_color = True
        bpy.ops.object.bake(type=bake_type)
        img.save()
        return img

    def _bake_metallic_pass():
        """Bake each part's own metallic value (steel vs polymer/wood/cloth) into a grayscale map.
        Blender has no METALLIC bake type, so route the Principled Metallic input into an
        Emission shader for one EMIT bake, then restore the original surface links."""
        metal_path = OUT_ROUGH.replace("_rough", "_metal") if "_rough" in OUT_ROUGH else OUT_ROUGH[:-4] + "_metal.png"
        restore = []
        for slot in obj.material_slots:
            m = slot.material
            if not m or not m.use_nodes:
                continue
            nt_ = m.node_tree
            outn = next((n for n in nt_.nodes if n.type == "OUTPUT_MATERIAL"), None)
            bsdf_ = next((n for n in nt_.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if not outn or not bsdf_:
                continue
            prev = [l.from_socket for l in nt_.links if l.to_socket == outn.inputs["Surface"]]
            em = nt_.nodes.new("ShaderNodeEmission")
            em.inputs["Strength"].default_value = 1.0
            mi = bsdf_.inputs["Metallic"]
            if mi.is_linked:
                nt_.links.new(mi.links[0].from_socket, em.inputs["Color"])
            else:
                v = float(mi.default_value)
                em.inputs["Color"].default_value = (v, v, v, 1.0)
            nt_.links.new(em.outputs["Emission"], outn.inputs["Surface"])
            restore.append((nt_, outn, prev, em))
        try:
            img = _bake_pass("PS2_Metal", metal_path, "EMIT", "Non-Color")
        finally:
            for nt_, outn, prev, em in restore:
                nt_.nodes.remove(em)
                if prev:
                    nt_.links.new(prev[0], outn.inputs["Surface"])
        return img

    def _bake_emissive_pass():
        """Keep glowing parts (zombie eyes, red dots, tritium, lasers) glowing after the merge bake.
        Returns None when no material emits, so plain assets carry no extra texture."""
        glow = []
        for slot in obj.material_slots:
            m = slot.material
            if not m or not m.use_nodes:
                continue
            b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if not b or "Emission Strength" not in b.inputs:
                continue
            st = float(b.inputs["Emission Strength"].default_value)
            col = b.inputs["Emission Color"].default_value
            if st > 0.0 and max(col[0], col[1], col[2]) > 0.01:
                glow.append((b, st))
        if not glow:
            return None
        for b, _ in glow:
            b.inputs["Emission Strength"].default_value = 1.0
        # parts that do not glow must bake black, not their default white emission colour
        dark = []
        for slot in obj.material_slots:
            m = slot.material
            if not m or not m.use_nodes:
                continue
            b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if b and "Emission Strength" in b.inputs and all(b is not g for g, _ in glow):
                dark.append((b, float(b.inputs["Emission Strength"].default_value)))
                b.inputs["Emission Strength"].default_value = 0.0
        emit_path = OUT_ALBEDO.replace("_albedo", "_emit") if "_albedo" in OUT_ALBEDO else OUT_ALBEDO[:-4] + "_emit.png"
        try:
            img = _bake_pass("PS2_Emit", emit_path, "EMIT", "sRGB")
        finally:
            for b, st in glow + dark:
                b.inputs["Emission Strength"].default_value = st
        return img

    img_albedo = _bake_pass("PS2_Albedo", OUT_ALBEDO, "DIFFUSE", "sRGB")
    img_normal = _bake_pass("PS2_Normal", OUT_NORMAL, "NORMAL", "Non-Color")
    img_rough  = _bake_pass("PS2_Rough",  OUT_ROUGH,  "ROUGHNESS", "Non-Color")
    img_metal = _bake_metallic_pass()
    img_emit = _bake_emissive_pass()

    mat = bpy.data.materials.new("PS2_HandCrafted_Baked")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    ta = nt.nodes.new("ShaderNodeTexImage")
    ta.image = img_albedo
    nt.links.new(ta.outputs["Color"], bsdf.inputs["Base Color"])

    tr = nt.nodes.new("ShaderNodeTexImage")
    tr.image = img_rough
    nt.links.new(tr.outputs["Color"], bsdf.inputs["Roughness"])

    tn = nt.nodes.new("ShaderNodeTexImage")
    tn.image = img_normal
    n_map = nt.nodes.new("ShaderNodeNormalMap")
    n_map.inputs["Strength"].default_value = 1.15
    nt.links.new(tn.outputs["Color"], n_map.inputs["Color"])
    nt.links.new(n_map.outputs["Normal"], bsdf.inputs["Normal"])

    # Per-part metallic map (steel slide = metal, polymer grip / wood / gloves = dielectric).
    # The glTF exporter packs Roughness (G) + Metallic (B) into one metallicRoughness texture
    # and writes metallicFactor 1.0 so the texture drives it. A single global value made the
    # whole weapon 52% metal, which renders washed-out white under bloom + environment maps.
    tm = nt.nodes.new("ShaderNodeTexImage")
    tm.image = img_metal
    nt.links.new(tm.outputs["Color"], bsdf.inputs["Metallic"])
    if img_emit is not None and "Emission Color" in bsdf.inputs:
        te = nt.nodes.new("ShaderNodeTexImage")
        te.image = img_emit
        nt.links.new(te.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 3.2

    obj.data.materials.clear()
    obj.data.materials.append(mat)
    img_albedo.pack()
    img_normal.pack()
    img_rough.pack()
    img_metal.pack()
    if img_emit is not None:
        img_emit.pack()


def rig_and_animate_blender(obj, verts_spec):
    arm_data = bpy.data.armatures.new("PS2_Rig")
    arm_obj = bpy.data.objects.new("PS2_Armature", arm_data)
    scene.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")

    min_z = min(v[2] for v in verts_spec)
    def pt(i):
        return Vector((verts_spec[i][0], verts_spec[i][1], verts_spec[i][2] - min_z))

    bone_defs = [
        ("root", None, pt(0), pt(1)), ("spine", "root", pt(1), pt(2)), ("head", "spine", pt(3), pt(4)),
        ("arm_l", "spine", pt(5), pt(6)), ("forearm_l", "arm_l", pt(6), pt(7)),
        ("arm_r", "spine", pt(8), pt(9)), ("forearm_r", "arm_r", pt(9), pt(10)),
        ("leg_l", "root", pt(11), pt(12)), ("shin_l", "leg_l", pt(12), pt(13)),
        ("leg_r", "root", pt(15), pt(16)), ("shin_r", "leg_r", pt(16), pt(17)),
    ]
    eb_map = {}
    bone_mids = {}
    for name, parent, head, tail in bone_defs:
        eb = arm_data.edit_bones.new(name)
        eb.head = head
        eb.tail = tail if (tail - head).length > 0.01 else head + Vector((0, 0, 0.1))
        if parent and parent in eb_map:
            eb.parent = eb_map[parent]
        eb_map[name] = eb
        bone_mids[name] = (eb.head + eb.tail) * 0.5

    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    except Exception:
        bpy.ops.object.parent_set(type="ARMATURE_ENVELOPE")

    # CRITICAL FIX: Repair any unweighted/weakly-weighted vertices (e.g. armor/eyes/buckles)
    # so ZERO parts freeze or drift weirdly during walking!
    for v in obj.data.vertices:
        total_w = sum(g.weight for g in v.groups)
        if total_w < 0.05:
            # Bind cleanly to nearest bone midpoint
            best_name = min(bone_mids.keys(), key=lambda bn: (v.co - bone_mids[bn]).length)
            vg = obj.vertex_groups.get(best_name) or obj.vertex_groups.new(name=best_name)
            vg.add([v.index], 1.0, "REPLACE")

    # Smooth PS2 Walk Cycle
    bpy.ops.object.mode_set(mode="POSE")
    scene.frame_start = 1
    scene.frame_end = 25
    pb = arm_obj.pose.bones
    def set_rot(bname, frame, rx=0, ry=0, rz=0):
        if bname not in pb:
            return
        b = pb[bname]
        b.rotation_mode = "XYZ"
        b.rotation_euler = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ")
        b.keyframe_insert(data_path="rotation_euler", frame=frame)

    for fr, s in [(1, 1.0), (7, 0.0), (13, -1.0), (19, 0.0), (25, 1.0)]:
        set_rot("leg_l", fr, rx=24 * s)
        set_rot("leg_r", fr, rx=-24 * s)
        set_rot("shin_l", fr, rx=max(0, -22 * s))
        set_rot("shin_r", fr, rx=max(0, 22 * s))
        set_rot("arm_l", fr, rx=-12 * s)
        set_rot("arm_r", fr, rx=12 * s)
        set_rot("spine", fr, ry=5 * s, rz=3 * s)
        set_rot("head", fr, ry=-4 * s)

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def render_studio_preview(obj):
    bpy.ops.object.light_add(type="AREA", location=(2.2, -2.6, 2.8))
    key = bpy.context.active_object
    key.data.energy = 260.0
    key.data.size = 1.2
    key.data.color = (1.0, 0.96, 0.90)

    bpy.ops.object.light_add(type="AREA", location=(-2.4, 2.0, 2.2))
    rim = bpy.context.active_object
    rim.data.energy = 240.0
    rim.data.size = 1.0
    rim.data.color = (0.45, 0.78, 1.0)

    bpy.ops.object.light_add(type="AREA", location=(-2.0, -1.8, 1.0))
    fill = bpy.context.active_object
    fill.data.energy = 55.0

    bpy.ops.object.camera_add()
    cam = bpy.context.active_object
    scene.camera = cam

    pts = [obj.matrix_world @ Vector(b) for b in obj.bound_box]
    bmin = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    bmax = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (bmin + bmax) * 0.5
    rad = max(0.28, (bmax - bmin).length * 0.52)

    for lgt in (key, rim, fill):
        lgt.rotation_euler = (center - lgt.location).to_track_quat("-Z", "Y").to_euler()

    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 512
    scene.render.resolution_y = 512
    if scene.world is None:
        scene.world = bpy.data.worlds.new("StudioWorld")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.05, 0.065, 0.095, 1.0)
        bg.inputs["Strength"].default_value = 0.45

    cam.location = center + Vector((rad * 1.35, -rad * 2.05, rad * 0.55))
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = OUT_PREVIEW
    bpy.ops.render.render(write_still=True)

    for o in list(scene.objects):
        if o.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(o, do_unlink=True)


# ---------------------------------------------------------------------------
# Main Execution with Automatic Floating-Part Snapping!
# ---------------------------------------------------------------------------

# Prompt words -> the hand-built kind of each builder. Without this the procedural Blender path built
# EVERY vehicle as the same sedan, every building as a bunker and "gas station" as a crate
# (DEADLINE's truck.glb and city_car.glb came out with identical 2.10 x 1.39 x 4.44 boxes).
_P_LOW = " " + PROMPT.lower().replace("-", " ").replace("_", " ") + " "
_VEHICLE_KINDS = [
    ("helicopter", ("helicopter", "chopper", " heli ", "gunship")),
    ("swat_van", ("swat", "riot van", "armored van", "armoured van")),
    ("ambulance", ("ambulance", "paramedic", " ems ")),
    ("police", ("police", " cop ", "cruiser", "squad car", "patrol car")),
    ("truck", ("truck", "pickup", "pick up", " ute ")),
]
_BUILDING_KINDS = [
    ("gas_station", ("gas station", "petrol", "fuel station", "filling station", "service station")),
    ("watchtower", ("watchtower", "watch tower", "lookout", "guard tower", "sniper tower")),
    ("store", ("store", "shop", "market", "diner", "pharmacy", "mall", " bar ", " pub ")),
    ("warehouse", ("warehouse", "garage", "hangar", "factory", "depot")),
    ("house", ("house", "home", "cabin", "cottage", "shack", "shed", "farmhouse")),
]
_FOLIAGE_KINDS = [("dead_tree", ("dead", "bare", "leafless", "spooky", "burnt", "burned", "withered"))]
_PROP_KINDS = [
    ("supply_drop", ("supply drop", "airdrop", "air drop", "parachute crate")),
    ("generator", ("generator", "power gen")),
    ("traffic_light", ("traffic light", "stop light", "stoplight", "traffic signal")),
    ("streetlight", ("street light", "streetlight", "street lamp", "lamp post", "lamppost", "light pole")),
    ("dumpster", ("dumpster", "skip bin", "trash bin", "garbage bin")),
    ("hydrant", ("hydrant",)),
    ("grenade", ("grenade", "frag ")),
    ("medkit", ("medkit", "med kit", "first aid", "health pack")),
    ("ammo_box", ("ammo", "ammunition")),
    ("barrier", ("barrier", "barricade", "jersey", "roadblock", "sandbag")),
    ("bench", ("bench", "park seat")),
    ("turret", ("turret", "sentry")),
    ("barrel", ("barrel", "drum", "oil drum")),
]
_PROP_ARCH_ALIAS = {"medkit_3d": "medkit", "barricade": "barrier", "lamp": "streetlight", "table": "bench"}


def _pick_kind(table, default):
    for kind, words in table:
        if any(w in _P_LOW for w in words):
            return kind
    return default


if CUSTOM_BPY:
    exec(CUSTOM_BPY, globals())
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        main_obj, vspec = build_ps2_prop("crate")
    else:
        # The body is the biggest piece by volume. (Vertex count picks a small cylinder over an 8-vertex box body.)
        def _bbox_volume(o):
            d = o.dimensions
            return float(d[0]) * float(d[1]) * float(d[2])
        # Articulated parts (Wheel_*, rotors) are separate child nodes the game animates. Merging every mesh
        # into one welded the AI-built car's wheels into the body (DEADLINE's city_car lost its Wheel_ nodes).
        _ART = ("Wheel_", "MainRotor", "TailRotor", "Turret", "Door_", "Hatch")
        articulated = [m for m in meshes if m.name.startswith(_ART) and not m.name.endswith("_Rim")]
        art_world = {m.name: m.matrix_world.copy() for m in articulated}
        bodies = [m for m in meshes if m not in articulated]
        primary = _MAIN_BODY_OBJ if (_MAIN_BODY_OBJ and _MAIN_BODY_OBJ in bodies) else max(bodies or meshes, key=_bbox_volume)
        extras_list = [m for m in bodies if m != primary]
        if extras_list:
            snap_floating_objects_to_body(primary, extras_list)
            bpy.ops.object.select_all(action="DESELECT")
            primary.select_set(True)
            for m_obj in extras_list:
                m_obj.select_set(True)
            bpy.context.view_layer.objects.active = primary
            bpy.ops.object.join()
        for nm, mw in art_world.items():
            o = bpy.data.objects.get(nm)
            if o is None or o == primary:
                continue
            if o.parent is not primary:
                o.parent = primary
                o.matrix_parent_inverse = primary.matrix_world.inverted()
                o.matrix_world = mw
        main_obj = primary
        vspec = globals().get("vspec", None)
elif ARCH in ("zombie", "soldier", "robot"):
    main_obj, vspec = build_ps2_humanoid(is_zombie=(ARCH == "zombie"))
elif ARCH == "quadruped":
    main_obj, vspec = build_ps2_quadruped("hound")
elif ARCH in ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "flamethrower", "scar", "vector"):
    import re as _re_w
    _heavy = ARCH == "pistol" and _re_w.search(r"desert eagle|deagle|\.50|50 ae|hand ?cannon|heavy pistol|big.bore", PROMPT.lower())
    main_obj, vspec = build_ps2_weapon("heavy_pistol" if _heavy else ARCH)
elif ARCH in ("sword", "axe", "knife"):
    main_obj, vspec = build_ps2_melee(ARCH)
elif ARCH in ("car", "truck", "vehicle", "tank", "helicopter", "swat_van"):
    main_obj, vspec = build_ps2_vehicle(_pick_kind(_VEHICLE_KINDS, "truck" if ARCH == "truck" else ("helicopter" if ARCH == "helicopter" else ("swat_van" if ARCH == "swat_van" else "car"))))
elif ARCH == "building":
    main_obj, vspec = build_ps2_building(_pick_kind(_BUILDING_KINDS, "bunker"))
elif ARCH == "tree":
    main_obj, vspec = build_ps2_foliage(_pick_kind(_FOLIAGE_KINDS, "tree"))
else:
    main_obj, vspec = build_ps2_prop(_pick_kind(_PROP_KINDS, _PROP_ARCH_ALIAS.get(ARCH, ARCH)))

# Guns are modelled with the muzzle at Blender -Y, which the glTF exporter turns into +Z.
# The studio's weapon convention (MeshBuilder, rigid weapon skinning, FPS clips) is muzzle at glTF -Z,
# so turn guns 180 degrees about Blender Z and bake the turn into the mesh.
if ARCH in ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "flamethrower", "scar", "vector"):
    import math as _m
    main_obj.rotation_euler[2] += _m.pi
    bpy.ops.object.select_all(action="DESELECT")
    main_obj.select_set(True)
    bpy.context.view_layer.objects.active = main_obj
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)

# Ground pivot for static props/buildings/vehicles-without-wheel-children.
# object.join() keeps the ACTIVE part's origin, so a gas station could export with its pivot on the
# canopy roof (node translation y=4.1) and a watchtower on one leg. Games place, rotate and snap by
# the pivot, so put it at the bottom-centre of the footprint and name the node after the asset.
_WEAPON_ARCHES = ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "flamethrower", "scar", "vector", "knife")
if ARCH not in _WEAPON_ARCHES and not main_obj.children and vspec is None:
    from mathutils import Matrix as _Mx
    bpy.ops.object.select_all(action="DESELECT")
    main_obj.select_set(True)
    bpy.context.view_layer.objects.active = main_obj
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    _vs = [v.co for v in main_obj.data.vertices]
    if _vs:
        _minx = min(v.x for v in _vs); _maxx = max(v.x for v in _vs)
        _miny = min(v.y for v in _vs); _maxy = max(v.y for v in _vs)
        _minz = min(v.z for v in _vs)
        # Blender is Z-up: ground = min Z, footprint = X/Y centre (exports as glTF Y-up, minY 0)
        main_obj.data.transform(_Mx.Translation((-(_minx + _maxx) * 0.5, -(_miny + _maxy) * 0.5, -_minz)))
        main_obj.data.update()
    main_obj.location = (0.0, 0.0, 0.0)
try:
    import os as _os
    main_obj.name = _os.path.splitext(_os.path.basename(OUT_GLB))[0][:60]
except Exception:
    pass

bpy.ops.object.select_all(action="DESELECT")
main_obj.select_set(True)
bpy.context.view_layer.objects.active = main_obj
try:
    bpy.ops.object.shade_auto_smooth()
except Exception:
    bpy.ops.object.shade_smooth()

bake_three_maps(main_obj)
render_studio_preview(main_obj)

if ADD_RIG_ANIM and vspec is not None:
    rig_and_animate_blender(main_obj, vspec)

bpy.ops.export_scene.gltf(
    filepath=OUT_GLB,
    export_format="GLB",
    export_apply=False,
    export_animations=True,
    export_skins=True,
)
print("PS2_BLENDER_OK", len(main_obj.data.vertices), len(main_obj.data.polygons))
'''


def ps2_bake_settings(tex_size: int = 1024, low_vram: bool = False,
                      vram_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Bake parameters for the PS2 Blender pipeline.

    Low-VRAM Mode (8 GB GPUs) forces CPU baking with a smaller texture budget (<= 512px), fewer
    Cycles/AO samples and a tighter bake margin so bakes stay inside 8 GB of VRAM/RAM. Without it,
    the GPU bake is used only when VRAM was detected and is under 85% used (`usage_pct`).
    """
    info = vram_info if isinstance(vram_info, dict) else {}
    pct = float(info.get("usage_pct", info.get("used_pct", 100.0)) or 0.0)
    vram_ready = bool(info.get("detected") and not info.get("co_op_cpu_bake", True) and pct < 85.0)
    size = max(512, min(1024, int(tex_size or 1024)))
    if low_vram:
        return {
            "tex_size": min(size, 512),
            "use_gpu_bake": False,
            "bake_samples": 8,
            "ao_samples": 6,
            "bake_margin": 4,
            "low_vram_mode": True,
        }
    return {
        "tex_size": size,
        "use_gpu_bake": vram_ready,
        "bake_samples": 16,
        "ao_samples": 12,
        "bake_margin": 6,
        "low_vram_mode": False,
    }


def generate_ps2_blender_asset(
    spec: AssetSpec,
    out_dir: Path,
    tex_size: int = 1024,
    ps2_retro: bool = True,
    add_rig_anim: bool = True,
    custom_bpy: str = "",
    timeout_sec: int = 180,
) -> Dict[str, Any]:
    """Run the Pro Hand-Crafted PS2/PS3 Blender 5.2 pipeline with Anatomical Sockets + Floating-Part Snapper."""
    blender_exe = find_blender_exe()
    if not blender_exe:
        raise RuntimeError("Blender 5.2 executable not found.")

    if custom_bpy:
        # Same safety rules as every other code path: no os/subprocess/network/file access, bpy allowed.
        from .sandbox import check_builder_misuse, repair_builder_misuse, validate_python_ast
        validate_python_ast(custom_bpy, allow_bpy=True)
        # drop statements that rebuild the gun's own parts (keep the rest of the AI's work), then check what is left
        custom_bpy, code_repairs = repair_builder_misuse(custom_bpy)
        check_builder_misuse(custom_bpy)
    else:
        code_repairs = []
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = spec.filename_slug
    glb_path = (out_dir / f"{slug}.glb").resolve()
    prev_path = (out_dir / f"{slug}_preview.png").resolve()
    albedo_path = (out_dir / f"{slug}_ps2_albedo.png").resolve()
    normal_path = (out_dir / f"{slug}_ps2_normal.png").resolve()
    rough_path = (out_dir / f"{slug}_ps2_rough.png").resolve()

    vram_info = detect_gpu_vram()
    bake = ps2_bake_settings(tex_size, low_vram=is_low_vram_mode(), vram_info=vram_info)

    cfg = {
        "out_glb": str(glb_path),
        "out_preview": str(prev_path),
        "out_albedo": str(albedo_path),
        "out_normal": str(normal_path),
        "out_rough": str(rough_path),
        "archetype": spec.archetype,
        "prompt": spec.prompt,
        "modifiers": spec.modifiers,
        "primary_color": list(spec.primary_color),
        "secondary_color": list(spec.secondary_color),
        "accent_color": list(spec.accent_color),
        "tex_size": bake["tex_size"],
        "bake_samples": bake["bake_samples"],
        "ao_samples": bake["ao_samples"],
        "bake_margin": bake["bake_margin"],
        "ps2_retro": ps2_retro,
        "add_rig_anim": add_rig_anim,
        "use_gpu_bake": bake["use_gpu_bake"],
        "low_vram_mode": bake["low_vram_mode"],
        "custom_bpy": custom_bpy,
    }

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as cf:
        json.dump(cfg, cf)
        cfg_path = Path(cf.name)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as sf:
        sf.write(BLENDER_PS2_SCRIPT)
        script_path = Path(sf.name)

    # A retry must never "succeed" on the previous attempt's leftover files.
    for stale in (glb_path, prev_path, albedo_path, normal_path, rough_path):
        try:
            Path(stale).unlink(missing_ok=True)
        except Exception:
            pass
    try:
        # Blender runs one at a time through the GPU queue (Low-VRAM safe).
        with gpu_slot("Blender PS2 bake"):
            proc = subprocess.run(
                [blender_exe, "--background", "--factory-startup", "--python", str(script_path), "--", str(cfg_path)],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
        if not glb_path.exists() or "PS2_BLENDER_OK" not in (proc.stdout or ""):
            # Put Blender's real Python error on the first line: it is what the AI retry and the
            # failure log see ("PS2 Blender pipeline failed." alone taught the model nothing).
            _log = (proc.stderr or "") + "\n" + (proc.stdout or "")
            _err = next((ln.strip() for ln in reversed(_log.splitlines())
                         if re.match(r"^\s*[A-Za-z_]*(Error|Exception)\b.*:", ln)), "")
            raise RuntimeError(f"Blender build failed: {_err or 'no Python error printed'}\nPS2 Blender pipeline failed.\nSTDOUT:\n{proc.stdout[-800:]}\nSTDERR:\n{proc.stderr[-800:]}")
    finally:
        cfg_path.unlink(missing_ok=True)
        script_path.unlink(missing_ok=True)

    for img_p in (prev_path, albedo_path):
        if img_p.exists():
            with Image.open(img_p) as im:
                sharp = im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.4, percent=145, threshold=2))
                sharp = ImageEnhance.Contrast(sharp).enhance(1.08)
                sharp.save(img_p)

    # Albedo QA: bakes of dark paint/gunmetal came out 80% pure black (play-test 2026-12-07: four DEADLINE guns were
    # unreadable at night). Real dark materials sit at ~40 sRGB, so lift any near-black material to that floor.
    albedo_fix = ""
    try:
        from .glb_material import PBR_FLOOR, adjust_glb, inspect_glb
        if any(m.get("albedo_dark_fraction", 0) > 0.4 for m in inspect_glb(glb_path)["materials"]):
            if adjust_glb(glb_path, albedo_floor=PBR_FLOOR, backup=False).get("ok"):
                albedo_fix = f"near-black albedo lifted to {PBR_FLOOR}"
    except Exception as exc:  # QA must never fail a finished build
        albedo_fix = f"albedo check skipped: {exc}"

    verts, polys = 0, 0
    for line in proc.stdout.splitlines():
        if line.startswith("PS2_BLENDER_OK"):
            parts = line.split()
            if len(parts) >= 3:
                verts, polys = int(parts[1]), int(parts[2])

    files = {"glb": glb_path.name, "preview": prev_path.name}
    if albedo_path.exists():
        files["ps2_albedo"] = albedo_path.name
    if normal_path.exists():
        files["ps2_normal"] = normal_path.name
    if rough_path.exists():
        files["ps2_rough"] = rough_path.name
    if add_rig_anim and spec.archetype in ("zombie", "soldier", "robot"):
        files["animated_glb"] = glb_path.name

    return {
        "files": files,
        "preview_name": prev_path.name,
        "stats": {"vertices": verts, "triangles": polys, "quality": "Hand-Crafted PS2/PS3 (Zero-Float 3-Map Baked)",
                  **({"ai_code_repairs": code_repairs} if code_repairs else {}),
                  **({"albedo_qa": albedo_fix} if albedo_fix else {})},
    }
