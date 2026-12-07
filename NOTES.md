# CodeForge Studio Pro — Session Notes & Verified Capabilities

**Updated:** 2026-12-05  
**Live Server:** `http://127.0.0.1:8787`  
**Local AI:** `bonsai-27b` (`http://127.0.0.1:8081`, multimodal Vision) + Headless **Blender 5.2** (Cycles 3-Map PBR Baking)

## Major Features Built & Verified
1. **Interactive Blender-Style 3D Sculpt, Model & Surface Paint Studio** (`web/js/edit3d_studio.js`, `generators/advanced_edit.py`):
   - `TransformControls` (G/R/S + Grid Snap), 6 sculpt brushes (`Clay`, `Grab`, `Carve`, `Smooth`, `Pinch`, `Flat`) + Mirror X, 3D Vertex Paint, `RoomEnvironment` + 4-point lighting, auto-subdivision on low-poly meshes, world-transform baking on export.
   - 1-Click **Game Base Meshes** (`soldier`, `zombie`, `pistol`, `rifle`), **`🎨 Bake PBR Atlas`** (`POST /api/edit/3d/bake-pbr`), and **`🔒 Rigid Bone Lock`** (`__bone_<name>` rigid single-bone weighting in `generators/rig_3d.py`).
2. **2D Multi-Layer Rigid Animation + AI `out_layers` Auto-Gen** (`generators/rig_2d.py`, `generators/pipeline.py`, `web/js/advanced_edit.js`):
   - Per-layer PNG saving (`layer_paint_*.png` + `_paint_layers.json`) with roles (`body`, `weapon`, `slide`, `muzzle_flash`, `head`), 1-click `💥 FX` muzzle flash, live shape rubber-band preview, and automatic `out_layers` support in `_execute_asset_code()`.
3. **1-Click `📦 Export Game Pack`** (`POST /api/export/game-pack`):
   - Bundles models, animated GLBs, PBR maps, 2D sprite sheets, WAV SFX, and `game_manifest.json` into any destination game folder.
4. **PS2/PS3 Blender Pipeline Upgrades** (`generators/ps2_blender.py`, `generators/prompt_parser.py`):
   - Held weapons auto-mount into `SOCKETS["hand_r"]` cleanly.
   - Characters (`soldier`, `zombie`, `quadruped`, `robot`) match before weapon keywords in `prompt_parser.py`.
   - Shotguns use dual rear ghost-ring iron sights + glowing green tritium front bead + downward-sloped stock comb (never sniper scopes).
   - `"fps viewmodel with hands"` auto-attaches tactical sleeved forearms + gloved hands (`build_ps2_fps_hands`).
   - `build_ps2_prop(kind="barrel"|"crate"|"ammo_box")` exposed to AI Blender scripts.
   - CPU Cycles baking enforced automatically when GPU VRAM ≥ 85% so local LLM never OOMs.
5. **Stability & Latency Hardening** (`server.py`, `generators/pipeline.py`, `web/index.html`):
   - Added fast non-blocking `GET /api/health` (`~0.11s`) and background AI priming on `GET /api/ai/status` (`~0.09s`, down from 10–75s timeouts).
   - Wrapped `generate_audio_code_with_ai()` and `generate_asset_code_with_tiel()` in timeout-safe fallback blocks so `/api/generate` never HTTP-500s if the local LLM stalls.
   - Added inline SVG favicon (zero console errors).
6. **v3 Local AI & Weapon/Prop Refinements (`ps2_blender.py`, `local_ai.py`, `server.py`):**
   - Removed automatic 12,000-token `prime_ai_model()` startup call from `/api/ai/status` so `llama-server` Slot 0 is never jammed on boot.
   - Hard-capped local `127.0.0.1` skill injection to `1,800` chars (~1,100–1,500 tokens total instead of 5,412) + bumped default `chat_completion` timeout to `115s` (verified `hound` 3D Attempt 1, `hound_snarl.wav` Attempt 1 in `68.2s`, `pickup.wav` Attempt 1 in `68.9s`).
   - Built dedicated **M4A1 Tactical Carbine** (`build_ps2_weapon("rifle")` with curved STANAG mag, angled pistol grip, quad-rail handguard, open reflex red-dot optic on `X=0`), fixed flush left FPS forearm (`FPS_ForearmL` + `FPS_WristL` + `FPS_PalmL`), and added `medkit` & `ammo_box` to `build_ps2_prop()`.
   - Taught `SYSTEM_BLENDER_CODE` + `skills/3d_models.md` not to duplicate eyes on `build_ps2_quadruped("hound")` and taught `SYSTEM_2D_SPRITE_CODE` the fast `studio_sprite()` / `Painter()` path.
