// CodeForge Map Maker: 3D level editor. Places library assets, brushes and gameplay entities,
// edits level settings / zones / weapons / enemies, plays the map in place and exports games.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { TransformControls } from 'three/addons/controls/TransformControls.js';
import { buildObject, applyEnvironment, startGame, PERK_INFO } from './engine/cf_runtime.js';

const $ = (id) => document.getElementById(id);
const api = async (url, opts = {}) => {
  const r = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...opts });
  const t = await r.text();
  let d; try { d = t ? JSON.parse(t) : {}; } catch (_) { d = { detail: t }; }
  if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
  return d;
};
let toastT = 0;
function toast(msg, ms = 2600) { const t = $('toast'); t.innerHTML = msg; t.style.display = 'block'; clearTimeout(toastT); toastT = setTimeout(() => (t.style.display = 'none'), ms); }
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const uid = () => 'o' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
const deg = (r) => Math.round(THREE.MathUtils.radToDeg(r) * 10) / 10;
const rad = (d) => THREE.MathUtils.degToRad(+d || 0);
const r3 = (v) => Math.round(v * 1000) / 1000;

// ------------------------------------------------------------------------------------------
let schema = null, catalog = { models: [], textures: [], sounds: [] }, templates = {}, defaultExport = '';
let level = null, levelName = '', dirty = false;
let selectedId = null;
const objMap = new Map();          // id -> THREE root
const undoStack = [], redoStack = [];
let placing = null;                // { make(): object, label }
let ghost = null, ghostToken = 0;
let snap = 0.5, topView = false, litView = false;
let issues = [];

const BRUSH_DEFAULTS = {
  wall: { scale: [4, 3, 0.3], color: '#6b6258', label: 'Wall' },
  floor: { scale: [6, 0.1, 6], color: '#3f3a33', label: 'Floor / platform' },
  box: { scale: [1, 1, 1], color: '#6e6250', label: 'Box / cover' },
  ramp: { scale: [2, 1, 4], color: '#5d5a52', label: 'Ramp' },
  stairs: { scale: [2, 1.6, 3], color: '#5d5a52', label: 'Stairs' },
  cylinder: { scale: [1, 2, 1], color: '#64666b', label: 'Cylinder / tank' },
  pillar: { scale: [0.5, 3, 0.5], color: '#7a7368', label: 'Pillar' },
};
const KIND_ICON = { enemy: '🧟', weapon: '🔫', character: '🧍', vehicle: '🚗', building: '🏠', nature: '🌳', prop: '📦' };

// ------------------------------------------------------------------------------------------
// Viewport
// ------------------------------------------------------------------------------------------
const view = $('view');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.outputColorSpace = THREE.SRGBColorSpace;
view.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.05, 2000);
camera.position.set(18, 22, 26);
const orbit = new OrbitControls(camera, renderer.domElement);
orbit.mouseButtons = { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE };
orbit.enableDamping = true; orbit.dampingFactor = 0.15; orbit.screenSpacePanning = false;
orbit.maxPolarAngle = Math.PI * 0.495;
const tc = new TransformControls(camera, renderer.domElement);
tc.setTranslationSnap(snap); tc.setRotationSnap(rad(15)); tc.setScaleSnap(0.1);
scene.add(tc.getHelper());
const world = new THREE.Group(); scene.add(world);
const envGroup = new THREE.Group(); scene.add(envGroup);
let grid = null;
const editorHemi = new THREE.HemisphereLight(0xdde6ff, 0x4a4a40, 2.2);
const editorSun = new THREE.DirectionalLight(0xffffff, 1.6); editorSun.position.set(30, 50, 20);
editorSun.castShadow = true; editorSun.shadow.mapSize.set(2048, 2048);
Object.assign(editorSun.shadow.camera, { left: -60, right: 60, top: 60, bottom: -60, far: 200 });
const groundPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h, false); camera.aspect = w / Math.max(1, h); camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(view); resize();
(function loop() { requestAnimationFrame(loop); orbit.update(); renderer.render(scene, camera); })();

function refreshEnvironment() {
  envGroup.clear();
  const env = applyEnvironment(scene, level);
  if (env.ground) { envGroup.add(env.ground); }
  if (litView) { envGroup.add(env.hemi, env.sun, env.sun.target); }
  else {
    scene.background = new THREE.Color('#1b2230'); scene.fog = null;
    envGroup.add(editorHemi, editorSun);
  }
  if (grid) scene.remove(grid);
  const gs = Math.max(10, Math.round(level.settings.ground_size || 60));
  grid = new THREE.GridHelper(gs, gs, 0x64748b, 0x334155);
  grid.position.y = 0.012; grid.material.transparent = true; grid.material.opacity = 0.45;
  scene.add(grid);
}

// ------------------------------------------------------------------------------------------
// Level <-> scene
// ------------------------------------------------------------------------------------------
async function addObjectToScene(o) {
  const old = objMap.get(o.id);
  const root = await buildObject(o, level, true);
  if (!level.objects.includes(o)) return;   // deleted while loading
  if (old) world.remove(old);
  world.add(root);
  objMap.set(o.id, root);
  if (selectedId === o.id) tc.attach(root);
  return root;
}
async function rebuildAll() {
  tc.detach();
  world.clear(); objMap.clear();
  refreshEnvironment();
  await Promise.all(level.objects.map((o) => addObjectToScene(o)));
  if (selectedId && !objMap.has(selectedId)) selectedId = null;
  if (selectedId) tc.attach(objMap.get(selectedId));
  renderOutline(); renderRight(); updateStatus();
}
const findObj = (id) => level.objects.find((o) => o.id === id);

function snapshot() { return JSON.stringify(level); }
function pushUndo() { undoStack.push(snapshot()); if (undoStack.length > 120) undoStack.shift(); redoStack.length = 0; }
function markDirty() { dirty = true; $('dirty').style.display = 'inline'; scheduleValidate(); }
async function undo() { if (!undoStack.length) return; redoStack.push(snapshot()); level = JSON.parse(undoStack.pop()); markDirty(); await rebuildAll(); }
async function redo() { if (!redoStack.length) return; undoStack.push(snapshot()); level = JSON.parse(redoStack.pop()); markDirty(); await rebuildAll(); }

let valT = 0;
function scheduleValidate() { clearTimeout(valT); valT = setTimeout(validate, 500); }
async function validate() {
  try { issues = (await api('/api/levels/validate', { method: 'POST', body: JSON.stringify(level) })).issues; } catch (_) { issues = []; }
  updateStatus();
}
function updateStatus() {
  const e = issues.filter((i) => i.level === 'error').length, w = issues.length - e;
  const el = $('issues');
  el.className = e ? 'err' : 'ok';
  el.textContent = e ? `⚠ ${e} error${e > 1 ? 's' : ''}, ${w} warning${w === 1 ? '' : 's'} (click)` : (w ? `✔ playable · ${w} warning${w > 1 ? 's' : ''} (click)` : '✔ ready to play');
  $('count').textContent = level ? `${level.objects.length} objects · ${level.zones.length} zones` : '';
  const o = selectedId && findObj(selectedId);
  $('sel-info').textContent = o ? `Selected: ${labelOf(o)}` : '';
}
function labelOf(o) {
  if (o.type === 'asset') return o.name || 'asset';
  if (o.type === 'brush') return (BRUSH_DEFAULTS[o.shape] || {}).label || o.shape;
  const e = schema.entities[o.type];
  let extra = '';
  if (o.type === 'perk') extra = ` (${(PERK_INFO[o.perk] || {}).label || o.perk})`;
  if (o.type === 'wall_buy') extra = ` (${(level.weapons.find((w) => w.id === o.weapon) || {}).name || o.weapon})`;
  if (o.type === 'door') extra = ` → ${zoneLabel(o.opens_zone)}`;
  return (e ? e.label : o.type) + extra;
}
const zoneLabel = (id) => (level.zones.find((z) => z.id === id) || {}).name || id || '—';
function colorOf(o) {
  if (o.type === 'brush') return o.color;
  if (o.type === 'asset') return '#38bdf8';
  return (schema.entities[o.type] || {}).color || '#999';
}

