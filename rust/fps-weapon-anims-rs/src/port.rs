//! The Rust port of `generators/fps_weapon_anims.py`: hand-authored first-person weapon clips.
//!
//! Keyframe values keep Python's number types (`kf(0.15, rx=12)` keeps the int 12, `rx=-1.5` a
//! float), so every keyframe argument is a `pyval::N`.

#![forbid(unsafe_code)]

use codeforge_web::nd::{bridge_float, py_round_nd};
use codeforge_web::pyval::{
    N, dict_get, hashable, is_dict, py_float, py_iter, py_max, py_strip, py_truthy, rnd, seq,
};
use serde_json::{Map, Value, json};

#[rustfmt::skip]
const CLIPS: &[(&str, f64, bool, &[&str])] = &[
    ("idle", 2.0, true, &["idle", "breath", "sway"]),
    ("equip", 0.6, false, &["equip", "draw", "raise", "pull out"]),
    ("holster", 0.5, false, &["holster", "put away", "lower and drop", "unequip"]),
    ("fire", 0.25, false, &["fire", "shoot", "shot", "recoil", "blast"]),
    ("fire_ads", 0.2, false, &["ads fire", "aimed shot", "aim down sights shot", "fire_ads", "ads shot"]),
    ("ads_in", 0.25, false, &["ads in", "aim down", "raise to aim", "ads_in"]),
    ("ads_out", 0.25, false, &["ads out", "lower from aim", "ads_out"]),
    ("reload", 1.8, false, &["reload", "mag swap", "magazine"]),
    ("reload_empty", 2.2, false, &["empty reload", "reload empty", "reload_empty", "slide release", "slide locked"]),
    ("inspect", 2.5, false, &["inspect", "check chamber", "look at"]),
    ("walk", 1.0, true, &["walk", "strafe", "move"]),
    ("sprint", 0.7, true, &["sprint", "run"]),
    ("melee", 0.6, false, &["melee", "pistol whip", "bash", "butt strike"]),
    ("dry_fire", 0.3, false, &["dry fire", "dry_fire", "click empty", "out of ammo"]),
    ("pump_rack", 0.6, false, &["pump", "rack", "chamber a round"]),
];

/// Port of `is_weapon_rig` (`generators/fps_weapon_anims.py:44`).
pub fn is_weapon_rig(bone_names: serde_json::Value) -> Result<bool, String> {
    let items = py_iter(&bone_names)?;
    if items.iter().any(|v| !hashable(v)) {
        return Err("TypeError: unhashable type".into());
    }
    let has = |w: &&str| items.iter().any(|v| v.as_str() == Some(w));
    Ok(["root", "slide_bolt", "mag", "trigger"].iter().all(has))
}

/// Port of `match_fps_clip` (`generators/fps_weapon_anims.py:48`).
pub fn match_fps_clip(prompt: String) -> Result<Option<String>, String> {
    let text = prompt.to_lowercase();
    if let Some((head, _)) = text.split_once(':')
        && !py_strip(head).is_empty()
        && py_strip(head) != py_strip(&text)
        && let Some(got) = match_fps_clip(head.to_string())?
    {
        return Ok(Some(got));
    }
    let (mut best, mut best_len) = (None, 0usize);
    for (cid, _, _, words) in CLIPS {
        for w in words.iter() {
            if text.contains(w) && w.chars().count() > best_len {
                (best, best_len) = (Some(*cid), w.chars().count());
            }
        }
    }
    if best == Some("reload") && text.contains("empty") {
        best = Some("reload_empty");
    }
    if best == Some("fire")
        && ["ads", "aim down", "aimed"]
            .iter()
            .any(|k| text.contains(k))
    {
        best = Some("fire_ads");
    }
    Ok(best.map(str::to_string))
}

fn gun_length(bones: &[Value]) -> Result<f64, String> {
    let mut zs: Vec<f64> = vec![];
    for b in bones {
        for key in ["head", "tail"] {
            if let Some(p) = dict_get(b, key).and_then(seq)
                && p.len() >= 3
            {
                zs.push(py_float(&p[2])?);
            }
        }
    }
    if zs.len() < 2 {
        return Ok(0.25);
    }
    let mx = zs[1..]
        .iter()
        .fold(zs[0], |m, &x| if x > m { x } else { m });
    let mn = zs[1..]
        .iter()
        .fold(zs[0], |m, &x| if x < m { x } else { m });
    Ok((mx - mn) / 0.63)
}