7. **v4 Quarantine Zone Architecture, Melee & Grenade Upgrades (`ps2_blender.py`, `skills/3d_models.md`):**
   - Fixed `build_ps2_building(kind="watchtower")` (previously emitted a bunker) to build a tall 4-legged steel guard tower with elevated cabin and glowing red beacon (`1,254` tris).
   - Added `kind="grenade"` (olive M67 frag grenade + brass fuse + spoon + glowing red LED) to `build_ps2_prop()`.
   - Added automatic gloved FPS right hand to `build_ps2_melee(kind="knife")` when `"fps viewmodel with hands"` is in the prompt.
   - Verified `bonsai-27b` 2-for-2 Attempt 1 on v4 SFX (`knife_slash.wav` in `78.6s`, `grenade_pin.wav` in `96.3s`) after raising `chat_completion` default timeout to `115s`.
8. **v5 & v6 Auto-Colliders, 5-Clip Zombies, 4-Clip Detailed Weapons & AI Animation Guard (`server.py`, `rig_3d.py`, `local_ai.py`, `skills/animation.md`):**
   - Added automatic 3D AABB `bounds_size` & `collision_radius` computation into `POST /api/export/game-pack` (`game_manifest.json`) so exported buildings/props ship with exact solid colliders.
   - Added `build_detailed_weapon_clips(weapon_kind)` in `rig_3d.py` packing 4 weapon-specific mechanical animations (`idle` figure-8 sway, `draw` equip, `shoot` with pistol slide blowback / shotgun 2-beat pump rack / rifle bolt carrier / sniper 4-stage bolt lift-pull-push-lock, and multi-stage `reload`).
   - Packed full 5-clip 36-bone zombie packs (`idle`, `walk`, `attack`, `hit_react`, `death`) into all 3 zombie archetypes (`zombie`, `boss`, `spitter`).
   - Compacted `anim_skill` injection for local `127.0.0.1` models in `generate_animation_with_tiel()` and added an automatic zombie bind-pose arm clamp guard (`rx < -25°` on zombie walk/idle clamped to `-14°..0°`).
   - Verified `bonsai-27b` **6-for-6 Attempt 1** on Audio DSP SFX (`hound_snarl`, `pickup`, `knife_slash`, `grenade_pin`, `sniper` in `80.7s`, `acid_spit` in `79.8s`).
9. **v7 Living City World Builders & Explorable Hollow Interiors (`ps2_blender.py`, `local_ai.py`, `skills/3d_models.md`):**
   - Added hollow **Explorable Buildings** (`build_ps2_building(kind="store"|"house")`) with wide 2.2m open front & back walk-through doorways, interior wooden floor, glowing ceiling lamp, and shopfront sign.
   - Added **Police Cruiser** (`build_ps2_vehicle(kind="police")` with red/blue lightbar) + **5 Everyday City Props** (`streetlight`, `dumpster`, `hydrant`, `barrier`, `bench`) to `build_ps2_prop()`.
   - Verified `bonsai-27b` **7-for-7 Attempt 1** on Audio DSP SFX (`level_up.wav` in `52.8s`).
10. **v8 Multi-Block City District, 7-Clip Zombie Animations & 3 New Zombie Varieties (`ps2_blender.py`, `humanoid_anims.py`, `local_ai.py`, `skills/*.md`):**
    - Added `build_ps2_building(kind="gas_station")` (walk-through canopy + fuel pumps), `build_ps2_vehicle(kind="ambulance")` (white/red emergency medical van), and `build_ps2_prop(kind="traffic_light")` (tri-color intersection signal).
    - Added `roar` animation clip to `humanoid_anims.py` and packed full **7-clip 36-bone zombie packs** (`idle`, `walk`, `sprint`, `attack`, `hit_react`, `death`, `roar`) into all 6 humanoid zombie archetypes (`zombie`, `boss`, `spitter`, `riot_zombie`, `runner_zombie`, `boomer_zombie`).
    - Verified `bonsai-27b` **8-for-8 Attempt 1** on Audio DSP SFX (`boomer_pop.wav` in `87.0s`).
