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

**Status:** pending.

## Phase 4 - Stdlib MCP server

**Status:** pending.

## Phase 5 - Deterministic seed locking + recipe versioning

**Status:** pending.

## Phase 6 - Serialized GPU task queue + Low-VRAM mode

**Status:** pending.

## Phase 7 - Map Maker -> native Bevy scene/Luau converter

**Status:** pending.

## Phase 8 - Rust backend parity

**Status:** pending.
