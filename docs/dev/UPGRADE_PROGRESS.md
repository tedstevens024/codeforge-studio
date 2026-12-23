# CodeForge Studio upgrade progress

Running log for the eight-phase repository upgrade. One section per phase: what changed, why, and the checks run.
Phases are committed separately on `master`.

## Baseline audit (2026-12-23)

- Repository: `tedstevens024/codeforge-studio`, branch `master`, HEAD `1061a5a` (clean working tree before starting).
- Python backend: FastAPI app in `server.py` (~150 routes), generators in `generators/`, CLI in `cli.py` (already accepts `--seed`).
- Rust backend: `rust/app` (axum front door that forwards unported routes to the Python server) plus ported units in `rust/app/src/units/`.
- Native engine: `engine/` (Bevy 0.20, Rapier3D 0.37, mlua/Luau, naga WGSL). `engine/target/release/codeforge_engine.exe` exists locally.
- Web UI: `web/index.html` (Studio), `web/levels.html` (Map Maker), `web/engine_editor.html` (3D Scene Editor).
- Toolchain present: Python 3.12.7 (fastapi 0.128.8, pydantic 2.12.5, pytest 9.2.0), cargo/rustc 1.100.1.
- Developer notes (`HANDOFF_*.md`, `NOTES.md`, `PORT_PLAN.md`, `PORT_STATUS.md`, `rust-plan.md`, `how to for ai.md`) were loose in the repo root.
- No `.github/workflows/` directory, no `docs/media/`, no MCP server, no seed-locking UI, no GPU task queue, no Map Maker -> native scene converter.

## Phase 1 - Repository hygiene and dev docs

**Status:** complete.

### What changed
- Moved developer notes into `docs/dev/` with `git mv`:
  `HANDOFF_CLAUDE.md`, `HANDOFF_FOR_CLAUDE.md`, `HANDOFF_NEON.md`, `NOTES.md`, `PORT_PLAN.md`, `PORT_STATUS.md`, `how to for ai.md`, `rust-plan.md`.
- `generators/ai_copilot.py`: `HOWTO_CANDIDATES` checks `docs/dev/how to for ai.md` first, then keeps the old root locations as fallback.
- `rust/app/src/web_static.rs`: `/api/ai/howto` (and copilot priming) looks in `docs/dev/` first, then falls back to the repo root.
- `packaging/build_desktop.py`: bundles `docs/dev/how to for ai.md` into the `docs/dev` data folder (root fallback if an older tree is packaged).
- `tools/prepare_release.py`: excludes the whole `docs/dev/` folder from public release copies (old root names remain excluded too).
- `.gitignore`: consolidated to explicitly cover `codeforge_errors.log`, `ai_settings.json`, `__pycache__/`, and `**/target/`.

### Why
- Keep the repository root focused on runnable code and user-facing docs while preserving every loader and build path.

### Verification
- `python -m py_compile generators/ai_copilot.py packaging/build_desktop.py tools/prepare_release.py` -> OK.
- `load_ai_howto()` resolves `docs/dev/how to for ai.md` (plus `skills/`).
- `cargo check --manifest-path rust/app/Cargo.toml` -> finished cleanly (1 pre-existing unused-import warning).
- `cargo check --manifest-path engine/Cargo.toml` -> finished cleanly (1 pre-existing dead-code warning).
- Commit `bebb4c0`.

## Phase 2 - README showcase and capture guide

**Status:** complete.

### What changed
- `README.md`: added a showcase block directly under the title (animated overview GIF + 3-screenshot grid), plus
  sections documenting all later phases: GitHub Actions engine releases and prebuilt-binary export fallback, the stdlib
  MCP server and its tools, deterministic seeds / Lock Seed & Tweak / recipe versioning, Low-VRAM Mode (8GB GPU) and the
  serialized GPU task queue, Map Maker -> native scene/Luau conversion, and the Rust backend front door.
- `docs/media/`: checked in real (non-broken) labelled placeholder media at the exact capture paths:
  `demo-overview.gif` (960x540, 5 frames), `studio-generator.png` (1600x900), `map-maker-survival.png` (1600x900),
  `bevy-3d-editor.png` (1600x900).
- `docs/media/CAPTURE_GUIDE.md`: describes each file, suggested dimensions, what each capture must show, how to record
  the GIF and screenshots, privacy/cleanliness rules, and how to regenerate placeholders.
