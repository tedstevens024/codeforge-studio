--!nonstrict
-- CodeForge web player: the Luau side of the cf.* bridge (the native engine has the same API in Rust).
-- Tables cross between Luau and JavaScript as JSON text tagged with "\1J", so they arrive as plain
-- tables / plain JS objects on each side. Numbers, strings and booleans pass directly.
local TAG = "\1J"
local JS = __js
local SOURCE = __js_source
__js = nil
__js_source = nil

local encode
local function isArray(t)
	local n = 0
	for k in pairs(t) do
		if type(k) ~= "number" or k < 1 or k % 1 ~= 0 then
			return false
		end
		n += 1
	end
	return n == #t
end
local ESC = { ['"'] = '\\"', ["\\"] = "\\\\", ["\b"] = "\\b", ["\f"] = "\\f", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }
local function encStr(s)
	return '"' .. string.gsub(s, '[%c"\\]', function(c)
		return ESC[c] or string.format("\\u%04x", string.byte(c))
	end) .. '"'
end
function encode(v, depth)
	depth = depth or 0
	if depth > 64 then
		error("table nested too deep to send to the engine (cycle?)")
	end
	local t = type(v)
	if t == "nil" then
		return "null"
	elseif t == "boolean" then
		return v and "true" or "false"
	elseif t == "number" then
		if v ~= v or v == math.huge or v == -math.huge then
			return "null"
		end
		if v % 1 == 0 and math.abs(v) < 1e15 then
			return string.format("%d", v)
		end
		return string.format("%.17g", v)
	elseif t == "string" then
		return encStr(v)
	elseif t == "vector" then
		return string.format("[%.9g,%.9g,%.9g]", v.x, v.y, v.z)
	elseif t == "table" then
		local parts = {}
		if next(v) == nil then
			return "{}"
		end
		if isArray(v) then
			for i = 1, #v do
				parts[i] = encode(v[i], depth + 1)
			end
			return "[" .. table.concat(parts, ",") .. "]"
		end
		for k, x in pairs(v) do
			local tx = type(x)
			if tx ~= "function" and tx ~= "userdata" and tx ~= "thread" then
				table.insert(parts, encStr(tostring(k)) .. ":" .. encode(x, depth + 1))
			end
		end
		return "{" .. table.concat(parts, ",") .. "}"
	end
	return "null"
end

local function decode(s)
	local i = 1
	local n = #s
	local value
	local function ws()
		i = string.find(s, "[^ \t\r\n]", i) or n + 1
	end
	local function str()
		i += 1
		local out = {}
		while true do
			local j = string.find(s, '["\\]', i)
			if not j then
				error("bad JSON string")
			end
			table.insert(out, string.sub(s, i, j - 1))
			if string.sub(s, j, j) == '"' then
				i = j + 1
				break
			end
			local c = string.sub(s, j + 1, j + 1)
			if c == "u" then
				local code = tonumber(string.sub(s, j + 2, j + 5), 16) or 63
				if code >= 0xD800 and code <= 0xDBFF and string.sub(s, j + 6, j + 7) == "\\u" then
					local lo = tonumber(string.sub(s, j + 8, j + 11), 16) or 0xDC00
					code = 0x10000 + (code - 0xD800) * 0x400 + (lo - 0xDC00)
					i = j + 12
				else
					i = j + 6
				end
				table.insert(out, utf8.char(code))
			else
				local map = { b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }
				table.insert(out, map[c] or c)
				i = j + 2
			end
		end
		return table.concat(out)
	end
	function value()
		ws()
		local c = string.sub(s, i, i)
		if c == "{" then
			i += 1
			local t = {}
			ws()
			if string.sub(s, i, i) == "}" then
				i += 1
				return t
			end
			while true do
				ws()
				local k = str()
				ws()
				i += 1 -- ':'
				local v = value()
				if v ~= nil then
					t[k] = v
				end
				ws()
				local d = string.sub(s, i, i)
				i += 1
				if d == "}" then
					return t
				end
			end
		elseif c == "[" then
			i += 1
			local t = {}
			ws()
			if string.sub(s, i, i) == "]" then
				i += 1
				return t
			end
			local k = 0
			while true do
				k += 1
				local v = value()
				if v ~= nil then
					t[k] = v
				end
				ws()
				local d = string.sub(s, i, i)
				i += 1
				if d == "]" then
					return t
				end
			end
		elseif c == '"' then
			return str()
		elseif string.sub(s, i, i + 3) == "true" then
			i += 4
			return true
		elseif string.sub(s, i, i + 4) == "false" then
			i += 5
			return false
		elseif string.sub(s, i, i + 3) == "null" then
			i += 4
			return nil
		end
		local j = string.find(s, "[^%-%+%.%deE]", i) or n + 1
		local num = tonumber(string.sub(s, i, j - 1))
		if num == nil then
			error("bad JSON near " .. string.sub(s, i, i + 10))
		end
		i = j
		return num
	end
	return value()
