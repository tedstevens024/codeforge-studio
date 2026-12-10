//! The Rust port of `generators/humanoid_anims.py`: the hand-authored humanoid clip library.
//!
//! Number types follow Python (`[8, 0, 0]` keeps ints, `lean + 1.5` is a float), so channel
//! values are `pyval::N`. The arm and finger poses use a work-alike of scipy's `Rotation`
//! (`from_rotvec`, `*`, `inv`, `apply`, `as_euler("xyz")`) with the same operation order.

#![forbid(unsafe_code)]

use codeforge_web::nd::{bridge_float, py_round_nd};
use codeforge_web::pyval::{
    N, dict_get, hashable, is_dict, py_float, py_iter, py_max, py_truthy, rnd, seq,
};
use serde_json::{Map, Value, json};
use std::cmp::Ordering;
use std::f64::consts::PI;

type V3 = [f64; 3];
type Chan = Vec<(N, Vec<N>)>;
/// A number argument, or `Err(is_str)` for anything else.
type Num = Result<N, bool>;

macro_rules! ch {
    ($( ($p:expr, [$($v:expr),* $(,)?]) ),* $(,)?) => { vec![$( (N::from($p), vec![$(N::from($v)),*]) ),*] };
}

fn te() -> String {
    "TypeError: unsupported operand type(s)".into()
}
fn key_err(k: &str) -> String {
    format!("KeyError: '{k}'")
}
fn getk<'a>(d: &'a Value, k: &str) -> Result<&'a Value, String> {
    dict_get(d, k).ok_or_else(|| key_err(k))
}
fn num(v: &Value) -> Num {
    N::from_value(v).ok_or(v.is_string())
}

/// `p[i]`.
fn item(p: &Value, i: usize) -> Result<Value, String> {
    if let Some(xs) = seq(p) {
        return xs
            .get(i)
            .cloned()
            .ok_or_else(|| "IndexError: index out of range".into());
    }
    match p {
        Value::String(s) => s
            .chars()
            .nth(i)
            .map(|c| Value::String(c.to_string()))
            .ok_or_else(|| "IndexError: string index out of range".into()),
        _ if is_dict(p) => Err(format!("KeyError: {i}")),
        _ => Err("TypeError: object is not subscriptable".into()),
    }
}

/// `len(p)`.
fn plen(p: &Value) -> Result<usize, String> {
    if let Some(xs) = seq(p) {
        return Ok(xs.len());
    }
    match p {
        Value::String(s) => Ok(s.chars().count()),
        Value::Object(o) => match o.get("$set").or_else(|| o.get("$dict")) {
            Some(Value::Array(a)) => Ok(a.len()),
            _ if is_dict(p) => Ok(o.len()),
            _ => Err("TypeError: object has no len()".into()),
        },
        _ => Err("TypeError: object has no len()".into()),
    }
}

/// `a > b`.
fn gt(a: &Value, b: &Value) -> Result<bool, String> {
    match (N::from_value(a), N::from_value(b), a, b) {
        (Some(x), Some(y), _, _) => Ok(x.f() > y.f()),
        (_, _, Value::String(x), Value::String(y)) => Ok(x > y),
        _ => Err("TypeError: '>' not supported between instances".into()),
    }
}

/// `a - b`.
fn nsub(a: &Value, b: &Value) -> Result<N, String> {
    match (N::from_value(a), N::from_value(b)) {
        (Some(x), Some(y)) => Ok(x - y),
        _ => Err(te()),
    }
}

/// `{b["name"]: b for b in bones}`'s checks; the bones (all dicts).
fn rig(bones: &Value) -> Result<Vec<Value>, String> {
    let bones = py_iter(bones)?;
    for b in &bones {
        if !is_dict(b) {
            return Err("TypeError: indices must be integers or slices".into());
        }
        if !hashable(getk(b, "name")?) {
            return Err("TypeError: unhashable type".into());
        }
    }
    Ok(bones)
}

fn by<'a>(bones: &'a [Value], name: &str) -> Option<&'a Value> {
    bones
        .iter()
        .rev()
        .find(|b| dict_get(b, "name").and_then(Value::as_str) == Some(name))
}

fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(b) => (if *b { "True" } else { "False" }).into(),
        other => other.to_string(),
    }
}

// ---- vectors and scipy's Rotation -------------------------------------------------------------

