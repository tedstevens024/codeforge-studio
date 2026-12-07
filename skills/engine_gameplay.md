# CodeForge Engine: gameplay building blocks (copy these)

## Player with the built-in character controller
Use it for any walking game: it already handles WASD/arrows, mouse look (when the cursor is locked or right mouse is
held), gamepad (left stick move, right stick look, A jump, LS/LT sprint), gravity, jumping, steps up to 0.35 m, slopes up
to 45 degrees, sliding along walls, and the camera. Do NOT write your own movement code on top of it.
```lua
function on_start()
  cf.set_cursor_locked(true)
  -- third person: camera behind, model turns to where it walks, idle/walk/run/jump clips play by themselves
  cf.spawn_controller("player", {mode = "third", model = "models/hero_animated.glb", x = 0, y = 0, z = 6,
    anims = {idle = "idle", walk = "walk", run = "run", jump = "jump"}, speed = 4.5, sprint = 1.6, jump = 5.5})
  -- first person instead: cf.spawn_controller("player", {mode = "fps", x = 0, y = 0, z = 6})
end
function on_update(dt)
  local s = cf.controller_state("player")   -- nil on the very first frame
  if s and s.y < -20 then cf.set_position("player", 0, 1, 6) end   -- fell off the map
end
```
Options: height 1.8, radius 0.35, eye 1.68 (fps), gravity -18, step 0.35, slope 45, camera_distance 4, camera_height,
sensitivity 0.0025, invert_y, camera=false (your own camera), input=false (drive it from Lua), enabled=false (freeze),
model_yaw (default pi; use 0 if the model walks backwards). Change any of them later with `cf.controller_set`.
The capsule is the named entity ("player"); its model is "player_model" (use it for play_anim, set_color...).
NPC or cutscene: spawn with `input = false, camera = false`, then each frame
`cf.controller_input("npc", {x = 0, z = 1, sprint = false, jump = false})` (x = right, z = forward, relative to its yaw;
set the yaw with `cf.controller_set("npc", {yaw = a})`). Add `cf.find_path` to walk around walls.

## Animation blending and layers
- Walk/run by speed (own movement code): `local r = math.min(1, speed / 7)` then
  `cf.blend_anim("zombie_1", {walk = 1 - r, run = r})`. Call it again only when r changes by more than about 0.05.
- Upper body only (shoot or reload while the legs keep running):
  `cf.play_anim("player_model", "reload", {layer = "upper", loop = false, fade = 0.15})`.
  It hands the upper body back by itself when it ends; `cf.anim_finished("player_model", "upper")` is true then.
  Looping aim pose: `{layer = "upper", loop = true}`, stop with `cf.stop_anim("player_model", "upper", 0.2)`.
  The upper body is every bone under the top spine/chest bone. Guns and props have no spine: the layer plays on all of it.
- A normal `cf.play_anim` after a blend fades the blend out over its `fade` time.

## Volume settings menu (music and effects apart)
```lua
local VOL = cf.load_data("settings") or {music = 0.6, sfx = 1.0}
function on_start()
  cf.set_volume("music", VOL.music); cf.set_volume("sfx", VOL.sfx)
  cf.play_loop("music", "audio/theme_music.wav", 0.8, 1, "music")
end
local function change(bus, d)
  VOL[bus] = math.max(0, math.min(1, VOL[bus] + d))
  cf.set_volume(bus, VOL[bus])
  cf.save_data("settings", VOL)
  cf.ui_text("vol_" .. bus, {text = bus .. ": " .. math.floor(VOL[bus] * 100 + 0.5) .. "%"})
end
-- buttons: if cf.ui_clicked("music_up") then change("music", 0.1) end ... same for "sfx"
```
Every sound already playing follows the new volume at once. Sound effects need no bus (sfx is the default).

## Save games
`cf.save_data("save1", {wave = W.wave, score = S.score, guns = owned})` writes the table (numbers, strings, booleans,
nested tables) to the player's AppData; `cf.load_data("save1")` gives it back next time, or nil if there is none.
Save on wave end or in the pause menu, not every frame.
