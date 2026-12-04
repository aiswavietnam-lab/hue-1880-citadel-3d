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
    build_bonsai_pot_proto,
    build_escort_mandarin_boat_proto,
    build_guard_watchtower_pavilion_proto,
    build_imperial_arch_pai_lou_proto,
    build_imperial_bronze_cannon_cart_proto,
    build_imperial_bronze_cauldron_proto,
    build_imperial_dragon_boat_proto,
    build_kham_sanh_screen_proto,
    build_lotus_cluster_proto,
    build_nam_giao_screen_gate_proto,
    build_ngu_binh_hex_pavilion_proto,
    build_ngu_binh_pine_grove_proto,
    build_p02_stone_lantern_pillar,
    build_p05_flamboyant_tree,
    build_p09_cuu_dinh,
    build_p10_imperial_banner_stand,
    build_p11_mandarin_rank_stele,
    build_rockery_tam_son_proto,
    build_royal_tree_proto,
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


def lower_seamless_base(app: GlbSceneAppender, tid: str, dy: float = -0.32) -> None:
    """Hạ node đế ghép vệ tinh V2 xuống để triệt tiêu Z-fighting với sân/hồ hiện hữu."""
    target_name = f"{tid}_V2_Satellite_Seamless_Base"
    for n in app.gltf.get("nodes") or []:
        if n.get("name") == target_name:
            tr = n.get("translation", [0.0, 0.0, 0.0])
            if tr[1] > dy * 0.5:
                n["translation"] = [tr[0], tr[1] + dy, tr[2]]
                print(f"  Offset {target_name} Y by {dy:.2f}m (Z-fighting fix)")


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


# =====================================================================
# CHU KỲ 4: T03 (HỒ THÁI DỊCH - CẦU TRUNG ĐẠO), T13 (CHƯƠNG ĐỨC), T15 (DUYỆT THỊ ĐƯỜNG)
# =====================================================================

