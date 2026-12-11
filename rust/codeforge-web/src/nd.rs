//! A small numpy 1.26 work-alike for the generator ports, so a ported generator computes the same
//! numbers as the Python one:
//!
//! - every array keeps numpy's dtype ([`DType`]); values are stored as `f64` and rounded to the
//!   dtype after each operation (for `+ - * /` and `sqrt` on float32 this gives exactly float32
//!   arithmetic);
//! - numpy 1.26's casting: array-array promotion, and value-based casting for Python scalars
//!   (`f32_array * 0.5` stays float32, `int_array * 0.5` becomes float64);
//! - broadcasting, `[..., None]` ([`Arr::e`]), `np.roll`, fancy indexing ([`Arr::take2`]);
//! - numpy's own float32 `sin`/`cos`/`exp` (its AVX2+FMA3 code, not the C library's), and the C
//!   library for float64, as numpy does on this machine;
//! - `np.sum` (pairwise), `scipy.ndimage.gaussian_filter`, `np.linspace`, `np.meshgrid`.

#![allow(clippy::needless_range_loop)]
// numpy's constants are kept digit for digit.
#![allow(clippy::excessive_precision)]

use crate::np_random::Generator;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum DType {
    Bool,
    U8,
    I32,
    I64,
    F32,
    F64,
}

impl DType {
    pub fn is_float(self) -> bool {
        matches!(self, DType::F32 | DType::F64)
    }
    fn rank_int(self) -> u8 {
        match self {
            DType::Bool => 0,
            DType::U8 => 1,
            DType::I32 => 2,
            DType::I64 => 3,
            _ => 9,
        }
    }
}

/// numpy's array-array promotion (`np.result_type(a, b)`).
pub fn promote(a: DType, b: DType) -> DType {
    use DType::*;
    if a == b {
        return a;
    }
    match (a.is_float(), b.is_float()) {
        (true, true) => F64,
        (true, false) | (false, true) => {
            let (f, i) = if a.is_float() { (a, b) } else { (b, a) };
            if f == F64 {
                F64
            } else if matches!(i, Bool | U8) {
                F32
            } else {
                F64
            }
        }
        (false, false) => {
            if a.rank_int() >= b.rank_int() {
                a
            } else {
                b
            }
        }
    }
}

/// A Python scalar in an expression with an array.
#[derive(Clone, Copy, Debug)]
pub enum Sc {
    /// a Python `float`
    F(f64),
    /// a Python `int`
    I(i64),
}

fn promote_scalar(a: DType, s: Sc) -> DType {
    match s {
        Sc::F(_) => {
            if a.is_float() {
                a
            } else {
                DType::F64
            }
        }
        Sc::I(v) => match a {
            DType::Bool => DType::I64,
            DType::U8 if !(0..=255).contains(&v) => DType::I64,
            DType::I32 if v < i32::MIN as i64 || v > i32::MAX as i64 => DType::I64,
            other => other,
        },
    }
}

/// Round/convert a value to `dt` the way numpy stores it (float->int truncates toward zero).
pub fn cast(v: f64, dt: DType) -> f64 {
    match dt {
        DType::F64 => v,
        DType::F32 => v as f32 as f64,
        DType::I64 => {
            if v.is_finite() {
                v.trunc()
            } else {
                i64::MIN as f64
            }
        }
        DType::I32 => (v as i64 as i32) as f64,
        DType::U8 => (v as i64 as u8) as f64,
        DType::Bool => {
            if v != 0.0 {
                1.0
            } else {
                0.0
            }
        }
    }
}

#[derive(Clone, Debug)]
pub struct Arr {
    pub shape: Vec<usize>,
    pub dt: DType,
    pub d: Vec<f64>,
}

#[derive(Clone, Copy)]
enum Op {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
    Min,
    Max,
    Lt,
    Le,
    Gt,
    Ge,
    Eq,
    And,
    Or,
    Pow,
}

fn py_mod_f(a: f64, b: f64) -> f64 {
    // npy_remainder
    let m = a % b;
    if b == 0.0 {
        return m;
    }
    if m != 0.0 {
        if (b < 0.0) != (m < 0.0) {
            return m + b;
        }
        m
    } else {
        0.0f64.copysign(b)
    }
}

fn py_mod_i(a: f64, b: f64) -> f64 {
    let (a, b) = (a as i64, b as i64);
    if b == 0 {
        return 0.0;
    }
    let mut r = a % b;
    if r != 0 && ((r < 0) != (b < 0)) {
        r += b;
    }
    r as f64
}

