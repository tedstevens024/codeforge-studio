# Handoff Note for Claude Opus — CodeForge Studio Pro & DEADLINE v13

## 2026-12-07 Update (Gemini 4 Neon, commits `7147260`, `6588d1a`, `042471c`)
> **Full details in [`HANDOFF_CLAUDE.md`](HANDOFF_CLAUDE.md).** Picked up after Claude's `94a214e` handoff in `HANDOFF_NEON.md`:
- **DEADLINE 1:1 Native Port Finished & Exported (`bonsai-27b` wrote all Lua):** Completed Steps 6c–12 (`enemies.lua`, `progression.lua`, `hud.lua`, `effects.lua`, `extras.lua`, `menus.lua`, `weapons.lua`, `shooting.lua`, `main.lua`) and exported **191 files** with the **release** binary to `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` (`PLAY_DEADLINE.bat`).
- **Audio & Graphics/Perf Engine Upgrades (`engine/`):**
  - Fixed zero `.wav` audio by adding `features = ["wav"]` (`hound v3.5.1`) to `bevy` in `engine/Cargo.toml` (verified `audio_loaded: 3/3`).
  - Fixed `#RRGGBBAA` 8-digit hex UI colors in `engine/src/lua_runtime.rs` (was shifting alpha into blue!).
  - Replaced 900 individual `RainDrop` entities with **1 batched dynamic `Mesh`** (1 draw call) + excluded `RainDrop`/`Particle` from `update_hitboxes`.
  - Added `ParticleCache` (8× fewer tris, zero per-burst mesh allocs), `SoundCache`, `Msaa::Off` + `Fxaa::default()`, **8× Anisotropic Filtering**, `DirectionalLightShadowMap { size: 2048 }`, `--bench-fps <secs>`, and compiled `target/release/codeforge_engine.exe`.
  - Walked `bonsai-27b` through `dirty()` HUD caching in `hud.lua` and particle burst caps in `effects.lua`.
  - **VRAM Note:** `llama-server` (Bonsai 27B) uses `7,762 / 8,192 MiB` VRAM on the RTX 3060 Ti, causing WDDM PCIe paging when running simultaneously; closing `llama-server` frees 7.5+ GB VRAM for full native framerate.
- **Audit, Tests & Training:** 0 Python syntax errors; **11/11 core test suites passed** (`test_codeforge_engine` 9/9 in 0.93s, `test_copilot_actions` 17/17, etc.); `web/index.html` 0 duplicate IDs; updated `how to for ai.md`, `skills/unified_engine.md`, and `skills/copilot_lessons.md`.

---

## 2026-12-06 Late Update (Gemini 4 Neon, commits `f0da44c` → `cfd3644`)
> **Full details in [`HANDOFF_CLAUDE.md`](HANDOFF_CLAUDE.md).** Everything below is committed on `master`, tested, and live on `http://127.0.0.1:8787`:
- **CodeForge Unified Native Engine (`engine/`):** Rust `1.100.1` + Bevy `0.20.1` + Rapier3D `0.36.1` (`bevy_rapier3d 0.37.0`) + Lua `5.5.1` (`mlua 0.12.3` vendored) + WGSL (`wgpu 30.0.2` / `naga 31.0.1`), full-screen Fyrox-style 3D Scene Editor (`/engine-editor`) with TransformControls, Multilayer Terrain + Rapier HeightField, Ragdoll Joints, ABSM Graph, Spatial 3D Audio, Engine Binary Auto-Updater, and Standalone Game Export.
- **Isolated Multi-Workspaces & GUI Cleanup:** `generators/workspaces.py` (each workspace has its own `assets/scenes/scripts/shaders/prefabs/levels`), single sidebar Workspace Bar (`+ / − / ✏`), one-click `🗑` delete on every sidebar asset card, decluttered `🛠 Tools ▾` header, Superseded Build Archiver (`🗄️`), and 3D Reference-Photo Onion-Skin Overlay (`🖼️ Ref Overlay`).
- **AI Copilot Full-Engine Control + Training:** 10 new `<studio_action>` commands + `skills/unified_engine.md` + `skills/copilot_lessons.md` + Copilot Reference Photo Upload (**📷**) + `_repair_wgsl_rust_if()` auto-fixer.
- **Live Local-AI (`bonsai-27b`) Native DEADLINE Port Completed & Exported:**
  - Exported playable build at `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` (`PLAY_DEADLINE.bat`, `codeforge_engine.exe`, 21-entity `scenes/default_scene.json`, validated 9-weapon `scripts/deadline_game.lua`, validated `assets/shaders/deadline_apocalypse.wgsl`, 54 `.glb` models, 30 `.wav` SFX).
  - Full FPS Lua 5.5 APIs (`cf.set_hud`, `cf.spawn_glb`, `cf.despawn`, `cf.play_sound`, `cf.set_weapon_model`, `cf.weapon_kick`, `cf.get_camera`, `cf.get_crosshair_hit`, `cf.is_key_just_pressed`, crosshair `+`, camera-child `WeaponViewmodel`) + runtime portable `engine_root`.
  - **Verification:** `deadline_game.lua` (`--validate-lua` ok), `deadline_apocalypse.wgsl` (`--validate-wgsl` ok), standalone headless run (**0 Lua runtime errors**), `test_codeforge_engine.py` (**9/9**), `test_copilot_actions.py` (**17/17**).
