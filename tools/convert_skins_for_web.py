#!/usr/bin/env python3
"""
DeltaSim v3.3 — Universal Operator Skin & Space City Map Batch Converter (`tools/convert_skins_for_web.py`)

Converts downloaded community / ripped 3D skin packs (`.blend`, `.fbx`, `.obj`, `.gltf`, `.glb` —
such as 爱给网 Delta Force packs, B站/模之屋配布, or Sketchfab models) into normalized `1.80m` Z-up / Y-up
`.glb` files inside `models/operators/<slot_id>.glb` and `models/map/space_city.glb` so BOTH
`tools/blender_import_edl.py` AND `web/delta_space_city_director.html` load them automatically!

Usage (run via Blender CLI):
  blender -b -P tools/convert_skins_for_web.py -- --src-dir "D:/Downloads/三角洲全干员模型包" --out-dir models/
"""
import argparse
import math
import os
import shutil
import sys

try:
    import bpy
    import mathutils
except ImportError:
    bpy = None


SLOT_KEYWORDS = [
    ("deepseek_vyron",  ("vyron", "威龙", "王宇昊", "凌霄", "铁驭")),
    ("claude_hackclaw", ("hackclaw", "骇爪", "麦晓雯", "水墨", "云图")),
    ("gemini_luna",     ("luna", "露娜", "金卢娜", "黑天鹅")),
    ("gpt_dwolf",       ("dwolf", "d-wolf", "红狼", "凯", "蚀金玫瑰")),
    ("qwen_uluru",      ("uluru", "乌鲁鲁", "大卫")),
    ("kimi_nox",        ("nox", "无名", "埃利")),
    ("doubao_stinger",  ("stinger", "蜂医", "罗伊")),
    ("boss_desmoulins", ("desmoulins", "德穆兰", "老太", "安全总监")),
]

MAP_KEYWORDS = ("space_city", "spacecity", "航天", "绝密航天", "基地地图")
SUPPORTED_EXTS = (".glb", ".gltf", ".fbx", ".blend", ".obj")


def match_target_slot(filename_or_path):
    low = filename_or_path.lower()
    if any(k in low for k in MAP_KEYWORDS):
        return ("map", "space_city")
    for slot_id, kws in SLOT_KEYWORDS:
        if any(k in low for k in kws):
            return ("operator", slot_id)
    return (None, None)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_any_3d_file(filepath):
    ext = os.path.splitext(filepath)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=filepath)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=filepath)
        else:
            bpy.ops.import_scene.obj(filepath=filepath)
    elif ext == ".blend":
        with bpy.data.libraries.load(filepath, link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        for obj in data_to.objects:
            if obj is not None:
                bpy.context.scene.collection.objects.link(obj)


def normalize_humanoid_height(target_height_m=1.80):
    mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not mesh_objs:
        return
    bpy.context.view_layer.update()
    min_x = min_y = min_z = 1e9
    max_x = max_y = max_z = -1e9
    for o in mesh_objs:
        for corner in o.bound_box:
            wc = o.matrix_world @ mathutils.Vector(corner)
            min_x, max_x = min(min_x, wc.x), max(max_x, wc.x)
            min_y, max_y = min(min_y, wc.y), max(max_y, wc.y)
            min_z, max_z = min(min_z, wc.z), max(max_z, wc.z)
    cur_h = max(1e-4, max_z - min_z)
    scale_f = target_height_m / cur_h
    cx, cy = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5

    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    wrap = bpy.data.objects.new("NormalizedRoot", None)
    bpy.context.scene.collection.objects.link(wrap)
    for r in roots:
        r.parent = wrap
    wrap.scale = (scale_f, scale_f, scale_f)
    wrap.location = (-cx * scale_f, -cy * scale_f, -min_z * scale_f)
    bpy.context.view_layer.update()


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser(description="Batch convert Delta Force .blend/.fbx/.obj skins into normalized .glb")
    ap.add_argument("--src-dir", required=True, help="Folder containing downloaded Delta Force operator/map models")
    ap.add_argument("--out-dir", default="models", help="Target models/ directory (default: models)")
    args = ap.parse_args(argv)

    if bpy is None:
        print("Please run via Blender: blender -b -P tools/convert_skins_for_web.py -- --src-dir <folder>")
        return

    os.makedirs(os.path.join(args.out_dir, "operators"), exist_ok=True)
    os.makedirs(os.path.join(args.out_dir, "map"), exist_ok=True)

    converted = []
    for root, _, files in os.walk(args.src_dir):
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in SUPPORTED_EXTS:
                continue
            full_p = os.path.join(root, fn)
            kind, slot = match_target_slot(full_p)
            if not kind:
                continue
            out_glb = (
                os.path.join(args.out_dir, "map", "space_city.glb")
                if kind == "map"
                else os.path.join(args.out_dir, "operators", f"{slot}.glb")
            )
            if ext == ".glb" and kind == "map":
                shutil.copyfile(full_p, out_glb)
                converted.append((full_p, out_glb))
                continue

            print(f"[SkinConverter] Converting {full_p} -> {out_glb} ...")
            clear_scene()
            import_any_3d_file(full_p)
            if kind == "operator":
                normalize_humanoid_height(1.80)
            bpy.ops.export_scene.gltf(filepath=out_glb, export_format="GLB")
            converted.append((full_p, out_glb))

    print(f"[SkinConverter] Done! Converted {len(converted)} asset(s):")
    for src, dst in converted:
        print(f"  {src} -> {dst}")


if __name__ == "__main__":
    main()
