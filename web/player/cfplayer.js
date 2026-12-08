// CodeForge web player: runs a CodeForge engine game (scene JSON + Lua scripts + assets) in the browser.
// three.js draws it, luau-web (Luau in WebAssembly) runs the same Luau scripts the native engine runs, and the cf.* API
// below mirrors engine/src/lua_runtime.rs + world.rs. Differences from the native engine are listed in
// skills/unified_engine.md (web export) and docs/WEB_EXPORT.md.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as SkeletonUtils from 'three/addons/utils/SkeletonUtils.js';
import { LuauState } from '../lib/luau-web/index.js';

const PI = Math.PI;

// ------------------------------------------------------------------------------------------------
// error log (same messages as the native engine, shown in a small panel)
const errors = [];
const errBox = document.getElementById('cf-errors');
function err(msg) {
  msg = String(msg);
  if (errors.includes(msg) || errors.length >= 200) return;
  errors.push(msg);
  console.error(msg);
  if (errBox) {
    errBox.style.display = 'block';
    errBox.textContent = errors.slice(-8).join('\n');
  }
}
const logs = [];
function logMissing(what, name) { err(`${what}: no entity named '${name}' (spawn it first, or check the spelling)`); }

// ------------------------------------------------------------------------------------------------
// small value helpers (Lua tables arrive as JS objects / arrays; nil arrives as null)
const isNum = (v) => typeof v === 'number' && isFinite(v);
const num = (v, d) => (isNum(v) ? v : d);
const optNum = (v) => (isNum(v) ? v : undefined);
const bool = (v, d) => (typeof v === 'boolean' ? v : d);
const str = (v) => (typeof v === 'string' ? v : (isNum(v) ? String(v) : undefined));
function vec3(v) {
  if (v == null) return null;
  if (isNum(v)) return [v, v, v];
  if (Array.isArray(v)) {
    if (v.length >= 2 && isNum(v[0]) && isNum(v[1])) return [v[0], v[1], num(v[2], 0)];
    return null;
  }
  if (typeof v === 'object') {
    const a = v.x ?? v[1], b = v.y ?? v[2], c = v.z ?? v[3];
    if (isNum(a) && isNum(b)) return [a, b, num(c, 0)];
  }
  return null;
}
function colorOf(v) {
  const hex = (h) => [((h >> 16) & 255) / 255, ((h >> 8) & 255) / 255, (h & 255) / 255, 1];
  if (isNum(v)) return hex(v >>> 0);
  if (typeof v === 'string') {
    let s = v.trim().replace(/^#/, '').replace(/^0x/, '');
    const h = parseInt(s, 16);
    if (isNaN(h)) return null;
    if (s.length === 8) return [((h >>> 24) & 255) / 255, ((h >> 16) & 255) / 255, ((h >> 8) & 255) / 255, (h & 255) / 255];
    return hex(h);
  }
  if (Array.isArray(v) && v.length >= 3) return [num(v[0], 0), num(v[1], 0), num(v[2], 0), num(v[3], 1)];
  if (v && typeof v === 'object') {
    const g = (k, i) => (isNum(v[k]) ? v[k] : v[i]);
    if (isNum(g('r', 1)) && isNum(g('g', 2)) && isNum(g('b', 3))) return [g('r', 1), g('g', 2), g('b', 3), num(g('a', 4), 1)];
  }
  return null;
}
const srgb = (c) => new THREE.Color().setRGB(c[0], c[1], c[2], THREE.SRGBColorSpace);
const cssColor = (c, op = 1) => `rgba(${Math.round(c[0] * 255)},${Math.round(c[1] * 255)},${Math.round(c[2] * 255)},${(c[3] ?? 1) * op})`;
// Data handed to Luau is cleaned first (no nulls inside tables), then sent across as JSON (see player/prelude.luau).
function clean(v) {
  if (v === null || v === undefined) return undefined;
  if (Array.isArray(v)) return v.map(clean).filter((x) => x !== undefined);
  if (typeof v === 'object') {
    const o = {};
    for (const [k, x] of Object.entries(v)) { const c = clean(x); if (c !== undefined) o[k] = c; }
    return o;
  }
  return v;
}
// Several return values (Luau `local x, y, z = cf.get_position(n)`).
const multi = (...a) => ({ __multi: true, values: a });
const assetUrl = (p) => 'assets/' + String(p).replace(/\\/g, '/').replace(/^\/+/, '').replace(/^assets\//, '');

// ------------------------------------------------------------------------------------------------
// boot data
// Game files are re-checked on every load (no-cache), so an updated game never runs with old scripts.
const NC = { cache: 'no-cache' };
const game = await (await fetch('game.json', NC)).json();
const scene = await (await fetch(game.scene, NC)).json();
document.title = game.title || scene.window_title || scene.name || 'CodeForge game';
const THREE_UNITS = scene.light_units === 'three';
// three.js has no physical camera exposure; Bevy's default (ev100 9.7) divides by about 1000.
const K_POINT = THREE_UNITS ? 1 : 1 / (4 * PI * 998);
const K_DIR = THREE_UNITS ? 1 : 1 / 998;
const K_AMB = THREE_UNITS ? 1 : PI / 998;
const dataFiles = {};
await Promise.all((game.data || []).map(async (p) => {
  try { dataFiles[p] = await (await fetch(assetUrl(p), NC)).json(); } catch (e) { /* load_json reports it */ }
}));

// ------------------------------------------------------------------------------------------------
// renderer, scene, camera
const canvas = document.getElementById('cf-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = num(scene.exposure, 1);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const world = new THREE.Scene();
const sky = scene.sky_color || [0.07, 0.1, 0.16];
world.background = srgb(sky);
const fogC = scene.fog_color || sky;
if (num(scene.fog_density, 0) > 0) world.fog = new THREE.FogExp2(srgb(fogC), scene.fog_density);
const ambient = new THREE.AmbientLight(srgb(scene.ambient_color || [1, 1, 1]), num(scene.ambient_light, 0.45) * K_AMB);
world.add(ambient);
const camera = new THREE.PerspectiveCamera(num(scene.camera_fov, 60), window.innerWidth / window.innerHeight, num(scene.camera_near, 0.1), num(scene.camera_far, 1000));
camera.rotation.order = 'YXZ';
world.add(camera);
let camYaw = 0, camPitch = -0.1, scriptCamera = false;
window.addEventListener('resize', () => {
  renderer.setSize(window.innerWidth, window.innerHeight);
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
});
const shadowDistance = num(scene.shadow_distance, Math.min(num(scene.camera_far, 1000), 100));
let sunLight = null, sunOffset = new THREE.Vector3(10, 20, 10);

// ------------------------------------------------------------------------------------------------
// entities
const ents = new Map(); // name -> ent
let camName = 'camera';
const camEnt = { name: 'camera', obj: camera, kind: 'camera', vis: true, culled: false };
let autoName = 0;
function getEnt(name, what) {
  if (name === 'camera' || name === camName) return camEnt;
  const e = ents.get(name);
  if (!e && what) logMissing(what, name);
  return e;
}
function refreshVisible(e) { e.obj.visible = e.vis && !e.culled; }
function despawn(name) {
  const e = ents.get(name);
  if (!e) return;
  const doomed = [];
  e.obj.traverse((o) => { if (o.userData.cfName) doomed.push(o.userData.cfName); });
  for (const n of doomed) {
    const d = ents.get(n);
    if (d && (d === e || isDescendant(d.obj, e.obj))) {
      d.dead = true;
      ents.delete(n);
      bodies.delete(n);
      controllers.delete(n);
    }
  }
  e.obj.parent?.remove(e.obj);
  e.obj.traverse((o) => {
    if (o.isMesh && o.userData.ownMaterial) disposeMaterial(o.material);
  });
}
function isDescendant(o, root) { for (let p = o; p; p = p.parent) if (p === root) return true; return false; }
function disposeMaterial(m) { (Array.isArray(m) ? m : [m]).forEach((x) => x?.dispose?.()); }

// ---- spawn options (same names and defaults as parse_spawn_opts) ----
const KINDS = ['model', 'box', 'sphere', 'cylinder', 'cone', 'plane', 'circle', 'ring', 'capsule', 'octahedron', 'light', 'empty', 'line'];
function parseSpawn(t) {
  t = t || {};
  const o = {};
  o.model = str(t.model);
  let kind = str(t.kind);
  if (!kind) kind = o.model ? 'model' : (t.light != null ? 'light' : 'box');
  o.kind = kind.toLowerCase();
  if (o.kind === 'glb') o.kind = 'model';
  if (o.kind === 'model' && !o.model) throw new Error("cf.spawn: kind 'model' needs model = \"models/<file>.glb\"");
  o.pos = vec3(t.pos) || [num(t.x, 0), num(t.y, 0), num(t.z, 0)];
  o.rot = vec3(t.rot) || [num(t.rx, 0), num(t.ry, 0), num(t.rz, 0)];
  o.scale = vec3(t.scale) || [1, 1, 1];
  o.size = vec3(t.size) || [num(t.w, 1), num(t.h, 1), num(t.d, 1)];
  o.radius = num(t.radius, 0.5);
  o.radius_top = optNum(t.radius_top);
  o.height = num(t.height, t.h != null ? num(t.h, 1) : 1);
  o.inner = num(t.inner, 0);
  o.color = colorOf(t.color) || [1, 1, 1, 1];
  const em = colorOf(t.emissive);
  o.emissive = em ? em.slice(0, 3) : null;
  o.emissive_strength = num(t.emissive_strength, 1);
  o.unlit = bool(t.unlit, false);
  o.opacity = num(t.opacity, 1);
  o.additive = bool(t.additive, false);
  o.double_sided = bool(t.double_sided, false);
  o.roughness = num(t.roughness, 0.8);
  o.metallic = num(t.metallic, num(t.metalness, 0));
  o.texture = str(t.texture); o.normal_map = str(t.normal_map); o.ao_map = str(t.ao_map);
  const r = vec3(t.uv_repeat); o.uv_repeat = r ? [r[0], r[1]] : [1, 1];
  o.fit_height = optNum(t.fit_height); o.fit_max = optNum(t.fit_max); o.fit_length = optNum(t.fit_length);
  o.ground = bool(t.ground, false);
  o.center = t.center === true ? [true, false, true]
    : typeof t.center === 'string' ? ['x', 'y', 'z'].map((a) => t.center.toLowerCase().includes(a)) : [false, false, false];
  o.parent = str(t.parent);
  o.visible = bool(t.visible, true);
  o.hit = bool(t.hit, o.parent !== 'camera');
  o.fog = bool(t.fog, true);
  o.physics = str(t.physics) || 'none';
  o.mass = num(t.mass, 10); o.restitution = num(t.restitution, 0.3); o.friction = num(t.friction, 0.6);
  o.gravity_scale = num(t.gravity_scale, 1); o.sensor = bool(t.sensor, false);
  o.anim = str(t.anim); o.anim_loop = bool(t.anim_loop, true); o.anim_speed = num(t.anim_speed, 1);
  o.cast_shadows = bool(t.shadows, true);
  o.cull_distance = optNum(t.cull_distance) > 0 ? t.cull_distance : undefined;
  o.lods = [];
  if (t.lods && typeof t.lods === 'object') {
    for (const l of Object.values(t.lods)) {
      const m = str(l?.model) ?? str(l?.[0]) ?? str(l?.[1]);
      const d = optNum(l?.dist) ?? optNum(l?.[1]) ?? optNum(l?.[2]);
      if (!m || !(d > 0)) throw new Error('spawn: each lods entry is {model = "models/x_lod1.glb", dist = 25}');
      o.lods.push([m, d]);
    }
    o.lods.sort((a, b) => a[1] - b[1]);
  }
  o.shader = str(t.shader);
  if (t.light && typeof t.light === 'object') {
    o.kind = 'light';
    const l = t.light;
    const c = colorOf(l.color) || [1, 1, 1, 1];
    o.light = { kind: str(l.kind) || 'point', color: c, intensity: num(l.intensity, 10), range: num(l.range, 16),
      angle: num(l.angle, 0.6), penumbra: num(l.penumbra, 0.2), shadows: bool(l.shadows, false) };
  } else if (typeof t.light === 'string') {
    o.kind = 'light';
    o.light = { kind: t.light, color: o.color, intensity: num(t.intensity, 10), range: num(t.range, 16),
      angle: num(t.angle, 0.6), penumbra: num(t.penumbra, 0.2), shadows: bool(t.shadows, false) };
  }
  if (t.particle && typeof t.particle === 'object') {
    const p = t.particle;
    o.particle = { vel: vec3(p.vel) || [0, 0, 0], gravity: num(p.gravity, 14), life: num(p.life, 0.6), spin: vec3(p.spin) || [0, 0, 0],
      floor: optNum(p.floor), bounce: num(p.bounce, 0), shrink: bool(p.shrink, false), fade: bool(p.fade, false), drag: num(p.drag, 0) };
    if (t.hit == null) o.hit = false;
    if (t.shadows == null) o.cast_shadows = false;
  }
  if (!KINDS.includes(o.kind)) throw new Error(`cf.spawn: unknown kind '${o.kind}' (use one of ${JSON.stringify(KINDS)})`);
  return o;
}

// ---- textures, materials, meshes ----
const texLoader = new THREE.TextureLoader();
const texCache = new Map();
function texture(path, isColor, rep) {
  const key = `${path}|${isColor}|${rep[0]},${rep[1]}`;
  if (!texCache.has(key)) {
    const t = texLoader.load(assetUrl(path), undefined, undefined, () => err(`texture failed to load: ${path}`));
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(rep[0], rep[1]);
    t.anisotropy = 8;
    if (isColor) t.colorSpace = THREE.SRGBColorSpace;
    texCache.set(key, t);
  }
  return texCache.get(key);
}
function makeMaterial(o) {
  const alpha = o.color[3] * o.opacity;
  const common = {
    color: srgb(o.color), transparent: o.additive || alpha < 0.999, opacity: alpha,
    side: o.double_sided ? THREE.DoubleSide : THREE.FrontSide, fog: o.fog,
  };
  if (o.additive) { common.blending = THREE.AdditiveBlending; common.depthWrite = false; }
  else if (alpha < 0.999) common.depthWrite = false;
  let m;
  if (o.unlit) m = new THREE.MeshBasicMaterial(common);
  else {
    m = new THREE.MeshStandardMaterial({ ...common, roughness: o.roughness, metalness: o.metallic });
    if (o.emissive) { m.emissive = srgb(o.emissive); m.emissiveIntensity = o.emissive_strength; }
    if (o.normal_map) m.normalMap = texture(o.normal_map, false, o.uv_repeat);
    if (o.ao_map) m.aoMap = texture(o.ao_map, false, o.uv_repeat);
  }
  if (o.texture) m.map = texture(o.texture, true, o.uv_repeat);
  return m;
}
const geoCache = new Map();
function makeGeometry(o) {
  const key = JSON.stringify([o.kind, o.size, o.radius, o.radius_top, o.height, o.inner]);
  if (geoCache.has(key)) return geoCache.get(key);
  const r = Math.max(o.radius, 0.001), h = Math.max(o.height, 0.001);
  let g;
  switch (o.kind) {
    case 'sphere': g = new THREE.SphereGeometry(r, o.particle ? 8 : 24, o.particle ? 6 : 16); break;
    case 'cylinder': g = new THREE.CylinderGeometry(o.radius_top ?? r, r, h, 24); break;
    case 'cone': g = new THREE.ConeGeometry(r, h, 24); break;
    case 'plane': g = new THREE.PlaneGeometry(Math.max(o.size[0], 0.001), Math.max(o.size[1], 0.001)); break;
    case 'circle': g = new THREE.CircleGeometry(r, 40); break;
    case 'ring': g = new THREE.RingGeometry(Math.max(o.inner, 0), r, 40); break;
    case 'capsule': g = new THREE.CapsuleGeometry(r, h, 6, 16); break;
    case 'octahedron': g = new THREE.OctahedronGeometry(r); break;
    case 'line': g = new THREE.BoxGeometry(1, 1, 1); break;
    default: g = new THREE.BoxGeometry(Math.max(o.size[0], 0.001), Math.max(o.size[1], 0.001), Math.max(o.size[2], 0.001));
  }
  if (o.ao_map) g.setAttribute('uv2', g.attributes.uv);
  geoCache.set(key, g);
  return g;
}

// ---- models ----
const gltfLoader = new GLTFLoader();
const gltfCache = new Map();
function loadGltf(path) {
  if (!gltfCache.has(path)) {
    gltfCache.set(path, new Promise((res, rej) => gltfLoader.load(assetUrl(path), res, undefined, rej)));
  }
  return gltfCache.get(path);
}

function applyTransform(obj, o) {
  obj.position.set(...o.pos);
  obj.rotation.set(o.rot[0], o.rot[1], o.rot[2], 'XYZ');
  obj.scale.set(...o.scale);
}

function spawnObject(name, o) {
  if (ents.has(name)) despawn(name);
  let obj;
  const e = { name, o, kind: o.kind, vis: o.visible, culled: false, hit: o.hit && !o.particle && o.kind !== 'light', boxDirty: true };
  if (o.kind === 'model') {
    obj = new THREE.Group();
    e.anim = { pending: o.anim ? { clip: o.anim, looped: o.anim_loop, speed: o.anim_speed, fade: 0, restart: true } : null };
    loadGltf(o.model).then((g) => attachModel(e, g)).catch(() => err(`model failed to load: ${o.model} (check the path under assets/)`));
  } else if (o.kind === 'light') {
    const l = o.light;
    const c = srgb(l.color);
    if (l.kind === 'spot') {
      obj = new THREE.SpotLight(c, l.intensity * K_POINT, l.range, l.angle, l.penumbra, 2);
      obj.target.position.set(0, 0, -1);
      obj.add(obj.target);
    } else if (l.kind === 'directional') {
      obj = new THREE.DirectionalLight(c, l.intensity * K_DIR);
      if (o.rot.every((v) => v === 0)) { obj.target.position.set(0, 0, 0); world.add(obj.target); }
      else { obj.target.position.set(0, 0, -1); obj.add(obj.target); }
    } else {
      obj = new THREE.PointLight(c, l.intensity * K_POINT, l.range, 2);
    }
    obj.castShadow = !!l.shadows;
    if (l.shadows) setupShadow(obj, l.kind);
  } else if (o.kind === 'empty') {
    obj = new THREE.Group();
  } else {
    const mesh = new THREE.Mesh(makeGeometry(o), makeMaterial(o));
    mesh.userData.ownMaterial = true;
    mesh.castShadow = o.cast_shadows && !o.particle;
    mesh.receiveShadow = o.cast_shadows && !o.particle;
    obj = mesh;
    if (o.particle) {
      e.particle = { ...o.particle, vel: new THREE.Vector3(...o.particle.vel), maxLife: Math.max(o.particle.life, 0.001), baseScale: new THREE.Vector3(...o.scale) };
      particles.add(e);
    }
    // physics for primitives: the collider is the primitive's own box
    if (!o.particle) {
      const hx = Math.max(o.size[0] * 0.5, 0.05), hy = Math.max(o.size[1] * 0.5, 0.05), hz = Math.max(o.size[2] * 0.5, 0.05);
      let half = null;
      if (o.kind === 'sphere') half = [o.radius, o.radius, o.radius];
      else if (o.kind === 'cylinder' || o.kind === 'capsule') half = [o.radius, o.kind === 'capsule' ? o.height * 0.5 + o.radius : o.height * 0.5, o.radius];
      else if (o.kind === 'box') half = [hx, hy, hz];
      else if (o.kind === 'plane') half = [hx, hy, 0.02];
      else if (o.kind === 'circle') half = [o.radius, o.radius, 0.02];
      if (half) addBody(e, o, half, [0, 0, 0]);
    }
  }
  obj.userData.cfName = name;
  e.obj = obj;
  applyTransform(obj, o);
  refreshVisible(e);
  const parent = o.parent ? (o.parent === 'camera' ? camera : ents.get(o.parent)?.obj) : null;
  (parent || world).add(obj);
  ents.set(name, e);
  if (o.cull_distance) e.cull = o.cull_distance;
  if (o.kind === 'model' && o.lods.length) {
    e.lods = { levels: [], active: 0 };
    o.lods.forEach(([m, d], i) => {
      const lo = { ...o, model: m, pos: [0, 0, 0], rot: [0, 0, 0], scale: [1, 1, 1], parent: name, lods: [], cull_distance: undefined, physics: 'none', hit: false, anim: undefined };
      const child = spawnObject(`${name}_lod${i + 1}`, lo);
      child.vis = false; refreshVisible(child);
      e.lods.levels.push([d, child]);
    });
  }
  return e;
}

function attachModel(e, g) {
  if (e.dead) return;
  const o = e.o;
  const m = SkeletonUtils.clone(g.scene);
  m.traverse((c) => {
    if (c.isMesh) {
      c.castShadow = o.cast_shadows; c.receiveShadow = o.cast_shadows;
      c.frustumCulled = !c.isSkinnedMesh;
    }
  });
  m.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(m);
  if (box.isEmpty()) box.set(new THREE.Vector3(-0.5, 0, -0.5), new THREE.Vector3(0.5, 1, 0.5));
  const size = box.getSize(new THREE.Vector3()).max(new THREE.Vector3(1e-4, 1e-4, 1e-4));
  let s = 1;
  if (o.fit_height != null) s = o.fit_height / Math.max(size.y, 0.1);
  else if (o.fit_max != null) s = o.fit_max / Math.max(size.x, size.y, size.z, 0.1);
  else if (o.fit_length != null) s = o.fit_length / Math.max(size.x, size.z, 0.1);
  const t = new THREE.Vector3();
  const c = box.getCenter(new THREE.Vector3());
  if (o.ground) t.y = -box.min.y * s;
  if (o.center[0]) t.x = -c.x * s;
  if (o.center[1] && !o.ground) t.y = -c.y * s;
  if (o.center[2]) t.z = -c.z * s;
  m.scale.setScalar(s);
  m.position.copy(t);
  e.obj.add(m);
  e.model = m;
  e.bounds = size.clone().multiplyScalar(s);
  e.boxDirty = true;
  if (o.physics !== 'none' && o.physics) {
    const lc = c.clone().multiplyScalar(s).add(t);
    addBody(e, o, [Math.max(e.bounds.x * 0.5, 0.05), Math.max(e.bounds.y * 0.5, 0.05), Math.max(e.bounds.z * 0.5, 0.05)], lc.toArray());
  }
  if (e.lods) { e.lods.active = -1; }
  // animation
  e.clips = g.animations || [];
  if (e.clips.length) {
    e.mixer = new THREE.AnimationMixer(m);
    e.anim.actions = new Map();
    e.anim.blend = [];
    e.anim.upper = upperBones(m, e.clips);
    e.mixer.addEventListener('finished', (ev) => {
      if (ev.action === e.anim.current) e.anim.finished = true;
    });
    if (e.anim.pending) { const r = e.anim.pending; e.anim.pending = null; applyAnim(e, r); }
    if (e.anim.blendPending) { const b = e.anim.blendPending; e.anim.blendPending = null; applyBlend(e, ...b); }
    if (e.anim.layerPending) { const r = e.anim.layerPending; e.anim.layerPending = null; applyLayer(e, r); }
  }
}

// ---- animation (cf.play_anim / blend_anim / upper layer, like drive_animations + blend_and_layers) ----
function upperBones(model, clips) {
  const targets = new Set();
  for (const c of clips) for (const t of c.tracks) targets.add(THREE.PropertyBinding.parseTrackName(t.name).nodeName);
  let best = null, bestDepth = 1e9;
  model.traverse((o) => {
    if (!targets.has(o.name)) return;
    const n = o.name.toLowerCase();
    if (n.includes('spine') || n.includes('chest') || n.includes('torso')) {
      let d = 0; for (let p = o; p && p !== model; p = p.parent) d++;
      if (d < bestDepth) { best = o; bestDepth = d; }
    }
  });
  if (!best) return null;
  const set = new Set();
  best.traverse((o) => set.add(o.name));
  return set;
}
function findClip(e, name, list) {
  const want = String(name).toLowerCase();
  const l = list || e.clips;
  return l.find((c) => c.name.toLowerCase() === want) || l.find((c) => c.name.toLowerCase().includes(want));
}
function action(e, clip) {
  let a = e.anim.actions.get(clip);
  if (!a) { a = e.mixer.clipAction(clip); e.anim.actions.set(clip, a); }
  return a;
}
function noClip(e, name) {
  err(`play_anim('${e.name}', '${name}'): no such clip; clips are ${JSON.stringify(e.clips.map((c) => c.name))}`);
}
function applyAnim(e, r) {
  const clip = findClip(e, r.clip);
  if (!clip) return noClip(e, r.clip);
  const A = e.anim;
  const a = action(e, clip);
  const fade = Math.max(r.fade, 0);
  for (const b of A.blend) if (b !== a) fade > 0 ? b.fadeOut(fade) : b.stop();
  A.blend = [];
  const same = A.current === a;
  a.setLoop(r.looped ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
  a.clampWhenFinished = !r.looped;
  a.timeScale = r.speed;
  if (!(same && !r.restart)) {
    for (const other of A.actions.values()) {
      if (other !== a && other.isRunning() && !other.userData?.layer) fade > 0 ? other.fadeOut(fade) : other.stop();
    }
    a.reset();
    a.setEffectiveWeight(1);
    if (fade > 0 && A.current && A.current !== a) a.fadeIn(fade);
    a.play();
  }
  A.finished = false;
  A.current = a;
  A.currentLooped = r.looped;
}
function applyBlend(e, weights, speed) {
  const A = e.anim;
  let total = 0;
  const list = [];
  for (const [k, w] of weights) {
    const c = findClip(e, k);
    if (!c) { noClip(e, k); continue; }
    if (w > 0) { list.push([c, w]); total += w; }
  }
  if (total <= 0) return;
  const now = new Set();
  for (const [c, w] of list) {
    const a = action(e, c);
    a.setLoop(THREE.LoopRepeat, Infinity);
    a.timeScale = speed;
    a.enabled = true;
    if (!a.isRunning()) a.play();
    a.setEffectiveWeight(w / total);
    now.add(a);
  }
  for (const a of A.actions.values()) {
    if (!now.has(a) && a.isRunning() && !a.userData?.layer) a.fadeOut(0.2);
  }
  A.blend = [...now];
  A.current = null;
}
const layerWeight = (s) => { s = Math.min(Math.max(s, 0), 0.98); return s / (1 - s); };
function applyLayer(e, r) {
  const A = e.anim;
  let clip = findClip(e, r.clip);
  if (!clip) return noClip(e, r.clip);
  if (A.upper) {
    A.upperClips = A.upperClips || new Map();
    let uc = A.upperClips.get(clip);
    if (!uc) {
      uc = new THREE.AnimationClip(clip.name + '#upper', clip.duration,
        clip.tracks.filter((t) => A.upper.has(THREE.PropertyBinding.parseTrackName(t.name).nodeName)));
      A.upperClips.set(clip, uc);
    }
    clip = uc;
  }
  if (A.layer && A.layer.action.getClip() !== clip) A.layer.action.stop();
  const a = e.mixer.clipAction(clip);
  a.userData = { layer: true };
  a.setLoop(r.looped ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
  a.clampWhenFinished = true;
  a.timeScale = r.speed;
  if (r.restart || !A.layer || A.layer.action !== a) a.reset();
  a.play();
  const fade = Math.max(r.fade, 0.01);
  A.layer = { action: a, share: A.layer && A.layer.action === a ? A.layer.share : 0, target: r.weight, rate: 1 / fade, oneShot: !r.looped, fade, clip: r.clip };
  A.layerFinished = false;
}
function updateAnims(dt) {
  for (const e of ents.values()) {
    if (!e.mixer) continue;
    const A = e.anim;
    const L = A.layer;
    if (L) {
      const d = L.target - L.share;
      L.share += Math.sign(d) * Math.min(Math.abs(d), L.rate * dt);
      if (L.oneShot && L.target > 0) {
        const dur = L.action.getClip().duration / Math.max(Math.abs(L.action.timeScale), 1e-3);
        if (L.action.time * 1 >= L.action.getClip().duration - L.fade * Math.abs(L.action.timeScale) || !L.action.isRunning()) L.target = 0;
        void dur;
      }
      L.action.setEffectiveWeight(layerWeight(L.share));
      if (L.target <= 0 && L.share <= 0.001) {
        L.action.stop();
        A.layer = null;
        A.layerFinished = true;
      }
    }
    e.mixer.update(dt);
  }
}

// ---- simple physics (dynamic boxes against static boxes; Rapier is not in the browser build) ----
const bodies = new Map(); // name -> body
function addBody(e, o, half, center) {
  if (o.sensor) { e.sensor = true; e.body = { half, center, kind: 'sensor' }; bodies.set(e.name, e.body); e.body.ent = e; return; }
  if (!o.physics || o.physics === 'none') return;
  e.body = { kind: o.physics, half, center, vel: new THREE.Vector3(), ang: new THREE.Vector3(), mass: Math.max(o.mass, 0.01),
    restitution: o.restitution, friction: o.friction, gs: o.gravity_scale, ent: e };
  bodies.set(e.name, e.body);
}
const _box = new THREE.Box3(), _v = new THREE.Vector3(), _q = new THREE.Quaternion();
function worldBox(e, out) {
  // world AABB of an entity's collider (or of its meshes)
  if (e.body) {
    const b = e.body;
    e.obj.updateWorldMatrix(true, false);
    const c = _v.set(...b.center).applyMatrix4(e.obj.matrixWorld);
    const s = e.obj.getWorldScale(new THREE.Vector3());
    const hx = b.half[0] * Math.abs(s.x), hy = b.half[1] * Math.abs(s.y), hz = b.half[2] * Math.abs(s.z);
    // rotated box: take the AABB of the rotated half extents
    e.obj.getWorldQuaternion(_q);
    const m = new THREE.Matrix4().makeRotationFromQuaternion(_q).elements;
    const ex = Math.abs(m[0]) * hx + Math.abs(m[4]) * hy + Math.abs(m[8]) * hz;
    const ey = Math.abs(m[1]) * hx + Math.abs(m[5]) * hy + Math.abs(m[9]) * hz;
    const ez = Math.abs(m[2]) * hx + Math.abs(m[6]) * hy + Math.abs(m[10]) * hz;
    return out.set(new THREE.Vector3(c.x - ex, c.y - ey, c.z - ez), new THREE.Vector3(c.x + ex, c.y + ey, c.z + ez));
  }
  return out.setFromObject(e.obj);
}
function solidBoxes(exclude) {
  const list = [];
  for (const [n, b] of bodies) {
    if (b.kind === 'sensor' || exclude?.has(n) || b.ent.dead || !b.ent.obj.visible) continue;
    if (b.kind === 'static' || b.kind === 'fixed') {
      if (b.ent.boxDirty || !b.box) { b.box = worldBox(b.ent, new THREE.Box3()); b.ent.boxDirty = false; }
      list.push([n, b.box, b]);
    } else list.push([n, worldBox(b.ent, new THREE.Box3()), b]);
  }
  if (terrainMesh) list.terrain = true;
  return list;
}
let contacts = new Set();
const collisionQueue = [];
function stepPhysics(dt) {
  const g = scene.gravity || [0, -9.81, 0];
  const newContacts = new Set();
  const statics = solidBoxes(null).filter((x) => x[2].kind !== 'dynamic');
  const dyn = [...bodies.values()].filter((b) => b.kind === 'dynamic' && !b.ent.dead);
  for (const b of dyn) {
    const e = b.ent;
    b.vel.x += g[0] * b.gs * dt; b.vel.y += g[1] * b.gs * dt; b.vel.z += g[2] * b.gs * dt;
    e.obj.position.addScaledVector(b.vel, dt);
    if (b.ang.lengthSq() > 1e-6) {
      _q.setFromEuler(new THREE.Euler(b.ang.x * dt, b.ang.y * dt, b.ang.z * dt));
      e.obj.quaternion.premultiply(_q);
      b.ang.multiplyScalar(Math.max(0, 1 - 0.6 * dt));
    }
    let bb = worldBox(e, new THREE.Box3());
    // terrain floor
    if (terrainMesh) {
      const cx = (bb.min.x + bb.max.x) / 2, cz = (bb.min.z + bb.max.z) / 2;
      const h = terrainHeight(cx, cz);
      if (bb.min.y < h) { e.obj.position.y += h - bb.min.y; if (b.vel.y < 0) b.vel.y = -b.vel.y * b.restitution; groundFriction(b, dt); bb = worldBox(e, bb); }
    }
    const others = statics.concat(dyn.filter((d) => d !== b).map((d) => [d.ent.name, worldBox(d.ent, new THREE.Box3()), d]));
    for (const [n, ob, other] of others) {
      if (!bb.intersectsBox(ob)) continue;
      if (other.kind === 'sensor') continue;
      const px = Math.min(bb.max.x - ob.min.x, ob.max.x - bb.min.x);
      const py = Math.min(bb.max.y - ob.min.y, ob.max.y - bb.min.y);
      const pz = Math.min(bb.max.z - ob.min.z, ob.max.z - bb.min.z);
      const bc = bb.getCenter(new THREE.Vector3()), oc = ob.getCenter(new THREE.Vector3());
      const push = other.kind === 'dynamic' ? 0.5 : 1;
      if (py <= px && py <= pz) {
        const s = bc.y >= oc.y ? 1 : -1;
        e.obj.position.y += s * py * push;
        if (b.vel.y * s < 0) b.vel.y = -b.vel.y * b.restitution;
        if (s > 0) groundFriction(b, dt);
      } else if (px <= pz) {
        const s = bc.x >= oc.x ? 1 : -1;
        e.obj.position.x += s * px * push;
        if (b.vel.x * s < 0) b.vel.x = -b.vel.x * b.restitution;
      } else {
        const s = bc.z >= oc.z ? 1 : -1;
        e.obj.position.z += s * pz * push;
        if (b.vel.z * s < 0) b.vel.z = -b.vel.z * b.restitution;
      }
      bb = worldBox(e, bb);
      const key = [e.name, n].sort().join('\u0000');
      newContacts.add(key);
      if (!contacts.has(key)) collisionQueue.push([e.name, n]);
    }
    if (e.obj.position.y < -200) { b.vel.set(0, 0, 0); }
  }
  // sensors: anything solid moving through them (dynamic bodies, kinematic bodies, controllers)
  for (const [n, s] of bodies) {
    if (s.kind !== 'sensor' || s.ent.dead) continue;
    const sb = worldBox(s.ent, new THREE.Box3());
    const movers = [...bodies.values()].filter((b) => b.kind === 'dynamic' || b.kind === 'kinematic').map((b) => [b.ent.name, worldBox(b.ent, new THREE.Box3())]);
    for (const c of controllers.values()) movers.push([c.name, ctlBox(c)]);
    for (const [m, mb] of movers) {
      if (m === n || !sb.intersectsBox(mb)) continue;
      const key = [n, m].sort().join('\u0000');
      newContacts.add(key);
      if (!contacts.has(key)) collisionQueue.push([n, m]);
    }
  }
  contacts = newContacts;
}
function groundFriction(b, dt) {
  const k = Math.max(0, 1 - b.friction * 6 * dt);
  b.vel.x *= k; b.vel.z *= k;
  b.ang.multiplyScalar(Math.max(0, 1 - b.friction * 4 * dt));
}

// ---- particles ----
const particles = new Set();
function updateParticles(dt) {
  for (const e of particles) {
    const p = e.particle;
    if (e.dead) { particles.delete(e); continue; }
    p.life -= dt;
    if (p.life <= 0) { particles.delete(e); if (ents.get(e.name) === e) despawn(e.name); else e.obj.parent?.remove(e.obj); continue; }
    p.vel.y -= p.gravity * dt;
    if (p.drag > 0) p.vel.multiplyScalar(Math.max(0, 1 - p.drag * dt));
    e.obj.position.addScaledVector(p.vel, dt);
    if (p.spin.some((v) => v !== 0)) {
      e.obj.quaternion.multiply(_q.setFromEuler(new THREE.Euler(p.spin[0] * dt, p.spin[1] * dt, p.spin[2] * dt, 'XYZ')));
    }
    if (p.floor != null && e.obj.position.y < p.floor) {
      e.obj.position.y = p.floor;
      p.vel.y = Math.abs(p.vel.y) * p.bounce; p.vel.x *= 0.7; p.vel.z *= 0.7;
    }
    const k = Math.min(Math.max(p.life / p.maxLife, 0), 1);
    if (p.shrink) e.obj.scale.copy(p.baseScale).multiplyScalar(Math.max(k, 0.02));
    if (p.fade && e.obj.material) { e.obj.material.transparent = true; e.obj.material.opacity = k; }
  }
}

// ---- rain ----
let rain = null;
function setRain(t) {
  if (rain) { world.remove(rain.mesh); rain.mesh.geometry.dispose(); rain = null; }
  if (!t) return;
  const o = { count: Math.min(Math.max(num(t.count, 900), 0), 1200) | 0, area: num(t.area, 56), height: num(t.height, 24), speed: num(t.speed, 24), length: num(t.length, 0.55) };
  const c = colorOf(t.color) || [0.576, 0.773, 0.992, 1];
  const drops = [];
  let seed = 0x9e3779b9;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
  for (let i = 0; i < o.count; i++) drops.push(new THREE.Vector3((rnd() - 0.5) * o.area, rnd() * o.height, (rnd() - 0.5) * o.area));
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(o.count * 18), 3));
  const mat = new THREE.MeshBasicMaterial({ color: srgb(c), transparent: true, opacity: num(t.opacity, 0.28), side: THREE.DoubleSide, depthWrite: false });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.frustumCulled = false;
  world.add(mesh);
  rain = { o, drops, mesh, rnd };
}
function updateRain(dt) {
  if (!rain) return;
  const { o, drops, mesh, rnd } = rain;
  const c = camera.getWorldPosition(_v);
  const pos = mesh.geometry.attributes.position.array;
  const hw = 0.009, hh = o.length * 0.5;
  let i = 0;
  for (const p of drops) {
    p.y -= o.speed * dt;
    if (p.y < 0) { p.x = c.x + (rnd() - 0.5) * o.area * 0.857; p.z = c.z + (rnd() - 0.5) * o.area * 0.857; p.y = o.height * 0.75 + rnd() * o.height * 0.33; }
    const dx = p.x - c.x, dz = p.z - c.z, d2 = dx * dx + dz * dz;
    if (d2 < 2.25 && p.y > c.y - 3) { const d = Math.max(Math.sqrt(d2), 0.01); p.x = c.x + (d2 > 1e-6 ? dx / d : 1) * 1.5; p.z = c.z + (d2 > 1e-6 ? dz / d : 0) * 1.5; }
    const y0 = p.y - hh, y1 = p.y + hh;
    pos.set([p.x - hw, y0, p.z, p.x + hw, y0, p.z, p.x + hw, y1, p.z, p.x - hw, y0, p.z, p.x + hw, y1, p.z, p.x - hw, y1, p.z], i);
    i += 18;
  }
  mesh.geometry.attributes.position.needsUpdate = true;
}

// ---- terrain (scene "terrain" heightfield) ----
let terrainMesh = null, terrainData = null;
function buildTerrain(t) {
  const n = t.grid_size || 33, size = t.world_size || 48, hs = t.heights || [];
  const g = new THREE.PlaneGeometry(size, size, n - 1, n - 1);
  g.rotateX(-PI / 2);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) p.setY(i, hs[i] || 0);
  g.computeVertexNormals();
  terrainMesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: srgb([0.3, 0.36, 0.26]), roughness: 0.95 }));
  terrainMesh.receiveShadow = true;
  world.add(terrainMesh);
  terrainData = { n, size, hs };
  ents.set('terrain', { name: 'terrain', obj: terrainMesh, kind: 'terrain', vis: true, culled: false, hit: true });
  terrainMesh.userData.cfName = 'terrain';
}
function terrainHeight(x, z) {
  if (!terrainData) return -Infinity;
  const { n, size, hs } = terrainData;
  const fx = (x / size + 0.5) * (n - 1), fz = (z / size + 0.5) * (n - 1);
  if (fx < 0 || fz < 0 || fx > n - 1 || fz > n - 1) return -Infinity;
  const ix = Math.min(Math.floor(fx), n - 2), iz = Math.min(Math.floor(fz), n - 2), tx = fx - ix, tz = fz - iz;
  const h = (i, j) => hs[j * n + i] || 0;
  return (h(ix, iz) * (1 - tx) + h(ix + 1, iz) * tx) * (1 - tz) + (h(ix, iz + 1) * (1 - tx) + h(ix + 1, iz + 1) * tx) * tz;
}

