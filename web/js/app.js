// ---- Toast notifications (replace blocking alert() popups) ----
    function showToast(msg, kind) {
      let stack = document.getElementById('toast-stack');
      if (!stack) { stack = document.createElement('div'); stack.id = 'toast-stack'; document.body.appendChild(stack); }
      const text = String(msg ?? '');
      kind = kind || (/\b(error|failed|fail|could not|cannot|can't|invalid|not found|offline)\b/i.test(text) ? 'error'
             : /^(type|select|pick|choose|enter|load|generate|open|add)\b/i.test(text) ? 'warn' : 'info');
      const t = document.createElement('div');
      t.className = 'toast toast-' + kind;
      t.innerHTML = `<span class="toast-icon">${kind === 'error' ? '⚠' : kind === 'warn' ? 'ℹ' : '✔'}</span><span class="toast-msg"></span><button class="toast-x" title="Dismiss">✕</button>`;
      t.querySelector('.toast-msg').textContent = text;
      t.querySelector('.toast-x').onclick = () => t.remove();
      stack.appendChild(t);
      while (stack.children.length > 4) stack.firstChild.remove();
      setTimeout(() => { t.classList.add('toast-out'); setTimeout(() => t.remove(), 400); }, kind === 'error' ? 9000 : 4500);
    }
    window.showToast = showToast;
    window.alert = (m) => showToast(m);

    let assets = [], currentAsset = null, activeTab = 'generate', activeFilter = 'all';
    let tileMode = false, activeMapKey = 'diff', active2DAnim = null;
    let projectsData = null, aiSettingsData = null;
    let rigImg = null, editRig = null, dragTarget = null, ikMode = false, heatmapImg = null, showHeatmap = false;
    let rigUndoStack = [], rigRedoStack = [];

    const CODE_3D_TEMPLATE = `m_stone = mb.add_material("stone", (118, 124, 130), metallic=0.1, roughness=0.85)\nm_glow = mb.add_material("rune", (45, 225, 245), emissive_rgb=(45, 225, 245), emissive_strength=1.5)\nmb.add_box((0.9, 0.25, 0.9), m_stone, pos=(0, 0.125, 0))\nmb.add_cylinder(0.28, 0.34, 2.2, m_stone, segments=8, pos=(0, 1.35, 0))\nmb.add_sphere(0.24, m_glow, pos=(0, 2.75, 0))`;
    const CODE_2D_TEMPLATE = `out_image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))\nd = ImageDraw.Draw(out_image)\nd.ellipse([96, 20, 160, 84], fill=(120, 180, 110, 255), outline=(20, 25, 20, 255), width=4)\nd.rounded_rectangle([92, 76, 164, 168], radius=12, fill=(75, 92, 115, 255), outline=(20, 25, 20, 255), width=4)`;

    function openModal(id) { document.getElementById(id).style.display = 'flex'; }
    function closeModal(id) { document.getElementById(id).style.display = 'none'; }
    function esc(s) { return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }

    async function checkAI() {
      const res = await fetch('/api/ai/status');
      const d = await res.json();
      document.getElementById('ai-pill').classList.toggle('online', !!d.online);
      document.getElementById('ai-status-text').textContent = d.online ? `${d.model} Online` : (d.status === 'not configured' ? 'AI: not set up' : d.status === 'loading model' ? 'AI loading...' : 'AI Offline');
      const aiOpt = document.getElementById('gen-engine-ai-opt');
      if (aiOpt) aiOpt.textContent = `🤖 ${d.model || 'Loaded AI Model'} (PS2/PS3 High-Detail)`;
      const animAiOpt = document.querySelector('#anim-engine option[value="tiel"]');
      if (animAiOpt) animAiOpt.textContent = `🤖 ${d.model || 'Loaded AI Model'} (AI Keyframes)`;
      const sfxAiOpt = document.querySelector('#sfx-engine option[value="tiel"]');
      if (sfxAiOpt) sfxAiOpt.textContent = `🤖 ${d.model || 'Loaded AI Model'} (Custom DSP Code)`;
      if (d.online) { document.getElementById('gen-engine').value = 'tiel'; document.getElementById('anim-engine').value = 'procedural'; }
      else { document.getElementById('gen-engine').value = 'procedural'; document.getElementById('anim-engine').value = 'procedural'; }
      const bl = d.blender || {};
      const vr = bl.vram || {};
      document.getElementById('blender-pill').classList.toggle('online', !!bl.available);
      if (bl.available && vr.detected) {
        const modeLbl = vr.co_op_cpu_bake ? 'Co-Op Safe' : 'GPU Bake';
        document.getElementById('blender-status-text').textContent = `Blender · ${modeLbl} (${vr.usage_pct}% VRAM)`;
        document.getElementById('blender-pill').title = `${vr.gpu_name}: ${vr.used_mb} / ${vr.total_mb} MiB VRAM used`;
      } else {
        document.getElementById('blender-status-text').textContent = bl.available ? 'Blender Ready' : 'Blender not found';
      }
      if (d.howto) {
        const primed = d.prime && d.prime.primed;
        document.getElementById('copilot-howto-badge').textContent = primed
          ? `📖 Manual primed into ${d.model} (${d.howto.chars} chars)`
          : `📖 how to for ai.md ready (${d.howto.chars} chars)`;
      }

      const sres = await fetch('/api/ai/settings');
      aiSettingsData = await sres.json();
      if (window.fillAISettingsForm) window.fillAISettingsForm(aiSettingsData);
      pollGpuQueue();
    }

    async function pollGpuQueue(manual) {
      const pill = document.getElementById('gpu-pill');
      const txt = document.getElementById('gpu-status-text');
      if (!pill || !txt) return;
      try {
        const r = await fetch('/api/gpu-queue/status');
        if (!r.ok) return;
        const d = await r.json();
        const lv = d.low_vram_mode ? ' · Low-VRAM' : '';
        const busy = !!d.busy;
        const waiting = d.waiting || 0;
        pill.classList.toggle('busy', busy || waiting > 0);
        if (busy) {
          txt.textContent = `GPU: ${d.active_task || 'busy'}${waiting ? ` (+${waiting} waiting)` : ''}${lv}`;
          pill.title = `GPU queue running "${d.active_task || 'task'}" (${d.active_for_s || 0}s)` +
            (waiting ? ` · ${waiting} waiting` : '') + (d.low_vram_mode ? ' · Low-VRAM Mode on' : '');
        } else if (waiting > 0) {
          txt.textContent = `GPU: ${waiting} waiting${lv}`;
          pill.title = `${waiting} GPU task(s) waiting in the queue`;
        } else {
          txt.textContent = `GPU Queue: idle${lv}`;
          pill.title = `GPU queue idle · ${d.total_served || 0} task(s) served` + (d.low_vram_mode ? ' · Low-VRAM Mode on' : '');
        }
        if (manual && typeof showToast === 'function') {
          const last = d.unload && d.unload.last;
          let msg = `GPU queue: ${d.total_served || 0} task(s) served, ${busy ? 'busy' : 'idle'}` + (d.low_vram_mode ? ' · Low-VRAM on' : '');
          if (last) msg += ` · last unload ${last.ok ? 'ok' : 'failed'}`;
          showToast(msg);
        }
      } catch (e) { /* keep the last shown state */ }
    }

    // applyProviderPreset / saveAISettings live in ai_connect.js

    async function launchTiel() {
      const r = await fetch('/api/ai/launch', { method: 'POST' });
      const d = await r.json();
      alert(r.ok ? 'Started your AI server. Press ↻ Status once its model has loaded.' : d.detail);
    }

    async function loadProjects() {
      const res = await fetch('/api/projects');
      projectsData = await res.json();
      const sel = document.getElementById('project-select');
      if (!sel || sel.tagName !== 'SELECT') return;
      sel.innerHTML = '<option value="all">All Projects</option>';
      for (const [pid, p] of Object.entries(projectsData.projects || {})) {
        const opt = document.createElement('option'); opt.value = pid; opt.textContent = p.name;
        if (pid === projectsData.active_project) opt.selected = true;
        sel.appendChild(opt);
      }
      const bsel = document.getElementById('batch-pack-select');
      bsel.innerHTML = '';
      for (const name of (projectsData.batch_presets || [])) {
        const o = document.createElement('option'); o.value = name; o.textContent = name; bsel.appendChild(o);
      }
      syncStyleBibleUI();
    }

    function syncStyleBibleUI() {
      const pid = document.getElementById('project-select').value;
      const sb = (projectsData && projectsData.projects && projectsData.projects[pid] && projectsData.projects[pid].style_bible) || {};
      document.getElementById('sb-enabled').checked = !!sb.enabled;
      document.getElementById('sb-style').value = sb.art_style || '';
      document.getElementById('sb-palette').value = (sb.palette || []).join(', ');
      document.getElementById('sb-notes').value = sb.notes || '';
    }

    async function saveStyleBible() {
      const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
      const name = (projectsData.projects[pid] && projectsData.projects[pid].name) || 'Default Workspace';
      await fetch('/api/projects', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          project_id: pid, name,
          style_bible: {
            enabled: document.getElementById('sb-enabled').checked,
            art_style: document.getElementById('sb-style').value.trim(),
            palette: document.getElementById('sb-palette').value.split(',').map(s => s.trim()).filter(Boolean),
            notes: document.getElementById('sb-notes').value.trim(),
          },
        }),
      });
      closeModal('style-modal'); loadProjects();
    }

    function switchProject(pid) { syncStyleBibleUI(); loadAssets(); }

    function switchTab(tab) {
      if (tab === 'audio') { tab = 'generate'; setGenCategory('audio'); }
      activeTab = tab;
      for (const t of ['generate', 'rig', 'animate', 'code', 'engine', 'design']) {
        const p = document.getElementById('panel-' + t);
        const b = document.getElementById('tab-' + t + '-btn');
        if (p) p.classList.toggle('active', t === tab);
        if (b) b.classList.toggle('active', t === tab);
      }
      if (tab === 'design' && typeof kitRefresh === 'function') kitRefresh();
      if (currentAsset) renderViewport(currentAsset);
    }

    function setFilter(f, btn) {
      activeFilter = f;
      document.querySelectorAll('#gallery-filters .pill').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      renderGallery();
    }

    function getFilteredAssets() {
      const q = (document.getElementById('gallery-search').value || '').toLowerCase().trim();
      return assets.filter(a => {
        if (activeFilter === 'fav' && !a.favorite) return false;
        if (activeFilter === 'rigged' && !a.rig) return false;
        if (activeFilter === 'animated' && !(a.animations && a.animations.length)) return false;
        if (!['all', 'fav', 'rigged', 'animated'].includes(activeFilter) && a.spec.category !== activeFilter) return false;
        if (q) {
          const hay = `${a.spec.filename_slug} ${a.spec.prompt} ${(a.tags || []).join(' ')}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
    }

    async function loadAssets() {
      const pid = document.getElementById('project-select').value || 'default';
      const res = await fetch(`/api/assets?project_id=${encodeURIComponent(pid)}`);
      const data = await res.json();
      assets = data.assets || [];
      window.allAssets = assets;
      const savedFolder = localStorage.getItem('codeforge_export_folder') || '';
      if (!document.getElementById('export-dest-folder').value && savedFolder) document.getElementById('export-dest-folder').value = savedFolder;
      renderGallery();
      if (assets.length > 0 && !currentAsset) selectAsset(assets[0]);
      loadClipLibrary();
    }

    async function loadClipLibrary() {
      const res = await fetch('/api/clips');
      const d = await res.json();
      const sel = document.getElementById('clip-lib-select');
      sel.innerHTML = '<option value="">📚 Clip Library (' + (d.clips || []).length + ')</option>';
      for (const c of (d.clips || [])) {
        const o = document.createElement('option'); o.value = c.id; o.textContent = `[${c.dimension}] ${c.clip.name}`; sel.appendChild(o);
      }
    }

    function renderGallery() {
      const list = document.getElementById('gallery-list');
      const shown = getFilteredAssets();
      document.getElementById('gallery-count').textContent = shown.length;
      list.innerHTML = '';
      for (const a of shown) {
        const div = document.createElement('div');
        div.className = 'gallery-item' + (currentAsset && currentAsset.id === a.id ? ' active' : '');
        const tag = a.spec.category === 'model_3d' ? '3D' : (a.spec.category === 'texture_2d' ? 'PBR' : (a.spec.category === 'audio_sfx' ? 'SFX' : '2D'));
        const cardSeed = getSeedFromAsset(a);
        div.innerHTML = `
          <img src="/output/${esc(a.id)}/${esc(a.preview_file)}" alt="" />
          <div class="gallery-meta" style="min-width:0;flex:1;">
            <div class="gallery-name">${a.favorite ? '★ ' : ''}${esc(a.spec.filename_slug)}</div>
            <div class="gallery-sub">${tag}${a.rig ? ' 🦴' : ''}${(a.animations && a.animations.length) ? ' 🎬' + a.animations.length : ''}${a.physics ? ' ⚙' : ''} · ${esc(a.spec.archetype)}${cardSeed !== null ? ` <span class="seed-badge" title="Click to copy seed" onclick="event.stopPropagation();copySeed(${cardSeed})">🎯 ${cardSeed}</span>` : ''}</div>
          </div>
          <button class="btn btn-danger btn-sm" type="button" title="Delete Asset" onclick="deleteAssetFromSidebar(event, '${esc(a.id)}', '${esc(a.spec.filename_slug)}')" style="padding:2px 6px;font-size:11px;flex-shrink:0;">🗑</button>`;
        div.onclick = () => selectAsset(a);
        list.appendChild(div);
      }
    }

    async function deleteAssetFromSidebar(ev, assetId, slug) {
      if (ev) ev.stopPropagation();
      if (!confirm(`Delete "${slug || assetId}" from this workspace?`)) return;
      const r = await fetch(`/api/assets/${encodeURIComponent(assetId)}`, { method: 'DELETE' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        return alert('Delete failed: ' + (d.detail || r.status));
      }
      if (currentAsset && currentAsset.id === assetId) resetViewportToEmpty();
      await loadAssets();
      await refreshWorkspaceHeader();
    }

    function resetViewportToEmpty() {
      currentAsset = null;
      window.currentAsset = null;
      window.currentAssetId = null;
      const eh = document.getElementById('empty-hint');
      if (eh) eh.style.display = 'flex';
      for (const id of ['preview-img', 'audio-player', 'tile-grid', 'rig-canvas-2d', 'canvas-3d']) {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
      }
      const vt = document.getElementById('viewport-title');
      if (vt) vt.textContent = 'Viewport — Ready';
      const vc = document.getElementById('viewport-controls');
      if (vc) vc.innerHTML = '';
      const vb = document.getElementById('viewport-seed-badge');
      if (vb) { vb.style.display = 'none'; vb.textContent = ''; vb.dataset.seed = ''; }
    }

    function selectAsset(asset) {
      if (!currentAsset || !asset || currentAsset.id !== asset.id) activeTimelineAnim = null;
      currentAsset = asset;
      window.currentAsset = asset;
      window.currentAssetId = asset ? asset.id : null;
      tileMode = false; activeMapKey = 'diff'; showHeatmap = false; heatmapImg = null;
      active2DAnim = (asset.animations && asset.animations.length) ? asset.animations[asset.animations.length - 1] : null;
      editRig = asset.rig ? JSON.parse(JSON.stringify(asset.rig)) : null;
      rigUndoStack = []; rigRedoStack = [];

      document.getElementById('empty-hint').style.display = 'none';
      ['export-btn', 'delete-btn', 'fav-btn', 'share-recipe-btn', 'gen-lods-btn', 'gen-physics-btn', 'dup-btn'].forEach(id => { const el = document.getElementById(id); if (el) el.disabled = false; });
      document.getElementById('fav-btn').textContent = asset.favorite ? '★ Fav' : '☆ Fav';
      document.getElementById('export-status').style.display = 'none';
      if (isSeedLocked()) {
        const lockedSeed = getSeedFromAsset(asset);
        const seedEl = document.getElementById('seed-input');
        if (lockedSeed !== null && seedEl) seedEl.value = lockedSeed;
      }
      const vSeedBadge = document.getElementById('viewport-seed-badge');
      if (vSeedBadge) {
        const sVal = getSeedFromAsset(asset);
        if (sVal !== null) {
          vSeedBadge.style.display = 'inline-flex';
          vSeedBadge.dataset.seed = String(sVal);
          vSeedBadge.textContent = `🎯 Seed ${sVal} · 📋 copy`;
        } else { vSeedBadge.style.display = 'none'; vSeedBadge.dataset.seed = ''; }
      }

      renderGallery(); renderViewport(asset); renderInspector(asset); renderPackedClipsBar(asset); loadVersions(asset.id);
    }

    function renderViewport(asset) {
      const title = document.getElementById('viewport-title'), ctrls = document.getElementById('viewport-controls');
      const img = document.getElementById('preview-img'), grid = document.getElementById('tile-grid');
      const c3d = document.getElementById('canvas-3d'), rigCanvas = document.getElementById('rig-canvas-2d');
      const audioEl = document.getElementById('audio-player'), sheetStrip = document.getElementById('sheet-strip'), tlBox = document.getElementById('timeline-box');

      ctrls.innerHTML = ''; img.style.display = 'none'; grid.style.display = 'none'; c3d.style.display = 'none';
      rigCanvas.style.display = 'none'; audioEl.style.display = 'none'; sheetStrip.style.display = 'none'; tlBox.style.display = 'none';
      ['add-bone-btn', 'save-rig-btn', 'ik-toggle-btn', 'heatmap-btn'].forEach(id => document.getElementById(id).style.display = 'none');
      const r3dPanel = document.getElementById('rig-3d-editor');
      const rEmpty = document.getElementById('rig-empty-hint');
      if (r3dPanel) r3dPanel.style.display = 'none';
      if (rEmpty) rEmpty.style.display = 'none';
      if (window.clear3DSkeletonEditor && activeTab !== 'rig') window.clear3DSkeletonEditor();

      const cat = asset.spec.category;
      title.textContent = `${asset.spec.filename_slug} (${cat}) — ${asset.engine || 'procedural'}`;

      if (cat === 'audio_sfx') {
        img.src = `/output/${asset.id}/${asset.preview_file}`; img.style.display = 'block';
        audioEl.loop = !!(asset.stats && asset.stats.loop);
        audioEl.src = `/output/${asset.id}/${asset.files.audio}?t=${Date.now()}`; audioEl.style.display = 'block';
        if (activeTab === 'rig' && rEmpty) {
          document.getElementById('rig-empty-msg').innerHTML = '<b>Audio assets do not use bones.</b> Select a 2D sprite or 3D model from the Asset Library on the left.';
          rEmpty.style.display = 'block';
        }
        return;
      }

      if (activeTab === 'rig' && cat === 'sprite_2d') {
        rigCanvas.style.display = 'block';
        ['add-bone-btn', 'save-rig-btn', 'ik-toggle-btn', 'heatmap-btn'].forEach(id => document.getElementById(id).style.display = 'inline-block');
        load2DRigCanvas(`/output/${asset.id}/${asset.files.sprite}`);
        open3DRigBlueprintEditor();
        return;
      }

      if (cat === 'model_3d') {
        if (activeTab === 'rig') open3DRigBlueprintEditor(false);
        const glbKey = asset.files.animated_glb ? 'animated_glb' : 'glb';
        if (window.load3DModel) {
          window.load3DModel(`/output/${asset.id}/${asset.files[glbKey]}`, `/output/${asset.id}/${asset.files.preview}`, (clipNames, hasSkinned) => {
            ctrls.innerHTML = '';
            const bSpin = mkPill('Spin', true, () => bSpin.classList.toggle('active', window.toggleAutoRotate()));
            const bWire = mkPill('Wire', false, () => bWire.classList.toggle('active', window.toggleWireframe()));
            const bPhys = mkPill('🕹 Test Physics', false, async () => {
              if (window.isPhysicsActive && window.isPhysicsActive()) {
                window.stopPhysicsSandbox();
                bPhys.classList.remove('active');
                return;
              }
              if (!asset.physics) {
                bPhys.textContent = '⚙ Init...';
                const r = await fetch('/api/physics', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: asset.id }) });
                if (r.ok) { const u = await r.json(); asset.physics = u.physics; asset.files = u.files; updateAssetInList(u); renderInspector(u); }
                bPhys.textContent = '🕹 Test Physics';
              }
              if (asset.physics && window.startPhysicsSandbox(asset.physics)) bPhys.classList.add('active');
            });
            ctrls.append(bSpin, bWire, bPhys);
            // Game-readiness QA pill (scale, ground pivot, per-part metallic, rig)
            const bQA = mkPill('QA …', false, () => {
              const q = bQA._qa; if (!q) return;
              showToast(q.ok ? 'Game-ready: scale, pivot, materials and rig all pass.' : ('QA issues:\n• ' + q.issues.join('\n• ')), q.ok ? 'success' : 'warn');
            });
            ctrls.append(bQA);
            (async () => {
              try {
                const q = asset.qa || await (await fetch(`/api/qa/${encodeURIComponent(asset.id)}`)).json();
                bQA._qa = q;
                bQA.textContent = q.ok ? '✅ Game-ready' : `⚠ QA ${q.issues.length}`;
                bQA.title = q.ok ? 'Passes CodeForge game-readiness QA' : q.issues.join('\n');
              } catch (e) { bQA.textContent = 'QA ?'; }
            })();
            if (activeTab !== 'rig') {
              const bAdv = mkPill('🎯 Pose Bones', advancedPoseOn, () => { toggleAdvanced3DPose(); bAdv.classList.toggle('active', advancedPoseOn); });
              ctrls.append(bAdv);
              if (hasSkinned) { const bSk = mkPill('🦴 Skel', false, () => bSk.classList.toggle('active', window.toggleSkeleton3D())); ctrls.append(bSk); }
            }
            if (activeTab === 'rig') {
              setTimeout(() => open3DRigBlueprintEditor(true), 80);
            }
            if (clipNames.length && activeTab !== 'rig') {
              const bPl = mkPill('⏯', true, () => bPl.classList.toggle('active', window.toggle3DPlay()));
              const bSfx = mkPill('🔊 SFX', animSfxEnabled, () => { animSfxEnabled = !animSfxEnabled; bSfx.classList.toggle('active', animSfxEnabled); });
              ctrls.append(bPl, bSfx);
              clipNames.forEach((cn, i) => {
                const cp = mkPill('🎬 ' + cn, i === clipNames.length - 1, () => { window.play3DClip(i); renderTimeline(asset.animations[i]); });
                ctrls.append(cp);
              });
              renderTimeline(asset.animations[asset.animations.length - 1]);
            }
          });
        }
        if (asset.files.multidir_sheet) {
          sheetStrip.style.display = 'block';
          document.getElementById('sheet-img').src = `/output/${asset.id}/${asset.files.multidir_sheet}?t=${Date.now()}`;
        }
      } else if (cat === 'texture_2d') {
        const maps = ['diff', 'nor', 'nor_dx', 'rough', 'bump', 'ao', 'orm', 'unity_maskmap'].filter(k => asset.files[k]);
        const showMap = key => {
          activeMapKey = key;
          const url = `/output/${asset.id}/${asset.files[key]}`;
          if (tileMode) { img.style.display = 'none'; grid.style.display = 'grid'; grid.querySelectorAll('img').forEach(el => el.src = url); }
          else { grid.style.display = 'none'; img.src = url; img.style.display = 'block'; }
          ctrls.querySelectorAll('.map-pill').forEach(p => p.classList.toggle('active', p.dataset.key === key));
        };
        maps.forEach(k => { const b = mkPill(k.toUpperCase(), k === activeMapKey, () => showMap(k)); b.classList.add('map-pill'); b.dataset.key = k; ctrls.append(b); });
        const tb = mkPill('2×2 Tile', false, () => { tileMode = !tileMode; tb.classList.toggle('active', tileMode); showMap(activeMapKey); });
        ctrls.append(tb); showMap(maps[0]);
      } else {
        const showGif = (activeTab === 'animate' && active2DAnim && active2DAnim.gif_file);
        const url = showGif ? `/output/${asset.id}/${active2DAnim.gif_file}?t=${Date.now()}` : `/output/${asset.id}/${asset.preview_file}?t=${Date.now()}`;
        img.src = url; img.style.display = 'block'; img.classList.toggle('pixelated', !!asset.spec.pixel_art);
        if (asset.files.normal_2d) {
          const nb = mkPill('2D Normal Map', false, () => {
            const on = nb.classList.toggle('active');
            img.src = on ? `/output/${asset.id}/${asset.files.normal_2d}` : url;
          });
          ctrls.append(nb);
        }
        if (showGif && active2DAnim.sheet_file) {
          sheetStrip.style.display = 'block';
          document.getElementById('sheet-img').src = `/output/${asset.id}/${active2DAnim.sheet_file}?t=${Date.now()}`;
          renderTimeline(active2DAnim);
        }
      }
    }

    let activeTimelineAnim = null, selectedEditBone = null, animSfxEnabled = true, lastAnimTime = 0, sfxAudioCache = {};

    window.on3DTimeUpdate = function(curTime, clipDur) {
      const scrub = document.getElementById('tl-scrubber');
      const lbl = document.getElementById('tl-time-label');
      if (scrub && document.activeElement !== scrub) {
        scrub.max = Math.max(0.1, clipDur);
        scrub.value = curTime;
      }
      if (lbl) lbl.textContent = `${curTime.toFixed(2)}s / ${(clipDur || 1).toFixed(2)}s`;

      // Frame-synced SFX trigger playback!
      if (animSfxEnabled && currentAsset && activeTimelineAnim && activeTimelineAnim.sfx_events) {
        for (const ev of activeTimelineAnim.sfx_events) {
          const tEv = ev.t || 0;
          const crossed = (curTime >= lastAnimTime)
            ? (lastAnimTime <= tEv && curTime >= tEv)
            : (lastAnimTime <= tEv || curTime >= tEv);
          if (crossed && ev.file) {
            const url = `/output/${currentAsset.id}/${ev.file}`;
            if (!sfxAudioCache[url]) sfxAudioCache[url] = new Audio(url);
            try { sfxAudioCache[url].currentTime = 0; sfxAudioCache[url].volume = 0.65; sfxAudioCache[url].play().catch(() => {}); } catch {}
          }
        }
      }
      lastAnimTime = curTime;
    };

    let animMode = 'ai';

    function setAnimMode(mode) {
      animMode = (mode === 'manual') ? 'manual' : 'ai';
      const aiPanel = document.getElementById('anim-mode-ai-panel');
      const manPanel = document.getElementById('anim-mode-manual-panel');
      const bAi = document.getElementById('anim-mode-ai-btn');
      const bMan = document.getElementById('anim-mode-manual-btn');
      const hint = document.getElementById('anim-mode-hint');
      if (aiPanel) aiPanel.style.display = animMode === 'ai' ? 'block' : 'none';
      if (manPanel) manPanel.style.display = animMode === 'manual' ? 'block' : 'none';
      if (bAi) { bAi.classList.toggle('btn-purple', animMode === 'ai'); bAi.classList.toggle('btn-secondary', animMode !== 'ai'); }
      if (bMan) { bMan.classList.toggle('btn-purple', animMode === 'manual'); bMan.classList.toggle('btn-secondary', animMode !== 'manual'); }
      if (hint) {
        hint.textContent = animMode === 'ai'
          ? 'Generate with AI, then refine any frame with a prompt!'
          : 'Manual Studio: drag 3D joints & stamp every frame yourself!';
      }
      const kfEd = document.getElementById('kf-pose-editor');
      const manTools = document.getElementById('manual-tl-tools');
      if (manTools) manTools.style.display = animMode === 'manual' ? 'inline-flex' : 'none';
      if (animMode === 'manual') {
        if (kfEd && activeTimelineAnim) kfEd.style.display = 'block';
        if (currentAsset && currentAsset.spec.category === 'model_3d') toggleAdvanced3DPose(true);
      } else {
        if (kfEd) kfEd.style.display = 'none';
        if (advancedPoseOn) toggleAdvanced3DPose(false);
      }
    }

    async function runAIFrameRefine() {
      if (!currentAsset || !activeTimelineAnim) return alert('Generate or select an animation clip first (Step 1)!');
      const input = document.getElementById('ai-frame-refine-input');
      const instruction = (input && input.value.trim()) || '';
      if (!instruction) return alert('Describe what you want changed on this frame (e.g. "raise right knee higher and lean back").');
      const btn = document.getElementById('ai-frame-refine-btn');
      const t = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      const useAi = (document.getElementById('anim-engine')?.value === 'tiel');
      if (btn) { btn.disabled = true; btn.textContent = '✨ Refining...'; }
      try {
        const r = await fetch('/api/animate/claymation/assist', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            asset_id: currentAsset.id,
            clip_name: activeTimelineAnim.name,
            mode: 'refine_frame',
            instruction,
            t,
            easing: document.getElementById('clay-easing')?.value || 'ease_in_out',
            use_ai: useAi,
          }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || 'Frame refine failed');
        updateAssetInList(d);
        selectAsset(d);
        setTimeout(() => {
          const scrub = document.getElementById('tl-scrubber');
          if (scrub) { scrub.value = t.toFixed(3); onScrubTimeline(t); }
        }, 350);
      } catch (e) {
        alert(e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = '✨ Refine This Frame'; }
      }
    }

    function updateRefineFrameBadge(t) {
      const badge = document.getElementById('ai-refine-frame-badge');
      if (!badge) return;
      const fps = (activeTimelineAnim && activeTimelineAnim.fps) || 12;
      const fIdx = Math.round((parseFloat(t) || 0) * fps);
      badge.textContent = `🎯 Frame F${fIdx} · ${(parseFloat(t) || 0).toFixed(2)}s`;
    }

    function onScrubTimeline(val) {
      const t = parseFloat(val) || 0;
      const dur = (activeTimelineAnim && activeTimelineAnim.duration) || 1;
      const fps = (activeTimelineAnim && activeTimelineAnim.fps) || 12;
      const fIdx = Math.round(t * fps);
      document.getElementById('tl-time-label').textContent = `F${fIdx} · ${t.toFixed(2)}s`;
      updateRefineFrameBadge(t);
      if (window.set3DClipTime) window.set3DClipTime(t);
    }

    function openBonePoseEditor(boneName, kfs) {
      selectedEditBone = boneName;
      document.getElementById('kf-pose-editor').style.display = 'block';
      document.getElementById('kf-edit-bone-lbl').textContent = '🦴 ' + boneName;
      const curT = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      let nearest = (kfs && kfs[0]) || { rot: [0, 0, 0], pos: [0, 0, 0] };
      let bestDist = 999;
      for (const k of (kfs || [])) {
        const d = Math.abs((k.t || 0) - curT);
        if (d < bestDist) { bestDist = d; nearest = k; }
      }
      const r = Array.isArray(nearest.rot) ? nearest.rot : [0, 0, nearest.rot || 0];
      const p = Array.isArray(nearest.pos) ? nearest.pos : [0, 0, 0];
      document.getElementById('kf-rx').value = r[0] || 0;
      document.getElementById('kf-ry').value = r[1] || 0;
      document.getElementById('kf-rz').value = r[2] || 0;
      document.getElementById('kf-pz').value = p[2] || 0;
    }

    let copiedPose = null, onionOn = false, advancedPoseOn = false;

    window.on3DBoneSelected = function(boneName, rotDeg, posOff) {
      selectedEditBone = boneName;
      const box = document.getElementById('kf-pose-editor');
      if (box) box.style.display = 'block';
      const lbl = document.getElementById('kf-edit-bone-lbl');
      if (lbl) lbl.textContent = '🦴 ' + boneName;
      if (rotDeg) {
        document.getElementById('kf-rx').value = rotDeg[0] || 0;
        document.getElementById('kf-ry').value = rotDeg[1] || 0;
        document.getElementById('kf-rz').value = rotDeg[2] || 0;
      }
      if (posOff) {
        document.getElementById('kf-px').value = posOff[0] || 0;
        document.getElementById('kf-py').value = posOff[1] || 0;
        document.getElementById('kf-pz').value = posOff[2] || 0;
      }
    };
    window.on3DBoneChanged = window.on3DBoneSelected;

    function toggleAdvanced3DPose(forceState) {
      if (!window.enable3DInteractivePose) return;
      const target = (typeof forceState === 'boolean') ? forceState : !advancedPoseOn;
      advancedPoseOn = window.enable3DInteractivePose(target);
      const b = document.getElementById('gizmo-pose-btn');
      if (b) b.classList.toggle('btn-purple', advancedPoseOn);
      if (advancedPoseOn) {
        document.getElementById('timeline-box').style.display = 'block';
        document.getElementById('kf-pose-editor').style.display = 'block';
      }
    }

    function setGizmoTool(mode) {
      if (window.set3DGizmoMode) window.set3DGizmoMode(mode);
      const br = document.getElementById('gizmo-rot-btn'), bm = document.getElementById('gizmo-mov-btn');
      if (br) br.classList.toggle('btn-purple', mode === 'rotate');
      if (bm) bm.classList.toggle('btn-purple', mode === 'translate');
    }

    async function add3DBoneToSkeleton() {
      if (!currentAsset) return;
      if (!currentAsset.rig || !currentAsset.rig.bones) {
        await runAutoRig();
      }
      switchTab('rig');
      setTimeout(() => {
        open3DRigBlueprintEditor();
        add3DRigBoneBlueprint();
      }, 220);
    }

    async function remove3DBoneFromSkeleton() {
      if (!currentAsset || !currentAsset.rig || !selectedEditBone) return;
      if (selectedEditBone === 'root') return alert('Cannot remove the root bone.');
      const skel = JSON.parse(JSON.stringify(currentAsset.rig));
      skel.bones = skel.bones.filter(b => b.name !== selectedEditBone);
      const r = await fetch('/api/rig/save', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, skeleton: skel }) });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
      setTimeout(() => toggleAdvanced3DPose(true), 450);
    }

    async function saveRearranged3DSkeleton() {
      if (!currentAsset || !currentAsset.rig || !window.get3DJointWorldPositions) return;
      const posMap = window.get3DJointWorldPositions();
      const skel = JSON.parse(JSON.stringify(currentAsset.rig));
      for (const b of skel.bones) {
        if (posMap[b.name]) {
          const dx = posMap[b.name][0] - b.head[0];
          const dy = posMap[b.name][1] - b.head[1];
          const dz = posMap[b.name][2] - b.head[2];
          b.head = posMap[b.name];
          b.tail = [Number((b.tail[0] + dx).toFixed(4)), Number((b.tail[1] + dy).toFixed(4)), Number((b.tail[2] + dz).toFixed(4))];
        }
      }
      const r = await fetch('/api/rig/save', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, skeleton: skel }) });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d);
      if (activeTimelineAnim) {
        await saveEditedKeyframe();
      } else {
        selectAsset(d);
      }
      alert('Saved rearranged 3D skeleton & re-skinned model!');
    }

    function stepClaymationFrame(delta) {
      if (!activeTimelineAnim) return;
      const fps = activeTimelineAnim.fps || 12;
      const dur = activeTimelineAnim.duration || 1.0;
      const scrub = document.getElementById('tl-scrubber');
      const nextT = Math.max(0, Math.min(dur, (parseFloat(scrub.value) || 0) + delta / fps));
      scrub.value = nextT.toFixed(3);
      onScrubTimeline(nextT);
      if (onionOn && window.toggleOnionSkin3D) window.toggleOnionSkin3D(true);
    }

    function toggleOnionSkin() {
      if (!window.toggleOnionSkin3D) return;
      onionOn = window.toggleOnionSkin3D();
      const b = document.getElementById('onion-btn');
      if (b) b.classList.toggle('btn-purple', onionOn);
    }

    function livePreviewClaymationPose() {
      if (!selectedEditBone || !window.previewBonePose) return;
      const rot = [parseFloat(document.getElementById('kf-rx').value) || 0, parseFloat(document.getElementById('kf-ry').value) || 0, parseFloat(document.getElementById('kf-rz').value) || 0];
      const pos = [parseFloat(document.getElementById('kf-px').value) || 0, parseFloat(document.getElementById('kf-py').value) || 0, parseFloat(document.getElementById('kf-pz').value) || 0];
      window.previewBonePose(selectedEditBone, rot, pos);
    }

    function copyClaymationPose() {
      copiedPose = {
        rx: document.getElementById('kf-rx').value, ry: document.getElementById('kf-ry').value, rz: document.getElementById('kf-rz').value,
        px: document.getElementById('kf-px').value, py: document.getElementById('kf-py').value, pz: document.getElementById('kf-pz').value,
      };
    }

    function pasteClaymationPose() {
      if (!copiedPose) return;
      ['rx', 'ry', 'rz', 'px', 'py', 'pz'].forEach(k => { document.getElementById('kf-' + k).value = copiedPose[k]; });
      livePreviewClaymationPose();
    }

    async function startNewClaymation() {
      if (!currentAsset) return alert('Select a 3D model or 2D sprite first!');
      const name = (document.getElementById('anim-prompt-input').value.trim() || 'advanced_custom').replace(/[^a-z0-9_]+/gi, '_').toLowerCase();
      const r = await fetch('/api/animate/claymation/new', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          asset_id: currentAsset.id, name,
          duration: parseFloat(document.getElementById('anim-duration').value) || 1.0,
          fps: parseInt(document.getElementById('anim-fps').value, 10) || 12,
          loop: document.getElementById('anim-loop').checked,
        }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
      // Immediately enable the clickable 3D joint spheres + drag gizmo & open pose controls!
      setTimeout(() => {
        toggleAdvanced3DPose(true);
        setGizmoTool('rotate');
      }, 500);
    }

    async function runClaymationAssist(mode) {
      if (!currentAsset || !activeTimelineAnim) return;
      const t = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      const r = await fetch('/api/animate/claymation/assist', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          asset_id: currentAsset.id,
          clip_name: activeTimelineAnim.name,
          mode,
          instruction: document.getElementById('clay-ai-input').value.trim(),
          t,
          easing: document.getElementById('clay-easing').value,
          use_ai: document.getElementById('anim-engine').value === 'tiel',
        }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    async function saveEditedKeyframe() {
      if (!currentAsset || !activeTimelineAnim || !selectedEditBone) return;
      const t = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      const rot = [
        parseFloat(document.getElementById('kf-rx').value) || 0,
        parseFloat(document.getElementById('kf-ry').value) || 0,
        parseFloat(document.getElementById('kf-rz').value) || 0,
      ];
      const pos = [
        parseFloat(document.getElementById('kf-px').value) || 0,
        parseFloat(document.getElementById('kf-py').value) || 0,
        parseFloat(document.getElementById('kf-pz').value) || 0,
      ];
      const r = await fetch('/api/animate/keyframe', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, clip_name: activeTimelineAnim.name, bone_name: selectedEditBone, t, rot, pos }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    let copiedFullPose = null, poseUndoStack = [], poseRedoStack = [], currentAssetVersions = [];

    function pushPoseUndo() {
      if (window.getAll3DBonePoses && currentAsset && currentAsset.spec.category === 'model_3d') {
        const snap = window.getAll3DBonePoses();
        if (Object.keys(snap).length) {
          poseUndoStack.push(JSON.stringify(snap));
          if (poseUndoStack.length > 40) poseUndoStack.shift();
          poseRedoStack = [];
        }
      }
    }

    window.on3DGizmoDragStart = function() {
      if (activeTab === 'rig' && editRig) pushRigUndo();
      else if (advancedPoseOn) pushPoseUndo();
    };

    async function globalUndo() {
      // 1. Undo unsaved 2D/3D Rig & Joint edits first when on Rig tab
      if (activeTab === 'rig' && rigUndoStack.length) {
        undoRig();
        return;
      }
      // 2. Undo unsaved 3D Pose edits when posing in Advanced Animation
      if (poseUndoStack.length && window.applyFull3DPose) {
        if (window.getAll3DBonePoses) poseRedoStack.push(JSON.stringify(window.getAll3DBonePoses()));
        const prev = JSON.parse(poseUndoStack.pop());
        window.applyFull3DPose(prev);
        return;
      }
      // 3. Otherwise roll back the selected asset's latest saved Version History snapshot (stamped frame, refine, rig save, etc.)
      if (currentAsset && currentAssetVersions.length) {
        const prevVer = currentAssetVersions[0];
        await restoreVersion(prevVer);
        return;
      }
    }

    function globalRedo() {
      if (activeTab === 'rig' && rigRedoStack.length) {
        redoRig();
        return;
      }
      if (poseRedoStack.length && window.applyFull3DPose) {
        if (window.getAll3DBonePoses) poseUndoStack.push(JSON.stringify(window.getAll3DBonePoses()));
        const next = JSON.parse(poseRedoStack.pop());
        window.applyFull3DPose(next);
      }
    }

    const POSE_STARTERS = {
      tpose: { root:{rot:[0,0,0],pos:[0,0,0]}, spine:{rot:[0,0,0],pos:[0,0,0]}, head:{rot:[0,0,0],pos:[0,0,0]}, arm_l:{rot:[0,0,0],pos:[0,0,0]}, forearm_l:{rot:[0,0,0],pos:[0,0,0]}, arm_r:{rot:[0,0,0],pos:[0,0,0]}, forearm_r:{rot:[0,0,0],pos:[0,0,0]}, leg_l:{rot:[0,0,0],pos:[0,0,0]}, shin_l:{rot:[0,0,0],pos:[0,0,0]}, leg_r:{rot:[0,0,0],pos:[0,0,0]}, shin_r:{rot:[0,0,0],pos:[0,0,0]} },
      jump_apex: { root:{rot:[8,0,0],pos:[0,0.45,0]}, spine:{rot:[10,0,0],pos:[0,0,0]}, head:{rot:[-10,0,0],pos:[0,0,0]}, arm_l:{rot:[-120,0,20],pos:[0,0,0]}, forearm_l:{rot:[-35,0,0],pos:[0,0,0]}, arm_r:{rot:[-120,0,-20],pos:[0,0,0]}, forearm_r:{rot:[-35,0,0],pos:[0,0,0]}, leg_l:{rot:[-55,0,0],pos:[0,0,0]}, shin_l:{rot:[85,0,0],pos:[0,0,0]}, leg_r:{rot:[-40,0,0],pos:[0,0,0]}, shin_r:{rot:[75,0,0],pos:[0,0,0]} },
      crouch_land: { root:{rot:[18,0,0],pos:[0,-0.22,0]}, spine:{rot:[24,0,0],pos:[0,0,0]}, head:{rot:[-16,0,0],pos:[0,0,0]}, arm_l:{rot:[25,0,18],pos:[0,0,0]}, arm_r:{rot:[25,0,-18],pos:[0,0,0]}, leg_l:{rot:[-50,0,0],pos:[0,0,0]}, shin_l:{rot:[72,0,0],pos:[0,0,0]}, leg_r:{rot:[-50,0,0],pos:[0,0,0]}, shin_r:{rot:[72,0,0],pos:[0,0,0]} },
      high_kick: { root:{rot:[-18,22,-10],pos:[0,0.06,0]}, spine:{rot:[-14,-20,8],pos:[0,0,0]}, head:{rot:[12,0,0],pos:[0,0,0]}, arm_l:{rot:[-45,0,40],pos:[0,0,0]}, arm_r:{rot:[35,0,-35],pos:[0,0,0]}, leg_r:{rot:[-108,0,-8],pos:[0,0,0]}, shin_r:{rot:[6,0,0],pos:[0,0,0]}, leg_l:{rot:[12,0,0],pos:[0,0,0]}, shin_l:{rot:[15,0,0],pos:[0,0,0]} },
      attack_windup: { root:{rot:[0,-35,0],pos:[0,-0.04,0]}, spine:{rot:[8,-28,0],pos:[0,0,0]}, arm_r:{rot:[-135,0,-35],pos:[0,0,0]}, forearm_r:{rot:[-45,0,0],pos:[0,0,0]}, arm_l:{rot:[-35,0,25],pos:[0,0,0]}, leg_l:{rot:[-20,0,0],pos:[0,0,0]}, leg_r:{rot:[22,0,0],pos:[0,0,0]} },
    };

    function applyPoseStarter(key) {
      const p = POSE_STARTERS[key];
      if (!p || !window.applyFull3DPose) return;
      pushPoseUndo();
      window.applyFull3DPose(p);
    }

    function copyWholeBodyPose() {
      if (window.getAll3DBonePoses) copiedFullPose = window.getAll3DBonePoses();
      copyClaymationPose();
    }

    function pasteWholeBodyPose() {
      pushPoseUndo();
      if (copiedFullPose && window.applyFull3DPose) window.applyFull3DPose(copiedFullPose);
      else pasteClaymationPose();
    }

    function mirrorFullBodyPose() {
      if (!window.getAll3DBonePoses || !window.applyFull3DPose) return;
      pushPoseUndo();
      const cur = window.getAll3DBonePoses();
      const mir = {};
      for (const [bn, v] of Object.entries(cur)) {
        const target = bn.endsWith('_l') ? bn.slice(0, -2) + '_r' : (bn.endsWith('_r') ? bn.slice(0, -2) + '_l' : bn);
        mir[target] = { rot: [v.rot[0], -v.rot[1], -v.rot[2]], pos: [-v.pos[0], v.pos[1], v.pos[2]] };
      }
      window.applyFull3DPose(mir);
    }

    async function stampWholeBodyFrame() {
      if (!currentAsset || !activeTimelineAnim) return;
      const t = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      const poses = (window.getAll3DBonePoses && currentAsset.spec.category === 'model_3d') ? window.getAll3DBonePoses() : null;
      if (!poses || !Object.keys(poses).length) return saveEditedKeyframe();
      const r = await fetch('/api/animate/stamp-pose', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, clip_name: activeTimelineAnim.name, t, poses }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
      setTimeout(() => { toggleAdvanced3DPose(true); onScrubTimeline(t); }, 450);
    }

    async function deleteCurrentPoseFrame() {
      if (!currentAsset || !activeTimelineAnim) return;
      const t = parseFloat(document.getElementById('tl-scrubber').value) || 0;
      const r = await fetch('/api/animate/delete-frame', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, clip_name: activeTimelineAnim.name, t }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
      setTimeout(() => toggleAdvanced3DPose(true), 450);
    }

    function renderFrameFilmstrip(animObj, activeT = 0) {
      const strip = document.getElementById('frame-strip');
      if (!strip || !animObj) return;
      const dur = animObj.duration || 1.0, fps = animObj.fps || 12;
      const nFrames = Math.max(4, Math.min(36, Math.round(dur * fps)));
      const allKeyTimes = new Set();
      for (const kfs of Object.values((animObj.animation && animObj.animation.tracks) || {})) {
        for (const k of kfs) allKeyTimes.add(Math.round((k.t || 0) * fps));
      }
      const curIdx = Math.round(activeT * fps);
      strip.innerHTML = '';
      for (let fi = 0; fi <= nFrames; fi++) {
        const ft = Number(((fi / nFrames) * dur).toFixed(3));
        const cell = document.createElement('div');
        cell.className = 'frame-cell' + (fi === curIdx ? ' active' : '');
        cell.innerHTML = `<span>F${fi}</span><span class="kdot">${allKeyTimes.has(fi) ? '◆' : ''}</span>`;
        cell.onclick = () => {
          document.getElementById('tl-scrubber').value = ft;
          onScrubTimeline(ft);
          renderFrameFilmstrip(animObj, ft);
        };
        strip.appendChild(cell);
      }
    }

    function renderTimeline(animObj) {
      const box = document.getElementById('timeline-box'), bar = document.getElementById('kf-bar');
      if (!animObj || !animObj.animation || !animObj.animation.tracks) { box.style.display = 'none'; return; }
      activeTimelineAnim = animObj;
      lastAnimTime = 999;
      box.style.display = 'block';
      const scrub = document.getElementById('tl-scrubber');
      scrub.max = animObj.duration || 1.0;
      scrub.value = 0;
      renderFrameFilmstrip(animObj, 0);
      const sfxCount = (animObj.sfx_events || []).length;
      document.getElementById('timeline-meta').textContent = `${animObj.name} · ${animObj.duration}s @ ${animObj.fps}fps${sfxCount ? ' · 🔊 ' + sfxCount + ' SFX cues' : ''}`;
      bar.innerHTML = '';
      for (const ev of (animObj.sfx_events || [])) {
        const sEl = document.createElement('div');
        sEl.className = 'kf-node';
        sEl.style.borderColor = 'rgba(34,197,94,0.55)';
        sEl.textContent = `🔊 ${ev.event} @ ${ev.t}s`;
        bar.appendChild(sEl);
      }
      for (const [bone, kfs] of Object.entries(animObj.animation.tracks)) {
        const el = document.createElement('div'); el.className = 'kf-node';
        el.style.cursor = 'pointer';
        el.textContent = `🦴 ${bone}: ${kfs.length} keys`;
        el.onclick = () => {
          openBonePoseEditor(bone, kfs);
          if (window.select3DBone && advancedPoseOn) window.select3DBone(bone);
        };
        bar.appendChild(el);
      }
    }

    function mkPill(label, active, onClick) { const b = document.createElement('button'); b.className = 'pill' + (active ? ' active' : ''); b.textContent = label; b.onclick = onClick; return b; }

    // --- Interactive 2D Rig Canvas with Undo/Redo, IK & Weight Heatmap ---
    // --- Full 3D Bone & Joint Blueprint Editor (Tab 2: Rig & IK) ---
    let sel3DRigIdx = 0, sel3DRigEnd = 'head';

    function open3DRigBlueprintEditor(attach3DGizmo = true) {
      const panel = document.getElementById('rig-3d-editor');
      const empty = document.getElementById('rig-empty-hint');
      if (!panel || !currentAsset) return;
      const cat = currentAsset.spec.category;
      if (cat !== 'model_3d' && cat !== 'sprite_2d') {
        panel.style.display = 'none';
        if (empty) {
          document.getElementById('rig-empty-msg').innerHTML = '<b>Select a 3D model or 2D sprite</b> to edit its bones &amp; joints.';
          empty.style.display = 'block';
        }
        return;
      }
      if (!editRig || !editRig.bones || !editRig.bones.length) {
        panel.style.display = 'none';
        if (empty) {
          document.getElementById('rig-empty-msg').innerHTML = '<b>No skeleton yet for this asset.</b> Click <b>🦴 Auto-Rig Now</b> to generate bones automatically, or click <b>+ Add First Bone</b> to start from scratch.';
          empty.style.display = 'block';
        }
        return;
      }
      if (empty) empty.style.display = 'none';
      panel.style.display = 'block';
      sel3DRigIdx = Math.max(0, Math.min(sel3DRigIdx, editRig.bones.length - 1));
      render3DRigBoneChips();
      sync3DRigInputs();
      if (cat === 'model_3d' && attach3DGizmo && window.load3DSkeletonEditor) {
        window.load3DSkeletonEditor(editRig.bones, {
          onSelected: (idx, end) => { sel3DRigIdx = idx; sel3DRigEnd = end; render3DRigBoneChips(); sync3DRigInputs(); },
          onMoved: (idx, end, xyz) => {
            sel3DRigIdx = idx; sel3DRigEnd = end;
            document.getElementById('r3d-x').value = xyz[0];
            document.getElementById('r3d-y').value = xyz[1];
            document.getElementById('r3d-z').value = xyz[2];
          },
        }, sel3DRigIdx, sel3DRigEnd);
      } else if (cat === 'sprite_2d') {
        draw2DRig();
      }
    }

    function render3DRigBoneChips() {
      const dd = document.getElementById('r3d-bone-dropdown');
      if (!dd || !editRig) return;
      dd.innerHTML = '';
      editRig.bones.forEach((b, i) => {
        const opt = document.createElement('option');
        opt.value = String(i);
        const dz = (b.tail[2] || 0) - (b.head[2] || 0);
        const len = Math.hypot((b.tail[0]||0)-(b.head[0]||0), (b.tail[1]||0)-(b.head[1]||0), dz).toFixed(2);
        const rad = Number(b.radius ?? 1.0).toFixed(2);
        opt.textContent = `${b.parent ? '├─ ' : ''}${b.name}${b.parent ? ' (← ' + b.parent + ')' : ' [ROOT]'} · ${len}m · ${rad}×`;
        if (i === sel3DRigIdx) opt.selected = true;
        dd.appendChild(opt);
      });
    }

    function on3DBoneDropdownChange(val) {
      const idx = parseInt(val, 10);
      if (isNaN(idx) || !editRig || !editRig.bones[idx]) return;
      sel3DRigIdx = idx;
      sync3DRigInputs();
      if (currentAsset && currentAsset.spec.category === 'model_3d' && window.select3DSkeletonBone) {
        window.select3DSkeletonBone(idx, sel3DRigEnd);
      } else {
        draw2DRig();
      }
    }

    function set3DRigBoneLength(val) {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const newLen = Math.max(0.02, Math.min(1.5, parseFloat(val) || 0.2));
      const b = editRig.bones[sel3DRigIdx];
      const is2D = b.head.length === 2;
      const dx = b.tail[0] - b.head[0], dy = b.tail[1] - b.head[1], dz = is2D ? 0 : ((b.tail[2] || 0) - (b.head[2] || 0));
      const curLen = Math.hypot(dx, dy, dz) || 0.001;
      const ux = curLen > 0.002 ? dx / curLen : 0, uy = curLen > 0.002 ? dy / curLen : (is2D ? -1 : 1), uz = curLen > 0.002 ? dz / curLen : 0;
      if (is2D) {
        b.tail = [Number((b.head[0] + ux * newLen).toFixed(4)), Number((b.head[1] + uy * newLen).toFixed(4))];
      } else {
        b.tail = [
          Number((b.head[0] + ux * newLen).toFixed(4)),
          Number((b.head[1] + uy * newLen).toFixed(4)),
          Number(((b.head[2] || 0) + uz * newLen).toFixed(4)),
        ];
      }
      document.getElementById('r3d-len-lbl').textContent = newLen.toFixed(2) + 'm';
      render3DRigBoneChips();
      if (!is2D && window.refresh3DSkeletonEditorGeometry) window.refresh3DSkeletonEditorGeometry(sel3DRigIdx);
      else if (is2D) draw2DRig();
    }

    function set3DRigBoneRadius(val) {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const rad = Math.max(0.2, Math.min(2.5, parseFloat(val) || 1.0));
      editRig.bones[sel3DRigIdx].radius = Number(rad.toFixed(2));
      document.getElementById('r3d-rad-lbl').textContent = rad.toFixed(2) + '×';
      render3DRigBoneChips();
      if (currentAsset && currentAsset.spec.category === 'model_3d' && window.refresh3DSkeletonEditorGeometry) {
        window.refresh3DSkeletonEditorGeometry(sel3DRigIdx);
      } else {
        draw2DRig();
      }
    }

    function sync3DRigInputs() {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const b = editRig.bones[sel3DRigIdx];
      document.getElementById('r3d-name').value = b.name;
      const psel = document.getElementById('r3d-parent');
      psel.innerHTML = '<option value="">(None / Root)</option>';
      for (const ob of editRig.bones) {
        if (ob.name === b.name) continue;
        const o = document.createElement('option'); o.value = ob.name; o.textContent = ob.name;
        if (ob.name === b.parent) o.selected = true;
        psel.appendChild(o);
      }
      const pt = (sel3DRigEnd === 'whole' ? b.head : b[sel3DRigEnd]) || b.head;
      document.getElementById('r3d-x').value = Number((pt[0] || 0).toFixed(4));
      document.getElementById('r3d-y').value = Number((pt[1] || 0).toFixed(4));
      document.getElementById('r3d-z').value = Number((pt[2] || 0).toFixed(4));
      const bLen = Math.hypot((b.tail[0]||0)-(b.head[0]||0), (b.tail[1]||0)-(b.head[1]||0), (b.tail[2]||0)-(b.head[2]||0));
      const bRad = Number(b.radius ?? 1.0);
      const lenEl = document.getElementById('r3d-len'), radEl = document.getElementById('r3d-rad');
      if (lenEl) { lenEl.value = Math.min(1.0, Math.max(0.02, bLen)).toFixed(2); document.getElementById('r3d-len-lbl').textContent = bLen.toFixed(2) + 'm'; }
      if (radEl) { radEl.value = bRad.toFixed(2); document.getElementById('r3d-rad-lbl').textContent = bRad.toFixed(2) + '×'; }
      const bw = document.getElementById('r3d-end-whole');
      if (bw) bw.classList.toggle('btn-purple', sel3DRigEnd === 'whole');
      document.getElementById('r3d-end-head').classList.toggle('btn-purple', sel3DRigEnd === 'head');
      document.getElementById('r3d-end-tail').classList.toggle('btn-purple', sel3DRigEnd === 'tail');
    }

    function select3DRigEnd(end) {
      sel3DRigEnd = end;
      sync3DRigInputs();
      if (window.select3DSkeletonBone) window.select3DSkeletonBone(sel3DRigIdx, end);
    }

    function renameSelected3DRigBone(newName) {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const clean = newName.trim().replace(/[^a-z0-9_]+/gi, '_').toLowerCase();
      if (!clean || editRig.bones.some((x, i) => i !== sel3DRigIdx && x.name === clean)) return alert('Invalid or duplicate bone name.');
      pushRigUndo();
      const oldName = editRig.bones[sel3DRigIdx].name;
      editRig.bones[sel3DRigIdx].name = clean;
      for (const ob of editRig.bones) { if (ob.parent === oldName) ob.parent = clean; }
      open3DRigBlueprintEditor();
    }

    function reparentSelected3DRigBone(newParent) {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const b = editRig.bones[sel3DRigIdx];
      // Prevent parent cycles
      let cur = newParent;
      while (cur) {
        if (cur === b.name) return alert('Cannot create a circular bone parent loop!');
        const found = editRig.bones.find(x => x.name === cur);
        cur = found ? found.parent : null;
      }
      pushRigUndo();
      b.parent = newParent || null;
      open3DRigBlueprintEditor();
    }

    function snap3DRigBoneToParent() {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      const b = editRig.bones[sel3DRigIdx];
      const p = editRig.bones.find(x => x.name === b.parent);
      if (!p) return alert('This bone has no parent bone to snap to.');
      pushRigUndo();
      const dx = p.tail[0] - b.head[0], dy = p.tail[1] - b.head[1], dz = p.tail[2] - b.head[2];
      b.head = [...p.tail];
      b.tail = [Number((b.tail[0] + dx).toFixed(4)), Number((b.tail[1] + dy).toFixed(4)), Number((b.tail[2] + dz).toFixed(4))];
      open3DRigBlueprintEditor();
    }

    function update3DRigCoordFromInputs() {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      pushRigUndo();
      const nx = parseFloat(document.getElementById('r3d-x').value) || 0;
      const ny = parseFloat(document.getElementById('r3d-y').value) || 0;
      const nz = parseFloat(document.getElementById('r3d-z').value) || 0;
      const b = editRig.bones[sel3DRigIdx];
      if (sel3DRigEnd === 'whole') {
        const dx = nx - b.head[0], dy = ny - b.head[1], dz = nz - b.head[2];
        b.head = [nx, ny, nz];
        b.tail = [Number((b.tail[0] + dx).toFixed(4)), Number((b.tail[1] + dy).toFixed(4)), Number((b.tail[2] + dz).toFixed(4))];
      } else {
        b[sel3DRigEnd] = [nx, ny, nz];
      }
      open3DRigBlueprintEditor();
    }

    function add3DRigBoneBlueprint() {
      if (!currentAsset) return alert('Select a 3D model or 2D sprite first!');
      const is2D = currentAsset.spec.category === 'sprite_2d';
      if (!editRig || !editRig.bones || !editRig.bones.length) {
        pushRigUndo();
        editRig = {
          dimension: is2D ? '2d' : '3d',
          preset: 'custom',
          bones: [is2D
            ? { name: 'root', parent: null, head: [0.5, 0.55], tail: [0.5, 0.35], radius: 1.0 }
            : { name: 'root', parent: null, head: [0, 0.5, 0], tail: [0, 0.8, 0], radius: 1.0 }
          ],
        };
        sel3DRigIdx = 0;
        sel3DRigEnd = 'whole';
        open3DRigBlueprintEditor();
        return;
      }
      const raw = prompt('New bone/joint name (e.g. hand_l, finger_l, jaw, neck, tail, foot_l):', 'joint_' + (editRig.bones.length + 1));
      if (!raw) return;
      const clean = raw.trim().replace(/[^a-z0-9_]+/gi, '_').toLowerCase();
      if (!clean) return;
      const parentBone = editRig.bones[sel3DRigIdx] || editRig.bones[0];

      if (is2D) {
        pushRigUndo();
        const h = [parentBone.tail[0], parentBone.tail[1]];
        const t = [Number(Math.min(0.95, h[0] + 0.08).toFixed(4)), Number(Math.max(0.05, h[1] - 0.08).toFixed(4))];
        editRig.bones.push({ name: clean, parent: parentBone.name, head: h, tail: t, radius: 1.0 });
        sel3DRigIdx = editRig.bones.length - 1;
        open3DRigBlueprintEditor();
        return;
      }

      // Immediately add the new 3D bone attached to parentBone's tail so it appears right away in the dropdown & 3D viewport!
      pushRigUndo();
      const isFine = /finger|thumb|pinky|toe|eye|eyelid|ear|jaw|lip|brow/i.test(clean);
      const defLen = isFine ? 0.06 : 0.22;
      const defRad = isFine ? 0.30 : 0.85;
      const dx = parentBone.tail[0] - parentBone.head[0];
      const dy = parentBone.tail[1] - parentBone.head[1];
      const dz = (parentBone.tail[2] || 0) - (parentBone.head[2] || 0);
      const pLen = Math.hypot(dx, dy, dz) || 1;
      const ux = dx / pLen, uy = dy / pLen, uz = dz / pLen;
      const h = [Number(parentBone.tail[0].toFixed(4)), Number(parentBone.tail[1].toFixed(4)), Number((parentBone.tail[2] || 0).toFixed(4))];
      const t = [Number((h[0] + ux * defLen).toFixed(4)), Number((h[1] + uy * defLen).toFixed(4)), Number((h[2] + uz * defLen).toFixed(4))];
      editRig.bones.push({ name: clean, parent: parentBone.name, head: h, tail: t, radius: defRad });
      sel3DRigIdx = editRig.bones.length - 1;
      sel3DRigEnd = 'whole';
      open3DRigBlueprintEditor();
      const hud = document.getElementById('physics-hud');
      if (hud) {
        hud.innerHTML = `<b>✅ Added '${clean}'</b> (connected to ${parentBone.name})<br/>Drag the 3D arrows to move it, or use 📏 Length &amp; ⭕ Size sliders!`;
        hud.style.display = 'block';
        setTimeout(() => { if (!window.isPhysicsActive || !window.isPhysicsActive()) hud.style.display = 'none'; }, 4000);
      }
    }

    function place3DRigBoneOnMesh() {
      if (!editRig || !editRig.bones[sel3DRigIdx] || !window.startClickToPlaceBone) return;
      const b = editRig.bones[sel3DRigIdx];
      window.startClickToPlaceBone(pickedPt => {
        pushRigUndo();
        const dx = pickedPt[0] - b.head[0], dy = pickedPt[1] - b.head[1], dz = pickedPt[2] - (b.head[2] || 0);
        b.head = [...pickedPt];
        b.tail = [Number((b.tail[0] + dx).toFixed(4)), Number((b.tail[1] + dy).toFixed(4)), Number(((b.tail[2] || 0) + dz).toFixed(4))];
        open3DRigBlueprintEditor();
        const hud = document.getElementById('physics-hud');
        if (hud) hud.style.display = 'none';
      });
    }

    function split3DRigBoneBlueprint() {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      pushRigUndo();
      const b = editRig.bones[sel3DRigIdx];
      const mid = [
        Number(((b.head[0] + b.tail[0]) * 0.5).toFixed(4)),
        Number(((b.head[1] + b.tail[1]) * 0.5).toFixed(4)),
        Number(((b.head[2] + b.tail[2]) * 0.5).toFixed(4)),
      ];
      const origTail = [...b.tail];
      b.tail = [...mid];
      const newName = b.name + '_2';
      for (const ch of editRig.bones) { if (ch.parent === b.name) ch.parent = newName; }
      editRig.bones.splice(sel3DRigIdx + 1, 0, { name: newName, parent: b.name, head: [...mid], tail: origTail });
      sel3DRigIdx = sel3DRigIdx + 1;
      open3DRigBlueprintEditor();
    }

    function mirror3DRigBonesLR() {
      if (!editRig || !editRig.bones.length) return;
      pushRigUndo();
      const leftBones = editRig.bones.filter(b => b.name.endsWith('_l'));
      for (const lb of leftBones) {
        const rName = lb.name.slice(0, -2) + '_r';
        const rParent = lb.parent && lb.parent.endsWith('_l') ? lb.parent.slice(0, -2) + '_r' : lb.parent;
        const rHead = [Number((-lb.head[0]).toFixed(4)), lb.head[1], lb.head[2]];
        const rTail = [Number((-lb.tail[0]).toFixed(4)), lb.tail[1], lb.tail[2]];
        const ex = editRig.bones.find(x => x.name === rName);
        if (ex) { ex.parent = rParent; ex.head = rHead; ex.tail = rTail; }
        else { editRig.bones.push({ name: rName, parent: rParent, head: rHead, tail: rTail }); }
      }
      open3DRigBlueprintEditor();
    }

    function delete3DRigBoneBlueprint() {
      if (!editRig || !editRig.bones[sel3DRigIdx]) return;
      if (editRig.bones.length <= 1) return alert('Skeleton must keep at least 1 root bone.');
      pushRigUndo();
      const victim = editRig.bones[sel3DRigIdx];
      for (const ch of editRig.bones) { if (ch.parent === victim.name) ch.parent = victim.parent; }
      editRig.bones.splice(sel3DRigIdx, 1);
      sel3DRigIdx = Math.max(0, sel3DRigIdx - 1);
      open3DRigBlueprintEditor();
    }

    async function save3DRigBlueprintAndReskin() {
      if (!currentAsset || !editRig) return;
      const r = await fetch('/api/rig/save', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, skeleton: editRig }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
      alert(`Saved custom ${editRig.bones.length}-bone 3D skeleton & re-skinned GLB! Switch to 🎬 Animate -> Advanced Animation to animate it!`);
    }

    function pushRigUndo() { if (editRig) { rigUndoStack.push(JSON.stringify(editRig)); rigRedoStack = []; } }
    function undoRig() { if (!rigUndoStack.length) return; rigRedoStack.push(JSON.stringify(editRig)); editRig = JSON.parse(rigUndoStack.pop()); if (currentAsset && currentAsset.spec.category === 'model_3d') open3DRigBlueprintEditor(); else draw2DRig(); }
    function redoRig() { if (!rigRedoStack.length) return; rigUndoStack.push(JSON.stringify(editRig)); editRig = JSON.parse(rigRedoStack.pop()); if (currentAsset && currentAsset.spec.category === 'model_3d') open3DRigBlueprintEditor(); else draw2DRig(); }
    function toggleIKMode() { ikMode = !ikMode; document.getElementById('ik-toggle-btn').textContent = `🦾 2-Bone IK: ${ikMode ? 'ON' : 'OFF'}`; }

    async function toggleWeightHeatmap() {
      if (!currentAsset) return;
      showHeatmap = !showHeatmap;
      if (showHeatmap) {
        const res = await fetch('/api/rig/heatmap', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id }) });
        const d = await res.json();
        if (res.ok) { heatmapImg = new Image(); heatmapImg.onload = () => draw2DRig(); heatmapImg.src = `/output/${currentAsset.id}/${d.heatmap_file}?t=${Date.now()}`; }
      } else draw2DRig();
    }

    function load2DRigCanvas(url) { rigImg = new Image(); rigImg.onload = () => draw2DRig(); rigImg.src = url; }
    function draw2DRig() {
      const c = document.getElementById('rig-canvas-2d'), ctx = c.getContext('2d'), S = c.width;
      ctx.clearRect(0, 0, S, S);
      if (showHeatmap && heatmapImg) ctx.drawImage(heatmapImg, 0, 0, S, S);
      else if (rigImg) ctx.drawImage(rigImg, 0, 0, S, S);
      for (const b of ((editRig && editRig.bones) || [])) {
        const hx = b.head[0]*S, hy = b.head[1]*S, tx = b.tail[0]*S, ty = b.tail[1]*S;
        ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 4; ctx.beginPath(); ctx.moveTo(hx, hy); ctx.lineTo(tx, ty); ctx.stroke();
        ctx.fillStyle = '#22c55e'; ctx.beginPath(); ctx.arc(hx, hy, 6, 0, Math.PI*2); ctx.fill();
        ctx.fillStyle = '#f59e0b'; ctx.beginPath(); ctx.arc(tx, ty, 5, 0, Math.PI*2); ctx.fill();
        ctx.font = 'bold 10px Segoe UI'; ctx.fillStyle = '#fff'; ctx.fillText(b.name, (hx+tx)*0.5+5, (hy+ty)*0.5);
      }
    }

    const rc = document.getElementById('rig-canvas-2d');
    rc.addEventListener('mousedown', e => {
      if (!editRig || !editRig.bones) return;
      const r = rc.getBoundingClientRect(), nx = (e.clientX - r.left)/r.width, ny = (e.clientY - r.top)/r.height;
      let best = null, bd = 0.045;
      editRig.bones.forEach((b, i) => { for (const end of ['head', 'tail']) { const d = Math.hypot(b[end][0]-nx, b[end][1]-ny); if (d < bd) { bd = d; best = { boneIdx: i, end }; } } });
      if (best) { pushRigUndo(); dragTarget = best; }
    });
    window.addEventListener('mousemove', async e => {
      if (!dragTarget || !editRig) return;
      const r = rc.getBoundingClientRect();
      const nx = Math.max(0.02, Math.min(0.98, (e.clientX - r.left)/r.width)), ny = Math.max(0.02, Math.min(0.98, (e.clientY - r.top)/r.height));
      const b = editRig.bones[dragTarget.boneIdx];
      if (ikMode && dragTarget.end === 'tail' && b.parent) {
        const p = editRig.bones.find(x => x.name === b.parent);
        if (p) {
          const l1 = Math.hypot(p.tail[0]-p.head[0], p.tail[1]-p.head[1]), l2 = Math.hypot(b.tail[0]-b.head[0], b.tail[1]-b.head[1]);
          const resp = await fetch('/api/ik/2d', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ root: p.head, target: [nx, ny], len1: l1, len2: l2 }) });
          const sol = await resp.json();
          p.tail = sol.joint; b.head = sol.joint; b.tail = sol.end; draw2DRig(); return;
        }
      }
      b[dragTarget.end] = [Number(nx.toFixed(4)), Number(ny.toFixed(4))]; draw2DRig();
    });
    window.addEventListener('mouseup', () => { dragTarget = null; });
    window.addEventListener('keydown', e => {
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); globalUndo(); }
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) { e.preventDefault(); globalRedo(); }
    });

    function add2DBone() { pushRigUndo(); if (!editRig) editRig = { dimension: '2d', preset: 'custom', bones: [] }; editRig.bones.push({ name: 'bone_' + (editRig.bones.length+1), parent: editRig.bones[0]?.name || null, head: [0.5,0.5], tail: [0.5,0.35] }); draw2DRig(); }

    async function runAutoRig() {
      if (!currentAsset) return;
      const r = await fetch('/api/rig/auto', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, preset: document.getElementById('rig-preset').value }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }
    async function saveCurrentRig() {
      if (!currentAsset || !editRig) return;
      const r = await fetch('/api/rig/save', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, skeleton: editRig }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail);
      updateAssetInList(d); alert('Rig saved (snapshot added to Version History)!');
    }

    function renderPackedClipsBar(asset) {
      const titleEl = document.getElementById('packed-clips-title');
      const listEl = document.getElementById('packed-clips-list');
      const packBtns = document.getElementById('anim-pack-btns');
      if (packBtns) {
        const is3d = !!(asset && asset.spec && asset.spec.category === 'model_3d');
        packBtns.style.display = is3d ? 'inline-flex' : 'none';
      }
      if (!titleEl || !listEl) return;
      const anims = (asset && asset.animations) || [];
      const glbName = (asset && asset.files && asset.files.animated_glb) || ((asset && asset.spec && asset.spec.filename_slug ? asset.spec.filename_slug : 'asset') + '_animated.glb');
      titleEl.textContent = `📦 Clips in ${glbName} (${anims.length})`;
      listEl.innerHTML = '';
      if (!anims.length) {
        listEl.textContent = 'No clips yet — click a Pack button or add your first clip above!';
        return;
      }
      anims.forEach((an, idx) => {
        const chip = document.createElement('span');
        chip.style.cssText = 'display:inline-flex;align-items:center;gap:4px;padding:3px 7px;border-radius:6px;background:var(--panel2);border:1px solid rgba(167,139,250,0.45);color:var(--text);font-size:11px;';
        const playBtn = document.createElement('span');
        playBtn.style.cursor = 'pointer';
        playBtn.innerHTML = `<b>▶ ${esc(an.name)}</b> <span style="opacity:0.65;">(${(an.duration || 1).toFixed(1)}s)</span>`;
        playBtn.onclick = () => {
          if (asset.spec.category === 'model_3d') {
            if (window.play3DClip) window.play3DClip(idx);
            renderTimeline(an);
          } else {
            active2DAnim = an;
            renderViewport(asset);
          }
        };
        const renBtn = document.createElement('button');
        renBtn.textContent = '✏';
        renBtn.title = 'Rename clip';
        renBtn.style.cssText = 'background:none;border:none;color:#93c5fd;cursor:pointer;padding:0 2px;font-size:11px;';
        renBtn.onclick = e => { e.stopPropagation(); renameClipInAsset(an.name); };
        const delBtn = document.createElement('button');
        delBtn.textContent = '✕';
        delBtn.title = 'Delete clip from GLB';
        delBtn.style.cssText = 'background:none;border:none;color:#fca5a5;cursor:pointer;padding:0 2px;font-size:11px;';
        delBtn.onclick = e => { e.stopPropagation(); deleteClipFromAsset(an.name); };
        chip.append(playBtn, renBtn, delBtn);
        listEl.appendChild(chip);
      });
    }

    async function runAnimPack(packId) {
      if (!currentAsset) return alert('Select a 3D model or 2D sprite first!');
      const kindText = [currentAsset.spec.archetype, currentAsset.spec.filename_slug, currentAsset.spec.prompt].join(' ').toLowerCase();
      const isGun = /\b(gun|guns|pistol|rifle|shotgun|smg|lmg|sniper|revolver|weapon|carbine|launcher)\b|_gun|gun_/.test(kindText);
      const isCar = /\b(car|truck|jeep|vehicle|tank|bike|motorcycle|van|bus)\b/.test(kindText);
      const fits = packId === 'gun_pack' ? isGun : packId === 'vehicle_pack' ? isCar : !(isGun || isCar);
      const packName = { gun_pack: 'gun', zombie_pack: 'zombie', character_pack: 'character', vehicle_pack: 'vehicle' }[packId] || packId;
      if (!fits && !confirm(`"${currentAsset.spec.filename_slug}" doesn't look like a ${packName}. Apply the ${packName} animation pack anyway?`)) return;
      const btnMap = { gun_pack: 'pack-gun-btn', zombie_pack: 'pack-zombie-btn', character_pack: 'pack-char-btn', vehicle_pack: 'pack-car-btn' };
      const btn = document.getElementById(btnMap[packId]);
      const orig = btn ? btn.textContent : '';
      if (btn) { btn.disabled = true; btn.textContent = 'Packing...'; }
      try {
        const r = await fetch('/api/animate/pack', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            asset_id: currentAsset.id,
            pack_id: packId,
            engine: document.getElementById('anim-engine')?.value || 'procedural',
            sync_sfx: !!document.getElementById('anim-sync-sfx')?.checked,
          }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || 'Animation pack failed');
        updateAssetInList(d); selectAsset(d);
      } catch (e) { alert(e.message); }
      finally { if (btn) { btn.disabled = false; btn.textContent = orig; } }
    }

    async function renameClipInAsset(oldName) {
      if (!currentAsset) return;
      const next = prompt(`Rename animation clip '${oldName}' to:`, oldName);
      if (!next || next.trim() === oldName) return;
      const r = await fetch('/api/animate/clip/rename', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, old_name: oldName, new_name: next.trim() }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    async function deleteClipFromAsset(clipName) {
      if (!currentAsset) return;
      if (!confirm(`Remove animation clip '${clipName}' from this asset's GLB?`)) return;
      const r = await fetch('/api/animate/clip/delete', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ asset_id: currentAsset.id, clip_name: clipName }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    async function runAnimate() {
      if (!currentAsset) return alert('Select a 2D sprite or 3D model first!');
      const prompt = document.getElementById('anim-prompt-input').value.trim(); if (!prompt) return;
      const clipName = (document.getElementById('anim-clip-name')?.value || '').trim() || null;
      const btn = document.getElementById('anim-btn'); btn.disabled = true; btn.textContent = 'Adding...';
      try {
        const r = await fetch('/api/animate', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, prompt, clip_name: clipName, duration: parseFloat(document.getElementById('anim-duration').value)||1, fps: parseInt(document.getElementById('anim-fps').value,10)||12, loop: document.getElementById('anim-loop').checked, engine: document.getElementById('anim-engine').value, sync_sfx: document.getElementById('anim-sync-sfx').checked }) });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        if (document.getElementById('anim-clip-name')) document.getElementById('anim-clip-name').value = '';
        updateAssetInList(d); selectAsset(d);
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '+ Add Clip'; }
    }

    async function saveClipToLib(animObj) {
      const r = await fetch('/api/clips/save', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ dimension: animObj.dimension || '3d', clip: animObj.animation }) });
      if (r.ok) { loadClipLibrary(); alert(`Saved "${animObj.name}" to reusable Clip Library!`); }
    }
    async function applyLibraryClip() {
      const cid = document.getElementById('clip-lib-select').value; if (!currentAsset || !cid) return;
      const r = await fetch('/api/clips/apply', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, clip_id: cid }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    async function runRender8Dir() {
      if (!currentAsset || currentAsset.spec.category !== 'model_3d') return alert('Select a 3D model first!');
      const r = await fetch('/api/render-8dir', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, directions: 8, frame_size: 128 }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail);
      updateAssetInList(d.manifest); selectAsset(d.manifest);
    }

    async function runBakeSprites() {
      if (!currentAsset || currentAsset.spec.category !== 'model_3d') return alert('Select a 3D model first!');
      const btn = document.getElementById('bake-sprites-btn');
      const cam = document.getElementById('bake-camera-select')?.value || 'iso';
      const clipName = activeTimelineAnim ? activeTimelineAnim.name : null;
      if (btn) { btn.disabled = true; btn.textContent = 'Baking...'; }
      try {
        const r = await fetch('/api/bake_sprites', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ asset_id: currentAsset.id, clip_name: clipName, camera: cam, frames: 8, frame_size: 96, pixel_art: false }),
        });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Bake failed');
        updateAssetInList(d.manifest); selectAsset(d.manifest);
        alert(`Baked ${d.bake.directions}dir × ${d.bake.frames}f ${cam} sprite sheet (${d.bake.sheet_file})!`);
      } catch (e) { alert(e.message); }
      finally { if (btn) { btn.disabled = false; btn.textContent = '🎞 Bake 2D Sheet'; } }
    }

    let genCategory = '3d';

    function setGenCategory(cat) {
      genCategory = cat;
      for (const c of ['2d', '3d', 'tileset', 'audio']) {
        const b = document.getElementById('gen-cat-' + c);
        if (!b) continue;
        b.classList.toggle('btn-secondary', c !== cat);
      }
      const modeSel = document.getElementById('mode-select');
      const subWrap = document.getElementById('gen-subtype-wrap');
      const sizeWrap = document.getElementById('gen-size-wrap');
      const opts3d = document.getElementById('gen-3d-opts');
      const optsTile = document.getElementById('gen-tileset-opts');
      const optsAud = document.getElementById('gen-audio-opts');
      const pIn = document.getElementById('prompt-input');
      const hint = document.getElementById('gen-cat-hint');

      if (subWrap) subWrap.style.display = (cat === '2d') ? 'inline-flex' : 'none';
      if (sizeWrap) sizeWrap.style.display = (cat === '2d' || cat === '3d') ? 'inline-flex' : 'none';
      if (opts3d) opts3d.style.display = (cat === '3d') ? 'inline-flex' : 'none';
      if (optsTile) optsTile.style.display = (cat === 'tileset') ? 'inline-flex' : 'none';
      if (optsAud) optsAud.style.display = (cat === 'audio') ? 'inline-flex' : 'none';
      const audChips = document.getElementById('gen-audio-chips');
      if (audChips) audChips.style.display = (cat === 'audio') ? 'flex' : 'none';
      renderExampleChips(cat);

      if (cat === '3d') {
        if (modeSel) modeSel.value = 'model_3d';
        if (pIn) pIn.placeholder = "Describe a 3D model... e.g. 'weathered PS2 muscle car', 'tactical shotgun', 'zombie brute'";
        if (hint) hint.textContent = '3D Models, Characters, Weapons & Vehicles (.glb)';
      } else if (cat === '2d') {
        if (modeSel && modeSel.value === 'model_3d') modeSel.value = 'sprite_2d';
        if (pIn) pIn.placeholder = "Describe a 2D sprite, texture, or VFX... e.g. 'pixel art knight', 'cracked brick wall', 'fire explosion'";
        if (hint) hint.textContent = '2D Sprites, Layered Characters, PBR Textures & VFX';
      } else if (cat === 'tileset') {
        if (pIn) pIn.placeholder = "Optional theme... e.g. 'mossy stone crypt', 'icy cave platformer' (or just pick a Material and click Generate)";
        if (hint) hint.textContent = '16-Tile Autotile Sheet + Sample Level + Tiled (.tmx) Map';
      } else if (cat === 'audio') {
        if (pIn) pIn.placeholder = "Describe any SFX, ambient bed, or music loop... e.g. 'heavy shotgun blast', 'combat drum and bass loop'";
        if (hint) hint.textContent = 'Stereo 44.1kHz WAV SFX, Music Loops & Ambient Beds';
      }
    }

    const GEN_EXAMPLES = {
      '3d': [['🔫', 'tactical shotgun'], ['🔫', 'black pistol'], ['🎯', 'sniper rifle'], ['🧟', 'zombie brute'], ['🪖', 'soldier'],
             ['🐺', 'hellhound'], ['🚗', 'red muscle car'], ['🪖', 'army tank'], ['🏠', 'wooden house'], ['🛢', 'explosive red barrel'],
             ['📦', 'wooden crate'], ['🌲', 'pine tree']],
      '2d': [['⚔', 'knight with sword', 'sprite_2d'], ['🔥', 'fire mage', 'sprite_2d'], ['🏹', 'archer', 'sprite_2d'],
             ['👾', 'green slime monster', 'sprite_2d'], ['🐉', 'red dragon', 'sprite_2d'], ['🧪', 'blue health potion', 'sprite_2d'],
             ['💎', 'purple gem', 'sprite_2d'], ['🗡', 'pixel art sword icon', 'sprite_2d'], ['🦴', 'skeleton warrior', 'layered_2d'],
             ['🧱', 'cracked brick wall', 'texture_2d'], ['💥', 'fire explosion', 'vfx_2d']],
      'tileset': [['🌿', 'grassy platformer'], ['🏰', 'castle brick dungeon'], ['❄', 'icy cave platformer'], ['🏜', 'desert sand top down'],
                  ['🌋', 'lava cave'], ['🌊', 'water top down rpg'], ['🛸', 'sci-fi metal station']],
    };

    function renderExampleChips(cat) {
      const box = document.getElementById('gen-example-chips');
      if (!box) return;
      const list = GEN_EXAMPLES[cat] || [];
      box.style.display = list.length ? 'flex' : 'none';
      box.innerHTML = list.length ? '<span class="chips-label">Try:</span>' : '';
      for (const [icon, text, mode] of list) {
        const c = document.createElement('span');
        c.className = 'chip';
        c.textContent = `${icon} ${text}`;
        c.title = 'Fill the prompt with this example';
        c.onclick = () => {
          document.getElementById('prompt-input').value = text;
          if (mode) { const ms = document.getElementById('mode-select'); if (ms) ms.value = mode; }
          if (cat === 'tileset') { const b = document.getElementById('gen-tile-biome'); if (b) b.value = 'auto'; }
          document.getElementById('prompt-input').focus();
        };
        box.appendChild(c);
      }
    }

    async function generatePrompt() {
      const prompt = document.getElementById('prompt-input').value.trim();
      if (!prompt && genCategory !== 'tileset') return alert('Type a prompt first!');
      const btn = document.getElementById('gen-btn'); btn.disabled = true; btn.textContent = 'Generating...';
      try {
        const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
        const seedNum = getSeedValue();
        const tweakOf = (isSeedLocked() && currentAsset) ? currentAsset.id : null;

        if (genCategory === 'tileset') {
          const biome = document.getElementById('gen-tile-biome')?.value || 'auto';
          const view = document.getElementById('gen-tile-view')?.value || 'auto';
          const tileSize = parseInt(document.getElementById('gen-tile-px')?.value || '32', 10);
          const BIOME_WORDS = { auto: '', dungeon: 'stone dungeon', forest: 'grass', sci_fi: 'metal', desert: 'sand', snow: 'snow',
                                brick: 'brick castle', dirt: 'dirt', wood: 'wood', water: 'water', lava: 'lava' };
          const VIEW_WORDS = { auto: '', side: 'platformer side view', top: 'top down' };
          const full = [prompt, BIOME_WORDS[biome] || '', VIEW_WORDS[view] || ''].filter(Boolean).join(' ');
          const d = await runAsyncGenerate({
            prompt: full, mode: 'tileset_2d', resolution: tileSize * 4, seed: seedNum, engine: 'procedural', project_id: pid,
            ...(tweakOf ? { tweak_of: tweakOf } : {}),
          });
          assets.unshift(d); selectAsset(d);
          return;
        }

        if (genCategory === 'audio') {
          const dur = parseFloat(document.getElementById('gen-audio-dur')?.value) || 1.2;
          const loop = !!document.getElementById('gen-audio-loop')?.checked;
          const eng = document.getElementById('gen-engine').value;
          const r = await fetch('/api/generate', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ prompt, mode: 'audio_sfx', engine: eng, audio_duration: dur, audio_loop: loop, project_id: pid, seed: seedNum, ...(tweakOf ? { tweak_of: tweakOf } : {}) }),
          });
          const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Audio generation failed');
          assets.unshift(d); selectAsset(d);
          return;
        }

        const resVal = document.getElementById('res-select').value;
        const modeVal = (genCategory === '3d') ? 'model_3d' : (document.getElementById('mode-select').value || 'sprite_2d');
        const d = await runAsyncGenerate({
          prompt, positive_prompt: document.getElementById('pos-prompt-input').value.trim(), negative_prompt: document.getElementById('neg-prompt-input').value.trim(),
          mode: modeVal, resolution: resVal ? parseInt(resVal, 10) : null, seed: seedNum,
          engine: document.getElementById('gen-engine').value, bake_pbr: document.getElementById('bake-pbr-chk').checked, ps2_retro: document.getElementById('ps2-retro-chk').checked, generate_lods: document.getElementById('lods-chk').checked, project_id: pid,
          ...(tweakOf ? { tweak_of: tweakOf } : {}),
        });
        assets.unshift(d); selectAsset(d);
      } catch (e) { alert('Error: ' + e.message); } finally { btn.disabled = false; btn.textContent = '✨ Generate'; }
    }

    async function generateSFX() {
      const prompt = document.getElementById('sfx-prompt-input').value.trim(); if (!prompt) return;
      const btn = document.getElementById('sfx-btn'); btn.disabled = true; btn.textContent = 'Synthesizing...';
      try {
        const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
        const dur = parseFloat(document.getElementById('sfx-duration').value) || 1.2;
        const loop = document.getElementById('sfx-loop').checked;
        const eng = document.getElementById('sfx-engine').value;
        const seedNum = getSeedValue();
        const tweakOf = (isSeedLocked() && currentAsset) ? currentAsset.id : null;
        const r = await fetch('/api/generate', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ prompt, mode: 'audio_sfx', engine: eng, audio_duration: dur, audio_loop: loop, project_id: pid, seed: seedNum, ...(tweakOf ? { tweak_of: tweakOf } : {}) }),
        });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        assets.unshift(d); selectAsset(d);
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '🔊 Synthesize WAV'; }
    }

    async function runRefine() {
      const inst = document.getElementById('refine-input').value.trim(); if (!currentAsset || !inst) return;
      const btn = document.getElementById('refine-btn'); btn.disabled = true; btn.textContent = 'Refining...';
      try {
        const r = await fetch('/api/refine', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, instruction: inst }) });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        updateAssetInList(d); selectAsset(d); document.getElementById('refine-input').value = '';
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '✨ Refine'; }
    }

    async function runVisionCritique() {
      if (!currentAsset) return;
      const btn = document.getElementById('vision-btn'); btn.disabled = true; btn.textContent = '👁 Critiquing...';
      try {
        const r = await fetch('/api/vision-critique', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id }) });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        updateAssetInList(d); selectAsset(d);
        if (d.last_vision_critique) alert('Vision Critique:\n' + d.last_vision_critique);
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '👁 Vision Critique'; }
    }

    async function runBatchPack() {
      const pack = document.getElementById('batch-pack-select').value;
      const btn = document.getElementById('batch-btn'); btn.disabled = true; btn.textContent = 'Building Pack...';
      try {
        const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
        const r = await fetch('/api/batch-pack', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ pack_name: pack, project_id: pid }) });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        for (const a of (d.assets || []).reverse()) assets.unshift(a);
        if (d.assets && d.assets.length) selectAsset(d.assets[0]);
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '📦 Generate Pack'; }
    }

    async function runGenerateLods() {
      if (!currentAsset) return;
      const r = await fetch('/api/lods', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail);
      updateAssetInList(d); selectAsset(d);
    }

    async function runGeneratePhysics() {
      if (!currentAsset) return;
      const btn = document.getElementById('gen-physics-btn'); btn.disabled = true; btn.textContent = '⚙ Building...';
      try {
        const r = await fetch('/api/physics', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id }) });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail);
        updateAssetInList(d); selectAsset(d);
      } catch (e) { alert(e.message); } finally { btn.disabled = false; btn.textContent = '⚙ Physics'; }
    }

    async function toggleFavorite() {
      if (!currentAsset) return;
      const r = await fetch('/api/assets/meta', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, favorite: !currentAsset.favorite }) });
      const d = await r.json(); if (r.ok) { updateAssetInList(d); selectAsset(d); }
    }

    async function loadVersions(aid) {
      const r = await fetch(`/api/versions/${aid}`); const d = await r.json();
      currentAssetVersions = d.versions || [];
      const box = document.getElementById('versions-box');
      if (!currentAssetVersions.length) { box.innerHTML = ''; return; }
      box.innerHTML = 'History: ' + currentAssetVersions.slice(0, 4).map(v => `<a href="#" onclick="restoreVersion('${v}');return false;" style="color:var(--accent);margin-right:6px;">↺ ${v}</a>`).join('');
    }
    async function restoreVersion(vid) {
      const r = await fetch('/api/versions/restore', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, version_id: vid }) });
      const d = await r.json(); if (r.ok) { updateAssetInList(d); selectAsset(d); }
    }

    function renderInspector(asset) {
      const s = asset.spec, st = asset.stats || {};
      const seedVal = getSeedFromAsset(asset);
      const recVer = Number.isFinite(asset.version) ? asset.version : 1;
      const recParent = asset.parent_recipe || null;
      let html = `
        <div class="kv"><span>Prompt</span><span style="max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(s.prompt)}">${esc(s.prompt)}</span></div>
        ${s.positive_prompt ? `<div class="kv"><span style="color:#4ade80;">+ Pos</span><span style="max-width:170px;overflow:hidden;text-overflow:ellipsis;">${esc(s.positive_prompt)}</span></div>` : ''}
        ${s.negative_prompt ? `<div class="kv"><span style="color:#f87171;">− Neg</span><span style="max-width:170px;overflow:hidden;text-overflow:ellipsis;">${esc(s.negative_prompt)}</span></div>` : ''}
        <div class="kv"><span>Engine</span><span>${esc(asset.engine || 'procedural')}</span></div>
        <div class="kv"><span>Skeleton</span><span>${asset.rig ? asset.rig.bones.length + ' bones' : 'None'}</span></div>
        <div class="kv"><span>Seed</span><span>${seedVal !== null ? `<span class="seed-badge" title="Click to copy seed" onclick="copySeed(${seedVal})">🎯 ${seedVal} 📋</span>` : '—'}</span></div>
        <div class="kv"><span>Recipe</span><span title="${esc(recParent ? 'Derived from ' + recParent : 'Root recipe')}">v${recVer}${recParent ? ' ← ' + esc(String(recParent).slice(0, 16)) + (String(recParent).length > 16 ? '…' : '') : ' · root'}</span></div>
      `;
      if (st.triangles) html += `<div class="kv"><span>Geometry</span><span>${st.vertices}v / ${st.triangles}t</span></div>`;
      if (asset.physics) html += `<div class="kv"><span>Physics</span><span>${asset.physics.physics_type} · ${(asset.physics.rigid_body && asset.physics.rigid_body.mass_kg) || 0} kg</span></div>`;
      document.getElementById('details-card').innerHTML = html;

      const ac = document.getElementById('anims-card'), anims = asset.animations || [];
      if (!anims.length) ac.innerHTML = '<div style="font-size:11px;color:var(--muted);">No animations yet.</div>';
      else {
        ac.innerHTML = '';
        anims.forEach((an, i) => {
          const row = document.createElement('div'); row.className = 'kv';
          row.innerHTML = `<span style="cursor:pointer;">🎬 ${an.name}</span><span><button class="btn btn-secondary btn-sm" style="padding:1px 5px;font-size:10px;">📚 Save</button></span>`;
          row.querySelector('span').onclick = () => { if (s.category === 'model_3d') { window.play3DClip && window.play3DClip(i); renderTimeline(an); } else { active2DAnim = an; switchTab('animate'); } };
          row.querySelector('button').onclick = e => { e.stopPropagation(); saveClipToLib(an); };
          ac.appendChild(row);
        });
      }

      const links = document.getElementById('file-links'); links.innerHTML = '';
      for (const [k, fn] of Object.entries(asset.files || {})) {
        const a = document.createElement('a'); a.className = 'file-link'; a.href = `/api/download/${asset.id}/${fn}`; a.textContent = `⬇ ${fn}`; links.appendChild(a);
      }
    }

    async function browseExportFolder() {
      const r = await fetch('/api/browse-folder', { method: 'POST' }); const d = await r.json();
      if (r.ok && d.folder) { document.getElementById('export-dest-folder').value = d.folder; localStorage.setItem('codeforge_export_folder', d.folder); }
    }
    async function exportCurrent() {
      if (!currentAsset) return;
      const dest = document.getElementById('export-dest-folder').value.trim(), toast = document.getElementById('export-status');
      toast.classList.remove('error'); toast.style.display = 'none';
      if (!dest) { toast.textContent = 'Choose an export folder first.'; toast.classList.add('error'); toast.style.display = 'block'; return; }
      localStorage.setItem('codeforge_export_folder', dest);
      const r = await fetch('/api/export', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_id: currentAsset.id, dest_folder: dest, engine_preset: document.getElementById('export-preset').value }) });
      const d = await r.json();
      toast.textContent = r.ok ? `Exported ${d.copied_files.length} file(s) [${d.engine_preset}] to ${d.dest_dir}` : ('Error: ' + d.detail);
      if (!r.ok) toast.classList.add('error'); toast.style.display = 'block';
    }

    async function exportGamePack() {
      const dest = document.getElementById('export-dest-folder').value.trim(), toast = document.getElementById('export-status');
      toast.classList.remove('error'); toast.style.display = 'none';
      if (!dest) { toast.textContent = 'Choose a game project folder first.'; toast.classList.add('error'); toast.style.display = 'block'; return; }
      const ids = getFilteredAssets().slice(0, 30).map(a => a.id);
      if (!ids.length) return;
      localStorage.setItem('codeforge_export_folder', dest);
      const qTier = (document.getElementById('export-quality-tier') || {}).value || 'ps3';
      const r = await fetch('/api/export/game-pack', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_ids: ids, dest_folder: dest, engine_preset: document.getElementById('export-preset').value, quality_tier: qTier }),
      });
      const d = await r.json();
      toast.textContent = r.ok ? `📦 Game Pack [${(d.quality_tier || qTier).toUpperCase()}] exported (${d.copied_files.length} files + game_manifest.json) to ${d.dest_dir}` : ('Error: ' + d.detail);
      if (!r.ok) toast.classList.add('error'); toast.style.display = 'block';
    }

    async function downloadBatchZip() {
      const ids = getFilteredAssets().map(a => a.id); if (!ids.length) return;
      const r = await fetch('/api/batch-zip', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ asset_ids: ids }) });
      const blob = await r.blob(); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'codeforge_assets_pack.zip'; a.click();
    }
    function downloadRecipe() { if (currentAsset) window.location.href = `/api/recipe/${currentAsset.id}`; }
    async function importRecipe(input) {
      if (!input.files[0]) return;
      const fd = new FormData(); fd.append('file', input.files[0]);
      const r = await fetch('/api/recipe/import', { method: 'POST', body: fd }); const d = await r.json();
      if (!r.ok) return alert(d.detail); assets.unshift(d); selectAsset(d); input.value = '';
    }
    async function uploadSprite(input) {
      if (!input.files[0]) return;
      const fd = new FormData(); fd.append('file', input.files[0]);
      const r = await fetch('/api/upload-sprite', { method: 'POST', body: fd }); const d = await r.json();
      if (!r.ok) return alert(d.detail); assets.unshift(d); selectAsset(d); switchTab('rig'); input.value = '';
    }
    async function runCustomCode() {
      const r = await fetch('/api/custom-code', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ name: document.getElementById('code-name').value || 'custom', code: document.getElementById('code-editor').value, use_blender: document.getElementById('code-blender-chk').checked }) });
      const d = await r.json(); if (!r.ok) return alert(d.detail); assets.unshift(d); selectAsset(d);
    }
    async function deleteCurrent() {
      if (!currentAsset) return;
      await fetch(`/api/assets/${currentAsset.id}`, { method: 'DELETE' });
      assets = assets.filter(a => a.id !== currentAsset.id); currentAsset = null; renderGallery();
      const shown = getFilteredAssets();
      if (shown.length) {
        selectAsset(shown[0]);
      } else {
        if (window.clear3DModel) window.clear3DModel();
        ['preview-img', 'tile-grid', 'canvas-3d', 'rig-canvas-2d', 'audio-player', 'sheet-strip', 'timeline-box'].forEach(id => document.getElementById(id).style.display = 'none');
        document.getElementById('empty-hint').style.display = 'block';
        document.getElementById('viewport-title').textContent = 'Viewport — Ready';
        document.getElementById('viewport-controls').innerHTML = '';
        document.getElementById('details-card').innerHTML = '<div style="font-size:11px;color:var(--muted);">No asset selected.</div>';
        document.getElementById('anims-card').innerHTML = '<div style="font-size:11px;color:var(--muted);">No animations yet.</div>';
        document.getElementById('file-links').innerHTML = '<span style="font-size:11px;color:var(--muted);">—</span>';
        document.getElementById('versions-box').innerHTML = '';
        ['export-btn', 'delete-btn', 'fav-btn', 'share-recipe-btn', 'gen-lods-btn', 'gen-physics-btn', 'dup-btn'].forEach(id => { const el = document.getElementById(id); if (el) el.disabled = true; });
      }
    }
    function updateAssetInList(u) { const i = assets.findIndex(a => a.id === u.id); if (i >= 0) assets[i] = u; else assets.unshift(u); }
    function loadCodeTemplate(k) { document.getElementById('code-editor').value = k === '3d' ? CODE_3D_TEMPLATE : CODE_2D_TEMPLATE; }
    function loadCurrentAssetCode() { if (currentAsset && currentAsset.generated_code) document.getElementById('code-editor').value = currentAsset.generated_code; else alert('No AI/custom code on this asset.'); }
    function useAnimPreset(p) { document.getElementById('anim-prompt-input').value = p; runAnimate(); }
    function useSfxPreset(p, dur = 1.0, loop = false) {
      setGenCategory('audio');
      document.getElementById('prompt-input').value = p;
      const dEl = document.getElementById('gen-audio-dur');
      const lEl = document.getElementById('gen-audio-loop');
      if (dEl) dEl.value = dur;
      if (lEl) lEl.checked = !!loop;
      generatePrompt();
    }
    function getSeedValue() {
      const el = document.getElementById('seed-input');
      if (!el) return null;
      const raw = String(el.value ?? '').trim();
      if (!raw) return null;
      const n = parseInt(raw, 10);
      return Number.isFinite(n) ? n : null;
    }
    function getSeedFromAsset(asset) {
      if (!asset) return null;
      const s = asset.spec ? asset.spec.seed : null;
      if (typeof s === 'number' && Number.isFinite(s)) return s;
      if (typeof asset.seed === 'number' && Number.isFinite(asset.seed)) return asset.seed;
      return null;
    }
    function isSeedLocked() {
      const el = document.getElementById('lock-seed-chk');
      return !!(el && el.checked);
    }
    function onLockSeedChange() {
      const hint = document.getElementById('seed-lock-hint');
      const locked = isSeedLocked();
      if (locked) {
        if (getSeedValue() === null && currentAsset) {
          const s = getSeedFromAsset(currentAsset);
          if (s !== null) document.getElementById('seed-input').value = s;
        }
        if (getSeedValue() === null) randomizeSeed();
      }
      if (hint) hint.textContent = locked
        ? '🔒 Locked: tweaks, refine & variants reuse this base seed.'
        : 'Same seed → same asset. Lock keeps the seed across tweaks.';
      try { localStorage.setItem('codeforge_lock_seed', locked ? '1' : '0'); } catch (_) {}
    }
    function copySeed(seed, ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      let val = (seed !== undefined && seed !== null && seed !== '') ? seed : getSeedValue();
      if (val === null || val === undefined || val === '') val = getSeedFromAsset(currentAsset);
      if (val === null || val === undefined || val === '') { showToast('No seed yet — generate an asset or type a seed first.', 'warn'); return; }
      const txt = String(val);
      const done = () => {
        const h = document.getElementById('seed-lock-hint');
        if (h) { h.textContent = `📋 Copied seed ${txt}`; setTimeout(() => { onLockSeedChange(); }, 1500); }
        if (typeof showToast === 'function') showToast(`Copied seed ${txt}`);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done).catch(() => { try { prompt('Copy seed:', txt); } catch (_) {} });
      } else {
        try { prompt('Copy seed:', txt); } catch (_) {}
      }
    }
    function randomizeSeed() { document.getElementById('seed-input').value = Math.floor(Math.random()*999999); }

    ['prompt-input', 'pos-prompt-input', 'neg-prompt-input'].forEach(id => document.getElementById(id)?.addEventListener('keydown', e => { if (e.key === 'Enter') generatePrompt(); }));
    document.getElementById('refine-input')?.addEventListener('keydown', e => { if (e.key === 'Enter') runRefine(); });
    document.getElementById('anim-prompt-input')?.addEventListener('keydown', e => { if (e.key === 'Enter') runAnimate(); });
    document.getElementById('ai-frame-refine-input')?.addEventListener('keydown', e => { if (e.key === 'Enter') runAIFrameRefine(); });

    // --- Interactive Guided Tour ---
    const TOUR_STEPS = [
      {
        title: '1. Top Bar: Workspaces, Style Bible & Local AI',
        selector: 'header',
        body: 'Switch game project workspaces, lock a consistent <b>🎨 Style Bible</b> (palette + art direction), check your <b>Blender</b> &amp; <b>Local AI</b> status pills, or click <b>⚙ AI Model</b> to connect Ollama, LM Studio, llama.cpp, KoboldCpp, Jan or any OpenAI-compatible local AI.'
      },
      {
        title: '2. Left Sidebar: Searchable Gallery, Upload & Recipes',
        selector: '.sidebar',
        body: 'Browse all generated assets with live search and category filters (3D, 2D, PBR, SFX, ★ Favorites). Click <b>⬆ 2D</b> to upload any PNG/JPG to rig &amp; animate, <b>📥</b> to import a shareable <code>.codeforge</code> recipe, or <b>📦</b> to download all visible assets as a ZIP.'
      },
      {
        title: '3. Tab 1 — Generate (Main + Positive + Negative Prompts)',
        tab: 'generate',
        selector: '#panel-generate',
        body: 'Put your main subject in the top bar (e.g. <i>zombie</i>), what you <b>WANT</b> in green <b>+ Positive</b>, and what you <b>DON\'T WANT</b> in red <b>− Negative</b>. Pick your loaded <b>Local AI (PS2/PS3 High-Detail)</b> or <b>Instant Procedural</b>, choose 3D / 2D / Layered Limbs / PBR / Auto-Tileset / VFX, or use <b>✨ Refine</b>, <b>👁 Vision Self-Critique</b>, and <b>📦 Batch Packs</b>!'
      },
      {
        title: '4. Tab 2 — Rig & IK Studio (2D & 3D Skeletons)',
        tab: 'rig',
        selector: '#panel-rig',
        body: 'Click <b>🦴 Auto-Rig</b> to fit a skeleton automatically to any 2D sprite or 3D model. On 2D sprites, drag green/orange joints directly on the canvas, turn on <b>🦾 2-Bone IK</b> for natural limb bending, toggle <b>🔥 Weight Heatmap</b> to inspect skinning, use <b>Ctrl+Z / Ctrl+Y</b> for Undo/Redo, and click <b>💾 Save Rig</b>.'
      },
      {
        title: '5. Tab 3 — Animation Studio & 8-Dir 3D→2D',
        tab: 'animate',
        selector: '#panel-animate',
        body: 'Type any motion prompt (e.g. <i>zombie shambling walk cycle</i>) and click <b>🎬 Animate</b>. 2D sprites render a looping GIF + horizontal Sprite Sheet; 3D models export a real multi-clip rigged <code>_animated.glb</code> playable live in Three.js! You can also save/apply clips from the <b>📚 Clip Library</b> or render an <b>🧭 8-Direction 2D Sheet</b> from any 3D model.'
      },
      {
        title: '6. Tab 4 — Audio SFX Studio (Pure-Code WAV)',
        tab: 'audio',
        selector: '#panel-audio',
        body: 'Generate game-ready 44.1kHz 16-bit <code>.wav</code> sound effects (shotgun blasts, reloads, zombie groans, footsteps, explosions, lasers, UI clicks) purely via DSP math—with instant waveform preview and in-browser audio playback.'
      },
      {
        title: '7. Tab 5 — Sandboxed Code Lab',
        tab: 'code',
        selector: '#panel-code',
        body: 'Click <b>Load Asset Code</b> to inspect or edit the exact Python code your local AI wrote, or check <b>Run in Blender (bpy)</b> for high-detail Blender scripts. All code runs through an AST security sandbox.'
      },
      {
        title: '8. Interactive Live Viewport & Timeline',
        tab: 'generate',
        selector: '.viewport-card',
        body: 'Orbit &amp; inspect 3D models with wireframe, skeleton overlay, and multi-clip playback; check 2D PBR maps with <b>2×2 Tile Check</b>; toggle <b>2D Normal Map</b> on sprites; or edit 2D bones directly on the canvas.'
      },
      {
        title: '9. Right Inspector: Export to Any Folder, Engine Presets & History',
        selector: '.inspector',
        body: 'Star favorites, save animations to your Clip Library, generate <b>📐 LODs+Col</b>, share tiny <b>🔗 .codeforge</b> recipes, roll back via <b>Version History</b>, or pick an Engine Preset (Raw, Three.js, Godot 4, Unity, Unreal) and click <b>📁 Browse</b> to export directly to any folder on your PC!'
      }
    ];
    let tourIdx = 0;

    function clearTourHighlight() {
      document.querySelectorAll('.tour-highlight').forEach(el => el.classList.remove('tour-highlight'));
    }
    function renderTourStep() {
      clearTourHighlight();
      const step = TOUR_STEPS[tourIdx];
      if (step.tab) switchTab(step.tab);
      document.getElementById('tour-badge').textContent = `Tour Step ${tourIdx + 1} of ${TOUR_STEPS.length}`;
      document.getElementById('tour-title').textContent = step.title;
      document.getElementById('tour-body').innerHTML = step.body;
      document.getElementById('tour-prev-btn').disabled = (tourIdx === 0);
      document.getElementById('tour-next-btn').textContent = (tourIdx === TOUR_STEPS.length - 1) ? 'Finish ✔' : 'Next →';
      const target = document.querySelector(step.selector);
      if (target) { target.classList.add('tour-highlight'); target.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
    }
    function startTour() {
      tourIdx = 0;
      document.getElementById('tour-overlay').style.display = 'flex';
      renderTourStep();
    }
    function stepTour(delta) {
      const next = tourIdx + delta;
      if (next < 0) return;
      if (next >= TOUR_STEPS.length) { endTour(); return; }
      tourIdx = next;
      renderTourStep();
    }
    function endTour() {
      clearTourHighlight();
      document.getElementById('tour-overlay').style.display = 'none';
    }

    // --- AI Studio Copilot Chatbot (Full Studio Control) ---
    let chatHistory = [];
    function toggleChatDrawer() {
      document.getElementById('chat-drawer').classList.toggle('open');
      if (document.getElementById('chat-drawer').classList.contains('open')) {
        document.getElementById('chat-input').focus();
      }
    }
    function clearCopilotChat() {
      chatHistory = [];
      document.getElementById('chat-messages').innerHTML = '<div class="chat-msg assistant">Chat cleared. Tell me what you want to build or ask how to use any feature!</div>';
    }
    async function reprimeModel() {
      const badge = document.getElementById('copilot-howto-badge');
      badge.textContent = '📖 Priming model with how to for ai.md...';
      const r = await fetch('/api/ai/prime', { method: 'POST' });
      const d = await r.json();
      badge.textContent = d.primed ? `📖 Primed into ${d.model} ✔` : (d.message || 'Offline (will auto-prime when online)');
    }
    function appendChatMsg(role, text, actions) {
      const box = document.getElementById('chat-messages');
      const div = document.createElement('div');
      div.className = 'chat-msg ' + role;
      div.textContent = text;
      if (actions && actions.length) {
        const aw = document.createElement('div'); aw.className = 'chat-actions';
        for (const a of actions) {
          const p = document.createElement('div');
          p.className = 'chat-act-pill' + (a.ok ? '' : ' fail');
          p.textContent = (a.ok ? '✅ ' : '❌ ') + a.summary;
          aw.appendChild(p);
        }
        div.appendChild(aw);
      }
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
    }
    function sendQuickChat(text) {
      document.getElementById('chat-input').value = text;
      sendCopilotChat();
    }
    let pendingChatImages = [];
    function renderChatPhotoStrip() {
      const strip = document.getElementById('chat-photo-strip');
      if (!strip) return;
      if (!pendingChatImages.length) { strip.style.display = 'none'; strip.innerHTML = ''; return; }
      strip.style.display = 'flex';
      strip.innerHTML = pendingChatImages.map((src, idx) => `
        <div style="position:relative;width:48px;height:48px;border-radius:6px;overflow:hidden;border:1px solid #38bdf8;">
          <img src="${src}" style="width:100%;height:100%;object-fit:cover;" />
          <button onclick="removeCopilotPhoto(${idx})" style="position:absolute;top:0;right:0;background:rgba(15,23,42,0.85);color:#f87171;border:none;font-size:10px;cursor:pointer;padding:0 3px;">✕</button>
        </div>`).join('');
      if (typeof window.setViewportRefOverlay === 'function' && pendingChatImages.length) {
        window.setViewportRefOverlay(pendingChatImages[pendingChatImages.length - 1], false);
      }
    }
    window.removeCopilotPhoto = function (idx) {
      pendingChatImages.splice(idx, 1);
      renderChatPhotoStrip();
    };
    window.handleCopilotPhotoFiles = function (fileList) {
      if (!fileList) return;
      for (const f of Array.from(fileList)) {
        if (!f.type || !f.type.startsWith('image/')) continue;
        if (pendingChatImages.length >= 4) break;
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === 'string') {
            pendingChatImages.push(reader.result);
            renderChatPhotoStrip();
          }
        };
        reader.readAsDataURL(f);
      }
    };
    (function wireCopilotPhotoDropAndPaste() {
      const inp = document.getElementById('chat-input');
      if (inp) {
        inp.addEventListener('paste', e => {
          const items = (e.clipboardData && e.clipboardData.items) || [];
          const imgs = [];
          for (const it of items) {
            if (it.type && it.type.startsWith('image/')) {
              const f = it.getAsFile();
              if (f) imgs.push(f);
            }
          }
          if (imgs.length) { e.preventDefault(); window.handleCopilotPhotoFiles(imgs); }
        });
      }
      const drawer = document.getElementById('chat-drawer');
      if (drawer) {
        drawer.addEventListener('dragover', e => { e.preventDefault(); });
        drawer.addEventListener('drop', e => {
          e.preventDefault();
          if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
            window.handleCopilotPhotoFiles(e.dataTransfer.files);
          }
        });
      }
    })();

    async function sendCopilotChat() {
      const inp = document.getElementById('chat-input');
      const text = inp.value.trim();
      const attachedImgs = pendingChatImages.slice();
      if (!text && !attachedImgs.length) return;
      const msgText = text || 'Turn this reference photo into a game-ready 3D asset with appropriate rig and animations.';
      inp.value = '';
      pendingChatImages = [];
      renderChatPhotoStrip();
      appendChatMsg('user', msgText + (attachedImgs.length ? `\n[📷 ${attachedImgs.length} reference photo(s) attached]` : ''));
      chatHistory.push({ role: 'user', content: msgText });

      const btn = document.getElementById('chat-send-btn');
      const progBox = document.getElementById('copilot-progress');
      const progLabel = document.getElementById('copilot-stage-label');
      const progMeta = document.getElementById('copilot-stage-meta');
      const progFill = document.getElementById('copilot-progress-fill');
      const progDot = document.getElementById('copilot-pulse-dot');
      btn.disabled = true; btn.textContent = '...';

      const t0 = performance.now();
      let genStartMs = 0;
      let lastPct = 6;
      if (progBox) {
        progBox.style.display = 'block';
        if (progLabel) progLabel.textContent = 'Preparing Studio context...';
        if (progMeta) progMeta.textContent = '0.0s';
        if (progFill) progFill.style.width = '6%';
        if (progDot) progDot.style.background = '#38bdf8';
      }

      const pollTimer = setInterval(async () => {
        const elSec = (performance.now() - t0) / 1000;
        let label = 'Thinking...';
        let meta = `${elSec.toFixed(1)}s`;
        let pct = Math.max(lastPct, Math.min(84, 8 + elSec * 2.2));
        try {
          const sr = await fetch('/api/ai/slot');
          if (sr.ok) {
            const s = await sr.json();
            const cop = s.copilot || {};
            if (cop.stage === 'executing') {
              label = cop.detail || 'Running Studio action...';
              const frac = cop.action_total > 0 ? (cop.action_index / cop.action_total) : 0.5;
              pct = Math.max(lastPct, Math.round(86 + frac * 11));
              meta = `Action ${cop.action_index || 1}/${cop.action_total || 1} · ${elSec.toFixed(1)}s`;
              if (progDot) progDot.style.background = '#4ade80';
            } else if (s.busy) {
              const dec = Number(s.decoded_tokens || 0);
              const pt = Number(s.prompt_tokens || 0);
              const proc = Number(s.processed_tokens || 0);
              const cached = Number(s.cached_tokens || 0);
              if (dec > 0) {
                if (!genStartMs) genStartMs = performance.now();
                const genSec = Math.max(0.2, (performance.now() - genStartMs) / 1000);
                const tps = (dec / genSec).toFixed(1);
                label = `Generating reply (${dec} tok · ${tps} tok/s)`;
                // Asymptotic 48% -> 88% as tokens stream out
                pct = Math.max(lastPct, Math.min(88, Math.round(48 + (1 - Math.exp(-dec / 140)) * 40)));
                meta = `${pct}% · ${elSec.toFixed(1)}s`;
                if (progDot) progDot.style.background = '#a78bfa';
              } else if (pt > 0 && proc > 0) {
                const ratio = Math.min(1, proc / pt);
                label = cached > 0
                  ? `Reading prompt (${proc}/${pt} tok · ${cached} cached)`
                  : `Reading prompt (${proc}/${pt} tok)`;
                pct = Math.max(lastPct, Math.round(10 + ratio * 38));
                meta = `${pct}% · ${elSec.toFixed(1)}s`;
                if (progDot) progDot.style.background = '#f59e0b';
              } else {
                label = cop.detail || 'Prefilling prompt on GPU...';
                pct = Math.max(lastPct, Math.min(44, Math.round(12 + elSec * 3.5)));
                meta = `${pct}% · ${elSec.toFixed(1)}s`;
                if (progDot) progDot.style.background = '#f59e0b';
              }
            } else if (cop.stage === 'preparing') {
              label = cop.detail || 'Preparing Studio context...';
              pct = Math.max(lastPct, 10);
            } else if (cop.stage === 'thinking') {
              label = cop.detail || 'Waiting for local AI slot...';
              pct = Math.max(lastPct, Math.min(40, Math.round(12 + elSec * 2.5)));
            }
          }
        } catch (_) {}
        lastPct = pct;
        if (progLabel) progLabel.textContent = label;
        if (progMeta) progMeta.textContent = meta;
        if (progFill) progFill.style.width = `${pct}%`;
      }, 400);

      try {
        const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
        // #3 Live SSE Token Streaming from /api/ai/chat/stream!
        const r = await fetch('/api/ai/chat/stream', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            messages: chatHistory,
            current_asset_id: currentAsset ? currentAsset.id : null,
            active_tab: activeTab,
            project_id: pid,
            images: attachedImgs,
          }),
        });
        if (!r.ok || !r.body) throw new Error('Stream error');

        const box = document.getElementById('chat-messages');
        const liveDiv = document.createElement('div');
        liveDiv.className = 'chat-msg assistant';
        liveDiv.textContent = '';
        box.appendChild(liveDiv);

        const reader = r.body.getReader();
        const dec = new TextDecoder();
        let buf = '', streamed = '', finalData = null;
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const parts = buf.split('\n\n');
          buf = parts.pop() || '';
          for (const part of parts) {
            const ln = part.trim();
            if (!ln.startsWith('data:')) continue;
            try {
              const ev = JSON.parse(ln.slice(5).trim());
              if (ev.type === 'delta' && ev.token) {
                streamed += ev.token;
                // Hide raw <studio_action> tags during live streaming
                liveDiv.textContent = streamed.replace(/<studio_action>[\s\S]*?(?:<\/studio_action>|$)/gi, '').trim() || 'Working...';
                box.scrollTop = box.scrollHeight;
              } else if (ev.type === 'done') {
                finalData = ev;
              } else if (ev.type === 'error') {
                throw new Error(ev.detail || 'Chat stream error');
              }
            } catch (pe) { if (pe.message && pe.message.includes('Chat stream')) throw pe; }
          }
        }
        clearInterval(pollTimer);
        const totalSec = ((performance.now() - t0) / 1000).toFixed(1);
        if (progLabel) progLabel.textContent = 'Response complete!';
        if (progMeta) progMeta.textContent = `100% · ${totalSec}s`;
        if (progFill) progFill.style.width = '100%';
        if (progDot) progDot.style.background = '#4ade80';

        const d = finalData || { reply: streamed || 'Done.' };
        liveDiv.remove();
        chatHistory.push({ role: 'assistant', content: d.reply });
        appendChatMsg('assistant', d.reply, d.actions_executed || []);

        // Live-sync Studio UI with any assets or tabs the AI changed!
        if (d.updated_assets && d.updated_assets.length) {
          for (const u of d.updated_assets) updateAssetInList(u);
          renderGallery();
        }
        if (d.select_asset_id) {
          const target = assets.find(a => a.id === d.select_asset_id);
          if (target) selectAsset(target);
        }
        if (d.switch_tab) switchTab(d.switch_tab);
      } catch (e) {
        clearInterval(pollTimer);
        appendChatMsg('assistant', '⚠️ ' + e.message + '\n(Make sure your local AI server is running or configure a model in ⚙ AI.)');
      } finally {
        clearInterval(pollTimer);
        btn.disabled = false; btn.textContent = 'Send';
        setTimeout(() => { if (progBox) progBox.style.display = 'none'; }, 450);
      }
    }
    window.loadAssets = loadAssets;
    document.getElementById('chat-input').addEventListener('keydown', e => { if (e.key === 'Enter') sendCopilotChat(); });

    loadCodeTemplate('3d'); renderExampleChips('3d'); checkAI(); pollGpuQueue(); setInterval(pollGpuQueue, 4000); loadProjects().then(loadAssets);

