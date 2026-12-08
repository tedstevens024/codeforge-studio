"""Generate safe, seeded inputs for all 8 exports of rust/asset-library-rs strictly under rust/state/."""
import json
import shutil
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
ROOT = BASE / "rust" / "state" / "output_lib"


def seed_lib() -> None:
    if ROOT.exists():
        shutil.rmtree(ROOT)
    ROOT.mkdir(parents=True, exist_ok=True)
    assets = [
        ("20261201_000001_pistol_1001", "default", "pistol", "tactical pistol 3d", "model_3d", "weapon", "procedural", 42, False, False, False, ["gun"]),
        ("20261202_000002_pistol_1002", "default", "pistol", "tactical pistol 3d", "model_3d", "weapon", "procedural", 42, False, True, True, ["gun", "fps"]),
        ("20261203_000003_crate_2001", "proj_a", "crate", "wooden supply crate", "model_3d", "prop", "blender", 7, True, False, False, ["prop"]),
        ("20261204_000004_shot_3001", "default", "shot", "gunshot sfx", "audio_sfx", "sfx", "dsp", 9, False, False, False, ["sfx"]),
    ]
    for aid, pid, slug, prompt, cat, arch, eng, seed, fav, has_rig, has_anim, tags in assets:
        d = ROOT / aid
        d.mkdir(parents=True, exist_ok=True)
        m = {
            "id": aid,
            "project_id": pid,
            "spec": {
                "filename_slug": slug,
                "prompt": prompt,
                "category": cat,
                "archetype": arch,
                "resolution": 512,
                "seed": seed,
            },
            "engine": eng,
            "favorite": fav,
            "tags": tags,
            "rig": {"bones": 6} if has_rig else None,
            "animations": [{"name": "fire"}] if has_anim else [],
            "files": {"animated_glb": f"{slug}.glb"} if has_anim else {"glb": f"{slug}.glb"},
            "preview_file": "preview.png",
            "created_at": "2026-12-01 12:00:00",
        }
        (d / "recipe.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
        (d / f"{slug}.glb").write_bytes(b"glTF-sample-" + aid.encode("ascii"))


def make_cases() -> list[dict]:
    p = lambda x: {"$path": str(x)}
    sample_m = {
        "id": "20261205_000005_new_5001",
        "project_id": "default",
        "spec": {"filename_slug": "barrel", "prompt": "red barrel", "category": "model_3d", "archetype": "prop", "seed": 11},
        "engine": "procedural",
        "favorite": False,
        "tags": ["hazard"],
    }
    return [
        {"fn": "compute_recipe_hash", "args": [sample_m]},
        {"fn": "compute_recipe_hash", "args": [{"spec": {"prompt": "café"}, "engine": "tiel"}]},
        {"fn": "rebuild_library_index", "args": [p(ROOT)]},
        {"fn": "upsert_asset_index", "args": [sample_m, p(ROOT)]},
        {"fn": "search_library", "args": ["", None, None, False, 200, p(ROOT)]},
        {"fn": "search_library", "args": ["pistol", "model_3d", "default", False, 50, p(ROOT)]},
        {"fn": "search_library", "args": ["", "fav", None, False, 50, p(ROOT)]},
        {"fn": "search_library", "args": ["", None, "proj_a", True, 50, p(ROOT)]},
        {"fn": "find_duplicate_groups", "args": [p(ROOT)]},
        {"fn": "find_superseded_builds", "args": [p(ROOT)]},
        {"fn": "duplicate_asset", "args": ["20261203_000003_crate_2001", p(ROOT)]},
        {"fn": "duplicate_asset", "args": ["missing_asset_id", p(ROOT)]},
        {"fn": "duplicate_asset", "args": ["../escape", p(ROOT)]},
        {"fn": "archive_assets", "args": [["20261201_000001_pistol_1001", "nonexistent_id", "../bad"], p(ROOT)]},
        {"fn": "find_superseded_builds", "args": [p(ROOT)]},
    ]


if __name__ == "__main__":
    seed_lib()
    out_file = BASE / "rust" / "port_tools" / "fn_inputs" / "asset_library.jsonl"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(c, ensure_ascii=False) for c in make_cases()]
    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {len(lines)} safe cases to {out_file}")
