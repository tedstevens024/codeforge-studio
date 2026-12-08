# App replay

Build: `'D:\codeforge engine rust version\rust/app\target\debug\run_original.exe'`

Passed: 119/125

Fallback rate: 14.4% (18/125 cases answered by the original)

## Distinct differences

| Cases | Id | Where | Kind |
| ---: | --- | --- | --- |
| 2 | `d62ae6e8` | `body` | lines missing |
| 2 | `185a1c8b` | `body $.binary_built` | value |
| 1 | `5a352777` | `body` | lines added |
| 1 | `f491ea37` | `body $.blender.vram.used_mb` | value |

## Failing cases

### a00-get

Arguments: `GET /`

at body (lines missing), line 30, length 78172 expected, 78208 got

body:

```diff
  ⋮
      <div class="header-right">
        <button class="btn btn-secondary btn-sm" id="global-undo-btn" onclick="globalUndo()" title="Undo last change (Ctrl+Z)">↶</button>
        <button class="btn btn-secondary btn-sm" id="global-redo-btn" onclick="globalRedo()" title="Redo (Ctrl+Y / Ctrl+Shift+Z)">↷</button>
-       <button class="btn btn-purple btn-sm" onclick="window.open('/engine-editor','_blank')" title="Open Full-Screen Fyrox+Bevy 3D Scene Editor (Terrain, Rapier3D, Luau, WGSL)">🚀 3D Editor</button>
-       <button class="btn btn-secondary btn-sm" onclick="window.open('/levels','_blank')" title="Map Maker: build and play levels and zombie maps with your assets">🗺 Map Maker</button>
        <details class="tools-menu" style="position:relative;display:inline-block;">
          <summary class="btn btn-secondary btn-sm" style="list-style:none;cursor:pointer;">🛠 Tools ▾</summary>
-         <div style="position:absolute;right:0;top:calc(100% + 4px);z-index:999;min-width:210px;background:#111827;border:1px solid #334155;border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:4px;box-shadow:0 12px 30px rgba(0,0,0,0.6);">
+         <div style="position:absolute;right:0;top:calc(100% + 4px);z-index:999;min-width:220px;background:#111827;border:1px solid #334155;border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:4px;box-shadow:0 12px 30px rgba(0,0,0,0.6);">
+           <button class="btn btn-purple btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;window.open('/engine-editor','_blank')" title="Unified 3D Scene Editor &amp; Map Builder (Bevy, Rapier3D, Luau, WGSL, Terrain, Levels)">🚀 3D Scene Editor</button>
+           <hr style="border:none;border-top:1px solid #263248;margin:2px 0;" />
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openModal('forge-modal')">🧬 Character Forge</button>
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openSkyboxCreator()">🌌 360° Skybox Creator</button>
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openTextureCreator()">🧱 HD PBR Texture Creator</button>
  ⋮
        <div id="wiz-dots" class="wiz-dots"></div>
        <div id="wiz-step-0">
          <div class="wiz-title">Welcome to CodeForge Studio</div>
-         <p class="aic-sub">CodeForge makes game assets (3D models, textures, sprites, sounds, animations) and builds playable levels with the Map Maker. Everything runs on your own PC.</p>
+         <p class="aic-sub">CodeForge makes game assets (3D models, textures, sprites, sounds, animations) and builds playable levels and scenes inside the unified 3D Scene Editor. Everything runs on your own PC.</p>
          <p class="aic-sub">It works on its own with built-in procedural generators. Connect a local AI and it can also write custom assets from your descriptions. This takes about a minute.</p>
        </div>
        <div id="wiz-step-1" style="display:none;">
  ⋮
          <div id="wiz-summary" class="aic-sub"></div>
          <ul class="aic-sub" style="padding-left:18px;">
            <li>Type what you want in the prompt box and press <b>Generate</b>.</li>
-           <li>Open <b>🗺 Map Maker</b> to place your assets and build a playable level.</li>
+           <li>Open <b>🛠 Tools ▾ → 🚀 3D Scene Editor</b> to place your assets, build maps, and run playable 3D scenes.</li>
            <li>Change the AI any time with <b>⚙ AI Model</b> in the top bar.</li>
          </ul>
          <label class="aic-sub" style="display:flex;gap:6px;align-items:center;"><input type="checkbox" id="wiz-tour" checked /> Show me a quick tour of the studio</label>
  ⋮
```

