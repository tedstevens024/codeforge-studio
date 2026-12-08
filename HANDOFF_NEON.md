# Handoff to Gemini 4 Neon — CodeForge Studio (from Claude, 2026-12-05)

Neon is now the lead. This file lists everything Claude changed, how it was checked, and what is still to do.
Read it first, then `how to for ai.md` and `skills/*.md`.

## >>> IN PROGRESS RIGHT NOW (2026-12-07, Claude, usage nearly out) <<<
Doing: Rust port step 0, re-syncing the port's original copy (`D:\codeforge engine rust version`, taken from c7f41b3) with
`D:\asset generator` master (0a127e9 studio kit, 4281430 Luau, d3da40f handoff). Steps: copy the committed Python files over,
keep the one workspaces.py strftime change, re-record the HTTP cases (`rust/port_tools/record_http.sh`), re-run unit 1's gate
and the replay. If you find it half-done, check `git status` in the port repo and its PORT_STATUS "Now" section.
NOT finished yet: that re-sync; then the port itself (projects.py, security.py, asset_library.py, levels, engine_bridge,
AI modules, generators); then the AI's asset code from Python to Luau (user approved, after the server port).
Also still open from earlier rounds: particle/UI layout editors, audio effects, full Rapier + bloom in the web build,
a WebGPU path if WGSL is wanted in the browser.

## 2026-12-07 (round 4) Claude: SCRIPTS ARE LUAU NOW (native + browser), studio kit (COMMITTED)
Stack decided by the user: Rust (engine, physics, later the server), Luau (gameplay, modding), WGSL (graphics); HTML/JS front end and JSON scenes stay.
- Commit 0a127e9: studio kit (📐 Design tab, `/api/kit/*`, genre sheets, role personas, APPROVE/CONCERNS/REJECT review gates, playtest_check / playtest_web, provenance, itch zip, release checklists, workflows). Content in `skills/studio_kit/`, code in `generators/studio_kit.py`.
- Commit 4281430: Luau.
  - Engine: mlua 0.12 `luau` feature. `require` is ours (lua_runtime.rs `install_require`): "weapons", "./weapons", "ai.zombie", "ai/zombie", .lua/.luau, init files; cached, cleared on hot reload.
  - Browser export: luau-web 1.5.1 (MIT, `web/vendor/luau-web`) + `web/player/prelude.luau` (JSON bridge for cf.*, require, on_* calls). wasmoon is gone. Browser test of DEADLINE: menus, shooting, zombies, death screen, 60 fps, no errors.
  - `generators/luau_compat.py`: every script save converts goto-continue, `<const>`, `math.atan(y, x)` -> `math.atan2` and reports the rest (bitwise operators, load, math.tointeger...). The Copilot sees "converted to Luau" / "LUAU PROBLEMS" in its results. CLI: `python -m generators.luau_compat [--write] <paths>`.
  - TRAP: Luau's `math.atan(y, x)` silently ignores x. Use math.atan2. `vector(...)` does not exist; `vector.create(...)` does.
  - AI manuals: unified_engine.md (Luau rules at the top + section 1b), copilot_lessons.md, engine_porting.md (JS -> Luau), studio_kit rules/gameplay.md. Size caps: manual < 16000 chars, action guide < 3600 (tests check both).
  - Tests: tests/web_luau_bridge.mjs (run by test_web_export.py). Passing: test_web_export, test_codeforge_engine, test_copilot_actions, test_copilot_robustness, test_ai_knows_everything.
- Next: the Rust port continues (PORT_STATUS step 0 = re-sync its original copy with these commits), then the AI's asset code moves from Python to Luau.

## >>> CURRENT WORK (2026-12-07, Claude): the full Rust port of CodeForge is IN PROGRESS <<<
If Claude ran out of usage, pick this up here:
- The port lives ONLY in `D:\codeforge engine rust version`, which is its own git repo. Never build it inside `D:\asset generator`.
- Read `PORT_STATUS.md` there first. It has the exact per-module loop that works, the rules, what is done and the next steps in order.
- Tool: rust-anything 5.2.0, installed in ~/.cargo/bin. Always run `source rust/port_tools/env.sh` first in Git Bash.
- Done:
  - The Rust front door (axum, `rust/app`) answers ported routes and forwards the rest to the Python server.
  - Unit 1 is workspaces: gate passed, 1152/1152 cases; the 5 `/api/workspaces` routes are answered by Rust.
  - `rust/codeforge-web` copies FastAPI/pydantic/json behaviour byte for byte.
  - HTTP replay: 93/93 cases pass, 38.7% still fall back to Python.
- Commits in that repo: fb7a4ed, 54ad8cf, a738a2f.
- Next: record more routes, then port projects, security, asset_library, levels, engine_bridge, then the AI modules, then the generators.
- A decision for the user is still pending, about the AI-written Python asset code (see PORT_STATUS, "Next steps" item 3).

## 2026-12-07 (round 3) Claude: web export with wasmoon, floor physics, hit_react fix (COMMITTED)
Commit 6e46811 on master.
- Web export: `engine_export_web {scene_name, game_name, dest_dir}` (Copilot), 🌐 Export Web (3D editor), `POST /api/engine/export-web`, `/play-web/<game>/...`.
  - The player is `web/player/cfplayer.js`: three.js r170 plus wasmoon 1.16 (Lua 5.4, MIT, vendored in `web/vendor/wasmoon`).
  - It implements every native cf.* function; `tests/test_web_export.py` fails if one is missing. Add new cf functions there too.
  - Differences (simple box physics, no bloom/SSAO/WGSL, Lua 5.4) are listed in `docs/WEB_EXPORT.md`.
- Engine: planes and circles spawned with physics="static" now get a thin collider. Before this, crates fell through the DEADLINE floor in both engines.
- DEADLINE (Bonsai edits): world.lua floor has physics="static"; enemies.lua plays hit_react only when cf.get_anims lists it (prompts t16, t16b).
- The export folder is refreshed (new exe, world.lua, enemies.lua) and has a `web/` build (PLAY_WEB.bat). The native smoke test passes (300 frames, no errors). The browser play test passed: menu, HUD, rain, models, shooting, kills, no errors.

Still open: particle and UI layout editors, audio effects, full Rapier physics and bloom in the web build, ally idle clip, fly-camera hint.
Next (queued by the user): the full 1:1 Rust port of CodeForge using rust-anything, in `D:\codeforge engine rust version`.

## 2026-12-07 (round 2) Claude: dark guns, flamethrower, engine features, the local AI knows every tool (COMMITTED)
Commits: f20cfa1, 30837ca, c4c3f47, 86ca940, 7288f15 on master. The export folder is refreshed (new exe, effects.lua, the 4 fixed guns); the smoke test passes (300 frames, no errors, no missing assets).

