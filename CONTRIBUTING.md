# Contributing to CodeForge Studio

Thanks for helping. CodeForge runs entirely on the user's PC, so every change has to work offline and with small
local AI models (about 27B parameters with a 16K-20K context, or smaller).

## Set up

```
python -m pip install -r requirements.txt
python server.py --port 8790
```

For the native engine, install Rust and run `cargo build --release` in `engine/`.

## Before you open a pull request

1. Run the offline tests:
   ```
   python tests/test_copilot_robustness.py
   python tests/test_copilot_actions.py
   python tests/test_local_ai.py
   python tests/test_level_studio.py
   python tests/test_map_copilot.py
   python tests/test_level_audit.py
   python tests/test_codeforge_engine.py
   python tests/test_glb_material.py
   python tests/test_ai_knows_everything.py
   python tests/test_web_export.py
   ```
   In `engine/`, also run `cargo test --release`.
2. Tests must not change your own settings. Point them at scratch folders with `CODEFORGE_OUTPUT_DIR`,
   `CODEFORGE_AI_SETTINGS` and `CODEFORGE_LEVELS_DIR`.
3. If you add an engine Lua function or a Copilot action, document it: every `cf.*` function goes in
   `skills/unified_engine.md` (under 16,000 characters), every action in `COPILOT_ACTION_GUIDE`, and longer examples in a
   topic skill (`skills/engine_gameplay.md`, `engine_porting.md`, `studio_gui.md`). `tests/test_ai_knows_everything.py`
   fails until the local AI can see the new tool.
   Add the same function to the web player (`web/player/cfplayer.js`); `tests/test_web_export.py` checks it.
4. Keep the engine fast. Measure with `codeforge_engine --scene scenes/x.json --bench-fps 10` before and after, and
   keep `cpu_ms_avg` and `gpu_ms` under 8 ms on the demo scenes.

## Guidelines

- Plain, short UI text. No new top-level tabs or buttons that repeat an existing one.
- Python: keep each file's existing line endings. Rust: `cargo fmt`.
- Never commit generated output, `ai_settings.json`, `workspaces/`, logs or game binaries (see `.gitignore`).
- Only add code you wrote or code whose license allows it. Note third-party licenses in the README.