- **Planned Next for Claude:** Lua-driven glTF skinned animation playback (`cf.play_anim`), Rapier3D player capsule character controller, WASM web export target (`wasm32-unknown-unknown` already installed), and playtest/polish of the native DEADLINE port.

---

## 2026-12-06 Full feature test + fixes (Claude, commits 3b03baf, 2491ddf)
The user said the Map Maker opened a blank window. Most likely cause: the server was not running because START_GENERATOR.bat crashed (python-multipart missing under Python 3.15; fixed in 3b03baf: the launcher now prefers a Python that already has the packages). Hardening in 2491ddf:
- three.js 0.170 + three-mesh-bvh are vendored in `web/vendor/` (no CDN). Studio, Map Maker and exported games load them locally; export copies the folder into `engine/vendor`.
- `web/levels.html` has a boot guard: a red banner explains start-up failures instead of a blank page.
- `server.py` pins MIME types with `mimetypes.add_type` (Windows registry can map .js to text/plain, which blanks module pages; .glb was untyped).
- pbr_texture_gen / projects / skybox_gen / studio_pro_v11 now use `get_output_dir()` (honour CODEFORGE_OUTPUT_DIR).
Tested in the browser on a scratch server: every Map Maker tool, play mode, export; ~190 Studio handlers incl. AI generate (3D via Blender, ~3 min), refine, Copilot, vision critique, PBR, skybox, Character Forge, Code Lab, diagnostics, tour; all 23 parameter-free GET routes; tests/test_level_studio.py, test_local_ai.py, test_generator.py, test_phase_a.py (run as plain scripts, not pytest) all pass.
Bugs fixed: stale timeline clip after switching assets; zone/weapon delete left dangling references; Ctrl+S swallowed save errors; Code Lab 2D template failed its own sprite check; diagnostics said "Not found" next to a green tick for Blender; AI timeouts were reported as "is it running?"; refine/vision timed out (now 180 s / 300 s); Copilot only sees the first 6500 chars of `how to for ai.md`, so the Map Maker summary is now near the top; packs that don't fit the asset ask first.
Test hygiene: tests and Studio actions write `projects.json` and `skills/learned_wins.json` in the repo (those paths ignore CODEFORGE_OUTPUT_DIR); restore them with git after testing. `/api/browse-folder` opens a native dialog on the server: don't call it in automated tests.

## 2026-12-06 Any local AI + first-run setup (Claude)

CodeForge no longer assumes the developer's Bonsai/Tiel servers. It works with any OpenAI-compatible local server, and a new user gets a setup wizard.

- **Connection layer (`generators/local_ai.py`):**
  - Presets for llama.cpp, Ollama, LM Studio, KoboldCpp, Jan, vLLM, text-generation-webui, LocalAI, GPT4All and custom. Old settings files keep their own presets.
  - `normalize_base_url` accepts `host:port`, `/v1` or the full endpoint. `is_local_url` covers localhost and home-network addresses (proxy bypass and the short skill prompt).
  - `scan_local_servers` probes the usual ports at once, with a socket pre-check (about 0.8 s).
  - `list_models` reads `/v1/models`, then `/api/tags`.
  - `detect_server_kind` returns llamacpp, ollama, koboldcpp or openai. `chat_template_kwargs` (no thinking) is sent only to llama.cpp.
  - `resolve_model`: "auto", an empty model or a model the server doesn't have picks the server's first model.
  - An HTTP 400/422 about `response_format` or `chat_template` is retried once without that field, and remembered per server.
  - Errors are readable: unreachable, wrong model, bad API key.
  - `test_ai_connection` sends a one-word chat.
  - If no URL is set, the first scanned server is used and saved.
