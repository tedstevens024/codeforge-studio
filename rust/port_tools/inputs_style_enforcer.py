"""Inputs for style_enforcer: real specs from parse_prompt, style bibles, preview PNGs under rust/state/style_imgs."""
import json, sys
from pathlib import Path
sys.path.insert(0, ".")
import numpy as np
from PIL import Image
from generators.prompt_parser import parse_prompt
from dataclasses import fields, is_dataclass
def enc(o):
    if is_dataclass(o): return {"$object": type(o).__name__, "attrs": {f.name: enc(getattr(o, f.name)) for f in fields(o)}}
    if isinstance(o, tuple): return {"$tuple": [enc(x) for x in o]}
    if isinstance(o, list): return [enc(x) for x in o]
    if isinstance(o, dict): return {k: enc(v) for k, v in o.items()}
    return o
d = Path("rust/state/style_imgs").resolve(); d.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(11)
imgs = []
for i, (mode, size) in enumerate([("RGBA", (64, 64)), ("RGBA", (200, 120)), ("RGB", (33, 77)), ("L", (128, 128)), ("LA", (90, 90)),
                                  ("P", (50, 50)), ("RGBA", (512, 512)), ("RGB", (16, 16)), ("RGBA", (300, 40))]):
    a = rng.integers(0, 256, (size[1], size[0], 4), dtype=np.uint8)
    if i == 6: a[..., :3] = (a[..., :3] // 64) * 64
    if i == 8: a[..., 3] = 0
    im = Image.fromarray(a, "RGBA")
    im = im.convert(mode) if mode != "P" else im.convert("RGB").quantize(16)
    p = d / f"img{i}.png"; im.save(p); imgs.append(str(p))
(d / "dark.png").parent.mkdir(exist_ok=True); Image.new("RGBA", (40, 40), (5, 5, 5, 255)).save(d / "dark.png"); imgs.append(str(d / "dark.png"))
(d / "notimg.png").write_bytes(b"hello"); imgs.append(str(d / "notimg.png"))
imgs += [str(d / "missing.png"), str(d)]
bibles = [None, {}, {"enabled": False, "palette": ["#ff0000"]}, {"enabled": True}, {"enabled": True, "palette": []},
          {"enabled": True, "palette": ["#ff0000", "00ff00", "#00f", "bad", "#12345", "#abcdef", 123, None, "+1+1+1", " a b c"]},
          {"enabled": True, "palette": ["#808080"], "art_style": "Pixel Retro"}, {"enabled": 1, "palette": ["#3a2f1e", "#7c6a4a", "#c0b090"], "art_style": "gritty PS2 horror"},
          {"enabled": True, "palette": ["#000000", "#ffffff"], "art_style": ["pixel"]}, {"enabled": True, "palette": "#ff8800", "art_style": None},
          {"enabled": True, "palette": ["fff", "#000"], "art_style": "dark weathered"}, {"enabled": True, "palette": ["#22aa44"], "art_style": 5}]
out = []
for prompt in ["rusty metal crate texture", "pixel art knight sprite", "zombie 3d model", "grass tile", "dark horror wall dirty"]:
    spec = parse_prompt(prompt)
    for b in bibles:
        out.append({"fn": "apply_style_bible_to_spec", "args": [enc(spec), b]})
for p in imgs:
    for b in bibles:
        out.append({"fn": "score_image_against_style_bible", "args": [{"$path": p}, b]})
for f in out: print(json.dumps(f, default=lambda o: None))