end

local function decOne(v)
	if type(v) == "string" and string.sub(v, 1, 2) == TAG then
		return decode(string.sub(v, 3))
	end
	return v
end
local function decAll(...)
	local n = select("#", ...)
	if n == 0 then
		return
	elseif n == 1 then
		return decOne((...))
	end
	local r = table.pack(...)
	for k = 1, n do
		r[k] = decOne(r[k])
	end
	return table.unpack(r, 1, n)
end

-- cf.* : every engine function, wrapped so tables go across as JSON.
local CF = {}
local function wrap(name)
	return function(...)
		local n = select("#", ...)
		local a = table.pack(...)
		for k = 1, n do
			local x = a[k]
			if type(x) == "table" or type(x) == "vector" then
				a[k] = TAG .. encode(x)
			end
		end
		return decAll(JS(name, table.unpack(a, 1, n)))
	end
end
for name in string.gmatch(__cf_names, "[^,]+") do
	CF[name] = wrap(name)
end
__cf_names = nil
cf = CF

-- require "weapons" / require("./weapons") / require "ai.zombie": the scripts next to the main script, run once.
local modules = {}
function require(name)
	local key = string.gsub(string.gsub(tostring(name), "^%./", ""), "%.luau?$", "")
	if not string.find(key, "/", 1, true) then
		key = string.gsub(key, "%.", "/")
	end
	if modules[key] ~= nil then
		return modules[key]
	end
	-- The page compiles the file (the browser Luau has no loadstring) and hands back the function or the error.
	local chunk, file = SOURCE(key)
	if chunk == nil then
		error("module '" .. tostring(name) .. "' not found next to the main script", 2)
	elseif type(chunk) ~= "function" then
		error(tostring(chunk), 2)
	end
	local r = chunk()
	if r == nil then
		r = true
	end
	modules[key] = r
	return r
end

function __cf_reset_modules()
	table.clear(modules)
end

function __cf_load(file)
	local key = string.gsub((string.gsub(file, "^scripts/", "")), "%.luau?$", "")
	local chunk = SOURCE(key)
	if chunk == nil then
		return "Luau error: main script " .. file .. " not found"
	elseif type(chunk) ~= "function" then
		return "Luau error: " .. tostring(chunk)
	end
	local ok, r = pcall(chunk)
	if not ok then
		return "Luau error: " .. tostring(r)
	end
	-- a main script written as a module (return M with M.on_start/M.on_update) works too
	if type(r) == "table" then
		for _, f in { "on_start", "on_update", "on_collision" } do
			if type(r[f]) == "function" and getfenv(1)[f] == nil then
				getfenv(1)[f] = r[f]
			end
		end
	end
	return nil
end
function __cf_start()
	if on_start then
		local ok, e = pcall(on_start)
		if not ok then
			return "Luau on_start error: " .. tostring(e)
		end
	end
	return nil
end
function __cf_update(dt)
	if on_update then
		local ok, e = pcall(on_update, dt)
		if not ok then
			return "on_update: " .. tostring(e)
		end
	end
	return nil
end
function __cf_collision(a, b)
	if on_collision then
		local ok, e = pcall(on_collision, a, b)
		if not ok then
			return "on_collision: " .. tostring(e)
		end
	end
	return nil
end

return __cf_load, __cf_start, __cf_update, __cf_collision, __cf_reset_modules
