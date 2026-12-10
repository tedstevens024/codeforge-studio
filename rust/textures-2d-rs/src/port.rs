//! The Rust port of `generators/textures_2d.py`: seamless PBR texture sets.
//!
//! Every numpy expression is transcribed onto `codeforge_web::nd`, which keeps numpy's dtypes,
//! casting and float32 maths, so the maps hold the same pixels as the Python ones (ADR-020: the
//! PNG files are compared decoded, not byte for byte).

#![forbid(unsafe_code)]
// The Python literal 0.7071 is kept as written (it is not exactly 1/sqrt(2)).
#![allow(clippy::approx_constant)]

use codeforge_web::nd::{
    Arr,
    DType::{self, F32, F64, I32, U8},
    Mode, gaussian_filter, meshgrid_ij, py_round, rng_random, rng_uniform, stack_last, where_,
};
use codeforge_web::np_random::Generator;
use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};

// ---------------------------------------------------------------------------
// The spec
// ---------------------------------------------------------------------------

struct Spec {
    archetype: String,
    slug: String,
    resolution: i64,
    seed: i64,
    c1: [f64; 3],
    c2: [f64; 3],
    c3: [f64; 3],
    modifiers: Vec<String>,
}

fn attrs(spec: &Value) -> Result<&Map<String, Value>, String> {
    match (
        spec.get("$object"),
        spec.get("attrs").and_then(Value::as_object),
    ) {
        (Some(_), Some(a)) => Ok(a),
        _ => spec
            .as_object()
            .ok_or_else(|| "AttributeError: object has no attribute 'seed'".to_string()),
    }
}

fn rgb(v: Option<&Value>, name: &str) -> Result<[f64; 3], String> {
    let v =
        v.ok_or_else(|| format!("AttributeError: 'AssetSpec' object has no attribute '{name}'"))?;
    let items = match v.get("$tuple").unwrap_or(v) {
        Value::Array(xs) => xs,
        Value::String(x) => {
            return Err(format!(
                "ValueError: could not convert string to float: '{x}'"
            ));
        }
        _ => return Err("TypeError: color".into()),
    };
    if items.len() != 3 {
        return Err("ValueError: color must have 3 channels".into());
    }
    let mut out = [0.0; 3];
    for (o, x) in out.iter_mut().zip(items) {
        *o = x.as_f64().ok_or("TypeError: color channel")?;
    }
    Ok(out)
}

/// Reads the spec in the order the Python touches it, so a bad spec fails with the same error
/// class: `seed` (default_rng), `resolution` (min/max), `archetype`, then the colours (np.array)
/// in the builder, and the modifiers last.
fn parse_spec(spec: &Value) -> Result<Spec, String> {
    let a = attrs(spec)?;
    let get = |k: &str| {
        a.get(k)
            .ok_or_else(|| format!("AttributeError: 'AssetSpec' object has no attribute '{k}'"))
    };
    let seed = match get("seed")? {
        Value::Number(n) if n.is_i64() => n.as_i64().unwrap_or(0),
        Value::Number(n) if n.is_u64() => i64::MAX,
        Value::Bool(b) => i64::from(*b),
        _ => return Err("TypeError: SeedSequence expects int or sequence of ints".into()),
    };
    if seed < 0 {
        return Err("ValueError: expected non-negative integer".into());
    }
    let resolution = match get("resolution")? {
        Value::Number(n) if n.is_i64() => n.as_i64().unwrap_or(0),
        Value::Number(n) if n.is_u64() => i64::MAX,
        Value::Bool(b) => i64::from(*b),
        Value::Number(_) => {
            return Err("TypeError: 'float' object cannot be interpreted as an integer".into());
        }
        _ => return Err("TypeError: '<' not supported between instances".into()),
    };
    let archetype = match get("archetype")? {
        Value::String(x) => x.clone(),
        Value::Array(_) | Value::Object(_) => return Err("TypeError: unhashable type".into()),
        other => other.to_string(),
    };
    let c1 = rgb(a.get("primary_color"), "primary_color")?;
    let c2 = rgb(a.get("secondary_color"), "secondary_color")?;
    let c3 = rgb(a.get("accent_color"), "accent_color")?;
    let strs = |xs: &Vec<Value>| -> Vec<String> {
        xs.iter()
            .filter_map(|x| x.as_str().map(str::to_string))
            .collect()
    };
    let modifiers = match get("modifiers")? {
        Value::Array(xs) => strs(xs),
        v => match v.get("$tuple").and_then(Value::as_array) {
            Some(xs) => strs(xs),
            None => return Err("TypeError: object is not iterable".into()),
        },
    };
    let slug = match get("filename_slug")? {
        Value::String(x) => x.clone(),
        other => other.to_string(),
    };
    Ok(Spec {
        archetype,
        slug,
        resolution,
        seed,
        c1,
        c2,
        c3,
        modifiers,
    })
}

