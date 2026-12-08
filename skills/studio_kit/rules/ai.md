<!-- words: enemy ai zombie chase patrol pathfinding nav behaviour behavior -->
# Rules: enemy and NPC behaviour
- All AI numbers (sight range, attack range, speed, reaction time, cooldowns) in the CONFIG table.
- Telegraph attacks: a wind-up the player can see or hear before damage lands.
- Use a small state machine (idle, chase, attack, stagger, dead) and log state changes with cf.log while testing.
- Spread the work: not every enemy needs a raycast or a path every frame; stagger by index (`(frame + i) % 4 == 0`).
- Enemies of different kinds must ask different answers of the player (rusher, ranged, tank), see the genre sheet.
