//! The Rust port of `generators/projects.py`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

mod pinned;

use codeforge_web::pyjson::dumps_indent2 as py_json_dumps_indent2;
use serde_json::{Value, json};
use std::io::Write;
use std::path::{Path, PathBuf};

fn base_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_BASE_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn path_str(p: &Path) -> String {
    let s = p.to_string_lossy();
    let s = s.strip_prefix(r"\\?\").unwrap_or(&s);
    if cfg!(windows) {
        s.replace('/', "\\")
    } else {
        s.to_string()
    }
}

fn py_write_text(path: &Path, text: &str) -> std::io::Result<()> {
    let normalized = text.replace("\r\n", "\n");
    let out = if cfg!(windows) {
        normalized.replace('\n', "\r\n")
    } else {
        normalized
    };
    std::fs::write(path, out.as_bytes())
}

fn py_read_text(path: &Path) -> std::io::Result<String> {
    let s = std::fs::read_to_string(path)?;
    Ok(s.replace("\r\n", "\n"))
}

fn copy2(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::copy(src, dst)?;
    Ok(())
}

fn local_timestamp() -> String {
    use chrono::TimeZone;
    let whole = pinned::now_secs().floor() as i64;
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

fn default_output_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_OUTPUT_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    base_dir().join("output")
}

/// Pure-Rust RFC 1321 MD5 hex digest (matches `hashlib.md5(s.encode("utf-8")).hexdigest()`).
pub fn md5_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613,
        0xfd469501, 0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193,
        0xa679438e, 0x49b40821, 0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d,
        0x02441453, 0xd8a1e681, 0xe7d3fbc8, 0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed,
        0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a, 0xfffa3942, 0x8771f681, 0x6d9d6122,
        0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70, 0x289b7ec6, 0xeaa127fa,
        0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665, 0xf4292244,
        0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
        0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb,
        0xeb86d391,
    ];
    const S: [u32; 64] = [
        7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 5, 9, 14, 20, 5, 9, 14, 20, 5,
        9, 14, 20, 5, 9, 14, 20, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 6, 10,
        15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
    ];
    let mut msg = data.to_vec();
    let bit_len = (data.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_le_bytes());
    let (mut a0, mut b0, mut c0, mut d0): (u32, u32, u32, u32) =
        (0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476);
    for chunk in msg.as_chunks::<64>().0 {
        let mut m = [0u32; 16];
        for (i, word) in m.iter_mut().enumerate() {
            *word = u32::from_le_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        let (mut a, mut b, mut c, mut d) = (a0, b0, c0, d0);
        for i in 0..64 {
            let (f, g) = match i {
                0..=15 => ((b & c) | ((!b) & d), i),
                16..=31 => ((d & b) | ((!d) & c), (5 * i + 1) % 16),
                32..=47 => (b ^ c ^ d, (3 * i + 5) % 16),
                _ => (c ^ (b | (!d)), (7 * i) % 16),
            };
            let f = f.wrapping_add(a).wrapping_add(K[i]).wrapping_add(m[g]);
            a = d;
            d = c;
            c = b;
            b = b.wrapping_add(f.rotate_left(S[i]));
        }
        a0 = a0.wrapping_add(a);
        b0 = b0.wrapping_add(b);
        c0 = c0.wrapping_add(c);
        d0 = d0.wrapping_add(d);
    }
    let mut out = String::with_capacity(32);
    for w in [a0, b0, c0, d0] {
        for byte in w.to_le_bytes() {
            out.push_str(&format!("{byte:02x}"));
        }
    }
    out
}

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
        && let Some(v) = py_read_text(&path)
            .ok()
            .and_then(|t| serde_json::from_str::<Value>(&t).ok())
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
    let mapped: String = lowered
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    let trimmed = mapped.trim_matches('_');
    let pid = if trimmed.is_empty() {
        "project".to_string()
    } else {
        trimmed.to_string()
    };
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
    let hist_dir = asset_dir.join("history");
    if !hist_dir.exists() {
        std::fs::create_dir(&hist_dir).map_err(|e| os_error(&e, &hist_dir))?;
    }
    let stamp = local_timestamp().replace(['-', ':'], "").replace(' ', "_");
    let ver_id = format!("v_{stamp}_{label}");
    let snap_dir = hist_dir.join(&ver_id);
    if !snap_dir.exists() {
        std::fs::create_dir(&snap_dir).map_err(|e| os_error(&e, &snap_dir))?;
    }
    for entry in std::fs::read_dir(&asset_dir).map_err(|e| os_error(&e, &asset_dir))? {
        let entry = entry.map_err(|e| os_error(&e, &asset_dir))?;
        let p = entry.path();
        if p.is_file() {
            let dst = snap_dir.join(entry.file_name());
            copy2(&p, &dst).map_err(|e| os_error(&e, &dst))?;
        }
    }
    Ok(ver_id)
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
    let snap_dir = asset_dir.join("history").join(&ver_id);
    if !snap_dir.exists() {
        return Err(format!("FileNotFoundError: Version not found: {ver_id}"));
    }
    snapshot_asset_version(asset_dir.clone(), "before_restore".into())?;
    for entry in std::fs::read_dir(&snap_dir).map_err(|e| os_error(&e, &snap_dir))? {
        let entry = entry.map_err(|e| os_error(&e, &snap_dir))?;
        let p = entry.path();
        if p.is_file() {
            let dst = asset_dir.join(entry.file_name());
            copy2(&p, &dst).map_err(|e| os_error(&e, &dst))?;
        }
    }
    let recipe_path = asset_dir.join("recipe.json");
    let text = py_read_text(&recipe_path).map_err(|e| os_error(&e, &recipe_path))?;
    serde_json::from_str(&text).map_err(|e| format!("JSONDecodeError: {e}"))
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
    let dest_dir = dest_folder;
    std::fs::create_dir_all(&dest_dir).map_err(|e| os_error(&e, &dest_dir))?;
    let Some(m) = manifest.as_object() else {
        return Err(format!(
            "TypeError: '{}' object is not subscriptable",
            py_type_name(&manifest)
        ));
    };
    let Some(spec) = m.get("spec").and_then(Value::as_object) else {
        return Err(format!("KeyError: {}", py_repr("spec")));
    };
    let slug = spec
        .get("filename_slug")
        .and_then(Value::as_str)
        .ok_or_else(|| format!("KeyError: {}", py_repr("filename_slug")))?
        .to_string();
    let cat = spec
        .get("category")
        .and_then(Value::as_str)
        .ok_or_else(|| format!("KeyError: {}", py_repr("category")))?
        .to_string();
    let empty_map = serde_json::Map::new();
    let files = m
        .get("files")
        .and_then(Value::as_object)
        .unwrap_or(&empty_map);
    let mut copied: Vec<String> = Vec::new();

    let mut copy_fname = |fname: &str| -> Result<(), String> {
        let src = asset_dir.join(fname);
        if src.exists() {
            let dst = dest_dir.join(fname);
            copy2(&src, &dst).map_err(|e| os_error(&e, &dst))?;
            copied.push(path_str(&dst));
        }
        Ok(())
    };

    if cat == "model_3d" {
        let glb_key = if files.contains_key("animated_glb") {
            "animated_glb"
        } else {
            "glb"
        };
        let glb_val = files
            .get(glb_key)
            .and_then(Value::as_str)
            .ok_or_else(|| format!("KeyError: {}", py_repr(glb_key)))?;
        copy_fname(glb_val)?;
        for opt in [
            "lod1",
            "lod2",
            "collision",
            "fbx",
            "physics_json",
            "anim_events",
            "state_machine",
            "multidir_sheet",
            "multidir_gif",
        ] {
            if let Some(fn_s) = files.get(opt).and_then(Value::as_str) {
                copy_fname(fn_s)?;
            }
        }
        for (k, v) in files {
            if k.starts_with("sfx_")
                && let Some(fn_s) = v.as_str()
            {
                copy_fname(fn_s)?;
            }
        }
    } else if cat == "texture_2d" {
        let keys: &[&str] = if engine_preset == "unity" {
            &["diff", "nor", "unity_maskmap", "ao"]
        } else if engine_preset == "unreal" {
            &["diff", "nor_dx", "orm"]
        } else {
            &["diff", "nor", "rough", "bump", "ao", "orm"]
        };
        for k in keys {
            if let Some(fn_s) = files.get(*k).and_then(Value::as_str) {
                copy_fname(fn_s)?;
            }
        }
    } else if cat == "audio_sfx" {
        if let Some(fn_s) = files.get("audio").and_then(Value::as_str) {
            copy_fname(fn_s)?;
        }
    } else {
        for (k, v) in files {
            if (matches!(
                k.as_str(),
                "sprite"
                    | "normal_2d"
                    | "tileset_json"
                    | "tmx_level"
                    | "vfx_gif"
                    | "vfx_sheet"
                    | "physics_json"
                    | "anim_events"
                    | "state_machine"
            ) || k.starts_with("layer_")
                || k.starts_with("sfx_"))
                && let Some(fn_s) = v.as_str()
            {
                copy_fname(fn_s)?;
            }
        }
        if let Some(anims) = m.get("animations").and_then(Value::as_array) {
            for anim in anims {
                if let Some(ao) = anim.as_object() {
                    for k in ["sheet_file", "gif_file"] {
                        if let Some(fn_s) = ao.get(k).and_then(Value::as_str) {
                            copy_fname(fn_s)?;
                        }
                    }
                }
            }
        }
    }

    let fget = |k: &str| files.get(k).and_then(Value::as_str).unwrap_or("");
    if engine_preset == "godot" {
        if cat == "texture_2d" {
            let tres = format!(
                "[gd_resource type=\"StandardMaterial3D\" format=3]\n\n[resource]\nresource_name = \"{slug}\"\n; Assign {} to albedo_texture and {} to normal_texture\nnormal_enabled = true\n",
                fget("diff"),
                fget("nor")
            );
            let tp = dest_dir.join(format!("{slug}.tres"));
            py_write_text(&tp, &tres).map_err(|e| os_error(&e, &tp))?;
            copied.push(path_str(&tp));
        } else if cat == "model_3d" {
            let glb_fn = files
                .get("animated_glb")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .or_else(|| files.get("glb").and_then(Value::as_str))
                .map(str::to_string)
                .unwrap_or_else(|| format!("{slug}.glb"));
            let ptype = m
                .get("physics")
                .and_then(Value::as_object)
                .and_then(|p| p.get("physics_type"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let root_type = if ptype == "vehicle_raycast" {
                "VehicleBody3D"
            } else if ptype == "character_controller" {
                "CharacterBody3D"
            } else {
                "RigidBody3D"
            };
            let tscn = format!(
                "[gd_scene load_steps=2 format=3]\n\n[ext_resource type=\"PackedScene\" path=\"res://{glb_fn}\" id=\"1\"]\n\n[node name=\"{slug}\" type=\"{root_type}\"]\n\n[node name=\"Model\" parent=\".\" instance=ExtResource(\"1\")]\n"
            );
            let sp = dest_dir.join(format!("{slug}.tscn"));
            py_write_text(&sp, &tscn).map_err(|e| os_error(&e, &sp))?;
            copied.push(path_str(&sp));
        }
    } else if engine_preset == "unity" {
        for cp in copied.clone() {
            let p = PathBuf::from(&cp);
            let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
            let guid = md5_hex(fname.as_bytes());
            let meta_p = PathBuf::from(format!("{cp}.meta"));
            py_write_text(&meta_p, &format!("fileFormatVersion: 2\nguid: {guid}\n"))
                .map_err(|e| os_error(&e, &meta_p))?;
            copied.push(path_str(&meta_p));
        }
        let non_meta: Vec<Value> = copied
            .iter()
            .filter(|x| !x.ends_with(".meta"))
            .map(|x| {
                Value::String(
                    Path::new(x)
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("")
                        .to_string(),
                )
            })
            .collect();
        let u_setup = json!({
            "engine": "unity",
            "asset": slug,
            "category": cat,
            "files": non_meta,
            "physics": m.get("physics").cloned().unwrap_or(Value::Null),
        });
        let up = dest_dir.join(format!("{slug}_unity_setup.json"));
        py_write_text(&up, &py_json_dumps_indent2(&u_setup)).map_err(|e| os_error(&e, &up))?;
        copied.push(path_str(&up));
    } else if engine_preset == "unreal" {
        let primary = files
            .get("animated_glb")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| {
                files
                    .get("glb")
                    .and_then(Value::as_str)
                    .filter(|s| !s.is_empty())
            })
            .or_else(|| files.get("diff").and_then(Value::as_str))
            .unwrap_or("");
        let nor_dx = files
            .get("nor_dx")
            .and_then(Value::as_str)
            .unwrap_or("embedded in GLB");
        let orm = files
            .get("orm")
            .and_then(Value::as_str)
            .unwrap_or("embedded in GLB");
        let phys = files
            .get("physics_json")
            .and_then(Value::as_str)
            .unwrap_or("N/A");
        let aev = files
            .get("anim_events")
            .and_then(Value::as_str)
            .unwrap_or("N/A");
        let guide = format!(
            "Unreal Engine 5 Import Guide for {slug}\n1. Drag {primary} into Content Browser (glTF/Interchange).\n2. DirectX Normal Map: {nor_dx} | ORM Packed: {orm}\n3. Physics JSON: {phys} | Anim SFX Events: {aev}\n"
        );
        let gp = dest_dir.join(format!("{slug}_unreal_import.txt"));
        py_write_text(&gp, &guide).map_err(|e| os_error(&e, &gp))?;
        copied.push(path_str(&gp));
    } else if engine_preset == "threejs" {
        let glb_fn = files
            .get("animated_glb")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| files.get("glb").and_then(Value::as_str))
            .unwrap_or("");
        let file_names: Vec<Value> = copied
            .iter()
            .map(|p| {
                Value::String(
                    Path::new(p)
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("")
                        .to_string(),
                )
            })
            .collect();
        let anim_names: Vec<Value> = m
            .get("animations")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .map(|a| {
                        a.as_object()
                            .and_then(|o| o.get("name"))
                            .cloned()
                            .unwrap_or(Value::Null)
                    })
                    .collect()
            })
            .unwrap_or_default();
        let meta = json!({
            "engine": "threejs",
            "asset": slug,
            "category": cat,
            "files": file_names,
            "animations": anim_names,
            "physics_json": files.get("physics_json").cloned().unwrap_or(Value::Null),
            "anim_events": files.get("anim_events").cloned().unwrap_or(Value::Null),
        });
        let mp = dest_dir.join(format!("{slug}_threejs.json"));
        py_write_text(&mp, &py_json_dumps_indent2(&meta)).map_err(|e| os_error(&e, &mp))?;
        copied.push(path_str(&mp));
        if !glb_fn.is_empty() {
            let fn_slug = slug.replace('-', "_");
            let loader_mjs = format!(
                "import * as THREE from 'three';\nimport {{ GLTFLoader }} from 'three/addons/loaders/GLTFLoader.js';\n\nexport async function load_{fn_slug}(baseUrl = '.') {{\n  const gltf = await new GLTFLoader().loadAsync(`${{baseUrl}}/{glb_fn}`);\n  const mixer = new THREE.AnimationMixer(gltf.scene);\n  const actions = Object.fromEntries(gltf.animations.map(c => [c.name, mixer.clipAction(c)]));\n  return {{ scene: gltf.scene, mixer, actions, animations: gltf.animations }};\n}}\n"
            );
            let lp = dest_dir.join(format!("{slug}_loader.mjs"));
            py_write_text(&lp, &loader_mjs).map_err(|e| os_error(&e, &lp))?;
            copied.push(path_str(&lp));
        }
    }

    Ok(json!({
        "dest_dir": path_str(&dest_dir),
        "engine_preset": engine_preset,
        "copied_files": copied,
    }))
}

