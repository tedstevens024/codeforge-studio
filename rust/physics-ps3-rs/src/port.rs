//! The Rust port of `generators/physics_ps3.py`: PS3-style rigid-body / ragdoll profiles.

#![forbid(unsafe_code)]

use codeforge_web::nd::{bridge_float, py_round_nd};
use serde_json::{Value, json};

fn presets(kind: &str) -> Value {
    match kind {
        "barrel" => json!({
            "body_type": "dynamic_explosive",
            "mass_kg": 42.0,
            "restitution": 0.25,
            "friction": 0.58,
            "linear_damping": 0.14,
            "angular_damping": 0.25,
            "fracture_hp": 35,
            "explosion_radius": 7.0,
        }),
        "vehicle" => json!({
            "body_type": "articulated_vehicle",
            "mass_kg": 2400.0,
            "restitution": 0.12,
            "friction": 0.85,
            "suspension_stiffness": 38.0,
            "wheel_nodes": ["Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"],
        }),
        "humanoid_ragdoll" => json!({
            "body_type": "ragdoll_humanoid",
            "mass_kg": 82.0,
            "restitution": 0.22,
            "friction": 0.72,
            "knockback_scale": 1.15,
            "joints": {
                "hips": {"twist_deg": [-25, 25], "swing_deg": 35},
                "spine": {"twist_deg": [-30, 30], "swing_deg": 40},
                "head": {"twist_deg": [-55, 55], "swing_deg": 45},
                "arm_l": {"twist_deg": [-70, 70], "swing_deg": 95},
                "arm_r": {"twist_deg": [-70, 70], "swing_deg": 95},
                "leg_l": {"twist_deg": [-25, 25], "swing_deg": 80},
                "leg_r": {"twist_deg": [-25, 25], "swing_deg": 80},
            },
        }),
        _ => json!({
            "body_type": "dynamic_destructible",
            "mass_kg": 28.0,
            "restitution": 0.32,
            "friction": 0.65,
            "linear_damping": 0.12,
            "angular_damping": 0.22,
            "fracture_hp": 45,
            "debris_count": 7,
        }),
    }
}

/// Python `float(str)`.
fn py_float_str(s: &str) -> Result<f64, String> {
    let bad = || format!("ValueError: could not convert string to float: '{s}'");
    let t = s.trim();
    let cleaned: String = if t.contains('_') {
        let cs: Vec<char> = t.chars().collect();
        for (i, c) in cs.iter().enumerate() {
            if *c == '_' {
                let ok = i > 0
                    && i + 1 < cs.len()
                    && cs[i - 1].is_ascii_digit()
                    && cs[i + 1].is_ascii_digit();
                if !ok {
                    return Err(bad());
                }
            }
        }
        t.replace('_', "")
    } else {
        t.to_string()
    };
    let lower = cleaned.to_ascii_lowercase();
    let body = lower.trim_start_matches(['+', '-']);
    if lower.len() - body.len() > 1 {
        return Err(bad());
    }
    if matches!(body, "inf" | "infinity" | "nan") {
        return cleaned.parse::<f64>().map_err(|_| bad());
    }
    if body.is_empty()
        || !body
            .chars()
            .all(|c| c.is_ascii_digit() || matches!(c, '.' | 'e' | '+' | '-'))
    {
        return Err(bad());
    }
    cleaned.parse::<f64>().map_err(|_| bad())
}

