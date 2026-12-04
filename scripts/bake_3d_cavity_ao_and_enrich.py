#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CHU KỲ 13+: BỒI ĐẮP ĐA GIÁC T03/T06 (~99%) & NƯỚNG 3D SPATIAL CAVITY AMBIENT OCCLUSION (COLOR_0)
- Xây dựng bản đồ cao độ mái che 3D (Voxel Column Max-Y bước 1.5m) từ toàn bộ mái cung điện của từng ô.
- Tính độ khuất sáng gầm mái Trùng thiềm + hốc tường + tiếp xúc chân cột (0.48..1.00).
- Cập nhật tại chỗ mọi COLOR_0 hiện hữu & gắn COLOR_0 (UNSIGNED_BYTE VEC4 normalized, chỉ 4B/đỉnh)
  cho các khối kiến trúc tĩnh đơn lẻ chưa có COLOR_0 để giữ kích thước .glb tối ưu.
"""

import argparse
import hashlib
import json
import pathlib
import struct
import sys
from typing import Dict, Tuple

import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from hue_batch_cycles import _fill_sculpt_round2, build_ground_sampler  # noqa: E402
from hue_procedural_sculpt_upgrader import (  # noqa: E402
    GlbSceneAppender,
    build_bonsai_pot_proto,
    build_lotus_cluster_proto,
    build_p10_imperial_banner_stand,
    build_p11_mandarin_rank_stele,
)
from refit_glbs_to_v2 import append_buffer_view, get_world_matrices, read_glb, write_glb  # noqa: E402

CANOPY_TOKENS = ("luu_ly", "ngoi", "roof", "mai", "keo", "ridge", "bo_noc")


def _read_vec3_np(gltf: dict, bin_data: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    stride = bv.get("byteStride") or 12
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    count = int(acc["count"])
    if stride == 12:
        return np.frombuffer(bin_data, dtype="<f4", count=count * 3, offset=base).reshape((count, 3)).astype(np.float64)
    out = np.empty((count, 3), dtype=np.float64)
    for k in range(count):
        out[k] = struct.unpack_from("<fff", bin_data, base + k * stride)
    return out


def _transform_points(mat4, pts: np.ndarray) -> np.ndarray:
    M = np.asarray(mat4, dtype=np.float64)
    if M.size == 16 and M.shape != (4, 4):
        # glTF column-major flat list -> reshape (4,4).T
        M = M.reshape((4, 4)).T
    ones = np.ones((len(pts), 1), dtype=np.float64)
    hom = np.hstack([pts, ones])
    return (hom @ M.T)[:, :3]


def _transform_normals(mat4, nrms: np.ndarray) -> np.ndarray:
    M = np.asarray(mat4, dtype=np.float64)
    if M.size == 16 and M.shape != (4, 4):
        M = M.reshape((4, 4)).T
    R = M[:3, :3]
    out = nrms @ R.T
    norms = np.linalg.norm(out, axis=1, keepdims=True)
    norms = np.where(norms < 1e-8, 1.0, norms)
    return out / norms


def bake_3d_cavity_ao_for_tile(glb_path: pathlib.Path) -> Tuple[int, int]:
    gltf, bin_data = read_glb(glb_path)
    nodes = gltf.get("nodes") or []
    meshes = gltf.get("meshes") or []
    mats = gltf.get("materials") or []
    accs = gltf.get("accessors") or []
    bvs = gltf.get("bufferViews") or []

    wm, _ = get_world_matrices(gltf)
    roots = (gltf.get("scenes") or [{}])[gltf.get("scene", 0)].get("nodes") or []
    reach, stk = set(), list(roots)
    while stk:
        i = stk.pop()
        if i in reach or not (0 <= i < len(nodes)):
            continue
        reach.add(i)
        stk.extend(nodes[i].get("children") or [])

    mesh_refs: Dict[int, list] = {}
    for ni in reach:
        if "mesh" in nodes[ni]:
            mesh_refs.setdefault(nodes[ni]["mesh"], []).append(ni)

    # 1. Xây dựng lưới độ cao mái che 3D (bước 1.5m)
    cell = 1.5
    canopy_max_y: Dict[Tuple[int, int], float] = {}
    for mi, ref_nodes in mesh_refs.items():
        for ni in ref_nodes:
            M = wm[ni]
            for prim in meshes[mi].get("primitives") or []:
                mname = (mats[prim["material"]].get("name", "") if "material" in prim else "").lower()
                is_canopy_mat = any(tok in mname for tok in CANOPY_TOKENS)
                pos_idx = prim.get("attributes", {}).get("POSITION")
                if pos_idx is None:
                    continue
                pts = _read_vec3_np(gltf, bin_data, pos_idx)
                wpts = _transform_points(M, pts)
                if not is_canopy_mat:
                    # Chỉ lấy các khối tường/trần cao >= 4.2m làm che mái bổ sung
                    mask = wpts[:, 1] >= 4.2
                    wpts = wpts[mask]
                else:
                    mask = wpts[:, 1] >= 2.6
                    wpts = wpts[mask]
                if len(wpts) == 0:
                    continue
                ix = np.floor(wpts[:, 0] / cell).astype(np.int32)
                iz = np.floor(wpts[:, 2] / cell).astype(np.int32)
                for cx, cy, cz in zip(ix, wpts[:, 1], iz):
                    key = (int(cx), int(cz))
                    prev = canopy_max_y.get(key)
                    if prev is None or cy > prev:
                        canopy_max_y[key] = float(cy)

    # Giãn nở 1 ô lân cận để tạo vùng hắt bóng hiên Trùng thiềm rộng 1.5m
    expanded_canopy = dict(canopy_max_y)
    for (cx, cz), cy in canopy_max_y.items():
        for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nk = (cx + dx, cz + dz)
            if nk not in expanded_canopy or cy - 0.35 > expanded_canopy[nk]:
                expanded_canopy[nk] = cy - 0.35

    updated_in_place = 0
    added_new_color = 0
    touched_color_accs = set()

    # 2. Tính & ghi AO 3D cho từng primitive
    for mi, ref_nodes in mesh_refs.items():
        M = wm[ref_nodes[0]]
        is_singleton = len(ref_nodes) == 1
        for prim in meshes[mi].get("primitives") or []:
            attrs = prim.get("attributes", {})
            pos_idx = attrs.get("POSITION")
            if pos_idx is None:
                continue
            mname = (mats[prim["material"]].get("name", "") if "material" in prim else "").lower()
            if any(tok in mname for tok in ("lantern", "emissive", "nuoc", "water")):
                continue

            pts = _read_vec3_np(gltf, bin_data, pos_idx)
            nrm_idx = attrs.get("NORMAL")
            if nrm_idx is not None and accs[nrm_idx].get("componentType") == 5126:
                nrms = _read_vec3_np(gltf, bin_data, nrm_idx)
            else:
                nrms = np.tile(np.array([[0.0, 1.0, 0.0]]), (len(pts), 1))

            wpts = pts if not is_singleton else _transform_points(M, pts)
            wnrms = nrms if not is_singleton else _transform_normals(M, nrms)

            ao = np.ones(len(pts), dtype=np.float64)
            # Suy giảm theo pháp tuyến hướng xuống (gầm vì kèo, mặt dưới máng xối)
            down = np.clip(-wnrms[:, 1], 0.0, 1.0)
            ao *= (1.0 - 0.24 * down)

            if is_singleton:
                # Bóng tiếp xúc chân tường / chân cột sát mặt đất (0..0.65m)
                wall_mask = np.abs(wnrms[:, 1]) < 0.65
                plinth = np.clip(wpts[:, 1] / 0.65, 0.0, 1.0)
                ao *= np.where(wall_mask, 0.78 + 0.22 * plinth, 1.0)

                # Độ khuất sáng dưới mái che 3D thực tế
                ix = np.floor(wpts[:, 0] / cell).astype(np.int32)
                iz = np.floor(wpts[:, 2] / cell).astype(np.int32)
                under_eave = np.zeros(len(pts), dtype=np.float64)
                for k in range(len(pts)):
                    c_y = expanded_canopy.get((int(ix[k]), int(iz[k])))
                    if c_y is not None and c_y > wpts[k, 1] + 0.45:
                        depth = min(1.0, (c_y - wpts[k, 1]) / 3.5)
                        under_eave[k] = 0.26 * depth
                ao *= (1.0 - under_eave)

            ao = np.clip(ao, 0.48, 1.0)

            cidx = attrs.get("COLOR_0")
            if cidx is not None:
                if cidx in touched_color_accs:
                    continue
                touched_color_accs.add(cidx)
                cacc = accs[cidx]
                cbv = bvs[cacc["bufferView"]]
                comp = cacc.get("componentType")
                ctype = cacc.get("type")
                cbase = cbv.get("byteOffset", 0) + cacc.get("byteOffset", 0)
                cnt = int(cacc["count"])
                if cnt != len(ao):
                    continue
                if comp == 5126 and ctype in ("VEC4", "VEC3"):
                    nch = 4 if ctype == "VEC4" else 3
                    stride = cbv.get("byteStride") or (4 * nch)
                    for k in range(cnt):
                        off = cbase + k * stride
                        vals = list(struct.unpack_from("<" + "f" * nch, bin_data, off))
                        lum = 0.299 * vals[0] + 0.587 * vals[1] + 0.114 * vals[2]
                        factor = float(min(1.0, (0.55 * ao[k] + 0.45 * lum) / max(lum, 1e-4))) if lum > 0.05 else 1.0
                        vals[0] = float(np.clip(vals[0] * factor, 0.45, 1.0))
                        vals[1] = float(np.clip(vals[1] * factor, 0.45, 1.0))
                        vals[2] = float(np.clip(vals[2] * factor, 0.45, 1.0))
                        struct.pack_into("<" + "f" * nch, bin_data, off, *vals)
                    updated_in_place += 1
                elif comp == 5121 and ctype in ("VEC4", "VEC3"):
                    nch = 4 if ctype == "VEC4" else 3
                    stride = cbv.get("byteStride") or nch
                    for k in range(cnt):
                        off = cbase + k * stride
                        vals = list(struct.unpack_from("<" + "B" * nch, bin_data, off))
                        r, g, b = vals[0] / 255.0, vals[1] / 255.0, vals[2] / 255.0
                        lum = 0.299 * r + 0.587 * g + 0.114 * b
                        target_lum = 0.55 * ao[k] + 0.45 * lum
                        scale = target_lum / max(lum, 1e-4) if lum > 0.05 else 1.0
                        vals[0] = int(np.clip(round(r * scale * 255.0), 115, 255))
                        vals[1] = int(np.clip(round(g * scale * 255.0), 115, 255))
                        vals[2] = int(np.clip(round(b * scale * 255.0), 115, 255))
                        struct.pack_into("<" + "B" * nch, bin_data, off, *vals)
                    updated_in_place += 1
            elif is_singleton:
                # Chỉ thêm COLOR_0 5121 VEC4 normalized (4B/đỉnh) cho mesh đơn lẻ chưa có COLOR_0
                u8_col = np.empty((len(ao), 4), dtype=np.uint8)
                vals_u8 = np.clip(np.rint(ao * 255.0), 115, 255).astype(np.uint8)
                u8_col[:, 0] = vals_u8
                u8_col[:, 1] = vals_u8
                u8_col[:, 2] = vals_u8
                u8_col[:, 3] = 255
                bv_c = append_buffer_view(gltf, bin_data, u8_col.tobytes(), target=34962)
                acc_c = len(accs)
                accs.append({
                    "bufferView": bv_c,
                    "componentType": 5121,
                    "normalized": True,
                    "count": len(ao),
                    "type": "VEC4",
                })
                attrs["COLOR_0"] = acc_c
                added_new_color += 1

    write_glb(glb_path, gltf, bin_data)
    return updated_in_place, added_new_color


def enrich_t03_and_t06_to_99(by_id: dict) -> None:
    # T03 -> ~99.0% (316.8k/320k)
    t03 = by_id["T03"]
    app3 = GlbSceneAppender(t03)
    lim3 = int(app3.poly_budget * 0.990)
    idx_lot, tris_lot = app3.register_prototype(build_lotus_cluster_proto())
    idx_bon, tris_bon = app3.register_prototype(build_bonsai_pot_proto())
    sample3 = build_ground_sampler(app3, ("gach_bat_trang", "da_thanh", "co_xanh"))
    for k, (xp, yp) in enumerate([(-48, -50), (48, -50), (-48, -62), (48, -62), (-32, -36), (32, -36)]):
        if app3.total_tris + tris_bon <= lim3:
            app3.place_instance(f"V33_BonsaiThaiDich_{k}", idx_bon, tris_bon, float(xp), float(yp), max(sample3(xp, yp, 1.48), 0.10), yaw_deg=30.0 * k)
    rng = np.random.default_rng(3033)
    k_lot = 0
    while app3.total_tris + tris_lot <= lim3 and k_lot < 35:
        side = -1.0 if k_lot % 2 == 0 else 1.0
        xp = side * float(rng.uniform(12.0, 50.0))
        yp = float(rng.uniform(-108.0, -78.0))
        if not app3.place_instance(f"V33_SenThaiDichBoSung_{k_lot}", idx_lot, tris_lot, xp, yp, 0.02, yaw_deg=float(rng.uniform(0, 360))):
            break
        k_lot += 1
    res3 = app3.save_and_update_metadata(int(t03["version"]), "L7_UE5_HERO_INTERIOR_1880", True, t03.get("orchestrator_note", ""))
    t03["scene_triangle_count"] = res3["triangle_count"]
    t03.setdefault("audit", {})["triangle_count"] = res3["triangle_count"]

    # T06 -> ~99.0% (613.8k/620k)
    t06 = by_id["T06"]
    app6 = GlbSceneAppender(t06)
    lim6 = int(app6.poly_budget * 0.990)
    idx_bon6, tris_bon6 = app6.register_prototype(build_bonsai_pot_proto())
    idx_p11, tris_p11 = app6.register_prototype(build_p11_mandarin_rank_stele())
    idx_p10, tris_p10 = app6.register_prototype(build_p10_imperial_banner_stand())
    sample6 = build_ground_sampler(app6, ("gach_bat_trang", "da_thanh", "co_xanh", "co_vuon"))
    pts6 = [(xp, yp, 0.0) for yp in (108.0, 114.0, 120.0, 126.0, 132.0, 138.0, 144.0, 150.0) for xp in (-56.0, -40.0, -26.0, 26.0, 40.0, 56.0)]
    _fill_sculpt_round2(app6, lim6, "V33_CanChanh", sample6, pts6, [(idx_bon6, tris_bon6, "BonP13"), (idx_p11, tris_p11, "BiaP11"), (idx_p10, tris_p10, "CoP10")], default_z=0.12, max_ground_z=0.95)
    res6 = app6.save_and_update_metadata(int(t06["version"]), "L7_UE5_HERO_INTERIOR_1880", True, t06.get("orchestrator_note", ""))
    t06["scene_triangle_count"] = res6["triangle_count"]
    t06.setdefault("audit", {})["triangle_count"] = res6["triangle_count"]
    print(f"[ENRICH] T03={res3['triangle_count']:,}/{res3['poly_budget']:,} | T06={res6['triangle_count']:,}/{res6['poly_budget']:,}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tiles", required=True, help="VD: T02,T03,T04,T05,T06,T07,T08")
    parser.add_argument("--enrich-t03-t06", action="store_true")
    parser.add_argument("--cycle-label", default="13")
    args = parser.parse_args()

    gm_path = REPO / "grid_manifest.json"
    sync_path = REPO / "SYNC_HUB_STATUS.json"
    gm = json.loads(gm_path.read_text(encoding="utf-8"))
    sync = json.loads(sync_path.read_text(encoding="utf-8"))
    by_id = {t["tile_id"]: t for t in gm["tiles"]}

    if args.enrich_t03_t06:
        enrich_t03_and_t06_to_99(by_id)

    for tid in [s.strip().upper() for s in args.tiles.split(",") if s.strip()]:
        tile = by_id[tid]
        glb_path = REPO / tile["glb_path"]
        upd, add_c = bake_3d_cavity_ao_for_tile(glb_path)
        gltf, _ = read_glb(glb_path)
        new_ver = int(tile.get("version") or 31) + 1
        extras = gltf.setdefault("asset", {}).setdefault("extras", {})
        extras["version"] = new_ver
        extras["vertex_ao_color_0"] = True
        extras["ao_3d_cavity_baked"] = True
        # update asset extras cleanly via rewrite only of JSON header if needed -> read_glb+write_glb already fast
        _, bin_data = read_glb(glb_path)
        write_glb(glb_path, gltf, bin_data)
        sha = hashlib.sha256(glb_path.read_bytes()).hexdigest()

        tile["version"] = new_ver
        tile["sha256"] = sha
        tile["orchestrator_note"] = f"[v2_satellite_1to1 · v{new_ver}] Chu kỳ {args.cycle_label}: Nướng 3D Spatial Cavity & Eave AO vào COLOR_0 ({upd} in-place, {add_c} mới)"
        sync.setdefault("tile_versions", {})[tid] = {"version": new_ver, "sha256_12": sha[:12]}
        print(f"[{tid}] -> v{new_ver} 3D Cavity AO: in_place={upd}, new_u8_vec4={add_c}, sha={sha[:12]}")

    gm_path.write_text(json.dumps(gm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sync_path.write_text(json.dumps(sync, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