New tools and features:
- `generators/glb_material.py` and the Copilot actions `model_inspect` / `model_fix_material`: they fix a rigged GLB's albedo, metal, roughness and glow without losing bones or clips. Backups go to `models/.material_backup/`, which game export skips. Blender bakes auto-lift albedo that is too dark.
- Engine:
  - `cf.blend_anim` weights, upper-body layer (`play_anim {layer="upper"}`), `stop_anim` / `anim_finished` with a layer.
  - master/music/sfx buses (`cf.set_volume` / `get_volume`, a bus argument on play_sound / play_loop, the scene "audio" block).
  - Built-in Rapier character controller (`cf.spawn_controller`, `controller_set`, `controller_input`, `controller_state`).
  - Mesh LOD levels (`lods={{model=,dist=}}` and the scene field "lods"). `engine_spawn_asset` attaches Studio LODs to static models.
- Local AI knowledge:
  - `skills/engine_gameplay.md`, `engine_porting.md` and `studio_gui.md` load only when the conversation needs them.
  - `copilot_lessons.md` was trimmed so the whole file fits.
  - `tests/test_ai_knows_everything.py` fails if any cf function or Copilot action is undocumented, or if a manual grows too big.
  - Bonsai's knowledge check: 4/4.

Still open:
- Web/WASM export: it needs a download, which waits for the user's permission. Recommended: wasmoon + three.js web player.
- Particle and UI layout editors.
- Audio effects.
- The ally soldier's idle clip looks wrong (asset issue).
- The fly-camera hint still shows when a controller drives the camera.

## 2026-12-07 (later) Claude: Neon's work checked, 5 fps fixed, engine parity, small-model fixes, release polish (COMMITTED)
Commits: 83ac04c, 76d66b7, c26953d, 0b67673 on master. `engine/assets/audio/` is still untracked on purpose.

### Neon's work: re-checked
Errors found and fixed (the local AI did the game code, Claude wrote the prompts):
- The boss never spawned: `start_wave` passed the wave number as the kind.
- Missing pieces:
  - radar minimap
  - barrel shockwave
  - crate hit points and impulses
  - barrels respawning from wave 2
- The SWAT van used invented numbers; it now uses the original's.
- Barrel chain explosions were invented (the original has none); removed.
- The engine updater rebuilt the debug build while the Studio ran the stale release one. `get_engine_binary` now prefers the newer build, and the updater builds release.

Confirmed correct: the ally squadmate is disabled in the original too. The kill score, HP and speed formulas match.

Still not ported: the cf Map Maker map mode of the original (cfUse, doors, perks). It only runs when level.json names a map.

### Why the port ran at about 5 fps (fixed, commit 83ac04c)
1. `GeneratedEnvironmentMapLight` re-filtered the skybox cubemap on the GPU every frame. `freeze_environment_maps` now removes it after 8 frames.
2. Four directional lights cast shadows. Now only the first directional light casts shadows; script lights opt in with `shadows=true`. Cascades are fitted to `shadow_distance`.

Results:
- DEADLINE: about 3 ms CPU and 1.3-2.5 ms GPU.
- Stress test (80 animated zombies, 40 crates, 20 lights): about 3.3 ms CPU.
- In benchmarks the window still shows about 35 fps whatever the content. That cap is outside the engine: on this PC llama-server (5.9 GB) and dwm (3.9 GB) oversubscribe the 8 GB GPU. Close the AI server before playing.
- Tools: F3 shows FPS in game. `--bench-fps N` prints cpu_ms, gpu_ms and per-pass GPU time.
- The AI is trained on all of this in `skills/unified_engine.md` section 8. A quiz was answered right.

### Engine parity with Bevy and Fyrox (commit c26953d, see docs/FEATURE_PARITY.md)
- **Graphics presets:**
  - Scene `"graphics"` block, `--quality low|medium|high|ultra`, `cf.set_graphics{...}` at runtime.
  - Effects: FXAA, SMAA, TAA, MSAA4, SSAO, SSR (deferred, scene load only), depth of field, motion blur, volumetric fog, chromatic aberration, CAS sharpening.
  - The 3D editor has a Graphics Quality dropdown.
  - SSAO is the most expensive effect.
- **Pathfinding:** `cf.find_path(x1,z1,x2,z2,{radius,ignore})`, grid A* plus line of sight. Code in `engine/src/nav.rs`, with 4 cargo unit tests.
- **Draw distance:** `cull_distance` as a spawn option and scene entity field.
- **Gamepad:** "PadA".."PadRight" as key names, plus `cf.get_gamepad()`.
- **Save games:** `cf.save_data(key, table)` / `cf.load_data(key)`, stored in %APPDATA%/CodeForgeGames/<game>/.
- **Physics:** `cf.apply_torque_impulse` and `cf.set_angular_velocity`.
- **Gaps still open, most useful first:**
  1. animation crossfade and blending
  2. audio buses
  3. kinematic character controller
  4. mesh LOD levels
  5. particle editor and UI editor
  6. WASM export

### Local AI robustness (any bonsai-class model, 16K-20K context)
- `local_ai.chat_completion` and `chat_completion_stream`: a prompt bigger than the model's context (llama.cpp or OpenAI-style error) is shortened to fit and sent again, instead of failing.
- `prime_ai_model` sent 22,795 tokens to a 20,480-token context. It is now capped to fit.
- 2D/3D code replies were cut off at 1100 tokens, so 2D sprites fell back to procedural on all 3 attempts. The cap is now 1800 tokens. Live result: AI code on attempt 2 in 16 s.
- `repair_2d_ai_code` fixes `ImageFilter.MinFilter(3, 3)` (bonsai repeated this on every retry). A rule was added to the 2D skill.
- Earlier fixes:
  - `_fit_prompt` pins the user's task, so a 20K model no longer loses it after reading files.
  - `_repair_json` fixes wrong closers such as `"}]}]}"`.
  - The `scripts/` prefix in Lua names is accepted.
  - The how-to is trimmed when the engine skill is loaded.
- Tests: `tests/test_copilot_robustness.py` (12 checks).

### GUI and release
- Removed the duplicate "3D Scene Editor" button in the Engine tab (the header "3D Editor" stays).
- Removed "Refresh AI Status" from the Tools menu. Clicking the AI pill refreshes the status.
- Added LICENSE (MIT, "CodeForge Studio contributors"), CONTRIBUTING.md, and README sections for the engine and license.
- `tools/prepare_release.py <dest>` exports a clean copy: no handoffs or notes, and it refuses if personal paths remain. It passes today.
- No hardcoded `D:\asset generator` paths remain in the code or docs.

### Test status
Passing:
- engine 9 (test_05 needs the real levels dir)
- copilot_actions 17
- robustness 12
- local_ai 19
- level_studio 53
- map_copilot 37
- level_audit 27
- phase A/B/C
- generator
- qa_retry
- the live bonsai test up to the vision step

Need a running server: 140_mega_stress and 50_full_studio_e2e. test_all_25 asserts on the provider list of a scratch settings file.

