//! The Rust port of `generators/engine_bridge.py`.

#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

use chrono::Local;
use serde_json::{Map, Value, json};

const TRACKED_CRATES: [&str; 6] = ["bevy", "bevy_rapier3d", "rapier3d", "mlua", "naga", "wgpu"];

const LUA_HISTORY_KEEP: usize = 12;

const WEB_PLAYER_FILES: [(&str, &str); 13] = [
    ("web/player/index.html", "index.html"),
    ("web/player/cfplayer.js", "player/cfplayer.js"),
    ("web/player/serve.ps1", "serve.ps1"),
    (
        "web/vendor/three/build/three.module.js",
        "lib/three/build/three.module.js",
    ),
    (
        "web/vendor/three/examples/jsm/loaders/GLTFLoader.js",
        "lib/three/examples/jsm/loaders/GLTFLoader.js",
    ),
    (
        "web/vendor/three/examples/jsm/utils/BufferGeometryUtils.js",
        "lib/three/examples/jsm/utils/BufferGeometryUtils.js",
    ),
    (
        "web/vendor/three/examples/jsm/utils/SkeletonUtils.js",
        "lib/three/examples/jsm/utils/SkeletonUtils.js",
    ),
    ("web/vendor/three/LICENSE", "lib/three/LICENSE"),
    ("web/player/prelude.luau", "player/prelude.luau"),
    ("web/vendor/luau-web/index.js", "lib/luau-web/index.js"),
    (
        "web/vendor/luau-web/lib/Luau.Web.JSPI.js",
        "lib/luau-web/lib/Luau.Web.JSPI.js",
    ),
    (
        "web/vendor/luau-web/lib/Luau.Web.Asyncify.js",
        "lib/luau-web/lib/Luau.Web.Asyncify.js",
    ),
    ("web/vendor/luau-web/LICENSE", "lib/luau-web/LICENSE"),
];

const WEB_UNSUPPORTED: [(&str, &str); 3] = [
    (
        "cf.set_bloom",
        "bloom (no post-processing in the browser build)",
    ),
    (
        "wgsl_custom",
        "custom WGSL shaders (WebGL cannot run WGSL; the object draws with its normal colour)",
    ),
    (
        "ssao",
        "SSAO / SSR / depth of field / motion blur / volumetric fog (graphics presets only change resolution and shadows)",
    ),
];

fn update_state_lock() -> &'static Mutex<Value> {
    static STATE: OnceLock<Mutex<Value>> = OnceLock::new();
    STATE.get_or_init(|| {
        Mutex::new(json!({
            "status": "idle",
            "message": "Ready",
            "last_check": null,
            "up_to_date": true,
            "packages": [],
        }))
    })
}

fn base_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_BASE_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn engine_dir() -> PathBuf {
    base_dir().join("engine")
}

fn models_dir() -> PathBuf {
    engine_dir().join("assets").join("models")
}

fn shaders_dir() -> PathBuf {
    engine_dir().join("assets").join("shaders")
}

fn strip_unc(p: &Path) -> String {
    let s = p.to_string_lossy();
    let s = s.strip_prefix(r"\\?\").unwrap_or(&s);
    if cfg!(windows) {
        s.replace('/', "\\")
    } else {
        s.to_string()
    }
}

fn normalize_lexical(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

fn resolve_path(p: &Path) -> PathBuf {
    if let Ok(c) = fs::canonicalize(p) {
        return PathBuf::from(strip_unc(&c));
    }
    let abs = if p.is_absolute() {
        p.to_path_buf()
    } else {
        std::env::current_dir()
            .unwrap_or_else(|_| PathBuf::from("."))
            .join(p)
    };
    PathBuf::from(strip_unc(&normalize_lexical(&abs)))
}

fn safe_resolve_under(root: &Path, rel: &str) -> Result<PathBuf, String> {
    let r = resolve_path(root);
    let p = resolve_path(&r.join(rel));
    if !p.starts_with(&r) {
        return Err(format!("ValueError: Path escapes root: {rel}"));
    }
    Ok(p)
}

fn safe_name(name: &str, default: &str) -> String {
    let clean: String = name
        .trim()
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.') {
                c
            } else {
                '_'
            }
        })
        .collect();
    let clean = clean.trim_start_matches('.');
    if clean.is_empty() {
        default.to_string()
    } else {
        clean.to_string()
    }
}

fn safe_asset_id(asset_id: &str) -> Result<String, String> {
    let s = asset_id.trim();
    if s.is_empty()
        || s.contains('/')
        || s.contains('\\')
        || s.contains("..")
        || !s
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.'))
    {
        return Err(format!("ValueError: Invalid asset id: {asset_id:?}"));
    }
    Ok(s.to_string())
}

struct ActivePaths {
    root: PathBuf,
    scenes: PathBuf,
    scripts: PathBuf,
    shaders: PathBuf,
    prefabs: PathBuf,
    assets: PathBuf,
    output: PathBuf,
}

