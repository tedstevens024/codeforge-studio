"""Make a clean copy of CodeForge Studio for publishing (GitHub release or a zip for friends).

    python tools/prepare_release.py <empty or new destination folder>

The copy holds only files tracked by git, minus developer notes (agent handoffs, private notes). It then scans the
copy for personal paths and user names and refuses (exit 1) if any are left. Nothing in this folder is changed.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Developer and agent notes: useful here, not for the public.
EXCLUDE = {
    # Legacy root locations, kept so an older tree is still scrubbed.
    "HANDOFF_CLAUDE.md",
    "HANDOFF_FOR_CLAUDE.md",
    "HANDOFF_NEON.md",
    "NOTES.md",
    "projects.json",
    "skills/learned_wins.json",
}
EXCLUDE_PREFIXES = ("docs/dev/", "workspaces/", "output/", "exports/", "levels/")

# Machine-specific text that must not ship.
PERSONAL = [
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!Public)[A-Za-z0-9_.-]+", re.I),
    re.compile(r"/home/[a-z0-9_.-]+/", re.I),
    re.compile(r"OneDrive[\\/]+Desktop", re.I),
]
TEXT_EXT = {".py", ".md", ".txt", ".json", ".js", ".html", ".css", ".rs", ".toml", ".lua", ".wgsl", ".bat", ".yml", ".yaml"}


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    dest = Path(sys.argv[1]).resolve()
    if dest.exists() and any(dest.iterdir()):
        print(f"Destination is not empty: {dest}")
        return 2
    if ROOT in dest.parents or dest == ROOT:
        print("Choose a destination outside the project folder.")
        return 2
    copied = 0
    for rel in tracked_files():
        if rel in EXCLUDE or rel.startswith(EXCLUDE_PREFIXES):
            continue
        src = ROOT / rel
        if not src.is_file():
            continue
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    problems = []
    for f in dest.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in TEXT_EXT or "vendor" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        for i, line in enumerate(text.splitlines(), 1):
            for rx in PERSONAL:
                m = rx.search(line)
                if m:
                    problems.append(f"{f.relative_to(dest)}:{i}: {m.group(0)}")
    print(f"Copied {copied} files to {dest}")
    if problems:
        print(f"\n{len(problems)} personal path(s) found - fix these before publishing:")
        for p in problems[:60]:
            print("  " + p)
        return 1
    print("No personal paths found. Ready to publish.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
