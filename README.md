# CodeForge Studio: game assets and playable levels, made on your own PC

<!-- Showcase: replace the placeholder files in docs/media/ with real captures (see docs/media/CAPTURE_GUIDE.md). -->
<p align="center">
  <img src="docs/media/demo-overview.gif" alt="CodeForge Studio overview: generate assets, build a survival map in Map Maker, send it to the native engine and playtest" width="860" />
</p>

| Studio generator | Map Maker | Native 3D editor |
|---|---|---|
| ![CodeForge Studio Generate tab with prompt, seed lock, preview and asset gallery](docs/media/studio-generator.png) | ![Map Maker editing a wave-survival level with doors, wall buys, perks and a Send to Native 3D Engine button](docs/media/map-maker-survival.png) | ![CodeForge 3D Scene Editor with scene graph, viewport, inspector and Luau console](docs/media/bevy-3d-editor.png) |
| **Generate** 2D/3D assets, PBR textures, sprites, audio and rigs — with a reproducible seed. | Lay out brushes, assets, doors, spawners and game logic, then play in the browser. | Edit native scenes and send a finished Map Maker level straight to Bevy + Rapier3D + Luau. |

> The four files above are labelled placeholders so the README never shows a broken image. Capture specs and a
> step-by-step checklist are in [`docs/media/CAPTURE_GUIDE.md`](docs/media/CAPTURE_GUIDE.md).

CodeForge makes the assets a game needs (3D models, PBR textures, sprites, tilesets, sound effects, rigs and animations)
and builds playable levels from them with its **Map Maker**. Everything runs locally. There are no cloud services and no
accounts.

It works on its own with built-in procedural generators. Connect **any local AI** and it can also write custom assets
from your descriptions. The same studio ships a native **Rust + Bevy** game engine, a Map Maker converter, an MCP server
for AI coding agents, and a Rust server front door.

## Download & install (Windows — no Python needed)

