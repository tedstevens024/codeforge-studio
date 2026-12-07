"""Copilot action normalisation + gun mechanism (trigger / magazine) regressions.

Run: python tests/test_copilot_actions.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generators.ai_copilot import COPILOT_ACTION_GUIDE, _honest_reply, validate_studio_actions  # noqa: E402
from generators.fps_weapon_anims import _mag_axis, build_fps_clip, match_fps_clip  # noqa: E402
from generators.rig_3d import _select_weapon_parts  # noqa: E402

# keep test runs out of the real AI memory: failures, auto lessons and wins go to a temp folder
import tempfile as _tf  # noqa: E402
from pathlib import Path as _P  # noqa: E402
import generators.ai_memory as _mem  # noqa: E402
import generators.ai_lessons as _les  # noqa: E402
_tmp = _P(_tf.mkdtemp(prefix="cf_mem_"))
_mem.FAILURE_FILE = _tmp / "fails.jsonl"
_mem.MEMORY_FILE = _tmp / "wins.json"
_les.LESSONS_FILE = _tmp / "auto.md"
import numpy as np  # noqa: E402

n = 0


def ok(cond, msg):
    global n
    assert cond, msg
    n += 1
    print("ok -", msg)


# --- the exact failures from the user's chat -------------------------------------------------------
v, r = validate_studio_actions([{"action": "generate_asset", "prompt": "black pistol, brown grip"}])
ok(v and v[0]["args"]["prompt"] == "black pistol, brown grip" and not r, "flat prompt next to action is accepted")
v, r = validate_studio_actions([{"action": "refine_asset", "asset_id": "$CURRENT"}], user_text="make the trigger pull back")
ok(v and v[0]["args"]["instruction"] == "make the trigger pull back", "missing instruction falls back to the user's request")
v, r = validate_studio_actions([{"action": "select_asset", "args": {"asset_id": "abc"}}])
ok(v and not r, "select_asset is a valid action (it was always rejected as unknown)")
v, r = validate_studio_actions([{"action": "rig_asset"}, {"action": "animate", "description": "reload"},
                                {"action": "animate_pack", "pack": "gun"}])
ok([a["action"] for a in v] == ["auto_rig_asset", "animate_asset", "animate_pack"], "invented action names map to real ones")
ok(v[1]["args"]["prompt"] == "reload" and v[2]["args"]["pack_id"] == "gun_pack", "field and pack aliases map")
v, r = validate_studio_actions([{"action": "dance_party"}])
ok(not v and "Valid actions" in r[0]["summary"], "a truly unknown action is rejected and lists the valid ones")
ok("INSIDE \"args\"" in COPILOT_ACTION_GUIDE and len(COPILOT_ACTION_GUIDE) < 3600,
   "the action guide is short enough to sit in front of the truncated manual")
rep = _honest_reply("The Studio will now regenerate the asset.", [], {"actions_executed": []}, "")
ok("nothing in the Studio changed" in rep, "a reply that claims work without an action says nothing changed")
rep = _honest_reply("Done.", [{"action": "x"}], {"actions_executed": [{"action": "x", "ok": False, "summary": "boom"}]}, "")
ok("Not done: boom" in rep, "failed actions are reported in the reply")

# --- clip matching: the label before the colon wins --------------------------------------------------
ok(match_fps_clip("pistol dry fire: trigger click on empty, slide locked back") == "dry_fire",
   "dry fire is not turned into an empty reload by 'slide locked'")
ok(match_fps_clip("pistol empty reload: slide locked, swap magazine, slide release") == "reload_empty", "empty reload still matches")
ok(match_fps_clip("pistol ads fire: aimed shot") == "fire_ads", "ads fire still matches")


# --- rigid part selection on a pistol: blade vs guard, magazine body ----------------------------------
def part(lo, hi, ext, cx=0.0):
    lo, hi = np.array(lo), np.array(hi)
    return {"lo": lo, "hi": hi, "c": (lo + hi) / 2, "ext": np.array(ext), "cx": cx}


parts = [
    part([0.0, 0.70, 0.0], [1.0, 1.0, 0.95], [0.032, 0.04, 0.21]),          # slide
    part([0.3, 0.0, 0.62], [0.7, 0.14, 0.86], [0.030, 0.025, 0.052]),       # mag baseplate
    part([0.35, 0.05, 0.60], [0.65, 0.65, 0.95], [0.022, 0.109, 0.064]),    # magazine body inside the grip
    part([0.2, 0.05, 0.62], [0.8, 0.70, 0.98], [0.028, 0.119, 0.077]),      # grip core (wider: stays root)
    part([0.3, 0.45, 0.40], [0.7, 0.64, 0.48], [0.014, 0.034, 0.014]),      # trigger guard front strut
    part([0.4, 0.50, 0.55], [0.6, 0.64, 0.63], [0.006, 0.025, 0.017]),      # tilted trigger blade
]
out = _select_weapon_parts(parts, "pistol", False)
ok(out[5] == "trigger" and out[4] == "root", "the thin tilted trigger blade gets the trigger bone, not the guard strut")
ok(out[1] == "mag" and out[2] == "mag" and out[3] == "root", "the magazine body follows the baseplate; the grip stays")

# --- the reload drops along the fitted magazine axis ---------------------------------------------------
bones = [{"name": "root", "head": [0, 0.06, 0.02], "tail": [0, 0.08, -0.03]},
         {"name": "slide_bolt", "head": [0, 0.11, 0.0], "tail": [0, 0.11, -0.06]},
         {"name": "mag", "head": [0, 0.081, 0.069], "tail": [0, -0.025, 0.039]},
         {"name": "trigger", "head": [0, 0.084, 0.0], "tail": [0, 0.06, 0.008]}]
ax = _mag_axis(bones)
ok(ax[1] < -0.9 and ax[2] < -0.2, "magazine axis follows the grip rake")
clip = build_fps_clip("reload", bones, weapon_kind="pistol")
low = min(clip["tracks"]["mag"], key=lambda k: k["pos"][1])
ok(low["pos"][1] < -0.1 and low["pos"][2] < -0.02, "reload slides the magazine out along that axis")
fire = build_fps_clip("fire", bones, weapon_kind="pistol")
mag_rest = all(max(abs(v) for v in (k.get("pos") or [0, 0, 0])) < 1e-4 for k in fire["tracks"].get("mag", []))
ok(min(k["rot"][0] for k in fire["tracks"]["trigger"]) <= -20 and mag_rest, "fire pulls the trigger back and keeps the mag at rest")

print(f"\ntest_copilot_actions: {n} checks passed")
