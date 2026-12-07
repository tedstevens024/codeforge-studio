/**
 * CodeForge Studio Pro — Advanced Edit Mode (Phase 1: GIMP/Paint 2D Studio + Phase 2: Blender-Lite 3D Part Studio)
 * Includes "Start From Scratch" (Blank 2D / Blank 3D / Blank Tileset) AND live "✨ AI Help / Refine" at any point!
 */
(function () {
  const PALETTES = {
    ps2: ['#1c1f24', '#3b424c', '#6e7680', '#9da4ad', '#5a4634', '#7a3028', '#3c4d3a', '#b89448', '#22c55e', '#ef4444'],
    retro: ['#0f0f1b', '#565a75', '#c6b7be', '#fafbf6', '#c0392b', '#e67e22', '#f1c40f', '#2ecc71', '#3498db', '#9b59b6'],
  };

  let modalEl = null;
  let mode = '2d'; // '2d' | '3d'
  let editAsset = null;

  // --- 2D Paint State ---
  let cW = 256, cH = 256, zoom = 2;
  let layers = []; // [{name, canvas, visible, locked, opacity, blend}]
  let activeLayerIdx = 0;
  let tool = 'brush'; // brush, pencil, airbrush, ink, eraser, fill, gradient, line, rect, ellipse, text, smudge, eyedropper, select
  let colorHex = '#38bdf8';
  let alphaVal = 1.0;
  let brushSize = 6;
  let brushHardness = 0.8;
  let fillTol = 28;
  let shapeFill = true;
  let symX = false, symY = false, showGrid = false, tileWrap = false;
  let undo2D = [], redo2D = [];
  let isDrawing = false, startPt = null, lastPt = null;
  let selRect = null, clipboardImg = null;
  let selMask = null;          // Uint8Array(cW*cH) for lasso / magic-wand selections (null = rectangle or none)
  let polyPts = [], lassoPts = [];
  let cloneSrc = null, cloneOff = null;
  let floatSel = null;          // {canvas, x, y, ox, oy} while moving pixels
  let panStart = null;
  let recentColors = ['#38bdf8', '#22c55e', '#ef4444', '#f59e0b', '#ffffff', '#111827'];

  // --- 3D Part State ---
  let parts3D = [];
  let selPartIdx = 0;

  function ensureModal() {
    if (modalEl) return modalEl;
    const el = document.createElement('div');
    el.id = 'adv-edit-overlay';
    el.style.cssText = 'position:fixed;inset:0;background:rgba(6,9,15,0.92);z-index:260;display:none;flex-direction:column;padding:12px;gap:8px;backdrop-filter:blur(6px);';
    el.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;background:var(--panel);border:1px solid var(--border-strong);border-radius:10px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong style="font-size:14px;color:var(--accent);">🎨 Advanced Edit Studio</strong>
          <span id="ae-asset-badge" style="font-size:11.5px;padding:3px 8px;border-radius:6px;background:var(--panel2);color:var(--text);"></span>
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.createBlank('2d')">+ Blank 2D</button>
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.createBlank('3d')">+ Blank 3D</button>
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.createBlank('tileset')">+ Blank Tileset</button>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex:1;min-width:260px;max-width:560px;">
          <input id="ae-ai-input" type="text" placeholder="Stuck on a part? Ask AI to refine/add it... e.g. 'add shading & outline' or 'add tactical scope'" style="flex:1;min-width:140px;" />
          <button class="btn btn-purple btn-sm" id="ae-ai-btn" onclick="window.AdvEdit.askAIRefine()">✨ AI Refine</button>
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.undo()" title="Ctrl+Z">↶ Undo</button>
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.redo()" title="Ctrl+Y">↷ Redo</button>
          <button class="btn btn-green btn-sm" id="ae-save-btn" onclick="window.AdvEdit.save(false)">💾 Save</button>
          <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.save(true)">💾 Save As New</button>
          <button class="btn btn-danger btn-sm" onclick="window.AdvEdit.close()">✕ Close</button>
        </div>
      </div>
      <div id="ae-body-2d" style="display:none;flex:1;min-height:0;grid-template-columns:178px 1fr 250px;gap:10px;">
        <!-- Left 2D Tool Palette -->
        <div style="background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:8px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;">
          <div class="section-title" style="margin:0;">Tools</div>
          <div id="ae-tool-grid" style="display:grid;grid-template-columns:1fr 1fr;gap:4px;"></div>
          <div class="section-title" style="margin:6px 0 0;">Brush &amp; Fill</div>
          <label style="font-size:11px;color:var(--muted);">Size: <span id="ae-sz-lbl">6px</span><input id="ae-sz" type="range" min="1" max="64" value="6" style="width:100%;" oninput="window.AdvEdit.setBrushSize(this.value)" /></label>
          <label style="font-size:11px;color:var(--muted);">Opacity: <span id="ae-op-lbl">100%</span><input id="ae-op" type="range" min="0.05" max="1" step="0.05" value="1" style="width:100%;" oninput="window.AdvEdit.setAlpha(this.value)" /></label>
          <label style="font-size:11px;color:var(--muted);">Fill Tol: <span id="ae-tol-lbl">28</span><input id="ae-tol" type="range" min="0" max="120" value="28" style="width:100%;" oninput="window.AdvEdit.setFillTol(this.value)" /></label>
          <label style="font-size:11px;color:var(--muted);"><input type="checkbox" id="ae-shape-fill" checked onchange="window.AdvEdit.setShapeFill(this.checked)" /> Filled Shapes</label>
          <div class="section-title" style="margin:6px 0 0;">Helpers</div>
          <label style="font-size:11px;color:var(--muted);"><input type="checkbox" onchange="window.AdvEdit.toggleOpt('symX',this.checked)" /> Mirror X</label>
          <label style="font-size:11px;color:var(--muted);"><input type="checkbox" onchange="window.AdvEdit.toggleOpt('symY',this.checked)" /> Mirror Y</label>
          <label style="font-size:11px;color:var(--muted);"><input type="checkbox" onchange="window.AdvEdit.toggleOpt('grid',this.checked)" /> Pixel Grid</label>
          <label style="font-size:11px;color:var(--muted);"><input type="checkbox" onchange="window.AdvEdit.toggleOpt('tile',this.checked)" /> 2×2 Tile Wrap</label>
          <div class="section-title" style="margin:6px 0 0;">Transform &amp; FX</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.flipLayer('h')">⇄ Flip H</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.flipLayer('v')">⇅ Flip V</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('outline')">⬛ Outline</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('pixelate')">🧱 Pixelate</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('bright')">☀ Bright+</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('posterize')">🎨 Poster</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.copySel()">📋 Copy</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.pasteSel()">📥 Paste</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.cutSel()">✂ Cut</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.cropToSel()">⛶ Crop</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.transformSel('scale')">⤢ Scale…</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.transformSel('rotate')">⟳ Rotate…</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.clearSel()" title="Esc">✕ Deselect</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.selectAll()">▣ Select All</button>
          </div>
          <div class="section-title" style="margin:6px 0 0;">Adjust &amp; Filters</div>
          <div style="font-size:10px;color:var(--muted);">Apply to the selection, or the whole layer when nothing is selected.</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('hue')">🌈 Hue…</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('saturate')">🎨 Sat+</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('desaturate')">◐ Sat−</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('contrast')">◑ Contrast+</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('darken')">🌙 Darker</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('grayscale')">⬜ Gray</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('invert')">🔁 Invert</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('replace')" title="Replace the colour under the last eyedropper pick with the current colour (uses Fill Tol)">🔀 Replace</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('blur_all')">💧 Blur</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('sharpen_all')">🔺 Sharpen</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('noise')">▒ Noise</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('shadow')">🌑 Shadow</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('glow')">✨ Glow</button>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.applyFilter('shade')" title="Cel shading: light top-left, shadow bottom-right">🔆 Cel Shade</button>
          </div>
        </div>
        <!-- Center 2D Canvas Viewport -->
        <div style="background:#080b12;border:1px solid var(--border);border-radius:10px;display:flex;flex-direction:column;min-width:0;min-height:0;overflow:hidden;">
          <div style="display:flex;align-items:center;gap:8px;padding:6px 10px;border-bottom:1px solid var(--border);font-size:11px;color:var(--muted);">
            <span id="ae-canvas-info">256×256</span>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.setZoom(-1)">−</button>
            <span id="ae-zoom-lbl">2×</span>
            <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.setZoom(1)">+</button>
            <span style="margin-left:auto;" title="B brush, P pencil, A airbrush, I ink, E eraser, G fill, K pick, M select, Q lasso, W wand, N polygon (Enter/double-click to finish), V move, H pan, C clone (Alt+click source), U blur, D dodge, J burn, Del delete selection, Esc deselect, Ctrl+C/X/V/A, +/- zoom, Ctrl+wheel zoom">Shortcuts: B Brush · E Eraser · G Fill · M/Q/W Select · V Move · H Pan · C Clone · hover for all</span>
          </div>
          <div id="ae-canvas-scroll" style="flex:1;overflow:auto;display:flex;align-items:center;justify-content:center;padding:16px;background-image:linear-gradient(45deg,#141a26 25%,transparent 25%),linear-gradient(-45deg,#141a26 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#141a26 75%),linear-gradient(-45deg,transparent 75%,#141a26 75%);background-size:16px 16px;background-position:0 0,0 8px,8px -8px,-8px 0;">
            <canvas id="ae-display-canvas" style="image-rendering:pixelated;border:1px solid rgba(56,189,248,0.5);cursor:crosshair;touch-action:none;box-shadow:0 12px 36px rgba(0,0,0,0.6);"></canvas>
          </div>
        </div>
        <!-- Right 2D Color + Layers Panel -->
        <div style="background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px;overflow-y:auto;display:flex;flex-direction:column;gap:8px;">
          <div class="section-title" style="margin:0;">Colors &amp; Palettes</div>
          <div style="display:flex;gap:6px;align-items:center;">
            <input id="ae-color-picker" type="color" value="#38bdf8" style="width:44px;height:34px;padding:0;border:none;background:none;cursor:pointer;" oninput="window.AdvEdit.setColor(this.value)" />
            <input id="ae-color-hex" type="text" value="#38bdf8" style="flex:1;font-family:monospace;" onchange="window.AdvEdit.setColor(this.value)" />
          </div>
          <div style="font-size:10.5px;color:var(--muted);">PS2 Gritty Palette:</div>
          <div id="ae-pal-ps2" style="display:flex;flex-wrap:wrap;gap:4px;"></div>
          <div style="font-size:10.5px;color:var(--muted);">Retro Pixel Palette:</div>
          <div id="ae-pal-retro" style="display:flex;flex-wrap:wrap;gap:4px;"></div>
          <div style="font-size:10.5px;color:var(--muted);">Recent:</div>
          <div id="ae-pal-recent" style="display:flex;flex-wrap:wrap;gap:4px;"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
            <span class="section-title" style="margin:0;">Layers</span>
            <div style="display:flex;gap:3px;">
              <button class="btn btn-purple btn-sm" onclick="window.AdvEdit.addLayer()">+ Layer</button>
              <button class="btn btn-warn btn-sm" onclick="window.AdvEdit.addMuzzleFlashLayer()" title="Add a Muzzle Flash FX layer that flashes automatically on firing frames">💥 FX</button>
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.dupLayer()">⧉</button>
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.mergeDown()" title="Merge Down">⤓</button>
              <button class="btn btn-danger btn-sm" onclick="window.AdvEdit.delLayer()">🗑</button>
            </div>
          </div>
          <div id="ae-layers-list" style="display:flex;flex-direction:column;gap:4px;"></div>
        </div>
      </div>

      <!-- 3D BLENDER-STYLE INTERACTIVE SCULPT, MODEL & SURFACE PAINT STUDIO -->
      <div id="ae-body-3d" style="display:none;flex:1;min-height:0;grid-template-columns:195px 1fr 245px;gap:10px;">
        <!-- Left Blender Mode & Sculpt/Paint/Primitive Toolbar -->
        <div style="background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:8px;overflow-y:auto;display:flex;flex-direction:column;gap:7px;">
          <div class="section-title" style="margin:0;">3D Mode</div>
          <div style="display:flex;flex-direction:column;gap:4px;">
            <button class="btn btn-purple btn-sm ae3-mode-btn" data-m="object" onclick="window.AdvEdit.set3DMode('object')">🎯 1. Object / Gizmo</button>
            <button class="btn btn-secondary btn-sm ae3-mode-btn" data-m="sculpt" onclick="window.AdvEdit.set3DMode('sculpt')">🗿 2. Sculpt Clay</button>
            <button class="btn btn-secondary btn-sm ae3-mode-btn" data-m="paint" onclick="window.AdvEdit.set3DMode('paint')">🎨 3. 3D Paint</button>
          </div>

          <!-- Object Mode Gizmo + Add Primitives -->
          <div id="ae3-panel-object" style="display:flex;flex-direction:column;gap:5px;">
            <div class="section-title" style="margin:4px 0 0;">Gizmo (G / R / S)</div>
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:3px;">
              <button class="btn btn-purple btn-sm ae3-giz-btn" data-g="translate" onclick="window.AdvEdit.set3DGizmo('translate')">✋ Move</button>
              <button class="btn btn-secondary btn-sm ae3-giz-btn" data-g="rotate" onclick="window.AdvEdit.set3DGizmo('rotate')">🔄 Rot</button>
              <button class="btn btn-secondary btn-sm ae3-giz-btn" data-g="scale" onclick="window.AdvEdit.set3DGizmo('scale')">⤢ Scale</button>
            </div>
            <label style="font-size:11px;color:var(--muted);"><input type="checkbox" onchange="window.Edit3DStudio && window.Edit3DStudio.setSnap(this.checked)" /> Grid Snap (0.05m / 15°)</label>
            <div class="section-title" style="margin:4px 0 0;">Game Base Meshes</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:3px;">
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.load3DBase('soldier')" title="Load welded PS2/PS3 tactical soldier base mesh">🧍 Soldier</button>
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.load3DBase('zombie')" title="Load PS2/PS3 undead zombie base mesh">🧟 Zombie</button>
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.load3DBase('pistol')" title="Load beveled PS2/PS3 tactical pistol base mesh">🔫 Pistol</button>
              <button class="btn btn-secondary btn-sm" onclick="window.AdvEdit.load3DBase('rifle')" title="Load PS2/PS3 assault rifle base mesh">🪖 Rifle</button>
            </div>
            <div class="section-title" style="margin:4px 0 0;">Add Shape</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('box')">+ Cube</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('sphere')">+ Sphere</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('capsule')">+ Capsule</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('cylinder')">+ Cyl</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('cone')">+ Cone</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addPrimitive('torus')">+ Torus</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.addLathePart()" title="Spin a profile into a round part (barrel, helmet, bottle, scope)">+ Lathe</button>
            </div>
            <div class="section-title" style="margin:4px 0 0;">Modify &amp; Mesh Edit</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
              <button class="btn btn-purple btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.subdivideSelected()" title="4x triangles so you can sculpt smooth organic detail">✨ Subdiv 4×</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.smoothSelected(0.35)" title="Smooth sharp boxy edges cleanly">〰 Smooth</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.extrudeSelected(0.09)" title="Extrude top faces upward with stitched walls">⬆ Extrude</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.bevelSelected()" title="Chamfer/bevel hard 90-degree edges">⬡ Bevel</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.carveBooleanSelected()" title="Carve recessed groove/pocket into part">🕳 Carve In</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.duplicateSelected()">⧉ Dup</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.arraySelected(parseInt(prompt('How many copies in the row?', '4') || '0', 10))" title="Repeat the part in a row (rails, vents, fence posts, teeth)">▦ Array</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.mirrorSelected('x')">🪞 Mir X</button>
              <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.groundModel()">⬇ Ground</button>
              <button class="btn btn-danger btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.deleteSelected()">🗑 Del</button>
              <button class="btn btn-green btn-sm" id="ae3-bake-pbr-btn" style="grid-column:span 2;" onclick="window.AdvEdit.bake3DPbr()" title="Consolidate materials & bake PS2/PS3 PBR textures (albedo + grain + normal + AO) into .glb">🎨 Bake PBR Atlas</button>
            </div>
          </div>

          <!-- Sculpt Mode Brushes -->
          <div id="ae3-panel-sculpt" style="display:none;flex-direction:column;gap:5px;">
            <div class="section-title" style="margin:4px 0 0;">Sculpt Brushes</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
              <button class="btn btn-purple btn-sm ae3-br-btn" data-b="clay" onclick="window.AdvEdit.set3DBrush('clay')">🧱 Clay</button>
              <button class="btn btn-secondary btn-sm ae3-br-btn" data-b="grab" onclick="window.AdvEdit.set3DBrush('grab')">✋ Grab</button>
              <button class="btn btn-secondary btn-sm ae3-br-btn" data-b="carve" onclick="window.AdvEdit.set3DBrush('carve')">🕳 Carve</button>
              <button class="btn btn-secondary btn-sm ae3-br-btn" data-b="smooth" onclick="window.AdvEdit.set3DBrush('smooth')">〰 Smooth</button>
              <button class="btn btn-secondary btn-sm ae3-br-btn" data-b="pinch" onclick="window.AdvEdit.set3DBrush('pinch')">🤏 Pinch</button>
              <button class="btn btn-secondary btn-sm ae3-br-btn" data-b="flatten" onclick="window.AdvEdit.set3DBrush('flatten')">📐 Flat</button>
            </div>
            <button class="btn btn-purple btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.subdivideSelected()" title="Add 4x more vertices for finer clay sculpting">✨ Subdivide 4× for Detail</button>
            <div style="font-size:10px;color:var(--muted);">Left-drag on model to sculpt · Hold Shift to Smooth · Right-drag to Orbit!</div>
          </div>

          <!-- 3D Surface Paint Controls -->
          <div id="ae3-panel-paint" style="display:none;flex-direction:column;gap:5px;">
            <div class="section-title" style="margin:4px 0 0;">3D Surface Paint</div>
            <div style="display:flex;gap:6px;align-items:center;">
              <input id="ae3-paint-col" type="color" value="#ef4444" style="width:42px;height:30px;padding:0;border:none;background:none;" oninput="window.Edit3DStudio && window.Edit3DStudio.setPaintColor(this.value)" />
              <span style="font-size:11px;color:var(--muted);">Paint directly on 3D mesh!</span>
            </div>
          </div>

          <!-- Shared Sculpt/Paint Brush Sliders -->
          <div id="ae3-brush-sliders" style="display:none;flex-direction:column;gap:5px;padding-top:5px;border-top:1px solid var(--border);">
            <label style="font-size:11px;color:var(--muted);">Radius: <span id="ae3-rad-lbl">0.16</span><input type="range" min="0.03" max="0.60" step="0.01" value="0.16" style="width:100%;" oninput="document.getElementById('ae3-rad-lbl').textContent=this.value;window.Edit3DStudio && window.Edit3DStudio.setBrushRadius(this.value)" /></label>
            <label style="font-size:11px;color:var(--muted);">Strength: <span id="ae3-str-lbl">0.35</span><input type="range" min="0.05" max="1.0" step="0.05" value="0.35" style="width:100%;" oninput="document.getElementById('ae3-str-lbl').textContent=this.value;window.Edit3DStudio && window.Edit3DStudio.setBrushStrength(this.value)" /></label>
            <label style="font-size:11px;color:var(--muted);"><input type="checkbox" checked onchange="window.Edit3DStudio && window.Edit3DStudio.setSymX(this.checked)" /> 🪞 Mirror X Symmetry</label>
          </div>
        </div>

        <!-- Center LIVE Interactive Three.js 3D Viewport -->
        <div style="background:#080b12;border:1px solid var(--border);border-radius:10px;display:flex;flex-direction:column;min-width:0;min-height:0;overflow:hidden;">
          <div style="display:flex;align-items:center;gap:6px;padding:6px 10px;border-bottom:1px solid var(--border);font-size:11px;color:var(--muted);flex-wrap:wrap;">
            <strong style="color:var(--text);">Live 3D Sculpt &amp; Model Viewport</strong>
            <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.setCamera('front')">Front</button>
            <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.setCamera('side')">Side</button>
            <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.setCamera('top')">Top</button>
            <button class="btn btn-secondary btn-sm" onclick="window.Edit3DStudio && window.Edit3DStudio.setCamera('34')">3/4</button>
            <label style="margin-left:auto;"><input type="checkbox" onchange="window.Edit3DStudio && window.Edit3DStudio.setWireframe(this.checked)" /> Wireframe</label>
          </div>
          <div id="ae-3d-canvas-mount" style="flex:1;min-height:360px;position:relative;"></div>
        </div>

        <!-- Right 3D Outliner + PBR Material Inspector -->
        <div style="background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px;overflow-y:auto;display:flex;flex-direction:column;gap:8px;">
          <div class="section-title" style="margin:0;">Parts Outliner</div>
          <div id="ae-3d-parts-list" style="display:flex;flex-direction:column;gap:4px;max-height:240px;overflow-y:auto;"></div>
          <div class="section-title" style="margin:4px 0 0;">Selected Part &amp; Material</div>
          <label style="font-size:11px;color:var(--muted);">Name: <input id="ae3-name" type="text" style="width:100%;" onchange="window.Edit3DStudio && window.Edit3DStudio.renameSelected(this.value)" /></label>
          <div style="display:flex;gap:6px;align-items:center;">
            <input id="ae3-color" type="color" value="#9ca3af" style="width:42px;height:30px;padding:0;border:none;background:none;" oninput="window.AdvEdit.apply3DMaterial()" />
            <label style="font-size:11px;flex:1;">Metal <input id="ae3-metal" type="range" min="0" max="1" step="0.05" value="0.2" style="width:100%;" oninput="window.AdvEdit.apply3DMaterial()" /></label>
          </div>
          <label style="font-size:11px;color:var(--muted);">Roughness <input id="ae3-rough" type="range" min="0.05" max="1" step="0.05" value="0.6" style="width:100%;" oninput="window.AdvEdit.apply3DMaterial()" /></label>
          <label style="font-size:11px;color:var(--muted);"><input id="ae3-emissive" type="checkbox" onchange="window.AdvEdit.apply3DMaterial()" /> Glowing Emissive</label>
          <label style="font-size:11px;color:var(--muted);">🔒 Rigid Bone Lock (No Bending):
            <select id="ae3-bone-bind" style="width:100%;margin-top:2px;" onchange="window.Edit3DStudio && window.Edit3DStudio.setBoneBind(this.value)">
              <option value="">Auto (Smart Skinning)</option>
              <option value="hand_r">hand_r (Held Weapon)</option>
              <option value="hand_l">hand_l (Off-Hand)</option>
              <option value="head">head (Helmet / Visor)</option>
              <option value="spine">spine (Armor / Pack)</option>
              <option value="slide_bolt">slide_bolt (Gun Slide)</option>
              <option value="mag">mag (Magazine)</option>
              <option value="trigger">trigger (Trigger)</option>
              <option value="barrel">barrel (Barrel / Muzzle)</option>
              <option value="root">root (Rigid Frame)</option>
            </select>
          </label>
          <div style="font-size:10.5px;color:var(--muted);margin-top:auto;padding-top:8px;border-top:1px solid var(--border);">
            Click <b>💾 Save</b> in the top bar anytime to bake your sculpted &amp; painted 3D model into <code>.glb</code> and auto re-skin animations!
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(el);
    modalEl = el;
    build2DToolButtons();
    buildPalettes();
    wire2DCanvasEvents();
    return el;
  }

  function build2DToolButtons() {
    const tools = [
      ['brush', '🖌 Brush'], ['pencil', '✏ Pencil'], ['airbrush', '💨 Air'], ['ink', '🖋 Ink'],
      ['eraser', '🧽 Erase'], ['fill', '🪣 Fill'], ['gradient', '🌈 Grad'], ['smudge', '👆 Smudge'],
      ['line', '╱ Line'], ['rect', '▭ Rect'], ['ellipse', '◯ Oval'], ['text', 'T Text'],
      ['select', '⬚ Select'], ['eyedropper', '💉 Pick'],
      ['rgradient', '◉ Radial'], ['polygon', '⬠ Polygon'], ['lasso', '➰ Lasso'], ['wand', '🪄 Wand'],
      ['move', '✥ Move'], ['hand', '🖐 Pan'], ['clone', '🧬 Clone'], ['blur', '💧 Blur'],
      ['sharpen', '🔺 Sharpen'], ['dodge', '🌕 Dodge'], ['burn', '🌑 Burn'],
    ];
    const grid = document.getElementById('ae-tool-grid');
    grid.innerHTML = '';
    for (const [id, lbl] of tools) {
      const b = document.createElement('button');
      b.className = 'btn btn-secondary btn-sm ae-tool-btn';
      b.dataset.tool = id;
      b.textContent = lbl;
      b.onclick = () => selectTool(id);
      grid.appendChild(b);
    }
    selectTool('brush');
  }

  function selectTool(t) {
    tool = t;
    document.querySelectorAll('.ae-tool-btn').forEach(b => {
      const on = b.dataset.tool === t;
      b.classList.toggle('btn-purple', on);
      b.classList.toggle('btn-secondary', !on);
    });
  }

  function buildPalettes() {
    const renderRow = (id, cols) => {
      const box = document.getElementById(id);
      if (!box) return;
      box.innerHTML = '';
      for (const hex of cols) {
        const sw = document.createElement('button');
        sw.style.cssText = `width:20px;height:20px;border-radius:4px;border:1px solid rgba(255,255,255,0.25);background:${hex};cursor:pointer;padding:0;`;
        sw.title = hex;
        sw.onclick = () => window.AdvEdit.setColor(hex);
        box.appendChild(sw);
      }
    };
    renderRow('ae-pal-ps2', PALETTES.ps2);
    renderRow('ae-pal-retro', PALETTES.retro);
    renderRow('ae-pal-recent', recentColors);
  }

  function makeLayerCanvas(w, h) {
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    return c;
  }

  function push2DUndo() {
    const snap = layers.map(l => ({ name: l.name, visible: l.visible, locked: l.locked, opacity: l.opacity, blend: l.blend, data: l.canvas.toDataURL('image/png') }));
    undo2D.push({ activeLayerIdx, snap });
    if (undo2D.length > 35) undo2D.shift();
    redo2D = [];
  }

  function restore2DSnap(entry) {
    Promise.all(entry.snap.map(s => new Promise(res => {
      const c = makeLayerCanvas(cW, cH);
      const im = new Image();
      im.onload = () => { c.getContext('2d').drawImage(im, 0, 0); res({ ...s, canvas: c }); };
      im.src = s.data;
    }))).then(restored => {
      layers = restored;
      activeLayerIdx = Math.min(entry.activeLayerIdx, layers.length - 1);
      renderLayersUI();
      composite2D();
    });
  }

  function renderLayersUI() {
    const box = document.getElementById('ae-layers-list');
    if (!box) return;
    box.innerHTML = '';
    for (let i = layers.length - 1; i >= 0; i--) {
      const l = layers[i];
      const row = document.createElement('div');
      row.style.cssText = `display:flex;align-items:center;gap:4px;padding:5px 6px;border-radius:6px;background:${i === activeLayerIdx ? 'rgba(56,189,248,0.18)' : 'var(--panel2)'};border:1px solid ${i === activeLayerIdx ? 'var(--accent)' : 'var(--border)'};font-size:11px;cursor:pointer;`;
      row.onclick = () => { activeLayerIdx = i; renderLayersUI(); };
      const vis = document.createElement('button');
      vis.textContent = l.visible ? '👁' : '🚫';
      vis.style.cssText = 'background:none;border:none;cursor:pointer;padding:0 2px;';
      vis.onclick = e => { e.stopPropagation(); l.visible = !l.visible; renderLayersUI(); composite2D(); };
      const nm = document.createElement('span');
      nm.textContent = l.name;
      nm.style.cssText = 'flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
      const blendSel = document.createElement('select');
      blendSel.style.cssText = 'font-size:10px;padding:1px 3px;width:62px;';
      for (const bm of ['source-over', 'multiply', 'screen', 'overlay', 'lighten', 'darken']) {
        const o = document.createElement('option'); o.value = bm; o.textContent = bm === 'source-over' ? 'Normal' : bm;
        if (l.blend === bm) o.selected = true;
        blendSel.appendChild(o);
      }
      blendSel.onclick = e => e.stopPropagation();
      blendSel.onchange = e => { l.blend = e.target.value; composite2D(); };
      const roleSel = document.createElement('select');
      roleSel.style.cssText = 'font-size:9.5px;padding:1px 2px;width:62px;';
      roleSel.title = 'Rigid 2D Animation Role (keeps guns/slides from rubber-bending!)';
      for (const [rv, rl] of [['body', 'Body'], ['weapon', 'Weapon'], ['slide', 'Slide'], ['muzzle_flash', 'Flash FX'], ['head', 'Head']]) {
        const o = document.createElement('option'); o.value = rv; o.textContent = rl;
        if ((l.role || 'body') === rv) o.selected = true;
        roleSel.appendChild(o);
      }
      roleSel.onclick = e => e.stopPropagation();
      roleSel.onchange = e => { l.role = e.target.value; };
      row.append(vis, nm, roleSel, blendSel);
      box.appendChild(row);
    }
  }

  function composite2D() {
    const disp = document.getElementById('ae-display-canvas');
    if (!disp) return;
    const mult = tileWrap ? 2 : 1;
    disp.width = cW * mult;
    disp.height = cH * mult;
    disp.style.width = (cW * zoom * mult) + 'px';
    disp.style.height = (cH * zoom * mult) + 'px';
    const ctx = disp.getContext('2d');
    ctx.clearRect(0, 0, disp.width, disp.height);
    const flat = makeLayerCanvas(cW, cH);
    const fctx = flat.getContext('2d');
    for (const l of layers) {
      if (!l.visible) continue;
      fctx.save();
      fctx.globalAlpha = l.opacity;
      fctx.globalCompositeOperation = l.blend || 'source-over';
      fctx.drawImage(l.canvas, 0, 0);
      fctx.restore();
    }
    for (let ty = 0; ty < mult; ty++) {
      for (let tx = 0; tx < mult; tx++) {
        ctx.drawImage(flat, tx * cW, ty * cH);
      }
    }
    if (showGrid && zoom >= 2) {
      ctx.strokeStyle = 'rgba(255,255,255,0.12)';
      ctx.lineWidth = 0.5;
      for (let x = 0; x <= disp.width; x += 8) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, disp.height); ctx.stroke(); }
      for (let y = 0; y <= disp.height; y += 8) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(disp.width, y); ctx.stroke(); }
    }
    if (polyPts.length) {
      ctx.save(); ctx.strokeStyle = colorHex; ctx.setLineDash([3, 2]); ctx.beginPath();
      polyPts.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y))); ctx.stroke(); ctx.restore();
    }
    if (selMask) {
      const ov = ctx.createImageData(cW, cH);
      for (let i = 0; i < selMask.length; i++) if (selMask[i]) { const x = i % cW, y = (i / cW) | 0; const edge = !selMask[i - 1] || !selMask[i + 1] || !selMask[i - cW] || !selMask[i + cW]; if (edge) { ov.data[i * 4] = 56; ov.data[i * 4 + 1] = 189; ov.data[i * 4 + 2] = 248; ov.data[i * 4 + 3] = 255; } }
      const oc = makeLayerCanvas(cW, cH); oc.getContext('2d').putImageData(ov, 0, 0); ctx.drawImage(oc, 0, 0);
    } else if (selRect) {
      ctx.strokeStyle = '#38bdf8';
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(selRect.x, selRect.y, selRect.w, selRect.h);
      ctx.setLineDash([]);
    }
    return flat;
  }

  function hexToRgba(hex, a) {
    const h = hex.replace('#', '');
    const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255, Math.round(a * 255)];
  }

  function floodFill(ctx, sx, sy, fillRgba, tol) {
    const im = ctx.getImageData(0, 0, cW, cH);
    const d = im.data;
    const x0 = Math.floor(sx), y0 = Math.floor(sy);
    if (x0 < 0 || y0 < 0 || x0 >= cW || y0 >= cH) return;
    const baseIdx = (y0 * cW + x0) * 4;
    const tR = d[baseIdx], tG = d[baseIdx + 1], tB = d[baseIdx + 2], tA = d[baseIdx + 3];
    if (Math.abs(tR - fillRgba[0]) <= 2 && Math.abs(tG - fillRgba[1]) <= 2 && Math.abs(tB - fillRgba[2]) <= 2 && Math.abs(tA - fillRgba[3]) <= 2) return;
    const seen = new Uint8Array(cW * cH);
    const stack = [[x0, y0]];
    while (stack.length) {
      const [x, y] = stack.pop();
      if (x < 0 || y < 0 || x >= cW || y >= cH) continue;
      const p = y * cW + x;
      if (seen[p]) continue;
      const i = p * 4;
      if (Math.abs(d[i] - tR) <= tol && Math.abs(d[i + 1] - tG) <= tol && Math.abs(d[i + 2] - tB) <= tol && Math.abs(d[i + 3] - tA) <= tol) {
        seen[p] = 1;
        d[i] = fillRgba[0]; d[i + 1] = fillRgba[1]; d[i + 2] = fillRgba[2]; d[i + 3] = fillRgba[3];
        stack.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]);
      }
    }
    ctx.putImageData(im, 0, 0);
  }

  function strokePoint(ctx, p0, p1, pressure = 1.0) {
    const pts = [[p0, p1]];
    if (symX) pts.push([{ x: cW - p0.x, y: p0.y }, { x: cW - p1.x, y: p1.y }]);
    if (symY) pts.push([{ x: p0.x, y: cH - p0.y }, { x: p1.x, y: cH - p1.y }]);
    if (symX && symY) pts.push([{ x: cW - p0.x, y: cH - p0.y }, { x: cW - p1.x, y: cH - p1.y }]);

    const sz = tool === 'ink' ? Math.max(1, brushSize * (0.4 + 0.9 * (pressure || 0.7))) : brushSize;
    for (const [a, b] of pts) {
      ctx.save();
      if (tool === 'eraser') {
        ctx.globalCompositeOperation = 'destination-out';
        ctx.strokeStyle = 'rgba(0,0,0,1)';
        ctx.lineWidth = sz;
        ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      } else if (tool === 'airbrush') {
        ctx.fillStyle = colorHex;
        ctx.globalAlpha = alphaVal * 0.18;
        for (let k = 0; k < 14; k++) {
          const ang = Math.random() * Math.PI * 2, rad = Math.random() * sz;
          ctx.fillRect(b.x + Math.cos(ang) * rad, b.y + Math.sin(ang) * rad, 1.5, 1.5);
        }
      } else if (tool === 'smudge') {
        const r = Math.max(2, Math.floor(sz * 0.6));
        const px = Math.max(0, Math.min(cW - r, Math.floor(a.x - r / 2)));
        const py = Math.max(0, Math.min(cH - r, Math.floor(a.y - r / 2)));
        ctx.globalAlpha = 0.45;
        ctx.drawImage(ctx.canvas, px, py, r, r, b.x - r / 2, b.y - r / 2, r, r);
      } else if (['blur', 'sharpen', 'dodge', 'burn'].includes(tool)) {
        const steps = Math.max(1, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y) / Math.max(1, sz * 0.4)));
        for (let st = 1; st <= steps; st++) localPixelOp(ctx, a.x + (b.x - a.x) * st / steps, a.y + (b.y - a.y) * st / steps, Math.max(2, sz), tool);
      } else if (tool === 'clone') {
        if (cloneOff) {
          const r = Math.max(2, sz);
          ctx.save(); ctx.globalAlpha = alphaVal; ctx.beginPath(); ctx.arc(b.x, b.y, r, 0, Math.PI * 2); ctx.clip();
          ctx.drawImage(cloneSnap || ctx.canvas, cloneOff.x, cloneOff.y); ctx.restore();
        }
      } else if (tool === 'pencil') {
        ctx.fillStyle = colorHex;
        ctx.globalAlpha = alphaVal;
        const steps = Math.max(1, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y)));
        for (let s = 0; s <= steps; s++) {
          const x = Math.floor(a.x + ((b.x - a.x) * s) / steps - sz / 2);
          const y = Math.floor(a.y + ((b.y - a.y) * s) / steps - sz / 2);
          ctx.fillRect(x, y, Math.max(1, Math.round(sz)), Math.max(1, Math.round(sz)));
        }
      } else {
        ctx.strokeStyle = colorHex;
        ctx.globalAlpha = alphaVal;
        ctx.lineWidth = sz;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      ctx.restore();
    }
  }

  function canvasCoord(e) {
    const disp = document.getElementById('ae-display-canvas');
    const r = disp.getBoundingClientRect();
    const rawX = ((e.clientX - r.left) / r.width) * disp.width;
    const rawY = ((e.clientY - r.top) / r.height) * disp.height;
    if (tileWrap) {
      return { x: ((rawX % cW) + cW) % cW, y: ((rawY % cH) + cH) % cH };
    }
    return { x: Math.max(0, Math.min(cW - 1, rawX)), y: Math.max(0, Math.min(cH - 1, rawY)) };
  }

  function wire2DCanvasEvents() {
    const disp = document.getElementById('ae-display-canvas');
    disp.addEventListener('wheel', e => { if (mode === '2d' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); window.AdvEdit.setZoom(e.deltaY < 0 ? 1 : -1); } }, { passive: false });
    disp.addEventListener('pointerdown', e => {
      if (mode !== '2d' || !layers[activeLayerIdx] || layers[activeLayerIdx].locked) return;
      const pt = canvasCoord(e);
      if (tool === 'hand') { const sc = document.getElementById('ae-canvas-scroll'); panStart = { x: e.clientX, y: e.clientY, sl: sc.scrollLeft, st: sc.scrollTop }; isDrawing = true; return; }
      if (tool === 'wand') { wandSelect(pt.x, pt.y); composite2D(); return; }
      if (tool === 'polygon') {
        if (e.detail >= 2 && polyPts.length >= 3) { window.AdvEdit.finishPolygon(); return; }
        polyPts.push(pt); composite2D(); return;
      }
      if (tool === 'clone' && e.altKey) { cloneSrc = pt; cloneOff = null; showToast && showToast('Clone source set. Now paint where you want the copy.', 'info'); return; }
      if (tool === 'clone') {
        if (!cloneSrc) { showToast && showToast('Alt+click to set the clone source first.', 'warn'); return; }
        cloneOff = { x: cloneSrc.x - pt.x, y: cloneSrc.y - pt.y };
        cloneOff = { x: -cloneOff.x, y: -cloneOff.y };
        const snap = makeLayerCanvas(cW, cH); snap.getContext('2d').drawImage(layers[activeLayerIdx].canvas, 0, 0); cloneSnap = snap;
      }
      if (tool === 'move') {
        push2DUndo();
        floatSel = { canvas: liftSelection(), dx: 0, dy: 0 };
        isDrawing = true; startPt = pt; return;
      }
      if (tool === 'lasso') { lassoPts = [pt]; isDrawing = true; startPt = pt; return; }
      if (tool === 'eyedropper') {
        const flat = composite2D();
        const px = flat.getContext('2d').getImageData(Math.floor(pt.x), Math.floor(pt.y), 1, 1).data;
        lastPick = [px[0], px[1], px[2], px[3]];
        const hex = '#' + [px[0], px[1], px[2]].map(v => v.toString(16).padStart(2, '0')).join('');
        window.AdvEdit.setColor(hex);
        return;
      }
      if (tool === 'fill') {
        push2DUndo();
        floodFill(layers[activeLayerIdx].canvas.getContext('2d'), pt.x, pt.y, hexToRgba(colorHex, alphaVal), fillTol);
        composite2D();
        return;
      }
      if (tool === 'text') {
        const txt = prompt('Enter text to stamp on layer:', 'A');
        if (!txt) return;
        push2DUndo();
        const ctx = layers[activeLayerIdx].canvas.getContext('2d');
        ctx.save(); ctx.fillStyle = colorHex; ctx.globalAlpha = alphaVal;
        ctx.font = `bold ${Math.max(10, brushSize * 3)}px Segoe UI`;
        ctx.fillText(txt, pt.x, pt.y); ctx.restore();
        composite2D();
        return;
      }
      isDrawing = true;
      startPt = pt;
      lastPt = pt;
      if (tool !== 'select') push2DUndo();
      if (['brush', 'pencil', 'airbrush', 'ink', 'eraser', 'smudge', 'blur', 'sharpen', 'dodge', 'burn', 'clone'].includes(tool)) {
        strokePoint(layers[activeLayerIdx].canvas.getContext('2d'), pt, pt, e.pressure);
        composite2D();
      }
    });
    disp.addEventListener('pointermove', e => {
      if (!isDrawing || mode !== '2d') return;
      if (tool === 'hand' && panStart) { const sc = document.getElementById('ae-canvas-scroll'); sc.scrollLeft = panStart.sl - (e.clientX - panStart.x); sc.scrollTop = panStart.st - (e.clientY - panStart.y); return; }
      const pt = canvasCoord(e);
      if (tool === 'move' && floatSel) {
        floatSel.dx = Math.round(pt.x - startPt.x); floatSel.dy = Math.round(pt.y - startPt.y);
        composite2D(); disp.getContext('2d').drawImage(floatSel.canvas, floatSel.dx, floatSel.dy); return;
      }
      if (tool === 'lasso') {
        lassoPts.push(pt); composite2D();
        const g = disp.getContext('2d'); g.save(); g.strokeStyle = '#38bdf8'; g.setLineDash([4, 3]); g.beginPath();
        lassoPts.forEach((q, i) => (i ? g.lineTo(q.x, q.y) : g.moveTo(q.x, q.y))); g.stroke(); g.restore(); return;
      }
      if (['brush', 'pencil', 'airbrush', 'ink', 'eraser', 'smudge', 'blur', 'sharpen', 'dodge', 'burn', 'clone'].includes(tool)) {
        strokePoint(layers[activeLayerIdx].canvas.getContext('2d'), lastPt, pt, e.pressure);
        lastPt = pt;
        composite2D();
      } else if (tool === 'select') {
        selMask = null;
        selRect = { x: Math.floor(Math.min(startPt.x, pt.x)), y: Math.floor(Math.min(startPt.y, pt.y)), w: Math.ceil(Math.abs(pt.x - startPt.x)), h: Math.ceil(Math.abs(pt.y - startPt.y)) };
        composite2D();
      } else if (['line', 'rect', 'ellipse', 'gradient', 'rgradient'].includes(tool)) {
        // Live rubber-band preview while dragging!
        composite2D();
        const dctx = disp.getContext('2d');
        dctx.save();
        dctx.globalAlpha = Math.max(0.35, alphaVal);
        dctx.strokeStyle = colorHex; dctx.fillStyle = colorHex; dctx.lineWidth = Math.max(1, brushSize * 0.5);
        if (tool === 'line') {
          dctx.beginPath(); dctx.moveTo(startPt.x, startPt.y); dctx.lineTo(pt.x, pt.y); dctx.stroke();
        } else if (tool === 'rect') {
          const x = Math.min(startPt.x, pt.x), y = Math.min(startPt.y, pt.y), w = Math.abs(pt.x - startPt.x), h = Math.abs(pt.y - startPt.y);
          shapeFill ? dctx.fillRect(x, y, w, h) : dctx.strokeRect(x, y, w, h);
        } else if (tool === 'ellipse') {
          dctx.beginPath();
          dctx.ellipse((startPt.x + pt.x) / 2, (startPt.y + pt.y) / 2, Math.abs(pt.x - startPt.x) / 2, Math.abs(pt.y - startPt.y) / 2, 0, 0, Math.PI * 2);
          shapeFill ? dctx.fill() : dctx.stroke();
        } else if (tool === 'gradient' || tool === 'rgradient') {
          const gr = tool === 'gradient' ? dctx.createLinearGradient(startPt.x, startPt.y, pt.x, pt.y)
            : dctx.createRadialGradient(startPt.x, startPt.y, 0, startPt.x, startPt.y, Math.max(1, Math.hypot(pt.x - startPt.x, pt.y - startPt.y)));
          gr.addColorStop(0, colorHex); gr.addColorStop(1, 'rgba(0,0,0,0)');
          dctx.fillStyle = gr; dctx.fillRect(0, 0, cW, cH);
        }
        dctx.restore();
      }
    });
    window.addEventListener('pointerup', e => {
      if (!isDrawing || mode !== '2d') return;
      isDrawing = false;
      if (tool === 'hand') { panStart = null; return; }
      const pt = canvasCoord(e);
      const ctx = layers[activeLayerIdx].canvas.getContext('2d');
      if (tool === 'move' && floatSel) {
        ctx.drawImage(floatSel.canvas, floatSel.dx, floatSel.dy);
        if (selRect) selRect = { ...selRect, x: selRect.x + floatSel.dx, y: selRect.y + floatSel.dy };
        if (selMask) { const m = new Uint8Array(cW * cH); for (let y = 0; y < cH; y++) for (let x = 0; x < cW; x++) { if (!selMask[y * cW + x]) continue; const nx = x + floatSel.dx, ny = y + floatSel.dy; if (nx >= 0 && ny >= 0 && nx < cW && ny < cH) m[ny * cW + nx] = 1; } selMask = m; }
        floatSel = null; composite2D(); return;
      }
      if (tool === 'lasso') {
        if (lassoPts.length >= 3) { const r = maskFromPolygon(lassoPts); selMask = r.m; selRect = r.rect; }
        lassoPts = []; composite2D(); return;
      }
      if (tool === 'clone') { cloneSnap = null; }
      if (['line', 'rect', 'ellipse', 'gradient', 'rgradient'].includes(tool)) {
        ctx.save();
        ctx.globalAlpha = alphaVal;
        ctx.strokeStyle = colorHex; ctx.fillStyle = colorHex; ctx.lineWidth = Math.max(1, brushSize * 0.5);
        if (tool === 'line') {
          ctx.beginPath(); ctx.moveTo(startPt.x, startPt.y); ctx.lineTo(pt.x, pt.y); ctx.stroke();
        } else if (tool === 'rect') {
          const x = Math.min(startPt.x, pt.x), y = Math.min(startPt.y, pt.y), w = Math.abs(pt.x - startPt.x), h = Math.abs(pt.y - startPt.y);
          shapeFill ? ctx.fillRect(x, y, w, h) : ctx.strokeRect(x, y, w, h);
        } else if (tool === 'ellipse') {
          ctx.beginPath();
          ctx.ellipse((startPt.x + pt.x) / 2, (startPt.y + pt.y) / 2, Math.abs(pt.x - startPt.x) / 2, Math.abs(pt.y - startPt.y) / 2, 0, 0, Math.PI * 2);
          shapeFill ? ctx.fill() : ctx.stroke();
        } else if (tool === 'gradient' || tool === 'rgradient') {
          const gr = tool === 'gradient' ? ctx.createLinearGradient(startPt.x, startPt.y, pt.x, pt.y)
            : ctx.createRadialGradient(startPt.x, startPt.y, 0, startPt.x, startPt.y, Math.max(1, Math.hypot(pt.x - startPt.x, pt.y - startPt.y)));
          gr.addColorStop(0, colorHex); gr.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = gr;
          if (hasSel() && selRect) { ctx.beginPath(); ctx.rect(selRect.x, selRect.y, selRect.w, selRect.h); ctx.clip(); }
          ctx.fillRect(0, 0, cW, cH);
        }
        ctx.restore();
        composite2D();
      }
    });
    window.addEventListener('keydown', e => {
      if (!modalEl || modalEl.style.display === 'none') return;
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === 'z') { e.preventDefault(); window.AdvEdit.undo(); return; }
      if ((e.ctrlKey || e.metaKey) && k === 'y') { e.preventDefault(); window.AdvEdit.redo(); return; }
      if (mode === '2d' && e.key === 'Escape') { polyPts = []; window.AdvEdit.clearSel(); return; }
      if (mode === '2d' && e.key === 'Enter' && polyPts.length >= 3) { window.AdvEdit.finishPolygon(); return; }
      if (mode === '2d' && (e.key === 'Delete' || e.key === 'Backspace') && hasSel()) { e.preventDefault(); window.AdvEdit.deleteSel(); return; }
      if (mode === '2d' && (e.ctrlKey || e.metaKey) && k === 'c') { e.preventDefault(); window.AdvEdit.copySel(); return; }
      if (mode === '2d' && (e.ctrlKey || e.metaKey) && k === 'v') { e.preventDefault(); window.AdvEdit.pasteSel(); return; }
      if (mode === '2d' && (e.ctrlKey || e.metaKey) && k === 'x') { e.preventDefault(); window.AdvEdit.cutSel(); return; }
      if (mode === '2d' && (e.ctrlKey || e.metaKey) && k === 'a') { e.preventDefault(); window.AdvEdit.selectAll(); return; }
      if (mode === '2d' && (k === '+' || k === '=')) { window.AdvEdit.setZoom(1); return; }
      if (mode === '2d' && k === '-') { window.AdvEdit.setZoom(-1); return; }
      const map = { b: 'brush', p: 'pencil', a: 'airbrush', i: 'ink', e: 'eraser', g: 'fill', l: 'line', r: 'rect', o: 'ellipse', t: 'text', k: 'eyedropper', m: 'select',
                    v: 'move', h: 'hand', w: 'wand', q: 'lasso', n: 'polygon', c: 'clone', u: 'blur', d: 'dodge', j: 'burn' };
      if (mode === '2d' && map[k]) { selectTool(map[k]); return; }
      if (mode === '3d') {
        if (k === 'g') window.AdvEdit.set3DGizmo('translate');
        else if (k === 'r') window.AdvEdit.set3DGizmo('rotate');
        else if (k === 's') window.AdvEdit.set3DGizmo('scale');
        else if (k === '1') window.AdvEdit.set3DMode('object');
        else if (k === '2') window.AdvEdit.set3DMode('sculpt');
        else if (k === '3') window.AdvEdit.set3DMode('paint');
        else if (e.key === 'Delete' || e.key === 'Backspace') window.Edit3DStudio && window.Edit3DStudio.deleteSelected();
      }
    });
  }

  function render3DOutlinerFromStudio() {
    if (!window.Edit3DStudio) return;
    const list = document.getElementById('ae-3d-parts-list');
    if (!list) return;
    const pts = window.Edit3DStudio.getParts();
    list.innerHTML = '';
    for (const p of pts) {
      const row = document.createElement('div');
      row.style.cssText = `display:flex;align-items:center;gap:5px;padding:5px 7px;border-radius:7px;cursor:pointer;font-size:11px;background:${p.selected ? 'rgba(56,189,248,0.18)' : 'var(--panel2)'};border:1px solid ${p.selected ? 'var(--accent)' : 'var(--border)'};`;
      const vis = document.createElement('button');
      vis.textContent = p.visible ? '👁' : '🚫';
      vis.style.cssText = 'background:none;border:none;cursor:pointer;padding:0;';
      vis.onclick = e => { e.stopPropagation(); window.Edit3DStudio.toggleHide(p.uuid); };
      const lbl = document.createElement('div');
      lbl.style.cssText = 'flex:1;min-width:0;';
      lbl.innerHTML = `<div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">🧊 ${p.name}</div><div style="font-size:9.5px;color:var(--muted);">${p.verts}v · ${p.tris}t</div>`;
      row.onclick = () => window.Edit3DStudio.selectPart(p.uuid);
      row.append(vis, lbl);
      list.appendChild(row);
      if (p.selected) {
        document.getElementById('ae3-name').value = p.name;
        document.getElementById('ae3-color').value = p.colorHex;
        document.getElementById('ae3-metal').value = p.metalness;
        document.getElementById('ae3-rough').value = p.roughness;
        document.getElementById('ae3-emissive').checked = !!p.emissive;
        const bindSel = document.getElementById('ae3-bone-bind');
        if (bindSel) bindSel.value = p.name.includes('__bone_') ? p.name.split('__bone_')[1] : '';
      }
    }
  }

  async function load3DPartsUI() {
    if (!editAsset || !window.Edit3DStudio) return;
    const mount = document.getElementById('ae-3d-canvas-mount');
    if (!mount) return;
    await window.Edit3DStudio.load(mount, editAsset, { onPartsChanged: render3DOutlinerFromStudio });
    window.AdvEdit.set3DMode('object');
  }

  // ---------- selection / pixel helpers ----------
  function inSel(x, y) {
    if (selMask) return selMask[y * cW + x] === 1;
    if (selRect) return x >= selRect.x && y >= selRect.y && x < selRect.x + selRect.w && y < selRect.y + selRect.h;
    return true;
  }
  function hasSel() { return !!(selMask || (selRect && selRect.w >= 1 && selRect.h >= 1)); }
  function maskFromPolygon(pts) {
    const c = makeLayerCanvas(cW, cH), g = c.getContext('2d');
    g.fillStyle = '#fff'; g.beginPath();
    pts.forEach((q, i) => (i ? g.lineTo(q.x, q.y) : g.moveTo(q.x, q.y)));
    g.closePath(); g.fill();
    const d = g.getImageData(0, 0, cW, cH).data, m = new Uint8Array(cW * cH);
    let x0 = cW, y0 = cH, x1 = 0, y1 = 0;
    for (let i = 0; i < m.length; i++) if (d[i * 4 + 3] > 127) { m[i] = 1; const x = i % cW, y = (i / cW) | 0; x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
    return { m, rect: x1 >= x0 ? { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 } : null };
  }
  function wandSelect(px, py) {
    const flat = composite2D(); const d = flat.getContext('2d').getImageData(0, 0, cW, cH).data;
    const x0 = Math.floor(px), y0 = Math.floor(py), b = (y0 * cW + x0) * 4;
    const t = [d[b], d[b + 1], d[b + 2], d[b + 3]], m = new Uint8Array(cW * cH), st = [[x0, y0]];
    let X0 = cW, Y0 = cH, X1 = 0, Y1 = 0;
    while (st.length) {
      const [x, y] = st.pop();
      if (x < 0 || y < 0 || x >= cW || y >= cH) continue;
      const i = y * cW + x; if (m[i]) continue;
      const k = i * 4;
      if (Math.abs(d[k] - t[0]) > fillTol || Math.abs(d[k + 1] - t[1]) > fillTol || Math.abs(d[k + 2] - t[2]) > fillTol || Math.abs(d[k + 3] - t[3]) > fillTol) continue;
      m[i] = 1; X0 = Math.min(X0, x); Y0 = Math.min(Y0, y); X1 = Math.max(X1, x); Y1 = Math.max(Y1, y);
      st.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]);
    }
    selMask = m; selRect = X1 >= X0 ? { x: X0, y: Y0, w: X1 - X0 + 1, h: Y1 - Y0 + 1 } : null;
  }
  // Cut the selected pixels of the active layer into a floating canvas (layer-sized).
  function liftSelection() {
    const src = layers[activeLayerIdx].canvas, sctx = src.getContext('2d');
    const im = sctx.getImageData(0, 0, cW, cH), out = new ImageData(cW, cH), d = im.data, o = out.data;
    for (let y = 0; y < cH; y++) for (let x = 0; x < cW; x++) {
      if (!inSel(x, y)) continue;
      const k = (y * cW + x) * 4;
      o[k] = d[k]; o[k + 1] = d[k + 1]; o[k + 2] = d[k + 2]; o[k + 3] = d[k + 3]; d[k + 3] = 0;
    }
    sctx.putImageData(im, 0, 0);
    const c = makeLayerCanvas(cW, cH); c.getContext('2d').putImageData(out, 0, 0);
    return c;
  }
  // Local pixel tools: blur / sharpen / dodge / burn inside a round brush.
  function localPixelOp(ctx, cx, cy, r, kind) {
    const x0 = Math.max(0, Math.floor(cx - r)), y0 = Math.max(0, Math.floor(cy - r));
    const x1 = Math.min(cW, Math.ceil(cx + r)), y1 = Math.min(cH, Math.ceil(cy + r));
    const w = x1 - x0, h = y1 - y0; if (w < 1 || h < 1) return;
    const im = ctx.getImageData(x0, y0, w, h), d = im.data, src = new Uint8ClampedArray(d);
    const k = 0.35 * alphaVal;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const dist = Math.hypot(x0 + x - cx, y0 + y - cy) / r; if (dist > 1 || !inSel(x0 + x, y0 + y)) continue;
      const f = k * (1 - dist), i = (y * w + x) * 4;
      if (kind === 'dodge' || kind === 'burn') {
        const m = kind === 'dodge' ? 1 + 0.5 * f : 1 - 0.5 * f;
        for (let c = 0; c < 3; c++) d[i + c] = src[i + c] * m;
      } else {
        for (let c = 0; c < 4; c++) {
          let sum = 0, n = 0;
          for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
            const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
            sum += src[(yy * w + xx) * 4 + c]; n++;
          }
          const avg = sum / n;
          d[i + c] = kind === 'blur' ? src[i + c] * (1 - f) + avg * f : src[i + c] + (src[i + c] - avg) * f * 2;
        }
      }
    }
    ctx.putImageData(im, x0, y0);
  }
  let lastPick = null;
  let cloneSnap = null;

  window.AdvEdit = {
    open(asset) {
      ensureModal();
      const target = asset || (typeof currentAsset !== 'undefined' ? currentAsset : null);
      if (!target) return alert('Select an asset first, or click + Blank 2D / + Blank 3D!');
      editAsset = target;
      mode = (target.spec.category === 'model_3d') ? '3d' : '2d';
      modalEl.style.display = 'flex';
      document.getElementById('ae-asset-badge').textContent = `${target.spec.filename_slug} (${mode.toUpperCase()})`;
      document.getElementById('ae-body-2d').style.display = mode === '2d' ? 'grid' : 'none';
      document.getElementById('ae-body-3d').style.display = mode === '3d' ? 'grid' : 'none';

      if (mode === '2d') {
        const imgUrl = `/output/${target.id}/${target.files.sprite || target.files.diff || target.preview_file}?t=${Date.now()}`;
        const im = new Image();
        im.onload = () => {
          cW = im.naturalWidth || 256; cH = im.naturalHeight || 256;
          zoom = cW <= 128 ? 4 : (cW <= 256 ? 2 : 1);
          document.getElementById('ae-canvas-info').textContent = `${cW}×${cH}`;
          document.getElementById('ae-zoom-lbl').textContent = zoom + '×';
          const base = makeLayerCanvas(cW, cH);
          base.getContext('2d').drawImage(im, 0, 0);
          layers = [{ name: 'Base Layer', canvas: base, visible: true, locked: false, opacity: 1.0, blend: 'source-over' }];
          activeLayerIdx = 0; undo2D = []; redo2D = []; selRect = null;
          renderLayersUI();
          composite2D();
        };
        im.src = imgUrl;
      } else {
        selPartIdx = 0;
        load3DPartsUI();
      }
    },

    close() { if (modalEl) modalEl.style.display = 'none'; },

    async createBlank(kind) {
      const name = prompt(`Name for your new Blank ${kind.toUpperCase()} asset:`, `my_${kind}_asset`);
      if (!name) return;
      const pid = document.getElementById('project-select')?.value === 'all' ? 'default' : (document.getElementById('project-select')?.value || 'default');
      const r = await fetch('/api/edit/blank', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ kind, name, size: 256, project_id: pid }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail || 'Could not create blank asset');
      if (typeof assets !== 'undefined') assets.unshift(d);
      if (typeof selectAsset === 'function') selectAsset(d);
      this.open(d);
    },

    setColor(hex) {
      if (!/^#[0-9a-f]{3,6}$/i.test(hex)) return;
      colorHex = hex;
      document.getElementById('ae-color-picker').value = hex;
      document.getElementById('ae-color-hex').value = hex;
      if (!recentColors.includes(hex)) { recentColors.unshift(hex); recentColors = recentColors.slice(0, 10); buildPalettes(); }
    },
    setBrushSize(v) { brushSize = parseInt(v, 10) || 4; document.getElementById('ae-sz-lbl').textContent = brushSize + 'px'; },
    setAlpha(v) { alphaVal = parseFloat(v) || 1; document.getElementById('ae-op-lbl').textContent = Math.round(alphaVal * 100) + '%'; },
    setFillTol(v) { fillTol = parseInt(v, 10) || 24; document.getElementById('ae-tol-lbl').textContent = fillTol; },
    setShapeFill(b) { shapeFill = !!b; },
    toggleOpt(k, v) { if (k === 'symX') symX = v; else if (k === 'symY') symY = v; else if (k === 'grid') showGrid = v; else if (k === 'tile') tileWrap = v; composite2D(); },
    setZoom(delta) { zoom = Math.max(1, Math.min(16, zoom + delta)); document.getElementById('ae-zoom-lbl').textContent = zoom + '×'; composite2D(); },

    addLayer() { push2DUndo(); layers.push({ name: 'Layer ' + (layers.length + 1), role: 'body', canvas: makeLayerCanvas(cW, cH), visible: true, locked: false, opacity: 1.0, blend: 'source-over' }); activeLayerIdx = layers.length - 1; renderLayersUI(); composite2D(); },
    addMuzzleFlashLayer() {
      push2DUndo();
      const c = makeLayerCanvas(cW, cH);
      const ctx = c.getContext('2d');
      const cx = cW * 0.86, cy = cH * 0.38, r = Math.max(12, cW * 0.08);
      // Crisp 2D starburst muzzle flash (outer orange + inner bright yellow + white core)
      const drawStar = (rad, col) => {
        ctx.fillStyle = col;
        ctx.beginPath();
        for (let i = 0; i < 12; i++) {
          const ang = (i * Math.PI) / 6;
          const dist = (i % 2 === 0) ? rad * (i === 0 ? 1.5 : 1.0) : rad * 0.42;
          const px = cx + Math.cos(ang) * dist, py = cy + Math.sin(ang) * dist;
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.closePath(); ctx.fill();
      };
      drawStar(r * 1.15, '#f97316');
      drawStar(r * 0.78, '#fde047');
      drawStar(r * 0.40, '#ffffff');
      layers.push({ name: 'Muzzle Flash', role: 'muzzle_flash', canvas: c, visible: true, locked: false, opacity: 1.0, blend: 'source-over' });
      activeLayerIdx = layers.length - 1;
      renderLayersUI();
      composite2D();
    },
    dupLayer() { if (!layers[activeLayerIdx]) return; push2DUndo(); const s = layers[activeLayerIdx]; const c = makeLayerCanvas(cW, cH); c.getContext('2d').drawImage(s.canvas, 0, 0); layers.splice(activeLayerIdx + 1, 0, { ...s, name: s.name + ' Copy', canvas: c }); activeLayerIdx++; renderLayersUI(); composite2D(); },
    delLayer() { if (layers.length <= 1) return alert('Keep at least 1 layer.'); push2DUndo(); layers.splice(activeLayerIdx, 1); activeLayerIdx = Math.max(0, activeLayerIdx - 1); renderLayersUI(); composite2D(); },
    mergeDown() { if (activeLayerIdx <= 0) return; push2DUndo(); const top = layers[activeLayerIdx], bot = layers[activeLayerIdx - 1]; const bctx = bot.canvas.getContext('2d'); bctx.save(); bctx.globalAlpha = top.opacity; bctx.globalCompositeOperation = top.blend || 'source-over'; bctx.drawImage(top.canvas, 0, 0); bctx.restore(); layers.splice(activeLayerIdx, 1); activeLayerIdx--; renderLayersUI(); composite2D(); },

    flipLayer(dir) {
      if (!layers[activeLayerIdx]) return;
      push2DUndo();
      const src = layers[activeLayerIdx].canvas;
      const tmp = makeLayerCanvas(cW, cH);
      const tctx = tmp.getContext('2d');
      tctx.save();
      if (dir === 'h') { tctx.translate(cW, 0); tctx.scale(-1, 1); } else { tctx.translate(0, cH); tctx.scale(1, -1); }
      tctx.drawImage(src, 0, 0); tctx.restore();
      src.getContext('2d').clearRect(0, 0, cW, cH);
      src.getContext('2d').drawImage(tmp, 0, 0);
      composite2D();
    },

    copySel() {
      if (!layers[activeLayerIdx]) return;
      const r = selRect || { x: 0, y: 0, w: cW, h: cH };
      const c = makeLayerCanvas(Math.max(1, Math.round(r.w)), Math.max(1, Math.round(r.h)));
      c.getContext('2d').drawImage(layers[activeLayerIdx].canvas, r.x, r.y, r.w, r.h, 0, 0, c.width, c.height);
      if (selMask) {
        const g = c.getContext('2d'), im = g.getImageData(0, 0, c.width, c.height);
        for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) if (!selMask[(y + r.y) * cW + (x + r.x)]) im.data[(y * c.width + x) * 4 + 3] = 0;
        g.putImageData(im, 0, 0);
      }
      clipboardImg = c;
      showToast('Copied selection — Ctrl+V pastes it onto the active layer.', 'info');
    },
    cutSel() { if (!layers[activeLayerIdx]) return; this.copySel(); this.deleteSel(); },
    deleteSel() {
      if (!layers[activeLayerIdx] || !hasSel()) return;
      push2DUndo(); liftSelection(); composite2D();
    },
    clearSel() { selRect = null; selMask = null; composite2D(); },
    selectAll() { selMask = null; selRect = { x: 0, y: 0, w: cW, h: cH }; composite2D(); },
    cropToSel() {
      if (!selRect) return showToast('Make a selection first.', 'warn');
      push2DUndo();
      const r = selRect, nw = Math.max(1, Math.round(r.w)), nh = Math.max(1, Math.round(r.h));
      for (const l of layers) { const c = makeLayerCanvas(nw, nh); c.getContext('2d').drawImage(l.canvas, -r.x, -r.y); l.canvas = c; }
      cW = nw; cH = nh; selRect = null; selMask = null;
      document.getElementById('ae-canvas-info').textContent = `${cW}×${cH}`;
      composite2D();
    },
    transformSel(kind, value) {
      if (!layers[activeLayerIdx]) return;
      const val = (value !== undefined && value !== null) ? String(value) : prompt(kind === 'scale' ? 'Scale percent (e.g. 150 or 50):' : 'Rotate degrees (e.g. 90, -15):', kind === 'scale' ? '150' : '90');
      if (val === null || isNaN(parseFloat(val))) return;
      push2DUndo();
      const piece = liftSelection();
      const r = selRect || { x: 0, y: 0, w: cW, h: cH }, cx = r.x + r.w / 2, cy = r.y + r.h / 2;
      const ctx = layers[activeLayerIdx].canvas.getContext('2d');
      ctx.save(); ctx.translate(cx, cy);
      if (kind === 'scale') { const f = parseFloat(val) / 100; ctx.scale(f, f); } else ctx.rotate(parseFloat(val) * Math.PI / 180);
      ctx.translate(-cx, -cy); ctx.imageSmoothingEnabled = cW > 128; ctx.drawImage(piece, 0, 0); ctx.restore();
      selMask = null; selRect = null; composite2D();
    },
    finishPolygon() {
      if (polyPts.length < 3 || !layers[activeLayerIdx]) { polyPts = []; return; }
      push2DUndo();
      const ctx = layers[activeLayerIdx].canvas.getContext('2d');
      ctx.save(); ctx.globalAlpha = alphaVal; ctx.fillStyle = colorHex; ctx.strokeStyle = colorHex; ctx.lineWidth = Math.max(1, brushSize * 0.5); ctx.lineJoin = 'round';
      ctx.beginPath(); polyPts.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y))); ctx.closePath();
      shapeFill ? ctx.fill() : ctx.stroke(); ctx.restore();
      polyPts = []; composite2D();
    },
    pasteSel() {
      if (!clipboardImg || !layers[activeLayerIdx]) return;
      push2DUndo();
      layers[activeLayerIdx].canvas.getContext('2d').drawImage(clipboardImg, selRect ? selRect.x : 0, selRect ? selRect.y : 0);
      composite2D();
    },

    applyFilter(kind, value) {
      if (!layers[activeLayerIdx]) return;
      push2DUndo();
      const ctx = layers[activeLayerIdx].canvas.getContext('2d');
      const im = ctx.getImageData(0, 0, cW, cH);
      const d = im.data;
      const orig = new Uint8ClampedArray(d);
      const ADV = ['hue', 'saturate', 'desaturate', 'contrast', 'darken', 'grayscale', 'invert', 'replace', 'blur_all', 'sharpen_all', 'noise', 'shadow', 'glow', 'shade'];
      if (ADV.includes(kind)) {
        let hueDeg = 0;
        if (kind === 'hue') { const v = (value !== undefined && value !== null) ? String(value) : prompt('Hue shift in degrees (-180..180):', '30'); if (v === null) return; hueDeg = parseFloat(v) || 0; }
        if (kind === 'replace' && !lastPick) { showToast('Pick the colour to replace with the eyedropper (K) first.', 'warn'); return; }
        const rgb2hsl = (r, g, b) => { r /= 255; g /= 255; b /= 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b); let h = 0, s = 0; const l = (mx + mn) / 2; if (mx !== mn) { const dd = mx - mn; s = l > 0.5 ? dd / (2 - mx - mn) : dd / (mx + mn); h = mx === r ? (g - b) / dd + (g < b ? 6 : 0) : mx === g ? (b - r) / dd + 2 : (r - g) / dd + 4; h /= 6; } return [h, s, l]; };
        const hsl2rgb = (h, s, l) => { if (!s) return [l * 255, l * 255, l * 255]; const q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q; const f = t => { t = (t + 1) % 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < 1 / 2 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; }; return [f(h + 1 / 3) * 255, f(h) * 255, f(h - 1 / 3) * 255]; };
        const rep = hexToRgba(colorHex, alphaVal);
        if (kind === 'shadow' || kind === 'glow') {
          const tmp = makeLayerCanvas(cW, cH), g = tmp.getContext('2d');
          g.filter = `blur(${Math.max(1, brushSize * 0.4)}px)`;
          const sil = makeLayerCanvas(cW, cH), sg = sil.getContext('2d');
          sg.drawImage(ctx.canvas, 0, 0); sg.globalCompositeOperation = 'source-in';
          sg.fillStyle = kind === 'shadow' ? 'rgba(0,0,0,0.6)' : colorHex; sg.fillRect(0, 0, cW, cH);
          const off = kind === 'shadow' ? Math.max(1, Math.round(brushSize * 0.3)) : 0;
          g.drawImage(sil, off, off); g.filter = 'none'; g.drawImage(ctx.canvas, 0, 0);
          ctx.clearRect(0, 0, cW, cH); ctx.drawImage(tmp, 0, 0); composite2D(); return;
        }
        for (let y = 0; y < cH; y++) for (let x = 0; x < cW; x++) {
          if (!inSel(x, y)) continue;
          const i = (y * cW + x) * 4; if (orig[i + 3] === 0 && kind !== 'blur_all') continue;
          let r = orig[i], g = orig[i + 1], b = orig[i + 2];
          if (kind === 'hue' || kind === 'saturate' || kind === 'desaturate') {
            let [h, s2, l] = rgb2hsl(r, g, b);
            if (kind === 'hue') h = (h + hueDeg / 360 + 1) % 1; else s2 = Math.max(0, Math.min(1, s2 * (kind === 'saturate' ? 1.3 : 0.7)));
            [r, g, b] = hsl2rgb(h, s2, l);
          } else if (kind === 'contrast') { r = (r - 128) * 1.25 + 128; g = (g - 128) * 1.25 + 128; b = (b - 128) * 1.25 + 128; }
          else if (kind === 'darken') { r *= 0.85; g *= 0.85; b *= 0.85; }
          else if (kind === 'grayscale') { r = g = b = 0.3 * r + 0.59 * g + 0.11 * b; }
          else if (kind === 'invert') { r = 255 - r; g = 255 - g; b = 255 - b; }
          else if (kind === 'noise') { const n = (Math.random() - 0.5) * 36; r += n; g += n; b += n; }
          else if (kind === 'replace') { if (Math.abs(r - lastPick[0]) <= fillTol && Math.abs(g - lastPick[1]) <= fillTol && Math.abs(b - lastPick[2]) <= fillTol) { r = rep[0]; g = rep[1]; b = rep[2]; } }
          else if (kind === 'shade') {
            const solidAt = (xx, yy) => xx >= 0 && yy >= 0 && xx < cW && yy < cH && orig[(yy * cW + xx) * 4 + 3] > 20;
            const lit = !solidAt(x - 1, y - 1) || !solidAt(x, y - 2), dark = !solidAt(x + 1, y + 1) || !solidAt(x, y + 2);
            const m = lit && !dark ? 1.25 : dark && !lit ? 0.7 : 1.0; r *= m; g *= m; b *= m;
          } else {
            const ch = [0, 0, 0, 0]; let n = 0;
            for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) { const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= cW || yy >= cH) continue; const j = (yy * cW + xx) * 4; for (let c = 0; c < 4; c++) ch[c] += orig[j + c]; n++; }
            if (kind === 'blur_all') { r = ch[0] / n; g = ch[1] / n; b = ch[2] / n; d[i + 3] = ch[3] / n; }
            else { r = r + (r - ch[0] / n) * 1.2; g = g + (g - ch[1] / n) * 1.2; b = b + (b - ch[2] / n) * 1.2; }
          }
          d[i] = r; d[i + 1] = g; d[i + 2] = b;
        }
        ctx.putImageData(im, 0, 0); composite2D(); return;
      }
      if (kind === 'bright') {
        for (let i = 0; i < d.length; i += 4) { d[i] = Math.min(255, d[i] * 1.15); d[i + 1] = Math.min(255, d[i + 1] * 1.15); d[i + 2] = Math.min(255, d[i + 2] * 1.15); }
        ctx.putImageData(im, 0, 0);
      } else if (kind === 'posterize') {
        for (let i = 0; i < d.length; i += 4) { d[i] = Math.round(d[i] / 48) * 48; d[i + 1] = Math.round(d[i + 1] / 48) * 48; d[i + 2] = Math.round(d[i + 2] / 48) * 48; }
        ctx.putImageData(im, 0, 0);
      } else if (kind === 'pixelate') {
        const s = Math.max(16, Math.floor(cW / 4));
        const tmp = makeLayerCanvas(s, s);
        tmp.getContext('2d').drawImage(ctx.canvas, 0, 0, s, s);
        ctx.clearRect(0, 0, cW, cH);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(tmp, 0, 0, cW, cH);
      } else if (kind === 'outline') {
        const copy = new Uint8ClampedArray(d);
        for (let y = 1; y < cH - 1; y++) {
          for (let x = 1; x < cW - 1; x++) {
            const idx = (y * cW + x) * 4;
            if (copy[idx + 3] > 20) continue;
            if (copy[idx - 4 + 3] > 20 || copy[idx + 4 + 3] > 20 || copy[idx - cW * 4 + 3] > 20 || copy[idx + cW * 4 + 3] > 20) {
              d[idx] = 16; d[idx + 1] = 14; d[idx + 2] = 22; d[idx + 3] = 255;
            }
          }
        }
        ctx.putImageData(im, 0, 0);
      }
      composite2D();
    },

    set3DMode(m) {
      if (window.Edit3DStudio) window.Edit3DStudio.setMode(m);
      document.querySelectorAll('.ae3-mode-btn').forEach(b => {
        b.classList.toggle('btn-purple', b.dataset.m === m);
        b.classList.toggle('btn-secondary', b.dataset.m !== m);
      });
      document.getElementById('ae3-panel-object').style.display = m === 'object' ? 'flex' : 'none';
      document.getElementById('ae3-panel-sculpt').style.display = m === 'sculpt' ? 'flex' : 'none';
      document.getElementById('ae3-panel-paint').style.display = m === 'paint' ? 'flex' : 'none';
      document.getElementById('ae3-brush-sliders').style.display = (m === 'sculpt' || m === 'paint') ? 'flex' : 'none';
    },
    set3DGizmo(g) {
      if (window.Edit3DStudio) window.Edit3DStudio.setGizmoTool(g);
      document.querySelectorAll('.ae3-giz-btn').forEach(b => {
        b.classList.toggle('btn-purple', b.dataset.g === g);
        b.classList.toggle('btn-secondary', b.dataset.g !== g);
      });
    },
    set3DBrush(br) {
      if (window.Edit3DStudio) window.Edit3DStudio.setSculptBrush(br);
      document.querySelectorAll('.ae3-br-btn').forEach(b => {
        b.classList.toggle('btn-purple', b.dataset.b === br);
        b.classList.toggle('btn-secondary', b.dataset.b !== br);
      });
    },
    apply3DMaterial() {
      if (!window.Edit3DStudio) return;
      window.Edit3DStudio.setMaterial(
        document.getElementById('ae3-color').value,
        document.getElementById('ae3-metal').value,
        document.getElementById('ae3-rough').value,
        document.getElementById('ae3-emissive').checked,
      );
    },
    async load3DBase(kind) {
      if (!editAsset) return;
      const r = await fetch('/api/edit/3d/base-mesh', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_id: editAsset.id, kind }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail || 'Could not load base mesh');
      editAsset = d;
      if (typeof updateAssetInList === 'function') updateAssetInList(d);
      if (typeof selectAsset === 'function') selectAsset(d);
      await load3DPartsUI();
    },
    async bake3DPbr() {
      if (!editAsset) return;
      const btn = document.getElementById('ae3-bake-pbr-btn');
      if (btn) { btn.disabled = true; btn.textContent = 'Baking PBR...'; }
      try {
        if (window.Edit3DStudio) {
          const saved = await window.Edit3DStudio.exportAndSave(false);
          if (saved) editAsset = saved;
        }
        const r = await fetch('/api/edit/3d/bake-pbr', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ asset_id: editAsset.id, ps2_style: true }),
        });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || 'PBR bake failed');
        editAsset = d;
        if (typeof updateAssetInList === 'function') updateAssetInList(d);
        if (typeof selectAsset === 'function') selectAsset(d);
        await load3DPartsUI();
      } catch (e) {
        alert(e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = '🎨 Bake PBR Atlas'; }
      }
    },
    undo() {
      if (mode === '2d') {
        if (!undo2D.length) return;
        const curSnap = layers.map(l => ({ name: l.name, visible: l.visible, locked: l.locked, opacity: l.opacity, blend: l.blend, data: l.canvas.toDataURL('image/png') }));
        redo2D.push({ activeLayerIdx, snap: curSnap });
        restore2DSnap(undo2D.pop());
      } else if (window.Edit3DStudio) {
        window.Edit3DStudio.undo();
      }
    },
    redo() {
      if (mode === '2d') {
        if (!redo2D.length) return;
        const curSnap = layers.map(l => ({ name: l.name, visible: l.visible, locked: l.locked, opacity: l.opacity, blend: l.blend, data: l.canvas.toDataURL('image/png') }));
        undo2D.push({ activeLayerIdx, snap: curSnap });
        restore2DSnap(redo2D.pop());
      } else if (window.Edit3DStudio) {
        window.Edit3DStudio.redo();
      }
    },

    async askAIRefine() {
      if (!editAsset) return;
      const inp = document.getElementById('ae-ai-input');
      const inst = (inp && inp.value.trim()) || '';
      if (!inst) return alert('Describe what you want AI to help refine or add!');
      const btn = document.getElementById('ae-ai-btn');
      if (btn) { btn.disabled = true; btn.textContent = '✨ Refining...'; }
      try {
        if (mode === '2d') {
          const flat = composite2D();
          const r = await fetch('/api/edit/2d/ai-assist', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ asset_id: editAsset.id, image_data_url: flat.toDataURL('image/png'), instruction: inst }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || 'AI 2D assist failed');
          push2DUndo();
          const im = new Image();
          im.onload = () => {
            const nc = makeLayerCanvas(cW, cH);
            nc.getContext('2d').drawImage(im, 0, 0, cW, cH);
            layers.push({ name: 'AI Refine', canvas: nc, visible: true, locked: false, opacity: 1.0, blend: 'source-over' });
            activeLayerIdx = layers.length - 1;
            renderLayersUI(); composite2D();
          };
          im.src = d.image_data_url;
          editAsset = d.manifest;
          if (typeof updateAssetInList === 'function') updateAssetInList(d.manifest);
          if (typeof selectAsset === 'function') selectAsset(d.manifest);
          alert(`AI refined your 2D artwork (${d.engine}) on a new undoable layer!`);
        } else {
          // Auto-save any unsaved live 3D sculpt/primitive edits before AI refines on top of them
          if (window.Edit3DStudio) {
            const saved = await window.Edit3DStudio.exportAndSave(false);
            if (saved) editAsset = saved;
          }
          const r = await fetch('/api/edit/3d/ai-assist', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ asset_id: editAsset.id, instruction: inst }),
          });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || 'AI 3D assist failed');
          editAsset = d.manifest;
          if (typeof updateAssetInList === 'function') updateAssetInList(d.manifest);
          if (typeof selectAsset === 'function') selectAsset(d.manifest);
          await load3DPartsUI();
          alert(`AI applied ${d.ops_applied.length} 3D refinement(s) (${d.engine})!`);
        }
      } catch (e) {
        alert(e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = '✨ AI Refine'; }
      }
    },

    async save(saveAsNew = false) {
      if (!editAsset) return;
      if (mode === '3d') {
        if (!window.Edit3DStudio) return;
        const btn = document.getElementById('ae-save-btn');
        if (btn) { btn.disabled = true; btn.textContent = 'Saving GLB...'; }
        try {
          const d = await window.Edit3DStudio.exportAndSave(saveAsNew);
          if (!d) return;
          editAsset = d;
          if (typeof updateAssetInList === 'function') updateAssetInList(d);
          if (typeof selectAsset === 'function') selectAsset(d);
          alert(saveAsNew ? `Saved sculpted 3D asset as '${d.spec.filename_slug}'!` : 'Saved sculpted & painted 3D GLB (auto re-skinned)!');
        } catch (e) { alert(e.message); }
        finally { if (btn) { btn.disabled = false; btn.textContent = '💾 Save'; } }
        return;
      }
      const flat = composite2D();
      const newName = saveAsNew ? prompt('New asset name:', editAsset.spec.filename_slug + '_edit') : null;
      if (saveAsNew && !newName) return;
      const r = await fetch('/api/edit/2d/save', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          asset_id: editAsset.id,
          image_data_url: flat.toDataURL('image/png'),
          layers_meta: layers.map(l => ({ name: l.name, role: l.role || 'body', visible: l.visible, opacity: l.opacity, blend: l.blend, data_url: l.canvas.toDataURL('image/png') })),
          save_as_new: saveAsNew,
          new_name: newName,
        }),
      });
      const d = await r.json();
      if (!r.ok) return alert(d.detail || 'Save failed');
      editAsset = d;
      if (typeof updateAssetInList === 'function') updateAssetInList(d);
      if (typeof selectAsset === 'function') selectAsset(d);
      alert(saveAsNew ? `Saved as new asset '${d.spec.filename_slug}'!` : 'Saved painted 2D asset (Undo snapshot recorded)!');
    },
  };
})();
