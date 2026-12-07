// CodeForge Engine runtime: builds a level made in the Map Maker and plays it.
// Used by the editor (Play button) and by exported standalone games (engine/cf_runtime.js).
// Modes: "zombies" (rounds, points, doors, wall weapons, perks, power, mystery crate) and "explore".
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as SkeletonUtils from 'three/addons/utils/SkeletonUtils.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { MeshBVH } from 'three-mesh-bvh';

// ------------------------------------------------------------------------------------------
// Shared world builders (the editor imports these too)
// ------------------------------------------------------------------------------------------

const gltfLoader = new GLTFLoader();
const gltfCache = new Map();
const texCache = new Map();

export const PERK_INFO = {
  iron_hide: { label: 'Iron Hide', color: '#ef4444' },
  quick_hands: { label: 'Quick Hands', color: '#22c55e' },
  fleet_foot: { label: 'Fleet Foot', color: '#38bdf8' },
  rapid_fire: { label: 'Rapid Fire', color: '#f59e0b' },
  second_wind: { label: 'Second Wind', color: '#a78bfa' },
};

export function loadGLTF(url) {
  if (!url) return Promise.resolve(null);
  if (!gltfCache.has(url)) {
    gltfCache.set(url, gltfLoader.loadAsync(url).catch((e) => { console.warn('GLB failed', url, e); return null; }));
  }
  return gltfCache.get(url);
}

export function loadTexture(url, repeatX = null, repeatY = null) {
  if (!url) return null;
  const rx = repeatX != null ? Number(repeatX) : null;
  const ry = repeatY != null ? Number(repeatY) : rx;
  const key = rx != null ? `${url}@${rx},${ry}` : url;
  if (!texCache.has(key)) {
    const t = new THREE.TextureLoader().load(url);
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 4;
    if (rx != null) t.repeat.set(rx, ry);
    texCache.set(key, t);
  }
  return texCache.get(key);
}

function boxProjectUVs(geo, tile) {
  const pos = geo.attributes.position, nor = geo.attributes.normal;
  const uv = new Float32Array(pos.count * 2);
  for (let i = 0; i < pos.count; i++) {
    const ax = Math.abs(nor.getX(i)), ay = Math.abs(nor.getY(i)), az = Math.abs(nor.getZ(i));
    let u, v;
    if (ay >= ax && ay >= az) { u = pos.getX(i); v = pos.getZ(i); }
    else if (ax >= az) { u = pos.getZ(i); v = pos.getY(i); }
    else { u = pos.getX(i); v = pos.getY(i); }
    uv[i * 2] = u / tile; uv[i * 2 + 1] = v / tile;
  }
  geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
}

function rampGeometry(w, h, d) {
  // rises from the front (-Z, y=0) to the back (+Z, y=h)
  const x0 = -w / 2, x1 = w / 2, z0 = -d / 2, z1 = d / 2;
  const v = [
    // slope
    x0, 0, z0, x1, 0, z0, x1, h, z1, x0, 0, z0, x1, h, z1, x0, h, z1,
    // back
    x0, 0, z1, x0, h, z1, x1, h, z1, x0, 0, z1, x1, h, z1, x1, 0, z1,
    // bottom
    x0, 0, z0, x0, 0, z1, x1, 0, z1, x0, 0, z0, x1, 0, z1, x1, 0, z0,
    // sides
    x0, 0, z0, x0, h, z1, x0, 0, z1,
    x1, 0, z0, x1, 0, z1, x1, h, z1,
  ];
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
  g.computeVertexNormals();
  return g;
}

export function brushGeometry(o) {
  const [w, h, d] = (o.scale || [1, 1, 1]).map((s) => Math.max(0.02, Math.abs(s)));
  let g;
  switch (o.shape) {
    case 'ramp': g = rampGeometry(w, h, d); break;
    case 'stairs': {
      const steps = Math.max(2, Math.round(h / 0.2));
      const parts = [];
      for (let i = 0; i < steps; i++) {
        const sh = h * (i + 1) / steps;
        const sd = d / steps;
        const b = new THREE.BoxGeometry(w, sh, sd);
        b.translate(0, sh / 2, -d / 2 + sd * (i + 0.5));
        parts.push(b.toNonIndexed());
      }
      g = mergeGeometries(parts);
      break;
    }
    case 'cylinder':
    case 'pillar': {
      g = new THREE.CylinderGeometry(w / 2, w / 2, h, o.shape === 'pillar' ? 8 : 20);
      g.scale(1, 1, d / w);
      g.translate(0, h / 2, 0);
      break;
    }
    default:
      g = new THREE.BoxGeometry(w, h, d);
      g.translate(0, h / 2, 0);
  }
  if (g.index) g = g.toNonIndexed();
  g.computeVertexNormals();
  boxProjectUVs(g, Math.max(0.1, o.tiling || 2));
  return g;
}

export function brushMaterial(o) {
  const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(o.color || '#888888'), roughness: 0.88, metalness: 0.02 });
  if (o.texture) { mat.map = loadTexture(o.texture); }
  if (o.emissive) { mat.emissive = new THREE.Color(o.emissive); mat.emissiveIntensity = 1.0; }
  return mat;
}

export function makeBrush(o) {
  const mesh = new THREE.Mesh(brushGeometry(o), brushMaterial(o));
  mesh.castShadow = true; mesh.receiveShadow = true;
  return mesh;
}

export async function makeAsset(o) {
  const g = new THREE.Group();
  const gltf = await loadGLTF(o.glb);
  if (!gltf) {
    const ph = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({ color: 0xff00ff, wireframe: true }));
    ph.position.y = 0.5; g.add(ph); g.userData.missing = true;
    return g;
  }
  const model = SkeletonUtils.clone(gltf.scene);
  model.traverse((m) => { if (m.isMesh) { m.castShadow = true; m.receiveShadow = true; } });
  if (o.fit_height > 0) {
    const b = new THREE.Box3().setFromObject(model);
    let s = o.fit_height / Math.max(0.01, b.max.y - b.min.y);
    // fit_max: the widest the model may be across the ground. Without it a flat model (a plank pile used as a
    // door) scaled to door height came out 22 m wide and filled the whole map with invisible-looking walls.
    if (o.fit_max > 0) s = Math.min(s, o.fit_max / Math.max(0.01, b.max.x - b.min.x, b.max.z - b.min.z));
    model.scale.setScalar(s);
    const b2 = new THREE.Box3().setFromObject(model);
    model.position.set(-(b2.min.x + b2.max.x) / 2, -b2.min.y, -(b2.min.z + b2.max.z) / 2);
  }
  g.add(model);
  g.userData.gltf = gltf;
  return g;
}

export function labelTexture(lines, opts = {}) {
  const c = document.createElement('canvas');
  c.width = opts.w || 256; c.height = opts.h || 128;
  const x = c.getContext('2d');
  x.fillStyle = opts.bg || 'rgba(0,0,0,0)'; x.fillRect(0, 0, c.width, c.height);
  if (opts.border) { x.strokeStyle = opts.border; x.lineWidth = 6; x.strokeRect(4, 4, c.width - 8, c.height - 8); }
  x.fillStyle = opts.color || '#fff'; x.textAlign = 'center'; x.textBaseline = 'middle';
  const n = lines.length;
  lines.forEach((ln, i) => {
    x.font = `${i === 0 ? 'bold ' : ''}${opts.size || 30}px system-ui, sans-serif`;
    x.fillText(ln, c.width / 2, c.height * (i + 1) / (n + 1));
  });
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function box(w, h, d, color, y = h / 2, extra = {}) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color, roughness: 0.7, ...extra }));
  m.position.y = y; m.castShadow = true; m.receiveShadow = true;
  return m;
}

function panel(tex, w, h, y, z) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: tex, transparent: true, toneMapped: false }));
  m.position.set(0, y, z);
  return m;
}

// Visual for a gameplay entity. Entities face local +Z (the editor arrow shows it).
export async function makeEntity(o, level, editor = false) {
  const g = new THREE.Group();
  const weapons = level.weapons || [];
  switch (o.type) {
    case 'player_spawn': {
      if (editor) {
        const c = new THREE.Mesh(new THREE.CapsuleGeometry(0.3, 1.1, 4, 8), new THREE.MeshStandardMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.75 }));
        c.position.y = 0.85; g.add(c);
      }
      break;
    }
    case 'zombie_spawner': {
      const boards = new THREE.Group(); boards.name = 'boards';
      for (let i = 0; i < Math.max(1, o.boards || 5); i++) {
        const b = box(1.7, 0.16, 0.06, 0x7a5a3a, 0.95 + i * 0.24);
        b.rotation.z = (i % 2 ? 1 : -1) * 0.12;
        boards.add(b);
      }
      g.add(boards);
      if (editor) {
        const out = new THREE.Mesh(new THREE.ConeGeometry(0.35, 0.8, 8), new THREE.MeshBasicMaterial({ color: 0xef4444 }));
        out.rotation.x = Math.PI / 2; out.position.set(0, 0.4, -(o.outside || 3)); g.add(out);
      }
      break;
    }
    case 'door': {
      let flat = false;
      if (o.asset_glb) {
        const a = await makeAsset({ glb: o.asset_glb, fit_height: o.height || 2.8, fit_max: (o.width || 2.4) + 0.2 });
        g.add(a);
        // a low model (a plank pile) cannot fill the doorway it blocks: board the doorway up behind it so what
        // players see matches the collider, instead of an invisible wall above the pile
        const hb = new THREE.Box3().setFromObject(a);
        flat = !a.userData.missing && (hb.max.y - hb.min.y) < 0.6 * (o.height || 2.8);
        if (flat) a.position.z = (o.depth || 0.3) / 2 + 0.25;
      }
      if (!o.asset_glb || flat) {
        const d = box(o.width || 2.4, o.height || 2.8, o.depth || 0.3, 0x6b4a2f);
        g.add(d);
        const tex = labelTexture([o.label || 'Door', `${o.cost || 0}`], { color: '#ffd28a', size: 34 });
        g.add(panel(tex, 1.2, 0.6, 1.6, (o.depth || 0.3) / 2 + 0.01));
        const back = panel(tex, 1.2, 0.6, 1.6, -(o.depth || 0.3) / 2 - 0.01); back.rotation.y = Math.PI; g.add(back);
      }
      break;
    }
    case 'wall_buy': {
      const w = weapons.find((x) => x.id === o.weapon) || { name: o.weapon };
      const tex = labelTexture([w.name || o.weapon, `${o.cost}`], { color: '#e5e7eb', border: '#e5e7eb', size: 32 });
      g.add(panel(tex, 1.4, 0.7, 0, 0.02));
      if (w.model_glb) {
        const a = await makeAsset({ glb: w.model_glb });
        const b = new THREE.Box3().setFromObject(a);
        const s = b.getSize(new THREE.Vector3());
        const sc = 0.9 / Math.max(0.05, s.x, s.z);
        a.scale.setScalar(sc);
        if (s.z > s.x) a.rotation.y = Math.PI / 2;
        a.position.set(0, -0.05, 0.08);
        g.add(a);
      }
      break;
    }
    case 'perk': {
      const info = PERK_INFO[o.perk] || { label: o.perk, color: '#e879f9' };
      if (o.asset_glb) g.add(await makeAsset({ glb: o.asset_glb, fit_height: 2.0, fit_max: 1.4 }));
      else {
        g.add(box(0.9, 2.0, 0.8, new THREE.Color(info.color).multiplyScalar(0.55)));
        const tex = labelTexture([info.label, `${o.cost}`], { bg: '#111827', color: info.color, size: 30 });
        const p = panel(tex, 0.8, 0.4, 1.55, 0.41); p.name = 'glow'; g.add(p);
      }
      break;
    }
    case 'mystery_box': {
      if (o.asset_glb) g.add(await makeAsset({ glb: o.asset_glb, fit_height: 0.9, fit_max: 2.0 }));
      else {
        g.add(box(1.8, 0.8, 0.8, 0x5b3d22));
        const tex = labelTexture(['?'], { color: '#93c5fd', size: 90, w: 128, h: 128 });
        g.add(panel(tex, 0.5, 0.5, 0.42, 0.41));
      }
      break;
    }
    case 'power_switch': {
      if (o.asset_glb) g.add(await makeAsset({ glb: o.asset_glb, fit_height: 1.0, fit_max: 1.0 }));
      else {
        g.add(box(0.6, 0.9, 0.15, 0x374151, 0));
        const lever = box(0.08, 0.45, 0.08, 0xfacc15, 0.15); lever.name = 'lever'; lever.position.z = 0.12; lever.rotation.x = 0.5; g.add(lever);
      }
      break;
    }
    case 'upgrade_machine': {
      if (o.asset_glb) g.add(await makeAsset({ glb: o.asset_glb, fit_height: 2.2, fit_max: 2.0 }));
      else {
        g.add(box(1.6, 1.4, 1.0, 0x3b2a55));
        g.add(box(1.0, 0.8, 0.7, 0x6d28d9, 1.8, { emissive: 0x4c1d95, emissiveIntensity: 0.6 }));
        const tex = labelTexture(['OVERCHARGER', `${o.cost}`], { bg: '#1e1b4b', color: '#c4b5fd', size: 26 });
        g.add(panel(tex, 1.0, 0.45, 0.9, 0.51));
      }
      break;
    }
    case 'trap': {
      const pad = new THREE.Mesh(new THREE.PlaneGeometry(o.width || 3, o.depth || 3),
        new THREE.MeshStandardMaterial({ map: labelTexture(['/// SHOCK TRAP ///', `${o.cost}`], { bg: '#1f2937', color: '#22d3ee', size: 22 }), roughness: 0.6 }));
      pad.rotation.x = -Math.PI / 2; pad.position.y = 0.03; pad.receiveShadow = true; g.add(pad);
      const sw = box(0.3, 0.5, 0.15, 0x0e7490, 1.1); sw.position.z = -(o.depth || 3) / 2 - 0.1; g.add(sw);
      break;
    }
    case 'light': {
      // Map Maker intensities are small friendly numbers (1-3); three.js lights are physical (candela), where 1.4
      // lights nothing next to a game's flashlight. LAMP_SCALE turns them into lamps that light a room.
      const l = new THREE.PointLight(new THREE.Color(o.color || '#ffd9a0'), (o.intensity ?? 1.5) * LAMP_SCALE, o.range ?? 14, 1.4);
      l.name = 'light'; g.add(l);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(editor ? 0.18 : 0.08, 10, 8), new THREE.MeshBasicMaterial({ color: o.color || '#ffd9a0' }));
      g.add(bulb);
      break;
    }
    case 'ammo_crate': {
      g.add(box(0.9, 0.5, 0.6, 0x3f4a2a));
      g.add(panel(labelTexture(['AMMO', `${o.cost}`], { color: '#fdba74', size: 34 }), 0.6, 0.3, 0.3, 0.31));
      break;
    }
    case 'exit': {
      g.add(box(0.5, 1.1, 0.4, 0x166534));
      const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), new THREE.MeshBasicMaterial({ color: 0x4ade80 }));
      beacon.position.y = 1.25; beacon.name = 'beacon'; g.add(beacon);
      break;
    }
    case 'sound': {
      if (editor) g.add(new THREE.Mesh(new THREE.OctahedronGeometry(0.25), new THREE.MeshBasicMaterial({ color: 0x94a3b8, wireframe: true })));
      break;
    }
    default: break;
  }
  if (editor && o.type !== 'light' && o.type !== 'sound') {
    const arrow = new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0.08, 0), 1.0, 0xffffff, 0.25, 0.15);
    arrow.name = 'facing'; g.add(arrow);
  }
  return g;
}