- **Settings:** `ai_settings.json` is untracked (`.gitignore`) and created on first run. It stores `active_provider, url, model, api_key, temperature, launcher, setup_done`. A file with a URL from an older build counts as set up.
  - `CODEFORGE_AI_SETTINGS` points a test server at a scratch settings file. Use it: the wizard saves settings.
  - The **Launch** button uses the `launcher` setting. The old `D:\llama Ternary Bonsai and tiel\tiel\tiel coder launcher.bat` is only a fallback when it exists. Do not call `/api/ai/launch` in tests: it really starts the launcher.
- **API:** `GET /api/ai/scan`, `GET /api/ai/models?url=&api_key=`, `POST /api/ai/test {url, model, api_key}`. `POST /api/ai/settings` takes partial updates and primes the model in the background.
- **UI:** `web/js/ai_connect.js` (loaded after app.js) contains:
  - The new **⚙ AI Model** modal: Scan list, server type with a hint, address, a model box with the server's model list, Test and Save, and More options (API key, launcher, rerun wizard).
  - The **first-run wizard**: welcome, connect AI (auto-scan; picks the server when only one is found; test), Blender check, done (optional tour).
  - Add `?nowizard` to the URL to suppress the wizard.
  - Model-specific labels (bonsai-27b, Blender 5.2) are now generic.
- **Portability:**
  - `START_GENERATOR.bat` runs from its own folder. It finds `py`/`python`, installs `requirements.txt` on first run, opens the browser and honours `CODEFORGE_PORT`.
  - `server.py --port/--host` (also the `CODEFORGE_PORT` and `CODEFORGE_HOST` variables).
  - `find_blender_exe` checks `CODEFORGE_BLENDER`, then PATH, then any `Blender*` install, Steam, macOS and Linux.
  - Removed hardcoded personal paths: `scene_composer.js` export folder, `BUILD_EXE.bat`.
  - README rewritten as a quick start for new users.
- **Tests:** `tests/test_local_ai.py` (19 checks) runs against a fake server that rejects `response_format`. test_level_studio (53), test_generator and test_phase_a pass.
- **Browser check on :8799:** the wizard found the Bonsai server and tested it (replied OK in 1.6 s), saved it, and the status pill went online. The modal fills in, scans and lists models. Map Maker still loads.
- **Not verified:** real Ollama, LM Studio, KoboldCpp or vLLM servers (only the fake server and llama.cpp); a macOS or Linux start; a clean PC without Python.

## 2026-12-06 Map Maker (Claude): level editor, zombies engine, game export (commit c22ae99)

Open it with the **🗺 Map Maker** button in the Studio header, or go to `http://127.0.0.1:8787/levels`.

