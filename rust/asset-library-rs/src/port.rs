//! The Rust port of `generators/asset_library.py`.

#![forbid(unsafe_code)]

mod pinned;

use codeforge_web::pyjson::{dumps_compact, dumps_indent2};
use rusqlite::{Connection, params_from_iter, types::Value as SqlVal};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::path::{Component, Path, PathBuf};

fn base_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_BASE_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn default_output_dir() -> PathBuf {
    let p = if let Ok(v) = std::env::var("CODEFORGE_OUTPUT_DIR")
        && !v.trim().is_empty()
    {
        PathBuf::from(v)
    } else {
        base_dir().join("output")
    };
    let _ = std::fs::create_dir_all(&p);
    std::fs::canonicalize(&p).unwrap_or(p)
}

fn resolve_root(output_root: Option<PathBuf>) -> PathBuf {
    match output_root {
        Some(p) => p,
        None => default_output_dir(),
    }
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
    Ok(std::fs::read_to_string(path)?.replace("\r\n", "\n"))
}

fn py_repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for ch in s.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || (c as u32) == 0x7f => {
                out.push_str(&format!("\\x{:02x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

fn safe_asset_id(asset_id: &str) -> Result<String, String> {
    let aid = asset_id.trim();
    if aid.is_empty()
        || aid.contains('/')
        || aid.contains('\\')
        || aid.contains("..")
        || aid.contains('\0')
        || aid.contains(':')
    {
        return Err(format!(
            "ValueError: Invalid asset_id: {}",
            py_repr(asset_id)
        ));
    }
    Ok(aid.to_string())
}

fn safe_resolve_under(root: &Path, part: &str) -> Result<PathBuf, String> {
    let root_real = std::fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    let p = Path::new(part);
    let has_parent = p.components().any(|c| matches!(c, Component::ParentDir));
    if part.is_empty() || part.contains('\0') || has_parent || p.is_absolute() {
        return Err(format!(
            "ValueError: Unsafe path component blocked: {}",
            py_repr(part)
        ));
    }
    let candidate = root_real.join(part);
    let resolved = std::fs::canonicalize(&candidate).unwrap_or(candidate);
    if !resolved.starts_with(&root_real) {
        return Err(format!(
            "ValueError: Path escape blocked: {} is outside {}",
            path_str(&resolved),
            path_str(&root_real)
        ));
    }
    Ok(resolved)
}

fn local_timestamp_fmt(fmt: &str) -> String {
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

fn db_path(root: &Path) -> Result<PathBuf, String> {
    std::fs::create_dir_all(root).map_err(|e| format!("OSError: {e}"))?;
    Ok(root.join("asset_library.db"))
}

fn connect(root: &Path) -> Result<Connection, String> {
    let db = db_path(root)?;
    let conn = Connection::open(&db).map_err(|e| format!("OperationalError: {e}"))?;
    let _ = conn.busy_timeout(std::time::Duration::from_secs(15));
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            slug TEXT NOT NULL,
            prompt TEXT NOT NULL,
            category TEXT NOT NULL,
            archetype TEXT NOT NULL,
            engine TEXT NOT NULL,
            seed INTEGER NOT NULL,
            recipe_hash TEXT NOT NULL,
            favorite INTEGER NOT NULL DEFAULT 0,
            tags_json TEXT NOT NULL DEFAULT '[]',
            has_rig INTEGER NOT NULL DEFAULT 0,
            anim_count INTEGER NOT NULL DEFAULT 0,
            has_physics INTEGER NOT NULL DEFAULT 0,
            preview_file TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT '',
            manifest_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_assets_proj ON assets(project_id);
        CREATE INDEX IF NOT EXISTS idx_assets_cat ON assets(category);
        CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(recipe_hash);",
    )
    .map_err(|e| format!("OperationalError: {e}"))?;
    Ok(conn)
}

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

/// Sort JSON object keys recursively for `json.dumps(payload, sort_keys=True, ensure_ascii=True)`.
fn sort_value(v: &Value) -> Value {
    match v {
        Value::Object(m) => {
            let mut keys: Vec<&String> = m.keys().collect();
            keys.sort();
            let mut out = Map::new();
            for k in keys {
                out.insert(k.clone(), sort_value(&m[k]));
            }
            Value::Object(out)
        }
        Value::Array(a) => Value::Array(a.iter().map(sort_value).collect()),
        other => other.clone(),
    }
}

/// Python `json.dumps(payload, sort_keys=True, ensure_ascii=True)` (uses `", "` and `": "`).
fn py_dumps_sorted_ascii(v: &Value) -> String {
    fn write_v(v: &Value, out: &mut String) {
        match v {
            Value::Null => out.push_str("null"),
            Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
            Value::Number(n) => out.push_str(&n.to_string()),
            Value::String(s) => {
                out.push('"');
                for ch in s.chars() {
                    match ch {
                        '"' => out.push_str("\\\""),
                        '\\' => out.push_str("\\\\"),
                        '\x08' => out.push_str("\\b"),
                        '\x0c' => out.push_str("\\f"),
                        '\n' => out.push_str("\\n"),
                        '\r' => out.push_str("\\r"),
                        '\t' => out.push_str("\\t"),
                        c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
                        c if c.is_ascii() => out.push(c),
                        c => {
                            let mut buf = [0u16; 2];
                            for u in c.encode_utf16(&mut buf) {
                                out.push_str(&format!("\\u{u:04x}"));
                            }
                        }
                    }
                }
                out.push('"');
            }
            Value::Array(a) => {
                out.push('[');
                for (i, x) in a.iter().enumerate() {
                    if i > 0 {
                        out.push_str(", ");
                    }
                    write_v(x, out);
                }
                out.push(']');
            }
            Value::Object(m) => {
                out.push('{');
                for (i, (k, val)) in m.iter().enumerate() {
                    if i > 0 {
                        out.push_str(", ");
                    }
                    write_v(&Value::String(k.clone()), out);
                    out.push_str(": ");
                    write_v(val, out);
                }
                out.push('}');
            }
        }
    }
    let sorted = sort_value(v);
    let mut out = String::new();
    write_v(&sorted, &mut out);
    out
}

fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

fn dir_size_bytes(path: &Path) -> u64 {
    let mut total = 0u64;
    let Ok(rd) = std::fs::read_dir(path) else {
        return 0;
    };
    for entry in rd.flatten() {
        let p = entry.path();
        if p.is_dir() {
            total += dir_size_bytes(&p);
        } else if let Ok(md) = entry.metadata() {
            total += md.len();
        }
    }
    total
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(dst)?;
    for entry in std::fs::read_dir(src)? {
        let entry = entry?;
        let p = entry.path();
        let target = dst.join(entry.file_name());
        if p.is_dir() {
            copy_dir_recursive(&p, &target)?;
        } else if p.is_file() {
            std::fs::copy(&p, &target)?;
        }
    }
    Ok(())
}

fn strip_copy_or_4digit_suffix(slug: &str) -> String {
    if let Some(idx) = slug.rfind("_copy_") {
        let tail = &slug[idx + 6..];
        if !tail.is_empty() && tail.chars().all(|c| c.is_ascii_digit()) {
            return slug[..idx].trim_matches('_').to_string();
        }
    }
    if slug.len() >= 5 {
        let split = slug.len() - 5;
        if slug.as_bytes()[split] == b'_' && slug[split + 1..].chars().all(|c| c.is_ascii_digit()) {
            return slug[..split].trim_matches('_').to_string();
        }
    }
    slug.trim_matches('_').to_string()
}

fn group_key_for_manifest(manifest: &Value) -> String {
    let m = manifest.as_object();
    let spec = m.and_then(|o| o.get("spec")).and_then(Value::as_object);
    let cat = spec
        .and_then(|s| s.get("category"))
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .unwrap_or("other")
        .trim()
        .to_lowercase();
    let mut slug = spec
        .and_then(|s| s.get("filename_slug"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_lowercase();
    if slug.is_empty() {
        let prompt = spec
            .and_then(|s| s.get("prompt"))
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| m.and_then(|o| o.get("id")).and_then(Value::as_str))
            .unwrap_or("")
            .trim()
            .to_lowercase();
        slug = prompt
            .split_whitespace()
            .take(5)
            .collect::<Vec<_>>()
            .join("_");
    }
    let clean = strip_copy_or_4digit_suffix(&slug);
    let final_slug = if clean.is_empty() { "untitled" } else { &clean };
    format!("{cat}::{final_slug}")
}

/// Port of `compute_recipe_hash` (`generators/asset_library.py:55`).
pub fn compute_recipe_hash(manifest: serde_json::Value) -> Result<String, String> {
    let Some(m) = manifest.as_object() else {
        return Err("AttributeError: manifest is not a dict".into());
    };
    let empty = Map::new();
    let spec = m.get("spec").and_then(Value::as_object).unwrap_or(&empty);
    let sget = |k: &str, def: Value| spec.get(k).cloned().unwrap_or(def);
    let payload = json!({
        "prompt": sget("prompt", json!("")),
        "positive_prompt": sget("positive_prompt", json!("")),
        "negative_prompt": sget("negative_prompt", json!("")),
        "category": sget("category", json!("")),
        "archetype": sget("archetype", json!("")),
        "resolution": sget("resolution", json!(0)),
        "seed": sget("seed", json!(0)),
        "engine": m.get("engine").cloned().unwrap_or_else(|| json!("")),
        "generated_code": m.get("generated_code").cloned().unwrap_or_else(|| json!("")),
    });
    let raw = py_dumps_sorted_ascii(&payload);
    let digest = Sha256::digest(raw.as_bytes());
    let hex: String = digest.iter().take(8).map(|b| format!("{b:02x}")).collect();
    Ok(hex)
}

/// Port of `upsert_asset_index` (`generators/asset_library.py:72`).
pub fn upsert_asset_index(
    manifest: &mut serde_json::Value,
    output_root: Option<std::path::PathBuf>,
) -> Result<String, String> {
    let rhash = compute_recipe_hash(manifest.clone())?;
    let Some(m) = manifest.as_object_mut() else {
        return Err("TypeError: manifest must be a dict".into());
    };
    m.insert("recipe_hash".into(), Value::String(rhash.clone()));
    let id = m
        .get("id")
        .and_then(Value::as_str)
        .ok_or_else(|| "KeyError: 'id'".to_string())?
        .to_string();
    let project_id = m
        .get("project_id")
        .and_then(Value::as_str)
        .unwrap_or("default")
        .to_string();
    let empty = Map::new();
    let spec = m.get("spec").and_then(Value::as_object).unwrap_or(&empty);
    let slug = spec
        .get("filename_slug")
        .and_then(Value::as_str)
        .unwrap_or("asset")
        .to_string();
    let prompt = spec
        .get("prompt")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let category = spec
        .get("category")
        .and_then(Value::as_str)
        .unwrap_or("model_3d")
        .to_string();
    let archetype = spec
        .get("archetype")
        .and_then(Value::as_str)
        .unwrap_or("prop")
        .to_string();
    let engine = m
        .get("engine")
        .map(|v| {
            v.as_str()
                .map(str::to_string)
                .unwrap_or_else(|| v.to_string())
        })
        .unwrap_or_else(|| "procedural".into());
    let seed = spec
        .get("seed")
        .and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f as i64)))
        .unwrap_or(0);
    let favorite = i64::from(m.get("favorite").is_some_and(truthy));
    let tags_json = dumps_compact(m.get("tags").unwrap_or(&json!([])));
    let has_rig = i64::from(m.get("rig").is_some_and(truthy));
    let anim_count = m
        .get("animations")
        .and_then(Value::as_array)
        .map_or(0i64, |a| a.len() as i64);
    let has_physics = i64::from(m.get("physics").is_some_and(truthy));
    let preview_file = m
        .get("preview_file")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let created_at = m
        .get("created_at")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let manifest_json = dumps_compact(&Value::Object(m.clone()));

    let root = resolve_root(output_root);
    let conn = connect(&root)?;
    conn.execute(
        "INSERT INTO assets (
            id, project_id, slug, prompt, category, archetype, engine, seed,
            recipe_hash, favorite, tags_json, has_rig, anim_count, has_physics,
            preview_file, created_at, manifest_json
        ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17)
        ON CONFLICT(id) DO UPDATE SET
            project_id=excluded.project_id,
            slug=excluded.slug,
            prompt=excluded.prompt,
            category=excluded.category,
            archetype=excluded.archetype,
            engine=excluded.engine,
            seed=excluded.seed,
            recipe_hash=excluded.recipe_hash,
            favorite=excluded.favorite,
            tags_json=excluded.tags_json,
            has_rig=excluded.has_rig,
            anim_count=excluded.anim_count,
            has_physics=excluded.has_physics,
            preview_file=excluded.preview_file,
            created_at=excluded.created_at,
            manifest_json=excluded.manifest_json",
        rusqlite::params![
            id,
            project_id,
            slug,
            prompt,
            category,
            archetype,
            engine,
            seed,
            rhash,
            favorite,
            tags_json,
            has_rig,
            anim_count,
            has_physics,
            preview_file,
            created_at,
            manifest_json,
        ],
    )
    .map_err(|e| format!("OperationalError: {e}"))?;
    Ok(rhash)
}

