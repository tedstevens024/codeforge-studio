"""Studio kit: design documents, genre sheets, coding rules, personas, review gates, workflows, asset provenance and
validation, release checklists, the itch.io zip and the one-shot playtest check.

Content lives in skills/studio_kit/ (see its README for what came from claude-code-game-studios, MIT licence).
Per-workspace data lives in <workspace>/design/: the filled-in documents (*.md), kit settings (_kit.json) and the
asset provenance record (provenance.json).
"""
from __future__ import annotations

import hashlib
import http.server
import json
import re
import shutil
import socketserver
import struct
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
KIT_DIR = BASE_DIR / "skills" / "studio_kit"
TEMPLATES_DIR = KIT_DIR / "templates"

KIT_DEFAULTS = {"genre": "auto", "persona": "auto", "review_gate": True}

# Templates the Design tab groups and shows first.
DESIGN_TEMPLATES = ["game-concept", "game-pillars", "game-brief", "game-design-document", "difficulty-curve",
                    "economy-model", "faction-design", "hud-design", "accessibility-requirements", "art-bible",
                    "sound-bible", "level-design-document", "player-journey", "narrative-character-sheet"]
QA_TEMPLATES = ["playtest-report", "bug-report", "test-plan", "soak-test-protocol", "prototype-report",
                "vertical-slice-report", "post-mortem", "session-state"]
RELEASE_TEMPLATES = ["release-checklist-template", "launch-checklist", "certification-itch", "certification-steam",
                     "certification-console", "certification-none", "patch-notes", "release-notes", "changelog-template"]

_SAFE = re.compile(r"[^a-z0-9_\-]")


def _safe(name: str) -> str:
    n = _SAFE.sub("", (name or "").strip().lower().replace(" ", "-").removesuffix(".md"))
    if not n:
        raise ValueError("A document name is required")
    return n


def _workspace_root() -> Path:
    from .workspaces import get_workspace_paths
    return get_workspace_paths()["root"]


def design_dir() -> Path:
    d = _workspace_root() / "design"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# Kit settings (per workspace)
# ---------------------------------------------------------------------------

