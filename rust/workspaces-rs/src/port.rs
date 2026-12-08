//! The Rust port of `generators/workspaces.py`.
//!
//! Multi-workspace manager: every workspace except `default` gets its own
//! `workspaces/<id>/{assets,scenes,scripts,shaders,prefabs,levels}` tree; `default` maps to the
//! original root `output/`, `levels/` and `engine/` folders. The registry is `workspaces.json`.
//!
//! Byte-for-byte behaviour kept from Python:
//! - the registry and seeded files are written as `json.dumps(indent=2)` (ASCII escapes, `": "`),
//!   in text mode, so `\n` becomes `\r\n` on Windows;
//! - paths print as `pathlib` prints them (backslashes on Windows, no trailing separator);
//! - errors carry the Python exception type: `ValueError`, `FileNotFoundError`.

#![forbid(unsafe_code)]

mod pinned;

use serde_json::{Map, Value, json};
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

// ---------------------------------------------------------------------------------------------
// Paths (module globals of the original: BASE_DIR, WORKSPACES_ROOT, REGISTRY_PATH, _INITIAL_*)
// ---------------------------------------------------------------------------------------------

/// Python `str(Path(s))` on this platform: separators normalised, `.` parts and doubled
/// separators dropped, no trailing separator.
pub fn py_path_str(s: &str) -> String {
    if !cfg!(windows) {
        let abs = s.starts_with('/');
        let parts: Vec<&str> = s
            .split('/')
            .filter(|p| !p.is_empty() && *p != ".")
            .collect();
        let mut out = String::new();
        if abs {
            out.push('/');
        }
        out.push_str(&parts.join("/"));
        if out.is_empty() {
            out.push('.');
        }
        return out;
    }
    let s = s.replace('/', "\\");
    let (prefix, rest) = if let Some(r) = s.strip_prefix("\\\\?\\") {
        ("\\\\?\\".to_string(), r.to_string())
    } else if s.len() >= 2 && s.as_bytes()[1] == b':' {
        let drive = s[..2].to_string();
        let r = &s[2..];
        if r.starts_with('\\') {
            (format!("{drive}\\"), r.to_string())
        } else {
            (drive, r.to_string())
        }
    } else if s.starts_with('\\') {
        ("\\".to_string(), s.clone())
    } else {
        (String::new(), s.clone())
    };
    let parts: Vec<&str> = rest
        .split('\\')
        .filter(|p| !p.is_empty() && *p != ".")
        .collect();
    let out = format!("{prefix}{}", parts.join("\\"));
    if out.is_empty() { ".".into() } else { out }
}

fn strip_verbatim(p: PathBuf) -> PathBuf {
    let s = p.to_string_lossy().to_string();
    match s.strip_prefix("\\\\?\\") {
        Some(r) if !r.starts_with("UNC\\") => PathBuf::from(r),
        _ => p,
    }
}

fn looks_like_root(dir: &Path) -> bool {
    dir.join("web").join("index.html").is_file() && dir.join("skills").is_dir()
}

/// The CodeForge folder (`BASE_DIR`): `CODEFORGE_BASE_DIR`, else the nearest folder holding
/// `web/index.html` and `skills/`, searched up from the working directory, then from the program.
pub fn base_dir() -> PathBuf {
    static BASE: OnceLock<PathBuf> = OnceLock::new();
    BASE.get_or_init(|| {
        if let Ok(v) = std::env::var("CODEFORGE_BASE_DIR")
            && !v.trim().is_empty()
        {
            return PathBuf::from(py_path_str(v.trim()));
        }
        let mut starts = Vec::new();
        if let Ok(cwd) = std::env::current_dir() {
            starts.push(cwd);
        }
        if let Ok(exe) = std::env::current_exe() {
            starts.push(exe);
        }
        for s in starts {
            let s = strip_verbatim(std::fs::canonicalize(&s).unwrap_or(s));
            for dir in s.ancestors() {
                if looks_like_root(dir) {
                    return PathBuf::from(py_path_str(&dir.to_string_lossy()));
                }
            }
        }
        std::env::current_dir().unwrap_or_default()
    })
    .clone()
}

fn workspaces_root() -> PathBuf {
    base_dir().join("workspaces")
}

fn registry_path() -> PathBuf {
    base_dir().join("workspaces.json")
}

fn env_dir(var: &str, fallback: &str) -> PathBuf {
    match std::env::var(var) {
        Ok(v) if !v.is_empty() => PathBuf::from(py_path_str(&v)),
        _ => base_dir().join(fallback),
    }
}

