"""Real-world reference sheets for the local AI.

Before the AI writes code for "desert eagle style pistol" or "ww2 jeep", look the object up on Wikipedia (free API, no
key, only the object's name is sent) and hand the AI a short sheet: what it is plus its real length, height, width,
barrel length, weight, calibre, action, magazine... so the first attempt already has the right proportions and parts.

Results are cached in skills/references/ (a miss is cached too), so each object is looked up once and works offline
afterwards. Turn it off with the AI setting "online_references": false or CODEFORGE_OFFLINE=1.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "skills" / "references"
API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "CodeForgeStudio/1.0 (local game asset generator)"
TIMEOUT = 6.0
MAX_CHARS = 900

# words that describe how to build the asset, not what it is
FILLER = re.compile(
    r"\b(make|me|a|an|the|brand|new|kind|of|like|style|styled|variant|version|inspired|type|fps|viewmodel|view model|"
    r"first[- ]person|with|hands|high|detail(ed)?|game[- ]ready|ps2|ps3|low[- ]poly|realistic|lowpoly|3d|model|asset|"
    r"prop|please|big|heavy|small|old|new|rusty|weathered|gritty|stainless|steel|black|silver|chrome|gold|wooden|"
    r"tactical|custom|cool|my|for|and|in|on|its|own|that|this|is|are|ww2|wwii|ww1|wwi|modern|medieval|vintage|"
    r"military|army|futuristic|sci-fi|scifi|cartoon|stylized)\b", re.I)

# infobox fields worth passing on (weapons, vehicles, aircraft, ships, buildings, animals, tools)
FIELDS = [
    ("length", "length"), ("part_length", "barrel/blade length"), ("barrel_length", "barrel length"), ("width", "width"),
    ("height", "height"), ("weight", "weight"), ("mass", "mass"), ("cartridge", "cartridge"), ("caliber", "calibre"),
    ("action", "action"), ("feed", "magazine/feed"), ("sights", "sights"), ("rate", "rate of fire"),
    ("crew", "crew"), ("armour", "armour"), ("armor", "armour"), ("primary_armament", "main gun"),
    ("engine", "engine"), ("wingspan", "wingspan"), ("diameter", "diameter"), ("material", "material"),
    ("blade_length", "blade length"), ("blade_type", "blade"), ("hilt_type", "hilt"), ("floors", "floors"),
    ("body_style", "body style"), ("layout", "layout"), ("wheelbase", "wheelbase"), ("beam", "beam"),
]

_UNITS = {"in": ("mm", 25.4), "mm": ("in", 1 / 25.4), "cm": ("in", 1 / 2.54), "m": ("ft", 3.28084),
          "ft": ("m", 0.3048), "lb": ("kg", 0.453592), "kg": ("lb", 2.20462), "g": ("oz", 0.035274),
          "oz": ("g", 28.3495), "mi": ("km", 1.60934), "km": ("mi", 0.621371)}


def enabled() -> bool:
    if os.environ.get("CODEFORGE_OFFLINE", "").strip() in ("1", "true", "yes"):
        return False
    try:
        from .security import _running_tests
        if _running_tests() and not os.environ.get("CODEFORGE_TEST_ONLINE"):
            return False
    except Exception:
        pass
    try:
        from .local_ai import load_ai_settings
        return bool(load_ai_settings().get("online_references", True))
    except Exception:
        return True


def subject_of(prompt: str) -> str:
    """'Desert Eagle style .50 AE heavy semi-auto hand cannon, big flat-sided slide...' -> 'Desert Eagle .50 AE semi-auto hand cannon'."""
    head = re.split(r"[,;:\n]| - ", prompt or "", maxsplit=1)[0]
    head = FILLER.sub(" ", head)
    return re.sub(r"\s+", " ", head).strip(" .-")[:80]


def _get(params: Dict[str, Any]) -> Any:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "formatversion": 2})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise
            time.sleep(2.0 * (attempt + 1))   # Wikipedia asks clients to slow down: wait and try again
    return {}


def _cvt(m: "re.Match[str]") -> str:
    parts = [p.strip() for p in m.group(1).split("|")]
    try:
        val = float(parts[0])
        unit = parts[1]
    except (ValueError, IndexError):
        return parts[0] if parts else ""
    if unit in _UNITS:
        other, f = _UNITS[unit]
        conv = val * f
        return f"{parts[0]} {unit} ({conv:.0f} {other})" if conv >= 10 else f"{parts[0]} {unit} ({conv:.2f} {other})"
    return f"{parts[0]} {unit}"


def clean_wikitext(v: str) -> str:
    v = re.sub(r"<ref[^>]*/>", "", v)
    v = re.sub(r"<ref[^>]*>.*?</ref>", "", v, flags=re.S)
    v = re.sub(r"<!--.*?-->", "", v, flags=re.S)
    v = re.sub(r"\{\{(?:cvt|convert)\|([^{}]*)\}\}", _cvt, v, flags=re.I)
    v = re.sub(r"\{\{(?:nowrap|small|nobr)\|([^{}]*)\}\}", r"\1", v, flags=re.I)
    for _ in range(3):
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
    v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", v)
    v = re.sub(r"<br\s*/?>", "; ", v)
    v = re.sub(r"<[^>]+>", "", v)
    v = v.replace("'''", "").replace("''", "")
    v = re.sub(r"\s*\n\s*\*\s*", "; ", v)
    v = re.sub(r"^\s*\*\s*", "", v)
    v = re.sub(r"\s+", " ", v).strip(" ;")
    return v


def parse_infobox(text: str) -> Dict[str, str]:
    i = text.lower().find("{{infobox")
    if i < 0:
        return {}
    depth, j = 0, i
    while j < len(text) - 1:
        if text.startswith("{{", j):
            depth += 1
            j += 2
            continue
        if text.startswith("}}", j):
            depth -= 1
            j += 2
            if depth == 0:
                break
            continue
        j += 1
    body = text[i + 2:j - 2]
    out: Dict[str, str] = {}
    # split on top-level "\n|" only
    for chunk in re.split(r"\n\s*\|", body)[1:]:
        if "=" not in chunk:
            continue
        k, v = chunk.split("=", 1)
        k = k.strip().lower()
        v = clean_wikitext(v)
        if v:
            out[k] = v[:220]
    return out


def _first_sentences(text: str, n: int = 2) -> str:
    s = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return " ".join(s[:n])[:360]


def _candidates(subject: str) -> List[str]:
    w = subject.split()
    out = [subject]
    for n in (4, 3, 2):
        if len(w) > n:
            out.append(" ".join(w[:n]))
    return list(dict.fromkeys(out))


def _pick_title(subject: str, hits: List[Dict[str, Any]]) -> Optional[str]:
    words = [x for x in re.findall(r"[a-z0-9]+", subject.lower()) if len(x) > 1]
    best, best_score = None, 0
    for rank, hit in enumerate(hits):
        t = hit.get("title", "")
        tl = t.lower()
        if "disambiguation" in tl or tl.startswith("list of") or "(unit)" in tl or "(film" in tl or "(song" in tl                 or "(video game" in tl or "(band" in tl or "(album" in tl:
            continue
        tw = set(re.findall(r"[a-z0-9]+", tl))
        if words and words[0] not in tw:
            continue             # the first word is the name ("desert eagle", "m4", "willys"): it must be in the title
        score = sum(1 for x in words if x in tw) * 10 + 15 - rank - 3 * len(tw - set(words))
        if score > best_score:
            best, best_score = t, score
    return best if best_score >= 10 else None


def lookup(subject: str) -> Optional[Dict[str, Any]]:
    """Search Wikipedia for the subject and return {title, summary, specs} (or None). Only pages with real physical
    specs count: 'oil barrel' found the unit of volume, which is no help for modelling."""
    for q in _candidates(subject):
        found = _get({"action": "query", "list": "search", "srsearch": q, "srlimit": 5})
        title = _pick_title(subject, (found.get("query") or {}).get("search") or [])
        if not title:
            continue
        page = _get({"action": "query", "prop": "revisions|extracts", "rvprop": "content", "rvslots": "main",
                     "exintro": 1, "explaintext": 1, "redirects": 1, "titles": title})
        pg = ((page.get("query") or {}).get("pages") or [{}])[0]
        text = (((pg.get("revisions") or [{}])[0].get("slots") or {}).get("main") or {}).get("content", "")
        box = parse_infobox(text)
        specs: List[List[str]] = []
        seen = set()
        for key, label in FIELDS:
            if key in box and label not in seen:
                seen.add(label)
                specs.append([label, box[key]])
        if any(lbl in ("length", "height", "width", "weight", "mass", "barrel/blade length", "barrel length", "wingspan", "diameter",
                       "blade length", "wheelbase") for lbl, _ in specs):
            return {"title": pg.get("title", title), "summary": _first_sentences(pg.get("extract", "")), "specs": specs}
    return None


def _cache_path(subject: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "_", subject.lower()).strip("_")[:60] or "x"
    return CACHE_DIR / f"{slug}.json"


def get_reference(prompt: str) -> Optional[Dict[str, Any]]:
    subject = subject_of(prompt)
    if len(subject) < 3:
        return None
    cp = _cache_path(subject)
    if cp.exists():
        try:
            d = json.loads(cp.read_text(encoding="utf-8"))
            return d.get("ref")
        except Exception:
            pass
    if not enabled():
        return None
    try:
        ref = lookup(subject)
    except Exception:
        return None          # offline or Wikipedia unreachable: build without a reference, cache nothing
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps({"subject": subject, "fetched": time.strftime("%Y-%m-%d"), "ref": ref}, indent=2),
                      encoding="utf-8")
    except Exception:
        pass
    return ref


def reference_sheet(prompt: str, purpose: str = "model") -> str:
    """A short block for the AI prompt, or '' when nothing useful was found."""
    try:
        ref = get_reference(prompt)
    except Exception:
        return ""
    if not ref or not ref.get("specs"):
        return ""
    lines = [f"REAL-WORLD REFERENCE (Wikipedia: {ref['title']}). Build it to match the real thing:"]
    if ref.get("summary"):
        lines.append(ref["summary"])
    keep = ref.get("specs") or []
    if purpose == "audio":
        keep = [s for s in keep if s[0] in ("cartridge", "calibre", "action", "rate of fire", "engine")]
    for label, val in keep[:10]:
        lines.append(f"- {label}: {val}")
    if purpose == "model" and keep:
        lines.append("Use these real sizes (1 Blender unit = 1 m) for the overall proportions; the user's own words win "
                     "where they differ.")
    out = "\n".join(lines)
    return out[:MAX_CHARS]
