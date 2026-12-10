//! Native Rust versions of server.py's small read routes: /api/assets, /api/scene/list, /api/clips,
//! /api/ai/settings, /api/ai/slot, /api/health, /api/levels/copilot/lessons, plus FastAPI's own 404.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use axum::Router;
use axum::extract::Query;
use axum::response::Response;
use axum::routing::get;
use codeforge_web as web;
use serde_json::{Map, Value, json};

use crate::original::{self, Original};
use crate::py_routes::{MOUNTS, ROUTES};

fn base_dir() -> PathBuf {
    std::env::var("CODEFORGE_BASE_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn output_dir() -> PathBuf {
    workspaces_rs::port::workspace_path(None, "output").unwrap_or_else(|_| {
        std::env::var("CODEFORGE_OUTPUT_DIR")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| base_dir().join("output"))
    })
}

/// `Path.read_text(encoding="utf-8")` (strict: invalid UTF-8 is an error), universal newlines.
fn read_text(p: &Path) -> Option<String> {
    let raw = fs::read(p).ok()?;
    let s = String::from_utf8(raw).ok()?;
    Some(s.replace("\r\n", "\n").replace('\r', "\n"))
}

fn read_json(p: &Path) -> Option<Value> {
    serde_json::from_str(&read_text(p)?).ok()
}

/// Windows `sorted(Path...)`: compares case-insensitively.
fn sort_key(p: &Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default()
}

/// `sorted(dir.glob("*.json"))`.
fn json_files(dir: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(dir)
        .map(|rd| {
            rd.flatten()
                .map(|e| e.path())
                .filter(|p| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("json")))
                .collect()
        })
        .unwrap_or_default();
    v.sort_by_key(|p| sort_key(p));
    v
}

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().is_some_and(|f| f != 0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

// ---------------------------------------------------------------- /api/assets, /api/scene/list, /api/clips

/// pipeline.list_generated_assets(OUTPUT_DIR, project_id)
async fn api_assets(Query(q): Query<HashMap<String, String>>) -> Response {
    let root = output_dir();
    let project = q.get("project_id").filter(|s| !s.is_empty());
    let mut subs: Vec<PathBuf> = fs::read_dir(&root)
        .map(|rd| rd.flatten().map(|e| e.path()).collect())
        .unwrap_or_default();
    subs.sort_by_key(|p| sort_key(p));
    subs.reverse();
    let mut items = Vec::new();
    for sub in subs {
        let rec = sub.join("recipe.json");
        if !(sub.is_dir() && rec.exists()) {
            continue;
        }
        let Some(m) = read_json(&rec) else { continue };
        if let Some(pid) = project
            && pid != "all"
        {
            let Some(obj) = m.as_object() else { continue };
            let have = obj.get("project_id").cloned().unwrap_or_else(|| json!("default"));
            if have != json!(pid) {
                continue;
            }
        }
        items.push(m);
    }
    web::json(&json!({ "assets": items }))
}

/// server.api_scene_list: BASE_DIR/scenes/*.json
async fn api_scene_list() -> Response {
    let mut items = Vec::new();
    for p in json_files(&base_dir().join("scenes")) {
        let Some(Value::Object(d)) = read_json(&p) else { continue };
        let count = match d.get("items") {
            None => 0,
            Some(Value::Array(a)) => a.len(),
            Some(Value::Object(o)) => o.len(),
            Some(Value::String(s)) => s.chars().count(),
            Some(_) => continue, // len() of a number raises; the scene is skipped
        };
        let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let arena = d.get("arena_half").cloned().unwrap_or_else(|| json!(40));
        items.push(json!({ "name": stem, "count": count, "arena_half": arena }));
    }
    web::json(&json!({ "scenes": items }))
}

/// anim_tools.list_library_clips(): BASE_DIR/library/clips/*.json
async fn api_clips() -> Response {
    let clips: Vec<Value> = json_files(&base_dir().join("library").join("clips"))
        .iter()
        .filter_map(|p| read_json(p))
        .collect();
    web::json(&json!({ "clips": clips }))
}

// ---------------------------------------------------------------- AI settings / slot / health

const SETTINGS_KEYS: [&str; 10] = [
    "active_provider", "url", "model", "api_key", "temperature", "launcher", "setup_done", "online_references",
    "auto_compact", "context_size",
];
const DEFAULT_URL: &str = "http://127.0.0.1:8080";

fn providers() -> Value {
    let p = |name: &str, url: &str, hint: &str| json!({"name": name, "url": url, "model": "auto", "api_key": "", "hint": hint});
    json!({
        "llamacpp": p("llama.cpp (llama-server)", "http://127.0.0.1:8080", "Start with: llama-server -m your-model.gguf --port 8080"),
        "ollama": p("Ollama", "http://127.0.0.1:11434", "Install Ollama, then run: ollama pull qwen2.5-coder:7b"),
        "lmstudio": p("LM Studio", "http://127.0.0.1:1234", "In LM Studio open the Developer tab, load a model and press Start Server."),
        "koboldcpp": p("KoboldCpp", "http://127.0.0.1:5001", "Run koboldcpp with your model; its OpenAI endpoint is on port 5001."),
        "jan": p("Jan", "http://127.0.0.1:1337", "In Jan open Settings > Local API Server and start it."),
        "vllm": p("vLLM", "http://127.0.0.1:8000", "Run: vllm serve <model> --port 8000"),
        "textgen": p("text-generation-webui", "http://127.0.0.1:5000", "Start text-generation-webui with the --api flag."),
        "localai": p("LocalAI", "http://127.0.0.1:8080", "Run the LocalAI container or binary; it listens on port 8080."),
        "gpt4all": p("GPT4All", "http://127.0.0.1:4891", "In GPT4All enable Settings > Enable Local API Server."),
        "custom": p("Other OpenAI-compatible server", "http://127.0.0.1:8080", "Any server with a /v1/chat/completions endpoint. Add an API key if it needs one."),
    })
}

/// local_ai.normalize_base_url
pub fn normalize_base_url(url: &str) -> String {
    let mut u = url.trim().to_string();
    if u.is_empty() {
        return u;
    }
    if !u.contains("://") {
        u = format!("http://{u}");
    }
    u = u.trim_end_matches('/').to_string();
    for suffix in ["/chat/completions", "/completions", "/models", "/v1", "/api"] {
        if u.to_lowercase().ends_with(suffix) {
            u = u[..u.len() - suffix.len()].trim_end_matches('/').to_string();
        }
    }
    u
}

fn settings_path() -> PathBuf {
    std::env::var("CODEFORGE_AI_SETTINGS")
        .ok()
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| base_dir().join("ai_settings.json"))
}