fn active_paths() -> ActivePaths {
    let base = base_dir();
    let default_output = std::env::var("CODEFORGE_OUTPUT_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| base.join("output"));
    let ws_root_base = std::env::var("CODEFORGE_WORKSPACES_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| base.join("workspaces"));
    let state_file = ws_root_base.join("workspaces.json");
    let mut active_id = "default".to_string();
    let mut custom_root: Option<PathBuf> = None;
    if let Ok(raw) = fs::read_to_string(&state_file)
        && let Ok(doc) = serde_json::from_str::<Value>(&raw)
    {
        if let Some(a) = doc.get("active").and_then(|v| v.as_str()) {
            active_id = a.to_string();
        }
        if active_id != "default"
            && let Some(ws_list) = doc.get("workspaces").and_then(|v| v.as_array())
            && let Some(ws) = ws_list
                .iter()
                .find(|w| w.get("id").and_then(|v| v.as_str()) == Some(active_id.as_str()))
            && let Some(p) = ws.get("path").and_then(|v| v.as_str())
            && !p.is_empty()
        {
            custom_root = Some(PathBuf::from(p));
        }
    }
    if active_id == "default" {
        let eng = base.join("engine");
        ActivePaths {
            root: base.clone(),
            scenes: eng.join("scenes"),
            scripts: eng.join("scripts"),
            shaders: eng.join("assets").join("shaders"),
            prefabs: eng.join("prefabs"),
            assets: default_output.clone(),
            output: default_output,
        }
    } else {
        let r = custom_root.unwrap_or_else(|| ws_root_base.join(&active_id));
        ActivePaths {
            scenes: r.join("scenes"),
            scripts: r.join("scripts"),
            shaders: r.join("shaders"),
            prefabs: r.join("prefabs"),
            assets: r.join("assets"),
            output: r.join("output"),
            root: r,
        }
    }
}

fn ensure_dirs() -> ActivePaths {
    let p = active_paths();
    for d in [&p.scenes, &p.scripts, &p.shaders, &p.prefabs, &models_dir()] {
        let _ = fs::create_dir_all(d);
    }
    p
}

fn which_exists(cmd: &str) -> bool {
    let Some(path_var) = std::env::var_os("PATH") else {
        return false;
    };
    let exts: Vec<String> = if cfg!(windows) {
        std::env::var("PATHEXT")
            .unwrap_or_else(|_| ".EXE;.CMD;.BAT;.COM".to_string())
            .split(';')
            .map(|s| s.to_ascii_lowercase())
            .collect()
    } else {
        vec![String::new()]
    };
    for dir in std::env::split_paths(&path_var) {
        let direct = dir.join(cmd);
        if direct.is_file() {
            return true;
        }
        for ext in &exts {
            if !ext.is_empty() && dir.join(format!("{cmd}{ext}")).is_file() {
                return true;
            }
        }
    }
    false
}

fn write_text_crlf(path: &Path, text: &str) -> Result<(), String> {
    let content = if cfg!(windows) {
        text.replace("\r\n", "\n").replace('\n', "\r\n")
    } else {
        text.to_string()
    };
    fs::write(path, content.as_bytes()).map_err(|e| format!("OSError: {e}"))
}

fn mtime_secs(p: &Path) -> f64 {
    p.metadata()
        .and_then(|m| m.modified())
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map_or(0.0, |d| d.as_secs_f64())
}

const ENGINE_BIN_ENV: &str = "CODEFORGE_ENGINE_BIN";

fn engine_binary_name() -> &'static str {
    if cfg!(windows) {
        "codeforge_engine.exe"
    } else {
        "codeforge_engine"
    }
}

fn engine_bin_override() -> Option<String> {
    std::env::var(ENGINE_BIN_ENV)
        .ok()
        .map(|v| v.trim().trim_matches('"').trim_matches('\'').to_string())
        .filter(|v| !v.is_empty())
}

/// Prebuilt binaries that need no Rust toolchain, in priority order (see Python
/// `_prebuilt_engine_candidates`): `CODEFORGE_ENGINE_BIN` (file or folder), `engine/<binary>`,
/// `engine/bin/<binary>`, `engine/prebuilt/<binary>`.
fn prebuilt_engine_candidates(eng: &Path, override_bin: Option<&str>) -> Vec<PathBuf> {
    let name = engine_binary_name();
    let mut out = Vec::new();
    if let Some(v) = override_bin {
        let p = PathBuf::from(v);
        out.push(if p.is_dir() { p.join(name) } else { p });
    }
    out.push(eng.join(name));
    out.push(eng.join("bin").join(name));
    out.push(eng.join("prebuilt").join(name));
    out
}

/// The binary lookup shared by `get_engine_binary` and tests. Prebuilt binaries win over local
/// Cargo output; when only `target/` exists, release is preferred unless a newer debug build exists.
fn find_engine_binary(eng: &Path, override_bin: Option<&str>) -> Option<PathBuf> {
    for p in prebuilt_engine_candidates(eng, override_bin) {
        if p.is_file() {
            return Some(p);
        }
    }
    let name = engine_binary_name();
    let found: Vec<PathBuf> = ["release", "debug"]
        .into_iter()
        .map(|prof| eng.join("target").join(prof).join(name))
        .filter(|p| p.exists())
        .collect();
    if found.is_empty() {
        return None;
    }
    if found.len() == 2 && mtime_secs(&found[1]) > mtime_secs(&found[0]) + 60.0 {
        return Some(found[1].clone());
    }
    Some(found[0].clone())
}

fn engine_binary_missing_message_for(override_bin: Option<&str>) -> String {
    let name = engine_binary_name();
    let hint = match override_bin {
        Some(v) => format!(" ({ENGINE_BIN_ENV}={v} does not point to a file)"),
        None => String::new(),
    };
    format!(
        "Native engine binary not found{hint}. Download a prebuilt {name} from the GitHub Releases page \
         and place it in engine/, set CODEFORGE_ENGINE_BIN to its path, or install Rust and run \
         `cargo build --release` in engine/."
    )
}

/// Actionable error shown when no prebuilt or compiled engine binary exists (mirrors Python
/// `_engine_binary_missing_message`).
pub fn engine_binary_missing_message() -> String {
    engine_binary_missing_message_for(engine_bin_override().as_deref())
}

/// Port of `get_engine_binary` (`generators/engine_bridge.py:90`).
pub fn get_engine_binary() -> Result<Option<PathBuf>, String> {
    Ok(find_engine_binary(&engine_dir(), engine_bin_override().as_deref()))
}

/// Port of `engine_status` (`generators/engine_bridge.py:62`).
pub fn engine_status() -> Result<Value, String> {
    let _ = ensure_dirs();
    let exe = get_engine_binary()?;
    Ok(json!({
        "engine_dir": strip_unc(&engine_dir()),
        "rustc_available": which_exists("rustc"),
        "cargo_available": which_exists("cargo"),
        "binary_built": exe.is_some(),
        "binary_path": exe.as_ref().map(|p| strip_unc(p)),
        "running": false,
        "stack": {
            "muscle_ecs": "Rust + Bevy 0.20.1",
            "physics": "Rapier3D (bevy_rapier3d 0.37.0)",
            "rules_scripting": "Luau (mlua 0.12 luau feature, hot-reload; luau-web in the browser build)",
            "shaders": "WGSL (wgpu + naga 31.0.1 validator)",
            "workshop_ai": "Python + CodeForge Studio Pro + Blender 5.2",
        },
        "scenes": list_scenes()?,
        "lua_scripts": list_lua_scripts()?,
        "wgsl_shaders": list_wgsl_shaders()?,
    }))
}

/// Port of `list_scenes` (`generators/engine_bridge.py:89`).
pub fn list_scenes() -> Result<Vec<String>, String> {
    let ap = ensure_dirs();
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(&ap.scenes) {
        for e in rd.flatten() {
            let p = e.path();
            if let Some(n) = p.file_name().and_then(|s| s.to_str())
                && n.ends_with(".json")
            {
                out.push(n.to_string());
            }
        }
    }
    out.sort();
    Ok(out)
}

/// Port of `load_scene` (`generators/engine_bridge.py:94`).
pub fn load_scene(name: String) -> Result<Value, String> {
    let ap = ensure_dirs();
    let mut fn_name = safe_name(&name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let p = safe_resolve_under(&ap.scenes, &fn_name)?;
    if !p.exists() {
        return Err(format!("FileNotFoundError: Scene not found: {fn_name}"));
    }
    let raw = fs::read_to_string(&p).map_err(|e| format!("OSError: {e}"))?;
    serde_json::from_str(&raw).map_err(|e| format!("JSONDecodeError: {e}"))
}

/// Port of `save_scene` (`generators/engine_bridge.py:105`).
pub fn save_scene(name: String, data: Value) -> Result<Value, String> {
    let ap = ensure_dirs();
    let mut fn_name = safe_name(&name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let p = safe_resolve_under(&ap.scenes, &fn_name)?;
    let text = serde_json::to_string_pretty(&data).unwrap_or_else(|_| "{}".to_string());
    write_text_crlf(&p, &text)?;
    let entities = data
        .get("entities")
        .and_then(|v| v.as_array())
        .map_or(0, |a| a.len());
    Ok(json!({"ok": true, "file": fn_name, "entities": entities}))
}

/// Port of `add_asset_to_scene` (`generators/engine_bridge.py:115`).
pub fn add_asset_to_scene(
    scene_name: String,
    asset_id: String,
    position: Option<Vec<f64>>,
    physics: String,
    output_root: Option<PathBuf>,
) -> Result<Value, String> {
    let ap = ensure_dirs();
    let root = output_root.unwrap_or(ap.output);
    let aid = safe_asset_id(&asset_id)?;
    let adir = safe_resolve_under(&root, &aid)?;
    let rec_p = adir.join("recipe.json");
    if !rec_p.exists() {
        return Err(format!("FileNotFoundError: Asset not found: {aid}"));
    }
    let raw = fs::read_to_string(&rec_p).map_err(|e| format!("OSError: {e}"))?;
    let manifest: Value =
        serde_json::from_str(&raw).map_err(|e| format!("JSONDecodeError: {e}"))?;
    let files = manifest.get("files").and_then(|v| v.as_object());
    let anim_glb = files
        .and_then(|f| f.get("animated_glb"))
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty());
    let glb_rel = anim_glb.or_else(|| {
        files
            .and_then(|f| f.get("glb"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
    });
    let Some(glb_rel) = glb_rel else {
        return Err(format!("ValueError: Asset {aid} has no 3D GLB file."));
    };
    let src_glb = adir.join(glb_rel);
    if !src_glb.exists() {
        return Err(format!(
            "FileNotFoundError: GLB missing: {}",
            strip_unc(&src_glb)
        ));
    }
    let dst_name = format!("{aid}.glb");
    fs::copy(&src_glb, models_dir().join(&dst_name)).map_err(|e| format!("OSError: {e}"))?;
    let mut scene = load_scene(scene_name.clone())?;
    let tail: String = aid
        .chars()
        .rev()
        .take(8)
        .collect::<String>()
        .chars()
        .rev()
        .collect();
    let mut ent = json!({
        "name": format!("asset_{tail}"),
        "kind": "glb",
        "glb_path": format!("models/{dst_name}"),
        "position": position.unwrap_or_else(|| vec![0.0, 2.0, -3.5]),
        "rotation": [0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "color": [1.0, 1.0, 1.0, 1.0],
        "physics": physics,
        "mass": 8.0,
    });
    if anim_glb.is_none()
        && let Some(fmap) = files
    {
        let mut lods = Vec::new();
        for (key, dist) in [("lod1", 25.0), ("lod2", 60.0)] {
            if let Some(rel) = fmap.get(key).and_then(|v| v.as_str())
                && !rel.is_empty()
                && adir.join(rel).exists()
            {
                let lod_name = format!("{aid}_{key}.glb");
                fs::copy(adir.join(rel), models_dir().join(&lod_name))
                    .map_err(|e| format!("OSError: {e}"))?;
                lods.push(json!({"model": format!("models/{lod_name}"), "dist": dist}));
            }
        }
        if !lods.is_empty() {
            ent["lods"] = Value::Array(lods);
        }
    }
    if let Some(m) = scene.as_object_mut() {
        let ents = m.entry("entities".to_string()).or_insert_with(|| json!([]));
        if let Some(arr) = ents.as_array_mut() {
            arr.push(ent.clone());
        }
    }
    save_scene(scene_name, scene.clone())?;
    Ok(json!({"ok": true, "entity": ent, "scene": scene}))
}

fn lua_rel_name(name: &str) -> String {
    let mut raw = name.trim().replace('\\', "/");
    while let Some(rest) = raw.strip_prefix("./") {
        raw = rest.to_string();
    }
    if raw.to_ascii_lowercase().starts_with("scripts/") {
        raw = raw[8..].to_string();
    }
    let mut ext = ".lua";
    if let Some(stripped) = raw.strip_suffix(".luau") {
        raw = stripped.to_string();
        ext = ".luau";
    } else if let Some(stripped) = raw.strip_suffix(".lua") {
        raw = stripped.to_string();
    }
    if !raw.contains('/') && raw.contains('.') {
        raw = raw.replace('.', "/");
    }
    let parts: Vec<String> = raw
        .split('/')
        .map(|seg| seg.trim())
        .filter(|seg| !seg.is_empty() && *seg != "..")
        .map(|seg| safe_name(seg, ""))
        .filter(|seg| !seg.is_empty())
        .collect();
    let joined = if parts.is_empty() {
        "game_rules".to_string()
    } else {
        parts.join("/")
    };
    format!("{joined}{ext}")
}

fn walk_files(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    fn visit(dir: &Path, out: &mut Vec<PathBuf>) {
        if let Ok(rd) = fs::read_dir(dir) {
            for e in rd.flatten() {
                let p = e.path();
                if p.is_dir() {
                    visit(&p, out);
                } else {
                    out.push(p);
                }
            }
        }
    }
    if root.exists() {
        visit(root, &mut out);
    }
    out
}

/// Port of `list_lua_scripts` (`generators/engine_bridge.py:271`).
pub fn list_lua_scripts() -> Result<Vec<String>, String> {
    let ap = ensure_dirs();
    let mut out = Vec::new();
    for p in walk_files(&ap.scripts) {
        let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("");
        if (ext == "lua" || ext == "luau")
            && let Ok(rel) = p.strip_prefix(&ap.scripts)
        {
            out.push(rel.to_string_lossy().replace('\\', "/"));
        }
    }
    out.sort();
    Ok(out)
}

/// Port of `read_lua_script` (`generators/engine_bridge.py:277`).
pub fn read_lua_script(name: String) -> Result<String, String> {
    let ap = active_paths();
    let fn_name = lua_rel_name(&name);
    let p = safe_resolve_under(&ap.scripts, &fn_name)?;
    if !p.exists() {
        return Err(format!(
            "FileNotFoundError: Luau script not found: {fn_name}"
        ));
    }
    fs::read_to_string(&p)
        .map(|s| s.replace("\r\n", "\n"))
        .map_err(|e| format!("OSError: {e}"))
}

fn backup_lua(ap: &ActivePaths, p: &Path, fn_name: &str) -> String {
    if !p.exists() {
        return String::new();
    }
    let Some(hist_parent) = ap.scripts.parent() else {
        return String::new();
    };
    let hist = hist_parent.join("script_history");
    if fs::create_dir_all(&hist).is_err() {
        return String::new();
    }
    let stem = fn_name
        .rsplit_once('.')
        .map_or(fn_name, |(s, _)| s)
        .replace('/', "__");
    let ts = Local::now().format("%Y%m%d-%H%M%S").to_string();
    let mut dest = hist.join(format!("{stem}.{ts}.lua"));
    let mut n = 1;
    while dest.exists() {
        dest = hist.join(format!("{stem}.{ts}-{n}.lua"));
        n += 1;
    }
    if let Ok(content) = fs::read_to_string(p)
        && write_text_crlf(&dest, &content).is_ok()
    {
        if let Ok(rd) = fs::read_dir(&hist) {
            let prefix = format!("{stem}.");
            let mut old: Vec<PathBuf> = rd
                .flatten()
                .map(|e| e.path())
                .filter(|q| {
                    q.file_name()
                        .and_then(|s| s.to_str())
                        .is_some_and(|s| s.starts_with(&prefix) && s.ends_with(".lua"))
                })
                .collect();
            old.sort();
            if old.len() > LUA_HISTORY_KEEP {
                for f in &old[..old.len() - LUA_HISTORY_KEEP] {
                    let _ = fs::remove_file(f);
                }
            }
        }
        return dest
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_string();
    }
    String::new()
}

/// Port of `save_lua_script` (`generators/engine_bridge.py:306`).
pub fn save_lua_script(name: String, code: String, only_if_valid: bool) -> Result<Value, String> {
    let ap = ensure_dirs();
    let fn_name = lua_rel_name(&name);
    let p = safe_resolve_under(&ap.scripts, &fn_name)?;
    let luau_changes: Vec<String> = Vec::new();
    let luau_problems: Vec<String> = Vec::new();
    let val = validate_lua_code(code.clone())?;
    if only_if_valid && !val.get("ok").and_then(|v| v.as_bool()).unwrap_or(true) {
        return Ok(json!({
            "ok": false,
            "file": fn_name,
            "validation": val,
            "saved": false,
            "luau_changes": luau_changes,
            "luau_problems": luau_problems,
            "code": code,
        }));
    }
    let backup = backup_lua(&ap, &p, &fn_name);
    if let Some(par) = p.parent() {
        fs::create_dir_all(par).map_err(|e| format!("OSError: {e}"))?;
    }
    write_text_crlf(&p, &code)?;
    Ok(json!({
        "ok": true,
        "file": fn_name,
        "validation": val,
        "saved": true,
        "backup": backup,
        "luau_changes": luau_changes,
        "luau_problems": luau_problems,
        "code": code,
    }))
}

/// Port of `edit_lua_script` (`generators/engine_bridge.py:391`).
pub fn edit_lua_script(name: String, edits: Vec<Value>) -> Result<Value, String> {
    let fn_name = lua_rel_name(&name);
    let mut text = read_lua_script(fn_name.clone())?;
    let mut applied = Vec::new();
    for (idx, e) in edits.iter().enumerate() {
        let i = idx + 1;
        let find = e
            .get("find")
            .or_else(|| e.get("old"))
            .or_else(|| e.get("search"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        let repl = e
            .get("replace")
            .or_else(|| e.get("new"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        if find.trim().is_empty() {
            return Ok(
                json!({"ok": false, "file": fn_name, "error": format!("edit {i}: 'find' is empty")}),
            );
        }
        let matches: Vec<(usize, usize)> = text
            .match_indices(find)
            .map(|(a, s)| (a, a + s.len()))
            .collect();
        if matches.is_empty() {
            return Ok(json!({
                "ok": false,
                "file": fn_name,
                "error": format!("edit {i}: text not found in {fn_name}: {:?}", find.trim().chars().take(120).collect::<String>()),
            }));
        }
        if matches.len() > 1 {
            let where_s: Vec<String> = matches
                .iter()
                .map(|(a, _)| (text[..*a].matches('\n').count() + 1).to_string())
                .collect();
            return Ok(json!({
                "ok": false,
                "file": fn_name,
                "error": format!("edit {i}: text found {} times in {fn_name} (lines {})", matches.len(), where_s.join(", ")),
            }));
        }
        let (a, b) = matches[0];
        text.replace_range(a..b, repl);
        applied.push(
            find.trim()
                .lines()
                .next()
                .unwrap_or("")
                .chars()
                .take(60)
                .collect::<String>(),
        );
    }
    let mut res = save_lua_script(fn_name.clone(), text.clone(), true)?;
    if !res.get("ok").and_then(|v| v.as_bool()).unwrap_or(false) {
        return Ok(json!({
            "ok": false,
            "file": fn_name,
            "validation": res.get("validation").cloned().unwrap_or(Value::Null),
            "code": text,
            "error": "the edited file does not compile, nothing was saved",
        }));
    }
    res["applied"] = json!(applied);
    Ok(res)
}

fn last_json_line(stdout: &str) -> Option<Value> {
    for ln in stdout.lines().rev() {
        let s = ln.trim();
        if s.starts_with('{')
            && let Ok(v) = serde_json::from_str::<Value>(s)
        {
            return Some(v);
        }
    }
    None
}

/// Port of `validate_lua_code` (`generators/engine_bridge.py:428`).
pub fn validate_lua_code(code: String) -> Result<Value, String> {
    let Some(exe) = get_engine_binary()? else {
        return Ok(json!({
            "ok": true,
            "skipped": true,
            "message": "Engine binary not built yet; build to run the Luau compiler check.",
        }));
    };
    let tmp = std::env::temp_dir().join(format!(
        "cf_val_{}.lua",
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_nanos())
    ));
    let _ = fs::write(&tmp, code.as_bytes());
    let out = Command::new(&exe)
        .args(["--validate-lua", &tmp.to_string_lossy()])
        .output();
    let _ = fs::remove_file(&tmp);
    match out {
        Ok(r) => {
            let stdout = String::from_utf8_lossy(&r.stdout);
            if let Some(v) = last_json_line(&stdout) {
                Ok(v)
            } else {
                Ok(
                    json!({"ok": r.status.success(), "error": String::from_utf8_lossy(&r.stderr).trim()}),
                )
            }
        }
        Err(e) => Ok(json!({"ok": false, "error": e.to_string()})),
    }
}

/// Port of `list_wgsl_shaders` (`generators/engine_bridge.py:446`).
pub fn list_wgsl_shaders() -> Result<Vec<String>, String> {
    let ap = ensure_dirs();
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(&ap.shaders) {
        for e in rd.flatten() {
            let p = e.path();
            if let Some(n) = p.file_name().and_then(|s| s.to_str())
                && n.ends_with(".wgsl")
            {
                out.push(n.to_string());
            }
        }
    }
    out.sort();
    Ok(out)
}

/// Port of `read_wgsl_shader` (`generators/engine_bridge.py:451`).
pub fn read_wgsl_shader(name: String) -> Result<String, String> {
    let ap = active_paths();
    let mut fn_name = safe_name(&name, "codeforge_custom.wgsl");
    if !fn_name.ends_with(".wgsl") {
        fn_name.push_str(".wgsl");
    }
    let p = safe_resolve_under(&ap.shaders, &fn_name)?;
    if !p.exists() {
        return Err(format!(
            "FileNotFoundError: WGSL shader not found: {fn_name}"
        ));
    }
    fs::read_to_string(&p)
        .map(|s| s.replace("\r\n", "\n"))
        .map_err(|e| format!("OSError: {e}"))
}

/// Port of `save_wgsl_shader` (`generators/engine_bridge.py:461`).
pub fn save_wgsl_shader(name: String, code: String) -> Result<Value, String> {
    let ap = ensure_dirs();
    let mut fn_name = safe_name(&name, "codeforge_custom.wgsl");
    if !fn_name.ends_with(".wgsl") {
        fn_name.push_str(".wgsl");
    }
    let p = safe_resolve_under(&ap.shaders, &fn_name)?;
    write_text_crlf(&p, &code)?;
    if resolve_path(&ap.root) != resolve_path(&base_dir()) {
        let mirror = ap.assets.join("shaders");
        let _ = fs::create_dir_all(&mirror);
        let _ = write_text_crlf(&mirror.join(&fn_name), &code);
    }
    let val = if code.contains("#import") {
        json!({"ok": true, "bevy_shader": true})
    } else {
        validate_wgsl_code(code)?
    };
    Ok(json!({"ok": true, "file": fn_name, "validation": val}))
}

/// Port of `validate_wgsl_code` (`generators/engine_bridge.py:479`).
pub fn validate_wgsl_code(code: String) -> Result<Value, String> {
    if code.contains("#import") {
        return Ok(json!({
            "ok": true,
            "bevy_shader": true,
            "message": "Bevy WGSL shader (#import resolved at runtime by Bevy).",
        }));
    }
    let Some(exe) = get_engine_binary()? else {
        return Ok(json!({
            "ok": true,
            "skipped": true,
            "message": "Engine binary not built yet; build to run naga WGSL validation.",
        }));
    };
    let tmp = std::env::temp_dir().join(format!(
        "cf_val_{}.wgsl",
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_nanos())
    ));
    let _ = fs::write(&tmp, code.as_bytes());
    let out = Command::new(&exe)
        .args(["--validate-wgsl", &tmp.to_string_lossy()])
        .output();
    let _ = fs::remove_file(&tmp);
    match out {
        Ok(r) => {
            let stdout = String::from_utf8_lossy(&r.stdout);
            if let Some(v) = last_json_line(&stdout) {
                Ok(v)
            } else {
                Ok(
                    json!({"ok": r.status.success(), "error": String::from_utf8_lossy(&r.stderr).trim()}),
                )
            }
        }
        Err(e) => Ok(json!({"ok": false, "error": e.to_string()})),
    }
}

/// Port of `ai_generate_lua` (`generators/engine_bridge.py:507`).
pub fn ai_generate_lua(_prompt: String) -> Result<String, String> {
    Err("RuntimeError: AI chat completion requires local_ai unit".to_string())
}

/// Port of `ai_generate_wgsl` (`generators/engine_bridge.py:534`).
pub fn ai_generate_wgsl(_prompt: String) -> Result<String, String> {
    Err("RuntimeError: AI chat completion requires local_ai unit".to_string())
}

/// Port of `run_headless_check` (`generators/engine_bridge.py:552`).
pub fn run_headless_check(scene_name: String) -> Result<Value, String> {
    let Some(exe) = get_engine_binary()? else {
        return Ok(json!({"ok": false, "error": "CodeForge Engine binary not built yet."}));
    };
    let ap = active_paths();
    let sp = safe_resolve_under(&ap.scenes, &safe_name(&scene_name, "default_scene.json"))?;
    let r = Command::new(&exe)
        .args(["--scene", &sp.to_string_lossy(), "--headless-test"])
        .current_dir(engine_dir())
        .output()
        .map_err(|e| format!("OSError: {e}"))?;
    let stdout = String::from_utf8_lossy(&r.stdout);
    if let Some(v) = last_json_line(&stdout) {
        return Ok(v);
    }
    Ok(json!({
        "ok": r.status.success(),
        "stdout": stdout,
        "stderr": String::from_utf8_lossy(&r.stderr),
    }))
}

/// Port of `guess_main_scene` (`generators/engine_bridge.py:574`).
pub fn guess_main_scene() -> Result<Option<String>, String> {
    let ap = active_paths();
    let mut files: Vec<(f64, PathBuf)> = Vec::new();
    if let Ok(rd) = fs::read_dir(&ap.scenes) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().and_then(|s| s.to_str()) == Some("json") {
                files.push((mtime_secs(&p), p));
            }
        }
    }
    files.sort_by(|a, b| b.0.total_cmp(&a.0));
    let mut best = None;
    for (_, p) in files {
        let fname = p.file_name().and_then(|s| s.to_str()).map(String::from);
        if let Ok(raw) = fs::read_to_string(&p)
            && let Ok(v) = serde_json::from_str::<Value>(&raw)
            && v.get("lua_scripts")
                .and_then(|a| a.as_array())
                .is_some_and(|a| !a.is_empty())
        {
            return Ok(fname);
        }
        if best.is_none() {
            best = fname;
        }
    }
    Ok(best)
}

/// Port of `run_lua_smoke` (`generators/engine_bridge.py:598`).
pub fn run_lua_smoke(
    scene_name: String,
    frames: i64,
    presses: Option<Vec<String>>,
    clicks: Option<Vec<String>>,
    mouse: Option<Vec<String>>,
) -> Result<Value, String> {
    let Some(exe) = get_engine_binary()? else {
        return Ok(json!({"ok": false, "error": "CodeForge Engine binary not built yet."}));
    };
    let ap = active_paths();
    let mut fn_name = safe_name(&scene_name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let sp = safe_resolve_under(&ap.scenes, &fn_name)?;
    if !sp.exists() {
        return Err(format!("FileNotFoundError: Scene not found: {fn_name}"));
    }
    let mut cmd = Command::new(&exe);
    cmd.args([
        "--scene",
        &sp.to_string_lossy(),
        "--lua-smoke",
        &frames.clamp(1, 3000).to_string(),
    ])
    .current_dir(engine_dir());
    for k in presses.unwrap_or_default() {
        cmd.args(["--press", &k]);
    }
    for c in clicks.unwrap_or_default() {
        cmd.args(["--click", &c]);
    }
    for m in mouse.unwrap_or_default() {
        cmd.args(["--mouse", &m]);
    }
    let r = cmd.output().map_err(|e| format!("OSError: {e}"))?;
    let stdout = String::from_utf8_lossy(&r.stdout);
    if let Some(v) = last_json_line(&stdout) {
        return Ok(v);
    }
    let stderr = String::from_utf8_lossy(&r.stderr);
    let tail: String = stderr
        .chars()
        .rev()
        .take(2000)
        .collect::<String>()
        .chars()
        .rev()
        .collect();
    Ok(json!({"ok": false, "error": "Engine gave no report", "stderr": tail}))
}

/// Port of `screenshot_scene` (`generators/engine_bridge.py:629`).
pub fn screenshot_scene(
    scene_name: String,
    out_name: String,
    shot_time: f64,
    presses: Option<Vec<String>>,
    clicks: Option<Vec<String>>,
) -> Result<Value, String> {
    let Some(exe) = get_engine_binary()? else {
        return Ok(json!({"ok": false, "error": "CodeForge Engine binary not built yet."}));
    };
    let ap = active_paths();
    let mut fn_name = safe_name(&scene_name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let sp = safe_resolve_under(&ap.scenes, &fn_name)?;
    if !sp.exists() {
        return Err(format!("FileNotFoundError: Scene not found: {fn_name}"));
    }
    let shots = ap.root.join("screenshots");
    let _ = fs::create_dir_all(&shots);
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs());
    let default_name = format!(
        "{}_{ts}.png",
        sp.file_stem().and_then(|s| s.to_str()).unwrap_or("shot")
    );
    let mut name = safe_name(
        if out_name.is_empty() {
            &default_name
        } else {
            &out_name
        },
        "shot.png",
    );
    if !name.to_ascii_lowercase().ends_with(".png") {
        name.push_str(".png");
    }
    let out = shots.join(&name);
    let mut cmd = Command::new(&exe);
    cmd.args([
        "--scene",
        &sp.to_string_lossy(),
        "--screenshot",
        &out.to_string_lossy(),
        "--shot-time",
        &(if shot_time > 0.0 { shot_time } else { 3.0 }).to_string(),
    ])
    .current_dir(engine_dir());
    for k in presses.unwrap_or_default() {
        cmd.args(["--press", &k]);
    }
    for c in clicks.unwrap_or_default() {
        cmd.args(["--click", &c]);
    }
    let r = cmd.output().map_err(|e| format!("OSError: {e}"))?;
    if !out.exists() {
        return Ok(
            json!({"ok": false, "error": "No screenshot was written", "stderr": String::from_utf8_lossy(&r.stderr)}),
        );
    }
    Ok(json!({
        "ok": true,
        "file": strip_unc(&out),
        "name": name,
        "report": last_json_line(&String::from_utf8_lossy(&r.stdout)),
    }))
}

/// Port of `critique_screenshot` (`generators/engine_bridge.py:662`).
pub fn critique_screenshot(
    shot_file: String,
    _reference: String,
    _focus: String,
) -> Result<Value, String> {
    if !Path::new(&shot_file).is_file() {
        return Ok(json!({"ok": false, "error": format!("no screenshot at {shot_file}")}));
    }
    Ok(json!({"ok": false, "error": "vision model requires local_ai unit"}))
}

/// Port of `get_updater_prefs` (`generators/engine_bridge.py:754`).
pub fn get_updater_prefs() -> Result<Value, String> {
    let mut auto_check = true;
    let mut auto_rebuild = false;
    let p = engine_dir().join("updater_prefs.json");
    if let Ok(raw) = fs::read_to_string(&p)
        && let Ok(v) = serde_json::from_str::<Value>(&raw)
    {
        if let Some(b) = v.get("auto_check").and_then(|x| x.as_bool()) {
            auto_check = b;
        }
        if let Some(b) = v.get("auto_rebuild").and_then(|x| x.as_bool()) {
            auto_rebuild = b;
        }
    }
    Ok(json!({"auto_check": auto_check, "auto_rebuild": auto_rebuild}))
}

/// Port of `save_updater_prefs` (`generators/engine_bridge.py:765`).
pub fn save_updater_prefs(
    auto_check: Option<bool>,
    auto_rebuild: Option<bool>,
) -> Result<Value, String> {
    let mut prefs = get_updater_prefs()?;
    if let Some(b) = auto_check {
        prefs["auto_check"] = Value::from(b);
    }
    if let Some(b) = auto_rebuild {
        prefs["auto_rebuild"] = Value::from(b);
    }
    let eng = engine_dir();
    fs::create_dir_all(&eng).map_err(|e| format!("OSError: {e}"))?;
    let text = serde_json::to_string_pretty(&prefs).unwrap_or_else(|_| "{}".to_string());
    write_text_crlf(&eng.join("updater_prefs.json"), &text)?;
    Ok(prefs)
}

fn semver_key(v: &str) -> (u64, u64, u64) {
    let parts: Vec<u64> = v
        .split(['.', '-', '+'])
        .take(3)
        .map(|p| p.parse::<u64>().unwrap_or(0))
        .collect();
    (
        parts.first().copied().unwrap_or(0),
        parts.get(1).copied().unwrap_or(0),
        parts.get(2).copied().unwrap_or(0),
    )
}

/// Port of `parse_locked_versions` (`generators/engine_bridge.py:776`).
pub fn parse_locked_versions(lock_path: Option<PathBuf>) -> Result<Value, String> {
    let lp = lock_path.unwrap_or_else(|| engine_dir().join("Cargo.lock"));
    if !lp.exists() {
        return Ok(json!({}));
    }
    let text = fs::read_to_string(&lp).unwrap_or_default();
    let mut found: HashMap<&str, Vec<String>> = HashMap::new();
    let mut cur_name: Option<&str> = None;
    for line in text.lines() {
        let s = line.trim();
        if s == "[[package]]" {
            cur_name = None;
        } else if let Some(rest) = s.strip_prefix("name = \"")
            && let Some(n) = rest.split('"').next()
        {
            cur_name = TRACKED_CRATES.iter().copied().find(|&c| c == n);
        } else if let Some(cn) = cur_name
            && let Some(rest) = s.strip_prefix("version = \"")
            && let Some(ver) = rest.split('"').next()
        {
            found.entry(cn).or_default().push(ver.to_string());
        }
    }
    let mut out = Map::new();
    for (k, mut vs) in found {
        vs.sort_by_key(|v| semver_key(v));
        if let Some(best) = vs.pop() {
            out.insert(k.to_string(), Value::from(best));
        }
    }
    Ok(Value::Object(out))
}

/// Port of `_cargo_env` (`generators/engine_bridge.py:746`): the environment `cargo` runs with.
fn cargo_command(args: &[&str]) -> Command {
    let mut c = Command::new("cargo");
    c.args(args);
    if let Ok(cert) = std::env::var("SSL_CERT_FILE")
        && !cert.is_empty()
        && std::env::var("CARGO_HTTP_CAINFO").map_or(true, |v| v.is_empty())
    {
        c.env("CARGO_HTTP_CAINFO", cert);
    }
    if std::env::var_os("CARGO_HTTP_CHECK_REVOKE").is_none() {
        c.env("CARGO_HTTP_CHECK_REVOKE", "false");
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    c
}

/// Runs a command with a time limit; `None` when it could not start or ran out of time (subprocess.run timeout).
fn run_with_timeout(mut c: Command, secs: u64) -> Option<std::process::Output> {
    use std::process::Stdio;
    let child = c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().ok()?;
    let id = child.id();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(child.wait_with_output());
    });
    match rx.recv_timeout(std::time::Duration::from_secs(secs)) {
        Ok(Ok(out)) => Some(out),
        _ => {
            #[cfg(windows)]
            let _ = Command::new("taskkill").args(["/PID", &id.to_string(), "/T", "/F"]).output();
            #[cfg(not(windows))]
            let _ = Command::new("kill").arg(id.to_string()).output();
            None
        }
    }
}

/// `shutil.which("cargo")`.
fn cargo_on_path() -> bool {
    let exts = std::env::var("PATHEXT").unwrap_or_else(|_| ".EXE".into());
    std::env::var_os("PATH").is_some_and(|path| {
        std::env::split_paths(&path).any(|d| {
            d.join("cargo").is_file() || exts.split(';').filter(|e| !e.is_empty()).any(|e| d.join(format!("cargo{e}")).is_file())
        })
    })
}

/// Port of `_query_crates_io_latest` (`generators/engine_bridge.py:799`): `cargo search <crate> --limit 1`.
fn query_crates_io_latest(krate: &str) -> Option<String> {
    if !cargo_on_path() {
        return None;
    }
    let out = run_with_timeout(cargo_command(&["search", krate, "--limit", "1"]), 12)?;
    let text = String::from_utf8_lossy(&out.stdout).into_owned();
    for line in text.lines() {
        let Some(rest) = line.strip_prefix(krate) else { continue };
        let rest = rest.trim_start_matches([' ', '\t']);
        let Some(rest) = rest.strip_prefix('=') else { continue };
        let rest = rest.trim_start_matches([' ', '\t']);
        let Some(rest) = rest.strip_prefix('"') else { continue };
        if let Some(v) = rest.split('"').next()
            && !v.is_empty()
            && rest.len() > v.len()
        {
            return Some(v.to_string());
        }
    }
    None
}

fn set_update_state(status: &str, message: &str) {
    if let Ok(mut st) = update_state_lock().lock() {
        st["status"] = json!(status);
        st["message"] = json!(message);
    }
}

/// Port of `check_engine_updates` (`generators/engine_bridge.py:816`).
pub fn check_engine_updates(online: bool) -> Result<Value, String> {
    set_update_state("checking", "Checking crates.io for latest Bevy, Rapier3D, Lua, and WGSL versions...");
    let installed = parse_locked_versions(None)?;
    let mut packages = Vec::new();
    let mut any_update = false;
    for name in TRACKED_CRATES {
        let inst = installed
            .get(name)
            .and_then(|v| v.as_str())
            .unwrap_or("not installed")
            .to_string();
        let latest = if online { query_crates_io_latest(name) } else { Some(inst.clone()) };
        let latest_s = latest.clone().filter(|v| !v.is_empty()).unwrap_or_else(|| inst.clone());
        let upd = latest.as_deref().is_some_and(|l| !l.is_empty() && inst != "not installed" && l != inst);
        any_update |= upd;
        packages.push(json!({
            "name": name,
            "installed": inst,
            "latest": latest_s,
            "update_available": upd,
        }));
    }
    let now = Local::now().format("%Y-%m-%d %H:%M:%S").to_string();
    let mut state = update_state_lock()
        .lock()
        .map_err(|_| "RuntimeError: lock poisoned".to_string())?;
    state["status"] = json!("idle");
    state["message"] = json!(if any_update { "Updates available for engine crates." } else { "All engine binaries are up to date!" });
    state["last_check"] = json!(now);
    state["up_to_date"] = json!(!any_update);
    state["packages"] = json!(packages);
    let mut out = state.clone();
    drop(state);
    out["prefs"] = get_updater_prefs()?;
    Ok(out)
}

/// Port of `get_update_status` (`generators/engine_bridge.py:847`).
pub fn get_update_status() -> Result<Value, String> {
    let state = update_state_lock()
        .lock()
        .map_err(|_| "RuntimeError: lock poisoned".to_string())?;
    let mut out = state.clone();
    out["prefs"] = get_updater_prefs()?;
    out["binary_built"] = Value::from(get_engine_binary()?.is_some());
    Ok(out)
}

/// The last 300 characters of a failed cargo run (stderr, else stdout, else the fallback).
fn cargo_failure(out: &std::process::Output, fallback: &str) -> String {
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    let txt = if !err.is_empty() {
        err
    } else {
        let o = String::from_utf8_lossy(&out.stdout).into_owned();
        if o.is_empty() { fallback.to_string() } else { o }
    };
    let n = txt.chars().count();
    txt.chars().skip(n.saturating_sub(300)).collect()
}

/// Port of `trigger_engine_update` (`generators/engine_bridge.py:851`): `cargo update` (+ `cargo build --release`)
/// in engine/ on a background thread; progress goes to the update state.
pub fn trigger_engine_update(rebuild: bool) -> Result<Value, String> {
    let busy = update_state_lock()
        .lock()
        .map(|st| matches!(st["status"].as_str(), Some("updating" | "rebuilding")))
        .unwrap_or(false);
    if busy {
        return get_update_status();
    }
    let dir = engine_dir();
    std::thread::Builder::new()
        .name("codeforge-engine-updater".into())
        .spawn(move || {
            set_update_state("updating", "Running cargo update for Bevy, Rapier3D, mlua, and naga...");
            let mut c1 = cargo_command(&["update"]);
            c1.current_dir(&dir);
            match run_with_timeout(c1, 180) {
                Some(r1) if r1.status.success() => {}
                Some(r1) => return set_update_state("error", &cargo_failure(&r1, "cargo update failed")),
                None => return set_update_state("error", "cargo update did not finish"),
            }
            if rebuild {
                set_update_state("rebuilding", "Rebuilding native codeforge_engine binary...");
                let mut c2 = cargo_command(&["build", "--release"]);
                c2.current_dir(&dir);
                match run_with_timeout(c2, 1800) {
                    Some(r2) if r2.status.success() => {}
                    Some(r2) => return set_update_state("error", &cargo_failure(&r2, "cargo build failed")),
                    None => return set_update_state("error", "cargo build did not finish"),
                }
            }
            if let Err(e) = check_engine_updates(false) {
                return set_update_state("error", &e);
            }
            set_update_state("done", "Engine binaries updated & rebuilt cleanly!");
        })
        .map_err(|e| e.to_string())?;
    set_update_state("updating", "Started engine update...");
    get_update_status()
}

/// Port of `list_prefabs` (`generators/engine_bridge.py:901`).
pub fn list_prefabs() -> Result<Vec<Value>, String> {
    let ap = ensure_dirs();
    let mut files: Vec<PathBuf> = fs::read_dir(&ap.prefabs)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.file_name()
                .and_then(|s| s.to_str())
                .is_some_and(|s| s.ends_with(".prefab.json"))
        })
        .collect();
    files.sort();
    let mut out = Vec::new();
    for p in files {
        let Ok(raw) = fs::read_to_string(&p) else {
            continue;
        };
        let Ok(d) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
        let fallback = fname.strip_suffix(".prefab.json").unwrap_or(fname);
        let name = d
            .get("name")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or(fallback);
        let count = d
            .get("entities")
            .and_then(|v| v.as_array())
            .map_or(0, |a| a.len());
        out.push(json!({"file": fname, "name": name, "entity_count": count}));
    }
    Ok(out)
}

/// Port of `save_prefab` (`generators/engine_bridge.py:917`).
pub fn save_prefab(name: String, entities: Vec<Value>) -> Result<Value, String> {
    let ap = ensure_dirs();
    let clean = safe_name(&name, "custom_prefab")
        .replace(".prefab.json", "")
        .replace(".json", "");
    let fn_name = format!("{clean}.prefab.json");
    let p = safe_resolve_under(&ap.prefabs, &fn_name)?;
    let display = if name.is_empty() { clean } else { name };
    let payload = json!({"name": display, "entities": entities});
    let text = serde_json::to_string_pretty(&payload).unwrap_or_else(|_| "{}".to_string());
    write_text_crlf(&p, &text)?;
    Ok(json!({
        "ok": true,
        "file": fn_name,
        "name": display,
        "entity_count": entities.len(),
    }))
}

/// Port of `load_prefab` (`generators/engine_bridge.py:927`).
pub fn load_prefab(file_name: String) -> Result<Value, String> {
    let ap = ensure_dirs();
    let mut fn_name = safe_name(&file_name, "untitled");
    if !fn_name.ends_with(".prefab.json") {
        fn_name.push_str(".prefab.json");
    }
    let p = safe_resolve_under(&ap.prefabs, &fn_name)?;
    if !p.exists() {
        return Err(format!("FileNotFoundError: Prefab not found: {fn_name}"));
    }
    let raw = fs::read_to_string(&p).map_err(|e| format!("OSError: {e}"))?;
    serde_json::from_str(&raw).map_err(|e| format!("JSONDecodeError: {e}"))
}

/// Port of `list_spawnable_3d_assets` (`generators/engine_bridge.py:938`).
pub fn list_spawnable_3d_assets(
    output_root: Option<PathBuf>,
    limit: i64,
) -> Result<Vec<Value>, String> {
    let root = output_root.unwrap_or_else(|| active_paths().assets);
    if !root.exists() {
        return Ok(Vec::new());
    }
    let mut dirs: Vec<PathBuf> = fs::read_dir(&root)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .collect();
    dirs.sort();
    dirs.reverse();
    let mut items = Vec::new();
    let lim = limit.max(0) as usize;
    for d in dirs {
        if !d.is_dir() {
            continue;
        }
        let dname = d.file_name().and_then(|s| s.to_str()).unwrap_or("");
        if dname.starts_with('_') {
            continue;
        }
        let rec_p = d.join("recipe.json");
        if !rec_p.exists() {
            continue;
        }
        let Ok(raw) = fs::read_to_string(&rec_p) else {
            continue;
        };
        let Ok(m) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        let files = m.get("files").and_then(|v| v.as_object());
        let anim_glb = files
            .and_then(|f| f.get("animated_glb"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty());
        let glb = anim_glb.or_else(|| {
            files
                .and_then(|f| f.get("glb"))
                .and_then(|v| v.as_str())
                .filter(|s| !s.is_empty())
        });
        let Some(glb) = glb else {
            continue;
        };
        let spec = m.get("spec").and_then(|v| v.as_object());
        let slug = spec
            .and_then(|s| s.get("filename_slug"))
            .and_then(|v| v.as_str())
            .unwrap_or(dname);
        let prompt: String = spec
            .and_then(|s| s.get("prompt"))
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .chars()
            .take(70)
            .collect();
        let prev = m
            .get("preview_file")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(|p| format!("/output/{dname}/{p}"))
            .unwrap_or_default();
        items.push(json!({
            "id": m.get("id").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).unwrap_or(dname),
            "slug": slug,
            "prompt": prompt,
            "glb_url": format!("/output/{dname}/{glb}"),
            "preview_url": prev,
            "animated": anim_glb.is_some(),
        }));
        if items.len() >= lim {
            break;
        }
    }
    Ok(items)
}

/// Port of `export_standalone_game` (`generators/engine_bridge.py:1026`).
pub fn export_standalone_game(
    scene_name: String,
    game_name: String,
    dest_dir: Option<String>,
) -> Result<Value, String> {
    let Some(exe) = get_engine_binary()? else {
        return Err(format!(
            "FileNotFoundError: {}",
            engine_binary_missing_message()
        ));
    };
    let ap = active_paths();
    let stem = Path::new(&scene_name)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("codeforge_game");
    let safe_game = safe_name(
        if game_name.is_empty() {
            stem
        } else {
            &game_name
        },
        "codeforge_game",
    );
    let exp_dir = match dest_dir.filter(|s| !s.trim().is_empty()) {
        Some(d) => resolve_path(Path::new(&d)),
        None => base_dir()
            .join("exports")
            .join(format!("{safe_game}_standalone")),
    };
    for sub in [
        "scenes",
        "scripts",
        "assets/shaders",
        "assets/models",
        "assets/audio",
    ] {
        fs::create_dir_all(exp_dir.join(sub)).map_err(|e| format!("OSError: {e}"))?;
    }
    let mut copied = 0usize;
    let exe_name = engine_binary_name();
    fs::copy(&exe, exp_dir.join(exe_name)).map_err(|e| format!("OSError: {e}"))?;
    copied += 1;
    for (src_dir, dst_sub) in [
        (ap.scenes.clone(), "scenes"),
        (ap.scripts.clone(), "scripts"),
        (ap.shaders.clone(), "assets/shaders"),
        (shaders_dir(), "assets/shaders"),
        (models_dir(), "assets/models"),
    ] {
        if let Ok(rd) = fs::read_dir(&src_dir) {
            for e in rd.flatten() {
                let f = e.path();
                if f.is_file() {
                    let dst = exp_dir.join(dst_sub).join(e.file_name());
                    fs::copy(&f, &dst).map_err(|e| format!("OSError: {e}"))?;
                    copied += 1;
                }
            }
        }
    }
    if resolve_path(&ap.root) != resolve_path(&base_dir()) && ap.assets.is_dir() {
        for f in walk_files(&ap.assets) {
            if let Ok(rel) = f.strip_prefix(&ap.assets) {
                let hidden = rel
                    .parent()
                    .into_iter()
                    .flat_map(|p| p.components())
                    .any(|c| c.as_os_str().to_string_lossy().starts_with('.'));
                if !hidden {
                    let dst = exp_dir.join("assets").join(rel);
                    if let Some(par) = dst.parent() {
                        let _ = fs::create_dir_all(par);
                    }
                    fs::copy(&f, &dst).map_err(|e| format!("OSError: {e}"))?;
                    copied += 1;
                }
            }
        }
    }
    for f in walk_files(&ap.scripts) {
        let ext = f.extension().and_then(|e| e.to_str()).unwrap_or("");
        if (ext == "lua" || ext == "luau")
            && let Ok(rel) = f.strip_prefix(&ap.scripts)
        {
            let dst = exp_dir.join("scripts").join(rel);
            if !dst.exists() {
                if let Some(par) = dst.parent() {
                    let _ = fs::create_dir_all(par);
                }
                fs::copy(&f, &dst).map_err(|e| format!("OSError: {e}"))?;
                copied += 1;
            }
        }
    }
    let mut fn_name = safe_name(&scene_name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let bat = exp_dir.join("PLAY_GAME.bat");
    write_text_crlf(
        &bat,
        &format!("@echo off\ncd /d \"%~dp0\"\n\"{exe_name}\" --scene \"scenes\\{fn_name}\"\n"),
    )?;
    Ok(json!({
        "ok": true,
        "export_dir": strip_unc(&exp_dir),
        "launcher": strip_unc(&bat),
        "files_copied": copied,
    }))
}

/// Port of `export_web_game` (`generators/engine_bridge.py:1063`).
pub fn export_web_game(
    scene_name: String,
    game_name: String,
    dest_dir: Option<String>,
) -> Result<Value, String> {
    let ap = active_paths();
    let mut fn_name = safe_name(&scene_name, "default_scene.json");
    if !fn_name.ends_with(".json") {
        fn_name.push_str(".json");
    }
    let scene_path = ap.scenes.join(&fn_name);
    if !scene_path.exists() {
        let names = list_scenes().unwrap_or_default();
        return Err(format!(
            "FileNotFoundError: Scene not found: {fn_name} (scenes: {})",
            if names.is_empty() {
                "none".to_string()
            } else {
                names.join(", ")
            }
        ));
    }
    let stem = Path::new(&scene_name)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("codeforge_game");
    let safe_game = safe_name(
        if game_name.is_empty() {
            stem
        } else {
            &game_name
        },
        "codeforge_game",
    );
    let exp_dir = match dest_dir.filter(|s| !s.trim().is_empty()) {
        Some(d) => resolve_path(Path::new(&d)),
        None => base_dir().join("exports").join(format!("{safe_game}_web")),
    };
    fs::create_dir_all(&exp_dir).map_err(|e| format!("OSError: {e}"))?;
    let mut copied = 0usize;
    let bd = base_dir();
    for (src, dst) in WEB_PLAYER_FILES {
        let s = bd.join(src);
        if !s.exists() {
            return Err(format!("FileNotFoundError: Web player file missing: {src}"));
        }
        let d = exp_dir.join(dst);
        if let Some(par) = d.parent() {
            fs::create_dir_all(par).map_err(|e| format!("OSError: {e}"))?;
        }
        fs::copy(&s, &d).map_err(|e| format!("OSError: {e}"))?;
        copied += 1;
    }
    fs::create_dir_all(exp_dir.join("scenes")).map_err(|e| format!("OSError: {e}"))?;
    if let Ok(rd) = fs::read_dir(&ap.scenes) {
        for e in rd.flatten() {
            let f = e.path();
            if f.extension().and_then(|s| s.to_str()) == Some("json") {
                fs::copy(&f, exp_dir.join("scenes").join(e.file_name()))
                    .map_err(|e| format!("OSError: {e}"))?;
                copied += 1;
            }
        }
    }
    let mut scripts = Vec::new();
    let mut script_files: Vec<PathBuf> = walk_files(&ap.scripts)
        .into_iter()
        .filter(|f| matches!(f.extension().and_then(|e| e.to_str()), Some("lua" | "luau")))
        .collect();
    script_files.sort();
    for f in script_files {
        if let Ok(rel) = f.strip_prefix(&ap.scripts) {
            if rel
                .components()
                .any(|c| c.as_os_str().to_string_lossy().starts_with('.'))
            {
                continue;
            }
            let d = exp_dir.join("scripts").join(rel);
            if let Some(par) = d.parent() {
                let _ = fs::create_dir_all(par);
            }
            fs::copy(&f, &d).map_err(|e| format!("OSError: {e}"))?;
            scripts.push(rel.to_string_lossy().replace('\\', "/"));
            copied += 1;
        }
    }
    let assets = exp_dir.join("assets");
    if models_dir().exists() {
        let _ = fs::create_dir_all(assets.join("models"));
        if let Ok(rd) = fs::read_dir(models_dir()) {
            for e in rd.flatten() {
                let f = e.path();
                if f.is_file() {
                    fs::copy(&f, assets.join("models").join(e.file_name()))
                        .map_err(|e| format!("OSError: {e}"))?;
                    copied += 1;
                }
            }
        }
    }
    if resolve_path(&ap.root) != resolve_path(&bd) && ap.assets.is_dir() {
        for f in walk_files(&ap.assets) {
            if let Ok(rel) = f.strip_prefix(&ap.assets) {
                let hidden = rel
                    .parent()
                    .into_iter()
                    .flat_map(|p| p.components())
                    .any(|c| c.as_os_str().to_string_lossy().starts_with('.'));
                if !hidden {
                    let d = assets.join(rel);
                    if let Some(par) = d.parent() {
                        let _ = fs::create_dir_all(par);
                    }
                    fs::copy(&f, &d).map_err(|e| format!("OSError: {e}"))?;
                    copied += 1;
                }
            }
        }
    }
    let mut data = Vec::new();
    let data_dir = assets.join("data");
    if data_dir.is_dir() {
        for f in walk_files(&data_dir) {
            if f.extension().and_then(|s| s.to_str()) == Some("json")
                && let Ok(rel) = f.strip_prefix(&assets)
            {
                data.push(rel.to_string_lossy().replace('\\', "/"));
            }
        }
        data.sort();
    }
    let scene_raw = fs::read_to_string(&scene_path).unwrap_or_default();
    let title = if !game_name.trim().is_empty() {
        game_name.trim().to_string()
    } else {
        serde_json::from_str::<Value>(&scene_raw)
            .ok()
            .and_then(|v| {
                v.get("window_title")
                    .and_then(|t| t.as_str())
                    .map(String::from)
            })
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| safe_game.clone())
    };
    let game_json = json!({
        "title": title,
        "scene": format!("scenes/{fn_name}"),
        "scripts": scripts,
        "data": data,
    });
    write_text_crlf(
        &exp_dir.join("game.json"),
        &serde_json::to_string_pretty(&game_json).unwrap_or_else(|_| "{}".to_string()),
    )?;
    let bat = exp_dir.join("PLAY_WEB.bat");
    write_text_crlf(
        &bat,
        "@echo off\ncd /d \"%~dp0\"\npowershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0serve.ps1\"\n",
    )?;
    let mut used = scene_raw;
    for s in &scripts {
        if let Ok(sc) = fs::read_to_string(exp_dir.join("scripts").join(s)) {
            used.push_str(&sc);
        }
    }
    let warnings: Vec<&str> = WEB_UNSUPPORTED
        .iter()
        .filter(|(k, _)| used.contains(k))
        .map(|(_, msg)| *msg)
        .collect();
    Ok(json!({
        "ok": true,
        "export_dir": strip_unc(&exp_dir),
        "launcher": strip_unc(&bat),
        "index": strip_unc(&exp_dir.join("index.html")),
        "files_copied": copied,
        "scripts": scripts.len(),
        "warnings": warnings,
    }))
}

#[cfg(test)]
mod engine_binary_tests {
    use super::*;

    fn scratch_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "codeforge-engine-binary-{tag}-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn touch(path: &Path, bytes: &[u8]) {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).unwrap();
        }
        fs::write(path, bytes).unwrap();
    }

    #[test]
    fn prebuilt_binaries_win_and_no_toolchain_is_needed() {
        let base = scratch_dir("lookup");
        let eng = base.join("engine");
        let name = engine_binary_name();

        // Nothing installed yet: no binary, but an error message that says what to do.
        assert_eq!(find_engine_binary(&eng, None), None);
        let missing = engine_binary_missing_message_for(None);
        assert!(missing.contains("Native engine binary not found"), "{missing}");
        assert!(missing.contains("GitHub Releases"), "{missing}");
        assert!(missing.contains("CODEFORGE_ENGINE_BIN"), "{missing}");
        assert!(missing.contains("cargo build --release"), "{missing}");
        assert!(missing.contains(name), "{missing}");

        // Cargo output fallback: release wins unless debug is clearly newer.
        let rel = eng.join("target").join("release").join(name);
        let dbg = eng.join("target").join("debug").join(name);
        touch(&rel, b"release");
        assert_eq!(find_engine_binary(&eng, None), Some(rel.clone()));
        touch(&dbg, b"debug");
        let old = SystemTime::now() - std::time::Duration::from_secs(600);
        fs::File::options()
            .write(true)
            .open(&rel)
            .unwrap()
            .set_modified(old)
            .unwrap();
        assert_eq!(find_engine_binary(&eng, None), Some(dbg));

        // A prebuilt binary in engine/ beats every Cargo build.
        let prebuilt = eng.join(name);
        touch(&prebuilt, b"prebuilt");
        assert_eq!(find_engine_binary(&eng, None), Some(prebuilt.clone()));

        // engine/bin/<binary> and engine/prebuilt/<binary> are checked too.
        fs::remove_file(&prebuilt).unwrap();
        let in_bin = eng.join("bin").join(name);
        touch(&in_bin, b"bin");
        assert_eq!(find_engine_binary(&eng, None), Some(in_bin.clone()));
        fs::remove_file(&in_bin).unwrap();
        let in_prebuilt = eng.join("prebuilt").join(name);
        touch(&in_prebuilt, b"prebuilt-dir");
        assert_eq!(find_engine_binary(&eng, None), Some(in_prebuilt.clone()));

        // CODEFORGE_ENGINE_BIN: a file path, then a folder holding the binary.
        let custom = base.join("downloads").join("my_engine.exe");
        touch(&custom, b"custom");
        assert_eq!(
            find_engine_binary(&eng, Some(custom.to_str().unwrap())),
            Some(custom.clone())
        );
        let folder = base.join("release-folder");
        let folder_bin = folder.join(name);
        touch(&folder_bin, b"folder");
        assert_eq!(
            find_engine_binary(&eng, Some(folder.to_str().unwrap())),
            Some(folder_bin)
        );

        // A stale override still falls through to the installed binary and explains itself.
        let stale = base.join("missing-engine.exe");
        let msg = engine_binary_missing_message_for(Some(stale.to_str().unwrap()));
        assert!(msg.contains("does not point to a file"), "{msg}");
        assert_eq!(
            find_engine_binary(&eng, Some(stale.to_str().unwrap())),
            Some(in_prebuilt)
        );

        let _ = fs::remove_dir_all(&base);
    }
}
