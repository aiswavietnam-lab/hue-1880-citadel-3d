#!/usr/bin/env python3
"""
Sửa lỗi nhóm 1 (T01..T08) cho mô hình 3D Kinh thành Huế 1880:
1. Gỡ bỏ tượng mốc đo QA thừa (T01..T06).
2. Cắt gọn chồm biên (Overhang clipping) ở T01 và T03 theo grid_manifest.json,
   tách cao độ tránh Z-fighting và vá mặt nước Hào Kim Thủy (T01).
3. Dọn dị dạng và điêu khắc lại sen (lá khuyết V gợn sóng + hoa nhiều tầng)
   cùng cây hữu cơ (thân nâu vỏ cây + tán nhiều chùm cầu xếp tầng) trên T03,
   gọt bỏ khối hộp/bán cầu lạ trên thành vòm Cầu Trung Đạo (M[34]).
4. Sửa 100% Zero-Span UV (zUV -> 0) bằng Box/Triplanar Projection theo mét thực.
5. Sửa 100% Pháp tuyến ngược (INV_VN -> 0) theo connected component & smoothing split.
6. Bảo toàn asset.extras, COLOR_0 AO, embedded images, thu gọn vertex/buffer và kiểm toán 8/8 ô.
"""

from __future__ import annotations

import copy
import json
import math
import pathlib
import re
import struct
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import numpy as np

ROOT = pathlib.Path(r"D:\MAA\HUE_1880_ARCHVIZ\INPUT\hue-1880-citadel-3d")
MANIFEST_PATH = ROOT / "grid_manifest.json"
BATCH_IDS = [f"T0{i}" for i in range(1, 9)]

COMP_TO_DTYPE = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
TYPE_TO_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

QA_SUBSTRINGS = (
    "proto_thuocdo_1m70",
    "proto_mocnguoi_qa_1m70",
    "proto_mocnguoi_chuan_1m70",
)

# Khớp quy tắc phân loại và SURFACE_SPECS trong pbr_materials.js
UV_SCALE_RULES: list[tuple[re.Pattern[str], float]] = [
    (re.compile(r"nuoc_song|nuocsong|nuoc_hao|mat_nuoc|water", re.I), 12.0),
    (re.compile(r"hoang_luu_ly|ngoi_ong_hoang|ngoi_hoang|luu_ly_vang|mai_hoang|thanh_luu_ly|ngoi_ong_thanh|luu_ly_xanh|gach_men_vang", re.I), 1.65),
    (re.compile(r"ngoi_liet", re.I), 1.75),
    (re.compile(r"son_son", re.I), 1.60),
    (re.compile(r"go_lim|van_lot|cua_buc_ban", re.I), 1.80),
    (re.compile(r"thep_vang|vang_hoang_gia|gam_vang", re.I), 1.50),
    (re.compile(r"dong_co|dong_patina|dong_xanh", re.I), 1.60),
    (re.compile(r"phap_lam|su_men|men_lam|men_trang|kham_sanh_su|kham_xa_cu|bup_sen_men", re.I), 1.35),
    (re.compile(r"than_cay", re.I), 1.15),
    (re.compile(r"la_cay|lacay|la_tung|la_phuong|la_lieu|la_mu_u|la_dai|cay_xanh|bonsai|hoa_", re.I), 1.60),
    (re.compile(r"co_xanh|co_doi|reu_phong", re.I), 4.50),
    (re.compile(r"gach_vo", re.I), 2.00),
    (re.compile(r"gach_bat_trang|gach_hoa", re.I), 2.10),
    (re.compile(r"da_trang", re.I), 2.30),
    (re.compile(r"da_thanh", re.I), 2.50),
    (re.compile(r"tuong_voi|voi_vua|voi_trang|mach_vua|bach_tho", re.I), 3.00),
]


def get_uv_scale(mat_name: str) -> float:
    for rx, scale in UV_SCALE_RULES:
        if rx.search(mat_name or ""):
            return scale
    return 2.00


# ==============================================================================
# Đọc / Ghi & Giải mã / Đóng gói dữ liệu glTF 2.0 (.glb)
# ==============================================================================

def read_glb(path: pathlib.Path) -> tuple[dict[str, Any], bytearray]:
    raw = path.read_bytes()
    magic, version, total_len = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f"Tệp GLB không hợp lệ: {path}")
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    if json_type != 0x4E4F534A:
        raise ValueError(f"Thiếu JSON chunk trong {path}")
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    off = 20 + json_len
    bin_data = bytearray()
    if off + 8 <= total_len:
        bin_len, bin_type = struct.unpack_from("<II", raw, off)
        if bin_type == 0x004E4942:
            bin_data = bytearray(raw[off + 8 : off + 8 + bin_len])
    return gltf, bin_data


def write_glb(path: pathlib.Path, gltf: dict[str, Any], bin_data: bytearray) -> None:
    json_bytes = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    bin_bytes = bytes(bin_data)
    pad_bin = (4 - (len(bin_bytes) % 4)) % 4
    if pad_bin:
        bin_bytes += b"\x00" * pad_bin
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    j_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    b_hdr = struct.pack("<II", len(bin_bytes), 0x004E4942)
    tmp_path = path.with_suffix(".glb.tmp")
    tmp_path.write_bytes(header + j_hdr + json_bytes + b_hdr + bin_bytes)
    tmp_path.replace(path)


def read_accessor_raw(gltf: dict[str, Any], bin_data: bytearray, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv_idx = acc.get("bufferView")
    cnt = int(acc["count"])
    n_comp = TYPE_TO_COUNT[acc["type"]]
    dt = np.dtype(COMP_TO_DTYPE[acc["componentType"]]).newbyteorder("<")
    if bv_idx is None:
        return np.zeros((cnt, n_comp) if n_comp > 1 else (cnt,), dtype=dt)
    bv = gltf["bufferViews"][bv_idx]
    off = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    stride = bv.get("byteStride")
    item_sz = dt.itemsize * n_comp
    if not stride or stride == item_sz:
        arr = np.frombuffer(bin_data, dtype=dt, count=cnt * n_comp, offset=off).copy()
        return arr.reshape((cnt, n_comp)) if n_comp > 1 else arr
    arr = np.zeros((cnt, n_comp), dtype=dt)
    for i in range(cnt):
        arr[i] = np.frombuffer(bin_data, dtype=dt, count=n_comp, offset=off + i * stride)
    return arr if n_comp > 1 else arr.reshape((cnt,))


def read_accessor_float(gltf: dict[str, Any], bin_data: bytearray, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    arr = read_accessor_raw(gltf, bin_data, acc_idx)
    if acc.get("normalized"):
        ct = acc["componentType"]
        if ct == 5121:
            return arr.astype(np.float32) / 255.0
        if ct == 5123:
            return arr.astype(np.float32) / 65535.0
        if ct == 5120:
            return np.maximum(arr.astype(np.float32) / 127.0, -1.0)
        if ct == 5122:
            return np.maximum(arr.astype(np.float32) / 32767.0, -1.0)
    return arr.astype(np.float32)


def read_indices(gltf: dict[str, Any], bin_data: bytearray, prim: dict[str, Any], vert_count: int) -> np.ndarray:
    if "indices" in prim and prim["indices"] is not None:
        return read_accessor_raw(gltf, bin_data, prim["indices"]).astype(np.int64).ravel()
    return np.arange(vert_count, dtype=np.int64)


def append_bytes_view(
    gltf: dict[str, Any], bin_data: bytearray, raw_bytes: bytes, target: int | None = None
) -> int:
    while len(bin_data) % 4 != 0:
        bin_data.append(0)
    offset = len(bin_data)
    bin_data.extend(raw_bytes)
    bv: dict[str, Any] = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw_bytes)}
    if target is not None:
        bv["target"] = target
    gltf.setdefault("bufferViews", []).append(bv)
    return len(gltf["bufferViews"]) - 1


def add_accessor(
    gltf: dict[str, Any],
    bin_data: bytearray,
    arr: np.ndarray,
    comp_type: int,
    acc_type: str,
    normalized: bool = False,
    target: int | None = None,
    with_minmax: bool = False,
) -> int:
    dt = np.dtype(COMP_TO_DTYPE[comp_type]).newbyteorder("<")
    data = np.ascontiguousarray(arr, dtype=dt)
    bv_idx = append_bytes_view(gltf, bin_data, data.tobytes(), target=target)
    acc: dict[str, Any] = {
        "bufferView": bv_idx,
        "componentType": comp_type,
        "count": int(len(data)),
        "type": acc_type,
    }
    if normalized:
        acc["normalized"] = True
    if with_minmax and len(data) > 0:
        if data.ndim == 1:
            acc["min"] = [float(np.min(data))]
            acc["max"] = [float(np.max(data))]
        else:
            acc["min"] = [float(x) for x in np.min(data, axis=0)]
            acc["max"] = [float(x) for x in np.max(data, axis=0)]
    gltf.setdefault("accessors", []).append(acc)
    return len(gltf["accessors"]) - 1


@dataclass
class PrimArrays:
    pos: np.ndarray          # (N, 3) float32
    norm: np.ndarray | None  # (N, 3) float32
    uv: np.ndarray | None    # (N, 2) float32
    col: np.ndarray | None   # (N, 4) float32 trong [0, 1]
    col_comp_type: int
    col_normalized: bool
    indices: np.ndarray      # (M*3,) int64
    material: int | None


