"""Phase 4 guard: stdlib MCP server smoke + live tool tests over stdio.

Run with: python -m pytest tests/test_mcp_server.py -q
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "tools" / "mcp_server.py"
EXPECTED_TOOLS = {
    "generate_game_asset",
    "list_generated_assets",
    "convert_level_to_bevy",
    "export_asset_to_game",
}


class McpProcess:
    """Line-delimited JSON-RPC client for `python tools/mcp_server.py`."""

    def __init__(self, output_dir: Path) -> None:
        env = os.environ.copy()
        env["CODEFORGE_OUTPUT_DIR"] = str(output_dir)
        env["CODEFORGE_EXPORT_DIR"] = str(output_dir / "_exports")
        env["PYTHONIOENCODING"] = "utf-8"
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._messages: "queue.Queue[dict]" = queue.Queue()
        self._stderr: list[str] = []
        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()
        self._next_id = 1

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._messages.put(json.loads(line))
            except json.JSONDecodeError:
                # Anything that is not a JSON-RPC message is a protocol violation; surface it.
                self._messages.put({"__stray_stdout__": line})

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr.append(line)

    def stderr_tail(self, limit: int = 2000) -> str:
        return "".join(self._stderr)[-limit:]

    def send_raw(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def send(self, obj: dict) -> None:
        self.send_raw(json.dumps(obj, ensure_ascii=False))

    def request(self, method: str, params: dict | None = None, timeout: float = 60.0) -> dict:
        msg_id = self._next_id
        self._next_id += 1
        payload: dict = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.send(payload)
        response = self.recv(timeout=timeout)
        assert response.get("id") == msg_id, f"unexpected response for {method}: {response}"
        return response

    def notify(self, method: str, params: dict | None = None) -> None:
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self.send(payload)

    def recv(self, timeout: float = 60.0) -> dict:
        try:
            msg = self._messages.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"MCP server did not answer in {timeout}s; stderr:\n{self.stderr_tail()}") from None
        assert "__stray_stdout__" not in msg, f"non-JSON output leaked to stdout: {msg['__stray_stdout__']!r}"
        if isinstance(msg, list):
            assert msg and all(isinstance(m, dict) and m.get("jsonrpc") == "2.0" for m in msg), f"bad batch: {msg}"
            return msg
        assert msg.get("jsonrpc") == "2.0", f"bad JSON-RPC envelope: {msg}"
        return msg

    def assert_no_pending(self, wait: float = 0.25) -> None:
        try:
            msg = self._messages.get(timeout=wait)
        except queue.Empty:
            return
        raise AssertionError(f"unexpected extra message from server: {msg}")

    def close(self) -> None:
        if self.proc.stdin is not None:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)


def _call_tool(client: McpProcess, name: str, arguments: dict, timeout: float = 120.0) -> dict:
    response = client.request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
    assert "result" in response, f"tools/call returned an RPC error: {response}"
    result = response["result"]
    assert isinstance(result.get("content"), list) and result["content"], result
    return result


def _tool_payload(result: dict) -> object:
    assert result["content"][0]["type"] == "text"
    return json.loads(result["content"][0]["text"])


def test_initialize_tools_list_and_notifications(tmp_path: Path) -> None:
    client = McpProcess(tmp_path / "out")
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest-smoke", "version": "1.0"},
            },
        )["result"]
        assert init["protocolVersion"] == "2025-03-26"
        assert init["serverInfo"]["name"] == "codeforge-studio"
        assert "tools" in init["capabilities"]

        # A notification must not produce a reply; the next message is the answer to ping.
        client.notify("notifications/initialized")
        pong = client.request("ping")
        assert pong["result"] == {}

        listed = client.request("tools/list")["result"]
        tools = {tool["name"]: tool for tool in listed["tools"]}
        assert set(tools) == EXPECTED_TOOLS
        for name, tool in tools.items():
            assert tool["description"], f"{name} needs a description"
            schema = tool["inputSchema"]
            assert schema["type"] == "object", name
            assert schema["properties"], name
        assert tools["generate_game_asset"]["inputSchema"]["required"] == ["prompt"]
        props = tools["generate_game_asset"]["inputSchema"]["properties"]
        assert {"prompt", "asset_type", "seed", "resolution", "engine"} <= set(props)
        assert props["seed"]["type"] == "integer"
        list_props = tools["list_generated_assets"]["inputSchema"]["properties"]
        assert {"category", "limit"} <= set(list_props)
        assert tools["convert_level_to_bevy"]["inputSchema"]["required"] == ["level_name"]
        export_props = tools["export_asset_to_game"]["inputSchema"]["properties"]
        assert {"asset_id", "game_dir", "engine_preset"} <= set(export_props)

        unknown = client.request("does/not/exist")
        assert unknown["error"]["code"] == -32601

        bad_tool = client.request("tools/call", {"name": "no_such_tool", "arguments": {}})
        assert bad_tool["error"]["code"] == -32602

        client.send_raw("{not json")
        parse_err = client.recv()
        assert parse_err["error"]["code"] == -32700
        assert parse_err["id"] is None

        client.assert_no_pending()
    finally:
        client.close()
    assert client.proc.returncode == 0, client.stderr_tail()


def test_list_generate_and_export_roundtrip(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    game_dir = tmp_path / "game"
    client = McpProcess(out_dir)
    try:
        client.request(
            "initialize",
            {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}},
        )
        client.notify("notifications/initialized")

        # Empty output folder first.
        empty = _tool_payload(_call_tool(client, "list_generated_assets", {"limit": 10}))
        assert empty == {"count": 0, "total": 0, "assets": []}

        # Real generation through the pipeline, isolated to tmp_path via CODEFORGE_OUTPUT_DIR.
        gen_result = _call_tool(
            client,
            "generate_game_asset",
            {
                "prompt": "pixel art health potion icon 64x64",
                "asset_type": "sprite_2d",
                "resolution": 64,
                "seed": 42,
                "engine": "procedural",
            },
        )
        assert gen_result["isError"] is False, gen_result
        manifest = _tool_payload(gen_result)
        asset_id = manifest["id"]
        assert manifest["spec"]["category"] == "sprite_2d", manifest["spec"]
        assert manifest["spec"]["seed"] == 42, manifest["spec"]
        assert manifest["files"].get("sprite"), manifest["files"]
        asset_dir = Path(manifest["asset_dir"])
        assert asset_dir.is_dir() and asset_dir.parent == out_dir.resolve(), asset_dir
        assert Path(manifest["recipe_path"]).is_file()
        assert manifest["recipe_path"].endswith("recipe.json")
        assert (asset_dir / manifest["files"]["sprite"]).is_file()

        listed = _tool_payload(_call_tool(client, "list_generated_assets", {"category": "sprite_2d", "limit": 5}))
        assert listed["count"] == 1 and listed["total"] == 1
        assert listed["assets"][0]["id"] == asset_id
        assert listed["assets"][0]["category"] == "sprite_2d"
        # A category filter that does not match returns nothing.
        other = _tool_payload(_call_tool(client, "list_generated_assets", {"category": "audio_sfx"}))
        assert other["count"] == 0

        # Export into a game subfolder with an engine helper preset.
        export_result = _call_tool(
            client,
            "export_asset_to_game",
            {
                "asset_id": asset_id,
                "game_dir": str(game_dir),
                "subfolder": "sprites",
                "engine_preset": "unity",
            },
        )
        assert export_result["isError"] is False, export_result
        exported = _tool_payload(export_result)
        dest = Path(exported["dest_dir"])
        assert dest == (game_dir / "sprites").resolve(), exported
        assert exported["engine_preset"] == "unity"
        copied = [Path(p) for p in exported["copied_files"]]
        assert copied and all(p.is_file() and p.parent == dest for p in copied), exported
        assert any(p.suffix == ".meta" for p in copied), f"unity preset should write .meta helpers: {copied}"
        assert any(p.name.endswith("_unity_setup.json") for p in copied), exported
        assert (dest / manifest["files"]["sprite"]).is_file()

        # Tool argument errors are reported in-band (isError true) with a clear message.
        bad = _call_tool(client, "generate_game_asset", {"asset_type": "sprite_2d"})
        assert bad["isError"] is True
        assert "prompt" in bad["content"][0]["text"]

        bad_id = _call_tool(client, "export_asset_to_game", {"asset_id": "../escape", "game_dir": str(game_dir)})
        assert bad_id["isError"] is True
        assert "asset_id" in bad_id["content"][0]["text"]

        client.assert_no_pending()
    finally:
        client.close()
    assert client.proc.returncode == 0, client.stderr_tail()


def test_bad_envelope_and_utf8(tmp_path: Path) -> None:
    client = McpProcess(tmp_path / "out")
    try:
        # A single-item batch is answered as a batch.
        client.send_raw(json.dumps([{"jsonrpc": "2.0", "id": 1, "method": "ping"}]))
        batch = client.recv()
        assert isinstance(batch, list) and batch[0]["id"] == 1 and batch[0]["result"] == {}

        # Non-object params are rejected as invalid params.
        client.send({"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": []})
        bad_params = client.recv()
        assert bad_params["id"] == 9 and bad_params["error"]["code"] == -32602

        # Wrong protocol version is an invalid request.
        client.send({"jsonrpc": "1.0", "id": 10, "method": "ping"})
        bad_env = client.recv()
        assert bad_env["error"]["code"] == -32600

        # Non-ASCII arguments survive the UTF-8 stdio round trip.
        unicode_call = _call_tool(client, "list_generated_assets", {"category": "模型_texture"})
        assert unicode_call["isError"] is False, unicode_call
        assert json.loads(unicode_call["content"][0]["text"])["count"] == 0
        client.assert_no_pending()
    finally:
        client.close()


def test_server_is_stdlib_only() -> None:
    import ast

    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    allowed = {
        "__future__",
        "ast",
        "contextlib",
        "json",
        "sys",
        "traceback",
        "pathlib",
        "typing",
        "os",
        "generators",
        "re",
        "time",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed, f"non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in allowed, f"non-stdlib import: {node.module}"
    source = SERVER.read_text(encoding="utf-8")
    for tool_name in EXPECTED_TOOLS:
        assert f'"{tool_name}"' in source
