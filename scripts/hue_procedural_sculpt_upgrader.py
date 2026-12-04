#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HUE 1880 PROCEDURAL SCULPTURE & HERITAGE GLB UPGRADER
-----------------------------------------------------
Kế thừa 100% hình học & tọa độ v2_satellite_1to1 của tệp .glb hiện hữu, bổ sung
các cụm kiến trúc, điêu khắc, nội thất & cảnh quan Huế 1880 theo chuẩn:
  - 1 Prototype + Instancing (nhiều glTF Node TRS dùng chung 1 Mesh prototype)
  - Smooth Cubic Bezier Sweep & Rotational Lathe (tính pháp tuyến mượt)
  - Tọa độ UV tỉ lệ mét thực (TEXCOORD_0) + Vertex AO (COLOR_0 -> aHueOcc)
  - Tên vật liệu khớp 100% HuePbrMaterialLibrary (pbr_materials.js)
  - Khóa cứng biên hộp bao v2_bounds_plan và ngưỡng poly_budget (85%..99%)
"""

import hashlib
import json
import math
import pathlib
import struct
import sys
from typing import Dict, List, Optional, Tuple

import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from refit_glbs_to_v2 import (  # noqa: E402
    append_buffer_view,
    get_world_matrices,
    read_glb,
    write_glb,
    xpt,
)


def _srgb_hex_to_linear_rgba(hex_str: str, alpha: float = 1.0) -> List[float]:
    h = hex_str.lstrip("#")
    vals = []
    for k in (0, 2, 4):
        c = int(h[k : k + 2], 16) / 255.0
        lin = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        vals.append(round(lin, 5))
    vals.append(round(alpha, 5))
    return vals


# Bảng vật liệu chuẩn khớp pbr_materials.js & hue_realism_shaders.js
HUE_MAT_DEFS: Dict[str, dict] = {
    "Mat_hoang_luu_ly": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#D69B24"),
        "metallicFactor": 0.10,
        "roughnessFactor": 0.22,
    },
    "Mat_thanh_luu_ly": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#1E6B7B"),
        "metallicFactor": 0.10,
        "roughnessFactor": 0.22,
    },
    "Mat_ngoi_liet": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#8E4A36"),
        "metallicFactor": 0.02,
        "roughnessFactor": 0.76,
    },
    "Mat_son_son": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#8C1E19"),
        "metallicFactor": 0.06,
        "roughnessFactor": 0.24,
    },
    "Mat_go_lim_den": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#3D2418"),
        "metallicFactor": 0.04,
        "roughnessFactor": 0.52,
    },
    "Mat_thep_vang": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#D9AE3A"),
        "metallicFactor": 0.90,
        "roughnessFactor": 0.22,
    },
    "Mat_dong_co_patina": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#4E6354"),
        "metallicFactor": 0.82,
        "roughnessFactor": 0.36,
    },
    "Mat_phap_lam_hue": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#22577A"),
        "metallicFactor": 0.14,
        "roughnessFactor": 0.18,
    },
    "Mat_su_men_lam": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#D5E1E4"),
        "metallicFactor": 0.10,
        "roughnessFactor": 0.18,
    },
    "Mat_da_thanh": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#6E716D"),
        "metallicFactor": 0.03,
        "roughnessFactor": 0.80,
    },
    "Mat_gach_bat_trang": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#9B644C"),
        "metallicFactor": 0.03,
        "roughnessFactor": 0.66,
    },
    "Mat_gach_vo_co": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#845E4C"),
        "metallicFactor": 0.02,
        "roughnessFactor": 0.84,
    },
    "Mat_tuong_voi": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#DDD0BC"),
        "metallicFactor": 0.02,
        "roughnessFactor": 0.80,
    },
    "Mat_than_cay": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#523C2B"),
        "metallicFactor": 0.0,
        "roughnessFactor": 0.88,
    },
    "Mat_la_cay": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#2F5A2B"),
        "metallicFactor": 0.0,
        "roughnessFactor": 0.74,
    },
    "Mat_la_sen": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#386E34"),
        "metallicFactor": 0.0,
        "roughnessFactor": 0.66,
    },
    "Mat_hoa_sen": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#E07394"),
        "metallicFactor": 0.0,
        "roughnessFactor": 0.58,
    },
    "Mat_co_xanh": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#395428"),
        "metallicFactor": 0.0,
        "roughnessFactor": 0.88,
    },
    "Mat_vai_co_do": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#B8251E"),
        "metallicFactor": 0.02,
        "roughnessFactor": 0.75,
    },
    "LanternEmissive": {
        "baseColorFactor": _srgb_hex_to_linear_rgba("#F5B841"),
        "metallicFactor": 0.05,
        "roughnessFactor": 0.35,
        "emissiveFactor": [0.95, 0.62, 0.16],
    },
}


class SculptPrim:
    """Chứa dữ liệu đỉnh trong không gian Z-up địa phương trước khi chuyển sang glTF Y-up."""

    def __init__(self, mat_key: str):
        self.mat_key = mat_key
        self.pos: List[Tuple[float, float, float]] = []
        self.nrm: List[Tuple[float, float, float]] = []
        self.uv: List[Tuple[float, float]] = []
        self.col: List[Tuple[float, float, float, float]] = []
        self.idx: List[int] = []

    @property
    def tri_count(self) -> int:
        return len(self.idx) // 3

    def add_quad(
        self,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        p2: Tuple[float, float, float],
        p3: Tuple[float, float, float],
        uv_scale: float = 0.5,
        ao_vals: Tuple[float, float, float, float] = (0.94, 0.94, 0.94, 0.94),
    ) -> None:
        v0 = np.array(p0, dtype=np.float64)
        v1 = np.array(p1, dtype=np.float64)
        v2 = np.array(p2, dtype=np.float64)
        n = np.cross(v1 - v0, v2 - v0)
        ln = float(np.linalg.norm(n))
        if ln < 1e-10:
            return
        nt = (float(n[0] / ln), float(n[1] / ln), float(n[2] / ln))
        u_len = float(np.linalg.norm(v1 - v0)) * uv_scale
        v_len = float(np.linalg.norm(np.array(p3, dtype=np.float64) - v0)) * uv_scale
        uvs = [(0.0, v_len), (u_len, v_len), (u_len, 0.0), (0.0, 0.0)]
        base = len(self.pos)
        for p, uv, ao in zip((p0, p1, p2, p3), uvs, ao_vals):
            self.pos.append((float(p[0]), float(p[1]), float(p[2])))
            self.nrm.append(nt)
            self.uv.append((float(uv[0]), float(uv[1])))
            a = float(max(0.42, min(1.0, ao)))
            self.col.append((a, a, a, 1.0))
        self.idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])

    def add_tri(
        self,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        p2: Tuple[float, float, float],
        uv0: Tuple[float, float] = (0.0, 0.0),
        uv1: Tuple[float, float] = (1.0, 0.0),
        uv2: Tuple[float, float] = (0.5, 1.0),
        ao_vals: Tuple[float, float, float] = (0.92, 0.92, 0.92),
    ) -> None:
        v0 = np.array(p0, dtype=np.float64)
        v1 = np.array(p1, dtype=np.float64)
        v2 = np.array(p2, dtype=np.float64)
        n = np.cross(v1 - v0, v2 - v0)
        ln = float(np.linalg.norm(n))
        if ln < 1e-10:
            return
        nt = (float(n[0] / ln), float(n[1] / ln), float(n[2] / ln))
        base = len(self.pos)
        for p, uv, ao in zip((p0, p1, p2), (uv0, uv1, uv2), ao_vals):
            self.pos.append((float(p[0]), float(p[1]), float(p[2])))
            self.nrm.append(nt)
            self.uv.append((float(uv[0]), float(uv[1])))
            a = float(max(0.42, min(1.0, ao)))
            self.col.append((a, a, a, 1.0))
        self.idx.extend([base, base + 1, base + 2])

    def add_smooth_grid(
        self,
        verts: np.ndarray,
        uvs: np.ndarray,
        tris: np.ndarray,
        aos: np.ndarray,
        weld_seam_cols: Optional[int] = None,
    ) -> None:
        """Thêm lưới mịn và tính pháp tuyến trung bình theo diện tích (Shade Smooth)."""
        if len(tris) == 0 or len(verts) == 0:
            return
        v_arr = np.asarray(verts, dtype=np.float64)
        t_arr = np.asarray(tris, dtype=np.int32)
        p0 = v_arr[t_arr[:, 0]]
        p1 = v_arr[t_arr[:, 1]]
        p2 = v_arr[t_arr[:, 2]]
        fn = np.cross(p1 - p0, p2 - p0)
        vn = np.zeros_like(v_arr)
        np.add.at(vn, t_arr[:, 0], fn)
        np.add.at(vn, t_arr[:, 1], fn)
        np.add.at(vn, t_arr[:, 2], fn)
        if weld_seam_cols and weld_seam_cols > 2:
            rows = len(v_arr) // weld_seam_cols
            for r in range(rows):
                i0 = r * weld_seam_cols
                i1 = i0 + weld_seam_cols - 1
                avg = vn[i0] + vn[i1]
                vn[i0] = avg
                vn[i1] = avg
        nl = np.linalg.norm(vn, axis=1, keepdims=True)
        vn = np.where(nl > 1e-10, vn / np.clip(nl, 1e-10, None), np.array([0.0, 0.0, 1.0]))
        base = len(self.pos)
        for v, n, uv, ao in zip(v_arr, vn, uvs, aos):
            self.pos.append((float(v[0]), float(v[1]), float(v[2])))
            self.nrm.append((float(n[0]), float(n[1]), float(n[2])))
            self.uv.append((float(uv[0]), float(uv[1])))
            a = float(max(0.42, min(1.0, ao)))
            self.col.append((a, a, a, 1.0))
        for a, b, c in t_arr:
            self.idx.extend([base + int(a), base + int(b), base + int(c)])


class SculptMesh:
    """Bộ dựng hình Z-up nhiều vật liệu, chuyển đổi sang glTF Y-up chuẩn xác."""

    def __init__(self, name: str):
        self.name = name
        self.prims: Dict[str, SculptPrim] = {}

    def prim(self, mat_key: str) -> SculptPrim:
        if mat_key not in self.prims:
            self.prims[mat_key] = SculptPrim(mat_key)
        return self.prims[mat_key]

    @property
    def tri_count(self) -> int:
        return sum(p.tri_count for p in self.prims.values())

    def add_box(
        self,
        mat: str,
        cx: float,
        cy: float,
        z0: float,
        sx: float,
        sy: float,
        sz: float,
        uv_scale: float = 0.45,
        ao_bot: float = 0.72,
        ao_top: float = 0.96,
        omit_bottom: bool = True,
    ) -> None:
        hx, hy = sx * 0.5, sy * 0.5
        x0, x1 = cx - hx, cx + hx
        y0, y1 = cy - hy, cy + hy
        z1 = z0 + sz
        pr = self.prim(mat)
        pr.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), uv_scale, (ao_bot, ao_bot, ao_top, ao_top))
        pr.add_quad((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), uv_scale, (ao_bot, ao_bot, ao_top, ao_top))
        pr.add_quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), uv_scale, (ao_bot, ao_bot, ao_top, ao_top))
        pr.add_quad((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), uv_scale, (ao_bot, ao_bot, ao_top, ao_top))
        pr.add_quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), uv_scale, (ao_top, ao_top, ao_top, ao_top))
        if not omit_bottom:
            pr.add_quad((x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0), uv_scale, (ao_bot, ao_bot, ao_bot, ao_bot))

    def add_lathe_z(
        self,
        mat: str,
        cx: float,
        cy: float,
        profile_rz: List[Tuple[float, float]],
        segs: int = 24,
        ao_bot: float = 0.74,
        ao_top: float = 0.96,
        flute_amp: float = 0.0,
        flute_freq: int = 0,
        cap_top: bool = True,
        cap_bottom: bool = False,
    ) -> None:
        m_rings = len(profile_rz)
        verts, uvs, aos, tris = [], [], [], []
        z0 = profile_rz[0][1]
        z_span = max(abs(profile_rz[-1][1] - z0), 1e-4)
        stride = segs + 1
        for j, (r_b, zv) in enumerate(profile_rz):
            t_v = (zv - z0) / z_span
            ao = ao_bot + (ao_top - ao_bot) * max(0.0, min(1.0, t_v))
            for i in range(stride):
                ang = (2.0 * math.pi * (i % segs)) / segs
                mod = 1.0 + flute_amp * math.cos(flute_freq * ang) if flute_freq > 0 else 1.0
                rr = max(0.0, r_b * mod)
                verts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang), zv))
                uvs.append((i / float(segs) * max(1.0, 2.0 * math.pi * max(r_b, 0.15)), t_v * z_span * 0.5))
                aos.append(ao)
        for j in range(m_rings - 1):
            r0, _ = profile_rz[j]
            r1, _ = profile_rz[j + 1]
            if r0 < 1e-6 and r1 < 1e-6:
                continue
            for i in range(segs):
                a = j * stride + i
                b = j * stride + i + 1
                c = (j + 1) * stride + i + 1
                d = (j + 1) * stride + i
                if r0 >= 1e-6:
                    tris.append((a, b, c))
                if r1 >= 1e-6:
                    tris.append((a, c, d))
        self.prim(mat).add_smooth_grid(
            np.array(verts), np.array(uvs), np.array(tris), np.array(aos), weld_seam_cols=stride
        )
        if cap_top and profile_rz[-1][0] > 1e-4:
            rt, zt = profile_rz[-1]
            pr = self.prim(mat)
            for i in range(segs):
                a0 = 2.0 * math.pi * i / segs
                a1 = 2.0 * math.pi * (i + 1) / segs
                pr.add_tri(
                    (cx, cy, zt),
                    (cx + rt * math.cos(a0), cy + rt * math.sin(a0), zt),
                    (cx + rt * math.cos(a1), cy + rt * math.sin(a1), zt),
                    ao_vals=(ao_top, ao_top, ao_top),
                )
        if cap_bottom and profile_rz[0][0] > 1e-4:
            rb, zb = profile_rz[0]
            pr = self.prim(mat)
            for i in range(segs):
                a0 = 2.0 * math.pi * i / segs
                a1 = 2.0 * math.pi * (i + 1) / segs
                pr.add_tri(
                    (cx, cy, zb),
                    (cx + rb * math.cos(a1), cy + rb * math.sin(a1), zb),
                    (cx + rb * math.cos(a0), cy + rb * math.sin(a0), zb),
                    ao_vals=(ao_bot, ao_bot, ao_bot),
                )

    def add_bezier_sweep(
        self,
        mat: str,
        ctrl_pts: List[Tuple[float, float, float]],
        radii: List[float],
        n_steps: int = 24,
        n_sides: int = 10,
        ao_val: float = 0.86,
        cap_ends: bool = True,
    ) -> None:
        """Quét ống tròn thuôn mượt dọc đường cong Cubic Bezier (dùng cho Rồng, đầu đao, cành cây)."""
        pts_c = np.array(ctrl_pts, dtype=np.float64)
        assert len(pts_c) >= 4
        ts = np.linspace(0.0, 1.0, n_steps + 1)
        curve = np.zeros((n_steps + 1, 3), dtype=np.float64)
        tangents = np.zeros((n_steps + 1, 3), dtype=np.float64)
        p0, p1, p2, p3 = pts_c[0], pts_c[1], pts_c[2], pts_c[3]
        for k, t in enumerate(ts):
            u = 1.0 - t
            curve[k] = (u**3) * p0 + 3 * (u**2) * t * p1 + 3 * u * (t**2) * p2 + (t**3) * p3
            tang = 3 * (u**2) * (p1 - p0) + 6 * u * t * (p2 - p1) + 3 * (t**2) * (p3 - p2)
            ln = float(np.linalg.norm(tang))
            tangents[k] = tang / ln if ln > 1e-8 else np.array([0.0, 0.0, 1.0])

        # Parallel transport frame (Bishop)
        t0 = tangents[0]
        ref = np.array([0.0, 0.0, 1.0]) if abs(t0[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        nrm_vec = np.cross(t0, ref)
        nrm_vec /= max(1e-8, float(np.linalg.norm(nrm_vec)))
        bin_vec = np.cross(t0, nrm_vec)

        r_interp = np.interp(ts, np.linspace(0.0, 1.0, len(radii)), radii)
        stride = n_sides + 1
        verts, uvs, aos, tris = [], [], [], []
        for k in range(n_steps + 1):
            tk = tangents[k]
            if k > 0:
                axis = np.cross(tangents[k - 1], tk)
                al = float(np.linalg.norm(axis))
                if al > 1e-7:
                    axis /= al
                    ang = math.acos(max(-1.0, min(1.0, float(np.dot(tangents[k - 1], tk)))))
                    ca, sa = math.cos(ang), math.sin(ang)
                    nrm_vec = nrm_vec * ca + np.cross(axis, nrm_vec) * sa + axis * float(np.dot(axis, nrm_vec)) * (1 - ca)
                    nrm_vec /= max(1e-8, float(np.linalg.norm(nrm_vec)))
                    bin_vec = np.cross(tk, nrm_vec)
            rk = max(1e-4, float(r_interp[k]))
            ck = curve[k]
            for s in range(stride):
                a = 2.0 * math.pi * (s % n_sides) / n_sides
                off = rk * (math.cos(a) * nrm_vec + math.sin(a) * bin_vec)
                verts.append((ck[0] + off[0], ck[1] + off[1], ck[2] + off[2]))
                uvs.append((s / float(n_sides), ts[k] * 2.0))
                aos.append(ao_val)
        for k in range(n_steps):
            for s in range(n_sides):
                a = k * stride + s
                b = k * stride + s + 1
                c = (k + 1) * stride + s + 1
                d = (k + 1) * stride + s
                tris.append((a, b, c))
                tris.append((a, c, d))
        self.prim(mat).add_smooth_grid(
            np.array(verts), np.array(uvs), np.array(tris), np.array(aos), weld_seam_cols=stride
        )
        if cap_ends:
            pr = self.prim(mat)
            for idx_end, sign in ((0, -1), (n_steps, 1)):
                c_pt = tuple(curve[idx_end])
                ring_start = idx_end * stride
                for s in range(n_sides):
                    va = tuple(verts[ring_start + s])
                    vb = tuple(verts[ring_start + s + 1])
                    if sign > 0:
                        pr.add_tri(c_pt, va, vb, ao_vals=(ao_val, ao_val, ao_val))
                    else:
                        pr.add_tri(c_pt, vb, va, ao_vals=(ao_val, ao_val, ao_val))

    def add_cylinder_axis(
        self,
        mat: str,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        r0: float,
        r1: float,
        segs: int = 16,
        ao_val: float = 0.84,
    ) -> None:
        v0 = np.array(p0, dtype=np.float64)
        v1 = np.array(p1, dtype=np.float64)
        axis = v1 - v0
        ln = float(np.linalg.norm(axis))
        if ln < 1e-6:
            return
        d = axis / ln
        ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        u = np.cross(d, ref)
        u /= float(np.linalg.norm(u))
        v = np.cross(d, u)
        stride = segs + 1
        verts, uvs, aos, tris = [], [], [], []
        for idx_r, (pt, rr, vv) in enumerate(((v0, r0, 0.0), (v1, r1, ln * 0.5))):
            for s in range(stride):
                a = 2.0 * math.pi * (s % segs) / segs
                off = rr * (math.cos(a) * u + math.sin(a) * v)
                verts.append((pt[0] + off[0], pt[1] + off[1], pt[2] + off[2]))
                uvs.append((s / float(segs), vv))
                aos.append(ao_val)
        for s in range(segs):
            a = s
            b = s + 1
            c = stride + s + 1
            d_i = stride + s
            tris.append((a, b, c))
            tris.append((a, c, d_i))
        self.prim(mat).add_smooth_grid(
            np.array(verts), np.array(uvs), np.array(tris), np.array(aos), weld_seam_cols=stride
        )

    def add_hue_curved_roof(
        self,
        mat_tile: str,
        mat_ridge: str,
        cx: float,
        cy: float,
        z_eave: float,
        span_x: float,
        span_y: float,
        height: float,
        rib_step_x: float = 0.42,
    ) -> None:
        """Mái cong cung đình Huế 1880 (võng mềm 28-31°, dải ngói ống âm dương nổi 3D & bờ nóc)."""
        hx, hy = span_x * 0.5, span_y * 0.5
        nx = max(6, int(round(span_x / rib_step_x)))
        ny = 6
        verts, uvs, aos, tris = [], [], [], []
        stride = nx + 1
        for side in (-1.0, 1.0):
            base_v = len(verts)
            for j in range(ny + 1):
                t_y = j / float(ny)  # 0 at ridge -> 1 at eave
                # Đường cong võng đặc trưng mái Huế
                curve_z = z_eave + height * ((1.0 - t_y) ** 1.38)
                y_pos = cy + side * (t_y * hy)
                ao = 0.96 - 0.18 * (t_y ** 1.5)
                for i in range(stride):
                    t_x = i / float(nx)
                    x_pos = cx - hx + t_x * span_x
                    # Đầu đao góc mái cong nhẹ thanh thoát
                    corner_lift = 0.18 * (t_y ** 2.2) * ((abs(t_x * 2.0 - 1.0)) ** 3.2)
                    verts.append((x_pos, y_pos, curve_z + corner_lift))
                    uvs.append((t_x * span_x * 0.65, t_y * hy * 0.65))
                    aos.append(ao)
            for j in range(ny):
                for i in range(nx):
                    a = base_v + j * stride + i
                    b = base_v + j * stride + i + 1
                    c = base_v + (j + 1) * stride + i + 1
                    d = base_v + (j + 1) * stride + i
                    if side > 0:
                        tris.append((a, b, c))
                        tris.append((a, c, d))
                    else:
                        tris.append((a, c, b))
                        tris.append((a, d, c))
        self.prim(mat_tile).add_smooth_grid(np.array(verts), np.array(uvs), np.array(tris), np.array(aos))

        # Các dải ngói ống âm dương nổi 3D dọc mái (mật độ vừa đủ giữ poly budget tối ưu)
        n_ribs = max(4, int(round(span_x / (rib_step_x * 2.2))))
        for r_i in range(n_ribs + 1):
            rx = cx - hx + 0.18 + (span_x - 0.36) * (r_i / float(n_ribs))
            for side in (-1.0, 1.0):
                self.add_cylinder_axis(
                    mat_tile,
                    (rx, cy, z_eave + height + 0.04),
                    (rx, cy + side * (hy - 0.05), z_eave + 0.04),
                    0.075,
                    0.082,
                    segs=6,
                    ao_val=0.88,
                )
        # Bờ nóc & con lươn đầu mái
        self.add_box(mat_ridge, cx, cy, z_eave + height - 0.06, span_x + 0.18, 0.24, 0.28, ao_bot=0.82, ao_top=0.98)


class GlbSceneAppender:
    """Nạp GLB hiện hữu, gắn các Prototype & Instance mới chuẩn v2_satellite_1to1, kiểm soát poly_budget."""

    def __init__(self, tile_meta: dict, repo_root: pathlib.Path = REPO):
        self.tile = tile_meta
        self.repo = repo_root
        self.glb_path = repo_root / tile_meta["glb_path"]
        self.gltf, self.bin_data = read_glb(self.glb_path)
        self.cx = float(tile_meta["center"]["x"])
        self.cy = float(tile_meta["center"]["y"])
        self.ez = float(tile_meta["elevation_z"])
        b = tile_meta["bounds"]
        self.bx0, self.bx1 = float(b["x_min"]), float(b["x_max"])
        self.by0, self.by1 = float(b["y_min"]), float(b["y_max"])
        self.poly_budget = int(tile_meta["poly_budget"])
        self.base_tris = self._count_reachable_tris()
        self.added_tris = 0
        self.mat_cache: Dict[str, int] = {}

    def _count_reachable_tris(self) -> int:
        accs = self.gltf.get("accessors") or []
        nodes = self.gltf.get("nodes") or []
        meshes = self.gltf.get("meshes") or []
        roots = (self.gltf.get("scenes") or [{}])[self.gltf.get("scene", 0)].get("nodes") or []
        reach, stk = set(), list(roots)
        while stk:
            i = stk.pop()
            if i in reach or not (0 <= i < len(nodes)):
                continue
            reach.add(i)
            stk.extend(nodes[i].get("children") or [])
        tot = 0
        for ni in reach:
            n = nodes[ni]
            if "mesh" not in n:
                continue
            for prim in meshes[n["mesh"]].get("primitives") or []:
                if "indices" in prim:
                    tot += accs[prim["indices"]]["count"] // 3
                else:
                    tot += accs[prim["attributes"]["POSITION"]]["count"] // 3
        return tot

    @property
    def total_tris(self) -> int:
        return self.base_tris + self.added_tris

    @property
    def remaining_tris(self) -> int:
        return max(0, int(self.poly_budget * 0.992) - self.total_tris)

    def ensure_material(self, mat_key: str) -> int:
        if mat_key in self.mat_cache:
            return self.mat_cache[mat_key]
        mats = self.gltf.setdefault("materials", [])
        for idx, m in enumerate(mats):
            if m.get("name") == mat_key:
                self.mat_cache[mat_key] = idx
                return idx
        spec = HUE_MAT_DEFS.get(mat_key, HUE_MAT_DEFS["Mat_da_thanh"])
        mdef = {
            "name": mat_key,
            "pbrMetallicRoughness": {
                "baseColorFactor": spec["baseColorFactor"],
                "metallicFactor": spec["metallicFactor"],
                "roughnessFactor": spec["roughnessFactor"],
            },
            "doubleSided": True,
        }
        if "emissiveFactor" in spec:
            mdef["emissiveFactor"] = spec["emissiveFactor"]
        idx = len(mats)
        mats.append(mdef)
        self.mat_cache[mat_key] = idx
        return idx

    def register_prototype(self, mesh_obj: SculptMesh) -> Tuple[int, int]:
        """Chuyển SculptMesh Z-up thành glTF Mesh Y-up (trả về mesh_idx, tri_count)."""
        primitives = []
        accs = self.gltf.setdefault("accessors", [])
        tri_total = 0
        for mat_key, pr in mesh_obj.prims.items():
            if not pr.idx:
                continue
            mat_idx = self.ensure_material(mat_key)
            # Z-up (x, y, z) -> glTF Y-up (x, z, -y)
            pos_np = np.array(pr.pos, dtype=np.float32)
            pos_yup = np.column_stack([pos_np[:, 0], pos_np[:, 2], -pos_np[:, 1]]).astype(np.float32)

            nrm_np = np.array(pr.nrm, dtype=np.float32)
            nrm_yup = np.column_stack([nrm_np[:, 0], nrm_np[:, 2], -nrm_np[:, 1]]).astype(np.float32)
            nlen = np.linalg.norm(nrm_yup, axis=1, keepdims=True)
            nrm_yup = np.where(nlen > 1e-6, nrm_yup / np.clip(nlen, 1e-6, None), np.array([0.0, 1.0, 0.0], dtype=np.float32))

            uv_np = np.array(pr.uv, dtype=np.float32)
            col_np = np.array(pr.col, dtype=np.float32)
            idx_np = np.array(pr.idx, dtype=np.uint32)

            bv_pos = append_buffer_view(self.gltf, self.bin_data, pos_yup.tobytes(), target=34962)
            bv_nrm = append_buffer_view(self.gltf, self.bin_data, nrm_yup.tobytes(), target=34962)
            bv_uv = append_buffer_view(self.gltf, self.bin_data, uv_np.tobytes(), target=34962)
            bv_col = append_buffer_view(self.gltf, self.bin_data, col_np.tobytes(), target=34962)
            bv_idx = append_buffer_view(self.gltf, self.bin_data, idx_np.tobytes(), target=34963)

            pmin = [float(x) for x in pos_yup.min(axis=0)]
            pmax = [float(x) for x in pos_yup.max(axis=0)]

            acc_pos = len(accs)
            accs.append({
                "bufferView": bv_pos, "componentType": 5126, "count": len(pos_yup),
                "type": "VEC3", "min": pmin, "max": pmax,
            })
            acc_nrm = len(accs)
            accs.append({"bufferView": bv_nrm, "componentType": 5126, "count": len(nrm_yup), "type": "VEC3"})
            acc_uv = len(accs)
            accs.append({"bufferView": bv_uv, "componentType": 5126, "count": len(uv_np), "type": "VEC2"})
            acc_col = len(accs)
            accs.append({"bufferView": bv_col, "componentType": 5126, "count": len(col_np), "type": "VEC4"})
            acc_idx = len(accs)
            accs.append({"bufferView": bv_idx, "componentType": 5125, "count": len(idx_np), "type": "SCALAR"})

            primitives.append({
                "attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm, "TEXCOORD_0": acc_uv, "COLOR_0": acc_col},
                "indices": acc_idx,
                "material": mat_idx,
            })
            tri_total += len(idx_np) // 3

        meshes = self.gltf.setdefault("meshes", [])
        mesh_idx = len(meshes)
        meshes.append({"name": mesh_obj.name, "primitives": primitives})
        return mesh_idx, tri_total

    def place_instance(
        self,
        node_name: str,
        mesh_idx: int,
        proto_tris: int,
        x_plan: float,
        y_plan: float,
        z_elev: float,
        yaw_deg: float = 0.0,
        scale_xyz: Tuple[float, float, float] = (1.0, 1.0, 1.0),
        margin_m: float = 2.5,
    ) -> bool:
        """Gắn một bản sao instanced nếu còn đủ ngân sách đa giác và nằm gọn trong biên v2."""
        if proto_tris <= 0 or proto_tris > self.remaining_tris:
            return False
        cx_safe = max(self.bx0 + margin_m, min(self.bx1 - margin_m, float(x_plan)))
        cy_safe = max(self.by0 + margin_m, min(self.by1 - margin_m, float(y_plan)))
        lx = cx_safe - self.cx
        ly = float(z_elev) - self.ez
        lz = -(cy_safe - self.cy)

        rad = math.radians(yaw_deg)
        qy = math.sin(rad * 0.5)
        qw = math.cos(rad * 0.5)

        node = {
            "name": node_name,
            "mesh": mesh_idx,
            "translation": [round(lx, 4), round(ly, 4), round(lz, 4)],
            "rotation": [0.0, round(qy, 7), 0.0, round(qw, 7)],
        }
        if scale_xyz != (1.0, 1.0, 1.0):
            node["scale"] = [round(scale_xyz[0], 4), round(scale_xyz[2], 4), round(scale_xyz[1], 4)]

        nodes = self.gltf.setdefault("nodes", [])
        n_idx = len(nodes)
        nodes.append(node)
        scene_idx = self.gltf.get("scene", 0)
        self.gltf["scenes"][scene_idx].setdefault("nodes", []).append(n_idx)
        self.added_tris += proto_tris
        return True

    def save_and_update_metadata(
        self,
        new_version: int,
        detail_stage: str,
        interior_ready: Optional[bool] = None,
        note: str = "",
    ) -> dict:
        asset = self.gltf.setdefault("asset", {})
        extras = asset.get("extras")
        if not isinstance(extras, dict):
            extras = {}
        extras["grid_epoch"] = "v2_satellite_1to1"
        extras["v2_bounds_plan"] = {
            "x_min": self.bx0, "x_max": self.bx1, "y_min": self.by0, "y_max": self.by1
        }
        extras["version"] = new_version
        extras["detail_stage"] = detail_stage
        extras["vertex_ao_color_0"] = True
        extras["triangle_count"] = self.total_tris
        if interior_ready is not None:
            extras["interior_ready"] = bool(interior_ready)
        asset["extras"] = extras
        asset["generator"] = f"Hue1880_ProceduralSculpt_v{new_version}"

        write_glb(self.glb_path, self.gltf, self.bin_data)
        sha = hashlib.sha256(self.glb_path.read_bytes()).hexdigest()
        return {
            "tile_id": self.tile["tile_id"],
            "version": new_version,
            "detail_stage": detail_stage,
            "triangle_count": self.total_tris,
            "poly_budget": self.poly_budget,
            "sha256": sha,
            "interior_ready": interior_ready if interior_ready is not None else self.tile.get("interior_ready", False),
            "note": note,
        }


def export_sculpt_mesh_to_glb(mesh_obj: SculptMesh, out_path: pathlib.Path, extra_meta: Optional[dict] = None) -> dict:
    """Xuất một SculptMesh Z-up độc lập thành tệp .glb glTF2 PBR + Vertex AO COLOR_0 hoàn chỉnh."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf = {
        "asset": {
            "version": "2.0",
            "generator": "Hue1880_PropExporter_v31",
            "extras": dict(extra_meta or {}),
        },
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": mesh_obj.name, "mesh": 0}],
        "meshes": [],
        "materials": [],
        "accessors": [],
        "bufferViews": [],
        "buffers": [{"byteLength": 0}],
    }
    bin_data = bytearray()
    mat_cache: Dict[str, int] = {}

    def ensure_mat(mat_key: str) -> int:
        if mat_key in mat_cache:
            return mat_cache[mat_key]
        spec = HUE_MAT_DEFS.get(mat_key, HUE_MAT_DEFS["Mat_da_thanh"])
        mdef = {
            "name": mat_key,
            "pbrMetallicRoughness": {
                "baseColorFactor": spec["baseColorFactor"],
                "metallicFactor": spec["metallicFactor"],
                "roughnessFactor": spec["roughnessFactor"],
            },
            "doubleSided": True,
        }
        if "emissiveFactor" in spec:
            mdef["emissiveFactor"] = spec["emissiveFactor"]
        idx = len(gltf["materials"])
        gltf["materials"].append(mdef)
        mat_cache[mat_key] = idx
        return idx

    primitives = []
    tot_tris = 0
    for mat_key, prim in mesh_obj.prims.items():
        if not prim.pos or not prim.idx:
            continue
        mat_idx = ensure_mat(mat_key)
        pos_arr = np.asarray(prim.pos, dtype=np.float32)
        nrm_arr = np.asarray(prim.nrm, dtype=np.float32)
        pos_yup = np.column_stack([pos_arr[:, 0], pos_arr[:, 2], -pos_arr[:, 1]]).astype("<f4")
        nrm_yup = np.column_stack([nrm_arr[:, 0], nrm_arr[:, 2], -nrm_arr[:, 1]]).astype("<f4")
        uv_arr = np.asarray(prim.uv, dtype="<f4")
        col_arr = np.asarray(prim.col, dtype="<f4")
        idx_arr = np.asarray(prim.idx, dtype="<u4")

        pmin = pos_yup.min(axis=0).tolist()
        pmax = pos_yup.max(axis=0).tolist()
        bv_p = append_buffer_view(gltf, bin_data, pos_yup.tobytes(), target=34962)
        bv_n = append_buffer_view(gltf, bin_data, nrm_yup.tobytes(), target=34962)
        bv_u = append_buffer_view(gltf, bin_data, uv_arr.tobytes(), target=34962)
        bv_c = append_buffer_view(gltf, bin_data, col_arr.tobytes(), target=34962)
        bv_i = append_buffer_view(gltf, bin_data, idx_arr.tobytes(), target=34963)

        accs = gltf["accessors"]
        acc_p = len(accs)
        accs.append({"bufferView": bv_p, "componentType": 5126, "count": len(pos_yup), "type": "VEC3", "min": [float(v) for v in pmin], "max": [float(v) for v in pmax]})
        acc_n = len(accs)
        accs.append({"bufferView": bv_n, "componentType": 5126, "count": len(nrm_yup), "type": "VEC3"})
        acc_u = len(accs)
        accs.append({"bufferView": bv_u, "componentType": 5126, "count": len(uv_arr), "type": "VEC2"})
        acc_c = len(accs)
        accs.append({"bufferView": bv_c, "componentType": 5126, "count": len(col_arr), "type": "VEC4"})
        acc_i = len(accs)
        accs.append({"bufferView": bv_i, "componentType": 5125, "count": len(idx_arr), "type": "SCALAR"})

        primitives.append({
            "attributes": {"POSITION": acc_p, "NORMAL": acc_n, "TEXCOORD_0": acc_u, "COLOR_0": acc_c},
            "indices": acc_i,
            "material": mat_idx,
            "mode": 4,
        })
        tot_tris += len(idx_arr) // 3

    gltf["meshes"].append({"name": mesh_obj.name, "primitives": primitives})
    gltf["asset"]["extras"]["triangle_count"] = tot_tris
    write_glb(out_path, gltf, bin_data)
    return {
        "file": str(out_path.relative_to(REPO)).replace("\\", "/"),
        "triangle_count": tot_tris,
        "sha256": hashlib.sha256(out_path.read_bytes()).hexdigest(),
    }


