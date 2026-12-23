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

**Status:** complete.

### What changed
- `generators/recipe_dsl.py`:
  - Portable `.codeforge` recipe format stays `CURRENT_RECIPE_VERSION = 2`; added `CURRENT_MANIFEST_VERSION = 1`,
    `VALID_SPEC_CATEGORIES` (now includes `layered_2d`, `tileset_2d`, `vfx_2d`), `manifest_recipe_version()`,
    `manifest_parent_recipe()`, `manifest_seed()`, `next_recipe_version()`, `normalize_manifest_versioning()`.
  - `validate_recipe()` now validates optional top-level `version` (int >= 1, rejects bool/strings), `seed`
    (int, rejects bool), `parent_recipe` (non-empty string or null), rejects boolean `spec.seed`, and accepts the
    extra 2D spec categories.
  - `migrate_recipe()` v1->v2 also fills top-level `seed` / `parent_recipe: None`.
- `generators/pipeline.py`: `_save_manifest()` normalizes `version`/`seed`/`parent_recipe` on every write;
  `generate_from_prompt(..., parent_recipe_id=None, parent_version=0)` writes `seed` (spec + top level),
  `version` (`parent_version + 1` for tweaks, else `1`) and `parent_recipe`; `refine_asset_via_ai()` and
  `vision_critique_asset()` bump `version = manifest_recipe_version + 1` and set `parent_recipe` to the edited asset.
- `generators/variants.py`: `generate_variants_batch(..., parent_recipe_id=None, parent_version=0)` - without a
  parent, variant 0 is a root recipe (v1) and later variants derive from it (v2, `parent_recipe = variant 0`);
  with a parent, every variant is `parent_version + 1` and records `parent_recipe`; batch manifest stores it too.
- `generators/advanced_edit.py`: `_bump_manifest_version()` applied to 2D paint edits, 3D edit ops, GLB saves, PBR
  atlas bakes and base-mesh loads; in-place edits become children of the previous recipe version and
  `save_as_new` children point at the source recipe with `version = source + 1`.
- `generators/projects.py` (`export_codeforge_recipe`): exports top-level `seed` (manifest -> spec fallback) and
  `parent_recipe` while keeping `format: codeforge-recipe-v2` / `version: 2`; legacy recipes without those fields
  load as version 1 with no parent.
- Determinism fixes for unseeded runs (same prompt/params -> same seed & bytes):
  - `generators/character_forge.py`: `_deterministic_forge_seed(params)` hashes forge params (excluding seed /
    randomize / name); explicit `randomize=True` still picks a random seed; `params["seed"]` is recorded.
  - `generators/pbr_texture_gen.py`: seed hash of `prompt|preset|size|pbr_hd`.
  - `generators/skybox_gen.py`: seed hash of `prompt|preset|width|skybox`.
  - `generators/level_studio.py`: `build_auto_map` seed hash of `name|rooms|theme|auto_map`; auto-built object
    ids are assigned deterministically from that seed + index.
- `server.py`: `GenerateRequest.tweak_of`; `_resolve_tweak_parent()` / `_tweak_lineage()` inherit the parent seed
  when the request has no seed, bump the parent version and ignore unknown ids (used by `/api/generate` and
  `/api/jobs/generate`). `VariantsRequest.base_seed` is now optional and `parent_recipe` added; `/api/variants`
  resolves the parent recipe for seed inheritance and lineage, defaulting `base_seed` to 1000.
- Web UI (`web/index.html`, `web/js/app.js`, `web/css/studio.css`):
  - New visible seed row under the example chips: `#seed-input`, Random, Copy Seed, `#lock-seed-chk`
    "Lock Seed & Tweak" (persisted in `localStorage` as `codeforge_lock_seed`) and hint text; old seed controls
    removed from the advanced drawer.
  - Gallery cards show a clickable `.seed-badge`; the viewport toolbar shows `#viewport-seed-badge`; the inspector
    shows Seed with copy action plus `Recipe vN` and parent recipe lineage.
  - Locking sends `tweak_of` on generate/SFX generation, `base_seed` + `parent_recipe` on variants, and syncs the
    seed input from the selected asset.
