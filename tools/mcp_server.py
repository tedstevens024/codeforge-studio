#!/usr/bin/env python3
"""CodeForge Studio MCP server (Model Context Protocol, stdio transport, standard library only).

Speaks newline-delimited JSON-RPC 2.0 on stdin/stdout so AI coding agents can generate assets,
list them, convert Map Maker levels to native Bevy scenes and export assets into a game folder.

    python tools/mcp_server.py
"""

from __future__ import annotations

import json
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVER_NAME = "codeforge-studio"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = SUPPORTED_PROTOCOLS[0]

ASSET_TYPES = (
    "auto",
    "model_3d",
    "sprite_2d",
    "texture_2d",
    "layered_2d",
    "tileset_2d",
    "vfx_2d",
    "audio_sfx",
)
ENGINES = ("procedural", "tiel", "blender_ai")
EXPORT_PRESETS = ("raw", "godot", "unity", "unreal", "threejs")

# Kept on one line: the stdio transport requires every message to fit on a single line.
_SERVER_INSTRUCTIONS = (
    "CodeForge Studio generates 2D/3D game assets, converts Map Maker levels into native "
    "Bevy scenes with Luau survival scripts, and exports assets into a game folder."
)

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "generate_game_asset",
        "description": (
            "Generate a game asset from a natural-language prompt with CodeForge Studio's "
            "procedural pipeline. Returns the generated file paths and the recipe manifest."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "What to generate, e.g. 'pixel art medkit icon 64x64'.",
                },
                "asset_type": {
                    "type": "string",
                    "enum": list(ASSET_TYPES),
                    "default": "auto",
                    "description": "Asset category; 'auto' detects it from the prompt.",
                },
                "seed": {
                    "type": "integer",
                    "description": "Deterministic random seed; the same prompt + seed recreates the asset.",
                },
                "resolution": {
                    "type": "integer",
                    "description": "Target resolution in pixels (e.g. 64, 256, 512, 1024).",
                },
                "engine": {
                    "type": "string",
                    "enum": list(ENGINES),
                    "default": "procedural",
                    "description": "Generation engine: procedural (offline), tiel (local AI) or blender_ai.",
                },
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_generated_assets",
        "description": (
            "List assets already generated in the CodeForge Studio output folder, newest first, "
            "with an optional category filter and limit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "Only return assets in this category (e.g. model_3d, sprite_2d, texture_2d, audio_sfx).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Maximum number of assets to return.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "convert_level_to_bevy",
        "description": (
            "Convert a Map Maker level (levels/<name>.level.json) into a native Bevy scene "
            "(scenes/<name>.json) plus a companion Luau survival script (scripts/<name>_survival.lua)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "level_name": {
                    "type": "string",
                    "description": "Map Maker level name (the part before .level.json) or a path to a level JSON file.",
                },
                "scene_name": {
                    "type": "string",
                    "description": "Optional output scene name; defaults to the level name.",
                },
                "write_script": {
                    "type": "boolean",
                    "default": True,
                    "description": "Also write the companion Luau survival script.",
                },
            },
            "required": ["level_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "export_asset_to_game",
        "description": (
            "Export a generated asset into a game folder, optionally writing engine-specific "
            "helper files (Godot, Unity, Unreal or Three.js)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_id": {
                    "type": "string",
                    "description": "ID of a generated asset (see list_generated_assets).",
                },
                "game_dir": {
                    "type": "string",
                    "description": "Destination game folder; defaults to the configured export folder.",
                },
                "subfolder": {
                    "type": "string",
                    "description": "Optional subfolder inside the game folder (e.g. assets/props).",
                },
                "engine_preset": {
                    "type": "string",
                    "enum": list(EXPORT_PRESETS),
                    "default": "raw",
                    "description": "Engine helper preset: raw, godot, unity, unreal or threejs.",
                },
            },
            "required": ["asset_id"],
            "additionalProperties": False,
        },
    },
]


# ---------------------------------------------------------------------------
# Argument helpers
# ---------------------------------------------------------------------------

