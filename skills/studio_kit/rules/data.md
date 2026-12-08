<!-- words: config data json table tuning balance values -->
# Rules: data and tuning files
- Valid JSON or a Luau module returning a table; snake_case keys; every number has a comment or a nearby doc line
  saying its unit (seconds, metres, per second).
- Optional fields get defaults in code; a missing field must not crash the game.
- No orphan entries: everything in the data is used by a script.
