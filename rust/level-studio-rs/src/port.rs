//! The Rust port of `generators/level_studio.py`.

#![forbid(unsafe_code)]

mod pinned;

use std::collections::{BTreeSet, HashMap, HashSet};
use std::f64::consts::{FRAC_PI_2, FRAC_PI_4, PI, TAU};
use std::fs;
use std::path::{Path, PathBuf};

use chrono::{DateTime, Local, TimeZone, Utc};
use codeforge_web::level_audit as audit;
use codeforge_web::mt19937::PyRandom;
use serde_json::{Map, Value, json};

const LEVEL_FORMAT: &str = "codeforge-level";
const LEVEL_VERSION: i64 = 1;
pub const MAX_LEVEL_BYTES: usize = 8 * 1024 * 1024;
const MAX_OBJECTS: usize = 5000;

fn base_dir() -> PathBuf {
    if let Ok(v) = std::env::var("CODEFORGE_BASE_DIR")
        && !v.trim().is_empty()
    {
        return PathBuf::from(v);
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn web_dir() -> PathBuf {
    base_dir().join("web")
}

pub fn levels_dir_path() -> PathBuf {
    let d = match std::env::var("CODEFORGE_LEVELS_DIR") {
        Ok(v) if !v.trim().is_empty() => PathBuf::from(v),
        _ => base_dir().join("levels"),
    };
    let _ = fs::create_dir_all(&d);
    d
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
    use std::path::Component;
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

fn canonical_path(p: &Path) -> PathBuf {
    let expanded = if let Some(s) = p.to_str()
        && let Some(rest) = s.strip_prefix('~')
        && (rest.is_empty() || rest.starts_with('/') || rest.starts_with('\\'))
    {
        if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
            let trimmed = rest.trim_start_matches(['/', '\\']);
            if trimmed.is_empty() {
                PathBuf::from(home)
            } else {
                PathBuf::from(home).join(trimmed)
            }
        } else {
            p.to_path_buf()
        }
    } else {
        p.to_path_buf()
    };
    if let Ok(c) = fs::canonicalize(&expanded) {
        return PathBuf::from(strip_unc(&c));
    }
    let abs = if expanded.is_absolute() {
        expanded
    } else {
        std::env::current_dir()
            .unwrap_or_else(|_| PathBuf::from("."))
            .join(expanded)
    };
    PathBuf::from(strip_unc(&normalize_lexical(&abs)))
}

fn json_pretty_1(v: &Value) -> String {
    serde_json::to_string_pretty(v).unwrap_or_else(|_| "{}".to_string())
}

fn write_text_crlf(path: &Path, text: &str) -> Result<(), String> {
    let content = if cfg!(windows) {
        text.replace("\r\n", "\n").replace('\n', "\r\n")
    } else {
        text.to_string()
    };
    fs::write(path, content.as_bytes()).map_err(|e| format!("OSError: {e}"))
}

fn format_local_time(secs: f64, fmt: &str) -> String {
    let whole = secs.floor() as i64;
    let nanos = ((secs - (whole as f64)).clamp(0.0, 0.999_999) * 1e9) as u32;
    if std::env::var("RUST_ANYTHING_NOW_MS").is_ok() {
        let dt = Utc
            .timestamp_opt(whole, nanos)
            .single()
            .unwrap_or_else(Utc::now);
        dt.format(fmt).to_string()
    } else {
        let dt: DateTime<Local> = Local
            .timestamp_opt(whole, nanos)
            .single()
            .unwrap_or_else(Local::now);
        dt.format(fmt).to_string()
    }
}

fn uid(prefix: &str) -> String {
    let ms = (pinned::now_secs() * 1000.0) as i64;
    let part = ms.rem_euclid(1_000_000_000);
    let r = pinned::randbelow(0x1_0000);
    format!("{prefix}{part:x}{r:04x}")
}

fn round_n(v: f64, decimals: i32) -> f64 {
    let f = 10f64.powi(decimals);
    let r = (v * f).round() / f;
    if r == 0.0 { 0.0 } else { r }
}

pub fn entity_types_json() -> Value {
    json!({
        "player_spawn": {"label": "Player Spawn", "color": "#38bdf8", "fields": {"player": 1}},
        "zombie_spawner": {"label": "Zombie Window (spawner)", "color": "#ef4444", "fields": {"zone": "start", "boards": 5, "outside": 3.0}},
        "door": {"label": "Buyable Door / Debris", "color": "#f59e0b", "fields": {"cost": 750, "opens_zone": "", "label": "Door", "width": 2.4, "height": 2.8, "depth": 0.3, "asset_glb": ""}},
        "wall_buy": {"label": "Wall Weapon", "color": "#a3e635", "fields": {"weapon": "smg", "cost": 1000}},
        "perk": {"label": "Perk Machine", "color": "#e879f9", "fields": {"perk": "iron_hide", "cost": 2500, "requires_power": true, "asset_glb": ""}},
        "mystery_box": {"label": "Mystery Crate", "color": "#60a5fa", "fields": {"cost": 950, "asset_glb": ""}},
        "power_switch": {"label": "Power Switch", "color": "#facc15", "fields": {"asset_glb": ""}},
        "upgrade_machine": {"label": "Overcharger (weapon upgrade)", "color": "#c084fc", "fields": {"cost": 5000, "requires_power": true, "asset_glb": ""}},
        "trap": {"label": "Shock Trap", "color": "#22d3ee", "fields": {"cost": 1000, "requires_power": true, "width": 3.0, "depth": 3.0, "duration": 20.0, "cooldown": 40.0}},
        "light": {"label": "Light", "color": "#fde68a", "fields": {"color": "#ffd9a0", "intensity": 6.0, "range": 14.0, "flicker": false}},
        "ammo_crate": {"label": "Ammo Crate", "color": "#fb923c", "fields": {"cost": 400}},
        "exit": {"label": "Escape / Objective", "color": "#4ade80", "fields": {"cost": 10000, "requires_power": true, "label": "Call the extraction"}},
        "sound": {"label": "Ambient Sound", "color": "#94a3b8", "fields": {"audio": "", "volume": 0.6, "range": 18.0}},
    })
}

pub fn brush_shapes_json() -> Value {
    json!([
        "box", "wall", "floor", "ramp", "stairs", "cylinder", "pillar"
    ])
}

pub fn perks_json() -> Value {
    json!({
        "iron_hide": {"label": "Iron Hide", "desc": "Max health 100 -> 250", "color": "#ef4444"},
        "quick_hands": {"label": "Quick Hands", "desc": "Reload 50% faster", "color": "#22c55e"},
        "fleet_foot": {"label": "Fleet Foot", "desc": "Move and sprint 20% faster", "color": "#38bdf8"},
        "rapid_fire": {"label": "Rapid Fire", "desc": "Fire rate +33%", "color": "#f59e0b"},
        "second_wind": {"label": "Second Wind", "desc": "Get back up once when downed", "color": "#a78bfa"},
    })
}

pub fn default_weapons_json() -> Value {
    json!([
        {"id": "pistol", "name": "M9 Sidearm", "damage": 40, "rate": 4.0, "mag": 8, "reserve": 80, "reload": 1.4, "spread": 0.010, "pellets": 1, "auto": false, "cost": 500, "in_box": false, "model_glb": ""},
        {"id": "smg", "name": "Vandal SMG", "damage": 34, "rate": 11.0, "mag": 32, "reserve": 192, "reload": 2.0, "spread": 0.030, "pellets": 1, "auto": true, "cost": 1000, "in_box": true, "model_glb": ""},
        {"id": "rifle", "name": "Ranger AR", "damage": 58, "rate": 8.5, "mag": 30, "reserve": 180, "reload": 2.3, "spread": 0.018, "pellets": 1, "auto": true, "cost": 1400, "in_box": true, "model_glb": ""},
        {"id": "shotgun", "name": "Breacher 12", "damage": 30, "rate": 1.3, "mag": 6, "reserve": 48, "reload": 2.8, "spread": 0.090, "pellets": 8, "auto": false, "cost": 1500, "in_box": true, "model_glb": ""},
        {"id": "sniper", "name": "Longshot", "damage": 260, "rate": 1.0, "mag": 5, "reserve": 40, "reload": 3.0, "spread": 0.002, "pellets": 1, "auto": false, "cost": 0, "in_box": true, "model_glb": ""},
        {"id": "lmg", "name": "Hammer LMG", "damage": 64, "rate": 9.0, "mag": 100, "reserve": 300, "reload": 4.5, "spread": 0.035, "pellets": 1, "auto": true, "cost": 0, "in_box": true, "model_glb": ""},
    ])
}

pub fn default_enemies_json() -> Value {
    json!([
        {"id": "walker", "name": "Walker", "model_glb": "", "health_mult": 1.0, "speed_mult": 1.0, "damage": 30, "from_round": 1, "weight": 10, "scale": 1.0, "color": "#6b7f5a"},
        {"id": "brute", "name": "Brute", "model_glb": "", "health_mult": 3.0, "speed_mult": 0.8, "damage": 55, "from_round": 6, "weight": 2, "scale": 1.3, "color": "#7f5a5a"},
    ])
}

pub fn default_settings_json() -> Value {
    json!({
        "sky_top": "#0b1020", "sky_bottom": "#2a2f3a", "fog_color": "#1a1f2a", "fog_density": 0.025,
        "ambient": 0.35, "sun_color": "#9fb4ff", "sun_intensity": 0.6, "sun_elevation": 35.0, "sun_azimuth": 140.0,
        "ground_size": 90.0, "ground_color": "#3a3d36", "ground_texture": "", "ground_tiling": 18.0,
        "music": "", "player_height": 1.7,
        "rules": {
            "start_points": 500, "kill_points": 60, "headshot_points": 100, "hit_points": 10, "board_points": 10,
            "zombies_base": 6, "zombies_per_round": 3, "max_alive": 24,
            "zombie_health_base": 150, "zombie_health_per_round": 100,
            "zombie_speed": 1.6, "run_speed": 3.6, "run_from_round": 4,
            "player_health": 100, "start_weapon": "pistol", "round_break": 8.0, "drop_chance": 0.03,
            "max_rounds": 0,
        },
    })
}

pub fn templates_json() -> Value {
    json!({
        "empty": {"label": "Empty map", "desc": "Flat ground, one spawn. Build everything yourself."},
        "starter": {"label": "Zombies starter (3 rooms)", "desc": "Start room, two buyable rooms, windows, perks, power, crate."},
        "auto": {"label": "Auto-build from my assets", "desc": "Pick a room count and theme; props come from your CodeForge library."},
        "arena": {"label": "Open arena", "desc": "Fenced open area with cover, windows all round. Good for survival."},
        "explore": {"label": "Walkaround / showcase", "desc": "No zombies. Walk around and look at your assets in place."},
    })
}

pub fn schema_json() -> Value {
    json!({
        "entities": entity_types_json(),
        "brushes": brush_shapes_json(),
        "perks": perks_json(),
        "weapons": default_weapons_json(),
        "enemies": default_enemies_json(),
        "settings": default_settings_json(),
    })
}

/// Port of `safe_level_name` (`generators/level_studio.py:40`).
pub fn safe_level_name(name: String) -> Result<String, String> {
    let mut out = String::new();
    let mut in_bad = false;
    for ch in name.chars() {
        if ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' {
            out.push(ch);
            in_bad = false;
        } else if !in_bad {
            out.push('_');
            in_bad = true;
        }
    }
    let trimmed = out.trim_matches('_');
    let sliced: String = trimmed.chars().take(64).collect();
    Ok(if sliced.is_empty() {
        "level".to_string()
    } else {
        sliced
    })
}

fn level_path(name: &str) -> PathBuf {
    let safe = safe_level_name(name.to_string()).unwrap_or_else(|_| "level".to_string());
    levels_dir_path().join(format!("{safe}.level.json"))
}

/// Port of `blank_level` (`generators/level_studio.py:113`).
pub fn blank_level(name: String, mode: String) -> Result<Value, String> {
    Ok(json!({
        "format": LEVEL_FORMAT,
        "version": LEVEL_VERSION,
        "name": safe_level_name(name)?,
        "mode": mode,
        "description": "",
        "created_at": format_local_time(pinned::now_secs(), "%Y-%m-%d %H:%M:%S"),
        "settings": default_settings_json(),
        "zones": [{"id": "start", "name": "Start Room", "active_at_start": true}],
        "weapons": default_weapons_json(),
        "enemies": default_enemies_json(),
        "objects": [],
    }))
}

fn is_valid_vec3(v: Option<&Value>) -> bool {
    match v.and_then(|x| x.as_array()) {
        Some(a) if a.len() == 3 => a
            .iter()
            .all(|x| x.as_f64().is_some_and(|f| f.is_finite()) && !x.is_boolean()),
        _ => false,
    }
}

/// Port of `normalize_level` (`generators/level_studio.py:125`).
pub fn normalize_level(data: Value) -> Result<Value, String> {
    let Some(in_obj) = data.as_object() else {
        return Err("ValueError: Level must be a JSON object".to_string());
    };
    let in_name = in_obj
        .get("name")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("level")
        .to_string();
    let in_mode = in_obj
        .get("mode")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("zombies")
        .to_string();
    let mut lv = blank_level(in_name, in_mode)?;
    let lv_map = lv
        .as_object_mut()
        .ok_or_else(|| "RuntimeError: level must be object".to_string())?;

    for (k, v) in in_obj {
        if k == "settings" && v.is_object() {
            let mut rules = lv_map["settings"]["rules"]
                .as_object()
                .cloned()
                .unwrap_or_default();
            if let Some(in_rules) = v.get("rules").and_then(|r| r.as_object()) {
                for (rk, rv) in in_rules {
                    rules.insert(rk.clone(), rv.clone());
                }
            }
            if let Some(st_map) = lv_map["settings"].as_object_mut() {
                if let Some(v_obj) = v.as_object() {
                    for (sk, sv) in v_obj {
                        st_map.insert(sk.clone(), sv.clone());
                    }
                }
                st_map.insert("rules".to_string(), Value::Object(rules));
            }
        } else {
            lv_map.insert(k.clone(), v.clone());
        }
    }
    lv_map.insert("format".to_string(), Value::from(LEVEL_FORMAT));
    lv_map.insert("version".to_string(), Value::from(LEVEL_VERSION));
    let cur_name = lv_map
        .get("name")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    lv_map.insert("name".to_string(), Value::from(safe_level_name(cur_name)?));
    let cur_mode = lv_map.get("mode").and_then(|v| v.as_str()).unwrap_or("");
    if cur_mode != "zombies" && cur_mode != "explore" {
        lv_map.insert("mode".to_string(), Value::from("zombies"));
    }
    for key in ["zones", "weapons", "enemies", "objects"] {
        if !lv_map.get(key).is_some_and(|v| v.is_array()) {
            lv_map.insert(key.to_string(), json!([]));
        }
    }
    if lv_map["zones"].as_array().is_some_and(|a| a.is_empty()) {
        lv_map.insert(
            "zones".to_string(),
            json!([{"id": "start", "name": "Start Room", "active_at_start": true}]),
        );
    }
    if lv_map["weapons"].as_array().is_some_and(|a| a.is_empty()) {
        lv_map.insert("weapons".to_string(), default_weapons_json());
    }
    if lv_map["enemies"].as_array().is_some_and(|a| a.is_empty()) {
        lv_map.insert("enemies".to_string(), default_enemies_json());
    }
    let objs = lv_map["objects"]
        .as_array_mut()
        .ok_or_else(|| "RuntimeError: objects must be array".to_string())?;
    if objs.len() > MAX_OBJECTS {
        return Err(format!(
            "ValueError: Too many objects ({} > {MAX_OBJECTS})",
            objs.len()
        ));
    }
    let etypes = entity_types_json();
    let empty_map = Map::new();
    let etypes_map = etypes.as_object().unwrap_or(&empty_map);
    let mut seen: HashSet<String> = HashSet::new();
    for o in objs.iter_mut() {
        let Some(om) = o.as_object_mut() else {
            return Err("ValueError: Every object must be a JSON object".to_string());
        };
        let need_id = !matches!(
            om.get("id").and_then(|v| v.as_str()),
            Some(id) if !id.is_empty() && !seen.contains(id)
        );
        if need_id {
            om.insert("id".to_string(), Value::from(uid("o")));
        }
        if let Some(id) = om.get("id").and_then(|v| v.as_str()) {
            seen.insert(id.to_string());
        }
        for (key, def) in [
            ("pos", json!([0, 0, 0])),
            ("rot", json!([0, 0, 0])),
            ("scale", json!([1, 1, 1])),
        ] {
            if !is_valid_vec3(om.get(key)) {
                om.insert(key.to_string(), def);
            }
        }
        om.entry("type".to_string())
            .or_insert_with(|| Value::from("brush"));
        if let Some(t) = om.get("type").and_then(|v| v.as_str()).map(String::from)
            && let Some(fields) = etypes_map
                .get(&t)
                .and_then(|e| e.get("fields"))
                .and_then(|f| f.as_object())
        {
            for (fk, fv) in fields {
                om.entry(fk.clone()).or_insert_with(|| fv.clone());
            }
        }
    }
    Ok(lv)
}

pub fn list_levels_rust() -> Vec<Value> {
    let dir = levels_dir_path();
    let mut files: Vec<(f64, PathBuf)> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for entry in rd.flatten() {
            let p = entry.path();
            if p.file_name()
                .and_then(|n| n.to_str())
                .is_some_and(|n| n.ends_with(".level.json"))
            {
                let mtime = entry
                    .metadata()
                    .and_then(|m| m.modified())
                    .ok()
                    .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map_or(0.0, |d| d.as_secs_f64());
                files.push((mtime, p));
            }
        }
    }
    files.sort_by(|a, b| b.0.total_cmp(&a.0));
    let mut out = Vec::new();
    for (mtime, p) in files {
        let Ok(raw) = fs::read_to_string(&p) else {
            continue;
        };
        let Ok(d) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
        let name = fname.strip_suffix(".level.json").unwrap_or(fname);
        let objs_len = d
            .get("objects")
            .and_then(|v| v.as_array())
            .map_or(0, |a| a.len());
        out.push(json!({
            "name": name,
            "mode": d.get("mode").and_then(|v| v.as_str()).unwrap_or("zombies"),
            "description": d.get("description").and_then(|v| v.as_str()).unwrap_or(""),
            "objects": objs_len,
            "modified": format_local_time(mtime, "%Y-%m-%d %H:%M"),
        }));
    }
    out
}