fn dot(a: V3, b: V3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn norm(a: V3) -> f64 {
    dot(a, a).sqrt()
}
fn cross(a: V3, b: V3) -> V3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}
fn sub3(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn mul3(a: V3, s: f64) -> V3 {
    [a[0] * s, a[1] * s, a[2] * s]
}
fn div3(a: V3, s: f64) -> V3 {
    [a[0] / s, a[1] / s, a[2] / s]
}
fn rad(x: f64) -> f64 {
    x * (PI / 180.0)
}

/// `np.array(v)` / `np.array(v, float)` of a 3-vector, and whether its dtype is an integer.
fn arr3(v: &Value, as_float: bool) -> Result<(V3, bool), String> {
    let xs = seq(v)
        .filter(|x| x.len() == 3)
        .ok_or("ValueError: operands could not be broadcast together")?;
    let mut out = [0.0; 3];
    let mut ints = true;
    for (o, x) in out.iter_mut().zip(xs) {
        match (N::from_value(x), x) {
            (Some(n), _) => {
                ints &= matches!(n, N::I(_));
                *o = n.f();
            }
            (None, Value::String(_)) if as_float => {
                ints = false;
                *o = py_float(x)?;
            }
            (None, Value::String(_)) => {
                return Err("UFuncTypeError: ufunc 'subtract' did not contain a loop".into());
            }
            _ => {
                return Err("TypeError: float() argument must be a string or a real number".into());
            }
        }
    }
    Ok((out, ints && !as_float))
}

type Q = [f64; 4];
const QI: Q = [0.0, 0.0, 0.0, 1.0];

fn q_rotvec(v: V3) -> Q {
    let angle = norm(v);
    let scale = if angle <= 1e-3 {
        let a2 = angle * angle;
        0.5 - a2 / 48.0 + a2 * a2 / 3840.0
    } else {
        (angle / 2.0).sin() / angle
    };
    [
        scale * v[0],
        scale * v[1],
        scale * v[2],
        (angle / 2.0).cos(),
    ]
}

/// `p * q` (compose, then normalise as `Rotation(..., normalize=True)` does).
fn q_mul(p: Q, q: Q) -> Q {
    let c = cross([p[0], p[1], p[2]], [q[0], q[1], q[2]]);
    let r = [
        p[3] * q[0] + q[3] * p[0] + c[0],
        p[3] * q[1] + q[3] * p[1] + c[1],
        p[3] * q[2] + q[3] * p[2] + c[2],
        p[3] * q[3] - p[0] * q[0] - p[1] * q[1] - p[2] * q[2],
    ];
    let n = (dot([r[0], r[1], r[2]], [r[0], r[1], r[2]]) + r[3] * r[3]).sqrt();
    [r[0] / n, r[1] / n, r[2] / n, r[3] / n]
}

fn q_inv(q: Q) -> Q {
    [-q[0], -q[1], -q[2], q[3]]
}

/// `R.apply(v)`: `as_matrix()` then einsum, which sums `(m0*v0 + m2*v2) + m1*v1`.
fn q_apply(q: Q, v: V3) -> V3 {
    let [x, y, z, w] = q;
    let (x2, y2, z2, w2) = (x * x, y * y, z * z, w * w);
    let (xy, zw, xz, yw, yz, xw) = (x * y, z * w, x * z, y * w, y * z, x * w);
    let m = [
        [x2 - y2 - z2 + w2, 2.0 * (xy - zw), 2.0 * (xz + yw)],
        [2.0 * (xy + zw), -x2 + y2 - z2 + w2, 2.0 * (yz - xw)],
        [2.0 * (xz - yw), 2.0 * (yz + xw), -x2 - y2 + z2 + w2],
    ];
    m.map(|r| (r[0] * v[0] + r[2] * v[2]) + r[1] * v[1])
}

/// `R.as_euler("xyz", degrees=True)`, rounded to 2 places as the source rounds it.
fn euler(q: Q) -> [f64; 3] {
    let [x, y, z, w] = q;
    let (a, b, c, d) = (w - y, x + z, y + w, z - x);
    let mut ang = [0.0; 3];
    ang[1] = 2.0 * c.hypot(d).atan2(a.hypot(b));
    let case = if ang[1].abs() <= 1e-7 {
        1
    } else if (ang[1] - PI).abs() <= 1e-7 {
        2
    } else {
        0
    };
    let (hs, hd) = (b.atan2(a), d.atan2(c));
    if case == 0 {
        ang[0] = hs - hd;
        ang[2] = hs + hd;
    } else {
        ang[2] = 0.0;
        ang[0] = if case == 1 { 2.0 * hs } else { -(2.0 * hd) };
    }
    ang[1] -= PI / 2.0;
    for v in ang.iter_mut() {
        if *v < -PI {
            *v += 2.0 * PI;
        } else if *v > PI {
            *v -= 2.0 * PI;
        }
    }
    ang.map(|v| py_round_nd(v * (180.0 / PI), 2))
}

fn min_rot(a: V3, b: V3) -> Q {
    let a = div3(a, norm(a));
    let b = div3(b, norm(b));
    let ax = cross(a, b);
    let (sn, cs) = (norm(ax), dot(a, b));
    if sn < 1e-8 {
        return if cs > 0.0 {
            QI
        } else {
            q_rotvec([PI, 0.0, 0.0])
        };
    }
    q_rotvec(mul3(div3(ax, sn), sn.atan2(cs)))
}

fn vals3(e: [f64; 3]) -> Value {
    Value::Array(e.iter().map(|x| bridge_float(*x)).collect())
}

// ---- public helpers ---------------------------------------------------------------------------

/// Port of `is_humanoid_rig` (`generators/humanoid_anims.py:22`).
pub fn is_humanoid_rig(names: serde_json::Value) -> Result<bool, String> {
    let items = py_iter(&names)?;
    if items.iter().any(|v| !hashable(v)) {
        return Err("TypeError: unhashable type".into());
    }
    let want = ["root", "spine", "head", "arm_l", "arm_r", "leg_l", "leg_r"];
    Ok(want
        .iter()
        .all(|w| items.iter().any(|v| v.as_str() == Some(w))))
}

fn is_w(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// `_Words.__contains__`: word-start matching.
fn has_word(t: &[char], word: &str) -> bool {
    let w: Vec<char> = word.chars().collect();
    let special = ["die", "run", "hop", "pain", "fire"].contains(&word);
    (0..t.len()).any(|i| {
        if !t[i..].starts_with(&w) || (i > 0 && is_w(t[i - 1])) {
            return false;
        }
        let j = i + w.len();
        !special
            || ["s", "d", "ning", "ing", ""].iter().any(|suf| {
                let sc: Vec<char> = suf.chars().collect();
                let e = j + sc.len();
                t[j..].starts_with(&sc) && (e == t.len() || !is_w(t[e]))
            })
    })
}

/// Port of `match_humanoid_clip` (`generators/humanoid_anims.py:38`).
pub fn match_humanoid_clip(text: String) -> Result<Option<String>, String> {
    let t: Vec<char> = text.to_lowercase().chars().collect();
    let any = |ks: &[&str]| ks.iter().any(|k| has_word(&t, k));
    let zombie = any(&["zombie", "shamble", "undead", "ghoul", "feral"]);
    let got = if any(&["claw", "lunge", "bite"]) && zombie {
        None
    } else if any(&["death", "die", "dies", "collapse", "killed"]) {
        Some("death")
    } else if any(&[
        "hit react",
        "hit_react",
        "flinch",
        "stagger",
        "get hit",
        "gets hit",
        "pain",
    ]) {
        Some("hit_react")
    } else if any(&["reload"]) {
        Some("reload")
    } else if any(&["shoot", "shooting", "fire", "firing", "recoil"]) {
        Some("shoot")
    } else if any(&["jump", "leap", "hop"]) {
        Some("jump")
    } else if any(&[
        "slash", "swipe", "punch", "swing", "melee", "attack", "strike",
    ]) {
        Some("melee")
    } else if any(&["sprint", "run", "charge"]) {
        Some(if zombie { "zombie_sprint" } else { "run" })
    } else if any(&["walk", "shamble", "march", "stroll", "move"]) {
        Some(if zombie { "zombie_walk" } else { "walk" })
    } else if any(&["idle", "breath", "stand", "wait"]) {
        Some(if zombie { "zombie_idle" } else { "idle" })
    } else {
        None
    };
    Ok(got.map(str::to_string))
}

type Curl = Vec<(String, [f64; 3])>;

fn finger_curl(bones: &[Value], side: &str, curl: Num, thumb: Option<Num>) -> Result<Curl, String> {
    let need = [
        format!("hand_{side}"),
        format!("index1_{side}"),
        format!("pinky1_{side}"),
        format!("arm_{side}"),
        "root".into(),
    ];
    if !need.iter().all(|k| by(bones, k).is_some()) {
        return Ok(vec![]);
    }
    let b = |k: &str| by(bones, k).ok_or_else(|| key_err(k));
    let hand = b(&need[0])?;
    let h = sub3(
        arr3(getk(hand, "tail")?, false)?.0,
        arr3(getk(hand, "head")?, false)?.0,
    );
    let w0 = sub3(
        arr3(getk(b(&need[1])?, "head")?, false)?.0,
        arr3(getk(b(&need[2])?, "head")?, false)?.0,
    );
    let d = div3(h, norm(h) + 1e-9);
    let w1 = sub3(w0, mul3(d, dot(w0, d)));
    let w = div3(w1, norm(w1) + 1e-9);
    let left = item(getk(b(&need[3])?, "head")?, 0)?;
    let right = item(getk(b("root")?, "head")?, 0)?;
    let sgn = if gt(&left, &right)? { 1.0 } else { -1.0 };
    let pn = mul3(cross(w, d), -sgn);
    let mut out = vec![];
    for f in ["thumb", "index", "middle", "ring", "pinky"] {
        let amt = match (f, thumb) {
            ("thumb", Some(t)) => t,
            ("thumb", None) => Ok(curl.map_err(|_| te())? * 0.6),
            _ => curl,
        };
        for seg in [1, 2] {
            let Some(bn) = by(bones, &format!("{f}{seg}_{side}")) else {
                continue;
            };
            let (t, ti) = arr3(getk(bn, "tail")?, false)?;
            let (hh, hi) = arr3(getk(bn, "head")?, false)?;
            if ti && hi {
                return Err("UFuncTypeError: Cannot cast ufunc 'divide' output".into());
            }
            let fd = sub3(t, hh);
            let fd = div3(fd, norm(fd) + 1e-9);
            let k = cross(fd, pn);
            if norm(k) < 1e-6 {
                continue;
            }
            let k = div3(k, norm(k));
            let a = amt.map_err(|_| te())? * if seg == 2 { 1.15 } else { 1.0 };
            let name = getk(bn, "name")?.as_str().unwrap_or_default().to_string();
            out.push((name, euler(q_rotvec(mul3(k, rad(a.f()))))));
        }
    }
    Ok(out)
}

/// Port of `finger_curl_rotations` (`generators/humanoid_anims.py:214`).
///
/// `thumb` defaults to `None` in the source.
pub fn finger_curl_rotations(
    bones: serde_json::Value,
    side: serde_json::Value,
    curl: serde_json::Value,
    thumb: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let bones = rig(&bones)?;
    let thumb = thumb.filter(|t| !t.is_null()).map(|t| num(&t));
    let mut m = Map::new();
    for (k, e) in finger_curl(&bones, &py_str(&side), num(&curl), thumb)? {
        m.insert(k, vals3(e));
    }
    Ok(Value::Object(m))
}

fn rad_num(n: Num) -> Result<f64, String> {
    match n {
        Ok(v) => Ok(rad(v.f())),
        Err(true) => Err("UFuncTypeError: ufunc 'radians' did not contain a loop".into()),
        Err(false) => Err("TypeError: loop of ufunc does not support argument 0".into()),
    }
}

type Pair = ([f64; 3], [f64; 3]);

fn arm_pose(
    bones: &[Value],
    side: &str,
    pitch: Num,
    out: Num,
    bend: Num,
    out2: Option<Num>,
) -> Result<Pair, String> {
    let b = |k: String| by(bones, &k).ok_or_else(|| key_err(&k));
    let ua = b(format!("arm_{side}"))?;
    let fa = b(format!("forearm_{side}"))?;
    let left = item(getk(ua, "head")?, 0)?;
    let right = item(getk(b("root".into())?, "head")?, 0)?;
    let s = if gt(&left, &right)? { 1.0 } else { -1.0 };
    let rest_u = sub3(
        arr3(getk(ua, "tail")?, true)?.0,
        arr3(getk(ua, "head")?, true)?.0,
    );
    let rest_f = sub3(
        arr3(getk(fa, "tail")?, true)?.0,
        arr3(getk(fa, "head")?, true)?.0,
    );
    let (o, p) = (rad_num(out)?, rad_num(pitch)?);
    let up = [s * o.sin(), -o.cos() * p.cos(), o.cos() * p.sin()];
    let o2 = rad_num(match out2 {
        None => Ok(out.unwrap_or(N::I(0)) * 0.5),
        Some(v) => v,
    })?;
    let p2 = rad_num(Ok(pitch.unwrap_or(N::I(0)) + bend.map_err(|_| te())?))?;
    let fo = [s * o2.sin(), -o2.cos() * p2.cos(), o2.cos() * p2.sin()];
    let (up, fo) = (div3(up, norm(up)), div3(fo, norm(fo)));
    let r_u = min_rot(rest_u, up);
    let r_fw = q_mul(min_rot(q_apply(r_u, rest_f), fo), r_u);
    let r_fl = q_mul(q_inv(r_u), r_fw);
    Ok((euler(r_u), euler(r_fl)))
}

/// Port of `arm_pose_euler` (`generators/humanoid_anims.py:275`).
///
/// `out2` defaults to `None` in the source.
pub fn arm_pose_euler(
    bones: serde_json::Value,
    side: serde_json::Value,
    pitch: serde_json::Value,
    out: serde_json::Value,
    bend: serde_json::Value,
    out2: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let bones = rig(&bones)?;
    let out2 = out2.filter(|v| !v.is_null()).map(|v| num(&v));
    let (u, f) = arm_pose(
        &bones,
        &py_str(&side),
        num(&pitch),
        num(&out),
        num(&bend),
        out2,
    )?;
    Ok(json!({"$tuple": [vals3(u), vals3(f)]}))
}

// ---- build_humanoid_clip ----------------------------------------------------------------------

fn pad(mut v: Vec<N>) -> Vec<N> {
    v.resize(6.max(v.len()), N::F(0.0));
    v
}

fn cmp_pt(a: &(N, Vec<N>), b: &(N, Vec<N>)) -> Ordering {
    let c = |x: N, y: N| x.f().partial_cmp(&y.f()).unwrap_or(Ordering::Equal);
    c(a.0, b.0).then_with(|| {
        a.1.iter()
            .zip(&b.1)
            .map(|(x, y)| c(*x, *y))
            .find(|o| o.is_ne())
            .unwrap_or(Ordering::Equal)
    })
}

/// `_cyclic`: phase-shift a looping channel and close it at 0 and 1.
fn cyclic(chan: Chan, shift: f64) -> Chan {
    let mut pts: Chan = chan
        .into_iter()
        .map(|(p, v)| {
            let m = (p.f() + shift) % 1.0;
            let m = if m == 0.0 {
                0.0
            } else if m < 0.0 {
                m + 1.0
            } else {
                m
            };
            (N::F(m), pad(v))
        })
        .collect();
    pts.sort_by(cmp_pt);
    let (first_p, first_v) = (pts[0].0.f(), pts[0].1.clone());
    let (last_p, last_v) = (pts[pts.len() - 1].0.f(), pts[pts.len() - 1].1.clone());
    let gap = (1.0 - last_p) + first_p;
    let edge: Vec<N> = if gap > 1e-6 {
        let f = (1.0 - last_p) / gap;
        last_v
            .iter()
            .zip(&first_v)
            .map(|(x, y)| *x + (*y - *x) * f)
            .collect()
    } else {
        first_v
    };
    let mut out = vec![(N::F(0.0), edge.clone())];
    out.extend(
        pts.into_iter()
            .filter(|(p, _)| 1e-6 < p.f() && p.f() < 1.0 - 1e-6),
    );
    out.push((N::F(1.0), edge));
    out
}

fn once(chan: Chan) -> Chan {
    let mut pts: Chan = chan.into_iter().map(|(p, v)| (p, pad(v))).collect();
    pts.sort_by(cmp_pt);
    pts
}

struct Clip<'a> {
    bones: &'a [Value],
    names: Vec<String>,
    is_2d: bool,
    s: f64,
    dur: Option<N>,
    tracks: Vec<(String, Vec<Value>)>,
    err: Option<String>,
}

impl Clip<'_> {
    fn has(&self, b: &str) -> bool {
        self.names.iter().any(|n| n == b)
    }
    fn free(&self, b: &str) -> bool {
        self.has(b) && !self.tracks.iter().any(|t| t.0 == b)
    }
    fn put(&mut self, bone: &str, chan: Chan, lp: bool, shift: f64) {
        if !self.has(bone) || self.err.is_some() {
            return;
        }
        let pts = if lp { cyclic(chan, shift) } else { once(chan) };
        let Some(dur) = self.dur else {
            self.err = Some("TypeError: can't multiply sequence by non-int".into());
            return;
        };
        let (s, is_2d) = (self.s, self.is_2d);
        let keys: Vec<Value> = pts
            .into_iter()
            .map(|(p, v)| {
                let t = rnd(p * dur, 4);
                if is_2d {
                    let pos = [rnd(v[3], 4), rnd(v[4], 4), json!(0.0)];
                    json!({"t": t, "rot": [0.0, 0.0, rnd(v[2], 2)], "pos": pos})
                } else {
                    let rot = [rnd(v[0], 2), rnd(v[1], 2), rnd(v[2], 2)];
                    let pos = [rnd(v[3] * s, 4), rnd(v[4] * s, 4), rnd(v[5] * s, 4)];
                    json!({"t": t, "rot": rot, "pos": pos})
                }
            })
            .collect();
        match self.tracks.iter_mut().find(|t| t.0 == bone) {
            Some(t) => t.1 = keys,
            None => self.tracks.push((bone.to_string(), keys)),
        }
    }
    fn p(&mut self, b: &str, c: Chan) {
        self.put(b, c, true, 0.0)
    }
    fn ps(&mut self, b: &str, c: Chan, shift: f64) {
        self.put(b, c, true, shift)
    }
    fn po(&mut self, b: &str, c: Chan) {
        self.put(b, c, false, 0.0)
    }
    fn check(&self) -> Result<(), String> {
        self.err.clone().map_or(Ok(()), Err)
    }
}

