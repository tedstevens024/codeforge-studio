//! A Pillow work-alike for the generator ports: the same pixels as Pillow 13 for mode conversion
//! (L / LA / RGB / RGBA and the premultiplied RGBa / La used inside `resize`) and `Image.resize`
//! with every filter (fixed-point 8-bit resampling from libImaging/Resample.c, nearest-neighbour
//! from Geometry.c's ImagingScaleAffine). PNG files are read and written with the `png` crate;
//! the port compares decoded pixels, not file bytes (ADR-020).
//!
//! Pixels are stored as Pillow stores them: four bytes per pixel, `L` in byte 0, `LA` as
//! `(l, l, l, a)`, `RGB` with a padding byte.

#![allow(clippy::needless_range_loop)]

use std::path::Path;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Mode {
    L,
    LA,
    RGB,
    RGBA,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Filter {
    Nearest,
    Box,
    Bilinear,
    Hamming,
    Bicubic,
    Lanczos,
}

impl Filter {
    /// Pillow's `Resampling` ints (`Image.NEAREST == 0`, ... `LANCZOS == 1`).
    pub fn from_pil(v: i64) -> Option<Filter> {
        Some(match v {
            0 => Filter::Nearest,
            1 => Filter::Lanczos,
            2 => Filter::Bilinear,
            3 => Filter::Bicubic,
            4 => Filter::Box,
            5 => Filter::Hamming,
            _ => return None,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Img {
    pub w: usize,
    pub h: usize,
    pub mode: Mode,
    pub px: Vec<[u8; 4]>,
}

impl Mode {
    fn bands(self) -> &'static [usize] {
        match self {
            Mode::L => &[0],
            Mode::LA => &[0, 3],
            Mode::RGB => &[0, 1, 2],
            Mode::RGBA => &[0, 1, 2, 3],
        }
    }
}

fn l24(p: [u8; 4]) -> u8 {
    ((p[0] as u32 * 19595 + p[1] as u32 * 38470 + p[2] as u32 * 7471 + 0x8000) >> 16) as u8
}
fn muldiv255(a: u8, b: u8) -> u8 {
    let t = a as u32 * b as u32 + 128;
    (((t >> 8) + t) >> 8) as u8
}
fn unpremul(v: u8, a: u8) -> u8 {
    if a == 255 || a == 0 {
        v
    } else {
        ((255 * v as u32) / a as u32).min(255) as u8
    }
}

impl Img {
    pub fn new(mode: Mode, w: usize, h: usize, fill: [u8; 4]) -> Img {
        Img {
            w,
            h,
            mode,
            px: vec![fill; w * h],
        }
    }

    pub fn get(&self, x: usize, y: usize) -> [u8; 4] {
        self.px[y * self.w + x]
    }

    /// The image's bands as numpy sees them (`np.asarray(im)`), row-major.
    pub fn bands_flat(&self) -> Vec<u8> {
        let b = self.mode.bands();
        self.px
            .iter()
            .flat_map(|p| b.iter().map(move |&i| p[i]))
            .collect()
    }

    /// `Image.convert(mode)` between the four plain modes.
    pub fn convert(&self, to: Mode) -> Img {
        use Mode::*;
        let f = |p: [u8; 4]| -> [u8; 4] {
            match (self.mode, to) {
                (a, b) if a == b => p,
                (L, _) => [p[0], p[0], p[0], 255],
                (LA, L) => [p[0], 0, 0, 0],
                (LA, _) => [p[0], p[0], p[0], p[3]],
                (RGB | RGBA, L) => [l24(p), 0, 0, 0],
                (RGB, LA) => {
                    let l = l24(p);
                    [l, l, l, 255]
                }
                (RGBA, LA) => {
                    let l = l24(p);
                    [l, l, l, p[3]]
                }
                (RGB | RGBA, _) => [p[0], p[1], p[2], 255],
            }
        };
        Img {
            w: self.w,
            h: self.h,
            mode: to,
            px: self.px.iter().map(|p| f(*p)).collect(),
        }
    }

    fn premultiply(&self) -> Img {
        let px = self.px.iter().map(|p| {
            let a = p[3];
            [
                muldiv255(p[0], a),
                muldiv255(p[1], a),
                muldiv255(p[2], a),
                a,
            ]
        });
        Img {
            px: px.collect(),
            ..self.clone()
        }
    }

    fn unpremultiply(&self) -> Img {
        let px = self.px.iter().map(|p| {
            let a = p[3];
            [unpremul(p[0], a), unpremul(p[1], a), unpremul(p[2], a), a]
        });
        Img {
            px: px.collect(),
            ..self.clone()
        }
    }

    /// `Image.resize((w, h), filter)`.
    pub fn resize(&self, w: usize, h: usize, filter: Filter) -> Img {
        self.resize_box(w, h, filter, [0.0, 0.0, self.w as f32, self.h as f32])
    }

    /// `Image.resize((w, h), filter, box)` (no `reducing_gap`).
    pub fn resize_box(&self, w: usize, h: usize, filter: Filter, bx: [f32; 4]) -> Img {
        if self.w == w && self.h == h && bx == [0.0, 0.0, w as f32, h as f32] {
            return self.clone();
        }
        if matches!(self.mode, Mode::LA | Mode::RGBA) && filter != Filter::Nearest {
            let pre = self.premultiply();
            return pre.resize_core(w, h, filter, bx).unpremultiply();
        }
        self.resize_core(w, h, filter, bx)
    }

    fn resize_core(&self, w: usize, h: usize, filter: Filter, bx: [f32; 4]) -> Img {
        let int_box = bx[0].fract() == 0.0 && bx[1].fract() == 0.0;
        if int_box && bx[2] - bx[0] == w as f32 && bx[3] - bx[1] == h as f32 {
            let (x0, y0) = (bx[0] as usize, bx[1] as usize);
            let mut out = Img::new(self.mode, w, h, [0; 4]);
            for y in 0..h {
                for x in 0..w {
                    out.px[y * w + x] = self.get(x0 + x, y0 + y);
                }
            }
            return out;
        }
        match filter {
            Filter::Nearest => self.nearest(w, h, bx),
            f => resample(self, w, h, f, bx),
        }
    }

    /// Geometry.c `ImagingScaleAffine`.
    fn nearest(&self, w: usize, h: usize, bx: [f32; 4]) -> Img {
        let coord = |v: f64| if v < 0.0 { -1 } else { v as i64 };
        let a0 = (bx[2] - bx[0]) as f64 / w as f64;
        let a4 = (bx[3] - bx[1]) as f64 / h as f64;
        let mut xo = bx[0] as f64 + a0 * 0.5;
        let mut yo = bx[1] as f64 + a4 * 0.5;
        let mut tab = vec![None; w];
        for t in tab.iter_mut() {
            let xin = coord(xo);
            if xin >= 0 && (xin as usize) < self.w {
                *t = Some(xin as usize);
            }
            xo += a0;
        }
        let mut out = Img::new(self.mode, w, h, [0; 4]);
        for y in 0..h {
            let yi = coord(yo);
            if yi >= 0 && (yi as usize) < self.h {
                for x in 0..w {
                    if let Some(xi) = tab[x] {
                        out.px[y * w + x] = self.get(xi, yi as usize);
                    }
                }
            }
            yo += a4;
        }
        out
    }

    /// Read a PNG file as Pillow opens it.
    pub fn open_png(path: &Path) -> Result<Img, String> {
        let bytes = std::fs::read(path).map_err(|e| format!("FileNotFoundError: {e}"))?;
        Img::decode_png(&bytes)
    }

    /// Decode PNG bytes as Pillow opens them (palette and tRNS expanded, 16-bit cut to the high byte).
    pub fn decode_png(bytes: &[u8]) -> Result<Img, String> {
        let mut dec = png::Decoder::new(std::io::Cursor::new(bytes));
        dec.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
        let mut reader = dec
            .read_info()
            .map_err(|e| format!("PIL.UnidentifiedImageError: cannot identify image file {e}"))?;
        let mut buf = vec![0; reader.output_buffer_size()];
        let info = reader
            .next_frame(&mut buf)
            .map_err(|e| format!("OSError: {e}"))?;
        let (w, h) = (info.width as usize, info.height as usize);
        let (mode, n) = match info.color_type {
            png::ColorType::Grayscale => (Mode::L, 1),
            png::ColorType::GrayscaleAlpha => (Mode::LA, 2),
            png::ColorType::Rgb => (Mode::RGB, 3),
            _ => (Mode::RGBA, 4),
        };
        let px = (0..w * h)
            .map(|i| {
                let s = &buf[(i / w) * info.line_size + (i % w) * n..];
                match n {
                    1 => [s[0], 0, 0, 0],
                    2 => [s[0], s[0], s[0], s[1]],
                    3 => [s[0], s[1], s[2], 255],
                    _ => [s[0], s[1], s[2], s[3]],
                }
            })
            .collect();
        Ok(Img { w, h, mode, px })
    }

    /// Write the image as an 8-bit PNG file.
    pub fn save_png(&self, path: &Path) -> Result<(), String> {
        std::fs::write(path, self.encode_png()?).map_err(|e| format!("OSError: {e}"))
    }

    /// The image as 8-bit PNG bytes (the pixels Pillow writes; the compressed bytes differ, ADR-020).
    pub fn encode_png(&self) -> Result<Vec<u8>, String> {
        let mut buf = Vec::new();
        let mut enc = png::Encoder::new(&mut buf, self.w as u32, self.h as u32);
        enc.set_color(match self.mode {
            Mode::L => png::ColorType::Grayscale,
            Mode::LA => png::ColorType::GrayscaleAlpha,
            Mode::RGB => png::ColorType::Rgb,
            Mode::RGBA => png::ColorType::Rgba,
        });
        enc.set_depth(png::BitDepth::Eight);
        let mut wr = enc.write_header().map_err(|e| format!("OSError: {e}"))?;
        wr.write_image_data(&self.bands_flat())
            .map_err(|e| format!("OSError: {e}"))?;
        wr.finish().map_err(|e| format!("OSError: {e}"))?;
        Ok(buf)
    }
}

// ---- libImaging/Resample.c ---------------------------------------------------------------------

fn sinc(x: f64) -> f64 {
    if x == 0.0 {
        return 1.0;
    }
    let x = x * std::f64::consts::PI;
    x.sin() / x
}

fn filter_fn(f: Filter, x: f64) -> f64 {
    match f {
        Filter::Box => {
            if x > -0.5 && x <= 0.5 {
                1.0
            } else {
                0.0
            }
        }
        Filter::Bilinear => {
            let x = x.abs();
            if x < 1.0 { 1.0 - x } else { 0.0 }
        }
        Filter::Hamming => {
            let x = x.abs();
            if x == 0.0 {
                return 1.0;
            }
            if x >= 1.0 {
                return 0.0;
            }
            let x = x * std::f64::consts::PI;
            x.sin() / x * (0.54f32 as f64 + 0.46f32 as f64 * x.cos())
        }
        Filter::Bicubic => {
            let a = -0.5;
            let x = x.abs();
            if x < 1.0 {
                ((a + 2.0) * x - (a + 3.0)) * x * x + 1.0
            } else if x < 2.0 {
                (((x - 5.0) * x + 8.0) * x - 4.0) * a
            } else {
                0.0
            }
        }
        Filter::Lanczos => {
            if (-3.0..3.0).contains(&x) {
                sinc(x) * sinc(x / 3.0)
            } else {
                0.0
            }
        }
        Filter::Nearest => 0.0,
    }
}

fn support(f: Filter) -> f64 {
    match f {
        Filter::Box => 0.5,
        Filter::Bilinear | Filter::Hamming => 1.0,
        Filter::Bicubic => 2.0,
        Filter::Lanczos => 3.0,
        Filter::Nearest => 0.0,
    }
}

const PRECISION_BITS: i32 = 32 - 8 - 2;

struct Coeffs {
    ksize: usize,
    bounds: Vec<(i32, i32)>,
    kk: Vec<i32>,
}

fn precompute(in_size: i32, in0: f32, in1: f32, out_size: usize, f: Filter) -> Coeffs {
    let scale = (in1 - in0) as f64 / out_size as f64;
    let filterscale = if scale < 1.0 { 1.0 } else { scale };
    let sup = support(f) * filterscale;
    let ksize = sup.ceil() as usize * 2 + 1;
    let inv = 1.0 / filterscale;
    let mut bounds = Vec::with_capacity(out_size);
    let mut kk = vec![0i32; out_size * ksize];
    let mut k = vec![0.0f64; ksize];
    for xx in 0..out_size {
        let center = in0 as f64 + (xx as f64 + 0.5) * scale;
        let xmin = ((center - sup + 0.5) as i32).max(0);
        let xmax = ((center + sup + 0.5) as i32).min(in_size) - xmin;
        let mut ww = 0.0;
        for x in 0..ksize {
            k[x] = 0.0;
        }
        for x in 0..xmax.max(0) as usize {
            let w = filter_fn(f, ((x as i32 + xmin) as f64 - center + 0.5) * inv);
            k[x] = w;
            ww += w;
        }
        if ww != 0.0 {
            for x in 0..xmax.max(0) as usize {
                k[x] /= ww;
            }
        }
        for x in 0..ksize {
            let v = k[x] * (1i64 << PRECISION_BITS) as f64;
            kk[xx * ksize + x] = if k[x] < 0.0 {
                (-0.5 + v) as i32
            } else {
                (0.5 + v) as i32
            };
        }
        bounds.push((xmin, xmax));
    }
    Coeffs { ksize, bounds, kk }
}

fn clip8(v: i32) -> u8 {
    (v >> PRECISION_BITS).clamp(0, 255) as u8
}

fn horizontal(im: &Img, w: usize, h: usize, offset: usize, c: &Coeffs) -> Img {
    let bands = im.mode.bands();
    let mut out = Img::new(im.mode, w, h, [0; 4]);
    for yy in 0..h {
        for xx in 0..w {
            let (xmin, xmax) = c.bounds[xx];
            let k = &c.kk[xx * c.ksize..];
            let mut p = [0u8; 4];
            for &b in bands {
                let mut ss: i32 = 1 << (PRECISION_BITS - 1);
                for x in 0..xmax.max(0) as usize {
                    let v = im.px[(yy + offset) * im.w + x + xmin as usize][b] as i32;
                    ss = ss.wrapping_add(v.wrapping_mul(k[x]));
                }
                p[b] = clip8(ss);
            }
            out.px[yy * w + xx] = p;
        }
    }
    out
}

fn vertical(im: &Img, w: usize, h: usize, c: &Coeffs) -> Img {
    let bands = im.mode.bands();
    let mut out = Img::new(im.mode, w, h, [0; 4]);
    for yy in 0..h {
        let (ymin, ymax) = c.bounds[yy];
        let k = &c.kk[yy * c.ksize..];
        for xx in 0..w {
            let mut p = [0u8; 4];
            for &b in bands {
                let mut ss: i32 = 1 << (PRECISION_BITS - 1);
                for y in 0..ymax.max(0) as usize {
                    let v = im.px[(y + ymin as usize) * im.w + xx][b] as i32;
                    ss = ss.wrapping_add(v.wrapping_mul(k[y]));
                }
                p[b] = clip8(ss);
            }
            out.px[yy * w + xx] = p;
        }
    }
    out
}

/// `ImagingResampleInner`: two separable passes, the cheaper order first.
fn resample(im: &Img, xsize: usize, ysize: usize, f: Filter, bx: [f32; 4]) -> Img {
    let need_h = xsize != im.w || bx[0] != 0.0 || bx[2] != xsize as f32;
    let need_v = ysize != im.h || bx[1] != 0.0 || bx[3] != ysize as f32;
    let (iw, ih, xs, ys) = (im.w as i64, im.h as i64, xsize as i64, ysize as i64);
    let horizontal_first = !((ih - ys) > 0 && (ih - ys) > (iw - xs) * 2);
    let mut vert = None;
    if (need_h && horizontal_first) || need_v {
        vert = Some(precompute(im.h as i32, bx[1], bx[3], ysize, f));
    }
    let mut cur: Option<Img> = None;
    if horizontal_first {
        if need_h {
            let v = vert.as_mut().expect("vertical coefficients");
            let first = v.bounds[0].0;
            let last = v.bounds[ysize - 1].0 + v.bounds[ysize - 1].1;
            for b in v.bounds.iter_mut() {
                b.0 -= first;
            }
            let hc = precompute(im.w as i32, bx[0], bx[2], xsize, f);
            cur = Some(horizontal(
                im,
                xsize,
                (last - first) as usize,
                first as usize,
                &hc,
            ));
        }
        if need_v {
            let src = cur.as_ref().unwrap_or(im);
            cur = Some(vertical(
                src,
                xsize,
                ysize,
                vert.as_ref().expect("vertical coefficients"),
            ));
        }
    } else {
        if need_v {
            cur = Some(vertical(
                im,
                im.w,
                ysize,
                vert.as_ref().expect("vertical coefficients"),
            ));
        }
        if need_h {
            let hc = precompute(im.w as i32, bx[0], bx[2], xsize, f);
            let src = cur.as_ref().unwrap_or(im);
            cur = Some(horizontal(src, xsize, ysize, 0, &hc));
        }
    }
    cur.unwrap_or_else(|| im.clone())
}
