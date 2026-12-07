# 3D Models: PS2/PS3 Craft

## A. Blender `bpy` path (default when Blender is available): use the builders
Blender is Z-up, characters face −Y, guns point the muzzle to −Y, everything is grounded at Z = 0.

**Start from a builder. Never build a character, gun, vehicle or quadruped from raw boxes.**
| Asset | Start with | Then add |
|---|---|---|
| Zombie, soldier, knight, boss, any humanoid | `obj, vspec = build_ps2_humanoid(is_zombie=True/False)` | `build_ps2_armor_set(style=...)`, then `attach_to_socket(...)` |
| Pistol, rifle, SMG, shotgun, sniper | `obj, _ = build_ps2_weapon(kind=...)` | accessories on weapon sockets only |
| Desert Eagle / .50 / hand cannon | `obj, _ = build_ps2_weapon(kind="heavy_pistol")` | nothing, not even materials: it already has the stainless slide/frame, black stippled grip, black sights/hammer/trigger/safety, slotted muzzle brake, top rail and slanted serrations. The model kept adding grip_wrap/trigger boxes to recolour them; those lines are now cut out automatically |
| Sword, axe, knife, hammer | `obj, _ = build_ps2_melee(kind=...)` | nothing, or small `add_part` details |
| Dog, wolf, beast | `obj, _ = build_ps2_quadruped(kind=...)` | collar or spikes via sockets |
| Car, truck, tank | `obj, _ = build_ps2_vehicle(kind=...)` | roof rack, spoiler, turret via `add_part` |
| Bunker, house, tower | `obj, _ = build_ps2_building(kind=...)` | sandbags, signs via `add_part` |
| Tree, dead tree | `obj, _ = build_ps2_foliage(kind=...)` | |
| Crate, barrel, table, prop | build it yourself with `add_part` from the section C recipe | |

### Sockets
- Humanoid sockets: `pelvis, waist, chest, back, neck, head, helmet, face, shoulder_l/r, forearm_l/r, hand_l/r, hip_l/r, knee_l/r, boot_l/r`.
- Weapon sockets: `top_rail` (red dot, scope), `muzzle` (suppressor, compensator), `under_rail` (flashlight, laser, foregrip),
  `grip`, `mag_well` (extended magazine), `stock`, `side_l`, `side_r`, `rear`.
- Quadruped sockets: `head, neck, back, chest, tail`.
- A socket that does not exist raises an error. Humanoid sockets do NOT exist on guns, and props have no sockets at all.
- Colour words inside part names are not the gun's colour. "red dot sight" is a small optic on `top_rail`, "glowing red eyes" are only the eyes, "tritium night sights" are tiny dots. An "m4 with red dot sight" is a black/dark grey rifle: it once came out bright red. Likewise "shotgun with wooden stock" means wood stock and pump only, with a dark steel receiver and barrel: it once came out wood-brown from end to end. Gun names are not colours either: "Desert Eagle" is a brand, not desert-tan (it once came out gold); "stainless" means bright silver steel.
- Offsets and sizes are clamped to the asset's scale: pistol accessories ≤ 0.12 m, long-gun accessories ≤ 0.30 m.

### Weapons: the builder is already complete
`build_ps2_weapon` already makes the slide/receiver, barrel with a dark bore, sights, trigger and guard, grip and magazine.
**Do not rebuild them.** Only add what the prompt asks for. The sandbox now refuses code that calls `build_ps2_weapon` and then adds a barrel/receiver/stock/grip/magazine again: "pump shotgun with wooden stock" once got a second barrel, stock and magazine laid along Blender's Z (up) axis, which stood as vertical posts through the gun. Colours go in the prompt (wood stock, black receiver), not in new parts. A standalone gun has only weapon sockets (top_rail, muzzle, under_rail, grip, mag_well, stock, side_l, side_r, rear): never attach to hand_r/hand_l on a gun (a Desert Eagle got a grip box standing up through it). A material you make does nothing until a part uses it; the builder already colours the gun from the prompt. Never stack many copies of one part at the same spot (an M4 got a pile of "rings" cylinders at one point).
Good accessory sizes:
- Suppressor: cylinder r 0.016–0.02, length 0.12–0.18 (pistol) or r 0.02–0.025, length 0.18–0.25 (rifle), on `muzzle`, offset forward (−Y) by half its length.
- Red dot: box ~0.025×0.035×0.025 on `top_rail`. Rifle scope: cylinder r 0.018–0.022, length 0.22–0.32 on `top_rail`.
- Flashlight: cylinder r 0.012, length 0.05 on `under_rail`. Extended magazine: box ~0.026×0.03×0.06 on `mag_well`, offset down.

