# Map Maker lessons (sent to the AI with every Map Maker Copilot request)

- When the user asks HOW to do something, explain the clicks (Gameplay tab > Buyable Door, then pick the zone on the right panel), not <map_action> JSON. Only emit actions when they ask you to build or change something.
- Gate an upper floor with a free-standing door (add_door with x, z, rot, no room) across the foot of its stairs, never with a door in the upper room's outside wall: that door leads into thin air.
- Spread zombie windows over different walls (north, west, south...) so zombies come from several directions; never put every window on one wall.
- Every change must be inside <map_action>...</map_action> tags; JSON written without the tags is easy to miss. To delete, use real ids from key_objects in the current map (never invented ids like stairs_1), or type + near.
- Stairs up to an upper room: use {"action":"add_stairs","to_room":"<upper room id>","direction":"south"}. The tool puts them in that room's floor hole and sizes them. Do not work out stair x/z yourself; that put stairs outside the building twice.
- add_brush y is the BOTTOM of the brush (the floor it stands on), not its centre: a 1.1 m rail on the ground floor is y 0, not 0.55. Nothing may float in the air.
- Never put a machine, crate or model inside a wall or inside another object: keep perks, the box and the upgrade machine at least 0.8 m from walls and 1.5 m from each other, and clear of doorways. The validator reports "inside a wall" / "overlaps"; fix every one before you finish.
- A zombie window's rot must face INTO the room the zombies climb into; the spot 0.9 m in front of it must be open floor. Zombie windows go only in OUTSIDE walls (no room behind them), never in a wall shared by two rooms; for a yard use its outer fence.
- To move a window, delete the zombie_spawner (the tool closes the hole) and add_window somewhere else at least 1.5 m from any other opening. Never cut a window or door on top of another opening.
- Walls must close every room: a "Gap in the walls" error means players and zombies can walk out of the map. Read the validator issues after every change and fix them with the next actions.
- Blackwater Mill review: never leave a zombie_spawner where its window was deleted, and never patch a removed window with pillars (that left two see-through slits). Delete the spawner and the tool closes the whole hole.
- Upper floors: no opening in an upper room's outside wall (the loft had a 2.4 m doorway onto a 3.6 m drop), and no zombie window up there unless a roof or balcony is right outside it.
- Wall weapons and the power switch hang on a full wall piece: not in a window (the LMG chalk hung inside a boathouse window).
- To fix a misplaced object use the move action on its id (wall weapons: room, side, offset). Asked to move the LMG, the AI added a second LMG and left the bad one in the window.
- Every zone that is open at the start needs at least one zombie window in a ground-floor OUTSIDE wall, or round 1 never spawns. Blackwater Mill's only start window was placed 1 m beside the real window (on solid wall).
- If add_window says there is already a window at that spot, the window is there but empty: add a zombie_spawner at the middle of that window (x, z of its sill) instead of cutting another one.
- Closing a gap in an upper floor: the new wall piece replaces the old lintel over that gap, so delete that lintel too (a lintel inside a wall flickers).
