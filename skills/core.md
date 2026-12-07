# CodeForge Core Craft Rules (read for every task)

Target quality: **late PS2 to PS3 era** (think 2004–2010 shooters and survival horror). That means clear silhouettes,
believable real-world proportions, 3-tone shading or baked PBR, worn edges and grime, and motion with weight.
It does NOT mean blocky placeholders, random floating parts, flat single colours, or robotic linear motion.

## 1. How to answer
- Output ONLY the requested format (one ```python``` block, or one JSON object). No prose before or after.
- Use only the pre-injected names you were given. Never `import os`, `open()`, `eval`, `exec`, `getattr`. They are blocked.
- Short, correct code beats long, clever code. Aim for code that runs on the FIRST attempt.
- If you get an error message back, fix exactly that problem; don't rewrite everything.

## 2. Universal art rules
1. **Silhouette first (70/20/10):** 70% big readable primary shape, 20% secondary forms (pouches, rails, collars,
   planks, trims), 10% small focal details (eyes, rivets, sights, bolt heads, teeth).
2. **Real-world scale (metres):** humanoid 1.75–1.90; door 2.0×0.9; crate 0.6–1.0; barrel (oil drum) 0.88 tall, 0.29 radius;
   pistol 0.18–0.22 long; SMG 0.45–0.65; rifle/shotgun 0.85–1.05; sniper 1.1–1.25; sword 0.9–1.1; car 4.2×1.8×1.4.
3. **Nothing floats:** every part touches or sinks 1–3 cm into its parent. Check each part's position against its parent's
   size before you write it.
4. **Break symmetry a little:** one torn sleeve, a pouch on one hip, a dent, a 4–8° head tilt, uneven wear.
5. **Value contrast:** darker and dirtier toward the ground, lighter toward the top; dark crevices, bright worn edges.
6. **Material roughness:** polished metal/glass/wet blood 0.1–0.3; worn gunmetal/leather 0.35–0.55; cloth, concrete,
   wood, skin 0.7–0.95. Metallic is 0.8–1.0 for bare metal, 0–0.15 for everything else (paint, plastic, wood, skin).
7. **Limited palette:** 3–5 main colours per asset plus 1 accent. Avoid pure black (use ~0.05–0.12) and pure white.
8. **Respect the Style Bible and negative prompt.** If the user says "no blood", there is no blood anywhere.

## 3. Coordinate systems (memorise; most broken assets come from mixing these up)
| Environment | Up | Character faces | Gun muzzle points |
|---|---|---|---|
| MeshBuilder / exported glTF / animation tracks | +Y | +Z | −Z |
| Blender `bpy` scripts | +Z | −Y | −Y |
| 2D images (Pillow) | −Y (row 0 is the top) | camera | right (+X) for side-view |
