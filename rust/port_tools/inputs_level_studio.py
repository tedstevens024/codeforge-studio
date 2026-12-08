"""Generate safe deterministic inputs for generators/level_studio.py (strictly under rust/state/)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
STATE = BASE / "rust" / "state" / "level_studio_unit"
LEVELS = BASE / "rust" / "state" / "levels"
OUT = BASE / "rust" / "port_tools" / "fn_inputs" / "level_studio.jsonl"


def main() -> None:
    if STATE.exists():
        shutil.rmtree(STATE)
    if LEVELS.exists():
        shutil.rmtree(LEVELS)
    LEVELS.mkdir(parents=True, exist_ok=True)
    out_dir = STATE / "output"
    src_dir = STATE / "ext_assets"
    exp_dir = STATE / "export_game"
    map_game = STATE / "three_game"
    (out_dir / "crate_01").mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)
    map_game.mkdir(parents=True, exist_ok=True)

    # Seed one valid minimal GLB with 1 animation clip
    glb_json = json.dumps({"asset": {"version": "2.0"}, "animations": [{"name": "walk"}]}).encode("utf-8")
    while len(glb_json) % 4:
        glb_json += b" "
    glb_bytes = (
        b"glTF"
        + (2).to_bytes(4, "little")
        + (20 + len(glb_json)).to_bytes(4, "little")
        + len(glb_json).to_bytes(4, "little")
        + b"JSON"
        + glb_json
    )
    glb_path = out_dir / "crate_01" / "crate.glb"
    glb_path.write_bytes(glb_bytes)
    (out_dir / "crate_01" / "recipe.json").write_text(
        json.dumps({"spec": {"category": "model_3d", "filename_slug": "wooden_crate", "prompt": "crate"}, "files": {"glb": "crate.glb", "animated_glb": "crate.glb"}}),
        encoding="utf-8",
    )
    (src_dir / "zombie.glb").write_bytes(glb_bytes)
    (src_dir / "hit.wav").write_bytes(b"RIFF")

    cases = [
        {"fn": "safe_level_name", "args": ["My Cool Map!! 01"]},
        {"fn": "safe_level_name", "args": ["___"]},
        {"fn": "blank_level", "args": ["arena1", "zombies"]},
        {"fn": "normalize_level", "args": [{"name": "test_norm", "objects": [{"id": "n1", "type": "player_spawn", "pos": [0, 0, 0], "rot": [0, 0, 0], "scale": [1, 1, 1], "player": 1}]}]},
        {"fn": "normalize_level", "args": ["not_a_dict"]},
        {"fn": "glb_clip_names", "args": [{"$path": str(glb_path)}]},
        {"fn": "list_asset_sources", "args": []},
        {"fn": "add_asset_source", "args": [str(src_dir)]},
        {"fn": "add_asset_source", "args": [str(STATE / "missing_folder")]},
        {"fn": "resolve_source_file", "args": [0, "zombie.glb"]},
        {"fn": "resolve_source_file", "args": [0, "../outside.txt"]},
        {"fn": "asset_catalog", "args": [{"$path": str(out_dir)}]},
        {"fn": "resolve_asset_url", "args": ["/output/crate_01/crate.glb", {"$path": str(out_dir)}]},
        {"fn": "resolve_asset_url", "args": ["/api/levels/source-file/0/zombie.glb", {"$path": str(out_dir)}]},
        {"fn": "build_auto_map", "args": ["auto_test", 3, "abandoned town", 42, None]},
        {"fn": "new_level", "args": ["empty", "empty_lv", "", 4, 7, None]},
        {"fn": "new_level", "args": ["starter", "starter_lv", "", 3, 7, None]},
        {"fn": "new_level", "args": ["arena", "arena_lv", "", 4, 3, None]},
        {"fn": "new_level", "args": ["explore", "explore_lv", "", 4, 5, None]},
        {"fn": "save_level", "args": ["demo_map", {"name": "demo_map", "objects": [{"id": "sp1", "type": "player_spawn", "pos": [0, 0, 0], "rot": [0, 0, 0], "scale": [1, 1, 1], "player": 1}, {"id": "zs1", "type": "zombie_spawner", "pos": [0, 0, -5], "rot": [0, 0, 0], "scale": [1, 1, 1], "zone": "start", "boards": 5, "outside": 3.0}]}]},
        {"fn": "save_level", "args": ["too_big", {"name": "too_big", "description": "x" * (8 * 1024 * 1024 + 10)}]},
        {"fn": "load_level", "args": ["demo_map"]},
        {"fn": "load_level", "args": ["does_not_exist"]},
        {"fn": "validate_level", "args": [{"name": "v1", "mode": "zombies", "zones": [{"id": "start", "name": "Start", "active_at_start": True}], "weapons": [{"id": "pistol", "in_box": True}], "objects": [{"id": "s1", "type": "player_spawn", "pos": [0, 0, 0]}]}]},
        {"fn": "duplicate_level", "args": ["demo_map", "demo_copy"]},
        {"fn": "duplicate_level", "args": ["demo_map", "demo_copy"]},
        {"fn": "export_level", "args": ["demo_map", str(exp_dir), {"$path": str(out_dir)}]},
        {"fn": "export_map_for_game", "args": ["demo_map", str(map_game), {"$path": str(out_dir)}]},
        {"fn": "export_map_for_game", "args": ["demo_map", str(STATE / "missing_game"), {"$path": str(out_dir)}]},
        {"fn": "delete_level", "args": ["demo_copy"]},
        {"fn": "delete_level", "args": ["demo_copy"]},
        {"fn": "remove_asset_source", "args": [str(src_dir)]},
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