/// `max(ys)` (or `min`): keeps the first unless a later one is greater (smaller).
fn pick(ys: &[Value], want_max: bool) -> Result<Value, String> {
    let mut cur = ys[0].clone();
    for y in &ys[1..] {
        if (want_max && gt(y, &cur)?) || (!want_max && gt(&cur, y)?) {
            cur = y.clone();
        }
    }
    Ok(cur)
}

/// `_scale_rig`: (pelvis height, total height).
fn scale_rig(bones: &[Value], is_2d: bool) -> Result<(f64, f64), String> {
    let mut ys = vec![];
    if is_2d {
        for b in bones {
            for k in ["head", "tail"] {
                if let Some(p) = dict_get(b, k).filter(|p| py_truthy(p)) {
                    ys.push(item(p, 1)?);
                }
            }
        }
        let h = if ys.is_empty() {
            0.8
        } else {
            nsub(&pick(&ys, true)?, &pick(&ys, false)?)?.f()
        };
        return Ok((h * 0.5, h));
    }
    let default = json!([0, 0.9, 0]);
    let root = by(bones, "root")
        .and_then(|r| dict_get(r, "head"))
        .filter(|h| py_truthy(h))
        .unwrap_or(&default);
    let pelvis = py_float(&item(root, 1)?)?;
    for b in bones {
        for k in ["head", "tail"] {
            if let Some(p) = dict_get(b, k).filter(|p| py_truthy(p))
                && plen(p)? > 1
            {
                ys.push(item(p, 1)?);
            }
        }
    }
    let top = if ys.is_empty() {
        1.7
    } else {
        py_float(&pick(&ys, true)?)?
    };
    Ok((py_max(0.3, pelvis), py_max(0.6, top)))
}