/// Port of `rebuild_library_index` (`generators/asset_library.py:130`).
pub fn rebuild_library_index(
    output_root: Option<std::path::PathBuf>,
) -> Result<serde_json::Value, String> {
    let root = resolve_root(output_root);
    let conn = connect(&root)?;
    conn.execute("DELETE FROM assets", [])
        .map_err(|e| format!("OperationalError: {e}"))?;
    drop(conn);
    let mut indexed = 0i64;
    if root.exists()
        && let Ok(rd) = std::fs::read_dir(&root)
    {
        let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        entries.sort();
        entries.reverse();
        for sub in entries {
            let rec = sub.join("recipe.json");
            if sub.is_dir()
                && rec.exists()
                && let Ok(txt) = py_read_text(&rec)
                && let Ok(mut m) = serde_json::from_str::<Value>(&txt)
                && upsert_asset_index(&mut m, Some(root.clone())).is_ok()
            {
                indexed += 1;
            }
        }
    }
    Ok(json!({
        "indexed": indexed,
        "db_path": path_str(&db_path(&root)?),
    }))
}

/// Port of `search_library` (`generators/asset_library.py:148`).
pub fn search_library(
    query: String,
    category: Option<String>,
    project_id: Option<String>,
    favorite_only: bool,
    limit: i64,
    output_root: Option<std::path::PathBuf>,
) -> Result<Vec<serde_json::Value>, String> {
    let root = resolve_root(output_root);
    {
        let conn = connect(&root)?;
        let cnt: i64 = conn
            .query_row("SELECT COUNT(*) FROM assets", [], |r| r.get(0))
            .map_err(|e| format!("OperationalError: {e}"))?;
        drop(conn);
        if cnt == 0
            && root.exists()
            && std::fs::read_dir(&root).ok().is_some_and(|rd| {
                rd.flatten()
                    .any(|e| e.path().is_dir() && e.path().join("recipe.json").exists())
            })
        {
            rebuild_library_index(Some(root.clone()))?;
        }
    }

    let conn = connect(&root)?;
    let mut sql = String::from("SELECT manifest_json FROM assets WHERE 1=1");
    let mut args: Vec<SqlVal> = Vec::new();
    if let Some(pid) = project_id.as_deref()
        && !pid.is_empty()
        && pid != "all"
    {
        sql.push_str(" AND project_id = ?");
        args.push(SqlVal::Text(pid.to_string()));
    }
    if let Some(cat) = category.as_deref()
        && !cat.is_empty()
        && cat != "all"
        && cat != "fav"
    {
        sql.push_str(" AND category = ?");
        args.push(SqlVal::Text(cat.to_string()));
    }
    if favorite_only || category.as_deref() == Some("fav") {
        sql.push_str(" AND favorite = 1");
    }
    let qt = query.trim().to_lowercase();
    if !qt.is_empty() {
        let like = format!("%{qt}%");
        sql.push_str(
            " AND (LOWER(slug) LIKE ? OR LOWER(prompt) LIKE ? OR LOWER(tags_json) LIKE ? OR LOWER(archetype) LIKE ?)",
        );
        for _ in 0..4 {
            args.push(SqlVal::Text(like.clone()));
        }
    }
    sql.push_str(" ORDER BY id DESC LIMIT ?");
    args.push(SqlVal::Integer(limit));

    let mut stmt = conn
        .prepare(&sql)
        .map_err(|e| format!("OperationalError: {e}"))?;
    let rows = stmt
        .query_map(params_from_iter(args), |r| r.get::<_, String>(0))
        .map_err(|e| format!("OperationalError: {e}"))?;
    let mut out = Vec::new();
    for row in rows {
        let txt = row.map_err(|e| format!("OperationalError: {e}"))?;
        let val: Value = serde_json::from_str(&txt).map_err(|e| format!("JSONDecodeError: {e}"))?;
        out.push(val);
    }
    Ok(out)
}