- `tests/test_seed_recipe_version.py` (new): 7 tests - same-seed byte determinism + manifest fields, unseeded
  determinism across sprite/PBR/skybox/Character Forge/auto-map, validation + legacy manifest + v1 migration,
  refine/vision/paint-edit version bumps, variant lineage + contact sheet, live FastAPI `/api/generate` tweak_of /
  `/api/variants` parent_recipe / `/api/recipe/{id}` export, static UI wiring.

### Why
- Creators need reproducible assets and recipes: the same prompt + seed must rebuild the same asset, and every
  tweak/refine/variant must keep a version + parent chain instead of silently overwriting provenance.

### Verification
- `python -m py_compile server.py generators/recipe_dsl.py generators/pipeline.py generators/variants.py generators/projects.py generators/character_forge.py generators/pbr_texture_gen.py generators/skybox_gen.py generators/level_studio.py generators/advanced_edit.py` -> OK.
- `node --check web/js/app.js` -> OK.
- `python -m pytest tests/test_seed_recipe_version.py tests/test_docs_media.py tests/test_mcp_server.py tests/test_phase_a.py -q` -> 20 passed.
- `python -m pytest tests/test_generator.py tests/test_phase_a.py tests/test_phase_b.py tests/test_level_studio.py tests/test_docs_media.py tests/test_mcp_server.py tests/test_engine_prebuilt.py tests/test_all_6_upgrades.py -q` -> 24 passed.
- `python tests/test_web_export.py` -> all passed; `python tests/test_phase_c.py` -> passed 100%.

## Phase 6 - Serialized GPU task queue + Low-VRAM mode

**Status:** complete.

### What changed
- `generators/gpu_queue.py` (new, stdlib only):
  - `GPUTaskQueue` FIFO queue: `slot(label)` context manager gives each ticket exclusive turn in arrival order;
    new work waits for any in-flight unload hook so hooks never overlap a GPU task. `status()` reports `busy`,
    `active_task`, `active_for_s`, `waiting`, `queued`, `queue_depth`, `total_served`, `recent` (last 12
    `{task, seconds, waited_s, finished_at}`).
  - Persistent daemon unload worker: after the queue drains (`drained` = all tickets served) it waits a debounce
    window (`unload_idle_delay`, 0.25 s); new work inside the window cancels the pending hook and re-arms it when
    the next batch drains, so one hook fires per drained batch (not per task). `unload_state()` ->
    `{configured, webhook, command, running, last}`; `run_unload_now(reason)`, `wait_unload_idle(timeout)`.
  - `run_unload_hooks(reason, webhook, command)`: never raises; webhook = HTTP POST JSON
    `{event: "gpu_queue_idle", reason, timestamp}` (only `http://`/`https://`, proxy bypass via
    `local_ai._urlopen` for local/LAN hosts, 10 s timeout, URL not echoed in result); command = `subprocess.run(
    shell=True, timeout=30)`; combined `ok` is False if any configured hook fails.
  - Module API: `GLOBAL_GPU_QUEUE`, `gpu_slot(label)`, `is_low_vram_mode()`, `get_gpu_queue_status()`
    (adds `low_vram_mode` + `unload`), `run_unload_hook(reason)`.
- `generators/local_ai.py`: settings keys + defaults/coercion for `low_vram_mode` (False), `unload_webhook`,
  `unload_command`; `_NO_KEEP_ALIVE` cache; `_build_payload` adds `keep_alive: 0` only for `ollama` when
  Low-VRAM Mode is on (never for llama.cpp / other servers); `_strip_unsupported` drops `keep_alive` on 400/422
  and remembers the host; `chat_completion` / `chat_completion_stream` wrap their HTTP work in
  `gpu_slot(...)` outermost, then `ai_memory.acquire_slot0(...)` (lock order GPU -> slot0).