### a01-get-engine-editor

Arguments: `GET /engine-editor`

at body (lines added), line 24, length 18537 expected, 20942 got

body:

```diff
  ⋮
      * { box-sizing: border-box; }
      html, body { margin: 0; padding: 0; height: 100%; overflow: hidden; background: var(--bg); color: var(--text); font-family: system-ui, -apple-system, Segoe UI, sans-serif; font-size: 12px; }
      .app { display: grid; grid-template-rows: 42px 1fr 205px; height: 100vh; }
+     .app.map-mode { grid-template-rows: 42px 1fr; }
+     .app.map-mode .main, .app.map-mode .bottom-dock, .app.map-mode .scene-only { display: none !important; }
+     #ed-map-pane { display: none; width: 100%; height: 100%; min-height: 0; background: #070b14; }
+     .app.map-mode #ed-map-pane { display: block; }
+     #ed-map-frame { width: 100%; height: 100%; border: none; display: block; }
+     .mode-switch { display: inline-flex; background: #0b1120; border: 1px solid var(--border); border-radius: 6px; padding: 2px; gap: 2px; }
+     .mode-switch .btn { border: none; padding: 3px 9px; border-radius: 4px; background: transparent; }
+     .mode-switch .btn.active { background: var(--accent); color: #fff; }
      .topbar { display: flex; align-items: center; gap: 6px; padding: 0 10px; background: #0f1626; border-bottom: 1px solid var(--border); overflow-x: auto; }
      .sep { width: 1px; height: 22px; background: var(--border); margin: 0 2px; }
      .main { display: grid; grid-template-columns: 260px 1fr 310px; min-height: 0; }
  ⋮
    <!-- TOP FYROX-STYLE TOOLBAR -->
    <header class="topbar">
      <a href="/" class="btn" style="text-decoration:none;">← Studio</a>
-     <strong style="color:#a78bfa;font-size:13px;">⚡ CodeForge Engine Editor</strong>
-     <select id="ed-ws-sel" title="Switch Active Project Workspace (Isolated Asset & Scene Folders)"></select>
-     <div class="sep"></div>
-     <select id="ed-scene-sel"></select>
-     <button class="btn" id="ed-new-scene" title="Create New Scene">+ New</button>
-     <button class="btn btn-green" id="ed-save-btn" title="Save Scene (Ctrl+S)">💾 Save</button>
-     <button class="btn" id="ed-import-map" title="Import CodeForge Map Maker Level">🗺 Import Map</button>
-     <div class="sep"></div>
-     <button class="btn active" id="gizmo-translate" title="Move Tool (W)">✥ Move (W)</button>
-     <button class="btn" id="gizmo-rotate" title="Rotate Tool (E)">⟳ Rotate (E)</button>
-     <button class="btn" id="gizmo-scale" title="Scale Tool (R)">⤢ Scale (R)</button>
-     <button class="btn" id="gizmo-space" title="Toggle World / Local Space (X)">🌐 World</button>
-     <select id="gizmo-snap" title="Grid Snap (G)">
+     <strong style="color:#a78bfa;font-size:13px;">⚡ CodeForge 3D Scene Editor</strong>
+     <div class="mode-switch" title="Switch between 3D Scene Editor (Bevy/Rapier/Luau/WGSL) and Map Builder (Rooms, Doors, Waves, Validation)">
+       <button class="btn active" id="ed-mode-scene" type="button">🎮 3D Scene</button>
+       <button class="btn" id="ed-mode-map" type="button">🗺 Map Builder</button>
+     </div>
+     <select id="ed-ws-sel" class="scene-only" title="Switch Active Project Workspace (Isolated Asset & Scene Folders)"></select>
+     <div class="sep scene-only"></div>
+     <select id="ed-scene-sel" class="scene-only"></select>
+     <button class="btn scene-only" id="ed-new-scene" title="Create New Scene">+ New</button>
+     <button class="btn btn-green scene-only" id="ed-save-btn" title="Save Scene (Ctrl+S)">💾 Save</button>
+     <button class="btn scene-only" id="ed-import-map" title="Import a Map Builder Level into this 3D Scene">🗺 Import Map</button>
+     <div class="sep scene-only"></div>
+     <button class="btn active scene-only" id="gizmo-translate" title="Move Tool (W)">✥ Move (W)</button>
+     <button class="btn scene-only" id="gizmo-rotate" title="Rotate Tool (E)">⟳ Rotate (E)</button>
+     <button class="btn scene-only" id="gizmo-scale" title="Scale Tool (R)">⤢ Scale (R)</button>
+     <button class="btn scene-only" id="gizmo-space" title="Toggle World / Local Space (X)">🌐 World</button>
+     <select id="gizmo-snap" class="scene-only" title="Grid Snap (G)">
        <option value="0">Snap: Off</option>
        <option value="0.25">Snap: 0.25m</option>
        <option value="0.5" selected>Snap: 0.5m</option>
        <option value="1">Snap: 1.0m</option>
      </select>
-     <div class="sep"></div>
-     <button class="btn" id="ed-undo" title="Undo (Ctrl+Z)">↶</button>
-     <button class="btn" id="ed-redo" title="Redo (Ctrl+Y)">↷</button>
-     <button class="btn" id="ed-dup" title="Duplicate Selected (Ctrl+D)">⧉ Dup</button>
-     <button class="btn btn-red" id="ed-del" title="Delete Selected (Del)">🗑</button>
-     <button class="btn" id="ed-focus" title="Focus Camera (F)">🎯 Focus</button>
-     <div class="sep"></div>
-     <button class="btn active" id="ed-toggle-colliders" title="Show Rapier3D Colliders (C)">🟩 Colliders</button>
-     <button class="btn" id="ed-toggle-wire" title="Wireframe Shading (Z)">🕸 Wire</button>
-     <button class="btn active" id="ed-toggle-nav" title="Show NavMesh Waypoints (N)">🧭 Nav</button>
-     <select id="ed-cam-view" title="Camera Preset">
+     <div class="sep scene-only"></div>
+     <button class="btn scene-only" id="ed-undo" title="Undo (Ctrl+Z)">↶</button>
+     <button class="btn scene-only" id="ed-redo" title="Redo (Ctrl+Y)">↷</button>
+     <button class="btn scene-only" id="ed-dup" title="Duplicate Selected (Ctrl+D)">⧉ Dup</button>
+     <button class="btn btn-red scene-only" id="ed-del" title="Delete Selected (Del)">🗑</button>
+     <button class="btn scene-only" id="ed-focus" title="Focus Camera (F)">🎯 Focus</button>
+     <div class="sep scene-only"></div>
+     <button class="btn active scene-only" id="ed-toggle-colliders" title="Show Rapier3D Colliders (C)">🟩 Colliders</button>
+     <button class="btn scene-only" id="ed-toggle-wire" title="Wireframe Shading (Z)">🕸 Wire</button>
+     <button class="btn active scene-only" id="ed-toggle-nav" title="Show NavMesh Waypoints (N)">🧭 Nav</button>
+     <select id="ed-cam-view" class="scene-only" title="Camera Preset">
        <option value="persp">🎥 Perspective</option>
        <option value="top">⬆ Top</option>
        <option value="front">➡ Front</option>
        <option value="side">⬅ Side</option>
      </select>
-     <div style="margin-left:auto;display:flex;gap:6px;">
+     <div class="scene-only" style="margin-left:auto;display:flex;gap:6px;">
        <button class="btn" id="ed-export-game" title="Export Standalone Playable Game Folder (exe + scenes + Lua + WGSL)">📦 Export Game</button>
        <button class="btn" id="ed-export-web" title="Export a browser version (three.js + Lua in WebAssembly) for itch.io, GitHub Pages or any web host, and open it">🌐 Export Web</button>
        <button class="btn" id="ed-self-test" title="Run Headless Bevy+Rapier+Lua+WGSL Check">🧪 Self-Test</button>
  ⋮
        <div id="ed-upd-grid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:6px;"></div>
      </div>
    </section>
+ 
+   <!-- MERGED MAP BUILDER VIEW (lazy-loaded inside the unified 3D Scene Editor) -->
+   <div id="ed-map-pane">
+     <iframe id="ed-map-frame" title="CodeForge Map Builder"></iframe>
+   </div>
  </div>
+ <script>
+ (function () {
+   const app = document.querySelector('.app');
+   const btnScene = document.getElementById('ed-mode-scene');
+   const btnMap = document.getElementById('ed-mode-map');
+   const frame = document.getElementById('ed-map-frame');
+   function setMode(mode) {
+     const isMap = mode === 'map';
+     app.classList.toggle('map-mode', isMap);
+     btnScene.classList.toggle('active', !isMap);
+     btnMap.classList.toggle('active', isMap);
+     if (isMap && !frame.getAttribute('src')) {
+       frame.setAttribute('src', '/levels');
+     }
+     if (!isMap) {
+       window.dispatchEvent(new Event('resize'));
+     }
+   }
+   btnScene.addEventListener('click', () => setMode('scene'));
+   btnMap.addEventListener('click', () => setMode('map'));
+   const params = new URLSearchParams(window.location.search);
+   if (params.get('mode') === 'map') setMode('map');
+ })();
+ </script>
  <script type="module" src="/static/js/engine_editor_3d.js?v=20261207_luau"></script>
  </body>
  </html>
```

