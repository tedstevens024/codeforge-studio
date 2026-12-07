// CodeForge Engine — Full-Screen Fyrox-Style 3D Scene Editor (Three.js 0.170 + TransformControls + GLTFLoader)
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { TransformControls } from 'three/addons/controls/TransformControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const $ = (id) => document.getElementById(id);

// ---------- State ----------
let sceneFile = 'default_scene.json';
let sceneData = null;
let selectedIdx = -1;
let undoStack = [];
let redoStack = [];
let showColliders = true;
let wireframeMode = false;
let showNav = true;
let gizmoSpace = 'world';
let snapStep = 0.5;
let sceneObjects = new Map(); // index -> THREE.Object3D
let colliderGroup = new THREE.Group();
let navGroup = new THREE.Group();
let terrainGroup = new THREE.Group();
let terrainBrush = null; // null | 'raise' | 'lower' | 'smooth'
const gltfLoader = new GLTFLoader();

function setStatus(msg, ok = true) {
  const el = $('ed-status');
  if (!el) return;
  el.textContent = msg;
  el.style.color = ok ? '#4ade80' : '#f87171';
}

function rgbaToHex(c) {
  if (!Array.isArray(c)) return '#cccccc';
  const h = (v) => Math.max(0, Math.min(255, Math.round((v || 0) * 255))).toString(16).padStart(2, '0');
  return `#${h(c[0])}${h(c[1])}${h(c[2])}`;
}
function hexToRgba(hex, a = 1) {
  const s = (hex || '#cccccc').replace('#', '');
  return [parseInt(s.slice(0, 2), 16) / 255, parseInt(s.slice(2, 4), 16) / 255, parseInt(s.slice(4, 6), 16) / 255, a];
}

