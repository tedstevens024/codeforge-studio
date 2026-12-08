//! The Rust port of `generators/recipe_dsl.py`.

#![forbid(unsafe_code)]

use std::fs;
use std::path::PathBuf;

use serde_json::{Map, Value, json};

const CURRENT_RECIPE_VERSION: i64 = 2;

fn py_repr(v: &Value) -> String {
    match v {
        Value::Null => "None".to_string(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(n) => n.to_string(),
        Value::String(s) => {
            let mut out = String::with_capacity(s.len() + 2);
            let quote = if s.contains('\'') && !s.contains('"') {
                '"'
            } else {
                '\''
            };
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
                    c if c.is_control() => out.push_str(&format!("\\x{:02x}", c as u32)),
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        Value::Array(a) => {
            let parts: Vec<String> = a.iter().map(py_repr).collect();
            format!("[{}]", parts.join(", "))
        }
        Value::Object(m) => {
            let parts: Vec<String> = m
                .iter()
                .map(|(k, val)| format!("{}: {}", py_repr(&Value::String(k.clone())), py_repr(val)))
                .collect();
            format!("{{{}}}", parts.join(", "))
        }
    }
}

fn py_type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) if n.is_i64() || n.is_u64() => "int",
        Value::Number(_) => "float",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}

fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        _ => py_repr(v),
    }
}

/// Port of `migrate_recipe` (`generators/recipe_dsl.py:12`).
pub fn migrate_recipe(data: Value) -> Result<Value, String> {
    let Some(mut out) = data.as_object().cloned() else {
        return Err("TypeError: recipe must be a mapping".to_string());
    };
    let fmt = out.get("format").map(py_str).unwrap_or_default();
    let default_ver = if fmt == "codeforge-recipe-v1" {
        1
    } else {
        CURRENT_RECIPE_VERSION
    };
    let ver = match out.get("version") {
        None => default_ver,
        Some(Value::Number(n)) => n
            .as_i64()
            .or_else(|| n.as_f64().map(|f| f as i64))
            .ok_or_else(|| "ValueError: invalid version".to_string())?,
        Some(Value::Bool(b)) => i64::from(*b),
        Some(Value::String(s)) => s
            .trim()
            .parse::<i64>()
            .map_err(|_| format!("ValueError: invalid literal for int() with base 10: {s:?}"))?,
        Some(_) => return Err("TypeError: int() argument must be a string or a number".to_string()),
    };
    if ver < 2 {
        out.insert("format".into(), Value::from("codeforge-recipe-v2"));
        out.insert("version".into(), Value::from(2));
        out.entry("style_bible".to_string()).or_insert(Value::Null);
        out.entry("physics".to_string()).or_insert(Value::Null);
        out.entry("animations".to_string())
            .or_insert_with(|| json!([]));
        let mut spec = match out.get("spec") {
            Some(Value::Object(m)) => m.clone(),
            None | Some(Value::Null) => Map::new(),
            Some(_) => return Err("TypeError: spec must be a mapping".to_string()),
        };
        spec.entry("seed".to_string())
            .or_insert_with(|| Value::from(0));
        spec.entry("resolution".to_string())
            .or_insert_with(|| Value::from(512));
        spec.entry("category".to_string())
            .or_insert_with(|| Value::from("model_3d"));
        spec.entry("prompt".to_string())
            .or_insert_with(|| Value::from("asset"));
        out.insert("spec".into(), Value::Object(spec));
    }
    Ok(Value::Object(out))
}

fn is_py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(i64::from(*b)), // In Python, isinstance(True, int) is True
        Value::Number(n) => n.as_i64(),
        _ => None,
    }
}

/// Port of `validate_recipe` (`generators/recipe_dsl.py:32`).
pub fn validate_recipe(data: Value) -> Result<(bool, Vec<String>), String> {
    let mut errors = Vec::new();
    let Some(obj) = data.as_object() else {
        return Ok((
            false,
            vec!["$: recipe root must be a JSON object".to_string()],
        ));
    };

    let fmt = obj.get("format").unwrap_or(&Value::Null);
    if !matches!(
        fmt.as_str(),
        Some("codeforge-recipe-v1" | "codeforge-recipe-v2")
    ) {
        errors.push(format!(
            "$.format: unsupported format {} (expected 'codeforge-recipe-v1' or 'codeforge-recipe-v2')",
            py_repr(fmt)
        ));
    }

    match obj.get("spec").and_then(|v| v.as_object()) {
        None => errors.push("$.spec: must be an object".to_string()),
        Some(spec) => {
            let prompt_ok = spec
                .get("prompt")
                .and_then(|v| v.as_str())
                .is_some_and(|s| !s.trim().is_empty());
            if !prompt_ok {
                errors.push("$.spec.prompt: must be a non-empty string".to_string());
            }
            let cat = spec.get("category").unwrap_or(&Value::Null);
            let cat_ok = cat.is_null()
                || matches!(
                    cat.as_str(),
                    Some("model_3d" | "sprite_2d" | "texture_2d" | "audio_sfx" | "auto")
                );
            if !cat_ok {
                errors.push(format!(
                    "$.spec.category: invalid category {}",
                    py_repr(cat)
                ));
            }
            if let Some(res) = spec.get("resolution")
                && !res.is_null()
            {
                let ok = is_py_int(res).is_some_and(|n| (32..=4096).contains(&n));
                if !ok {
                    errors.push(format!(
                        "$.spec.resolution: must be integer in [32, 4096], got {}",
                        py_repr(res)
                    ));
                }
            }
            if let Some(seed) = spec.get("seed")
                && !seed.is_null()
                && is_py_int(seed).is_none()
            {
                errors.push(format!(
                    "$.spec.seed: must be integer, got {}",
                    py_type_name(seed)
                ));
            }
        }
    }

    if let Some(anims) = obj.get("animations")
        && !anims.is_null()
        && !anims.is_array()
    {
        errors.push("$.animations: must be a list".to_string());
    }

    Ok((errors.is_empty(), errors))
}

/// Port of `validate_recipe_file` (`generators/recipe_dsl.py:65`).
pub fn validate_recipe_file(path: PathBuf) -> Result<(bool, Vec<String>), String> {
    let raw = fs::read_to_string(&path).map_err(|e| format!("FileNotFoundError: {e}"))?;
    let data: Value = serde_json::from_str(&raw).map_err(|e| format!("JSONDecodeError: {e}"))?;
    validate_recipe(data)
}
