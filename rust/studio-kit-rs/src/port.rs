//! The Rust port of `generators/studio_kit.py`.

#![forbid(unsafe_code)]

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use chrono::Local;
use regex::Regex;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use zip::write::SimpleFileOptions;

const DESIGN_TEMPLATES: &[&str] = &[
    "game-concept",
    "game-pillars",
    "game-brief",
    "game-design-document",
    "difficulty-curve",
    "economy-model",
    "faction-design",
    "hud-design",
    "accessibility-requirements",
    "art-bible",
    "sound-bible",
    "level-design-document",
    "player-journey",
    "narrative-character-sheet",
];
const QA_TEMPLATES: &[&str] = &[
    "playtest-report",
    "bug-report",
    "test-plan",
    "soak-test-protocol",
    "prototype-report",
    "vertical-slice-report",
    "post-mortem",
    "session-state",
];
const RELEASE_TEMPLATES: &[&str] = &[
    "release-checklist-template",
    "launch-checklist",
    "certification-itch",
    "certification-steam",
    "certification-console",
    "certification-none",
    "patch-notes",
    "release-notes",
    "changelog-template",
];

const GENRE_ALIASES: &[(&str, &str)] = &[
    ("fps", "first-person-shooter"),
    ("shooter", "first-person-shooter"),
    ("zombies", "survival-horror"),
    ("zombie", "survival-horror"),
    ("rts", "real-time-strategy"),
    ("jrpg", "turn-based-jrpg"),
    ("roguelike", "traditional-roguelike"),
    ("roguelite", "action-roguelite"),
    ("td", "tower-defense"),
    ("moba", "moba"),
    ("platformer", "platformer"),
    ("racing", "racing"),
    ("horror", "survival-horror"),
];

const ENTRY_POINTS: &[&str] = &["on_start", "on_update", "on_collision", "on_ui", "on_input"];
const ASSET_EXTS: &[&str] = &[
    ".glb", ".gltf", ".png", ".jpg", ".jpeg", ".wav", ".ogg", ".mp3", ".obj",
];

fn base_dir() -> PathBuf {
    std::env::var("CODEFORGE_BASE_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn kit_dir() -> PathBuf {
    base_dir().join("skills").join("studio_kit")
}

fn templates_dir() -> PathBuf {
    kit_dir().join("templates")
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

fn workspace_root() -> PathBuf {
    let base = base_dir();
    let ws_base = std::env::var("CODEFORGE_WORKSPACES_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| base.join("workspaces"));
    let state_file = ws_base.join("workspaces.json");
    if let Ok(raw) = fs::read_to_string(&state_file)
        && let Ok(doc) = serde_json::from_str::<Value>(&raw)
        && let Some(active) = doc.get("active").and_then(|v| v.as_str())
        && active != "default"
    {
        if let Some(ws_list) = doc.get("workspaces").and_then(|v| v.as_array())
            && let Some(ws) = ws_list
                .iter()
                .find(|w| w.get("id").and_then(|v| v.as_str()) == Some(active))
            && let Some(p) = ws.get("path").and_then(|v| v.as_str())
            && !p.is_empty()
        {
            return PathBuf::from(p);
        }
        return ws_base.join(active);
    }
    base
}

fn workspace_assets_dir() -> PathBuf {
    let root = workspace_root();
    if root == base_dir() {
        std::env::var("CODEFORGE_OUTPUT_DIR")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| root.join("output"))
    } else {
        root.join("assets")
    }
}

fn safe_doc_name(name: &str) -> Result<String, String> {
    let lower = name.trim().to_ascii_lowercase().replace(' ', "-");
    let stripped = lower.strip_suffix(".md").unwrap_or(&lower);
    let clean: String = stripped
        .chars()
        .filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '_' || *c == '-')
        .collect();
    if clean.is_empty() {
        return Err("ValueError: A document name is required".to_string());
    }
    Ok(clean)
}

fn read_text_lossy(p: &Path) -> String {
    fs::read(p)
        .map(|b| String::from_utf8_lossy(&b).replace("\r\n", "\n"))
        .unwrap_or_default()
}

fn write_text_crlf(p: &Path, text: &str) -> Result<(), String> {
    let body = if cfg!(windows) {
        text.replace("\r\n", "\n").replace('\n', "\r\n")
    } else {
        text.to_string()
    };
    fs::write(p, body.as_bytes()).map_err(|e| format!("OSError: {e}"))
}

/// Port of `design_dir` (`generators/studio_kit.py:54`).
pub fn design_dir() -> Result<PathBuf, String> {
    let d = workspace_root().join("design");
    fs::create_dir_all(&d).map_err(|e| format!("OSError: {e}"))?;
    Ok(d)
}

/// Port of `load_kit_settings` (`generators/studio_kit.py:64`).
pub fn load_kit_settings() -> Result<Value, String> {
    let mut data = Map::new();
    data.insert("genre".into(), Value::from("auto"));
    data.insert("persona".into(), Value::from("auto"));
    data.insert("review_gate".into(), Value::from(true));
    let p = workspace_root().join("design").join("_kit.json");
    if let Ok(raw) = fs::read_to_string(&p)
        && let Ok(Value::Object(m)) = serde_json::from_str::<Value>(&raw)
    {
        for (k, v) in m {
            data.insert(k, v);
        }
    }
    Ok(Value::Object(data))
}

/// Port of `save_kit_settings` (`generators/studio_kit.py:75`).
pub fn save_kit_settings(
    genre: Option<String>,
    persona: Option<String>,
    review_gate: Option<bool>,
) -> Result<Value, String> {
    let mut data = load_kit_settings()?;
    if let Some(g) = genre {
        if g != "auto" && !list_genres()?.contains(&g) {
            return Err(format!("ValueError: Unknown genre: {g}"));
        }
        data["genre"] = Value::from(g);
    }
    if let Some(p) = persona {
        if p != "auto" && !list_personas()?.contains(&p) {
            return Err(format!("ValueError: Unknown persona: {p}"));
        }
        data["persona"] = Value::from(p);
    }
    if let Some(rg) = review_gate {
        data["review_gate"] = Value::from(rg);
    }
    let dd = design_dir()?;
    let text = serde_json::to_string_pretty(&data).unwrap_or_else(|_| "{}".to_string());
    write_text_crlf(&dd.join("_kit.json"), &text)?;
    Ok(data)
}

fn md_stems(dir: &Path) -> Vec<String> {
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().and_then(|s| s.to_str()) == Some("md")
                && let Some(stem) = p.file_stem().and_then(|s| s.to_str())
            {
                out.push(stem.to_string());
            }
        }
    }
    out.sort();
    out
}

