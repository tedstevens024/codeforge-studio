"""CodeForge Unified Engine Bridge (Python Workshop <-> Rust/Bevy/Rapier3D/Luau/WGSL Runtime).

Connects CodeForge Studio Pro (Asset Library, Map Maker, Local AI Copilot) to the native
Rust game engine in `engine/`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .gpu_queue import gpu_slot
from .security import get_output_dir, safe_asset_id, safe_resolve_under

BASE_DIR = Path(__file__).resolve().parent.parent
ENGINE_DIR = BASE_DIR / "engine"
SCENES_DIR = ENGINE_DIR / "scenes"
SCRIPTS_DIR = ENGINE_DIR / "scripts"
SHADERS_DIR = ENGINE_DIR / "assets" / "shaders"
MODELS_DIR = ENGINE_DIR / "assets" / "models"
PREFABS_DIR = ENGINE_DIR / "prefabs"

_RUNNING_PROC: Optional[subprocess.Popen] = None


def _safe_name(name: str, default: str = "untitled") -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\-.]", "_", (name or "").strip())
    clean = clean.lstrip(".")
    return clean or default


def _active_paths() -> Dict[str, Path]:
    from .workspaces import get_workspace_paths
    return get_workspace_paths()


def _ensure_dirs() -> None:
    p = _active_paths()
    for d in (p["scenes"], p["scripts"], p["shaders"], p["prefabs"], MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)


ENGINE_BIN_ENV = "CODEFORGE_ENGINE_BIN"


def engine_binary_name() -> str:
    """File name of the native engine binary on this platform."""
    return "codeforge_engine.exe" if os.name == "nt" else "codeforge_engine"


def _engine_bin_override() -> str:
    return (os.environ.get(ENGINE_BIN_ENV) or "").strip().strip('"').strip("'")


def _prebuilt_engine_candidates() -> List[Path]:
    """Prebuilt binaries that need no Rust toolchain, in priority order.

    `CODEFORGE_ENGINE_BIN` (a file, or the folder holding the binary) wins, then binaries dropped
    straight into `engine/` (where a GitHub Release archive is extracted), `engine/bin/` and
    `engine/prebuilt/`.
    """
    name = engine_binary_name()
    out: List[Path] = []
    override = _engine_bin_override()
    if override:
        p = Path(override).expanduser()
        out.append(p / name if p.is_dir() else p)
    out.extend([ENGINE_DIR / name, ENGINE_DIR / "bin" / name, ENGINE_DIR / "prebuilt" / name])
    return out


def _engine_binary_missing_message() -> str:
    """Actionable error shown when no prebuilt or compiled engine binary exists."""
    name = engine_binary_name()
    override = _engine_bin_override()
    hint = f" ({ENGINE_BIN_ENV}={override} does not point to a file)" if override else ""
    return (
        f"Native engine binary not found{hint}. Download a prebuilt {name} from the GitHub Releases page "
        "and place it in engine/, set CODEFORGE_ENGINE_BIN to its path, or install Rust and run "
        "`cargo build --release` in engine/."
    )


def get_engine_binary() -> Optional[Path]:
    """Locate the native engine binary without requiring Rust to be installed.

    Prebuilt binaries win over local Cargo output, so exporting or launching a game works on machines
    that never had rustup/cargo. When only `engine/target/` exists, the release build is used unless a
    newer debug build exists (so a fresh `cargo build` is never hidden behind a stale release binary).
    """
    for p in _prebuilt_engine_candidates():
        if p.is_file():
            return p
    name = engine_binary_name()
    found = [ENGINE_DIR / "target" / prof / name for prof in ("release", "debug")]
    found = [p for p in found if p.exists()]
    if not found:
        return None
    if len(found) == 2 and found[1].stat().st_mtime > found[0].stat().st_mtime + 60:
        return found[1]
    return found[0]


def engine_status() -> Dict[str, Any]:
    _ensure_dirs()
    exe = get_engine_binary()
    rustc = shutil.which("rustc")
    cargo = shutil.which("cargo")
    running = bool(_RUNNING_PROC is not None and _RUNNING_PROC.poll() is None)
    return {
        "engine_dir": str(ENGINE_DIR),
        "rustc_available": bool(rustc),
        "cargo_available": bool(cargo),
        "binary_built": bool(exe),
        "binary_path": str(exe) if exe else None,
        "running": running,
        "stack": {
            "muscle_ecs": "Rust + Bevy 0.20.1",
            "physics": "Rapier3D (bevy_rapier3d 0.37.0)",
            "rules_scripting": "Luau (mlua 0.12 luau feature, hot-reload; luau-web in the browser build)",
            "shaders": "WGSL (wgpu + naga 31.0.1 validator)",
            "workshop_ai": "Python + CodeForge Studio Pro + Blender 5.2",
        },
        "scenes": list_scenes(),
        "lua_scripts": list_lua_scripts(),
        "wgsl_shaders": list_wgsl_shaders(),
    }


# ---------- Scenes (Fyrox / Bevy JSON Scene Graph) ----------
def list_scenes() -> List[str]:
    _ensure_dirs()
    return sorted(p.name for p in _active_paths()["scenes"].glob("*.json"))


def load_scene(name: str) -> Dict[str, Any]:
    _ensure_dirs()
    fn = _safe_name(name, "default_scene.json")
    if not fn.endswith(".json"):
        fn += ".json"
    p = safe_resolve_under(_active_paths()["scenes"], fn)
    if not p.exists():
        raise FileNotFoundError(f"Scene not found: {fn}")
    return json.loads(p.read_text(encoding="utf-8"))


def save_scene(name: str, data: Dict[str, Any]) -> Dict[str, Any]:
    _ensure_dirs()
    fn = _safe_name(name, "default_scene.json")
    if not fn.endswith(".json"):
        fn += ".json"
    p = safe_resolve_under(_active_paths()["scenes"], fn)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return {"ok": True, "file": fn, "entities": len(data.get("entities") or [])}


def add_asset_to_scene(
    scene_name: str,
    asset_id: str,
    position: Optional[List[float]] = None,
    physics: str = "dynamic",
    output_root: Optional[Path] = None,
) -> Dict[str, Any]:
    _ensure_dirs()
    root = Path(output_root) if output_root else get_output_dir()
    aid = safe_asset_id(asset_id)
    adir = safe_resolve_under(root, aid)
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise FileNotFoundError(f"Asset not found: {aid}")
    manifest = json.loads(rec_p.read_text(encoding="utf-8"))
    files = manifest.get("files") or {}
    glb_rel = files.get("animated_glb") or files.get("glb")
    if not glb_rel:
        raise ValueError(f"Asset {aid} has no 3D GLB file.")
    src_glb = adir / glb_rel
    if not src_glb.exists():
        raise FileNotFoundError(f"GLB missing: {src_glb}")

    dst_name = f"{aid}.glb"
    shutil.copy2(src_glb, MODELS_DIR / dst_name)

    scene = load_scene(scene_name)
    ent = {
        "name": f"asset_{aid[-8:]}",
        "kind": "glb",
        "glb_path": f"models/{dst_name}",
        "position": position or [0.0, 2.0, -3.5],
        "rotation": [0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "color": [1.0, 1.0, 1.0, 1.0],
        "physics": physics,
        "mass": 8.0,
    }
    # Studio LODs (📐 LODs + Col / generate_lods): static models swap to them by distance. Animated models keep one mesh.
    if not files.get("animated_glb"):
        lods = []
        for key, dist in (("lod1", 25.0), ("lod2", 60.0)):
            rel = files.get(key)
            if rel and (adir / rel).exists():
                lod_name = f"{aid}_{key}.glb"
                shutil.copy2(adir / rel, MODELS_DIR / lod_name)
                lods.append({"model": f"models/{lod_name}", "dist": dist})
        if lods:
            ent["lods"] = lods
    scene.setdefault("entities", []).append(ent)
    save_scene(scene_name, scene)
    return {"ok": True, "entity": ent, "scene": scene}


def import_map_maker_level(level_name: str) -> Dict[str, Any]:
    """Convert a CodeForge Map Maker level JSON into a playable Rust/Bevy/Rapier3D scene."""
    _ensure_dirs()
    levels_dir = Path(os.environ.get("CODEFORGE_LEVELS_DIR") or (BASE_DIR / "levels"))
    fn = _safe_name(level_name)
    if not fn.endswith(".json"):
        fn += ".json"
    lv_path = safe_resolve_under(levels_dir, fn)
    if not lv_path.exists():
        raise FileNotFoundError(f"Map Maker level not found: {fn}")
    lv = json.loads(lv_path.read_text(encoding="utf-8"))

    entities: List[Dict[str, Any]] = []
    settings = lv.get("settings") or {}
    gsize = float(settings.get("ground_size") or 40.0)
    entities.append({
        "name": "map_ground",
        "kind": "box",
        "position": [0.0, -0.5, 0.0],
        "rotation": [0.0, 0.0, 0.0],
        "scale": [gsize, 1.0, gsize],
        "color": [0.18, 0.2, 0.22, 1.0],
        "physics": "static",
        "shader": "standard",
    })

    for idx, b in enumerate(lv.get("brushes") or []):
        pos = b.get("pos") or [0.0, 0.0, 0.0]
        sz = b.get("size") or [1.0, 1.0, 1.0]
        col = _hex_to_rgba(b.get("color") or "#5a6068")
        entities.append({
            "name": b.get("id") or f"brush_{idx}",
            "kind": "box",
            "position": [float(pos[0]), float(pos[1]) + float(sz[1]) * 0.5, float(pos[2])],
            "rotation": [0.0, float(b.get("rot") or 0.0), 0.0],
            "scale": [max(0.1, float(sz[0])), max(0.1, float(sz[1])), max(0.1, float(sz[2]))],
            "color": col,
            "physics": "static",
            "shader": "standard",
        })

    for idx, it in enumerate(lv.get("items") or []):
        pos = it.get("pos") or [0.0, 1.0, 0.0]
        t = str(it.get("type") or "")
        if t == "player_spawn":
            entities.append({
                "name": "player_spawn",
                "kind": "player",
                "position": [float(pos[0]), float(pos[1]) + 1.6, float(pos[2])],
                "rotation": [0.0, float(it.get("rot") or 0.0), 0.0],
                "scale": [1.0, 1.0, 1.0],
                "physics": "character",
            })
        elif t == "lamp":
            entities.append({
                "name": it.get("id") or f"lamp_{idx}",
                "kind": "point_light",
                "position": [float(pos[0]), float(pos[1]) + 2.4, float(pos[2])],
                "rotation": [0.0, 0.0, 0.0],
                "scale": [1.0, 1.0, 1.0],
                "color": _hex_to_rgba(it.get("color") or "#ffdca8"),
                "physics": "none",
            })

    if not any(e["kind"] == "player" for e in entities):
        entities.append({
            "name": "player_spawn",
            "kind": "player",
            "position": [0.0, 1.8, 6.0],
            "rotation": [0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
            "physics": "character",
        })

    out_name = f"map_{lv_path.stem}.json"
    scene_data = {
        "name": f"Map: {lv.get('name') or lv_path.stem}",
        "version": 1,
        "gravity": [0.0, -9.81, 0.0],
        "ambient_light": float(settings.get("ambient") or 0.45),
        "sky_color": _hex_to_rgba(settings.get("sky_top") or "#101828")[:3],
        "lua_scripts": ["scripts/game_rules.lua"],
        "wgsl_shader": "shaders/codeforge_custom.wgsl",
        "entities": entities,
    }
    save_scene(out_name, scene_data)
    return {"ok": True, "scene_file": out_name, "entity_count": len(entities), "scene": scene_data}


def _hex_to_rgba(h: str) -> List[float]:
    s = (h or "#808080").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return [0.5, 0.5, 0.5, 1.0]
    try:
        return [int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0]
    except ValueError:
        return [0.5, 0.5, 0.5, 1.0]


# ---------- Luau Scripts (The Rules & Mechanics) ----------
def list_lua_scripts() -> List[str]:
    _ensure_dirs()
    root = _active_paths()["scripts"]
    return sorted(p.relative_to(root).as_posix() for p in [*root.rglob("*.lua"), *root.rglob("*.luau")])


def read_lua_script(name: str) -> str:
    fn = _lua_rel_name(name)
    p = safe_resolve_under(_active_paths()["scripts"], fn)
    if not p.exists():
        raise FileNotFoundError(f"Luau script not found: {fn}")
    return p.read_text(encoding="utf-8")


def _lua_rel_name(name: str) -> str:
    """'game/weapons' or 'game.weapons.lua' -> 'game/weapons.lua' (sub-folders allowed for require).
    A name ending in .luau keeps .luau; anything else is saved as .lua (both run as Luau)."""
    raw = (name or "").strip().replace("\\", "/")
    # The scene lists scripts as "scripts/x.lua" and the AI often copies that; scripts already live in scripts/.
    while raw.startswith("./"):
        raw = raw[2:]
    if raw.lower().startswith("scripts/"):
        raw = raw[8:]
    ext = ".lua"
    if raw.endswith(".luau"):
        raw, ext = raw[:-5], ".luau"
    elif raw.endswith(".lua"):
        raw = raw[:-4]
    if "/" not in raw and raw.count(".") >= 1:
        raw = raw.replace(".", "/")
    parts = [_safe_name(seg, "") for seg in raw.split("/") if seg.strip() and seg.strip() != ".."]
    parts = [x for x in parts if x]
    return ("/".join(parts) or "game_rules") + ext


def save_lua_script(name: str, code: str, only_if_valid: bool = False) -> Dict[str, Any]:
    """Save a script. only_if_valid (used for AI writes) keeps the existing file when the new code does not
    compile, so one broken reply never replaces a working module.
    Lua 5.4 habits are converted to Luau first (goto continue, <const>, math.atan(y, x)); what cannot be converted
    is returned in luau_problems."""
    from .luau_compat import convert as _luau_convert

    _ensure_dirs()
    fn = _lua_rel_name(name)
    p = safe_resolve_under(_active_paths()["scripts"], fn)
    try:
        code, luau_changes, luau_problems = _luau_convert(code)
    except Exception:
        luau_changes, luau_problems = [], []
    val = validate_lua_code(code)
    if luau_changes or luau_problems:
        val = dict(val)
        val["luau_changes"] = luau_changes
        val["luau_problems"] = luau_problems
    if only_if_valid and not val.get("ok", True):
        return {"ok": False, "file": fn, "validation": val, "saved": False,
                "luau_changes": luau_changes, "luau_problems": luau_problems, "code": code}
    backup = _backup_lua(p, fn)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")
    return {"ok": True, "file": fn, "validation": val, "saved": True, "backup": backup,
            "luau_changes": luau_changes, "luau_problems": luau_problems, "code": code}


LUA_HISTORY_KEEP = 12


def _backup_lua(p: Path, fn: str) -> str:
    """Copy the file about to be overwritten to <workspace>/script_history/ (outside scripts/, so it is never
    exported or required). Keeps the last LUA_HISTORY_KEEP copies of each script."""
    if not p.exists():
        return ""
    try:
        hist = _active_paths()["scripts"].parent / "script_history"
        hist.mkdir(parents=True, exist_ok=True)
        stem = fn.rsplit(".", 1)[0].replace("/", "__")
        dest = hist / f"{stem}.{time.strftime('%Y%m%d-%H%M%S')}.lua"
        n = 1
        while dest.exists():
            dest = hist / f"{stem}.{time.strftime('%Y%m%d-%H%M%S')}-{n}.lua"
            n += 1
        dest.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        old = sorted(hist.glob(f"{stem}.*.lua"))
        for f in old[:-LUA_HISTORY_KEEP]:
            f.unlink(missing_ok=True)
        return dest.name
    except Exception:
        return ""


def _find_block(text: str, find: str) -> List[Tuple[int, int]]:
    """Where `find` occurs in text: exact matches, else matches that ignore each line's indentation
    (models often get the indent wrong when they copy a line)."""
    spans = [(m.start(), m.end()) for m in re.finditer(re.escape(find), text)]
    if spans:
        return spans
    lines = [ln.strip() for ln in find.strip("\n").split("\n")]
    if not any(lines):
        return []
    pat = r"[ \t]*" + r"[ \t]*\r?\n[ \t]*".join(re.escape(ln) for ln in lines) + r"[ \t]*"
    spans = [(m.start(), m.end()) for m in re.finditer(pat, text)]
    if spans:
        return spans

    # Last try: ignore spacing inside lines too (`x=1` finds `x = 1`), still token for token.
    def loose(ln: str) -> str:
        toks = [t for t in re.split(r"(\s+|[=,(){}\[\]+\-*/<>~.:;#])", ln) if t and not t.isspace()]
        out = ""
        for i, t in enumerate(toks):
            if i:
                # two words (`local x`) keep at least one space between them; next to punctuation spacing is free
                both_words = re.match(r"\w", toks[i - 1][-1]) and re.match(r"\w", t[0])
                out += r"[ \t]+" if both_words else r"[ \t]*"
            out += re.escape(t)
        return out

    pat = r"[ \t]*" + r"[ \t]*\r?\n[ \t]*".join(loose(ln) for ln in lines) + r"[ \t]*"
    return [(m.start(), m.end()) for m in re.finditer(pat, text)]


def edit_lua_script(name: str, edits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Change part of a script: each edit {find, replace} must match exactly one place. Nothing is saved unless every
    edit applies and the result compiles, so a bad edit never breaks a working file."""
    fn = _lua_rel_name(name)
    text = read_lua_script(fn)
    applied = []
    for i, e in enumerate(edits or [], 1):
        find = str(e.get("find") or e.get("old") or e.get("search") or "")
        repl = str(e.get("replace") if e.get("replace") is not None else (e.get("new") or ""))
        if not find.strip():
            return {"ok": False, "file": fn, "error": f"edit {i}: 'find' is empty"}
        spans = _find_block(text, find)
        if not spans:
            okd = f" (edits 1-{i - 1} were fine)" if i > 1 else ""
            return {"ok": False, "file": fn, "error": f"edit {i}: text not found in {fn}: {find.strip()[:120]!r}{okd}. "
                    "A find must be the CURRENT text (copy it from engine_read_lua), not the new text. Send all edits again."}
        if len(spans) > 1:
            where = ", ".join(str(text.count("\n", 0, a) + 1) for a, _ in spans)
            okd = f" (edits 1-{i - 1} were fine)" if i > 1 else ""
            return {"ok": False, "file": fn, "error": f"edit {i}: text found {len(spans)} times in {fn} (lines {where}){okd}. "
                    "Make that find unique by adding the line above it (for example the function header), then send all edits again."}
        a, b = spans[0]
        if find != text[a:b]:
            # Indentation-tolerant match: keep the file's indent on the first line.
            indent = re.match(r"[ \t]*", text[a:b]).group(0)
            repl = indent + repl.lstrip(" \t")
        text = text[:a] + repl + text[b:]
        applied.append(find.strip().split("\n")[0][:60])
    res = save_lua_script(fn, text, only_if_valid=True)
    if not res.get("ok"):
        return {"ok": False, "file": fn, "validation": res.get("validation"), "code": text,
                "error": "the edited file does not compile, nothing was saved"}
    res["applied"] = applied
    res["code"] = res.get("code") or text
    return res