/// `_rest_reach_deg`.
fn rest_reach(bones: &[Value]) -> Result<f64, String> {
    let mut vals = vec![];
    for side in ["l", "r"] {
        let Some(b) = by(bones, &format!("arm_{side}")) else {
            continue;
        };
        let Some(h) = dict_get(b, "head").filter(|h| py_truthy(h)) else {
            continue;
        };
        if plen(h)? != 3 {
            continue;
        }
        let tail = getk(b, "tail")?;
        let dy = nsub(&item(tail, 1)?, &item(h, 1)?)?;
        let dz = nsub(&item(tail, 2)?, &item(h, 2)?)?;
        vals.push(py_max(dz.f(), 0.0).atan2(py_max((-dy).f(), 1e-6)) * (180.0 / PI));
    }
    Ok(if vals.is_empty() {
        0.0
    } else {
        vals.iter().fold(0.0, |a, v| a + v) / vals.len() as f64
    })
}

/// Port of `build_humanoid_clip` (`generators/humanoid_anims.py:96`).
///
/// `dimension` defaults to `"3d"` in the source.
///
/// `duration` defaults to `1.0` in the source.
pub fn build_humanoid_clip(
    clip_id: serde_json::Value,
    bones: serde_json::Value,
    dimension: Option<serde_json::Value>,
    duration: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let duration = duration.unwrap_or(json!(1.0));
    let bones = rig(&bones)?;
    let names = bones
        .iter()
        .filter_map(|b| {
            dict_get(b, "name")
                .and_then(Value::as_str)
                .map(str::to_string)
        })
        .collect();
    let is_2d = dimension.as_ref().and_then(Value::as_str) == Some("2d");
    let (pelvis, height) = scale_rig(&bones, is_2d)?;
    let s = height / 1.75;
    let cid = clip_id.as_str().unwrap_or("\u{0}");
    let dur = N::from_value(&duration);
    let mut c = Clip {
        bones: &bones,
        names,
        is_2d,
        s,
        dur,
        tracks: vec![],
        err: None,
    };
    let loop_ = [
        "idle",
        "zombie_idle",
        "walk",
        "zombie_walk",
        "run",
        "zombie_sprint",
    ]
    .contains(&cid);
    let reach = if is_2d { 0.0 } else { rest_reach(&bones)? };
    if is_2d {
        build_2d(cid, &mut c);
    } else if ["walk", "run", "zombie_walk", "zombie_sprint"].contains(&cid) {
        locomotion_3d(cid, &mut c, reach);
    } else {
        clips_3d(cid, &mut c, reach, pelvis, s);
    }
    c.check()?;
    if !is_2d && c.has("forearm_l") && c.has("forearm_r") {
        arms_3d(cid, &mut c, loop_)?;
    }
    if !is_2d {
        secondary_3d(cid, &mut c, loop_)?;
    }
    c.check()?;
    let mut tracks = Map::new();
    for (b, keys) in c.tracks {
        tracks.insert(b, Value::Array(keys));
    }
    let d = bridge_float(py_float(&duration)?);
    Ok(json!({"duration": d, "loop": loop_, "tracks": tracks, "clip_id": clip_id}))
}

