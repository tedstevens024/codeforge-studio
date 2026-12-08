"""Record ONE function of a unit with hand-written inputs, safely, and merge the result into cases.jsonl.

rust-anything record has no per-function filter and generates inputs for every export (for projects.py that once wrote
C:\\history). This trims the crate's export list to the named function while recording (restored afterwards), passes
--count 0 so only the given inputs run, and then replaces that function's old cases in cases.jsonl with the new ones.

Usage (repository root, after `source rust/port_tools/env.sh`):
  python rust/port_tools/record_only.py rust/projects-rs export_codeforge_recipe rust/port_tools/fn_inputs/projects_recipe.jsonl [--pin-clock]
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

crate, fn, inputs = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
extra = sys.argv[4:]
cfg = crate / "rust-anything.json"
cases = crate / "cases.jsonl"
cfg_backup = cfg.read_text(encoding="utf-8")
old_cases = cases.read_text(encoding="utf-8") if cases.exists() else ""
d = json.loads(cfg_backup)
if not any(e["name"] == fn for e in d["exports"]):
    sys.exit(f"{fn} is not an export of {crate}")
for line in Path(inputs).read_text(encoding="utf-8").splitlines():
    if line.strip() and json.loads(line).get("fn") != fn:
        sys.exit(f"input for another function: {line[:80]}")
d["exports"] = [e for e in d["exports"] if e["name"] == fn]
try:
    cfg.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    subprocess.run([sys.executable, "rust/port_tools/reset_state.py"], check=True)
    r = subprocess.run(["rust-anything", "record", str(crate), "--count", "0", "--inputs", inputs, "--messages", *extra])
    if r.returncode != 0:
        raise SystemExit(f"record failed ({r.returncode})")
    new = [l for l in cases.read_text(encoding="utf-8").splitlines() if l.strip()]
    stray = [l for l in new if json.loads(l).get("fn") != fn]
    if stray:
        raise SystemExit(f"record produced cases for other functions ({len(stray)}); not merging")
    kept = [l for l in old_cases.splitlines() if l.strip() and json.loads(l).get("fn") != fn]
    cases.write_text("\n".join(kept + new) + "\n", encoding="utf-8", newline="\n")
    print(f"merged: {len(kept)} other cases + {len(new)} new {fn} cases")
except BaseException:
    cases.write_text(old_cases, encoding="utf-8", newline="\n")
    raise
finally:
    cfg.write_text(cfg_backup, encoding="utf-8", newline="\n")
    subprocess.run([sys.executable, "rust/port_tools/reset_state.py"], check=False)
