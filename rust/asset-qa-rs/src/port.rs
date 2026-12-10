//! The Rust port of `generators/asset_qa.py`: game-readiness QA for generated GLBs (scale, pivot,
//! metallic sanity, rig, triangle budget). Embedded PNG textures decode through
//! `codeforge_web::pil`; float32 statistics follow numpy's pairwise sums (`codeforge_web::nd`).

#![forbid(unsafe_code)]

use codeforge_web::nd::{Arr, DType, bridge_float, py_round_nd};
use codeforge_web::pil::{Img, Mode};
use codeforge_web::pyjson::float_repr;
use codeforge_web::pyval::{N, dict_get, is_dict, py_truthy};
use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};

const SIZE_RANGES: &[(&str, f64, f64)] = &[
    ("pistol", 0.12, 0.65),
    ("revolver", 0.15, 0.65),
    ("smg", 0.3, 1.0),
    ("rifle", 0.6, 1.5),
    ("shotgun", 0.6, 1.5),
    ("sniper", 0.8, 1.7),
    ("flamethrower", 0.6, 1.6),
    ("knife", 0.15, 0.9),
    ("sword", 0.6, 1.8),
    ("axe", 0.3, 1.4),
    ("zombie", 1.4, 2.8),
    ("soldier", 1.4, 2.4),
    ("robot", 1.2, 3.5),
    ("quadruped", 0.5, 2.5),
    ("car", 3.0, 12.0),
    ("building", 2.0, 30.0),
    ("tree", 1.5, 15.0),
    ("crate", 0.1, 6.0),
    ("barrel", 0.4, 1.6),
    ("ammo_box", 0.1, 0.9),
    ("medkit_3d", 0.1, 0.9),
    ("turret", 0.4, 3.0),
    ("barricade", 0.5, 5.0),
    ("lamp", 0.2, 8.0),
];
const WEAPONS: &[&str] = &[
    "pistol",
    "revolver",
    "smg",
    "rifle",
    "shotgun",
    "sniper",
    "flamethrower",
    "knife",
    "sword",
    "axe",
];
const CHARACTERS: &[&str] = &["zombie", "soldier", "robot", "quadruped"];

/// `v[key]` for a dict key or a list index, with Python's error classes.
fn at<'a>(v: &'a Value, key: &Value) -> Result<&'a Value, String> {
    match (v, key) {
        (Value::Object(_), Value::String(k)) if is_dict(v) => {
            dict_get(v, k).ok_or_else(|| format!("KeyError: '{k}'"))
        }
        (Value::Object(_), _) if is_dict(v) => Err(format!("KeyError: {key}")),
        (Value::Array(a), k) => {
            let i = match k {
                Value::Bool(b) => i64::from(*b),
                _ => k
                    .as_i64()
                    .ok_or("TypeError: list indices must be integers or slices")?,
            };
            let j = if i < 0 { i + a.len() as i64 } else { i };
            usize::try_from(j)
                .ok()
                .and_then(|j| a.get(j))
                .ok_or_else(|| "IndexError: list index out of range".into())
        }
        _ => Err("TypeError: object is not subscriptable".into()),
    }
}
fn key<'a>(v: &'a Value, k: &str) -> Result<&'a Value, String> {
    at(v, &json!(k))
}
/// `v.get(k, default)` on a dict.
fn get<'a>(v: &'a Value, k: &str) -> Result<Option<&'a Value>, String> {
    if is_dict(v) {
        Ok(dict_get(v, k))
    } else {
        Err("AttributeError: object has no attribute 'get'".into())
    }
}
fn list(v: &Value) -> Result<&Vec<Value>, String> {
    v.as_array()
        .ok_or_else(|| "TypeError: object is not iterable".into())
}
fn num(v: &Value) -> Result<f64, String> {
    N::from_value(v)
        .map(N::f)
        .ok_or_else(|| "ValueError: could not convert to float".into())
}
fn vec3(v: &Value) -> Result<[f64; 3], String> {
    let a = list(v)?;
    if a.len() != 3 {
        return Err("ValueError: operands could not be broadcast together".into());
    }
    Ok([num(&a[0])?, num(&a[1])?, num(&a[2])?])
}