11. **All 5 Studio Pro Platform Upgrades (`server.py`, `web/index.html`, `web/js/scene_composer.js`):**
    1. **Live Slot-Busy Guard (`GET /api/ai/slot` + `#slot-pill`):** Non-blocking live status of `llama-server` Slot 0 (`Slot: Ready` / `AI Busy`).
    2. **1-Click Full Animation Pack (`POST /api/animate/pack` + `#anim-pack-type`):** Exports `weapon_4pack`, `zombie_7pack`, or `soldier_6pack` into one `_animated.glb` from the UI.
    3. **Optional Vision Auto-Inspect Loop (`auto_vision_fix` on `POST /api/generate`):** Feeds rendered `_preview.png` back to multimodal `bonsai-27b` for automatic self-critique & refinement.
    4. **Quality / LOD Tier Presets (`quality_tier`: `ps1`/`ps2`/`ps3`/`mobile` + `generate_lods` on `POST /api/export/game-pack`):** Exports tier texture/tri budgets & LOD ratios into `game_manifest.json`.
    5. **Interactive Scene / Level Composer (`🗺 Level Map` + `/api/scene/save`, `/api/scene/list`, `/api/scene/export`):** Top-down tactical city map builder that exports engine-ready `level.json` (verified live inside DEADLINE v9!).
    - Verified `bonsai-27b` **9-for-9 Attempt 1** on Audio DSP SFX (`molotov_burn.wav` in `70.8s`).
12. **v10 Extraction Helicopter, Deployable Sentry Turret & Allied AI Squadmate (`ps2_blender.py`, `local_ai.py`, `skills/3d_models.md`):**
    - Added `build_ps2_prop(kind="turret")` (tripod automated twin-barrel sentry turret with cyan targeting sensor, `762` tris) and `build_ps2_vehicle(kind="helicopter")` (military UH-60/Huey extraction chopper with 4-blade main rotor, tail rotor, skids & red/green nav beacons, `1,294` tris).
    - Verified `bonsai-27b` **11-for-11 Attempt 1** on Audio DSP SFX (`turret_fire.wav` in `67.0s`, `chopper_rotor.wav` in `98.4s`).

## Skills Updated for Any Local AI
- `skills/3d_models.md`
- `skills/2d_sprites.md`
- `skills/animation.md`
- `skills/rigging.md`
- `how to for ai.md`

