"""Adds the request-body edge cases (FastAPI/pydantic/json behaviour) to inputs/core.jsonl.

Run from the repository root: python rust/port_tools/add_body_cases.py
"""
import base64
import json
from pathlib import Path

P = Path(__file__).resolve().parent / "inputs" / "core.jsonl"
rows = [json.loads(line) for line in P.read_text(encoding="utf-8").splitlines() if line.strip()]
rows = [r for r in rows if not r["name"].startswith("x")]
J = "application/json"
extra = [
    ("text/plain", b'{"workspace_id":"x"}'), (J, b'[1,2]'), (J, b'null'), (J, b''), (J, b'  '), (J, b'"str"'),
    (J, b'{"workspace_id":"zz","delete_files":"yes"}'), (J, b'{"workspace_id":"zz","delete_files":"maybe"}'),
    (J, b'{"workspace_id":"zz","delete_files":2}'), (J, b'{"workspace_id":"zz","delete_files":[1]}'),
    (J, b'{"workspace_id":"zz","delete_files":1.0}'), (J, b'{"workspace_id":"zz","delete_files":0.5}'),
    (J, b'{"workspace_id":"zz","delete_files":null}'), (J, b'{"workspace_id":"zz","delete_files":"  TRUE "}'),
    (J, b'{"workspace_id":"zz","delete_files":"OFF"}'), (J, b'\xef\xbb\xbf{"workspace_id":"zz"}'),
    (J, b'{"workspace_id":"\xff"}'), (J, b'{"workspace_id":"zz",}'), (J, b'{"a":1} x'),
    (J, b'{"workspace_id":"zz\\x"}'), (J, b'{"workspace_id":"a\nb"}'), (J, b'{"workspace_id":"a'),
    (J, b'{"workspace_id" "a"}'), (J, b'{"workspace_id":tru}'), (J, b'{"workspace_id":"\\u12"}'),
    (J, b'{"workspace_id": NaN}'), (J, b'{"workspace_id":"zz","x":NaN}'), (J, b'{"workspace_id":"\\ud800"}'),
    ("application/vnd.api+json", b'{"workspace_id":"zz"}'),
    ("application/json; charset=utf-8", b'{"workspace_id":"zz","extra":1}'),
    ("APPLICATION/JSON", b'{"workspace_id":"zz"}'), ("multipart/form-data", b'{"workspace_id":"zz"}'),
    (J, b'{"workspace_id":5,"delete_files":"maybe"}'), (J, b'{}'), (J, '{"workspace_id":"é—"}'.encode()),
]
for i, (ct, b) in enumerate(extra):
    rows.append({"name": f"x{i:02d}-remove-body", "method": "POST", "path": "/api/workspaces/remove",
                 "headers": {"Content-Type": ct}, "body_base64": base64.b64encode(b).decode()})
rows.append({"name": "x90-create-ctrl", "method": "POST", "path": "/api/workspaces/create", "headers": {"Content-Type": J},
             "body": '{"name":"\\u00e9\\u0000x","description":"  d  "}'})
rows.append({"name": "x91-noctype", "method": "POST", "path": "/api/workspaces/select", "body": '{"workspace_id":"demo"}'})
rows.append({"name": "x92-list", "method": "GET", "path": "/api/workspaces"})
with open(P, "w", encoding="utf-8", newline="\n") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(len(rows), "inputs")
