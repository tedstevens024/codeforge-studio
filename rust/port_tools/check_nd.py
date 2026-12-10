"""Compare codeforge-web/src/nd.rs with numpy/scipy: float32 sin/cos/exp, gaussian_filter, power, sum."""
import subprocess, sys, numpy as np
from scipy.ndimage import gaussian_filter
from pathlib import Path
root = Path(__file__).resolve().parents[1] / "codeforge-web"
subprocess.run(["cargo", "build", "-q", "--example", "nd_check", "--manifest-path", str(root / "Cargo.toml")], check=True)
exe = next((root / "target" / "debug" / "examples").glob("nd_check.exe"))
bad = 0
for seed in (1, 7, 12345):
    lines = subprocess.run([str(exe), str(seed)], capture_output=True, text=True, check=True).stdout.splitlines()
    g = np.random.default_rng(seed)
    xs = g.random(4000, dtype=np.float32)
    s = xs * 80.0 - 40.0; e = xs * -30.0 + 5.0
    want = [np.sin(s), np.cos(s), np.exp(e)]
    got = np.array([float(v) for v in lines[0].split()]).reshape(3, -1)
    for name, w, gg in zip(("sin", "cos", "exp"), want, got):
        n = int((w.astype(np.float64) != gg).sum()); bad += n
        if n: print(seed, name, "mismatches", n)
    img = g.random((37, 41), dtype=np.float32)
    k = 1
    for sig, m in [(4.0, "wrap"), (0.7, "wrap"), (1.2, "reflect"), (2.5, "nearest"), (1.0, "mirror"), (1.5, "constant")]:
        for arr in (img, img.astype(np.float64)):
            w = gaussian_filter(arr, sigma=sig, mode=m).astype(np.float64).ravel()
            gg = np.array([float(v) for v in lines[k].split()]); k += 1
            n = int((w != gg).sum()); bad += n
            if n: print(seed, "gaussian", sig, m, arr.dtype, "mismatches", n, "maxdiff", float(np.abs(w - gg).max()))
    w = np.power(xs, 0.45).astype(np.float64); gg = np.array([float(v) for v in lines[k].split()]); k += 1
    n = int((w != gg).sum()); bad += n
    if n: print(seed, "pow mismatches", n)
    for arr in (xs, xs.astype(np.float64)):
        w = float(arr.sum()); gg = float(lines[k]); k += 1
        if w != gg: bad += 1; print(seed, "sum", arr.dtype, w, gg)
print("nd: OK" if not bad else f"nd: {bad} mismatches")