def load_kit_settings() -> Dict[str, Any]:
    p = _workspace_root() / "design" / "_kit.json"
    data = dict(KIT_DEFAULTS)
    if p.exists():
        try:
            data.update(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return data


def save_kit_settings(genre: Optional[str] = None, persona: Optional[str] = None,
                      review_gate: Optional[bool] = None) -> Dict[str, Any]:
    data = load_kit_settings()
    if genre is not None:
        if genre != "auto" and genre not in list_genres():
            raise ValueError(f"Unknown genre: {genre}")
        data["genre"] = genre
    if persona is not None:
        if persona != "auto" and persona not in list_personas():
            raise ValueError(f"Unknown persona: {persona}")
        data["persona"] = persona
    if review_gate is not None:
        data["review_gate"] = bool(review_gate)
    (design_dir() / "_kit.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


# ---------------------------------------------------------------------------
# Design documents
# ---------------------------------------------------------------------------

def list_templates() -> Dict[str, List[str]]:
    have = {p.stem for p in TEMPLATES_DIR.glob("*.md")}
    groups = {"design": [t for t in DESIGN_TEMPLATES if t in have], "qa": [t for t in QA_TEMPLATES if t in have],
              "release": [t for t in RELEASE_TEMPLATES if t in have]}
    listed = set(sum(groups.values(), []))
    groups["other"] = sorted(have - listed)
    return groups


def list_docs() -> List[Dict[str, Any]]:
    out = []
    for p in sorted(design_dir().glob("*.md")):
        out.append({"name": p.stem, "chars": p.stat().st_size, "modified": int(p.stat().st_mtime)})
    return out


def read_template(name: str) -> str:
    p = TEMPLATES_DIR / f"{_safe(name)}.md"
    if not p.exists():
        raise FileNotFoundError(f"No template named {name}")
    return p.read_text(encoding="utf-8", errors="ignore")


def read_doc(name: str) -> Dict[str, Any]:
    n = _safe(name)
    p = design_dir() / f"{n}.md"
    if p.exists():
        return {"name": n, "exists": True, "content": p.read_text(encoding="utf-8", errors="ignore")}
    tpl = TEMPLATES_DIR / f"{n}.md"
    return {"name": n, "exists": False, "content": tpl.read_text(encoding="utf-8", errors="ignore") if tpl.exists() else ""}


def write_doc(name: str, content: str) -> Dict[str, Any]:
    n = _safe(name)
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Document content is empty")
    p = design_dir() / f"{n}.md"
    p.write_text(content.replace("\r\n", "\n"), encoding="utf-8")
    return {"name": n, "path": str(p), "chars": len(content)}


def ai_fill_doc(name: str, brief: str = "") -> Dict[str, Any]:
    """The local AI fills a template from the other design docs and the user's brief, and saves it."""
    from .local_ai import chat_completion
    n = _safe(name)
    tpl = read_doc(n)["content"] or read_template(n)
    context = []
    for d in ("game-concept", "game-pillars", "game-brief"):
        if d != n and (design_dir() / f"{d}.md").exists():
            context.append(f"## {d}\n" + (design_dir() / f"{d}.md").read_text(encoding="utf-8", errors="ignore")[:2500])
    genre = load_kit_settings().get("genre")
    if genre and genre != "auto":
        context.append(f"## genre sheet ({genre})\n" + genre_sheet(genre)[:2500])
    reply = chat_completion(
        system_prompt="You are a game designer filling in a design document for a small game made in CodeForge "
                      "(Rust/Bevy engine, Luau gameplay scripts, WGSL shaders). Keep the template's headings, replace "
                      "every placeholder with concrete, short content, give numbers where the template asks, and drop "
                      "sections about big-studio process (approvals by named roles, sprints). Output only the markdown.",
        user_content=(f"User's brief: {brief or '(none: use the other documents)'}\n\n" + "\n\n".join(context) +
                      f"\n\n## TEMPLATE TO FILL ({n})\n{tpl[:9000]}"),
        temperature=0.4, max_tokens=3000, timeout=300.0)
    text = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE).strip()
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text).strip()
    if not text:
        raise RuntimeError("The AI returned an empty document")
    return write_doc(n, text)


# ---------------------------------------------------------------------------
# Genre sheets, rules, personas, workflows
# ---------------------------------------------------------------------------

def _words_line(text: str) -> List[str]:
    m = re.match(r"<!--\s*words:(.*?)-->", text)
    return m.group(1).split() if m else []


def _strip_words(text: str) -> str:
    return re.sub(r"^<!--\s*words:.*?-->\s*", "", text)


def list_genres() -> List[str]:
    return sorted(p.stem for p in (KIT_DIR / "genres").glob("*.md"))


def _genre_index() -> Dict[str, str]:
    """genre -> 'is' + 'matches' text, from _chipsets.yaml."""
    p = KIT_DIR / "genres" / "_chipsets.yaml"
    out: Dict[str, str] = {}
    if not p.exists():
        return out
    cur = None
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^  ([a-z0-9\-]+):\s*$", line)
        if m:
            cur = m.group(1)
            out[cur] = cur.replace("-", " ")
            continue
        m = re.match(r"^    (is|matches):\s*(.*)$", line)
        if m and cur:
            out[cur] += " " + m.group(2)
    return out


_GENRE_ALIASES = {"fps": "first-person-shooter", "shooter": "first-person-shooter", "zombies": "survival-horror",
                  "zombie": "survival-horror", "rts": "real-time-strategy", "jrpg": "turn-based-jrpg",
                  "roguelike": "traditional-roguelike", "roguelite": "action-roguelite", "td": "tower-defense",
                  "moba": "moba", "platformer": "platformer", "racing": "racing", "horror": "survival-horror"}


def detect_genre(text: str) -> Optional[str]:
    t = " " + re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()) + " "
    for alias, g in _GENRE_ALIASES.items():
        if f" {alias} " in t:
            return g
    best, score = None, 0
    for g, desc in _genre_index().items():
        name = g.replace("-", " ")
        s = 3 if f" {name} " in t else 0
        s += sum(1 for w in name.split() if len(w) >= 4 and f" {w} " in t)
        s += sum(1 for w in set(re.findall(r"[a-z]{5,}", desc.lower())) if f" {w} " in t)
        if s > score:
            best, score = g, s
    return best if score >= 2 else None


