"""Live end-to-end test of the AI Copilot Chatbot (/api/ai/chat) powered by Ternary Bonsai 27B."""

from __future__ import annotations

import json
import time
import urllib.request


def post_chat(msg: str):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.time()
    payload = {
        "messages": [{"role": "user", "content": msg}],
        "current_asset_id": None,
        "active_tab": "generate",
        "project_id": "default",
    }
    req = urllib.request.Request(
        "http://127.0.0.1:8787/api/ai/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=120) as r:
        return round(time.time() - t0, 2), json.loads(r.read().decode("utf-8"))


def main() -> None:
    print("=== TEST 1: Copilot Help Question ===")
    dt1, r1 = post_chat("How do I use 2-bone IK and Weight Heatmap in the Rig tab?")
    print(f"Time: {dt1}s | howto_chars: {r1['howto_loaded']['chars']}")
    print("Reply:", r1["reply"][:360])
    assert any(k in r1["reply"].lower() for k in ("ik", "rig", "heatmap", "bone"))

    print("\n=== TEST 2: Copilot Full Studio Control (Chained Actions) ===")
    dt2, r2 = post_chat(
        "Make a 3D explosive red oil barrel using procedural mode and also generate a heavy shotgun blast sound effect for me"
    )
    print(f"Time: {dt2}s | Actions executed: {len(r2['actions_executed'])}")
    print("Reply:", r2["reply"][:260])
    for a in r2["actions_executed"]:
        print("  ACTION:", a)
    assert len(r2["actions_executed"]) >= 2, f"Expected >=2 actions, got {r2['actions_executed']}"
    assert all(a["ok"] for a in r2["actions_executed"]), f"Action failed: {r2['actions_executed']}"
    assert len(r2["updated_assets"]) >= 2
    print("\n=== ALL LIVE AI COPILOT CHATBOT TESTS PASSED! ===")


if __name__ == "__main__":
    main()
