//! Python semantics for values that crossed the rust-anything bridge (`serde_json::Value` with
//! `$tuple`/`$set`/`$dict`/`$num`/`$int`/... markers): `float(x)`, truthiness, what `for v in x`
//! iterates, hashability, `str.strip()`, `max(a, b)`, `round(n, d)` keeping ints as ints.

use crate::nd::{bridge_float, py_round_nd};
use serde_json::{Value, json};

/// A Python number: `round(12, 3)` stays the int 12, `round(1.5, 3)` the float 1.5.
#[derive(Clone, Copy, Debug)]
pub enum N {
    I(i64),
    F(f64),
}
impl From<i32> for N {
    fn from(v: i32) -> Self {
        N::I(v as i64)
    }
}
impl From<f64> for N {
    fn from(v: f64) -> Self {
        N::F(v)
    }
}
impl N {
    pub fn f(self) -> f64 {
        match self {
            N::I(i) => i as f64,
            N::F(f) => f,
        }
    }
}

macro_rules! n_op {
    ($tr:ident, $m:ident, $op:tt) => {
        impl<T: Into<N>> std::ops::$tr<T> for N {
            type Output = N;
            fn $m(self, o: T) -> N {
                match (self, o.into()) {
                    (N::I(a), N::I(b)) => N::I(a $op b),
                    (a, b) => N::F(a.f() $op b.f()),
                }
            }
        }
    };
}
n_op!(Add, add, +);
n_op!(Sub, sub, -);
n_op!(Mul, mul, *);
impl std::ops::Neg for N {
    type Output = N;
    fn neg(self) -> N {
        match self {
            N::I(i) => N::I(-i),
            N::F(f) => N::F(-f),
        }
    }
}
impl N {
    /// A number that crossed the bridge (`bool` is an int, `$num`/`$int` markers included).
    pub fn from_value(v: &Value) -> Option<N> {
        match v {
            Value::Bool(b) => Some(N::I(*b as i64)),
            Value::Number(n) => Some(
                n.as_i64()
                    .map(N::I)
                    .unwrap_or_else(|| N::F(n.as_f64().unwrap_or(0.0))),
            ),
            Value::Object(o) if o.contains_key("$num") => py_float(v).ok().map(N::F),
            Value::Object(o) => o.get("$int")?.as_str()?.parse().ok().map(N::I),
            _ => None,
        }
    }
    /// The bridge value (ints stay ints).
    pub fn value(self) -> Value {
        match self {
            N::I(i) => json!(i),
            N::F(f) => bridge_float(f),
        }
    }
}

/// Python `round(n, d)`.
pub fn rnd(n: N, d: i32) -> Value {
    match n {
        N::I(i) => json!(i),
        N::F(f) => bridge_float(py_round_nd(f, d)),
    }
}

/// Python's whitespace (`str.isspace`).
pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\x1c'..='\x1f').contains(&c)
}

/// Python `str.strip()`.
pub fn py_strip(s: &str) -> &str {
    s.trim_matches(py_isspace)
}

/// Python `max(a, b)` for floats (keeps `a` unless `b > a`).
pub fn py_max(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// Python `min(a, b)` for floats (keeps `a` unless `b < a`).
pub fn py_min(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

const NOT_DICT: [&str; 8] = [
    "$tuple",
    "$object",
    "$set",
    "$num",
    "$int",
    "$bytes",
    "$path",
    "$undefined",
];

/// Is this a plain Python dict (not a marker for another type)?
pub fn is_dict(v: &Value) -> bool {
    matches!(v, Value::Object(o) if !NOT_DICT.iter().any(|k| o.contains_key(*k)))
}

/// `d.get(key)` on a dict (also one with non-string keys, carried as `$dict`).
pub fn dict_get<'a>(d: &'a Value, key: &str) -> Option<&'a Value> {
    let o = d.as_object()?;
    if let Some(Value::Array(pairs)) = o.get("$dict") {
        return pairs.iter().find_map(|p| {
            let kv = p.as_array()?;
            (kv.first()?.as_str() == Some(key))
                .then(|| kv.get(1))
                .flatten()
        });
    }
    o.get(key)
}

/// `isinstance(p, (list, tuple))`: the items.
pub fn seq(p: &Value) -> Option<&Vec<Value>> {
    match p {
        Value::Array(xs) => Some(xs),
        Value::Object(o) => o.get("$tuple").and_then(Value::as_array),
        _ => None,
    }
}

/// Could this value be a set member / dict key?
pub fn hashable(v: &Value) -> bool {
    match v {
        Value::Array(_) => false,
        Value::Object(o) => ["$tuple", "$num", "$int", "$bytes", "$path", "$object"]
            .iter()
            .any(|k| o.contains_key(*k)),
        _ => true,
    }
}

