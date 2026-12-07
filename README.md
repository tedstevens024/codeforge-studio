# CodeForge Studio: game assets and playable levels, made on your own PC

CodeForge makes the assets a game needs (3D models, PBR textures, sprites, tilesets, sound effects, rigs and animations) and builds playable levels from them with its **Map Maker**. Everything runs locally. There are no cloud services and no accounts.

It works on its own with built-in procedural generators. Connect **any local AI** and it can also write custom assets from your descriptions.

## Quick start (Windows)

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

You can also type any address, including another PC on your home network (for example `192.168.1.20:11434`). Add an API key under **More options** if your server needs one.

- **Model choice:** a coding model works best. Qwen2.5-Coder 7B is a good start; 14B or larger gives better results.
- **Model "auto":** CodeForge uses the first model the server lists.
- **Server quirks:** CodeForge adapts on its own. For example, it switches off "thinking" output on llama.cpp and leaves out JSON mode where a server rejects it.

## Blender (optional)

With the free Blender installed, CodeForge adds a higher-detail 3D pipeline with baked textures and automatic rigging. It finds Blender in the usual install folders. To point it at a specific copy, set the `CODEFORGE_BLENDER` environment variable to the path of `blender.exe`.

## What you can make

- **3D models (`.glb` + `.obj`):** weapons, characters and zombies (rigged, with animations), props, vehicles, buildings and foliage.
- **Seamless PBR textures:** diffuse, normal, roughness, bump and AO maps.
- **2D sprites, icons, decals and HUD pieces:** transparent PNG, with pixel-art mode.
- **Tilesets, skyboxes, sound effects and music.**
- **Rigging and animation:** 2D and 3D, with keyframe clips written by the AI or made procedurally.
- **Map Maker** (**🗺 Map Maker** button, or `/levels`):
  - Place your assets, walls, floors, doors, lights and gameplay pieces to build levels.
  - Includes a ready-made wave-survival mode: zombie windows, buyable doors, wall weapons, perks, a mystery crate, power and traps.
  - Press Play to test a level in the browser.
  - Export a level as a standalone game folder.

## Native game engine (Rust + Bevy)

The **⚡ Engine** tab and the **🚀 3D Editor** build real desktop games. They run on CodeForge's own engine in `engine/`:
Bevy 0.20 for rendering, Rapier3D for physics, Lua 5.5 for game scripts and WGSL for shaders.

- Scenes are JSON files (`scenes/*.json`) and game code is Lua (`scripts/*.lua`). Scripts reload while the game runs.
- Graphics presets go from low to ultra and cover FXAA, SMAA and TAA, SSAO, screen-space reflections, depth of field,
  motion blur, volumetric fog, bloom, tonemapping, shadow quality and draw distance.
- Gameplay: physics bodies and joints, raycasts, pathfinding, skeletal animation, spatial audio, UI, keyboard, mouse and
  gamepad input, and save data.
- Press **F3** in a game to see FPS. `codeforge_engine --scene scenes/x.json --bench-fps 10` measures CPU and GPU time.
- **Export** writes a standalone game folder (the release engine plus your scenes, scripts and assets).

The full Lua API is in `skills/unified_engine.md`. A comparison with Bevy and Fyrox is in `docs/FEATURE_PARITY.md`.

**Building the engine:** install Rust (https://rustup.rs). The Studio's **🔄 Updates** panel builds it, or run
`cargo build --release` in `engine/`. The first build takes several minutes.

## Command line

```
python cli.py "rusty bloody metal floor plate PBR 1024"
python cli.py "heavy toxic zombie brute 3d"
python cli.py "pixel art medkit icon 64x64"
```

## Where your files go

| Folder | Contents |
|---|---|
| `output/` | Every generated asset, with its recipe (`recipe.json`) |
| `levels/` | Your Map Maker levels |
| `ai_settings.json` | Your AI connection (created on first run, never shared) |

To send assets to a game, use **Export to Game Folder** and choose the game's folder. CodeForge files each asset into a sensible subfolder, such as `models/` or `textures/`.

## Troubleshooting

- **"AI Offline":** make sure your AI app is running and its server is switched on, then click the AI status pill in the top bar to check again. Open **⚙ AI** and press **Scan** to check that CodeForge can see it.
- **"AI loading...":** the server is still loading its model. Wait a moment.
- **Generation is slow:** local models need time. Smaller models are faster. Close other programs that use the GPU.
- **Port 8787 is busy:** start with `python server.py --port 9000`, or set the `CODEFORGE_PORT` environment variable.
- **Errors** are written to `codeforge_errors.log` in this folder.

## Contributing

Bug reports and pull requests are welcome. See `CONTRIBUTING.md`.

## License

CodeForge Studio is free and open source under the MIT License (see `LICENSE`). Assets you generate are yours.
Third-party libraries in `web/vendor/` and the Rust crates keep their own licenses.