def load_prim(gltf: dict[str, Any], bin_data: bytearray, prim: dict[str, Any]) -> PrimArrays:
    attrs = prim.get("attributes", {})
    pos = read_accessor_float(gltf, bin_data, attrs["POSITION"]).reshape(-1, 3)
    norm = (
        read_accessor_float(gltf, bin_data, attrs["NORMAL"]).reshape(-1, 3)
        if "NORMAL" in attrs
        else None
    )
    uv = (
        read_accessor_float(gltf, bin_data, attrs["TEXCOORD_0"]).reshape(-1, 2)
        if "TEXCOORD_0" in attrs
        else None
    )
    col = None
    col_ct = 5121
    col_norm = True
    if "COLOR_0" in attrs:
        ca = gltf["accessors"][attrs["COLOR_0"]]
        col_ct = int(ca["componentType"])
        col_norm = bool(ca.get("normalized", False))
        raw_c = read_accessor_float(gltf, bin_data, attrs["COLOR_0"])
        if raw_c.ndim == 2 and raw_c.shape[1] == 3:
            raw_c = np.concatenate([raw_c, np.ones((len(raw_c), 1), dtype=np.float32)], axis=1)
        col = raw_c.reshape(-1, 4)
    idx = read_indices(gltf, bin_data, prim, len(pos))
    # Cắt lẻ nếu không chia hết cho 3
    valid_len = (len(idx) // 3) * 3
    idx = idx[:valid_len]
    return PrimArrays(
        pos=pos,
        norm=norm,
        uv=uv,
        col=col,
        col_comp_type=col_ct,
        col_normalized=col_norm,
        indices=idx,
        material=prim.get("material"),
    )


def compact_prim_arrays(pa: PrimArrays) -> PrimArrays:
    """Loại bỏ đỉnh không tham gia bất kỳ tam giác nào và đánh số lại indices."""
    if len(pa.indices) == 0 or len(pa.pos) == 0:
        return PrimArrays(
            pos=np.zeros((0, 3), dtype=np.float32),
            norm=np.zeros((0, 3), dtype=np.float32) if pa.norm is not None else None,
            uv=np.zeros((0, 2), dtype=np.float32) if pa.uv is not None else None,
            col=np.zeros((0, 4), dtype=np.float32) if pa.col is not None else None,
            col_comp_type=pa.col_comp_type,
            col_normalized=pa.col_normalized,
            indices=np.zeros((0,), dtype=np.int64),
            material=pa.material,
        )
    tris = pa.indices.reshape(-1, 3)
    # Loại bỏ tam giác có chỉ số trùng nhau hoặc diện tích 0
    not_dup = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    tris = tris[not_dup]
    if len(tris) == 0:
        return compact_prim_arrays(
            PrimArrays(pa.pos, pa.norm, pa.uv, pa.col, pa.col_comp_type, pa.col_normalized, np.zeros((0,), dtype=np.int64), pa.material)
        )
    p0 = pa.pos[tris[:, 0]]
    p1 = pa.pos[tris[:, 1]]
    p2 = pa.pos[tris[:, 2]]
    cross = np.cross(p1 - p0, p2 - p0)
    area2 = np.linalg.norm(cross, axis=1)
    tris = tris[area2 > 1e-10]
    if len(tris) == 0:
        return compact_prim_arrays(
            PrimArrays(pa.pos, pa.norm, pa.uv, pa.col, pa.col_comp_type, pa.col_normalized, np.zeros((0,), dtype=np.int64), pa.material)
        )
    used, inv = np.unique(tris.ravel(), return_inverse=True)
    new_pos = np.nan_to_num(pa.pos[used], nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    new_norm = (
        np.nan_to_num(pa.norm[used], nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
        if pa.norm is not None
        else None
    )
    new_uv = (
        np.nan_to_num(pa.uv[used], nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
        if pa.uv is not None
        else None
    )
    new_col = (
        np.nan_to_num(pa.col[used], nan=1.0, posinf=1.0, neginf=0.0).astype(np.float32)
        if pa.col is not None
        else None
    )
    return PrimArrays(
        pos=new_pos,
        norm=new_norm,
        uv=new_uv,
        col=new_col,
        col_comp_type=pa.col_comp_type,
        col_normalized=pa.col_normalized,
        indices=inv.astype(np.int64),
        material=pa.material,
    )


def write_prim_arrays(gltf: dict[str, Any], bin_data: bytearray, pa: PrimArrays) -> dict[str, Any]:
    pa = compact_prim_arrays(pa)
    attrs: dict[str, int] = {}
    attrs["POSITION"] = add_accessor(
        gltf, bin_data, pa.pos, 5126, "VEC3", target=34962, with_minmax=True
    )
    if pa.norm is not None:
        attrs["NORMAL"] = add_accessor(
            gltf, bin_data, pa.norm, 5126, "VEC3", target=34962, with_minmax=False
        )
    if pa.uv is not None:
        attrs["TEXCOORD_0"] = add_accessor(
            gltf, bin_data, pa.uv, 5126, "VEC2", target=34962, with_minmax=False
        )
    if pa.col is not None:
        if pa.col_comp_type == 5121:
            col_u8 = np.clip(np.round(pa.col * 255.0), 0.0, 255.0).astype(np.uint8)
            attrs["COLOR_0"] = add_accessor(
                gltf, bin_data, col_u8, 5121, "VEC4", normalized=True, target=34962
            )
        else:
            attrs["COLOR_0"] = add_accessor(
                gltf, bin_data, pa.col.astype(np.float32), 5126, "VEC4", normalized=False, target=34962
            )
    idx_ct = 5123 if len(pa.pos) <= 65534 else 5125
    idx_acc = add_accessor(
        gltf, bin_data, pa.indices, idx_ct, "SCALAR", target=34963
    )
    out: dict[str, Any] = {"attributes": attrs, "indices": idx_acc, "mode": 4}
    if pa.material is not None:
        out["material"] = pa.material
    return out


# ==============================================================================
# Phép biến đổi Scene Graph
# ==============================================================================

def node_local_matrix(nd: dict[str, Any]) -> np.ndarray:
    if "matrix" in nd:
        return np.array(nd["matrix"], dtype=np.float64).reshape(4, 4).T
    t = np.array(nd.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64)
    r = np.array(nd.get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=np.float64)
    s = np.array(nd.get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
    nrm = np.linalg.norm(r)
    if nrm > 1e-12:
        r = r / nrm
    else:
        r = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    x, y, z, w = r
    rot = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )
    mat = np.eye(4, dtype=np.float64)
    mat[:3, :3] = rot * s[None, :]
    mat[:3, 3] = t
    return mat


def compute_world_matrices(gltf: dict[str, Any]) -> tuple[list[np.ndarray], set[int]]:
    nodes = gltf.get("nodes", [])
    mats = [np.eye(4, dtype=np.float64) for _ in nodes]
    roots: list[int] = []
    for sc in gltf.get("scenes", []):
        roots.extend(sc.get("nodes", []))
    if not roots and nodes:
        roots = [gltf.get("scene", 0)]
    reachable: set[int] = set()
    q: deque[int] = deque()
    for r in roots:
        if 0 <= r < len(nodes) and r not in reachable:
            reachable.add(r)
            mats[r] = node_local_matrix(nodes[r])
            q.append(r)
    while q:
        u = q.popleft()
        for c in nodes[u].get("children", []):
            if 0 <= c < len(nodes) and c not in reachable:
                reachable.add(c)
                mats[c] = mats[u] @ node_local_matrix(nodes[c])
                q.append(c)
    return mats, reachable


def find_or_create_material(
    gltf: dict[str, Any],
    name: str,
    base_color: list[float],
    roughness: float,
    metallic: float = 0.0,
    double_sided: bool = False,
) -> int:
    mats = gltf.setdefault("materials", [])
    for idx, m in enumerate(mats):
        if m.get("name") == name:
            pbr = m.setdefault("pbrMetallicRoughness", {})
            pbr["baseColorFactor"] = base_color
            pbr["roughnessFactor"] = roughness
            pbr["metallicFactor"] = metallic
            if double_sided:
                m["doubleSided"] = True
            return idx
    mat_def: dict[str, Any] = {
        "name": name,
        "pbrMetallicRoughness": {
            "baseColorFactor": base_color,
            "metallicFactor": metallic,
            "roughnessFactor": roughness,
        },
    }
    if double_sided:
        mat_def["doubleSided"] = True
    mats.append(mat_def)
    return len(mats) - 1


def ensure_root_node_for_append(gltf: dict[str, Any]) -> list[int]:
    if not gltf.get("scenes"):
        gltf["scenes"] = [{"nodes": []}]
        gltf["scene"] = 0
    sc_idx = int(gltf.get("scene", 0))
    return gltf["scenes"][sc_idx].setdefault("nodes", [])


# ==============================================================================
# Gỡ tượng mốc đo QA (T01..T06)
# ==============================================================================

def remove_qa_nodes(gltf: dict[str, Any]) -> int:
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    qa_mesh_ids: set[int] = set()
    for mi, m in enumerate(meshes):
        mname = (m.get("name") or "").lower()
        if any(s in mname for s in QA_SUBSTRINGS):
            qa_mesh_ids.add(mi)

    qa_node_ids: set[int] = set()
    for ni, nd in enumerate(nodes):
        nname = (nd.get("name") or "").lower()
        if any(s in nname for s in QA_SUBSTRINGS) or nd.get("mesh") in qa_mesh_ids:
            qa_node_ids.add(ni)

    if not qa_node_ids:
        return 0
    for sc in gltf.get("scenes", []):
        if "nodes" in sc:
            sc["nodes"] = [n for n in sc["nodes"] if n not in qa_node_ids]
    for nd in nodes:
        if "children" in nd:
            nd["children"] = [c for c in nd["children"] if c not in qa_node_ids]
    return len(qa_node_ids)


# ==============================================================================
# Cắt gọn đa giác 2D trên hộp XZ (Sutherland-Hodgman)
# ==============================================================================

def _clip_poly_plane(
    poly: list[tuple[np.ndarray, np.ndarray | None, np.ndarray | None, np.ndarray | None]],
    axis: int,
    bound: float,
    keep_ge: bool,
) -> list[tuple[np.ndarray, np.ndarray | None, np.ndarray | None, np.ndarray | None]]:
    if not poly:
        return []
    out = []
    n = len(poly)
    for i in range(n):
        cur = poly[i]
        nxt = poly[(i + 1) % n]
        dc = (cur[0][axis] - bound) if keep_ge else (bound - cur[0][axis])
        dn = (nxt[0][axis] - bound) if keep_ge else (bound - nxt[0][axis])
        in_c = dc >= -1e-7
        in_n = dn >= -1e-7
        if in_c:
            out.append(cur)
        if in_c != in_n:
            denom = dc - dn
            t = 0.0 if abs(denom) < 1e-12 else float(np.clip(dc / denom, 0.0, 1.0))
            pos = cur[0] + t * (nxt[0] - cur[0])
            pos[axis] = bound
            nrm = None
            if cur[1] is not None and nxt[1] is not None:
                v = cur[1] + t * (nxt[1] - cur[1])
                ln = float(np.linalg.norm(v))
                nrm = (v / ln) if ln > 1e-9 else cur[1].copy()
            uv = (cur[2] + t * (nxt[2] - cur[2])) if (cur[2] is not None and nxt[2] is not None) else None
            col = (cur[3] + t * (nxt[3] - cur[3])) if (cur[3] is not None and nxt[3] is not None) else None
            out.append((pos.astype(np.float32), nrm, uv, col))
    return out


def clip_prim_to_world_xz_box(
    pa: PrimArrays,
    world_mat: np.ndarray,
    xmin: float,
    xmax: float,
    zmin: float,
    zmax: float,
) -> tuple[PrimArrays, int]:
    """Cắt toàn bộ tam giác của primitive về hộp world XZ [xmin, xmax] x [zmin, zmax]."""
    if len(pa.indices) == 0 or len(pa.pos) == 0:
        return pa, 0
    rot = world_mat[:3, :3]
    trans = world_mat[:3, 3]
    inv_mat = np.linalg.inv(world_mat)
    inv_rot = inv_mat[:3, :3]
    inv_trans = inv_mat[:3, 3]
    # Normal transform = (inv_rot)^T -> khi biến đổi từ world về local lại dùng rot^T
    w_pos = (rot @ pa.pos.T).T + trans
    if (
        w_pos[:, 0].min() >= xmin - 1e-5
        and w_pos[:, 0].max() <= xmax + 1e-5
        and w_pos[:, 2].min() >= zmin - 1e-5
        and w_pos[:, 2].max() <= zmax + 1e-5
    ):
        return pa, 0

    tris = pa.indices.reshape(-1, 3)
    p0 = w_pos[tris[:, 0]]
    p1 = w_pos[tris[:, 1]]
    p2 = w_pos[tris[:, 2]]
    tri_xmin = np.minimum(np.minimum(p0[:, 0], p1[:, 0]), p2[:, 0])
    tri_xmax = np.maximum(np.maximum(p0[:, 0], p1[:, 0]), p2[:, 0])
    tri_zmin = np.minimum(np.minimum(p0[:, 2], p1[:, 2]), p2[:, 2])
    tri_zmax = np.maximum(np.maximum(p0[:, 2], p1[:, 2]), p2[:, 2])

    outside = (tri_xmax < xmin + 1e-6) | (tri_xmin > xmax - 1e-6) | (tri_zmax < zmin + 1e-6) | (tri_zmin > zmax - 1e-6)
    inside = (tri_xmin >= xmin - 1e-6) & (tri_xmax <= xmax + 1e-6) & (tri_zmin >= zmin - 1e-6) & (tri_zmax <= zmax + 1e-6)
    need_clip = ~(outside | inside)

    # Giữ nguyên tam giác inside, cắt các tam giác need_clip
    kept_tris = tris[inside]
    clipped_count = int(np.sum(outside) + np.sum(need_clip))

    extra_pos: list[np.ndarray] = []
    extra_norm: list[np.ndarray] = []
    extra_uv: list[np.ndarray] = []
    extra_col: list[np.ndarray] = []
    extra_tris: list[tuple[int, int, int]] = []
    base_idx = len(pa.pos)

    w_norm = None
    if pa.norm is not None:
        # Normal world
        nmat = np.linalg.inv(rot).T
        w_norm = (nmat @ pa.norm.T).T
        ln = np.linalg.norm(w_norm, axis=1, keepdims=True)
        w_norm = np.where(ln > 1e-9, w_norm / np.maximum(ln, 1e-9), np.array([0.0, 1.0, 0.0], dtype=np.float32))

    for ti in np.flatnonzero(need_clip):
        a, b, c = int(tris[ti, 0]), int(tris[ti, 1]), int(tris[ti, 2])
        poly = []
        for vi in (a, b, c):
            poly.append(
                (
                    w_pos[vi].astype(np.float32).copy(),
                    w_norm[vi].astype(np.float32).copy() if w_norm is not None else None,
                    pa.uv[vi].astype(np.float32).copy() if pa.uv is not None else None,
                    pa.col[vi].astype(np.float32).copy() if pa.col is not None else None,
                )
            )
        poly = _clip_poly_plane(poly, 0, xmin, True)
        poly = _clip_poly_plane(poly, 0, xmax, False)
        poly = _clip_poly_plane(poly, 2, zmin, True)
        poly = _clip_poly_plane(poly, 2, zmax, False)
        if len(poly) < 3:
            continue
        # Loại bỏ đỉnh sát trùng
        clean_poly = [poly[0]]
        for item in poly[1:]:
            if np.linalg.norm(item[0] - clean_poly[-1][0]) > 1e-5:
                clean_poly.append(item)
        if len(clean_poly) >= 3 and np.linalg.norm(clean_poly[-1][0] - clean_poly[0][0]) <= 1e-5:
            clean_poly.pop()
        if len(clean_poly) < 3:
            continue

        start_v = base_idx + len(extra_pos)
        for wp, wn, wuv, wcol in clean_poly:
            lp = (inv_rot @ wp) + inv_trans
            extra_pos.append(lp.astype(np.float32))
            if pa.norm is not None and wn is not None:
                lnorm = rot.T @ wn
                nlen = float(np.linalg.norm(lnorm))
                extra_norm.append((lnorm / nlen if nlen > 1e-9 else np.array([0, 1, 0], dtype=np.float32)).astype(np.float32))
            if pa.uv is not None and wuv is not None:
                extra_uv.append(wuv.astype(np.float32))
            if pa.col is not None and wcol is not None:
                extra_col.append(wcol.astype(np.float32))
        for k in range(1, len(clean_poly) - 1):
            tri_pts = [clean_poly[0][0], clean_poly[k][0], clean_poly[k + 1][0]]
            if np.linalg.norm(np.cross(tri_pts[1] - tri_pts[0], tri_pts[2] - tri_pts[0])) > 1e-8:
                extra_tris.append((start_v, start_v + k, start_v + k + 1))

    new_pos = np.vstack([pa.pos, np.array(extra_pos, dtype=np.float32)]) if extra_pos else pa.pos
    new_norm = (
        np.vstack([pa.norm, np.array(extra_norm, dtype=np.float32)])
        if (pa.norm is not None and extra_norm)
        else pa.norm
    )
    new_uv = (
        np.vstack([pa.uv, np.array(extra_uv, dtype=np.float32)])
        if (pa.uv is not None and extra_uv)
        else pa.uv
    )
    new_col = (
        np.vstack([pa.col, np.array(extra_col, dtype=np.float32)])
        if (pa.col is not None and extra_col)
        else pa.col
    )
    if extra_tris:
        new_tris = np.vstack([kept_tris, np.array(extra_tris, dtype=np.int64)])
    else:
        new_tris = kept_tris
    out_pa = compact_prim_arrays(
        PrimArrays(
            pos=new_pos,
            norm=new_norm,
            uv=new_uv,
            col=new_col,
            col_comp_type=pa.col_comp_type,
            col_normalized=pa.col_normalized,
            indices=new_tris.ravel(),
            material=pa.material,
        )
    )
    return out_pa, clipped_count


# ==============================================================================
# Phân tách Connected Component theo đỉnh & lưới hình học mẫu (Sen + Cây)
# ==============================================================================

def find_connected_components(pos_count: int, tris: np.ndarray) -> dict[int, list[int]]:
    parent = list(range(pos_count))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b, c in tris:
        ia, ib, ic = int(a), int(b), int(c)
        union(ia, ib)
        union(ib, ic)

    groups: dict[int, list[int]] = defaultdict(list)
    for ti, (a, _, _) in enumerate(tris):
        groups[find(int(a))].append(ti)
    return groups


class MeshBuilder:
    """Bộ dựng hình học sạch theo primitive, bảo đảm winding thuận chiều & UV mét thực."""

    def __init__(self) -> None:
        self.pos: list[list[float]] = []
        self.norm: list[list[float]] = []
        self.uv: list[list[float]] = []
        self.col: list[list[float]] = []
        self.tris: list[tuple[int, int, int]] = []

    def add_vertex(
        self,
        p: np.ndarray | list[float],
        n: np.ndarray | list[float],
        uv: tuple[float, float],
        col: list[float] | None = None,
    ) -> int:
        ln = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
        nn = [n[0] / ln, n[1] / ln, n[2] / ln] if ln > 1e-9 else [0.0, 1.0, 0.0]
        self.pos.append([float(p[0]), float(p[1]), float(p[2])])
        self.norm.append(nn)
        self.uv.append([float(uv[0]), float(uv[1])])
        self.col.append(col if col is not None else [1.0, 1.0, 1.0, 1.0])
        return len(self.pos) - 1

    def add_tri(self, i0: int, i1: int, i2: int, auto_align_to_norm: bool = True) -> None:
        p0 = np.array(self.pos[i0], dtype=np.float64)
        p1 = np.array(self.pos[i1], dtype=np.float64)
        p2 = np.array(self.pos[i2], dtype=np.float64)
        fn = np.cross(p1 - p0, p2 - p0)
        if np.linalg.norm(fn) < 1e-11:
            return
        if auto_align_to_norm:
            vn = (
                np.array(self.norm[i0], dtype=np.float64)
                + np.array(self.norm[i1], dtype=np.float64)
                + np.array(self.norm[i2], dtype=np.float64)
            )
            if float(np.dot(fn, vn)) < 0.0:
                i1, i2 = i2, i1
        self.tris.append((i0, i1, i2))

    def add_quad(self, a: int, b: int, c: int, d: int, auto_align: bool = True) -> None:
        self.add_tri(a, b, c, auto_align)
        self.add_tri(a, c, d, auto_align)

    def add_tapered_branch(
        self,
        pts: list[tuple[float, float, float, float]],
        sides: int = 7,
        uv_scale: float = 1.15,
    ) -> None:
        """Tạo thân/cành gỗ từ chuỗi điểm (x, y, z, radius)."""
        rings: list[list[int]] = []
        acc_len = 0.0
        for ri, (px, py, pz, r) in enumerate(pts):
            center = np.array([px, py, pz], dtype=np.float64)
            if ri == 0:
                tang = np.array(pts[1][:3]) - center
            elif ri == len(pts) - 1:
                tang = center - np.array(pts[-2][:3])
                acc_len += float(np.linalg.norm(tang))
            else:
                tang = np.array(pts[ri + 1][:3]) - np.array(pts[ri - 1][:3])
                acc_len += float(np.linalg.norm(center - np.array(pts[ri - 1][:3])))
            tn = float(np.linalg.norm(tang))
            t_dir = tang / tn if tn > 1e-8 else np.array([0.0, 1.0, 0.0])
            ref = np.array([1.0, 0.0, 0.0]) if abs(t_dir[0]) < 0.85 else np.array([0.0, 0.0, 1.0])
            u_ax = np.cross(t_dir, ref)
            u_ax /= max(float(np.linalg.norm(u_ax)), 1e-8)
            v_ax = np.cross(t_dir, u_ax)
            v_ax /= max(float(np.linalg.norm(v_ax)), 1e-8)

            ao = min(1.0, 0.62 + 0.14 * ri)
            ring_ids = []
            for s in range(sides):
                ang = 2.0 * math.pi * s / sides
                radial = math.cos(ang) * u_ax + math.sin(ang) * v_ax
                p = center + r * radial
                vi = self.add_vertex(
                    p,
                    radial,
                    (s / sides, acc_len / uv_scale),
                    [ao, ao, ao, 1.0],
                )
                ring_ids.append(vi)
            rings.append(ring_ids)

        for r_i in range(len(rings) - 1):
            r0, r1 = rings[r_i], rings[r_i + 1]
            for s in range(sides):
                sn = (s + 1) % sides
                self.add_quad(r0[s], r0[sn], r1[sn], r1[s], auto_align=True)

        # Nắp đỉnh kín để không hở nếu nhìn từ trên xuống
        top_c = np.array(pts[-1][:3], dtype=np.float64)
        top_dir = np.array(pts[-1][:3]) - np.array(pts[-2][:3])
        dn = float(np.linalg.norm(top_dir))
        t_up = top_dir / dn if dn > 1e-8 else np.array([0.0, 1.0, 0.0])
        top_v = self.add_vertex(top_c + 0.01 * t_up, t_up, (0.5, acc_len / uv_scale), [0.85, 0.85, 0.85, 1.0])
        last_r = rings[-1]
        for s in range(sides):
            self.add_tri(last_r[s], last_r[(s + 1) % sides], top_v, auto_align_to_norm=True)

    def add_organic_blob(
        self,
        center: tuple[float, float, float],
        radii: tuple[float, float, float],
        seed: int,
        lon_segs: int = 8,
        lat_segs: int = 5,
        uv_scale: float = 1.6,
        ao_base: float = 0.82,
    ) -> None:
        """Tạo chùm lá cầu méo hữu cơ, không dùng nón hay đĩa úp."""
        cx, cy, cz = center
        rx, ry, rz = radii
        rng = np.random.default_rng(seed)
        ph1, ph2, ph3 = rng.uniform(0, 2 * math.pi, size=3)

        def deform(dx: float, dy: float, dz: float) -> tuple[np.ndarray, float]:
            wobble = (
                1.0
                + 0.14 * math.sin(3.0 * dx + 2.0 * dz + ph1)
                + 0.11 * math.cos(3.0 * dy - 2.0 * dx + ph2)
                + 0.08 * math.sin(4.0 * dz + ph3)
            )
            px = cx + dx * rx * wobble
            py = cy + dy * ry * wobble
            pz = cz + dz * rz * wobble
            return np.array([px, py, pz], dtype=np.float64), wobble

        p_bot, _ = deform(0.0, -1.0, 0.0)
        p_top, _ = deform(0.0, 1.0, 0.0)
        bot_v = self.add_vertex(p_bot, [0.0, -1.0, 0.0], (0.5, 0.0), [ao_base * 0.72] * 3 + [1.0])
        top_v = self.add_vertex(p_top, [0.0, 1.0, 0.0], (0.5, 1.0), [min(1.0, ao_base + 0.12)] * 3 + [1.0])

        rings: list[list[int]] = []
        for la in range(1, lat_segs):
            phi = -math.pi * 0.5 + math.pi * (la / lat_segs)
            cphi, sphi = math.cos(phi), math.sin(phi)
            ao = min(1.0, ao_base * (0.78 + 0.25 * (sphi + 1.0) * 0.5))
            row = []
            for lo in range(lon_segs):
                th = 2.0 * math.pi * lo / lon_segs
                dx, dy, dz = cphi * math.cos(th), sphi, cphi * math.sin(th)
                pt, _ = deform(dx, dy, dz)
                n_vec = np.array([dx / max(rx, 1e-4), dy / max(ry, 1e-4), dz / max(rz, 1e-4)])
                vi = self.add_vertex(pt, n_vec, (lo / lon_segs, la / lat_segs * 2.0 / uv_scale), [ao, ao, ao, 1.0])
                row.append(vi)
            rings.append(row)

        for lo in range(lon_segs):
            ln = (lo + 1) % lon_segs
            self.add_tri(bot_v, rings[0][ln], rings[0][lo], auto_align_to_norm=True)
            self.add_tri(top_v, rings[-1][lo], rings[-1][ln], auto_align_to_norm=True)
        for la in range(len(rings) - 1):
            r0, r1 = rings[la], rings[la + 1]
            for lo in range(lon_segs):
                ln = (lo + 1) % lon_segs
                self.add_quad(r0[lo], r0[ln], r1[ln], r1[lo], auto_align=True)

    def to_prim_arrays(self, material_idx: int) -> PrimArrays:
        return PrimArrays(
            pos=np.array(self.pos, dtype=np.float32),
            norm=np.array(self.norm, dtype=np.float32),
            uv=np.array(self.uv, dtype=np.float32),
            col=np.array(self.col, dtype=np.float32),
            col_comp_type=5121,
            col_normalized=True,
            indices=np.array(self.tris, dtype=np.int64).ravel(),
            material=material_idx,
        )


def build_realistic_lotus_cluster_prims(mat_leaf_idx: int, mat_flower_idx: int) -> list[PrimArrays]:
    """
    Điêu khắc cụm sen thật (~560 tris):
    - 4 lá sen đĩa mỏng sát mặt nước có rãnh khuyết chữ V đặc trưng, gợn sóng 14 múi (tuyệt đối không có chân cao lơ lửng).
    - 2 hoa sen nở 2 tầng cánh cong khum nhọn đầu xếp so le + 1 nụ sen thuôn thanh thoát.
    Kích thước vừa vặn với scale node của T03 (~1.0 -> bán kính cụm ~1.55m).
    """
    b_leaf = MeshBuilder()
    b_flower = MeshBuilder()

    # 4 lá sen tỏa quanh tâm ở cao độ sát mặt nước y = 0.04..0.11m
    leaves_spec = [
        (0.00, 0.055, 0.00, 0.62, 0.35, 0.04),
        (-0.88, 0.065, -0.52, 0.56, 2.15, -0.05),
        (0.84, 0.060, -0.58, 0.54, 4.10, 0.05),
        (0.18, 0.075, 0.92, 0.48, 5.40, -0.04),
    ]
    n_ang = 16
    notch_half = 0.28  # rãnh khuyết chữ V ~32 độ
    for lx, ly, lz, rad, rot_y, tilt in leaves_spec:
        c_ry, s_ry = math.cos(rot_y), math.sin(rot_y)

        def to_world_leaf(dx: float, dy: float, dz: float) -> tuple[float, float, float]:
            # Nghiêng nhẹ quanh trục X cục bộ rồi xoay Y
            dy_t = dy + dx * tilt
            wx = lx + dx * c_ry - dz * s_ry
            wz = lz + dx * s_ry + dz * c_ry
            return wx, ly + dy_t, wz

        center_pt = to_world_leaf(0.0, -0.012, 0.0)
        c_idx = b_leaf.add_vertex(center_pt, [0.0, 1.0, 0.0], (0.5, 0.5), [0.68, 0.72, 0.65, 1.0])

        # Hai vòng đồng tâm từ góc +notch_half đến (2*pi - notch_half)
        ring_mid: list[int] = []
        ring_out: list[int] = []
        for s in range(n_ang + 1):
            frac = s / n_ang
            ang = notch_half + frac * (2.0 * math.pi - 2.0 * notch_half)
            wave = math.sin(14.0 * ang) * 0.018
            # Vòng giữa (52% bán kính) lõm nhẹ giữ giọt nước
            rm = rad * 0.52
            mx_l, mz_l = rm * math.cos(ang), rm * math.sin(ang)
            my_l = -0.004 + 0.008 * math.sin(7.0 * ang)
            pm = to_world_leaf(mx_l, my_l, mz_l)
            ring_mid.append(
                b_leaf.add_vertex(pm, [0.0, 1.0, 0.0], (0.5 + 0.26 * math.cos(ang), 0.5 + 0.26 * math.sin(ang)), [0.82, 0.86, 0.78, 1.0])
            )
            # Vòng ngoài gợn sóng và hơi vểnh mép
            ro = rad * (0.96 + 0.04 * math.sin(5.0 * ang))
            ox_l, oz_l = ro * math.cos(ang), ro * math.sin(ang)
            oy_l = 0.018 + wave
            po = to_world_leaf(ox_l, oy_l, oz_l)
            n_up = [-0.15 * math.cos(ang), 1.0, -0.15 * math.sin(ang)]
            ring_out.append(
                b_leaf.add_vertex(po, n_up, (0.5 + 0.49 * math.cos(ang), 0.5 + 0.49 * math.sin(ang)), [0.95, 0.98, 0.90, 1.0])
            )

        for s in range(n_ang):
            b_leaf.add_tri(c_idx, ring_mid[s + 1], ring_mid[s], auto_align_to_norm=True)
            b_leaf.add_quad(ring_mid[s], ring_mid[s + 1], ring_out[s + 1], ring_out[s], auto_align=True)

        # Cuống ngắn sát mặt nước (y=-0.04 -> ly), đường kính mảnh 0.018m không bao giờ nhô cao khỏi lá
        b_leaf.add_tapered_branch([(lx, -0.04, lz, 0.014), (lx, ly - 0.005, lz, 0.009)], sides=5, uv_scale=0.5)

    # 2 hoa sen nở (2 tầng cánh 6 ngoài + 5 trong xếp so le, mỗi cánh nhọn đầu cong khum)
    def add_lotus_flower(fx: float, fz: float, top_y: float, scale: float, yaw_off: float) -> None:
        # Cuống hoa thanh thoát từ mặt nước y=-0.02 lên đài hoa top_y
        b_leaf.add_tapered_branch(
            [(fx, -0.03, fz, 0.015 * scale), (fx + 0.02 * scale, top_y * 0.55, fz, 0.012 * scale), (fx, top_y, fz, 0.014 * scale)],
            sides=5,
            uv_scale=0.5,
        )
        # 2 tầng cánh: tầng ngoài xòe rộng, tầng trong khum đứng
        layers = [
            (6, 0.0, 0.24 * scale, 0.20 * scale, 0.95),
            (5, math.pi / 6.0, 0.19 * scale, 0.22 * scale, 0.48),
        ]
        for n_petals, ang_off, w_rad, h_len, tilt_out in layers:
            for pi in range(n_petals):
                a = yaw_off + ang_off + 2.0 * math.pi * pi / n_petals
                ca, sa = math.cos(a), math.sin(a)
                # Gốc cánh, 2 điểm hông vòng bụng, mũi nhọn vươn lên
                p_base = [fx + 0.03 * scale * ca, top_y, fz + 0.03 * scale * sa]
                tx, tz = -sa, ca  # tiếp tuyến
                r_mid = 0.08 * scale + 0.11 * scale * tilt_out
                y_mid = top_y + 0.48 * h_len
                w_half = 0.38 * w_rad
                p_l = [fx + r_mid * ca - w_half * tx, y_mid, fz + r_mid * sa - w_half * tz]
                p_r = [fx + r_mid * ca + w_half * tx, y_mid, fz + r_mid * sa + w_half * tz]
                p_c = [fx + (r_mid * 0.92) * ca, y_mid - 0.02 * scale, fz + (r_mid * 0.92) * sa]
                r_tip = 0.06 * scale + 0.17 * scale * tilt_out
                p_tip = [fx + r_tip * ca, top_y + h_len, fz + r_tip * sa]

                n_out = [ca * 0.75, 0.65, sa * 0.75]
                ib = b_flower.add_vertex(p_base, n_out, (0.5, 0.0), [0.76, 0.76, 0.76, 1.0])
                il = b_flower.add_vertex(p_l, n_out, (0.0, 0.5), [0.92, 0.90, 0.92, 1.0])
                ic = b_flower.add_vertex(p_c, n_out, (0.5, 0.5), [0.95, 0.92, 0.95, 1.0])
                ir = b_flower.add_vertex(p_r, n_out, (1.0, 0.5), [0.92, 0.90, 0.92, 1.0])
                it = b_flower.add_vertex(p_tip, [ca * 0.55, 0.85, sa * 0.55], (0.5, 1.0), [1.0, 0.98, 1.0, 1.0])

                b_flower.add_tri(ib, il, ic, auto_align_to_norm=True)
                b_flower.add_tri(ib, ic, ir, auto_align_to_norm=True)
                b_flower.add_tri(il, it, ic, auto_align_to_norm=True)
                b_flower.add_tri(ic, it, ir, auto_align_to_norm=True)

    add_lotus_flower(-0.34, 0.24, 0.24, 1.05, 0.2)
    add_lotus_flower(0.46, -0.18, 0.20, 0.90, 1.1)

    # 1 nụ sen thuôn nhọn (y=0.19..0.34)
    bx, bz, by = -0.08, -0.45, 0.19
    b_leaf.add_tapered_branch([(bx, -0.03, bz, 0.012), (bx, by, bz, 0.010)], sides=5, uv_scale=0.5)
    b_flower.add_organic_blob((bx, by + 0.085, bz), (0.055, 0.095, 0.055), seed=1880, lon_segs=6, lat_segs=4, uv_scale=1.0, ao_base=0.92)

    return [b_leaf.to_prim_arrays(mat_leaf_idx), b_flower.to_prim_arrays(mat_flower_idx)]


def build_organic_tree_prims(
    mat_bark_idx: int,
    mat_leaf_idx: int,
    height_m: float,
    spread_m: float,
    seed: int,
    n_blobs: int = 9,
    mat_flower_idx: int | None = None,
    with_stone_base: bool = False,
    mat_stone_idx: int | None = None,
) -> list[PrimArrays]:
    """
    Điêu khắc cây hữu cơ: thân cành gỗ nâu tự nhiên uốn nhẹ + 7..11 chùm cầu méo bất đối xứng xếp tầng.
    Không dùng nón bát úp, không thân trắng xám.
    """
    rng = np.random.default_rng(seed)
    b_bark = MeshBuilder()
    b_leaf = MeshBuilder()
    prims: list[PrimArrays] = []

    z_start = 0.0
    if with_stone_base and mat_stone_idx is not None:
        b_stone = MeshBuilder()
        # Bồn đá xanh bát giác thấp ở gốc cây Tùng Bách (y=0..0.26)
        sides = 8
        r_b, r_t = 0.72, 0.65
        h_s = 0.26
        c_top = b_stone.add_vertex([0.0, h_s, 0.0], [0.0, 1.0, 0.0], (0.5, 0.5), [0.85, 0.85, 0.85, 1.0])
        ring_b = []
        ring_t = []
        for s in range(sides):
            a = 2.0 * math.pi * s / sides
            ca, sa = math.cos(a), math.sin(a)
            ring_b.append(b_stone.add_vertex([r_b * ca, 0.0, r_b * sa], [ca, 0.0, sa], (s / sides, 0.0), [0.68, 0.68, 0.68, 1.0]))
            ring_t.append(b_stone.add_vertex([r_t * ca, h_s, r_t * sa], [ca, 0.35, sa], (s / sides, 0.26 / 2.5), [0.92, 0.92, 0.92, 1.0]))
        for s in range(sides):
            sn = (s + 1) % sides
            b_stone.add_quad(ring_b[s], ring_b[sn], ring_t[sn], ring_t[s], auto_align=True)
            b_stone.add_tri(c_top, ring_t[sn], ring_t[s], auto_align_to_norm=True)
        prims.append(b_stone.to_prim_arrays(mat_stone_idx))
        z_start = 0.22

    # Thân chính hơi uốn cong tự nhiên
    lean_x = float(rng.uniform(-0.18, 0.18)) * spread_m * 0.25
    lean_z = float(rng.uniform(-0.18, 0.18)) * spread_m * 0.25
    r_base = max(0.14, min(0.32, height_m * 0.042))
    fork_y = z_start + (height_m - z_start) * 0.44
    trunk_pts = [
        (0.0, z_start - 0.04, 0.0, r_base * 1.18),
        (lean_x * 0.35, z_start + (fork_y - z_start) * 0.5, lean_z * 0.35, r_base * 0.86),
        (lean_x, fork_y, lean_z, r_base * 0.68),
        (lean_x * 1.15, z_start + (height_m - z_start) * 0.72, lean_z * 0.9, r_base * 0.36),
    ]
    b_bark.add_tapered_branch(trunk_pts, sides=7, uv_scale=1.15)

    # 4 nhánh cành vươn ra các hướng khác nhau
    n_branches = 4
    branch_tips: list[tuple[float, float, float]] = []
    for bi in range(n_branches):
        ang = 2.0 * math.pi * bi / n_branches + float(rng.uniform(-0.35, 0.35))
        b_len = spread_m * float(rng.uniform(0.42, 0.62))
        y_attach = fork_y + (height_m - fork_y) * float(rng.uniform(0.0, 0.38))
        y_tip = y_attach + (height_m - fork_y) * float(rng.uniform(0.32, 0.68))
        bx0, bz0 = lean_x * 0.95, lean_z * 0.95
        bx1 = bx0 + math.cos(ang) * b_len * 0.55
        bz1 = bz0 + math.sin(ang) * b_len * 0.55
        bx2 = bx0 + math.cos(ang) * b_len
        bz2 = bz0 + math.sin(ang) * b_len
        b_bark.add_tapered_branch(
            [
                (bx0, y_attach, bz0, r_base * 0.52),
                (bx1, (y_attach + y_tip) * 0.52, bz1, r_base * 0.32),
                (bx2, y_tip, bz2, r_base * 0.14),
            ],
            sides=5,
            uv_scale=1.15,
        )
        branch_tips.append((bx2, y_tip, bz2))

    # Tán lá 7..11 chùm cầu méo hữu cơ xếp tầng bất đối xứng
    # Chùm đặt quanh các đầu cành + đỉnh ngọn + tầng giữa
    blob_specs: list[tuple[float, float, float, float, float, float]] = []
    for bi, (tx, ty, tz) in enumerate(branch_tips):
        rx = spread_m * float(rng.uniform(0.34, 0.48))
        ry = height_m * float(rng.uniform(0.14, 0.21))
        rz = spread_m * float(rng.uniform(0.34, 0.48))
        blob_specs.append((tx, ty + ry * 0.35, tz, rx, ry, rz))

    # Các chùm tầng trên & chùm đệm xen kẽ tạo dáng bất đối xứng tự nhiên
    n_extra = max(3, n_blobs - len(branch_tips))
    for ei in range(n_extra):
        t_frac = (ei + 0.5) / n_extra
        ang = ei * 2.39996 + float(rng.uniform(-0.3, 0.3))
        if ei == n_extra - 1:
            # Chùm đỉnh ngọn hơi lệch tâm
            bx = lean_x * 1.1 + float(rng.uniform(-0.22, 0.22)) * spread_m
            bz = lean_z * 0.9 + float(rng.uniform(-0.22, 0.22)) * spread_m
            by = height_m - height_m * 0.14
            rx = spread_m * float(rng.uniform(0.38, 0.50))
            ry = height_m * float(rng.uniform(0.16, 0.22))
            rz = spread_m * float(rng.uniform(0.38, 0.50))
        else:
            rad_off = spread_m * float(rng.uniform(0.20, 0.48)) * (1.0 - 0.45 * t_frac)
            bx = lean_x + math.cos(ang) * rad_off
            bz = lean_z + math.sin(ang) * rad_off
            by = fork_y + (height_m - fork_y) * (0.45 + 0.42 * t_frac)
            rx = spread_m * float(rng.uniform(0.32, 0.46))
            ry = height_m * float(rng.uniform(0.13, 0.20))
            rz = spread_m * float(rng.uniform(0.32, 0.46))
        blob_specs.append((bx, by, bz, rx, ry, rz))

    for bi, (cx, cy, cz, rx, ry, rz) in enumerate(blob_specs):
        b_leaf.add_organic_blob(
            (cx, cy, cz),
            (rx, ry, rz),
            seed=seed * 31 + bi + 7,
            lon_segs=8,
            lat_segs=5,
            uv_scale=1.6,
            ao_base=0.76 + 0.04 * (bi % 4),
        )

    prims.append(b_bark.to_prim_arrays(mat_bark_idx))
    prims.append(b_leaf.to_prim_arrays(mat_leaf_idx))

    if mat_flower_idx is not None:
        b_fl = MeshBuilder()
        # 5 cụm hoa phượng đỏ lấm tấm nổi nhẹ ở mặt ngoài tầng tán trên
        for fi in range(min(5, len(blob_specs))):
            cx, cy, cz, rx, ry, rz = blob_specs[-1 - fi]
            b_fl.add_organic_blob(
                (cx + 0.18 * rx, cy + 0.35 * ry, cz - 0.15 * rz),
                (rx * 0.52, ry * 0.46, rz * 0.52),
                seed=seed * 97 + fi,
                lon_segs=6,
                lat_segs=4,
                uv_scale=1.6,
                ao_base=0.92,
            )
        prims.append(b_fl.to_prim_arrays(mat_flower_idx))

    return prims


# ==============================================================================
# Xử lý đặc thù T01 & T03
# ==============================================================================

def process_t01_overhangs_and_layers(
    gltf: dict[str, Any], bin_data: bytearray, dimensions: dict[str, Any]
) -> dict[str, Any]:
    """
    1) Cắt gọn toàn bộ khối chồm khỏi biên T01: x ∈ [-99.95, 99.95], z ∈ [-109.45, 109.45].
    2) Gỡ các mảnh cổng Quảng Đức / Thể Nhơn ở ngoài |x| > 99.95, dịch lan can rìa -100.01 vào trong.
    3) Tách cao độ M[78] (Bắc Hào y=-0.15, Nam Hào y=-1.70), vá M[8].p2 mặt nước hào đủ 2 tam giác y=-1.50,
       và tách nhẹ các lớp phẳng y=0.00..0.04 để chống Z-fighting.
    """
    half_w = float(dimensions["width"]) * 0.5
    half_d = float(dimensions["depth"]) * 0.5
    xmin = -half_w + 0.05  # -99.95
    xmax = half_w - 0.05   # 99.95
    zmin = -half_d + 0.05  # -109.45
    zmax = half_d - 0.05   # 109.45

    mats, reachable = compute_world_matrices(gltf)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])

    # Đếm số node reachable trỏ tới từng mesh
    mesh_users: dict[int, list[int]] = defaultdict(list)
    for ni in sorted(reachable):
        nd = nodes[ni]
        if "mesh" in nd:
            mesh_users[nd["mesh"]].append(ni)

    removed_nodes = 0
    shifted_nodes = 0
    clipped_tris = 0

    # Gỡ các node thuộc 2 cổng phụ ngoài biên |x| > 100 và dịch nhẹ lan can rìa lẹm 1cm
    remove_set: set[int] = set()
    for ni in sorted(reachable):
        nd = nodes[ni]
        if "mesh" not in nd:
            continue
        mi = nd["mesh"]
        m = meshes[mi]
        wmat = mats[ni]
        rot, trans = wmat[:3, :3], wmat[:3, 3]
        wmn = np.array([1e9, 1e9, 1e9])
        wmx = np.array([-1e9, -1e9, -1e9])
        for p in m.get("primitives", []):
            pos = read_accessor_float(gltf, bin_data, p["attributes"]["POSITION"]).reshape(-1, 3)
            if len(pos) == 0:
                continue
            wp = (rot @ pos.T).T + trans
            wmn = np.minimum(wmn, wp.min(axis=0))
            wmx = np.maximum(wmx, wp.max(axis=0))
        if wmn[0] > 1e8:
            continue

        # Hoàn toàn nằm ngoài biên -> gỡ bỏ node
        if wmx[0] < xmin or wmn[0] > xmax or wmx[2] < zmin or wmn[2] > zmax:
            remove_set.add(ni)
            removed_nodes += 1
            continue

        # Lan can rìa trái lẹm chỉ vài cm (-100.01) -> dịch sang phải để không cắt vỡ mesh dùng chung
        if (nd.get("name") or "").startswith("Bal_BridgeR_-105") and wmn[0] < xmin:
            dx = (xmin + 0.02) - float(wmn[0])
            if "matrix" in nd:
                nd["matrix"][12] = float(nd["matrix"][12]) + dx
            else:
                t = list(nd.get("translation", [0.0, 0.0, 0.0]))
                t[0] = float(t[0]) + dx
                nd["translation"] = t
            shifted_nodes += 1
            continue

        # Nếu node vẫn vắt qua biên -> cắt hình học
        if wmn[0] < xmin - 1e-4 or wmx[0] > xmax + 1e-4 or wmn[2] < zmin - 1e-4 or wmx[2] > zmax + 1e-4:
            # Nếu mesh dùng chung, clone riêng mesh cho node này để không làm hỏng instance khác
            if len(mesh_users[mi]) > 1:
                new_m = copy.deepcopy(m)
                meshes.append(new_m)
                new_mi = len(meshes) - 1
                nd["mesh"] = new_mi
                target_mi = new_mi
            else:
                target_mi = mi

            new_prims = []
            for p in meshes[target_mi].get("primitives", []):
                pa = load_prim(gltf, bin_data, p)
                c_pa, n_clip = clip_prim_to_world_xz_box(pa, wmat, xmin, xmax, zmin, zmax)
                clipped_tris += n_clip
                if len(c_pa.indices) > 0:
                    new_prims.append(write_prim_arrays(gltf, bin_data, c_pa))
            meshes[target_mi]["primitives"] = new_prims
            if not new_prims:
                remove_set.add(ni)
                removed_nodes += 1

    if remove_set:
        for sc in gltf.get("scenes", []):
            if "nodes" in sc:
                sc["nodes"] = [n for n in sc["nodes"] if n not in remove_set]
        for nd in nodes:
            if "children" in nd:
                nd["children"] = [c for c in nd["children"] if c not in remove_set]

    # Tách cao độ M[78] (T01_V2_Satellite_Seamless_Base) & vá mặt nước Hào Kim Thủy M[8].p2
    mats, reachable = compute_world_matrices(gltf)
    for ni in sorted(reachable):
        nd = nodes[ni]
        if "mesh" not in nd:
            continue
        mi = nd["mesh"]
        m = meshes[mi]
        mname = m.get("name") or ""
        wmat = mats[ni]

        if mname == "T01_V2_Satellite_Seamless_Base":
            # Tách thành 2 tấm theo ranh Bắc Hào (z <= 89.05, hạ xuống y=-0.15m)
            # và Nam Hào (z >= 89.05, hạ xuống y=-1.70m dưới đáy nước Hào y=-1.50m)
            p0 = m["primitives"][0]
            pa = load_prim(gltf, bin_data, p0)
            uv_scale = get_uv_scale("Mat_v2_co_xanh_hue")
            y_n, y_s = -0.15, -1.70
            # Tọa độ world = local vì node T01_V2_Satellite_Seamless_Base có T=None
            # Dùng inv(wmat) nếu có translation
            inv_m = np.linalg.inv(wmat)

            def make_quad_pa(z0: float, z1: float, yw: float) -> PrimArrays:
                corners_w = [
                    [xmin, yw, z0],
                    [xmin, yw, z1],
                    [xmax, yw, z1],
                    [xmax, yw, z0],
                ]
                pts_l = np.array([(inv_m[:3, :3] @ np.array(c) + inv_m[:3, 3]) for c in corners_w], dtype=np.float32)
                nrms = np.tile(np.array([0.0, 1.0, 0.0], dtype=np.float32), (4, 1))
                uvs = np.array(
                    [[c[0] / uv_scale, c[2] / uv_scale] for c in corners_w],
                    dtype=np.float32,
                )
                cols = None
                if pa.col is not None:
                    cmean = np.mean(pa.col, axis=0)
                    cols = np.tile(cmean, (4, 1)).astype(np.float32)
                return PrimArrays(
                    pos=pts_l,
                    norm=nrms,
                    uv=uvs,
                    col=cols,
                    col_comp_type=pa.col_comp_type,
                    col_normalized=pa.col_normalized,
                    indices=np.array([0, 1, 2, 0, 2, 3], dtype=np.int64),
                    material=p0.get("material"),
                )

            pa_north = make_quad_pa(zmin, 89.05, y_n)
            pa_south = make_quad_pa(89.05, zmax, y_s)
            # Gộp chung 1 primitive
            merged_pos = np.vstack([pa_north.pos, pa_south.pos])
            merged_norm = np.vstack([pa_north.norm, pa_south.norm])
            merged_uv = np.vstack([pa_north.uv, pa_south.uv])
            merged_col = (
                np.vstack([pa_north.col, pa_south.col])
                if (pa_north.col is not None and pa_south.col is not None)
                else None
            )
            merged_idx = np.concatenate([pa_north.indices, pa_south.indices + 4])
            merged_pa = PrimArrays(
                pos=merged_pos,
                norm=merged_norm,
                uv=merged_uv,
                col=merged_col,
                col_comp_type=pa.col_comp_type,
                col_normalized=pa.col_normalized,
                indices=merged_idx,
                material=p0.get("material"),
            )
            m["primitives"] = [write_prim_arrays(gltf, bin_data, merged_pa)]

        elif mname == "T01_Terrain_Moat_Plaza":
            # Sửa M[8].p2 (nuoc_hao_kim_thuy) thành hình chữ nhật đủ 2 tam giác [-99.95..99.95] x [89.10..109.45] tại y=-1.50
            # và bảo đảm M[8].p1 (co_xanh_hue) không chồm vào vùng nước z > 89.05
            new_prims = []
            for p in m.get("primitives", []):
                mat_name = gltf["materials"][p["material"]].get("name", "") if "material" in p else ""
                pa = load_prim(gltf, bin_data, p)
                if "nuoc_hao" in mat_name:
                    uv_sc = get_uv_scale(mat_name)
                    w_pts = np.array(
                        [
                            [xmin, -1.50, 89.10],
                            [xmin, -1.50, zmax],
                            [xmax, -1.50, zmax],
                            [xmax, -1.50, 89.10],
                        ],
                        dtype=np.float32,
                    )
                    nrms = np.tile(np.array([0.0, 1.0, 0.0], dtype=np.float32), (4, 1))
                    uvs = np.array([[pt[0] / uv_sc, pt[2] / uv_sc] for pt in w_pts], dtype=np.float32)
                    cols = None
                    if pa.col is not None:
                        cmean = np.mean(pa.col, axis=0)
                        cols = np.tile(cmean, (4, 1)).astype(np.float32)
                    pa_w = PrimArrays(
                        pos=w_pts,
                        norm=nrms,
                        uv=uvs,
                        col=cols,
                        col_comp_type=pa.col_comp_type,
                        col_normalized=pa.col_normalized,
                        indices=np.array([0, 1, 2, 0, 2, 3], dtype=np.int64),
                        material=p.get("material"),
                    )
                    new_prims.append(write_prim_arrays(gltf, bin_data, pa_w))
                elif "co_xanh" in mat_name:
                    pa_c, _ = clip_prim_to_world_xz_box(pa, np.eye(4), xmin, xmax, zmin, 89.05)
                    if len(pa_c.indices) > 0:
                        new_prims.append(write_prim_arrays(gltf, bin_data, pa_c))
                else:
                    if len(pa.indices) > 0:
                        new_prims.append(write_prim_arrays(gltf, bin_data, pa))
            m["primitives"] = new_prims

    return {
        "removed_overhang_nodes": removed_nodes,
        "shifted_edge_nodes": shifted_nodes,
        "clipped_tris": clipped_tris,
    }


def process_t03_anomalies_and_overhang(
    gltf: dict[str, Any], bin_data: bytearray, dimensions: dict[str, Any]
) -> dict[str, Any]:
    """
    Sửa toàn diện T03 (Hồ Thái Dịch & Cầu Trung Đạo):
    1) Cắt gọn phần nền chồm biên (x ∈ [-69.95, 69.95], z ∈ [-41.95, 41.95]) & gỡ/cắt lan can cuối chồm > 42.0.
    2) Dọn sạch dị dạng bên trong M[34]:
       - Gỡ 8 cây dù thân trắng trên bờ bắc (x=±8.5, ±15.7, ±24.4, ±33.9, z≈0.69), đặt lại 8 cây hữu cơ mới.
       - Gỡ 14 cụm sen cọc nón thủy tinh (p4+p5) ở 2 bên cầu (|x|∈[6.3..9.3], z>8), đặt lại 14 cụm sen thật.
       - Gọt bỏ khối hộp trắng, khối lồi xám, bán cầu/đĩa lạ đè trên thành vòm và tay vịn Cầu Trung Đạo.
    3) Thay hình học thật cho Proto_CumSenHue_1880 (M[39], M[46]) và các prototype cây (M[45], M[41], M[5], M[20]).
    """
    half_w = float(dimensions["width"]) * 0.5
    half_d = float(dimensions["depth"]) * 0.5
    xmin = -half_w + 0.05  # -69.95
    xmax = half_w - 0.05   # 69.95
    zmin = -half_d + 0.05  # -41.95
    zmax = half_d - 0.05   # 41.95

    mats, reachable = compute_world_matrices(gltf)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])

    # Chuẩn bị vật liệu cây và sen chuẩn (tên tương thích pbr_materials.js)
    mat_bark_idx = find_or_create_material(
        gltf, "Mat_than_cay", [0.14, 0.09, 0.05, 1.0], roughness=0.88, metallic=0.0
    )
    find_or_create_material(
        gltf, "than_cay_su", [0.14, 0.09, 0.05, 1.0], roughness=0.88, metallic=0.0
    )
    mat_leaf_tree_idx = find_or_create_material(
        gltf, "Mat_la_cay", [0.065, 0.22, 0.06, 1.0], roughness=0.72, metallic=0.0
    )
    mat_leaf_lotus_idx = find_or_create_material(
        gltf, "Mat_la_sen_cay_xanh", [0.065, 0.23, 0.055, 1.0], roughness=0.68, metallic=0.0, double_sided=True
    )
    # Sửa luôn màu Mat_la_sen nếu còn tham chiếu, đặt tên gợi nhớ foliage_canopy
    for m in gltf.get("materials", []):
        if m.get("name") == "Mat_la_sen":
            m["name"] = "Mat_la_sen_cay_xanh"
            pbr = m.setdefault("pbrMetallicRoughness", {})
            pbr["baseColorFactor"] = [0.065, 0.23, 0.055, 1.0]
            pbr["roughnessFactor"] = 0.68
            pbr["metallicFactor"] = 0.0
            m["doubleSided"] = True
            mat_leaf_lotus_idx = gltf["materials"].index(m)
            break

    mat_flower_lotus_idx = find_or_create_material(
        gltf, "Mat_hoa_sen", [0.78, 0.11, 0.29, 1.0], roughness=0.45, metallic=0.0, double_sided=True
    )
    mat_flower_flamboyant_idx = find_or_create_material(
        gltf, "Mat_hoa_phuong_do", [0.76, 0.07, 0.03, 1.0], roughness=0.52, metallic=0.0
    )

    # Tìm vật liệu da_thanh có sẵn cho bồn cây M[20]
    mat_stone_idx = find_or_create_material(
        gltf, "da_thanh", [0.42, 0.42, 0.40, 1.0], roughness=0.82, metallic=0.0
    )

    north_tree_positions: list[tuple[float, float, float]] = []
    bridge_lotus_positions: list[tuple[float, float]] = []
    m34_removed_comps = 0
    clipped_tris = 0

    # 1) Cắt gọn các node vượt biên (M[0], M[34], LanCan_CauTrungDao_*_05...)
    remove_set: set[int] = set()
    for ni in sorted(reachable):
        nd = nodes[ni]
        if "mesh" not in nd:
            continue
        mi = nd["mesh"]
        m = meshes[mi]
        wmat = mats[ni]
        rot, trans = wmat[:3, :3], wmat[:3, 3]
        wmn = np.array([1e9, 1e9, 1e9])
        wmx = np.array([-1e9, -1e9, -1e9])
        for p in m.get("primitives", []):
            pos = read_accessor_float(gltf, bin_data, p["attributes"]["POSITION"]).reshape(-1, 3)
            if len(pos) == 0:
                continue
            wp = (rot @ pos.T).T + trans
            wmn = np.minimum(wmn, wp.min(axis=0))
            wmx = np.maximum(wmx, wp.max(axis=0))

        # Kiểm tra riêng Proto_CauTrungDao (M[34] gốc) lọc thành phần dị dạng trước khi clip biên
        if "Proto_CauTrungDao" in (m.get("name") or ""):
            new_m34_prims = []
            for pi, p in enumerate(m.get("primitives", [])):
                pa = load_prim(gltf, bin_data, p)
                tris = pa.indices.reshape(-1, 3)
                ntri = len(tris)
                if ntri == 0:
                    continue
                comps = find_connected_components(len(pa.pos), tris)
                keep_mask = np.ones(ntri, dtype=bool)
                for _, tlist in comps.items():
                    t_arr = np.array(tlist, dtype=np.int64)
                    vs = np.unique(tris[t_arr].ravel())
                    mn = pa.pos[vs].min(axis=0)
                    mx = pa.pos[vs].max(axis=0)
                    cx = 0.5 * float(mn[0] + mx[0])
                    cz = 0.5 * float(mn[2] + mx[2])
                    dx = float(mx[0] - mn[0])
                    dz = float(mx[2] - mn[2])
                    ct = len(tlist)

                    drop = False
                    # (a) 8 cây dù thân trắng trên bờ bắc (z ≈ -1..2, |x| > 6.5, mx[1] > 2.65 -> không đụng cột đèn y<=2.52)
                    if abs(cx) > 6.5 and -1.5 <= cz <= 2.5 and mx[1] > 2.65:
                        drop = True
                        if pi == 2 and ct == 240:
                            north_tree_positions.append((cx, float(mn[1]), cz))

                    # (b) 14 cụm sen cọc nón thủy tinh (p4 phap_lam_luc_ngoc & p5 bup_sen_men_trang_hong)
                    elif pi in (4, 5) and 5.8 <= abs(cx) <= 10.5 and cz > 5.0 and mx[1] < 1.2:
                        drop = True
                        if pi == 5 and ct == 192:
                            bridge_lotus_positions.append((cx, cz))

                    # (c) Khối hộp trắng / khối xám / bán cầu lạ bám đè thành vòm và tay vịn cầu
                    elif pi == 0 and ct == 96 and 4.5 <= abs(cx) <= 5.5 and 1.35 <= mn[1] <= 2.25 and 5.0 <= cz <= 42.5:
                        drop = True
                    elif pi == 2 and 5.0 <= cz <= 42.5:
                        # 8 khối hộp trắng tại giao điểm vòm (tách biệt hẳn cột trụ lan can vốn có y_max >= 2.75)
                        if ct == 2 and 4.84 <= abs(cx) <= 5.25 and mn[1] >= 1.30 and mx[1] <= 2.35 and dz <= 0.65:
                            drop = True
                        # 14 khối bán cầu lồi ra ngoài tường cầu (|x| tới 5.60, ngắn theo Z)
                        elif ct == 192 and 4.95 <= abs(cx) <= 5.65 and dz < 0.50:
                            drop = True
                        # 6 khối gờ chân vòm lồi ra ngoài mặt tường cầu (|x| tới 5.52)
                        elif ct == 144 and abs(cx) >= 5.05 and mn[1] >= 1.30 and mx[1] <= 1.85:
                            drop = True
                        # 14 khối đĩa trắng đè ngang tay vịn lan can (y in [2.60..3.25], tris=28/96)
                        elif ct in (28, 96) and 4.80 <= abs(cx) <= 5.30 and 2.55 <= mn[1] <= 3.15 and mx[1] <= 3.30:
                            drop = True

                    if drop:
                        keep_mask[t_arr] = False
                        m34_removed_comps += 1

                kept_tris = tris[keep_mask]
                if len(kept_tris) == 0:
                    continue
                pa_clean = compact_prim_arrays(
                    PrimArrays(
                        pos=pa.pos,
                        norm=pa.norm,
                        uv=pa.uv,
                        col=pa.col,
                        col_comp_type=pa.col_comp_type,
                        col_normalized=pa.col_normalized,
                        indices=kept_tris.ravel(),
                        material=pa.material,
                    )
                )
                pa_clipped, n_clip = clip_prim_to_world_xz_box(pa_clean, wmat, xmin, xmax, zmin, zmax)
                clipped_tris += n_clip
                if len(pa_clipped.indices) > 0:
                    new_m34_prims.append(write_prim_arrays(gltf, bin_data, pa_clipped))
            m["primitives"] = new_m34_prims
            continue

        # Các mesh khác vượt biên (ví dụ M[0], node[14], node[15]...)
        if wmx[0] < xmin or wmn[0] > xmax or wmx[2] < zmin or wmn[2] > zmax:
            remove_set.add(ni)
            continue

        if wmn[0] < xmin - 1e-4 or wmx[0] > xmax + 1e-4 or wmn[2] < zmin - 1e-4 or wmx[2] > zmax + 1e-4:
            # Kiểm tra nếu node dùng chung mesh với node khác ở bên trong
            users = [u for u in reachable if nodes[u].get("mesh") == mi]
            if len(users) > 1:
                new_m = copy.deepcopy(m)
                meshes.append(new_m)
                target_mi = len(meshes) - 1
                nd["mesh"] = target_mi
            else:
                target_mi = mi
            new_prims = []
            for p in meshes[target_mi].get("primitives", []):
                pa = load_prim(gltf, bin_data, p)
                pa_c, n_clip = clip_prim_to_world_xz_box(pa, wmat, xmin, xmax, zmin, zmax)
                clipped_tris += n_clip
                if len(pa_c.indices) > 0:
                    new_prims.append(write_prim_arrays(gltf, bin_data, pa_c))
            meshes[target_mi]["primitives"] = new_prims
            if not new_prims:
                remove_set.add(ni)

    if remove_set:
        for sc in gltf.get("scenes", []):
            if "nodes" in sc:
                sc["nodes"] = [n for n in sc["nodes"] if n not in remove_set]
        for nd in nodes:
            if "children" in nd:
                nd["children"] = [c for c in nd["children"] if c not in remove_set]

    # 2) Điêu khắc lại Proto_CumSenHue_1880 theo tên mesh bằng sen thật
    lotus_pas = build_realistic_lotus_cluster_prims(mat_leaf_lotus_idx, mat_flower_lotus_idx)
    lotus_proto_mesh_idx: int | None = None
    for mi, ms in enumerate(meshes):
        if "CumSen" in (ms.get("name") or ""):
            ms["primitives"] = [write_prim_arrays(gltf, bin_data, copy.deepcopy(pa)) for pa in lotus_pas]
            if lotus_proto_mesh_idx is None:
                lotus_proto_mesh_idx = mi

    # Bổ sung 14 cụm sen thật thay thế 14 sen cọc nón đã xóa trong M[34]
    root_list = ensure_root_node_for_append(gltf)
    if lotus_proto_mesh_idx is not None:
        # Khử trùng tọa độ nếu có và đặt sát biên mặt hồ (-41.5 <= z <= 41.2)
        for li, (lx, lz) in enumerate(sorted(bridge_lotus_positions)):
            lz_clamped = max(zmin + 0.7, min(zmax - 0.7, lz))
            yaw = (li * 1.17 + 0.4) % (2.0 * math.pi)
            nd_lotus = {
                "name": f"SenHue_ThayThe_CauTrungDao_{li:02d}",
                "mesh": lotus_proto_mesh_idx,
                "translation": [round(lx, 4), 0.02, round(lz_clamped, 4)],
                "rotation": [0.0, round(math.sin(yaw * 0.5), 6), 0.0, round(math.cos(yaw * 0.5), 6)],
                "scale": [0.54, 0.54, 0.54],
            }
            nodes.append(nd_lotus)
            root_list.append(len(nodes) - 1)

    # 3) Điêu khắc lại toàn bộ cây có dáng dù/nón/thân trắng trên T03 theo TÊN mesh (kể cả bản clone nếu có):
    # P05_cay_phuong_vi, Proto_CayDaiThaiDich_T03, Proto_P03_CayDaiSu, Proto_V02_P04_CayTungBach
    tree_specs_by_name = [
        ("P05_cay_phuong_vi", 6.2, 3.2, 4501, 9, mat_flower_flamboyant_idx, False),
        ("Proto_CayDaiThaiDich_T03", 6.6, 2.9, 4102, 9, None, False),
        ("Proto_P03_CayDaiSu", 4.4, 2.2, 503, 7, None, False),
        ("Proto_V02_P04_CayTungBach", 5.8, 1.9, 2004, 10, None, True),
    ]
    for mi, ms in enumerate(meshes):
        mname = ms.get("name") or ""
        for m_prefix, h_m, sp_m, sd, nb, fl_mat, has_stone in tree_specs_by_name:
            if m_prefix in mname:
                t_pas = build_organic_tree_prims(
                    mat_bark_idx=mat_bark_idx,
                    mat_leaf_idx=mat_leaf_tree_idx,
                    height_m=h_m,
                    spread_m=sp_m,
                    seed=sd,
                    n_blobs=nb,
                    mat_flower_idx=fl_mat,
                    with_stone_base=has_stone,
                    mat_stone_idx=mat_stone_idx if has_stone else None,
                )
                ms["primitives"] = [write_prim_arrays(gltf, bin_data, pa) for pa in t_pas]
                break

    # Tạo prototype cây hữu cơ mới thay thế 8 cây dù thân trắng đã gỡ trong M[34] trên bờ bắc
    if north_tree_positions:
        north_pas = build_organic_tree_prims(
            mat_bark_idx=mat_bark_idx,
            mat_leaf_idx=mat_leaf_tree_idx,
            height_m=3.9,
            spread_m=1.85,
            seed=3408,
            n_blobs=8,
            mat_flower_idx=None,
            with_stone_base=False,
        )
        north_mesh = {
            "name": "Proto_CayHuuCo_BoBac_T03",
            "primitives": [write_prim_arrays(gltf, bin_data, pa) for pa in north_pas],
        }
        meshes.append(north_mesh)
        north_mi = len(meshes) - 1
        for ti, (tx, ty, tz) in enumerate(sorted(north_tree_positions)):
            yaw = (ti * 1.45 + 0.3) % (2.0 * math.pi)
            sc = 0.94 + 0.14 * ((ti * 3) % 4) / 3.0
            nd_tree = {
                "name": f"CayHuuCo_BoBac_{ti:02d}",
                "mesh": north_mi,
                "translation": [round(tx, 4), round(ty, 4), round(tz, 4)],
                "rotation": [0.0, round(math.sin(yaw * 0.5), 6), 0.0, round(math.cos(yaw * 0.5), 6)],
                "scale": [round(sc, 4), round(sc, 4), round(sc, 4)],
            }
            nodes.append(nd_tree)
            root_list.append(len(nodes) - 1)

    return {
        "m34_removed_components": m34_removed_comps,
        "north_trees_replaced": len(north_tree_positions),
        "bridge_lotus_replaced": len(bridge_lotus_positions),
        "clipped_tris": clipped_tris,
    }