def genre_sheet(genre: str) -> str:
    p = KIT_DIR / "genres" / f"{_safe(genre)}.md"
    return p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""


def _matching(folder: str, text: str, limit: int) -> List[Tuple[str, str]]:
    t = " " + re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()) + " "
    hits = []
    for p in sorted((KIT_DIR / folder).glob("*.md")):
        body = p.read_text(encoding="utf-8", errors="ignore")
        score = sum(1 for w in _words_line(body) if f" {w} " in t)
        if score:
            hits.append((score, p.stem, _strip_words(body).strip()))
    hits.sort(key=lambda h: -h[0])
    return [(name, body) for _, name, body in hits[:limit]]


def list_personas() -> List[str]:
    return sorted(p.stem for p in (KIT_DIR / "roles").glob("*.md"))


def persona_text(name: str) -> str:
    p = KIT_DIR / "roles" / f"{_safe(name)}.md"
    return _strip_words(p.read_text(encoding="utf-8", errors="ignore")).strip() if p.exists() else ""


def list_workflows() -> List[Dict[str, str]]:
    out = []
    for p in sorted((KIT_DIR / "workflows").glob("*.md")):
        body = _strip_words(p.read_text(encoding="utf-8", errors="ignore")).strip()
        out.append({"name": p.stem, "title": body.splitlines()[0].lstrip("# ").strip()})
    return out


def workflow_text(name: str) -> str:
    p = KIT_DIR / "workflows" / f"{_safe(name)}.md"
    if not p.exists():
        raise FileNotFoundError(f"No workflow named {name}")
    return _strip_words(p.read_text(encoding="utf-8", errors="ignore")).strip()


def recovery_text() -> str:
    p = KIT_DIR / "agent_recovery.md"
    return p.read_text(encoding="utf-8", errors="ignore").strip() if p.exists() else ""


def _section(text: str, cap: int) -> str:
    text = text.strip()
    return text if len(text) <= cap else text[:cap].rsplit("\n", 1)[0] + "\n(...)"


def kit_block(messages: List[Dict[str, str]], active_tab: str = "", budget: int = 6000) -> str:
    """What the Copilot's prompt gets from the kit for this conversation: persona, genre sheet, rules, workflow,
    pillars and the last checkpoint. Only matching pieces, capped to `budget` characters."""
    try:
        cfg = load_kit_settings()
    except Exception:
        cfg = dict(KIT_DEFAULTS)
    recent = " ".join(str(m.get("content", "")) for m in (messages or [])[-6:])
    parts: List[str] = []
    persona = cfg.get("persona") or "auto"
    if persona == "auto":
        hit = _matching("roles", recent, 1)
        persona = hit[0][0] if hit else ""
    if persona:
        parts.append(persona_text(persona))
    try:
        dd = _workspace_root() / "design"
        pillars = dd / "game-pillars.md"
        if pillars.exists():
            parts.append("## This game's pillars (every change must serve them)\n" + _section(pillars.read_text(encoding="utf-8", errors="ignore"), 1200))
        state = dd / "session-state.md"
        if state.exists():
            parts.append("## Last checkpoint (design/session-state.md)\n" + _section(state.read_text(encoding="utf-8", errors="ignore"), 700))
    except Exception:
        pass
    genre = cfg.get("genre") or "auto"
    if genre == "auto":
        concept = ""
        try:
            c = _workspace_root() / "design" / "game-concept.md"
            concept = c.read_text(encoding="utf-8", errors="ignore")[:1500] if c.exists() else ""
        except Exception:
            pass
        genre = detect_genre(recent + " " + concept) or ""
    if genre:
        parts.append(f"## Genre sheet: {genre} (defaults and feel a first playable needs)\n" + _section(genre_sheet(genre), 2200))
    for _, body in _matching("rules", recent + " " + (active_tab or ""), 2):
        parts.append(_section(body, 1100))
    for _, body in _matching("workflows", recent, 1):
        parts.append(_section(body, 900))
    out = ""
    for p in parts:
        if not p:
            continue
        if len(out) + len(p) > budget:
            break
        out += "\n\n" + p
    return ("\n\n## STUDIO KIT" + out + "\n") if out else ""


