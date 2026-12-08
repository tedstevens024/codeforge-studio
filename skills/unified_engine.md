# CodeForge Engine (Rust + Bevy 0.20 + Rapier3D + Luau + WGSL): how to build and port games
Scripts are LUAU (native and browser), not Lua 5.4: `continue` not goto, bit32.band/bor not & |, no <const>, no load();
angles: math.atan2(y, x) (math.atan takes ONE argument). More in 1b.

## 0. The loop you ALWAYS follow
0. Scene first: `engine_write_scene {scene_name:"main.json", scene:{...}}` (format in section 1); `engine_read_scene` shows one.
1. Write one Lua module: `engine_write_lua {name, code}` (or put the code in a ```lua block right after the action).
   To CHANGE a file that exists, never rewrite it: `engine_edit_lua {name, edits:[{find:"exact old lines", replace:"new lines"}]}`.
   `find` must match one place (copy it from engine_read_lua). A broken result is not saved; old versions go to script_history/.
2. Test it: `engine_lua_smoke {scene_name, frames:120, presses:["F@30"], clicks:["play_btn@10"]}`.
   `"F@30"` taps a key on frame 30; `"W@5-80"` holds it from frame 5 to 80 (use holds to test movement).
   The result's `camera` = [x,y,z,yaw,pitch] at the end: check it moved the way the original moves.
   It reports Lua errors (file:line), missing asset files, "no entity named X", visible UI text and your cf.log lines.
   cf.raycast works in it (models = their fit box), so test shooting with presses.
3. Fix every reported problem before writing the next module. Never say "done" while the smoke test shows errors.
4. Look at it: `engine_screenshot {scene_name, shot_time:3, reference:"original.jpg", focus:"what to compare", presses:["9@20"]}`
   (presses/clicks use the same frame numbers as the smoke test).
5. Package: `engine_export_game {scene_name, game_name, dest_dir}` -> folder with the exe, assets and PLAY_GAME.bat.
   Browser: `engine_export_web {scene_name, game_name}` (same Luau scripts; no bloom, no WGSL, box physics).

## 1. Project layout (one workspace = one game)
`scenes/*.json` (settings + static entities + which scripts run), `scripts/*.lua` or `*.luau` (both are Luau), `assets/models/*.glb`,
`assets/audio/*.wav`, `assets/textures/*.png`, `assets/data/*.json`, `assets/shaders/*.wgsl`, `reference/` (target look).
Every path you give the engine is RELATIVE TO assets/: `"models/crate.glb"`, `"audio/shot.wav"`, `"textures/x.png"`.
Scripts: `require("weapons")` loads scripts/weapons.lua (or .luau), `require("ai.zombie")` scripts/ai/zombie.lua; each
runs once. A module ends with `return M`. Only the scene's main
script gets `on_start()`, `on_update(dt)`, `on_collision(a, b)` called; it calls into the modules.

Scene file example (scenes/main.json):
```json
{ "name": "main", "light_units": "three", "default_hud": false, "fly_camera": false,
  "sky_color": [0.035,0.05,0.08], "fog_color": [0.05,0.07,0.11], "fog_density": 0.017,
  "ambient_light": 0.9, "ambient_color": [0.58,0.64,0.72], "exposure": 1.2, "bloom": 0.08,
  "camera_fov": 72, "camera_near": 0.05, "camera_far": 120, "skybox": "textures/sky.png",
  "lua_scripts": ["scripts/main.lua"],
  "entities": [ {"name":"player","kind":"player","position":[0,1.65,8]},
                {"name":"moon","kind":"directional_light","position":[14,24,12],"color":[0.89,0.91,0.94,1],"light_intensity":1.65} ] }
```
`light_units:"three"` makes light numbers mean the same as three.js (use it for every port from three.js).
`exposure` = three.js `renderer.toneMappingExposure` copied as-is (1.2 stays 1.2). `environment_intensity` (default 1)
sets how much the skybox lights and reflects on wet/shiny surfaces.
`default_hud:false` hides the engine debug text; `fly_camera:false` turns off the editor fly camera.


## 1b. Luau
Saving converts Lua 5.4 habits and says so; fix every "LUAU PROBLEMS" item.
- Has: `continue`, `x += 1`, `if a then b else c` expressions, backtick strings `` `score {n}` ``, optional types
  (`dmg: number`), `//`, math.clamp/sign/round, table.find/clear, string.split, bit32, utf8, `vector.create(x,y,z)`
  (maths only; cf.* takes tables).
- Lacks: goto, <const>/<close>, & | ~ << >>, load/dofile, io, os.execute, math.hypot/tointeger/type.
## 2. Coordinates
Y up, metres, -Z is forward, +X right. Rotations are radians in XYZ order (same as three.js objects).
Camera: `cf.set_camera(x,y,z,yaw,pitch,roll)` applies yaw (turn left = +) then pitch (up = +), like three.js 'YXZ'.
Forward vector: `fx,fy,fz = -sin(yaw)*cos(pitch), sin(pitch), -cos(yaw)*cos(pitch)`.

## 3. cf.* API (complete)
Spawning: `cf.spawn(name_or_nil, opts) -> name` (nil name = auto name). opts:
- what: `model="models/x.glb"` | `kind="box"|"sphere"|"cylinder"|"cone"|"capsule"|"plane"|"circle"|"ring"`
  | `light={kind="point"|"spot"|"directional", color, intensity, range, angle, penumbra, shadows}` | `particle={...}`
- where: `x,y,z` or `pos={x,y,z}`; `rx,ry,rz` or `rot={...}`; `scale` = `{sx,sy,sz}`; `parent="other_name"` or `parent="camera"`.
- size: box `w,h,d`; sphere/circle `radius`; cylinder `radius, radius_top, height`; cone `radius, height`;
  ring `radius, inner`; capsule `radius, height`; plane `w,h` (planes lie in XY like three.js: `rx=-math.pi/2` for a floor).
- model fitting (measured from the real mesh): `fit_height=1.85`, `fit_max=1.2` (largest side), `fit_length=0.4`,
  `ground=true` (bottom on y), `center=true` (centre X and Z) or `center="yz"` (pick axes).
- look: `color=0xRRGGBB` (or "#hex" or {r,g,b,a}), `emissive`, `emissive_strength`, `roughness`, `metallic`, `opacity`,
  `additive=true` (glows, light cones, flashes), `unlit=true`, `double_sided=true`, `texture`, `normal_map`, `ao_map`,
  `uv_repeat={16,16}`, `shadows=false`.
- physics: `physics="static"|"dynamic"|"kinematic"`, `mass`, `friction`, `restitution`, `gravity_scale`, `sensor=true`.
- other: `anim="idle"` (start clip), `anim_loop`, `anim_speed`, `hit=false` (rays ignore it; camera children default to false),
  `visible=false`, `fog=false`.
- particle = `{vel={x,y,z}, gravity=14, life=0.6, spin={...}, floor=0, bounce=0.3, shrink=true, fade=true, drag=0}`; it removes itself.
`cf.despawn(name)` removes it and its children.

Transforms and looks: `cf.set_position(n,x,y,z)`, `cf.set_rotation(n,rx,ry,rz)`, `cf.set_rotation_y(n,yaw)`,
`cf.set_transform(n,x,y,z,rx,ry,rz)`, `cf.set_scale(n,s)` or `(n,sx,sy,sz)`, `cf.set_visible(n,bool)`,
`cf.set_color(n,color,alpha)`, `cf.set_emissive(n,color,strength)`, `cf.set_opacity(n,a)`,
`cf.set_light(n,intensity,color,range)`, `cf.set_line(n,x1,y1,z1,x2,y2,z2,thickness)` (stretches a box between 2 points: tracers, lasers).

Physics: `cf.apply_impulse(n,ix,iy,iz)` (impulse = mass x change of speed), `cf.apply_torque_impulse(n,tx,ty,tz)` (spin),
`cf.set_velocity(n,vx,vy,vz)`, `cf.set_angular_velocity(n,wx,wy,wz)`; `on_collision(a,b)` gets entity names.

Animation (glb clips): `cf.play_anim(n, "fire", {loop=false, speed=1, fade=0.15, restart=true})`, `cf.stop_anim(n)`,
`cf.get_anims(n) -> {"idle","fire",...}`, `cf.anim_finished(n) -> bool` (a non-looping clip ended).
Blend: `cf.blend_anim(n,{walk=0.4,run=0.6},{speed=1})` (clips at once, weights by speed). Upper body over the legs:
`cf.play_anim(n,"reload",{layer="upper",loop=false,fade=0.2})`, `cf.stop_anim(n,"upper")`, `cf.anim_finished(n,"upper")`.
Clip names match exactly first, then by substring. A wrong name logs the list of real clips: read it and fix.
Bones/nodes: `cf.set_node_rotation(n,"node",rx,ry,rz)`, `cf.get_node_position(n,"node") -> x,y,z` (nil on the first frame).

Queries: `cf.get_position(n) -> x,y,z` (3 numbers, NOT a table), `cf.get_bounds(n) -> w,h,d` (nil until loaded),
`cf.get_camera() -> x,y,z,fx,fy,fz`, `cf.get_crosshair_hit() -> name,dist,x,y,z`,
`cf.raycast(ox,oy,oz,dx,dy,dz,max,filter) -> name,dist,x,y,z,part` (nil if nothing),
`cf.raycast_all(...) -> {{name,dist,x,y,z,part},...}` (nearest first). filter = "zombie_" (name prefix) or {"a_","b_"}.
Rays hit the real visible meshes of every entity with hit=true.
Paths: `cf.find_path(x1,z1,x2,z2,{radius=0.4,ignore={"zombie_","player"}}) -> {{x=,z=},...}` or nil: walks around
walls (A* + straight lines). Call it when the target moves far (every 0.5 s), not every frame; then steer to point 2.

Input: `cf.is_key_pressed(k)`, `cf.is_key_just_pressed(k)`, `cf.is_key_just_released(k)`. Keys: "A".."Z", "0".."9",
"Space","Shift","Ctrl","Alt","Escape","Enter","Tab","Backspace","Up","Down","Left","Right","F1".."F5",
"MouseLeft","MouseRight","MouseMiddle", gamepad "PadA","PadB","PadX","PadY","PadLB","PadRB","PadLT","PadRT","PadStart",
"PadBack","PadLS","PadRS","PadUp","PadDown","PadLeft","PadRight"; `cf.get_gamepad() -> connected,lx,ly,rx,ry,lt,rt`
(sticks -1..1, y up; use a 0.15 dead zone). `cf.get_mouse_delta() -> dx,dy`, `cf.get_mouse_wheel() -> dy`,
`cf.set_cursor_locked(bool)`, `cf.is_cursor_locked()`, `cf.get_screen_size() -> w,h`, `cf.get_time()`.

Character controller (player or NPC): `cf.spawn_controller(n,{mode="fps"|"third", model="models/hero.glb",
anims={idle=,walk=,run=,jump=}, x,y,z, speed=4.5, sprint=1.6, jump=5.5})` walks, sprints, jumps, climbs steps/slopes with
WASD+mouse+gamepad and moves the camera. `cf.controller_set(n,{...})`, `cf.controller_input(n,{x=,z=,jump=,sprint=})`
(AI/cutscenes, with input=false), `cf.controller_state(n) -> {x,y,z,vx,vy,vz,yaw,pitch,grounded,speed,moving,sprinting}`.
Camera: `cf.set_camera(x,y,z,yaw,pitch,roll)` (once called, the script owns the camera), `cf.set_fov(deg)`.
Anything with `parent="camera"` moves with it (viewmodel guns, flashlight).

UI (like HTML; the same id updates the element): `cf.ui_rect(id,o)`, `cf.ui_text(id,o)`, `cf.ui_image(id,o)`,
`cf.ui_button(id,o)`, `cf.ui(id,o)` (update any), `cf.ui_remove(id)`, `cf.ui_clicked(id)`, `cf.ui_hovered(id)`.
o: `left,top,right,bottom,w,h` (number = px, "50%" = percent), `center=true` / `center_x=true` (shift by -50%),
`translate={"-50%","0%"}`, `rotate`, `scale`, `bg`, `color`, `text`, `font_size`, `align="left"|"center"|"right"`,
`border_width`, `border_color`, `radius`, `padding`, `opacity`, `z`, `visible`, `image="textures/icon.png"`, `parent="other_ui_id"`.
Unchanged elements cost nothing, so updating the HUD every frame is fine.

Sound: `cf.play_sound("audio/x.wav", vol, speed, bus)`, `cf.play_loop(id, path, vol, speed, bus)`, `cf.stop_sound(id)`,
`cf.set_sound_volume(id, v)`. bus "music"|"sfx" (default: a file named music/theme is music). Options menu sliders:
`cf.set_volume("master"|"music"|"sfx", 0..1)`, `cf.get_volume(bus)`; scene `"audio": {"music": 0.6}` sets the start.

World: `cf.set_fog(color, density)`, `cf.set_sky_color(color)`, `cf.set_ambient(color, brightness)`, `cf.set_exposure(ev100)`,
`cf.set_bloom(v)`, `cf.set_skybox("textures/sky.png", brightness)` (360 equirect picture) or `cf.set_skybox(nil)`,
`cf.set_rain({count=900, area=56, height=24, speed=24, length=0.55, color, opacity})` or `cf.set_rain(nil)`.
Quality: `cf.set_graphics{preset="low"|"medium"|"high"|"ultra", anti_aliasing="fxaa"|"smaa"|"taa"|"msaa4"|"off",
ssao=true, depth_of_field={focus_m,fstops}, motion_blur=0.5, volumetric_fog=0.04, chromatic_aberration=0.02, sharpening=0.4}`
(only the named keys change). Same keys in the scene's "graphics" block; ssr=true only there. Spawn option
`cull_distance=60` hides far objects (draw distance). `lods={{model="models/x_lod1.glb",dist=25},{model="models/x_lod2.glb",dist=60}}`
swaps static props to simpler models by distance (scene JSON "lods" too; engine_spawn_asset adds the Studio's LODs itself).

Data and misc: `cf.load_json("data/level.json") -> table`, `cf.save_data(key, table)` / `cf.load_data(key) -> table|nil`
(saves, settings, high scores; key = letters, digits, _ -), `cf.log(msg)`, `cf.set_hud(text)`, `cf.quit()`.
Old helpers: `cf.spawn_glb(n,path,x,y,z,scale,physics)` (= cf.spawn with model), `cf.set_weapon_model(path)` and
`cf.weapon_kick(amount)` (built-in viewmodel gun and its recoil).

## 4. Rules that stop the usual mistakes
- Never add a rotation the original does not have. Studio and three.js models already face -Z.
  Viewmodel gun = `cf.spawn("gun",{model=..., parent="camera", fit_max=0.42, center="yz", x=0.26, y=-0.24, z=-0.52})`.
- Use fit_height/fit_max + ground=true instead of guessing scale numbers.
- Every name you set or despawn must be spawned first; the smoke test prints "no entity named X" otherwise.
- `cf.get_position` returns 3 numbers. `cf.raycast` returns nil when nothing is hit: check before using the result.
- Keep state in module tables (`local M = {state = {}}`), not globals. Use `dt` for all movement and timers.
- three.js colours `0x94a3b8` and light numbers (with `light_units:"three"`) stay the same.
- three.js `FogExp2(c, d)` -> scene `fog_color`, `fog_density`. `HemisphereLight(sky, ground, i)` -> `ambient_color` = sky, `ambient_light` = i.
- three.js `PlaneGeometry(w,h)` with `rotation.x=-PI/2` -> `cf.spawn(n,{kind="plane",w=w,h=h,rx=-math.pi/2})`.
- HTML/CSS HUD -> `cf.ui_*` with the same px positions (left/top/right/bottom) and colours.

## 5. Porting a game 1:1
The porting rules are in the engine_porting skill (added when the task says port, three.js or 1:1).

## 6. WGSL shaders (`engine_write_wgsl`)
Uniforms 16-byte aligned: `struct Uniforms { time: f32, intensity: f32, _p0: f32, _p1: f32, color: vec4<f32> };`
Declare `@group(0) @binding(0) var<uniform> u: Uniforms;` and `@fragment fn fs_main(...) -> @location(0) vec4<f32>` (naga
checks it on save). WGSL `if` is a statement: use `select(else_val, then_val, cond)`. Use the shader on an entity with `shader:"wgsl_custom"`.

## 7. Scene editor and Map Maker
`engine_import_map {level_name}` (Map Maker level -> scene); `engine_add_entity`, `engine_spawn_asset`, `engine_generate_terrain`,
`engine_spawn_ragdoll` edit a scene file without scripts.

## 8. Performance (60+ FPS) and audio - never ship a laggy or silent game
Measure, don't guess: `codeforge_engine.exe --scene scenes/x.json --press Enter@20 --bench-fps 10` prints avg_fps,
cpu_ms_avg (game logic per frame), gpu_ms and the slowest render passes. In the game, F3 shows FPS on screen.
Budget for 60 FPS: cpu_ms_avg under 8, gpu_ms under 8. DEADLINE runs at about 3 ms CPU and 1.5 ms GPU.
- Shadows: every shadowed light re-renders the whole scene (a directional light = 3-4 cascades, a point light = 6 faces).
  The engine lets only the FIRST directional light of a scene cast shadows; script lights have NO shadows unless you pass
  `shadows=true`. Never turn shadows on for lamps, flashers, muzzle flashes or lightning. Scene options:
  `shadow_map_size` (2048 default) and `shadow_distance` (metres, default min(camera_far,100)).
- Effects cost GPU time: SSAO is the most expensive, then SSR and volumetric fog. Default preset "medium" (FXAA).
  Offer a quality setting in the game's menu (cf.set_graphics preset) instead of forcing "ultra".
- Never re-set the skybox every frame (it is filtered once for lighting).
- UI: create every UI element ONCE in init. In update only send `cf.ui_*` when the value changed (a `dirty(key, value)`
  helper with a cache table). Things drawn from many pieces (radar dots, lists) use a fixed pool created at init;
  hide unused pieces with visible=false. Update minimaps / slow HUD parts 10-15 times a second, not every frame.
- UI text: only plain keyboard characters (letters, digits, punctuation, | / - + x). The UI font has no arrows, dots,
  dashes or emoji (they show as empty boxes). Draw shapes with `cf.ui_rect` (radius = circle, rotate = diamond).
- Particles: 6-16 per burst, life 0.5 or less, `hit=false`. Many moving objects (rain, debris) = `cf.set_rain` or a
  pool you reuse, never hundreds of new entities per second.
- Per-frame Lua: look things up by name in a table (`M.byName[name]`), not by scanning every entity.
- Physics: dynamic bodies only for things that must tumble (crates, ragdolls). Walls, props and buildings are static.
- Export with the release engine (the Studio does this). The local AI server and the game share one GPU: if the PC has
  8 GB of VRAM, close the AI server before playing, or the game stutters while Windows moves memory.
