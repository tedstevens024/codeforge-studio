"""Phase 5 verification: deterministic seed locking, recipe versioning & UI wiring.

Run with: python -m pytest tests/test_seed_recipe_version.py -q
"""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import server
from generators import character_forge, pipeline
from generators.advanced_edit import save_2d_paint_edit
from generators.pbr_texture_gen import generate_pbr_texture_asset
from generators.pipeline import (
    _load_manifest,
    generate_from_prompt,
    refine_asset_via_ai,
    run_custom_code,
    vision_critique_asset,
)
from generators.projects import export_codeforge_recipe
from generators.recipe_dsl import (
    CURRENT_RECIPE_VERSION,
    manifest_parent_recipe,
    manifest_recipe_version,
    manifest_seed,
    migrate_recipe,
    normalize_manifest_versioning,
    validate_recipe,
)
from generators.skybox_gen import generate_skybox_asset
from generators.variants import generate_variants_batch

CUSTOM_2D = (
    'out_image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))\n'
    'd = ImageDraw.Draw(out_image)\n'
    'd.ellipse([10, 10, 54, 54], fill=(200, 60, 60, 255), outline=(20, 20, 24, 255), width=2)\n'
)


def _read_recipe(root: Path, asset_id: str) -> dict:
    return json.loads((root / asset_id / "recipe.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. Deterministic seeds: same seed -> identical output, seed persisted in recipe.json
# ---------------------------------------------------------------------------

def test_same_seed_same_bytes_and_manifest_fields(tmp_path: Path) -> None:
    ra, rb, rc = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a = generate_from_prompt("pixel art medkit icon", mode="sprite_2d", resolution=64, seed=4242, output_root=ra)
    b = generate_from_prompt("pixel art medkit icon", mode="sprite_2d", resolution=64, seed=4242, output_root=rb)
    c = generate_from_prompt("pixel art medkit icon", mode="sprite_2d", resolution=64, seed=4243, output_root=rc)

    assert a["spec"]["seed"] == 4242
    assert a["seed"] == 4242
    assert a["version"] == 1
    assert a["parent_recipe"] is None
    disc = _read_recipe(ra, a["id"])
    assert disc["seed"] == 4242 and disc["spec"]["seed"] == 4242
    assert disc["version"] == 1 and disc["parent_recipe"] is None
    assert isinstance(disc["version"], int)

    a_bytes = (ra / a["id"] / a["files"]["sprite"]).read_bytes()
    b_bytes = (rb / b["id"] / b["files"]["sprite"]).read_bytes()
    c_bytes = (rc / c["id"] / c["files"]["sprite"]).read_bytes()
    assert a_bytes == b_bytes, "same prompt + seed must produce identical bytes"
    assert a_bytes != c_bytes, "a different seed should produce different pixels"

    # Re-running from the saved recipe seed reproduces the asset again
    d = generate_from_prompt("pixel art medkit icon", mode="sprite_2d", resolution=64, seed=disc["seed"], output_root=tmp_path / "d")
    assert (tmp_path / "d" / d["id"] / d["files"]["sprite"]).read_bytes() == a_bytes


def test_unseeded_generators_are_deterministic(tmp_path: Path, monkeypatch) -> None:
    # Sprite prompt with no seed: seed is derived from the prompt and is stable across runs
    a = generate_from_prompt("green slime monster", mode="sprite_2d", resolution=64, output_root=tmp_path / "s1")
    b = generate_from_prompt("green slime monster", mode="sprite_2d", resolution=64, output_root=tmp_path / "s2")
    assert a["spec"]["seed"] == b["spec"]["seed"]
    assert a["seed"] == a["spec"]["seed"]
    assert (tmp_path / "s1" / a["id"] / a["files"]["sprite"]).read_bytes() == (tmp_path / "s2" / b["id"] / b["files"]["sprite"]).read_bytes()

    # PBR texture with no seed: hash of prompt|preset|size
    p1 = generate_pbr_texture_asset("cracked concrete", preset="wet_asphalt", size=64, engine="procedural", output_root=tmp_path / "p1")
    p2 = generate_pbr_texture_asset("cracked concrete", preset="wet_asphalt", size=64, engine="procedural", output_root=tmp_path / "p2")
    assert p1["spec"]["seed"] == p2["spec"]["seed"]
    assert p1["seed"] == p1["spec"]["seed"]
    assert (tmp_path / "p1" / p1["id"] / p1["files"]["diff"]).read_bytes() == (tmp_path / "p2" / p2["id"] / p2["files"]["diff"]).read_bytes()

    # Skybox with no seed: hash of prompt|preset|width
    k1 = generate_skybox_asset("doom horizon", preset="stormy_apocalypse_city", width=128, engine="procedural", output_root=tmp_path / "k1")
    k2 = generate_skybox_asset("doom horizon", preset="stormy_apocalypse_city", width=128, engine="procedural", output_root=tmp_path / "k2")
    assert k1["spec"]["seed"] == k2["spec"]["seed"]
    assert (tmp_path / "k1" / k1["id"] / k1["files"]["skybox"]).read_bytes() == (tmp_path / "k2" / k2["id"] / k2["files"]["skybox"]).read_bytes()

    # Character Forge fallback (Blender unavailable) without a seed: hash of forge params; seed recorded
    monkeypatch.setattr(character_forge, "blender_status", lambda: {"available": False})
    params = {"body_type": "zombie", "armor_style": "tactical", "primary_hex": "#5d6e52", "dimension": "2d", "resolution": 64}
    c1 = character_forge.forge_character(dict(params), output_root=tmp_path / "c1")
    c2 = character_forge.forge_character(dict(params), output_root=tmp_path / "c2")
    assert c1["spec"]["seed"] == c2["spec"]["seed"]
    assert c1["spec"]["seed"] == character_forge._deterministic_forge_seed(params)
    assert c1["seed"] == c1["spec"]["seed"]
    assert (tmp_path / "c1" / c1["id"] / c1["files"]["sprite"]).read_bytes() == (tmp_path / "c2" / c2["id"] / c2["files"]["sprite"]).read_bytes()

    # Auto-map fallback with no seed is deterministic apart from created_at
    from generators.level_studio import build_auto_map
    m1 = build_auto_map("Hollow Station", rooms=2, theme="abandoned town")
    m2 = build_auto_map("Hollow Station", rooms=2, theme="abandoned town")
    for k in ("zones", "objects", "settings", "weapons", "enemies", "description"):
        assert m1[k] == m2[k], f"auto-map field {k} should be deterministic"


# ---------------------------------------------------------------------------
# 2. Recipe validation, legacy compatibility & migration
# ---------------------------------------------------------------------------

def test_validate_recipe_extensions_and_legacy(tmp_path: Path) -> None:
    ok, errs = validate_recipe({
        "format": "codeforge-recipe-v2", "version": 3, "seed": 42, "parent_recipe": "20260101_000000_barrel_0042",
        "spec": {"prompt": "barrel", "category": "tileset_2d", "resolution": 256, "seed": 42},
        "animations": [],
    })
    assert ok, errs

    for cat in ("layered_2d", "tileset_2d", "vfx_2d"):
        ok_c, errs_c = validate_recipe({"format": "codeforge-recipe-v2", "spec": {"prompt": "x", "category": cat}})
        assert ok_c, (cat, errs_c)

    bad_cases = [
        ({"version": 0}, "$.version"),
        ({"version": True}, "$.version"),
        ({"version": "2"}, "$.version"),
        ({"seed": "abc"}, "$.seed"),
        ({"seed": True}, "$.seed"),
        ({"parent_recipe": ""}, "$.parent_recipe"),
        ({"parent_recipe": 123}, "$.parent_recipe"),
    ]
    for extra, path in bad_cases:
        data = {"format": "codeforge-recipe-v2", "spec": {"prompt": "crate", "category": "model_3d"}}
        data.update(extra)
        ok_b, errs_b = validate_recipe(data)
        assert not ok_b, f"expected invalid for {extra}"
        assert any(path in e for e in errs_b), (extra, errs_b)

    ok_none, errs_none = validate_recipe({"format": "codeforge-recipe-v2", "spec": {"prompt": "crate", "category": "model_3d", "seed": True}})
    assert not ok_none and any("$.spec.seed" in e for e in errs_none)

    # Migration from v1 also fills top-level seed / parent_recipe defaults
    v1 = {"format": "codeforge-recipe-v1", "spec": {"prompt": "rusty barrel", "category": "model_3d", "seed": 5}}
    mig = migrate_recipe(v1)
    assert mig["version"] == CURRENT_RECIPE_VERSION == 2
    assert mig["format"] == "codeforge-recipe-v2"
    assert mig["seed"] == 5 and mig["parent_recipe"] is None

    # Legacy manifest written before Phase 5 has no version/seed/parent -> loads as v1, no parent
    legacy_dir = tmp_path / "20240101_000000_old_prop_0001"
    legacy_dir.mkdir()
    legacy = {"id": legacy_dir.name, "project_id": "default", "engine": "procedural",
              "spec": {"prompt": "old prop", "category": "sprite_2d", "filename_slug": "old_prop", "resolution": 64, "seed": 11},
              "files": {}, "preview_file": "", "stats": {}, "rig": None, "animations": [], "tags": [], "favorite": False}
    (legacy_dir / "recipe.json").write_text(json.dumps(legacy), encoding="utf-8")
    _, loaded = _load_manifest(legacy_dir.name, tmp_path)
    assert manifest_recipe_version(loaded) == 1
    assert manifest_parent_recipe(loaded) is None
    assert manifest_seed(loaded) == 11
    normalize_manifest_versioning(loaded)
    assert loaded["version"] == 1 and loaded["seed"] == 11 and loaded["parent_recipe"] is None
    assert manifest_recipe_version({"version": True}) == 1  # bools are not valid revisions


# ---------------------------------------------------------------------------
# 3. Refine / vision critique / advanced edit bump recipe revision + parent
# ---------------------------------------------------------------------------

def test_refine_vision_and_edits_bump_version(tmp_path: Path, monkeypatch) -> None:
    m = run_custom_code(CUSTOM_2D, name="medkit_test", output_root=tmp_path / "cc")
    root = tmp_path / "cc"
    assert m["version"] == 1 and m["parent_recipe"] is None
    assert m["seed"] == 0

    monkeypatch.setattr(pipeline, "refine_asset_code_with_ai", lambda code, inst, cat, use_blender=False: CUSTOM_2D + "# refined\n")
    r1 = refine_asset_via_ai(m["id"], "add a shine", output_root=root)
    assert r1["version"] == 2 and r1["parent_recipe"] == m["id"]
    r2 = refine_asset_via_ai(m["id"], "add more shine", output_root=root)
    assert r2["version"] == 3 and r2["parent_recipe"] == m["id"]
    disc = _read_recipe(root, m["id"])
    assert disc["version"] == 3 and disc["parent_recipe"] == m["id"]

    monkeypatch.setattr(pipeline, "vision_critique_and_refine", lambda *a, **k: {"code": CUSTOM_2D + "# vision\n", "critique": "aligned"})
    v = vision_critique_asset(m["id"], output_root=root)
    assert v["version"] == 4 and v["parent_recipe"] == m["id"]
    assert v["last_vision_critique"] == "aligned"
    assert _read_recipe(root, m["id"])["version"] == 4

    # In-place 2D paint save bumps again; save_as_new creates a child recipe at parent+1
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(buf, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    edited = save_2d_paint_edit(m["id"], data_url, output_root=root)
    assert edited["version"] == 5 and edited["parent_recipe"] == m["id"]
    child = save_2d_paint_edit(m["id"], data_url, save_as_new=True, new_name="medkit_copy", output_root=root)
    assert child["id"] != m["id"]
    assert child["parent_recipe"] == m["id"] and child["version"] == 6
    assert _read_recipe(root, child["id"])["parent_recipe"] == m["id"]


# ---------------------------------------------------------------------------
# 4. Variants lineage
# ---------------------------------------------------------------------------

def test_variants_lineage_and_contact_sheet(tmp_path: Path) -> None:
    batch = generate_variants_batch(
        "wooden crate", count=2, mode="sprite_2d", base_seed=700, resolution=64, output_root=tmp_path,
    )
    v0, v1 = batch["variants"]
    assert v0["spec"]["seed"] == 700 and v1["spec"]["seed"] == 837
    assert v0["version"] == 1 and v0["parent_recipe"] is None
    assert v1["version"] == 2 and v1["parent_recipe"] == v0["id"]
    batch_dir = tmp_path / batch["batch_id"]
    assert (batch_dir / "contact_sheet.png").exists()
    assert (batch_dir / "variants_manifest.json").exists()

    rooted = generate_variants_batch(
        "wooden crate", count=2, mode="sprite_2d", base_seed=1500, resolution=64, output_root=tmp_path,
        parent_recipe_id=v1["id"], parent_version=v1["version"],
    )
    for child in rooted["variants"]:
        assert child["version"] == 3
        assert child["parent_recipe"] == v1["id"]
    assert rooted["parent_recipe"] == v1["id"]


# ---------------------------------------------------------------------------
# 5. API: tweak_of on /api/generate, parent_recipe on /api/variants, recipe export
# ---------------------------------------------------------------------------

def test_api_tweak_of_parent_recipe_and_export(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "api_out"
    out.mkdir()
    monkeypatch.setattr(server, "OUTPUT_DIR", out)
    monkeypatch.setattr(server, "_load_manifest", lambda aid, output_root=out: pipeline._load_manifest(aid, out))
    client = TestClient(server.app)

    r1 = client.post("/api/generate", json={"prompt": "pixel art potion", "mode": "sprite_2d", "resolution": 64, "seed": 777, "engine": "procedural"})
    assert r1.status_code == 200, r1.text
    a1 = r1.json()
    assert a1["seed"] == 777 and a1["version"] == 1 and a1["parent_recipe"] is None
    assert _read_recipe(out, a1["id"])["seed"] == 777

    # Lock Seed & Tweak: tweak_of inherits the parent seed and bumps the recipe version
    r2 = client.post("/api/generate", json={"prompt": "pixel art potion glowing blue", "mode": "sprite_2d", "resolution": 64, "tweak_of": a1["id"], "engine": "procedural"})
    assert r2.status_code == 200, r2.text
    a2 = r2.json()
    assert a2["spec"]["seed"] == 777 and a2["seed"] == 777
    assert a2["version"] == 2 and a2["parent_recipe"] == a1["id"]
    assert a2["id"] != a1["id"]

    # Unknown tweak_of is ignored instead of failing
    r3 = client.post("/api/generate", json={"prompt": "pixel art potion", "mode": "sprite_2d", "resolution": 64, "seed": 5, "tweak_of": "missing_asset", "engine": "procedural"})
    assert r3.status_code == 200, r3.text
    a3 = r3.json()
    assert a3["version"] == 1 and a3["parent_recipe"] is None and a3["spec"]["seed"] == 5

    assert server._tweak_lineage(a1["id"], None) == (777, a1["id"], 1)
    assert server._tweak_lineage("missing_asset", 9) == (9, None, 0)

    # Variants with parent_recipe: inherit parent seed (when base_seed omitted) + parent chain + version bump
    rv = client.post("/api/variants", json={"prompt": "pixel art potion", "count": 2, "mode": "sprite_2d", "resolution": 64, "parent_recipe": a2["id"], "project_id": "default"})
    assert rv.status_code == 200, rv.text
    vd = rv.json()
    assert len(vd["variants"]) == 2
    for i, v in enumerate(vd["variants"]):
        assert v["parent_recipe"] == a2["id"]
        assert v["version"] == 3
        assert v["spec"]["seed"] == 777 + i * 137
    assert vd["parent_recipe"] == a2["id"]

    # Recipe export carries top-level seed + parent_recipe
    rr = client.get(f"/api/recipe/{a2['id']}")
    assert rr.status_code == 200, rr.text
    rec = rr.json()
    assert rec["format"] == "codeforge-recipe-v2" and rec["version"] == 2
    assert rec["seed"] == 777 and rec["parent_recipe"] == a1["id"]
    ok, errs = validate_recipe(rec)
    assert ok, errs

    direct = export_codeforge_recipe(out / a2["id"], _read_recipe(out, a2["id"]))
    assert direct["seed"] == 777 and direct["parent_recipe"] == a1["id"] and direct["version"] == 2


# ---------------------------------------------------------------------------
# 6. Static UI wiring (visible seed row, Lock Seed & Tweak, seed badge, copy)
# ---------------------------------------------------------------------------

def test_ui_seed_lock_wiring() -> None:
    client = TestClient(server.app)
    html = client.get("/").text
    js = client.get("/static/js/app.js").text
    css = client.get("/static/css/studio.css").text

    assert 'id="gen-seed-row"' in html
    assert 'id="seed-input"' in html
    row_pos = html.index('id="gen-seed-row"')
    seed_pos = html.index('id="seed-input"')
    assert row_pos < seed_pos < html.index('id="gen-row-main"'), "seed input must sit in the visible generator panel"
    assert 'id="lock-seed-chk"' in html and "Lock Seed &amp; Tweak" in html
    assert 'id="copy-seed-btn"' in html and 'id="seed-lock-hint"' in html
    assert 'id="viewport-seed-badge"' in html and 'class="seed-badge"' in html

    for token in ("function getSeedValue", "function getSeedFromAsset", "function isSeedLocked", "function onLockSeedChange",
                  "function copySeed", "tweak_of", "parent_recipe", "base_seed", "seed-badge", "lock-seed-chk"):
        assert token in js, f"app.js missing {token}"
    assert ".seed-badge" in css and ".seed-row" in css