# =====================================================================
# THƯ VIỆN PROTOTYPE ĐIÊU KHẮC CUNG ĐÌNH HUẾ 1880 (CHỐNG KHỐI HỘP THÔ)
# =====================================================================

def build_imperial_dragon_boat_proto() -> SculptMesh:
    """Thuyền Rồng Ngự Dụng 2 tầng mái Hoàng lưu ly, đầu rồng Bezier mượt & lồng đèn."""
    m = SculptMesh("Proto_ThuyenRongNguDung_1880")
    # 1. Thân thuyền cong mượt hai đầu bằng lưới 9 mặt cắt ngang
    half_len = 11.5
    sections = []
    n_x = 12
    for i in range(n_x + 1):
        t = i / float(n_x)
        x = -half_len + t * (2.0 * half_len)
        w_f = math.sin(math.pi * max(0.05, min(0.95, t))) ** 0.65
        hw = 2.05 * w_f + 0.18
        z_keel = -0.32 + 0.65 * ((abs(t * 2.0 - 1.0)) ** 2.6)
        z_gunwale = 0.72 + 0.85 * ((abs(t * 2.0 - 1.0)) ** 2.4)
        sections.append((x, hw, z_keel, z_gunwale))

    verts, uvs, aos, tris = [], [], [], []
    # 5 điểm quanh tiết diện chữ U: mạn phải trên, đáy phải, sống đáy, đáy trái, mạn trái trên
    for idx_x, (x, hw, zk, zg) in enumerate(sections):
        ring = [
            (x, hw, zg),
            (x, hw * 0.72, zk + 0.25),
            (x, 0.0, zk),
            (x, -hw * 0.72, zk + 0.25),
            (x, -hw, zg),
        ]
        for j, p in enumerate(ring):
            verts.append(p)
            uvs.append((idx_x * 0.8, j * 0.5))
            aos.append(0.68 if j in (1, 2, 3) else 0.90)
    for i in range(n_x):
        for j in range(4):
            a = i * 5 + j
            b = (i + 1) * 5 + j
            c = (i + 1) * 5 + j + 1
            d = i * 5 + j + 1
            tris.append((a, b, c))
            tris.append((a, c, d))
    m.prim("Mat_son_son").add_smooth_grid(np.array(verts), np.array(uvs), np.array(tris), np.array(aos))

    # Boong tàu gỗ lim
    for i in range(n_x):
        x0, hw0, _, zg0 = sections[i]
        x1, hw1, _, zg1 = sections[i + 1]
        m.prim("Mat_go_lim_den").add_quad(
            (x0, -hw0 * 0.92, zg0 - 0.06), (x1, -hw1 * 0.92, zg1 - 0.06),
            (x1, hw1 * 0.92, zg1 - 0.06), (x0, hw0 * 0.92, zg0 - 0.06),
            ao_vals=(0.88, 0.88, 0.88, 0.88),
        )

    # 2. Đầu rồng mũi thuyền & Đuôi rồng uốn cong Bezier thếp vàng
    m.add_bezier_sweep(
        "Mat_thep_vang",
        [(10.6, 0.0, 1.3), (12.4, 0.0, 2.2), (13.6, 0.0, 3.6), (12.6, 0.0, 4.4)],
        [0.42, 0.34, 0.24, 0.16], n_steps=16, n_sides=10, ao_val=0.94,
    )
    m.add_bezier_sweep(
        "Mat_son_son",
        [(-10.6, 0.0, 1.3), (-12.3, 0.0, 2.1), (-13.2, 0.0, 3.3), (-12.5, 0.0, 4.1)],
        [0.36, 0.26, 0.16, 0.08], n_steps=14, n_sides=8, ao_val=0.90,
    )
    # Bờm rồng & sừng rồng vàng
    for sy in (-0.18, 0.18):
        m.add_bezier_sweep(
            "Mat_thep_vang",
            [(12.5, sy, 4.2), (12.1, sy * 1.6, 4.7), (11.5, sy * 2.0, 5.1), (11.1, sy * 1.4, 5.3)],
            [0.08, 0.05, 0.03, 0.015], n_steps=8, n_sides=6, ao_val=0.96,
        )

    # 3. Lầu thuyền 2 tầng mái Hoàng lưu ly (Trùng thiềm thu nhỏ trên thuyền)
    for ix in (-4.8, -1.6, 1.6, 4.8):
        for iy in (-1.45, 1.45):
            m.add_lathe_z("Mat_son_son", ix, iy, [(0.13, 0.72), (0.11, 3.15)], segs=12, ao_bot=0.72, ao_top=0.94)
            m.add_lathe_z("LanternEmissive", ix, iy * 1.15, [(0.04, 2.45), (0.16, 2.65), (0.16, 2.88), (0.04, 3.05)], segs=10, ao_bot=0.95, ao_top=1.0)
    m.add_hue_curved_roof("Mat_hoang_luu_ly", "Mat_thep_vang", 0.0, 0.0, 3.05, 11.4, 4.1, 1.15, rib_step_x=0.45)
    m.add_hue_curved_roof("Mat_hoang_luu_ly", "Mat_thep_vang", 0.0, 0.0, 4.15, 7.6, 2.7, 1.05, rib_step_x=0.45)

    # 4. Ngai ngự trên boong & 8 cặp mái chèo gỗ lim
    m.add_box("Mat_thep_vang", 0.0, 0.0, 0.72, 1.8, 1.6, 0.45, ao_bot=0.76, ao_top=0.96)
    m.add_box("Mat_son_son", 0.0, 0.0, 1.17, 1.2, 1.1, 1.15, ao_bot=0.80, ao_top=0.95)
    for k in range(8):
        ox = -6.2 + k * 1.75
        for side in (-1.0, 1.0):
            m.add_cylinder_axis("Mat_go_lim_den", (ox, side * 1.8, 0.85), (ox - 0.6, side * 4.1, -0.35), 0.045, 0.035, segs=8, ao_val=0.82)
            m.add_box("Mat_son_son", ox - 0.6, side * 4.2, -0.45, 0.24, 0.72, 0.05, ao_bot=0.75, ao_top=0.88)
    return m