/// `_INITIAL_OUTPUT_DIR`: read once, when the module is first used, like the Python import.
fn initial_output_dir() -> PathBuf {
    static P: OnceLock<PathBuf> = OnceLock::new();
    P.get_or_init(|| env_dir("CODEFORGE_OUTPUT_DIR", "output"))
        .clone()
}

fn initial_levels_dir() -> PathBuf {
    static P: OnceLock<PathBuf> = OnceLock::new();
    P.get_or_init(|| env_dir("CODEFORGE_LEVELS_DIR", "levels"))
        .clone()
}

pub fn path_str(p: &Path) -> String {
    py_path_str(&p.to_string_lossy())
}

// ---------------------------------------------------------------------------------------------
// Python-compatible text and JSON writing
// ---------------------------------------------------------------------------------------------

/// `json.dumps(value, indent=2)` with the default `ensure_ascii=True`.
pub fn py_json_dumps_indent2(value: &Value) -> String {
    let mut out = String::new();
    write_py_json(value, 0, &mut out);
    out
}

fn write_py_str(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 || (c as u32) > 0x7e => {
                let mut buf = [0u16; 2];
                for unit in c.encode_utf16(&mut buf) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

/// Python `float.__repr__` (shortest round-trip, `.0` on integral values, `e-07` exponents).
pub fn py_float_repr(f: f64) -> String {
    if f.is_nan() {
        return "NaN".into();
    }
    if f.is_infinite() {
        return if f > 0.0 {
            "Infinity".into()
        } else {
            "-Infinity".into()
        };
    }
    if f == f.trunc() && f.abs() < 1e16 {
        return format!("{f:.1}");
    }
    let s = format!("{f:?}");
    if let Some(i) = s.find('e') {
        let (m, e) = s.split_at(i);
        let e = &e[1..];
        let (sign, digits) = if let Some(d) = e.strip_prefix('-') {
            ("-", d)
        } else {
            ("+", e)
        };
        return format!("{m}e{sign}{digits:0>2}");
    }
    s
}

fn write_py_json(v: &Value, depth: usize, out: &mut String) {
    let ind = |d: usize| "  ".repeat(d);
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => {
            if n.is_f64() {
                out.push_str(&py_float_repr(n.as_f64().unwrap_or(0.0)));
            } else {
                out.push_str(&n.to_string());
            }
        }
        Value::String(s) => write_py_str(s, out),
        Value::Array(a) => {
            if a.is_empty() {
                out.push_str("[]");
                return;
            }
            out.push_str("[\n");
            for (i, x) in a.iter().enumerate() {
                out.push_str(&ind(depth + 1));
                write_py_json(x, depth + 1, out);
                if i + 1 < a.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&ind(depth));
            out.push(']');
        }
        Value::Object(o) => {
            if o.is_empty() {
                out.push_str("{}");
                return;
            }
            out.push_str("{\n");
            for (i, (k, x)) in o.iter().enumerate() {
                out.push_str(&ind(depth + 1));
                write_py_str(k, out);
                out.push_str(": ");
                write_py_json(x, depth + 1, out);
                if i + 1 < o.len() {
                    out.push(',');
                }
                out.push('\n');
            }
            out.push_str(&ind(depth));
            out.push('}');
        }
    }
}

/// `Path.write_text(text, encoding="utf-8")`: text mode, so `\n` is written as the platform's
/// line ending.
pub fn py_write_text(path: &Path, text: &str) -> std::io::Result<()> {
    let data = if cfg!(windows) {
        text.replace('\n', "\r\n")
    } else {
        text.to_string()
    };
    std::fs::write(path, data)
}

/// `Path.read_text(encoding="utf-8")`: universal newlines.
pub fn py_read_text(path: &Path) -> std::io::Result<String> {
    let raw = std::fs::read(path)?;
    let s = String::from_utf8(raw)
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
    Ok(s.replace("\r\n", "\n").replace('\r', "\n"))
}

/// `time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time()))`.
///
/// The C runtime's `localtime` honours a `TZ` of UTC/GMT (rust-anything sets `TZ=UTC` while it
/// pins the clock); otherwise it is the system's local time.
pub fn local_timestamp() -> String {
    use chrono::TimeZone;
    let secs = pinned::now_secs();
    let whole = secs.floor() as i64;
    let utc_tz = std::env::var("TZ")
        .map(|t| {
            matches!(
                t.trim(),
                "UTC" | "UTC0" | "GMT" | "GMT0" | "Etc/UTC" | "UTC+0" | "UTC-0"
            )
        })
        .unwrap_or(false);
    let fmt = "%Y-%m-%d %H:%M:%S";
    if utc_tz {
        chrono::Utc
            .timestamp_opt(whole, 0)
            .single()
            .map(|t| t.format(fmt).to_string())
            .unwrap_or_default()
    } else {
        chrono::Local
            .timestamp_opt(whole, 0)
            .single()
            .map(|t| t.format(fmt).to_string())
            .unwrap_or_default()
    }
}

// ---------------------------------------------------------------------------------------------
// The workspace override (Python ContextVar `_WORKSPACE_OVERRIDE`)
// ---------------------------------------------------------------------------------------------

thread_local! {
    static OVERRIDE: RefCell<Option<String>> = const { RefCell::new(None) };
}

/// `use_workspace(id)`: runs `f` with `id` pinned as the workspace, without changing the active one.
pub fn use_workspace<T>(workspace_id: &str, f: impl FnOnce() -> T) -> T {
    struct Reset(Option<String>);
    impl Drop for Reset {
        fn drop(&mut self) {
            let prev = self.0.take();
            OVERRIDE.with(|o| *o.borrow_mut() = prev);
        }
    }
    let prev = OVERRIDE.with(|o| o.replace(Some(workspace_id.to_string())));
    let _reset = Reset(prev);
    f()
}

// ---------------------------------------------------------------------------------------------
// Registry
// ---------------------------------------------------------------------------------------------

fn slugify(name: &str) -> String {
    let lowered = name.trim().to_lowercase();
    let mut s = String::new();
    let mut in_run = false;
    for c in lowered.chars() {
        if c.is_ascii_alphanumeric() {
            s.push(c);
            in_run = false;
        } else if !in_run {
            s.push('_');
            in_run = true;
        }
    }
    let cut: String = s.trim_matches('_').chars().take(40).collect();
    if cut.is_empty() {
        "workspace".into()
    } else {
        cut
    }
}

fn default_workspace_meta() -> Value {
    json!({
        "id": "default",
        "name": "Default Studio",
        "description": "Primary CodeForge workspace (output/, levels/, engine/)",
        "created_at": local_timestamp(),
        "builtin": true,
    })
}

fn default_registry() -> Value {
    json!({ "active_workspace": "default", "workspaces": { "default": default_workspace_meta() } })
}

fn os_error(e: &std::io::Error, p: &Path) -> String {
    let kind = match e.kind() {
        std::io::ErrorKind::NotFound => "FileNotFoundError",
        std::io::ErrorKind::PermissionDenied => "PermissionError",
        _ => "OSError",
    };
    format!("{kind}: {e}: '{}'", path_str(p))
}

/// Port of `save_workspaces`.
pub fn save_workspaces(data: &Value) -> Result<(), String> {
    let reg = registry_path();
    py_write_text(&reg, &py_json_dumps_indent2(data)).map_err(|e| os_error(&e, &reg))
}

/// Port of `load_workspaces` (`generators/workspaces.py:53`).
pub fn load_workspaces() -> Result<Value, String> {
    let reg = registry_path();
    if !reg.exists() {
        let data = default_registry();
        save_workspaces(&data)?;
        return Ok(data);
    }
    let parsed = py_read_text(&reg)
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(&t).ok());
    let Some(mut data) = parsed else {
        return Ok(default_registry());
    };
    // Python indexes the value as a dict; anything else raises, and the `except` returns the
    // default registry.
    let Some(obj) = data.as_object_mut() else {
        return Ok(default_registry());
    };
    let has_default = obj
        .get("workspaces")
        .and_then(Value::as_object)
        .is_some_and(|w| w.contains_key("default"));
    if !has_default {
        match obj.get_mut("workspaces") {
            None => {
                obj.insert(
                    "workspaces".into(),
                    json!({ "default": default_workspace_meta() }),
                );
            }
            Some(Value::Object(w)) => {
                w.insert("default".into(), default_workspace_meta());
            }
            Some(_) => return Ok(default_registry()),
        }
    }
    let Some(ws) = obj.get("workspaces").and_then(Value::as_object) else {
        return Ok(default_registry());
    };
    let active_ok = match obj.get("active_workspace") {
        Some(Value::String(a)) => ws.contains_key(a),
        _ => false,
    };
    if !active_ok {
        obj.insert("active_workspace".into(), json!("default"));
    }
    Ok(data)
}

