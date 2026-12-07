/**
 * CodeForge Studio Pro — Interactive Three.js Blender-Style 3D Sculpt, Model & Surface Paint Studio
 * Modes: Object/Part (G/R/S 3D Gizmos + Primitives + Subdivide + Mirror + Materials)
 *        Sculpt (Live 3D Brush Ring: Grab, Clay/Inflate, Carve, Smooth, Pinch, Flatten + Mirror X)
 *        3D Paint (Direct on-mesh vertex painting + Mirror X)
 * Exports directly to binary .glb via GLTFExporter -> /api/edit/3d/save-glb (auto re-skins rig & anims!)
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { TransformControls } from 'three/addons/controls/TransformControls.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

let container = null, renderer = null, scene = null, camera = null, controls = null, gizmo = null;
let rootGroup = null, brushRing = null, gridHelper = null;
let raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2();
let meshes = []; // editable THREE.Mesh list inside rootGroup
let selMesh = null;
let studioMode = 'object'; // 'object' | 'sculpt' | 'paint'
let sculptBrush = 'clay'; // 'grab' | 'clay' | 'carve' | 'smooth' | 'pinch' | 'flatten'
let brushRadius = 0.16, brushStrength = 0.35, symX = true, wireframeOn = false, snapOn = false;
let paintColor = new THREE.Color('#ef4444');
let activeAsset = null;
let isSculpting = false, grabPlane = new THREE.Plane(), grabStartWorld = new THREE.Vector3(), grabOrigPositions = null, grabWeights = null, grabTargetMesh = null;
let undoStack = [], redoStack = [];
let animId = null, resizeObs = null;

function ensureThree(mountEl) {
  if (renderer && container === mountEl) return;
  container = mountEl;
  container.innerHTML = '';
  const w = Math.max(320, container.clientWidth || 640);
  const h = Math.max(320, container.clientHeight || 520);

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b0f17);

  camera = new THREE.PerspectiveCamera(42, w / h, 0.01, 200);
  camera.position.set(1.9, 1.35, 2.3);

  renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(w, h);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.3;
  renderer.domElement.style.touchAction = 'none';
  container.appendChild(renderer.domElement);

  // Procedural Blender-style studio environment map so metallic & dark PBR surfaces reflect cleanly
  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();
  } catch (_) {}

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.target.set(0, 0.65, 0);

  // Studio 4-point lighting (hemisphere + key + fill + cool rim)
  scene.add(new THREE.HemisphereLight(0xf1f5f9, 0x334155, 1.35));
  const key = new THREE.DirectionalLight(0xfff7ed, 2.0);
  key.position.set(3.5, 5.5, 4.0);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xe2e8f0, 1.1);
  fill.position.set(-3.0, 2.5, 3.5);
  scene.add(fill);
  const rim = new THREE.DirectionalLight(0x38bdf8, 1.15);
  rim.position.set(-4.0, 3.0, -3.5);
  scene.add(rim);

  gridHelper = new THREE.GridHelper(6, 24, 0x334155, 0x1e293b);
  scene.add(gridHelper);

  rootGroup = new THREE.Group();
  rootGroup.name = 'CodeForgeRoot';
  scene.add(rootGroup);

  // Live 3D Sculpt/Paint Brush Ring Cursor
  const ringGeo = new THREE.RingGeometry(0.92, 1.0, 32);
  const ringMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, side: THREE.DoubleSide, depthTest: false, transparent: true, opacity: 0.9 });
  brushRing = new THREE.Mesh(ringGeo, ringMat);
  brushRing.visible = false;
  brushRing.renderOrder = 999;
  scene.add(brushRing);

  gizmo = new TransformControls(camera, renderer.domElement);
  gizmo.setSpace('world');
  gizmo.addEventListener('dragging-changed', ev => {
    controls.enabled = !ev.value;
    if (ev.value) pushUndo();
  });
  gizmo.addEventListener('objectChange', () => {
    if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
  });
  const helper = gizmo.getHelper ? gizmo.getHelper() : gizmo;
  scene.add(helper);

  wirePointerEvents(renderer.domElement);

  if (resizeObs) resizeObs.disconnect();
  resizeObs = new ResizeObserver(() => {
    if (!container || !renderer) return;
    const nw = Math.max(200, container.clientWidth), nh = Math.max(200, container.clientHeight);
    camera.aspect = nw / nh;
    camera.updateProjectionMatrix();
    renderer.setSize(nw, nh);
  });
  resizeObs.observe(container);

  if (!animId) {
    const tick = () => {
      animId = requestAnimationFrame(tick);
      controls.update();
      renderer.render(scene, camera);
    };
    tick();
  }
}

function makeEditableGeometry(srcGeo) {
  // Convert to non-indexed or clean indexed float32 geometry with vertex colors ready for sculpting & painting
  const geo = srcGeo.clone();
  if (!geo.attributes.normal) geo.computeVertexNormals();
  const count = geo.attributes.position.count;
  if (!geo.attributes.color) {
    const cols = new Float32Array(count * 3);
    cols.fill(1.0);
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
  }
  return geo;
}

function ensureEditableMesh(m, fallbackName) {
  m.geometry = makeEditableGeometry(m.geometry);
  const oldMat = Array.isArray(m.material) ? m.material[0] : m.material;
  const mat = new THREE.MeshStandardMaterial({
    color: oldMat && oldMat.color ? oldMat.color.clone() : new THREE.Color(0x9ca3af),
    metalness: oldMat && typeof oldMat.metalness === 'number' ? oldMat.metalness : 0.2,
    roughness: oldMat && typeof oldMat.roughness === 'number' ? oldMat.roughness : 0.55,
    emissive: oldMat && oldMat.emissive ? oldMat.emissive.clone() : new THREE.Color(0x000000),
    map: oldMat && oldMat.map ? oldMat.map : null,
    normalMap: oldMat && oldMat.normalMap ? oldMat.normalMap : null,
    roughnessMap: oldMat && oldMat.roughnessMap ? oldMat.roughnessMap : null,
    vertexColors: true,
    wireframe: wireframeOn,
    side: THREE.DoubleSide,
  });
  m.material = mat;
  if (!m.name) m.name = fallbackName;
  return m;
}

function rebuildMeshList() {
  meshes = [];
  rootGroup.traverse(o => { if (o.isMesh && o.visible) meshes.push(o); });
  const allMeshes = [];
  rootGroup.traverse(o => { if (o.isMesh) allMeshes.push(o); });
  if (selMesh && !allMeshes.includes(selMesh)) selMesh = allMeshes[0] || null;
  if (!selMesh && allMeshes.length) selMesh = allMeshes[0];
  syncGizmoAttachment();
  if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
}

function syncGizmoAttachment() {
  if (!gizmo) return;
  let inScene = false;
  for (let p = selMesh; p; p = p.parent) { if (p === scene) { inScene = true; break; } }
  if (studioMode === 'object' && selMesh && selMesh.visible && inScene) {
    gizmo.attach(selMesh);
  } else {
    gizmo.detach();
  }
}

function snapshotScene() {
  const arr = [];
  rootGroup.traverse(o => {
    if (!o.isMesh) return;
    arr.push({
      uuid: o.uuid,
      name: o.name,
      visible: o.visible,
      pos: o.position.toArray(),
      rot: [o.rotation.x, o.rotation.y, o.rotation.z],
      scale: o.scale.toArray(),
      positions: new Float32Array(o.geometry.attributes.position.array),
      colors: new Float32Array(o.geometry.attributes.color.array),
      index: o.geometry.index ? new Uint32Array(o.geometry.index.array) : null,
      matColor: o.material.color.getHex(),
      metalness: o.material.metalness,
      roughness: o.material.roughness,
      emissive: o.material.emissive.getHex(),
    });
  });
  return arr;
}

function pushUndo() {
  undoStack.push(snapshotScene());
  if (undoStack.length > 30) undoStack.shift();
  redoStack = [];
}

function applySnapshot(snap) {
  if (!snap) return;
  const byUuid = {};
  rootGroup.traverse(o => { if (o.isMesh) byUuid[o.uuid] = o; });
  // Remove meshes not in snap
  for (const m of Object.values(byUuid)) {
    if (!snap.some(s => s.uuid === m.uuid)) rootGroup.remove(m);
  }
  for (const s of snap) {
    let m = byUuid[s.uuid];
    if (!m) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(s.positions), 3));
      geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(s.colors), 3));
      if (s.index) geo.setIndex(new THREE.BufferAttribute(new Uint32Array(s.index), 1));
      geo.computeVertexNormals();
      m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: s.matColor, metalness: s.metalness, roughness: s.roughness, emissive: s.emissive, vertexColors: true, wireframe: wireframeOn, side: THREE.DoubleSide }));
      m.uuid = s.uuid;
      m.name = s.name;
      m.visible = s.visible;
      m.position.fromArray(s.pos);
      m.rotation.set(s.rot[0], s.rot[1], s.rot[2]);
      m.scale.fromArray(s.scale);
      rootGroup.add(m);
    } else {
      m.name = s.name;
      m.visible = s.visible;
      m.position.fromArray(s.pos);
      m.rotation.set(s.rot[0], s.rot[1], s.rot[2]);
      m.scale.fromArray(s.scale);
      m.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(s.positions), 3));
      m.geometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(s.colors), 3));
      if (s.index) m.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(s.index), 1));
      else m.geometry.setIndex(null);
      m.geometry.computeVertexNormals();
      m.geometry.computeBoundingSphere();
      m.material.color.setHex(s.matColor);
      m.material.metalness = s.metalness;
      m.material.roughness = s.roughness;
      m.material.emissive.setHex(s.emissive);
    }
  }
  rebuildMeshList();
}

// --- True Midpoint 4x Triangle Subdivision (Turns any boxy mesh into smooth high-res sculptable clay!) ---
function subdivideMesh(mesh, recordUndo = true) {
  if (!mesh || !mesh.geometry) return;
  const g = mesh.geometry;
  const posAttr = g.attributes.position;
  const colAttr = g.attributes.color;
  const uvAttr = g.attributes.uv;
  const idx = g.index ? g.index.array : null;
  const triCount = idx ? idx.length / 3 : posAttr.count / 3;
  if (triCount > 45000) { if (recordUndo) alert('Mesh is already high-resolution (' + Math.round(triCount) + ' tris)!'); return; }

  if (recordUndo) pushUndo();
  const newPos = [], newCol = [], newUv = [];
  const getV = i => [posAttr.getX(i), posAttr.getY(i), posAttr.getZ(i)];
  const getC = i => colAttr ? [colAttr.getX(i), colAttr.getY(i), colAttr.getZ(i)] : [1, 1, 1];
  const getU = i => uvAttr ? [uvAttr.getX(i), uvAttr.getY(i)] : [0, 0];
  const mid = (a, b) => a.map((v, k) => (v + b[k]) * 0.5);
  const pushTri = (pA, pB, pC, cA, cB, cC, uA, uB, uC) => {
    newPos.push(...pA, ...pB, ...pC);
    newCol.push(...cA, ...cB, ...cC);
    newUv.push(...uA, ...uB, ...uC);
  };

  for (let t = 0; t < triCount; t++) {
    const i0 = idx ? idx[t * 3] : t * 3;
    const i1 = idx ? idx[t * 3 + 1] : t * 3 + 1;
    const i2 = idx ? idx[t * 3 + 2] : t * 3 + 2;
    const p0 = getV(i0), p1 = getV(i1), p2 = getV(i2);
    const c0 = getC(i0), c1 = getC(i1), c2 = getC(i2);
    const u0 = getU(i0), u1 = getU(i1), u2 = getU(i2);
    const p01 = mid(p0, p1), p12 = mid(p1, p2), p20 = mid(p2, p0);
    const c01 = mid(c0, c1), c12 = mid(c1, c2), c20 = mid(c2, c0);
    const u01 = mid(u0, u1), u12 = mid(u1, u2), u20 = mid(u2, u0);
    pushTri(p0, p01, p20, c0, c01, c20, u0, u01, u20);
    pushTri(p01, p1, p12, c01, c1, c12, u01, u1, u12);
    pushTri(p20, p12, p2, c20, c12, c2, u20, u12, u2);
    pushTri(p01, p12, p20, c01, c12, c20, u01, u12, u20);
  }
  const ng = new THREE.BufferGeometry();
  ng.setAttribute('position', new THREE.Float32BufferAttribute(newPos, 3));
  ng.setAttribute('color', new THREE.Float32BufferAttribute(newCol, 3));
  ng.setAttribute('uv', new THREE.Float32BufferAttribute(newUv, 2));
  ng.computeVertexNormals();
  mesh.geometry.dispose();
  mesh.geometry = ng;
  rebuildMeshList();
}

// --- Real-Time 60 FPS 3D Sculpt & Surface Paint Brush Engine ---
function applyBrushAtHit(hit, modeKind, isShift) {
  const mesh = hit.object;
  if (!mesh || !mesh.isMesh) return;
  const invMat = new THREE.Matrix4().copy(mesh.matrixWorld).invert();
  const localHit = hit.point.clone().applyMatrix4(invMat);
  const worldNormal = hit.face ? hit.face.normal.clone().transformDirection(mesh.matrixWorld).normalize() : new THREE.Vector3(0, 1, 0);
  const localNormal = worldNormal.clone().transformDirection(invMat).normalize();

  const centers = [{ pt: localHit, nor: localNormal }];
  if (symX) {
    const mirWorld = hit.point.clone(); mirWorld.x *= -1;
    const mirNor = worldNormal.clone(); mirNor.x *= -1;
    centers.push({ pt: mirWorld.applyMatrix4(invMat), nor: mirNor.transformDirection(invMat).normalize() });
  }

  const pos = mesh.geometry.attributes.position;
  const col = mesh.geometry.attributes.color;
  const count = pos.count;
  const scaleAvg = (Math.abs(mesh.scale.x) + Math.abs(mesh.scale.y) + Math.abs(mesh.scale.z)) / 3 || 1;
  const radLocal = brushRadius / scaleAvg;
  const r2 = radLocal * radLocal;
  const v = new THREE.Vector3();

  if (modeKind === 'paint') {
    // Bake non-white material albedo into vertex colors once so any paint color shows up vividly!
    if (mesh.material && mesh.material.color && mesh.material.color.getHex() !== 0xffffff) {
      const mc = mesh.material.color;
      for (let i = 0; i < count; i++) {
        col.setXYZ(i, col.getX(i) * mc.r, col.getY(i) * mc.g, col.getZ(i) * mc.b);
      }
      mesh.material.color.setHex(0xffffff);
    }
    for (const c of centers) {
      for (let i = 0; i < count; i++) {
        v.fromBufferAttribute(pos, i);
        const d2 = v.distanceToSquared(c.pt);
        if (d2 >= r2) continue;
        const t = 1.0 - Math.sqrt(d2) / radLocal;
        const w = t * t * Math.min(1.0, brushStrength * 0.85);
        col.setXYZ(
          i,
          THREE.MathUtils.lerp(col.getX(i), paintColor.r, w),
          THREE.MathUtils.lerp(col.getY(i), paintColor.g, w),
          THREE.MathUtils.lerp(col.getZ(i), paintColor.b, w),
        );
      }
    }
    col.needsUpdate = true;
    return;
  }

  // Sculpt mode
  const activeBrush = isShift ? 'smooth' : sculptBrush;
  const step = brushStrength * 0.032 / scaleAvg;

  for (const c of centers) {
    if (activeBrush === 'smooth' || activeBrush === 'flatten') {
      // Compute local weighted average centroid
      const avg = new THREE.Vector3();
      let wSum = 0;
      for (let i = 0; i < count; i++) {
        v.fromBufferAttribute(pos, i);
        const d2 = v.distanceToSquared(c.pt);
        if (d2 >= r2) continue;
        const t = 1.0 - Math.sqrt(d2) / radLocal;
        avg.addScaledVector(v, t);
        wSum += t;
      }
      if (wSum > 0) avg.divideScalar(wSum);
      for (let i = 0; i < count; i++) {
        v.fromBufferAttribute(pos, i);
        const d2 = v.distanceToSquared(c.pt);
        if (d2 >= r2) continue;
        const t = 1.0 - Math.sqrt(d2) / radLocal;
        const w = t * t * brushStrength * 0.35;
        if (activeBrush === 'smooth') {
          v.lerp(avg, w);
        } else {
          // Project onto tangent plane through c.pt
          const distToPlane = v.clone().sub(c.pt).dot(c.nor);
          v.addScaledVector(c.nor, -distToPlane * w * 1.4);
        }
        pos.setXYZ(i, v.x, v.y, v.z);
      }
    } else if (activeBrush === 'pinch') {
      for (let i = 0; i < count; i++) {
        v.fromBufferAttribute(pos, i);
        const d2 = v.distanceToSquared(c.pt);
        if (d2 >= r2) continue;
        const t = 1.0 - Math.sqrt(d2) / radLocal;
        const w = t * t * brushStrength * 0.22;
        v.lerp(c.pt, w);
        pos.setXYZ(i, v.x, v.y, v.z);
      }
    } else {
      // clay (inflate outward) or carve (dent inward)
      const dir = (activeBrush === 'carve') ? -1 : 1;
      for (let i = 0; i < count; i++) {
        v.fromBufferAttribute(pos, i);
        const d2 = v.distanceToSquared(c.pt);
        if (d2 >= r2) continue;
        const t = 1.0 - Math.sqrt(d2) / radLocal;
        const falloff = t * t * (3 - 2 * t);
        v.addScaledVector(c.nor, dir * step * falloff);
        pos.setXYZ(i, v.x, v.y, v.z);
      }
    }
  }
  pos.needsUpdate = true;
  mesh.geometry.computeVertexNormals();
  mesh.geometry.computeBoundingSphere();
}

function updatePointer(e, dom) {
  const r = dom.getBoundingClientRect();
  pointer.x = ((e.clientX - r.left) / r.width) * 2 - 1;
  pointer.y = -((e.clientY - r.top) / r.height) * 2 + 1;
}

function wirePointerEvents(dom) {
  dom.addEventListener('pointermove', e => {
    updatePointer(e, dom);
    raycaster.setFromCamera(pointer, camera);

    if (isSculpting && studioMode === 'sculpt' && sculptBrush === 'grab' && grabTargetMesh && grabOrigPositions) {
      const curWorld = new THREE.Vector3();
      if (raycaster.ray.intersectPlane(grabPlane, curWorld)) {
        const deltaWorld = curWorld.clone().sub(grabStartWorld);
        const invRot = new THREE.Matrix4().copy(grabTargetMesh.matrixWorld).invert();
        const zeroLocal = new THREE.Vector3(0, 0, 0).applyMatrix4(invRot);
        const deltaLocal = deltaWorld.clone().applyMatrix4(invRot).sub(zeroLocal);
        const deltaMir = deltaWorld.clone(); deltaMir.x *= -1;
        const deltaLocalMir = deltaMir.applyMatrix4(invRot).sub(zeroLocal);

        const pos = grabTargetMesh.geometry.attributes.position;
        for (let i = 0; i < pos.count; i++) {
          const w1 = grabWeights[i * 2], w2 = grabWeights[i * 2 + 1];
          if (w1 > 0 || w2 > 0) {
            pos.setXYZ(
              i,
              grabOrigPositions[i * 3] + deltaLocal.x * w1 + deltaLocalMir.x * w2,
              grabOrigPositions[i * 3 + 1] + deltaLocal.y * w1 + deltaLocalMir.y * w2,
              grabOrigPositions[i * 3 + 2] + deltaLocal.z * w1 + deltaLocalMir.z * w2,
            );
          }
        }
        pos.needsUpdate = true;
        grabTargetMesh.geometry.computeVertexNormals();
      }
      return;
    }

    const hits = raycaster.intersectObjects(meshes, false);
    if (studioMode !== 'object' && hits.length) {
      const h = hits[0];
      brushRing.visible = true;
      brushRing.position.copy(h.point);
      const wn = h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld).normalize() : new THREE.Vector3(0, 1, 0);
      brushRing.position.addScaledVector(wn, 0.004);
      brushRing.lookAt(brushRing.position.clone().add(wn));
      brushRing.scale.setScalar(brushRadius);
      brushRing.material.color.setHex(studioMode === 'paint' ? paintColor.getHex() : (sculptBrush === 'carve' ? 0xf87171 : 0x38bdf8));
      if (isSculpting) applyBrushAtHit(h, studioMode, e.shiftKey);
    } else {
      brushRing.visible = false;
    }
  });

  dom.addEventListener('pointerdown', e => {
    if (e.button !== 0) return; // Left click only; right/middle drags orbit/pan
    updatePointer(e, dom);
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(meshes, false);

    if (studioMode === 'object') {
      if (gizmo && gizmo.dragging) return;
      if (hits.length) {
        selMesh = hits[0].object;
        syncGizmoAttachment();
        if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
      }
      return;
    }

    if (!hits.length) return;
    isSculpting = true;
    pushUndo();
    let h = hits[0];
    selMesh = h.object;

    // Auto-subdivide low-poly meshes (like a 24-vert cube) so Sculpt & 3D Paint work immediately on the first stroke!
    if (selMesh.geometry && selMesh.geometry.attributes.position.count < 300) {
      while (selMesh.geometry.attributes.position.count < 1200) {
        subdivideMesh(selMesh, false);
      }
      const rehits = raycaster.intersectObject(selMesh, false);
      if (rehits.length) h = rehits[0];
    }

    if (studioMode === 'sculpt' && sculptBrush === 'grab') {
      grabTargetMesh = h.object;
      grabStartWorld.copy(h.point);
      const camDir = new THREE.Vector3();
      camera.getWorldDirection(camDir);
      grabPlane.setFromNormalAndCoplanarPoint(camDir.negate(), h.point);
      const pos = grabTargetMesh.geometry.attributes.position;
      grabOrigPositions = new Float32Array(pos.array);
      grabWeights = new Float32Array(pos.count * 2);
      const invMat = new THREE.Matrix4().copy(grabTargetMesh.matrixWorld).invert();
      const c1 = h.point.clone().applyMatrix4(invMat);
      const mirW = h.point.clone(); mirW.x *= -1;
      const c2 = mirW.applyMatrix4(invMat);
      const sc = (Math.abs(grabTargetMesh.scale.x) + Math.abs(grabTargetMesh.scale.y) + Math.abs(grabTargetMesh.scale.z)) / 3 || 1;
      const radL = brushRadius / sc, r2 = radL * radL;
      const v = new THREE.Vector3();
      for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i);
        const d1 = v.distanceToSquared(c1);
        if (d1 < r2) { const t = 1 - Math.sqrt(d1) / radL; grabWeights[i * 2] = t * t * (3 - 2 * t) * Math.min(1, brushStrength * 1.5); }
        if (symX) {
          const d2 = v.distanceToSquared(c2);
          if (d2 < r2) { const t = 1 - Math.sqrt(d2) / radL; grabWeights[i * 2 + 1] = t * t * (3 - 2 * t) * Math.min(1, brushStrength * 1.5); }
        }
      }
    } else {
      applyBrushAtHit(h, studioMode, e.shiftKey);
    }
  });

  window.addEventListener('pointerup', () => {
    if (isSculpting) {
      isSculpting = false;
      grabTargetMesh = null; grabOrigPositions = null; grabWeights = null;
      if (controls) controls.enabled = true;
    }
  });
}

// --- Public API Exposed to advanced_edit.js ---
window.Edit3DStudio = {
  async load(mountEl, asset, callbacks) {
    window.Edit3DCallbacks = callbacks || {};
    activeAsset = asset;
    ensureThree(mountEl);
    undoStack = []; redoStack = [];
    while (rootGroup.children.length) rootGroup.remove(rootGroup.children[0]);
    selMesh = null;

    const url = `/output/${asset.id}/${asset.files.glb}?t=${Date.now()}`;
    const loader = new GLTFLoader();
    await new Promise((resolve, reject) => {
      loader.load(url, gltf => {
        let idx = 0;
        const found = [];
        gltf.scene.updateMatrixWorld(true);
        gltf.scene.traverse(o => { if (o.isMesh) found.push(o); });
        for (const m of found) {
          const clone = m.clone();
          // Bake world transform into mesh transform so every part is a direct child of rootGroup
          const pos = new THREE.Vector3(), quat = new THREE.Quaternion(), scl = new THREE.Vector3();
          m.matrixWorld.decompose(pos, quat, scl);
          clone.position.copy(pos);
          clone.quaternion.copy(quat);
          clone.scale.copy(scl);
          ensureEditableMesh(clone, m.name || `part_${idx}`);
          rootGroup.add(clone);
          idx++;
        }
        // Frame camera nicely on model
        const box = new THREE.Box3().setFromObject(rootGroup);
        if (!box.isEmpty()) {
          const ctr = box.getCenter(new THREE.Vector3());
          const sz = box.getSize(new THREE.Vector3());
          const d = Math.max(sz.x, sz.y, sz.z, 0.5) * 1.9;
          controls.target.copy(ctr);
          camera.position.set(ctr.x + d * 0.75, ctr.y + d * 0.45, ctr.z + d);
          controls.update();
        }
        rebuildMeshList();
        resolve();
      }, undefined, reject);
    });
  },

  setMode(m) {
    studioMode = m;
    if (brushRing) brushRing.visible = false;
    if (controls) {
      if (m === 'sculpt' || m === 'paint') {
        // Left-drag sculpts/paints cleanly without OrbitControls stealing the drag; Right-drag orbits!
        controls.mouseButtons = { LEFT: null, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.ROTATE };
      } else {
        controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
      }
    }
    syncGizmoAttachment();
  },
  setGizmoTool(t) { if (gizmo) gizmo.setMode(t); },
  setSnap(on) {
    snapOn = !!on;
    if (gizmo) {
      gizmo.setTranslationSnap(snapOn ? 0.05 : null);
      gizmo.setRotationSnap(snapOn ? THREE.MathUtils.degToRad(15) : null);
      gizmo.setScaleSnap(snapOn ? 0.1 : null);
    }
  },
  setSculptBrush(b) { sculptBrush = b; },
  setBrushRadius(r) { brushRadius = Math.max(0.02, Math.min(0.8, parseFloat(r) || 0.16)); },
  setBrushStrength(s) { brushStrength = Math.max(0.05, Math.min(1.0, parseFloat(s) || 0.35)); },
  setSymX(on) { symX = !!on; },
  setPaintColor(hex) { paintColor.set(hex); },
  setWireframe(on) {
    wireframeOn = !!on;
    rootGroup.traverse(o => { if (o.isMesh && o.material) o.material.wireframe = wireframeOn; });
  },
  setCamera(preset) {
    if (!rootGroup) return;
    const box = new THREE.Box3().setFromObject(rootGroup);
    const ctr = box.isEmpty() ? new THREE.Vector3(0, 0.6, 0) : box.getCenter(new THREE.Vector3());
    const sz = box.isEmpty() ? new THREE.Vector3(1, 1, 1) : box.getSize(new THREE.Vector3());
    const d = Math.max(sz.x, sz.y, sz.z, 0.5) * 1.9;
    controls.target.copy(ctr);
    if (preset === 'front') camera.position.set(ctr.x, ctr.y, ctr.z + d);
    else if (preset === 'side') camera.position.set(ctr.x + d, ctr.y, ctr.z);
    else if (preset === 'top') camera.position.set(ctr.x, ctr.y + d * 1.2, ctr.z + 0.01);
    else camera.position.set(ctr.x + d * 0.75, ctr.y + d * 0.45, ctr.z + d);
    controls.update();
  },

  getParts() {
    const out = [];
    rootGroup.traverse(o => {
      if (!o.isMesh) return;
      out.push({
        uuid: o.uuid,
        name: o.name || 'part',
        visible: o.visible,
        selected: o === selMesh,
        verts: o.geometry.attributes.position.count,
        tris: Math.round((o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3),
        colorHex: '#' + o.material.color.getHexString(),
        metalness: o.material.metalness,
        roughness: o.material.roughness,
        emissive: o.material.emissive.getHex() > 0,
      });
    });
    return out;
  },

  selectPart(uuid) {
    rootGroup.traverse(o => { if (o.isMesh && o.uuid === uuid) selMesh = o; });
    syncGizmoAttachment();
    if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
  },

  toggleHide(uuid) {
    rootGroup.traverse(o => { if (o.isMesh && o.uuid === uuid) o.visible = !o.visible; });
    rebuildMeshList();
  },

  addPrimitive(kind) {
    pushUndo();
    let geo;
    if (kind === 'sphere') geo = new THREE.SphereGeometry(0.28, 28, 20);
    else if (kind === 'capsule') geo = new THREE.CapsuleGeometry(0.14, 0.34, 10, 20);
    else if (kind === 'cylinder') geo = new THREE.CylinderGeometry(0.16, 0.16, 0.55, 24, 6);
    else if (kind === 'cone') geo = new THREE.ConeGeometry(0.22, 0.5, 24, 4);
    else if (kind === 'torus') geo = new THREE.TorusGeometry(0.24, 0.08, 16, 28);
    else if (kind === 'plane') geo = new THREE.PlaneGeometry(0.7, 0.7, 12, 12);
    else geo = new THREE.BoxGeometry(0.42, 0.42, 0.42, 6, 6, 6);
    const m = ensureEditableMesh(new THREE.Mesh(geo), `${kind}_${rootGroup.children.length + 1}`);
    // Smart non-overlapping placement so newly added shapes are never buried inside the starter mesh
    const box = new THREE.Box3().setFromObject(rootGroup);
    if (!box.isEmpty()) {
      const ctr = box.getCenter(new THREE.Vector3());
      m.position.set(box.max.x + 0.34, Math.max(0.35, ctr.y), ctr.z);
    } else {
      m.position.set(0, 0.5, 0);
    }
    rootGroup.add(m);
    selMesh = m;
    rebuildMeshList();
  },

  addLathePart(name, profilePairs, segments = 24) {
    // Organic sculpted lathe profile [[radius, y], ...] for anatomical torsos, helmets, muscles, barrels
    pushUndo();
    // Default profile (barrel / vase / helmet blank) so the toolbar button works with no arguments
    if (!Array.isArray(profilePairs) || profilePairs.length < 2) {
      profilePairs = [[0.0, 0.0], [0.11, 0.0], [0.13, 0.04], [0.12, 0.14], [0.14, 0.24], [0.12, 0.33], [0.06, 0.36], [0.0, 0.36]];
    }
    const pts = profilePairs.map(([r, y]) => new THREE.Vector2(Math.max(0.0005, r), y));
    const geo = new THREE.LatheGeometry(pts, segments);
    const m = ensureEditableMesh(new THREE.Mesh(geo), name || `sculpt_${rootGroup.children.length + 1}`);
    rootGroup.add(m);
    selMesh = m;
    rebuildMeshList();
  },

  arraySelected(count = 4, offset = null) {
    // Array modifier: repeat the selected part along an axis (rails, vents, fence posts, ribs, teeth)
    if (!selMesh) return alert('Select a part first!');
    count = Math.max(2, Math.min(64, parseInt(count, 10) || 4));
    if (!offset) {
      const bb = new THREE.Box3().setFromObject(selMesh);
      const sz = bb.getSize(new THREE.Vector3());
      offset = [sz.x * 1.25 || 0.1, 0, 0];
    }
    pushUndo();
    const base = selMesh;
    for (let i = 1; i < count; i++) {
      const c = base.clone();
      c.geometry = base.geometry.clone();
      c.material = Array.isArray(base.material) ? base.material.map(m => m.clone()) : base.material.clone();
      c.position.set(base.position.x + offset[0] * i, base.position.y + offset[1] * i, base.position.z + offset[2] * i);
      c.name = `${base.name}_arr${i}`;
      rootGroup.add(c);
    }
    rebuildMeshList();
  },

  duplicateSelected() {
    if (!selMesh) return;
    pushUndo();
    const c = selMesh.clone();
    c.geometry = selMesh.geometry.clone();
    c.material = selMesh.material.clone();
    c.name = (selMesh.name || 'part') + '_copy';
    c.position.x += 0.2;
    rootGroup.add(c);
    selMesh = c;
    rebuildMeshList();
  },

  mirrorSelected(axis = 'x') {
    if (!selMesh) return;
    pushUndo();
    const c = selMesh.clone();
    c.geometry = selMesh.geometry.clone();
    c.material = selMesh.material.clone();
    c.name = (selMesh.name || 'part') + '_mir';
    c.position[axis] *= -1;
    // Bake mirror into vertex positions & flip triangle winding so GLB normals never turn inside-out
    const pos = c.geometry.attributes.position;
    const axisIdx = axis === 'x' ? 0 : (axis === 'y' ? 1 : 2);
    for (let i = 0; i < pos.count; i++) {
      if (axisIdx === 0) pos.setX(i, -pos.getX(i));
      else if (axisIdx === 1) pos.setY(i, -pos.getY(i));
      else pos.setZ(i, -pos.getZ(i));
    }
    if (c.geometry.index) {
      const idx = c.geometry.index.array;
      for (let i = 0; i < idx.length; i += 3) { const t = idx[i + 1]; idx[i + 1] = idx[i + 2]; idx[i + 2] = t; }
      c.geometry.index.needsUpdate = true;
    } else {
      const col = c.geometry.attributes.color;
      for (let i = 0; i < pos.count; i += 3) {
        const x1 = pos.getX(i + 1), y1 = pos.getY(i + 1), z1 = pos.getZ(i + 1);
        pos.setXYZ(i + 1, pos.getX(i + 2), pos.getY(i + 2), pos.getZ(i + 2));
        pos.setXYZ(i + 2, x1, y1, z1);
        if (col) {
          const r1 = col.getX(i + 1), g1 = col.getY(i + 1), b1 = col.getZ(i + 1);
          col.setXYZ(i + 1, col.getX(i + 2), col.getY(i + 2), col.getZ(i + 2));
          col.setXYZ(i + 2, r1, g1, b1);
        }
      }
      if (col) col.needsUpdate = true;
    }
    pos.needsUpdate = true;
    c.geometry.computeVertexNormals();
    c.geometry.computeBoundingSphere();
    rootGroup.add(c);
    selMesh = c;
    rebuildMeshList();
  },

  deleteSelected() {
    if (!selMesh || rootGroup.children.length <= 1) return alert('Keep at least 1 part in the 3D scene.');
    pushUndo();
    rootGroup.remove(selMesh);
    selMesh = null;
    rebuildMeshList();
  },

  subdivideSelected() {
    if (!selMesh) return alert('Select a part first!');
    subdivideMesh(selMesh);
  },

  smoothSelected(strength = 0.35) {
    if (!selMesh || !selMesh.geometry) return alert('Select a part first!');
    pushUndo();
    const g = selMesh.geometry;
    const pos = g.attributes.position;
    const n = pos.count;
    const acc = new Float32Array(n * 3);
    const cnt = new Float32Array(n);
    const idx = g.index ? g.index.array : null;
    const triCount = idx ? idx.length / 3 : n / 3;
    // Weld coincident vertices by rounded coords so cube/seamed edges smooth cleanly
    const keyMap = new Map();
    const weld = new Int32Array(n);
    const uniqAcc = [], uniqCnt = [];
    for (let i = 0; i < n; i++) {
      const k = `${Math.round(pos.getX(i) * 10000)},${Math.round(pos.getY(i) * 10000)},${Math.round(pos.getZ(i) * 10000)}`;
      let id = keyMap.get(k);
      if (id === undefined) { id = uniqAcc.length / 3; keyMap.set(k, id); uniqAcc.push(0, 0, 0); uniqCnt.push(0); }
      weld[i] = id;
    }
    const addEdge = (a, b) => {
      const wa = weld[a], wb = weld[b];
      uniqAcc[wa * 3] += pos.getX(b); uniqAcc[wa * 3 + 1] += pos.getY(b); uniqAcc[wa * 3 + 2] += pos.getZ(b); uniqCnt[wa]++;
      uniqAcc[wb * 3] += pos.getX(a); uniqAcc[wb * 3 + 1] += pos.getY(a); uniqAcc[wb * 3 + 2] += pos.getZ(a); uniqCnt[wb]++;
    };
    for (let t = 0; t < triCount; t++) {
      const i0 = idx ? idx[t * 3] : t * 3, i1 = idx ? idx[t * 3 + 1] : t * 3 + 1, i2 = idx ? idx[t * 3 + 2] : t * 3 + 2;
      addEdge(i0, i1); addEdge(i1, i2); addEdge(i2, i0);
    }
    for (let i = 0; i < n; i++) {
      const w = weld[i], c = uniqCnt[w];
      if (c > 0) {
        pos.setXYZ(
          i,
          pos.getX(i) * (1 - strength) + (uniqAcc[w * 3] / c) * strength,
          pos.getY(i) * (1 - strength) + (uniqAcc[w * 3 + 1] / c) * strength,
          pos.getZ(i) * (1 - strength) + (uniqAcc[w * 3 + 2] / c) * strength,
        );
      }
    }
    pos.needsUpdate = true;
    g.computeVertexNormals();
    g.computeBoundingSphere();
    rebuildMeshList();
  },

  setBoneBind(boneName) {
    if (!selMesh) return;
    const base = (selMesh.name || 'part').split('__bone_')[0];
    selMesh.name = boneName ? `${base}__bone_${boneName}` : base;
    rebuildMeshList();
  },

  extrudeSelected(dist = 0.09) {
    // Blender-style face extrude along dominant top (+Y) or front (+Z) faces with stitched side walls
    if (!selMesh || !selMesh.geometry) return alert('Select a part first!');
    pushUndo();
    const g = selMesh.geometry.index ? selMesh.geometry.toNonIndexed() : selMesh.geometry.clone();
    const pos = g.attributes.position;
    const col = g.attributes.color;
    const newPos = [], newCol = [];
    const n = pos.count;
    const v0 = new THREE.Vector3(), v1 = new THREE.Vector3(), v2 = new THREE.Vector3();
    const e1 = new THREE.Vector3(), e2 = new THREE.Vector3(), fn = new THREE.Vector3();
    const pushV = (v, c) => { newPos.push(v.x, v.y, v.z); newCol.push(c[0], c[1], c[2]); };
    for (let i = 0; i < n; i += 3) {
      v0.fromBufferAttribute(pos, i); v1.fromBufferAttribute(pos, i + 1); v2.fromBufferAttribute(pos, i + 2);
      const c0 = col ? [col.getX(i), col.getY(i), col.getZ(i)] : [1, 1, 1];
      const c1 = col ? [col.getX(i + 1), col.getY(i + 1), col.getZ(i + 1)] : [1, 1, 1];
      const c2 = col ? [col.getX(i + 2), col.getY(i + 2), col.getZ(i + 2)] : [1, 1, 1];
      e1.subVectors(v1, v0); e2.subVectors(v2, v0); fn.crossVectors(e1, e2).normalize();
      if (fn.y > 0.65) {
        // Extrude upward + stitch 3 side quads
        const u0 = v0.clone().addScaledVector(fn, dist);
        const u1 = v1.clone().addScaledVector(fn, dist);
        const u2 = v2.clone().addScaledVector(fn, dist);
        pushV(u0, c0); pushV(u1, c1); pushV(u2, c2);
        const stitch = (a, b, ua, ub, ca, cb) => {
          pushV(a, ca); pushV(b, cb); pushV(ub, cb);
          pushV(a, ca); pushV(ub, cb); pushV(ua, ca);
        };
        stitch(v0, v1, u0, u1, c0, c1);
        stitch(v1, v2, u1, u2, c1, c2);
        stitch(v2, v0, u2, u0, c2, c0);
      } else {
        pushV(v0, c0); pushV(v1, c1); pushV(v2, c2);
      }
    }
    const ng = new THREE.BufferGeometry();
    ng.setAttribute('position', new THREE.Float32BufferAttribute(newPos, 3));
    ng.setAttribute('color', new THREE.Float32BufferAttribute(newCol, 3));
    ng.computeVertexNormals();
    ng.computeBoundingSphere();
    selMesh.geometry.dispose();
    selMesh.geometry = ng;
    rebuildMeshList();
  },

  bevelSelected() {
    // Subdivide + controlled edge-chamfer smooth pass (turns hard 90-deg edges into sleek beveled PS3 hard-surface plates!)
    if (!selMesh) return alert('Select a part first!');
    subdivideMesh(selMesh, true);
    this.smoothSelected(0.28);
  },

  carveBooleanSelected() {
    // Carve a recessed groove / pocket into the center of the selected part (useful for ejection ports & armor vents!)
    if (!selMesh || !selMesh.geometry) return alert('Select a part first!');
    if (selMesh.geometry.attributes.position.count < 300) subdivideMesh(selMesh, true);
    else pushUndo();
    const g = selMesh.geometry;
    g.computeBoundingBox();
    const ctr = g.boundingBox.getCenter(new THREE.Vector3());
    const sz = g.boundingBox.getSize(new THREE.Vector3());
    const rad = Math.max(0.05, Math.min(sz.x, sz.y, sz.z) * 0.45);
    const pos = g.attributes.position;
    const v = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) {
      v.fromBufferAttribute(pos, i);
      const d = v.distanceTo(ctr);
      if (d < rad) {
        const t = 1 - d / rad;
        v.lerp(ctr, t * t * 0.42);
        pos.setXYZ(i, v.x, v.y, v.z);
      }
    }
    pos.needsUpdate = true;
    g.computeVertexNormals();
    g.computeBoundingSphere();
    rebuildMeshList();
  },

  groundModel() {
    pushUndo();
    const box = new THREE.Box3().setFromObject(rootGroup);
    if (!box.isEmpty()) {
      const dy = -box.min.y;
      for (const ch of rootGroup.children) ch.position.y += dy;
    }
    rebuildMeshList();
  },

  renameSelected(name) {
    if (!selMesh || !name.trim()) return;
    selMesh.name = name.trim();
    rebuildMeshList();
  },

  setSelectedTransform(pos, rotDeg, scale) {
    if (!selMesh) return;
    if (pos) selMesh.position.set(pos[0], pos[1], pos[2]);
    if (rotDeg) selMesh.rotation.set(THREE.MathUtils.degToRad(rotDeg[0]), THREE.MathUtils.degToRad(rotDeg[1]), THREE.MathUtils.degToRad(rotDeg[2]));
    if (scale) selMesh.scale.set(scale[0], scale[1], scale[2]);
    selMesh.updateMatrixWorld(true);
    if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
  },

  setMaterial(colorHex, metalness, roughness, emissiveOn) {
    if (!selMesh) return;
    const now = Date.now();
    if (!this._lastMatUndo || now - this._lastMatUndo > 650) { pushUndo(); }
    this._lastMatUndo = now;
    selMesh.material.color.set(colorHex);
    selMesh.material.metalness = parseFloat(metalness);
    selMesh.material.roughness = parseFloat(roughness);
    selMesh.material.emissive.set(emissiveOn ? colorHex : 0x000000);
    if (window.Edit3DCallbacks && window.Edit3DCallbacks.onPartsChanged) window.Edit3DCallbacks.onPartsChanged();
  },

  getSelectedDigest() {
    if (!selMesh || !selMesh.geometry) return null;
    const p = selMesh.geometry.attributes.position.array;
    const c = selMesh.geometry.attributes.color.array;
    let pSum = 0, cSum = 0;
    for (let i = 0; i < p.length; i++) pSum += p[i] * ((i % 7) + 1);
    for (let i = 0; i < c.length; i++) cSum += c[i] * ((i % 5) + 1);
    return { verts: selMesh.geometry.attributes.position.count, pSum: Math.round(pSum * 1000) / 1000, cSum: Math.round(cSum * 1000) / 1000 };
  },

  undo() {
    if (!undoStack.length) return;
    redoStack.push(snapshotScene());
    applySnapshot(undoStack.pop());
  },
  redo() {
    if (!redoStack.length) return;
    undoStack.push(snapshotScene());
    applySnapshot(redoStack.pop());
  },

  async exportAndSave(saveAsNew = false) {
    if (!activeAsset || !rootGroup) return null;
    // Temporarily disable wireframe for clean GLB export
    const prevWire = wireframeOn;
    this.setWireframe(false);

    // CRITICAL: Bake every part's world transform (position/rotation/scale) directly into its vertex buffer
    // so rigging (rig_3d.py), animation, and external engines NEVER collapse multi-part nodes to (0,0,0)!
    rootGroup.updateMatrixWorld(true);
    const exportGroup = new THREE.Group();
    exportGroup.name = 'CodeForgeBakedExport';
    const tempGeos = [];
    rootGroup.traverse(o => {
      if (!o.isMesh || !o.visible) return;
      const g = o.geometry.clone();
      g.applyMatrix4(o.matrixWorld);
      g.computeVertexNormals();
      g.computeBoundingBox();
      g.computeBoundingSphere();
      tempGeos.push(g);
      const baked = new THREE.Mesh(g, o.material);
      baked.name = o.name || 'part';
      exportGroup.add(baked);
    });

    const exporter = new GLTFExporter();
    const arrayBuf = await new Promise((resolve, reject) => {
      exporter.parse(exportGroup, res => resolve(res), err => reject(err), { binary: true });
    });
    for (const g of tempGeos) g.dispose();
    if (prevWire) this.setWireframe(true);

    // Encode ArrayBuffer to base64
    const bytes = new Uint8Array(arrayBuf);
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    const b64 = btoa(bin);
    const newName = saveAsNew ? prompt('Name for your new sculpted 3D asset:', activeAsset.spec.filename_slug + '_sculpt') : null;
    if (saveAsNew && !newName) return null;

    const r = await fetch('/api/edit/3d/save-glb', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_id: activeAsset.id, glb_base64: b64, save_as_new: saveAsNew, new_name: newName }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Save GLB failed');
    activeAsset = d;
    return d;
  },
};