def build_escort_mandarin_boat_proto() -> SculptMesh:
    """Thuyền hộ tống Quan Lễ Bộ mui vòm tre sơn son (nhỏ hơn Thuyền Rồng)."""
    m = SculptMesh("Proto_ThuyenHoTongQuanBoLe_1880")
    half_len = 6.2
    for i in range(8):
        t0, t1 = i / 8.0, (i + 1) / 8.0
        x0, x1 = -half_len + t0 * 12.4, -half_len + t1 * 12.4
        w0 = 1.15 * (math.sin(math.pi * max(0.08, min(0.92, t0))) ** 0.7) + 0.1
        w1 = 1.15 * (math.sin(math.pi * max(0.08, min(0.92, t1))) ** 0.7) + 0.1
        z0 = 0.42 + 0.4 * ((abs(t0 * 2 - 1)) ** 2.5)
        z1 = 0.42 + 0.4 * ((abs(t1 * 2 - 1)) ** 2.5)
        m.prim("Mat_go_lim_den").add_quad((x0, -w0, z0), (x1, -w1, z1), (x1, w1, z1), (x0, w0, z0), ao_vals=(0.82, 0.82, 0.82, 0.82))
        m.prim("Mat_son_son").add_quad((x0, -w0, z0), (x0, -w0 * 0.7, -0.2), (x1, -w1 * 0.7, -0.2), (x1, -w1, z1), ao_vals=(0.76, 0.62, 0.62, 0.76))
        m.prim("Mat_son_son").add_quad((x1, w1, z1), (x1, w1 * 0.7, -0.2), (x0, w0 * 0.7, -0.2), (x0, w0, z0), ao_vals=(0.76, 0.62, 0.62, 0.76))
    # Mui thuyền vòm Thanh lưu ly
    m.add_hue_curved_roof("Mat_thanh_luu_ly", "Mat_thep_vang", 0.0, 0.0, 1.55, 5.2, 2.2, 0.75, rib_step_x=0.55)
    for ix in (-2.0, 2.0):
        for iy in (-0.9, 0.9):
            m.add_lathe_z("Mat_son_son", ix, iy, [(0.08, 0.42), (0.07, 1.60)], segs=8)
    m.add_lathe_z("LanternEmissive", 4.8, 0.0, [(0.03, 0.8), (0.14, 1.15), (0.03, 1.5)], segs=8, ao_bot=0.95, ao_top=1.0)
    return m


