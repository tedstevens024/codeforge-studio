# Seamless PBR Textures (NumPy)

Pre-injected: `np`, `math`, `rng`, `SIZE`, `gaussian_filter`, `tileable_fbm`, `tileable_voronoi`.
Assign float32 arrays in [0, 1]: `out_albedo` (SIZE, SIZE, 3), `out_height` (SIZE, SIZE), `out_rough` (SIZE, SIZE).

## 1. Seamless rules
- Only use `tileable_fbm(SIZE, base_freq, octaves, rng=rng)` and `tileable_voronoi(SIZE, cells, rng=rng)` for noise. They wrap.
- Integer `base_freq` and integer cell counts only. `gaussian_filter(x, sigma, mode="wrap")` (always `mode="wrap"`).
- Patterns built from coordinates must use whole repeats: `u = np.arange(SIZE)/SIZE`, then `np.sin(2*np.pi*k*u)` with integer k.
- Use `np.roll` for offsets (it wraps); never slice-and-pad.

## 2. Build in layers, the way a material artist does
1. **Structure** (the big pattern): bricks, planks, tiles, stones, panels. Make a cell/ID map first.
2. **Per-cell variation:** each brick/plank gets its own colour shift (±6–12% value, ±3% hue) and its own height offset.
3. **Surface detail:** macro FBM (base_freq 3–5) for broad discolouration, micro FBM (base_freq 16–32) for grain/pores.
4. **Edges and wear:** chipped edges (lower height and lighter colour along cell borders, broken up by noise).
5. **Weathering last:** dirt in the low areas (height < 0.35), moss or rust that grows FROM cracks and gaps outward, stains streaking downward.

## 3. Worked recipe: mossy cracked bricks (tested: runs first try and tiles seamlessly)
```python
u = np.arange(SIZE)[None, :] / SIZE
v = np.arange(SIZE)[:, None] / SIZE
rows, cols = 8, 4                                   # integer counts keep it seamless
row = np.floor(v * rows)
bx = (u * cols + 0.5 * (row % 2)) % cols            # brick-space x, offset every other row
fx = bx % 1.0
fy = (v * rows) % 1.0
brick_id = row * cols + np.floor(bx)
tint = (np.sin(brick_id * 12.9898 + 1.7) * 43758.5453) % 1.0      # stable random value per brick
grain = tileable_fbm(SIZE, base_freq=24, octaves=4, rng=rng)
broad = tileable_fbm(SIZE, base_freq=4, octaves=4, rng=rng)
joint = np.minimum(np.minimum(fx, 1 - fx) * 2.0, np.minimum(fy, 1 - fy))   # distance to the mortar joint
edge = np.clip((joint - 0.035) * 14.0 - 0.6 * (grain - 0.5), 0, 1)         # 0 in mortar, 1 inside the brick, chipped
f1, crack_d, _ = tileable_voronoi(SIZE, cells=6, rng=rng)
crack = (crack_d < 0.018) & (grain > 0.62) & (edge > 0.7)
height = np.clip(0.2 + 0.55 * edge + 0.15 * grain + 0.06 * tint - 0.25 * crack, 0, 1)
brick = np.array([0.46, 0.22, 0.15]) * (0.8 + 0.4 * tint[..., None]) * (0.85 + 0.3 * broad[..., None])
mortar = np.array([0.52, 0.50, 0.45]) * (0.85 + 0.3 * grain[..., None])
col = mortar * (1 - edge[..., None]) + brick * edge[..., None]
moss = np.clip((0.42 - height) * 3.0 + (broad - 0.55) * 1.5, 0, 1)        # grows in low mortar first
col = col * (1 - moss[..., None]) + np.array([0.22, 0.33, 0.11]) * (0.7 + 0.5 * grain[..., None]) * moss[..., None]
col = col * (1 - 0.6 * crack[..., None])
out_albedo = np.clip(col, 0.03, 0.95).astype(np.float32)
out_height = height.astype(np.float32)
out_rough = np.clip(0.82 + 0.1 * grain - 0.08 * edge * tint, 0, 1).astype(np.float32)
```
Adapt it: change `rows, cols` for tiles or stone blocks, swap colours from the table below, and drop moss or cracks if the prompt doesn't ask for them.

## 4. Material cheat sheet (albedo RGB, roughness)
| Material | Albedo | Rough | Notes |
|---|---|---|---|
| Concrete | (0.50,0.50,0.48) | 0.85–0.95 | pores = micro voronoi dots, water stains streak down |
| Rusty metal | metal (0.32,0.33,0.35), rust (0.45,0.22,0.10) | metal 0.35, rust 0.9 | rust in low areas and edges |
| Wood planks | (0.40,0.26,0.14) | 0.65–0.8 | grain = stretched FBM along the plank, dark gaps between planks |
| Dirt/mud | (0.28,0.22,0.16) | 0.9 | pebbles from voronoi cells, wet patches darker and rough 0.3 |
| Grass | (0.20,0.32,0.10) | 0.85 | many hue-varied blades: thin bright streaks over dark base |
| Sci-fi panel | (0.38,0.40,0.43) | 0.4 | panel seams, bolts at panel corners, emissive strips only via albedo brightness |
| Flesh | (0.55,0.30,0.28) | 0.45 (wet) | veins = thin dark voronoi edges, subsurface = redder low areas |

## 5. Checks before you answer
- Albedo never 0 or 1: clip to [0.03, 0.95]. Real materials are not pure black or white.
- Height must have contrast: std(height) > 0.08, or the normal map will be flat.
- Roughness varies with the material (wet/polished lower, dusty higher). It is never one constant.
