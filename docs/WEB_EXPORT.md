# Web export (browser games)

`engine_export_web {scene_name, game_name, dest_dir}` (Copilot), **🌐 Export Web** in the 3D Scene Editor, or
`POST /api/engine/export-web` packages a workspace scene as a browser game. It uses the same scene JSON, Lua scripts and assets
as the native exe:

- **Rendering:** three.js r170 (vendored in `web/vendor/three`).
- **Lua:** [wasmoon](https://github.com/ceifa/wasmoon) 1.16.0. It is Lua 5.4 compiled to WebAssembly, MIT licence, vendored in `web/vendor/wasmoon` with its checksum in `SOURCE.txt`.
- **The player:** `web/player/cfplayer.js` implements every `cf.*` function of the native engine. `tests/test_web_export.py` fails if one is missing.

## Output folder

```
index.html            page (import map for three.js, loads wasmoon)
player/cfplayer.js    the CodeForge web player
lib/three, lib/wasmoon
game.json             title, scene, script list, data files to preload
scenes/ scripts/ assets/
PLAY_WEB.bat, serve.ps1   local play: a tiny localhost server (browsers will not run WebAssembly from file://)
```

To publish, upload the whole folder: itch.io "HTML" project (zip it), GitHub Pages or Netlify. In the Studio, an export into
`exports/<name>_web` opens at `/play-web/<name>_web/index.html`.

## Same as the native engine

- Scene settings: sky, fog, ambient, exposure, skybox and environment light, camera, `light_units: "three"`, the shadow budget (only the first directional light casts shadows), terrain heightfields.
- Spawning: every primitive kind, models with fit_height / fit_max / ground / center, LODs, cull_distance, parent="camera".
- Materials: textures, normal and AO maps, uv_repeat, additive, unlit, opacity, emissive.
- Animation: crossfades, `cf.blend_anim`, the upper-body layer, anim_finished, node rotation.
- UI: absolute boxes with px or %, centre / translate, buttons with hover and click, images, parent.
- Sound: master / music / sfx buses, loops, set_sound_volume.
- Input: keyboard, mouse, wheel, gamepad, pointer lock.
- Rays and pathfinding: each mesh's oriented box, like the engine's hitboxes; find_path uses A* plus straight lines.
- Data: the character controller, particles, rain, `cf.load_json`, and `cf.save_data` / `load_data` (saved in the browser's localStorage).

## Differences (the game still runs; these are simpler or skipped)

| Native | Web |
|---|---|
| Rapier physics | simple box physics: dynamic bodies fall, bounce and slide against static boxes; no joints, no rotation from contacts |
| Lua 5.5 | Lua 5.4: avoid 5.5-only syntax (`global` declarations) |
| Bloom, SSAO, SSR, DoF, motion blur, volumetric fog, chromatic aberration | skipped (`set_graphics` presets change resolution and shadows only) |
| WGSL shaders (`shader: "wgsl_custom"`) | drawn with the entity's normal material |
| Escape key | the browser uses Esc to leave pointer lock; the player then reports an Escape press to the game |

The export result lists the differences that matter for the exported game (`warnings`).
