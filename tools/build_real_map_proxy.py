#!/usr/bin/env python3
"""
DeltaSim v3.4 — Real In-Game Space City (`hangtianjidi.bin` TIMEPX01) -> 3D Proxy & Elevation Builder
====================================================================================================
Converts open-source Delta Force: Space City PhysX 3D scene geometry (`QH190311/delta-force-3d-map`)
into:
  1. `data/space_city_real_elevation.json` — Sub-meter UE-to-Radar calibration + 140x185 walkable ground Z grid
  2. `models/space_city_real_proxy.glb` — Watertight multi-zone 3D architectural mesh (air-walls stripped, ~8-11 MB)
  3. `/tmp/dfm_physx/web_proxy_pack.gz` — Compact quantized int16 3D mesh buffer (~1.1 MB) for
     instant 60-FPS zero-dependency embedding inside `web/delta_space_city_director.html`.

Run inside headless Blender:
  blender -b -P tools/build_real_map_proxy.py -- --bin /tmp/dfm_physx/hangtianjidi.bin
"""

import argparse
import gzip
import json
import math
import os
import struct
import sys
import numpy as np

UE_TO_RADAR_SCALE = 1.81
UE_TO_RADAR_OX = 681.0
UE_TO_RADAR_OY = 828.0
RADAR_PX_PER_M = 2.2
UE_GROUND_Z_M = -33.65
UE_TO_SIM_SCALE = UE_TO_RADAR_SCALE / RADAR_PX_PER_M  # 0.8227272727


def parse_timepx01(bin_path):
    data = open(bin_path, "rb").read()
    if data[:8] != b"TIMEPX01":
        raise ValueError(f"{bin_path} is not a TIMEPX01 file")
    n_xf, _, _ = struct.unpack_from("<III", data, 12)
    hulls = []
    p = 64
    n = len(data)
    while p + 12 <= n:
        vc, tc, fl = struct.unpack_from("<III", data, p)
        if vc == 0 or vc > 2_000_000 or tc > 4_000_000 or fl > 0xFFFF:
            break
        vs = p + 12
        ve = vs + vc * 12
        ie = ve + tc * 6
        if ie > n:
            break
        idx = np.frombuffer(data, dtype="<u2", count=tc * 3, offset=ve)
        if idx.size and int(idx.max()) >= vc:
            break
        verts = np.frombuffer(data, dtype="<f4", count=vc * 3, offset=vs).reshape(-1, 3)
        verts = np.where((verts > -1e7) & (verts < 1e7), verts, 0.0)
        hulls.append((verts, idx.reshape(-1, 3)))
        p = ie

    dt = np.dtype([
        ("quat", "<f4", (4,)),
        ("pos", "<f4", (3,)),
        ("scl", "<f4", (3,)),
        ("hull", "<u4"),
        ("pad", "<u4"),
    ])
    xfs = np.frombuffer(data, dtype=dt, count=n_xf, offset=n - n_xf * 48)
    return hulls, xfs


def ue_cm_to_blender_xyz(verts_cm):
    ue_m = verts_cm * 0.01
    rx = ue_m[:, 0] * UE_TO_RADAR_SCALE + UE_TO_RADAR_OX
    ry = ue_m[:, 1] * UE_TO_RADAR_SCALE + UE_TO_RADAR_OY
    wx = (rx - 700.0) / RADAR_PX_PER_M
    wy = -(ry - 925.0) / RADAR_PX_PER_M
    wz = (ue_m[:, 2] - UE_GROUND_Z_M) * UE_TO_SIM_SCALE
    return np.column_stack([wx, wy, wz]).astype(np.float32), rx, ry


