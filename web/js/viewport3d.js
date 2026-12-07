let THREE, OrbitControls, GLTFLoader, TransformControls, renderer, scene, camera, controls, gizmo, currentModel, mixer, clock, skelHelper, mainGrid;
    let clips = [], activeClipIdx = 0, activeAction = null, wireframeOn = false, autoRotateOn = true, playingAnim = true, showSkel = false;
    let physMode = false, physProfile = null, physState = null, physGroup = null, keysDown = {};
    let poseEditMode = false, jointHandles = [], selectedBoneObj = null, gizmoMode = 'rotate', raycaster = null, pointerVec = null;
let skelEditGroup = null, skelEditHandles = [], skelEditLines = [], skelEditBonesRef = null, skelEditCallbacks = null, skelSelectedHandle = null, placeBoneCallback = null;

    window.addEventListener('keydown', e => {
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      keysDown[e.code] = true;
      if (physMode) {
        if (['Space', 'KeyW', 'KeyA', 'KeyS', 'KeyD', 'KeyF', 'KeyR'].includes(e.code)) e.preventDefault();
        if (e.code === 'KeyR' && physProfile) window.startPhysicsSandbox(physProfile);
        if ((e.code === 'Space' || e.code === 'KeyF') && physState) physState.triggerOnce = e.code;
      }
    });
    window.addEventListener('keyup', e => { keysDown[e.code] = false; });

    try {
      THREE = await import('three');
      ({ OrbitControls } = await import('three/addons/controls/OrbitControls.js'));
      ({ GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js'));
      ({ TransformControls } = await import('three/addons/controls/TransformControls.js'));
      clock = new THREE.Clock();
      raycaster = new THREE.Raycaster();
      pointerVec = new THREE.Vector2();
      window.__threeReady = true;
    } catch { window.__threeReady = false; }

    function updatePhysicsSandbox(dt) {
      if (!physMode || !currentModel || !physState || !physProfile) return;
      const hud = document.getElementById('physics-hud');
      const ptype = physProfile.physics_type || 'prop';
      const stepDt = Math.min(dt, 0.05);

      // Update transient particles/projectiles/shells/debris
      for (let i = physState.fx.length - 1; i >= 0; i--) {
        const p = physState.fx[i];
        p.life -= stepDt;
        if (p.life <= 0) {
          if (physGroup) physGroup.remove(p.obj);
          if (p.obj.geometry) p.obj.geometry.dispose();
          if (p.obj.material) p.obj.material.dispose();
          physState.fx.splice(i, 1);
          continue;
        }
        if (p.vel) {
          p.vel.y -= (p.grav ?? 9.81) * stepDt;
          p.obj.position.addScaledVector(p.vel, stepDt);
          if (p.floorBounce && p.obj.position.y < 0.03) {
            p.obj.position.y = 0.03;
            p.vel.y = Math.abs(p.vel.y) * 0.45;
            p.vel.x *= 0.78; p.vel.z *= 0.78;
          }
        }
        if (p.spin) { p.obj.rotation.x += p.spin.x * stepDt; p.obj.rotation.z += p.spin.z * stepDt; }
      }

      if (ptype === 'vehicle_raycast') {
        const veh = physProfile.vehicle || {};
        const mass = (physProfile.rigid_body && physProfile.rigid_body.mass_kg) || 1350;
        const accel = ((veh.max_engine_torque_nm || 2200) / mass) * 5.2;
        const maxSteer = ((veh.max_steer_deg || 30) * Math.PI) / 180;
        const drifting = !!keysDown['Space'];

        const thr = (keysDown['KeyW'] ? 1 : 0) - (keysDown['KeyS'] ? 0.75 : 0);
        const str = (keysDown['KeyA'] ? 1 : 0) - (keysDown['KeyD'] ? 1 : 0);

        physState.steer += (str * maxSteer - physState.steer) * Math.min(1, stepDt * 9);
        physState.speed += thr * accel * stepDt;
        physState.speed *= Math.pow(drifting ? 0.42 : 0.72, stepDt);
        if (Math.abs(physState.speed) < 0.04 && !thr) physState.speed = 0;

        const turnRate = physState.steer * (physState.speed * 0.55) * (drifting ? 1.55 : 1.0);
        physState.heading += turnRate * stepDt;
        const slipYaw = drifting ? -str * Math.min(0.42, Math.abs(physState.speed) * 0.06) : 0;

        physState.pos.x -= Math.sin(physState.heading) * physState.speed * stepDt;
        physState.pos.z -= Math.cos(physState.heading) * physState.speed * stepDt;
        // Wrap arena cleanly at +-11m
        if (Math.abs(physState.pos.x) > 11) physState.pos.x *= -0.92;
        if (Math.abs(physState.pos.z) > 11) physState.pos.z *= -0.92;

        // Suspension bounce + pitch/roll
        physState.wheelSpin -= (physState.speed / Math.max(0.2, veh.wheel_radius || 0.32)) * stepDt;
        const suspBob = Math.sin(performance.now() * 0.018) * Math.min(0.025, Math.abs(physState.speed) * 0.004);
        const pitch = -thr * 0.045;
        const roll = str * Math.min(0.11, Math.abs(physState.speed) * 0.018) * (drifting ? 1.5 : 1.0);

        currentModel.position.set(physState.pos.x, physState.baseY + Math.max(0, suspBob), physState.pos.z);
        currentModel.rotation.set(pitch, physState.heading + slipYaw, roll);

        // Spin & steer real vehicle bones if rigged!
        for (const [bname, bone] of Object.entries(physState.bones)) {
          if (bname.startsWith('wheel_')) {
            const isFront = bname.includes('_fl') || bname.includes('_fr');
            bone.rotation.set(physState.wheelSpin, isFront ? physState.steer : 0, 0);
          }
        }
        if (drifting && Math.abs(physState.speed) > 2.2 && Math.random() < 0.55) {
          const spk = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 0.08), new THREE.MeshBasicMaterial({ color: 0xfbbf24 }));
          spk.position.set(physState.pos.x + (Math.random()-0.5)*0.7, 0.06, physState.pos.z + (Math.random()-0.5)*0.7);
          physGroup.add(spk);
          physState.fx.push({ obj: spk, life: 0.35, vel: new THREE.Vector3((Math.random()-0.5)*1.2, 1.1, (Math.random()-0.5)*1.2), grav: 6.0 });
        }
        // Smooth chase cam
        controls.target.lerp(new THREE.Vector3(physState.pos.x, 0.45, physState.pos.z), 0.14);
        const kmh = Math.round(Math.abs(physState.speed) * 14);
        hud.innerHTML = `<b>🚗 Vehicle Sandbox</b> · <b>${kmh} km/h</b> ${drifting ? '🔥 DRIFT' : ''}<br/>WASD: Drive &amp; Steer · Space: Handbrake Drift · R: Reset`;

      } else if (ptype === 'weapon_ballistics') {
        const bal = physProfile.ballistics || {};
        if (physState.triggerOnce === 'Space' || physState.triggerOnce === 'KeyF') {
          physState.triggerOnce = null;
          physState.shots++;
          physState.recoilZ = Math.min(0.24, ((bal.recoil_impulse && bal.recoil_impulse[2]) || 5) * 0.022);
          physState.recoilPitch = (((bal.recoil_pitch_deg || 10) * Math.PI) / 180);
          // Play shoot clip if available
          const shootIdx = clips.findIndex(c => /shoot|fire|blast|attack/i.test(c.name));
          if (shootIdx >= 0) window.play3DClip(shootIdx);
          if (window.triggerProceduralSandboxSfx) window.triggerProceduralSandboxSfx('shot');

          // Muzzle flash light
          const flash = new THREE.PointLight(0xffb74d, 6, 4);
          flash.position.set(0, 0.65, -0.85);
          physGroup.add(flash);
          physState.fx.push({ obj: flash, life: 0.07 });

          // Pellets / Tracers + Target hit detection
          const pellets = bal.pellets_per_shot || 1;
          const spreadRad = ((bal.spread_deg || 2.0) * Math.PI) / 180;
          for (let p = 0; p < pellets; p++) {
            const tr = new THREE.Mesh(new THREE.SphereGeometry(0.028, 6, 6), new THREE.MeshBasicMaterial({ color: 0xfef08a }));
            tr.position.set(0, 0.58, -0.75);
            const vx = (Math.random() - 0.5) * spreadRad * 26;
            const vy = (Math.random() - 0.5) * spreadRad * 26;
            physGroup.add(tr);
            physState.fx.push({ obj: tr, life: 0.35, vel: new THREE.Vector3(vx, vy, -22), grav: 0.5 });
          }
          // Eject brass/shotgun shell
          const sh = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, 0.06, 8), new THREE.MeshStandardMaterial({ color: pellets > 1 ? 0xdc2626 : 0xeab308, metalness: 0.6, roughness: 0.3 }));
          sh.position.set(0.08, 0.62, -0.1);
          physGroup.add(sh);
          physState.fx.push({ obj: sh, life: 1.8, vel: new THREE.Vector3(1.5 + Math.random()*0.6, 2.2, 0.3), grav: 9.81, floorBounce: true, spin: { x: 14, z: 19 } });

          // Knock down a target plate
          if (physState.targets && physState.targets.length) {
            const tgt = physState.targets[physState.shots % physState.targets.length];
            tgt.rotation.x = -1.35;
            setTimeout(() => { if (tgt) tgt.rotation.x = 0; }, 650);
          }
        }
        // Spring recovery
        physState.recoilZ *= Math.pow(0.008, stepDt);
        physState.recoilPitch *= Math.pow(0.006, stepDt);
        currentModel.position.set(physState.homePos.x, physState.homePos.y, physState.homePos.z + physState.recoilZ);
        currentModel.rotation.set(physState.recoilPitch, 0, 0);
        hud.innerHTML = `<b>🔫 Ballistics Bench</b> · Shots: <b>${physState.shots}</b> · Pellets: <b>${bal.pellets_per_shot || 1}</b><br/>Space / F: Fire Weapon · R: Reset`;

      } else if (ptype === 'character_controller') {
        const ch = physProfile.character || {};
        const spd = (keysDown['ShiftLeft'] ? (ch.sprint_speed_mps || 6.5) : (ch.walk_speed_mps || 3.2)) * 0.65;
        const mx = (keysDown['KeyD'] ? 1 : 0) - (keysDown['KeyA'] ? 1 : 0);
        const mz = (keysDown['KeyS'] ? 1 : 0) - (keysDown['KeyW'] ? 1 : 0);
        const moving = (mx !== 0 || mz !== 0);
        if (moving) {
          const len = Math.hypot(mx, mz);
          physState.pos.x += (mx / len) * spd * stepDt;
          physState.pos.z += (mz / len) * spd * stepDt;
          physState.heading = Math.atan2(mx, mz);
        }
        if (physState.triggerOnce === 'Space' && physState.grounded) {
          physState.triggerOnce = null;
          physState.vy = (ch.jump_impulse || 5.8) * 0.72;
          physState.grounded = false;
        }
        physState.vy -= 12.5 * stepDt;
        physState.pos.y += physState.vy * stepDt;
        if (physState.pos.y <= physState.baseY) { physState.pos.y = physState.baseY; physState.vy = 0; physState.grounded = true; }
        currentModel.position.copy(physState.pos);
        currentModel.rotation.set(0, physState.heading, 0);
        controls.target.lerp(new THREE.Vector3(physState.pos.x, 0.75, physState.pos.z), 0.15);
        hud.innerHTML = `<b>🏃 Character Controller</b> · ${physState.grounded ? 'Grounded' : 'Airborne'}<br/>WASD: Move · Shift: Sprint · Space: Jump · R: Reset`;

      } else {
        // Rigid-Body / Destructible Prop
        const rb = physProfile.rigid_body || {};
        const dest = physProfile.destructible || {};
        if (physState.triggerOnce === 'Space') {
          physState.triggerOnce = null;
          physState.pos.y = 2.1;
          physState.vel.set((Math.random()-0.5)*1.2, 1.5, (Math.random()-0.5)*1.2);
          physState.angVel.set(3.5, 2.0, 2.8);
        } else if (physState.triggerOnce === 'KeyF' && !physState.shattered) {
          physState.triggerOnce = null;
          physState.vel.set((Math.random()-0.5)*2.4, 3.2, -2.5);
          physState.angVel.set(6, 4, 5);
          if (dest.enabled) {
            physState.hp = Math.max(0, physState.hp - 25);
            if (physState.hp <= 0) {
              physState.shattered = true;
              currentModel.visible = false;
              const cnt = dest.fragment_count || 10;
              for (let k = 0; k < cnt; k++) {
                const chunk = new THREE.Mesh(
                  new THREE.BoxGeometry(0.18, 0.14, 0.18),
                  new THREE.MeshStandardMaterial({ color: dest.explosive ? 0xef4444 : 0xa16207, roughness: 0.75 })
                );
                chunk.position.copy(physState.pos).add(new THREE.Vector3(0, 0.4, 0));
                physGroup.add(chunk);
                physState.fx.push({
                  obj: chunk, life: 2.8,
                  vel: new THREE.Vector3((Math.random()-0.5)*6, 3 + Math.random()*4, (Math.random()-0.5)*6),
                  grav: 9.81, floorBounce: true, spin: { x: 10, z: 12 }
                });
              }
            }
          }
        }
        if (!physState.shattered) {
          physState.vel.y -= 9.81 * stepDt;
          physState.pos.addScaledVector(physState.vel, stepDt);
          if (physState.pos.y < physState.baseY) {
            physState.pos.y = physState.baseY;
            physState.vel.y = Math.abs(physState.vel.y) * (rb.restitution ?? 0.28);
            physState.vel.x *= 0.8; physState.vel.z *= 0.8;
            physState.angVel.multiplyScalar(0.65);
          }
          currentModel.position.copy(physState.pos);
          currentModel.rotation.x += physState.angVel.x * stepDt;
          currentModel.rotation.z += physState.angVel.z * stepDt;
          currentModel.rotation.x *= 0.94; currentModel.rotation.z *= 0.94;
        }
        hud.innerHTML = `<b>📦 Rigid-Body Physics</b> (${rb.mass_kg || 20} kg)${dest.enabled ? ` · HP: <b>${physState.hp}</b>` : ''}<br/>Space: Drop &amp; Bounce · F: Shoot / Shatter · R: Reset`;
      }
    }

    window.startPhysicsSandbox = function(profile) {
      if (!currentModel || !scene) return false;
      window.stopPhysicsSandbox();
      physMode = true;
      physProfile = profile;
      if (controls) controls.autoRotate = false;
      physGroup = new THREE.Group();
      scene.add(physGroup);

      const bones = {};
      currentModel.traverse(o => { if (o.isBone && o.name) bones[o.name] = o; });
      currentModel.visible = true;
      currentModel.rotation.set(0, 0, 0);
      const box = new THREE.Box3().setFromObject(currentModel);
      const baseY = currentModel.position.y - box.min.y;
      currentModel.position.set(0, baseY, 0);

      physState = {
        baseY,
        homePos: currentModel.position.clone(),
        pos: currentModel.position.clone(),
        vel: new THREE.Vector3(),
        angVel: new THREE.Vector3(),
        vy: 0,
        grounded: true,
        speed: 0,
        steer: 0,
        heading: 0,
        wheelSpin: 0,
        recoilZ: 0,
        recoilPitch: 0,
        shots: 0,
        hp: (profile.destructible && profile.destructible.max_hp) || 50,
        shattered: false,
        bones,
        fx: [],
        targets: [],
        triggerOnce: null,
      };

      if (profile.physics_type === 'vehicle_raycast') {
        for (const [cx, cz] of [[-2.5, -4], [2.5, -4], [-2.5, 4], [2.5, 4], [0, -7]]) {
          const cone = new THREE.Mesh(new THREE.ConeGeometry(0.18, 0.45, 10), new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.5 }));
          cone.position.set(cx, 0.225, cz);
          physGroup.add(cone);
        }
        camera.position.set(2.8, 2.0, 3.6);
      } else if (profile.physics_type === 'weapon_ballistics') {
        for (const tx of [-0.9, 0, 0.9]) {
          const tgt = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.65, 0.06), new THREE.MeshStandardMaterial({ color: 0xef4444, roughness: 0.4 }));
          tgt.position.set(tx, 0.45, -3.6);
          physGroup.add(tgt);
          physState.targets.push(tgt);
        }
        camera.position.set(0.95, 0.95, 1.45);
      }
      const hud = document.getElementById('physics-hud');
      hud.style.display = 'block';
      return true;
    };

    window.stopPhysicsSandbox = function() {
      physMode = false;
      if (physGroup && scene) {
        physGroup.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material && o.material.dispose) o.material.dispose(); });
        scene.remove(physGroup);
        physGroup = null;
      }
      if (currentModel && physState) {
        currentModel.visible = true;
        currentModel.position.copy(physState.homePos);
        currentModel.rotation.set(0, 0, 0);
      }
      physState = null;
      const hud = document.getElementById('physics-hud');
      if (hud) hud.style.display = 'none';
      if (controls) controls.autoRotate = autoRotateOn;
      return false;
    };
    window.isPhysicsActive = () => physMode;

    window.load3DModel = function(glbUrl, fallbackPngUrl, onClipsLoaded) {
      const container = document.getElementById('canvas-3d'), img = document.getElementById('preview-img');
      if (!window.__threeReady) { container.style.display = 'none'; img.src = fallbackPngUrl; img.style.display = 'block'; return; }
      img.style.display = 'none'; container.style.display = 'block';
      if (!renderer) {
        scene = new THREE.Scene(); scene.background = new THREE.Color(0x111620);
        const w = container.clientWidth || 640, h = container.clientHeight || 380;
        camera = new THREE.PerspectiveCamera(45, w / h, 0.01, 100); camera.position.set(1.8, 1.3, 2.2);
        renderer = new THREE.WebGLRenderer({ antialias: true });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2)); renderer.setSize(w, h);
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        container.innerHTML = ''; container.appendChild(renderer.domElement);
        controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true; controls.autoRotate = autoRotateOn; controls.autoRotateSpeed = 1.5;
        gizmo = new TransformControls(camera, renderer.domElement);
        gizmo.setSize(0.75);
        gizmo.addEventListener('dragging-changed', ev => {
          if (controls) controls.enabled = !ev.value;
          if (ev.value && window.on3DGizmoDragStart) window.on3DGizmoDragStart();
        });
        gizmo.addEventListener('objectChange', () => {
          // 1. Skeleton Blueprint Editor handle dragged (Head, Tail, or Whole Bone!)
          if (skelSelectedHandle && skelEditBonesRef && currentModel) {
            const { boneIdx, end } = skelSelectedHandle.userData;
            const b = skelEditBonesRef[boneIdx];
            const invS = 1.0 / Math.max(0.0001, currentModel.scale.x);
            const mx = Number(((skelSelectedHandle.position.x - currentModel.position.x) * invS).toFixed(4));
            const my = Number(((skelSelectedHandle.position.y - currentModel.position.y) * invS).toFixed(4));
            const mz = Number(((skelSelectedHandle.position.z - currentModel.position.z) * invS).toFixed(4));
            if (end === 'whole') {
              const curMidX = (b.head[0] + b.tail[0]) * 0.5;
              const curMidY = (b.head[1] + b.tail[1]) * 0.5;
              const curMidZ = (b.head[2] + b.tail[2]) * 0.5;
              const dx = mx - curMidX, dy = my - curMidY, dz = mz - curMidZ;
              b.head = [Number((b.head[0] + dx).toFixed(4)), Number((b.head[1] + dy).toFixed(4)), Number((b.head[2] + dz).toFixed(4))];
              b.tail = [Number((b.tail[0] + dx).toFixed(4)), Number((b.tail[1] + dy).toFixed(4)), Number((b.tail[2] + dz).toFixed(4))];
              syncAllSkelHandlesForBone(boneIdx);
            } else {
              b[end] = [mx, my, mz];
              syncAllSkelHandlesForBone(boneIdx, end);
            }
            updateSkelEditLines();
            if (skelEditCallbacks && skelEditCallbacks.onMoved) skelEditCallbacks.onMoved(boneIdx, end, end === 'whole' ? b.head : [mx, my, mz]);
            return;
          }
          // 2. Animation Pose Bone dragged
          if (!selectedBoneObj || !window.on3DBoneChanged) return;
          if (!selectedBoneObj.userData._bindPos) selectedBoneObj.userData._bindPos = selectedBoneObj.position.clone();
          const bp = selectedBoneObj.userData._bindPos;
          const rotDeg = [
            Math.round((selectedBoneObj.rotation.x * 180) / Math.PI),
            Math.round((selectedBoneObj.rotation.y * 180) / Math.PI),
            Math.round((selectedBoneObj.rotation.z * 180) / Math.PI),
          ];
          const posOff = [
            Number((selectedBoneObj.position.x - bp.x).toFixed(3)),
            Number((selectedBoneObj.position.y - bp.y).toFixed(3)),
            Number((selectedBoneObj.position.z - bp.z).toFixed(3)),
          ];
          window.on3DBoneChanged(selectedBoneObj.name, rotDeg, posOff);
        });
        scene.add(gizmo.getHelper ? gizmo.getHelper() : gizmo);

        // Click-to-Place New Bone OR click any glowing 3D joint sphere to snap TransformControls gizmo!
        renderer.domElement.addEventListener('pointerdown', ev => {
          if (!raycaster) return;
          const rect = renderer.domElement.getBoundingClientRect();
          pointerVec.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
          pointerVec.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
          raycaster.setFromCamera(pointerVec, camera);

          if (placeBoneCallback && currentModel) {
            const cb = placeBoneCallback;
            placeBoneCallback = null;
            const hud = document.getElementById('physics-hud');
            if (hud && !physMode) hud.style.display = 'none';
            const meshes = [];
            currentModel.traverse(o => { if (o.isMesh) meshes.push(o); });
            const mHits = raycaster.intersectObjects(meshes, false);
            let wp;
            if (mHits.length > 0) {
              wp = mHits[0].point.clone();
            } else {
              const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
              wp = new THREE.Vector3();
              raycaster.ray.intersectPlane(plane, wp);
            }
            const invS = 1.0 / Math.max(0.0001, currentModel.scale.x);
            const modelPt = [
              Number(((wp.x - currentModel.position.x) * invS).toFixed(4)),
              Number(((wp.y - currentModel.position.y) * invS).toFixed(4)),
              Number(((wp.z - currentModel.position.z) * invS).toFixed(4)),
            ];
            cb(modelPt);
            return;
          }

          if (skelEditHandles.length) {
            const sh = raycaster.intersectObjects(skelEditHandles, false);
            if (sh.length > 0) {
              const { boneIdx, end } = sh[0].object.userData;
              window.select3DSkeletonBone(boneIdx, end);
              return;
            }
          }
          if (!poseEditMode || !jointHandles.length) return;
          const hits = raycaster.intersectObjects(jointHandles, false);
          if (hits.length > 0) {
            const bname = hits[0].object.userData.boneName;
            window.select3DBone(bname);
          }
        });
        scene.add(new THREE.HemisphereLight(0xdbeafe, 0x1e293b, 1.1));
        const key = new THREE.DirectionalLight(0xffffff, 2.0); key.position.set(3, 5, 4); scene.add(key);
        const rim = new THREE.DirectionalLight(0x38bdf8, 0.9); rim.position.set(-4, 2, -3); scene.add(rim);
        scene.add(new THREE.GridHelper(6, 12, 0x334155, 0x1e293b));
        const ro = new ResizeObserver(() => {
          if (!renderer || container.style.display === 'none') return;
          const cw = container.clientWidth, ch = container.clientHeight;
          if (cw > 0 && ch > 0) { camera.aspect = cw / ch; camera.updateProjectionMatrix(); renderer.setSize(cw, ch); }
        });
        ro.observe(container);
        (function anim() {
          requestAnimationFrame(anim);
          const dt = clock.getDelta();
          if (mixer && playingAnim) {
            mixer.update(dt);
            if (activeAction && window.on3DTimeUpdate) window.on3DTimeUpdate(activeAction.time, clips[activeClipIdx]?.duration || 1);
          }
          if (physMode) updatePhysicsSandbox(dt);
          if (poseEditMode && jointHandles.length) {
            const wp = new THREE.Vector3();
            for (const h of jointHandles) {
              if (h.userData.boneObj) {
                h.userData.boneObj.getWorldPosition(wp);
                h.position.copy(wp);
              }
            }
          }
          controls.update();
          renderer.render(scene, camera);
        })();
      } else {
        const cw = container.clientWidth, ch = container.clientHeight;
        if (cw > 0 && ch > 0) { camera.aspect = cw / ch; camera.updateProjectionMatrix(); renderer.setSize(cw, ch); }
      }
      window.clear3DModel();

      new GLTFLoader().load(glbUrl + '?t=' + Date.now(), (gltf) => {
        currentModel = gltf.scene;
        const box = new THREE.Box3().setFromObject(currentModel);
        const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
        const scale = 1.5 / Math.max(size.x, size.y, size.z, 0.001);
        currentModel.scale.setScalar(scale);
        currentModel.position.set(-center.x * scale, -box.min.y * scale, -center.z * scale);
        currentModel.traverse(o => { if (o.isMesh && o.material) o.material.wireframe = wireframeOn; });
        scene.add(currentModel);
        let hasSkinned = false; currentModel.traverse(o => { if (o.isSkinnedMesh) hasSkinned = true; });
        if (hasSkinned) { skelHelper = new THREE.SkeletonHelper(currentModel); skelHelper.visible = showSkel; scene.add(skelHelper); }
        clips = gltf.animations || [];
        if (clips.length > 0) { mixer = new THREE.AnimationMixer(currentModel); playingAnim = true; window.play3DClip(clips.length - 1); }
        if (onClipsLoaded) onClipsLoaded(clips.map(c => c.name), hasSkinned);
        controls.target.set(0, (size.y * scale) * 0.45, 0); camera.position.set(1.6, 1.15, 2.0); controls.update();
      }, undefined, () => { container.style.display = 'none'; img.src = fallbackPngUrl; img.style.display = 'block'; });
    };
    window.clear3DModel = () => {
      window.stopPhysicsSandbox();
      window.enable3DInteractivePose(false);
      window.clear3DSkeletonEditor();
      if (currentModel) {
        currentModel.traverse(o => {
          if (o.geometry) o.geometry.dispose();
          const mats = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
          for (const m of mats) {
            for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap']) {
              if (m[k] && m[k].dispose) m[k].dispose();
            }
            if (m.dispose) m.dispose();
          }
        });
        if (scene) scene.remove(currentModel);
        currentModel = null;
      }
      if (skelHelper && scene) { scene.remove(skelHelper); skelHelper = null; }
      if (mixer) { mixer.stopAllAction(); mixer = null; }
      clips = []; activeAction = null;
    };
    window.play3DClip = idx => { if (!mixer || !clips[idx]) return; activeClipIdx = idx; if (activeAction) activeAction.stop(); activeAction = mixer.clipAction(clips[idx]); activeAction.reset().play(); playingAnim = true; };
    window.set3DClipTime = t => { if (!mixer || !activeAction) return; playingAnim = false; activeAction.paused = false; activeAction.time = Math.max(0, t); mixer.update(0); };
    window.toggle3DPlay = () => (playingAnim = !playingAnim);
    window.toggleSkeleton3D = () => { showSkel = !showSkel; if (skelHelper) skelHelper.visible = showSkel; return showSkel; };
    window.toggleWireframe = () => { wireframeOn = !wireframeOn; if (currentModel) currentModel.traverse(o => { if (o.isMesh && o.material) o.material.wireframe = wireframeOn; }); return wireframeOn; };
    window.toggleAutoRotate = () => { autoRotateOn = !autoRotateOn; if (controls) controls.autoRotate = autoRotateOn; return autoRotateOn; };

    // Manual Claymation Mode: Live direct bone / root pose preview + Onion Skin ghost!
    let onionGhost = null;
    window.previewBonePose = function(boneName, rotDeg, posVec) {
      if (!currentModel) return;
      playingAnim = false;
      let found = null;
      currentModel.traverse(o => { if (o.isBone && o.name === boneName) found = o; });
      const target = found || currentModel;
      target.rotation.set(((rotDeg[0] || 0) * Math.PI) / 180, ((rotDeg[1] || 0) * Math.PI) / 180, ((rotDeg[2] || 0) * Math.PI) / 180);
      if (posVec && target === currentModel) {
        target.position.x = posVec[0] || 0;
        target.position.z = posVec[2] || 0;
      } else if (posVec && found) {
        if (!found.userData._bindPos) found.userData._bindPos = found.position.clone();
        found.position.set(
          found.userData._bindPos.x + (posVec[0] || 0),
          found.userData._bindPos.y + (posVec[1] || 0),
          found.userData._bindPos.z + (posVec[2] || 0)
        );
      }
    };
    window.toggleOnionSkin3D = function(forceOn) {
      if (!scene || !currentModel) return false;
      if (onionGhost) {
        scene.remove(onionGhost);
        onionGhost = null;
        if (!forceOn) return false;
      }
      if (forceOn === false) return false;
      onionGhost = currentModel.clone(true);
      onionGhost.traverse(o => {
        if (o.isMesh) {
          o.material = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.22, depthWrite: false });
        }
      });
      scene.add(onionGhost);
      return true;
    };

    // --- Interactive 3D Pose & Skeleton Gizmo Controls (Advanced Animation Mode) ---
    function clearJointHandles() {
      if (gizmo) gizmo.detach();
      for (const h of jointHandles) {
        if (scene) scene.remove(h);
        if (h.geometry) h.geometry.dispose();
        if (h.material) h.material.dispose();
      }
      jointHandles = [];
      selectedBoneObj = null;
    }

    window.enable3DInteractivePose = function(on) {
      poseEditMode = !!on;
      clearJointHandles();
      if (!poseEditMode || !currentModel || !scene) {
        if (controls) controls.autoRotate = autoRotateOn;
        return false;
      }
      playingAnim = false;
      if (controls) controls.autoRotate = false;
      if (skelHelper) skelHelper.visible = true;
      showSkel = true;

      const bones = [];
      currentModel.traverse(o => { if (o.isBone && o.name) bones.push(o); });
      const targets = bones.length ? bones : [currentModel];
      const wp = new THREE.Vector3();

      for (const b of targets) {
        if (!b.userData._bindPos) b.userData._bindPos = b.position.clone();
        const sphere = new THREE.Mesh(
          new THREE.SphereGeometry(0.048, 12, 12),
          new THREE.MeshBasicMaterial({ color: 0x38bdf8, depthTest: false, transparent: true, opacity: 0.88 })
        );
        sphere.renderOrder = 999;
        b.getWorldPosition(wp);
        sphere.position.copy(wp);
        sphere.userData = { boneName: b.name || 'root', boneObj: b };
        scene.add(sphere);
        jointHandles.push(sphere);
      }
      if (targets.length) window.select3DBone(targets[0].name || 'root');
      return true;
    };

    window.select3DBone = function(boneName) {
      if (!currentModel || !gizmo) return;
      let target = null;
      currentModel.traverse(o => { if (o.isBone && o.name === boneName) target = o; });
      if (!target) target = currentModel;
      selectedBoneObj = target;
      if (!target.userData._bindPos) target.userData._bindPos = target.position.clone();

      for (const h of jointHandles) {
        const isSel = (h.userData.boneObj === target);
        h.material.color.setHex(isSel ? 0xfbbf24 : 0x38bdf8);
        h.scale.setScalar(isSel ? 1.35 : 1.0);
      }
      gizmo.setMode(gizmoMode);
      gizmo.attach(target);

      if (window.on3DBoneSelected) {
        const bp = target.userData._bindPos;
        window.on3DBoneSelected(
          target.name || boneName,
          [Math.round((target.rotation.x * 180) / Math.PI), Math.round((target.rotation.y * 180) / Math.PI), Math.round((target.rotation.z * 180) / Math.PI)],
          [Number((target.position.x - bp.x).toFixed(3)), Number((target.position.y - bp.y).toFixed(3)), Number((target.position.z - bp.z).toFixed(3))]
        );
      }
    };

    window.set3DGizmoMode = function(mode) {
      gizmoMode = (mode === 'translate') ? 'translate' : 'rotate';
      if (gizmo) gizmo.setMode(gizmoMode);
      return gizmoMode;
    };

    window.get3DJointWorldPositions = function() {
      const out = {};
      if (!currentModel) return out;
      const wp = new THREE.Vector3();
      const invScale = 1.0 / Math.max(0.0001, currentModel.scale.x);
      currentModel.traverse(o => {
        if (o.isBone && o.name) {
          o.getWorldPosition(wp);
          out[o.name] = [
            Number(((wp.x - currentModel.position.x) * invScale).toFixed(4)),
            Number(((wp.y - currentModel.position.y) * invScale).toFixed(4)),
            Number(((wp.z - currentModel.position.z) * invScale).toFixed(4)),
          ];
        }
      });
      return out;
    };

    window.getAll3DBonePoses = function() {
      const out = {};
      if (!currentModel) return out;
      currentModel.traverse(o => {
        if (o.isBone && o.name) {
          if (!o.userData._bindPos) o.userData._bindPos = o.position.clone();
          const bp = o.userData._bindPos;
          out[o.name] = {
            rot: [
              Number(((o.rotation.x * 180) / Math.PI).toFixed(2)),
              Number(((o.rotation.y * 180) / Math.PI).toFixed(2)),
              Number(((o.rotation.z * 180) / Math.PI).toFixed(2)),
            ],
            pos: [
              Number((o.position.x - bp.x).toFixed(4)),
              Number((o.position.y - bp.y).toFixed(4)),
              Number((o.position.z - bp.z).toFixed(4)),
            ],
          };
        }
      });
      return out;
    };

    window.applyFull3DPose = function(poses) {
      if (!currentModel || !poses) return;
      playingAnim = false;
      currentModel.traverse(o => {
        if (o.isBone && o.name && poses[o.name]) {
          if (!o.userData._bindPos) o.userData._bindPos = o.position.clone();
          const bp = o.userData._bindPos;
          const r = poses[o.name].rot || [0, 0, 0];
          const p = poses[o.name].pos || [0, 0, 0];
          o.rotation.set((r[0] * Math.PI) / 180, (r[1] * Math.PI) / 180, (r[2] * Math.PI) / 180);
          o.position.set(bp.x + (p[0] || 0), bp.y + (p[1] || 0), bp.z + (p[2] || 0));
        }
      });
      if (selectedBoneObj && window.on3DBoneSelected) window.select3DBone(selectedBoneObj.name);
    };

    window.set3DPlaybackSpeed = function(spd) {
      if (mixer) mixer.timeScale = Math.max(0.1, Math.min(3.0, Number(spd) || 1.0));
    };

    window.set3DCameraPreset = function(preset) {
      if (!camera || !controls) return;
      controls.autoRotate = false;
      if (preset === 'front') { camera.position.set(0, 1.05, 2.35); controls.target.set(0, 0.72, 0); }
      else if (preset === 'side') { camera.position.set(2.45, 1.0, 0); controls.target.set(0, 0.72, 0); }
      else if (preset === 'fps') { camera.position.set(-0.35, 0.92, 1.05); controls.target.set(0.08, 0.78, -0.55); }
      else if (preset === 'top') { camera.position.set(0, 3.2, 0.05); controls.target.set(0, 0.4, 0); }
      else { camera.position.set(1.65, 1.18, 2.05); controls.target.set(0, 0.72, 0); }
      controls.update();
    };

    // --- True 3D Skeleton Blueprint Editor (Click-to-Place + Drag Head / Tail / Whole Bone!) ---
    function syncAllSkelHandlesForBone(boneIdx, skipEnd = null) {
      if (!skelEditBonesRef || !currentModel) return;
      const b = skelEditBonesRef[boneIdx];
      const sc = currentModel.scale.x, ox = currentModel.position.x, oy = currentModel.position.y, oz = currentModel.position.z;
      const hPos = new THREE.Vector3(b.head[0]*sc + ox, b.head[1]*sc + oy, b.head[2]*sc + oz);
      const tPos = new THREE.Vector3(b.tail[0]*sc + ox, b.tail[1]*sc + oy, b.tail[2]*sc + oz);
      const mPos = hPos.clone().add(tPos).multiplyScalar(0.5);
      for (const h of skelEditHandles) {
        if (h.userData.boneIdx !== boneIdx || h.userData.end === skipEnd) continue;
        if (h.userData.end === 'head') h.position.copy(hPos);
        else if (h.userData.end === 'tail') h.position.copy(tPos);
        else if (h.userData.end === 'whole') h.position.copy(mPos);
      }
    }

    function updateSkelEditLines() {
      if (!skelEditBonesRef || !currentModel) return;
      const sc = currentModel.scale.x, ox = currentModel.position.x, oy = currentModel.position.y, oz = currentModel.position.z;
      const up = new THREE.Vector3(0, 1, 0);
      for (const ln of skelEditLines) {
        const b = skelEditBonesRef[ln.userData.boneIdx];
        if (!b) continue;
        const radScale = Math.max(0.2, Math.min(2.5, Number(b.radius ?? 1.0)));
        const hPos = new THREE.Vector3(b.head[0]*sc + ox, b.head[1]*sc + oy, b.head[2]*sc + oz);
        const tPos = new THREE.Vector3(b.tail[0]*sc + ox, b.tail[1]*sc + oy, b.tail[2]*sc + oz);
        const dir = tPos.clone().sub(hPos);
        const len = Math.max(0.012, dir.length());
        ln.position.copy(hPos).addScaledVector(dir, 0.5);
        ln.scale.set(radScale, len, radScale);
        ln.quaternion.setFromUnitVectors(up, dir.normalize());
      }
    }

    window.startClickToPlaceBone = function(onPicked) {
      placeBoneCallback = onPicked;
      const hud = document.getElementById('physics-hud');
      if (hud) {
        hud.innerHTML = '<b>📍 Click-to-Place New Bone</b><br/>Click anywhere on the 3D model to place your new bone — then drag the 3D arrows to position it!';
        hud.style.display = 'block';
      }
    };

    window.clear3DSkeletonEditor = function() {
      placeBoneCallback = null;
      if (gizmo && skelSelectedHandle) gizmo.detach();
      skelSelectedHandle = null;
      if (skelEditGroup && scene) {
        skelEditGroup.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material && o.material.dispose) o.material.dispose(); });
        scene.remove(skelEditGroup);
      }
      skelEditGroup = null; skelEditHandles = []; skelEditLines = []; skelEditBonesRef = null;
    };

    window.load3DSkeletonEditor = function(rigBones, callbacks, initialIdx = 0, initialEnd = 'whole') {
      window.clear3DSkeletonEditor();
      if (!scene || !currentModel || !rigBones || !rigBones.length) return;
      window.enable3DInteractivePose(false);
      playingAnim = false;
      if (controls) controls.autoRotate = false;
      skelEditBonesRef = rigBones;
      skelEditCallbacks = callbacks || {};
      skelEditGroup = new THREE.Group();
      scene.add(skelEditGroup);

      const sc = currentModel.scale.x, ox = currentModel.position.x, oy = currentModel.position.y, oz = currentModel.position.z;
      rigBones.forEach((b, idx) => {
        const hPos = new THREE.Vector3(b.head[0]*sc + ox, b.head[1]*sc + oy, b.head[2]*sc + oz);
        const tPos = new THREE.Vector3(b.tail[0]*sc + ox, b.tail[1]*sc + oy, b.tail[2]*sc + oz);
        const mPos = hPos.clone().add(tPos).multiplyScalar(0.5);

        // Thick glowing tapered 3D bone pyramid/cone (unmistakably visible through the mesh!)
        const cone = new THREE.Mesh(
          new THREE.ConeGeometry(0.026, 1.0, 6),
          new THREE.MeshBasicMaterial({ color: 0x38bdf8, depthTest: false, transparent: true, opacity: 0.72, wireframe: false })
        );
        cone.renderOrder = 997;
        cone.userData = { boneIdx: idx };
        skelEditGroup.add(cone);
        skelEditLines.push(cone);

        // Clickable Head (green), Whole-Bone Center (purple), & Tail (orange) handles scaled by bone radius
        const bRad = Math.max(0.2, Math.min(2.5, Number(b.radius ?? 1.0)));
        for (const [end, pos, hex, baseRad] of [['head', hPos, 0x22c55e, 0.040], ['whole', mPos, 0xa78bfa, 0.034], ['tail', tPos, 0xf59e0b, 0.032]]) {
          const geo = (end === 'whole') ? new THREE.OctahedronGeometry(baseRad, 0) : new THREE.SphereGeometry(baseRad, 12, 12);
          const sp = new THREE.Mesh(
            geo,
            new THREE.MeshBasicMaterial({ color: hex, depthTest: false, transparent: true, opacity: 0.95 })
          );
          sp.position.copy(pos);
          sp.scale.setScalar(bRad);
          sp.renderOrder = 999;
          sp.userData = { boneIdx: idx, end, baseHex: hex };
          skelEditGroup.add(sp);
          skelEditHandles.push(sp);
        }
      });
      updateSkelEditLines();
      const safeIdx = Math.max(0, Math.min(rigBones.length - 1, initialIdx || 0));
      if (skelEditHandles.length) window.select3DSkeletonBone(safeIdx, initialEnd || 'whole');
    };

    window.refresh3DSkeletonEditorGeometry = function(boneIdx) {
      if (!skelEditBonesRef || !currentModel) return;
      if (typeof boneIdx === 'number') syncAllSkelHandlesForBone(boneIdx, null);
      else skelEditBonesRef.forEach((_, i) => syncAllSkelHandlesForBone(i, null));
      for (const h of skelEditHandles) {
        const b = skelEditBonesRef[h.userData.boneIdx];
        if (!b) continue;
        const bRad = Math.max(0.2, Math.min(2.5, Number(b.radius ?? 1.0)));
        const isSel = (skelSelectedHandle === h);
        h.scale.setScalar(bRad * (isSel ? 1.4 : 1.0));
      }
      updateSkelEditLines();
    };

    window.select3DSkeletonBone = function(boneIdx, end = 'head') {
      if (!skelEditHandles.length || !gizmo) return;
      let match = null;
      for (const h of skelEditHandles) {
        const b = skelEditBonesRef && skelEditBonesRef[h.userData.boneIdx];
        const bRad = Math.max(0.2, Math.min(2.5, Number((b && b.radius) ?? 1.0)));
        const isSel = (h.userData.boneIdx === boneIdx && h.userData.end === end);
        h.material.color.setHex(isSel ? 0xfef08a : h.userData.baseHex);
        h.scale.setScalar(bRad * (isSel ? 1.4 : 1.0));
        if (isSel) match = h;
      }
      if (match) {
        skelSelectedHandle = match;
        gizmo.setMode('translate');
        gizmo.attach(match);
        if (skelEditCallbacks && skelEditCallbacks.onSelected) skelEditCallbacks.onSelected(boneIdx, end);
      }
    };
