"""Compare codeforge_web::np_random with numpy: run from the repository root in Git Bash after
`cargo run --example np_random_dump` (in rust/codeforge-web). Exit 1 on any difference."""
import subprocess, sys
import numpy as np

seeds = [0, 1, 7, 42, 12345, 4294967295, 4294967296, 2**128 - 1]
rust = subprocess.run(["cargo", "run", "-q", "--example", "np_random_dump"], cwd="rust/codeforge-web",
                      capture_output=True, text=True, check=True).stdout.splitlines()
bad = 0
for s, line in zip(seeds, rust):
    g = np.random.default_rng(s)
    out = [repr(float(g.random())) for _ in range(5)] + [repr(float(g.uniform(-0.25, 3.5))) for _ in range(5)]
    for lo, hi in [(0, 10), (-5, 5), (0, 1), (0, 1_000_000), (0, 6_000_000_000), (3, 4)]:
        out.append(str(int(g.integers(lo, hi))))
    out.append(str(int(g.choice(7))))
    out.append(str(int(g.choice(3, p=[0.1, 0.6, 0.3]))))
    v = list(range(10)); g.shuffle(v); out.append(str(v).replace(" ", ""))
    out.append(repr(float(g.random())))
    out += [repr(float(g.standard_normal())) for _ in range(400)]
    out += [repr(float(g.normal(2.5, 0.75))) for _ in range(5)]
    want = f"{s} " + " ".join(out)
    if want != line:
        bad += 1
        print("seed", s, "\n numpy:", want, "\n rust: ", line)
print("np_random:", "OK" if not bad else f"{bad} seeds differ", f"({len(seeds)} seeds)")
sys.exit(1 if bad else 0)
