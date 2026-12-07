"""Offline tests for the any-local-AI connection layer. Run: python tests/test_local_ai.py

A fake OpenAI-style server stands in for a real one: it lists models like Ollama, rejects response_format
with HTTP 400 (as some servers do) and answers chats. No real AI server is needed.
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="cf_ai_"))
os.environ["CODEFORGE_AI_SETTINGS"] = str(TMP / "ai_settings.json")

from generators import local_ai as L  # noqa: E402

passed = 0
seen = []


def check(cond, msg):
    global passed
    if not cond:
        raise AssertionError(msg)
    passed += 1


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "llama3.2:3b"}]})
        elif self.path == "/v1/models":
            self._send(200, {"object": "list", "data": [{"id": "qwen2.5-coder:7b"}, {"id": "llama3.2:3b"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(req)
        if "response_format" in req:
            self._send(400, {"error": {"message": "response_format is not supported"}})
        elif req.get("model") not in ("qwen2.5-coder:7b", "llama3.2:3b"):
            self._send(404, {"error": {"message": f"model '{req.get('model')}' not found"}})
        else:
            self._send(200, {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"

    # address clean-up and local-network detection
    check(L.normalize_base_url("localhost:1234/v1/") == "http://localhost:1234", "strips /v1 and adds http://")
    check(L.normalize_base_url(url + "/v1/chat/completions") == url, "strips the full endpoint path")
    check(L.is_local_url("http://192.168.1.20:11434") and L.is_local_url("172.20.0.5:8080") and not L.is_local_url("https://api.example.com"), "local network detection")

    # first run: no settings file -> not set up, no address
    cfg = L.load_ai_settings()
    check(cfg["setup_done"] is False and cfg["url"] == "" and "ollama" in cfg["providers"] and "koboldcpp" in cfg["providers"], f"fresh settings {cfg}")
    check(L.check_tiel_status()["status"] == "not configured", "status before setup")

    # an older settings file that names a server counts as set up and keeps its own presets
    (TMP / "ai_settings.json").write_text(json.dumps({"active_provider": "mine", "url": url + "/v1", "model": "llama3.2:3b",
                                                      "providers": {"mine": {"name": "My server", "url": url, "model": "x"}}}))
    cfg = L.load_ai_settings()
    check(cfg["setup_done"] and cfg["url"] == url and "mine" in cfg["providers"], "legacy settings file")

    # models, server kind, auto model choice
    check(L.list_models(url) == ["qwen2.5-coder:7b", "llama3.2:3b"], "model list")
    check(L.detect_server_kind(url) == "ollama", f"kind {L.detect_server_kind(url)}")
    check(L.resolve_model(url, "auto") == "qwen2.5-coder:7b", "auto picks the first model")
    check(L.resolve_model(url, "llama3.2:3b") == "llama3.2:3b", "keeps an installed model")
    check(L.resolve_model(url, "not-installed") == "qwen2.5-coder:7b", "falls back when the model is missing")

    # chat: response_format rejected once, retried without it; no llama.cpp-only fields sent to other servers
    seen.clear()
    out = L.chat_completion("sys", "hi", base_url=url, json_mode=True)
    check(out == "OK" and len(seen) == 2 and "response_format" not in seen[1], f"retry without response_format ({len(seen)} calls)")
    check(all("chat_template_kwargs" not in r for r in seen), "no chat_template_kwargs for a non-llama.cpp server")
    seen.clear()
    L.chat_completion("sys", "hi", base_url=url, json_mode=True)
    check(len(seen) == 1, "the server is remembered as not supporting response_format")

    # connection test and saving
    t = L.test_ai_connection(url, "auto")
    check(t["ok"] and t["reply"] == "OK" and t["model"] == "qwen2.5-coder:7b", f"connection test {t}")
    bad = L.test_ai_connection("http://127.0.0.1:9")
    check(not bad["ok"] and "Is it running" in bad["error"], f"unreachable server is reported: {bad}")
    saved = L.save_ai_settings({"url": url + "/v1/", "model": "", "setup_done": True, "providers": {"junk": {}}})
    stored = json.loads((TMP / "ai_settings.json").read_text())
    check(saved["url"] == url and stored["model"] == "auto" and "providers" not in stored, f"saved file {stored}")

    # scan finds the fake server when it is passed as an extra address
    found = L.scan_local_servers(extra_urls=[url])
    check(any(s["url"] == url and s["models"] for s in found), f"scan {found}")

    # the launcher is only what the settings name (or the old developer path when it exists)
    L.save_ai_settings({"launcher": str(TMP / "missing.bat")})
    try:
        L.launch_tiel_server()
        check(False, "a missing launcher must not start anything")
    except FileNotFoundError:
        check(True, "")
    srv.shutdown()
    print(f"test_local_ai: {passed} checks passed")


if __name__ == "__main__":
    main()