def build_ben_ngu_pavilion_pier_proto() -> SculptMesh:
    """Cầu tàu Bến Ngự đá Thanh chạm búp sen + trụ biểu đèn lồng cung đình."""
    m = SculptMesh("Proto_CauTauBenNguDaThanh_1880")
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 16.0, 8.5, 2.8, ao_bot=0.62, ao_top=0.94)
    # 5 bậc thềm đá Thanh xuống mặt nước
    for s in range(5):
        m.add_box("Mat_da_thanh", 0.0, -4.6 - s * 0.75, 2.35 - s * 0.42, 8.2, 0.78, 0.45, ao_bot=0.68, ao_top=0.92)
    # Trụ biểu đá Thanh gắn búp sen & đèn lồng hai bên cầu tàu
    for sx in (-6.8, -3.8, 3.8, 6.8):
        for sy in (-3.6, 3.6):
            m.add_lathe_z("Mat_da_thanh", sx, sy, [(0.38, 2.8), (0.30, 3.1), (0.24, 5.2), (0.34, 5.35), (0.12, 5.75)], segs=12, ao_bot=0.74, ao_top=0.96)
            m.add_lathe_z("LanternEmissive", sx, sy + (0.45 if sy < 0 else -0.45), [(0.04, 4.4), (0.20, 4.7), (0.20, 5.05), (0.04, 5.28)], segs=10, ao_bot=0.95, ao_top=1.0)
    # Lan can đá Thanh
    for sx in (-6.8, 6.8):
        m.add_box("Mat_da_thanh", sx, 0.0, 2.8, 0.35, 7.2, 0.95, ao_bot=0.74, ao_top=0.94)
    return m


