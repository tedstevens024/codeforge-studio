"""#3 Versioned Recipe DSL (v1 -> v2) with Strict Validation, Precise Error Paths & Migrations.

Also owns the manifest versioning helpers stored in every generated ``recipe.json``:

* ``version``        – integer revision (1 = root, bumped on refine / vision / edits / variants)
* ``parent_recipe``  – asset id of the recipe this one was derived from (``None`` for roots)
* ``seed``           – mirrors ``spec.seed`` at the top level so it is easy to find and copy

Legacy recipes/manifests without these fields are read as version 1 with no parent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CURRENT_RECIPE_VERSION = 2
CURRENT_MANIFEST_VERSION = 1

VALID_SPEC_CATEGORIES = (
    "model_3d",
    "sprite_2d",
    "layered_2d",
    "texture_2d",
    "tileset_2d",
    "vfx_2d",
    "audio_sfx",
    "auto",
)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def manifest_recipe_version(manifest: Any) -> int:
    """Return the integer recipe revision of an asset manifest (legacy manifests = 1)."""
    if not isinstance(manifest, dict):
        return CURRENT_MANIFEST_VERSION
    v = manifest.get("version")
    return v if _is_int(v) and v >= 1 else CURRENT_MANIFEST_VERSION


def manifest_parent_recipe(manifest: Any) -> Optional[str]:
    """Return the parent recipe id recorded on a manifest, or None for root recipes."""
    if not isinstance(manifest, dict):
        return None
    p = manifest.get("parent_recipe")
    return p.strip() if isinstance(p, str) and p.strip() else None


def manifest_seed(manifest: Any) -> Optional[int]:
    """Return the seed recorded on a manifest (top-level first, then ``spec.seed``)."""
    if not isinstance(manifest, dict):
        return None
    s = manifest.get("seed")
    if _is_int(s):
        return s
    spec = manifest.get("spec")
    if isinstance(spec, dict) and _is_int(spec.get("seed")):
        return spec["seed"]
    return None


def next_recipe_version(
    parent: Optional[Dict[str, Any]] = None,
    current: Optional[Dict[str, Any]] = None,
) -> int:
    """Next revision number for a tweak / variant / refinement."""
    src = parent if parent is not None else current
    return manifest_recipe_version(src) + 1


def normalize_manifest_versioning(manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure ``recipe.json`` carries ``seed``, ``version`` and ``parent_recipe`` (mutates in place)."""
    if not isinstance(manifest, dict):
        return manifest
    if not _is_int(manifest.get("version")) or int(manifest["version"]) < 1:
        manifest["version"] = CURRENT_MANIFEST_VERSION
    p = manifest.get("parent_recipe")
    if "parent_recipe" not in manifest or not (p is None or (isinstance(p, str) and p.strip())):
        manifest["parent_recipe"] = p.strip() if isinstance(p, str) and p.strip() else None
    if not _is_int(manifest.get("seed")):
        spec = manifest.get("spec")
        s = spec.get("seed") if isinstance(spec, dict) else None
        manifest["seed"] = int(s) if _is_int(s) else 0
    return manifest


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
        out.setdefault("seed", int(spec["seed"]) if _is_int(spec.get("seed")) else 0)
        out.setdefault("parent_recipe", None)
    return out


def validate_recipe(data: Any) -> Tuple[bool, List[str]]:
    """Validate a CodeForge recipe dict and return (is_valid, [precise_error_paths])."""
    errors: List[str] = []
    if not isinstance(data, dict):
        return False, ["$: recipe root must be a JSON object"]

    fmt = data.get("format")
    if fmt not in ("codeforge-recipe-v1", "codeforge-recipe-v2"):
        errors.append(f"$.format: unsupported format {fmt!r} (expected 'codeforge-recipe-v1' or 'codeforge-recipe-v2')")

    if "version" in data and (not _is_int(data.get("version")) or int(data["version"]) < 1):
        errors.append(f"$.version: must be an integer >= 1, got {data.get('version')!r}")

    if "seed" in data and data.get("seed") is not None and not _is_int(data.get("seed")):
        errors.append(f"$.seed: must be integer, got {type(data.get('seed')).__name__}")

    if "parent_recipe" in data and data.get("parent_recipe") is not None:
        pr = data.get("parent_recipe")
        if not isinstance(pr, str) or not pr.strip():
            errors.append("$.parent_recipe: must be a non-empty string or null")

    spec = data.get("spec")
    if not isinstance(spec, dict):
        errors.append("$.spec: must be an object")
    else:
        if not isinstance(spec.get("prompt"), str) or not spec["prompt"].strip():
            errors.append("$.spec.prompt: must be a non-empty string")
        cat = spec.get("category")
        if cat not in VALID_SPEC_CATEGORIES + (None,):
            errors.append(f"$.spec.category: invalid category {cat!r}")
        res = spec.get("resolution")
        if res is not None and (not _is_int(res) or not (32 <= res <= 4096)):
            errors.append(f"$.spec.resolution: must be integer in [32, 4096], got {res!r}")
        seed = spec.get("seed")
        if seed is not None and not _is_int(seed):
            errors.append(f"$.spec.seed: must be integer, got {type(seed).__name__}")

    anims = data.get("animations")
    if anims is not None and not isinstance(anims, list):
        errors.append("$.animations: must be a list")

    return (len(errors) == 0), errors


def validate_recipe_file(path: Path) -> Tuple[bool, List[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_recipe(data)