// ---------- Three.js 3D Viewport ----------
const canvas = $('vp-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;

const threeScene = new THREE.Scene();
threeScene.background = new THREE.Color(0x0b101d);

const camera = new THREE.PerspectiveCamera(58, 1, 0.1, 600);
camera.position.set(10, 8, 14);

const orbit = new OrbitControls(camera, canvas);
orbit.enableDamping = true;
orbit.dampingFactor = 0.08;

const tControls = new TransformControls(camera, canvas);
tControls.setTranslationSnap(snapStep);
tControls.addEventListener('dragging-changed', (ev) => {
  orbit.enabled = !ev.value;
  if (!ev.value && selectedIdx >= 0) {
    syncFromTransformGizmo();
    pushUndo();
  }
});
tControls.addEventListener('objectChange', () => {
  if (selectedIdx >= 0) syncFromTransformGizmo(true);
});
threeScene.add(tControls.getHelper ? tControls.getHelper() : tControls);

const grid = new THREE.GridHelper(60, 60, 0x334155, 0x1e293b);
threeScene.add(grid);
const axes = new THREE.AxesHelper(3);
threeScene.add(axes);

const ambientLight = new THREE.HemisphereLight(0xcbd5e1, 0x1e293b, 0.7);
threeScene.add(ambientLight);
const sunLight = new THREE.DirectionalLight(0xffffff, 1.8);
sunLight.position.set(12, 22, 14);
sunLight.castShadow = true;
sunLight.shadow.mapSize.set(2048, 2048);
threeScene.add(sunLight);

const entityRoot = new THREE.Group();
threeScene.add(entityRoot);
threeScene.add(colliderGroup);
threeScene.add(navGroup);
threeScene.add(terrainGroup);

function resizeViewport() {
  const wrap = canvas.parentElement;
  if (!wrap) return;
  const w = wrap.clientWidth || 800;
  const h = wrap.clientHeight || 500;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resizeViewport);
resizeViewport();

function animate() {
  requestAnimationFrame(animate);
  orbit.update();
  renderer.render(threeScene, camera);
}
animate();

// ---------- Undo / Redo ----------
function pushUndo() {
  if (!sceneData) return;
  undoStack.push(JSON.stringify(sceneData));
  if (undoStack.length > 40) undoStack.shift();
  redoStack = [];
}
function doUndo() {
  if (undoStack.length < 2) return setStatus('Nothing to undo');
  redoStack.push(undoStack.pop());
  sceneData = JSON.parse(undoStack[undoStack.length - 1]);
  rebuildAll();
  setStatus('Undo');
}
function doRedo() {
  if (!redoStack.length) return setStatus('Nothing to redo');
  const next = redoStack.pop();
  undoStack.push(next);
  sceneData = JSON.parse(next);
  rebuildAll();
  setStatus('Redo');
}

// ---------- Build 3D Scene from SceneManifest ----------
function clearGroup(g) {
  while (g.children.length) {
    const c = g.children[0];
    g.remove(c);
  }
}

function rebuild3D() {
  tControls.detach();
  clearGroup(entityRoot);
  clearGroup(colliderGroup);
  clearGroup(navGroup);
  clearGroup(terrainGroup);
  sceneObjects.clear();
  if (!sceneData) return;

  // Apply Environment & Fog
  const sky = sceneData.sky_color || [0.07, 0.1, 0.16];
  threeScene.background = new THREE.Color(sky[0], sky[1], sky[2]);
  ambientLight.intensity = (sceneData.ambient_light ?? 0.45) * 1.6;
  const fd = Number(sceneData.fog_density || 0);
  const fc = sceneData.fog_color || sky;
  threeScene.fog = fd > 0.0001 ? new THREE.FogExp2(new THREE.Color(fc[0], fc[1], fc[2]), fd) : null;

  let triCount = 0;
  const ents = sceneData.entities || [];
  ents.forEach((ent, idx) => {
    const p = ent.position || [0, 0, 0];
    const r = ent.rotation || [0, 0, 0];
    const s = ent.scale || [1, 1, 1];
    const col = ent.color || [0.75, 0.78, 0.82, 1];
    let obj;

    if (ent.kind === 'point_light' || ent.kind === 'spot_light' || ent.kind === 'directional_light') {
      obj = new THREE.Group();
      const lcol = new THREE.Color(col[0], col[1], col[2]);
      const giz = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.32),
        new THREE.MeshBasicMaterial({ color: lcol, wireframe: false })
      );
      obj.add(giz);
      if (ent.kind === 'point_light') {
        const pl = new THREE.PointLight(lcol, Math.min(20, (ent.light_intensity || 45000) / 8000), ent.light_range || 20);
        obj.add(pl);
      } else if (ent.kind === 'spot_light') {
        const sl = new THREE.SpotLight(lcol, Math.min(30, (ent.light_intensity || 80000) / 8000), ent.light_range || 28);
        obj.add(sl);
      }
    } else if (ent.kind === 'player') {
      obj = new THREE.Mesh(
        new THREE.CapsuleGeometry(0.35, 1.0, 4, 8),
        new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.4, wireframe: wireframeMode })
      );
    } else if (ent.kind === 'trigger') {
      obj = new THREE.Mesh(
        new THREE.BoxGeometry(1, 1, 1),
        new THREE.MeshBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.22, wireframe: false })
      );
      obj.scale.set(s[0], s[1], s[2]);
    } else if (ent.kind === 'glb' && ent.glb_path) {
      obj = new THREE.Group();
      const placeholder = new THREE.Mesh(
        new THREE.BoxGeometry(0.8, 0.8, 0.8),
        new THREE.MeshStandardMaterial({ color: 0x8b5cf6, wireframe: true })
      );
      obj.add(placeholder);
      const url = ent.glb_url || `/output/${ent.glb_path.replace(/^models\//, '').replace(/\.glb$/, '')}/${ent.glb_path.split('/').pop()}`;
      gltfLoader.load(url, (gltf) => {
        obj.remove(placeholder);
        gltf.scene.traverse((n) => {
          if (n.isMesh) {
            n.castShadow = true;
            n.receiveShadow = true;
            n.userData.entIdx = idx;
          }
        });
        obj.add(gltf.scene);
      }, undefined, () => {});
      obj.scale.set(s[0], s[1], s[2]);
    } else {
      let geo;
      if (ent.kind === 'sphere') geo = new THREE.SphereGeometry(0.5, 20, 14);
      else if (ent.kind === 'cylinder') geo = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
      else if (ent.kind === 'capsule') geo = new THREE.CapsuleGeometry(0.5, 0.5, 6, 12);
      else geo = new THREE.BoxGeometry(1, 1, 1);
      const isWgsl = ent.shader === 'wgsl_custom';
      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(col[0], col[1], col[2]),
        roughness: ent.roughness ?? 0.65,
        metalness: ent.metallic ?? 0.15,
        emissive: isWgsl ? new THREE.Color(0x0ea5e9) : new THREE.Color(0x000000),
        emissiveIntensity: isWgsl ? 0.35 : 0.0,
        wireframe: wireframeMode,
      });
      obj = new THREE.Mesh(geo, mat);
      obj.castShadow = true;
      obj.receiveShadow = true;
      obj.scale.set(s[0], s[1], s[2]);
      triCount += geo.index ? geo.index.count / 3 : geo.attributes.position.count / 3;
    }

    obj.position.set(p[0], p[1], p[2]);
    obj.rotation.set(r[0], r[1], r[2]);
    obj.visible = ent.visible !== false;
    obj.userData.entIdx = idx;
    obj.traverse((c) => { c.userData.entIdx = idx; });
    entityRoot.add(obj);
    sceneObjects.set(idx, obj);

    // Rapier3D Collider Wireframe Visualizer
    if (showColliders && ent.physics && ent.physics !== 'none') {
      const cColor = ent.kind === 'trigger' || ent.is_sensor ? 0xf59e0b : ent.physics === 'dynamic' ? 0x22c55e : 0x38bdf8;
      const cGeo = ent.kind === 'sphere'
        ? new THREE.SphereGeometry(0.505, 12, 8)
        : ent.kind === 'cylinder'
          ? new THREE.CylinderGeometry(0.505, 0.505, 1.01, 12)
          : new THREE.BoxGeometry(1.01, 1.01, 1.01);
      const wire = new THREE.LineSegments(
        new THREE.EdgesGeometry(cGeo),
        new THREE.LineBasicMaterial({ color: cColor, transparent: true, opacity: 0.65 })
      );
      wire.position.set(p[0], p[1], p[2]);
      wire.rotation.set(r[0], r[1], r[2]);
      wire.scale.set(s[0], s[1], s[2]);
      colliderGroup.add(wire);
    }
  });

  // NavMesh Waypoint Graph Visualizer
  if (showNav && Array.isArray(sceneData.nav_waypoints)) {
    const wps = sceneData.nav_waypoints;
    wps.forEach((w) => {
      const m = new THREE.Mesh(
        new THREE.ConeGeometry(0.28, 0.65, 6),
        new THREE.MeshBasicMaterial({ color: 0x06b6d4 })
      );
      m.position.set(w[0], w[1] + 0.35, w[2]);
      navGroup.add(m);
    });
    if (wps.length >= 2) {
      const pts = wps.map((w) => new THREE.Vector3(w[0], w[1] + 0.2, w[2]));
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: 0x22d3ee })
      );
      navGroup.add(line);
    }
  }

  // Multilayer Terrain Heightmap Mesh (matches Rust/Bevy/Rapier3D HeightField 1:1)
  if (sceneData.terrain && Array.isArray(sceneData.terrain.heights)) {
    const t = sceneData.terrain;
    const n = t.grid_size || 33;
    const ws = t.world_size || 48;
    const geo = new THREE.PlaneGeometry(ws, ws, n - 1, n - 1);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    const cols = new Float32Array(pos.count * 3);
    for (let i = 0; i < pos.count; i++) {
      const h = t.heights[i] || 0;
      pos.setY(i, h);
      const c = h < 1.2 ? [0.24, 0.42, 0.22] : h < 4.0 ? [0.44, 0.42, 0.38] : [0.86, 0.89, 0.94];
      cols[i * 3] = c[0]; cols[i * 3 + 1] = c[1]; cols[i * 3 + 2] = c[2];
    }
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    geo.computeVertexNormals();
    const tm = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.88, wireframe: wireframeMode }));
    tm.receiveShadow = true;
    tm.userData.isTerrain = true;
    terrainGroup.add(tm);
    triCount += (n - 1) * (n - 1) * 2;
  }

  $('hud-stats').textContent = `${ents.length} entities · ${Math.round(triCount)} tris`;
  if (selectedIdx >= 0 && sceneObjects.has(selectedIdx)) {
    tControls.attach(sceneObjects.get(selectedIdx));
  }
}

function syncFromTransformGizmo(liveOnly = false) {
  if (!sceneData || selectedIdx < 0) return;
  const obj = sceneObjects.get(selectedIdx);
  const ent = sceneData.entities[selectedIdx];
  if (!obj || !ent) return;
  ent.position = [Number(obj.position.x.toFixed(3)), Number(obj.position.y.toFixed(3)), Number(obj.position.z.toFixed(3))];
  ent.rotation = [Number(obj.rotation.x.toFixed(3)), Number(obj.rotation.y.toFixed(3)), Number(obj.rotation.z.toFixed(3))];
  if (ent.kind !== 'player' && !ent.kind.endsWith('_light')) {
    ent.scale = [Number(obj.scale.x.toFixed(3)), Number(obj.scale.y.toFixed(3)), Number(obj.scale.z.toFixed(3))];
  }
  if (!liveOnly) rebuild3D();
  renderInspector();
}