fn apply(op: Op, a: f64, b: f64, dt: DType) -> f64 {
    match op {
        Op::Add => cast(a + b, dt),
        Op::Sub => cast(a - b, dt),
        Op::Mul => cast(a * b, dt),
        Op::Div => cast(a / b, dt),
        Op::Rem => {
            if dt.is_float() {
                cast(py_mod_f(a, b), dt)
            } else {
                cast(py_mod_i(a, b), dt)
            }
        }
        Op::Min => {
            if a.is_nan() || b.is_nan() {
                f64::NAN
            } else if b < a {
                b
            } else {
                a
            }
        }
        Op::Max => {
            if a.is_nan() || b.is_nan() {
                f64::NAN
            } else if b > a {
                b
            } else {
                a
            }
        }
        Op::Pow => match dt {
            DType::F32 => (a as f32).powf(b as f32) as f64,
            DType::F64 => a.powf(b),
            _ => cast((a as i64).pow(b as u32) as f64, dt),
        },
        Op::Lt => (a < b) as u8 as f64,
        Op::Le => (a <= b) as u8 as f64,
        Op::Gt => (a > b) as u8 as f64,
        Op::Ge => (a >= b) as u8 as f64,
        Op::Eq => (a == b) as u8 as f64,
        Op::And => ((a != 0.0) && (b != 0.0)) as u8 as f64,
        Op::Or => ((a != 0.0) || (b != 0.0)) as u8 as f64,
    }
}

fn is_cmp(op: Op) -> bool {
    matches!(
        op,
        Op::Lt | Op::Le | Op::Gt | Op::Ge | Op::Eq | Op::And | Op::Or
    )
}

fn broadcast_shape(a: &[usize], b: &[usize]) -> Vec<usize> {
    let n = a.len().max(b.len());
    let mut out = vec![0; n];
    for i in 0..n {
        let da = if i + a.len() >= n {
            a[i + a.len() - n]
        } else {
            1
        };
        let db = if i + b.len() >= n {
            b[i + b.len() - n]
        } else {
            1
        };
        out[i] = if da == db {
            da
        } else if da == 1 {
            db
        } else if db == 1 {
            da
        } else {
            panic!("operands could not be broadcast together with shapes {a:?} {b:?}")
        };
    }
    out
}

/// Strides (in elements) of `shape` seen through broadcast `out` (0 on broadcast axes).
fn bstrides(shape: &[usize], out: &[usize]) -> Vec<usize> {
    let n = out.len();
    let mut st = vec![0usize; n];
    let mut acc = 1usize;
    for k in (0..shape.len()).rev() {
        let i = k + n - shape.len();
        st[i] = if shape[k] == 1 { 0 } else { acc };
        acc *= shape[k];
    }
    st
}

fn for_each_index(out: &[usize], strides: &[&[usize]], mut f: impl FnMut(usize, &[usize])) {
    let total: usize = out.iter().product();
    let n = out.len();
    let mut idx = vec![0usize; n];
    let mut offs = vec![0usize; strides.len()];
    for flat in 0..total {
        f(flat, &offs);
        // increment
        let mut ax = n;
        while ax > 0 {
            ax -= 1;
            idx[ax] += 1;
            for (o, s) in offs.iter_mut().zip(strides) {
                *o += s[ax];
            }
            if idx[ax] < out[ax] {
                break;
            }
            for (o, s) in offs.iter_mut().zip(strides) {
                *o -= s[ax] * out[ax];
            }
            idx[ax] = 0;
        }
    }
}

fn zip2(a: &Arr, b: &Arr, dt_in: DType, dt_out: DType, f: impl Fn(f64, f64) -> f64) -> Arr {
    let ca = |v: f64| if a.dt == dt_in { v } else { cast(v, dt_in) };
    let cb = |v: f64| if b.dt == dt_in { v } else { cast(v, dt_in) };
    if a.shape == b.shape {
        let d =
            a.d.iter()
                .zip(&b.d)
                .map(|(&x, &y)| f(ca(x), cb(y)))
                .collect();
        return Arr {
            shape: a.shape.clone(),
            dt: dt_out,
            d,
        };
    }
    if b.d.len() == 1 && b.shape.len() <= a.shape.len() {
        let y = cb(b.d[0]);
        let d = a.d.iter().map(|&x| f(ca(x), y)).collect();
        return Arr {
            shape: a.shape.clone(),
            dt: dt_out,
            d,
        };
    }
    if a.d.len() == 1 && a.shape.len() <= b.shape.len() {
        let x = ca(a.d[0]);
        let d = b.d.iter().map(|&y| f(x, cb(y))).collect();
        return Arr {
            shape: b.shape.clone(),
            dt: dt_out,
            d,
        };
    }
    let out = broadcast_shape(&a.shape, &b.shape);
    let sa = bstrides(&a.shape, &out);
    let sb = bstrides(&b.shape, &out);
    let total: usize = out.iter().product();
    let mut d = vec![0.0; total];
    for_each_index(&out, &[&sa, &sb], |flat, o| {
        d[flat] = f(ca(a.d[o[0]]), cb(b.d[o[1]]));
    });
    Arr {
        shape: out,
        dt: dt_out,
        d,
    }
}

fn binop(a: &Arr, b: &Arr, op: Op) -> Arr {
    let mut dt = promote(a.dt, b.dt);
    if matches!(op, Op::Div) && !dt.is_float() {
        dt = DType::F64;
    }
    let out = if is_cmp(op) { DType::Bool } else { dt };
    zip2(a, b, dt, out, |x, y| apply(op, x, y, dt))
}

