//! The Rust port of `generators/humanoid_rig.py`: fit the 36-bone humanoid skeleton to a mesh and
//! compute chain-restricted smooth skin weights.
//!
//! numpy's arithmetic on this machine (numpy 1.26, OpenBLAS, AVX2 without AVX-512) is followed
//! exactly: float64 `(m,3) @ (3,)` (dgemv) is `fma(a2,v2, fma(a0,v0, a1*v1))` for m >= 2, float32
//! `(3,) @ (3,)` (sdot) sums float32-rounded products in double, float32 `(m,3) @ (3,)` and axis
//! sums run left to right, `argsort` is numpy's introsort (`aquicksort`), percentile is the
//! `linear` method with numpy's `_lerp`.

#![forbid(unsafe_code)]

use codeforge_web::nd::{bridged_number, np_decode, np_encode};
use codeforge_web::pyval::{dict_get, is_dict, py_iter};
use serde_json::{Map, Value, json};
use std::collections::HashMap;

type V = [f64; 3];

const HUMANOID_CORE: [&str; 16] = [
    "root", "spine", "neck", "head", "arm_l", "forearm_l", "hand_l", "arm_r", "forearm_r", "hand_r", "leg_l",
    "shin_l", "foot_l", "leg_r", "shin_r", "foot_r",
];

/// Port of `load_sidecar_skeleton` (`generators/humanoid_rig.py:20`).
pub fn load_sidecar_skeleton(glb_path: std::path::PathBuf) -> Result<Option<serde_json::Value>, String> {
    let stem = glb_path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let p = glb_path.with_file_name(format!("{stem}_skeleton.json"));
    if !p.exists() {
        return Ok(None);
    }
    let Ok(text) = std::fs::read_to_string(&p) else { return Ok(None) };
    let Ok(data) = serde_json::from_str::<Value>(&text) else { return Ok(None) };
    if !is_dict(&data) {
        return Ok(None);
    }
    Ok(dict_get(&data, "bones").filter(|b| codeforge_web::pyval::py_truthy(b)).map(|_| data.clone()))
}

/// An (n, 3) float array from nested lists or a bridged numpy array.
fn rows3(v: &Value) -> Result<Vec<V>, String> {
    if let Some((_, shape, vals)) = np_decode(v) {
        if shape.len() != 2 || shape[1] != 3 {
            return Err("ValueError: positions must be (n, 3)".into());
        }
        return Ok(vals.chunks(3).map(|c| [c[0], c[1], c[2]]).collect());
    }
    let mut out = vec![];
    for r in py_iter(v)? {
        let r = py_iter(&r)?;
        if r.len() != 3 {
            return Err("ValueError: setting an array element with a sequence. inhomogeneous shape".into());
        }
        let num = |x: &Value| bridged_number(x).ok_or("ValueError: could not convert to float");
        out.push([num(&r[0])?, num(&r[1])?, num(&r[2])?]);
    }
    Ok(out)
}

/// numpy `P[mask].mean(axis=0)` when at least 6 rows are selected (column sums left to right).
fn centroid(p: &[V], mask: impl Fn(usize) -> bool) -> Option<V> {
    let mut s = [0.0; 3];
    let mut n = 0usize;
    let mut first = true;
    for (i, r) in p.iter().enumerate() {
        if mask(i) {
            if first {
                s = *r;
                first = false;
            } else {
                for k in 0..3 {
                    s[k] += r[k];
                }
            }
            n += 1;
        }
    }
    (n >= 6).then(|| s.map(|x| x / n as f64))
}

/// numpy `percentile(a, q)` with the default `linear` method.
fn percentile(mut a: Vec<f64>, q: f64) -> f64 {
    a.sort_by(f64::total_cmp);
    let n = a.len();
    let virt = (n as f64 - 1.0) * (q / 100.0);
    let prev = virt.floor();
    let (lo, hi) = if virt >= (n - 1) as f64 {
        (n - 1, n - 1)
    } else if virt < 0.0 {
        (0, 0)
    } else {
        (prev as usize, prev as usize + 1)
    };
    let gamma = virt - prev;
    let (x, y) = (a[lo], a[hi]);
    let diff = y - x;
    if gamma >= 0.5 { y - diff * (1.0 - gamma) } else { x + diff * gamma }
}