- `tools/make_media_placeholders.py`: deterministic Pillow script that rebuilds the four labelled placeholders.
- `tests/test_docs_media.py`: pytest guard that every README media reference exists, images are real/non-empty (GIF
  animates), the capture guide lists all four files, README mentions every upgrade phase, and local Markdown links resolve.

### Why
- Give the repository visual proof with zero broken images before real screenshots are recorded, and make the new
  capabilities discoverable from the README.

### Verification
- `python tools/make_media_placeholders.py` -> 4 files written (`demo-overview.gif` 405 KB, PNGs 101-119 KB).
- Placeholder PNGs and GIF frames inspected visually; fixed top-bar button width handling, clipped labels, layout
  overlaps and the editor scene geometry before committing.
- `python -m py_compile tools/make_media_placeholders.py tests/test_docs_media.py` -> OK.
- `python -m pytest tests/test_docs_media.py -q` -> 4 passed.

## Phase 3 - GitHub Actions engine releases + prebuilt binary export fallback

**Status:** complete.

### What changed
- `.github/workflows/release-engine.yml` (new): `v*` tag pushes and manual `workflow_dispatch` (with a required
  `tag` input) build the engine in a two-OS matrix - `windows-latest` (`x86_64-pc-windows-msvc`) and `ubuntu-22.04`
  (`x86_64-unknown-linux-gnu`) - using `dtolnay/rust-toolchain@stable`, `Swatinem/rust-cache@v2`
  (`workspaces: engine -> target`), then `cargo build --release --locked --manifest-path engine/Cargo.toml`.
  Linux installs `libasound2-dev libudev-dev pkg-config libx11-dev libxkbcommon-dev libwayland-dev` for Bevy linking.
  Each runner checks out to the matching host triple, runs the built binary with `--validate-wgsl` (naga validation
  before any window/GPU init, so it works headless) and packages `codeforge_engine[.exe]` + `assets/` + README:
  `codeforge-engine-windows-x86_64.zip` and `codeforge-engine-linux-x86_64.tar.gz`. The `release` job downloads both
  artifacts and publishes them with `softprops/action-gh-release@v2` (`contents: write`, `target_commitish: github.sha`,
  `fail_on_unmatched_files: true`, generated release notes, prerelease for hyphenated tags).
- `engine/PREBUILT_README.txt` (new): archive README bundled by the workflow; explains extracting into `engine/`,
  the `CODEFORGE_ENGINE_BIN` override, `--scene`/`--quality`/`--validate-wgsl`, and that export needs no Rust toolchain.
- `generators/engine_bridge.py`:
  - `ENGINE_BIN_ENV = "CODEFORGE_ENGINE_BIN"`, `engine_binary_name()`, `_engine_bin_override()`,
    `_prebuilt_engine_candidates()` (override file or folder -> `engine/<binary>` -> `engine/bin/<binary>` ->
    `engine/prebuilt/<binary>`), `_engine_binary_missing_message()` (mentions GitHub Releases, the env var and
    `cargo build --release`), and `get_engine_binary()` now checks prebuilt binaries first and only then falls back to
    `engine/target/{release,debug}` with the existing newer-debug preference.
  - `launch_native_engine()` and `export_standalone_game()` raise the actionable missing-binary message; export copies the
    binary under its canonical name and writes `PLAY_GAME.bat` with that name, so an exported standalone game works
    even when the binary came from `engine/bin/` or `CODEFORGE_ENGINE_BIN` under a different filename.
  - `trigger_engine_update()` checks `shutil.which("cargo")` synchronously before spawning its thread and returns
    `status: "error"` pointing at rustup.rs or the GitHub Releases prebuilt when Rust is absent.
  - No changes to `engine_status()`'s response shape (replay case `a24` preserved).
- `rust/engine-bridge-rs/src/port.rs`: parity port of the same lookup (`ENGINE_BIN_ENV`, `engine_binary_name`,
  `engine_bin_override`, `prebuilt_engine_candidates`, `find_engine_binary`, `engine_binary_missing_message_for`,
  `engine_binary_missing_message`, `get_engine_binary`), export uses the canonical name, plus unit test
  `prebuilt_binaries_win_and_no_toolchain_is_needed`.
- `rust/engine-bridge-rs/tests/export_prebuilt.rs` (new): integration test that exports a game with only a prebuilt
  binary (no `engine/target/`, no Cargo) and checks the copied binary, scenes/scripts/shaders, launcher, and the
  missing-binary error.
