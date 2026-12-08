<!-- words: wgsl shader material post effect fragment vertex -->
# Rules: WGSL shaders
- Name files by purpose (`water_surface.wgsl`, `post_vignette.wgsl`); a comment at the top says what it is for.
- Uniforms have descriptive names; no magic numbers: name constants (`const FOAM_WIDTH: f32 = 0.08;`).
- Prefer `select`, `step`, `smoothstep`, `mix` over branches in fragment code; no texture reads inside loops.
- Keep it valid for naga AND the browser (WebGPU/WebGL2): no Rust-style `if` expressions, every function returns on
  every path, f32 literals written with a dot (`1.0`).
- Save with engine_write_wgsl; it is validated with naga before use. Test with engine_screenshot.
