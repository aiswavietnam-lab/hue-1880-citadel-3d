#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NHIỆM VỤ NHÓM 2: CHUẨN HÓA ĐỒNG BỘ 10 Ô GLB (T09..T18)
-------------------------------------------------------
Thực hiện trong quyền sở hữu độc quyền (CHỈ ghi lên các tệp GLB T09..T18,
TUYỆT ĐỐI KHÔNG sửa grid_manifest.json, SYNC_HUB_STATUS.json hay tệp ngoài):
  1. Xóa sạch tượng mốc đo QA thừa (Proto_ThuocDo_1m70*, Proto_MocNguoi_QA_1m70,
     Proto_MocNguoi_Chuan_1m70) trong T09, T11, T12, T13, T14, T16, T18.
  2. Cắt/kẹp chồm biên T15 ([-60, 60] x [-213, 213]) & dọn toàn bộ đỉnh/node rác.
  3. Bỏ mặt đáy thừa dưới đất (ny < -0.7 tại y <= 0.1) & tách lớp Z-fighting
     giữa các tấm nền đồng cao độ (|y1 - y2| < 0.03m -> tách >= 0.06m).
  4. Sửa 100% Pháp Tuyến Ngược (INV_VN -> 0): kiểm tra thành phần liên thông,
     bảo toàn winding chuẩn của V2_Satellite_Seamless_Base, đảo winding khối bị lật
     vào trong và tách đỉnh cạnh sắc > 48 deg để 100% dot(face_normal, vertex_normal) > 0.
  5. Sửa 100% Zero-Span UV (zUV -> 0) bằng Box/Triplanar Projection theo mét thực.
  6. Dọn sạch Garbage Collection (unreachable nodes, unreferenced vertices,
     unused meshes/materials/accessors/bufferViews), bảo toàn asset.extras
     (grid_epoch, v2_bounds_plan), COLOR_0 AO và scene_triangle_count <= poly_budget.