- `tests/test_engine_prebuilt.py` (new): 11 tests covering lookup priority, target fallback, env override forms,
  no-toolchain export, launch args, update-without-cargo error, YAML contract of the workflow, and the archive README.

### Why
- Contributors without Rust installed (or CI without a compiled target) can download a release binary, drop it into
  `engine/`, launch it and export standalone games. Tagging a release builds both platforms and attaches archives that
  extract straight into `engine/`.

### Verification
- `python -m py_compile generators/engine_bridge.py tests/test_engine_prebuilt.py` -> OK.
- `python -m pytest tests/test_engine_prebuilt.py tests/test_docs_media.py -q` -> 15 passed.
- `cargo test --manifest-path rust/engine-bridge-rs/Cargo.toml --no-default-features --lib` -> 3 passed.
- `cargo test --manifest-path rust/engine-bridge-rs/Cargo.toml --no-default-features --test export_prebuilt` -> 1 passed.
- `cargo check --manifest-path rust/app/Cargo.toml` -> OK (1 pre-existing unused-import warning in `units/mod.rs`).
- `engine/` unchanged this phase (no engine `cargo check` needed); workflow YAML validated by `yaml.safe_load` in the
  new test.

## Phase 4 - Stdlib MCP server

**Status:** complete.

### What changed
- `tools/mcp_server.py` (new): dependency-free Model Context Protocol server speaking newline-delimited
  JSON-RPC 2.0 over stdin/stdout (stdlib only: `json`, `sys`, `traceback`, `contextlib`, `pathlib`, `typing`).
  - Lifecycle: `initialize` (negotiates `protocolVersion` from `2025-06-18` / `2025-03-26` / `2024-11-05`, reports
    `capabilities.tools`, `serverInfo`, instructions), `notifications/initialized` / other notifications ignored,
    `ping`, `tools/list`, `tools/call`; unknown methods return `-32601`, unknown tools `-32602`, malformed
    JSON `-32700`, malformed envelopes `-32600`; single-item/array batches answered; UTF-8 streams reconfigured.
  - Tool execution errors are returned in-band (`isError: true`) while protocol errors stay JSON-RPC errors; any
    `print()` from generators is redirected to stderr during tool calls so stdout carries only MCP messages.
  - Tools exposed (matching the README table and JSON Schemas):
    `generate_game_asset` (`prompt`, optional `asset_type`, `seed`, `resolution`, `engine`) -> manifest with
    `asset_dir` + `recipe_path`; `list_generated_assets` (optional `category`, `limit` 1-500) -> summaries;
    `convert_level_to_bevy` (`level_name`, optional `scene_name`, `write_script`) -> delegates to
    `generators.level_to_bevy.convert_level_to_bevy` (implemented in Phase 7);
    `export_asset_to_game` (`asset_id`, optional `game_dir`, `subfolder`, `engine_preset` raw/godot/unity/unreal/threejs)
    -> calls `export_asset_to_folder` with path-traversal guards.
- `tests/test_mcp_server.py` (new): 4 tests that spawn `python tools/mcp_server.py` as a subprocess with
  `CODEFORGE_OUTPUT_DIR`/`CODEFORGE_EXPORT_DIR` pointed at `tmp_path`: handshake/notification/tools-list/ping and
  error codes; a real round trip `generate_game_asset` (procedural 64px sprite, seed 42) -> `list_generated_assets`
  (category filter) -> `export_asset_to_game` (unity preset helper files); malformed envelopes/batches/UTF-8 args;
  AST guard that the server imports only the standard library plus internal `generators.*` modules.

### Why
- Lets coding agents (Claude Desktop, Cursor, etc.) drive the same generation, listing, conversion and export
  pipeline over the standard MCP stdio transport without installing any packages.

### Verification
- `python -m py_compile tools/mcp_server.py tests/test_mcp_server.py` -> OK.
- `python -m pytest tests/test_mcp_server.py -q` -> 4 passed (2.94s; generation isolated to pytest tmp dir).

## Phase 5 - Deterministic seed locking + recipe versioning

**Status:** pending.

## Phase 6 - Serialized GPU task queue + Low-VRAM mode

**Status:** pending.

## Phase 7 - Map Maker -> native Bevy scene/Luau converter

**Status:** pending.

## Phase 8 - Rust backend parity

**Status:** pending.