/// local_ai.load_ai_settings()
pub fn load_ai_settings() -> Map<String, Value> {
    let path = settings_path();
    let exists = path.exists();
    let cfg: Map<String, Value> = if exists {
        fs::read(&path)
            .ok()
            .and_then(|b| String::from_utf8(b).ok())
            .and_then(|s| serde_json::from_str::<Value>(&s).ok())
            .and_then(|v| v.as_object().cloned())
            .unwrap_or_default()
    } else {
        Map::new()
    };
    let mut out = json!({
        "active_provider": "auto", "url": "", "model": "auto", "api_key": "", "temperature": 0.35, "launcher": "",
        "setup_done": exists && truthy(cfg.get("url")), "online_references": true, "auto_compact": true, "context_size": 0,
    })
    .as_object()
    .cloned()
    .unwrap_or_default();
    for (k, v) in &cfg {
        if SETTINGS_KEYS.contains(&k.as_str()) {
            out.insert(k.clone(), v.clone());
        }
    }
    let url = out.get("url").and_then(Value::as_str).unwrap_or("").to_string();
    out.insert("url".into(), json!(normalize_base_url(&url)));
    let mut provs = providers().as_object().cloned().unwrap_or_default();
    if let Some(Value::Object(saved)) = cfg.get("providers") {
        for (k, v) in saved {
            if provs.contains_key(k) {
                continue;
            }
            if let Value::Object(o) = v
                && truthy(o.get("url"))
            {
                provs.insert(
                    k.clone(),
                    json!({
                        "name": o.get("name").cloned().unwrap_or_else(|| json!(k)),
                        "url": o["url"].clone(),
                        "model": o.get("model").cloned().unwrap_or_else(|| json!("auto")),
                        "api_key": o.get("api_key").cloned().unwrap_or_else(|| json!("")),
                    }),
                );
            }
        }
    }
    out.insert("providers".into(), Value::Object(provs));
    out
}