def upgrade_t03(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T03] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T03", dy=-0.35)
    target_tris = int(app.poly_budget * 0.945)

    sample_land = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh"))
    idx_gate, tris_gate = app.register_prototype(build_imperial_arch_pai_lou_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_lotus, tris_lotus = app.register_prototype(build_lotus_cluster_proto())
    idx_bal, tris_bal = app.register_prototype(build_stone_balustrade_lantern_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiThaiDich_T03"))

    # 1. Bài phường đồng pháp lam đầu Bắc Cầu Trung Đạo (trụ ở ±4.4m, chừa thông thủy giữa >= 8m cho lối đi bộ X=0)
    z_bridge = sample_land(0.0, -72.0, 1.50)
    app.place_instance("V31_BaiPhuongBacCauTrungDao", idx_gate, tris_gate, 0.0, -72.5, z_bridge - 0.04, yaw_deg=0.0)

    # 2. 4 Vạc đồng / Lư hương cung đình P08 hai bên sân Đại Triều Nghi Nam
    for i, (xp, yp) in enumerate([(-22.0, -56.0), (22.0, -56.0), (-22.0, -42.0), (22.0, -42.0)]):
        zg = sample_land(xp, yp, 1.48)
        app.place_instance(f"V31_VacDongSanDaiTrieu_{i}", idx_caul, tris_caul, xp, yp, zg, yaw_deg=45.0 * i)

    # 3. 8 Chậu bonsai sứ men lam P13 dọc hai rìa lối Thần Đạo (|X|=10.5m, cách xa trục đi bộ X=0)
    k_bon = 0
    for yp in (-67.0, -58.0, -49.0, -39.0):
        for sx in (-10.5, 10.5):
            if app.total_tris + tris_bon <= target_tris:
                zg = sample_land(sx, yp, 1.50)
                app.place_instance(f"V31_ChauBonsaiThanDao_{k_bon}", idx_bon, tris_bon, sx, yp, zg, yaw_deg=15.0 * k_bon)
                k_bon += 1

    # 4. Cây đại cổ thụ trên thảm cỏ Đông-Tây Hồ Thái Dịch & góc sân Đại Triều Nghi
    for i, (xp, yp) in enumerate([
        (-62.5, -104.0), (-62.5, -86.0), (62.5, -104.0), (62.5, -86.0),
        (-52.0, -38.0), (52.0, -38.0), (-44.0, -64.0), (44.0, -64.0),
    ]):
        if app.total_tris + tris_tree <= target_tris:
            zg = sample_land(xp, yp, 0.15 if abs(xp) > 58 else 1.48)
            app.place_instance(f"V31_CayDaiHoThaiDich_{i}", idx_tree, tris_tree, xp, yp, zg, yaw_deg=35.0 * i)

    # 5. Lan can đá Thanh đèn lồng viền bờ Bắc Hồ Thái Dịch (|X| >= 11m)
    k_bal = 0
    for xp in range(-50, 52, 4):
        if abs(xp) < 12:
            continue
        if app.total_tris + tris_bal <= target_tris:
            zg = sample_land(float(xp), -71.5, 1.48)
            app.place_instance(f"V31_LanCanBoHoThaiDich_{k_bal}", idx_bal, tris_bal, float(xp), -71.5, zg, yaw_deg=90.0)
            k_bal += 1

    # 6. Cụm hoa sen & lá sen nổi trên mặt Hồ Thái Dịch (Z=0.02m, |X| in [10, 52], Y in [-110, -76])
    rng = np.random.default_rng(30031)
    k_lotus = 0
    while app.total_tris + tris_lotus <= target_tris and k_lotus < 140:
        side = -1.0 if (k_lotus % 2 == 0) else 1.0
        xp = side * float(rng.uniform(11.0, 51.0))
        yp = float(rng.uniform(-109.0, -76.5))
        sc = float(rng.uniform(0.85, 1.25))
        if not app.place_instance(f"V31_CumSenThaiDich_{k_lotus}", idx_lotus, tris_lotus, xp, yp, 0.02, yaw_deg=float(rng.uniform(0, 360)), scale_xyz=(sc, sc, sc)):
            break
        k_lotus += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 4: Bài phường đồng Cầu Trung Đạo, 4 vạc đồng P08, bonsai sứ men lam P13, lan can bờ hồ & {k_lotus} cụm sen Hồ Thái Dịch",
    )
    print(f"[T03] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t13(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T13] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T13", dy=-0.32)
    target_tris = int(app.poly_budget * 0.945)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "gach_vo_co"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_bal, tris_bal = app.register_prototype(build_stone_balustrade_lantern_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiChuongDuc_T13"))
    idx_pine, tris_pine = app.register_prototype(build_ngu_binh_pine_grove_proto())

    # 1. Nội thất Vọng lâu tầng 2 Cửa Chương Đức
    app.place_instance("INT_NoiThat_CuaChuongDuc_VongLau", idx_int, tris_int, -324.2, 33.0, 5.57, yaw_deg=90.0, scale_xyz=(0.68, 0.68, 0.70))

    # 2. Bình phong khảm sành sứ P14 & Vạc đồng P08 dọc sân Trường Lang Tây
    for i, (xp, yp) in enumerate([(-311.5, 22.0), (-311.5, 44.0), (-308.0, 120.0), (-308.0, 260.0)]):
        zg = sample_z(xp, yp, 0.35)
        if zg < 1.2:
            app.place_instance(f"V31_BinhPhongTruongLangTay_{i}", idx_scr, tris_scr, xp, yp, zg, yaw_deg=90.0)
    for i, (xp, yp) in enumerate([(-310.0, 10.0), (-310.0, 56.0), (-306.0, 165.0), (-306.0, 320.0)]):
        zg = sample_z(xp, yp, 0.35)
        if zg < 1.2:
            app.place_instance(f"V31_VacDongTruongLangTay_{i}", idx_caul, tris_caul, xp, yp, zg, yaw_deg=45.0 * i)

    # 3. Chậu bonsai sứ men lam dọc dãy Trường Lang Tây
    k_bon = 0
    for yp in range(-140, 420, 28):
        xp = -307.5
        zg = sample_z(xp, float(yp), 0.35)
        if zg < 1.1 and app.total_tris + tris_bon <= target_tris:
            app.place_instance(f"V31_BonsaiTruongLangTay_{k_bon}", idx_bon, tris_bon, xp, float(yp), zg, yaw_deg=90.0)
            k_bon += 1

    # 4. Cây đại cổ thụ & cụm Thông hai bên hành lang Tây Hoàng Thành
    rng = np.random.default_rng(1331)
    k_tree, k_pine = 0, 0
    for yp in range(-160, 440, 22):
        for xp in (-342.0, -304.0):
            zg = sample_z(xp, float(yp), 0.15)
            if zg > 1.2:
                continue
            if (k_tree + k_pine) % 3 == 0 and app.total_tris + tris_pine <= target_tris:
                app.place_instance(f"V31_CumThongTayHoangThanh_{k_pine}", idx_pine, tris_pine, xp, float(yp), zg, yaw_deg=float(rng.uniform(0, 360)), scale_xyz=(0.76, 0.76, 0.80))
                k_pine += 1
            elif app.total_tris + tris_tree <= target_tris:
                app.place_instance(f"V31_CayDaiTayHoangThanh_{k_tree}", idx_tree, tris_tree, xp, float(yp), zg, yaw_deg=float(rng.uniform(0, 360)))
                k_tree += 1

    # 5. Dãy lan can đá Thanh đèn lồng ven đường dạo Tây Hoàng Thành (-338, Y)
    k_bal = 0
    for yp in range(-150, 430, 6):
        if 15 <= yp <= 52:
            continue
        if app.total_tris + tris_bal <= target_tris:
            zg = sample_z(-338.0, float(yp), 0.0)
            app.place_instance(f"V31_LanCanTayHoangThanh_{k_bal}", idx_bal, tris_bal, -338.0, float(yp), max(zg, 0.0), yaw_deg=0.0)
            k_bal += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 4: Nội thất Vọng Lâu Chương Đức, bình phong P14, bonsai P13, {k_tree+k_pine} cây đại/thông & {k_bal} nhịp lan can đèn lồng Tây Hoàng Thành",
    )
    print(f"[T13] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t15(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T15] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T15", dy=-0.32)
    target_tris = int(app.poly_budget * 0.945)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_vuon", "co_xanh"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_rock, tris_rock = app.register_prototype(build_rockery_tam_son_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_lotus, tris_lotus = app.register_prototype(build_lotus_cluster_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiCoHa_T15"))
    idx_pine, tris_pine = app.register_prototype(build_ngu_binh_pine_grove_proto())

    # 1. Nội thất Ngự Tọa khán đài Duyệt Thị Đường (X=128, Y=134.5, Z=0.92)
    app.place_instance("INT_NoiThat_DuyetThiDuong_KhanDai", idx_int, tris_int, 128.0, 134.5, 0.92, yaw_deg=180.0, scale_xyz=(0.68, 0.68, 0.72))

    # 2. Non bộ Tam Sơn & Bình phong khảm sành trong Vườn Cơ Hạ & sân Thái Bình Lâu
    for i, (xp, yp, yaw) in enumerate([(131.0, 232.0, 0.0), (112.0, 278.0, 90.0), (148.0, 278.0, 270.0), (131.0, 345.0, 180.0)]):
        zg = sample_z(xp, yp, 0.16)
        app.place_instance(f"V31_NonBoVuonCoHa_{i}", idx_rock, tris_rock, xp, yp, max(zg, 0.05), yaw_deg=yaw)

    for i, (xp, yp, yaw) in enumerate([(131.0, 220.0, 0.0), (115.0, 165.0, 0.0), (147.0, 165.0, 0.0), (131.0, 395.0, 0.0)]):
        zg = sample_z(xp, yp, 0.20)
        app.place_instance(f"V31_BinhPhongVuonCoHa_{i}", idx_scr, tris_scr, xp, yp, max(zg, 0.05), yaw_deg=yaw)

    # 3. 16 Chậu bonsai sứ men lam quanh sân Thái Bình Lâu & hành lang Duyệt Thị Đường
    k_bon = 0
    for yp in (116.0, 136.0, 174.0, 214.0, 245.0, 310.0):
        for xp in (116.0, 146.0):
            if app.total_tris + tris_bon <= target_tris:
                zg = sample_z(xp, yp, 0.20)
                if zg < 1.2:
                    app.place_instance(f"V31_ChauBonsaiCoHa_{k_bon}", idx_bon, tris_bon, xp, yp, max(zg, 0.05), yaw_deg=25.0 * k_bon)
                    k_bon += 1

    # 4. Cây cổ thụ, cụm Thông & cụm sen trong Vườn Cơ Hạ (Y in [235..445], X in [82..178])
    rng = np.random.default_rng(1531)
    k_tree, k_pine, k_lotus = 0, 0, 0
    for yp in range(236, 448, 22):
        for xp in (86.0, 108.0, 152.0, 174.0):
            zg = sample_z(xp, float(yp), 0.10)
            if (k_tree + k_pine) % 3 == 0 and app.total_tris + tris_pine <= target_tris:
                app.place_instance(f"V31_CumThongVuonCoHa_{k_pine}", idx_pine, tris_pine, xp, float(yp), max(zg, 0.0), yaw_deg=float(rng.uniform(0, 360)), scale_xyz=(0.82, 0.82, 0.85))
                k_pine += 1
            elif app.total_tris + tris_tree <= target_tris:
                app.place_instance(f"V31_CayDaiVuonCoHa_{k_tree}", idx_tree, tris_tree, xp, float(yp), max(zg, 0.0), yaw_deg=float(rng.uniform(0, 360)))
                k_tree += 1
    while app.total_tris + tris_lotus <= target_tris and k_lotus < 50:
        xp = float(rng.uniform(118.0, 144.0))
        yp = float(rng.uniform(252.0, 336.0))
        if not app.place_instance(f"V31_CumSenCoHa_{k_lotus}", idx_lotus, tris_lotus, xp, yp, 0.05, yaw_deg=float(rng.uniform(0, 360))):
            break
        k_lotus += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 4: Nội thất Duyệt Thị Đường, 4 non bộ Tam Sơn, 4 bình phong khảm sành, bonsai P13 & vườn cây Cơ Hạ",
    )
    print(f"[T15] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


# =====================================================================
# CHU KỲ 5: T12 (PHỦ NỘI VỤ), T14 (TRƯỜNG SANH), T06 (CẦN CHÁNH), T01 v32
# =====================================================================

def upgrade_t12(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T12] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T12", dy=-0.35)
    target_tris = int(app.poly_budget * 0.955)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon", "gach_vo_co"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_bal, tris_bal = app.register_prototype(build_stone_balustrade_lantern_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiNoiVu_T12"))

    # 1. Nội thất Vọng lâu Cửa Hiển Nhơn
    app.place_instance("INT_NoiThat_CuaHienNhon_VongLau", idx_int, tris_int, 307.2, 52.0, 5.25, yaw_deg=270.0, scale_xyz=(0.64, 0.64, 0.68))

    # 2. Bình phong khảm sành P14 & Vạc đồng P08 sân Điện Khâm Văn / Bắc Phủ Nội Vụ
    for i, (xp, yp, yaw) in enumerate([(233.5, 62.0, 0.0), (233.5, 96.0, 0.0), (265.0, 265.0, 0.0), (265.0, 355.0, 0.0)]):
        zg = max(sample_z(xp, yp, 0.25), 0.10)
        if zg < 1.1:
            app.place_instance(f"V31_BinhPhongPhuNoiVu_{i}", idx_scr, tris_scr, xp, yp, zg, yaw_deg=yaw)

    for i, (xp, yp) in enumerate([(222.0, 102.0), (245.0, 102.0), (222.0, 68.0), (245.0, 68.0)]):
        zg = max(sample_z(xp, yp, 0.35), 0.15)
        if zg < 1.1:
            app.place_instance(f"V31_VacDongPhuNoiVu_{i}", idx_caul, tris_caul, xp, yp, zg, yaw_deg=45.0 * i)

    # 3. Chậu bonsai sứ men lam P13 & hàng cây đại cổ thụ vườn Bắc Phủ Nội Vụ
    k_bon = 0
    for yp in (62.0, 82.0, 104.0, 168.0, 225.0, 285.0):
        for xp in (212.0, 255.0):
            if app.total_tris + tris_bon <= target_tris:
                zg = max(sample_z(xp, yp, 0.20), 0.05)
                if zg < 1.1:
                    app.place_instance(f"V31_ChauBonsaiNoiVu_{k_bon}", idx_bon, tris_bon, xp, yp, zg, yaw_deg=20.0 * k_bon)
                    k_bon += 1

    rng = np.random.default_rng(1231)
    k_tree = 0
    for yp in range(268, 448, 22):
        for xp in (206.0, 232.0, 260.0, 294.0):
            if app.total_tris + tris_tree <= target_tris:
                zg = max(sample_z(xp, float(yp), 0.10), 0.05)
                app.place_instance(f"V31_CayDaiBacNoiVu_{k_tree}", idx_tree, tris_tree, xp, float(yp), zg, yaw_deg=float(rng.uniform(0, 360)))
                k_tree += 1

    k_bal = 0
    for yp in range(72, 430, 8):
        if app.total_tris + tris_bal <= target_tris:
            zg = max(sample_z(298.0, float(yp), 0.20), 0.05)
            if zg < 1.1:
                app.place_instance(f"V31_LanCanDongNoiVu_{k_bal}", idx_bal, tris_bal, 298.0, float(yp), zg, yaw_deg=0.0)
                k_bal += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 5: Fix Z-fighting nền, Nội thất Cửa Hiển Nhơn, bình phong P14, vạc đồng P08 & {k_tree} cây đại Bắc Phủ Nội Vụ",
    )
    print(f"[T12] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t14(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T14] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T14", dy=-0.35)
    target_tris = int(app.poly_budget * 0.955)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon", "gach_vo_co"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_rock, tris_rock = app.register_prototype(build_rockery_tam_son_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiTruongSanh_T14"))

    # 1. Nội thất Chính điện Cung Trường Sanh (NDD: X=[-232.2, -221.0], Y=[307.3, 329.7], Z=1.24)
    app.place_instance("INT_NoiThat_CungTruongSanh_ChinhDien", idx_int, tris_int, -226.6, 318.5, 1.24, yaw_deg=90.0, scale_xyz=(0.72, 0.72, 0.75))

    # 2. Non bộ Tam Sơn & Bình phong khảm sành khu vườn đào Cung Trường Sanh
    for i, (xp, yp, yaw) in enumerate([(-180.0, 360.0, 0.0), (-150.0, 315.0, 90.0), (-180.0, 415.0, 180.0)]):
        zg = max(sample_z(xp, yp, 0.20), 0.05)
        app.place_instance(f"V31_NonBoTruongSanh_{i}", idx_rock, tris_rock, xp, yp, zg, yaw_deg=yaw)

    for i, (xp, yp, yaw) in enumerate([(-208.0, 318.0, 90.0), (-165.0, 338.0, 0.0), (-248.0, 385.0, 0.0)]):
        zg = max(sample_z(xp, yp, 0.20), 0.05)
        if zg < 1.1:
            app.place_instance(f"V31_BinhPhongTruongSanh_{i}", idx_scr, tris_scr, xp, yp, zg, yaw_deg=yaw)

    k_bon = 0
    for yp in (290.0, 338.0, 375.0, 410.0):
        for xp in (-252.0, -205.0, -145.0):
            if app.total_tris + tris_bon <= target_tris:
                zg = max(sample_z(xp, yp, 0.15), 0.05)
                if zg < 1.1:
                    app.place_instance(f"V31_ChauBonsaiTruongSanh_{k_bon}", idx_bon, tris_bon, xp, yp, zg, yaw_deg=30.0 * k_bon)
                    k_bon += 1

    rng = np.random.default_rng(1431)
    k_tree = 0
    for yp in range(280, 452, 24):
        for xp in (-276.0, -248.0, -198.0, -135.0, -96.0):
            if app.total_tris + tris_tree <= target_tris:
                zg = max(sample_z(xp, float(yp), 0.10), 0.05)
                if zg < 1.1:
                    app.place_instance(f"V31_CayDaiTruongSanh_{k_tree}", idx_tree, tris_tree, xp, float(yp), zg, yaw_deg=float(rng.uniform(0, 360)))
                    k_tree += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 5: Fix Z-fighting nền, Nội thất Chính điện Trường Sanh, 3 non bộ Tam Sơn, bình phong P14 & {k_tree} cây đại vườn ngự",
    )
    print(f"[T14] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t06(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T06] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T06", dy=-0.35)
    target_tris = int(app.poly_budget * 0.978)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiCanChanh_T06"))

    # 1. Nội thất Chính điện Cần Chánh (X=0, Y=132.5, Z=1.15)
    app.place_instance("INT_NoiThat_DienCanChanh_ChinhDien", idx_int, tris_int, 0.0, 132.5, 1.15, yaw_deg=0.0, scale_xyz=(0.78, 0.78, 0.82))

    # 2. Vạc đồng P08 & Bonsai sứ men lam P13 hai bên sân Điện Cần Chánh / Văn Minh / Võ Hiển
    for i, (xp, yp) in enumerate([(-24.0, 114.0), (24.0, 114.0), (-30.0, 144.0), (30.0, 144.0)]):
        if app.total_tris + tris_caul <= target_tris:
            zg = max(sample_z(xp, yp, 0.12), 0.06)
            app.place_instance(f"V31_VacDongCanChanh_{i}", idx_caul, tris_caul, xp, yp, zg, yaw_deg=45.0 * i)

    k_bon = 0
    for xp, yp in [(-31.0, 122.0), (31.0, 122.0), (-31.0, 134.0), (31.0, 134.0), (-12.0, 108.0), (12.0, 108.0), (-45.0, 112.0), (45.0, 112.0)]:
        if app.total_tris + tris_bon <= target_tris:
            zg = max(sample_z(xp, yp, 0.12), 0.06)
            app.place_instance(f"V31_ChauBonsaiCanChanh_{k_bon}", idx_bon, tris_bon, xp, yp, zg, yaw_deg=20.0 * k_bon)
            k_bon += 1

    for i, (xp, yp) in enumerate([(-62.0, 114.0), (62.0, 114.0), (-62.0, 148.0), (62.0, 148.0), (-32.0, 152.0), (32.0, 152.0)]):
        if app.total_tris + tris_tree <= target_tris:
            zg = max(sample_z(xp, yp, 0.10), 0.06)
            app.place_instance(f"V31_CayDaiCanChanh_{i}", idx_tree, tris_tree, xp, yp, zg, yaw_deg=60.0 * i)

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note=f"v31 Chu kỳ 5: Fix Z-fighting nền, Nội thất Chính điện Cần Chánh, vạc đồng P08, bonsai P13 & cây cảnh sân điện",
    )
    print(f"[T06] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t01_v32(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T01-v32] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    target_tris = int(app.poly_budget * 0.935)

    idx_can, tris_can = app.register_prototype(build_imperial_bronze_cannon_cart_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_pine, tris_pine = app.register_prototype(build_ngu_binh_pine_grove_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiQuangTruong_v32"))

    # 1. Cặp Bình phong khảm sành & Vạc đồng P08 hai bên quảng trường Bắc & bậc Kỳ Đài
    for i, (xp, yp, yaw) in enumerate([(-54.0, -225.0, 90.0), (54.0, -225.0, 270.0), (-54.0, -252.0, 90.0), (54.0, -252.0, 270.0)]):
        if app.total_tris + tris_scr <= target_tris:
            app.place_instance(f"V32_BinhPhongQuangTruong_{i}", idx_scr, tris_scr, xp, yp, 0.05, yaw_deg=yaw)

    for i, (xp, yp) in enumerate([(-19.5, -242.0), (19.5, -242.0), (-19.5, -206.0), (19.5, -206.0)]):
        if app.total_tris + tris_caul <= target_tris:
            app.place_instance(f"V32_VacDongQuangTruong_{i}", idx_caul, tris_caul, xp, yp, 0.05, yaw_deg=45.0 * i)

    # 2. Dàn Thần Công pháo trận hai bên chân Kỳ Đài Nam
    for i, xp in enumerate((-62.0, -52.0, -42.0, 42.0, 52.0, 62.0)):
        if app.total_tris + tris_can <= target_tris:
            app.place_instance(f"V32_PhaoThanCongChanKyDai_{i}", idx_can, tris_can, xp, -365.0, 0.05, yaw_deg=0.0)

    # 3. Chậu bonsai sứ men lam P13 dọc hai rìa trục Thần Đạo
    k_bon = 0
    for yp in range(-266, -184, 14):
        for sx in (-13.5, 13.5):
            if app.total_tris + tris_bon <= target_tris:
                app.place_instance(f"V32_BonsaiThanDao_{k_bon}", idx_bon, tris_bon, sx, float(yp), 0.05, yaw_deg=30.0 * k_bon)
                k_bon += 1

    # 4. Cây đại cổ thụ & cụm Thông hai cánh Đông-Tây chân Kỳ Đài (-92..-60 & +60..+92, Y in [-355..-270])
    rng = np.random.default_rng(1032)
    k_tree = 0
    for yp in (-350.0, -332.0, -314.0, -296.0, -278.0):
        for xp in (-90.0, -76.0, -62.0, 62.0, 76.0, 90.0):
            if k_tree % 3 == 0 and app.total_tris + tris_pine <= target_tris:
                app.place_instance(f"V32_CumThongCanhKyDai_{k_tree}", idx_pine, tris_pine, xp, yp, 0.05, yaw_deg=float(rng.uniform(0, 360)), scale_xyz=(0.82, 0.82, 0.85))
            elif app.total_tris + tris_tree <= target_tris:
                app.place_instance(f"V32_CayDaiCanhKyDai_{k_tree}", idx_tree, tris_tree, xp, yp, 0.05, yaw_deg=float(rng.uniform(0, 360)))
            k_tree += 1

    res = app.save_and_update_metadata(
        new_version=32,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v32 Chu kỳ 5: Bồi đắp đủ chuẩn 93% với dàn Thần Công chân Kỳ Đài, bình phong P14, vạc đồng P08, bonsai P13 & rừng cây hai cánh",
    )
    print(f"[T01] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


# =====================================================================
# CHU KỲ 6: CUNG ĐIỆN LÕI HOÀNG THÀNH (T02, T04, T11, T26 -> v31 L7)
# =====================================================================

def upgrade_t02(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T02] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T02", dy=-0.35)
    target_tris = int(app.poly_budget * 0.998)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_scr, tris_scr = app.register_prototype(build_kham_sanh_screen_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiNgoMon_T02"))

    app.place_instance("INT_NoiThat_LauNguPhung_Tang2", idx_int, tris_int, 0.0, -132.2, 9.20, yaw_deg=0.0, scale_xyz=(0.56, 0.56, 0.56))
    for i, (xp, yp) in enumerate([(-22.0, -162.0), (22.0, -162.0)]):
        if app.total_tris + tris_caul <= target_tris:
            app.place_instance(f"V31_VacDongNgoMon_{i}", idx_caul, tris_caul, xp, yp, max(sample_z(xp, yp, 0.25), 0.05), yaw_deg=45.0 * i)
    for i, (xp, yp) in enumerate([(-34.0, -162.0), (34.0, -162.0)]):
        if app.total_tris + tris_scr <= target_tris:
            app.place_instance(f"V31_BinhPhongNgoMon_{i}", idx_scr, tris_scr, xp, yp, max(sample_z(xp, yp, 0.25), 0.05), yaw_deg=0.0)
    k_bon = 0
    for xp, yp in [(-16.0, -158.0), (16.0, -158.0), (-16.0, -142.0), (16.0, -142.0), (-16.0, -122.0), (16.0, -122.0), (-26.0, -148.0), (26.0, -148.0)]:
        if app.total_tris + tris_bon <= target_tris:
            app.place_instance(f"V31_ChauBonsaiNgoMon_{k_bon}", idx_bon, tris_bon, xp, yp, max(sample_z(xp, yp, 0.06), 0.05), yaw_deg=20.0 * k_bon)
            k_bon += 1
    for i, (xp, yp) in enumerate([(-58.0, -162.0), (58.0, -162.0), (-58.0, -124.0), (58.0, -124.0), (-45.0, -124.0), (45.0, -124.0)]):
        if app.total_tris + tris_tree <= target_tris:
            app.place_instance(f"V31_CayDaiNgoMon_{i}", idx_tree, tris_tree, xp, yp, max(sample_z(xp, yp, 0.06), 0.05), yaw_deg=60.0 * i)

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v31 Chu kỳ 6: Fix Z-fighting nền, Nội thất Lầu Ngũ Phụng, vạc đồng P08, bình phong P14 & bonsai Ngọ Môn",
    )
    print(f"[T02] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t04(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T04] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T04", dy=-0.35)
    target_tris = int(app.poly_budget * 0.999)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh"))
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())

    for i, (xp, yp) in enumerate([(-20.0, -22.0), (20.0, -22.0)]):
        if app.total_tris + tris_caul <= target_tris:
            app.place_instance(f"V31_VacDongThaiHoa_{i}", idx_caul, tris_caul, xp, yp, max(sample_z(xp, yp, 0.52), 0.10), yaw_deg=45.0 * i)
    k_bon = 0
    for xp, yp in [(-14.0, -26.0), (14.0, -26.0), (-26.0, -14.0), (26.0, -14.0)]:
        if app.total_tris + tris_bon <= target_tris:
            app.place_instance(f"V31_ChauBonsaiThaiHoa_{k_bon}", idx_bon, tris_bon, xp, yp, max(sample_z(xp, yp, 0.52), 0.10), yaw_deg=30.0 * k_bon)
            k_bon += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v31 Chu kỳ 6: Fix Z-fighting nền Đại Triều Nghi & bổ sung vạc đồng P08, bonsai sứ men lam P13 thềm Điện Thái Hòa",
    )
    print(f"[T04] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t11(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T11] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T11", dy=-0.35)
    target_tris = int(app.poly_budget * 0.999)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh"))
    idx_int, tris_int = app.register_prototype(build_trung_thiem_interior_throne_set_proto())
    idx_caul, tris_caul = app.register_prototype(build_imperial_bronze_cauldron_proto())
    idx_bon, tris_bon = app.register_prototype(build_bonsai_pot_proto())

    app.place_instance("INT_NoiThat_CungDienTho_ChinhDien", idx_int, tris_int, -239.0, 195.0, 0.71, yaw_deg=0.0, scale_xyz=(0.70, 0.70, 0.74))
    for i, (xp, yp) in enumerate([(-246.0, 168.0), (-232.0, 168.0)]):
        if app.total_tris + tris_caul <= target_tris:
            app.place_instance(f"V31_VacDongDienTho_{i}", idx_caul, tris_caul, xp, yp, max(sample_z(xp, yp, 0.14), 0.10), yaw_deg=45.0 * i)
    k_bon = 0
    for xp, yp in [(-252.0, 174.0), (-226.0, 174.0), (-252.0, 156.0), (-226.0, 156.0), (-248.0, 140.0), (-230.0, 140.0)]:
        if app.total_tris + tris_bon <= target_tris:
            app.place_instance(f"V31_ChauBonsaiDienTho_{k_bon}", idx_bon, tris_bon, xp, yp, max(sample_z(xp, yp, 0.14), 0.10), yaw_deg=25.0 * k_bon)
            k_bon += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L7_UE5_HERO_INTERIOR_1880",
        interior_ready=True,
        note="v31 Chu kỳ 6: Fix Z-fighting nền, Nội thất Chính điện Cung Diên Thọ, vạc đồng P08 & bonsai sứ men lam P13",
    )
    print(f"[T11] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t26(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    print(f"[T26] Baseline tris={app.base_tris:,} / budget={app.poly_budget:,}")
    lower_seamless_base(app, "T26", dy=-0.35)
    target_tris = int(app.poly_budget * 0.998)

    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "gach_vo_co"))
    idx_can, tris_can = app.register_prototype(build_imperial_bronze_cannon_cart_proto())
    idx_tree, tris_tree = app.register_prototype(build_royal_tree_proto("Proto_CayDaiVaubanDong_T26"))

    for i, yp in enumerate((-90.0, 130.0)):
        if app.total_tris + tris_can <= target_tris:
            app.place_instance(f"V31_PhaoDaiVaubanDong_{i}", idx_can, tris_can, 1001.5, yp, 8.10, yaw_deg=270.0)
    k_tree = 0
    for yp in (-240.0, -80.0, 60.0, 220.0, 420.0, 650.0, 920.0):
        if app.total_tris + tris_tree <= target_tris:
            zg = max(sample_z(955.0, yp, 1.54), 0.10)
            app.place_instance(f"V31_CayDaiVaubanDong_{k_tree}", idx_tree, tris_tree, 955.0, yp, zg, yaw_deg=45.0 * k_tree)
            k_tree += 1

    res = app.save_and_update_metadata(
        new_version=31,
        detail_stage="L6_PHOTOREAL_AO_WEATHERED",
        interior_ready=False,
        note="v31 Chu kỳ 6: Fix Z-fighting nền Thành Vauban Đông, bổ sung 2 Thần Công mặt thành & hàng cây đại chân thành",
    )
    print(f"[T26] -> v31 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


# =====================================================================
# CHU KỲ 10 (VÒNG 2): BỒI ĐẮP T01, T03, T13, T15, T06 LÊN ~98.5% NGÂN SÁCH
# =====================================================================

def _fill_sculpt_round2(
    app: GlbSceneAppender,
    target_tris: int,
    prefix: str,
    sample_z,
    points: list,
    proto_seq: list,
    default_z: float = 0.15,
    max_ground_z: float = 1.25,
) -> int:
    """Rải đều các đạo cụ cung đình vòng 2 theo tọa độ an toàn trong ngưỡng target_tris."""
    added = 0
    for idx_p, (xp, yp, yaw) in enumerate(points):
        m_idx, m_tris, tag = proto_seq[idx_p % len(proto_seq)]
        if app.total_tris + m_tris > target_tris:
            break
        zg = sample_z(xp, yp, default_z)
        if zg > max_ground_z:
            continue
        if app.place_instance(f"{prefix}_{tag}_{idx_p}", m_idx, m_tris, xp, yp, max(zg, 0.05), yaw_deg=yaw):
            added += 1
    return added


def upgrade_t01_c10(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())
    idx_p09, t_p09 = app.register_prototype(build_p09_cuu_dinh())

    pts_core = [(-17.5, float(yp), 0.0) for yp in range(-270, -184, 12)] + [(17.5, float(yp), 180.0) for yp in range(-270, -184, 12)]
    for i, (xp, yp, yaw) in enumerate(pts_core):
        if app.total_tris + t_p10 <= target_tris:
            app.place_instance(f"V33_CoHieuThanDao_{i}", idx_p10, t_p10, xp, yp, 0.05, yaw_deg=yaw)
        if i % 2 == 0 and app.total_tris + t_p02 <= target_tris:
            app.place_instance(f"V33_DenTruDaThanDao_{i}", idx_p02, t_p02, xp + (2.0 if xp > 0 else -2.0), yp, 0.05, yaw_deg=yaw)

    for i, (xp, yp) in enumerate([(-28.0, -295.0), (28.0, -295.0), (-28.0, -268.0), (28.0, -268.0)]):
        if app.total_tris + t_p09 <= target_tris:
            app.place_instance(f"V33_DinhDongKyDai_{i}", idx_p09, t_p09, xp, yp, 0.05, yaw_deg=45.0 * i)

    k_flam = 0
    for yp in range(-360, -188, 16):
        for xp in (-94.0, -82.0, -68.0, -48.0, 48.0, 68.0, 82.0, 94.0):
            if app.total_tris + t_p05 <= target_tris:
                app.place_instance(f"V33_PhuongViQuangTruong_{k_flam}", idx_p05, t_p05, float(xp), float(yp), 0.05, yaw_deg=float((k_flam * 47) % 360))
                k_flam += 1

    res = app.save_and_update_metadata(33, "L7_UE5_HERO_INTERIOR_1880", True, "v33 Chu kỳ 10: Cờ hiệu P10, đèn trụ đá P02, đỉnh đồng P09 & rừng phượng vĩ P05")
    print(f"[T01-c10] -> v33 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t03_c10(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh"))
    idx_p11, t_p11 = app.register_prototype(build_p11_mandarin_rank_stele())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())

    # Bia phẩm hàm Quan Văn/Võ P11 & Cờ hiệu P10 dọc hai bên Thần đạo |X| >= 12.5m (giữ trống 100% lối đi bộ X=0)
    pts = []
    for yp in range(-68, -34, 6):
        pts.append((-12.8, float(yp), 90.0))
        pts.append((12.8, float(yp), 270.0))
        pts.append((-16.5, float(yp), 90.0))
        pts.append((16.5, float(yp), 270.0))
    _fill_sculpt_round2(app, target_tris, "V32_ThaiDich", sample_z, pts, [(idx_p11, t_p11, "BiaP11"), (idx_p10, t_p10, "CoP10"), (idx_p02, t_p02, "DenP02")], default_z=1.50, max_ground_z=2.10)

    for i, (xp, yp) in enumerate([(-64.0, -70.0), (64.0, -70.0), (-64.0, -45.0), (64.0, -45.0), (-56.0, -112.0), (56.0, -112.0)]):
        if app.total_tris + t_p05 <= target_tris:
            zg = sample_z(xp, yp, 0.25)
            app.place_instance(f"V32_PhuongViThaiDich_{i}", idx_p05, t_p05, xp, yp, max(zg, 0.05), yaw_deg=55.0 * i)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 10: Hàng bia phẩm hàm P11, cờ hiệu P10, đèn trụ đá P02 & phượng vĩ P05")
    print(f"[T03-c10] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t13_c10(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "gach_vo_co"))
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())

    pts = [(-306.0, float(yp), 90.0) for yp in range(-150, 440, 26)] + [(-344.0, float(yp), 270.0) for yp in range(-150, 440, 26)]
    _fill_sculpt_round2(app, target_tris, "V32_TayHT", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=0.20, max_ground_z=1.15)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 10: Bồi đắp phượng vĩ P05, đèn trụ đá P02 & cờ hiệu P10 dọc Tây Hoàng Thành")
    print(f"[T13-c10] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t15_c10(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_vuon", "co_xanh"))
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p09, t_p09 = app.register_prototype(build_p09_cuu_dinh())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())

    for i, (xp, yp) in enumerate([(116.0, 152.0), (144.0, 152.0), (118.0, 218.0), (144.0, 218.0)]):
        if app.total_tris + t_p09 <= target_tris:
            app.place_instance(f"V32_DinhDongCoHa_{i}", idx_p09, t_p09, xp, yp, max(sample_z(xp, yp, 0.2), 0.05), yaw_deg=45.0 * i)

    pts = [(xp, float(yp), 0.0) for yp in range(180, 445, 22) for xp in (96.0, 120.0, 142.0, 166.0)]
    _fill_sculpt_round2(app, target_tris, "V32_CoHa", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=0.15, max_ground_z=1.15)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 10: Đỉnh đồng P09, phượng vĩ P05, đèn trụ đá P02 & cờ lễ Vườn Cơ Hạ")
    print(f"[T15-c10] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t06_c10(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon"))
    idx_p09, t_p09 = app.register_prototype(build_p09_cuu_dinh())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())
    idx_p11, t_p11 = app.register_prototype(build_p11_mandarin_rank_stele())

    for i, (xp, yp) in enumerate([(-18.0, 108.0), (18.0, 108.0), (-34.0, 142.0), (34.0, 142.0)]):
        if app.total_tris + t_p09 <= target_tris:
            app.place_instance(f"V32_DinhDongCanChanh_{i}", idx_p09, t_p09, xp, yp, max(sample_z(xp, yp, 0.12), 0.06), yaw_deg=45.0 * i)

    pts = [(xp, yp, 0.0) for yp in (110.0, 118.0, 128.0, 138.0, 148.0, 155.0) for xp in (-65.0, -32.0, 32.0, 65.0)]
    _fill_sculpt_round2(app, target_tris, "V32_CanChanh", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p11, t_p11, "BiaP11"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=0.12, max_ground_z=0.95)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 10: 4 đỉnh đồng P09, bia phẩm hàm P11, đèn trụ đá P02 & phượng vĩ sân Cần Chánh")
    print(f"[T06-c10] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


# =====================================================================
# CHU KỲ 11 (VÒNG 2): BỒI ĐẮP T29, T30, T12, T14 LÊN ~98.5% NGÂN SÁCH
# =====================================================================

def upgrade_t29_c11(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    idx_dragon, t_dragon = app.register_prototype(build_imperial_dragon_boat_proto())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())
    idx_lotus, t_lotus = app.register_prototype(build_lotus_cluster_proto())

    if app.total_tris + t_dragon <= target_tris:
        app.place_instance("V32_ThuyenRongNhatNgu_6", idx_dragon, t_dragon, -520.0, -760.0, -2.50, yaw_deg=5.0)
    if app.total_tris + t_dragon <= target_tris:
        app.place_instance("V32_ThuyenRongNhatNgu_7", idx_dragon, t_dragon, 520.0, -760.0, -2.50, yaw_deg=175.0)

    for i, xp in enumerate((-86.0, -50.0, -22.0, 22.0, 50.0, 86.0)):
        if app.total_tris + t_p02 <= target_tris:
            app.place_instance(f"V32_DenTruBenNgu_{i}", idx_p02, t_p02, xp, -579.0, -0.35, yaw_deg=0.0)
        if app.total_tris + t_p10 <= target_tris:
            app.place_instance(f"V32_CoHieuBenNgu_{i}", idx_p10, t_p10, xp + 3.0, -579.0, -0.35, yaw_deg=0.0)

    rng = np.random.default_rng(2932)
    k_lot = 0
    while app.total_tris + t_lotus <= target_tris and k_lot < 120:
        xp = float(rng.uniform(-900.0, 900.0))
        yp = float(rng.uniform(-615.0, -588.0) if k_lot % 2 == 0 else rng.uniform(-935.0, -908.0))
        if not app.place_instance(f"V32_SenSongHuongBo_{k_lot}", idx_lotus, t_lotus, xp, yp, -2.50, yaw_deg=float(rng.uniform(0, 360))):
            break
        k_lot += 1

    res = app.save_and_update_metadata(32, "L6_PHOTOREAL_AO_WEATHERED", False, f"v32 Chu kỳ 11: Thêm 2 Thuyền Rồng Ngự Dụng, đèn trụ Bến Ngự & {k_lot} cụm sen bờ Sông Hương")
    print(f"[T29-c11] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t30_c11(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("co_doi", "co_xanh", "terrain"))
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())

    pts = [(xp, yp, 0.0) for yp in (-1040.0, -1080.0, -1120.0, -1160.0, -1200.0) for xp in (-280.0, -180.0, -95.0, -32.0, 32.0, 95.0, 180.0, 280.0)]
    _fill_sculpt_round2(app, target_tris, "V32_NguBinh", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=1.5, max_ground_z=18.0)

    res = app.save_and_update_metadata(32, "L6_PHOTOREAL_AO_WEATHERED", False, "v32 Chu kỳ 11: Bồi đắp phượng vĩ P05, đèn trụ đá P02 & cờ hiệu Bờ Nam - Núi Ngự Bình")
    print(f"[T30-c11] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t12_c11(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon", "gach_vo_co"))
    idx_p09, t_p09 = app.register_prototype(build_p09_cuu_dinh())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())

    for i, (xp, yp) in enumerate([(224.0, 110.0), (242.0, 110.0), (224.0, 56.0), (242.0, 56.0)]):
        if app.total_tris + t_p09 <= target_tris:
            app.place_instance(f"V32_DinhDongNoiVu_{i}", idx_p09, t_p09, xp, yp, max(sample_z(xp, yp, 0.30), 0.10), yaw_deg=45.0 * i)

    pts = [(xp, float(yp), 0.0) for yp in range(250, 445, 24) for xp in (204.0, 226.0, 250.0, 276.0, 300.0)]
    _fill_sculpt_round2(app, target_tris, "V32_NoiVu", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=0.15, max_ground_z=1.10)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 11: 4 đỉnh đồng P09, phượng vĩ P05, đèn trụ đá P02 & cờ hiệu Phủ Nội Vụ")
    print(f"[T12-c11] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


def upgrade_t14_c11(tile: dict) -> dict:
    app = GlbSceneAppender(tile)
    target_tris = int(app.poly_budget * 0.985)
    sample_z = build_ground_sampler(app, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon", "gach_vo_co"))
    idx_p09, t_p09 = app.register_prototype(build_p09_cuu_dinh())
    idx_p05, t_p05 = app.register_prototype(build_p05_flamboyant_tree())
    idx_p02, t_p02 = app.register_prototype(build_p02_stone_lantern_pillar())
    idx_p10, t_p10 = app.register_prototype(build_p10_imperial_banner_stand())

    for i, (xp, yp) in enumerate([(-212.0, 308.0), (-212.0, 328.0)]):
        if app.total_tris + t_p09 <= target_tris:
            app.place_instance(f"V32_DinhDongTruongSanh_{i}", idx_p09, t_p09, xp, yp, max(sample_z(xp, yp, 0.25), 0.05), yaw_deg=45.0 * i)

    pts = [(xp, float(yp), 0.0) for yp in range(282, 448, 28) for xp in (-280.0, -250.0, -195.0, -140.0, -95.0)]
    _fill_sculpt_round2(app, target_tris, "V32_TruongSanh", sample_z, pts, [(idx_p05, t_p05, "PhuongP05"), (idx_p02, t_p02, "DenP02"), (idx_p10, t_p10, "CoP10")], default_z=0.12, max_ground_z=1.10)

    res = app.save_and_update_metadata(32, "L7_UE5_HERO_INTERIOR_1880", True, "v32 Chu kỳ 11: Đỉnh đồng P09, phượng vĩ P05, đèn trụ đá P02 & cờ hiệu Cung Trường Sanh")
    print(f"[T14-c11] -> v32 tris={res['triangle_count']:,}/{res['poly_budget']:,} ({100*res['triangle_count']/res['poly_budget']:.1f}%)")
    return res


CYCLES = {
    1: [("T29", upgrade_t29), ("T30", upgrade_t30)],
    2: [("T28", upgrade_t28), ("T01", upgrade_t01)],
    4: [("T03", upgrade_t03), ("T13", upgrade_t13), ("T15", upgrade_t15)],
    5: [("T12", upgrade_t12), ("T14", upgrade_t14), ("T06", upgrade_t06), ("T01", upgrade_t01_v32)],
    6: [("T02", upgrade_t02), ("T04", upgrade_t04), ("T11", upgrade_t11), ("T26", upgrade_t26)],
    10: [("T01", upgrade_t01_c10), ("T03", upgrade_t03_c10), ("T13", upgrade_t13_c10), ("T15", upgrade_t15_c10), ("T06", upgrade_t06_c10)],
    11: [("T29", upgrade_t29_c11), ("T30", upgrade_t30_c11), ("T12", upgrade_t12_c11), ("T14", upgrade_t14_c11)],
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
