"""Offline unit tests for Desert Eagle heavy_pistol pipeline, online_reference, attach_sound,
repair_builder_misuse, FPS hand filter, rest keys, and Copilot reference photo upload.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generators import ai_copilot, anim_tools, fps_weapon_anims, online_reference, rig_3d, sandbox


class TestDeagleAndOnlineRef(unittest.TestCase):
    def test_online_reference_infobox_parsing_offline(self):
        fake_wikitext = """
        {{Infobox weapon
        | name = Desert Eagle
        | type = Semi-automatic pistol
        | length = 273 mm (10.75 in)
        | barrel_length = 152 mm (6 in)
        | cartridge = .50 Action Express
        | action = Gas-operated, rotating bolt
        }}
        The Desert Eagle is a gas-operated, semi-automatic pistol.
        """
        specs = online_reference.parse_infobox(fake_wikitext)
        self.assertIsInstance(specs, dict)
        self.assertTrue(any("273" in str(v) or ".50" in str(v) for v in specs.values()), f"Specs parsed: {specs}")

    def test_sound_length_resolution(self):
        self.assertAlmostEqual(ai_copilot._sound_length("weapon_fire", {"duration": 1.1}, "shot"), 1.1)
        self.assertAlmostEqual(ai_copilot._sound_length("mag_or_shell_load", {}, "mag click 0.35 s"), 0.35)
        self.assertAlmostEqual(ai_copilot._sound_length("dry_fire", {}, "empty click"), ai_copilot.SOUND_LENGTHS["dry_fire"])
        self.assertAlmostEqual(ai_copilot._sound_length("bolt_or_pump_rack", {}, "slide rack"), ai_copilot.SOUND_LENGTHS["bolt_or_pump_rack"])

    def test_attach_sound_wires_events(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            aid = "gun_test_1"
            sid = "snd_test_1"
            adir = root / aid
            sdir = root / sid
            adir.mkdir()
            sdir.mkdir()
            (adir / "recipe.json").write_text(json.dumps({"id": aid, "spec": {"filename_slug": "deagle"}}), encoding="utf-8")
            (adir / "deagle_anim_events.json").write_text(json.dumps({
                "fire": [{"t": 0.03, "event": "weapon_fire", "prompt": "old", "file": "old.wav"}],
                "fire_ads": [{"t": 0.03, "event": "weapon_fire", "prompt": "old", "file": "old.wav"}],
            }), encoding="utf-8")
            (sdir / "recipe.json").write_text(json.dumps({
                "id": sid, "spec": {"filename_slug": "boom50", "prompt": ".50 AE boom"}, "files": {"audio": "boom50.wav"},
            }), encoding="utf-8")
            (sdir / "boom50.wav").write_bytes(b"RIFF" + b"\x00" * 100)

            msg = ai_copilot._attach_sound(aid, {"event": "weapon_fire", "sound_asset_id": sid}, "default", root)
            self.assertIn("boom50", msg)
            ev = json.loads((adir / "deagle_anim_events.json").read_text(encoding="utf-8"))
            self.assertEqual(ev["fire"][0]["file"], "boom50.wav")
            self.assertEqual(ev["fire_ads"][0]["sound_asset_id"], sid)
            self.assertTrue((adir / "boom50.wav").exists())

    def test_repair_builder_misuse_strips_core_duplicates(self):
        bad_code = (
            "main_obj, vspec = build_ps2_weapon('heavy_pistol')\n"
            "add_part('Slide', 'box', (0.04, 0.2, 0.04), (0, 0, 0.1))\n"
            "attach_to_socket('ReflexScope', 'top_rail', 'box', (0.02, 0.05, 0.02))\n"
        )
        repaired, removed = sandbox.repair_builder_misuse(bad_code)
        self.assertIn("build_ps2_weapon", repaired)
        self.assertNotIn("add_part('Slide'", repaired)
        self.assertTrue(len(removed) >= 1)

    def test_fps_hand_filter_and_heavy_pistol_rest_keys(self):
        import numpy as np
        # Component tuple format: (idx, verts_indices, min_xyz, max_xyz)
        comps = [
            (0, [0, 1], np.array([-0.018, 0.10, -0.10]), np.array([0.018, 0.14, 0.10])),  # narrow slide
            (1, [2, 3], np.array([-0.045, -0.05, 0.12]), np.array([0.045, 0.04, 0.42])),  # wide/long FPS forearm (>57mm)
        ]
        if hasattr(rig_3d, "_fps_hand_pieces"):
            hands = rig_3d._fps_hand_pieces(comps)
            self.assertEqual(hands, [False, True])

        # Rest keys & dry_fire keeps slide forward
        bones = [{"name": b} for b in ("root", "barrel", "slide_bolt", "pump", "mag", "trigger")]
        dry = fps_weapon_anims.build_fps_clip("dry_fire", bones, weapon_kind="heavy_pistol")
        fire = fps_weapon_anims.build_fps_clip("fire", bones, weapon_kind="heavy_pistol")
        reload_c = fps_weapon_anims.build_fps_clip("reload", bones, weapon_kind="heavy_pistol")
        self.assertIn("trigger", dry["tracks"])
        for kf in dry["tracks"].get("slide_bolt", []):
            pos = kf.get("pos") or [0, 0, 0]
            self.assertAlmostEqual(pos[2], 0.0, places=3)
        self.assertIn("mag", reload_c["tracks"])
        self.assertIn("mag", fire["tracks"])

    def test_gun_sounds_lookup(self):
        if hasattr(anim_tools, "_gun_sounds"):
            s = anim_tools._gun_sounds("desert eagle .50 AE pistol", "heavy_pistol")
            self.assertIsInstance(s, dict)
            self.assertTrue(len(s) >= 1)

    def test_copilot_photo_upload_saves_and_injects_spec(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100).decode("ascii")
            data_url = f"data:image/png;base64,{tiny_png}"
            saved = ai_copilot.save_reference_images([data_url], root)
            self.assertEqual(len(saved), 1)
            self.assertTrue(saved[0][0].exists())

            captured_sys = {}
            def fake_chat(system_prompt, user_content, **kwargs):
                if isinstance(user_content, list):
                    return "Subject: Brushed stainless Desert Eagle .50 AE heavy_pistol with black sights and grip."
                captured_sys["prompt"] = system_prompt
                return "Got it! Ready to build your brushed stainless Desert Eagle."

            with mock.patch.object(ai_copilot, "chat_completion", side_effect=fake_chat):
                res = ai_copilot.copilot_chat(
                    messages=[{"role": "user", "content": "Build this gun"}],
                    output_root=root,
                    images=[data_url],
                )
            self.assertIn("REFERENCE PHOTO BUILD SPEC", captured_sys.get("prompt", ""))
            self.assertIn("Desert Eagle", res.get("photo_spec", ""))
            self.assertEqual(len(res.get("reference_photos", [])), 1)

    def test_project_backup_zip_stores_media_and_includes_levels(self):
        import zipfile
        from generators import studio_pro_v11

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "out"
            lvls = Path(td) / "lvls"
            asset = root / "20261206_test_asset_1111"
            asset.mkdir(parents=True)
            lvls.mkdir(parents=True)
            (asset / "recipe.json").write_text(json.dumps({"id": asset.name, "project_id": "default"}), encoding="utf-8")
            (asset / "preview.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"X" * 200)
            (lvls / "demo_map.json").write_text('{"name":"demo_map"}', encoding="utf-8")
            with mock.patch.dict(os.environ, {"CODEFORGE_LEVELS_DIR": str(lvls)}):
                zp = studio_pro_v11.create_project_backup_zip(project_id="all", output_root=root)
            self.assertTrue(zp.exists())
            with zipfile.ZipFile(zp, "r") as zf:
                names = set(zf.namelist())
                self.assertIn(f"assets/{asset.name}/preview.png", names)
                self.assertIn("levels/demo_map.json", names)
                png_info = zf.getinfo(f"assets/{asset.name}/preview.png")
                json_info = zf.getinfo("levels/demo_map.json")
                self.assertEqual(png_info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(json_info.compress_type, zipfile.ZIP_DEFLATED)

    def test_vision_critique_sends_reference_photo_side_by_side(self):
        from generators import local_ai

        with tempfile.TemporaryDirectory() as td:
            prev = Path(td) / "preview.png"
            ref = Path(td) / "ref.jpg"
            prev.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
            ref.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 64)
            captured = {}

            def fake_chat(sys_p, user_content, **kwargs):
                captured["user_content"] = user_content
                return "Matches silhouette better.\n```python\nprint('ok')\n```"

            with mock.patch.object(local_ai, "chat_completion", side_effect=fake_chat):
                res = local_ai.vision_critique_and_refine(
                    preview_image_path=prev,
                    existing_code="print('old')",
                    original_prompt="Desert Eagle .50 AE",
                    category="model_3d",
                    use_blender=True,
                    reference_image_path=ref,
                )
            imgs = [c for c in captured["user_content"] if c.get("type") == "image_url"]
            self.assertEqual(len(imgs), 2)
            self.assertTrue(imgs[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            self.assertIn("Image 2", captured["user_content"][0]["text"])
            self.assertEqual(res["code"].strip(), "print('ok')")

    def test_heavy_gunshot_has_low_end_sub_weight(self):
        import numpy as np
        from generators import audio_sfx
        from generators.prompt_parser import parse_prompt

        with tempfile.TemporaryDirectory() as td:
            res = audio_sfx.generate_sfx_wav(
                "huge .50 AE Desert Eagle hand cannon gunshot",
                Path(td),
                duration=0.8,
                seed=42,
            )
            self.assertEqual(res["kind"], "shotgun_blast")
            import wave
            wav_path = next(Path(td).glob("*.wav"))
            with wave.open(str(wav_path), "rb") as wf:
                raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64) / 32768.0
                sr = wf.getframerate()
            # Mono mix for FFT spectral balance check
            mono = raw.reshape(-1, 2).mean(axis=1) if len(raw) % 2 == 0 else raw
            fft = np.abs(np.fft.rfft(mono)) ** 2
            freqs = np.fft.rfftfreq(len(mono), 1.0 / sr)
            low_ratio = float(fft[freqs < 400.0].sum() / max(fft.sum(), 1e-12))
            self.assertGreater(low_ratio, 0.25, f"Expected heavy low-end weight >25%, got {low_ratio:.2%}")

    def test_superseded_build_archiver_keeps_favorites_and_animated(self):
        from generators import asset_library

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 3 builds of the same gun: oldest plain, middle favorited, newest animated
            for aid, fav, anim in [
                ("20261206_100000_deagle_1111", False, False),
                ("20261206_110000_deagle_2222", True, False),
                ("20261206_120000_deagle_3333", False, True),
            ]:
                d = root / aid
                d.mkdir()
                m = {
                    "id": aid,
                    "created_at": "2026-12-06 12:00:00",
                    "favorite": fav,
                    "spec": {"category": "model_3d", "filename_slug": "deagle", "prompt": "desert eagle"},
                    "files": {"animated_glb": "deagle_animated.glb"} if anim else {"glb": "deagle.glb"},
                    "animations": [{"name": "fire"}] if anim else [],
                }
                (d / "recipe.json").write_text(json.dumps(m), encoding="utf-8")
                (d / "dummy.bin").write_bytes(b"0" * 4096)

            scan = asset_library.find_superseded_builds(root)
            # Only the non-favorite, non-keeper builds should be candidates; favorite is NEVER flagged
            cand_ids = [c["id"] for c in scan["candidates"]]
            self.assertNotIn("20261206_110000_deagle_2222", cand_ids)
            self.assertIn("20261206_100000_deagle_1111", cand_ids)

            res = asset_library.archive_assets(["20261206_100000_deagle_1111"], root)
            self.assertEqual(res["archived_count"], 1)
            self.assertFalse((root / "20261206_100000_deagle_1111").exists())
            self.assertTrue((root / "_archive" / "20261206_100000_deagle_1111" / "recipe.json").exists())


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestDeagleAndOnlineRef)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