// --- Phase A: Resizable Workspace Splitters ---
function initSplitters() {
  const ws = document.querySelector('.workspace');
  const sl = document.getElementById('splitter-left');
  const sr = document.getElementById('splitter-right');
  if (!ws || !sl || !sr) return;
  let dragSide = null;
  sl.addEventListener('mousedown', () => { dragSide = 'left'; sl.classList.add('dragging'); });
  sr.addEventListener('mousedown', () => { dragSide = 'right'; sr.classList.add('dragging'); });
  window.addEventListener('mousemove', e => {
    if (!dragSide) return;
    if (dragSide === 'left') {
      const w = Math.max(200, Math.min(440, e.clientX));
      ws.style.setProperty('--left-w', w + 'px');
    } else {
      const w = Math.max(260, Math.min(480, window.innerWidth - e.clientX));
      ws.style.setProperty('--right-w', w + 'px');
    }
  });
  window.addEventListener('mouseup', () => {
    dragSide = null; sl.classList.remove('dragging'); sr.classList.remove('dragging');
  });
}
initSplitters();

// --- Phase A: Async Job Queue Helper (Live SSE Progress + Cancel) ---
let activeJobId = null, activeJobES = null;
async function cancelActiveJob() {
  if (!activeJobId) return;
  await fetch(`/api/jobs/${activeJobId}/cancel`, { method: 'POST' });
}
async function duplicateCurrent() {
  if (!currentAsset) return;
  const r = await fetch(`/api/assets/${currentAsset.id}/duplicate`, { method: 'POST' });
  const d = await r.json();
  if (!r.ok) return alert(d.detail);
  assets.unshift(d); selectAsset(d);
}
async function runCharacterForge(randomize = false) {
  const btn = document.getElementById('cf-forge-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Forging...'; }
  try {
    const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
    const r = await fetch('/api/character-forge', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        body_type: document.getElementById('cf-body').value,
        armor_style: document.getElementById('cf-armor').value,
        primary_hex: document.getElementById('cf-c1').value,
        secondary_hex: document.getElementById('cf-c2').value,
        accent_hex: document.getElementById('cf-c3').value,
        glowing_eyes: document.getElementById('cf-glow').checked,
        backpack: document.getElementById('cf-pack').checked,
        helmet: document.getElementById('cf-helm').checked,
        randomize: !!randomize,
        project_id: pid,
      }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    closeModal('forge-modal');
    assets.unshift(d); selectAsset(d);
  } catch (e) { alert('Forge error: ' + e.message); }
  finally { if (btn) { btn.disabled = false; btn.textContent = '🧬 Forge Character'; } }
}
async function runVariantsBatch() {
  const prompt = document.getElementById('prompt-input').value.trim();
  if (!prompt) return alert('Enter a prompt in the top bar first!');
  const btn = document.getElementById('variants-btn'); btn.disabled = true; btn.textContent = 'Generating 6...';
  try {
    const pid = document.getElementById('project-select').value === 'all' ? 'default' : document.getElementById('project-select').value;
    const seedNum = getSeedValue();
    const payload = { prompt, count: 6, mode: document.getElementById('mode-select').value, project_id: pid };
    if (seedNum !== null) payload.base_seed = seedNum;
    if (isSeedLocked() && currentAsset) payload.parent_recipe = currentAsset.id;
    const r = await fetch('/api/variants', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    for (const v of (d.variants || []).reverse()) assets.unshift(v);
    if (d.variants && d.variants.length) selectAsset(d.variants[0]);
    window.open(d.contact_sheet, '_blank');
  } catch (e) { alert('Variants error: ' + e.message); }
  finally { btn.disabled = false; btn.textContent = '🎲 6 Variants'; }
}
async function runAsyncGenerate(payload) {
  const bar = document.getElementById('job-bar');
  const fill = document.getElementById('job-progress-fill');
  const lbl = document.getElementById('job-status-lbl');
  const r = await fetch('/api/jobs/generate', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload) });
  const job = await r.json();
  if (!r.ok) throw new Error(job.detail || 'Job submit failed');
  activeJobId = job.id;
  if (bar) { bar.classList.add('active'); fill.style.width = '8%'; lbl.textContent = 'Queued...'; }
  return await new Promise((resolve, reject) => {
    let settled = false;
    const finish = (ok, val) => {
      if (settled) return;
      settled = true;
      if (activeJobES) { try { activeJobES.close(); } catch (_) {} activeJobES = null; }
      activeJobId = null;
      if (bar) bar.classList.remove('active');
      ok ? resolve(val) : reject(val);
    };
    const handleState = st => {
      if (!st) return;
      if (fill) fill.style.width = (st.progress || 0) + '%';
      if (lbl) lbl.textContent = `${(st.status || 'running').toUpperCase()} (${st.progress || 0}%): ${st.message || ''}`;
      if (st.status === 'done') finish(true, st.result);
      else if (st.status === 'failed' || st.status === 'cancelled' || st.status === 'interrupted') {
        finish(false, new Error(st.error || st.message || st.status));
      }
    };
    const pollFallback = async () => {
      while (!settled) {
        await new Promise(res => setTimeout(res, 900));
        if (settled) break;
        try {
          const pr = await fetch(`/api/jobs/${job.id}`);
          if (pr.ok) handleState(await pr.json());
        } catch (_) {}
      }
    };
    const es = new EventSource(`/api/jobs/${job.id}/stream`);
    activeJobES = es;
    es.onmessage = ev => handleState(JSON.parse(ev.data));
    es.onerror = () => {
      try { es.close(); } catch (_) {}
      if (!settled) pollFallback();
    };
  });
}