fn read_glb(path: &Path) -> Result<(Vec<u8>, Value, usize), String> {
    let b = std::fs::read(path).map_err(|e| match e.kind() {
        std::io::ErrorKind::NotFound => format!("FileNotFoundError: {e}"),
        _ => format!("PermissionError: {e}"),
    })?;
    if b.len() < 4 || &b[..4] != b"glTF" {
        return Err("ValueError: not a GLB".into());
    }
    if b.len() < 16 {
        return Err("struct.error: unpack requires a buffer of 4 bytes".into());
    }
    let n = u32::from_le_bytes([b[12], b[13], b[14], b[15]]) as usize;
    let end = (20 + n).min(b.len());
    let g: Value = serde_json::from_slice(&b[20.min(end)..end])
        .map_err(|e| format!("json.JSONDecodeError: {e}"))?;
    Ok((b, g, 20 + n + 8))
}

fn world_bounds(g: &Value) -> Result<([f64; 3], [f64; 3]), String> {
    fn walk(
        g: &Value,
        i: &Value,
        t: [f64; 3],
        mn: &mut [f64; 3],
        mx: &mut [f64; 3],
    ) -> Result<(), String> {
        let nd = at(key(g, "nodes")?, i)?;
        let tr = match get(nd, "translation")? {
            Some(v) => vec3(v)?,
            None => [0.0; 3],
        };
        let t2 = [t[0] + tr[0], t[1] + tr[1], t[2] + tr[2]];
        if let Some(m) = dict_get(nd, "mesh") {
            for p in list(key(at(key(g, "meshes")?, m)?, "primitives")?)? {
                let a = at(
                    key(g, "accessors")?,
                    key(key(p, "attributes")?, "POSITION")?,
                )?;
                if let (Some(lo), Some(hi)) = (dict_get(a, "min"), dict_get(a, "max")) {
                    let (lo, hi) = (vec3(lo)?, vec3(hi)?);
                    for k in 0..3 {
                        mn[k] = np_min(mn[k], lo[k] + t2[k]);
                        mx[k] = np_max(mx[k], hi[k] + t2[k]);
                    }
                }
            }
        }
        if let Some(cs) = get(nd, "children")? {
            for c in list(cs)? {
                walk(g, c, t2, mn, mx)?;
            }
        }
        Ok(())
    }
    let (mut mn, mut mx) = ([1e9; 3], [-1e9; 3]);
    let default_scenes = json!([{}]);
    let scenes = get(g, "scenes")?.unwrap_or(&default_scenes);
    let scene = get(g, "scene")?.cloned().unwrap_or(json!(0));
    if let Some(roots) = get(at(scenes, &scene)?, "nodes")? {
        for r in list(roots)? {
            walk(g, r, [0.0; 3], &mut mn, &mut mx)?;
        }
    }
    Ok((mn, mx))
}

fn np_min(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        f64::NAN
    } else {
        a.min(b)
    }
}
fn np_max(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        f64::NAN
    } else {
        a.max(b)
    }
}

/// `_image_channel`: the texture's blue channel, or None when the image is not embedded.
fn image_blue(b: &[u8], g: &Value, off: usize, tex: &Value) -> Result<Option<Vec<u8>>, String> {
    let src = key(at(key(g, "textures")?, tex)?, "source")?;
    let im = at(key(g, "images")?, src)?;
    let Some(bvi) = dict_get(im, "bufferView") else {
        return Ok(None);
    };
    let bv = at(key(g, "bufferViews")?, bvi)?;
    let st = off + get(bv, "byteOffset")?.and_then(Value::as_u64).unwrap_or(0) as usize;
    let len = key(bv, "byteLength")?.as_u64().unwrap_or(0) as usize;
    let slice = &b[st.min(b.len())..(st + len).min(b.len())];
    let img = Img::decode_png(slice)?.convert(Mode::RGB);
    Ok(Some(img.px.iter().map(|p| p[2]).collect()))
}

/// numpy float32 `mean` and `std` of a flat array.
fn mean_std_f32(v: &[f64]) -> (f64, f64) {
    let n = v.len() as f32;
    let mean = (Arr::from_vec(v, DType::F32).sum() as f32 / n) as f64;
    let sq: Vec<f64> = v
        .iter()
        .map(|&x| {
            let d = (x as f32) - (mean as f32);
            (d * d) as f64
        })
        .collect();
    let var = Arr::from_vec(&sq, DType::F32).sum() as f32 / n;
    (mean, var.sqrt() as f64)
}

