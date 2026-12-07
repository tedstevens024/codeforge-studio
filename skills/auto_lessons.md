# Auto lessons (generated from the local model's recent failures; rewritten by distill)
_updated 2026-12-06 19:42_

## model_3d
- Build at real-world scale in metres: pistol ~0.2, rifle ~1.0, human 1.8, car 4.4 long, house 6-8 wide.
- Return plain valid Python only: close every ( [ { and quote, consistent 4-space indents, no markdown fences or prose inside the code.
- Avoid this recurring error: The prompt asks for yellow but almost none of the result is yellow (0% of the visible pixels). Give the main b
- Avoid this recurring error: Blocked attribute access: 'remove'

## animation
- Answer with ONE compact JSON object {"tracks": {bone: [{"t": s, "rot": [x,y,z]}]}} using only the listed bone names, nothing before or after it.

## map
- Leave no thin slits between wall pieces. To close a removed window, delete the zombie_spawner (the tool fills the whole hole) instead of adding pillars.
- Every start zone needs a zombie window in a ground-floor outside wall: add_window on a start room's outside wall (or a zombie_spawner in the middle of an empty window there).
- Use only texture words from the library list in the prompt; if none fits, leave texture empty and give a colour.