// ---------- Superseded Build Archiver Modal ----------
async function openArchiveModal() {
  openModal('archive-modal');
  const sumEl = document.getElementById('archive-summary');
  const listEl = document.getElementById('archive-list');
  const btn = document.getElementById('archive-confirm-btn');
  if (sumEl) sumEl.textContent = 'Scanning library for superseded / duplicate test builds...';
  if (listEl) listEl.innerHTML = '';
  if (btn) btn.disabled = true;
  try {
    const r = await fetch('/api/library/superseded');
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Scan failed');
    const groups = d.groups || [];
    if (!groups.length) {
      if (sumEl) sumEl.textContent = 'Your library is clean! No superseded duplicate test builds found.';
      if (listEl) listEl.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:12px;text-align:center;">Nothing to archive.</div>';
      return;
    }
    if (sumEl) sumEl.innerHTML = `Found <b>${d.total_candidates}</b> superseded build(s) across <b>${groups.length}</b> group(s) — <b>${d.reclaimable_mb} MB</b> reclaimable. Favorites and the newest/animated build in each group are always kept.`;
    if (listEl) {
      listEl.innerHTML = groups.map(g => {
        const k = g.keeper;
        const kTag = k.favorite ? '★ Fav' : (k.has_anim ? '🎬 Anim' : (k.has_rig ? '🦴 Rig' : 'Newest'));
        const rows = g.superseded.map(s => `
          <label style="display:flex;align-items:center;gap:8px;font-size:12px;padding:4px 6px;border-radius:6px;background:rgba(255,255,255,0.03);cursor:pointer;">
            <input type="checkbox" class="archive-chk" value="${s.id}" checked />
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${s.id}">${s.id}</span>
            <span style="font-size:11px;color:var(--muted);">${s.size_mb} MB</span>
          </label>`).join('');
        return `
          <div style="border:1px solid var(--border);border-radius:8px;padding:8px;">
            <div style="font-size:12px;font-weight:600;margin-bottom:4px;display:flex;justify-content:space-between;gap:8px;">
              <span>Keep: <code style="color:#4ade80;">${k.id}</code> <span style="font-size:10px;opacity:0.8;">(${kTag})</span></span>
              <span style="color:#fbbf24;font-size:11px;">+${g.reclaimable_mb} MB</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:4px;">${rows}</div>
          </div>`;
      }).join('');
    }
    if (btn) btn.disabled = false;
  } catch (e) {
    if (sumEl) sumEl.textContent = 'Scan error: ' + e.message;
  }
}

