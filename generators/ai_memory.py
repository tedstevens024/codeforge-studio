"""CodeForge Studio Pro — AI Few-Shot Self-Training Memory (#2) & Slot-0 FIFO Queue Scheduler (#4)."""

from __future__ import annotations

import json
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List
import os

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent


def _state_dir() -> Path:
    """Where the AI's learned state (wins, failures, auto lessons) lives. Test scripts (run from tests/) get a temp
    folder: they once saved fake wins and failures ("muscle car", canned shotgun clips) into the real memory, which
    then taught the local model. CODEFORGE_AI_STATE_DIR overrides it."""
    import os
    import sys
    import tempfile
    env = os.environ.get("CODEFORGE_AI_STATE_DIR")
    if env:
        return Path(env)
    try:
        if Path(sys.argv[0]).resolve().parent.name == "tests" or "pytest" in sys.modules:
            d = Path(tempfile.gettempdir()) / "codeforge_test_ai_state"
            d.mkdir(parents=True, exist_ok=True)
            return d
    except Exception:
        pass
    return BASE_DIR / "skills"


STATE_DIR = _state_dir()
MEMORY_FILE = STATE_DIR / "learned_wins.json"

# --- #4 Auto-Queueing Slot-0 FIFO Scheduler ---
_SLOT_LOCK = threading.Lock()
_QUEUE_META_LOCK = threading.Lock()
_QUEUE_DEPTH = 0
_ACTIVE_TASK = ""
_TOTAL_SERVED = 0


def get_slot_queue_stats() -> Dict[str, Any]:
    with _QUEUE_META_LOCK:
        return {
            "queue_depth": _QUEUE_DEPTH,
            "active_task": _ACTIVE_TASK,
            "total_served": _TOTAL_SERVED,
        }


@contextmanager
def acquire_slot0(task_label: str = "ai_request"):
    """Serialize all local llama-server (--parallel 1) calls in FIFO order so concurrent requests never collide."""
    global _QUEUE_DEPTH, _ACTIVE_TASK, _TOTAL_SERVED
    with _QUEUE_META_LOCK:
        _QUEUE_DEPTH += 1
    _SLOT_LOCK.acquire()
    try:
        with _QUEUE_META_LOCK:
            _ACTIVE_TASK = task_label
        yield
    finally:
        with _QUEUE_META_LOCK:
            _QUEUE_DEPTH = max(0, _QUEUE_DEPTH - 1)
            _ACTIVE_TASK = ""
            _TOTAL_SERVED += 1
        _SLOT_LOCK.release()


# --- #2 Automatic Few-Shot Self-Training Memory ---
_MEM_LOCK = threading.Lock()


def _load_wins() -> List[Dict[str, Any]]:
    if not MEMORY_FILE.exists():
        return []
    try:
        data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def record_ai_win(category: str, prompt: str, code: str, engine: str = "ai", score: float = 1.0) -> Dict[str, Any]:
    """Save a verified Attempt-1 or Vision-Critique-passing generation so future prompts retrieve it as a few-shot example."""
    code_clean = (code or "").strip()
    if not prompt or len(code_clean) < 40:
        return {"saved": False}
    entry = {
        "category": category,
        "prompt": prompt[:240],
        "code": code_clean[:1800],
        "engine": engine,
        "score": round(float(score), 2),
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
    }
    with _MEM_LOCK:
        wins = _load_wins()
        # Deduplicate by prompt+category
        wins = [w for w in wins if not (w.get("category") == category and w.get("prompt", "").lower() == entry["prompt"].lower())]
        wins.insert(0, entry)
        # keep the 60 freshest wins per category (3D, audio, textures and animation no longer evict each other)
        seen: Dict[str, int] = {}
        kept = []
        for w in wins:
            c = w.get("category", "")
            seen[c] = seen.get(c, 0) + 1
            if seen[c] <= 60:
                kept.append(w)
        wins = kept
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        MEMORY_FILE.write_text(json.dumps(wins, indent=2), encoding="utf-8")
    return {"saved": True, "total_wins": len(wins)}


# Colours, materials and condition words say little about an object's shape: two prompts that share
# only these ("rusty red vending machine" / "explosive red fuel barrel") are different objects, and
# showing one as the example made the AI build a barrel for a vending machine.
_STYLE_WORDS = set("""
with and the for from into onto that this old new big small large tiny huge heavy light dark bright
red green blue yellow orange purple pink black white grey gray brown olive tan gold golden silver
rusty rusted worn weathered broken damaged wrecked abandoned dirty clean shiny glowing burning wet dry
wooden wood metal metallic iron steel stone concrete plastic glass rubber leather cloth brick
ps2 ps3 low poly lowpoly game ready gameready realistic stylized style military army ww2 wwii
""".split())


