# Rust port: live status (read this first)

Whoever picks this up (Neon, Claude or anyone else): read this file, then `PORT_PLAN.md`. Update the "Now" and "Log" sections every time you stop.
The user's request (2026-12-07): port the ENTIRE CodeForge program (`D:\asset generator`) to Rust, 1:1, keeping every feature, function, option and tool, using https://github.com/erkamyaman/rust-anything. The port lives only in this folder (`D:\codeforge engine rust version`). Never build it inside `D:\asset generator`.

## Rules that carry over from CodeForge

- Never touch the user's running Studio on :8787. Test servers use another port, with scratch `CODEFORGE_OUTPUT_DIR`, `CODEFORGE_AI_SETTINGS` and `CODEFORGE_LEVELS_DIR`.
- Never call `/api/ai/launch` (it starts the user's launcher) or `/api/browse-folder` (it opens a native dialog), and never record them.
- `projects.json` and `skills/learned_wins.json` ignore `CODEFORGE_OUTPUT_DIR`. Check `git status` in `D:\asset generator` after any recording run and restore them.
- Cargo behind this machine's network: in bash run `export CARGO_HTTP_CHECK_REVOKE=false` (set `CARGO_HTTP_CAINFO` only if `$SSL_CERT_FILE` is set; an empty value breaks cargo). The engine builds offline with `cargo build --release --offline`.
- Downloads were approved by the user for this port (rust-anything and the crates the port needs).
- Commits end with `Co-Authored-By: <model> <noreply@anthropic.com>` when Claude makes them.

## Done

- [x] Web export finished in CodeForge first (commits 6e46811 and 40652d7 in `D:\asset generator`). Every test passes.
- [x] `PORT_PLAN.md`: inventory (150 routes in server.py, about 32k lines of Python, 14k lines of web JS/HTML kept as-is, the Rust engine already exists), crate layout and order.

## Now (2026-12-07, Claude)

- Installing rust-anything:
  - `cargo install rust-anything --locked` failed: the empty `CARGO_HTTP_CAINFO` broke it.
  - `npm i -g rust-anything` installs only a wrapper; it then needs the `rust-anything-win32-x64` package.
  - In progress: `npm i -g rust-anything-win32-x64`, falling back to cargo install with `CARGO_HTTP_CHECK_REVOKE=false` only.
  - Check with `rust-anything --version`.

## Next steps, in order

1. `rust-anything setup`, then `rust-anything doctor`, then `rust-anything analyze "D:\asset generator" > analyze.txt`. Save the output here.
2. Make the cargo workspace here (`Cargo.toml` with members under `crates/`). Copy `D:\asset generator\engine` to `crates/codeforge-engine` (leave out `target/`) and check it builds.
3. Write `crates/codeforge-server` (axum + tokio). It serves `web/` at `/static`, the output dir at `/output`, `/` = web/index.html, and forwards every other route to the Python server (`python server.py --port 8790`). This is the "front door". Alternatively use `rust-anything app front-door` if it fits a Python server.
4. Record: start the Python server on a scratch port with scratch env vars, then `rust-anything app record --http` driven by the existing `tests/*.py` plus one case per route (GET routes first). Store the recordings in this folder.
5. Port route groups, gating each with `app replay` at 100%: core (workspaces, settings, projects, library), then bridge (engine scene/export), then ai (local_ai, ai_copilot, map_copilot), then pipeline and ps2_blender (Blender script text must be byte-identical), then mesh and rig, then levels, then cli/tools.
6. `rust-anything obligations --check` must be empty. Then `app lift`. Then port the tests (`test_copilot_actions`, `test_ai_knows_everything`, `test_web_export`, `test_codeforge_engine`) so they run against the Rust server.

## Log

- 2026-12-07 Claude: plan written; rust-anything install started (see Now).
