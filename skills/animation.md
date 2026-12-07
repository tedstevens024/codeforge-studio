# Animation (JSON keyframe tracks)

Schema: `{"name": "snake_case", "duration": D, "fps": F, "loop": bool, "tracks": {"<bone>": [{"t": s, "rot": [rx,ry,rz], "pos": [dx,dy,dz]}]}}`
- `rot` = Euler degrees relative to the rest pose; `pos` = metres (3D) relative to the rest pose. 2D: rot `[0,0,deg]`, small pos.
- `t` in seconds from 0 to `duration`. The host interpolates with smooth curves at 30+ fps, so you only write the KEY poses.
- **Only animate bones that should move.** Use only names from the given skeleton. A pistol has no pump: never animate `pump` on a pistol.
- Loops: the last key must equal the first key exactly, at `t == duration`.

## 1. Principles that make it read as PS2/PS3 quality, not robotic
1. **Anticipation → action → follow-through → settle.** Before a strike, wind back; after it, overshoot slightly and settle.
2. **Snappy timing:** the fast part of a move is 1–3 frames (0.03–0.1 s), and the holds are long. Put a key exactly at each contact or impact.
3. **Overlap:** child bones lag their parents by 1–3 frames (the head lags the spine, the forearm lags the arm).
4. **Arcs:** limbs and guns move on curves. Add a small rotation as well as position on every translation.
5. **Weight:** heavy things accelerate slowly and stop hard; light things snap.
6. **Never move every bone the same amount at the same time.** That is the "robot" look.

## 2. Locomotion (humanoid bones: root, spine, neck, head, arm/forearm/hand_l/r, leg/shin/foot_l/r, finger bones)
- The studio already ships hand-made humanoid clips (idle, walk, run, zombie idle/walk/sprint, jump, shoot, reload, melee,
  hit react, death) with elbows, feet, neck and fingers. Only write a humanoid clip by hand when none of those fits.
- Feet roll: heel strike foot rx −10..−16, flat at contact, toe-off rx +25..+35. Forearms bend 10–30° walking, 80–100° running.
- The neck carries about 40% of any head turn. Fingers: relaxed 14°, run 28°, gun grip 68° (thumb 40°), fist 95°.
- Walk (1.0–1.2 s loop): keys at 0, 0.25, 0.5, 0.75, 1.0 × D. Legs ±22–28° opposite each other; shins bend 25–40° on the passing pose;
  arms swing opposite the legs ±12–18°; root bobs down on contact (0, 0.5) and up on passing (0.25, 0.75) by 0.03–0.05 m; spine counter-twists ±5°.
- Run/sprint (0.6–0.75 s): legs ±35–45°, shins up to 70°, forward lean 10–15° on the spine, bigger bob (0.06–0.08 m).
- Zombie shamble: uneven timing (one leg drags), spine leaned 12–20°, head tilted and lagging, arms raised forward 60–80°.
- Idle (2–3 s loop): breathing (spine ±1.5°), tiny weight shift (root ±0.01 m sideways), head looks around a few degrees.

## 3. Attacks and reactions
- Melee: 0 neutral → 0.3 wind-up (spine and arm back) → 0.45 strike (fast, overshoot) → 0.6 follow-through → 1.0 recover.
- Hit react: 0.05–0.1 s snap away from the hit, then 0.3–0.5 s ease back.
- Death: collapse in 3 beats: knees buckle → torso falls → final bounce or settle. Non-looping; end on the ground.