/// Port of `create_batch_zip` (`generators/projects.py:276`).
///
/// `output_root` defaults to `OUTPUT_DIR` in the source.
pub fn create_batch_zip(
    asset_ids: Vec<String>,
    out_zip: std::path::PathBuf,
    output_root: Option<std::path::PathBuf>,
) -> Result<std::path::PathBuf, String> {
    let root = output_root.unwrap_or_else(default_output_dir);
    if let Some(parent) = out_zip.parent()
        && !parent.as_os_str().is_empty()
    {
        std::fs::create_dir_all(parent).map_err(|e| os_error(&e, parent))?;
    }
    let file = std::fs::File::create(&out_zip).map_err(|e| os_error(&e, &out_zip))?;
    let mut zf = zip::ZipWriter::new(file);
    let opts = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated);
    for aid in asset_ids {
        let adir = root.join(&aid);
        if !adir.exists() {
            continue;
        }
        for entry in std::fs::read_dir(&adir).map_err(|e| os_error(&e, &adir))? {
            let entry = entry.map_err(|e| os_error(&e, &adir))?;
            let p = entry.path();
            if p.is_file() {
                let fname = entry.file_name().to_string_lossy().into_owned();
                let arcname = format!("{aid}/{fname}");
                zf.start_file(arcname, opts)
                    .map_err(|e| format!("OSError: {e}"))?;
                let bytes = std::fs::read(&p).map_err(|e| os_error(&e, &p))?;
                zf.write_all(&bytes).map_err(|e| os_error(&e, &out_zip))?;
            }
        }
    }
    zf.finish().map_err(|e| format!("OSError: {e}"))?;
    Ok(out_zip)
}

