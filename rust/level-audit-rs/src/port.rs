//! The Rust port of `generators/level_audit.py`.

#![forbid(unsafe_code)]

use serde_json::Value;

const WALL_MIN_H: f64 = 2.2;
const BODY_LOW: f64 = 0.56;
const PLAYER_H: f64 = 1.8;

fn default_box(kind: &str) -> Option<(f64, f64, f64)> {
    match kind {
        "perk" => Some((0.9, 2.0, 0.8)),
        "mystery_box" => Some((1.8, 0.8, 0.8)),
        "upgrade_machine" => Some((1.6, 1.4, 1.0)),
        "ammo_crate" => Some((0.9, 0.5, 0.6)),
        "exit" => Some((0.5, 1.1, 0.4)),
        _ => None,
    }
}

fn as_py_f64(v: &Value, name: &str) -> Result<f64, String> {
    if let Some(f) = v.as_f64() {
        Ok(f)
    } else if let Some(b) = v.as_bool() {
        Ok(if b { 1.0 } else { 0.0 })
    } else {
        Err(format!("TypeError: {name} must be a real number"))
    }
}

fn num_or(v: Option<&Value>, def: f64) -> f64 {
    v.and_then(|x| {
        x.as_f64()
            .or_else(|| x.as_bool().map(|b| if b { 1.0 } else { 0.0 }))
    })
    .unwrap_or(def)
}

fn round3(v: f64) -> f64 {
    (v * 1000.0).round() / 1000.0
}

fn py_g(v: f64) -> String {
    if v == 0.0 {
        return "0".to_string();
    }
    let abs = v.abs();
    if !(1e-4..1e6).contains(&abs) {
        let s = format!("{v:.5e}");
        if let Some((mant, exp)) = s.split_once('e') {
            let mant = mant.trim_end_matches('0').trim_end_matches('.');
            let exp_num: i32 = exp.parse().unwrap_or(0);
            let sign = if exp_num < 0 { '-' } else { '+' };
            return format!("{mant}e{sign}{:02}", exp_num.abs());
        }
    }
    let digits = (abs.log10().floor() as i32) + 1;
    let frac = (6 - digits).max(0) as usize;
    let s = format!("{v:.frac$}");
    if s.contains('.') {
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        s
    }
}

/// Port of class `Box` (`generators/level_audit.py:38`): holds the instance state.
#[derive(Clone, Debug)]
pub struct BoxClass {
    cx: Value,
    cz: Value,
    hx: Value,
    hz: Value,
    y0: f64,
    y1: f64,
    c: f64,
    s: f64,
    src_idx: Option<usize>,
    _kind: String,
}

impl BoxClass {
    /// Port of `Box` constructor (`generators/level_audit.py:38`).
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        cx: Value,
        cz: Value,
        ry: Value,
        hx: Value,
        hz: Value,
        y0: Value,
        y1: Value,
        src: Option<Value>,
        kind: String,
    ) -> Result<Self, String> {
        let _ = src;
        let ry_f = as_py_f64(&ry, "ry")?;
        Ok(Self {
            cx,
            cz,
            hx,
            hz,
            y0: num_or(Some(&y0), 0.0),
            y1: num_or(Some(&y1), 0.0),
            c: ry_f.cos(),
            s: ry_f.sin(),
            src_idx: None,
            _kind: kind,
        })
    }

    fn from_raw(
        cx: f64,
        cz: f64,
        ry: f64,
        hx: f64,
        hz: f64,
        y0: f64,
        y1: f64,
        src_idx: Option<usize>,
        kind: &str,
    ) -> Self {
        Self {
            cx: Value::from(cx),
            cz: Value::from(cz),
            hx: Value::from(hx),
            hz: Value::from(hz),
            y0,
            y1,
            c: ry.cos(),
            s: ry.sin(),
            src_idx,
            _kind: kind.to_string(),
        }
    }

    fn local_xy(&self, x: f64, z: f64) -> Result<(f64, f64), String> {
        let cx = as_py_f64(&self.cx, "cx")?;
        let cz = as_py_f64(&self.cz, "cz")?;
        let dx = x - cx;
        let dz = z - cz;
        Ok((dx * self.c - dz * self.s, dx * self.s + dz * self.c))
    }

    fn corners_vec(&self) -> Result<Vec<(f64, f64)>, String> {
        let cx = as_py_f64(&self.cx, "cx")?;
        let cz = as_py_f64(&self.cz, "cz")?;
        let hx = as_py_f64(&self.hx, "hx")?;
        let hz = as_py_f64(&self.hz, "hz")?;
        Ok([(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)]
            .into_iter()
            .map(|(sx, sz)| {
                let lx = sx * hx;
                let lz = sz * hz;
                (
                    cx + lx * self.c + lz * self.s,
                    cz - lx * self.s + lz * self.c,
                )
            })
            .collect())
    }

    /// Port of `Box.local` (`generators/level_audit.py:46`).
    pub fn local(&mut self, x: f64, z: f64) -> Result<(f64, f64), String> {
        self.local_xy(x, z)
    }

    /// Port of `Box.dist` (`generators/level_audit.py:50`).
    pub fn dist(&mut self, x: Value, z: Value) -> Result<f64, String> {
        let x = as_py_f64(&x, "x")?;
        let z = as_py_f64(&z, "z")?;
        let (lx, lz) = self.local_xy(x, z)?;
        let hx = as_py_f64(&self.hx, "hx")?;
        let hz = as_py_f64(&self.hz, "hz")?;
        Ok((lx.abs() - hx).max(0.0).hypot((lz.abs() - hz).max(0.0)))
    }

    /// Port of `Box.corners` (`generators/level_audit.py:54`).
    pub fn corners(&mut self) -> Result<Vec<(f64, f64)>, String> {
        self.corners_vec()
    }
}

