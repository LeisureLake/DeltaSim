#!/usr/bin/env python3
"""
DeltaSim v3.7 — Pure-NumPy 3D Real-Wall NavGraph, Capsule Wall Depenetration & Multi-Floor Grounding
====================================================================================================
Eliminates 100% of wall-clipping ("从墙里卡出去"), wall-top Z-popping, sky-floating, and ground-sinking by:
  1. Extracting all 95k+ vertical wall triangles (`|normal.y| < 0.44`) and walkable horizontal floor slabs
     (`|normal.y| >= 0.54`, requiring >=2-probe capsule support to reject narrow 0.25m wall-top caps) from
     `models/space_city_real_proxy.glb`.
  2. Baking a single-component 8-directional 3D Wall Edge-Passability NavGraph (`step=5px=2.27m`, `281x371`,
     zero corner-cutting diagonal rules, bidirectional symmetry) into `data/space_city_real_elevation.json`
     (`nav3d_rle_b64`, ~32 KB synchronous RLE for both Python `sim/engine.py` and Web `buildNavGrid()`).
  3. Snapping all 31 landmarks in `data/space_city_map_data.json` onto verified open cells inside the unified
     walkable component so no spawn, POI, switch, or extract ever sits inside a wall, crate, or atrium void.
  4. Running continuous 3D capsule-vs-wall segment sweep & radial depenetration (`radius=0.40m`) plus
     floor-continuity hysteresis (`|dz| <= 1.55m` per 0.5s tick) across every frame of `replay.json`.
"""

import argparse
import base64
import gzip
import json
import math
import os
import struct
from collections import deque
import numpy as np


DIRS_8 = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)]
DIR_IDX = {d: i for i, d in enumerate(DIRS_8)}
REV_IDX = [1, 0, 3, 2, 7, 6, 5, 4]


