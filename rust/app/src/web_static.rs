//! Native Rust static web, asset, preset, howto, and job-queue read routes.

use std::fs;
use std::path::{Component, Path, PathBuf};

use axum::Router;
use axum::body::Body;
use axum::extract::Path as AxPath;
use axum::http::{HeaderValue, StatusCode, header};
use axum::response::Response;
use axum::routing::get;
use codeforge_web as web;
use rusqlite::Connection;
use serde_json::{Value, json};

use crate::original::Original;

fn base_dir() -> PathBuf {
    std::env::var("CODEFORGE_BASE_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn active_output_dir() -> PathBuf {
    workspaces_rs::port::workspace_path(None, "output").unwrap_or_else(|_| {
        std::env::var("CODEFORGE_OUTPUT_DIR")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| base_dir().join("output"))
    })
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

fn safe_under(root: &Path, rel: &str) -> Option<PathBuf> {
    let r = fs::canonicalize(root).unwrap_or_else(|_| normalize_lexical(root));
    let clean = rel.trim_start_matches(['/', '\\']);
    let joined = r.join(clean);
    let cand = fs::canonicalize(&joined).unwrap_or_else(|_| normalize_lexical(&joined));
    if cand.starts_with(&r) && cand.is_file() {
        Some(cand)
    } else {
        None
    }
}

fn mime_for(p: &Path) -> &'static str {
    match p
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase())
        .as_deref()
    {
        Some("html" | "htm") => "text/html; charset=utf-8",
        Some("js" | "mjs") => "text/javascript; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("json") => "application/json",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("gif") => "image/gif",
        Some("ico") => "image/x-icon",
        Some("wasm") => "application/wasm",
        Some("glb") => "model/gltf-binary",
        Some("gltf") => "model/gltf+json",
        Some("wav") => "audio/wav",
        Some("ogg") => "audio/ogg",
        Some("mp3") => "audio/mpeg",
        Some("lua" | "luau" | "wgsl" | "md" | "txt") => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

/// `email.utils.formatdate(ts, usegmt=True)`: "Wed, 09 Dec 2026 05:41:22 GMT".
fn http_date(ts: f64) -> String {
    let secs = ts.floor() as i64;
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    // civil_from_days (Howard Hinnant)
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    let wd = ["Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"][days.rem_euclid(7) as usize];
    let mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][(m - 1) as usize];
    format!("{wd}, {d:02} {mon} {y:04} {:02}:{:02}:{:02} GMT", rem / 3600, rem % 3600 / 60, rem % 60)
}

/// Starlette `FileResponse` (also used by `StaticFiles`): the bytes plus accept-ranges, content-length,
/// last-modified and an etag of md5(f"{st_mtime}-{st_size}").
fn serve_file(p: &Path, content_type: &'static str) -> Response {
    let Ok(bytes) = fs::read(p) else {
        return web::detail(404, "Not Found");
    };
    let mtime = fs::metadata(p)
        .and_then(|m| m.modified())
        .ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0);
    let size = bytes.len();
    let etag = format!(
        "\"{}\"",
        projects_rs::port::md5_hex(format!("{}-{size}", web::pyjson::float_repr(mtime)).as_bytes())
    );
    let mut r = Response::new(Body::from(bytes));
    *r.status_mut() = StatusCode::OK;
    let h = r.headers_mut();
    h.insert(header::CONTENT_TYPE, HeaderValue::from_static(content_type));
    h.insert(header::ACCEPT_RANGES, HeaderValue::from_static("bytes"));
    h.insert(header::CONTENT_LENGTH, HeaderValue::from(size));
    if let Ok(v) = HeaderValue::from_str(&http_date(mtime)) {
        h.insert(header::LAST_MODIFIED, v);
    }
    if let Ok(v) = HeaderValue::from_str(&etag) {
        h.insert(header::ETAG, v);
    }
    r
}