# ==============================================================================
# Sửa 100% Zero-Span UV (Box / Triplanar Projection theo mét thực)
# ==============================================================================

def fix_zero_span_uvs(gltf: dict[str, Any], bin_data: bytearray) -> int:
    """Kiểm tra mọi primitive; nếu thiếu TEXCOORD_0 hoặc span U/V < 1e-4 thì project lại theo mét thực."""
    mats_world, reachable = compute_world_matrices(gltf)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])

    # Tính hệ số scale trung bình cho mỗi mesh từ các node tham chiếu
    mesh_scales: dict[int, float] = {}
    for ni in reachable:
        nd = nodes[ni]
        if "mesh" not in nd:
            continue
        mi = nd["mesh"]
        if mi not in mesh_scales:
            s = np.linalg.norm(mats_world[ni][:3, :3], axis=0)
            mesh_scales[mi] = float(np.mean(s))

    fixed_prims = 0
    for mi, m in enumerate(meshes):
        if mi not in mesh_scales:
            continue
        node_scale = max(mesh_scales[mi], 0.01)
        new_prims = []
        changed_mesh = False
        for p in m.get("primitives", []):
            pa = compact_prim_arrays(load_prim(gltf, bin_data, p))
            if len(pa.indices) == 0 or len(pa.pos) == 0:
                continue

            needs_uv = False
            if pa.uv is None or len(pa.uv) != len(pa.pos):
                needs_uv = True
            else:
                du = float(pa.uv[:, 0].max() - pa.uv[:, 0].min())
                dv = float(pa.uv[:, 1].max() - pa.uv[:, 1].min())
                # Kiểm tra nếu suy biến cả 2 trục hoặc gần như bằng 0 ở bất kỳ trục nào trên mesh 3D
                if (du < 1e-4 and dv < 1e-4) or du < 1e-5 or dv < 1e-5:
                    needs_uv = True

            if not needs_uv:
                new_prims.append(p)
                continue

            mat_name = (
                gltf["materials"][pa.material].get("name", "")
                if (pa.material is not None and pa.material < len(gltf.get("materials", [])))
                else ""
            )
            uv_scale = get_uv_scale(mat_name) / node_scale
            if uv_scale < 1e-4:
                uv_scale = 2.0

            # Box projection tách đỉnh theo hướng mặt chính (0:X, 1:Y, 2:Z) để bảo đảm không méo cạnh góc vuông
            tris = pa.indices.reshape(-1, 3)
            p0 = pa.pos[tris[:, 0]]
            p1 = pa.pos[tris[:, 1]]
            p2 = pa.pos[tris[:, 2]]
            fn = np.cross(p1 - p0, p2 - p0)
            dom_axis = np.argmax(np.abs(fn), axis=1)  # (T,)

            v_map: dict[tuple[int, int], int] = {}
            out_pos: list[np.ndarray] = []
            out_norm: list[np.ndarray] = []
            out_uv: list[tuple[float, float]] = []
            out_col: list[np.ndarray] = []
            out_tris = np.empty_like(tris)

            for ti, (a, b, c) in enumerate(tris):
                ax = int(dom_axis[ti])
                for k, vi in enumerate((int(a), int(b), int(c))):
                    key = (vi, ax)
                    nvi = v_map.get(key)
                    if nvi is None:
                        pt = pa.pos[vi]
                        if ax == 0:
                            u, v = float(pt[2] / uv_scale), float(pt[1] / uv_scale)
                        elif ax == 1:
                            u, v = float(pt[0] / uv_scale), float(pt[2] / uv_scale)
                        else:
                            u, v = float(pt[0] / uv_scale), float(pt[1] / uv_scale)
                        nvi = len(out_pos)
                        v_map[key] = nvi
                        out_pos.append(pt)
                        if pa.norm is not None:
                            out_norm.append(pa.norm[vi])
                        out_uv.append((u, v))
                        if pa.col is not None:
                            out_col.append(pa.col[vi])
                    out_tris[ti, k] = nvi

            new_pa = PrimArrays(
                pos=np.array(out_pos, dtype=np.float32),
                norm=np.array(out_norm, dtype=np.float32) if pa.norm is not None else None,
                uv=np.array(out_uv, dtype=np.float32),
                col=np.array(out_col, dtype=np.float32) if pa.col is not None else None,
                col_comp_type=pa.col_comp_type,
                col_normalized=pa.col_normalized,
                indices=out_tris.ravel(),
                material=pa.material,
            )
            # Kiểm tra an toàn sau khi chiếu vẫn không bị suy biến
            du2 = float(new_pa.uv[:, 0].max() - new_pa.uv[:, 0].min())
            dv2 = float(new_pa.uv[:, 1].max() - new_pa.uv[:, 1].min())
            if du2 < 1e-4 or dv2 < 1e-4:
                # Fallback trục nghiêng 45 độ nếu hình học nằm đúng trên 1 đường cực mảnh
                u_fb = (new_pa.pos[:, 0] + 0.7 * new_pa.pos[:, 1]) / uv_scale
                v_fb = (new_pa.pos[:, 2] + 0.7 * new_pa.pos[:, 1]) / uv_scale
                new_pa.uv = np.column_stack([u_fb, v_fb]).astype(np.float32)

            new_prims.append(write_prim_arrays(gltf, bin_data, new_pa))
            fixed_prims += 1
            changed_mesh = True

        if changed_mesh:
            m["primitives"] = new_prims
    return fixed_prims