function toggleArchiveAll(checked) {
  document.querySelectorAll('#archive-list .archive-chk').forEach(cb => { cb.checked = !!checked; });
}

async function runArchiveSelected() {
  const ids = [...document.querySelectorAll('#archive-list .archive-chk:checked')].map(cb => cb.value);
  if (!ids.length) return alert('Select at least one build to archive.');
  const btn = document.getElementById('archive-confirm-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Archiving...'; }
  try {
    const r = await fetch('/api/library/archive', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: ids }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Archive failed');
    closeModal('archive-modal');
    if (typeof loadAssets === 'function') await loadAssets();
    if (typeof showToast === 'function') showToast(`Archived ${d.archived_count} build(s) (${d.freed_mb} MB moved to output/_archive/)`);
    else alert(`Archived ${d.archived_count} build(s) (${d.freed_mb} MB moved to output/_archive/).`);
  } catch (e) {
    alert('Archive error: ' + e.message);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '🗄️ Archive Selected'; }
  }
}

// ---------- 3D Viewport Reference-Photo Onion-Skin Overlay ----------
let _refOverlaySrc = '';
let _refOverlayVisible = false;
let _refOverlayFlipped = false;

function _syncRefOverlayUI() {
  const img = document.getElementById('ref-overlay-img');
  const btn = document.getElementById('ref-overlay-btn');
  const op = document.getElementById('ref-overlay-opacity');
  const flip = document.getElementById('ref-overlay-flip');
  const clr = document.getElementById('ref-overlay-clear');
  if (!img || !btn) return;
  const has = !!_refOverlaySrc;
  img.src = _refOverlaySrc || '';
  img.style.display = has && _refOverlayVisible ? 'block' : 'none';
  img.style.transform = _refOverlayFlipped ? 'scaleX(-1)' : 'none';
  if (op) op.style.display = has ? 'inline-block' : 'none';
  if (flip) flip.style.display = has ? 'inline-block' : 'none';
  if (clr) clr.style.display = has ? 'inline-block' : 'none';
  btn.textContent = has ? (_refOverlayVisible ? '🖼️ Ref: ON' : '🖼️ Ref: OFF') : '🖼️ Ref Overlay';
  btn.classList.toggle('btn-purple', has && _refOverlayVisible);
  btn.classList.toggle('btn-secondary', !(has && _refOverlayVisible));
}

