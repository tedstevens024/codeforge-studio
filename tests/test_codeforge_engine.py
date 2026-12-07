"""End-to-end verification for the Unified CodeForge Engine:
Rust + Bevy 0.15 ECS + Rapier3D Physics + Lua 5.4 Scripting + WGSL (naga) Shaders + Python Bridge.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from generators import engine_bridge


class TestCodeForgeUnifiedEngine(unittest.TestCase):
    def test_01_engine_status_and_binary_built(self):
        st = engine_bridge.engine_status()
        self.assertTrue(st["rustc_available"])
        self.assertTrue(st["cargo_available"])
        self.assertTrue(st["binary_built"], f"Native engine binary not built: {st}")
        self.assertIn("default_scene.json", st["scenes"])
        self.assertIn("game_rules.lua", st["lua_scripts"])
        self.assertIn("energy_shield.wgsl", st["wgsl_shaders"])

    def test_02_wgsl_naga_validator_accepts_valid_and_rejects_broken(self):
        good = engine_bridge.read_wgsl_shader("energy_shield.wgsl")
        v_good = engine_bridge.validate_wgsl_code(good)
        self.assertTrue(v_good.get("ok"), f"Valid WGSL failed: {v_good}")
        self.assertGreaterEqual(v_good.get("entry_points", 0), 1)

        bad = "@fragment fn fs_main() -> @location(0) vec4<f32> { return vec4<f32>(undefined_var); }"
        v_bad = engine_bridge.validate_wgsl_code(bad)
        self.assertFalse(v_bad.get("ok"), f"Broken WGSL should fail: {v_bad}")

    def test_03_lua54_validator_accepts_valid_and_rejects_broken(self):
        good = engine_bridge.read_lua_script("game_rules.lua")
        v_good = engine_bridge.validate_lua_code(good)
        self.assertTrue(v_good.get("ok"), f"Valid Lua failed: {v_good}")

        bad = "function broken( if then end"
        v_bad = engine_bridge.validate_lua_code(bad)
        self.assertFalse(v_bad.get("ok"), f"Broken Lua should fail: {v_bad}")

    def test_04_headless_bevy_ecs_rapier3d_lua_wgsl_full_run(self):
        from generators import workspaces
        prev_ws = workspaces.load_workspaces().get("active_workspace", "default")
        try:
            workspaces.select_workspace("default")
            res = engine_bridge.run_headless_check("default_scene.json")
            self.assertTrue(res.get("ok"), f"Headless Rust engine check failed: {res}")
            self.assertLess(res["rapier_y_end"], res["rapier_y_start"], "Rapier3D gravity must pull dynamic crate down")
            self.assertGreater(res["lua_impulses"], 0, "Lua 5.5 script must emit Rapier impulse on Space")
            self.assertGreater(res["lua_rotations"], 0, "Lua 5.5 script must rotate hero_prop")
            self.assertGreaterEqual(res["wgsl_entry_points"], 1)
        finally:
            workspaces.select_workspace(prev_ws)

    def test_05_map_maker_level_import_to_native_scene(self):
        levels_dir = ROOT / "levels"
        target = levels_dir / "blackwater_mill.json"
        if not target.exists():
            maps = sorted(levels_dir.glob("*.json")) if levels_dir.exists() else []
            if not maps:
                self.skipTest("No Map Maker level in levels/ to import")
            target = maps[0]
        res = engine_bridge.import_map_maker_level(target.stem)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["entity_count"], 2)
        imported = engine_bridge.SCENES_DIR / res["scene_file"]
        self.assertTrue(imported.exists())

    def test_06_updater_reads_latest_locked_versions_and_prefs(self):
        vers = engine_bridge.parse_locked_versions()
        self.assertTrue(vers.get("bevy", "").startswith("0.20"), f"Expected Bevy 0.20.x, got {vers}")
        self.assertTrue(vers.get("bevy_rapier3d", "").startswith("0.37"), f"Expected bevy_rapier3d 0.37.x, got {vers}")
        self.assertTrue(vers.get("mlua", "").startswith("0.12"), f"Expected mlua 0.12.x, got {vers}")
        self.assertTrue(vers.get("naga", "").startswith("31."), f"Expected naga 31.x, got {vers}")
        prefs = engine_bridge.get_updater_prefs()
        self.assertIn("auto_check", prefs)
        self.assertIn("auto_rebuild", prefs)

    def test_07_prefab_save_list_load(self):
        res = engine_bridge.save_prefab("test_turret_prefab", [
            {"name": "turret_base", "kind": "cylinder", "position": [0, 0.5, 0], "scale": [1, 1, 1], "physics": "static"}
        ])
        self.assertTrue(res["ok"])
        names = [p["file"] for p in engine_bridge.list_prefabs()]
        self.assertIn(res["file"], names)
        loaded = engine_bridge.load_prefab(res["file"])
        self.assertEqual(len(loaded["entities"]), 1)
        # Clean up test prefab
        (engine_bridge._active_paths()["prefabs"] / res["file"]).unlink(missing_ok=True)

    def test_08_multi_workspace_isolation_crud(self):
        from generators import workspaces
        prev_ws = workspaces.load_workspaces().get("active_workspace", "default")
        created = workspaces.create_workspace("Unit Test SciFi Game", "Isolated test workspace")
        wid = created["workspace"]["id"]
        try:
            paths = workspaces.get_workspace_paths(wid)
            self.assertTrue(paths["assets"].exists())
            self.assertTrue((paths["scenes"] / "default_scene.json").exists())
            self.assertTrue((paths["scripts"] / "game_rules.lua").exists())
            self.assertNotEqual(paths["assets"], workspaces.get_workspace_paths("default")["assets"])

            ren = workspaces.rename_workspace(wid, "Renamed SciFi Game")
            self.assertEqual(ren["workspace"]["name"], "Renamed SciFi Game")
        finally:
            workspaces.remove_workspace(wid, delete_files=True)
            workspaces.select_workspace(prev_ws)

    def test_09_standalone_game_export(self):
        import shutil
        res = engine_bridge.export_standalone_game("default_scene.json", "unit_test_export")
        self.assertTrue(res["ok"])
        exp_dir = Path(res["export_dir"])
        self.assertTrue((exp_dir / "PLAY_GAME.bat").exists())
        self.assertGreaterEqual(res["files_copied"], 3)
        shutil.rmtree(exp_dir, ignore_errors=True)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestCodeForgeUnifiedEngine)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