### Play-test round 1 (commit ca82827)
Fixed:
- **Engine:** additive glows were about 50x too dim. The opacity was applied in sRGB and then again by AlphaMode::Add, so lamp cones were invisible.
- **Engine:** a raindrop could sit right at the camera lens and draw a long bar. Drops now stay 1.5 m from the camera.
- **Bonsai (task t15a, first try, 20 s):** set the original glow values: lamp cone 0.032, supply-drop beam 0.14, landing-zone beam non-additive at 0.12.
- The exported game folder was refreshed. A 900-frame smoke test was OK.

Open (the original game has these problems too, so they are upgrades rather than port bugs):
- **Flamethrower viewmodel:** the red fuel tanks sit right in front of the camera, and the flashlight blows them out into a big red and white blob.
- **Shotgun, M4A1, .50 sniper and SCAR viewmodels:** almost black at night. Their dark albedo plus no metallicFactor (glTF reads that as fully metal) leaves them unreadable. Fix this in CodeForge's PS2 bake (write metallicFactor, lift the albedo) and regenerate with Bonsai.
- **All viewmodels:** they sit partly behind the weapon bar and ammo panel.
- Zombies reaching the player within about 3 seconds matches the original (runners move at 5.2 m/s).

### Next (the user's list)
- Play-test DEADLINE in the engine yourself. Look for:
  - props that are misplaced or used wrong
  - GUI issues
  - gun texture and asset problems
  - assets that look odd
- Walk the local AI through fixing each animation or asset issue, and log the lessons.
- Then improve CodeForge wherever the play-test shows a gap, so making assets, animations and videos is easier for any game.

## 2026-12-07 DEADLINE native port into the CodeForge engine (Claude: STOPPED, out of usage; everything COMMITTED on master)
Last commit: 7e08e9a. Commits this session: 71d4515, 432bd9a, 9a4ed5f, c45c801, 788af0d, eb63f2b, 854d245, 7e08e9a.
`engine/assets/audio/` is untracked; it was left alone on purpose. Check it before committing it.

### The user's requests (still in force)
1. **Port DEADLINE 1:1 into the CodeForge engine.**
   - Source: `C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen` (three.js, game.js 2661 lines + index.html).
   - The work happens in workspace `D:\asset generator\workspaces\deadline_native_port`.
   - Final export goes to `C:\Users\Krist\OneDrive\Desktop\new engine port of rouge fps game with codeforge`.
   - **The local AI (bonsai-27b through the Copilot) writes all game code.** Claude/Neon only write prompts, review, fix the TOOLS and log lessons.
2. Fix issues and add upgrades that help the program and the AI along the way.
3. After the port:
   - Audit every engine feature, function, option and dependency.
   - Test the whole CodeForge program.
   - Remove redundant GUI options/menus; make the GUI prettier and clearer.
4. **Last task:** teach the local AI the complete CodeForge workflow:
   - assets, props, animations, sound, rigging, tilesets, skybox, textures;
   - the 3D scene editor and map maker;
   - compiling and exporting a playable game.
5. Auto-compact (done): an AI Settings checkbox plus context presets 20K-200K.
6. The vision GGUF (mmproj) must stay loaded. It is: modalities show vision.

