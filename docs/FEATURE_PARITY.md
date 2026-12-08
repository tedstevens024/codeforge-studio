# CodeForge vs Bevy and Fyrox: feature parity

CodeForge's native engine is built on Bevy 0.20, with Rapier3D 0.37 for physics and mlua (Luau) for scripting.
It adds the Studio around them: asset generation, rigging and animation, a browser 3D scene editor, Map Maker and a local-AI copilot.
This page lists what a game made with CodeForge can use today, measured against the main features of
[Bevy](https://bevy.org/) and [Fyrox](https://fyrox.rs/).

Legend: **yes** = available to games and the AI, **partial** = works with limits (noted), **no** = not yet.

## Rendering

| Feature | Bevy | Fyrox | CodeForge | How |
|---|---|---|---|---|
| PBR materials, textures, normal / AO maps | yes | yes | yes | spawn options `texture`, `normal_map`, `ao_map`, `roughness`, `metallic` |
| Forward + deferred rendering | yes | yes | yes | deferred is switched on by `graphics.ssr` |
| Cascaded shadow maps | yes | yes | yes | `shadow_map_size`, `shadow_distance`, shadow budget |
| HDR, tonemapping, exposure, bloom | yes | yes | yes | `tonemapping`, `exposure`, `bloom`, `cf.set_bloom` |
| Skybox and image-based lighting | yes | yes | yes | `skybox`, `cf.set_skybox` (filtered once, then frozen) |
| Distance fog | yes | yes | yes | `fog_density`, `cf.set_fog` |
| Volumetric fog / god rays | yes | no | yes | `graphics.volumetric_fog` |
| FXAA / SMAA / TAA / MSAA | yes | FXAA | yes | `graphics.anti_aliasing` |
| SSAO | yes | yes | yes | `graphics.ssao` |
| Screen-space reflections | yes | no | partial | `graphics.ssr`, only at scene load, not with custom WGSL materials |
| Depth of field, motion blur, chromatic aberration | yes | no | yes | `graphics.depth_of_field`, `motion_blur`, `chromatic_aberration` |
| Sharpening (CAS) | yes | no | yes | `graphics.sharpening` |
| Quality presets for players | n/a | n/a | yes | `graphics.preset`, `--quality`, `cf.set_graphics{preset=...}` |
| Custom shaders | WGSL | GLSL | yes | WGSL materials validated with naga |
| LOD / draw distance | visibility ranges | LOD groups | yes | `cull_distance` plus `lods` (swap to simpler models by distance; Studio LODs attach on spawn) |
| 2D sprites, tilemaps | yes | yes | partial | `sprite_2d` entities; no tilemap editor |
| Atmosphere / sky simulation | yes | no | no | use a skybox picture |

## Gameplay systems

| Feature | Bevy | Fyrox | CodeForge | How |
|---|---|---|---|---|
| ECS | yes | scene graph | yes (engine side) | games are scripted in Lua on top of the ECS |
| Scripting | Rust | Rust (hot reload) | yes | Luau with hot reload every 0.5 s |
| 3D physics: rigid bodies, joints, sensors, impulses, torque | Rapier plugin | Rapier | yes | spawn `physics=`, joints in the scene, `cf.apply_impulse`, `cf.apply_torque_impulse` |
| Raycasts against visible meshes | plugin | yes | yes | `cf.raycast`, `cf.raycast_all` |
| Pathfinding | plugin | navmesh | yes | `cf.find_path` (grid A* plus line-of-sight smoothing) |
| Character controller | plugin | yes | yes | `cf.spawn_controller` (Rapier kinematic: steps, slopes, jump, fps/third camera, idle/walk/run clips) |
| Skeletal animation playback | yes | yes | yes | `cf.play_anim`, `anim`, `anim_speed`, `anim_loop` |
| Animation blending / state machine editor | blending | ABSM editor | partial | `cf.blend_anim` weights, upper-body layer, crossfades; no graph editor |
| Particles | plugin | editor | partial | particle spawn options, `cf.set_rain`; no particle editor |
| Audio, spatial audio | yes | yes, with buses and effects | partial | `cf.play_sound`, `cf.play_loop`, spatial audio, master/music/sfx buses (`cf.set_volume`); no effects |
| Keyboard and mouse input | yes | yes | yes | `cf.is_key_pressed`, `cf.get_mouse_delta` |
| Gamepad | yes | yes | yes | "PadA" etc. as keys, `cf.get_gamepad()` |
| UI | yes | yes, with editor | yes | `cf.ui_rect`, `ui_text`, `ui_image`, `ui_button`; no visual UI editor |
| Save data / JSON | serde | yes | yes | `cf.load_json`, `cf.save_data` / `cf.load_data` |
| Diagnostics | yes | yes | yes | F3 overlay, `--bench-fps` (CPU, GPU and per-pass timings) |

## Tools

| Feature | Bevy | Fyrox | CodeForge |
|---|---|---|---|
| Scene editor | no (third party) | yes | yes (browser 3D editor: gizmos, inspector, prefabs, undo, terrain) |
| Prefabs | scenes | yes | yes (editor prefab library) |
| Terrain | plugin | yes | yes (heightmap terrain) |
| Level / map builder | no | no | yes (Map Maker) |
| Asset generation (3D, textures, skyboxes, audio) | no | no | yes |
| Rigging and animation authoring | no | no | yes |
| AI copilot that writes and tests game code | no | no | yes (local model) |
| Export a standalone game | yes | yes | yes (release engine plus scripts and assets) |
| Web (WASM) export | yes | yes | yes | `engine_export_web`: three.js + Luau in WebAssembly (luau-web) (docs/WEB_EXPORT.md) |

## Gaps, most useful first

Done 2026-12-07: animation blending and layers, audio buses, built-in character controller, mesh LOD levels, save API, web export.

1. Particle editor and UI layout editor in the Studio.
2. Audio effects (reverb, low-pass) on buses.
3. Full Rapier physics in the web build (it uses simple box physics now) and post-processing (bloom) in the browser.
