"""Humanoid auto-rig: 36-bone skeleton fitted to any humanoid mesh, plus chain-restricted smooth skinning.

Fitting order: an exact skeleton saved by the builder (<model>_skeleton.json) wins; otherwise the joints are measured
from slices of the mesh (legs, torso, head, arms traced from shoulder to the farthest point of each arm region).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .humanoid_body import SIDES, humanoid_joints, skeleton_from_joints

HUMANOID_CORE = {"root", "spine", "neck", "head", "arm_l", "forearm_l", "hand_l", "arm_r", "forearm_r", "hand_r",
                 "leg_l", "shin_l", "foot_l", "leg_r", "shin_r", "foot_r"}


def load_sidecar_skeleton(glb_path: Path) -> Optional[Dict[str, Any]]:
    p = Path(glb_path).with_name(Path(glb_path).stem + "_skeleton.json")
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("bones"):
                return data
        except Exception:
            return None
    return None


def _centroid(P: np.ndarray, mask: np.ndarray) -> Optional[np.ndarray]:
    return P[mask].mean(axis=0) if int(mask.sum()) >= 6 else None


def fit_humanoid_skeleton(positions: np.ndarray, preset: str = "humanoid") -> Dict[str, Any]:
    """Measure joints from the mesh. Facing +Z, feet at the lowest point."""
    P = np.asarray(positions, dtype=np.float64)
    lo, hi = P.min(axis=0), P.max(axis=0)
    H = float(hi[1] - lo[1]) or 1.0
    cx, cz = float((lo[0] + hi[0]) * 0.5), float(np.median(P[:, 2]))
    y = (P[:, 1] - lo[1]) / H
    dx = P[:, 0] - cx
    style = "zombie" if preset == "zombie" else "soldier"
    J = {k: (v + np.array([cx, lo[1], cz]) if k.split("_")[0] not in ("handdir", "palm", "thumbside") else v)
         for k, v in humanoid_joints(H, style).items()}

    def put_xz(key, c):
        if c is not None:
            J[key] = np.array([c[0], J[key][1], c[2]])

    # Torso width from the waist slice, ignoring anything far out (hanging arms).
    waist = (y > 0.56) & (y < 0.62) & (np.abs(dx) < 0.2 * H)
    hw = float(np.percentile(np.abs(dx[waist]), 90)) if waist.sum() > 10 else 0.1 * H
    core = np.abs(dx) < hw * 1.05
    put_xz("spine0", _centroid(P, core & (y > 0.6) & (y < 0.65)))
    put_xz("neck0", _centroid(P, core & (y > 0.79) & (y < 0.83)))
    put_xz("pelvis", _centroid(P, core & (y > 0.5) & (y < 0.56)))
    head = _centroid(P, y > 0.9)
    if head is not None:
        J["head0"] = np.array([head[0], J["head0"][1], head[2]])
        J["head1"] = np.array([head[0], hi[1] - 0.005 * H, head[2]])

    for side, s in SIDES:
        leg = (y < 0.48) & (dx * s > 0) & (np.abs(dx) < hw * 1.1)  # hanging hands are outside the hips
        put_xz(f"hip_{side}", _centroid(P, leg & (y > 0.42)))
        put_xz(f"knee_{side}", _centroid(P, leg & (y > 0.25) & (y < 0.3)))
        put_xz(f"ankle_{side}", _centroid(P, leg & (y > 0.04) & (y < 0.08)))
        feet = leg & (y < 0.06)
        if feet.sum() > 6:
            J[f"toe_{side}"] = np.array([J[f"ankle_{side}"][0], lo[1] + 0.014 * H, float(P[feet, 2].max()) - 0.012 * H])

        arm = (y > 0.4) & (dx * s > hw * 1.12)
        S = np.array([cx + s * hw, lo[1] + 0.8 * H, J["neck0"][2]])
        if arm.sum() >= 40:
            A = P[arm]
            far = A[np.argmax(np.linalg.norm(A - S, axis=1))]
            SE = far - S
            L2 = float(SE @ SE)
            if L2 > (0.2 * H) ** 2:
                t = ((A - S) @ SE) / L2
                el = _centroid(A, (t > 0.42) & (t < 0.52))
                wr = _centroid(A, (t > 0.76) & (t < 0.84))
                if el is not None and wr is not None:
                    J[f"shoulder_{side}"] = S
                    J[f"elbow_{side}"] = el
                    J[f"wrist_{side}"] = wr
                    hd = far - wr
                    J[f"handdir_{side}"] = hd / (np.linalg.norm(hd) + 1e-9)
                    pointing_down = J[f"handdir_{side}"][1] < -0.5
                    J[f"palm_{side}"] = np.array([-s, 0.0, 0.0]) if pointing_down else np.array([0.0, -1.0, 0.0])
                    J[f"thumbside_{side}"] = np.array([0.0, 0.0, 1.0]) if pointing_down else np.array([-s, 0.0, 0.0])
    return {"dimension": "3d", "preset": preset, "bones": skeleton_from_joints(J, H), "fitted": True}


# ---------------------------------------------------------------------------
# Skinning
# ---------------------------------------------------------------------------

def is_humanoid36(bone_names) -> bool:
    return HUMANOID_CORE.issubset(set(bone_names))


def _chain_of(name: str) -> str:
    if name in ("root", "spine"):
        return "torso"
    if name in ("neck", "head"):
        return "head"
    side = name.rsplit("_", 1)[-1]
    base = name.rsplit("_", 1)[0]
    if base in ("leg", "shin", "foot"):
        return f"leg_{side}"
    return f"arm_{side}"  # arm, forearm, hand, fingers


def compute_humanoid_skin_weights(positions: np.ndarray, bones: List[Dict[str, Any]]) -> Tuple[np.ndarray, np.ndarray]:
    """Smooth weights that never cross limbs: a vertex only blends bones of its own chain plus the attach bone."""
    P = np.asarray(positions, dtype=np.float32)
    n, nb = len(P), len(bones)
    names = [b["name"] for b in bones]
    idx = {nm: i for i, nm in enumerate(names)}
    d2 = np.zeros((n, nb), dtype=np.float32)
    eps = np.zeros(nb, dtype=np.float32)
    for bi, b in enumerate(bones):
        a = np.array(b["head"], dtype=np.float32)
        c = np.array(b["tail"], dtype=np.float32)
        ab = c - a
        L2 = float(ab @ ab) + 1e-9
        t = np.clip(((P - a) @ ab) / L2, 0.0, 1.0)
        q = a[None, :] + t[:, None] * ab[None, :]
        d2[:, bi] = np.sum((P - q) ** 2, axis=1)
        nm = b["name"].rsplit("_", 1)[0]
        if nm[:-1] in ("thumb", "index", "middle", "ring", "pinky"):
            eps[bi] = max(2e-5, (0.25 * float(np.sqrt(L2))) ** 2)  # fingers: tight blends
        elif nm in ("hand", "neck"):
            eps[bi] = 1.2e-4
        else:
            eps[bi] = 3.5e-3  # body: about a 6 cm blend band at the joints

    chains = sorted({_chain_of(nm) for nm in names})
    chain_bones = {ch: [idx[nm] for nm in names if _chain_of(nm) == ch] for ch in chains}
    attach = {"head": ["spine"], "torso": ["arm_l", "arm_r", "leg_l", "leg_r"],
              "arm_l": ["spine"], "arm_r": ["spine"], "leg_l": ["root"], "leg_r": ["root"]}
    # Region: the chain whose nearest bone is closest (fingers/hands win over a nearby thigh by being closer).
    best = np.stack([d2[:, chain_bones[ch]].min(axis=1) for ch in chains], axis=1)
    # Limbs may only claim vertices on their own side of the body (a reaching arm must not grab the chest),
    # and legs only below the waist.
    if "root" in idx:
        cx = float(bones[idx["root"]]["head"][0])
        waist_y = float(bones[idx["root"]]["tail"][1])
        for ci, ch in enumerate(chains):
            if ch.startswith("arm_") and f"arm_{ch[-1]}" in idx:
                shx = float(bones[idx[f"arm_{ch[-1]}"]]["head"][0])
                sgn = 1.0 if shx > cx else -1.0
                inside = sgn * (P[:, 0] - cx) < 0.75 * abs(shx - cx)
                near_arm = d2[:, chain_bones[ch]].min(axis=1) < (0.2 * abs(shx - cx)) ** 2
                best[inside & ~near_arm, ci] = np.inf
            if ch.startswith("leg_"):
                best[P[:, 1] > waist_y, ci] = np.inf
            if ch == "head" and "neck" in idx:
                best[P[:, 1] < float(bones[idx["neck"]]["head"][1]), ci] = np.inf
    best[~np.isfinite(best).any(axis=1)] = 0.0
    region = np.argmin(best, axis=1)

    W = np.zeros((n, nb), dtype=np.float32)
    raw = 1.0 / np.power(d2 + eps[None, :], 2.5)
    for ci, ch in enumerate(chains):
        rows = region == ci
        if not rows.any():
            continue
        allowed = list(chain_bones[ch]) + [idx[a] for a in attach.get(ch, []) if a in idx]
        W[np.ix_(rows, allowed)] = raw[np.ix_(rows, allowed)]
        if ch == "torso" and "root" in idx:
            # The chest only bends with an arm out at the shoulder, never in the middle of the chest or back.
            cx = float(bones[idx["root"]]["head"][0])
            for sd in ("l", "r"):
                if f"arm_{sd}" in idx:
                    shx = float(bones[idx[f"arm_{sd}"]]["head"][0])
                    sgn = 1.0 if shx > cx else -1.0
                    inner = rows & (sgn * (P[:, 0] - cx) < 0.7 * abs(shx - cx))
                    W[inner, idx[f"arm_{sd}"]] = 0.0
    k = 4
    top = np.argsort(-W, axis=1)[:, :k]
    val = np.take_along_axis(W, top, axis=1)
    val[val < val[:, :1] * 0.02] = 0.0  # drop negligible influences
    val /= np.maximum(val.sum(axis=1, keepdims=True), 1e-12)
    return top.astype(np.uint16), val.astype(np.float32)
