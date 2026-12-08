//! Full Rust port of `generators/level_audit.py` for `validate_level`.

#![forbid(unsafe_code)]

use std::collections::{HashMap, HashSet, VecDeque};
use std::f64::consts::PI;

use serde_json::{Value, json};

const WALL_MIN_H: f64 = 2.2;
const BODY_LOW: f64 = 0.56;
const PLAYER_R: f64 = 0.4;
const PLAYER_H: f64 = 1.8;
const CELL: f64 = 0.25;
const MAX_CELLS: usize = 120_000;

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

fn kind_name(kind: &str) -> &str {
    match kind {
        "perk" => "Perk machine",
        "mystery_box" => "Mystery crate",
        "upgrade_machine" => "Upgrade machine",
        "ammo_crate" => "Ammo crate",
        "exit" => "Exit",
        "asset" => "Prop",
        "door" => "Door",
        "player_spawn" => "Player spawn",
        _ => kind,
    }
}

fn fnum(v: Option<&Value>, def: f64) -> f64 {
    v.and_then(|x| x.as_f64()).unwrap_or(def)
}

fn vec3(o: &Value, key: &str, def: [f64; 3]) -> [f64; 3] {
    match o.get(key).and_then(|v| v.as_array()) {
        Some(a) if a.len() >= 3 => [
            a[0].as_f64().unwrap_or(def[0]),
            a[1].as_f64().unwrap_or(def[1]),
            a[2].as_f64().unwrap_or(def[2]),
        ],
        _ => def,
    }
}

pub fn py_g(v: f64) -> String {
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

#[derive(Clone)]
struct ABox {
    cx: f64,
    cz: f64,
    hx: f64,
    hz: f64,
    y0: f64,
    y1: f64,
    c: f64,
    s: f64,
    src_idx: Option<usize>,
    kind: String,
}

impl ABox {
    fn new(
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
            cx,
            cz,
            hx,
            hz,
            y0,
            y1,
            c: ry.cos(),
            s: ry.sin(),
            src_idx,
            kind: kind.to_string(),
        }
    }

    fn dist(&self, x: f64, z: f64) -> f64 {
        let dx = x - self.cx;
        let dz = z - self.cz;
        let lx = dx * self.c - dz * self.s;
        let lz = dx * self.s + dz * self.c;
        (lx.abs() - self.hx)
            .max(0.0)
            .hypot((lz.abs() - self.hz).max(0.0))
    }

    fn corners(&self) -> [(f64, f64); 4] {
        [
            (
                self.cx + (-self.hx) * self.c + (-self.hz) * self.s,
                self.cz - (-self.hx) * self.s + (-self.hz) * self.c,
            ),
            (
                self.cx + self.hx * self.c + (-self.hz) * self.s,
                self.cz - self.hx * self.s + (-self.hz) * self.c,
            ),
            (
                self.cx + self.hx * self.c + self.hz * self.s,
                self.cz - self.hx * self.s + self.hz * self.c,
            ),
            (
                self.cx + (-self.hx) * self.c + self.hz * self.s,
                self.cz - (-self.hx) * self.s + self.hz * self.c,
            ),
        ]
    }
}

fn overlap_2d(a: &ABox, b: &ABox, shrink: f64) -> bool {
    let ac = a.corners();
    let bc = b.corners();
    for bx in [a, b] {
        for (ax, az) in [(bx.c, -bx.s), (bx.s, bx.c)] {
            let (mut a0, mut a1) = (f64::INFINITY, f64::NEG_INFINITY);
            for (cx, cz) in ac {
                let p = cx * ax + cz * az;
                a0 = a0.min(p);
                a1 = a1.max(p);
            }
            let (mut b0, mut b1) = (f64::INFINITY, f64::NEG_INFINITY);
            for (cx, cz) in bc {
                let p = cx * ax + cz * az;
                b0 = b0.min(p);
                b1 = b1.max(p);
            }
            if a1 - shrink <= b0 || b1 - shrink <= a0 {
                return false;
            }
        }
    }
    true
}

