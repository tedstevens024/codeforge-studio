//! The Rust port of `generators/ai_memory.py`.

#![forbid(unsafe_code)]

mod pinned;

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;

use chrono::{Local, TimeZone, Utc};
use regex::Regex;
use serde_json::{Value, json};

static QUEUE_META: Mutex<(i64, String, i64)> = Mutex::new((0, String::new(), 0));
static MEM_LOCK: Mutex<()> = Mutex::new(());

const STYLE_WORDS: &[&str] = &[
    "with",
    "and",
    "the",
    "for",
    "from",
    "into",
    "onto",
    "that",
    "this",
    "old",
    "new",
    "big",
    "small",
    "large",
    "tiny",
    "huge",
    "heavy",
    "light",
    "dark",
    "bright",
    "red",
    "green",
    "blue",
    "yellow",
    "orange",
    "purple",
    "pink",
    "black",
    "white",
    "grey",
    "gray",
    "brown",
    "olive",
    "tan",
    "gold",
    "golden",
    "silver",
    "rusty",
    "rusted",
    "worn",
    "weathered",
    "broken",
    "damaged",
    "wrecked",
    "abandoned",
    "dirty",
    "clean",
    "shiny",
    "glowing",
    "burning",
    "wet",
    "dry",
    "wooden",
    "wood",
    "metal",
    "metallic",
    "iron",
    "steel",
    "stone",
    "concrete",
    "plastic",
    "glass",
    "rubber",
    "leather",
    "cloth",
    "brick",
    "ps2",
    "ps3",
    "low",
    "poly",
    "lowpoly",
    "game",
    "ready",
    "gameready",
    "realistic",
    "stylized",
    "style",
    "military",
    "army",
    "ww2",
    "wwii",
];

fn state_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_AI_STATE_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    let base = std::env::var("CODEFORGE_BASE_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
    base.join("skills")
}

fn memory_file() -> PathBuf {
    state_dir().join("learned_wins.json")
}

fn failure_file() -> PathBuf {
    state_dir().join("ai_failures.jsonl")
}

fn load_wins() -> Vec<Value> {
    let p = memory_file();
    let Ok(raw) = fs::read_to_string(&p) else {
        return Vec::new();
    };
    match serde_json::from_str::<Value>(&raw) {
        Ok(Value::Array(a)) => a,
        _ => Vec::new(),
    }
}

/// Port of `get_slot_queue_stats` (`generators/ai_memory.py:47`).
pub fn get_slot_queue_stats() -> Result<Value, String> {
    let g = QUEUE_META
        .lock()
        .map_err(|_| "RuntimeError: lock poisoned".to_string())?;
    Ok(json!({
        "queue_depth": g.0,
        "active_task": g.1,
        "total_served": g.2,
    }))
}

/// Port of `record_ai_win` (`generators/ai_memory.py:89`).
pub fn record_ai_win(
    category: String,
    prompt: String,
    code: String,
    engine: String,
    score: f64,
) -> Result<Value, String> {
    let code_clean = code.trim();
    if prompt.is_empty() || code_clean.len() < 40 {
        return Ok(json!({"saved": false}));
    }
    let prompt_cut: String = prompt.chars().take(240).collect();
    let code_cut: String = code_clean.chars().take(1800).collect();
    let rounded_score = (score * 100.0).round() / 100.0;
    let saved_at = if std::env::var("RUST_ANYTHING_NOW_MS").is_ok() {
        let whole = pinned::now_secs().floor() as i64;
        Utc.timestamp_opt(whole, 0)
            .single()
            .unwrap_or_else(Utc::now)
            .format("%Y-%m-%d %H:%M:%S")
            .to_string()
    } else {
        Local::now().format("%Y-%m-%d %H:%M:%S").to_string()
    };
    let entry = json!({
        "category": category,
        "prompt": prompt_cut,
        "code": code_cut,
        "engine": engine,
        "score": rounded_score,
        "saved_at": saved_at,
    });
    let _g = MEM_LOCK
        .lock()
        .map_err(|_| "RuntimeError: lock poisoned".to_string())?;
    let mut wins = load_wins();
    let p_low = prompt_cut.to_ascii_lowercase();
    wins.retain(|w| {
        !(w.get("category").and_then(|v| v.as_str()) == Some(category.as_str())
            && w.get("prompt")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_ascii_lowercase()
                == p_low)
    });
    wins.insert(0, entry);
    let mut seen: HashMap<String, usize> = HashMap::new();
    let mut kept = Vec::new();
    for w in wins {
        let c = w
            .get("category")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let cnt = seen.entry(c).or_insert(0);
        *cnt += 1;
        if *cnt <= 60 {
            kept.push(w);
        }
    }
    let total = kept.len();
    let mf = memory_file();
    if let Some(par) = mf.parent() {
        let _ = fs::create_dir_all(par);
    }
    let text = serde_json::to_string_pretty(&kept).unwrap_or_else(|_| "[]".to_string());
    fs::write(&mf, text.as_bytes()).map_err(|e| format!("OSError: {e}"))?;
    Ok(json!({"saved": true, "total_wins": total}))
}

