"""Command-line interface for CodeForge Studio (pure-code 2D & 3D game asset generator).

Examples:
  python cli.py "rusty bloody metal floor plate PBR 1024"
  python cli.py "tactical suppressed shotgun 3d" --export
  python cli.py "pixel art medkit icon 64x64" --seed 42
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from generators.pipeline import DEFAULT_GAME_DIR, export_asset_to_game, generate_from_prompt


def main() -> None:
    parser = argparse.ArgumentParser(description="CodeForge Studio — Pure-Code 2D & 3D Game Asset Generator")
    parser.add_argument("prompt", help="Natural-language asset prompt (or 'validate' / 'migrate' followed by recipe path)")
    parser.add_argument("recipe_path", nargs="?", default=None, help="Recipe .codeforge file path when using validate/migrate")
    parser.add_argument("--mode", choices=["auto", "texture_2d", "sprite_2d", "model_3d"], default="auto")
    parser.add_argument("--res", type=int, default=None, help="Resolution (e.g., 64, 256, 512, 1024)")
    parser.add_argument("--seed", type=int, default=None, help="Deterministic random seed")
    parser.add_argument("--export", action="store_true", help="Export directly to the target game folder")
    parser.add_argument("--game-dir", default=str(DEFAULT_GAME_DIR), help="Target game directory for --export")
    parser.add_argument("--subfolder", default=None, help="Override destination subfolder inside game-dir")
    args = parser.parse_args()

    if args.prompt in ("validate", "migrate") and args.recipe_path:
        from generators.recipe_dsl import migrate_recipe, validate_recipe
        rp = Path(args.recipe_path)
        data = json.loads(rp.read_text(encoding="utf-8"))
        ok, errs = validate_recipe(data)
        if args.prompt == "validate":
            print(json.dumps({"valid": ok, "errors": errs}, indent=2))
            raise SystemExit(0 if ok else 1)
        migrated = migrate_recipe(data)
        rp.write_text(json.dumps(migrated, indent=2), encoding="utf-8")
        print(json.dumps({"migrated": str(rp), "version": migrated.get("version")}, indent=2))
        return

    manifest = generate_from_prompt(
        prompt=args.prompt,
        mode=args.mode,
        resolution=args.res,
        seed=args.seed,
    )
    print(json.dumps(manifest, indent=2))

    if args.export:
        res = export_asset_to_game(
            asset_id=manifest["id"],
            game_dir=Path(args.game_dir),
            subfolder_override=args.subfolder,
        )
        print("\nExported to game:")
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