fn mag_axis(bones: &[Value]) -> Result<(f64, f64, f64), String> {
    for b in bones {
        if dict_get(b, "name").and_then(Value::as_str) != Some("mag") {
            continue;
        }
        if let (Some(h), Some(t)) = (
            dict_get(b, "head").and_then(seq),
            dict_get(b, "tail").and_then(seq),
        ) && h.len() >= 3
            && t.len() >= 3
        {
            let mut v = [0.0; 3];
            for k in 0..3 {
                v[k] = py_float(&t[k])? - py_float(&h[k])?;
            }
            let n = (0.0 + v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).powf(0.5);
            if n > 1e-6 && v[1] / n < -0.5 {
                return Ok((v[0] / n, v[1] / n, v[2] / n));
            }
        }
    }
    Ok((0.0, -1.0, 0.0))
}

fn key(dur: f64, t: N, a: [N; 6]) -> Value {
    json!({
        "t": bridge_float(py_round_nd(t.f() * dur, 4)),
        "rot": [rnd(a[0], 3), rnd(a[1], 3), rnd(a[2], 3)],
        "pos": [rnd(a[3], 5), rnd(a[4], 5), rnd(a[5], 5)],
    })
}

fn slot(name: &str) -> usize {
    ["rx", "ry", "rz", "dx", "dy", "dz"]
        .iter()
        .position(|k| *k == name)
        .unwrap_or(5)
}

/// Port of `build_fps_clip` (`generators/fps_weapon_anims.py:96`).
pub fn build_fps_clip(
    clip_id: serde_json::Value,
    bones: serde_json::Value,
    duration: Option<serde_json::Value>,
    weapon_kind: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    if !hashable(&clip_id) {
        return Err("TypeError: unhashable type".into());
    }
    let found = clip_id
        .as_str()
        .and_then(|c| CLIPS.iter().find(|x| x.0 == c));
    let Some(&(clip_name, d_default, loop_, _)) = found else {
        return Err("ValueError: Unknown FPS clip".to_string());
    };
    let clip_id = clip_name;
    let dur = match duration.as_ref().filter(|d| py_truthy(d)) {
        Some(d) => py_float(d)?,
        None => d_default,
    };
    let bones = py_iter(&bones)?;
    let mut names: Vec<String> = vec![];
    for b in &bones {
        if !is_dict(b) {
            return Err("TypeError: indices must be integers or slices".into());
        }
        let name = dict_get(b, "name").ok_or("KeyError: 'name'")?;
        if !hashable(name) {
            return Err("TypeError: unhashable type".into());
        }
        names.extend(name.as_str().map(str::to_string));
    }
    let has = |n: &str| names.iter().any(|x| x == n);
    let kind = match weapon_kind.as_ref().filter(|k| py_truthy(k)) {
        None => "pistol".to_string(),
        Some(Value::String(k)) => k.to_lowercase(),
        Some(_) => return Err("AttributeError: object has no attribute 'lower'".into()),
    };
    let heavy = ["heavy_pistol", "hand_cannon", "magnum_pistol", "revolver"];
    let is_heavy = heavy.contains(&kind.as_str());
    let is_pistol = ["pistol", "revolver", "handgun"].contains(&kind.as_str())
        || is_heavy
        || gun_length(&bones)? < 0.35;
    let is_pump = kind == "shotgun";

    let l = py_max(0.15, gun_length(&bones)?);
    let s = l / 0.22;
    let slide = (if is_pistol { 0.028 } else { 0.075 }) * py_max(1.0, s.powf(0.5));
    let mag_drop = 0.10 * py_max(1.0, s.powf(0.6));
    let mut recoil_rx = if is_pistol { 9.0 } else { 5.5 };
    let mut kick = 0.018 * py_max(1.0, s.powf(0.5));
    if is_heavy {
        recoil_rx = 15.0;
        kick *= 1.5;
    }
    let lift = 0.06 * py_max(1.0, s.powf(0.6));

    macro_rules! kf {
        ($t:expr $(, $k:ident = $v:expr)* $(,)?) => {{
            #[allow(unused_mut)]
            let mut a = [N::F(0.0); 6];
            $( a[slot(stringify!($k))] = N::from($v); )*
            key(dur, N::from($t), a)
        }};
    }
    let mut tr: Vec<(String, Vec<Value>)> = vec![];
    let mut put = |b: &str, keys: Vec<Value>| match tr.iter_mut().find(|e| e.0 == b) {
        Some(e) => e.1 = keys,
        None => tr.push((b.to_string(), keys)),
    };
    clips(
        clip_id,
        &mut put,
        &bones,
        &has,
        &Ctx {
            dur,
            slide,
            mag_drop,
            recoil_rx,
            kick,
            lift,
            is_pump,
        },
    )?;

    for b in ["root", "barrel", "slide_bolt", "pump", "mag", "trigger"] {
        if has(b) && !tr.iter().any(|e| e.0 == b) {
            tr.push((b.to_string(), vec![kf!(0), kf!(1.0)]));
        }
    }
    let mut tracks = Map::new();
    for (b, mut keys) in tr.into_iter().filter(|e| has(&e.0)) {
        if loop_ {
            let first = keys[0].clone();
            let last = keys.len() - 1;
            keys[last] = json!({"t": bridge_float(py_round_nd(dur, 4)), "rot": first["rot"], "pos": first["pos"]});
        }
        tracks.insert(b, Value::Array(keys));
    }
    Ok(
        json!({"name": clip_id, "duration": bridge_float(dur), "fps": 30, "loop": loop_, "tracks": tracks}),
    )
}

