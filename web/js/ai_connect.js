// CodeForge: connect any local AI (scan, presets, model list, test) and the first-run setup wizard.
// Loaded after app.js; replaces its applyProviderPreset / saveAISettings with the versions below.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let settings = null;

  async function getJSON(url, opts) {
    const r = await fetch(url, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    return d;
  }
  const postJSON = (url, body) => getJSON(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

  // ---------- AI Settings modal ----------
  function fillPresetSelect(sel, providers, active) {
    sel.innerHTML = '';
    const auto = document.createElement('option');
    auto.value = 'auto'; auto.textContent = 'Choose a server type...';
    sel.appendChild(auto);
    for (const [k, p] of Object.entries(providers || {})) {
      const o = document.createElement('option');
      o.value = k; o.textContent = `${p.name}  (${(p.url || '').replace(/^https?:\/\//, '')})`;
      sel.appendChild(o);
    }
    sel.value = providers && providers[active] ? active : 'auto';
  }

  function setModelOptions(listEl, models) {
    listEl.innerHTML = '';
    for (const m of models || []) { const o = document.createElement('option'); o.value = m; listEl.appendChild(o); }
  }

  window.fillAISettingsForm = function (data) {
    settings = data || settings || {};
    if (!$('ai-prov-sel')) return;
    fillPresetSelect($('ai-prov-sel'), settings.providers, settings.active_provider);
    $('ai-url-in').value = settings.url || '';
    $('ai-model-in').value = settings.model || 'auto';
    $('ai-key-in').value = settings.api_key || '';
    $('ai-launcher-in').value = settings.launcher || '';
    if ($('ai-online-ref-in')) $('ai-online-ref-in').checked = settings.online_references !== false;
    if ($('ai-autocompact-in')) $('ai-autocompact-in').checked = settings.auto_compact !== false;
    if ($('ai-context-in')) $('ai-context-in').value = String(settings.context_size || 0);
    if ($('ai-lowvram-in')) $('ai-lowvram-in').checked = settings.low_vram_mode === true;
    if ($('ai-unload-webhook-in')) $('ai-unload-webhook-in').value = settings.unload_webhook || '';
    if ($('ai-unload-command-in')) $('ai-unload-command-in').value = settings.unload_command || '';
    showHint();
  };

  function showHint() {
    const k = $('ai-prov-sel').value;
    const p = settings && settings.providers && settings.providers[k];
    $('ai-prov-hint').textContent = p && p.hint ? p.hint : '';
  }

  window.applyProviderPreset = function () {
    const k = $('ai-prov-sel').value;
    const p = settings && settings.providers && settings.providers[k];
    if (p) { $('ai-url-in').value = p.url; $('ai-model-in').value = p.model || 'auto'; }
    showHint();
    refreshModels(true);
  };

  async function refreshModels(quiet) {
    const url = $('ai-url-in').value.trim();
    if (!url) return [];
    try {
      const d = await getJSON(`/api/ai/models?url=${encodeURIComponent(url)}&api_key=${encodeURIComponent($('ai-key-in').value.trim())}`);
      setModelOptions($('ai-model-list'), ['auto', ...d.models]);
      if (!quiet) setStatus(d.models.length ? `${d.models.length} model(s) found: ${d.models.slice(0, 4).join(', ')}${d.models.length > 4 ? ' ...' : ''}` : 'The server answered but listed no models (it may still be loading).', d.models.length ? 'ok' : 'warn');
      return d.models;
    } catch (e) {
      if (!quiet) setStatus('Could not list models: ' + e.message, 'err');
      return [];
    }
  }
  window.aiRefreshModels = () => refreshModels(false);

  function setStatus(msg, kind, el) {
    el = el || $('ai-test-status');
    if (!el) return;
    el.style.display = msg ? 'block' : 'none';
    el.style.borderColor = kind === 'ok' ? '#16a34a' : kind === 'err' ? '#dc2626' : kind === 'warn' ? '#d97706' : '#1e293b';
    el.innerHTML = msg;
  }

  function renderScan(listEl, servers, onPick) {
    listEl.innerHTML = '';
    if (!servers.length) {
      listEl.innerHTML = `<div class="aic-empty">No AI server is running on this PC right now.<br>
        Start one (for example <b>Ollama</b>, <b>LM Studio</b> with its server switched on, or <b>llama-server</b>) and press Scan again,
        or type its address below.</div>`;
      return;
    }
    for (const s of servers) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'aic-server';
      b.innerHTML = `<b>${esc(s.name)}</b> <span>${esc(s.url.replace(/^https?:\/\//, ''))}</span>
        <small>${s.loading ? 'model still loading...' : esc(s.models.slice(0, 3).join(', ')) + (s.models.length > 3 ? ` +${s.models.length - 3} more` : '')}</small>`;
      b.onclick = () => { listEl.querySelectorAll('.aic-server').forEach((x) => x.classList.remove('on')); b.classList.add('on'); onPick(s); };
      listEl.appendChild(b);
    }
  }

  async function scanInto(listEl, onPick) {
    listEl.innerHTML = '<div class="aic-empty">Scanning this PC for AI servers...</div>';
    try {
      const d = await getJSON('/api/ai/scan');
      renderScan(listEl, d.servers, onPick);
      return d.servers;
    } catch (e) {
      listEl.innerHTML = `<div class="aic-empty">Scan failed: ${esc(e.message)}</div>`;
      return [];
    }
  }

  function pickIntoForm(s) {
    if (settings && settings.providers && settings.providers[s.provider]) $('ai-prov-sel').value = s.provider;
    $('ai-url-in').value = s.url;
    setModelOptions($('ai-model-list'), ['auto', ...s.models]);
    const cur = $('ai-model-in').value.trim();
    if (!cur || cur === 'auto' || (s.models.length && !s.models.includes(cur))) $('ai-model-in').value = s.models[0] || 'auto';
    showHint();
    setStatus(`Selected ${esc(s.name)} at ${esc(s.url)}. Press <b>Test</b> to check it answers, then <b>Save</b>.`, 'ok');
  }

  window.aiScan = () => scanInto($('ai-scan-list'), pickIntoForm);

  function formValues() {
    return {
      active_provider: $('ai-prov-sel').value || 'custom',
      url: $('ai-url-in').value.trim(),
      model: $('ai-model-in').value.trim() || 'auto',
      api_key: $('ai-key-in').value.trim(),
      launcher: $('ai-launcher-in').value.trim(),
      online_references: $('ai-online-ref-in') ? $('ai-online-ref-in').checked : true,
      auto_compact: $('ai-autocompact-in') ? $('ai-autocompact-in').checked : true,
      context_size: $('ai-context-in') ? parseInt($('ai-context-in').value, 10) || 0 : 0,
      low_vram_mode: $('ai-lowvram-in') ? $('ai-lowvram-in').checked : false,
      unload_webhook: $('ai-unload-webhook-in') ? $('ai-unload-webhook-in').value.trim() : '',
      unload_command: $('ai-unload-command-in') ? $('ai-unload-command-in').value.trim() : '',
    };
  }

  async function runTest(vals, statusEl) {
    setStatus('Sending a test message to the AI... (the first reply can take a while while the model loads)', '', statusEl);
    try {
      const d = await postJSON('/api/ai/test', { url: vals.url, model: vals.model, api_key: vals.api_key });
      if (d.ok) setStatus(`✔ Connected. <b>${esc(d.model)}</b> replied "${esc(d.reply)}" in ${d.seconds}s.`, 'ok', statusEl);
      else setStatus(`✖ ${esc(d.error || 'No reply.')}`, 'err', statusEl);
      return d;
    } catch (e) {
      setStatus('✖ ' + esc(e.message), 'err', statusEl);
      return { ok: false };
    }
  }
  window.aiTest = () => runTest(formValues());

  window.saveAISettings = async function () {
    const vals = formValues();
    if (!vals.url) { setStatus('Type the server address or press Scan first.', 'warn'); return; }
    try {
      settings = await postJSON('/api/ai/settings', { ...vals, setup_done: true });
      showToast('AI settings saved.');
      closeModal('ai-modal');
      if (typeof checkAI === 'function') checkAI();
    } catch (e) {
      setStatus('Could not save: ' + esc(e.message), 'err');
    }
  };

  // ---------- First-run setup wizard ----------
  let wiz = { step: 0, server: null, model: 'auto', tested: false };
  const STEPS = 4;

  function wizShow(step) {
    wiz.step = step;
    for (let i = 0; i < STEPS; i++) { const p = $(`wiz-step-${i}`); if (p) p.style.display = i === step ? 'block' : 'none'; }
    $('wiz-dots').innerHTML = Array.from({ length: STEPS }, (_, i) => `<span class="${i === step ? 'on' : i < step ? 'done' : ''}"></span>`).join('');
    $('wiz-back').style.visibility = step > 0 && step < STEPS - 1 ? 'visible' : 'hidden';
    $('wiz-next').textContent = step === STEPS - 1 ? 'Start creating' : step === 1 && !wiz.server ? 'Skip for now' : 'Next';
    if (step === 1 && !$('wiz-scan-list').dataset.scanned) wizScan();
    if (step === 2) wizBlender();
    if (step === 3) wizSummary();
  }

  async function wizScan() {
    $('wiz-scan-list').dataset.scanned = '1';
    const servers = await scanInto($('wiz-scan-list'), wizPick);
    if (servers.length === 1) { $('wiz-scan-list').querySelector('.aic-server').click(); }
  }
  window.wizScan = wizScan;

  function wizPick(s) {
    wiz.server = s; wiz.tested = false;
    const sel = $('wiz-model');
    sel.innerHTML = '';
    for (const m of (s.models.length ? s.models : ['auto'])) { const o = document.createElement('option'); o.value = m; o.textContent = m; sel.appendChild(o); }
    wiz.model = sel.value;
    $('wiz-model-row').style.display = 'flex';
    $('wiz-next').textContent = 'Next';
    setStatus('', '', $('wiz-test-status'));
  }

  window.wizManual = function () {
    const url = $('wiz-manual-url').value.trim();
    if (!url) return;
    getJSON(`/api/ai/models?url=${encodeURIComponent(url)}`).then((d) => {
      wizPick({ url, provider: 'custom', name: 'Custom server', models: d.models, loading: !d.models.length });
      setStatus(d.models.length ? `Found ${d.models.length} model(s) at ${esc(url)}.` : `Nothing answered at ${esc(url)} yet. You can still save it and start the server later.`, d.models.length ? 'ok' : 'warn', $('wiz-test-status'));
    });
  };

  window.wizTest = async function () {
    if (!wiz.server) return;
    wiz.model = $('wiz-model').value;
    const d = await runTest({ url: wiz.server.url, model: wiz.model, api_key: '' }, $('wiz-test-status'));
    wiz.tested = !!d.ok;
  };

  async function wizBlender() {
    const el = $('wiz-blender');
    el.innerHTML = 'Checking for Blender...';
    try {
      const d = await getJSON('/api/health');
      const bl = d.blender || {};
      el.innerHTML = bl.available
        ? `<div class="aic-ok">✔ Blender found at <code>${esc(bl.path)}</code>. High-detail 3D models, baking and rigging are available.</div>`
        : `<div class="aic-warn">Blender was not found. CodeForge still makes 3D models with its built-in mesh builder.
           For the high-detail Blender pipeline, install the free Blender from blender.org, then restart CodeForge
           (or set the <code>CODEFORGE_BLENDER</code> environment variable to blender.exe).</div>`;
    } catch (e) { el.textContent = 'Could not check: ' + e.message; }
  }

  function wizSummary() {
    const s = wiz.server;
    $('wiz-summary').innerHTML = s
      ? `<div class="aic-ok">AI: <b>${esc(s.name)}</b> at ${esc(s.url)}, model <b>${esc(wiz.model)}</b>${wiz.tested ? ' (tested)' : ''}.</div>`
      : `<div class="aic-warn">No AI connected. The built-in procedural generators work without one; connect an AI later with <b>⚙ AI Model</b> in the top bar.</div>`;
  }

  async function wizFinish() {
    const body = { setup_done: true };
    if (wiz.server) Object.assign(body, { url: wiz.server.url, model: wiz.model || 'auto', active_provider: wiz.server.provider || 'custom' });
    try { settings = await postJSON('/api/ai/settings', body); } catch (e) { showToast('Could not save setup: ' + e.message, 'error'); return; }
    closeModal('setup-wizard');
    if (typeof checkAI === 'function') checkAI();
    if (typeof startTour === 'function' && $('wiz-tour').checked) setTimeout(startTour, 300);
  }

  window.wizNext = function () {
    if (wiz.step === 1 && wiz.server) wiz.model = $('wiz-model').value;
    if (wiz.step < STEPS - 1) wizShow(wiz.step + 1); else wizFinish();
  };
  window.wizBack = () => wizShow(Math.max(0, wiz.step - 1));
  window.openSetupWizard = function () {
    wiz = { step: 0, server: null, model: 'auto', tested: false };
    delete $('wiz-scan-list').dataset.scanned;
    $('wiz-model-row').style.display = 'none';
    openModal('setup-wizard');
    wizShow(0);
  };

  // Open the AI modal with fresh values and a scan; show the wizard on first run.
  const origOpen = window.openModal;
  window.openModal = function (id) {
    origOpen(id);
    if (id === 'ai-modal') {
      setStatus('', '');
      getJSON('/api/ai/settings').then((d) => { window.fillAISettingsForm(d); refreshModels(true); }).catch(() => {});
      if (!$('ai-scan-list').dataset.scanned) { $('ai-scan-list').dataset.scanned = '1'; window.aiScan(); }
    }
  };

  getJSON('/api/ai/settings').then((d) => {
    settings = d;
    window.fillAISettingsForm(d);
    if (!d.setup_done && !/[?&]nowizard\b/.test(location.search)) window.openSetupWizard();
  }).catch(() => {});
})();