// ---------------------------------------------------------------------------
// Periodic noise
// ---------------------------------------------------------------------------

fn fade(t: &Arr) -> Arr {
    let t3 = &(t * t) * t;
    let inner = &(t * &((t * 6.0) - 15.0)) + 10.0;
    t3 * inner
}

fn tileable_value_noise(size: usize, fx: usize, fy: usize, rng: &mut Generator) -> Arr {
    let grid = rng_random(rng, &[fy, fx], F32);
    let y = Arr::linspace(0.0, fy as f64, size, false, F32);
    let x = Arr::linspace(0.0, fx as f64, size, false, F32);
    let (yy, xx) = meshgrid_ij(&y, &x);
    let y0 = yy.floor().astype(I32).rem_i(fy as i64);
    let x0 = xx.floor().astype(I32).rem_i(fx as i64);
    let y1 = y0.add_i(1).rem_i(fy as i64);
    let x1 = x0.add_i(1).rem_i(fx as i64);
    let ty = fade(&(&yy - &yy.floor()));
    let tx = fade(&(&xx - &xx.floor()));
    let c00 = grid.take2(&y0, Some(&x0));
    let c10 = grid.take2(&y0, Some(&x1));
    let c01 = grid.take2(&y1, Some(&x0));
    let c11 = grid.take2(&y1, Some(&x1));
    let top = &c00 * &(1.0 - &tx) + &c10 * &tx;
    let bot = &c01 * &(1.0 - &tx) + &c11 * &tx;
    top * (1.0 - &ty) + bot * &ty
}

#[allow(clippy::too_many_arguments)]
fn fbm(
    size: usize,
    base_freq: i64,
    octaves: i64,
    persistence: f64,
    rng: &mut Generator,
    aspect_x: f64,
    aspect_y: f64,
) -> Arr {
    let size = size.max(2);
    let base_freq = base_freq.max(1);
    let octaves = octaves.clamp(1, 8);
    let mut out = Arr::zeros(&[size, size], F32);
    let mut amp = 1.0f64;
    let mut total = 0.0f64;
    for i in 0..octaves {
        let f = (base_freq * (1i64 << i)) as f64;
        let fx = py_round(f * aspect_x).max(2) as usize;
        let fy = py_round(f * aspect_y).max(2) as usize;
        out = (&out + &(tileable_value_noise(size, fx, fy, rng) * amp)).astype(F32);
        total += amp;
        amp *= persistence;
    }
    out = (out / total.max(1e-6)).astype(F32);
    out.clip(0.0, 1.0)
}

fn fbm4(size: usize, base: i64, oct: i64, rng: &mut Generator) -> Arr {
    fbm(size, base, oct, 0.5, rng, 1.0, 1.0)
}

fn tileable_voronoi(
    size: usize,
    cells: usize,
    rng: &mut Generator,
    jitter: f64,
) -> (Arr, Arr, Arr) {
    let size = size.max(2);
    let cells = cells.max(1);
    let ci = cells as i64;
    let ar = Arr::arange(cells);
    let col = ar.reshape(&[cells, 1]);
    let row = ar.reshape(&[1, cells]);
    let pts_y =
        (&(&col + 0.5) + &((rng_random(rng, &[cells, cells], F64) - 0.5) * jitter)).rem_i(ci);
    let pts_x =
        (&(&row + 0.5) + &((rng_random(rng, &[cells, cells], F64) - 0.5) * jitter)).rem_i(ci);
    let cell_vals = rng_random(rng, &[cells, cells], F32);

    let y = Arr::linspace(0.0, cells as f64, size, false, F32);
    let x = Arr::linspace(0.0, cells as f64, size, false, F32);
    let (yy, xx) = meshgrid_ij(&y, &x);
    let cy = yy.floor().astype(I32);
    let cx = xx.floor().astype(I32);

    let mut f1 = Arr::full(&[size, size], 1e9, F32);
    let mut f2 = Arr::full(&[size, size], 1e9, F32);
    let mut cid = Arr::zeros(&[size, size], F32);
    for dy in [-1i64, 0, 1] {
        for dx in [-1i64, 0, 1] {
            let ny = cy.add_i(dy).rem_i(ci);
            let nx = cx.add_i(dx).rem_i(ci);
            let py = pts_y.take2(&ny, Some(&nx));
            let px = pts_x.take2(&ny, Some(&nx));
            let diff_y = (&yy - &py).abs();
            let diff_y = diff_y.minimum(&diff_y.rsub_i(ci));
            let diff_x = (&xx - &px).abs();
            let diff_x = diff_x.minimum(&diff_x.rsub_i(ci));
            let dist = (&(&diff_y * &diff_y) + &(&diff_x * &diff_x)).sqrt();
            let better1 = dist.lt(&f1);
            f2 = where_(&better1, &f1, &f2.minimum(&dist));
            f1 = where_(&better1, &dist, &f1);
            cid = where_(&better1, &cell_vals.take2(&ny, Some(&nx)), &cid);
        }
    }
    let edge = (&f2 - &f1).clip(0.0, 1.0);
    (f1.clip(0.0, 1.0), edge, cid)
}