/// numpy `median` of a float64 column.
fn median(mut a: Vec<f64>) -> f64 {
    a.sort_by(f64::total_cmp);
    let n = a.len();
    if n % 2 == 1 { a[n / 2] } else { (a[n / 2 - 1] + a[n / 2]) / 2.0 }
}

fn dgemv(r: V, v: V) -> f64 {
    r[2].mul_add(v[2], r[0].mul_add(v[0], r[1] * v[1]))
}

/// Port of `fit_humanoid_skeleton` (`generators/humanoid_rig.py:37`).
pub fn fit_humanoid_skeleton(positions: serde_json::Value, preset: String) -> Result<serde_json::Value, String> {
    let p = rows3(&positions)?;
    if p.is_empty() {
        return Err("ValueError: zero-size array to reduction operation minimum which has no identity".into());
    }
    let mut lo = p[0];
    let mut hi = p[0];
    for r in &p {
        for k in 0..3 {
            lo[k] = lo[k].min(r[k]);
            hi[k] = hi[k].max(r[k]);
        }
    }
    let h = match hi[1] - lo[1] {
        x if x == 0.0 => 1.0,
        x => x,
    };
    let cx = (lo[0] + hi[0]) * 0.5;
    let cz = median(p.iter().map(|r| r[2]).collect());
    let y: Vec<f64> = p.iter().map(|r| (r[1] - lo[1]) / h).collect();
    let dx: Vec<f64> = p.iter().map(|r| r[0] - cx).collect();
    let style = if preset == "zombie" { "zombie" } else { "soldier" };
    let joints = humanoid_body_rs::port::humanoid_joints(h, Some(json!(style)), 1.0)?;
    let mut jm: Vec<(String, V)> = vec![];
    for (k, v) in joints.as_object().ok_or("TypeError: joints")? {
        let (_, _, vals) = np_decode(v).ok_or("TypeError: joint")?;
        let v = [vals[0], vals[1], vals[2]];
        let dirlike = matches!(k.split('_').next(), Some("handdir" | "palm" | "thumbside"));
        jm.push((k.clone(), if dirlike { v } else { [v[0] + cx, v[1] + lo[1], v[2] + cz] }));
    }
    let mut j: HashMap<String, V> = jm.iter().cloned().collect();
    let order: Vec<String> = jm.into_iter().map(|(k, _)| k).collect();
    let put_xz = |j: &mut HashMap<String, V>, key: &str, c: Option<V>| {
        if let Some(c) = c {
            let cur = j[key];
            j.insert(key.into(), [c[0], cur[1], c[2]]);
        }
    };
    let n = p.len();
    let waist: Vec<usize> = (0..n).filter(|&i| y[i] > 0.56 && y[i] < 0.62 && dx[i].abs() < 0.2 * h).collect();
    let hw = if waist.len() > 10 { percentile(waist.iter().map(|&i| dx[i].abs()).collect(), 90.0) } else { 0.1 * h };
    let core = |i: usize| dx[i].abs() < hw * 1.05;
    put_xz(&mut j, "spine0", centroid(&p, |i| core(i) && y[i] > 0.6 && y[i] < 0.65));
    put_xz(&mut j, "neck0", centroid(&p, |i| core(i) && y[i] > 0.79 && y[i] < 0.83));
    put_xz(&mut j, "pelvis", centroid(&p, |i| core(i) && y[i] > 0.5 && y[i] < 0.56));
    if let Some(hd) = centroid(&p, |i| y[i] > 0.9) {
        let h0 = j["head0"];
        j.insert("head0".into(), [hd[0], h0[1], hd[2]]);
        j.insert("head1".into(), [hd[0], hi[1] - 0.005 * h, hd[2]]);
    }
    for (side, s) in [("l", 1.0f64), ("r", -1.0)] {
        let leg = |i: usize| y[i] < 0.48 && dx[i] * s > 0.0 && dx[i].abs() < hw * 1.1;
        put_xz(&mut j, &format!("hip_{side}"), centroid(&p, |i| leg(i) && y[i] > 0.42));
        put_xz(&mut j, &format!("knee_{side}"), centroid(&p, |i| leg(i) && y[i] > 0.25 && y[i] < 0.3));
        put_xz(&mut j, &format!("ankle_{side}"), centroid(&p, |i| leg(i) && y[i] > 0.04 && y[i] < 0.08));
        let feet: Vec<usize> = (0..n).filter(|&i| leg(i) && y[i] < 0.06).collect();
        if feet.len() > 6 {
            let zmax = feet.iter().map(|&i| p[i][2]).fold(f64::NEG_INFINITY, f64::max);
            let ax = j[&format!("ankle_{side}")][0];
            j.insert(format!("toe_{side}"), [ax, lo[1] + 0.014 * h, zmax - 0.012 * h]);
        }
        let a: Vec<V> = (0..n).filter(|&i| y[i] > 0.4 && dx[i] * s > hw * 1.12).map(|i| p[i]).collect();
        let sh = [cx + s * hw, lo[1] + 0.8 * h, j["neck0"][2]];
        if a.len() >= 40 {
            let d = |r: &V| [r[0] - sh[0], r[1] - sh[1], r[2] - sh[2]];
            let norms: Vec<f64> = a.iter().map(|r| {
                let q = d(r);
                ((q[0] * q[0] + q[1] * q[1]) + q[2] * q[2]).sqrt()
            }).collect();
            let mut best = 0;
            for (i, &v) in norms.iter().enumerate() {
                if v > norms[best] || (norms[best].is_nan() && false) {
                    best = i;
                }
            }
            let far = a[best];
            let se = d(&far);
            let l2 = (se[0] * se[0] + se[1] * se[1]) + se[2] * se[2];
            if l2 > (0.2 * h) * (0.2 * h) {
                let t: Vec<f64> = a.iter().map(|r| dgemv(d(r), se) / l2).collect();
                let el = centroid(&a, |i| t[i] > 0.42 && t[i] < 0.52);
                let wr = centroid(&a, |i| t[i] > 0.76 && t[i] < 0.84);
                if let (Some(el), Some(wr)) = (el, wr) {
                    j.insert(format!("shoulder_{side}"), sh);
                    j.insert(format!("elbow_{side}"), el);
                    j.insert(format!("wrist_{side}"), wr);
                    let hd = [far[0] - wr[0], far[1] - wr[1], far[2] - wr[2]];
                    let nn = ((hd[0] * hd[0] + hd[1] * hd[1]) + hd[2] * hd[2]).sqrt() + 1e-9;
                    let hd = hd.map(|x| x / nn);
                    j.insert(format!("handdir_{side}"), hd);
                    let down = hd[1] < -0.5;
                    j.insert(format!("palm_{side}"), if down { [-s, 0.0, 0.0] } else { [0.0, -1.0, 0.0] });
                    j.insert(format!("thumbside_{side}"), if down { [0.0, 0.0, 1.0] } else { [-s, 0.0, 0.0] });
                }
            }
        }
    }
    let mut jv = Map::new();
    for k in &order {
        jv.insert(k.clone(), json!(j[k]));
    }
    let bones = humanoid_body_rs::port::skeleton_from_joints(Value::Object(jv), h)?;
    Ok(json!({"dimension": "3d", "preset": preset, "bones": bones, "fitted": true}))
}

