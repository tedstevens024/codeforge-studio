"""Writes rust/port_tools/fn_inputs/projects_recipe.jsonl: function cases for projects.export_codeforge_recipe.
Record ONLY with `--count 0 --inputs` (rust/RULES.md): the recorder must not generate paths for projects.py.
Run from the repository root: python rust/port_tools/inputs_projects_recipe.py"""
import json
from pathlib import Path

A = {"$path": "rust/state/output/recipe_case"}
manifests = [
    {},
    {"spec": {"category": "model_3d", "filename_slug": "crate"}, "engine": "tiel", "generated_code": "print(1)",
     "rig": {"preset": "weapon"}, "physics": {"physics_type": "rigid"},
     "animations": [{"animation": {"name": "fire"}}, {"animation": None}, {"name": "x"}, {"animation": ""},
                    {"animation": "reload"}, {"animation": 0}, {"animation": [1]}]},
    {"spec": None, "engine": None},
    {"animations": []},
    {"animations": {}},
    {"animations": ""},
    {"animations": None},
    {"animations": 3},
    {"animations": 2.5},
    {"animations": True},
    {"animations": {"a": 1}},
    {"animations": "ab"},
    {"animations": [1]},
    {"animations": [None]},
    {"animations": [[{"animation": 1}]]},
    {"engine": "procedural", "extra": "ignored", "spec": {"ünï": "café — night", "emoji": "👍🏽"}},
    {"generated_code": "x" * 300, "rig": False, "physics": 0},
]
cases = [{"fn": "export_codeforge_recipe", "args": [A, m]} for m in manifests]
for bad in ([], "str", 5, None, 1.5, True):
    cases.append({"fn": "export_codeforge_recipe", "args": [A, bad]})

out = Path("rust/port_tools/fn_inputs/projects_recipe.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8", newline="\n")
print(f"{len(cases)} cases -> {out}")
