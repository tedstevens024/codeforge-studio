// Checks web/player/prelude.luau with the vendored luau-web: cf.* calls, tables both ways as JSON,
// several return values, require, Luau syntax, and error reporting. Run by tests/test_web_export.py.
// Usage: node tests/web_luau_bridge.mjs <path to web/vendor/luau-web/index.js> <path to web/player/prelude.luau>
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const { LuauState } = await import(pathToFileURL(process.argv[2]).href);
const prelude = readFileSync(process.argv[3], 'utf8');
const TAG = '\u0001J';
const enc = (v) => (v !== null && typeof v === 'object' ? TAG + JSON.stringify(v) : v);
const dec = (v) => (typeof v === 'string' && v.startsWith(TAG) ? JSON.parse(v.slice(2)) : v);
const logs = [];
const spawned = [];
const cf = {
  log: (m) => logs.push(String(m)),
  spawn: (name, opts) => { spawned.push([name, opts]); return true; },
  get_position: () => [1.5, 2, -3],
  raycast: () => ({ __multi: true, values: ['zombie_1', 4.25, [1, 2, 3]] }),
  load_data: () => ({ best: 12, names: ['a', 'b'], nested: { ok: true } }),
};
const files = {
  weapons: 'local M = {} M.damage = 25 return M',
  'ai/zombie': 'return { speed = 3 }',
  game_rules: `
local W = require "weapons"
local Z = require("./ai.zombie")
local t = 0
function on_start()
  cf.spawn("box", { kind = "cube", position = {0, 1, 2} })
  local p = cf.get_position("box")
  local name, dist, hit = cf.raycast({0,0,0}, {0,0,-1})
  local d = cf.load_data("save")
  cf.log(\`{p[3]} {name} {dist} {hit[3]} {d.best} {d.names[2]} {d.nested.ok} {W.damage} {Z.speed} {require("weapons") == W}\`)
  cf.log(tostring(math.floor(math.deg(math.atan2(1, 0)))))
end
function on_update(dt: number)
  for i = 1, 3 do
    if i == 2 then continue end
    t += dt
  end
  cf.log(if t > 1 then "fast" else "slow")
end
`,
  broken: 'function on_update(dt) local x = nil; x.y = 1 end',
};
let st;
st = await LuauState.createAsync({
  __js: (name, ...args) => {
    const r = cf[name](...args.map(dec));
    if (r && r.__multi) return r.values.map(enc);
    return r === undefined || r === null ? undefined : [enc(r)];
  },
  __js_source: (key) => (key in files ? [st.loadstring(files[key], '@' + key + '.lua', false), key + '.lua'] : undefined),
  __cf_names: Object.keys(cf).join(','),
});
const [load, start, update] = await st.loadstring(prelude, '@prelude.luau', true)();
const first = (r) => (Array.isArray(r) ? r[0] : r);
const fails = [];
const check = (cond, what, got) => { if (!cond) fails.push(`${what}: got ${JSON.stringify(got)}`); };

check(first(await load('scripts/game_rules.lua')) == null, 'main script loads', null);
check(first(await start()) == null, 'on_start runs', logs);
check(logs[0] === '-3 zombie_1 4.25 3 12 b true 25 3 true', 'cf calls, tables, multi returns, require', logs[0]);
check(logs[1] === '90', 'math.atan2', logs[1]);
const sp = spawned[0] || [];
check(sp[0] === 'box' && sp[1] && sp[1].kind === 'cube' && JSON.stringify(sp[1].position) === '[0,1,2]', 'table sent to JS as an object', sp);
await update(0.25);
await update(1.0);
check(logs[2] === 'slow' && logs[3] === 'fast', 'continue, +=, if-expression', logs.slice(2));
check(first(await load('broken')) == null, 'broken script loads', null);
const e = first(await update(0.1));
check(typeof e === 'string' && e.includes('on_update'), 'runtime error is reported', e);
const m = first(await load('nope'));
check(typeof m === 'string' && m.includes('not found'), 'missing main script is reported', m);
if (fails.length) { console.log('FAIL\n' + fails.join('\n')); process.exit(1); }
console.log('OK web Luau bridge');