export async function buildObject(o, level, editor = false) {
  let obj;
  if (o.type === 'brush') obj = makeBrush(o);
  else if (o.type === 'asset') obj = await makeAsset(o);
  else obj = await makeEntity(o, level, editor);
  const root = new THREE.Group();
  root.add(obj);
  root.position.fromArray(o.pos || [0, 0, 0]);
  root.rotation.set(...(o.rot || [0, 0, 0]));
  if (o.type === 'asset') root.scale.fromArray(o.scale || [1, 1, 1]);
  root.userData.levelId = o.id;
  return root;
}

export function skyTexture(top, bottom) {
  const c = document.createElement('canvas'); c.width = 2; c.height = 256;
  const x = c.getContext('2d');
  const gr = x.createLinearGradient(0, 0, 0, 256);
  gr.addColorStop(0, top); gr.addColorStop(0.55, bottom); gr.addColorStop(1, bottom);
  x.fillStyle = gr; x.fillRect(0, 0, 2, 256);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export const LAMP_SCALE = 10;

export function applyEnvironment(scene, level) {
  const s = level.settings || {};
  scene.background = skyTexture(s.sky_top || '#0b1020', s.sky_bottom || '#2a2f3a');
  scene.fog = (s.fog_density || 0) > 0 ? new THREE.FogExp2(new THREE.Color(s.fog_color || '#1a1f2a'), s.fog_density) : null;
  const hemi = new THREE.HemisphereLight(new THREE.Color(s.sky_top || '#8899bb').lerp(new THREE.Color('#ffffff'), 0.4), new THREE.Color(s.ground_color || '#3a3d36'), (s.ambient ?? 0.35) * 2.2);
  hemi.name = 'env_hemi';
  const sun = new THREE.DirectionalLight(new THREE.Color(s.sun_color || '#ffffff'), s.sun_intensity ?? 1);
  const el = THREE.MathUtils.degToRad(s.sun_elevation ?? 40), az = THREE.MathUtils.degToRad(s.sun_azimuth ?? 140);
  sun.position.set(Math.cos(el) * Math.sin(az) * 60, Math.sin(el) * 60, Math.cos(el) * Math.cos(az) * 60);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const half = Math.min(80, (s.ground_size || 90) / 2 + 10);
  Object.assign(sun.shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: 1, far: 200 });
  sun.shadow.bias = -0.0004;
  sun.name = 'env_sun';
  const groundSize = s.ground_size || 0;
  let ground = null;
  if (groundSize > 0) {
    const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(s.ground_color || '#3a3d36'), roughness: 0.95 });
    if (s.ground_texture) {
      const rep = s.ground_tiling || 18;
      mat.map = loadTexture(s.ground_texture, rep, rep);
    }
    ground = new THREE.Mesh(new THREE.PlaneGeometry(groundSize, groundSize), mat);
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; ground.name = 'env_ground';
  }
  return { hemi, sun, ground };
}

// ------------------------------------------------------------------------------------------
// Game
// ------------------------------------------------------------------------------------------

const CSS = `
.cfg-root{position:absolute;inset:0;overflow:hidden;background:#000;font-family:system-ui,Segoe UI,sans-serif;user-select:none}
.cfg-root canvas{display:block;width:100%;height:100%}
.cfg-hud{position:absolute;inset:0;pointer-events:none;color:#f5f5f4;text-shadow:0 2px 4px #000}
.cfg-round{position:absolute;left:28px;bottom:18px;font:900 64px Georgia,serif;color:#b91c1c;letter-spacing:2px}
.cfg-points{position:absolute;left:30px;bottom:96px;font:700 30px system-ui;color:#fde68a}
.cfg-pop{position:absolute;left:150px;font:700 20px system-ui;color:#fde68a;animation:cfgpop 1s ease-out forwards}
@keyframes cfgpop{from{opacity:1;transform:translate(0,0)}to{opacity:0;transform:translate(40px,-40px)}}
.cfg-ammo{position:absolute;right:30px;bottom:24px;text-align:right}
.cfg-ammo b{font:800 38px system-ui}.cfg-ammo span{font:600 18px system-ui;color:#d6d3d1}
.cfg-perks{position:absolute;left:30px;bottom:140px;display:flex;gap:6px}
.cfg-perk{width:34px;height:34px;border-radius:6px;border:2px solid #000a;font:800 11px system-ui;display:flex;align-items:center;justify-content:center;color:#fff}
.cfg-cross{position:absolute;left:50%;top:50%;width:0;height:0}
.cfg-cross i{position:absolute;background:#fffd;box-shadow:0 0 2px #000}
.cfg-hit{position:absolute;left:50%;top:50%;width:26px;height:26px;margin:-13px;opacity:0;transition:opacity .15s}
.cfg-hit:before,.cfg-hit:after{content:'';position:absolute;left:12px;top:-2px;width:2px;height:30px;background:#fff;transform:rotate(45deg)}
.cfg-hit:after{transform:rotate(-45deg)}
.cfg-prompt{position:absolute;left:50%;bottom:26%;transform:translateX(-50%);font:600 20px system-ui;background:#0008;padding:6px 14px;border-radius:6px;display:none}
.cfg-msg{position:absolute;left:50%;top:22%;transform:translateX(-50%);font:800 34px Georgia,serif;color:#fca5a5;text-align:center;opacity:0;transition:opacity .4s}
.cfg-vig{position:absolute;inset:0;box-shadow:inset 0 0 160px 60px #b00;opacity:0;transition:opacity .2s}
.cfg-power{position:absolute;right:30px;top:20px;font:700 16px system-ui;text-align:right;color:#fde68a}
.cfg-overlay{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;background:#000b;color:#fff;gap:12px;pointer-events:auto}
.cfg-overlay h1{font:900 54px Georgia,serif;color:#dc2626;margin:0}
.cfg-overlay p{margin:0;color:#e7e5e4;font-size:17px;max-width:640px;text-align:center;line-height:1.5}
.cfg-overlay button{font:700 17px system-ui;padding:10px 26px;border-radius:8px;border:0;background:#dc2626;color:#fff;cursor:pointer;min-width:220px}
.cfg-overlay button.alt{background:#374151}
.cfg-load{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#a8a29e;font:600 18px system-ui;background:#000}
`;

const _v1 = new THREE.Vector3(), _v2 = new THREE.Vector3(), _v3 = new THREE.Vector3(), _v4 = new THREE.Vector3();
const _box = new THREE.Box3(), _mat = new THREE.Matrix4(), _seg = new THREE.Line3();

function findClip(clips, words) {
  for (const w of words) {
    const c = clips.find((a) => a.name.toLowerCase().includes(w));
    if (c) return c;
  }
  return null;
}