/// Port of `list_templates` (`generators/studio_kit.py:96`).
pub fn list_templates() -> Result<Value, String> {
    let have: HashSet<String> = md_stems(&templates_dir()).into_iter().collect();
    let design: Vec<String> = DESIGN_TEMPLATES
        .iter()
        .filter(|&&t| have.contains(t))
        .map(|s| s.to_string())
        .collect();
    let qa: Vec<String> = QA_TEMPLATES
        .iter()
        .filter(|&&t| have.contains(t))
        .map(|s| s.to_string())
        .collect();
    let release: Vec<String> = RELEASE_TEMPLATES
        .iter()
        .filter(|&&t| have.contains(t))
        .map(|s| s.to_string())
        .collect();
    let mut listed: HashSet<&str> = HashSet::new();
    for s in design.iter().chain(qa.iter()).chain(release.iter()) {
        listed.insert(s.as_str());
    }
    let mut other: Vec<String> = have
        .iter()
        .filter(|s| !listed.contains(s.as_str()))
        .cloned()
        .collect();
    other.sort();
    Ok(json!({
        "design": design,
        "qa": qa,
        "release": release,
        "other": other,
    }))
}

/// Port of `list_docs` (`generators/studio_kit.py:105`).
pub fn list_docs() -> Result<Vec<Value>, String> {
    let dd = design_dir()?;
    let mut files: Vec<PathBuf> = fs::read_dir(&dd)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("md"))
        .collect();
    files.sort();
    let mut out = Vec::new();
    for p in files {
        let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or("");
        let meta = p.metadata().ok();
        let chars = meta.as_ref().map_or(0, |m| m.len());
        let modified = meta
            .and_then(|m| m.modified().ok())
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map_or(0, |d| d.as_secs());
        out.push(json!({"name": stem, "chars": chars, "modified": modified}));
    }
    Ok(out)
}

/// Port of `read_template` (`generators/studio_kit.py:112`).
pub fn read_template(name: String) -> Result<String, String> {
    let n = safe_doc_name(&name)?;
    let p = templates_dir().join(format!("{n}.md"));
    if !p.exists() {
        return Err(format!("FileNotFoundError: No template named {name}"));
    }
    Ok(read_text_lossy(&p))
}

/// Port of `read_doc` (`generators/studio_kit.py:119`).
pub fn read_doc(name: String) -> Result<Value, String> {
    let n = safe_doc_name(&name)?;
    let p = design_dir()?.join(format!("{n}.md"));
    if p.exists() {
        return Ok(json!({"name": n, "exists": true, "content": read_text_lossy(&p)}));
    }
    let tpl = templates_dir().join(format!("{n}.md"));
    let content = if tpl.exists() {
        read_text_lossy(&tpl)
    } else {
        String::new()
    };
    Ok(json!({"name": n, "exists": false, "content": content}))
}

/// Port of `write_doc` (`generators/studio_kit.py:128`).
pub fn write_doc(name: String, content: String) -> Result<Value, String> {
    let n = safe_doc_name(&name)?;
    if content.trim().is_empty() {
        return Err("ValueError: Document content is empty".to_string());
    }
    let p = design_dir()?.join(format!("{n}.md"));
    write_text_crlf(&p, &content)?;
    Ok(json!({"name": n, "path": strip_unc(&p), "chars": content.chars().count()}))
}

/// Port of `ai_fill_doc` (`generators/studio_kit.py:137`).
pub fn ai_fill_doc(_name: String, _brief: String) -> Result<Value, String> {
    Err("RuntimeError: ai_fill_doc requires local_ai unit".to_string())
}

fn words_line(text: &str) -> Vec<String> {
    if let Ok(re) = Regex::new(r"^<!--\s*words:(.*?)-->")
        && let Some(caps) = re.captures(text)
    {
        return caps[1].split_whitespace().map(String::from).collect();
    }
    Vec::new()
}

fn strip_words(text: &str) -> String {
    if let Ok(re) = Regex::new(r"^<!--\s*words:.*?-->\s*") {
        return re.replace(text, "").into_owned();
    }
    text.to_string()
}

/// Port of `list_genres` (`generators/studio_kit.py:177`).
pub fn list_genres() -> Result<Vec<String>, String> {
    Ok(md_stems(&kit_dir().join("genres")))
}

