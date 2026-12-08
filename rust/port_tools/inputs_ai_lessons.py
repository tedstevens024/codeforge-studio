"""Safe deterministic inputs for generators/ai_lessons.py (strictly under rust/state/)."""
from __future__ import annotations

import json
import os
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
STATE = BASE / "rust" / "state" / "ai_lessons_unit"
OUT = BASE / "rust" / "port_tools" / "fn_inputs" / "ai_lessons.jsonl"


def main() -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    fails = [
        {"category": "model_3d", "error": "NameError: name 'foo' is not defined"},
        {"category": "model_3d", "error": "NameError: name 'foo' is not defined"},
        {"category": "map_copilot", "error": "Gap in the walls: room open"},
        {"category": "map_copilot", "error": "Gap in the walls: room open"},
        {"category": "audio_sfx", "error": "SyntaxError: invalid syntax"},
        {"category": "audio_sfx", "error": "SyntaxError: invalid syntax"},
    ]
    (STATE / "ai_failures.jsonl").write_text("\n".join(json.dumps(f) for f in fails) + "\n", encoding="utf-8")
    cases = [
        {"fn": "distill_lessons", "args": [2, 400]},
        {"fn": "write_lessons", "args": [2]},
        {"fn": "lessons_for_task", "args": ["model_3d"]},
        {"fn": "lessons_for_task", "args": ["map"]},
        {"fn": "lessons_for_task", "args": ["nonexistent"]},
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