/// Port of `is_humanoid36` (`generators/humanoid_rig.py:105`).
pub fn is_humanoid36(bone_names: serde_json::Value) -> Result<bool, String> {
    let names = py_iter(&bone_names)?;
    Ok(HUMANOID_CORE.iter().all(|c| names.iter().any(|n| n.as_str() == Some(c))))
}

fn chain_of(name: &str) -> String {
    match name {
        "root" | "spine" => return "torso".into(),
        "neck" | "head" => return "head".into(),
        _ => {}
    }
    let (base, side) = name.rsplit_once('_').unwrap_or((name, name));
    if matches!(base, "leg" | "shin" | "foot") { format!("leg_{side}") } else { format!("arm_{side}") }
}

/// numpy's `aquicksort_` (npysort/quicksort.cpp) on float32 keys: the argsort numpy uses here.
fn argsort_f32(v: &[f32]) -> Vec<usize> {
    let less = |a: f32, b: f32| a < b || (b.is_nan() && !a.is_nan());
    let num = v.len();
    let mut t: Vec<usize> = (0..num).collect();
    if num < 2 {
        return t;
    }
    let mut stack: Vec<(usize, usize, i32)> = vec![];
    let (mut pl, mut pr) = (0usize, num - 1);
    let mut cdepth = (usize::BITS - 1 - num.leading_zeros()) as i32 * 2;
    loop {
        let mut heap = false;
        if cdepth < 0 {
            heap = true;
        }
        if !heap {
            while pr - pl > 15 {
                let pm = pl + ((pr - pl) >> 1);
                if less(v[t[pm]], v[t[pl]]) {
                    t.swap(pm, pl);
                }
                if less(v[t[pr]], v[t[pm]]) {
                    t.swap(pr, pm);
                }
                if less(v[t[pm]], v[t[pl]]) {
                    t.swap(pm, pl);
                }
                let vp = v[t[pm]];
                let mut pi = pl;
                let mut pj = pr - 1;
                t.swap(pm, pj);
                loop {
                    pi += 1;
                    while less(v[t[pi]], vp) {
                        pi += 1;
                    }
                    pj -= 1;
                    while less(vp, v[t[pj]]) {
                        pj -= 1;
                    }
                    if pi >= pj {
                        break;
                    }
                    t.swap(pi, pj);
                }
                let pk = pr - 1;
                t.swap(pi, pk);
                cdepth -= 1;
                if pi - pl < pr - pi {
                    stack.push((pi + 1, pr, cdepth));
                    pr = pi - 1;
                } else {
                    stack.push((pl, pi - 1, cdepth));
                    pl = pi + 1;
                }
                if cdepth < 0 {
                    heap = true;
                    break;
                }
            }
        }
        if heap {
            // Not reached for the bone counts used here (depth 2*log2(n)); a stable sort keeps it total.
            t[pl..=pr].sort_by(|&a, &b| v[a].total_cmp(&v[b]));
        } else {
            for i in pl + 1..=pr {
                let vi = t[i];
                let vp = v[vi];
                let mut j = i;
                while j > pl && less(vp, v[t[j - 1]]) {
                    t[j] = t[j - 1];
                    j -= 1;
                }
                t[j] = vi;
            }
        }
        match stack.pop() {
            Some((l, r, d)) => {
                pl = l;
                pr = r;
                cdepth = d;
            }
            None => break,
        }
    }
    t
}