def _require_str(args: Dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' is required and must be a non-empty string")
    return value.strip()


def _optional_str(args: Dict[str, Any], key: str) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string")
    return value.strip()


def _optional_int(args: Dict[str, Any], key: str, minimum: Optional[int] = None) -> Optional[int]:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"'{key}' must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"'{key}' must be >= {minimum}")
    return value


def _optional_bool(args: Dict[str, Any], key: str, default: bool) -> bool:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be a boolean")
    return value


def _choice(args: Dict[str, Any], key: str, choices: tuple, default: str) -> str:
    value = _optional_str(args, key).lower() or default
    if value not in choices:
        raise ValueError(f"'{key}' must be one of: {', '.join(choices)}")
    return value


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------

@contextmanager
def _stdout_to_stderr() -> Iterator[None]:
    """Generators may print progress; keep the protocol stream free of non-MCP output."""
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        yield
    finally:
        sys.stdout = real_stdout


def _tool_generate_game_asset(args: Dict[str, Any]) -> Dict[str, Any]:
    prompt = _require_str(args, "prompt")
    asset_type = _choice(args, "asset_type", ASSET_TYPES, "auto")
    engine = _choice(args, "engine", ENGINES, "procedural")
    seed = _optional_int(args, "seed")
    resolution = _optional_int(args, "resolution", minimum=8)
    if resolution is not None and resolution > 4096:
        raise ValueError("'resolution' must be <= 4096")

    with _stdout_to_stderr():
        from generators.pipeline import OUTPUT_DIR, generate_from_prompt

        manifest = generate_from_prompt(
            prompt=prompt,
            mode=asset_type,
            resolution=resolution,
            seed=seed,
            engine=engine,
        )
        asset_dir = OUTPUT_DIR / str(manifest.get("id") or "")
        result = dict(manifest)
        result["asset_dir"] = str(asset_dir)
        result["recipe_path"] = str(asset_dir / "recipe.json")
        return result


def _tool_list_generated_assets(args: Dict[str, Any]) -> Dict[str, Any]:
    category = _optional_str(args, "category").lower()
    limit = _optional_int(args, "limit", minimum=1)
    if limit is None:
        limit = 50
    limit = min(limit, 500)

    with _stdout_to_stderr():
        from generators.pipeline import list_generated_assets

        manifests = list_generated_assets()

    if category:
        manifests = [
            m
            for m in manifests
            if str((m.get("spec") or {}).get("category") or "").lower() == category
        ]
    assets = []
    for m in manifests[:limit]:
        spec = m.get("spec") or {}
        assets.append(
            {
                "id": m.get("id"),
                "category": spec.get("category"),
                "prompt": spec.get("prompt", ""),
                "seed": m.get("seed", spec.get("seed")),
                "engine": m.get("engine"),
                "created_at": m.get("created_at"),
                "preview_file": m.get("preview_file", ""),
                "files": m.get("files") or {},
            }
        )
    return {"count": len(assets), "total": len(manifests), "assets": assets}


def _tool_convert_level_to_bevy(args: Dict[str, Any]) -> Dict[str, Any]:
    level_name = _require_str(args, "level_name")
    scene_name = _optional_str(args, "scene_name")
    write_script = _optional_bool(args, "write_script", True)
    if ".." in scene_name or "/" in scene_name or "\\" in scene_name:
        raise ValueError("'scene_name' must be a plain name without path separators")

    with _stdout_to_stderr():
        from generators.level_to_bevy import convert_level_to_bevy

        return convert_level_to_bevy(
            level_name,
            scene_name=scene_name or None,
            write_script=write_script,
        )


def _tool_export_asset_to_game(args: Dict[str, Any]) -> Dict[str, Any]:
    asset_id = _require_str(args, "asset_id")
    game_dir = _optional_str(args, "game_dir")
    subfolder = _optional_str(args, "subfolder")
    preset = _choice(args, "engine_preset", EXPORT_PRESETS, "raw")
    if ".." in asset_id or "/" in asset_id or "\\" in asset_id:
        raise ValueError("'asset_id' must be a plain asset id")
    if ".." in subfolder:
        raise ValueError("'subfolder' must stay inside the game folder")

    with _stdout_to_stderr():
        from generators.pipeline import (
            DEFAULT_GAME_DIR,
            OUTPUT_DIR,
            _load_manifest,
            export_asset_to_folder,
        )

        base = Path(game_dir).expanduser() if game_dir else Path(DEFAULT_GAME_DIR)
        target = base / subfolder if subfolder else base
        asset_dir, manifest = _load_manifest(asset_id, OUTPUT_DIR)
        res = export_asset_to_folder(asset_id, target, engine_preset=preset, output_root=OUTPUT_DIR)
        res = dict(res)
        res["asset_id"] = manifest.get("id", asset_id)
        res["asset_dir"] = str(asset_dir)
        return res


_HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "generate_game_asset": _tool_generate_game_asset,
    "list_generated_assets": _tool_list_generated_assets,
    "convert_level_to_bevy": _tool_convert_level_to_bevy,
    "export_asset_to_game": _tool_export_asset_to_game,
}


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP protocol
# ---------------------------------------------------------------------------