### a03-get-api-health

Arguments: `GET /api/health`

at body $.blender.vram.used_mb (value): expected 7575, got 7623

body:

```diff
- {"ok":true,"ai":{"url":"","model":"auto","provider":"auto","launcher_exists":true,"setup_done":false,"online":false,"status":"not configured"},"slot":{"online":false,"busy":false,"copilot":{"active":false,"stage":"idle","detail":"","action_index":0,"action_total":0,"started_at":0.0},"queue":{"queue_depth":0,"active_task":"","total_served":0}},"blender":{"available":true,"path":"C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.EXE","vram":{"detected":true,"gpu_name":"NVIDIA GeForce RTX 3060 Ti","used_mb":7575,"total_mb":8192,"usage_pct":92.5,"co_op_cpu_bake":true}}}
+ {"ok":true,"ai":{"url":"","model":"auto","provider":"auto","launcher_exists":true,"setup_done":false,"online":false,"status":"not configured"},"slot":{"online":false,"busy":false,"copilot":{"active":false,"stage":"idle","detail":"","action_index":0,"action_total":0,"started_at":0.0},"queue":{"queue_depth":0,"active_task":"","total_served":0}},"blender":{"available":true,"path":"C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.EXE","vram":{"detected":true,"gpu_name":"NVIDIA GeForce RTX 3060 Ti","used_mb":7623,"total_mb":8192,"usage_pct":93.1,"co_op_cpu_bake":true}}}
```

