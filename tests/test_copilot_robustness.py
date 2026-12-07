"""Copilot robustness for small local models (20K context, bonsai-27b class).
Run: python tests/test_copilot_robustness.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators import ai_copilot as ac  # noqa: E402
from generators import engine_bridge as eb  # noqa: E402

n = 0


def check(cond, msg):
    global n
    assert cond, msg
    n += 1
    print("ok -", msg)


# 1. Wrong closing brackets at the end of an action (bonsai-27b sent "}]}]}" for "}]}}" six times in a row).
bad = '{"action": "engine_edit_lua", "args": {"name": "main.lua", "edits": [{"find": "a ] b", "replace": "x } y"}]}]}'
_, acts = ac.parse_studio_actions("<studio_action>" + bad + "</studio_action>")
check(acts and not acts[0].get("_parse_error") and acts[0]["args"]["edits"][0]["replace"] == "x } y",
      "wrong closer at the end is repaired; brackets inside strings untouched")
check(json.loads(ac._repair_json('{"a": [1, 2,], "b": {"c": 3')) == {"a": [1, 2], "b": {"c": 3}},
      "trailing comma + missing closers repaired")

# 2. The user's task survives trimming (a 20K model that read two files used to lose its task).
orig_ctx, orig_settings = ac._server_ctx, ac.load_ai_settings
ac._server_ctx = lambda: 6000
ac.load_ai_settings = lambda: {}
try:
    task = "TASK: fix the boss spawn in enemies.lua " + "x" * 300
    convo = "USER: " + task + "\nASSISTANT: reading\nUSER: STUDIO RESULTS " + ("file text " * 3000)
    out, _ = ac._fit_prompt("system " * 200, convo, 2000, pinned=task)
    check(out.startswith("USER TASK (still in force") and "fix the boss spawn" in out, "pinned task kept at the top after trimming")
    check(len(out) < len(convo), "middle of the conversation trimmed")
finally:
    ac._server_ctx, ac.load_ai_settings = orig_ctx, orig_settings

# 3. Script names the AI copies from the scene file.
check(eb._lua_rel_name("scripts/enemies.lua") == "enemies.lua", "scripts/ prefix accepted")
check(eb._lua_rel_name("./scripts/game/weapons.lua") == "game/weapons.lua", "./scripts/ sub-folder accepted")
check(eb._lua_rel_name("enemies") == "enemies.lua", "bare module name accepted")

# 4. The engine manual fits in the prompt cap (the performance section is at the end).
skill = (Path(__file__).resolve().parent.parent / "skills" / "unified_engine.md").read_text(encoding="utf-8")
check(len(skill) <= 16000 and "## 8. Performance" in skill, "engine manual fits the 16K cap, performance rules included")

# 5. Prompts bigger than a small model's context are shortened and sent again (prime_ai_model sent 22795 tokens to 20480).
from generators import local_ai as la  # noqa: E402
pl = {"messages": [{"role": "system", "content": "RULES " * 4000}, {"role": "user", "content": "TASK " * 2000}], "max_tokens": 6000}
err = json.dumps({"error": {"message": "request exceeds the available context size", "n_prompt_tokens": 22795, "n_ctx": 20480}})
before = sum(len(m["content"]) for m in pl["messages"])
check(la._shrink_to_context(pl, err) and sum(len(m["content"]) for m in pl["messages"]) < before * 0.7 and pl["max_tokens"] <= 5120,
      "llama.cpp context overflow: prompt and max_tokens shrunk")
pl2 = {"messages": [{"role": "system", "content": "R " * 9000}, {"role": "user", "content": "T " * 3000}], "max_tokens": 1000}
check(la._shrink_to_context(pl2, '{"error":{"message":"maximum context length is 8192 tokens. However, you requested 12000 tokens"}}'),
      "OpenAI-style context overflow understood")
check(not la._shrink_to_context(pl2, '{"error":"unknown field foo"}'), "other 400 errors are not treated as overflow")

# 6. Pillow slips small models repeat on every retry are repaired before running.
from generators.ai_memory import repair_2d_ai_code  # noqa: E402
check("MinFilter(3))" in repair_2d_ai_code("x = im.filter(ImageFilter.MinFilter(3, 3))\nout_image = im"), "MinFilter(3, 3) repaired to one odd size")

print(f"\ntest_copilot_robustness: {n} checks passed")