/// Port of `pinned_workspace` (`generators/workspaces.py:87`).
pub fn pinned_workspace() -> Result<Option<String>, String> {
    Ok(OVERRIDE.with(|o| o.borrow().clone()))
}

fn paths_for(wid: &str) -> Vec<(&'static str, PathBuf)> {
    if wid == "default" {
        let eng = base_dir().join("engine");
        vec![
            ("root", base_dir()),
            ("assets", initial_output_dir()),
            ("scenes", eng.join("scenes")),
            ("scripts", eng.join("scripts")),
            ("shaders", eng.join("assets").join("shaders")),
            ("prefabs", eng.join("prefabs")),
            ("levels", initial_levels_dir()),
        ]
    } else {
        let w = workspaces_root().join(wid);
        vec![
            ("root", w.clone()),
            ("assets", w.join("assets")),
            ("scenes", w.join("scenes")),
            ("scripts", w.join("scripts")),
            ("shaders", w.join("shaders")),
            ("prefabs", w.join("prefabs")),
            ("levels", w.join("levels")),
        ]
    }
}

fn truthy_str(v: Option<&Value>) -> Option<String> {
    match v {
        Some(Value::String(s)) if !s.is_empty() => Some(s.clone()),
        _ => None,
    }
}

/// Resolved folders of a workspace, creating every folder but the root, as `get_workspace_paths`.
pub fn workspace_paths(workspace_id: Option<&str>) -> Result<Vec<(&'static str, PathBuf)>, String> {
    let reg = load_workspaces()?;
    let ws = reg
        .get("workspaces")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    let pinned = pinned_workspace()?;
    let mut wid = workspace_id
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or(pinned.filter(|s| !s.is_empty()))
        .or_else(|| truthy_str(reg.get("active_workspace")))
        .unwrap_or_else(|| "default".into());
    if !ws.contains_key(&wid) {
        wid = "default".into();
    }
    let paths = paths_for(&wid);
    for (k, p) in &paths {
        if *k != "root" {
            std::fs::create_dir_all(p).map_err(|e| os_error(&e, p))?;
        }
    }
    Ok(paths)
}