/// Port of `find_duplicate_groups` (`generators/asset_library.py:183`).
pub fn find_duplicate_groups(
    output_root: Option<std::path::PathBuf>,
) -> Result<Vec<serde_json::Value>, String> {
    let root = resolve_root(output_root);
    let conn = connect(&root)?;
    let mut stmt = conn
        .prepare(
            "SELECT recipe_hash, GROUP_CONCAT(id) AS ids, COUNT(*) AS cnt FROM assets GROUP BY recipe_hash HAVING cnt > 1",
        )
        .map_err(|e| format!("OperationalError: {e}"))?;
    let rows = stmt
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, i64>(2)?,
            ))
        })
        .map_err(|e| format!("OperationalError: {e}"))?;
    let mut out = Vec::new();
    for row in rows {
        let (rhash, ids, cnt) = row.map_err(|e| format!("OperationalError: {e}"))?;
        let asset_ids: Vec<Value> = ids
            .split(',')
            .map(|s| Value::String(s.to_string()))
            .collect();
        out.push(json!({
            "recipe_hash": rhash,
            "asset_ids": asset_ids,
            "count": cnt,
        }));
    }
    Ok(out)
}

/// Port of `duplicate_asset` (`generators/asset_library.py:191`).
pub fn duplicate_asset(
    asset_id: String,
    output_root: Option<std::path::PathBuf>,
) -> Result<serde_json::Value, String> {
    let root = resolve_root(output_root);
    let aid = safe_asset_id(&asset_id)?;
    let src_dir = safe_resolve_under(&root, &aid)?;
    let rec_p = src_dir.join("recipe.json");
    if !rec_p.exists() {
        return Err(format!("FileNotFoundError: Asset not found: {aid}"));
    }
    let txt = py_read_text(&rec_p).map_err(|e| format!("OSError: {e}"))?;
    let mut manifest: Value =
        serde_json::from_str(&txt).map_err(|e| format!("JSONDecodeError: {e}"))?;
    let slug = manifest
        .get("spec")
        .and_then(|s| s.get("filename_slug"))
        .and_then(Value::as_str)
        .ok_or_else(|| "KeyError: 'filename_slug'".to_string())?
        .to_string();
    let stamp = local_timestamp_fmt("%Y%m%d_%H%M%S");
    let ms = ((pinned::now_secs() * 1000.0) as i64).rem_euclid(1000);
    let new_id = format!("{stamp}_{slug}_copy_{ms:03}");
    let dst_dir = safe_resolve_under(&root, &new_id)?;
    copy_dir_recursive(&src_dir, &dst_dir).map_err(|e| format!("OSError: {e}"))?;
    if let Some(m) = manifest.as_object_mut() {
        m.insert("id".into(), Value::String(new_id));
        m.insert(
            "created_at".into(),
            Value::String(local_timestamp_fmt("%Y-%m-%d %H:%M:%S")),
        );
        m.insert("favorite".into(), Value::Bool(false));
    }
    py_write_text(&dst_dir.join("recipe.json"), &dumps_indent2(&manifest))
        .map_err(|e| format!("OSError: {e}"))?;
    upsert_asset_index(&mut manifest, Some(root))?;
    Ok(manifest)
}