- `generators/ps2_blender.py`: `ps2_bake_settings(tex_size, low_vram, vram_info)` -> `{tex_size, use_gpu_bake,
  bake_samples, ao_samples, bake_margin, low_vram_mode}` (Low-VRAM: 512 px max, CPU bake, 8/6/4; normal: 16/12/6
  and GPU bake only when VRAM detected, not `co_op_cpu_bake`, `usage_pct < 85`); fixed `used_pct` -> `usage_pct`
  bug (kept `used_pct` fallback); bpy script reads `BAKE_SAMPLES` / `AO_SAMPLES` / `BAKE_MARGIN` from CFG;
  Blender run wrapped in `gpu_slot("Blender PS2 bake")`.
- `generators/blender_backend.py`: `run_blender_script` subprocess wrapped in `gpu_slot("Blender script")`.
- `generators/engine_bridge.py`: GPU slots around the leaf launches/checks only: `run_headless_check`
  ("Engine headless test"), `run_lua_smoke` ("Engine Lua smoke"), `screenshot_scene` ("Engine screenshot"),
  `launch_native_engine` ("Native engine launch" - stop + Popen only; the game window runs on its own).
  `engine_status()` schema and the old "CodeForge Engine binary not built yet." strings are unchanged.
- `server.py`: `AISettingsRequest` accepts `low_vram_mode`, `unload_webhook`, `unload_command`;
  `GET /api/gpu-queue/status`; `POST /api/gpu-queue/unload` (400 when no hook is configured).
- Web UI: top-bar `#gpu-pill` / `#gpu-status-text` pill (click = poll + toast; busy styling `.pill-status.busy`),
  `pollGpuQueue()` called from `checkAI()` and every 4 s; AI modal gets a visible "Low-VRAM Mode (8GB GPU)"
  checkbox (`#ai-lowvram-in`) and, under **More options**, unload webhook + unload command inputs
  (`#ai-unload-webhook-in`, `#ai-unload-command-in`) filled/saved by `ai_connect.js`.
- `README.md`: documents `POST /api/gpu-queue/unload`.
- `tests/test_gpu_queue.py` (new, 14 tests): FIFO order + status while blocked; status shape; settings persistence
  (coercion, legacy file, API); fake Ollama/llama.cpp server verifying `keep_alive: 0` only for Low-VRAM Ollama
  (chat + stream), rejection fallback, llama.cpp `chat_template_kwargs`; `ps2_bake_settings` matrix + script
  constants; PS2 Blender cfg + GPU slot (low-VRAM and normal); `blender_backend` GPU slot; engine bridge slots for
  headless/Lua/smoke/screenshot/launch/stop; unload hook batch-once + marker command + webhook payload; debounce
  reset on new work; `run_unload_hooks` validation; global queue auto hook + `/api/gpu-queue/*` + `/api/ai/settings`
  round trip; static UI wiring.

### Why
- On 8 GB GPUs a local LLM, a Blender bake and a native engine run at the same time exhaust VRAM and crash.
  Serializing every heavy leaf task through one queue, lightening bakes and unloading Ollama after each request
  keeps the whole Studio usable on 8 GB cards, with an optional user hook to free VRAM after a batch.

### Verification
- `python -m py_compile generators/gpu_queue.py generators/local_ai.py generators/blender_backend.py generators/ps2_blender.py generators/engine_bridge.py server.py` -> OK.
- `node --check web/js/app.js web/js/ai_connect.js web/js/scene_composer.js` -> OK.
- `python -m pytest tests/test_gpu_queue.py -q` -> 14 passed.
- `python tests/test_local_ai.py` -> 19 checks passed.
- `python -m pytest tests/test_gpu_queue.py tests/test_seed_recipe_version.py tests/test_docs_media.py tests/test_mcp_server.py tests/test_phase_a.py -q` -> 34 passed.
- `python -m pytest tests/test_generator.py tests/test_phase_a.py tests/test_phase_b.py tests/test_level_studio.py tests/test_docs_media.py tests/test_mcp_server.py tests/test_engine_prebuilt.py tests/test_all_6_upgrades.py -q` -> 24 passed.
- `python tests/test_web_export.py` -> all passed; `python tests/test_phase_c.py` -> passed 100%.

