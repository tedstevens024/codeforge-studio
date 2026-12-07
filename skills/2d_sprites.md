# 2D Sprites, Icons & Characters (Pillow + NumPy)

Pre-injected: `Image`, `ImageDraw`, `ImageFilter`, `np`, `math`, `rng`, `SIZE`, `PIXEL_ART`. Assign the final RGBA image to `out_image`.

## 0. Fast path: studio helpers (use these first; they always look right)
- `studio_sprite("knight with sword")` returns a finished RGBA sprite. It knows characters (knight, mage, archer, rogue,
  soldier, zombie, skeleton, orc, robot, hero), creatures (slime, bat, ghost, spider, eyeball, dragon, imp) and items
  (sword/axe/bow/staff/dagger/gun icons, potion, gem, heart, skull, medkit, ammo, crosshair). Colour words in the text are used.
  Start from it and add details on top: `out_image = studio_sprite("fire mage", SIZE)`.
- `P = Painter(SIZE)` gives cel-shaded shapes with outlines and a top-left light. Coordinates are fractions 0..1 of the canvas:
  `P.ell(cx, cy, rx, ry, rgb)`, `P.rrect(x0, y0, x1, y1, radius, rgb)`, `P.poly([(x, y), ...], rgb)`,
  `P.line(x0, y0, x1, y1, width, rgb)`, `P.chord(x0, y0, x1, y1, start_deg, end_deg, rgb)`.
  Options: `gloss=0.5` (shiny highlight), `flat=True` (no shading), `outline=False`, `glow=(r, g, b)`.
  Draw back-to-front; the result is `P.img` (assign it to `out_image`). Overlap every joint so nothing floats.
- Held items: `draw_sword(P, x, y_hilt, length, angle_deg)`, `draw_axe(P, x, y, length, angle_deg)`, `draw_bow(P, x, y, height)`,
  `draw_staff(P, x, y_bottom, length)`, `draw_dagger(P, x, y, length, angle_deg)`, `draw_gun(P, x, y, length, angle_deg)`,
  `draw_shield(P, cx, cy, size)`.
- The host rejects sprites whose parts do not touch (a floating head) and results that ignore a colour named in the prompt.

## 1. Setup that never crashes
```python
out_image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(out_image)
S = SIZE / 256.0            # design at 256, scale every coordinate by S
OUT = (18, 20, 24, 255)     # outline colour
W = max(2, int(SIZE / 64))  # outline width
```
- Boxes are always `[x0, y0, x1, y1]` with x0 < x1 and y0 < y1. Row 0 is the TOP of the image.
- `d.rounded_rectangle([x0,y0,x1,y1], radius=r, fill=c, outline=OUT, width=W)` uses keyword arguments only.
- Blur with `ImageFilter.GaussianBlur(r)` on a separate layer, then `Image.alpha_composite(out_image, layer)`.
- **Trap:** `alpha_composite` returns a NEW image. `d` still draws on the OLD one, so everything drawn after it is lost.
  Either composite shadows/glows LAST, or remake the drawer right after: `out_image = Image.alpha_composite(out_image, layer); d = ImageDraw.Draw(out_image)`.
- The subject fills 60–85% of the canvas. The host rejects a sprite that is nearly empty or one flat colour.
- Leave a 8–12% transparent margin all round so outlines and glows are not clipped.

## 2. The PS2/PS3-era painted look
Every shape gets 3 tones plus an outline:
1. Base fill.
2. Shadow on the side away from the light (light comes from the top-left): base × 0.62–0.7, often shifted slightly toward blue or purple.
3. Highlight toward the light: base × 1.2–1.35 (clamp to 255), plus a small 1–2 px specular dot or streak on shiny materials.
4. Outline in a dark colour 2–3 px (`OUT`). Inner lines (seams, panel lines) are thinner and a darker version of the local colour.
Add **ambient occlusion**: darken where shapes meet (under a cap, inside a collar, between fingers) with a soft blurred dark layer.
Glass and liquids: a white highlight strip on one side, a darker rim on the other, and the liquid colour seen through at ~70% alpha.

## 3. Icons (HUD, pickups, inventory)
- One object, centred, filling 70–80% of the canvas, readable at 32×32. Test the silhouette: it must be recognisable as a black shape.
- Slight 3/4 angle beats a flat front view. Add a soft drop shadow (blurred, 30% alpha, offset down-right by 3–4% of SIZE).
- Pickups get a recognisable colour code: health red/white, ammo brass/olive, armour blue/steel, toxic green.

## 4. Characters for rigging (2D cutout animation)
- Front or 3/4 standing pose: arms 20–35° away from the torso, legs slightly apart, hands open or in fists. No overlapping limbs.
- Proportions: 6.5–7.5 heads tall (realistic) or 3–4 heads (chibi). The head is never a plain circle with two dots: give it a jaw,
  brow, nose shadow, ears, and hair or a helmet.
- Keep each limb a separate clear shape so the auto-rig can find it: upper arm, forearm, hand, thigh, shin, boot.
- Clothing reads through folds: 2–3 shadow wedges at elbows, knees and waist.

## 5. Pixel art (`PIXEL_ART` is True)
- Draw at the final low resolution (e.g. 32 or 64), no blur, no anti-aliasing; the host adds a 1 px outline.
- Use 8–16 colours with 3–4 shade ramps per material; hue-shift shadows toward blue and highlights toward yellow.
- No single stray pixels ("pillow shading" around the edge is a mistake). Clusters of 2+ pixels.

## 6. VFX sprites (muzzle flash, blood, sparks, magic)
- Additive look: white-hot core, saturated mid-colour, transparent fading edge. Build with 3 blurred layers of decreasing size.
- Muzzle flash: 4–6 sharp radial petals plus a round core, side-view variant elongated along the barrel axis.
- Blood splatter: one main blob, 6–15 droplets of decreasing size along the spray direction, dark red (110,10,10) with brighter wet highlights.


## Learned From Live Studio Audits (2D Game-Ready Rules)
- **Pillow API:** `ImageFilter.MinFilter(3)` / `MaxFilter(3)` / `MedianFilter(3)` take ONE odd size, never two numbers. `GaussianBlur(radius=2)`.
- **No Flat MS-Paint Fills:** Always paint 3-tone directional lighting (top-left warm highlight, midtone body, bottom-right cool shadow), metallic bevel specular strips on guns/armor, and a crisp 1px dark silhouette outline.
- **Fast Clean Code (<55 lines):** Use `ImageDraw` polygons/rectangles/ellipses with relative `int(SIZE * f)` coordinates + NumPy alpha outline instead of slow per-pixel Python loops so generation finishes in ~15-25s.
- **Rig-Ready Pose & Contrast:** Keep strong value separation between body, gear, and weapon; keep limbs slightly separated on characters and fill ~75% width on side-view weapons with clear trigger guard, sights, and grip angle.
- **Multi-Layer Rigid 2D Output (Optional `out_layers`):** For weapons or armed characters that will be animated, you may assign `out_layers = {"body": img_body, "weapon": img_gun, "slide": img_slide, "muzzle_flash": img_flash}` (each a `SIZE×SIZE` RGBA `Image`). CodeForge automatically saves every layer PNG + `_paint_layers.json` for zero-bending rigid 2D animation AND composites `out_image` (hiding `muzzle_flash` in the base preview).