fn binop_s(a: &Arr, s: Sc, op: Op, scalar_left: bool) -> Arr {
    let mut dt = promote_scalar(a.dt, s);
    if matches!(op, Op::Div) && !dt.is_float() {
        dt = DType::F64;
    }
    let sv = cast(
        match s {
            Sc::F(v) => v,
            Sc::I(v) => v as f64,
        },
        dt,
    );
    let out = if is_cmp(op) { DType::Bool } else { dt };
    let conv = a.dt != dt;
    let d =
        a.d.iter()
            .map(|&x| {
                let x = if conv { cast(x, dt) } else { x };
                if scalar_left {
                    apply(op, sv, x, dt)
                } else {
                    apply(op, x, sv, dt)
                }
            })
            .collect();
    Arr {
        shape: a.shape.clone(),
        dt: out,
        d,
    }
}

// ------------------------------------------------------------------------------------------
// Construction
// ------------------------------------------------------------------------------------------

impl Arr {
    pub fn new(shape: Vec<usize>, dt: DType, d: Vec<f64>) -> Self {
        debug_assert_eq!(shape.iter().product::<usize>(), d.len());
        Arr { shape, dt, d }
    }
    pub fn full(shape: &[usize], v: f64, dt: DType) -> Self {
        let n = shape.iter().product();
        Arr {
            shape: shape.to_vec(),
            dt,
            d: vec![cast(v, dt); n],
        }
    }
    pub fn zeros(shape: &[usize], dt: DType) -> Self {
        Self::full(shape, 0.0, dt)
    }
    /// `np.array([..], dtype)`
    pub fn from_vec(v: &[f64], dt: DType) -> Self {
        Arr {
            shape: vec![v.len()],
            dt,
            d: v.iter().map(|&x| cast(x, dt)).collect(),
        }
    }
    /// `np.arange(n)` (int64)
    pub fn arange(n: usize) -> Self {
        Arr {
            shape: vec![n],
            dt: DType::I64,
            d: (0..n).map(|i| i as f64).collect(),
        }
    }
    /// `np.linspace(start, stop, num, endpoint=..., dtype=dt)`
    pub fn linspace(start: f64, stop: f64, num: usize, endpoint: bool, dt: DType) -> Self {
        let div = if endpoint { num.saturating_sub(1) } else { num } as f64;
        let delta = stop - start;
        let step = delta / div;
        let mut d: Vec<f64> = (0..num)
            .map(|i| {
                let y = if step == 0.0 {
                    (i as f64 / div) * delta
                } else {
                    i as f64 * step
                };
                y + start
            })
            .collect();
        if endpoint && num > 1 {
            d[num - 1] = stop;
        }
        Arr {
            shape: vec![num],
            dt,
            d: d.into_iter().map(|v| cast(v, dt)).collect(),
        }
    }
    pub fn scalar(v: f64, dt: DType) -> Self {
        Arr {
            shape: vec![],
            dt,
            d: vec![cast(v, dt)],
        }
    }
    pub fn len(&self) -> usize {
        self.d.len()
    }
    pub fn is_empty(&self) -> bool {
        self.d.is_empty()
    }
    pub fn rows(&self) -> usize {
        self.shape[0]
    }
    pub fn cols(&self) -> usize {
        self.shape[1]
    }
    pub fn at2(&self, i: usize, j: usize) -> f64 {
        self.d[i * self.shape[1] + j]
    }
}

/// `np.meshgrid(y, x, indexing="ij")`
pub fn meshgrid_ij(y: &Arr, x: &Arr) -> (Arr, Arr) {
    let (h, w) = (y.len(), x.len());
    let mut yy = Vec::with_capacity(h * w);
    let mut xx = Vec::with_capacity(h * w);
    for i in 0..h {
        for j in 0..w {
            yy.push(y.d[i]);
            xx.push(x.d[j]);
        }
    }
    (
        Arr::new(vec![h, w], y.dt, yy),
        Arr::new(vec![h, w], x.dt, xx),
    )
}

// ------------------------------------------------------------------------------------------
// Element-wise methods
// ------------------------------------------------------------------------------------------

fn float_dt(dt: DType) -> DType {
    match dt {
        DType::F32 => DType::F32,
        DType::Bool | DType::U8 => DType::F32,
        _ => DType::F64,
    }
}

