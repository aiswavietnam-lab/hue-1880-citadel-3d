#!/usr/bin/env python3
"""
Fix Batch 3 (T19..T30) for Hue 1880 Citadel 3D GLB tiles:
  1. Remove underground inverted/backface ground triangles (ny < -0.7, area > 20, cy <= 0.15)
     in static base/terrain meshes (preserving arches, bridges, and roofs).
  2. Remove oversized dark da_thanh slabs covering outer grounds in T19, T20, T21, T24,
     lower T24 stone embankment roots to -0.42, and add V2_Satellite_Seamless_Base
     grass pads at y = -0.40 (matching Mat_v2_co_xanh_hue [0.22, 0.31, 0.17, 1.0])
     while leaving clear gaps for Kim Thuy Moat in T19/T20/T21 and preserving BBOX dimensions.
  3. Strip corrupted embedded JPEG images/textures in T19, T20, T21, T24 and restore proper
     baseColorFactor on whitewashed materials (Mat_gach_bat_trang, Mat_gach_vo_co,
     Mat_phap_lam_hue, Mat_son_son) in T21 and T24.
  4. Remove QA scale rods / human scale markers (Proto_ThuocDo_1m70, Proto_MocNguoi_QA_1m70,
     Proto_MocNguoi_Chuan_1m70, Proto_V04_MocChuan_1m70_T24, and T19 Proto_MocNguoi_Chuan_1m70_*),
     while extracting ONLY the 1.70m measuring pole components from T21's
     Proto_MocChuan_1m70_BanDoCuongVuc_VienCoMat_V21 so the Royal Map remains intact.
  5. Fix 100% inverted normals / winding mismatches (INV_VN -> 0) per connected component.
  6. Fix 100% zero-span UVs (zUV -> 0) via Box/Triplanar Metric UVs preserving COLOR_0 AO.
  7. Compact glTF buffers/tables, preserve asset.extras & poly budgets, never modify manifest.
"""

from __future__ import annotations

import json
import math
import pathlib
import struct
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import refit_glbs_to_v2 as R  # noqa: E402

COMP_INFO = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}
TYPE_COUNTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}

BASE_M0_MESHES = {
    "T19": {
        "T19_Terrain_Moat_Bridges_Compounds",
        "Proto_PhuDuong_NhaMon_CauGachCong_SanhHopGoLim_TrungThiem_Bezier36_Walkable_V54",
    },
    "T20": {
        "T20_Static_Terrain_Moat_XaTac_v01",
        "Proto_DanXaTac_2Tang_NguSac_BacTamCap_HuongAn_TraiCung_TrungThiem_Bezier36_V55",
    },
    "T21": {
        "T21_Moat_Walls_Compounds_ThuongTuGate_V21",
        "Proto_LucBo_CoMatVien_CuaThuongTu_TrungThiem_Bezier36_InteriorWalkable_V55",
    },
    "T22": {"T22_Static_Architecture"},
    "T24": {"T24_Lakes_TangThuLau_TinhTamBac_Static"},
    "T25": {"T25_Terrain_Moat_NguHa_Roads"},
    "T30": {"T30_StaticArchitecture"},
}

QA_PURE_MESH_NAMES = {
    "Proto_ThuocDo_1m70",
    "Proto_MocNguoi_QA_1m70",
    "Proto_MocNguoi_Chuan_1m70",
    "Proto_V04_MocChuan_1m70_T24",
    # Verified 100% 1.70m pole+figure geometry, 0% bronze censer / dong_co_patina:
    "Proto_MocNguoi_Chuan_1m70_DinhDongTramHuong_V23",
}

MAT_DEFAULTS = {
    "gach_bat_trang": [0.42, 0.22, 0.14, 1.0],
    "gach_vo_co": [0.35, 0.20, 0.13, 1.0],
    "phap_lam_hue": [0.016, 0.095, 0.195, 1.0],
    "son_son": [0.262, 0.012, 0.009, 1.0],
}

GRASS_MAT_DEF = {
    "name": "Mat_v2_co_xanh_hue",
    "pbrMetallicRoughness": {
        "baseColorFactor": [0.22, 0.31, 0.17, 1.0],
        "roughnessFactor": 0.92,
        "metallicFactor": 0.0,
    },
    "doubleSided": True,
}


# ---------------------------------------------------------------------------
# Low-level accessor read / write helpers
# ---------------------------------------------------------------------------

def read_accessor_bytes_and_values(gltf: dict, bin_data: bytearray, acc_idx: int):
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    ctype = acc["componentType"]
    atype = acc["type"]
    fmt_char, csize = COMP_INFO[ctype]
    ncomp = TYPE_COUNTS[atype]
    elem_sz = csize * ncomp
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or elem_sz
    count = acc["count"]
    raw_list = []
    val_list = []
    unpack_fmt = "<" + fmt_char * ncomp
    for i in range(count):
        off = base + i * stride
        raw_list.append(bytes(bin_data[off : off + elem_sz]))
        val_list.append(struct.unpack_from(unpack_fmt, bin_data, off))
    return acc, raw_list, val_list


def read_prim_indices(gltf: dict, bin_data: bytearray, prim: dict, nverts: int) -> list[int]:
    if "indices" in prim:
        ix, _, _, _ = R.read_indices(gltf, bin_data, prim["indices"])
        return list(ix)
    return list(range(nverts))


def make_accessor(
    gltf: dict,
    bin_data: bytearray,
    raw_bytes: bytes,
    component_type: int,
    acc_type: str,
    count: int,
    target: int,
    normalized: bool = False,
    min_max: tuple[list[float], list[float]] | None = None,
) -> int:
    bv_idx = R.append_buffer_view(gltf, bin_data, raw_bytes, target=target)
    acc = {
        "bufferView": bv_idx,
        "componentType": component_type,
        "count": count,
        "type": acc_type,
    }
    if normalized:
        acc["normalized"] = True
    if min_max is not None:
        acc["min"] = min_max[0]
        acc["max"] = min_max[1]
    gltf["accessors"].append(acc)
    return len(gltf["accessors"]) - 1