- **Files:** `generators/level_studio.py` (format, templates, validation, catalog, export), `web/levels.html` + `web/js/level_editor.js` (editor), `web/js/engine/cf_runtime.js` (shared builders and the game runtime; exported games copy this file), `tests/test_level_studio.py` (53 checks).
- **Storage:** `levels/<name>.level.json` (git-ignored, user content). `CODEFORGE_LEVELS_DIR` overrides it, so point test servers at a scratch folder. Every save keeps a `.bak`; Delete moves the level to `levels/_deleted/`. Extra asset folders are listed in `levels/_asset_sources.json`.
- **API:** `GET /api/levels`, `/api/levels/schema`, `/api/levels/catalog`; `POST /api/levels/new {name, template, theme, rooms}`; `GET/PUT/DELETE /api/levels/{name}`; `POST /api/levels/{name}/duplicate`, `/export {dest_folder}`, `/api/levels/validate`; `GET/POST /api/levels/sources` (+ `/remove`); `GET /api/levels/source-file/{i}/{path}` (refuses paths outside the folder).
- **Level format:** `settings` (sky, fog, sun, ground, sounds, `rules` for points, rounds and zombie scaling), `zones`, `weapons` (stats + `model_glb`, `in_box`), `enemies` (model, health/speed multipliers, first round, weight), `objects` (`brush` / `asset` / gameplay entity, each with `pos`, `rot` in radians, `scale`). Entities face local +Z. A zombie window's spawn point is `outside` metres behind it.
- **Templates:** empty, starter (3 rooms), auto (1-9 rooms; picks props by theme words and the best animated zombie and guns by clip names), arena, explore (walkaround).
- **Gameplay entities:** player spawn, zombie window (boards; player rebuilds them for points), buyable door (opens a zone), wall weapon, perk (Iron Hide, Quick Hands, Fleet Foot, Rapid Fire, Second Wind), Mystery Crate, power switch, Overcharger (weapon upgrade), shock trap, light, ammo crate, escape objective, ambient sound. Power-up drops are Ammo Cache, One Shot, Double Cash and Shockwave.
- **Runtime:** a three-mesh-bvh collider over all solid geometry. The player is a capsule from knee height up for walls, with ground rays for the floor, so stairs, kerbs (up to 0.45 m) and ramps work. Zombies follow a 0.5 m BFS flow field toward the player; closed doors block it. Rounds scale the zombie count and health. Gamepad works. Explore mode has no enemies.
- **Export:** writes `<dest>/<level>/` with index.html, `engine/cf_runtime.js`, level.json (paths rewritten), `assets/` (every `/output/` or source-folder file the level references) and PLAY.bat / play_server.py. three.js loads from the jsdelivr CDN, so the game needs internet the first time.
- **Verified:** in the browser on a :8799 test server, every template creates, validates and plays. Zombies spawn, tear boards, path through rooms and kill a player who stands still. Shooting gives points and kills. Doors, wall weapons, perks (with and without power), power, crate, Overcharger, trap and rounds 1-4 all work. Walls and closed doors block the player. The exported folder runs on its own server. test_generator and test_phase_a still pass.
- **Not done or not verified:** the zombies walk on one ground level only (they don't use upper floors); no multiplayer or split-screen; no pathing for vertical drops; a real hands-on play session with mouse look has not been done (pointer lock can't be driven in the test browser); the old `openSceneComposer` modal still exists but is no longer linked.


## 2026-12-06 update (Claude): DEADLINE lessons, QA gate, local-AI training, DEADLINE rebuilt by the local AI

Commits in D:\asset generator, oldest first: 1927671 ... 8b9a3ef (21 commits; `git log --oneline 1927671^..8b9a3ef`).
Nothing is running: the test servers (8799/8798) and the game server (8899) are stopped. The user's own app on 8787 was not touched, but it had already stopped during the earlier test_50 run (test 54), so start it again with `python server.py`.

### Problems found in DEADLINE's assets, and the fix in CodeForge
- **Guns were one flat metal (0.52 everywhere):** Blender now bakes a per-part metallic map (`_bake_metallic_pass`) and a separate emissive map, so steel reads as steel and grips as polymer.
- **Buildings floated (gas station root 4.1 m up, watchtower 2.2 m):** every non-weapon static asset is now put on the ground (min Z = 0, X/Y centred) before export.
- **The truck was a renamed car:** there is a real `truck` builder, and keyword tables (`_pick_kind`) route helicopter, ambulance, police car, gas station, store, diner, guard tower and similar prompts to the right builder.
- **Stale GLBs counted as success:** Blender runs delete old outputs first and require `PS2_BLENDER_OK`.
- **The game-pack export overwrote game_manifest.json (2 of 51 models listed):** it now merges, and it downsizes embedded textures to the tier's `max_tex`.

### The quality loop (the "10 crucial improvements")
1. `generators/asset_qa.py`: game-readiness QA (scale, ground pivot, per-part metal, rig, triangle budget). `GET /api/qa/{id}`, plus a QA pill in the 3D viewer.
2. Win memory works and is QA-gated: only results that pass QA go into `skills/learned_wins.json` (28 -> 99 wins this session).
3. Failure log: every failed AI attempt goes to `skills/ai_failures.jsonl` (`GET /api/ai/failures`, untracked runtime file).
4. Animation memory: good AI animation clips become few-shot examples too.
5. Blender fallback: when the AI fails 3 times or times out, the Blender builder makes the asset, not flat MeshBuilder geometry.
6. `tools/ai_training_loop.py --url ... --minutes 120`: a timed curriculum against the local model, with a Markdown report in output/_training/. It now waits for a restarting server.
7. Game build lists: `tools/build_game_assets.py <list.json> --url --output-root [--only a,b]`. It replaces a file only if QA is at least as good (a fallback build must be strictly better), and keeps a backup in `assets_backup_<stamp>/`. Supports `pack`, `full_pack` (e.g. zombie_7pack), `anims`, `rename`, `require_nodes`, `require_clips`.
8. QA feedback retry: hard QA problems (scale, empty mesh) are fed back to the AI for one more try.
9. Auto lessons: `generators/ai_lessons.py` turns repeated failures into rules in `skills/auto_lessons.md`. They are injected inside the 1,800-character window the local model reads (`POST /api/ai/distill`).
10. Tier texture downscale and manifest merge on game-pack export.

