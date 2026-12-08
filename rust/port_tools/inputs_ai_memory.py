"""Safe deterministic inputs for generators/ai_memory.py (strictly under rust/state/)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
STATE = BASE / "rust" / "state" / "ai_memory_unit"
OUT = BASE / "rust" / "port_tools" / "fn_inputs" / "ai_memory.jsonl"


def main() -> None:
    if STATE.exists():
        shutil.rmtree(STATE)
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "ai_failures.jsonl").write_text(
        json.dumps({"category": "model_3d", "error": "SyntaxError: bad"}) + "\n",
        encoding="utf-8",
    )
    sample_code = "from PIL import Image\nimg = Image.new('RGBA', (64, 64))\nout_image = img\n"
    cases = [
        {"fn": "get_slot_queue_stats", "args": []},
        {"fn": "record_ai_win", "args": ["sprite_2d", "pixel sword", "too short", "ai", 1.0]},
        {"fn": "record_ai_win", "args": ["sprite_2d", "pixel sword", sample_code, "ai", 0.95]},
        {"fn": "retrieve_few_shot", "args": ["sprite_2d", "iron pixel sword", 1, 900]},
        {"fn": "list_ai_wins", "args": [10]},
        {"fn": "repair_2d_ai_code", "args": ["```python\nimg = Image.new('RGBA', (32, 32))\nx = ImageFilter.MinFilter(4, 4)\n```"]},
        {"fn": "list_ai_failures", "args": [10]},
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