// ---- rays: every visible mesh of every hit=true entity, as its oriented box (like update_hitboxes) ----
const _ray = new THREE.Ray(), _inv = new THREE.Matrix4(), _hit = new THREE.Vector3();
function rootName(o) { for (let p = o; p; p = p.parent) { if (p.userData.cfName && ents.get(p.userData.cfName)?.hit) return p.userData.cfName; } return null; }
function makeFilter(f) {
  const F = { pre: [], names: new Set(), ign: new Set(), ignPre: [] };
  const list = (v, pre, names) => {
    if (typeof v === 'string') pre.push(v);
    else if (v && typeof v === 'object') for (const s of Object.values(v)) { if (typeof s !== 'string') continue; if (s.endsWith('*') || s.endsWith('_')) pre.push(s.replace(/\*$/, '')); else names.add(s); }
  };
  if (f && typeof f === 'object' && !Array.isArray(f) && (f.only != null || f.ignore != null)) {
    if (f.only != null) list(f.only, F.pre, F.names);
    if (f.ignore != null) list(f.ignore, F.ignPre, F.ign);
  } else if (f != null) list(f, F.pre, F.names);
  F.ok = (n) => {
    if (F.ign.has(n) || F.ignPre.some((p) => n.startsWith(p))) return false;
    if (!F.pre.length && !F.names.size) return true;
    return F.names.has(n) || F.pre.some((p) => n.startsWith(p));
  };
  return F;
}
function visibleInWorld(o) { for (let p = o; p; p = p.parent) if (!p.visible) return false; return true; }
function raycastAll(o, d, max, filter) {
  const dir = new THREE.Vector3(...d);
  if (dir.lengthSq() < 1e-12) return [];
  dir.normalize();
  const F = makeFilter(filter);
  const hits = [];
  for (const e of ents.values()) {
    if (!e.hit || e.dead || !F.ok(e.name)) continue;
    if (!visibleInWorld(e.obj)) continue;
    e.obj.traverse((m) => {
      if (!m.isMesh || !m.visible) return;
      if (m.userData.cfName && m.userData.cfName !== e.name && ents.get(m.userData.cfName)?.hit) return; // child entities report themselves
      if (!visibleInWorld(m)) return;
      if (m === terrainMesh) {
        const rc = new THREE.Raycaster(new THREE.Vector3(...o), dir, 0, max);
        const r = rc.intersectObject(m, false)[0];
        if (r) hits.push([e.name, r.distance, r.point.toArray(), 'terrain']);
        return;
      }
      if (!m.geometry.boundingBox) m.geometry.computeBoundingBox();
      m.updateWorldMatrix(true, false);
      _inv.copy(m.matrixWorld).invert();
      _ray.origin.set(...o).applyMatrix4(_inv);
      _ray.direction.copy(dir).transformDirection(_inv);
      const p = _ray.intersectBox(m.geometry.boundingBox, _hit);
      if (!p) return;
      p.applyMatrix4(m.matrixWorld);
      const dist = p.distanceTo(new THREE.Vector3(...o));
      if (dist <= max) hits.push([e.name, dist, p.toArray(), m.name || '']);
    });
  }
  hits.sort((a, b) => a[1] - b[1]);
  return hits;
}

