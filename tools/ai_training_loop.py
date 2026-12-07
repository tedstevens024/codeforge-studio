"""CodeForge local-AI training loop.

Runs a curriculum of game-asset prompts through the local model (engine "tiel") for a fixed time,
QA-checks every result, and lets the server store clean wins in skills/learned_wins.json, the
few-shot memory injected into future prompts. Writes a JSONL log and a Markdown report with failure
patterns, so recurring mistakes can become skill-file lessons or generator fixes.

    python tools/ai_training_loop.py --url http://127.0.0.1:8787 --minutes 120

There is no fine-tuning: the local model's weights do not change. It gets better through retrieval
of verified examples plus the lesson sections in skills/*.md.
"""
from __future__ import annotations

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# (mode, prompt, follow-up animation prompts)
CURRICULUM = [
    ("model_3d", "tactical pistol with polymer grip and steel slide", ["pistol shoot recoil", "pistol reload"]),
    ("model_3d", "pump action shotgun with wooden stock", ["shotgun pump shoot", "shotgun reload shells"]),
    ("model_3d", "assault rifle with red dot sight", ["rifle burst fire recoil"]),
    ("model_3d", "rotting zombie in torn clothes with glowing eyes", ["zombie shamble walk", "zombie lunge attack"]),
    ("model_3d", "huge armored juggernaut zombie boss", ["heavy stomp walk", "ground slam attack"]),
    ("model_3d", "riot police zombie with cracked helmet", ["zombie run"]),
    ("model_3d", "skinless zombie hellhound", ["hound gallop run", "hound bite attack"]),
    ("model_3d", "military soldier ally with rifle", ["soldier idle breathing", "soldier aim and shoot"]),
    ("model_3d", "rusty pickup truck", []),
    ("model_3d", "abandoned gas station with fuel pumps", []),
    ("model_3d", "wooden watchtower", []),
    ("model_3d", "green metal dumpster", []),
    ("model_3d", "red fire hydrant", []),
    ("model_3d", "explosive red fuel barrel", []),
    ("model_3d", "military supply crate", []),
    ("model_3d", "sandbag barricade", []),
    ("model_3d", "automated sentry turret", ["turret scan rotate"]),
    ("model_3d", "combat knife fps viewmodel with hands", ["knife slash"]),
    ("audio_sfx", "pistol gunshot in a city street", []),
    ("audio_sfx", "zombie growl close up", []),
    ("audio_sfx", "shotgun pump rack", []),
    ("texture_2d", "wet cracked asphalt road", []),
    ("texture_2d", "rusty corrugated metal wall", []),
]


def call(url: str, path: str, body=None, timeout=900):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    # A server restart mid-run (to load a fix) used to burn several curriculum items on
    # "connection refused"; wait up to ~60 s for it to come back before giving up on a request.
    for wait in (0, 3, 6, 12, 18, 24):
        if wait:
            time.sleep(wait)
        try:
            return json.loads(OPEN.open(req, timeout=timeout).read()), None
        except urllib.error.HTTPError as e:
            return None, f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}"
        except (ConnectionRefusedError, ConnectionResetError) as e:
            err = repr(e)[:300]
        except urllib.error.URLError as e:
            if not isinstance(e.reason, (ConnectionRefusedError, ConnectionResetError)):
                return None, repr(e)[:300]
            err = repr(e)[:300]
        except Exception as e:  # timeouts and anything else
            return None, repr(e)[:300]
    return None, err