/// Port of `load_level` (`generators/level_studio.py:190`).
pub fn load_level(name: String) -> Result<Value, String> {
    let safe = safe_level_name(name.clone())?;
    let p = level_path(&name);
    if !p.exists() {
        return Err(format!("FileNotFoundError: Level '{safe}' not found"));
    }
    let raw = fs::read_to_string(&p).map_err(|e| format!("OSError: {e}"))?;
    let val: Value = serde_json::from_str(&raw).map_err(|e| format!("JSONDecodeError: {e}"))?;
    normalize_level(val)
}

/// Port of `save_level` (`generators/level_studio.py:197`).
pub fn save_level(name: String, data: Value) -> Result<Value, String> {
    let Some(mut obj) = data.as_object().cloned() else {
        return Err("TypeError: argument must be a mapping".to_string());
    };
    obj.insert("name".to_string(), Value::from(safe_level_name(name)?));
    let mut lv = normalize_level(Value::Object(obj))?;
    let mod_at = format_local_time(pinned::now_secs(), "%Y-%m-%d %H:%M:%S");
    if let Some(m) = lv.as_object_mut() {
        m.insert("modified_at".to_string(), Value::from(mod_at));
    }
    let text = json_pretty_1(&lv);
    if text.len() > MAX_LEVEL_BYTES {
        return Err("ValueError: Level is larger than 8 MB".to_string());
    }
    let lv_name = lv["name"].as_str().unwrap_or("level").to_string();
    let p = level_path(&lv_name);
    if p.exists() {
        let bak = p.with_extension("bak");
        let _ = fs::copy(&p, &bak);
    }
    let tmp = p.with_extension("tmp");
    write_text_crlf(&tmp, &text)?;
    fs::rename(&tmp, &p).map_err(|e| format!("OSError: {e}"))?;
    let objs_len = lv["objects"].as_array().map_or(0, |a| a.len());
    let issues = validate_level(lv)?;
    Ok(json!({
        "ok": true,
        "name": lv_name,
        "objects": objs_len,
        "issues": issues,
    }))
}