async fn api_ai_settings() -> Response {
    web::json(&Value::Object(load_ai_settings()))
}

fn http() -> &'static reqwest::Client {
    static C: OnceLock<reqwest::Client> = OnceLock::new();
    C.get_or_init(|| reqwest::Client::builder().no_proxy().build().expect("an HTTP client"))
}

enum Got {
    Json(Value),
    Status(u16),
    Fail,
}

/// local_ai._get_json: JSON when the body starts with { or [, else {"status": body}.
async fn get_json(url: &str, timeout: f64, api_key: &str) -> Got {
    let mut rq = http().get(url).timeout(Duration::from_secs_f64(timeout));
    if !api_key.is_empty() {
        rq = rq.header("Authorization", format!("Bearer {api_key}"));
    }
    let Ok(resp) = rq.send().await else { return Got::Fail };
    let st = resp.status().as_u16();
    if st >= 400 {
        return Got::Status(st);
    }
    let Ok(bytes) = resp.bytes().await else { return Got::Fail };
    let body = String::from_utf8_lossy(&bytes).into_owned();
    let t = body.trim();
    if t.starts_with('{') || t.starts_with('[') {
        serde_json::from_str(&body).map_or(Got::Fail, Got::Json)
    } else {
        Got::Json(json!({ "status": t }))
    }
}

/// local_ai.list_models (only the ids, in the server's order).
async fn list_models(url: &str, api_key: &str) -> Vec<String> {
    for (path, list, keys) in [("/v1/models", "data", &["id"][..]), ("/api/tags", "models", &["name", "model"][..])] {
        if let Got::Json(Value::Object(d)) = get_json(&format!("{url}{path}"), 3.0, api_key).await {
            let ids: Vec<String> = d
                .get(list)
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .filter_map(|m| m.as_object())
                        .filter_map(|m| keys.iter().find_map(|k| m.get(*k).filter(|v| truthy(Some(v)))))
                        .filter_map(|v| v.as_str().map(str::to_string))
                        .collect()
                })
                .unwrap_or_default();
            if !ids.is_empty() {
                return ids;
            }
        }
    }
    Vec::new()
}

fn model_cache() -> &'static Mutex<HashMap<String, String>> {
    static M: OnceLock<Mutex<HashMap<String, String>>> = OnceLock::new();
    M.get_or_init(|| Mutex::new(HashMap::new()))
}

fn launcher_exists(cfg: &Map<String, Value>) -> bool {
    let raw = cfg.get("launcher").and_then(Value::as_str).unwrap_or("").trim().trim_matches('"').to_string();
    if !raw.is_empty() {
        return Path::new(&raw).exists();
    }
    Path::new(r"D:\llama Ternary Bonsai and tiel\tiel\tiel coder launcher.bat").exists()
}

/// local_ai.check_tiel_status(timeout=...)
pub async fn check_ai_status(timeout: f64) -> Value {
    let cfg = load_ai_settings();
    let url = cfg.get("url").and_then(Value::as_str).unwrap_or("").to_string();
    let model = cfg.get("model").filter(|v| truthy(Some(v))).cloned().unwrap_or_else(|| json!("auto"));
    let api_key = cfg.get("api_key").and_then(Value::as_str).unwrap_or("").to_string();
    let mut base = json!({
        "url": url, "model": model, "provider": cfg.get("active_provider").cloned().unwrap_or_else(|| json!("auto")),
        "launcher_exists": launcher_exists(&cfg), "setup_done": truthy(cfg.get("setup_done")),
    });
    let set = |base: &mut Value, online: bool, status: Value| {
        base["online"] = json!(online);
        base["status"] = status;
    };
    if url.is_empty() {
        set(&mut base, false, json!("not configured"));
        return base;
    }
    for probe in [format!("{url}/health"), format!("{url}/v1/models"), format!("{url}/api/tags")] {
        match get_json(&probe, timeout, &api_key).await {
            Got::Status(503) => {
                set(&mut base, false, json!("loading model"));
                return base;
            }
            Got::Json(data) => {
                let st = match &data {
                    Value::Object(o) => o.get("status").cloned().unwrap_or_else(|| json!("ok")),
                    _ => json!("ok"),
                };
                let st_ok = ["ok", "ready", "no slot available"].iter().any(|s| st == json!(s));
                let online = st_ok || data.as_object().is_some_and(|o| o.contains_key("data") || o.contains_key("models"));
                if online {
                    let m = model.as_str().unwrap_or("auto").to_string();
                    let shown = if m.is_empty() || m.eq_ignore_ascii_case("auto") {
                        let key = format!("{url}|{m}");
                        let cached = model_cache().lock().ok().and_then(|c| c.get(&key).cloned());
                        match cached {
                            Some(c) => c,
                            None => {
                                let ids = list_models(&url, &api_key).await;
                                let chosen = ids.first().cloned().unwrap_or_else(|| "local-model".into());
                                if let Ok(mut c) = model_cache().lock() {
                                    c.insert(key, chosen.clone());
                                }
                                chosen
                            }
                        }
                    } else {
                        m
                    };
                    let st_s = py_str(&st);
                    set(&mut base, true, json!(st_s));
                    base["model"] = json!(shown);
                    return base;
                }
            }
            _ => {}
        }
    }
    set(&mut base, false, json!("offline"));
    base
}

