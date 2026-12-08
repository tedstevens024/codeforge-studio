"""Generate deterministic inputs for generators/level_audit.py."""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "fn_inputs" / "level_audit.jsonl"
OUT.parent.mkdir(parents=True, exist_ok=True)


def main() -> None:
    wall = {"id": "w1", "type": "brush", "shape": "wall", "pos": [0.0, 0.0, 0.0], "scale": [0.4, 3.0, 6.0], "rot": [0, 0, 0]}
    lv = {
        "rooms": [{"id": "r1", "x": 3.0, "z": 0.0, "w": 6.0, "d": 6.0, "floor_y": 0.0}],
        "objects": [wall],
    }
    cases = [
        {"fn": "push_out_of_walls", "args": [lv, {"type": "perk", "pos": [2.0, 0.0, 0.0]}, 1.6]},
        {"fn": "push_out_of_walls", "args": [{"objects": []}, {"type": "perk", "pos": [1.0, 0.0, 2.0]}, 1.6]},
        {"fn": "push_out_of_walls", "args": [lv, {}, 1.6]},
    ]
    OUT.write_text("\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