#[rustfmt::skip]
fn clips_3d(cid: &str, c: &mut Clip, reach: f64, pelvis: f64, s: f64) {
    match cid {
        "idle" | "zombie_idle" => {
            let z = cid == "zombie_idle";
            let lean = f64::from(if z { 16 } else { 0 });
            c.p("root", ch![(0, [0, 0, -1, 0, 0, 0]), (0.5, [0, 0, 1, 0, -0.008, 0])]);
            c.ps("spine", ch![(0, [lean + 1.5, 0, 0]), (0.5, [lean - 1.0, 0, 0])], 0.08);
            let zi = |a: i32, b: i32| if z { a } else { b };
            c.p("head", ch![(0, [zi(8, 0), 0, zi(10, 0)]), (0.3, [zi(6, 1), 7, zi(12, 0)]), (0.55, [zi(8, 0), 5, zi(8, 0)]), (0.8, [zi(6, -1), -5, zi(10, 0)])]);
            let arm = if z { N::F(-70.0 + reach) } else { N::I(0) };
            c.ps("arm_l", ch![(0, [arm, 0, 0]), (0.5, [arm - 4, 0, 0])], 0.12);
            c.ps("arm_r", ch![(0, [arm + 6, 0, 0]), (0.5, [arm + 1, 0, 0])], 0.3);
            c.p("leg_l", ch![(0, [0, 0, 0]), (0.5, [-1.5, 0, 0])]);
            c.p("shin_l", ch![(0, [3, 0, 0]), (0.5, [5, 0, 0])]);
        }
        "shoot" => {
            c.po("spine", ch![(0, [4, -10, 0]), (0.07, [0, -12, 0]), (0.22, [5, -9, 0]), (1, [4, -10, 0])]);
            c.po("head", ch![(0, [6, 8, 0]), (0.1, [3, 9, 0]), (0.3, [6, 8, 0]), (1, [6, 8, 0])]);
            c.po("arm_r", ch![(0, [-72, 0, 0]), (0.06, [-81, 0, 0]), (0.2, [-70, 0, 0]), (0.4, [-72, 0, 0]), (1, [-72, 0, 0])]);
            c.po("arm_l", ch![(0, [-82, 22, 0]), (0.07, [-90, 22, 0]), (0.22, [-80, 22, 0]), (0.42, [-82, 22, 0]), (1, [-82, 22, 0])]);
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.06, [-1.5, 0, 0, 0, 0, -0.025]), (0.3, [0.4, 0, 0, 0, 0, 0.004]), (1, [0, 0, 0, 0, 0, 0])]);
        }
        "reload" => {
            c.po("arm_r", ch![(0, [-72, 0, 0]), (0.15, [-48, -10, 0]), (0.6, [-50, -12, 0]), (0.66, [-54, -12, 0]), (0.9, [-52, -8, 0]), (1, [-72, 0, 0])]);
            c.po("arm_l", ch![(0, [-82, 22, 0]), (0.14, [-60, 15, 0]), (0.3, [-12, 5, 8]), (0.4, [-14, 5, 8]), (0.55, [-58, 20, 0]),
                              (0.62, [-64, 22, 0]), (0.74, [-70, -10, 0]), (0.8, [-58, -16, 0]), (0.9, [-76, 18, 0]), (1, [-82, 22, 0])]);
            c.po("spine", ch![(0, [4, -10, 0]), (0.15, [10, -18, 0]), (0.62, [13, -16, 0]), (0.8, [9, -12, 0]), (1, [4, -10, 0])]);
            c.po("head", ch![(0, [6, 8, 0]), (0.18, [22, -4, 0]), (0.6, [24, -6, 0]), (0.82, [14, 0, 0]), (1, [6, 8, 0])]);
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.62, [0, 0, 0, 0, -0.01, 0]), (0.66, [0, 0, 0, 0, 0, 0]), (0.8, [0, 0, 0, 0, -0.008, 0]), (1, [0, 0, 0, 0, 0, 0])]);
        }
        "jump" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.15, [12, 0, 0, 0, -0.14, 0]), (0.3, [-4, 0, 0, 0, 0.12, 0.04]), (0.5, [2, 0, 0, 0, 0.45, 0.1]),
                             (0.72, [0, 0, 0, 0, 0.18, 0.16]), (0.82, [14, 0, 0, 0, -0.15, 0.2]), (0.92, [4, 0, 0, 0, -0.03, 0.2]), (1, [0, 0, 0, 0, 0, 0.2])]);
            for (side, off) in [("l", 0.0), ("r", 0.02)] {
                let l = side == "l";
                c.po(&format!("leg_{side}"), ch![(0, [0, 0, 0]), (0.15 + off, [-38, 0, 0]), (0.3 + off, [6, 0, 0]), (0.5 + off, [if l { -42 } else { -18 }, 0, 0]),
                                                 (0.74, [-14, 0, 0]), (0.82 + off, [-42, 0, 0]), (1, [0, 0, 0])]);
                c.po(&format!("shin_{side}"), ch![(0, [3, 0, 0]), (0.15 + off, [62, 0, 0]), (0.3 + off, [6, 0, 0]), (0.5 + off, [if l { 78 } else { 38 }, 0, 0]),
                                                  (0.74, [14, 0, 0]), (0.82 + off, [70, 0, 0]), (1, [3, 0, 0])]);
                c.po(&format!("arm_{side}"), ch![(0, [0, 0, 0]), (0.15 + off, [32, 0, 0]), (0.32 + off, [-95, 0, 0]), (0.5 + off, [-80, 0, 0]),
                                                 (0.82 + off, [-28, 0, 0]), (0.9 + off, [-10, 0, 0]), (1, [0, 0, 0])]);
            }
            c.po("spine", ch![(0, [0, 0, 0]), (0.15, [18, 0, 0]), (0.32, [-6, 0, 0]), (0.5, [4, 0, 0]), (0.84, [20, 0, 0]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.18, [-10, 0, 0]), (0.36, [6, 0, 0]), (0.86, [-12, 0, 0]), (1, [0, 0, 0])]);
        }
        "death" => {
            let drop = -(pelvis - 0.13) / s;
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.1, [-10, 6, 0, 0, 0.01, -0.06]), (0.35, [14, 10, 4, 0, drop * 0.42, -0.04]),
                             (0.62, [78, 8, 8, 0, drop * 0.92, 0.32]), (0.72, [92, 6, 9, 0, drop * 1.02, 0.4]),
                             (0.82, [86, 6, 9, 0, drop * 0.96, 0.41]), (1, [90, 6, 9, 0, drop, 0.42])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.1, [-16, 8, 0]), (0.35, [26, 4, 0]), (0.62, [10, -4, 0]), (0.75, [-4, 0, 0]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.13, [-24, 10, 0]), (0.4, [32, 0, 6]), (0.65, [-18, 0, 10]), (0.78, [6, 18, 14]), (1, [2, 24, 16])]);
            for (side, off) in [("l", 0.0), ("r", 0.04)] {
                let l = side == "l";
                c.po(&format!("leg_{side}"), ch![(0, [0, 0, 0]), (0.35 + off, [-62, 0, 0]), (0.62 + off, [-20, 0, 0]), (1, [if l { -6 } else { 4 }, 0, 0])]);
                c.po(&format!("shin_{side}"), ch![(0, [3, 0, 0]), (0.35 + off, [95, 0, 0]), (0.62 + off, [45, 0, 0]), (1, [if l { 18 } else { 30 }, 0, 0])]);
                c.po(&format!("arm_{side}"), ch![(0, [0, 0, 0]), (0.12 + off, [-35, 0, 0]), (0.4 + off, [-20, 0, 0]), (0.62 + off, [-120, 0, 0]),
                                                 (0.74 + off, [-150, 0, 0]), (1, [if l { -158 } else { -140 }, 0, 0])]);
            }
        }
        "hit_react" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.15, [-6, 8, 0, 0, 0, -0.05]), (0.55, [1, -2, 0, 0, 0, -0.03]), (1, [0, 0, 0, 0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.17, [-14, 12, 0]), (0.55, [3, -3, 0]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.2, [-18, 10, 6]), (0.6, [4, -2, 0]), (1, [0, 0, 0])]);
            c.po("arm_l", ch![(0, [0, 0, 0]), (0.2, [-28, 0, 0]), (1, [0, 0, 0])]);
            c.po("arm_r", ch![(0, [0, 0, 0]), (0.22, [-20, 0, 0]), (1, [0, 0, 0])]);
        }
        "stagger_heavy" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.14, [-18, 12, 4, 0, -0.06, -0.22]), (0.42, [-24, -10, -5, 0, -0.10, -0.34]), (0.72, [-8, 4, 2, 0, -0.03, -0.12]), (1, [0, 0, 0, 0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.16, [-28, 16, 6]), (0.45, [-18, -12, -4]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.12, [-38, 22, 10]), (0.48, [16, -14, -8]), (1, [0, 0, 0])]);
            c.po("arm_l", ch![(0, [0, 0, 0]), (0.18, [-18, 0, 42]), (0.55, [12, 0, 18]), (1, [0, 0, 0])]);
            c.po("arm_r", ch![(0, [0, 0, 0]), (0.18, [-22, 0, -46]), (0.55, [10, 0, -16]), (1, [0, 0, 0])]);
        }
        "roar" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.22, [-6, 0, 0, 0, -0.05, 0]), (0.52, [-12, 0, 0, 0, 0.03, 0]), (0.78, [-8, 0, 0, 0, 0.01, 0]), (1, [0, 0, 0, 0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.22, [14, 0, 0]), (0.50, [-26, 0, 0]), (0.75, [-20, 3, 0]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.24, [10, 0, 0]), (0.48, [-34, -8, 6]), (0.72, [-30, 8, -6]), (1, [0, 0, 0])]);
            c.po("arm_l", ch![(0, [0, 0, 0]), (0.24, [10, 0, -12]), (0.50, [-14, 0, 36]), (0.78, [-10, 0, 28]), (1, [0, 0, 0])]);
            c.po("arm_r", ch![(0, [0, 0, 0]), (0.24, [10, 0, 12]), (0.50, [-14, 0, -36]), (0.78, [-10, 0, -28]), (1, [0, 0, 0])]);
        }
        "melee" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.3, [-4, -14, 0, 0, -0.02, -0.03]), (0.42, [8, 18, 0, 0, -0.04, 0.12]), (0.6, [6, 22, 0, 0, -0.03, 0.1]), (1, [0, 0, 0, 0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.3, [-6, -32, 0]), (0.42, [12, 34, 0]), (0.6, [10, 38, 0]), (1, [0, 0, 0])]);
            c.po("arm_r", ch![(0, [0, 0, 0]), (0.3, [-110, -55, 0]), (0.36, [-115, -62, 0]), (0.45, [-80, 50, 0]), (0.62, [-50, 62, 0]), (1, [0, 0, 0])]);
            c.po("arm_l", ch![(0, [0, 0, 0]), (0.3, [-40, 20, 0]), (0.45, [10, 0, 0]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.32, [4, -10, 0]), (0.47, [6, 16, 0]), (1, [0, 0, 0])]);
            c.po("leg_l", ch![(0, [0, 0, 0]), (0.3, [-8, 0, 0]), (0.42, [-30, 0, 0]), (0.7, [-22, 0, 0]), (1, [0, 0, 0])]);
            c.po("shin_l", ch![(0, [3, 0, 0]), (0.42, [24, 0, 0]), (1, [3, 0, 0])]);
            c.po("leg_r", ch![(0, [0, 0, 0]), (0.42, [14, 0, 0]), (1, [0, 0, 0])]);
        }
        _ => {}
    }
}