fn genre_index() -> Vec<(String, String)> {
    let p = kit_dir().join("genres").join("_chipsets.yaml");
    let Ok(raw) = fs::read_to_string(&p) else {
        return Vec::new();
    };
    let mut out: Vec<(String, String)> = Vec::new();
    let re_head = Regex::new(r"^  ([a-z0-9\-]+):\s*$").ok();
    let re_field = Regex::new(r"^    (is|matches):\s*(.*)$").ok();
    for line in raw.lines() {
        if let Some(re) = &re_head
            && let Some(c) = re.captures(line)
        {
            let k = c[1].to_string();
            let v = k.replace('-', " ");
            out.push((k, v));
            continue;
        }
        if let Some(re) = &re_field
            && let Some(c) = re.captures(line)
            && let Some(last) = out.last_mut()
        {
            last.1.push(' ');
            last.1.push_str(&c[2]);
        }
    }
    out
}

fn norm_text(text: &str) -> String {
    let cleaned: String = text
        .to_ascii_lowercase()
        .chars()
        .map(|c| {
            if c.is_ascii_lowercase() || c.is_ascii_digit() || c == ' ' {
                c
            } else {
                ' '
            }
        })
        .collect();
    format!(" {cleaned} ")
}

/// Port of `detect_genre` (`generators/studio_kit.py:206`).
pub fn detect_genre(text: String) -> Result<Option<String>, String> {
    let t = norm_text(&text);
    for &(alias, g) in GENRE_ALIASES {
        if t.contains(&format!(" {alias} ")) {
            return Ok(Some(g.to_string()));
        }
    }
    let re_w = Regex::new(r"[a-z]{5,}").ok();
    let mut best: Option<String> = None;
    let mut score = 0usize;
    for (g, desc) in genre_index() {
        let name = g.replace('-', " ");
        let mut s = if t.contains(&format!(" {name} ")) {
            3
        } else {
            0
        };
        for w in name.split_whitespace() {
            if w.len() >= 4 && t.contains(&format!(" {w} ")) {
                s += 1;
            }
        }
        if let Some(re) = &re_w {
            let desc_low = desc.to_ascii_lowercase();
            let uniq: HashSet<&str> = re.find_iter(&desc_low).map(|m| m.as_str()).collect();
            for w in uniq {
                if t.contains(&format!(" {w} ")) {
                    s += 1;
                }
            }
        }
        if s > score {
            best = Some(g);
            score = s;
        }
    }
    Ok(if score >= 2 { best } else { None })
}

/// Port of `genre_sheet` (`generators/studio_kit.py:222`).
pub fn genre_sheet(genre: String) -> Result<String, String> {
    let n = safe_doc_name(&genre)?;
    let p = kit_dir().join("genres").join(format!("{n}.md"));
    Ok(if p.exists() {
        read_text_lossy(&p)
    } else {
        String::new()
    })
}

fn matching(folder: &str, text: &str, limit: usize) -> Vec<(String, String)> {
    let t = norm_text(text);
    let mut hits: Vec<(usize, String, String)> = Vec::new();
    for stem in md_stems(&kit_dir().join(folder)) {
        let p = kit_dir().join(folder).join(format!("{stem}.md"));
        let body = read_text_lossy(&p);
        let sc = words_line(&body)
            .iter()
            .filter(|w| t.contains(&format!(" {w} ")))
            .count();
        if sc > 0 {
            hits.push((sc, stem, strip_words(&body).trim().to_string()));
        }
    }
    hits.sort_by_key(|h| std::cmp::Reverse(h.0));
    hits.into_iter()
        .take(limit)
        .map(|(_, n, b)| (n, b))
        .collect()
}

/// Port of `list_personas` (`generators/studio_kit.py:239`).
pub fn list_personas() -> Result<Vec<String>, String> {
    Ok(md_stems(&kit_dir().join("roles")))
}

/// Port of `persona_text` (`generators/studio_kit.py:243`).
pub fn persona_text(name: String) -> Result<String, String> {
    let n = safe_doc_name(&name)?;
    let p = kit_dir().join("roles").join(format!("{n}.md"));
    Ok(if p.exists() {
        strip_words(&read_text_lossy(&p)).trim().to_string()
    } else {
        String::new()
    })
}

/// Port of `list_workflows` (`generators/studio_kit.py:248`).
pub fn list_workflows() -> Result<Vec<Value>, String> {
    let mut out = Vec::new();
    for stem in md_stems(&kit_dir().join("workflows")) {
        let p = kit_dir().join("workflows").join(format!("{stem}.md"));
        let body = strip_words(&read_text_lossy(&p)).trim().to_string();
        let title = body
            .lines()
            .next()
            .unwrap_or("")
            .trim_start_matches(['#', ' '])
            .trim()
            .to_string();
        out.push(json!({"name": stem, "title": title}));
    }
    Ok(out)
}

/// Port of `workflow_text` (`generators/studio_kit.py:256`).
pub fn workflow_text(name: String) -> Result<String, String> {
    let n = safe_doc_name(&name)?;
    let p = kit_dir().join("workflows").join(format!("{n}.md"));
    if !p.exists() {
        return Err(format!("FileNotFoundError: No workflow named {name}"));
    }
    Ok(strip_words(&read_text_lossy(&p)).trim().to_string())
}

/// Port of `recovery_text` (`generators/studio_kit.py:263`).
pub fn recovery_text() -> Result<String, String> {
    let p = kit_dir().join("agent_recovery.md");
    Ok(if p.exists() {
        read_text_lossy(&p).trim().to_string()
    } else {
        String::new()
    })
}

