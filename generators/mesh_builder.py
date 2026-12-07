"""Pure-code 3D procedural mesh builder, glTF 2.0 (.glb) exporter, OBJ exporter,
and software 3D thumbnail renderer using only NumPy + Pillow + stdlib.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw


Vec3 = Tuple[float, float, float]
RGB = Tuple[int, int, int]


@dataclass
class PBRMaterial:
    name: str
    base_color: Tuple[float, float, float, float] = (0.6, 0.6, 0.6, 1.0)
    metallic: float = 0.1
    roughness: float = 0.7
    emissive: Tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class MeshPart:
    name: str
    positions: np.ndarray  # (N, 3) float32
    normals: np.ndarray    # (N, 3) float32
    uvs: np.ndarray        # (N, 2) float32
    indices: np.ndarray    # (M,) uint32
    material_index: int


def _rot_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float32)
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float32)
    return mz @ my @ mx


def rasterize(items, rot: np.ndarray, center: np.ndarray, R: int, scale: float, off_x: float, off_y: float,
              light_dir: np.ndarray, fill_dir: np.ndarray):
    """Z-buffered, smooth-shaded triangle rasterizer (view space: +Y up, +Z toward the viewer).

    items: dicts with pos (N,3), nor (N,3), ind (flat or (T,3)), base / emissive (sRGB 0..1), roughness, metallic.
    Screen position = R/2 + off + (rotated position) * scale. Returns (color (R,R,3) float 0..1, coverage (R,R) bool)."""
    depth = np.full((R, R), -np.inf, dtype=np.float32)
    color = np.zeros((R, R, 3), dtype=np.float32)
    cover = np.zeros((R, R), dtype=bool)
    view = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    hv = light_dir + view
    hv = hv / np.linalg.norm(hv)
    for it in items:
        base_srgb = np.asarray(it["base"], dtype=np.float32)[:3]
        em_srgb = np.asarray(it.get("emissive", (0, 0, 0)), dtype=np.float32)[:3]
        rough, metal = float(it.get("roughness", 0.6)), float(it.get("metallic", 0.0))
        spec_k = 0.08 + 0.5 * (1.0 - rough) ** 2 + 0.25 * metal
        shininess = 6.0 + 60.0 * (1.0 - rough) ** 2
        pts = (np.asarray(it["pos"], dtype=np.float32) - center) @ rot.T
        nrm = np.asarray(it["nor"], dtype=np.float32) @ rot.T
        sx = (R * 0.5 + off_x + pts[:, 0] * scale).astype(np.float32)
        sy = (R * 0.5 + off_y - pts[:, 1] * scale).astype(np.float32)
        sz = pts[:, 2].astype(np.float32)
        tris = np.asarray(it["ind"]).reshape(-1, 3)
        tex = it.get("tex")  # optional (H, W, 3) sRGB 0..1 base-colour texture, sampled with it["uv"]
        uv = np.asarray(it["uv"], dtype=np.float32) if tex is not None else None
        if tex is not None:
            th, tw = tex.shape[:2]
        for a, b, c in tris:
            x0, y0, x1, y1, x2, y2 = sx[a], sy[a], sx[b], sy[b], sx[c], sy[c]
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if abs(area) < 1e-6:
                continue
            fn = np.cross(pts[b] - pts[a], pts[c] - pts[a])
            if fn[2] < 0 and float(nrm[a] @ view) < -0.2:
                continue  # back face
            xmin, xmax = max(0, int(min(x0, x1, x2))), min(R - 1, int(max(x0, x1, x2)) + 1)
            ymin, ymax = max(0, int(min(y0, y1, y2))), min(R - 1, int(max(y0, y1, y2)) + 1)
            if xmin > xmax or ymin > ymax:
                continue
            gx, gy = np.meshgrid(np.arange(xmin, xmax + 1) + 0.5, np.arange(ymin, ymax + 1) + 0.5)
            w0 = ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / area
            w1 = ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / area
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not inside.any():
                continue
            z = w0 * sz[a] + w1 * sz[b] + w2 * sz[c]
            dsub = depth[ymin:ymax + 1, xmin:xmax + 1]
            win = inside & (z > dsub)
            if not win.any():
                continue
            n = w0[..., None] * nrm[a] + w1[..., None] * nrm[b] + w2[..., None] * nrm[c]
            n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
            if fn[2] < 0:
                n = -n
            ndl = np.clip(n @ light_dir, 0.0, 1.0)
            fil = np.clip(n @ fill_dir, 0.0, 1.0)
            rim = np.clip(1.0 - np.abs(n[..., 2]), 0.0, 1.0) ** 2 * 0.2
            spec = spec_k * np.clip(n @ hv, 0.0, 1.0) ** shininess
            sh = 0.3 + 0.68 * ndl + 0.22 * fil + rim
            if tex is not None:
                u = (w0 * uv[a, 0] + w1 * uv[b, 0] + w2 * uv[c, 0]) % 1.0
                v = (w0 * uv[a, 1] + w1 * uv[b, 1] + w2 * uv[c, 1]) % 1.0
                bcol = tex[np.minimum((v * th).astype(int), th - 1), np.minimum((u * tw).astype(int), tw - 1)] * base_srgb
            else:
                bcol = base_srgb
            col = np.clip(bcol * sh[..., None] + spec[..., None] + em_srgb * 0.9, 0.0, 1.0)
            dsub[win] = z[win]
            csub = color[ymin:ymax + 1, xmin:xmax + 1]
            csub[win] = col[win]
            cover[ymin:ymax + 1, xmin:xmax + 1] |= win
    return color, cover


def _transform(
    pos: np.ndarray,
    nor: np.ndarray,
    translate: Vec3 = (0.0, 0.0, 0.0),
    rotate_deg: Vec3 = (0.0, 0.0, 0.0),
    scale: Vec3 = (1.0, 1.0, 1.0),
) -> Tuple[np.ndarray, np.ndarray]:
    p = pos * np.array(scale, dtype=np.float32)
    n = nor / np.where(np.abs(np.array(scale, dtype=np.float32)) > 1e-6, np.array(scale, dtype=np.float32), 1.0)
    rx, ry, rz = [math.radians(a) for a in rotate_deg]
    if rx != 0.0 or ry != 0.0 or rz != 0.0:
        rm = _rot_matrix(rx, ry, rz)
        p = p @ rm.T
        n = n @ rm.T
    norms = np.linalg.norm(n, axis=1, keepdims=True)
    n = n / np.maximum(norms, 1e-6)
    p = p + np.array(translate, dtype=np.float32)
    return p.astype(np.float32), n.astype(np.float32)


def rgb_to_linear_f4(rgb: RGB, shade: float = 1.0, alpha: float = 1.0) -> Tuple[float, float, float, float]:
    def _srgb_to_lin(v: float) -> float:
        v = max(0.0, min(1.0, v))
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return (
        _srgb_to_lin((rgb[0] / 255.0) * shade),
        _srgb_to_lin((rgb[1] / 255.0) * shade),
        _srgb_to_lin((rgb[2] / 255.0) * shade),
        alpha,
    )


class MeshBuilder:
    """Builds multi-material procedural 3D meshes and exports to .glb / .obj."""

    def __init__(self) -> None:
        self.materials: List[PBRMaterial] = []
        self.parts: List[MeshPart] = []

    def add_material(
        self,
        name: str,
        rgb: RGB,
        metallic: float = 0.1,
        roughness: float = 0.7,
        shade: float = 1.0,
        emissive_rgb: Optional[RGB] = None,
        emissive_strength: float = 1.0,
    ) -> int:
        em = (0.0, 0.0, 0.0)
        if emissive_rgb is not None:
            ef = rgb_to_linear_f4(emissive_rgb, emissive_strength)
            em = (ef[0], ef[1], ef[2])
        mat = PBRMaterial(
            name=name,
            base_color=rgb_to_linear_f4(rgb, shade),
            metallic=float(metallic),
            roughness=float(roughness),
            emissive=em,
        )
        self.materials.append(mat)
        return len(self.materials) - 1

    def add_raw(
        self,
        name: str,
        positions: np.ndarray,
        normals: np.ndarray,
        uvs: np.ndarray,
        indices: np.ndarray,
        mat_idx: int,
        pos: Vec3 = (0, 0, 0),
        rot: Vec3 = (0, 0, 0),
        scale: Vec3 = (1, 1, 1),
    ) -> None:
        p, n = _transform(positions, normals, pos, rot, scale)
        self.parts.append(MeshPart(name, p, n, uvs.astype(np.float32), indices.astype(np.uint32), mat_idx))

    def add_box(
        self,
        size: Vec3,
        mat_idx: int,
        pos: Vec3 = (0, 0, 0),
        rot: Vec3 = (0, 0, 0),
        name: str = "box",
        taper_top: Tuple[float, float] = (1.0, 1.0),
    ) -> None:
        hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
        tx, tz = taper_top
        # 6 faces, 4 verts each (flat normals)
        faces = [
            # +Z front
            [(-hx, -hy, hz), (hx, -hy, hz), (hx * tx, hy, hz * tz), (-hx * tx, hy, hz * tz)],
            # -Z back
            [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx * tx, hy, -hz * tz), (hx * tx, hy, -hz * tz)],
            # +X right
            [(hx, -hy, hz), (hx, -hy, -hz), (hx * tx, hy, -hz * tz), (hx * tx, hy, hz * tz)],
            # -X left
            [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx * tx, hy, hz * tz), (-hx * tx, hy, -hz * tz)],
            # +Y top
            [(-hx * tx, hy, hz * tz), (hx * tx, hy, hz * tz), (hx * tx, hy, -hz * tz), (-hx * tx, hy, -hz * tz)],
            # -Y bottom
            [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)],
        ]
        verts, norms, uvs, inds = [], [], [], []
        for fi, quad in enumerate(faces):
            v0, v1, v2, v3 = [np.array(v, dtype=np.float32) for v in quad]
            n = np.cross(v1 - v0, v2 - v0)
            nl = np.linalg.norm(n)
            n = n / max(nl, 1e-6)
            base = fi * 4
            verts.extend([v0, v1, v2, v3])
            norms.extend([n, n, n, n])
            uvs.extend([(0, 0), (1, 0), (1, 1), (0, 1)])
            inds.extend([base, base + 1, base + 2, base, base + 2, base + 3])
        self.add_raw(
            name,
            np.array(verts, dtype=np.float32),
            np.array(norms, dtype=np.float32),
            np.array(uvs, dtype=np.float32),
            np.array(inds, dtype=np.uint32),
            mat_idx,
            pos=pos,
            rot=rot,
        )

    def add_cylinder(
        self,
        radius_top: float,
        radius_bot: float,
        height: float,
        mat_idx: int,
        segments: int = 16,
        pos: Vec3 = (0, 0, 0),
        rot: Vec3 = (0, 0, 0),
        name: str = "cylinder",
    ) -> None:
        hy = height * 0.5
        verts, norms, uvs, inds = [], [], [], []

        # Side wall
        slope = (radius_bot - radius_top) / max(height, 1e-5)
        for i in range(segments + 1):
            u = i / segments
            ang = u * 2.0 * math.pi
            ca, sa = math.cos(ang), math.sin(ang)
            nx, ny, nz = ca, slope, sa
            nl = math.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
            verts.append((radius_bot * ca, -hy, radius_bot * sa))
            norms.append((nx / nl, ny / nl, nz / nl))
            uvs.append((u, 0.0))

            verts.append((radius_top * ca, hy, radius_top * sa))
            norms.append((nx / nl, ny / nl, nz / nl))
            uvs.append((u, 1.0))

        for i in range(segments):
            b = i * 2
            inds.extend([b, b + 2, b + 3, b, b + 3, b + 1])

        # Top cap
        if radius_top > 1e-5:
            c_idx = len(verts)
            verts.append((0.0, hy, 0.0))
            norms.append((0.0, 1.0, 0.0))
            uvs.append((0.5, 0.5))
            ring_start = len(verts)
            for i in range(segments):
                ang = (i / segments) * 2.0 * math.pi
                ca, sa = math.cos(ang), math.sin(ang)
                verts.append((radius_top * ca, hy, radius_top * sa))
                norms.append((0.0, 1.0, 0.0))
                uvs.append((0.5 + 0.5 * ca, 0.5 + 0.5 * sa))
            for i in range(segments):
                inds.extend([c_idx, ring_start + (i + 1) % segments, ring_start + i])

        # Bottom cap
        if radius_bot > 1e-5:
            c_idx = len(verts)
            verts.append((0.0, -hy, 0.0))
            norms.append((0.0, -1.0, 0.0))
            uvs.append((0.5, 0.5))
            ring_start = len(verts)
            for i in range(segments):
                ang = (i / segments) * 2.0 * math.pi
                ca, sa = math.cos(ang), math.sin(ang)
                verts.append((radius_bot * ca, -hy, radius_bot * sa))
                norms.append((0.0, -1.0, 0.0))
                uvs.append((0.5 + 0.5 * ca, 0.5 + 0.5 * sa))
            for i in range(segments):
                inds.extend([c_idx, ring_start + i, ring_start + (i + 1) % segments])

        self.add_raw(
            name,
            np.array(verts, dtype=np.float32),
            np.array(norms, dtype=np.float32),
            np.array(uvs, dtype=np.float32),
            np.array(inds, dtype=np.uint32),
            mat_idx,
            pos=pos,
            rot=rot,
        )

    def add_sphere(
        self,
        radius: float,
        mat_idx: int,
        rings: int = 10,
        sectors: int = 16,
        pos: Vec3 = (0, 0, 0),
        rot: Vec3 = (0, 0, 0),
        scale: Vec3 = (1, 1, 1),
        noise_amp: float = 0.0,
        rng: Optional[np.random.Generator] = None,
        name: str = "sphere",
    ) -> None:
        verts, norms, uvs, inds = [], [], [], []
        # Deterministic noise harmonics for organic rocks/foliage/heads
        freqs = rng.uniform(1.5, 4.2, size=(3, 3)) if (noise_amp > 0 and rng is not None) else None
        phases = rng.uniform(0, 2 * math.pi, size=3) if freqs is not None else None

        for r in range(rings + 1):
            v = r / rings
            phi = v * math.pi
            sp, cp = math.sin(phi), math.cos(phi)
            for s in range(sectors + 1):
                u = s / sectors
                theta = u * 2.0 * math.pi
                st, ct = math.sin(theta), math.cos(theta)
                nx, ny, nz = sp * ct, cp, sp * st
                rad = radius
                if freqs is not None and phases is not None:
                    disp = 0.0
                    for k in range(3):
                        disp += math.sin(nx * freqs[k, 0] + ny * freqs[k, 1] + nz * freqs[k, 2] + phases[k])
                    rad *= (1.0 + (disp / 3.0) * noise_amp)
                verts.append((nx * rad, ny * rad, nz * rad))
                norms.append((nx, ny, nz))
                uvs.append((u, v))

        stride = sectors + 1
        for r in range(rings):
            for s in range(sectors):
                a = r * stride + s
                b = a + 1
                c = a + stride
                d = c + 1
                inds.extend([a, c, b, b, c, d])

        self.add_raw(
            name,
            np.array(verts, dtype=np.float32),
            np.array(norms, dtype=np.float32),
            np.array(uvs, dtype=np.float32),
            np.array(inds, dtype=np.uint32),
            mat_idx,
            pos=pos,
            rot=rot,
            scale=scale,
        )

    def add_lathe(
        self,
        profile: List[Tuple[float, float]],
        mat_idx: int,
        segments: int = 20,
        pos: Vec3 = (0, 0, 0),
        rot: Vec3 = (0, 0, 0),
        name: str = "lathe",
    ) -> None:
        """Revolve a list of (radius, y) points around the Y axis."""
        verts, norms, uvs, inds = [], [], [], []
        n_pts = len(profile)
        for j, (rad, y) in enumerate(profile):
            # Tangent along profile for smooth normal
            r_prev, y_prev = profile[max(0, j - 1)]
            r_next, y_next = profile[min(n_pts - 1, j + 1)]
            dr, dy = r_next - r_prev, y_next - y_prev
            # Outward normal in (r, y) plane is (dy, -dr)
            nr, ny = dy, -dr
            nl = math.hypot(nr, ny) + 1e-6
            nr /= nl
            ny /= nl
            v = j / max(1, n_pts - 1)
            for i in range(segments + 1):
                u = i / segments
                ang = u * 2.0 * math.pi
                ca, sa = math.cos(ang), math.sin(ang)
                verts.append((rad * ca, y, rad * sa))
                norms.append((nr * ca, ny, nr * sa))
                uvs.append((u, v))

        stride = segments + 1
        for j in range(n_pts - 1):
            for i in range(segments):
                a = j * stride + i
                b = a + 1
                c = a + stride
                d = c + 1
                inds.extend([a, b, d, a, d, c])

        self.add_raw(
            name,
            np.array(verts, dtype=np.float32),
            np.array(norms, dtype=np.float32),
            np.array(uvs, dtype=np.float32),
            np.array(inds, dtype=np.uint32),
            mat_idx,
            pos=pos,
            rot=rot,
        )

    def stats(self) -> Dict[str, int]:
        v_count = sum(len(p.positions) for p in self.parts)
        t_count = sum(len(p.indices) // 3 for p in self.parts)
        return {"vertices": int(v_count), "triangles": int(t_count), "parts": len(self.parts), "materials": len(self.materials)}

    # -----------------------------------------------------------------------
    # Binary glTF 2.0 (.glb) exporter (with optional embedded PBR textures!)
    # -----------------------------------------------------------------------

    def export_glb(self, path: Path, bake_pbr_textures: bool = False, tex_size: int = 256) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)

        bin_chunks = bytearray()
        buffer_views = []
        accessors = []
        primitives = []

        def _append_buffer(data: bytes, target: Optional[int] = None) -> int:
            # 4-byte align
            while len(bin_chunks) % 4 != 0:
                bin_chunks.append(0)
            offset = len(bin_chunks)
            bin_chunks.extend(data)
            bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
            if target is not None:
                bv["target"] = target
            buffer_views.append(bv)
            return len(buffer_views) - 1

        # Group parts by material for compact draw calls
        grouped: Dict[int, List[MeshPart]] = {}
        for part in self.parts:
            grouped.setdefault(part.material_index, []).append(part)

        for mat_idx, plist in grouped.items():
            all_pos, all_nor, all_uv, all_ind = [], [], [], []
            v_off = 0
            for p in plist:
                all_pos.append(p.positions)
                all_nor.append(p.normals)
                all_uv.append(p.uvs)
                all_ind.append(p.indices + v_off)
                v_off += len(p.positions)

            pos_arr = np.concatenate(all_pos, axis=0).astype("<f4")
            nor_arr = np.concatenate(all_nor, axis=0).astype("<f4")
            uv_arr = np.concatenate(all_uv, axis=0).astype("<f4")
            ind_arr = np.concatenate(all_ind, axis=0).astype("<u4")

            bv_pos = _append_buffer(pos_arr.tobytes(), 34962)
            bv_nor = _append_buffer(nor_arr.tobytes(), 34962)
            bv_uv = _append_buffer(uv_arr.tobytes(), 34962)
            bv_ind = _append_buffer(ind_arr.tobytes(), 34963)

            acc_pos = len(accessors)
            accessors.append({
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": int(len(pos_arr)),
                "type": "VEC3",
                "min": [float(x) for x in pos_arr.min(axis=0)],
                "max": [float(x) for x in pos_arr.max(axis=0)],
            })
            acc_nor = len(accessors)
            accessors.append({
                "bufferView": bv_nor,
                "componentType": 5126,
                "count": int(len(nor_arr)),
                "type": "VEC3",
            })
            acc_uv = len(accessors)
            accessors.append({
                "bufferView": bv_uv,
                "componentType": 5126,
                "count": int(len(uv_arr)),
                "type": "VEC2",
            })
            acc_ind = len(accessors)
            accessors.append({
                "bufferView": bv_ind,
                "componentType": 5125,
                "count": int(len(ind_arr)),
                "type": "SCALAR",
            })

            primitives.append({
                "attributes": {"POSITION": acc_pos, "NORMAL": acc_nor, "TEXCOORD_0": acc_uv},
                "indices": acc_ind,
                "material": mat_idx,
            })

        images = []
        textures = []
        gltf_mats = []

        if bake_pbr_textures:
            import io
            from .textures_2d import _height_to_normal, tileable_fbm

            for mi, m in enumerate(self.materials):
                rng = np.random.default_rng(1000 + mi * 37)
                # Synthesize micro-surface grain & bump matching material metallic/roughness
                n_grain = tileable_fbm(tex_size, base_freq=8, octaves=4, rng=rng, aspect_x=2.0 if m.metallic > 0.5 else 1.0)
                n_grime = tileable_fbm(tex_size, base_freq=4, octaves=3, rng=rng)
                base_srgb = np.array([pow(max(0.0, c), 1.0 / 2.2) for c in m.base_color[:3]], dtype=np.float32)

                albedo = np.clip(base_srgb[None, None, :] * (0.82 + 0.28 * n_grain[..., None] - 0.12 * n_grime[..., None]), 0.0, 1.0)
                buf_a = io.BytesIO()
                Image.fromarray((albedo * 255).astype(np.uint8), mode="RGB").save(buf_a, format="PNG")
                bv_a = _append_buffer(buf_a.getvalue())
                img_a_idx = len(images)
                images.append({"bufferView": bv_a, "mimeType": "image/png", "name": f"{m.name}_albedo"})
                tex_a_idx = len(textures)
                textures.append({"source": img_a_idx})

                # Normal map
                nor_u8 = _height_to_normal(n_grain, strength=2.4)
                buf_n = io.BytesIO()
                Image.fromarray(nor_u8, mode="RGB").save(buf_n, format="PNG")
                bv_n = _append_buffer(buf_n.getvalue())
                img_n_idx = len(images)
                images.append({"bufferView": bv_n, "mimeType": "image/png", "name": f"{m.name}_normal"})
                tex_n_idx = len(textures)
                textures.append({"source": img_n_idx})

                # ORM (R=AO, G=Roughness, B=Metallic)
                ao_ch = np.clip((0.75 + 0.25 * n_grain) * 255, 0, 255).astype(np.uint8)
                rough_ch = np.clip((m.roughness * (0.75 + 0.45 * n_grime)) * 255, 15, 250).astype(np.uint8)
                metal_ch = np.full((tex_size, tex_size), int(np.clip(m.metallic * 255, 0, 255)), dtype=np.uint8)
                orm = np.stack([ao_ch, rough_ch, metal_ch], axis=-1)
                buf_o = io.BytesIO()
                Image.fromarray(orm, mode="RGB").save(buf_o, format="PNG")
                bv_o = _append_buffer(buf_o.getvalue())
                img_o_idx = len(images)
                images.append({"bufferView": bv_o, "mimeType": "image/png", "name": f"{m.name}_orm"})
                tex_o_idx = len(textures)
                textures.append({"source": img_o_idx})

                entry = {
                    "name": m.name,
                    "pbrMetallicRoughness": {
                        "baseColorTexture": {"index": tex_a_idx},
                        "metallicRoughnessTexture": {"index": tex_o_idx},
                        "metallicFactor": 1.0,
                        "roughnessFactor": 1.0,
                    },
                    "normalTexture": {"index": tex_n_idx, "scale": 0.8},
                    "occlusionTexture": {"index": tex_o_idx, "strength": 0.6},
                    "doubleSided": False,
                }
                if any(c > 0.001 for c in m.emissive):
                    entry["emissiveFactor"] = [round(min(1.0, x), 4) for x in m.emissive]
                gltf_mats.append(entry)
        else:
            for m in self.materials:
                entry = {
                    "name": m.name,
                    "pbrMetallicRoughness": {
                        "baseColorFactor": [round(x, 4) for x in m.base_color],
                        "metallicFactor": round(m.metallic, 4),
                        "roughnessFactor": round(m.roughness, 4),
                    },
                    "doubleSided": False,
                }
                if any(c > 0.001 for c in m.emissive):
                    entry["emissiveFactor"] = [round(min(1.0, x), 4) for x in m.emissive]
                gltf_mats.append(entry)

        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)

        gltf = {
            "asset": {"version": "2.0", "generator": "CodeForge Studio Procedural 3D"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0, "name": path.stem}],
            "meshes": [{"name": path.stem, "primitives": primitives}],
            "materials": gltf_mats,
            "buffers": [{"byteLength": len(bin_chunks)}],
            "bufferViews": buffer_views,
            "accessors": accessors,
        }
        if images:
            gltf["images"] = images
            gltf["textures"] = textures

        json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
        while len(json_bytes) % 4 != 0:
            json_bytes += b" "

        total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunks)
        with open(path, "wb") as f:
            f.write(struct.pack("<III", 0x46546C67, 2, total_len))
            f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
            f.write(json_bytes)
            f.write(struct.pack("<II", len(bin_chunks), 0x004E4942))
            f.write(bin_chunks)

        return path

    # -----------------------------------------------------------------------
    # Wavefront .obj exporter
    # -----------------------------------------------------------------------

    def export_obj(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# Generated by CodeForge Studio Procedural 3D"]
        v_off = 1
        for p in self.parts:
            lines.append(f"o {p.name}")
            for x, y, z in p.positions:
                lines.append(f"v {x:.5f} {y:.5f} {z:.5f}")
            for x, y, z in p.normals:
                lines.append(f"vn {x:.5f} {y:.5f} {z:.5f}")
            for u, v in p.uvs:
                lines.append(f"vt {u:.5f} {v:.5f}")
            tris = p.indices.reshape(-1, 3)
            for a, b, c in tris:
                ia, ib, ic = int(a) + v_off, int(b) + v_off, int(c) + v_off
                lines.append(f"f {ia}/{ia}/{ia} {ib}/{ib}/{ib} {ic}/{ic}/{ic}")
            v_off += len(p.positions)
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    # -----------------------------------------------------------------------
    # Pure-Python software 3D preview renderer (no GPU / no browser required!)
    # -----------------------------------------------------------------------

    def render_preview(self, path: Path, size: int = 512) -> Path:
        """Render a clean shaded 3/4 preview thumbnail of the 3D mesh."""
        path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGBA", (size, size), (22, 26, 34, 255))
        draw = ImageDraw.Draw(img)

        # Subtle vertical studio backdrop gradient
        for y in range(size):
            t = y / max(1, size - 1)
            bg = (int(28 - 10 * t), int(33 - 12 * t), int(44 - 14 * t), 255)
            draw.line([(0, y), (size, y)], fill=bg)

        if not self.parts:
            img.save(path)
            return path

        all_pts = np.concatenate([p.positions for p in self.parts], axis=0)
        bmin, bmax = all_pts.min(axis=0), all_pts.max(axis=0)
        center = (bmin + bmax) * 0.5
        # 3/4 isometric-style camera rotation
        rot = _rot_matrix(math.radians(22), math.radians(-38), 0.0)
        light_dir = np.array([0.45, 0.72, 0.52], dtype=np.float32)
        light_dir /= np.linalg.norm(light_dir)
        fill_dir = np.array([-0.6, 0.25, 0.45], dtype=np.float32)
        fill_dir /= np.linalg.norm(fill_dir)

        # Frame the model: fit its projected silhouette to ~84% of the image, whatever its shape (long guns, tall characters).
        proj = (all_pts - center) @ rot.T
        pmin, pmax = proj.min(axis=0), proj.max(axis=0)
        scale = (size * 0.84) / max(float(pmax[0] - pmin[0]), float(pmax[1] - pmin[1]), 1e-4)
        off_x = -float(pmin[0] + pmax[0]) * 0.5 * scale
        off_y = float(pmin[1] + pmax[1]) * 0.5 * scale

        # Soft contact shadow under grounded models.
        if bmin[1] > -0.05 and (bmax[1] - bmin[1]) > 0.05:
            foot = np.array([[bmin[0], bmin[1], bmin[2]], [bmax[0], bmin[1], bmin[2]], [bmin[0], bmin[1], bmax[2]], [bmax[0], bmin[1], bmax[2]]])
            fp = (foot - center) @ rot.T
            sx = size * 0.5 + off_x + fp[:, 0] * scale
            sy = size * 0.5 + off_y - fp[:, 1] * scale
            shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ImageDraw.Draw(shadow).ellipse([float(sx.min()), float(sy.min()), float(sx.max()), float(sy.max())], fill=(0, 0, 0, 110))
            from PIL import ImageFilter
            img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(size * 0.02)))
            draw = ImageDraw.Draw(img)

        # Z-buffered, smooth-shaded rasterizer, rendered at 2x and downsampled for anti-aliasing.
        ss = 2
        R = size * ss
        items = []
        for part in self.parts:
            mat = self.materials[part.material_index]
            items.append({"pos": part.positions, "nor": part.normals, "ind": part.indices,
                          "base": [pow(max(0.0, c), 1.0 / 2.2) for c in mat.base_color[:3]],
                          "emissive": [pow(max(0.0, c), 1.0 / 2.2) for c in mat.emissive],
                          "roughness": float(mat.roughness), "metallic": float(mat.metallic)})
        color, cover = rasterize(items, rot, center, R, scale * ss, off_x * ss, off_y * ss, light_dir, fill_dir)

        if cover.any():
            fg = Image.fromarray((color * 255.0).astype(np.uint8), "RGB").resize((size, size), Image.Resampling.BOX)
            alpha = Image.fromarray((cover * 255).astype(np.uint8), "L").resize((size, size), Image.Resampling.BOX)
            img.paste(fg, (0, 0), alpha)
        img.save(path)
        return path