fn boxes(lv: &Value) -> (Vec<ABox>, Vec<ABox>, Vec<ABox>) {
    let (mut walls, mut doors, mut items) = (Vec::new(), Vec::new(), Vec::new());
    let Some(objs) = lv.get("objects").and_then(|v| v.as_array()) else {
        return (walls, doors, items);
    };
    for (idx, o) in objs.iter().enumerate() {
        let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("");
        let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
        let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
        if t == "brush" {
            if o.get("solid").and_then(|v| v.as_bool()) == Some(false) {
                continue;
            }
            let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("");
            if shape == "stairs" || shape == "ramp" {
                continue;
            }
            let sc = vec3(o, "scale", [1.0, 1.0, 1.0]);
            let (w, mut h, d) = (sc[0].abs(), sc[1].abs(), sc[2].abs());
            if shape == "wall" && o.get("part").and_then(|v| v.as_str()) != Some("lintel") {
                h = h.max(WALL_MIN_H);
            }
            walls.push(ABox::new(
                p[0],
                p[2],
                ry,
                w / 2.0,
                d / 2.0,
                p[1],
                p[1] + h,
                Some(idx),
                "brush",
            ));
        } else if t == "door" {
            let dw = fnum(o.get("width"), 2.4);
            let dd = fnum(o.get("depth"), 0.3);
            let dh = fnum(o.get("height"), 2.8);
            doors.push(ABox::new(
                p[0],
                p[2],
                ry,
                dw / 2.0,
                dd / 2.0 + 0.05,
                p[1],
                p[1] + dh,
                Some(idx),
                "door",
            ));
        } else if let Some((w, h, d)) = default_box(t) {
            if o.get("solid").and_then(|v| v.as_bool()) == Some(false) {
                continue;
            }
            let (hx, hz) = (w / 2.0, d / 2.0);
            if hx.max(hz) < 0.2 || h < 0.25 {
                continue;
            }
            items.push(ABox::new(
                p[0],
                p[2],
                ry,
                hx,
                hz,
                p[1],
                p[1] + h,
                Some(idx),
                t,
            ));
        }
    }
    (walls, doors, items)
}

fn blocking(boxes: &[ABox], feet: f64) -> Vec<&ABox> {
    boxes
        .iter()
        .filter(|b| !(b.y1 <= feet + BODY_LOW || b.y0 >= feet + PLAYER_H))
        .collect()
}

fn room_rects(
    lv: &Value,
    zones: Option<&HashSet<String>>,
    floor_y: f64,
) -> Vec<(f64, f64, f64, f64)> {
    let mut out = Vec::new();
    for r in lv
        .get("rooms")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
    {
        if (fnum(r.get("floor_y"), 0.0) - floor_y).abs() > 0.3 {
            continue;
        }
        if let Some(zs) = zones {
            let rz = r.get("zone").and_then(|v| v.as_str()).unwrap_or("");
            if !zs.contains(rz) {
                continue;
            }
        }
        let rx = fnum(r.get("x"), 0.0);
        let rz = fnum(r.get("z"), 0.0);
        let rw = fnum(r.get("w"), 0.0);
        let rd = fnum(r.get("d"), 0.0);
        out.push((rx - rw / 2.0, rx + rw / 2.0, rz - rd / 2.0, rz + rd / 2.0));
    }
    out
}

fn inside(rects: &[(f64, f64, f64, f64)], x: f64, z: f64, margin: f64) -> bool {
    rects.iter().any(|&(x0, x1, z0, z1)| {
        x0 - margin <= x && x <= x1 + margin && z0 - margin <= z && z <= z1 + margin
    })
}

fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

fn flood(
    start: (f64, f64),
    blockers: &[&ABox],
    bounds: (f64, f64, f64, f64),
    rects: &[(f64, f64, f64, f64)],
) -> Option<((f64, f64), (f64, f64))> {
    let (x0, x1, z0, z1) = bounds;
    let nx = ((x1 - x0) / CELL) as isize + 1;
    let nz = ((z1 - z0) / CELL) as isize + 1;
    if nx <= 0 || nz <= 0 || (nx as usize).saturating_mul(nz as usize) > MAX_CELLS {
        return None;
    }
    let free = |i: isize, j: isize| {
        let x = x0 + (i as f64) * CELL;
        let z = z0 + (j as f64) * CELL;
        blockers.iter().all(|b| b.dist(x, z) >= PLAYER_R - 0.02)
    };
    let si = ((start.0 - x0) / CELL).round() as isize;
    let sj = ((start.1 - z0) / CELL).round() as isize;
    if !(0..nx).contains(&si) || !(0..nz).contains(&sj) || !free(si, sj) {
        return None;
    }
    let mut seen: HashMap<(isize, isize), Option<(isize, isize)>> = HashMap::new();
    seen.insert((si, sj), None);
    let mut q = VecDeque::new();
    q.push_back((si, sj));
    while let Some((i, j)) = q.pop_front() {
        let x = x0 + (i as f64) * CELL;
        let z = z0 + (j as f64) * CELL;
        if !inside(rects, x, z, 0.35) {
            let (px, pz) = match seen.get(&(i, j)).copied().flatten() {
                Some((pi, pj)) => (x0 + (pi as f64) * CELL, z0 + (pj as f64) * CELL),
                None => (x, z),
            };
            return Some(((round2(x), round2(z)), (round2(px), round2(pz))));
        }
        for (di, dj) in [(1, 0), (-1, 0), (0, 1), (0, -1)] {
            let k = (i + di, j + dj);
            if seen.contains_key(&k) || !(0..nx).contains(&k.0) || !(0..nz).contains(&k.1) {
                continue;
            }
            if free(k.0, k.1) {
                seen.insert(k, Some((i, j)));
                q.push_back(k);
            }
        }
    }
    None
}