// ---------------------------------------------------------------------------
// Maps
// ---------------------------------------------------------------------------

fn height_to_normal(h: &Arr, strength: f64) -> Arr {
    let xm = h.roll(-1, 1);
    let xp = h.roll(1, 1);
    let gx = (&(&(&xm - &xp) + &(0.5 * (&xm.roll(-1, 0) - &xp.roll(-1, 0))))
        + &(0.5 * (&xm.roll(1, 0) - &xp.roll(1, 0))))
        * 0.5;
    let ym = h.roll(-1, 0);
    let yp = h.roll(1, 0);
    let gy = (&(&(&ym - &yp) + &(0.5 * (&ym.roll(-1, 1) - &yp.roll(-1, 1))))
        + &(0.5 * (&ym.roll(1, 1) - &yp.roll(1, 1))))
        * 0.5;
    let nx = -&gx * strength;
    let ny = -&gy * strength;
    let nz = Arr::full(&h.shape, 1.0, h.dt);
    let length = (&(&(&nx * &nx) + &(&ny * &ny)) + &(&nz * &nz)).sqrt() + 1e-8;
    let nx = (&nx / &length).astype(h.dt);
    let ny = (&ny / &length).astype(h.dt);
    let nz = (&nz / &length).astype(h.dt);
    let rgb = stack_last(&[
        &(&(&nx * 0.5) + 0.5),
        &(&(&ny * 0.5) + 0.5),
        &(&(&nz * 0.5) + 0.5),
    ]);
    (rgb * 255.0).clip(0.0, 255.0).astype(U8)
}

fn height_to_ao(h: &Arr, radius: f64) -> Arr {
    let blurred = gaussian_filter(h, radius, Mode::Wrap);
    let cavity = (&((h - &blurred) * 2.4) + 0.85).clip(0.25, 1.0);
    (cavity * 255.0).clip(0.0, 255.0).astype(U8)
}

fn rgb_vec(c: [f64; 3]) -> Arr {
    Arr::from_vec(&c, F32) / 255.0
}

fn lerp_color(c1: &Arr, c2: &Arr, t: &Arr) -> Arr {
    let t3 = t.clip(0.0, 1.0).e();
    &(c1 * &(1.0 - &t3)) + &(c2 * &t3)
}

/// `a op= b` keeps `a`'s dtype.
fn inplace(a_dt: DType, r: Arr) -> Arr {
    r.astype(a_dt)
}

fn unit_grid(size: usize, ny: f64, nx: f64) -> (Arr, Arr) {
    meshgrid_ij(
        &Arr::linspace(0.0, ny, size, false, F64),
        &Arr::linspace(0.0, nx, size, false, F64),
    )
}

type Maps = (Arr, Arr, Arr);