/// ai_copilot.get_copilot_status() + ai_memory.get_slot_queue_stats(): the copilot still runs in the original
/// while its routes fall back, so this process reports the idle state until those routes are ported.
fn copilot_and_queue() -> (Value, Value) {
    (
        json!({"active": false, "stage": "idle", "detail": "", "action_index": 0, "action_total": 0, "started_at": 0.0}),
        json!({"queue_depth": 0, "active_task": "", "total_served": 0}),
    )
}

/// Python `str()` of a JSON value.
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Null => "None".into(),
        Value::Number(n) => n.as_i64().map(|i| i.to_string()).or_else(|| n.as_f64().map(web::pyjson::float_repr)).unwrap_or_default(),
        other => other.to_string(),
    }
}

fn as_int(v: Option<&Value>) -> i64 {
    match v {
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_f64().map(|f| f as i64)).unwrap_or(0),
        Some(Value::Bool(b)) => i64::from(*b),
        Some(Value::String(s)) => s.trim().parse().unwrap_or(0),
        _ => 0,
    }
}

/// server._query_llama_slot(url, timeout)
async fn query_llama_slot(base_url: Option<&str>, timeout: f64) -> Value {
    let (copilot, queue) = copilot_and_queue();
    let cfg = load_ai_settings();
    let url = base_url
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| cfg.get("url").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string))
        .unwrap_or_else(|| DEFAULT_URL.to_string());
    let url = url.trim_end_matches('/');
    if let Ok(resp) = http().get(format!("{url}/slots")).timeout(Duration::from_secs_f64(timeout)).send().await
        && resp.status().is_success()
        && let Ok(bytes) = resp.bytes().await
        && let Ok(Value::Array(slots)) = serde_json::from_slice::<Value>(&bytes)
        && let Some(Value::Object(s0)) = slots.first()
    {
        let nt = match s0.get("next_token") {
            Some(Value::Array(a)) => a.first().and_then(Value::as_object).cloned().unwrap_or_default(),
            _ => Map::new(),
        };
        return json!({
            "online": true,
            "busy": truthy(s0.get("is_processing")),
            "n_ctx": as_int(s0.get("n_ctx")),
            "prompt_tokens": as_int(s0.get("n_prompt_tokens")),
            "processed_tokens": as_int(s0.get("n_prompt_tokens_processed")),
            "cached_tokens": as_int(s0.get("n_prompt_tokens_cache")),
            "decoded_tokens": as_int(nt.get("n_decoded")),
            "n_remain": nt.get("n_remain").map_or(-1, |v| as_int(Some(v))),
            "copilot": copilot,
            "queue": queue,
        });
    }
    json!({ "online": false, "busy": false, "copilot": copilot, "queue": queue })
}

async fn api_ai_slot(Query(q): Query<HashMap<String, String>>) -> Response {
    web::json(&query_llama_slot(q.get("url").map(String::as_str), 1.2).await)
}