// ---------- 3D Raycast Picking ----------
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let downPos = { x: 0, y: 0 };
canvas.addEventListener('pointerdown', (e) => { downPos = { x: e.clientX, y: e.clientY }; });
canvas.addEventListener('pointerup', (e) => {
  if (Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) > 5) return;
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  if (terrainBrush && sceneData?.terrain && terrainGroup.children.length) {
    const thits = raycaster.intersectObjects(terrainGroup.children, false);
    if (thits.length) {
      sculptTerrainAt(thits[0].point.x, thits[0].point.z);
      return;
    }
  }
  const hits = raycaster.intersectObjects(entityRoot.children, true);
  if (hits.length) {
    const idx = hits[0].object.userData.entIdx;
    if (typeof idx === 'number') selectEntity(idx);
  }
});

// ---------- Scene Graph Tree & Inspector ----------
function renderTree() {
  const list = $('ed-tree-list');
  if (!list || !sceneData) return;
  const q = ($('ed-tree-search')?.value || '').trim().toLowerCase();
  const ents = sceneData.entities || [];
  $('ed-ent-count').textContent = String(ents.length);

  list.innerHTML = ents.map((e, i) => {
    if (q && !e.name.toLowerCase().includes(q) && !e.kind.toLowerCase().includes(q)) return '';
    const icon = e.kind === 'player' ? '🎮' : e.kind === 'glb' ? '🧊' : e.kind.includes('light') ? '💡' : e.kind === 'trigger' ? '🚧' : '📦';
    const indent = e.parent ? 16 : 0;
    const eye = e.visible === false ? '🚫' : '👁';
    return `<div class="tree-item ${i === selectedIdx ? 'sel' : ''}" data-idx="${i}" style="padding-left:${6 + indent}px;">
      <span>${icon}</span>
      <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${e.name}</span>
      <span style="font-size:10px;color:var(--muted);">${e.physics || 'none'}</span>
      <button class="btn" data-vis="${i}" style="padding:0 4px;font-size:10px;">${eye}</button>
    </div>`;
  }).join('');

  list.querySelectorAll('.tree-item').forEach((row) => {
    row.addEventListener('click', (ev) => {
      if (ev.target.dataset.vis !== undefined) {
        const vi = Number(ev.target.dataset.vis);
        sceneData.entities[vi].visible = sceneData.entities[vi].visible === false;
        pushUndo();
        rebuildAll();
        return;
      }
      selectEntity(Number(row.dataset.idx));
    });
  });
}

function renderInspector() {
  const box = $('ed-inspector');
  if (!box) return;
  if (!sceneData || selectedIdx < 0 || !sceneData.entities[selectedIdx]) {
    $('hud-sel').textContent = 'No selection';
    box.innerHTML = '<div style="color:var(--muted);padding:8px;">Select an entity in the 3D viewport or Scene Graph.</div>';
    return;
  }
  const e = sceneData.entities[selectedIdx];
  $('hud-sel').textContent = `Selected: ${e.name} (${e.kind})`;
  const p = e.position || [0, 0, 0];
  const r = (e.rotation || [0, 0, 0]).map((v) => Math.round((v * 180) / Math.PI));
  const s = e.scale || [1, 1, 1];
  const others = (sceneData.entities || []).filter((_, i) => i !== selectedIdx);

  box.innerHTML = `
    <div class="sec">
      <div class="sec-t"><span>Identity &amp; Hierarchy</span></div>
      <div class="grid2">
        <label class="lbl">Name <input id="in-name" type="text" value="${e.name}" /></label>
        <label class="lbl">Parent
          <select id="in-parent">
            <option value="">(Root)</option>
            ${others.map((o) => `<option value="${o.name}" ${e.parent === o.name ? 'selected' : ''}>${o.name}</option>`).join('')}
          </select>
        </label>
        <label class="lbl">Kind
          <select id="in-kind">
            ${['box','sphere','cylinder','capsule','glb','player','point_light','spot_light','directional_light','trigger','empty']
              .map((k) => `<option value="${k}" ${e.kind === k ? 'selected' : ''}>${k}</option>`).join('')}
          </select>
        </label>
        <label class="lbl">WGSL Shader
          <select id="in-shader">
            <option value="standard" ${(e.shader || 'standard') === 'standard' ? 'selected' : ''}>Bevy Standard PBR</option>
            <option value="wgsl_custom" ${e.shader === 'wgsl_custom' ? 'selected' : ''}>Custom WGSL (Rim/Grit)</option>
          </select>
        </label>
      </div>
    </div>

    <div class="sec">
      <div class="sec-t"><span>Transform</span></div>
      <div class="lbl" style="margin-bottom:4px;">Position X / Y / Z
        <div class="grid3">
          <input id="in-px" type="number" step="0.25" value="${p[0]}" />
          <input id="in-py" type="number" step="0.25" value="${p[1]}" />
          <input id="in-pz" type="number" step="0.25" value="${p[2]}" />
        </div>
      </div>
      <div class="lbl" style="margin-bottom:4px;">Rotation (deg) X / Y / Z
        <div class="grid3">
          <input id="in-rx" type="number" step="5" value="${r[0]}" />
          <input id="in-ry" type="number" step="5" value="${r[1]}" />
          <input id="in-rz" type="number" step="5" value="${r[2]}" />
        </div>
      </div>
      <div class="lbl">Scale X / Y / Z
        <div class="grid3">
          <input id="in-sx" type="number" step="0.1" value="${s[0]}" />
          <input id="in-sy" type="number" step="0.1" value="${s[1]}" />
          <input id="in-sz" type="number" step="0.1" value="${s[2]}" />
        </div>
      </div>
    </div>

    <div class="sec">
      <div class="sec-t"><span>PBR Material &amp; Rapier3D Physics</span></div>
      <div class="grid2">
        <label class="lbl">Color <input id="in-color" type="color" value="${rgbaToHex(e.color)}" /></label>
        <label class="lbl">Body Type
          <select id="in-phys">
            ${['static','dynamic','kinematic','character','none'].map((k) => `<option value="${k}" ${e.physics === k ? 'selected' : ''}>${k}</option>`).join('')}
          </select>
        </label>
        <label class="lbl">Roughness <input id="in-rough" type="number" step="0.05" min="0" max="1" value="${e.roughness ?? 0.65}" /></label>
        <label class="lbl">Metallic <input id="in-metal" type="number" step="0.05" min="0" max="1" value="${e.metallic ?? 0.15}" /></label>
        <label class="lbl">Mass (kg) <input id="in-mass" type="number" step="1" value="${e.mass ?? 10}" /></label>
        <label class="lbl">Friction <input id="in-fric" type="number" step="0.05" min="0" max="2" value="${e.friction ?? 0.6}" /></label>
        <label class="lbl">Restitution <input id="in-rest" type="number" step="0.05" min="0" max="1" value="${e.restitution ?? 0.35}" /></label>
        <label class="lbl">Gravity Scale <input id="in-gscale" type="number" step="0.1" value="${e.gravity_scale ?? 1.0}" /></label>
      </div>
      <label style="display:flex;align-items:center;gap:6px;margin-top:6px;">
        <input id="in-sensor" type="checkbox" ${e.is_sensor ? 'checked' : ''} /> Sensor / Trigger Volume (fires Lua on_collision)
      </label>
      <button class="btn btn-green" id="in-apply" style="width:100%;margin-top:7px;">✔ Apply Component Changes</button>
    </div>
  `;

  $('in-apply')?.addEventListener('click', () => {
    e.name = $('in-name').value.trim() || e.name;
    e.parent = $('in-parent').value || null;
    e.kind = $('in-kind').value;
    e.shader = $('in-shader').value;
    e.position = [+$('in-px').value || 0, +$('in-py').value || 0, +$('in-pz').value || 0];
    e.rotation = [((+$('in-rx').value || 0) * Math.PI) / 180, ((+$('in-ry').value || 0) * Math.PI) / 180, ((+$('in-rz').value || 0) * Math.PI) / 180];
    e.scale = [Math.max(0.05, +$('in-sx').value || 1), Math.max(0.05, +$('in-sy').value || 1), Math.max(0.05, +$('in-sz').value || 1)];
    e.color = hexToRgba($('in-color').value, 1.0);
    e.physics = $('in-phys').value;
    e.roughness = +$('in-rough').value;
    e.metallic = +$('in-metal').value;
    e.mass = +$('in-mass').value;
    e.friction = +$('in-fric').value;
    e.restitution = +$('in-rest').value;
    e.gravity_scale = +$('in-gscale').value;
    e.is_sensor = !!$('in-sensor').checked;
    pushUndo();
    rebuildAll();
    setStatus(`Updated ${e.name}`);
  });
}