fn gen_metal_plate(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let c1 = rgb_vec(s.c1);
    let c2 = rgb_vec(s.c2);
    let (y, x) = unit_grid(size, 1.0, 1.0);
    let u = x.mul_i(8).rem_f(1.0);
    let v = y.mul_i(8).rem_f(1.0);
    let parity = (&x.mul_i(8).floor().astype(I32) + &y.mul_i(8).floor().astype(I32))
        .rem_i(2)
        .eq_s(0.0);
    let du = where_(&parity, &(&u - 0.5), &(&v - 0.5));
    let dv = where_(&parity, &(&v - 0.5), &(&u - 0.5));
    let a = (&du + &dv) * 0.7071;
    let b = (&du - &dv) * 0.7071;
    let a2 = &a / 0.24;
    let b2 = &b / 0.085;
    let lug = (1.0 - (&(&a2 * &a2) + &(&b2 * &b2)).sqrt())
        .clip(0.0, 1.0)
        .powf(0.45);
    let seam = x.minimum(&(1.0 - &x)).minimum(&y.minimum(&(1.0 - &y)));
    let seam_mask = (&seam / 0.015).clip(0.0, 1.0);
    let brush = fbm(size, 8, 5, 0.5, rng, 3.0, 0.5);
    let grime = fbm4(size, 4, 4, rng);
    let mut height = &(0.42 + &(0.42 * &lug)) + &(0.08 * &brush);
    height = inplace(height.dt, &height * &(0.55 + &(0.45 * &seam_mask)));
    let t = &(&(0.55 + &(0.35 * &lug)) + &(0.15 * &brush)) - &(0.2 * &grime);
    let mut albedo = lerp_color(&c2, &c1, &t);
    albedo = inplace(albedo.dt, &albedo * &(0.6 + &(0.4 * &seam_mask)).e());
    let rough = (&(0.32 + &(0.35 * &grime)) - &(0.18 * &lug)).clip(0.12, 0.92);
    (albedo, height, rough)
}

fn gen_bricks(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let (rows, cols) = (8i64, 4i64);
    let (y, x) = unit_grid(size, 8.0, 4.0);
    let row_idx = y.floor().astype(I32).rem_i(rows);
    let x_shifted = (&x + &(row_idx.rem_i(2) * 0.5)).rem_i(cols);
    let col_idx = x_shifted.floor().astype(I32).rem_i(cols);
    let fy = &y - &y.floor();
    let fx = &x_shifted - &x_shifted.floor();
    let edge_y = fy.minimum(&(1.0 - &fy));
    let edge_x = fx.minimum(&(1.0 - &fx));
    let brick_mask = (&edge_y / 0.08)
        .minimum(&(&edge_x / 0.045))
        .clip(0.0, 1.0)
        .powf(0.45);
    let brick_var = rng_random(rng, &[8, 4], F32);
    let per_brick = brick_var.take2(&row_idx, Some(&col_idx));
    let n_coarse = fbm4(size, 6, 5, rng);
    let n_fine = fbm4(size, 24, 3, rng);
    let mut brick_col = lerp_color(&c3, &c1, &(&(&per_brick * 0.7) + &(&n_coarse * 0.3)));
    brick_col = inplace(brick_col.dt, &brick_col * &(0.85 + &(0.25 * &n_fine)).e());
    let mortar_col = &c2 * &(0.75 + &(0.3 * &n_fine)).e();
    let bm = brick_mask.e();
    let albedo = &(&mortar_col * &(1.0 - &bm)) + &(&brick_col * &bm);
    let height = &(&(0.18 + &(0.65 * &brick_mask)) + &(0.12 * &n_coarse)) + &(0.05 * &n_fine);
    let rough = (&(0.88 - &(0.16 * &brick_mask)) + &(0.12 * &n_fine)).clip(0.45, 0.98);
    (albedo, height, rough)
}

fn gen_tiles(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2) = (rgb_vec(s.c1), rgb_vec(s.c2));
    let (y, x) = unit_grid(size, 6.0, 6.0);
    let ry = y.floor().astype(I32).rem_i(6);
    let rx = x.floor().astype(I32).rem_i(6);
    let fy = &y - &y.floor();
    let fx = &x - &x.floor();
    let m = fy.minimum(&(1.0 - &fy)).minimum(&fx.minimum(&(1.0 - &fx)));
    let mask = (&m / 0.055).clip(0.0, 1.0).powf(0.35);
    let tile_var = rng_random(rng, &[6, 6], F32).take2(&ry, Some(&rx));
    let noise = fbm4(size, 8, 4, rng);
    let fine = fbm4(size, 24, 3, rng);
    let tile_col = &c1 * &(&(0.78 + &(0.26 * &tile_var)) + &(0.14 * &noise)).e();
    let grout_col = &c2 * &(0.65 + &(0.3 * &fine)).e();
    let me = mask.e();
    let albedo = &(&grout_col * &(1.0 - &me)) + &(&tile_col * &me);
    let height = &(0.2 + &(0.68 * &mask)) + &(0.06 * &noise);
    let rough = (&(0.85 * &(1.0 - &mask)) + &(&(0.28 + &(0.22 * &noise)) * &mask)).clip(0.12, 0.96);
    (albedo, height, rough)
}