struct Ctx {
    dur: f64,
    slide: f64,
    mag_drop: f64,
    recoil_rx: f64,
    kick: f64,
    lift: f64,
    is_pump: bool,
}

/// The per-clip tracks, laid out like the Python.
#[rustfmt::skip]
fn clips(clip_id: &str, put: &mut dyn FnMut(&str, Vec<Value>), bones: &[Value], has: &dyn Fn(&str) -> bool, c: &Ctx) -> Result<(), String> {
    let Ctx { dur, slide, mag_drop, recoil_rx, kick, lift, is_pump } = *c;
    macro_rules! kf {
        ($t:expr $(, $k:ident = $v:expr)* $(,)?) => {{
            #[allow(unused_mut)]
            let mut a = [N::F(0.0); 6];
            $( a[slot(stringify!($k))] = N::from($v); )*
            key(dur, N::from($t), a)
        }};
    }
    match clip_id {
        "idle" => put("root", vec![kf!(0), kf!(0.25, rx = 0.6, rz = 0.4, dy = 0.002), kf!(0.5, rx = 0.2, rz = -0.3, dy = -0.001), kf!(0.75, rx = -0.4, rz = 0.2, dy = 0.0015), kf!(1.0)]),
        "equip" => {
            put("root", vec![kf!(0, rx = -55, ry = 8, rz = 25, dy = -3.5 * lift, dz = 0.5 * lift), kf!(0.55, rx = 6, rz = -4, dy = 0.2 * lift), kf!(0.8, rx = -1.5, rz = 1), kf!(1.0)]);
            put("slide_bolt", vec![kf!(0), kf!(0.6, dz = slide), kf!(0.75, dz = 0), kf!(1.0)]);
        }
        "holster" => put("root", vec![kf!(0), kf!(0.2, rx = 4, rz = -2, dy = 0.2 * lift), kf!(1.0, rx = -55, ry = 8, rz = 25, dy = -3.5 * lift, dz = 0.5 * lift)]),
        "fire" | "fire_ads" => {
            let k = if clip_id == "fire_ads" { 0.55 } else { 1.0 };
            put("root", vec![kf!(0), kf!(0.12, rx = recoil_rx * k, ry = 1.2 * k, dz = kick * k), kf!(0.35, rx = -1.2 * k, dz = -0.15 * kick * k), kf!(0.6, rx = 0.4 * k), kf!(1.0)]);
            put("slide_bolt", vec![kf!(0), kf!(0.1, dz = slide), kf!(0.3, dz = 0), kf!(1.0)]);
            put("trigger", vec![kf!(0), kf!(0.06, rx = -22), kf!(0.4, rx = -22), kf!(0.65), kf!(1.0)]);
            if is_pump {
                put("pump", vec![kf!(0), kf!(0.45), kf!(0.62, dz = 0.6 * slide * 1.8), kf!(0.82), kf!(1.0)]);
            }
        }
        "ads_in" => put("root", vec![kf!(0), kf!(0.6, rx = -1.0, dx = -0.9 * lift, dy = 0.5 * lift, dz = 0.4 * lift), kf!(1.0, dx = -lift, dy = 0.55 * lift, dz = 0.45 * lift)]),
        "ads_out" => put("root", vec![kf!(0, dx = -lift, dy = 0.55 * lift, dz = 0.45 * lift), kf!(0.4, rx = 1.0, dx = -0.1 * lift, dy = 0.05 * lift), kf!(1.0)]),
        "reload" | "reload_empty" => {
            let empty = clip_id == "reload_empty";
            put("root", vec![kf!(0), kf!(0.15, rx = 12, ry = -14, rz = 30), kf!(0.42, rx = 14, ry = -12, rz = 34), kf!(0.58, rx = 17, ry = -12, rz = 34, dy = 0.012), kf!(0.62, rx = 13, ry = -12, rz = 33), kf!(if empty { 0.82 } else { 0.78 }, rx = 6, ry = -4, rz = 10), kf!(1.0)]);
            let ax = mag_axis(bones)?;
            let mk = |t: f64, d: f64, side: f64| {
                kf!(t, dx = ax.0 * d + side, dy = ax.1 * d, dz = ax.2 * d) };
            put("mag", vec![kf!(0), kf!(0.18), mk(0.32, mag_drop * 1.6, 0.0), mk(0.33, mag_drop * 1.6, 0.3 * mag_drop), mk(0.42, mag_drop * 0.9, 0.0), mk(0.55, 0.04 * mag_drop, 0.0), kf!(0.58), kf!(1.0)]);
            if empty {
                put("slide_bolt", vec![kf!(0, dz = slide), kf!(0.7, dz = slide), kf!(0.74, dz = 0), kf!(1.0)]);
            }
            if is_pump {
                put("pump", vec![kf!(0), kf!(0.84), kf!(0.9, dz = 1.8 * slide), kf!(0.96), kf!(1.0)]);
            }
        }
        "inspect" => {
            put("root", vec![kf!(0), kf!(0.18, rx = 8, ry = -35, rz = 55, dx = -0.3 * lift, dy = 0.4 * lift), kf!(0.42, rx = 8, ry = -38, rz = 60, dx = -0.3 * lift, dy = 0.4 * lift), kf!(0.58, rx = -6, ry = 30, rz = -40, dx = 0.2 * lift, dy = 0.3 * lift), kf!(0.72, rx = -6, ry = 32, rz = -42, dx = 0.2 * lift, dy = 0.3 * lift), kf!(0.85, rx = 4, ry = -8, rz = 12), kf!(1.0)]);
            put("slide_bolt", vec![kf!(0), kf!(0.74), kf!(0.78, dz = 0.45 * slide), kf!(0.84, dz = 0.45 * slide), kf!(0.88), kf!(1.0)]);
        }
        "walk" => put("root", vec![kf!(0), kf!(0.25, rx = 0.8, rz = 1.2, dx = 0.004, dy = -0.006), kf!(0.5, dy = 0.002), kf!(0.75, rx = 0.8, rz = -1.2, dx = -0.004, dy = -0.006), kf!(1.0)]),
        "sprint" => put("root", vec![kf!(0, rx = -18, ry = 28, rz = 30, dx = 0.5 * lift, dy = -0.6 * lift), kf!(0.25, rx = -15, ry = 30, rz = 34, dx = 0.55 * lift, dy = -0.75 * lift), kf!(0.5, rx = -18, ry = 28, rz = 30, dx = 0.5 * lift, dy = -0.6 * lift), kf!(0.75, rx = -21, ry = 26, rz = 27, dx = 0.45 * lift, dy = -0.75 * lift), kf!(1.0, rx = -18, ry = 28, rz = 30, dx = 0.5 * lift, dy = -0.6 * lift)]),
        "melee" => put("root", vec![kf!(0), kf!(0.3, rx = -10, ry = 18, rz = -20, dx = 0.3 * lift, dz = 0.8 * lift), kf!(0.45, rx = 14, ry = -12, rz = 35, dx = -0.6 * lift, dz = -1.6 * lift), kf!(0.6, rx = 10, ry = -8, rz = 28, dx = -0.5 * lift, dz = -1.2 * lift), kf!(1.0)]),
        "dry_fire" => {
            put("root", vec![kf!(0), kf!(0.2, rx = 0.6), kf!(1.0)]);
            put("trigger", vec![kf!(0), kf!(0.15, rx = -22), kf!(0.45, rx = -22), kf!(0.7), kf!(1.0)]);
            put("slide_bolt", vec![kf!(0), kf!(1.0)]);
        }
        "pump_rack" => {
            put("root", vec![kf!(0), kf!(0.3, rx = 3, rz = -6), kf!(1.0)]);
            let target = if is_pump && has("pump") {
                "pump" } else {
                "slide_bolt" };
            let dz = if target == "pump" { 1.8 * slide } else { slide };
            put(target, vec![kf!(0), kf!(0.3, dz = dz), kf!(0.6), kf!(1.0)]);
        }
        _ => {}
    }
    Ok(())
}