/// `HTMLResponse(path.read_text(encoding="utf-8"))`: text with universal newlines, no file headers.
fn html_text(p: &Path) -> Response {
    let Ok(raw) = fs::read(p) else {
        return web::detail(404, "Not Found");
    };
    let text = String::from_utf8_lossy(&raw).replace("\r\n", "\n").replace('\r', "\n");
    let mut r = Response::new(Body::from(text));
    r.headers_mut()
        .insert(header::CONTENT_TYPE, HeaderValue::from_static("text/html; charset=utf-8"));
    r
}

async fn page_index() -> Response {
    let p = base_dir().join("web").join("index.html");
    if !p.exists() {
        return web::detail(404, "web/index.html not found");
    }
    html_text(&p)
}

async fn page_engine_editor() -> Response {
    let p = base_dir().join("web").join("engine_editor.html");
    if !p.exists() {
        return web::detail(404, "engine_editor.html not found");
    }
    serve_file(&p, "text/html; charset=utf-8")
}

async fn page_levels() -> Response {
    let p = base_dir().join("web").join("levels.html");
    if !p.exists() {
        return web::detail(404, "web/levels.html not found");
    }
    html_text(&p)
}

async fn static_web(AxPath(rel): AxPath<String>) -> Response {
    let root = base_dir().join("web");
    match safe_under(&root, &rel) {
        Some(p) => serve_file(&p, mime_for(&p)),
        None => web::detail(404, "Not Found"),
    }
}

async fn static_output(AxPath(rel): AxPath<String>) -> Response {
    let root = active_output_dir();
    match safe_under(&root, &rel) {
        Some(p) => serve_file(&p, mime_for(&p)),
        None => web::detail(404, "Not Found"),
    }
}

async fn static_play_web(AxPath(rel): AxPath<String>) -> Response {
    let root = base_dir().join("exports");
    match safe_under(&root, &rel) {
        Some(p) => serve_file(&p, mime_for(&p)),
        None => web::detail(404, "Not Found"),
    }
}

async fn api_skybox_presets() -> Response {
    web::json(&json!({
        "presets": [
            "stormy_apocalypse_city",
            "blood_moon_night",
            "cyberpunk_neon_rain",
            "golden_sunset",
            "alien_nebula",
            "overcast_warzone"
        ]
    }))
}

async fn api_texture_presets() -> Response {
    web::json(&json!({
        "presets": [
            "wet_asphalt",
            "concrete_slabs",
            "weathered_brick",
            "brushed_steel",
            "wood_planks",
            "cobblestone"
        ]
    }))
}

/// `Path.read_text(encoding="utf-8", errors="ignore")`: universal newlines, bad bytes dropped.
fn read_text_ignore(p: &Path) -> Option<String> {
    let raw = fs::read(p).ok()?;
    let mut out = String::with_capacity(raw.len());
    for chunk in raw.utf8_chunks() {
        out.push_str(chunk.valid());
    }
    Some(out.replace("\r\n", "\n").replace('\r', "\n"))
}

/// `str(Path)`.
fn py_str(p: &Path) -> String {
    workspaces_rs::port::path_str(p)
}

/// local_ai.load_generation_skills(): every skill topic file, else the legacy single file.
fn load_generation_skills() -> (String, String) {
    const TOPICS: [&str; 8] = ["core", "3d_models", "2d_sprites", "textures", "tilesets", "audio", "animation", "rigging"];
    let dir = base_dir().join("skills");
    let texts: Vec<String> = TOPICS
        .iter()
        .map(|t| dir.join(format!("{t}.md")))
        .filter(|p| p.exists())
        .filter_map(|p| read_text_ignore(&p))
        .map(|t| t.trim_matches(|c: char| c.is_whitespace()).to_string())
        .collect();
    if !texts.is_empty() {
        return (texts.join("\n\n---\n\n"), py_str(&dir));
    }
    let legacy = dir.join("generations_skills.md");
    if legacy.is_file()
        && let Some(t) = read_text_ignore(&legacy)
    {
        return (t, py_str(&legacy));
    }
    (String::new(), String::new())
}

