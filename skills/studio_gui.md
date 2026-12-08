# CodeForge Studio: where everything is (answer "how do I..." with the button name, or do it with the action)

Main window tabs (switch_tab {tab}):
- ✨ Generate (`generate`): prompt box + mode (3D model, 2D sprite, texture, tileset, VFX, sound) + engine (Tiel AI,
  procedural, Blender AI) -> ✨ Generate. 🎲 6 Variants, 🎲 Random, 🎨 Style Bible Lock (same look for a whole game),
  📦 Generate Pack (whole asset pack), ⚖ Compare Assets, 👁 Vision Critique (AI looks at the render), ✨ Refine
  (change the selected model), 🧬 Character Forge (build a character from parts), 🌌 360° Skybox Creator,
  🧱 HD PBR Texture Creator, 📐 LODs + Col (levels of detail and collision), 🧭 8-Dir and 🎞 Bake 2D Sheet (sprites from
  a 3D model), 🖼 2D tools: ✨ Polish 2D, 🗺 Tileset.
- 🦴 Rig (Bones) (`rig`): 🦴 Auto-Rig Now (presets humanoid, zombie, weapon, vehicle, quadruped), + Bone, 🟢 Head /
  🟠 Tail handles, 🔥 Weight Heatmap, 🪞 L→R mirror, 💾 Save Rig, 🎯 Check Gun (trigger and magazine bones).
- 🎬 Animate (`animate`): 🤖 Quick Animate (presets or AI from a sentence), 🔫 Gun Pack, 🧟 Zombie Pack, 🏃 Hero Pack,
  🚗 Car Pack, 🎞 Manual Keyframes (timeline ⏮ ⏯ ⏹ ⏭, 👻 Onion skin, 📌 Stamp Whole Pose, ✨ AI Fill In-Betweens,
  🎭 AI Pose Frame, 🦾 2-Bone IK), 〰 Blend and 🔀 Blend Test (mix two clips), 🔊 Audio (sounds on clip events),
  🎚 Norm WAV.
- 💻 Code Lab (`code`): the generator code of the selected asset: 📥 Load Asset Code, ▶ Run Code, 💾 Save & Re-Skin.
- ⚡ Engine (`engine`): workspaces (+ Create & Switch, one game each), 🚀 3D Editor (scene editor page), 🗺 Map Maker,
  🗺 Import Map, + Spawn Asset, + Entity, 🌳 Scene & Rapier3D, ⚙ Physics, ✨ AI Write Lua, 🌙 Luau Rules,
  ✨ AI Write WGSL / 🎨 WGSL Shaders (💾 Save & Validate (naga)), ▶ Play Native (runs the game), 📦 Export Game Pack,
  ⬆ Update & Rebuild Binaries.
- 📐 Design (`design`): design documents saved in the workspace's design/ folder (game concept, pillars, GDD,
  difficulty curve, economy, HUD, art bible, playtest report, bug report, patch notes, release checklists): pick one,
  ✨ AI Fill (from a brief) or edit, 💾 Save Doc. Genre sheet (auto or picked) and Copilot persona (auto or a team
  role), Review gate on/off (a second pass that answers APPROVE / CONCERNS / REJECT on your work), 🎮 Playtest Check
  (keys pressed, screenshots measured), 🔍 Validate Assets, 📜 Provenance (where each asset came from, licence),
  workflow Steps, 🌐 Web Playtest, 📦 itch.io Zip (limits checked), ✅ Release Checklist. Actions: design_read,
  design_write, playtest_check, playtest_web, validate_assets, itch_zip, release_checklist, workflow.

Other pages: 🗺 Map Maker (/levels): paint a level, prefabs, then engine_import_map. 🚀 3D Scene Editor
(/engine-editor): place and move entities, lights, Quality (Low/Medium/High/Ultra), environment, save the scene,
📦 Export Game (exe) and 🌐 Export Web (browser game, opens in a new tab).

Top bar and menus: 💬 AI Copilot (this chat), ⚙ AI (AI Settings: server url, model, context), the AI status pill
(click to re-check), ▶ Launch AI server, 📖 Prime (teach the model this manual), 🎓 Guided Tour, 🩺 Studio Diagnostics,
🧪 Self-Test, 🔍 Check for Updates, 💾 Backup Project ZIP, 🗄️ Archive Selected, ★ Fav, 🗑 Delete.

Fix a model without remaking it: model_inspect / model_fix_material (too dark, too shiny, glows too much).
Sound on a gun clip: attach_sound. Export one asset: export_asset {dest_folder, engine_preset}.
