// Design tab: design documents (templates the AI can fill), genre sheet, Copilot persona and review gate,
// workflows, one-shot playtest, asset validation and provenance, release checklists and the itch.io zip.
(function () {
  let kitState = null;
  let kitDoc = '';

  async function kitApi(path, body) {
    const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const r = await fetch(path, opt);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status));
    return j;
  }
  const $ = id => document.getElementById(id);
  const toast = (m, k) => (typeof showToast === 'function' ? showToast(m, k) : console.log(m));
  const escH = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  function setOut(html) { $('kit-out').innerHTML = html; }

  async function kitRefresh() {
    try {
      kitState = await kitApi('/api/kit/overview');
    } catch (e) { setOut('Could not load the studio kit: ' + escH(e.message)); return; }
    const s = kitState.settings;
    const gs = $('kit-genre');
    gs.innerHTML = '<option value="auto">Genre: auto-detect</option>' + kitState.genres.map(g => `<option value="${g}">${g}</option>`).join('');
    gs.value = s.genre || 'auto';
    const ps = $('kit-persona');
    ps.innerHTML = '<option value="auto">Persona: auto (by topic)</option>' + kitState.personas.map(p => `<option value="${p}">${p}</option>`).join('');
    ps.value = s.persona || 'auto';
    $('kit-gate').checked = s.review_gate !== false;
    const saved = new Set(kitState.docs.map(d => d.name));
    const t = kitState.templates;
    const group = (label, names) => names.length ? `<optgroup label="${label}">` + names.map(n => `<option value="${n}">${saved.has(n) ? '✓ ' : ''}${n}</option>`).join('') + '</optgroup>' : '';
    const extra = kitState.docs.map(d => d.name).filter(n => !Object.values(t).flat().includes(n));
    const ds = $('kit-doc-select');
    const keep = ds.value;
    ds.innerHTML = group('Design', t.design) + group('QA and playtest', t.qa) + group('Release', t.release) + group('Other', t.other.concat(extra));
    if (keep) ds.value = keep;
    $('kit-wf-select').innerHTML = kitState.workflows.map(w => `<option value="${w.name}">${escH(w.name)}</option>`).join('');
    $('kit-dir').textContent = kitState.design_dir;
    if (!kitDoc) kitLoadDoc();
  }

  async function kitSaveSettings() {
    try {
      await kitApi('/api/kit/settings', { genre: $('kit-genre').value, persona: $('kit-persona').value, review_gate: $('kit-gate').checked });
      toast('Copilot settings saved for this workspace', 'success');
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitLoadDoc() {
    const name = $('kit-doc-select').value;
    if (!name) return;
    try {
      const d = await kitApi('/api/kit/doc/' + encodeURIComponent(name));
      kitDoc = name;
      $('kit-doc-editor').value = d.content;
      $('kit-doc-state').textContent = d.exists ? 'saved' : 'template (not saved yet)';
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitSaveDoc() {
    try {
      const r = await kitApi('/api/kit/doc', { name: $('kit-doc-select').value, content: $('kit-doc-editor').value });
      $('kit-doc-state').textContent = 'saved';
      toast('Saved ' + r.name + '.md', 'success');
      kitRefresh();
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitAiFill() {
    const name = $('kit-doc-select').value;
    const brief = $('kit-brief').value;
    const btn = $('kit-fill-btn');
    btn.disabled = true; btn.textContent = '⏳ AI writing...';
    try {
      await kitApi('/api/kit/doc/ai-fill', { name, brief });
      await kitLoadDoc();
      toast('The AI filled ' + name, 'success');
      kitRefresh();
    } catch (e) { toast(e.message, 'error'); }
    btn.disabled = false; btn.textContent = '✨ AI Fill';
  }

  async function kitShowGenre() {
    const g = $('kit-genre').value;
    if (g === 'auto') { toast('Pick a genre to view its sheet', 'info'); return; }
    try { const r = await kitApi('/api/kit/genre/' + g); setOut('<pre>' + escH(r.content) + '</pre>'); } catch (e) { toast(e.message, 'error'); }
  }

  async function kitShowWorkflow() {
    try { const r = await kitApi('/api/kit/workflow/' + $('kit-wf-select').value); setOut('<pre>' + escH(r.content) + '</pre>'); } catch (e) { toast(e.message, 'error'); }
  }

  function checksHtml(res) {
    const rows = (res.checks || []).map(c => `<div>${c.ok ? '✅' : '❌'} ${escH(c.check)} <span style="color:var(--muted)">(${escH(c.detail)})</span></div>`).join('');
    const shots = (res.screenshots || (res.screenshot ? [res.screenshot] : [])).map(p => `<div style="font-size:11px;color:var(--muted)">${escH(p)}</div>`).join('');
    return `<b>${res.ok ? 'PASS' : 'NEEDS WORK'}</b>${res.scene ? ' — ' + escH(res.scene) : ''}${rows}${shots}`;
  }

  async function kitPlaytest() {
    setOut('⏳ Running the scene with scripted keys and taking screenshots (about 30 s)...');
    const presses = $('kit-keys').value.split(/[ ,]+/).filter(Boolean);
    try { setOut(checksHtml(await kitApi('/api/kit/playtest', { scene_name: $('eng-scene-select')?.value || '', presses }))); }
    catch (e) { setOut('❌ ' + escH(e.message)); }
  }

  async function kitPlaytestWeb() {
    const dir = $('kit-export').value.trim();
    if (!dir) { toast('Type the web export folder name (exports\\<name>_web) first', 'info'); return; }
    setOut('⏳ Opening the web export in a headless browser...');
    try { setOut(checksHtml(await kitApi('/api/kit/playtest-web', { export_dir: dir }))); } catch (e) { setOut('❌ ' + escH(e.message)); }
  }

  async function kitValidate() {
    setOut('⏳ Checking every asset file in this workspace...');
    try {
      const r = await kitApi('/api/kit/validate-assets', {});
      const rows = r.issues.map(i => `<div>${i.level === 'error' ? '❌' : i.level === 'warning' ? '⚠️' : 'ℹ️'} <b>${escH(i.file)}</b>: ${escH(i.issue)}</div>`).join('');
      setOut(`<b>${r.ok ? 'No errors' : r.errors + ' error(s)'}</b>, ${r.warnings} warning(s), ${r.checked} files checked.${rows}`);
    } catch (e) { setOut('❌ ' + escH(e.message)); }
  }

  async function kitProvenance() {
    try {
      const r = await kitApi('/api/kit/provenance');
      const rows = Object.entries(r.assets || {}).map(([k, v]) => `<div><b>${escH(k)}</b>: ${escH(v.source)}${v.license ? ', licence ' + escH(v.license) : ''}${v.author ? ', by ' + escH(v.author) : ''}${v.origin ? ' — ' + escH(v.origin) : ''}</div>`).join('');
      setOut('<b>Asset provenance</b> (design/provenance.json)' + (rows || '<div>No entries yet. Generated assets are known by their recipe.json.</div>'));
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitAddProvenance() {
    const key = $('kit-prov-key').value.trim();
    if (!key) { toast('Type the asset id or file name', 'info'); return; }
    try {
      await kitApi('/api/kit/provenance', { key, source: $('kit-prov-source').value, license: $('kit-prov-license').value, author: $('kit-prov-author').value, origin: $('kit-prov-origin').value });
      toast('Provenance recorded for ' + key, 'success');
      kitProvenance();
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitChecklist() {
    try {
      const r = await kitApi('/api/kit/release-checklist/' + $('kit-target').value);
      setOut('<pre>' + escH(r.content) + '</pre>');
    } catch (e) { toast(e.message, 'error'); }
  }

  async function kitItchZip() {
    const dir = $('kit-export').value.trim();
    if (!dir) { toast('Type the web export folder name (exports\\<name>_web) first', 'info'); return; }
    try {
      const r = await kitApi('/api/kit/itch-zip', { export_dir: dir });
      setOut(`<b>${r.ok ? '✅ Ready for itch.io' : '⚠️ Zipped, but fix these first'}</b><div>${escH(r.zip)} — ${r.files} files, ${r.total_mb} MB</div>` +
        r.problems.map(p => `<div>⚠️ ${escH(p)}</div>`).join(''));
    } catch (e) { setOut('❌ ' + escH(e.message)); }
  }

  Object.assign(window, { kitRefresh, kitSaveSettings, kitLoadDoc, kitSaveDoc, kitAiFill, kitShowGenre, kitShowWorkflow,
    kitPlaytest, kitPlaytestWeb, kitValidate, kitProvenance, kitAddProvenance, kitChecklist, kitItchZip });
})();
