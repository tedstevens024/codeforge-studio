"""Build a game's assets from a build list through CodeForge (local AI first, QA-gated).

A build list is JSON:
{
  "game_dir": "C:/path/to/game",            # files land in <game_dir>/<assets_dir>/
  "assets_dir": "assets",
  "items": [
    {"file": "pistol_animated.glb", "prompt": "...", "mode": "model_3d", "engine": "tiel",
     "pack": "gun_pack", "anims": ["..."], "rename": {"equip": "draw"}}
  ]
}
Every new GLB is QA-checked; it replaces the current file only if its QA score is at least the old
one's, and the old file is copied to <assets_dir>_backup_<stamp>/ first. A report is written next to
the build list. This makes a game's art reproducible: rerun the list after improving the generator.

    python tools/build_game_assets.py path/to/build_list.json --url http://127.0.0.1:8787 [--only pistol,zombie]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generators.asset_qa import qa_glb  # noqa: E402

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(url, path, body=None, timeout=1200):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(OPEN.open(req, timeout=timeout).read()), None
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}"
    except Exception as e:
        return None, repr(e)[:300]


def _node_names(glb: Path):
    import struct
    b = glb.read_bytes(); n = struct.unpack("<I", b[12:16])[0]
    return [nd.get("name", "") for nd in json.loads(b[20:20 + n]).get("nodes", [])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build_list")
    ap.add_argument("--url", default="http://127.0.0.1:8787")
    ap.add_argument("--output-root", default="", help="server's CODEFORGE_OUTPUT_DIR if not the default output/")
    ap.add_argument("--only", default="", help="comma list of substrings of file names to build")
    ap.add_argument("--force", action="store_true", help="replace even if QA score is lower")
    args = ap.parse_args()

    bl_path = Path(args.build_list)
    bl = json.loads(bl_path.read_text(encoding="utf-8"))
    game_assets = Path(bl["game_dir"]) / bl.get("assets_dir", "assets")
    out_root = Path(args.output_root) if args.output_root else ROOT / "output"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = game_assets.parent / f"{game_assets.name}_backup_{stamp}"
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    report = []

    for it in bl["items"]:
        fname = it["file"]
        if only and not any(o in fname for o in only):
            continue
        t0 = time.time()
        row = {"file": fname, "prompt": it["prompt"]}
        res, err = call(args.url, "/api/generate", {"prompt": it["prompt"], "mode": it.get("mode", "model_3d"),
                                                     "engine": it.get("engine", "tiel"), "seed": it.get("seed", 0) or None})
        if not res:
            row["error"] = err; report.append(row); print("FAIL", fname, err, flush=True); continue
        aid = res["id"]; row["id"] = aid; row["engine"] = res.get("engine")
        if it.get("full_pack"):
            # One-click packs (zombie_7pack has hit_react + roar, which DEADLINE's boss/riot zombies use)
            _, perr = call(args.url, "/api/animate/full-pack", {"asset_id": aid, "pack_type": it["full_pack"],
                                                                 **({"weapon_kind": it["weapon_kind"]} if it.get("weapon_kind") else {})})
            if perr: row["pack_error"] = perr
        if it.get("pack") or it.get("anims"):
            call(args.url, "/api/rig/auto", {"asset_id": aid, **({"preset": it["rig"]} if it.get("rig") else {})})
            if it.get("pack"):
                _, perr = call(args.url, "/api/animate/pack", {"asset_id": aid, "pack_id": it["pack"]})
                if perr: row["pack_error"] = perr
            for ap_ in it.get("anims", []):
                _, aerr = call(args.url, "/api/animate", {"asset_id": aid, "prompt": ap_["prompt"] if isinstance(ap_, dict) else ap_,
                                                         "engine": it.get("anim_engine", "tiel"),
                                                         **({"clip_name": ap_["name"]} if isinstance(ap_, dict) and ap_.get("name") else {})})
                if aerr: row.setdefault("anim_errors", []).append(aerr)
            for old, new in (it.get("rename") or {}).items():
                call(args.url, "/api/animate/clip/rename", {"asset_id": aid, "old_name": old, "new_name": new})
        man = json.loads((out_root / aid / "recipe.json").read_text(encoding="utf-8")) if (out_root / aid / "recipe.json").exists() else res
        files = man.get("files") or {}
        src_name = files.get("animated_glb") if (it.get("pack") or it.get("anims") or it.get("full_pack")) else None
        src_name = src_name or files.get("glb") or files.get("audio") or files.get("diff")
        if not src_name:
            row["error"] = "no output file"; report.append(row); continue
        src = out_root / aid / src_name
        arch = (man.get("spec") or {}).get("archetype", "")
        dst = game_assets / fname
        if src.suffix.lower() == ".glb":
            new_q = qa_glb(src, arch)
            old_q = qa_glb(dst, arch) if dst.exists() else {"score": -1, "issues": ["missing"]}
            for q, path in ((new_q, src), (old_q, dst)):
                if it.get("require_clips") and path.exists():
                    # Clips the game code looks up by name (substring match, like game.js does)
                    clips = [c.lower() for c in (qa_glb(path, arch)["metrics"].get("animations") or [])]
                    for req in it["require_clips"]:
                        if not any(req.lower() in c for c in clips):
                            q["issues"] = list(q.get("issues", [])) + [f"game needs a clip named *{req}*"]
                            q["score"] = max(0, q["score"] - 25)
                if it.get("require_nodes") and path.exists():
                    names = _node_names(path)
                    for req in it["require_nodes"]:
                        if not any(n.startswith(req) for n in names):
                            q["issues"] = list(q.get("issues", [])) + [f"game needs a node named {req}*"]
                            q["score"] = max(0, q["score"] - 25)
            row.update(new_qa=new_q["score"], new_issues=new_q["issues"], old_qa=old_q["score"], old_issues=old_q["issues"],
                       clips=new_q["metrics"].get("animations"))
            # A fallback build (the AI did not make it) must score strictly better to replace the current file
            is_fallback = "fallback" in str(row.get("engine", "")).lower()
            replace = args.force or (new_q["score"] > old_q["score"] if is_fallback else new_q["score"] >= old_q["score"])
        else:
            replace = True
        if replace:
            if dst.exists():
                backup.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup / fname)
            game_assets.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        row["replaced"] = replace
        row["secs"] = round(time.time() - t0, 1)
        report.append(row)
        print(json.dumps({k: row.get(k) for k in ("file", "engine", "old_qa", "new_qa", "replaced", "secs")}), flush=True)

    rp = bl_path.with_name(bl_path.stem + f"_report_{stamp}.json")
    rp.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("REPORT", rp, "BACKUP", backup if backup.exists() else "none")


if __name__ == "__main__":
    main()
