//! Python's `json.loads` (CPython 3.12, C scanner) and `json.dumps`, including its error messages
//! and positions, which FastAPI echoes back in `json_invalid` validation errors.
//!
//! Text is handled as a sequence of code points that may include lone surrogates, as a Python
//! `str` may (`bytes.decode(..., "surrogatepass")`, `"\ud800"` escapes).

use serde_json::{Map, Value};

/// A Python string: code points, lone surrogates allowed.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct PyStr(pub Vec<u32>);

impl PyStr {
    pub fn new(s: &str) -> Self {
        PyStr(s.chars().map(|c| c as u32).collect())
    }
    /// The string as Rust text, or `None` when it holds a lone surrogate.
    pub fn to_string_opt(&self) -> Option<String> {
        self.0.iter().map(|&c| char::from_u32(c)).collect()
    }
    pub fn len(&self) -> usize {
        self.0.len()
    }
    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

/// A value `json.loads` returns.
#[derive(Clone, Debug, PartialEq)]
pub enum PyVal {
    None,
    Bool(bool),
    /// Python int, exact: the decimal digits with an optional leading `-`.
    Int(String),
    Float(f64),
    Str(PyStr),
    List(Vec<PyVal>),
    /// Insertion order of first appearance; a repeated key keeps its place and takes the last value.
    Dict(Vec<(PyStr, PyVal)>),
}

impl PyVal {
    /// As JSON, when every string is valid text and every float finite.
    pub fn to_json(&self) -> Option<Value> {
        Some(match self {
            PyVal::None => Value::Null,
            PyVal::Bool(b) => Value::Bool(*b),
            PyVal::Int(d) => serde_json::from_str::<Value>(d)
                .ok()
                .filter(Value::is_number)
                .unwrap_or_else(|| Value::String(d.clone())),
            PyVal::Float(f) => serde_json::Number::from_f64(*f).map(Value::Number)?,
            PyVal::Str(s) => Value::String(s.to_string_opt()?),
            PyVal::List(items) => {
                Value::Array(items.iter().map(PyVal::to_json).collect::<Option<_>>()?)
            }
            PyVal::Dict(pairs) => {
                let mut m = Map::new();
                for (k, v) in pairs {
                    m.insert(k.to_string_opt()?, v.to_json()?);
                }
                Value::Object(m)
            }
        })
    }

    pub fn get(&self, key: &str) -> Option<&PyVal> {
        match self {
            PyVal::Dict(pairs) => {
                let k = PyStr::new(key);
                pairs.iter().find(|(pk, _)| *pk == k).map(|(_, v)| v)
            }
            _ => None,
        }
    }
}

/// `json.JSONDecodeError`: the message and the code-point position FastAPI reports.
#[derive(Clone, Debug, PartialEq)]
pub struct DecodeError {
    pub msg: &'static str,
    pub pos: usize,
}

/// What `json.loads(bytes)` can do besides returning a value.
#[derive(Clone, Debug, PartialEq)]
pub enum LoadError {
    /// `json.JSONDecodeError`.
    Json(DecodeError),
    /// Any other exception (bytes that do not decode): FastAPI answers 400.
    Other,
}

fn decode_utf8_surrogatepass(b: &[u8]) -> Option<Vec<u32>> {
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        let c = b[i];
        let (len, min, init) = match c {
            0x00..=0x7f => {
                out.push(c as u32);
                i += 1;
                continue;
            }
            0xc2..=0xdf => (2, 0x80, (c & 0x1f) as u32),
            0xe0..=0xef => (3, 0x800, (c & 0x0f) as u32),
            0xf0..=0xf4 => (4, 0x10000, (c & 0x07) as u32),
            _ => return None,
        };
        if i + len > b.len() {
            return None;
        }
        let mut cp = init;
        for k in 1..len {
            let cc = b[i + k];
            if cc & 0xc0 != 0x80 {
                return None;
            }
            cp = (cp << 6) | (cc & 0x3f) as u32;
        }
        if cp < min || cp > 0x10ffff {
            return None;
        }
        out.push(cp);
        i += len;
    }
    Some(out)
}