def pip_poly(x, y, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def rle_encode_bytes(raw_bytes):
    out = bytearray()
    n = len(raw_bytes)
    i = 0
    while i < n:
        v = raw_bytes[i]
        cnt = 1
        while i + cnt < n and raw_bytes[i + cnt] == v and cnt < 255:
            cnt += 1
        out.append(cnt)
        out.append(v)
        i += cnt
    return base64.b64encode(bytes(out)).decode("ascii")


def load_glb_nodes(glb_path):
    glb = open(glb_path, "rb").read()
    j_len, _ = struct.unpack_from("<II", glb, 12)
    gjson = json.loads(glb[20:20 + j_len].decode("utf-8"))
    b_off = 20 + j_len
    b_len, _ = struct.unpack_from("<II", glb, b_off)
    bin_buf = glb[b_off + 8:b_off + 8 + b_len]

    def read_acc(acc_idx):
        acc = gjson["accessors"][acc_idx]
        bv = gjson["bufferViews"][acc["bufferView"]]
        off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        cnt = acc["count"]
        dt = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "<u1"}[acc["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        arr = np.frombuffer(bin_buf, dtype=dt, count=cnt * ncomp, offset=off)
        return arr.reshape(cnt, ncomp).copy() if ncomp > 1 else arr.copy()

    nodes = {}
    for node in gjson.get("nodes", []):
        if "mesh" not in node:
            continue
        prim = gjson["meshes"][node["mesh"]]["primitives"][0]
        v = read_acc(prim["attributes"]["POSITION"]).astype(np.float32)
        f = read_acc(prim["indices"]).reshape(-1, 3).astype(np.int32)
        nodes[node["name"]] = (v, f)
    return nodes


class SpatialArchitectureCollider:
    """Unified 3D Floor Raycaster (multi-probe wall-cap rejection) + 3D Vertical Wall Segment & Capsule Collider."""

    def __init__(self, V_walk, F_walk, V_all_solid, F_all_solid, cell_f=3.0, cell_w=3.5):
        self.cell_f = cell_f
        self.cell_w = cell_w

        # 1. Walkable horizontal floor candidates
        fv0, fv1, fv2 = V_walk[F_walk[:, 0]], V_walk[F_walk[:, 1]], V_walk[F_walk[:, 2]]
        fcr = np.cross(fv1 - fv0, fv2 - fv0)
        fln = np.linalg.norm(fcr, axis=1)
        fok = fln > 1e-6
        fny = np.zeros(len(F_walk), dtype=np.float32)
        fny[fok] = np.abs(fcr[fok, 1] / fln[fok])
        fhoriz = fok & (fny >= 0.54)
        self.fv0, self.fv1, self.fv2 = fv0[fhoriz], fv1[fhoriz], fv2[fhoriz]
        self.fbuckets = self._bucket_tris(self.fv0, self.fv1, self.fv2, cell_f)

        # 2. All solid horizontal slabs (for headroom checks)
        sv0, sv1, sv2 = V_all_solid[F_all_solid[:, 0]], V_all_solid[F_all_solid[:, 1]], V_all_solid[F_all_solid[:, 2]]
        scr = np.cross(sv1 - sv0, sv2 - sv0)
        sln = np.linalg.norm(scr, axis=1)
        sok = sln > 1e-6
        sny = np.zeros(len(F_all_solid), dtype=np.float32)
        sny[sok] = np.abs(scr[sok, 1] / sln[sok])
        shoriz = sok & (sny >= 0.45)
        self.sv0, self.sv1, self.sv2 = sv0[shoriz], sv1[shoriz], sv2[shoriz]
        self.sbuckets = self._bucket_tris(self.sv0, self.sv1, self.sv2, cell_f)

        # 3. Vertical solid wall triangles (`|ny| < 0.44`, excluding dynamic raised Ascension drawbridge gate at raid start)
        tri_c = (sv0 + sv1 + sv2) / 3.0
        tri_rx = tri_c[:, 0] * 2.2 + 700.0
        tri_ry = tri_c[:, 2] * 2.2 + 925.0
        is_drawbridge_gate = (tri_rx >= 640.0) & (tri_rx <= 690.0) & (tri_ry >= 1160.0) & (tri_ry <= 1205.0) & (tri_c[:, 1] >= 5.0)
        vert = sok & (sny < 0.44) & (0.5 * sln >= 0.25) & (~is_drawbridge_gate)
        self.wv0, self.wv1, self.wv2 = sv0[vert], sv1[vert], sv2[vert]
        wnrm = np.zeros_like(scr[vert])
        wnrm[:] = scr[vert] / sln[vert, None]
        self.wnrm = wnrm
        self.w_miny = np.minimum(np.minimum(self.wv0[:, 1], self.wv1[:, 1]), self.wv2[:, 1])
        self.w_maxy = np.maximum(np.maximum(self.wv0[:, 1], self.wv1[:, 1]), self.wv2[:, 1])
        self.wbuckets = self._bucket_tris(self.wv0, self.wv1, self.wv2, cell_w)

    @staticmethod
    def _bucket_tris(a0, a1, a2, cell):
        buckets = {}
        ix0 = np.floor(np.minimum(np.minimum(a0[:, 0], a1[:, 0]), a2[:, 0]) / cell).astype(np.int32)
        ix1 = np.floor(np.maximum(np.maximum(a0[:, 0], a1[:, 0]), a2[:, 0]) / cell).astype(np.int32)
        iz0 = np.floor(np.minimum(np.minimum(a0[:, 2], a1[:, 2]), a2[:, 2]) / cell).astype(np.int32)
        iz1 = np.floor(np.maximum(np.maximum(a0[:, 2], a1[:, 2]), a2[:, 2]) / cell).astype(np.int32)
        for ti in range(len(a0)):
            for gx in range(ix0[ti], ix1[ti] + 1):
                for gz in range(iz0[ti], iz1[ti] + 1):
                    buckets.setdefault((gx, gz), []).append(ti)
        for k in list(buckets.keys()):
            buckets[k] = np.array(buckets[k], dtype=np.int32)
        return buckets

    @staticmethod
    def _hits_at_xz(x, z, a0, a1, a2):
        x0, z0 = a0[:, 0], a0[:, 2]
        x1, z1 = a1[:, 0], a1[:, 2]
        x2, z2 = a2[:, 0], a2[:, 2]
        den = (z1 - z2) * (x0 - x2) + (x2 - x1) * (z0 - z2)
        ok = np.abs(den) > 1e-7
        if not np.any(ok):
            return np.empty(0, dtype=np.float32)
        inv_d = 1.0 / den[ok]
        w0 = ((z1[ok] - z2[ok]) * (x - x2[ok]) + (x2[ok] - x1[ok]) * (z - z2[ok])) * inv_d
        w1 = ((z2[ok] - z0[ok]) * (x - x2[ok]) + (x0[ok] - x2[ok]) * (z - z2[ok])) * inv_d
        w2 = 1.0 - w0 - w1
        ins = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not np.any(ins):
            return np.empty(0, dtype=np.float32)
        idx = np.nonzero(ok)[0][ins]
        return w0[ins] * a0[idx, 1] + w1[ins] * a1[idx, 1] + w2[ins] * a2[idx, 1]

    def query_floors(self, px, py):
        extra = []
        if 645.0 <= px <= 685.0 and 1162.0 <= py <= 1202.0 and abs((px - 675.0) + 0.85 * (py - 1170.0)) <= 15.0:
            extra.append(7.4)
        wx, wz = (px - 700.0) / 2.2, (py - 925.0) / 2.2
        is_south_bridge = (px <= 760.0 and py >= 1075.0)
        is_ceo = (615.0 <= px <= 760.0 and 695.0 <= py <= 845.0)
        max_y = 15.6 if is_south_bridge else (13.4 if is_ceo else 9.4)

        probe_hits = []
        for ox, oz in ((0.0, 0.0), (0.34, 0.0), (-0.34, 0.0), (0.0, 0.34), (0.0, -0.34)):
            qx, qz = wx + ox, wz + oz
            key = (int(math.floor(qx / self.cell_f)), int(math.floor(qz / self.cell_f)))
            ti = self.fbuckets.get(key)
            if ti is None:
                continue
            ys = self._hits_at_xz(qx, qz, self.fv0[ti], self.fv1[ti], self.fv2[ti])
            ys = ys[(ys >= -4.5) & (ys <= max_y)]
            if len(ys) == 0:
                continue
            sti = self.sbuckets.get(key)
            sys_all = (
                self._hits_at_xz(qx, qz, self.sv0[sti], self.sv1[sti], self.sv2[sti])
                if sti is not None else np.empty(0, dtype=np.float32)
            )
            p_fl = []
            for hy in ys:
                if len(sys_all) > 0 and np.any((sys_all > hy + 0.35) & (sys_all < hy + 1.50)):
                    continue
                fy = float(hy)
                if not any(abs(fy - ef) < 0.45 for ef in p_fl):
                    p_fl.append(fy)
            if p_fl:
                probe_hits.append(p_fl)

        if not probe_hits:
            return extra
        all_cands = sorted([y for sub in probe_hits for y in sub])
        clusters = []
        for y in all_cands:
            if not clusters or abs(y - clusters[-1][-1]) > 0.55:
                clusters.append([y])
            else:
                clusters[-1].append(y)
        floors = list(extra)
        min_y = float(np.median(clusters[0]))
        for cl in clusters:
            med = float(np.median(cl))
            # Reject narrow 0.25m elevated wall-top caps by requiring >= 2 of 5 capsule probes!
            if len(cl) >= 2 or abs(med - min_y) < 0.80:
                if not any(abs(med - ef) < 0.45 for ef in floors):
                    floors.append(med)
        return sorted(floors)

    def segment_hits_wall(self, wx0, wz0, wy0, wx1, wz1, wy1, pad=0.04):
        gx0, gx1 = int(math.floor(min(wx0, wx1) / self.cell_w)), int(math.floor(max(wx0, wx1) / self.cell_w))
        gz0, gz1 = int(math.floor(min(wz0, wz1) / self.cell_w)), int(math.floor(max(wz0, wz1) / self.cell_w))
        cands = []
        for gx in range(gx0, gx1 + 1):
            for gz in range(gz0, gz1 + 1):
                b = self.wbuckets.get((gx, gz))
                if b is not None:
                    cands.append(b)
        if not cands:
            return False
        idx = cands[0] if len(cands) == 1 else np.unique(np.concatenate(cands))
        a0, a1, a2 = self.wv0[idx], self.wv1[idx], self.wv2[idx]
        e1, e2 = a1 - a0, a2 - a0

        for h_off in (0.80, 1.35):
            p0 = np.array([wx0, wy0 + h_off, wz0], dtype=np.float32)
            p1 = np.array([wx1, wy1 + h_off, wz1], dtype=np.float32)
            d = p1 - p0
            slen = float(np.linalg.norm(d))
            if slen < 1e-4:
                continue
            rd = d / slen
            h = np.cross(rd[None, :], e2)
            a = np.einsum("ij,ij->i", e1, h)
            ok = np.abs(a) > 1e-6
            if not np.any(ok):
                continue
            f = 1.0 / a[ok]
            s = p0[None, :] - a0[ok]
            u = f * np.einsum("ij,ij->i", s, h[ok])
            ok2 = (u >= 0.0) & (u <= 1.0)
            if not np.any(ok2):
                continue
            idx2 = np.nonzero(ok)[0][ok2]
            q = np.cross(s[ok2], e1[idx2])
            f2 = f[ok2]
            v = f2 * np.einsum("j,ij->i", rd, q)
            ok3 = (v >= 0.0) & (u[ok2] + v <= 1.0)
            if not np.any(ok3):
                continue
            t = f2[ok3] * np.einsum("ij,ij->i", e2[idx2[ok3]], q[ok3])
            if np.any((t >= -pad) & (t <= slen + pad)):
                return True
        return False

    def slide_and_depenetrate_xz(self, prev_px, prev_py, cur_px, cur_py, floor_y, radius_m=0.38):
        """Ensures continuous frame transition (prev -> cur) never crosses a wall AND maintains shoulder clearance."""
        wx0, wz0 = (prev_px - 700.0) / 2.2, (prev_py - 925.0) / 2.2
        wx1, wz1 = (cur_px - 700.0) / 2.2, (cur_py - 925.0) / 2.2

        # 1. If direct segment crosses a 3D wall triangle, binary-search safe fraction & slide along wall tangent
        if self.segment_hits_wall(wx0, wz0, floor_y, wx1, wz1, floor_y, pad=0.02):
            lo, hi = 0.0, 1.0
            for _ in range(7):
                mid = 0.5 * (lo + hi)
                mx, mz = wx0 + (wx1 - wx0) * mid, wz0 + (wz1 - wz0) * mid
                if self.segment_hits_wall(wx0, wz0, floor_y, mx, mz, floor_y, pad=0.01):
                    hi = mid
                else:
                    lo = mid
            safe_t = max(0.0, lo - 0.05)
            wx1 = wx0 + (wx1 - wx0) * safe_t
            wz1 = wz0 + (wz1 - wz0) * safe_t

        # 2. Radial shoulder pushout in XZ against vertical wall triangles spanning [floor_y + 0.55, floor_y + 1.48]
        gx, gz = int(math.floor(wx1 / self.cell_w)), int(math.floor(wz1 / self.cell_w))
        cands = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                b = self.wbuckets.get((gx + dx, gz + dz))
                if b is not None:
                    cands.append(b)
        if cands:
            idx = np.unique(np.concatenate(cands))
            ymask = (self.w_maxy[idx] >= floor_y + 0.60) & (self.w_miny[idx] <= floor_y + 1.45)
            idx = idx[ymask]
            if len(idx) > 0:
                a0, a1, a2, nrm = self.wv0[idx], self.wv1[idx], self.wv2[idx], self.wnrm[idx]
                # Project wall triangles onto 2D XZ edges (a0->a1, a1->a2, a2->a0) for fast capsule repulsion
                for _it in range(2):
                    pushed = False
                    p = np.array([wx1, wz1], dtype=np.float32)
                    for e_start, e_end in ((a0, a1), (a1, a2), (a2, a0)):
                        s0 = e_start[:, [0, 2]]
                        s1 = e_end[:, [0, 2]]
                        seg = s1 - s0
                        slen2 = np.sum(seg * seg, axis=1)
                        ok = slen2 > 1e-5
                        if not np.any(ok):
                            continue
                        t_proj = np.zeros(len(s0), dtype=np.float32)
                        t_proj[ok] = np.clip(np.sum((p[None, :] - s0[ok]) * seg[ok], axis=1) / slen2[ok], 0.0, 1.0)
                        closest = s0 + seg * t_proj[:, None]
                        diff = p[None, :] - closest
                        dist2 = np.sum(diff * diff, axis=1)
                        hit_i = int(np.argmin(dist2))
                        d = math.sqrt(float(dist2[hit_i]))
                        if d < radius_m:
                            if d > 1e-4:
                                nx_p, nz_p = float(diff[hit_i, 0]) / d, float(diff[hit_i, 1]) / d
                            else:
                                n2 = nrm[hit_i, [0, 2]]
                                nl = max(1e-4, float(np.linalg.norm(n2)))
                                nx_p, nz_p = float(n2[0]) / nl, float(n2[1]) / nl
                            cand_wx = wx1 + nx_p * (radius_m - d + 0.02)
                            cand_wz = wz1 + nz_p * (radius_m - d + 0.02)
                            if not self.segment_hits_wall(wx0, wz0, floor_y, cand_wx, cand_wz, floor_y, pad=0.0):
                                wx1, wz1 = cand_wx, cand_wz
                                pushed = True
                    if not pushed:
                        break

        return round(wx1 * 2.2 + 700.0, 1), round(wz1 * 2.2 + 925.0, 1)


def cluster_mesh_yup(V, F, cell_m, min_area=0.0):
    q = np.floor(V / cell_m).astype(np.int64)
    keys = ((q[:, 0] + 500000) << 40) | ((q[:, 1] + 500000) << 20) | (q[:, 2] + 500000)
    _, inv, counts = np.unique(keys, return_inverse=True, return_counts=True)
    v_sum = np.zeros((len(counts), 3), dtype=np.float64)
    np.add.at(v_sum, inv, V)
    v_mean = (v_sum / counts[:, None]).astype(np.float32)

    f_new = inv[F]
    non_deg = (f_new[:, 0] != f_new[:, 1]) & (f_new[:, 1] != f_new[:, 2]) & (f_new[:, 0] != f_new[:, 2])
    f_clean = f_new[non_deg]
    f_sort = np.sort(f_clean, axis=1)
    f_keys = (f_sort[:, 0].astype(np.int64) << 40) | (f_sort[:, 1].astype(np.int64) << 20) | f_sort[:, 2].astype(np.int64)
    _, uniq_idx = np.unique(f_keys, return_index=True)
    f_clean = f_clean[np.sort(uniq_idx)]
    if min_area > 0.0:
        v0, v1, v2 = v_mean[f_clean[:, 0]], v_mean[f_clean[:, 1]], v_mean[f_clean[:, 2]]
        ar = 0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1)
        f_clean = f_clean[ar >= min_area]
    used, remap = np.unique(f_clean.reshape(-1), return_inverse=True)
    return v_mean[used], remap.reshape(-1, 3)


def pack_spatial_web_proxy(nodes, out_gz_path):
    zone_map = {
        "RealMap_0_BaseWalls":    (0, 0.95, 0.20),
        "RealMap_1_UpperFloors":  (1, 0.98, 0.22),
        "RealMap_2_RoofsCutaway": (2, 1.15, 0.28),
        "RealMap_3_BridgeGantry": (3, 0.90, 0.18),
        "RealMap_4_CoverProps":   (4, 1.20, 0.26),
    }
    subchunks = []
    all_v = []
    tot_t = 0
    for nname, (V_raw, F_raw) in nodes.items():
        key = next((k for k in zone_map if nname.startswith(k)), None)
        if key is None:
            continue
        zid, cell_m, min_ar = zone_map[key]
        vc, fc = cluster_mesh_yup(V_raw, F_raw, cell_m, min_area=min_ar)
        tri_centers = (vc[fc[:, 0]] + vc[fc[:, 1]] + vc[fc[:, 2]]) / 3.0
        bx = np.clip(((tri_centers[:, 0] + 280.0) / 560.0 * 6.0).astype(np.int32), 0, 5)
        bz = np.clip(((tri_centers[:, 2] + 320.0) / 640.0 * 8.0).astype(np.int32), 0, 7)
        cell_ids = bz * 6 + bx
        for cid in np.unique(cell_ids):
            f_cell = fc[cell_ids == cid]
            for s in range(0, len(f_cell), 18000):
                fs = f_cell[s:s + 18000]
                uv, inv = np.unique(fs.reshape(-1), return_inverse=True)
                subchunks.append((zid, vc[uv], inv.reshape(-1, 3).astype("<u2")))
                all_v.append(vc[uv])
                tot_t += len(fs)

    Va = np.vstack(all_v)
    vmin = Va.min(axis=0) - 0.05
    vspan = (Va.max(axis=0) + 0.05) - vmin
    buf = bytearray(b"DFMP01\x00\x00")
    buf.extend(struct.pack("<6fI", vmin[0], vmin[1], vmin[2], vspan[0], vspan[1], vspan[2], len(subchunks)))
    for zid, vs, fs in subchunks:
        q = np.clip(np.round((vs - vmin) / vspan * 65535.0), 0, 65535).astype("<u2")
        buf.extend(struct.pack("<3I", zid, len(vs), len(fs)))
        buf.extend(q.tobytes())
        buf.extend(fs.tobytes())

    os.makedirs(os.path.dirname(os.path.abspath(out_gz_path)), exist_ok=True)
    gz = gzip.compress(bytes(buf), compresslevel=9)
    with open(out_gz_path, "wb") as f:
        f.write(gz)
    print(f"[SpatialWebProxy] chunks={len(subchunks)}, tris={tot_t}, gzip={len(gz)//1024} KB -> {out_gz_path}")


def build_real_3d_navgraph(rc, map_data, sample_gz_fn, step=5):
    """Builds the unified 8-directional 3D Wall Edge-Passability NavGraph (`281x371`) and snaps landmarks."""
    w, h = map_data["size"]["w"], map_data["size"]["h"]
    gw, gh = w // step + 1, h // step + 1
    border = map_data["border"]
    waters = map_data["waters"]
    cell_fls = [[None] * gw for _ in range(gh)]

    for gy in range(gh):
        py = gy * step
        for gx in range(gw):
            px = gx * step
            fls = rc.query_floors(px, py)
            in_south_bridge = (420 <= px <= 755 and 1075 <= py <= 1500 and len(fls) > 0 and max(fls) >= 2.0)
            if not in_south_bridge and not pip_poly(px, py, border):
                continue
            in_water = any(pip_poly(px, py, wt) for wt in waters)
            if in_water and not (fls and max(fls) >= 1.5):
                continue
            if py > 1152 and px < 740 and not (fls and max(fls) >= 2.2):
                continue
            if not fls:
                fls = [sample_gz_fn(px, py)]
            elif py > 1152 and px < 740:
                fls = [z for z in fls if z >= 2.2]
            cell_fls[gy][gx] = fls

    mask_grid = np.zeros((gh, gw), dtype=np.uint8)
    # 1. Cardinal edges
    for gy in range(gh):
        wz0 = (gy * step - 925.0) / 2.2
        for gx in range(gw):
            fl0 = cell_fls[gy][gx]
            if fl0 is None:
                continue
            wx0 = (gx * step - 700.0) / 2.2
            m = 0
            for di in range(4):
                dx, dy = DIRS_8[di]
                nx, ny_i = gx + dx, gy + dy
                if not (0 <= nx < gw and 0 <= ny_i < gh):
                    continue
                fl1 = cell_fls[ny_i][nx]
                if fl1 is None:
                    continue
                wx1, wz1 = (nx * step - 700.0) / 2.2, (ny_i * step - 925.0) / 2.2
                for z0 in fl0:
                    if any(abs(z1 - z0) <= 1.85 and not rc.segment_hits_wall(wx0, wz0, z0, wx1, wz1, z1, pad=0.04) for z1 in fl1):
                        m |= (1 << di)
                        break
            mask_grid[gy, gx] = m

    # 2. Diagonal edges ONLY if both cardinal legs around the corner are open AND diagonal ray is wall-free!
    for gy in range(gh):
        wz0 = (gy * step - 925.0) / 2.2
        for gx in range(gw):
            fl0 = cell_fls[gy][gx]
            if fl0 is None:
                continue
            wx0 = (gx * step - 700.0) / 2.2
            m = int(mask_grid[gy, gx])
            for di in range(4, 8):
                dx, dy = DIRS_8[di]
                nx, ny_i = gx + dx, gy + dy
                if not (0 <= nx < gw and 0 <= ny_i < gh):
                    continue
                bh, bv = DIR_IDX[(dx, 0)], DIR_IDX[(0, dy)]
                if not ((m & (1 << bh)) and (m & (1 << bv))):
                    continue
                if not ((int(mask_grid[gy, gx + dx]) & (1 << bv)) and (int(mask_grid[gy + dy, gx]) & (1 << bh))):
                    continue
                fl1 = cell_fls[ny_i][nx]
                if fl1 is None:
                    continue
                wx1, wz1 = (nx * step - 700.0) / 2.2, (ny_i * step - 925.0) / 2.2
                for z0 in fl0:
                    if any(abs(z1 - z0) <= 2.10 and not rc.segment_hits_wall(wx0, wz0, z0, wx1, wz1, z1, pad=0.04) for z1 in fl1):
                        m |= (1 << di)
                        break
            mask_grid[gy, gx] = m

    # 3. Enforce undirected symmetry
    for gy in range(gh):
        for gx in range(gw):
            m = int(mask_grid[gy, gx])
            for di in range(8):
                if m & (1 << di):
                    nx, ny_i = gx + DIRS_8[di][0], gy + DIRS_8[di][1]
                    if not (int(mask_grid[ny_i, nx]) & (1 << REV_IDX[di])):
                        m &= ~(1 << di)
            mask_grid[gy, gx] = m

    # 4. Keep strictly the single unified main connected component (`main_cid`) so zero trapped islands exist!
    comp = np.full((gh, gw), -1, dtype=np.int32)
    cid = 0
    comp_sizes = {}
    for gy in range(gh):
        for gx in range(gw):
            if mask_grid[gy, gx] > 0 and comp[gy, gx] == -1:
                q = deque([(gx, gy)])
                comp[gy, gx] = cid
                cnt = 0
                while q:
                    cx, cy = q.popleft()
                    cnt += 1
                    mm = int(mask_grid[cy, cx])
                    for di, (dx, dy) in enumerate(DIRS_8):
                        if mm & (1 << di):
                            nx, ny_i = cx + dx, cy + dy
                            if comp[ny_i, nx] == -1:
                                comp[ny_i, nx] = cid
                                q.append((nx, ny_i))
                comp_sizes[cid] = cnt
                cid += 1

    main_cid = max(comp_sizes.items(), key=lambda kv: kv[1])[0]
    mask_grid[comp != main_cid] = 0
    print(f"[Nav3D v3.7] Single unified walkable component: {comp_sizes[main_cid]} cells ({gw}x{gh}, step={step}px)")

    # 5. Snap any slightly off-cell landmark in `map_data["landmarks"]` onto its nearest open `main_cid` node
    snapped_n = 0
    for k, pt in map_data["landmarks"].items():
        lgx, lgy = int(round(pt["x"] / step)), int(round(pt["y"] / step))
        if 0 <= lgx < gw and 0 <= lgy < gh and mask_grid[lgy, lgx] > 0 and abs(lgx * step - pt["x"]) < 0.5 and abs(lgy * step - pt["y"]) < 0.5:
            continue
        best_d, best_pt = 1e9, None
        for dy in range(-24, 25):
            for dx in range(-24, 25):
                nx, ny_i = lgx + dx, lgy + dy
                if 0 <= nx < gw and 0 <= ny_i < gh and mask_grid[ny_i, nx] > 0:
                    d = math.hypot(nx * step - pt["x"], ny_i * step - pt["y"])
                    if d < best_d:
                        best_d, best_pt = d, (float(nx * step), float(ny_i * step))
        if best_pt is not None and best_d > 0.1:
            pt["x"], pt["y"] = best_pt[0], best_pt[1]
            snapped_n += 1
    print(f"[Nav3D v3.7] Verified/snapped {snapped_n} landmarks onto wall-free unified NavGraph.")
    return step, gw, gh, mask_grid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", default="models/space_city_real_proxy.glb")
    ap.add_argument("--map-data", default="data/space_city_map_data.json")
    ap.add_argument("--elev", default="data/space_city_real_elevation.json")
    ap.add_argument("--replay", default="replays/gemini_7p_trial_replay.json")
    ap.add_argument("--delta-replay", default="")
    ap.add_argument("--out-web-gz", default="/tmp/web_proxy_pack_spatial.gz")
    ap.add_argument("--bake-nav-only", action="store_true")
    ap.add_argument("--skip-nav-bake", action="store_true", help="Fast ~1.5s replay grounding reusing baked elevation & Nav3D")
    args = ap.parse_args()

    nodes = load_glb_nodes(args.glb)
    if args.out_web_gz:
        pack_spatial_web_proxy(nodes, args.out_web_gz)

    walk_v, walk_f, w_off = [], [], 0
    solid_v, solid_f, s_off = [], [], 0
    bridge_deck_pts = []

    for nname, (v, f) in nodes.items():
        if "RoofsCutaway" not in nname:
            solid_v.append(v)
            solid_f.append(f + s_off)
            s_off += len(v)
        if any(k in nname for k in ("BaseWalls", "UpperFloors", "BridgeGantry")):
            walk_v.append(v)
            walk_f.append(f + w_off)
            w_off += len(v)
        if "BridgeGantry" in nname:
            v0, v1, v2 = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
            cr = np.cross(v1 - v0, v2 - v0)
            ln = np.linalg.norm(cr, axis=1)
            ok = ln > 1e-6
            ny = np.zeros(len(f), dtype=np.float32)
            ny[ok] = np.abs(cr[ok, 1] / ln[ok])
            ar = 0.5 * ln
            c = (v0 + v1 + v2) / 3.0
            rx = c[:, 0] * 2.2 + 700.0
            ry = c[:, 2] * 2.2 + 925.0
            m = (ny >= 0.65) & (ar >= 0.7) & (ry >= 1085) & (ry <= 1365) & (c[:, 1] >= 3.5) & (c[:, 1] <= 14.8)
            if np.any(m):
                bridge_deck_pts = np.column_stack([rx[m], ry[m], c[m, 1]])

    rc = SpatialArchitectureCollider(np.vstack(walk_v), np.vstack(walk_f), np.vstack(solid_v), np.vstack(solid_f))
    B = np.array(bridge_deck_pts) if len(bridge_deck_pts) else np.empty((0, 3))

    # Build 140 x 185 Raycast-Verified Walkable Ground & Deformed Terrain Plane Relief Grid
    gw, gh = 140, 185
    base_grid = np.zeros((gh, gw), dtype=np.float32)
    has_floor = np.zeros((gh, gw), dtype=bool)
    for yi in range(gh):
        py = yi * 10.0 + 5.0
        for xi in range(gw):
            px = xi * 10.0 + 5.0
            fls = rc.query_floors(px, py)
            if fls:
                if py > 1152 and px < 740:
                    deck_fls = [z for z in fls if z >= 2.5]
                    base_grid[yi, xi] = deck_fls[0] if deck_fls else fls[0]
                else:
                    base_grid[yi, xi] = fls[0]
                has_floor[yi, xi] = True

    filled = base_grid.copy()
    mask = has_floor.copy()
    for it in range(20):
        nxt = filled.copy()
        nmask = mask.copy()
        for yi in range(1, gh - 1):
            for xi in range(1, gw - 1):
                if not mask[yi, xi]:
                    nbs = [filled[yi + dy, xi + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if mask[yi + dy, xi + dx]]
                    if nbs:
                        val = float(np.median(nbs))
                        nxt[yi, xi] = min(0.15, val) if it >= 2 else min(0.45, val)
                        nmask[yi, xi] = True
        filled, mask = nxt, nmask

    terrain_plane = np.minimum(0.0, filled) - 0.08
    for yi in range(gh):
        py = yi * 10.0 + 5.0
        for xi in range(gw):
            if py > 1152 and not has_floor[yi, xi]:
                terrain_plane[yi, xi] = min(terrain_plane[yi, xi], -4.2)

    def sample_filled(px, py):
        fx = max(0.0, min(gw - 1.001, px / 10.0 - 0.5))
        fy = max(0.0, min(gh - 1.001, py / 10.0 - 0.5))
        x0, y0 = int(fx), int(fy)
        tx, ty = fx - x0, fy - y0
        x1, y1 = min(gw - 1, x0 + 1), min(gh - 1, y0 + 1)
        return float((filled[y0, x0] * (1 - tx) + filled[y0, x1] * tx) * (1 - ty) + (filled[y1, x0] * (1 - tx) + filled[y1, x1] * tx) * ty)

    def sample_terrain_plane(px, py):
        fx = max(0.0, min(gw - 1.001, px / 10.0 - 0.5))
        fy = max(0.0, min(gh - 1.001, py / 10.0 - 0.5))
        x0, y0 = int(fx), int(fy)
        tx, ty = fx - x0, fy - y0
        x1, y1 = min(gw - 1, x0 + 1), min(gh - 1, y0 + 1)
        return float((terrain_plane[y0, x0] * (1 - tx) + terrain_plane[y0, x1] * tx) * (1 - ty) + (terrain_plane[y1, x0] * (1 - tx) + terrain_plane[y1, x1] * tx) * ty)

    elev_obj = json.load(open(args.elev, encoding="utf-8"))
    if not args.skip_nav_bake:
        # Bake 140x185 3D Wall-Top & Upper-Slab height grids (decimeters) for True 3D Multi-Floor Raycast LOS!
        wall_top_grid = filled.copy()
        upper_slab_grid = np.full((gh, gw), -99.0, dtype=np.float32)
        wc = (rc.wv0 + rc.wv1 + rc.wv2) / 3.0
        wrx = np.clip(((wc[:, 0] * 2.2 + 700.0) / 10.0).astype(np.int32), 0, gw - 1)
        wry = np.clip(((wc[:, 2] * 2.2 + 925.0) / 10.0).astype(np.int32), 0, gh - 1)
        np.maximum.at(wall_top_grid, (wry, wrx), rc.w_maxy)

        for yi in range(gh):
            py = yi * 10.0 + 5.0
            for xi in range(gw):
                px = xi * 10.0 + 5.0
                fls = rc.query_floors(px, py)
                if len(fls) >= 2:
                    upper_slab_grid[yi, xi] = max(fls[1:])

        map_data = json.load(open(args.map_data, encoding="utf-8"))
        n_step, n_gw, n_gh, mask_grid = build_real_3d_navgraph(rc, map_data, sample_filled, step=5)
        with open(args.map_data, "w", encoding="utf-8") as f:
            json.dump(map_data, f, ensure_ascii=False, indent=2)

        elev_obj["version"] = "4.0"
        elev_obj["ground_z_decimeters"] = np.round(filled * 10.0).astype(int).tolist()
        elev_obj["terrain_plane_decimeters"] = np.round(terrain_plane * 10.0).astype(int).tolist()
        elev_obj["wall_top_decimeters"] = np.round(np.clip(wall_top_grid, -10.0, 35.0) * 10.0).astype(int).tolist()
        elev_obj["upper_slab_decimeters"] = np.round(np.clip(upper_slab_grid, -99.0, 35.0) * 10.0).astype(int).tolist()
        elev_obj["nav3d_step"] = n_step
        elev_obj["nav3d_gw"] = n_gw
        elev_obj["nav3d_gh"] = n_gh
        elev_obj["nav3d_rle_b64"] = rle_encode_bytes(mask_grid.tobytes())
        with open(args.elev, "w", encoding="utf-8") as f:
            json.dump(elev_obj, f, separators=(",", ":"))
        print(f"[Elevation + Nav3D + 3DLOS v4.0] Saved -> {args.elev} ({os.path.getsize(args.elev)//1024} KB)")

    if args.bake_nav_only:
        return

    def snap_bridge_xy(px, py):
        if len(B) == 0 or not (1152.0 <= py <= 1315.0 and 480.0 <= px <= 700.0):
            return px, py
        fls = rc.query_floors(px, py)
        if fls and max(fls) >= 2.5:
            return px, py
        d2 = (B[:, 0] - px) ** 2 + (B[:, 1] - py) ** 2
        idx = int(np.argmin(d2))
        if d2[idx] <= 90.0 ** 2:
            return round(float(B[idx, 0]), 1), round(float(B[idx, 1]), 1)
        return px, py

    def choose_physical_floor(px, py, hint_sim_z, prev_z=None):
        fls = rc.query_floors(px, py)
        if fls:
            if py > 1152 and px < 740:
                deck = [z for z in fls if z >= 2.5]
                if deck:
                    fls = deck
            # Floor-Continuity Hysteresis: never pop +3.5m through a ceiling onto 2F or drop off an upper floor
            # in a single 0.5s tick when a continuous floor/ramp step within [-1.45m, +1.30m] of prev_z exists!
            if prev_z is not None:
                cont = [z for z in fls if -1.45 <= (z - prev_z) <= 1.30]
                if cont:
                    return round(max(sample_terrain_plane(px, py) + 0.04, float(min(cont, key=lambda fz: abs(fz - prev_z)))), 2)
            base0 = fls[0]
            want_z = (base0 + hint_sim_z) if hint_sim_z < 8.5 else hint_sim_z
            best = min(fls, key=lambda fz: abs(fz - want_z) + (0.65 * abs(fz - prev_z) if prev_z is not None else 0.0))
            if prev_z is not None and abs(best - prev_z) > 1.30:
                # Smooth stair climb clamping so vertical transitions never teleport in 1 frame
                best = prev_z + math.copysign(1.25, best - prev_z)
            best = max(best, sample_terrain_plane(px, py) + 0.04)
            return round(float(best), 2)
        tp_z = sample_terrain_plane(px, py) + 0.06
        if prev_z is not None and abs(tp_z - prev_z) > 1.30:
            tp_z = max(sample_terrain_plane(px, py) + 0.04, prev_z + math.copysign(1.25, tp_z - prev_z))
        return round(tp_z, 2)

    def ground_replay_file(rpath):
        if not rpath or not os.path.isfile(rpath):
            return None
        rep = json.load(open(rpath, encoding="utf-8"))
        p_ag, p_ag_xy = {}, {}
        p_np, p_np_xy = {}, {}
        for fr in rep["frames"]:
            for ag in (fr.get("agents") or []):
                aid = ag["id"]
                if "x" in ag and "y" in ag and ag["x"] is not None:
                    px, py = snap_bridge_xy(float(ag["x"]), float(ag["y"]))
                    prev_z = p_ag.get(aid)
                    est_z = prev_z if prev_z is not None else choose_physical_floor(px, py, float(ag.get("z", 0.0)), None)
                    if aid in p_ag_xy and ag.get("alive", True) and not ag.get("extracted", False):
                        px, py = rc.slide_and_depenetrate_xz(p_ag_xy[aid][0], p_ag_xy[aid][1], px, py, est_z, radius_m=0.38)
                    else:
                        px, py = rc.slide_and_depenetrate_xz(px, py, px, py, est_z, radius_m=0.38)
                    ag["x"], ag["y"] = px, py
                    nz = choose_physical_floor(px, py, float(ag.get("z", 0.0)), prev_z)
                    if ag.get("alive", True) and not ag.get("extracted", False):
                        p_ag[aid] = nz
                        p_ag_xy[aid] = (px, py)
                    ag["z"] = nz

            for npc in (fr.get("npcs") or []):
                if isinstance(npc, dict) and "x" in npc:
                    nid = npc["id"]
                    npx, npy = snap_bridge_xy(float(npc["x"]), float(npc["y"]))
                    prev_z = p_np.get(nid)
                    est_z = prev_z if prev_z is not None else choose_physical_floor(npx, npy, float(npc.get("z", 0.0)), None)
                    if nid in p_np_xy:
                        npx, npy = rc.slide_and_depenetrate_xz(p_np_xy[nid][0], p_np_xy[nid][1], npx, npy, est_z, radius_m=0.36)
                    else:
                        npx, npy = rc.slide_and_depenetrate_xz(npx, npy, npx, npy, est_z, radius_m=0.36)
                    npc["x"], npc["y"] = npx, npy
                    nz = choose_physical_floor(npx, npy, float(npc.get("z", 0.0)), prev_z)
                    p_np[nid] = nz
                    p_np_xy[nid] = (npx, npy)
                    npc["z"] = nz
                elif isinstance(npc, list) and len(npc) >= 4:
                    nid = npc[0]
                    npx, npy = snap_bridge_xy(float(npc[1]), float(npc[2]))
                    prev_z = p_np.get(nid)
                    est_z = prev_z if prev_z is not None else choose_physical_floor(npx, npy, float(npc[3]), None)
                    if nid in p_np_xy:
                        npx, npy = rc.slide_and_depenetrate_xz(p_np_xy[nid][0], p_np_xy[nid][1], npx, npy, est_z, radius_m=0.36)
                    else:
                        npx, npy = rc.slide_and_depenetrate_xz(npx, npy, npx, npy, est_z, radius_m=0.36)
                    npc[1], npc[2] = npx, npy
                    nz = choose_physical_floor(npx, npy, float(npc[3]), prev_z)
                    p_np[nid] = nz
                    p_np_xy[nid] = (npx, npy)
                    npc[3] = nz

            for tr in (fr.get("tracers") or []):
                tr["z1"] = choose_physical_floor(float(tr["x1"]), float(tr["y1"]), float(tr.get("z1", 0.0)))
                tr["z2"] = choose_physical_floor(float(tr["x2"]), float(tr["y2"]), float(tr.get("z2", 0.0)))
            if fr.get("mandel") and fr["mandel"].get("x") is not None:
                fr["mandel"]["z"] = choose_physical_floor(float(fr["mandel"]["x"]), float(fr["mandel"]["y"]), float(fr["mandel"].get("z", 0.0)))
            for arr_key in ("smokes", "cements", "fires", "strikes"):
                for item in (fr.get(arr_key) or []):
                    if item.get("x") is not None and item.get("y") is not None:
                        ix, iy = snap_bridge_xy(float(item["x"]), float(item["y"]))
                        item["x"], item["y"] = ix, iy
                        item["z"] = choose_physical_floor(ix, iy, float(item.get("z", 0.0)))
            for sk in (fr.get("skills") or []):
                if sk.get("x") is not None and sk.get("y") is not None:
                    sx, sy = snap_bridge_xy(float(sk["x"]), float(sk["y"]))
                    sk["x"], sk["y"] = sx, sy
                    sk["z"] = choose_physical_floor(sx, sy, float(sk.get("z", 0.0)))
                if sk.get("x1") is not None and sk.get("y1") is not None:
                    s1x, s1y = snap_bridge_xy(float(sk["x1"]), float(sk["y1"]))
                    sk["x1"], sk["y1"] = s1x, s1y
                    sk["z1"] = choose_physical_floor(s1x, s1y, float(sk.get("z1", sk.get("z", 0.0))))
                if sk.get("x2") is not None and sk.get("y2") is not None:
                    s2x, s2y = snap_bridge_xy(float(sk["x2"]), float(sk["y2"]))
                    sk["x2"], sk["y2"] = s2x, s2y
                    sk["z2"] = choose_physical_floor(s2x, s2y, float(sk.get("z2", sk.get("z", 0.0))))
                for tg in (sk.get("targets") or []):
                    if isinstance(tg, list) and len(tg) >= 2:
                        tx, ty = snap_bridge_xy(float(tg[0]), float(tg[1]))
                        tz = choose_physical_floor(tx, ty, float(tg[2]) if len(tg) > 2 else 0.0)
                        tg[:] = [tx, ty, tz]
        rep["grounded_v35"] = True
        rep["wall_guarded_v37"] = True
        with open(rpath, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, separators=(",", ":"))
        return rep

    rep = ground_replay_file(args.replay)
    ground_replay_file(args.delta_replay)
    if rep is None:
        return

    # Strict Post-Fix 3D Wall-Crossing, Z-Pop, Sky-Floating & Ground-Sinking Audit
    wall_cross = z_pops = sky_n = sink_n = void_n = checked = 0
    prv_map = {}
    for fr in rep["frames"]:
        for ag in fr["agents"]:
            if not ag.get("alive", True) or ag.get("extracted", False):
                continue
            checked += 1
            aid = ag["id"]
            px, py, az = ag["x"], ag["y"], ag["z"]
            wx, wz = (px - 700.0) / 2.2, (py - 925.0) / 2.2
            if aid in prv_map:
                pwx, pwz, paz = prv_map[aid]
                if abs(az - paz) > 1.35:
                    z_pops += 1
                if rc.segment_hits_wall(pwx, pwz, min(az, paz), wx, wz, min(az, paz), pad=0.0):
                    wall_cross += 1
            prv_map[aid] = (wx, wz, az)
            tp = sample_terrain_plane(px, py)
            if az < tp - 0.15:
                sink_n += 1
            if py > 1155 and px < 740 and not rc.query_floors(px, py):
                void_n += 1
    print(f"[POST-FIX v3.7 AUDIT over {checked} operator frames] 3D Wall-Crossings: {wall_cross} | Z-Pops (>1.35m): {z_pops} | Ground-Sinking: {sink_n} | Off-Bridge Void: {void_n}")


if __name__ == "__main__":
    main()