## Phase 7 - Map Maker -> native Bevy scene/Luau converter

**Status:** complete (resumed and finished 2026-12-23 after the previous session ran out of usage; Phases 1-6 re-verified first: 36/36 tests green).

### Audit findings before resuming
- No Phase 7 code existed on disk (working tree clean at the Phase 6 commit); `tools/mcp_server.py` already
  delegates `convert_level_to_bevy` to `generators.level_to_bevy.convert_level_to_bevy` (lazy import), so that
  MCP tool currently fails at call time until this module exists.
- The pre-existing `engine_bridge.import_map_maker_level()` reads an OBSOLETE level format (`brushes`/`items`
  top-level keys) while the Map Maker has written `objects[]` (`type: brush|asset|<gameplay entity>`) since
  `codeforge-level` v1, and it emits engine-invalid `kind:"player"` / `physics:"character"` entities. The engine
  only supports `physics: static|dynamic|kinematic|none` and has no scene `kind:"player"` - the player must come
  from `cf.spawn_controller` in the Luau script. It is rewired to delegate to the new converter.

### Design (implements the Phase 7 spec)
- New `generators/level_to_bevy.py` - single entry point `convert_level_to_bevy(level_name, scene_name=None,
  write_script=True, output_dir=None, workspace_root=None)` used by the Python API, the server endpoint,
  `cli.py to-bevy`, the MCP server and (via delegation) `engine_bridge.import_map_maker_level`.
- Writes into the ACTIVE workspace (or an explicit `workspace_root` for tests):
  - `scenes/<level>.json` - a `SceneManifest` matching `engine/src/scene.rs`: sun/moon directional light,
    ambient/sky/fog/exposure mapped from level settings (`light_units:"three"` so Map Maker light numbers mean
    the same as the browser runtime), ground plane-box, every brush shape (box/wall/floor bottom-aligned at
    `pos.y`; cylinder/pillar via `radius`+`height`; ramp as a rotated slab whose top face matches the browser
    wedge slope; stairs as `max(2, round(h/0.2))` step boxes rising toward local +Z), library `.glb` props
    (`fit_height`/`ground`), lamps as `point_light` (browser `LAMP_SCALE` x10), ambient `sound` entities as
    looping `audio_source`s, closed buyable doors as visuals+static colliders, and `empty`+`tags` markers for
    every gameplay entity.
  - `scripts/<level>_survival.lua` - generated from `generators/templates/survival_gamemode.luau`: the full
    wave-survival game (rounds, zombie spawning through boarded windows with runner chance from
    `run_from_round`, chase/pathfinding, hitscan shooting with spread/pellets/headshots, points, drops
    (ammo/one-shot/double cash/shockwave), buyable doors + zone activation, wall weapons (half price ammo when
    owned), perks (iron_hide 250 HP etc.), mystery crate roll, power switch (lights x1.6, ambient x1.4),
    overcharger (damage x2), shock traps, ammo crates, extraction win, health regen after 4 s, second-wind
    revive, HUD + game-over/victory screens, R to restart) using only the documented cf.* Luau API.
  - `assets/data/<level>_gameplay.json` - entity metadata the script reads via `cf.load_json` (rules, zones,
    weapons, enemies, spawn point, per-type entity lists with scene entity names).
  - `assets/{models,textures,audio}/` - every referenced `/output/...` or asset-source `.glb/.png/.wav` copied
    from the Studio library and rewritten to engine-relative paths.
- `server.py`: `POST /api/levels/{name}/to-native`. `cli.py`: `to-bevy <level>` command.
  `web/levels.html` + `web/js/level_editor.js`: "Send to Native 3D Engine" button.
- `tests/test_level_to_bevy.py`: schema-mirror validation parsed from `engine/src/scene.rs` field names,
  full-conversion golden checks (every brush shape, all entity types, asset copying, determinism), MCP tool
  round trip, endpoint test, and - when `engine/target/release/codeforge_engine.exe` exists - real
  `--validate-lua` + `--headless-test` + `--lua-smoke 300` verification of the emitted scene and script.