### Materials
`make_handcrafted_material(name, base_rgb, metallic, roughness, tex_kind, edge_wear, grime, bump_strength, emissive_rgb)`
- `tex_kind`: `metal` (gunmetal, armour), `wood` (stocks, crates), `leather` (grips, straps, polymer), `cloth` (uniforms), `skin`.
- Darkest albedo is ~40/255 sRGB (black paint, rubber, gunmetal): a texture that is mostly 0-20 renders as a black blob at night. Builds are auto-lifted to that floor; fix existing models with model_fix_material.
- Gunmetal [0.18,0.19,0.21] metallic 0.88 rough 0.3; polymer [0.11,0.115,0.125] metallic 0.1 rough 0.65;
  walnut [0.32,0.18,0.09] rough 0.7; olive drab [0.33,0.36,0.22] rough 0.85; zombie skin [0.42,0.48,0.36] rough 0.8.
- Emissive only for things that glow (eyes, sights, lights, toxic cores). Keep it small.

### Never do
- Never call export, bake, render, or Smart UV. The host runner does all of that.
- Never call `obj.data.materials.extend(...)`; use `.append(m)`.
- Keep scripts 30–90 lines.

## B. MeshBuilder path (no Blender): glTF axes, Y-up
`mb.add_material`, `mb.add_box`, `mb.add_cylinder`, `mb.add_sphere(noise_amp=...)`, `mb.add_lathe(profile)`.
- Y-up, ground at Y=0, characters face +Z, guns point the muzzle to −Z with the grip down (−Y).
- Use `add_lathe` for round things (barrels, bottles, vases, gun barrels with a muzzle lip, lamp shades).
- Use `noise_amp` 0.02–0.06 on organic spheres (heads, rocks, muscles) so they don't look like perfect balls.
- Use `taper_top` on boxes for stocks, blades, tapered limbs, and roofs.
- Build hollow-looking openings with a dark inset part (bore, ejection port, window) rather than true holes.