#[rustfmt::skip]
fn locomotion_3d(cid: &str, c: &mut Clip, reach: f64) {
    let run = cid == "run" || cid == "zombie_sprint";
    let zombie = cid.starts_with("zombie");
    let amp = if run { 40.0 } else { 26.0 };
    let knee = if run { 88.0 } else { 55.0 };
    let bob = if run { 0.06 } else { 0.03 };
    let lean = if zombie { if run { 24 } else { 18 } } else if run { 12 } else { 3 };
    let leg = ch![(0, [-amp, 0, 0]), (0.25, [amp * 0.1, 0, 0]), (0.5, [amp, 0, 0]), (0.75, [-amp * 0.35, 0, 0])];
    let shin = ch![(0, [5, 0, 0]), (0.1, [if run { 30 } else { 14 }, 0, 0]), (0.25, [6, 0, 0]), (0.5, [12, 0, 0]),
                   (0.65, [knee, 0, 0]), (0.8, [knee * 0.55, 0, 0]), (0.92, [10, 0, 0])];
    if zombie && !run {
        let drag_leg = ch![(0, [-amp * 0.55, 0, 6]), (0.3, [0, 0, 6]), (0.55, [amp * 0.7, 0, 4]), (0.82, [-amp * 0.2, 0, 6])];
        let drag_shin = ch![(0, [8, 0, 0]), (0.3, [10, 0, 0]), (0.6, [12, 0, 0]), (0.72, [24, 0, 0]), (0.9, [12, 0, 0])];
        c.p("leg_l", leg);
        c.p("shin_l", shin);
        c.ps("leg_r", drag_leg, 0.5);
        c.ps("shin_r", drag_shin, 0.5);
        c.p("root", ch![(0, [0, 0, -4, 0, -0.04, 0]), (0.25, [0, 3, -1, 0, 0.015, 0]), (0.5, [0, 0, 5, 0, -0.055, 0]),
                        (0.62, [0, -2, 6, 0, -0.045, 0]), (0.8, [0, -3, 1, 0, 0.01, 0])]);
        c.ps("spine", ch![(0, [lean, 4, 3]), (0.5, [lean + 3, -3, -5])], 0.06);
        c.ps("head", ch![(0, [10, 6, 12]), (0.3, [6, 2, 16]), (0.55, [12, -4, 9]), (0.85, [7, 3, 14])], 0.12);
        c.ps("arm_l", ch![(0, [-72.0 + reach, 0, 0]), (0.5, [-62.0 + reach, 0, 0])], 0.1);
        c.ps("arm_r", ch![(0, [-60.0 + reach, 0, 0]), (0.35, [-74.0 + reach, 0, 0]), (0.7, [-66.0 + reach, 0, 0])], 0.2);
        return;
    }
    c.p("leg_l", leg.clone());
    c.p("shin_l", shin.clone());
    c.ps("leg_r", leg, 0.5);
    c.ps("shin_r", shin, 0.5);
    let flight = if run { 0.02 } else { 0.0 };
    c.p("root", ch![(0, [0, -3, -2, 0, -bob, 0]), (0.25, [0, 0, 0, 0, bob * 0.6 + flight, 0]),
                    (0.5, [0, 3, 2, 0, -bob, 0]), (0.75, [0, 0, 0, 0, bob * 0.6 + flight, 0])]);
    c.ps("spine", ch![(0, [lean, 5, 0]), (0.25, [lean - 1, 0, 0]), (0.5, [lean, -5, 0]), (0.75, [lean - 1, 0, 0])], 0.04);
    let hl = f64::from(-lean) * 0.5;
    c.ps("head", ch![(0, [hl, -3, 0]), (0.5, [hl, 3, 0])], 0.08);
    if zombie {
        c.ps("arm_l", ch![(0, [-82.0 + reach, 0, 0]), (0.5, [-62.0 + reach, 0, 0])], 0.08);
        c.ps("arm_r", ch![(0, [-62.0 + reach, 0, 0]), (0.5, [-86.0 + reach, 0, 0])], 0.08);
        return;
    }
    let arm_amp = if run { 34 } else { 16 };
    let base = if run { -18 } else { 0 };
    c.ps("arm_l", ch![(0, [base + arm_amp, 0, 0]), (0.5, [base - arm_amp, 0, 0])], 0.05);
    c.ps("arm_r", ch![(0, [base - arm_amp, 0, 0]), (0.5, [base + arm_amp, 0, 0])], 0.05);
}

#[rustfmt::skip]
fn build_2d(cid: &str, c: &mut Clip) {
    match cid {
        "walk" | "run" | "zombie_walk" | "zombie_sprint" => {
            let run = cid == "run" || cid == "zombie_sprint";
            let zombie = cid.starts_with("zombie");
            let lift = if run { 0.035 } else { 0.018 };
            let bob = if run { 0.022 } else { 0.012 };
            let zs = if zombie { 5 } else { 0 };
            let zh = if zombie { 10 } else { 0 };
            c.p("root", ch![(0, [0, 0, -2, 0, bob, 0]), (0.25, [0, 0, 0, 0, -bob * 0.5, 0]), (0.5, [0, 0, 2, 0, bob, 0]), (0.75, [0, 0, 0, 0, -bob * 0.5, 0])]);
            c.ps("spine", ch![(0, [0, 0, 2 + zs]), (0.5, [0, 0, -2 + zs])], 0.05);
            c.ps("head", ch![(0, [0, 0, -3 + zh]), (0.5, [0, 0, 3 + zh])], 0.1);
            c.p("leg_l", ch![(0, [0, 0, 3, 0, 0, 0]), (0.25, [0, 0, 1, 0, 0, 0]), (0.5, [0, 0, -2, 0, -lift * 0.3, 0]), (0.75, [0, 0, 4, 0, -lift, 0])]);
            c.ps("leg_r", ch![(0, [0, 0, -3, 0, 0, 0]), (0.25, [0, 0, -1, 0, 0, 0]), (0.5, [0, 0, 2, 0, -lift * 0.3, 0]), (0.75, [0, 0, -4, 0, -lift, 0])], 0.5);
            c.p("shin_l", ch![(0, [0, 0, 0]), (0.75, [0, 0, if run { -8 } else { -5 }])]);
            c.ps("shin_r", ch![(0, [0, 0, 0]), (0.75, [0, 0, if run { 8 } else { 5 }])], 0.5);
            let a = if run { 18 } else { 9 };
            let za = if zombie { -55 } else { 0 };
            let (af, zf) = (f64::from(a), f64::from(za));
            c.ps("arm_l", ch![(0, [0, 0, za + a]), (0.5, [0, 0, zf - af * 0.4])], 0.06);
            c.ps("arm_r", ch![(0, [0, 0, -zf + af * 0.4]), (0.5, [0, 0, -za - a])], 0.06);
            c.ps("forearm_l", ch![(0, [0, 0, 6]), (0.5, [0, 0, 14])], 0.12);
            c.ps("forearm_r", ch![(0, [0, 0, -14]), (0.5, [0, 0, -6])], 0.12);
        }
        "idle" | "zombie_idle" => {
            c.p("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.5, [0, 0, 0, 0, 0.006, 0])]);
            c.ps("spine", ch![(0, [0, 0, -1.5]), (0.5, [0, 0, 1.5])], 0.08);
            c.ps("head", ch![(0, [0, 0, 2]), (0.35, [0, 0, -3]), (0.7, [0, 0, 1])], 0.15);
            c.ps("arm_l", ch![(0, [0, 0, 3]), (0.5, [0, 0, 6])], 0.1);
            c.ps("arm_r", ch![(0, [0, 0, -3]), (0.5, [0, 0, -6])], 0.1);
        }
        "jump" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.15, [0, 0, 0, 0, 0.05, 0]), (0.3, [0, 0, 0, 0, -0.04, 0]), (0.5, [0, 0, 0, 0, -0.09, 0]),
                             (0.75, [0, 0, 0, 0, -0.03, 0]), (0.84, [0, 0, 0, 0, 0.05, 0]), (1, [0, 0, 0, 0, 0, 0])]);
            for (side, sg) in [("l", 1), ("r", -1)] {
                c.po(&format!("arm_{side}"), ch![(0, [0, 0, 0]), (0.15, [0, 0, -15 * sg]), (0.35, [0, 0, 110 * sg]), (0.6, [0, 0, 95 * sg]), (0.86, [0, 0, 20 * sg]), (1, [0, 0, 0])]);
                c.po(&format!("leg_{side}"), ch![(0, [0, 0, 0]), (0.15, [0, 0, 6 * sg]), (0.5, [0, 0, 12 * sg, 0, -0.03, 0]), (0.84, [0, 0, 8 * sg]), (1, [0, 0, 0])]);
            }
        }
        "shoot" => {
            c.po("arm_r", ch![(0, [0, 0, -80]), (0.07, [0, 0, -92]), (0.25, [0, 0, -78]), (0.45, [0, 0, -80]), (1, [0, 0, -80])]);
            c.po("forearm_r", ch![(0, [0, 0, 0]), (0.07, [0, 0, -10]), (0.3, [0, 0, 2]), (1, [0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.08, [0, 0, 3]), (0.4, [0, 0, 0]), (1, [0, 0, 0])]);
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.07, [0, 0, 0, 0.008, 0, 0]), (0.4, [0, 0, 0, 0, 0, 0]), (1, [0, 0, 0, 0, 0, 0])]);
        }
        "reload" => {
            c.po("arm_r", ch![(0, [0, 0, -30]), (0.15, [0, 0, -20]), (0.85, [0, 0, -22]), (1, [0, 0, -30])]);
            c.po("arm_l", ch![(0, [0, 0, 20]), (0.25, [0, 0, -5]), (0.4, [0, 0, -8]), (0.6, [0, 0, 35]), (0.66, [0, 0, 30]), (0.8, [0, 0, 40]), (1, [0, 0, 20])]);
            c.po("forearm_l", ch![(0, [0, 0, 0]), (0.25, [0, 0, 25]), (0.6, [0, 0, 60]), (0.8, [0, 0, 70]), (1, [0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.2, [0, 0, 8]), (0.75, [0, 0, 6]), (1, [0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.62, [0, 0, 3]), (0.68, [0, 0, 0]), (1, [0, 0, 0])]);
        }
        "melee" => {
            c.po("arm_r", ch![(0, [0, 0, 0]), (0.3, [0, 0, -140]), (0.36, [0, 0, -150]), (0.45, [0, 0, 30]), (0.62, [0, 0, 40]), (1, [0, 0, 0])]);
            c.po("forearm_r", ch![(0, [0, 0, 0]), (0.3, [0, 0, -40]), (0.45, [0, 0, 20]), (1, [0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.3, [0, 0, -8]), (0.45, [0, 0, 10]), (1, [0, 0, 0])]);
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.3, [0, 0, 0, 0.01, 0.01, 0]), (0.45, [0, 0, 0, -0.02, 0, 0]), (1, [0, 0, 0, 0, 0, 0])]);
        }
        "death" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.12, [0, 0, 6, 0, 0, 0]), (0.35, [0, 0, -10, 0, 0.08, 0]), (0.65, [0, 0, -82, 0.05, 0.22, 0]),
                             (0.75, [0, 0, -92, 0.06, 0.25, 0]), (0.85, [0, 0, -87, 0.06, 0.24, 0]), (1, [0, 0, -90, 0.06, 0.25, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.15, [0, 0, 15]), (0.7, [0, 0, -20]), (1, [0, 0, -12])]);
            for (side, sg) in [("l", 1), ("r", -1)] {
                c.po(&format!("arm_{side}"), ch![(0, [0, 0, 0]), (0.15, [0, 0, 30 * sg]), (0.7, [0, 0, -40 * sg]), (1, [0, 0, -30 * sg])]);
                c.po(&format!("leg_{side}"), ch![(0, [0, 0, 0]), (0.35, [0, 0, 10 * sg]), (1, [0, 0, 4 * sg])]);
            }
        }
        "hit_react" => {
            c.po("root", ch![(0, [0, 0, 0, 0, 0, 0]), (0.15, [0, 0, 6, 0.015, 0, 0]), (0.6, [0, 0, -1, 0, 0, 0]), (1, [0, 0, 0, 0, 0, 0])]);
            c.po("head", ch![(0, [0, 0, 0]), (0.2, [0, 0, 12]), (0.6, [0, 0, -2]), (1, [0, 0, 0])]);
            c.po("spine", ch![(0, [0, 0, 0]), (0.17, [0, 0, 6]), (1, [0, 0, 0])]);
        }
        _ => {}
    }
}