def is_invisible_airwall_or_cliff(rx_c, ry_c, wx_span, wy_span, z_min, z_max):
    dz = z_max - z_min
    if z_max > 75.0 or z_min < -9.5:
        return True
    is_rocket_pad = (430 <= rx_c <= 610) and (1260 <= ry_c <= 1460)
    is_ceo_core = (620 <= rx_c <= 750) and (700 <= ry_c <= 885)
    if not is_rocket_pad and not is_ceo_core and z_max > 32.0:
        return True
    if dz > 22.0 and min(wx_span, wy_span) < 3.6 and not is_rocket_pad:
        return True
    if ry_c < 295 or (rx_c < 185 and ry_c < 520) or (rx_c > 1190 and ry_c > 900):
        return True
    return False


def classify_zone(rx_c, ry_c, z_min, z_max, dz):
    if ry_c > 1075 and rx_c < 740:
        return 3
    is_core_ceo = (625 <= rx_c <= 748) and (710 <= ry_c <= 825)
    roof_thresh = 15.5 if is_core_ceo else (7.5 if ry_c < 540 else 6.8)
    if z_min >= roof_thresh and dz < 4.8:
        return 2
    if dz < 2.9 and (z_max - z_min) < 2.9:
        return 4
    if z_max > 5.0:
        return 1
    return 0


def cluster_mesh(V, F, cell_m, min_area=0.0):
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