fn decode_utf16(b: &[u8], big: bool) -> Option<Vec<u32>> {
    if !b.len().is_multiple_of(2) {
        return None;
    }
    let units: Vec<u16> = b
        .chunks(2)
        .map(|p| {
            if big {
                u16::from_be_bytes([p[0], p[1]])
            } else {
                u16::from_le_bytes([p[0], p[1]])
            }
        })
        .collect();
    let mut out = Vec::with_capacity(units.len());
    let mut i = 0;
    while i < units.len() {
        let u = units[i] as u32;
        if (0xd800..0xdc00).contains(&u)
            && i + 1 < units.len()
            && (0xdc00..0xe000).contains(&(units[i + 1] as u32))
        {
            out.push(0x10000 + ((u - 0xd800) << 10) + (units[i + 1] as u32 - 0xdc00));
            i += 2;
        } else {
            out.push(u);
            i += 1;
        }
    }
    Some(out)
}

fn decode_utf32(b: &[u8], big: bool) -> Option<Vec<u32>> {
    if !b.len().is_multiple_of(4) {
        return None;
    }
    b.chunks(4)
        .map(|p| {
            let v = if big {
                u32::from_be_bytes([p[0], p[1], p[2], p[3]])
            } else {
                u32::from_le_bytes([p[0], p[1], p[2], p[3]])
            };
            (v <= 0x10ffff).then_some(v)
        })
        .collect()
}

/// `json.detect_encoding` then `bytes.decode(encoding, "surrogatepass")`.
pub fn decode_bytes(b: &[u8]) -> Option<Vec<u32>> {
    let starts = |p: &[u8]| b.starts_with(p);
    if starts(&[0x00, 0x00, 0xfe, 0xff]) {
        return decode_utf32(&b[4..], true);
    }
    if starts(&[0xff, 0xfe, 0x00, 0x00]) {
        return decode_utf32(&b[4..], false);
    }
    if starts(&[0xfe, 0xff]) {
        return decode_utf16(&b[2..], true);
    }
    if starts(&[0xff, 0xfe]) {
        return decode_utf16(&b[2..], false);
    }
    if starts(&[0xef, 0xbb, 0xbf]) {
        return decode_utf8_surrogatepass(&b[3..]);
    }
    if b.len() >= 4 {
        if b[0] == 0 {
            return if b[1] != 0 {
                decode_utf16(b, true)
            } else {
                decode_utf32(b, true)
            };
        }
        if b[1] == 0 {
            return if b[2] != 0 || b[3] != 0 {
                decode_utf16(b, false)
            } else {
                decode_utf32(b, false)
            };
        }
    } else if b.len() == 2 {
        if b[0] == 0 {
            return decode_utf16(b, true);
        }
        if b[1] == 0 {
            return decode_utf16(b, false);
        }
    }
    decode_utf8_surrogatepass(b)
}

/// `json.loads(body_bytes)`.
pub fn loads_bytes(b: &[u8]) -> Result<PyVal, LoadError> {
    let s = decode_bytes(b).ok_or(LoadError::Other)?;
    loads(&s).map_err(LoadError::Json)
}

/// `json.loads(text)` on a Python str.
pub fn loads(s: &[u32]) -> Result<PyVal, DecodeError> {
    if s.first() == Some(&0xfeff) {
        return Err(DecodeError {
            msg: "Unexpected UTF-8 BOM (decode using utf-8-sig)",
            pos: 0,
        });
    }
    let p = Parser { s };
    let start = p.ws(0);
    let (v, end) = match p.scan_once(start) {
        Ok(r) => r,
        Err(Fail::Stop(i)) => {
            return Err(DecodeError {
                msg: "Expecting value",
                pos: i,
            });
        }
        Err(Fail::Err(e)) => return Err(e),
    };
    let end = p.ws(end);
    if end != s.len() {
        return Err(DecodeError {
            msg: "Extra data",
            pos: end,
        });
    }
    Ok(v)
}

enum Fail {
    /// `StopIteration(idx)`: "Expecting value" at idx, raised by the top level.
    Stop(usize),
    Err(DecodeError),
}

fn err(msg: &'static str, pos: usize) -> Fail {
    Fail::Err(DecodeError { msg, pos })
}