fn qa(path: &Path, arch: Option<&Value>, require_rig: bool) -> Result<Value, String> {
    let mut issues: Vec<String> = vec![];
    let (b, g, off) = read_glb(path)?;
    let arch = arch_str(arch)?.to_lowercase();
    let (mn, mx) = world_bounds(&g)?;
    let size = if mn[0] < 1e8 {
        [mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2]]
    } else {
        [0.0; 3]
    };
    let biggest = size.iter().copied().fold(f64::NEG_INFINITY, np_max);
    let len_of = |k: &str| -> Result<usize, String> {
        Ok(get(&g, k)?
            .map(|v| list(v).map(Vec::len))
            .transpose()?
            .unwrap_or(0))
    };
    let skins = get(&g, "skins")?.filter(|s| py_truthy(s));
    let mut anims = vec![];
    if let Some(a) = get(&g, "animations")? {
        for x in list(a)? {
            anims.push(get(x, "name")?.cloned().unwrap_or(Value::Null));
        }
    }
    let joints = match skins {
        Some(s) => list(key(at(s, &json!(0))?, "joints")?)?.len(),
        None => 0,
    };
    let mut metrics = Map::new();
    metrics.insert(
        "size_m".into(),
        json!(size.map(|v| bridge_float(py_round_nd(v, 3)))),
    );
    metrics.insert("min_y".into(), bridge_float(py_round_nd(mn[1], 3)));
    metrics.insert("materials".into(), json!(len_of("materials")?));
    metrics.insert("images".into(), json!(len_of("images")?));
    metrics.insert("animations".into(), json!(anims));
    metrics.insert("joints".into(), json!(joints));
    let mut tris: i64 = 0;
    if let Some(ms) = get(&g, "meshes")? {
        for m in list(ms)? {
            for p in list(key(m, "primitives")?)? {
                if let Some(i) = dict_get(p, "indices") {
                    let c = key(at(key(&g, "accessors")?, i)?, "count")?;
                    tris += c
                        .as_i64()
                        .ok_or("TypeError: unsupported operand type(s) for //")?
                        .div_euclid(3);
                }
            }
        }
    }
    metrics.insert("triangles".into(), json!(tris));

    if biggest <= 0.0 {
        issues.push("empty mesh: no geometry bounds".into());
    }
    if let Some(&(_, lo, hi)) = SIZE_RANGES.iter().find(|r| r.0 == arch)
        && biggest > 0.0
        && !(lo <= biggest && biggest <= hi)
    {
        issues.push(format!(
            "scale: largest side {biggest:.2} m outside {}-{} m for a {arch}",
            float_repr(lo),
            float_repr(hi)
        ));
    }
    let weapon = WEAPONS.contains(&arch.as_str());
    let wc = weapon || CHARACTERS.contains(&arch.as_str());
    if !weapon && biggest > 0.0 {
        if mn[1].abs() > (0.03 * biggest).max(0.06) {
            issues.push(format!(
                "pivot: lowest point at y={:.2} m, expected on the ground (0)",
                mn[1]
            ));
        }
        let default_scenes = json!([{}]);
        let scenes = get(&g, "scenes")?.unwrap_or(&default_scenes);
        if let Some(roots) = get(at(scenes, &json!(0))?, "nodes")?
            && py_truthy(roots)
        {
            let r0 = at(roots, &json!(0))?;
            if let Some(t) = get(at(key(&g, "nodes")?, r0)?, "translation")?
                && py_truthy(t)
            {
                let t1 = num(at(t, &json!(1))?)?;
                if t1.abs() > 0.5 {
                    issues.push(format!(
                        "pivot: root node offset {t1:.2} m up (joined around a high part)"
                    ));
                }
            }
        }
    }

    let mats = get(&g, "materials")?.map(list).transpose()?;
    if let Some(mat) = mats.and_then(|m| m.first()) {
        let empty = json!({});
        let pbr = get(mat, "pbrMetallicRoughness")?.unwrap_or(&empty);
        let mf = match get(pbr, "metallicFactor")? {
            Some(v) => num(v)?,
            None => 1.0,
        };
        if let Some(t) = dict_get(pbr, "metallicRoughnessTexture") {
            let blue = key(t, "index").and_then(|i| image_blue(&b, &g, off, i));
            match blue {
                Ok(Some(px)) => {
                    let (m32, f) = (mf as f32, 255.0f32);
                    let bch: Vec<f64> = px
                        .iter()
                        .map(|&v| ((f32::from(v) / f) * m32) as f64)
                        .collect();
                    let (mean, std) = mean_std_f32(&bch);
                    metrics.insert("metal_mean".into(), bridge_float(py_round_nd(mean, 3)));
                    metrics.insert("metal_std".into(), bridge_float(py_round_nd(std, 3)));
                    if wc && std < 0.02 && mean > 0.35 {
                        issues.push(format!("metallic: whole asset uniformly {mean:.2} metal (grips/cloth/skin should be ~0); renders washed-out white"));
                    }
                }
                Ok(None) => {}
                Err(e) => issues.push(format!(
                    "texture unreadable: {}",
                    e.split_once(": ").map_or(e.as_str(), |x| x.1)
                )),
            }
        } else if mf > 0.45 && wc && mats.is_some_and(|m| m.len() == 1) {
            issues.push(format!(
                "metallic: single material at metallicFactor {mf:.2} across the whole asset"
            ));
        }
    }
    let mut notes: Vec<String> = vec![];
    if CHARACTERS.contains(&arch.as_str()) && skins.is_none() {
        if require_rig {
            issues.push("rig: character has no skin/armature".into());
        } else {
            notes.push("rig: character has no skin/armature yet (run Auto-Rig)".into());
        }
    }
    if tris > 60000 {
        issues.push(format!("budget: {tris} triangles (PS3-era budget ~20-40k)"));
    }
    let score = (100 - 25 * issues.len() as i64).max(0);
    Ok(
        json!({"ok": issues.is_empty(), "score": score, "issues": issues, "notes": notes, "metrics": metrics}),
    )
}