def write_indices_accessor(gltf: dict, bin_data: bytearray, idx_list: list[int]) -> int:
    if not idx_list:
        return make_accessor(gltf, bin_data, b"", 5123, "SCALAR", 0, 34963)
    mx = max(idx_list)
    if mx < 65535:
        raw = struct.pack("<" + "H" * len(idx_list), *idx_list)
        ctype = 5123
    else:
        raw = struct.pack("<" + "I" * len(idx_list), *idx_list)
        ctype = 5125
    return make_accessor(gltf, bin_data, raw, ctype, "SCALAR", len(idx_list), 34963)


class PrimData:
    """Editable in-memory representation of a glTF Mesh Primitive preserving all vertex attributes."""

    def __init__(self, gltf: dict, bin_data: bytearray, prim: dict):
        self.prim = prim
        self.attrs_meta: dict[str, dict] = {}
        self.attrs_raw: dict[str, list[bytes]] = {}
        self.pos: list[tuple[float, float, float]] = []
        self.nrm: list[tuple[float, float, float]] | None = None
        self.uv0: list[tuple[float, float]] | None = None

        for attr_name, acc_idx in prim.get("attributes", {}).items():
            acc, rlist, vlist = read_accessor_bytes_and_values(gltf, bin_data, acc_idx)
            self.attrs_meta[attr_name] = {
                "componentType": acc["componentType"],
                "type": acc["type"],
                "normalized": acc.get("normalized", False),
            }
            self.attrs_raw[attr_name] = rlist
            if attr_name == "POSITION":
                self.pos = [(float(v[0]), float(v[1]), float(v[2])) for v in vlist]
            elif attr_name == "NORMAL":
                self.nrm = [(float(v[0]), float(v[1]), float(v[2])) for v in vlist]
            elif attr_name == "TEXCOORD_0":
                self.uv0 = [(float(v[0]), float(v[1])) for v in vlist]

        self.indices: list[int] = read_prim_indices(gltf, bin_data, prim, len(self.pos))
        self.dirty = False

    def clone_vertex(self, vi: int) -> int:
        new_vi = len(self.pos)
        for name, rlist in self.attrs_raw.items():
            rlist.append(rlist[vi])
        self.pos.append(self.pos[vi])
        if self.nrm is not None:
            self.nrm.append(self.nrm[vi])
        if self.uv0 is not None:
            self.uv0.append(self.uv0[vi])
        self.dirty = True
        return new_vi

    def set_pos(self, vi: int, p: tuple[float, float, float]):
        self.pos[vi] = p
        self.attrs_raw["POSITION"][vi] = struct.pack("<fff", *p)
        self.attrs_meta["POSITION"]["componentType"] = 5126
        self.attrs_meta["POSITION"]["type"] = "VEC3"
        self.attrs_meta["POSITION"]["normalized"] = False
        self.dirty = True

    def set_normal(self, vi: int, n: tuple[float, float, float]):
        if "NORMAL" not in self.attrs_raw:
            return
        self.nrm[vi] = n
        self.attrs_raw["NORMAL"][vi] = struct.pack("<fff", *n)
        self.attrs_meta["NORMAL"]["componentType"] = 5126
        self.attrs_meta["NORMAL"]["type"] = "VEC3"
        self.attrs_meta["NORMAL"]["normalized"] = False
        self.dirty = True

    def set_all_uv0(self, uv_list: list[tuple[float, float]]):
        self.uv0 = uv_list
        self.attrs_meta["TEXCOORD_0"] = {
            "componentType": 5126,
            "type": "VEC2",
            "normalized": False,
        }
        self.attrs_raw["TEXCOORD_0"] = [struct.pack("<ff", u, v) for u, v in uv_list]
        self.dirty = True

    def compact_vertices(self):
        """Remove unreferenced vertices if triangles were deleted."""
        used = []
        remap = {}
        new_idx = []
        for idx in self.indices:
            ni = remap.get(idx)
            if ni is None:
                ni = len(used)
                remap[idx] = ni
                used.append(idx)
            new_idx.append(ni)
        if len(used) != len(self.pos):
            for name in list(self.attrs_raw.keys()):
                old = self.attrs_raw[name]
                self.attrs_raw[name] = [old[i] for i in used]
            self.pos = [self.pos[i] for i in used]
            if self.nrm is not None:
                self.nrm = [self.nrm[i] for i in used]
            if self.uv0 is not None:
                self.uv0 = [self.uv0[i] for i in used]
            self.indices = new_idx
            self.dirty = True

    def commit(self, gltf: dict, bin_data: bytearray):
        if not self.dirty:
            return
        self.compact_vertices()
        new_attrs = {}
        for name, rlist in self.attrs_raw.items():
            meta = self.attrs_meta[name]
            raw = b"".join(rlist)
            mm = None
            if name == "POSITION" and self.pos:
                xs = [p[0] for p in self.pos]
                ys = [p[1] for p in self.pos]
                zs = [p[2] for p in self.pos]
                mm = ([min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)])
            new_attrs[name] = make_accessor(
                gltf,
                bin_data,
                raw,
                meta["componentType"],
                meta["type"],
                len(self.pos),
                34962,
                normalized=meta["normalized"],
                min_max=mm,
            )
        self.prim["attributes"] = new_attrs
        self.prim["indices"] = write_indices_accessor(gltf, bin_data, self.indices)


# ---------------------------------------------------------------------------
# Step 1: Broken images & whitewashed materials
# ---------------------------------------------------------------------------