### a24-get-api-engine-status

Arguments: `GET /api/engine/status`

at body $.binary_built (value): expected false, got true

body:

```diff
- {"engine_dir":"D:\\codeforge engine rust version\\engine","rustc_available":true,"cargo_available":true,"binary_built":false,"binary_path":null,"running":false,"stack":{"muscle_ecs":"Rust + Bevy 0.20.1","physics":"Rapier3D (bevy_rapier3d 0.37.0)","rules_scripting":"Luau (mlua 0.12 luau feature, hot-reload; luau-web in the browser build)","shaders":"WGSL (wgpu + naga 31.0.1 validator)","workshop_ai":"Python + CodeForge Studio Pro + Blender 5.2"},"scenes":["default_scene.json","map_blackwater_mill.level.json"],"lua_scripts":["game_rules.lua"],"wgsl_shaders":["codeforge_custom.wgsl","energy_shield.wgsl"]}
+ {"engine_dir":"D:\\codeforge engine rust version\\engine","rustc_available":true,"cargo_available":true,"binary_built":true,"binary_path":"D:\\codeforge engine rust version\\engine\\target\\release\\codeforge_engine.exe","running":false,"stack":{"muscle_ecs":"Rust + Bevy 0.20.1","physics":"Rapier3D (bevy_rapier3d 0.37.0)","rules_scripting":"Luau (mlua 0.12 luau feature, hot-reload; luau-web in the browser build)","shaders":"WGSL (wgpu + naga 31.0.1 validator)","workshop_ai":"Python + CodeForge Studio Pro + Blender 5.2"},"scenes":["default_scene.json","map_blackwater_mill.level.json"],"lua_scripts":["game_rules.lua"],"wgsl_shaders":["codeforge_custom.wgsl","energy_shield.wgsl"]}
```

### a31-get-api-engine-update-status

Arguments: `GET /api/engine/update-status`