def build_lotus_cluster_proto() -> SculptMesh:
    """Cụm hoa sen & lá sen nổi trên mặt nước (tạo độ chi tiết sinh động trên mặt sông/hồ)."""
    m = SculptMesh("Proto_CumSenHue_1880")
    rng = np.random.default_rng(18801)
    for k in range(10):
        ang = rng.uniform(0, 2 * math.pi)
        dist = rng.uniform(0.3, 3.4)
        lx, ly = dist * math.cos(ang), dist * math.sin(ang)
        r_leaf = rng.uniform(0.28, 0.46)
        m.add_lathe_z("Mat_la_sen", lx, ly, [(0.02, 0.04), (r_leaf, 0.06), (r_leaf * 0.96, 0.09)], segs=12, ao_bot=0.76, ao_top=0.95)
        if k % 2 == 0:
            fx, fy = lx + 0.14, ly - 0.10
            m.add_lathe_z("Mat_hoa_sen", fx, fy, [(0.02, 0.15), (0.16, 0.28), (0.12, 0.42), (0.02, 0.48)], segs=10, flute_amp=0.14, flute_freq=6, ao_bot=0.88, ao_top=1.0)
    return m


def build_ngu_binh_pine_grove_proto() -> SculptMesh:
    """Cụm 3 cây Thông hai lá cổ thụ Núi Ngự Bình (thân uốn Bezier + tán nhiều tầng tự nhiên)."""
    m = SculptMesh("Proto_CumThongNguBinh_1880")
    offsets = [(0.0, 0.0, 1.0), (-3.8, 2.2, 0.85), (3.6, -1.9, 0.92)]
    for ox, oy, sc in offsets:
        h = 11.5 * sc
        m.add_bezier_sweep(
            "Mat_than_cay",
            [(ox, oy, 0.0), (ox + 0.35 * sc, oy - 0.2 * sc, h * 0.35), (ox - 0.25 * sc, oy + 0.3 * sc, h * 0.7), (ox + 0.1 * sc, oy, h * 0.95)],
            [0.42 * sc, 0.30 * sc, 0.20 * sc, 0.09 * sc], n_steps=10, n_sides=10, ao_val=0.78,
        )
        # 5 tầng tán thông xòe ngang đặc trưng Huế
        canopies = [
            (0.0, 0.0, h * 0.55, 2.8 * sc, 1.3 * sc),
            (-1.2 * sc, 0.8 * sc, h * 0.68, 2.4 * sc, 1.2 * sc),
            (1.3 * sc, -0.7 * sc, h * 0.74, 2.5 * sc, 1.25 * sc),
            (0.0, 0.2 * sc, h * 0.88, 2.9 * sc, 1.35 * sc),
            (0.1 * sc, 0.0, h * 1.02, 1.8 * sc, 1.15 * sc),
        ]
        for dx, dy, cz, cr, ch in canopies:
            m.add_lathe_z(
                "Mat_la_cay", ox + dx, oy + dy,
                [(0.25 * cr, cz - ch * 0.25), (cr, cz), (cr * 0.78, cz + ch * 0.45), (0.05 * cr, cz + ch)],
                segs=14, flute_amp=0.14, flute_freq=5, ao_bot=0.66, ao_top=0.96,
            )
    return m


