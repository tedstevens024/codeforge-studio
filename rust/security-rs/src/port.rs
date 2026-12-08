//! The Rust port of `generators/security.py`.

#![forbid(unsafe_code)]

fn py_repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for ch in s.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || (c as u32) == 0x7f || (0x80..=0x9f).contains(&(c as u32)) => {
                out.push_str(&format!("\\x{:02x}", c as u32));
            }
            c if matches!(
                c,
                '\u{ad}'
                    | '\u{200b}'..='\u{200f}'
                    | '\u{2028}'..='\u{202f}'
                    | '\u{2060}'..='\u{206f}'
                    | '\u{feff}'
            ) =>
            {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// Port of `safe_slug` (`generators/security.py:49`).
///
/// `default` defaults to `"asset"` in the source.
///
/// `max_len` defaults to `48` in the source.
pub fn safe_slug(
    text: String,
    default: Option<String>,
    max_len: i64,
) -> Result<Option<String>, String> {
    let lowered = text.trim().to_lowercase();
    let mut sub = String::with_capacity(lowered.len());
    let mut in_bad = false;
    for ch in lowered.chars() {
        if ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' {
            sub.push(ch);
            in_bad = false;
        } else if !in_bad {
            sub.push('_');
            in_bad = true;
        }
    }
    let trimmed = sub.trim_matches(['_', '-']);
    if trimmed.is_empty() {
        return Ok(default);
    }
    let cleaned = if matches!(
        trimmed,
        "con" | "prn" | "aux" | "nul" | "com1" | "com2" | "lpt1" | "lpt2"
    ) {
        format!("asset_{trimmed}")
    } else {
        trimmed.to_string()
    };
    let len = cleaned.len() as i64;
    let end = if max_len < 0 {
        (len + max_len).max(0) as usize
    } else {
        max_len.min(len) as usize
    };
    Ok(Some(cleaned[..end].to_string()))
}

/// Port of `safe_asset_id` (`generators/security.py:59`).
pub fn safe_asset_id(asset_id: String) -> Result<String, String> {
    let aid = asset_id.trim();
    if aid.is_empty()
        || aid.contains('/')
        || aid.contains('\\')
        || aid.contains("..")
        || aid.contains('\0')
        || aid.contains(':')
    {
        return Err(format!(
            "ValueError: Invalid asset_id: {}",
            py_repr(&asset_id)
        ));
    }
    Ok(aid.to_string())
}