struct Parser<'a> {
    s: &'a [u32],
}

fn is_ws(c: u32) -> bool {
    matches!(c, 0x20 | 0x09 | 0x0a | 0x0d)
}

fn is_digit(c: u32) -> bool {
    (b'0' as u32..=b'9' as u32).contains(&c)
}

fn hex(c: u32) -> Option<u32> {
    char::from_u32(c).and_then(|ch| ch.to_digit(16))
}

impl Parser<'_> {
    fn at(&self, i: usize) -> u32 {
        self.s[i]
    }

    fn ws(&self, mut i: usize) -> usize {
        while i < self.s.len() && is_ws(self.s[i]) {
            i += 1;
        }
        i
    }

    fn matches(&self, i: usize, word: &str) -> bool {
        let w: Vec<u32> = word.chars().map(|c| c as u32).collect();
        i + w.len() <= self.s.len() && self.s[i..i + w.len()] == w[..]
    }

    fn scan_once(&self, idx: usize) -> Result<(PyVal, usize), Fail> {
        let len = self.s.len();
        if idx >= len {
            return Err(Fail::Stop(idx));
        }
        match char::from_u32(self.at(idx)).unwrap_or('\0') {
            '"' => {
                let (st, end) = self.scanstring(idx + 1)?;
                return Ok((PyVal::Str(st), end));
            }
            '{' => return self.parse_object(idx + 1),
            '[' => return self.parse_array(idx + 1),
            'n' if idx + 3 < len && self.matches(idx, "null") => return Ok((PyVal::None, idx + 4)),
            't' if idx + 3 < len && self.matches(idx, "true") => {
                return Ok((PyVal::Bool(true), idx + 4));
            }
            'f' if idx + 4 < len && self.matches(idx, "false") => {
                return Ok((PyVal::Bool(false), idx + 5));
            }
            'N' if idx + 2 < len && self.matches(idx, "NaN") => {
                return Ok((PyVal::Float(f64::NAN), idx + 3));
            }
            'I' if idx + 7 < len && self.matches(idx, "Infinity") => {
                return Ok((PyVal::Float(f64::INFINITY), idx + 8));
            }
            '-' if idx + 8 < len && self.matches(idx, "-Infinity") => {
                return Ok((PyVal::Float(f64::NEG_INFINITY), idx + 9));
            }
            _ => {}
        }
        self.match_number(idx)
    }

    fn match_number(&self, start: usize) -> Result<(PyVal, usize), Fail> {
        let end_idx = self.s.len() as isize - 1;
        let mut idx = start as isize;
        let ch = |i: isize| self.s[i as usize];
        if ch(idx) == '-' as u32 {
            idx += 1;
            if idx > end_idx {
                return Err(Fail::Stop(start));
            }
        }
        let c = ch(idx);
        if ('1' as u32..='9' as u32).contains(&c) {
            idx += 1;
            while idx <= end_idx && is_digit(ch(idx)) {
                idx += 1;
            }
        } else if c == '0' as u32 {
            idx += 1;
        } else {
            return Err(Fail::Stop(start));
        }
        let mut is_float = false;
        if idx < end_idx && ch(idx) == '.' as u32 && is_digit(ch(idx + 1)) {
            is_float = true;
            idx += 2;
            while idx <= end_idx && is_digit(ch(idx)) {
                idx += 1;
            }
        }
        if idx < end_idx && (ch(idx) == 'e' as u32 || ch(idx) == 'E' as u32) {
            let e_start = idx;
            idx += 1;
            if idx < end_idx && (ch(idx) == '-' as u32 || ch(idx) == '+' as u32) {
                idx += 1;
            }
            while idx <= end_idx && is_digit(ch(idx)) {
                idx += 1;
            }
            if is_digit(ch(idx - 1)) {
                is_float = true;
            } else {
                idx = e_start;
            }
        }
        let text: String = self.s[start..idx as usize]
            .iter()
            .filter_map(|&c| char::from_u32(c))
            .collect();
        let v = if is_float {
            PyVal::Float(text.parse::<f64>().unwrap_or(f64::NAN))
        } else {
            let (neg, digits) = match text.strip_prefix('-') {
                Some(d) => (true, d),
                None => (false, text.as_str()),
            };
            let digits = digits.trim_start_matches('0');
            let digits = if digits.is_empty() { "0" } else { digits };
            PyVal::Int(if neg && digits != "0" {
                format!("-{digits}")
            } else {
                digits.to_string()
            })
        };
        Ok((v, idx as usize))
    }

    /// `scanstring_unicode`: `end` is the index after the opening quote.
    fn scanstring(&self, end: usize) -> Result<(PyStr, usize), Fail> {
        let len = self.s.len();
        let begin = end - 1;
        let mut out = Vec::new();
        let mut end = end;
        loop {
            let mut next = end;
            let mut c = 0;
            while next < len {
                c = self.at(next);
                if c == '"' as u32 || c == '\\' as u32 {
                    break;
                } else if c <= 0x1f {
                    return Err(err("Invalid control character at", next));
                }
                next += 1;
            }
            if !(c == '"' as u32 || c == '\\' as u32) || next >= len {
                return Err(err("Unterminated string starting at", begin));
            }
            out.extend_from_slice(&self.s[end..next]);
            next += 1;
            if c == '"' as u32 {
                end = next;
                break;
            }
            if next == len {
                return Err(err("Unterminated string starting at", begin));
            }
            let c = self.at(next);
            if c != 'u' as u32 {
                end = next + 1;
                let v = match char::from_u32(c).unwrap_or('\0') {
                    '"' => '"' as u32,
                    '\\' => '\\' as u32,
                    '/' => '/' as u32,
                    'b' => 0x08,
                    'f' => 0x0c,
                    'n' => 0x0a,
                    'r' => 0x0d,
                    't' => 0x09,
                    _ => return Err(err("Invalid \\escape", end - 2)),
                };
                out.push(v);
            } else {
                next += 1;
                end = next + 4;
                if end >= len {
                    return Err(err("Invalid \\uXXXX escape", next - 1));
                }
                let mut cp = 0u32;
                while next < end {
                    let Some(d) = hex(self.at(next)) else {
                        return Err(err("Invalid \\uXXXX escape", end - 5));
                    };
                    cp = (cp << 4) | d;
                    next += 1;
                }
                if (0xd800..0xdc00).contains(&cp)
                    && end + 6 < len
                    && self.at(next) == '\\' as u32
                    && self.at(next + 1) == 'u' as u32
                {
                    next += 2;
                    end += 6;
                    let mut c2 = 0u32;
                    while next < end {
                        let Some(d) = hex(self.at(next)) else {
                            return Err(err("Invalid \\uXXXX escape", end - 5));
                        };
                        c2 = (c2 << 4) | d;
                        next += 1;
                    }
                    if (0xdc00..0xe000).contains(&c2) {
                        cp = 0x10000 + ((cp - 0xd800) << 10) + (c2 - 0xdc00);
                    } else {
                        end -= 6;
                    }
                }
                out.push(cp);
            }
        }
        Ok((PyStr(out), end))
    }

    fn parse_object(&self, start: usize) -> Result<(PyVal, usize), Fail> {
        let end_idx = self.s.len() as isize - 1;
        let mut idx = start as isize;
        let skip = |mut i: isize| {
            while i <= end_idx && is_ws(self.s[i as usize]) {
                i += 1;
            }
            i
        };
        let ch = |i: isize| self.s[i as usize];
        let mut pairs: Vec<(PyStr, PyVal)> = Vec::new();
        idx = skip(idx);
        if idx > end_idx || ch(idx) != '}' as u32 {
            loop {
                if idx > end_idx || ch(idx) != '"' as u32 {
                    return Err(err(
                        "Expecting property name enclosed in double quotes",
                        idx as usize,
                    ));
                }
                let (key, next) = self.scanstring(idx as usize + 1)?;
                idx = skip(next as isize);
                if idx > end_idx || ch(idx) != ':' as u32 {
                    return Err(err("Expecting ':' delimiter", idx as usize));
                }
                idx = skip(idx + 1);
                let (val, next) = self.scan_once(idx as usize)?;
                match pairs.iter_mut().find(|(k, _)| *k == key) {
                    Some(slot) => slot.1 = val,
                    None => pairs.push((key, val)),
                }
                idx = skip(next as isize);
                if idx <= end_idx && ch(idx) == '}' as u32 {
                    break;
                }
                if idx > end_idx || ch(idx) != ',' as u32 {
                    return Err(err("Expecting ',' delimiter", idx as usize));
                }
                idx = skip(idx + 1);
            }
        }
        Ok((PyVal::Dict(pairs), idx as usize + 1))
    }

    fn parse_array(&self, start: usize) -> Result<(PyVal, usize), Fail> {
        let end_idx = self.s.len() as isize - 1;
        let mut idx = start as isize;
        let skip = |mut i: isize| {
            while i <= end_idx && is_ws(self.s[i as usize]) {
                i += 1;
            }
            i
        };
        let ch = |i: isize| self.s[i as usize];
        let mut items = Vec::new();
        idx = skip(idx);
        if idx > end_idx || ch(idx) != ']' as u32 {
            while idx <= end_idx {
                let (val, next) = self.scan_once(idx as usize)?;
                items.push(val);
                idx = skip(next as isize);
                if idx <= end_idx && ch(idx) == ']' as u32 {
                    break;
                }
                if idx > end_idx || ch(idx) != ',' as u32 {
                    return Err(err("Expecting ',' delimiter", idx as usize));
                }
                idx = skip(idx + 1);
            }
        }
        if idx > end_idx || ch(idx) != ']' as u32 {
            return Err(Fail::Stop(idx as usize));
        }
        Ok((PyVal::List(items), idx as usize + 1))
    }
}