function selectEntity(idx) {
  selectedIdx = idx;
  renderTree();
  renderInspector();
  if (sceneObjects.has(idx)) tControls.attach(sceneObjects.get(idx));
  else tControls.detach();
}

function rebuildAll() {
  rebuild3D();
  renderTree();
  renderInspector();
  syncEnvInputs();
}

function syncEnvInputs() {
  if (!sceneData) return;
  $('env-grav-y').value = (sceneData.gravity || [0, -9.81, 0])[1];
  $('env-ambient').value = sceneData.ambient_light ?? 0.45;
  $('env-sky').value = rgbaToHex(sceneData.sky_color || [0.07, 0.1, 0.16]);
  $('env-fog-col').value = rgbaToHex(sceneData.fog_color || sceneData.sky_color || [0.07, 0.1, 0.16]);
  $('env-fog-den').value = sceneData.fog_density ?? 0;
  $('env-quality').value = (sceneData.graphics && sceneData.graphics.preset) || 'medium';
}

// ---------- API Load / Save / Prefabs / Assets / Lua / WGSL / Updater ----------
async function loadSceneList() {
  const r = await fetch('/api/engine/status');
  const d = await r.json();
  const sel = $('ed-scene-sel');
  sel.innerHTML = (d.scenes || []).map((s) => `<option value="${s}">${s}</option>`).join('');
  if ((d.scenes || []).includes(sceneFile)) sel.value = sceneFile;
  else if (d.scenes?.length) sceneFile = d.scenes[0];

  $('ed-lua-sel').innerHTML = (d.lua_scripts || []).map((s) => `<option value="${s}">${s}</option>`).join('');
  if (d.lua_scripts?.length) loadLua(d.lua_scripts[0]);
  $('ed-wgsl-sel').innerHTML = (d.wgsl_shaders || []).map((s) => `<option value="${s}">${s}</option>`).join('');
  if (d.wgsl_shaders?.length) loadWgsl(d.wgsl_shaders[0]);
}

async function loadScene(name) {
  sceneFile = name || $('ed-scene-sel').value || 'default_scene.json';
  const r = await fetch(`/api/engine/scene/${encodeURIComponent(sceneFile)}`);
  sceneData = await r.json();
  undoStack = [JSON.stringify(sceneData)];
  redoStack = [];
  selectedIdx = sceneData.entities?.length ? 0 : -1;
  rebuildAll();
  setStatus(`Loaded ${sceneFile} (${(sceneData.entities || []).length} entities)`);
}

async function saveScene() {
  if (!sceneData) return;
  const r = await fetch('/api/engine/scene/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: sceneFile, data: sceneData }),
  });
  const d = await r.json();
  setStatus(r.ok ? `Saved ${d.file} (${d.entities} entities)` : `Save failed`, r.ok);
}

async function loadPrefabs() {
  const r = await fetch('/api/engine/prefabs');
  const d = await r.json();
  const box = $('ed-prefab-list');
  const list = d.prefabs || [];
  if (!list.length) {
    box.innerHTML = '<div style="font-size:11px;color:var(--muted);">No prefabs yet. Select an entity &amp; click + Save Sel.</div>';
    return;
  }
  box.innerHTML = list.map((p) => `<button class="btn" data-prefab="${p.file}" style="text-align:left;">🧩 ${p.name} (${p.entity_count})</button>`).join('');
  box.querySelectorAll('[data-prefab]').forEach((b) => {
    b.addEventListener('click', async () => {
      const pr = await fetch(`/api/engine/prefab/${encodeURIComponent(b.dataset.prefab)}`);
      const pd = await pr.json();
      const suffix = Math.floor(Math.random() * 900 + 100);
      for (const pe of (pd.entities || [])) {
        const clone = JSON.parse(JSON.stringify(pe));
        clone.name = `${clone.name}_${suffix}`;
        clone.position = [clone.position[0] + 1.5, clone.position[1], clone.position[2]];
        sceneData.entities.push(clone);
      }
      pushUndo();
      selectedIdx = sceneData.entities.length - 1;
      rebuildAll();
      setStatus(`Instantiated prefab ${pd.name}`);
    });
  });
}