// ---- pathfinding (grid A* around blocking boxes, then straight lines, like nav.rs) ----
function findPath(x1, z1, x2, z2, t) {
  t = t || {};
  const cell = num(t.cell, 0.5), radius = num(t.radius, 0.4), floorY = num(t.floor_y, 0), height = num(t.height, 1.8), step = num(t.step, 0.35), margin = num(t.margin, 24);
  const F = makeFilter(t);
  const boxes = [];
  for (const e of ents.values()) {
    if (!e.hit || e.dead || e === camEnt || e.kind === 'light' || e.kind === 'terrain' || !F.ok(e.name) || !visibleInWorld(e.obj)) continue;
    if (e.boxDirty || !e.navBox) { e.navBox = new THREE.Box3().setFromObject(e.obj); e.boxDirty = false; }
    const b = e.navBox;
    if (b.isEmpty() || b.max.y < floorY + step || b.min.y > floorY + height) continue;
    boxes.push(b);
  }
  const minX = Math.min(x1, x2) - margin, minZ = Math.min(z1, z2) - margin;
  const nx = Math.ceil((Math.abs(x2 - x1) + 2 * margin) / cell) + 1, nz = Math.ceil((Math.abs(z2 - z1) + 2 * margin) / cell) + 1;
  if (nx * nz > 250000) return undefined;
  const blocked = new Uint8Array(nx * nz);
  for (const b of boxes) {
    const ax = Math.max(0, Math.floor((b.min.x - radius - minX) / cell)), bx = Math.min(nx - 1, Math.ceil((b.max.x + radius - minX) / cell));
    const az = Math.max(0, Math.floor((b.min.z - radius - minZ) / cell)), bz = Math.min(nz - 1, Math.ceil((b.max.z + radius - minZ) / cell));
    for (let i = ax; i <= bx; i++) for (let j = az; j <= bz; j++) {
      const cx = minX + i * cell, cz = minZ + j * cell;
      if (cx >= b.min.x - radius && cx <= b.max.x + radius && cz >= b.min.z - radius && cz <= b.max.z + radius) blocked[j * nx + i] = 1;
    }
  }
  const idx = (x, z) => Math.round((z - minZ) / cell) * nx + Math.round((x - minX) / cell);
  const s = idx(x1, z1), g = idx(x2, z2);
  blocked[s] = 0; blocked[g] = 0;
  const free = (x, z) => { const i = Math.round((x - minX) / cell), j = Math.round((z - minZ) / cell); return i >= 0 && j >= 0 && i < nx && j < nz && !blocked[j * nx + i]; };
  const los = (ax, az, bx, bz) => { const d = Math.hypot(bx - ax, bz - az), n = Math.ceil(d / (cell * 0.5)); for (let k = 1; k < n; k++) { if (!free(ax + (bx - ax) * k / n, az + (bz - az) * k / n)) return false; } return true; };
  if (los(x1, z1, x2, z2)) return [{ x: x1, z: z1 }, { x: x2, z: z2 }];
  const gs = new Float32Array(nx * nz).fill(Infinity), came = new Int32Array(nx * nz).fill(-1), closed = new Uint8Array(nx * nz);
  const gx = g % nx, gz = (g / nx) | 0;
  const heap = [[0, s]]; gs[s] = 0;
  const push = (f, i) => { heap.push([f, i]); let k = heap.length - 1; while (k > 0) { const p = (k - 1) >> 1; if (heap[p][0] <= heap[k][0]) break; [heap[p], heap[k]] = [heap[k], heap[p]]; k = p; } };
  const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let k = 0; for (;;) { const l = 2 * k + 1, r = l + 1; let m = k; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === k) break; [heap[m], heap[k]] = [heap[k], heap[m]]; k = m; } } return top; };
  let found = false, iter = 0;
  while (heap.length && iter++ < 200000) {
    const [, c] = pop();
    if (closed[c]) continue;
    if (c === g) { found = true; break; }
    closed[c] = 1;
    const cx = c % nx, cz = (c / nx) | 0;
    for (let dz = -1; dz <= 1; dz++) for (let dx = -1; dx <= 1; dx++) {
      if (!dx && !dz) continue;
      const x = cx + dx, z = cz + dz;
      if (x < 0 || z < 0 || x >= nx || z >= nz) continue;
      const n = z * nx + x;
      if (blocked[n] || closed[n]) continue;
      if (dx && dz && (blocked[cz * nx + x] || blocked[z * nx + cx])) continue;
      const ng = gs[c] + (dx && dz ? 1.4142 : 1);
      if (ng < gs[n]) { gs[n] = ng; came[n] = c; push(ng + Math.hypot(gx - x, gz - z), n); }
    }
  }
  if (!found) return undefined;
  const cells = [];
  for (let c = g; c !== -1; c = came[c]) cells.push(c);
  cells.reverse();
  const pts = cells.map((c) => ({ x: minX + (c % nx) * cell, z: minZ + ((c / nx) | 0) * cell }));
  pts[0] = { x: x1, z: z1 }; pts[pts.length - 1] = { x: x2, z: z2 };
  const out = [pts[0]];
  let a = 0;
  while (a < pts.length - 1) {
    let b = pts.length - 1;
    while (b > a + 1 && !los(pts[a].x, pts[a].z, pts[b].x, pts[b].z)) b--;
    out.push(pts[b]); a = b;
  }
  return out;
}