/// Port of `delete_level` (`generators/level_studio.py:212`).
pub fn delete_level(name: String) -> Result<Value, String> {
    let safe = safe_level_name(name.clone())?;
    let p = level_path(&name);
    if !p.exists() {
        return Err(format!("FileNotFoundError: Level '{safe}' not found"));
    }
    let trash = levels_dir_path().join("_deleted");
    fs::create_dir_all(&trash).map_err(|e| format!("OSError: {e}"))?;
    let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
    let stem = fname.strip_suffix(".level.json").unwrap_or(fname);
    let ts = format_local_time(pinned::now_secs(), "%Y%m%d_%H%M%S");
    let dest = trash.join(format!("{stem}_{ts}.level.json"));
    fs::rename(&p, &dest).map_err(|e| format!("OSError: {e}"))?;
    Ok(json!({"ok": true, "moved_to": strip_unc(&dest)}))
}

/// Port of `duplicate_level` (`generators/level_studio.py:223`).
pub fn duplicate_level(name: String, new_name: String) -> Result<Value, String> {
    let mut lv = load_level(name)?;
    let safe_new = safe_level_name(new_name)?;
    if let Some(m) = lv.as_object_mut() {
        m.insert("name".to_string(), Value::from(safe_new.clone()));
    }
    if level_path(&safe_new).exists() {
        return Err(format!(
            "FileExistsError: Level '{safe_new}' already exists"
        ));
    }
    save_level(safe_new, lv)
}

fn check_stairs(objs: &[Value], issues: &mut Vec<Value>) {
    for (idx, o) in objs.iter().enumerate() {
        if o.get("type").and_then(|v| v.as_str()) != Some("brush") {
            continue;
        }
        let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("");
        if shape != "stairs" && shape != "ramp" {
            continue;
        }
        let sc = o.get("scale").and_then(|v| v.as_array());
        let h = sc
            .and_then(|a| a.get(1))
            .and_then(|v| v.as_f64())
            .unwrap_or(1.0)
            .abs();
        let d = sc
            .and_then(|a| a.get(2))
            .and_then(|v| v.as_f64())
            .unwrap_or(1.0)
            .abs();
        if h < 0.6 {
            continue;
        }
        let pos = o.get("pos").and_then(|v| v.as_array());
        let px = pos
            .and_then(|a| a.first())
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        let py = pos
            .and_then(|a| a.get(1))
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        let pz = pos
            .and_then(|a| a.get(2))
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        let ry = o
            .get("rot")
            .and_then(|v| v.as_array())
            .and_then(|a| a.get(1))
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        let (fx, fz) = (ry.sin(), ry.cos());
        let name = if shape == "stairs" { "Stairs" } else { "Ramp" };
        let oid = o.get("id").and_then(|v| v.as_str()).unwrap_or("");
        let (tx, tz) = (px + fx * (d / 2.0 + 0.2), pz + fz * (d / 2.0 + 0.2));
        if !audit::on_surface(objs, tx, tz, py + h, idx) {
            issues.push(json!({
                "level": "error",
                "message": format!("{name} at ({px:.1}, {pz:.1}) do not reach a floor at the top (height {:.2}): move or lengthen them, or make the floor hole end where they end.", py + h),
                "object": oid,
            }));
        }
        let (bx, bz) = (px - fx * (d / 2.0 + 0.2), pz - fz * (d / 2.0 + 0.2));
        if !audit::on_surface(objs, bx, bz, py, idx) {
            issues.push(json!({
                "level": "warning",
                "message": format!("{name} at ({px:.1}, {pz:.1}) do not start on a floor."),
                "object": oid,
            }));
        }
    }
}

/// Port of `validate_level` (`generators/level_studio.py:235`).
pub fn validate_level(lv: Value) -> Result<Vec<Value>, String> {
    let mut issues: Vec<Value> = Vec::new();
    let add = |issues: &mut Vec<Value>, level: &str, msg: String, oid: &str| {
        issues.push(json!({"level": level, "message": msg, "object": oid}));
    };
    let empty: Vec<Value> = Vec::new();
    let objs = lv
        .get("objects")
        .and_then(|v| v.as_array())
        .unwrap_or(&empty);
    let zones: HashSet<String> = lv
        .get("zones")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
        .filter_map(|z| z.get("id").and_then(|v| v.as_str()).map(String::from))
        .collect();
    let weapons: HashSet<String> = lv
        .get("weapons")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
        .filter_map(|w| w.get("id").and_then(|v| v.as_str()).map(String::from))
        .collect();
    let mut by_type: HashMap<String, Vec<&Value>> = HashMap::new();
    for o in objs {
        let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("brush");
        by_type.entry(t.to_string()).or_default().push(o);
    }

    if !by_type.contains_key("player_spawn") {
        add(
            &mut issues,
            "error",
            "No Player Spawn: the player will start at the map centre.".into(),
            "",
        );
    }
    let has_floor = objs.iter().any(|o| {
        o.get("type").and_then(|v| v.as_str()) == Some("brush")
            && o.get("shape").and_then(|v| v.as_str()) == Some("floor")
    });
    let ground_size = lv
        .get("settings")
        .and_then(|s| s.get("ground_size"))
        .and_then(|v| v.as_f64())
        .unwrap_or(0.0);
    if ground_size <= 0.0 && !has_floor {
        add(
            &mut issues,
            "error",
            "No ground and no floor brush: the player will fall forever.".into(),
            "",
        );
    }
    if lv.get("mode").and_then(|v| v.as_str()) == Some("zombies") {
        let sp = by_type.get("zombie_spawner");
        if sp.is_none_or(|v| v.is_empty()) {
            add(
                &mut issues,
                "error",
                "Zombies mode needs at least one Zombie Window (spawner).".into(),
                "",
            );
        }
        let active: HashSet<String> = lv
            .get("zones")
            .and_then(|v| v.as_array())
            .into_iter()
            .flatten()
            .filter(|z| {
                z.get("active_at_start")
                    .and_then(|v| v.as_bool())
                    .unwrap_or(false)
            })
            .filter_map(|z| z.get("id").and_then(|v| v.as_str()).map(String::from))
            .collect();
        if let Some(sps) = sp
            && !sps.is_empty()
            && !sps.iter().any(|s| {
                s.get("zone")
                    .and_then(|v| v.as_str())
                    .is_some_and(|z| active.contains(z))
            })
        {
            add(
                &mut issues,
                "error",
                "No zombie window is in a zone that is open at the start, so round 1 never spawns."
                    .into(),
                "",
            );
        }
        if let Some(start_w) = lv
            .get("settings")
            .and_then(|s| s.get("rules"))
            .and_then(|r| r.get("start_weapon"))
            .and_then(|v| v.as_str())
            && !start_w.is_empty()
            && !weapons.contains(start_w)
        {
            add(
                &mut issues,
                "error",
                format!("Start weapon '{start_w}' is not in the weapon table."),
                "",
            );
        }
        let any_in_box = lv
            .get("weapons")
            .and_then(|v| v.as_array())
            .into_iter()
            .flatten()
            .any(|w| w.get("in_box").and_then(|v| v.as_bool()).unwrap_or(false));
        if !any_in_box && by_type.get("mystery_box").is_some_and(|v| !v.is_empty()) {
            add(
                &mut issues,
                "warning",
                "There is a Mystery Crate but no weapon is marked 'in box'.".into(),
                "",
            );
        }
    }
    let mut opened: HashSet<String> = HashSet::new();
    if let Some(doors) = by_type.get("door") {
        for d in doors {
            let z = d.get("opens_zone").and_then(|v| v.as_str()).unwrap_or("");
            let did = d.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let label = d
                .get("label")
                .and_then(|v| v.as_str())
                .filter(|s| !s.is_empty())
                .unwrap_or(did);
            if z.is_empty() {
                add(
                    &mut issues,
                    "warning",
                    format!("Door '{label}' opens no zone (it will only clear the way)."),
                    did,
                );
            } else if !zones.contains(z) {
                add(
                    &mut issues,
                    "error",
                    format!("Door '{label}' opens unknown zone '{z}'."),
                    did,
                );
            } else {
                opened.insert(z.to_string());
            }
        }
    }
    for z in lv
        .get("zones")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
    {
        let zid = z.get("id").and_then(|v| v.as_str()).unwrap_or("");
        if !z
            .get("active_at_start")
            .and_then(|v| v.as_bool())
            .unwrap_or(false)
            && !opened.contains(zid)
        {
            let zname = z
                .get("name")
                .and_then(|v| v.as_str())
                .filter(|s| !s.is_empty())
                .unwrap_or(zid);
            add(
                &mut issues,
                "warning",
                format!("Zone '{zname}' is never opened by any door."),
                "",
            );
        }
    }
    if let Some(sps) = by_type.get("zombie_spawner") {
        for s in sps {
            let z = s.get("zone").and_then(|v| v.as_str()).unwrap_or("");
            if !zones.contains(z) {
                let sid = s.get("id").and_then(|v| v.as_str()).unwrap_or("");
                add(
                    &mut issues,
                    "error",
                    format!("Zombie window is in unknown zone '{z}'."),
                    sid,
                );
            }
        }
    }
    if let Some(wbs) = by_type.get("wall_buy") {
        for w in wbs {
            let wp = w.get("weapon").and_then(|v| v.as_str()).unwrap_or("");
            if !weapons.contains(wp) {
                let wid = w.get("id").and_then(|v| v.as_str()).unwrap_or("");
                add(
                    &mut issues,
                    "error",
                    format!("Wall weapon '{wp}' is not in the weapon table."),
                    wid,
                );
            }
        }
    }
    let perks = perks_json();
    let empty_m = Map::new();
    let perks_map = perks.as_object().unwrap_or(&empty_m);
    if let Some(ps) = by_type.get("perk") {
        for p in ps {
            let pk = p.get("perk").and_then(|v| v.as_str()).unwrap_or("");
            if !perks_map.contains_key(pk) {
                let pid = p.get("id").and_then(|v| v.as_str()).unwrap_or("");
                add(&mut issues, "error", format!("Unknown perk '{pk}'."), pid);
            }
        }
    }
    let needs_power = objs
        .iter()
        .filter(|o| {
            o.get("requires_power")
                .and_then(|v| v.as_bool())
                .unwrap_or(false)
        })
        .count();
    if needs_power > 0 && by_type.get("power_switch").is_none_or(|v| v.is_empty()) {
        add(
            &mut issues,
            "warning",
            format!("{needs_power} object(s) need power but there is no Power Switch."),
            "",
        );
    }
    let etypes = entity_types_json();
    let etypes_map = etypes.as_object().unwrap_or(&empty_m);
    for o in objs {
        let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("");
        let oid = o.get("id").and_then(|v| v.as_str()).unwrap_or("");
        if t == "asset"
            && o.get("glb")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .is_empty()
        {
            add(
                &mut issues,
                "error",
                "Library asset has no model file.".into(),
                oid,
            );
        }
        let y = o
            .get("pos")
            .and_then(|v| v.as_array())
            .and_then(|a| a.get(1))
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        if etypes_map.contains_key(t) && t != "light" && t != "sound" && y < -0.5 {
            let label = etypes_map[t]["label"].as_str().unwrap_or(t);
            add(
                &mut issues,
                "warning",
                format!("{label} is below the ground."),
                oid,
            );
        }
    }
    check_stairs(objs, &mut issues);
    audit::audit_level(&lv, &mut issues);
    Ok(issues)
}