impl Arr {
    fn map_dt(&self, dt: DType, f: impl Fn(f64) -> f64) -> Arr {
        Arr {
            shape: self.shape.clone(),
            dt,
            d: self.d.iter().map(|&v| f(v)).collect(),
        }
    }
    pub fn astype(&self, dt: DType) -> Arr {
        self.map_dt(dt, |v| cast(v, dt))
    }
    /// `a[..., None]`
    pub fn e(&self) -> Arr {
        let mut s = self.shape.clone();
        s.push(1);
        Arr {
            shape: s,
            dt: self.dt,
            d: self.d.clone(),
        }
    }
    pub fn reshape(&self, shape: &[usize]) -> Arr {
        assert_eq!(shape.iter().product::<usize>(), self.d.len());
        Arr {
            shape: shape.to_vec(),
            dt: self.dt,
            d: self.d.clone(),
        }
    }
    pub fn floor(&self) -> Arr {
        if !self.dt.is_float() {
            return self.clone();
        }
        self.map_dt(self.dt, f64::floor)
    }
    pub fn round(&self) -> Arr {
        if !self.dt.is_float() {
            return self.clone();
        }
        self.map_dt(self.dt, f64::round_ties_even)
    }
    pub fn abs(&self) -> Arr {
        self.map_dt(self.dt, f64::abs)
    }
    pub fn neg(&self) -> Arr {
        self.map_dt(self.dt, |v| cast(-v, self.dt))
    }
    pub fn sqrt(&self) -> Arr {
        let dt = float_dt(self.dt);
        self.map_dt(dt, |v| cast(v.sqrt(), dt))
    }
    pub fn exp(&self) -> Arr {
        let dt = float_dt(self.dt);
        match dt {
            DType::F32 => self.map_dt(dt, |v| np_expf(v as f32) as f64),
            _ => self.map_dt(dt, f64::exp),
        }
    }
    pub fn sin(&self) -> Arr {
        let dt = float_dt(self.dt);
        match dt {
            DType::F32 => self.map_dt(dt, |v| np_sincosf(v as f32, false) as f64),
            _ => self.map_dt(dt, f64::sin),
        }
    }
    pub fn cos(&self) -> Arr {
        let dt = float_dt(self.dt);
        match dt {
            DType::F32 => self.map_dt(dt, |v| np_sincosf(v as f32, true) as f64),
            _ => self.map_dt(dt, f64::cos),
        }
    }
    /// `np.power(a, p)` with a Python float exponent
    pub fn powf(&self, p: f64) -> Arr {
        binop_s(self, Sc::F(p), Op::Pow, false)
    }
    pub fn pow_arr(&self, p: &Arr) -> Arr {
        binop(self, p, Op::Pow)
    }
    /// `np.clip(a, lo, hi)` with Python float bounds
    pub fn clip(&self, lo: f64, hi: f64) -> Arr {
        self.maximum_s(lo).minimum_s(hi)
    }
    pub fn minimum(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Min)
    }
    pub fn maximum(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Max)
    }
    pub fn minimum_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Min, false)
    }
    pub fn maximum_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Max, false)
    }
    pub fn lt(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Lt)
    }
    pub fn gt(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Gt)
    }
    pub fn lt_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Lt, false)
    }
    pub fn le_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Le, false)
    }
    pub fn gt_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Gt, false)
    }
    pub fn ge_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Ge, false)
    }
    pub fn eq_s(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Eq, false)
    }
    pub fn and(&self, o: &Arr) -> Arr {
        binop(self, o, Op::And)
    }
    pub fn or(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Or)
    }
    /// `a % s` with a Python int
    pub fn rem_i(&self, s: i64) -> Arr {
        binop_s(self, Sc::I(s), Op::Rem, false)
    }
    pub fn rem_f(&self, s: f64) -> Arr {
        binop_s(self, Sc::F(s), Op::Rem, false)
    }
    pub fn rem(&self, o: &Arr) -> Arr {
        binop(self, o, Op::Rem)
    }
    pub fn add_i(&self, s: i64) -> Arr {
        binop_s(self, Sc::I(s), Op::Add, false)
    }
    pub fn sub_i(&self, s: i64) -> Arr {
        binop_s(self, Sc::I(s), Op::Sub, false)
    }
    pub fn mul_i(&self, s: i64) -> Arr {
        binop_s(self, Sc::I(s), Op::Mul, false)
    }
    /// `s - a` with a Python int
    pub fn rsub_i(&self, s: i64) -> Arr {
        binop_s(self, Sc::I(s), Op::Sub, true)
    }
    /// `np.roll(a, shift, axis)` for 2-D arrays
    pub fn roll(&self, shift: i64, axis: usize) -> Arr {
        let (h, w) = (self.shape[0] as i64, self.shape[1] as i64);
        let mut d = vec![0.0; self.d.len()];
        let rest: usize = self.shape[2..].iter().product();
        for i in 0..h {
            for j in 0..w {
                let (si, sj) = if axis == 0 {
                    ((i - shift).rem_euclid(h), j)
                } else {
                    (i, (j - shift).rem_euclid(w))
                };
                let dst = ((i * w + j) as usize) * rest;
                let src = ((si * w + sj) as usize) * rest;
                d[dst..dst + rest].copy_from_slice(&self.d[src..src + rest]);
            }
        }
        Arr {
            shape: self.shape.clone(),
            dt: self.dt,
            d,
        }
    }
    /// `grid[iy, ix]` for a 2-D (or 1-D when `ix` is None) grid and integer index arrays
    pub fn take2(&self, iy: &Arr, ix: Option<&Arr>) -> Arr {
        let n = |v: f64, len: usize| -> usize {
            let v = v as i64;
            (if v < 0 { v + len as i64 } else { v }) as usize
        };
        match ix {
            Some(ix) => {
                let w = self.shape[1];
                let (yy, xx) = (iy, ix);
                let out = broadcast_shape(&yy.shape, &xx.shape);
                let sa = bstrides(&yy.shape, &out);
                let sb = bstrides(&xx.shape, &out);
                let total: usize = out.iter().product();
                let mut d = vec![0.0; total];
                for_each_index(&out, &[&sa, &sb], |flat, o| {
                    let r = n(yy.d[o[0]], self.shape[0]);
                    let c = n(xx.d[o[1]], w);
                    d[flat] = self.d[r * w + c];
                });
                Arr {
                    shape: out,
                    dt: self.dt,
                    d,
                }
            }
            None => {
                let d = iy.d.iter().map(|&v| self.d[n(v, self.d.len())]).collect();
                Arr {
                    shape: iy.shape.clone(),
                    dt: self.dt,
                    d,
                }
            }
        }
    }
    /// `np.sum(a)` over the whole (contiguous) array, numpy's pairwise order.
    pub fn sum(&self) -> f64 {
        let dt = if self.dt.is_float() {
            self.dt
        } else {
            DType::I64
        };
        if self.d.is_empty() {
            return 0.0;
        }
        if dt.is_float() {
            pairwise_sum(&self.d, dt)
        } else {
            self.d.iter().sum()
        }
    }
    pub fn max(&self) -> f64 {
        self.d.iter().copied().fold(f64::NEG_INFINITY, f64::max)
    }
    pub fn min(&self) -> f64 {
        self.d.iter().copied().fold(f64::INFINITY, f64::min)
    }
}