"Training" here is retrieval (verified examples plus lessons in the prompt). The model's weights are not changed.

### 2-hour training run (output/_training/training_20261206_034737.md)
- 66 generations. 3D: 32 of 41 real runs right on attempt 1, 7 fixed on retry, 2 fallbacks (both before the fixes below). Audio 9/9 on attempt 1. 10 "errors" were deliberate server restarts to load fixes.
- Animation: 21 AI clips, 13 fell back to procedural. Most failures are JSON broken at ~2,000 characters ("Expecting ',' delimiter"); salvage now keeps the good keyframes, and the failure log records the text around the error, so the next run shows the exact pattern.

### Fixed during training and the DEADLINE rebuild (each found by the run itself)
- **Painted colours lost on round parts:** the edge-wear mask covered whole low-poly cylinders, so the red barrel baked beige. Ramp 0.565-0.64 gated by chip noise; saturated colours are low-metal paint (7dda886).
- **3D scripts cut off at the token cap** ("'(' was never closed" 3x): 3D cap 1400 tokens with a 180 s timeout, `salvage_truncated_code`, and a "write a shorter script" hint (4cdbee7, 7ea0133).
- **Characters failed QA for "no rig" before rigging:** now a note until an animated GLB exists (d0ed4d2).
- **`attach_to_socket` on props/buildings, guessed socket names:** bounding-box sockets (top/base/front/back/left/right/center plus aliases), and unknown names resolve by spelling, side, keyword family, then top (715b0e7, 906620b).
- **`add_part(..., emissive_rgb=...)`:** colour/emission keywords now make a material (906620b).
- **An AI timeout skipped the Blender fallback** (sniper came out as MeshBuilder) (7ea0133).
- **AI builds welded wheels/rotors into the body:** Wheel_*, MainRotor, TailRotor stay child nodes (cb059f3).
- **A rebuilt zombie lost hit_react/roar** (used by boss/riot/juggernaut): build lists use `full_pack: zombie_7pack` and `require_clips` (da01b31).
- **test_all_25_features overwrote the user's active AI provider** (b1fcec5).

### DEADLINE rebuilt with the local AI
- 48 of 49 assets rebuilt by Bonsai (`ai-ps2-blender`), every final build on AI attempt 1, all QA 100 including wheels/rotors and the 7-clip zombie packs. `aaa_kriss_vector_anim.glb` was kept: its rebuild scored 75 against the old 100.
- Reports: `deadline_assets_report_*.json` in the game folder. Backups: `assets_backup_20261206_055047/`, `_060622/`, `_071128/` (originals before replacement).
- The game loads all 48 GLBs with no fallbacks and plays. game.js accepts both clip naming styles (shoot/fire, draw/equip).

### Verified at the end
Offline suites pass: test_generator, test_phase_a/b/c, test_qa_retry, test_ps2_blender, test_all_25_features, test_all_6_upgrades. API smoke test: 84/84 endpoints.

### Still open
1. FPS hands look washed-out white close up under the game's flashlight and bloom (seen in DEADLINE; check the hand material albedo or the viewmodel envMapIntensity/exposure).
2. Animation AI: 38% of clips still fall back. Read the new "...AT ERROR:" snippets in ai_failures.jsonl after the next run and add a targeted rule or repair.
3. Add clip-name checks to asset_qa for archetypes (zombies: walk/attack/hit/death/roar), not just in build lists.
4. Run test_50_full_studio_e2e again on a fresh server (it stopped 8787 around test 54 earlier; cause unknown).
5. The house/store rebuilt by the AI pass QA, but nobody has checked that their interiors are still walkable in the game.