/// One folder of a workspace (`get_workspace_paths(wid)[key]`).
pub fn workspace_path(workspace_id: Option<&str>, key: &str) -> Result<PathBuf, String> {
    Ok(get(&workspace_paths(workspace_id)?, key))
}

fn paths_json(paths: &[(&'static str, PathBuf)]) -> Value {
    let mut m = Map::new();
    for (k, p) in paths {
        m.insert((*k).to_string(), json!({ "$path": path_str(p) }));
    }
    Value::Object(m)
}

fn paths_plain(paths: &[(&'static str, PathBuf)]) -> Value {
    let mut m = Map::new();
    for (k, p) in paths {
        m.insert((*k).to_string(), json!(path_str(p)));
    }
    Value::Object(m)
}

/// Port of `get_workspace_paths` (`generators/workspaces.py:92`).
///
/// `workspace_id` defaults to `None` in the source.
pub fn get_workspace_paths(workspace_id: Option<String>) -> Result<Value, String> {
    Ok(paths_json(&workspace_paths(workspace_id.as_deref())?))
}

fn get(paths: &[(&'static str, PathBuf)], key: &str) -> PathBuf {
    paths
        .iter()
        .find(|(k, _)| *k == key)
        .map(|(_, p)| p.clone())
        .unwrap_or_default()
}

fn seed_workspace_starters(paths: &[(&'static str, PathBuf)], ws_name: &str) -> Result<(), String> {
    let default_scene = get(paths, "scenes").join("default_scene.json");
    if !default_scene.exists() {
        let scene = json!({
            "name": format!("{ws_name} — Main Scene"),
            "version": 2,
            "gravity": [0.0, -9.81, 0.0],
            "ambient_light": 0.45,
            "sky_color": [0.07, 0.10, 0.16],
            "fog_density": 0.0,
            "fog_color": [0.07, 0.10, 0.16],
            "lua_scripts": ["scripts/game_rules.lua"],
            "wgsl_shader": "shaders/codeforge_custom.wgsl",
            "nav_waypoints": [],
            "entities": [
                {
                    "name": "ground",
                    "kind": "box",
                    "visible": true,
                    "position": [0.0, -0.5, 0.0],
                    "rotation": [0.0, 0.0, 0.0],
                    "scale": [32.0, 1.0, 32.0],
                    "color": [0.18, 0.21, 0.25, 1.0],
                    "physics": "static",
                    "shader": "standard",
                },
                {
                    "name": "player_spawn",
                    "kind": "player",
                    "visible": true,
                    "position": [0.0, 1.7, 6.0],
                    "rotation": [0.0, 0.0, 0.0],
                    "scale": [1.0, 1.0, 1.0],
                    "physics": "character",
                },
            ],
        });
        py_write_text(&default_scene, &py_json_dumps_indent2(&scene))
            .map_err(|e| os_error(&e, &default_scene))?;
    }
    let starter_lua = get(paths, "scripts").join("game_rules.lua");
    if !starter_lua.exists() {
        let text = format!(
            "-- {ws_name} — Luau Gameplay Rules\nfunction on_start()\n    cf.log(\"[Lua] {ws_name} started!\")\nend\n\nfunction on_update(dt)\nend\n"
        );
        py_write_text(&starter_lua, &text).map_err(|e| os_error(&e, &starter_lua))?;
    }
    let starter_wgsl = get(paths, "shaders").join("energy_shield.wgsl");
    if !starter_wgsl.exists() {
        let src = base_dir()
            .join("engine")
            .join("assets")
            .join("shaders")
            .join("energy_shield.wgsl");
        if src.exists() {
            copy2(&src, &starter_wgsl).map_err(|e| os_error(&e, &starter_wgsl))?;
        }
    }
    Ok(())
}

/// `shutil.copy2`: contents, permissions and the modification time.
pub fn copy2(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::copy(src, dst)?;
    if let Ok(mtime) = std::fs::metadata(src)?.modified() {
        std::fs::OpenOptions::new()
            .write(true)
            .open(dst)?
            .set_modified(mtime)?;
    }
    Ok(())
}

fn count_entries(dir: &Path, keep: impl Fn(&std::fs::DirEntry) -> bool) -> i64 {
    if !dir.exists() {
        return 0;
    }
    std::fs::read_dir(dir)
        .map(|rd| rd.filter_map(Result::ok).filter(|e| keep(e)).count() as i64)
        .unwrap_or(0)
}

/// The detailed workspace list (`list_workspaces_detailed`).
pub fn list_detailed_plain() -> Result<Value, String> {
    let reg = load_workspaces()?;
    let active = reg.get("active_workspace").cloned().unwrap_or(Value::Null);
    let ws = reg
        .get("workspaces")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    let mut out = Vec::new();
    for (wid, meta) in &ws {
        let paths = workspace_paths(Some(wid))?;
        // `{**meta, ...}`: meta's keys first, then these (replacing any of the same name in place).
        let mut item = meta.as_object().cloned().unwrap_or_default();
        item.insert(
            "active".into(),
            json!(active.as_str() == Some(wid.as_str())),
        );
        // Path.iterdir: every entry that is a folder holding recipe.json.
        item.insert(
            "asset_count".into(),
            json!(count_entries(&get(&paths, "assets"), |e| e.path().is_dir()
                && e.path().join("recipe.json").exists())),
        );
        // Path.glob("*.json"): case-insensitive on Windows, files and folders alike.
        item.insert(
            "scene_count".into(),
            json!(count_entries(&get(&paths, "scenes"), |e| {
                let n = e.file_name().to_string_lossy().to_string();
                if cfg!(windows) {
                    n.to_lowercase().ends_with(".json")
                } else {
                    n.ends_with(".json")
                }
            })),
        );
        item.insert("paths".into(), paths_plain(&paths));
        out.push(Value::Object(item));
    }
    Ok(json!({ "active_workspace": active, "workspaces": out }))
}

/// Port of `list_workspaces_detailed` (`generators/workspaces.py:191`).
pub fn list_workspaces_detailed() -> Result<Value, String> {
    list_detailed_plain()
}

fn has_ws(reg: &Value, id: &str) -> bool {
    reg["workspaces"]
        .as_object()
        .is_some_and(|w| w.contains_key(id))
}

/// Port of `create_workspace` (`generators/workspaces.py:208`).
///
/// `description` defaults to `""` in the source.
pub fn create_workspace(name: String, description: String) -> Result<Value, String> {
    let mut reg = load_workspaces()?;
    let clean_name = name.trim().to_string();
    if clean_name.is_empty() {
        return Err("ValueError: Workspace name cannot be empty.".into());
    }
    let base_id = slugify(&clean_name);
    let mut wid = base_id.clone();
    let mut i = 2;
    while has_ws(&reg, &wid) {
        wid = format!("{base_id}_{i}");
        i += 1;
    }
    let meta = json!({
        "id": wid,
        "name": clean_name,
        "description": description.trim(),
        "created_at": local_timestamp(),
        "builtin": false,
    });
    reg["workspaces"][&wid] = meta.clone();
    reg["active_workspace"] = json!(wid);
    save_workspaces(&reg)?;
    let paths = workspace_paths(Some(&wid))?;
    seed_workspace_starters(&paths, &clean_name)?;
    Ok(json!({ "ok": true, "workspace": meta, "paths": paths_plain(&paths) }))
}

/// Port of `rename_workspace` (`generators/workspaces.py:233`).
pub fn rename_workspace(workspace_id: String, new_name: String) -> Result<Value, String> {
    let mut reg = load_workspaces()?;
    if !has_ws(&reg, &workspace_id) {
        return Err(format!(
            "FileNotFoundError: Workspace not found: {workspace_id}"
        ));
    }
    let clean_name = new_name.trim().to_string();
    if clean_name.is_empty() {
        return Err("ValueError: New workspace name cannot be empty.".into());
    }
    reg["workspaces"][&workspace_id]["name"] = json!(clean_name);
    save_workspaces(&reg)?;
    Ok(json!({ "ok": true, "workspace": reg["workspaces"][&workspace_id] }))
}

/// Port of `select_workspace` (`generators/workspaces.py:245`).
pub fn select_workspace(workspace_id: String) -> Result<Value, String> {
    let mut reg = load_workspaces()?;
    if !has_ws(&reg, &workspace_id) {
        return Err(format!(
            "FileNotFoundError: Workspace not found: {workspace_id}"
        ));
    }
    reg["active_workspace"] = json!(workspace_id);
    save_workspaces(&reg)?;
    let paths = workspace_paths(Some(&workspace_id))?;
    Ok(json!({
        "ok": true,
        "active_workspace": workspace_id,
        "workspace": reg["workspaces"][&workspace_id],
        "paths": paths_plain(&paths),
    }))
}

/// Port of `remove_workspace` (`generators/workspaces.py:255`).
///
/// `delete_files` defaults to `False` in the source.
pub fn remove_workspace(workspace_id: String, delete_files: bool) -> Result<Value, String> {
    let mut reg = load_workspaces()?;
    if workspace_id == "default" {
        return Err("ValueError: Cannot remove the built-in Default Studio workspace.".into());
    }
    let Some(removed) = reg["workspaces"]
        .as_object_mut()
        .and_then(|w| w.shift_remove(&workspace_id))
    else {
        return Err(format!(
            "FileNotFoundError: Workspace not found: {workspace_id}"
        ));
    };
    if reg.get("active_workspace").and_then(Value::as_str) == Some(workspace_id.as_str()) {
        reg["active_workspace"] = json!("default");
    }
    save_workspaces(&reg)?;
    let wdir = workspaces_root().join(&workspace_id);
    if delete_files && wdir.exists() {
        let _ = std::fs::remove_dir_all(&wdir);
    }
    Ok(json!({
        "ok": true,
        "removed": removed,
        "active_workspace": reg["active_workspace"],
        "deleted_files": delete_files,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slugify_matches_python() {
        assert_eq!(slugify("  Zombie Café — Night  "), "zombie_caf_night");
        assert_eq!(slugify("Test World"), "test_world");
        assert_eq!(slugify("!!!"), "workspace");
        assert_eq!(slugify(&"a".repeat(50)).len(), 40);
    }

    #[test]
    fn json_like_python() {
        let v = json!({"a": [1, 2.0, -9.81], "b": {}, "c": [], "d": "é—x"});
        assert_eq!(
            py_json_dumps_indent2(&v),
            "{\n  \"a\": [\n    1,\n    2.0,\n    -9.81\n  ],\n  \"b\": {},\n  \"c\": [],\n  \"d\": \"\\u00e9\\u2014x\"\n}"
        );
    }

    #[test]
    fn paths_like_pathlib() {
        if cfg!(windows) {
            assert_eq!(py_path_str("C:/a//b/./c/"), "C:\\a\\b\\c");
            assert_eq!(py_path_str("D:\\x y\\z"), "D:\\x y\\z");
        }
    }
}