def attempt_of(engine: str) -> int:
    e = (engine or "").lower()
    if "fallback" in e:
        return 0
    for n in range(1, 6):
        if f"attempt {n}" in e:
            return n
    return -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8787")
    ap.add_argument("--minutes", type=float, default=120.0)
    ap.add_argument("--out", default=str(ROOT / "output" / "_training"))
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    log_path = out / f"training_{stamp}.jsonl"
    rep_path = out / f"training_{stamp}.md"
    rnd = random.Random(args.seed)
    ok, err = call(args.url, "/api/health", timeout=10)
    if not ok:
        raise SystemExit(f"server not reachable: {err}")
    wins0 = len((call(args.url, "/api/ai/memory?limit=500", timeout=30)[0] or {}).get("wins", []))
    deadline = time.time() + args.minutes * 60
    rows = []
    rnd_order = CURRICULUM[:]
    rnd.shuffle(rnd_order)
    i = 0
    while time.time() < deadline:
        mode, prompt, anims = rnd_order[i % len(rnd_order)]
        rnd_round = i // len(rnd_order)
        i += 1
        t0 = time.time()
        res, gerr = call(args.url, "/api/generate", {"prompt": prompt, "mode": mode, "engine": "tiel", "seed": args.seed + i})
        row = {"t": time.strftime("%H:%M:%S"), "round": rnd_round, "mode": mode, "prompt": prompt,
               "secs": round(time.time() - t0, 1), "error": gerr}
        if res:
            row.update(id=res.get("id"), engine=res.get("engine"), attempt=attempt_of(res.get("engine", "")),
                       archetype=(res.get("spec") or {}).get("archetype"),
                       qa=(res.get("qa") or {}).get("issues"), qa_score=(res.get("qa") or {}).get("score"))
            if anims and res.get("id") and time.time() < deadline:
                rig, rerr = call(args.url, "/api/rig/auto", {"asset_id": res["id"]})
                row["rig_error"] = rerr
                row["anims"] = []
                for ap_ in anims:
                    if time.time() >= deadline:
                        break
                    t1 = time.time()
                    a, aerr = call(args.url, "/api/animate", {"asset_id": res["id"], "prompt": ap_, "engine": "tiel"})
                    clip = (a or {}).get("animations", [{}])[-1] if a else {}
                    row["anims"].append({"prompt": ap_, "secs": round(time.time() - t1, 1), "error": aerr,
                                         "engine": (clip.get("animation") or {}).get("engine") or clip.get("engine"),
                                         "name": clip.get("name")})
        rows.append(row)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("t", "mode", "prompt", "secs", "engine", "qa_score", "error")}), flush=True)

    lessons, _ = call(args.url, "/api/ai/distill", {}, timeout=60)
    wins1 = len((call(args.url, "/api/ai/memory?limit=500", timeout=30)[0] or {}).get("wins", []))
    # Report
    by_mode = defaultdict(Counter)
    qa_issues = Counter()
    anim_eng = Counter()
    for r in rows:
        by_mode[r["mode"]]["runs"] += 1
        a = r.get("attempt")
        by_mode[r["mode"]]["attempt1" if a == 1 else ("retry_ok" if a and a > 1 else ("fallback" if a == 0 else "error"))] += 1
        for q in r.get("qa") or []:
            qa_issues[q.split(":")[0]] += 1
        for an in r.get("anims") or []:
            anim_eng["error" if an.get("error") else str(an.get("engine") or "ok")[:40]] += 1
    lines = [f"# CodeForge AI training run {stamp}", "",
             f"- Server: {args.url}  - Duration: {args.minutes} min  - Generations: {len(rows)}",
             f"- Few-shot memory: {wins0} -> {wins1} verified wins", "", "## First-try success by mode", "",
             "| mode | runs | attempt 1 | fixed on retry | fell back to procedural | errors |", "|---|---|---|---|---|---|"]
    for m, c in by_mode.items():
        lines.append(f"| {m} | {c['runs']} | {c['attempt1']} | {c['retry_ok']} | {c['fallback']} | {c['error']} |")
    lines += ["", "## QA issues (generator or lesson candidates)", ""]
    lines += [f"- {k}: {v}" for k, v in qa_issues.most_common()] or ["- none"]
    lines += ["", "## Animation results", ""] + [f"- {k}: {v}" for k, v in anim_eng.most_common()]
    fails = (call(args.url, "/api/ai/failures?limit=400", timeout=30)[0] or {}).get("failures", [])
    t_start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(deadline - args.minutes * 60))
    run_fails = [f for f in fails if f.get("t", "") >= t_start]
    reasons = Counter((f.get("category", "?"), (f.get("error") or "?")[:90]) for f in run_fails)
    lines += ["", f"## Top AI failure reasons this run ({len(run_fails)} failed attempts)", ""]
    lines += [f"- [{c}] {e} x{n}" for (c, e), n in reasons.most_common(15)] or ["- none"]
    lines += ["", "## Auto lessons written for the next run (skills/auto_lessons.md)", ""]
    for task, ls in ((lessons or {}).get("lessons") or {}).items():
        lines += [f"- [{task}] {l}" for l in ls[:6]]
    lines += ["", "## Worst prompts", ""]
    worst = [r for r in rows if r.get("attempt") in (0, -1, None) or (r.get("qa") or [])]
    for r in worst[:20]:
        lines.append(f"- `{r['prompt']}` -> {r.get('engine') or r.get('error')} {r.get('qa') or ''}")
    rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("REPORT", rep_path)


if __name__ == "__main__":
    main()
