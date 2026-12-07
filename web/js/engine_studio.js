// CodeForge Unified Engine Studio UI (Rust + Bevy ECS + Rapier3D + Lua 5.4 + WGSL)
(function () {
  const $ = (id) => document.getElementById(id);
  let engScene = null;
  let engSceneFile = 'default_scene.json';
  let selectedEntIdx = -1;

  function setStatus(msg, ok = true) {
    const el = $('eng-status-msg');
    if (!el) return;
    el.textContent = msg;
    el.style.color = ok ? '#4ade80' : '#f87171';
  }

  window.switchEngineSubtab = function (name) {
    for (const k of ['scene', 'lua', 'wgsl', 'updates']) {
      const p = $(`eng-sub-${k}`);
      const b = $(`eng-subbtn-${k}`);
      if (p) p.style.display = k === name ? 'block' : 'none';
      if (b) b.classList.toggle('btn-purple', k === name);
      if (b) b.classList.toggle('btn-secondary', k !== name);
    }
    if (name === 'updates') checkEngineUpdates(false);
  };

  window.initEngineStudio = async function () {
    try {
      const r = await fetch('/api/engine/status');
      const d = await r.json();
      const pill = $('eng-stack-pill');
      if (pill) {
        pill.textContent = d.binary_built
          ? '⚡ Native Rust/Bevy 0.20/Rapier 0.37/Lua 5.5/WGSL Ready'
          : '⏳ Rust Engine Building / Not Built Yet';
        pill.style.color = d.binary_built ? '#4ade80' : '#fbbf24';
      }

      const scSel = $('eng-scene-select');
      if (scSel) {
        scSel.innerHTML = (d.scenes || []).map((s) => `<option value="${s}">${s}</option>`).join('');
        if ((d.scenes || []).includes(engSceneFile)) scSel.value = engSceneFile;
        else if (d.scenes && d.scenes.length) engSceneFile = d.scenes[0];
      }

      const luaSel = $('eng-lua-select');
      if (luaSel) {
        luaSel.innerHTML = (d.lua_scripts || []).map((s) => `<option value="${s}">${s}</option>`).join('');
        if (d.lua_scripts && d.lua_scripts.length) await loadEngineLua(d.lua_scripts[0]);
      }

      const wgslSel = $('eng-wgsl-select');
      if (wgslSel) {
        wgslSel.innerHTML = (d.wgsl_shaders || []).map((s) => `<option value="${s}">${s}</option>`).join('');
        if (d.wgsl_shaders && d.wgsl_shaders.length) await loadEngineWgsl(d.wgsl_shaders[0]);
      }

      if (engSceneFile) await loadEngineScene(engSceneFile);
      await loadEngineUpdaterStatus();
    } catch (e) {
      setStatus('Engine status error: ' + e.message, false);
    }
  };

  function renderUpdateCards(data) {
    const box = $('eng-updates-list');
    const chkA = $('eng-auto-check-chk');
    const chkR = $('eng-auto-rebuild-chk');
    if (chkA && data.prefs) chkA.checked = !!data.prefs.auto_check;
    if (chkR && data.prefs) chkR.checked = !!data.prefs.auto_rebuild;
    if (!box) return;
    const pkgs = data.packages || [];
    if (!pkgs.length) {
      box.innerHTML = '<div style="color:var(--muted);">Click <b>Check for Updates</b> to compare installed Rust crates against crates.io.</div>';
      return;
    }
    box.innerHTML = pkgs.map((p) => {
      const badge = p.update_available
        ? `<span style="color:#fbbf24;font-weight:700;">⬆ ${p.latest}</span>`
        : `<span style="color:#4ade80;">✔ Up to date</span>`;
      return `<div style="border:1px solid var(--border);border-radius:6px;padding:6px 8px;display:flex;justify-content:space-between;align-items:center;">
        <div><b>${p.name}</b><div style="font-size:11px;color:var(--muted);">v${p.installed}</div></div>
        <div style="font-size:11px;">${badge}</div>
      </div>`;
    }).join('');
  }

  let _autoCheckedOnce = false;
  async function loadEngineUpdaterStatus() {
    try {
      const r = await fetch('/api/engine/update-status');
      const d = await r.json();
      renderUpdateCards(d);
      if (!_autoCheckedOnce && d.prefs && d.prefs.auto_check) {
        _autoCheckedOnce = true;
        checkEngineUpdates(true);
      }
    } catch (_) {}
  }

  window.checkEngineUpdates = async function (online = true) {
    setStatus(online ? 'Checking crates.io for latest Bevy, Rapier3D, Lua & WGSL...' : 'Reading installed crate versions...');
    try {
      const r = await fetch(`/api/engine/updates?online=${online ? 'true' : 'false'}`);
      const d = await r.json();
      renderUpdateCards(d);
      setStatus(d.message || (d.up_to_date ? 'All engine binaries up to date!' : 'Engine updates available!'), d.up_to_date);
      if (online && !d.up_to_date && d.prefs && d.prefs.auto_rebuild) {
        window.runEngineUpdate();
      }
    } catch (e) {
      setStatus('Update check failed: ' + e.message, false);
    }
  };

  window.saveEngineUpdaterPrefs = async function () {
    const auto_check = !!$('eng-auto-check-chk')?.checked;
    const auto_rebuild = !!$('eng-auto-rebuild-chk')?.checked;
    await fetch('/api/engine/updater-prefs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ auto_check, auto_rebuild }),
    });
    setStatus('Saved Engine Auto-Updater preferences.');
  };

  window.runEngineUpdate = async function () {
    const btn = $('eng-update-btn');
    if (btn) btn.disabled = true;
    setStatus('Updating crates & rebuilding native CodeForge Engine binary...');
    try {
      await fetch('/api/engine/update?rebuild=true', { method: 'POST' });
      const poll = setInterval(async () => {
        try {
          const r = await fetch('/api/engine/update-status');
          const d = await r.json();
          renderUpdateCards(d);
          setStatus(d.message || d.status, d.status !== 'error');
          if (d.status === 'done' || d.status === 'error' || d.status === 'idle') {
            clearInterval(poll);
            if (btn) btn.disabled = false;
            if (d.status === 'done') window.initEngineStudio();
          }
        } catch (_) {
          clearInterval(poll);
          if (btn) btn.disabled = false;
        }
      }, 2500);
    } catch (e) {
      setStatus('Update failed: ' + e.message, false);
      if (btn) btn.disabled = false;
    }
  };

  window.loadEngineScene = async function (name) {
    engSceneFile = name || $('eng-scene-select')?.value || 'default_scene.json';
    try {
      const r = await fetch(`/api/engine/scene/${encodeURIComponent(engSceneFile)}`);
      if (!r.ok) throw new Error(await r.text());
      engScene = await r.json();
      selectedEntIdx = engScene.entities && engScene.entities.length ? 0 : -1;
      renderSceneTree();
      renderEntityInspector();
      setStatus(`Loaded scene ${engSceneFile} (${(engScene.entities || []).length} entities)`);
    } catch (e) {
      setStatus('Load scene failed: ' + e.message, false);
    }
  };

  function renderSceneTree() {
    const list = $('eng-entity-list');
    if (!list || !engScene) return;
    const ents = engScene.entities || [];
    list.innerHTML = ents.map((e, i) => {
      const icon = e.kind === 'player' ? '🎮' : e.kind === 'glb' ? '🧊' : e.kind === 'point_light' ? '💡' : '📦';
      const active = i === selectedEntIdx ? 'background:rgba(139,92,246,0.28);border-color:#a78bfa;' : '';
      return `<div onclick="selectEngineEntity(${i})" style="padding:5px 8px;border:1px solid var(--border);border-radius:6px;cursor:pointer;font-size:12px;display:flex;justify-content:space-between;${active}">
        <span>${icon} ${e.name}</span>
        <span style="font-size:10px;opacity:0.7;">${e.physics || 'none'}</span>
      </div>`;
    }).join('');
  }

  window.selectEngineEntity = function (idx) {
    selectedEntIdx = idx;
    renderSceneTree();
    renderEntityInspector();
  };

  function renderEntityInspector() {
    const box = $('eng-inspector');
    if (!box) return;
    if (!engScene || selectedEntIdx < 0 || !engScene.entities[selectedEntIdx]) {
      box.innerHTML = '<div style="font-size:12px;color:var(--muted);">Select an entity to inspect Transform, Rapier3D Physics, and WGSL Shader.</div>';
      return;
    }
    const e = engScene.entities[selectedEntIdx];
    const p = e.position || [0, 0, 0];
    const s = e.scale || [1, 1, 1];
    box.innerHTML = `
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;font-size:12px;">
        <label>Name <input id="eng-ent-name" value="${e.name}" style="width:100%;" /></label>
        <label>Kind
          <select id="eng-ent-kind" style="width:100%;">
            ${['box','sphere','cylinder','glb','player','point_light'].map(k => `<option value="${k}" ${e.kind===k?'selected':''}>${k}</option>`).join('')}
          </select>
        </label>
        <label>Pos X/Y/Z <input id="eng-ent-pos" value="${p.join(', ')}" style="width:100%;" /></label>
        <label>Scale X/Y/Z <input id="eng-ent-scale" value="${s.join(', ')}" style="width:100%;" /></label>
        <label>Rapier3D Physics
          <select id="eng-ent-phys" style="width:100%;">
            ${['static','dynamic','kinematic','character','none'].map(k => `<option value="${k}" ${e.physics===k?'selected':''}>${k}</option>`).join('')}
          </select>
        </label>
        <label>WGSL Shader
          <select id="eng-ent-shader" style="width:100%;">
            <option value="standard" ${(e.shader||'standard')==='standard'?'selected':''}>Bevy Standard PBR</option>
            <option value="wgsl_custom" ${e.shader==='wgsl_custom'?'selected':''}>Custom WGSL (Rim/Grit)</option>
          </select>
        </label>
      </div>
      <div style="display:flex;gap:6px;margin-top:8px;">
        <button class="btn btn-green btn-sm" type="button" onclick="applyEngineEntityEdit()">💾 Apply &amp; Save Scene</button>
        <button class="btn btn-danger btn-sm" type="button" onclick="deleteEngineEntity()">🗑 Delete</button>
      </div>
    `;
  }

  window.applyEngineEntityEdit = async function () {
    if (!engScene || selectedEntIdx < 0) return;
    const e = engScene.entities[selectedEntIdx];
    e.name = $('eng-ent-name').value.trim() || e.name;
    e.kind = $('eng-ent-kind').value;
    e.position = $('eng-ent-pos').value.split(',').map(v => parseFloat(v.trim()) || 0).slice(0, 3);
    while (e.position.length < 3) e.position.push(0);
    e.scale = $('eng-ent-scale').value.split(',').map(v => parseFloat(v.trim()) || 1).slice(0, 3);
    while (e.scale.length < 3) e.scale.push(1);
    e.physics = $('eng-ent-phys').value;
    e.shader = $('eng-ent-shader').value;
    await saveCurrentEngineScene();
  };

  window.addEngineEntity = async function () {
    if (!engScene) return;
    const idx = (engScene.entities || []).length + 1;
    engScene.entities.push({
      name: `prop_${idx}`,
      kind: 'box',
      position: [0, 3.0, -4.0],
      rotation: [0, 0, 0],
      scale: [1.0, 1.0, 1.0],
      color: [0.35, 0.72, 0.95, 1.0],
      physics: 'dynamic',
      mass: 8.0,
      shader: 'wgsl_custom',
    });
    selectedEntIdx = engScene.entities.length - 1;
    await saveCurrentEngineScene();
  };

  window.deleteEngineEntity = async function () {
    if (!engScene || selectedEntIdx < 0) return;
    engScene.entities.splice(selectedEntIdx, 1);
    selectedEntIdx = Math.min(selectedEntIdx, engScene.entities.length - 1);
    await saveCurrentEngineScene();
  };

  window.saveCurrentEngineScene = async function () {
    if (!engScene) return;
    const r = await fetch('/api/engine/scene/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: engSceneFile, data: engScene }),
    });
    const d = await r.json();
    if (!r.ok) return setStatus('Save scene failed: ' + (d.detail || r.status), false);
    renderSceneTree();
    renderEntityInspector();
    setStatus(`Saved ${d.file} (${d.entities} entities)`);
  };

  window.spawnSelectedAssetInEngine = async function () {
    const aid = window.currentAsset && window.currentAsset.id;
    if (!aid) return alert('Select a 3D asset from the Library on the left first!');
    try {
      const r = await fetch('/api/engine/scene/add-asset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scene_name: engSceneFile, asset_id: aid, physics: 'dynamic' }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Spawn failed');
      engScene = d.scene;
      selectedEntIdx = engScene.entities.length - 1;
      renderSceneTree();
      renderEntityInspector();
      setStatus(`Spawned 3D asset ${aid} into ${engSceneFile}!`);
    } catch (e) {
      setStatus('Spawn error: ' + e.message, false);
    }
  };

  window.importMapIntoEngine = async function () {
    const lvName = prompt('Enter Map Maker level name to import (e.g. blackwater_mill):', 'blackwater_mill');
    if (!lvName) return;
    try {
      const r = await fetch('/api/engine/scene/import-map', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ level_name: lvName.trim() }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Import failed');
      engSceneFile = d.scene_file;
      await initEngineStudio();
      setStatus(`Imported Map Maker level into ${d.scene_file} (${d.entity_count} entities)!`);
    } catch (e) {
      setStatus('Map import error: ' + e.message, false);
    }
  };

  // ---------- Lua 5.4 Editor ----------
  window.loadEngineLua = async function (name) {
    const fn = name || $('eng-lua-select')?.value;
    if (!fn) return;
    const r = await fetch(`/api/engine/lua/${encodeURIComponent(fn)}`);
    const d = await r.json();
    if (r.ok && $('eng-lua-editor')) $('eng-lua-editor').value = d.code || '';
  };

  window.saveEngineLua = async function () {
    const fn = $('eng-lua-select')?.value || 'game_rules.lua';
    const code = $('eng-lua-editor')?.value || '';
    const r = await fetch('/api/engine/lua/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: fn, code }),
    });
    const d = await r.json();
    const ok = d.ok && (!d.validation || d.validation.ok);
    setStatus(ok ? `Saved & validated Lua 5.4 (${fn}) — hot-reloads live!` : `Lua error: ${d.validation?.error || d.detail}`, ok);
  };

  window.aiWriteEngineLua = async function () {
    const p = $('eng-lua-ai-prompt')?.value?.trim();
    if (!p) return alert('Describe the Lua gameplay mechanic first!');
    setStatus('Local AI is writing Lua 5.4 gameplay code...');
    const r = await fetch('/api/engine/lua/ai', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt: p }),
    });
    const d = await r.json();
    if (!r.ok) return setStatus('AI Lua error: ' + (d.detail || r.status), false);
    if ($('eng-lua-editor')) $('eng-lua-editor').value = d.code || '';
    setStatus('AI generated Lua 5.4 script! Click Save & Validate.');
  };

  // ---------- WGSL Shader Editor ----------
  window.loadEngineWgsl = async function (name) {
    const fn = name || $('eng-wgsl-select')?.value;
    if (!fn) return;
    const r = await fetch(`/api/engine/wgsl/${encodeURIComponent(fn)}`);
    const d = await r.json();
    if (r.ok && $('eng-wgsl-editor')) $('eng-wgsl-editor').value = d.code || '';
  };

  window.saveEngineWgsl = async function () {
    const fn = $('eng-wgsl-select')?.value || 'energy_shield.wgsl';
    const code = $('eng-wgsl-editor')?.value || '';
    const r = await fetch('/api/engine/wgsl/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: fn, code }),
    });
    const d = await r.json();
    const ok = d.ok && (!d.validation || d.validation.ok);
    setStatus(ok ? `Saved & validated WGSL (${fn}) via naga!` : `WGSL error: ${d.validation?.error || d.detail}`, ok);
  };

  window.aiWriteEngineWgsl = async function () {
    const p = $('eng-wgsl-ai-prompt')?.value?.trim();
    if (!p) return alert('Describe the WGSL shader effect first!');
    setStatus('Local AI is writing WGSL shader code...');
    const r = await fetch('/api/engine/wgsl/ai', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt: p }),
    });
    const d = await r.json();
    if (!r.ok) return setStatus('AI WGSL error: ' + (d.detail || r.status), false);
    if ($('eng-wgsl-editor')) $('eng-wgsl-editor').value = d.code || '';
    setStatus('AI generated WGSL shader! Click Save & Validate (naga).');
  };

  // ---------- Native Launch & Headless Self-Test ----------
  window.runEngineHeadlessTest = async function () {
    setStatus('Running headless Rust + Bevy ECS + Rapier3D + Lua 5.4 + WGSL verification...');
    const r = await fetch('/api/engine/headless-test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scene_name: engSceneFile }),
    });
    const d = await r.json();
    if (d.ok) {
      setStatus(`✔ PASS! Rapier3D fell ${d.rapier_y_start.toFixed(2)}→${d.rapier_y_end.toFixed(2)}m | Lua impulses=${d.lua_impulses} | WGSL entry points=${d.wgsl_entry_points}`, true);
    } else {
      setStatus('Headless test failed: ' + (d.error || JSON.stringify(d)), false);
    }
  };

  window.launchCodeForgeEngine = async function () {
    setStatus(`Launching native Rust/Bevy/Rapier/Lua/WGSL window for ${engSceneFile}...`);
    const r = await fetch('/api/engine/launch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scene_name: engSceneFile }),
    });
    const d = await r.json();
    if (!r.ok) return setStatus('Launch failed: ' + (d.detail || r.status), false);
    setStatus(`▶ Native CodeForge Engine running (PID ${d.pid}) — edit Lua scripts live for hot-reload!`, true);
  };

  window.stopCodeForgeEngine = async function () {
    await fetch('/api/engine/stop', { method: 'POST' });
    setStatus('Native CodeForge Engine stopped.');
  };

  // Hook into Studio switchTab so opening the Engine tab refreshes status automatically
  const _origSwitchTab = window.switchTab;
  if (typeof _origSwitchTab === 'function') {
    window.switchTab = function (tab) {
      _origSwitchTab(tab);
      if (tab === 'engine') window.initEngineStudio();
    };
  }
})();
