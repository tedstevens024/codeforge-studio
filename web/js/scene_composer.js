// CodeForge Studio Pro — Live Slot Guard, 1-Click Full Animation Packs & Interactive Scene / Level Composer
(function () {
  // 1. Live llama-server Slot-Busy Pill Poller
  async function pollSlotStatus() {
    const pill = document.getElementById('slot-pill');
    const txt = document.getElementById('slot-status-text');
    if (!pill || !txt) return;
    try {
      const r = await fetch('/api/ai/slot');
      const d = await r.json();
      if (!d.online) {
        pill.style.borderColor = '#64748b';
        txt.textContent = 'Slot: Offline';
      } else if (d.busy) {
        pill.style.borderColor = '#f59e0b';
        const q = (d.queue && d.queue.queue_depth > 1) ? ` · Q:${d.queue.queue_depth}` : '';
        if (d.decoded_tokens > 0) {
          txt.textContent = `AI Writing (${d.decoded_tokens} tok${q})`;
        } else if (d.processed_tokens > 0 && d.prompt_tokens > 0) {
          txt.textContent = `AI Prefill (${d.processed_tokens}/${d.prompt_tokens}${q})`;
        } else {
          txt.textContent = `AI Busy (${d.prompt_tokens || 0} tok${q})`;
        }
      } else {
        pill.style.borderColor = '#22c55e';
        txt.textContent = 'Slot: Ready';
      }
    } catch (_) {
      txt.textContent = 'Slot: —';
    }
  }
  setInterval(pollSlotStatus, 4000);
  setTimeout(pollSlotStatus, 600);

  // 2. 1-Click Full Animation Pack (Zombie 7-Pack / Weapon 4-Pack / Soldier 6-Pack)
  window.runPackAllClips = async function () {
    const aid = window.currentAssetId || (window.currentAsset && window.currentAsset.id);
    const st = document.getElementById('export-status');
    if (st) { st.classList.remove('error'); st.style.display = 'block'; }
    if (!aid) {
      if (st) { st.textContent = 'Select a 3D asset first.'; st.classList.add('error'); }
      return;
    }
    const packType = (document.getElementById('anim-pack-type') || {}).value || 'zombie_7pack';
    const slug = ((window.currentAsset && window.currentAsset.spec && window.currentAsset.spec.filename_slug) || '').toLowerCase();
    let wKind = (document.getElementById('anim-weapon-kind') || {}).value || 'pistol';
    if (slug.includes('shotgun')) wKind = 'shotgun';
    else if (slug.includes('sniper')) wKind = 'sniper';
    else if (slug.includes('rifle') || slug.includes('m4') || slug.includes('carbine')) wKind = 'rifle';
    if (st) st.textContent = `Packing ${packType}...`;
    try {
      const r = await fetch('/api/animate/full-pack', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: aid, pack_type: packType, weapon_kind: wKind }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Pack failed');
      const names = (d.animation_names || []).join(', ');
      if (st) st.textContent = `🎬 Packed ${d.animation_count} clips (${names}) into ${d.glb_file || 'animated.glb'}!`;
      if (typeof window.loadAssets === 'function') await window.loadAssets();
    } catch (e) {
      if (st) { st.textContent = `Pack error: ${e.message}`; st.classList.add('error'); }
    }
  };

  // 3. Interactive Scene / Level Composer Modal
  const PALETTE = [
    { kind: 'store',         label: 'Store (Hollow)',  color: '#38bdf8', r: 3.1, glb: 'store.glb' },
    { kind: 'house',         label: 'House (Hollow)',  color: '#fbbf24', r: 3.1, glb: 'house.glb' },
    { kind: 'gas_station',   label: 'Gas Station',     color: '#f97316', r: 3.5, glb: 'gas_station.glb' },
    { kind: 'bunker',        label: 'Bunker',          color: '#94a3b8', r: 3.1, glb: 'bunker.glb' },
    { kind: 'watchtower',    label: 'Watchtower',      color: '#ef4444', r: 2.0, glb: 'watchtower.glb' },
    { kind: 'police_car',    label: 'Police Car',      color: '#3b82f6', r: 2.2, glb: 'police_car.glb' },
    { kind: 'ambulance',     label: 'Ambulance',       color: '#f43f5e', r: 2.5, glb: 'ambulance.glb' },
    { kind: 'truck',         label: 'Armored Truck',   color: '#65a30d', r: 2.8, glb: 'truck.glb' },
    { kind: 'streetlight',   label: 'Streetlight',     color: '#fde047', r: 0.5, glb: 'streetlight.glb' },
    { kind: 'traffic_light', label: 'Traffic Light',   color: '#22c55e', r: 0.5, glb: 'traffic_light.glb' },
    { kind: 'lush_tree',     label: 'Oak Tree',        color: '#16a34a', r: 0.9, glb: 'lush_tree.glb' },
    { kind: 'dumpster',      label: 'Dumpster',        color: '#15803d', r: 1.1, glb: 'dumpster.glb' },
    { kind: 'generator',     label: '⚡ Generator',     color: '#eab308', r: 1.35, glb: 'generator.glb' },
    { kind: 'supply_drop',   label: '📦 Supply Drop',   color: '#f87171', r: 1.0, glb: 'supply_drop.glb' },
    { kind: 'extraction_lz', label: '🚁 Extraction LZ', color: '#4ade80', r: 3.6, glb: 'chopper.glb' },
    { kind: 'player_spawn',  label: '🎯 Player Spawn',  color: '#38bdf8', r: 0.8, glb: '' },
  ];

  let sceneItems = [];
  let activeKind = PALETTE[0].kind;
  const ARENA_HALF = 40;

  function drawSceneCanvas() {
    const cv = document.getElementById('scene-composer-canvas');
    if (!cv) return;
    const ctx = cv.getContext('2d');
    const W = cv.width, H = cv.height;
    ctx.fillStyle = '#0f172a';
    ctx.fillRect(0, 0, W, H);
    // Cross-roads
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(W * 0.44, 0, W * 0.12, H);
    ctx.fillRect(0, H * 0.44, W, H * 0.12);
    // Grid lines
    ctx.strokeStyle = 'rgba(148,163,184,0.12)';
    for (let i = 0; i <= 16; i++) {
      const p = (i / 16) * W;
      ctx.beginPath(); ctx.moveTo(p, 0); ctx.lineTo(p, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, p); ctx.lineTo(W, p); ctx.stroke();
    }
    // Draw placed items
    for (const it of sceneItems) {
      const pal = PALETTE.find(p => p.kind === it.kind) || PALETTE[0];
      const px = ((it.x + ARENA_HALF) / (ARENA_HALF * 2)) * W;
      const py = ((it.z + ARENA_HALF) / (ARENA_HALF * 2)) * H;
      const pr = Math.max(6, (pal.r / (ARENA_HALF * 2)) * W);
      ctx.fillStyle = pal.color;
      ctx.beginPath(); ctx.arc(px, py, pr, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#f8fafc';
      ctx.font = '10px sans-serif';
      ctx.fillText(it.kind, px + pr + 3, py + 3);
    }
    const cnt = document.getElementById('scene-item-count');
    if (cnt) cnt.textContent = `${sceneItems.length} placed`;
  }

  window.openSceneComposer = function () {
    let modal = document.getElementById('scene-composer-modal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'scene-composer-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(2,6,23,0.82);z-index:9999;display:flex;align-items:center;justify-content:center;';
      modal.innerHTML = `
        <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;padding:16px;width:760px;max-width:95vw;color:#e2e8f0;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong style="font-size:15px;">🗺 CodeForge Scene / Level Composer (Exports level.json)</strong>
            <button class="btn btn-secondary btn-sm" onclick="document.getElementById('scene-composer-modal').style.display='none'">✕ Close</button>
          </div>
          <div style="display:flex;gap:12px;">
            <div style="width:190px;display:flex;flex-direction:column;gap:5px;">
              <div style="font-size:11px;color:#94a3b8;">Click palette then click map:</div>
              <div id="scene-palette" style="display:flex;flex-direction:column;gap:4px;max-height:360px;overflow:auto;"></div>
              <input id="scene-name-in" type="text" value="quarantine_city_v9" style="margin-top:6px;padding:5px;background:#1e293b;border:1px solid #334155;color:#fff;border-radius:6px;" />
              <div style="display:flex;gap:4px;">
                <button class="btn btn-secondary btn-sm" style="flex:1;" onclick="window._sceneUndo()">↶ Undo</button>
                <button class="btn btn-danger btn-sm" style="flex:1;" onclick="window._sceneClear()">Clear</button>
              </div>
              <button class="btn btn-green btn-sm" onclick="window._sceneSaveAndExport()">💾 Save &amp; Export level.json</button>
              <div id="scene-item-count" style="font-size:11px;color:#7dd3fc;">0 placed</div>
              <div id="scene-status" style="font-size:11px;color:#4ade80;"></div>
            </div>
            <canvas id="scene-composer-canvas" width="520" height="520" style="border:1px solid #334155;border-radius:8px;cursor:crosshair;"></canvas>
          </div>
        </div>`;
      document.body.appendChild(modal);
      const palDiv = document.getElementById('scene-palette');
      PALETTE.forEach(p => {
        const b = document.createElement('button');
        b.className = 'btn btn-secondary btn-sm';
        b.style.cssText = `text-align:left;border-left:4px solid ${p.color};`;
        b.textContent = p.label;
        b.onclick = () => { activeKind = p.kind; };
        palDiv.appendChild(b);
      });
      const cv = document.getElementById('scene-composer-canvas');
      cv.onclick = (e) => {
        const r = cv.getBoundingClientRect();
        const nx = (e.clientX - r.left) / r.width;
        const nz = (e.clientY - r.top) / r.height;
        const x = Math.round(((nx * 2 - 1) * ARENA_HALF) * 10) / 10;
        const z = Math.round(((nz * 2 - 1) * ARENA_HALF) * 10) / 10;
        const pal = PALETTE.find(p => p.kind === activeKind) || PALETTE[0];
        sceneItems.push({ kind: activeKind, glb: pal.glb, x, z, rotY: 0, colR: pal.r });
        drawSceneCanvas();
      };
    }
    modal.style.display = 'flex';
    drawSceneCanvas();
  };

  window._sceneUndo = () => { sceneItems.pop(); drawSceneCanvas(); };
  window._sceneClear = () => { sceneItems = []; drawSceneCanvas(); };
  window._sceneSaveAndExport = async () => {
    const name = (document.getElementById('scene-name-in') || {}).value || 'quarantine_city_v9';
    const dest = (document.getElementById('export-dest-folder') || {}).value || localStorage.getItem('codeforge_export_folder') || prompt('Game folder to export into:', '');
    if (!dest) return;
    const st = document.getElementById('scene-status');
    try {
      await fetch('/api/scene/save', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, arena_half: ARENA_HALF, weather: 'rain_night', items: sceneItems }),
      });
      const er = await fetch('/api/scene/export', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, dest_folder: dest }),
      });
      const ed = await er.json();
      if (st) st.textContent = `Exported -> ${ed.exported}`;
    } catch (e) {
      if (st) st.textContent = `Err: ${e.message}`;
    }
  };
})();
