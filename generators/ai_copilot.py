"""AI Studio Copilot — Auto-loads 'how to for ai.md' into every AI model and gives the local AI
full conversational & tool-calling control over CodeForge Studio Pro.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .blender_backend import blender_status
from .pipeline import (
    BASE_DIR,
    OUTPUT_DIR,
    animate_asset_from_prompt,
    auto_rig_asset,
    bake_asset_sprites,
    export_asset_to_folder,
    generate_batch_pack,
    generate_animation_pack,
    generate_from_prompt,
    generate_lods_for_asset,
    generate_physics_for_asset,
    list_generated_assets,
    refine_asset_via_ai,
    render_asset_8dir,
    vision_critique_asset,
)
from .projects import create_or_update_project, load_projects
from .local_ai import chat_completion, chat_completion_stream, check_tiel_status, load_ai_settings, load_generation_skills

HOWTO_CANDIDATES = [
    BASE_DIR / "docs" / "dev" / "how to for ai.md",
    BASE_DIR / "how to for ai.md",  # legacy layout fallback
    BASE_DIR / "how to for ai",
    BASE_DIR / "how to for ai.txt",
]

# Tracks which (url, model) pairs have already been primed in this server session
_PRIMED_MODELS: Dict[str, Dict[str, Any]] = {}

# Live Copilot execution telemetry (polled by the Studio AI Copilot progress bar)
_COPILOT_STATUS: Dict[str, Any] = {
    "active": False,
    "stage": "idle",
    "detail": "",
    "action_index": 0,
    "action_total": 0,
    "started_at": 0.0,
}


def get_copilot_status() -> Dict[str, Any]:
    return dict(_COPILOT_STATUS)


def _set_copilot_status(active: bool, stage: str, detail: str = "", action_index: int = 0, action_total: int = 0) -> None:
    import time as _t
    if active and not _COPILOT_STATUS.get("active"):
        _COPILOT_STATUS["started_at"] = _t.time()
    elif not active:
        _COPILOT_STATUS["started_at"] = 0.0
    _COPILOT_STATUS.update({
        "active": active,
        "stage": stage,
        "detail": detail,
        "action_index": action_index,
        "action_total": action_total,
    })


def load_ai_howto() -> Tuple[str, str]:
    """Read D:\\asset generator\\how to for ai.md + mandatory D:\\asset generator\\skills\\generations_skills.md."""
    howto_text = "You are the AI Copilot for CodeForge Studio Pro (2D/3D/Audio procedural game asset studio)."
    howto_path = ""
    for p in HOWTO_CANDIDATES:
        if p.exists() and p.is_file():
            howto_text = p.read_text(encoding="utf-8", errors="ignore")
            howto_path = str(p)
            break
    skills_text, skills_path = load_generation_skills()
    if skills_text:
        howto_text = f"{howto_text}\n\n---\n\n{skills_text}"
        howto_path = f"{howto_path} + {skills_path}" if howto_path else skills_path
    return howto_text, howto_path


def prime_ai_model(force: bool = False) -> Dict[str, Any]:
    """Ensure the currently loaded AI model reads 'how to for ai.md' first."""
    cfg = load_ai_settings()
    key = f"{cfg.get('url', '')}::{cfg.get('model', '')}"
    howto_text, howto_path = load_ai_howto()

    if not force and key in _PRIMED_MODELS:
        return _PRIMED_MODELS[key]

    st = check_tiel_status()
    if not st.get("online"):
        return {
            "primed": False,
            "online": False,
            "howto_path": howto_path,
            "howto_chars": len(howto_text),
            "model": cfg.get("model", ""),
            "message": "AI server is offline; how-to manual will be injected automatically as soon as the model is online.",
        }

    # Send a lightweight priming handshake so the model's KV cache / context reads the manual immediately
    # Small local models (8K-20K context) cannot take the whole manual plus skills in one request:
    # send what fits (about 2 characters per token is safe for markdown with code).
    prime_text = howto_text[: max(4000, (_server_ctx() - 1024) * 2)]
    reply = chat_completion(
        system_prompt=prime_text,
        user_content="Confirm in one short sentence that you have read the CodeForge Studio Pro manual and are ready to help and control the studio.",
        temperature=0.2,
        max_tokens=120,
        timeout=60.0,
    )
    clean = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE).strip()
    info = {
        "primed": True,
        "online": True,
        "howto_path": howto_path,
        "howto_chars": len(howto_text),
        "model": cfg.get("model", ""),
        "ack": clean,
    }
    _PRIMED_MODELS[key] = info
    return info


def _repair_json(raw: str) -> str:
    """Fix the mistakes local models make most in long action JSON: trailing commas, missing closing
    brackets at the end, and wrong closers at the end ("}]}]}" where "}]}}" was meant, seen with
    bonsai-27b on engine_edit_lua). Brackets inside strings are ignored."""
    s = re.sub(r",\s*([}\]])", r"\1", raw.strip())
    stack: List[str] = []
    out: List[str] = []
    in_str = esc = False
    for ch in s:
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack:
                continue  # stray closer after the object is complete
            if stack[-1] != ch:
                ch = stack[-1]  # wrong kind of closer: use the one the structure needs
            stack.pop()
        out.append(ch)
    return "".join(out) + "".join(reversed(stack))


def parse_studio_actions(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Extract all <studio_action>{...}</studio_action> blocks and return (clean_text, actions)."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    actions: List[Dict[str, Any]] = []

    def _collect(match: re.Match) -> str:
        raw = match.group(1).strip()
        # Code fence put INSIDE the tag after the JSON: {"action":"engine_write_lua",...} ```lua ... ```
        inner_code = None
        fm = re.search(r"```(lua|wgsl)[ \t]*\r?\n(.*?)(```|$)", raw, flags=re.DOTALL | re.IGNORECASE)
        if fm and raw.lstrip().startswith("{"):
            inner_code = fm.group(2).strip()
            raw = raw[:fm.start()].strip()
        # Strip accidental markdown code fences inside the tag
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        if inner_code is not None:
            try:
                o = json.loads(_repair_json(raw), strict=False)
                if isinstance(o, dict) and "action" in o:
                    tgt = o["args"] if isinstance(o.get("args"), dict) else o
                    if not str(tgt.get("code") or "").strip():
                        tgt["code"] = inner_code
                    actions.append(o)
                    return ""
            except Exception:
                pass
        obj = None
        try:
            # strict=False accepts raw newlines/tabs inside strings (local models put Lua code there).
            obj = json.loads(raw, strict=False)
        except Exception as first_exc:
            try:
                obj = json.loads(_repair_json(raw), strict=False)
            except Exception:
                # Never drop a broken action silently: the AI must hear that it did not run, and why.
                m = re.search(r'"action"\s*:\s*"([^"]+)"', raw)
                actions.append({"action": m.group(1) if m else "unknown", "_parse_error": str(first_exc), "_snippet": raw[:160]})
                return ""
        if isinstance(obj, dict) and "action" in obj:
            actions.append(obj)
        return ""

    visible = re.sub(r"<studio_action>(.*?)</studio_action>", _collect, cleaned, flags=re.DOTALL | re.IGNORECASE)
    # A reply that hit the token limit leaves an unclosed tag: report it instead of ignoring it.
    cut = re.search(r"<studio_action>(.*)$", visible, flags=re.DOTALL | re.IGNORECASE)
    if cut:
        m = re.search(r'"action"\s*:\s*"([^"]+)"', cut.group(1))
        actions.append({"action": m.group(1) if m else "unknown",
                        "_parse_error": "your reply was cut off before </studio_action> (it was too long)",
                        "_snippet": cut.group(1).strip()[:120]})
        visible = visible[:cut.start()]
    # Code for engine_write_lua / engine_write_wgsl may come as a fenced block after the action instead of
    # an escaped JSON string: hand the fenced blocks, in order, to the actions that have no code.
    fence_re = r"```(lua|wgsl)[ \t]*\r?\n(.*?)```"
    fences: Dict[str, List[str]] = {"lua": [], "wgsl": []}
    for m in re.finditer(fence_re, visible, flags=re.DOTALL | re.IGNORECASE):
        fences[m.group(1).lower()].append(m.group(2).strip())
    used = False
    for a in actions:
        kind = {"engine_write_lua": "lua", "write_lua": "lua", "engine_write_wgsl": "wgsl", "write_wgsl": "wgsl"}.get(str(a.get("action", "")).lower())
        if kind and not str(a.get("code") or "").strip() and fences[kind]:
            a["code"] = fences[kind].pop(0)
            used = True
    if used:
        visible = re.sub(fence_re, "[code saved to file]", visible, flags=re.DOTALL | re.IGNORECASE)
    visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
    return visible, actions


VALID_COPILOT_ACTIONS = {
    "generate_asset": {"required": ["prompt"]},
    "auto_rig_asset": {"required": []},
    "animate_asset": {"required": ["prompt"]},
    "animate_pack": {"required": ["pack_id"]},
    "generate_lods": {"required": []},
    "generate_physics": {"required": []},
    "render_8dir": {"required": []},
    "bake_sprites": {"required": []},
    "generate_batch_pack": {"required": []},
    "refine_asset": {"required": ["instruction"]},
    "vision_critique": {"required": []},
    "export_asset": {"required": ["dest_folder"]},
    "switch_tab": {"required": ["tab"]},
    "select_asset": {"required": ["asset_id"]},
    "set_style_bible": {"required": []},
    "attach_sound": {"required": ["event"]},
    # Unified CodeForge Engine + Multi-Workspace full control
    "create_workspace": {"required": ["name"]},
    "switch_workspace": {"required": ["workspace_id"]},
    "engine_add_entity": {"required": ["name"]},
    "engine_spawn_asset": {"required": []},
    "engine_generate_terrain": {"required": []},
    "engine_spawn_ragdoll": {"required": []},
    "engine_write_lua": {"required": []},
    "engine_write_wgsl": {"required": []},
    "engine_import_map": {"required": ["level_name"]},
    "engine_export_game": {"required": []},
    "engine_export_web": {"required": []},
    "engine_lua_smoke": {"required": []},
    "design_read": {"required": ["name"]},
    "design_write": {"required": ["name", "content"]},
    "playtest_check": {"required": []},
    "playtest_web": {"required": []},
    "validate_assets": {"required": []},
    "itch_zip": {"required": []},
    "release_checklist": {"required": []},
    "workflow": {"required": ["name"]},
    "engine_screenshot": {"required": []},
    "engine_read_lua": {"required": ["name"]},
    "engine_edit_lua": {"required": ["name"]},
    "engine_write_scene": {"required": ["scene_name"]},
    "engine_read_scene": {"required": ["scene_name"]},
    "engine_list_assets": {"required": []},
    "model_inspect": {"required": ["file"]},
    "model_fix_material": {"required": ["file"]},
}

# Names a local model tends to invent for the real actions. Keys are normalised (lower case, "_" separators).
ACTION_ALIASES = {
    "generate": "generate_asset", "create": "generate_asset", "create_asset": "generate_asset", "make_asset": "generate_asset",
    "new_asset": "generate_asset", "generate_model": "generate_asset", "create_model": "generate_asset",
    "generate_3d": "generate_asset", "generate_3d_asset": "generate_asset", "generate_weapon": "generate_asset",
    "rig": "auto_rig_asset", "rig_asset": "auto_rig_asset", "auto_rig": "auto_rig_asset", "autorig": "auto_rig_asset",
    "add_rig": "auto_rig_asset", "rig_model": "auto_rig_asset",
    "animate": "animate_asset", "animation": "animate_asset", "create_animation": "animate_asset",
    "generate_animation": "animate_asset", "add_animation": "animate_asset", "animate_model": "animate_asset",
    "fix_animation": "animate_asset", "redo_animation": "animate_asset",
    "animation_pack": "animate_pack", "generate_animation_pack": "animate_pack", "animate_all": "animate_pack",
    "gun_pack": "animate_pack", "generate_animations": "animate_pack",
    "lods": "generate_lods", "generate_lod": "generate_lods", "make_lods": "generate_lods",
    "physics": "generate_physics", "generate_collider": "generate_physics",
    "render_8_dir": "render_8dir", "render_sprites": "render_8dir", "render_8_directions": "render_8dir",
    "bake_sprite": "bake_sprites", "batch_pack": "generate_batch_pack", "generate_pack": "generate_batch_pack",
    "refine": "refine_asset", "edit_asset": "refine_asset", "modify_asset": "refine_asset", "update_asset": "refine_asset",
    "fix_asset": "refine_asset", "improve_asset": "refine_asset", "regenerate_asset": "refine_asset",
    "change_asset": "refine_asset", "edit": "refine_asset", "fix": "refine_asset",
    "critique": "vision_critique", "vision_check": "vision_critique", "self_critique": "vision_critique",
    "export": "export_asset", "open_tab": "switch_tab", "goto_tab": "switch_tab", "go_to_tab": "switch_tab",
    "tab": "switch_tab", "select": "select_asset", "choose_asset": "select_asset", "style_bible": "set_style_bible",
    # Unified Engine + Workspace aliases
    "new_workspace": "create_workspace", "make_workspace": "create_workspace",
    "open_workspace": "switch_workspace", "select_workspace": "switch_workspace",
    "add_entity": "engine_add_entity", "spawn_entity": "engine_add_entity", "create_entity": "engine_add_entity",
    "spawn_asset": "engine_spawn_asset", "add_asset_to_scene": "engine_spawn_asset", "place_asset": "engine_spawn_asset",
    "generate_terrain": "engine_generate_terrain", "create_terrain": "engine_generate_terrain", "add_terrain": "engine_generate_terrain",
    "spawn_ragdoll": "engine_spawn_ragdoll", "add_ragdoll": "engine_spawn_ragdoll",
    "write_lua": "engine_write_lua", "create_lua": "engine_write_lua", "save_lua": "engine_write_lua", "lua_script": "engine_write_lua",
    "write_wgsl": "engine_write_wgsl", "create_wgsl": "engine_write_wgsl", "save_wgsl": "engine_write_wgsl", "wgsl_shader": "engine_write_wgsl",
    "import_map": "engine_import_map", "import_level": "engine_import_map",
    "export_game": "engine_export_game", "build_game": "engine_export_game", "package_game": "engine_export_game",
    "export_web": "engine_export_web", "web_export": "engine_export_web", "html5_export": "engine_export_web", "export_html5": "engine_export_web", "browser_export": "engine_export_web",
    "lua_smoke": "engine_lua_smoke", "smoke_test": "engine_lua_smoke", "test_lua": "engine_lua_smoke",
    "run_lua_test": "engine_lua_smoke", "test_game": "engine_lua_smoke", "engine_test": "engine_lua_smoke",
    "screenshot": "engine_screenshot", "take_screenshot": "engine_screenshot", "engine_shot": "engine_screenshot",
    "capture_scene": "engine_screenshot", "screenshot_scene": "engine_screenshot",
    "edit_lua": "engine_edit_lua", "patch_lua": "engine_edit_lua", "engine_patch_lua": "engine_edit_lua", "replace_in_lua": "engine_edit_lua",
    "inspect_model": "model_inspect", "model_materials": "model_inspect", "inspect_materials": "model_inspect",
    "fix_material": "model_fix_material", "model_material": "model_fix_material", "adjust_material": "model_fix_material",
    "brighten_model": "model_fix_material", "fix_model_material": "model_fix_material",
    "list_assets": "engine_list_assets", "engine_assets": "engine_list_assets", "list_files": "engine_list_assets",
    "read_lua": "engine_read_lua", "open_lua": "engine_read_lua", "show_lua": "engine_read_lua",
    "write_scene": "engine_write_scene", "save_scene": "engine_write_scene", "create_scene": "engine_write_scene",
    "read_scene": "engine_read_scene", "show_scene": "engine_read_scene", "open_scene": "engine_read_scene",
}

# Argument names the model uses instead of the documented ones, per action field.
FIELD_ALIASES = {
    "prompt": ("description", "text", "request", "asset_prompt", "query", "asset", "name", "positive_prompt", "animation", "clip"),
    "instruction": ("instructions", "changes", "change", "fix", "fixes", "edit", "edits", "prompt", "request", "description", "text", "feedback"),
    "pack_id": ("pack", "pack_name", "id", "set"),
    "tab": ("tab_name", "target", "name"),
    "dest_folder": ("folder", "path", "destination", "dest", "output_folder"),
    "asset_id": ("id", "asset", "target"),
}

PACK_ALIASES = {"gun": "gun_pack", "weapon": "gun_pack", "weapon_pack": "gun_pack", "fps_weapon_full": "gun_pack",
                "pistol": "gun_pack", "rifle": "gun_pack", "zombie": "zombie_pack", "character": "character_pack",
                "humanoid": "character_pack", "vehicle": "vehicle_pack", "car": "vehicle_pack"}

ENGINE_ALIASES = {"blender": "blender_ai", "blender_5": "blender_ai", "ai": "tiel", "local": "tiel", "local_ai": "tiel",
                  "llm": "tiel", "ps2": "ps2_blender", "ps2_blender": "ps2_blender", "procedural": "procedural",
                  "tiel": "tiel", "blender_ai": "blender_ai"}


def _norm_key(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v or "").strip().lower()).strip("_")


def normalize_studio_action(act: Dict[str, Any], user_text: str = "") -> Dict[str, Any]:
    """Bring one model-written action into the documented shape {"action": name, "args": {...}}.

    Local models often put the fields next to "action" instead of under "args", invent close names for the action,
    or use their own words for a field ("description" for "prompt", "changes" for "instruction"). A request the
    user clearly made must not fail on that, so: flat fields are merged into args, names are mapped to the real
    ones, and a missing prompt/instruction falls back to what the user just asked for.
    """
    name = _norm_key(act.get("action") or act.get("name") or act.get("tool") or act.get("type"))
    name = ACTION_ALIASES.get(name, name)
    args: Dict[str, Any] = {}
    for k, v in act.items():
        if k not in ("action", "args", "arguments", "params", "parameters", "tool", "type") and not (k == "name" and not act.get("action")):
            args[k] = v
    for key in ("args", "arguments", "params", "parameters"):
        if isinstance(act.get(key), dict):
            args.update(act[key])
    spec = VALID_COPILOT_ACTIONS.get(name)
    if spec is not None:
        wanted = list(spec["required"]) + ([] if name in ("generate_asset", "generate_batch_pack", "switch_tab", "set_style_bible") or "asset_id" in spec["required"] else ["asset_id"])
        for field in wanted:
            if args.get(field):
                continue
            for alt in FIELD_ALIASES.get(field, ()):
                if alt != field and args.get(alt) and isinstance(args.get(alt), (str, int, float)):
                    if field == "asset_id" and name in ("generate_asset", "generate_batch_pack"):
                        break
                    if field == "prompt" and name == "refine_asset":
                        break
                    args[field] = args[alt] if field != "pack_id" else str(args[alt])
                    break
        if name == "animate_pack":
            pk = _norm_key(args.get("pack_id") or "")
            args["pack_id"] = PACK_ALIASES.get(pk, pk) or "gun_pack"
        if name == "generate_asset" and args.get("engine"):
            args["engine"] = ENGINE_ALIASES.get(_norm_key(args["engine"]), "procedural")
        ut = (user_text or "").strip()
        if ut:
            if "prompt" in spec["required"] and not args.get("prompt"):
                args["prompt"] = ut[:400]
            if "instruction" in spec["required"] and not args.get("instruction"):
                args["instruction"] = ut[:400]
    return {"action": name, "args": args}


def validate_studio_actions(actions: List[Dict[str, Any]], user_text: str = "") -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """#17 Strict schema validation for Copilot tool actions before execution (plan -> validate -> execute)."""
    valid: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for act in actions:
        if not isinstance(act, dict):
            rejected.append({"action": "unknown", "ok": False, "summary": "Action must be a JSON object"})
            continue
        if act.get("_parse_error"):
            rejected.append({"action": str(act.get("action") or "unknown"), "ok": False,
                             "summary": f"Not run: the JSON inside <studio_action> is invalid ({act['_parse_error']}). "
                                        f"It starts: {act.get('_snippet', '')!r}. Send it again as valid JSON "
                                        "(double quotes, no trailing commas, no comments). Put long code in a ```lua block after the action, "
                                        "and split big modules into smaller files (one require-able module per system)."})
            continue
        norm = normalize_studio_action(act, user_text)
        name, args = norm["action"], norm["args"]
        if name not in VALID_COPILOT_ACTIONS:
            rejected.append({"action": name or "unknown", "ok": False,
                             "summary": f"Rejected unknown action: {act.get('action')!r}. Valid actions: {', '.join(VALID_COPILOT_ACTIONS)}"})
            continue
        missing = [k for k in VALID_COPILOT_ACTIONS[name]["required"] if not args.get(k)]
        if missing:
            rejected.append({"action": name, "ok": False, "summary": f"Action '{name}' missing required field(s): {', '.join(missing)}"})
            continue
        valid.append({"action": name, "args": args})
    return valid, rejected


