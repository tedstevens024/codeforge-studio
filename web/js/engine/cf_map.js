// CodeForge map loader for any three.js game.
//
// Loads a map exported from the CodeForge Map Maker ("Export to my game") and gives the game what it
// needs to play on it, without taking over the game: the built scenery, solid walls to collide with,
// the floor height anywhere (lofts, stairs, ramps), a zombie/NPC path finder that climbs stairs, the
// spawn points, the zombie windows, and the buyable doors / machines with their zones.
//
//   import { loadCodeForgeMap } from './codeforge/cf_map.js';
//   const map = await loadCodeForgeMap('./codeforge/maps/my_map/map.json', { scene });
//   player.position.set(map.spawn.x, map.spawn.y, map.spawn.z);
//   // every frame:
//   feetY = map.groundAt(x, z, feetY);              // stand on floors, stairs and ramps
//   map.collide(pos, feetY, radius);                 // push a circle out of walls (pos.x / pos.z change)
//   map.sweep(x0, z0, pos, feetY, radius);           // same, moving from (x0, z0) in small steps: never tunnels
//   map.nav.setTarget(px, py, pz);                   // who the enemies chase (cheap, call every frame)
//   const dir = map.nav.steer(agent);                // agent = { x, y, z } -> { x, z } unit direction
//
// The game keeps its own rules, weapons, HUD and enemies. Needs three.js r160+ and three-mesh-bvh in
// the page's import map (cf_runtime.js builds the scenery the same way the Map Maker shows it).
import * as THREE from 'three';
import { buildObject, loadTexture } from './cf_runtime.js';

const CELL = 0.5;          // path-finding grid size (m)
const STEP = 0.55;         // highest step an agent walks up without jumping (m)
const WALL_MIN_H = 2.2;   // walls block this high at least (jumping never clears a sill or fence)
const BODY_LOW = 0.56;     // anything an agent can step onto (< STEP) is a step, not a wall

function obbFrom(cx, cz, ry, hx, hz, y0, y1) {
  return { cx, cz, ry, hx, hz, y0, y1, c: Math.cos(ry), s: Math.sin(ry), off: false };
}
const SOLID_ITEMS = new Set(['perk', 'mystery_box', 'upgrade_machine', 'ammo_crate', 'exit']);
/** Collision box of a built object from its own model bounds, in the object's frame (rotated props stay tight).
 *  Small or flat things (bottles, lanterns, rugs) get none. */
function footprint(obj, p, ry) {
  const keepP = obj.position.clone(), keepR = obj.rotation.clone();
  obj.position.set(0, 0, 0); obj.rotation.set(0, 0, 0); obj.updateMatrixWorld(true);
  const bb = new THREE.Box3().setFromObject(obj);
  obj.position.copy(keepP); obj.rotation.copy(keepR); obj.updateMatrixWorld(true);
  if (bb.isEmpty()) return null;
  const hx = (bb.max.x - bb.min.x) / 2, hz = (bb.max.z - bb.min.z) / 2;
  if (Math.max(hx, hz) < 0.2 || bb.max.y - bb.min.y < 0.25) return null;
  const lcx = (bb.max.x + bb.min.x) / 2, lcz = (bb.max.z + bb.min.z) / 2;
  const c = Math.cos(ry), s = Math.sin(ry);
  return obbFrom(p[0] + lcx * c + lcz * s, p[2] - lcx * s + lcz * c, ry, hx, hz, p[1] + bb.min.y, p[1] + bb.max.y);
}
function toLocal(b, x, z) {
  const dx = x - b.cx, dz = z - b.cz;
  return [dx * b.c - dz * b.s, dx * b.s + dz * b.c];   // inverse of rotation.y
}
function obbDist(b, x, z) {
  const [lx, lz] = toLocal(b, x, z);
  return Math.hypot(Math.max(Math.abs(lx) - b.hx, 0), Math.max(Math.abs(lz) - b.hz, 0));
}