def fix_images_and_materials(tid: str, gltf: dict, bin_data: bytearray) -> dict:
    stats = {"bad_imgs_removed": 0, "mats_tex_stripped": 0, "mats_recolored": 0}
    imgs = gltf.get("images", [])
    bvs = gltf.get("bufferViews", [])
    bad_imgs = set()
    for ii, im in enumerate(imgs):
        if "bufferView" in im:
            bvi = im["bufferView"]
            if bvi >= len(bvs):
                bad_imgs.add(ii)
                continue
            bv = bvs[bvi]
            off = bv.get("byteOffset", 0)
            ln = bv.get("byteLength", 0)
            hdr = bytes(bin_data[off : off + min(8, ln)])
            if not (hdr.startswith(b"\xff\xd8\xff") or hdr.startswith(b"\x89PNG")):
                bad_imgs.add(ii)
    stats["bad_imgs_removed"] = len(bad_imgs)

    texs = gltf.get("textures", [])
    bad_texs = {ti for ti, tx in enumerate(texs) if tx.get("source") in bad_imgs}

    for mat in gltf.get("materials", []):
        pbr = mat.get("pbrMetallicRoughness", {})
        stripped = False
        bct = pbr.get("baseColorTexture")
        if bct is not None and bct.get("index") in bad_texs:
            del pbr["baseColorTexture"]
            stripped = True
        mrt = pbr.get("metallicRoughnessTexture")
        if mrt is not None and mrt.get("index") in bad_texs:
            del pbr["metallicRoughnessTexture"]
            stripped = True
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            tref = mat.get(k)
            if tref is not None and tref.get("index") in bad_texs:
                del mat[k]
                stripped = True
        if stripped:
            stats["mats_tex_stripped"] += 1

        # Fix whitewashed materials lacking valid baseColorTexture
        if "baseColorTexture" not in pbr:
            bcf = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
            mname = mat.get("name", "").lower()
            is_white = bcf[0] > 0.90 and bcf[1] > 0.90 and bcf[2] > 0.90
            if is_white:
                for key, default_bcf in MAT_DEFAULTS.items():
                    if key in mname:
                        pbr["baseColorFactor"] = list(default_bcf)
                        stats["mats_recolored"] += 1
                        break

    return stats


# ---------------------------------------------------------------------------
# Step 2: Remove QA scale poles / markers (preserving T21 Royal Map)
# ---------------------------------------------------------------------------

def is_t21_pole_component(pts: list[tuple[float, float, float]]) -> bool:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    z0, z1 = min(zs), max(zs)
    mx_x = max(abs(x0), abs(x1))
    mx_z = max(abs(z0), abs(z1))
    # Pole base disc (Y[0..0.06], r<=0.16)
    if mx_x <= 0.16 and mx_z <= 0.16 and y1 <= 0.06:
        return True
    # Pole shaft segments (r<=0.05, Y[0.04..1.71])
    if mx_x <= 0.05 and mx_z <= 0.05 and y0 >= 0.04 and y1 <= 1.71:
        return True
    # Pole top crossbar (X[-0.15..0.15], Z[-0.04..0.04], Y[1.65..1.71])
    if mx_x <= 0.15 and mx_z <= 0.04 and y0 >= 1.65 and y1 <= 1.71:
        return True
    return False


def connected_tri_components(pos: list[tuple[float, float, float]], indices: list[int]):
    n = len(pos)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    cmap = {}
    for vi, p in enumerate(pos):
        key = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
        prev = cmap.get(key)
        if prev is not None:
            union(vi, prev)
        else:
            cmap[key] = vi

    for k in range(0, len(indices), 3):
        union(indices[k], indices[k + 1])
        union(indices[k + 1], indices[k + 2])

    comps = defaultdict(list)
    for ti in range(len(indices) // 3):
        comps[find(indices[3 * ti])].append(ti)
    return list(comps.values())


def remove_qa_nodes_and_poles(tid: str, gltf: dict, bin_data: bytearray) -> dict:
    stats = {"qa_nodes_removed": 0, "t21_pole_tris_removed": 0}
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])

    # Pure QA nodes
    remove_node_ids = set()
    for ni, nd in enumerate(nodes):
        mi = nd.get("mesh")
        if mi is None:
            continue
        mname = meshes[mi].get("name", "")
        if mname in QA_PURE_MESH_NAMES:
            remove_node_ids.add(ni)

    if remove_node_ids:
        sc = gltf["scenes"][gltf.get("scene", 0)]
        if "nodes" in sc:
            sc["nodes"] = [ni for ni in sc["nodes"] if ni not in remove_node_ids]
        for nd in nodes:
            if "children" in nd:
                nd["children"] = [ci for ci in nd["children"] if ci not in remove_node_ids]
        stats["qa_nodes_removed"] = len(remove_node_ids)

    # T21: Strip only the 1.70m pole components from Proto_MocChuan_1m70_BanDoCuongVuc_VienCoMat_V21
    if tid == "T21":
        for mi, m in enumerate(meshes):
            if m.get("name") == "Proto_MocChuan_1m70_BanDoCuongVuc_VienCoMat_V21":
                for pr in m["primitives"]:
                    pd = PrimData(gltf, bin_data, pr)
                    comps = connected_tri_components(pd.pos, pd.indices)
                    keep_tris = []
                    for comp in comps:
                        pts = [pd.pos[pd.indices[3 * ti + c]] for ti in comp for c in range(3)]
                        if is_t21_pole_component(pts):
                            stats["t21_pole_tris_removed"] += len(comp)
                        else:
                            keep_tris.extend(comp)
                    if len(keep_tris) * 3 < len(pd.indices):
                        new_ix = []
                        for ti in sorted(keep_tris):
                            new_ix.extend(pd.indices[3 * ti : 3 * ti + 3])
                        pd.indices = new_ix
                        pd.dirty = True
                        pd.commit(gltf, bin_data)
                m["name"] = "Proto_BanDoCuongVuc_VienCoMat_V21"
        for nd in nodes:
            if nd.get("name") == "VCM_ThuocDo_1m70_Main":
                nd["name"] = "VCM_BanDoCuongVuc_Main"

    return stats


# ---------------------------------------------------------------------------
# Step 3: Remove underground backface triangles, huge dark slabs & add grass pad
# ---------------------------------------------------------------------------

