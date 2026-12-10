//! The Rust port of `generators/glb_tools.py`: downscale the embedded textures of a GLB and
//! rewrite its binary chunk. Pixels come from `codeforge_web::pil` (Pillow's LANCZOS); the
//! re-encoded PNG bytes differ from Pillow's, so the written file is checked by decoded content
//! (ADR-020, `rust/port_tools/check_glb_tools.py`).

#![forbid(unsafe_code)]

use codeforge_web::pil::{Filter, Img};
use codeforge_web::pyjson::{dumps_compact_ascii, loads_bytes};
use codeforge_web::pyval::{N, dict_get};
use serde_json::{Value, json};

fn pad4(mut b: Vec<u8>, fill: u8) -> Vec<u8> {
    while !b.len().is_multiple_of(4) {
        b.push(fill);
    }
    b
}

fn u32_at(d: &[u8], at: usize) -> Result<usize, String> {
    d.get(at..at + 4)
        .map(|s| u32::from_le_bytes([s[0], s[1], s[2], s[3]]) as usize)
        .ok_or_else(|| "struct.error: unpack requires a buffer of 4 bytes".into())
}

/// Python `int` value of a JSON number, as used for an index or an offset.
fn int(v: &Value) -> Result<i64, String> {
    match N::from_value(v) {
        Some(N::I(i)) => Ok(i),
        _ => Err("TypeError: indices must be integers".into()),
    }
}

/// `bytes[a:b]` with Python's clamping.
fn slice(d: &[u8], a: i64, b: i64) -> &[u8] {
    let n = d.len() as i64;
    let c = |x: i64| if x < 0 { (x + n).max(0) } else { x.min(n) } as usize;
    let (a, b) = (c(a), c(b));
    if a < b { &d[a..b] } else { &[] }
}

fn view_bytes<'a>(bin: &'a [u8], v: &Value) -> Result<&'a [u8], String> {
    let off = dict_get(v, "byteOffset").map(int).transpose()?.unwrap_or(0);
    let len = int(dict_get(v, "byteLength").ok_or("KeyError: 'byteLength'")?)?;
    Ok(slice(bin, off, off + len))
}

/// Pillow opens palette PNGs as "P" and 1-bit grey as "1"; `resize` forces NEAREST for both.
fn forced_nearest(png: &[u8]) -> bool {
    matches!(
        (png.get(24), png.get(25)),
        (_, Some(3)) | (Some(1), Some(0))
    )
}

/// Port of `downscale_glb_textures` (`generators/glb_tools.py:18`).
pub fn downscale_glb_textures(
    path: std::path::PathBuf,
    max_px: i64,
) -> Result<serde_json::Value, String> {
    let data = std::fs::read(&path).map_err(|e| match e.kind() {
        std::io::ErrorKind::NotFound => format!("FileNotFoundError: {e}"),
        _ => format!("PermissionError: {e}"),
    })?;
    if data.len() < 4 || &data[..4] != b"glTF" {
        return Err("ValueError: not a GLB".into());
    }
    let jlen = u32_at(&data, 12)?;
    let mut gltf = loads_bytes(slice(&data, 20, 20 + jlen as i64))
        .ok()
        .and_then(|v| v.to_json())
        .ok_or("json.JSONDecodeError: Expecting value")?;
    let bin_off = 20 + jlen;
    let n = data.len();
    let same = |images: usize| json!({"images": images, "resized": 0, "bytes_before": n, "bytes_after": n});
    if n < bin_off + 8 {
        return Ok(same(0));
    }
    let blen = u32_at(&data, bin_off)?;
    let bin = slice(&data, (bin_off + 8) as i64, (bin_off + 8 + blen) as i64);
    let images: Vec<Value> = dict_get(&gltf, "images")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let views: Vec<Value> = dict_get(&gltf, "bufferViews")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut img_views: Vec<(usize, Vec<u8>)> = vec![];
    let mut resized = 0;
    for im in &images {
        let Some(vi) = dict_get(im, "bufferView").filter(|v| !v.is_null()) else {
            continue;
        };
        let i = int(vi)?;
        let j = if i < 0 { i + views.len() as i64 } else { i };
        let v = usize::try_from(j)
            .ok()
            .and_then(|j| views.get(j))
            .ok_or("IndexError: list index out of range")?;
        let raw = view_bytes(bin, v)?;
        let Ok(pil) = Img::decode_png(raw) else {
            continue;
        };
        let big = pil.w.max(pil.h) as i64;
        if big > max_px {
            let f = max_px as f64 / big as f64;
            let nw = ((pil.w as f64 * f) as i64).max(1) as usize;
            let nh = ((pil.h as f64 * f) as i64).max(1) as usize;
            let filter = if forced_nearest(raw) {
                Filter::Nearest
            } else {
                Filter::Lanczos
            };
            let mime = dict_get(im, "mimeType")
                .and_then(Value::as_str)
                .unwrap_or("");
            if mime.ends_with("jpeg") {
                return Err("NotImplementedError: JPEG re-encoding is not ported (no generated GLB embeds JPEG)".into());
            }
            let out = pil.resize(nw, nh, filter).encode_png()?;
            img_views.retain(|(k, _)| *k as i64 != j);
            img_views.push((j as usize, out));
            resized += 1;
        }
    }
    if resized == 0 {
        return Ok(same(images.len()));
    }
    let mut new_bin: Vec<u8> = vec![];
    let mut new_views = views.clone();
    for (i, v) in new_views.iter_mut().enumerate() {
        if dict_get(v, "buffer").map(int).transpose()?.unwrap_or(0) != 0 {
            continue;
        }
        let chunk = match img_views.iter().find(|(k, _)| *k == i) {
            Some((_, c)) => c.clone(),
            None => view_bytes(bin, v)?.to_vec(),
        };
        new_bin = pad4(new_bin, 0);
        let o = v.as_object_mut().ok_or("TypeError: view is not a dict")?;
        o.insert("byteOffset".into(), json!(new_bin.len()));
        o.insert("byteLength".into(), json!(chunk.len()));
        new_bin.extend_from_slice(&chunk);
    }
    let new_bin = pad4(new_bin, 0);
    let root = gltf
        .as_object_mut()
        .ok_or("TypeError: gltf is not a dict")?;
    if root.contains_key("bufferViews") {
        root.insert("bufferViews".into(), Value::Array(new_views));
    }
    let b0 = root
        .get_mut("buffers")
        .and_then(|b| b.get_mut(0))
        .and_then(Value::as_object_mut)
        .ok_or("KeyError: 'buffers'")?;
    b0.insert("byteLength".into(), json!(new_bin.len()));
    let js = pad4(dumps_compact_ascii(&gltf).into_bytes(), b' ');
    let total = 12 + 8 + js.len() + 8 + new_bin.len();
    let mut out = Vec::with_capacity(total);
    out.extend_from_slice(b"glTF");
    out.extend_from_slice(&2u32.to_le_bytes());
    out.extend_from_slice(&(total as u32).to_le_bytes());
    out.extend_from_slice(&(js.len() as u32).to_le_bytes());
    out.extend_from_slice(b"JSON");
    out.extend_from_slice(&js);
    out.extend_from_slice(&(new_bin.len() as u32).to_le_bytes());
    out.extend_from_slice(b"BIN\0");
    out.extend_from_slice(&new_bin);
    std::fs::write(&path, &out).map_err(|e| format!("PermissionError: {e}"))?;
    Ok(
        json!({"images": images.len(), "resized": resized, "bytes_before": n, "bytes_after": out.len()}),
    )
}