export async function startGame(container, levelIn, opts = {}) {
  const level = JSON.parse(JSON.stringify(levelIn));
  const S = level.settings || {};
  const R = { ...(S.rules || {}) };
  const zombiesMode = level.mode !== 'explore';

  if (!document.getElementById('cfg-style')) {
    const st = document.createElement('style'); st.id = 'cfg-style'; st.textContent = CSS; document.head.appendChild(st);
  }
  const root = document.createElement('div'); root.className = 'cfg-root'; root.tabIndex = 0;
  container.appendChild(root);
  const loading = document.createElement('div'); loading.className = 'cfg-load'; loading.textContent = 'Building the map...';
  root.appendChild(loading);

  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  root.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(75, 1, 0.05, 600);
  const vmScene = new THREE.Scene();
  const vmCamera = new THREE.PerspectiveCamera(60, 1, 0.01, 10);
  vmScene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 1.6));
  const vmKey = new THREE.DirectionalLight(0xffffff, 1.2); vmKey.position.set(1, 2, 1); vmScene.add(vmKey);

  const env = applyEnvironment(scene, level);
  scene.add(env.hemi, env.sun, env.sun.target);
  if (env.ground) scene.add(env.ground);
  const baseHemi = env.hemi.intensity;

  // ---- build world -----------------------------------------------------------------------
  const solidsForPhysics = [], solidsForNav = [];
  const entities = [];
  const spawners = [], doors = [], interactables = [], lights = [], traps = [], sounds = [];
  let spawnPoint = { pos: [0, 0, 0], rot: [0, 0, 0] };
  for (const o of level.objects || []) {
    let root3;
    try { root3 = await buildObject(o, level, false); } catch (e) { console.warn('object failed', o, e); continue; }
    scene.add(root3);
    root3.updateMatrixWorld(true);
    const fwd = new THREE.Vector3(Math.sin(o.rot?.[1] || 0), 0, Math.cos(o.rot?.[1] || 0));
    const ent = { o, obj: root3, pos: new THREE.Vector3().fromArray(o.pos), fwd };
    entities.push(ent);
    if ((o.type === 'brush' || o.type === 'asset') && o.solid !== false) {
      solidsForPhysics.push(root3);
      if (!(o.type === 'brush' && o.walkable)) solidsForNav.push(root3);
    }
    switch (o.type) {
      case 'player_spawn': if ((o.player || 1) === 1) spawnPoint = o; break;
      case 'zombie_spawner': ent.boards = o.boards || 5; ent.maxBoards = o.boards || 5; ent.boardMeshes = root3.getObjectByName('boards'); spawners.push(ent);
        ent.blocker = obbFrom(ent.pos, o.rot?.[1] || 0, 1.0, 0.35, 0, 3.0); break;
      case 'door': ent.open = false; ent.blocker = obbFrom(ent.pos, o.rot?.[1] || 0, (o.width || 2.4) / 2, (o.depth || 0.3) / 2 + 0.05, 0, o.height || 2.8); doors.push(ent); interactables.push(ent); break;
      case 'light': { const l = root3.getObjectByName('light'); if (l) lights.push({ l, base: l.intensity, flicker: !!o.flicker, t: Math.random() * 10 }); break; }
      case 'trap': ent.activeT = 0; ent.cooldownT = 0; traps.push(ent); interactables.push(ent); break;
      case 'sound': sounds.push(ent); break;
      case 'wall_buy': case 'perk': case 'mystery_box': case 'power_switch': case 'upgrade_machine': case 'ammo_crate': case 'exit':
        interactables.push(ent); break;
      default: break;
    }
  }

  function obbFrom(pos, ry, hx, hz, y0, y1) { return { cx: pos.x, cz: pos.z, ry, hx, hz, y0: pos.y + y0, y1: pos.y + y1 }; }

  // ---- collision (BVH over all solid geometry, ground included) ----------------------------
  function mergedBVH(objs, withGround) {
    const geos = [];
    for (const r of objs) {
      r.traverse((m) => {
        if (!m.isMesh || !m.geometry?.attributes?.position) return;
        let g = m.geometry.clone();
        for (const k of Object.keys(g.attributes)) if (k !== 'position') g.deleteAttribute(k);
        g.morphAttributes = {};
        if (g.index) g = g.toNonIndexed();
        g.applyMatrix4(m.matrixWorld);
        geos.push(g);
      });
    }
    if (withGround && env.ground) {
      const gs = S.ground_size;
      const g = new THREE.BoxGeometry(gs, 1, gs).toNonIndexed(); g.translate(0, -0.5, 0);
      for (const k of Object.keys(g.attributes)) if (k !== 'position') g.deleteAttribute(k);
      geos.push(g);
    }
    if (!geos.length) return null;
    const merged = mergeGeometries(geos, false);
    const bvh = new MeshBVH(merged);
    return { geo: merged, bvh };
  }
  const phys = mergedBVH(solidsForPhysics, true);
  const navCol = mergedBVH(solidsForNav, false);

  // ---- navigation: one grid per floor level, linked by stairs and ramps ---------------------
  // Single-floor maps get exactly one layer. Raised walkable floors (lofts, upper storeys) add a
  // layer each; stairs/ramps whose bottom and top land on two layers become links zombies can climb.
  const CELL = 0.5;
  const worldBox = new THREE.Box3();
  for (const e of entities) worldBox.expandByPoint(e.pos);
  if (phys) { phys.geo.computeBoundingBox(); worldBox.union(phys.geo.boundingBox); }
  const halfG = (S.ground_size || 60) / 2;
  const minX = Math.max(worldBox.min.x - 4, -halfG - 4), maxX = Math.min(worldBox.max.x + 4, halfG + 4);
  const minZ = Math.max(worldBox.min.z - 4, -halfG - 4), maxZ = Math.min(worldBox.max.z + 4, halfG + 4);
  const GW = Math.max(4, Math.ceil((maxX - minX) / CELL)), GH = Math.max(4, Math.ceil((maxZ - minZ) / CELL));
  const NC = GW * GH;
  const layerY = [0];
  for (const e of entities) {
    const o = e.o;
    if (o.type === 'brush' && o.walkable && o.shape === 'floor' && o.solid !== false) {
      const top = o.pos[1] + Math.abs(o.scale?.[1] || 0.1);
      if (top >= 1.2 && !layerY.some((y) => Math.abs(y - top) < 0.6)) layerY.push(top);
    }
  }
  layerY.sort((a, b) => a - b);
  const NL = layerY.length;
  const blocked = new Uint8Array(NC * NL);
  const doorCell = new Int16Array(NC * NL).fill(-1);
  const cellOf = (x, z) => {
    const cx = Math.floor((x - minX) / CELL), cz = Math.floor((z - minZ) / CELL);
    if (cx < 0 || cz < 0 || cx >= GW || cz >= GH) return -1;
    return cz * GW + cx;
  };
  const layerOf = (y) => { let k = 0; for (let i = 1; i < NL; i++) if (layerY[i] <= y + 0.6) k = i; return k; };
  const nodeOf = (x, y, z) => { const c = cellOf(x, z); return c < 0 ? -1 : layerOf(y) * NC + c; };
  const cellCenter = (n, out) => { const c = n % NC; return out.set(minX + (c % GW + 0.5) * CELL, layerY[Math.floor(n / NC)], minZ + (Math.floor(c / GW) + 0.5) * CELL); };
  const _down = new THREE.Ray(new THREE.Vector3(), new THREE.Vector3(0, -1, 0));
  for (let k = 0; k < NL; k++) {
    const hy = layerY[k];
    for (let cz = 0; cz < GH; cz++) for (let cx = 0; cx < GW; cx++) {
      const x = minX + (cx + 0.5) * CELL, z = minZ + (cz + 0.5) * CELL;
      const i = k * NC + cz * GW + cx;
      if (navCol) {
        _mat.identity();
        _box.min.set(x - 0.22, hy + 0.45, z - 0.22); _box.max.set(x + 0.22, hy + 1.6, z + 0.22);
        if (navCol.bvh.intersectsBox(_box, _mat)) { blocked[i] = 1; continue; }
      }
      if (k > 0) {   // an upper layer only exists where there is floor at that height
        _down.origin.set(x, hy + 0.5, z);
        const h = phys ? phys.bvh.raycastFirst(_down, THREE.DoubleSide, 0, 1.0) : null;
        if (!h || Math.abs(h.point.y - hy) > 0.4) blocked[i] = 1;
      }
    }
  }
  // stair / ramp links between layers: node -> [{ to, point }]
  const links = new Map();
  const nearestOpen = (k, x, z) => {
    for (let r = 0; r <= 2; r++) for (let dz = -r; dz <= r; dz++) for (let dx = -r; dx <= r; dx++) {
      const c = cellOf(x + dx * CELL, z + dz * CELL);
      if (c >= 0 && !blocked[k * NC + c]) return k * NC + c;
    }
    return -1;
  };
  const addLink = (a, b, point) => { if (!links.has(a)) links.set(a, []); links.get(a).push({ to: b, point }); };
  for (const e of entities) {
    const o = e.o;
    if (!(o.type === 'brush' && o.walkable && (o.shape === 'stairs' || o.shape === 'ramp'))) continue;
    const h = Math.abs(o.scale?.[1] || 1), d = Math.abs(o.scale?.[2] || 1), ry = o.rot?.[1] || 0;
    const sn = Math.sin(ry), cs = Math.cos(ry), reach = d / 2 + 0.45;
    const la = layerY.findIndex((y) => Math.abs(y - o.pos[1]) < 0.6);
    const lb = layerY.findIndex((y) => Math.abs(y - (o.pos[1] + h)) < 0.6);
    if (la < 0 || lb < 0 || la === lb) continue;
    const bottom = new THREE.Vector3(o.pos[0] - sn * reach, layerY[la], o.pos[2] - cs * reach);
    const top = new THREE.Vector3(o.pos[0] + sn * reach, layerY[lb], o.pos[2] + cs * reach);
    const na = nearestOpen(la, bottom.x, bottom.z), nb = nearestOpen(lb, top.x, top.z);
    if (na < 0 || nb < 0) { console.warn('stairs do not connect two open floors', o.id); continue; }
    addLink(na, nb, top); addLink(nb, na, bottom);
  }
  function markObb(obb, val, doorIdx) {
    const r = Math.max(obb.hx, obb.hz) + 0.3;
    const base = layerOf(obb.y0 ?? 0) * NC;
    for (let x = obb.cx - r; x <= obb.cx + r; x += CELL / 2) for (let z = obb.cz - r; z <= obb.cz + r; z += CELL / 2) {
      if (obbDist(obb, x, z) < 0.25) {
        const c = cellOf(x, z); if (c < 0) continue;
        const i = base + c;
        if (val) { blocked[i] |= 2; doorCell[i] = doorIdx; } else { blocked[i] &= ~2; doorCell[i] = -1; }
      }
    }
  }
  function obbDist(obb, x, z) {
    const c = Math.cos(obb.ry), s = Math.sin(obb.ry);
    const dx = x - obb.cx, dz = z - obb.cz;
    const lx = dx * c - dz * s, lz = dx * s + dz * c;   // world -> local (inverse of rotation.y)
    const qx = Math.max(Math.abs(lx) - obb.hx, 0), qz = Math.max(Math.abs(lz) - obb.hz, 0);
    return Math.hypot(qx, qz);
  }
  doors.forEach((d, i) => markObb(d.blocker, 1, i));
  const dist = new Int32Array(NC * NL);
  const bfsQ = new Int32Array(NC * NL);
  function rebuildFlow(px, py, pz) {
    dist.fill(-1);
    let start = nodeOf(px, py ?? 0, pz);
    if (start < 0) return;
    if (blocked[start]) {   // e.g. standing on stairs: use the highest open layer at or below the feet
      const c = start % NC;
      for (let k = NL - 1; k >= 0; k--) if (layerY[k] <= (py ?? 0) + 0.6 && !blocked[k * NC + c]) { start = k * NC + c; break; }
    }
    let qh = 0, qt = 0;
    dist[start] = 0; bfsQ[qt++] = start;
    while (qh < qt) {
      const n = bfsQ[qh++], c = n % NC, base = n - c, cx = c % GW, d = dist[n] + 1;
      if (cx > 0 && !blocked[n - 1] && dist[n - 1] < 0) { dist[n - 1] = d; bfsQ[qt++] = n - 1; }
      if (cx < GW - 1 && !blocked[n + 1] && dist[n + 1] < 0) { dist[n + 1] = d; bfsQ[qt++] = n + 1; }
      if (c >= GW && !blocked[n - GW] && dist[n - GW] < 0) { dist[n - GW] = d; bfsQ[qt++] = n - GW; }
      if (c < NC - GW && !blocked[n + GW] && dist[n + GW] < 0) { dist[n + GW] = d; bfsQ[qt++] = n + GW; }
      const ls = links.get(n);
      if (ls) for (const l of ls) if (dist[l.to] < 0 && !blocked[l.to]) { dist[l.to] = d + 4; bfsQ[qt++] = l.to; }
      void base;
    }
  }
  const NB = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
  function nextCell(n) {
    // lowest-distance neighbour on the same floor (diagonals only when both side cells are open), or a stair link
    const c = n % NC, base = n - c, cx = c % GW, cz = Math.floor(c / GW);
    let best = null, bd = dist[n] < 0 ? 1e9 : dist[n];
    const open = (x, z) => x >= 0 && z >= 0 && x < GW && z < GH && !blocked[base + z * GW + x] && dist[base + z * GW + x] >= 0;
    for (const [dx, dz] of NB) {
      const nx = cx + dx, nz = cz + dz;
      if (!open(nx, nz)) continue;
      if (dx && dz && (!open(cx + dx, cz) || !open(cx, cz + dz))) continue;
      const nd = dist[base + nz * GW + nx] + (dx && dz ? 0.4 : 0);
      if (nd < bd) { bd = nd; best = { node: base + nz * GW + nx }; }
    }
    const ls = departs.get(n);
    if (ls) for (const l of ls) if (dist[l.to] >= 0 && dist[l.to] < bd) { bd = dist[l.to]; best = { node: l.to, link: l.point }; }
    return best;
  }
  // where a zombie may start a climb: the stair end itself and the cells around it. Kept apart from
  // `links` so the distance field only uses the real stair ends.
  const departs = new Map(links);
  for (const [a, ls] of links.entries()) {
    const c = a % NC, base = a - c, cx = c % GW, cz = Math.floor(c / GW);
    for (let dz = -2; dz <= 2; dz++) for (let dx = -2; dx <= 2; dx++) {
      const x = cx + dx, z = cz + dz;
      if (x < 0 || z < 0 || x >= GW || z >= GH) continue;
      const nb = base + z * GW + x;
      if (nb !== a && !blocked[nb] && !departs.has(nb)) departs.set(nb, ls);
    }
  }

  // ---- player -------------------------------------------------------------------------------
  const P = {
    pos: new THREE.Vector3().fromArray(spawnPoint.pos), velY: 0, yaw: (spawnPoint.rot?.[1] || 0) + Math.PI, pitch: 0,
    onGround: false, health: R.player_health || 100, maxHealth: R.player_health || 100, lastHurt: -99,
    points: R.start_points ?? 500, perks: new Set(), stamina: 1, kills: 0, headshots: 0, downs: 0,
  };
  P.pos.y += 0.05;
  const RADIUS = 0.35, HEIGHT = S.player_height || 1.7;
  camera.rotation.order = 'YXZ';

  // ---- weapons --------------------------------------------------------------------------------
  const wdefs = Object.fromEntries((level.weapons || []).map((w) => [w.id, w]));
  const slots = [];
  let cur = 0;
  function giveWeapon(id) {
    const def = wdefs[id]; if (!def) return;
    const have = slots.findIndex((s) => s.def.id === id);
    if (have >= 0) { slots[have].reserve = slots[have].maxReserve; cur = have; equip(); return; }
    const w = { def, mag: def.mag, reserve: def.reserve, maxReserve: def.reserve, upgraded: false, cd: 0, reloadT: 0 };
    if (slots.length < 2) { slots.push(w); cur = slots.length - 1; } else { slots[cur] = w; }
    equip();
  }
  const vmRoot = new THREE.Group(); vmScene.add(vmRoot);
  let vmModel = null, vmKick = 0, swapT = 0;
  const flash = new THREE.PointLight(0xffc070, 0, 6, 2); scene.add(flash);
  const flashSprite = new THREE.Mesh(new THREE.PlaneGeometry(0.16, 0.16), new THREE.MeshBasicMaterial({ color: 0xffd27a, transparent: true, opacity: 0, depthWrite: false, toneMapped: false }));
  vmRoot.add(flashSprite);
  async function equip() {
    swapT = 0.35;
    const w = slots[cur]; if (!w) return;
    const id = w.def.id + (w.upgraded ? '+' : '');
    vmRoot.userData.want = id;
    let model;
    if (w.def.model_glb) {
      const gltf = await loadGLTF(w.def.model_glb);
      if (vmRoot.userData.want !== id) return;
      if (gltf) {
        model = SkeletonUtils.clone(gltf.scene);
        const b = new THREE.Box3().setFromObject(model); const s = b.getSize(new THREE.Vector3());
        if (w.def.model_rot_y != null) model.rotation.y = THREE.MathUtils.degToRad(w.def.model_rot_y);
        else if (s.x > s.z * 1.3) model.rotation.y = Math.PI / 2;
        const len = { pistol: 0.32, sniper: 0.8, lmg: 0.75, shotgun: 0.68, rifle: 0.66, smg: 0.5 }[w.def.id] || 0.55;
        const b2 = new THREE.Box3().setFromObject(model); const s2 = b2.getSize(new THREE.Vector3());
        model.scale.multiplyScalar(len / Math.max(0.05, s2.x, s2.y, s2.z));
        const b3 = new THREE.Box3().setFromObject(model); const c3 = b3.getCenter(new THREE.Vector3());
        model.position.sub(c3);
        model.userData.len = len;
      }
    }
    if (!model) {
      model = new THREE.Group();
      const len = w.def.id === 'pistol' ? 0.28 : 0.6;
      const mt = new THREE.MeshStandardMaterial({ color: 0x2b2d31, metalness: 0.6, roughness: 0.4 });
      const body = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.09, len), mt); model.add(body);
      const grip = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.13, 0.06), new THREE.MeshStandardMaterial({ color: 0x3b2f24 }));
      grip.position.set(0, -0.09, len * 0.25); grip.rotation.x = -0.25; model.add(grip);
      model.userData.len = len;
    }
    if (w.upgraded) model.traverse((m) => { if (m.isMesh) { m.material = m.material.clone(); m.material.emissive = new THREE.Color(0x6d28d9); m.material.emissiveIntensity = 0.35; } });
    if (vmModel) vmRoot.remove(vmModel);
    vmModel = model; vmRoot.add(model);
    flashSprite.position.set(0, 0.02, -(model.userData.len || 0.5) * 0.55 - 0.04);
    updateHud();
  }

  // ---- enemies -------------------------------------------------------------------------------
  const enemyTypes = (level.enemies || []).map((e) => ({ ...e }));
  for (const et of enemyTypes) { et.gltf = et.model_glb ? await loadGLTF(et.model_glb) : null; }
  const zombies = [];
  const drops = [];
  function makeZombieModel(et) {
    const g = new THREE.Group();
    let mixer = null, clips = {};
    const H = 1.8 * (et.scale || 1);
    if (et.gltf) {
      const m = SkeletonUtils.clone(et.gltf.scene);
      m.traverse((x) => { if (x.isMesh) { x.castShadow = true; x.frustumCulled = false; } });
      const b = new THREE.Box3().setFromObject(m);
      m.scale.multiplyScalar(H / Math.max(0.1, b.max.y - b.min.y));
      const b2 = new THREE.Box3().setFromObject(m); m.position.y -= b2.min.y;
      if (et.model_rot_y) m.rotation.y = THREE.MathUtils.degToRad(et.model_rot_y);
      g.add(m);
      const anims = et.gltf.animations || [];
      if (anims.length) {
        mixer = new THREE.AnimationMixer(m);
        clips = {
          walk: findClip(anims, ['walk', 'shamble', 'move']), run: findClip(anims, ['run', 'sprint', 'charge']),
          attack: findClip(anims, ['attack', 'bite', 'swipe', 'hit_player', 'punch']), death: findClip(anims, ['death', 'die', 'dead']),
          hit: findClip(anims, ['hit', 'react', 'flinch']), idle: findClip(anims, ['idle', 'roar']),
        };
      }
    } else {
      const col = new THREE.Color(et.color || '#6b7f5a');
      const mt = new THREE.MeshStandardMaterial({ color: col, roughness: 0.9 });
      const cloth = new THREE.MeshStandardMaterial({ color: col.clone().multiplyScalar(0.5), roughness: 0.95 });
      const s = et.scale || 1;
      const torso = new THREE.Mesh(new THREE.BoxGeometry(0.46 * s, 0.62 * s, 0.26 * s), cloth); torso.position.y = 1.2 * s;
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.24 * s, 0.28 * s, 0.24 * s), mt); head.position.y = 1.66 * s;
      const legL = new THREE.Mesh(new THREE.BoxGeometry(0.16 * s, 0.86 * s, 0.18 * s), cloth); legL.geometry.translate(0, -0.43 * s, 0); legL.position.set(-0.12 * s, 0.88 * s, 0);
      const legR = legL.clone(); legR.position.x = 0.12 * s;
      const armL = new THREE.Mesh(new THREE.BoxGeometry(0.12 * s, 0.6 * s, 0.12 * s), mt); armL.geometry.translate(0, -0.3 * s, 0); armL.position.set(-0.3 * s, 1.46 * s, 0); armL.rotation.x = -1.3;
      const armR = armL.clone(); armR.position.x = 0.3 * s;
      for (const p of [torso, head, legL, legR, armL, armR]) { p.castShadow = true; g.add(p); }
      g.userData.limbs = { legL, legR, armL, armR, torso };
    }
    return { g, mixer, clips };
  }
  function playClip(z, name, once = false) {
    if (!z.mixer || !z.clips[name] || z.clipName === name) return !!z.clips[name];
    const a = z.mixer.clipAction(z.clips[name]);
    a.reset(); a.setLoop(once ? THREE.LoopOnce : THREE.LoopRepeat); a.clampWhenFinished = once;
    if (z.action) a.crossFadeFrom(z.action, 0.2, false);
    a.play(); z.action = a; z.clipName = name;
    return true;
  }

  // ---- round state -----------------------------------------------------------------------
  const G = {
    round: 0, toSpawn: 0, spawnT: 0, breakT: 3, state: 'break', power: false, activeZones: new Set((level.zones || []).filter((z) => z.active_at_start).map((z) => z.id)),
    instakill: 0, double: 0, over: false, paused: true, time: 0, box: null, upgrading: null, flowT: 0, boardT: 0, roundBoardPts: 0,
  };
  if (!G.activeZones.size) G.activeZones.add('start');
  const zoneName = (id) => ((level.zones || []).find((z) => z.id === id) || {}).name || id;
  function zombieHealth(r) {
    const base = R.zombie_health_base || 150, per = R.zombie_health_per_round || 100;
    if (r < 10) return base + per * (r - 1);
    return (base + per * 8) * Math.pow(1.1, r - 9);
  }

  // ---- HUD ------------------------------------------------------------------------------------
  const hud = document.createElement('div'); hud.className = 'cfg-hud';
  hud.innerHTML = `<div class="cfg-round"></div><div class="cfg-points"></div><div class="cfg-perks"></div>
    <div class="cfg-ammo"><b></b><br><span></span></div><div class="cfg-cross"></div><div class="cfg-hit"></div>
    <div class="cfg-prompt"></div><div class="cfg-msg"></div><div class="cfg-vig"></div><div class="cfg-power"></div>`;
  root.appendChild(hud);
  const $ = (c) => hud.querySelector(c);
  const cross = $('.cfg-cross');
  for (let i = 0; i < 4; i++) { const t = document.createElement('i'); cross.appendChild(t); }
  if (!zombiesMode) { $('.cfg-round').style.display = 'none'; $('.cfg-points').style.display = 'none'; $('.cfg-ammo').style.display = 'none'; }
  let msgTimer = 0;
  function message(text, secs = 2.5) { const m = $('.cfg-msg'); m.innerHTML = text; m.style.opacity = 1; msgTimer = secs; }
  function popPoints(n) {
    if (!zombiesMode) return;
    const d = document.createElement('div'); d.className = 'cfg-pop'; d.textContent = (n > 0 ? '+' : '') + n;
    d.style.bottom = (100 + Math.random() * 20) + 'px'; d.style.color = n > 0 ? '#fde68a' : '#f87171';
    hud.appendChild(d); setTimeout(() => d.remove(), 1000);
  }
  function addPoints(n) { if (G.double > 0 && n > 0) n *= 2; P.points += n; popPoints(n); updateHud(); }
  function updateHud() {
    $('.cfg-round').textContent = G.round > 0 ? G.round : '';
    $('.cfg-points').textContent = P.points;
    const w = slots[cur];
    if (w) {
      $('.cfg-ammo b').textContent = `${w.mag} / ${w.reserve}`;
      $('.cfg-ammo span').textContent = w.def.name + (w.upgraded ? ' +' : '') + (slots.length > 1 ? `   [${cur + 1}/${slots.length}]` : '');
    }
    $('.cfg-perks').innerHTML = [...P.perks].map((p) => `<div class="cfg-perk" style="background:${(PERK_INFO[p] || {}).color || '#777'}" title="${(PERK_INFO[p] || {}).label || p}">${((PERK_INFO[p] || {}).label || p).split(' ').map((s) => s[0]).join('')}</div>`).join('');
    const pw = [];
    if (G.instakill > 0) pw.push(`ONE SHOT ${Math.ceil(G.instakill)}s`);
    if (G.double > 0) pw.push(`DOUBLE CASH ${Math.ceil(G.double)}s`);
    $('.cfg-power').innerHTML = pw.join('<br>');
  }
  function hitmarker(head) { const h = $('.cfg-hit'); h.style.opacity = 1; h.style.filter = head ? 'drop-shadow(0 0 3px red)' : ''; setTimeout(() => (h.style.opacity = 0), 90); }

  // ---- audio (synthesised; level sounds used when set) -----------------------------------------
  let actx = null;
  const audioBufs = new Map();
  function ac() { if (!actx) { try { actx = new (window.AudioContext || window.webkitAudioContext)(); } catch (_) {} } return actx; }
  async function loadBuf(url) {
    if (!url || !ac()) return null;
    if (!audioBufs.has(url)) audioBufs.set(url, fetch(url).then((r) => r.arrayBuffer()).then((b) => actx.decodeAudioData(b)).catch(() => null));
    return audioBufs.get(url);
  }
  function playBuf(buf, vol = 0.6, rate = 1) {
    if (!buf || !actx) return;
    const s = actx.createBufferSource(); s.buffer = buf; s.playbackRate.value = rate;
    const g = actx.createGain(); g.gain.value = vol; s.connect(g).connect(actx.destination); s.start();
  }
  function noise(dur, freq, vol, type = 'lowpass') {
    const a = ac(); if (!a) return;
    const n = Math.floor(a.sampleRate * dur); const b = a.createBuffer(1, n, a.sampleRate); const d = b.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 2.5);
    const s = a.createBufferSource(); s.buffer = b;
    const f = a.createBiquadFilter(); f.type = type; f.frequency.value = freq;
    const g = a.createGain(); g.gain.value = vol;
    s.connect(f).connect(g).connect(a.destination); s.start();
  }
  function tone(freq, dur, vol = 0.15, type = 'square', slide = 0) {
    const a = ac(); if (!a) return;
    const o = a.createOscillator(); o.type = type; o.frequency.value = freq;
    if (slide) o.frequency.exponentialRampToValueAtTime(Math.max(30, freq + slide), a.currentTime + dur);
    const g = a.createGain(); g.gain.setValueAtTime(vol, a.currentTime); g.gain.exponentialRampToValueAtTime(0.001, a.currentTime + dur);
    o.connect(g).connect(a.destination); o.start(); o.stop(a.currentTime + dur);
  }
  const SND = S.sounds || {};
  const sfx = {
    shot: (w) => { if (SND.gunshot) loadBuf(SND.gunshot).then((b) => playBuf(b, 0.5, 0.9 + Math.random() * 0.2)); else noise(w.pellets > 1 ? 0.35 : 0.18, w.damage > 100 ? 1400 : 2600, 0.5); },
    reload: () => { tone(900, 0.05, 0.08); setTimeout(() => tone(600, 0.06, 0.08), 250); },
    buy: () => { tone(660, 0.08, 0.1, 'triangle'); setTimeout(() => tone(990, 0.12, 0.1, 'triangle'), 80); },
    deny: () => tone(140, 0.25, 0.12, 'sawtooth'),
    hurt: () => noise(0.25, 500, 0.4),
    groan: () => { if (SND.zombie) loadBuf(SND.zombie).then((b) => playBuf(b, 0.25, 0.8 + Math.random() * 0.4)); else tone(90 + Math.random() * 40, 0.6, 0.05, 'sawtooth', -30); },
    round: () => { tone(110, 1.2, 0.12, 'sawtooth', -40); setTimeout(() => tone(82, 1.6, 0.12, 'sawtooth', -20), 500); },
    board: () => noise(0.12, 900, 0.3, 'bandpass'),
    pickup: () => { tone(520, 0.1, 0.1, 'sine'); setTimeout(() => tone(780, 0.15, 0.1, 'sine'), 90); },
  };
  let musicSrc = null;
  async function startMusic() {
    if (!S.music || musicSrc) return;
    const b = await loadBuf(S.music); if (!b) return;
    musicSrc = actx.createBufferSource(); musicSrc.buffer = b; musicSrc.loop = true;
    const g = actx.createGain(); g.gain.value = 0.25; musicSrc.connect(g).connect(actx.destination); musicSrc.start();
  }
  const ambient = [];
  async function startAmbient() {
    for (const s of sounds) {
      if (!s.o.audio) continue;
      const b = await loadBuf(s.o.audio); if (!b) continue;
      const src = actx.createBufferSource(); src.buffer = b; src.loop = true;
      const g = actx.createGain(); g.gain.value = 0; src.connect(g).connect(actx.destination); src.start();
      ambient.push({ s, g, src });
    }
  }

  // ---- input ----------------------------------------------------------------------------------
  const keys = {};
  let mouseDown = false, aim = false, locked = false, wantFire = false;
  const onKey = (e, down) => {
    if (G.over) return;
    keys[e.code] = down;
    if (!down) return;
    if (e.code === 'KeyR') reload();
    if (e.code === 'KeyF' || e.code === 'KeyE') interact();
    if (e.code === 'Digit1' && slots[0]) { cur = 0; equip(); }
    if (e.code === 'Digit2' && slots[1]) { cur = 1; equip(); }
    if (e.code === 'KeyQ' && slots.length > 1) { cur = (cur + 1) % slots.length; equip(); }
  };
  const kd = (e) => onKey(e, true), ku = (e) => onKey(e, false);
  const md = (e) => { if (!locked) return; if (e.button === 0) { mouseDown = true; wantFire = true; } if (e.button === 2) aim = true; };
  const mu = (e) => { if (e.button === 0) mouseDown = false; if (e.button === 2) aim = false; };
  const mm = (e) => {
    if (!locked) return;
    const sens = 0.0022 * (aim ? 0.6 : 1);
    P.yaw -= e.movementX * sens; P.pitch -= e.movementY * sens;
    P.pitch = Math.max(-1.5, Math.min(1.5, P.pitch));
  };
  const wh = (e) => { if (locked && slots.length > 1) { cur = (cur + (e.deltaY > 0 ? 1 : -1) + slots.length) % slots.length; equip(); } };
  const plc = () => {
    locked = document.pointerLockElement === renderer.domElement;
    if (!locked && !G.over) pause(true); else if (locked) pause(false);
  };
  const ctx = (e) => e.preventDefault();
  document.addEventListener('keydown', kd); document.addEventListener('keyup', ku);
  renderer.domElement.addEventListener('mousedown', md); document.addEventListener('mouseup', mu);
  document.addEventListener('mousemove', mm); renderer.domElement.addEventListener('wheel', wh, { passive: true });
  document.addEventListener('pointerlockchange', plc); renderer.domElement.addEventListener('contextmenu', ctx);
  let padPrev = {};

  // ---- overlay menus ----------------------------------------------------------------------------
  let overlay = null;
  function showOverlay(html, buttons) {
    if (overlay) overlay.remove();
    overlay = document.createElement('div'); overlay.className = 'cfg-overlay';
    overlay.innerHTML = html;
    for (const [label, fn, alt] of buttons) {
      const b = document.createElement('button'); b.textContent = label; if (alt) b.className = 'alt';
      b.onclick = (e) => { e.stopPropagation(); fn(); }; overlay.appendChild(b);
    }
    root.appendChild(overlay);
  }
  function hideOverlay() { if (overlay) { overlay.remove(); overlay = null; } }
  function lock() {
    ac()?.resume?.(); startMusic(); if (!ambient.length) startAmbient();
    G.paused = false; hideOverlay(); root.focus();
    try { const pr = renderer.domElement.requestPointerLock(); if (pr && pr.catch) pr.catch(() => {}); } catch (_) {}
  }
  function pause(on) {
    G.paused = on;
    if (on) {
      const exitBtn = opts.onExit ? [['Back to the editor', () => stop(), true]] : [];
      showOverlay(`<h1>${zombiesMode ? 'PAUSED' : (level.name || 'Map')}</h1><p>${controlsText()}</p>`, [['Resume', lock], ['Restart', restart, true], ...exitBtn]);
    } else hideOverlay();
  }
  function controlsText() {
    return zombiesMode
      ? 'WASD move · Shift sprint · Space jump · Mouse aim/fire (right = aim down sights) · R reload · F buy / rebuild boards · 1/2/Q/wheel switch weapon · Esc pause. Gamepad works too.'
      : 'WASD move · Shift sprint · Space jump · Mouse look · Esc pause';
  }
  function restart() {
    hideOverlay();
    const o = { ...opts }; stop(true);
    startGame(container, levelIn, o).then((h) => { if (opts.onRestart) opts.onRestart(h); });
  }

  // ---- interactions ----------------------------------------------------------------------------
  function canAfford(c) { if (P.points >= c) return true; sfx.deny(); message('Not enough points', 1.2); return false; }
  function nearestInteractable() {
    let best = null, bd = 1.9;
    const lookDir = _v1.set(-Math.sin(P.yaw), 0, -Math.cos(P.yaw));
    for (const e of interactables) {
      if (e.o.type === 'door' && e.open) continue;
      let p = e.pos;
      if (e.o.type === 'door') p = _v2.copy(e.pos);
      const dx = p.x - P.pos.x, dz = p.z - P.pos.z;
      let d = Math.hypot(dx, dz);
      if (e.o.type === 'trap') d = Math.max(0, d - 1.0);
      if (e.o.type === 'door') d = obbDist(e.blocker, P.pos.x, P.pos.z);
      if (Math.abs(p.y - P.pos.y) > 2.5) continue;
      const facing = d < 0.6 ? 1 : (dx * lookDir.x + dz * lookDir.z) / Math.max(0.01, Math.hypot(dx, dz));
      if (d < bd && facing > 0.2) { bd = d; best = e; }
    }
    return best;
  }
  function nearestWindow() {
    for (const s of spawners) {
      if (s.boards >= s.maxBoards) continue;
      if (Math.hypot(s.pos.x - P.pos.x, s.pos.z - P.pos.z) < 2.2) return s;
    }
    return null;
  }
  function promptFor(e) {
    if (!e) return '';
    const o = e.o;
    const needPower = o.requires_power && !G.power;
    switch (o.type) {
      case 'door': return `Press F to open ${o.label || 'door'} <b>[${o.cost}]</b>`;
      case 'wall_buy': { const w = wdefs[o.weapon]; if (!w) return ''; const own = slots.find((s) => s.def.id === o.weapon); return own ? `Press F for ${w.name} ammo <b>[${Math.round(o.cost / 2)}]</b>` : `Press F to buy ${w.name} <b>[${o.cost}]</b>`; }
      case 'perk': { const info = PERK_INFO[o.perk] || {}; if (needPower) return 'You need to turn on the power'; if (P.perks.has(o.perk)) return `You already have ${info.label}`; return `Press F to buy ${info.label} <b>[${o.cost}]</b>`; }
      case 'mystery_box': if (G.box && G.box.ent === e) return G.box.ready ? `Press F to take ${G.box.w.name}` : ''; return `Press F for a random weapon <b>[${o.cost}]</b>`;
      case 'power_switch': return G.power ? '' : 'Press F to turn on the power';
      case 'upgrade_machine': { if (needPower) return 'You need to turn on the power'; if (G.upgrading) return G.upgrading.ready ? 'Press F to take your weapon' : 'Overcharging...'; const w = slots[cur]; if (!w) return ''; if (w.upgraded) return 'This weapon is already overcharged'; return `Press F to overcharge ${w.def.name} <b>[${o.cost}]</b>`; }
      case 'trap': if (needPower) return 'You need to turn on the power'; if (e.activeT > 0) return 'Trap active'; if (e.cooldownT > 0) return 'Trap cooling down'; return `Press F to activate the trap <b>[${o.cost}]</b>`;
      case 'ammo_crate': return `Press F to refill ammo <b>[${o.cost}]</b>`;
      case 'exit': return needPower ? 'You need to turn on the power' : `Press F: ${o.label || 'Escape'} <b>[${o.cost}]</b>`;
      default: return '';
    }
  }
  function interact() {
    if (G.paused || G.over || !zombiesMode) return;
    const e = nearestInteractable();
    if (!e) return;
    const o = e.o;
    const needPower = o.requires_power && !G.power;
    switch (o.type) {
      case 'door':
        if (!canAfford(o.cost)) return;
        addPoints(-o.cost); sfx.buy(); openDoor(e); break;
      case 'wall_buy': {
        const w = wdefs[o.weapon]; if (!w) return;
        const own = slots.find((s) => s.def.id === o.weapon);
        const c = own ? Math.round(o.cost / 2) : o.cost;
        if (own && own.reserve >= own.maxReserve) return;
        if (!canAfford(c)) return;
        addPoints(-c); sfx.buy(); giveWeapon(o.weapon); break;
      }
      case 'perk':
        if (needPower || P.perks.has(o.perk) || !canAfford(o.cost)) return;
        addPoints(-o.cost); sfx.buy(); P.perks.add(o.perk);
        if (o.perk === 'iron_hide') { P.maxHealth = 250; P.health = 250; }
        message((PERK_INFO[o.perk] || {}).label || o.perk, 1.5); updateHud(); break;
      case 'mystery_box': {
        if (G.box && G.box.ent === e) {
          if (G.box.ready) { giveWeapon(G.box.w.id); sfx.pickup(); scene.remove(G.box.mesh); G.box = null; }
          return;
        }
        if (G.box || !canAfford(o.cost)) return;
        const pool = (level.weapons || []).filter((w) => w.in_box && !slots.some((s) => s.def.id === w.id));
        if (!pool.length) { message('The crate is empty', 1.5); return; }
        addPoints(-o.cost); sfx.buy();
        const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 0.4), new THREE.MeshBasicMaterial({ transparent: true, side: THREE.DoubleSide, toneMapped: false }));
        mesh.position.copy(e.pos).add(new THREE.Vector3(0, 1.3, 0)); mesh.rotation.y = o.rot?.[1] || 0; scene.add(mesh);
        G.box = { ent: e, pool, t: 0, ready: false, w: pool[0], mesh, last: -1 };
        break;
      }
      case 'power_switch':
        if (G.power) return;
        G.power = true; sfx.round(); message('The power is on', 2.5);
        { const lever = e.obj.getObjectByName('lever'); if (lever) lever.rotation.x = -0.6; }
        for (const L of lights) L.base *= 1.6;
        env.hemi.intensity = baseHemi * 1.4;
        break;
      case 'upgrade_machine': {
        if (needPower) return;
        if (G.upgrading) { if (G.upgrading.ready) { const s = G.upgrading.slot; slots.splice(Math.min(cur, slots.length), slots.length < 2 ? 0 : 1, s); cur = slots.indexOf(s); equip(); G.upgrading = null; sfx.pickup(); } return; }
        const w = slots[cur]; if (!w || w.upgraded || !canAfford(o.cost)) return;
        addPoints(-o.cost); sfx.buy();
        slots.splice(cur, 1);
        w.upgraded = true; w.def = { ...w.def, damage: w.def.damage * 2, mag: Math.round(w.def.mag * 1.5), reserve: Math.round(w.def.reserve * 1.5), name: w.def.name };
        w.mag = w.def.mag; w.maxReserve = w.def.reserve; w.reserve = w.def.reserve;
        G.upgrading = { slot: w, t: 3, ready: false };
        if (!slots.length) giveWeapon(R.start_weapon || 'pistol');
        cur = 0; equip();
        break;
      }
      case 'trap':
        if (needPower || e.activeT > 0 || e.cooldownT > 0 || !canAfford(o.cost)) return;
        addPoints(-o.cost); sfx.buy(); e.activeT = o.duration || 20; message('Trap active', 1.2); break;
      case 'ammo_crate': {
        const w = slots[cur]; if (!w || w.reserve >= w.maxReserve || !canAfford(o.cost)) return;
        addPoints(-o.cost); sfx.buy(); w.reserve = w.maxReserve; updateHud(); break;
      }
      case 'exit':
        if (needPower || !canAfford(o.cost)) return;
        addPoints(-o.cost); win(); break;
      default: break;
    }
  }
  function openDoor(e) {
    e.open = true;
    const idx = doors.indexOf(e);
    markObb(e.blocker, 0, idx);
    if (e.o.opens_zone) { G.activeZones.add(e.o.opens_zone); message(`${zoneName(e.o.opens_zone)} is open`, 1.6); }
    e.anim = 0;
  }

  // ---- shooting ---------------------------------------------------------------------------------
  const ray = new THREE.Ray();
  const tracers = [];
  function fire() {
    const w = slots[cur];
    if (!w || w.cd > 0 || w.reloadT > 0 || swapT > 0) return;
    if (w.mag <= 0) { if (w.reserve > 0) reload(); else { sfx.deny(); w.cd = 0.3; } return; }
    const rate = w.def.rate * (P.perks.has('rapid_fire') ? 1.33 : 1);
    w.cd = 1 / Math.max(0.2, rate);
    w.mag -= 1;
    sfx.shot(w.def);
    vmKick = 1; flash.intensity = 4; flashSprite.material.opacity = 1; flashSprite.rotation.z = Math.random() * 3;
    camera.getWorldPosition(_v1); flash.position.copy(_v1);
    P.pitch += 0.012 + w.def.damage / 8000;
    const spread = (w.def.spread || 0.01) * (aim ? 0.35 : 1) * (keys.KeyW || keys.KeyS || keys.KeyA || keys.KeyD ? 1.6 : 1);
    const pellets = w.def.pellets || 1;
    let hitAny = false, head = false;
    for (let p = 0; p < pellets; p++) {
      const dir = _v2.set((Math.random() - 0.5) * 2 * spread, (Math.random() - 0.5) * 2 * spread, -1).normalize().applyQuaternion(camera.quaternion);
      ray.set(_v1, dir);
      let wallDist = 200;
      if (phys) { const h = phys.bvh.raycastFirst(ray, THREE.DoubleSide, 0, 200); if (h) wallDist = h.distance; }
      let bestZ = null, bestT = wallDist, bestHead = false;
      for (const z of zombies) {
        if (z.dead) continue;
        const s = z.et.scale || 1;
        // head sphere, then body capsule
        const hc = _v3.copy(z.pos).setY(z.pos.y + 1.62 * s);
        const th = raySphere(ray, hc, 0.17 * s);
        if (th !== null && th < bestT) { bestT = th; bestZ = z; bestHead = true; continue; }
        const tb = rayCapsule(ray, z.pos, 1.45 * s, 0.32 * s);
        if (tb !== null && tb < bestT) { bestT = tb; bestZ = z; bestHead = false; }
      }
      if (bestZ) {
        const falloff = bestT > 25 ? Math.max(0.5, 1 - (bestT - 25) / 60) : 1;
        let dmg = w.def.damage * falloff * (bestHead ? 2.2 : 1);
        if (G.instakill > 0) dmg = 1e9;
        damageZombie(bestZ, dmg, bestHead, dir);
        hitAny = true; head = head || bestHead;
      } else if (wallDist < 200) {
        impact(ray.at(wallDist - 0.02, new THREE.Vector3()));
      }
      if (p === 0) tracer(_v1, ray.at(Math.min(bestT, 60), new THREE.Vector3()));
    }
    if (hitAny) hitmarker(head);
    updateHud();
  }
  function raySphere(r, c, rad) {
    const oc = _v4.subVectors(r.origin, c); const b = oc.dot(r.direction); const cc = oc.lengthSq() - rad * rad;
    const h = b * b - cc; if (h < 0) return null; const t = -b - Math.sqrt(h); return t > 0 ? t : null;
  }
  function rayCapsule(r, base, h, rad) {
    // vertical cylinder test, good enough for upright enemies
    const ox = r.origin.x - base.x, oz = r.origin.z - base.z, dx = r.direction.x, dz = r.direction.z;
    const a = dx * dx + dz * dz; if (a < 1e-6) return null;
    const b = ox * dx + oz * dz, c = ox * ox + oz * oz - rad * rad;
    const disc = b * b - a * c; if (disc < 0) return null;
    const t = (-b - Math.sqrt(disc)) / a; if (t <= 0) return null;
    const y = r.origin.y + r.direction.y * t - base.y;
    return (y >= 0.1 && y <= h) ? t : null;
  }
  const puffGeo = new THREE.SphereGeometry(0.05, 6, 4);
  function impact(p) {
    const m = new THREE.Mesh(puffGeo, new THREE.MeshBasicMaterial({ color: 0xcccccc, transparent: true, opacity: 0.8 }));
    m.position.copy(p); scene.add(m); tracers.push({ m, t: 0.25, puff: true });
  }
  function tracer(a, b) {
    const g = new THREE.BufferGeometry().setFromPoints([a.clone().add(new THREE.Vector3(0, -0.06, 0)), b]);
    const l = new THREE.Line(g, new THREE.LineBasicMaterial({ color: 0xffe7a0, transparent: true, opacity: 0.5 }));
    scene.add(l); tracers.push({ m: l, t: 0.05 });
  }
  function reload() {
    const w = slots[cur];
    if (!w || w.reloadT > 0 || w.mag >= w.def.mag || w.reserve <= 0) return;
    w.reloadT = w.def.reload * (P.perks.has('quick_hands') ? 0.5 : 1);
    sfx.reload();
  }

  // ---- zombies ----------------------------------------------------------------------------------
  function pickEnemyType() {
    const ok = enemyTypes.filter((e) => (e.from_round || 1) <= G.round);
    const pool = ok.length ? ok : enemyTypes.slice(0, 1);
    let tot = pool.reduce((s, e) => s + (e.weight || 1), 0), r = Math.random() * tot;
    for (const e of pool) { r -= e.weight || 1; if (r <= 0) return e; }
    return pool[0];
  }
  function spawnZombie() {
    const act = spawners.filter((s) => G.activeZones.has(s.o.zone));
    if (!act.length) return false;
    act.sort((a, b) => a.pos.distanceToSquared(P.pos) - b.pos.distanceToSquared(P.pos));
    const s = act[Math.floor(Math.random() * Math.min(act.length, 3))];
    const et = pickEnemyType() || { scale: 1 };
    const { g, mixer, clips } = makeZombieModel(et);
    const outside = s.o.outside || 3;
    const start = s.pos.clone().addScaledVector(s.fwd, -outside);
    g.position.copy(start); scene.add(g);
    const runChance = G.round >= (R.run_from_round || 4) ? Math.min(0.85, 0.15 * (G.round - (R.run_from_round || 4) + 1)) : 0;
    const runner = Math.random() < runChance;
    const z = {
      et, g, mixer, clips, pos: start, state: 'window', window: s, hp: zombieHealth(G.round) * (et.health_mult || 1), dead: false,
      speed: (runner ? (R.run_speed || 3.6) : (R.zombie_speed || 1.6)) * (et.speed_mult || 1) * (0.9 + Math.random() * 0.2),
      runner, atkT: 0, tearT: 1.2, phase: Math.random() * 6, groanT: 2 + Math.random() * 6, deadT: 0, yaw: 0,
    };
    playClip(z, runner && clips.run ? 'run' : 'walk');
    zombies.push(z);
    return true;
  }
  function damageZombie(z, dmg, head, dir) {
    z.hp -= dmg;
    if (z.hp <= 0) {
      killZombie(z, head);
    } else {
      addPoints(R.hit_points ?? 10);
      z.pos.addScaledVector(_v3.set(dir.x, 0, dir.z).normalize(), 0.05);
      if (z.mixer && z.clips.hit && Math.random() < 0.3) { /* light flinch */ }
    }
  }
  function killZombie(z, head, quiet = false) {
    z.dead = true; z.deadT = 3.5; P.kills += 1; if (head) P.headshots += 1;
    if (!quiet) addPoints(head ? (R.headshot_points ?? 100) : (R.kill_points ?? 60));
    if (!playClip(z, 'death', true)) z.fall = 0;
    if (Math.random() < (R.drop_chance ?? 0.03)) spawnDrop(z.pos.clone());
  }
  const DROP_TYPES = [
    { id: 'ammo', label: 'AMMO CACHE', color: '#fbbf24' }, { id: 'instakill', label: 'ONE SHOT', color: '#f87171' },
    { id: 'double', label: 'DOUBLE CASH', color: '#4ade80' }, { id: 'blast', label: 'SHOCKWAVE', color: '#60a5fa' },
  ];
  function spawnDrop(p) {
    const d = DROP_TYPES[Math.floor(Math.random() * DROP_TYPES.length)];
    const m = new THREE.Mesh(new THREE.OctahedronGeometry(0.28), new THREE.MeshBasicMaterial({ color: d.color, toneMapped: false }));
    m.position.copy(p).setY(p.y + 0.9); scene.add(m);
    const l = new THREE.PointLight(new THREE.Color(d.color), 2, 4); m.add(l);
    drops.push({ d, m, t: 25 });
  }
  function takeDrop(dr) {
    sfx.pickup(); message(dr.d.label, 1.8);
    if (dr.d.id === 'ammo') for (const s of slots) { s.reserve = s.maxReserve; s.mag = s.def.mag; }
    if (dr.d.id === 'instakill') G.instakill = 30;
    if (dr.d.id === 'double') G.double = 30;
    if (dr.d.id === 'blast') { for (const z of zombies) if (!z.dead) killZombie(z, false, true); addPoints(400); }
    updateHud();
  }
  function groundHeight(x, z, fromY) {
    if (!phys) return 0;
    ray.origin.set(x, fromY + 1.0, z); ray.direction.set(0, -1, 0);
    const h = phys.bvh.raycastFirst(ray, THREE.DoubleSide, 0, 4);
    return h ? h.point.y : fromY;
  }
  function stepZombie(z, dt) {
    if (z.mixer) z.mixer.update(dt * (z.runner ? 1.3 : 1));
    if (z.dead) {
      z.deadT -= dt;
      if (z.fall !== undefined) { z.fall = Math.min(1, z.fall + dt * 3); z.g.rotation.x = -z.fall * Math.PI / 2; }
      if (z.deadT < 1) z.g.position.y -= dt * 0.6;
      return;
    }
    z.groanT -= dt; if (z.groanT <= 0) { z.groanT = 4 + Math.random() * 8; if (z.pos.distanceTo(P.pos) < 18) sfx.groan(); }
    const s = z.window;
    let target = null;
    if (z.state === 'window') {
      target = s.pos;
      if (Math.hypot(s.pos.x - z.pos.x, s.pos.z - z.pos.z) < 0.7) {
        if (s.boards > 0) {
          z.tearT -= dt; playClip(z, 'attack');
          if (z.tearT <= 0) { z.tearT = 1.1; s.boards -= 1; updateBoards(s); sfx.board(); }
          target = null;
        } else { z.state = 'enter'; z.enterT = 0; }
      }
    }
    if (z.state === 'enter') {
      z.enterT += dt;
      const inside = s.pos.clone().addScaledVector(s.fwd, 1.1);
      z.pos.lerp(inside, Math.min(1, dt * 3));
      if (z.enterT > 0.7) { z.state = 'chase'; playClip(z, z.runner && z.clips.run ? 'run' : 'walk'); }
    }
    const dP = Math.hypot(P.pos.x - z.pos.x, P.pos.z - z.pos.z);
    if (z.state === 'chase') {
      if (dP < 1.15 && Math.abs(P.pos.y - z.pos.y) < 1.6) {
        target = null; z.atkT -= dt; playClip(z, 'attack');
        if (z.atkT <= 0) { z.atkT = 1.0; hurtPlayer(z.et.damage || 30); }
      } else {
        z.atkT = Math.min(z.atkT, 0.35);
        playClip(z, z.runner && z.clips.run ? 'run' : 'walk');
        // a zombie that started up or down a stair keeps going until it reaches the other end
        if (z.link && (Math.hypot(z.link.x - z.pos.x, z.link.z - z.pos.z) < 0.5 || (z.linkT -= dt) <= 0)) z.link = null;
        if (dP < 3.5 && Math.abs(P.pos.y - z.pos.y) < 1) { target = P.pos; z.link = null; }
        else if (z.link) target = z.link;
        else {
          const ni = nodeOf(z.pos.x, z.pos.y, z.pos.z);
          const nx = ni >= 0 ? nextCell(ni) : null;
          if (nx && nx.link) { z.link = nx.link; z.linkT = 8; target = z.link; }
          else if (nx) target = cellCenter(nx.node, new THREE.Vector3());
          else target = P.pos;
        }
      }
    }
    if (target && z.state !== 'enter') {
      const dx = target.x - z.pos.x, dz = target.z - z.pos.z, d = Math.hypot(dx, dz) || 1;
      let mx = dx / d, mz = dz / d;
      for (const o of zombies) {
        if (o === z || o.dead) continue;
        const ox = z.pos.x - o.pos.x, oz = z.pos.z - o.pos.z, od = Math.hypot(ox, oz);
        if (od < 0.7 && od > 0.001) { mx += ox / od * (0.7 - od) * 2; mz += oz / od * (0.7 - od) * 2; }
      }
      const ml = Math.hypot(mx, mz) || 1; mx /= ml; mz /= ml;
      const step = z.speed * dt;
      const nx = z.pos.x + mx * step, nz = z.pos.z + mz * step;
      if (z.state === 'window') { z.pos.x = nx; z.pos.z = nz; }
      else {
        const lk = layerOf(z.pos.y) * NC;
        const free = (x, zz) => { if (z.link) return true; const c = cellOf(x, zz); return c >= 0 && !blocked[lk + c]; };
        if (free(nx, nz)) { z.pos.x = nx; z.pos.z = nz; }
        else if (free(nx, z.pos.z)) z.pos.x = nx;
        else if (free(z.pos.x, nz)) z.pos.z = nz;
      }
      const want = Math.atan2(mx, mz);
      let dy = want - z.yaw; while (dy > Math.PI) dy -= Math.PI * 2; while (dy < -Math.PI) dy += Math.PI * 2;
      z.yaw += dy * Math.min(1, dt * 8);
    } else if (z.state === 'chase') {
      z.yaw = Math.atan2(P.pos.x - z.pos.x, P.pos.z - z.pos.z);
    }
    if (z.state !== 'window') z.pos.y = groundHeight(z.pos.x, z.pos.z, z.pos.y);
    z.g.position.copy(z.pos); z.g.rotation.y = z.yaw;
    if (!z.mixer && z.g.userData.limbs) {
      z.phase += dt * z.speed * 3.2;
      const L = z.g.userData.limbs, sw = Math.sin(z.phase) * 0.6;
      L.legL.rotation.x = sw; L.legR.rotation.x = -sw;
      L.armL.rotation.x = -1.3 + Math.sin(z.phase * 0.5) * 0.15; L.armR.rotation.x = -1.3 - Math.sin(z.phase * 0.5) * 0.15;
    }
    for (const t of traps) {
      if (t.activeT <= 0) continue;
      if (obbDist({ cx: t.pos.x, cz: t.pos.z, ry: t.o.rot?.[1] || 0, hx: (t.o.width || 3) / 2, hz: (t.o.depth || 3) / 2 }, z.pos.x, z.pos.z) < 0.01) killZombie(z, false);
    }
  }
  function updateBoards(s) {
    if (!s.boardMeshes) return;
    s.boardMeshes.children.forEach((b, i) => { b.visible = i < s.boards; });
  }
  function hurtPlayer(d) {
    if (G.over || P.invuln > 0) return;
    P.health -= d; P.lastHurt = G.time; sfx.hurt();
    if (P.health <= 0) {
      if (P.perks.has('second_wind')) {
        P.perks.delete('second_wind'); P.health = P.maxHealth; P.invuln = 3; P.downs += 1;
        message('Second Wind!', 1.5);
        for (const z of zombies) if (!z.dead && z.pos.distanceTo(P.pos) < 4) killZombie(z, false, true);
        updateHud();
      } else gameOver();
    }
  }
  function gameOver() {
    G.over = true; document.exitPointerLock?.();
    const exitBtn = opts.onExit ? [['Back to the editor', () => stop(), true]] : [];
    showOverlay(`<h1>GAME OVER</h1><p>You survived <b>${Math.max(0, G.round - 1)}</b> round${G.round === 2 ? '' : 's'} · ${P.kills} kills · ${P.headshots} headshots · ${P.points} points</p>`, [['Play again', restart], ...exitBtn]);
  }
  function win() {
    G.over = true; document.exitPointerLock?.();
    const exitBtn = opts.onExit ? [['Back to the editor', () => stop(), true]] : [];
    showOverlay(`<h1 style="color:#4ade80">YOU ESCAPED</h1><p>Round ${G.round} · ${P.kills} kills · ${P.headshots} headshots</p>`, [['Play again', restart], ...exitBtn]);
  }
  const boardWait = { t: 0 };

  // ---- player physics -------------------------------------------------------------------------
  const STEP = 0.45;   // anything lower than this is stepped onto (kerbs, stairs); walls block above it
  function resolveWalls() {
    // capsule from knee height to the head: pushes out of walls and ceilings, ignores the floor
    if (!phys) return;
    _seg.start.set(P.pos.x, P.pos.y + STEP + RADIUS, P.pos.z);
    _seg.end.set(P.pos.x, P.pos.y + Math.max(STEP + RADIUS + 0.05, HEIGHT - RADIUS), P.pos.z);
    _box.makeEmpty(); _box.expandByPoint(_seg.start); _box.expandByPoint(_seg.end);
    _box.min.addScalar(-RADIUS); _box.max.addScalar(RADIUS);
    const triPoint = new THREE.Vector3(), capPoint = new THREE.Vector3();
    let px = 0, pz = 0, ceil = false;
    phys.bvh.shapecast({
      intersectsBounds: (b) => b.intersectsBox(_box),
      intersectsTriangle: (tri) => {
        const dist = tri.closestPointToSegment(_seg, triPoint, capPoint);
        if (dist < RADIUS) {
          const depth = RADIUS - dist;
          const dir = capPoint.sub(triPoint).normalize();
          if (dir.y < -0.6) { ceil = true; return; }
          if (dir.y > 0.6) return;            // floor-like surfaces are handled by the ground rays
          const hl = Math.hypot(dir.x, dir.z) || 1;
          _seg.start.x += dir.x / hl * depth; _seg.start.z += dir.z / hl * depth;
          _seg.end.x += dir.x / hl * depth; _seg.end.z += dir.z / hl * depth;
          px += dir.x / hl * depth; pz += dir.z / hl * depth;
        }
      },
    });
    P.pos.x += px; P.pos.z += pz;
    if (ceil && P.velY > 0) P.velY = 0;
  }
  const GROUND_OFFS = [[0, 0], [0.22, 0], [-0.22, 0], [0, 0.22], [0, -0.22]];
  function groundUnder(x, z, fromY) {
    if (!phys) return -Infinity;
    let best = -Infinity;
    for (const [ox, oz] of GROUND_OFFS) {
      ray.origin.set(x + ox, fromY, z + oz); ray.direction.set(0, -1, 0);
      const h = phys.bvh.raycastFirst(ray, THREE.DoubleSide, 0, 50);
      if (h && h.point.y > best) best = h.point.y;
    }
    return best;
  }
  function pushOutObb(obb) {
    if (P.pos.y + HEIGHT < obb.y0 || P.pos.y > obb.y1) return;
    const c = Math.cos(obb.ry), s = Math.sin(obb.ry);
    const dx = P.pos.x - obb.cx, dz = P.pos.z - obb.cz;
    const lx = dx * c - dz * s, lz = dx * s + dz * c;
    const qx = Math.max(-obb.hx, Math.min(obb.hx, lx)), qz = Math.max(-obb.hz, Math.min(obb.hz, lz));
    let ex = lx - qx, ez = lz - qz; let d = Math.hypot(ex, ez);
    if (d >= RADIUS) return;
    let nx, nz;
    if (d < 1e-5) { // centre inside: push out along the shallow axis
      const px = obb.hx - Math.abs(lx), pz = obb.hz - Math.abs(lz);
      if (px < pz) { nx = Math.sign(lx) || 1; nz = 0; d = -px; } else { nx = 0; nz = Math.sign(lz) || 1; d = -pz; }
    } else { nx = ex / d; nz = ez / d; }
    const push = RADIUS - d;
    const wx = nx * c + nz * s, wz = -nx * s + nz * c;  // local -> world
    P.pos.x += wx * push; P.pos.z += wz * push;
  }
  function stepPlayer(dt) {
    const fleet = P.perks.has('fleet_foot') ? 1.2 : 1;
    let f = 0, r = 0;
    if (keys.KeyW) f += 1; if (keys.KeyS) f -= 1; if (keys.KeyD) r += 1; if (keys.KeyA) r -= 1;
    f += pad.f; r += pad.r;
    const len = Math.hypot(f, r); if (len > 1) { f /= len; r /= len; }
    const sprint = (keys.ShiftLeft || keys.ShiftRight || pad.sprint) && f > 0.3 && P.stamina > 0.05 && !aim;
    P.stamina = Math.max(0, Math.min(1, P.stamina + (sprint ? -dt / 4 : dt / 3)));
    const speed = (sprint ? 7.0 : aim ? 2.6 : 4.4) * fleet;
    const sx = Math.sin(P.yaw), cz = Math.cos(P.yaw);
    const mvx = (-sx * f + cz * r) * speed * dt, mvz = (-cz * f - sx * r) * speed * dt;
    if ((keys.Space || pad.jump) && P.onGround) { P.velY = 6.2; P.onGround = false; }
    P.velY += -20 * dt;
    const steps = 4;
    let grounded = false;
    const collideAll = () => {
      resolveWalls();
      for (const d of doors) if (!d.open) pushOutObb(d.blocker);
      for (const s of spawners) pushOutObb(s.blocker);
    };
    const wasGround = P.onGround;
    for (let i = 0; i < steps; i++) {
      P.pos.x += mvx / steps; P.pos.z += mvz / steps; P.pos.y += P.velY * dt / steps;
      collideAll();
      const gy = groundUnder(P.pos.x, P.pos.z, P.pos.y + STEP + 0.05);
      if (gy > -Infinity) {
        if (P.pos.y <= gy + 0.001 && P.velY <= 0) { P.pos.y = gy; P.velY = 0; grounded = true; }
        else if ((wasGround || grounded) && P.velY <= 0 && P.pos.y - gy < 0.4) { P.pos.y = gy; P.velY = 0; grounded = true; } // stick to ramps / stairs going down
      }
    }
    P.onGround = grounded;
    if (P.pos.y < -30) { P.pos.fromArray(spawnPoint.pos); P.pos.y += 0.5; P.velY = 0; }
    P.moving = len > 0.1; P.sprinting = sprint;
  }
  const pad = { f: 0, r: 0, sprint: false, jump: false };
  function pollPad(dt) {
    const gp = (navigator.getGamepads ? [...navigator.getGamepads()] : []).find((g) => g && g.connected);
    pad.f = 0; pad.r = 0; pad.jump = false;
    if (!gp) return;
    const dz = (v) => (Math.abs(v) < 0.15 ? 0 : v);
    pad.r = dz(gp.axes[0]); pad.f = -dz(gp.axes[1]);
    const lx = dz(gp.axes[2] || 0), ly = dz(gp.axes[3] || 0);
    const b = (i) => !!(gp.buttons[i] && gp.buttons[i].pressed);
    const ads = b(6);
    P.yaw -= lx * dt * (ads ? 1.6 : 3.0); P.pitch -= ly * dt * (ads ? 1.2 : 2.2);
    P.pitch = Math.max(-1.5, Math.min(1.5, P.pitch));
    pad.jump = b(0); pad.use = b(2);
    if (b(10)) pad.sprint = true; if (pad.f < 0.3) pad.sprint = false;
    pad.ads = ads; pad.fire = b(7);
    const edge = (i) => b(i) && !padPrev[i];
    if (edge(2)) { const e = nearestInteractable(); if (e || nearestWindow()) interact(); else reload(); }
    if (edge(3) && slots.length > 1) { cur = (cur + 1) % slots.length; equip(); }
    if (edge(9)) { if (G.paused) lock(); else { document.exitPointerLock?.(); pause(true); } }
    padPrev = Object.fromEntries(gp.buttons.map((x, i) => [i, x.pressed]));
    if (G.paused && edge(0)) lock();
  }

  // ---- main loop ------------------------------------------------------------------------------
  function resize() {
    const w = root.clientWidth || window.innerWidth, h = root.clientHeight || window.innerHeight;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); vmCamera.aspect = w / h; vmCamera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize); ro.observe(root); resize();
  renderer.autoClear = false;
  let last = performance.now(), raf = 0, stopped = false, bob = 0;
  function frame(now) {
    if (stopped) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    pollPad(dt);
    if (!G.paused && !G.over) tick(dt);
    // camera
    P.camY = P.camY === undefined ? P.pos.y : (P.pos.y > P.camY ? P.camY + (P.pos.y - P.camY) * Math.min(1, dt * 14) : P.pos.y);
    camera.position.set(P.pos.x, P.camY + HEIGHT - 0.1, P.pos.z);
    bob += dt * (P.moving && P.onGround ? (P.sprinting ? 13 : 9) : 0);
    camera.position.y += Math.sin(bob) * (P.moving ? 0.03 : 0);
    camera.rotation.set(P.pitch, P.yaw, 0);
    const ads = aim || pad.ads;
    camera.fov += ((ads ? 55 : 75) - camera.fov) * Math.min(1, dt * 12); camera.updateProjectionMatrix();
    // viewmodel
    const w = slots[cur];
    vmKick = Math.max(0, vmKick - dt * 10);
    const reloadDip = w && w.reloadT > 0 ? Math.sin(Math.min(1, 1 - w.reloadT / (w.def.reload || 1)) * Math.PI) * 0.18 : 0;
    const swapDip = swapT > 0 ? swapT * 0.6 : 0;
    const tx = ads ? 0 : 0.17, ty = (ads ? -0.115 : -0.17) - reloadDip - swapDip, tz = ads ? -0.3 : -0.38;
    vmRoot.position.lerp(_v1.set(tx + Math.sin(bob * 0.5) * (P.moving ? 0.006 : 0), ty + Math.abs(Math.cos(bob * 0.5)) * (P.moving ? 0.006 : 0), tz + vmKick * 0.05), Math.min(1, dt * 14));
    vmRoot.rotation.set(vmKick * 0.08 + reloadDip * 2, 0, reloadDip * 1.2);
    vmRoot.visible = zombiesMode && !!w;
    flash.intensity = Math.max(0, flash.intensity - dt * 40); flashSprite.material.opacity = Math.max(0, flashSprite.material.opacity - dt * 25);
    // sun follows the player for crisp shadows
    env.sun.target.position.set(P.pos.x, 0, P.pos.z);
    const so = env.sun.position.clone().normalize().multiplyScalar(60);
    env.sun.position.copy(env.sun.target.position).add(so);
    renderer.clear();
    renderer.render(scene, camera);
    renderer.clearDepth();
    if (vmRoot.visible) renderer.render(vmScene, vmCamera);
  }
  function tick(dt) {
    G.time += dt;
    stepPlayer(dt);
    if (P.invuln > 0) P.invuln -= dt;
    if (G.time - P.lastHurt > 4 && P.health < P.maxHealth) P.health = Math.min(P.maxHealth, P.health + 60 * dt);
    $('.cfg-vig').style.opacity = Math.max(0, 1 - P.health / P.maxHealth) * 0.9;
    // weapon timers
    for (const s of slots) { s.cd = Math.max(0, s.cd - dt); }
    swapT = Math.max(0, swapT - dt);
    const w = slots[cur];
    if (w && w.reloadT > 0) {
      w.reloadT -= dt;
      if (w.reloadT <= 0) { const need = w.def.mag - w.mag, take = Math.min(need, w.reserve); w.mag += take; w.reserve -= take; w.reloadT = 0; updateHud(); }
    }
    const firing = mouseDown || pad.fire;
    if (w && (wantFire || (firing && w.def.auto))) fire();
    if (pad.fire && !w?.def.auto && !pad.firePrev) fire();
    pad.firePrev = pad.fire; wantFire = false;
    // crosshair
    const spread = w ? (w.def.spread || 0.01) * ((aim || pad.ads) ? 0.35 : 1) * (P.moving ? 1.6 : 1) : 0.01;
    const gap = 6 + spread * 500;
    const lines = cross.children;
    const pos = [[-gap - 10, -1, 10, 2], [gap, -1, 10, 2], [-1, -gap - 10, 2, 10], [-1, gap, 2, 10]];
    for (let i = 0; i < 4; i++) Object.assign(lines[i].style, { left: pos[i][0] + 'px', top: pos[i][1] + 'px', width: pos[i][2] + 'px', height: pos[i][3] + 'px' });
    cross.style.display = (aim || pad.ads) || !zombiesMode ? 'none' : '';
    // interact prompt and board rebuilding
    const e = zombiesMode ? nearestInteractable() : null;
    let ptxt = promptFor(e);
    const win_ = zombiesMode && !e ? nearestWindow() : null;
    if (win_) {
      ptxt = 'Hold F to rebuild the barrier';
      if (keys.KeyF || keys.KeyE || pad.use) {
        boardWait.t -= dt;
        if (boardWait.t <= 0) {
          boardWait.t = 0.6; win_.boards += 1; updateBoards(win_); sfx.board();
          if (G.roundBoardPts < 500) { addPoints(R.board_points ?? 10); G.roundBoardPts += R.board_points ?? 10; }
        }
      } else boardWait.t = 0;
    }
    const pr = $('.cfg-prompt'); pr.innerHTML = ptxt; pr.style.display = ptxt ? 'block' : 'none';
    if (msgTimer > 0) { msgTimer -= dt; if (msgTimer <= 0) $('.cfg-msg').style.opacity = 0; }
    // lights
    for (const L of lights) {
      if (!L.flicker) { L.l.intensity = L.base; continue; }
      L.t += dt; L.l.intensity = L.base * (Math.sin(L.t * 23) > 0.85 || Math.random() < 0.02 ? 0.2 : 1);
    }
    for (const a of ambient) {
      const d = a.s.pos.distanceTo(P.pos), rng = a.s.o.range || 18;
      a.g.gain.value = Math.max(0, 1 - d / rng) * (a.s.o.volume ?? 0.6);
    }
    // doors sliding away
    for (const d of doors) {
      if (!d.open || d.anim === undefined || d.anim >= 1) continue;
      d.anim = Math.min(1, d.anim + dt * 1.5);
      d.obj.position.y = d.pos.y + d.anim * ((d.o.height || 2.8) + 0.2);
      if (d.anim >= 1) d.obj.visible = false;
    }
    for (const t of tracers) { t.t -= dt; if (t.puff) t.m.scale.multiplyScalar(1 + dt * 6); if (t.t <= 0) scene.remove(t.m); }
    for (let i = tracers.length - 1; i >= 0; i--) if (tracers[i].t <= 0) tracers.splice(i, 1);
    // traps
    for (const t of traps) {
      if (t.activeT > 0) { t.activeT -= dt; if (t.activeT <= 0) t.cooldownT = t.o.cooldown || 40; }
      else if (t.cooldownT > 0) t.cooldownT -= dt;
      const pad3 = t.obj.children[0]?.children?.[0];
      if (pad3?.material) pad3.material.emissive = new THREE.Color(t.activeT > 0 && Math.random() < 0.5 ? 0x22d3ee : 0x000000);
    }
    // mystery box spin
    if (G.box) {
      G.box.t += dt;
      if (!G.box.ready) {
        const idx = Math.floor(G.box.t * 8) % G.box.pool.length;
        if (idx !== G.box.last) {
          G.box.last = idx; G.box.w = G.box.pool[Math.floor(Math.random() * G.box.pool.length)];
          G.box.mesh.material.map = labelTexture([G.box.w.name], { color: '#93c5fd', size: 40, w: 384, h: 128 }); G.box.mesh.material.needsUpdate = true;
        }
        G.box.mesh.position.y = G.box.ent.pos.y + 0.8 + Math.min(1, G.box.t / 3) * 0.6;
        if (G.box.t > 3) { G.box.ready = true; G.box.t = 0; sfx.pickup(); }
      } else if (G.box.t > 9) { scene.remove(G.box.mesh); G.box = null; }
    }
    if (G.upgrading && !G.upgrading.ready) { G.upgrading.t -= dt; if (G.upgrading.t <= 0) { G.upgrading.ready = true; sfx.pickup(); message('Weapon overcharged - take it', 1.5); } }
    // powerups
    if (G.instakill > 0) G.instakill -= dt;
    if (G.double > 0) G.double -= dt;
    for (const dr of drops) {
      dr.t -= dt; dr.m.rotation.y += dt * 2; dr.m.visible = dr.t > 5 || Math.sin(dr.t * 12) > 0;
      if (dr.m.position.distanceTo(_v1.copy(P.pos).setY(P.pos.y + 0.9)) < 1.3) { takeDrop(dr); dr.t = 0; }
      if (dr.t <= 0) scene.remove(dr.m);
    }
    for (let i = drops.length - 1; i >= 0; i--) if (drops[i].t <= 0) drops.splice(i, 1);
    if ((G.instakill > 0 || G.double > 0) && Math.floor(G.time * 2) !== Math.floor((G.time - dt) * 2)) updateHud();
    if (!zombiesMode) return;
    // flow field toward the player
    G.flowT -= dt;
    if (G.flowT <= 0) { G.flowT = 0.35; rebuildFlow(P.pos.x, P.pos.y, P.pos.z); }
    // rounds
    if (G.state === 'break') {
      G.breakT -= dt;
      if (G.breakT <= 0) {
        G.round += 1; G.state = 'active'; G.roundBoardPts = 0;
        G.toSpawn = (R.zombies_base || 6) + (R.zombies_per_round || 3) * (G.round - 1);
        G.spawnT = 1.0; sfx.round(); message(`ROUND ${G.round}`, 2.5); updateHud();
        if (R.max_rounds > 0 && G.round > R.max_rounds) { G.round -= 1; win(); return; }
      }
    } else {
      G.spawnT -= dt;
      const alive = zombies.filter((z) => !z.dead).length;
      if (G.toSpawn > 0 && G.spawnT <= 0 && alive < (R.max_alive || 24)) {
        if (spawnZombie()) G.toSpawn -= 1;
        G.spawnT = Math.max(0.35, 2.2 - G.round * 0.12);
      }
      if (G.toSpawn <= 0 && alive === 0) { G.state = 'break'; G.breakT = R.round_break || 8; message(`Round ${G.round} survived`, 2); }
    }
    for (const z of zombies) stepZombie(z, dt);
    for (let i = zombies.length - 1; i >= 0; i--) if (zombies[i].dead && zombies[i].deadT <= 0) { scene.remove(zombies[i].g); zombies.splice(i, 1); }
  }

  function stop(silent = false) {
    if (stopped) return;
    stopped = true; cancelAnimationFrame(raf);
    document.removeEventListener('keydown', kd); document.removeEventListener('keyup', ku);
    document.removeEventListener('mouseup', mu); document.removeEventListener('mousemove', mm);
    document.removeEventListener('pointerlockchange', plc);
    if (document.pointerLockElement) document.exitPointerLock();
    ro.disconnect();
    try { musicSrc?.stop(); ambient.forEach((a) => a.src.stop()); actx?.close(); } catch (_) {}
    renderer.dispose(); root.remove();
    if (!silent && opts.onExit) opts.onExit();
  }

  // ---- go -------------------------------------------------------------------------------------
  if (zombiesMode) giveWeapon(R.start_weapon || (level.weapons?.[0]?.id) || 'pistol');
  updateHud();
  loading.remove();
  if (opts.autoLock === false) pause(true);
  else showOverlay(`<h1>${(level.name || 'MAP').replace(/_/g, ' ').toUpperCase()}</h1><p>${level.description || ''}</p><p>${controlsText()}</p>`, [['Click to play', lock], ...(opts.onExit ? [['Back to the editor', () => stop(), true]] : [])]);
  G.paused = true;
  raf = requestAnimationFrame(frame);
  const handle = {
    stop, level, debug: { G, P, zombies, slots, spawners, doors, blocked, GW, GH, layerY, links, nodeOf, layerOf, dist, rebuildFlow, interact, giveWeapon, spawnZombie, tick, openDoor, fire, reload, camera, interactables, nearestInteractable },
  };
  return handle;
}