## 4. First-person weapons (bones: root, barrel, slide_bolt, pump, mag, trigger)
Axes: muzzle −Z, back toward the camera +Z, up +Y. Root `rx > 0` = muzzle climbs. Trigger `rx < 0` = pulled.
**Signs never change:** slide_bolt and pump move BACK = `pos[2]` POSITIVE (e.g. `[0, 0, 0.028]`), and return to 0. The magazine drops = `pos[1]` NEGATIVE (e.g. `[0, -0.15, 0]`). A negative slide z pushes the slide off the front of the gun.
Scale to the gun: pistol slide travel 0.025–0.03 m, rifle bolt 0.06–0.08 m, shotgun pump 0.08–0.12 m, magazine drop 0.1–0.2 m.
**Trigger pull:** rotate the trigger only (about −22° rx in 0.015 s), hold it while the slide cycles, then let it
return. Its pivot is the top of the blade, so the bottom swings back toward the grip. Never translate the trigger.
**Magazine:** drop it along the magazine's own axis (the mag bone, head to tail), not straight down, and bring the
fresh one back along the same line before the slide release. A dry fire clicks the trigger with the slide locked
back and never touches the magazine.
| Clip | Length | Keys |
|---|---|---|
| idle | 2.0 loop | root tiny sway ±0.5°, ±2 mm |
| equip | 0.6 | root from below and rotated (rx −55, rz 25, dy −0.2) → overshoot → rest; slide snaps forward at 0.6 |
| holster | 0.5 | reverse of equip, accelerating out |
| fire | 0.25 | 0.03 s: root rx +6..+10 (pistol) / +4..+6 (rifle), dz +0.015..0.02, slide back; 0.08 s: slide returns; 0.25: settle |
| fire_ads | 0.2 | like fire at ~55% strength |
| ads_in / ads_out | 0.25 | root moves to centre (dx −0.06, dy +0.03, dz +0.03) with a slight rotation overshoot |
| reload | 1.8 | 0.15 tilt (rz 30, ry −14) → 0.32 mag drops → 0.42 new mag rises → 0.55–0.58 mag seats (root bumps up 1 cm) → 0.78 return |
| reload_empty | 2.2 | as reload, slide starts locked back and releases at 0.72 |
| inspect | 2.5 | show left side (rz 55, ry −35), hold, show right side (rz −40, ry 30), hold, check chamber (slide back 40%) |
| walk / sprint | 1.0 / 0.7 loop | figure-eight bob; sprint tilts the gun down and inward (rx −18, ry 28, rz 30) |
| melee | 0.6 | wind back 0.3 → jab forward 0.45 (dz −0.1) → recover |
| dry_fire | 0.3 | trigger click only, slide stays back, tiny root twitch |
Shotgun fire adds a pump rack (0.45 → 0.62 back → 0.82 forward). Revolvers have no slide: animate `trigger` and `root` only.

## 5. Vehicles (root, wheel_fl/fr/bl/br) and props (root + lid or mid)
- Wheels spin about X, a whole number of turns per loop (0, −360°…), and steer on Y ±25° (front wheels only).
- Chassis: suspension bob ±0.02 m and roll ±2° (drive), roll ±6° plus counter-yaw ±12° (drift).
- Lid: open to −100° with a small bounce back to −95°. Doors and levers: overshoot and settle.


## Learned From Live Studio Audits (Game-Ready Animations)
- **Weapon Shooting Clips:** Always include trigger anticipation -> crisp peak recoil kick (`12-20°` on handgun root, `4-14°` on character spine/arms) + linear slide blowback (`-0.08` to `-0.12m` on `slide_bolt`) -> damped recovery.
- **Weapon Reload Clips:** Tilt weapon -> drop `mag` downward -> insert fresh `mag` -> rack `slide_bolt` -> return to aim.
- **Complete Packs:** Pack `idle`, `shoot`, `reload`, `draw` for weapons; `idle`, `walk`, `shoot`, `reload` for soldiers; `idle`, `shamble_walk`, `sprint`, `attack_1`, `attack_2` for zombies inside one `_animated.glb`.
- **Zombie Arm Bind Pose Rule (CRITICAL):** PS2/Blender zombies (`is_zombie=True`) are ALREADY modeled with their arms raised ~75–85° forward in bind pose! NEVER rotate `arm_l` / `arm_r` by `-70°` on `X` during `walk`/`shamble` (that stacks on top of bind pose and throws both hands straight up overhead in a V-pose!). Instead, oscillate `arm_l`/`arm_r` gently around bind pose (`rx` in `-12°..+12°`, `rz` in `-6°..+6°`) so the zombie reaches forward naturally toward the player.
- **Full 7-Clip Zombie/Character Animation Pack:** Always pack `idle`, `walk` (asymmetric drag-leg shamble), `sprint` (`zombie_sprint` frantic charge for runners & enraged bosses), `attack` (wind-up + lunge + recovery), `hit_react` (instant spine/head bullet flinch), `death` (knees buckle → collapse flat on ground, `loop=False`), and `roar` (chest heave + head thrown back howl) into one `_animated.glb`.
- **Full 4-Clip Mechanical Weapon Pack (`build_detailed_weapon_clips`):** Always pack `idle` (figure-8 breathing sway), `draw` (equip sweep + settle), `shoot` (weapon-specific: pistol slide blowback, shotgun 2-beat pump rack, rifle rapid bolt carrier, sniper 4-stage bolt lift/pull/push/lock), and `reload` (cant → drop `mag` → seat fresh `mag` → rack `slide_bolt`/`pump` → settle).

## Weapon Animation Rest Keys & Heavy Pistol Recoil (Learned & Verified)
- Every FPS weapon clip keys every moving bone (`slide_bolt`, `mag`, `trigger`, `pump`) at rest when unused, preventing a dropped magazine or locked slide from sticking when switching clips.
- `heavy_pistol` gets `15°` muzzle flip and `1.5×` recoil kick; `dry_fire` keeps `slide_bolt` forward (a locked-back slide cannot click).
- Use `attach_sound` with accurate durations (`weapon_fire` ~0.9s, `mag_or_shell_load` ~0.35s, `bolt_or_pump_rack` ~0.4s, `dry_fire` ~0.2s) wired into `<slug>_anim_events.json`.