// ------------------------------------------------------------------------------------------------
// input
const keyName = (code) => {
  if (code.startsWith('Key')) return code.slice(3);
  if (code.startsWith('Digit')) return code.slice(5);
  if (code.startsWith('Numpad') && /\d$/.test(code)) return code.slice(-1);
  const map = { Space: 'Space', ShiftLeft: 'Shift', ShiftRight: 'Shift', ControlLeft: 'Ctrl', ControlRight: 'Ctrl', AltLeft: 'Alt', AltRight: 'Alt',
    Escape: 'Escape', Enter: 'Enter', NumpadEnter: 'Enter', Tab: 'Tab', Backspace: 'Backspace', ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right' };
  return map[code] || (/^F\d+$/.test(code) ? code : code);
};
const pressed = new Set(), justPressed = new Set(), justReleased = new Set();
const down = (k) => { if (!pressed.has(k)) justPressed.add(k); pressed.add(k); };
const up = (k) => { if (pressed.has(k)) justReleased.add(k); pressed.delete(k); };
window.addEventListener('keydown', (ev) => {
  resumeAudio();
  const k = keyName(ev.code);
  if (['Tab', 'Space', 'Up', 'Down', 'Left', 'Right', 'Backspace', 'F1', 'F3', 'F5'].includes(k) || ev.ctrlKey) ev.preventDefault();
  if (!ev.repeat) down(k);
});
window.addEventListener('keyup', (ev) => up(keyName(ev.code)));
window.addEventListener('blur', () => { for (const k of [...pressed]) up(k); });
const mouseNames = ['MouseLeft', 'MouseMiddle', 'MouseRight'];
let mouseDelta = [0, 0], wheel = 0, wantLock = false;
canvas.addEventListener('mousedown', (ev) => {
  resumeAudio();
  if (wantLock && document.pointerLockElement !== canvas) canvas.requestPointerLock?.();
  down(mouseNames[ev.button] || 'MouseLeft');
});
window.addEventListener('mouseup', (ev) => up(mouseNames[ev.button] || 'MouseLeft'));
window.addEventListener('mousemove', (ev) => { mouseDelta[0] += ev.movementX || 0; mouseDelta[1] += ev.movementY || 0; });
window.addEventListener('wheel', (ev) => { wheel += ev.deltaY > 0 ? -1 : 1; }, { passive: true });
window.addEventListener('contextmenu', (ev) => ev.preventDefault());
document.addEventListener('pointerlockchange', () => {
  // The browser took the lock away (the player pressed Esc): tell the game, like a native Escape press.
  if (document.pointerLockElement !== canvas && wantLock) { justPressed.add('Escape'); justReleased.add('Escape'); }
});
function setCursorLocked(v) {
  wantLock = !!v;
  if (wantLock) { if (document.pointerLockElement !== canvas) canvas.requestPointerLock?.()?.catch?.(() => {}); }
  else if (document.pointerLockElement) document.exitPointerLock();
  canvas.style.cursor = wantLock ? 'none' : 'default';
}
const PAD = ['PadA', 'PadB', 'PadX', 'PadY', 'PadLB', 'PadRB', 'PadLT', 'PadRT', 'PadBack', 'PadStart', 'PadLS', 'PadRS', 'PadUp', 'PadDown', 'PadLeft', 'PadRight'];
let pad = null;
function pollGamepad() {
  const gp = [...(navigator.getGamepads?.() || [])].find((g) => g && g.connected);
  if (!gp) { if (pad) PAD.forEach(up); pad = null; return; }
  PAD.forEach((k, i) => { const b = gp.buttons[i]; if (b && (b.pressed || b.value > 0.5)) down(k); else up(k); });
  const ax = (i) => num(gp.axes[i], 0);
  pad = [ax(0), -ax(1), ax(2), -ax(3), num(gp.buttons[6]?.value, 0), num(gp.buttons[7]?.value, 0)];
}

// ------------------------------------------------------------------------------------------------
// UI (absolute boxes like the engine's Bevy UI: flex-centred content, px or % positions)
const uiRoot = document.getElementById('cf-ui');
const uiEls = new Map(); // id -> {el, st, txt, img}
let uiClicked = new Set(), uiClickedNext = new Set();
const uiHovered = new Set();
function uiVal(v) {
  if (typeof v === 'string') { const s = v.trim(); if (s.endsWith('%')) { const n = parseFloat(s); return isNaN(n) ? undefined : `${n}%`; } const n = parseFloat(s.replace(/px$/, '')); return isNaN(n) ? undefined : `${n}px`; }
  return isNum(v) ? `${v}px` : undefined;
}
function parseUi(kind, t) {
  t = t || {};
  const tr = vec3(t.translate);
  const o = {
    left: uiVal(t.left ?? t.x), top: uiVal(t.top ?? t.y), right: uiVal(t.right), bottom: uiVal(t.bottom),
    width: uiVal(t.width ?? t.w), height: uiVal(t.height ?? t.h),
    translate: tr ? [tr[0], tr[1]] : (t.center === true ? [-50, -50] : (t.center_x === true ? [-50, 0] : undefined)),
    rotate: optNum(t.rotate), scale: optNum(t.scale), bg: colorOf(t.bg) || undefined, color: colorOf(t.color) || undefined,
    text: typeof t.text === 'string' ? t.text : (isNum(t.text) ? (Number.isInteger(t.text) ? String(t.text) : String(t.text)) : undefined),
    font_size: optNum(t.font_size) ?? optNum(t.size), align: str(t.align), border_width: optNum(t.border_width) ?? optNum(t.border),
    border_color: colorOf(t.border_color) || undefined, radius: optNum(t.radius), opacity: optNum(t.opacity), z: optNum(t.z),
    visible: typeof t.visible === 'boolean' ? t.visible : undefined, image: str(t.image), parent: str(t.parent), padding: optNum(t.padding),
  };
  for (const k of Object.keys(o)) if (o[k] === undefined) delete o[k];
  return o;
}
function applyUi(id, kind, opts) {
  let u = uiEls.get(id);
  if (u) {
    const before = JSON.stringify(u.st);
    Object.assign(u.st, opts);
    if (JSON.stringify(u.st) === before) return;
  } else {
    const el = document.createElement('div');
    el.className = 'cf-ui';
    u = { el, st: { kind, ...opts } };
    const parent = u.st.parent && uiEls.get(u.st.parent);
    (parent ? parent.el : uiRoot).appendChild(el);
    if (kind === 'button') {
      el.classList.add('cf-btn');
      el.addEventListener('pointerdown', (ev) => { ev.stopPropagation(); resumeAudio(); uiClickedNext.add(id); });
      el.addEventListener('pointerenter', () => uiHovered.add(id));
      el.addEventListener('pointerleave', () => uiHovered.delete(id));
    }
    uiEls.set(id, u);
  }
  const s = u.st, el = u.el, st = el.style;
  const op = Math.min(Math.max(s.opacity ?? 1, 0), 1);
  st.left = s.left ?? 'auto'; st.top = s.top ?? 'auto'; st.right = s.right ?? 'auto'; st.bottom = s.bottom ?? 'auto';
  st.width = s.width ?? 'auto'; st.height = s.height ?? 'auto';
  const bw = s.border_width ?? 0;
  st.borderWidth = `${bw}px`; st.borderStyle = bw ? 'solid' : 'none';
  st.borderColor = s.border_color ? cssColor(s.border_color, op) : 'transparent';
  st.padding = `${s.padding ?? (s.kind === 'button' ? 8 : 0)}px`;
  st.borderRadius = `${s.radius ?? 0}px`;
  const tr = s.translate || [0, 0];
  st.transform = `translate(${tr[0]}%, ${tr[1]}%) rotate(${s.rotate ?? 0}deg) scale(${s.scale ?? 1})`;
  st.background = s.bg ? cssColor(s.bg, op) : (s.kind === 'button' ? cssColor([0.1, 0.12, 0.16, 0.9], op) : 'transparent');
  st.visibility = s.visible === false ? 'hidden' : 'inherit';
  st.zIndex = String(s.z ?? 0);
  if (s.text != null) {
    if (!u.txt) { u.txt = document.createElement('span'); u.txt.className = 'cf-txt'; el.prepend(u.txt); }
    if (u.txt.textContent !== s.text) u.txt.textContent = s.text;
    u.txt.style.fontSize = `${s.font_size ?? 18}px`;
    u.txt.style.color = cssColor(s.color || [0.92, 0.94, 0.97, 1], op);
    u.txt.style.textAlign = s.align === 'left' ? 'left' : s.align === 'right' ? 'right' : 'center';
  }
  if (s.image) {
    if (!u.img) { u.img = document.createElement('img'); u.img.className = 'cf-img'; u.img.draggable = false; el.prepend(u.img); }
    const src = assetUrl(s.image);
    if (u.img.getAttribute('src') !== src) u.img.src = src;
    u.img.style.opacity = String((s.color ? s.color[3] : 1) * op);
  }
}
function removeUi(id) {
  const u = uiEls.get(id);
  if (!u) return;
  u.el.querySelectorAll('.cf-ui').forEach(() => {});
  u.el.remove();
  for (const [k, v] of uiEls) if (v === u || u.el.contains(v.el)) uiEls.delete(k);
}
const hud = document.getElementById('cf-hud');
if (hud && scene.default_hud === false) hud.style.display = 'none';

// ------------------------------------------------------------------------------------------------
// audio (master / music / sfx buses like the engine's AudioBuses)
const AC = window.AudioContext || window.webkitAudioContext;
const actx = AC ? new AC() : null;
const buses = { master: 1, music: 1, sfx: 1 };
for (const [k, v] of Object.entries(scene.audio || {})) if (k in buses && isNum(v)) buses[k] = Math.min(Math.max(v, 0), 1);
const busGain = {};
if (actx) {
  busGain.master = actx.createGain(); busGain.master.connect(actx.destination);
  for (const b of ['music', 'sfx']) { busGain[b] = actx.createGain(); busGain[b].connect(busGain.master); }
  for (const b of Object.keys(buses)) busGain[b].gain.value = buses[b];
}
function resumeAudio() { if (actx && actx.state === 'suspended') actx.resume(); }
const soundCache = new Map();
function loadSound(path) {
  if (!soundCache.has(path)) {
    soundCache.set(path, fetch(assetUrl(path)).then((r) => { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); })
      .then((b) => actx.decodeAudioData(b)).catch(() => { err(`sound failed to load: ${path} (check the path under assets/)`); return null; }));
  }
  return soundCache.get(path);
}
const isMusic = (bus, path) => {
  if (bus) return String(bus).toLowerCase() === 'music';
  const p = String(path).toLowerCase();
  return ['music', 'theme', 'soundtrack', 'bgm'].some((w) => p.includes(w));
};
const loops = new Map(); // id -> {gain, src}
function playSound(path, vol, speed, bus, loopId) {
  if (!actx) return;
  const g = actx.createGain();
  g.gain.value = Math.min(Math.max(num(vol, 1), 0), 4);
  g.connect(isMusic(bus, path) ? busGain.music : busGain.sfx);
  const rec = { gain: g, src: null, stopped: false };
  if (loopId) loops.set(loopId, rec);
  loadSound(path).then((buf) => {
    if (!buf || rec.stopped) return;
    const src = actx.createBufferSource();
    src.buffer = buf;
    src.playbackRate.value = Math.max(num(speed, 1), 0.05);
    src.loop = !!loopId;
    src.connect(g);
    src.start();
    rec.src = src;
    if (!loopId) src.onended = () => g.disconnect();
  });
}

