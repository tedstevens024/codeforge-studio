"""Safe seeded inputs for rust/luau-compat-rs (all file paths under rust/state/luau_test/)."""
import json
from pathlib import Path

BASE = Path(r"D:\codeforge engine rust version")
TEST_DIR = BASE / "rust" / "state" / "luau_test"
TEST_FILE = TEST_DIR / "sample.lua"


def seed() -> None:
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    TEST_FILE.write_text(
        "local x <const> = 1\nfor i = 1, 5 do\n  if i == 2 then goto skip end\n  local a = math.atan(i, 2)\n  ::skip::\nend\n",
        encoding="utf-8",
    )


def make_cases() -> list[dict]:
    samples = [
        "local x = 1\nreturn x",
        "for i = 1, 10 do\n  if i == 3 then goto cont end\n  print(i)\n  ::cont::\nend\n",
        "local x <const> = 42\nlocal y = math.atan(dy, dx)\nlocal z = math.atan(1.0)\n",
        "local a = 1 & 2\nlocal b = 3 | 4\nlocal c = ~5\nlocal d = 1 << 2\nlocal e = 8 >> 1\n",
        "local f <close> = io.open('x')\nlocal n = math.tointeger(1.5)\nlocal fn = load('return 1')\n",
        "local s = 'goto fake ::fake:: math.atan(1, 2) 1 & 2'\n-- comment: goto bad\nreturn s\n",
        "goto outside\n::outside::\nprint(1)\n",
    ]
    out = []
    for s in samples:
        out.append({"fn": "check", "args": [s]})
        out.append({"fn": "convert", "args": [s]})
    out.append({"fn": "convert_file", "args": [{"$path": str(TEST_FILE)}, False]})
    out.append({"fn": "convert_file", "args": [{"$path": str(TEST_FILE)}, True]})
    return out


if __name__ == "__main__":
    seed()
    out_file = BASE / "rust" / "port_tools" / "fn_inputs" / "luau_compat.jsonl"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(c, ensure_ascii=False) for c in make_cases()]
    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {len(lines)} cases to {out_file}")