/// `_ARM_POSES` entry: (phase, pitch, out, bend, out2).
type Pose = (f64, f64, f64, f64, Option<f64>);

#[rustfmt::skip]
fn arm_poses(cid: &str) -> Vec<(&'static str, Vec<Pose>)> {
    macro_rules! ap {
        ($p:expr, $a:expr, $b:expr, $c:expr) => { (f64::from($p), f64::from($a), f64::from($b), f64::from($c), None) };
        ($p:expr, $a:expr, $b:expr, $c:expr, $d:expr) => { (f64::from($p), f64::from($a), f64::from($b), f64::from($c), Some(f64::from($d))) };
    }
    match cid {
        "idle" => vec![("l", vec![ap!(0, 4, 10, 12), ap!(0.5, 6, 11, 17)]), ("r", vec![ap!(0.25, 5, 10, 14), ap!(0.75, 3, 11, 10)])],
        "walk" => vec![("l", vec![ap!(0, -17, 9, 12), ap!(0.5, 21, 9, 32)]), ("r", vec![ap!(0, 21, 9, 32), ap!(0.5, -17, 9, 12)])],
        "run" => vec![("l", vec![ap!(0, -32, 11, 82), ap!(0.5, 48, 9, 100)]), ("r", vec![ap!(0, 48, 9, 100), ap!(0.5, -32, 11, 82)])],
        "zombie_idle" => vec![("l", vec![ap!(0, 78, 6, 10), ap!(0.5, 72, 7, 18)]), ("r", vec![ap!(0.2, 70, 8, 14), ap!(0.7, 76, 6, 8)])],
        "zombie_walk" => vec![("l", vec![ap!(0, 82, 6, 8), ap!(0.5, 72, 8, 16)]), ("r", vec![ap!(0.15, 68, 9, 20), ap!(0.6, 80, 5, 10)])],
        "zombie_sprint" => vec![("l", vec![ap!(0, 98, 10, 14), ap!(0.5, 68, 6, 26)]), ("r", vec![ap!(0, 68, 6, 26), ap!(0.5, 98, 10, 14)])],
        "shoot" => vec![
            ("r", vec![ap!(0, 45, 35, 70, -35), ap!(0.06, 52, 35, 64, -35), ap!(0.25, 44, 35, 71, -35), ap!(1, 45, 35, 70, -35)]),
            ("l", vec![ap!(0, 66, -4, 34, -24), ap!(0.07, 73, -4, 29, -24), ap!(0.25, 65, -4, 35, -24), ap!(1, 66, -4, 34, -24)])],
        "reload" => vec![
            ("r", vec![ap!(0, 45, 35, 70, -35), ap!(0.15, 30, 25, 82, -30), ap!(0.62, 32, 25, 80, -30), ap!(0.66, 34, 25, 78, -30),
                       ap!(0.9, 40, 30, 74, -33), ap!(1, 45, 35, 70, -35)]),
            ("l", vec![ap!(0, 66, -4, 34, -24), ap!(0.14, 50, 0, 50, -10), ap!(0.3, 8, 10, 45, 5), ap!(0.4, 10, 10, 45, 5),
                       ap!(0.55, 52, -6, 72, -30), ap!(0.62, 58, -6, 64, -30), ap!(0.74, 50, -12, 92, -40), ap!(0.8, 42, -8, 104, -36),
                       ap!(0.9, 64, -4, 38, -24), ap!(1, 66, -4, 34, -24)])],
        "jump" => vec![
            ("l", vec![ap!(0, 4, 10, 12), ap!(0.15, -36, 12, 22), ap!(0.32, 125, 15, 30), ap!(0.5, 105, 18, 45), ap!(0.82, 40, 22, 32), ap!(1, 4, 10, 12)]),
            ("r", vec![ap!(0, 4, 10, 12), ap!(0.17, -36, 12, 22), ap!(0.34, 125, 15, 30), ap!(0.52, 105, 18, 45), ap!(0.84, 40, 22, 32), ap!(1, 4, 10, 12)])],
        "death" => vec![
            ("l", vec![ap!(0, 4, 10, 12), ap!(0.12, 42, 32, 40), ap!(0.4, 18, 24, 18), ap!(0.62, 150, 22, 15), ap!(0.74, 170, 26, 10), ap!(1, 172, 30, 18)]),
            ("r", vec![ap!(0, 4, 10, 12), ap!(0.15, 30, 38, 50), ap!(0.44, 14, 26, 22), ap!(0.66, 140, 24, 18), ap!(0.78, 162, 30, 12), ap!(1, 160, 36, 24)])],
        "hit_react" => vec![
            ("l", vec![ap!(0, 4, 10, 12), ap!(0.2, 36, 22, 52), ap!(1, 4, 10, 12)]),
            ("r", vec![ap!(0, 4, 10, 12), ap!(0.22, 28, 26, 40), ap!(1, 4, 10, 12)])],
        "melee" => vec![
            ("r", vec![ap!(0, 4, 10, 12), ap!(0.3, -22, 38, 110), ap!(0.36, -26, 40, 115), ap!(0.44, 88, 8, 8, -4), ap!(0.6, 80, 4, 18), ap!(1, 4, 10, 12)]),
            ("l", vec![ap!(0, 4, 10, 12), ap!(0.3, 60, 5, 118, -30), ap!(0.45, 40, 10, 100, -20), ap!(1, 4, 10, 12)])],
        _ => vec![],
    }
}

/// The source writes phases 0 and 1 as int literals and the rest as floats.
fn phase(p: f64) -> N {
    if p == 0.0 || p == 1.0 {
        N::I(p as i64)
    } else {
        N::F(p)
    }
}

fn as_n(e: [f64; 3]) -> Vec<N> {
    e.iter().map(|x| N::F(*x)).collect()
}

