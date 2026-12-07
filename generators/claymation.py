"""Manual Claymation / Stop-Motion Frame-by-Frame Animation Mode with AI Assistance + State Machine (#9)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from .anim_tools import apply_easing
from .local_ai import _extract_json_block, chat_completion, check_tiel_status


def _lerp_vec(a: List[float], b: List[float], u: float) -> List[float]:
    return [round(a[i] + (b[i] - a[i]) * u, 3) for i in range(3)]


def fill_claymation_inbetweens(
    anim_data: Dict[str, Any],
    bones: List[Dict[str, Any]],
    easing: str = "ease_in_out",
    use_ai: bool = False,
    ai_instruction: str = "",
) -> Dict[str, Any]:
    """Generate smooth or stepped claymation in-between frames from sparse user-stamped keyframes.

    If `use_ai=True` and the local AI is online, asks the AI to add organic secondary motion
    (head/spine follow-through, anticipation, settle); falls back cleanly to physics-aware interpolation.
    """
    dur = max(0.2, float(anim_data.get("duration", 1.0)))
    fps = max(4, min(30, int(anim_data.get("fps", 12))))
    tracks = anim_data.get("tracks", {})

    if use_ai and check_tiel_status().get("online"):
        try:
            sys_p = (
                "You are a stop-motion claymation animator assisting a user. "
                "Given their sparse hand-posed keyframes, output ONLY compact JSON with the exact same schema "
                "adding natural in-between keyframes and subtle secondary motion (spine/head follow-through). "
                "Keep the user's exact stamped keyframes intact."
            )
            usr_p = (
                f"Instruction: {ai_instruction or 'Fill smooth claymation in-betweens with subtle secondary follow-through'}\n"
                f"Duration: {dur}s, FPS: {fps}\n"
                f"Current tracks: {json.dumps(tracks)}\n"
                "Return ONLY compact single-line JSON: {\"tracks\": {...}}"
            )
            reply = chat_completion(sys_p, usr_p, temperature=0.25, max_tokens=1200)
            parsed = _extract_json_block(reply)
            if isinstance(parsed, dict) and isinstance(parsed.get("tracks"), dict) and parsed["tracks"]:
                out = dict(anim_data)
                out["tracks"] = parsed["tracks"]
                out["ai_assisted"] = True
                out["easing"] = easing
                return out
        except Exception:
            pass

    # Deterministic physics-aware in-between interpolation + subtle overshoot/settle
    n_steps = max(4, min(24, int(round(dur * fps))))
    new_tracks: Dict[str, List[Dict[str, Any]]] = {}
    for bname, kfs in tracks.items():
        if not kfs:
            continue
        sk = sorted(kfs, key=lambda k: float(k.get("t", 0.0)))
        if len(sk) == 1:
            new_tracks[bname] = sk
            continue
        sampled: List[Dict[str, Any]] = []
        for fi in range(n_steps + 1):
            t_cur = round((fi / n_steps) * dur, 3)
            # Find surrounding stamped keyframes
            a, b = sk[0], sk[-1]
            for j in range(len(sk) - 1):
                if float(sk[j].get("t", 0.0)) <= t_cur <= float(sk[j + 1].get("t", 0.0)):
                    a, b = sk[j], sk[j + 1]
                    break
            ta, tb = float(a.get("t", 0.0)), float(b.get("t", 0.0))
            raw_u = 0.0 if abs(tb - ta) < 1e-5 else (t_cur - ta) / (tb - ta)
            if easing == "stepped_claymation":
                u = math.floor(raw_u * 3.0) / 3.0 if raw_u < 0.99 else 1.0
            else:
                u = apply_easing(raw_u, easing)
            ra = list(a.get("rot", [0, 0, 0]))[:3]
            rb = list(b.get("rot", [0, 0, 0]))[:3]
            pa = list(a.get("pos", [0, 0, 0]))[:3]
            pb = list(b.get("pos", [0, 0, 0]))[:3]
            while len(ra) < 3: ra.append(0.0)
            while len(rb) < 3: rb.append(0.0)
            while len(pa) < 3: pa.append(0.0)
            while len(pb) < 3: pb.append(0.0)
            sampled.append({"t": t_cur, "rot": _lerp_vec(ra, rb, u), "pos": _lerp_vec(pa, pb, u)})
        new_tracks[bname] = sampled

    out = dict(anim_data)
    out["tracks"] = new_tracks
    out["easing"] = easing
    out["ai_assisted"] = False
    return out


def suggest_next_claymation_pose(
    instruction: str,
    bones: List[Dict[str, Any]],
    current_t: float,
    use_ai: bool = True,
    current_pose: Optional[Dict[str, Any]] = None,
    clip_prompt: str = "",
) -> Dict[str, Dict[str, List[float]]]:
    """AI-assisted single-frame pose generator / refiner (`{bone: {rot, pos}}`)."""
    names = [b["name"] for b in bones]
    if use_ai and check_tiel_status().get("online"):
        try:
            if current_pose:
                sys_p = (
                    "You are a precision 3D/2D frame-by-frame animation refiner. Given the current frame's bone poses "
                    "and the user's refinement instruction, return ONLY a compact JSON dict mapping bone names to their "
                    "UPDATED {\"rot\": [rx,ry,rz], \"pos\": [dx,dy,dz]} in degrees/meters for this single frame. "
                    "Keep unmentioned bones close to their current pose so the motion stays coherent."
                )
                usr_p = (
                    f"Clip: {clip_prompt}\nBones: {json.dumps(names)}\nFrame time: {current_t}s\n"
                    f"Current pose at this frame: {json.dumps(current_pose)}\n"
                    f"User frame refinement prompt: {instruction}\nReturn ONLY compact JSON."
                )
            else:
                sys_p = (
                    "You are a 3D stop-motion pose assistant. Return ONLY a compact JSON dict mapping bone names "
                    "to {\"rot\": [rx,ry,rz], \"pos\": [dx,dy,dz]} in degrees/meters for the requested single-frame pose."
                )
                usr_p = f"Bones: {json.dumps(names)}\nFrame time: {current_t}s\nPose request: {instruction}\nReturn ONLY compact JSON."
            reply = chat_completion(sys_p, usr_p, temperature=0.25, max_tokens=700, json_mode=False)
            parsed = _extract_json_block(reply)
            if isinstance(parsed, dict) and any(k in names for k in parsed.keys()):
                return {k: v for k, v in parsed.items() if k in names and isinstance(v, dict)}
        except Exception:
            pass

    # Deterministic fallback pose refinement (relative to current_pose if provided)
    text = instruction.lower()
    pose: Dict[str, Dict[str, List[float]]] = {
        k: {"rot": list(v.get("rot", [0, 0, 0])), "pos": list(v.get("pos", [0, 0, 0]))}
        for k, v in (current_pose or {}).items() if k in names and isinstance(v, dict)
    }

    def _bump(bname: str, dr: List[float], dp: Optional[List[float]] = None) -> None:
        if bname not in names:
            return
        cur = pose.get(bname, {"rot": [0.0, 0.0, 0.0], "pos": [0.0, 0.0, 0.0]})
        pose[bname] = {
            "rot": [round(cur["rot"][i] + dr[i], 2) for i in range(3)],
            "pos": [round(cur["pos"][i] + (dp[i] if dp else 0.0), 4) for i in range(3)],
        }

    if any(k in text for k in ("pump", "cock", "rack", "reload")):
        _bump("pump", [0, 0, 0], [0, 0, 0.12])
        _bump("root", [10, -6, 18], [0, 0.01, 0.02])
    elif any(k in text for k in ("shoot", "fire", "recoil")):
        _bump("root", [16, 0, 0], [0, 0.02, 0.08])
        _bump("trigger", [-25, 0, 0])
    elif any(k in text for k in ("kick", "leg", "knee")):
        side = "l" if "left" in text else "r"
        _bump(f"leg_{side}", [-65, 0, 0])
        _bump(f"shin_{side}", [35, 0, 0])
        _bump("spine", [-12, 0, 0])
    elif any(k in text for k in ("jump", "higher", "leap", "air")):
        _bump("root", [0, 0, 0], [0, 0.28, 0])
        _bump("leg_l", [-35, 0, 0])
        _bump("leg_r", [-35, 0, 0])
        _bump("arm_l", [-45, 0, 20])
        _bump("arm_r", [-45, 0, -20])
    elif any(k in text for k in ("crouch", "duck", "lower", "squat", "land")):
        _bump("root", [10, 0, 0], [0, -0.20, 0])
        _bump("leg_l", [-40, 0, 0])
        _bump("shin_l", [55, 0, 0])
        _bump("leg_r", [-40, 0, 0])
        _bump("shin_r", [55, 0, 0])
    elif any(k in text for k in ("punch", "slash", "attack", "raise", "arm", "swing")):
        side = "l" if "left" in text else "r"
        _bump(f"arm_{side}", [-75, 0, -20 if side == "r" else 20])
        _bump("spine", [10, 18 if side == "r" else -18, 0])
    elif any(k in text for k in ("head", "look", "turn")):
        yaw = 28 if "left" in text else (-28 if "right" in text else 0)
        pitch = -20 if "up" in text else (20 if "down" in text else 0)
        _bump("head", [pitch, yaw, 0])
    elif any(k in text for k in ("drift", "steer")):
        _bump("wheel_fl", [-45, 24, 0])
        _bump("wheel_fr", [-45, 24, 0])
        _bump("root", [0, 10, 5], [0, 0.02, 0])
    else:
        _bump("spine", [8, 0, 0])
        _bump("root", [0, 0, 4], [0, 0.03, 0])
        _bump("head", [5, -8, 0])
    return pose


def build_state_machine_json(manifest: Dict[str, Any], out_dir: Path) -> str:
    """#9 Export an engine-ready Animation State Machine JSON connecting all clips on an asset."""
    slug = manifest["spec"]["filename_slug"]
    clips = [a.get("name", "anim") for a in manifest.get("animations", [])]
    if not clips:
        clips = ["idle"]
    entry = next((c for c in clips if "idle" in c.lower()), clips[0])
    transitions = []
    for c in clips:
        if c != entry:
            transitions.append({"from": entry, "to": c, "condition": f"trigger_{c}", "blend_sec": 0.15})
            transitions.append({"from": c, "to": entry, "condition": "on_complete", "blend_sec": 0.18})
    sm = {
        "format": "codeforge-statemachine-v1",
        "asset": slug,
        "entry_state": entry,
        "states": [{"name": c, "clip": c, "loop": ("idle" in c or "walk" in c or "run" in c or "drive" in c)} for c in clips],
        "transitions": transitions,
    }
    p = out_dir / f"{slug}_state_machine.json"
    p.write_text(json.dumps(sm, indent=2), encoding="utf-8")
    return p.name