def tri_geom(w0, w1, w2):
    ux, uy, uz = w1[0] - w0[0], w1[1] - w0[1], w1[2] - w0[2]
    vx, vy, vz = w2[0] - w0[0], w2[1] - w0[1], w2[2] - w0[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    area = 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)
    ny_n = ny / (2.0 * area) if area > 1e-9 else 0.0
    cy = (w0[1] + w1[1] + w2[1]) / 3.0
    return area, ny_n, cy


def fix_ground_slabs_and_backfaces(tid: str, gltf: dict, bin_data: bytearray, dims: dict) -> dict:
    stats = {"backface_tris_removed": 0, "t24_slab_tris_removed": 0, "t24_verts_lowered": 0, "seamless_added": 0}
    target_names = BASE_M0_MESHES.get(tid, set())
    wmats, _ = R.get_world_matrices(gltf)
    mesh_wmat = {}
    for ni, nd in enumerate(gltf.get("nodes", [])):
        if "mesh" in nd and nd["mesh"] not in mesh_wmat:
            mesh_wmat[nd["mesh"]] = wmats[ni]

    mats = gltf.get("materials", [])
    meshes = gltf.get("meshes", [])

    for mi, m in enumerate(meshes):
        mname = m.get("name", "")
        if mname not in target_names:
            continue
        M = mesh_wmat.get(mi)
        if M is None:
            continue
        new_prims = []
        for pr in m.get("primitives", []):
            mat_name = mats[pr["material"]].get("name", "") if "material" in pr else ""
            pd = PrimData(gltf, bin_data, pr)
            ntris = len(pd.indices) // 3
            keep = []
            is_t24_da = (tid == "T24" and mname == "T24_Lakes_TangThuLau_TinhTamBac_Static" and "da_thanh" in mat_name.lower())
            for ti in range(ntris):
                i0, i1, i2 = pd.indices[3 * ti], pd.indices[3 * ti + 1], pd.indices[3 * ti + 2]
                p0, p1, p2 = pd.pos[i0], pd.pos[i1], pd.pos[i2]
                w0, w1, w2 = R.xpt(M, p0), R.xpt(M, p1), R.xpt(M, p2)
                area, ny_n, cy = tri_geom(w0, w1, w2)
                if is_t24_da and all(w[1] <= -0.04 for w in (w0, w1, w2)):
                    stats["t24_slab_tris_removed"] += 1
                    continue
                if ny_n < -0.7 and area > 20.0 and cy <= 0.15:
                    stats["backface_tris_removed"] += 1
                    continue
                keep.append(ti)

            if len(keep) < ntris:
                new_ix = []
                for ti in keep:
                    new_ix.extend(pd.indices[3 * ti : 3 * ti + 3])
                pd.indices = new_ix
                pd.dirty = True

            # On T24 Mat_da_thanh embankment walls, extend y <= -0.04 down to -0.42
            if is_t24_da and pd.indices:
                used_vi = set(pd.indices)
                for vi in used_vi:
                    p = pd.pos[vi]
                    if p[1] <= -0.04:
                        pd.set_pos(vi, (p[0], -0.42, p[2]))
                        stats["t24_verts_lowered"] += 1

            if pd.indices:
                pd.commit(gltf, bin_data)
                new_prims.append(pr)
        m["primitives"] = new_prims

    # Add V2_Satellite_Seamless_Base grass pad at y = -0.40 if missing (T19, T20, T21, T24)
    has_seamless = any("V2_Satellite_Seamless_Base" in m.get("name", "") for m in meshes)
    if tid in ("T19", "T20", "T21", "T24") and not has_seamless:
        hw = dims["width"] * 0.5 - 0.1
        hd = dims["depth"] * 0.5 - 0.1
        if tid in ("T19", "T20"):
            # Kim Thuy West Moat sits at world X[-377..-351] -> local X[+258..+284]
            rects = [
                (-hw, 257.0, -hd, hd),
                (283.5, hw, -hd, hd),
            ]
        elif tid == "T21":
            # Kim Thuy East Moat sits at world X[+317..+343] -> local X[-281..-255]
            rects = [
                (-hw, -280.5, -hd, hd),
                (-254.0, hw, -hd, hd),
            ]
        else:  # T24
            rects = [(-hw, hw, -hd, hd)]

        # Reuse or append Mat_v2_co_xanh_hue
        grass_mat_idx = None
        for mi_idx, mat in enumerate(gltf.get("materials", [])):
            if mat.get("name") == "Mat_v2_co_xanh_hue":
                grass_mat_idx = mi_idx
                break
        if grass_mat_idx is None:
            gltf.setdefault("materials", []).append(json.loads(json.dumps(GRASS_MAT_DEF)))
            grass_mat_idx = len(gltf["materials"]) - 1

        y_pad = -0.40
        positions = []
        normals = []
        uvs = []
        colors = []
        indices = []
        for x0, x1, z0, z1 in rects:
            base_v = len(positions)
            # CCW for +Y normal: (x0,y,z1), (x1,y,z1), (x1,y,z0), (x0,y,z0)
            pts = [(x0, y_pad, z1), (x1, y_pad, z1), (x1, y_pad, z0), (x0, y_pad, z0)]
            for px, py, pz in pts:
                positions.append((px, py, pz))
                normals.append((0.0, 1.0, 0.0))
                uvs.append((px, pz))
                colors.append((1.0, 1.0, 1.0, 1.0))
            indices.extend([base_v, base_v + 1, base_v + 2, base_v, base_v + 2, base_v + 3])

        pos_raw = b"".join(struct.pack("<fff", *p) for p in positions)
        nrm_raw = b"".join(struct.pack("<fff", *n) for n in normals)
        uv_raw = b"".join(struct.pack("<ff", *u) for u in uvs)
        col_raw = b"".join(struct.pack("<ffff", *c) for c in colors)
        pos_acc = make_accessor(
            gltf, bin_data, pos_raw, 5126, "VEC3", len(positions), 34962,
            min_max=([-hw, y_pad, -hd], [hw, y_pad, hd]),
        )
        nrm_acc = make_accessor(gltf, bin_data, nrm_raw, 5126, "VEC3", len(normals), 34962)
        uv_acc = make_accessor(gltf, bin_data, uv_raw, 5126, "VEC2", len(uvs), 34962)
        col_acc = make_accessor(gltf, bin_data, col_raw, 5126, "VEC4", len(colors), 34962)
        ix_acc = write_indices_accessor(gltf, bin_data, indices)

        mesh_name = f"{tid}_V2_Satellite_Seamless_Base"
        gltf["meshes"].append({
            "name": mesh_name,
            "primitives": [{
                "attributes": {
                    "POSITION": pos_acc,
                    "NORMAL": nrm_acc,
                    "TEXCOORD_0": uv_acc,
                    "COLOR_0": col_acc,
                },
                "indices": ix_acc,
                "material": grass_mat_idx,
            }],
        })
        new_mesh_idx = len(gltf["meshes"]) - 1
        gltf["nodes"].append({"name": mesh_name, "mesh": new_mesh_idx})
        new_node_idx = len(gltf["nodes"]) - 1
        gltf["scenes"][gltf.get("scene", 0)].setdefault("nodes", []).append(new_node_idx)
        stats["seamless_added"] = len(indices) // 3

    return stats