/// `(archetype or "").lower()` for a value read from a manifest.
fn arch_str(v: Option<&Value>) -> Result<String, String> {
    match v {
        None => Ok(String::new()),
        Some(v) if !py_truthy(v) => Ok(String::new()),
        Some(Value::String(s)) => Ok(s.clone()),
        Some(_) => Err("AttributeError: object has no attribute 'lower'".into()),
    }
}

/// Port of `qa_glb` (`generators/asset_qa.py:70`).
pub fn qa_glb(
    path: std::path::PathBuf,
    archetype: Option<serde_json::Value>,
    prompt: Option<serde_json::Value>,
    require_rig: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let _ = prompt;
    let rig = require_rig.as_ref().is_none_or(py_truthy);
    qa(&path, archetype.as_ref(), rig)
}

/// Port of `qa_asset_dir` (`generators/asset_qa.py:136`).
pub fn qa_asset_dir(
    asset_dir: std::path::PathBuf,
    manifest: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let manifest = match manifest {
        Some(m) => m,
        None => {
            let rp = asset_dir.join("recipe.json");
            if rp.exists() {
                let text =
                    std::fs::read_to_string(&rp).map_err(|e| format!("UnicodeDecodeError: {e}"))?;
                serde_json::from_str(&text).map_err(|e| format!("json.JSONDecodeError: {e}"))?
            } else {
                json!({})
            }
        }
    };
    let empty = json!({});
    let files = get(&manifest, "files")?
        .filter(|f| py_truthy(f))
        .unwrap_or(&empty);
    let pick = |k: &str| get(files, k).map(|v| v.filter(|x| py_truthy(x)));
    let anim = pick("animated_glb")?;
    let glb = match anim {
        Some(a) => Some(a),
        None => pick("glb")?,
    };
    let spec = get(&manifest, "spec")?
        .filter(|s| py_truthy(s))
        .unwrap_or(&empty);
    let skipped =
        json!({"ok": true, "score": 100, "issues": [], "metrics": {}, "skipped": "no glb"});
    let Some(glb) = glb else { return Ok(skipped) };
    let Value::String(name) = glb else {
        return Err("TypeError: unsupported operand type(s) for /".into());
    };
    let p: PathBuf = asset_dir.join(name);
    if !p.exists() {
        return Ok(skipped);
    }
    qa(&p, get(spec, "archetype")?, anim.is_some())
}