### Standing rules
- Never touch the user's app on :8787. Never call /api/ai/launch or /api/browse-folder in tests.
- After tests, restore workspaces.json, ai_settings.json, projects.json and skills/learned_wins.json. All four were checked unchanged at the end.
- Line endings:
  - generators/ai_copilot.py and web/index.html are CRLF.
  - engine .rs files are LF.
  - **Git Bash `sed -i` turns CRLF files into LF**, so edit them with Python using `newline=""`.
  - Bash heredocs eat backslashes. Use the Edit tool, or `chr(92)`, for any code containing `\`.
- Cargo: `CARGO_HTTP_CAINFO=$SSL_CERT_FILE CARGO_HTTP_CHECK_REVOKE=false cargo build --offline` in `engine/`.
- Localhost Python HTTP needs `ProxyHandler({})`. Never let AI runs switch the user's active workspace.

### Bonsai (local AI) setup
- New launcher `D:\llama Ternary Bonsai and tiel\bonsai\bonsai launcher fast 20k.bat` (`-c 20480`, vision mmproj on). The original launcher is untouched.
- At 32k context, VRAM spilled into shared memory: 6 tok/s decode.
- At 20k: about 680 tok/s prefill and 77 tok/s decode.

### How to drive the port (the loop that works)
1. Build a prompt with the original code attached:
   `python mk.py OUT task.txt a-b c-d ...` (adds game.js line ranges; `--html a-b`, `--assets`).
   - The builder `mk.py`, the old task texts `t*.txt` and the prompts `p*.txt` (34 files) are copied to `workspaces\deadline_native_port\reference\port_prompts\`. Run mk.py from there.
2. Send it: `python tools/copilot_cli.py --workspace deadline_native_port --keep 1 --file prompt.txt`.
   - The conversation is logged in `<ws>/copilot_log.md`, raw replies included.
3. **Always use `--keep 1` and self-contained prompts.** Auto-compact trims older messages. Once, "redo the edits from my last message" made Bonsai invent its own code.
4. Check it yourself. The vision critique is unreliable, so read the Lua and run tests in Python:
   `engine_bridge.run_lua_smoke("deadline.json", frames, presses=["W@5-80","MouseLeft@30"])` inside `use_workspace("deadline_native_port")`.
   - Look at `commands` counts, `camera`, `logs`, `errors`.
   - Screenshots: `engine_bridge.screenshot_scene("deadline.json","x.png",secs,presses=[...])`. Presses count frames, like the smoke test.
5. **Never let Bonsai rewrite an existing file. Tell it to use `engine_edit_lua`** and give it exact finds. If it breaks a file anyway, `<ws>/script_history/` holds the last 12 versions of every script.

### Port status: original game.js line ranges and state
| Step | Module(s) | State |
|---|---|---|
| 1-3 scene, config, world, props | scenes/deadline.json, config.lua, world.lua, props.lua | Done; layout matches the reference |
| 4 player move/look/jump | player.lua | Done; walk 6.8 m/s, sprint x1.38, jump checked |
| 5a viewmodel + keys 1-9 | weapons.lua | Done |
| 5b fire/ammo/reload/recoil/bob/shells/sparks | shooting.lua | Done; raycast hits checked |
| 5c knife + flamethrower | special.lua (`SP.cone_hit` hook = nil, the enemy damage step must set it) | Done |
| 5d ADS (right mouse, FOV, sniper hides gun) | shooting.lua | Done |
| 6a zombie spawning/waves | enemies.lua | Done |
| 6b zombie AI, attacks, spitter acid, separation | zombie_ai.lua | Done; zombies reach the player, "GAME OVER" logged at about 15 s |

Player HP and stats live in `C.PLAYER` (config table, changed in place). Weapon ammo lives in `C.WEAPONS[w].ammo`.

**Next steps, in order:**
1. **6c, damage and death** (game.js 1359-1426 damageZombie/killZombie, 1336 hitmarker, dying zombies 1740-1753):
   - Write `EN.damage(z, dmg, isHead)`. zombie_ai already calls `EN.damage` for burning.
   - Set `SH.on_hit = function(name, x,y,z, dmg)` for raycast hits on "zombie_" names. Headshot when y > (boss 1.85 : 1.38), multiplier sniper 2.2 else 1.85.
   - Set `SP.cone_hit` for knife (knockback) and flame (burnTimer).
   - Death clip, then despawn. Score/XP hooks.
2. **Waves/XP/combo/pickups:** 1127-1156, 1287-1333, 865-890, 909-950, 2301-2321. Also the wave-clear upgrade screen (2043) and the config UPGRADES.
3. **HUD:** updateHud 1630-1692 + index.html CSS/positions, using cf.ui_*. Includes the crosshair, hitmarker, damage vignette, reload pill, sniper scope and weapon bar.
4. **Effects:**
   - Rain/lightning 829-844 and 2192-2257 (`cf.set_rain`).
   - Flashlight (key F; it lights the gun in the reference shot).
   - Beacons 2258-2300, particles 2394+, barrel explosions (explodeBarrel 1342), Vector laser.
   - The lamp light cones are still invisible in the engine: tune the additive cones in props.lua.
5. **Extras:** turret, ally, supply drop, generator, physics crates, SWAT van, chopper (518-820, 2048-2191, 2322-2364).
6. **Menus/boot/reset/game over:** 1693-1728, 2412+.
7. Compare with `reference/original_wave1_deagle.jpg`.
   - The original looks brighter mostly because of the flashlight, rain and the chrome envMap on the gun.
   - The scene now uses `"exposure": 1.2` plus skybox environment lighting.
8. Export with engine_export_game to the user's folder, then playtest.

### Tool/engine upgrades made this session (all committed, tests pass)
**Copilot actions:**
- `engine_lua_smoke`, `engine_screenshot` (reference/focus/presses), `engine_read_lua` (whole file up to 13K, from_line/to_line)
- `engine_write_scene`, `engine_read_scene`
- **`engine_edit_lua`**: find/replace. Each find must match once. A find tolerates indentation and spacing differences. Nothing is saved unless every edit applies and the result compiles. Errors give line numbers and say which edits were fine.
- `engine_list_assets`

**Copilot robustness:**
- Agent loop of up to 6 rounds; any failed action gets a follow-up round.
- JSON repair; parse errors reported to the AI; lua fences accepted (also inside the code string).
- `_auto_smoke` when Lua was written without a test.
- AI Lua writes refuse code that doesn't compile, so the old file stays.
- Lua syntax errors show the bad line plus JS-habit hints (`{`/`do` after a function header, `local a=0, b=0`, `!=`, `+=`).
- No false "no action sent" warning after agent rounds; the smoke summary includes the camera position.
- Pinned workspace for CLI runs (`use_workspace`), so the AI cannot switch the active workspace.

**Engine:**
- `exposure` multiplier (three.js toneMappingExposure) and `environment_intensity` (GeneratedEnvironmentMapLight from the skybox).
- Module-style main scripts are accepted.
- Screenshot `--press/--click` use frames and every key name, mouse buttons included.
- **The smoke test has approximate hit boxes, so `cf.raycast` works headless.** Before this, every bullet "missed" in tests.

**Settings and skills:**
- AI Settings: auto-compact checkbox + context select (Auto/20K/32K/64K/128K/200K).
- Skills: `skills/unified_engine.md` rewritten (loop, cf API, edit tool, port lessons). `skills/copilot_lessons.md` gained port rules.

### Lessons about Bonsai (keep teaching these)
- It invents numbers unless every number is given or attached. Attach the original lines and say "copy every number".
- It jumps ahead to later steps. Say "do ONLY this".
- Asked to change two lines, it rewrites the whole file. That is why engine_edit_lua exists.
- JS habits in Lua (see the hints above).
- It trusts paths it guesses. Give exact asset paths or use engine_list_assets.
- Reviews that list each bug with an exact find/replace get applied first try (14 edits in one reply worked).

### Still to do after the port (requests 3 and 4 above)
- Feature/dependency audit. So far: trimesh is optional (fallback added in studio_pro_v11); bpy/mathutils are Blender-only.
- Full program test pass.
- GUI cleanup.
- Teach the full workflow (skills + Copilot guide; the guide must stay under 3200 chars, currently 3197).

## 2026-12-06 (completed) Desert Eagle in DEADLINE, Copilot Photo Upload, Tests & UI Toggle (Neon)
Picked up from Claude's mid-task handoff below and finished all remaining items:
- **Verified Desert Eagle asset `20261206_210943_desert_eagle_ae_pistol_5108`**: 5,960 verts / 5,656 tris, 4-Map PBR baked, `rig.weapon_kind == "heavy_pistol"`, `mechanism_fitted == ["trigger", "mag"]`, 6 bones (`root`, `barrel`, `slide_bolt`, `pump`, `mag`, `trigger`), 14 animated clips, and event-synced AI WAVs in `desert_eagle_ae_pistol_anim_events.json`.
- **Integrated `[9] .50AE` Desert Eagle into DEADLINE** (`C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen`): deployed `deagle_animated.glb`, `deagle_anim_events.json`, all 5 AI-made WAVs (`fire`, `mag`, `slide`, `dry_fire`, `draw`), and generated `icon_deagle.png`; wired `WEAPONS.deagle` + `Digit9` + event-timed reload sounds (`450/550ms` mag, `1296/1584ms` slide) + `envMapIntensity` cap (`0.55`) on viewmodels. Verified live in Chromium (`66/66` assets loaded, 14 clips loaded, fire + reload + audio verified, 0 console errors/warnings).
- **Built Copilot Reference Photo Upload** (`generators/ai_copilot.py`, `server.py`, `web/index.html`, `web/js/app.js`):
  - Backend: `CopilotChatRequest.images` (base64 data URLs) saved under `output/_references/` (honoring `CODEFORGE_OUTPUT_DIR`), multimodal `image_url` call to local AI (`analyze_reference_photos`) turning photos into a structured `## REFERENCE PHOTO BUILD SPEC` injected into both `/api/ai/chat` and `/api/ai/chat/stream`.
  - Frontend: **📷** attach button (`#chat-photo-btn` / `#chat-photo-input`), Ctrl+V clipboard paste, drag-and-drop onto `#chat-drawer`, and `#chat-photo-strip` thumbnail preview bar.
- **Online References UI Toggle** (`server.py`, `web/index.html`, `web/js/ai_connect.js`): added `online_references` checkbox (`#ai-online-ref-in`) in AI Settings modal.
- **Lessons & Hygiene**: updated `skills/rigging.md`, `skills/animation.md`, and `skills/audio.md` with hand-filter, `heavy_pistol` rest-keying, `attach_sound`, and `_sound_length` durations; cleaned 9 test miss-cache files from `skills/references/` leaving only the 4 real cached hits.
- **Unit Tests**: added `tests/test_deagle_and_online_ref.py` (7 offline tests covering `parse_infobox`, `_sound_length`, `_attach_sound`, `repair_builder_misuse`, `_fps_hand_pieces` + `heavy_pistol` rest keys, `_gun_sounds`, and Copilot photo upload), updated `tests/test_copilot_actions.py` L93 for the new rest-keying rule (17/17 PASS), and ran all 10 suites as plain scripts.
- **Restarted & verified CodeForge Studio Pro on `:8787`** in Chromium (0 console errors, 0 warnings).

## 2026-12-06 (late) Desert Eagle Copilot stress test, gun anim/rig fixes, online references (Claude: STOPPED MID-TASK, NOTHING COMMITTED)
The user ran out of Claude usage; Neon finishes. **Everything below is uncommitted on master** (`git status`: 15 modified generators, skills, 3 tests, `web/js/engine/cf_map.js`, new `generators/online_reference.py` and `skills/references/`). Review, run the tests, then commit with your own attribution.

### User's requests (still in force)
1. Everything learned (correct and accurate) must be remembered by the program and the local AI; all features and the Copilot must work.
2. Stress-test the Copilot. Make a new Desert Eagle-style pistol with realistic animations and sounds, **only through the Copilot chat with the local AI**. Claude/Neon only talk it through and fix the tools; the local AI does all the asset, animation and sound work. Fix issues and add upgrades found.
3. Put the Desert Eagle into DEADLINE and test it in game. Needs proper reloads (magazine really comes out and goes in), a trigger that pulls when firing, and realistic recoil.
4. Online references: the AI looks the subject up online (done, see below).
5. **Photo upload in the Copilot (NOT STARTED):** the user uploads a reference photo of anything, and the local model turns it into a game-ready asset with full animations, or a prop. The user sent a Desert Eagle photo "for training": brushed stainless, 429DE marking, left side, black sights/safety/hammer/trigger/pins/under-rail/baseplate, 4-slot muzzle brake, rail teeth, slanted serrations, black stippled wraparound grip, swept beavertail, rounded guard. The heavy_pistol builder v2 was laid out from it.

### Done this session (all verified on a scratch server at :8798; the user's :8787 was never touched)
- **heavy_pistol weapon kind** (`ps2_blender.py`, aliases hand_cannon, magnum_pistol):
  - Desert Eagle laid out from the photo, with its own sockets.
  - The upper is split into a **fixed BarrelBlock** and a **moving Slide**, as on the real gun.
  - The prompt parser maps "desert eagle / deagle / .50 / hand cannon" to pistol + heavy (it used to parse as "barrel" and make an oil drum); "Desert Eagle" is no longer read as tan.
- **FPS hands** (`build_ps2_fps_hands`): pistol hands are moved onto the gun's own `SOCKETS["grip"]` (they were placed for the 9 mm grip and sat below the Deagle's grip), plus a curled-finger block (FPS_FingersR).
- **Rigger** (`rig_3d.py`):
  - `_fps_hand_pieces` keeps hands out of the gun's measuring box. A block wider than 57 mm that is also long or tall counts as hand.
  - A centred-trigger filter.
  - heavy_pistol rule: the slide is the big rear top block, pieces ahead of it are `barrel` (fixed), lower pieces are frame.
  - Result: trigger and mag fitted; magazine body and baseplate drop together.