# ==============================================================================
# Sửa 100% Pháp tuyến ngược (INV_VN -> 0) theo Connected Component & Corner Split
# ==============================================================================

def _count_inverted_tris(pos: np.ndarray, norm: np.ndarray | None, tris: np.ndarray) -> np.ndarray:
    if len(tris) == 0:
        return np.zeros((0,), dtype=bool)
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    ln = np.linalg.norm(fn, axis=1)
    valid = ln > 1e-12
    if norm is None:
        return np.zeros((len(tris),), dtype=bool)
    fn_u = np.zeros_like(fn)
    fn_u[valid] = fn[valid] / ln[valid, None]
    d0 = np.sum(fn_u * norm[tris[:, 0]], axis=1)
    d1 = np.sum(fn_u * norm[tris[:, 1]], axis=1)
    d2 = np.sum(fn_u * norm[tris[:, 2]], axis=1)
    min_d = np.minimum(np.minimum(d0, d1), d2)
    return valid & (min_d <= 0.0)


def fix_inverted_normals(gltf: dict[str, Any], bin_data: bytearray) -> tuple[int, int]:
    """
    Sửa triệt để INV_VN:
    1. Với từng connected component trong các primitive có lỗi:
       - Nếu là khối kín (|signed_vol6| đáng kể) và signed_vol6 < 0 -> đảo winding (i0, i2, i1) để mặt hướng ra ngoài.
       - Nếu là mảng hở: so sánh hướng ly tâm (p_tri - center) với fn và vn; dùng hướng đúng hơn làm chuẩn.
    2. Tại bất kỳ đỉnh nào còn xung đột giữa các tam giác kề nhau (góc > ~55 độ hoặc đảo chiều),
       tách đỉnh theo nhóm góc mượt rồi gán NORMAL = trung bình diện tích dương của các face normal -> bảo đảm 100% dot > 0.
    """
    _, reachable = compute_world_matrices(gltf)
    meshes = gltf.get("meshes", [])
    used_meshes = {gltf["nodes"][ni]["mesh"] for ni in reachable if "mesh" in gltf["nodes"][ni]}

    fixed_prims = 0
    fixed_tris_total = 0

    for mi in sorted(used_meshes):
        m = meshes[mi]
        new_prims = []
        changed_mesh = False
        for p in m.get("primitives", []):
            pa = compact_prim_arrays(load_prim(gltf, bin_data, p))
            if len(pa.indices) == 0 or len(pa.pos) == 0:
                continue
            tris = pa.indices.reshape(-1, 3)
            inv_mask = _count_inverted_tris(pa.pos, pa.norm, tris)
            if pa.norm is not None and not np.any(inv_mask):
                new_prims.append(p)
                continue

            bad_cnt = int(np.sum(inv_mask)) if pa.norm is not None else len(tris)
            fixed_tris_total += bad_cnt
            fixed_prims += 1
            changed_mesh = True

            pos = pa.pos.astype(np.float64)
            norm = pa.norm.astype(np.float64) if pa.norm is not None else None
            tris_work = tris.copy()

            # Bước 1: Định hướng winding cho từng connected component
            comps = find_connected_components(len(pos), tris_work)
            for _, tlist in comps.items():
                t_arr = np.array(tlist, dtype=np.int64)
                ct = tris_work[t_arr]
                p0, p1, p2 = pos[ct[:, 0]], pos[ct[:, 1]], pos[ct[:, 2]]
                fn = np.cross(p1 - p0, p2 - p0)
                fn_len = np.linalg.norm(fn, axis=1)
                valid_t = fn_len > 1e-12
                if not np.any(valid_t):
                    continue

                vs = np.unique(ct.ravel())
                c_pts = pos[vs]
                mn, mx = c_pts.min(axis=0), c_pts.max(axis=0)
                bbox_vol = float(np.prod(np.maximum(mx - mn, 1e-3)))
                # Kiểm tra độ kín qua độ lệch tổng vector diện tích (khối kín có sum(fn) ≈ 0)
                sum_fn = float(np.linalg.norm(np.sum(fn, axis=0)))
                tot_area2 = float(np.sum(fn_len))
                is_closed_like = (tot_area2 > 1e-9) and (sum_fn / tot_area2 < 0.08)

                signed_vol6 = float(np.sum(np.sum(p0 * fn, axis=1)))
                if is_closed_like and abs(signed_vol6) > 1e-7 * bbox_vol:
                    if signed_vol6 < 0.0:
                        tris_work[t_arr] = ct[:, [0, 2, 1]]
                elif norm is not None:
                    # Mảng hở: đánh giá hướng normal gốc vs face normal
                    fn_u = np.zeros_like(fn)
                    fn_u[valid_t] = fn[valid_t] / fn_len[valid_t, None]
                    vn_avg = (norm[ct[:, 0]] + norm[ct[:, 1]] + norm[ct[:, 2]]) / 3.0
                    dots = np.sum(fn_u * vn_avg, axis=1)
                    # Kiểm tra hướng ly tâm từ tâm component
                    center = 0.5 * (mn + mx)
                    tri_c = (p0 + p1 + p2) / 3.0 - center
                    out_fn = float(np.sum(np.sum(tri_c * fn_u, axis=1) * fn_len))
                    out_vn = float(np.sum(np.sum(tri_c * vn_avg, axis=1) * fn_len))
                    if np.mean(dots[valid_t]) < -0.15:
                        # Đảo winding những tam giác có vn hướng ra ngoài rõ hơn fn
                        if out_vn > out_fn:
                            flip_sub = t_arr[dots < 0.0]
                            tris_work[flip_sub] = tris_work[flip_sub][:, [0, 2, 1]]
                    elif np.any(dots[valid_t] < -0.5) and np.mean(dots[valid_t]) > 0.2:
                        # Đa số đúng, chỉ 1 ít tam giác lẻ lật mặt ngược -> đảo lại
                        flip_sub = t_arr[dots < -0.3]
                        tris_work[flip_sub] = tris_work[flip_sub][:, [0, 2, 1]]

            # Bước 2: Tính face normals sau khi chỉnh winding
            p0, p1, p2 = pos[tris_work[:, 0]], pos[tris_work[:, 1]], pos[tris_work[:, 2]]
            fn = np.cross(p1 - p0, p2 - p0)
            fn_len = np.linalg.norm(fn, axis=1)
            fn_u = np.zeros_like(fn)
            v_ok = fn_len > 1e-12
            fn_u[v_ok] = fn[v_ok] / fn_len[v_ok, None]

            # Nếu thiếu norm ban đầu -> gán trực tiếp bình quân theo đỉnh trước
            if norm is None:
                norm = np.zeros_like(pos)
                for k in range(3):
                    np.add.at(norm, tris_work[:, k], fn)
                nln = np.linalg.norm(norm, axis=1, keepdims=True)
                norm = np.where(nln > 1e-9, norm / np.maximum(nln, 1e-9), np.array([0.0, 1.0, 0.0]))

            # Tìm các đỉnh mà ít nhất 1 tam giác kề có dot(fn_u, norm[v]) <= 0.05
            bad_tris_now = _count_inverted_tris(pos.astype(np.float32), norm.astype(np.float32), tris_work)
            # Mở rộng kiểm tra threshold nhẹ 0.05 để triệt để
            bad_v_mask = np.zeros(len(pos), dtype=bool)
            for k in range(3):
                d_k = np.sum(fn_u * norm[tris_work[:, k]], axis=1)
                bad_v_mask[tris_work[v_ok & (d_k <= 0.05), k]] = True

            # Xây dựng lại nhóm mượt cho những đỉnh bị xung đột
            v_tris: dict[int, list[int]] = defaultdict(list)
            if np.any(bad_v_mask):
                for ti, (a, b, c) in enumerate(tris_work):
                    if bad_v_mask[a]:
                        v_tris[int(a)].append(ti)
                    if bad_v_mask[b]:
                        v_tris[int(b)].append(ti)
                    if bad_v_mask[c]:
                        v_tris[int(c)].append(ti)

            out_pos = list(pa.pos)
            out_norm = list(norm.astype(np.float32))
            out_uv = list(pa.uv) if pa.uv is not None else None
            out_col = list(pa.col) if pa.col is not None else None
            out_tris = tris_work.copy()

            cos_smooth = math.cos(math.radians(52.0))
            for vi, tlist in v_tris.items():
                # Nhóm các tam giác quanh đỉnh vi thành các cluster góc <= 52 độ
                clusters: list[tuple[np.ndarray, list[int]]] = []
                for ti in tlist:
                    f = fn_u[ti]
                    placed = False
                    for ci, (avg_n, c_tlist) in enumerate(clusters):
                        if float(np.dot(f, avg_n)) >= cos_smooth:
                            c_tlist.append(ti)
                            # Cập nhật vector trung bình trọng số diện tích
                            w_sum = np.sum(fn[c_tlist], axis=0)
                            wl = float(np.linalg.norm(w_sum))
                            if wl > 1e-10:
                                clusters[ci] = (w_sum / wl, c_tlist)
                            placed = True
                            break
                    if not placed:
                        clusters.append((f.copy(), [ti]))

                for ci, (c_norm, c_tlist) in enumerate(clusters):
                    # Kiểm tra lại từng tam giác trong cluster, bảo đảm dot > 0 tuyệt đối
                    # Nếu cluster có 1 tam giác vẫn <= 0 với c_norm (hiếm khi xảy ra với 52°), dùng luôn fn_u của nó
                    sub_groups: list[tuple[np.ndarray, list[int]]] = []
                    for ti in c_tlist:
                        if float(np.dot(fn_u[ti], c_norm)) > 0.02:
                            if not sub_groups:
                                sub_groups.append((c_norm, [ti]))
                            else:
                                sub_groups[0][1].append(ti)
                        else:
                            sub_groups.append((fn_u[ti].copy(), [ti]))

                    for sgi, (sg_norm, sg_tlist) in enumerate(sub_groups):
                        if ci == 0 and sgi == 0:
                            target_vi = vi
                            out_norm[vi] = sg_norm.astype(np.float32)
                        else:
                            target_vi = len(out_pos)
                            out_pos.append(pa.pos[vi])
                            out_norm.append(sg_norm.astype(np.float32))
                            if out_uv is not None:
                                out_uv.append(pa.uv[vi])
                            if out_col is not None:
                                out_col.append(pa.col[vi])
                        for ti in sg_tlist:
                            for k in range(3):
                                if out_tris[ti, k] == vi:
                                    out_tris[ti, k] = target_vi

            new_pa = PrimArrays(
                pos=np.array(out_pos, dtype=np.float32),
                norm=np.array(out_norm, dtype=np.float32),
                uv=np.array(out_uv, dtype=np.float32) if out_uv is not None else None,
                col=np.array(out_col, dtype=np.float32) if out_col is not None else None,
                col_comp_type=pa.col_comp_type,
                col_normalized=pa.col_normalized,
                indices=out_tris.ravel(),
                material=pa.material,
            )
            new_prims.append(write_prim_arrays(gltf, bin_data, new_pa))

        if changed_mesh:
            m["primitives"] = new_prims
    return fixed_prims, fixed_tris_total