fn section_cap(text: &str, cap: usize) -> String {
    let t = text.trim();
    if t.chars().count() <= cap {
        return t.to_string();
    }
    let head: String = t.chars().take(cap).collect();
    match head.rsplit_once('\n') {
        Some((before, _)) => format!("{before}\n(...)"),
        None => format!("{head}\n(...)"),
    }
}

/// Port of `kit_block` (`generators/studio_kit.py:273`).
pub fn kit_block(messages: Vec<Value>, active_tab: String, budget: i64) -> Result<String, String> {
    let cfg = load_kit_settings()
        .unwrap_or_else(|_| json!({"genre":"auto","persona":"auto","review_gate":true}));
    let start = messages.len().saturating_sub(6);
    let recent = messages[start..]
        .iter()
        .filter_map(|m| m.get("content").and_then(|v| v.as_str()))
        .collect::<Vec<_>>()
        .join(" ");
    let mut parts = Vec::new();
    let mut persona = cfg
        .get("persona")
        .and_then(|v| v.as_str())
        .unwrap_or("auto")
        .to_string();
    if persona == "auto" {
        persona = matching("roles", &recent, 1)
            .into_iter()
            .next()
            .map(|(n, _)| n)
            .unwrap_or_default();
    }
    if !persona.is_empty() {
        parts.push(persona_text(persona)?);
    }
    let dd = workspace_root().join("design");
    let pillars = dd.join("game-pillars.md");
    if pillars.exists() {
        parts.push(format!(
            "## This game's pillars (every change must serve them)\n{}",
            section_cap(&read_text_lossy(&pillars), 1200)
        ));
    }
    let state = dd.join("session-state.md");
    if state.exists() {
        parts.push(format!(
            "## Last checkpoint (design/session-state.md)\n{}",
            section_cap(&read_text_lossy(&state), 700)
        ));
    }
    let mut genre = cfg
        .get("genre")
        .and_then(|v| v.as_str())
        .unwrap_or("auto")
        .to_string();
    if genre == "auto" {
        let concept_p = dd.join("game-concept.md");
        let concept: String = if concept_p.exists() {
            read_text_lossy(&concept_p).chars().take(1500).collect()
        } else {
            String::new()
        };
        genre = detect_genre(format!("{recent} {concept}"))?.unwrap_or_default();
    }
    if !genre.is_empty() {
        parts.push(format!(
            "## Genre sheet: {genre} (defaults and feel a first playable needs)\n{}",
            section_cap(&genre_sheet(genre.clone())?, 2200)
        ));
    }
    for (_, body) in matching("rules", &format!("{recent} {active_tab}"), 2) {
        parts.push(section_cap(&body, 1100));
    }
    for (_, body) in matching("workflows", &recent, 1) {
        parts.push(section_cap(&body, 900));
    }
    let max_b = budget.max(0) as usize;
    let mut out = String::new();
    for p in parts {
        if p.is_empty() {
            continue;
        }
        if out.len() + p.len() > max_b {
            break;
        }
        out.push_str("\n\n");
        out.push_str(&p);
    }
    Ok(if out.is_empty() {
        String::new()
    } else {
        format!("\n\n## STUDIO KIT{out}\n")
    })
}

/// Port of `pick_gate` (`generators/studio_kit.py:332`).
pub fn pick_gate(actions: Vec<String>) -> Result<String, String> {
    let has = |name: &str| actions.iter().any(|a| a == name);
    if has("playtest_check") {
        return Ok("playtest".to_string());
    }
    if has("engine_write_lua") || has("engine_edit_lua") {
        return Ok("code".to_string());
    }
    if has("engine_write_wgsl") || has("engine_screenshot") {
        return Ok("visual".to_string());
    }
    if has("design_write") {
        return Ok("design".to_string());
    }
    Ok("scope".to_string())
}

/// Port of `gate_prompt` (`generators/studio_kit.py:345`).
pub fn gate_prompt(gate: String) -> Result<String, String> {
    let n = safe_doc_name(&gate)?;
    let p = kit_dir().join("gates").join(format!("{n}.md"));
    Ok(if p.exists() {
        read_text_lossy(&p)
    } else {
        String::new()
    })
}

/// Port of `parse_verdict` (`generators/studio_kit.py:350`).
pub fn parse_verdict(text: String) -> Result<String, String> {
    let clean = Regex::new(r"(?is)<think>.*?</think>")
        .map(|re| re.replace_all(&text, "").trim().to_string())
        .unwrap_or_else(|_| text.trim().to_string());
    let head: String = clean
        .chars()
        .take(200)
        .collect::<String>()
        .to_ascii_uppercase();
    if let Ok(re) = Regex::new(r"\b(APPROVE|CONCERNS|REJECT)\b")
        && let Some(m) = re.find(&head)
    {
        return Ok(m.as_str().to_string());
    }
    Ok("CONCERNS".to_string())
}

/// Port of `run_review_gate` (`generators/studio_kit.py:356`).
pub fn run_review_gate(
    _user_text: String,
    _results: Vec<Value>,
    _reply: String,
) -> Result<Option<Value>, String> {
    Ok(None)
}