## C. Props from scratch: worked recipe for a wooden supply crate (Blender, Z-up; tested, renders correctly)
`add_part(name, kind, size, loc, rot_deg=..., mat=..., bevel_w=...)`: a box `size` is the FULL (x width, y depth, z height),
`loc` is the CENTRE, Z is up, the ground is Z = 0. A flat panel is thin along the axis it faces: a side plank facing Y is
`(w, 0.02, h)`, a lid plank facing up is `(w, d, 0.02)`. Start with ONE solid core box: every other piece must touch it,
or it is pulled onto the body as a floating part.
```python
mw = make_handcrafted_material("crate_wood", base_rgb=[0.36, 0.23, 0.12], metallic=0.0, roughness=0.85, tex_kind="wood", edge_wear=0.6, grime=0.6, bump_strength=0.5)
mm = make_handcrafted_material("crate_metal", base_rgb=[0.2, 0.21, 0.23], metallic=0.85, roughness=0.4, tex_kind="metal", edge_wear=0.8, grime=0.5, bump_strength=0.4)
S = 0.8
h = S / 2                     # crate is S wide, sits on Z = 0, centre at Z = h
add_part("Core", "box", (S - 0.04, S - 0.04, S - 0.04), (0, 0, h), mat=mw, bevel_w=0.004)  # solid body: nothing floats
n = 5
ph = (S - 0.1) / n
for i in range(n):            # planks: always THIN along the face's normal axis
    z = 0.05 + ph * (i + 0.5)
    for sg in (-1, 1):
        add_part(f"PlankY{i}{sg}", "box", (S - 0.1, 0.02, ph - 0.006), (0, sg * (h - 0.02), z), mat=mw, bevel_w=0.003)
        add_part(f"PlankX{i}{sg}", "box", (0.02, S - 0.1, ph - 0.006), (sg * (h - 0.02), 0, z), mat=mw, bevel_w=0.003)
    add_part(f"Lid{i}", "box", (S - 0.1, ph - 0.006, 0.02), (0, -h + 0.05 + ph * (i + 0.5), S - 0.02), mat=mw, bevel_w=0.003)
for sx in (-1, 1):            # 4 vertical corner posts
    for sy in (-1, 1):
        add_part(f"Post{sx}{sy}", "box", (0.06, 0.06, S), (sx * (h - 0.03), sy * (h - 0.03), h), mat=mw, bevel_w=0.005)
for k, z in enumerate((0.03, S - 0.03)):   # bottom and top frame rings
    for sg in (-1, 1):
        add_part(f"RailY{k}{sg}", "box", (S, 0.06, 0.06), (0, sg * (h - 0.03), z), mat=mw, bevel_w=0.005)
        add_part(f"RailX{k}{sg}", "box", (0.06, S, 0.06), (sg * (h - 0.03), 0, z), mat=mw, bevel_w=0.005)
for sg in (-1, 1):            # diagonal brace on front and back: lies in the XZ plane, so rotate about Y
    add_part(f"Brace{sg}", "box", ((S - 0.12) * 1.36, 0.024, 0.07), (0, sg * (h - 0.004), h), rot_deg=(0, 45, 0), mat=mw, bevel_w=0.004)
for sx in (-1, 1):            # 8 metal corner brackets
    for sy in (-1, 1):
        for k, z in enumerate((0.045, S - 0.045)):
            add_part(f"Bracket{sx}{sy}{k}", "box", (0.1, 0.1, 0.1), (sx * (h - 0.025), sy * (h - 0.025), z), mat=mm, bevel_w=0.006)
for sx in (-1, 1):            # rope-style metal handles on the left and right sides
    add_part(f"Handle{sx}", "cylinder", (0.015, 0.16), (sx * (h + 0.01), 0, S * 0.7), rot_deg=(90, 0, 0), mat=mm, bevel_w=0.002, segs=10)
```
Adapt it: change `S` and the plank count, and swap materials for a metal ammo crate (no planks, ribs instead).
The same thinking applies to every prop: a solid core, then real parts (frame, panels, hardware, detail), each touching the core.

## D. Poly budgets (PS2 → PS3)
| Asset | PS2 tris | PS3 tris |
|---|---|---|
| Hero character | 3–6k | 10–20k |
| Enemy / zombie | 2–4k | 6–12k |
| First-person gun | 1.5–4k | 6–15k |
| Prop (crate, barrel) | 150–600 | 800–2.5k |
| Vehicle | 3–6k | 15–30k |
Spend polygons on the silhouette (cylinder segments 12–24 where the outline curves) and save them on flat faces.


## Learned From Live Studio Audits (NEVER Repeat These Mistakes)
- **DEADLINE game-test lessons (2026-12-06):**
  - Metallic is PER PART: bare steel/brass/chrome 0.8-0.9, painted metal 0.3-0.5, polymer/wood/cloth/skin/rubber 0.0-0.15. Never give a whole gun one value (a 0.52 grip+stock rendered washed-out white in-game).
  - Glowing parts (eyes, sights, lasers, lamps) need `emissive_rgb` so they survive the bake.
  - Real-world metres, base on the ground (min Z = 0), centred on X/Y: pistol 0.20 long, rifle/shotgun 1.0-1.1, human 1.8, boss 2.3-2.6, door 2.1, car 4.4x1.8x1.4, pickup 5.3x1.9x1.8, house 6-8 wide.
  - Make the BODY the biggest part (or set `_MAIN_BODY_OBJ`): the join keeps its pivot/name; a roof-as-body put a gas station's pivot 4.1 m up.
  - Same archetype, different prompt = different silhouette: truck has cab + cargo bed (not a sedan), store has a glass front + sign (not a house), boss/juggernaut bigger + bulkier than walkers.