// ---------------------------------------------------------------------------------------------
// json.dumps
// ---------------------------------------------------------------------------------------------

/// Why `json.dumps(..., allow_nan=False)` and the UTF-8 encode after it would raise: the
/// response then is Starlette's 500.
#[derive(Debug, PartialEq, Eq)]
pub struct Unencodable;

/// Python `float.__repr__`.
pub fn float_repr(f: f64) -> String {
    if f.is_nan() {
        return "NaN".into();
    }
    if f.is_infinite() {
        return if f > 0.0 {
            "Infinity".into()
        } else {
            "-Infinity".into()
        };
    }
    if f == 0.0 {
        return if f.is_sign_negative() {
            "-0.0".into()
        } else {
            "0.0".into()
        };
    }
    // Python switches to exponent form below 1e-4 and from 1e16.
    let abs = f.abs();
    if (1e-4..1e16).contains(&abs) {
        let s = format!("{f}");
        if s.contains('.') { s } else { format!("{s}.0") }
    } else {
        let s = format!("{f:e}");
        let (m, e) = s.split_once('e').unwrap_or((&s, "0"));
        let (sign, digits) = match e.strip_prefix('-') {
            Some(d) => ("-", d),
            None => ("+", e),
        };
        format!("{m}e{sign}{digits:0>2}")
    }
}