fn near_wall_text(lv: &Value, x: f64, z: f64) -> String {
    let mut best: Option<(String, &str)> = None;
    let mut bd = 99.0;
    for r in lv
        .get("rooms")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
    {
        let rx = fnum(r.get("x"), 0.0);
        let rz = fnum(r.get("z"), 0.0);
        let rw = fnum(r.get("w"), 0.0);
        let rd = fnum(r.get("d"), 0.0);
        let rid = r.get("id").and_then(|v| v.as_str()).unwrap_or("");
        for (side, d) in [
            ("west", (x - (rx - rw / 2.0)).abs()),
            ("east", (x - (rx + rw / 2.0)).abs()),
            ("north", (z - (rz - rd / 2.0)).abs()),
            ("south", (z - (rz + rd / 2.0)).abs()),
        ] {
            if d < bd {
                best = Some((rid.to_string(), side));
                bd = d;
            }
        }
    }
    match best {
        Some((id, side)) if bd < 1.2 => format!(" (the {side} wall of room '{id}')"),
        _ => String::new(),
    }
}

pub fn on_surface(objs: &[Value], x: f64, z: f64, y: f64, skip_idx: usize) -> bool {
    if y.abs() < 0.15 {
        return true;
    }
    for (idx, o) in objs.iter().enumerate() {
        if idx == skip_idx {
            continue;
        }
        if o.get("type").and_then(|v| v.as_str()) != Some("brush")
            || o.get("solid").and_then(|v| v.as_bool()) == Some(false)
        {
            continue;
        }
        let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("");
        if matches!(shape, "stairs" | "ramp" | "wall") {
            continue;
        }
        let sc = vec3(o, "scale", [1.0, 1.0, 1.0]);
        let pos = vec3(o, "pos", [0.0, 0.0, 0.0]);
        if (pos[1] + sc[1].abs() - y).abs() > 0.15 {
            continue;
        }
        let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
        let dx = x - pos[0];
        let dz = z - pos[2];
        let lx = dx * ry.cos() - dz * ry.sin();
        let lz = dx * ry.sin() + dz * ry.cos();
        if lx.abs() <= sc[0].abs() / 2.0 + 0.05 && lz.abs() <= sc[2].abs() / 2.0 + 0.05 {
            return true;
        }
    }
    false
}

fn spans_opening(objs: &[Value], w_idx: usize, w: &Value) -> bool {
    let p = vec3(w, "pos", [0.0, 0.0, 0.0]);
    let sc = vec3(w, "scale", [1.0, 1.0, 1.0]);
    let ry = vec3(w, "rot", [0.0, 0.0, 0.0])[1];
    let (c, s) = (ry.cos(), ry.sin());
    for (idx, o) in objs.iter().enumerate() {
        if idx == w_idx
            || o.get("type").and_then(|v| v.as_str()) != Some("brush")
            || o.get("shape").and_then(|v| v.as_str()) != Some("wall")
        {
            continue;
        }
        let q = vec3(o, "pos", [0.0, 0.0, 0.0]);
        let qs = vec3(o, "scale", [1.0, 1.0, 1.0]);
        if !(q[1] <= p[1] + 0.05 && q[1] + qs[1].abs() >= p[1] + 0.1) {
            continue;
        }
        let dx = q[0] - p[0];
        let dz = q[2] - p[2];
        let along = dx * c - dz * s;
        let across = dx * s + dz * c;
        if across.abs() < 0.4 && along.abs() <= (sc[0].abs() + qs[0].abs()) / 2.0 + 0.3 {
            return true;
        }
    }
    false
}

fn visual_walls(lv: &Value) -> Vec<ABox> {
    let mut out = Vec::new();
    for (idx, o) in lv
        .get("objects")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
        .enumerate()
    {
        if o.get("type").and_then(|v| v.as_str()) != Some("brush")
            || !matches!(
                o.get("shape").and_then(|v| v.as_str()),
                Some("wall" | "box")
            )
            || o.get("solid").and_then(|v| v.as_bool()) == Some(false)
        {
            continue;
        }
        let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
        let sc = vec3(o, "scale", [1.0, 1.0, 1.0]);
        let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
        out.push(ABox::new(
            p[0],
            p[2],
            ry,
            sc[0].abs() / 2.0,
            sc[2].abs() / 2.0,
            p[1],
            p[1] + sc[1].abs(),
            Some(idx),
            "brush",
        ));
    }
    out
}

fn solid_at(boxes: &[ABox], x: f64, z: f64, y: f64, tol: f64) -> bool {
    boxes
        .iter()
        .any(|b| b.dist(x, z) <= tol && b.y0 - 0.01 <= y && y <= b.y1 + 0.01)
}