def build_nam_giao_screen_gate_proto() -> SculptMesh:
    """Nghi Môn đá Thanh & Bình phong Cuốn thư khảm sành sứ Bờ Nam hướng Đàn Nam Giao."""
    m = SculptMesh("Proto_NghiMonBinhPhongNamGiao_1880")
    # Sân nền đá Thanh bậc cấp
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 18.0, 12.0, 0.55, ao_bot=0.68, ao_top=0.94)
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.55, 14.0, 9.0, 0.45, ao_bot=0.72, ao_top=0.95)
    # 4 trụ biểu Nghi môn đá Thanh chạm búp sen + đèn lồng
    for px in (-6.2, -2.6, 2.6, 6.2):
        h_tr = 7.2 if abs(px) < 4.0 else 5.6
        m.add_lathe_z("Mat_da_thanh", px, 4.6, [(0.52, 0.55), (0.42, 1.05), (0.36, h_tr), (0.48, h_tr + 0.25), (0.14, h_tr + 0.95)], segs=12, ao_bot=0.74, ao_top=0.98)
        m.add_lathe_z("Mat_phap_lam_hue", px, 4.6, [(0.39, h_tr - 0.5), (0.42, h_tr - 0.1)], segs=12, ao_bot=0.86, ao_top=0.96)
    # Bình phong cuốn thư khảm sành sứ ở trung tâm phía sau
    m.add_box("Mat_tuong_voi", 0.0, -2.8, 1.0, 7.6, 0.85, 3.6, ao_bot=0.72, ao_top=0.95)
    m.add_box("Mat_phap_lam_hue", 0.0, -2.35, 1.35, 6.4, 0.16, 2.7, ao_bot=0.80, ao_top=0.95)
    # Hai cuộn thư uốn tròn hai bên bình phong
    for sx in (-3.9, 3.9):
        m.add_lathe_z("Mat_su_men_lam", sx, -2.8, [(0.45, 1.0), (0.50, 2.8), (0.45, 4.65)], segs=16, ao_bot=0.78, ao_top=0.96)
        m.add_lathe_z("Mat_thep_vang", sx, -2.8, [(0.24, 4.65), (0.30, 4.88), (0.06, 5.15)], segs=12, ao_bot=0.88, ao_top=0.98)
    # Lư đồng dâng hương trước bình phong
    m.add_lathe_z("Mat_dong_co_patina", 0.0, -0.4, [(0.38, 1.0), (0.28, 1.45), (0.52, 1.85), (0.42, 2.15), (0.12, 2.45)], segs=16, ao_bot=0.74, ao_top=0.96)
    return m


def build_ngu_binh_hex_pavilion_proto() -> SculptMesh:
    """Vọng Cảnh Đình lục giác mái Thanh lưu ly trên đỉnh Tiền Án Núi Ngự Bình."""
    m = SculptMesh("Proto_VongCanhDinhNguBinh_1880")
    # Bệ đá lục giác 2 tầng
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(5.6, 0.0), (5.5, 0.75)], segs=6, ao_bot=0.68, ao_top=0.94)
    m.add_lathe_z("Mat_gach_bat_trang", 0.0, 0.0, [(4.6, 0.75), (4.5, 1.25)], segs=6, ao_bot=0.74, ao_top=0.95)
    # 6 cột gỗ lim sơn son đặt trên đá tảng
    for k in range(6):
        ang = k * math.pi / 3.0
        cx, cy = 3.4 * math.cos(ang), 3.4 * math.sin(ang)
        m.add_lathe_z("Mat_da_thanh", cx, cy, [(0.34, 1.25), (0.26, 1.48)], segs=12, ao_bot=0.70, ao_top=0.90)
        m.add_lathe_z("Mat_son_son", cx, cy, [(0.20, 1.48), (0.18, 4.65)], segs=14, ao_bot=0.72, ao_top=0.94)
    # Mái lục giác 2 tầng Thanh lưu ly + chóp bình hồ lô pháp lam
    m.add_lathe_z("Mat_thanh_luu_ly", 0.0, 0.0, [(4.9, 4.55), (3.4, 5.45), (2.2, 6.25)], segs=6, flute_amp=0.04, flute_freq=18, ao_bot=0.78, ao_top=0.96)
    m.add_lathe_z("Mat_thanh_luu_ly", 0.0, 0.0, [(3.1, 6.15), (1.7, 7.10), (0.25, 8.15)], segs=6, flute_amp=0.04, flute_freq=18, ao_bot=0.82, ao_top=0.98)
    m.add_lathe_z("Mat_phap_lam_hue", 0.0, 0.0, [(0.32, 8.15), (0.42, 8.55), (0.18, 8.85), (0.28, 9.15), (0.04, 9.65)], segs=16, ao_bot=0.86, ao_top=1.0)
    return m


def build_imperial_bronze_cannon_cart_proto() -> SculptMesh:
    """Đại bác phòng thủ / Thần Công đúc đồng quai rồng Bezier + xe đẩy gỗ lim + tháp đạn gang."""
    m = SculptMesh("Proto_DaiBacPhongThu_1880")
    # 1. Nòng pháo đồng đúc quay dọc trục Y (mũi hướng -Y ra phía ngoài thành)
    m.add_lathe_z("Mat_dong_co_patina", 0.0, 0.0, [(0.24, 0.0), (0.28, 0.25), (0.21, 0.35)], segs=14, ao_bot=0.76, ao_top=0.94)
    # Nòng pháo nằm ngang dọc +Y -> -Y (dùng cylinder_axis tạo nòng thuôn chuẩn)
    for seg_i, (y0, y1, r0, r1) in enumerate([
        (1.1, 0.3, 0.26, 0.24),
        (0.3, -0.8, 0.24, 0.20),
        (-0.8, -1.9, 0.20, 0.17),
        (-1.9, -2.08, 0.21, 0.19),
    ]):
        m.add_cylinder_axis("Mat_dong_co_patina", (0.0, y0, 0.72), (0.0, y1, 0.72), r0, r1, segs=16, ao_val=0.84)
    # Đai đồng trang trí & đôi quai rồng đúc trên lưng nòng
    for yr, rr in ((0.45, 0.26), (-0.45, 0.23), (-1.25, 0.20)):
        m.add_cylinder_axis("Mat_thep_vang", (0.0, yr + 0.05, 0.72), (0.0, yr - 0.05, 0.72), rr, rr, segs=16, ao_val=0.94)
    for sx in (-0.11, 0.11):
        m.add_bezier_sweep(
            "Mat_thep_vang",
            [(sx, 0.18, 0.90), (sx * 1.15, 0.06, 1.10), (sx * 1.15, -0.14, 1.10), (sx, -0.26, 0.90)],
            [0.035, 0.042, 0.042, 0.035], n_steps=10, n_sides=6, ao_val=0.94,
        )
    # 2. Giá pháo gỗ lim & 4 bánh xe bọc sắt
    m.add_box("Mat_go_lim_den", 0.0, 0.0, 0.26, 0.78, 1.95, 0.36, ao_bot=0.68, ao_top=0.88)
    for wx in (-0.46, 0.46):
        for wy in (-0.65, 0.65):
            m.add_cylinder_axis("Mat_dong_co_patina", (wx - 0.06, wy, 0.28), (wx + 0.06, wy, 0.28), 0.28, 0.28, segs=12, ao_val=0.76)
            m.add_cylinder_axis("Mat_go_lim_den", (wx - 0.07, wy, 0.28), (wx + 0.07, wy, 0.28), 0.20, 0.20, segs=12, ao_val=0.82)
    # 3. Tháp đạn cầu gang (6 viên) bên cạnh giá pháo
    for dx in (-0.16, 0.16):
        for dy in (-0.16, 0.16):
            m.add_lathe_z("Mat_dong_co_patina", 1.15 + dx, 0.25 + dy, [(0.02, 0.02), (0.14, 0.15), (0.02, 0.28)], segs=10, ao_bot=0.72, ao_top=0.94)
    m.add_lathe_z("Mat_dong_co_patina", 1.15, 0.25, [(0.02, 0.25), (0.14, 0.38), (0.02, 0.51)], segs=10, ao_bot=0.78, ao_top=0.96)
    return m


