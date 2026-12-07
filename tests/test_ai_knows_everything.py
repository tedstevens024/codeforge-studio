"""Every tool the local AI can use must be written down where the AI actually reads it.

Small local models only see: the action guide (always), the engine manual skills/unified_engine.md (on engine work),
the topic skills routed by ENGINE_TOPIC_SKILLS, and the first part of "how to for ai.md". This test fails when a new
engine Lua function or Copilot action is added without documentation, or when a manual grows past what fits.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generators import ai_copilot  # noqa: E402

fails = 0


def ok(cond, name, extra=""):
    global fails
    print(("ok - " if cond else "FAIL - ") + name + (f": {extra}" if extra and not cond else ""))
    fails += 0 if cond else 1


skills = ROOT / "skills"
manual = (skills / "unified_engine.md").read_text(encoding="utf-8")
topics = {f: (skills / f).read_text(encoding="utf-8") for f, _ in ai_copilot.ENGINE_TOPIC_SKILLS}
src = (ROOT / "engine" / "src" / "lua_runtime.rs").read_text(encoding="utf-8")

# 1. Every cf.* function is in the engine manual (the always-loaded part, so the AI knows it exists).
fns = set(re.findall(r'(?:push_cmd!|getter!)\("([a-z_0-9]+)"', src)) | set(re.findall(r'cf\.set\("([a-z_0-9]+)"', src))
missing = sorted(f for f in fns if f"cf.{f}" not in manual)
ok(len(fns) > 60, f"found the engine's Lua functions ({len(fns)})")
ok(not missing, "every cf.* function is in skills/unified_engine.md", ", ".join(missing))

# 2. Every Copilot action is named in the always-sent action guide.
guide = ai_copilot.COPILOT_ACTION_GUIDE
missing = sorted(a for a in ai_copilot.VALID_COPILOT_ACTIONS if a not in guide)
ok(not missing, "every Copilot action is in the action guide", ", ".join(missing))

# 3. Everything still fits a 16K-20K context.
ok(len(guide) < 3600, f"action guide under 3600 chars ({len(guide)})")
ok(len(manual) < 16000, f"engine manual under 16000 chars ({len(manual)})")
for f, t in topics.items():
    ok(len(t) < 6000, f"{f} under 6000 chars ({len(t)})")

# 4. Topic manuals reach the prompt when the conversation needs them, and only then.
blk = ai_copilot.engine_skill_block
ok("gameplay building blocks" in blk([{"content": "add a third person character controller to the engine scene"}], ""),
   "controller talk loads engine_gameplay.md")
ok("Porting a game 1:1" in blk([{"content": "port the three.js game into the engine 1:1"}], ""),
   "port talk loads engine_porting.md")
plain = blk([{"content": "write a lua script for the engine that spawns a crate"}], "")
ok("gameplay building blocks" not in plain and "## Porting a game 1:1" not in plain, "plain engine talk loads only the manual")

# 5. New gameplay APIs have a worked example in their topic manual.
gp = topics["engine_gameplay.md"]
for f in ("spawn_controller", "controller_input", "controller_state", "blend_anim", "set_volume", "save_data"):
    ok(f"cf.{f}" in gp, f"engine_gameplay.md shows cf.{f}")

# 6. Lessons are read in full (copilot_lessons cuts at 3600 chars: newest lessons sit at the end).
lessons = (skills / "copilot_lessons.md").read_text(encoding="utf-8")
ok(len(lessons) < 3400, f"copilot_lessons.md under 3400 chars so none are cut ({len(lessons)})")
ok(lessons.strip().splitlines()[-1][:40] in ai_copilot.copilot_lessons(), "the last lesson reaches the prompt")

# 7. "How do I..." questions get the map of tabs and buttons.
ok("Rig (Bones)" in ai_copilot.studio_gui_block([{"content": "how do I rig my zombie?"}]), "how-do-I questions load studio_gui.md")
ok(ai_copilot.studio_gui_block([{"content": "make a wooden crate"}]) == "", "plain requests do not load studio_gui.md")

print(f"\ntest_ai_knows_everything: {'all passed' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
