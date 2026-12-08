//! The Rust port of `generators/luau_compat.py`.

#![forbid(unsafe_code)]

use serde_json::json;
use std::collections::{HashMap, HashSet};
use std::path::Path;

#[derive(Debug, Clone)]
struct Span {
    start: usize,
    end: usize,
    is_skip: bool,
}

fn is_ident_start(b: u8) -> bool {
    b.is_ascii_alphabetic() || b == b'_'
}

fn is_word_char(ch: char) -> bool {
    ch.is_alphanumeric() || ch == '_'
}

fn match_long_bracket(bytes: &[u8], pos: usize) -> Option<usize> {
    if bytes.get(pos) != Some(&b'[') {
        return None;
    }
    let mut eq = 0usize;
    let mut i = pos + 1;
    while bytes.get(i) == Some(&b'=') {
        eq += 1;
        i += 1;
    }
    if bytes.get(i) != Some(&b'[') {
        return None;
    }
    i += 1;
    while i < bytes.len() {
        if bytes[i] == b']' {
            let mut j = i + 1;
            let mut k = 0;
            while k < eq && bytes.get(j) == Some(&b'=') {
                k += 1;
                j += 1;
            }
            if k == eq && bytes.get(j) == Some(&b']') {
                return Some(j + 1);
            }
        }
        i += 1;
    }
    None
}

fn scan_tokens(code: &str) -> Vec<Span> {
    let bytes = code.as_bytes();
    let n = bytes.len();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < n {
        // Comment: --[=[...]=] or --[^\n]*
        if bytes[i] == b'-' && bytes.get(i + 1) == Some(&b'-') {
            if let Some(end) = match_long_bracket(bytes, i + 2) {
                out.push(Span {
                    start: i,
                    end,
                    is_skip: true,
                });
                i = end;
                continue;
            }
            let mut j = i + 2;
            while j < n && bytes[j] != b'\n' {
                j += 1;
            }
            out.push(Span {
                start: i,
                end: j,
                is_skip: true,
            });
            i = j;
            continue;
        }
        // Long string: [=[...]=]
        if bytes[i] == b'['
            && let Some(end) = match_long_bracket(bytes, i)
        {
            out.push(Span {
                start: i,
                end,
                is_skip: true,
            });
            i = end;
            continue;
        }
        // Quoted string: "..." or '...'
        if bytes[i] == b'"' || bytes[i] == b'\'' {
            let q = bytes[i];
            let mut j = i + 1;
            let mut closed = false;
            while j < n && bytes[j] != b'\n' {
                if bytes[j] == b'\\' && j + 1 < n {
                    j += 2;
                    continue;
                }
                if bytes[j] == q {
                    j += 1;
                    closed = true;
                    break;
                }
                j += 1;
            }
            if closed {
                out.push(Span {
                    start: i,
                    end: j,
                    is_skip: true,
                });
                i = j;
                continue;
            }
        }
        // Label: :: \s* [A-Za-z_]\w* \s* ::
        if bytes[i] == b':' && bytes.get(i + 1) == Some(&b':') {
            let mut j = i + 2;
            while j < n && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if j < n && is_ident_start(bytes[j]) {
                let mut iter = code[j..].char_indices();
                let mut word_end = j;
                for (off, ch) in iter.by_ref() {
                    if is_word_char(ch) {
                        word_end = j + off + ch.len_utf8();
                    } else {
                        break;
                    }
                }
                let mut k = word_end;
                while k < n && bytes[k].is_ascii_whitespace() {
                    k += 1;
                }
                if bytes.get(k) == Some(&b':') && bytes.get(k + 1) == Some(&b':') {
                    out.push(Span {
                        start: i,
                        end: k + 2,
                        is_skip: false,
                    });
                    i = k + 2;
                    continue;
                }
            }
        }
        // Identifier: [A-Za-z_]\w*
        if is_ident_start(bytes[i]) {
            let mut word_end = i;
            for (off, ch) in code[i..].char_indices() {
                if is_word_char(ch) {
                    word_end = i + off + ch.len_utf8();
                } else {
                    break;
                }
            }
            out.push(Span {
                start: i,
                end: word_end,
                is_skip: false,
            });
            i = word_end;
            continue;
        }
        let ch = code[i..].chars().next().unwrap_or('\0');
        i += ch.len_utf8().max(1);
    }
    out
}

