#!/usr/bin/env python3
"""
DeltaSim v3.4 — High-Res Textured `.blend` Map Auto-Calibrator & Visual Verification Tool
==========================================================================================
Drop your downloaded textured `航天基地.blend` (or `.fbx/.glb`) into `models/` (or `models/map/`)
and run this 5-second tool once on your Windows RTX 4080 SUPER / Mac before batch rendering:

  blender -b -P tools/calibrate_blend_map.py -- --models models

What it does:
  1. Discovers your textured High-Res Space City `.blend` map in `models/` (ignoring `space_city_real_proxy.glb`).
  2. Automatically detects Unreal Centimeters (`cm`), Unreal Meters (`m`), or Re-Centered Community `.blend`
     coordinates, aligns it onto DeltaSim's verified Space City meter grid, and writes `models/map_calibration.json`.
  3. Places bright glowing crimson/cyan 3D calibration beacons at 6 key landmarks (中控主楼、总裁 4F、离心室、黑室、
     跨海发射大桥、火箭发射台) and renders an instant orthographic top-down verification image to
     `models/map_alignment_check.png` so you can confirm 1:1 alignment in 5 seconds!
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blender_import_edl as bi


def main():
    import bpy

    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", "--models-dir", dest="models_dir", default="models")
    ap.add_argument("--map-data", default="data/space_city_map_data.json")
    ap.add_argument("--map-scale", type=float, default=0.0)
    ap.add_argument("--map-offset", default="")
    ap.add_argument("--map-rot-z", type=float, default=0.0)
    ap.add_argument("--map-flip-y", action="store_true")
    ap.add_argument("--out", default="models/map_alignment_check.png")
    args = ap.parse_args(argv)

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    models_dir = os.path.abspath(args.models_dir)
    map_data = json.load(open(os.path.abspath(args.map_data), encoding="utf-8"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bi.configure_render_and_gpu(scene, "CYCLES", 12, "1000x1320", 24)
    stage_col, _ = bi.ensure_map_and_platforms(
        map_data,
        models_dir,
        os.path.join(root_dir, "data", "space_city_base.jpg"),
        cli_args=args,
    )

    # Place glowing red landmark pillars at 6 anchor POIs for instant visual alignment verification
    mat_beacon = bi.make_mat("Mat_CalibBeacon", "#ff2a55", roughness=0.1, emission=18.0)
    lms = map_data.get("landmarks", {})
    px_per_m = float(map_data.get("px_per_meter", 2.2))
    for k in ("poi_ctrl_in", "poi_ceo", "poi_centrifuge", "poi_black", "bridge_camp", "extract_rocket"):
        if k not in lms:
            continue
        gz = bi.resolve_sim_z_on_map(lms[k]["x"], lms[k]["y"], 0.0)
        wx, wy, _ = bi.map_xy_to_blender(lms[k]["x"], lms[k]["y"], 0.0, px_per_m)
        bi.add_cyl(f"CalibBeacon_{k}", (wx, wy, gz + 18.0), 3.2, 36.0, mat_beacon, stage_col)

    cam_d = bpy.data.cameras.new("OrthoCheckCam")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 760.0
    cam_d.clip_end = 2000.0
    cam = bpy.data.objects.new("OrthoCheckCamObj", cam_d)
    cam.location = (0.0, 20.0, 420.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    stage_col.objects.link(cam)
    scene.camera = cam
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.abspath(args.out)
    bpy.ops.render.render(write_still=True)
    print(f"[DeltaSim Calibrator] Rendered top-down alignment verification image -> {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
