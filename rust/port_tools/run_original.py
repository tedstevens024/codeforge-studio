"""Start the original (Python) CodeForge server for rust-anything recording, replay and the front door.

All mutable state goes to rust/state/ (output, levels, AI settings) so recordings never touch real user data.
Usage (paths relative to the repository): python rust/port_tools/run_original.py --port {port}
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = REPO / "rust" / "state"
os.environ.setdefault("CODEFORGE_OUTPUT_DIR", str(STATE / "output"))
os.environ.setdefault("CODEFORGE_LEVELS_DIR", str(STATE / "levels"))
os.environ.setdefault("CODEFORGE_AI_SETTINGS", str(STATE / "ai_settings.json"))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.chdir(REPO)
sys.path.insert(0, str(REPO))
sys.argv = [str(REPO / "server.py")] + sys.argv[1:]
import runpy  # noqa: E402

runpy.run_path(str(REPO / "server.py"), run_name="__main__")