def validate_lua_code(code: str) -> Dict[str, Any]:
    exe = get_engine_binary()
    if not exe:
        return {"ok": True, "skipped": True, "message": "Engine binary not built yet; build to run the Luau compiler check."}
    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False, encoding="utf-8") as tf:
        tf.write(code)
        tmp = Path(tf.name)
    try:
        r = subprocess.run([str(exe), "--validate-lua", str(tmp)], capture_output=True, text=True, timeout=15)
        out = (r.stdout or "").strip().splitlines()
        return json.loads(out[-1]) if out else {"ok": r.returncode == 0, "error": r.stderr.strip()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        tmp.unlink(missing_ok=True)


# ---------- WGSL Shaders (Graphics Shaders) ----------
def list_wgsl_shaders() -> List[str]:
    _ensure_dirs()
    return sorted(p.name for p in _active_paths()["shaders"].glob("*.wgsl"))


def read_wgsl_shader(name: str) -> str:
    fn = _safe_name(name, "codeforge_custom.wgsl")
    if not fn.endswith(".wgsl"):
        fn += ".wgsl"
    p = safe_resolve_under(_active_paths()["shaders"], fn)
    if not p.exists():
        raise FileNotFoundError(f"WGSL shader not found: {fn}")
    return p.read_text(encoding="utf-8")


def save_wgsl_shader(name: str, code: str) -> Dict[str, Any]:
    _ensure_dirs()
    fn = _safe_name(name, "codeforge_custom.wgsl")
    if not fn.endswith(".wgsl"):
        fn += ".wgsl"
    p = safe_resolve_under(_active_paths()["shaders"], fn)
    p.write_text(code, encoding="utf-8")
    # The engine loads shaders from <project>/assets/shaders, so mirror workspace shaders there.
    ap = _active_paths()
    if ap["root"].resolve() != BASE_DIR.resolve():
        mirror = ap["assets"] / "shaders"
        mirror.mkdir(parents=True, exist_ok=True)
        (mirror / fn).write_text(code, encoding="utf-8")
    # Standalone WGSL files (without Bevy #import) can be validated directly by naga
    val = validate_wgsl_code(code) if "#import" not in code else {"ok": True, "bevy_shader": True}
    return {"ok": True, "file": fn, "validation": val}


def validate_wgsl_code(code: str) -> Dict[str, Any]:
    if "#import" in code:
        return {"ok": True, "bevy_shader": True, "message": "Bevy WGSL shader (#import resolved at runtime by Bevy)."}
    exe = get_engine_binary()
    if not exe:
        return {"ok": True, "skipped": True, "message": "Engine binary not built yet; build to run naga WGSL validation."}
    with tempfile.NamedTemporaryFile("w", suffix=".wgsl", delete=False, encoding="utf-8") as tf:
        tf.write(code)
        tmp = Path(tf.name)
    try:
        r = subprocess.run([str(exe), "--validate-wgsl", str(tmp)], capture_output=True, text=True, timeout=15)
        out = (r.stdout or "").strip().splitlines()
        return json.loads(out[-1]) if out else {"ok": r.returncode == 0, "error": r.stderr.strip()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        tmp.unlink(missing_ok=True)


# ---------- AI Script & Shader Generation (Python Workshop) ----------
def _load_engine_skill() -> str:
    p = BASE_DIR / "skills" / "unified_engine.md"
    try:
        return p.read_text(encoding="utf-8")[:16000] if p.exists() else ""
    except Exception:
        return ""


def ai_generate_lua(prompt: str) -> str:
    from .local_ai import chat_completion

    sys_p = (
        "You are an expert Luau gameplay programmer for the CodeForge Engine (Rust + Bevy 0.20 + Rapier3D; scripts run in Luau,\n"
        "Roblox's Lua dialect, both natively and in the browser build). Use ONLY the cf.* API in this manual.\n"
        "Implement on_start() and on_update(dt) in a main script, or end a module with return M.\n"
        "Luau rules: no goto (use `continue`), no <const>/<close>, no & | ~ << >> (use bit32.*), no load(), no math.tointeger;\n"
        "use math.atan2(y, x) for angles (math.atan takes ONE argument in Luau). Type annotations, `+=`, `if a then b else c`\n"
        "expressions and `string interpolation {x}` with backticks are allowed.\n"
        "Return ONLY valid Luau inside a single ```lua ... ``` block.\n\n"
        + _load_engine_skill()
    )
    reply = chat_completion(sys_p, f"Write a Luau gameplay script for: {prompt}", temperature=0.25, timeout=240.0)
    m = re.search(r"```(?:luau|lua)?\s*(.*?)```", reply, flags=re.DOTALL | re.IGNORECASE)
    return (m.group(1) if m else reply).strip()


def _repair_wgsl_rust_if(code: str) -> str:
    """Auto-fix common LLM mistake: Rust-style `let x = if cond { a } else { b };` -> WGSL `let x = select(b, a, cond);`."""
    return re.sub(
        r"\blet\s+(\w+)\s*=\s*if\s+([^{;\n]+?)\s*\{\s*([^};\n]+?)\s*\}\s*else\s*\{\s*([^};\n]+?)\s*\}\s*;",
        r"let \1 = select(\4, \3, \2);",
        code,
    )


def ai_generate_wgsl(prompt: str) -> str:
    from .local_ai import chat_completion

    sys_p = (
        "You are an expert WGSL fragment shader programmer for CodeForge Engine (wgpu 30 / naga 31).\n"
        "Use 16-byte aligned uniforms:\n"
        "`struct Uniforms { time: f32, intensity: f32, _p0: f32, _p1: f32, color: vec4<f32> };`\n"
        "`@group(0) @binding(0) var<uniform> u: Uniforms;`\n"
        "`@fragment fn fs_main(@location(0) uv: vec2<f32>, @location(1) normal: vec3<f32>) -> @location(0) vec4<f32>`\n"
        "IMPORTANT WGSL rule: `if` is a statement, NOT an expression. Never write `let x = if cond { a } else { b };` — use `select(b, a, cond)` or `var x = b; if (cond) { x = a; }`.\n"
        "Return ONLY valid WGSL inside a single ```wgsl ... ``` block."
    )
    reply = chat_completion(sys_p, f"Write a WGSL shader for: {prompt}", temperature=0.25, timeout=240.0)
    m = re.search(r"```(?:wgsl)?\s*(.*?)```", reply, flags=re.DOTALL | re.IGNORECASE)
    return _repair_wgsl_rust_if((m.group(1) if m else reply).strip())


# ---------- Native Engine Build, Headless Verification & Launch ----------
def run_headless_check(scene_name: str = "default_scene.json") -> Dict[str, Any]:
    exe = get_engine_binary()
    if not exe:
        return {"ok": False, "error": "CodeForge Engine binary not built yet."}
    sp = safe_resolve_under(_active_paths()["scenes"], _safe_name(scene_name, "default_scene.json"))
    with gpu_slot("Engine headless test"):
        r = subprocess.run([str(exe), "--scene", str(sp), "--headless-test"], capture_output=True, text=True, timeout=60, cwd=str(ENGINE_DIR))
    lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
    if lines:
        return json.loads(lines[-1])
    return {"ok": r.returncode == 0, "stdout": r.stdout, "stderr": r.stderr}


def _scene_path(scene_name: str) -> Path:
    fn = _safe_name(scene_name, "default_scene.json")
    if not fn.endswith(".json"):
        fn += ".json"
    sp = safe_resolve_under(_active_paths()["scenes"], fn)
    if not sp.exists():
        raise FileNotFoundError(f"Scene not found in the active workspace: {fn}. Scenes that exist: {', '.join(list_scenes()) or 'none'}. Use one of these exact names (do NOT write a new scene to work around this).")
    return sp


def guess_main_scene() -> Optional[str]:
    """The scene the AI is most likely working on: the newest scene file that runs Lua scripts."""
    best = None
    for p in sorted(_active_paths()["scenes"].glob("*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("lua_scripts"):
                return p.name
        except Exception:
            continue
        best = best or p.name
    return best


def _last_json(stdout: str) -> Optional[Dict[str, Any]]:
    for ln in reversed((stdout or "").splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except Exception:
                continue
    return None


def run_lua_smoke(
    scene_name: str = "default_scene.json",
    frames: int = 120,
    presses: Optional[List[str]] = None,
    clicks: Optional[List[str]] = None,
    mouse: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run the scene's Lua headless for N frames and report errors, missing assets, spawned
    entities, visible UI text and cf.log lines. presses: ["F@30", "W@10-60"]; clicks: ["start_btn@20"];
    mouse: ["40,0@10-20"]."""
    exe = get_engine_binary()
    if not exe:
        return {"ok": False, "error": "CodeForge Engine binary not built yet."}
    sp = _scene_path(scene_name)
    cmd = [str(exe), "--scene", str(sp), "--lua-smoke", str(max(1, min(int(frames or 120), 3000)))]
    for k in presses or []:
        cmd += ["--press", str(k)]
    for c in clicks or []:
        cmd += ["--click", str(c)]
    for m in mouse or []:
        cmd += ["--mouse", str(m)]
    try:
        with gpu_slot("Engine Lua smoke"):
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=str(ENGINE_DIR))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Lua smoke test timed out after 180 s (infinite loop in a script?)"}
    res = _last_json(r.stdout)
    if res is None:
        return {"ok": False, "error": "Engine gave no report", "stderr": (r.stderr or "")[-2000:]}
    return res


def screenshot_scene(
    scene_name: str = "default_scene.json",
    out_name: str = "",
    shot_time: float = 3.0,
    presses: Optional[List[str]] = None,
    clicks: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Open the scene in a real window, wait shot_time seconds, save a PNG and exit.
    The PNG goes to <workspace>/screenshots/. presses: ["F@1.5", "W@0.5-2"]; clicks: ["start_btn@1"]."""
    exe = get_engine_binary()
    if not exe:
        return {"ok": False, "error": "CodeForge Engine binary not built yet."}
    sp = _scene_path(scene_name)
    shots = _active_paths()["root"] / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    name = _safe_name(out_name or f"{sp.stem}_{int(_time.time())}.png", "shot.png")
    if not name.lower().endswith(".png"):
        name += ".png"
    out = shots / name
    cmd = [str(exe), "--scene", str(sp), "--screenshot", str(out), "--shot-time", str(float(shot_time or 3.0))]
    for k in presses or []:
        cmd += ["--press", str(k)]
    for c in clicks or []:
        cmd += ["--click", str(c)]
    try:
        with gpu_slot("Engine screenshot"):
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=str(ENGINE_DIR))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Screenshot run timed out"}
    if not out.exists():
        return {"ok": False, "error": "No screenshot was written", "stderr": (r.stderr or "")[-2000:]}
    return {"ok": True, "file": str(out), "name": name, "report": _last_json(r.stdout)}


def critique_screenshot(shot_file: str, reference: str = "", focus: str = "") -> Dict[str, Any]:
    """Ask the vision model to compare an engine screenshot with a reference picture from
    <workspace>/reference/ (or describe it when there is no reference)."""
    import base64
    from .local_ai import chat_completion

    shot = Path(shot_file)
    if not shot.is_file():
        return {"ok": False, "error": f"no screenshot at {shot_file}"}
    ref = None
    if reference:
        refdir = _active_paths()["root"] / "reference"
        cand = safe_resolve_under(refdir, _safe_name(reference, "ref.png"))
        if cand.is_file():
            ref = cand
        else:
            return {"ok": False, "error": f"reference picture '{reference}' not found in {refdir}"}

    def _img(pth: Path) -> Dict[str, Any]:
        ext = pth.suffix.lower().lstrip(".")
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png")
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(pth.read_bytes()).decode('ascii')}"}}

    if ref:
        txt = ("Image 1 is a screenshot of the CodeForge engine port. Image 2 is the ORIGINAL game it must match 1:1.\n"
               "List every visible difference as short bullet points: camera height/angle, the held weapon (size, side, "
               "which way it points), HUD elements and their positions, lighting/brightness, fog, sky, colours, missing "
               "or extra objects. Then say which 3 fixes matter most. Be concrete; do not praise.")
    else:
        txt = ("This is a screenshot of a CodeForge engine game. Describe what is visible and list anything that looks "
               "wrong (black screen, missing textures, weapon pointing the wrong way, objects floating or sunk into the "
               "ground, HUD overlapping, too dark/bright).")
    if focus:
        txt += f"\nPay special attention to: {focus}"
    content = [{"type": "text", "text": txt}, _img(shot)] + ([_img(ref)] if ref else [])
    try:
        reply = chat_completion("You are a meticulous game QA tester comparing screenshots.", content, temperature=0.2, timeout=300.0)
    except Exception as exc:
        return {"ok": False, "error": f"vision model failed: {exc}"}
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE).strip()
    return {"ok": True, "critique": reply, "reference": ref.name if ref else None}


def launch_native_engine(scene_name: str = "default_scene.json") -> Dict[str, Any]:
    global _RUNNING_PROC
    exe = get_engine_binary()
    if not exe:
        raise FileNotFoundError(_engine_binary_missing_message())
    # Only the launch itself holds a GPU slot; the game window then runs on its own.
    with gpu_slot("Native engine launch"):
        stop_native_engine()
        sp = safe_resolve_under(_active_paths()["scenes"], _safe_name(scene_name, "default_scene.json"))
        _RUNNING_PROC = subprocess.Popen([str(exe), "--scene", str(sp)], cwd=str(ENGINE_DIR))
    return {"ok": True, "pid": _RUNNING_PROC.pid, "scene": sp.name}


def stop_native_engine() -> Dict[str, Any]:
    global _RUNNING_PROC
    if _RUNNING_PROC is not None and _RUNNING_PROC.poll() is None:
        _RUNNING_PROC.terminate()
        try:
            _RUNNING_PROC.wait(timeout=4)
        except Exception:
            _RUNNING_PROC.kill()
        _RUNNING_PROC = None
        return {"ok": True, "stopped": True}
    _RUNNING_PROC = None
    return {"ok": True, "stopped": False}


# ---------- Engine Binary Auto-Updater & Version Checker ----------
import threading as _threading
import time as _time

TRACKED_CRATES = ("bevy", "bevy_rapier3d", "rapier3d", "mlua", "naga", "wgpu")
UPDATER_PREFS_PATH = ENGINE_DIR / "updater_prefs.json"

_UPDATE_STATE: Dict[str, Any] = {
    "status": "idle",  # idle | checking | updating | rebuilding | done | error
    "message": "Ready",
    "last_check": None,
    "up_to_date": True,
    "packages": [],
}


def _cargo_env() -> Dict[str, str]:
    env = dict(os.environ)
    if env.get("SSL_CERT_FILE") and not env.get("CARGO_HTTP_CAINFO"):
        env["CARGO_HTTP_CAINFO"] = env["SSL_CERT_FILE"]
    env.setdefault("CARGO_HTTP_CHECK_REVOKE", "false")
    return env


def get_updater_prefs() -> Dict[str, Any]:
    defaults = {"auto_check": True, "auto_rebuild": False}
    if UPDATER_PREFS_PATH.exists():
        try:
            data = json.loads(UPDATER_PREFS_PATH.read_text(encoding="utf-8"))
            defaults.update({k: bool(v) for k, v in data.items() if k in defaults})
        except Exception:
            pass
    return defaults


def save_updater_prefs(auto_check: Optional[bool] = None, auto_rebuild: Optional[bool] = None) -> Dict[str, Any]:
    prefs = get_updater_prefs()
    if auto_check is not None:
        prefs["auto_check"] = bool(auto_check)
    if auto_rebuild is not None:
        prefs["auto_rebuild"] = bool(auto_rebuild)
    ENGINE_DIR.mkdir(parents=True, exist_ok=True)
    UPDATER_PREFS_PATH.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    return prefs


def parse_locked_versions(lock_path: Optional[Path] = None) -> Dict[str, str]:
    """Parse installed crate versions from engine/Cargo.lock."""
    lp = lock_path or (ENGINE_DIR / "Cargo.lock")
    if not lp.exists():
        return {}
    text = lp.read_text(encoding="utf-8", errors="replace")
    found: Dict[str, List[str]] = {}
    cur_name: Optional[str] = None
    for line in text.splitlines():
        s = line.strip()
        if s == "[[package]]":
            cur_name = None
        elif s.startswith('name = "'):
            cur_name = s.split('"', 2)[1]
        elif cur_name in TRACKED_CRATES and s.startswith('version = "'):
            ver = s.split('"', 2)[1]
            found.setdefault(cur_name, []).append(ver)
    # Prefer highest semver if multiple copies exist in lockfile
    def _vkey(v: str):
        return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.\-+]", v)[:3])
    return {k: sorted(vs, key=_vkey)[-1] for k, vs in found.items()}


def _query_crates_io_latest(crate: str) -> Optional[str]:
    if not shutil.which("cargo"):
        return None
    try:
        r = subprocess.run(
            ["cargo", "search", crate, "--limit", "1"],
            capture_output=True,
            text=True,
            timeout=12,
            env=_cargo_env(),
        )
        m = re.search(rf'^{re.escape(crate)}\s*=\s*"([^"]+)"', r.stdout or "", flags=re.MULTILINE)
        return m.group(1) if m else None
    except Exception:
        return None


def check_engine_updates(online: bool = True) -> Dict[str, Any]:
    """Compare locked Rust engine crate versions against latest crates.io releases."""
    _UPDATE_STATE["status"] = "checking"
    _UPDATE_STATE["message"] = "Checking crates.io for latest Bevy, Rapier3D, Lua, and WGSL versions..."
    installed = parse_locked_versions()
    packages: List[Dict[str, Any]] = []
    any_update = False
    for name in TRACKED_CRATES:
        inst = installed.get(name, "not installed")
        latest = _query_crates_io_latest(name) if online else inst
        latest_s = latest or inst
        upd = bool(latest and inst != "not installed" and latest != inst)
        if upd:
            any_update = True
        packages.append({
            "name": name,
            "installed": inst,
            "latest": latest_s,
            "update_available": upd,
        })
    now = _time.strftime("%Y-%m-%d %H:%M:%S")
    _UPDATE_STATE.update({
        "status": "idle",
        "message": "All engine binaries are up to date!" if not any_update else "Updates available for engine crates.",
        "last_check": now,
        "up_to_date": not any_update,
        "packages": packages,
    })
    return {**_UPDATE_STATE, "prefs": get_updater_prefs()}


def get_update_status() -> Dict[str, Any]:
    return {**_UPDATE_STATE, "prefs": get_updater_prefs(), "binary_built": bool(get_engine_binary())}


def trigger_engine_update(rebuild: bool = True) -> Dict[str, Any]:
    """Run `cargo update` + optional `cargo build` in a background thread so Studio stays responsive."""
    if _UPDATE_STATE.get("status") in ("updating", "rebuilding"):
        return get_update_status()
    if not shutil.which("cargo"):
        _UPDATE_STATE["status"] = "error"
        _UPDATE_STATE["message"] = (
            "Cargo (Rust) is not installed. Install Rust from https://rustup.rs and restart CodeForge, "
            "or use a prebuilt engine binary from the GitHub Releases page."
        )
        return get_update_status()

    def _worker():
        try:
            _UPDATE_STATE["status"] = "updating"
            _UPDATE_STATE["message"] = "Running cargo update for Bevy, Rapier3D, mlua, and naga..."
            r1 = subprocess.run(
                ["cargo", "update"],
                cwd=str(ENGINE_DIR),
                capture_output=True,
                text=True,
                timeout=180,
                env=_cargo_env(),
            )
            if r1.returncode != 0:
                _UPDATE_STATE["status"] = "error"
                _UPDATE_STATE["message"] = (r1.stderr or r1.stdout or "cargo update failed")[-300:]
                return
            if rebuild:
                _UPDATE_STATE["status"] = "rebuilding"
                _UPDATE_STATE["message"] = "Rebuilding native codeforge_engine binary..."
                r2 = subprocess.run(
                    ["cargo", "build", "--release"],
                    cwd=str(ENGINE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=1800,
                    env=_cargo_env(),
                )
                if r2.returncode != 0:
                    _UPDATE_STATE["status"] = "error"
                    _UPDATE_STATE["message"] = (r2.stderr or r2.stdout or "cargo build failed")[-300:]
                    return
            check_engine_updates(online=False)
            _UPDATE_STATE["status"] = "done"
            _UPDATE_STATE["message"] = "Engine binaries updated & rebuilt cleanly!"
        except Exception as exc:
            _UPDATE_STATE["status"] = "error"
            _UPDATE_STATE["message"] = str(exc)

    _threading.Thread(target=_worker, daemon=True, name="codeforge-engine-updater").start()
    _UPDATE_STATE["status"] = "updating"
    _UPDATE_STATE["message"] = "Started engine update..."
    return get_update_status()


# ---------- Fyrox-Style Reusable Prefabs & Library 3D Browser ----------
def list_prefabs() -> List[Dict[str, Any]]:
    _ensure_dirs()
    out: List[Dict[str, Any]] = []
    for p in sorted(_active_paths()["prefabs"].glob("*.prefab.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "file": p.name,
                "name": d.get("name") or p.stem.replace(".prefab", ""),
                "entity_count": len(d.get("entities") or []),
            })
        except Exception:
            pass
    return out


def save_prefab(name: str, entities: List[Dict[str, Any]]) -> Dict[str, Any]:
    _ensure_dirs()
    clean = _safe_name(name, "custom_prefab").replace(".prefab.json", "").replace(".json", "")
    fn = f"{clean}.prefab.json"
    p = safe_resolve_under(_active_paths()["prefabs"], fn)
    payload = {"name": name or clean, "entities": entities}
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"ok": True, "file": fn, "name": payload["name"], "entity_count": len(entities)}


def load_prefab(file_name: str) -> Dict[str, Any]:
    _ensure_dirs()
    fn = _safe_name(file_name)
    if not fn.endswith(".prefab.json"):
        fn += ".prefab.json"
    p = safe_resolve_under(_active_paths()["prefabs"], fn)
    if not p.exists():
        raise FileNotFoundError(f"Prefab not found: {fn}")
    return json.loads(p.read_text(encoding="utf-8"))


def list_spawnable_3d_assets(output_root: Optional[Path] = None, limit: int = 80) -> List[Dict[str, Any]]:
    """List CodeForge 3D Library assets (.glb) ready to drop into the 3D Scene Editor."""
    root = Path(output_root) if output_root else _active_paths()["assets"]
    if not root.exists():
        return []
    items: List[Dict[str, Any]] = []
    for d in sorted(root.iterdir(), reverse=True):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        rec_p = d / "recipe.json"
        if not rec_p.exists():
            continue
        try:
            m = json.loads(rec_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        files = m.get("files") or {}
        glb = files.get("animated_glb") or files.get("glb")
        if not glb:
            continue
        items.append({
            "id": m.get("id") or d.name,
            "slug": (m.get("spec") or {}).get("filename_slug", d.name),
            "prompt": ((m.get("spec") or {}).get("prompt") or "")[:70],
            "glb_url": f"/output/{d.name}/{glb}",
            "preview_url": f"/output/{d.name}/{m.get('preview_file')}" if m.get("preview_file") else "",
            "animated": bool(files.get("animated_glb")),
        })
        if len(items) >= limit:
            break
    return items


def export_standalone_game(
    scene_name: str = "default_scene.json",
    game_name: str = "",
    dest_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Package the active workspace scene, Luau scripts, WGSL shaders, 3D models,
    and native Rust/Bevy/Rapier3D runtime into a standalone playable folder.

    A prebuilt binary (`CODEFORGE_ENGINE_BIN`, `engine/<binary>`, `engine/bin/<binary>`) is copied
    straight into the export, so no Cargo, rustup or network access is needed at export time.
    """
    exe = get_engine_binary()
    if not exe:
        raise FileNotFoundError(_engine_binary_missing_message())
    exe_name = engine_binary_name()
    paths = _active_paths()
    safe_game = _safe_name(game_name or Path(scene_name).stem, "codeforge_game")
    exp_dir = Path(dest_dir).resolve() if (dest_dir and str(dest_dir).strip()) else (BASE_DIR / "exports" / f"{safe_game}_standalone")
    exp_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("scenes", "scripts", "assets/shaders", "assets/models", "assets/audio"):
        (exp_dir / sub).mkdir(parents=True, exist_ok=True)

    copied = 0
    shutil.copy2(exe, exp_dir / exe_name)
    copied += 1

    # Copy active workspace scenes, Lua scripts, WGSL shaders, and shared engine models/shaders
    for src_dir, dst_sub in [
        (paths["scenes"], "scenes"),
        (paths["scripts"], "scripts"),
        (paths["shaders"], "assets/shaders"),
        (SHADERS_DIR, "assets/shaders"),
        (MODELS_DIR, "assets/models"),
    ]:
        if src_dir.exists():
            for f in src_dir.iterdir():
                if f.is_file():
                    shutil.copy2(f, exp_dir / dst_sub / f.name)
                    copied += 1

    # Workspace asset tree (models, audio, textures, data, shaders...) keeps its folder layout,
    # because scripts reference files like "audio/x.wav" relative to assets/.
    ws_assets = paths.get("assets")
    if ws_assets and paths["root"].resolve() != BASE_DIR.resolve() and Path(ws_assets).is_dir():
        for f in Path(ws_assets).rglob("*"):
            rel_parts = f.relative_to(ws_assets).parts
            # Hidden folders (.material_backup and the like) are editor backups, not game files.
            if f.is_file() and not any(part.startswith(".") for part in rel_parts[:-1]):
                dst = exp_dir / "assets" / f.relative_to(ws_assets)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                copied += 1
    # Lua modules in sub-folders (require "game.weapons") keep their layout too.
    if paths["scripts"].exists():
        for f in [*paths["scripts"].rglob("*.lua"), *paths["scripts"].rglob("*.luau")]:
            dst = exp_dir / "scripts" / f.relative_to(paths["scripts"])
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                shutil.copy2(f, dst)
                copied += 1

    fn = _safe_name(scene_name, "default_scene.json")
    if not fn.endswith(".json"):
        fn += ".json"
    bat = exp_dir / "PLAY_GAME.bat"
    bat.write_text(
        f'@echo off\r\ncd /d "%~dp0"\r\n"{exe_name}" --scene "scenes\\{fn}"\r\n',
        encoding="utf-8",
    )
    return {"ok": True, "export_dir": str(exp_dir), "launcher": str(bat), "files_copied": copied}


# Files of the web player (web/player) and the libraries it loads, copied into every web export.
WEB_PLAYER_FILES = [
    ("web/player/index.html", "index.html"),
    ("web/player/cfplayer.js", "player/cfplayer.js"),
    ("web/player/serve.ps1", "serve.ps1"),
    ("web/vendor/three/build/three.module.js", "lib/three/build/three.module.js"),
    ("web/vendor/three/examples/jsm/loaders/GLTFLoader.js", "lib/three/examples/jsm/loaders/GLTFLoader.js"),
    ("web/vendor/three/examples/jsm/utils/BufferGeometryUtils.js", "lib/three/examples/jsm/utils/BufferGeometryUtils.js"),
    ("web/vendor/three/examples/jsm/utils/SkeletonUtils.js", "lib/three/examples/jsm/utils/SkeletonUtils.js"),
    ("web/vendor/three/LICENSE", "lib/three/LICENSE"),
    ("web/player/prelude.luau", "player/prelude.luau"),
    ("web/vendor/luau-web/index.js", "lib/luau-web/index.js"),
    ("web/vendor/luau-web/lib/Luau.Web.JSPI.js", "lib/luau-web/lib/Luau.Web.JSPI.js"),
    ("web/vendor/luau-web/lib/Luau.Web.Asyncify.js", "lib/luau-web/lib/Luau.Web.Asyncify.js"),
    ("web/vendor/luau-web/LICENSE", "lib/luau-web/LICENSE"),
]

# cf functions and scene options the browser build does not do (the game still runs; they are skipped).
WEB_UNSUPPORTED = {
    "cf.set_bloom": "bloom (no post-processing in the browser build)",
    "wgsl_custom": "custom WGSL shaders (WebGL cannot run WGSL; the object draws with its normal colour)",
    "ssao": "SSAO / SSR / depth of field / motion blur / volumetric fog (graphics presets only change resolution and shadows)",
}


def export_web_game(
    scene_name: str = "default_scene.json",
    game_name: str = "",
    dest_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Package the active workspace scene, Lua scripts and assets as a browser game (three.js + luau-web Luau).

    The folder runs on any static web host (itch.io HTML upload, GitHub Pages, Netlify) or locally with PLAY_WEB.bat.
    """
    paths = _active_paths()
    fn = _safe_name(scene_name, "default_scene.json")
    if not fn.endswith(".json"):
        fn += ".json"
    scene_path = paths["scenes"] / fn
    if not scene_path.exists():
        names = sorted(p.name for p in paths["scenes"].glob("*.json")) if paths["scenes"].exists() else []
        raise FileNotFoundError(f"Scene not found: {fn} (scenes: {', '.join(names) or 'none'})")
    safe_game = _safe_name(game_name or Path(scene_name).stem, "codeforge_game")
    exp_dir = Path(dest_dir).resolve() if (dest_dir and str(dest_dir).strip()) else (BASE_DIR / "exports" / f"{safe_game}_web")
    exp_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for src, dst in WEB_PLAYER_FILES:
        s = BASE_DIR / src
        if not s.exists():
            raise FileNotFoundError(f"Web player file missing: {src}")
        d = exp_dir / dst
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
        copied += 1

    # scenes and scripts
    (exp_dir / "scenes").mkdir(exist_ok=True)
    for f in paths["scenes"].glob("*.json"):
        shutil.copy2(f, exp_dir / "scenes" / f.name)
        copied += 1
    scripts: List[str] = []
    if paths["scripts"].exists():
        for f in sorted([*paths["scripts"].rglob("*.lua"), *paths["scripts"].rglob("*.luau")]):
            rel = f.relative_to(paths["scripts"])
            if any(part.startswith(".") for part in rel.parts):
                continue
            d = exp_dir / "scripts" / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)
            scripts.append(rel.as_posix())
            copied += 1

    # assets: shared engine models first, then the workspace's own asset tree (same layout as the native export)
    assets = exp_dir / "assets"
    if MODELS_DIR.exists():
        (assets / "models").mkdir(parents=True, exist_ok=True)
        for f in MODELS_DIR.iterdir():
            if f.is_file():
                shutil.copy2(f, assets / "models" / f.name)
                copied += 1
    ws_assets = paths.get("assets")
    if ws_assets and paths["root"].resolve() != BASE_DIR.resolve() and Path(ws_assets).is_dir():
        for f in Path(ws_assets).rglob("*"):
            rel_parts = f.relative_to(ws_assets).parts
            if f.is_file() and not any(part.startswith(".") for part in rel_parts[:-1]):
                d = assets / f.relative_to(ws_assets)
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, d)
                copied += 1
    data = sorted(p.relative_to(assets).as_posix() for p in (assets / "data").rglob("*.json")) if (assets / "data").is_dir() else []

    title = game_name.strip() or json.loads(scene_path.read_text(encoding="utf-8")).get("window_title") or safe_game
    (exp_dir / "game.json").write_text(json.dumps({"title": title, "scene": f"scenes/{fn}", "scripts": scripts, "data": data}, indent=2), encoding="utf-8")
    bat = exp_dir / "PLAY_WEB.bat"
    bat.write_text('@echo off\r\ncd /d "%~dp0"\r\npowershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0serve.ps1"\r\n', encoding="utf-8")

    # Tell the user what the browser build leaves out, for the features this game uses.
    used = scene_path.read_text(encoding="utf-8") + "".join((exp_dir / "scripts" / s).read_text(encoding="utf-8", errors="ignore") for s in scripts)
    warnings = [msg for key, msg in WEB_UNSUPPORTED.items() if key in used]
    return {"ok": True, "export_dir": str(exp_dir), "launcher": str(bat), "index": str(exp_dir / "index.html"),
            "files_copied": copied, "scripts": len(scripts), "warnings": warnings}