def build_guard_watchtower_pavilion_proto() -> SculptMesh:
    """Vọng lâu gác mái Thanh lưu ly trên tường thành Kỳ Đài / Cửa thành Huế 1880."""
    m = SculptMesh("Proto_VongLauGacHue_1880")
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 5.2, 5.2, 0.45, ao_bot=0.70, ao_top=0.94)
    for sx in (-1.9, 1.9):
        for sy in (-1.9, 1.9):
            m.add_lathe_z("Mat_da_thanh", sx, sy, [(0.26, 0.45), (0.20, 0.65)], segs=10)
            m.add_lathe_z("Mat_son_son", sx, sy, [(0.16, 0.65), (0.15, 3.45)], segs=12, ao_bot=0.72, ao_top=0.92)
    m.add_hue_curved_roof("Mat_thanh_luu_ly", "Mat_phap_lam_hue", 0.0, 0.0, 3.35, 6.2, 6.2, 1.55, rib_step_x=0.55)
    m.add_lathe_z("LanternEmissive", 0.0, -2.35, [(0.04, 2.55), (0.18, 2.82), (0.18, 3.12), (0.04, 3.32)], segs=10, ao_bot=0.96, ao_top=1.0)
    return m


def build_trung_thiem_interior_throne_set_proto() -> SculptMesh:
    """
    Cụm nội thất cung đình Huế 1880 (INT_NoiThat_... khớp STRONG_INTERIOR_RE để tự ẩn khi nhìn từ xa):
    - Án thư sơn son thếp vàng + Sập ngự + Lư hương đồng tam túc + 2 Đèn lồng + 2 Lọng vàng.
    - Chừa thông thủy rộng >= 2.0m xung quanh để đi bộ GTA mượt mà.
    """
    m = SculptMesh("INT_NoiThat_BoAnThuSapNgu_1880")
    # Bệ gỗ giật 2 cấp
    m.add_box("Mat_go_lim_den", 0.0, 0.0, 0.0, 4.4, 2.6, 0.22, ao_bot=0.62, ao_top=0.88)
    m.add_box("Mat_son_son", 0.0, 0.25, 0.22, 3.2, 1.7, 0.20, ao_bot=0.68, ao_top=0.92)
    # Sập ngự / Ngai vàng chạm lọng
    m.add_box("Mat_thep_vang", 0.0, 0.35, 0.42, 2.1, 1.25, 0.42, ao_bot=0.76, ao_top=0.96)
    m.add_box("Mat_thep_vang", 0.0, 0.85, 0.84, 1.9, 0.22, 1.15, ao_bot=0.82, ao_top=0.98)
    for sx in (-0.92, 0.92):
        m.add_box("Mat_thep_vang", sx, 0.35, 0.84, 0.16, 1.05, 0.48, ao_bot=0.80, ao_top=0.96)
    # Án thư đặt phía trước (cách sập 0.9m)
    m.add_box("Mat_son_son", 0.0, -0.82, 0.0, 2.35, 0.72, 0.88, ao_bot=0.68, ao_top=0.92)
    m.add_box("Mat_thep_vang", 0.0, -0.82, 0.84, 2.42, 0.78, 0.08, ao_bot=0.84, ao_top=0.98)
    # Lư hương đồng tam túc & đôi chân đèn thếp vàng trên án thư
    m.add_lathe_z("Mat_dong_co_patina", 0.0, -0.82, [(0.16, 0.92), (0.24, 1.10), (0.18, 1.28), (0.06, 1.42)], segs=12, ao_bot=0.76, ao_top=0.96)
    for sx in (-0.82, 0.82):
        m.add_lathe_z("Mat_thep_vang", sx, -0.82, [(0.11, 0.92), (0.06, 1.25), (0.12, 1.32)], segs=10, ao_bot=0.82, ao_top=0.98)
        m.add_lathe_z("LanternEmissive", sx * 1.45, 0.25, [(0.04, 2.35), (0.18, 2.65), (0.18, 2.95), (0.04, 3.18)], segs=10, ao_bot=0.96, ao_top=1.0)
    # Cặp cột cái sơn son thếp vàng hai bên gian điện
    for sx in (-2.45, 2.45):
        m.add_lathe_z("Mat_da_thanh", sx, 0.0, [(0.34, 0.0), (0.26, 0.24)], segs=14, ao_bot=0.66, ao_top=0.88)
        m.add_lathe_z("Mat_son_son", sx, 0.0, [(0.23, 0.24), (0.20, 4.65)], segs=16, ao_bot=0.68, ao_top=0.94)
        m.add_bezier_sweep(
            "Mat_thep_vang",
            [(sx, -0.25, 1.2), (sx + (0.28 if sx > 0 else -0.28), 0.0, 2.1), (sx - (0.25 if sx > 0 else -0.25), 0.2, 3.1), (sx, 0.0, 4.0)],
            [0.05, 0.06, 0.05, 0.035], n_steps=14, n_sides=8, ao_val=0.94,
        )
    return m


def build_royal_tree_proto(name: str = "Proto_CayCoThuCungDinh_1880") -> SculptMesh:
    """Cây cổ thụ cung đình Huế (đại/sứ/phượng vĩ) thân uốn Bezier & 4 tầng tán hữu cơ."""
    m = SculptMesh(name)
    m.add_bezier_sweep(
        "Mat_than_cay",
        [(0.0, 0.0, 0.0), (0.25, -0.15, 1.5), (-0.2, 0.2, 3.0), (0.05, 0.05, 4.2)],
        [0.34, 0.24, 0.18, 0.10], n_steps=10, n_sides=10, ao_val=0.76,
    )
    canopies = [
        (0.0, 0.0, 4.4, 2.4, 1.35),
        (-1.1, 0.8, 5.1, 1.9, 1.15),
        (1.1, -0.7, 5.3, 1.85, 1.15),
        (0.0, 0.1, 6.0, 1.65, 1.10),
    ]
    for dx, dy, cz, cr, ch in canopies:
        m.add_lathe_z(
            "Mat_la_cay", dx, dy,
            [(0.2 * cr, cz - ch * 0.2), (cr, cz), (0.8 * cr, cz + ch * 0.45), (0.05 * cr, cz + ch)],
            segs=14, flute_amp=0.14, flute_freq=6, ao_bot=0.66, ao_top=0.96,
        )
    return m


def build_imperial_arch_pai_lou_proto() -> SculptMesh:
    """Bài phường đồng pháp lam & cột đá Thanh 3 gian (chừa thông thủy giữa rộng >= 8.2m cho lối đi bộ)."""
    m = SculptMesh("Proto_BaiPhuongDongPhapLam_1880")
    for sx in (-6.6, -4.4, 4.4, 6.6):
        h_col = 6.2 if abs(sx) < 5.0 else 4.9
        m.add_box("Mat_da_thanh", sx, 0.0, 0.0, 0.85, 0.85, 0.65, ao_bot=0.68, ao_top=0.92)
        m.add_lathe_z("Mat_phap_lam_hue", sx, 0.0, [(0.24, 0.65), (0.20, h_col), (0.28, h_col + 0.18), (0.06, h_col + 0.55)], segs=12, ao_bot=0.74, ao_top=0.98)
    # Thanh xà ngang nối gian chính (cao 4.8m - 5.9m) để tuyệt đối không cản người đi bộ dưới cầu
    m.add_box("Mat_phap_lam_hue", 0.0, 0.0, 4.95, 9.2, 0.42, 0.52, ao_bot=0.80, ao_top=0.96)
    m.add_box("Mat_thep_vang", 0.0, 0.0, 5.47, 3.6, 0.48, 0.46, ao_bot=0.84, ao_top=0.98)
    m.add_hue_curved_roof("Mat_hoang_luu_ly", "Mat_thep_vang", 0.0, 0.0, 5.92, 6.8, 1.5, 0.85, rib_step_x=0.55)
    for sx in (-5.5, 5.5):
        m.add_box("Mat_phap_lam_hue", sx, 0.0, 3.95, 2.3, 0.36, 0.42, ao_bot=0.78, ao_top=0.95)
        m.add_hue_curved_roof("Mat_thanh_luu_ly", "Mat_thep_vang", sx, 0.0, 4.38, 2.8, 1.2, 0.55, rib_step_x=0.55)
    return m


def build_kham_sanh_screen_proto() -> SculptMesh:
    """Bình phong gạch khảm sành sứ (P14) + bệ đá Thanh & lư hương."""
    m = SculptMesh("Proto_BinhPhongKhamSanh_P14_1880")
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 5.2, 1.5, 0.42, ao_bot=0.68, ao_top=0.92)
    m.add_box("Mat_tuong_voi", 0.0, 0.0, 0.42, 4.4, 0.55, 2.65, ao_bot=0.74, ao_top=0.95)
    m.add_box("Mat_phap_lam_hue", 0.0, 0.28, 0.72, 3.6, 0.12, 2.0, ao_bot=0.82, ao_top=0.96)
    m.add_box("Mat_phap_lam_hue", 0.0, -0.28, 0.72, 3.6, 0.12, 2.0, ao_bot=0.82, ao_top=0.96)
    m.add_hue_curved_roof("Mat_hoang_luu_ly", "Mat_thep_vang", 0.0, 0.0, 3.02, 5.0, 1.1, 0.55, rib_step_x=0.50)
    for sx in (-2.35, 2.35):
        m.add_lathe_z("Mat_su_men_lam", sx, 0.0, [(0.26, 0.42), (0.30, 1.8), (0.26, 3.15)], segs=12, ao_bot=0.78, ao_top=0.96)
        m.add_lathe_z("Mat_thep_vang", sx, 0.0, [(0.16, 3.15), (0.04, 3.55)], segs=10, ao_bot=0.86, ao_top=0.98)
    return m