fn sources_path() -> PathBuf {
    levels_dir_path().join("_asset_sources.json")
}

/// Port of `list_asset_sources` (`generators/level_studio.py:350`).
pub fn list_asset_sources() -> Result<Vec<String>, String> {
    let Ok(raw) = fs::read_to_string(sources_path()) else {
        return Ok(Vec::new());
    };
    let Ok(val) = serde_json::from_str::<Value>(&raw) else {
        return Ok(Vec::new());
    };
    Ok(val
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|v| v.as_str().map(String::from))
        .collect())
}

/// Port of `add_asset_source` (`generators/level_studio.py:357`).
pub fn add_asset_source(folder: String) -> Result<Vec<String>, String> {
    let p = canonical_path(Path::new(&folder));
    if !p.is_dir() {
        return Err(format!(
            "FileNotFoundError: Folder not found: {}",
            strip_unc(&p)
        ));
    }
    let mut srcs = list_asset_sources()?;
    let ps = strip_unc(&p);
    if !srcs.contains(&ps) {
        srcs.push(ps);
    }
    let text = json_pretty_1(&json!(srcs));
    write_text_crlf(&sources_path(), &text)?;
    Ok(srcs)
}

/// Port of `remove_asset_source` (`generators/level_studio.py:368`).
pub fn remove_asset_source(folder: String) -> Result<Vec<String>, String> {
    let srcs: Vec<String> = list_asset_sources()?
        .into_iter()
        .filter(|s| s != &folder)
        .collect();
    let text = json_pretty_1(&json!(srcs));
    write_text_crlf(&sources_path(), &text)?;
    Ok(srcs)
}

/// Port of `resolve_source_file` (`generators/level_studio.py:374`).
pub fn resolve_source_file(src_index: i64, rel: String) -> Result<PathBuf, String> {
    let srcs = list_asset_sources()?;
    if src_index < 0 || (src_index as usize) >= srcs.len() {
        return Err("FileNotFoundError: Unknown asset folder".to_string());
    }
    let root = canonical_path(Path::new(&srcs[src_index as usize]));
    let p = canonical_path(&root.join(&rel));
    if !p.starts_with(&root) {
        return Err("PermissionError: Path escapes the asset folder".to_string());
    }
    if !p.is_file() {
        return Err(format!("FileNotFoundError: {rel}"));
    }
    Ok(p)
}

