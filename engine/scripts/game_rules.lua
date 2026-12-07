-- CodeForge Engine — Lua 5.4 Gameplay Rules & Mechanics
-- Hot-reloaded automatically when edited in CodeForge Studio!
-- Available globals injected by Rust (Bevy + Rapier3D):
--   cf.log(msg)
--   cf.set_position(entity_name, x, y, z)
--   cf.apply_impulse(entity_name, ix, iy, iz)
--   cf.set_rotation_y(entity_name, radians)
--   cf.get_time() -> seconds
--   cf.is_key_pressed("Space" | "W" | "A" | "S" | "D" | "E" | "F") -> bool

local state = {
    elapsed = 0.0,
    score = 0,
    wave = 1,
    bounce_timer = 0.0,
}

function on_start()
    cf.log("[Lua] CodeForge gameplay rules initialized! Wave " .. tostring(state.wave))
end

function on_update(dt)
    state.elapsed = state.elapsed + dt
    state.bounce_timer = state.bounce_timer + dt

    -- Smoothly spin any showcase / pickup entities
    cf.set_rotation_y("hero_prop", state.elapsed * 0.9)

    -- Press Space to launch the dynamic physics crate with a real Rapier3D impulse!
    if cf.is_key_pressed("Space") and state.bounce_timer > 0.35 then
        state.bounce_timer = 0.0
        state.score = state.score + 10
        cf.apply_impulse("physics_crate", 0.0, 7.5, 0.0)
        cf.log("[Lua] Rapier3D impulse applied! Score = " .. tostring(state.score))
    end
end

function on_collision(entity_a, entity_b)
    cf.log("[Lua] Collision: " .. tostring(entity_a) .. " <-> " .. tostring(entity_b))
end