at body $.binary_built (value): expected false, got true

body:

```diff
- {"status":"idle","message":"Ready","last_check":null,"up_to_date":true,"packages":[],"prefs":{"auto_check":true,"auto_rebuild":true},"binary_built":false}
+ {"status":"idle","message":"Ready","last_check":null,"up_to_date":true,"packages":[],"prefs":{"auto_check":true,"auto_rebuild":true},"binary_built":true}
```

### a33-get-static-index-html

Arguments: `GET /static/index.html`

at body (lines missing), line 30, length 79148 expected, 79184 got

body:

```diff
  ⋮
      <div class="header-right">
        <button class="btn btn-secondary btn-sm" id="global-undo-btn" onclick="globalUndo()" title="Undo last change (Ctrl+Z)">↶</button>
        <button class="btn btn-secondary btn-sm" id="global-redo-btn" onclick="globalRedo()" title="Redo (Ctrl+Y / Ctrl+Shift+Z)">↷</button>
-       <button class="btn btn-purple btn-sm" onclick="window.open('/engine-editor','_blank')" title="Open Full-Screen Fyrox+Bevy 3D Scene Editor (Terrain, Rapier3D, Luau, WGSL)">🚀 3D Editor</button>
-       <button class="btn btn-secondary btn-sm" onclick="window.open('/levels','_blank')" title="Map Maker: build and play levels and zombie maps with your assets">🗺 Map Maker</button>
        <details class="tools-menu" style="position:relative;display:inline-block;">
          <summary class="btn btn-secondary btn-sm" style="list-style:none;cursor:pointer;">🛠 Tools ▾</summary>
-         <div style="position:absolute;right:0;top:calc(100% + 4px);z-index:999;min-width:210px;background:#111827;border:1px solid #334155;border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:4px;box-shadow:0 12px 30px rgba(0,0,0,0.6);">
+         <div style="position:absolute;right:0;top:calc(100% + 4px);z-index:999;min-width:220px;background:#111827;border:1px solid #334155;border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:4px;box-shadow:0 12px 30px rgba(0,0,0,0.6);">
+           <button class="btn btn-purple btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;window.open('/engine-editor','_blank')" title="Unified 3D Scene Editor &amp; Map Builder (Bevy, Rapier3D, Luau, WGSL, Terrain, Levels)">🚀 3D Scene Editor</button>
+           <hr style="border:none;border-top:1px solid #263248;margin:2px 0;" />
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openModal('forge-modal')">🧬 Character Forge</button>
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openSkyboxCreator()">🌌 360° Skybox Creator</button>
            <button class="btn btn-secondary btn-sm" style="text-align:left;" onclick="this.closest('details').open=false;openTextureCreator()">🧱 HD PBR Texture Creator</button>
  ⋮
        <div id="wiz-dots" class="wiz-dots"></div>
        <div id="wiz-step-0">
          <div class="wiz-title">Welcome to CodeForge Studio</div>
-         <p class="aic-sub">CodeForge makes game assets (3D models, textures, sprites, sounds, animations) and builds playable levels with the Map Maker. Everything runs on your own PC.</p>
+         <p class="aic-sub">CodeForge makes game assets (3D models, textures, sprites, sounds, animations) and builds playable levels and scenes inside the unified 3D Scene Editor. Everything runs on your own PC.</p>
          <p class="aic-sub">It works on its own with built-in procedural generators. Connect a local AI and it can also write custom assets from your descriptions. This takes about a minute.</p>
        </div>
        <div id="wiz-step-1" style="display:none;">
  ⋮
          <div id="wiz-summary" class="aic-sub"></div>
          <ul class="aic-sub" style="padding-left:18px;">
            <li>Type what you want in the prompt box and press <b>Generate</b>.</li>
-           <li>Open <b>🗺 Map Maker</b> to place your assets and build a playable level.</li>
+           <li>Open <b>🛠 Tools ▾ → 🚀 3D Scene Editor</b> to place your assets, build maps, and run playable 3D scenes.</li>
            <li>Change the AI any time with <b>⚙ AI Model</b> in the top bar.</li>
          </ul>
          <label class="aic-sub" style="display:flex;gap:6px;align-items:center;"><input type="checkbox" id="wiz-tour" checked /> Show me a quick tour of the studio</label>
  ⋮
```