async function loadAssetBrowser() {
  const r = await fetch('/api/engine/assets3d');
  const d = await r.json();
  const gridEl = $('ed-asset-grid');
  const items = d.assets || [];
  if (!items.length) {
    gridEl.innerHTML = '<div style="color:var(--muted);">No 3D assets in this workspace yet. Generate one in Studio!</div>';
    return;
  }
  gridEl.innerHTML = items.map((a) => `
    <div class="asset-tile" data-aid="${a.id}" data-glb="${a.glb_url}">
      ${a.preview_url ? `<img src="${a.preview_url}" loading="lazy" />` : '<div style="height:64px;display:flex;align-items:center;justify-content:center;color:var(--muted);">🧊 GLB</div>'}
      <div style="font-size:10px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${a.id}">${a.slug}</div>
    </div>`).join('');
  gridEl.querySelectorAll('.asset-tile').forEach((t) => {
    t.addEventListener('click', async () => {
      await saveScene();
      const r2 = await fetch('/api/engine/scene/add-asset', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scene_name: sceneFile, asset_id: t.dataset.aid, physics: 'dynamic' }),
      });
      const d2 = await r2.json();
      if (r2.ok) {
        d2.entity.glb_url = t.dataset.glb;
        sceneData = d2.scene;
        sceneData.entities[sceneData.entities.length - 1].glb_url = t.dataset.glb;
        pushUndo();
        selectedIdx = sceneData.entities.length - 1;
        rebuildAll();
        setStatus(`Spawned ${t.dataset.aid} into 3D scene!`);
      }
    });
  });
}

async function loadLua(name) {
  const r = await fetch(`/api/engine/lua/${encodeURIComponent(name)}`);
  if (r.ok) $('ed-lua-code').value = (await r.json()).code || '';
}
async function loadWgsl(name) {
  const r = await fetch(`/api/engine/wgsl/${encodeURIComponent(name)}`);
  if (r.ok) $('ed-wgsl-code').value = (await r.json()).code || '';
}
async function checkUpdates(online = false) {
  const r = await fetch(`/api/engine/updates?online=${online ? 'true' : 'false'}`);
  const d = await r.json();
  $('ed-upd-grid').innerHTML = (d.packages || []).map((p) => `
    <div style="border:1px solid var(--border);border-radius:5px;padding:5px 8px;display:flex;justify-content:space-between;">
      <span><b>${p.name}</b> v${p.installed}</span>
      <span style="color:${p.update_available ? '#fbbf24' : '#4ade80'};">${p.update_available ? '⬆ ' + p.latest : '✔'}</span>
    </div>`).join('');
  setStatus(d.message || 'Checked engine versions', d.up_to_date);
}

// ---------- Wire Controls & Shortcuts ----------
$('ed-scene-sel').addEventListener('change', (e) => loadScene(e.target.value));
$('ed-save-btn').addEventListener('click', saveScene);
$('ed-new-scene').addEventListener('click', async () => {
  const n = prompt('New scene filename (e.g. boss_arena.json):', 'new_scene.json');
  if (!n) return;
  sceneFile = n.endsWith('.json') ? n : n + '.json';
  sceneData = {
    name: sceneFile.replace('.json', ''), version: 2, gravity: [0, -9.81, 0],
    ambient_light: 0.45, sky_color: [0.07, 0.1, 0.16], fog_density: 0, fog_color: [0.07, 0.1, 0.16],
    lua_scripts: ['scripts/game_rules.lua'], wgsl_shader: 'shaders/codeforge_custom.wgsl', nav_waypoints: [],
    entities: [
      { name: 'ground', kind: 'box', visible: true, position: [0, -0.5, 0], rotation: [0, 0, 0], scale: [32, 1, 32], color: [0.18, 0.21, 0.25, 1], physics: 'static', shader: 'standard' },
      { name: 'player_spawn', kind: 'player', visible: true, position: [0, 1.7, 6], rotation: [0, 0, 0], scale: [1, 1, 1], physics: 'character' },
    ],
  };
  await saveScene();
  await loadSceneList();
  rebuildAll();
});
$('ed-import-map').addEventListener('click', async () => {
  const lv = prompt('Map Maker level name to import (e.g. blackwater_mill):', 'blackwater_mill');
  if (!lv) return;
  const r = await fetch('/api/engine/scene/import-map', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ level_name: lv }),
  });
  const d = await r.json();
  if (!r.ok) return setStatus('Import error: ' + d.detail, false);
  sceneFile = d.scene_file;
  await loadSceneList();
  await loadScene(sceneFile);
});

function setGizmoMode(m) {
  tControls.setMode(m);
  for (const k of ['translate', 'rotate', 'scale']) $(`gizmo-${k}`).classList.toggle('active', k === m);
}
$('gizmo-translate').addEventListener('click', () => setGizmoMode('translate'));
$('gizmo-rotate').addEventListener('click', () => setGizmoMode('rotate'));
$('gizmo-scale').addEventListener('click', () => setGizmoMode('scale'));
$('gizmo-space').addEventListener('click', () => {
  gizmoSpace = gizmoSpace === 'world' ? 'local' : 'world';
  tControls.setSpace(gizmoSpace);
  $('gizmo-space').textContent = gizmoSpace === 'world' ? '🌐 World' : '📐 Local';
});
$('gizmo-snap').addEventListener('change', (e) => {
  snapStep = Number(e.target.value);
  tControls.setTranslationSnap(snapStep || null);
});
$('ed-undo').addEventListener('click', doUndo);
$('ed-redo').addEventListener('click', doRedo);
$('ed-dup').addEventListener('click', () => {
  if (!sceneData || selectedIdx < 0) return;
  const c = JSON.parse(JSON.stringify(sceneData.entities[selectedIdx]));
  c.name = `${c.name}_copy`;
  c.position[0] += 1.5;
  sceneData.entities.push(c);
  pushUndo();
  selectedIdx = sceneData.entities.length - 1;
  rebuildAll();
});
$('ed-del').addEventListener('click', () => {
  if (!sceneData || selectedIdx < 0) return;
  sceneData.entities.splice(selectedIdx, 1);
  selectedIdx = Math.min(selectedIdx, sceneData.entities.length - 1);
  pushUndo();
  rebuildAll();
});
$('ed-focus').addEventListener('click', () => {
  if (selectedIdx >= 0 && sceneObjects.has(selectedIdx)) {
    const p = sceneObjects.get(selectedIdx).position;
    orbit.target.copy(p);
    camera.position.set(p.x + 5, p.y + 4, p.z + 6);
  }
});
$('ed-toggle-colliders').addEventListener('click', () => {
  showColliders = !showColliders;
  $('ed-toggle-colliders').classList.toggle('active', showColliders);
  rebuild3D();
});
$('ed-toggle-wire').addEventListener('click', () => {
  wireframeMode = !wireframeMode;
  $('ed-toggle-wire').classList.toggle('active', wireframeMode);
  rebuild3D();
});
$('ed-toggle-nav').addEventListener('click', () => {
  showNav = !showNav;
  $('ed-toggle-nav').classList.toggle('active', showNav);
  rebuild3D();
});
$('ed-cam-view').addEventListener('change', (e) => {
  const v = e.target.value;
  if (v === 'top') camera.position.set(0, 28, 0.01);
  else if (v === 'front') camera.position.set(0, 4, 22);
  else if (v === 'side') camera.position.set(22, 4, 0);
  else camera.position.set(10, 8, 14);
  orbit.target.set(0, 1, 0);
});