/// Python `float(v)` for a value that crossed the bridge.
fn py_float(v: &Value) -> Result<f64, String> {
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(0.0)),
        Value::Bool(b) => Ok(if *b { 1.0 } else { 0.0 }),
        Value::String(s) => py_float_str(s),
        Value::Object(o) => {
            if let Some(Value::String(n)) = o.get("$num") {
                return Ok(match n.as_str() {
                    "NaN" => f64::NAN,
                    "Infinity" => f64::INFINITY,
                    "-Infinity" => f64::NEG_INFINITY,
                    _ => -0.0,
                });
            }
            if let Some(Value::String(i)) = o.get("$int") {
                let f: f64 = i.parse().unwrap_or(f64::INFINITY);
                if f.is_infinite() {
                    return Err("OverflowError: int too large to convert to float".into());
                }
                return Ok(f);
            }
            Err("TypeError: float() argument must be a string or a real number".into())
        }
        _ => Err("TypeError: float() argument must be a string or a real number".into()),
    }
}

/// What `for v in bounds_size` iterates over.
fn iter_items(v: &Value) -> Result<Vec<Value>, String> {
    match v {
        Value::Array(xs) => Ok(xs.clone()),
        Value::String(s) => Ok(s.chars().map(|c| Value::String(c.to_string())).collect()),
        Value::Object(o) => {
            for key in ["$tuple", "$set"] {
                if let Some(Value::Array(xs)) = o.get(key) {
                    return Ok(xs.clone());
                }
            }
            if let Some(Value::Array(pairs)) = o.get("$dict") {
                return Ok(pairs
                    .iter()
                    .filter_map(|p| p.as_array().and_then(|kv| kv.first().cloned()))
                    .collect());
            }
            if o.contains_key("$num") || o.contains_key("$int") {
                return Err("TypeError: object is not iterable".into());
            }
            if o.contains_key("$bytes") {
                return Ok(o["$bytes"].as_array().cloned().unwrap_or_default());
            }
            Ok(o.keys().map(|k| Value::String(k.clone())).collect())
        }
        _ => Err("TypeError: object is not iterable".into()),
    }
}

fn py_max(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// Port of `build_ps3_physics_profile` (`generators/physics_ps3.py:58`).
pub fn build_ps3_physics_profile(
    kind: String,
    bounds_size: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let mut base = presets(&kind);
    let items = match &bounds_size {
        None => vec![json!(1.0), json!(1.0), json!(1.0)],
        Some(v) => iter_items(v)?,
    };
    let mut vals = Vec::with_capacity(items.len());
    for it in &items {
        vals.push(py_round_nd(py_float(it)?, 3));
    }
    if vals.len() != 3 {
        return Err(if vals.len() > 3 {
            "ValueError: too many values to unpack (expected 3)".into()
        } else {
            format!(
                "ValueError: not enough values to unpack (expected 3, got {})",
                vals.len()
            )
        });
    }
    let (sx, sy, sz) = (vals[0], vals[1], vals[2]);
    let shape = if kind == "crate" || kind == "vehicle" {
        "box"
    } else if kind == "barrel" {
        "cylinder"
    } else {
        "capsule"
    };
    let r = |x: f64| bridge_float(py_round_nd(x, 3));
    base["collider"] = json!({
        "shape": shape,
        "half_extents": [r(sx * 0.5), r(sy * 0.5), r(sz * 0.5)],
        "radius": r(py_max(sx, sz) * 0.5),
    });
    Ok(base)
}

fn os_error(e: &std::io::Error) -> String {
    use std::io::ErrorKind::*;
    let class = match e.kind() {
        NotFound => "FileNotFoundError",
        PermissionDenied | IsADirectory => "PermissionError",
        _ => "OSError",
    };
    format!("{class}: {e}")
}

/// Port of `save_ps3_physics_json` (`generators/physics_ps3.py:68`).
pub fn save_ps3_physics_json(
    kind: String,
    out_path: std::path::PathBuf,
    bounds_size: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let prof = build_ps3_physics_profile(kind, bounds_size)?;
    // Path.write_text opens in text mode: "\n" becomes "\r\n" on Windows.
    let text = codeforge_web::pyjson::dumps_indent2_bridge(&prof).replace('\n', "\r\n");
    std::fs::write(&out_path, text).map_err(|e| os_error(&e))?;
    Ok(prof)
}
