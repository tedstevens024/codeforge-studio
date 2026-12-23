"""Phase 2 guard: README showcase media and capture guide stay consistent.

Run with: python -m pytest tests/test_docs_media.py -q
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "docs" / "media"
README = ROOT / "README.md"
GUIDE = MEDIA / "CAPTURE_GUIDE.md"
EXPECTED = [
    "demo-overview.gif",
    "studio-generator.png",
    "map-maker-survival.png",
    "bevy-3d-editor.png",
]


def _readme_refs() -> list[str]:
    text = README.read_text(encoding="utf-8")
    refs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    refs += re.findall(r'<img[^>]+src="([^"]+)"', text)
    return [r for r in refs if not r.startswith(("http://", "https://"))]


def test_showcase_media_exist_and_are_real_images() -> None:
    refs = _readme_refs()
    for name in EXPECTED:
        rel = f"docs/media/{name}"
        assert rel in refs, f"README showcase does not reference {rel}"
        path = ROOT / rel
        assert path.is_file(), f"missing {rel}"
        assert path.stat().st_size > 10_000, f"{rel} looks empty"
        with Image.open(path) as im:
            im.load()
            if name.endswith(".gif"):
                assert getattr(im, "n_frames", 1) >= 2, "demo GIF must animate"
                assert im.size[0] >= 640 and im.size[1] >= 360
            else:
                assert im.size[0] >= 1200 and im.size[1] >= 675, f"{name} is below 16:9 capture size"


def test_capture_guide_lists_every_showcase_file() -> None:
    assert GUIDE.is_file()
    guide = GUIDE.read_text(encoding="utf-8")
    for name in EXPECTED:
        assert name in guide, f"CAPTURE_GUIDE.md does not mention {name}"
    readme = README.read_text(encoding="utf-8")
    assert "docs/media/CAPTURE_GUIDE.md" in readme


def test_readme_documents_all_upgrade_phases() -> None:
    readme = README.read_text(encoding="utf-8").lower()
    needles = [
        "release-engine.yml",            # phase 3: GitHub Actions releases
        "prebuilt",                      # phase 3: binary fallback
        "tools/mcp_server.py",           # phase 4: MCP server
        "generate_game_asset",           # phase 4: MCP tools
        "lock seed & tweak",             # phase 5: seed UI
        "parent_recipe",                 # phase 5: recipe versioning
        "low-vram mode (8gb gpu)",       # phase 6: low VRAM toggle
        "gpu task queue",                # phase 6: serialized queue
        "send to native 3d engine",      # phase 7: Map Maker converter
        "start_codeforge_rust.bat",      # phase 8: Rust backend
    ]
    missing = [n for n in needles if n not in readme]
    assert not missing, f"README is missing phase documentation: {missing}"


def test_all_local_markdown_links_resolve() -> None:
    text = README.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)#]+)\)", text)
    local = [l for l in links if not l.startswith(("http://", "https://", "mailto:"))]
    missing = [l for l in local if not (ROOT / l).exists()]
    assert not missing, f"broken README links: {missing}"


if __name__ == "__main__":
    test_showcase_media_exist_and_are_real_images()
    test_capture_guide_lists_every_showcase_file()
    test_readme_documents_all_upgrade_phases()
    test_all_local_markdown_links_resolve()
    print("docs/media tests passed")
