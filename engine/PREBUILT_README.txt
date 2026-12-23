CodeForge Engine - prebuilt native runtime (Rust + Bevy 0.20 + Rapier3D + Luau + WGSL)
=======================================================================================

This archive holds the compiled CodeForge game engine for one platform:

  codeforge_engine.exe   (Windows)  or  codeforge_engine   (Linux)
  assets/                runtime shaders and data the engine loads
  README.txt             this file

Install in CodeForge Studio
---------------------------
Extract the archive into the Studio's `engine/` folder so that `codeforge_engine.exe`
(or `codeforge_engine` on Linux) sits next to `engine/assets/`:

  engine/codeforge_engine.exe
  engine/assets/shaders/...

No Rust toolchain, Cargo or rustup is needed when a prebuilt binary is present. The
Studio's standalone game export copies this binary into the exported game folder and
writes PLAY_GAME.bat for you.

Use it from anywhere else
-------------------------
Extract the archive to any folder and point the CODEFORGE_ENGINE_BIN environment variable
at the binary (or at the folder that contains it):

  set CODEFORGE_ENGINE_BIN=D:\tools\codeforge-engine\codeforge_engine.exe

The Studio checks CODEFORGE_ENGINE_BIN first, then engine/codeforge_engine(.exe),
engine/bin/, engine/prebuilt/, and finally its own Cargo builds in engine/target/.

Run a game
----------
  codeforge_engine.exe --scene scenes\my_scene.json
  codeforge_engine.exe --scene scenes\my_scene.json --quality high

Check the install without opening a window
------------------------------------------
  codeforge_engine.exe --validate-wgsl assets/shaders/energy_shield.wgsl

Building from source instead: install Rust from https://rustup.rs, then run
`cargo build --release` in the engine/ folder.
