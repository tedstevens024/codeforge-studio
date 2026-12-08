"""Safe deterministic inputs for generators/recipe_dsl.py."""
from __future__ import annotations

import json
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
STATE = BASE / "rust" / "state" / "recipe_dsl_unit"
OUT = BASE / "rust" / "port_tools" / "fn_inputs" / "recipe_dsl.jsonl"


def main() -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    good = {
        "format": "codeforge-recipe-v2",
        "version": 2,
        "spec": {"prompt": "rusted metal barrel", "category": "model_3d", "resolution": 512, "seed": 42},
        "animations": [],
    }
    good_file = STATE / "good_recipe.json"
    good_file.write_text(json.dumps(good), encoding="utf-8")
    cases = [
        {"fn": "migrate_recipe", "args": [{"format": "codeforge-recipe-v1", "spec": {"prompt": "crate"}}]},
        {"fn": "migrate_recipe", "args": [good]},
        {"fn": "validate_recipe", "args": [good]},
        {"fn": "validate_recipe", "args": ["not_a_dict"]},
        {"fn": "validate_recipe", "args": [{"format": "bad", "spec": {"prompt": "  ", "category": "nope", "resolution": 16, "seed": "abc"}, "animations": "bad"}]},
        {"fn": "validate_recipe", "args": [{"format": "codeforge-recipe-v1", "spec": "bad"}]},
        {"fn": "validate_recipe_file", "args": [{"$path": str(good_file)}]},
        {"fn": "validate_recipe_file", "args": [{"$path": str(STATE / "missing.json")}]},
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