// ------------------------------------------------------------------------------------------
// Selection, transform
// ------------------------------------------------------------------------------------------
function select(id) {
  selectedId = id;
  const root = id && objMap.get(id);
  if (root) {
    tc.attach(root);
    const o = findObj(id);
    const isEnt = o && o.type !== 'brush' && o.type !== 'asset';
    const rot = tc.getMode() === 'rotate';
    tc.showX = !(rot && (isEnt || o.type === 'brush'));
    tc.showZ = !(rot && (isEnt || o.type === 'brush'));
    tc.showY = true;
  } else tc.detach();
  renderOutline(); renderRight(); updateStatus();
}
function setMode(m) {
  tc.setMode(m);
  document.querySelectorAll('#toolbar [data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  if (selectedId) select(selectedId);
}
tc.addEventListener('dragging-changed', (e) => {
  orbit.enabled = !e.value;
  if (e.value) { pushUndo(); }
  else commitTransform();
});
tc.addEventListener('objectChange', () => { if (selectedId) liveFields(); });
async function commitTransform() {
  const o = findObj(selectedId); const root = objMap.get(selectedId);
  if (!o || !root) return;
  o.pos = root.position.toArray().map(r3);
  o.rot = [r3(root.rotation.x), r3(root.rotation.y), r3(root.rotation.z)];
  const s = root.scale;
  if (Math.abs(s.x - 1) + Math.abs(s.y - 1) + Math.abs(s.z - 1) > 1e-4) {
    if (o.type === 'asset') o.scale = s.toArray().map(r3);
    else {
      if (o.type === 'brush') o.scale = o.scale.map((v, i) => r3(Math.max(0.05, v * [s.x, s.y, s.z][i])));
      else if (o.type === 'door') { o.width = r3(o.width * s.x); o.height = r3(o.height * s.y); o.depth = r3(o.depth * s.z); }
      else if (o.type === 'trap') { o.width = r3(o.width * s.x); o.depth = r3(o.depth * s.z); }
      root.scale.set(1, 1, 1);
      await addObjectToScene(o);
    }
  }
  markDirty(); renderRight();
}
function liveFields() {
  const root = objMap.get(selectedId); if (!root) return;
  const set = (id, v) => { const el = $(id); if (el && document.activeElement !== el) el.value = v; };
  ['x', 'y', 'z'].forEach((a, i) => { set('f-pos-' + i, r3(root.position[a])); set('f-rot-' + i, deg(root.rotation[a])); });
}

// picking and placement
let downPos = null;
renderer.domElement.addEventListener('pointerdown', (e) => { if (e.button === 0) downPos = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (e.button !== 0 || !downPos) return;
  const moved = Math.hypot(e.clientX - downPos[0], e.clientY - downPos[1]); downPos = null;
  if (moved > 5 || tc.dragging) return;
  setPointer(e);
  if (placing) { placeAtPointer(e.shiftKey); return; }
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(world.children, true);
  for (const h of hits) {
    let n = h.object;
    while (n && !n.userData.levelId) n = n.parent;
    if (n && n.visible !== false) { select(n.userData.levelId); return; }
  }
  select(null);
});
renderer.domElement.addEventListener('pointermove', (e) => {
  if (!placing || !ghost) return;
  setPointer(e);
  const p = surfacePoint();
  if (p) positionGhost(p);
});
function setPointer(e) {
  const r = renderer.domElement.getBoundingClientRect();
  pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
}
function surfacePoint() {
  raycaster.setFromCamera(pointer, camera);
  const targets = world.children.filter((c) => c !== ghost);
  const hits = raycaster.intersectObjects(targets, true).filter((h) => h.object.isMesh);
  const ground = new THREE.Vector3();
  const gHit = raycaster.ray.intersectPlane(groundPlane, ground);
  let best = null;
  if (hits.length) {
    const h = hits[0];
    const n = h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld) : new THREE.Vector3(0, 1, 0);
    best = { point: h.point.clone(), normal: n };
  }
  if (gHit && (!best || raycaster.ray.origin.distanceTo(ground) < raycaster.ray.origin.distanceTo(best.point))) best = { point: ground, normal: new THREE.Vector3(0, 1, 0) };
  return best;
}
const WALL_MOUNTED = new Set(['wall_buy', 'power_switch']);
function snapV(v, step) { return step > 0 ? Math.round(v / step) * step : v; }
function positionGhost(hit) {
  const o = ghost.userData.proto;
  const p = hit.point.clone();
  const vertical = Math.abs(hit.normal.y) < 0.5;
  if (WALL_MOUNTED.has(o.type) && vertical) {
    p.addScaledVector(hit.normal, 0.04);
    ghost.rotation.set(0, Math.atan2(hit.normal.x, hit.normal.z), 0);
    p.x = snapV(p.x, snap / 2); p.z = snapV(p.z, snap / 2);
    p.y = o.type === 'wall_buy' ? Math.max(1.2, snapV(p.y, 0.1)) : Math.max(0.9, snapV(p.y, 0.1));
  } else {
    if (vertical) p.addScaledVector(hit.normal, 0.3);
    p.x = snapV(p.x, snap); p.z = snapV(p.z, snap);
    p.y = hit.normal.y > 0.5 ? snapV(p.y, 0.05) : 0;
    if (o.type === 'light') p.y = Math.max(p.y + 2.8, 2.8);
  }
  ghost.position.copy(p);
}
async function startPlacing(make, label) {
  cancelPlacing();
  placing = { make, label };
  $('place-info').textContent = `Placing: ${label} — click to drop, Shift+click to keep placing, Esc to stop`;
  const proto = make();
  const token = ++ghostToken;
  const g = await buildObject(proto, level, true);
  if (token !== ghostToken || !placing) return;
  g.userData.proto = proto; g.userData.levelId = null;
  g.traverse((m) => { if (m.isMesh && m.material) { m.material = m.material.clone(); m.material.transparent = true; m.material.opacity = 0.55; m.material.depthWrite = false; } });
  ghost = g; world.add(g);
  g.position.set(0, -1000, 0);
}
function cancelPlacing() {
  placing = null; ghostToken++;
  if (ghost) { world.remove(ghost); ghost = null; }
  $('place-info').textContent = '';
  document.querySelectorAll('.card.sel,.pal button.on').forEach((c) => c.classList.remove('sel', 'on'));
}
function zoneAt(p) {
  // zone of the floor brush under a point (highest floor at or below it)
  let best = null, bestTop = -Infinity;
  for (const f of level.objects) {
    if (f.type !== 'brush' || f.shape !== 'floor' || !f.zone) continue;
    const ry = f.rot[1] || 0, c = Math.cos(ry), s = Math.sin(ry);
    const dx = p[0] - f.pos[0], dz = p[2] - f.pos[2];
    const lx = dx * c - dz * s, lz = dx * s + dz * c;
    const top = f.pos[1] + f.scale[1];
    if (Math.abs(lx) <= f.scale[0] / 2 && Math.abs(lz) <= f.scale[2] / 2 && top <= p[1] + 0.4 && top > bestTop) { best = f.zone; bestTop = top; }
  }
  return best;
}
async function placeAtPointer(keep) {
  if (!ghost || ghost.position.y < -100) return;
  const o = ghost.userData.proto;
  o.id = uid();
  o.pos = ghost.position.toArray().map(r3);
  o.rot = [0, r3(ghost.rotation.y), 0];
  if (o.zone !== undefined && o.type !== 'door') o.zone = zoneAt(o.pos) || $('place-zone').value || o.zone;
  pushUndo();
  level.objects.push(o);
  markDirty();
  await addObjectToScene(o);
  renderOutline();
  if (keep) {
    const mk = placing.make, lb = placing.label, pos = ghost.position.clone(), rot = ghost.rotation.y;
    await startPlacing(mk, lb);
    if (ghost) { ghost.position.copy(pos); ghost.rotation.y = rot; }
  } else { cancelPlacing(); select(o.id); }
}