def _error_response(msg_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def _result_response(msg_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _tool_text_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


class McpServer:
    """Stateless MCP request handler; transport lives in `serve_stdio`."""

    def __init__(self, name: str = SERVER_NAME, version: str = SERVER_VERSION) -> None:
        self.name = name
        self.version = version
        self.protocol_version = DEFAULT_PROTOCOL

    def handle(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error_response(None, -32600, "Invalid Request")
        method = message.get("method")
        is_notification = "id" not in message
        msg_id = message.get("id")
        if not isinstance(method, str):
            if is_notification:
                return None
            return _error_response(msg_id, -32600, "Invalid Request")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            if is_notification:
                return None
            return _error_response(msg_id, -32602, "Invalid params: params must be an object")

        try:
            result = self._dispatch(method, params)
        except _RpcError as exc:
            if is_notification:
                return None
            return _error_response(msg_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # defensive: never let one request kill the loop
            traceback.print_exc(file=sys.stderr)
            if is_notification:
                return None
            return _error_response(msg_id, -32603, f"Internal error: {exc}")

        if is_notification:
            return None
        return _result_response(msg_id, result)

    def _dispatch(self, method: str, params: Dict[str, Any]) -> Any:
        if method == "initialize":
            requested = params.get("protocolVersion")
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOLS:
                self.protocol_version = requested
            return {
                "protocolVersion": self.protocol_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
                "instructions": _SERVER_INSTRUCTIONS,
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return self._call_tool(params)
        if method.startswith("notifications/"):
            return None
        raise _RpcError(-32601, f"Method not found: {method}")

    def _call_tool(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or name not in _HANDLERS:
            raise _RpcError(-32602, f"Unknown tool: {name!r}")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise _RpcError(-32602, "Invalid params: 'arguments' must be an object")
        try:
            payload = _HANDLERS[name](arguments)
        except Exception as exc:
            return _tool_text_result(f"{type(exc).__name__}: {exc}", is_error=True)
        return _tool_text_result(payload)


class _RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _write_message(out_stream: Any, payload: Any) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out_stream.write(line + "\n")
    out_stream.flush()


def serve_stdio(stdin: Any = None, stdout: Any = None) -> None:
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    server = McpServer()
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_message(out_stream, _error_response(None, -32700, f"Parse error: {exc}"))
            continue
        if isinstance(message, list):
            if not message:
                _write_message(out_stream, _error_response(None, -32600, "Invalid Request"))
                continue
            responses = [r for r in (server.handle(item) for item in message) if r is not None]
            if responses:
                _write_message(out_stream, responses)
            continue
        response = server.handle(message)
        if response is not None:
            _write_message(out_stream, response)


def main() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    serve_stdio()


if __name__ == "__main__":
    main()