/// The items `for v in x` / `set(x)` would see.
pub fn py_iter(v: &Value) -> Result<Vec<Value>, String> {
    match v {
        Value::Array(xs) => Ok(xs.clone()),
        Value::String(s) => Ok(s.chars().map(|c| Value::String(c.to_string())).collect()),
        Value::Object(o) => {
            for key in ["$tuple", "$set"] {
                if let Some(Value::Array(xs)) = o.get(key) {
                    return Ok(xs.clone());
                }
            }
            if let Some(Value::Array(pairs)) = o.get("$dict") {
                return Ok(pairs
                    .iter()
                    .filter_map(|p| p.as_array().and_then(|kv| kv.first().cloned()))
                    .collect());
            }
            if let Some(Value::Array(b)) = o.get("$bytes") {
                return Ok(b.clone());
            }
            if ["$num", "$int", "$object", "$path", "$undefined"]
                .iter()
                .any(|k| o.contains_key(*k))
            {
                return Err("TypeError: object is not iterable".into());
            }
            Ok(o.keys().map(|k| Value::String(k.clone())).collect())
        }
        _ => Err("TypeError: object is not iterable".into()),
    }
}

/// Python truthiness.
pub fn py_truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => {
            if let Some(n) = o.get("$num").and_then(Value::as_str) {
                return n != "-0";
            }
            for k in ["$tuple", "$set", "$dict", "$bytes"] {
                if let Some(Value::Array(a)) = o.get(k) {
                    return !a.is_empty();
                }
            }
            !(o.contains_key("$undefined") || o.is_empty())
        }
    }
}

/// Python `float(str)`.
pub fn py_float_str(s: &str) -> Result<f64, String> {
    let bad = || format!("ValueError: could not convert string to float: '{s}'");
    let t = py_strip(s);
    let cs: Vec<char> = t.chars().collect();
    for (i, c) in cs.iter().enumerate() {
        if *c == '_' {
            let ok = i > 0
                && i + 1 < cs.len()
                && cs[i - 1].is_ascii_digit()
                && cs[i + 1].is_ascii_digit();
            if !ok {
                return Err(bad());
            }
        }
    }
    let cleaned = t.replace('_', "");
    let lower = cleaned.to_ascii_lowercase();
    let body = lower.trim_start_matches(['+', '-']);
    if lower.len() - body.len() > 1 || body.is_empty() {
        return Err(bad());
    }
    let special = matches!(body, "inf" | "infinity" | "nan");
    if !special
        && !body
            .chars()
            .all(|c| c.is_ascii_digit() || matches!(c, '.' | 'e' | '+' | '-'))
    {
        return Err(bad());
    }
    cleaned.parse::<f64>().map_err(|_| bad())
}

/// Python `float(x)`.
pub fn py_float(v: &Value) -> Result<f64, String> {
    let type_err = || "TypeError: float() argument must be a string or a real number".to_string();
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(0.0)),
        Value::Bool(b) => Ok(if *b { 1.0 } else { 0.0 }),
        Value::String(s) => py_float_str(s),
        Value::Object(o) => match (
            o.get("$num").and_then(Value::as_str),
            o.get("$int").and_then(Value::as_str),
        ) {
            (Some("NaN"), _) => Ok(f64::NAN),
            (Some("Infinity"), _) => Ok(f64::INFINITY),
            (Some("-Infinity"), _) => Ok(f64::NEG_INFINITY),
            (Some(_), _) => Ok(-0.0),
            (None, Some(i)) => match i.parse::<f64>() {
                Ok(f) if f.is_finite() => Ok(f),
                _ => Err("OverflowError: int too large to convert to float".into()),
            },
            _ => Err(type_err()),
        },
        _ => Err(type_err()),
    }
}

/// Python `repr()` of a str.
pub fn py_repr_str(s: &str) -> String {
    let q = if s.contains('\'') && !s.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut o = String::from(q);
    for c in s.chars() {
        match c {
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            '\r' => o.push_str("\\r"),
            '\t' => o.push_str("\\t"),
            c if c == q => {
                o.push('\\');
                o.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => {
                o.push_str(&format!("\\x{:02x}", c as u32))
            }
            c => o.push(c),
        }
    }
    o.push(q);
    o
}

/// Python `str(v)` when `top`, else `repr(v)` as used for container items.
pub fn py_str(v: &Value, top: bool) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => (if *b { "True" } else { "False" }).into(),
        Value::String(s) if top => s.clone(),
        Value::String(s) => py_repr_str(s),
        Value::Number(n) => match n.as_i64() {
            Some(i) => i.to_string(),
            None if n.is_u64() => n.to_string(),
            None => crate::pyjson::float_repr(n.as_f64().unwrap_or(0.0)),
        },
        Value::Array(a) => format!(
            "[{}]",
            a.iter()
                .map(|x| py_str(x, false))
                .collect::<Vec<_>>()
                .join(", ")
        ),
        Value::Object(o) => {
            if let Some(n) = o.get("$num").and_then(Value::as_str) {
                return match n {
                    "NaN" => "nan".into(),
                    "Infinity" => "inf".into(),
                    "-Infinity" => "-inf".into(),
                    _ => "-0.0".into(),
                };
            }
            if let Some(i) = o.get("$int").and_then(Value::as_str) {
                return i.to_string();
            }
            if let Some(Value::Array(t)) = o.get("$tuple") {
                let items: Vec<String> = t.iter().map(|x| py_str(x, false)).collect();
                return if items.len() == 1 {
                    format!("({},)", items[0])
                } else {
                    format!("({})", items.join(", "))
                };
            }
            if is_dict(v) {
                let items: Vec<String> = o
                    .iter()
                    .map(|(k, x)| format!("{}: {}", py_repr_str(k), py_str(x, false)))
                    .collect();
                return format!("{{{}}}", items.join(", "));
            }
            "<object>".into()
        }
    }
}