def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if w not in _STYLE_WORDS}


def retrieve_few_shot(category: str, prompt: str, limit: int = 1, max_chars: int = 900) -> str:
    """Return the closest winning code snippet(s) for this category to boost local AI Attempt-1 accuracy.
    Only wins about the same kind of object are returned: an unrelated example gets copied."""
    wins = [w for w in _load_wins() if w.get("category") == category]
    if not wins:
        return ""
    q_words = _content_words(prompt)

    def _overlap(w: Dict[str, Any]) -> float:
        w_words = _content_words(w.get("prompt") or "")
        if not q_words or not w_words:
            return 0.0
        return len(q_words & w_words) / float(len(q_words | w_words))

    def _sim(w: Dict[str, Any]) -> float:
        return _overlap(w) + float(w.get("score", 1.0)) * 0.05

    wins = [w for w in wins if _overlap(w) >= 0.2]
    if not wins:
        return ""
    ranked = sorted(wins, key=_sim, reverse=True)[:limit]
    chunks = []
    used = 0
    for r in ranked:
        block = f"# Verified Win ({r['prompt'][:80]}):\n{r['code'][:max_chars]}\n"
        if used + len(block) > max_chars + 160:
            break
        chunks.append(block)
        used += len(block)
    return "\n".join(chunks)


def list_ai_wins(limit: int = 30) -> List[Dict[str, Any]]:
    return _load_wins()[:limit]


# --- #1 2D AI Codegen AST Lint & Auto-Repair ---
def repair_2d_ai_code(code: str) -> str:
    """Auto-fix common local-LLM 2D Pillow codegen slips before execution so 2D sprites pass on Attempt 1."""
    if not code:
        return code
    s = code.strip()
    # Strip markdown fences if any leaked through
    s = re.sub(r"^```(?:python)?\s*|\s*```$", "", s, flags=re.IGNORECASE | re.MULTILINE).strip()
    # Fix common bad RGBA tuple floats or missing ImageDraw import aliases
    s = re.sub(r"ImageDraw\.Draw\(([^)]+)\)\.rounded_rectangle", r"ImageDraw.Draw(\1).rounded_rectangle", s)
    # Rank filters take ONE odd size: bonsai-27b wrote ImageFilter.MinFilter(3, 3) on all 3 attempts
    # ("takes from 1 to 2 positional arguments but 3 were given") and the sprite fell back to procedural.
    def _one_odd_size(m: "re.Match[str]") -> str:
        try:
            n = int(float(m.group(2)))
        except ValueError:
            return f"ImageFilter.{m.group(1)}({m.group(2)})"
        n = max(3, n if n % 2 else n + 1)
        return f"ImageFilter.{m.group(1)}({n})"
    s = re.sub(r"ImageFilter\.(MinFilter|MaxFilter|MedianFilter|ModeFilter)\(\s*(?:size\s*=\s*)?([0-9.]+)\s*(?:,\s*[^()]*)?\)", _one_odd_size, s)
    # Ensure out_image is assigned if the model named it img / image / canvas instead
    if "out_image" not in s:
        for alt in ("img", "image", "canvas", "sprite"):
            if re.search(rf"\b{alt}\s*=\s*Image\.new\(", s):
                s += f"\nout_image = {alt}\n"
                break
    return s


FAILURE_FILE = STATE_DIR / "ai_failures.jsonl"


def record_ai_failure(category: str, prompt: str, error: str, code: str = "", attempt: int = 1) -> None:
    """Append one failed local-AI attempt (error first line + code head) for training analysis.
    The newest 400 entries are kept."""
    entry = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "category": category, "prompt": (prompt or "")[:200],
             "attempt": int(attempt), "error": (error or "").strip().splitlines()[0][:300] if error else "",
             "code_head": (code or "")[:600]}
    with _MEM_LOCK:
        FAILURE_FILE.parent.mkdir(parents=True, exist_ok=True)
        lines = FAILURE_FILE.read_text(encoding="utf-8").splitlines() if FAILURE_FILE.exists() else []
        lines.append(json.dumps(entry))
        FAILURE_FILE.write_text("\n".join(lines[-400:]) + "\n", encoding="utf-8")


def list_ai_failures(limit: int = 100) -> List[Dict[str, Any]]:
    if not FAILURE_FILE.exists():
        return []
    out = []
    for ln in FAILURE_FILE.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out