/// Port of `find_superseded_builds` (`generators/asset_library.py:234`).
pub fn find_superseded_builds(
    output_root: Option<std::path::PathBuf>,
) -> Result<serde_json::Value, String> {
    let root = resolve_root(output_root);
    if !root.exists() {
        return Ok(json!({
            "groups": [],
            "candidates": [],
            "total_candidates": 0,
            "reclaimable_bytes": 0,
            "reclaimable_mb": 0.0,
        }));
    }

    struct Entry {
        rank: (u8, u8, u8, String),
        size_bytes: u64,
        favorite: bool,
        id: String,
        obj: Map<String, Value>,
    }

    let mut buckets: BTreeMap<String, Vec<Entry>> = BTreeMap::new();
    let mut dirs: Vec<PathBuf> = std::fs::read_dir(&root)
        .map_err(|e| format!("OSError: {e}"))?
        .flatten()
        .map(|e| e.path())
        .collect();
    dirs.sort();
    for d in dirs {
        let Some(fname) = d.file_name().and_then(|n| n.to_str()).map(str::to_string) else {
            continue;
        };
        if !d.is_dir() || fname.starts_with('_') {
            continue;
        }
        let rec_p = d.join("recipe.json");
        if !rec_p.exists() {
            continue;
        }
        let Ok(txt) = py_read_text(&rec_p) else {
            continue;
        };
        let Ok(m) = serde_json::from_str::<Value>(&txt) else {
            continue;
        };
        let aid = m
            .get("id")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .unwrap_or(&fname)
            .to_string();
        let files = m.get("files").and_then(Value::as_object);
        let anims = m.get("animations").and_then(Value::as_array);
        let has_anim = files
            .and_then(|f| f.get("animated_glb"))
            .is_some_and(truthy)
            || anims.is_some_and(|a| !a.is_empty());
        let has_rig = m.get("rig").is_some_and(truthy);
        let fav = m.get("favorite").is_some_and(truthy);
        let size_b = dir_size_bytes(&d);
        let key = group_key_for_manifest(&m);
        let spec = m.get("spec").and_then(Value::as_object);
        let category = spec
            .and_then(|s| s.get("category"))
            .and_then(Value::as_str)
            .unwrap_or("other");
        let slug = spec
            .and_then(|s| s.get("filename_slug"))
            .and_then(Value::as_str)
            .unwrap_or(&fname);
        let prompt: String = spec
            .and_then(|s| s.get("prompt"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .chars()
            .take(90)
            .collect();
        let created_at = m.get("created_at").and_then(Value::as_str).unwrap_or("");
        let preview_file = m.get("preview_file").and_then(Value::as_str).unwrap_or("");

        let mut obj = Map::new();
        obj.insert("id".into(), json!(aid));
        obj.insert("folder".into(), json!(fname));
        obj.insert("category".into(), json!(category));
        obj.insert("slug".into(), json!(slug));
        obj.insert("prompt".into(), json!(prompt));
        obj.insert("created_at".into(), json!(created_at));
        obj.insert("favorite".into(), json!(fav));
        obj.insert("has_anim".into(), json!(has_anim));
        obj.insert("has_rig".into(), json!(has_rig));
        obj.insert("size_bytes".into(), json!(size_b));
        obj.insert("size_mb".into(), json!(round2(size_b as f64 / 1_048_576.0)));
        obj.insert("preview_file".into(), json!(preview_file));

        buckets.entry(key).or_default().push(Entry {
            rank: (u8::from(fav), u8::from(has_anim), u8::from(has_rig), fname),
            size_bytes: size_b,
            favorite: fav,
            id: aid,
            obj,
        });
    }

    let mut groups: Vec<(f64, Value)> = Vec::new();
    let mut candidates: Vec<Value> = Vec::new();
    let mut reclaim_bytes = 0u64;

    for (key, mut items) in buckets {
        if items.len() < 2 {
            continue;
        }
        items.sort_by(|a, b| b.rank.cmp(&a.rank));
        let keeper_id = items[0].id.clone();
        let keeper_val = Value::Object(items[0].obj.clone());
        let mut superseded: Vec<Value> = Vec::new();
        let mut grp_bytes = 0u64;
        for it in items.into_iter().skip(1) {
            if it.favorite {
                continue;
            }
            let mut clean = it.obj;
            clean.insert("kept_id".into(), Value::String(keeper_id.clone()));
            let v = Value::Object(clean);
            superseded.push(v.clone());
            candidates.push(v);
            reclaim_bytes += it.size_bytes;
            grp_bytes += it.size_bytes;
        }
        if !superseded.is_empty() {
            let rmb = round2(grp_bytes as f64 / 1_048_576.0);
            groups.push((
                rmb,
                json!({
                    "group_key": key,
                    "keeper": keeper_val,
                    "superseded": superseded,
                    "reclaimable_mb": rmb,
                }),
            ));
        }
    }
    groups.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
    let groups_out: Vec<Value> = groups.into_iter().map(|(_, v)| v).collect();

    Ok(json!({
        "groups": groups_out,
        "candidates": candidates,
        "total_candidates": candidates.len(),
        "reclaimable_bytes": reclaim_bytes,
        "reclaimable_mb": round2(reclaim_bytes as f64 / 1_048_576.0),
    }))
}

/// Port of `archive_assets` (`generators/asset_library.py:312`).
pub fn archive_assets(
    asset_ids: Vec<String>,
    output_root: Option<std::path::PathBuf>,
) -> Result<serde_json::Value, String> {
    let root = resolve_root(output_root);
    let arch_root = root.join("_archive");
    std::fs::create_dir_all(&arch_root).map_err(|e| format!("OSError: {e}"))?;
    let mut archived: Vec<String> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    let mut freed_bytes = 0u64;

    for raw_id in asset_ids {
        match safe_asset_id(&raw_id)
            .and_then(|aid| safe_resolve_under(&root, &aid).map(|src| (aid, src)))
        {
            Ok((aid, src)) => {
                if !src.exists() || !src.is_dir() {
                    skipped.push(json!({"id": raw_id, "reason": "not found"}));
                    continue;
                }
                let mut dst = arch_root.join(&aid);
                if dst.exists() {
                    let ts = pinned::now_secs().floor() as i64;
                    dst = arch_root.join(format!("{aid}_{ts}"));
                }
                freed_bytes += dir_size_bytes(&src);
                if let Err(e) = std::fs::rename(&src, &dst) {
                    skipped.push(json!({"id": raw_id, "reason": e.to_string()}));
                    continue;
                }
                archived.push(aid);
            }
            Err(exc) => {
                let msg = exc.split_once(": ").map_or(exc.as_str(), |(_, m)| m);
                skipped.push(json!({"id": raw_id, "reason": msg}));
            }
        }
    }

    if !archived.is_empty() {
        rebuild_library_index(Some(root))?;
    }
    Ok(json!({
        "archived": archived,
        "skipped": skipped,
        "archived_count": archived.len(),
        "freed_bytes": freed_bytes,
        "freed_mb": round2(freed_bytes as f64 / 1_048_576.0),
        "archive_dir": path_str(&arch_root),
    }))
}