fn gen_concrete(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let n1 = fbm(size, 4, 6, 0.55, rng, 1.0, 1.0);
    let n2 = fbm(size, 16, 4, 0.5, rng, 1.0, 1.0);
    let (_, edge, _) = tileable_voronoi(size, 6, rng, 0.85);
    let pitting = ((&n2 - 0.62) * 3.5).clip(0.0, 1.0);
    let mut albedo = lerp_color(&c2, &c1, &n1);
    albedo = lerp_color(&albedo, &c3, &((&n2 - 0.5) * 0.7).clip(0.0, 0.35));
    albedo = inplace(albedo.dt, &albedo * &(1.0 - &(0.18 * &pitting)).e());
    let height =
        &(&(&(0.55 * &n1) + &(0.35 * &n2)) - &(0.2 * &pitting)) + &(0.1 * &edge.clip(0.0, 0.5));
    let height = height.clip(0.0, 1.0);
    let rough = (&(0.72 + &(0.22 * &n2)) + &(0.1 * &pitting)).clip(0.5, 0.98);
    (albedo, height, rough)
}

fn gen_wood_planks(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let (y, x) = unit_grid(size, 6.0, 1.0);
    let p_idx = y.floor().astype(I32).rem_i(6);
    let fy = &y - &y.floor();
    let offsets = rng_random(rng, &[6], F32);
    let fx = (&x + &offsets.take2(&p_idx, None)).rem_f(1.0);
    let seam_y = (&fy.minimum(&(1.0 - &fy)) / 0.04).clip(0.0, 1.0);
    let seam_x = (&fx.minimum(&(1.0 - &fx)) / 0.012).clip(0.0, 1.0);
    let plank_mask = seam_y.minimum(&seam_x);
    let warp = fbm4(size, 4, 4, rng);
    let grain_raw = fbm(size, 4, 5, 0.5, rng, 0.5, 6.0);
    let rings =
        0.5 + &(0.5 * &((&(&grain_raw * 14.0) + &(&warp * 5.0)) * std::f64::consts::PI).sin());
    let fine = fbm(size, 16, 3, 0.5, rng, 0.5, 4.0);
    let plank_tone = rng_uniform(rng, 0.78, 1.15, &[6])
        .astype(F32)
        .take2(&p_idx, None);
    let mut albedo = lerp_color(&c2, &c1, &(&(&rings * 0.7) + &(&fine * 0.3)));
    albedo = lerp_color(&albedo, &c3, &((&rings - 0.65).clip(0.0, 1.0) * 0.6));
    albedo = inplace(
        albedo.dt,
        &albedo * &(&plank_tone * &(0.35 + &(0.65 * &plank_mask))).e(),
    );
    let height = &(&(0.2 + &(0.6 * &plank_mask)) + &(0.14 * &rings)) + &(0.06 * &fine);
    let height = height.clip(0.0, 1.0);
    let rough =
        (&(0.62 + &(0.25 * &(1.0 - &rings))) + &(0.15 * &(1.0 - &plank_mask))).clip(0.35, 0.95);
    (albedo, height, rough)
}

fn gen_stone_blocks(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let (f1, edge, cid) = tileable_voronoi(size, 7, rng, 0.75);
    let n1 = fbm4(size, 8, 5, rng);
    let stone_mask = (&edge / 0.08).clip(0.0, 1.0);
    let mut stone_col = lerp_color(&c2, &c1, &(&(&cid * 0.65) + &(&n1 * 0.35)));
    stone_col = lerp_color(&stone_col, &c3, &(&n1 - 0.55).clip(0.0, 0.45));
    let mortar_col = &c2 * 0.45;
    let sm = stone_mask.e();
    let albedo = &(&mortar_col * &(1.0 - &sm)) + &(&stone_col * &sm);
    let height = &(0.15 + &(&(0.65 * &stone_mask) * &(1.0 - &(0.25 * &f1)))) + &(0.18 * &n1);
    let rough = (&(0.78 + &(0.18 * &n1)) - &(0.1 * &stone_mask)).clip(0.45, 0.98);
    (albedo, height.clip(0.0, 1.0), rough)
}