# ==============================================================================
# Thu gom rác (GC) toàn bộ GLB & nén bufferView, giữ nguyên embedded images
# ==============================================================================

def compact_unused_vertices_in_meshes(gltf: dict[str, Any], bin_data: bytearray) -> int:
    """Loại bỏ các đỉnh mồ côi không được bất kỳ tam giác nào tham chiếu (tránh sai lệch bbox)."""
    _, reachable = compute_world_matrices(gltf)
    used_meshes = {gltf["nodes"][ni]["mesh"] for ni in reachable if "mesh" in gltf["nodes"][ni]}
    compacted = 0
    for mi in sorted(used_meshes):
        m = gltf["meshes"][mi]
        new_prims = []
        changed = False
        for p in m.get("primitives", []):
            pa = load_prim(gltf, bin_data, p)
            if len(pa.indices) == 0 or len(pa.pos) == 0:
                changed = True
                continue
            used = np.unique(pa.indices)
            if len(used) < len(pa.pos):
                new_prims.append(write_prim_arrays(gltf, bin_data, compact_prim_arrays(pa)))
                compacted += 1
                changed = True
            else:
                new_prims.append(p)
        if changed:
            m["primitives"] = new_prims
    return compacted


def compact_and_gc_glb(gltf: dict[str, Any], bin_data: bytearray) -> tuple[dict[str, Any], bytearray]:
    """
    Loại bỏ hoàn toàn unreachable nodes, unused meshes, accessors, bufferViews, materials;
    giữ nguyên 100% embedded images, textures, samplers, asset.extras.
    """
    nodes = gltf.get("nodes", [])
    _, reachable = compute_world_matrices(gltf)

    old_to_new_node: dict[int, int] = {}
    new_nodes: list[dict[str, Any]] = []
    for old_i in sorted(reachable):
        old_to_new_node[old_i] = len(new_nodes)
        new_nodes.append(copy.deepcopy(nodes[old_i]))

    for nd in new_nodes:
        if "children" in nd:
            nd["children"] = [old_to_new_node[c] for c in nd["children"] if c in old_to_new_node]
            if not nd["children"]:
                del nd["children"]

    for sc in gltf.get("scenes", []):
        if "nodes" in sc:
            sc["nodes"] = [old_to_new_node[r] for r in sc["nodes"] if r in old_to_new_node]

    # Thu thập meshes được dùng
    old_meshes = gltf.get("meshes", [])
    used_mesh_ids = sorted({nd["mesh"] for nd in new_nodes if "mesh" in nd})
    old_to_new_mesh: dict[int, int] = {}
    new_meshes: list[dict[str, Any]] = []
    for mi in used_mesh_ids:
        if 0 <= mi < len(old_meshes):
            old_to_new_mesh[mi] = len(new_meshes)
            new_meshes.append(copy.deepcopy(old_meshes[mi]))

    for nd in new_nodes:
        if "mesh" in nd:
            if nd["mesh"] in old_to_new_mesh:
                nd["mesh"] = old_to_new_mesh[nd["mesh"]]
            else:
                del nd["mesh"]

    # Xây dựng buffer nhị phân sạch: copy lại các images (bufferView) + accessors đang dùng
    new_bin = bytearray()
    new_bvs: list[dict[str, Any]] = []
    new_accs: list[dict[str, Any]] = []
    old_bvs = gltf.get("bufferViews", [])
    old_accs = gltf.get("accessors", [])

    def push_bytes(raw: bytes, target: int | None = None, stride: int | None = None) -> int:
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        off = len(new_bin)
        new_bin.extend(raw)
        bv: dict[str, Any] = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        if stride is not None:
            bv["byteStride"] = stride
        new_bvs.append(bv)
        return len(new_bvs) - 1

    # Bảo toàn embedded images
    for img in gltf.get("images", []):
        if "bufferView" in img:
            obv = old_bvs[img["bufferView"]]
            start = int(obv.get("byteOffset", 0))
            length = int(obv["byteLength"])
            raw = bytes(bin_data[start : start + length])
            img["bufferView"] = push_bytes(raw)

    # Copy accessors đang dùng trong new_meshes (cập nhật min/max chuẩn)
    acc_remap: dict[int, int] = {}

    def clone_acc(old_ai: int, target: int | None) -> int:
        if old_ai in acc_remap:
            return acc_remap[old_ai]
        oa = copy.deepcopy(old_accs[old_ai])
        arr = read_accessor_raw(gltf, bin_data, old_ai)
        dt = np.dtype(COMP_TO_DTYPE[oa["componentType"]]).newbyteorder("<")
        c_arr = np.ascontiguousarray(arr, dtype=dt)
        new_bv = push_bytes(c_arr.tobytes(), target=target)
        oa["bufferView"] = new_bv
        oa.pop("byteOffset", None)
        oa["count"] = int(len(c_arr))
        if oa["type"] == "VEC3" and "min" in oa:
            if len(c_arr) > 0:
                oa["min"] = [float(x) for x in np.min(c_arr, axis=0)]
                oa["max"] = [float(x) for x in np.max(c_arr, axis=0)]
        new_accs.append(oa)
        new_ai = len(new_accs) - 1
        acc_remap[old_ai] = new_ai
        return new_ai

    total_instanced_tris = 0
    mesh_tri_counts: dict[int, int] = {}
    for mi, m in enumerate(new_meshes):
        m_tris = 0
        for p in m.get("primitives", []):
            attrs = p.get("attributes", {})
            if "POSITION" not in attrs:
                continue
            pos_arr = read_accessor_float(gltf, bin_data, attrs["POSITION"]).reshape(-1, 3)
            for k, ai in list(attrs.items()):
                new_ai = clone_acc(ai, target=34962)
                attrs[k] = new_ai
                if k == "POSITION" and len(pos_arr) > 0:
                    new_accs[new_ai]["min"] = [float(x) for x in np.min(pos_arr, axis=0)]
                    new_accs[new_ai]["max"] = [float(x) for x in np.max(pos_arr, axis=0)]
            if "indices" in p and p["indices"] is not None:
                p["indices"] = clone_acc(p["indices"], target=34963)
                m_tris += int(new_accs[p["indices"]]["count"]) // 3
            else:
                m_tris += len(pos_arr) // 3
        mesh_tri_counts[mi] = m_tris

    for nd in new_nodes:
        if "mesh" in nd:
            total_instanced_tris += mesh_tri_counts.get(nd["mesh"], 0)

    gltf["nodes"] = new_nodes
    gltf["meshes"] = new_meshes
    gltf["bufferViews"] = new_bvs
    gltf["accessors"] = new_accs
    gltf["buffers"] = [{"byteLength": len(new_bin)}]

    extras = gltf.setdefault("asset", {}).setdefault("extras", {})
    extras["triangle_count"] = int(total_instanced_tris)
    if "instanced_Triangle_count" in extras:
        extras["instanced_Triangle_count"] = int(total_instanced_tris)
    extras["batch1_qa_fixed"] = True
    return gltf, new_bin


