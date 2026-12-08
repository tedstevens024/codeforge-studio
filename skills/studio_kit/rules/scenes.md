<!-- words: scene json prefab entity spawn level map -->
# Rules: scene and prefab files (JSON)
- Scenes are JSON written by the Studio: read with engine_read_scene, change with engine_write_scene, keep every field
  you did not mean to change. Never invent asset paths: list them with engine_list_assets.
- Entity names are unique and snake_case; scripts find entities by name.
- After a scene change run engine_lua_smoke (and engine_screenshot when it changes what is seen).
