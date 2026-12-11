//! The Rust port of `generators/humanoid_body.py` (the pure parts): lathed limb tubes, the
//! anatomical joint plan, finger points and the 36-bone skeleton. Vector maths follows numpy's
//! evaluation order (`v * a * b` is two array-by-scalar multiplies; dot products are sequential).
//! `add_tube`, `build_humanoid_body` and `ground_body` take a MeshBuilder and stay with that unit.

#![forbid(unsafe_code)]

use codeforge_web::nd::{bridge_float, bridged_number, np_decode, np_encode, py_round_nd};
use codeforge_web::pyval::{dict_get, is_dict};
use serde_json::{Map, Value, json};
use std::f64::consts::PI;

type V = [f64; 3];

fn add(a: V, b: V) -> V {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
fn sub(a: V, b: V) -> V {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn mul(a: V, s: f64) -> V {
    [a[0] * s, a[1] * s, a[2] * s]
}
fn dot(a: V, b: V) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn norm(a: V) -> f64 {
    dot(a, a).sqrt()
}
fn cross(a: V, b: V) -> V {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}
/// `_n`: `v / (norm(v) + 1e-9)`.
fn n(v: V) -> V {
    let d = norm(v) + 1e-9;
    [v[0] / d, v[1] / d, v[2] / d]
}

/// A 3-vector from a list or a bridged numpy array.
fn vec3(v: &Value) -> Result<V, String> {
    let vals: Vec<f64> = match np_decode(v) {
        Some((_, _, vals)) => vals,
        None => v
            .as_array()
            .ok_or("TypeError: expected a sequence of 3 numbers")?
            .iter()
            .map(|x| bridged_number(x).ok_or("TypeError: expected a number"))
            .collect::<Result<_, _>>()?,
    };
    match vals[..] {
        [x, y, z] => Ok([x, y, z]),
        _ => Err("ValueError: operands could not be broadcast together".into()),
    }
}
fn np3(v: V) -> Value {
    np_encode("float64", &[3], &v)
}

/// numpy `interp(x, xp, fp)` for one point.
fn interp(x: f64, xp: &[f64], fp: &[f64]) -> f64 {
    let last = xp.len() - 1;
    if x > xp[last] {
        return fp[last];
    }
    if x < xp[0] {
        return fp[0];
    }
    let j = xp.iter().rposition(|&v| v <= x).unwrap_or(0);
    if j == last || xp[j] == x {
        return fp[j];
    }
    let slope = (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]);
    slope * (x - xp[j]) + fp[j]
}

/// Port of `tube_mesh` (`generators/humanoid_body.py:31`).
#[allow(clippy::too_many_arguments)]
pub fn tube_mesh(
    a: serde_json::Value,
    b: serde_json::Value,
    profile: serde_json::Value,
    segments: Option<serde_json::Value>,
    rings: Option<serde_json::Value>,
    flat: Option<serde_json::Value>,
    thin: Option<serde_json::Value>,
    cap_a: Option<serde_json::Value>,
    cap_b: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    // Omitted arguments take the source defaults; an explicit None is used as Python uses it.
    let int_arg = |v: &Option<Value>, dflt: i64| -> Result<i64, String> {
        match v {
            None => Ok(dflt),
            Some(Value::Bool(b)) => Ok(i64::from(*b)),
            Some(x) => x.as_i64().ok_or_else(|| {
                "TypeError: 'NoneType' object cannot be interpreted as an integer".into()
            }),
        }
    };
    let truthy = |v: &Option<Value>| v.as_ref().is_none_or(codeforge_web::pyval::py_truthy);
    let (cap_a, cap_b) = (truthy(&cap_a), truthy(&cap_b));
    let thin_given: Option<f64> = match &thin {
        None => Some(1.0),
        Some(v) => bridged_number(v),
    };
    // A bare number broadcasts against a vector; two of them leave `d` a numpy scalar, which fails at
    // `f @ d` (ValueError) or at `d[2]` (IndexError) before the profile is read.
    let (a, b) = match (bridged_number(&a), bridged_number(&b)) {
        (Some(_), Some(_)) => {
            return Err(match flat.as_ref().filter(|v| !v.is_null()) {
                Some(_) => {
                    "ValueError: matmul: Input operand 1 does not have enough dimensions".into()
                }
                None => "IndexError: invalid index to scalar variable.".into(),
            });
        }
        (Some(x), None) => ([x; 3], vec3(&b)?),
        (None, Some(y)) => (vec3(&a)?, [y; 3]),
        (None, None) => (vec3(&a)?, vec3(&b)?),
    };
    let mut d = sub(b, a);
    let len = norm(d) + 1e-9;
    d = [d[0] / len, d[1] / len, d[2] / len];
    let mut thin = thin_given;
    let mut f = None;
    if let Some(fl) = flat.as_ref().filter(|v| !v.is_null()) {
        let fv = vec3(fl)?;
        let fv = sub(fv, mul(d, dot(fv, d)));
        if norm(fv) >= 1e-6 {
            f = Some(fv);
        }
    }
    let f = match f {
        Some(f) => f,
        None => {
            let r = if d[2].abs() < 0.9 {
                [0.0, 0.0, 1.0]
            } else {
                [1.0, 0.0, 0.0]
            };
            thin = Some(1.0);
            cross(d, r)
        }
    };
    let v = n(f);
    let u = cross(v, d);
    let mut ts = vec![];
    let mut rs = vec![];
    let profile = match &profile {
        Value::Array(v) => v.clone(),
        Value::Object(o) if o.contains_key("$tuple") => {
            o["$tuple"].as_array().cloned().unwrap_or_default()
        }
        _ => return Err("TypeError: profile must be a sequence of (t, radius)".into()),
    };
    for p in &profile {
        let pr = p
            .as_array()
            .or_else(|| p.get("$tuple").and_then(Value::as_array));
        let pr = pr
            .filter(|x| x.len() >= 2)
            .ok_or("IndexError: index out of range")?;
        ts.push(bridged_number(&pr[0]).ok_or("TypeError: expected a number")?);
        rs.push(bridged_number(&pr[1]).ok_or("TypeError: expected a number")?);
    }
    if ts.is_empty() {
        return Err("ValueError: array of sample points is empty".into());
    }
    let rad = |t: f64| interp(t, &ts, &rs);
    let mut st: Vec<V> = vec![];
    let zero = || "ZeroDivisionError: division by zero".to_string();
    if cap_a {
        let r0 = rad(0.0);
        for k in [4.0, 3.0, 2.0, 1.0] {
            let ph = k / 4.0 * (PI / 2.0);
            st.push([-r0 * ph.sin() * 0.85, r0 * ph.cos(), -ph.sin()]);
        }
    }
    let rings = int_arg(&rings, 10)?;
    for i in 0..=rings.max(-1) {
        if rings == 0 {
            return Err(zero());
        }
        let t = i as f64 / rings as f64;
        st.push([t * len, rad(t), 0.0]);
    }
    if cap_b {
        let r1 = rad(1.0);
        for k in [1.0, 2.0, 3.0, 4.0] {
            let ph = k / 4.0 * (PI / 2.0);
            st.push([len + r1 * ph.sin() * 0.85, r1 * ph.cos(), ph.sin()]);
        }
    }
    let seg = int_arg(&segments, 12)?;
    let (mut pos, mut nor, mut uv) = (vec![], vec![], vec![]);
    let denom = (st.len() as i64 - 1).max(1) as f64;
    for (si, &[ax, r, nw]) in st.iter().enumerate() {
        let c = add(a, mul(d, ax));
        for j in 0..=seg.max(-1) {
            if seg == 0 {
                return Err(zero());
            }
            let th = j as f64 / seg as f64 * 2.0 * PI;
            let (ct, sn) = (th.cos(), th.sin());
            let thin =
                thin.ok_or("TypeError: unsupported operand type(s) for *: 'float' and 'NoneType'")?;
            let p = add(c, mul(add(mul(u, ct), mul(v, sn * thin)), r));
            let radial = n(add(mul(u, ct), mul(v, sn / thin.max(0.2))));
            let nn = n(add(
                mul(radial, (1.0 - nw * nw).max(0.0).sqrt()),
                mul(d, nw),
            ));
            pos.extend(p.map(|x| x as f32 as f64));
            nor.extend(nn.map(|x| x as f32 as f64));
            uv.push(j as f64 / seg as f64);
            uv.push(si as f64 / denom);
        }
    }
    let uv: Vec<f64> = uv.iter().map(|&x| x as f32 as f64).collect();
    let mut idx = vec![];
    let row = seg + 1;
    for si in 0..(st.len() as i64 - 1).max(0) {
        for j in 0..seg.max(0) {
            let a0 = si * row + j;
            let b0 = a0 + row;
            idx.extend([a0, b0, a0 + 1, a0 + 1, b0, b0 + 1].map(|x| x as u32 as f64));
        }
    }
    let arr = |vals: &[f64], w: usize, dt: &str| {
        if vals.is_empty() {
            np_encode(dt, &[0], vals)
        } else {
            np_encode(dt, &[vals.len() / w, w], vals)
        }
    };
    Ok(json!({"$tuple": [
        arr(&pos, 3, "float32"),
        arr(&nor, 3, "float32"),
        arr(&uv, 2, "float32"),
        np_encode("uint32", &[idx.len()], &idx),
    ]}))
}

const SIDES: [(&str, f64); 2] = [("l", 1.0), ("r", -1.0)];

/// Port of `humanoid_joints` (`generators/humanoid_body.py:107`).
pub fn humanoid_joints(
    height: f64,
    style: Option<serde_json::Value>,
    build: f64,
) -> Result<serde_json::Value, String> {
    let h = height;
    let zombie = style.as_ref().and_then(Value::as_str) == Some("zombie");
    let mut j = Map::new();
    let lean = if zombie { 0.05 * h } else { 0.0 };
    let mut put = |k: String, v: V| {
        j.insert(k, np3(v));
    };
    put("pelvis".into(), [0.0, 0.53 * h, 0.0]);
    put("spine0".into(), [0.0, 0.62 * h, 0.006 * h]);
    put("neck0".into(), [0.0, 0.815 * h, lean]);
    put(
        "head0".into(),
        [
            0.0,
            0.868 * h,
            lean + if zombie { 0.035 * h } else { 0.004 * h },
        ],
    );
    put(
        "head1".into(),
        [
            0.0,
            0.99 * h,
            lean + if zombie { 0.05 * h } else { 0.008 * h },
        ],
    );
    for (side, s) in SIDES {
        let sh = [s * 0.122 * h * build, 0.80 * h, lean * 0.9];
        let (up, fo, palm, thumb) = if zombie {
            (
                n([s * 0.22, -0.18, 1.0]),
                n([s * 0.06, -0.05, 1.0]),
                [0.0, -1.0, 0.0],
                [-s, 0.0, 0.0],
            )
        } else {
            let ang = 38.0 * (PI / 180.0);
            let up = n([s * ang.sin(), -ang.cos(), 0.04]);
            (
                up,
                n(add(up, [0.0, 0.0, 0.2])),
                [-s, 0.0, 0.0],
                [0.0, 0.0, 1.0],
            )
        };
        let el = add(sh, mul(mul(up, 0.168), h));
        let wr = add(el, mul(mul(fo, 0.146), h));
        put(format!("shoulder_{side}"), sh);
        put(format!("elbow_{side}"), el);
        put(format!("wrist_{side}"), wr);
        put(format!("handdir_{side}"), fo);
        put(format!("palm_{side}"), palm);
        put(format!("thumbside_{side}"), thumb);
        let stag = if zombie { 0.035 * h * s } else { 0.0 };
        let bend = if zombie { 0.02 * h } else { 0.008 * h };
        put(
            format!("hip_{side}"),
            [s * 0.056 * h * build, 0.50 * h, stag * 0.3],
        );
        put(
            format!("knee_{side}"),
            [s * 0.06 * h * build, 0.275 * h, stag + bend],
        );
        put(
            format!("ankle_{side}"),
            [s * 0.062 * h * build, 0.05 * h, stag - 0.004 * h],
        );
        put(
            format!("toe_{side}"),
            [s * 0.066 * h * build, 0.014 * h, stag + 0.085 * h],
        );
    }
    Ok(Value::Object(j))
}

fn joint(j: &Value, k: &str) -> Result<V, String> {
    if !is_dict(j) {
        return Err("TypeError: joints must be a dict".into());
    }
    vec3(dict_get(j, k).ok_or_else(|| format!("KeyError: '{k}'"))?)
}

fn hand_frame(j: &Value, side: &str) -> Result<(V, V, V), String> {
    let d = n(joint(j, &format!("handdir_{side}"))?);
    let pn = joint(j, &format!("palm_{side}"))?;
    let pn = n(sub(pn, mul(d, dot(pn, d))));
    let w = joint(j, &format!("thumbside_{side}"))?;
    let w = sub(sub(w, mul(d, dot(w, d))), mul(pn, dot(w, pn)));
    let w = if norm(w) > 1e-6 {
        n(w)
    } else {
        n(cross(d, pn))
    };
    Ok((d, pn, w))
}

type Finger = (&'static str, [V; 3]);

fn fingers(j: &Value, side: &str, h: f64) -> Result<Vec<Finger>, String> {
    let (d, pn, w) = hand_frame(j, side)?;
    let wr = joint(j, &format!("wrist_{side}"))?;
    let knuckle = add(wr, mul(d, 0.056 * h));
    let mut out = vec![];
    for (f, spread, length) in [
        ("index", 0.016, 0.046),
        ("middle", 0.0055, 0.051),
        ("ring", -0.0055, 0.047),
        ("pinky", -0.0155, 0.037),
    ] {
        let back = if f == "pinky" { 0.004 * h } else { 0.0 };
        let base = sub(add(knuckle, mul(mul(w, spread), h)), mul(d, back));
        let fd = n(add(add(d, mul(mul(w, spread), 0.6)), mul(pn, 0.12)));
        let mid = add(base, mul(mul(mul(fd, length), h), 0.55));
        let tip = add(
            mid,
            mul(mul(mul(n(add(fd, mul(pn, 0.12))), length), h), 0.45),
        );
        out.push((f, [base, mid, tip]));
    }
    let tb = add(
        add(add(wr, mul(mul(d, 0.016), h)), mul(mul(w, 0.02), h)),
        mul(mul(pn, 0.006), h),
    );
    let td = n(add(add(mul(d, 0.75), mul(w, 0.6)), mul(pn, 0.25)));
    let tm = add(tb, mul(mul(td, 0.03), h));
    let tt = add(tm, mul(mul(n(add(td, mul(d, 0.3))), 0.026), h));
    out.push(("thumb", [tb, tm, tt]));
    Ok(out)
}

/// Port of `finger_points` (`generators/humanoid_body.py:156`).
pub fn finger_points(
    j: serde_json::Value,
    side: String,
    h: f64,
) -> Result<serde_json::Value, String> {
    let mut m = Map::new();
    for (f, p) in fingers(&j, &side, h)? {
        m.insert(f.into(), json!({"$tuple": p.map(np3)}));
    }
    Ok(Value::Object(m))
}

/// Port of `skeleton_from_joints` (`generators/humanoid_body.py:182`).
pub fn skeleton_from_joints(
    j: serde_json::Value,
    h: f64,
) -> Result<Vec<serde_json::Value>, String> {
    let p = |v: V| json!(v.map(|x| bridge_float(py_round_nd(x, 4))));
    let jt = |k: &str| joint(&j, k);
    let bone = |name: String, parent: Value, head: V, tail: V| json!({"name": name, "parent": parent, "head": p(head), "tail": p(tail)});
    let mut bones = vec![
        bone("root".into(), Value::Null, jt("pelvis")?, jt("spine0")?),
        bone("spine".into(), json!("root"), jt("spine0")?, jt("neck0")?),
        bone("neck".into(), json!("spine"), jt("neck0")?, jt("head0")?),
        bone("head".into(), json!("neck"), jt("head0")?, jt("head1")?),
    ];
    for (side, _) in SIDES {
        let k = |base: &str| format!("{base}_{side}");
        let wr = jt(&k("wrist"))?;
        let hand_tip = add(wr, mul(mul(n(jt(&k("handdir"))?), 0.056), h));
        bones.push(bone(
            k("arm"),
            json!("spine"),
            jt(&k("shoulder"))?,
            jt(&k("elbow"))?,
        ));
        bones.push(bone(k("forearm"), json!(k("arm")), jt(&k("elbow"))?, wr));
        bones.push(bone(k("hand"), json!(k("forearm")), wr, hand_tip));
        for (f, [b0, b1, b2]) in fingers(&j, side, h)? {
            bones.push(bone(format!("{f}1_{side}"), json!(k("hand")), b0, b1));
            bones.push(bone(
                format!("{f}2_{side}"),
                json!(format!("{f}1_{side}")),
                b1,
                b2,
            ));
        }
        bones.push(bone(
            k("leg"),
            json!("root"),
            jt(&k("hip"))?,
            jt(&k("knee"))?,
        ));
        bones.push(bone(
            k("shin"),
            json!(k("leg")),
            jt(&k("knee"))?,
            jt(&k("ankle"))?,
        ));
        bones.push(bone(
            k("foot"),
            json!(k("shin")),
            jt(&k("ankle"))?,
            jt(&k("toe"))?,
        ));
    }
    Ok(bones)
}
