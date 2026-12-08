# CodeForge Engine: porting a game 1:1

## Porting a game 1:1 (for example from three.js)
Port one system at a time, in this order, testing each with engine_lua_smoke:
config/constants -> world/arena build -> player movement + camera -> weapons (viewmodel, fire, reload, ammo, sounds)
-> enemies (spawn, AI, damage, death anims) -> waves/score/XP -> pickups/power-ups -> HUD -> menus -> effects.
Keep the original numbers (speeds, damage, positions, colours, timings). Name modules after the original systems
(`config.lua`, `world.lua`, `player.lua`, `weapons.lua`, `enemies.lua`, `hud.lua`, `main.lua`).
After the arena and the HUD, compare an engine_screenshot with the reference picture.
Lessons from the DEADLINE port:
- Copy every number from the original; invented numbers had to be redone.
- Do only the step you were asked for.
- One module per system, under ~200 lines each (a whole game in one reply gets cut off).
- main.lua uses global functions (`function on_start()`), and the modules are `local M = {} ... return M`.
- JavaScript -> Luau: `Math.atan2(y, x)` -> `math.atan2(y, x)`, `Math.hypot` -> `math.sqrt(dx*dx + dz*dz)`,
  `Math.min/max/floor/abs` -> `math.*`, `arr[0]` -> `arr[1]` (tables start at 1), `arr.length` -> `#arr`, `!==` -> `~=`,
  `x += 1` stays `x += 1`, `continue` stays `continue`, `a ? b : c` -> `if a then b else c`, `a & b` -> `bit32.band(a, b)`,
  template strings -> backtick interpolation `` `wave {n}` ``.
- Only use files listed in assets/ (engine_list_assets). Never guess a model name.
- Bottom-of-screen UI uses `bottom` (not `top`). `#RRGGBBAA` colours work for see-through panels.
- Check clip names with `cf.get_anims(entity)` (Desert Eagle: `"equip"`/`"fire"`, not `"draw"`/`"shoot"`).

