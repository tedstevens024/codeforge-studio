-- =============================================================================
-- CodeForge native wave-survival gameplay - GENERATED from Map Maker level "__LEVEL__"
-- by generators/level_to_bevy.py (do not hand-edit: regenerating the level overwrites
-- this file; keep custom tweaks in your own module and require() it from on_start).
--
-- Gameplay data: data/__DATA_FILE__ (rules, zones, weapons, enemies, entity metadata).
-- Mirrors the browser runtime (web/js/engine/cf_runtime.js): rounds, zombie windows
-- with boards, runner chance, points, drops, buyable doors + zones, wall weapons,
-- perks, mystery crate, power, overcharger, shock traps, ammo crates, extraction,
-- health regen, second wind, HUD and restart.
-- =============================================================================

local DATA = cf.load_json("data/__DATA_FILE__") or {}
local G = DATA
local R = G.rules or {}
local ZOMBIES = (G.mode or "zombies") == "zombies" and G.entities and #(G.entities.spawners or {}) > 0

-- ---------------------------------------------------------------------------
-- state
-- ---------------------------------------------------------------------------
local S = {
	t = 0, round = 0, state = "break", breakT = 3, toSpawn = 0, spawnT = 1,
	power = false, over = false, won = false,
	points = R.start_points or 500,
	activeZones = {},
	instakill = 0, double = 0,
	box = nil, upgrading = nil,
	zombieN = 0,
}
local P = {
	health = R.player_health or 100, maxHealth = R.player_health or 100,
	lastHurt = -99, downs = 0, invuln = 0, dead = false,
	perks = {}, kills = 0, headshots = 0,
}
local BASE_SPEED = 4.6
local slots = {}
local cur = 1
local zombies = {}
local drops = {}
local spawners = {}
local doors = {}
local machines = {}      -- every script-spawned interactable: {kind, ent, pos, ...}
local lightsData = {}
local flickerNames = {}
local flickerT = 0
local msgText, msgT = "", 0
local SH, SW = 720, 1280
local player = nil

for _, z in ipairs((G.zones or {})) do
	if z.active_at_start then S.activeZones[z.id] = true end
end

-- Forward declarations: these sections call each other across the file
-- (stepZombie -> damagePlayer, killZombie -> spawnDrop, resetGame -> buildWorld).
local damagePlayer, spawnDrop, buildWorld

-- ---------------------------------------------------------------------------
-- small helpers
-- ---------------------------------------------------------------------------
local function fmt(n) return string.format("%d", math.floor((n or 0) + 0.5)) end
local function msg(text, secs) msgText = text or ""; msgT = secs or 2.5 end
local function canAfford(c) return S.points >= (c or 0) end
local function addPoints(n)
	n = n or 0
	if S.double > 0 and n > 0 then n *= 2 end
	S.points = math.max(0, S.points + n)
end
local function hexToNum(h)
	if type(h) == "number" then return h end
	local s = tostring(h or "#ffffff"):gsub("#", "")
	if #s ~= 6 then return 0xffffff end
	return tonumber(s, 16) or 0xffffff
end
local function dist2D(ax, az, bx, bz) local dx, dz = ax - bx, az - bz return math.sqrt(dx * dx + dz * dz) end
local function zoneName(id)
	for _, z in ipairs(G.zones or {}) do
		if z.id == id then return z.name or id end
	end
	return id
end
local function playerState()
	if not player then return 0, 0, 0 end
	local st = cf.controller_state(player) or {}
	return st.x or 0, st.y or 0, st.z or 0
end

-- ---------------------------------------------------------------------------
-- HUD (cf.ui_* like HTML; unchanged elements cost nothing)
-- ---------------------------------------------------------------------------
local function buildHud()
	SW, SH = cf.get_screen_size()
	cf.ui_text("hud_points", { left = 24, top = 20, font_size = 22, color = "#fbbf24", text = "" })
	cf.ui_text("hud_kills", { left = 24, top = 48, font_size = 14, color = "#9ca3af", text = "" })
	cf.ui_text("hud_round", { left = "50%", top = 18, translate = { "-50%", "0%" }, align = "center", font_size = 30, color = "#e5e7eb", text = "" })
	cf.ui_text("hud_power", { right = 24, top = 20, align = "right", font_size = 16, color = "#fde68a", text = "" })
	cf.ui_text("hud_perks", { right = 24, top = 44, align = "right", font_size = 13, color = "#e879f9", text = "" })
	cf.ui_text("hud_ammo", { right = 24, top = SH - 84, align = "right", font_size = 26, color = "#e5e7eb", text = "" })
	cf.ui_text("hud_weapon", { right = 24, top = SH - 110, align = "right", font_size = 14, color = "#9ca3af", text = "" })
	cf.ui_rect("hp_bg", { left = 24, top = SH - 46, w = 224, h = 18, bg = "#111827", opacity = 0.8, radius = 4 })
	cf.ui_rect("hp_fill", { left = 26, top = SH - 44, w = 220, h = 14, bg = "#22c55e", radius = 3 })
	cf.ui_text("hud_hp", { left = 30, top = SH - 44, font_size = 12, color = "#052e16", text = "" })
	cf.ui_rect("cross_h", { left = "50%", top = "50%", translate = { "-50%", "-50%" }, w = 10, h = 2, bg = "#ffffff", opacity = 0.75 })
	cf.ui_rect("cross_v", { left = "50%", top = "50%", translate = { "-50%", "-50%" }, w = 2, h = 10, bg = "#ffffff", opacity = 0.75 })
	cf.ui_text("hud_hit", { left = "50%", top = "47%", translate = { "-50%", "-0%" }, align = "center", font_size = 22, color = "#ffffff", text = "", visible = false })
	cf.ui_text("hud_prompt", { left = "50%", top = "64%", translate = { "-50%", "0%" }, align = "center", font_size = 18, color = "#ffd28a", text = "" })
	cf.ui_text("hud_msg", { left = "50%", top = "30%", translate = { "-50%", "0%" }, align = "center", font_size = 26, color = "#fef3c7", text = "" })
	cf.ui_text("hud_box", { left = "50%", top = "40%", translate = { "-50%", "0%" }, align = "center", font_size = 24, color = "#93c5fd", text = "", visible = false })
	cf.ui_rect("ovl_bg", { left = 0, top = 0, w = SW, h = SH, bg = "#000000", opacity = 0.74, visible = false })
	cf.ui_text("ovl_title", { left = "50%", top = "38%", translate = { "-50%", "0%" }, align = "center", font_size = 54, color = "#ef4444", text = "", visible = false })
	cf.ui_text("ovl_sub", { left = "50%", top = "52%", translate = { "-50%", "0%" }, align = "center", font_size = 20, color = "#e5e7eb", text = "", visible = false })