### What was implemented (resumed session)
- `generators/level_to_bevy.py` (new): `convert_level_to_bevy()` + `_AssetCopier` (library URL -> workspace
  `assets/{models,textures,audio}` copies with collision-safe naming), brush conversion for all 7 shapes
  (bottom-aligned boxes, cylinder/pillar via `radius`+`height`, ramp as a rotated slab whose top face matches the
  browser wedge slope, stairs as `max(2, round(h/0.2))` step boxes rising toward local +Z), props with
  `fit_height`/`ground`, lamps (`LAMP_SCALE` x10, three light units), `audio_source` ambience, closed doors as
  scene visuals + static colliders, `empty`+`tags` markers for the 9 script-owned gameplay types, sun from
  elevation/azimuth, ground with texture tiling, and the gameplay metadata document.
- `generators/templates/survival_gamemode.luau` (new, ~900 lines): the generated wave-survival game. Faithful
  port of `web/js/engine/cf_runtime.js` semantics: round math (`zombies_base + per_round*(round-1)`, spawn cadence
  `max(0.35, 2.2 - round*0.12)`, runner chance `min(0.85, 0.15*(round-run_from+1))`), zombie window -> inside ->
  chase state machine with `cf.find_path` + raycast wall-slide, boards knocked off per spawn, hitscan shooting
  (spread/pellets/headshot via raycast `part`, blood particles, `cf.weapon_kick`, hitmarker), 4 drop types
  (ammo/one-shot/double cash/shockwave), the full `interact()` table (doors+zones, half-price wall-buy ammo,
  perks incl. iron_hide 250 HP + fleet_foot controller speed, mystery crate 3 s roll, power switch with lights
  x1.6 + ambient x1.4, overcharger damage x2 with 3 s animation, traps 80 dps + sparks + cooldown, ammo refill,
  extraction win), health regen after 4 s at 60 hp/s, second-wind revive, cf.ui HUD (points/round/ammo/health bar/
  prompt/messages/power/perks), game-over + victory overlays, and a full data-driven `resetGame()` on R.
- `engine_bridge.import_map_maker_level` rewired to delegate (accepts `name`, `name.level.json`, `name.json`);
  the obsolete-format implementation and its dead `_hex_to_rgba` helper were removed.
- `server.py`: `POST /api/levels/{name}/to-native` (`LevelToNativeRequest {scene_name?, write_script?}`).
- `cli.py`: `python cli.py to-bevy <level> [--scene NAME] [--no-script]`.
- `web/levels.html` + `web/js/level_editor.js`: "🚀 Send to Native 3D Engine" toolbar button (saves first when
  dirty, posts to the endpoint, toasts scene/script/entity/asset counts + warnings + how to launch).
- README "Map Maker to native 3D engine" section corrected to the implemented commands/endpoint.

### Bugs found and fixed during verification (real-engine loop)
1. Luau: missing `end` in `fmt()` and `{...}[kind]` table-literal indexing (needs a named local) - caught by
   `codeforge_engine --validate-lua`.
2. **`local function on_start/on_update` are invisible to the engine** - it fetches them from the Lua globals
   (`lua.globals().get("on_start")`); the first smoke run therefore executed nothing (`commands:{}`). Fixed by
   declaring them global. This is the key integration lesson for all generated scripts.
3. `lightsData` accumulated duplicates on restart; trap cooldown read another trap's field; drop pickup loop
   double-despawned; `spawnZombie` lacked the spawner back-reference for the window->inside transition;
   forward-referenced locals (`damagePlayer`, `spawnDrop`, `buildWorld`) needed pre-declaration.

