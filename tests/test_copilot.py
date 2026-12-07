"""Automated test for 'how to for ai.md' auto-loading and AI Studio Copilot chained control."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server
from generators.ai_copilot import execute_studio_actions, load_ai_howto, parse_studio_actions


def main() -> None:
    text, path = load_ai_howto()
    assert "CodeForge Studio Pro" in text and "<studio_action>" in text
    print(f"[PASS] how to for ai.md loaded: {path} ({len(text)} chars)")

    sample_ai_reply = (
        "Sure! Building your 3D zombie, rigging it, animating a walk cycle, generating LODs, and making a shotgun SFX.\n"
        '<studio_action>{"action": "generate_asset", "args": {"prompt": "zombie", "positive_prompt": "heavy toxic brute", "mode": "model_3d"}}</studio_action>\n'
        '<studio_action>{"action": "auto_rig_asset", "args": {"asset_id": "$LAST", "preset": "zombie"}}</studio_action>\n'
        '<studio_action>{"action": "animate_asset", "args": {"asset_id": "$LAST", "prompt": "zombie shambling walk cycle"}}</studio_action>\n'
        '<studio_action>{"action": "generate_lods", "args": {"asset_id": "$LAST"}}</studio_action>\n'
        '<studio_action>{"action": "generate_asset", "args": {"prompt": "heavy shotgun blast", "mode": "audio_sfx"}}</studio_action>\n'
    )

    visible, actions = parse_studio_actions(sample_ai_reply)
    assert len(actions) == 5 and "<studio_action>" not in visible
    with tempfile.TemporaryDirectory() as tmp:
        res = execute_studio_actions(actions, output_root=Path(tmp))
        assert all(a["ok"] for a in res["actions_executed"]), res["actions_executed"]
        assert len(res["updated_assets"]) == 5
        print("[PASS] AI Copilot executed 5 chained Studio actions:")
        for a in res["actions_executed"]:
            print("  -", a["summary"])

    routes = {r.path for r in server.app.routes}
    for ep in ("/api/ai/howto", "/api/ai/prime", "/api/ai/chat"):
        assert ep in routes, f"Missing {ep}"
    print("[PASS] Copilot API endpoints registered:", ["/api/ai/howto", "/api/ai/prime", "/api/ai/chat"])
    print("\nALL AI COPILOT TESTS PASSED!")


if __name__ == "__main__":
    main()