fn walkable_at(lv: &Value, x: f64, z: f64, y: f64, tol: f64) -> bool {
    let gs = fnum(lv.get("settings").and_then(|s| s.get("ground_size")), 0.0);
    if y.abs() <= tol && gs > 0.0 && x.abs() <= gs / 2.0 && z.abs() <= gs / 2.0 {
        return true;
    }
    for o in lv
        .get("objects")
        .and_then(|v| v.as_array())
        .into_iter()
        .flatten()
    {
        if o.get("type").and_then(|v| v.as_str()) != Some("brush") {
            continue;
        }
        let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("");
        if !matches!(shape, "floor" | "box" | "stairs" | "ramp" | "platform") {
            continue;
        }
        if shape == "box" && !o.get("walkable").and_then(|v| v.as_bool()).unwrap_or(false) {
            continue;
        }
        let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
        let sc = vec3(o, "scale", [1.0, 1.0, 1.0]);
        let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
        let b = ABox::new(
            p[0],
            p[2],
            ry,
            sc[0].abs() / 2.0,
            sc[2].abs() / 2.0,
            p[1],
            p[1] + sc[1].abs(),
            None,
            "",
        );
        if b.dist(x, z) <= 0.05
            && (matches!(shape, "stairs" | "ramp") || (p[1] + sc[1].abs() - y).abs() <= tol)
        {
            return true;
        }
    }
    false
}

fn push_issue(issues: &mut Vec<Value>, level: &str, msg: String, oid: &str) {
    issues.push(json!({"level": level, "message": msg, "object": oid}));
}