/// `np.where(cond, a, b)`
pub fn where_(c: &Arr, a: &Arr, b: &Arr) -> Arr {
    let dt = promote(a.dt, b.dt);
    let out = broadcast_shape(&broadcast_shape(&c.shape, &a.shape), &b.shape);
    let sc = bstrides(&c.shape, &out);
    let sa = bstrides(&a.shape, &out);
    let sb = bstrides(&b.shape, &out);
    let total: usize = out.iter().product();
    let mut d = vec![0.0; total];
    for_each_index(&out, &[&sc, &sa, &sb], |flat, o| {
        d[flat] = if c.d[o[0]] != 0.0 {
            cast(a.d[o[1]], dt)
        } else {
            cast(b.d[o[2]], dt)
        };
    });
    Arr { shape: out, dt, d }
}

/// `np.stack(arrs, axis=-1)`
pub fn stack_last(arrs: &[&Arr]) -> Arr {
    let dt = arrs
        .iter()
        .skip(1)
        .fold(arrs[0].dt, |acc, a| promote(acc, a.dt));
    let n = arrs[0].d.len();
    let k = arrs.len();
    let mut d = vec![0.0; n * k];
    for (c, a) in arrs.iter().enumerate() {
        for i in 0..n {
            d[i * k + c] = cast(a.d[i], dt);
        }
    }
    let mut shape = arrs[0].shape.clone();
    shape.push(k);
    Arr { shape, dt, d }
}

fn pairwise_sum(a: &[f64], dt: DType) -> f64 {
    let c = |v: f64| cast(v, dt);
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for &v in a {
            res = c(res + v);
        }
        res
    } else if n <= 128 {
        let mut r = [0.0f64; 8];
        r.copy_from_slice(&a[..8]);
        let mut i = 8;
        while i < n - (n % 8) {
            for k in 0..8 {
                r[k] = c(r[k] + a[i + k]);
            }
            i += 8;
        }
        let mut res = c(c(c(r[0] + r[1]) + c(r[2] + r[3])) + c(c(r[4] + r[5]) + c(r[6] + r[7])));
        while i < n {
            res = c(res + a[i]);
            i += 1;
        }
        res
    } else {
        let mut n2 = n / 2;
        n2 -= n2 % 8;
        c(pairwise_sum(&a[..n2], dt) + pairwise_sum(&a[n2..], dt))
    }
}

macro_rules! ops {
    ($tr:ident, $m:ident, $op:expr) => {
        impl std::ops::$tr<&Arr> for &Arr {
            type Output = Arr;
            fn $m(self, o: &Arr) -> Arr {
                binop(self, o, $op)
            }
        }
        impl std::ops::$tr<Arr> for Arr {
            type Output = Arr;
            fn $m(self, o: Arr) -> Arr {
                binop(&self, &o, $op)
            }
        }
        impl std::ops::$tr<&Arr> for Arr {
            type Output = Arr;
            fn $m(self, o: &Arr) -> Arr {
                binop(&self, o, $op)
            }
        }
        impl std::ops::$tr<Arr> for &Arr {
            type Output = Arr;
            fn $m(self, o: Arr) -> Arr {
                binop(self, &o, $op)
            }
        }
        impl std::ops::$tr<f64> for &Arr {
            type Output = Arr;
            fn $m(self, s: f64) -> Arr {
                binop_s(self, Sc::F(s), $op, false)
            }
        }
        impl std::ops::$tr<f64> for Arr {
            type Output = Arr;
            fn $m(self, s: f64) -> Arr {
                binop_s(&self, Sc::F(s), $op, false)
            }
        }
        impl std::ops::$tr<&Arr> for f64 {
            type Output = Arr;
            fn $m(self, a: &Arr) -> Arr {
                binop_s(a, Sc::F(self), $op, true)
            }
        }
        impl std::ops::$tr<Arr> for f64 {
            type Output = Arr;
            fn $m(self, a: Arr) -> Arr {
                binop_s(&a, Sc::F(self), $op, true)
            }
        }
    };
}
ops!(Add, add, Op::Add);
ops!(Sub, sub, Op::Sub);
ops!(Mul, mul, Op::Mul);
ops!(Div, div, Op::Div);