/// shutil.which("blender") on Windows: cwd, then each PATH folder, trying the PATHEXT endings.
fn which(cmd: &str) -> Option<String> {
    let exts: Vec<String> = std::env::var("PATHEXT")
        .unwrap_or_else(|_| ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC".into())
        .split(';')
        .filter(|e| !e.is_empty())
        .map(str::to_string)
        .collect();
    let mut dirs = vec![".".to_string()];
    dirs.extend(std::env::var("PATH").unwrap_or_default().split(';').filter(|d| !d.is_empty()).map(str::to_string));
    let mut seen = std::collections::HashSet::new();
    for d in dirs {
        if !seen.insert(d.to_lowercase()) {
            continue;
        }
        for e in &exts {
            let name = format!("{cmd}{e}");
            let p = Path::new(&d).join(&name);
            if p.is_file() {
                return Some(if d == "." { format!(".\\{name}") } else { format!("{}\\{name}", d.trim_end_matches(['\\', '/'])) });
            }
        }
    }
    None
}

/// blender_backend.find_blender_exe()
fn find_blender_exe() -> Option<String> {
    let env = std::env::var("CODEFORGE_BLENDER").unwrap_or_default();
    let env = env.trim().trim_matches('"');
    if !env.is_empty() && Path::new(env).exists() {
        return Some(env.to_string());
    }
    if let Some(w) = which("blender") {
        return Some(w);
    }
    for v in ["5.2", "5.1", "5.0", "4.3", "4.2"] {
        let p = format!(r"C:\Program Files\Blender Foundation\Blender {v}\blender.exe");
        if Path::new(&p).exists() {
            return Some(p);
        }
    }
    // glob(r"<dir>\Blender*\blender.exe"), newest first; then Steam, then the per-user install.
    let installs = |dir: PathBuf| -> Option<String> {
        let mut hits: Vec<String> = fs::read_dir(&dir)
            .map(|rd| {
                rd.flatten()
                    .filter(|e| e.file_name().to_string_lossy().to_lowercase().starts_with("blender"))
                    .map(|e| e.path().join("blender.exe"))
                    .filter(|p| p.exists())
                    .map(|p| p.to_string_lossy().into_owned())
                    .collect()
            })
            .unwrap_or_default();
        hits.sort();
        hits.pop()
    };
    if let Some(h) = installs(PathBuf::from(r"C:\Program Files\Blender Foundation")) {
        return Some(h);
    }
    let steam = r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe";
    if Path::new(steam).exists() {
        return Some(steam.to_string());
    }
    let local = std::env::var("LOCALAPPDATA").ok()?;
    installs(Path::new(&local).join("Programs").join("Blender Foundation"))
}

/// blender_backend.detect_gpu_vram()
fn detect_gpu_vram() -> Value {
    let none = json!({"detected": false, "gpu_name": "", "used_mb": 0, "total_mb": 0, "usage_pct": 0.0, "co_op_cpu_bake": true});
    let exe = which("nvidia-smi").unwrap_or_else(|| r"C:\Windows\System32\nvidia-smi.exe".into());
    let mut cmd = std::process::Command::new(exe);
    cmd.args(["--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"]);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let Ok(out) = cmd.output() else { return none };
    let text = String::from_utf8_lossy(&out.stdout).trim().to_string();
    if !out.status.success() || text.is_empty() {
        return none;
    }
    let parts: Vec<&str> = text.lines().next().unwrap_or("").split(',').map(str::trim).collect();
    if parts.len() < 3 {
        return none;
    }
    let (Ok(used), Ok(total)) = (parts[1].parse::<f64>(), parts[2].parse::<f64>()) else { return none };
    let total = total.max(1.0);
    let pct: f64 = format!("{:.1}", used / total * 100.0).parse().unwrap_or(0.0);
    json!({"detected": true, "gpu_name": parts[0], "used_mb": used as i64, "total_mb": total as i64,
           "usage_pct": pct, "co_op_cpu_bake": pct >= 78.0})
}

async fn api_health() -> Response {
    let (ai, slot, blender) = tokio::join!(check_ai_status(1.5), query_llama_slot(None, 1.0), async {
        tokio::task::spawn_blocking(|| {
            let exe = find_blender_exe();
            json!({"available": exe.is_some(), "path": exe.unwrap_or_default(), "vram": detect_gpu_vram()})
        })
        .await
        .unwrap_or(Value::Null)
    });
    web::json(&json!({ "ok": true, "ai": ai, "slot": slot, "blender": blender }))
}

// ---------------------------------------------------------------- /api/levels/copilot/lessons

/// map_copilot.load_lessons(max_chars)
fn load_lessons(max_chars: usize) -> String {
    let text = read_text(&base_dir().join("skills").join("map_maker_lessons.md")).unwrap_or_default();
    let learned = ai_lessons_rs::port::lessons_for_task("map".into())
        .unwrap_or_default()
        .replace("### Recent mistakes to avoid (auto lessons)\n", "");
    let is_item = |ln: &&str| ln.trim().starts_with("- ");
    let lines: Vec<&str> = text.lines().filter(is_item).collect();
    let learned_lines: Vec<&str> = learned.lines().filter(is_item).filter(|ln| !lines.contains(ln)).collect();
    let mut out: Vec<String> = Vec::new();
    let mut total = 0usize;
    for ln in learned_lines {
        out.push(format!("{ln}  (you did this recently)"));
        total += ln.chars().count() + 25;
    }
    let mut tail = Vec::new();
    for ln in lines.iter().rev() {
        let n = ln.chars().count();
        if total + n > max_chars {
            break;
        }
        tail.push(ln.to_string());
        total += n + 1;
    }
    tail.reverse();
    out.extend(tail);
    out.join("\n")
}

async fn api_levels_lessons() -> Response {
    web::json(&json!({ "lessons": load_lessons(100_000) }))
}

// ---------------------------------------------------------------- FastAPI 404

fn matches(pattern: &str, path: &str) -> bool {
    let pat: Vec<&str> = pattern.trim_start_matches('/').split('/').collect();
    let got: Vec<&str> = path.trim_start_matches('/').split('/').collect();
    for (i, seg) in pat.iter().enumerate() {
        if seg.starts_with('{') && seg.ends_with(":path}") {
            return got.len() > i;
        }
        let Some(g) = got.get(i) else { return false };
        if seg.starts_with('{') {
            if g.is_empty() {
                return false;
            }
        } else if seg != g {
            return false;
        }
    }
    got.len() == pat.len()
}

/// True when server.py serves nothing at this path (no route, no mount, not even after the trailing-slash redirect).
pub fn unknown_to_python(path: &str) -> bool {
    let alt = if path.len() > 1 && path.ends_with('/') { path.trim_end_matches('/').to_string() } else { format!("{path}/") };
    let known = |p: &str| {
        ROUTES.iter().any(|r| matches(r, p)) || MOUNTS.iter().any(|m| p == *m || p.starts_with(&format!("{m}/")))
    };
    !(known(path) || known(&alt))
}

// ---------------------------------------------------------------- engine updater

fn port_result(r: Result<Value, String>) -> Response {
    match r {
        Ok(v) => web::json(&v),
        Err(_) => web::internal_error(),
    }
}

/// GET /api/engine/updates?online=true
async fn api_engine_updates(Query(q): Query<HashMap<String, String>>) -> Response {
    let online = q.get("online").is_none_or(|v| !matches!(v.to_ascii_lowercase().as_str(), "false" | "0" | "no" | "off" | "f" | "n"));
    port_result(tokio::task::spawn_blocking(move || engine_bridge_rs::port::check_engine_updates(online)).await.unwrap_or_else(|e| Err(e.to_string())))
}

/// POST /api/engine/update?rebuild=true
async fn api_engine_update(Query(q): Query<HashMap<String, String>>) -> Response {
    let rebuild = q.get("rebuild").is_none_or(|v| !matches!(v.to_ascii_lowercase().as_str(), "false" | "0" | "no" | "off" | "f" | "n"));
    port_result(engine_bridge_rs::port::trigger_engine_update(rebuild))
}

pub fn routes() -> Router<Original> {
    Router::new()
        .route("/api/assets", get(api_assets).fallback(original::proxy))
        .route("/api/scene/list", get(api_scene_list).fallback(original::proxy))
        .route("/api/clips", get(api_clips).fallback(original::proxy))
        .route("/api/ai/settings", get(api_ai_settings).fallback(original::proxy))
        .route("/api/ai/slot", get(api_ai_slot).fallback(original::proxy))
        .route("/api/health", get(api_health).fallback(original::proxy))
        .route("/api/levels/copilot/lessons", get(api_levels_lessons).fallback(original::proxy))
        .route("/api/engine/updates", get(api_engine_updates).fallback(original::proxy))
        .route("/api/engine/update", axum::routing::post(api_engine_update).fallback(original::proxy))
}