pub fn audit_level(lv: &Value, issues: &mut Vec<Value>) {
    let empty: Vec<Value> = Vec::new();
    let objs = lv
        .get("objects")
        .and_then(|v| v.as_array())
        .unwrap_or(&empty);

    // 1. check_floating
    for (idx, o) in objs.iter().enumerate() {
        if o.get("type").and_then(|v| v.as_str()) != Some("brush")
            || o.get("room")
                .is_some_and(|v| !v.is_null() && v.as_str() != Some(""))
            || o.get("part")
                .is_some_and(|v| !v.is_null() && v.as_str() != Some(""))
            || matches!(
                o.get("shape").and_then(|v| v.as_str()),
                Some("floor" | "stairs" | "ramp")
            )
        {
            continue;
        }
        let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
        if p[1] <= 0.05 || on_surface(objs, p[0], p[2], p[1], idx) {
            continue;
        }
        let shape = o.get("shape").and_then(|v| v.as_str()).unwrap_or("brush");
        if shape == "wall" && spans_opening(objs, idx, o) {
            continue;
        }
        let oid = o.get("id").and_then(|v| v.as_str()).unwrap_or("");
        push_issue(
            issues,
            "error",
            format!(
                "A {shape} at ({}, {}) floats {} m up with nothing under it: brush y is its bottom, so set y to the floor it stands on (0 on the ground floor).",
                py_g(p[0]),
                py_g(p[2]),
                py_g(p[1])
            ),
            oid,
        );
    }

    // 2. check_wall_overlaps
    let wall_objs: Vec<&Value> = objs
        .iter()
        .filter(|o| {
            o.get("type").and_then(|v| v.as_str()) == Some("brush")
                && o.get("shape").and_then(|v| v.as_str()) == Some("wall")
        })
        .collect();
    let mut done_ov = 0;
    'wall_ov: for (i, a) in wall_objs.iter().enumerate() {
        for b in &wall_objs[i + 1..] {
            let ra = vec3(a, "rot", [0.0, 0.0, 0.0])[1];
            let rb = vec3(b, "rot", [0.0, 0.0, 0.0])[1];
            if (ra - rb).sin().abs() > 0.05 {
                continue;
            }
            let pa = vec3(a, "pos", [0.0, 0.0, 0.0]);
            let pb = vec3(b, "pos", [0.0, 0.0, 0.0]);
            let sa = vec3(a, "scale", [1.0, 1.0, 1.0]);
            let sb = vec3(b, "scale", [1.0, 1.0, 1.0]);
            if !(pa[1] < pb[1] + sb[1].abs() - 0.05 && pb[1] < pa[1] + sa[1].abs() - 0.05) {
                continue;
            }
            let (c, s) = (ra.cos(), ra.sin());
            let dx = pb[0] - pa[0];
            let dz = pb[2] - pa[2];
            let along = dx * c - dz * s;
            let across = dx * s + dz * c;
            let ov_along = (sa[0].abs() + sb[0].abs()) / 2.0 - along.abs();
            let ov_across = (sa[2].abs() + sb[2].abs()) / 2.0 - across.abs();
            if ov_along > 0.4 && ov_across > 0.05 {
                let bid = b.get("id").and_then(|v| v.as_str()).unwrap_or("");
                push_issue(
                    issues,
                    "warning",
                    format!(
                        "Two walls overlap at ({}, {}) over {ov_along:.1} m: delete one (they flicker).",
                        py_g(pb[0]),
                        py_g(pb[2])
                    ),
                    bid,
                );
                done_ov += 1;
                if done_ov >= 6 {
                    break 'wall_ov;
                }
            }
        }
    }

    // 3. check_spawners
    let sills: Vec<&Value> = objs
        .iter()
        .filter(|o| {
            o.get("type").and_then(|v| v.as_str()) == Some("brush")
                && o.get("part").and_then(|v| v.as_str()) == Some("sill")
        })
        .collect();
    let vis_walls = visual_walls(lv);
    for sp in objs
        .iter()
        .filter(|o| o.get("type").and_then(|v| v.as_str()) == Some("zombie_spawner"))
    {
        let p = vec3(sp, "pos", [0.0, 0.0, 0.0]);
        let ry = vec3(sp, "rot", [0.0, 0.0, 0.0])[1];
        let (fx, fz) = (ry.sin(), ry.cos());
        let has_sill = sills.iter().any(|q| {
            let qp = vec3(q, "pos", [0.0, 0.0, 0.0]);
            (qp[0] - p[0]).hypot(qp[2] - p[2]) <= 0.6 && (qp[1] - p[1]).abs() <= 0.3
        });
        let (ax, az) = (ry.cos(), -ry.sin());
        let blocked = [-0.3, 0.0, 0.3]
            .into_iter()
            .any(|t| solid_at(&vis_walls, p[0] + ax * t, p[2] + az * t, p[1] + 1.2, 0.05));
        let sid = sp.get("id").and_then(|v| v.as_str()).unwrap_or("");
        if !has_sill && blocked {
            push_issue(
                issues,
                "error",
                format!(
                    "Zombie window at ({}, {}) has no window in the wall (no sill there), so zombies climb through a solid wall or a gap. Move it to the middle of a window, or delete it [id {sid}].",
                    py_g(p[0]),
                    py_g(p[2])
                ),
                sid,
            );
        }
        let out = fnum(sp.get("outside"), 3.0);
        let (ox, oz) = (p[0] - fx * out, p[2] - fz * out);
        if !walkable_at(lv, ox, oz, p[1], 0.45) {
            push_issue(
                issues,
                "error",
                format!(
                    "Zombies arrive in mid-air outside the window at ({}, {}, {}): there is no ground at ({}, {}) at height {}. Upper-floor windows need a roof, balcony or ramp outside; otherwise put the window on the ground floor [id {sid}].",
                    py_g(p[0]),
                    py_g(p[1]),
                    py_g(p[2]),
                    py_g(ox),
                    py_g(oz),
                    py_g(p[1])
                ),
                sid,
            );
        }
    }

    // 4. check_wall_mounts
    for o in objs {
        let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("");
        if t != "wall_buy" && t != "power_switch" {
            continue;
        }
        let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
        let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
        let (bx, bz, y) = (p[0] - ry.sin() * 0.3, p[2] - ry.cos() * 0.3, p[1]);
        let ok = vis_walls
            .iter()
            .any(|b| b.dist(bx, bz) <= 0.12 && b.y0 - 0.05 <= y && y <= b.y1 + 0.05);
        if !ok {
            let what = if t == "wall_buy" {
                "Wall weapon"
            } else {
                "Power switch"
            };
            let oid = o.get("id").and_then(|v| v.as_str()).unwrap_or("");
            push_issue(
                issues,
                "error",
                format!(
                    "{what} at ({}, {}, {}) hangs in the air: there is no solid wall behind it (it is in a window, door or gap). Move it onto a full wall piece [id {oid}].",
                    py_g(p[0]),
                    py_g(p[1]),
                    py_g(p[2])
                ),
                oid,
            );
        }
    }

    // 5. check_wall_slits
    let (walls, doors, items) = boxes(lv);
    {
        let mut wall_and_doors = vis_walls.clone();
        wall_and_doors.extend(doors.iter().cloned());
        let mut group_order: Vec<(bool, i64, i64)> = Vec::new();
        let mut groups: HashMap<(bool, i64, i64), Vec<&ABox>> = HashMap::new();
        for b in &vis_walls {
            let is_wall = b
                .src_idx
                .and_then(|i| objs.get(i))
                .and_then(|o| o.get("shape"))
                .and_then(|v| v.as_str())
                == Some("wall");
            if !is_wall {
                continue;
            }
            let mut ang = b.s.atan2(b.c) % PI;
            if ang < 0.0 {
                ang += PI;
            }
            let ang = (ang * 100.0).round() / 100.0;
            let horiz = ang.sin().abs() < 0.5;
            let perp = if horiz { b.cz } else { b.cx };
            let key = (
                horiz,
                (perp * 4.0).round() as i64,
                (b.y0 * 10.0).round() as i64,
            );
            if !groups.contains_key(&key) {
                group_order.push(key);
            }
            groups.entry(key).or_default().push(b);
        }
        let mut reported = 0;
        'slits: for key in group_order {
            let (horiz, perp_q, y0_q) = key;
            let perp = (perp_q as f64) / 4.0;
            let y0 = (y0_q as f64) / 10.0;
            let bs = &groups[&key];
            let mut spans: Vec<(f64, f64)> = bs
                .iter()
                .map(|b| {
                    let c = if horiz { b.cx } else { b.cz };
                    let r = b.hx.max(b.hz);
                    (c - r, c + r)
                })
                .collect();
            spans.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.total_cmp(&b.1)));
            let mut merged: Vec<(f64, f64)> = vec![spans[0]];
            for &(a, c) in &spans[1..] {
                if let Some(last) = merged.last_mut()
                    && a <= last.1 + 0.01
                {
                    last.1 = last.1.max(c);
                } else {
                    merged.push((a, c));
                }
            }
            let y = y0 + 1.2;
            for pair in merged.windows(2) {
                let a1 = pair[0].1;
                let b0 = pair[1].0;
                if !(0.03 < b0 - a1 && b0 - a1 < 1.7) {
                    continue;
                }
                let mut runs: Vec<(f64, f64)> = Vec::new();
                let mut cur: Option<(f64, f64)> = None;
                let n = (((b0 - a1) / 0.05) as usize).max(2);
                for k in 0..=n {
                    let t = a1 + (b0 - a1) * (k as f64) / (n as f64);
                    let (x, z) = if horiz { (t, perp) } else { (perp, t) };
                    let free = !solid_at(&wall_and_doors, x, z, y, 0.03);
                    if free {
                        cur = Some(match cur {
                            None => (t, t),
                            Some((r0, _)) => (r0, t),
                        });
                    } else if let Some(r) = cur.take() {
                        runs.push(r);
                    }
                }
                if let Some(r) = cur {
                    runs.push(r);
                }
                for (r0, r1) in runs {
                    let w = r1 - r0 + 0.05;
                    if !(0.03 < w && w < 0.75) {
                        continue;
                    }
                    let mid = (r0 + r1) / 2.0;
                    let (x, z) = if horiz { (mid, perp) } else { (perp, mid) };
                    push_issue(
                        issues,
                        "warning",
                        format!(
                            "Slit in the wall at ({}, {}): a {w:.2} m gap between wall pieces that you can see through. Stretch a neighbouring wall piece over it or add a small wall piece.",
                            py_g(x),
                            py_g(z)
                        ),
                        "",
                    );
                    reported += 1;
                    if reported >= 6 {
                        break 'slits;
                    }
                }
            }
        }
    }

    // 6. check_upper_floor_edges
    if let Some(rooms) = lv.get("rooms").and_then(|v| v.as_array())
        && !rooms.is_empty()
    {
        let mut levels: Vec<i64> = rooms
            .iter()
            .filter_map(|r| {
                let fy = fnum(r.get("floor_y"), 0.0);
                (fy > 0.5).then_some((fy * 100.0).round() as i64)
            })
            .collect();
        levels.sort();
        levels.dedup();
        if !levels.is_empty() {
            let mut min_x = f64::INFINITY;
            let mut max_x = f64::NEG_INFINITY;
            let mut min_z = f64::INFINITY;
            let mut max_z = f64::NEG_INFINITY;
            for r in rooms {
                let rx = fnum(r.get("x"), 0.0);
                let rz = fnum(r.get("z"), 0.0);
                let rw = fnum(r.get("w"), 0.0);
                let rd = fnum(r.get("d"), 0.0);
                min_x = min_x.min(rx - rw / 2.0);
                max_x = max_x.max(rx + rw / 2.0);
                min_z = min_z.min(rz - rd / 2.0);
                max_z = max_z.max(rz + rd / 2.0);
            }
            let bounds = (min_x - 2.0, max_x + 2.0, min_z - 2.0, max_z + 2.0);
            let mut wi = walls.clone();
            wi.extend(items.iter().cloned());
            for fy_q in levels {
                let fy = (fy_q as f64) / 100.0;
                let rects = room_rects(lv, None, fy);
                let blk = blocking(&wi, fy);
                let mut start = None;
                'find_start: for r in rooms {
                    if (fnum(r.get("floor_y"), 0.0) - fy).abs() > 0.3 {
                        continue;
                    }
                    let rx = fnum(r.get("x"), 0.0);
                    let rz = fnum(r.get("z"), 0.0);
                    let rw = fnum(r.get("w"), 0.0);
                    let rd = fnum(r.get("d"), 0.0);
                    for fxr in [0.25, 0.75, 0.5] {
                        for fzr in [0.25, 0.75, 0.5] {
                            let x = rx - rw / 2.0 + rw * fxr;
                            let z = rz - rd / 2.0 + rd * fzr;
                            if walkable_at(lv, x, z, fy, 0.3)
                                && blk.iter().all(|b| b.dist(x, z) >= PLAYER_R + 0.05)
                            {
                                start = Some((x, z));
                                break 'find_start;
                            }
                        }
                    }
                }
                if let Some(st) = start
                    && let Some(((ox, oz), (ix, iz))) = flood(st, &blk, bounds, &rects)
                {
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "Opening in an upper-floor wall (floor at {} m): a player walks off the edge from ({}, {}) to ({}, {}){} and drops out of the map. Close it with a wall piece, or build the balcony/room it should lead to.",
                            py_g(fy),
                            py_g(ix),
                            py_g(iz),
                            py_g(ox),
                            py_g(oz),
                            near_wall_text(lv, ix, iz)
                        ),
                        "",
                    );
                }
            }
        }
    }

    // 7. check_overlaps
    {
        let solid_walls: Vec<&ABox> = walls
            .iter()
            .filter(|w| {
                let shape = w
                    .src_idx
                    .and_then(|i| objs.get(i))
                    .and_then(|o| o.get("shape"))
                    .and_then(|v| v.as_str());
                shape != Some("floor") && (w.y1 - w.y0) > BODY_LOW
            })
            .collect();
        let label = |b: &ABox| -> String {
            let o = b.src_idx.and_then(|i| objs.get(i));
            let name = kind_name(&b.kind);
            let extra = o
                .and_then(|v| {
                    v.get("perk")
                        .or_else(|| v.get("name"))
                        .or_else(|| v.get("label"))
                })
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let p = o
                .map(|v| vec3(v, "pos", [0.0, 0.0, 0.0]))
                .unwrap_or([0.0, 0.0, 0.0]);
            if extra.is_empty() {
                format!("{name} at ({}, {})", py_g(p[0]), py_g(p[2]))
            } else {
                let ex: String = extra.chars().take(30).collect();
                format!("{name} {ex} at ({}, {})", py_g(p[0]), py_g(p[2]))
            }
        };
        let yhit = |a: &ABox, b: &ABox| a.y0 < b.y1 - 0.05 && b.y0 < a.y1 - 0.05;
        let obj_id = |b: &ABox| -> &str {
            b.src_idx
                .and_then(|i| objs.get(i))
                .and_then(|o| o.get("id"))
                .and_then(|v| v.as_str())
                .unwrap_or("")
        };
        let mut reported: HashSet<String> = HashSet::new();
        for it in &items {
            for w in &solid_walls {
                if yhit(it, w) && overlap_2d(it, w, 0.08) {
                    let id = obj_id(it);
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "{} is inside a wall: move it at least {:.1} m from the wall centre, into the room.",
                            label(it),
                            it.hx.max(it.hz) + 0.2
                        ),
                        id,
                    );
                    reported.insert(id.to_string());
                    break;
                }
            }
        }
        for (i, a) in items.iter().enumerate() {
            for b in &items[i + 1..] {
                let aid = obj_id(a);
                let bid = obj_id(b);
                if reported.contains(aid) || reported.contains(bid) {
                    continue;
                }
                if yhit(a, b) && overlap_2d(a, b, 0.05) {
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "{} overlaps {}: move one of them so they stand apart.",
                            label(a),
                            label(b)
                        ),
                        aid,
                    );
                    reported.insert(aid.to_string());
                }
            }
        }
        for d in &doors {
            for it in &items {
                let iid = obj_id(it);
                if yhit(d, it) && overlap_2d(d, it, 0.05) && !reported.contains(iid) {
                    let dlabel = d
                        .src_idx
                        .and_then(|i| objs.get(i))
                        .and_then(|o| o.get("label").or_else(|| o.get("id")))
                        .and_then(|v| v.as_str())
                        .unwrap_or("");
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "{} blocks the door '{dlabel}': keep 1 m clear in front of doors.",
                            label(it)
                        ),
                        iid,
                    );
                    reported.insert(iid.to_string());
                }
            }
        }
        let mut all_b = walls.clone();
        all_b.extend(items.iter().cloned());
        all_b.extend(doors.iter().cloned());
        for (idx, o) in objs.iter().enumerate() {
            let t = o.get("type").and_then(|v| v.as_str()).unwrap_or("");
            if t != "zombie_spawner" && t != "player_spawn" {
                continue;
            }
            let p = vec3(o, "pos", [0.0, 0.0, 0.0]);
            let ry = vec3(o, "rot", [0.0, 0.0, 0.0])[1];
            let oid = o.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let (x, z, r, what) = if t == "zombie_spawner" {
                let (bx, bz) = (p[0] - ry.sin() * 0.9, p[2] - ry.cos() * 0.9);
                if let Some(rm) = lv.get("rooms").and_then(|v| v.as_array()).and_then(|rs| {
                    rs.iter().find(|rm| {
                        let rx = fnum(rm.get("x"), 0.0);
                        let rz = fnum(rm.get("z"), 0.0);
                        let rw = fnum(rm.get("w"), 0.0);
                        let rd = fnum(rm.get("d"), 0.0);
                        let fy = fnum(rm.get("floor_y"), 0.0);
                        (bx - rx).abs() < rw / 2.0 - 0.1
                            && (bz - rz).abs() < rd / 2.0 - 0.1
                            && fy - 0.5 <= p[1]
                            && p[1] <= fy + 0.5
                    })
                }) {
                    let rid = rm.get("id").and_then(|v| v.as_str()).unwrap_or("");
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "Zombie window at ({}, {}) is in a wall between two rooms: zombies would come out of room '{rid}'. Put zombie windows only in OUTSIDE walls (walls with no room behind them) and face them into the room.",
                            py_g(p[0]),
                            py_g(p[2])
                        ),
                        oid,
                    );
                }
                (
                    p[0] + ry.sin() * 0.9,
                    p[2] + ry.cos() * 0.9,
                    0.5,
                    "Zombie window",
                )
            } else {
                (p[0], p[2], PLAYER_R, "Player spawn")
            };
            for b in blocking(&all_b, p[1]) {
                if b.src_idx == Some(idx) {
                    continue;
                }
                if b.dist(x, z) < r - 0.05 {
                    let blocker = if b.kind != "brush" {
                        label(b)
                    } else {
                        let sh = b
                            .src_idx
                            .and_then(|i| objs.get(i))
                            .and_then(|v| v.get("shape"))
                            .and_then(|v| v.as_str())
                            .unwrap_or("wall");
                        format!("a {sh}")
                    };
                    let fix = if t == "zombie_spawner" {
                        "turn the window to face into the room or move what is in front of it"
                    } else {
                        "move the spawn into open floor"
                    };
                    push_issue(
                        issues,
                        "error",
                        format!(
                            "{what} at ({}, {}) is blocked by {blocker}: {fix}.",
                            py_g(p[0]),
                            py_g(p[2])
                        ),
                        oid,
                    );
                    break;
                }
            }
        }
    }

    // 8. check_leaks
    if let Some(rooms) = lv.get("rooms").and_then(|v| v.as_array())
        && !rooms.is_empty()
        && let Some(sp_obj) = objs
            .iter()
            .find(|o| o.get("type").and_then(|v| v.as_str()) == Some("player_spawn"))
    {
        let sp = vec3(sp_obj, "pos", [0.0, 0.0, 0.0]);
        let feet = sp[1];
        let mut min_x = f64::INFINITY;
        let mut max_x = f64::NEG_INFINITY;
        let mut min_z = f64::INFINITY;
        let mut max_z = f64::NEG_INFINITY;
        for r in rooms {
            let rx = fnum(r.get("x"), 0.0);
            let rz = fnum(r.get("z"), 0.0);
            let rw = fnum(r.get("w"), 0.0);
            let rd = fnum(r.get("d"), 0.0);
            min_x = min_x.min(rx - rw / 2.0);
            max_x = max_x.max(rx + rw / 2.0);
            min_z = min_z.min(rz - rd / 2.0);
            max_z = max_z.max(rz + rd / 2.0);
        }
        let bounds = (min_x - 2.0, max_x + 2.0, min_z - 2.0, max_z + 2.0);
        let active: HashSet<String> = lv
            .get("zones")
            .and_then(|v| v.as_array())
            .into_iter()
            .flatten()
            .filter(|z| {
                z.get("active_at_start")
                    .and_then(|v| v.as_bool())
                    .unwrap_or(false)
            })
            .filter_map(|z| z.get("id").and_then(|v| v.as_str()).map(String::from))
            .collect();
        let is_zombies = lv.get("mode").and_then(|v| v.as_str()).unwrap_or("zombies") == "zombies";
        let sev = if is_zombies { "error" } else { "warning" };
        let start_rects = room_rects(lv, Some(&active), feet);
        if !start_rects.is_empty() {
            let mut wdi = walls.clone();
            wdi.extend(doors.iter().cloned());
            wdi.extend(items.iter().cloned());
            if let Some(((ox, oz), (ix, iz))) =
                flood((sp[0], sp[2]), &blocking(&wdi, feet), bounds, &start_rects)
            {
                push_issue(
                    issues,
                    sev,
                    format!(
                        "Gap in the walls: a player can walk out of the start area without buying a door, from ({}, {}) to ({}, {}){}. Close it with a wall (add_brush shape wall) or put a door in it; zombies also walk in through such gaps.",
                        py_g(ix),
                        py_g(iz),
                        py_g(ox),
                        py_g(oz),
                        near_wall_text(lv, ix, iz)
                    ),
                    "",
                );
                return;
            }
        }
        let roomed: HashSet<String> = rooms
            .iter()
            .filter_map(|r| r.get("zone").and_then(|v| v.as_str()).map(String::from))
            .collect();
        let opens_outdoor = objs.iter().any(|o| {
            o.get("type").and_then(|v| v.as_str()) == Some("door")
                && o.get("opens_zone")
                    .and_then(|v| v.as_str())
                    .is_some_and(|z| !z.is_empty() && !roomed.contains(z))
        });
        if !opens_outdoor {
            let all_rects = room_rects(lv, None, feet);
            let mut wi = walls;
            wi.extend(items);
            if let Some(((ox, oz), (ix, iz))) =
                flood((sp[0], sp[2]), &blocking(&wi, feet), bounds, &all_rects)
            {
                push_issue(
                    issues,
                    sev,
                    format!(
                        "Gap in the outer walls: with the doors open a player can walk out of the map from ({}, {}) to ({}, {}){}. Close it with a wall or a fence.",
                        py_g(ix),
                        py_g(iz),
                        py_g(ox),
                        py_g(oz),
                        near_wall_text(lv, ix, iz)
                    ),
                    "",
                );
            }
        }
    }
}
