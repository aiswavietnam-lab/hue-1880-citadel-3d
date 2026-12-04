#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BỘ CHẠY NÂNG CẤP KIẾN TRÚC 3D THEO CHU KỲ (MŨI A — HUẾ 1880 GLB)
Hỗ trợ chạy theo chu kỳ:
  python -X utf8 scripts/hue_batch_cycles.py --cycle 1   # T29 & T30 (v31 L6)
  python -X utf8 scripts/hue_batch_cycles.py --cycle 2   # T28 & T01 (v31 L7)
"""

import argparse
import json
import math
import pathlib
import struct
import sys

import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from hue_procedural_sculpt_upgrader import (  # noqa: E402
    GlbSceneAppender,
    SculptMesh,
    build_ben_ngu_pavilion_pier_proto,
    build_escort_mandarin_boat_proto,
    build_guard_watchtower_pavilion_proto,
    build_imperial_bronze_cannon_cart_proto,
    build_imperial_dragon_boat_proto,
    build_lotus_cluster_proto,
    build_nam_giao_screen_gate_proto,
    build_ngu_binh_hex_pavilion_proto,
    build_ngu_binh_pine_grove_proto,
    build_trung_thiem_interior_throne_set_proto,
)
from refit_glbs_to_v2 import get_world_matrices, xpt  # noqa: E402


def build_ground_sampler(appender: GlbSceneAppender, terrain_mat_tokens=("co_doi", "co_xanh")):
    """Trích xuất lưới mặt đất để nội suy chính xác cao độ Z(X_plan, Y_plan)."""
    gltf = appender.gltf
    bin_data = appender.bin_data
    wm, _ = get_world_matrices(gltf)
    accs = gltf.get("accessors") or []
    bvs = gltf.get("bufferViews") or []
    nodes = gltf.get("nodes") or []
    meshes = gltf.get("meshes") or []
    mats = gltf.get("materials") or []
    roots = (gltf.get("scenes") or [{}])[gltf.get("scene", 0)].get("nodes") or []

    reach, stk = set(), list(roots)
    while stk:
        i = stk.pop()
        if i in reach or not (0 <= i < len(nodes)):
            continue
        reach.add(i)
        stk.extend(nodes[i].get("children") or [])

    tris_xy, tris_z = [], []

    def read_vec3(acc_idx):
        acc = accs[acc_idx]
        bv = bvs[acc["bufferView"]]
        stride = bv.get("byteStride") or 12
        base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        out = np.empty((acc["count"], 3), dtype=np.float64)
        for k in range(acc["count"]):
            out[k] = struct.unpack_from("<fff", bin_data, base + k * stride)
        return out

    def read_idx(acc_idx):
        acc = accs[acc_idx]
        bv = bvs[acc["bufferView"]]
        fmt_map = {5121: ("B", 1), 5123: ("H", 2), 5125: ("I", 4)}
        fc, bs = fmt_map[acc["componentType"]]
        stride = bv.get("byteStride") or bs
        base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        return [struct.unpack_from("<" + fc, bin_data, base + k * stride)[0] for k in range(acc["count"])]

    for ni in reach:
        n = nodes[ni]
        if "mesh" not in n:
            continue
        M = wm[ni]
        for prim in meshes[n["mesh"]].get("primitives") or []:
            mname = (mats[prim["material"]].get("name", "") if "material" in prim else "").lower()
            if not any(tok in mname for tok in terrain_mat_tokens):
                continue
            pos = read_vec3(prim["attributes"]["POSITION"])
            idxs = read_idx(prim["indices"]) if "indices" in prim else list(range(len(pos)))
            wpos = np.empty_like(pos)
            for k in range(len(pos)):
                gx, gy, gz = xpt(M, tuple(pos[k]))
                wpos[k] = (gx + appender.cx, appender.cy - gz, gy + appender.ez)
            for t_i in range(0, len(idxs) - 2, 3):
                p0, p1, p2 = wpos[idxs[t_i]], wpos[idxs[t_i + 1]], wpos[idxs[t_i + 2]]
                nvec = np.cross(p1 - p0, p2 - p0)
                if abs(nvec[2]) < 1e-4:
                    continue
                tris_xy.append((p0[:2], p1[:2], p2[:2]))
                tris_z.append((p0[2], p1[2], p2[2]))

    def sample_z(xq: float, yq: float, default_z: float = 0.35) -> float:
        best = None
        for (a, b, c), (za, zb, zc) in zip(tris_xy, tris_z):
            if xq < min(a[0], b[0], c[0]) - 0.1 or xq > max(a[0], b[0], c[0]) + 0.1:
                continue
            if yq < min(a[1], b[1], c[1]) - 0.1 or yq > max(a[1], b[1], c[1]) + 0.1:
                continue
            v0, v1, v2 = c - a, b - a, np.array([xq, yq]) - a
            det = v0[0] * v1[1] - v1[0] * v0[1]
            if abs(det) < 1e-8:
                continue
            u = (v2[0] * v1[1] - v1[0] * v2[1]) / det
            v = (v0[0] * v2[1] - v2[0] * v0[1]) / det
            if u >= -0.01 and v >= -0.01 and u + v <= 1.01:
                zh = za + u * (zc - za) + v * (zb - za)
                if best is None or zh > best:
                    best = zh
        return float(best) if best is not None else default_z

    return sample_z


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


# =====================================================================
# CHU KỲ 1: T29 (SÔNG HƯƠNG) & T30 (BỜ NAM - NÚI NGỰ BÌNH)
# =====================================================================

def upgrade_t29(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T29] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")

    # Xóa primitive mặt nước phụ trùng cao độ trong T29_River_Pier_And_Flagship để diệt sạch Z-fighting
    mats = app.gltf.get("materials") or []
    for n in app.gltf.get("nodes") or []:
        if n.get("name") == "T29_River_Pier_And_Flagship" and "mesh" in n:
            mesh_obj = app.gltf["meshes"][n["mesh"]]
            kept = []
            removed = 0
            for pr in mesh_obj.get("primitives") or []:
                mname = mats[pr["material"]].get("name", "") if "material" in pr else ""
                if mname == "nuoc_song_huong":
                    removed += 1
                else:
                    kept.append(pr)
            if kept and removed:
                mesh_obj["primitives"] = kept
                print(f"  Removed {removed} duplicate water primitive(s) from T29_River_Pier_And_Flagship (Z-fighting fix)")
    app.base_tris = app._count_reachable_tris()

    target_tris = int(app.poly_budget * 0.945)
    idx_pier, tris_pier = app.register_prototype(build_ben_ngu_pavilion_pier_proto())
    idx_dragon, tris_dragon = app.register_prototype(build_imperial_dragon_boat_proto())
    idx_escort, tris_escort = app.register_prototype(build_escort_mandarin_boat_proto())
    idx_lotus, tris_lotus = app.register_prototype(build_lotus_cluster_proto())

    z_water = -2.50
    for i, (xp, yp, yaw) in enumerate([(-68.0, -583.0, 0.0), (68.0, -583.0, 0.0)]):
        app.place_instance(f"V31_CauTauBenNgu_{i}", idx_pier, tris_pier, xp, yp, z_water, yaw_deg=yaw)

    for i, (xp, yp, yaw) in enumerate([
        (-105.0, -708.0, 8.0), (105.0, -708.0, 172.0),
        (-215.0, -768.0, -6.0), (215.0, -768.0, 186.0),
        (-345.0, -730.0, 12.0), (345.0, -730.0, 168.0),
    ]):
        if app.total_tris + tris_dragon > target_tris:
            break
        app.place_instance(f"V31_ThuyenRongNgu_{i}", idx_dragon, tris_dragon, xp, yp, z_water, yaw_deg=yaw)

    escort_spots = [
        (xs, ys, 15.0 if xs < 0 else 165.0)
        for xs in (-460.0, -300.0, -155.0, -78.0, 78.0, 155.0, 300.0, 460.0)
        for ys in (-655.0, -745.0, -835.0)
    ]
    for i, (xp, yp, yaw) in enumerate(escort_spots):
        if app.total_tris + tris_escort > target_tris:
            break
        app.place_instance(f"V31_ThuyenHoTong_{i}", idx_escort, tris_escort, xp, yp, z_water, yaw_deg=yaw)

    rng = np.random.default_rng(2931)
    k_lotus = 0
    while app.total_tris + tris_lotus <= target_tris and k_lotus < 260:
        band_north = (k_lotus % 2 == 0)
        xp = float(rng.uniform(-680.0, 680.0))
        if abs(xp) < 36.0 and band_north:
            xp += 48.0 if xp >= 0 else -48.0
        yp = float(rng.uniform(-608.0, -586.0) if band_north else rng.uniform(-936.0, -912.0))
        sc = float(rng.uniform(0.85, 1.30))
        if not app.place_instance(f"V31_CumSenSongHuong_{k_lotus}", idx_lotus, tris_lotus, xp, yp, z_water, yaw_deg=float(rng.uniform(0.0, 360.0)), scale_xyz=(sc, sc, sc)):
            break
        k_lotus += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L6_PHOTOREAL_AO_WEATHERED",
        interior_ready=False,
        note=f"v31 Chu kỳ 1: Xóa Z-fighting Sông Hương, Đội Thuyền Rồng Ngự Dụng, 2 Cầu tàu Bến Ngự đá Thanh, {k_lotus} cụm sen",
    )
    print(f"[T29] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t30(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T30] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    target_tris = int(app.poly_budget * 0.945)

    sample_z = build_ground_sampler(app, ("co_doi", "co_xanh", "terrain"))
    idx_gate, tris_gate = app.register_prototype(build_nam_giao_screen_gate_proto())
    idx_pav, tris_pav = app.register_prototype(build_ngu_binh_hex_pavilion_proto())
    idx_pine, tris_pine = app.register_prototype(build_ngu_binh_pine_grove_proto())

    for i, (xp, yp, yaw) in enumerate([(-75.0, -1022.0, 0.0), (75.0, -1022.0, 0.0)]):
        zg = sample_z(xp, yp, 0.35)
        app.place_instance(f"V31_NghiMonBinhPhong_{i}", idx_gate, tris_gate, xp, yp, zg - 0.08, yaw_deg=yaw)

    for i, (xp, yp) in enumerate([(-135.0, -1158.0), (135.0, -1158.0), (-360.0, -1175.0), (360.0, -1175.0)]):
        zg = sample_z(xp, yp, 6.0)
        app.place_instance(f"V31_VongCanhDinh_{i}", idx_pav, tris_pav, xp, yp, zg - 0.12, yaw_deg=30.0 * i)

    rng = np.random.default_rng(3031)
    k_pine, attempts = 0, 0
    while app.total_tris + tris_pine <= target_tris and attempts < 500:
        attempts += 1
        xp = float(rng.uniform(-540.0, 540.0))
        yp = float(rng.uniform(-1238.0, -1072.0))
        if abs(xp) < 26.0:
            continue
        zg = sample_z(xp, yp, 1.5)
        sc = float(rng.uniform(0.85, 1.32))
        if app.place_instance(f"V31_RungThongNguBinh_{k_pine}", idx_pine, tris_pine, xp, yp, zg - 0.15, yaw_deg=float(rng.uniform(0.0, 360.0)), scale_xyz=(sc, sc, sc)):
            k_pine += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L6_PHOTOREAL_AO_WEATHERED",
        interior_ready=False,
        note=f"v31 Chu kỳ 1: Nghi môn bình phong cuốn thư, 4 Vọng Cảnh Đình lục giác & {k_pine} cụm Thông Ngự Bình",
    )
    print(f"[T30] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


# =====================================================================
# CHU KỲ 2: T28 (PHU VĂN LÂU - NGHÊNH LƯƠNG ĐÌNH) & T01 (KỲ ĐÀI)
# =====================================================================

def upgrade_t28(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T28] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    # Hạ nhẹ đế mở rộng T28_V2_Satellite_Seamless_Base xuống -0.35m để không cọ Z-fighting với Landscape_Moat
    for n in app.gltf.get("nodes") or []:
        if n.get("name") == "T28_V2_Satellite_Seamless_Base":
            tr = n.get("translation", [0.0, 0.0, 0.0])
            n["translation"] = [tr[0], tr[1] - 0.35, tr[2]]
            print("  Offset T28_V2_Satellite_Seamless_Base Y by -0.35m (Z-fighting fix)")

    target_tris = int(app.poly_budget * 0.992)
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiCungDinh_T28"))

    # Nội thất Phu Văn Lâu (X=0, Y=-443.4, Z=2.40) và Nghênh Lương Đình (X=0, Y=-542, Z=0.08)
    # Chú ý xoay & đặt lùi về phía Bắc lòng nhà để chừa thông thủy lối đi giữa rộng >= 1.8m
    app.place_instance("INT_NoiThat_PhuVanLau_ChinhDien", idx_int, tris_int, 0.0, -442.2, 2.40, yaw_deg=0.0, scale_xyz=(0.75, 0.75, 0.78))
    app.place_instance("INT_NoiThat_NghenhLuongDinh_SapNgu", idx_int, tris_int, 0.0, -539.5, 0.12, yaw_deg=0.0, scale_xyz=(0.72, 0.72, 0.75))

    # Hàng cây đại cổ thụ dọc hai bên đường dạo Phu Văn Lâu -> Nghênh Lương Đình
    for i, (xp, yp) in enumerate([
        (-28.0, -432.0), (28.0, -432.0), (-28.0, -468.0), (28.0, -468.0),
        (-28.0, -510.0), (28.0, -510.0), (-48.0, -445.0), (48.0, -445.0),
    ]):
        if app.total_tris + tris_tree > target_tris:
            break
        app.place_instance(f"V31_CayDaiPhuVanLau_{i}", idx_tree, tris_tree, xp, yp, 0.08, yaw_deg=45.0 * i)

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v31 Chu kỳ 2: Fix Z-fighting đế, Nội thất INT_NoiThat Phu Văn Lâu & Nghênh Lương Đình, hàng cây đại cổ thụ",
    )
    print(f"[T28] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def build_stone_balustrade_lantern_proto() -> SculptMesh:
    """Đoạn lan can đá Thanh chạm con tiện gốm men lam + Trụ búp sen + Đèn lồng cung đình (4m)."""
    m = SculptMesh("Proto_LanCanDaThanhDenLong_1880")
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.0, 0.36, 4.0, 0.22, ao_bot=0.66, ao_top=0.92)
    m.add_box("Mat_da_thanh", 0.0, 0.0, 0.88, 0.32, 4.0, 0.14, ao_bot=0.76, ao_top=0.96)
    for k in range(7):
        yk = -1.5 + k * 0.5
        m.add_lathe_z("Mat_phap_lam_hue", 0.0, yk, [(0.08, 0.22), (0.11, 0.55), (0.08, 0.88)], segs=10, ao_bot=0.76, ao_top=0.94)
    for sy in (-2.0, 2.0):
        m.add_lathe_z("Mat_da_thanh", 0.0, sy, [(0.24, 0.0), (0.20, 1.18), (0.25, 1.28), (0.08, 1.56)], segs=12, ao_bot=0.70, ao_top=0.96)
    m.add_lathe_z("LanternEmissive", 0.0, 0.0, [(0.04, 1.05), (0.17, 1.32), (0.17, 1.60), (0.04, 1.80)], segs=10, ao_bot=0.96, ao_top=1.0)
    return m


def upgrade_t01(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T01] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    target_tris = int(app.poly_budget * 0.945)

    idx_cannon, tris_cannon = app.register_prototype(build_imperial_bronze_cannon_cart_proto())
    idx_watch, tris_watch = app.register_prototype(build_guard_watchtower_pavilion_proto())
    idx_bal, tris_bal = app.register_prototype(build_stone_balustrade_lantern_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayPhuongDaiKyDai_T01"))
    idx_pine, tris_pine = app.register_prototype(build_ngu_binh_pine_grove_proto())

    # 1. 8 khẩu Đại bác phòng thủ + tháp đạn gang trên mặt đài tầng 3 Kỳ Đài (Z=17.50m)
    cannon_spots = [
        (-12.5, -335.5, 0.0), (-4.5, -335.5, 0.0), (4.5, -335.5, 0.0), (12.5, -335.5, 0.0),
        (-14.5, -326.0, 90.0), (14.5, -326.0, -90.0), (-11.0, -317.0, 180.0), (11.0, -317.0, 180.0),
    ]
    for i, (xp, yp, yaw) in enumerate(cannon_spots):
        if app.total_tris + tris_cannon > target_tris:
            break
        app.place_instance(f"V31_DaiBacTang3KyDai_{i}", idx_cannon, tris_cannon, xp, yp, 17.50, yaw_deg=yaw)

    # 2. 2 Vọng lâu canh gác mái Thanh lưu ly đặt vững trên sân gạch trước Tả/Hữu Pháo Xưởng (Z=0.05m)
    for i, (xp, yp) in enumerate([(-43.0, -262.0), (43.0, -262.0)]):
        if app.total_tris + tris_watch <= target_tris:
            app.place_instance(f"V31_VongLauPhaoXuong_{i}", idx_watch, tris_watch, xp, yp, 0.05, yaw_deg=0.0)

    # 3. Hai dãy Lan can đá Thanh & đèn lồng dọc Đại lộ Thần Đạo dẫn vào Ngọ Môn (X=±15.5, Y=-272..-180)
    k_bal = 0
    for yp in range(-272, -180, 4):
        for sx in (-15.5, 15.5):
            if app.total_tris + tris_bal <= target_tris:
                app.place_instance(f"V31_LanCanThanDao_{k_bal}", idx_bal, tris_bal, sx, float(yp), 0.05, yaw_deg=0.0)
                k_bal += 1

    # 4. Cây cổ thụ phượng vĩ & cụm thông Huế bố trí sạch trên thảm cỏ/sân Đông-Tây (tránh tường thành & dốc Kỳ Đài)
    rng = np.random.default_rng(1031)
    k_tree = 0
    for yp in (-254.0, -236.0, -218.0, -200.0, -184.0):
        for xp in (-88.0, -72.0, -56.0, -40.0, -26.0, 26.0, 40.0, 56.0, 72.0, 88.0):
            if app.total_tris + tris_pine <= target_tris and k_tree % 3 == 0:
                app.place_instance(f"V31_CumThongQuangTruong_{k_tree}", idx_pine, tris_pine, xp, yp, 0.05, yaw_deg=float(rng.uniform(0, 360)), scale_xyz=(0.82, 0.82, 0.85))
            elif app.total_tris + tris_tree <= target_tris:
                app.place_instance(f"V31_CayCoThuQuangTruong_{k_tree}", idx_tree, tris_tree, xp, yp, 0.05, yaw_deg=float(rng.uniform(0, 360)))
            k_tree += 1
    # Bổ sung dãy lan can viền quanh sân Quảng trường Bắc để lấp đầy ngân sách lên ~92%..95%
    for xp in range(-92, 92, 4):
        if abs(xp) < 18:
            continue
        for yp in (-181.0, -258.0):
            if app.total_tris + tris_bal <= target_tris:
                app.place_instance(f"V31_LanCanVienQuangTruong_{k_bal}", idx_bal, tris_bal, float(xp), yp, 0.05, yaw_deg=90.0)
                k_bal += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v31 Chu kỳ 2: 8 Đại bác phòng thủ tầng 3 Kỳ Đài, 2 Vọng lâu Thanh lưu ly & Rừng cây cổ thụ Quảng trường",
    )
    print(f"[T01] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


CYCLES = {
    1: [("T29", upgrade_t29), ("T30", upgrade_t30)],
    2: [("T28", upgrade_t28), ("T01", upgrade_t01)],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycle", type=int, required=True)
    args = parser.parse_args()
    jobs = CYCLES.get(args.cycle)
    if not jobs:
        raise SystemExit(f"Unsupported cycle: {args.cycle}")

    gm_path = REPO / "grid_manifest.json"
    sync_path = REPO / "SYNC_HUB_STATUS.json"
    gm = json.loads(gm_path.read_text(encoding="utf-8"))
    sync = json.loads(sync_path.read_text(encoding="utf-8"))
    by_id = {t["tile_id"]: t for t in gm["tiles"]}

    for tid, fn in jobs:
        res = fn(by_id[tid])
        tile = by_id[tid]
        tile["version"] = res["version"]
        tile["detail_stage"] = res["detail_stage"]
        tile["sha256"] = res["sha256"]
        tile["scene_triangle_count"] = res["triangle_count"]
        tile["interior_ready"] = res["interior_ready"]
        tile.setdefault("audit", {})["triangle_count"] = res["triangle_count"]
        tile["orchestrator_note"] = f"[v2_satellite_1to1 · v{res['version']}] {res['note']}"
        sync.setdefault("tile_versions", {})[tid] = {
            "version": res["version"],
            "sha256_12": res["sha256"][:12],
        }

    gm_path.write_text(json.dumps(gm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sync_path.write_text(json.dumps(sync, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Completed Cycle {args.cycle} manifest update!")


if __name__ == "__main__":
    main()