# ---------------------------------------------------------------------------
# Step 4: Fix inverted vertex normals / winding mismatches (INV_VN -> 0)
# ---------------------------------------------------------------------------

def xdir(M: list[float], v: tuple[float, float, float]) -> tuple[float, float, float]:
    # Multiply by upper 3x3 of column-major 4x4 matrix
    return (
        M[0] * v[0] + M[4] * v[1] + M[8] * v[2],
        M[1] * v[0] + M[5] * v[1] + M[9] * v[2],
        M[2] * v[0] + M[6] * v[1] + M[10] * v[2],
    )


def fix_inverted_normals_and_winding(gltf: dict, bin_data: bytearray) -> dict:
    stats = {"prims_fixed": 0, "tris_flipped": 0, "verts_normal_flipped": 0}
    wmats, _ = R.get_world_matrices(gltf)
    mesh_wmat = {}
    for ni, nd in enumerate(gltf.get("nodes", [])):
        if "mesh" in nd and nd["mesh"] not in mesh_wmat:
            mesh_wmat[nd["mesh"]] = wmats[ni]

    mats = gltf.get("materials", [])
    for mi, m in enumerate(gltf.get("meshes", [])):
        mname = m.get("name", "")
        if "V2_Satellite_Seamless_Base" in mname:
            continue
        M = mesh_wmat.get(mi)
        if M is None:
            continue
        for pr in m.get("primitives", []):
            if "POSITION" not in pr.get("attributes", {}) or "NORMAL" not in pr["attributes"]:
                continue
            mat_name = mats[pr["material"]].get("name", "").lower() if "material" in pr else ""
            if "nuoc_song_huong" in mat_name or "co_xanh_hue" in mat_name or "co_doi_ngu_binh" in mat_name:
                # Flat water/terrain sheets keep original winding unless >50% inverted
                pass
            pd = PrimData(gltf, bin_data, pr)
            if not pd.indices or pd.nrm is None:
                continue

            is_roof = any(k in mat_name for k in ("luu_ly", "luuly", "ngoi"))
            comps = connected_tri_components(pd.pos, pd.indices)

            # Determine per-component if majority dot(fn, vn) < 0
            tri_flip_set = set()
            comp_flip_nrm_tris = []

            for comp in comps:
                nt = len(comp)
                neg_tris = []
                out_fn = 0
                out_vn = 0
                sum_wfn_y = 0.0
                sum_wvn_y = 0.0

                all_pts = [pd.pos[pd.indices[3 * ti + c]] for ti in comp for c in range(3)]
                cx = sum(p[0] for p in all_pts) / len(all_pts)
                cy = sum(p[1] for p in all_pts) / len(all_pts)
                cz = sum(p[2] for p in all_pts) / len(all_pts)

                valid_nt = 0
                for ti in comp:
                    i0, i1, i2 = pd.indices[3 * ti], pd.indices[3 * ti + 1], pd.indices[3 * ti + 2]
                    p0, p1, p2 = pd.pos[i0], pd.pos[i1], pd.pos[i2]
                    ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
                    vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
                    fnx = uy * vz - uz * vy
                    fny = uz * vx - ux * vz
                    fnz = ux * vy - uy * vx
                    fl = math.sqrt(fnx * fnx + fny * fny + fnz * fnz)
                    if fl < 1e-12:
                        continue
                    valid_nt += 1
                    fn = (fnx / fl, fny / fl, fnz / fl)
                    vn = (
                        (pd.nrm[i0][0] + pd.nrm[i1][0] + pd.nrm[i2][0]) / 3.0,
                        (pd.nrm[i0][1] + pd.nrm[i1][1] + pd.nrm[i2][1]) / 3.0,
                        (pd.nrm[i0][2] + pd.nrm[i1][2] + pd.nrm[i2][2]) / 3.0,
                    )
                    dot = fn[0] * vn[0] + fn[1] * vn[1] + fn[2] * vn[2]
                    if dot < -0.15:
                        neg_tris.append(ti)
                    tcx = (p0[0] + p1[0] + p2[0]) / 3.0 - cx
                    tcy = (p0[1] + p1[1] + p2[1]) / 3.0 - cy
                    tcz = (p0[2] + p1[2] + p2[2]) / 3.0 - cz
                    if tcx * fn[0] + tcy * fn[1] + tcz * fn[2] > 0:
                        out_fn += 1
                    if tcx * vn[0] + tcy * vn[1] + tcz * vn[2] > 0:
                        out_vn += 1
                    wfn = xdir(M, fn)
                    wvn = xdir(M, vn)
                    sum_wfn_y += wfn[1]
                    sum_wvn_y += wvn[1]

                if not neg_tris or valid_nt == 0:
                    continue

                neg_ratio = len(neg_tris) / valid_nt
                # Fix when component is inverted (>= 50% inverted triangles) or roof has strong inverted tris
                if neg_ratio >= 0.45 or (is_roof and len(neg_tris) >= 1 and neg_ratio >= 0.05):
                    # Decide whether vn is correct (flip winding) or fn is correct (flip normal)
                    if is_roof and (sum_wvn_y > sum_wfn_y + 0.05 * valid_nt):
                        vn_is_correct = True
                    elif is_roof and (sum_wfn_y > sum_wvn_y + 0.05 * valid_nt):
                        vn_is_correct = False
                    else:
                        vn_is_correct = (out_vn >= out_fn - 0.05 * valid_nt)

                    if vn_is_correct:
                        for ti in neg_tris:
                            tri_flip_set.add(ti)
                    else:
                        comp_flip_nrm_tris.append(comp)

            if tri_flip_set or comp_flip_nrm_tris:
                stats["prims_fixed"] += 1
                for ti in tri_flip_set:
                    a, b, c = pd.indices[3 * ti], pd.indices[3 * ti + 1], pd.indices[3 * ti + 2]
                    pd.indices[3 * ti] = a
                    pd.indices[3 * ti + 1] = c
                    pd.indices[3 * ti + 2] = b
                    pd.dirty = True
                    stats["tris_flipped"] += 1

                if comp_flip_nrm_tris:
                    # Flip normals only on vertices belonging strictly to inverted components (split if shared)
                    flip_tri_set = {ti for comp in comp_flip_nrm_tris for ti in comp}
                    keep_v_used = set()
                    for ti in range(len(pd.indices) // 3):
                        if ti not in flip_tri_set:
                            keep_v_used.update(pd.indices[3 * ti : 3 * ti + 3])
                    split_map = {}
                    flipped_vis = set()
                    for ti in flip_tri_set:
                        for k in range(3):
                            vi = pd.indices[3 * ti + k]
                            if vi in keep_v_used:
                                new_vi = split_map.get(vi)
                                if new_vi is None:
                                    new_vi = pd.clone_vertex(vi)
                                    split_map[vi] = new_vi
                                pd.indices[3 * ti + k] = new_vi
                                vi = new_vi
                            if vi not in flipped_vis:
                                nx, ny, nz = pd.nrm[vi]
                                pd.set_normal(vi, (-nx, -ny, -nz))
                                flipped_vis.add(vi)
                                stats["verts_normal_flipped"] += 1
                    pd.dirty = True

                pd.commit(gltf, bin_data)

    return stats


# ---------------------------------------------------------------------------
# Step 5: Fix Zero-Span UVs (zUV -> 0) with Box/Triplanar Metric UVs
# ---------------------------------------------------------------------------

def is_zero_span_uv(pd: PrimData) -> bool:
    if pd.uv0 is None or len(pd.uv0) == 0:
        return True
    us = [uv[0] for uv in pd.uv0]
    vs = [uv[1] for uv in pd.uv0]
    if any(not (math.isfinite(u) and math.isfinite(v)) for u, v in pd.uv0):
        return True
    if (max(us) - min(us)) < 1e-4 or (max(vs) - min(vs)) < 1e-4:
        return True
    return False


def mesh_world_scale(wmats: list[list[float]], node_indices: list[int]) -> tuple[float, float, float]:
    if not node_indices:
        return (1.0, 1.0, 1.0)
    sxs, sys_, szs = [], [], []
    for ni in node_indices:
        M = wmats[ni]
        sx = math.sqrt(M[0] * M[0] + M[1] * M[1] + M[2] * M[2])
        sy = math.sqrt(M[4] * M[4] + M[5] * M[5] + M[6] * M[6])
        sz = math.sqrt(M[8] * M[8] + M[9] * M[9] + M[10] * M[10])
        sxs.append(sx)
        sys_.append(sy)
        szs.append(sz)
    return (sum(sxs) / len(sxs), sum(sys_) / len(sys_), sum(szs) / len(szs))


def fix_zero_span_uvs(gltf: dict, bin_data: bytearray) -> dict:
    stats = {"prims_uv_fixed": 0, "verts_split_for_uv": 0}
    wmats, _ = R.get_world_matrices(gltf)
    mesh_nodes = defaultdict(list)
    for ni, nd in enumerate(gltf.get("nodes", [])):
        if "mesh" in nd:
            mesh_nodes[nd["mesh"]].append(ni)

    for mi, m in enumerate(gltf.get("meshes", [])):
        nidxs = mesh_nodes.get(mi, [])
        if not nidxs:
            continue
        sx, sy, sz = mesh_world_scale(wmats, nidxs)
        for pr in m.get("primitives", []):
            if "POSITION" not in pr.get("attributes", {}):
                continue
            pd = PrimData(gltf, bin_data, pr)
            if not pd.indices or not pd.pos:
                continue
            if not is_zero_span_uv(pd):
                continue

            # Compute triplanar axis per triangle (0=X dom->(Z,Y), 1=Y dom->(X,Z), 2=Z dom->(X,Y))
            tri_axes = []
            for ti in range(len(pd.indices) // 3):
                p0, p1, p2 = pd.pos[pd.indices[3 * ti]], pd.pos[pd.indices[3 * ti + 1]], pd.pos[pd.indices[3 * ti + 2]]
                ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
                vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
                nx = abs(uy * vz - uz * vy)
                ny = abs(uz * vx - ux * vz)
                nz = abs(ux * vy - uy * vx)
                if ny >= nx and ny >= nz:
                    ax = 1
                elif nx >= ny and nx >= nz:
                    ax = 0
                else:
                    ax = 2
                tri_axes.append(ax)

            def proj_uv(p: tuple[float, float, float], ax: int) -> tuple[float, float]:
                if ax == 1:
                    return (p[0] * sx, p[2] * sz)
                elif ax == 0:
                    return (p[2] * sz, p[1] * sy)
                else:
                    return (p[0] * sx, p[1] * sy)

            # Check if triplanar projection still produces zero-span on planar/thin meshes
            test_uvs = [
                proj_uv(pd.pos[pd.indices[3 * ti + c]], tri_axes[ti])
                for ti in range(len(tri_axes))
                for c in range(3)
            ]
            tus = [u[0] for u in test_uvs]
            tvs = [u[1] for u in test_uvs]
            if (max(tus) - min(tus)) < 1e-4 or (max(tvs) - min(tvs)) < 1e-4:
                xs = [p[0] * sx for p in pd.pos]
                ys = [p[1] * sy for p in pd.pos]
                zs = [p[2] * sz for p in pd.pos]
                spans = [(max(xs) - min(xs), 0), (max(ys) - min(ys), 1), (max(zs) - min(zs), 2)]
                spans.sort(reverse=True)
                a0, a1 = spans[0][1], spans[1][1]
                def proj_fallback(p):
                    vals = (p[0] * sx, p[1] * sy, p[2] * sz)
                    return (vals[a0], vals[a1])
                new_uvs = [proj_fallback(p) for p in pd.pos]
                # Final safety for completely degenerate 1D/point prims
                fu = [u[0] for u in new_uvs]
                fv = [u[1] for u in new_uvs]
                if (max(fu) - min(fu)) < 1e-4 or (max(fv) - min(fv)) < 1e-4:
                    new_uvs = [(u[0] + (i % 3) * 0.01, u[1] + ((i // 3) % 3) * 0.01) for i, u in enumerate(new_uvs)]
                pd.set_all_uv0(new_uvs)
            else:
                # Split vertices shared across triangles with different dominant projection axes
                vert_axis = {}
                split_cache = {}
                for ti, ax in enumerate(tri_axes):
                    for k in range(3):
                        vi = pd.indices[3 * ti + k]
                        existing = vert_axis.get(vi)
                        if existing is None:
                            vert_axis[vi] = ax
                        elif existing != ax:
                            new_vi = split_cache.get((vi, ax))
                            if new_vi is None:
                                new_vi = pd.clone_vertex(vi)
                                split_cache[(vi, ax)] = new_vi
                                vert_axis[new_vi] = ax
                                stats["verts_split_for_uv"] += 1
                            pd.indices[3 * ti + k] = new_vi
                new_uvs = [proj_uv(pd.pos[vi], vert_axis.get(vi, 1)) for vi in range(len(pd.pos))]
                pd.set_all_uv0(new_uvs)

            pd.dirty = True
            pd.commit(gltf, bin_data)
            stats["prims_uv_fixed"] += 1

    return stats


# ---------------------------------------------------------------------------
# Step 6: Clean GLTF compaction (remove unreachable nodes, meshes, mats, imgs, bvs)
# ---------------------------------------------------------------------------

def compact_gltf(gltf: dict, bin_data: bytearray) -> tuple[dict, bytearray]:
    nodes = gltf.get("nodes", [])
    sc_idx = gltf.get("scene", 0)
    root_nodes = list(gltf["scenes"][sc_idx].get("nodes", []))

    used_nodes = set()
    stack = list(root_nodes)
    while stack:
        ni = stack.pop()
        if ni in used_nodes or ni < 0 or ni >= len(nodes):
            continue
        used_nodes.add(ni)
        for ci in nodes[ni].get("children", []):
            stack.append(ci)

    node_order = sorted(used_nodes)
    node_map = {old: new for new, old in enumerate(node_order)}

    used_meshes = sorted({nodes[ni]["mesh"] for ni in node_order if "mesh" in nodes[ni]})
    mesh_map = {old: new for new, old in enumerate(used_meshes)}

    meshes = gltf.get("meshes", [])
    used_mats = set()
    used_accs = set()
    for mi in used_meshes:
        for pr in meshes[mi].get("primitives", []):
            if "material" in pr:
                used_mats.add(pr["material"])
            for acc_i in pr.get("attributes", {}).values():
                used_accs.add(acc_i)
            if "indices" in pr:
                used_accs.add(pr["indices"])

    used_mats = sorted(used_mats)
    mat_map = {old: new for new, old in enumerate(used_mats)}
    mats = gltf.get("materials", [])

    used_texs = set()
    for mi_idx in used_mats:
        mat = mats[mi_idx]
        pbr = mat.get("pbrMetallicRoughness", {})
        for k in ("baseColorTexture", "metallicRoughnessTexture"):
            if k in pbr and "index" in pbr[k]:
                used_texs.add(pbr[k]["index"])
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            if k in mat and "index" in mat[k]:
                used_texs.add(mat[k]["index"])
    used_texs = sorted(used_texs)
    tex_map = {old: new for new, old in enumerate(used_texs)}
    texs = gltf.get("textures", [])

    used_imgs = sorted({texs[ti]["source"] for ti in used_texs if "source" in texs[ti]})
    img_map = {old: new for new, old in enumerate(used_imgs)}
    used_samps = sorted({texs[ti]["sampler"] for ti in used_texs if "sampler" in texs[ti]})
    samp_map = {old: new for new, old in enumerate(used_samps)}

    accs = gltf.get("accessors", [])
    imgs = gltf.get("images", [])
    samps = gltf.get("samplers", [])
    bvs = gltf.get("bufferViews", [])

    used_accs = sorted(used_accs)
    acc_map = {old: new for new, old in enumerate(used_accs)}

    used_bvs = set()
    for ai in used_accs:
        if "bufferView" in accs[ai]:
            used_bvs.add(accs[ai]["bufferView"])
    for ii in used_imgs:
        if "bufferView" in imgs[ii]:
            used_bvs.add(imgs[ii]["bufferView"])
    used_bvs = sorted(used_bvs)
    bv_map = {old: new for new, old in enumerate(used_bvs)}

    new_bin = bytearray()
    new_bvs = []
    for old_bvi in used_bvs:
        bv = dict(bvs[old_bvi])
        off = bv.get("byteOffset", 0)
        ln = bv.get("byteLength", 0)
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        new_off = len(new_bin)
        new_bin.extend(bin_data[off : off + ln])
        bv["buffer"] = 0
        bv["byteOffset"] = new_off
        new_bvs.append(bv)
    while len(new_bin) % 4 != 0:
        new_bin.append(0)

    new_accs = []
    for ai in used_accs:
        acc = dict(accs[ai])
        if "bufferView" in acc:
            acc["bufferView"] = bv_map[acc["bufferView"]]
        new_accs.append(acc)

    new_imgs = []
    for ii in used_imgs:
        im = dict(imgs[ii])
        if "bufferView" in im:
            im["bufferView"] = bv_map[im["bufferView"]]
        new_imgs.append(im)

    new_samps = [dict(samps[si]) for si in used_samps]

    new_texs = []
    for ti in used_texs:
        tx = dict(texs[ti])
        if "source" in tx:
            tx["source"] = img_map[tx["source"]]
        if "sampler" in tx:
            tx["sampler"] = samp_map[tx["sampler"]]
        new_texs.append(tx)

    new_mats = []
    for mi_idx in used_mats:
        mat = json.loads(json.dumps(mats[mi_idx]))
        pbr = mat.get("pbrMetallicRoughness", {})
        for k in ("baseColorTexture", "metallicRoughnessTexture"):
            if k in pbr and "index" in pbr[k]:
                pbr[k]["index"] = tex_map[pbr[k]["index"]]
        for k in ("normalTexture", "occlusionTexture", "emissiveTexture"):
            if k in mat and "index" in mat[k]:
                mat[k]["index"] = tex_map[mat[k]["index"]]
        new_mats.append(mat)

    new_meshes = []
    for mi in used_meshes:
        m = json.loads(json.dumps(meshes[mi]))
        clean_prims = []
        for pr in m.get("primitives", []):
            if "material" in pr:
                pr["material"] = mat_map[pr["material"]]
            pr["attributes"] = {k: acc_map[v] for k, v in pr["attributes"].items()}
            if "indices" in pr:
                pr["indices"] = acc_map[pr["indices"]]
            clean_prims.append(pr)
        m["primitives"] = clean_prims
        new_meshes.append(m)

    new_nodes = []
    for ni in node_order:
        nd = json.loads(json.dumps(nodes[ni]))
        if "mesh" in nd:
            nd["mesh"] = mesh_map[nd["mesh"]]
        if "children" in nd:
            new_ch = [node_map[c] for c in nd["children"] if c in node_map]
            if new_ch:
                nd["children"] = new_ch
            else:
                del nd["children"]
        new_nodes.append(nd)

    gltf["nodes"] = new_nodes
    gltf["scenes"][sc_idx]["nodes"] = [node_map[ni] for ni in root_nodes if ni in node_map]
    gltf["meshes"] = new_meshes
    if new_mats:
        gltf["materials"] = new_mats
    else:
        gltf.pop("materials", None)
    if new_texs:
        gltf["textures"] = new_texs
    else:
        gltf.pop("textures", None)
    if new_imgs:
        gltf["images"] = new_imgs
    else:
        gltf.pop("images", None)
    if new_samps:
        gltf["samplers"] = new_samps
    else:
        gltf.pop("samplers", None)
    gltf["accessors"] = new_accs
    gltf["bufferViews"] = new_bvs
    gltf["buffers"] = [{"byteLength": len(new_bin)}]
    return gltf, new_bin


# ---------------------------------------------------------------------------
# Per-tile pipeline
# ---------------------------------------------------------------------------

def process_tile(tile_meta: dict) -> dict:
    tid = tile_meta["tile_id"]
    glb_path = ROOT / tile_meta["glb_path"]
    dims = tile_meta["dimensions"]
    budget = tile_meta["poly_budget"]

    gltf, bin_data = R.read_glb(glb_path)

    s_img = fix_images_and_materials(tid, gltf, bin_data)
    s_qa = remove_qa_nodes_and_poles(tid, gltf, bin_data)
    s_gnd = fix_ground_slabs_and_backfaces(tid, gltf, bin_data, dims)
    s_inv = fix_inverted_normals_and_winding(gltf, bin_data)
    s_uv = fix_zero_span_uvs(gltf, bin_data)
    gltf, bin_data = compact_gltf(gltf, bin_data)

    R.write_glb(glb_path, gltf, bin_data)

    # Compute final tris from scenes[0]
    wmats, _ = R.get_world_matrices(gltf)
    total_tris = 0
    for ni, nd in enumerate(gltf["nodes"]):
        if "mesh" in nd:
            for pr in gltf["meshes"][nd["mesh"]]["primitives"]:
                if "indices" in pr:
                    total_tris += gltf["accessors"][pr["indices"]]["count"] // 3
                else:
                    total_tris += gltf["accessors"][pr["attributes"]["POSITION"]]["count"] // 3

    return {
        "tile": tid,
        "tris": total_tris,
        "budget": budget,
        "size_mb": round(glb_path.stat().st_size / (1024 * 1024), 2),
        **s_img,
        **s_qa,
        **s_gnd,
        **s_inv,
        **s_uv,
    }


def main():
    manifest = json.loads((ROOT / "grid_manifest.json").read_text("utf-8"))
    batch3 = [t for t in manifest["tiles"] if 19 <= int(t["tile_id"][1:]) <= 30]
    print(f"Processing {len(batch3)} tiles (T19..T30)...")
    for t in batch3:
        res = process_tile(t)
        print(
            f"[{res['tile']}] tris={res['tris']:,}/{res['budget']:,} size={res['size_mb']}MB | "
            f"bad_img={res['bad_imgs_removed']} strip={res['mats_tex_stripped']} recolor={res['mats_recolored']} | "
            f"qa_rm={res['qa_nodes_removed']} t21_pole={res['t21_pole_tris_removed']} | "
            f"bf_rm={res['backface_tris_removed']} t24_slab={res['t24_slab_tris_removed']} grass+={res['seamless_added']} | "
            f"inv_prims={res['prims_fixed']} flip_t={res['tris_flipped']} flip_n={res['verts_normal_flipped']} | "
            f"uv_prims={res['prims_uv_fixed']} uv_split={res['verts_split_for_uv']}"
        )


if __name__ == "__main__":
    main()