fn dump_str_units(units: &[u32], ensure_ascii: bool, out: &mut String) -> Result<(), Unencodable> {
    out.push('"');
    for &c in units {
        match c {
            0x22 => out.push_str("\\\""),
            0x5c => out.push_str("\\\\"),
            0x0a => out.push_str("\\n"),
            0x0d => out.push_str("\\r"),
            0x09 => out.push_str("\\t"),
            0x08 => out.push_str("\\b"),
            0x0c => out.push_str("\\f"),
            c if c < 0x20 => out.push_str(&format!("\\u{c:04x}")),
            c if ensure_ascii && c > 0x7e => {
                if c > 0xffff {
                    let v = c - 0x10000;
                    out.push_str(&format!(
                        "\\u{:04x}\\u{:04x}",
                        0xd800 + (v >> 10),
                        0xdc00 + (v & 0x3ff)
                    ));
                } else {
                    out.push_str(&format!("\\u{c:04x}"));
                }
            }
            c => match char::from_u32(c) {
                Some(ch) => out.push(ch),
                // A lone surrogate written raw cannot be encoded as UTF-8.
                None => return Err(Unencodable),
            },
        }
    }
    out.push('"');
    Ok(())
}

/// Starlette `JSONResponse.render`: `json.dumps(v, ensure_ascii=False, allow_nan=False,
/// separators=(",", ":"))`, encoded as UTF-8.
pub fn dumps_py(v: &PyVal) -> Result<String, Unencodable> {
    let mut out = String::new();
    write_py(v, &mut out)?;
    Ok(out)
}

