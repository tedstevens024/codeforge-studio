<!-- words: soak long run memory leak stability crash after -->
# Workflow: soak test
Run engine_lua_smoke with many frames (3000-10000) and keys held; watch for errors that appear late, entity counts that
keep growing (spawning in on_update) and slowdowns. Report the frame where trouble started.