KIT_ACTIONS = {"design_read", "design_write", "playtest_check", "playtest_web", "validate_assets", "itch_zip",
               "release_checklist", "workflow"}


def _rule_notes(code: str) -> str:
    """Studio-kit rule checks (advice, the save still counts)."""
    try:
        from .studio_kit import lua_rule_warnings
        warns = lua_rule_warnings(code)
    except Exception:
        return ""
    return ("; rule notes (fix when you next edit): " + " | ".join(warns[:4])) if warns else ""


def _luau_note(res: Dict[str, Any]) -> str:
    """What the save converted from Lua 5.4 to Luau, and what still needs a hand fix (scripts run in Luau)."""
    out = ""
    ch = res.get("luau_changes") or (res.get("validation") or {}).get("luau_changes") or []
    pr = res.get("luau_problems") or (res.get("validation") or {}).get("luau_problems") or []
    if ch:
        out += "; converted to Luau: " + ", ".join(ch[:4])
    if pr:
        out += "; LUAU PROBLEMS (fix these, the script is Luau not Lua 5.4): " + " | ".join(pr[:4])
    return out


def _run_kit_action(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    from . import studio_kit as kit
    if name == "design_read":
        doc = kit.read_doc(str(args.get("name")))
        state = "saved document" if doc["exists"] else "empty template (not written yet)"
        return {"action": name, "ok": True, "summary": f"design/{doc['name']}.md ({state}):\n{doc['content'][:9000]}"}
    if name == "design_write":
        res = kit.write_doc(str(args.get("name")), str(args.get("content") or ""))
        return {"action": name, "ok": True, "summary": f"Saved design/{res['name']}.md ({res['chars']} chars)"}
    if name == "playtest_check":
        res = kit.playtest_check(str(args.get("scene_name") or args.get("scene") or ""), list(args.get("presses") or []) or None,
                                 int(args.get("frames") or 240))
        lines = "; ".join(f"{'PASS' if c['ok'] else 'FAIL'} {c['check']} ({c['detail']})" for c in res.get("checks", []))
        return {"action": name, "ok": bool(res.get("ok")), "summary": f"Playtest check on {res.get('scene')}: {lines}", "data": res}
    if name == "playtest_web":
        res = kit.playtest_web(str(args.get("export_dir") or args.get("game_name") or ""))
        lines = "; ".join(f"{'PASS' if c['ok'] else 'FAIL'} {c['check']} ({c['detail']})" for c in res.get("checks", [])) or str(res.get("error"))
        return {"action": name, "ok": bool(res.get("ok")), "summary": f"Web playtest: {lines}", "data": res}
    if name == "validate_assets":
        res = kit.validate_assets()
        top = "; ".join(f"{i['level']} {i['file']}: {i['issue']}" for i in res["issues"] if i["level"] != "info")[:2500]
        return {"action": name, "ok": res["ok"], "summary": f"Checked {res['checked']} asset files: {res['errors']} error(s), {res['warnings']} warning(s). {top}", "data": res}
    if name == "itch_zip":
        res = kit.make_itch_zip(str(args.get("export_dir") or args.get("game_name") or ""))
        probs = ("; problems: " + "; ".join(res["problems"])) if res["problems"] else "; within itch.io limits"
        return {"action": name, "ok": res["ok"], "summary": f"Zipped {res['files']} files ({res['total_mb']} MB) to {res['zip']}{probs}", "data": res}
    if name == "release_checklist":
        res = kit.release_checklist(str(args.get("target") or "itch"))
        return {"action": name, "ok": True, "summary": res["content"][:6000]}
    if name == "workflow":
        return {"action": name, "ok": True, "summary": kit.workflow_text(str(args.get("name")))}
    return {"action": name, "ok": False, "summary": f"Unknown kit action {name}"}


def execute_studio_actions(
    actions: List[Dict[str, Any]],
    current_asset_id: Optional[str] = None,
    project_id: str = "default",
    output_root: Path = OUTPUT_DIR,
    dry_run: bool = False,
    user_text: str = "",
    reference_image_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute a validated sequence of AI-requested Studio actions against the live backend."""
    valid_actions, rejected = validate_studio_actions(actions, user_text)
    if dry_run:
        plan_res = [{"action": a["action"], "ok": True, "dry_run": True, "summary": f"[DRY RUN] Would run {a['action']}({list(a['args'].keys())})"} for a in valid_actions]
        return {"results": plan_res + rejected, "updated_assets": [], "select_asset_id": current_asset_id, "switch_tab": None}

    last_asset_id: Optional[str] = current_asset_id
    updated_assets: List[Dict[str, Any]] = []
    results: List[Dict[str, Any]] = list(rejected)
    target_tab: Optional[str] = None

    def _resolve_id(raw_id: Optional[str]) -> str:
        if not raw_id or raw_id == "$LAST":
            if not last_asset_id:
                raise ValueError("No asset is currently selected or created yet.")
            return last_asset_id
        if raw_id == "$CURRENT":
            if not current_asset_id and not last_asset_id:
                raise ValueError("No asset is currently selected.")
            return current_asset_id or last_asset_id
        return raw_id

    for idx, act in enumerate(valid_actions, 1):
        name = str(act.get("action", "")).strip()
        args = act.get("args") or {}
        _set_copilot_status(True, "executing", f"Running {name} ({idx}/{len(valid_actions)})", idx, len(valid_actions))
        try:
            if name == "generate_asset":
                m = generate_from_prompt(
                    prompt=args.get("prompt", "crate"),
                    mode=args.get("mode", "auto"),
                    resolution=args.get("resolution"),
                    seed=args.get("seed"),
                    # the Copilot IS the local AI: build with its code unless it asks otherwise (a missing engine once
                    # fell back to procedural and a "hand cannon" came out as an oil drum)
                    engine=args.get("engine") or "tiel",
                    positive_prompt=args.get("positive_prompt", ""),
                    negative_prompt=args.get("negative_prompt", ""),
                    bake_pbr=bool(args.get("bake_pbr", True)),
                    generate_lods=bool(args.get("generate_lods", False)),
                    project_id=project_id,
                    output_root=output_root,
                )
                last_asset_id = m["id"]
                updated_assets.append(m)
                if m["spec"]["category"] == "audio_sfx":
                    target_tab = "audio"
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Generated {m['spec']['category']}: {m['spec']['filename_slug']}"})

            elif name == "auto_rig_asset":
                aid = _resolve_id(args.get("asset_id"))
                m = auto_rig_asset(aid, preset=args.get("preset", "auto"), output_root=output_root)
                last_asset_id = m["id"]
                updated_assets.append(m)
                target_tab = "rig"
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Auto-rigged ({len(m['rig']['bones'])} bones)"})

            elif name == "animate_asset":
                aid = _resolve_id(args.get("asset_id"))
                m = animate_asset_from_prompt(
                    aid,
                    prompt=args.get("prompt", "idle"),
                    duration=float(args.get("duration", 1.0)),
                    fps=int(args.get("fps", 12)),
                    loop=bool(args.get("loop", True)),
                    engine=args.get("engine", "procedural"),
                    output_root=output_root,
                )
                last_asset_id = m["id"]
                updated_assets.append(m)
                target_tab = "animate"
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Animated: {args.get('prompt', 'anim')}"})

            elif name == "animate_pack":
                aid = _resolve_id(args.get("asset_id"))
                pack = str(args.get("pack_id", "gun_pack"))
                m = generate_animation_pack(aid, pack, engine=args.get("engine", "procedural"), output_root=output_root)
                last_asset_id = m["id"]
                updated_assets.append(m)
                target_tab = "animate"
                results.append({"action": name, "ok": True, "asset_id": m["id"],
                                "summary": f"Animation pack {pack}: {', '.join(a.get('name', '?') for a in m.get('animations', []))}"})

            elif name == "bake_sprites":
                aid = _resolve_id(args.get("asset_id"))
                res = bake_asset_sprites(
                    aid,
                    clip_name=args.get("clip_name"),
                    camera=str(args.get("camera", "iso")),
                    directions=args.get("directions"),
                    frames=int(args.get("frames", 8)),
                    frame_size=int(args.get("frame_size", 96)),
                    pixel_art=bool(args.get("pixel_art", False)),
                    output_root=output_root,
                )
                m = res["manifest"]
                last_asset_id = m["id"]
                updated_assets.append(m)
                target_tab = "animate"
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Baked 3D->2D sprites ({res['bake']['camera']} {res['bake']['directions']}dir x {res['bake']['frames']}f)"})

            elif name == "generate_lods":
                aid = _resolve_id(args.get("asset_id"))
                m = generate_lods_for_asset(aid, output_root=output_root)
                last_asset_id = m["id"]
                updated_assets.append(m)
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": "Generated LOD1, LOD2 & Collision Hull"})

            elif name == "generate_physics":
                aid = _resolve_id(args.get("asset_id"))
                m = generate_physics_for_asset(aid, physics_prompt=args.get("prompt", ""), output_root=output_root)
                last_asset_id = m["id"]
                updated_assets.append(m)
                p = m.get("physics", {})
                mass = p.get("rigid_body", {}).get("mass_kg", 0)
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Generated {p.get('physics_type', 'physics')} profile ({mass} kg) + collision hull"})

            elif name == "render_8dir":
                aid = _resolve_id(args.get("asset_id"))
                res = render_asset_8dir(
                    aid,
                    directions=int(args.get("directions", 8)),
                    frame_size=int(args.get("frame_size", 128)),
                    pixel_art=bool(args.get("pixel_art", False)),
                    output_root=output_root,
                )
                m = res["manifest"]
                last_asset_id = m["id"]
                updated_assets.append(m)
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": f"Rendered {args.get('directions', 8)}-direction 2D sprite sheet"})

            elif name == "generate_batch_pack":
                pack_assets = generate_batch_pack(
                    pack_name=args.get("pack_name", "WWII Bunker Pack"),
                    custom_prompts=args.get("custom_prompts"),
                    project_id=project_id,
                    output_root=output_root,
                )
                if pack_assets:
                    last_asset_id = pack_assets[0]["id"]
                    updated_assets.extend(pack_assets)
                results.append({"action": name, "ok": True, "summary": f"Generated batch pack ({len(pack_assets)} assets)"})

            elif name == "refine_asset":
                aid = _resolve_id(args.get("asset_id"))
                m = refine_asset_via_ai(aid, args.get("instruction", ""), output_root=output_root)
                last_asset_id = m["id"]
                updated_assets.append(m)
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": "Refined asset code"})

            elif name == "vision_critique":
                aid = _resolve_id(args.get("asset_id"))
                m = vision_critique_asset(aid, output_root=output_root, reference_image_path=reference_image_path)
                last_asset_id = m["id"]
                updated_assets.append(m)
                results.append({"action": name, "ok": True, "asset_id": m["id"], "summary": "Completed Vision Self-Critique"})

            elif name == "export_asset":
                aid = _resolve_id(args.get("asset_id"))
                dest = args.get("dest_folder", "")
                if not dest:
                    raise ValueError("dest_folder is required for export_asset")
                er = export_asset_to_folder(aid, Path(dest), engine_preset=args.get("engine_preset", "raw"), output_root=output_root)
                results.append({"action": name, "ok": True, "summary": f"Exported {len(er['copied_files'])} file(s) to {er['dest_dir']}"})

            elif name == "switch_tab":
                tab = str(args.get("tab", "generate"))
                if tab in ("generate", "rig", "animate", "audio", "code"):
                    target_tab = tab
                    results.append({"action": name, "ok": True, "summary": f"Switched to {tab} tab"})

            elif name == "select_asset":
                aid = _resolve_id(args.get("asset_id"))
                last_asset_id = aid
                results.append({"action": name, "ok": True, "asset_id": aid, "summary": f"Selected {aid}"})

            elif name == "set_style_bible":
                proj = load_projects()
                pname = proj.get("projects", {}).get(project_id, {}).get("name", "Default Workspace")
                create_or_update_project(project_id, pname, {
                    "enabled": bool(args.get("enabled", True)),
                    "art_style": str(args.get("art_style", "")),
                    "palette": list(args.get("palette", [])),
                    "notes": str(args.get("notes", "")),
                })
                results.append({"action": name, "ok": True, "summary": "Updated Project Style Bible"})

            elif name == "attach_sound":
                aid = _resolve_id(args.get("asset_id"))
                summary = _attach_sound(aid, args, project_id, output_root)
                last_asset_id = aid
                results.append({"action": name, "ok": True, "asset_id": aid, "summary": summary})

            elif name in ("create_workspace", "switch_workspace") and _pinned_ws():
                # A pinned run (CLI, background job) must stay in its workspace and never move the Studio window.
                results.append({"action": name, "ok": False, "summary": f"This run is fixed to workspace '{_pinned_ws()}' "
                                "and is already in it: do not create or switch workspaces, just continue the task."})

            elif name == "create_workspace":
                from .workspaces import create_workspace, get_workspace_paths
                wres = create_workspace(str(args.get("name", "New Game")), str(args.get("description", "")))
                wid = wres["workspace"]["id"]
                output_root = get_workspace_paths(wid)["assets"]
                results.append({"action": name, "ok": True, "summary": f"Created & switched to isolated workspace '{wres['workspace']['name']}' ({wid})"})

            elif name == "switch_workspace":
                from .workspaces import select_workspace, get_workspace_paths
                wid = str(args.get("workspace_id", "default"))
                wres = select_workspace(wid)
                output_root = get_workspace_paths(wid)["assets"]
                results.append({"action": name, "ok": True, "summary": f"Switched to workspace '{wres['workspace']['name']}' ({wid})"})

            elif name == "engine_add_entity":
                from . import engine_bridge
                sc_name = str(args.get("scene_name") or "default_scene.json")
                sc = engine_bridge.load_scene(sc_name)
                ent = {
                    "name": str(args.get("name", "entity")),
                    "kind": str(args.get("kind", "box")),
                    "visible": True,
                    "position": list(args.get("position") or [0.0, 1.5, -4.0]),
                    "rotation": list(args.get("rotation") or [0.0, 0.0, 0.0]),
                    "scale": list(args.get("scale") or [1.0, 1.0, 1.0]),
                    "color": list(args.get("color") or [0.4, 0.72, 0.95, 1.0]),
                    "physics": str(args.get("physics", "dynamic")),
                    "mass": float(args.get("mass", 10.0)),
                    "shader": str(args.get("shader", "standard")),
                    "is_sensor": bool(args.get("is_sensor", False)),
                }
                sc.setdefault("entities", []).append(ent)
                engine_bridge.save_scene(sc_name, sc)
                results.append({"action": name, "ok": True, "summary": f"Added {ent['kind']} '{ent['name']}' ({ent['physics']}) to {sc_name}"})

            elif name == "engine_spawn_asset":
                from . import engine_bridge
                aid = _resolve_id(args.get("asset_id"))
                sc_name = str(args.get("scene_name") or "default_scene.json")
                res = engine_bridge.add_asset_to_scene(
                    sc_name, aid, position=args.get("position"), physics=str(args.get("physics", "dynamic")), output_root=output_root
                )
                results.append({"action": name, "ok": True, "asset_id": aid, "summary": f"Spawned 3D asset '{aid}' into {sc_name}"})

            elif name == "engine_generate_terrain":
                import math as _m
                from . import engine_bridge
                sc_name = str(args.get("scene_name") or "default_scene.json")
                sc = engine_bridge.load_scene(sc_name)
                n, ws = 33, float(args.get("world_size", 48.0))
                hills = bool(args.get("hills", True))
                heights = []
                for rz in range(n):
                    for cx in range(n):
                        x = (cx / (n - 1) - 0.5) * 6.0
                        z = (rz / (n - 1) - 0.5) * 6.0
                        heights.append(round(max(0.0, _m.sin(x) * _m.cos(z) * 2.8 + _m.sin(x * 2.1 + z) * 1.1 + 1.2), 3) if hills else 0.0)
                sc["terrain"] = {"grid_size": n, "world_size": ws, "max_height": 8.0, "heights": heights}
                engine_bridge.save_scene(sc_name, sc)
                results.append({"action": name, "ok": True, "summary": f"Generated {n}x{n} multilayer terrain + Rapier3D HeightField in {sc_name}"})

            elif name == "engine_spawn_ragdoll":
                from . import engine_bridge
                sc_name = str(args.get("scene_name") or "default_scene.json")
                sc = engine_bridge.load_scene(sc_name)
                pos = list(args.get("position") or [0.0, 0.0, -4.0])
                bx, bz = float(pos[0]), float(pos[2])
                pfx = f"ragdoll_{len(sc.get('entities', [])) + 1}"
                parts = [
                    {"name": f"{pfx}_pelvis", "kind": "box", "position": [bx, 2.2, bz], "scale": [0.42, 0.28, 0.25], "color": [0.3, 0.5, 0.8, 1.0], "mass": 12.0},
                    {"name": f"{pfx}_torso", "kind": "box", "position": [bx, 2.7, bz], "scale": [0.45, 0.55, 0.26], "color": [0.35, 0.6, 0.9, 1.0], "mass": 18.0},
                    {"name": f"{pfx}_head", "kind": "sphere", "position": [bx, 3.25, bz], "scale": [0.32, 0.32, 0.32], "color": [0.9, 0.78, 0.65, 1.0], "mass": 5.0},
                    {"name": f"{pfx}_leg_l", "kind": "capsule", "position": [bx - 0.14, 1.55, bz], "scale": [0.16, 0.85, 0.16], "color": [0.22, 0.28, 0.36, 1.0], "mass": 8.0},
                    {"name": f"{pfx}_leg_r", "kind": "capsule", "position": [bx + 0.14, 1.55, bz], "scale": [0.16, 0.85, 0.16], "color": [0.22, 0.28, 0.36, 1.0], "mass": 8.0},
                ]
                for pt in parts:
                    sc.setdefault("entities", []).append({**pt, "visible": True, "rotation": [0, 0, 0], "physics": "dynamic", "shader": "standard"})
                sc.setdefault("joints", []).extend([
                    {"name": f"{pfx}_spine", "kind": "spherical", "body_a": f"{pfx}_pelvis", "body_b": f"{pfx}_torso", "anchor_a": [0, 0.18, 0], "anchor_b": [0, -0.28, 0], "axis": [1, 0, 0]},
                    {"name": f"{pfx}_neck", "kind": "spherical", "body_a": f"{pfx}_torso", "body_b": f"{pfx}_head", "anchor_a": [0, 0.32, 0], "anchor_b": [0, -0.18, 0], "axis": [1, 0, 0]},
                    {"name": f"{pfx}_hip_l", "kind": "revolute", "body_a": f"{pfx}_pelvis", "body_b": f"{pfx}_leg_l", "anchor_a": [-0.14, -0.15, 0], "anchor_b": [0, 0.42, 0], "axis": [1, 0, 0]},
                    {"name": f"{pfx}_hip_r", "kind": "revolute", "body_a": f"{pfx}_pelvis", "body_b": f"{pfx}_leg_r", "anchor_a": [0.14, -0.15, 0], "anchor_b": [0, 0.42, 0], "axis": [1, 0, 0]},
                ])
                engine_bridge.save_scene(sc_name, sc)
                results.append({"action": name, "ok": True, "summary": f"Spawned articulated ragdoll '{pfx}' (5 bodies + 4 Rapier3D joints) in {sc_name}"})

            elif name == "engine_write_lua":
                from . import engine_bridge
                fn = str(args.get("name") or "game_rules.lua")
                code = _strip_fence(str(args.get("code") or ""))
                if not code:
                    prompt_txt = str(args.get("prompt") or user_text or "game rules").strip()
                    code = engine_bridge.ai_generate_lua(prompt_txt)
                res = engine_bridge.save_lua_script(fn, code, only_if_valid=True)
                val = res.get("validation") or {}
                ok_v = bool(val.get("ok", True))
                code = str(res.get("code") or code)
                summ = f"Saved Luau '{res['file']}' ({len(code)} chars, valid={ok_v})" if ok_v else "Luau syntax error (file NOT saved): " + _explain_lua_error(str(val.get('error') or ''), code)
                summ += _luau_note(res)
                if ok_v:
                    summ += _rule_notes(code)
                results.append({"action": name, "ok": ok_v, "summary": summ})

            elif name == "engine_lua_smoke":
                from . import engine_bridge
                res = engine_bridge.run_lua_smoke(
                    str(args.get("scene_name") or args.get("scene") or "default_scene.json"),
                    int(args.get("frames") or 120),
                    presses=list(args.get("presses") or []),
                    clicks=list(args.get("clicks") or []),
                    mouse=list(args.get("mouse") or []),
                )
                errs = res.get("errors") or []
                miss = res.get("missing_assets") or []
                ok_s = bool(res.get("ok")) and not errs and not miss
                bits = [f"{len(errs)} Lua error(s)", f"{len(miss)} missing asset(s)", f"{res.get('entities_alive', '?')} entities"]
                if errs:
                    bits.append("errors: " + " | ".join(str(e) for e in errs[:6]))
                if miss:
                    bits.append("missing: " + ", ".join(str(m) for m in miss[:8]))
                ui = res.get("visible_ui_text") or []
                if ui:
                    bits.append("UI text: " + " / ".join(str(u) for u in ui[:8]))
                logs = res.get("logs") or []
                if logs:
                    bits.append("cf.log: " + " | ".join(str(x) for x in logs[-6:]))
                cam = res.get("camera") or []
                if len(cam) >= 3:
                    bits.append("camera at end x,y,z = " + ", ".join(f"{float(c):.2f}" for c in cam[:3]))
                if res.get("error"):
                    bits.append(str(res["error"]))
                results.append({"action": name, "ok": ok_s, "summary": "Lua smoke test: " + "; ".join(bits), "data": res})

            elif name == "engine_screenshot":
                from . import engine_bridge
                res = engine_bridge.screenshot_scene(
                    str(args.get("scene_name") or args.get("scene") or "default_scene.json"),
                    str(args.get("out_name") or ""),
                    float(args.get("shot_time") or 3.0),
                    presses=list(args.get("presses") or []),
                    clicks=list(args.get("clicks") or []),
                )
                if not res.get("ok"):
                    results.append({"action": name, "ok": False, "summary": f"Screenshot failed: {res.get('error')}"})
                else:
                    summ = f"Saved engine screenshot {res['file']}"
                    if args.get("reference") or args.get("critique"):
                        cr = engine_bridge.critique_screenshot(res["file"], str(args.get("reference") or ""), str(args.get("focus") or ""))
                        summ += ("\nVision check (advice only, it can be wrong; trust the smoke test for facts):\n" + cr["critique"]
                                 + "\nFix ONLY differences that belong to the step you were asked to do. Things later steps add "
                                 "(HUD, weapon, enemies, rain, effects...) are expected to be missing: do not build them now.") \
                            if cr.get("ok") else f"\n(vision check failed: {cr.get('error')})"
                    results.append({"action": name, "ok": True, "summary": summ, "data": {"file": res["file"]}})

            elif name == "engine_write_scene":
                from . import engine_bridge
                data = args.get("scene") or args.get("data")
                if isinstance(data, str):
                    data = json.loads(data, strict=False)
                if not isinstance(data, dict):
                    raise ValueError("engine_write_scene needs scene: {...} (the whole scene JSON object)")
                data.setdefault("entities", [])
                res = engine_bridge.save_scene(str(args.get("scene_name")), data)
                results.append({"action": name, "ok": True, "summary": f"Saved scene {res.get('file', args.get('scene_name'))} "
                                f"({len(data.get('entities', []))} entities, scripts={data.get('lua_scripts', [])})"})

            elif name == "engine_list_assets":
                from .workspaces import get_workspace_paths
                root = get_workspace_paths()["assets"]
                want = str(args.get("folder") or "").strip("/ ")
                parts = []
                for sub in ([want] if want else ["models", "audio", "textures", "data", "shaders"]):
                    d = root / sub
                    if d.is_dir():
                        files = sorted(p.relative_to(root).as_posix() for p in d.rglob("*") if p.is_file())
                        parts.append(f"{sub}/ ({len(files)}): " + ", ".join(files))
                results.append({"action": name, "ok": True,
                                "summary": "Files you can use (paths relative to assets/):\n" + ("\n".join(parts) or "(none)")})

            elif name in ("model_inspect", "model_fix_material"):
                from .workspaces import get_workspace_paths
                from . import glb_material
                root = get_workspace_paths()["assets"].resolve()
                rel = str(args.get("file") or "").replace("\\", "/").lstrip("/")
                if rel.startswith("assets/"):
                    rel = rel[len("assets/"):]
                if "/" not in rel:
                    rel = "models/" + rel
                path = (root / rel).resolve()
                if root not in path.parents or path.suffix.lower() != ".glb" or not path.is_file():
                    results.append({"action": name, "ok": False, "error": f"No .glb at assets/{rel}. Use engine_list_assets to see the models."})
                elif name == "model_inspect":
                    info = glb_material.inspect_glb(path)
                    lines = [f"{m['name']}: albedo median {m['albedo_median']} (near-black {int(m['albedo_dark_fraction']*100)}%), "
                             f"metallic {m['metallic']}, roughness {m['roughness']}, glow {m['emissive']}" for m in info["materials"]]
                    results.append({"action": name, "ok": True, "summary": f"{rel}: {info['meshes']} mesh(es), {info['skins']} skin(s), "
                                    f"clips {info['animations']}\n" + "\n".join(lines) + "\nAdvice: " + " ".join(info["advice"])})
                else:
                    def _num(k):
                        v = args.get(k)
                        try:
                            return None if v is None or v == "" else float(v)
                        except (TypeError, ValueError):
                            return None
                    res = glb_material.adjust_glb(path, albedo_floor=_num("albedo_floor"), albedo_gain=_num("albedo_gain"),
                                                  metallic=_num("metallic"), roughness=_num("roughness"),
                                                  emissive_strength=_num("emissive_strength"), material=args.get("material"))
                    if res.get("ok"):
                        aft = "; ".join(f"{m['name']}: albedo median {m['albedo_median']}, metallic {m['metallic']}, "
                                        f"roughness {m['roughness']}, glow {m['emissive']}" for m in res["after"])
                        results.append({"action": name, "ok": True, "summary": f"{rel}: " + "; ".join(res["changed"]) +
                                        f". Now: {aft}. Skins {res['skins']} and clips kept. Original kept in models/.material_backup/."})
                    else:
                        results.append({"action": name, "ok": False, "error": res.get("error", "failed")})

            elif name == "engine_read_scene":
                from . import engine_bridge
                data = engine_bridge.load_scene(str(args.get("scene_name")))
                results.append({"action": name, "ok": True, "summary": json.dumps(data, indent=1)[:6000]})

            elif name == "engine_edit_lua":
                from . import engine_bridge
                edits = args.get("edits")
                if not edits and (args.get("find") or args.get("old")):
                    edits = [{"find": args.get("find") or args.get("old"), "replace": args.get("replace", args.get("new", ""))}]
                if isinstance(edits, dict):
                    edits = [edits]
                res = engine_bridge.edit_lua_script(str(args.get("name")), list(edits or []))
                if res.get("ok"):
                    summ = f"Edited {res['file']} ({len(res.get('applied') or [])} change(s), valid=True)" + _luau_note(res) + _rule_notes(str(res.get("code") or ""))
                elif res.get("validation"):
                    summ = "Edit NOT saved, the result does not compile: " + _explain_lua_error(str((res.get("validation") or {}).get("error") or ""), str(res.get("code") or ""))
                else:
                    summ = "Edit NOT saved: " + str(res.get("error"))
                results.append({"action": name, "ok": bool(res.get("ok")), "summary": summ})

            elif name == "engine_read_lua":
                from . import engine_bridge
                code = engine_bridge.read_lua_script(str(args.get("name")))
                all_lines = code.split("\n")
                a = max(1, int(args.get("from_line") or 1))
                b = min(len(all_lines), int(args.get("to_line") or len(all_lines)))
                part = "\n".join(all_lines[a - 1:b])
                LIMIT = 13000
                more = ""
                if len(part) > LIMIT:
                    part = part[:LIMIT]
                    shown = a + part.count("\n")
                    part = part[:part.rfind("\n")]
                    more = f"\n[file continues: engine_read_lua {{name, from_line: {shown}}} shows the rest]"
                elif b < len(all_lines):
                    more = f"\n[lines {a}-{b} of {len(all_lines)}]"
                results.append({"action": name, "ok": True,
                                "summary": f"{args.get('name')} ({len(code)} chars, {len(all_lines)} lines):\n" + part + more})

            elif name == "engine_write_wgsl":
                from . import engine_bridge
                fn = str(args.get("name") or "custom_fx.wgsl")
                code = _strip_fence(str(args.get("code") or ""))
                if not code:
                    prompt_txt = str(args.get("prompt") or user_text or "rim lit shader").strip()
                    code = engine_bridge.ai_generate_wgsl(prompt_txt)
                res = engine_bridge.save_wgsl_shader(fn, code)
                val = res.get("validation") or {}
                ok_v = bool(val.get("ok", True))
                results.append({"action": name, "ok": ok_v, "summary": f"Saved WGSL '{res['file']}' ({len(code)} chars, naga valid={ok_v})" if ok_v else f"WGSL error: {val.get('error')}"})

            elif name == "engine_import_map":
                from . import engine_bridge
                res = engine_bridge.import_map_maker_level(str(args.get("level_name", "")))
                results.append({"action": name, "ok": True, "summary": f"Imported Map Maker level into native scene {res['scene_file']} ({res['entity_count']} entities)"})

            elif name == "engine_export_game":
                from . import engine_bridge
                res = engine_bridge.export_standalone_game(
                    str(args.get("scene_name") or "default_scene.json"),
                    str(args.get("game_name") or ""),
                    dest_dir=args.get("dest_dir") or args.get("dest_folder"),
                )
                results.append({"action": name, "ok": True, "summary": f"Exported standalone game ({res['files_copied']} files) to {res['export_dir']}"})

            elif name == "engine_export_web":
                from . import engine_bridge
                res = engine_bridge.export_web_game(
                    str(args.get("scene_name") or "default_scene.json"),
                    str(args.get("game_name") or ""),
                    dest_dir=args.get("dest_dir") or args.get("dest_folder"),
                )
                warn = ("; not in the browser build: " + "; ".join(res["warnings"])) if res.get("warnings") else ""
                results.append({"action": name, "ok": True, "summary": f"Exported web game ({res['files_copied']} files) to {res['export_dir']}: upload the folder to itch.io / GitHub Pages or run PLAY_WEB.bat{warn}"})

            elif name in KIT_ACTIONS:
                results.append(_run_kit_action(name, args))

            else:
                results.append({"action": name, "ok": False, "summary": f"Unknown action: {name}"})
        except Exception as exc:
            results.append({"action": name, "ok": False, "summary": f"Error: {exc}"})

    return {
        "actions_executed": results,
        "updated_assets": updated_assets,
        "select_asset_id": last_asset_id,
        "switch_tab": target_tab,
    }


# How long each gun sound really lasts: the model asked for "a light hammer click (0.2 s)" but sent no duration, and
# every sound came out 0.8 s long, so the click and the magazine dragged on.
SOUND_LENGTHS = {"weapon_fire": 0.9, "mag_or_shell_load": 0.4, "bolt_or_pump_rack": 0.4, "dry_fire": 0.2,
                 "weapon_draw": 0.5, "swing_whoosh": 0.35, "impact_hit": 0.35, "footstep_left": 0.3, "footstep_right": 0.3}


def _sound_length(event: str, args: Dict[str, Any], prompt: str) -> float:
    for key in ("duration", "audio_duration", "length", "seconds"):
        try:
            v = float(args.get(key))
            if 0.05 <= v <= 10:
                return v
        except (TypeError, ValueError):
            pass
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)\b", prompt or "")
    if m and 0.05 <= float(m.group(1)) <= 10:
        return float(m.group(1))
    return SOUND_LENGTHS.get(event, 0.8)


def _attach_sound(asset_id: str, args: Dict[str, Any], project_id: str, output_root: Path) -> str:
    """Give an animation event its own sound: make it with the AI from "prompt" (or reuse "sound_asset_id") and point
    the event (e.g. weapon_fire in every fire clip) at it in <slug>_anim_events.json."""
    import shutil
    asset_dir = output_root / asset_id
    rec = asset_dir / "recipe.json"
    if not rec.exists():
        raise ValueError(f"No asset {asset_id}")
    manifest = json.loads(rec.read_text(encoding="utf-8"))
    slug = manifest["spec"]["filename_slug"]
    ev_path = asset_dir / f"{slug}_anim_events.json"
    if not ev_path.exists():
        raise ValueError("This asset has no animation events yet: run animate_pack first.")
    events = json.loads(ev_path.read_text(encoding="utf-8"))
    event = str(args.get("event", "weapon_fire"))
    clips = [c for c, evs in events.items() if any(e.get("event") == event for e in evs)]
    if args.get("clip") and args.get("clip") not in ("*", "all"):
        clips = [c for c in clips if c == args["clip"]]
    if not clips:
        have = sorted({e.get("event") for evs in events.values() for e in evs})
        raise ValueError(f"No clip has the event '{event}'. Events: {', '.join(have)}")
    sid = args.get("sound_asset_id")
    prompt = str(args.get("prompt") or "")
    if not sid:
        if not prompt:
            raise ValueError("Give prompt (a sound to make) or sound_asset_id.")
        snd = generate_from_prompt(prompt=prompt, mode="audio_sfx", engine="tiel", audio_duration=_sound_length(event, args, prompt),
                                   project_id=project_id, output_root=output_root)
        sid = snd["id"]
    snd_m = json.loads((output_root / sid / "recipe.json").read_text(encoding="utf-8"))
    wav = (snd_m.get("files") or {}).get("audio")
    if not wav:
        raise ValueError(f"{sid} is not a sound asset")
    dst = f"{snd_m['spec']['filename_slug']}.wav"
    shutil.copy2(output_root / sid / wav, asset_dir / dst)
    for c in clips:
        for e in events[c]:
            if e.get("event") == event:
                e["file"], e["prompt"], e["sound_asset_id"] = dst, snd_m["spec"].get("prompt", prompt), sid
    ev_path.write_text(json.dumps(events, indent=2), encoding="utf-8")
    manifest.setdefault("files", {})[f"sfx_{event}"] = dst
    rec.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return f"Sound '{snd_m['spec']['filename_slug']}' now plays on {event} in {', '.join(clips)}"


COPILOT_ACTION_GUIDE = """## HOW TO ACT IN THE STUDIO (read this first)
To DO anything, put one JSON object per action inside <studio_action></studio_action>. Text alone changes nothing:
never claim you did something without sending the action in that same reply.
Always this shape - fields go INSIDE "args":
<studio_action>{"action": "generate_asset", "args": {"prompt": "weathered wooden supply crate with iron corner brackets", "mode": "model_3d", "engine": "tiel"}}</studio_action>
Actions (exact names) and their args:
- generate_asset {prompt, mode: auto|model_3d|sprite_2d|texture_2d|tileset_2d|vfx_2d|audio_sfx, engine: tiel|procedural|blender_ai}
- refine_asset {asset_id: "$CURRENT", instruction: "what to change on the model"}  (geometry/material changes only)
- auto_rig_asset {asset_id: "$LAST", preset: auto|humanoid|zombie|weapon|vehicle|quadruped}
- animate_asset {asset_id, prompt: "pistol reload", duration, loop}
- animate_pack {asset_id, pack_id: gun_pack|zombie_pack|character_pack|vehicle_pack}
- generate_lods {asset_id}, generate_physics {asset_id}, render_8dir {asset_id}, vision_critique {asset_id}
- export_asset {asset_id, dest_folder, engine_preset}, switch_tab {tab}, select_asset {asset_id}
- attach_sound {asset_id, event: weapon_fire|mag_or_shell_load|bolt_or_pump_rack|dry_fire|weapon_draw, prompt: "the sound to make", duration: seconds}
  or {asset_id, event, sound_asset_id} to reuse a sound.
  Real lengths: shot ~0.9, magazine in ~0.4, slide release ~0.4, dry-fire click ~0.2.
- Engine (manual added on engine work): create_workspace {name}; switch_workspace {workspace_id};
  engine_spawn_asset {scene_name, asset_id, position}; engine_write_lua {name, code} (Luau: `continue`, math.atan2, bit32); engine_edit_lua {name, edits:[{find, replace}]}; engine_read_lua {name};
  engine_lua_smoke {scene_name, frames} after EVERY write; engine_screenshot {scene_name, reference};
  engine_import_map {level_name}; engine_export_game {scene_name, game_name, dest_dir} (engine_export_web: same args, browser game).
- model_inspect {file}; model_fix_material {file, albedo_floor, albedo_gain, metallic, roughness, emissive_strength} (keeps bones).
- More: bake_sprites {asset_id, clip_name, camera: iso|side|top, directions}; generate_batch_pack {pack_name};
  set_style_bible {art_style, palette}; engine_add_entity {scene_name, name, kind, position}; engine_generate_terrain
  {scene_name, world_size, hills}; engine_spawn_ragdoll {scene_name, position}; engine_write_wgsl {name, code};
  engine_write_scene {scene_name, data}; engine_read_scene {scene_name}; engine_list_assets {folder}.
- Studio kit: design_read {name} / design_write {name, content} (design/ docs: game-concept, game-design-document,
  art-bible, playtest-report, session-state ...); playtest_check {scene_name, presses}; playtest_web {export_dir};
  validate_assets {}; itch_zip {export_dir}; release_checklist {target: itch|steam|console};
  workflow {name: balance-check|scope-check|bug-triage|smoke-check|vertical-slice|patch-notes ...}.
"$LAST" = the asset the previous action made, "$CURRENT" = the asset the user has selected.
Guns: generate_asset (model_3d, engine tiel) -> auto_rig_asset (preset weapon) -> animate_pack (gun_pack) -> attach_sound
(weapon_fire, mag_or_shell_load, bolt_or_pump_rack). Trigger or magazine not moving: auto_rig_asset + animate_pack again,
not refine_asset.
Write the generate_asset prompt from the USER's words (colours, materials, parts), never from these examples.
If an action is reported as failed, say so plainly and send a corrected action; never pretend it worked.
"""


COPILOT_LESSONS_FILE = Path(__file__).resolve().parent.parent / "skills" / "copilot_lessons.md"


def copilot_lessons(max_chars: int = 3600) -> str:
    """Hand-written + learned lessons about driving the Studio, placed right after the action guide so the local
    model reads them inside its first ~3k characters (the manual itself is cut for local models)."""
    try:
        txt = COPILOT_LESSONS_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        txt = ""
    try:
        eng_skill = (COPILOT_LESSONS_FILE.parent / "unified_engine.md").read_text(encoding="utf-8").strip()
        if eng_skill:
            txt = (txt + "\n\n" + eng_skill[:2200]).strip()
    except Exception:
        pass
    try:
        from .ai_lessons import lessons_for_task
        learned = lessons_for_task("copilot")
    except Exception:
        learned = ""
    txt = (txt[:max_chars] + "\n\n" if txt else "") + (learned + "\n" if learned else "")
    return txt


_GUI_WORDS = ("how do i", "how can i", "where is", "where do", "which button", "what button", "button", "menu", " tab",
              "what can you", "what can it", "feature", "find the", "how to use", "where can")


def studio_gui_block(messages: List[Dict[str, str]]) -> str:
    """Map of the Studio's tabs and buttons, added when the user asks where something is or how to do it."""
    recent = " ".join(str(m.get("content", "")) for m in (messages or [])[-2:]).lower()
    if not any(w in recent for w in _GUI_WORDS):
        return ""
    try:
        return "\n" + (COPILOT_LESSONS_FILE.parent / "studio_gui.md").read_text(encoding="utf-8")[:4000] + "\n"
    except Exception:
        return ""


def _last_user_text(messages: List[Dict[str, str]]) -> str:
    for m in reversed(messages or []):
        if m.get("role", "user") == "user" and str(m.get("content", "")).strip():
            return str(m.get("content", "")).strip()
    return ""


def _strip_fence(code: str) -> str:
    """Models sometimes wrap the code inside the JSON string in a markdown fence: drop it."""
    c = code.strip()
    m = re.match(r"^```[a-zA-Z0-9_]*[ \t]*\r?\n(.*?)\r?\n?```[ \t]*$", c, re.S)
    return m.group(1).strip() if m else c


def _explain_lua_error(err: str, code: str) -> str:
    """Turn 'syntax error: [string "C:\\...tmp"]:16: unexpected symbol' into something a model can act on:
    the line number, the offending line itself, and a hint for the JavaScript habits that cause most errors."""
    err = re.sub(r'\[string "[^"]*"\]', "line", err).replace("syntax error: ", "").strip()
    m = re.search(r"line:(\d+):", err)
    out = err
    lines = code.splitlines()
    if m and 0 < int(m.group(1)) <= len(lines):
        out += f"\n  line {m.group(1)} is: {lines[int(m.group(1)) - 1].strip()[:320]}"
    hints = []
    if re.search(r"\bfunction\b[^\n]*\)\s*(\{|do)\s*$", code, re.M):
        hints.append("a Lua function header ends after ')' with nothing after it: `function M.setup(which)` ... `end` (no '{' and no 'do')")
    if re.search(r"^\s*\}\s*$", code, re.M) and "'end' expected" in err:
        hints.append("blocks close with `end`, not '}'")
    if re.search(r"\blocal\s+\w+\s*=[^=\n]+,\s*\w+\s*=", code):
        hints.append("several locals are `local a, b, c = 0, 0, 0` (not `local a = 0, b = 0`)")
    if re.search(r"!=|&&|\|\||\+\+|\+=|\bconst\b|\blet\b", code):
        hints.append("Lua uses ~= and/or/not, x = x + 1, and local (no !=, &&, ||, ++, +=, const, let)")
    if hints:
        out += "\n  Lua is not JavaScript: " + "; ".join(hints) + "."
    return out


_CLAIM_RE = re.compile(r"\b(will now|i have|i've|i will|regenerat|generating|created|fixed|updated|re-?rigg|re-?animat)", re.I)


def _honest_reply(visible_reply: str, actions: List[Dict[str, Any]], exec_res: Dict[str, Any], user_text: str,
                  prior: Optional[Dict[str, Any]] = None) -> str:
    """Never let the reply claim work that did not happen: report failed actions and missing actions in the reply,
    and log them so the lessons file teaches the model next time."""
    results = exec_res.get("actions_executed") or []
    ok = [r for r in results if r.get("ok")]
    bad = [r for r in results if not r.get("ok")]
    notes = []
    if bad:
        notes.append("Not done: " + "; ".join(str(r.get("summary", r.get("action"))) for r in bad))
        for r in bad:
            try:
                from .ai_memory import record_ai_failure
                record_ai_failure("copilot_action", user_text, str(r.get("summary", "")), code=json.dumps(actions)[:600])
            except Exception:
                pass
    # In an agent loop the last round often only reports; earlier rounds' results count as work done.
    earlier = (prior or {}).get("actions_executed") or []
    if not actions and not results and not earlier and _CLAIM_RE.search(visible_reply or ""):
        notes.append("No studio action was sent with this reply, so nothing in the Studio changed.")
        try:
            from .ai_memory import record_ai_failure
            record_ai_failure("copilot_action", user_text, "Reply claimed work but sent no <studio_action> block")
        except Exception:
            pass
    if not visible_reply and ok:
        visible_reply = "Done! I executed the requested studio actions for you."
    if notes:
        visible_reply = (visible_reply + "\n\n" if visible_reply else "") + "\n".join("⚠ " + n for n in notes)
    return visible_reply


_DATA_URL_RE = re.compile(r"^data:image/(png|jpe?g|webp|gif);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)


def save_reference_images(images: Optional[List[str]], output_root: Path) -> List[Tuple[Path, str]]:
    """Decode and save user-uploaded reference photo data URLs under output/_references/."""
    import base64
    import time as _t
    if not images:
        return []
    ref_dir = output_root / "_references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Tuple[Path, str]] = []
    stamp = _t.strftime("%Y%m%d_%H%M%S")
    for idx, raw in enumerate(images[:4]):
        s = str(raw or "").strip()
        m = _DATA_URL_RE.match(s)
        if not m:
            continue
        ext = "jpg" if m.group(1).lower().startswith("jp") else m.group(1).lower()
        try:
            blob = base64.b64decode(m.group(2), validate=False)
            if len(blob) < 64 or len(blob) > 12 * 1024 * 1024:
                continue
            out_p = ref_dir / f"ref_{stamp}_{idx}.{ext}"
            out_p.write_bytes(blob)
            saved.append((out_p, s))
        except Exception:
            continue
    return saved


def analyze_reference_photos(saved_refs: List[Tuple[Path, str]], user_hint: str = "") -> str:
    """Ask the local multimodal AI to turn uploaded reference photo(s) into a crisp game-asset build spec."""
    if not saved_refs:
        return ""
    content: List[Dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                "Inspect the user's reference photo(s) for 3D/2D game asset creation. "
                f"User request: {user_hint or 'turn this photo into a game-ready asset'}.\n"
                "Return a concise plain-text build spec (under 140 words) listing:\n"
                "- Subject & category (model_3d / sprite_2d / prop)\n"
                "- Best archetype (e.g. heavy_pistol, pistol, rifle, car, zombie, crate)\n"
                "- Key proportions, silhouette & distinctive parts (separate moving parts vs fixed parts)\n"
                "- Exact colors, finish & materials (e.g. brushed stainless, matte black polymer, weathered wood)\n"
                "- Recommended rig preset (weapon / humanoid / zombie / vehicle / none) & animation pack (gun_pack / zombie_pack / none)"
            ),
        }
    ]
    for _, data_url in saved_refs[:2]:
        content.append({"type": "image_url", "image_url": {"url": data_url}})
    try:
        reply = chat_completion(
            system_prompt="You are a precise 3D game asset technical artist analyzing reference photos.",
            user_content=content,
            temperature=0.25,
            max_tokens=360,
            timeout=120.0,
        )
        cleaned = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE).strip()
        return cleaned[:1200]
    except Exception as exc:
        return f"(Vision analysis unavailable: {str(exc)[:120]}; rely on user description.)"