fn function_body(code: &str, name: &str) -> String {
    let pat = format!(r"function\s+{}\s*\(([^)]*)\)", regex::escape(name));
    let Ok(re) = Regex::new(&pat) else {
        return String::new();
    };
    let Some(m) = re.find(code) else {
        return String::new();
    };
    let start = m.end();
    let rest = &code[start..];
    let Ok(tok_re) = Regex::new(
        r#"(?s)--\[\[.*?\]\]|--[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(function|if|do|repeat|end|until)\b"#,
    ) else {
        return rest.to_string();
    };
    let mut depth = 1i32;
    for caps in tok_re.captures_iter(rest) {
        let Some(w) = caps.get(1).map(|g| g.as_str()) else {
            continue;
        };
        if matches!(w, "function" | "if" | "do" | "repeat") {
            depth += 1;
        } else if matches!(w, "end" | "until") {
            depth -= 1;
            if depth == 0
                && let Some(full) = caps.get(0)
            {
                return rest[..full.start()].to_string();
            }
        }
    }
    rest.to_string()
}

/// Port of `lua_rule_warnings` (`generators/studio_kit.py:431`).
pub fn lua_rule_warnings(code: String) -> Result<Vec<String>, String> {
    let mut warns = Vec::new();
    let src = Regex::new(r"(?s)--\[\[.*?\]\]|--[^\n]*")
        .map(|re| re.replace_all(&code, "").into_owned())
        .unwrap_or(code);
    let re_fn = Regex::new(r"^function[ \t]+([A-Za-z_]\w*)[ \t]*\(").ok();
    let re_asg = Regex::new(r"^([A-Za-z_]\w*)[ \t]*=([^=]|$)").ok();
    for line in src.lines() {
        if line.starts_with("local ") || line.starts_with("local\t") {
            continue;
        }
        let name = re_fn
            .as_ref()
            .and_then(|r| r.captures(line))
            .and_then(|c| c.get(1))
            .or_else(|| {
                re_asg
                    .as_ref()
                    .and_then(|r| r.captures(line))
                    .and_then(|c| c.get(1))
            })
            .map(|m| m.as_str());
        if let Some(n) = name
            && !ENTRY_POINTS.contains(&n)
            && n != "M"
            && n != "self"
        {
            warns.push(format!(
                "global '{n}': make it local (or a field of the module table) so scripts do not leak into each other"
            ));
            if warns.len() > 3 {
                break;
            }
        }
    }
    let body = function_body(&src, "on_update");
    if !body.is_empty() {
        let dt = Regex::new(r"function\s+on_update\s*\(([^)]*)\)")
            .ok()
            .and_then(|r| r.captures(&src))
            .and_then(|c| c.get(1))
            .map(|m| m.as_str().trim().split(',').next().unwrap_or("").trim())
            .filter(|s| !s.is_empty())
            .unwrap_or("dt");
        let moves = Regex::new(
            r"cf\.(set_position|set_velocity|set_rotation|set_rotation_y|set_transform)\b",
        )
        .ok()
        .is_some_and(|r| r.is_match(&body));
        let uses_dt = Regex::new(&format!(r"\b{}\b", regex::escape(dt)))
            .ok()
            .is_some_and(|r| r.is_match(&body));
        if moves && !uses_dt {
            warns.push(
                "on_update moves things but never uses dt: multiply per-frame changes by dt"
                    .to_string(),
            );
        }
        let spawns = Regex::new(r"cf\.(spawn|spawn_glb|spawn_controller)\s*\(")
            .ok()
            .is_some_and(|r| r.is_match(&body));
        let has_if = Regex::new(r"\bif\b")
            .ok()
            .is_some_and(|r| r.is_match(&body));
        if spawns && !has_if {
            warns.push(
                "on_update spawns without a condition: that spawns every frame (spawn in on_start or on an event)"
                    .to_string(),
            );
        }
        let mut nums = 0usize;
        let bytes = body.as_bytes();
        let mut i = 0;
        while i < bytes.len() {
            if bytes[i].is_ascii_digit() {
                let prev_ok = i == 0
                    || !(bytes[i - 1].is_ascii_alphanumeric()
                        || bytes[i - 1] == b'_'
                        || bytes[i - 1] == b'.');
                let mut j = i + 1;
                while j < bytes.len() && bytes[j].is_ascii_digit() {
                    j += 1;
                }
                if j < bytes.len() && bytes[j] == b'.' {
                    j += 1;
                    while j < bytes.len() && bytes[j].is_ascii_digit() {
                        j += 1;
                    }
                }
                let next_ok = j >= bytes.len()
                    || !(bytes[j].is_ascii_alphanumeric() || bytes[j] == b'_' || bytes[j] == b'.');
                if prev_ok && next_ok {
                    let tok = &body[i..j];
                    if !matches!(tok, "0" | "1" | "2" | "0.5" | "1.0" | "0.0") {
                        nums += 1;
                    }
                }
                i = j;
            } else {
                i += 1;
            }
        }
        if nums >= 6 {
            warns.push(format!(
                "{nums} bare numbers inside on_update: move tuning values into a CONFIG table at the top"
            ));
        }
    }
    Ok(warns)
}

/// Port of `load_provenance` (`generators/studio_kit.py:464`).
pub fn load_provenance() -> Result<Value, String> {
    let p = design_dir()?.join("provenance.json");
    if let Ok(raw) = fs::read_to_string(&p)
        && let Ok(v) = serde_json::from_str::<Value>(&raw)
    {
        return Ok(v);
    }
    Ok(json!({"version": 1, "assets": {}}))
}

fn sha256_file(p: &Path) -> Result<String, String> {
    let mut f = File::open(p).map_err(|e| format!("OSError: {e}"))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        let n = f.read(&mut buf).map_err(|e| format!("OSError: {e}"))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect())
}