fn content_words(text: &str) -> HashSet<String> {
    let mut out = HashSet::new();
    let mut cur = String::new();
    for ch in text.to_ascii_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            cur.push(ch);
        } else {
            if cur.len() >= 3 && !STYLE_WORDS.contains(&cur.as_str()) {
                out.insert(cur.clone());
            }
            cur.clear();
        }
    }
    if cur.len() >= 3 && !STYLE_WORDS.contains(&cur.as_str()) {
        out.insert(cur);
    }
    out
}

/// Port of `retrieve_few_shot` (`generators/ai_memory.py:137`).
pub fn retrieve_few_shot(
    category: String,
    prompt: String,
    limit: i64,
    max_chars: i64,
) -> Result<String, String> {
    let wins: Vec<Value> = load_wins()
        .into_iter()
        .filter(|w| w.get("category").and_then(|v| v.as_str()) == Some(category.as_str()))
        .collect();
    if wins.is_empty() {
        return Ok(String::new());
    }
    let q_words = content_words(&prompt);
    let overlap = |w: &Value| -> f64 {
        let wp = w.get("prompt").and_then(|v| v.as_str()).unwrap_or("");
        let w_words = content_words(wp);
        if q_words.is_empty() || w_words.is_empty() {
            return 0.0;
        }
        let inter = q_words.intersection(&w_words).count() as f64;
        let uni = q_words.union(&w_words).count() as f64;
        inter / uni
    };
    let mut filtered: Vec<(f64, Value)> = wins
        .into_iter()
        .filter_map(|w| {
            let ov = overlap(&w);
            if ov >= 0.2 {
                let sc = w.get("score").and_then(|v| v.as_f64()).unwrap_or(1.0);
                Some((ov + sc * 0.05, w))
            } else {
                None
            }
        })
        .collect();
    if filtered.is_empty() {
        return Ok(String::new());
    }
    filtered.sort_by(|a, b| b.0.total_cmp(&a.0));
    let lim = limit.max(0) as usize;
    let max_c = max_chars.max(0) as usize;
    let mut chunks = Vec::new();
    let mut used = 0usize;
    for (_, r) in filtered.into_iter().take(lim) {
        let p_head: String = r
            .get("prompt")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .chars()
            .take(80)
            .collect();
        let c_head: String = r
            .get("code")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .chars()
            .take(max_c)
            .collect();
        let block = format!("# Verified Win ({p_head}):\n{c_head}\n");
        if used + block.len() > max_c + 160 {
            break;
        }
        used += block.len();
        chunks.push(block);
    }
    Ok(chunks.join("\n"))
}

/// Port of `list_ai_wins` (`generators/ai_memory.py:169`).
pub fn list_ai_wins(limit: i64) -> Result<Vec<Value>, String> {
    let lim = limit.max(0) as usize;
    Ok(load_wins().into_iter().take(lim).collect())
}

/// Port of `repair_2d_ai_code` (`generators/ai_memory.py:174`).
pub fn repair_2d_ai_code(code: String) -> Result<String, String> {
    if code.is_empty() {
        return Ok(code);
    }
    let mut s = code.trim().to_string();
    if let Ok(re_fence) = Regex::new(r"(?im)^```(?:python)?\s*|\s*```$") {
        s = re_fence.replace_all(&s, "").trim().to_string();
    }
    if let Ok(re_rank) = Regex::new(
        r"ImageFilter\.(MinFilter|MaxFilter|MedianFilter|ModeFilter)\(\s*(?:size\s*=\s*)?([0-9.]+)\s*(?:,\s*[^()]*)?\)",
    ) {
        s = re_rank
            .replace_all(&s, |caps: &regex::Captures<'_>| {
                let fname = &caps[1];
                let raw_n = &caps[2];
                if let Ok(f) = raw_n.parse::<f64>() {
                    let mut n = f as i64;
                    if n % 2 == 0 {
                        n += 1;
                    }
                    n = n.max(3);
                    format!("ImageFilter.{fname}({n})")
                } else {
                    format!("ImageFilter.{fname}({raw_n})")
                }
            })
            .into_owned();
    }
    if !s.contains("out_image") {
        for alt in ["img", "image", "canvas", "sprite"] {
            if let Ok(re_alt) = Regex::new(&format!(r"\b{alt}\s*=\s*Image\.new\("))
                && re_alt.is_match(&s)
            {
                s.push_str(&format!("\nout_image = {alt}\n"));
                break;
            }
        }
    }
    Ok(s)
}

/// Port of `list_ai_failures` (`generators/ai_memory.py:218`).
pub fn list_ai_failures(limit: i64) -> Result<Vec<Value>, String> {
    let p = failure_file();
    let Ok(raw) = fs::read_to_string(&p) else {
        return Ok(Vec::new());
    };
    let lines: Vec<&str> = raw.lines().collect();
    let lim = limit.max(0) as usize;
    let start = lines.len().saturating_sub(lim);
    Ok(lines[start..]
        .iter()
        .filter_map(|ln| serde_json::from_str::<Value>(ln).ok())
        .collect())
}