impl std::ops::Neg for &Arr {
    type Output = Arr;
    fn neg(self) -> Arr {
        Arr::neg(self)
    }
}
impl std::ops::Neg for Arr {
    type Output = Arr;
    fn neg(self) -> Arr {
        Arr::neg(&self)
    }
}

// ------------------------------------------------------------------------------------------
// numpy's float32 sin/cos/exp (AVX2 + FMA3 kernels of numpy 1.26, done one lane at a time)
// ------------------------------------------------------------------------------------------

fn rint_magic(x: f32) -> f32 {
    let m = f32::from_bits(0x4b40_0000); // 0x1.8p23
    (x + m) - m
}

/// numpy `FLOAT_sin` / `FLOAT_cos` (loops_trigonometric.dispatch.c.src, simd_sincos_f32).
pub fn np_sincosf(x: f32, cos: bool) -> f32 {
    if x.is_nan() {
        return f32::NAN;
    }
    let max_cody = if cos { 71476.0625f32 } else { 117435.992f32 };
    if x.abs() > max_cody {
        return if cos { x.cos() } else { x.sin() };
    }
    let two_over_pi = f32::from_bits(0x3f22_f983); // 0x1.45f306p-1
    let c_hi = -f32::from_bits(0x3fc9_0fd8); // -0x1.921fb0p+00
    let c_med = -f32::from_bits(0x34a8_885a); // -0x1.5110b4p-22
    let c_lo = -f32::from_bits(0x27c2_34c4); // -0x1.846988p-48
    let q = rint_magic(x * two_over_pi);
    let mut r = q.mul_add(c_hi, x);
    r = q.mul_add(c_med, r);
    r = q.mul_add(c_lo, r);
    let r2 = r * r;
    // cosine poly
    let mut c = f32::from_bits(0x37cc_730b).mul_add(r2, -f32::from_bits(0x3ab6_036e));
    c = c.mul_add(r2, f32::from_bits(0x3d2a_aa9e));
    c = c.mul_add(r2, -0.5);
    c = c.mul_add(r2, 1.0);
    // sine poly
    let mut s = f32::from_bits(0x363e_9dde).mul_add(r2, -f32::from_bits(0x3950_35dd));
    s = s.mul_add(r2, f32::from_bits(0x3c08_88cd));
    s = s.mul_add(r2, -f32::from_bits(0x3e2a_aaab));
    s = s.mul_add(r2, 0.0);
    s = s.mul_add(r, r);
    let mut iq = q.round_ties_even() as i32;
    if cos {
        iq = iq.wrapping_add(1);
    }
    let mut v = if iq & 1 == 0 { s } else { c };
    if iq & 2 == 2 {
        v = 0.0 - v;
    }
    v
}

/// numpy `FLOAT_exp` (loops_exponent_log.dispatch.c.src, simd_exp_FLOAT, AVX2 + FMA3).
pub fn np_expf(x: f32) -> f32 {
    if x.is_nan() {
        return f32::NAN;
    }
    let xmax = 88.722_84_f32;
    let xmin = -103.972_08_f32;
    if x >= xmax {
        return f32::INFINITY;
    }
    if x <= xmin {
        return 0.0;
    }
    let log2e = std::f32::consts::LOG2_E;
    let q = rint_magic(x * log2e);
    let c1 = -6.931_457_5e-1_f32;
    let c2 = -1.428_606_8e-6_f32;
    let mut r = q.mul_add(c1, x);
    r = q.mul_add(c2, r);
    r = q.mul_add(0.0, r);
    let p0 = 9.999_999_999_980_871e-1_f32;
    let p1 = 7.257_664_613_233_124e-1_f32;
    let p2 = 2.473_615_434_895_521e-1_f32;
    let p3 = 5.114_512_081_637_298e-2_f32;
    let p4 = 6.757_896_990_527_505e-3_f32;
    let p5 = 5.082_762_527_590_694e-4_f32;
    let q0 = 1.0_f32;
    let q1 = -2.742_335_390_411_667_5e-1_f32;
    let q2 = 2.159_509_375_685_83e-2_f32;
    let mut num = p5.mul_add(r, p4);
    num = num.mul_add(r, p3);
    num = num.mul_add(r, p2);
    num = num.mul_add(r, p1);
    num = num.mul_add(r, p0);
    let mut den = q2.mul_add(r, q1);
    den = den.mul_add(r, q0);
    let poly = num / den;
    // scalef: poly * 2^q by adding q to the exponent bits
    if q <= -125.0 {
        let diff = -(q - -125.0);
        let two_pow = 1i32.wrapping_shl(diff.round_ties_even() as u32);
        let qq = q.max(-125.0);
        let p = f32::from_bits(
            (poly.to_bits() as i32).wrapping_add((qq.round_ties_even() as i32) << 23) as u32,
        );
        p / two_pow as f32
    } else {
        f32::from_bits(
            (poly.to_bits() as i32).wrapping_add((q.round_ties_even() as i32) << 23) as u32,
        )
    }
}