### Verification
- `python -m py_compile generators/level_to_bevy.py generators/engine_bridge.py server.py cli.py tests/test_level_to_bevy.py` -> OK.
- `node --check web/js/level_editor.js` -> OK.
- `python -m pytest tests/test_level_to_bevy.py -q` -> **9 passed** (incl. the real-engine test).
- Real engine on a built starter map (`new_level("starter", rooms=3, seed=7)`): `--validate-lua` ok;
  `--headless-test` ok (65 scene entities, script loaded); `--lua-smoke 420` ok with
  `commands: {spawn: 49, spawn_controller: 1, set_position: 235, set_rotation_y: 235, set_light: 106, ui: 4669}`,
  `entities_alive: 112`, `errors: []`, `missing_assets: []`, and visible HUD text
  (`POINTS 500`, `ROUND 1`, `8 / 80`, `M9 Sidearm`, `POWER OFF`, shock-trap prompt).
- Regression: `pytest tests/test_codeforge_engine.py tests/test_mcp_server.py tests/test_level_studio.py
  tests/test_all_6_upgrades.py tests/test_phase_a.py tests/test_phase_b.py -q` -> 17 passed, 1 skipped;
  `python tests/test_web_export.py` + `python tests/test_phase_c.py` -> all passed (both are script-style, not pytest).
- Note: `tests/test_web_export.py` / `tests/test_phase_c.py` call `sys.exit()` at module level, so a plain
  `pytest tests/` collection crashes on them (pre-existing); run those two with `python`.

## Phase 8 - Rust backend parity

**Status:** complete (scoped: front-door parity + audit tooling + warning cleanup; the multi-week 0%-fallback
generator port stays tracked in `docs/dev/PORT_STATUS.md`).

### Audit before editing
- `rust/app` is an axum front door: native handlers (web_static + core_reads + units) merge into one router whose
  `.fallback(original::proxy)` forwards everything else to the Python server it starts on a free port; the auth
  middleware 404s any path missing from the GENERATED `rust/app/src/py_routes.rs` table before routing.
- **Parity bug found:** `py_routes.rs` was generated before Phases 6-7 added their endpoints, so under
  `START_CODEFORGE_RUST.bat` the Studio's 4-second GPU-pill poll (`/api/gpu-queue/status`), `/api/gpu-queue/unload`
  and the new `/api/levels/{name}/to-native` were 404'd instead of proxied.
- `/api/engine/scene/import-map` is NOT natively wired (engine-bridge-rs has no `import_map_maker_level`), so the
  copilot's `engine_import_map` action reaches the new Python converter even under the Rust front door.
- No WebSocket routes exist in server.py (the two SSE streams are plain GET routes, covered by the proxy).
  Static handlers (`/`, `/levels`, `/engine-editor`, `/static/*`, `/output/*`, `/play-web/*`) are native in
  `web_static.rs` and serve the live `web/` files, so the new Map Maker button works there too.

### What changed
- `rust/app/src/py_routes.rs`: regenerated with `python rust/port_tools/gen_py_routes.py` (159 -> 162 routes;
  adds the three endpoints above).
- `rust/port_tools/audit_route_parity.py` (new): reusable route-by-route audit - server.py routes vs native Rust
  handlers vs the generated table; fails when the table is stale. Result: **162 routes = 70 native + 92 proxied,
  table OK**.
- `rust/app/src/units/mod.rs`: removed unused `delete`/`put` imports (the pre-existing warning Phase 1 noted).
- `engine/src/lua_runtime.rs`: removed the never-read `std_modules` field (the pre-existing dead-code warning).

### Verification
- `cargo check --manifest-path rust/app/Cargo.toml` -> Finished, **0 warnings**.
- `cargo check --manifest-path engine/Cargo.toml` -> Finished, **0 warnings**.
- `cargo test --manifest-path rust/engine-bridge-rs/Cargo.toml` -> 3 lib + 1 integration (export_prebuilt) passed.
- `cargo test --manifest-path engine/Cargo.toml` -> 4 passed, 0 failed.
- `python rust/port_tools/audit_route_parity.py` -> PARITY TABLE OK (162/162 covered, 70 native, 92 proxied).
- No recorded HTTP case covers the three new endpoints (`rust/app-cases/http` = 150 cases, none matching), so the
  replay suite is unaffected by the Python-side changes.

## Distribution - install-anywhere Windows package (2026-12-23, user request)