# ==============================================================================
# Kiểm toán chi tiết cho 1 tệp GLB
# ==============================================================================

def audit_tile(tile_info: dict[str, Any]) -> dict[str, Any]:
    path = ROOT / tile_info["glb_path"]
    gltf, bin_data = read_glb(path)
    mats, reachable = compute_world_matrices(gltf)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])

    total_tris = 0
    zuv_prims = 0
    inv_prims = 0
    inv_tris = 0
    qa_count = 0
    neg_det = 0
    w_min = np.array([1e9, 1e9, 1e9])
    w_max = np.array([-1e9, -1e9, -1e9])

    prim_stats_cache: dict[tuple[int, int], tuple[int, bool, int]] = {}
    for mi, m in enumerate(meshes):
        for pi, p in enumerate(m.get("primitives", [])):
            pa = load_prim(gltf, bin_data, p)
            tris = pa.indices.reshape(-1, 3)
            ntri = len(tris)
            has_zuv = False
            if pa.uv is None or len(pa.uv) != len(pa.pos):
                has_zuv = True
            elif len(pa.uv) > 0:
                du = float(pa.uv[:, 0].max() - pa.uv[:, 0].min())
                dv = float(pa.uv[:, 1].max() - pa.uv[:, 1].min())
                if (du < 1e-4 and dv < 1e-4) or du < 1e-5 or dv < 1e-5:
                    has_zuv = True
            inv_mask = _count_inverted_tris(pa.pos, pa.norm, tris)
            n_inv = int(np.sum(inv_mask))
            prim_stats_cache[(mi, pi)] = (ntri, has_zuv, n_inv)

    for ni in reachable:
        nd = nodes[ni]
        nname = (nd.get("name") or "").lower()
        if any(s in nname for s in QA_SUBSTRINGS):
            qa_count += 1
        if "mesh" not in nd:
            continue
        mi = nd["mesh"]
        mname = (meshes[mi].get("name") or "").lower()
        if any(s in mname for s in QA_SUBSTRINGS):
            qa_count += 1
        wmat = mats[ni]
        if np.linalg.det(wmat[:3, :3]) < 0:
            neg_det += 1
        rot, trans = wmat[:3, :3], wmat[:3, 3]
        for pi, p in enumerate(meshes[mi].get("primitives", [])):
            ntri, has_zuv, n_inv = prim_stats_cache[(mi, pi)]
            total_tris += ntri
            if has_zuv:
                zuv_prims += 1
            if n_inv > 0:
                inv_prims += 1
                inv_tris += n_inv
            pos = read_accessor_float(gltf, bin_data, p["attributes"]["POSITION"]).reshape(-1, 3)
            if len(pos) > 0:
                wp = (rot @ pos.T).T + trans
                w_min = np.minimum(w_min, wp.min(axis=0))
                w_max = np.maximum(w_max, wp.max(axis=0))

    sw = float(w_max[0] - w_min[0]) if w_min[0] < 1e8 else 0.0
    sd = float(w_max[2] - w_min[2]) if w_min[2] < 1e8 else 0.0
    ew = float(tile_info["dimensions"]["width"])
    ed = float(tile_info["dimensions"]["depth"])
    budget = int(tile_info["poly_budget"])
    extras = gltf.get("asset", {}).get("extras", {})

    return {
        "tile_id": tile_info["tile_id"],
        "file": tile_info["glb_path"],
        "tris": total_tris,
        "budget": budget,
        "budget_pct": round(100.0 * total_tris / budget, 2),
        "zuv_prims": zuv_prims,
        "inv_prims": inv_prims,
        "inv_tris": inv_tris,
        "qa_nodes": qa_count,
        "neg_det": neg_det,
        "bbox_w": round(sw, 2),
        "bbox_d": round(sd, 2),
        "exp_w": ew,
        "exp_d": ed,
        "dw": round(abs(sw - ew), 2),
        "dd": round(abs(sd - ed), 2),
        "w_min": [round(float(x), 2) for x in w_min],
        "w_max": [round(float(x), 2) for x in w_max],
        "grid_epoch": extras.get("grid_epoch"),
        "v2_bounds_plan": extras.get("v2_bounds_plan"),
        "images": len(gltf.get("images", [])),
    }