fn alpha_words(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for ch in s.chars() {
        if ch.is_ascii_alphabetic() {
            cur.push(ch.to_ascii_lowercase());
        } else if !cur.is_empty() {
            out.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

fn guess_kind(name: &str) -> &'static str {
    let tokens = alpha_words(name);
    let table: &[(&str, &[&str])] = &[
        (
            "enemy",
            &[
                "zombie",
                "ghoul",
                "monster",
                "brute",
                "runner",
                "crawler",
                "boss",
                "juggernaut",
                "spitter",
                "hound",
                "stalker",
                "boomer",
                "undead",
                "mutant",
            ],
        ),
        (
            "weapon",
            &[
                "pistol",
                "rifle",
                "shotgun",
                "sniper",
                "smg",
                "gun",
                "lmg",
                "kriss",
                "vector",
                "scar",
                "carbine",
                "revolver",
                "knife",
                "flamethrower",
                "m4",
                "ak",
            ],
        ),
        (
            "character",
            &[
                "soldier",
                "survivor",
                "hands",
                "arms",
                "character",
                "human",
                "player",
                "ally",
            ],
        ),
        (
            "vehicle",
            &[
                "car",
                "truck",
                "van",
                "bus",
                "ambulance",
                "chopper",
                "helicopter",
                "tank",
                "jeep",
            ],
        ),
        (
            "building",
            &[
                "house",
                "store",
                "station",
                "bunker",
                "tower",
                "watchtower",
                "shed",
                "barn",
                "diner",
                "building",
                "church",
                "warehouse",
            ],
        ),
        ("nature", &["tree", "rock", "bush", "grass", "log"]),
    ];
    for &(kind, words) in table {
        for t in &tokens {
            if words
                .iter()
                .any(|&w| t == w || (w.len() >= 4 && t.starts_with(w)))
            {
                return kind;
            }
        }
    }
    "prop"
}

/// Port of `glb_clip_names` (`generators/level_studio.py:405`).
pub fn glb_clip_names(path: PathBuf) -> Result<Vec<String>, String> {
    let Ok(bytes) = fs::read(&path) else {
        return Ok(Vec::new());
    };
    if bytes.len() < 20 || &bytes[0..4] != b"glTF" || &bytes[16..20] != b"JSON" {
        return Ok(Vec::new());
    }
    let jlen = u32::from_le_bytes([bytes[12], bytes[13], bytes[14], bytes[15]]) as usize;
    if jlen > 32 * 1024 * 1024 || bytes.len() < 20 + jlen {
        return Ok(Vec::new());
    }
    let json_str = String::from_utf8_lossy(&bytes[20..20 + jlen]);
    let Ok(doc) = serde_json::from_str::<Value>(&json_str) else {
        return Ok(Vec::new());
    };
    Ok(doc
        .get("animations")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
        .filter(|a| a.is_object())
        .map(|a| {
            a.get("name")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string()
        })
        .collect())
}

fn walk_sorted(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    fn visit(dir: &Path, out: &mut Vec<PathBuf>) {
        if let Ok(rd) = fs::read_dir(dir) {
            for entry in rd.flatten() {
                let p = entry.path();
                if p.is_dir() {
                    visit(&p, out);
                } else {
                    out.push(p);
                }
            }
        }
    }
    visit(root, &mut out);
    out.sort();
    out
}

/// Port of `asset_catalog` (`generators/level_studio.py:421`).
pub fn asset_catalog(output_dir: PathBuf) -> Result<Value, String> {
    let mut models = Vec::new();
    let mut textures = Vec::new();
    let mut sounds = Vec::new();

    if output_dir.exists()
        && let Ok(rd) = fs::read_dir(&output_dir)
    {
        let mut subs: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        subs.sort();
        subs.reverse();
        for sub in subs {
            let rec = sub.join("recipe.json");
            if !(sub.is_dir() && rec.exists()) {
                continue;
            }
            let Ok(raw) = fs::read_to_string(&rec) else {
                continue;
            };
            let Ok(m) = serde_json::from_str::<Value>(&raw) else {
                continue;
            };
            let spec = m.get("spec").and_then(|v| v.as_object());
            let files = m.get("files").and_then(|v| v.as_object());
            let cat = spec
                .and_then(|s| s.get("category"))
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let sub_name = sub.file_name().and_then(|n| n.to_str()).unwrap_or("");
            let base = format!("/output/{sub_name}/");
            let name = spec
                .and_then(|s| s.get("filename_slug"))
                .and_then(|v| v.as_str())
                .filter(|s| !s.is_empty())
                .unwrap_or(sub_name);
            let prompt = spec
                .and_then(|s| s.get("prompt"))
                .and_then(|v| v.as_str())
                .unwrap_or("");
            if cat == "model_3d"
                && let Some(glb) = files.and_then(|f| f.get("glb")).and_then(|v| v.as_str())
                && !glb.is_empty()
                && sub.join(glb).exists()
            {
                let anim = files
                    .and_then(|f| f.get("animated_glb"))
                    .and_then(|v| v.as_str())
                    .filter(|a| !a.is_empty() && sub.join(a).exists())
                    .unwrap_or("");
                let clips = if !anim.is_empty() {
                    glb_clip_names(sub.join(anim))?
                } else {
                    Vec::new()
                };
                let prev = files
                    .and_then(|f| f.get("preview"))
                    .and_then(|v| v.as_str())
                    .or_else(|| m.get("preview_file").and_then(|v| v.as_str()))
                    .unwrap_or("");
                let prev_url = if !prev.is_empty() && sub.join(prev).exists() {
                    format!("{base}{prev}")
                } else {
                    String::new()
                };
                let tris = m
                    .get("stats")
                    .and_then(|s| s.get("triangles"))
                    .cloned()
                    .unwrap_or(Value::Null);
                models.push(json!({
                    "id": sub_name,
                    "name": name,
                    "prompt": prompt,
                    "kind": guess_kind(&format!("{name} {prompt}")),
                    "glb": format!("{base}{glb}"),
                    "animated_glb": if anim.is_empty() { String::new() } else { format!("{base}{anim}") },
                    "preview": prev_url,
                    "clips": clips,
                    "triangles": tris,
                    "source": "library",
                }));
            } else if cat == "texture_2d" {
                let diff = files
                    .and_then(|f| {
                        f.get("diff")
                            .or_else(|| f.get("albedo"))
                            .or_else(|| f.get("texture"))
                    })
                    .and_then(|v| v.as_str())
                    .unwrap_or("");
                if !diff.is_empty() && sub.join(diff).exists() {
                    let nor = files
                        .and_then(|f| f.get("nor"))
                        .and_then(|v| v.as_str())
                        .filter(|n| !n.is_empty() && sub.join(n).exists())
                        .map(|n| format!("{base}{n}"))
                        .unwrap_or_default();
                    textures.push(json!({
                        "id": sub_name,
                        "name": name,
                        "prompt": prompt,
                        "url": format!("{base}{diff}"),
                        "normal": nor,
                    }));
                }
            } else if cat == "audio_sfx"
                && let Some(aud) = files.and_then(|f| f.get("audio")).and_then(|v| v.as_str())
                && !aud.is_empty()
                && sub.join(aud).exists()
            {
                sounds.push(json!({
                    "id": sub_name,
                    "name": name,
                    "prompt": prompt,
                    "url": format!("{base}{aud}"),
                }));
            }
        }
    }

    let sources = list_asset_sources()?;
    for (i, folder) in sources.iter().enumerate() {
        let root = PathBuf::from(folder);
        if !root.is_dir() {
            continue;
        }
        let root_name = root.file_name().and_then(|n| n.to_str()).unwrap_or("");
        for p in walk_sorted(&root) {
            if models.len() + textures.len() + sounds.len() > 4000 {
                break;
            }
            if !p.is_file()
                || p.parent().is_some_and(|par| {
                    par.to_string_lossy()
                        .to_ascii_lowercase()
                        .contains("backup")
                })
            {
                continue;
            }
            let Ok(rel_p) = p.strip_prefix(&root) else {
                continue;
            };
            let rel = rel_p.to_string_lossy().replace('\\', "/");
            let url = format!("/api/levels/source-file/{i}/{rel}");
            let ext = p
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| format!(".{}", e.to_ascii_lowercase()))
                .unwrap_or_default();
            let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or("");
            if ext == ".glb" {
                let clips = glb_clip_names(p.clone())?;
                models.push(json!({
                    "id": format!("src{i}:{rel}"),
                    "name": stem,
                    "prompt": rel,
                    "kind": guess_kind(stem),
                    "glb": url,
                    "animated_glb": if clips.is_empty() { "" } else { &url },
                    "preview": "",
                    "clips": clips,
                    "triangles": Value::Null,
                    "source": root_name,
                }));
            } else if matches!(ext.as_str(), ".png" | ".jpg" | ".jpeg")
                && ["albedo", "diff", "_col", "texture"]
                    .iter()
                    .any(|t| stem.to_ascii_lowercase().contains(t))
            {
                textures.push(json!({
                    "id": format!("src{i}:{rel}"),
                    "name": stem,
                    "prompt": rel,
                    "url": url,
                    "normal": "",
                }));
            } else if matches!(ext.as_str(), ".wav" | ".ogg" | ".mp3") {
                sounds.push(json!({
                    "id": format!("src{i}:{rel}"),
                    "name": stem,
                    "prompt": rel,
                    "url": url,
                }));
            }
        }
    }
    Ok(json!({
        "models": models,
        "textures": textures,
        "sounds": sounds,
        "sources": sources,
    }))
}

fn make_brush(
    shape: &str,
    pos: [f64; 3],
    scale: [f64; 3],
    color: &str,
    rot_y: f64,
    zone: &str,
) -> Value {
    json!({
        "id": uid("o"),
        "type": "brush",
        "shape": shape,
        "pos": [round_n(pos[0], 3), round_n(pos[1], 3), round_n(pos[2], 3)],
        "rot": [0, round_n(rot_y, 4), 0],
        "scale": [round_n(scale[0], 3), round_n(scale[1], 3), round_n(scale[2], 3)],
        "color": color,
        "texture": "",
        "tiling": 1.0,
        "solid": true,
        "walkable": matches!(shape, "floor" | "ramp" | "stairs"),
        "zone": zone,
    })
}

fn make_ent(etype: &str, pos: [f64; 3], rot_y: f64, extra: Map<String, Value>) -> Value {
    make_ent_v(
        etype,
        json!([round_n(pos[0], 3), round_n(pos[1], 3), round_n(pos[2], 3)]),
        Value::from(round_n(rot_y, 4)),
        extra,
    )
}

fn make_ent_v(etype: &str, pos: Value, rot_y: Value, extra: Map<String, Value>) -> Value {
    let mut m = Map::new();
    m.insert("id".into(), Value::from(uid("o")));
    m.insert("type".into(), Value::from(etype));
    m.insert("pos".into(), pos);
    m.insert("rot".into(), json!([0, rot_y, 0]));
    m.insert("scale".into(), json!([1, 1, 1]));
    let etypes = entity_types_json();
    if let Some(fields) = etypes
        .get(etype)
        .and_then(|e| e.get("fields"))
        .and_then(|f| f.as_object())
    {
        for (k, v) in fields {
            m.insert(k.clone(), v.clone());
        }
    }
    for (k, v) in extra {
        m.insert(k, v);
    }
    Value::Object(m)
}

fn make_room(
    cx: f64,
    cz: f64,
    w: f64,
    d: f64,
    h: f64,
    zone: &str,
    wall_color: &str,
    floor_color: &str,
    openings: &HashMap<&str, Vec<(f64, f64, &'static str)>>,
) -> Vec<Value> {
    let t = 0.3;
    let mut out = vec![make_brush(
        "floor",
        [cx, -0.08, cz],
        [w, 0.1, d],
        floor_color,
        0.0,
        zone,
    )];
    let sides = [
        ("north", (cx, cz - d / 2.0), w, 0.0),
        ("south", (cx, cz + d / 2.0), w, 0.0),
        ("west", (cx - w / 2.0, cz), d, FRAC_PI_2),
        ("east", (cx + w / 2.0, cz), d, FRAC_PI_2),
    ];
    for (side, (sx, sz), length, ry) in sides {
        let mut gaps = openings.get(side).cloned().unwrap_or_default();
        gaps.sort_by(|a, b| {
            a.0.total_cmp(&b.0)
                .then_with(|| a.1.total_cmp(&b.1))
                .then_with(|| a.2.cmp(b.2))
        });
        let mut cursor = -length / 2.0;
        enum Seg {
            Wall(f64, f64),
            Lintel(f64, f64, f64),
            Sill(f64, f64, f64),
        }
        let mut segs = Vec::new();
        for (off, gw, kind) in gaps {
            let (a, b) = (off - gw / 2.0, off + gw / 2.0);
            if a > cursor {
                segs.push(Seg::Wall(cursor, a));
            }
            cursor = cursor.max(b);
            segs.push(Seg::Lintel(
                off,
                gw,
                if kind == "window" { 2.2 } else { 2.8 },
            ));
            if kind == "window" {
                segs.push(Seg::Sill(off, gw, 0.8));
            }
        }
        if cursor < length / 2.0 {
            segs.push(Seg::Wall(cursor, length / 2.0));
        }
        for seg in segs {
            match seg {
                Seg::Lintel(off, gw, y) => {
                    let lx = sx + ry.cos() * off;
                    let lz = sz - ry.sin() * off;
                    out.push(make_brush(
                        "wall",
                        [lx, y, lz],
                        [gw, h - y, t],
                        wall_color,
                        ry,
                        zone,
                    ));
                }
                Seg::Sill(off, gw, y) => {
                    let lx = sx + ry.cos() * off;
                    let lz = sz - ry.sin() * off;
                    out.push(make_brush(
                        "wall",
                        [lx, 0.0, lz],
                        [gw, y, t],
                        wall_color,
                        ry,
                        zone,
                    ));
                }
                Seg::Wall(a, b) => {
                    let (mid, ln) = ((a + b) / 2.0, b - a);
                    if ln < 0.05 {
                        continue;
                    }
                    let px = sx + ry.cos() * mid;
                    let pz = sz - ry.sin() * mid;
                    out.push(make_brush(
                        "wall",
                        [px, 0.0, pz],
                        [ln, h, t],
                        wall_color,
                        ry,
                        zone,
                    ));
                }
            }
        }
    }
    out
}

fn side_point(
    cx: f64,
    cz: f64,
    w: f64,
    d: f64,
    side: &str,
    off: f64,
    inset: f64,
) -> (f64, f64, f64) {
    match side {
        "north" => (cx + off, cz - d / 2.0 + inset, 0.0),
        "south" => (cx + off, cz + d / 2.0 - inset, PI),
        "west" => (cx - w / 2.0 + inset, cz - off, FRAC_PI_2),
        _ => (cx + w / 2.0 - inset, cz - off, -FRAC_PI_2),
    }
}

fn pick_props(catalog: Option<&Value>, theme: &str, rng: &mut PyRandom, n: usize) -> Vec<Value> {
    let Some(models) = catalog
        .and_then(|c| c.get("models"))
        .and_then(|v| v.as_array())
    else {
        return Vec::new();
    };
    let words: Vec<String> = alpha_words(theme)
        .into_iter()
        .filter(|w| w.len() > 2)
        .collect();
    let mut scored: Vec<(f64, &Value)> = Vec::new();
    for m in models {
        let kind = m.get("kind").and_then(|v| v.as_str()).unwrap_or("");
        if !matches!(kind, "prop" | "vehicle" | "nature") {
            continue;
        }
        let text = format!(
            "{} {}",
            m.get("name").and_then(|v| v.as_str()).unwrap_or(""),
            m.get("prompt").and_then(|v| v.as_str()).unwrap_or("")
        )
        .to_ascii_lowercase();
        let mut sc = 0.0;
        for w in &words {
            if text.contains(w) {
                sc += 2.0;
            }
        }
        sc += rng.random();
        scored.push((sc, m));
    }
    scored.sort_by(|a, b| b.0.total_cmp(&a.0));
    let pool: Vec<&Value> = scored.into_iter().take(n.max(6)).map(|(_, m)| m).collect();
    if pool.is_empty() {
        return Vec::new();
    }
    (0..n).map(|_| (*rng.choice(&pool)).clone()).collect()
}

fn best_model<'a>(catalog: Option<&'a Value>, kind: &str, words: &[&str]) -> Option<&'a Value> {
    let models = catalog
        .and_then(|c| c.get("models"))
        .and_then(|v| v.as_array())?;
    let mut cands: Vec<&Value> = models
        .iter()
        .filter(|m| m.get("kind").and_then(|v| v.as_str()) == Some(kind))
        .collect();
    if !words.is_empty() {
        let named: Vec<&Value> = cands
            .iter()
            .copied()
            .filter(|m| {
                let txt = format!(
                    "{}{}",
                    m.get("name").and_then(|v| v.as_str()).unwrap_or(""),
                    m.get("prompt").and_then(|v| v.as_str()).unwrap_or("")
                )
                .to_ascii_lowercase();
                words.iter().any(|w| txt.contains(w))
            })
            .collect();
        if !named.is_empty() {
            cands = named;
        }
    }
    let score = |m: &&Value| -> usize {
        let clips_arr = m.get("clips").and_then(|v| v.as_array());
        let clips = clips_arr
            .map(|a| {
                a.iter()
                    .filter_map(|v| v.as_str())
                    .collect::<Vec<_>>()
                    .join(" ")
                    .to_ascii_lowercase()
            })
            .unwrap_or_default();
        let mut sc = clips_arr.map_or(0, |a| a.len());
        if kind == "enemy" {
            sc += 6 * ["walk", "attack", "death"]
                .iter()
                .filter(|&&w| clips.contains(w))
                .count();
        }
        if kind == "weapon" {
            sc += 4 * ["shoot", "fire", "reload"]
                .iter()
                .filter(|&&w| clips.contains(w))
                .count();
        }
        let core: Vec<String> = alpha_words(m.get("name").and_then(|v| v.as_str()).unwrap_or(""))
            .into_iter()
            .filter(|t| !matches!(t.as_str(), "animated" | "anim" | "ps" | "glb"))
            .collect();
        if !words.is_empty() && core.len() == 1 && words.contains(&core[0].as_str()) {
            sc += 20;
        }
        sc
    };
    // Python max() returns the FIRST element with the maximum key
    let mut best: Option<(&Value, usize)> = None;
    for m in cands {
        let s = score(&m);
        if best.is_none_or(|(_, bs)| s > bs) {
            best = Some((m, s));
        }
    }
    best.map(|(m, _)| m)
}