fn arms_3d(cid: &str, c: &mut Clip, lp: bool) -> Result<(), String> {
    let n = |x: f64| -> Num { Ok(N::F(x)) };
    for (side, keys) in arm_poses(cid) {
        let (mut ua, mut fa) = (vec![], vec![]);
        for (ph, pitch, out, bend, out2) in keys {
            let (e_u, e_f) = arm_pose(c.bones, side, n(pitch), n(out), n(bend), out2.map(n))?;
            ua.push((phase(ph), as_n(e_u)));
            fa.push((phase(ph), as_n(e_f)));
        }
        c.put(&format!("arm_{side}"), ua, lp, 0.0);
        c.put(&format!("forearm_{side}"), fa, lp, 0.0);
        c.check()?;
    }
    Ok(())
}

fn hold(c: &mut Clip, bone: &str, v: Vec<N>, lp: bool) {
    if c.free(bone) {
        let chan = if lp {
            vec![(N::I(0), v)]
        } else {
            vec![(N::I(0), v.clone()), (N::I(1), v)]
        };
        c.put(bone, chan, lp, 0.0);
    }
}

fn fingers(
    c: &mut Clip,
    curl: i32,
    thumb: Option<i32>,
    keys: &[(f64, i32)],
    lp: bool,
) -> Result<(), String> {
    let th = thumb.map(|t| -> Num { Ok(N::from(t)) });
    for side in ["l", "r"] {
        c.check()?;
        if keys.is_empty() {
            for (bn, e) in finger_curl(c.bones, side, Ok(N::from(curl)), th)? {
                hold(c, &bn, as_n(e), lp);
            }
            continue;
        }
        let mut per: Vec<(String, Chan)> = vec![];
        for &(ph, k) in keys {
            for (bn, e) in finger_curl(c.bones, side, Ok(N::from(k)), th)? {
                match per.iter_mut().find(|x| x.0 == bn) {
                    Some(x) => x.1.push((phase(ph), as_n(e))),
                    None => per.push((bn, vec![(phase(ph), as_n(e))])),
                }
            }
        }
        for (bn, chan) in per {
            if c.free(&bn) {
                c.put(&bn, chan, lp, 0.0);
            }
        }
    }
    Ok(())
}

/// `_secondary_3d`: elbows, feet, neck and fingers on bones the clip left alone.
#[rustfmt::skip]
fn secondary_3d(cid: &str, c: &mut Clip, lp: bool) -> Result<(), String> {
    let nv = |a: i32| vec![N::from(a), N::I(0), N::I(0)];
    let head = c.tracks.iter().find(|t| t.0 == "head").map(|t| t.1.clone());
    if let Some(head) = head && c.free("neck") {
        let neck = head.iter().map(|k| {
            let r = k["rot"].as_array().cloned().unwrap_or_default();
            let rot: Vec<Value> = r.iter().map(|x| bridge_float(py_round_nd(x.as_f64().unwrap_or(0.0) * 0.4, 2))).collect();
            json!({"t": k["t"], "rot": rot, "pos": [0.0, 0.0, 0.0]})
        }).collect();
        c.tracks.push(("neck".into(), neck));
    }
    let r = |a: bool, x: i32, y: i32| if a { x } else { y };
    match cid {
        "walk" | "run" => {
            let run = cid == "run";
            if c.free("forearm_l") {
                c.ps("forearm_l", ch![(0, [r(run, -75, -12), 0, 0]), (0.5, [r(run, -95, -30), 0, 0])], 0.1);
                c.ps("forearm_r", ch![(0, [r(run, -95, -30), 0, 0]), (0.5, [r(run, -75, -12), 0, 0])], 0.1);
            }
            let foot = ch![(0, [r(run, -16, -14), 0, 0]), (0.1, [0, 0, 0]), (0.42, [6, 0, 0]), (0.55, [r(run, 34, 26), 0, 0]), (0.7, [-4, 0, 0]), (0.9, [-12, 0, 0])];
            if c.free("foot_l") {
                c.p("foot_l", foot.clone());
                c.ps("foot_r", foot, 0.5);
            }
            fingers(c, r(run, 28, 14), None, &[], lp)?;
        }
        "zombie_walk" | "zombie_sprint" => {
            hold(c, "forearm_l", nv(-6), lp);
            if c.free("forearm_r") {
                c.ps("forearm_r", ch![(0, [-4, 0, 0]), (0.5, [-14, 0, 0])], 0.2);
            }
            let foot = ch![(0, [-6, 0, 0]), (0.15, [0, 0, 0]), (0.55, [18, 0, 0]), (0.75, [4, 0, 0])];
            if c.free("foot_l") {
                c.p("foot_l", foot);
                c.ps("foot_r", ch![(0, [10, 0, 0]), (0.4, [6, 0, 0]), (0.6, [14, 0, 0])], 0.5);
            }
            fingers(c, 0, None, &[(0.0, 30), (0.5, 48)], lp)?;
        }
        "idle" | "zombie_idle" => {
            let z = cid == "zombie_idle";
            if c.free("forearm_l") {
                c.ps("forearm_l", ch![(0, [-10, 0, 0]), (0.5, [-14, 0, 0])], 0.15);
                c.ps("forearm_r", ch![(0, [-12, 0, 0]), (0.5, [-8, 0, 0])], 0.35);
            }
            fingers(c, 0, None, &[(0.0, r(z, 35, 14)), (0.5, r(z, 50, 20))], lp)?;
        }
        "shoot" | "reload" => {
            hold(c, "forearm_r", nv(-38), lp);
            if cid == "shoot" {
                hold(c, "forearm_l", nv(-30), lp);
                fingers(c, 68, Some(40), &[], lp)?;
            } else {
                if c.free("forearm_l") {
                    c.po("forearm_l", ch![(0, [-30, 0, 0]), (0.3, [-70, 0, 0]), (0.45, [-60, 0, 0]), (0.62, [-40, 0, 0]), (0.8, [-75, 0, 0]), (1, [-30, 0, 0])]);
                }
                fingers(c, 0, None, &[(0.0, 68), (0.28, 35), (0.42, 75), (0.6, 60), (0.78, 80), (1.0, 68)], lp)?;
            }
        }
        "jump" => {
            if c.free("forearm_l") {
                for sd in ["l", "r"] {
                    c.po(&format!("forearm_{sd}"), ch![(0, [-10, 0, 0]), (0.15, [-30, 0, 0]), (0.5, [-55, 0, 0]), (0.82, [-25, 0, 0]), (1, [-10, 0, 0])]);
                }
            }
            if c.free("foot_l") {
                for sd in ["l", "r"] {
                    c.po(&format!("foot_{sd}"), ch![(0, [0, 0, 0]), (0.15, [-10, 0, 0]), (0.3, [35, 0, 0]), (0.55, [20, 0, 0]), (0.78, [-15, 0, 0]), (0.84, [0, 0, 0]), (1, [0, 0, 0])]);
                }
            }
            fingers(c, 0, None, &[(0.0, 14), (0.3, 5), (0.82, 30), (1.0, 14)], lp)?;
        }
        "death" => {
            if c.free("forearm_l") {
                for sd in ["l", "r"] {
                    c.po(&format!("forearm_{sd}"), ch![(0, [0, 0, 0]), (0.12, [-40, 0, 0]), (0.62, [-10, 0, 0]), (1, [-22, 0, 0])]);
                }
            }
            if c.free("foot_l") {
                for sd in ["l", "r"] {
                    c.po(&format!("foot_{sd}"), ch![(0, [0, 0, 0]), (0.62, [30, 0, 0]), (1, [45, 0, 0])]);
                }
            }
            fingers(c, 0, None, &[(0.0, 14), (0.12, 0), (0.7, 40), (1.0, 28)], lp)?;
        }
        "hit_react" => {
            if c.free("forearm_l") {
                c.po("forearm_l", ch![(0, [0, 0, 0]), (0.2, [-35, 0, 0]), (1, [0, 0, 0])]);
            }
            fingers(c, 0, None, &[(0.0, 14), (0.2, 2), (1.0, 14)], lp)?;
        }
        "melee" => {
            if c.free("forearm_r") {
                c.po("forearm_r", ch![(0, [-10, 0, 0]), (0.3, [-100, 0, 0]), (0.45, [-15, 0, 0]), (0.62, [-25, 0, 0]), (1, [-10, 0, 0])]);
                c.po("forearm_l", ch![(0, [-10, 0, 0]), (0.3, [-60, 0, 0]), (1, [-10, 0, 0])]);
            }
            fingers(c, 0, None, &[(0.0, 14), (0.25, 95), (0.7, 95), (1.0, 14)], lp)?;
        }
        _ => {}
    }
    Ok(())
}