fn mask_strings(code: &str) -> String {
    let spans = scan_tokens(code);
    let mut out = String::with_capacity(code.len());
    let mut last = 0usize;
    for sp in spans {
        if sp.is_skip {
            out.push_str(&code[last..sp.start]);
            for ch in code[sp.start..sp.end].chars() {
                if ch == '\n' {
                    out.push('\n');
                } else {
                    out.push(' ');
                }
            }
            last = sp.end;
        }
    }
    out.push_str(&code[last..]);
    out
}

fn line_of(s: &str, byte_idx: usize) -> usize {
    s[..byte_idx].bytes().filter(|&b| b == b'\n').count() + 1
}

fn convert_gotos(code: &str) -> (String, Vec<String>, Vec<String>) {
    let toks: Vec<(usize, usize, &str)> = scan_tokens(code)
        .into_iter()
        .filter(|sp| !sp.is_skip)
        .map(|sp| (sp.start, sp.end, &code[sp.start..sp.end]))
        .collect();
    let mut stack: Vec<(&'static str, i64)> = Vec::new();
    let mut loop_ids = 0i64;
    let mut pending_loop = false;
    let mut gotos: Vec<(usize, usize, String, i64)> = Vec::new();
    let mut labels: HashMap<(String, i64), (usize, usize)> = HashMap::new();

    for (idx, &(a, b, t)) in toks.iter().enumerate() {
        match t {
            "while" | "for" => pending_loop = true,
            "do" => {
                if pending_loop {
                    loop_ids += 1;
                    stack.push(("loop", loop_ids));
                    pending_loop = false;
                } else {
                    stack.push(("block", 0));
                }
            }
            "repeat" => {
                loop_ids += 1;
                stack.push(("loop", loop_ids));
            }
            "function" | "if" => stack.push(("block", 0)),
            "end" | "until" => {
                stack.pop();
            }
            "goto" if idx + 1 < toks.len() => {
                let lp = stack
                    .iter()
                    .rev()
                    .find(|(k, _)| *k == "loop")
                    .map_or(-1, |(_, id)| *id);
                gotos.push((a, toks[idx + 1].1, toks[idx + 1].2.to_string(), lp));
            }
            _ if t.starts_with("::") => {
                let name = t.trim_matches(':').trim().to_string();
                let lp = stack
                    .iter()
                    .rev()
                    .find(|(k, _)| *k == "loop")
                    .map_or(-1, |(_, id)| *id);
                let nxt = toks.get(idx + 1).map_or("", |x| x.2);
                if matches!(nxt, "end" | "until") && stack.last().is_some_and(|(k, _)| *k == "loop")
                {
                    labels.insert((name, lp), (a, b));
                }
            }
            _ => {}
        }
    }

    let mut changes = Vec::new();
    let mut problems = Vec::new();
    let mut edits: Vec<(usize, usize, String)> = Vec::new();
    let mut used_labels: HashSet<(String, i64)> = HashSet::new();
    for (a, b, name, lp) in &gotos {
        let key = (name.clone(), *lp);
        if *lp != -1 && labels.contains_key(&key) {
            edits.push((*a, *b, "continue".into()));
            used_labels.insert(key);
        } else {
            let ln = line_of(code, *a);
            problems.push(format!(
                "line {ln}: goto {name} jumps somewhere other than the end of its own loop: rewrite it with if/else or a flag"
            ));
        }
    }
    for key in &used_labels {
        let (a, b) = labels[key];
        let ls = code[..a].rfind('\n').map_or(0, |p| p + 1);
        let le = code[b..].find('\n').map_or(code.len(), |p| b + p);
        if code[ls..a].trim().is_empty() && code[b..le].trim().is_empty() {
            let end = if le < code.len() { le + 1 } else { le };
            edits.push((ls, end, String::new()));
        } else {
            edits.push((a, b, String::new()));
        }
    }
    if !used_labels.is_empty() {
        let cnt = gotos
            .iter()
            .filter(|g| used_labels.contains(&(g.2.clone(), g.3)))
            .count();
        changes.push(format!("{cnt} goto-continue -> continue"));
    }
    edits.sort_by_key(|x| std::cmp::Reverse(x.0));
    let mut out = code.to_string();
    for (a, b, rep) in edits {
        out.replace_range(a..b, &rep);
    }
    (out, changes, problems)
}

fn is_word_boundary_before(s: &str, idx: usize) -> bool {
    idx == 0 || !s[..idx].chars().next_back().is_some_and(is_word_char)
}

fn is_word_boundary_after(s: &str, idx: usize) -> bool {
    idx >= s.len() || !s[idx..].chars().next().is_some_and(is_word_char)
}

/// Port of `check` (`generators/luau_compat.py:120`).
pub fn check(code: String) -> Result<Vec<String>, String> {
    let masked = mask_strings(&code);
    let bytes = masked.as_bytes();
    let n = bytes.len();
    let mut out = Vec::new();

    const MSG_CLOSE: &str = "`<close>` variables do not exist in Luau: close the resource yourself";
    const MSG_BITWISE: &str = "bitwise operators do not exist in Luau: use bit32.band / bor / bxor / lshift / rshift / bnot";
    const MSG_LOAD: &str =
        "load() does not exist in Luau (compiled chunks only): require a module instead";

    // 1) <close>
    let mut i = 0;
    while let Some(pos) = masked[i..].find("<close>") {
        let abs = i + pos;
        let ln = line_of(&masked, abs);
        out.push(format!("line {ln}: {MSG_CLOSE}"));
        if out.len() > 40 {
            return Ok(out);
        }
        i = abs + 7;
    }

    // 2) bitwise: (&|\|)|<<|>>|~(?!=)
    let mut i = 0;
    while i < n {
        let matched = if bytes[i] == b'&' || bytes[i] == b'|' {
            Some(1)
        } else if (bytes[i] == b'<' && bytes.get(i + 1) == Some(&b'<'))
            || (bytes[i] == b'>' && bytes.get(i + 1) == Some(&b'>'))
        {
            Some(2)
        } else if bytes[i] == b'~' && bytes.get(i + 1) != Some(&b'=') {
            Some(1)
        } else {
            None
        };
        if let Some(step) = matched {
            let ln = line_of(&masked, i);
            out.push(format!("line {ln}: {MSG_BITWISE}"));
            if out.len() > 40 {
                return Ok(out);
            }
            i += step;
        } else {
            i += 1;
        }
    }

    // 3) \bmath\.(tointeger|type|maxinteger|mininteger|ult)\b
    let mut i = 0;
    while let Some(pos) = masked[i..].find("math.") {
        let abs = i + pos;
        let after = abs + 5;
        if is_word_boundary_before(&masked, abs) {
            for kw in ["tointeger", "type", "maxinteger", "mininteger", "ult"] {
                if masked[after..].starts_with(kw)
                    && is_word_boundary_after(&masked, after + kw.len())
                {
                    let ln = line_of(&masked, abs);
                    out.push(format!(
                        "line {ln}: math.{kw} does not exist in Luau (numbers are all doubles): use math.floor / a range check"
                    ));
                    if out.len() > 40 {
                        return Ok(out);
                    }
                    break;
                }
            }
        }
        i = after;
    }

    // 4) (?<![\w.:])load\s*\(
    let mut i = 0;
    while let Some(pos) = masked[i..].find("load") {
        let abs = i + pos;
        let prev_ok = abs == 0
            || !masked[..abs]
                .chars()
                .next_back()
                .is_some_and(|c| is_word_char(c) || c == '.' || c == ':');
        if prev_ok {
            let mut j = abs + 4;
            while j < n && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if bytes.get(j) == Some(&b'(') {
                let ln = line_of(&masked, abs);
                out.push(format!("line {ln}: {MSG_LOAD}"));
                if out.len() > 40 {
                    return Ok(out);
                }
            }
        }
        i = abs + 4;
    }

    // 5) \bgoto\b|::\s*\w+\s*::
    let has_goto_or_label = scan_tokens(&masked).into_iter().any(|sp| {
        !sp.is_skip && {
            let t = &masked[sp.start..sp.end];
            t == "goto" || t.starts_with("::")
        }
    });
    if has_goto_or_label {
        out.push("goto/labels do not exist in Luau: use `continue`, if/else or a flag".into());
    }
    Ok(out)
}

fn two_arg_atan(code: &str) -> (String, usize) {
    let masked = mask_strings(code);
    let bytes = masked.as_bytes();
    let n = bytes.len();
    let mut edits = Vec::new();
    let mut i = 0;
    while let Some(pos) = masked[i..].find("math.atan") {
        let abs = i + pos;
        let after = abs + 9;
        if is_word_boundary_before(&masked, abs) {
            let mut j = after;
            while j < n && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if bytes.get(j) == Some(&b'(') {
                let mut depth = 1usize;
                let mut commas = 0usize;
                let mut k = j + 1;
                while k < n && depth > 0 {
                    match bytes[k] {
                        b'(' | b'[' | b'{' => depth += 1,
                        b')' | b']' | b'}' => depth -= 1,
                        b',' if depth == 1 => commas += 1,
                        _ => {}
                    }
                    k += 1;
                }
                if commas == 1 {
                    edits.push(abs);
                }
            }
        }
        i = after;
    }
    let count = edits.len();
    let mut out = code.to_string();
    for a in edits.into_iter().rev() {
        out.replace_range(a..a + 9, "math.atan2");
    }
    (out, count)
}

fn find_const_attrs(s: &str) -> Vec<(usize, usize)> {
    let bytes = s.as_bytes();
    let n = bytes.len();
    let mut spans = Vec::new();
    let mut i = 0;
    while i < n {
        if bytes[i] == b'<' {
            let mut j = i + 1;
            while j < n && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if s[j..].starts_with("const") {
                let mut k = j + 5;
                while k < n && bytes[k].is_ascii_whitespace() {
                    k += 1;
                }
                if bytes.get(k) == Some(&b'>') {
                    let mut start = i;
                    while start > 0 && bytes[start - 1].is_ascii_whitespace() {
                        start -= 1;
                    }
                    spans.push((start, k + 1));
                    i = k + 1;
                    continue;
                }
            }
        }
        i += 1;
    }
    spans
}

/// Port of `convert` (`generators/luau_compat.py:159`).
pub fn convert(code: String) -> Result<(String, Vec<String>, Vec<String>), String> {
    let (mut code, mut changes, mut problems) = convert_gotos(&code);
    let masked = mask_strings(&code);
    let n_const = find_const_attrs(&masked).len();
    if n_const > 0 {
        let spans = find_const_attrs(&code);
        for (a, b) in spans.into_iter().rev() {
            code.replace_range(a..b, "");
        }
        changes.push(format!("{n_const} <const> attribute(s) removed"));
    }
    let (new_code, n_atan) = two_arg_atan(&code);
    code = new_code;
    if n_atan > 0 {
        changes.push(format!(
            "{n_atan} math.atan(y, x) -> math.atan2(y, x) (Luau's math.atan ignores a second argument)"
        ));
    }
    let leftover: Vec<String> = check(code.clone())?
        .into_iter()
        .filter(|p| !p.starts_with("goto/labels"))
        .collect();
    problems.extend(leftover);
    Ok((code, changes, problems))
}

fn path_str(p: &Path) -> String {
    let s = p.to_string_lossy();
    let s = s.strip_prefix(r"\\?\").unwrap_or(&s);
    if cfg!(windows) {
        s.replace('/', "\\")
    } else {
        s.to_string()
    }
}

/// Port of `convert_file` (`generators/luau_compat.py:176`).
pub fn convert_file(path: std::path::PathBuf, write: bool) -> Result<serde_json::Value, String> {
    let raw = std::fs::read(&path).map_err(|e| format!("FileNotFoundError: {e}"))?;
    let text = String::from_utf8_lossy(&raw).into_owned();
    let crlf = text.contains("\r\n");
    let (mut new_code, changes, problems) = convert(text.replace("\r\n", "\n"))?;
    if crlf {
        new_code = new_code.replace('\n', "\r\n");
    }
    let has_changes = !changes.is_empty();
    if write && has_changes && new_code != text {
        std::fs::write(&path, new_code.as_bytes()).map_err(|e| format!("OSError: {e}"))?;
    }
    Ok(json!({
        "file": path_str(&path),
        "changes": changes,
        "problems": problems,
        "written": write && has_changes,
    }))
}
