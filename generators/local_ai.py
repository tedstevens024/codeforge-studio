"""Multi-backend local & cloud AI client for CodeForge Studio.

Works with any OpenAI-compatible server: llama.cpp, Ollama, LM Studio, KoboldCpp, Jan, vLLM,
text-generation-webui, LocalAI, GPT4All or a custom endpoint. Scan finds running servers by itself;
vision self-critique works when the loaded model accepts images.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .gpu_queue import gpu_slot
import os


# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent
# CODEFORGE_AI_SETTINGS lets a test server use its own settings file instead of the real one.
SETTINGS_PATH = Path(__import__("os").environ.get("CODEFORGE_AI_SETTINGS") or (BASE_DIR / "ai_settings.json"))
ERROR_LOG_PATH = BASE_DIR / "codeforge_errors.log"
SKILLS_PATH = BASE_DIR / "skills" / "generations_skills.md"


SKILLS_DIR = BASE_DIR / "skills"
# Each task only gets the skill topics it needs: smaller prompts = faster, more focused local-model answers.
SKILL_TOPICS: Dict[str, List[str]] = {
    "model_3d": ["core", "3d_models", "rigging"],
    "sprite_2d": ["core", "2d_sprites"],
    "texture_2d": ["core", "textures"],
    "tileset_2d": ["core", "tilesets", "textures"],
    "audio_sfx": ["core", "audio"],
    "animation": ["core", "animation", "rigging"],
}
ALL_SKILL_TOPICS = ["core", "3d_models", "2d_sprites", "textures", "tilesets", "audio", "animation", "rigging"]


def load_skill(task: str) -> str:
    """Concatenate the skill topic files for one task (falls back to the legacy single file)."""
    parts = []
    for topic in SKILL_TOPICS.get(task, ["core"]):
        f = SKILLS_DIR / f"{topic}.md"
        if f.exists():
            parts.append(f.read_text(encoding="utf-8", errors="ignore").strip())
    if parts:
        text = "\n\n---\n\n".join(parts)
        # Auto lessons from the model's own recent failures go right under the audit header, inside the
        # 1800-char window local models receive (or first, when the topic has no audit section).
        try:
            from .ai_lessons import lessons_for_task
            auto = lessons_for_task(task)
        except Exception:
            auto = ""
        if auto:
            hdr = "## Learned From Live Studio Audits"
            i = text.find(hdr)
            if i != -1:
                j = text.find("\n", i) + 1
                text = text[:j] + auto + text[j:]
            else:
                text = hdr + " (auto)\n" + auto + "\n" + text
        return text
    return load_generation_skills()[0]


def load_generation_skills() -> Tuple[str, str]:
    """All skill topics (used by the chat copilot, which may be asked about anything)."""
    texts = [(SKILLS_DIR / f"{t}.md").read_text(encoding="utf-8", errors="ignore").strip()
             for t in ALL_SKILL_TOPICS if (SKILLS_DIR / f"{t}.md").exists()]
    if texts:
        return "\n\n---\n\n".join(texts), str(SKILLS_DIR)
    if SKILLS_PATH.exists() and SKILLS_PATH.is_file():
        return SKILLS_PATH.read_text(encoding="utf-8", errors="ignore"), str(SKILLS_PATH)
    return "", ""


def is_local_url(url: str) -> bool:
    """True for this PC or the home network (localhost, 127.x, 10.x, 192.168.x, 172.16-31.x, *.local)."""
    host = (urllib.parse.urlsplit(url if "://" in url else "http://" + url).hostname or "").lower()
    if host in ("localhost", "::1", "") or host.endswith(".local") or host.startswith("127.") or host.startswith("10.") or host.startswith("192.168."):
        return True
    m = re.match(r"172\.(\d+)\.", host)
    return bool(m and 16 <= int(m.group(1)) <= 31)


def _urlopen(req, timeout: float = 10.0):
    """Open a URL, bypassing the system HTTP proxy for servers on this PC or the home network."""
    url_str = req.full_url if hasattr(req, "full_url") else str(req)
    if is_local_url(url_str):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def log_error(context: str, detail: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(ERROR_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"\n[{stamp}] {context}\n{detail}\n{'-'*60}\n")


# ---------------------------------------------------------------------------
# Connection to any local AI server
# ---------------------------------------------------------------------------
# CodeForge talks to any server with an OpenAI-compatible /v1/chat/completions endpoint. The presets below
# only fill in the usual address; "Scan" finds running servers on their default ports by itself.

DEFAULT_URL = "http://127.0.0.1:8080"
TIEL_DEFAULT_URL = DEFAULT_URL  # old name, still imported by server.py and pipeline.py
TIEL_MODEL_ID = "auto"

# Older builds launched the developer's own llama-server from this folder. It is used only when it exists
# and no launcher is configured, so other machines never see it.
_LEGACY_LAUNCHER = Path(r"D:\llama Ternary Bonsai and tiel") / "tiel" / "tiel coder launcher.bat"
TIEL_LAUNCHER = _LEGACY_LAUNCHER

AI_PROVIDERS: Dict[str, Dict[str, str]] = {
    "llamacpp": {"name": "llama.cpp (llama-server)", "url": "http://127.0.0.1:8080", "model": "auto", "api_key": "",
                 "hint": "Start with: llama-server -m your-model.gguf --port 8080"},
    "ollama": {"name": "Ollama", "url": "http://127.0.0.1:11434", "model": "auto", "api_key": "",
               "hint": "Install Ollama, then run: ollama pull qwen2.5-coder:7b"},
    "lmstudio": {"name": "LM Studio", "url": "http://127.0.0.1:1234", "model": "auto", "api_key": "",
                 "hint": "In LM Studio open the Developer tab, load a model and press Start Server."},
    "koboldcpp": {"name": "KoboldCpp", "url": "http://127.0.0.1:5001", "model": "auto", "api_key": "",
                  "hint": "Run koboldcpp with your model; its OpenAI endpoint is on port 5001."},
    "jan": {"name": "Jan", "url": "http://127.0.0.1:1337", "model": "auto", "api_key": "",
            "hint": "In Jan open Settings > Local API Server and start it."},
    "vllm": {"name": "vLLM", "url": "http://127.0.0.1:8000", "model": "auto", "api_key": "",
             "hint": "Run: vllm serve <model> --port 8000"},
    "textgen": {"name": "text-generation-webui", "url": "http://127.0.0.1:5000", "model": "auto", "api_key": "",
                "hint": "Start text-generation-webui with the --api flag."},
    "localai": {"name": "LocalAI", "url": "http://127.0.0.1:8080", "model": "auto", "api_key": "",
                "hint": "Run the LocalAI container or binary; it listens on port 8080."},
    "gpt4all": {"name": "GPT4All", "url": "http://127.0.0.1:4891", "model": "auto", "api_key": "",
                "hint": "In GPT4All enable Settings > Enable Local API Server."},
    "custom": {"name": "Other OpenAI-compatible server", "url": "http://127.0.0.1:8080", "model": "auto", "api_key": "",
               "hint": "Any server with a /v1/chat/completions endpoint. Add an API key if it needs one."},
}
# Ports that Scan probes, with the server usually found there.
SCAN_PORTS: List[Tuple[int, str]] = [
    (8080, "llamacpp"), (8081, "llamacpp"), (8082, "llamacpp"), (8083, "llamacpp"), (11434, "ollama"),
    (1234, "lmstudio"), (5001, "koboldcpp"), (1337, "jan"), (8000, "vllm"), (5000, "textgen"), (4891, "gpt4all"),
]
_LEGACY_PROVIDER_KIND = {"tiel": "llamacpp", "bonsai": "llamacpp"}

_SETTINGS_KEYS = ("active_provider", "url", "model", "api_key", "temperature", "launcher", "setup_done", "online_references",
                  "auto_compact", "context_size", "low_vram_mode", "unload_webhook", "unload_command")


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def normalize_base_url(url: Optional[str]) -> str:
    """'localhost:1234/v1/' and 'http://127.0.0.1:1234/v1/chat/completions' both become 'http://localhost:1234'."""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    u = u.rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models", "/v1", "/api"):
        if u.lower().endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
    return u


def load_ai_settings() -> Dict[str, Any]:
    cfg: Dict[str, Any] = {}
    exists = SETTINGS_PATH.exists()
    if exists:
        try:
            cfg = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    out = {
        "active_provider": "auto",
        "url": "",
        "model": "auto",
        "api_key": "",
        "temperature": 0.35,
        "launcher": "",
        # A settings file from an older build that already names a server counts as set up.
        "setup_done": bool(exists and cfg.get("url")),
        "online_references": True,
        # Auto-compact: before each Copilot call, drop code already saved in files from earlier replies and trim the
        # oldest conversation so prompt + answer fit the model. context_size 0 = ask the server (llama.cpp /props).
        "auto_compact": True,
        "context_size": 0,
        # Low-VRAM Mode (8 GB GPUs): serialize GPU work through the GPU queue, lighter Blender bakes,
        # Ollama `keep_alive: 0`. Optional unload hook fired after a GPU batch finishes.
        "low_vram_mode": False,
        "unload_webhook": "",
        "unload_command": "",
    }
    out.update({k: v for k, v in cfg.items() if k in _SETTINGS_KEYS})
    out["url"] = normalize_base_url(out.get("url"))
    out["low_vram_mode"] = _as_bool(out.get("low_vram_mode"))
    out["unload_webhook"] = str(out.get("unload_webhook") or "").strip()
    out["unload_command"] = str(out.get("unload_command") or "").strip()
    providers = {k: dict(v) for k, v in AI_PROVIDERS.items()}
    for k, v in (cfg.get("providers") or {}).items():  # keep presets a user saved in an older build
        if k not in providers and isinstance(v, dict) and v.get("url"):
            providers[k] = {"name": v.get("name", k), "url": v["url"], "model": v.get("model", "auto"), "api_key": v.get("api_key", "")}
    out["providers"] = providers
    return out


def save_ai_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    cur = load_ai_settings()
    cur.update({k: v for k, v in settings.items() if k in _SETTINGS_KEYS and v is not None})
    cur["url"] = normalize_base_url(cur.get("url"))
    cur["model"] = (cur.get("model") or "auto").strip() or "auto"
    cur["low_vram_mode"] = _as_bool(cur.get("low_vram_mode"))
    cur["unload_webhook"] = str(cur.get("unload_webhook") or "").strip()
    cur["unload_command"] = str(cur.get("unload_command") or "").strip()
    stored = {k: cur[k] for k in _SETTINGS_KEYS if k in cur}
    SETTINGS_PATH.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    _KIND_CACHE.clear()
    _MODEL_CACHE.clear()
    return cur


def _get_json(url: str, timeout: float, api_key: str = "") -> Any:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    with _urlopen(urllib.request.Request(url, headers=headers, method="GET"), timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="ignore")
    return json.loads(body) if body.strip()[:1] in ("{", "[") else {"status": body.strip()}


def list_models(base_url: Optional[str] = None, api_key: Optional[str] = None, timeout: float = 3.0) -> List[str]:
    """Model ids the server offers: OpenAI /v1/models first, then Ollama's /api/tags."""
    cfg = load_ai_settings()
    url = normalize_base_url(base_url or cfg.get("url"))
    key = cfg.get("api_key", "") if api_key is None else api_key
    if not url:
        return []
    for path, pick in (("/v1/models", lambda d: [m.get("id") for m in d.get("data", []) if isinstance(m, dict)]),
                       ("/api/tags", lambda d: [m.get("name") or m.get("model") for m in d.get("models", []) if isinstance(m, dict)])):
        try:
            data = _get_json(url + path, timeout, key)
            ids = [i for i in pick(data) if i] if isinstance(data, dict) else []
            if ids:
                return ids
        except Exception:
            continue
    return []