# Actions whose result the AI must read before it can carry on (test output, screenshots, file contents).
def _pinned_ws():
    from .workspaces import pinned_workspace
    return pinned_workspace()


_ENGINE_WORDS = ("engine", "lua", "scene", "port", "cf.", "smoke", "screenshot", "wgsl", "shader", "export_game", "export_web", "web export", "html5", "itch.io", "browser game",
                 "workspace", "bevy", "hud", "playable", "compile", "map maker", "level")


def engine_skill_block(messages: List[Dict[str, str]], active_tab: str) -> str:
    """The engine manual is long, so it only goes into the prompt when the conversation is about the engine."""
    recent = " ".join(str(m.get("content", "")) for m in (messages or [])[-6:]).lower()
    tab = (active_tab or "").lower()
    if not (any(w in recent for w in _ENGINE_WORDS) or "engine" in tab or "scene" in tab):
        return ""
    skills = Path(__file__).resolve().parent.parent / "skills"
    try:
        out = "\n\n" + (skills / "unified_engine.md").read_text(encoding="utf-8", errors="ignore")[:16000] + "\n"
    except Exception:
        return ""
    # Topic manuals: only the ones this conversation needs, so a small context still fits.
    for fname, words in ENGINE_TOPIC_SKILLS:
        if any(w in recent for w in words):
            try:
                out += "\n" + (skills / fname).read_text(encoding="utf-8", errors="ignore")[:6000] + "\n"
            except Exception:
                pass
    return out


