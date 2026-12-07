"""Phase C Verification Suite:
  - Manual Claymation / Stop-Motion Frame-by-Frame Mode + AI In-Between & Next-Pose Assistance
  - #9 Timeline Curves, Easing & Animation State Machine JSON
  - #3 Recipe DSL v1->v2 Migration, Schema Validation & CLI validate/migrate
  - #13 Engine-Native Exports (Godot .tscn, Unity .meta/setup, Three.js .mjs loader, Unreal import guide)
  - #17 Structured Copilot Tool Validation & Dry-Run Execution
  - #11 47-Tile Blob Autotile Atlas + Tiled .tmx XML + JSON Level Export
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import server
from generators.ai_copilot import execute_studio_actions, validate_studio_actions
from generators.pipeline import (
    apply_claymation_ai_assist,
    create_manual_claymation_clip,
    export_asset_to_folder,
    generate_from_prompt,
    generate_physics_for_asset,
    import_codeforge_recipe,
    update_animation_keyframe,
)
from generators.projects import export_codeforge_recipe
from generators.recipe_dsl import migrate_recipe, validate_recipe
from generators.tileset_studio import generate_blob47_tileset_and_tmx


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_phase_c_"))
    try:
        # 1. Manual Claymation Mode + Hand-Stamped Frames + AI Assist (Suggest Pose & In-Betweens) + State Machine
        sg = generate_from_prompt("tactical shotgun", mode="model_3d", seed=33, output_root=tmp)
        sg = create_manual_claymation_clip(sg["id"], name="my_clay_reload", duration=1.0, fps=12, output_root=tmp)
        sg = update_animation_keyframe(sg["id"], "my_clay_reload", "pump", t=0.5, rot=[0, 0, 0], pos=[0, 0, 0.14], output_root=tmp)
        sg = apply_claymation_ai_assist(sg["id"], "my_clay_reload", mode="suggest_next", instruction="shoot recoil kick", t=0.2, use_ai=False, output_root=tmp)
        sg = apply_claymation_ai_assist(sg["id"], "my_clay_reload", mode="inbetween", easing="stepped_claymation", use_ai=False, output_root=tmp)
        assert "state_machine" in sg["files"]
        sm_data = json.loads((tmp / sg["id"] / sg["files"]["state_machine"]).read_text(encoding="utf-8"))
        assert sm_data["format"] == "codeforge-statemachine-v1"
        assert len(sg["animations"][-1]["animation"]["tracks"]["pump"]) >= 5
        print("[PASS] Manual Claymation Mode + AI Pose Assist + Stepped In-Betweens + State Machine JSON verified")

        # 2. #3 Recipe DSL Schema Validation, v1->v2 Migration & CLI validate/migrate
        ok_bad, errs_bad = validate_recipe({"format": "bad", "spec": {"prompt": "", "resolution": 99999}})
        assert not ok_bad and len(errs_bad) >= 3
        rec_v2 = export_codeforge_recipe(tmp / sg["id"], sg)
        assert rec_v2["format"] == "codeforge-recipe-v2" and rec_v2["version"] == 2
        ok_good, errs_good = validate_recipe(rec_v2)
        assert ok_good and not errs_good
        v1_legacy = {"format": "codeforge-recipe-v1", "spec": {"prompt": "rusty barrel", "category": "model_3d", "seed": 5}}
        migrated = migrate_recipe(v1_legacy)
        assert migrated["version"] == 2 and migrated["format"] == "codeforge-recipe-v2"
        rec_file = tmp / "legacy.codeforge"
        rec_file.write_text(json.dumps(v1_legacy), encoding="utf-8")
        p_val = subprocess.run([sys.executable, str(ROOT / "cli.py"), "validate", str(rec_file)], capture_output=True, text=True)
        assert p_val.returncode == 0
        p_mig = subprocess.run([sys.executable, str(ROOT / "cli.py"), "migrate", str(rec_file)], capture_output=True, text=True)
        assert p_mig.returncode == 0 and json.loads(rec_file.read_text(encoding="utf-8"))["version"] == 2
        imp = import_codeforge_recipe(migrated, output_root=tmp)
        assert "glb" in imp["files"]
        print("[PASS] #3 Recipe DSL v2 Validation, Legacy v1 Migration & CLI validate/migrate verified")

        # 3. #13 Engine-Native Exports (Godot .tscn, Unity .meta/setup, Three.js .mjs loader, Unreal guide)
        sg = generate_physics_for_asset(sg["id"], output_root=tmp)
        g_exp = export_asset_to_folder(sg["id"], tmp / "exp_godot", engine_preset="godot", output_root=tmp)
        assert any(p.endswith(".tscn") for p in g_exp["copied_files"])
        u_exp = export_asset_to_folder(sg["id"], tmp / "exp_unity", engine_preset="unity", output_root=tmp)
        assert any(p.endswith(".meta") for p in u_exp["copied_files"]) and any("unity_setup.json" in p for p in u_exp["copied_files"])
        t_exp = export_asset_to_folder(sg["id"], tmp / "exp_threejs", engine_preset="threejs", output_root=tmp)
        assert any(p.endswith("_loader.mjs") for p in t_exp["copied_files"])
        ue_exp = export_asset_to_folder(sg["id"], tmp / "exp_unreal", engine_preset="unreal", output_root=tmp)
        assert any(p.endswith("_unreal_import.txt") for p in ue_exp["copied_files"])
        print("[PASS] #13 Engine-Native Exports (Godot .tscn, Unity .meta, Three.js .mjs, Unreal guide) verified")

        # 4. #17 Structured Copilot Tool Validation & Dry-Run
        valid, rejected = validate_studio_actions([
            {"action": "generate_asset", "args": {"prompt": "crate"}},
            {"action": "delete_everything_evil", "args": {}},
            {"action": "export_asset", "args": {}},  # missing dest_folder!
        ])
        assert len(valid) == 1 and len(rejected) == 2
        dry = execute_studio_actions([{"action": "generate_asset", "args": {"prompt": "crate"}}], dry_run=True)
        assert dry["results"][0]["dry_run"] is True and len(dry["updated_assets"]) == 0
        print("[PASS] #17 Structured Copilot Tool Validation & Dry-Run verified")

        # 5. #11 47-Tile Blob Autotile Atlas + Tiled .tmx XML + JSON Level Export
        b47 = generate_blob47_tileset_and_tmx("stone dungeon", tmp / "b47", tile_size=32, seed=9)
        assert b47["tile_count"] == 47
        tmx_p = tmp / "b47" / b47["files"]["tmx_level"]
        assert tmx_p.exists()
        root_xml = ET.parse(tmx_p).getroot()
        assert root_xml.tag == "map" and len(root_xml.findall("layer")) == 2
        print("[PASS] #11 47-Tile Blob Autotile Atlas + Valid Tiled .tmx XML & JSON Level verified")

        # 6. Check UI Claymation hooks present
        client = TestClient(server.app)
        js = client.get("/static/js/app.js").text
        v3d = client.get("/static/js/viewport3d.js").text
        assert "startNewClaymation" in js and "runClaymationAssist" in js
        assert "previewBonePose" in v3d and "toggleOnionSkin3D" in v3d
        print("[PASS] Claymation UI & Live 3D Pose/Onion-Skin hooks verified")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n=== PHASE C VERIFICATION PASSED 100%! ===")


if __name__ == "__main__":
    main()
