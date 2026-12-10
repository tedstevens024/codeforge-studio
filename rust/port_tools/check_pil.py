"""Check codeforge-web/src/pil.rs against Pillow: random images, every filter, up/down/odd sizes, 4 modes."""
import subprocess, sys, random
from pathlib import Path
import numpy as np
from PIL import Image
root = Path(__file__).resolve().parents[1]
tmp = root / "state" / "pil_check"; tmp.mkdir(parents=True, exist_ok=True)
exe = root / "codeforge-web" / "target" / "release" / "examples" / "pil_check.exe"
subprocess.run(["cargo", "build", "-q", "--release", "--example", "pil_check", "--manifest-path", str(root / "codeforge-web" / "Cargo.toml")], check=True)
rng = np.random.default_rng(5); bad = 0; n = 0
for case in range(60):
    w, h = int(rng.integers(1, 90)), int(rng.integers(1, 90))
    arr = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    if case % 3 == 0: arr[..., 3] = rng.choice([0, 255, 17, 128], (h, w))
    src = tmp / f"src{case}.png"; Image.fromarray(arr, "RGBA").save(src)
    for mode in ("L", "LA", "RGB", "RGBA"):
        for f in (0, 1, 2, 3, 4, 5):
            tw, th = int(rng.integers(1, 130)), int(rng.integers(1, 130))
            exp = np.asarray(Image.open(src).convert(mode).resize((tw, th), f))
            out = tmp / "out.png"
            subprocess.run([str(exe), str(src), str(tw), str(th), str(f), mode, str(out)], check=True)
            got = np.asarray(Image.open(out))
            n += 1
            if got.shape != exp.shape or not np.array_equal(got, exp):
                bad += 1
                if bad < 6: print("MISMATCH", case, mode, f, (w, h), "->", (tw, th), got.shape, exp.shape,
                                  int(np.abs(got.astype(int) - exp.astype(int)).max()) if got.shape == exp.shape else "")
print(f"pil: {n - bad}/{n} identical" + ("" if bad else " OK"))