document.querySelectorAll('[data-add]').forEach((btn) => {
  btn.addEventListener('click', () => {
    if (!sceneData) return;
    const k = btn.dataset.add;
    if (k === 'nav') {
      sceneData.nav_waypoints = sceneData.nav_waypoints || [];
      sceneData.nav_waypoints.push([orbit.target.x, 0.0, orbit.target.z]);
      pushUndo();
      rebuild3D();
      setStatus(`Added NavMesh Waypoint #${sceneData.nav_waypoints.length}`);
      return;
    }
    if (k === 'ragdoll') {
      const bx = orbit.target.x, bz = orbit.target.z;
      const pfx = `ragdoll_${(sceneData.entities || []).length + 1}`;
      const parts = [
        { name: `${pfx}_pelvis`, kind: 'box', position: [bx, 2.2, bz], scale: [0.42, 0.28, 0.25], color: [0.3, 0.5, 0.8, 1], mass: 12 },
        { name: `${pfx}_torso`, kind: 'box', position: [bx, 2.7, bz], scale: [0.45, 0.55, 0.26], color: [0.35, 0.6, 0.9, 1], mass: 18 },
        { name: `${pfx}_head`, kind: 'sphere', position: [bx, 3.25, bz], scale: [0.32, 0.32, 0.32], color: [0.9, 0.78, 0.65, 1], mass: 5 },
        { name: `${pfx}_leg_l`, kind: 'capsule', position: [bx - 0.14, 1.55, bz], scale: [0.16, 0.85, 0.16], color: [0.22, 0.28, 0.36, 1], mass: 8 },
        { name: `${pfx}_leg_r`, kind: 'capsule', position: [bx + 0.14, 1.55, bz], scale: [0.16, 0.85, 0.16], color: [0.22, 0.28, 0.36, 1], mass: 8 },
      ];
      for (const pt of parts) {
        sceneData.entities.push({ ...pt, visible: true, rotation: [0, 0, 0], physics: 'dynamic', roughness: 0.6, metallic: 0.1, shader: 'standard' });
      }
      sceneData.joints = sceneData.joints || [];
      sceneData.joints.push(
        { name: `${pfx}_spine`, kind: 'spherical', body_a: `${pfx}_pelvis`, body_b: `${pfx}_torso`, anchor_a: [0, 0.18, 0], anchor_b: [0, -0.28, 0], axis: [1, 0, 0] },
        { name: `${pfx}_neck`, kind: 'spherical', body_a: `${pfx}_torso`, body_b: `${pfx}_head`, anchor_a: [0, 0.32, 0], anchor_b: [0, -0.18, 0], axis: [1, 0, 0] },
        { name: `${pfx}_hip_l`, kind: 'revolute', body_a: `${pfx}_pelvis`, body_b: `${pfx}_leg_l`, anchor_a: [-0.14, -0.15, 0], anchor_b: [0, 0.42, 0], axis: [1, 0, 0] },
        { name: `${pfx}_hip_r`, kind: 'revolute', body_a: `${pfx}_pelvis`, body_b: `${pfx}_leg_r`, anchor_a: [0.14, -0.15, 0], anchor_b: [0, 0.42, 0], axis: [1, 0, 0] },
      );
      pushUndo();
      selectedIdx = sceneData.entities.length - 1;
      rebuildAll();
      setStatus(`Spawned articulated Ragdoll (${parts.length} bodies + 4 Rapier3D joints)!`);
      return;
    }
    const idx = (sceneData.entities || []).length + 1;
    sceneData.entities.push({
      name: `${k}_${idx}`, kind: k, visible: true,
      position: [orbit.target.x, k.includes('light') ? 3.5 : 1.5, orbit.target.z],
      rotation: [0, 0, 0], scale: [1, 1, 1],
      color: k === 'trigger' ? [0.95, 0.65, 0.1, 1] : [0.35, 0.72, 0.95, 1],
      physics: k.includes('light') ? 'none' : k === 'trigger' ? 'static' : 'dynamic',
      is_sensor: k === 'trigger', mass: 10, roughness: 0.6, metallic: 0.15, shader: 'standard',
    });
    pushUndo();
    selectedIdx = sceneData.entities.length - 1;
    rebuildAll();
  });
});

$('ed-save-prefab').addEventListener('click', async () => {
  if (!sceneData || selectedIdx < 0) return setStatus('Select an entity to save as prefab', false);
  const root = sceneData.entities[selectedIdx];
  const name = prompt('Prefab name:', root.name);
  if (!name) return;
  const kids = sceneData.entities.filter((e) => e.parent === root.name);
  await fetch('/api/engine/prefab/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, entities: [root, ...kids] }),
  });
  await loadPrefabs();
  setStatus(`Saved prefab "${name}"`);
});

$('env-apply-btn').addEventListener('click', () => {
  if (!sceneData) return;
  sceneData.gravity = [0, +$('env-grav-y').value || -9.81, 0];
  sceneData.ambient_light = +$('env-ambient').value || 0.45;
  sceneData.sky_color = hexToRgba($('env-sky').value).slice(0, 3);
  sceneData.fog_color = hexToRgba($('env-fog-col').value).slice(0, 3);
  sceneData.fog_density = +$('env-fog-den').value || 0;
  sceneData.graphics = Object.assign({}, sceneData.graphics || {}, { preset: $('env-quality').value });
  pushUndo();
  rebuild3D();
  setStatus('Applied World Environment & Fog');
});

$('ed-tree-search').addEventListener('input', renderTree);

document.querySelectorAll('[data-btab]').forEach((b) => {
  b.addEventListener('click', () => {
    const k = b.dataset.btab;
    document.querySelectorAll('[data-btab]').forEach((x) => x.classList.toggle('active', x.dataset.btab === k));
    for (const t of ['assets', 'terrain', 'absm', 'lua', 'wgsl', 'updates']) {
      const el = $(`btab-${t}`);
      if (el) el.style.display = t === k ? 'block' : 'none';
    }
    if (k === 'updates') checkUpdates(false);
    if (k === 'absm') renderABSM();
  });
});