# ---------------------------------------------------------------------------
# Review gates
# ---------------------------------------------------------------------------

CHANGE_ACTIONS = {"engine_write_lua", "engine_edit_lua", "engine_write_scene", "engine_write_wgsl", "generate_asset",
                  "refine_asset", "engine_spawn_asset", "engine_add_entity", "engine_generate_terrain", "design_write",
                  "engine_export_web", "engine_export_game"}


def pick_gate(actions: List[str]) -> str:
    acts = set(actions)
    if acts & {"playtest_check"}:
        return "playtest"
    if acts & {"engine_write_lua", "engine_edit_lua"}:
        return "code"
    if acts & {"engine_write_wgsl", "engine_screenshot"}:
        return "visual"
    if acts & {"design_write"}:
        return "design"
    return "scope"


def gate_prompt(gate: str) -> str:
    p = KIT_DIR / "gates" / f"{_safe(gate)}.md"
    return p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""


def parse_verdict(text: str) -> str:
    clean = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE).strip()
    m = re.search(r"\b(APPROVE|CONCERNS|REJECT)\b", clean[:200].upper())
    return m.group(1) if m else "CONCERNS"


def run_review_gate(user_text: str, results: List[Dict[str, Any]], reply: str) -> Optional[Dict[str, Any]]:
    """Second pass over the Copilot's own work. Returns None when nothing was changed or the gate is off."""
    acts = [str(r.get("action")) for r in results or []]
    if not (set(acts) & (CHANGE_ACTIONS | {"playtest_check"})):
        return None
    try:
        if not load_kit_settings().get("review_gate", True):
            return None
    except Exception:
        pass
    from .local_ai import chat_completion
    gate = pick_gate(acts)
    pillars = ""
    try:
        pp = _workspace_root() / "design" / "game-pillars.md"
        if pp.exists():
            pillars = pp.read_text(encoding="utf-8", errors="ignore")[:1500]
    except Exception:
        pass
    lines = [f"- {r.get('action')}: {'OK' if r.get('ok') else 'FAILED'} - {str(r.get('summary', ''))[:600]}" for r in results]
    raw = chat_completion(
        system_prompt=gate_prompt(gate) + ("\n\n## Pillars\n" + pillars if pillars else ""),
        user_content=f"USER ASKED: {user_text[:1500]}\n\nWHAT WAS DONE (Studio results):\n" + "\n".join(lines)[:5000] +
                     f"\n\nASSISTANT SAID: {reply[:1500]}",
        temperature=0.2, max_tokens=400, timeout=120.0)
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE).strip()
    return {"gate": gate, "verdict": parse_verdict(text), "text": text[:1500]}