/// Port of `record_provenance` (`generators/studio_kit.py:482`).
#[allow(clippy::too_many_arguments)]
pub fn record_provenance(
    key: String,
    source: String,
    license: String,
    author: String,
    origin: String,
    prompt: String,
    model: String,
    files: Option<Vec<String>>,
    notes: String,
) -> Result<Value, String> {
    if key.is_empty() {
        return Err("ValueError: A provenance key (asset id or file name) is required".to_string());
    }
    let mut data = load_provenance()?;
    let mut file_hashes = Map::new();
    for f in files.unwrap_or_default() {
        let p = PathBuf::from(&f);
        if p.is_file()
            && let Some(fname) = p.file_name().and_then(|s| s.to_str())
        {
            file_hashes.insert(fname.to_string(), Value::from(sha256_file(&p)?));
        }
    }
    let prompt_cut: String = prompt.chars().take(500).collect();
    let entry = json!({
        "source": source,
        "license": license,
        "author": author,
        "origin": origin,
        "prompt": prompt_cut,
        "model": model,
        "recorded_at": Local::now().format("%Y-%m-%d %H:%M:%S").to_string(),
        "notes": notes,
        "files": Value::Object(file_hashes),
    });
    if let Some(assets) = data.get_mut("assets").and_then(|v| v.as_object_mut()) {
        assets.insert(key, entry.clone());
    }
    let dd = design_dir()?;
    let text = serde_json::to_string_pretty(&data).unwrap_or_else(|_| "{}".to_string());
    write_text_crlf(&dd.join("provenance.json"), &text)?;
    Ok(entry)
}

fn png_size(p: &Path) -> Option<(u32, u32)> {
    let mut f = File::open(p).ok()?;
    let mut head = [0u8; 24];
    f.read_exact(&mut head).ok()?;
    if &head[0..8] != b"\x89PNG\r\n\x1a\n" {
        return None;
    }
    let w = u32::from_be_bytes([head[16], head[17], head[18], head[19]]);
    let h = u32::from_be_bytes([head[20], head[21], head[22], head[23]]);
    Some((w, h))
}