// ------------------------------------------------------------------------------------------
// scipy.ndimage.gaussian_filter
// ------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Mode {
    Reflect,
    Wrap,
    Nearest,
    Mirror,
    Constant,
}

/// scipy `_gaussian_kernel1d(sigma, 0, radius)` (already in correlate order: it is symmetric)
pub fn gaussian_kernel1d(sigma: f64, radius: usize) -> Vec<f64> {
    let sigma2 = sigma * sigma;
    let k = -0.5 / sigma2;
    let r = radius as i64;
    let phi: Vec<f64> = (-r..=r).map(|x| (k * (x * x) as f64).exp()).collect();
    let s = Arr::from_vec(&phi, DType::F64).sum();
    phi.iter().map(|v| v / s).collect()
}

fn ext_index(i: i64, n: i64, mode: Mode) -> Option<usize> {
    if (0..n).contains(&i) {
        return Some(i as usize);
    }
    Some(match mode {
        Mode::Wrap => i.rem_euclid(n) as usize,
        Mode::Nearest => i.clamp(0, n - 1) as usize,
        Mode::Reflect => {
            if n == 1 {
                0
            } else {
                let p = 2 * n;
                let m = i.rem_euclid(p);
                (if m < n { m } else { p - 1 - m }) as usize
            }
        }
        Mode::Mirror => {
            if n == 1 {
                0
            } else {
                let p = 2 * n - 2;
                let m = i.rem_euclid(p);
                (if m < n { m } else { p - m }) as usize
            }
        }
        Mode::Constant => return None,
    })
}

/// scipy `correlate1d(input, weights, axis, mode=mode, cval=0)` with an odd symmetric kernel,
/// output in the input's dtype.
pub fn correlate1d_sym(a: &Arr, w: &[f64], axis: usize, mode: Mode) -> Arr {
    let size1 = (w.len() / 2) as i64;
    let fw = |j: i64| w[(j + size1) as usize];
    let n = a.shape[axis];
    let outer: usize = a.shape[..axis].iter().product();
    let inner: usize = a.shape[axis + 1..].iter().product();
    let mut out = a.clone();
    let mut line = vec![0.0; n];
    for o in 0..outer {
        for i in 0..inner {
            let base = o * n * inner + i;
            for k in 0..n {
                line[k] = a.d[base + k * inner];
            }
            let get = |idx: i64| -> f64 {
                match ext_index(idx, n as i64, mode) {
                    Some(u) => line[u],
                    None => 0.0,
                }
            };
            for ll in 0..n as i64 {
                let mut acc = get(ll) * fw(0);
                for jj in -size1..0 {
                    acc += (get(ll + jj) + get(ll - jj)) * fw(jj);
                }
                out.d[base + ll as usize * inner] = cast(acc, a.dt);
            }
        }
    }
    out
}

/// `scipy.ndimage.gaussian_filter(a, sigma, mode=mode)` (truncate 4.0), output in the input's
/// dtype (float inputs).
pub fn gaussian_filter(a: &Arr, sigma: f64, mode: Mode) -> Arr {
    if sigma <= 1e-15 {
        return a.clone();
    }
    let lw = (4.0 * sigma + 0.5) as usize;
    let w = gaussian_kernel1d(sigma, lw);
    let mut cur = a.clone();
    for axis in 0..a.shape.len() {
        cur = correlate1d_sym(&cur, &w, axis, mode);
    }
    cur
}

// ------------------------------------------------------------------------------------------
// Random arrays (numpy Generator methods with a size)
// ------------------------------------------------------------------------------------------

/// `rng.random(shape, dtype=dt)`
pub fn rng_random(rng: &mut Generator, shape: &[usize], dt: DType) -> Arr {
    let n = shape.iter().product();
    let d = match dt {
        DType::F32 => (0..n).map(|_| rng.random_f32() as f64).collect(),
        _ => (0..n).map(|_| rng.random()).collect(),
    };
    Arr::new(shape.to_vec(), dt, d)
}

/// `rng.uniform(low, high, size=shape)` (float64)
pub fn rng_uniform(rng: &mut Generator, low: f64, high: f64, shape: &[usize]) -> Arr {
    let n = shape.iter().product();
    Arr::new(
        shape.to_vec(),
        DType::F64,
        (0..n).map(|_| rng.uniform(low, high)).collect(),
    )
}