fn gen_grass(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let macro_ = fbm4(size, 4, 5, rng);
    let blades = fbm(size, 28, 4, 0.5, rng, 1.6, 0.7);
    let tufts = fbm4(size, 12, 3, rng);
    let mut albedo = lerp_color(&c2, &c1, &(&(&macro_ * 0.6) + &(&blades * 0.4)));
    albedo = lerp_color(
        &albedo,
        &c3,
        &((&(&blades * &tufts) - 0.28) * 2.5).clip(0.0, 0.7),
    );
    let height = (&(&(0.35 * &macro_) + &(0.45 * &blades)) + &(0.2 * &tufts)).clip(0.0, 1.0);
    let rough = (0.78 + &(0.18 * &(1.0 - &blades))).clip(0.6, 0.98);
    (albedo, height, rough)
}

fn gen_dirt(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let n1 = fbm(size, 5, 6, 0.58, rng, 1.0, 1.0);
    let (f1, _, cid) = tileable_voronoi(size, 16, rng, 0.85);
    let pebbles = ((0.38 - &f1) * 3.0).clip(0.0, 1.0);
    let mut albedo = lerp_color(&c2, &c1, &n1);
    albedo = lerp_color(&albedo, &c3, &(&pebbles * &(0.4 + &(0.5 * &cid))));
    let height = (&(0.55 * &n1) + &(0.45 * &pebbles)).clip(0.0, 1.0);
    let rough = (&(0.84 + &(0.14 * &n1)) - &(0.15 * &pebbles)).clip(0.6, 0.98);
    (albedo, height, rough)
}

fn gen_hazard_stripes(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2) = (rgb_vec(s.c1), rgb_vec(s.c2));
    let (y, x) = unit_grid(size, 1.0, 1.0);
    let phase = (&x + &y).mul_i(6).rem_f(1.0);
    let stripe_mask = gaussian_filter(&phase.lt_s(0.5).astype(F32), 0.7, Mode::Wrap);
    let wear = fbm4(size, 8, 5, rng);
    let scratches = fbm(size, 20, 3, 0.5, rng, 3.0, 0.5);
    let chipped = ((&wear - 0.64) * 4.0).clip(0.0, 1.0);
    let paint = lerp_color(&c2, &c1, &stripe_mask);
    let bare = Arr::from_vec(&[0.42, 0.44, 0.47], F32);
    let albedo = lerp_color(&paint, &bare, &(&chipped * 0.75)) * (0.85 + &(0.2 * &scratches)).e();
    let height = (&(0.55 - &(0.25 * &chipped)) + &(0.15 * &scratches)).clip(0.0, 1.0);
    let rough = (&(0.42 + &(0.35 * &wear)) - &(0.22 * &chipped)).clip(0.18, 0.92);
    (albedo, height, rough)
}

fn gen_scifi_panel(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let (y, x) = unit_grid(size, 1.0, 1.0);
    let border = x.minimum(&(1.0 - &x)).minimum(&y.minimum(&(1.0 - &y)));
    let seam_outer = (&border / 0.02).clip(0.0, 1.0);
    let sub_x = (&x - 0.5).abs();
    let sub_y = (&y - 0.5).abs();
    let cross_seam = (&sub_x.minimum(&sub_y) / 0.015).clip(0.0, 1.0);
    let panel_mask = seam_outer.minimum(&cross_seam);
    let strip = (&y - 0.25)
        .abs()
        .lt_s(0.016)
        .or(&(&y - 0.75).abs().lt_s(0.016))
        .and(&(&x - 0.5).abs().lt_s(0.36));
    let strip_f = gaussian_filter(&strip.astype(F32), 1.2, Mode::Wrap);
    let noise = fbm4(size, 10, 4, rng);
    let mut albedo = lerp_color(&c2, &c1, &(&panel_mask * &(0.75 + &(0.25 * &noise))));
    albedo = lerp_color(&albedo, &c3, &(&strip_f * 1.4).clip(0.0, 1.0));
    let height =
        (&(&(0.25 + &(0.55 * &panel_mask)) + &(0.1 * &noise)) + &(0.1 * &strip_f)).clip(0.0, 1.0);
    let rough = (&(&(0.26 + &(0.3 * &(1.0 - &panel_mask))) + &(0.15 * &noise)) - &(0.2 * &strip_f))
        .clip(0.1, 0.9);
    (albedo, height, rough)
}