/// Port of `compute_humanoid_skin_weights` (`generators/humanoid_rig.py:122`).
pub fn compute_humanoid_skin_weights(
    positions: serde_json::Value,
    bones: Vec<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let p: Vec<[f32; 3]> = rows3(&positions)?.iter().map(|r| r.map(|x| x as f32)).collect();
    let (n, nb) = (p.len(), bones.len());
    let key = |b: &Value, k: &str| -> Result<Value, String> {
        dict_get(b, k).cloned().ok_or_else(|| format!("KeyError: '{k}'"))
    };
    let mut names = vec![];
    let mut heads = vec![];
    let mut tails = vec![];
    for b in &bones {
        names.push(key(b, "name")?.as_str().ok_or("TypeError: bone name")?.to_string());
        let v3 = |v: Value| -> Result<V, String> {
            let r = py_iter(&v)?;
            if r.len() != 3 {
                return Err("ValueError: operands could not be broadcast together".into());
            }
            let f = |x: &Value| bridged_number(x).ok_or("ValueError: could not convert to float");
            Ok([f(&r[0])?, f(&r[1])?, f(&r[2])?])
        };
        heads.push(v3(key(b, "head")?)?);
        tails.push(v3(key(b, "tail")?)?);
    }
    let mut idx: HashMap<&str, usize> = HashMap::new();
    for (i, nm) in names.iter().enumerate() {
        idx.insert(nm.as_str(), i);
    }
    let mut d2 = vec![0f32; n * nb];
    let mut eps = vec![0f32; nb];
    for bi in 0..nb {
        let a = heads[bi].map(|x| x as f32);
        let c = tails[bi].map(|x| x as f32);
        let ab = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        let sdot = ((f64::from(ab[0] * ab[0]) + f64::from(ab[1] * ab[1])) + f64::from(ab[2] * ab[2])) as f32;
        let l2 = f64::from(sdot) + 1e-9;
        let l2f = l2 as f32;
        for (i, q) in p.iter().enumerate() {
            let pa = [q[0] - a[0], q[1] - a[1], q[2] - a[2]];
            let t = ((pa[0] * ab[0] + pa[1] * ab[1]) + pa[2] * ab[2]) / l2f;
            let t = t.clamp(0.0, 1.0);
            let qq = [a[0] + t * ab[0], a[1] + t * ab[1], a[2] + t * ab[2]];
            let e = [q[0] - qq[0], q[1] - qq[1], q[2] - qq[2]];
            d2[i * nb + bi] = (e[0] * e[0] + e[1] * e[1]) + e[2] * e[2];
        }
        let nm = names[bi].rsplit_once('_').map_or(names[bi].as_str(), |x| x.0);
        let trimmed: String = {
            let mut cs: Vec<char> = nm.chars().collect();
            cs.pop();
            cs.into_iter().collect()
        };
        eps[bi] = if ["thumb", "index", "middle", "ring", "pinky"].contains(&trimmed.as_str()) {
            let s = 0.25 * l2.sqrt();
            (s * s).max(2e-5) as f32
        } else if nm == "hand" || nm == "neck" {
            1.2e-4
        } else {
            3.5e-3
        };
    }
    let mut chains: Vec<String> = names.iter().map(|nm| chain_of(nm)).collect();
    chains.sort();
    chains.dedup();
    if chains.is_empty() {
        return Err("ValueError: need at least one array to stack".into());
    }
    let chain_bones: Vec<Vec<usize>> =
        chains.iter().map(|ch| names.iter().filter(|nm| &chain_of(nm) == ch).map(|nm| idx[nm.as_str()]).collect()).collect();
    let rowmin = |i: usize, cb: &[usize]| cb.iter().map(|&b| d2[i * nb + b]).fold(f32::INFINITY, |m, x| if x < m || x.is_nan() { x } else { m });
    let nc = chains.len();
    let mut best = vec![0f32; n * nc];
    for i in 0..n {
        for ci in 0..nc {
            best[i * nc + ci] = rowmin(i, &chain_bones[ci]);
        }
    }
    if let Some(&ri) = idx.get("root") {
        let cx = heads[ri][0];
        let waist_y = tails[ri][1] as f32;
        for (ci, ch) in chains.iter().enumerate() {
            if let Some(last) = ch.chars().last()
                && ch.starts_with("arm_")
                && let Some(&ai) = idx.get(format!("arm_{last}").as_str())
            {
                let shx = heads[ai][0];
                let sgn = if shx > cx { 1.0f32 } else { -1.0 };
                let lim = (0.75 * (shx - cx).abs()) as f32;
                let near = ((0.2 * (shx - cx).abs()) * (0.2 * (shx - cx).abs())) as f32;
                for i in 0..n {
                    let inside = sgn * (p[i][0] - cx as f32) < lim;
                    if inside && rowmin(i, &chain_bones[ci]) >= near {
                        best[i * nc + ci] = f32::INFINITY;
                    }
                }
            }
            if ch.starts_with("leg_") {
                for i in 0..n {
                    if p[i][1] > waist_y {
                        best[i * nc + ci] = f32::INFINITY;
                    }
                }
            }
            if ch == "head"
                && let Some(&ni) = idx.get("neck")
            {
                let ny = heads[ni][1] as f32;
                for i in 0..n {
                    if p[i][1] < ny {
                        best[i * nc + ci] = f32::INFINITY;
                    }
                }
            }
        }
    }
    let mut region = vec![0usize; n];
    for i in 0..n {
        let row = &mut best[i * nc..(i + 1) * nc];
        if !row.iter().any(|x| x.is_finite()) {
            row.iter_mut().for_each(|x| *x = 0.0);
        }
        let mut r = 0;
        for c in 1..nc {
            if row[c] < row[r] || (row[c].is_nan() && !row[r].is_nan()) {
                r = c;
            }
        }
        region[i] = r;
    }
    let attach = |ch: &str| -> &[&str] {
        match ch {
            "head" => &["spine"],
            "torso" => &["arm_l", "arm_r", "leg_l", "leg_r"],
            "arm_l" | "arm_r" => &["spine"],
            "leg_l" | "leg_r" => &["root"],
            _ => &[],
        }
    };
    let mut w = vec![0f32; n * nb];
    for (ci, ch) in chains.iter().enumerate() {
        let mut allowed = chain_bones[ci].clone();
        allowed.extend(attach(ch).iter().filter_map(|a| idx.get(a).copied()));
        for i in (0..n).filter(|&i| region[i] == ci) {
            for &b in &allowed {
                let x = d2[i * nb + b] + eps[b];
                w[i * nb + b] = 1.0 / ((f64::from(x)).powf(2.5) as f32);
            }
        }
        if ch == "torso"
            && let Some(&ri) = idx.get("root")
        {
            let cx = heads[ri][0];
            for sd in ["l", "r"] {
                if let Some(&ai) = idx.get(format!("arm_{sd}").as_str()) {
                    let shx = heads[ai][0];
                    let sgn = if shx > cx { 1.0f32 } else { -1.0 };
                    let lim = (0.7 * (shx - cx).abs()) as f32;
                    for i in (0..n).filter(|&i| region[i] == ci) {
                        if sgn * (p[i][0] - cx as f32) < lim {
                            w[i * nb + ai] = 0.0;
                        }
                    }
                }
            }
        }
    }
    let k = nb.min(4);
    let mut tops = vec![];
    let mut vals = vec![];
    let cut = 0.02f32;
    for i in 0..n {
        let neg: Vec<f32> = w[i * nb..(i + 1) * nb].iter().map(|x| -x).collect();
        let order = argsort_f32(&neg);
        let top: Vec<usize> = order[..k].to_vec();
        let mut val: Vec<f32> = top.iter().map(|&b| w[i * nb + b]).collect();
        if k > 0 {
            let lim = val[0] * cut;
            val.iter_mut().for_each(|v| {
                if *v < lim {
                    *v = 0.0
                }
            });
            let s = val.iter().skip(1).fold(val[0], |a, b| a + b);
            let s = s.max(1e-12f32);
            val.iter_mut().for_each(|v| *v /= s);
        }
        tops.extend(top.iter().map(|&b| b as u16 as f64));
        vals.extend(val.iter().map(|&v| f64::from(v)));
    }
    Ok(json!({"$tuple": [np_encode("uint16", &[n, k], &tops), np_encode("float32", &[n, k], &vals)]}))
}