$('ed-lua-sel').addEventListener('change', (e) => loadLua(e.target.value));
$('ed-lua-save-btn').addEventListener('click', async () => {
  const r = await fetch('/api/engine/lua/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: $('ed-lua-sel').value || 'game_rules.lua', code: $('ed-lua-code').value }),
  });
  const d = await r.json();
  const ok = d.ok && (!d.validation || d.validation.ok);
  setStatus(ok ? 'Saved & validated Lua 5.5!' : 'Lua error: ' + d.validation?.error, ok);
});
$('ed-lua-ai-btn').addEventListener('click', async () => {
  const p = $('ed-lua-ai').value.trim();
  if (!p) return;
  setStatus('Local AI writing Lua 5.5...');
  const r = await fetch('/api/engine/lua/ai', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prompt: p }) });
  const d = await r.json();
  if (r.ok) { $('ed-lua-code').value = d.code || ''; setStatus('AI Lua generated!'); }
});

$('ed-wgsl-sel').addEventListener('change', (e) => loadWgsl(e.target.value));
$('ed-wgsl-save-btn').addEventListener('click', async () => {
  const r = await fetch('/api/engine/wgsl/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: $('ed-wgsl-sel').value || 'energy_shield.wgsl', code: $('ed-wgsl-code').value }),
  });
  const d = await r.json();
  const ok = d.ok && (!d.validation || d.validation.ok);
  setStatus(ok ? 'Saved & validated WGSL (naga 31)!' : 'WGSL error: ' + d.validation?.error, ok);
});
$('ed-wgsl-ai-btn').addEventListener('click', async () => {
  const p = $('ed-wgsl-ai').value.trim();
  if (!p) return;
  setStatus('Local AI writing WGSL...');
  const r = await fetch('/api/engine/wgsl/ai', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prompt: p }) });
  const d = await r.json();
  if (r.ok) { $('ed-wgsl-code').value = d.code || ''; setStatus('AI WGSL generated!'); }
});

$('ed-upd-check').addEventListener('click', () => checkUpdates(true));
$('ed-upd-run').addEventListener('click', async () => {
  setStatus('Running cargo update & rebuilding native Rust binary...');
  await fetch('/api/engine/update?rebuild=true', { method: 'POST' });
});
$('ed-self-test').addEventListener('click', async () => {
  await saveScene();
  setStatus('Running headless Rust/Bevy/Rapier3D/Lua/WGSL verification...');
  const r = await fetch('/api/engine/headless-test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scene_name: sceneFile }) });
  const d = await r.json();
  setStatus(d.ok ? `✔ PASS! Rapier3D fell ${d.rapier_y_start.toFixed(2)}→${d.rapier_y_end.toFixed(2)}m | Lua impulses=${d.lua_impulses}` : 'Self-test failed', d.ok);
});
$('ed-play-native').addEventListener('click', async () => {
  await saveScene();
  const r = await fetch('/api/engine/launch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scene_name: sceneFile }) });
  const d = await r.json();
  setStatus(r.ok ? `▶ Native CodeForge Engine running (PID ${d.pid})` : d.detail, r.ok);
});
$('ed-stop-native').addEventListener('click', async () => {
  await fetch('/api/engine/stop', { method: 'POST' });
  setStatus('Native engine stopped.');
});

window.addEventListener('keydown', (e) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (e.ctrlKey && e.key.toLowerCase() === 's') { e.preventDefault(); saveScene(); }
  else if (e.ctrlKey && e.key.toLowerCase() === 'z') { e.preventDefault(); doUndo(); }
  else if (e.ctrlKey && e.key.toLowerCase() === 'y') { e.preventDefault(); doRedo(); }
  else if (e.ctrlKey && e.key.toLowerCase() === 'd') { e.preventDefault(); $('ed-dup').click(); }
  else if (e.key.toLowerCase() === 'w') setGizmoMode('translate');
  else if (e.key.toLowerCase() === 'e') setGizmoMode('rotate');
  else if (e.key.toLowerCase() === 'r') setGizmoMode('scale');
  else if (e.key.toLowerCase() === 'x') $('gizmo-space').click();
  else if (e.key.toLowerCase() === 'c') $('ed-toggle-colliders').click();
  else if (e.key.toLowerCase() === 'z') $('ed-toggle-wire').click();
  else if (e.key.toLowerCase() === 'n') $('ed-toggle-nav').click();
  else if (e.key.toLowerCase() === 'f') $('ed-focus').click();
  else if (e.key === 'Delete') $('ed-del').click();
});

// Boot
function sculptTerrainAt(wx, wz) {
  const t = sceneData.terrain;
  const n = t.grid_size || 33;
  const ws = t.world_size || 48;
  const half = ws * 0.5;
  const step = ws / (n - 1);
  const rad = Number($('terr-radius')?.value || 6);
  const str = Number($('terr-strength')?.value || 4) * 0.22;
  for (let rz = 0; rz < n; rz++) {
    for (let cx = 0; cx < n; cx++) {
      const vx = -half + cx * step;
      const vz = -half + rz * step;
      const d = Math.hypot(vx - wx, vz - wz);
      if (d > rad) continue;
      const w = Math.cos((d / rad) * Math.PI * 0.5);
      const idx = rz * n + cx;
      if (terrainBrush === 'raise') t.heights[idx] = Math.min(12, (t.heights[idx] || 0) + str * w);
      else if (terrainBrush === 'lower') t.heights[idx] = Math.max(-4, (t.heights[idx] || 0) - str * w);
      else if (terrainBrush === 'smooth') {
        const avg = ((t.heights[rz * n + Math.max(0, cx - 1)] || 0) + (t.heights[rz * n + Math.min(n - 1, cx + 1)] || 0)
          + (t.heights[Math.max(0, rz - 1) * n + cx] || 0) + (t.heights[Math.min(n - 1, rz + 1) * n + cx] || 0)) * 0.25;
        t.heights[idx] = (t.heights[idx] || 0) * (1 - w * 0.5) + avg * (w * 0.5);
      }
    }
  }
  pushUndo();
  rebuild3D();
}

function initTerrain(hills = true) {
  const n = 33, ws = 48;
  const heights = [];
  for (let rz = 0; rz < n; rz++) {
    for (let cx = 0; cx < n; cx++) {
      const x = (cx / (n - 1) - 0.5) * 6;
      const z = (rz / (n - 1) - 0.5) * 6;
      heights.push(hills ? Math.max(0, Math.sin(x) * Math.cos(z) * 2.8 + Math.sin(x * 2.1 + z) * 1.1 + 1.2) : 0);
    }
  }
  sceneData.terrain = { grid_size: n, world_size: ws, max_height: 8.0, heights };
  pushUndo();
  rebuild3D();
  setStatus(hills ? 'Generated multilayer rolling hills terrain (Rapier3D HeightField ready)!' : 'Created flat sculptable terrain');
}
$('terr-gen-hills')?.addEventListener('click', () => initTerrain(true));
$('terr-flat')?.addEventListener('click', () => initTerrain(false));
$('terr-brush-raise')?.addEventListener('click', () => { terrainBrush = 'raise'; setStatus('Terrain Brush: RAISE (click terrain in 3D)'); });
$('terr-brush-lower')?.addEventListener('click', () => { terrainBrush = 'lower'; setStatus('Terrain Brush: LOWER (click terrain in 3D)'); });
$('terr-brush-smooth')?.addEventListener('click', () => { terrainBrush = 'smooth'; setStatus('Terrain Brush: SMOOTH (click terrain in 3D)'); });
$('terr-brush-off')?.addEventListener('click', () => { terrainBrush = null; setStatus('Terrain sculpting paused'); });
$('terr-clear')?.addEventListener('click', () => { sceneData.terrain = null; terrainBrush = null; pushUndo(); rebuild3D(); setStatus('Removed terrain'); });

// Lighting & Atmosphere Presets
const L_PRESETS = {
  noon: { sky: [0.35, 0.55, 0.85], fog: [0.55, 0.7, 0.9], dens: 0.004, amb: 0.75 },
  sunset: { sky: [0.42, 0.22, 0.28], fog: [0.52, 0.28, 0.22], dens: 0.012, amb: 0.5 },
  cyber: { sky: [0.04, 0.05, 0.14], fog: [0.08, 0.04, 0.18], dens: 0.018, amb: 0.35 },
  horror: { sky: [0.05, 0.06, 0.07], fog: [0.08, 0.09, 0.1], dens: 0.045, amb: 0.22 },
};
document.querySelectorAll('[data-lpreset]').forEach((b) => {
  b.addEventListener('click', () => {
    const p = L_PRESETS[b.dataset.lpreset];
    if (!p || !sceneData) return;
    sceneData.sky_color = p.sky; sceneData.fog_color = p.fog; sceneData.fog_density = p.dens; sceneData.ambient_light = p.amb;
    pushUndo(); rebuildAll(); setStatus(`Applied ${b.dataset.lpreset} lighting preset`);
  });
});

// Visual Animation Blending State Machine (ABSM)
let absm = {
  states: [
    { name: 'Idle', clip: 'idle', speed: 1.0, loop: true },
    { name: 'Walk', clip: 'walk', speed: 1.0, loop: true },
    { name: 'Sprint', clip: 'sprint', speed: 1.25, loop: true },
    { name: 'Fire', clip: 'fire', speed: 1.0, loop: false },
  ],
  transitions: [
    { from: 'Idle', to: 'Walk', cond: 'speed > 0.5', blend: 0.18 },
    { from: 'Walk', to: 'Sprint', cond: 'speed > 5.0', blend: 0.22 },
    { from: 'Any', to: 'Fire', cond: 'firing == true', blend: 0.06 },
  ],
};
function renderABSM() {
  const stEl = $('absm-states'), trEl = $('absm-trans');
  if (!stEl || !trEl) return;
  stEl.innerHTML = absm.states.map((s) => `<div style="padding:4px 6px;border:1px solid var(--border);border-radius:4px;display:flex;justify-content:space-between;"><span>🎬 <b>${s.name}</b> (${s.clip})</span><span style="color:var(--muted);">${s.speed}x</span></div>`).join('');
  trEl.innerHTML = absm.transitions.map((t) => `<div style="padding:4px 6px;border:1px solid var(--border);border-radius:4px;font-size:11px;"><b>${t.from}</b> → <b>${t.to}</b> · <code>${t.cond}</code> <span style="color:#4ade80;">(${t.blend}s)</span></div>`).join('');
  evalABSM();
}
function evalABSM() {
  const spd = Number($('absm-param-speed')?.value || 0);
  const fire = !!$('absm-param-fire')?.checked;
  if ($('absm-spd-val')) $('absm-spd-val').textContent = spd.toFixed(1);
  const active = fire ? 'Fire (blend 0.06s)' : spd > 5 ? 'Sprint (blend 0.22s)' : spd > 0.5 ? 'Walk (blend 0.18s)' : 'Idle';
  if ($('absm-active-state')) $('absm-active-state').textContent = `Active: ${active}`;
}
$('absm-param-speed')?.addEventListener('input', evalABSM);
$('absm-param-fire')?.addEventListener('change', evalABSM);
$('absm-add-state')?.addEventListener('click', () => {
  const n = prompt('New ABSM State name (e.g. Reload):', 'Reload');
  if (!n) return;
  absm.states.push({ name: n, clip: n.toLowerCase(), speed: 1.0, loop: false });
  renderABSM();
});
$('absm-add-trans')?.addEventListener('click', () => {
  const to = prompt('Transition target state:', 'Reload');
  if (!to) return;
  absm.transitions.push({ from: 'Any', to, cond: `${to.toLowerCase()} == true`, blend: 0.15 });
  renderABSM();
});

// One-Click Standalone Game Export
$('ed-export-game')?.addEventListener('click', async () => {
  await saveScene();
  setStatus('Packaging standalone game folder (native exe + scenes + Lua + WGSL)...');
  const r = await fetch('/api/engine/export-game', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scene_name: sceneFile }),
  });
  const d = await r.json();
  setStatus(r.ok ? `✔ Exported standalone game (${d.files_copied} files) → ${d.export_dir}` : 'Export failed: ' + d.detail, r.ok);
});