window.setViewportRefOverlay = function (dataUrl, showNow = true) {
  if (!dataUrl) return;
  _refOverlaySrc = dataUrl;
  if (showNow) _refOverlayVisible = true;
  _syncRefOverlayUI();
};

function toggleRefOverlay() {
  if (!_refOverlaySrc) {
    const inp = document.getElementById('ref-overlay-input');
    if (inp) inp.click();
    return;
  }
  _refOverlayVisible = !_refOverlayVisible;
  _syncRefOverlayUI();
}

function handleRefOverlayFile(ev) {
  const f = ev?.target?.files?.[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    window.setViewportRefOverlay(reader.result, true);
    if (ev.target) ev.target.value = '';
  };
  reader.readAsDataURL(f);
}

function setRefOverlayOpacity(val) {
  const img = document.getElementById('ref-overlay-img');
  if (img) img.style.opacity = String(Math.max(0.05, Math.min(0.95, Number(val) / 100)));
}

function flipRefOverlay() {
  _refOverlayFlipped = !_refOverlayFlipped;
  _syncRefOverlayUI();
}

function clearRefOverlay() {
  _refOverlaySrc = '';
  _refOverlayVisible = false;
  _refOverlayFlipped = false;
  _syncRefOverlayUI();
}

// ---------- Multi-Workspace Manager (Isolated Asset & Project Folders) ----------
let _lastWorkspaceState = null;