// ------------------------------------------------------------------------------------------------
// character controller (cf.spawn_controller): walk, sprint, jump, steps, gravity, fps/third camera
const controllers = new Map();
function ctlBox(c) {
  return new THREE.Box3(new THREE.Vector3(c.pos.x - c.o.radius, c.pos.y, c.pos.z - c.o.radius), new THREE.Vector3(c.pos.x + c.o.radius, c.pos.y + c.o.height, c.pos.z + c.o.radius));
}
const CTL_DEFAULTS = { mode: 'fps', height: 1.8, radius: 0.35, eye: 1.68, speed: 4.5, sprint: 1.6, jump: 5.5, gravity: -18, step: 0.35, slope: 45,
  camera: true, camera_distance: 4, camera_height: null, sensitivity: 0.0025, invert_y: false, input: true, enabled: true, model: null, model_yaw: PI, anims: {}, yaw: 0 };
function spawnController(name, t) {
  t = t || {};
  const o = { ...CTL_DEFAULTS };
  for (const k of Object.keys(CTL_DEFAULTS)) if (t[k] != null) o[k] = t[k];
  despawn(name);
  const e = spawnObject(name, { ...parseSpawn({ kind: 'empty' }), pos: [num(t.x, 0), num(t.y, 0), num(t.z, 0)] });
  const c = { name, o, pos: e.obj.position, vel: new THREE.Vector3(), yaw: num(o.yaw, 0), pitch: 0, grounded: false, sprinting: false, ai: null, lastAnim: null, ent: e };
  controllers.set(name, c);
  if (o.model) spawnObject(`${name}_model`, { ...parseSpawn({ model: o.model, fit_height: o.height, ground: true, center: true }), parent: name, hit: false });
  return name;
}
function updateControllers(dt) {
  for (const c of controllers.values()) {
    if (c.ent.dead) { controllers.delete(c.name); continue; }
    const o = c.o;
    if (!o.enabled) continue;
    let mx = 0, mz = 0, jump = false, sprint = false;
    if (o.input) {
      if (pressed.has('W') || pressed.has('Up')) mz += 1;
      if (pressed.has('S') || pressed.has('Down')) mz -= 1;
      if (pressed.has('D') || pressed.has('Right')) mx += 1;
      if (pressed.has('A') || pressed.has('Left')) mx -= 1;
      jump = justPressed.has('Space') || justPressed.has('PadA');
      sprint = pressed.has('Shift') || pressed.has('PadLS') || (pad && pad[4] > 0.5);
      if (pad) { if (Math.abs(pad[0]) > 0.15) mx += pad[0]; if (Math.abs(pad[1]) > 0.15) mz += pad[1]; }
      const looking = document.pointerLockElement === canvas || pressed.has('MouseRight');
      if (o.camera && looking) {
        c.yaw -= mouseDelta[0] * o.sensitivity;
        c.pitch -= mouseDelta[1] * o.sensitivity * (o.invert_y ? -1 : 1);
      }
      if (o.camera && pad) {
        if (Math.abs(pad[2]) > 0.15) c.yaw -= pad[2] * 2.6 * dt;
        if (Math.abs(pad[3]) > 0.15) c.pitch += pad[3] * 2.0 * (o.invert_y ? -1 : 1) * dt;
      }
      c.pitch = Math.min(Math.max(c.pitch, -1.45), 1.45);
    } else if (c.ai) { mx = c.ai.x; mz = c.ai.z; jump = c.ai.jump; sprint = c.ai.sprint; c.ai.jump = false; }
    const len = Math.hypot(mx, mz);
    if (len > 1) { mx /= len; mz /= len; }
    const sp = o.speed * (sprint ? o.sprint : 1);
    const fx = -Math.sin(c.yaw), fz = -Math.cos(c.yaw), rx = Math.cos(c.yaw), rz = -Math.sin(c.yaw);
    c.vel.x = (fx * mz + rx * mx) * sp;
    c.vel.z = (fz * mz + rz * mx) * sp;
    c.sprinting = sprint && len > 0.1;
    if (c.grounded && jump) { c.vel.y = o.jump; c.grounded = false; }
    c.vel.y += o.gravity * dt;
    const solids = solidBoxes(new Set([c.name, `${c.name}_model`]));
    const overl = () => solids.filter(([, b]) => b.intersectsBox(ctlBox(c)));
    for (const ax of ['x', 'z']) {
      c.pos[ax] += c.vel[ax] * dt;
      for (const [, b] of overl()) {
        if (c.grounded && b.max.y - c.pos.y <= o.step) { c.pos.y = b.max.y + 0.001; continue; }
        const mid = (b.min[ax] + b.max[ax]) / 2;
        c.pos[ax] = c.pos[ax] < mid ? b.min[ax] - o.radius - 0.001 : b.max[ax] + o.radius + 0.001;
      }
    }
    c.pos.y += c.vel.y * dt;
    c.grounded = false;
    for (const [, b] of overl()) {
      if (c.vel.y <= 0 && b.max.y - c.pos.y < o.height * 0.5) { c.pos.y = b.max.y; c.vel.y = -2; c.grounded = true; }
      else if (c.vel.y > 0) { c.pos.y = b.min.y - o.height - 0.001; c.vel.y = 0; }
    }
    const th = terrainHeight(c.pos.x, c.pos.z);
    if (c.pos.y <= th) { c.pos.y = th; c.vel.y = -2; c.grounded = true; }
    if (!c.grounded && c.vel.y <= 0) {
      // snap to the ground just below (walking down steps)
      for (const [, b] of solids) {
        if (c.pos.x + o.radius > b.min.x && c.pos.x - o.radius < b.max.x && c.pos.z + o.radius > b.min.z && c.pos.z - o.radius < b.max.z && c.pos.y - b.max.y >= 0 && c.pos.y - b.max.y < 0.08) { c.pos.y = b.max.y; c.grounded = true; c.vel.y = -2; }
      }
    }
    const model = ents.get(`${c.name}_model`);
    const moving = Math.hypot(c.vel.x, c.vel.z) > 0.3;
    if (o.mode === 'third' && moving) c.face = Math.atan2(-c.vel.x, -c.vel.z);
    if (model) {
      model.obj.rotation.set(0, (o.mode === 'third' ? (c.face ?? c.yaw) : c.yaw) - c.yaw + o.model_yaw, 0);
      model.obj.position.set(0, 0, 0);
      c.ent.obj.rotation.set(0, c.yaw, 0);
      const A = o.anims || {};
      if (model.mixer) {
        const speed = Math.hypot(c.vel.x, c.vel.z);
        if (!c.grounded && A.jump) { if (c.lastAnim !== 'jump') { applyAnim(model, { clip: A.jump, looped: false, speed: 1, fade: 0.15, restart: true }); c.lastAnim = 'jump'; } }
        else if (!moving && A.idle) { if (c.lastAnim !== 'idle') { applyAnim(model, { clip: A.idle, looped: true, speed: 1, fade: 0.2, restart: false }); c.lastAnim = 'idle'; } }
        else if (moving && (A.walk || A.run)) {
          const r = Math.min(1, Math.max(0, (speed - o.speed * 0.5) / (o.speed * o.sprint - o.speed * 0.5)));
          const key = 'move' + Math.round(r * 25);
          if (c.lastAnim !== key) { applyBlend(model, [[A.walk || A.run, 1 - r], [A.run || A.walk, r]].filter(([, w]) => w > 0.001), 1); c.lastAnim = key; }
        }
      }
    }
    if (o.camera) {
      if (o.mode === 'third') {
        const h = o.camera_height ?? o.height * 0.9;
        const target = new THREE.Vector3(c.pos.x, c.pos.y + h, c.pos.z);
        const back = new THREE.Vector3(Math.sin(c.yaw) * Math.cos(c.pitch), -Math.sin(c.pitch), Math.cos(c.yaw) * Math.cos(c.pitch));
        let dist = o.camera_distance;
        const hit = raycastAll(target.toArray(), back.toArray(), dist, { ignore: [c.name, `${c.name}_model`] })[0];
        if (hit) dist = Math.max(0.3, hit[1] - 0.2);
        camera.position.copy(target).addScaledVector(back, dist);
        camera.rotation.set(c.pitch, c.yaw, 0, 'YXZ');
      } else {
        camera.position.set(c.pos.x, c.pos.y + o.eye, c.pos.z);
        camera.rotation.set(c.pitch, c.yaw, 0, 'YXZ');
      }
      camYaw = c.yaw; camPitch = c.pitch;
      c.drivesCamera = true;
    }
  }
}