_KIND_CACHE: Dict[str, str] = {}
_MODEL_CACHE: Dict[str, str] = {}
_NO_RESPONSE_FORMAT: set = set()  # servers that rejected response_format once
_NO_KEEP_ALIVE: set = set()  # servers that rejected the Ollama keep_alive field once


def detect_server_kind(base_url: str, timeout: float = 1.5) -> str:
    """'llamacpp', 'ollama', 'koboldcpp' or 'openai' (anything else). Cached per address."""
    url = normalize_base_url(base_url)
    if url in _KIND_CACHE:
        return _KIND_CACHE[url]
    kind = "openai"
    try:
        props = _get_json(url + "/props", timeout)
        if isinstance(props, dict) and ("default_generation_settings" in props or "total_slots" in props):
            kind = "llamacpp"
    except Exception:
        pass
    if kind == "openai":
        try:
            if "models" in _get_json(url + "/api/tags", timeout):
                kind = "ollama"
        except Exception:
            pass
    if kind == "openai":
        try:
            if "result" in _get_json(url + "/api/extra/version", timeout):
                kind = "koboldcpp"
        except Exception:
            pass
    _KIND_CACHE[url] = kind
    return kind


def resolve_model(base_url: str, model: Optional[str], api_key: str = "") -> str:
    """Use the configured model when the server has it; otherwise ('auto', empty, or not installed) its first model."""
    want = (model or "").strip()
    if want and want.lower() != "auto" and detect_server_kind(base_url) == "llamacpp":
        return want  # llama-server serves one model and accepts any name
    key = f"{base_url}|{want}"
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    ids = list_models(base_url, api_key, timeout=3.0)
    if want and want.lower() != "auto" and (not ids or want in ids):
        chosen = want
    else:
        chosen = ids[0] if ids else (want if want and want.lower() != "auto" else "local-model")
    _MODEL_CACHE[key] = chosen
    return chosen