/// Port of `build_auto_map` (`generators/level_studio.py:590`).
pub fn build_auto_map(
    name: String,
    rooms: i64,
    theme: String,
    seed: Option<i64>,
    catalog: Option<Value>,
) -> Result<Value, String> {
    let mut rng = PyRandom::from_i64(seed.unwrap_or_else(|| pinned::now_secs() as i64));
    let rooms = rooms.clamp(1, 9) as usize;
    let mut lv = blank_level(name, "zombies".to_string())?;
    let lv_m = lv
        .as_object_mut()
        .ok_or_else(|| "RuntimeError: lv".to_string())?;
    lv_m.insert(
        "description".into(),
        Value::from(format!("Auto-built {rooms}-room map ({theme})")),
    );
    lv_m.insert("zones".into(), json!([]));
    let wall_col = *rng.choice(&["#6b6258", "#5d6670", "#74695a", "#59605a"]);
    let floor_col = *rng.choice(&["#3f3a33", "#40443f", "#3b3f46"]);
    let size = 14.0;
    let gap = size;
    let mut cells: Vec<(i64, i64)> = Vec::with_capacity(rooms);
    for i in 0..rooms {
        let row = (i / 3) as i64;
        let mut col = (i % 3) as i64;
        if row % 2 != 0 {
            col = 2 - col;
        }
        cells.push((col, row));
    }
    let centers: Vec<(f64, f64)> = cells
        .iter()
        .map(|&(c, r)| (((c - 1) as f64) * gap, -(r as f64) * gap))
        .collect();
    type RoomOpenings<'a> = HashMap<&'a str, Vec<(f64, f64, &'static str)>>;
    let mut openings: Vec<RoomOpenings<'_>> = vec![HashMap::new(); rooms];
    let mut doors = Vec::new();
    for i in 1..rooms {
        let (c0, r0) = cells[i - 1];
        let (c1, r1) = cells[i];
        let (side_a, side_b) = if r0 == r1 {
            if c1 > c0 {
                ("east", "west")
            } else {
                ("west", "east")
            }
        } else {
            ("north", "south")
        };
        openings[i - 1]
            .entry(side_a)
            .or_default()
            .push((0.0, 2.4, "door"));
        openings[i]
            .entry(side_b)
            .or_default()
            .push((0.0, 2.4, "door"));
        doors.push((i - 1, side_a, i));
    }
    let zone_names = [
        "Start Room",
        "Hallway",
        "Yard",
        "Workshop",
        "Garage",
        "Upstairs",
        "Cellar",
        "Chapel",
        "Lab",
    ];
    let mut zones_arr = Vec::with_capacity(rooms);
    for i in 0..rooms {
        zones_arr.push(json!({
            "id": if i == 0 { "start".to_string() } else { format!("zone{i}") },
            "name": zone_names[i % zone_names.len()],
            "active_at_start": i == 0,
        }));
    }
    let occupied: HashSet<(i64, i64)> = cells.iter().copied().collect();
    let step = [
        ("north", (0, 1)),
        ("south", (0, -1)),
        ("east", (1, 0)),
        ("west", (-1, 0)),
    ];
    let mut used_sides: Vec<HashSet<&str>> = Vec::with_capacity(rooms);
    for i in 0..rooms {
        let mut s: HashSet<&str> = openings[i].keys().copied().collect();
        for (sd, (dc, dr)) in step {
            if occupied.contains(&(cells[i].0 + dc, cells[i].1 + dr)) {
                s.insert(sd);
            }
        }
        used_sides.push(s);
    }
    let mut windows = Vec::new();
    for i in 0..rooms {
        let mut free: Vec<&str> = ["north", "south", "east", "west"]
            .into_iter()
            .filter(|s| !used_sides[i].contains(s))
            .collect();
        rng.shuffle(&mut free);
        for &s in free.iter().take(2) {
            let off = *rng.choice(&[-3.5, 3.5]);
            openings[i].entry(s).or_default().push((off, 1.6, "window"));
            windows.push((i, s, off));
        }
    }
    let mut objects = Vec::new();
    for (i, &(cx, cz)) in centers.iter().enumerate() {
        let zid = zones_arr[i]["id"].as_str().unwrap_or("");
        objects.extend(make_room(
            cx,
            cz,
            size,
            size,
            3.6,
            zid,
            wall_col,
            floor_col,
            &openings[i],
        ));
    }
    for (a, side, b) in doors {
        let (cx, cz) = centers[a];
        let (x, z, ry) = side_point(cx, cz, size, size, side, 0.0, 0.0);
        let cost = 750 + 250 * ((b - 1) as i64);
        let mut ex = Map::new();
        ex.insert("cost".into(), Value::from(cost));
        ex.insert("opens_zone".into(), zones_arr[b]["id"].clone());
        ex.insert(
            "label".into(),
            Value::from(format!(
                "To {}",
                zones_arr[b]["name"].as_str().unwrap_or("")
            )),
        );
        objects.push(make_ent("door", [x, 0.0, z], ry, ex));
    }
    for (i, side, off) in windows {
        let (cx, cz) = centers[i];
        let (x, z, ry) = side_point(cx, cz, size, size, side, off, 0.0);
        let mut ex = Map::new();
        ex.insert("zone".into(), zones_arr[i]["id"].clone());
        objects.push(make_ent("zombie_spawner", [x, 0.0, z], ry, ex));
    }
    let (sx, sz) = centers[0];
    let mut ex = Map::new();
    ex.insert("player".into(), Value::from(1));
    objects.push(make_ent("player_spawn", [sx, 0.0, sz + 3.0], PI, ex));

    let buys = ["smg", "shotgun", "rifle"];
    let weapons_list = lv_m["weapons"].as_array().cloned().unwrap_or_default();
    for (i, &(cx, cz)) in centers.iter().enumerate() {
        let side = ["north", "south", "east", "west"]
            .into_iter()
            .find(|s| !used_sides[i].contains(s))
            .unwrap_or("south");
        let (x, z, ry) = side_point(
            cx,
            cz,
            size,
            size,
            side,
            if i % 2 != 0 { -1.0 } else { 1.0 },
            0.25,
        );
        if i < buys.len()
            && let Some(w) = weapons_list
                .iter()
                .find(|wp| wp["id"].as_str() == Some(buys[i]))
        {
            let mut ex = Map::new();
            ex.insert("weapon".into(), w["id"].clone());
            ex.insert("cost".into(), w["cost"].clone());
            objects.push(make_ent("wall_buy", [x, 1.4, z], ry, ex));
        }
        let mut ex = Map::new();
        ex.insert("intensity".into(), Value::from(7.0));
        ex.insert("range".into(), Value::from(16.0));
        ex.insert("flicker".into(), Value::from(rng.random() < 0.3));
        objects.push(make_ent_v(
            "light",
            json!([round_n(cx, 3), 3.2, round_n(cz, 3)]),
            json!(0),
            ex,
        ));
    }
    let mut perk_ids = vec![
        "iron_hide",
        "quick_hands",
        "fleet_foot",
        "rapid_fire",
        "second_wind",
    ];
    rng.shuffle(&mut perk_ids);
    let last = rooms - 1;
    let (lx, lz) = centers[last];
    objects.push(make_ent(
        "power_switch",
        [lx + size / 2.0 - 0.4, 1.2, lz],
        -FRAC_PI_2,
        Map::new(),
    ));
    let perk_costs = [2500, 2000, 3000, 2000];
    for i in 0..rooms.min(4) {
        let (cx, cz) = centers[i];
        let mut ex = Map::new();
        ex.insert("perk".into(), Value::from(perk_ids[i]));
        ex.insert("cost".into(), Value::from(perk_costs[i]));
        ex.insert("requires_power".into(), Value::from(i != 0));
        objects.push(make_ent(
            "perk",
            [cx - size / 2.0 + 1.0, 0.0, cz - 4.5],
            FRAC_PI_2,
            ex,
        ));
    }
    let (mx, mz) = centers[1.min(last)];
    objects.push(make_ent_v(
        "mystery_box",
        json!([round_n(mx + 3.0, 3), 0.0, round_n(mz + 4.5, 3)]),
        json!(0),
        Map::new(),
    ));
    objects.push(make_ent_v(
        "upgrade_machine",
        json!([round_n(lx - 3.0, 3), 0.0, round_n(lz - 4.5, 3)]),
        json!(0),
        Map::new(),
    ));
    objects.push(make_ent_v(
        "ammo_crate",
        json!([round_n(sx - 4.5, 3), 0.0, round_n(sz + 4.5, 3)]),
        json!(0),
        Map::new(),
    ));
    if rooms >= 3 {
        let (tx, tz) = centers[rooms / 2];
        objects.push(make_ent_v(
            "trap",
            json!([round_n(tx, 3), 0.0, round_n(tz, 3)]),
            json!(0),
            Map::new(),
        ));
    }
    for prop in pick_props(catalog.as_ref(), &theme, &mut rng, rooms * 3) {
        let i = rng.randbelow(rooms);
        let (cx, cz) = centers[i];
        #[allow(clippy::approx_constant)]
        let rot_y = round_n(rng.uniform(0.0, 6.283), 3);
        objects.push(json!({
            "id": uid("o"),
            "type": "asset",
            "asset_id": prop["id"],
            "name": prop["name"],
            "glb": prop["glb"],
            "pos": [round_n(cx + rng.uniform(-4.5, 4.5), 2), 0.0, round_n(cz + rng.uniform(-4.5, 4.5), 2)],
            "rot": [0, rot_y, 0],
            "scale": [1, 1, 1],
            "fit_height": 0.0,
            "solid": true,
            "zone": zones_arr[i]["id"],
        }));
    }
    if let Some(zom) = best_model(catalog.as_ref(), "enemy", &["zombie", "walker"]) {
        let url = zom
            .get("animated_glb")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .or_else(|| zom.get("glb").and_then(|v| v.as_str()))
            .unwrap_or("");
        lv_m["enemies"][0]["model_glb"] = Value::from(url);
    }
    if let Some(brute) = best_model(
        catalog.as_ref(),
        "enemy",
        &["brute", "boss", "juggernaut", "heavy"],
    ) {
        let url = brute
            .get("animated_glb")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .or_else(|| brute.get("glb").and_then(|v| v.as_str()))
            .unwrap_or("");
        lv_m["enemies"][1]["model_glb"] = Value::from(url);
    }
    if let Some(ws) = lv_m["weapons"].as_array_mut() {
        for w in ws.iter_mut() {
            let wid = w["id"].as_str().unwrap_or("");
            if let Some(mdl) = best_model(catalog.as_ref(), "weapon", &[wid]) {
                let txt = format!(
                    "{}{}",
                    mdl.get("name").and_then(|v| v.as_str()).unwrap_or(""),
                    mdl.get("prompt").and_then(|v| v.as_str()).unwrap_or("")
                )
                .to_ascii_lowercase();
                if txt.contains(wid) {
                    let url = mdl
                        .get("animated_glb")
                        .and_then(|v| v.as_str())
                        .filter(|s| !s.is_empty())
                        .or_else(|| mdl.get("glb").and_then(|v| v.as_str()))
                        .unwrap_or("");
                    w["model_glb"] = Value::from(url);
                }
            }
        }
    }
    lv_m.insert("zones".into(), Value::Array(zones_arr));
    lv_m.insert("objects".into(), Value::Array(objects));
    lv_m["settings"]["ground_size"] = Value::from((size * 3.0 + 30.0).max(60.0));
    normalize_level(lv)
}

/// Port of `new_level` (`generators/level_studio.py:711`).
pub fn new_level(
    template: String,
    name: String,
    theme: String,
    rooms: i64,
    seed: Option<i64>,
    catalog: Option<Value>,
) -> Result<Value, String> {
    let name = safe_level_name(name)?;
    let mut lv = match template.as_str() {
        "starter" => {
            let t = if theme.is_empty() {
                "abandoned house".to_string()
            } else {
                theme
            };
            let mut l = build_auto_map(name.clone(), 3, t, Some(seed.unwrap_or(7)), catalog)?;
            l["description"] = Value::from("Zombies starter map");
            l
        }
        "auto" => {
            let t = if theme.is_empty() {
                "abandoned town".to_string()
            } else {
                theme
            };
            build_auto_map(name.clone(), rooms, t, seed, catalog)?
        }
        "arena" => {
            let mut l = blank_level(name.clone(), "zombies".to_string())?;
            l["description"] = Value::from("Open arena");
            let half = 22.0;
            let col = "#5d5a52";
            let objs = l["objects"]
                .as_array_mut()
                .ok_or_else(|| "RuntimeError: objects".to_string())?;
            for i in 0..4 {
                let ry = (i as f64) * FRAC_PI_2;
                let (cx, cz) = (ry.sin() * half, ry.cos() * half);
                for (off, ln) in [(-8.0, 28.4), (15.0, 14.4)] {
                    let px = cx + ry.cos() * off;
                    let pz = cz - ry.sin() * off;
                    let mut b = make_brush("wall", [px, 0.0, pz], [ln, 3.0, 0.4], col, ry, "start");
                    b["pos"][1] = json!(0);
                    objs.push(b);
                }
                let wx = cx + ry.cos() * 7.0;
                let wz = cz - ry.sin() * 7.0;
                let mut ex = Map::new();
                ex.insert("zone".into(), Value::from("start"));
                objs.push(make_ent_v(
                    "zombie_spawner",
                    json!([round_n(wx, 3), 0, round_n(wz, 3)]),
                    Value::from(round_n(ry + PI, 4)),
                    ex,
                ));
            }
            let mut rng = PyRandom::from_i64(seed.filter(|&s| s != 0).unwrap_or(3));
            for _ in 0..10 {
                let pos = [rng.uniform(-15.0, 15.0), 0.0, rng.uniform(-15.0, 15.0)];
                let sc = [
                    rng.uniform(1.0, 3.0),
                    rng.uniform(0.9, 1.4),
                    rng.uniform(1.0, 3.0),
                ];
                let ry = rng.uniform(0.0, 3.0);
                let mut b = make_brush("box", pos, sc, "#6e6250", ry, "start");
                b["pos"][1] = json!(0);
                objs.push(b);
            }
            objs.push(make_ent_v(
                "player_spawn",
                json!([0, 0, 0]),
                json!(0),
                Map::new(),
            ));
            objs.push(make_ent_v(
                "mystery_box",
                json!([0, 0, -8]),
                json!(0),
                Map::new(),
            ));
            let mut wb = Map::new();
            wb.insert("weapon".into(), Value::from("smg"));
            wb.insert("cost".into(), Value::from(1000));
            objs.push(make_ent_v(
                "wall_buy",
                json!([-21.6, 1.4, 4]),
                Value::from(round_n(FRAC_PI_2, 4)),
                wb,
            ));
            let mut pk = Map::new();
            pk.insert("perk".into(), Value::from("iron_hide"));
            pk.insert("requires_power".into(), Value::from(false));
            objs.push(make_ent_v(
                "perk",
                json!([18, 0, -18]),
                Value::from(round_n(-FRAC_PI_4, 4)),
                pk,
            ));
            let mut lt = Map::new();
            lt.insert("intensity".into(), Value::from(14.0));
            lt.insert("range".into(), Value::from(40.0));
            objs.push(make_ent_v("light", json!([0, 8, 0]), json!(0), lt));
            let t = if theme.is_empty() {
                "barrel crate car"
            } else {
                &theme
            };
            for prop in pick_props(catalog.as_ref(), t, &mut rng, 6) {
                #[allow(clippy::approx_constant)]
                let rot_y = round_n(rng.uniform(0.0, 6.283), 3);
                objs.push(json!({
                    "id": uid("o"),
                    "type": "asset",
                    "asset_id": prop["id"],
                    "name": prop["name"],
                    "glb": prop["glb"],
                    "pos": [round_n(rng.uniform(-16.0, 16.0), 2), 0.0, round_n(rng.uniform(-16.0, 16.0), 2)],
                    "rot": [0, rot_y, 0],
                    "scale": [1, 1, 1],
                    "fit_height": 0.0,
                    "solid": true,
                    "zone": "start",
                }));
            }
            if let Some(zom) = best_model(catalog.as_ref(), "enemy", &["zombie"]) {
                let url = zom
                    .get("animated_glb")
                    .and_then(|v| v.as_str())
                    .filter(|s| !s.is_empty())
                    .or_else(|| zom.get("glb").and_then(|v| v.as_str()))
                    .unwrap_or("");
                l["enemies"][0]["model_glb"] = Value::from(url);
            }
            l
        }
        "explore" => {
            let mut l = blank_level(name.clone(), "explore".to_string())?;
            l["description"] = Value::from("Walkaround showcase");
            if let Some(st) = l["settings"].as_object_mut() {
                st.insert("sky_top".into(), Value::from("#5b8bd6"));
                st.insert("sky_bottom".into(), Value::from("#cfe0f5"));
                st.insert("fog_color".into(), Value::from("#b8c8dc"));
                st.insert("fog_density".into(), Value::from(0.008));
                st.insert("ambient".into(), Value::from(0.6));
                st.insert("sun_color".into(), Value::from("#fff4e0"));
                st.insert("sun_intensity".into(), Value::from(1.6));
                st.insert("ground_color".into(), Value::from("#5f7a45"));
            }
            let objs = l["objects"]
                .as_array_mut()
                .ok_or_else(|| "RuntimeError: objects".to_string())?;
            objs.push(make_ent_v(
                "player_spawn",
                json!([0, 0, 8]),
                Value::from(round_n(PI, 4)),
                Map::new(),
            ));
            let models = catalog
                .as_ref()
                .and_then(|c| c.get("models"))
                .and_then(|v| v.as_array())
                .map(|a| &a[..a.len().min(16)])
                .unwrap_or(&[]);
            let denom = models.len().max(1) as f64;
            for (i, m) in models.iter().enumerate() {
                let ang = (i as f64) / denom * TAU;
                objs.push(json!({
                    "id": uid("o"),
                    "type": "asset",
                    "asset_id": m["id"],
                    "name": m["name"],
                    "glb": m["glb"],
                    "pos": [round_n(ang.sin() * 14.0, 2), 0.0, round_n(ang.cos() * 14.0, 2)],
                    "rot": [0, round_n(ang + PI, 3), 0],
                    "scale": [1, 1, 1],
                    "fit_height": 0.0,
                    "solid": true,
                    "zone": "start",
                }));
            }
            l
        }
        _ => {
            let mut l = blank_level(name.clone(), "zombies".to_string())?;
            if let Some(objs) = l["objects"].as_array_mut() {
                objs.push(make_ent_v(
                    "player_spawn",
                    json!([0, 0, 0]),
                    json!(0),
                    Map::new(),
                ));
            }
            l
        }
    };
    lv["name"] = Value::from(name);
    normalize_level(lv)
}

fn collect_urls(lv: &Value) -> Vec<String> {
    let mut set = BTreeSet::new();
    fn walk(v: &Value, set: &mut BTreeSet<String>) {
        match v {
            Value::Object(m) => {
                for x in m.values() {
                    walk(x, set);
                }
            }
            Value::Array(a) => {
                for x in a {
                    walk(x, set);
                }
            }
            Value::String(s)
                if s.starts_with("/output/") || s.starts_with("/api/levels/source-file/") =>
            {
                set.insert(s.clone());
            }
            _ => {}
        }
    }
    walk(lv, &mut set);
    set.into_iter().collect()
}

fn parse_source_url(url: &str) -> Option<(i64, &str)> {
    let rest = url.strip_prefix("/api/levels/source-file/")?;
    let (idx_str, rel) = rest.split_once('/')?;
    if rel.is_empty() || !idx_str.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let idx: i64 = idx_str.parse().ok()?;
    Some((idx, rel))
}

/// Port of `resolve_asset_url` (`generators/level_studio.py:836`).
pub fn resolve_asset_url(url: String, output_dir: PathBuf) -> Result<Option<PathBuf>, String> {
    if let Some(rel) = url.strip_prefix("/output/") {
        let out_root = canonical_path(&output_dir);
        let p = canonical_path(&output_dir.join(rel));
        if p.is_file() && p.starts_with(&out_root) && p != out_root {
            return Ok(Some(p));
        }
        return Ok(None);
    }
    if let Some((idx, rel)) = parse_source_url(&url) {
        return Ok(resolve_source_file(idx, rel.to_string()).ok());
    }
    Ok(None)
}

fn sanitize_export_fn(tag: &str) -> String {
    let mut out = String::new();
    let mut in_bad = false;
    for ch in tag.chars() {
        if ch.is_ascii_alphanumeric() || matches!(ch, '_' | '.' | '-') {
            out.push(ch);
            in_bad = false;
        } else if !in_bad {
            out.push('_');
            in_bad = true;
        }
    }
    let chars: Vec<char> = out.chars().collect();
    if chars.len() > 120 {
        chars[chars.len() - 120..].iter().collect()
    } else {
        out
    }
}

fn rewrite_urls(v: &Value, mapping: &HashMap<String, String>) -> Value {
    match v {
        Value::Object(m) => {
            let mut out = Map::new();
            for (k, x) in m {
                out.insert(k.clone(), rewrite_urls(x, mapping));
            }
            Value::Object(out)
        }
        Value::Array(a) => Value::Array(a.iter().map(|x| rewrite_urls(x, mapping)).collect()),
        Value::String(s) => match mapping.get(s) {
            Some(rep) => Value::String(rep.clone()),
            None => Value::String(s.clone()),
        },
        _ => v.clone(),
    }
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> Result<(), String> {
    fs::create_dir_all(dst).map_err(|e| format!("OSError: {e}"))?;
    for entry in fs::read_dir(src).map_err(|e| format!("OSError: {e}"))? {
        let entry = entry.map_err(|e| format!("OSError: {e}"))?;
        let sp = entry.path();
        let dp = dst.join(entry.file_name());
        if sp.is_dir() {
            copy_dir_recursive(&sp, &dp)?;
        } else {
            fs::copy(&sp, &dp).map_err(|e| format!("OSError: {e}"))?;
        }
    }
    Ok(())
}

const PLAY_SERVER: &str = r#""""Serve this folder and open the game (browsers block ES modules from file://).
Usage: python play_server.py [port] [--no-browser]"""
import http.server, socketserver, webbrowser, os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
args = [a for a in sys.argv[1:] if not a.startswith("--")]
port = int(args[0]) if args else 8900


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".glb": "model/gltf-binary", ".json": "application/json", ".wav": "audio/wav"}

    def log_message(self, *a):
        pass


httpd = None
for p in range(port, port + 20):
    try:
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", p), Handler)
        break
    except OSError:
        continue
if httpd is None:
    sys.exit("No free port found")
url = f"http://127.0.0.1:{p}/index.html"
print("Playing at", url, "- close this window to stop.", flush=True)
if "--no-browser" not in sys.argv:
    webbrowser.open(url)
httpd.serve_forever()
"#;

const MAP_README: &str = r#"# CodeForge maps for this game

Made with the CodeForge Map Maker ("Export to my game"). Each map is in maps/<name>/: map.json plus
copies of the models, textures and sounds it uses (assets/). Re-exporting a map replaces its folder.

Load one in a three.js game (r160 or newer):

1. Add three-mesh-bvh to the page's import map, next to "three":
     "three-mesh-bvh": "./codeforge/vendor/three-mesh-bvh/build/index.module.js"
2. In the game code:
     import { loadCodeForgeMap } from './codeforge/cf_map.js';
     const map = await loadCodeForgeMap('./codeforge/maps/<name>/map.json', { scene });

`map` gives you the spawn point, groundAt() for floors/stairs, collide() for walls, nav.steer() for
enemy path finding (climbs stairs), the zombie windows, the buyable doors and the machines. The
comment at the top of cf_map.js shows the per-frame calls. The game keeps its own rules and HUD.
"#;

/// Port of `export_level` (`generators/level_studio.py:849`).
pub fn export_level(
    name: String,
    dest_folder: String,
    output_dir: PathBuf,
) -> Result<Value, String> {
    let lv = load_level(name)?;
    let issues: Vec<Value> = validate_level(lv.clone())?
        .into_iter()
        .filter(|i| i.get("level").and_then(|v| v.as_str()) == Some("error"))
        .collect();
    let lv_name = lv["name"].as_str().unwrap_or("level");
    let dest = canonical_path(Path::new(&dest_folder));
    let game_dir = if dest.file_name().and_then(|n| n.to_str()) == Some(lv_name) {
        dest
    } else {
        dest.join(lv_name)
    };
    fs::create_dir_all(game_dir.join("assets")).map_err(|e| format!("OSError: {e}"))?;
    fs::create_dir_all(game_dir.join("engine")).map_err(|e| format!("OSError: {e}"))?;
    let mut mapping = HashMap::new();
    let mut missing = Vec::new();
    for url in collect_urls(&lv) {
        let Some(src) = resolve_asset_url(url.clone(), output_dir.clone())? else {
            missing.push(url);
            continue;
        };
        let tag = if url.starts_with("/output/") {
            format!(
                "{}_{}",
                src.parent()
                    .and_then(|p| p.file_name())
                    .and_then(|n| n.to_str())
                    .unwrap_or(""),
                src.file_name().and_then(|n| n.to_str()).unwrap_or("")
            )
        } else if let Some((idx, rel)) = parse_source_url(&url) {
            format!("src{idx}_{rel}")
        } else {
            src.file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("")
                .to_string()
        };
        let fn_name = sanitize_export_fn(&tag);
        fs::copy(&src, game_dir.join("assets").join(&fn_name))
            .map_err(|e| format!("OSError: {e}"))?;
        mapping.insert(url, format!("assets/{fn_name}"));
    }
    let out = rewrite_urls(&lv, &mapping);
    write_text_crlf(&game_dir.join("level.json"), &json_pretty_1(&out))?;
    let wd = web_dir();
    fs::copy(
        wd.join("js").join("engine").join("cf_runtime.js"),
        game_dir.join("engine").join("cf_runtime.js"),
    )
    .map_err(|e| format!("OSError: {e}"))?;
    let vendor_dst = game_dir.join("engine").join("vendor");
    if vendor_dst.exists() {
        fs::remove_dir_all(&vendor_dst).map_err(|e| format!("OSError: {e}"))?;
    }
    copy_dir_recursive(&wd.join("vendor"), &vendor_dst)?;
    let title = lv
        .get("description")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .unwrap_or(lv_name)
        .replace(['<', '>'], "");
    let html = format!(
        r#"<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>{lv_name} - CodeForge</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>html,body{{margin:0;height:100%;background:#000;overflow:hidden;font-family:system-ui,sans-serif}}#game{{position:fixed;inset:0}}</style>
<script type="importmap">{{"imports":{{"three":"./engine/vendor/three/build/three.module.js","three/addons/":"./engine/vendor/three/examples/jsm/","three-mesh-bvh":"./engine/vendor/three-mesh-bvh/build/index.module.js"}}}}</script>
</head><body><div id="game"></div>
<script type="module">
import {{ startGame }} from './engine/cf_runtime.js';
const level = await (await fetch('./level.json')).json();
startGame(document.getElementById('game'), level, {{ standalone: true }});
</script></body></html>
"#
    );
    write_text_crlf(&game_dir.join("index.html"), &html)?;
    write_text_crlf(&game_dir.join("play_server.py"), PLAY_SERVER)?;
    write_text_crlf(
        &game_dir.join("PLAY.bat"),
        "@echo off\ncd /d \"%~dp0\"\npython play_server.py\npause\n",
    )?;
    Ok(json!({
        "ok": true,
        "folder": strip_unc(&game_dir),
        "copied": mapping.len(),
        "missing": missing,
        "errors": issues,
        "play": strip_unc(&game_dir.join("PLAY.bat")),
        "title": title,
    }))
}

/// Port of `export_map_for_game` (`generators/level_studio.py:913`).
pub fn export_map_for_game(
    name: String,
    game_folder: String,
    output_dir: PathBuf,
) -> Result<Value, String> {
    let lv = load_level(name)?;
    let issues: Vec<Value> = validate_level(lv.clone())?
        .into_iter()
        .filter(|i| i.get("level").and_then(|v| v.as_str()) == Some("error"))
        .collect();
    let lv_name = lv["name"].as_str().unwrap_or("level");
    let game = canonical_path(Path::new(&game_folder));
    if !game.is_dir() {
        return Err(format!(
            "FileNotFoundError: game folder not found: {}",
            strip_unc(&game)
        ));
    }
    let cf = game.join("codeforge");
    let map_dir = cf.join("maps").join(lv_name);
    if map_dir.exists() {
        fs::remove_dir_all(&map_dir).map_err(|e| format!("OSError: {e}"))?;
    }
    fs::create_dir_all(map_dir.join("assets")).map_err(|e| format!("OSError: {e}"))?;
    let mut mapping = HashMap::new();
    let mut missing = Vec::new();
    for url in collect_urls(&lv) {
        let Some(src) = resolve_asset_url(url.clone(), output_dir.clone())? else {
            missing.push(url);
            continue;
        };
        let tag = if url.starts_with("/output/") {
            format!(
                "{}_{}",
                src.parent()
                    .and_then(|p| p.file_name())
                    .and_then(|n| n.to_str())
                    .unwrap_or(""),
                src.file_name().and_then(|n| n.to_str()).unwrap_or("")
            )
        } else if let Some((idx, rel)) = parse_source_url(&url) {
            format!("src{idx}_{rel}")
        } else {
            src.file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("")
                .to_string()
        };
        let fn_name = sanitize_export_fn(&tag);
        fs::copy(&src, map_dir.join("assets").join(&fn_name))
            .map_err(|e| format!("OSError: {e}"))?;
        mapping.insert(url, format!("assets/{fn_name}"));
    }
    let mut out = rewrite_urls(&lv, &mapping);
    out["format"] = Value::from("codeforge-map/1");
    write_text_crlf(&map_dir.join("map.json"), &json_pretty_1(&out))?;
    let wd = web_dir();
    for fn_name in ["cf_runtime.js", "cf_map.js"] {
        fs::copy(wd.join("js").join("engine").join(fn_name), cf.join(fn_name))
            .map_err(|e| format!("OSError: {e}"))?;
    }
    let bvh = cf.join("vendor").join("three-mesh-bvh");
    if bvh.exists() {
        fs::remove_dir_all(&bvh).map_err(|e| format!("OSError: {e}"))?;
    }
    copy_dir_recursive(&wd.join("vendor").join("three-mesh-bvh"), &bvh)?;
    write_text_crlf(&cf.join("README.md"), MAP_README)?;
    Ok(json!({
        "ok": true,
        "folder": strip_unc(&map_dir),
        "map_url": format!("./codeforge/maps/{lv_name}/map.json"),
        "copied": mapping.len(),
        "missing": missing,
        "errors": issues,
    }))
}
