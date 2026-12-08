<!-- words: lua luau gameplay rules player weapon enemy health damage score wave -->
# Rules: gameplay scripts (Luau)
- Tuning numbers live in ONE table at the top of the module (`local CONFIG = { move_speed = 6, max_health = 100 }`)
  or in a data module (`config.lua`), never scattered through the code. The playtester tunes the table, not the logic.
- Multiply every per-frame change by `dt` from `on_update(dt)`: speeds, timers, regen, cooldowns. A game that runs at
  144 fps must play like one at 30 fps.
- Systems talk through small shared tables or events (`events.emit("player_hit", dmg)`), not by reaching into each
  other's locals. The HUD reads state; it never changes game state.
- One module per system (player, weapons, enemies, waves, hud), each returning a table. Keep `local` everywhere; a
  stray global leaks between scripts.
- States are explicit: `state = "idle" | "chase" | "attack"` with a clear place where each change happens.
- Spawn in `on_start` or when an event happens; `on_update` only moves and updates. Reuse names, never spawn every frame.
- Keep logic testable: pure functions (damage, score, wave size) separate from cf.* calls, so `engine_lua_smoke`
  can check them headless.
- Luau, not Lua 5.4: `continue` instead of goto, `math.atan2(y, x)` for angles, `bit32.*` for bits, no `<const>`.
  Optional types on public functions (`function M.damage(hp: number, dmg: number): number`) document the module.
