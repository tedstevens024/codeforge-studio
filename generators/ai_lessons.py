"""Turn the local model's logged failures into short lessons it sees on the next request.

skills/ai_failures.jsonl (written by the pipeline and the animation generator) is grouped into
recurring error patterns. Known patterns become concrete instructions; unknown ones become an
"avoid" line. The result is skills/auto_lessons.md, and load_skill() places the lessons for a task
inside the first 1800 characters the local model receives.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from .ai_memory import STATE_DIR, list_ai_failures
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
LESSONS_FILE = STATE_DIR / "auto_lessons.md"
MAX_CHARS_PER_TASK = 520

# task name used by load_skill() -> failure categories that feed it
TASK_CATEGORIES = {
    "model_3d": ("model_3d",),
    "sprite_2d": ("sprite_2d", "layered_2d"),
    "texture_2d": ("texture_2d",),
    "audio_sfx": ("audio_sfx",),
    "animation": ("animation_3d", "animation_2d"),
    "copilot": ("copilot_action",),
    "map": ("map_copilot",),
}

# (regex on the error line, lesson template). Groups from the regex fill {1}, {2}.
RULES: List[Tuple[str, str]] = [
    (r"build_ps2_weapon already builds the barrel",
     "After build_ps2_weapon(...) never add_part a barrel, receiver, stock, grip, pump, trigger or magazine: the gun already has them. Only attach_to_socket extras (optics, lights, suppressors)."),
    # Map Copilot: validator errors its own actions created (map_copilot.py records them)
    (r"No zombie window is in a zone that is open at the start",
     "Every start zone needs a zombie window in a ground-floor outside wall: add_window on a start room's outside wall (or a zombie_spawner in the middle of an empty window there)."),
    (r"is in a wall between two rooms",
     "Zombie windows only go in OUTSIDE walls and must face into the room; give x, z on the wall line and let the tool turn it."),
    (r"already a window or door opening in that wall",
     "A window already stands there: put a zombie_spawner in its middle instead of cutting another window, or pick an offset 1.5 m away."),
    (r"No texture matches",
     "Use only texture words from the library list in the prompt; if none fits, leave texture empty and give a colour."),
    (r"has no window in the wall",
     "A zombie window must stand in the middle of a real window (add_window makes the sill, lintel and spawner together). When you delete or move a window, delete its zombie_spawner too."),
    (r"arrive in mid-air",
     "Zombie windows go on the ground floor. An upper-floor window drops zombies into thin air unless a roof or balcony is right outside it."),
    (r"hangs in the air: there is no solid wall behind",
     "Wall weapons and power switches go on a full wall piece, never in a window or door opening: check the wall at that spot first."),
    (r"Slit in the wall",
     "Leave no thin slits between wall pieces. To close a removed window, delete the zombie_spawner (the tool fills the whole hole) instead of adding pillars."),
    (r"Opening in an upper-floor wall",
     "Upper-floor rooms keep their outer walls closed: no door or gap in an upper room's outside wall, it drops the player out of the map."),
    (r"Two walls overlap",
     "Never build a wall on top of another wall: one wall per line, cut openings into it instead."),
    (r"Gap in the (outer )?walls",
     "Every room must be closed: read the Gap in the walls message, then close that spot with a wall or put a door in it."),
    (r"inside a wall|overlaps|is blocked",
     "Keep machines, crates and props 0.8 m from walls and 1.5 m from each other; never inside a wall or another object."),
    # Studio Copilot: actions the Studio could not run
    (r"missing required field\(s\): (\w+)",
     "Put every field INSIDE \"args\": {\"action\": ..., \"args\": {\"{1}\": ...}}. The `{1}` field was missing."),
    (r"Rejected unknown action: '([^']*)'",
     "`{1}` is not a Studio action. Use only: generate_asset, refine_asset, auto_rig_asset, animate_asset, animate_pack, generate_lods, generate_physics, render_8dir, vision_critique, export_asset, switch_tab, select_asset."),
    (r"claimed work but sent no <studio_action>",
     "Saying you made or fixed something changes nothing: send the <studio_action> block in the same reply, or say you have not done it."),
    (r"No asset is currently selected",
     "Use \"$LAST\" right after generate_asset, \"$CURRENT\" only when the user has an asset selected."),
    (r"NameError: name '([^']+)' is not defined",
     "`{1}` does not exist. Only use the documented builders/helpers (build_ps2_*, add_part, attach_to_socket, make_handcrafted_material) and define every variable before use."),
    (r"unexpected keyword argument '([^']+)'",
     "A call used a keyword `{1}` that the function does not take: copy parameter names exactly from the skill docs."),
    (r"missing \d+ required positional argument[s]?: '?([^'\n]+)'?",
     "A call left out the required argument {1}: pass every required argument."),
    (r"cannot unpack non-iterable|too many values to unpack|not enough values to unpack",
     "Builders return a pair: `obj, vspec = build_ps2_weapon(...)`. Unpack exactly two values."),
    (r"'NoneType' object has no attribute '([^']+)'",
     "Something returned None before `.{1}` was used: check builder return values and look objects up safely."),
    (r"has no attribute '([^']+)'",
     "`.{1}` is not a real attribute here: use only bpy/helper attributes shown in the skill docs."),
    (r"key \"([^\"]+)\" not found|KeyError: '([^']+)'",
     "Lookup by name `{1}{2}` failed: find shader nodes by type (n.type == 'BSDF_PRINCIPLED') and check keys exist."),
    (r"SyntaxError|was never closed|unterminated string|invalid syntax|unexpected indent|IndentationError",
     "Return plain valid Python only: close every ( [ { and quote, consistent 4-space indents, no markdown fences or prose inside the code."),
    (r"QA:.*scale",
     "Build at real-world scale in metres: pistol ~0.2, rifle ~1.0, human 1.8, car 4.4 long, house 6-8 wide."),
    (r"QA:.*empty mesh",
     "The code built no geometry: make sure parts are created and joined into the returned object."),
    (r"[Cc]olou?r (check|match)",
     "Use the colours named in the prompt for the main material, not a default grey."),
    (r"Expecting|JSONDecodeError|no usable tracks|Extra data",
     "Answer with ONE compact JSON object {\"tracks\": {bone: [{\"t\": s, \"rot\": [x,y,z]}]}} using only the listed bone names, nothing before or after it."),
    (r"Unknown socket '([^']+)'|attach_to_socket\('([^']+)'\) failed",
     "Socket `{1}{2}` does not exist on this asset: props, vehicles and buildings have only top, base, front, back, left, right, center; characters/weapons use the socket names listed in the docs."),
    (r"Cut off|cut off at the length limit",
     "Keep the script short (about 35 lines): one build_ps2_* builder plus a few add_part details."),
    (r"timed out|Cannot reach AI",
     "Keep answers short (under ~120 lines) so they finish before the time limit."),
]


def _lesson_for(err: str) -> str:
    for pat, tpl in RULES:
        m = re.search(pat, err)
        if m:
            g = [x or "" for x in m.groups()] if m.groups() else []
            out = tpl
            for i in range(1, 3):
                out = out.replace("{%d}" % i, g[i - 1] if len(g) >= i else "")
            return out
    first = re.sub(r"\s+", " ", err).strip()[:110]
    # A bare "pipeline failed" line names no cause, so as a lesson it is only noise
    if not first or re.fullmatch(r"(PS2 )?Blender (pipeline|build) failed[.:]?( no Python error printed)?", first, re.I):
        return ""
    return f"Avoid this recurring error: {first}"


def distill_lessons(min_count: int = 2, window: int = 400) -> Dict[str, List[str]]:
    """Group recent failures per task and return {task: [lesson, ...]} (most frequent first)."""
    fails = list_ai_failures(limit=window)
    per_task: Dict[str, Counter] = defaultdict(Counter)
    for f in fails:
        cat = f.get("category", "")
        task = next((t for t, cats in TASK_CATEGORIES.items() if cat in cats), None)
        if not task:
            continue
        per_task[task][_lesson_for(f.get("error") or "")] += 1
    return {t: [l for l, n in c.most_common() if n >= min_count and l] for t, c in per_task.items()}


def write_lessons(min_count: int = 2) -> Dict[str, List[str]]:
    lessons = distill_lessons(min_count=min_count)
    lines = ["# Auto lessons (generated from the local model's recent failures; rewritten by distill)",
             f"_updated {time.strftime('%Y-%m-%d %H:%M')}_", ""]
    for task, ls in lessons.items():
        if not ls:
            continue
        lines.append(f"## {task}")
        used = 0
        for l in ls:
            if used + len(l) > MAX_CHARS_PER_TASK:
                break
            lines.append(f"- {l}")
            used += len(l) + 3
        lines.append("")
    LESSONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LESSONS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lessons


def lessons_for_task(task: str) -> str:
    """The auto-lesson bullet block for one load_skill() task ('' if none)."""
    if not LESSONS_FILE.exists():
        return ""
    txt = LESSONS_FILE.read_text(encoding="utf-8", errors="ignore")
    m = re.search(rf"^## {re.escape(task)}\n(.*?)(?=^## |\Z)", txt, re.S | re.M)
    if not m or not m.group(1).strip():
        return ""
    return "### Recent mistakes to avoid (auto lessons)\n" + m.group(1).strip()[:MAX_CHARS_PER_TASK] + "\n"
