"""Talk to the Studio Copilot from a terminal, inside one workspace, without changing the
workspace the Studio window has open.

    python tools/copilot_cli.py --workspace deadline_native_port "Write config.lua from ..."
    python tools/copilot_cli.py --workspace deadline_native_port --file prompt.txt
    python tools/copilot_cli.py --workspace deadline_native_port --reset

The conversation is kept in <workspace>/copilot_history.json (last turns are sent each time)
and every turn is appended to <workspace>/copilot_log.md so a person can review what the AI did.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from generators.ai_copilot import copilot_chat  # noqa: E402
from generators.workspaces import get_workspace_paths, use_workspace  # noqa: E402


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("message", nargs="?", default="")
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--file", help="read the message from this file")
    ap.add_argument("--tab", default="engine")
    ap.add_argument("--reset", action="store_true", help="forget the conversation history")
    ap.add_argument("--keep", type=int, default=3, help="how many earlier messages to send")
    a = ap.parse_args()

    paths = get_workspace_paths(a.workspace)
    hist_p = paths["root"] / "copilot_history.json"
    log_p = paths["root"] / "copilot_log.md"
    if a.reset:
        hist_p.unlink(missing_ok=True)
        print("history cleared")
        if not (a.message or a.file):
            return 0
    msg = Path(a.file).read_text(encoding="utf-8") if a.file else a.message
    if not msg.strip():
        print("no message", file=sys.stderr)
        return 2
    history = json.loads(hist_p.read_text(encoding="utf-8")) if hist_p.exists() else []
    history.append({"role": "user", "content": msg})

    t0 = time.time()
    with use_workspace(a.workspace):
        res = copilot_chat(history[-a.keep:], active_tab=a.tab)
    reply = res.get("reply", "")
    acts = res.get("actions_executed") or []
    # Remember what happened so the next turn knows (action results included).
    summary = "\n".join(f"[{r.get('action')}: {'OK' if r.get('ok') else 'FAILED'}] {str(r.get('summary', ''))[:1500]}" for r in acts)
    history.append({"role": "assistant", "content": reply + (("\n\nSTUDIO RESULTS:\n" + summary) if summary else "")})
    hist_p.write_text(json.dumps(history[-40:], indent=1), encoding="utf-8")

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with log_p.open("a", encoding="utf-8") as f:
        f.write(f"\n\n## {stamp} ({time.time() - t0:.0f}s)\n### USER\n{msg}\n### AI\n{reply}\n")
        if summary:
            f.write(f"### RESULTS\n{summary}\n")
        for i, raw in enumerate(res.get("raw_replies") or []):
            f.write(f"<details><summary>raw reply {i + 1}</summary>\n\n````\n{raw}\n````\n</details>\n")
    print(reply)
    if summary:
        print("\n--- results ---\n" + summary)
    print(f"\n({time.time() - t0:.0f}s, {len(acts)} action(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
