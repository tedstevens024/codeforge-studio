"""Route-by-route parity audit: server.py vs the Rust front door (rust/app).

Compares every HTTP route server.py serves against the routes the Rust app answers natively
(web_static.rs + core_reads.rs + units/mod.rs). Everything else must be covered by the
router-level `.fallback(original::proxy)` AND listed in the generated py_routes.rs table
(otherwise the auth middleware 404s it before it can be proxied).

Run from the repository root:  python rust/port_tools/audit_route_parity.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def server_routes() -> tuple[set[str], set[str]]:
    src = (REPO / "server.py").read_text(encoding="utf-8")
    routes = set(re.findall(r'^@app\.(?:get|post|put|delete|patch)\(\s*"([^"]+)"', src, re.M))
    mounts = set(re.findall(r'^\s*app\.mount\(\s*"([^"]+)"', src, re.M))
    return routes, mounts


def rust_native_routes() -> set[str]:
    native: set[str] = set()
    for rel in ("rust/app/src/web_static.rs", "rust/app/src/core_reads.rs", "rust/app/src/units/mod.rs"):
        text = (REPO / rel).read_text(encoding="utf-8")
        native.update(re.findall(r'\.route\(\s*"([^"]+)"', text))
    return native


def generated_table() -> tuple[set[str], set[str]]:
    text = (REPO / "rust/app/src/py_routes.rs").read_text(encoding="utf-8")
    routes = set(re.findall(r'"([^"]+)",', text.split("MOUNTS")[0]))
    mounts = set(re.findall(r'"([^"]+)",', text.split("MOUNTS")[1]))
    return routes, mounts


def main() -> int:
    routes, mounts = server_routes()
    native = rust_native_routes()
    table_routes, table_mounts = generated_table()

    stale_table = routes - table_routes
    not_native = sorted(routes - native)
    ok = True
    print(f"server.py: {len(routes)} routes + {len(mounts)} mounts")
    print(f"rust native handlers: {len(native & routes)} routes")
    print(f"py_routes.rs table: {len(table_routes)} routes + {len(table_mounts)} mounts")
    if stale_table:
        ok = False
        print("STALE py_routes.rs (would 404 under the Rust front door):")
        for r in sorted(stale_table):
            print(f"  - {r}   -> run: python rust/port_tools/gen_py_routes.py")
    missing_native_info = len(not_native)
    print(f"proxied to the Python server (router fallback): {missing_native_info} routes")
    print("mounts covered natively:",
          sorted(m for m in mounts if m in {"/output", "/static"} & native) or "see web_static.rs")
    if table_mounts != mounts:
        ok = False
        print(f"STALE mounts in py_routes.rs: server={sorted(mounts)} table={sorted(table_mounts)}")
    print("PARITY TABLE OK" if ok else "PARITY TABLE STALE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())