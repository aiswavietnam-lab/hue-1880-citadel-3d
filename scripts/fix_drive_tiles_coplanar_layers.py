#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CHU KỲ 9: KHỬ 100% Z-FIGHTING NỘI BỘ CHO NHÓM Ô DRIVE (T24, T17, T18, T19, T20, T21)
- Tách lớp cao độ theo thứ tự tự nhiên trên node nền gốc:
    da_thanh (lót nền & đáy hào, Y <= 2.2m):  Y - 0.10m
    co_xanh_hue (thảm cỏ):                    Y + 0.00m (giữ nguyên)
    gach_bat_trang (đường/sân gạch, Y <= 2.2m): Y + 0.06m
- Giữ nguyên 100% tọa độ ngang (X, Z), 100% số tam giác, cập nhật accessor.min/max & sha256 chuẩn glTF2.
"""

import hashlib
import json
import pathlib
import struct
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from refit_glbs_to_v2 import read_glb, write_glb  # noqa: E402

TARGET_ROOT_NODES = {
    "T24": "T24_Static_Root",
    "T17": "T17_Terrain",
    "T18": "T18_v01_Root_Terrain",
    "T19": "T19_Static_Base",
    "T20": "T20_Static_Root_v01",
    "T21": "T21_Static_Root",
}


def offset_primitive_y(gltf: dict, bin_data: bytearray, acc_idx: int, dy: float, y_cutoff: float = 2.25) -> int:
    accs = gltf["accessors"]
    bvs = gltf["bufferViews"]
    acc = accs[acc_idx]
    if acc.get("componentType") != 5126 or acc.get("type") != "VEC3":
        return 0
    bv = bvs[acc["bufferView"]]
    stride = bv.get("byteStride") or 12
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    count = int(acc["count"])

    changed = 0
    min_v = [float("inf"), float("inf"), float("inf")]
    max_v = [float("-inf"), float("-inf"), float("-inf")]

    for k in range(count):
        off = base + k * stride
        x, y, z = struct.unpack_from("<fff", bin_data, off)
        if y <= y_cutoff:
            y_new = y + dy
            struct.pack_into("<f", bin_data, off + 4, y_new)
            y = y_new
            changed += 1
        if x < min_v[0]: min_v[0] = x
        if y < min_v[1]: min_v[1] = y
        if z < min_v[2]: min_v[2] = z
        if x > max_v[0]: max_v[0] = x
        if y > max_v[1]: max_v[1] = y
        if z > max_v[2]: max_v[2] = z

    if changed and count > 0:
        acc["min"] = [float(v) for v in min_v]
        acc["max"] = [float(v) for v in max_v]
    return changed


def main() -> None:
    gm_path = REPO / "grid_manifest.json"
    sync_path = REPO / "SYNC_HUB_STATUS.json"
    gm = json.loads(gm_path.read_text(encoding="utf-8"))
    sync = json.loads(sync_path.read_text(encoding="utf-8"))
    by_id = {t["tile_id"]: t for t in gm["tiles"]}

    for tid, root_name in TARGET_ROOT_NODES.items():
        tile = by_id[tid]
        glb_path = REPO / tile["glb_path"]
        gltf, bin_data = read_glb(glb_path)
        nodes = gltf.get("nodes") or []
        meshes = gltf.get("meshes") or []
        mats = gltf.get("materials") or []

        touched_accs = set()
        total_changed = 0
        for n in nodes:
            if n.get("name") != root_name or "mesh" not in n:
                continue
            for p in meshes[n["mesh"]].get("primitives") or []:
                mname = (mats[p["material"]].get("name", "") if "material" in p else "").lower()
                pos_idx = p.get("attributes", {}).get("POSITION")
                if pos_idx is None or pos_idx in touched_accs:
                    continue
                if "da_thanh" in mname:
                    total_changed += offset_primitive_y(gltf, bin_data, pos_idx, dy=-0.10, y_cutoff=2.25)
                    touched_accs.add(pos_idx)
                elif "gach_bat_trang" in mname:
                    total_changed += offset_primitive_y(gltf, bin_data, pos_idx, dy=+0.06, y_cutoff=2.25)
                    touched_accs.add(pos_idx)

        old_ver = int(tile.get("version") or 45)
        new_ver = old_ver + 1
        extras = gltf.setdefault("asset", {}).setdefault("extras", {})
        extras["version"] = new_ver
        extras["coplanar_zfight_fixed"] = True

        write_glb(glb_path, gltf, bin_data)
        sha = hashlib.sha256(glb_path.read_bytes()).hexdigest()
        tile["version"] = new_ver
        tile["sha256"] = sha
        tile["orchestrator_note"] = f"[v2_satellite_1to1 · v{new_ver}] Chu kỳ 9: Tách lớp đồng phẳng da_thanh(-0.10m)/gach_bat_trang(+0.06m) diệt sạch Z-fighting nội bộ"
        sync.setdefault("tile_versions", {})[tid] = {
            "version": new_ver,
            "sha256_12": sha[:12],
        }
        print(f"[{tid}] -> v{new_ver} root={root_name} updated_verts={total_changed:,} sha={sha[:12]}")

    gm_path.write_text(json.dumps(gm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sync_path.write_text(json.dumps(sync, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Completed Cycle 9 coplanar Z-fighting cleanup!")


if __name__ == "__main__":
    main()