ENGINE_TOPIC_SKILLS = (
    ("engine_porting.md", ("port", "three.js", "threejs", "1:1", "original game", "game.js")),
    ("engine_gameplay.md", ("controller", "third person", "third-person", "first person", "character", "walk", "jump",
                            "blend", "layer", "upper body", "volume", "music", "options", "settings", "save", "load_data")),
)


# Room for a whole Lua module inside one engine_write_lua action.
COPILOT_MAX_TOKENS = 6000
FEEDBACK_ACTIONS = {"engine_lua_smoke", "engine_screenshot", "engine_read_lua", "engine_read_scene", "engine_list_assets", "model_inspect",
                    "design_read", "playtest_check", "playtest_web", "validate_assets", "release_checklist", "workflow"}
MAX_AGENT_ROUNDS = 6  # rounds are short now that fixes are engine_edit_lua edits


def _needs_followup(exec_res: Dict[str, Any]) -> bool:
    for r in exec_res.get("actions_executed") or []:
        if r.get("action") in FEEDBACK_ACTIONS:
            return True
        if not r.get("ok"):
            return True  # any failed or rejected action: let the model correct it
    return False


_CTX_CACHE: Dict[str, int] = {}


def _server_ctx() -> int:
    """Context size from AI Settings, else asked from the server (llama.cpp /props, cached); 16384 when unknown."""
    cfg = load_ai_settings()
    try:
        fixed = int(cfg.get("context_size") or 0)
    except (TypeError, ValueError):
        fixed = 0
    if fixed > 0:  # chosen in AI Settings
        return fixed
    url = str(cfg.get("url", "")).rstrip("/")
    if url in _CTX_CACHE:
        return _CTX_CACHE[url]
    n = 16384
    try:
        import urllib.request
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        d = json.loads(op.open(f"{url}/props", timeout=3).read().decode("utf-8"))
        n = int((d.get("default_generation_settings") or {}).get("n_ctx") or d.get("n_ctx") or n)
    except Exception:
        pass
    _CTX_CACHE[url] = n
    return n