def write_checkpoint(user_text: str, results: List[Dict[str, Any]], verdict: Optional[Dict[str, Any]] = None) -> None:
    """Keeps design/session-state.md current after each Copilot turn that ran actions (file = memory)."""
    if not results:
        return
    ok = [r for r in results if r.get("ok")]
    bad = [r for r in results if not r.get("ok")]
    text = ("# Session state (checkpoint)\n"
            f"- Updated: {time.strftime('%Y-%m-%d %H:%M')}\n"
            f"- Current task: {user_text.strip()[:300]}\n"
            f"- Done: {'; '.join(str(r.get('action')) for r in ok)[:400] or 'nothing yet'}\n"
            f"- Failed / blocked: {'; '.join(str(r.get('action')) + ': ' + str(r.get('summary', ''))[:120] for r in bad)[:600] or 'none'}\n")
    if verdict:
        text += f"- Review gate ({verdict['gate']}): {verdict['verdict']}\n"
    try:
        (design_dir() / "session-state.md").write_text(text, encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Luau rule checks (warnings, never failures)
# ---------------------------------------------------------------------------

_ENTRY_POINTS = {"on_start", "on_update", "on_collision", "on_ui", "on_input"}


def _function_body(code: str, name: str) -> str:
    m = re.search(rf"function\s+{name}\s*\(([^)]*)\)", code)
    if not m:
        return ""
    depth, i, start = 1, m.end(), m.end()
    for tok in re.finditer(r"--\[\[.*?\]\]|--[^\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\b(function|if|do|repeat|end|until)\b", code[start:], re.DOTALL):
        w = tok.group(1)
        if not w:
            continue
        if w in ("function", "if", "do", "repeat"):
            # 'while ... do' and 'for ... do' count once through 'do'
            depth += 1
        elif w in ("end", "until"):
            depth -= 1
            if depth == 0:
                return code[start:start + tok.start()]
        i = tok.end()
    return code[start:]


def lua_rule_warnings(code: str) -> List[str]:
    """Checks for the gameplay rules (skills/studio_kit/rules/gameplay.md). Advice only."""
    warns: List[str] = []
    src = re.sub(r"--\[\[.*?\]\]|--[^\n]*", "", code or "", flags=re.DOTALL)
    for m in re.finditer(r"^(?!local\b)(?:function[ \t]+([A-Za-z_]\w*)[ \t]*\(|([A-Za-z_]\w*)[ \t]*=[^=])", src, re.MULTILINE):
        name = m.group(1) or m.group(2)
        if name and name not in _ENTRY_POINTS and name not in ("M", "self"):
            warns.append(f"global '{name}': make it local (or a field of the module table) so scripts do not leak into each other")
            if len(warns) > 3:
                break
    body = _function_body(src, "on_update")
    if body:
        params = re.search(r"function\s+on_update\s*\(([^)]*)\)", src)
        dt = (params.group(1).strip().split(",")[0].strip() if params else "") or "dt"
        moves = re.search(r"cf\.(set_position|set_velocity|set_rotation|set_rotation_y|set_transform)\b", body)
        if moves and not re.search(rf"\b{re.escape(dt)}\b", body):
            warns.append("on_update moves things but never uses dt: multiply per-frame changes by dt")
        if re.search(r"cf\.(spawn|spawn_glb|spawn_controller)\s*\(", body) and not re.search(r"\bif\b", body):
            warns.append("on_update spawns without a condition: that spawns every frame (spawn in on_start or on an event)")
        nums = [n for n in re.findall(r"(?<![\w.])(\d+\.?\d*)(?![\w.])", body) if n not in ("0", "1", "2", "0.5", "1.0", "0.0")]
        if len(nums) >= 6:
            warns.append(f"{len(nums)} bare numbers inside on_update: move tuning values into a CONFIG table at the top")
    return warns


# ---------------------------------------------------------------------------
# Asset provenance and validation
# ---------------------------------------------------------------------------

def _prov_path() -> Path:
    return design_dir() / "provenance.json"


def load_provenance() -> Dict[str, Any]:
    p = _prov_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"version": 1, "assets": {}}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def record_provenance(key: str, source: str, *, license: str = "", author: str = "", origin: str = "",
                      prompt: str = "", model: str = "", files: Optional[List[str]] = None, notes: str = "") -> Dict[str, Any]:
    """source: generated | imported | hand-made | ai-code. Stored per workspace in design/provenance.json."""
    if not key:
        raise ValueError("A provenance key (asset id or file name) is required")
    data = load_provenance()
    entry = {"source": source, "license": license, "author": author, "origin": origin, "prompt": prompt[:500],
             "model": model, "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S"), "notes": notes, "files": {}}
    for f in files or []:
        p = Path(f)
        if p.exists() and p.is_file():
            entry["files"][p.name] = _sha256(p)
    data["assets"][key] = entry
    _prov_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    return entry


def _png_size(path: Path) -> Optional[Tuple[int, int]]:
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def glb_stats(path: Path) -> Dict[str, Any]:
    """Triangle and mesh counts from a .glb without extra libraries."""
    with open(path, "rb") as f:
        header = f.read(12)
        if len(header) < 12 or header[:4] != b"glTF":
            return {"error": "not a GLB file"}
        length, ctype = struct.unpack("<II", f.read(8))
        if ctype != 0x4E4F534A:
            return {"error": "GLB has no JSON chunk first"}
        doc = json.loads(f.read(length).decode("utf-8", errors="ignore"))
    acc = doc.get("accessors", [])
    tris = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            if mode != 4:
                continue
            if "indices" in prim and prim["indices"] < len(acc):
                tris += acc[prim["indices"]].get("count", 0) // 3
            elif "POSITION" in prim.get("attributes", {}):
                tris += acc[prim["attributes"]["POSITION"]].get("count", 0) // 3
    return {"triangles": tris, "meshes": len(doc.get("meshes", [])), "materials": len(doc.get("materials", [])),
            "skins": len(doc.get("skins", [])), "animations": len(doc.get("animations", [])),
            "images": len(doc.get("images", []))}