def build_elevation_grid(all_rx, all_ry, all_wz, out_json_path):
    gw, gh = 140, 185
    grid = np.zeros((gh, gw), dtype=np.float32)

    valid = (all_wz >= -2.5) & (all_wz <= 16.0)
    gx = np.clip((all_rx[valid] / 10.0).astype(np.int32), 0, gw - 1)
    gy = np.clip((all_ry[valid] / 10.0).astype(np.int32), 0, gh - 1)
    vz = all_wz[valid]

    buckets = [[[] for _ in range(gw)] for _ in range(gh)]
    for x_i, y_i, z_i in zip(gx, gy, vz):
        buckets[y_i][x_i].append(float(z_i))

    raw_mask = np.zeros((gh, gw), dtype=bool)
    for y_i in range(gh):
        for x_i in range(gw):
            arr = buckets[y_i][x_i]
            if len(arr) >= 4:
                arr.sort()
                p12 = arr[max(0, int(len(arr) * 0.12))]
                rx_m = x_i * 10 + 5
                ry_m = y_i * 10 + 5
                if ry_m > 1095 and rx_m < 690:
                    high_pts = [v for v in arr if v > 3.5]
                    if len(high_pts) >= 3:
                        p12 = high_pts[int(len(high_pts) * 0.18)]
                grid[y_i, x_i] = round(max(-1.5, min(14.0, p12)), 2)
                raw_mask[y_i, x_i] = True

    filled = grid.copy()
    mask = raw_mask.copy()
    for _ in range(3):
        nxt = filled.copy()
        nmask = mask.copy()
        for y_i in range(1, gh - 1):
            for x_i in range(1, gw - 1):
                if not mask[y_i, x_i]:
                    nbs = [
                        filled[y_i + dy, x_i + dx]
                        for dy in (-1, 0, 1)
                        for dx in (-1, 0, 1)
                        if mask[y_i + dy, x_i + dx]
                    ]
                    if len(nbs) >= 3:
                        nxt[y_i, x_i] = round(float(np.median(nbs)), 2)
                        nmask[y_i, x_i] = True
        filled, mask = nxt, nmask

    grid_dm = np.round(filled * 10.0).astype(int).tolist()
    payload = {
        "version": "3.4",
        "source": "QH190311/delta-force-3d-map (Physx/hangtianjidi.bin TIMEPX01)",
        "calibration": {
            "ue_to_radar_scale": UE_TO_RADAR_SCALE,
            "ue_to_radar_ox": UE_TO_RADAR_OX,
            "ue_to_radar_oy": UE_TO_RADAR_OY,
            "radar_px_per_m": RADAR_PX_PER_M,
            "ue_ground_z_m": UE_GROUND_Z_M,
            "ue_m_to_sim_m": round(UE_TO_SIM_SCALE, 6),
            "ue_cm_to_sim_m": round(UE_TO_SIM_SCALE * 0.01, 8),
            "blender_offset_from_ue_origin": [
                round((UE_TO_RADAR_OX - 700.0) / RADAR_PX_PER_M, 4),
                round(-(UE_TO_RADAR_OY - 925.0) / RADAR_PX_PER_M, 4),
                round((-UE_GROUND_Z_M) * UE_TO_SIM_SCALE, 4),
            ],
            "sim_structural_bbox_p5_p95": {
                "wx": [-156.8, 169.8],
                "wy": [-147.2, 232.1],
                "wz_1f": 0.0,
            },
        },
        "grid_cell_px": 10,
        "grid_w": gw,
        "grid_h": gh,
        "ground_z_decimeters": grid_dm,
    }
    os.makedirs(os.path.dirname(out_json_path), exist_ok=True)
    with open(out_json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    print(f"[Elevation] Saved {out_json_path} ({os.path.getsize(out_json_path) // 1024} KB)")


def collect_zones(hulls, xfs, min_diag_cm, capture_elev=False):
    zv = [[] for _ in range(5)]
    zt = [[] for _ in range(5)]
    zo = [0] * 5
    elev_rx, elev_ry, elev_wz = [], [], []
    kept = 0
    for i in range(len(xfs)):
        h = int(xfs["hull"][i])
        if h >= len(hulls):
            continue
        vl, fl = hulls[h]
        sx, sy, sz = np.abs(xfs["scl"][i])
        dx = float((vl[:, 0].max() - vl[:, 0].min()) * sx)
        dy = float((vl[:, 1].max() - vl[:, 1].min()) * sy)
        dz = float((vl[:, 2].max() - vl[:, 2].min()) * sz)
        diag = math.sqrt(dx * dx + dy * dy + dz * dz)
        if diag > 32000.0 or diag < min_diag_cm:
            continue
        qx, qy, qz, qw = xfs["quat"][i]
        n2 = float(qx * qx + qy * qy + qz * qz + qw * qw)
        s = 2.0 / (n2 if n2 > 1e-12 else 1.0)
        R = np.array([
            [1 - s * (qy * qy + qz * qz), s * (qx * qy - qw * qz),     s * (qx * qz + qw * qy)],
            [s * (qx * qy + qw * qz),     1 - s * (qx * qx + qz * qz), s * (qy * qz - qw * qx)],
            [s * (qx * qz - qw * qy),     s * (qy * qz + qw * qx),     1 - s * (qx * qx + qy * qy)],
        ], dtype=np.float32)
        w_cm = (vl * np.array([sx, sy, sz], dtype=np.float32)) @ R.T + xfs["pos"][i]
        w_bl, rx, ry = ue_cm_to_blender_xyz(w_cm)
        rx_c, ry_c = float(rx.mean()), float(ry.mean())
        if rx_c < 140 or rx_c > 1275 or ry_c < 260 or ry_c > 1620:
            continue
        z_min, z_max = float(w_bl[:, 2].min()), float(w_bl[:, 2].max())
        if z_max < -2.2 or z_min < -9.5:
            continue
        wxs = float(w_bl[:, 0].max() - w_bl[:, 0].min())
        wys = float(w_bl[:, 1].max() - w_bl[:, 1].min())
        if is_invisible_airwall_or_cliff(rx_c, ry_c, wxs, wys, z_min, z_max):
            continue
        if capture_elev:
            step_e = max(1, len(rx) // 40)
            elev_rx.append(rx[::step_e])
            elev_ry.append(ry[::step_e])
            elev_wz.append(w_bl[::step_e, 2])
        zid = classify_zone(rx_c, ry_c, z_min, z_max, z_max - z_min)
        ff = fl[:, [0, 2, 1]].astype(np.int32) + zo[zid]
        zv[zid].append(w_bl)
        zt[zid].append(ff)
        zo[zid] += len(w_bl)
        kept += 1
    return zv, zt, kept, elev_rx, elev_ry, elev_wz


def main():
    import bpy

    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", default="/tmp/dfm_physx/hangtianjidi.bin")
    ap.add_argument("--out-glb", default="models/space_city_real_proxy.glb")
    ap.add_argument("--out-elev", default="data/space_city_real_elevation.json")
    ap.add_argument("--out-web-gz", default="/tmp/dfm_physx/web_proxy_pack.gz")
    args = ap.parse_args(argv)

    hulls, xfs = parse_timepx01(args.bin)

    # 1) Walkable elevation grid + Blender GLB architectural proxy (~10-12 MB without redundant loop normals)
    zv_glb, zt_glb, k_glb, erx, ery, ewz = collect_zones(hulls, xfs, 260.0, capture_elev=True)
    build_elevation_grid(np.concatenate(erx), np.concatenate(ery), np.concatenate(ewz), args.out_elev)

    zone_specs = [
        ("RealMap_0_BaseWalls",    (0.21, 0.27, 0.34, 1.0), 0.76, 0.20),
        ("RealMap_1_UpperFloors",  (0.30, 0.39, 0.50, 1.0), 0.60, 0.32),
        ("RealMap_2_RoofsCutaway", (0.17, 0.23, 0.31, 1.0), 0.70, 0.24),
        ("RealMap_3_BridgeGantry", (0.38, 0.42, 0.47, 1.0), 0.50, 0.58),
        ("RealMap_4_CoverProps",   (0.45, 0.38, 0.28, 1.0), 0.64, 0.36),
    ]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    tot_glb = 0
    for zid, (zname, rgba, rough, metal) in enumerate(zone_specs):
        if not zv_glb[zid]:
            continue
        V = np.vstack(zv_glb[zid])
        F = np.vstack(zt_glb[zid])
        vc, fc = cluster_mesh(V, F, 0.62 if zid != 4 else 0.78, min_area=0.08)
        tot_glb += len(fc)
        mesh = bpy.data.meshes.new(zname + "_Mesh")
        mesh.from_pydata(vc.tolist(), [], fc.tolist())
        mesh.update()
        obj = bpy.data.objects.new(zname, mesh)
        bpy.context.scene.collection.objects.link(obj)
        mat = bpy.data.materials.new("Mat_" + zname)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = rough
            if "Metallic" in bsdf.inputs:
                bsdf.inputs["Metallic"].default_value = metal
        obj.data.materials.append(mat)

    os.makedirs(os.path.dirname(os.path.abspath(args.out_glb)), exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=os.path.abspath(args.out_glb),
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_normals=False,
    )
    print(f"[GLB] instances={k_glb}, tris={tot_glb}, size={os.path.getsize(args.out_glb)/1024/1024:.2f} MB")

    # 2) Web 60-FPS Embedded Proxy (~115k crisp structural triangles, ~780 KB gzipped!)
    zv_web, zt_web, k_web, _, _, _ = collect_zones(hulls, xfs, 440.0, capture_elev=False)
    subchunks, all_v, tot_t = [], [], 0
    for zid in range(5):
        if not zv_web[zid]:
            continue
        V = np.vstack(zv_web[zid])
        F = np.vstack(zt_web[zid])
        vc, fc = cluster_mesh(V, F, 1.05 if zid != 4 else 1.25, min_area=0.22)
        vt = np.column_stack([vc[:, 0], vc[:, 2], -vc[:, 1]]).astype(np.float32)
        for s in range(0, len(fc), 20000):
            fs = fc[s:s + 20000]
            uv, inv = np.unique(fs.reshape(-1), return_inverse=True)
            subchunks.append((zid, vt[uv], inv.reshape(-1, 3).astype("<u2")))
            all_v.append(vt[uv])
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

    gz = gzip.compress(bytes(buf), compresslevel=9)
    with open(args.out_web_gz, "wb") as f:
        f.write(gz)
    print(f"[WebProxy] instances={k_web}, tris={tot_t}, chunks={len(subchunks)}, gzip={len(gz)//1024} KB")


if __name__ == "__main__":
    main()