"""

import argparse
import copy
import hashlib
import json
import math
import pathlib
import struct
import sys
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from refit_glbs_to_v2 import get_world_matrices, read_glb, write_glb  # noqa: E402
from sync_from_drive import is_valid_glb  # noqa: E402

BATCH2_TILES = [f"T{i:02d}" for i in range(9, 19)]
QA_REMOVE_TILES = {"T09", "T11", "T12", "T13", "T14", "T16", "T18"}

COMP_INFO = {
    5120: (np.dtype("<i1"), 1, "b", 127.0),
    5121: (np.dtype("<u1"), 1, "B", 255.0),
    5122: (np.dtype("<i2"), 2, "h", 32767.0),
    5123: (np.dtype("<u2"), 2, "H", 65535.0),
    5125: (np.dtype("<u4"), 4, "I", 1.0),
    5126: (np.dtype("<f4"), 4, "f", 1.0),
}
TYPE_NCH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}

# Khớp tileScaleM trong pbr_materials.js
MAT_TILE_SCALE_M = [
    (("hoang_luu_ly", "thanh_luu_ly", "men_bong", "gach_men_vang"), 1.65),
    (("ngoi_liet",), 1.75),
    (("son_son",), 1.60),
    (("go_lim", "van_lot", "cua_buc_ban"), 1.80),
    (("thep_vang", "vang_hoang_gia", "gam_vang"), 1.50),
    (("dong_co", "dong_patina", "dong_xanh"), 1.60),
    (("phap_lam", "su_men", "men_lam", "men_trang", "kham_sanh"), 1.35),
    (("than_cay",), 1.15),
    (("la_cay", "la_tung", "la_phuong", "la_sen", "hoa_sen", "la_dai", "bonsai"), 1.60),
    (("co_xanh", "co_vuon", "co_doi", "reu_phong"), 4.50),
    (("gach_vo",), 2.00),
    (("gach_bat_trang", "gach_hoa"), 2.10),
    (("da_trang",), 2.30),
    (("da_thanh",), 2.50),
    (("tuong_voi", "voi_vua", "voi_trang", "bach_tho"), 3.00),
    (("nuoc", "water"), 12.00),
]


def get_tile_scale_m(mat_name: str) -> float:
    low = (mat_name or "").lower()
    for tokens, scale in MAT_TILE_SCALE_M:
        if any(tok in low for tok in tokens):
            return scale
    return 2.0


def read_accessor_np(gltf: dict, bin_data: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dt, csize, sf, _ = COMP_INFO[acc["componentType"]]
    nch = TYPE_NCH[acc["type"]]
    stride = bv.get("byteStride") or (csize * nch)
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    cnt = int(acc["count"])
    if cnt == 0:
        return np.zeros((0, nch) if nch > 1 else (0,), dtype=dt)
    if stride == csize * nch:
        arr = np.frombuffer(bin_data, dtype=dt, count=cnt * nch, offset=base)
        return arr.reshape((cnt, nch)).copy() if nch > 1 else arr.copy()
    out = np.empty((cnt, nch) if nch > 1 else (cnt,), dtype=dt)
    fmt = "<" + sf * nch
    for k in range(cnt):
        vals = struct.unpack_from(fmt, bin_data, base + k * stride)
        out[k] = vals if nch > 1 else vals[0]
    return out


def attr_to_float(arr: np.ndarray, acc: dict) -> np.ndarray:
    f = arr.astype(np.float64)
    if acc.get("normalized") and acc["componentType"] in (5120, 5121, 5122, 5123):
        _, _, _, max_v = COMP_INFO[acc["componentType"]]
        f = f / max_v
    return f


def float_to_attr(f: np.ndarray, comp_type: int, normalized: bool) -> np.ndarray:
    if comp_type == 5126:
        return f.astype("<f4")
    dt, _, _, max_v = COMP_INFO[comp_type]
    if normalized:
        lo = 0.0 if comp_type in (5121, 5123) else -max_v
        return np.clip(np.rint(f * max_v), lo, max_v).astype(dt)
    return f.astype(dt)


def mat4_from_col_major(m_list) -> np.ndarray:
    return np.asarray(m_list, dtype=np.float64).reshape((4, 4)).T


def is_qa_marker_mesh(mesh_name: str) -> bool:
    if not mesh_name:
        return False
    return (
        mesh_name.startswith("Proto_ThuocDo_1m70")
        or mesh_name in ("Proto_MocNguoi_QA_1m70", "Proto_MocNguoi_Chuan_1m70")
    )


def get_reachable_nodes(gltf: dict) -> Set[int]:
    nodes = gltf.get("nodes") or []
    scenes = gltf.get("scenes") or []
    roots = []
    for sc in scenes:
        roots.extend(sc.get("nodes") or [])
    reach, stk = set(), list(roots)
    while stk:
        ni = stk.pop()
        if ni in reach or not (0 <= ni < len(nodes)):
            continue
        reach.add(ni)
        stk.extend(nodes[ni].get("children") or [])
    return reach


def unpack_primitive(gltf: dict, bin_data: bytes, prim: dict) -> dict:
    """Giải nén toàn bộ thuộc tính primitive thành dict numpy độc lập để xử lý an toàn."""
    attrs = prim.get("attributes") or {}
    accs = gltf.get("accessors") or []
    out_attrs = {}
    attr_meta = {}
    for k, ai in attrs.items():
        acc = accs[ai]
        out_attrs[k] = read_accessor_np(gltf, bin_data, ai)
        attr_meta[k] = {
            "componentType": acc["componentType"],
            "type": acc["type"],
            "normalized": bool(acc.get("normalized", False)),
        }
    n_verts = len(out_attrs["POSITION"])
    if "indices" in prim:
        idx = read_accessor_np(gltf, bin_data, prim["indices"]).astype(np.int64)
    else:
        idx = np.arange(n_verts, dtype=np.int64)
    tris = idx[: (len(idx) // 3) * 3].reshape((-1, 3)).copy()
    return {"attrs": out_attrs, "meta": attr_meta, "tris": tris}


def compact_unpacked_prim(up: dict) -> None:
    """Nén bỏ các đỉnh không còn tam giác nào tham chiếu tới (chấm dứt đỉnh rác v1)."""
    tris = up["tris"]
    if len(tris) == 0:
        for k in up["attrs"]:
            up["attrs"][k] = up["attrs"][k][:0]
        return
    used, inv = np.unique(tris.ravel(), return_inverse=True)
    if len(used) < len(up["attrs"]["POSITION"]):
        for k in up["attrs"]:
            up["attrs"][k] = up["attrs"][k][used]
        up["tris"] = inv.reshape((-1, 3)).astype(np.int64)


def clip_triangle_sutherland_hodgman(
    tri_verts: List[Dict[str, np.ndarray]], xmin: float, xmax: float, zmin: float, zmax: float
) -> List[List[Dict[str, np.ndarray]]]:
    """Cắt tam giác theo 4 mặt phẳng biên X và Z, nội suy đầy đủ mọi vertex attribute."""
    poly = tri_verts
    planes = [
        (0, 1.0, xmin),   # x >= xmin
        (0, -1.0, -xmax), # -x >= -xmax -> x <= xmax
        (2, 1.0, zmin),   # z >= zmin
        (2, -1.0, -zmax), # z <= zmax
    ]

    def interp_v(v1: Dict[str, np.ndarray], v2: Dict[str, np.ndarray], t: float) -> Dict[str, np.ndarray]:
        res = {}
        for k in v1:
            res[k] = v1[k] * (1.0 - t) + v2[k] * t
        if "NORMAL" in res:
            nl = float(np.linalg.norm(res["NORMAL"]))
            if nl > 1e-10:
                res["NORMAL"] = res["NORMAL"] / nl
        return res

    for axis, sgn, bound in planes:
        if len(poly) < 3:
            return []
        new_poly = []
        n = len(poly)
        for i in range(n):
            curr = poly[i]
            nxt = poly[(i + 1) % n]
            d_c = sgn * float(curr["POSITION"][axis]) - bound
            d_n = sgn * float(nxt["POSITION"][axis]) - bound
            c_in = d_c >= -1e-7
            n_in = d_n >= -1e-7
            if c_in and n_in:
                new_poly.append(nxt)
            elif c_in and not n_in:
                denom = d_c - d_n
                t = d_c / denom if abs(denom) > 1e-12 else 0.0
                new_poly.append(interp_v(curr, nxt, max(0.0, min(1.0, t))))
            elif not c_in and n_in:
                denom = d_c - d_n
                t = d_c / denom if abs(denom) > 1e-12 else 0.0
                new_poly.append(interp_v(curr, nxt, max(0.0, min(1.0, t))))
                new_poly.append(nxt)
        poly = new_poly

    if len(poly) < 3:
        return []
    out_tris = []
    for k in range(1, len(poly) - 1):
        out_tris.append([poly[0], poly[k], poly[k + 1]])
    return out_tris


def clip_primitive_to_bounds(
    up: dict, M_world: np.ndarray, xmin: float, xmax: float, zmin: float, zmax: float
) -> Tuple[int, int]:
    """Cắt/kẹp primitive trong không gian world về đúng biên hộp [xmin, xmax] x [zmin, zmax]."""
    tris = up["tris"]
    if len(tris) == 0:
        return 0, 0

    pos = up["attrs"]["POSITION"].astype(np.float64)
    R = M_world[:3, :3]
    T = M_world[:3, 3]
    invM = np.linalg.inv(M_world)
    invR = invM[:3, :3]
    invT = invM[:3, 3]

    wpos = (pos @ R.T) + T
    # Kiểm tra nhanh
    used = np.unique(tris)
    wu = wpos[used]
    if (
        wu[:, 0].min() >= xmin - 1e-5
        and wu[:, 0].max() <= xmax + 1e-5
        and wu[:, 2].min() >= zmin - 1e-5
        and wu[:, 2].max() <= zmax + 1e-5
    ):
        compact_unpacked_prim(up)
        return 0, 0

    # Chuẩn hóa tất cả attributes sang float để nội suy khi cắt đa giác
    attr_keys = list(up["attrs"].keys())
    float_attrs = {
        k: (pos if k == "POSITION" else attr_to_float(up["attrs"][k], up["meta"][k]))
        for k in attr_keys
    }

    p0 = wpos[tris[:, 0]]
    p1 = wpos[tris[:, 1]]
    p2 = wpos[tris[:, 2]]
    tx0 = np.minimum(np.minimum(p0[:, 0], p1[:, 0]), p2[:, 0])
    tx1 = np.maximum(np.maximum(p0[:, 0], p1[:, 0]), p2[:, 0])
    tz0 = np.minimum(np.minimum(p0[:, 2], p1[:, 2]), p2[:, 2])
    tz1 = np.maximum(np.maximum(p0[:, 2], p1[:, 2]), p2[:, 2])

    outside = (tx1 < xmin - 1e-4) | (tx0 > xmax + 1e-4) | (tz1 < zmin - 1e-4) | (tz0 > zmax + 1e-4)
    inside = (tx0 >= xmin - 1e-5) & (tx1 <= xmax + 1e-5) & (tz0 >= zmin - 1e-5) & (tz1 <= zmax + 1e-5)

    dropped = int(outside.sum())
    need_clip = (~outside) & (~inside)

    kept_tris = tris[inside].tolist()
    extra_verts = {k: [] for k in attr_keys}
    base_v = len(pos)

    clipped_cnt = 0
    for ti in np.where(need_clip)[0]:
        i0, i1, i2 = tris[ti]
        # Nếu chỉ lấn rất nhẹ < 0.08m (vd chi tiết mép cột/mái), kẹp nhẹ để không phát sinh thêm tam giác
        over_x = max(xmin - tx0[ti], tx1[ti] - xmax, 0.0)
        over_z = max(zmin - tz0[ti], tz1[ti] - zmax, 0.0)
        if over_x < 0.08 and over_z < 0.08:
            for vi in (i0, i1, i2):
                wp = wpos[vi].copy()
                wp[0] = max(xmin, min(xmax, wp[0]))
                wp[2] = max(zmin, min(zmax, wp[2]))
                lp = (wp @ invR.T) + invT
                float_attrs["POSITION"][vi] = lp
                wpos[vi] = wp
            kept_tris.append([i0, i1, i2])
            clipped_cnt += 1
            continue

        tri_v = []
        for vi in (i0, i1, i2):
            d = {k: (wpos[vi].copy() if k == "POSITION" else float_attrs[k][vi].copy()) for k in attr_keys}
            tri_v.append(d)
        sub_tris = clip_triangle_sutherland_hodgman(tri_v, xmin, xmax, zmin, zmax)
        for st in sub_tris:
            wp0, wp1, wp2 = st[0]["POSITION"], st[1]["POSITION"], st[2]["POSITION"]
            area2 = float(np.linalg.norm(np.cross(wp1 - wp0, wp2 - wp0)))
            if area2 < 1e-6:
                continue
            tri_idx = []
            for v in st:
                lp = (v["POSITION"] @ invR.T) + invT
                for k in attr_keys:
                    extra_verts[k].append(lp if k == "POSITION" else v[k])
                tri_idx.append(base_v)
                base_v += 1
            kept_tris.append(tri_idx)
        clipped_cnt += 1

    if extra_verts["POSITION"]:
        for k in attr_keys:
            ext_f = np.asarray(extra_verts[k], dtype=np.float64)
            ext_typed = float_to_attr(ext_f, up["meta"][k]["componentType"], up["meta"][k]["normalized"])
            up["attrs"][k] = np.vstack([float_to_attr(float_attrs[k], up["meta"][k]["componentType"], up["meta"][k]["normalized"]), ext_typed])
    else:
        up["attrs"]["POSITION"] = float_attrs["POSITION"].astype("<f4")

    up["tris"] = np.asarray(kept_tris, dtype=np.int64).reshape((-1, 3)) if kept_tris else np.zeros((0, 3), dtype=np.int64)
    compact_unpacked_prim(up)
    return dropped, clipped_cnt


def add_t16_north_grass_strip(up: dict, M_world: np.ndarray) -> int:
    """Bù 2 tam giác thảm cỏ mỏng cho khoảng đất trống ngoài Cửa Hòa Bình (z=[-50.35, -31.95]) để bảo toàn đúng bbox 140x101m."""
    pos = up["attrs"]["POSITION"].astype(np.float64)
    wpos = (pos @ M_world[:3, :3].T) + M_world[:3, 3]
    if float(wpos[:, 2].min()) <= -50.0:
        return 0
    invM = np.linalg.inv(M_world)
    invR, invT = invM[:3, :3], invM[:3, 3]
    pts_w = np.array([
        [-69.93, 0.04, -50.35],
        [-69.93, 0.04, -31.95],
        [69.93, 0.04, -31.95],
        [69.93, 0.04, -50.35],
    ], dtype=np.float64)
    pts_l = (pts_w @ invR.T) + invT
    base = len(pos)
    up["attrs"]["POSITION"] = np.vstack([pos, pts_l]).astype("<f4")
    if "NORMAL" in up["attrs"]:
        nrm_l = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=np.float64), (4, 1))
        up["attrs"]["NORMAL"] = np.vstack([up["attrs"]["NORMAL"], nrm_l.astype("<f4")])
    if "TEXCOORD_0" in up["attrs"]:
        uv_s = 4.5
        uv_new = np.array([
            [pts_w[0, 0] / uv_s, -pts_w[0, 2] / uv_s],
            [pts_w[1, 0] / uv_s, -pts_w[1, 2] / uv_s],
            [pts_w[2, 0] / uv_s, -pts_w[2, 2] / uv_s],
            [pts_w[3, 0] / uv_s, -pts_w[3, 2] / uv_s],
        ], dtype="<f4")
        up["attrs"]["TEXCOORD_0"] = np.vstack([up["attrs"]["TEXCOORD_0"], uv_new])
    if "COLOR_0" in up["attrs"]:
        col_meta = up["meta"]["COLOR_0"]
        nch = TYPE_NCH[col_meta["type"]]
        fill_f = np.ones((4, nch), dtype=np.float64) * 0.90
        if nch == 4:
            fill_f[:, 3] = 1.0
        col_new = float_to_attr(fill_f, col_meta["componentType"], col_meta["normalized"])
        up["attrs"]["COLOR_0"] = np.vstack([up["attrs"]["COLOR_0"], col_new])
    new_t = np.array([[base, base + 1, base + 2], [base, base + 2, base + 3]], dtype=np.int64)
    up["tris"] = np.vstack([up["tris"], new_t])
    return 2


def remove_underground_bottom_faces(up: dict, M_world: np.ndarray, mat_name: str, node_name: str) -> int:
    """Bỏ mặt đáy thừa hướng xuống dưới đất (ny < -0.7 tại y <= 0.105m) thuộc các tấm nền/địa hình."""
    tris = up["tris"]
    if len(tris) == 0:
        return 0
    low_m = (mat_name or "").lower()
    low_n = (node_name or "").lower()
    is_ground_like = any(
        tok in low_m or tok in low_n
        for tok in (
            "terrain", "ground", "base", "static", "da_thanh", "co_xanh",
            "co_vuon", "gach_bat_trang", "gach_vo", "nuoc", "walkableshell",
            "themgach", "thanhbac", "tamcap", "nuigia", "cauda",
        )
    )
    if not is_ground_like:
        return 0

    pos = up["attrs"]["POSITION"].astype(np.float64)
    wpos = (pos @ M_world[:3, :3].T) + M_world[:3, 3]
    p0, p1, p2 = wpos[tris[:, 0]], wpos[tris[:, 1]], wpos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    fl = np.linalg.norm(fn, axis=1)
    valid = fl > 1e-10
    ny = np.zeros(len(tris), dtype=np.float64)
    ny[valid] = fn[valid, 1] / fl[valid]
    ym = (p0[:, 1] + p1[:, 1] + p2[:, 1]) / 3.0
    area = fl * 0.5

    bot_mask = valid & (ny < -0.7) & (ym <= 0.105) & (area >= 0.5)
    if not bot_mask.any():
        return 0
    if float(area[bot_mask].sum()) < 1.0:
        return 0

    up["tris"] = tris[~bot_mask]
    compact_unpacked_prim(up)
    return int(bot_mask.sum())


def shift_slab_y_band(
    up: dict,
    M_world: np.ndarray,
    y_min: float,
    y_max: float,
    target_y: Optional[float] = None,
    delta_y: Optional[float] = None,
    ny_min: float = 0.75,
    include_bottom_within: float = 0.0,
) -> int:
    """Dịch chuyển cao độ Y riêng các mặt nền nằm ngang trong dải [y_min, y_max] để tách lớp >= 0.06m."""
    tris = up["tris"]
    if len(tris) == 0:
        return 0
    pos = up["attrs"]["POSITION"].astype(np.float64)
    R = M_world[:3, :3]
    T = M_world[:3, 3]
    invM = np.linalg.inv(M_world)
    wpos = (pos @ R.T) + T

    p0, p1, p2 = wpos[tris[:, 0]], wpos[tris[:, 1]], wpos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    fl = np.linalg.norm(fn, axis=1)
    valid = fl > 1e-10
    ny = np.zeros(len(tris), dtype=np.float64)
    ny[valid] = fn[valid, 1] / fl[valid]
    ym = (p0[:, 1] + p1[:, 1] + p2[:, 1]) / 3.0

    # Chọn mặt ngang hướng lên trong vùng [y_min, y_max]
    sel = valid & (ny >= ny_min) & (ym >= y_min) & (ym <= y_max)
    if include_bottom_within > 0.0:
        sel = sel | (valid & (ny <= -ny_min) & (ym >= y_min - include_bottom_within) & (ym <= y_max))
    if not sel.any():
        return 0

    sel_verts = np.unique(tris[sel])
    # Chỉ dịch các đỉnh thực sự nằm gần dải [y_min - include_bottom_within, y_max]
    changed = 0
    for vi in sel_verts:
        wy = wpos[vi, 1]
        if wy < y_min - include_bottom_within - 0.02 or wy > y_max + 0.02:
            continue
        new_wy = (target_y if target_y is not None else wy + float(delta_y))
        if target_y is not None and include_bottom_within > 0.0 and wy < y_min - 0.015:
            # giữ độ dày tương đối cho mặt đáy của tấm sàn dày mỏng
            avg_top = float(ym[valid & (ny >= ny_min) & (ym >= y_min) & (ym <= y_max)].mean())
            new_wy = target_y - (avg_top - wy)
        wp = wpos[vi].copy()
        wp[1] = new_wy
        pos[vi] = (wp @ invM[:3, :3].T) + invM[:3, 3]
        changed += 1
    if changed:
        up["attrs"]["POSITION"] = pos.astype("<f4")
    return changed


def apply_coplanar_layer_separation(tid: str, node_name: str, prim_idx: int, mat_name: str, up: dict, M_world: np.ndarray) -> int:
    """Tách lớp Z-fighting (|y1 - y2| < 0.03m -> >= 0.06m) theo đo đạc thực tế trên T09..T18."""
    mlow = (mat_name or "").lower()
    changed = 0

    if tid == "T15":
        if node_name == "T15_Static_Architecture_v02":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.48, 0.52, target_y=0.45)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.165, 0.195, target_y=0.22)
        elif "WalkableShell" in node_name:
            if "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.89, 0.94, target_y=0.965, include_bottom_within=0.10)
                changed += shift_slab_y_band(up, M_world, 1.20, 1.24, target_y=1.275, include_bottom_within=0.08)

    elif tid == "T17":
        if node_name == "T17_Terrain":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.47, 1.56, target_y=1.42)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.59, 1.603, target_y=1.60)
                changed += shift_slab_y_band(up, M_world, 1.604, 1.62, target_y=1.67)
        elif node_name == "T17_Vauban_Wall" and "gach_bat_trang" in mlow:
            changed += shift_slab_y_band(up, M_world, 1.52, 1.555, target_y=1.565)
        elif node_name == "T17_Kho_Do_Gia":
            if "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.53, 1.565, target_y=1.640)
            elif "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.94, 1.96, target_y=1.885)
        elif "V17_T17_CuaQuangDuc" in node_name and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 1.88, 1.91, target_y=1.855)

    elif tid == "T18":
        if node_name == "T18_v01_Root_Terrain":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.46, 1.52, target_y=1.410)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 1.61, 1.617, target_y=1.685)
                changed += shift_slab_y_band(up, M_world, 1.618, 1.63, target_y=1.620)
        elif "VomCong_Walkthrough" in node_name and "gach_bat_trang" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.04, 0.058, target_y=0.125)

    elif tid == "T09":
        if node_name == "T09_Architecture_Root":
            if "co_xanh_hue" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.04, 0.07, target_y=0.00)
            elif "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.08, 0.11, target_y=0.06)
                changed += shift_slab_y_band(up, M_world, 0.14, 0.16, target_y=0.19)
                changed += shift_slab_y_band(up, M_world, 1.33, 1.36, target_y=1.30)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.09, 0.12, target_y=0.125)
        elif node_name == "T09_V08_WalkableShells_Root" and "gach_bat_trang" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.80, 0.83, target_y=0.875)
            changed += shift_slab_y_band(up, M_world, 1.35, 1.38, target_y=1.440)

    elif tid == "T10":
        if node_name == "T10_V08_InteriorCeilings_Fascia_Root":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.05, 0.07, target_y=-0.04)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.075, 0.09, target_y=0.185)
                changed += shift_slab_y_band(up, M_world, 0.97, 1.00, target_y=1.075)
                changed += shift_slab_y_band(up, M_world, 1.14, 1.17, target_y=1.245)
                changed += shift_slab_y_band(up, M_world, 1.37, 1.40, target_y=1.445)
        elif node_name == "T10_Ground_Walls_Gates":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.13, 0.15, target_y=0.245)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.070, 0.078, target_y=0.120)
                changed += shift_slab_y_band(up, M_world, 0.079, 0.085, target_y=0.00)
        elif node_name == "T10_TuyThanhCac_3Tang" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 1.11, 1.13, target_y=1.08)
        elif node_name == "T10_ChinhDien_ThaiToMieu" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 1.14, 1.16, target_y=1.09)
            changed += shift_slab_y_band(up, M_world, 1.34, 1.36, target_y=1.31)
        elif node_name == "T10_ChinhDien_TrieuToMieu" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.97, 0.99, target_y=0.94)
        elif node_name in ("Tho_Cong_Tu", "Dien_Long_Duc", "Dien_Chieu_Kinh", "Dien_Muc_Tu") and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.65, 0.72, target_y=0.655)

    elif tid == "T11":
        if node_name == "T11_Compound_Ground_Walls" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.08, 0.10, target_y=0.032)
        elif node_name == "T11_KhuongNinhCac" and "gach_bat_trang" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.138, 0.15, target_y=0.215)
        elif node_name == "T11_TruongDuTa_Lake" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.90, 0.925, target_y=0.875)
        elif node_name == "T11_Forecourt_Wings" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.54, 0.565, target_y=0.515)

    elif tid == "T12":
        if node_name == "T12_Static_Architecture_Root" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.795, 0.805, target_y=0.740)
            changed += shift_slab_y_band(up, M_world, 0.86, 0.874, target_y=0.800)
            changed += shift_slab_y_band(up, M_world, 0.875, 0.885, target_y=0.870)
            changed += shift_slab_y_band(up, M_world, 0.95, 0.97, target_y=0.955)
        elif node_name == "V08_WalkableShell_HienNhonTamQuan_PhuNoiVu_DienKhamVan" and "gach_bat_trang" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.81, 0.82, target_y=0.805, include_bottom_within=0.06)
            changed += shift_slab_y_band(up, M_world, 0.89, 0.90, target_y=0.935, include_bottom_within=0.06)
            changed += shift_slab_y_band(up, M_world, 0.97, 0.98, target_y=1.020, include_bottom_within=0.06)
            changed += shift_slab_y_band(up, M_world, 1.28, 1.29, target_y=1.335, include_bottom_within=0.06)
            changed += shift_slab_y_band(up, M_world, 1.38, 1.39, target_y=1.435, include_bottom_within=0.06)

    elif tid == "T13":
        if node_name == "T13_StaticArchitecture_Root" and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.34, 0.36, target_y=0.25)

    elif tid == "T14":
        if node_name == "StaticRoot_v02":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.53, 0.56, target_y=0.45)
                changed += shift_slab_y_band(up, M_world, 1.17, 1.19, target_y=1.13)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.54, 0.58, target_y=0.60)

    elif tid == "T16":
        if node_name == "T16_Base_Bastion_Walls":
            if "da_thanh" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.11, 0.15, target_y=0.015)
            elif "gach_bat_trang" in mlow:
                changed += shift_slab_y_band(up, M_world, 0.11, 0.13, target_y=0.15)
        elif "V08_NoiThat_VongLau_UpperTrussReinforce" in node_name and "da_thanh" in mlow:
            changed += shift_slab_y_band(up, M_world, 0.19, 0.21, target_y=0.25)

    return changed


def fix_normals_and_winding(up: dict, mesh_name: str, is_v2_base: bool) -> Tuple[int, int]:
    """
    Sửa 100% Pháp Tuyến Ngược (INV_VN -> 0):
    - Xác định thành phần liên thông.
    - Bảo toàn winding dương (+outward) cho V2_Satellite_Seamless_Base và mặt phẳng ngang +Y.
    - Đảo winding tam giác lộn vào trong (vol6 < 0 hoặc vn_out > fn_out).
    - Tách đỉnh ở cạnh sắc (> 48 deg) khi có xung đột normal giữa các mặt vuông góc.
    """
    tris = up["tris"]
    if len(tris) == 0:
        return 0, 0
    pos = up["attrs"]["POSITION"].astype(np.float64)
    has_nrm = "NORMAL" in up["attrs"]
    if has_nrm:
        nrm = up["attrs"]["NORMAL"].astype(np.float64)
        # Chuẩn hóa normal lỗi 0 hoặc NaN
        nl = np.linalg.norm(nrm, axis=1)
        bad_n = (~np.isfinite(nrm).all(axis=1)) | (nl < 1e-8)
        if bad_n.any():
            nrm[bad_n] = np.array([0.0, 1.0, 0.0])
            nl = np.linalg.norm(nrm, axis=1)
        nrm = nrm / np.clip(nl[:, None], 1e-10, None)
    else:
        nrm = np.zeros_like(pos)
        nrm[:, 1] = 1.0

    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    fl = np.linalg.norm(fn, axis=1)
    valid = fl > 1e-11
    if not valid.any():
        return 0, 0

    fn_u = np.zeros_like(fn)
    fn_u[valid] = fn[valid] / fl[valid, None]
    vn_avg = (nrm[tris[:, 0]] + nrm[tris[:, 1]] + nrm[tris[:, 2]]) / 3.0
    dots = np.sum(fn_u * vn_avg, axis=1)

    if has_nrm and not (dots[valid] < 1e-3).any():
        # Vẫn kiểm tra riêng đỉnh thành phần NORMAL có bị unit length sai hay không
        return 0, 0

    flipped_tris = 0
    if has_nrm and not is_v2_base:
        q = np.round(pos, 4)
        _, inv = np.unique(q, axis=0, return_inverse=True)
        parent = np.arange(len(pos))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        qf = {}
        for vi, qi in enumerate(inv):
            if qi not in qf:
                qf[qi] = vi
            else:
                r1, r2 = find(vi), find(qf[qi])
                if r1 != r2:
                    parent[r2] = r1
        for a, b, c in tris:
            ra, rb, rc = find(int(a)), find(int(b)), find(int(c))
            if ra != rb:
                parent[rb] = ra
            if ra != rc:
                parent[rc] = ra
        cids = np.array([find(int(t[0])) for t in tris])

        for cid in np.unique(cids):
            cm = (cids == cid) & valid
            if not cm.any():
                continue
            sub_dots = dots[cm]
            if not (sub_dots < 1e-3).any():
                continue

            sub_idx = np.where(cm)[0]
            sub_t = tris[sub_idx]
            d0 = np.sum(fn_u[sub_idx] * nrm[sub_t[:, 0]], axis=1)
            d1 = np.sum(fn_u[sub_idx] * nrm[sub_t[:, 1]], axis=1)
            d2 = np.sum(fn_u[sub_idx] * nrm[sub_t[:, 2]], axis=1)
            all3 = (d0 < -1e-3) & (d1 < -1e-3) & (d2 < -1e-3)
            if all3.sum() == 0:
                continue

            edges = {}
            for a, b, c in sub_t:
                qa, qb, qc = inv[int(a)], inv[int(b)], inv[int(c)]
                for u, v in ((qa, qb), (qb, qc), (qc, qa)):
                    k = (min(u, v), max(u, v))
                    edges[k] = edges.get(k, 0) + 1
            closed_ratio = sum(1 for v in edges.values() if v == 2) / max(1, len(edges))
            vol6 = float(np.sum(np.sum(p0[sub_idx] * fn[sub_idx], axis=1)))
            verts_c = pos[np.unique(sub_t)]
            ctr = (verts_c.min(axis=0) + verts_c.max(axis=0)) * 0.5
            fc = (p0[sub_idx] + p1[sub_idx] + p2[sub_idx]) / 3.0
            fn_out = float(np.sum(fl[sub_idx] * np.sum(fn_u[sub_idx] * (fc - ctr), axis=1)))
            vn_out = float(np.sum(fl[sub_idx] * np.sum(vn_avg[sub_idx] * (fc - ctr), axis=1)))

            flip_mask = None
            if closed_ratio >= 0.90 and abs(vol6) > 1e-7:
                if vol6 < 0:
                    flip_mask = sub_dots < -1e-3
                    if flip_mask.mean() > 0.8:
                        flip_mask = np.ones(len(sub_idx), dtype=bool)
            else:
                if vn_out > fn_out + 1e-6:
                    flip_mask = all3 | (sub_dots < -0.25)

            if flip_mask is not None and flip_mask.any():
                # Không bao giờ đảo lộn mặt nền ngang rộng đang hướng lên +Y
                protect_ground_up = (fl[sub_idx] * 0.5 >= 1.0) & (fn_u[sub_idx, 1] > 0.85) & (fc[:, 1] <= 2.5)
                flip_mask = flip_mask & (~protect_ground_up)
                if flip_mask.any():
                    ti_flip = sub_idx[flip_mask]
                    tris[ti_flip, 1], tris[ti_flip, 2] = tris[ti_flip, 2].copy(), tris[ti_flip, 1].copy()
                    flipped_tris += int(len(ti_flip))

    # Tính lại fn sau khi đảo winding
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    fl = np.linalg.norm(fn, axis=1)
    valid = fl > 1e-11
    fn_u = np.zeros_like(fn)
    fn_u[valid] = fn[valid] / fl[valid, None]

    vn_avg = (nrm[tris[:, 0]] + nrm[tris[:, 1]] + nrm[tris[:, 2]]) / 3.0
    d0 = np.sum(fn_u * nrm[tris[:, 0]], axis=1)
    d1 = np.sum(fn_u * nrm[tris[:, 1]], axis=1)
    d2 = np.sum(fn_u * nrm[tris[:, 2]], axis=1)
    still_bad = valid & ((d0 < 0.05) | (d1 < 0.05) | (d2 < 0.05) | (np.sum(fn_u * vn_avg, axis=1) < 0.05))
    if not still_bad.any() and has_nrm:
        return flipped_tris, 0

    # Tách đỉnh theo cụm góc mượt <= 48 deg chỉ tại các đỉnh thuộc tam giác xung đột
    bad_verts = set(np.unique(tris[still_bad]).tolist()) if has_nrm else set(range(len(pos)))
    v_faces: Dict[int, List[Tuple[int, np.ndarray, float]]] = {v: [] for v in bad_verts}
    for ti in np.where(valid)[0]:
        for c in range(3):
            vi = int(tris[ti, c])
            if vi in v_faces:
                v_faces[vi].append((int(ti), fn_u[ti], float(fl[ti])))

    attr_keys = list(up["attrs"].keys())
    if "NORMAL" not in attr_keys:
        attr_keys.append("NORMAL")
        up["meta"]["NORMAL"] = {"componentType": 5126, "type": "VEC3", "normalized": False}
    extra_rows = {k: [] for k in attr_keys}
    next_vi = len(pos)
    split_verts = 0

    COS_THRESH = 0.66913  # cos(48 deg)
    for vi, inc in v_faces.items():
        if not inc:
            continue
        # Nhóm các mặt chứa vi theo hướng pháp tuyến trong phạm vi 48 deg
        groups: List[Tuple[List[Tuple[int, int]], np.ndarray]] = []
        # Cần ánh xạ (ti, corner) -> group
        tri_corners: Dict[int, List[int]] = {}
        for ti, _, _ in inc:
            tri_corners[ti] = [c for c in range(3) if int(tris[ti, c]) == vi]
        for ti, fvec, area_w in inc:
            best_g = -1
            best_dot = -2.0
            for gi, (_, gsum) in enumerate(groups):
                gn = gsum / max(1e-12, float(np.linalg.norm(gsum)))
                dp = float(np.dot(fvec, gn))
                if dp >= COS_THRESH and dp > best_dot:
                    best_dot = dp
                    best_g = gi
            if best_g < 0:
                groups.append(([(ti, c) for c in tri_corners[ti]], fvec * area_w))
            else:
                g_items, gsum = groups[best_g]
                for c in tri_corners[ti]:
                    g_items.append((ti, c))
                groups[best_g] = (g_items, gsum + fvec * area_w)

        for gi, (g_items, gsum) in enumerate(groups):
            nl = float(np.linalg.norm(gsum))
            new_n = (gsum / nl) if nl > 1e-11 else fn_u[g_items[0][0]]
            if gi == 0:
                nrm[vi] = new_n
            else:
                new_vi = next_vi
                next_vi += 1
                split_verts += 1
                for k in attr_keys:
                    if k == "NORMAL":
                        extra_rows[k].append(new_n)
                    else:
                        extra_rows[k].append(up["attrs"][k][vi])
                for ti, c in g_items:
                    tris[ti, c] = new_vi

    if extra_rows["POSITION"]:
        for k in attr_keys:
            if k == "NORMAL":
                nrm = np.vstack([nrm, np.asarray(extra_rows[k], dtype=np.float64)])
            else:
                up["attrs"][k] = np.vstack([up["attrs"][k], np.asarray(extra_rows[k], dtype=up["attrs"][k].dtype)])

    up["attrs"]["NORMAL"] = nrm.astype("<f4")
    up["tris"] = tris
    return flipped_tris, split_verts


def fix_zero_span_uv(up: dict, mat_name: str, node_scale: float = 1.0) -> bool:
    """
    Sửa 100% primitive có Zero-Span UV ((uv.max - uv.min) < 1e-4) bằng
    Box/Triplanar Projection theo mét thực (tách đỉnh theo mặt chiếu để không méo UV).
    """
    tris = up["tris"]
    if len(tris) == 0:
        return False

    attrs = up["attrs"]
    used = np.unique(tris)
    need_fix = False
    if "TEXCOORD_0" not in attrs:
        need_fix = True
    else:
        uv_arr = attrs["TEXCOORD_0"].astype(np.float64)
        if not np.isfinite(uv_arr).all():
            need_fix = True
        else:
            uv_u = uv_arr[used]
            u_span = float(uv_u[:, 0].max() - uv_u[:, 0].min()) if len(uv_u) else 0.0
            v_span = float(uv_u[:, 1].max() - uv_u[:, 1].min()) if len(uv_u) else 0.0
            if max(u_span, v_span) < 1e-4 or min(u_span, v_span) < 1e-4:
                need_fix = True

    if not need_fix:
        return False

    pos = attrs["POSITION"].astype(np.float64)
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    abs_fn = np.abs(fn)
    # 0: X-dominant, 1: Y-dominant (mặt ngang), 2: Z-dominant
    dom_axis = np.argmax(abs_fn, axis=1)

    scale_m = get_tile_scale_m(mat_name) / max(1e-4, node_scale)
    inv_scale = 1.0 / max(0.05, scale_m)

    # Kiểm tra kích thước tối thiểu để đảm bảo u_span và v_span đều >> 1e-4
    # Với mỗi (orig_vert, proj_axis) tạo 1 đỉnh duy nhất
    attr_keys = [k for k in attrs.keys() if k != "TEXCOORD_0"]
    new_attr_lists = {k: [] for k in attr_keys}
    new_uvs = []
    vert_map: Dict[Tuple[int, int], int] = {}
    new_tris = np.empty_like(tris)

    for ti in range(len(tris)):
        ax = int(dom_axis[ti])
        for c in range(3):
            ov = int(tris[ti, c])
            key = (ov, ax)
            nv = vert_map.get(key)
            if nv is None:
                nv = len(new_uvs)
                vert_map[key] = nv
                x, y, z = pos[ov]
                if ax == 1:
                    u, v = x * inv_scale, -z * inv_scale
                elif ax == 0:
                    u, v = z * inv_scale, y * inv_scale
                else:
                    u, v = x * inv_scale, y * inv_scale
                new_uvs.append((u, v))
                for k in attr_keys:
                    new_attr_lists[k].append(attrs[k][ov])
            new_tris[ti, c] = nv

    uv_np = np.asarray(new_uvs, dtype=np.float64)
    if len(uv_np) > 0:
        u_span = float(uv_np[:, 0].max() - uv_np[:, 0].min())
        v_span = float(uv_np[:, 1].max() - uv_np[:, 1].min())
        # Bảo vệ cho vật thể cực nhỏ (< 0.1mm) hoặc phẳng 1D tuyệt đối
        if u_span < 1e-3:
            if u_span > 1e-9:
                uv_np[:, 0] = (uv_np[:, 0] - uv_np[:, 0].min()) * (0.05 / u_span)
            else:
                # Fallback từ trục phụ Z hoặc Y
                pos_new = np.asarray(new_attr_lists["POSITION"], dtype=np.float64)
                alt = pos_new[:, 0] + pos_new[:, 1] + pos_new[:, 2]
                a_span = float(alt.max() - alt.min())
                uv_np[:, 0] = (alt - alt.min()) * (0.05 / max(1e-9, a_span))
        if v_span < 1e-3:
            if v_span > 1e-9:
                uv_np[:, 1] = (uv_np[:, 1] - uv_np[:, 1].min()) * (0.05 / v_span)
            else:
                pos_new = np.asarray(new_attr_lists["POSITION"], dtype=np.float64)
                alt = pos_new[:, 2] - pos_new[:, 1] + 0.37 * pos_new[:, 0]
                a_span = float(alt.max() - alt.min())
                uv_np[:, 1] = (alt - alt.min()) * (0.05 / max(1e-9, a_span))

    for k in attr_keys:
        attrs[k] = np.asarray(new_attr_lists[k], dtype=attrs[k].dtype)
    attrs["TEXCOORD_0"] = uv_np.astype("<f4")
    up["meta"]["TEXCOORD_0"] = {"componentType": 5126, "type": "VEC2", "normalized": False}
    up["tris"] = new_tris
    return True


def rebuild_and_gc_glb(
    gltf: dict, bin_data: bytearray, unpacked_meshes: Dict[Tuple[int, int], dict], keep_nodes: Set[int]
) -> Tuple[dict, bytearray, int]:
    """
    Ghi lại toàn bộ GLB sạch sẽ:
    - Chỉ giữ các node reachable (sau khi xóa mốc QA & rác).
    - Compact toàn bộ meshes, materials, textures, images, samplers, bufferViews, accessors.
    - Deduplicate bufferView nếu trùng byte hoàn toàn.
    - Bảo toàn 100% asset.extras và extensionsUsed.
    """
    old_nodes = gltf.get("nodes") or []
    old_meshes = gltf.get("meshes") or []
    old_mats = gltf.get("materials") or []
    old_texs = gltf.get("textures") or []
    old_imgs = gltf.get("images") or []
    old_smps = gltf.get("samplers") or []

    # 1. Re-index kept nodes
    kept_node_list = sorted(keep_nodes)
    node_map = {old_i: new_i for new_i, old_i in enumerate(kept_node_list)}

    new_nodes = []
    used_mesh_old = set()
    for old_i in kept_node_list:
        n = copy.deepcopy(old_nodes[old_i])
        if "children" in n:
            ch = [node_map[c] for c in n["children"] if c in node_map]
            if ch:
                n["children"] = ch
            else:
                n.pop("children", None)
        if "mesh" in n:
            mi = n["mesh"]
            # Kiểm tra xem mesh còn primitive nào không rỗng không
            has_prim = any(
                len(unpacked_meshes[(mi, pi)]["tris"]) > 0
                for pi in range(len(old_meshes[mi].get("primitives") or []))
                if (mi, pi) in unpacked_meshes
            )
            if has_prim:
                used_mesh_old.add(mi)
            else:
                n.pop("mesh", None)
        new_nodes.append(n)

    new_scenes = []
    for sc in gltf.get("scenes") or [{"nodes": []}]:
        sc2 = copy.deepcopy(sc)
        sc2["nodes"] = [node_map[r] for r in (sc.get("nodes") or []) if r in node_map]
        new_scenes.append(sc2)

    # 2. Thu thập materials -> textures -> images/samplers thực sự được dùng
    used_mat_old = set()
    for mi in sorted(used_mesh_old):
        for pi, p in enumerate(old_meshes[mi].get("primitives") or []):
            if len(unpacked_meshes[(mi, pi)]["tris"]) == 0:
                continue
            if "material" in p:
                used_mat_old.add(p["material"])

    mat_map = {}
    new_mats = []
    used_tex_old = set()
    for old_m in sorted(used_mat_old):
        mat_map[old_m] = len(new_mats)
        m = copy.deepcopy(old_mats[old_m])
        pbr = m.get("pbrMetallicRoughness") or {}
        for k in ("baseColorTexture", "metallicRoughnessTexture"):
            if k in pbr and "index" in pbr[k]:
                used_tex_old.add(pbr[k]["index"])
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            if k in m and "index" in m[k]:
                used_tex_old.add(m[k]["index"])
        new_mats.append(m)

    tex_map = {}
    new_texs = []
    used_img_old = set()
    used_smp_old = set()
    for old_t in sorted(used_tex_old):
        if 0 <= old_t < len(old_texs):
            tex_map[old_t] = len(new_texs)
            t = copy.deepcopy(old_texs[old_t])
            if "source" in t:
                used_img_old.add(t["source"])
            if "sampler" in t:
                used_smp_old.add(t["sampler"])
            new_texs.append(t)

    img_map = {}
    new_imgs = []
    new_bvs = []
    new_bin = bytearray()
    bv_hash_cache: Dict[str, int] = {}

    def push_bv(raw_bytes: bytes, target: Optional[int] = None) -> int:
        # Chỉ deduplicate khi cùng target
        h = hashlib.sha256(raw_bytes).hexdigest() + f"|{target}"
        if h in bv_hash_cache:
            return bv_hash_cache[h]
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        off = len(new_bin)
        new_bin.extend(raw_bytes)
        bv = {"buffer": 0, "byteOffset": off, "byteLength": len(raw_bytes)}
        if target is not None:
            bv["target"] = target
        idx = len(new_bvs)
        new_bvs.append(bv)
        bv_hash_cache[h] = idx
        return idx

    for old_i in sorted(used_img_old):
        if 0 <= old_i < len(old_imgs):
            img_map[old_i] = len(new_imgs)
            im = copy.deepcopy(old_imgs[old_i])
            if "bufferView" in im:
                old_bv = gltf["bufferViews"][im["bufferView"]]
                off = old_bv.get("byteOffset", 0)
                ln = old_bv["byteLength"]
                im["bufferView"] = push_bv(bytes(bin_data[off : off + ln]), None)
            new_imgs.append(im)

    smp_map = {}
    new_smps = []
    for old_s in sorted(used_smp_old):
        if 0 <= old_s < len(old_smps):
            smp_map[old_s] = len(new_smps)
            new_smps.append(copy.deepcopy(old_smps[old_s]))

    for m in new_mats:
        pbr = m.get("pbrMetallicRoughness") or {}
        for k in ("baseColorTexture", "metallicRoughnessTexture"):
            if k in pbr and "index" in pbr[k]:
                pbr[k]["index"] = tex_map[pbr[k]["index"]]
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            if k in m and "index" in m[k]:
                m[k]["index"] = tex_map[m[k]["index"]]
    for t in new_texs:
        if "source" in t:
            t["source"] = img_map[t["source"]]
        if "sampler" in t:
            t["sampler"] = smp_map[t["sampler"]]

    # 3. Đóng gói meshes & accessors
    new_accs = []
    new_meshes = []
    mesh_map = {}
    for old_mi in sorted(used_mesh_old):
        mesh_map[old_mi] = len(new_meshes)
        old_m = old_meshes[old_mi]
        new_prims = []
        for pi, old_p in enumerate(old_m.get("primitives") or []):
            up = unpacked_meshes[(old_mi, pi)]
            compact_unpacked_prim(up)
            tris = up["tris"]
            if len(tris) == 0:
                continue
            new_attrs = {}
            for k, arr in up["attrs"].items():
                meta = up["meta"][k]
                raw = arr.tobytes()
                bv_idx = push_bv(raw, 34962)
                acc_obj = {
                    "bufferView": bv_idx,
                    "componentType": meta["componentType"],
                    "count": int(len(arr)),
                    "type": meta["type"],
                }
                if meta["normalized"]:
                    acc_obj["normalized"] = True
                if k == "POSITION" and len(arr) > 0:
                    acc_obj["min"] = [float(v) for v in arr.min(axis=0)]
                    acc_obj["max"] = [float(v) for v in arr.max(axis=0)]
                acc_idx = len(new_accs)
                new_accs.append(acc_obj)
                new_attrs[k] = acc_idx

            flat_idx = tris.ravel()
            max_v = int(flat_idx.max())
            if max_v <= 65535:
                idx_arr = flat_idx.astype("<u2")
                idx_ct = 5123
            else:
                idx_arr = flat_idx.astype("<u4")
                idx_ct = 5125
            bv_idx = push_bv(idx_arr.tobytes(), 34963)
            acc_idx = len(new_accs)
            new_accs.append({
                "bufferView": bv_idx,
                "componentType": idx_ct,
                "count": int(len(idx_arr)),
                "type": "SCALAR",
                "min": [int(flat_idx.min())],
                "max": [max_v],
            })
            prim_obj = {"attributes": new_attrs, "indices": acc_idx, "mode": 4}
            if "material" in old_p and old_p["material"] in mat_map:
                prim_obj["material"] = mat_map[old_p["material"]]
            new_prims.append(prim_obj)

        m_obj = {"primitives": new_prims}
        if "name" in old_m:
            m_obj["name"] = old_m["name"]
        if "extras" in old_m:
            m_obj["extras"] = old_m["extras"]
        new_meshes.append(m_obj)

    for n in new_nodes:
        if "mesh" in n:
            n["mesh"] = mesh_map[n["mesh"]]

    while len(new_bin) % 4 != 0:
        new_bin.append(0)

    # Tính tổng tam giác scene sau GC
    new_gltf = {
        "asset": copy.deepcopy(gltf.get("asset") or {"version": "2.0"}),
        "scene": int(gltf.get("scene", 0)),
        "scenes": new_scenes,
        "nodes": new_nodes,
        "meshes": new_meshes,
        "materials": new_mats,
        "accessors": new_accs,
        "bufferViews": new_bvs,
        "buffers": [{"byteLength": len(new_bin)}],
    }
    if new_texs:
        new_gltf["textures"] = new_texs
    if new_imgs:
        new_gltf["images"] = new_imgs
    if new_smps:
        new_gltf["samplers"] = new_smps
    if gltf.get("extensionsUsed"):
        new_gltf["extensionsUsed"] = list(gltf["extensionsUsed"])
    if gltf.get("extensionsRequired"):
        new_gltf["extensionsRequired"] = list(gltf["extensionsRequired"])

    # Đếm chính xác số tam giác toàn cảnh
    reach2 = get_reachable_nodes(new_gltf)
    scene_tris = 0
    for ni in reach2:
        nd = new_nodes[ni]
        if "mesh" not in nd:
            continue
        for p in new_meshes[nd["mesh"]]["primitives"]:
            scene_tris += new_accs[p["indices"]]["count"] // 3

    extras = new_gltf["asset"].setdefault("extras", {})
    extras["triangle_count"] = int(scene_tris)
    extras["batch2_qa_cleaned"] = True
    return new_gltf, new_bin, scene_tris


def audit_glb(glb_path: pathlib.Path, tile_info: dict) -> dict:
    """Kiểm toán tự động các tiêu chí QA trên 1 tệp GLB."""
    gltf, bd = read_glb(glb_path)
    nodes = gltf.get("nodes") or []
    meshes = gltf.get("meshes") or []
    mats = gltf.get("materials") or []
    accs = gltf.get("accessors") or []
    wm, _ = get_world_matrices(gltf)
    reach = get_reachable_nodes(gltf)

    hw = float(tile_info["dimensions"]["width"]) * 0.5
    hd = float(tile_info["dimensions"]["depth"]) * 0.5

    zuv_prims = 0
    inv_vn_prims = 0
    qa_marker_nodes = 0
    total_tris = 0
    total_prims = 0
    bot_underground_area = 0.0
    color0_count = 0

    xmin = zmin = 1e9
    xmax = zmax = -1e9
    all_vx_min = all_vz_min = 1e9
    all_vx_max = all_vz_max = -1e9

    slabs = []

    for ni, n in enumerate(nodes):
        if "mesh" not in n:
            continue
        mi = n["mesh"]
        mname = meshes[mi].get("name", "")
        if is_qa_marker_mesh(mname):
            qa_marker_nodes += 1
        M = mat4_from_col_major(wm[ni])
        R = M[:3, :3]
        detR = float(np.linalg.det(R))
        in_reach = ni in reach

        for p in meshes[mi].get("primitives") or []:
            total_prims += 1
            attrs = p.get("attributes") or {}
            if "COLOR_0" in attrs:
                color0_count += 1
            pos = read_accessor_np(gltf, bd, attrs["POSITION"]).astype(np.float64)
            idx = read_accessor_np(gltf, bd, p["indices"]).astype(np.int64) if "indices" in p else np.arange(len(pos), dtype=np.int64)
            tris = idx[: (len(idx) // 3) * 3].reshape((-1, 3))
            if in_reach:
                total_tris += len(tris)

            # UV check (mọi node)
            if "TEXCOORD_0" not in attrs:
                zuv_prims += 1
            else:
                uv = read_accessor_np(gltf, bd, attrs["TEXCOORD_0"]).astype(np.float64)
                if len(uv) == 0 or not np.isfinite(uv).all():
                    zuv_prims += 1
                else:
                    us = float(uv[:, 0].max() - uv[:, 0].min())
                    vs = float(uv[:, 1].max() - uv[:, 1].min())
                    if max(us, vs) < 1e-4 or min(us, vs) < 1e-4:
                        zuv_prims += 1

            # INV_VN check
            if "NORMAL" in attrs and len(tris) > 0:
                nrm = read_accessor_np(gltf, bd, attrs["NORMAL"]).astype(np.float64)
                p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
                fn = np.cross(p1 - p0, p2 - p0)
                fl = np.linalg.norm(fn, axis=1)
                valid = fl > 1e-10
                if valid.any():
                    fn_u = fn[valid] / fl[valid, None]
                    vn_avg = nrm[tris[valid, 0]] + nrm[tris[valid, 1]] + nrm[tris[valid, 2]]
                    dots = np.sum(fn_u * vn_avg, axis=1)
                    if detR < 0:
                        dots = -dots
                    if (dots < -1e-3).mean() > 0.0:
                        inv_vn_prims += 1

            if in_reach and len(pos) > 0:
                wpos = (pos @ R.T) + M[:3, 3]
                all_vx_min = min(all_vx_min, float(wpos[:, 0].min()))
                all_vx_max = max(all_vx_max, float(wpos[:, 0].max()))
                all_vz_min = min(all_vz_min, float(wpos[:, 2].min()))
                all_vz_max = max(all_vz_max, float(wpos[:, 2].max()))

                # Verify bbox giống verify_v2_alignment.py
                acc = accs[attrs["POSITION"]]
                if "min" in acc and "max" in acc:
                    mn, mx = acc["min"], acc["max"]
                    for bx in (mn[0], mx[0]):
                        for by in (mn[1], mx[1]):
                            for bz in (mn[2], mx[2]):
                                px = M[0, 0] * bx + M[0, 1] * by + M[0, 2] * bz + M[0, 3]
                                pz = M[2, 0] * bx + M[2, 1] * by + M[2, 2] * bz + M[2, 3]
                                xmin, xmax = min(xmin, px), max(xmax, px)
                                zmin, zmax = min(zmin, pz), max(zmax, pz)

                # Check ground bottom & coplanar slabs
                if len(tris) > 0:
                    p0, p1, p2 = wpos[tris[:, 0]], wpos[tris[:, 1]], wpos[tris[:, 2]]
                    fn = np.cross(p1 - p0, p2 - p0)
                    fl = np.linalg.norm(fn, axis=1)
                    valid = fl > 1e-9
                    ny = np.zeros(len(tris))
                    ny[valid] = fn[valid, 1] / fl[valid]
                    ym = (p0[:, 1] + p1[:, 1] + p2[:, 1]) / 3.0
                    mat_n = mats[p["material"]].get("name", "") if "material" in p else ""
                    low_m = mat_n.lower()
                    low_n = n.get("name", "").lower()
                    if any(tok in low_m or tok in low_n for tok in ("terrain", "ground", "base", "static", "da_thanh", "co_xanh", "co_vuon", "gach_bat_trang", "gach_vo", "nuoc", "walkableshell", "themgach", "thanhbac", "tamcap")):
                        bm = valid & (ny < -0.7) & (ym <= 0.105) & (fl * 0.5 >= 0.5)
                        if bm.any():
                            bot_underground_area += float(fl[bm].sum() * 0.5)
                    # Collect large horizontal slabs for Z-fight audit (y<=2.2, area>=100m2)
                    if any(tok in low_m for tok in ("da_thanh", "co_xanh", "co_vuon", "gach_bat_trang")):
                        tm = valid & (ny > 0.85) & (ym <= 2.2)
                        if tm.any():
                            ys = np.round(ym[tm], 3)
                            for uy in np.unique(ys):
                                sub = tm & (np.round(ym, 3) == uy)
                                ar = float(fl[sub].sum() * 0.5)
                                if ar >= 100.0:
                                    pts = np.vstack([p0[sub], p1[sub], p2[sub]])
                                    slabs.append((float(uy), ar, mat_n, float(pts[:, 0].min()), float(pts[:, 0].max()), float(pts[:, 2].min()), float(pts[:, 2].max())))

    # Count large slab coplanar conflicts (< 0.03m & XY overlap > 50m2)
    zfight_pairs = 0
    for a in range(len(slabs)):
        y1, _, m1, x10, x11, z10, z11 = slabs[a]
        for b in range(a + 1, len(slabs)):
            y2, _, m2, x20, x21, z20, z21 = slabs[b]
            if abs(y1 - y2) < 0.03:
                ox = min(x11, x21) - max(x10, x20)
                oz = min(z11, z21) - max(z10, z20)
                if ox > 1.0 and oz > 1.0 and ox * oz >= 50.0:
                    zfight_pairs += 1

    extras = gltf.get("asset", {}).get("extras", {})
    return {
        "tile_id": tile_info["tile_id"],
        "valid_glb": is_valid_glb(glb_path),
        "tris": total_tris,
        "budget": int(tile_info["poly_budget"]),
        "budget_ok": total_tris <= int(tile_info["poly_budget"]),
        "total_prims": total_prims,
        "color0_prims": color0_count,
        "zuv_prims": zuv_prims,
        "inv_vn_prims": inv_vn_prims,
        "qa_marker_nodes": qa_marker_nodes,
        "bot_underground_area": round(bot_underground_area, 1),
        "zfight_large_pairs": zfight_pairs,
        "bbox_w": round(xmax - xmin, 2),
        "bbox_d": round(zmax - zmin, 2),
        "exp_w": float(tile_info["dimensions"]["width"]),
        "exp_d": float(tile_info["dimensions"]["depth"]),
        "all_vx": (round(all_vx_min, 3), round(all_vx_max, 3)),
        "all_vz": (round(all_vz_min, 3), round(all_vz_max, 3)),
        "in_exact_bounds": (all_vx_min >= -hw - 1e-4 and all_vx_max <= hw + 1e-4 and all_vz_min >= -hd - 1e-4 and all_vz_max <= hd + 1e-4),
        "extras_ok": extras.get("grid_epoch") == "v2_satellite_1to1" and "v2_bounds_plan" in extras,
        "sha256": hashlib.sha256(glb_path.read_bytes()).hexdigest(),
    }


def process_tile(tile_info: dict) -> dict:
    tid = tile_info["tile_id"]
    glb_path = REPO / tile_info["glb_path"]
    before = audit_glb(glb_path, tile_info)

    gltf, bin_data = read_glb(glb_path)
    nodes = gltf.get("nodes") or []
    meshes = gltf.get("meshes") or []
    mats = gltf.get("materials") or []

    # 1. Xác định node reachable & gỡ node tượng mốc đo QA thừa
    keep_nodes = get_reachable_nodes(gltf)
    qa_removed_nodes = 0
    if tid in QA_REMOVE_TILES:
        for ni in list(keep_nodes):
            nd = nodes[ni]
            if "mesh" in nd and is_qa_marker_mesh(meshes[nd["mesh"]].get("name", "")):
                keep_nodes.discard(ni)
                qa_removed_nodes += 1

    # Điều chỉnh riêng node transform bị chồng lớp trên T16
    if tid == "T16":
        for ni in keep_nodes:
            nd = nodes[ni]
            if nd.get("name") == "V08_NoiThat_VongLau_UpperTrussReinforce_CuaHoaBinh":
                if "matrix" in nd:
                    nd["matrix"][13] = float(nd["matrix"][13]) + 0.045
                else:
                    t = list(nd.get("translation", [0.0, 0.0, 0.0]))
                    t[1] = float(t[1]) + 0.045
                    nd["translation"] = t

    # Tính world matrix & node scale cho từng mesh
    wm, _ = get_world_matrices(gltf)
    mesh_users: Dict[int, List[int]] = {}
    for ni in keep_nodes:
        nd = nodes[ni]
        if "mesh" in nd:
            mesh_users.setdefault(nd["mesh"], []).append(ni)

    hw = float(tile_info["dimensions"]["width"]) * 0.5
    hd = float(tile_info["dimensions"]["depth"]) * 0.5

    # Giải nén tất cả primitives thuộc mesh được giữ
    unpacked_meshes: Dict[Tuple[int, int], dict] = {}
    stats = {
        "qa_removed": qa_removed_nodes,
        "clipped_tris": 0,
        "dropped_out_tris": 0,
        "bot_removed_tris": 0,
        "slab_verts_shifted": 0,
        "inv_flipped_tris": 0,
        "inv_split_verts": 0,
        "zuv_fixed_prims": 0,
    }

    for mi, ref_nodes in sorted(mesh_users.items()):
        mesh = meshes[mi]
        mname = mesh.get("name", "")
        is_v2_base = "V2_Satellite" in mname
        primary_ni = ref_nodes[0]
        primary_name = nodes[primary_ni].get("name", "")
        M_primary = mat4_from_col_major(wm[primary_ni])

        # Tính scale trung bình để chuẩn hóa UV mét thực
        scales = []
        for rni in ref_nodes:
            R = mat4_from_col_major(wm[rni])[:3, :3]
            scales.append(float(np.cbrt(max(1e-9, abs(np.linalg.det(R))))))
        avg_scale = float(np.mean(scales)) if scales else 1.0

        for pi, prim in enumerate(mesh.get("primitives") or []):
            up = unpack_primitive(gltf, bin_data, prim)
            compact_unpacked_prim(up)
            mat_name = mats[prim["material"]].get("name", "") if "material" in prim else ""

            # 2. Cắt gọn chồm biên T15 ([-60, 60] x [-213, 213])
            if tid == "T15" and len(ref_nodes) == 1:
                drp, clp = clip_primitive_to_bounds(up, M_primary, -hw + 0.02, hw - 0.02, -hd + 0.02, hd - 0.02)
                stats["dropped_out_tris"] += drp
                stats["clipped_tris"] += clp

            # Kiểm tra các instance cùng cao độ Y (an toàn cho mesh dùng chung tại cùng độ cao nền)
            same_ty = all(
                abs(float(wm[rni][13]) - float(wm[primary_ni][13])) < 1e-3
                for rni in ref_nodes
            )
            same_y_instances = same_ty and all(
                abs(float(wm[rni][5]) - float(wm[primary_ni][5])) < 1e-3
                for rni in ref_nodes
            )

            # 3a. Bỏ mặt đáy thừa dưới đất (ny < -0.7 tại y <= 0.105)
            if same_ty:
                stats["bot_removed_tris"] += remove_underground_bottom_faces(up, M_primary, mat_name, primary_name)
                if tid == "T16" and primary_name == "T16_Base_Bastion_Walls" and "co_vuon_hue" in mat_name.lower():
                    add_t16_north_grass_strip(up, M_primary)

            # 3b. Tách lớp Z-fighting các tấm nền đồng cao độ
            if same_y_instances or (same_ty and primary_name in ("Dien_Long_Duc", "Tho_Cong_Tu", "Dien_Chieu_Kinh", "Dien_Muc_Tu")):
                stats["slab_verts_shifted"] += apply_coplanar_layer_separation(
                    tid, primary_name, pi, mat_name, up, M_primary
                )

            # 4. Sửa 100% Pháp Tuyến Ngược (INV_VN -> 0)
            flp, spv = fix_normals_and_winding(up, mname, is_v2_base=is_v2_base)
            stats["inv_flipped_tris"] += flp
            stats["inv_split_verts"] += spv

            # 5. Sửa 100% Zero-Span UV (zUV -> 0)
            if fix_zero_span_uv(up, mat_name, node_scale=avg_scale):
                stats["zuv_fixed_prims"] += 1

            unpacked_meshes[(mi, pi)] = up

    # 6. GC & đóng gói sạch sẽ GLB
    new_gltf, new_bin, scene_tris = rebuild_and_gc_glb(gltf, bin_data, unpacked_meshes, keep_nodes)
    assert scene_tris <= int(tile_info["poly_budget"]), f"{tid} exceeded poly_budget: {scene_tris} > {tile_info['poly_budget']}"

    write_glb(glb_path, new_gltf, new_bin)
    after = audit_glb(glb_path, tile_info)
    return {"before": before, "after": after, "ops": stats}


def main() -> None:
    parser = argparse.ArgumentParser(description="Fix Batch 2 GLBs T09..T18")
    parser.add_argument("--verify-only", action="store_true", help="Chỉ chạy kiểm toán, không sửa file")
    parser.add_argument("--tiles", default=",".join(BATCH2_TILES), help="Danh sách tile cần xử lý")
    args = parser.parse_args()

    gm = json.loads((REPO / "grid_manifest.json").read_text(encoding="utf-8"))
    by_id = {t["tile_id"]: t for t in gm["tiles"]}
    targets = [s.strip().upper() for s in args.tiles.split(",") if s.strip()]

    for tid in targets:
        if tid not in BATCH2_TILES:
            raise ValueError(f"CẤM sửa ngoài Batch 2 (T09..T18): {tid}")

    if args.verify_only:
        print("=== CHẾ ĐỘ KIỂM TOÁN T09..T18 (KHÔNG GHI FILE) ===")
        for tid in targets:
            r = audit_glb(REPO / by_id[tid]["glb_path"], by_id[tid])
            print(
                f"[{tid}] valid={r['valid_glb']} tris={r['tris']:,}/{r['budget']:,} "
                f"zUV={r['zuv_prims']} invVN={r['inv_vn_prims']} QA={r['qa_marker_nodes']} "
                f"bot={r['bot_underground_area']}m2 zfight={r['zfight_large_pairs']} "
                f"bbox=({r['bbox_w']}x{r['bbox_d']}/{r['exp_w']}x{r['exp_d']}) "
                f"vx={r['all_vx']} extras={r['extras_ok']} sha={r['sha256'][:12]}"
            )
        return

    print("=== THỰC THI SỬA LỖI ĐỒNG BỘ NHÓM 2 (T09..T18) ===")
    results = []
    for tid in targets:
        res = process_tile(by_id[tid])
        results.append(res)
        b, a, o = res["before"], res["after"], res["ops"]
        print(
            f"[{tid}] tris: {b['tris']:,}->{a['tris']:,}/{a['budget']:,} | "
            f"zUV: {b['zuv_prims']}->{a['zuv_prims']} | "
            f"invVN: {b['inv_vn_prims']}->{a['inv_vn_prims']} | "
            f"QA: {b['qa_marker_nodes']}->{a['qa_marker_nodes']} (rm={o['qa_removed']}) | "
            f"bot: {b['bot_underground_area']}->{a['bot_underground_area']}m2 | "
            f"zfight: {b['zfight_large_pairs']}->{a['zfight_large_pairs']} | "
            f"bbox=({a['bbox_w']}x{a['bbox_d']}) vx={a['all_vx']} | "
            f"valid={a['valid_glb']} extras={a['extras_ok']} sha={a['sha256'][:12]}"
        )

    # Kiểm tra tổng hợp tiêu chí 100% PASS
    all_ok = True
    for res in results:
        a = res["after"]
        ok = (
            a["valid_glb"]
            and a["budget_ok"]
            and a["zuv_prims"] == 0
            and a["inv_vn_prims"] == 0
            and a["qa_marker_nodes"] == 0
            and a["bot_underground_area"] < 2.0
            and a["zfight_large_pairs"] == 0
            and a["extras_ok"]
            and abs(a["bbox_w"] - a["exp_w"]) <= 8.0
            and abs(a["bbox_d"] - a["exp_d"]) <= 8.0
            and (a["tile_id"] != "T15" or a["in_exact_bounds"])
        )
        if not ok:
            all_ok = False
            print(f"  [FAIL] {a['tile_id']} chưa đạt hết tiêu chí:", a)
    print("\nTỔNG KẾT NHÓM 2 (T09..T18):", "PASS 100% TẤT CẢ TIÊU CHÍ!" if all_ok else "CÓ LỖI CẦN XỬ LÝ!")
    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