- **Do NOT duplicate `build_ps2_armor_set()`:** `build_ps2_armor_set(style="tactical")` ALREADY builds the helmet, visor, chest plate, shoulders, belt, knee pads, and boots. Never slap extra `attach_to_socket("head"/"chest"/"boot_l"/"boot_r")` spheres or boxes on top — it creates marshmallow heads and giant boot blocks.
- **Tattered Zombies Are NOT Armored Soldiers:** Never call `build_ps2_armor_set()` on a tattered/horror/civilian zombie unless the prompt explicitly asks for an *armored* or *SWAT* zombie. Never cover glowing zombie eyes with a visor box.
- **Held Weapons:** When a humanoid holds a rifle/pistol, `build_ps2_weapon(kind=...)` automatically mounts into `hand_r` — never leave weapons at `(0,0,0)` on the floor between the boots.
- **Zero Disconnected Balloons / Floating Parts:** Weld limbs continuously, keep rails/sights/trigger guards 100% flush, consolidate to 3-6 PBR materials with readable value contrast (avoid muddy near-black silhouettes), and prefix rigid moving parts (`slide_`, `mag_`, `trigger_`, `rifle_`, `helmet_`) for 100% rigid bone binding.
- **FPS Viewmodel Weapons & Iron Sights (ADS-Ready):**
  - Always build barrels, receivers, rear sight posts, and front sight beads **symmetrically on `X = 0.0`**. Never center an FPS viewmodel by `Box3.getCenter().x` in the game engine if a side bolt handle or ejection port sticks out — keep `X = 0` so ADS iron sights align pixel-perfectly with the crosshair!
  - **Shotguns NEVER get sniper scopes:** Use dual rear ghost-ring posts (`RearSightPost` at `x = ±0.010`) + glowing tritium front bead (`FrontBead` at `x = 0`) unless the prompt explicitly says `"sniper"`.
  - **Drop the shotgun/rifle stock comb downward** (`rot_deg=(-12, 0, 0)`, `z = 0.028`) so the rear buttstock never blocks the ADS sight picture.
  - **First-Person Gloved Hands:** Include `"fps viewmodel with hands"` in the prompt (or call `build_ps2_fps_hands("pistol"|"shotgun")`) to attach olive-sleeved forearms + gloved hands cleanly below the sightline.
- **Props & Environment Kits:** Use `build_ps2_prop(kind="barrel"|"crate"|"medkit"|"ammo_box"|"grenade"|"streetlight"|"dumpster"|"hydrant"|"barrier"|"bench"|"traffic_light"|"turret")`, `build_ps2_building(kind="bunker"|"watchtower"|"store"|"house"|"gas_station")` (`"store"`/`"house"` = hollow explorable interiors with 2.2m open doorways; `"gas_station"` = walk-through canopy + fuel pumps), `build_ps2_vehicle(kind="car"|"police"|"ambulance"|"truck"|"tank"|"helicopter")`, and `build_ps2_foliage(kind="tree"|"dead_tree")` for fast, beveled, Cycles-baked living city environments.
- **FPS Melee Weapons:** `build_ps2_melee(kind="knife"|"sword"|"axe")` auto-attaches a gloved FPS right hand when `"fps viewmodel with hands"` is in the prompt.
- **Quadrupeds / Beasts / Hellhounds:** `build_ps2_quadruped(kind="hound")` ALREADY includes glowing eyes, ears, fangs, and spine spikes — NEVER attach duplicate eye spheres onto `"head"`.
- **VRAM Co-Op Rule:** When a local LLM shares the GPU (VRAM ≥ 85%), CodeForge automatically uses CPU Cycles baking so the LLM never OOMs or stalls.

## v11 Multi-Part Moving Nodes (Rotors, Turrets, Doors)
- When building helicopters, turrets, or vehicles with moving parts in Blender, NEVER join the moving part into the static body!
- Join the moving sub-assembly (e.g., `MainRotor` blades + hub cap, or `TailRotor` blades), apply transforms at `(0, 0, 0)`, then parent it to `HeliBody` and set `.location` to the exact hub pivot coordinates.
- Always keyframe a seamless 360-degree linear loop (`1 -> 13 -> 25`) so the exported `.glb` has both named child nodes AND a built-in looping clip.