def main() -> None:
    t0 = time.time()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    target_tiles = [t for t in manifest["tiles"] if t["tile_id"] in BATCH_IDS]
    target_tiles.sort(key=lambda x: x["tile_id"])

    print("=== TRƯỚC KHI SỬA (T01..T08) ===")
    before_reports = {}
    for t in target_tiles:
        rep = audit_tile(t)
        before_reports[t["tile_id"]] = rep
        print(
            f"  {rep['tile_id']}: tris={rep['tris']:,}/{rep['budget']:,} ({rep['budget_pct']}%), "
            f"zUV={rep['zuv_prims']}, invP={rep['inv_prims']}({rep['inv_tris']}), "
            f"QA={rep['qa_nodes']}, bbox={rep['bbox_w']}x{rep['bbox_d']} (exp {rep['exp_w']}x{rep['exp_d']})"
        )

    print("\n=== TIẾN HÀNH SỬA LỖI T01..T08 ===")
    after_reports = []
    for t in target_tiles:
        tid = t["tile_id"]
        path = ROOT / t["glb_path"]
        gltf, bin_data = read_glb(path)

        qa_removed = 0
        if tid in ("T01", "T02", "T03", "T04", "T05", "T06"):
            qa_removed = remove_qa_nodes(gltf)

        extra_info: dict[str, Any] = {}
        if tid == "T01":
            extra_info = process_t01_overhangs_and_layers(gltf, bin_data, t["dimensions"])
        elif tid == "T03":
            extra_info = process_t03_anomalies_and_overhang(gltf, bin_data, t["dimensions"])

        compact_unused_vertices_in_meshes(gltf, bin_data)
        uv_fixed = fix_zero_span_uvs(gltf, bin_data)
        inv_prims_fixed, inv_tris_fixed = fix_inverted_normals(gltf, bin_data)

        gltf, bin_data = compact_and_gc_glb(gltf, bin_data)
        write_glb(path, gltf, bin_data)

        rep = audit_tile(t)
        after_reports.append(rep)
        print(
            f"  [{tid}] QA_rm={qa_removed}, zUV_fix={uv_fixed}, inv_fix={inv_prims_fixed}p/{inv_tris_fixed}t, "
            f"extra={extra_info}"
        )
        print(
            f"       -> tris={rep['tris']:,}/{rep['budget']:,} ({rep['budget_pct']}%), "
            f"zUV={rep['zuv_prims']}, invP={rep['inv_prims']}({rep['inv_tris']}), "
            f"QA={rep['qa_nodes']}, negDet={rep['neg_det']}, "
            f"bbox={rep['bbox_w']}x{rep['bbox_d']} (dw={rep['dw']}, dd={rep['dd']}), "
            f"imgs={rep['images']}, epoch={rep['grid_epoch']}"
        )

    # Kiểm tra cổng PASS 100%
    all_ok = True
    print("\n=== TỔNG HỢP KIỂM TOÁN SAU SỬA (8/8 Ô) ===")
    for rep in after_reports:
        tid = rep["tile_id"]
        min_poly = int(math.floor(rep["budget"] * 0.85))
        ok = (
            rep["zuv_prims"] == 0
            and rep["inv_prims"] == 0
            and rep["inv_tris"] == 0
            and rep["qa_nodes"] == 0
            and rep["neg_det"] == 0
            and rep["dw"] <= 8.0
            and rep["dd"] <= 8.0
            and min_poly <= rep["tris"] <= rep["budget"]
            and rep["grid_epoch"] == "v2_satellite_1to1"
            and isinstance(rep["v2_bounds_plan"], dict)
        )
        if not ok:
            all_ok = False
        b = before_reports[tid]
        print(
            f"  {'PASS' if ok else 'FAIL'} {tid}: tris {b['tris']:,} -> {rep['tris']:,} ({rep['budget_pct']}%), "
            f"zUV {b['zuv_prims']} -> {rep['zuv_prims']}, "
            f"inv {b['inv_prims']}p({b['inv_tris']}t) -> {rep['inv_prims']}p({rep['inv_tris']}t), "
            f"QA {b['qa_nodes']} -> {rep['qa_nodes']}, "
            f"bbox {b['bbox_w']}x{b['bbox_d']} -> {rep['bbox_w']}x{rep['bbox_d']}"
        )

    elapsed = time.time() - t0
    print(f"\nHoàn tất trong {elapsed:.2f}s. Kết quả chung: {'ALL 8/8 PASS' if all_ok else 'CÓ LỖI CẦN XỬ LÝ'}")
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