async function refreshWorkspaceHeader() {
  try {
    const r = await fetch('/api/workspaces');
    const d = await r.json();
    _lastWorkspaceState = d;
    const sel = document.getElementById('sidebar-ws-select');
    if (sel) {
      sel.innerHTML = (d.workspaces || []).map(w => `<option value="${w.id}" ${w.active ? 'selected' : ''}>${w.name} (${w.asset_count})</option>`).join('');
    }
    return d;
  } catch (_) { return null; }
}

async function quickCreateWorkspace() {
  const name = prompt('Name your new workspace (e.g. Sci-Fi FPS, Fantasy RPG):');
  if (!name || !name.trim()) return;
  const r = await fetch('/api/workspaces/create', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: name.trim() }),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.detail || 'Create workspace failed');
  resetViewportToEmpty();
  await refreshWorkspaceHeader();
  if (typeof loadAssets === 'function') await loadAssets();
  if (typeof window.initEngineStudio === 'function') window.initEngineStudio();
}

async function quickDeleteWorkspace() {
  const d = _lastWorkspaceState || await refreshWorkspaceHeader();
  const active = (d?.workspaces || []).find(w => w.active);
  if (!active || active.builtin) return alert('Default Studio is the built-in workspace and cannot be deleted.');
  if (!confirm(`Delete workspace "${active.name}" and switch back to Default Studio?`)) return;
  const r = await fetch('/api/workspaces/remove', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: active.id, delete_files: false }),
  });
  const res = await r.json();
  if (!r.ok) return alert(res.detail || 'Remove failed');
  resetViewportToEmpty();
  await refreshWorkspaceHeader();
  if (typeof loadAssets === 'function') await loadAssets();
  if (typeof window.initEngineStudio === 'function') window.initEngineStudio();
}