/// Port of `export_codeforge_recipe` (`generators/projects.py:289`).
pub fn export_codeforge_recipe(
    asset_dir: std::path::PathBuf,
    manifest: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let _ = &asset_dir; // unused by the original too
    let Some(m) = manifest.as_object() else {
        return Err(format!(
            "AttributeError: '{}' object has no attribute 'get'",
            py_type_name(&manifest)
        ));
    };
    let exported_at = local_timestamp();
    let get = |k: &str| m.get(k).cloned().unwrap_or(Value::Null);
    // [a.get("animation") for a in manifest.get("animations", []) if a.get("animation")]
    let items: Vec<Value> = match m.get("animations") {
        None => Vec::new(),
        Some(Value::Array(a)) => a.clone(),
        // iterating a dict gives its keys, a str its characters: both are str, which has no .get
        Some(Value::Object(o)) => o.keys().map(|k| Value::String(k.clone())).collect(),
        Some(Value::String(t)) => t.chars().map(|c| Value::String(c.to_string())).collect(),
        Some(other) => {
            return Err(format!(
                "TypeError: '{}' object is not iterable",
                py_type_name(other)
            ));
        }
    };
    let mut animations = Vec::new();
    for a in &items {
        let Some(ao) = a.as_object() else {
            return Err(format!(
                "AttributeError: '{}' object has no attribute 'get'",
                py_type_name(a)
            ));
        };
        if let Some(anim) = ao.get("animation")
            && truthy(anim)
        {
            animations.push(anim.clone());
        }
    }
    let mut out = serde_json::Map::new();
    out.insert("format".into(), json!("codeforge-recipe-v2"));
    out.insert("version".into(), json!(2));
    out.insert("exported_at".into(), Value::String(exported_at));
    out.insert(
        "spec".into(),
        m.get("spec").cloned().unwrap_or_else(|| json!({})),
    );
    out.insert(
        "engine".into(),
        m.get("engine")
            .cloned()
            .unwrap_or_else(|| json!("procedural")),
    );
    out.insert("generated_code".into(), get("generated_code"));
    out.insert("rig".into(), get("rig"));
    out.insert("animations".into(), Value::Array(animations));
    out.insert("physics".into(), get("physics"));
    Ok(Value::Object(out))
}

/// Python's type name of a JSON value, for error messages.
fn py_type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) if n.is_f64() => "float",
        Value::Number(_) => "int",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}