fn gen_organic_flesh(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let (f1, edge, _) = tileable_voronoi(size, 8, rng, 0.85);
    let n1 = fbm4(size, 6, 5, rng);
    let veins = (-&edge * 18.0).exp();
    let mut albedo = lerp_color(
        &c2,
        &c1,
        &(&(1.0 - &(&f1 * 0.7)) + &(&n1 * 0.3)).clip(0.0, 1.0),
    );
    albedo = lerp_color(&albedo, &c3, &(&veins * 0.7));
    let height = (&(&(0.6 * &(1.0 - &f1)) + &(0.25 * &n1)) + &(0.25 * &veins)).clip(0.0, 1.0);
    let rough = (&(0.28 + &(0.35 * &n1)) - &(0.15 * &veins)).clip(0.15, 0.85);
    (albedo, height, rough)
}

fn gen_camo(size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    let (c1, c2, c3) = (rgb_vec(s.c1), rgb_vec(s.c2), rgb_vec(s.c3));
    let n1 = fbm4(size, 4, 4, rng);
    let n2 = fbm4(size, 6, 4, rng);
    let weave = fbm(size, 32, 2, 0.5, rng, 2.0, 2.0);
    let mut albedo = where_(&n1.gt_s(0.54).e(), &c1, &c2);
    albedo = where_(&n2.gt_s(0.62).e(), &c3, &albedo);
    albedo = &albedo * &(0.88 + &(0.22 * &weave)).e();
    let height = (&(0.45 + &(0.35 * &weave)) + &(0.1 * &n1)).clip(0.0, 1.0);
    let rough = (0.84 + &(0.12 * &weave)).clip(0.7, 0.98);
    (albedo, height, rough)
}

fn build(archetype: &str, size: usize, s: &Spec, rng: &mut Generator) -> Maps {
    match archetype {
        "metal_plate" => gen_metal_plate(size, s, rng),
        "bricks" => gen_bricks(size, s, rng),
        "tiles" => gen_tiles(size, s, rng),
        "wood_planks" => gen_wood_planks(size, s, rng),
        "stone_blocks" => gen_stone_blocks(size, s, rng),
        "grass" => gen_grass(size, s, rng),
        "dirt" => gen_dirt(size, s, rng),
        "hazard_stripes" => gen_hazard_stripes(size, s, rng),
        "scifi_panel" => gen_scifi_panel(size, s, rng),
        "organic_flesh" => gen_organic_flesh(size, s, rng),
        "camo" => gen_camo(size, s, rng),
        _ => gen_concrete(size, s, rng),
    }
}

fn apply_modifiers(maps: Maps, s: &Spec, rng: &mut Generator) -> Maps {
    let (mut albedo, mut height, mut rough) = maps;
    let size = height.shape[0];
    let has = |m: &str| s.modifiers.iter().any(|x| x == m);

    if has("rusty") {
        let r_noise = fbm4(size, 5, 5, rng);
        let rust_mask = &((&r_noise - 0.46) * 2.8).clip(0.0, 1.0) * &(1.0 - &(0.35 * &height));
        let rust_col = Arr::from_vec(&[0.48, 0.20, 0.09], F32);
        albedo = lerp_color(&albedo, &rust_col, &(&rust_mask * 0.85));
        rough = (&rough + &(0.35 * &rust_mask)).clip(0.0, 1.0);
        height = (&height - &(0.08 * &rust_mask)).clip(0.0, 1.0);
    }
    if has("mossy") {
        let m_noise = fbm4(size, 6, 5, rng);
        let moss_mask = &((&m_noise - 0.50) * 3.0).clip(0.0, 1.0) * &(1.1 - &height).clip(0.2, 1.0);
        let moss_col = Arr::from_vec(&[0.18, 0.34, 0.13], F32);
        albedo = lerp_color(&albedo, &moss_col, &(&moss_mask * 0.85));
        rough = (&rough + &(0.25 * &moss_mask)).clip(0.0, 1.0);
        height = (&height + &(0.08 * &moss_mask)).clip(0.0, 1.0);
    }
    if has("cracked") || has("damaged") {
        let (_, edge, _) = tileable_voronoi(size, 5, rng, 0.85);
        let c_noise = fbm4(size, 8, 3, rng);
        let crack = &((0.038 - &edge) / 0.038).clip(0.0, 1.0) * &c_noise.gt_s(0.35);
        albedo = inplace(albedo.dt, &albedo * &(1.0 - &(0.65 * &crack)).e());
        height = (&height - &(0.42 * &crack)).clip(0.0, 1.0);
        rough = (&rough + &(0.25 * &crack)).clip(0.0, 1.0);
    }
    if has("dirty") || has("burnt") {
        let g_noise = fbm4(size, 4, 5, rng);
        let strength = if has("burnt") { 0.55 } else { 0.32 };
        let f = 1.0 - &(strength * &((&g_noise - 0.35) * 1.6).clip(0.0, 1.0));
        albedo = inplace(albedo.dt, &albedo * &f.e());
        rough = (&rough + &(0.15 * &g_noise)).clip(0.0, 1.0);
    }
    if has("bloody") {
        let b_noise = fbm4(size, 4, 5, rng);
        let b_detail = fbm4(size, 14, 3, rng);
        let blood_mask = ((&(&(&b_noise * 0.7) + &(&b_detail * 0.3)) - 0.56) * 5.0).clip(0.0, 1.0);
        let blood_col = Arr::from_vec(&[0.38, 0.03, 0.04], F32);
        albedo = lerp_color(&albedo, &blood_col, &(&blood_mask * 0.9));
        rough =
            (&(&rough * &(1.0 - &(0.65 * &blood_mask))) + &(0.14 * &blood_mask)).clip(0.08, 1.0);
    }
    if has("clean") {
        rough = (&rough * 0.72).clip(0.08, 0.95);
    }
    if has("pixel_art") {
        albedo = (&albedo * 12.0).round() / 12.0;
    }
    (
        albedo.clip(0.0, 1.0),
        height.clip(0.0, 1.0),
        rough.clip(0.0, 1.0),
    )
}

