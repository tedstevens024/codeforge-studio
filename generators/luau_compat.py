"""Lua 5.4/5.5 -> Luau: converts what can be converted safely and reports the rest.

CodeForge's engine runs Luau since 2026-12-07 (mlua `luau`; luau-web in the browser build). Luau is based on Lua 5.1
plus its own additions, so a few Lua 5.4 features are missing:

  converted:  `goto continue` + `::continue::` at the end of the loop  ->  `continue`
              `local x <const> = v`                                    ->  `local x = v`
              `math.atan(y, x)` (silently wrong in Luau)                 ->  `math.atan2(y, x)`
  reported:   other goto/labels, `<close>`, bitwise operators (& | ~ << >> and unary ~: use bit32.*),
              math.tointeger / math.type / math.maxinteger / math.mininteger, integer-only assumptions,
              `load(` (no load in Luau), string.pack formats with 'j'/'J'/'T'.

Usage: python -m generators.luau_compat [--write] <file or folder> ...
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Tokens: long strings/comments, strings and words are skipped so their contents never match.
_TOKEN = re.compile(r"""--\[(=*)\[.*?\]\1\]|--[^\n]*|\[(=*)\[.*?\]\2\]|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|::\s*[A-Za-z_]\w*\s*::|[A-Za-z_]\w*""", re.DOTALL)

_BLOCK_OPEN = {"function", "if", "do", "repeat"}  # 'while'/'for' open through their 'do'


def _code_spans(code: str) -> List[Tuple[int, int, str]]:
    """(start, end, text) of every token that is code (words and labels), comments and strings removed."""
    out = []
    for m in _TOKEN.finditer(code):
        t = m.group(0)
        if t.startswith("--") or t[0] in "\"'" or t.startswith("["):
            continue
        out.append((m.start(), m.end(), t))
    return out


def _convert_gotos(code: str) -> Tuple[str, List[str], List[str]]:
    """`goto L` -> `continue` when `::L::` is the last statement of the same loop body."""
    toks = _code_spans(code)
    stack: List[Tuple[str, int]] = []  # (kind, id) kind: loop | block
    loop_ids = 0
    pending_loop = False
    gotos: List[Tuple[int, int, str, int]] = []  # start, end, label, loop id
    labels: Dict[Tuple[str, int], Tuple[int, int, int]] = {}  # (label, loop id) -> (start, end, token index)
    for idx, (a, b, t) in enumerate(toks):
        if t in ("while", "for"):
            pending_loop = True
        elif t == "do":
            if pending_loop:
                loop_ids += 1
                stack.append(("loop", loop_ids))
                pending_loop = False
            else:
                stack.append(("block", 0))
        elif t == "repeat":
            loop_ids += 1
            stack.append(("loop", loop_ids))
        elif t in ("function", "if"):
            stack.append(("block", 0))
        elif t in ("end", "until"):
            if stack:
                stack.pop()
        elif t == "goto" and idx + 1 < len(toks):
            loop = next((i for k, i in reversed(stack) if k == "loop"), -1)
            gotos.append((a, toks[idx + 1][1], toks[idx + 1][2], loop))
        elif t.startswith("::"):
            name = t.strip(":").strip()
            loop = next((i for k, i in reversed(stack) if k == "loop"), -1)
            nxt = toks[idx + 1][2] if idx + 1 < len(toks) else ""
            if nxt in ("end", "until") and stack and stack[-1][0] == "loop":
                labels[(name, loop)] = (a, b, idx)
    changes, problems = [], []
    edits: List[Tuple[int, int, str]] = []
    used_labels = set()
    for a, b, name, loop in gotos:
        if (name, loop) in labels and loop != -1:
            edits.append((a, b, "continue"))
            used_labels.add((name, loop))
        else:
            line = code.count("\n", 0, a) + 1
            problems.append(f"line {line}: goto {name} jumps somewhere other than the end of its own loop: rewrite it with if/else or a flag")
    for key in used_labels:
        a, b, _ = labels[key]
        # remove the label and the rest of its line when the line holds nothing else
        ls = code.rfind("\n", 0, a) + 1
        le = code.find("\n", b)
        le = len(code) if le == -1 else le
        if code[ls:a].strip() == "" and code[b:le].strip() == "":
            edits.append((ls, le + 1 if le < len(code) else le, ""))
        else:
            edits.append((a, b, ""))
    if used_labels:
        changes.append(f"{len([g for g in gotos if (g[2], g[3]) in used_labels])} goto-continue -> continue")
    for a, b, rep in sorted(edits, key=lambda e: -e[0]):
        code = code[:a] + rep + code[b:]
    return code, changes, problems


def _mask_strings(code: str) -> str:
    """The code with comments and strings blanked (same length), for pattern checks."""
    def blank(m):
        t = m.group(0)
        if t.startswith("--") or t[0] in "\"'" or t.startswith("["):
            return re.sub(r"[^\n]", " ", t)
        return t
    return _TOKEN.sub(blank, code)


_REPORT = [
    (r"<close>", "`<close>` variables do not exist in Luau: close the resource yourself"),
    (r"(&|\|)|<<|>>|~(?!=)", "bitwise operators do not exist in Luau: use bit32.band / bor / bxor / lshift / rshift / bnot"),
    (r"\bmath\.(tointeger|type|maxinteger|mininteger|ult)\b", "math.{0} does not exist in Luau (numbers are all doubles): use math.floor / a range check"),
    (r"(?<![\w.:])load\s*\(", "load() does not exist in Luau (compiled chunks only): require a module instead"),
    (r"\bstring\.pack\s*\([^)]*['\"][^'\"]*[jJT]", "string.pack formats j/J/T (Lua integers) are not in Luau"),
]


def check(code: str) -> List[str]:
    """Problems that stop or change a Lua 5.4 script under Luau (after convert())."""
    masked = _mask_strings(code)
    out = []
    for pat, msg in _REPORT:
        for m in re.finditer(pat, masked):
            line = masked.count("\n", 0, m.start()) + 1
            word = m.group(1) if m.groups() and m.group(1) and "{0}" in msg else ""
            out.append(f"line {line}: " + msg.format(word))
            if len(out) > 40:
                return out
    if re.search(r"\bgoto\b|::\s*\w+\s*::", masked):
        out.append("goto/labels do not exist in Luau: use `continue`, if/else or a flag")
    return out


def _two_arg_atan(code: str) -> Tuple[str, int]:
    """math.atan(y, x) -> math.atan2(y, x). Lua 5.4's math.atan takes (y, x); Luau's takes one argument and silently
    ignores the second, so the angle comes out wrong without any error."""
    masked = _mask_strings(code)
    edits = []
    for m in re.finditer(r"\bmath\.atan\s*\(", masked):
        depth, commas, i = 1, 0, m.end()
        while i < len(masked) and depth:
            ch = masked[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == "," and depth == 1:
                commas += 1
            i += 1
        if commas == 1:
            edits.append(m.start())
    for a in reversed(edits):
        code = code[:a] + "math.atan2" + code[a + len("math.atan"):]
    return code, len(edits)


def convert(code: str) -> Tuple[str, List[str], List[str]]:
    """Returns (new code, changes made, problems left to fix by hand)."""
    changes: List[str] = []
    code, ch, problems = _convert_gotos(code)
    changes += ch
    masked = _mask_strings(code)
    n_const = len(re.findall(r"<\s*const\s*>", masked))
    if n_const:
        code = re.sub(r"\s*<\s*const\s*>", "", code)
        changes.append(f"{n_const} <const> attribute(s) removed")
    code, n_atan = _two_arg_atan(code)
    if n_atan:
        changes.append(f"{n_atan} math.atan(y, x) -> math.atan2(y, x) (Luau's math.atan ignores a second argument)")
    leftover = [p for p in check(code) if not p.startswith("goto/labels")]
    return code, changes, problems + leftover


def convert_file(path: Path, write: bool = False) -> Dict[str, object]:
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    crlf = "\r\n" in text
    new, changes, problems = convert(text.replace("\r\n", "\n"))
    if crlf:
        new = new.replace("\n", "\r\n")
    if write and changes and new != text:
        path.write_bytes(new.encode("utf-8"))
    return {"file": str(path), "changes": changes, "problems": problems, "written": bool(write and changes)}


def main(argv: List[str]) -> int:
    write = "--write" in argv
    targets = [Path(a) for a in argv if a != "--write"]
    bad = 0
    for t in targets:
        files = sorted([*t.rglob("*.lua"), *t.rglob("*.luau")]) if t.is_dir() else [t]
        for f in files:
            r = convert_file(f, write)
            if r["changes"] or r["problems"]:
                print(f"{f}: {'; '.join(r['changes']) or 'no changes'}" + ("" if not write or not r["changes"] else " (written)"))
                for p in r["problems"]:
                    print(f"    {p}")
                bad += bool(r["problems"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
