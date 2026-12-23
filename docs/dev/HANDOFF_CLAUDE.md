# Handoff to Claude — CodeForge Studio Pro + Unified Native Engine (from Gemini 4 Neon, 2026-12-07)

Read this first, then `how to for ai.md` and `skills/unified_engine.md`. Everything below is committed on `master` in `D:\asset generator` (latest commit: `042471c`, picking up directly after Claude's `94a214e` handoff in `HANDOFF_NEON.md`).

---

## 0. Latest Session Summary (2026-12-07, commits `7147260` → `042471c`)
Picked up right where Claude left off in `HANDOFF_NEON.md` (after Step 6b) and completed **all remaining DEADLINE port steps (6c → 12)** with **`bonsai-27b`** writing all game Lua code via `tools/copilot_cli.py`, PLUS full audit/testing/AI workflow training AND major Rust/Bevy engine audio, performance & graphics upgrades:

1. **Completed 1:1 Native DEADLINE Port (All Game Code Written by `bonsai-27b`):**
   - Workspace: `D:\asset generator\workspaces\deadline_native_port\scripts\`
   - Exported playable release build (**191 files**): `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` (`PLAY_DEADLINE.bat` launches `codeforge_engine.exe --scene scenes\deadline.json`).
   - **Step 6c (`enemies.lua`, `shooting.lua`, `main.lua`):** `EN.damage`, Riot SWAT armor mitigation (`0.55x` body / headshot pierce), Boss `<50%` HP enrage + roar, Boomer chain explosions, headshot multipliers (`2.2x` sniper / `1.85x` others), death clip + 2.2s corpse cleanup, knife knockback & flamethrower burn cone hits.
   - **Step 7 (`progression.lua`):** XP/level-up scaling (`+15 Max HP`, `+12% DMG`, `+1 Grenade`, `level_up.wav`), kill-streak combo banners, spinning/bobbing `medkit.glb` & `ammo_box.glb` pickups, and 3-card Wave-Clear Roguelite Upgrade overlay.
   - **Step 8 (`hud.lua`):** Full bottom/top anchored glass HUD (crosshair, red hitmarker, `HEADSHOT CRIT!`, `RELOADING...`, red damage vignette, sniper scope, Boss HP bar, Wave/Zombies, Score/Upgrades, XP/HP bars, 9-weapon icon hotbar + Ammo/Gear) with `dirty(k, v)` caching to avoid redundant per-frame `cf.ui_*` calls.
   - **Step 9 (`effects.lua`, `props.lua`):** 900-streak night rainstorm + lightning, `[F]` tactical flashlight, pulsing beacons & alternating police red/blue flashers, `[G]` frag grenades, `[Q]` Molotov fire pools, barrel chain explosions, Kriss Vector green laser sight, brighter streetlight cones (`opacity = 0.14`), and particle burst cap (14 spheres).
   - **Step 10 (`extras.lua`):** `[T]` automated sentry turrets with tracers & auto-targeting, `[E]` floodlight power generator, SWAT van, 6 Rapier3D dynamic physics crates, Wave 2+ parachute supply drops, Wave 3+ hovering Extraction Chopper LZ (`[E]` / 3s hold victory).
   - **Step 11 (`menus.lua`, `zombie_ai.lua`, `main.lua`):** Start Screen (`PLAY DEADLINE`), `[Escape]` Pause/Resume, `YOU DIED`, `EXTRACTED! VICTORY!`, and full `reset_game`.
   - **Step 12 (`weapons.lua`, `shooting.lua`):** Fixed Desert Eagle clip names (`"equip"` / `"fire"` instead of `"draw"` / `"shoot"`).

2. **Major Rust/Bevy Engine Fixes & Graphics/Performance Upgrades (`7147260`, `6588d1a`, `042471c`):**
   - **WAV Audio Fixed (`engine/Cargo.toml`):** Added `features = ["wav"]` (`hound v3.5.1`) to `bevy` — Bevy's default features only enabled `.ogg`, silently dropping all `.wav` SFX! Verified `"audio_cached": 3, "audio_loaded": 3` live.
   - **`#RRGGBBAA` 8-Digit Hex UI Colors Fixed (`engine/src/lua_runtime.rs`):** 8-digit hex strings like `"#0a0e16d0"` previously shifted the alpha byte into the blue channel, turning dark translucent panels bright blue. Now parsed properly as RGBA.
   - **1-Draw-Call Batched Rain (`engine/src/world.rs`):** Replaced 900 individual alpha-blended `RainDrop` entities (900 draw calls + 900 `update_hitboxes` scans/frame!) with **1 single batched dynamic `Mesh`** (1 draw call) and excluded `Without<RainDrop>, Without<Particle>` from `update_hitboxes`.
   - **GPU Particle & Audio Caching (`engine/src/world.rs`):** Added `ParticleCache` (shared low-poly `uv(8, 6)` unit sphere = 8× fewer tris + shared unit box/cylinder + `NotShadowCaster, NotShadowReceiver`) and `SoundCache` (`HashMap<String, Handle<AudioSource>>`).
   - **Graphics Quality (`engine/src/main.rs`, `engine/src/world.rs`):** `Msaa::Off` + post-process `Fxaa::default()`, **8× Anisotropic Filtering (`anisotropy_clamp: 8`)** on repeated PBR textures, and `DirectionalLightShadowMap { size: 2048 }`.
   - **Release Build & Live GPU Benchmark (`engine/src/main.rs`):** Built `engine/target/release/codeforge_engine.exe` (`opt-level = 3`, 0 errors/warnings; `engine_bridge.py` auto-prefers release) and added `--bench-fps <secs>` CLI telemetry.
   - **Important VRAM Note (`nvidia-smi`):** On this 8 GB RTX 3060 Ti, when `llama-server` (Bonsai 27B) is running it holds `7,762 MiB / 8,192 MiB` (95% VRAM), leaving only `430 MiB` free for Vulkan/Bevy and causing WDDM PCIe paging (~10 FPS in DEADLINE, ~34.5 FPS in tiny sandbox). Closing `llama-server` before playing frees 7.5+ GB VRAM for full native framerate!

3. **Full CodeForge Audit, Test Pass, GUI Audit & Local AI Training:**
   - **Dependency Audit:** 0 Python syntax errors across repo; all 7 `requirements.txt` packages installed; `trimesh` has optional fallback.
   - **Full Test Pass:** **11 / 11 core test suites passed** (`test_codeforge_engine` 9/9 in 0.93s, `test_copilot_actions` 17/17, `test_deagle_and_online_ref`, `test_level_audit`, `test_level_studio`, `test_local_ai`, `test_map_copilot`, `test_qa_retry`, `test_generator`, `test_phase_a`, `test_universal_anim_physics`) with zero repo pollution.
   - **GUI Audit:** `web/index.html` has 0 duplicate IDs and 0 redundant visible controls.
   - **AI Training:** Updated `how to for ai.md`, `skills/unified_engine.md`, and `skills/copilot_lessons.md` with complete end-to-end game workflow, Lua 5.5 gotchas (no `math.hypot`, no `math.atan2`), `#RRGGBBAA`, clip names, and 60+ FPS performance & WAV audio rules.

4. **Known Small Items Left for Claude (Optional Next Polish):**
   - `engine/assets/audio/` is still untracked (left alone on purpose; do not commit game audio assets).
   - `default_scene.json`'s custom WGSL shader (`engine/assets/shaders/codeforge_custom.wgsl`) logged a raw WGSL `#import` parse error in Bevy 0.20 during `--bench-fps` on `default_scene.json` (worth checking if user uses custom WGSL shaders in scenes).
   - Optional future upgrades: VRAM-aware texture/shadow-map quality toggle in `scene.json` (so games stay fast even with an 8 GB LLM loaded alongside!), `F3` live FPS HUD toggle in `main.rs`, WASM web export target, and real hands-on playtest with `llama-server` closed!

---

## 1. Earlier Completed & Committed (`master` commits `f0da44c` → `496c908`)

1. **Desert Eagle `.50 AE` + DEADLINE Integration + Copilot Reference Photo Upload (`f0da44c`)**
   - Verified Desert Eagle asset `20261206_210943_desert_eagle_ae_pistol_5108` and integrated `[9] .50AE` into original DEADLINE (`C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen`) with all 14 clips, event-timed reload WAVs, `icon_deagle.png`, and `envMapIntensity` cap (`0.55`).
   - Built **Copilot Reference Photo Upload** (`generators/ai_copilot.py`, `server.py`, `web/index.html`, `web/js/app.js`): base64 save under `output/_references/`, multimodal `image_url` build spec injection, attach button **📷**, Ctrl+V paste, drag-drop, thumbnails.
   - Added `online_references` toggle (`#ai-online-ref-in`) in AI Settings modal; cleaned 9 miss-cache files in `skills/references/`; updated `skills/rigging.md`, `skills/animation.md`, `skills/audio.md`.

2. **Full Debug Sweep + Upgrades (`f7b43e7`, `8b7a67b`)**
   - Fixed `/api/project/backup` timeout (`ZIP_STORED` for pre-compressed media + added `levels/*.json`).
   - Fixed Map Maker / exported game Three.js warning (`Texture marked for update but no image data found`) in `web/js/engine/cf_runtime.js` & `cf_map.js` (synced to DEADLINE).
   - Upgraded gunshot / `.50 AE` sub-bass chest thump in `generators/audio_sfx.py`.
   - Upgraded `vision_critique_and_refine` to send both rendered preview AND uploaded reference photo side-by-side.
   - Built **In-Studio Superseded Build Archiver (`🗄️`)** (`GET /api/library/superseded`, `POST /api/library/archive` — moves safely to `output/_archive/`, never flags favorites).
   - Built **3D Viewport Reference-Photo Onion-Skin Overlay (`🖼️ Ref Overlay`)** with opacity slider, horizontal flip, and auto-sync from Copilot uploaded photos.

3. **CodeForge Unified Native Engine — Rust + Bevy 0.20 + Rapier3D 0.37 + Lua 5.5 + WGSL (`d752379`, `565f619`, `aa65b00`)**
   - Native Rust crate in `D:\asset generator\engine\`:
     - **Rust `1.100.1` + Bevy `0.20.1`** (`WorldAssetRoot` glTF/GLB loader, PBR, Point/Spot/Directional lights, shadows, `DistanceFog`, `AudioPlayer` spatial 3D audio, 2D sprites).
     - **Rapier3D `0.36.1` (`bevy_rapier3d 0.37.0`)**: `static`/`dynamic`/`kinematic` bodies, `friction`, `restitution`, `gravity_scale`, `Sensor` triggers, `CollisionEvent` -> Lua `on_collision`, **`Collider::heightfield`** for multilayer terrain, and **`ImpulseJoint`** (`Fixed`, `Revolute`, `Spherical`, `Prismatic`) for ragdolls & mechanisms.
     - **Lua `5.5.1` (`mlua 0.12.3` vendored)**: hot-reloading gameplay scripts (`scripts/*.lua`) + `--validate-lua` CLI.
     - **WGSL (`wgpu 30.0.2` + `naga 31.0.1`)**: custom Bevy `CodeForgeMaterial` + offline `--validate-wgsl` CLI + `--headless-test` CLI.
     - Note on Windows Cargo behind proxy: always pass `$env:CARGO_HTTP_CAINFO = $env:SSL_CERT_FILE; $env:CARGO_HTTP_CHECK_REVOKE = "false"` (already handled automatically in `generators/engine_bridge.py`).
   - **Full-Screen Fyrox-Style 3D Scene Editor (`/engine-editor`)** (`web/engine_editor.html`, `web/js/engine_editor_3d.js`):
     - Three.js 0.170 + `OrbitControls` + `TransformControls` (Move/Rotate/Scale/World-Local/Grid Snap/Undo/Redo/Dup/Del/Focus), 3D raycast picking, nested Scene Graph, Reusable Prefabs, Rapier3D Collider Wireframes, NavMesh Waypoints, **Multilayer Terrain Sculptor** (Rolling Hills / Raise / Lower / Smooth), **Visual ABSM Animation Graph**, **Articulated Ragdoll Spawner**, Lighting Presets (`Noon`/`Sunset`/`Cyber`/`Horror`), 3D Asset Browser, Lua 5.5 Lab, WGSL Lab, **Engine Binary Auto-Updater** (`GET /api/engine/updates`, `POST /api/engine/update`), and **One-Click Standalone Game Export** (`POST /api/engine/export-game`).

4. **Isolated Multi-Workspaces & Studio GUI Cleanup (`565f619`, `4499add`, `aa65b00`, `016e3a0`)**
   - `generators/workspaces.py` + `/api/workspaces/*`: each workspace has completely isolated `workspaces/<id>/{assets,scenes,scripts,shaders,prefabs,levels}/` folders; `Default Studio` keeps original `output/`, `levels/`, `engine/` intact.
   - Removed redundant header `#project-select` dropdown; single clean sidebar Workspace Bar (`[Dropdown] + - ✏`), one-click `🗑` delete button on every sidebar asset card, and decluttered header (`🛠 Tools ▾` dropdown).
   - Fixed round-trip workspace switching (`_INITIAL_OUTPUT_DIR` / `_INITIAL_LEVELS_DIR`) and `Cache-Control: no-store` on `/`, `/levels`, `/engine-editor`, `/static/`.

5. **AI Copilot Full-Engine Control, Training & 14/14 Stress Tests (`496c908`)**
   - Added 10 new Copilot `<studio_action>` commands (`create_workspace`, `switch_workspace`, `engine_add_entity`, `engine_spawn_asset`, `engine_generate_terrain`, `engine_spawn_ragdoll`, `engine_write_lua`, `engine_write_wgsl`, `engine_import_map`, `engine_export_game`) + aliases.
   - Created `skills/unified_engine.md` and wired it into `ai_copilot.py`, `engine_bridge.py`, `how to for ai.md`, and `skills/copilot_lessons.md`.
   - **14 / 14 test suites passed**, including `tests/test_copilot_engine_stress.py` (9-step end-to-end game-build chain + live Bonsai 27B `<studio_action>` verification).

---

## 2. Completed Live Local-AI Port of DEADLINE to the Unified Native Engine
- **Source DEADLINE:** `C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen`
- **Exported Playable Native Port:** `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` (`PLAY_DEADLINE.bat` + `codeforge_engine.exe` + `scenes/default_scene.json` + `scripts/deadline_game.lua` + `assets/shaders/deadline_apocalypse.wgsl` + 54 `.glb` models + 30 `.wav` SFX).
- **Workspace Created by Local AI:** `D:\asset generator\workspaces\deadline_native_port\` (`scenes/default_scene.json` with 21 entities: bunker, watchtower, gas station, police car, ambulance, SWAT van, streetlights, crates, barrels, `lamp_north`, `ammo_zone` sensor, `ragdoll_5` with 4 Rapier3D joints).

### Engine, Copilot & Skill Upgrades Ironed Out During the Stress Test
1. **`engine/src/lua_runtime.rs` & `engine/src/main.rs` (compiled cleanly with `0 errors, 0 warnings`):**
   - Added full FPS Lua 5.5 APIs: `cf.set_hud(text)`, `cf.spawn_glb(name, glb, x, y, z, scale, physics)`, `cf.despawn(name)`, `cf.play_sound(wav, vol)`, `cf.set_weapon_model(glb)`, `cf.weapon_kick(amount)`, `cf.get_camera()`, `cf.get_crosshair_hit()` (real Rapier3D `cast_ray` every frame), `cf.is_key_just_pressed(k)`, keys `"1"-"9"`, `"R"`, `"Shift"`, `"MouseLeft"`, `"MouseRight"`, centered FPS crosshair (`+`), and camera-child `WeaponViewmodel` with recoil recovery.
   - Fixed standalone portability: `engine_root` resolves dynamically from `current_dir()` / `current_exe().parent()` instead of compile-time `CARGO_MANIFEST_DIR`.
2. **`generators/workspaces.py`:** `_seed_workspace_starters` writes portable relative `"lua_scripts": ["scripts/game_rules.lua"]`.
3. **`generators/ai_copilot.py`:** `engine_write_lua` and `engine_write_wgsl` accept `prompt` (invoking dedicated fenced Lua/WGSL generators instead of forcing 100 lines of JSON-escaped code).
4. **`generators/engine_bridge.py`:** Added `dest_dir` param to `export_standalone_game()`, bumped `ai_generate_lua`/`ai_generate_wgsl` timeouts to `240.0s`, added `_repair_wgsl_rust_if()` (auto-converts Rust-style `let x = if c { a } else { b };` → WGSL `let x = select(b, a, c);`), and added explicit `local x, y, z = cf.get_position(ent)` multi-return rule.
5. **`skills/unified_engine.md` & `skills/copilot_lessons.md`:** Taught the local AI all new FPS `cf.*` APIs, `prompt`-mode Lua/WGSL actions, WGSL `select()` rule, and `cf.get_position()` multi-return rule.

### Verification Results (All Passing)
- `codeforge_engine.exe --validate-lua deadline_game.lua` → `{"ok": true}` (129 lines, 9 weapons, wave survival, reload, HUD).
- `codeforge_engine.exe --validate-wgsl deadline_apocalypse.wgsl` → `{"ok": true, "entry_points": 1}`.
- Standalone headless run inside `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` → **0 Lua runtime errors**, 21 entities loaded, Rapier3D gravity stepped (`4.0 -> 3.606`), `wgsl_entry_points: 1`.
- `tests/test_codeforge_engine.py`: **9 / 9 passed**; `tests/test_copilot_actions.py`: **17 / 17 passed**.

---

## 3. Planned Next Upgrades (After DEADLINE Native Port)
- **GlTF Skinned Animation Playback Control from Lua 5.5** (`cf.play_anim(entity, clip_name, loop)` on spawned `.glb` zombies & weapon viewmodels so Bevy `AnimationPlayer` plays reload/fire/walk/attack clips directly from Lua!).
- **Rapier3D Character Controller for Player** (real capsule collision + jumping + slopes/stairs so the player collides with bunker walls, vehicles, and sculpted terrain instead of free-fly camera).
- **WASM Web Export Target** (`wasm32-unknown-unknown` is already installed via `rustup`!) alongside Windows `.exe` export in `export_standalone_game`.
- **Playtest & Polish** the native DEADLINE port with the user!