// ------------------------------------------------------------------------------------------
// Commands
// ------------------------------------------------------------------------------------------
async function deleteSelected() {
  if (!selectedId) return;
  pushUndo();
  level.objects = level.objects.filter((o) => o.id !== selectedId);
  const r = objMap.get(selectedId); if (r) world.remove(r); objMap.delete(selectedId);
  tc.detach(); selectedId = null; markDirty(); renderOutline(); renderRight(); updateStatus();
}
async function duplicateSelected() {
  const o = findObj(selectedId); if (!o) return;
  pushUndo();
  const c = JSON.parse(JSON.stringify(o)); c.id = uid();
  c.pos = [r3(c.pos[0] + Math.max(snap, 1)), c.pos[1], r3(c.pos[2] + Math.max(snap, 1))];
  level.objects.push(c); markDirty();
  await addObjectToScene(c); select(c.id);
}
function focusSelected() {
  const root = selectedId && objMap.get(selectedId); if (!root) return;
  const b = new THREE.Box3().setFromObject(root); const c = b.getCenter(new THREE.Vector3());
  const sz = Math.max(2, b.getSize(new THREE.Vector3()).length());
  const dir = camera.position.clone().sub(orbit.target).normalize();
  orbit.target.copy(c); camera.position.copy(c).addScaledVector(dir, sz * 1.6);
}
function setTop(on) {
  topView = on; $('btn-top').classList.toggle('on', on);
  if (on) {
    const t = orbit.target; camera.position.set(t.x, Math.max(30, camera.position.distanceTo(t)), t.z + 0.001);
    orbit.enableRotate = false; orbit.screenSpacePanning = true;
    orbit.mouseButtons = { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
  } else {
    orbit.enableRotate = true; orbit.screenSpacePanning = false;
    orbit.mouseButtons = { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE };
    camera.position.add(new THREE.Vector3(10, -5, 14));
  }
}
function setSnap(v) {
  snap = v; tc.setTranslationSnap(v || null);
  $('btn-snap').textContent = v ? `Snap ${v}` : 'Snap off'; $('btn-snap').classList.toggle('on', !!v);
}
async function placeRoom() {
  const w = +$('room-w').value || 10, d = +$('room-d').value || 10, h = +$('room-h').value || 3.4;
  const c = orbit.target.clone(); c.x = snapV(c.x, 1); c.z = snapV(c.z, 1);
  const zone = $('place-zone').value || 'start';
  const mk = (shape, pos, scale, ry = 0) => ({ id: uid(), type: 'brush', shape, pos, rot: [0, ry, 0], scale, color: BRUSH_DEFAULTS[shape].color, texture: '', tiling: 2, solid: true, walkable: shape === 'floor', zone });
  pushUndo();
  const objs = [
    mk('floor', [c.x, -0.08, c.z], [w, 0.1, d]),
    mk('wall', [c.x, 0, c.z - d / 2], [w, h, 0.3]), mk('wall', [c.x, 0, c.z + d / 2], [w, h, 0.3]),
    mk('wall', [c.x - w / 2, 0, c.z], [d, h, 0.3], r3(Math.PI / 2)), mk('wall', [c.x + w / 2, 0, c.z], [d, h, 0.3], r3(Math.PI / 2)),
  ];
  level.objects.push(...objs); markDirty();
  await Promise.all(objs.map(addObjectToScene)); renderOutline();
  toast('Room placed. Cut doorways by resizing a wall, or place Doors and Zombie Windows in the gaps.');
}

// ------------------------------------------------------------------------------------------
// Left panel
// ------------------------------------------------------------------------------------------
document.querySelectorAll('.tabs button').forEach((b) => b.onclick = () => {
  document.querySelectorAll('.tabs button').forEach((x) => x.classList.toggle('act', x === b));
  document.querySelectorAll('.tabpane').forEach((p) => p.classList.toggle('act', p.id === 'tab-' + b.dataset.tab));
});
let kindFilter = 'all';
function renderAssets() {
  const kinds = ['all', ...new Set(catalog.models.map((m) => m.kind))];
  $('asset-kinds').innerHTML = kinds.map((k) => `<button class="${k === kindFilter ? 'on' : ''}" data-k="${k}">${k === 'all' ? 'All' : (KIND_ICON[k] || '') + ' ' + k}</button>`).join('');
  $('asset-kinds').querySelectorAll('button').forEach((b) => b.onclick = () => { kindFilter = b.dataset.k; renderAssets(); });
  const q = $('asset-search').value.toLowerCase();
  const list = catalog.models.filter((m) => (kindFilter === 'all' || m.kind === kindFilter) && (!q || (m.name + ' ' + m.prompt).toLowerCase().includes(q)));
  $('asset-grid').innerHTML = list.slice(0, 300).map((m, i) => `<div class="card" data-i="${catalog.models.indexOf(m)}" title="${esc(m.prompt)}${m.clips.length ? '\nClips: ' + esc(m.clips.join(', ')) : ''}">
    <span class="kd">${KIND_ICON[m.kind] || ''} ${m.kind}${m.animated_glb ? ' · anim' : ''}</span>
    ${m.preview ? `<img loading="lazy" src="${m.preview}">` : `<div class="ph">${KIND_ICON[m.kind] || '📦'}</div>`}
    <div class="nm">${esc(m.name)}</div></div>`).join('') || '<div class="hint">No 3D assets match. Generate one below.</div>';
  $('asset-grid').querySelectorAll('.card').forEach((c) => c.onclick = () => {
    const m = catalog.models[+c.dataset.i];
    document.querySelectorAll('.card.sel').forEach((x) => x.classList.remove('sel')); c.classList.add('sel');
    const solid = !['character', 'enemy', 'weapon'].includes(m.kind);
    startPlacing(() => ({ type: 'asset', asset_id: m.id, name: m.name, glb: m.glb, pos: [0, 0, 0], rot: [0, 0, 0], scale: [1, 1, 1], fit_height: 0, solid, zone: 'start' }), m.name);
  });
  $('src-list').innerHTML = (catalog.sources || []).map((s) => `<div class="row"><span style="flex:1;overflow:hidden;text-overflow:ellipsis" title="${esc(s)}">${esc(s)}</span><button data-s="${esc(s)}">✕</button></div>`).join('') || 'None yet.';
  $('src-list').querySelectorAll('button').forEach((b) => b.onclick = async () => { await api('/api/levels/sources/remove', { method: 'POST', body: JSON.stringify({ folder: b.dataset.s }) }); await loadCatalog(); });
}
$('asset-search').oninput = renderAssets;
function renderPalettes() {
  $('brush-pal').innerHTML = schema.brushes.map((s) => `<button data-s="${s}"><i style="background:${BRUSH_DEFAULTS[s]?.color}"></i>${BRUSH_DEFAULTS[s]?.label || s}</button>`).join('');
  $('brush-pal').querySelectorAll('button').forEach((b) => b.onclick = () => {
    document.querySelectorAll('.pal button.on').forEach((x) => x.classList.remove('on')); b.classList.add('on');
    const s = b.dataset.s, d = BRUSH_DEFAULTS[s];
    startPlacing(() => ({ type: 'brush', shape: s, pos: [0, 0, 0], rot: [0, 0, 0], scale: [...d.scale], color: d.color, texture: '', tiling: 2, solid: true, walkable: ['floor', 'ramp', 'stairs'].includes(s), zone: 'start' }), d.label);
  });
  $('ent-pal').innerHTML = Object.entries(schema.entities).map(([k, e]) => `<button data-k="${k}"><i style="background:${e.color}"></i>${esc(e.label)}</button>`).join('');
  $('ent-pal').querySelectorAll('button').forEach((b) => b.onclick = () => {
    document.querySelectorAll('.pal button.on').forEach((x) => x.classList.remove('on')); b.classList.add('on');
    const k = b.dataset.k;
    startPlacing(() => ({ type: k, pos: [0, 0, 0], rot: [0, 0, 0], scale: [1, 1, 1], ...JSON.parse(JSON.stringify(schema.entities[k].fields)) }), schema.entities[k].label);
  });
}
function renderOutline() {
  const q = ($('outline-search').value || '').toLowerCase();
  const el = $('outline');
  el.innerHTML = level.objects.filter((o) => !q || labelOf(o).toLowerCase().includes(q) || (o.zone || '').includes(q))
    .map((o) => `<div data-id="${o.id}" class="${o.id === selectedId ? 'sel' : ''}"><i style="background:${colorOf(o)}"></i>${esc(labelOf(o))}<span style="color:var(--dim);margin-left:auto;font-size:10px">${esc(zoneLabel(o.zone || ''))}</span></div>`).join('');
  el.querySelectorAll('div[data-id]').forEach((d) => d.onclick = () => { select(d.dataset.id); focusSelected(); });
  renderZoneSelect();
}
$('outline-search').oninput = renderOutline;
function renderZoneSelect() {
  let zs = $('place-zone');
  if (!zs) {
    const wrap = document.createElement('span');
    wrap.innerHTML = 'New objects go in zone <select id="place-zone"></select>';
    $('status').insertBefore(wrap, $('place-info'));
    zs = $('place-zone');
  }
  const cur = zs.value;
  zs.innerHTML = level.zones.map((z) => `<option value="${esc(z.id)}">${esc(z.name)}</option>`).join('');
  if (level.zones.some((z) => z.id === cur)) zs.value = cur;
}

// ------------------------------------------------------------------------------------------
// Right panel: properties
// ------------------------------------------------------------------------------------------
const right = $('right');
function h(tag, attrs = {}, html = '') { const e = document.createElement(tag); Object.assign(e, attrs); if (html) e.innerHTML = html; return e; }
function sec(t) { right.appendChild(h('div', { className: 'sec', textContent: t })); }
function row(label, input, parent = right) { const r = h('div', { className: 'row' }); r.appendChild(h('label', { textContent: label })); r.appendChild(input); parent.appendChild(r); return input; }
function inp(type, value, onchange, extra = {}) {
  const e = h('input', { type, ...extra });
  if (type === 'checkbox') e.checked = !!value; else e.value = value ?? '';
  e.onchange = () => onchange(type === 'checkbox' ? e.checked : type === 'number' ? (+e.value || 0) : e.value);
  return e;
}
function sel(options, value, onchange) {
  const e = h('select');
  e.innerHTML = options.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  e.value = value ?? ''; e.onchange = () => onchange(e.value);
  return e;
}
const modelOptions = (kinds) => [['', '— none (built-in look) —'], ...catalog.models.filter((m) => !kinds || kinds.includes(m.kind) || true).map((m) => [m.animated_glb || m.glb, `${KIND_ICON[m.kind] || ''} ${m.name}${m.animated_glb ? ' (anim)' : ''}`])];
const staticModelOptions = () => [['', '— none (built-in look) —'], ...catalog.models.map((m) => [m.glb, `${KIND_ICON[m.kind] || ''} ${m.name}`])];
const textureOptions = () => [['', '— plain colour —'], ...catalog.textures.map((t) => [t.url, t.name])];
const soundOptions = () => [['', '— none / built-in —'], ...catalog.sounds.map((s) => [s.url, s.name])];
const zoneOptions = (blank) => [...(blank ? [['', '— none —']] : []), ...level.zones.map((z) => [z.id, z.name])];

async function setField(o, key, val, rebuild = true) {
  pushUndo();
  o[key] = val; markDirty();
  if (rebuild) await addObjectToScene(o);
  renderOutline(); updateStatus();
}
function renderRight() {
  right.innerHTML = '';
  const o = selectedId && findObj(selectedId);
  if (!o) return renderLevelPanel();
  const head = h('div', { className: 'row' });
  head.appendChild(h('b', { textContent: labelOf(o), style: 'flex:1;font-size:14px' }));
  const dup = h('button', { textContent: '⧉', title: 'Duplicate' }); dup.onclick = duplicateSelected; head.appendChild(dup);
  const del = h('button', { textContent: '✕', title: 'Delete', className: 'danger' }); del.onclick = deleteSelected; head.appendChild(del);
  right.appendChild(head);
  sec('Transform');
  const tr = (key, i, label, conv, back) => {
    const e = inp('number', conv(o[key][i]), async (v) => {
      pushUndo(); o[key][i] = back(v); markDirty();
      const root = objMap.get(o.id);
      if (key === 'pos') root.position.fromArray(o.pos);
      if (key === 'rot') root.rotation.set(...o.rot);
      if (key === 'scale') { if (o.type === 'asset') root.scale.fromArray(o.scale); else await addObjectToScene(o); }
    }, { step: key === 'rot' ? 15 : 0.1, id: `f-${key}-${i}` });
    return e;
  };
  for (const [key, label, conv, back] of [['pos', 'Position', r3, r3], ['rot', 'Rotation°', deg, rad]]) {
    const v = h('div', { className: 'v3' });
    for (let i = 0; i < 3; i++) v.appendChild(tr(key, i, label, conv, back));
    row(label, v);
  }
  if (o.type === 'brush' || o.type === 'asset') {
    const v = h('div', { className: 'v3' });
    for (let i = 0; i < 3; i++) v.appendChild(tr('scale', i, 'Size', r3, (x) => Math.max(0.02, r3(x))));
    row(o.type === 'brush' ? 'Size W/H/D (m)' : 'Scale', v);
  }
  if (o.type === 'brush') {
    sec('Brush');
    row('Shape', sel(schema.brushes.map((s) => [s, BRUSH_DEFAULTS[s]?.label || s]), o.shape, (v) => setField(o, 'shape', v)));
    row('Colour', inp('color', o.color || '#888888', (v) => setField(o, 'color', v)));
    row('Texture', sel(textureOptions(), o.texture || '', (v) => setField(o, 'texture', v)));
    row('Tile size (m)', inp('number', o.tiling ?? 2, (v) => setField(o, 'tiling', Math.max(0.1, v)), { step: 0.5 }));
    row('Solid', inp('checkbox', o.solid !== false, (v) => setField(o, 'solid', v, false)));
    row('Walkable', inp('checkbox', !!o.walkable, (v) => setField(o, 'walkable', v, false)));
    row('Zone', sel(zoneOptions(), o.zone || 'start', (v) => setField(o, 'zone', v, false)));
  } else if (o.type === 'asset') {
    sec('Library asset');
    right.appendChild(h('div', { className: 'hint', textContent: o.glb }));
    row('Model', sel(staticModelOptions(), o.glb, (v) => { const m = catalog.models.find((x) => x.glb === v); o.name = m ? m.name : o.name; o.asset_id = m ? m.id : o.asset_id; setField(o, 'glb', v); }));
    row('Fit height (m)', inp('number', o.fit_height || 0, (v) => setField(o, 'fit_height', Math.max(0, v)), { step: 0.1, title: '0 = keep the model size' }));
    row('Solid', inp('checkbox', o.solid !== false, (v) => setField(o, 'solid', v, false)));
    row('Zone', sel(zoneOptions(), o.zone || 'start', (v) => setField(o, 'zone', v, false)));
  } else {
    sec('Settings');
    const fields = schema.entities[o.type]?.fields || {};
    for (const [k, def] of Object.entries(fields)) {
      const val = o[k] ?? def;
      let el;
      if (k === 'zone') el = sel(zoneOptions(), val, (v) => setField(o, k, v));
      else if (k === 'opens_zone') el = sel(zoneOptions(true), val, (v) => setField(o, k, v));
      else if (k === 'weapon') el = sel(level.weapons.map((w) => [w.id, w.name]), val, (v) => { const w = level.weapons.find((x) => x.id === v); if (w && w.cost) o.cost = w.cost; setField(o, k, v); });
      else if (k === 'perk') el = sel(Object.entries(schema.perks).map(([pk, p]) => [pk, `${p.label} — ${p.desc}`]), val, (v) => setField(o, k, v));
      else if (k === 'asset_glb') el = sel(staticModelOptions(), val, (v) => setField(o, k, v));
      else if (k === 'audio') el = sel(soundOptions(), val, (v) => setField(o, k, v));
      else if (k === 'color') el = inp('color', val, (v) => setField(o, k, v));
      else if (typeof def === 'boolean') el = inp('checkbox', val, (v) => setField(o, k, v));
      else if (typeof def === 'number') el = inp('number', val, (v) => setField(o, k, v), { step: def >= 100 ? 50 : 0.1 });
      else el = inp('text', val, (v) => setField(o, k, v));
      row(k.replace(/_/g, ' '), el);
    }
    const tips = {
      zombie_spawner: 'Place it in a gap in an outer wall. Zombies appear at the red cone (outside), tear the boards, then climb in. Only spawns while its zone is open.',
      door: 'Put it in a doorway. Buying it opens the chosen zone, so that zone\'s windows start spawning. Resize with the Size tool.',
      wall_buy: 'Mount it on a wall. Buying again refills ammo for half price.',
      perk: 'Perks marked "requires power" work after the Power Switch is used.',
      mystery_box: 'Gives a random weapon marked "box" in the weapon table.',
      trap: 'Kills every zombie on the pad while active. Needs power if ticked.',
      exit: 'Buying it wins the game: an escape or final objective.',
    };
    if (tips[o.type]) right.appendChild(h('div', { className: 'hint', style: 'margin-top:8px', textContent: tips[o.type] }));
  }
}

function renderLevelPanel() {
  const L = level, S = L.settings, R = S.rules;
  const setL = (obj, key, rebuildEnv = false, rebuildObjs = false) => async (v) => { pushUndo(); obj[key] = v; markDirty(); if (rebuildEnv) refreshEnvironment(); if (rebuildObjs) await rebuildAll(); };
  right.appendChild(h('b', { textContent: 'Level settings', style: 'font-size:14px' }));
  right.appendChild(h('div', { className: 'hint', textContent: 'Nothing selected — these settings apply to the whole map.' }));
  sec('General');
  row('Description', inp('text', L.description, setL(L, 'description')));
  row('Mode', sel([['zombies', 'Zombies (rounds, points, buying)'], ['explore', 'Walkaround (no enemies)']], L.mode, setL(L, 'mode')));
  sec('Sky, fog and light');
  row('Sky top', inp('color', S.sky_top, setL(S, 'sky_top', true)));
  row('Sky horizon', inp('color', S.sky_bottom, setL(S, 'sky_bottom', true)));
  row('Fog colour', inp('color', S.fog_color, setL(S, 'fog_color', true)));
  row('Fog density', inp('number', S.fog_density, setL(S, 'fog_density', true), { step: 0.005, min: 0 }));
  row('Ambient', inp('number', S.ambient, setL(S, 'ambient', true), { step: 0.05, min: 0 }));
  row('Sun colour', inp('color', S.sun_color, setL(S, 'sun_color', true)));
  row('Sun strength', inp('number', S.sun_intensity, setL(S, 'sun_intensity', true), { step: 0.1, min: 0 }));
  row('Sun height °', inp('number', S.sun_elevation, setL(S, 'sun_elevation', true), { step: 5 }));
  row('Sun direction °', inp('number', S.sun_azimuth, setL(S, 'sun_azimuth', true), { step: 15 }));
  const presets = h('div', { className: 'chips' });
  const PRE = {
    'Night': { sky_top: '#0b1020', sky_bottom: '#2a2f3a', fog_color: '#1a1f2a', fog_density: 0.025, ambient: 0.35, sun_color: '#9fb4ff', sun_intensity: 0.6 },
    'Foggy dusk': { sky_top: '#2b2238', sky_bottom: '#a0705a', fog_color: '#6b5a55', fog_density: 0.045, ambient: 0.45, sun_color: '#ffb98a', sun_intensity: 0.9, sun_elevation: 12 },
    'Overcast day': { sky_top: '#7d8a99', sky_bottom: '#c3c9cf', fog_color: '#aab2ba', fog_density: 0.012, ambient: 0.7, sun_color: '#ffffff', sun_intensity: 1.0, sun_elevation: 50 },
    'Sunny': { sky_top: '#3f78d1', sky_bottom: '#cfe0f5', fog_color: '#b8c8dc', fog_density: 0.006, ambient: 0.6, sun_color: '#fff4e0', sun_intensity: 1.8, sun_elevation: 55 },
    'Blood moon': { sky_top: '#12030a', sky_bottom: '#5a1010', fog_color: '#2a0808', fog_density: 0.03, ambient: 0.3, sun_color: '#ff5a4a', sun_intensity: 0.8, sun_elevation: 25 },
  };
  for (const [n, p] of Object.entries(PRE)) { const b = h('button', { textContent: n }); b.onclick = () => { pushUndo(); Object.assign(S, p); markDirty(); refreshEnvironment(); renderRight(); }; presets.appendChild(b); }
  right.appendChild(presets);
  row('Preview lighting', inp('checkbox', litView, (v) => { litView = v; $('btn-lit').classList.toggle('on', v); refreshEnvironment(); }));
  sec('Ground');
  row('Ground size (m)', inp('number', S.ground_size, setL(S, 'ground_size', true), { step: 10, min: 0, title: '0 = no ground (use floor brushes)' }));
  row('Ground colour', inp('color', S.ground_color, setL(S, 'ground_color', true)));
  row('Ground texture', sel(textureOptions(), S.ground_texture, setL(S, 'ground_texture', true)));
  row('Texture repeats', inp('number', S.ground_tiling, setL(S, 'ground_tiling', true), { step: 1 }));
  sec('Sound');
  S.sounds = S.sounds || {};
  row('Music (loop)', sel(soundOptions(), S.music, setL(S, 'music')));
  row('Gunshot', sel(soundOptions(), S.sounds.gunshot || '', setL(S.sounds, 'gunshot')));
  row('Zombie groan', sel(soundOptions(), S.sounds.zombie || '', setL(S.sounds, 'zombie')));
  if (L.mode === 'zombies') {
    sec('Round rules');
    const RL = [['start_points', 'Start points', 50], ['kill_points', 'Kill points', 10], ['headshot_points', 'Headshot kill', 10], ['hit_points', 'Points per hit', 5],
      ['zombies_base', 'Zombies round 1', 1], ['zombies_per_round', 'Extra per round', 1], ['max_alive', 'Max alive', 1],
      ['zombie_health_base', 'Health round 1', 10], ['zombie_health_per_round', 'Health per round', 10], ['zombie_speed', 'Walk speed', 0.1],
      ['run_speed', 'Run speed', 0.1], ['run_from_round', 'Runners from round', 1], ['player_health', 'Player health', 10],
      ['round_break', 'Break between (s)', 1], ['drop_chance', 'Power-up chance', 0.01], ['max_rounds', 'Win after round (0=never)', 1]];
    for (const [k, l, st] of RL) row(l, inp('number', R[k], setL(R, k), { step: st }));
    row('Start weapon', sel(L.weapons.map((w) => [w.id, w.name]), R.start_weapon, setL(R, 'start_weapon')));
  }
  sec('Zones');
  right.appendChild(h('div', { className: 'hint', textContent: 'Areas of the map. A zone opens at the start or when a door that opens it is bought.' }));
  const zt = h('table', { className: 't' });
  L.zones.forEach((z, i) => {
    const tr = h('tr');
    const td1 = h('td'); td1.appendChild(inp('text', z.name, (v) => { pushUndo(); z.name = v; markDirty(); renderOutline(); })); tr.appendChild(td1);
    const td2 = h('td', { title: 'Open at start' }); td2.appendChild(inp('checkbox', z.active_at_start, (v) => { pushUndo(); z.active_at_start = v; markDirty(); })); tr.appendChild(td2);
    const td3 = h('td'); const del = h('button', { textContent: '✕', title: 'Delete zone' });
    del.onclick = () => {
      if (L.zones.length <= 1) return toast('A level needs at least one zone');
      pushUndo(); L.zones.splice(i, 1);
      const fallback = L.zones[0].id;
      let moved = 0;
      for (const o of L.objects) {
        if (o.zone === z.id) { o.zone = fallback; moved++; }
        if (o.type === 'door' && o.opens_zone === z.id) { o.opens_zone = fallback; moved++; }
      }
      if (moved) toast(`${moved} object(s) moved to "${esc(L.zones[0].name)}"`);
      markDirty(); renderRight(); renderOutline();
    };
    td3.appendChild(del); tr.appendChild(td3); zt.appendChild(tr);
  });
  right.appendChild(zt);
  const addZ = h('button', { textContent: '＋ Add zone' });
  addZ.onclick = () => { pushUndo(); let n = L.zones.length; while (L.zones.some((z) => z.id === 'zone' + n)) n++; L.zones.push({ id: 'zone' + n, name: 'Zone ' + n, active_at_start: false }); markDirty(); renderRight(); renderOutline(); };
  right.appendChild(addZ);
  if (L.mode === 'zombies') {
    sec('Weapons');
    right.appendChild(h('div', { className: 'hint', textContent: 'Pick a model from your library for each gun. "box" = can come out of the Mystery Crate.' }));
    for (const w of L.weapons) {
      const box = h('div', { style: 'border:1px solid var(--line);border-radius:6px;padding:6px;margin:6px 0' });
      const top = h('div', { className: 'row' });
      top.appendChild(inp('text', w.name, (v) => { pushUndo(); w.name = v; markDirty(); }, { style: 'flex:1;font-weight:700' }));
      const del = h('button', { textContent: '✕' }); del.onclick = () => {
        if (L.weapons.length <= 1) return toast('A zombies level needs at least one weapon');
        pushUndo(); L.weapons.splice(L.weapons.indexOf(w), 1);
        const fb = L.weapons[0].id;
        if (R.start_weapon === w.id) R.start_weapon = fb;
        for (const o of L.objects) if (o.type === 'wall_buy' && o.weapon === w.id) o.weapon = fb;
        markDirty(); renderRight(); renderOutline();
      }; top.appendChild(del);
      box.appendChild(top);
      row('Model', sel(modelOptions(['weapon']), w.model_glb || '', (v) => { pushUndo(); w.model_glb = v; markDirty(); }), box);
      const g = h('div', { className: 'grid2' });
      for (const [k, l, st] of [['damage', 'Damage', 5], ['rate', 'Shots/s', 0.5], ['mag', 'Magazine', 1], ['reserve', 'Reserve', 10], ['reload', 'Reload s', 0.1], ['pellets', 'Pellets', 1], ['spread', 'Spread', 0.005], ['cost', 'Wall price', 50]]) {
        const c = h('div', { className: 'row', style: 'margin:0' }); c.appendChild(h('label', { textContent: l, style: 'width:62px' }));
        c.appendChild(inp('number', w[k], (v) => { pushUndo(); w[k] = v; markDirty(); }, { step: st })); g.appendChild(c);
      }
      box.appendChild(g);
      const flags = h('div', { className: 'row' });
      flags.appendChild(h('label', { textContent: 'Auto / box', style: 'width:110px' }));
      flags.appendChild(inp('checkbox', w.auto, (v) => { pushUndo(); w.auto = v; markDirty(); }, { title: 'Full auto' }));
      flags.appendChild(inp('checkbox', w.in_box, (v) => { pushUndo(); w.in_box = v; markDirty(); }, { title: 'In the Mystery Crate' }));
      box.appendChild(flags);
      right.appendChild(box);
    }
    const addW = h('button', { textContent: '＋ Add weapon' });
    addW.onclick = () => { pushUndo(); let n = 1; while (L.weapons.some((w) => w.id === 'gun' + n)) n++; L.weapons.push({ id: 'gun' + n, name: 'New gun ' + n, damage: 50, rate: 6, mag: 20, reserve: 120, reload: 2, spread: 0.02, pellets: 1, auto: true, cost: 1200, in_box: true, model_glb: '' }); markDirty(); renderRight(); };
    right.appendChild(addW);
    sec('Enemy types');
    right.appendChild(h('div', { className: 'hint', textContent: 'Use an animated model (walk / attack / death clips) for the best result.' }));
    for (const en of L.enemies) {
      const box = h('div', { style: 'border:1px solid var(--line);border-radius:6px;padding:6px;margin:6px 0' });
      const top = h('div', { className: 'row' });
      top.appendChild(inp('text', en.name, (v) => { pushUndo(); en.name = v; markDirty(); }, { style: 'flex:1;font-weight:700' }));
      const del = h('button', { textContent: '✕' }); del.onclick = () => { if (L.enemies.length <= 1) return toast('A level needs at least one enemy type'); pushUndo(); L.enemies.splice(L.enemies.indexOf(en), 1); markDirty(); renderRight(); }; top.appendChild(del);
      box.appendChild(top);
      row('Model', sel(modelOptions(['enemy', 'character']), en.model_glb || '', (v) => { pushUndo(); en.model_glb = v; markDirty(); }), box);
      const g = h('div', { className: 'grid2' });
      for (const [k, l, st] of [['health_mult', 'Health ×', 0.1], ['speed_mult', 'Speed ×', 0.1], ['damage', 'Hit dmg', 5], ['from_round', 'From rnd', 1], ['weight', 'Weight', 1], ['scale', 'Size ×', 0.1]]) {
        const c = h('div', { className: 'row', style: 'margin:0' }); c.appendChild(h('label', { textContent: l, style: 'width:62px' }));
        c.appendChild(inp('number', en[k], (v) => { pushUndo(); en[k] = v; markDirty(); }, { step: st })); g.appendChild(c);
      }
      box.appendChild(g);
      row('Colour (no model)', inp('color', en.color || '#6b7f5a', (v) => { pushUndo(); en.color = v; markDirty(); }), box);
      right.appendChild(box);
    }
    const addE = h('button', { textContent: '＋ Add enemy type' });
    addE.onclick = () => { pushUndo(); let n = 1; while (L.enemies.some((e) => e.id === 'enemy' + n)) n++; L.enemies.push({ id: 'enemy' + n, name: 'Enemy ' + n, model_glb: '', health_mult: 1, speed_mult: 1.3, damage: 25, from_round: 3, weight: 4, scale: 0.9, color: '#5a6f7f' }); markDirty(); renderRight(); };
    right.appendChild(addE);
  }
}

// ------------------------------------------------------------------------------------------
// Files: load / save / new / export
// ------------------------------------------------------------------------------------------
async function refreshLevelList(selectName) {
  const d = await api('/api/levels');
  templates = d.templates; defaultExport = d.default_export || '';
  const s = $('level-select');
  s.innerHTML = d.levels.map((l) => `<option value="${esc(l.name)}">${esc(l.name)} (${l.objects})</option>`).join('');
  if (selectName) s.value = selectName;
  return d.levels;
}
async function openLevel(name) {
  const lv = await api('/api/levels/' + encodeURIComponent(name));
  level = lv; levelName = lv.name; dirty = false; $('dirty').style.display = 'none';
  undoStack.length = 0; redoStack.length = 0; selectedId = null;
  history.replaceState(null, '', '/levels?level=' + encodeURIComponent(levelName));
  document.title = `${levelName} — CodeForge Map Maker`;
  $('level-select').value = levelName;
  await rebuildAll();
  frameAll();
  validate();
}
function frameAll() {
  const b = new THREE.Box3();
  level.objects.forEach((o) => b.expandByPoint(new THREE.Vector3().fromArray(o.pos)));
  if (b.isEmpty()) b.set(new THREE.Vector3(-10, 0, -10), new THREE.Vector3(10, 0, 10));
  const c = b.getCenter(new THREE.Vector3()), sz = Math.max(16, b.getSize(new THREE.Vector3()).length());
  orbit.target.copy(c); camera.position.set(c.x + sz * 0.45, sz * 0.75, c.z + sz * 0.7);
}
async function save() {
  if (!level) return;
  const r = await api('/api/levels/' + encodeURIComponent(levelName), { method: 'PUT', body: JSON.stringify(level) });
  dirty = false; $('dirty').style.display = 'none';
  issues = r.issues; updateStatus();
  const e = r.issues.filter((i) => i.level === 'error').length;
  toast(`Saved <b>${esc(r.name)}</b> (${r.objects} objects)${e ? ` — ${e} problem${e > 1 ? 's' : ''} to fix before it plays well` : ''}`);
  await refreshLevelList(levelName);
}
function confirmDiscard() { return !dirty || confirm('You have unsaved changes. Discard them?'); }
$('level-select').onchange = async (e) => { if (!confirmDiscard()) { e.target.value = levelName; return; } await openLevel(e.target.value); };
$('btn-save').onclick = () => save().catch((e) => toast('Save failed: ' + esc(e.message)));
$('btn-saveas').onclick = async () => {
  const n = prompt('Save a copy as:', levelName + '_copy'); if (!n) return;
  const r = await api('/api/levels/' + encodeURIComponent(n), { method: 'PUT', body: JSON.stringify({ ...level, name: n }) }).catch((e) => toast(esc(e.message)));
  if (r) { await refreshLevelList(r.name); dirty = false; await openLevel(r.name); toast('Saved as ' + esc(r.name)); }
};
$('btn-delete').onclick = async () => {
  if (!confirm(`Delete "${levelName}"? It is moved to levels/_deleted, so it can be recovered.`)) return;
  await api('/api/levels/' + encodeURIComponent(levelName), { method: 'DELETE' });
  dirty = false;
  const list = await refreshLevelList();
  if (list.length) await openLevel(list[0].name); else showNew();
};
let tplChoice = 'starter';
function showNew() {
  const el = $('tpl-list');
  el.innerHTML = Object.entries(templates).map(([k, t]) => `<div class="card ${k === tplChoice ? 'sel' : ''}" data-k="${k}"><b>${esc(t.label)}</b><span class="hint">${esc(t.desc)}</span></div>`).join('');
  el.querySelectorAll('.card').forEach((c) => c.onclick = () => { tplChoice = c.dataset.k; showNew(); });
  $('auto-opts').style.display = ['auto', 'arena'].includes(tplChoice) ? 'block' : 'none';
  $('new-rooms').parentElement.style.display = tplChoice === 'auto' ? 'flex' : 'none';
  $('m-new').style.display = 'flex';
}
$('btn-new').onclick = () => { if (confirmDiscard()) showNew(); };
$('btn-new-go').onclick = async () => {
  try {
    const r = await api('/api/levels/new', { method: 'POST', body: JSON.stringify({ name: $('new-name').value, template: tplChoice, theme: $('new-theme').value, rooms: +$('new-rooms').value || 4 }) });
    $('m-new').style.display = 'none'; dirty = false;
    await refreshLevelList(r.name); await openLevel(r.name);
    toast(`Created <b>${esc(r.name)}</b>. Press ▶ Play to try it.`);
  } catch (e) { toast('Could not create: ' + esc(e.message)); }
};
const expKind = () => (document.querySelector('input[name="exp-kind"]:checked') || {}).value || 'standalone';
function expKindChanged() {
  const k = expKind();
  $('exp-hint-standalone').style.display = k === 'map' ? 'none' : '';
  $('exp-hint-map').style.display = k === 'map' ? '' : 'none';
  $('exp-dest-label').textContent = k === 'map' ? 'Game folder' : 'Destination';
  $('exp-dest').value = localStorage.getItem(k === 'map' ? 'cf_export_game' : 'cf_export_dest') || (k === 'map' ? '' : defaultExport);
}
document.querySelectorAll('input[name="exp-kind"]').forEach((r) => r.onchange = expKindChanged);
$('btn-export').onclick = () => {
  expKindChanged();
  $('exp-result').innerHTML = ''; $('m-export').style.display = 'flex';
};
$('btn-exp-go').onclick = async () => {
  const dest = $('exp-dest').value.trim(); if (!dest) return;
  const kind = expKind();
  localStorage.setItem(kind === 'map' ? 'cf_export_game' : 'cf_export_dest', dest);
  $('exp-result').textContent = 'Saving and exporting…';
  try {
    await save();
    const r = await api(`/api/levels/${encodeURIComponent(levelName)}/export`, { method: 'POST', body: JSON.stringify({ dest_folder: dest, kind }) });
    if (kind === 'map') {
      $('exp-result').innerHTML = `✔ Map added to your game: <b>${esc(r.folder)}</b><br>${r.copied} asset files copied. Load it with <code>loadCodeForgeMap('${esc(r.map_url)}', { scene })</code> (see codeforge/README.md).` +
        (r.missing.length ? `<br><span style="color:var(--bad)">Missing files (not copied): ${r.missing.map(esc).join(', ')}</span>` : '') +
        (r.errors.length ? `<br><span style="color:var(--acc)">Map problems: ${r.errors.map((i) => esc(i.message)).join(' · ')}</span>` : '');
      return;
    }
    $('exp-result').innerHTML = `✔ Exported to <b>${esc(r.folder)}</b><br>${r.copied} asset files copied.` +
      (r.missing.length ? `<br><span style="color:var(--bad)">Missing files (not copied): ${r.missing.map(esc).join(', ')}</span>` : '') +
      (r.errors.length ? `<br><span style="color:var(--acc)">Map problems: ${r.errors.map((i) => esc(i.message)).join(' · ')}</span>` : '') +
      `<br>Run <b>PLAY.bat</b> in that folder to play.`;
  } catch (e) { $('exp-result').textContent = 'Export failed: ' + e.message; }
};
// Phase 7: convert this map into a native Bevy scene + Luau survival gameplay script.
$('btn-native').onclick = async () => {
  if (!level) return;
  if (dirty) { try { await save(); } catch (e) { toast('Save failed: ' + esc(e.message)); return; } }
  const btn = $('btn-native');
  btn.disabled = true;
  toast('Converting to the native 3D engine…', 30000);
  try {
    const r = await api(`/api/levels/${encodeURIComponent(levelName)}/to-native`, { method: 'POST', body: JSON.stringify({}) });
    let html = `🚀 <b>${esc(r.scene_file)}</b> written to the engine workspace — ${r.entity_count} entities` +
      (r.script_file ? ` + <b>${esc(r.script_file)}</b> survival gameplay.` : '.');
    if (r.copied_assets.length) html += `<br>${r.copied_assets.length} library file(s) copied into the workspace assets/ folder.`;
    if (r.missing_assets.length) html += `<br><span style="color:var(--bad)">Missing library files: ${r.missing_assets.map(esc).join(', ')}</span>`;
    if (r.warnings.length) html += `<br><span style="color:var(--acc)">Map problems: ${r.warnings.slice(0, 4).map(esc).join(' · ')}${r.warnings.length > 4 ? ` (+${r.warnings.length - 4} more)` : ''}</span>`;
    html += `<br>Open it in the 3D Scene Editor, or run <code>codeforge_engine --scene scenes/${esc(r.scene_file)}</code>.`;
    toast(html, 12000);
  } catch (e) { toast('Native conversion failed: ' + esc(e.message), 6000); }
  finally { btn.disabled = false; }
};
$('issues').onclick = () => {
  $('issue-list').innerHTML = issues.length ? issues.map((i, n) => `<div class="issue ${i.level}" data-n="${n}">${i.level === 'error' ? '⛔' : '⚠'} ${esc(i.message)}</div>`).join('') : '<div class="hint">No problems found. ▶ Play it!</div>';
  $('issue-list').querySelectorAll('.issue').forEach((d) => d.onclick = () => { const it = issues[+d.dataset.n]; if (it.object) { $('m-issues').style.display = 'none'; select(it.object); focusSelected(); } });
  $('m-issues').style.display = 'flex';
};
$('btn-help').onclick = () => ($('m-help').style.display = 'flex');

// play in place
let game = null;
async function play() {
  if (!level) return;
  cancelPlacing();
  const holder = $('play'); holder.style.display = 'block'; holder.innerHTML = '';
  try {
    game = await startGame(holder, level, {
      onExit: () => { holder.style.display = 'none'; holder.innerHTML = ''; game = null; },
      onRestart: (g) => { game = g; window.__cfGame = g; },
    });
    window.__cfGame = game;
  } catch (e) {
    console.error(e); holder.style.display = 'none'; toast('Could not start the game: ' + esc(e.message), 6000);
  }
}
$('btn-play').onclick = play;

// generation and asset folders
$('btn-gen').onclick = async () => {
  const prompt = $('gen-prompt').value.trim(); const st = $('gen-status');
  if (!prompt) { st.textContent = 'Describe the model first, e.g. "rusty oil barrel".'; $('gen-prompt').focus(); return; }
  $('btn-gen').disabled = true;
  st.textContent = 'Generating with your AI… (the Studio keeps working; this can take a few minutes)';
  try {
    const r = await api('/api/generate', { method: 'POST', body: JSON.stringify({ prompt, mode: 'model_3d', engine: 'tiel', ps2_retro: true }) });
    st.textContent = `Done: ${r.id} (${r.engine || ''}). It is now in your asset list.`;
    await loadCatalog();
    $('asset-search').value = ''; kindFilter = 'all'; renderAssets();
  } catch (e) { st.textContent = 'Generation failed: ' + e.message; }
  $('btn-gen').disabled = false;
};
$('btn-src-add').onclick = async () => {
  const f = $('src-folder').value.trim(); if (!f) return;
  try { await api('/api/levels/sources', { method: 'POST', body: JSON.stringify({ folder: f }) }); $('src-folder').value = ''; await loadCatalog(); toast('Folder added'); }
  catch (e) { toast(esc(e.message)); }
};
async function loadCatalog() { catalog = await api('/api/levels/catalog'); renderAssets(); }

// toolbar + keys
document.querySelectorAll('#toolbar [data-mode]').forEach((b) => b.onclick = () => setMode(b.dataset.mode));
$('btn-snap').onclick = () => setSnap(snap === 0.5 ? 1 : snap === 1 ? 0.25 : snap === 0.25 ? 0 : 0.5);
$('btn-top').onclick = () => setTop(!topView);
$('btn-lit').onclick = () => { litView = !litView; $('btn-lit').classList.toggle('on', litView); refreshEnvironment(); if (!selectedId) renderRight(); };
$('btn-dup').onclick = duplicateSelected;
$('btn-del').onclick = deleteSelected;
$('btn-room').onclick = placeRoom;
document.addEventListener('keydown', (e) => {
  if (game) return;
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName);
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save().catch((err) => toast('Save failed: ' + esc(err.message))); return; }
  if (e.key === 'F5') { e.preventDefault(); play(); return; }
  if (typing) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') { e.preventDefault(); redo(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd') { e.preventDefault(); duplicateSelected(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase();
  if (k === 'w') setMode('translate'); else if (k === 'e') setMode('rotate'); else if (k === 'r') setMode('scale');
  else if (k === 'delete' || k === 'backspace') deleteSelected();
  else if (k === 'f') focusSelected();
  else if (k === 't') setTop(!topView);
  else if (k === 'g') $('btn-snap').click();
  else if (k === 'escape') { if (placing) cancelPlacing(); else select(null); }
  else if (k === 'q' && placing && ghost) ghost.rotation.y += Math.PI / 12;
});
window.addEventListener('beforeunload', (e) => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });

// ------------------------------------------------------------------------------------------
(async function init() {
  try {
    schema = await api('/api/levels/schema');
    renderPalettes();
    loadCatalog().catch((e) => toast('Could not load assets: ' + esc(e.message)));
    const list = await refreshLevelList();
    const want = new URLSearchParams(location.search).get('level');
    if (want && list.some((l) => l.name === want)) await openLevel(want);
    else if (list.length) await openLevel(list[0].name);
    else { tplChoice = 'starter'; $('new-name').value = 'my_first_map'; showNew(); level = { objects: [], zones: [{ id: 'start', name: 'Start' }], weapons: [], enemies: [], settings: schema.settings }; refreshEnvironment(); }
  } catch (e) { toast('Map Maker failed to start: ' + esc(e.message), 10000); console.error(e); }
})();

// ------------------------------------------------------------------------------------------
// Copilot: the user's local AI answers questions and builds/edits the map through map actions
// ------------------------------------------------------------------------------------------
const copHistory = [];
let copBusy = false;
const COP_CHIPS = [
  'Build me a 4-room zombies map from my assets',
  'Check this map for problems and fix them',
  'Add more detail: props, lights and cover',
  'How do I add a buyable door?',
];
function copAdd(role, text, acts) {
  const d = document.createElement('div');
  d.className = 'cop-msg ' + role;
  d.textContent = text;
  if (acts && acts.length) {
    const a = document.createElement('div'); a.className = 'cop-acts';
    for (const r of acts) {
      const line = document.createElement('div');
      if (!r.ok) line.className = 'bad';
      line.textContent = (r.ok ? '✔ ' : '✖ ') + r.summary;
      a.appendChild(line);
    }
    d.appendChild(a);
  }
  $('cop-log').appendChild(d);
  $('cop-log').scrollTop = $('cop-log').scrollHeight;
}
async function copPoll(t0) {
  while (copBusy) {
    try {
      const s = await api('/api/ai/slot');
      const secs = Math.round((Date.now() - t0) / 1000);
      const stage = (s.copilot && s.copilot.detail) || 'Waiting for your AI...';
      const tok = s.decoded_tokens ? ` · ${s.decoded_tokens} tokens written` : '';
      if (copBusy) $('cop-status').textContent = `${stage} (${secs}s${tok})`;
    } catch (_) { /* status is best effort */ }
    await new Promise((r) => setTimeout(r, 1500));
  }
}
async function copSend(text) {
  text = (text ?? $('cop-input').value).trim();
  if (!text || copBusy) return;
  if (!level) return toast('Open or create a map first.');
  copBusy = true; $('cop-send').disabled = true; $('cop-input').value = '';
  copAdd('user', text);
  copHistory.push({ role: 'user', content: text });
  const t0 = Date.now();
  copPoll(t0);
  try {
    if (dirty) await save();
    const r = await api('/api/levels/copilot', { method: 'POST', body: JSON.stringify({ level: levelName, messages: copHistory.slice(-10) }) });
    copHistory.push({ role: 'assistant', content: r.reply + (r.actions && r.actions.length ? '\n[results] ' + r.actions.map((a) => (a.ok ? 'OK ' : 'FAILED ') + a.summary).join(' | ') : '') });
    copAdd('ai', r.reply, r.actions);
    if (r.changed) {
      const before = snapshot();
      if (r.level !== levelName) {
        await refreshLevelList(r.level);
        await openLevel(r.level);
      } else {
        const lv = await api('/api/levels/' + encodeURIComponent(r.level));
        undoStack.push(before); if (undoStack.length > 120) undoStack.shift(); redoStack.length = 0;
        level = lv; dirty = false; $('dirty').style.display = 'none';
        await rebuildAll();
        validate();
        await refreshLevelList(levelName);
      }
      const errs = (r.issues || []).filter((i) => i.level === 'error').length;
      $('cop-status').textContent = `Map updated and saved${errs ? ` — ${errs} problem(s) left (see the status bar)` : ''}. Ctrl+Z undoes it.`;
    } else {
      $('cop-status').textContent = `Answered in ${Math.round((Date.now() - t0) / 1000)}s.`;
    }
  } catch (e) {
    copAdd('err', 'The AI request failed: ' + e.message);
    $('cop-status').textContent = '';
  } finally {
    copBusy = false; $('cop-send').disabled = false;
  }
}
$('cop-chips').innerHTML = COP_CHIPS.map((c) => `<button class="chip">${esc(c)}</button>`).join('');
$('cop-chips').querySelectorAll('button').forEach((b) => b.onclick = () => copSend(b.textContent));
$('cop-send').onclick = () => copSend();
$('cop-input').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); copSend(); } });
$('cop-clear').onclick = () => { copHistory.length = 0; $('cop-log').innerHTML = ''; $('cop-status').textContent = ''; };
window.__cfCopilot = { send: copSend, history: copHistory };

window.__cfEditor = { get level() { return level; }, select, save, play, openLevel, startPlacing, placeAtPointer, objMap, undo };
