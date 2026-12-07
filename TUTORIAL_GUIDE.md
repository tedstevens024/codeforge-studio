# CodeForge Studio Pro — Complete In-Depth Tutorial & Tour Guide

Welcome to **CodeForge Studio Pro** (the folder you installed it in), your all-in-one, 100% pure-code **2D, 3D, VFX, Tileset, Audio SFX, Skeletal Rigging, and Animation Studio** powered by your local **Tiel-Coder-35B-A3B** AI model, **Blender 5.2**, and instant deterministic procedural generators.

---

## Table of Contents
1. [Launching & Connecting Your Local AI (Tiel-Coder 35B)](#1-launching--connecting-your-local-ai-tiel-coder-35b)
2. [Top Bar: Workspaces, Style Bible, AI Settings & Blender Status](#2-top-bar-workspaces-style-bible-ai-settings--blender-status)
3. [Left Sidebar: Asset Gallery, Search, Filters, Upload & Batch ZIP](#3-left-sidebar-asset-gallery-search-filters-upload--batch-zip)
4. [Tab 1 — Generate (2D, 3D, Layered, PBR, Tileset, VFX & Batch Packs)](#4-tab-1--generate-2d-3d-layered-pbr-tileset-vfx--batch-packs)
5. [Tab 2 — Rig & IK Studio (2D & 3D Skeletons, 2-Bone IK, Weight Heatmap)](#5-tab-2--rig--ik-studio-2d--3d-skeletons-2-bone-ik-weight-heatmap)
6. [Tab 3 — Animation Studio (Prompt-to-Animation, Timeline, Clip Library & 8-Dir 3D→2D)](#6-tab-3--animation-studio-prompt-to-animation-timeline-clip-library--8-dir-3d2d)
7. [Tab 4 — Audio SFX Studio (Pure-Code 44.1kHz WAV Synthesis)](#7-tab-4--audio-sfx-studio-pure-code-441khz-wav-synthesis)
8. [Tab 5 — Code Lab (Sandboxed Python & Blender `bpy` Scripting)](#8-tab-5--code-lab-sandboxed-python--blender-bpy-scripting)
9. [Right Inspector: Export to Any Folder, Engine Presets, LODs, `.codeforge` & History](#9-right-inspector-export-to-any-folder-engine-presets-lods-codeforge--history)
10. [End-to-End Walkthroughs (Recipes for Real Games)](#10-end-to-end-walkthroughs-recipes-for-real-games)
11. [CLI & Standalone Desktop `.exe` Packaging](#11-cli--standalone-desktop-exe-packaging)

---

## 1. Launching & Connecting Your Local AI (Tiel-Coder 35B)

1. Double-click **`START_GENERATOR.bat`** in the CodeForge folder.
   - This starts the local FastAPI studio server at `http://127.0.0.1:8787` and opens your browser automatically.
2. **To use your local AI (`Tiel-Coder-35B-A3B-MTP-UD-IQ4_XS`):**
   - Click **🚀 Tiel** in the top bar (or double-click `D:\llama Ternary Bonsai and tiel\tiel\tiel coder launcher.bat` yourself).
   - Wait ~2–3 minutes while the 18.1 GB model loads onto your GPU (`http://127.0.0.1:8082`).
   - Click **`↻`** (Refresh) in the top bar. The AI status pill turns **green (`tiel-coder-35b-a3b Online`)** and the studio automatically switches both the Generator and Animator engines to **🤖 Tiel-Coder 35B**.
3. **No GPU / Instant Mode:** Even if Tiel-Coder is offline, every built-in procedural generator (2D PBR, 2D sprites, layered characters, autotiles, VFX, 3D weapons/zombies/props, rigging, animations, and Audio SFX) works instantaneously in **⚡ Instant Procedural** mode.

> **Tip:** Click **🎓 Tour** in the top bar at any time to run the interactive, step-by-step live walkthrough right inside the app!

---

## 2. Top Bar: Workspaces, Style Bible, AI Settings & Blender Status

| Control | What It Does & How to Use It |
|---|---|
| **Project Dropdown** | Switch between game project workspaces (`Default Workspace`, `All Projects`, etc.) so assets from different games stay neatly organized. |
| **🎨 Style Bible** | Opens the **Style Bible & Palette Lock** modal. Check **Lock Style Bible**, enter your game's art style (e.g., *"gritty WWII horror"*), comma-separated hex colors (e.g., `#687078, #8e4034, #d6a428`), and notes. When enabled, Tiel-Coder automatically injects your Style Bible into every new generation so all assets share one cohesive look! |
| **AI Status Pill** | Shows whether your configured AI backend is Online (green) or Offline (gray). |
| **Blender Status Pill** | Shows **Blender 5.2 Ready** (green) when headless Blender is detected on your PC. |
| **🚀 Tiel** | One-click launcher for `tiel coder launcher.bat`. |
| **⚙ AI** | Opens **Multi-Backend AI Settings**. Switch between **Tiel-Coder 35B** (`:8082`), **Ternary Bonsai 27B** (`:8081`), **Ollama** (`:11434`), **LM Studio** (`:1234`), or any custom OpenAI-compatible endpoint/API key. |
| **🎓 Tour** | Starts the interactive in-app guided tour that highlights each panel and explains every control live. |

---

## 3. Left Sidebar: Asset Gallery, Search, Filters, Upload & Batch ZIP

- **Search Bar:** Filter your gallery in real time by asset name, prompt keywords, or tags.
- **Filter Pills (`All`, `3D`, `2D`, `PBR`, `SFX`, `★`):** Instantly narrow the gallery to 3D models, 2D sprites, PBR textures, Audio SFX, or your Starred favorites.
- **⬆ 2D (Upload):** Import *any* external PNG/JPG image from your PC into the studio. It automatically generates a 2D normal map (`_n.png`) and takes you straight to the **🦴 Rig & IK** tab so you can rig and animate it immediately!
- **📥 (Import `.codeforge`):** Import a lightweight `.codeforge` procedural recipe file shared by someone else (or backed up earlier) to regenerate the exact asset, rig, and animations.
- **📦 (Batch ZIP):** Downloads all currently visible/filtered assets in your gallery as a single `codeforge_assets_pack.zip`.
- **Badges on Gallery Items:**
  - `3D`, `2D`, `PBR`, `SFX` = asset category
  - `🦴` = asset has a saved skeleton rig
  - `🎬2` = number of animations attached to the asset

---

## 4. Tab 1 — Generate (2D, 3D, Layered, PBR, Tileset, VFX & Batch Packs)

### The 3-Box Prompt System
1. **Main Subject Prompt:** Put *what* you want to create (e.g., `zombie`, `tactical shotgun`, `bunker brick wall`, `magic portal`).
2. **+ Positive Prompt (Green):** Put *everything you want it to look like* (e.g., `heavy brute, glowing green toxic eyes, tattered military vest, rusty steel, gritty`).
3. **− Negative Prompt (Red):** Put *everything you DO NOT want* (e.g., `no blood, no neon, no cartoon colors, not clean`).
   - In **Tiel-Coder AI mode**, both sections are sent explicitly as `MUST INCLUDE` and `DO NOT INCLUDE`.
   - In **Instant Procedural mode**, positive keywords add modifiers/colors while negative keywords strip/block unwanted modifiers (like removing blood or rust).

### Choosing the Engine
- **⚡ Instant Procedural:** Generates in 3–150 ms with zero GPU usage. Great for rapid prototyping, textures, icons, weapons, zombies, and props.
- **🤖 Tiel-Coder 35B (AI Code):** Sends your prompt + Style Bible to Tiel-Coder, which writes custom pure Python code (`MeshBuilder` for 3D, `Pillow`/`NumPy` for 2D/PBR). Includes a **3-attempt self-healing loop**—if the AI's code throws an error, the traceback is automatically sent back to Tiel-Coder to fix itself!
- **🧊 Blender 5.2 + AI (High-Detail):** Tiel-Coder writes real Blender Python (`bpy`) code (bevels, subdivision, smooth shading, Principled BSDF materials), executes it headlessly in Blender 5.2, and exports `.glb` + `.obj` + preview PNG!

### Choosing the Asset Type
| Type | What Gets Generated |
|---|---|
| **Auto-Detect** | Automatically chooses 3D, 2D Sprite, or 2D PBR based on your prompt. |
| **3D Model (`.glb`)** | Multi-material 3D `.glb` + `.obj` + 512px preview. Check **Bake 3D PBR** to embed procedural Albedo/Normal/ORM textures directly *inside* the `.glb`. Check **Auto LODs + Col** to also build `_lod1.glb`, `_lod2.glb`, and `_col.glb` collision hulls! |
| **2D Sprite / Icon** | Transparent RGBA PNG + automatic **2D Normal Map (`_n.png`)** for dynamic 2D game lighting. Add `pixel art` to your prompt for crisp quantized retro pixels + 1px dark outline. |
| **2D Layered Character** | Generates a 2D character as **6 separate transparent limb PNGs** (`layer_head`, `layer_torso`, `layer_arm_l/r`, `layer_leg_l/r`) + composite + pre-fitted skeleton for zero-stretch cutout animation! |
| **2D Seamless PBR + ORM/MaskMap** | 100% mathematically seamless tileable textures: `_diff`, `_nor` (OpenGL), `_nor_dx` (DirectX), `_rough`, `_bump`, `_ao`, `_orm` (glTF/Unreal), `_unity_maskmap` (Unity URP/HDRP), and `_diff.webp`. Use **2×2 Tile** in the viewport toolbar to verify zero seams! |
| **2D 16-Tile Auto-Tileset** | 4×4 seamless terrain auto-tile sprite sheet + 4-bit NESW Godot/Tiled JSON metadata. |
| **2D VFX Flipbook** | Looping transparent sprite sheet + animated GIF for `fire`, `smoke`, `explosion`, `blood`, `electric`, or `magic portal`. |

### Iterative Refine, Vision Self-Critique & Batch Packs
- **✨ Refine:** Type an edit instruction like *"make the barrel longer and add a glowing red scope"* and click **✨ Refine**. CodeForge snapshots a Version History backup, asks Tiel-Coder to patch the existing code, and rebuilds the asset!
- **👁 Vision Self-Critique:** Sends the rendered preview image back to **Tiel-Coder (`mmproj-BF16.gguf`)** so the AI visually inspects its own render, critiques proportions/colors, and rewrites the code to fix flaws.
- **📦 Generate Pack:** Pick a preset (`WWII Bunker Pack`, `Sci-Fi Corridor Pack`, `Dungeon RPG Pack`) and generate a full cohesive multi-asset pack in one click.

---

## 5. Tab 2 — Rig & IK Studio (2D & 3D Skeletons, 2-Bone IK, Weight Heatmap)

Works on **any 2D Sprite** (generated, layered, or uploaded) and **any 3D Model (`.glb`)**:

1. Pick a skeleton preset (`Auto-Fit`, `Humanoid`, `Zombie`, `Quadruped`, `Weapon`, `Simple Prop`) and click **🦴 Auto-Rig**.
   - On 2D sprites, bones automatically snap inside the sprite's opaque silhouette.
   - On 3D models, joints automatically fit to the 3D bounding box.
2. **Editing a 2D Skeleton on the Canvas:**
   - **Green circles** = bone head (pivot); **Orange circles** = bone tail (tip).
   - **Drag any circle** to reposition the joint precisely over shoulders, elbows, hips, knees, or weapon grips.
   - **🦾 2-Bone IK Toggle:** Turn IK **ON**, then drag a forearm or shin tip—the parent upper arm/thigh bends automatically using analytical 2-bone Inverse Kinematics!
   - **🔥 Weight Heatmap Toggle:** Overlays color-coded skinning zones on your sprite so you can see exactly which pixels each bone controls.
   - **+ Bone:** Adds a new custom bone you can drag anywhere.
   - **↶ Undo / ↷ Redo (`Ctrl+Z` / `Ctrl+Y`):** Step backward or forward through any bone edits.
3. Click **💾 Save Rig** to persist your skeleton (`rig.json`) and save a Version History snapshot.

---

## 6. Tab 3 — Animation Studio (Prompt-to-Animation, Timeline, Clip Library & 8-Dir 3D→2D)

1. Select a rigged 2D sprite or 3D model (if it isn't rigged yet, CodeForge auto-rigs it automatically!).
2. Type any animation prompt (e.g., `"zombie shambling walk cycle"`, `"heavy melee slash attack"`, `"idle breathing sway"`, `"death collapse backward"`, `"gun recoil"`) or click a quick chip.
3. Choose **⚡ Instant Motion** or **🤖 Tiel-Coder 35B AI** (writes custom keyframe JSON tracks), set **Duration**, **FPS**, and **Loop**, and click **🎬 Animate**.
4. **What You Get:**
   - **For 2D Sprites:** Plays the looping **animated `.gif`** live in the viewport, displays the **Horizontal Sprite Sheet PNG** below it, and opens the **Keyframe Timeline / Dope Sheet** showing every animated bone & keyframe count.
   - **For 3D Models:** Computes smooth 4-bone vertex skinning (`JOINTS_0` / `WEIGHTS_0`), embeds real glTF 2.0 `skins` + `animations` into `<name>_animated.glb`, and plays it live in Three.js (`THREE.AnimationMixer`)!
   - **Multi-Clip 3D Models:** Run multiple animation prompts on the same 3D model (`idle`, `walk`, `attack`, `death`)—every clip is saved into the **same `_animated.glb`**, and you can switch clips live in the viewport toolbar or inspector!
   - Toggle **🦴 Skel** in the 3D viewport toolbar to inspect the live animated 3D skeleton overlay.
5. **📚 Reusable Clip Library:** Click **📚 Save** next to any animation in the Right Inspector to store it in `library/clips/`. Then select *any other character*, pick that clip from the **📚 Clip Library** dropdown, and click **Apply Clip** to retarget it in one click!
6. **🧭 3D→2D 8-Dir Sheet:** With any 3D model selected, click **🧭 3D→2D 8-Dir Sheet** to render an 8-compass-direction (S, SE, E, NE, N, NW, W, SW) 2D sprite sheet + turntable GIF—perfect for isometric or top-down 2D games!

---

## 7. Tab 4 — Audio SFX Studio (Pure-Code 44.1kHz WAV Synthesis)

1. Open **4. 🔊 Audio SFX**, type any sound prompt (e.g., `"heavy shotgun blast"`, `"silenced pistol gunshot"`, `"tactical reload click"`, `"scary zombie groan"`, `"boot footstep"`, `"grenade explosion"`, `"plasma laser"`, `"health pickup chime"`), and click **🔊 Synthesize WAV**.
2. CodeForge synthesizes a **44.1kHz 16-bit PCM `.wav`** purely with NumPy/SciPy DSP math, renders a crisp waveform preview PNG, and lets you play it immediately in the viewport `<audio>` player!

---

## 8. Tab 5 — Code Lab (Sandboxed Python & Blender `bpy` Scripting)

- Click **Load Asset Code** to pull the exact Python script Tiel-Coder wrote for the selected asset, tweak dimensions/colors/parts directly, and click **▶ Run Sandboxed Code**!
- Check **Run in Blender 5.2 (`bpy`)** to execute full Blender Python scripts headlessly.
- **Safety:** Every script is checked by our AST Sandbox (`generators/sandbox.py`), which blocks dangerous imports (`os`, `subprocess`, `socket`, `open`, `eval`, `exec`) before running.

---

## 9. Right Inspector: Export to Any Folder, Engine Presets, LODs, `.codeforge` & History

- **☆ Fav:** Star your favorite assets for quick filtering.
- **Export Asset:**
  1. Pick your **Engine Format Preset**:
     - `Raw Files (Direct Copy)` — Copies `.glb` / `_animated.glb`, PBR PNGs, sprites, sprite sheets, GIFs, or `.wav` directly.
     - `Three.js / WebGL` — Exports assets + a `_threejs.json` manifest listing clips and files.
     - `Godot 4` — Exports assets + a `.tres` `StandardMaterial3D` file for PBR textures.
     - `Unity URP/HDRP` — Automatically exports `_unity_maskmap.png` (Metallic/AO/Smoothness packed) + OpenGL Normal + Albedo.
     - `Unreal Engine` — Automatically exports `_nor_dx.png` (DirectX green-flipped normal) + `_orm.png` (AO/Roughness/Metallic packed) + Albedo.
  2. Click **📁 Browse** to open the native Windows folder picker (or paste any path). Your last chosen folder is remembered automatically!
  3. Click **Export Asset to Folder**.
- **📐 LODs+Col:** Generates `LOD1`, `LOD2`, and `_col.glb` collision hulls for any 3D model on demand.
- **🔗 `.codeforge`:** Downloads a tiny, shareable `.codeforge` JSON recipe containing the prompt, code, rig, and animations.
- **History (`↺ v_...`):** Every Refine, Vision Critique, or Rig Save automatically creates a non-destructive snapshot. Click any version link to roll back instantly!

---

## 10. End-to-End Walkthroughs (Recipes for Real Games)

### Walkthrough A: Creating an Animated 3D Zombie for Three.js / Combo Zombo
1. In **1. Generate**, type `zombie` in Main, `heavy brute, glowing green toxic eyes, tattered vest` in **+ Positive**, `no neon` in **− Negative**. Select **3D Model (`.glb`)**, check **Bake 3D PBR**, and click **Generate**.
2. Go to **2. 🦴 Rig & IK**, select `Zombie`, and click **🦴 Auto-Rig**.
3. Go to **3. 🎬 Animate**, generate `zombie shambling walk cycle`, then `heavy melee slash attack`, then `death collapse backward`. All 3 clips are now embedded in `zombie_animated.glb`!
4. In the Right Inspector, pick `Three.js / WebGL`, click **📁 Browse** to pick your game's `assets/models/zombies` folder, and click **Export Asset to Folder**.

### Walkthrough B: Rigging & Animating a 2D Layered Character
1. In **1. Generate**, choose **2D Layered Character (Separate Limbs)**, prompt `survivor soldier`, and click **Generate**.
2. Go to **2. 🦴 Rig & IK** — it's already pre-rigged! Toggle **🔥 Weight Heatmap** to verify limb weights, or toggle **🦾 2-Bone IK** to test dragging hands/feet.
3. Go to **3. 🎬 Animate**, prompt `fast sprint run cycle`, and click **🎬 Animate**. You get a looping `.gif` + horizontal sprite sheet PNG + 2D normal map ready for Godot/Unity/HTML5!

---

## 11. CLI & Standalone Desktop `.exe` Packaging

- **CLI:**
  ```powershell
  cd path\to\codeforge
  python cli.py "tactical silenced pistol 3d"
  python cli.py "rusty bloody metal floor plate PBR 1024"
  ```
- **Build Standalone `.exe`:** Run `packaging\BUILD_EXE.bat` (requires `pip install pyinstaller`) to package CodeForge Studio into a distributable desktop app in `dist\CodeForgeStudio\`.