async fn api_ai_howto() -> Response {
    let mut text = "You are the AI Copilot for CodeForge Studio Pro (2D/3D/Audio procedural game asset studio).".to_string();
    let mut path = String::new();
    let mut candidates: Vec<PathBuf> = ["how to for ai.md", "how to for ai", "how to for ai.txt"]
        .iter()
        .map(|name| base_dir().join("docs").join("dev").join(name))
        .collect();
    // Legacy layout fallback for older checkouts.
    candidates.extend(
        ["how to for ai.md", "how to for ai", "how to for ai.txt"]
            .iter()
            .map(|name| base_dir().join(name)),
    );
    for p in candidates {
        if p.is_file()
            && let Some(t) = read_text_ignore(&p)
        {
            text = t;
            path = py_str(&p);
            break;
        }
    }
    let (skills_text, skills_path) = load_generation_skills();
    if !skills_text.is_empty() {
        text = format!("{text}\n\n---\n\n{skills_text}");
        path = if path.is_empty() { skills_path } else { format!("{path} + {skills_path}") };
    }
    web::json(&json!({
        "path": path,
        "chars": text.chars().count(),
        "content": text,
    }))
}

fn jobs_db_path() -> PathBuf {
    active_output_dir().join("jobs.db")
}

fn row_to_job(row: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    let id: String = row.get("id")?;
    let kind: String = row.get("kind")?;
    let status: String = row.get("status")?;
    let progress: i64 = row.get("progress")?;
    let message: String = row.get("message")?;
    let payload_s: String = row.get("payload_json")?;
    let result_s: Option<String> = row.get("result_json")?;
    let error: Option<String> = row.get("error")?;
    let created_at: f64 = row.get("created_at")?;
    let updated_at: f64 = row.get("updated_at")?;
    let payload: Value = serde_json::from_str(&payload_s).unwrap_or_else(|_| json!({}));
    let result: Value = result_s
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or(Value::Null);
    Ok(json!({
        "id": id,
        "kind": kind,
        "status": status,
        "progress": progress,
        "message": message,
        "error": error,
        "created_at": created_at,
        "updated_at": updated_at,
        "payload": payload,
        "result": result,
    }))
}

async fn api_jobs_list() -> Response {
    let db = jobs_db_path();
    let mut jobs = Vec::new();
    if db.exists()
        && let Ok(conn) = Connection::open(&db)
        && let Ok(mut stmt) = conn.prepare("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 30")
        && let Ok(rows) = stmt.query_map([], row_to_job)
    {
        for r in rows.flatten() {
            jobs.push(r);
        }
    }
    web::json(&json!({ "jobs": jobs }))
}

async fn api_jobs_get(AxPath(job_id): AxPath<String>) -> Response {
    let db = jobs_db_path();
    if db.exists()
        && let Ok(conn) = Connection::open(&db)
        && let Ok(job) = conn.query_row("SELECT * FROM jobs WHERE id = ?1", [&job_id], row_to_job)
    {
        return web::json(&job);
    }
    web::detail(404, "Job not found")
}

pub fn routes() -> Router<Original> {
    Router::new()
        .route("/", get(page_index))
        .route("/engine-editor", get(page_engine_editor))
        .route("/levels", get(page_levels))
        .route("/static/{*path}", get(static_web))
        .route("/output/{*path}", get(static_output))
        .route("/play-web/{*path}", get(static_play_web))
        .route("/api/skybox/presets", get(api_skybox_presets))
        .route("/api/texture/presets", get(api_texture_presets))
        .route("/api/ai/howto", get(api_ai_howto))
        .route("/api/jobs", get(api_jobs_list))
        .route("/api/jobs/{job_id}", get(api_jobs_get))
}