// Web export: the same scene and Lua scripts as a browser game (opens it in a new tab when it is done)
$('ed-export-web')?.addEventListener('click', async () => {
  await saveScene();
  setStatus('Packaging web game (three.js + Lua 5.4 WebAssembly)...');
  const r = await fetch('/api/engine/export-web', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scene_name: sceneFile }),
  });
  const d = await r.json();
  if (!r.ok) { setStatus('Web export failed: ' + d.detail, false); return; }
  const warn = (d.warnings || []).length ? ` (not in the browser build: ${d.warnings.join('; ')})` : '';
  setStatus(`✔ Web game exported (${d.files_copied} files) → ${d.export_dir}${warn}`, true);
  if (d.play_url) window.open(d.play_url, '_blank');
});

async function loadWorkspaces() {
  const r = await fetch('/api/workspaces');
  const d = await r.json();
  const sel = $('ed-ws-sel');
  if (!sel) return;
  sel.innerHTML = (d.workspaces || []).map((w) => `<option value="${w.id}" ${w.active ? 'selected' : ''}>🗂 ${w.name}</option>`).join('');
}
$('ed-ws-sel')?.addEventListener('change', async (e) => {
  await fetch('/api/workspaces/select', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: e.target.value }),
  });
  await loadSceneList();
  await loadScene(sceneFile);
  await loadPrefabs();
  await loadAssetBrowser();
  setStatus(`Switched workspace to ${e.target.options[e.target.selectedIndex]?.text}`);
});

await loadWorkspaces();
await loadSceneList();
await loadScene(sceneFile);
await loadPrefabs();
await loadAssetBrowser();
