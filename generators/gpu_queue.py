"""Serialized GPU task queue (Low-VRAM Mode) for 8 GB GPUs.

Local AI calls, Blender bakes and native engine launches all want the same GPU/VRAM. On an 8 GB
card two of them at once means an out-of-memory crash, so every heavy leaf operation runs through
this FIFO queue, one at a time. When the queue drains (a batch finishes) the optional unload hook
configured in AI Settings (`unload_webhook` / `unload_command`) is called once to free VRAM.

Leaf-only rule: never hold a slot while calling another function that also takes a slot
(no pipeline wrappers around `chat_completion`, Blender or engine launches) and always take the
GPU slot OUTSIDE `ai_memory.acquire_slot0` so the lock order stays GPU -> slot0.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from contextlib import contextmanager
from typing import Any, Callable, Deque, Dict, Iterator, Optional, Tuple


UNLOAD_WEBHOOK_TIMEOUT = 10.0
UNLOAD_COMMAND_TIMEOUT = 30.0


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _read_ai_settings() -> Dict[str, Any]:
    """Lazy import so `local_ai` can import this module at top level without a cycle."""
    try:
        from .local_ai import load_ai_settings
        return load_ai_settings()
    except Exception:
        return {}


def is_low_vram_mode(settings: Optional[Dict[str, Any]] = None) -> bool:
    cfg = settings if isinstance(settings, dict) else _read_ai_settings()
    return _as_bool(cfg.get("low_vram_mode"))


def _hooks_from(settings: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    cfg = settings if isinstance(settings, dict) else _read_ai_settings()
    return str(cfg.get("unload_webhook") or "").strip(), str(cfg.get("unload_command") or "").strip()


def _call_unload_webhook(url: str, reason: str) -> Dict[str, Any]:
    if not url.lower().startswith(("http://", "https://")):
        return {"ok": False, "status": 0, "error": "Unload webhook must start with http:// or https://"}
    body = json.dumps({
        "event": "gpu_queue_idle",
        "reason": reason,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "CodeForge-GPUQueue/1.0"},
        method="POST",
    )
    open_fn = urllib.request.urlopen
    try:
        from .local_ai import _urlopen as _local_urlopen  # bypasses system proxy for local/LAN hosts
        open_fn = _local_urlopen
    except Exception:
        pass
    try:
        with open_fn(req, timeout=UNLOAD_WEBHOOK_TIMEOUT) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            try:
                resp.read()
            except Exception:
                pass
        return {"ok": 200 <= code < 400, "status": code}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": int(exc.code or 0), "error": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)[:200]}


def _run_unload_command(command: str) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=UNLOAD_COMMAND_TIMEOUT,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[-300:],
            "stderr": (proc.stderr or "").strip()[-300:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": -1, "error": f"unload command timed out after {int(UNLOAD_COMMAND_TIMEOUT)}s"}
    except Exception as exc:
        return {"ok": False, "returncode": -1, "error": str(exc)[:200]}


def run_unload_hooks(reason: str = "idle", webhook: str = "", command: str = "") -> Dict[str, Any]:
    """Call the configured unload webhook and/or local unload command. Never raises.

    Returns {"ok", "configured", "reason", "at", "webhook": {...}|None, "command": {...}|None}.
    """
    if not webhook and not command:
        webhook, command = _hooks_from(_read_ai_settings())
    result: Dict[str, Any] = {
        "ok": True,
        "configured": bool(webhook or command),
        "reason": reason,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "webhook": None,
        "command": None,
    }
    if not result["configured"]:
        result["ok"] = False
        result["error"] = "No unload webhook or unload command is configured."
        return result
    if webhook:
        result["webhook"] = _call_unload_webhook(webhook, reason)
        if not result["webhook"].get("ok"):
            result["ok"] = False
    if command:
        result["command"] = _run_unload_command(command)
        if not result["command"].get("ok"):
            result["ok"] = False
    return result


class GPUTaskQueue:
    """FIFO serialized queue: exactly one ticket runs at a time; the rest wait in arrival order."""

    def __init__(
        self,
        name: str = "gpu",
        unload_idle_delay: float = 0.25,
        settings_getter: Optional[Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        self.name = name
        self._unload_idle_delay = max(0.0, float(unload_idle_delay))
        self._settings_getter = settings_getter
        self._cond = threading.Condition()
        self._next_ticket = 0
        self._serving = 0
        self._active_label: Optional[str] = None
        self._active_started: Optional[float] = None
        self._idle_since: Optional[float] = None
        self._served = 0
        self._recent: Deque[Dict[str, Any]] = deque(maxlen=12)
        self._unload_gen = 0
        self._pending_gen: Optional[int] = None
        self._handled_gen: Optional[int] = None
        self._pending_hooks: Tuple[str, str] = ("", "")
        self._worker_thread: Optional[threading.Thread] = None
        self._unload_running = False
        self._last_unload: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------ queue
    @contextmanager
    def slot(self, label: str = "GPU task") -> Iterator["GPUTaskQueue"]:
        """Wait for this thread's turn, run the caller's work exclusively, then release."""
        enqueued_at = time.monotonic()
        with self._cond:
            ticket = self._next_ticket
            self._next_ticket += 1
            # Wait for earlier tickets and for any in-flight unload hook to finish, so a hook never
            # runs at the same time as a new GPU task.
            while ticket != self._serving or self._unload_running:
                self._cond.wait()
            self._active_label = label
            self._active_started = time.monotonic()
            self._idle_since = None
            self._unload_gen += 1  # new work cancels any pending idle unload hook
        try:
            yield self
        finally:
            finished_at = time.monotonic()
            with self._cond:
                self._served += 1
                self._recent.append({
                    "task": label,
                    "seconds": round(finished_at - (self._active_started or finished_at), 3),
                    "waited_s": round(max(0.0, (self._active_started or finished_at) - enqueued_at), 3),
                    "finished_at": time.strftime("%H:%M:%S"),
                })
                self._active_label = None
                self._active_started = None
                self._serving += 1
                drained = self._serving >= self._next_ticket
                self._idle_since = finished_at if drained else None
                gen = self._unload_gen
                self._cond.notify_all()
            if drained:
                try:
                    self._maybe_schedule_unload(gen)
                except Exception:
                    pass

    def status(self) -> Dict[str, Any]:
        with self._cond:
            now = time.monotonic()
            active = self._active_label is not None
            waiting = max(0, self._next_ticket - self._serving - (1 if active else 0))
            active_for = round(now - self._active_started, 2) if active and self._active_started is not None else 0.0
            return {
                "busy": active,
                "active_task": self._active_label,
                "active_for_s": active_for,
                "waiting": waiting,
                "queued": waiting,
                "queue_depth": waiting + (1 if active else 0),
                "total_served": self._served,
                "recent": [dict(item) for item in self._recent],
            }

    # ---------------------------------------------------------------- unload
    def _hooks(self) -> Tuple[str, str]:
        try:
            cfg = self._settings_getter() if self._settings_getter else _read_ai_settings()
        except Exception:
            cfg = {}
        return _hooks_from(cfg if isinstance(cfg, dict) else {})

    def _maybe_schedule_unload(self, gen: int) -> None:
        webhook, command = self._hooks()
        if not webhook and not command:
            return
        start = False
        with self._cond:
            self._pending_gen = gen
            self._pending_hooks = (webhook, command)
            if self._worker_thread is None or not self._worker_thread.is_alive():
                self._worker_thread = threading.Thread(target=self._unload_loop, daemon=True, name="gpu-unload-hook")
                start = True
            self._cond.notify_all()
        if start:
            self._worker_thread.start()

    def _unload_loop(self) -> None:
        """Persistent daemon worker: waits for the queue to stay idle for the debounce delay, runs
        the hook once per drained batch, and restarts the delay if new GPU work arrives."""
        while True:
            with self._cond:
                while not (self._pending_gen is not None and self._pending_gen != self._handled_gen):
                    self._cond.wait()
                target_gen = self._pending_gen
                while True:
                    if self._active_label is not None or self._serving < self._next_ticket:
                        self._cond.wait()
                        continue
                    if self._pending_gen != target_gen:
                        break  # a newer batch drained while we were waiting
                    idle_since = self._idle_since if self._idle_since is not None else time.monotonic()
                    remaining = (idle_since + self._unload_idle_delay) - time.monotonic()
                    if remaining <= 0:
                        break
                    self._cond.wait(timeout=remaining)
                if self._pending_gen != target_gen:
                    continue
                webhook, command = self._pending_hooks
                self._unload_running = True
            try:
                result = run_unload_hooks(reason="batch_complete", webhook=webhook, command=command)
            except Exception as exc:  # hooks must never kill the worker thread
                result = {
                    "ok": False, "configured": True, "reason": "batch_complete",
                    "at": time.strftime("%Y-%m-%d %H:%M:%S"), "webhook": None, "command": None,
                    "error": str(exc)[:200],
                }
            with self._cond:
                self._unload_running = False
                self._handled_gen = target_gen
                self._last_unload = result
                self._cond.notify_all()

    def run_unload_now(self, reason: str = "manual") -> Dict[str, Any]:
        """Run the configured unload hook immediately (does not wait for the queue)."""
        webhook, command = self._hooks()
        return run_unload_hooks(reason=reason, webhook=webhook, command=command)

    def unload_state(self) -> Dict[str, Any]:
        webhook, command = self._hooks()
        with self._cond:
            running = self._unload_running
            last = dict(self._last_unload) if self._last_unload else None
        return {
            "configured": bool(webhook or command),
            "webhook": bool(webhook),
            "command": bool(command),
            "running": running,
            "last": last,
        }

    def wait_unload_idle(self, timeout: float = 5.0) -> bool:
        """Wait until every drained batch has had its unload hook handled (used by tests)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                pending = self._pending_gen is not None and self._pending_gen != self._handled_gen
                if not pending and not self._unload_running:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(timeout=min(0.05, remaining))


GLOBAL_GPU_QUEUE = GPUTaskQueue("gpu")


def gpu_slot(label: str = "GPU task") -> Any:
    """Serialize one heavy GPU leaf task through the global queue."""
    return GLOBAL_GPU_QUEUE.slot(label)


def get_gpu_queue_status() -> Dict[str, Any]:
    """Status for the header pill and GET /api/gpu-queue/status."""
    out = GLOBAL_GPU_QUEUE.status()
    out["low_vram_mode"] = is_low_vram_mode()
    out["unload"] = GLOBAL_GPU_QUEUE.unload_state()
    return out


def run_unload_hook(reason: str = "manual") -> Dict[str, Any]:
    """Run the configured unload hook right now through the global queue."""
    return GLOBAL_GPU_QUEUE.run_unload_now(reason)