// ------------------------------------------------------------------------------------------------
// misc engine features
let weaponVM = null, weaponKick = 0;
function setupShadow(light, kind) {
  const size = Number(scene.shadow_map_size) || 2048;
  light.shadow.mapSize.set(size, size);
  light.shadow.bias = -0.0005;
  light.shadow.normalBias = 0.02;
  if (kind === 'directional') {
    const r = Math.min(shadowDistance, 60) * 0.6;
    Object.assign(light.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 0.5, far: 300 });
  }
}
function updateLodsAndCull(frame) {
  if (frame % 6 !== 3) return;
  const cp = camera.getWorldPosition(new THREE.Vector3());
  for (const e of ents.values()) {
    if (e.cull) {
      const d = e.obj.getWorldPosition(_v).distanceTo(cp);
      const c = d > e.cull;
      if (c !== e.culled) { e.culled = c; refreshVisible(e); }
    }
    if (e.lods && e.model) {
      const d = e.obj.getWorldPosition(_v).distanceTo(cp);
      let lvl = 0;
      e.lods.levels.forEach(([dist], i) => { if (d >= dist) lvl = i + 1; });
      if (lvl !== e.lods.active) {
        e.lods.active = lvl;
        e.model.visible = lvl === 0;
        e.lods.levels.forEach(([, child], i) => { child.vis = lvl === i + 1; refreshVisible(child); });
      }
    }
  }
}
function setSkybox(path, brightness) {
  if (!path) { world.background = srgb(skyColor); world.environment = null; return; }
  texLoader.load(assetUrl(path), (t) => {
    t.mapping = THREE.EquirectangularReflectionMapping;
    t.colorSpace = THREE.SRGBColorSpace;
    world.background = t;
    world.backgroundIntensity = num(brightness, 1);
    const pm = new THREE.PMREMGenerator(renderer);
    world.environment = pm.fromEquirectangular(t).texture;
    world.environmentIntensity = num(scene.environment_intensity, 1);
    pm.dispose();
  }, undefined, () => err(`skybox failed to load: ${path}`));
}
let skyColor = sky;
function setGraphics(t) {
  if (!t || typeof t !== 'object') return;
  const p = str(t.preset);
  if (p === 'low') { renderer.setPixelRatio(1); renderer.shadowMap.enabled = false; }
  else if (p === 'medium') { renderer.setPixelRatio(1); renderer.shadowMap.enabled = true; }
  else if (p === 'high' || p === 'ultra') { renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2)); renderer.shadowMap.enabled = true; }
  world.traverse((o) => { if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => { m.needsUpdate = true; }); });
}
function ownMaterials(e) {
  if (e.ownMats) return e.ownMats;
  const out = [];
  e.obj.traverse((m) => {
    if (!m.isMesh) return;
    if (m.userData.cfName && m.userData.cfName !== e.name) return;
    if (!m.userData.ownMaterial) { m.material = Array.isArray(m.material) ? m.material.map((x) => x.clone()) : m.material.clone(); m.userData.ownMaterial = true; }
    (Array.isArray(m.material) ? m.material : [m.material]).forEach((x) => out.push(x));
  });
  if (e.model || e.kind !== 'model') e.ownMats = out;
  return out;
}
const dirty = (e) => { e.boxDirty = true; };

