# Bone Rigging & Skinning

## 1. Skeletons the studio builds (use these exact bone names)
| Preset | Bones (parent) |
|---|---|
| humanoid / zombie (3D, 36 bones) | root; spine (root); neck (spine); head (neck); arm_l/r (spine); forearm_l/r (arm); hand_l/r (forearm); per hand thumb1, index1, middle1, ring1, pinky1 (hand) and thumb2 … pinky2 (the segment 1 bone), e.g. `index2_l` (index1_l); leg_l/r (root); shin_l/r (leg); foot_l/r (shin) |
| humanoid (2D) | same plus forearm_l (arm_l), forearm_r (arm_r) |
| weapon | root; barrel, slide_bolt, pump, mag, trigger (all children of root) |
| vehicle | root; wheel_fl, wheel_fr, wheel_bl, wheel_br (root) |
| quadruped | root; spine (root); head (spine); tail (root); leg_fl, leg_fr (spine); leg_bl, leg_br (root) |
| prop_lid | root; lid (root) |
| simple | root; mid (root) |

### Side and axis conventions (3D)
- Characters face **+Z**, up is **+Y**. `_l` is the character's own LEFT, which is **+X** (the viewer's right when the character faces you).
- Rotation signs (Euler degrees, local, XYZ): `arm`/`leg` rx < 0 swings the limb forward; `shin` rx > 0 bends the knee;
  `forearm` rx < 0 flexes the elbow (only exact for a T/A-pose arm hanging down); `foot` rx > 0 points the toe down; `spine` rx > 0 leans forward.
- Fingers curl toward the palm. Curling every finger segment about 60–75° makes a weapon grip, 90°+ makes a fist, and 10–20° is relaxed.
  The studio computes the right axis per finger for you; when writing keys by hand, animate only `index1/2` … `pinky2` and the `thumb` bones.

## 2. Where joints go (as a fraction of character height H, feet at 0)
pelvis/root 0.52 · waist 0.6 · chest 0.75 · shoulder 0.81 (±0.13 H sideways) · neck 0.87 · head centre 0.93 ·
elbow 0.62 · wrist 0.47 · hip 0.50 (±0.06 H) · knee 0.27 · ankle 0.04.
Joints sit INSIDE the mesh at the pivot of the real joint (the middle of the elbow, not its surface).

## 3. Skinning rules
- **Organic bodies** (characters, animals): smooth weights. Each vertex has 2–4 influences, and joints blend over a short band (elbow ±4 cm).
  Shoulders and hips blend parent and child roughly 50/50 at the crease.
- **Mechanical things** (guns, vehicles, doors, robots, armour plates): **rigid**. Each separate part follows exactly ONE bone at
  100% weight. A blended slide or magazine tears the mesh. The studio does this automatically for weapon rigs by detecting each
  separate mesh piece: slide/top parts → slide_bolt, magazine → mag, trigger → trigger, pump forend → pump, everything else → root.
- So build guns from SEPARATE pieces (slide, frame, magazine, trigger, forend) that don't share vertices.
  That is what makes them animatable.
- **A gun needs a whole magazine, not just a baseplate.** A pistol built with only a flat plate under the grip
  reloads with just that plate dropping out. Build the magazine body as its own box inside the grip, narrower
  than the grip (about 22 mm wide vs 28 mm), standing on the baseplate. The rigger puts the body and the plate on `mag`.
- **The trigger is the THINNEST piece in the trigger guard.** Make the blade about 6 mm wide and the guard
  strut 12 mm or more, or the guard gets the trigger bone and moves while the trigger stays still.
- After auto-rig, the trigger bone's head sits on the top of the blade (its pin) and the mag bone runs down the
  magazine's long axis. Fire clips rotate the trigger back around that pin. Reload clips slide the magazine out
  along that axis, so a raked grip does not cut through the side of the grip.
- Props: the lid is one rigid piece on `lid`, and the body is on `root`.

## 4. Building riggable assets
- Characters in T-pose or A-pose (arms 30–45° down), legs slightly apart, fingers straight. No limbs touching the body.
- The studio's own soldiers and zombies save their exact skeleton next to the model (`<name>_skeleton.json`). Any other
  humanoid mesh is measured automatically (waist, legs, arms traced from shoulder to hand), so keep the arms clear of the hips.
- Skinning never crosses limbs: a vertex only blends bones of its own chain (left arm, right arm, legs, torso, head) plus the joint
  it hangs from, and fingers use tight blends so each finger bends on its own.
- Enough edge loops around joints (3 loops per elbow/knee in 3D, a clear gap between limbs in 2D cutouts).
- 2D cutout characters: separate layers for head, torso, upper arm, forearm, thigh, shin, with overlapping round ends at each joint
  so rotation doesn't open gaps.

## 5. IK
- Two-bone IK (arm, leg) needs a pole direction: knees bend forward (+Z in glTF), elbows bend backward (−Z).
- Keep the 2D IK `bend_dir` consistent per limb so the knee never flips mid-animation.

## 6. Rigid Bone Locks & Bind-Pose Gotchas (Learned Live)
- **Explicit Rigid Lock Suffix:** In 3D Advanced Edit or Blender scripts, suffixing any mesh name with `__bone_<name>` (e.g. `PistolSlide__bone_slide_bolt`, `Helmet__bone_head`, `M4Rifle__bone_hand_r`) forces 100% rigid single-bone weighting (`weight = 1.0`) in `rig_3d.py` so weapons, slides, mags, and helmets NEVER rubber-bend.
- **Zombie Arm Bind Pose:** CodeForge zombies (`is_zombie=True`) are modeled with arms already outstretched ~79° forward in bind pose. Use `humanoid_anims.build_humanoid_clip("zombie_walk", bones, "3d")` or oscillate `arm_l`/`arm_r` gently (`-12°..+12°`) rather than adding `-70°` X-pitch on top.
- **Bake World Transforms Before Rigging:** Any sculpted/assembled 3D parts exported from Three.js must bake `mesh.matrixWorld` into vertex buffers before `rig_3d.py` skins them so parts never collapse to `(0, 0, 0)`.

## Heavy Pistol / Desert Eagle Rigging Rules (Learned & Verified)
- `_fps_hand_pieces` excludes wide/long FPS forearm/hand blocks (`width > 57 mm`) from the gun's measuring box so weapon part classification stays accurate.
- For `heavy_pistol` (Desert Eagle / hand cannon), the upper assembly splits into a **fixed `barrel` block** (forward) and a **moving `slide_bolt`** (rear top block), with centered `trigger` and `mag` (body + baseplate moving together along the grip rake).
