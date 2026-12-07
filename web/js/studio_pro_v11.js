// CodeForge Studio Pro v11 — Multiview (#7), Anim Scrubber & Blend Test (#9,#11), Weapon Validator (#10),
// Audio Trimmer/Normalizer (#13), 2D Sprite Polish (#14), Smart Filters & Cleaner (#15),
// Side-by-Side Diff Compare (#16), Push to Game (#18), Portable Project Backup (#19), Diagnostics (#20).
(function () {
  function getCurId() {
    return window.currentAssetId || (window.currentAsset && window.currentAsset.id) || null;
  }
  function toast(msg, kind) {
    if (typeof window.showToast === 'function') window.showToast(msg, kind);
  }

  // #7 2x2 Multi-Angle Contact Sheet Preview
  window.runMultiviewPreview = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select a 3D asset first.', 'warn');
    toast('Rendering 2x2 Front/Side/Top/3-4 contact sheet...');
    try {
      const r = await fetch('/api/preview/multiview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Multiview failed');
      let modal = document.getElementById('v11-multiview-modal');
      if (!modal) {
        modal = document.createElement('div');
        modal.id = 'v11-multiview-modal';
        modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.84);z-index:9999;display:flex;align-items:center;justify-content:center;';
        document.body.appendChild(modal);
      }
      modal.innerHTML = `
        <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:680px;max-width:95vw;color:#e2e8f0;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong>📐 2×2 Multi-Angle Contact Sheet</strong>
            <button class="btn btn-secondary btn-sm" onclick="document.getElementById('v11-multiview-modal').style.display='none'">✕ Close</button>
          </div>
          <img src="${d.url}?t=${Date.now()}" style="width:100%;border-radius:8px;border:1px solid #1e293b;" />
        </div>`;
      modal.style.display = 'flex';
    } catch (e) { toast('Multiview error: ' + e.message, 'error'); }
  };

  // #10 Weapon Sight-Alignment & Muzzle-Forward Auto-Validator
  window.runWeaponValidator = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select a 3D weapon asset first.', 'warn');
    try {
      const r = await fetch(`/api/validate/weapon/${encodeURIComponent(aid)}`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Validation failed');
      const lines = d.checks.map(c => `${c.ok ? '✅' : '⚠️'} ${c.name} (${c.detail})`).join('\n');
      toast(`Weapon Check: ${d.score_pct}% passed\n${lines}`, d.ok ? 'info' : 'warn');
      const box = document.getElementById('v11-tool-status');
      if (box) {
        box.style.display = 'block';
        box.innerHTML = `<b>Weapon Alignment (${d.score_pct}%):</b><br/>` + d.checks.map(c => `${c.ok ? '✅' : '❌'} ${c.name} <span style="color:#94a3b8">(${c.detail})</span>`).join('<br/>');
      }
    } catch (e) { toast('Validator error: ' + e.message, 'error'); }
  };

  // #11 Animation State-Machine JSON + Blend Crossfade Test
  window.runAnimStateMachine = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select an animated 3D asset first.', 'warn');
    try {
      const r = await fetch('/api/animate/state-machine', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'State machine export failed');
      toast(`Exported ${d.file} (${Object.keys(d.state_machine.states).length} states, ${d.state_machine.transitions.length} transitions)!`);
      if (typeof window.loadAssets === 'function') await window.loadAssets();
    } catch (e) { toast('State machine error: ' + e.message, 'error'); }
  };

  window.runBlendTest = function () {
    const a = window.currentAsset;
    if (!a || !a.animations || !a.animations.length || typeof window.play3DClip !== 'function') {
      return toast('Select an animated 3D asset with clips first.', 'warn');
    }
    let idx = 0;
    toast(`🔀 Blend Test: cycling ${a.animations.length} clips...`);
    window.play3DClip(0);
    const iv = setInterval(() => {
      idx++;
      if (idx >= a.animations.length) { clearInterval(iv); toast('🔀 Blend Test complete!'); return; }
      window.play3DClip(idx);
    }, 1100);
  };

  // #13 Audio Waveform Trimmer & -1 dBFS Normalizer
  window.runAudioProcess = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select an Audio SFX asset first.', 'warn');
    try {
      const r = await fetch('/api/audio/process', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid, trim_start_sec: 0.0, trim_end_sec: 0.0, normalize_db: -1.0, fade_ms: 15 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Audio process failed');
      toast(`🎚 Normalized ${d.file} to -1 dBFS + 15ms fade (${d.duration_sec}s)!`);
      const audioEl = document.getElementById('audio-player');
      if (audioEl && audioEl.src) audioEl.src = audioEl.src.split('?')[0] + '?t=' + Date.now();
    } catch (e) { toast('Audio DSP error: ' + e.message, 'error'); }
  };

  // #14 2D Sprite Auto-Crop, Center-Pad & Polish
  window.runPolish2DSprite = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select a 2D Sprite asset first.', 'warn');
    try {
      const r = await fetch('/api/sprite/polish', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid, pad_pct: 0.08, quantize_colors: 0 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Sprite polish failed');
      toast(`✨ Auto-cropped & centered ${d.file} (${d.size}px)!`);
      if (typeof window.loadAssets === 'function') await window.loadAssets();
    } catch (e) { toast('2D polish error: ' + e.message, 'error'); }
  };

  // #15 Broken / Empty Asset Cleaner
  window.runCleanLibrary = async function () {
    try {
      const r = await fetch('/api/library/clean', { method: 'POST' });
      const d = await r.json();
      toast(`🧹 Library cleaned: removed ${d.removed_count} broken/empty folder(s).`);
      if (d.removed_count > 0 && typeof window.loadAssets === 'function') await window.loadAssets();
    } catch (e) { toast('Clean error: ' + e.message, 'error'); }
  };

  // #16 Side-by-Side Asset Diff / Version Compare Modal
  window.openAssetCompare = function () {
    const list = window.allAssets || [];
    if (list.length < 2) return toast('Need at least 2 assets to compare.', 'warn');
    let modal = document.getElementById('v11-compare-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'v11-compare-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.84);z-index:9999;display:flex;align-items:center;justify-content:center;';
      document.body.appendChild(modal);
    }
    const opts = list.slice(0, 60).map(a => `<option value="${a.id}">${a.spec.filename_slug} (${a.spec.category})</option>`).join('');
    modal.innerHTML = `
      <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:760px;max-width:95vw;color:#e2e8f0;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <strong>⚖ Side-by-Side Asset Compare</strong>
          <button class="btn btn-secondary btn-sm" onclick="document.getElementById('v11-compare-modal').style.display='none'">✕ Close</button>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
          <div>
            <select id="cmp-left" style="width:100%;margin-bottom:8px;">${opts}</select>
            <div id="cmp-left-body"></div>
          </div>
          <div>
            <select id="cmp-right" style="width:100%;margin-bottom:8px;">${opts}</select>
            <div id="cmp-right-body"></div>
          </div>
        </div>
      </div>`;
    modal.style.display = 'flex';
    const selL = document.getElementById('cmp-left');
    const selR = document.getElementById('cmp-right');
    if (list.length > 1) selR.selectedIndex = 1;
    function renderSide(sel, boxId) {
      const a = list.find(x => x.id === sel.value);
      const box = document.getElementById(boxId);
      if (!a || !box) return;
      const st = a.stats || {};
      box.innerHTML = `
        <img src="/output/${a.id}/${a.preview_file}" style="width:100%;max-height:240px;object-fit:contain;background:#020617;border-radius:8px;border:1px solid #1e293b;margin-bottom:8px;" />
        <div style="font-size:11.5px;line-height:1.6;">
          <div><b>Engine:</b> ${a.engine || 'procedural'}</div>
          <div><b>Category:</b> ${a.spec.category} · ${a.spec.archetype}</div>
          <div><b>Mesh:</b> ${st.vertices || 0} verts · ${st.triangles || 0} tris</div>
          <div><b>Rig / Clips:</b> ${a.rig ? (a.rig.bones || []).length + ' bones' : 'None'} · ${(a.animations || []).length} clips</div>
        </div>`;
    }
    selL.onchange = () => renderSide(selL, 'cmp-left-body');
    selR.onchange = () => renderSide(selR, 'cmp-right-body');
    renderSide(selL, 'cmp-left-body');
    renderSide(selR, 'cmp-right-body');
  };

  // #18 Live Game-Folder Sync ("Push to Game")
  window.pushToGameFolder = async function () {
    const aid = getCurId();
    if (!aid) return toast('Select an asset first.', 'warn');
    const dest = (document.getElementById('export-dest-folder') || {}).value?.trim() || localStorage.getItem('codeforge_export_folder') || '';
    if (!dest) return toast('Enter your game assets folder in Export Folder first.', 'warn');
    const targetName = (document.getElementById('push-target-name') || {}).value?.trim() || '';
    localStorage.setItem('codeforge_export_folder', dest);
    try {
      const r = await fetch('/api/export/push', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid, dest_folder: dest, target_filename: targetName }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Push failed');
      toast(`🚀 Pushed ${d.filename} (${Math.round(d.bytes / 1024)} KB) -> ${d.pushed_to}`);
    } catch (e) { toast('Push error: ' + e.message, 'error'); }
  };

  // #19 Full Project Portable .zip Backup
  window.downloadProjectBackup = function () {
    const pid = (document.getElementById('project-select') || {}).value || 'all';
    window.location.href = `/api/project/backup?project_id=${encodeURIComponent(pid)}`;
    toast(`💾 Downloading portable backup ZIP for project: ${pid}`);
  };

  // 🧱 2016 HD Seamless 4-Map PBR Texture Creator Modal (Albedo + Normal + Roughness + AO)
  window.openTextureCreator = function () {
    let modal = document.getElementById('v11-texture-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'v11-texture-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.86);z-index:9999;display:flex;align-items:center;justify-content:center;';
      modal.innerHTML = `
        <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:780px;max-width:95vw;color:#e2e8f0;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong style="font-size:15px;">🧱 CodeForge 2016 HD 4-Map PBR Texture Creator (Seamless Tileable)</strong>
            <button class="btn btn-secondary btn-sm" onclick="document.getElementById('v11-texture-modal').style.display='none'">✕ Close</button>
          </div>
          <div style="display:flex;gap:6px;margin-bottom:8px;">
            <input id="pbr-prompt" type="text" placeholder="Describe a seamless HD PBR material... e.g. 'rain-slicked cracked dark asphalt with aggregate and wet sheen'" style="flex:1;" />
            <button class="btn btn-green btn-sm" id="pbr-gen-btn" onclick="runGeneratePbrTexture()">✨ Create HD Texture</button>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;font-size:11.5px;align-items:center;">
            <label>Material Preset:
              <select id="pbr-preset">
                <option value="wet_asphalt">Wet Cracked Asphalt</option>
                <option value="concrete_slabs">Weathered Concrete Slabs</option>
                <option value="weathered_brick">Weathered Industrial Brick</option>
                <option value="brushed_steel">Brushed Industrial Steel</option>
                <option value="wood_planks">Dark Wood Planks</option>
                <option value="cobblestone">Mossy Cobblestone</option>
              </select>
            </label>
            <label>Engine:
              <select id="pbr-engine">
                <option value="tiel" selected>🤖 Local AI Director</option>
                <option value="procedural">⚡ Instant Procedural</option>
              </select>
            </label>
            <label>Resolution:
              <select id="pbr-size">
                <option value="1024" selected>1024×1024 (HD PBR)</option>
                <option value="2048">2048×2048 (2K Ultra)</option>
              </select>
            </label>
          </div>
          <div id="pbr-status" style="font-size:11.5px;color:#93c5fd;margin-bottom:8px;">Generates seamless 4-map PBR (Albedo, Tangent Normal, Roughness, AO) ready for Three.js / Godot / Unity / Unreal.</div>
          <div id="pbr-preview-grid" style="display:grid;grid-template-columns:repeat(4,1fr);gap:8px;background:#020617;border:1px solid #1e293b;border-radius:10px;padding:10px;min-height:175px;align-items:center;">
            <div style="grid-column:1/-1;text-align:center;font-size:12px;color:#64748b;">Your 4-Map HD PBR preview (Albedo · Normal · Roughness · AO) will appear here</div>
          </div>
        </div>`;
      document.body.appendChild(modal);
    }
    modal.style.display = 'flex';
  };

  window.runGeneratePbrTexture = async function () {
    const btn = document.getElementById('pbr-gen-btn');
    const st = document.getElementById('pbr-status');
    const grid = document.getElementById('pbr-preview-grid');
    const prompt = (document.getElementById('pbr-prompt') || {}).value?.trim() || 'rain-slicked cracked dark city asphalt with wet sheen and fine gravel aggregate';
    const preset = (document.getElementById('pbr-preset') || {}).value || 'wet_asphalt';
    const engine = (document.getElementById('pbr-engine') || {}).value || 'tiel';
    const size = parseInt((document.getElementById('pbr-size') || {}).value || '1024', 10);
    const pid = (document.getElementById('project-select') || {}).value === 'all' ? 'default' : ((document.getElementById('project-select') || {}).value || 'default');
    if (btn) { btn.disabled = true; btn.textContent = 'Generating...'; }
    if (st) st.textContent = engine === 'tiel' ? '🤖 Asking your local AI to direct 4-Map HD PBR parameters...' : '⚡ Synthesizing 4-Map HD PBR textures...';
    try {
      const r = await fetch('/api/texture/pbr', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, preset, size, engine, project_id: pid }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'PBR texture failed');
      const f = d.files || {};
      const ts = Date.now();
      const cards = [
        ['Albedo', f.diff],
        ['Tangent Normal', f.nor],
        ['Roughness', f.rough],
        ['Ambient Occlusion', f.ao],
      ].map(([lbl, fn]) => `
        <div style="text-align:center;">
          <img src="/output/${d.id}/${fn}?t=${ts}" style="width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:6px;border:1px solid #334155;" />
          <div style="font-size:10.5px;color:#cbd5e1;margin-top:4px;font-weight:600;">${lbl}</div>
        </div>`).join('');
      if (grid) grid.innerHTML = cards;
      if (st) st.textContent = `✅ Generated ${d.stats.width}×${d.stats.height} 4-Map Seamless HD PBR via ${d.engine} (${d.elapsed_ms}ms) — saved to library!`;
      window.currentAsset = d;
      window.currentAssetId = d.id;
      if (typeof window.loadAssets === 'function') await window.loadAssets();
      toast(`🧱 HD 4-Map PBR Texture generated via ${d.engine}!`);
    } catch (e) {
      if (st) st.textContent = '❌ Error: ' + e.message;
      toast('PBR error: ' + e.message, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '✨ Create HD Texture'; }
    }
  };

  // 🌌 360° Seamless Equirectangular Skybox Creator Modal (Local AI Director + Procedural)
  window.openSkyboxCreator = function () {
    let modal = document.getElementById('v11-skybox-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'v11-skybox-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.86);z-index:9999;display:flex;align-items:center;justify-content:center;';
      modal.innerHTML = `
        <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:760px;max-width:95vw;color:#e2e8f0;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong style="font-size:15px;">🌌 CodeForge 360° Skybox Creator (Equirectangular 2:1)</strong>
            <button class="btn btn-secondary btn-sm" onclick="document.getElementById('v11-skybox-modal').style.display='none'">✕ Close</button>
          </div>
          <div style="display:flex;gap:6px;margin-bottom:8px;">
            <input id="skybox-prompt" type="text" placeholder="Describe your 360° sky... e.g. 'stormy zombie apocalypse night city with distant burning skyline and pale moon'" style="flex:1;" />
            <button class="btn btn-green btn-sm" id="skybox-gen-btn" onclick="runGenerateSkybox()">✨ Generate Skybox</button>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;font-size:11.5px;align-items:center;">
            <label>Preset:
              <select id="skybox-preset">
                <option value="stormy_apocalypse_city">Stormy Apocalypse City</option>
                <option value="blood_moon_night">Blood Moon Night</option>
                <option value="cyberpunk_neon_rain">Cyberpunk Neon Rain</option>
                <option value="golden_sunset">Golden Sunset</option>
                <option value="alien_nebula">Alien Nebula</option>
                <option value="overcast_warzone">Overcast Warzone</option>
              </select>
            </label>
            <label>Engine:
              <select id="skybox-engine">
                <option value="tiel" selected>🤖 Local AI Director</option>
                <option value="procedural">⚡ Instant Procedural</option>
              </select>
            </label>
            <label>Resolution:
              <select id="skybox-width">
                <option value="2048" selected>2048×1024 (HD 360°)</option>
                <option value="1024">1024×512 (Fast)</option>
              </select>
            </label>
          </div>
          <div id="skybox-status" style="font-size:11.5px;color:#93c5fd;margin-bottom:8px;">Ready — generates seamless 360° equirectangular PNG for Three.js, Godot, Unity &amp; Unreal.</div>
          <div id="skybox-preview-wrap" style="background:#020617;border:1px solid #1e293b;border-radius:10px;min-height:220px;display:flex;align-items:center;justify-content:center;overflow:hidden;">
            <span style="font-size:12px;color:#64748b;">Your 360° panorama preview will appear here</span>
          </div>
        </div>`;
      document.body.appendChild(modal);
    }
    modal.style.display = 'flex';
  };

  window.runGenerateSkybox = async function () {
    const btn = document.getElementById('skybox-gen-btn');
    const st = document.getElementById('skybox-status');
    const wrap = document.getElementById('skybox-preview-wrap');
    const prompt = (document.getElementById('skybox-prompt') || {}).value?.trim() || 'stormy apocalyptic night city with glowing distant fires, dramatic storm clouds, and pale moon';
    const preset = (document.getElementById('skybox-preset') || {}).value || 'stormy_apocalypse_city';
    const engine = (document.getElementById('skybox-engine') || {}).value || 'tiel';
    const width = parseInt((document.getElementById('skybox-width') || {}).value || '2048', 10);
    const pid = (document.getElementById('project-select') || {}).value === 'all' ? 'default' : ((document.getElementById('project-select') || {}).value || 'default');
    if (btn) { btn.disabled = true; btn.textContent = 'Generating...'; }
    if (st) st.textContent = engine === 'tiel' ? '🤖 Asking your local AI to direct skybox lighting & clouds...' : '⚡ Rendering 360° panorama...';
    try {
      const r = await fetch('/api/skybox/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, preset, width, engine, project_id: pid }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Skybox failed');
      const imgUrl = `/output/${d.id}/${d.preview_file}?t=${Date.now()}`;
      if (wrap) wrap.innerHTML = `<img src="${imgUrl}" style="width:100%;display:block;" />`;
      if (st) st.textContent = `✅ Generated ${d.stats.width}×${d.stats.height} 360° Skybox via ${d.engine} (${d.elapsed_ms}ms) — saved to library!`;
      window.currentAsset = d;
      window.currentAssetId = d.id;
      if (typeof window.loadAssets === 'function') await window.loadAssets();
      toast(`🌌 Skybox generated via ${d.engine}!`);
    } catch (e) {
      if (st) st.textContent = '❌ Error: ' + e.message;
      toast('Skybox error: ' + e.message, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '✨ Generate Skybox'; }
    }
  };

  // #20 Automated Built-In Studio Self-Test Diagnostics
  window.openDiagnosticsModal = async function () {
    let modal = document.getElementById('v11-diag-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'v11-diag-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.84);z-index:9999;display:flex;align-items:center;justify-content:center;';
      document.body.appendChild(modal);
    }
    modal.innerHTML = `<div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:18px;width:520px;max-width:95vw;color:#e2e8f0;"><b>🩺 Running Studio Diagnostics...</b></div>`;
    modal.style.display = 'flex';
    try {
      const r = await fetch('/api/diagnostics', { method: 'POST' });
      const d = await r.json();
      const rows = d.checks.map(c => `
        <div style="display:flex;justify-content:space-between;padding:6px 10px;border-radius:6px;background:#1e293b;margin-bottom:5px;font-size:12px;">
          <span>${c.warn ? '⚠️' : (c.ok ? '✅' : '❌')} <b>${c.name}</b></span>
          <span style="color:#94a3b8;max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${c.detail}">${c.detail}</span>
        </div>`).join('');
      modal.innerHTML = `
        <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:520px;max-width:95vw;color:#e2e8f0;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong>🩺 CodeForge Diagnostics (${d.passed}/${d.total} Passed · ${d.elapsed_ms}ms)</strong>
            <button class="btn btn-secondary btn-sm" onclick="document.getElementById('v11-diag-modal').style.display='none'">✕ Close</button>
          </div>
          ${rows}
        </div>`;
    } catch (e) {
      modal.innerHTML = `<div style="background:#0f172a;border:1px solid #ef4444;border-radius:14px;padding:16px;color:#fca5a5;">Diagnostics error: ${e.message}</div>`;
    }
  };
})();
