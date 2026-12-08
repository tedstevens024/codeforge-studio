"""Web export: the browser player has every cf.* function the native engine has, and an export is complete.

Plain script (python tests/test_web_export.py). Exports the first workspace that has scenes into a temp folder,
without changing the active workspace.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generators import engine_bridge, workspaces  # noqa: E402

fails = 0


def ok(cond, name, extra=""):
    global fails
    print(("ok - " if cond else "FAIL - ") + name + (f": {extra}" if extra and not cond else ""))
    fails += 0 if cond else 1


# 1. API parity: every native cf function exists in the web player's cf table.
src = (ROOT / "engine" / "src" / "lua_runtime.rs").read_text(encoding="utf-8")
native = set(re.findall(r'(?:push_cmd!|getter!)\("([a-z_0-9]+)"', src)) | set(re.findall(r'cf\.set\("([a-z_0-9]+)"', src))
native |= {"ui", "ui_rect", "ui_text", "ui_image", "ui_button"}
js = (ROOT / "web" / "player" / "cfplayer.js").read_text(encoding="utf-8")
body = js[js.index("const cf = {"):js.index("for (const kind of ['ui'")]
web = set(re.findall(r"^  ([a-z_0-9]+): ", body, re.M)) | {"ui", "ui_rect", "ui_text", "ui_image", "ui_button"}
ok(len(native) > 60, f"found the native cf functions ({len(native)})")
missing = sorted(native - web)
ok(not missing, "every native cf.* function is in the web player", ", ".join(missing))

# 2. The player and the libraries it loads are present (luau-web is vendored, MIT).
for src_rel, _ in engine_bridge.WEB_PLAYER_FILES:
    ok((ROOT / src_rel).is_file(), f"web player file exists: {src_rel}")

# 3. The player parses as a JavaScript module (when node is installed).
node = shutil.which("node")
if node:
    r = subprocess.run([node, "--input-type=module", "--check"], input=js, capture_output=True, text=True, encoding="utf-8")
    ok(r.returncode == 0, "cfplayer.js parses", r.stderr[:400])
    # The Luau side of the bridge (prelude.luau) running in the vendored luau-web.
    r = subprocess.run([node, str(ROOT / "tests" / "web_luau_bridge.mjs"), str(ROOT / "web" / "vendor" / "luau-web" / "index.js"),
                        str(ROOT / "web" / "player" / "prelude.luau")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    ok(r.returncode == 0 and "OK web Luau bridge" in r.stdout, "web Luau bridge (cf calls, tables, require, errors)", (r.stdout + r.stderr)[-600:])

# 4. A real export has the page, game.json, the scene, the scripts and the assets.
reg = workspaces.load_workspaces()
wid = next((w for w in reg["workspaces"] if w != "default" and any((workspaces.get_workspace_paths(w)["scenes"]).glob("*.json"))), None)
if wid:
    paths = workspaces.get_workspace_paths(wid)
    scene = sorted(paths["scenes"].glob("*.json"))[0].name
    tmp = Path(tempfile.mkdtemp(prefix="cf_web_"))
    try:
        active_before = workspaces.load_workspaces().get("active_workspace")
        with workspaces.use_workspace(wid):
            res = engine_bridge.export_web_game(scene, "WebTest", str(tmp))
        ok(workspaces.load_workspaces().get("active_workspace") == active_before, "export does not switch the active workspace")
        g = json.loads((tmp / "game.json").read_text(encoding="utf-8"))
        ok(g["scene"] == f"scenes/{scene}" and (tmp / g["scene"]).is_file(), "game.json names the scene and it was copied")
        ok(all((tmp / "scripts" / s).is_file() for s in g["scripts"]), f"all {len(g['scripts'])} scripts copied")
        ok((tmp / "index.html").is_file() and (tmp / "lib" / "luau-web" / "lib" / "Luau.Web.JSPI.js").is_file()
           and (tmp / "player" / "prelude.luau").is_file(), "page and Luau runtime copied")
        ok((tmp / "PLAY_WEB.bat").is_file() and (tmp / "serve.ps1").is_file(), "local launcher copied")
        ok(not any(".material_backup" in p.parts for p in tmp.rglob("*")), "editor backups are left out")
        ok(isinstance(res.get("warnings"), list), "export reports what the browser build leaves out")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
else:
    print("skip - no workspace with scenes to export")

print(f"\ntest_web_export: {'all passed' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