function resolveUrls(v, base) {
  if (Array.isArray(v)) return v.map((x) => resolveUrls(x, base));
  if (v && typeof v === 'object') { const o = {}; for (const k in v) o[k] = resolveUrls(v[k], base); return o; }
  if (typeof v === 'string' && /^assets\//.test(v)) return new URL(v, base).href;
  return v;
}

export async function loadCodeForgeMap(url, opts = {}) {
  const scene = opts.scene;
  const base = new URL(url, location.href).href;
  const res = await fetch(base, { cache: 'no-store' });
  if (!res.ok) throw new Error(`map not found: ${url} (${res.status})`);
  const level = resolveUrls(await res.json(), base);
  const S = level.settings || {};
  const root = new THREE.Group(); root.name = 'codeforge_map';
  // the map's own ambient light: games keep their sky and sun, but the indoor fill is the map maker's choice
  // (without it a roofed map was pitch black in DEADLINE apart from the flashlight). opts.ambient === false skips it.
  if (opts.ambient !== false) {
    const fill = new THREE.HemisphereLight(new THREE.Color(S.sky_top || '#8899bb').lerp(new THREE.Color('#ffffff'), 0.5),
      new THREE.Color(S.ground_color || '#3a3d36'), (S.ambient ?? 0.35) * 1.6);
    fill.name = 'map_ambient';
    root.add(fill);
  }

  // ---- ground ------------------------------------------------------------------------------------
  let ground = null;
  if (opts.ground !== false && (S.ground_size || 0) > 0) {
    const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(S.ground_color || '#3a3d36'), roughness: 0.95 });
    if (S.ground_texture) {
      const rep = S.ground_tiling || 18;
      mat.map = loadTexture(S.ground_texture, rep, rep);
    }
    ground = new THREE.Mesh(new THREE.PlaneGeometry(S.ground_size, S.ground_size), mat);
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; ground.name = 'ground';
    root.add(ground);
  }

  // ---- scenery, colliders, walkable surfaces ------------------------------------------------------
  const colliders = [];      // solid boxes: walls, crates, props, closed doors
  const walkables = [];      // { b: obb, top, slope: 0|h, d }  floors / boxes you can stand on, stairs, ramps
  const spawners = [], doors = [], items = [], sounds = [];
  let spawn = { x: 0, y: 0, z: 0, yaw: 0 };
  const skip = new Set(['player_spawn', 'sound']);
  const objs = level.objects || [];
  let done = 0;
  for (const o of objs) {
    const p = o.pos || [0, 0, 0], ry = (o.rot || [0, 0, 0])[1] || 0;
    if (o.type === 'player_spawn') {
      if ((o.player || 1) === 1) spawn = { x: p[0], y: p[1], z: p[2], yaw: ry + Math.PI };   // spawn faces its +Z
      continue;
    }
    if (o.type === 'sound') { sounds.push({ o, x: p[0], y: p[1], z: p[2] }); continue; }
    if (skip.has(o.type)) continue;
    const obj = await buildObject(o, level, false);
    root.add(obj);
    if (opts.onProgress) opts.onProgress(++done / objs.length);
    if (o.type === 'brush') {
      const [w, h, d] = (o.scale || [1, 1, 1]).map((v) => Math.abs(v));
      const b = obbFrom(p[0], p[2], ry, w / 2, d / 2, p[1], p[1] + h);
      if (o.shape === 'stairs' || o.shape === 'ramp') {
        walkables.push({ b, base: p[1], h, d, slope: true });
      } else {
        if (o.solid !== false) {
          // Walls (fences, rails, window sills) block at least WALL_MIN_H up, whatever they look like: a jump
          // lifts the feet ~1 m, which otherwise turned a 0.8 m sill or a 1.4 m fence into a step to hop over.
          // A lintel hangs over a window or door: raising it would poke an invisible ledge into the floor above.
          colliders.push(o.shape === 'wall' && o.part !== 'lintel' ? obbFrom(p[0], p[2], ry, w / 2, d / 2, p[1], p[1] + Math.max(h, WALL_MIN_H)) : b);
        }
        if (o.solid !== false && o.shape !== 'wall') walkables.push({ b, top: p[1] + h, slope: false });
      }
      continue;
    }
    if (o.type === 'asset') {
      if (o.solid === false) continue;
      const b = footprint(obj, p, ry);
      if (b) colliders.push(b);
      continue;
    }
    if (SOLID_ITEMS.has(o.type) && o.solid !== false) {
      // perk machines, the crate, the upgrade machine, ammo crates: solid like any prop (players and zombies
      // used to walk straight through them)
      const b = footprint(obj, p, ry);
      if (b) colliders.push(b);
    }
    // entities
    const fx = Math.sin(ry), fz = Math.cos(ry);   // local +Z: into the room for windows, the front for machines
    if (o.type === 'zombie_spawner') {
      const out = o.outside || 3;
      spawners.push({
        o, obj, zone: o.zone || 'start', x: p[0], y: p[1], z: p[2], fx, fz,
        outside: { x: p[0] - fx * out, z: p[2] - fz * out },
        window: { x: p[0] - fx * 0.7, z: p[2] - fz * 0.7 },
        inside: { x: p[0] + fx * 0.9, z: p[2] + fz * 0.9 },
        boards: obj.getObjectByName('boards'),
      });
    } else if (o.type === 'door') {
      const b = obbFrom(p[0], p[2], ry, (o.width || 2.4) / 2, (o.depth || 0.3) / 2 + 0.05, p[1], p[1] + (o.height || 2.8));
      colliders.push(b);
      doors.push({ o, obj, b, open: false, x: p[0], y: p[1], z: p[2], cost: o.cost || 0, label: o.label || 'Door', opens: o.opens_zone || '' });
    } else if (o.type !== 'light') {
      items.push({ o, obj, type: o.type, x: p[0], y: p[1], z: p[2], fx, fz });
    }
  }
  if (scene) scene.add(root);
  root.updateMatrixWorld(true);

  // ---- floor height ------------------------------------------------------------------------------
  function surfaceAt(w, x, z) {
    const [lx, lz] = toLocal(w.b, x, z);
    // stairs/ramps get a small landing past each end so a narrow gap to the floor never drops anyone
    const ez = w.slope ? 0.45 : 0.05;
    if (Math.abs(lx) > w.b.hx + 0.05 || Math.abs(lz) > w.b.hz + ez) return null;
    if (!w.slope) return w.top;
    const t = THREE.MathUtils.clamp((lz + w.d / 2) / w.d, 0, 1);   // stairs/ramps rise toward local +Z
    return w.base + w.h * t;
  }
  /** Height of the floor under (x, z) that an agent whose feet are at `y` stands on. */
  function groundAt(x, z, y = 0) {
    let best = 0;   // the open ground is at y = 0
    for (const w of walkables) {
      const top = surfaceAt(w, x, z);
      if (top !== null && top <= y + STEP && top > best) best = top;
    }
    return best;
  }

  // ---- collision -----------------------------------------------------------------------------------
  /** Pushes a standing circle (pos.x, pos.z, radius r, feet at feetY, height h) out of solid boxes. */
  function collide(pos, feetY, r = 0.4, h = 1.8) {
    // a few passes: being pushed out of one box can push into its neighbour (corners, a machine by a wall)
    let hit = false;
    for (let pass = 0; pass < 3; pass++) {
      if (!collidePass(pos, feetY, r, h)) break;
      hit = true;
    }
    return hit;
  }
  /** Moves from (x0, z0) to pos in steps no longer than half a radius, so a fast mover or a long frame
   *  can never jump across a thin wall. Returns true if anything was hit. */
  function sweep(x0, z0, pos, feetY, r = 0.4, h = 1.8) {
    const dx = pos.x - x0, dz = pos.z - z0, len = Math.hypot(dx, dz);
    const n = Math.max(1, Math.ceil(len / (r * 0.5)));
    const p = { x: x0, z: z0 };
    let hit = false;
    for (let i = 1; i <= n; i++) {
      p.x += dx / n; p.z += dz / n;
      if (collide(p, feetY, r, h)) hit = true;
    }
    pos.x = p.x; pos.z = p.z;
    return hit;
  }
  function collidePass(pos, feetY, r, h) {
    let hit = false;
    for (const b of colliders) {
      if (b.off || b.y1 <= feetY + BODY_LOW || b.y0 >= feetY + h) continue;
      const [lx, lz] = toLocal(b, pos.x, pos.z);
      const qx = Math.abs(lx) - b.hx, qz = Math.abs(lz) - b.hz;
      if (qx >= r || qz >= r) continue;
      let nx, nz;
      if (qx > 0 && qz > 0) {                       // near a corner
        const d = Math.hypot(qx, qz); if (d >= r) continue;
        const push = r - d; nx = Math.sign(lx) * qx / d * push; nz = Math.sign(lz) * qz / d * push;
      } else if (qx > qz) { nx = Math.sign(lx || 1) * (r - qx); nz = 0; }
      else { nx = 0; nz = Math.sign(lz || 1) * (r - qz); }
      pos.x += nx * b.c + nz * b.s;                 // local -> world
      pos.z += -nx * b.s + nz * b.c;
      hit = true;
    }
    return hit;
  }

  // ---- path finding (layered grid: ground + every raised floor, joined by stairs/ramps) ---------
  let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;
  const grow = (x, z, r) => { minX = Math.min(minX, x - r); maxX = Math.max(maxX, x + r); minZ = Math.min(minZ, z - r); maxZ = Math.max(maxZ, z + r); };
  for (const b of colliders) grow(b.cx, b.cz, Math.hypot(b.hx, b.hz));
  for (const w of walkables) grow(w.b.cx, w.b.cz, Math.hypot(w.b.hx, w.b.hz));
  for (const s of spawners) grow(s.outside.x, s.outside.z, 1);
  grow(spawn.x, spawn.z, 1);
  minX -= 4; maxX += 4; minZ -= 4; maxZ += 4;
  if (S.ground_size > 0) {
    const hg = S.ground_size / 2;
    minX = Math.max(minX, -hg); maxX = Math.min(maxX, hg); minZ = Math.max(minZ, -hg); maxZ = Math.min(maxZ, hg);
  }
  const GW = Math.max(4, Math.ceil((maxX - minX) / CELL)), GH = Math.max(4, Math.ceil((maxZ - minZ) / CELL));
  const NC = GW * GH;
  const layerY = [0];
  for (const w of walkables) if (!w.slope && w.top >= 1.2 && !layerY.some((y) => Math.abs(y - w.top) < 0.6)) layerY.push(w.top);
  layerY.sort((a, b) => a - b);
  const NL = layerY.length;
  const blocked = new Uint8Array(NC * NL);   // bit 1: scenery, bit 2: closed door
  const cellOf = (x, z) => {
    const cx = Math.floor((x - minX) / CELL), cz = Math.floor((z - minZ) / CELL);
    return cx < 0 || cz < 0 || cx >= GW || cz >= GH ? -1 : cz * GW + cx;
  };
  const layerOf = (y) => { let k = 0; for (let i = 1; i < NL; i++) if (layerY[i] <= y + 0.6) k = i; return k; };
  const cx0 = (c) => minX + ((c % GW) + 0.5) * CELL, cz0 = (c) => minZ + (Math.floor(c / GW) + 0.5) * CELL;
  const AGENT = 0.3;
  function blocks(b, hy) { return b.y1 > hy + 0.45 && b.y0 < hy + 1.6; }
  for (let k = 0; k < NL; k++) {
    const hy = layerY[k];
    for (let c = 0; c < NC; c++) {
      const x = cx0(c), z = cz0(c), i = k * NC + c;
      if (k > 0) {   // an upper layer only exists where a floor at that height covers the cell
        let floor = false;
        for (const w of walkables) if (!w.slope && Math.abs(w.top - hy) < 0.3 && surfaceAt(w, x, z) !== null) { floor = true; break; }
        if (!floor) { blocked[i] = 1; continue; }
      }
      for (const b of colliders) {
        if (doors.some((d) => d.b === b)) continue;
        if (blocks(b, hy) && obbDist(b, x, z) < AGENT) { blocked[i] = 1; break; }
      }
    }
  }
  function markDoor(d, val) {
    const b = d.b, base = layerOf(b.y0) * NC, r = Math.max(b.hx, b.hz) + 0.6;
    for (let x = b.cx - r; x <= b.cx + r; x += CELL / 2) for (let z = b.cz - r; z <= b.cz + r; z += CELL / 2) {
      const c = cellOf(x, z); if (c < 0) continue;
      if (obbDist(b, cx0(c), cz0(c)) < AGENT) { if (val) blocked[base + c] |= 2; else blocked[base + c] &= ~2; }
    }
  }
  doors.forEach((d) => markDoor(d, true));
  // stairs / ramps that join two layers: node -> [{ to, point }]
  const links = new Map();
  const nearestOpen = (k, x, z) => {
    for (let r = 0; r <= 3; r++) for (let dz = -r; dz <= r; dz++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dz)) !== r) continue;
      const c = cellOf(x + dx * CELL, z + dz * CELL);
      if (c >= 0 && !blocked[k * NC + c]) return k * NC + c;
    }
    return -1;
  };
  const stairs = [];
  for (const w of walkables) {
    if (!w.slope) continue;
    const la = layerY.findIndex((y) => Math.abs(y - w.base) < 0.6);
    const lb = layerY.findIndex((y) => Math.abs(y - (w.base + w.h)) < 0.6);
    if (la < 0 || lb < 0 || la === lb) continue;
    const reach = w.d / 2 + 0.6;
    const fx = Math.sin(w.b.ry), fz = Math.cos(w.b.ry);
    const bottom = { x: w.b.cx - fx * reach, y: layerY[la], z: w.b.cz - fz * reach };
    const top = { x: w.b.cx + fx * reach, y: layerY[lb], z: w.b.cz + fz * reach };
    const na = nearestOpen(la, bottom.x, bottom.z), nb = nearestOpen(lb, top.x, top.z);
    if (na < 0 || nb < 0) { console.warn('[cf_map] stairs do not join two open floors', w); continue; }
    const add = (a, to, point) => { if (!links.has(a)) links.set(a, []); links.get(a).push({ to, point }); };
    // the climb may start from any open cell around the stair end, so agents never queue on one cell
    const ring = (n, to, point) => {
      const c = n % NC, k0 = n - c, gx = c % GW, gz = Math.floor(c / GW);
      for (let dz = -2; dz <= 2; dz++) for (let dx = -2; dx <= 2; dx++) {
        const x = gx + dx, z = gz + dz;
        if (x < 0 || z < 0 || x >= GW || z >= GH) continue;
        const m = k0 + z * GW + x;
        if (!blocked[m]) add(m, to, point);
      }
    };
    ring(na, nb, top); ring(nb, na, bottom);
    stairs.push({ w, bottom, top, na, nb });
  }
  const dist = new Int32Array(NC * NL).fill(-1);
  const queue = new Int32Array(NC * NL);
  let targetNode = -2;
  function nodeOf(x, y, z) {
    const c = cellOf(x, z); if (c < 0) return -1;
    let n = layerOf(y) * NC + c;
    if (blocked[n]) {   // on stairs or hugging a wall: nearest open cell on this layer or the one below
      for (let k = layerOf(y); k >= 0; k--) {
        const m = nearestOpen(k, x, z); if (m >= 0 && Math.abs(layerY[k] - y) < 2.6) return m;
      }
      return -1;
    }
    return n;
  }
  function rebuild(n) {
    dist.fill(-1);
    if (n < 0) return;
    let qh = 0, qt = 0;
    dist[n] = 0; queue[qt++] = n;
    while (qh < qt) {
      const a = queue[qh++], c = a % NC, gx = c % GW, d = dist[a] + 1;
      if (gx > 0 && !blocked[a - 1] && dist[a - 1] < 0) { dist[a - 1] = d; queue[qt++] = a - 1; }
      if (gx < GW - 1 && !blocked[a + 1] && dist[a + 1] < 0) { dist[a + 1] = d; queue[qt++] = a + 1; }
      if (c >= GW && !blocked[a - GW] && dist[a - GW] < 0) { dist[a - GW] = d; queue[qt++] = a - GW; }
      if (c < NC - GW && !blocked[a + GW] && dist[a + GW] < 0) { dist[a + GW] = d; queue[qt++] = a + GW; }
      for (const st of stairs) {   // only the real stair ends join the layers in the distance field
        const other = a === st.na ? st.nb : (a === st.nb ? st.na : -1);
        if (other >= 0 && dist[other] < 0 && !blocked[other]) { dist[other] = d + 6; queue[qt++] = other; }
      }
    }
  }
  const NB = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
  const target = { x: 0, y: 0, z: 0 };
  const nav = {
    /** Who agents chase. Rebuilds the distance field only when the target changes cell. */
    setTarget(x, y, z) {
      target.x = x; target.y = y; target.z = z;
      const n = nodeOf(x, y, z);
      if (n !== targetNode) { targetNode = n; rebuild(n); }
    },
    /** Direction an agent should walk this frame. Keeps a little state on the agent (agent._cfLink). */
    steer(a) {
      if (a._cfLink) {
        const L = a._cfLink; L.t -= 1 / 60;
        const dx = L.point.x - a.x, dz = L.point.z - a.z, dd = Math.hypot(dx, dz);
        if (dd > 0.3 && L.t > 0) return { x: dx / dd, z: dz / dd, climbing: true };
        a._cfLink = null;
      }
      const toT = () => { const dx = target.x - a.x, dz = target.z - a.z, d = Math.hypot(dx, dz) || 1; return { x: dx / d, z: dz / d }; };
      const n = nodeOf(a.x, a.y, a.z);
      if (n < 0 || dist[n] < 0 || dist[n] <= 1) return toT();
      const c = n % NC, k0 = n - c, gx = c % GW, gz = Math.floor(c / GW);
      let best = -1, bd = dist[n], link = null;
      const open = (x, z) => x >= 0 && z >= 0 && x < GW && z < GH && !blocked[k0 + z * GW + x] && dist[k0 + z * GW + x] >= 0;
      for (const [dx, dz] of NB) {
        const x = gx + dx, z = gz + dz;
        if (!open(x, z) || (dx && dz && (!open(gx + dx, gz) || !open(gx, gz + dz)))) continue;
        const nd = dist[k0 + z * GW + x] + (dx && dz ? 0.4 : 0);
        if (nd < bd) { bd = nd; best = k0 + z * GW + x; }
      }
      const ls = links.get(n);
      if (ls) for (const l of ls) if (dist[l.to] >= 0 && dist[l.to] + 3 < bd) { bd = dist[l.to]; best = l.to; link = l; }
      if (link) { a._cfLink = { point: link.point, t: 10 }; return nav.steer(a); }
      if (best < 0) return toT();
      const bx = cx0(best % NC) - a.x, bz = cz0(best % NC) - a.z, bl = Math.hypot(bx, bz) || 1;
      return { x: bx / bl, z: bz / bl };
    },
    /** True when an agent at (x,y,z) can walk to the target at all (doors open, etc.). */
    reachable(x, y, z) { const n = nodeOf(x, y, z); return n >= 0 && dist[n] >= 0; },
    debug: { layerY, blocked, dist, GW, GH, NC, minX, minZ, CELL, stairs, links, nodeOf },
  };

  // ---- zones, doors, machines ------------------------------------------------------------------
  const zonesOpen = new Set(['start']);
  for (const z of level.zones || []) if (z.start_open || z.id === 'start') zonesOpen.add(z.id);
  function openDoor(d) {
    if (d.open) return false;
    d.open = true; d.b.off = true;
    root.remove(d.obj);
    markDoor(d, false);
    if (d.opens) zonesOpen.add(d.opens);
    targetNode = -2;   // re-path next frame
    return true;
  }
  /** Nearest door or machine the player at (x, y, z) can use, within `range` metres. */
  function nearestUsable(x, y, z, range = 2.2) {
    let best = null, bd = range;
    for (const d of doors) {
      if (d.open || Math.abs(d.y - y) > 2) continue;
      const dd = obbDist(d.b, x, z); if (dd < bd) { bd = dd; best = { kind: 'door', ref: d }; }
    }
    for (const it of items) {
      if (Math.abs(it.y - y) > 2) continue;
      const dd = Math.hypot(it.x - x, it.z - z); if (dd < bd) { bd = dd; best = { kind: it.type, ref: it }; }
    }
    return best;
  }
  /** Closes every door and resets the open zones (for a game restart). */
  function resetDoors() {
    for (const d of doors) {
      if (!d.open) continue;
      d.open = false; d.b.off = false; root.add(d.obj); markDoor(d, true);
    }
    zonesOpen.clear(); zonesOpen.add('start');
    for (const z of level.zones || []) if (z.start_open || z.id === 'start') zonesOpen.add(z.id);
    targetNode = -2;
  }
  const activeSpawners = () => spawners.filter((s) => zonesOpen.has(s.zone));

  // meshes a game can ray-cast bullets against (ground excluded)
  const solidMeshes = [];
  root.traverse((m) => { if (m.isMesh && m !== ground) solidMeshes.push(m); });

  return {
    level, root, ground, spawn, settings: S, colliders, walkables, spawners, doors, items, sounds, zonesOpen,
    groundAt, collide, sweep, nav, openDoor, resetDoors, nearestUsable, activeSpawners, solidMeshes,
    bounds: { minX, maxX, minZ, maxZ },
  };
}