- **Clips** (`fps_weapon_anims.py`):
  - Every clip now keys every moving bone at rest, so no stuck dropped magazine or slide in other players.
  - heavy_pistol gets 15° muzzle flip and 1.5x kick.
  - dry_fire keeps the slide forward (a locked-back slide can't click).
  - The weapon kind flows `pipeline.py` (rig `weapon_kind` = heavy_pistol, pack `{gun}` = "heavy pistol") → `rig_2d.py` → `build_fps_clip`.
- **Sounds:**
  - `anim_tools._gun_sounds` gives gun-aware cue prompts.
  - New Copilot action **`attach_sound`** (`ai_copilot.py`): the local AI makes a sound with engine tiel (`ai-dsp-audio`) or reuses `sound_asset_id`, and wires it into `<slug>_anim_events.json`.
  - `_sound_length`: the duration comes from args, then "0.35 s" in the prompt, then a per-event default (`SOUND_LENGTHS`). The model never sent a duration, so every sound had come out 0.8 s.
- **Sandbox:**
  - `check_builder_misuse` blocks stacked duplicate parts and body or grip sockets on a standalone gun.
  - New **`repair_builder_misuse`**, called in `generate_ps2_blender_asset`, cuts AI lines that remake the builder's own parts (WEAPON_CORE_PARTS, now including sight/hammer) instead of failing all 3 attempts. What it cut is recorded in `stats.ai_code_repairs`.
- **Guide hygiene:** the Copilot guide's example prompt was copied by the model into its own prompts ("brown wooden grip", "threaded barrel"). It is now a neutral crate, plus a line: "write the prompt from the USER's words".
- **Online references** (`generators/online_reference.py`):
  - Uses the Wikipedia API. The User-Agent is generic, with no personal info.
  - The subject's infobox specs go into the model_3d and audio prompts.
  - Results are cached in `skills/references/`. It is off with AI setting `online_references: false`, `CODEFORGE_OFFLINE=1`, or in tests.
  - **Clear `skills/references/` of test entries before committing** (some cached misses, e.g. crate, ww2_willys).
- **Test isolation:** tests now write AI memory, lessons and output to temp dirs (`ai_memory._state_dir`, `security._running_tests`), so the real skills files are no longer polluted.
- **Map Copilot** (from earlier today):
  - `move_object` action and auto-facing zombie spawners.
  - A texture miss gives a soft note instead of failing.
  - Height-aware window sealing.
  - New lessons in `skills/map_maker_lessons.md` and `ai_lessons.RULES`.
  - Blackwater Mill is fixed (validates clean).
- **Skills:**
  - `3d_models.md`: heavy_pistol row, "write only the builder line" lesson.
  - `copilot_lessons.md`: guns use engine tiel.
  - `learned_wins.json` cleaned to 101 entries (CRLF).
  - `ai_failures.jsonl` test entries removed.

### Desert Eagle assets in output/ (latest is the one to use)
- **USE: `20261206_210943_desert_eagle_ae_pistol_5108`**. Made by the local AI in a clean chat with the stainless prompt. It is rigged, has gun_pack, and has the AI-made sounds attached by id. **Not yet checked**: render it, confirm stainless colour, `ai_code_repairs`, rig `mechanism_fitted` = ['trigger','mag'] and slide/barrel split, using the scratchpad scripts below.
- AI-made sounds at correct lengths:
  - 20261206_210215_huge_ae_hand_cannon_pistol_3566 (0.9 s)
  - 20261206_210345_heavy_steel_magazine_sliding_4964 (0.35)
  - 20261206_210439_big_slide_released_slamming_2677 (0.4)
  - 20261206_210547_light_hammer_click_empty_3877 (0.2)
  - Also the earlier 20261206_2048..2051 set. One weakness: the gunshot is bright (spectral centroid ~7 kHz) and could use more low end.
- Superseded test builds (move to a junk folder and remove from the library index): 194824, 200030, 200528, 200704, 202718, 203205, 203616, 205641, 210040, plus the 0.8 s sound assets 2040xx–2044xx.

### NOT done (pick up here)
1. Verify asset 5108 (above). If it is wrong, talk the local AI through it again in a **fresh** chat. Claude's client is `scratchpad/cop_chat.py` (POST /api/ai/chat; state in cop_state.json); the Studio chat panel works the same way. Restart the server after every code change.
2. **DEADLINE** (`C:\Users\Krist\OneDrive\Desktop\rouge fps game with my asset gen`, not a git repo; served on :8897 for testing):
   - add the Desert Eagle (animated glb + events json + wavs) to the game's weapons;
   - play it: fire = trigger pull + recoil + slide back; reload = magazine out and in; sounds.
3. **Photo upload feature** (not started):
   - backend: `CopilotChatRequest.images` (data URLs), saved under output/_references/;
   - a multimodal call to bonsai-27b (it reports "multimodal"; `vision_critique_and_refine` in local_ai.py already sends image_url data URLs) to turn the photo into a build spec (category, proportions, parts, colours, rig preset, animation pack), injected into the system prompt;
   - optionally a vision-critique of the render against the photo;
   - frontend `web/js/app.js`: attach button, paste, drag-drop, thumbnails.
   - Test with the user's photo, which the user attaches. Do not download images without asking the user.
4. Tests to add:
   - online_reference parsing (offline);
   - attach_sound + `_sound_length`;
   - `repair_builder_misuse`;
   - the hand filter, the heavy_pistol rig rule, gun sounds and the rest keys.
5. Run all suites as plain scripts, then check the real `skills/` and `output/` are untouched:
   - test_level_audit, test_map_copilot, test_level_studio, test_copilot_actions;
   - test_local_ai, test_qa_retry, test_ps2_blender, test_generator, test_universal_anim_physics.
6. Optional UI toggle for `online_references`. Lessons for rigging.md, animation.md and audio.md (hand filter, slide/barrel split, sound lengths, attach_sound).
7. Commit; tell the user to restart :8787 to load the new code.

### Gotchas learned
- Bash heredocs on this machine can turn `\b` into a backspace byte and break CRLF. Use a .py script file or the Edit tool. `scratchpad/fix_crlf.py` repairs both.
- Preserve line endings. CRLF: ps2_blender, pipeline, ai_copilot, local_ai, rig_3d, rig_2d, fps_weapon_anims, ai_memory, learned_wins.json, 3d_models.md. LF: sandbox, map_copilot, ai_lessons, anim_tools, security, online_reference.
- Never call /api/ai/launch or /api/browse-folder in tests. Restore projects.json and learned_wins.json after tests.
- Scratchpad (Claude's, may be wiped): `C:\Users\Krist\AppData\Local\Temp\claude\s\316407212007\scratchpad\`
  - render_cmp_big.py: left view.
  - render_de.py: fire/reload/idle/dry_fire frames.
  - dbg_parts.py: shows which mesh piece got which bone.


## 2026-12-06 Forma engine, level audit, collision, lighting (Claude, commit 80fcd59)
- **Forma** (`generators/forma_engine.py`, `tools/forma`, npm forma-3d, GPL-3.0): engine "forma" in the Studio. The local AI writes Forma code; `repair_forma` fixes Python-style defs and list-comprehension grids; QA notes report hidden parts and parts that touch nothing (floating table top). Optional Blender PS2 bake. Tests: `tests/test_forma_engine.py` (15).
- **A/B (same 6 prompts)**: Forma built all 6 (Blender fell back to a crate on the fuse box and millstone). Forma shapes are more accurate (radio dials/handset/antenna, fuse box lever/stripes), but its bake comes out flat-coloured, and the table had floating legs. Blender has much better surface texture. Decision is the user's: the best graphics + accuracy + detail wins. Likely best: Forma geometry + Blender texturing by material name (not done). Montage: scratchpad `forma_vs_blender.png`.
- **Level audit** (`generators/level_audit.py`, run by `validate_level`): wall gaps (flood fill), things inside walls or each other, items blocking doors, blocked zombie windows, zombie windows in a wall between two rooms, floating brushes, duplicate walls. Copilot problems now list errors first with `[id ...]`. Tests: `tests/test_level_audit.py` (18).
- **Copilot tools** (`map_copilot.py`): add_brush y is the bottom (centre-height y auto-corrected); a window cannot be cut on another opening; deleting any window piece (spawner, sill or lintel) seals the wall; machines and props are slid out of walls (`push_out_of_walls`) or refused if they would collide; `paint_room`. Lessons in `skills/map_maker_lessons.md`.
- **cf_map.js** (copy to games' `codeforge/`): walls block at least 2.2 m (no jumping over sills or fences), machines and props are solid, 3-pass collision plus `sweep()`, and the map's ambient fill (`settings.ambient`) is added in games. DEADLINE game.js uses `MAP.sweep` for the player and zombies.
- **cf_runtime.js**: lamp intensity x `LAMP_SCALE` 10 (three.js lights are physical; 1.4 lit nothing). Door and machine models fit width as well as height (`fit_max`): a flat plank-debris door model had been scaled to 22 m and filled Blackwater Mill. A flat door model gets a boarded barricade behind it.
- **Blackwater Mill** (built by the local AI only) validates clean and is exported to DEADLINE `codeforge/maps/blackwater_mill`. Export `dest_folder` is the game ROOT, not `codeforge/maps`.
- Next: user playtest of the fixed map; Forma texturing; DEADLINE `startForTest` spawns a wave-1 boss inside map mode.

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

## How to work safely
- Local model: Bonsai (`bonsai-27b`) via llama-server at http://127.0.0.1:8081.
- Run tests with `CODEFORGE_OUTPUT_DIR` pointing to a scratch folder so the real asset library is untouched.
- Restart the uvicorn server after Python changes; it does not reload code. Web files (`web/`) are served from disk, so they don't need a restart.
- Conventions:
  - glTF is Y-up.
  - Characters face +Z, and `_l` is the character's left, which is +X.
  - Vehicles and animals face -Z.
  - Gun muzzles point to -Z.
  - Euler angles are XYZ, in degrees.
- Test suite (all passed in the last runs):
  - `tests/test_generator.py`
  - `test_phase_a`, `test_phase_b`, `test_phase_c`
  - `test_all_25_features`, `test_all_6_upgrades`
  - `test_copilot`, `test_ps2_blender`
  - Still to re-run after its fix: `tests/test_universal_anim_physics.py`. It now generates its own shotgun instead of a hard-coded asset ID.

## Committed earlier
- **d05a83b — 36-bone humanoid rig:**
  - Spine, neck, head, arms, forearms, hands, five fingers with two segments each, legs, shins and feet.
  - Files: `humanoid_body.py`, `humanoid_rig.py`, `humanoid_anims.py`.
  - Arms are posed by direction with `arm_pose_euler`; finger curl is in `finger_curl_rotations`.
  - Skinning is restricted to each limb chain.
- **af711e7 — content upgrade:**
  - `models_3d_extra.py`: cars, jeeps, trucks and tanks (wheels rigged at their real centres); houses, bunkers and watchtowers; wolves and hellhounds.
  - z-buffer preview renderer.
  - `sprites_2d_extra.py`: cel-shaded `Painter`, characters, creatures and weapon icons.
  - `tileset_terrain.py`: material-aware autotiles in side or top view, with a sample-level preview.
  - Audio routing fixes and extra sound effects; one-shot sounds are trimmed tight.
  - The AI falls back to procedural after three failed attempts.

## This session (uncommitted until the commit below)
1. **AI quality checks** (`pipeline.py`):
   - The sprite check rejects drawings that fall apart into separate pieces, such as a floating head.
   - New `check_color_match` rejects results that ignore a colour named in the prompt. It only runs on attempts 1 and 2.
   - New `_studio_2d_helpers` gives the AI sandbox `Painter`, `studio_sprite(...)` and the `draw_*` weapon helpers.
   - The 2D sprite skill (`skills/2d_sprites.md` section 0) teaches these helpers.
2. **Blender path** (`ps2_blender.py`): AI bpy code is checked with `validate_python_ast(..., allow_bpy=True)` before it runs. Metallic is now 0.52 for guns, 0.25 for barrels and 0.08 for everything else.
3. **Recipes:** `import_codeforge_recipe` accepts a raw `recipe.json` manifest. Clips are re-created with their duration, fps and loop. 2D animation data is stored in `meta["animation"]`.
4. **Layered 2D characters:** `layered_character_layers` in `sprites_2d_extra.py` draws limb layers in the new cel-shaded art, matched to the 2D skeleton. `Painter` gained a transform (ox, oy, k) and a `chord` helper.
5. **Copilot** (`ai_copilot.py`): new `animate_pack` action. The copilot docs in `how to for ai.md` list what the procedural engine builds, document `animate_pack`, and describe the 36-bone rig.
6. **Guns** (`models_3d.py` and `rig_3d.py`): much more detail, and each gun now has proper moving parts:
   - **Rifle, SMG and sniper rebuilt:** upper and lower receiver, magwell, ejection port, vented handguard, front sight, slotted rail, stock (folding wire stock on the SMG, cheek rest on the rifle), scope with bells and turrets, bipod.
   - **Moving parts:** each has a charging handle or one-piece bolt handle (the `slide_bolt` bone, sticking out on the right), a trigger blade and a one-piece magazine.
   - **Revolver:** trigger, top strap, ejector rod and cylinder flutes. The rig's `_select_weapon_parts` now has a revolver branch: the hammer goes on `slide_bolt`, the cylinder and flutes on `mag`, and the barrel stays still. Before, the barrel slid back.
   - **Shotgun:** trigger group, loading and ejection ports, pump grooves.
   - **Pistol:** slide serrations, bevelled slide, ejection port, beavertail, accessory rail.
   - **Checks:** the bolt z window in the classifier widened from 0.7 to 0.8. Every gun (pistol, revolver, shotgun, SMG, rifle, sniper) was checked: each moving part lands on the right bone, and `gun_pack` (14 clips) exports for all six.
7. **GUI cleanup** (`web/index.html`, `web/js/app.js`, `web/css/studio.css`):
   - All 51 `alert()` popups are now non-blocking toasts (`showToast`). `window.alert` is redirected, so every old call still works.
   - Icon-only buttons have labels: ↻ Status, 🎓 Tour, ⚙ AI Model, 🧬 Char Forge, 🎨 Style Lock, ⬆ Upload, 📥 Import, 📦 ZIP, ★ Fav, 🎲 Random, 🗑 Delete. The gallery header wraps.
   - Tab and mode names are clearer: 🦴 Rig (Bones); 🤖 Quick Animate (Presets / AI) and 🎞 Manual Keyframes. The empty-viewport guide was rewritten to match.
   - New "Try:" example chips for 3D, 2D and Tileset (`GEN_EXAMPLES` and `renderExampleChips`).
   - **Tileset mode bug fixed:** the GUI used to call `/api/tileset/blob47`, which draws flat grey rectangles. It now calls `/api/jobs/generate` with mode `tileset_2d` (the material-aware generator) and has Material and View (Side / Top-Down) pickers. `tileset_terrain.py` now also writes a Tiled `_level.tmx` (gid = bitmask + 1).
   - The animation engine defaults to the hand-made procedural clips even when the AI is online; the AI is still in the menu.
   - Cache-busting version bumped to `20261205a`.
8. **Refactors:**
   - `mesh_builder.rasterize(...)` is a shared z-buffer rasterizer. It optionally samples a base-colour texture (`tex` + `uv`). `render_preview` uses it, and its output is unchanged.
   - `rig_3d.compute_skin_for_prims(prims, skeleton)` is the shared skin-weight selection (rigid weapon, rigid vehicle, humanoid36 or distance). The GLB exporter uses it.
9. **New `generators/sprite_bake.py`:** `bake_sprite_sheet(glb, skeleton, clip, out_dir, slug, camera, directions, frames, frame_size, pixel_art, archetype)`.
   - It bakes an animated 3D asset into a 2D sprite sheet: one row per direction (S, SE, E, NE, N, NW, W, SW), one column per frame. It also writes a GIF and a JSON file with the pivot.
   - Cameras: `iso`, `topdown`, `overhead`, `side`, `front`.
   - Verified: a soldier walk baked to 8 directions × 8 frames with correct facing. It took 84 s at 96 px because the soldier has 10k triangles.

## Bonsai AI test results
- **Batch 1:** 4/4 passed (sprite, texture, laser sound, Blender barrel).
- **Batch 2:** 9/9 produced output. Quality:
  - Good: the blue gem, the lava rock texture and both sounds.
  - OK: the fire mage and the treasure chest.
  - **Bad:**
    - The "explosive red barrel" came out pale pink.
    - The "rusty yellow street lamp" is a grey cylinder, not a lamp.
    - Both passed only because the colour check is skipped on attempt 3.
- **Procedural batch:** 30/30 (22 generations + 8 animation calls).

## Not done yet — Neon please continue
1. **Wire up the sprite baker.** Texture sampling was added just before the handoff and has not been visually re-checked; the previous soldier test was grey because its colours live in textures. Then:
   - Add `bake_asset_sprites(asset_id, clip_name, camera, directions, frames, frame_size, pixel_art)` to `pipeline.py`. Build the clip as `dict(anim["animation"], name=..., duration=..., loop=...)` and store its files in the manifest.
   - Add a server route (`/api/bake_sprites`), a GUI button next to "🧭 8-Dir" in the Animate settings with a camera picker, a copilot action `bake_sprites`, and docs in `how to for ai.md`.
   - Consider making the old `render_3d_to_2d_multidir_sheet` (flat painter's renderer) use it.
   - Speed it up: render at `ss=1` for small frames, or vectorise small triangles.
2. **Bug — procedural goblin became a sword icon:** "green goblin enemy with dagger" produced a sword icon. In `prompt_parser.SPRITE_2D_PATTERNS`, weapon words match before character and creature words. A character or creature noun should win unless the prompt says "icon".
3. **Bug — AI 3D colours ignored:** the AI barrel and lamp ignored their colours. Options: run `check_color_match` on all three attempts and, if the final attempt still fails and a procedural archetype exists for the prompt, use the procedural asset. Also check whether the PS2 bake step overwrites the AI's base colour (spec `primary_color` was correct: [190, 42, 42]).
4. **Bug — AI syntax errors:** the AI goblin had "'(' was never closed". Consider feeding the syntax error back to the model with the line, or a lower temperature for the retry.
5. Re-run `tests/test_universal_anim_physics.py`.
6. **Smaller items:**
   - `/api/tileset/blob47` still makes flat rectangles. Upgrade it with `tileset_terrain` materials or retire it; the GUI no longer uses it.
   - The Animate tab shows Gun/Zombie/Hero/Car packs even for 2D tilesets. Hide what doesn't apply.
   - The header wraps onto two rows at 1440 px. It works, but could be tightened.
7. **Not committed on purpose:** `ai_settings.json`, `projects.json` and `library/clips/3d_zombie_shambling_walk_cycle.json`. Tests and runtime changed them; check the diff before committing.

## Handy scratch tools (Claude's scratchpad, may be cleared)
`C:\Users\Krist\AppData\Local\Temp\claude\s\316407212007\scratchpad\`:
- `gunparts.py`: gun piece to bone report.
- `q3d.py` and `q2d.py`: quick renders.
- `sheet.py`: contact sheet of `recipe.json` previews.
- `pose_render.py`: posed humanoid renders.
- `batch20.py`: the batch test.

Copy any you want to keep into the repo's `tests/` or `tools/`.

## NEW top-priority request from the user: Advanced Edit Mode (full asset studio)
The user wants to fix generated assets by hand when generation or Refine can't get them right, and also to build assets from scratch.
Add an **"Advanced Edit"** mode in the Generate tab with:
- **Editing 3D assets:**
  - Select individual parts. `MeshBuilder` parts already have names, such as slide, magazine or wheel_fl.
  - Move, rotate and scale parts with gizmos. The viewport already has transform gizmos for bones; reuse them.
  - Add new primitive shapes: box, cylinder, sphere, lathe or tube, plus duplicates and mirrors of parts.
  - Delete parts.
  - Change the colour, metal and roughness of each part or material.
  - Resize the whole asset.
- **Editing 2D assets:**
  - Layers and shapes: add or remove `Painter` shapes and pick colours.
  - Brush, eraser and fill tools.
  - Move and scale regions; palette swap.
- **Hand-made from scratch:** a "Blank 3D" and a "Blank 2D" asset that you build entirely by hand with the same tools.
- **Saving:**
  - Store edits as a list of part operations in the recipe, so they replay, can be undone and redone, and survive regeneration.
  - Re-export the `.glb`, `.obj` and preview; keep the rig and animations working by re-running auto-rig/skin after an edit.
- **Copilot:** it should be able to make the same edits as actions.
- Keep the existing Refine prompt. This is the manual alternative to it.

### Advanced Edit Mode — full toolset the user requires (GIMP / Paint / Blender level)
These tools must be available both when building an asset from scratch and when customizing a generated one. The goal is the most detailed assets possible.

**Colours (shared by 2D and 3D):**
- Full colour picker (HSV wheel, RGB, hex), eyedropper, recent colours.
- Palettes: save and load, project palette lock, and the PS2 / pixel-art palettes.
- Alpha / opacity.
- Gradients: linear and radial.

**2D painting and drawing (GIMP / Paint style):**
- **Brushes:**
  - Pencil (hard, pixel-perfect).
  - Paintbrush (soft, with size, hardness, opacity and flow).
  - Airbrush.
  - Ink pen with pressure (pointer pressure when a tablet is used).
  - Eraser.
  - Smudge, blur/sharpen, dodge/burn, clone stamp, healing.
- **Fills:** bucket fill (tolerance, contiguous on or off) and gradient fill.
- **Shapes:** line, rectangle, ellipse, polygon, bezier/path pen, text — each filled or outlined.
- **Selection:** rectangle, ellipse, lasso, magic wand / select by colour. Copy, paste, cut, crop.
- **Transform:** move, scale, rotate, flip, perspective/skew, plus a "hand" (pan) tool and zoom.
- **Layers:**
  - Add, delete, duplicate, reorder, show/hide, lock, opacity, blend modes, merge.
  - The layers of a 2D layered character map onto its bones.
- **Adjustments and filters:**
  - Hue/saturation, brightness/contrast, levels/curves, colour replace/palette swap, posterize.
  - Outline/stroke, drop shadow, glow, noise, pixelate.
- **Pixel-art helpers:** pixel grid, symmetry/mirror painting, tile-preview wrap mode (for seamless textures and tilesets), onion skin for frames.
- Edit any animation frame or sprite-sheet cell directly.

**3D modelling (Blender style, simplified):**
- **Object / part mode:**
  - Select (click, box), plus the hand/orbit, pan and zoom navigation tools.
  - Move, rotate and scale gizmos, with snapping (grid, vertex) and numeric input.
  - Duplicate, mirror (X/Y/Z), delete, group/parent, hide, isolate.
- **Add primitives:** box, cylinder, cone, sphere, torus, plane, tube/lathe (draw a profile), extruded 2D shape.
- **Edit mode (vertex / edge / face):**
  - Move, extrude, inset, bevel, loop cut/subdivide, merge, delete.
  - Smooth/flat shading toggle.
  - Boolean union, subtract and intersect between parts.
- **Sculpt-lite:** grab, smooth, inflate, pinch — for organic shapes such as characters and creatures.
- **Materials per part or face:**
  - Base colour, metallic, roughness, emissive/glow, transparency.
  - Assign the existing PBR textures.
- **Texture painting:** paint directly on the 3D model with the same 2D brushes (writes into the albedo texture), plus a UV view to paint flat.
- **Decals/stickers:** project a 2D image onto the model.
- **Modifiers:** mirror, array, bevel, subdivide/smooth, LOD preview.
- Keep the rig working: re-skin after edits, and show the bones while editing.

**Shared workflow:**
- Unlimited undo/redo history panel; every edit stored as replayable operations in the recipe.
- Keyboard shortcuts close to Blender and GIMP (G/R/S, B brush, E eraser, Ctrl+Z, etc.); a tool palette on the left; tool options on the right.
- "Start from scratch" (Blank 2D / Blank 3D / Blank tileset) and "Edit this asset" on every generated asset.
- Save as new or overwrite; export as before (glb, obj, png, sheet).

**Suggested build order:**
1. 2D paint editor (canvas, layers, brushes, colours, selection).
2. 3D part editor (gizmos, primitives, materials).
3. 3D edit mode and texture painting.
4. Sculpt, booleans and modifiers.
