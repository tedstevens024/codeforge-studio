"""#14 Persistent SQLite Asset Library Indexer, Search, Deduplication & Duplication."""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .security import get_output_dir, safe_asset_id, safe_resolve_under


def _db_path(output_root: Optional[Path] = None) -> Path:
    root = Path(output_root) if output_root else get_output_dir()
    root.mkdir(parents=True, exist_ok=True)
    return root / "asset_library.db"


def _connect(output_root: Optional[Path] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(output_root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            slug TEXT NOT NULL,
            prompt TEXT NOT NULL,
            category TEXT NOT NULL,
            archetype TEXT NOT NULL,
            engine TEXT NOT NULL,
            seed INTEGER NOT NULL,
            recipe_hash TEXT NOT NULL,
            favorite INTEGER NOT NULL DEFAULT 0,
            tags_json TEXT NOT NULL DEFAULT '[]',
            has_rig INTEGER NOT NULL DEFAULT 0,
            anim_count INTEGER NOT NULL DEFAULT 0,
            has_physics INTEGER NOT NULL DEFAULT 0,
            preview_file TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT '',
            manifest_json TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_proj ON assets(project_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_cat ON assets(category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(recipe_hash)")
    return conn


def compute_recipe_hash(manifest: Dict[str, Any]) -> str:
    spec = manifest.get("spec", {})
    payload = {
        "prompt": spec.get("prompt", ""),
        "positive_prompt": spec.get("positive_prompt", ""),
        "negative_prompt": spec.get("negative_prompt", ""),
        "category": spec.get("category", ""),
        "archetype": spec.get("archetype", ""),
        "resolution": spec.get("resolution", 0),
        "seed": spec.get("seed", 0),
        "engine": manifest.get("engine", ""),
        "generated_code": manifest.get("generated_code", ""),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def upsert_asset_index(manifest: Dict[str, Any], output_root: Optional[Path] = None) -> str:
    rhash = compute_recipe_hash(manifest)
    manifest["recipe_hash"] = rhash
    spec = manifest.get("spec", {})
    with closing(_connect(output_root)) as conn, conn:
        conn.execute(
            """
            INSERT INTO assets (
                id, project_id, slug, prompt, category, archetype, engine, seed,
                recipe_hash, favorite, tags_json, has_rig, anim_count, has_physics,
                preview_file, created_at, manifest_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                project_id=excluded.project_id,
                slug=excluded.slug,
                prompt=excluded.prompt,
                category=excluded.category,
                archetype=excluded.archetype,
                engine=excluded.engine,
                seed=excluded.seed,
                recipe_hash=excluded.recipe_hash,
                favorite=excluded.favorite,
                tags_json=excluded.tags_json,
                has_rig=excluded.has_rig,
                anim_count=excluded.anim_count,
                has_physics=excluded.has_physics,
                preview_file=excluded.preview_file,
                created_at=excluded.created_at,
                manifest_json=excluded.manifest_json
            """,
            (
                manifest["id"],
                manifest.get("project_id", "default"),
                spec.get("filename_slug", "asset"),
                spec.get("prompt", ""),
                spec.get("category", "model_3d"),
                spec.get("archetype", "prop"),
                str(manifest.get("engine", "procedural")),
                int(spec.get("seed") or 0),
                rhash,
                1 if manifest.get("favorite") else 0,
                json.dumps(manifest.get("tags", [])),
                1 if manifest.get("rig") else 0,
                len(manifest.get("animations", [])),
                1 if manifest.get("physics") else 0,
                manifest.get("preview_file", ""),
                manifest.get("created_at", ""),
                json.dumps(manifest),
            ),
        )
    return rhash


def remove_asset_index(asset_id: str, output_root: Optional[Path] = None) -> None:
    with closing(_connect(output_root)) as conn, conn:
        conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))


def rebuild_library_index(output_root: Optional[Path] = None) -> Dict[str, Any]:
    root = Path(output_root) if output_root else get_output_dir()
    indexed = 0
    with closing(_connect(root)) as conn, conn:
        conn.execute("DELETE FROM assets")
    if root.exists():
        for sub in sorted(root.iterdir(), reverse=True):
            rec = sub / "recipe.json"
            if sub.is_dir() and rec.exists():
                try:
                    m = json.loads(rec.read_text(encoding="utf-8"))
                    upsert_asset_index(m, root)
                    indexed += 1
                except Exception:
                    continue
    return {"indexed": indexed, "db_path": str(_db_path(root))}


def search_library(
    query: str = "",
    category: Optional[str] = None,
    project_id: Optional[str] = None,
    favorite_only: bool = False,
    limit: int = 200,
    output_root: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    root = Path(output_root) if output_root else get_output_dir()
    with closing(_connect(root)) as conn, conn:
        # Auto-seed index on first query if empty but folders exist
        cnt = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        if cnt == 0 and root.exists() and any((d / "recipe.json").exists() for d in root.iterdir() if d.is_dir()):
            rebuild_library_index(root)

        sql = "SELECT manifest_json FROM assets WHERE 1=1"
        params: List[Any] = []
        if project_id and project_id != "all":
            sql += " AND project_id = ?"
            params.append(project_id)
        if category and category not in ("all", "fav"):
            sql += " AND category = ?"
            params.append(category)
        if favorite_only or category == "fav":
            sql += " AND favorite = 1"
        if query and query.strip():
            q = f"%{query.strip().lower()}%"
            sql += " AND (LOWER(slug) LIKE ? OR LOWER(prompt) LIKE ? OR LOWER(tags_json) LIKE ? OR LOWER(archetype) LIKE ?)"
            params.extend([q, q, q, q])
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
    return [json.loads(r["manifest_json"]) for r in rows]


def find_duplicate_groups(output_root: Optional[Path] = None) -> List[Dict[str, Any]]:
    with closing(_connect(output_root)) as conn, conn:
        rows = conn.execute(
            "SELECT recipe_hash, GROUP_CONCAT(id) AS ids, COUNT(*) AS cnt FROM assets GROUP BY recipe_hash HAVING cnt > 1"
        ).fetchall()
    return [{"recipe_hash": r["recipe_hash"], "asset_ids": r["ids"].split(","), "count": r["cnt"]} for r in rows]


def duplicate_asset(asset_id: str, output_root: Optional[Path] = None) -> Dict[str, Any]:
    root = Path(output_root) if output_root else get_output_dir()
    aid = safe_asset_id(asset_id)
    src_dir = safe_resolve_under(root, aid)
    rec_p = src_dir / "recipe.json"
    if not rec_p.exists():
        raise FileNotFoundError(f"Asset not found: {aid}")
    manifest = json.loads(rec_p.read_text(encoding="utf-8"))
    new_id = f"{time.strftime('%Y%m%d_%H%M%S', time.localtime(time.time()))}_{manifest['spec']['filename_slug']}_copy_{int(time.time() * 1000) % 1000:03d}"
    dst_dir = safe_resolve_under(root, new_id)
    shutil.copytree(src_dir, dst_dir)
    manifest["id"] = new_id
    manifest["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time()))
    manifest["favorite"] = False
    (dst_dir / "recipe.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    upsert_asset_index(manifest, root)
    return manifest


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def _group_key_for_manifest(manifest: Dict[str, Any]) -> str:
    spec = manifest.get("spec") or {}
    cat = str(spec.get("category") or "other").strip().lower()
    slug = str(spec.get("filename_slug") or "").strip().lower()
    if not slug:
        prompt = str(spec.get("prompt") or manifest.get("id") or "").strip().lower()
        slug = "_".join(prompt.split()[:5])
    # Strip trailing _copy_NNN or numeric suffix so copies group with originals
    import re as _re
    slug = _re.sub(r"(_copy_\d+|_\d{4})$", "", slug).strip("_")
    return f"{cat}::{slug or 'untitled'}"


def find_superseded_builds(output_root: Optional[Path] = None) -> Dict[str, Any]:
    """Find older superseded/duplicate test builds while always keeping the newest/most-complete
    version in each (category, slug) group and never flagging favorited assets."""
    root = Path(output_root) if output_root else get_output_dir()
    if not root.exists():
        return {"groups": [], "candidates": [], "total_candidates": 0, "reclaimable_bytes": 0, "reclaimable_mb": 0.0}

    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        rec_p = d / "recipe.json"
        if not rec_p.exists():
            continue
        try:
            m = json.loads(rec_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        aid = m.get("id") or d.name
        files = m.get("files") or {}
        anims = m.get("animations") or []
        has_anim = bool(files.get("animated_glb") or anims)
        has_rig = bool(m.get("rig"))
        fav = bool(m.get("favorite"))
        size_b = _dir_size_bytes(d)
        key = _group_key_for_manifest(m)
        buckets.setdefault(key, []).append({
            "id": aid,
            "folder": d.name,
            "category": (m.get("spec") or {}).get("category", "other"),
            "slug": (m.get("spec") or {}).get("filename_slug", d.name),
            "prompt": ((m.get("spec") or {}).get("prompt") or "")[:90],
            "created_at": m.get("created_at", ""),
            "favorite": fav,
            "has_anim": has_anim,
            "has_rig": has_rig,
            "size_bytes": size_b,
            "size_mb": round(size_b / 1048576.0, 2),
            "preview_file": m.get("preview_file") or "",
            # Ranking tuple: favorite > animated > rigged > newest folder id
            "_rank": (1 if fav else 0, 1 if has_anim else 0, 1 if has_rig else 0, d.name),
        })

    groups: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []
    reclaim_bytes = 0
    for key, items in sorted(buckets.items()):
        if len(items) < 2:
            continue
        items_sorted = sorted(items, key=lambda x: x["_rank"], reverse=True)
        keeper = {k: v for k, v in items_sorted[0].items() if k != "_rank"}
        superseded = []
        for it in items_sorted[1:]:
            if it["favorite"]:
                continue
            clean = {k: v for k, v in it.items() if k != "_rank"}
            clean["kept_id"] = keeper["id"]
            superseded.append(clean)
            candidates.append(clean)
            reclaim_bytes += clean["size_bytes"]
        if superseded:
            groups.append({
                "group_key": key,
                "keeper": keeper,
                "superseded": superseded,
                "reclaimable_mb": round(sum(x["size_bytes"] for x in superseded) / 1048576.0, 2),
            })

    groups.sort(key=lambda g: g["reclaimable_mb"], reverse=True)
    return {
        "groups": groups,
        "candidates": candidates,
        "total_candidates": len(candidates),
        "reclaimable_bytes": reclaim_bytes,
        "reclaimable_mb": round(reclaim_bytes / 1048576.0, 2),
    }


def archive_assets(asset_ids: List[str], output_root: Optional[Path] = None) -> Dict[str, Any]:
    """Safely move selected asset folders into output/_archive/ and rebuild the SQLite index."""
    root = Path(output_root) if output_root else get_output_dir()
    arch_root = root / "_archive"
    arch_root.mkdir(parents=True, exist_ok=True)
    archived: List[str] = []
    skipped: List[Dict[str, str]] = []
    freed_bytes = 0

    for raw_id in asset_ids:
        try:
            aid = safe_asset_id(raw_id)
            src = safe_resolve_under(root, aid)
            if not src.exists() or not src.is_dir():
                skipped.append({"id": raw_id, "reason": "not found"})
                continue
            dst = arch_root / aid
            if dst.exists():
                dst = arch_root / f"{aid}_{int(time.time())}"
            freed_bytes += _dir_size_bytes(src)
            shutil.move(str(src), str(dst))
            archived.append(aid)
        except Exception as exc:
            skipped.append({"id": str(raw_id), "reason": str(exc)})

    if archived:
        rebuild_library_index(root)
    return {
        "archived": archived,
        "skipped": skipped,
        "archived_count": len(archived),
        "freed_bytes": freed_bytes,
        "freed_mb": round(freed_bytes / 1048576.0, 2),
        "archive_dir": str(arch_root),
    }