fn overlap_2d(a: &BoxClass, b: &BoxClass, shrink: f64) -> bool {
    let Ok(ac) = a.corners_vec() else {
        return false;
    };
    let Ok(bc) = b.corners_vec() else {
        return false;
    };
    for bx in [a, b] {
        for (ax, az) in [(bx.c, -bx.s), (bx.s, bx.c)] {
            let (mut a0, mut a1) = (f64::INFINITY, f64::NEG_INFINITY);
            for &(cx, cz) in &ac {
                let p = cx * ax + cz * az;
                if p < a0 {
                    a0 = p;
                }
                if p > a1 {
                    a1 = p;
                }
            }
            let (mut b0, mut b1) = (f64::INFINITY, f64::NEG_INFINITY);
            for &(cx, cz) in &bc {
                let p = cx * ax + cz * az;
                if p < b0 {
                    b0 = p;
                }
                if p > b1 {
                    b1 = p;
                }
            }
            if a1 - shrink <= b0 || b1 - shrink <= a0 {
                return false;
            }
        }
    }
    true
}

fn boxes_from_level(lv: &Value) -> (Vec<BoxClass>, Vec<BoxClass>) {
    let mut walls = Vec::new();
    let mut items = Vec::new();
    let Some(objs) = lv.get("objects").and_then(|v| v.as_array()) else {
        return (walls, items);
    };
    for (idx, o) in objs.iter().enumerate() {
        let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("");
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
        if t == "brush" {
            if o.get("solid").and_then(|v| v.as_bool()) == Some(false) {
                continue;
            }
            let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("");
            if shape == "stairs" || shape == "ramp" {
                continue;
            }
            let sc = o.get("scale").and_then(|v| v.as_array());
            let w = sc
                .and_then(|a| a.first())
                .and_then(|v| v.as_f64())
                .unwrap_or(1.0)
                .abs();
            let mut h = sc
                .and_then(|a| a.get(1))
                .and_then(|v| v.as_f64())
                .unwrap_or(1.0)
                .abs();
            let d = sc
                .and_then(|a| a.get(2))
                .and_then(|v| v.as_f64())
                .unwrap_or(1.0)
                .abs();
            let part = o.get("part").and_then(|v| v.as_str()).unwrap_or("");
            if shape == "wall" && part != "lintel" {
                h = h.max(WALL_MIN_H);
            }
            walls.push(BoxClass::from_raw(
                px,
                pz,
                ry,
                w / 2.0,
                d / 2.0,
                py,
                py + h,
                Some(idx),
                "brush",
            ));
        } else if let Some((w, h, d)) = default_box(t) {
            if o.get("solid").and_then(|v| v.as_bool()) == Some(false) {
                continue;
            }
            let hx = w / 2.0;
            let hz = d / 2.0;
            if hx.max(hz) < 0.2 || h < 0.25 {
                continue;
            }
            items.push(BoxClass::from_raw(
                px,
                pz,
                ry,
                hx,
                hz,
                py,
                py + h,
                Some(idx),
                t,
            ));
        }
    }
    (walls, items)
}

fn blocking(boxes: &[BoxClass], feet: f64) -> Vec<&BoxClass> {
    boxes
        .iter()
        .filter(|b| !(b.y1 <= feet + BODY_LOW || b.y0 >= feet + PLAYER_H))
        .collect()
}