fn write_py(v: &PyVal, out: &mut String) -> Result<(), Unencodable> {
    match v {
        PyVal::None => out.push_str("null"),
        PyVal::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        PyVal::Int(d) => out.push_str(d),
        PyVal::Float(f) => {
            if !f.is_finite() {
                return Err(Unencodable);
            }
            out.push_str(&float_repr(*f));
        }
        PyVal::Str(s) => dump_str_units(&s.0, false, out)?,
        PyVal::List(items) => {
            out.push('[');
            for (i, x) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_py(x, out)?;
            }
            out.push(']');
        }
        PyVal::Dict(pairs) => {
            out.push('{');
            for (i, (k, x)) in pairs.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                dump_str_units(&k.0, false, out)?;
                out.push(':');
                write_py(x, out)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

/// `dumps_py` for a serde_json value (floats printed as Python prints them).
pub fn dumps_compact(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, &mut out, false, None, 0, false);
    out
}

/// `json.dumps(v, separators=(",", ":"))` (ASCII escapes, the default `ensure_ascii`).
pub fn dumps_compact_ascii(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, &mut out, true, None, 0, false);
    out
}

/// `json.dumps(v, indent=2)` (ASCII escapes, `", "`/`": "`), as files are written.
pub fn dumps_indent2(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, &mut out, true, Some(2), 0, false);
    out
}

/// `json.dumps(v, indent=2)` for a value that crossed the rust-anything bridge: a
/// `{"$num": "NaN" | "Infinity" | "-Infinity" | "-0"}` marker is the float Python holds.
pub fn dumps_indent2_bridge(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, &mut out, true, Some(2), 0, true);
    out
}

fn bridge_num(o: &serde_json::Map<String, Value>) -> Option<&'static str> {
    if o.len() != 1 {
        return None;
    }
    match o.get("$num")?.as_str()? {
        "NaN" => Some("NaN"),
        "Infinity" => Some("Infinity"),
        "-Infinity" => Some("-Infinity"),
        "-0" => Some("-0.0"),
        _ => None,
    }
}

fn write_json(
    v: &Value,
    out: &mut String,
    ensure_ascii: bool,
    indent: Option<usize>,
    depth: usize,
    bridge: bool,
) {
    let nl = |out: &mut String, d: usize| {
        if let Some(n) = indent {
            out.push('\n');
            out.push_str(&" ".repeat(n * d));
        }
    };
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => {
            if n.is_f64() {
                out.push_str(&float_repr(n.as_f64().unwrap_or(0.0)));
            } else {
                out.push_str(&n.to_string());
            }
        }
        Value::String(s) => {
            let units: Vec<u32> = s.chars().map(|c| c as u32).collect();
            let _ = dump_str_units(&units, ensure_ascii, out);
        }
        Value::Array(a) => {
            if a.is_empty() {
                out.push_str("[]");
                return;
            }
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                nl(out, depth + 1);
                write_json(x, out, ensure_ascii, indent, depth + 1, bridge);
            }
            nl(out, depth);
            out.push(']');
        }
        Value::Object(o) => {
            if o.is_empty() {
                out.push_str("{}");
                return;
            }
            if let Some(num) = bridge.then(|| bridge_num(o)).flatten() {
                out.push_str(num);
                return;
            }
            out.push('{');
            for (i, (k, x)) in o.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                nl(out, depth + 1);
                let units: Vec<u32> = k.chars().map(|c| c as u32).collect();
                let _ = dump_str_units(&units, ensure_ascii, out);
                out.push_str(if indent.is_some() { ": " } else { ":" });
                write_json(x, out, ensure_ascii, indent, depth + 1, bridge);
            }
            nl(out, depth);
            out.push('}');
        }
    }
}