## 2026-12-06 — CodeForge Studio Pro v11–v13 (All 20 Upgrades + PS3/2016 Pipeline + Skybox & HD PBR Creators)
- **Live Copilot Telemetry & SSE Streaming:** Real-time `llama-server` Slot 0 metrics (`processed_tokens`, `prompt_tokens`, `cached_tokens`, `decoded_tokens`, `queue_depth`) + `POST /api/ai/chat/stream` live token streaming + live `#copilot-progress` bar.
- **All 20 Studio Pro Upgrades Verified (12/12 API PASS, Diagnostics 6/6 PASS in 78ms, 0 console errors):**
  - `generators/ai_memory.py` (#1 2D codegen auto-repair, #2 `skills/learned_wins.json` few-shot memory, #4 `acquire_slot0` FIFO queue).
  - `generators/studio_pro_v11.py` & `web/js/studio_pro_v11.js` (#7 2×2 multiview, #8 tier texture downscaling, #9/#11 blend test & `anim_state_machine.json`, #10 weapon alignment validator, #12 quadruped 5-pack & vehicle pack, #13 audio trim/norm + 48kHz stereo HD mastering, #14 2D sprite polish, #15 smart filters & broken asset cleaner, #16 side-by-side compare modal, #17 Scene Composer trigger/spawn markers, #18 Push-to-Game, #19 portable project backup `.zip`, #20 live Diagnostics modal).
- **PS3 & 2016 AAA 3D Builders & Physics (`ps2_blender.py`, `humanoid_anims.py`, `physics_ps3.py`):**
  - Clearcoat + Specular IOR PBR shaders, articulated child nodes (`MainRotor`/`TailRotor` on `helicopter`, `Wheel_FL/FR/RL/RR` on vehicles/`swat_van`), `flamethrower`, `scar`, `vector`, `supply_drop`, `generator`, `stagger_heavy` 8-clip zombie pack, and `physics_profiles.json`.
- **New 360° Skybox Creator (`generators/skybox_gen.py`, 🌌 Skybox):** Seamless `2048×1024` equirectangular panoramas directed by `bonsai-27b` (`ai-skybox-director`, Attempt 1).
- **New 2016 HD 4-Map PBR Texture Creator (`generators/pbr_texture_gen.py`, 🧱 HD Texture):** Seamless `1024×1024` / `2048×2048` Albedo + Normal + Roughness + AO sets directed by `bonsai-27b` (3-for-3 Attempt 1: `hd_asphalt`, `hd_concrete`, `hd_brick`).

## 2026-12-06 Late — Unified Native Engine, Isolated Multi-Workspaces, Copilot Training & Live Local-AI DEADLINE Port (`f0da44c` → `cfd3644`)
- **CodeForge Unified Native Engine (`engine/`):** Rust `1.100.1` + Bevy `0.20.1` + Rapier3D `0.36.1` (`bevy_rapier3d 0.37.0`) + Lua `5.5.1` (`mlua 0.12.3` vendored) + WGSL (`wgpu 30.0.2` / `naga 31.0.1`), Engine Binary Auto-Updater, and One-Click Standalone Game Export.
- **Full-Screen 3D Scene Editor (`/engine-editor`):** TransformControls gizmos, nested Scene Graph, Prefabs, Rapier3D Collider Wireframes, NavMesh Waypoints, Multilayer Terrain Sculptor + Rapier3D HeightField, Articulated Ragdoll Joints, Visual ABSM Graph, Spatial 3D Audio, Lua 5.5 Lab, WGSL Lab.
- **Isolated Multi-Workspaces & Studio GUI Cleanup (`generators/workspaces.py`):** Per-workspace isolated folders (`assets/scenes/scripts/shaders/prefabs/levels`), single sidebar Workspace Bar (`+ / − / ✏`), one-click `🗑` delete on every sidebar asset card, decluttered `🛠 Tools ▾` header, Superseded Build Archiver (`🗄️`), Copilot Reference Photo Upload (**📷**), and 3D Reference-Photo Onion-Skin Overlay (`🖼️ Ref Overlay`).
- **AI Copilot Full-Engine Control & Training (`skills/unified_engine.md`, `skills/copilot_lessons.md`):** 10 new `<studio_action>` commands, prompt-mode `engine_write_lua`/`engine_write_wgsl`, `_repair_wgsl_rust_if()` WGSL auto-fixer, and full FPS `cf.*` Lua 5.5 runtime APIs (`cf.set_hud`, `cf.spawn_glb`, `cf.despawn`, `cf.play_sound`, `cf.set_weapon_model`, `cf.weapon_kick`, `cf.get_camera`, `cf.get_crosshair_hit`, `cf.is_key_just_pressed`).
- **Live Local-AI (`bonsai-27b`) Native DEADLINE Port:** Built in isolated workspace `deadline_native_port` and exported cleanly to `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge` (`PLAY_DEADLINE.bat`, 21-entity scene, validated 9-weapon `deadline_game.lua`, validated `deadline_apocalypse.wgsl`, 54 `.glb` models, 30 `.wav` SFX; verified 0 Lua runtime errors in headless run; `test_codeforge_engine.py` 9/9 + `test_copilot_actions.py` 17/17 passing).
- **Handoff:** See `HANDOFF_CLAUDE.md` and `HANDOFF_FOR_CLAUDE.md` for Claude's pickup checklist.

## 2026-12-07 — Complete 1:1 Native DEADLINE Port (Steps 6c–12), Audio/FPS Engine Upgrades & Full Audit (`7147260` → `042471c`)
- **Completed 1:1 Native DEADLINE Port (`bonsai-27b` wrote all Lua):** Damage/death/boomer/headshots (`enemies.lua`), Waves/XP/combos/pickups/upgrades (`progression.lua`), full glass HUD with `dirty()` caching (`hud.lua`), rain/lightning/flashlight/grenades/Molotovs/explosions/Vector laser (`effects.lua`), sentry turrets/power gen/SWAT van/physics crates/supply drops/extraction chopper (`extras.lua`), Start/Pause/Game Over/Victory/Reset (`menus.lua`). Exported 191 files with release `codeforge_engine.exe` to `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge`.
- **Rust/Bevy Engine Fixes & Graphics/Perf Upgrades:** Enabled Bevy `wav` (`hound v3.5.1`) audio feature, fixed `#RRGGBBAA` UI color parsing, batched 900 rain drops into 1 draw call, excluded rain/particles from `update_hitboxes`, added `ParticleCache` & `SoundCache`, `Msaa::Off` + `Fxaa::default()`, 8× Anisotropic PBR filtering, `DirectionalLightShadowMap { size: 2048 }`, `--bench-fps <secs>`, and built `--release`.
- **Audit, Tests & Training:** 0 Python syntax errors, **11/11 core test suites passed**, 0 duplicate GUI IDs, updated `how to for ai.md` & `skills/unified_engine.md` & `skills/copilot_lessons.md`. Note: close `llama-server` (7.76/8 GB VRAM) when playing DEADLINE natively on the 8 GB RTX 3060 Ti.