/// `rng.normal(loc, scale, size=shape)` (float64)
pub fn rng_normal(rng: &mut Generator, loc: f64, scale: f64, shape: &[usize]) -> Arr {
    let n = shape.iter().product();
    Arr::new(
        shape.to_vec(),
        DType::F64,
        (0..n).map(|_| rng.normal(loc, scale)).collect(),
    )
}

/// Python's `round(x)` for a float (ties to even), as an int.
pub fn py_round(x: f64) -> i64 {
    x.round_ties_even() as i64
}

/// Python's `round(x, ndigits)` for a float: the correctly rounded decimal (ties to even on the
/// exact binary value), read back as a float.
pub fn py_round_nd(x: f64, ndigits: i32) -> f64 {
    if !x.is_finite() || x == 0.0 {
        return x;
    }
    if ndigits >= 0 {
        let s = format!("{:.*}", ndigits as usize, x);
        let r: f64 = s.parse().unwrap_or(x);
        if r == 0.0 { 0.0f64.copysign(x) } else { r }
    } else {
        let p = 10f64.powi(-ndigits);
        let r = (x / p).round_ties_even() * p;
        if r == 0.0 { 0.0f64.copysign(x) } else { r }
    }
}

/// A float as the rust-anything bridge carries it: NaN, infinities and -0.0 as `{"$num": ..}`.
pub fn bridge_float(f: f64) -> serde_json::Value {
    if f.is_nan() {
        serde_json::json!({"$num": "NaN"})
    } else if f.is_infinite() {
        serde_json::json!({"$num": if f > 0.0 { "Infinity" } else { "-Infinity" }})
    } else if f == 0.0 && f.is_sign_negative() {
        serde_json::json!({"$num": "-0"})
    } else {
        serde_json::json!(f)
    }
}

/// A numpy array as the rust-anything bridge carries it: `{"$numpy": {dtype, shape, values}}` with
/// the values nested by shape. Float values are written as `bridge_float`, int dtypes as ints.
pub fn np_encode(dtype: &str, shape: &[usize], vals: &[f64]) -> serde_json::Value {
    fn nest(dtype: &str, shape: &[usize], vals: &[f64]) -> serde_json::Value {
        if shape.len() <= 1 {
            let is_int = dtype.starts_with("int") || dtype.starts_with("uint") || dtype == "bool";
            return serde_json::Value::Array(
                vals.iter()
                    .map(|&v| {
                        if dtype == "bool" {
                            serde_json::json!(v != 0.0)
                        } else if is_int {
                            serde_json::json!(v as i64)
                        } else {
                            bridge_float(v)
                        }
                    })
                    .collect(),
            );
        }
        let step: usize = shape[1..].iter().product();
        serde_json::Value::Array(
            (0..shape[0])
                .map(|i| nest(dtype, &shape[1..], &vals[i * step..(i + 1) * step]))
                .collect(),
        )
    }
    serde_json::json!({"$numpy": {"dtype": dtype, "shape": shape, "values": nest(dtype, shape, vals)}})
}

/// The dtype, shape and flat values of a bridged `$numpy` value.
pub fn np_decode(v: &serde_json::Value) -> Option<(String, Vec<usize>, Vec<f64>)> {
    fn flat(v: &serde_json::Value, out: &mut Vec<f64>) -> Option<()> {
        match v {
            serde_json::Value::Array(a) => a.iter().try_for_each(|x| flat(x, out)),
            serde_json::Value::Bool(b) => {
                out.push(f64::from(u8::from(*b)));
                Some(())
            }
            x => {
                out.push(bridged_number(x)?);
                Some(())
            }
        }
    }
    let o = v.get("$numpy")?;
    let dtype = o.get("dtype")?.as_str()?.to_string();
    let shape = o
        .get("shape")?
        .as_array()?
        .iter()
        .map(|s| s.as_u64().map(|u| u as usize))
        .collect::<Option<Vec<_>>>()?;
    let mut vals = vec![];
    flat(o.get("values")?, &mut vals)?;
    Some((dtype, shape, vals))
}

/// A JSON number, or the bridge's `{"$float": ".."}` / `{"$num": ..}` / `{"$int": ..}` forms.
pub fn bridged_number(v: &serde_json::Value) -> Option<f64> {
    if let Some(f) = v.as_f64() {
        return Some(f);
    }
    let o = v.as_object()?;
    if let Some(s) = o.get("$float").and_then(|s| s.as_str()) {
        return s.parse().ok();
    }
    if let Some(s) = o.get("$int").and_then(|s| s.as_str()) {
        return s.parse::<f64>().ok();
    }
    match o.get("$num")?.as_str()? {
        "NaN" => Some(f64::NAN),
        "Infinity" => Some(f64::INFINITY),
        "-Infinity" => Some(f64::NEG_INFINITY),
        _ => Some(-0.0),
    }
}