def scan_local_servers(timeout: float = 0.8, extra_urls: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Probe the usual ports on this PC at once and return every AI server that answers, with its models."""
    from concurrent.futures import ThreadPoolExecutor
    targets = [(f"http://127.0.0.1:{p}", guess) for p, guess in SCAN_PORTS]
    for u in extra_urls or []:
        nu = normalize_base_url(u)
        if nu and all(nu != t[0] for t in targets):
            targets.append((nu, "custom"))

    def probe(t):
        url, guess = t
        import socket
        parts = urllib.parse.urlsplit(url)
        try:  # one cheap connect first: closed ports cost a single refusal instead of three HTTP tries
            with socket.create_connection((parts.hostname, parts.port or 80), timeout=timeout):
                pass
        except OSError:
            return None
        models = list_models(url, "", timeout=timeout)
        if not models:
            try:  # llama-server still loading its model answers /health with 503, or ok with no models listed
                h = _get_json(url + "/health", timeout)
                if not (isinstance(h, dict) and h.get("status") in ("ok", "loading model", "no slot available")):
                    return None
            except urllib.error.HTTPError as exc:
                if exc.code != 503:
                    return None
            except Exception:
                return None
        kind = detect_server_kind(url, timeout=timeout)
        preset = guess if kind == "openai" or guess == kind else kind
        if kind == "llamacpp" and guess in ("llamacpp", "localai"):
            preset = "llamacpp"
        return {"url": url, "provider": preset, "kind": kind, "name": AI_PROVIDERS.get(preset, AI_PROVIDERS["custom"])["name"],
                "models": models[:50], "loading": not models}

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        found = [r for r in pool.map(probe, targets) if r]
    return found


def check_tiel_status(base_url: Optional[str] = None, timeout: float = 2.5) -> Dict[str, Any]:
    """Is the configured AI server online? (name kept for older callers)"""
    cfg = load_ai_settings()
    url = normalize_base_url(base_url or cfg.get("url"))
    model = cfg.get("model") or "auto"
    provider = cfg.get("active_provider", "auto")
    base = {"url": url, "model": model, "provider": provider, "launcher_exists": _launcher_path(cfg) is not None,
            "setup_done": bool(cfg.get("setup_done"))}
    if not url:
        return {**base, "online": False, "status": "not configured"}
    for probe in (f"{url}/health", f"{url}/v1/models", f"{url}/api/tags"):
        try:
            data = _get_json(probe, timeout, cfg.get("api_key", ""))
            st = data.get("status", "ok") if isinstance(data, dict) else "ok"
            online = st in ("ok", "ready", "no slot available") or (isinstance(data, dict) and ("data" in data or "models" in data))
            if online:
                shown = model
                if not model or model.lower() == "auto":
                    try:
                        shown = resolve_model(url, model, cfg.get("api_key", ""))
                    except Exception:
                        shown = "local model"
                return {**base, "online": True, "status": str(st), "model": shown}
        except urllib.error.HTTPError as exc:
            if exc.code == 503:
                return {**base, "online": False, "status": "loading model"}
        except Exception:
            continue
    return {**base, "online": False, "status": "offline"}


def _launcher_path(cfg: Optional[Dict[str, Any]] = None) -> Optional[Path]:
    cfg = cfg or load_ai_settings()
    raw = (cfg.get("launcher") or "").strip().strip('"')
    if raw:
        p = Path(raw)
        return p if p.exists() else None
    return _LEGACY_LAUNCHER if _LEGACY_LAUNCHER.exists() else None


def launch_tiel_server() -> Dict[str, Any]:
    """Start the AI server with the launcher set in AI settings (a .bat, .cmd, .exe or shortcut)."""
    cfg = load_ai_settings()
    launcher = _launcher_path(cfg)
    if launcher is None:
        raise FileNotFoundError(
            "No AI launcher is set. Start your AI app yourself (Ollama, LM Studio, llama-server...), "
            "or choose its start-up file under AI Settings > Launcher."
        )
    import os
    if os.name == "nt":
        subprocess.Popen(["cmd.exe", "/c", "start", "", str(launcher)], cwd=str(launcher.parent), shell=False)
    else:
        subprocess.Popen([str(launcher)], cwd=str(launcher.parent))
    return {"launched": True, "launcher": str(launcher), "url": cfg.get("url") or DEFAULT_URL}


def _active_url(base_url: Optional[str], cfg: Dict[str, Any]) -> str:
    url = normalize_base_url(base_url or cfg.get("url"))
    if url:
        return url
    # Not set up yet: use the first server Scan finds and remember it.
    found = scan_local_servers()
    if not found:
        raise RuntimeError("No local AI server is set up. Open AI Settings and press Scan, or start Ollama / LM Studio / llama-server.")
    save_ai_settings({"url": found[0]["url"], "active_provider": found[0]["provider"], "model": "auto"})
    return found[0]["url"]


def _build_payload(url: str, mdl: str, system_prompt: str, user_content: Any, temperature: float,
                   max_tokens: int, stream: bool, json_mode: bool) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "model": mdl,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": stream,
    }
    if json_mode and url not in _NO_RESPONSE_FORMAT:
        payload["response_format"] = {"type": "json_object"}
    # Thinking models (Qwen3 and others) write long <think> traces first; llama-server can switch that off.
    kind = detect_server_kind(url)
    if kind == "llamacpp":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    # Low-VRAM Mode (8 GB GPUs): ask Ollama to unload the model from VRAM as soon as this request finishes.
    if kind == "ollama" and url not in _NO_KEEP_ALIVE:
        try:
            low_vram = _as_bool(load_ai_settings().get("low_vram_mode"))
        except Exception:
            low_vram = False
        if low_vram:
            payload["keep_alive"] = 0
    return payload


def _cut_middle(text: str, keep: int) -> str:
    """Shorten text to about `keep` characters, keeping the start (rules) and the end (latest content)."""
    if len(text) <= keep:
        return text
    head = int(keep * 0.6)
    tail = max(0, keep - head - 60)
    return text[:head] + "\n[... shortened to fit the model's context ...]\n" + (text[-tail:] if tail else "")


def _shrink_to_context(payload: Dict[str, Any], err_body: str) -> bool:
    """The prompt was bigger than the model's context (small local models: 8K-20K). Shorten the system
    prompt and the user text to fit and lower max_tokens, so the request still works instead of failing.
    True if the payload was changed. Understands llama.cpp (n_ctx / n_prompt_tokens) and OpenAI-style
    ("maximum context length is X tokens ... Y tokens") errors."""
    low = err_body.lower()
    if "context" not in low:
        return False
    n_ctx = n_prompt = 0
    try:
        d = json.loads(err_body).get("error") or {}
        n_ctx, n_prompt = int(d.get("n_ctx") or 0), int(d.get("n_prompt_tokens") or 0)
    except Exception:
        pass
    if not n_ctx:
        nums = [int(x) for x in re.findall(r"(\d{3,7})\s*tokens", err_body)]
        m = re.search(r"context (?:length|size|window)[^0-9]{0,30}(\d{3,7})", low)
        if m:
            n_ctx = int(m.group(1))
        others = [x for x in nums if x != n_ctx]
        n_prompt = max(others) if others else 0
    if not n_ctx:
        return False
    msgs = payload.get("messages") or []
    sys_t = msgs[0].get("content") if msgs else ""
    usr_t = msgs[1].get("content") if len(msgs) > 1 else ""
    total_chars = (len(sys_t) if isinstance(sys_t, str) else 0) + (len(usr_t) if isinstance(usr_t, str) else 0)
    if total_chars < 200:
        return False
    max_tok = int(payload.get("max_tokens") or 1024)
    max_tok = min(max_tok, max(256, n_ctx // 4))
    payload["max_tokens"] = max_tok
    budget_tokens = n_ctx - max_tok - 256
    est_prompt = n_prompt or total_chars // 3
    ratio = max(0.1, min(0.95, budget_tokens / max(1, est_prompt) * 0.92))
    keep = int(total_chars * ratio)
    if isinstance(sys_t, str) and isinstance(usr_t, str):
        # The user's request matters most: give it up to half of what is kept, the rules get the rest.
        usr_keep = min(len(usr_t), max(keep // 2, keep - len(sys_t)))
        msgs[1]["content"] = _cut_middle(usr_t, usr_keep)
        msgs[0]["content"] = _cut_middle(sys_t, max(400, keep - usr_keep))
    elif isinstance(sys_t, str):
        msgs[0]["content"] = _cut_middle(sys_t, max(400, keep))
    log_error("prompt shortened to fit context", f"n_ctx={n_ctx} prompt_tokens={n_prompt} kept_chars={keep}/{total_chars}")
    return True


def _strip_unsupported(url: str, payload: Dict[str, Any], err_body: str) -> bool:
    """A server that rejects an optional field gets the request again without it. True if something was removed."""
    low = err_body.lower()
    changed = False
    if "response_format" in payload and ("response_format" in low or "json" in low):
        payload.pop("response_format")
        _NO_RESPONSE_FORMAT.add(url)
        changed = True
    if "chat_template_kwargs" in payload and ("chat_template" in low or "extra" in low or "unrecognized" in low):
        payload.pop("chat_template_kwargs")
        _KIND_CACHE[url] = "openai"
        changed = True
    if "keep_alive" in payload and ("keep_alive" in low or "keep" in low or "extra" in low or "unrecognized" in low or "unknown" in low):
        payload.pop("keep_alive")
        _NO_KEEP_ALIVE.add(url)
        changed = True
    return changed


def chat_completion(
    system_prompt: str,
    user_content: Any,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: float = 0.35,
    max_tokens: int = 1800,
    timeout: float = 115.0,
    json_mode: bool = False,
) -> str:
    """Call an OpenAI-compatible /v1/chat/completions server (text or multimodal vision content)."""
    cfg = load_ai_settings()
    root = _active_url(base_url, cfg)
    url = f"{root}/v1/chat/completions"
    key = api_key if api_key is not None else cfg.get("api_key", "")
    mdl = model or resolve_model(root, cfg.get("model"), key)
    payload = _build_payload(root, mdl, system_prompt, user_content, temperature, max_tokens, False, json_mode)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    # Requests go one at a time in FIFO order: most local servers run a single slot. The GPU queue also
    # serializes AI work with Blender bakes and engine launches (and fires the unload hook when it drains).
    # Lock order: GPU slot first, then slot0.
    from .ai_memory import acquire_slot0
    loading_deadline = time.monotonic() + 180.0
    shrinks = 0
    with gpu_slot("Local AI chat"), acquire_slot0("chat_completion"):
        while True:
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
            try:
                with _urlopen(req, timeout=timeout) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
                    choice = parsed["choices"][0]
                    msg = choice.get("message") or {}
                    content = msg.get("content") or choice.get("text") or ""
                    if choice.get("finish_reason") == "length":
                        log_error("chat_completion truncated", f"URL={url} max_tokens={max_tokens} reply cut off")
                    return content
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="ignore")
                if exc.code == 503 and "loading" in err_body.lower() and time.monotonic() < loading_deadline:
                    time.sleep(5.0)
                    continue
                if exc.code in (400, 422) and _strip_unsupported(root, payload, err_body):
                    continue
                if exc.code in (400, 413, 422) and shrinks < 2 and _shrink_to_context(payload, err_body):
                    shrinks += 1
                    continue
                log_error("chat_completion HTTPError", f"URL={url} HTTP {exc.code}\n{err_body[:800]}")
                if exc.code == 404 and "model" in err_body.lower():
                    _MODEL_CACHE.clear()
                    raise RuntimeError(f"The AI server does not have the model '{mdl}'. Pick one in AI Settings.") from exc
                if exc.code in (401, 403):
                    raise RuntimeError("The AI server refused the request: check the API key in AI Settings.") from exc
                raise RuntimeError(f"AI HTTP {exc.code}: {err_body[:400]}") from exc
            except Exception as exc:
                log_error("chat_completion Exception", f"URL={url}\n{exc}")
                reason = getattr(exc, "reason", exc)
                if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(exc).lower():
                    raise RuntimeError(
                        f"The AI at {root} did not finish within {int(timeout)} seconds. It is running but busy or slow: "
                        "wait for other AI jobs to finish and try again, or pick a smaller/faster model in AI Settings."
                    ) from exc
                raise RuntimeError(f"Cannot reach the AI server at {root}: {exc}. Is it running?") from exc


def chat_completion_stream(
    system_prompt: str,
    user_content: Any,
    base_url: Optional[str] = None,
    temperature: float = 0.35,
    max_tokens: int = 1024,
    timeout: float = 180.0,
):
    """Live token streaming for the AI Copilot."""
    from .ai_memory import acquire_slot0
    cfg = load_ai_settings()
    root = _active_url(base_url, cfg)
    url = f"{root}/v1/chat/completions"
    key = cfg.get("api_key") or ""
    payload = _build_payload(root, resolve_model(root, cfg.get("model"), key), system_prompt, user_content,
                             temperature, max_tokens, True, False)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    with gpu_slot("Local AI stream"), acquire_slot0("copilot_stream"):
        for _attempt in range(4):
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
            try:
                resp = _urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="ignore")
                if _attempt < 3 and exc.code in (400, 422) and _strip_unsupported(root, payload, err_body):
                    continue
                if _attempt < 3 and exc.code in (400, 413, 422) and _shrink_to_context(payload, err_body):
                    continue
                raise RuntimeError(f"AI HTTP {exc.code}: {err_body[:400]}") from exc
            with resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
                        if delta:
                            yield delta
                    except Exception:
                        continue
            return


def test_ai_connection(base_url: Optional[str] = None, model: Optional[str] = None, api_key: Optional[str] = None) -> Dict[str, Any]:
    """Send one tiny request and report whether a real reply came back, how long it took and which model answered."""
    cfg = load_ai_settings()
    url = normalize_base_url(base_url or cfg.get("url"))
    key = cfg.get("api_key", "") if api_key is None else api_key
    if not url:
        return {"ok": False, "error": "No server address. Press Scan or type one."}
    models = list_models(url, key, timeout=3.0)
    try:
        mdl = resolve_model(url, model or cfg.get("model"), key)
        t0 = time.monotonic()
        reply = chat_completion("You are a connection test. Answer with one word.", "Reply with the word OK.",
                                base_url=url, model=mdl, api_key=key, temperature=0.0, max_tokens=24, timeout=90.0)
        secs = round(time.monotonic() - t0, 2)
        clean = re.sub(r"<think>.*?</think>", "", reply or "", flags=re.DOTALL | re.IGNORECASE).strip()
        return {"ok": bool(clean), "reply": clean[:120], "seconds": secs, "model": mdl, "models": models,
                "kind": detect_server_kind(url), "url": url,
                "error": "" if clean else "The server answered with an empty reply."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:400], "models": models, "url": url}


def _extract_code_block(text: str, lang: str = "python") -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    m = re.search(rf"```(?:{lang})?\s*\n(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if m:
        code = m.group(1).strip()
    else:
        m_any = re.search(r"```\s*\n(.*?)```", cleaned, flags=re.DOTALL)
        if m_any:
            code = m_any.group(1).strip()
        else:
            # Handle unclosed leading ```python fence
            code = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", cleaned)
            code = re.sub(r"\n?```\s*$", "", code).strip()
    # Final guard: strip any stray fence lines
    lines = [ln for ln in code.splitlines() if not ln.strip().startswith("```")]
    return "\n".join(lines).strip()


def _extract_json_block(text: str) -> Any:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    m = re.search(r"```(?:json)?\s*\n(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    raw = m.group(1).strip() if m else cleaned
    # Strip // comments and trailing commas for extra resilience
    raw = re.sub(r"//[^\n]*", "", raw)
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    start_obj, start_arr = raw.find("{"), raw.find("[")
    if start_obj == -1 and start_arr == -1:
        raise ValueError("No JSON object found in AI response.")
    if start_arr != -1 and (start_obj == -1 or start_arr < start_obj):
        body, close = raw[start_arr:], "]"
    else:
        body, close = raw[start_obj:], "}"
    try:
        return json.loads(body[: body.rfind(close) + 1])
    except json.JSONDecodeError as exc:
        fixed = _salvage_json_prefix(body)
        if fixed is None:
            raise
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            raise exc


def _salvage_json_prefix(body: str, min_keep: float = 0.3) -> Optional[str]:
    """Animation replies get cut off or break mid-way (a zombie lunge failed with "Expecting ',' delimiter"
    at char 2046). Keep everything up to the last value that closed cleanly before the first error and
    close the open brackets, so the clip keeps its complete keyframes instead of being thrown away."""
    stack, in_str, esc = [], False, False
    good = None  # (cut position, open-bracket stack after it)
    try:
        json.loads(body)
        return body
    except json.JSONDecodeError as exc:
        limit = exc.pos
    for i, ch in enumerate(body[:limit]):
        if in_str:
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
                break
            stack.pop()
            if stack:
                good = (i + 1, list(stack))
    if not good or good[0] < len(body) * min_keep:
        return None
    pos, rest = good
    head = body[:pos].rstrip().rstrip(",")
    return head + "".join(reversed(rest))


# ---------------------------------------------------------------------------
# System Prompts
# ---------------------------------------------------------------------------

SYSTEM_3D_CODE = """You are an expert procedural 3D game asset technical artist.
Write ONLY executable Python code (inside a single ```python ... ``` block) using the pre-injected `mb` (MeshBuilder).

Pre-injected variables:
- `mb`:
  - `mat = mb.add_material(name, rgb=(R,G,B), metallic=0.1, roughness=0.7, shade=1.0, emissive_rgb=None, emissive_strength=1.0)`
  - `mb.add_box(size=(sx,sy,sz), mat_idx=mat, pos=(x,y,z), rot=(rx,ry,rz), name="part", taper_top=(1.0, 1.0))`
  - `mb.add_cylinder(radius_top, radius_bot, height, mat_idx=mat, segments=16, pos=(x,y,z), rot=(rx,ry,rz), name="part")`
  - `mb.add_sphere(radius, mat_idx=mat, rings=10, sectors=16, pos=(x,y,z), rot=(rx,ry,rz), scale=(1,1,1), noise_amp=0.0, rng=rng, name="part")`
  - `mb.add_lathe(profile=[(r0,y0),(r1,y1),...], mat_idx=mat, segments=20, pos=(x,y,z), rot=(rx,ry,rz), name="part")`
- `np`, `math`, `rng`

Rules (Game-Ready PS2/PS3 Quality — MANDATORY):
1. Ground characters/props at Y=0. Characters ~1.75m tall facing +Z. Guns: barrel along -Z, grip down -Y.
2. NO disconnected "action-figure balloon" spheres or floating parts: use `add_lathe` and `taper_top` for organic anatomy and weld/overlap every joint, rail, sight, and trigger guard flush with zero air gaps.
3. Consolidate into 3-6 distinct PBR materials (NEVER 25+ flat single-color mats) with readable value contrast — avoid muddy near-black silhouettes; separate gunmetal `(72,82,95)`, polymer `(44,50,59)`, olive `(83,99,71)`, tan `(124,110,78)`.
4. Name rigid moving parts explicitly (`slide_`, `mag_`, `trigger_`, `barrel_`, `rifle_`, `helmet_`, `visor_`) so the rigger binds them 100% rigidly with zero rubber-bending!
5. No file I/O or external imports. Output ONLY ```python ... ```."""

SYSTEM_BLENDER_CODE = """You are a senior PS2/PS3 game artist writing Blender 5.2 `bpy` procedural 3D code.
Write ONLY concise, executable Blender Python code (under 70 lines, inside a single ```python ... ``` block).

Pre-injected Hand-Crafted PS2/PS3 helpers (DO NOT redefine them):
- `obj, vspec = build_ps2_humanoid(is_zombie=True)` -> builds continuous organic body, populates `SOCKETS`, and sets up automatic bone-heat rigging (`vspec`).
- `build_ps2_armor_set(style="spiked"|"tactical"|"knight"|"riot"|"hazmat", mat_primary=m1, mat_accent=m2)` -> mounts flush armor/pauldrons/spikes/helmets/packs onto `SOCKETS`.
- `attach_to_socket(socket_name, kind="box"|"cylinder"|"sphere"|"cone", size=(sx,sy,sz), offset=(0,0,0), rot_deg=(0,0,0), mat=mat, bevel_w=0.008)` -> attaches custom gear FLUSH onto any socket (`head`, `helmet`, `face`, `chest`, `back`, `waist`, `shoulder_l/r`, `forearm_l/r`, `hand_l/r`, `hip_l/r`, `knee_l/r`, `boot_l/r`).
- `obj, _ = build_ps2_weapon(kind="shotgun"|"rifle"|"smg"|"pistol"|"heavy_pistol"|"sniper"|"scar"|"vector"|"flamethrower")`  heavy_pistol = big .50 hand cannon built from a photo of the real Desert Eagle: brushed stainless slide and frame, black sights/hammer/trigger/safety/pins/under-rail, black stippled rubber grip, slotted muzzle brake, top rail, slanted serrations. It is already complete and already coloured: for a Desert Eagle write ONLY that one line (no grip, trigger, magazine or material code; extra lines that remake its parts are cut out). pistol = compact 9mm.
- `hands_obj = build_ps2_fps_hands(weapon_kind="pistol"|"rifle"|"shotgun")` -> adds gloved first-person viewmodel hands & tactical sleeves gripping the weapon (ONLY call if the user asks for FPS hands/viewmodel).
- `obj, _ = build_ps2_melee(kind="sword"|"axe"|"knife"|"hammer")` -> forged steel blade/axe head, crossguard, leather grip, pommel.
- `obj, _ = build_ps2_quadruped(kind="hound"|"wolf")` -> continuous 4-legged PS2/PS3 beast grounded at Z=0 + populates `SOCKETS` (`head`, `neck`, `back`, `chest`, `tail`).
- `obj, _ = build_ps2_vehicle(kind="car"|"police"|"ambulance"|"truck"|"tank"|"helicopter")` -> builds flush 3D vehicle (sedan, police cruiser, ambulance, armored truck, tank, or military extraction helicopter).
- `obj, _ = build_ps2_building(kind="bunker"|"watchtower"|"store"|"house"|"gas_station")` -> bunker, guard watchtower, explorable hollow store/house, or walk-through gas station canopy.
- `obj, _ = build_ps2_prop(kind="barrel"|"crate"|"medkit"|"ammo_box"|"grenade"|"streetlight"|"dumpster"|"hydrant"|"barrier"|"bench"|"traffic_light"|"turret")` -> everyday city & combat props (including deployable auto-sentry turret) grounded at Z=0.
- `obj, _ = build_ps2_foliage(kind="tree"|"dead_tree")` -> organic gnarled trunk + branches + foliage canopy grounded at Z=0.
- `make_handcrafted_material(name, base_rgb=[r,g,b], metallic=0.1, roughness=0.7, tex_kind="skin"|"cloth"|"metal"|"wood"|"leather", edge_wear=0.5, grime=0.6, bump_strength=0.45, emissive_rgb=None)`
- `add_part(name, kind="box"|"cylinder"|"sphere"|"cone", size=(...), loc=(x,y,z), rot_deg=(rx,ry,rz), mat=mat, bevel_w=0.006, segs=16)`

Rules (Game-Ready PS2/PS3 Quality — MANDATORY, Learned From Live Audits):
1. For ANY humanoid/soldier/knight/boss: ALWAYS start with `obj, vspec = build_ps2_humanoid(is_zombie=False)`.
   - `build_ps2_armor_set(style=...)` ALREADY builds the complete helmet, visor, chest plate, shoulders, belt, knee pads, and boots! NEVER duplicate them by slapping extra `attach_to_socket("head"/"chest"/"boot_l"/"boot_r")` spheres or boxes on top — that creates marshmallow heads and giant boot blocks! Only add 1-2 small unique details (e.g. NVG mount, radio antenna).
2. For ZOMBIES / UNDEAD: start with `obj, vspec = build_ps2_humanoid(is_zombie=True)`.
   - NEVER call `build_ps2_armor_set(...)` on a tattered/horror/civilian zombie unless the prompt explicitly asks for an ARMORED or SWAT zombie! Never cover glowing zombie eyes with a visor box!
3. If a character holds a gun: calling `build_ps2_weapon(kind="rifle"|"pistol"|"shotgun")` after `build_ps2_humanoid` automatically mounts the weapon into `hand_r` (do NOT rebuild the gun or place boxes at Z=0).
4. For standalone weapons: start with `build_ps2_weapon(...)`. Do NOT rebuild the slide, frame, or magazine or stack extra boxes under the grip unless specifically asked for an extended mag. The builder already has a whole magazine inside the grip (it slides out on reload) and a thin trigger blade (it pulls on fire). If you build your own gun, make the magazine a separate box narrower than the grip, and the trigger blade thinner than the trigger guard, or the reload and trigger animations will move the wrong parts.
5. For quadrupeds/beasts/hellhounds/wolves: ALWAYS start with `obj, _ = build_ps2_quadruped(kind="hound")` (already has glowing eyes, ears, fangs & spine spikes — NEVER stack duplicate eye spheres on `"head"`!; keep script under 15 lines!). For medkits/ammo boxes/crates/barrels: ALWAYS start with `obj, _ = build_ps2_prop(kind="medkit"|"ammo_box"|"crate"|"barrel")` (keep script under 15 lines!). For vehicles: ALWAYS start with `obj, _ = build_ps2_vehicle(kind="car"|"truck"|"tank")`.
6. Always use `make_handcrafted_material(..., edge_wear=0.5, grime=0.55, bump_strength=0.45)` with readable value contrast (never muddy near-black or flat untextured plastic) and beveled edges (`bevel_w >= 0.005`).
7. DO NOT call export/bake/render functions — the host runner automatically snaps any stray parts, Smart-UV unwraps, Cycles-bakes 1024px Diffuse+Normal+Roughness maps, rigs with `ARMATURE_AUTO`, renders EEVEE preview, and exports `.glb`.
8. Keep total code concise (under 45 lines). Output ONLY ```python ... ```."""

SYSTEM_2D_SPRITE_CODE = """You are an expert procedural 2D game artist.
Write ONLY fast, concise, executable Python code (30-55 lines, inside a single ```python ... ``` block) rendering a crisp transparent RGBA PIL Image assigned to `out_image`.
Pre-injected: `Image`, `ImageDraw`, `ImageFilter`, `np`, `math`, `rng`, `SIZE`, `PIXEL_ART`, `Painter`, `studio_sprite`, `draw_gun`, `draw_sword`, `draw_axe`, `draw_shield`.
Game-Ready 2D Quality Rules (MANDATORY):
1. FAST PATH FIRST: For characters, creatures, or weapon/item icons, start from `out_image = studio_sprite("description", SIZE)` or `P = Painter(SIZE)` (`P.ell`, `P.rrect`, `P.poly`, `draw_gun(P, x, y, length, angle_deg)` -> `out_image = P.img`) so your script stays under 25 lines and finishes in ~15 seconds!
2. For multi-layer animatable weapons/characters, you may assign `out_layers = {"body": img1, "weapon": img2, "slide": img3, "muzzle_flash": img4}` (each `SIZE×SIZE` RGBA).
3. NEVER render flat single-color shapes! Paint 3-tone directional lighting, metallic specular bevels, and a crisp 1px dark silhouette outline.
4. Keep code compact (<35 lines) with NO slow per-pixel Python double loops. Output ONLY ```python ... ```."""

SYSTEM_2D_TEXTURE_CODE = """You are an expert procedural PBR material artist.
Write ONLY concise executable Python code (under 60 lines, inside a single ```python ... ``` block) synthesizing a 100% seamless tileable PBR texture (`SIZE` x `SIZE`).

Pre-injected: `np`, `math`, `rng`, `SIZE` (int, e.g. 256 or 512), `gaussian_filter`, `tileable_fbm`, `tileable_voronoi`.
ALWAYS pass `SIZE` as the FIRST argument to `tileable_fbm` and `tileable_voronoi`:
```python
n = tileable_fbm(SIZE, base_freq=4, octaves=5, rng=rng)          # returns (SIZE, SIZE) float32 in [0,1]
f1, edge, cid = tileable_voronoi(SIZE, cells=8, rng=rng)         # each is (SIZE, SIZE) float32 in [0,1]
```
You MUST assign three float32 NumPy arrays in [0.0, 1.0]:
- `out_albedo`: shape `(SIZE, SIZE, 3)` float32 RGB
- `out_height`: shape `(SIZE, SIZE)` float32 heightfield
- `out_rough`: shape `(SIZE, SIZE)` float32 roughness map
Output ONLY ```python ... ```."""

SYSTEM_ANIMATION_JSON = """You are a technical game animator. Output ONLY a JSON object defining smooth, game-ready keyframe tracks for the provided skeleton bones.
Schema: {"name": "snake_case", "duration": 1.0, "fps": 12, "loop": true, "tracks": {"<bone>": [{"t": 0.0, "rot": [rx,ry,rz], "pos": [dx,dy,dz]}]}}
Rules:
- For 2D use rot [0,0,deg] and small normalized pos. For 3D use Euler deg [rx,ry,rz] and meters pos.
- For shooting clips: include trigger anticipation -> crisp recoil kick (tight 4-14 deg on character spine/arms, 12-20 deg on handgun root) + linear slide blowback (-0.08 to -0.12m on slide_bolt) -> damped recovery/follow-through.
- For reload clips: tilt weapon -> drop mag downward -> insert fresh mag -> rack slide_bolt -> return to aim.
- If loop=true, match last keyframe to first. Output ONLY valid JSON."""

SYSTEM_AUDIO_CODE = """You are an expert game audio DSP sound designer & synth composer.
Write ONLY concise executable Python code (under 55 lines, inside a single ```python ... ``` block) synthesizing a 44.1kHz mono audio signal assigned to `out_samples`.

Pre-injected variables (DO NOT import anything):
- `np`, `math`, `rng` (NumPy Generator)
- `SAMPLE_RATE` (44100), `DURATION` (float seconds), `N` (int sample count), `t` (`np.linspace(0, DURATION, N, endpoint=False)`)
- `lowpass(sig, cutoff_hz)` -> filtered 1D array
- `bandpass(sig, low_hz, high_hz)` -> filtered 1D array

Rules:
1. Layer transient attack + pitch/FM/harmonic body + filtered noise/ambience for rich PS2/PS3 game audio.
2. Assign a 1D float NumPy array of length `N` to `out_samples`.
3. Output ONLY ```python ... ```."""


def generate_asset_code_with_tiel(
    prompt: str,
    category: str,
    resolution: int = 512,
    pixel_art: bool = False,
    base_url: Optional[str] = None,
    error_feedback: Optional[str] = None,
    previous_code: Optional[str] = None,
    positive_prompt: str = "",
    negative_prompt: str = "",
    use_blender: bool = False,
    style_bible: Optional[Dict[str, Any]] = None,
) -> str:
    if category == "model_3d" and use_blender:
        sys_p = SYSTEM_BLENDER_CODE
        user_p = f"Create a high-detail Blender 3D game asset for: {prompt}"
    elif category == "model_3d":
        sys_p = SYSTEM_3D_CODE
        user_p = f"Create a detailed 3D game asset for: {prompt}"
    elif category == "texture_2d":
        sys_p = SYSTEM_2D_TEXTURE_CODE
        user_p = f"Create a seamless tileable PBR texture (SIZE={resolution}) for: {prompt}"
    else:
        sys_p = SYSTEM_2D_SPRITE_CODE
        user_p = f"Create a 2D game sprite/image (SIZE={resolution}, PIXEL_ART={pixel_art}) for: {prompt}"

    if positive_prompt and positive_prompt.strip():
        user_p += f"\n\nMUST INCLUDE / LOOK LIKE (Positive Prompt): {positive_prompt.strip()}"
    if negative_prompt and negative_prompt.strip():
        user_p += f"\n\nDO NOT INCLUDE / AVOID (Negative Prompt): {negative_prompt.strip()}"
    if style_bible and style_bible.get("enabled"):
        user_p += f"\n\nPROJECT STYLE BIBLE (strictly match): {json.dumps(style_bible)}"
    if category == "model_3d":
        # real sizes and parts of the named object (Wikipedia, cached; off with the "online_references" setting)
        try:
            from .online_reference import reference_sheet
            ref = reference_sheet(prompt, "model")
            if ref:
                user_p += "\n\n" + ref
        except Exception:
            pass

    retry_temp = 0.35
    if error_feedback and previous_code:
        is_syntax = "SyntaxError" in error_feedback or "was never closed" in error_feedback
        retry_temp = 0.15 if is_syntax else 0.25
        syntax_hint = "\nIMPORTANT: Check all parentheses (), brackets [], and quotes carefully — fix the exact SyntaxError line!" if is_syntax else ""
        user_p += (
            f"\n\nYour previous code failed with:\n{error_feedback}{syntax_hint}\n\n"
            f"Previous code:\n```python\n{previous_code}\n```\nFix it and return ONLY ```python ... ```."
        )

    # Inject topic skill (compacted for local 127.0.0.1/localhost models so prefill stays <1500 tokens & 6x faster!)
    skills_text = load_skill(category if category in SKILL_TOPICS else "sprite_2d")
    cfg_url = (base_url or load_ai_settings().get("url") or "").lower()
    is_local_llm = is_local_url(cfg_url) or not cfg_url
    if skills_text:
        if is_local_llm and len(skills_text) > 1800:
            # Hard-cap local skill injection to 1800 chars so prefill stays ~1100 tokens & never clogs 8GB GPU!
            idx_l = skills_text.find("## Learned From Live Studio Audits")
            skills_text = skills_text[idx_l : idx_l + 1800] if idx_l != -1 else skills_text[-1800:]
        sys_p = f"{sys_p}\n\n{skills_text}"

    # #2 Automatic Few-Shot Self-Training Memory: inject closest verified Attempt-1 win!
    try:
        from .ai_memory import retrieve_few_shot, repair_2d_ai_code
        few_shot = retrieve_few_shot(category, prompt, limit=1, max_chars=750)
        if few_shot:
            sys_p = f"{sys_p}\n\n## VERIFIED FEW-SHOT EXAMPLE\n```python\n{few_shot}\n```"
    except Exception:
        repair_2d_ai_code = lambda c: c

    # Room for a whole script: at 1100 tokens bonsai-27b's 2D sprites were cut off on all 3 attempts and fell
    # back to procedural ("'NoneType' object has no attribute 'paste'" after salvage dropped the tail).
    tok_cap = 1800
    reply = chat_completion(sys_p, user_p, base_url=base_url, temperature=retry_temp, max_tokens=tok_cap, timeout=180.0 if category == "model_3d" else 130.0)
    code = salvage_truncated_code(_extract_code_block(reply, lang="python"))
    if category in ("sprite_2d", "texture_2d"):
        code = repair_2d_ai_code(code)
    return code


def salvage_truncated_code(code: str, min_keep: float = 0.6) -> str:
    """A reply cut off at max_tokens ends mid-statement ("'(' was never closed"), and every retry hit the
    same wall (the AI's pickup truck failed 3x on line 47). Drop trailing lines until the script parses,
    keeping at least min_keep of it; the builders already made the body, so the tail is usually detail."""
    import ast as _ast
    try:
        _ast.parse(code)
        return code
    except SyntaxError:
        pass
    lines = code.rstrip().splitlines()
    floor = max(1, int(len(lines) * min_keep))
    for n in range(len(lines) - 1, floor - 1, -1):
        cand = "\n".join(lines[:n])
        try:
            _ast.parse(cand)
            return cand + "\n"
        except SyntaxError:
            continue
    return code


def refine_asset_code_with_ai(
    existing_code: str,
    edit_instruction: str,
    category: str,
    use_blender: bool = False,
    base_url: Optional[str] = None,
) -> str:
    """Iteratively edit an existing procedural asset script based on user chat feedback."""
    sys_p = SYSTEM_BLENDER_CODE if (category == "model_3d" and use_blender) else (
        SYSTEM_3D_CODE if category == "model_3d" else (SYSTEM_2D_TEXTURE_CODE if category == "texture_2d" else SYSTEM_2D_SPRITE_CODE)
    )
    user_p = (
        f"Modify the following existing procedural asset script according to the user's request.\n\n"
        f"User edit request: {edit_instruction}\n\n"
        f"Existing code:\n```python\n{existing_code}\n```\n\n"
        "Return ONLY the complete updated ```python ... ``` script."
    )
    skills_text = load_skill(category if category in SKILL_TOPICS else "sprite_2d")
    if skills_text:
        sys_p = f"{sys_p}\n\n{skills_text}"
    reply = chat_completion(sys_p, user_p, base_url=base_url, timeout=180.0)
    return _extract_code_block(reply, lang="python")


def vision_critique_and_refine(
    preview_image_path: Path,
    existing_code: str,
    original_prompt: str,
    category: str,
    use_blender: bool = False,
    base_url: Optional[str] = None,
    reference_image_path: Optional[Path] = None,
) -> Dict[str, str]:
    """Use multimodal vision (any model that accepts images) to visually inspect the render and improve the code.
    When reference_image_path is provided, sends both the rendered preview and the target reference photo
    for side-by-side silhouette, proportion, part, and material comparison."""
    b64 = base64.b64encode(preview_image_path.read_bytes()).decode("ascii")
    sys_p = SYSTEM_BLENDER_CODE if (category == "model_3d" and use_blender) else (
        SYSTEM_3D_CODE if category == "model_3d" else (SYSTEM_2D_TEXTURE_CODE if category == "texture_2d" else SYSTEM_2D_SPRITE_CODE)
    )
    has_ref = bool(reference_image_path and Path(reference_image_path).is_file())
    if has_ref:
        prompt_text = (
            f"Image 1 is the rendered preview of the asset you generated for: '{original_prompt}'.\n"
            "Image 2 is the user's target reference photo.\n"
            "1. Compare Image 1 directly against Image 2 (silhouette, proportions, part placement, colors, finishes) in 2-3 sentences.\n"
            "2. Then provide an IMPROVED complete ```python ... ``` script that fixes every mismatch against Image 2.\n\n"
            f"Current code:\n```python\n{existing_code}\n```"
        )
    else:
        prompt_text = (
            f"Look at this rendered preview of the asset you generated for: '{original_prompt}'.\n"
            "1. Briefly critique silhouette, proportions, colors, and details (2-3 sentences).\n"
            "2. Then provide an IMPROVED complete ```python ... ``` script that fixes every flaw.\n\n"
            f"Current code:\n```python\n{existing_code}\n```"
        )
    user_content = [
        {"type": "text", "text": prompt_text},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
    ]
    if has_ref:
        rp = Path(reference_image_path)
        ext = rp.suffix.lower().lstrip(".")
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}.get(ext, "image/png")
        ref_b64 = base64.b64encode(rp.read_bytes()).decode("ascii")
        user_content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{ref_b64}"}})
    skills_text = load_skill(category if category in SKILL_TOPICS else "sprite_2d")
    if skills_text:
        sys_p = f"{sys_p}\n\n{skills_text}"
    # Reading the image adds prompt time on local models.
    reply = chat_completion(sys_p, user_content, base_url=base_url, temperature=0.35, timeout=300.0)
    cleaned = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE).strip()
    code = _extract_code_block(cleaned, lang="python")
    critique = cleaned.split("```")[0].strip() or "Visual refinement applied."
    return {"critique": critique, "code": code}


def generate_animation_with_tiel(
    prompt: str,
    bones: List[Dict[str, Any]],
    dimension: str = "2d",
    duration: float = 1.0,
    fps: int = 12,
    loop: bool = True,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    bone_summary = [{"name": b["name"], "parent": b.get("parent")} for b in bones]
    user_p = (
        f"Dimension: {dimension.upper()}\nAnimation prompt: {prompt}\n"
        f"Duration: {duration}s, FPS: {fps}, Loop: {loop}\n"
        f"Skeleton bones: {json.dumps(bone_summary)}\n"
        "Return compact single-line JSON (no indentation, no comments). Use 4-7 keyframes per bone: "
        "only animate bones that should move, put sharp events (recoil kick, mag drop, slide snap) on their own keyframes, "
        "and keep every t between 0 and the duration."
    )
    anim_sys = SYSTEM_ANIMATION_JSON
    anim_skill = load_skill("animation")
    cfg_url = (base_url or load_ai_settings().get("url") or "").lower()
    is_local_llm = is_local_url(cfg_url) or not cfg_url
    if anim_skill:
        if is_local_llm and len(anim_skill) > 1800:
            idx_l = anim_skill.find("## Learned From Live Studio Audits")
            anim_skill = anim_skill[idx_l : idx_l + 1800] if idx_l != -1 else anim_skill[-1800:]
        anim_sys = anim_sys + "\n\n" + anim_skill
    bone_names = [b["name"] for b in bones]
    # Few-shot animation memory: a verified clip for a similar prompt on a similar skeleton
    mem_cat = f"animation_{dimension.lower()}"
    mem_key = f"{prompt} | bones: {' '.join(bone_names[:24])}"
    try:
        from .ai_memory import retrieve_few_shot
        shot = retrieve_few_shot(mem_cat, mem_key, limit=1, max_chars=1700)
        if shot:
            user_p += "\n\nA verified clip for a similar request (match its style and value ranges, not its exact numbers):\n" + shot
    except Exception:
        pass
    last_err = ""
    for attempt in range(3):
        msg = user_p if not last_err else f"{user_p}\n\nYour previous answer was rejected: {last_err}\nFix it and answer again."
        reply = chat_completion(anim_sys, msg, base_url=base_url, temperature=0.3, max_tokens=1400, json_mode=False)
        try:
            data = _extract_json_block(reply)
            out = sanitize_animation_json(data, bone_names, dimension, duration, fps, loop)
            # Auto-guard: CodeForge zombies already hold arms ~79 deg forward in bind pose —
            # prevent local LLMs from stacking -70 deg X-rotation on top during walk/shamble!
            pl = (prompt or "").lower()
            if dimension == "3d" and any(k in pl for k in ("zombie", "shamble", "undead")) and any(k in pl for k in ("walk", "shamble", "idle")):
                for ab in ("arm_l", "arm_r"):
                    for kf in out.get("tracks", {}).get(ab, []):
                        if isinstance(kf.get("rot"), list) and len(kf["rot"]) == 3 and kf["rot"][0] < -25.0:
                            kf["rot"][0] = round(max(-14.0, kf["rot"][0] * 0.18), 2)
            try:
                from .ai_memory import record_ai_win
                compact = json.dumps({"tracks": out.get("tracks", {})}, separators=(",", ":"))
                if len(compact) <= 1750:  # only whole clips; a cut-off JSON would teach broken syntax
                    record_ai_win(mem_cat, mem_key, compact, engine=f"ai-anim (attempt {attempt + 1})",
                                  score={0: 1.0, 1: 0.8}.get(attempt, 0.6))
            except Exception:
                pass
            return out
        except Exception as exc:  # bad JSON / no usable tracks -> ask again with the reason
            last_err = str(exc)[:300]
            try:
                from .ai_memory import record_ai_failure
                # Log the text around a JSON error, not just the reply's head, so the failing pattern is visible
                pos = getattr(exc, "pos", None)
                if pos is not None:
                    pos += max(0, (reply or "").find("{"))  # exc.pos counts from the JSON body's first brace
                snippet = (reply or "")[:600] if pos is None else "...AT ERROR: " + (reply or "")[max(0, pos - 300):pos + 120]
                record_ai_failure(mem_cat, prompt, last_err, snippet, attempt + 1)
            except Exception:
                pass
    raise ValueError(f"AI animation failed after 3 attempts: {last_err}")


def _fix_weapon_directions(tracks: Dict[str, List[Dict[str, Any]]]) -> None:
    """Mechanical parts only travel one way. Small models often flip a sign, so flip the whole track back.

    glTF weapon axes: slide/bolt/pump go BACK = +Z, the magazine drops = -Y, the trigger pulls = rot X negative.
    """
    def flip(bone: str, field: str, axis: int, want_positive: bool) -> None:
        keys = tracks.get(bone)
        if not keys:
            return
        vals = [k[field][axis] for k in keys]
        lo, hi = min(vals), max(vals)
        wrong = (abs(lo) > hi + 1e-4) if want_positive else (hi > abs(lo) + 1e-4)
        if wrong:
            for k in keys:
                k[field][axis] = round(-k[field][axis], 4) + 0.0

    flip("slide_bolt", "pos", 2, True)
    flip("pump", "pos", 2, True)
    flip("mag", "pos", 1, False)
    flip("trigger", "rot", 0, False)


def sanitize_animation_json(
    data: Any, bone_names: List[str], dimension: str, duration: float, fps: int, loop: bool
) -> Dict[str, Any]:
    """Make AI keyframe JSON safe to bake: known bones only, sorted in-range times, 3-vectors, closed loops."""
    if not isinstance(data, dict) or not isinstance(data.get("tracks"), dict):
        raise ValueError("JSON must be an object with a 'tracks' object keyed by bone name.")
    dur = float(duration)
    lookup = {n.lower(): n for n in bone_names}
    tracks: Dict[str, List[Dict[str, Any]]] = {}
    max_rot = 400.0
    max_pos = 1.5 if dimension == "3d" else 0.6
    for raw_name, keys in data["tracks"].items():
        name = lookup.get(str(raw_name).lower())
        if not name or not isinstance(keys, list):
            continue
        clean = []
        for k in keys:
            if not isinstance(k, dict):
                continue
            try:
                t = min(dur, max(0.0, float(k.get("t", 0.0))))
                rot = [float(v) for v in (list(k.get("rot") or [0, 0, 0]) + [0, 0, 0])[:3]]
                pos = [float(v) for v in (list(k.get("pos") or [0, 0, 0]) + [0, 0, 0])[:3]]
            except (TypeError, ValueError):
                continue
            rot = [max(-max_rot, min(max_rot, v)) for v in rot]
            pos = [max(-max_pos, min(max_pos, v)) for v in pos]
            clean.append({"t": round(t, 4), "rot": rot, "pos": pos})
        if not clean:
            continue
        clean.sort(key=lambda k: k["t"])
        dedup: List[Dict[str, Any]] = []
        for k in clean:
            if dedup and abs(dedup[-1]["t"] - k["t"]) < 1e-3:
                dedup[-1] = k
            else:
                dedup.append(k)
        if dedup[0]["t"] > 0.0:
            dedup.insert(0, {"t": 0.0, "rot": list(dedup[0]["rot"]), "pos": list(dedup[0]["pos"])})
        if loop:
            # Seamless loop: last key must equal the first, exactly at t == duration.
            if dedup[-1]["t"] < dur - 1e-3:
                dedup.append({"t": dur, "rot": list(dedup[0]["rot"]), "pos": list(dedup[0]["pos"])})
            else:
                dedup[-1] = {"t": dur, "rot": list(dedup[0]["rot"]), "pos": list(dedup[0]["pos"])}
        elif dedup[-1]["t"] < dur - 1e-3:
            dedup.append({"t": dur, "rot": list(dedup[-1]["rot"]), "pos": list(dedup[-1]["pos"])})
        tracks[name] = dedup
    if not tracks:
        raise ValueError(f"No usable tracks. Track keys must be bone names from: {bone_names}")
    if dimension != "2d":
        _fix_weapon_directions(tracks)
    name = re.sub(r"[^a-z0-9_]+", "_", str(data.get("name") or "anim").lower()).strip("_") or "anim"
    return {"name": name, "duration": dur, "fps": int(fps), "loop": bool(loop), "tracks": tracks}


def generate_audio_code_with_ai(
    prompt: str,
    duration: float = 1.2,
    seamless_loop: bool = False,
    base_url: Optional[str] = None,
    error_feedback: Optional[str] = None,
    previous_code: Optional[str] = None,
) -> str:
    """Ask the local AI to write custom NumPy/SciPy DSP synthesis code (`out_samples`)."""
    user_p = (
        f"Synthesize game audio / music (`DURATION={duration}s`, `seamless_loop={seamless_loop}`) for:\n"
        f"{prompt}\n"
        "Assign the 1D waveform array to `out_samples`."
    )
    try:
        from .online_reference import reference_sheet
        ref = reference_sheet(prompt, "audio")
        if ref:
            user_p += "\n\n" + ref + "\nMatch the real thing's sound (a bigger calibre is a deeper, longer, louder report)."
    except Exception:
        pass
    if error_feedback and previous_code:
        user_p += f"\n\nPrevious code failed with:\n{error_feedback}\n\nPrevious code:\n```python\n{previous_code}\n```\nFix it and return ONLY ```python ... ```."
    audio_sys = SYSTEM_AUDIO_CODE + "\n\n" + load_skill("audio_sfx")
    reply = chat_completion(audio_sys, user_p, base_url=base_url, temperature=0.35, max_tokens=1600)
    return _extract_code_block(reply, lang="python")