/// Port of `push_out_of_walls` (`generators/level_audit.py:550`).
///
/// `max_move` defaults to `1.6` in the source.
pub fn push_out_of_walls(mut lv: Value, obj: Value, max_move: f64) -> Result<f64, String> {
    if !obj.is_object() {
        return Err("TypeError: object is not subscriptable".to_string());
    }
    let pos = obj
        .get("pos")
        .ok_or_else(|| "KeyError: 'pos'".to_string())?
        .as_array()
        .ok_or_else(|| "TypeError: 'pos' is not subscriptable".to_string())?;
    if pos.len() < 3 {
        return Err("IndexError: list index out of range".to_string());
    }
    let x0 = as_py_f64(&pos[0], "pos[0]")?;
    let z0 = as_py_f64(&pos[2], "pos[2]")?;

    let target_idx = lv
        .get("objects")
        .and_then(|v| v.as_array())
        .and_then(|arr| {
            if let Some(id) = obj.get("id").and_then(|v| v.as_str()) {
                arr.iter()
                    .position(|o| o.get("id").and_then(|v| v.as_str()) == Some(id))
            } else {
                arr.iter().position(|o| o == &obj)
            }
        });
    let Some(idx) = target_idx else {
        return Ok(0.0);
    };

    let mut cur_x = x0;
    let mut cur_z = z0;
    for _ in 0..6 {
        let (walls, items) = boxes_from_level(&lv);
        let Some(me) = items.iter().find(|b| b.src_idx == Some(idx)) else {
            return Ok(0.0);
        };
        let hit: Vec<&BoxClass> = blocking(&walls, me.y0)
            .into_iter()
            .filter(|w| w.y0 < me.y1 && overlap_2d(me, w, 0.0))
            .collect();
        if hit.is_empty() {
            break;
        }
        let w = hit[0];
        let w_hx = num_or(Some(&w.hx), 0.0);
        let w_hz = num_or(Some(&w.hz), 0.0);
        let w_cx = num_or(Some(&w.cx), 0.0);
        let w_cz = num_or(Some(&w.cz), 0.0);
        let me_hx = num_or(Some(&me.hx), 0.0);
        let me_hz = num_or(Some(&me.hz), 0.0);
        let me_cx = num_or(Some(&me.cx), 0.0);
        let me_cz = num_or(Some(&me.cz), 0.0);
        let (ax, az) = if w_hx < w_hz { (w.c, -w.s) } else { (w.s, w.c) };
        let thin = w_hx.min(w_hz);
        let reach = me_hx * (ax * me.c - az * me.s).abs() + me_hz * (ax * me.s + az * me.c).abs();
        let d = (me_cx - w_cx) * ax + (me_cz - w_cz) * az;
        let mut side = if d > 0.01 {
            1.0
        } else if d < -0.01 {
            -1.0
        } else {
            0.0
        };
        if side == 0.0 {
            let rm = lv
                .get("rooms")
                .and_then(|v| v.as_array())
                .and_then(|rooms| {
                    rooms.iter().find(|r| {
                        let rx = num_or(r.get("x"), 0.0);
                        let rz = num_or(r.get("z"), 0.0);
                        let rw = num_or(r.get("w"), 0.0);
                        let rd = num_or(r.get("d"), 0.0);
                        (x0 - rx).abs() <= rw / 2.0 + 0.3 && (z0 - rz).abs() <= rd / 2.0 + 0.3
                    })
                });
            side = match rm {
                None => 1.0,
                Some(r) => {
                    let rx = num_or(r.get("x"), 0.0);
                    let rz = num_or(r.get("z"), 0.0);
                    if (rx - w_cx) * ax + (rz - w_cz) * az >= 0.0 {
                        1.0
                    } else {
                        -1.0
                    }
                }
            };
        }
        let mv = thin + reach - d.abs() + 0.03;
        cur_x = round3(cur_x + ax * side * mv);
        cur_z = round3(cur_z + az * side * mv);
        if let Some(arr) = lv
            .get_mut("objects")
            .and_then(|v| v.as_array_mut())
            .and_then(|a| a.get_mut(idx))
            .and_then(|o| o.get_mut("pos"))
            .and_then(|p| p.as_array_mut())
        {
            arr[0] = Value::from(cur_x);
            arr[2] = Value::from(cur_z);
        }
    }

    let moved = (cur_x - x0).hypot(cur_z - z0);
    let (walls, items) = boxes_from_level(&lv);
    let still_hit = items.iter().filter(|b| b.src_idx == Some(idx)).any(|b| {
        blocking(&walls, b.y0)
            .into_iter()
            .any(|w| w.y0 < b.y1 && overlap_2d(b, w, 0.0))
    });
    if moved > max_move || still_hit {
        return Err(format!(
            "ValueError: it is inside a wall at ({}, {}) and there is no room beside the wall; pick open floor",
            py_g(x0),
            py_g(z0)
        ));
    }
    Ok(moved)
}
