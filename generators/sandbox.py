"""AST-validated safe sandbox for executing AI-generated or user-written procedural asset scripts.

Blocks dangerous imports/builtins (os, subprocess, socket, open, eval, exec, etc.)
and executes code with a strict timeout in an isolated worker process when requested.
"""

from __future__ import annotations

import ast
import multiprocessing as mp
import traceback
from typing import Any, Dict, List, Set, Tuple


ALLOWED_IMPORTS: Set[str] = {
    "math", "random", "colorsys", "itertools", "functools",
    "numpy", "np", "PIL", "scipy", "scipy.ndimage", "json", "struct",
}

FORBIDDEN_CALLS: Set[str] = {
    "eval", "exec", "compile", "open", "__import__", "input",
    "breakpoint", "globals", "locals", "vars", "getattr", "setattr", "delattr",
}

FORBIDDEN_ATTRS: Set[str] = {
    "__subclasses__", "__bases__", "__mro__", "__globals__", "__code__",
    "__builtins__", "__import__", "system", "popen", "spawn", "remove", "unlink", "rmdir",
}


class SandboxViolation(ValueError):
    """Raised when generated code violates AST safety rules."""


def validate_python_ast(code: str, allow_bpy: bool = False) -> None:
    """Parse and statically verify Python source code before execution."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        hint = ""
        n_lines = len(code.rstrip().splitlines())
        if "never closed" in str(exc.msg) or "unexpected EOF" in str(exc.msg) or (exc.lineno or 0) >= n_lines - 1:
            hint = (" (the script stops mid-statement: the reply was cut off at the length limit. Write a SHORTER "
                    "script, at most ~35 lines: call one build_ps2_* builder, then add only a few add_part details)")
        raise SandboxViolation(f"Syntax error on line {exc.lineno}: {exc.msg}{hint}") from exc

    allowed = set(ALLOWED_IMPORTS)
    if allow_bpy:
        allowed.update({"bpy", "bmesh", "mathutils"})

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if alias.name not in allowed and root_mod not in allowed:
                    raise SandboxViolation(f"Blocked import: '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".")[0]
            if mod not in allowed and root_mod not in allowed:
                raise SandboxViolation(f"Blocked import from: '{mod}'")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                raise SandboxViolation(f"Blocked builtin call: '{node.func.id}'")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS:
                raise SandboxViolation(f"Blocked attribute access: '{node.attr}'")


WEAPON_CORE_PARTS = ("barrel", "receiver", "slide", "frame", "stock", "grip", "pump", "forend", "trigger",
                     "trigger_guard", "magazine", "mag", "handguard", "upper", "lower", "sight", "sights", "hammer")


def check_builder_misuse(code: str) -> None:
    """Refuse AI code that calls a gun builder and then builds the gun again from raw boxes on top of it.

    The local model did this for "pump shotgun with wooden stock": build_ps2_weapon("shotgun") and then
    add_part("barrel"/"receiver"/"stock"/"grip"/"magazine", ...) with the length on Blender's Z (up) axis, which
    left vertical posts sticking through the gun, and QA still scored it 100."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    # the same part piled up at one spot: an "m4 with red dot sight" got nine identical "rings" cylinders at (0, 0, 0.35)
    stacks: Dict[str, int] = {}
    for c in calls:
        if c.func.id != "add_part":
            continue
        try:
            sig = ast.dump(ast.Tuple(elts=[a for a in c.args[1:4]] + [k.value for k in c.keywords
                                                                          if k.arg in ("kind", "size", "loc")], ctx=ast.Load()))
        except Exception:
            continue
        stacks[sig] = stacks.get(sig, 0) + 1
    if stacks and max(stacks.values()) >= 3:
        raise SandboxViolation(
            f"{max(stacks.values())} add_part calls make the same part at the same spot (same kind, size and loc): "
            "they pile up into one blob. Give each copy its own loc, or use a loop that changes the position.")
    if not any(c.func.id == "build_ps2_weapon" for c in calls):
        return
    # extras on body sockets of a gun with no character: "Desert Eagle" code attached a "grip" and a "magazine" box to
    # hand_r, which stood up through the gun as a post (it dodged the add_part check below)
    if not any(c.func.id in ("build_ps2_humanoid",) for c in calls):
        weapon_sockets = {"top_rail", "muzzle", "under_rail", "grip", "mag_well", "stock", "side_l", "side_r", "rear"}
        bad = sorted({str(c.args[0].value) for c in calls if c.func.id == "attach_to_socket" and c.args
                      and isinstance(c.args[0], ast.Constant)
                      and (str(c.args[0].value) not in weapon_sockets or str(c.args[0].value) == "grip")})
        if bad:
            raise SandboxViolation(
                f"attach_to_socket({bad[0]!r}) on a gun: a gun has only these sockets: {', '.join(sorted(weapon_sockets))}. "
                "The builder already made the grip, magazine and trigger; to colour them describe the colours in the "
                "prompt (materials you make do nothing unless a part uses them).")
    dup = []
    for c in calls:
        if c.func.id != "add_part" or not c.args or not isinstance(c.args[0], ast.Constant):
            continue
        name = str(c.args[0].value).lower()
        if any(name == p or name.startswith(p + "_") or name.endswith("_" + p) for p in WEAPON_CORE_PARTS):
            dup.append(name)
    if dup:
        raise SandboxViolation(
            "build_ps2_weapon already builds the barrel, receiver, stock, grip, pump, trigger and magazine; the code "
            f"adds them again ({', '.join(sorted(set(dup))[:6])}), which stacks raw boxes across the gun. Keep only the "
            "build_ps2_weapon call, put extras on sockets (attach_to_socket('top_rail', ...)) and leave colours to "
            "the prompt.")