def _compact_reply(raw: str) -> str:
    """An earlier reply as it goes back into the prompt: code is already saved in files, so drop it."""
    s = re.sub(r"```[a-zA-Z]*\s*\n.*?```", "[code block saved to file - use engine_read_lua to see it]", raw or "", flags=re.DOTALL)
    s = re.sub(r'("code"\s*:\s*")((?:[^"\\]|\\.){300,})(")', r'\1[code saved to file]\3', s, flags=re.DOTALL)
    return s


def _fit_prompt(system_prompt: str, convo: str, max_tokens: int, pinned: str = "") -> Tuple[str, int]:
    """Trim the conversation so prompt + answer fit the server's context.
    Rough count: 1 token per 3 characters (safe for code and JSON).
    `pinned` is the user's current request: it always stays at the top and the rounds in between
    (old file reads, old test output) are trimmed instead. Without this a 20K-context model that
    read two files lost its task and started inventing work."""
    if load_ai_settings().get("auto_compact") is False:
        return convo, max_tokens
    ctx = _server_ctx()
    budget = ctx - max_tokens - 256
    need = (len(system_prompt) + len(convo)) // 3
    if need > budget:
        keep_chars = max(2000, (budget - len(system_prompt) // 3) * 3)
        pin = ""
        task = (pinned or "").strip()
        if task and task[:400] not in convo[-keep_chars:]:
            pin = "USER TASK (still in force - finish THIS, nothing else):\n" + task[: max(1500, keep_chars // 2)] + "\n"
        tail = convo[-max(1500, keep_chars - len(pin)):]
        convo = pin + "[earlier rounds trimmed: re-read a file with engine_read_lua if you need it again]\n" + tail
        need = (len(system_prompt) + len(convo)) // 3
    max_tokens = max(800, min(max_tokens, ctx - need - 256))
    return convo, max_tokens


def _auto_smoke(exec_res: Dict[str, Any], **kw: Any) -> Dict[str, Any]:
    """When the AI saved Lua but did not test it, run the smoke test for it, so the
    write -> test -> fix loop never gets skipped."""
    acts = exec_res.get("actions_executed") or []
    wrote = any(r.get("action") in ("engine_write_lua", "engine_edit_lua") and r.get("ok") for r in acts)
    tested = any(r.get("action") == "engine_lua_smoke" for r in acts)
    if not wrote or tested:
        return exec_res
    try:
        from . import engine_bridge
        scene = engine_bridge.guess_main_scene()
    except Exception:
        scene = None
    if not scene:
        return exec_res
    extra = execute_studio_actions(actions=[{"action": "engine_lua_smoke", "scene_name": scene, "frames": 90}], **kw)
    for r in extra.get("actions_executed") or []:
        r["summary"] = ("(auto-run after your Lua write, 90 frames, NO keys pressed: send engine_lua_smoke with presses "
                        "to test input) " + str(r.get("summary", "")))
    merged = dict(exec_res)
    merged["actions_executed"] = list(acts) + list(extra.get("actions_executed") or [])
    return merged


def _results_message(exec_res: Dict[str, Any]) -> str:
    lines = ["STUDIO RESULTS (from the actions you just sent):"]
    for r in exec_res.get("actions_executed") or []:
        # File reads must arrive whole, or the model cannot copy exact text for engine_edit_lua.
        cap = 14000 if r.get("action") in ("engine_read_lua", "engine_read_scene") else 3000
        lines.append(f"- {r.get('action')}: {'OK' if r.get('ok') else 'FAILED'} - {str(r.get('summary', ''))[:cap]}")
    lines.append("If anything failed or the test shows errors, send corrected actions now. "
                 "If everything passed, say what is done and what comes next (no actions needed).")
    if any(not r.get("ok") for r in exec_res.get("actions_executed") or []):
        try:
            from .studio_kit import recovery_text
            lines.append("\n" + recovery_text())
        except Exception:
            pass
    return "\n".join(lines)


def _kit_block(messages: List[Dict[str, str]], active_tab: str) -> str:
    """Studio kit for this conversation (persona, genre sheet, rules, workflow, pillars, checkpoint); smaller when the
    engine manual is already in the prompt."""
    try:
        from .studio_kit import kit_block
        return kit_block(messages, active_tab, budget=3500 if engine_skill_block(messages, active_tab) else 6000)
    except Exception:
        return ""


def _review_and_checkpoint(user_text: str, total: Dict[str, Any], reply: str) -> Optional[Dict[str, Any]]:
    """Review gate (APPROVE / CONCERNS / REJECT) on this turn's work, then the session checkpoint file."""
    try:
        from . import studio_kit
    except Exception:
        return None
    acts = total.get("actions_executed") or []
    verdict = None
    try:
        verdict = studio_kit.run_review_gate(user_text, acts, reply)
    except Exception as exc:
        verdict = {"gate": "error", "verdict": "SKIPPED", "text": f"review gate failed: {exc}"[:300]}
    try:
        studio_kit.write_checkpoint(user_text, acts, verdict if verdict and verdict.get("verdict") != "SKIPPED" else None)
    except Exception:
        pass
    return verdict


def _gate_note(verdict: Optional[Dict[str, Any]]) -> str:
    if not verdict:
        return ""
    body = re.sub(r"^\s*\**(APPROVE|CONCERNS|REJECT)\**[:. \t-]*\n?", "", verdict.get("text") or "")
    return f"\n\n**Review gate ({verdict['gate']}): {verdict['verdict']}**\n{body}"


def _merge_exec(total: Dict[str, Any], new: Dict[str, Any]) -> None:
    total.setdefault("actions_executed", []).extend(new.get("actions_executed") or [])
    for k, v in new.items():
        if k == "actions_executed":
            continue
        if k == "updated_assets":
            total.setdefault(k, []).extend(v or [])
        elif v is not None:
            total[k] = v


def copilot_chat(
    messages: List[Dict[str, str]],
    current_asset_id: Optional[str] = None,
    active_tab: str = "generate",
    project_id: str = "default",
    output_root: Optional[Path] = None,
    images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Chat with the locally running AI (whichever model is configured) with full Studio control."""
    from .pipeline import get_output_dir
    output_root = Path(output_root) if output_root is not None else get_output_dir()
    _set_copilot_status(True, "preparing", "Loading Studio context & manual...")
    try:
        user_text = _last_user_text(messages)
        saved_refs = save_reference_images(images, output_root)
        photo_spec = ""
        if saved_refs:
            _set_copilot_status(True, "thinking", f"Analyzing {len(saved_refs)} reference photo(s)...")
            photo_spec = analyze_reference_photos(saved_refs, user_hint=user_text)

        howto_text, howto_path = load_ai_howto()
        # Keep local llama-server chat prefill fast (~1.8k tokens) by capping to the core manual + studio actions
        cfg = load_ai_settings()
        if "127.0.0.1" in str(cfg.get("url", "")) or "localhost" in str(cfg.get("url", "")):
            # Engine work gets the 13K engine skill; the general how-to would crowd a 20K context out of room for file reads.
            howto_for_prompt = howto_text[:1200] if engine_skill_block(messages, active_tab) else howto_text[:6500]
        else:
            howto_for_prompt = howto_text

        recent = list_generated_assets(output_root=output_root, project_id=project_id)[:10]
        recent_summary = [
            {"id": a["id"], "slug": a["spec"]["filename_slug"], "category": a["spec"]["category"], "rigged": bool(a.get("rig")), "anims": len(a.get("animations", []))}
            for a in recent
        ]
        state_ctx = {
            "active_tab": active_tab,
            "project_id": project_id,
            "selected_asset_id": current_asset_id,
            "blender_available": blender_status().get("available", False),
            "recent_assets": recent_summary,
            "reference_photos": [p.name for p, _ in saved_refs],
        }
        photo_block = (
            f"\n\n## REFERENCE PHOTO BUILD SPEC (FROM USER'S UPLOADED PHOTO)\n{photo_spec}\n"
            "Use EVERY color, material, and part detail from this photo spec in your `generate_asset` prompt!\n"
        ) if photo_spec else ""

        system_prompt = (
            f"{COPILOT_ACTION_GUIDE}\n{copilot_lessons()}{studio_gui_block(messages)}{howto_for_prompt}{engine_skill_block(messages, active_tab)}{_kit_block(messages, active_tab)}{photo_block}\n\n"
            f"## LIVE STUDIO STATE\n```json\n{json.dumps(state_ctx, indent=2)}\n```\n"
            "Respond directly and concisely to the user. If they ask you to create, rig, animate, export, or change anything in the Studio, "
            "emit `<studio_action>{...}</studio_action>` blocks so the Studio executes them immediately!"
        )

        # Flatten recent conversation turns cleanly
        history_lines = []
        for m in messages[-12:]:
            role = m.get("role", "user").upper()
            history_lines.append(f"{role}: {m.get('content', '')}")
        user_turn = "\n".join(history_lines)

        _set_copilot_status(True, "thinking", f"Sending prompt to {cfg.get('model', 'local AI')}...")
        user_turn, first_tokens = _fit_prompt(system_prompt, user_turn, COPILOT_MAX_TOKENS)
        raw_reply = chat_completion(
            system_prompt=system_prompt,
            user_content=user_turn,
            temperature=0.35,
            max_tokens=first_tokens,
            timeout=300.0,
        )
        visible_reply, actions = parse_studio_actions(raw_reply)
        if actions:
            _set_copilot_status(True, "executing", f"Running {len(actions)} Studio action(s)...", 0, len(actions))
        exec_res = execute_studio_actions(
            actions=actions,
            current_asset_id=current_asset_id,
            project_id=project_id,
            output_root=output_root,
            user_text=user_text,
            reference_image_path=saved_refs[0][0] if saved_refs else None,
        )
        exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
        visible_reply = _honest_reply(visible_reply, actions, exec_res, user_text)
        # Agent rounds: feed test output / screenshots back so the AI can fix things in the same turn.
        total = dict(exec_res)
        total["actions_executed"] = list(exec_res.get("actions_executed") or [])
        replies = [visible_reply]
        raws = [raw_reply]
        convo = user_turn
        rounds = 0
        while _needs_followup(exec_res) and rounds < MAX_AGENT_ROUNDS:
            rounds += 1
            convo += f"\nASSISTANT: {_compact_reply(raw_reply)}\nUSER: {_results_message(exec_res)}"
            convo, round_tokens = _fit_prompt(system_prompt, convo, COPILOT_MAX_TOKENS, pinned=user_text)
            _set_copilot_status(True, "thinking", f"Reading results (round {rounds})...")
            raw_reply = chat_completion(system_prompt=system_prompt, user_content=convo, temperature=0.3,
                                        max_tokens=round_tokens, timeout=300.0)
            vr, actions = parse_studio_actions(raw_reply)
            exec_res = execute_studio_actions(actions=actions, current_asset_id=current_asset_id, project_id=project_id,
                                              output_root=output_root, user_text=user_text)
            exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
            replies.append(_honest_reply(vr, actions, exec_res, user_text, prior=total))
            raws.append(raw_reply)
            _merge_exec(total, exec_res)
        verdict = _review_and_checkpoint(user_text, total, "\n\n".join(r for r in replies if r))
        if verdict and verdict.get("verdict") == "REJECT" and rounds < MAX_AGENT_ROUNDS:
            _set_copilot_status(True, "thinking", "Fixing what the review gate rejected...")
            convo += (f"\nASSISTANT: {_compact_reply(raw_reply)}\nUSER: REVIEW GATE ({verdict['gate']}) said REJECT:\n{verdict['text']}\n"
                      "Fix these points now with actions (one fix round), then test.")
            convo, round_tokens = _fit_prompt(system_prompt, convo, COPILOT_MAX_TOKENS, pinned=user_text)
            raw_reply = chat_completion(system_prompt=system_prompt, user_content=convo, temperature=0.3,
                                        max_tokens=round_tokens, timeout=300.0)
            vr, actions = parse_studio_actions(raw_reply)
            exec_res = execute_studio_actions(actions=actions, current_asset_id=current_asset_id, project_id=project_id,
                                              output_root=output_root, user_text=user_text)
            exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
            replies.append(_gate_note(verdict))
            replies.append(_honest_reply(vr, actions, exec_res, user_text, prior=total))
            raws.append(raw_reply)
            _merge_exec(total, exec_res)
            verdict = _review_and_checkpoint(user_text, total, "\n\n".join(r for r in replies if r))
        replies.append(_gate_note(verdict))
        exec_res = total
        visible_reply = "\n\n".join(r for r in replies if r)

        return {
            "review_gate": verdict,
            "reply": visible_reply,
            "howto_loaded": {"path": howto_path, "chars": len(howto_text)},
            "reference_photos": [p.name for p, _ in saved_refs],
            "photo_spec": photo_spec,
            "raw_replies": raws,
            **exec_res,
        }
    finally:
        _set_copilot_status(False, "idle", "")


def copilot_chat_stream(
    messages: List[Dict[str, str]],
    current_asset_id: Optional[str] = None,
    active_tab: str = "generate",
    project_id: str = "default",
    output_root: Optional[Path] = None,
    images: Optional[List[str]] = None,
):
    """#3 Live SSE streaming generator for AI Copilot — yields {'type': 'delta'|'status'|'done'|'error', ...}."""
    from .pipeline import get_output_dir
    output_root = Path(output_root) if output_root is not None else get_output_dir()
    _set_copilot_status(True, "preparing", "Loading Studio context & manual...")
    yield {"type": "status", "stage": "preparing", "detail": "Loading Studio context & manual..."}
    try:
        user_text = _last_user_text(messages)
        saved_refs = save_reference_images(images, output_root)
        photo_spec = ""
        if saved_refs:
            _set_copilot_status(True, "thinking", f"Analyzing {len(saved_refs)} reference photo(s)...")
            yield {"type": "status", "stage": "thinking", "detail": f"Analyzing {len(saved_refs)} reference photo(s)..."}
            photo_spec = analyze_reference_photos(saved_refs, user_hint=user_text)

        howto_text, howto_path = load_ai_howto()
        cfg = load_ai_settings()
        howto_for_prompt = ((howto_text[:1200] if engine_skill_block(messages, active_tab) else howto_text[:6500])
                            if ("127.0.0.1" in str(cfg.get("url", "")) or "localhost" in str(cfg.get("url", ""))) else howto_text)
        recent = list_generated_assets(output_root=output_root, project_id=project_id)[:10]
        state_ctx = {
            "active_tab": active_tab,
            "project_id": project_id,
            "selected_asset_id": current_asset_id,
            "blender_available": blender_status().get("available", False),
            "recent_assets": [
                {"id": a["id"], "slug": a["spec"]["filename_slug"], "category": a["spec"]["category"], "rigged": bool(a.get("rig")), "anims": len(a.get("animations", []))}
                for a in recent
            ],
            "reference_photos": [p.name for p, _ in saved_refs],
        }
        photo_block = (
            f"\n\n## REFERENCE PHOTO BUILD SPEC (FROM USER'S UPLOADED PHOTO)\n{photo_spec}\n"
            "Use EVERY color, material, and part detail from this photo spec in your `generate_asset` prompt!\n"
        ) if photo_spec else ""

        system_prompt = (
            f"{COPILOT_ACTION_GUIDE}\n{copilot_lessons()}{studio_gui_block(messages)}{howto_for_prompt}{engine_skill_block(messages, active_tab)}{_kit_block(messages, active_tab)}{photo_block}\n\n"
            f"## LIVE STUDIO STATE\n```json\n{json.dumps(state_ctx, indent=2)}\n```\n"
            "Respond directly and concisely to the user. If they ask you to create, rig, animate, export, or change anything in the Studio, "
            "emit `<studio_action>{...}</studio_action>` blocks so the Studio executes them immediately!"
        )
        user_turn = "\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages[-12:])
        _set_copilot_status(True, "thinking", f"Streaming from {cfg.get('model', 'local AI')}...")
        yield {"type": "status", "stage": "thinking", "detail": f"Streaming from {cfg.get('model', 'local AI')}..."}

        full_raw = []
        user_turn, first_tokens = _fit_prompt(system_prompt, user_turn, COPILOT_MAX_TOKENS)
        for tok in chat_completion_stream(system_prompt=system_prompt, user_content=user_turn, temperature=0.35, max_tokens=first_tokens, timeout=300.0):
            full_raw.append(tok)
            yield {"type": "delta", "token": tok}

        raw_reply = "".join(full_raw)
        visible_reply, actions = parse_studio_actions(raw_reply)
        if actions:
            _set_copilot_status(True, "executing", f"Running {len(actions)} Studio action(s)...", 0, len(actions))
            yield {"type": "status", "stage": "executing", "detail": f"Running {len(actions)} Studio action(s)..."}
        exec_res = execute_studio_actions(actions=actions, current_asset_id=current_asset_id, project_id=project_id,
                                          output_root=output_root, user_text=user_text,
                                          reference_image_path=saved_refs[0][0] if saved_refs else None)
        exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
        visible_reply = _honest_reply(visible_reply, actions, exec_res, user_text)
        total = dict(exec_res)
        total["actions_executed"] = list(exec_res.get("actions_executed") or [])
        replies = [visible_reply]
        raws = [raw_reply]
        convo = user_turn
        rounds = 0
        while _needs_followup(exec_res) and rounds < MAX_AGENT_ROUNDS:
            rounds += 1
            convo += f"\nASSISTANT: {_compact_reply(raw_reply)}\nUSER: {_results_message(exec_res)}"
            convo, round_tokens = _fit_prompt(system_prompt, convo, COPILOT_MAX_TOKENS, pinned=user_text)
            yield {"type": "status", "stage": "thinking", "detail": f"Reading results (round {rounds})..."}
            yield {"type": "delta", "token": f"\n\n--- results round {rounds} ---\n"}
            parts = []
            for tok in chat_completion_stream(system_prompt=system_prompt, user_content=convo, temperature=0.3,
                                              max_tokens=round_tokens, timeout=300.0):
                parts.append(tok)
                yield {"type": "delta", "token": tok}
            raw_reply = "".join(parts)
            vr, actions = parse_studio_actions(raw_reply)
            if actions:
                yield {"type": "status", "stage": "executing", "detail": f"Running {len(actions)} Studio action(s)..."}
            exec_res = execute_studio_actions(actions=actions, current_asset_id=current_asset_id, project_id=project_id,
                                              output_root=output_root, user_text=user_text)
            exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
            replies.append(_honest_reply(vr, actions, exec_res, user_text, prior=total))
            raws.append(raw_reply)
            _merge_exec(total, exec_res)
        yield {"type": "status", "stage": "thinking", "detail": "Review gate: checking the work..."}
        verdict = _review_and_checkpoint(user_text, total, "\n\n".join(r for r in replies if r))
        if verdict and verdict.get("verdict") == "REJECT" and rounds < MAX_AGENT_ROUNDS:
            yield {"type": "delta", "token": _gate_note(verdict) + "\n\n--- fixing what the review rejected ---\n"}
            replies.append(_gate_note(verdict))
            convo += (f"\nASSISTANT: {_compact_reply(raw_reply)}\nUSER: REVIEW GATE ({verdict['gate']}) said REJECT:\n{verdict['text']}\n"
                      "Fix these points now with actions (one fix round), then test.")
            convo, round_tokens = _fit_prompt(system_prompt, convo, COPILOT_MAX_TOKENS, pinned=user_text)
            parts = []
            for tok in chat_completion_stream(system_prompt=system_prompt, user_content=convo, temperature=0.3,
                                              max_tokens=round_tokens, timeout=300.0):
                parts.append(tok)
                yield {"type": "delta", "token": tok}
            raw_reply = "".join(parts)
            vr, actions = parse_studio_actions(raw_reply)
            exec_res = execute_studio_actions(actions=actions, current_asset_id=current_asset_id, project_id=project_id,
                                              output_root=output_root, user_text=user_text)
            exec_res = _auto_smoke(exec_res, current_asset_id=current_asset_id, project_id=project_id, output_root=output_root, user_text=user_text)
            replies.append(_honest_reply(vr, actions, exec_res, user_text, prior=total))
            raws.append(raw_reply)
            _merge_exec(total, exec_res)
            verdict = _review_and_checkpoint(user_text, total, "\n\n".join(r for r in replies if r))
        if verdict:
            yield {"type": "delta", "token": _gate_note(verdict)}
        replies.append(_gate_note(verdict))
        exec_res = total
        visible_reply = "\n\n".join(r for r in replies if r)
        yield {"type": "done", "review_gate": verdict, "reply": visible_reply, "howto_loaded": {"path": howto_path, "chars": len(howto_text)},
               "reference_photos": [p.name for p, _ in saved_refs], "photo_spec": photo_spec, **exec_res}
    except Exception as exc:
        yield {"type": "error", "detail": str(exc)}
    finally:
        _set_copilot_status(False, "idle", "")