/// Port of `glb_stats` (`generators/studio_kit.py:507`).
pub fn glb_stats(path: PathBuf) -> Result<Value, String> {
    let mut f = File::open(&path).map_err(|e| format!("FileNotFoundError: {e}"))?;
    let mut header = [0u8; 12];
    if f.read_exact(&mut header).is_err() || &header[0..4] != b"glTF" {
        return Ok(json!({"error": "not a GLB file"}));
    }
    let mut chunk_hdr = [0u8; 8];
    if f.read_exact(&mut chunk_hdr).is_err() {
        return Ok(json!({"error": "GLB has no JSON chunk first"}));
    }
    let length =
        u32::from_le_bytes([chunk_hdr[0], chunk_hdr[1], chunk_hdr[2], chunk_hdr[3]]) as usize;
    let ctype = u32::from_le_bytes([chunk_hdr[4], chunk_hdr[5], chunk_hdr[6], chunk_hdr[7]]);
    if ctype != 0x4E4F_534A {
        return Ok(json!({"error": "GLB has no JSON chunk first"}));
    }
    let mut buf = vec![0u8; length];
    f.read_exact(&mut buf)
        .map_err(|e| format!("OSError: {e}"))?;
    let doc: Value = serde_json::from_str(&String::from_utf8_lossy(&buf))
        .map_err(|e| format!("JSONDecodeError: {e}"))?;
    let acc = doc.get("accessors").and_then(|v| v.as_array());
    let mut tris = 0u64;
    if let Some(meshes) = doc.get("meshes").and_then(|v| v.as_array()) {
        for mesh in meshes {
            if let Some(prims) = mesh.get("primitives").and_then(|v| v.as_array()) {
                for prim in prims {
                    let mode = prim.get("mode").and_then(|v| v.as_i64()).unwrap_or(4);
                    if mode != 4 {
                        continue;
                    }
                    if let Some(idx) = prim.get("indices").and_then(|v| v.as_u64())
                        && let Some(a) = acc.and_then(|v| v.get(idx as usize))
                    {
                        tris += a.get("count").and_then(|v| v.as_u64()).unwrap_or(0) / 3;
                    } else if let Some(pos_idx) = prim
                        .get("attributes")
                        .and_then(|at| at.get("POSITION"))
                        .and_then(|v| v.as_u64())
                        && let Some(a) = acc.and_then(|v| v.get(pos_idx as usize))
                    {
                        tris += a.get("count").and_then(|v| v.as_u64()).unwrap_or(0) / 3;
                    }
                }
            }
        }
    }
    Ok(json!({
        "triangles": tris,
        "meshes": doc.get("meshes").and_then(|v| v.as_array()).map_or(0, |a| a.len()),
        "materials": doc.get("materials").and_then(|v| v.as_array()).map_or(0, |a| a.len()),
        "skins": doc.get("skins").and_then(|v| v.as_array()).map_or(0, |a| a.len()),
        "animations": doc.get("animations").and_then(|v| v.as_array()).map_or(0, |a| a.len()),
        "images": doc.get("images").and_then(|v| v.as_array()).map_or(0, |a| a.len()),
    }))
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

/// Port of `validate_assets` (`generators/studio_kit.py:537`).
pub fn validate_assets(limits: Option<Value>) -> Result<Value, String> {
    let mut max_file_mb = 60.0f64;
    let mut max_texture = 4096u32;
    let mut max_triangles = 200_000u64;
    if let Some(m) = limits.as_ref().and_then(|v| v.as_object()) {
        if let Some(v) = m.get("max_file_mb").and_then(|x| x.as_f64()) {
            max_file_mb = v;
        }
        if let Some(v) = m.get("max_texture").and_then(|x| x.as_u64()) {
            max_texture = v as u32;
        }
        if let Some(v) = m.get("max_triangles").and_then(|x| x.as_u64()) {
            max_triangles = v;
        }
    }
    let prov = load_provenance()?;
    let empty_m = Map::new();
    let prov_assets = prov
        .get("assets")
        .and_then(|v| v.as_object())
        .unwrap_or(&empty_m);
    let mut issues = Vec::new();
    let mut checked = 0usize;
    let ws_root = workspace_root();
    let mut roots = vec![workspace_assets_dir()];
    if ws_root != base_dir() {
        roots.push(ws_root.join("models"));
    }
    let mut seen: HashSet<PathBuf> = HashSet::new();
    for root in roots {
        if !root.exists() {
            continue;
        }
        let parent = root.parent().unwrap_or(&root);
        for f in walk_files(&root) {
            let ext = f
                .extension()
                .and_then(|s| s.to_str())
                .map(|s| format!(".{}", s.to_ascii_lowercase()))
                .unwrap_or_default();
            if !ASSET_EXTS.contains(&ext.as_str()) || !seen.insert(f.clone()) {
                continue;
            }
            checked += 1;
            let rel = f
                .strip_prefix(parent)
                .map(strip_unc)
                .unwrap_or_else(|_| strip_unc(&f));
            let size_bytes = f.metadata().map_or(0, |m| m.len());
            let mb = (size_bytes as f64) / 1e6;
            if size_bytes == 0 {
                issues.push(json!({"file": rel, "level": "error", "issue": "empty file"}));
                continue;
            }
            if mb > max_file_mb {
                issues.push(json!({"file": rel, "level": "warning", "issue": format!("{mb:.1} MB (limit {max_file_mb} MB)")}));
            }
            let fname = f.file_name().and_then(|s| s.to_str()).unwrap_or("");
            if !fname
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.'))
            {
                issues.push(json!({"file": rel, "level": "warning", "issue": "file name has spaces or special characters (breaks web builds on case-sensitive hosts)"}));
            }
            if ext == ".png" {
                match png_size(&f) {
                    None => issues
                        .push(json!({"file": rel, "level": "error", "issue": "not a valid PNG"})),
                    Some((w, h)) => {
                        if w.max(h) > max_texture {
                            issues.push(json!({"file": rel, "level": "warning", "issue": format!("texture {w}x{h} larger than {max_texture}")}));
                        }
                        let parent_name = f
                            .parent()
                            .and_then(|p| p.file_name())
                            .and_then(|s| s.to_str())
                            .unwrap_or("");
                        if parent_name != "screenshots"
                            && (!w.is_power_of_two() || !h.is_power_of_two())
                            && !fname.contains("preview")
                            && !fname.contains("waveform")
                        {
                            issues.push(json!({"file": rel, "level": "info", "issue": format!("texture {w}x{h} is not a power of two (mipmaps and some GPUs prefer 2^n)")}));
                        }
                    }
                }
            } else if ext == ".glb" {
                match glb_stats(f.clone()) {
                    Ok(st) => {
                        if let Some(err) = st.get("error").and_then(|v| v.as_str()) {
                            issues.push(json!({"file": rel, "level": "error", "issue": err}));
                        } else {
                            let tris = st.get("triangles").and_then(|v| v.as_u64()).unwrap_or(0);
                            if tris > max_triangles {
                                issues.push(json!({"file": rel, "level": "warning", "issue": format!("{tris} triangles (limit {max_triangles}): generate LODs")}));
                            } else if tris == 0 {
                                issues.push(
                                    json!({"file": rel, "level": "error", "issue": "no triangles"}),
                                );
                            }
                        }
                    }
                    Err(e) => issues.push(
                        json!({"file": rel, "level": "error", "issue": format!("unreadable: {e}")}),
                    ),
                }
            } else if ext == ".wav" {
                let ok = File::open(&f)
                    .and_then(|mut fh| {
                        let mut h = [0u8; 4];
                        fh.read_exact(&mut h)?;
                        Ok(&h == b"RIFF")
                    })
                    .unwrap_or(false);
                if !ok {
                    issues.push(json!({"file": rel, "level": "error", "issue": "not a valid WAV"}));
                }
            }
            let adir = f.parent().unwrap_or(&root);
            let adir_name = adir.file_name().and_then(|s| s.to_str()).unwrap_or("");
            let known = adir.join("recipe.json").exists()
                || prov_assets.contains_key(adir_name)
                || prov_assets.contains_key(fname)
                || prov_assets.values().any(|e| {
                    e.get("files")
                        .and_then(|fm| fm.as_object())
                        .is_some_and(|fm| fm.contains_key(fname))
                });
            if !known {
                issues.push(json!({"file": rel, "level": "warning", "issue": "unknown source: no recipe.json and no provenance entry (record where it came from and its licence)"}));
            }
        }
    }
    let errors = issues
        .iter()
        .filter(|i| i.get("level").and_then(|v| v.as_str()) == Some("error"))
        .count();
    let warnings = issues
        .iter()
        .filter(|i| i.get("level").and_then(|v| v.as_str()) == Some("warning"))
        .count();
    let capped: Vec<Value> = issues.into_iter().take(300).collect();
    Ok(json!({
        "ok": errors == 0,
        "checked": checked,
        "errors": errors,
        "warnings": warnings,
        "issues": capped,
        "limits": {"max_file_mb": max_file_mb as i64, "max_texture": max_texture, "max_triangles": max_triangles},
    }))
}

/// Port of `release_checklist` (`generators/studio_kit.py:614`).
pub fn release_checklist(target: String) -> Result<Value, String> {
    let t = safe_doc_name(&target)?;
    let mut parts = Vec::new();
    for name in [
        format!("certification-{t}"),
        "release-checklist-template".to_string(),
    ] {
        let p = templates_dir().join(format!("{name}.md"));
        if p.exists() {
            parts.push(read_text_lossy(&p));
        }
    }
    if parts.is_empty() {
        return Err(format!("FileNotFoundError: No checklist for {target}"));
    }
    Ok(json!({"target": t, "content": parts.join("\n\n")}))
}

/// Port of `make_itch_zip` (`generators/studio_kit.py:626`).
pub fn make_itch_zip(export_dir: String) -> Result<Value, String> {
    let mut src = PathBuf::from(&export_dir);
    if !src.is_dir() {
        let cand = base_dir().join("exports").join(&export_dir);
        if cand.is_dir() {
            src = cand;
        } else {
            return Err(format!(
                "FileNotFoundError: Export folder not found: {export_dir}"
            ));
        }
    }
    if let Ok(c) = fs::canonicalize(&src) {
        src = PathBuf::from(strip_unc(&c));
    }
    if !src.join("index.html").exists() {
        return Err(format!(
            "ValueError: {} has no index.html at its top level: export the web build first",
            strip_unc(&src)
        ));
    }
    let files: Vec<PathBuf> = walk_files(&src)
        .into_iter()
        .filter(|p| {
            let ext = p
                .extension()
                .and_then(|s| s.to_str())
                .map(|s| s.to_ascii_lowercase())
                .unwrap_or_default();
            ext != "bat" && ext != "zip"
        })
        .collect();
    let mut problems = Vec::new();
    let total_bytes: u64 = files
        .iter()
        .map(|p| p.metadata().map_or(0, |m| m.len()))
        .sum();
    let total_mb = (total_bytes as f64) / 1e6;
    if files.len() > 1000 {
        problems.push(format!("{} files (itch.io allows 1000)", files.len()));
    }
    if total_mb > 500.0 {
        problems.push(format!("{total_mb:.0} MB in total (itch.io allows 500 MB)"));
    }
    let re_abs = Regex::new(r#"(?:src|href)\s*=\s*["']/([^/]|$)"#).ok();
    for p in &files {
        let rel = p
            .strip_prefix(&src)
            .map(|r| r.to_string_lossy().replace('\\', "/"))
            .unwrap_or_default();
        let fmb = (p.metadata().map_or(0, |m| m.len()) as f64) / 1e6;
        if fmb > 200.0 {
            problems.push(format!("{rel} is over 200 MB"));
        }
        if rel.len() > 240 {
            let head: String = rel.chars().take(60).collect();
            problems.push(format!("{head}... path longer than 240 characters"));
        }
        let ext = p
            .extension()
            .and_then(|s| s.to_str())
            .map(|s| s.to_ascii_lowercase())
            .unwrap_or_default();
        if matches!(ext.as_str(), "html" | "js" | "css")
            && let Some(re) = &re_abs
            && re.is_match(&read_text_lossy(p))
        {
            problems.push(format!(
                "{rel} uses an absolute path (starting with /): itch.io serves from a subfolder"
            ));
        }
    }
    let src_name = src.file_name().and_then(|s| s.to_str()).unwrap_or("game");
    let out = src
        .parent()
        .unwrap_or(&src)
        .join(format!("{src_name}_itch.zip"));
    let out_file = File::create(&out).map_err(|e| format!("OSError: {e}"))?;
    let mut zip_w = zip::ZipWriter::new(out_file);
    let opts = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    for p in &files {
        let rel = p
            .strip_prefix(&src)
            .map(|r| r.to_string_lossy().replace('\\', "/"))
            .unwrap_or_default();
        zip_w
            .start_file(&rel, opts)
            .map_err(|e| format!("OSError: {e}"))?;
        let data = fs::read(p).map_err(|e| format!("OSError: {e}"))?;
        zip_w
            .write_all(&data)
            .map_err(|e| format!("OSError: {e}"))?;
    }
    zip_w.finish().map_err(|e| format!("OSError: {e}"))?;
    let capped: Vec<String> = problems.into_iter().take(50).collect();
    Ok(json!({
        "ok": capped.is_empty(),
        "zip": strip_unc(&out),
        "files": files.len(),
        "total_mb": (total_mb * 100.0).round() / 100.0,
        "problems": capped,
        "limits": {"max_files": 1000, "max_total_mb": 500, "max_file_mb": 200, "max_path_chars": 240},
    }))
}

/// Port of `playtest_check` (`generators/studio_kit.py:687`).
pub fn playtest_check(
    _scene_name: String,
    _presses: Option<Vec<String>>,
    _frames: i64,
) -> Result<Value, String> {
    Err("RuntimeError: playtest_check uses engine_bridge + Pillow".to_string())
}

/// Port of `playtest_web` (`generators/studio_kit.py:729`).
pub fn playtest_web(_export_dir: String, _wait_ms: i64) -> Result<Value, String> {
    Err("RuntimeError: playtest_web uses headless browser".to_string())
}