**Status:** complete. `dist/CodeForgeStudio-1.0.0-win-x64.zip` (118.9 MB) - extract anywhere,
double-click `CodeForgeStudio.exe`, browser opens the studio. No Python/pip/Rust needed on the target.

### What was built
- `rust/app/src/bin/studio_launcher.rs` (new `studio_launcher` bin -> `CodeForgeStudio.exe`): finds the
  install folder, picks a free port (CODEFORGE_PORT/8787 scan), creates install-local `output/`+`levels/`,
  sets `CODEFORGE_BASE_DIR`/`CODEFORGE_REPO_ROOT`/`CODEFORGE_BACKEND_EXE`/`CODEFORGE_OUTPUT_DIR`/
  `CODEFORGE_LEVELS_DIR`/`CODEFORGE_AI_SETTINGS`, starts the Rust front door, raw-socket health poll
  (180 s budget), opens the browser, passes the child's exit code through. Std-only, 0.3 MB.
- `rust/app/src/original.rs`: the front door no longer depends on the compile-time checkout -
  `CODEFORGE_REPO_ROOT` overrides the baked ROOT (current_dir + resolve), and `CODEFORGE_BACKEND_EXE`
  starts a packaged backend exe directly instead of `python rust/port_tools/run_original.py`.
  Dev/replay behavior is unchanged when the env vars are absent.
- **One BASE_DIR for the whole install**: all 16 `generators/*` modules that derived
  `BASE_DIR = Path(__file__).resolve().parent.parent` now honour `CODEFORGE_BASE_DIR` when set
  (dev/replay set it to the repo root - identical value, zero behavior change; the packaged launcher
  sets it to the install folder, so the frozen backend and the Rust front door share `web/`, `skills/`,
  `engine/`, `workspaces.json`, `asset_library.db`). Verified: 42 pytest green after the patch.
- `packaging/build_studio_release.py` (new): cargo release build -> PyInstaller onedir of `server.py`
  (excludes torch/cv2/pygame/matplotlib/Qt - 2.5 GB of build-machine-only DLLs; bundles
  `generators/templates` for the Phase 7 Luau generator) -> assembles web/, skills/, docs/dev,
  engine/ (exe + assets), server/, fresh output/ + levels/, README.txt, LICENSE, TUTORIAL_GUIDE.md,
  build-info.json -> zips. User data is never bundled (fresh staging, ai_failures.jsonl excluded).
- `packaging/smoke_test_dist.py` (new): extracts the zip, runs the real launcher, and verifies
  18 checks: binaries present, health, web UI, levels API, `/api/engine/status` finds the bundled
  engine, PUT level -> POST to-native -> scene + Luau script + gameplay data land in the install,
  data stays install-local, and the BUNDLED engine runs the converted scene (`--lua-smoke 240`,
  zero errors). **18/18 passed.**

### Verification
- `python packaging/build_studio_release.py 1.0.0` -> 118.9 MB zip (first attempt was 2.6 GB before
  the torch/cv2/pygame excludes - fixed).
- `python packaging/smoke_test_dist.py` -> 18/18 (twice, including the engine smoke of the converted scene).
- BASE_DIR patch regression: `pytest tests/test_level_studio.py tests/test_codeforge_engine.py
  tests/test_level_to_bevy.py tests/test_gpu_queue.py tests/test_engine_prebuilt.py` -> 42 passed, 1 skipped.
- `cargo build --release` (rust/app): both bins, 0 warnings.

### Final Verification Checklist (run 2026-12-23)
- Python: `py_compile` on every edited file OK; `pytest tests/test_level_to_bevy.py` 9/9; Phase 1-6 suites
  (docs/media, engine_prebuilt, seed_recipe, gpu_queue, all_6_upgrades, codeforge_engine, mcp_server, level_studio,
  phase_a/b) 53 passed + 1 skipped; `python tests/test_web_export.py` + `test_phase_c.py` all passed.
- Rust: cargo check rust/app + engine warning-free; engine-bridge-rs tests 4/4; engine cargo test below.
- `git status`: only intentional changes (see commit); no stray temp files (tests use system temp dirs).
