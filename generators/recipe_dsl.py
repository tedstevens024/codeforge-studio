"""#3 Versioned Recipe DSL (v1 -> v2) with Strict Validation, Precise Error Paths & Migrations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

CURRENT_RECIPE_VERSION = 2


def migrate_recipe(data: Dict[str, Any]) -> Dict[str, Any]:
    """Migrate legacy v1 (codeforge-recipe-v1) recipes cleanly to v2 schema."""
    out = dict(data)
    fmt = str(out.get("format", ""))
    ver = int(out.get("version", 1 if fmt == "codeforge-recipe-v1" else CURRENT_RECIPE_VERSION))
    if ver < 2:
        out["format"] = "codeforge-recipe-v2"
        out["version"] = 2
        out.setdefault("style_bible", None)
        out.setdefault("physics", None)
        out.setdefault("animations", [])
        spec = dict(out.get("spec") or {})
        spec.setdefault("seed", 0)
        spec.setdefault("resolution", 512)
        spec.setdefault("category", "model_3d")
        spec.setdefault("prompt", "asset")
        out["spec"] = spec
    return out


def validate_recipe(data: Any) -> Tuple[bool, List[str]]:
    """Validate a CodeForge recipe dict and return (is_valid, [precise_error_paths])."""
    errors: List[str] = []
    if not isinstance(data, dict):
        return False, ["$: recipe root must be a JSON object"]

    fmt = data.get("format")
    if fmt not in ("codeforge-recipe-v1", "codeforge-recipe-v2"):
        errors.append(f"$.format: unsupported format {fmt!r} (expected 'codeforge-recipe-v1' or 'codeforge-recipe-v2')")

    spec = data.get("spec")
    if not isinstance(spec, dict):
        errors.append("$.spec: must be an object")
    else:
        if not isinstance(spec.get("prompt"), str) or not spec["prompt"].strip():
            errors.append("$.spec.prompt: must be a non-empty string")
        cat = spec.get("category")
        if cat not in ("model_3d", "sprite_2d", "texture_2d", "audio_sfx", "auto", None):
            errors.append(f"$.spec.category: invalid category {cat!r}")
        res = spec.get("resolution")
        if res is not None and (not isinstance(res, int) or not (32 <= res <= 4096)):
            errors.append(f"$.spec.resolution: must be integer in [32, 4096], got {res!r}")
        seed = spec.get("seed")
        if seed is not None and not isinstance(seed, int):
            errors.append(f"$.spec.seed: must be integer, got {type(seed).__name__}")

    anims = data.get("animations")
    if anims is not None and not isinstance(anims, list):
        errors.append("$.animations: must be a list")

    return (len(errors) == 0), errors


def validate_recipe_file(path: Path) -> Tuple[bool, List[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_recipe(data)
