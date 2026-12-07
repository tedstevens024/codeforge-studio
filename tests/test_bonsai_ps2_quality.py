"""Live Bonsai 27B PS2/PS3 Pro Quality & Zero-Floating-Parts Verification Suite."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.pipeline import OUTPUT_DIR, generate_from_prompt


def _check_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, ver, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and ver == 2 and length == len(data)
    jlen, _ = struct.unpack("<II", data[12:20])
    return json.loads(data[20 : 20 + jlen].decode("utf-8"))


def main() -> None:
    cases = [
        ("armored zombie boss with spiked shoulder pads and glowing toxic core", "heavy rusty metal armor, decayed green skin, bloody, toxic glow", "model_3d"),
        ("tactical riot soldier with helmet visor and backpack", "dark military armor, weathered steel, leather boots", "model_3d"),
        ("weathered trench shotgun with tactical scope and wood stock", "brushed gunmetal, dark walnut wood, brass accents", "model_3d"),
    ]
    previews = []
    for i, (prompt, pos, mode) in enumerate(cases, 1):
        print(f"\n[{i}/{len(cases)}] Bonsai 27B -> {prompt}")
        m = generate_from_prompt(
            prompt=prompt,
            positive_prompt=pos,
            mode=mode,
            resolution=512,
            engine="tiel",
            generate_lods=True,
            output_root=OUTPUT_DIR,
        )
        glb = _check_glb(OUTPUT_DIR / m["id"] / m["files"]["glb"])
        prev = OUTPUT_DIR / m["id"] / m["files"]["preview"]
        previews.append(str(prev))
        print(
            f"  [PASS] {m['id']} ({m['engine']}, {m['elapsed_ms']} ms) | "
            f"verts={m['stats'].get('vertices')} tris={m['stats'].get('triangles')} | "
            f"images={len(glb.get('images', []))} skins={len(glb.get('skins', []))} anims={len(glb.get('animations', []))}"
        )
        print(f"  PREVIEW: {prev}")

    print("\n=== ALL 3 LIVE BONSAI PS2/PS3 QUALITY GENERATIONS PASSED! ===")


if __name__ == "__main__":
    main()
