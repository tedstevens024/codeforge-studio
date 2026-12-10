"""Run generators/textures_2d.generate_texture_pbr in Python and in Rust (textures-2d-rs) for every
archetype and modifier, and compare the decoded PNG pixels (ADR-020). Writes only under
rust/state/tex_check/. Usage: python rust/port_tools/check_textures.py [size ...]"""
import json, shutil, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from generators.textures_2d import generate_texture_pbr, ARCHETYPE_BUILDERS
from generators.prompt_parser import AssetSpec
from dataclasses import fields
crate = ROOT / "rust" / "textures-2d-rs"
subprocess.run(["cargo", "build", "-q", "--release", "--example", "gen_texture", "--manifest-path", str(crate / "Cargo.toml")], check=True)
exe = crate / "target" / "release" / "examples" / "gen_texture.exe"
work = ROOT / "rust" / "state" / "tex_check"
shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
sizes = [int(a) for a in sys.argv[1:]] or [64, 200]
cases = []
for i, arch in enumerate(list(ARCHETYPE_BUILDERS) + ["unknown_kind"]):
    cases.append((arch, [], 1000 + i))
mods = ["rusty", "mossy", "cracked", "damaged", "dirty", "burnt", "bloody", "clean", "pixel_art"]
for i, m in enumerate(mods):
    cases.append((list(ARCHETYPE_BUILDERS)[i % 12], [m], 77 + i))
cases.append(("bricks", ["rusty", "mossy", "cracked", "burnt", "bloody", "clean", "pixel_art"], 5))
bad = 0
for size in sizes:
    for arch, ms, seed in cases:
        spec = AssetSpec(prompt="t", category="texture_2d", archetype=arch, filename_slug=f"{arch}_{seed}",
                         resolution=size, seed=seed, primary_color=(180, 60, 40), secondary_color=(90, 90, 100),
                         accent_color=(220, 200, 40), modifiers=ms)
        attrs = {f.name: getattr(spec, f.name) for f in fields(AssetSpec)}
        for k in ("primary_color", "secondary_color", "accent_color"):
            attrs[k] = {"$tuple": list(attrs[k])}
        pdir, rdir = work / f"py_{size}", work / f"rs_{size}"
        pyres = generate_texture_pbr(spec, pdir)
        sp = work / "spec.json"; sp.write_text(json.dumps({"$object": "AssetSpec", "attrs": attrs}))
        out = subprocess.run([str(exe), str(sp), str(rdir)], capture_output=True, text=True).stdout.strip()
        if out.startswith("ERR"):
            print(size, arch, ms, out); bad += 1; continue
        rres = json.loads(out)
        for k, ppath in pyres.items():
            a = np.asarray(Image.open(ppath)); b = np.asarray(Image.open(rres[k]))
            if Path(rres[k]).name != Path(ppath).name or a.shape != b.shape or (a != b).any():
                n = int((a != b).sum()) if a.shape == b.shape else -1
                md = int(np.abs(a.astype(int) - b.astype(int)).max()) if n > 0 else 0
                print(f"{size} {arch} {ms} {k}: {n} differing values (max {md})"); bad += 1
print("textures: OK" if not bad else f"textures: {bad} maps differ")
