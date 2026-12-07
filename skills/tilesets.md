# Tilesets & Autotiles

## 1. Tile basics
- Tile sizes: 16, 32 or 48 px for pixel art, 64–128 for painted HD. All tiles in a set use the same size, light direction (top-left) and palette.
- Every ground tile must tile seamlessly with itself AND with its neighbours. Test by placing it in a 3×3 grid.
- Avoid obvious repeating features (a single bright rock in the same spot on every tile). Make 2–4 variants of the plain fill tile.

## 2. Terrain transitions (two materials, e.g. grass over dirt)
- The "upper" material (grass) overlaps the "lower" (dirt) with an irregular, noisy edge, never a straight line.
- The edge has 3 bands: the overhanging lip (lighter, highlighted), a thin dark shadow cast onto the lower material, then the lower material.
- Both materials must be clearly different in value (not just hue) so the shape reads in greyscale.

## 3. Autotile layouts
- **16-tile (4-bit, NESW):** bit 1 = N, 2 = E, 4 = S, 8 = W. Tile index = sum of bits where the SAME terrain continues. Index 15 = full interior; 0 = isolated island.
- **47-tile blob (8-bit with corners):** adds diagonal neighbours; a corner only counts when both adjacent edges are set. Use it when inner corners must look right.
- Export metadata (Godot TileSet / Tiled .tsx/.tmx) that maps bitmask → tile index so the engine paints automatically.

## 4. Side-view platformer tiles
- Top surface gets a 2–4 px highlight lip and grass/snow overhang; sides get a darker face; the underside is darkest.
- Separate collision from art: the walkable top line is flat even if the art is bumpy.

## 5. Checks
- Seam test (3×3 grid) passes for every tile with itself.
- The transition reads in greyscale.
- No "stripes": a dark band that repeats every tile is a seam bug, not a style.