def repair_builder_misuse(code: str) -> Tuple[str, List[str]]:
    """Cut the lines that rebuild a gun's core parts out of AI code instead of throwing the whole attempt away.

    The local model asked for a "Desert Eagle" called build_ps2_weapon(kind="heavy_pistol") correctly, then added its
    own grip_wrap and trigger boxes to recolour them, and did the same on every retry even when told not to. The
    builder already made those parts, so the extra statements are dropped and everything else it wrote is kept.
    Returns (code, notes); notes say what was removed so the reply and the lessons can tell the model."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, []
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    if not any(c.func.id == "build_ps2_weapon" for c in calls):
        return code, []
    has_body = any(c.func.id == "build_ps2_humanoid" for c in calls)
    weapon_sockets = {"top_rail", "muzzle", "under_rail", "grip", "mag_well", "stock", "side_l", "side_r", "rear"}

    def offending(call: ast.Call) -> str:
        if not isinstance(call.func, ast.Name) or not call.args or not isinstance(call.args[0], ast.Constant):
            return ""
        name = str(call.args[0].value).lower()
        if call.func.id == "add_part" and any(name == p or name.startswith(p + "_") or name.endswith("_" + p)
                                              for p in WEAPON_CORE_PARTS):
            return f"add_part({name!r})"
        if call.func.id == "attach_to_socket" and not has_body and (name not in weapon_sockets or name == "grip"):
            return f"attach_to_socket({name!r})"
        return ""

    simple = (ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign)
    cut: List[Tuple[int, int, int]] = []
    notes: List[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, simple):
            continue
        bad = [b for b in (offending(c) for c in ast.walk(node) if isinstance(c, ast.Call)) if b]
        if bad and getattr(node, "end_lineno", None):
            cut.append((node.lineno, node.end_lineno, node.col_offset))
            notes.extend(bad)
    if not cut:
        return code, []
    # names bound by removed statements may be used later (parts.append(grip)): drop those uses too
    removed_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(a <= node.lineno <= b for a, b, _ in cut):
            for t in node.targets:
                removed_names.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
    if removed_names:
        for node in ast.walk(tree):
            if isinstance(node, simple) and getattr(node, "end_lineno", None) \
                    and not any(a <= node.lineno <= b for a, b, _ in cut) \
                    and any(isinstance(n, ast.Name) and n.id in removed_names and isinstance(n.ctx, ast.Load)
                            for n in ast.walk(node)):
                cut.append((node.lineno, node.end_lineno, node.col_offset))
    lines = code.splitlines(keepends=True)
    for a, b, col in sorted(set(cut), reverse=True):
        eol = "\r\n" if lines[a - 1].endswith("\r\n") else "\n"
        # a 'pass' keeps a loop or if whose whole body was cut valid
        lines[a - 1:b] = [" " * col + "pass  # removed: the builder already makes this part" + eol]
    out = "".join(lines)
    try:
        ast.parse(out)
    except SyntaxError:
        return code, []
    return out, sorted(set(notes))


def safe_builtins() -> Dict[str, Any]:
    """Restricted __builtins__ dictionary for safe procedural code execution."""
    import builtins

    safe_names = [
        "abs", "all", "any", "bool", "bytes", "bytearray", "callable", "chr",
        "dict", "divmod", "enumerate", "filter", "float", "format", "frozenset",
        "hex", "int", "isinstance", "issubclass", "iter", "len", "list", "map",
        "max", "min", "next", "object", "oct", "ord", "pow", "print", "range",
        "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum",
        "tuple", "type", "zip", "Exception", "ValueError", "TypeError", "KeyError", "IndexError",
    ]
    out = {k: getattr(builtins, k) for k in safe_names if hasattr(builtins, k)}

    def _restricted_import(name, glb=None, loc=None, fromlist=(), level=0):
        root_mod = name.split(".")[0]
        if name not in ALLOWED_IMPORTS and root_mod not in ALLOWED_IMPORTS:
            raise SandboxViolation(f"Blocked runtime import: '{name}'")
        return builtins.__import__(name, glb, loc, fromlist, level)

    out["__import__"] = _restricted_import
    return out


def execute_sandboxed(code: str, env: Dict[str, Any], timeout_sec: float = 20.0) -> Dict[str, Any]:
    """Validate AST and execute procedural code with restricted builtins (in-process guardrail)."""
    validate_python_ast(code, allow_bpy=False)
    exec_env = dict(env)
    exec_env["__builtins__"] = safe_builtins()
    compiled = compile(code, "<codeforge_sandbox>", "exec")
    exec(compiled, exec_env)
    return exec_env


def run_code_in_subprocess(code: str, timeout_sec: float = 15.0) -> Dict[str, Any]:
    """Run AST-validated untrusted Python snippet in an isolated subprocess with a hard timeout."""
    import json
    import subprocess
    import sys

    validate_python_ast(code, allow_bpy=False)
    runner = (
        "import json, sys\n"
        "from generators.sandbox import execute_sandboxed\n"
        "payload = json.loads(sys.stdin.read())\n"
        "res = execute_sandboxed(payload['code'], payload.get('env', {}))\n"
        "safe_out = {k: v for k, v in res.items() if isinstance(v, (int, float, str, bool, list, dict)) and not k.startswith('_')}\n"
        "print(json.dumps({'ok': True, 'out': safe_out}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", runner],
        input=json.dumps({"code": code, "env": {}}),
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Subprocess sandbox failed: {(proc.stderr or proc.stdout)[-400:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])