// ---------------------------------------------------------------------------
// PNG output
// ---------------------------------------------------------------------------

fn save_png(path: &Path, a: &Arr, color: png::ColorType) -> Result<(), String> {
    let (h, w) = (a.shape[0] as u32, a.shape[1] as u32);
    let file = std::fs::File::create(path).map_err(|e| format!("OSError: {e}"))?;
    let mut enc = png::Encoder::new(std::io::BufWriter::new(file), w, h);
    enc.set_color(color);
    enc.set_depth(png::BitDepth::Eight);
    let mut wr = enc.write_header().map_err(|e| format!("OSError: {e}"))?;
    let bytes: Vec<u8> = a.d.iter().map(|&v| v as u8).collect();
    wr.write_image_data(&bytes)
        .map_err(|e| format!("OSError: {e}"))
}

fn path_str(p: &Path) -> String {
    p.to_string_lossy().replace('/', "\\")
}

/// Port of `generate_texture_pbr` (`generators/textures_2d.py:561`).
pub fn generate_texture_pbr(spec: Value, out_dir: PathBuf) -> Result<Value, String> {
    std::fs::create_dir_all(&out_dir).map_err(|e| format!("OSError: {e}"))?;
    let s = parse_spec(&spec)?;
    let mut rng = Generator::default_rng(s.seed as u128);
    let size = s.resolution.clamp(64, 2048) as usize;

    let maps = build(&s.archetype, size, &s, &mut rng);
    let (albedo, height, rough) = apply_modifiers(maps, &s, &mut rng);

    let diff_u8 = (&albedo * 255.0).clip(0.0, 255.0).astype(U8);
    let bump_u8 = (&height * 255.0).clip(0.0, 255.0).astype(U8);
    let rough_u8 = (&rough * 255.0).clip(0.0, 255.0).astype(U8);
    let nor_u8 = height_to_normal(&height, 4.0);
    let ao_u8 = height_to_ao(&height, (size as f64 / 128.0).max(2.0));

    let slug = &s.slug;
    let p = |suffix: &str| out_dir.join(format!("{slug}_{suffix}.png"));
    let (diff, nor, rough_p, bump, ao) = (p("diff"), p("nor"), p("rough"), p("bump"), p("ao"));
    save_png(&diff, &diff_u8, png::ColorType::Rgb)?;
    save_png(&nor, &nor_u8, png::ColorType::Rgb)?;
    save_png(&rough_p, &rough_u8, png::ColorType::Grayscale)?;
    save_png(&bump, &bump_u8, png::ColorType::Grayscale)?;
    save_png(&ao, &ao_u8, png::ColorType::Grayscale)?;
    Ok(json!({
        "diff": path_str(&diff),
        "nor": path_str(&nor),
        "rough": path_str(&rough_p),
        "bump": path_str(&bump),
        "ao": path_str(&ao),
    }))
}