def build_imperial_bronze_cauldron_proto() -> SculptMesh:
    """Vạc đồng / Lư hương cung đình đặt trên bệ đá Thanh bát giác (P08)."""
    m = SculptMesh("Proto_VacDongLuHuong_P08_1880")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(1.25, 0.0), (1.12, 0.28), (0.95, 0.52)], segs=8, ao_bot=0.68, ao_top=0.92)
    m.add_lathe_z("Mat_dong_co_patina", 0.0, 0.0, [(0.52, 0.52), (0.78, 0.98), (0.82, 1.32), (0.64, 1.56), (0.72, 1.66), (0.58, 1.66)], segs=18, ao_bot=0.72, ao_top=0.96)
    for ang_deg in (0.0, 90.0, 180.0, 270.0):
        rad = math.radians(ang_deg)
        cx, cy = math.cos(rad), math.sin(rad)
        m.add_bezier_sweep(
            "Mat_dong_co_patina",
            [(cx * 0.72, cy * 0.72, 1.15), (cx * 0.96, cy * 0.96, 1.45), (cx * 0.88, cy * 0.88, 1.82), (cx * 0.68, cy * 0.68, 1.62)],
            [0.055, 0.065, 0.06, 0.05], n_steps=8, n_sides=8, ao_val=0.88,
        )
    return m


def build_bonsai_pot_proto() -> SculptMesh:
    """Chậu bonsai sứ men lam lục giác (P13) & cây tùng uốn thế long giáng."""
    m = SculptMesh("Proto_ChauBonsaiSuMenLam_P13_1880")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(0.48, 0.0), (0.42, 0.38)], segs=6, ao_bot=0.68, ao_top=0.90)
    m.add_lathe_z("Mat_su_men_lam", 0.0, 0.0, [(0.44, 0.38), (0.58, 0.82), (0.62, 0.88), (0.48, 0.88)], segs=6, ao_bot=0.74, ao_top=0.96)
    m.add_bezier_sweep(
        "Mat_than_cay",
        [(0.0, 0.0, 0.82), (0.28, 0.14, 1.25), (-0.24, -0.10, 1.68), (0.10, 0.08, 2.05)],
        [0.11, 0.085, 0.065, 0.04], n_steps=8, n_sides=8, ao_val=0.76,
    )
    for dx, dy, cz, cr in [(0.26, 0.12, 1.42, 0.42), (-0.22, -0.10, 1.78, 0.46), (0.10, 0.08, 2.12, 0.52)]:
        m.add_lathe_z("Mat_la_cay", dx, dy, [(0.12 * cr, cz - 0.15), (cr, cz), (0.72 * cr, cz + 0.22), (0.04 * cr, cz + 0.36)], segs=10, flute_amp=0.12, flute_freq=5, ao_bot=0.70, ao_top=0.96)
    return m


def build_rockery_tam_son_proto() -> SculptMesh:
    """Non bộ Tam Sơn đá vôi + bể cạn lục giác trong vườn ngự uyển Huế 1880."""
    m = SculptMesh("Proto_NonBoTamSon_1880")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(2.8, 0.0), (2.9, 0.45), (2.5, 0.45)], segs=10, ao_bot=0.68, ao_top=0.94)
    peaks = [(0.0, 0.0, 0.95, 2.65), (-1.15, 0.35, 0.72, 1.95), (1.10, -0.30, 0.68, 1.85)]
    for px, py, pr, ph in peaks:
        m.add_lathe_z("Mat_da_thanh", px, py, [(pr, 0.35), (pr * 0.82, 0.35 + ph * 0.48), (pr * 0.42, 0.35 + ph * 0.82), (0.08, 0.35 + ph)], segs=10, flute_amp=0.18, flute_freq=5, ao_bot=0.62, ao_top=0.95)
    m.add_lathe_z("Mat_la_cay", -0.8, 0.4, [(0.1, 2.1), (0.45, 2.3), (0.05, 2.55)], segs=8, ao_bot=0.74, ao_top=0.96)
    return m


def build_p02_stone_lantern_pillar() -> SculptMesh:
    """Đèn trụ đá Thanh búp sen (P02)."""
    m = SculptMesh("P02_den_tru_da")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(0.42, 0.0), (0.34, 0.35), (0.22, 0.48), (0.20, 2.25), (0.36, 2.38), (0.32, 2.55)], segs=8, ao_bot=0.68, ao_top=0.95)
    m.add_lathe_z("LanternEmissive", 0.0, 0.0, [(0.18, 2.55), (0.20, 2.95), (0.16, 3.05)], segs=8, ao_bot=0.95, ao_top=1.0)
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(0.38, 3.05), (0.24, 3.25), (0.04, 3.55)], segs=8, ao_bot=0.78, ao_top=0.98)
    return m


def build_p05_flamboyant_tree() -> SculptMesh:
    """Cây phượng vĩ Cố đô tán rộng hoa đỏ (P05)."""
    m = SculptMesh("P05_cay_phuong_vi")
    m.add_bezier_sweep("Mat_than_cay", [(0.0, 0.0, 0.0), (0.3, 0.1, 1.8), (-0.25, -0.15, 3.4), (0.15, 0.05, 4.6)], [0.36, 0.25, 0.18, 0.10], n_steps=10, n_sides=10, ao_val=0.76)
    for dx, dy, cz, cr, ch in [(0.0, 0.0, 4.8, 3.1, 1.25), (-1.4, 0.9, 5.4, 2.3, 1.05), (1.4, -0.8, 5.5, 2.4, 1.05)]:
        m.add_lathe_z("Mat_la_cay", dx, dy, [(0.2 * cr, cz - ch * 0.2), (cr, cz), (0.82 * cr, cz + ch * 0.45), (0.05 * cr, cz + ch)], segs=14, flute_amp=0.14, flute_freq=6, ao_bot=0.68, ao_top=0.96)
        m.add_lathe_z("Mat_hoa_sen", dx + 0.3, dy - 0.2, [(0.25, cz + ch * 0.6), (cr * 0.62, cz + ch * 0.92), (0.08, cz + ch * 1.12)], segs=10, flute_amp=0.16, flute_freq=5, ao_bot=0.84, ao_top=1.0)
    return m


def build_p09_cuu_dinh() -> SculptMesh:
    """Đỉnh đồng Cửu Đỉnh 3 chân quai rồng thếp vàng (P09)."""
    m = SculptMesh("P09_cuu_dinh_dong")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(1.15, 0.0), (1.02, 0.32), (0.88, 0.42)], segs=8, ao_bot=0.68, ao_top=0.92)
    m.add_lathe_z("Mat_dong_co_patina", 0.0, 0.0, [(0.42, 0.72), (0.68, 1.15), (0.72, 1.52), (0.54, 1.80), (0.62, 1.92), (0.48, 1.92)], segs=18, ao_bot=0.74, ao_top=0.96)
    for ang_deg in (30.0, 150.0, 270.0):
        rad = math.radians(ang_deg)
        m.add_cylinder_axis("Mat_dong_co_patina", (0.46 * math.cos(rad), 0.46 * math.sin(rad), 0.42), (0.38 * math.cos(rad), 0.38 * math.sin(rad), 0.85), 0.09, 0.11, segs=10, ao_val=0.78)
    for ang_deg in (0.0, 180.0):
        rad = math.radians(ang_deg)
        cx, cy = math.cos(rad), math.sin(rad)
        m.add_bezier_sweep("Mat_thep_vang", [(cx * 0.62, cy * 0.62, 1.55), (cx * 0.84, cy * 0.84, 1.85), (cx * 0.78, cy * 0.78, 2.22), (cx * 0.56, cy * 0.56, 1.96)], [0.05, 0.06, 0.055, 0.045], n_steps=8, n_sides=8, ao_val=0.90)
    return m


def build_p10_imperial_banner_stand() -> SculptMesh:
    """Cờ hiệu & kích lễ Thị vệ Triều Nguyễn 1880 (P10)."""
    m = SculptMesh("P10_linh_thi_ve_1880")
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(0.34, 0.0), (0.28, 0.25)], segs=8, ao_bot=0.68, ao_top=0.92)
    m.add_cylinder_axis("Mat_son_son", (0.0, 0.0, 0.25), (0.0, 0.0, 3.25), 0.035, 0.025, segs=10, ao_val=0.82)
    m.add_lathe_z("Mat_thep_vang", 0.0, 0.0, [(0.06, 3.25), (0.10, 3.42), (0.02, 3.68)], segs=8, ao_bot=0.88, ao_top=1.0)
    m.add_box("Mat_vai_co_do", 0.42, 0.0, 2.15, 0.82, 0.04, 1.05, ao_bot=0.84, ao_top=0.96)
    m.add_box("Mat_thep_vang", 0.42, 0.0, 2.42, 0.52, 0.06, 0.42, ao_bot=0.88, ao_top=0.98)
    return m


def build_p11_mandarin_rank_stele() -> SculptMesh:
    """Bia phẩm hàm Quan Văn/Võ đá Thanh sân Đại Triều Nghi (P11)."""
    m = SculptMesh("P11_quan_van_vo_1880")
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 0.52, 0.36, 0.28, ao_bot=0.66, ao_top=0.90)
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.28, 0.34, 0.16, 1.15, ao_bot=0.72, ao_top=0.95)
    m.add_lathe_z("Mat_da_thanh", 0.0, 0.0, [(0.19, 1.43), (0.21, 1.56), (0.06, 1.66)], segs=12, ao_bot=0.78, ao_top=0.98)
    return m
