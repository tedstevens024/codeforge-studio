"""#16 Seeded Variant Batch Generator + Contact Sheet Renderer."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PIL import Image, ImageDraw

from .security import safe_slug


def generate_variants_batch(
    prompt: str,
    count: int = 4,
    mode: str = "auto",
    base_seed: int = 1000,
    resolution: Optional[int] = 256,
    engine: str = "procedural",
    project_id: str = "default",
    output_root: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
    parent_recipe_id: Optional[str] = None,
    parent_version: int = 0,
) -> Dict[str, Any]:
    """Generate N deterministically seeded variants + labeled contact sheet PNG + manifest JSON."""
    from .pipeline import OUTPUT_DIR, generate_from_prompt

    root = output_root or OUTPUT_DIR
    n = max(2, min(24, int(count)))
    variants: List[Dict[str, Any]] = []
    first_id: Optional[str] = None

    for i in range(n):
        if is_cancelled and is_cancelled():
            break
        seed = int(base_seed) + i * 137
        if progress_cb:
            progress_cb(int((i / n) * 88) + 5, f"Variant {i + 1}/{n} (seed={seed})")
        lineage: Dict[str, Any] = {}
        if parent_recipe_id:
            lineage = {"parent_recipe_id": parent_recipe_id, "parent_version": int(parent_version or 0)}
        elif i > 0 and first_id:
            lineage = {"parent_recipe_id": first_id, "parent_version": 1}
        m = generate_from_prompt(
            prompt=prompt,
            mode=mode,
            resolution=resolution,
            seed=seed,
            engine=engine,
            bake_pbr=False,
            project_id=project_id,
            output_root=root,
            **lineage,
        )
        if i == 0:
            first_id = m["id"]
        variants.append(m)

    # Render labeled Contact Sheet PNG
    cols = min(5, max(2, int(math.ceil(math.sqrt(len(variants) or 1)))))
    rows = max(1, int(math.ceil(len(variants) / cols)))
    cell = 180
    pad = 12
    label_h = 22
    sheet_w = cols * (cell + pad) + pad
    sheet_h = rows * (cell + label_h + pad) + pad
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (14, 18, 26, 255))
    draw = ImageDraw.Draw(sheet)

    for idx, m in enumerate(variants):
        r, c = divmod(idx, cols)
        x0 = pad + c * (cell + pad)
        y0 = pad + r * (cell + label_h + pad)
        prev_p = root / m["id"] / m["preview_file"]
        if prev_p.exists():
            with Image.open(prev_p) as im:
                thumb = im.convert("RGBA").resize((cell, cell), Image.Resampling.LANCZOS)
                sheet.alpha_composite(thumb, (x0, y0))
        draw.rectangle([x0, y0, x0 + cell, y0 + cell], outline=(56, 189, 248, 120), width=1)
        draw.text((x0 + 4, y0 + cell + 4), f"#{idx + 1} seed={m['spec']['seed']}", fill=(210, 224, 240, 255))

    batch_id = f"{time.strftime('%Y%m%d_%H%M%S')}_variants_{safe_slug(prompt, max_len=24)}"
    batch_dir = root / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = batch_dir / "contact_sheet.png"
    sheet.save(sheet_path)

    manifest = {
        "batch_id": batch_id,
        "prompt": prompt,
        "base_seed": int(base_seed),
        "parent_recipe": parent_recipe_id,
        "count": len(variants),
        "contact_sheet": f"/output/{batch_id}/contact_sheet.png",
        "variant_ids": [v["id"] for v in variants],
        "variants": variants,
    }
    (batch_dir / "variants_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
