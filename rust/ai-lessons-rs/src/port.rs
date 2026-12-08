//! The Rust port of `generators/ai_lessons.py`.

#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

use chrono::Local;
use regex::Regex;
use serde_json::{Map, Value};

const MAX_CHARS_PER_TASK: usize = 520;

const TASK_CATEGORIES: [(&str, &[&str]); 7] = [
    ("model_3d", &["model_3d"]),
    ("sprite_2d", &["sprite_2d", "layered_2d"]),
    ("texture_2d", &["texture_2d"]),
    ("audio_sfx", &["audio_sfx"]),
    ("animation", &["animation_3d", "animation_2d"]),
    ("copilot", &["copilot_action"]),
    ("map", &["map_copilot"]),
];

const RULES: [(&str, &str); 31] = [
    (
        r"build_ps2_weapon already builds the barrel",
        "After build_ps2_weapon(...) never add_part a barrel, receiver, stock, grip, pump, trigger or magazine: the gun already has them. Only attach_to_socket extras (optics, lights, suppressors).",
    ),
    (
        r"No zombie window is in a zone that is open at the start",
        "Every start zone needs a zombie window in a ground-floor outside wall: add_window on a start room's outside wall (or a zombie_spawner in the middle of an empty window there).",
    ),
    (
        r"is in a wall between two rooms",
        "Zombie windows only go in OUTSIDE walls and must face into the room; give x, z on the wall line and let the tool turn it.",
    ),
    (
        r"already a window or door opening in that wall",
        "A window already stands there: put a zombie_spawner in its middle instead of cutting another window, or pick an offset 1.5 m away.",
    ),
    (
        r"No texture matches",
        "Use only texture words from the library list in the prompt; if none fits, leave texture empty and give a colour.",
    ),
    (
        r"has no window in the wall",
        "A zombie window must stand in the middle of a real window (add_window makes the sill, lintel and spawner together). When you delete or move a window, delete its zombie_spawner too.",
    ),
    (
        r"arrive in mid-air",
        "Zombie windows go on the ground floor. An upper-floor window drops zombies into thin air unless a roof or balcony is right outside it.",
    ),
    (
        r"hangs in the air: there is no solid wall behind",
        "Wall weapons and power switches go on a full wall piece, never in a window or door opening: check the wall at that spot first.",
    ),
    (
        r"Slit in the wall",
        "Leave no thin slits between wall pieces. To close a removed window, delete the zombie_spawner (the tool fills the whole hole) instead of adding pillars.",
    ),
    (
        r"Opening in an upper-floor wall",
        "Upper-floor rooms keep their outer walls closed: no door or gap in an upper room's outside wall, it drops the player out of the map.",
    ),
    (
        r"Two walls overlap",
        "Never build a wall on top of another wall: one wall per line, cut openings into it instead.",
    ),
    (
        r"Gap in the (outer )?walls",
        "Every room must be closed: read the Gap in the walls message, then close that spot with a wall or put a door in it.",
    ),
    (
        r"inside a wall|overlaps|is blocked",
        "Keep machines, crates and props 0.8 m from walls and 1.5 m from each other; never inside a wall or another object.",
    ),
    (
        r"missing required field\(s\): (\w+)",
        "Put every field INSIDE \"args\": {\"action\": ..., \"args\": {\"{1}\": ...}}. The `{1}` field was missing.",
    ),
    (
        r"Rejected unknown action: '([^']*)'",
        "`{1}` is not a Studio action. Use only: generate_asset, refine_asset, auto_rig_asset, animate_asset, animate_pack, generate_lods, generate_physics, render_8dir, vision_critique, export_asset, switch_tab, select_asset.",
    ),
    (
        r"claimed work but sent no <studio_action>",
        "Saying you made or fixed something changes nothing: send the <studio_action> block in the same reply, or say you have not done it.",
    ),
    (
        r"No asset is currently selected",
        "Use \"$LAST\" right after generate_asset, \"$CURRENT\" only when the user has an asset selected.",
    ),
    (
        r"NameError: name '([^']+)' is not defined",
        "`{1}` does not exist. Only use the documented builders/helpers (build_ps2_*, add_part, attach_to_socket, make_handcrafted_material) and define every variable before use.",
    ),
    (
        r"unexpected keyword argument '([^']+)'",
        "A call used a keyword `{1}` that the function does not take: copy parameter names exactly from the skill docs.",
    ),
    (
        r"missing \d+ required positional argument[s]?: '?([^'\n]+)'?",
        "A call left out the required argument {1}: pass every required argument.",
    ),
    (
        r"cannot unpack non-iterable|too many values to unpack|not enough values to unpack",
        "Builders return a pair: `obj, vspec = build_ps2_weapon(...)`. Unpack exactly two values.",
    ),
    (
        r"'NoneType' object has no attribute '([^']+)'",
        "Something returned None before `.{1}` was used: check builder return values and look objects up safely.",
    ),
    (
        r"has no attribute '([^']+)'",
        "`.{1}` is not a real attribute here: use only bpy/helper attributes shown in the skill docs.",
    ),
    (
        r#"key "([^"]+)" not found|KeyError: '([^']+)'"#,
        "Lookup by name `{1}{2}` failed: find shader nodes by type (n.type == 'BSDF_PRINCIPLED') and check keys exist.",
    ),
    (
        r"SyntaxError|was never closed|unterminated string|invalid syntax|unexpected indent|IndentationError",
        "Return plain valid Python only: close every ( [ { and quote, consistent 4-space indents, no markdown fences or prose inside the code.",
    ),
    (
        r"QA:.*scale",
        "Build at real-world scale in metres: pistol ~0.2, rifle ~1.0, human 1.8, car 4.4 long, house 6-8 wide.",
    ),
    (
        r"QA:.*empty mesh",
        "The code built no geometry: make sure parts are created and joined into the returned object.",
    ),
    (
        r"[Cc]olou?r (check|match)",
        "Use the colours named in the prompt for the main material, not a default grey.",
    ),
    (
        r"Expecting|JSONDecodeError|no usable tracks|Extra data",
        "Answer with ONE compact JSON object {\"tracks\": {bone: [{\"t\": s, \"rot\": [x,y,z]}]}} using only the listed bone names, nothing before or after it.",
    ),
    (
        r"Unknown socket '([^']+)'|attach_to_socket\('([^']+)'\) failed",
        "Socket `{1}{2}` does not exist on this asset: props, vehicles and buildings have only top, base, front, back, left, right, center; characters/weapons use the socket names listed in the docs.",
    ),
    (
        r"Cut off|cut off at the length limit",
        "Keep the script short (about 35 lines): one build_ps2_* builder plus a few add_part details.",
    ),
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

fn lesson_for(err: &str) -> String {
    for (pat, tpl) in RULES {
        if let Ok(re) = Regex::new(pat)
            && let Some(caps) = re.captures(err)
        {
            let g1 = caps.get(1).map_or("", |m| m.as_str());
            let g2 = caps.get(2).map_or("", |m| m.as_str());
            return tpl.replace("{1}", g1).replace("{2}", g2);
        }
    }
    if let Ok(re_to) = Regex::new(r"timed out|Cannot reach AI")
        && re_to.is_match(err)
    {
        return "Keep answers short (under ~120 lines) so they finish before the time limit."
            .to_string();
    }
    let first: String = err
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(110)
        .collect();
    if first.is_empty() {
        return String::new();
    }
    if let Ok(re_bare) =
        Regex::new(r"(?i)^(PS2 )?Blender (pipeline|build) failed[.:]?( no Python error printed)?$")
        && re_bare.is_match(&first)
    {
        return String::new();
    }
    format!("Avoid this recurring error: {first}")
}

fn list_failures(limit: i64) -> Vec<Value> {
    let p = state_dir().join("ai_failures.jsonl");
    let Ok(raw) = fs::read_to_string(&p) else {
        return Vec::new();
    };
    let lines: Vec<&str> = raw.lines().collect();
    let lim = limit.max(0) as usize;
    let start = lines.len().saturating_sub(lim);
    lines[start..]
        .iter()
        .filter_map(|ln| serde_json::from_str::<Value>(ln).ok())
        .collect()
}

/// Port of `distill_lessons` (`generators/ai_lessons.py:120`).
pub fn distill_lessons(min_count: i64, window: i64) -> Result<Value, String> {
    let fails = list_failures(window);
    let mut task_order: Vec<&str> = Vec::new();
    let mut per_task: HashMap<&str, (Vec<String>, HashMap<String, i64>)> = HashMap::new();
    for f in fails {
        let cat = f.get("category").and_then(|v| v.as_str()).unwrap_or("");
        let task = TASK_CATEGORIES
            .iter()
            .find(|(_, cats)| cats.contains(&cat))
            .map(|(t, _)| *t);
        let Some(task) = task else { continue };
        let err = f.get("error").and_then(|v| v.as_str()).unwrap_or("");
        let l = lesson_for(err);
        if !per_task.contains_key(task) {
            task_order.push(task);
        }
        let (order, counts) = per_task.entry(task).or_default();
        if !counts.contains_key(&l) {
            order.push(l.clone());
        }
        *counts.entry(l).or_insert(0) += 1;
    }
    let mut out = Map::new();
    for t in task_order {
        if let Some((order, counts)) = per_task.get(t) {
            let mut pairs: Vec<(&String, i64)> = order
                .iter()
                .filter_map(|l| counts.get(l).map(|&c| (l, c)))
                .collect();
            pairs.sort_by_key(|a| std::cmp::Reverse(a.1));
            let kept: Vec<Value> = pairs
                .into_iter()
                .filter(|(l, n)| *n >= min_count && !l.is_empty())
                .map(|(l, _)| Value::from(l.clone()))
                .collect();
            out.insert(t.to_string(), Value::Array(kept));
        }
    }
    Ok(Value::Object(out))
}

/// Port of `write_lessons` (`generators/ai_lessons.py:133`).
pub fn write_lessons(min_count: i64) -> Result<Value, String> {
    let lessons = distill_lessons(min_count, 400)?;
    let mut lines = vec![
        "# Auto lessons (generated from the local model's recent failures; rewritten by distill)"
            .to_string(),
        format!("_updated {}_", Local::now().format("%Y-%m-%d %H:%M")),
        String::new(),
    ];
    if let Some(m) = lessons.as_object() {
        for (task, arr) in m {
            let Some(ls) = arr.as_array() else { continue };
            if ls.is_empty() {
                continue;
            }
            lines.push(format!("## {task}"));
            let mut used = 0usize;
            for l in ls {
                let s = l.as_str().unwrap_or("");
                if used + s.len() > MAX_CHARS_PER_TASK {
                    break;
                }
                lines.push(format!("- {s}"));
                used += s.len() + 3;
            }
            lines.push(String::new());
        }
    }
    let p = state_dir().join("auto_lessons.md");
    if let Some(par) = p.parent() {
        let _ = fs::create_dir_all(par);
    }
    let body = format!("{}\n", lines.join("\n"));
    let body = if cfg!(windows) {
        body.replace("\r\n", "\n").replace('\n', "\r\n")
    } else {
        body
    };
    fs::write(&p, body.as_bytes()).map_err(|e| format!("OSError: {e}"))?;
    Ok(lessons)
}

/// Port of `lessons_for_task` (`generators/ai_lessons.py:153`).
pub fn lessons_for_task(task: String) -> Result<String, String> {
    let p = state_dir().join("auto_lessons.md");
    if !p.exists() {
        return Ok(String::new());
    }
    let raw = fs::read(&p).map_err(|e| format!("OSError: {e}"))?;
    let txt = String::from_utf8_lossy(&raw).replace("\r\n", "\n");
    let header = format!("## {task}");
    let mut in_sec = false;
    let mut buf = Vec::new();
    for ln in txt.lines() {
        if in_sec {
            if ln.starts_with("## ") {
                break;
            }
            buf.push(ln);
        } else if ln == header {
            in_sec = true;
        }
    }
    let body = buf.join("\n");
    let trimmed = body.trim();
    if trimmed.is_empty() {
        return Ok(String::new());
    }
    let capped: String = trimmed.chars().take(MAX_CHARS_PER_TASK).collect();
    Ok(format!(
        "### Recent mistakes to avoid (auto lessons)\n{capped}\n"
    ))
}