// ------------------------------------------------------------------------------------------------
// the cf.* API
let elapsed = 0;
function withEnt(name, what, f) { const e = getEnt(name, what); if (e) f(e); }
const cf = {
  log: (m) => { console.log(String(m)); logs.push(String(m)); if (logs.length > 200) logs.shift(); },
  set_hud: (t) => { if (hud) hud.textContent = String(t ?? ''); },
  spawn: (name, opts) => {
    const o = parseSpawn(opts);
    if (typeof name !== 'string' || !name) name = `_auto_${++autoName}`;
    spawnObject(name, o);
    return name;
  },
  spawn_glb: (name, path, x, y, z, scale, physics) => {
    const o = parseSpawn({ model: path, x, y, z, physics: physics || 'none' });
    o.scale = [Math.max(num(scale, 1), 0.05), Math.max(num(scale, 1), 0.05), Math.max(num(scale, 1), 0.05)];
    spawnObject(name, o);
  },
  despawn: (n) => despawn(n),
  set_position: (n, x, y, z) => {
    if (n === 'camera' || n === camName) { camera.position.set(x, y, z); return; }
    withEnt(n, 'set_position', (e) => { e.obj.position.set(x, y, z); dirty(e); });
  },
  set_rotation: (n, rx, ry, rz) => withEnt(n, 'set_rotation', (e) => { e.obj.rotation.set(num(rx, 0), num(ry, 0), num(rz, 0), 'XYZ'); dirty(e); }),
  set_rotation_y: (n, yaw) => withEnt(n, null, (e) => { e.obj.rotation.set(0, num(yaw, 0), 0, 'XYZ'); dirty(e); }),
  set_transform: (n, x, y, z, rx, ry, rz) => {
    cf.set_position(n, x, y, z);
    if (rx != null || ry != null || rz != null) cf.set_rotation(n, num(rx, 0), num(ry, 0), num(rz, 0));
  },
  set_scale: (n, sx, sy, sz) => withEnt(n, null, (e) => {
    const y = num(sy, sx), z = num(sz, num(sy, sx));
    e.obj.scale.set(sx, y, z);
    if (e.particle) e.particle.baseScale.set(sx, y, z);
    dirty(e);
  }),
  set_visible: (n, v) => withEnt(n, null, (e) => { e.vis = !!v; refreshVisible(e); dirty(e); }),
  set_color: (n, c, a) => {
    const col = colorOf(c);
    if (!col) throw new Error('cf.set_color: colour must be 0xRRGGBB, "#rrggbb" or {r,g,b}');
    if (isNum(a)) col[3] = a;
    withEnt(n, null, (e) => ownMaterials(e).forEach((m) => {
      m.color?.setRGB(col[0], col[1], col[2], THREE.SRGBColorSpace);
      if (col[3] < 0.999 && !m.transparent) { m.transparent = true; m.depthWrite = false; m.needsUpdate = true; }
      if (m.transparent && m.blending !== THREE.AdditiveBlending) m.opacity = col[3];
      else if (m.blending === THREE.AdditiveBlending) m.opacity = col[3];
    }));
  },
  set_emissive: (n, c, s) => {
    const col = colorOf(c) || [0, 0, 0, 1];
    withEnt(n, null, (e) => ownMaterials(e).forEach((m) => { if (m.emissive) { m.emissive.setRGB(col[0], col[1], col[2], THREE.SRGBColorSpace); m.emissiveIntensity = num(s, 1); } }));
  },
  set_opacity: (n, a) => withEnt(n, null, (e) => ownMaterials(e).forEach((m) => {
    m.opacity = a;
    if (!m.transparent && a < 0.999) { m.transparent = true; m.depthWrite = false; m.needsUpdate = true; }
  })),
  set_light: (n, intensity, c, range) => withEnt(n, 'set_light', (e) => {
    const l = e.obj;
    if (!l.isLight) return;
    const k = l.isDirectionalLight ? K_DIR : K_POINT;
    if (isNum(intensity)) l.intensity = intensity * k;
    const col = c != null ? colorOf(c) : null;
    if (col) l.color.setRGB(col[0], col[1], col[2], THREE.SRGBColorSpace);
    if (isNum(range) && 'distance' in l) l.distance = range;
  }),
  set_line: (n, x1, y1, z1, x2, y2, z2, th) => withEnt(n, null, (e) => {
    const a = new THREE.Vector3(x1, y1, z1), b = new THREE.Vector3(x2, y2, z2), d = b.clone().sub(a);
    const len = Math.max(d.length(), 1e-4);
    const t = num(th, 0.01);
    e.obj.position.copy(a).add(b).multiplyScalar(0.5);
    e.obj.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), d.divideScalar(len));
    e.obj.scale.set(t, t, len);
  }),
  apply_impulse: (n, x, y, z) => withEnt(n, null, (e) => { if (e.body?.vel) e.body.vel.add(new THREE.Vector3(x, y, z).divideScalar(e.body.mass)); }),
  apply_torque_impulse: (n, x, y, z) => withEnt(n, null, (e) => { if (e.body?.ang) e.body.ang.add(new THREE.Vector3(x, y, z).divideScalar(e.body.mass * 0.4)); }),
  set_velocity: (n, x, y, z) => withEnt(n, null, (e) => { if (e.body?.vel) e.body.vel.set(x, y, z); }),
  set_angular_velocity: (n, x, y, z) => withEnt(n, null, (e) => { if (e.body?.ang) e.body.ang.set(x, y, z); }),
  play_anim: (n, clip, o) => {
    let r = { clip: String(clip), looped: true, speed: 1, fade: 0.15, restart: false, layer: null, weight: 1 };
    if (o && typeof o === 'object') {
      r = { clip: String(clip), looped: bool(o.loop, true), speed: num(o.speed, 1), fade: num(o.fade, 0.15), restart: bool(o.restart, false),
        weight: Math.min(Math.max(num(o.weight, 1), 0), 1), layer: str(o.layer)?.toLowerCase() || null };
      if (r.layer && r.layer !== 'upper') throw new Error(`play_anim: layer '${r.layer}' must be "upper"`);
    } else if (typeof o === 'boolean') r.looped = o;
    const e = getEnt(n, 'play_anim');
    if (!e) return;
    if (e.kind !== 'model') return logMissing('play_anim (not a model)', n);
    if (!e.mixer) { if (r.layer) e.anim.layerPending = r; else e.anim.pending = r; return; }
    r.layer ? applyLayer(e, r) : applyAnim(e, r);
  },
  stop_anim: (n, layer, fade) => withEnt(n, null, (e) => {
    if (!e.mixer) return;
    if (layer) { if (e.anim.layer) { e.anim.layer.target = 0; e.anim.layer.rate = 1 / Math.max(num(fade, 0.2), 0.01); } }
    else { e.mixer.stopAllAction(); e.anim.current = null; e.anim.blend = []; e.anim.layer = null; }
  }),
  blend_anim: (n, w, o) => {
    const e = getEnt(n, 'blend_anim');
    if (!e) return;
    if (e.kind !== 'model') return logMissing('blend_anim (not a model)', n);
    const weights = Object.entries(w || {}).filter(([, v]) => isNum(v)).sort((a, b) => (a[0] < b[0] ? -1 : 1));
    const speed = num(o?.speed, 1);
    if (!e.mixer) { e.anim.blendPending = [weights, speed]; return; }
    applyBlend(e, weights, speed);
  },
  get_anims: (n) => { const e = ents.get(n); return (e?.clips || []).map((c) => c.name); },
  anim_finished: (n, layer) => { const e = ents.get(n); if (!e?.anim) return false; return layer ? !!e.anim.layerFinished : !!e.anim.finished; },
  set_node_rotation: (n, node, rx, ry, rz) => {
    const e = ents.get(n);
    if (!e?.model) return;
    e.nodes = e.nodes || new Map();
    let t = e.nodes.get(node);
    if (!t) { const want = String(node).toLowerCase(); e.model.traverse((o) => { if (!t && o.name.toLowerCase().includes(want)) t = o; }); if (t) e.nodes.set(node, t); }
    if (t) t.rotation.set(rx, ry, rz, 'XYZ');
  },
  get_node_position: (n, node) => {
    const e = ents.get(n);
    if (!e?.model) return undefined;
    const want = String(node).toLowerCase();
    let t = null;
    e.model.traverse((o) => { if (!t && o.name.toLowerCase().includes(want)) t = o; });
    if (!t) return undefined;
    const p = t.getWorldPosition(new THREE.Vector3());
    return multi(p.x, p.y, p.z);
  },
  track_node: () => {},
  get_bounds: (n) => { const e = ents.get(n); if (!e) return undefined; if (e.bounds) return multi(e.bounds.x, e.bounds.y, e.bounds.z);
    if (e.kind === 'model') return undefined; const o = e.o; return multi(o.size[0] * e.obj.scale.x, o.size[1] * e.obj.scale.y, o.size[2] * e.obj.scale.z); },
  get_position: (n) => {
    const e = getEnt(n);
    if (!e) return undefined;
    const p = e === camEnt ? camera.position : e.obj.getWorldPosition(new THREE.Vector3());
    return multi(p.x, p.y, p.z);
  },
  get_camera: () => {
    const p = camera.getWorldPosition(new THREE.Vector3()), f = camera.getWorldDirection(new THREE.Vector3());
    return multi(p.x, p.y, p.z, f.x, f.y, f.z);
  },
  get_crosshair_hit: () => {
    const p = camera.getWorldPosition(new THREE.Vector3()), f = camera.getWorldDirection(new THREE.Vector3());
    const h = raycastAll(p.toArray(), f.toArray(), 120, null)[0];
    return h ? multi(h[0], h[1], ...h[2]) : multi(undefined, 0, 0, 0, 0);
  },
  raycast: (ox, oy, oz, dx, dy, dz, max, filter) => {
    const h = raycastAll([ox, oy, oz], [dx, dy, dz], num(max, 120), filter)[0];
    return h ? multi(h[0], h[1], h[2][0], h[2][1], h[2][2], h[3]) : undefined;
  },
  raycast_all: (ox, oy, oz, dx, dy, dz, max, filter) => {
    const seen = new Set(), out = [];
    for (const h of raycastAll([ox, oy, oz], [dx, dy, dz], num(max, 120), filter)) {
      if (seen.has(h[0])) continue;
      seen.add(h[0]);
      out.push({ name: h[0], dist: h[1], x: h[2][0], y: h[2][1], z: h[2][2], part: h[3] });
    }
    return out;
  },
  find_path: (x1, z1, x2, z2, o) => findPath(x1, z1, x2, z2, o),
  is_key_pressed: (k) => pressed.has(k),
  is_key_just_pressed: (k) => justPressed.has(k),
  is_key_just_released: (k) => justReleased.has(k),
  get_mouse_delta: () => multi(mouseDelta[0], mouseDelta[1]),
  get_gamepad: () => (pad ? multi(true, ...pad) : multi(false, 0, 0, 0, 0, 0, 0)),
  get_mouse_wheel: () => wheel,
  is_cursor_locked: () => wantLock,
  get_screen_size: () => multi(window.innerWidth, window.innerHeight),
  get_time: () => elapsed,
  set_cursor_locked: (v) => setCursorLocked(v),
  set_camera: (x, y, z, yaw, pitch, roll) => {
    scriptCamera = true;
    camYaw = num(yaw, 0); camPitch = num(pitch, 0);
    camera.position.set(x, y, z);
    camera.rotation.set(camPitch, camYaw, num(roll, 0), 'YXZ');
  },
  set_fov: (d) => { camera.fov = Math.min(Math.max(d, 5), 150); camera.updateProjectionMatrix(); },
  ui_remove: (id) => removeUi(id),
  ui_clicked: (id) => uiClicked.has(id),
  ui_hovered: (id) => uiHovered.has(id),
  play_sound: (path, vol, speed, bus) => playSound(path, vol, speed, bus, null),
  play_loop: (id, path, vol, speed, bus) => { if (!loops.has(id)) playSound(path, vol, speed, bus, id); },
  stop_sound: (id) => { const r = loops.get(id); if (!r) return; r.stopped = true; try { r.src?.stop(); } catch (e) { /* not started */ } r.gain.disconnect(); loops.delete(id); },
  set_sound_volume: (id, v) => { const r = loops.get(id); if (r) r.gain.gain.value = Math.min(Math.max(v, 0), 4); },
  set_volume: (bus, v) => {
    bus = String(bus).toLowerCase();
    if (!['master', 'music', 'sfx'].includes(bus)) throw new Error(`set_volume: bus '${bus}' must be master, music or sfx`);
    buses[bus] = Math.min(Math.max(v, 0), 1);
    if (busGain[bus]) busGain[bus].gain.value = buses[bus];
  },
  get_volume: (bus) => buses[String(bus).toLowerCase()] ?? 1,
  spawn_controller: (n, o) => spawnController(n, o),
  controller_set: (n, o) => {
    const c = controllers.get(n);
    if (!c) return logMissing('controller_set (not a controller)', n);
    for (const k of Object.keys(CTL_DEFAULTS)) if (o?.[k] != null) c.o[k] = o[k];
    if (isNum(o?.yaw)) c.yaw = o.yaw;
  },
  controller_input: (n, t) => {
    const c = controllers.get(n);
    if (!c) return logMissing('controller_input (not a controller)', n);
    c.ai = { x: num(t?.x, 0), z: num(t?.z, 0), jump: bool(t?.jump, false), sprint: bool(t?.sprint, false) };
  },
  controller_state: (n) => {
    const c = controllers.get(n);
    if (!c) return undefined;
    const sp = Math.hypot(c.vel.x, c.vel.z);
    return { x: c.pos.x, y: c.pos.y, z: c.pos.z, vx: c.vel.x, vy: c.vel.y, vz: c.vel.z, yaw: c.yaw, pitch: c.pitch, grounded: c.grounded, sprinting: c.sprinting, speed: sp, moving: sp > 0.3 };
  },
  set_fog: (c, d) => { const col = colorOf(c) || [0.05, 0.07, 0.11, 1]; world.fog = new THREE.FogExp2(srgb(col), d); },
  set_sky_color: (c) => { const col = colorOf(c) || [0, 0, 0, 1]; skyColor = col; if (!world.background?.isTexture) world.background = srgb(col); },
  set_ambient: (c, b) => { const col = colorOf(c) || [1, 1, 1, 1]; ambient.color = srgb(col); ambient.intensity = b * K_AMB; },
  set_exposure: (ev) => { renderer.toneMappingExposure = Math.pow(2, 9.7 - num(ev, 9.7)); },
  set_bloom: () => {}, // the web build has no post-processing
  set_graphics: (t) => setGraphics(t),
  set_skybox: (p, b) => setSkybox(p, b),
  set_rain: (t) => setRain(t),
  set_weapon_model: (path) => {
    if (weaponVM) camera.remove(weaponVM);
    weaponVM = new THREE.Group();
    weaponVM.position.set(0.26, -0.22, -0.52);
    weaponVM.rotation.y = PI;
    weaponVM.scale.setScalar(0.65);
    camera.add(weaponVM);
    const vm = weaponVM;
    loadGltf(path).then((g) => { if (vm === weaponVM) vm.add(SkeletonUtils.clone(g.scene)); }).catch(() => err(`model failed to load: ${path}`));
  },
  weapon_kick: (a) => { weaponKick = Math.min(weaponKick + a, 1.5); },
  quit: () => { quitting = true; },
  load_json: (p) => {
    if (p in dataFiles) return clean(dataFiles[p]);
    const x = new XMLHttpRequest();
    x.open('GET', assetUrl(p), false);
    try { x.send(); } catch (e) { /* below */ }
    if (x.status !== 200) throw new Error(`cf.load_json: cannot read ${p}`);
    try { dataFiles[p] = JSON.parse(x.responseText); } catch (e) { throw new Error(`cf.load_json: bad JSON in ${p}: ${e.message}`); }
    return clean(dataFiles[p]);
  },
  save_data: (key, data) => {
    if (typeof key !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(key)) throw new Error('save key must be 1-64 letters, digits, - or _');
    localStorage.setItem(`codeforge:${game.title || scene.name}:${key}`, JSON.stringify(data ?? null));
    return true;
  },
  load_data: (key) => {
    if (typeof key !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(key)) throw new Error('save key must be 1-64 letters, digits, - or _');
    const raw = localStorage.getItem(`codeforge:${game.title || scene.name}:${key}`);
    if (raw == null) return undefined;
    try { return clean(JSON.parse(raw)); } catch (e) { return undefined; }
  },
};
for (const kind of ['ui', 'ui_rect', 'ui_text', 'ui_image', 'ui_button']) {
  const k = kind.replace(/^ui_?/, '');
  cf[kind] = (id, o) => applyUi(String(id), k, parseUi(k, o));
}
let quitting = false;

