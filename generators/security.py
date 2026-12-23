"""#19 Security & Path Hardening for CodeForge Studio Pro.

Provides:
- Portable root/output/export path resolution (zero hardcoded user paths)
- Strict path traversal & symlink escape prevention (`safe_resolve_under`)
- Filename/slug sanitization (`safe_slug`)
- Optional local API auth token check (`CODEFORGE_AUTH_TOKEN` env var)
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

# CODEFORGE_BASE_DIR wins when set (packaged launcher / rust-anything env.sh point it at the
# repo root in dev - identical to __file__ - and at the install folder in the distributable).
_CF_BASE_ENV = os.environ.get("CODEFORGE_BASE_DIR", "").strip()
BASE_DIR = Path(_CF_BASE_ENV) if _CF_BASE_ENV else Path(__file__).resolve().parent.parent


def get_output_dir() -> Path:
    env_dir = os.environ.get("CODEFORGE_OUTPUT_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).resolve()
    elif _running_tests():
        # test scripts used to save their zombies, shotguns and oil barrels into the user's real library
        import tempfile
        p = (Path(tempfile.gettempdir()) / "codeforge_test_output").resolve()
    else:
        p = (BASE_DIR / "output").resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def _running_tests() -> bool:
    import sys
    try:
        return Path(sys.argv[0]).resolve().parent.name == "tests" or "pytest" in sys.modules
    except Exception:
        return False


def get_default_export_dir() -> Path:
    env_dir = os.environ.get("CODEFORGE_EXPORT_DIR", "").strip()
    if env_dir:
        return Path(env_dir).resolve()
    return (BASE_DIR / "exports").resolve()


def safe_slug(text: str, default: str = "asset", max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text or "").strip().lower()).strip("_-")
    if not cleaned:
        return default
    # Avoid Windows reserved device names
    if cleaned in {"con", "prn", "aux", "nul", "com1", "com2", "lpt1", "lpt2"}:
        cleaned = f"asset_{cleaned}"
    return cleaned[:max_len]


def safe_asset_id(asset_id: str) -> str:
    aid = str(asset_id or "").strip()
    if not aid or "/" in aid or "\\" in aid or ".." in aid or "\x00" in aid or ":" in aid:
        raise ValueError(f"Invalid asset_id: {asset_id!r}")
    return aid


def safe_resolve_under(root: Path, *parts: str) -> Path:
    """Resolve path parts strictly under `root`, blocking traversal and symlink escapes."""
    root_real = Path(root).resolve()
    for part in parts:
        s = str(part or "")
        if not s or "\x00" in s or ".." in Path(s).parts or Path(s).is_absolute():
            raise ValueError(f"Unsafe path component blocked: {part!r}")
    candidate = root_real.joinpath(*parts)
    # Check both lexical and symlink-resolved containment
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root_real)
    except ValueError as exc:
        raise ValueError(f"Path escape blocked: {resolved} is outside {root_real}") from exc
    return resolved


def verify_auth_token(provided_token: Optional[str]) -> bool:
    """If CODEFORGE_AUTH_TOKEN is set in env, require matching X-CodeForge-Token header."""
    expected = os.environ.get("CODEFORGE_AUTH_TOKEN", "").strip()
    if not expected:
        return True
    return bool(provided_token and provided_token.strip() == expected)