---

Welcome! This handoff summarizes the current architecture, verified state, recent upgrades, and highest-leverage next improvements for **CodeForge Studio Pro** (the primary product) and **DEADLINE v13** (its solo 3D FPS testbed game used to battle-test every asset, rig, animation, texture, skybox, and audio feature).

---

## 1. Live Services & Workspace Paths
- **CodeForge Studio Pro (Primary App):** `D:\asset generator` — FastAPI + Vanilla JS/Three.js UI running at `http://127.0.0.1:8787` (`python server.py`).
- **DEADLINE v13 (Testbed Game):** `C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen` — Three.js 0.170 solo 3D Roguelite Zombie FPS running at `http://127.0.0.1:8899` (`python -m http.server 8899 --bind 127.0.0.1`).
- **Local AI Backend:** `llama-server` serving **`bonsai-27b`** (multimodal Vision, `32768` ctx, `--parallel 1` on RTX 3060 Ti 8GB VRAM) at `http://127.0.0.1:8081`.
- **3D Engine:** Headless **Blender 5.2** (Cycles 3-Map PBR Baking + glTF 2.0 export).
- **Important Windows Gotcha:** Localhost Python HTTP calls MUST bypass the system proxy (`urllib.request.build_opener(urllib.request.ProxyHandler({}))`) because Windows sets `HTTP_PROXY=http://127.0.0.1:60141`.

---

## 2. What Has Been Built & Verified
### CodeForge Studio Pro (`D:\asset generator`)
- **Core Backend:** `server.py` (FastAPI), `generators/local_ai.py`, `generators/pipeline.py`, `generators/ps2_blender.py`, `generators/rig_3d.py`, `generators/humanoid_anims.py`.
- **AI Speed, Memory & Live Telemetry:**
  - `generators/ai_memory.py`: Slot-0 FIFO queue lock (`acquire_slot0`) for `--parallel 1` safety, few-shot self-training memory (`skills/learned_wins.json`), and 2D Pillow codegen auto-repair (`repair_2d_ai_code`).
  - `generators/ai_copilot.py`: Live SSE token streaming (`POST /api/ai/chat/stream`) + real-time Slot 0 telemetry (`GET /api/ai/slot` returning `processed_tokens`, `prompt_tokens`, `cached_tokens`, `decoded_tokens`, `queue_depth`, and `copilot.stage`) driving `#copilot-progress` in `web/index.html` & `web/js/app.js`.
  - Skill injection is hard-capped to `1,800` chars for `127.0.0.1` models so prefill stays fast (~1.1k–1.8k tokens) instead of saturating 8GB VRAM.
- **New Creators & Studio Pro v11–v13 Tools (`generators/studio_pro_v11.py`, `web/js/studio_pro_v11.js`, `web/js/scene_composer.js`):**
  - **🌌 360° Skybox Creator (`generators/skybox_gen.py`, `POST /api/skybox/generate`):** Seamless `2048×1024` equirectangular panoramas via periodic 3D unit-sphere fBm clouds + `bonsai-27b` JSON Art Director (**Attempt 1 verified**).
  - **🧱 2016 HD 4-Map PBR Texture Creator (`generators/pbr_texture_gen.py`, `POST /api/texture/pbr`):** Seamless `1024×1024`/`2048×2048` Albedo + Sobel Tangent Normal + Roughness + AO maps with per-brick color hashing & wet puddles + `bonsai-27b` JSON Material Director (**3-for-3 Attempt 1 verified**).
  - **🎧 48 kHz 16-bit Stereo HD Audio Mastering (`POST /api/audio/master-hd`):** Resamples to 48 kHz, soft-clip warmth, micro-Haas stereo widening, `-1.0 dBFS` normalization, anti-click fades.
  - **Articulated 3D Builders & PS3 Physics (`ps2_blender.py`, `physics_ps3.py`):** Separate child nodes (`MainRotor`/`TailRotor` on `helicopter`, `Wheel_FL/FR/RL/RR` on vehicles/`swat_van`), `flamethrower`, `scar`, `vector`, `supply_drop`, `generator`, `stagger_heavy` 8-clip zombie pack, `POST /api/animate/full-pack` (zombie 7-pack, weapon 4-pack, soldier 6-pack, quadruped 5-pack, vehicle pack), `anim_state_machine.json`, 2×2 multiview contact sheet, weapon alignment validator, Push-to-Game (`POST /api/export/push`), portable project backup `.zip`, interactive **🗺 Level Map** Scene Composer, and **🩺 Diagnostics** (`6/6 PASS` in `78ms`).
