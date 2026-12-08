<!-- words: rust bevy engine physics rapier main.rs crate -->
# Rules: engine code (Rust/Bevy)
- The engine never depends on gameplay: gameplay is Luau calling the `cf.*` API; Rust exposes features, not rules.
- No allocation in hot loops (per-frame systems, physics, rendering): reuse buffers and queries.
- Every new `cf.*` function gets: the Rust binding, a line in skills/unified_engine.md, a stub in the web player
  (or a warning in the web export), and a smoke-test line.
- Measure before and after an optimisation (frame time in the smoke report), and keep the numbers in the commit.
- Clean up what you spawn; a scene reload must not leak entities, sounds or UI.
- Degrade gracefully: a missing model, sound or shader logs a warning and keeps the game running.