// ------------------------------------------------------------------------------------------------
// scene entities (scene_entity_opts)
function sceneEntityOpts(ent) {
  const o = parseSpawn({});
  const d = (k, v) => (ent[k] !== undefined && ent[k] !== null ? ent[k] : v);
  o.lods = (ent.lods || []).filter((l) => l.dist > 0).map((l) => [l.model, l.dist]).sort((a, b) => a[1] - b[1]);
  o.pos = d('position', [0, 0, 0]); o.rot = d('rotation', [0, 0, 0]); o.visible = d('visible', true); o.parent = ent.parent || undefined;
  o.color = d('color', [0.75, 0.78, 0.82, 1]);
  o.emissive = ent.emissive ? ent.emissive.slice(0, 3) : null; o.emissive_strength = d('emissive_strength', 1);
  o.roughness = d('roughness', 0.65); o.metallic = d('metallic', 0.15); o.unlit = d('unlit', false); o.opacity = d('opacity', 1);
  o.additive = d('additive', false); o.double_sided = d('double_sided', false);
  o.texture = ent.texture || undefined; o.normal_map = ent.normal_map || undefined; o.ao_map = ent.ao_map || undefined; o.uv_repeat = ent.uv_repeat || [1, 1];
  o.physics = d('physics', 'static'); o.mass = d('mass', 10); o.restitution = d('restitution', 0.35); o.friction = d('friction', 0.6);
  o.gravity_scale = d('gravity_scale', 1); o.sensor = d('is_sensor', false) || ent.kind === 'trigger';
  o.hit = d('hit', true) && !(ent.tags || []).includes('nohit'); o.cast_shadows = d('shadows', true); o.shader = ent.shader; o.anim = ent.anim || undefined;
  o.cull_distance = ent.cull_distance > 0 ? ent.cull_distance : undefined;
  const scale = d('scale', [1, 1, 1]);
  const kind = d('kind', 'box');
  if (kind === 'glb' || kind === 'model') {
    o.kind = 'model'; o.model = ent.glb_path; o.scale = scale; o.fit_height = ent.fit_height ?? undefined; o.fit_max = ent.fit_max ?? undefined; o.ground = d('ground', false);
  } else if (kind.endsWith('_light')) {
    o.kind = 'light';
    const lk = kind.replace(/_light$/, '');
    const di = lk === 'spot' ? 80000 : lk === 'directional' ? 14000 : 45000;
    o.light = { kind: lk, color: o.color, intensity: d('light_intensity', di), range: d('light_range', lk === 'spot' ? 28 : 20),
      angle: d('light_angle', 0.6), penumbra: d('light_penumbra', 0.2), shadows: ent.light_shadows };
  } else if (kind === 'sprite_2d') { o.kind = 'plane'; o.size = [scale[0], scale[1], 1]; o.unlit = true; o.double_sided = true; }
  else if (kind === 'trigger') { o.kind = 'box'; o.size = scale; o.visible = false; }
  else if (kind === 'empty') o.kind = 'empty';
  else {
    o.kind = kind; o.size = scale; o.radius = ent.radius ?? Math.max(scale[0] * 0.5, 0.01); o.height = ent.height ?? scale[1]; o.inner = ent.inner ?? 0;
    if (kind === 'capsule') o.height = ent.height ?? Math.max(scale[1] - scale[0], 0.1);
  }
  return o;
}
function setupScene() {
  let firstDir = true;
  for (const ent of scene.entities || []) {
    if (ent.kind === 'directional_light' && ent.light_shadows == null) { ent.light_shadows = firstDir; firstDir = false; }
    else if (ent.kind === 'directional_light' && ent.light_shadows === true) firstDir = false;
  }
  for (const ent of scene.entities || []) {
    if (ent.kind === 'player') {
      const p = ent.position || [0, 1.7, 5];
      camera.position.set(...p);
      camYaw = (ent.rotation || [0, 0, 0])[1]; camPitch = -0.1;
      camera.rotation.set(camPitch, camYaw, 0, 'YXZ');
      camName = ent.name || 'player';
      camera.userData.cfName = camName;
      break;
    }
  }
  if (scene.terrain) buildTerrain(scene.terrain);
  let haveDir = false;
  for (const ent of scene.entities || []) {
    if (ent.kind === 'player') continue;
    if (ent.kind === 'audio_source') {
      if (ent.audio_path) playSound(ent.audio_path, num(ent.audio_volume, 1), 1, ent.audio_bus, ent.audio_loop !== false ? `scene_${ent.name}` : null);
      continue;
    }
    try {
      const e = spawnObject(ent.name || `_auto_${++autoName}`, sceneEntityOpts(ent));
      if (e.obj.isDirectionalLight) {
        haveDir = true;
        if (e.obj.castShadow && !sunLight) { sunLight = e.obj; sunOffset.copy(e.obj.position).sub(e.obj.target.getWorldPosition(new THREE.Vector3())); }
      }
    } catch (ex) { err(`scene entity '${ent.name}': ${ex.message}`); }
  }
  if (!haveDir) {
    const l = new THREE.DirectionalLight(0xffffff, THREE_UNITS ? 1.2 : 14000 * K_DIR);
    l.position.set(8, 16, 6); l.castShadow = true; setupShadow(l, 'directional');
    world.add(l); world.add(l.target);
    sunLight = l; sunOffset.copy(l.position);
  }
  if (scene.skybox) setSkybox(scene.skybox, num(scene.skybox_brightness, 1));
  if (scene.graphics) setGraphics(scene.graphics);
}

// ------------------------------------------------------------------------------------------------
// Luau
const scriptNames = game.scripts || [];
const sources = {};
await Promise.all(scriptNames.map(async (s) => {
  const r = await fetch(`scripts/${s}`, NC);
  if (!r.ok) { err(`script missing: scripts/${s}`); return; }
  sources[s.replace(/\\/g, '/').replace(/\.luau?$/, '')] = { file: s, text: await r.text() };
}));
const TAG = '\u0001J';
const toLuau = (v) => (v !== null && typeof v === 'object' ? TAG + JSON.stringify(v) : v);
const fromLuau = (v) => (typeof v === 'string' && v.startsWith(TAG) ? JSON.parse(v.slice(2)) : v);
let luau = null;
luau = await LuauState.createAsync({
  // Every cf.* call from Luau lands here: tables arrive as JSON text, results go back the same way.
  __js: (name, ...args) => {
    const f = cf[name];
    if (typeof f !== 'function') throw new Error(`cf.${name} is not available in the browser build`);
    const r = f(...args.map(fromLuau));
    if (r && r.__multi) return r.values.map((x) => toLuau(clean(x)));
    const c = clean(r);
    return c === undefined ? undefined : [toLuau(c)];
  },
  // Compiles a script for `require` / the main script (the browser Luau has no loadstring).
  __js_source: (key) => {
    const src = sources[key];
    if (!src) return undefined;
    return [luau.loadstring(src.text, '@' + src.file, false), src.file];
  },
  __cf_names: Object.keys(cf).join(','),
});
const preludeText = await (await fetch('player/prelude.luau', NC)).text();
const [luaLoad, luaStart, luaUpdateFn, luaCollisionFn] = await luau.loadstring(preludeText, '@prelude.luau', true)();
const first = (r) => (Array.isArray(r) ? r[0] : r);
const luaUpdate = async (dt) => first(await luaUpdateFn(dt));
const luaCollision = async (a, b) => first(await luaCollisionFn(a, b));
const mainScript = String((scene.lua_scripts || [])[0] || '').replace(/^scripts\//, '');

setupScene();
if (mainScript) {
  const e1 = first(await luaLoad(mainScript));
  if (e1) err(e1);
  const e2 = first(await luaStart());
  if (e2) err(e2);
}
document.getElementById('cf-loading')?.remove();

// ------------------------------------------------------------------------------------------------
// fly camera (scene fly_camera, when no script or controller owns the camera)
function flyCamera(dt) {
  if (scene.fly_camera === false || scriptCamera || [...controllers.values()].some((c) => c.drivesCamera)) return;
  if (pressed.has('MouseRight') || document.pointerLockElement === canvas) { camYaw -= mouseDelta[0] * 0.0025; camPitch = Math.min(Math.max(camPitch - mouseDelta[1] * 0.0025, -1.5), 1.5); }
  const sp = (pressed.has('Shift') ? 14 : 5) * dt;
  const f = new THREE.Vector3(-Math.sin(camYaw), 0, -Math.cos(camYaw)), r = new THREE.Vector3(Math.cos(camYaw), 0, -Math.sin(camYaw));
  if (pressed.has('W')) camera.position.addScaledVector(f, sp);
  if (pressed.has('S')) camera.position.addScaledVector(f, -sp);
  if (pressed.has('D')) camera.position.addScaledVector(r, sp);
  if (pressed.has('A')) camera.position.addScaledVector(r, -sp);
  if (pressed.has('E')) camera.position.y += sp;
  if (pressed.has('Q')) camera.position.y -= sp;
  camera.rotation.set(camPitch, camYaw, 0, 'YXZ');
}

// ------------------------------------------------------------------------------------------------
// main loop
let workMs = 0, frame = 0, last = performance.now(), fpsAcc = 0, fpsN = 0, fps = 0, showFps = false;
const fpsBox = document.getElementById('cf-fps');
let ticking = false;
async function tick(now) {
  if (quitting) { document.getElementById('cf-quit').style.display = 'flex'; return; }
  requestAnimationFrame(tick);
  if (ticking) return; // the previous frame's Luau call is still running
  ticking = true;
  try { await frameStep(now); } finally { ticking = false; }
}
async function frameStep(now) {
  const w0 = performance.now();
  const dt = Math.min(Math.max((now - last) / 1000, 0), 0.1);
  last = now;
  elapsed += dt;
  frame++;
  pollGamepad();
  uiClicked = uiClickedNext; uiClickedNext = new Set();
  if (justPressed.has('F3')) { showFps = !showFps; fpsBox.style.display = showFps ? 'block' : 'none'; }
  updateControllers(dt);
  const e = await luaUpdate(dt);
  if (e) err(e);
  stepPhysics(dt);
  while (collisionQueue.length) { const [a, b] = collisionQueue.shift(); const ce = await luaCollision(a, b); if (ce) err(ce); }
  updateParticles(dt);
  updateRain(dt);
  updateAnims(dt);
  updateLodsAndCull(frame);
  flyCamera(dt);
  if (weaponVM) { weaponKick = Math.max(0, weaponKick - dt * 6); weaponVM.position.z = -0.52 + weaponKick * 0.06; weaponVM.rotation.x = weaponKick * 0.12; }
  if (sunLight) {
    const c = camera.getWorldPosition(new THREE.Vector3());
    sunLight.target.position.copy(c);
    sunLight.position.copy(c).add(sunOffset.clone().setLength(80));
    sunLight.target.updateMatrixWorld();
  }
  renderer.render(world, camera);
  justPressed.clear(); justReleased.clear(); mouseDelta = [0, 0]; wheel = 0;
  workMs = workMs * 0.9 + (performance.now() - w0) * 0.1;
  fpsAcc += dt; fpsN++;
  if (fpsAcc >= 0.5) { fps = fpsN / fpsAcc; fpsAcc = 0; fpsN = 0; if (showFps) fpsBox.textContent = `${fps.toFixed(0)} FPS  ${workMs.toFixed(1)} ms`; }
}
requestAnimationFrame(tick);

// test hook (the Studio's web smoke test reads it)
window.__cf = {
  errors, logs, ents, cf, get frame() { return frame; }, get fps() { return fps; }, get workMs() { return workMs; },
  uiText: () => [...uiEls.entries()].filter(([, u]) => u.st.text != null && u.st.visible !== false && u.el.offsetParent !== null).map(([id, u]) => `${id}: ${u.st.text}`),
  press: (k) => { down(k); setTimeout(() => up(k), 50); },
  click: (id) => uiClickedNext.add(id),
  camera,
};