- **AI Training Docs (Keep Updated!):** `D:\asset generator\how to for ai.md` and `D:\asset generator\skills\*.md`.

### DEADLINE v13 Testbed (`C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen`)
- **Verified Live in Chromium:** `65/65` assets loaded (`12/12` 4-Map HD PBR maps, `skybox360: true`, `physicsProfiles: true`), `25/25` WAV SFX mastered to 48 kHz Stereo, `8/8` weapons (`[1]` Pistol, `[2]` Shotgun, `[3]` M4A1, `[4]` Knife, `[5]` .50 Cal Sniper, `[6]` M2 Flamethrower, `[7]` SCAR-H, `[8]` KRISS Vector .45 with weapon-anchored laser sight), `0` collision overlaps across `82` solid obstacles, `0` gameplay errors.
- **Rendering & Physics:** Selective HDR `UnrealBloomPass` (`threshold: 0.96, strength: 0.26`), `ACESFilmicToneMapping`, `2048×2048` `PCFSoftShadowMap`, `bonsai-27b` 360° skybox + PMREM reflections, 16× anisotropic 4-Map HD PBR wet asphalt/concrete/brick, `LineSegments` rain streaks, streetlight-bulb volumetric cones, multi-body rigid-body physics crates + explosive shockwaves + zombie death ragdoll knockback, spinning helicopter rotors + auto-extraction Victory Screen.

---

## 3. High-Leverage Opportunities for Claude Opus to Review & Improve Next
1. **Weapon / 3D Asset Texture Contrast Under HDR Bloom:** Notice in `verify_deadline_hd_pbr.png` that the `[7] SCAR-H` and `[8] Vector` viewmodels look slightly bright/white under the close `RoomEnvironment` / PMREM + flashlight specular. Tuning `envMapIntensity` on viewmodel materials (or darkening the base albedo / adding richer brushed gunmetal & dark carbon-fiber PBR maps in `ps2_blender.py`) will make FPS weapons look dramatically sharper and more metallic.
2. **Real Blender Mesh Decimation for Quality Tiers (`ps1`/`ps2`/`ps3`/`mobile`):** Currently `export/game-pack` physically downscales PNG textures per tier, while mesh decimation is metadata-only. Adding a fast headless Blender `DECIMATE` pass (or `trimesh` quadric simplification) per tier would complete true LOD mesh budgets.
3. **Interactive 3D Viewport Animation Scrubber & Bone Axis Overlay:** `web/js/viewport3d.js` supports clip switching and blend cycling; adding a live timeline scrubber slider (`0%..100%`) + playback speed (`0.25x..2x`) directly wired to `THREE.AnimationMixer` would make inspecting bone deformations effortless.
4. **2D AI Codegen (`mode="2d"`, `engine="tiel"`) Prompt Refinement:** Audio DSP (`ai-dsp-audio`), Skybox (`ai-skybox-director`), and HD PBR (`ai-pbr-director`) all hit **Attempt 1** reliably on `bonsai-27b`, whereas freeform 2D Pillow sprite codegen still occasionally falls back to procedural after 3 attempts. Converting 2D icon/sprite generation to a structured JSON vector-layer spec (like Skybox & HD PBR!) or tightening the Pillow sandbox template would push 2D AI to ~95%+ Attempt 1 reliability too.
5. **Codebase Hygiene & Automated Pytest Suite:** `server.py` (`~1,600` lines) and `ps2_blender.py` (`~1,750` lines) have grown organically across v1–v13. Adding a `tests/test_api_smoke.py` pytest suite and optionally splitting `server.py` into FastAPI `APIRouter` modules (`routes/ai.py`, `routes/export.py`, `routes/creators.py`) would make future iteration even cleaner.
6. **True Ragdoll Limb Physics & Destructible Cover in DEADLINE:** `physics_profiles.json` already exports per-limb ragdoll joint limits; wiring Rapier3D or cannon-es (or multi-bone ragdoll flop) + destructible wooden doors/windows in DEADLINE would push the physics testbed even further.

Good luck, Claude — everything is running cleanly on `:8787` and `:8899` with `0` console errors!
