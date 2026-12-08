"""Generate safe, comprehensive inputs for all 9 exports of rust/projects-rs.

Every filesystem path is strictly under rust/state/ (per rust/RULES.md: NEVER /, ., or a drive root).
Also seeds rust/state/output/sample_asset/ and rust/state/output/sample_tex/ before recording/diffing.
"""
import json
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
STATE = BASE / "rust" / "state"
OUT_ROOT = STATE / "output"
ASSET_3D = OUT_ROOT / "sample_3d"
ASSET_TEX = OUT_ROOT / "sample_tex"
ASSET_SFX = OUT_ROOT / "sample_sfx"
ASSET_2D = OUT_ROOT / "sample_2d"
EXPORT_BASE = STATE / "exports"
ZIP_OUT = STATE / "zips" / "batch.zip"


def seed_assets() -> None:
    for d in (ASSET_3D, ASSET_TEX, ASSET_SFX, ASSET_2D):
        d.mkdir(parents=True, exist_ok=True)
    (ASSET_3D / "recipe.json").write_text(
        json.dumps({"spec": {"filename_slug": "pistol", "category": "model_3d"}, "files": {"glb": "pistol.glb"}}),
        encoding="utf-8",
    )
    (ASSET_3D / "pistol.glb").write_bytes(b"glTF-dummy-3d")
    (ASSET_3D / "pistol_anim.glb").write_bytes(b"glTF-dummy-anim")
    (ASSET_3D / "pistol_lod1.glb").write_bytes(b"glTF-dummy-lod1")
    (ASSET_3D / "pistol_phys.json").write_text("{}", encoding="utf-8")
    (ASSET_3D / "shot.wav").write_bytes(b"RIFF-dummy")

    (ASSET_TEX / "recipe.json").write_text(
        json.dumps({"spec": {"filename_slug": "concrete", "category": "texture_2d"}}),
        encoding="utf-8",
    )
    for fn in ("diff.png", "nor.png", "nor_dx.png", "rough.png", "ao.png", "orm.png", "mask.png"):
        (ASSET_TEX / fn).write_bytes(b"PNG-dummy")

    (ASSET_SFX / "gun.wav").write_bytes(b"RIFF-gun")
    (ASSET_2D / "hero.png").write_bytes(b"PNG-hero")
    (ASSET_2D / "hero_walk.png").write_bytes(b"PNG-sheet")


def make_cases() -> list[dict]:
    m_3d = {
        "spec": {"filename_slug": "my-pistol", "category": "model_3d"},
        "files": {
            "glb": "pistol.glb",
            "animated_glb": "pistol_anim.glb",
            "lod1": "pistol_lod1.glb",
            "physics_json": "pistol_phys.json",
            "sfx_fire": "shot.wav",
        },
        "animations": [{"name": "fire", "animation": {"clip": "fire"}}],
        "physics": {"physics_type": "character_controller"},
        "engine": "blender",
        "generated_code": "# code",
        "rig": {"bones": 6},
    }
    m_tex = {
        "spec": {"filename_slug": "concrete", "category": "texture_2d"},
        "files": {
            "diff": "diff.png",
            "nor": "nor.png",
            "nor_dx": "nor_dx.png",
            "rough": "rough.png",
            "ao": "ao.png",
            "orm": "orm.png",
            "unity_maskmap": "mask.png",
        },
    }
    m_sfx = {
        "spec": {"filename_slug": "gun", "category": "audio_sfx"},
        "files": {"audio": "gun.wav"},
    }
    m_2d = {
        "spec": {"filename_slug": "hero", "category": "sprite_2d"},
        "files": {"sprite": "hero.png"},
        "animations": [{"name": "walk", "sheet_file": "hero_walk.png"}],
    }

    p = lambda x: {"$path": str(x)}
    cases = [
        {"fn": "load_projects", "args": []},
        {"fn": "create_or_update_project", "args": ["My Game!", "My Game", {"enabled": True, "art_style": "PS2", "palette": ["#112233"], "notes": "gritty"}]},
        {"fn": "create_or_update_project", "args": ["my_game", "", None]},
        {"fn": "create_or_update_project", "args": ["   ", "Fallback", None]},
        {"fn": "load_projects", "args": []},
        {"fn": "save_projects", "args": [{"active_project": "default", "projects": {"default": {"name": "Default"}}}]},
        {"fn": "list_asset_versions", "args": [p(ASSET_3D)]},
        {"fn": "snapshot_asset_version", "args": [p(ASSET_3D), "edit"]},
        {"fn": "snapshot_asset_version", "args": [p(ASSET_3D), "v2"]},
        {"fn": "list_asset_versions", "args": [p(ASSET_3D)]},
        {"fn": "restore_asset_version", "args": [p(ASSET_3D), "v_nonexistent"]},
        {"fn": "restore_asset_version", "args": [p(ASSET_3D), "v_20231114_221320_edit"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_3D), m_3d, p(EXPORT_BASE / "raw_3d"), "raw"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_3D), m_3d, p(EXPORT_BASE / "godot_3d"), "godot"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_3D), m_3d, p(EXPORT_BASE / "unity_3d"), "unity"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_3D), m_3d, p(EXPORT_BASE / "unreal_3d"), "unreal"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_3D), m_3d, p(EXPORT_BASE / "threejs_3d"), "threejs"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_TEX), m_tex, p(EXPORT_BASE / "godot_tex"), "godot"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_TEX), m_tex, p(EXPORT_BASE / "unity_tex"), "unity"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_TEX), m_tex, p(EXPORT_BASE / "unreal_tex"), "unreal"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_SFX), m_sfx, p(EXPORT_BASE / "raw_sfx"), "raw"]},
        {"fn": "export_with_engine_preset", "args": [p(ASSET_2D), m_2d, p(EXPORT_BASE / "raw_2d"), "raw"]},
        {"fn": "create_batch_zip", "args": [["sample_3d", "sample_sfx", "missing_id"], p(ZIP_OUT), p(OUT_ROOT)]},
        {"fn": "export_codeforge_recipe", "args": [p(ASSET_3D), m_3d]},
        {"fn": "export_codeforge_recipe", "args": [p(ASSET_3D), {}]},
        {"fn": "export_codeforge_recipe", "args": [p(ASSET_3D), "bad"]},
    ]
    return cases


if __name__ == "__main__":
    seed_assets()
    out_file = BASE / "rust" / "port_tools" / "fn_inputs" / "projects_all.jsonl"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(c, ensure_ascii=False) for c in make_cases()]
    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {len(lines)} safe cases to {out_file}")
