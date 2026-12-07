# CodeForge Studio Skill Library (index)

The craft skill is split into topic files so each AI task only receives what it needs (faster, more focused answers
from local models). The app loads them automatically via `load_skill(task)` in `generators/local_ai.py`.

| File | Used for |
|---|---|
| `core.md` | every task: quality bar, scale, materials, coordinate systems |
| `3d_models.md` | 3D generation (Blender builders, sockets, weapons, props, poly budgets) |
| `2d_sprites.md` | 2D sprites, icons, characters, pixel art, VFX sprites |
| `textures.md` | seamless PBR textures (with a tested brick recipe) |
| `tilesets.md` | tilesets and autotiles |
| `audio.md` | procedural SFX and loops (envelopes, layering, recipes) |
| `animation.md` | keyframe animation (locomotion, attacks, full FPS weapon set) |
| `rigging.md` | skeletons, joint placement, smooth vs rigid skinning, IK |

Edit the topic files, not this index.
