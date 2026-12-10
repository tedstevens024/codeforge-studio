//! The Rust port of `generators/style_enforcer.py`: Style Bible palette/art-style enforcement on
//! an `AssetSpec`, and the palette-consistency score of a preview image (Pillow resize through
//! `codeforge_web::pil`, numpy float32 math through `codeforge_web::nd`).

#![forbid(unsafe_code)]

use codeforge_web::nd::{Arr, DType, bridge_float, py_round_nd};
use codeforge_web::pil::{Filter, Img, Mode};
use codeforge_web::pyjson::float_repr;
use codeforge_web::pyval::{dict_get, is_dict, py_iter, py_str, py_strip, py_truthy};
use serde_json::{Value, json};

/// Python `int(s, 16)` for a two-character piece.
fn hex2(s: &str) -> Option<i64> {
    let t = py_strip(s);
    let (neg, body) = match t.strip_prefix('-') {
        Some(b) => (true, b),
        None => (false, t.strip_prefix('+').unwrap_or(t)),
    };
    if body.is_empty() || !body.chars().all(|c| c.is_ascii_hexdigit()) {
        return None;
    }
    let v = i64::from_str_radix(body, 16).ok()?;
    Some(if neg { -v } else { v })
}

/// `_hex_to_rgb`.
fn hex_to_rgb(h: &Value) -> Option<[i64; 3]> {
    let s = if py_truthy(h) {
        py_str(h, true)
    } else {
        String::new()
    };
    let mut s: Vec<char> = py_strip(&s).trim_start_matches('#').chars().collect();
    if s.len() == 3 {
        s = s.iter().flat_map(|c| [*c, *c]).collect();
    }
    if s.len() != 6 {
        return None;
    }
    let part = |i: usize| hex2(&s[i..i + 2].iter().collect::<String>());
    Some([part(0)?, part(2)?, part(4)?])
}

fn attr_err() -> String {
    "AttributeError: object has no attribute 'get'".into()
}

/// `style_bible.get(k)` on a dict, AttributeError otherwise.
fn sb_get<'a>(sb: &'a Value, k: &str) -> Result<Option<&'a Value>, String> {
    if is_dict(sb) {
        Ok(dict_get(sb, k))
    } else {
        Err(attr_err())
    }
}

/// `not style_bible or not style_bible.get("enabled")`; then the palette.
type Enabled<'a> = Option<(&'a Value, Vec<[i64; 3]>)>;

fn enabled_palette(sb: &Option<Value>) -> Result<Enabled<'_>, String> {
    let Some(sb) = sb.as_ref().filter(|s| py_truthy(s)) else {
        return Ok(None);
    };
    if !sb_get(sb, "enabled")?.is_some_and(py_truthy) {
        return Ok(None);
    }
    let pal = sb_get(sb, "palette")?
        .filter(|p| py_truthy(p))
        .cloned()
        .unwrap_or(json!([]));
    Ok(Some((
        sb,
        py_iter(&pal)?.iter().filter_map(hex_to_rgb).collect(),
    )))
}

fn tup(c: [i64; 3]) -> Value {
    json!({"$tuple": c})
}

/// Port of `apply_style_bible_to_spec` (`generators/style_enforcer.py:28`).
pub fn apply_style_bible_to_spec(
    spec: &mut serde_json::Value,
    style_bible: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let Some((sb, palette)) = enabled_palette(&style_bible)? else {
        return Ok(json!({"enforced": false, "palette_rgb": [], "warnings": []}));
    };
    let no_attr = || "AttributeError: object has no attribute".to_string();
    for (i, key) in ["primary_color", "secondary_color", "accent_color"]
        .iter()
        .enumerate()
    {
        if let Some(c) = palette.get(i) {
            let attrs = spec
                .get_mut("attrs")
                .and_then(Value::as_object_mut)
                .ok_or_else(no_attr)?;
            attrs.insert(key.to_string(), tup(*c));
        }
    }
    let art = sb_get(sb, "art_style")?.cloned().unwrap_or(json!(""));
    let art_style = py_str(&art, true).to_lowercase();
    let mut add = |m: &str| -> Result<(), String> {
        let mods = spec
            .get_mut("attrs")
            .and_then(|a| a.get_mut("modifiers"))
            .ok_or_else(no_attr)?;
        let Value::Array(list) = mods else {
            return Err(no_attr());
        };
        if !list.iter().any(|v| v.as_str() == Some(m)) {
            list.push(json!(m));
        }
        Ok(())
    };
    if art_style.contains("pixel") || art_style.contains("retro") {
        add("pixel_art")?;
    }
    if ["gritty", "horror", "dark", "weathered", "ps2"]
        .iter()
        .any(|k| art_style.contains(k))
    {
        add("dirty")?;
    }
    let pal: Vec<Value> = palette.into_iter().map(tup).collect();
    Ok(json!({"enforced": true, "palette_rgb": pal, "art_style": art, "warnings": []}))
}

/// Port of `score_image_against_style_bible` (`generators/style_enforcer.py:52`).
pub fn score_image_against_style_bible(
    image_path: std::path::PathBuf,
    style_bible: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let palette = enabled_palette(&style_bible)?.map(|(_, p)| p);
    let Some(palette) = palette.filter(|_| image_path.exists()) else {
        return Ok(json!({"enforced": false, "score": null, "warnings": []}));
    };
    if palette.is_empty() {
        return Ok(json!({"enforced": true, "score": 100.0, "warnings": []}));
    }
    if image_path.is_dir() {
        return Err("PermissionError: [Errno 13] Permission denied".into());
    }
    let im = Img::open_png(&image_path)?
        .convert(Mode::RGBA)
        .resize(64, 64, Filter::Bicubic);
    let f32_ = |x: f32| x;
    let mut fg: Vec<[f32; 3]> = vec![];
    for p in &im.px {
        if f32::from(p[3]) > 24.0 {
            let c = [f32::from(p[0]), f32::from(p[1]), f32::from(p[2])];
            if f32_((c[0] + c[1]) + c[2]) / 3.0 > 22.0 {
                fg.push(c);
            }
        }
    }
    if fg.is_empty() {
        return Ok(
            json!({"enforced": true, "score": 80.0, "warnings": ["Image mostly dark/transparent"]}),
        );
    }
    let pal: Vec<[f32; 3]> = palette.iter().map(|c| c.map(|v| v as f32)).collect();
    let dists: Vec<f64> = fg
        .iter()
        .map(|c| {
            let d = pal.iter().map(|q| {
                let (a, b, e) = (c[0] - q[0], c[1] - q[1], c[2] - q[2]);
                ((a * a + b * b) + e * e).sqrt()
            });
            f64::from(d.fold(
                f32::INFINITY,
                |m, x| if x < m || m.is_nan() { x } else { m },
            ))
        })
        .collect();
    let n = dists.len();
    let mean = (Arr::from_vec(&dists, DType::F32).sum() as f32 / n as f32) as f64;
    let v = 100.0 * (1.0 - mean / 220.0);
    let v = if v < 100.0 { v } else { 100.0 };
    let score = py_round_nd(if v > 0.0 { v } else { 0.0 }, 1);
    let mut warnings = vec![];
    if score < 55.0 {
        warnings.push(format!(
            "Low palette match ({}%) — consider enabling Style Bible colors or refining material hues.",
            float_repr(score)
        ));
    }
    Ok(json!({"enforced": true, "score": bridge_float(score), "warnings": warnings}))
}
