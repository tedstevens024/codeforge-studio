//! The Rust port of `generators/projects.py`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use workspaces_rs::port::{base_dir, path_str, py_json_dumps_indent2, py_read_text, py_write_text};

/// `PROJECTS_PATH = BASE_DIR / "projects.json"`.
fn projects_path() -> PathBuf {
    base_dir().join("projects.json")
}

fn os_error(e: &std::io::Error, p: &Path) -> String {
    let kind = match e.kind() {
        std::io::ErrorKind::NotFound => "FileNotFoundError",
        std::io::ErrorKind::PermissionDenied => "PermissionError",
        _ => "OSError",
    };
    format!("{kind}: {e}: '{}'", path_str(p))
}

fn default_projects() -> Value {
    json!({
        "active_project": "default",
        "projects": {
            "default": {
                "name": "Default Workspace",
                "style_bible": {
                    "enabled": false,
                    "art_style": "gritty realistic PS3",
                    "palette": ["#687078", "#8e4034", "#d6a428"],
                    "pixel_density": "512px",
                    "notes": "Consistent gritty lighting and weathered metallic wear.",
                },
            }
        },
    })
}

/// Python truthiness of a JSON value (`name or existing["name"]`).
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|f| f != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// Python `repr(str)` for a KeyError message.
fn py_repr(s: &str) -> String {
    if s.contains('\'') && !s.contains('"') {
        format!("\"{s}\"")
    } else {
        format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
    }
}

/// Port of `load_projects` (`generators/projects.py:56`).
pub fn load_projects() -> Result<serde_json::Value, String> {
    let path = projects_path();
    if path.exists()
        && let Some(v) = py_read_text(&path).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok())
    {
        return Ok(v);
    }
    let default = default_projects();
    py_write_text(&path, &py_json_dumps_indent2(&default)).map_err(|e| os_error(&e, &path))?;
    Ok(default)
}

/// Port of `save_projects` (`generators/projects.py:81`).
pub fn save_projects(data: serde_json::Value) -> Result<serde_json::Value, String> {
    let path = projects_path();
    py_write_text(&path, &py_json_dumps_indent2(&data)).map_err(|e| os_error(&e, &path))?;
    Ok(data)
}

/// Port of `create_or_update_project` (`generators/projects.py:86`).
///
/// `style_bible` defaults to `None` in the source.
pub fn create_or_update_project(
    project_id: String,
    name: String,
    style_bible: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let mut data = load_projects()?;
    let lowered = project_id.to_lowercase();
    let mapped: String = lowered.chars().map(|c| if c.is_alphanumeric() || c == '_' { c } else { '_' }).collect();
    let trimmed = mapped.trim_matches('_');
    let pid = if trimmed.is_empty() { "project".to_string() } else { trimmed.to_string() };
    let Some(obj) = data.as_object_mut() else {
        return Err("TypeError: list indices must be integers or slices, not str".into());
    };
    let Some(projects) = obj.get_mut("projects").and_then(Value::as_object_mut) else {
        return Err(format!("KeyError: {}", py_repr("projects")));
    };
    let mut existing = projects.get(&pid).cloned().unwrap_or_else(|| {
        json!({"name": name, "style_bible": {"enabled": false, "art_style": "", "palette": [], "notes": ""}})
    });
    if let Some(e) = existing.as_object_mut() {
        if !name.is_empty() {
            e.insert("name".into(), Value::String(name.clone()));
        } else if !e.contains_key("name") {
            // `name or existing["name"]` reads the old name, which must exist.
            return Err(format!("KeyError: {}", py_repr("name")));
        }
        if let Some(sb) = style_bible {
            e.insert("style_bible".into(), sb);
        }
    }
    projects.insert(pid.clone(), existing);
    obj.insert("active_project".into(), Value::String(pid));
    save_projects(data)
}

/// Port of `snapshot_asset_version` (`generators/projects.py:102`).
///
/// `label` defaults to `"edit"` in the source.
pub fn snapshot_asset_version(
    asset_dir: std::path::PathBuf,
    label: String,
) -> Result<String, String> {
    let _ = (&asset_dir, &label);
    unimplemented!("port `snapshot_asset_version` from generators/projects.py")
}

/// Port of `list_asset_versions` (`generators/projects.py:114`).
pub fn list_asset_versions(asset_dir: std::path::PathBuf) -> Result<Vec<String>, String> {
    let hist = asset_dir.join("history");
    if !hist.exists() {
        return Ok(Vec::new());
    }
    let mut names: Vec<String> = std::fs::read_dir(&hist)
        .map_err(|e| os_error(&e, &hist))?
        .filter_map(Result::ok)
        .filter(|e| e.path().is_dir())
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    // Python sorts str by code point; Rust's String order is the same for valid UTF-8.
    names.sort();
    names.reverse();
    Ok(names)
}

/// Port of `restore_asset_version` (`generators/projects.py:121`).
pub fn restore_asset_version(
    asset_dir: std::path::PathBuf,
    ver_id: String,
) -> Result<serde_json::Value, String> {
    let _ = (&asset_dir, &ver_id);
    unimplemented!("port `restore_asset_version` from generators/projects.py")
}

/// Port of `export_with_engine_preset` (`generators/projects.py:136`).
///
/// `engine_preset` defaults to `"raw"` in the source.
pub fn export_with_engine_preset(
    asset_dir: std::path::PathBuf,
    manifest: serde_json::Value,
    dest_folder: std::path::PathBuf,
    engine_preset: String,
) -> Result<serde_json::Value, String> {
    let _ = (&asset_dir, &manifest, &dest_folder, &engine_preset);
    unimplemented!("port `export_with_engine_preset` from generators/projects.py")
}

/// Port of `create_batch_zip` (`generators/projects.py:276`).
///
/// `output_root` defaults to `OUTPUT_DIR` in the source.
pub fn create_batch_zip(
    asset_ids: Vec<String>,
    out_zip: std::path::PathBuf,
    output_root: Option<std::path::PathBuf>,
) -> Result<std::path::PathBuf, String> {
    let _ = (&asset_ids, &out_zip, &output_root);
    unimplemented!("port `create_batch_zip` from generators/projects.py")
}

/// Port of `export_codeforge_recipe` (`generators/projects.py:289`).
pub fn export_codeforge_recipe(
    asset_dir: std::path::PathBuf,
    manifest: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let _ = (&asset_dir, &manifest);
    unimplemented!("port `export_codeforge_recipe` from generators/projects.py")
}