async function openWorkspaceModal() {
  openModal('workspace-modal');
  const d = await refreshWorkspaceHeader();
  renderWorkspaceList(d);
}

function renderWorkspaceList(d) {
  const box = document.getElementById('ws-list');
  if (!box || !d) return;
  box.innerHTML = (d.workspaces || []).map(w => `
    <div style="border:1px solid ${w.active ? '#a78bfa' : 'var(--border)'};background:${w.active ? 'rgba(139,92,246,0.14)' : 'rgba(255,255,255,0.02)'};border-radius:8px;padding:8px;display:flex;align-items:center;gap:8px;">
      <div style="flex:1;min-width:0;">
        <div style="font-weight:700;font-size:13px;">${w.active ? '● ' : ''}${w.name} ${w.builtin ? '<span style="font-size:10px;opacity:0.7;">(default)</span>' : ''}</div>
        <div style="font-size:11px;color:var(--muted);">${w.asset_count} assets · ${w.scene_count} scenes · <code>${w.paths.assets}</code></div>
      </div>
      ${w.active ? '<span style="font-size:11px;color:#4ade80;font-weight:600;">Active</span>' : `<button class="btn btn-purple btn-sm" onclick="switchWorkspace('${w.id}')">Switch</button>`}
      <button class="btn btn-secondary btn-sm" onclick="renameWorkspacePrompt('${w.id}', '${w.name.replace(/'/g, "\\'")}')">✏ Rename</button>
      ${w.builtin ? '' : `<button class="btn btn-danger btn-sm" onclick="removeWorkspacePrompt('${w.id}', '${w.name.replace(/'/g, "\\'")}')">🗑</button>`}
    </div>
  `).join('');
}

async function createNewWorkspace() {
  const inp = document.getElementById('ws-new-name');
  const name = (inp?.value || '').trim();
  if (!name) return alert('Enter a workspace name first!');
  const r = await fetch('/api/workspaces/create', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.detail || 'Create failed');
  if (inp) inp.value = '';
  renderWorkspaceList(d.state);
  await refreshWorkspaceHeader();
  if (typeof loadAssets === 'function') await loadAssets();
  if (typeof window.initEngineStudio === 'function') window.initEngineStudio();
}

async function switchWorkspace(wid) {
  const r = await fetch('/api/workspaces/select', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: wid }),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.detail || 'Switch failed');
  resetViewportToEmpty();
  renderWorkspaceList(d.state);
  await refreshWorkspaceHeader();
  if (typeof loadAssets === 'function') await loadAssets();
  if (typeof window.initEngineStudio === 'function') window.initEngineStudio();
}

async function renameWorkspacePrompt(wid, currentName) {
  const n = prompt('Rename workspace:', currentName);
  if (!n || n.trim() === currentName) return;
  const r = await fetch('/api/workspaces/rename', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: wid, new_name: n.trim() }),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.detail || 'Rename failed');
  renderWorkspaceList(d.state);
  await refreshWorkspaceHeader();
}

async function removeWorkspacePrompt(wid, name) {
  if (!confirm(`Remove workspace "${name}" from the list? (Your files in workspaces/${wid}/ will be kept safe on disk unless you delete them manually.)`)) return;
  const r = await fetch('/api/workspaces/remove', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workspace_id: wid, delete_files: false }),
  });
  const d = await r.json();
  if (!r.ok) return alert(d.detail || 'Remove failed');
  renderWorkspaceList(d.state);
  await refreshWorkspaceHeader();
  if (typeof loadAssets === 'function') await loadAssets();
}

(function restoreSeedLock() {
  try {
    const chk = document.getElementById('lock-seed-chk');
    if (chk && localStorage.getItem('codeforge_lock_seed') === '1') {
      chk.checked = true;
      const hint = document.getElementById('seed-lock-hint');
      if (hint) hint.textContent = '🔒 Locked: tweaks, refine & variants reuse this base seed.';
    }
  } catch (_) {}
})();
refreshWorkspaceHeader();
