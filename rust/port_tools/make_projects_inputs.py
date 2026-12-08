"""Writes rust/port_tools/inputs/projects.jsonl: HTTP cases for GET/POST /api/projects (generators/projects.py).
Run from the repository root: python rust/port_tools/make_projects_inputs.py"""
import json
from pathlib import Path

H = {"Content-Type": "application/json"}
cases = []


def post(name, body, raw=None):
    cases.append({"name": name, "method": "POST", "path": "/api/projects", "headers": H,
                  "body": raw if raw is not None else json.dumps(body)})


def get(name):
    cases.append({"name": name, "method": "GET", "path": "/api/projects"})


get("p00-get")
post("p01-create", {"project_id": "Zombie Pack", "name": "Zombie Pack"})
get("p02-get-after-create")
post("p03-style-bible", {"project_id": "zombie_pack", "name": "", "style_bible": {
    "enabled": True, "art_style": "gritty PS2", "palette": ["#112233", "#ffeedd"], "notes": "café — night"}})
post("p04-odd-id", {"project_id": "  --My Proj!! 2--  ", "name": "Mine"})
post("p05-empty-id", {"project_id": "!!!", "name": "Symbols only"})
post("p06-unicode-id", {"project_id": "Café Über", "name": "Unicode"})
post("p07-update-default", {"project_id": "default", "name": "Default Renamed", "style_bible": None})
post("p08-missing-name", {"project_id": "x"})
post("p09-wrong-type", {"project_id": 5, "name": "n"})
post("p10-bad-json", None, raw="{\"project_id\": ")
post("p11-style-not-dict", {"project_id": "y", "name": "y", "style_bible": [1, 2]})
get("p12-get-final")

out = Path("rust/port_tools/inputs/projects.jsonl")
out.write_text("".join(json.dumps(c) + "\n" for c in cases), encoding="utf-8", newline="\n")
print(f"{len(cases)} cases -> {out}")
