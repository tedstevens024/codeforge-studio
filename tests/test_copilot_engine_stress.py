"""Full-Stack Stress Test: AI Copilot driving the entire Unified CodeForge Engine
(Workspaces -> 3D Asset Gen -> Terrain Sculpt -> Ragdoll/Joints -> Lua 5.5 -> WGSL naga -> Standalone Export -> Live Local AI).
"""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from generators import ai_copilot, engine_bridge, local_ai, workspaces


class TestCopilotEngineFullStress(unittest.TestCase):
    def test_01_copilot_builds_entire_game_chain_end_to_end(self):
        prev_ws = workspaces.load_workspaces().get("active_workspace", "default")
        ws_id = "copilot_stress_arena"
        exp_dir = ROOT / "exports" / "stress_arena_standalone"
        try:
            lua_code = (
                "local t = 0\n"
                "function on_start()\n"
                '  cf.log("[Lua] Stress arena started")\n'
                "end\n"
                "function on_update(dt)\n"
                "  t = t + dt\n"
                '  cf.set_rotation_y("hero_orb", t)\n'
                '  if cf.is_key_pressed("Space") then\n'
                '    cf.apply_impulse("hero_orb", 0, 6.0, 0)\n'
                "  end\n"
                "end\n"
            )
            wgsl_code = (
                "struct Uniforms { time: f32, p1: f32, _p0: f32, _p1: f32, color: vec4<f32> };\n"
                "@group(0) @binding(0) var<uniform> u: Uniforms;\n"
                "@fragment fn fs_main(@location(0) uv: vec2<f32>, @location(1) n: vec3<f32>) -> @location(0) vec4<f32> {\n"
                "  let glow = 0.5 + 0.5 * sin(u.time * 4.0 + uv.y * 12.0);\n"
                "  return vec4<f32>(u.color.rgb * glow, 1.0);\n"
                "}\n"
            )
            actions = [
                {"action": "create_workspace", "args": {"name": "Copilot Stress Arena"}},
                {"action": "generate_asset", "args": {"prompt": "tactical sci-fi supply crate", "mode": "model_3d", "engine": "procedural"}},
                {"action": "engine_generate_terrain", "args": {"scene_name": "default_scene.json", "hills": True}},
                {"action": "engine_spawn_asset", "args": {"scene_name": "default_scene.json", "asset_id": "$LAST", "position": [0, 5, -4], "physics": "dynamic"}},
                {"action": "engine_add_entity", "args": {"scene_name": "default_scene.json", "name": "hero_orb", "kind": "sphere", "position": [2, 3, -4], "physics": "dynamic", "shader": "wgsl_custom"}},
                {"action": "engine_spawn_ragdoll", "args": {"scene_name": "default_scene.json", "position": [-2, 0, -4]}},
                {"action": "engine_write_lua", "args": {"name": "game_rules.lua", "code": lua_code}},
                {"action": "engine_write_wgsl", "args": {"name": "pulse_fx.wgsl", "code": wgsl_code}},
                {"action": "engine_export_game", "args": {"scene_name": "default_scene.json", "game_name": "stress_arena"}},
            ]
            res = ai_copilot.execute_studio_actions(actions, output_root=workspaces.get_workspace_paths("default")["assets"])
            for step in res["actions_executed"]:
                self.assertTrue(step["ok"], f"Copilot action failed: {step}")
            self.assertEqual(len(res["actions_executed"]), 9)

            # Verify the exported standalone game exists and has PLAY_GAME.bat + exe
            self.assertTrue((exp_dir / "PLAY_GAME.bat").exists())
            self.assertTrue((exp_dir / "codeforge_engine.exe").exists())

            # Verify the Copilot-built scene passes native Rust/Bevy/Rapier3D/Lua/WGSL headless check!
            hres = engine_bridge.run_headless_check("default_scene.json")
            self.assertTrue(hres.get("ok"), f"Headless check on Copilot-built scene failed: {hres}")
            self.assertGreater(hres["lua_impulses"], 0)
            self.assertLess(hres["rapier_y_end"], hres["rapier_y_start"])
        finally:
            if exp_dir.exists():
                shutil.rmtree(exp_dir, ignore_errors=True)
            try:
                workspaces.remove_workspace(ws_id, delete_files=True)
            except Exception:
                pass
            workspaces.select_workspace(prev_ws)

    def test_02_live_local_ai_copilot_knows_engine_actions(self):
        st = local_ai.check_tiel_status()
        if not st.get("online"):
            self.skipTest("Local AI server offline; skipping live LLM action emission check")
        # Dry-check what <studio_action> blocks the real local model emits when given the updated Engine guide + skill
        sys_p = (
            ai_copilot.COPILOT_ACTION_GUIDE + "\n\n"
            + ai_copilot.copilot_lessons(max_chars=2400)
        )
        reply = local_ai.chat_completion(
            sys_p,
            "Generate rolling hills terrain in default_scene.json and spawn a ragdoll at [0, 0, -4]. "
            "Emit ONLY the exact <studio_action> tags.",
            temperature=0.1,
            timeout=120.0,
        )
        _, parsed = ai_copilot.parse_studio_actions(reply)
        names = [a["action"] for a in parsed]
        self.assertIn("engine_generate_terrain", names, f"Local AI missed engine_generate_terrain: {reply[:400]}")
        self.assertIn("engine_spawn_ragdoll", names, f"Local AI missed engine_spawn_ragdoll: {reply[:400]}")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestCopilotEngineFullStress)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
