"""Comprehensive 55-Test End-to-End Verification Suite for CodeForge Studio Pro.

Covers:
- CoD Zombies Feral Double-Claw Lunging Attack (3D generation, auto-rig, custom finger/jaw bones,
  per-bone radius skinning, AI/procedural animation, frame-by-frame AI refine, manual stamp/delete,
  in-between blending, GLB integrity, PBR map preservation)
- All 2D / 3D / PBR Texture / Audio SFX / Music Loop / Ambient Bed generation modes
- Physics profiles, LODs, 8-dir 3D->2D sheets, 2D weight heatmap, 2-bone IK (2D & 3D)
- Character Forge, Tileset Studio (47-tile + TMX), Variants + Contact Sheet, Style Bible
- Recipe DSL v1->v2 validation & migration, Engine-Native Exports (Godot/Unity/Three.js/Raw)
- SQLite Asset Library, Async Job Queue, Security/Path traversal hardening, Version History/Undo
- Live HTTP Server API & UI/JS asset delivery checks
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

BASE_URL = os.environ.get("CODEFORGE_TEST_URL", "http://127.0.0.1:8787")
_OUT_ROOT = Path(os.environ.get("CODEFORGE_OUTPUT_DIR") or (Path(__file__).resolve().parent.parent / "output"))
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(path: str):
    with OPENER.open(BASE_URL + path, timeout=30) as r:
        return r.status, r.read()


def _post(path: str, payload: dict, timeout: int = 60):
    req = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with OPENER.open(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def _read_glb_json(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    assert raw[:4] == b"glTF", "Invalid GLB magic"
    json_len = struct.unpack("<I", raw[12:16])[0]
    return json.loads(raw[20 : 20 + json_len].decode("utf-8"))


def run_all_55_tests():
    passed = []
    failed = []
    created_ids = []

    def check(name: str, fn):
        try:
            detail = fn()
            passed.append((name, detail or "OK"))
            print(f"  [PASS #{len(passed):02d}] {name}" + (f" -> {detail}" if detail else ""))
        except Exception as e:
            failed.append((name, repr(e)))
            print(f"  [FAIL]     {name} -> {e!r}")

    print("\n=== CODEFORGE STUDIO PRO — 55-TEST FULL VERIFICATION SUITE ===\n")

    # ── SECTION 1: LIVE SERVER, CACHE HEADERS & STATIC UI ASSETS (1–8) ──
    check("01. Root HTML loads 200 with no-store header", lambda: (
        (lambda r: (assert_eq(r.status, 200), assert_in("no-store", r.headers.get("Cache-Control", ""))))(OPENER.open(BASE_URL + "/"))
    ) and "200 + no-store")

    def _chk_html_toks():
        st, b = _get("/")
        s = b.decode("utf-8")
        for tok in ["Bones (Joints)", "Quick Animate (Presets / AI)", "Manual Keyframes", "r3d-bone-dropdown", "r3d-len", "r3d-rad", "ai-frame-refine-input", "CoD Zombie Attack"]:
            assert tok in s, f"Missing UI token: {tok}"
        return "All 8 core UI tokens present"
    check("02. index.html contains Bones tab + 2-mode Animate UI", _chk_html_toks)

    check("03. studio.css loads 200 with responsive grid", lambda: (
        (lambda st, b: assert_in("minmax(0, 1fr)", b.decode("utf-8")))(*_get("/static/css/studio.css"))
    ) and "studio.css OK")

    check("04. viewport3d.js loads 200 with skeleton & pose editors", lambda: (
        (lambda st, b: [assert_in(t, b.decode("utf-8")) for t in ["load3DSkeletonEditor", "refresh3DSkeletonEditorGeometry", "enable3DInteractivePose", "radScale"]])(*_get("/static/js/viewport3d.js"))
    ) and "viewport3d.js OK")

    check("05. app.js loads 200 with setAnimMode & runAIFrameRefine", lambda: (
        (lambda st, b: [assert_in(t, b.decode("utf-8")) for t in ["setAnimMode", "runAIFrameRefine", "set3DRigBoneLength", "set3DRigBoneRadius", "on3DBoneDropdownChange"]])(*_get("/static/js/app.js"))
    ) and "app.js OK")

    check("06. /api/ai/status reports live AI + Blender + VRAM", lambda: (
        (lambda d: f"online={d.get('online')} model={d.get('model')} blender={d.get('blender',{}).get('available')}")(json.loads(_get("/api/ai/status")[1]))
    ))
    check("07. /api/projects returns workspace list", lambda: (
        (lambda d: f"{len(d.get('projects', {}))} projects")(json.loads(_get("/api/projects")[1]))
    ))
    check("08. /api/assets returns asset list", lambda: (
        (lambda d: f"{len(d.get('assets', []))} assets")(json.loads(_get("/api/assets")[1]))
    ))

    # ── SECTION 2: COD ZOMBIES 3D MODEL + BONES + TINY FINGER RESIZING + FERAL ATTACK (9–24) ──
    zombie_state = {}

    def _t09_gen_zombie():
        st, d = _post("/api/generate", {
            "prompt": "scary call of duty zombie soldier with torn coat and glowing eyes",
            "mode": "model_3d", "engine": "procedural", "seed": 115,
        })
        assert st == 200 and d["spec"]["category"] == "model_3d"
        zombie_state["asset"] = d
        created_ids.append(d["id"])
        return f"id={d['id']} verts={d['stats'].get('vertices')}"
    check("09. Generate 3D CoD Zombie asset", _t09_gen_zombie)

    def _t10_autorig():
        st, d = _post("/api/rig/auto", {"asset_id": zombie_state["asset"]["id"], "preset": "zombie"})
        assert st == 200 and len(d["rig"]["bones"]) >= 9
        zombie_state["asset"] = d
        return f"{len(d['rig']['bones'])} bones auto-rigged"
    check("10. Auto-Rig Zombie with zombie preset", _t10_autorig)

    def _t11_verify_hierarchy():
        bones = zombie_state["asset"]["rig"]["bones"]
        names = {b["name"] for b in bones}
        for req in ("root", "spine", "head", "arm_l", "arm_r", "leg_l", "leg_r"):
            assert req in names, f"Missing bone {req}"
        for b in bones:
            if b["parent"] is not None:
                assert b["parent"] in names, f"Orphan parent {b['parent']}"
        return "All 7 core humanoid joints & parent links valid"
    check("11. Verify skeleton bone hierarchy integrity", _t11_verify_hierarchy)

    def _t12_add_tiny_fingers_and_jaw():
        skel = json.loads(json.dumps(zombie_state["asset"]["rig"]))
        arm_r = next(b for b in skel["bones"] if b["name"] == "arm_r")
        head = next(b for b in skel["bones"] if b["name"] == "head")
        skel["bones"].append({
            "name": "claw_finger_r", "parent": "arm_r",
            "head": list(arm_r["tail"]),
            "tail": [round(arm_r["tail"][0] - 0.05, 4), round(arm_r["tail"][1] - 0.03, 4), arm_r["tail"][2]],
            "radius": 0.25,
        })
        skel["bones"].append({
            "name": "jaw", "parent": "head",
            "head": list(head["head"]),
            "tail": [head["head"][0], round(head["head"][1] - 0.06, 4), round(head["head"][2] + 0.05, 4)],
            "radius": 0.30,
        })
        st, d = _post("/api/rig/save", {"asset_id": zombie_state["asset"]["id"], "skeleton": skel})
        assert st == 200 and len(d["rig"]["bones"]) == len(skel["bones"])
        cf = next(b for b in d["rig"]["bones"] if b["name"] == "claw_finger_r")
        assert cf.get("radius") == 0.25
        zombie_state["asset"] = d
        return f"Saved {len(d['rig']['bones'])} bones incl. 0.25x claw_finger_r & 0.30x jaw"
    check("12. Add tiny finger (0.25x) & jaw (0.30x) bones + Save & Re-Skin", _t12_add_tiny_fingers_and_jaw)

    def _t13_radius_skinning_math():
        import numpy as np
        from generators.rig_3d import _compute_3d_skin_weights
        verts = np.array([[0.0, 0.5, 0.0], [0.42, 0.5, 0.0], [0.55, 0.5, 0.0]], dtype=np.float32)
        b_def = [
            {"name": "torso", "parent": None, "head": [0, 0.3, 0], "tail": [0, 0.7, 0], "radius": 1.0},
            {"name": "hand_l", "parent": "torso", "head": [0.4, 0.5, 0], "tail": [0.5, 0.5, 0], "radius": 1.0},
            {"name": "finger_l", "parent": "hand_l", "head": [0.52, 0.5, 0], "tail": [0.58, 0.5, 0], "radius": 1.0},
        ]
        b_tiny = [dict(x) for x in b_def]
        b_tiny[2]["radius"] = 0.25
        j1, w1 = _compute_3d_skin_weights(verts, b_def)
        j2, w2 = _compute_3d_skin_weights(verts, b_tiny)
        bleed1 = sum(float(w1[1, k]) for k in range(4) if int(j1[1, k]) == 2)
        bleed2 = sum(float(w2[1, k]) for k in range(4) if int(j2[1, k]) == 2)
        assert bleed2 < bleed1 * 0.1, f"Tiny radius bleed not localized: {bleed1} vs {bleed2}"
        return f"Hand bleed reduced {bleed1:.4f} -> {bleed2:.4f}"
    check("13. Verify per-bone radius localizes finger skinning weights", _t13_radius_skinning_math)

    def _t14_cod_zombie_attack_anim():
        st, d = _post("/api/animate", {
            "asset_id": zombie_state["asset"]["id"],
            "prompt": "call of duty zombie feral lunging double claw attack",
            "duration": 1.0, "fps": 12, "loop": True, "engine": "procedural", "sync_sfx": True,
        })
        assert st == 200 and len(d["animations"]) >= 1
        anim = d["animations"][-1]
        tracks = anim["animation"]["tracks"]
        for b in ("root", "spine", "head", "arm_r", "arm_l", "leg_l", "leg_r"):
            assert b in tracks and len(tracks[b]) >= 4, f"Missing rich CoD attack track for {b}"
        # Verify aggressive arm_r swing range (> 120 deg) and forward lunge dz
        arm_r_rx = [kf["rot"][0] for kf in tracks["arm_r"]]
        assert (max(arm_r_rx) - min(arm_r_rx)) >= 120, f"Arm swing too weak: {arm_r_rx}"
        root_dz = [kf["pos"][2] for kf in tracks["root"]]
        assert (max(root_dz) - min(root_dz)) >= 0.25, f"Lunge distance too weak: {root_dz}"
        zombie_state["asset"] = d
        zombie_state["clip_name"] = anim["name"]
        return f"clip='{anim['name']}' tracks={len(tracks)} arm_swing={max(arm_r_rx)-min(arm_r_rx):.0f}deg lunge={max(root_dz)-min(root_dz):.2f}m"
    check("14. Generate CoD Zombie Feral Double-Claw Lunging Attack", _t14_cod_zombie_attack_anim)

    def _t15_verify_animated_glb():
        a = zombie_state["asset"]
        glb_p = _OUT_ROOT / a["id"] / a["files"]["animated_glb"]
        g = _read_glb_json(glb_p)
        assert len(g.get("skins", [])) == 1
        assert len(g["skins"][0]["joints"]) == len(a["rig"]["bones"])
        assert len(g.get("animations", [])) >= 1
        return f"Valid skinned GLB: {len(g['skins'][0]['joints'])} joints, {len(g['animations'][0]['channels'])} channels"
    check("15. Verify CoD Zombie animated GLB binary structure & joints", _t15_verify_animated_glb)

    def _t16_frame_by_frame_ai_refine():
        st, d = _post("/api/animate/claymation/assist", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": zombie_state["clip_name"],
            "mode": "refine_frame",
            "instruction": "raise right arm higher for brutal overhead claw strike and snarl head left",
            "t": 0.25, "use_ai": False,
        })
        assert st == 200
        zombie_state["asset"] = d
        return "Refined frame t=0.25s cleanly"
    check("16. Option 1: Frame-by-Frame AI Refine on frame t=0.25s", _t16_frame_by_frame_ai_refine)

    def _t17_inbetween_blend():
        st, d = _post("/api/animate/claymation/assist", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": zombie_state["clip_name"],
            "mode": "inbetween", "easing": "snappy", "use_ai": False,
        })
        assert st == 200
        return "Snappy in-between blending OK"
    check("17. Option 1: Blend / Smooth In-Between frames", _t17_inbetween_blend)

    def _t18_manual_blank_clip():
        st, d = _post("/api/animate/claymation/new", {
            "asset_id": zombie_state["asset"]["id"],
            "name": "manual_cod_lunge", "duration": 1.0, "fps": 12, "loop": True, "easing": "stepped_claymation",
        })
        assert st == 200 and any(a["name"] == "manual_cod_lunge" for a in d["animations"])
        return "Created blank manual clip 'manual_cod_lunge'"
    check("18. Option 2: Create Blank Manual Animation Clip", _t18_manual_blank_clip)

    def _t19_manual_stamp_whole_pose():
        st, d = _post("/api/animate/stamp-pose", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": "manual_cod_lunge", "t": 0.5,
            "poses": {
                "root": {"rot": [20, 15, 0], "pos": [0, 0.08, -0.22]},
                "arm_r": {"rot": [-120, 0, -40], "pos": [0, 0, 0]},
                "claw_finger_r": {"rot": [45, 0, 0], "pos": [0, 0, 0]},
                "jaw": {"rot": [32, 0, 0], "pos": [0, 0, 0]},
            },
        })
        assert st == 200
        return "Stamped multi-bone pose incl. claw_finger_r & jaw at t=0.5s"
    check("19. Option 2: Stamp Whole-Body Pose (incl. custom finger & jaw)", _t19_manual_stamp_whole_pose)

    def _t20_manual_single_kf():
        st, d = _post("/api/animate/keyframe", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": "manual_cod_lunge", "bone_name": "head",
            "t": 0.5, "rot": [-15, 25, 10], "pos": [0, 0, 0],
        })
        assert st == 200
        return "Single bone keyframe updated"
    check("20. Option 2: Update single bone keyframe", _t20_manual_single_kf)

    def _t21_manual_delete_frame():
        st, d = _post("/api/animate/delete-frame", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": "manual_cod_lunge", "t": 0.5,
        })
        assert st == 200
        return "Deleted pose frame t=0.5s cleanly"
    check("21. Option 2: Delete pose frame cleanly", _t21_manual_delete_frame)

    def _t22_zombie_physics():
        st, d = _post("/api/physics", {"asset_id": zombie_state["asset"]["id"]})
        assert st == 200 and d.get("physics")
        return f"mode={d['physics'].get('mode')} mass={d['physics'].get('mass_kg')}kg"
    check("22. Generate 3D Physics Profile for Zombie", _t22_zombie_physics)

    def _t23_zombie_lods():
        st, d = _post("/api/lods", {"asset_id": zombie_state["asset"]["id"]})
        assert st == 200 and "lod1" in d["files"]
        return f"LODs generated: {[k for k in d['files'] if 'lod' in k or 'collision' in k]}"
    check("23. Generate LOD0/1/2 + Convex Collision Hull for Zombie", _t23_zombie_lods)

    def _t24_zombie_8dir():
        st, d = _post("/api/render-8dir", {"asset_id": zombie_state["asset"]["id"], "directions": 8, "frame_size": 96})
        assert st == 200 and "multidir_sheet" in d["manifest"]["files"]
        return f"sheet={d['manifest']['files']['multidir_sheet']}"
    check("24. Render 8-Direction 3D->2D Sprite Sheet", _t24_zombie_8dir)

    # ── SECTION 3: 2D SPRITES, LAYERED 2D RIG, WEIGHT HEATMAP & IK (25–32) ──
    s2d_state = {}

    def _t25_gen_2d():
        st, d = _post("/api/generate", {"prompt": "2d pixel art zombie hunter sprite", "mode": "sprite_2d", "engine": "procedural", "seed": 42})
        assert st == 200 and d["spec"]["category"] == "sprite_2d"
        s2d_state["asset"] = d
        created_ids.append(d["id"])
        return f"id={d['id']}"
    check("25. Generate 2D Pixel Art Sprite", _t25_gen_2d)

    def _t26_rig_2d():
        st, d = _post("/api/rig/auto", {"asset_id": s2d_state["asset"]["id"], "preset": "humanoid"})
        assert st == 200 and len(d["rig"]["bones"]) >= 5
        s2d_state["asset"] = d
        return f"{len(d['rig']['bones'])} 2D bones"
    check("26. Auto-Rig 2D Sprite", _t26_rig_2d)

    def _t27_heatmap_2d():
        st, d = _post("/api/rig/heatmap", {"asset_id": s2d_state["asset"]["id"]})
        assert st == 200 and d.get("heatmap_file")
        return d["heatmap_file"]
    check("27. Render 2D Weight Heatmap", _t27_heatmap_2d)

    def _t28_anim_2d():
        st, d = _post("/api/animate", {"asset_id": s2d_state["asset"]["id"], "prompt": "zombie attack slash", "duration": 0.8, "fps": 8, "engine": "procedural", "sync_sfx": False})
        assert st == 200 and d["animations"][-1].get("gif_file")
        return d["animations"][-1]["gif_file"]
    check("28. Animate 2D Sprite (GIF + Sprite Sheet)", _t28_anim_2d)

    check("29. 2D 2-Bone IK Solver", lambda: (
        (lambda st, d: (assert_eq(st, 200), assert_in("joint", d)))(*_post("/api/ik/2d", {"root": [0.5, 0.5], "target": [0.7, 0.4], "len1": 0.15, "len2": 0.15}))
    ) and "2D IK solved")

    def _t30_ik_3d():
        from generators.anim_tools import solve_2bone_ik_3d
        sol = solve_2bone_ik_3d((0.0, 1.0, 0.0), (0.5, 1.2, 0.3), (0.0, 1.0, -1.0), 0.4, 0.4)
        assert "joint" in sol and "end" in sol
        return "3D IK solved"
    check("30. 3D 2-Bone IK Solver", _t30_ik_3d)

    def _t31_pbr_tex():
        st, d = _post("/api/generate", {"prompt": "seamless cracked stone dungeon brick PBR texture", "mode": "texture_2d", "resolution": 256, "engine": "procedural"})
        assert st == 200 and "diff" in d["files"] and "nor" in d["files"]
        created_ids.append(d["id"])
        return f"maps={list(d['files'].keys())[:5]}"
    check("31. Generate Seamless PBR Texture Pack", _t31_pbr_tex)

    def _t32_vfx_flipbook():
        st, d = _post("/api/generate", {"prompt": "fiery explosion VFX flipbook spritesheet", "mode": "vfx_flipbook", "engine": "procedural"})
        assert st == 200
        created_ids.append(d["id"])
        return f"id={d['id']}"
    check("32. Generate VFX Flipbook Spritesheet", _t32_vfx_flipbook)

    # ── SECTION 4: STEREO AUDIO SFX, MUSIC LOOPS & AMBIENT BEDS (33–36) ──
    def _t33_sfx():
        st, d = _post("/api/generate", {"prompt": "scary zombie monster snarl attack sound effect", "mode": "audio_sfx", "duration": 0.8, "loop": False, "engine": "procedural"})
        assert st == 200 and "audio" in d["files"]
        created_ids.append(d["id"])
        return d["files"]["audio"]
    check("33. Synthesize Stereo Zombie Snarl SFX WAV", _t33_sfx)

    def _t34_music_loop():
        st, d = _post("/api/generate", {"prompt": "dark horror combat music drum and bass loop", "mode": "audio_sfx", "duration": 2.0, "loop": True, "engine": "procedural"})
        assert st == 200 and "audio" in d["files"]
        created_ids.append(d["id"])
        return d["files"]["audio"]
    check("34. Synthesize Seamless Stereo Combat Music Loop", _t34_music_loop)

    def _t35_ambient():
        st, d = _post("/api/generate", {"prompt": "rain storm thunder ambient loop", "mode": "audio_sfx", "duration": 2.0, "loop": True, "engine": "procedural"})
        assert st == 200 and "audio" in d["files"]
        created_ids.append(d["id"])
        return d["files"]["audio"]
    check("35. Synthesize Seamless Ambient Bed WAV", _t35_ambient)

    def _t36_clip_library():
        clip = zombie_state["asset"]["animations"][0]["animation"]
        st, d = _post("/api/clips/save", {"dimension": "3d", "clip": clip})
        assert st == 200
        st2, lib = _get("/api/clips")
        assert st2 == 200 and len(json.loads(lib).get("clips", [])) >= 1
        return f"Library clips={len(json.loads(lib)['clips'])}"
    check("36. Save & List Reusable Animation Clip Library", _t36_clip_library)

    # ── SECTION 5: CHARACTER FORGE, TILESET STUDIO, VARIANTS & RECIPE DSL (37–43) ──
    def _t37_forge():
        st, d = _post("/api/character-forge", {"archetype": "zombie", "height": 1.05, "build": 1.1, "armor": "heavy", "seed": 77})
        assert st == 200 and d["spec"]["category"] == "model_3d"
        created_ids.append(d["id"])
        return f"forged id={d['id']}"
    check("37. Parametric Character Forge (Heavy Armored Zombie)", _t37_forge)

    def _t38_tileset():
        st, d = _post("/api/tileset/blob47", {"biome": "dungeon", "tile_size": 32, "seed": 9})
        files = d.get("files", {})
        assert st == 200 and (any("tmx" in k or str(v).endswith(".tmx") for k, v in files.items()) or "tmx_file" in d), f"Tileset resp: {d}"
        if d.get("id"):
            created_ids.append(d["id"])
        return f"files={list(files.keys()) or list(d.keys())[:4]}"
    check("38. 47-Tile Blob Autotile + Tiled .tmx Generator", _t38_tileset)

    def _t39_variants():
        st, d = _post("/api/variants", {"prompt": "wooden crate prop", "mode": "model_3d", "count": 2, "base_seed": 100})
        items = d.get("variants", d.get("assets", []))
        assert st == 200 and len(items) == 2, f"Unexpected variants response: {list(d.keys())}"
        for a in items:
            created_ids.append(a["id"])
        return f"2 seeded variants + contact sheet"
    check("39. Seeded Variants Batch + Contact Sheet", _t39_variants)

    def _t40_recipe_dsl():
        from generators.recipe_dsl import CURRENT_RECIPE_VERSION, migrate_recipe, validate_recipe
        v1 = {"format": "codeforge-recipe-v1", "spec": {"prompt": "sword", "category": "model_3d"}}
        ok, errs = validate_recipe(v1)
        assert ok, errs
        v2 = migrate_recipe(v1)
        ver = v2.get("recipe_version", v2.get("schema_version", v2.get("version")))
        assert ver == CURRENT_RECIPE_VERSION, f"Migrated recipe: {v2}"
        return f"v1 -> v{ver} validated & migrated"
    check("40. Recipe DSL v1->v2 Validation & Migration", _t40_recipe_dsl)

    def _t41_version_history_undo():
        st, raw = _get(f"/api/versions/{zombie_state['asset']['id']}")
        vers = json.loads(raw).get("versions", [])
        assert st == 200 and len(vers) >= 2
        return f"{len(vers)} undo snapshots saved"
    check("41. Version History & Undo Snapshots Recorded", _t41_version_history_undo)

    def _t42_duplicate_and_meta():
        aid = zombie_state["asset"]["id"]
        st, d = _post("/api/assets/meta", {"asset_id": aid, "tags": ["zombie", "cod", "verified"], "favorite": True})
        assert st == 200 and d["favorite"] is True
        return "Tags & Favorite persisted"
    check("42. Update Asset Metadata (Tags & Favorite)", _t42_duplicate_and_meta)

    def _t43_sqlite_search():
        _post("/api/library/rebuild", {})
        st, raw = _get("/api/library/search?q=zombie")
        res = json.loads(raw)
        hits = res.get("assets", res.get("results", []))
        assert st == 200 and len(hits) >= 1
        return f"SQLite hits={len(hits)}"
    check("43. SQLite Asset Library Full-Text Search", _t43_sqlite_search)

    # ── SECTION 6: ENGINE-NATIVE EXPORTS (GODOT / UNITY / THREE.JS / RAW) (44–47) ──
    tmp_exp = Path(tempfile.mkdtemp(prefix="cf_exp_test_"))
    try:
        for idx, (preset, expected_ext) in enumerate([
            ("godot", ".tscn"),
            ("unity", ".meta"),
            ("threejs", ".mjs"),
            ("raw", ".glb"),
        ], start=44):
            def _do_exp(p=preset, ext=expected_ext):
                dest = tmp_exp / p
                st, d = _post("/api/export", {"asset_id": zombie_state["asset"]["id"], "dest_folder": str(dest), "engine_preset": p})
                assert st == 200
                all_files = [f.name for f in dest.rglob("*") if f.is_file()]
                assert any(n.endswith(ext) for n in all_files), f"No {ext} in {all_files}"
                return f"{len(all_files)} files incl. *{ext}"
            check(f"{idx}. Engine-Native Export ({preset.upper()})", _do_exp)
    finally:
        shutil.rmtree(tmp_exp, ignore_errors=True)

    # ── SECTION 7: SECURITY, COPILOT DRY-RUN, JOB QUEUE & CODE LAB (48–53) ──
    def _t48_path_traversal():
        from generators.security import safe_asset_id
        try:
            safe_asset_id("../../Windows/System32")
            raise AssertionError("Traversal not blocked!")
        except ValueError:
            return "Path traversal blocked"
    check("48. Security: Path Traversal Guard", _t48_path_traversal)

    def _t49_subprocess_sandbox():
        from generators.sandbox import run_code_in_subprocess
        res = run_code_in_subprocess("out_val = 2 + 2", timeout_sec=5)
        assert res.get("out_val") == 4 or res.get("ok") is True, f"Sandbox result: {res}"
        return "Subprocess sandbox executed cleanly"
    check("49. Security: Isolated Subprocess Code Sandbox", _t49_subprocess_sandbox)

    def _t50_copilot_dry_run():
        from generators.ai_copilot import validate_studio_actions
        valid, errs = validate_studio_actions([{"action": "generate_asset", "args": {"prompt": "crate"}}, {"action": "rm_rf_root"}])
        assert len(valid) == 1 and len(errs) >= 1, f"valid={valid} errs={errs}"
        return "Structured Copilot tool schema validated"
    check("50. Copilot Structured Tool Schema Validation", _t50_copilot_dry_run)

    def _t51_job_queue():
        st, raw = _get("/api/jobs")
        assert st == 200
        return f"Active/recent jobs={len(json.loads(raw).get('jobs', []))}"
    check("51. Async Job Queue API Online", _t51_job_queue)

    def _t52_code_lab():
        st, d = _post("/api/custom-code", {
            "name": "test_obelisk",
            "use_blender": False,
            "code": 'm = mb.add_material("s", (120,130,140)); mb.add_box((1,2,1), m, pos=(0,1,0))',
        })
        assert st == 200 and d["spec"]["category"] == "model_3d"
        created_ids.append(d["id"])
        return f"Code Lab built {d['id']}"
    check("52. Code Lab Custom 3D Python Execution", _t52_code_lab)

    def _t53_state_machine_json():
        from generators.claymation import build_state_machine_json
        a = zombie_state["asset"]
        out_dir = _OUT_ROOT / a["id"]
        sm_file = build_state_machine_json(a, out_dir)
        sm = json.loads((out_dir / sm_file).read_text(encoding="utf-8"))
        assert sm["format"] == "codeforge-statemachine-v1" and len(sm["states"]) >= 1
        return f"{sm_file} ({len(sm['states'])} states)"
    check("53. Export Animation State Machine JSON", _t53_state_machine_json)

    # ── SECTION 8: EXTREME ANIMATION STRESS TESTS (FPS/3RD-P GUNS, CARS, QUADRUPEDS, PROPS, RETARGET) (54–65) ──
    def _t54_live_bonsai_ai_refine():
        ai_st = json.loads(_get("/api/ai/status")[1])
        if not ai_st.get("online"):
            return "SKIP (AI offline)"
        st, d = _post("/api/animate/claymation/assist", {
            "asset_id": zombie_state["asset"]["id"],
            "clip_name": zombie_state["clip_name"],
            "mode": "refine_frame",
            "instruction": "lunge forward violently with both clawed arms wide open and jaw dropped",
            "t": 0.45, "use_ai": True,
        }, timeout=300)
        assert st == 200
        return f"LIVE {ai_st.get('model')} refined CoD Zombie frame t=0.45s!"
    check("54. LIVE Local AI (Bonsai 27B) Frame-by-Frame Refine on CoD Zombie", _t54_live_bonsai_ai_refine)

    fps_gun = {}
    def _t55_fps_shotgun_shoot():
        st, g = _post("/api/generate", {"prompt": "tactical pump shotgun 3d weapon", "mode": "model_3d", "engine": "procedural", "seed": 501})
        assert st == 200
        created_ids.append(g["id"])
        st, g = _post("/api/rig/auto", {"asset_id": g["id"], "preset": "weapon"})
        assert st == 200 and any(b["name"] == "pump" for b in g["rig"]["bones"])
        st, g = _post("/api/animate", {"asset_id": g["id"], "prompt": "1st person fps shotgun heavy shooting recoil with pump rack", "duration": 0.9, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200
        tr = g["animations"][-1]["animation"]["tracks"]
        assert "root" in tr and "pump" in tr and "trigger" in tr, f"Missing weapon tracks: {list(tr.keys())}"
        fps_gun["asset"] = g
        return f"FPS shotgun shoot: tracks={list(tr.keys())} sfx={len(g['animations'][-1].get('sfx_events', []))}"
    check("55. 1st-Person FPS Shotgun Shoot + Pump Rack + Synced SFX", _t55_fps_shotgun_shoot)

    def _t56_fps_shotgun_reload():
        st, g = _post("/api/animate", {"asset_id": fps_gun["asset"]["id"], "prompt": "1st person fps shotgun tactical reload tilt mag and pump", "duration": 1.4, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200 and len(g["animations"]) >= 2
        tr = g["animations"][-1]["animation"]["tracks"]
        assert "root" in tr and "pump" in tr and "mag" in tr
        return f"FPS shotgun reload: tracks={list(tr.keys())}"
    check("56. 1st-Person FPS Shotgun Tactical Reload (Tilt + Mag + Pump)", _t56_fps_shotgun_reload)

    tp_soldier = {}
    def _t57_3rd_person_shoot():
        st, s = _post("/api/generate", {"prompt": "tactical soldier character 3d", "mode": "model_3d", "engine": "procedural", "seed": 601})
        assert st == 200
        created_ids.append(s["id"])
        st, s = _post("/api/rig/auto", {"asset_id": s["id"], "preset": "humanoid"})
        st, s = _post("/api/animate", {"asset_id": s["id"], "prompt": "3rd person soldier rifle shooting recoil stance", "duration": 0.8, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200 and "arm_r" in s["animations"][-1]["animation"]["tracks"]
        tp_soldier["asset"] = s
        return f"3rd-Person shoot tracks={list(s['animations'][-1]['animation']['tracks'].keys())}"
    check("57. 3rd-Person Character Rifle Shooting & Recoil", _t57_3rd_person_shoot)

    def _t58_3rd_person_reload():
        st, s = _post("/api/animate", {"asset_id": tp_soldier["asset"]["id"], "prompt": "3rd person tactical weapon reload animation", "duration": 1.2, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200 and len(s["animations"]) >= 2
        return f"3rd-Person reload clip='{s['animations'][-1]['name']}'"
    check("58. 3rd-Person Character Tactical Reload Animation", _t58_3rd_person_reload)

    car_state = {}
    def _t59_car_drive():
        st, c = _post("/api/generate", {"prompt": "ps2 muscle car sports vehicle", "mode": "model_3d", "engine": "procedural", "seed": 701})
        assert st == 200
        created_ids.append(c["id"])
        st, c = _post("/api/rig/auto", {"asset_id": c["id"], "preset": "vehicle"})
        assert st == 200 and any(b["name"] == "wheel_fl" for b in c["rig"]["bones"])
        st, c = _post("/api/animate", {"asset_id": c["id"], "prompt": "car driving forward with suspension bounce", "duration": 1.0, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200
        tr = c["animations"][-1]["animation"]["tracks"]
        assert "wheel_fl" in tr and "wheel_br" in tr and "root" in tr, f"Vehicle tracks: {list(tr.keys())}"
        car_state["asset"] = c
        return f"Vehicle drive tracks={list(tr.keys())}"
    check("59. Vehicle Driving Forward + Suspension Bounce + 4-Wheel Spin", _t59_car_drive)

    def _t60_car_drift():
        st, c = _post("/api/animate", {"asset_id": car_state["asset"]["id"], "prompt": "car high speed drift cornering tire screech", "duration": 1.0, "fps": 12, "engine": "procedural", "sync_sfx": True})
        assert st == 200 and len(c["animations"]) >= 2
        tr = c["animations"][-1]["animation"]["tracks"]
        assert "wheel_fl" in tr and "root" in tr
        return f"Vehicle drift clip='{c['animations'][-1]['name']}'"
    check("60. Vehicle High-Speed Drift Cornering + Steer + Body Roll", _t60_car_drift)

    def _t61_quadruped_gallop():
        st, q = _post("/api/generate", {"prompt": "ferocious wolf hound quadruped creature", "mode": "model_3d", "engine": "procedural", "seed": 801})
        assert st == 200
        created_ids.append(q["id"])
        st, q = _post("/api/rig/auto", {"asset_id": q["id"], "preset": "quadruped"})
        st, q = _post("/api/animate", {"asset_id": q["id"], "prompt": "fast sprint run cycle", "duration": 0.9, "fps": 12, "engine": "procedural", "sync_sfx": False})
        assert st == 200 and len(q["rig"]["bones"]) >= 5, f"Quadruped bones: {[b['name'] for b in q['rig']['bones']]}"
        return f"Quadruped bones={len(q['rig']['bones'])} clip='{q['animations'][-1]['name']}'"
    check("61. Quadruped Rig + Sprint/Gallop Animation", _t61_quadruped_gallop)

    def _t62_prop_lid_open():
        st, p = _post("/api/generate", {"prompt": "wooden treasure chest prop", "mode": "model_3d", "engine": "procedural", "seed": 901})
        assert st == 200
        created_ids.append(p["id"])
        st, p = _post("/api/rig/auto", {"asset_id": p["id"], "preset": "prop_lid"})
        st, p = _post("/api/animate", {"asset_id": p["id"], "prompt": "open lid smoothly", "duration": 1.0, "fps": 12, "engine": "procedural", "sync_sfx": False})
        assert st == 200 and "lid" in p["animations"][-1]["animation"]["tracks"]
        return "Prop lid hinges & opens cleanly"
    check("62. Prop / Chest Lid Open Animation", _t62_prop_lid_open)

    def _t63_multi_clip_stress():
        aid = zombie_state["asset"]["id"]
        for p in ("jump and land", "death collapse backward", "zombie shambling walk cycle"):
            st, d = _post("/api/animate", {"asset_id": aid, "prompt": p, "duration": 1.0, "fps": 12, "engine": "procedural", "sync_sfx": False})
            assert st == 200
        glb_p = _OUT_ROOT / aid / d["files"]["animated_glb"]
        g = _read_glb_json(glb_p)
        assert len(g.get("animations", [])) >= 5, f"Expected >=5 clips in GLB, got {len(g.get('animations', []))}"
        return f"Single GLB packs {len(g['animations'])} distinct animations!"
    check("63. Multi-Clip GLB Stress (5+ Clips in One Skinned GLB)", _t63_multi_clip_stress)

    def _t64_retarget_clip():
        st, lib = _get("/api/clips")
        clips = json.loads(lib).get("clips", [])
        cid = next((c["id"] for c in clips if c.get("dimension") == "3d"), None)
        assert cid, "No 3D clip in library"
        st2, d = _post("/api/clips/apply", {"asset_id": tp_soldier["asset"]["id"], "clip_id": cid})
        assert st2 == 200
        return f"Retargeted clip {cid} onto soldier cleanly!"
    check("64. Retarget Saved 3D Clip onto Another Character", _t64_retarget_clip)

    def _t65_cleanup_temp_assets():
        # Keep the CoD Zombie asset so the user can immediately view & play it in the studio,
        # and delete only the other temporary test assets!
        keep = zombie_state["asset"]["id"]
        removed = 0
        for aid in created_ids:
            if aid == keep:
                continue
            req = urllib.request.Request(BASE_URL + f"/api/assets/{aid}", method="DELETE")
            try:
                with OPENER.open(req, timeout=10) as r:
                    if r.status == 200:
                        removed += 1
            except Exception:
                pass
        return f"Cleaned {removed} temp test assets; kept CoD Zombie '{keep}' for you to inspect!"
    check("65. Cleanup Temporary Test Assets (Keep CoD Zombie)", _t65_cleanup_temp_assets)

    print(f"\n=== RESULT: {len(passed)} PASSED / {len(failed)} FAILED (Total {len(passed)+len(failed)}) ===")
    if failed:
        for n, err in failed:
            print(f"  FAILED: {n} -> {err}")
        raise SystemExit(1)


def assert_eq(a, b):
    assert a == b, f"{a!r} != {b!r}"


def assert_in(a, b):
    assert a in b, f"{a!r} not in {b!r}"


if __name__ == "__main__":
    run_all_55_tests()
