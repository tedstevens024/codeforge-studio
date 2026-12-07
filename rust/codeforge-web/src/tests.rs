use super::pyjson::{self, LoadError, PyVal};

/// Python `json.dumps(v, ensure_ascii=True, allow_nan=True)`, to compare parsed values.
fn ascii_dump(v: &PyVal, out: &mut String) {
    match v {
        PyVal::None => out.push_str("null"),
        PyVal::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        PyVal::Int(d) => out.push_str(d),
        PyVal::Float(f) => out.push_str(&pyjson::float_repr(*f)),
        PyVal::Str(s) => str_dump(&s.0, out),
        PyVal::List(items) => {
            out.push('[');
            for (i, x) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                ascii_dump(x, out);
            }
            out.push(']');
        }
        PyVal::Dict(pairs) => {
            out.push('{');
            for (i, (k, x)) in pairs.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                str_dump(&k.0, out);
                out.push_str(": ");
                ascii_dump(x, out);
            }
            out.push('}');
        }
    }
}

fn str_dump(units: &[u32], out: &mut String) {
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
            c if !(0x20..=0x7e).contains(&c) => {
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
            c => out.push(char::from_u32(c).unwrap_or('?')),
        }
    }
    out.push('"');
}

fn b64(s: &str) -> Vec<u8> {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = Vec::new();
    let mut buf = 0u32;
    let mut bits = 0;
    for &c in s.as_bytes() {
        if c == b'=' {
            break;
        }
        let v = T.iter().position(|&t| t == c).expect("base64") as u32;
        buf = (buf << 6) | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
            buf &= (1 << bits) - 1;
        }
    }
    out
}

#[test]
fn loads_matches_cpython() {
    let text = include_str!("../tests/json_cases.json");
    let data: serde_json::Value = serde_json::from_str(text).expect("fixture");
    let mut failures = Vec::new();
    for case in data["loads"].as_array().expect("cases") {
        let input = b64(case["in"].as_str().expect("in"));
        let got = pyjson::loads_bytes(&input);
        let ok = match (&got, case.get("ok"), case.get("err"), case.get("other")) {
            (Ok(v), Some(exp), _, _) => {
                let mut s = String::new();
                ascii_dump(v, &mut s);
                s == exp.as_str().unwrap_or_default()
            }
            (Err(LoadError::Json(e)), _, Some(msg), _) => {
                e.msg == msg.as_str().unwrap_or_default()
                    && e.pos as u64 == case["pos"].as_u64().unwrap_or(u64::MAX)
            }
            (Err(LoadError::Other), _, _, Some(_)) => true,
            _ => false,
        };
        if !ok {
            failures.push(format!(
                "{:?} -> {:?}, expected {}",
                String::from_utf8_lossy(&input),
                got,
                case
            ));
        }
    }
    assert!(
        failures.is_empty(),
        "{} mismatches:\n{}",
        failures.len(),
        failures.join("\n")
    );
}

#[test]
fn float_repr_matches_cpython() {
    let text = include_str!("../tests/json_cases.json");
    let data: serde_json::Value = serde_json::from_str(text).expect("fixture");
    for pair in data["floats"].as_array().expect("floats") {
        let f = pair[0].as_f64().expect("float");
        assert_eq!(
            pyjson::float_repr(f),
            pair[1].as_str().expect("repr"),
            "{f}"
        );
    }
}