Grab the newest **`CodeForgeStudio-<version>-win-x64.zip`** from the
[GitHub Releases](https://github.com/tedstevens024/codeforge-studio/releases) page:

1. Extract the zip to any folder your user account can write to (for example `C:\Users\you\CodeForgeStudio`).
2. Double-click **`CodeForgeStudio.exe`**.
3. Your browser opens at `http://127.0.0.1:8787` — the studio is ready.

The package is fully self-contained: the **Rust** server front door (70 natively ported API routes),
an embedded Python backend runtime, and the native **Bevy** game engine. Nothing else is installed —
no Python, no pip, no Rust toolchain. Your generated assets, levels and AI settings stay inside the
extracted folder (`output\`, `levels\`, `ai_settings.json`); delete the folder to uninstall.

The launcher picks a free port automatically, so several copies can run side by side. Close the
console window (or press Ctrl+C in it) to stop the studio.

**Build the package yourself** (Windows, needs cargo + Python):

```
python -m pip install pyinstaller
cargo build --release --manifest-path rust/app/Cargo.toml
cargo build --release                      # inside engine/ — or drop a Releases engine exe into engine/
python packaging/build_studio_release.py 1.0.0
python packaging/smoke_test_dist.py        # verifies the zip end to end
```

## Quick start (Windows, from source)

1. Install **Python 3.10 or newer** from python.org. During setup, tick **"Add python.exe to PATH"**.
2. Double-click **`START_GENERATOR.bat`**.
   - The first run installs the Python packages it needs. This takes about a minute.
   - The studio then opens in your browser at `http://127.0.0.1:8787`.
3. The **setup wizard** appears the first time. It finds your local AI, checks for Blender, and offers a short tour.

Keep the black window open while you use CodeForge. Close it to stop the studio.

**Other systems or manual start:**

```
python -m pip install -r requirements.txt
python server.py              # add --port 9000 to use another port
```

**Rust front door:** `START_CODEFORGE_RUST.bat` starts the Rust (`axum`) server, which serves the ported API units
directly and forwards still-unported routes to the Python server. See [`docs/dev/PORT_STATUS.md`](docs/dev/PORT_STATUS.md)
for the current list of ported units and remaining Python fallbacks.

## Showcase

- **`demo-overview.gif`** — a short tour from prompt to playable level.
- **`studio-generator.png`** — the Generate tab with a locked seed, preview, gallery and recipe strip.
- **`map-maker-survival.png`** — a wave-survival map with the **🚀 Send to Native 3D Engine** action.
- **`bevy-3d-editor.png`** — the 3D Scene Editor with scene graph, viewport, inspector and Luau console.

To replace the placeholders, follow [`docs/media/CAPTURE_GUIDE.md`](docs/media/CAPTURE_GUIDE.md). The README paths stay
the same, so no Markdown edits are needed.

## Connect a local AI

CodeForge works with any server that offers an OpenAI-compatible `/v1/chat/completions` endpoint:

| AI app | Usual address | How to start it |
|---|---|---|
| Ollama | `127.0.0.1:11434` | Install Ollama, then run `ollama pull qwen2.5-coder:7b` |
| LM Studio | `127.0.0.1:1234` | Developer tab: load a model, then press **Start Server** |
| llama.cpp | `127.0.0.1:8080` | `llama-server -m model.gguf --port 8080` |
| KoboldCpp | `127.0.0.1:5001` | Run koboldcpp with your model |
| Jan | `127.0.0.1:1337` | Settings > Local API Server |
| vLLM | `127.0.0.1:8000` | `vllm serve <model>` |
| text-generation-webui | `127.0.0.1:5000` | Start it with `--api` |
| LocalAI / GPT4All | `8080` / `4891` | Enable the local API server |

1. Start your AI app.
2. In CodeForge, click **⚙ AI** in the top bar and press **🔍 Scan this PC**.
3. Click the server it finds, pick a model, press **Test**, then **Save**.

You can also type any address, including another PC on your home network (for example `192.168.1.20:11434`). Add an
API key under **More options** if your server needs one.

- **Model choice:** a coding model works best. Qwen2.5-Coder 7B is a good start; 14B or larger gives better results.
- **Model "auto":** CodeForge uses the first model the server lists.
- **Server quirks:** CodeForge adapts on its own. For example, it switches off "thinking" output on llama.cpp and leaves
  out JSON mode where a server rejects it.

## Blender (optional)

With the free Blender installed, CodeForge adds a higher-detail 3D pipeline with baked textures and automatic rigging.
It finds Blender in the usual install folders. To point it at a specific copy, set the `CODEFORGE_BLENDER` environment
variable to the path of `blender.exe`.

## What you can make

- **3D models (`.glb` + `.obj`):** weapons, characters and zombies (rigged, with animations), props, vehicles,
  buildings and foliage.
- **Seamless PBR textures:** diffuse, normal, roughness, bump and AO maps.
- **2D sprites, icons, decals and HUD pieces:** transparent PNG, with pixel-art mode.
- **Tilesets, skyboxes, sound effects and music.**
- **Rigging and animation:** 2D and 3D, with keyframe clips written by the AI or made procedurally.
- **Map Maker** (**🗺 Map Maker** button, or `/levels`):
  - Place your assets, walls, floors, doors, lights and gameplay pieces to build levels.
  - Includes a ready-made wave-survival mode: zombie windows, buyable doors, wall weapons, perks, a mystery crate,
    power and traps.
  - Press Play to test a level in the browser.
  - Export a level as a standalone game folder, or send it to the native engine (below).

## Deterministic seeds and recipe versioning

Every asset is reproducible:

- **Seed everywhere.** All generators accept an optional integer seed. Pass `--seed 42` on the command line, write
  `seed: 42` in a prompt, type it in the Studio's **Seed** field, or send `seed` to `/api/generate`. When you leave it
  empty, CodeForge generates a seed and saves it in `recipe.json` (`spec.seed` and a top-level `seed`).
- **Same seed, same asset.** Re-running a recipe with its saved seed produces the same output.
- **Lock Seed & Tweak.** Switch on **Lock Seed & Tweak** in the generator panel to keep the base seed while you refine
  prompts, styles or variants. The UI shows a **seed badge** on preview cards and in recipe details so you can see and
  copy the seed behind any asset.
- **Versioned tweaks.** Each `recipe.json` records a `version` and, for tweaks, variants and refinements, a
  `parent_recipe` pointing at the recipe it came from. Older recipe files without these fields still load; missing
  values are treated as version 1 with no parent.

```
python cli.py "pixel art medkit icon 64x64" --seed 42
python cli.py "rusty bloody metal floor plate PBR 1024" --seed 1337
```

## Low-VRAM mode (8 GB GPUs) and the GPU task queue

Heavy work (local AI calls, Blender bakes and native engine launches) goes through a **serialized GPU task queue** so
two jobs never fight for the same 8 GB of VRAM.

- **Low-VRAM Mode (8GB GPU)** is a toggle in the **⚙ AI** modal. Its state is saved in `ai_settings.json`
  (`low_vram_mode`). With it on:
  - AI generation, Blender runs and engine launches are serialized, one at a time, through the GPU queue.
  - Blender bakes use lighter, safer settings (lower samples and texture budget) to avoid out-of-memory crashes.
  - Ollama requests include `keep_alive: 0` so the model is unloaded as soon as the job finishes.
- **Queue status** is shown in the Studio's top status pill (and exposed at `GET /api/gpu-queue/status`), so you can see
  what is running, what is waiting and whether the GPU is busy.
- **Custom unload hook (optional).** Under **More options** in the AI modal you can enter an unload webhook URL or a
  local unload command (`unload_webhook`, `unload_command`). CodeForge calls it after a batch finishes, which is handy
  for scripts that free VRAM or stop a backend you started yourself. You can also run it by hand with
  `POST /api/gpu-queue/unload`.

## Map Maker to native 3D engine

The **🚀 Send to Native 3D Engine** button in Map Maker translates the open level into a native CodeForge scene and a
companion Luau survival script:

- **Input:** `levels/<name>.level.json` (the Map Maker `codeforge-level` format).
- **Scene:** `scenes/<name>.json` matching the Rust engine's serde schema — sun/sky/fog, ground, every brush shape
  (walls, floors, ramps, stairs, cylinders, pillars), library `.glb` props with PBR textures, lamps (with flicker),
  ambient sounds, closed buyable doors, and invisible markers for every gameplay entity.
- **Gameplay data:** `assets/data/<name>_gameplay.json` — rules, zones, weapons, enemies and per-entity metadata the
  script reads with `cf.load_json`. Every referenced library file is copied into the workspace `assets/` folder and
  its paths rewritten for the engine.
- **Script:** `scripts/<name>_survival.lua` using the real `cf.*` API documented in
  [`skills/unified_engine.md`](skills/unified_engine.md): rounds with scaling zombie health, boarded zombie windows
  with runner chance, chase pathfinding, hitscan shooting with spread/pellets/headshots, points and power-up drops,
  buyable doors + zone unlocking, wall weapons, perks, mystery crate, power switch, overcharger, shock traps, ammo
  crates, extraction win, health regen, second wind, HUD, game-over/victory and restart.
- **Same converter from code:**
  - Python: `from generators.level_to_bevy import convert_level_to_bevy`
  - CLI: `python cli.py to-bevy blackwater_mill` (optional `--scene NAME`, `--no-script`)
  - HTTP: `POST /api/levels/{name}/to-native` (body `{}` or `{"write_script": false}`)
  - Copilot: the `engine_import_map {level_name}` action
  - MCP: the `convert_level_to_bevy` tool (below)
- Verified by `tests/test_level_to_bevy.py`, including a real engine `--headless-test` + `--lua-smoke` run of the
  converted scene on a built starter map.

## MCP server (connect AI coding agents)

`tools/mcp_server.py` is a small, dependency-free **Model Context Protocol** server (JSON-RPC 2.0 over stdin/stdout,
standard library only). Point any MCP client at it to let an agent generate assets, list them, convert levels and export
assets into your game folder:

```json
{
  "mcpServers": {
    "codeforge-studio": {
      "command": "python",
      "args": ["C:/path/to/codeforge-studio/tools/mcp_server.py"]
    }
  }
}
```

Tools exposed:

| Tool | What it does |
|---|---|
| `generate_game_asset` | Generate an asset from `prompt` with optional `asset_type`, `seed`, `resolution` and `engine`; returns file paths and the recipe. |
| `list_generated_assets` | List generated assets with optional category filter and limit. |
| `convert_level_to_bevy` | Convert a Map Maker level into a native scene + Luau survival script. |
| `export_asset_to_game` | Export a generated asset into a game folder with an optional engine preset. |

Try it by hand with `python tools/mcp_server.py` (send JSON-RPC lines on stdin), or run `pytest tests/test_mcp_server.py`.

## Native game engine (Rust + Bevy)

The **⚡ Engine** tab and the **🚀 3D Editor** build real desktop games. They run on CodeForge's own engine in `engine/`:
Bevy 0.20 for rendering, Rapier3D for physics, Luau for game scripts and WGSL for shaders.

- Scenes are JSON files (`scenes/*.json`) and game code is Lua (`scripts/*.lua`). Scripts reload while the game runs.
- Graphics presets go from low to ultra and cover FXAA, SMAA and TAA, SSAO, screen-space reflections, depth of field,
  motion blur, volumetric fog, bloom, tonemapping, shadow quality and draw distance.
- Gameplay: physics bodies and joints, raycasts, pathfinding, skeletal animation, spatial audio, UI, keyboard, mouse and
  gamepad input, and save data.
- Press **F3** in a game to see FPS. `codeforge_engine --scene scenes/x.json --bench-fps 10` measures CPU and GPU time.
- **Export** writes a standalone game folder (the release engine plus your scenes, scripts and assets).

The full Lua API is in `skills/unified_engine.md`. A comparison with Bevy and Fyrox is in `docs/FEATURE_PARITY.md`.

### Engine releases and prebuilt binaries

Two ways to get `codeforge_engine.exe` without a local Rust toolchain:

- **GitHub Releases.** The **Engine Release** workflow (`.github/workflows/release-engine.yml`) runs on every `v*` tag
  and can be started by hand from the Actions tab. It builds the release engine on Windows
  (`x86_64-pc-windows-msvc`) and Linux (`x86_64-unknown-linux-gnu`), then attaches
  `codeforge-engine-windows-x86_64.zip` and `codeforge-engine-linux-x86_64.tar.gz` to the GitHub Release. Each archive
  contains the engine binary plus the runtime `engine/assets/` files it needs.
- **Prebuilt fallback in the Studio.** Standalone game export checks for a prebuilt `codeforge_engine.exe` first
  (in `engine/` and via `CODEFORGE_ENGINE_BIN`). If one is present, export copies it straight into the game folder and
  never calls Cargo or needs `rustup`. Only when no prebuilt binary exists does CodeForge build the engine from source
  with `cargo build --release` in `engine/`.

**Building from source:** install Rust (https://rustup.rs). The Studio's **🔄 Updates** panel builds it, or run
`cargo build --release` in `engine/`. The first build takes several minutes.

## Command line

```
python cli.py "rusty bloody metal floor plate PBR 1024"
python cli.py "heavy toxic zombie brute 3d" --seed 42
python cli.py "pixel art medkit icon 64x64"
python cli.py "tactical suppressed shotgun 3d" --export --game-dir "D:/my_game"
python cli.py convert-level blackwater_mill
```

## Where your files go

| Folder | Contents |
|---|---|
| `output/` | Every generated asset, with its versioned `recipe.json` (seed, version, parent_recipe) |
| `levels/` | Your Map Maker levels |
| `scenes/` | Native engine scenes, including levels sent from Map Maker |
| `scripts/` | Luau scripts, including generated `<level>_survival.lua` companions |
| `ai_settings.json` | Your AI connection and Low-VRAM / unload settings (created on first run, never shared) |

To send assets to a game, use **Export to Game Folder** and choose the game's folder. CodeForge files each asset into a
sensible subfolder, such as `models/` or `textures/`.

## Troubleshooting

- **"AI Offline":** make sure your AI app is running and its server is switched on, then click the AI status pill in the
  top bar to check again. Open **⚙ AI** and press **Scan** to check that CodeForge can see it.
- **"AI loading...":** the server is still loading its model. Wait a moment.
- **Generation is slow:** local models need time. Smaller models are faster. Close other programs that use the GPU, or
  turn on **Low-VRAM Mode (8GB GPU)** in the AI modal.
- **Out of memory during Blender bakes:** enable **Low-VRAM Mode (8GB GPU)** and run one job at a time; the queue
  serializes heavy work and uses safer bake settings.
- **Port 8787 is busy:** start with `python server.py --port 9000`, or set the `CODEFORGE_PORT` environment variable.
- **Engine export says the binary is missing:** download the Windows engine archive from the GitHub Releases page and
  put `codeforge_engine.exe` under `engine/`, set `CODEFORGE_ENGINE_BIN` to its path, or install Rust and let CodeForge
  build it once.
- **Errors** are written to `codeforge_errors.log` in this folder.

## Contributing

Bug reports and pull requests are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md).

- Upgrade log: [`docs/dev/UPGRADE_PROGRESS.md`](docs/dev/UPGRADE_PROGRESS.md)
- Rust port status: [`docs/dev/PORT_STATUS.md`](docs/dev/PORT_STATUS.md)
- Media capture guide: [`docs/media/CAPTURE_GUIDE.md`](docs/media/CAPTURE_GUIDE.md)

The rest of the developer notes live in `docs/dev/` and are excluded from public release copies by
`tools/prepare_release.py`.

## License

CodeForge Studio is free and open source under the MIT License (see `LICENSE`). Assets you generate are yours.
Third-party libraries in `web/vendor/` and the Rust crates keep their own licenses.
