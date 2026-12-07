# CodeForge → Rust: 1:1 port plan

Source: `D:\asset generator`, as of commit 40652d7 (2026-12-07). Target: this folder. Nothing is built inside the source folder.
The port must keep every feature, function, option and tool. "Done" means the Rust app gives the same answers as the Python app on recorded traffic, not just that it compiles.

## What is being ported

| Part | Size | Rust target |
|---|---|---|
| `server.py` (FastAPI) | 150 routes | `axum` server, same paths, same JSON |
| `generators/*.py` (pipeline, Copilot, Map Copilot, local AI client, rigging, mesh builder, level studio, engine bridge, Blender script builder, ...) | about 24,900 lines | one crate per area (see below) |
| other Python (tools/, tests/) | about 7,200 lines | `codeforge-cli` and the Rust test suite |
| `web/` (Studio UI, editors, web player) | about 14,300 lines JS/HTML | kept as-is and served by the Rust server: it is the browser UI, not Python |
| `engine/` (Bevy/Rapier/mlua) | already Rust, about 6,400 lines | moved over unchanged as a workspace member |
| `skills/*.md`, `how to for ai.md` | text | copied; the Copilot prompts read them the same way |

External programs (Blender, the local llama.cpp server on :8081, image/3D model servers) stay external. The Rust code calls them the same way the Python does: the same subprocess arguments and the same HTTP requests.

## Method: rust-anything (https://github.com/erkamyaman/rust-anything, MIT)

The whole-app flow for a server:
1. `rust-anything analyze "D:\asset generator"` gives a ranked plan. It needs no model.
2. `rust-anything app record --http` records the Studio server's answers to every request. Use a scratch `CODEFORGE_OUTPUT_DIR`, `CODEFORGE_AI_SETTINGS` and `CODEFORGE_LEVELS_DIR`, on a port other than 8787, and never call `/api/ai/launch` or `/api/browse-folder`. Seed the recording from the existing `tests/*.py` and add cases for each of the 150 routes. Use `--effects http` so calls to the local AI and generators are recorded too.
3. `rust-anything app front-door` makes a Rust binary that owns the entry point and passes every route that is not ported yet to the Python server.
4. `rust-anything app wire` moves routes over area by area. `app replay` must stay at 100% while the fallback rate falls.
5. `rust-anything obligations --check` must list nothing (every route, flag and env var exercised). Then `app lift` leaves a pure Rust app.

## Crate layout (cargo workspace)

```
codeforge-server     axum routes and static web/ files (the front door becomes this)
codeforge-core       paths, workspaces, settings, projects, library and registry JSON
codeforge-ai         local AI client, Copilot actions, Map Copilot, memory, skills loader
codeforge-pipeline   asset pipeline, Blender script builder (ps2_blender), glb material tool
codeforge-mesh       mesh builder, rig_2d, rig_3d, advanced edit
codeforge-levels     level studio, map maker
codeforge-bridge     engine bridge: scene, assets, native and web export
codeforge-engine     the existing Bevy engine (moved unchanged)
codeforge-cli        tools/copilot_cli.py and the other tools
```

## Order (each step is gated before the next)

1. Workspace skeleton, the engine moved in and building, `web/` served, all routes falling back to Python.
2. core: workspaces, settings, projects, library (most routes depend on these).
3. bridge: scene, export, export-web (already close to Rust; the engine tests cover it).
4. ai: local AI client, then Copilot actions (`test_copilot_actions`, `test_ai_knows_everything` ported).
5. pipeline and mesh: the Blender script text must be byte-identical (recorded).
6. levels and Map Copilot.
7. cli and tools; obligations check; lift. The Python server is no longer needed.

## Needs the user's OK before starting

- Installing rust-anything (`cargo install rust-anything`, a download from crates.io).
- New crates (axum, tokio, serde, reqwest, ...): `cargo fetch`, also a download.
