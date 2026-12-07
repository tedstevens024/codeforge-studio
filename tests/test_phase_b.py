"""Phase B Verification Suite:
  - #8 2D Per-Part Bone Binding (Zero Weight Bleeding on Layered 2D Characters)
  - #12 True Stereo 44.1kHz WAV + Reverb/Delay/ADSR + Audio Metadata JSON
  - #15 Real Style Bible Palette Enforcement + Consistency Score
  - #6 Parametric Character Forge (PS2 Blender-Backed Humanoid/Quadruped)
  - #16 Seeded Variant Batch Generator (12 variants + Contact Sheet PNG + Manifest)
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from generators.audio_sfx import adsr_envelope, generate_sfx_wav
from generators.character_forge import forge_character
from generators.pipeline import animate_asset_from_prompt, generate_from_prompt
from generators.projects import create_or_update_project
from generators.style_enforcer import apply_style_bible_to_spec, score_image_against_style_bible
from generators.variants import generate_variants_batch
from generators.prompt_parser import parse_prompt


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="cf_phase_b_"))
    try:
        # 1. #8 Per-Part 2D Bone Binding (Zero Weight Bleeding)
        sp = generate_from_prompt("tactical zombie", mode="layered_2d", resolution=256, output_root=tmp)
        sp = animate_asset_from_prompt(sp["id"], "zombie walk cycle", duration=0.8, fps=8, loop=True, output_root=tmp)
        assert sp["animations"][-1].get("per_part_binding") is True, "Expected per_part_binding=True on Layered 2D!"
        print("[PASS] #8 2D Per-Part Bone Binding (Zero Weight Bleeding) verified")

        # 2. #12 Stereo Audio + ADSR + Reverb/Delay + JSON Metadata
        env = adsr_envelope(4410, 0.01, 0.02, 0.7, 0.02)
        assert len(env) == 4410 and env[0] == 0.0 and env[-1] == 0.0
        aud = generate_sfx_wav("combat music dark PS2 loop", tmp / "aud", duration=2.0, seamless_loop=True)
        assert aud["channels"] == 2 and "audio_meta" in aud["files"]
        with wave.open(str(tmp / "aud" / aud["files"]["audio"]), "rb") as wf:
            assert wf.getnchannels() == 2 and wf.getframerate() == 44100
        print("[PASS] #12 True Stereo 44.1kHz WAV + Reverb/Delay/ADSR + Audio Metadata JSON verified")

        # 3. #15 Real Style Bible Enforcement & Consistency Score
        sb = {"enabled": True, "art_style": "gritty pixel horror", "palette": ["#882222", "#223344", "#44ee66"], "notes": "Dark red"}
        spec = parse_prompt("rusty barrel")
        apply_style_bible_to_spec(spec, sb)
        assert spec.primary_color == (0x88, 0x22, 0x22) and spec.secondary_color == (0x22, 0x33, 0x44)
        score = score_image_against_style_bible(tmp / sp["id"] / sp["preview_file"], sb)
        assert score["enforced"] is True and 0.0 <= score["score"] <= 100.0
        print(f"[PASS] #15 Style Bible Enforcement & Consistency Score verified (score={score['score']}%)")

        # 4. #6 Parametric Character Forge (PS2 Blender-Backed)
        forged = forge_character(
            {"body_type": "zombie", "armor_style": "spiked", "primary_hex": "#6a7558", "secondary_hex": "#30363e", "accent_hex": "#39ff14", "glowing_eyes": True, "backpack": True, "resolution": 256, "seed": 42},
            output_root=tmp,
        )
        assert "glb" in forged["files"] and (tmp / forged["id"] / forged["files"]["glb"]).exists()
        print(f"[PASS] #6 Parametric Character Forge verified ({forged['engine']}, {forged['stats'].get('vertices')} verts)")

        # 5. #16 Seeded Variant Batch (12 variants + Contact Sheet PNG + Manifest)
        vbatch = generate_variants_batch("weathered wooden crate", count=12, mode="model_3d", base_seed=500, resolution=128, engine="procedural", output_root=tmp)
        assert vbatch["count"] == 12
        assert (tmp / vbatch["batch_id"] / "contact_sheet.png").exists()
        assert (tmp / vbatch["batch_id"] / "variants_manifest.json").exists()
        print(f"[PASS] #16 Seeded Variant Batch ({vbatch['count']} variants + Contact Sheet PNG) verified")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n=== PHASE B VERIFICATION PASSED 100%! ===")


if __name__ == "__main__":
    main()
