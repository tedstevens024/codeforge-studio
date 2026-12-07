"""Reset every file the CodeForge server writes to a known seed, before each recorded or replayed start.

Run by rust-anything (--db-reset "python rust/port_tools/reset_state.py"). Restores:
- rust/state/ (output, levels, AI settings) from rust/port_tools/seed/state/
- workspaces.json and workspaces/ from rust/port_tools/seed/
- tracked files the server rewrites (projects.json, skills/learned_wins.json, engine/scenes, engine/scripts) via git
"""
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SEED = REPO / "rust" / "port_tools" / "seed"
STATE = REPO / "rust" / "state"


def copytree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.copytree(src, dst)
    else:
        dst.mkdir(parents=True)


copytree(SEED / "state", STATE)
copytree(SEED / "workspaces", REPO / "workspaces")
shutil.copyfile(SEED / "workspaces.json", REPO / "workspaces.json")
tracked = ["projects.json", "skills", "engine/scenes", "engine/scripts", "engine/prefabs", "engine/assets/shaders", "library"]
subprocess.run(["git", "-C", str(REPO), "checkout", "--", *tracked], check=False, capture_output=True)
subprocess.run(["git", "-C", str(REPO), "clean", "-fdq", "--", *tracked], check=False, capture_output=True)