end

local function updateHud()
	local w = slots[cur]
	if ZOMBIES then
		cf.ui("hud_points", { text = "POINTS " .. fmt(S.points) })
		cf.ui("hud_kills", { text = "KILLS " .. fmt(P.kills) .. "   HEADSHOTS " .. fmt(P.headshots) })
		if S.round > 0 then
			cf.ui("hud_round", { text = "ROUND " .. fmt(S.round) })
		elseif S.state == "break" and S.breakT > 0 then
			cf.ui("hud_round", { text = "FIRST WAVE IN " .. fmt(math.ceil(S.breakT)) })
		else
			cf.ui("hud_round", { text = "" })
		end
	else
		cf.ui("hud_points", { text = "EXPLORE MODE" })
		cf.ui("hud_kills", { text = G.level or "" })
		cf.ui("hud_round", { text = "" })
	end
	cf.ui("hud_power", { text = (G.entities and G.entities.power_switches and #G.entities.power_switches > 0)
		and ("POWER  " .. (S.power and "ON" or "OFF")) or "" })
	local perkLabels = {}
	for pid in pairs(P.perks) do
		local info = (G.perks or {})[pid]
		table.insert(perkLabels, info and info.label or pid)
	end
	cf.ui("hud_perks", { text = table.concat(perkLabels, "  |  ") })
	if w then
		local def = w.def or {}
		cf.ui("hud_weapon", { text = (def.name or w.id) .. (w.upgraded and "  [PACK-A-PUNCH'D]" or "") })
		if w.reloading > 0 then
			cf.ui("hud_ammo", { text = "RELOADING", color = "#fbbf24" })
		else
			cf.ui("hud_ammo", { text = fmt(w.mag) .. " / " .. fmt(w.reserve), color = "#e5e7eb" })
		end
	else
		cf.ui("hud_weapon", { text = "" })
		cf.ui("hud_ammo", { text = "" })
	end
	local pct = math.clamp(P.health / math.max(1, P.maxHealth), 0, 1)
	cf.ui("hp_fill", { w = math.max(0, 220 * pct), bg = pct > 0.5 and "#22c55e" or (pct > 0.25 and "#f59e0b" or "#ef4444") })
	cf.ui("hud_hp", { text = fmt(math.ceil(P.health)) .. " / " .. fmt(P.maxHealth) })
	if msgT > 0 then
		cf.ui("hud_msg", { text = msgText, visible = true })
	else
		cf.ui("hud_msg", { text = "", visible = false })
	end
end

local hitMarkT = 0
local function hitmarker(head)
	hitMarkT = 0.09
	cf.ui("hud_hit", { text = head and "+" or "x", color = head and "#ef4444" or "#ffffff", visible = true })
end

-- ---------------------------------------------------------------------------
-- weapons
-- ---------------------------------------------------------------------------
local function weaponDef(id)
	for _, w in ipairs(G.weapons or {}) do
		if w.id == id then return w end
	end
	return nil
end

local function equip()
	local w = slots[cur]
	if not w then return end
	local model = w.def and w.def.model_glb or ""
	if model and model ~= "" then
		pcall(cf.set_weapon_model, model)
	end
	updateHud()
end

local function giveWeapon(id, silent)
	local def = weaponDef(id)
	if not def then
		if not silent then cf.log("unknown weapon id: " .. tostring(id)) end
		return nil
	end
	for i, w in ipairs(slots) do
		if w.id == id then
			w.mag = w.def.mag
			w.reserve = w.def.maxReserve
			w.reloading = 0
			cur = i
			equip()
			return w
		end
	end
	local w = { id = id, def = def, mag = def.mag, reserve = def.reserve or 0, maxReserve = def.reserve or 0, upgraded = false, reloading = 0, cooldown = 0 }
	table.insert(slots, w)
	cur = #slots
	equip()
	if not silent then msg(def.name or id, 1.5) end
	return w
end

local function currentWeapon() return slots[cur] end

local function startReload()
	local w = currentWeapon()
	if not w or w.reloading > 0 then return end
	local def = w.def
	if w.mag >= (def.mag or 0) or w.reserve <= 0 then return end
	local mult = P.perks.quick_hands and 0.5 or 1
	w.reloading = (def.reload or 2) * mult
end

local function finishReload(w)
	local def = w.def
	local need = (def.mag or 0) - w.mag
	local take = math.min(need, w.reserve)
	w.mag += take
	w.reserve -= take
	w.reloading = 0
end

-- ---------------------------------------------------------------------------
-- zombies
-- ---------------------------------------------------------------------------
local function zombieHealth(round)
	local base = R.zombie_health_base or 150
	local per = R.zombie_health_per_round or 100
	return base + per * (round - 1)
end

local function pickEnemyType(round)
	local pool, total = {}, 0
	for _, et in ipairs(G.enemies or {}) do
		if (et.from_round or 1) <= round then
			local wt = math.max(0, et.weight or 1)
			table.insert(pool, { et = et, w = wt })
			total += wt
		end
	end
	if total <= 0 then
		for _, et in ipairs(G.enemies or {}) do
			table.insert(pool, { et = et, w = 1 })
			total += 1
		end
	end
	if total <= 0 then return nil end
	local roll = math.random() * total
	for _, entry in ipairs(pool) do
		roll -= entry.w
		if roll <= 0 then return entry.et end
	end
	return pool[#pool].et
end

local function spawnZombie()
	local active = {}
	for _, s in ipairs(spawners) do
		if S.activeZones[s.zone] then table.insert(active, s) end
	end
	if #active == 0 then active = spawners end
	if #active == 0 then return end
	local s = active[math.random(#active)]
	local et = pickEnemyType(S.round)
	if not et then return end
	S.zombieN += 1
	local name = "zombie_" .. S.zombieN
	local scale = et.scale or 1
	local h = 1.8 * scale
	local runChance = 0
	local runFrom = R.run_from_round or 4
	if S.round >= runFrom then
		runChance = math.min(0.85, 0.15 * (S.round - runFrom + 1))
	end
	local runner = math.random() < runChance
	local speed = (runner and (R.run_speed or 3.6) or (R.zombie_speed or 1.6)) * (et.speed_mult or 1) * (0.9 + math.random() * 0.2)
	local model = et.model_glb or ""
	local opts = { x = s.outside.x, y = s.y, z = s.outside.z, ry = s.rotY, physics = "none", hit = true }
	if model ~= "" then
		opts.model = model
		opts.fit_height = h
		opts.ground = true
		opts.anim = "walk"
		opts.anim_loop = true
	else
		opts.kind = "capsule"
		opts.radius = 0.35 * scale
		opts.height = h
		opts.color = et.color or "#6b7f5a"
		opts.y = s.y + h / 2
	end
	local ok, nm = pcall(cf.spawn, name, opts)
	if not ok or not nm then return end
	-- break a board off the window every time something climbs through
	if s.boards > 0 then
		s.boards -= 1
		local bn = s.boardNames[s.boards + 1]
		if bn then pcall(cf.despawn, bn) end
	end
	table.insert(zombies, {
		name = name, et = et, spawner = s, hp = zombieHealth(S.round) * (et.health_mult or 1),
		maxHp = zombieHealth(S.round) * (et.health_mult or 1),
		speed = speed, scale = scale, h = h, footY = s.y,
		x = s.outside.x, z = s.outside.z, rotY = s.rotY,
		stage = "window", target = { x = s.window.x, z = s.window.z },
		pathT = 0, path = nil, attackT = 0, dead = false, deadT = 0, fall = 0,
		glb = model ~= "",
	})
end

local function killZombie(z, head, quiet)
	if z.dead then return end
	z.dead = true
	z.deadT = 3.5
	P.kills += 1
	if head then P.headshots += 1 end
	if not quiet then
		addPoints(head and (R.headshot_points or 100) or (R.kill_points or 60))
	end
	if z.glb then
		pcall(cf.play_anim, z.name, "death", { loop = false })
	else
		z.fall = 0.0001
	end
	if math.random() < (R.drop_chance or 0.03) then
		spawnDrop(z.x, z.footY, z.z)
	end
end

local function damageZombie(z, dmg, head)
	if z.dead then return end
	z.hp -= dmg
	if S.instakill > 0 then
		z.hp = 0
	end
	if z.hp <= 0 then
		killZombie(z, head, false)
	end
end

local function stepZombie(z, dt)
	if z.dead then
		z.deadT -= dt
		if z.fall > 0 and z.fall < 1 then
			z.fall = math.min(1, z.fall + dt * 3)
			pcall(cf.set_rotation, z.name, -z.fall * math.pi / 2, z.rotY, 0)
		end
		if z.deadT < 1 then
			local _, y, _2 = cf.get_position(z.name)
			pcall(cf.set_position, z.name, z.x, (y or 0) - dt * 0.6, z.z)
		end
		if z.deadT <= 0 then
			pcall(cf.despawn, z.name)
			z.gone = true
		end
		return
	end
	local px, _, pz = playerState()
	local dToPlayer = dist2D(z.x, z.z, px, pz)
	-- windows: walk outside -> window -> inside, then chase
	if z.stage == "window" then
		if dist2D(z.x, z.z, z.target.x, z.target.z) < 0.45 then
			z.stage = "inside"
			local s = z.spawner
			if s then z.target = { x = s.inside.x, z = s.inside.z } end
		end
	elseif z.stage == "inside" then
		if dist2D(z.x, z.z, z.target.x, z.target.z) < 0.6 then
			z.stage = "chase"
			z.path = nil
		end
	end
	if z.stage == "chase" and dToPlayer < 1.7 then
		z.attackT -= dt
		if z.attackT <= 0 then
			z.attackT = 1.0
			damagePlayer(z.et.damage or 30)
		end
		return
	end
	-- movement target
	local tx, tz = px, pz
	if z.stage ~= "chase" then
		tx, tz = z.target.x, z.target.z
	else
		z.pathT -= dt
		if z.pathT <= 0 then
			z.pathT = 0.5 + math.random() * 0.2
			local ok, path = pcall(cf.find_path, z.x, z.z, px, pz, { radius = 0.35, ignore = { "zombie_" } })
			if ok and type(path) == "table" and #path > 0 then
				z.path = path
			else
				z.path = nil
			end
		end
		if z.path and #z.path > 0 then
			tx, tz = z.path[1].x, z.path[1].z
			if dist2D(z.x, z.z, tx, tz) < 0.4 then
				table.remove(z.path, 1)
				if #z.path > 0 then tx, tz = z.path[1].x, z.path[1].z end
			end
		end
	end
	local dx, dz = tx - z.x, tz - z.z
	local len = math.sqrt(dx * dx + dz * dz)
	if len > 0.05 then
		local step = math.min(len, z.speed * dt)
		local nx, nz = dx / len, dz / len
		-- cheap wall slide: never walk straight into scenery (try right, then left)
		local ahead = { pcall(cf.raycast, z.x, z.footY + 1.0, z.z, nx, 0, nz, 0.55, nil) }
		if ahead[1] and ahead[2] then
			local right = { pcall(cf.raycast, z.x, z.footY + 1.0, z.z, -nz, 0, nx, 0.5, nil) }
			if right[1] and right[2] then
				local left = { pcall(cf.raycast, z.x, z.footY + 1.0, z.z, nz, 0, -nx, 0.5, nil) }
				if left[1] and left[2] then
					nx, nz = 0, 0
				else
					nx, nz = nz, -nx
				end
			else
				nx, nz = -nz, nx
			end
		end
		z.x += nx * step
		z.z += nz * step
		if nx ~= 0 or nz ~= 0 then z.rotY = math.atan2(nx, nz) end
	end
	pcall(cf.set_position, z.name, z.x, z.footY + (z.glb and 0 or z.h / 2), z.z)
	pcall(cf.set_rotation_y, z.name, z.rotY)
end

-- ---------------------------------------------------------------------------
-- drops (ammo cache / one shot / double cash / shockwave)
-- ---------------------------------------------------------------------------
local DROP_TYPES = {
	{ id = "ammo", label = "AMMO CACHE", color = "#fbbf24" },
	{ id = "instakill", label = "ONE SHOT", color = "#f87171" },
	{ id = "double", label = "DOUBLE CASH", color = "#4ade80" },
	{ id = "blast", label = "SHOCKWAVE", color = "#60a5fa" },
}

spawnDrop = function(x, y, z)
	local d = DROP_TYPES[math.random(#DROP_TYPES)]
	S.zombieN += 1
	local name = "drop_" .. S.zombieN
	local nm = cf.spawn(name, {
		kind = "sphere", radius = 0.28, x = x, y = y + 0.9, z = z,
		color = hexToNum(d.color), emissive = hexToNum(d.color), emissive_strength = 1.4,
		unlit = true, additive = true, physics = "none", hit = false,
	})
	if not nm then return end
	table.insert(drops, { name = nm, d = d, x = x, y = y + 0.9, z = z, t = 25, bob = math.random() * 6 })
end

local function takeDrop(dr)
	msg(dr.d.label, 1.8)
	if dr.d.id == "ammo" then
		for _, w in ipairs(slots) do
			w.reserve = w.maxReserve
			w.mag = w.def.mag
			w.reloading = 0
		end
	elseif dr.d.id == "instakill" then
		S.instakill = 30
	elseif dr.d.id == "double" then
		S.double = 30
	elseif dr.d.id == "blast" then
		for _, z in ipairs(zombies) do
			if not z.dead then killZombie(z, false, true) end
		end
		addPoints(400)
	end
	pcall(cf.despawn, dr.name)
	dr.gone = true
	updateHud()
end

-- ---------------------------------------------------------------------------
-- shooting
-- ---------------------------------------------------------------------------
local function shoot()
	local w = currentWeapon()
	if not w or w.reloading > 0 or P.dead then return end
	if w.mag <= 0 then
		if w.reserve > 0 then startReload() end
		return
	end
	local def = w.def
	w.mag -= 1
	w.cooldown = 1 / math.max(0.5, (def.rate or 4) * (P.perks.rapid_fire and 1.33 or 1))
	local cx, cy, cz, fx, fy, fz = cf.get_camera()
	-- camera basis: right = normalize(cross(fwd, worldUp)) = (-fz, 0, fx); up = cross(right, fwd)
	local rx, rz = -fz, fx
	local rl = math.sqrt(rx * rx + rz * rz)
	if rl > 0.0001 then rx, rz = rx / rl, rz / rl else rx, rz = 1, 0 end
	local ux, uy, uz = -rz * fy, rz * fx - rx * fz, rx * fy
	local pellets = def.pellets or 1
	local spread = def.spread or 0.02
	local dmg = def.damage or 10
	local hitAny, hitHead = false, false
	for _ = 1, pellets do
		local jx, jy, jz = (math.random() - 0.5) * 2, (math.random() - 0.5) * 2, (math.random() - 0.5) * 2
		local sx = fx + (rx * jx + ux * jy) * spread
		local sy = fy + (uy * jy) * spread
		local sz = fz + (rz * jx + uz * jy) * spread
		local sl = math.sqrt(sx * sx + sy * sy + sz * sz)
		if sl > 0.0001 then sx, sy, sz = sx / sl, sy / sl, sz / sl end
		local res = { pcall(cf.raycast, cx, cy, cz, sx, sy, sz, 150, nil) }
		if res[1] and res[2] then
			local nm, dist, hx, hy, hz, part = res[2], res[3], res[4], res[5], res[6], res[7]
			if type(nm) == "string" and string.sub(nm, 1, 7) == "zombie" then
				local head = type(part) == "string" and string.find(string.lower(part), "head", 1, true) ~= nil
				for _, z in ipairs(zombies) do
					if z.name == nm and not z.dead then
						damageZombie(z, dmg, head)
						hitAny, hitHead = true, hitHead or head
						-- blood puff
						cf.spawn(nil, {
							kind = "sphere", radius = 0.16, x = hx, y = hy, z = hz,
							color = 0x7f1d1d, physics = "none", hit = false,
							particle = { vel = { x = 0, y = 1.5, z = 0 }, gravity = 9, life = 0.35, shrink = true, fade = true },
						})
						break
					end
				end
			end
		end
	end
	if hitAny then hitmarker(hitHead) end
	pcall(cf.weapon_kick, 0.35 + spread * 6)
	updateHud()
end

-- ---------------------------------------------------------------------------
-- player damage / death / win / restart
-- ---------------------------------------------------------------------------
damagePlayer = function(d)
	if P.dead or P.invuln > 0 or S.over then return end
	P.health -= d
	P.lastHurt = S.t
	if P.health <= 0 then
		if P.perks.second_wind and P.downs == 0 then
			P.downs += 1
			P.health = P.maxHealth
			P.invuln = 3
			msg("SECOND WIND", 2)
			return
		end
		P.health = 0
		P.dead = true
		S.over = true
		cf.ui("ovl_bg", { visible = true })
		cf.ui("ovl_title", { text = "GAME OVER", color = "#ef4444", visible = true })
		cf.ui("ovl_sub", { text = "You survived " .. fmt(S.round) .. (S.round == 1 and " round" or " rounds") .. "  -  press R to restart", visible = true })
	end
	updateHud()
end

local function win(title)
	if S.over then return end
	S.over = true
	S.won = true
	cf.ui("ovl_bg", { visible = true })
	cf.ui("ovl_title", { text = title or "EXTRACTED", color = "#4ade80", visible = true })
	cf.ui("ovl_sub", { text = "Points " .. fmt(S.points) .. "  -  kills " .. fmt(P.kills) .. "  -  press R to play again", visible = true })
end

local function spawnDoorVisual(d)
	if d.asset_glb and d.asset_glb ~= "" then
		cf.spawn(d.name, {
			model = d.asset_glb, x = d.pos[1], y = d.pos[2], z = d.pos[3], ry = d.rot_y,
			fit_height = d.height, fit_max = d.width + 0.2, ground = true,
			physics = "static", hit = true,
		})
	else
		cf.spawn(d.name, {
			kind = "box", x = d.pos[1], y = d.pos[2] + d.height / 2, z = d.pos[3], ry = d.rot_y,
			w = d.width, h = d.height, d = d.depth, color = 0x6b4a2f,
			physics = "static", hit = true,
		})
	end
end

local function resetGame()
	for _, z in ipairs(zombies) do pcall(cf.despawn, z.name) end
	zombies = {}
	for _, dr in ipairs(drops) do pcall(cf.despawn, dr.name) end
	drops = {}
	for _, m in ipairs(machines) do
		if m.kind == "spawner" then
			for _, bn in ipairs(m.boardNames or {}) do pcall(cf.despawn, bn) end
		elseif m.visualNames then
			for _, vn in ipairs(m.visualNames) do pcall(cf.despawn, vn) end
		end
	end
	machines = {}
	spawners = {}
	for _, d in ipairs(doors) do
		d.open = false
		pcall(cf.despawn, d.name)
		spawnDoorVisual(d)
	end
	doors = {}
	slots = {}
	cur = 1
	P.health = P.maxHealth
	P.dead = false
	P.downs = 0
	P.invuln = 0
	P.lastHurt = -99
	P.perks = {}
	P.kills = 0
	P.headshots = 0
	S.round = 0
	S.state = "break"
	S.breakT = 3
	S.toSpawn = 0
	S.spawnT = 1
	S.power = false
	S.over = false
	S.won = false
	S.points = R.start_points or 500
	S.instakill = 0
	S.double = 0
	S.box = nil
	S.upgrading = nil
	S.activeZones = {}
	for _, z in ipairs(G.zones or {}) do
		if z.active_at_start then S.activeZones[z.id] = true end
	end
	for _, L in ipairs(lightsData) do
		pcall(cf.set_light, L.name, L.base, hexToNum(L.hex), L.range)
	end
	if G.ambient then
		pcall(cf.set_ambient, hexToNum(G.ambient.hex), G.ambient.brightness)
	end
	if player then
		pcall(cf.controller_set, player, { speed = BASE_SPEED })
		local sp = G.spawn or { x = 0, y = 0, z = 6 }
		pcall(cf.set_position, player, sp.x, sp.y + 0.1, sp.z)
	end
	buildWorld()
	giveWeapon(R.start_weapon or "pistol", true)
	cf.ui("ovl_bg", { visible = false })
	cf.ui("ovl_title", { visible = false })
	cf.ui("ovl_sub", { visible = false })
	cf.ui("hud_box", { visible = false })
	msgT = 0
	msg(ZOMBIES and "Survive" or "Explore", 2)
	updateHud()
end

-- ---------------------------------------------------------------------------
-- world building (script-owned visuals for gameplay entities)
-- ---------------------------------------------------------------------------
local function addBox(parentList, name, opts)
	local nm = cf.spawn(name, opts)
	if nm then table.insert(parentList, nm) end
	return nm
end

local function buildSpawner(i, e)
	local x, y, z = e.pos[1], e.pos[2], e.pos[3]
	local ry = e.rot_y or 0
	local fx, fz = math.sin(ry), math.cos(ry)
	local outside = e.outside or 3
	local boards = math.max(1, e.boards or 5)
	local boardNames = {}
	for j = 1, boards do
		local by = y + 0.95 + (j - 1) * 0.24
		local tilt = (j % 2 == 0 and 1 or -1) * 0.12
		local bn = cf.spawn(("spn%d_board%d"):format(i, j), {
			kind = "box", x = x, y = by, z = z, ry = ry, rz = tilt,
			w = 1.7, h = 0.16, d = 0.06, color = 0x7a5a3a,
			physics = "none", hit = false,
		})
		if bn then table.insert(boardNames, bn) end
	end
	table.insert(spawners, {
		zone = e.zone or "start", boards = boards, maxBoards = boards, boardNames = boardNames,
		x = x, y = y, z = z, rotY = ry,
		outside = { x = x - fx * outside, z = z - fz * outside },
		window = { x = x - fx * 0.7, z = z - fz * 0.7 },
		inside = { x = x + fx * 0.9, z = z + fz * 0.9 },
	})
	table.insert(machines, { kind = "spawner", ent = e, x = x, y = y, z = z, boardNames = boardNames })
end

local function buildMachine(kind, e, colorHex, solid, buildFn)
	local x, y, z = e.pos[1], e.pos[2], e.pos[3]
	local ry = e.rot_y or 0
	local names = {}
	if e.asset_glb and e.asset_glb ~= "" then
		local fitTable = { mystery_box = 0.9, perk = 2.0, power_switch = 1.0, upgrade_machine = 2.2 }
		local fmaxTable = { mystery_box = 2.0, perk = 1.4, power_switch = 1.0, upgrade_machine = 2.0 }
		local fit = fitTable[kind] or 1.5
		local fmax = fmaxTable[kind] or 1.6
		addBox(names, kind .. "_" .. (e.name or "m"), {
			model = e.asset_glb, x = x, y = y, z = z, ry = ry,
			fit_height = fit, fit_max = fmax, ground = true,
			physics = solid and "static" or "none", hit = true,
		})
	else
		buildFn(names, x, y, z, ry, colorHex)
	end
	table.insert(machines, { kind = kind, ent = e, x = x, y = y, z = z, visualNames = names })
end

buildWorld = function()
	lightsData = {}
	-- doors (visuals already live in the scene; track them for buying/despawning)
	for _, d in ipairs((G.entities or {}).doors or {}) do
		d.open = false
		table.insert(doors, d)
	end
	for i, e in ipairs((G.entities or {}).spawners or {}) do
		buildSpawner(i, e)
	end
	for _, e in ipairs((G.entities or {}).wall_buys or {}) do
		local x, y, z = e.pos[1], e.pos[2], e.pos[3]
		local names = {}
		addBox(names, "wb_panel_" .. e.name, {
			kind = "box", x = x, y = y + 1.5, z = z, ry = e.rot_y or 0,
			w = 1.4, h = 0.7, d = 0.06, color = 0x1f2937, emissive = 0x374151, emissive_strength = 0.4,
			physics = "none", hit = false,
		})
		table.insert(machines, { kind = "wall_buy", ent = e, x = x, y = y, z = z, visualNames = names })
	end
	for _, e in ipairs((G.entities or {}).perks or {}) do
		local info = (G.perks or {})[e.perk] or {}
		local col = hexToNum(info.color or "#e879f9")
		buildMachine("perk", e, col, true, function(names, x, y, z, ry)
			addBox(names, "perk_body_" .. e.name, {
				kind = "box", x = x, y = y + 1.0, z = z, ry = ry,
				w = 0.9, h = 2.0, d = 0.8, color = col * 0.55, roughness = 0.6,
				physics = "static", hit = true,
			})
			addBox(names, "perk_glow_" .. e.name, {
				kind = "box", x = x + math.sin(ry) * 0.42, y = y + 1.55, z = z + math.cos(ry) * 0.42, ry = ry,
				w = 0.7, h = 0.35, d = 0.04, color = col, emissive = col, emissive_strength = 1.2,
				physics = "none", hit = false,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).mystery_boxes or {}) do
		buildMachine("mystery_box", e, 0x5b3d22, true, function(names, x, y, z, ry)
			addBox(names, "crate_" .. e.name, {
				kind = "box", x = x, y = y + 0.4, z = z, ry = ry,
				w = 1.8, h = 0.8, d = 0.8, color = 0x5b3d22, roughness = 0.8,
				physics = "static", hit = true,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).power_switches or {}) do
		buildMachine("power_switch", e, 0xfacc15, false, function(names, x, y, z, ry)
			addBox(names, "ps_box_" .. e.name, {
				kind = "box", x = x, y = y + 1.0, z = z, ry = ry,
				w = 0.6, h = 0.9, d = 0.15, color = 0x374151,
				physics = "none", hit = false,
			})
			addBox(names, "ps_lever_" .. e.name, {
				kind = "box", x = x + math.sin(ry) * 0.12, y = y + 1.15, z = z + math.cos(ry) * 0.12, ry = ry,
				w = 0.08, h = 0.45, d = 0.08, color = 0xfacc15, emissive = 0xfacc15, emissive_strength = 0.5,
				physics = "none", hit = false,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).upgrade_machines or {}) do
		buildMachine("upgrade_machine", e, 0x6d28d9, true, function(names, x, y, z, ry)
			addBox(names, "oc_body_" .. e.name, {
				kind = "box", x = x, y = y + 0.7, z = z, ry = ry,
				w = 1.6, h = 1.4, d = 1.0, color = 0x3b2a55,
				physics = "static", hit = true,
			})
			addBox(names, "oc_top_" .. e.name, {
				kind = "box", x = x, y = y + 1.8, z = z, ry = ry,
				w = 1.0, h = 0.8, d = 0.7, color = 0x6d28d9, emissive = 0x4c1d95, emissive_strength = 0.8,
				physics = "none", hit = false,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).ammo_crates or {}) do
		buildMachine("ammo_crate", e, 0x3f4a2a, true, function(names, x, y, z, ry)
			addBox(names, "ammo_" .. e.name, {
				kind = "box", x = x, y = y + 0.25, z = z, ry = ry,
				w = 0.9, h = 0.5, d = 0.6, color = 0x3f4a2a,
				physics = "static", hit = true,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).exits or {}) do
		buildMachine("exit", e, 0x4ade80, true, function(names, x, y, z, ry)
			addBox(names, "exit_box_" .. e.name, {
				kind = "box", x = x, y = y + 0.55, z = z, ry = ry,
				w = 0.5, h = 1.1, d = 0.4, color = 0x166534,
				physics = "static", hit = true,
			})
			addBox(names, "exit_beacon_" .. e.name, {
				kind = "sphere", radius = 0.12, x = x, y = y + 1.25, z = z,
				color = 0x4ade80, emissive = 0x4ade80, emissive_strength = 1.6, unlit = true, additive = true,
				physics = "none", hit = false,
			})
		end)
	end
	for _, e in ipairs((G.entities or {}).traps or {}) do
		local x, y, z = e.pos[1], e.pos[2], e.pos[3]
		local ry = e.rot_y or 0
		local tw, td = e.width or 3, e.depth or 3
		local names = {}
		addBox(names, "trap_pad_" .. e.name, {
			kind = "box", x = x, y = y + 0.03, z = z, ry = ry,
			w = tw, h = 0.06, d = td, color = 0x1f2937, emissive = 0x22d3ee, emissive_strength = 0.5,
			physics = "none", hit = false,
		})
		addBox(names, "trap_sw_" .. e.name, {
			kind = "box", x = x - math.sin(ry) * (td / 2 + 0.1), y = y + 1.1, z = z - math.cos(ry) * (td / 2 + 0.1), ry = ry,
			w = 0.3, h = 0.5, d = 0.15, color = 0x0e7490, emissive = 0x22d3ee, emissive_strength = 0.6,
			physics = "none", hit = false,
		})
		table.insert(machines, { kind = "trap", ent = e, x = x, y = y, z = z, rotY = ry, w = tw, d = td, activeT = 0, cooldownT = 0, cooldown = e.cooldown or 40, visualNames = names })
	end
	for _, L in ipairs((G.entities or {}).lights or {}) do
		table.insert(lightsData, { name = L.name, base = L.base, hex = L.hex or "#ffd9a0", range = L.range })
	end
	flickerNames = (G.entities or {}).flicker_lights or {}
end

-- ---------------------------------------------------------------------------
-- interaction
-- ---------------------------------------------------------------------------
local function nearestInteractable(px, pz)
	local best, bestD = nil, 2.6
	for _, d in ipairs(doors) do
		if not d.open then
			local dd = dist2D(px, pz, d.pos[1], d.pos[3])
			if dd < bestD then best, bestD = { kind = "door", d = d }, dd end
		end
	end
	for _, m in ipairs(machines) do
		if m.kind ~= "spawner" then
			local dd = dist2D(px, pz, m.x, m.z)
			if dd < bestD then best, bestD = { kind = m.kind, m = m, e = m.ent }, dd end
		end
	end
	return best
end

local function promptFor(it)
	if not it then return "" end
	if it.kind == "door" then
		local d = it.d
		if not canAfford(d.cost) then return d.label .. " - need " .. fmt(d.cost) end
		return "[E] Open " .. d.label .. " - " .. fmt(d.cost)
	end
	local e = it.e
	local needPower = e.requires_power and not S.power
	local label = ({
		wall_buy = "Buy weapon", perk = "Buy perk", mystery_box = "Mystery Crate",
		power_switch = "Power Switch", upgrade_machine = "Overcharger",
		trap = "Shock Trap", ammo_crate = "Ammo Crate", exit = e.label or "Extraction",
	})[it.kind] or it.kind
	if needPower then return label .. " - requires power" end
	if e.cost and e.cost > 0 and not canAfford(e.cost) then return label .. " - need " .. fmt(e.cost) end
	return "[E] " .. label .. (e.cost and e.cost > 0 and (" - " .. fmt(e.cost)) or "")
end

local function interact()
	if S.over or not ZOMBIES then return end
	local px, _, pz = playerState()
	local it = nearestInteractable(px, pz)
	if not it then return end
	local e = it.e
	local needPower = e and e.requires_power and not S.power

	if it.kind == "door" then
		local d = it.d
		if not canAfford(d.cost) then return end
		addPoints(-d.cost)
		d.open = true
		pcall(cf.despawn, d.name)
		if d.opens_zone and d.opens_zone ~= "" then
			S.activeZones[d.opens_zone] = true
			msg(zoneName(d.opens_zone) .. " is open", 1.6)
		else
			msg("Door opened", 1.2)
		end
		return
	end
	if not e then return end

	if it.kind == "wall_buy" then
		local def = weaponDef(e.weapon)
		if not def then return end
		local owned = nil
		for _, w in ipairs(slots) do
			if w.id == e.weapon then owned = w end
		end
		if owned then
			if owned.reserve >= owned.maxReserve then return end
			local c = math.floor((e.cost or 0) / 2)
			if not canAfford(c) then return end
			addPoints(-c)
			owned.reserve = owned.maxReserve
			owned.mag = owned.def.mag
			owned.reloading = 0
			msg("Ammo restocked", 1.2)
		else
			if not canAfford(e.cost or 0) then return end
			addPoints(-(e.cost or 0))
			giveWeapon(e.weapon)
		end
	elseif it.kind == "perk" then
		if needPower or P.perks[e.perk] or not canAfford(e.cost or 0) then return end
		addPoints(-(e.cost or 0))
		P.perks[e.perk] = true
		if e.perk == "iron_hide" then
			P.maxHealth = 250
			P.health = 250
		elseif e.perk == "fleet_foot" and player then
			pcall(cf.controller_set, player, { speed = BASE_SPEED * 1.2 })
		end
		local info = (G.perks or {})[e.perk] or {}
		msg(info.label or e.perk, 1.5)
	elseif it.kind == "mystery_box" then
		if S.box and S.box.m == it.m then
			if S.box.ready then
				giveWeapon(S.box.w.id)
				cf.ui("hud_box", { visible = false })
				S.box = nil
			end
			return
		end
		if S.box or not canAfford(e.cost or 0) then return end
		local pool = {}
		for _, w in ipairs(G.weapons or {}) do
			if w.in_box then
				local owned = false
				for _, s in ipairs(slots) do
					if s.id == w.id then owned = true end
				end
				if not owned then table.insert(pool, w) end
			end
		end
		if #pool == 0 then
			msg("The crate is empty", 1.5)
			return
		end
		addPoints(-(e.cost or 0))
		S.box = { m = it.m, pool = pool, t = 0, ready = false, w = pool[1], rollT = 0 }
	elseif it.kind == "power_switch" then
		if S.power then return end
		S.power = true
		msg("The power is on", 2.5)
		for _, L in ipairs(lightsData) do
			pcall(cf.set_light, L.name, L.base * 1.6, hexToNum(L.hex), L.range)
		end
		if G.ambient then
			pcall(cf.set_ambient, hexToNum(G.ambient.hex), G.ambient.brightness * 1.4)
		end
	elseif it.kind == "upgrade_machine" then
		if needPower then return end
		if S.upgrading then
			if S.upgrading.ready then
				msg(S.upgrading.w.def.name .. " upgraded!", 2)
				S.upgrading = nil
			end
			return
		end
		local w = currentWeapon()
		if not w or w.upgraded or not canAfford(e.cost or 0) then return end
		addPoints(-(e.cost or 0))
		w.upgraded = true
		w.def = {
			id = w.def.id, name = w.def.name, damage = (w.def.damage or 10) * 2,
			rate = w.def.rate, mag = math.floor((w.def.mag or 8) * 1.5),
			reserve = math.floor((w.def.reserve or 0) * 1.5), reload = w.def.reload,
			spread = w.def.spread, pellets = w.def.pellets, auto = w.def.auto,
			model_glb = w.def.model_glb, in_box = w.def.in_box, cost = 0,
		}
		w.mag = w.def.mag
		w.maxReserve = w.def.reserve
		w.reserve = w.def.reserve
		S.upgrading = { w = w, t = 3, ready = false }
		msg("Overcharging...", 1.5)
	elseif it.kind == "trap" then
		local m = it.m
		if needPower or m.activeT > 0 or m.cooldownT > 0 or not canAfford(e.cost or 0) then return end
		addPoints(-(e.cost or 0))
		m.activeT = e.duration or 20
		msg("Trap active", 1.2)
	elseif it.kind == "ammo_crate" then
		local w = currentWeapon()
		if not w or w.reserve >= w.maxReserve or not canAfford(e.cost or 0) then return end
		addPoints(-(e.cost or 0))
		w.reserve = w.maxReserve
		msg("Ammo restocked", 1.2)
	elseif it.kind == "exit" then
		if needPower or not canAfford(e.cost or 0) then return end
		addPoints(-(e.cost or 0))
		win("EXTRACTED")
	end
	updateHud()
end

-- ---------------------------------------------------------------------------
-- rounds
-- ---------------------------------------------------------------------------
local function startRound()
	S.round += 1
	S.state = "fight"
	S.toSpawn = (R.zombies_base or 6) + (R.zombies_per_round or 3) * (S.round - 1)
	S.spawnT = 1.0
	msg("ROUND " .. S.round, 2.5)
	updateHud()
end

local function stepRounds(dt)
	if not ZOMBIES or S.over then return end
	local alive = 0
	for _, z in ipairs(zombies) do
		if not z.dead then alive += 1 end
	end
	if S.state == "break" then
		S.breakT -= dt
		if S.breakT <= 0 then startRound() end
		return
	end
	S.spawnT -= dt
	if S.toSpawn > 0 and S.spawnT <= 0 and alive < (R.max_alive or 24) then
		spawnZombie()
		S.toSpawn -= 1
		S.spawnT = math.max(0.35, 2.2 - S.round * 0.12)
	end
	if S.toSpawn <= 0 and alive == 0 then
		local maxRounds = R.max_rounds or 0
		if maxRounds > 0 and S.round >= maxRounds then
			win("SURVIVED")
			return
		end
		S.state = "break"
		S.breakT = R.round_break or 8
		msg("Round " .. S.round .. " survived", 2)
	end
end

-- ---------------------------------------------------------------------------
-- lifecycle (the engine calls these as GLOBALS - they must not be local)
-- ---------------------------------------------------------------------------
function on_start()
	math.randomseed(math.floor((cf.get_time() or 0) * 1000) % 2147483647)
	buildHud()
	buildWorld()
	for _, d in ipairs(doors) do
		-- doors already exist in the scene; just make sure the tracker knows they are closed
		d.open = false
	end
	local sp = G.spawn or { x = 0, y = 0, z = 6 }
	player = cf.spawn_controller("player", {
		mode = "fps", x = sp.x, y = sp.y + 0.1, z = sp.z,
		speed = BASE_SPEED, sprint = 1.55, jump = 5.5,
	})
	giveWeapon(R.start_weapon or "pistol", true)
	if ZOMBIES then
		S.state = "break"
		S.breakT = 3
		msg("Survive as long as you can", 3)
	else
		msg("Explore", 2)
	end
	updateHud()
end

function on_update(dt)
	S.t += dt
	if msgT > 0 then msgT -= dt end
	if hitMarkT > 0 then
		hitMarkT -= dt
		if hitMarkT <= 0 then cf.ui("hud_hit", { visible = false }) end
	end
	if P.invuln > 0 then P.invuln -= dt end
	if S.instakill > 0 then S.instakill -= dt end
	if S.double > 0 then S.double -= dt end

	if S.over then
		if cf.is_key_just_pressed("R") then resetGame() end
		return
	end

	-- health regen (browser: after 4 s without damage, 60 hp/s)
	if ZOMBIES and S.t - P.lastHurt > 4 and P.health < P.maxHealth and not P.dead then
		P.health = math.min(P.maxHealth, P.health + 60 * dt)
	end

	-- weapon input
	local w = currentWeapon()
	if w then
		if w.cooldown > 0 then w.cooldown -= dt end
		if w.reloading > 0 then
			w.reloading -= dt
			if w.reloading <= 0 then finishReload(w) end
		end
		for i = 1, math.min(9, #slots) do
			if cf.is_key_just_pressed(tostring(i)) and i ~= cur then
				cur = i
				w.reloading = 0
				equip()
			end
		end
		local def = w.def
		local wantFire = def.auto and cf.is_key_pressed("MouseLeft") or cf.is_key_just_pressed("MouseLeft")
		if wantFire and w.cooldown <= 0 and w.reloading <= 0 then shoot() end
		if cf.is_key_just_pressed("R") and w.reloading <= 0 then startReload() end
	end

	-- mystery crate roll
	if S.box then
		S.box.t += dt
		S.box.rollT -= dt
		if S.box.rollT <= 0 then
			S.box.rollT = 0.12
			local pick = S.box.pool[math.random(#S.box.pool)]
			cf.ui("hud_box", { text = pick.name or pick.id, visible = true })
		end
		if S.box.t >= 3 and not S.box.ready then
			S.box.ready = true
			S.box.w = S.box.pool[math.random(#S.box.pool)]
			msg("Press E to take the weapon", 2)
		end
	end

	-- overcharger animation
	if S.upgrading then
		S.upgrading.t -= dt
		if S.upgrading.t <= 0 then S.upgrading.ready = true end
	end

	-- traps
	for _, m in ipairs(machines) do
		if m.kind == "trap" then
			if m.activeT > 0 then
				m.activeT -= dt
				local fx, fz = math.sin(m.rotY), math.cos(m.rotY)
				for _, z in ipairs(zombies) do
					if not z.dead then
						local dx, dz = z.x - m.x, z.z - m.z
						local lz = dx * fx + dz * fz
						local lx = dx * fz - dz * fx
						if math.abs(lx) <= m.w / 2 + 0.4 and math.abs(lz) <= m.d / 2 + 0.4 then
							damageZombie(z, 80 * dt, false)
						end
					end
				end
				if math.random() < dt * 6 then
					cf.spawn(nil, {
						kind = "box", x = m.x + (math.random() - 0.5) * m.w, y = m.y + 0.4, z = m.z + (math.random() - 0.5) * m.d,
						w = 0.1, h = 0.8, d = 0.1, color = 0x22d3ee, emissive = 0x22d3ee, emissive_strength = 2,
						additive = true, unlit = true, physics = "none", hit = false,
						particle = { vel = { x = 0, y = 3, z = 0 }, gravity = 4, life = 0.25, shrink = true, fade = true },
					})
				end
				if m.activeT <= 0 then
					m.cooldownT = m.cooldown or 40
				end
			elseif m.cooldownT > 0 then
				m.cooldownT -= dt
			end
		end
	end

	-- zombie cleanup + stepping
	for i = #zombies, 1, -1 do
		local z = zombies[i]
		stepZombie(z, dt)
		if z.gone then table.remove(zombies, i) end
	end

	-- drops
	local px, py, pz = playerState()
	for i = #drops, 1, -1 do
		local dr = drops[i]
		dr.t -= dt
		dr.bob += dt * 3
		pcall(cf.set_position, dr.name, dr.x, dr.y + math.sin(dr.bob) * 0.12, dr.z)
		if dr.t > 0 and dist2D(px, pz, dr.x, dr.z) < 1.3 then
			takeDrop(dr)
		elseif dr.t <= 0 then
			pcall(cf.despawn, dr.name)
		end
		if dr.gone or dr.t <= 0 then table.remove(drops, i) end
	end

	-- flickering lamps
	flickerT -= dt
	if flickerT <= 0 and #flickerNames > 0 then
		flickerT = 0.12
		for _, ln in ipairs(flickerNames) do
			for _, L in ipairs(lightsData) do
				if L.name == ln then
					local boost = S.power and 1.6 or 1
					pcall(cf.set_light, ln, L.base * boost * (0.7 + math.random() * 0.5), hexToNum(L.hex), L.range)
				end
			end
		end
	end

	stepRounds(dt)

	-- interaction prompt + E
	local it = ZOMBIES and nearestInteractable(px, pz) or nil
	cf.ui("hud_prompt", { text = promptFor(it) })
	if it and cf.is_key_just_pressed("E") then interact() end

	updateHud()
end