ASSET_LIMITS = {"max_file_mb": 60, "max_texture": 4096, "max_triangles": 200_000}
ASSET_EXTS = {".glb", ".gltf", ".png", ".jpg", ".jpeg", ".wav", ".ogg", ".mp3", ".obj"}


def validate_assets(limits: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Checks every asset file of the active workspace before it goes into a game: readable, within size, texture and
    triangle limits, safe file names, and a known source (recipe.json or a provenance entry)."""
    from .workspaces import get_workspace_paths
    lim = dict(ASSET_LIMITS, **(limits or {}))
    paths = get_workspace_paths()
    prov = load_provenance().get("assets", {})
    issues: List[Dict[str, str]] = []
    checked = 0
    roots = [paths["assets"]]
    if paths["root"] != BASE_DIR:
        roots.append(paths["root"] / "models")
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for f in root.rglob("*"):
            if not f.is_file() or f.suffix.lower() not in ASSET_EXTS or f in seen:
                continue
            seen.add(f)
            checked += 1
            rel = str(f.relative_to(root.parent))

            def add(level: str, msg: str) -> None:
                issues.append({"file": rel, "level": level, "issue": msg})
            mb = f.stat().st_size / 1e6
            if mb == 0:
                add("error", "empty file")
                continue
            if mb > lim["max_file_mb"]:
                add("warning", f"{mb:.1f} MB (limit {lim['max_file_mb']} MB)")
            if re.search(r"[^A-Za-z0-9_\-.]", f.name):
                add("warning", "file name has spaces or special characters (breaks web builds on case-sensitive hosts)")
            ext = f.suffix.lower()
            try:
                if ext == ".png":
                    size = _png_size(f)
                    if not size:
                        add("error", "not a valid PNG")
                    else:
                        w, h = size
                        if max(w, h) > lim["max_texture"]:
                            add("warning", f"texture {w}x{h} larger than {lim['max_texture']}")
                        if f.parent.name not in ("screenshots",) and (w & (w - 1) or h & (h - 1)) and "preview" not in f.name and "waveform" not in f.name:
                            add("info", f"texture {w}x{h} is not a power of two (mipmaps and some GPUs prefer 2^n)")
                elif ext == ".glb":
                    st = glb_stats(f)
                    if "error" in st:
                        add("error", st["error"])
                    elif st["triangles"] > lim["max_triangles"]:
                        add("warning", f"{st['triangles']} triangles (limit {lim['max_triangles']}): generate LODs")
                    elif st["triangles"] == 0:
                        add("error", "no triangles")
                elif ext == ".wav":
                    with open(f, "rb") as fh:
                        if fh.read(4) != b"RIFF":
                            add("error", "not a valid WAV")
            except Exception as exc:
                add("error", f"unreadable: {exc}")
            asset_dir = f.parent
            known = (asset_dir / "recipe.json").exists() or asset_dir.name in prov or f.name in prov or any(
                f.name in e.get("files", {}) for e in prov.values())
            if not known:
                add("warning", "unknown source: no recipe.json and no provenance entry (record where it came from and its licence)")
    errors = sum(1 for i in issues if i["level"] == "error")
    warnings = sum(1 for i in issues if i["level"] == "warning")
    return {"ok": errors == 0, "checked": checked, "errors": errors, "warnings": warnings, "issues": issues[:300], "limits": lim}


# ---------------------------------------------------------------------------
# Release: checklists and the itch.io zip
# ---------------------------------------------------------------------------

# itch.io HTML5 upload rules (https://itch.io/docs/creators/html5, read 2026-12-07)
ITCH_LIMITS = {"max_files": 1000, "max_total_mb": 500, "max_file_mb": 200, "max_path_chars": 240}


def release_checklist(target: str = "itch") -> Dict[str, Any]:
    t = _safe(target)
    parts = []
    for name in (f"certification-{t}", "release-checklist-template"):
        p = TEMPLATES_DIR / f"{name}.md"
        if p.exists():
            parts.append(p.read_text(encoding="utf-8", errors="ignore"))
    if not parts:
        raise FileNotFoundError(f"No checklist for {target}")
    return {"target": t, "content": "\n\n".join(parts)}


def make_itch_zip(export_dir: str) -> Dict[str, Any]:
    """Zip a web export for itch.io: index.html at the zip root, relative paths, and the itch.io limits checked."""
    src = Path(export_dir).resolve()
    exports = (BASE_DIR / "exports").resolve()
    if not src.is_dir():
        cand = exports / export_dir
        if cand.is_dir():
            src = cand
        else:
            raise FileNotFoundError(f"Export folder not found: {export_dir}")
    if not (src / "index.html").exists():
        raise ValueError(f"{src} has no index.html at its top level: export the web build first")
    files = [p for p in src.rglob("*") if p.is_file() and p.suffix.lower() not in (".bat", ".zip")]
    problems = []
    total = sum(p.stat().st_size for p in files) / 1e6
    if len(files) > ITCH_LIMITS["max_files"]:
        problems.append(f"{len(files)} files (itch.io allows {ITCH_LIMITS['max_files']})")
    if total > ITCH_LIMITS["max_total_mb"]:
        problems.append(f"{total:.0f} MB in total (itch.io allows {ITCH_LIMITS['max_total_mb']} MB)")
    for p in files:
        rel = p.relative_to(src).as_posix()
        if p.stat().st_size / 1e6 > ITCH_LIMITS["max_file_mb"]:
            problems.append(f"{rel} is over {ITCH_LIMITS['max_file_mb']} MB")
        if len(rel) > ITCH_LIMITS["max_path_chars"]:
            problems.append(f"{rel[:60]}... path longer than {ITCH_LIMITS['max_path_chars']} characters")
    # Absolute paths break on itch.io (the game is served from a subfolder).
    for p in files:
        if p.suffix.lower() in (".html", ".js", ".css"):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"""(?:src|href)\s*=\s*["']/(?!/)""", txt):
                problems.append(f"{p.relative_to(src).as_posix()} uses an absolute path (starting with /): itch.io serves from a subfolder")
    out = src.parent / f"{src.name}_itch.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(src).as_posix())
    return {"ok": not problems, "zip": str(out), "files": len(files), "total_mb": round(total, 2), "problems": problems[:50],
            "limits": ITCH_LIMITS}


# ---------------------------------------------------------------------------
# One-shot playtest check
# ---------------------------------------------------------------------------

def _image_stats(path: str) -> Dict[str, float]:
    from PIL import Image, ImageStat
    im = Image.open(path).convert("L")
    im.thumbnail((320, 320))
    st = ImageStat.Stat(im)
    return {"mean": round(st.mean[0], 1), "stddev": round(st.stddev[0], 1)}


def _image_diff(a: str, b: str) -> float:
    from PIL import Image, ImageChops, ImageStat
    ia = Image.open(a).convert("L").resize((160, 90))
    ib = Image.open(b).convert("L").resize((160, 90))
    return round(ImageStat.Stat(ImageChops.difference(ia, ib)).mean[0], 2)


DEFAULT_PLAYTEST_KEYS = ["W@40-140", "D@90-140", "MouseLeft@120"]


def playtest_check(scene_name: str = "", presses: Optional[List[str]] = None, frames: int = 240) -> Dict[str, Any]:
    """Runs the scene headless with scripted keys (Lua smoke), then opens it twice in a window: once with no input and
    once with the same keys, and measures the screenshots: not black, not flat, and the input changed the view."""
    from . import engine_bridge as eb
    scene = scene_name or eb.guess_main_scene() or "default_scene.json"
    keys = presses or DEFAULT_PLAYTEST_KEYS
    report: Dict[str, Any] = {"scene": scene, "keys": keys, "checks": []}

    def check(name: str, ok: bool, detail: str) -> None:
        report["checks"].append({"check": name, "ok": bool(ok), "detail": detail})

    smoke = eb.run_lua_smoke(scene, frames=frames, presses=keys)
    errs = smoke.get("errors") or ([] if smoke.get("ok") else [smoke.get("error", "smoke failed")])
    check("scripts run without errors", not errs, "; ".join(str(e) for e in errs)[:600] or f"{frames} frames clean")
    # Screenshot mode uses the same frame numbers for --press; take the shot after the last key (~60 frames a second).
    last = max([int(x) for k in keys for x in re.findall(r"\d+", k.split("@", 1)[-1])] or [60])
    shot_secs = max(2.5, last / 60.0 + 1.0)
    to_secs = keys
    base = eb.screenshot_scene(scene, out_name=f"playtest_idle_{int(time.time())}.png", shot_time=shot_secs)
    moved = eb.screenshot_scene(scene, out_name=f"playtest_input_{int(time.time())}.png", shot_time=shot_secs, presses=to_secs)
    if not (base.get("ok") and moved.get("ok")):
        check("screenshots taken", False, str(base.get("error") or moved.get("error"))[:300])
        report["ok"] = False
        return report
    s = _image_stats(moved["file"])
    check("the screen shows something (not black)", s["mean"] > 8, f"mean brightness {s['mean']}")
    check("the picture has detail (not one flat colour)", s["stddev"] > 6, f"contrast {s['stddev']}")
    d = _image_diff(base["file"], moved["file"])
    check("input changes what is seen", d > 1.5, f"difference between no-input and input shots: {d}")
    report.update({"ok": all(c["ok"] for c in report["checks"]), "screenshots": [base["file"], moved["file"]],
                   "image": s, "input_diff": d, "smoke": {k: smoke.get(k) for k in ("ok", "frames", "hud", "errors") if k in smoke}})
    return report


def _edge_path() -> Optional[str]:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge") or shutil.which("chrome")


def playtest_web(export_dir: str, wait_ms: int = 8000) -> Dict[str, Any]:
    """Headless check of a web export: serves the folder on a local port, opens it in headless Edge/Chrome, takes a
    screenshot and measures it (not black, has detail)."""
    src = Path(export_dir).resolve()
    if not src.is_dir():
        src = (BASE_DIR / "exports" / export_dir).resolve()
    if not (src / "index.html").exists():
        raise FileNotFoundError(f"No web export (index.html) in {export_dir}")
    browser = _edge_path()
    if not browser:
        raise RuntimeError("No Edge or Chrome found for the headless web check")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(src), **kw)

        def log_message(self, *a):
            pass
    Quiet.extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map, **{".wasm": "application/wasm", ".js": "text/javascript"})
    httpd = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    shots = src.parent / "playtest_shots"
    shots.mkdir(exist_ok=True)
    out = shots / f"{src.name}_{int(time.time())}.png"
    profile = shots / "_headless_profile"  # own profile: the user's open browser is never touched
    try:
        subprocess.run([browser, "--headless=new", f"--user-data-dir={profile}", "--no-first-run",
                        "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                        f"--screenshot={out}", "--window-size=1280,720", f"--virtual-time-budget={int(wait_ms)}",
                        f"http://127.0.0.1:{port}/index.html"], capture_output=True, timeout=120)
        # The Edge launcher can return before its headless child has written the file.
        deadline = time.time() + 90
        last = -1
        while time.time() < deadline:
            if out.exists() and out.stat().st_size > 0 and out.stat().st_size == last:
                break
            last = out.stat().st_size if out.exists() else -1
            time.sleep(1.0)
    finally:
        httpd.shutdown()
    if not out.exists():
        return {"ok": False, "error": "The browser wrote no screenshot"}
    s = _image_stats(str(out))
    checks = [{"check": "page draws something (not black/white)", "ok": 8 < s["mean"] < 250, "detail": f"mean {s['mean']}"},
              {"check": "picture has detail", "ok": s["stddev"] > 6, "detail": f"contrast {s['stddev']}"}]
    return {"ok": all(c["ok"] for c in checks), "screenshot": str(out), "checks": checks, "image": s}
