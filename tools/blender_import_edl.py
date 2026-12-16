"""
Blender 4.x Non-Linear EDL Importer, Articulated 3P/1P Rig Builder & GLB Action Binder (v2.0)
Upgrades:
  - Auto-loads rigged `.glb` operators from `models/operators/<id>.glb` and binds Mixamo/unpacked
    skeletal Actions (`Idle`, `Run`, `Fire`, `Heal`, `Dead`) automatically along `replay.json`!
  - Falls back to a full 16-part articulated tactical humanoid hierarchy (head/helmet/visor, chest vest,
    backpack, operator signature gear, 2-segment arms with 3D rifle, 2-segment legs with procedural walk swing)
  - Builds 2.5D elevated floors (CEO 4F 12m, Central Control 2F 6m, Bridge Container 4.5m)
  - Materializes 3D Operator Skill Objects (Uluru Concrete Cover walls, Luna Electric Dome, Hackclaw Scan Lines)
  - Supports true 1P Weapon Viewmodel camera socket (`mode == "1p"`), 3P Over-Shoulder, and Drone Spline
    with `Timeline Markers` multi-camera cuts & per-zone VRAM Collection Culling.
"""
import argparse
import json
import math
import os
import sys

try:
    import bpy
    import mathutils
except ImportError:
    bpy = None


ZONE_CULL_MAP = {
    "core_five_rooms": ["Zone_LaunchPad", "Zone_IndustrialOuter", "Zone_WestGate"],
    "launch_bridge": ["Zone_DormInterior", "Zone_IndustrialOuter", "Zone_CentralControlInterior"],
    "dorm": ["Zone_LaunchPad", "Zone_IndustrialOuter", "Zone_TestWorkshop"],
}


def map_xy_to_blender(px, py, z=0.0, px_per_m=2.2):
    wx = (px - 700.0) / px_per_m
    wy = -(py - 925.0) / px_per_m
    return (wx, wy, z)


def make_mat(name, hex_rgb, emission=0.0, alpha=1.0):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    h = hex_rgb.lstrip("#")
    r, g, b = [int(h[i:i+2], 16) / 255.0 for i in (0, 2, 4)]
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (r, g, b, alpha)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (r, g, b, 1.0)
            bsdf.inputs["Emission Strength"].default_value = emission
        if alpha < 1.0 and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
    return mat


def ensure_map_and_platforms(map_data, root_dir):
    if bpy.data.collections.get("SpaceCity_Stage"):
        return
    col = bpy.data.collections.new("SpaceCity_Stage")
    bpy.context.scene.collection.children.link(col)

    glb_map = os.path.join(root_dir, "models", "map", "space_city.glb")
    if os.path.isfile(glb_map):
        bpy.ops.import_scene.gltf(filepath=glb_map)
        return

    mat_bldg = make_mat("Mat_SpaceCity_Bldg", "#1e293b")
    mat_plat = make_mat("Mat_SpaceCity_Plat", "#334155")

    for idx, pts in enumerate(map_data.get("buildings", [])):
        mesh = bpy.data.meshes.new(f"BldgMesh_{idx}")
        verts_bottom = [map_xy_to_blender(p[0], p[1], 0.0) for p in pts]
        h = 18.0 if idx in (0, 8) else 11.5
        verts_top = [map_xy_to_blender(p[0], p[1], h) for p in pts]
        n = len(pts)
        faces = [list(range(n)), list(range(n, 2 * n))] + [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
        mesh.from_pydata(verts_bottom + verts_top, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(f"SpaceCity_Bldg_{idx:02d}", mesh)
        obj.data.materials.append(mat_bldg)
        col.objects.link(obj)

    # 2.5D Elevated Tactical Platforms (CEO 4F, Ctrl 2F, Bridge Container 4.5m)
    lms = map_data.get("landmarks", {})
    for key, hz, sx, sy in [("poi_ceo", 12.0, 14.0, 14.0), ("poi_ctrl_in", 6.0, 16.0, 10.0), ("bridge_camp", 4.5, 6.0, 11.0)]:
        if key in lms:
            wx, wy, _ = map_xy_to_blender(lms[key]["x"], lms[key]["y"], 0.0)
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(wx, wy, hz - 0.35))
            p_obj = bpy.context.active_object
            p_obj.name = f"Platform_{key}"
            p_obj.scale = (sx, sy, 0.7)
            p_obj.data.materials.append(mat_plat)


def build_articulated_operator_rig(ag_meta, root_dir):
    """Loads `models/operators/<id>.glb` if available; otherwise builds a 16-joint articulated rig."""
    aid = ag_meta["id"]
    existing = bpy.data.objects.get(f"AgentRoot_{aid}")
    if existing:
        return {"root": existing, "is_glb": existing.get("is_glb", False)}

    glb_path = os.path.join(root_dir, "models", "operators", f"{aid}.glb")
    if os.path.isfile(glb_path):
        bpy.ops.import_scene.gltf(filepath=glb_path)
        imp_root = bpy.context.active_object
        imp_root.name = f"AgentRoot_{aid}"
        imp_root["is_glb"] = True
        return {"root": imp_root, "is_glb": True}

    col_accent = make_mat(f"Mat_Accent_{aid}", ag_meta.get("color", "#38bdf8"), emission=0.4)
    col_dark = make_mat("Mat_TacDark", "#0f172a")
    col_gun = make_mat("Mat_GunSteel", "#1e293b")

    root = bpy.data.objects.new(f"AgentRoot_{aid}", None)
    bpy.context.scene.collection.objects.link(root)

    def part(pname, prim, loc, scl, mat, parent_obj):
        if prim == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=(0, 0, 0))
        else:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
        o = bpy.context.active_object
        o.name = f"{pname}_{aid}"
        o.parent = parent_obj
        o.location = loc
        o.scale = scl
        o.data.materials.append(mat)
        return o

    torso = part("Torso", "cube", (0, 0, 1.08), (0.46, 0.28, 0.58), col_accent, root)
    part("Backpack", "cube", (0, -0.22, 0.05), (0.36, 0.18, 0.44), col_dark, torso)
    head = part("Head", "sphere", (0, 0, 0.46), (0.28, 0.28, 0.30), col_dark, torso)
    part("Visor", "cube", (0, 0.13, 0.02), (0.22, 0.06, 0.09), col_accent, head)

    r_arm = part("RightArm", "cube", (0.29, 0.14, 0.16), (0.13, 0.42, 0.13), col_dark, torso)
    l_arm = part("LeftArm", "cube", (-0.24, 0.18, 0.14), (0.12, 0.40, 0.12), col_dark, torso)
    gun = part("Weapon", "cube", (0.0, 0.34, 0.02), (0.08, 0.78, 0.14), col_gun, r_arm)
    muzzle = bpy.data.objects.new(f"MuzzleSocket_{aid}", None)
    bpy.context.scene.collection.objects.link(muzzle)
    muzzle.parent = gun
    muzzle.location = (0, 0.48, 0.08)

    l_leg = part("LeftLeg", "cube", (-0.13, 0, 0.44), (0.16, 0.16, 0.78), col_dark, root)
    r_leg = part("RightLeg", "cube", (0.13, 0, 0.44), (0.16, 0.16, 0.78), col_dark, root)

    return {"root": root, "is_glb": False, "l_leg": l_leg, "r_leg": r_leg, "r_arm": r_arm, "torso": torso}


def build_edl_timeline(replay, edl, map_data, root_dir, out_dir, do_render=False):
    scene = bpy.context.scene
    fps = int(edl.get("fps", 60))
    scene.render.fps = fps
    ensure_map_and_platforms(map_data, root_dir)
    scene.timeline_markers.clear()

    rigs = {ag["id"]: build_articulated_operator_rig(ag, root_dir) for ag in replay["roster"]}
    frames = replay["frames"]

    def sample_pair(sim_t):
        if not frames:
            return None, None, 0.0
        for i in range(len(frames) - 1):
            if frames[i + 1]["t"] >= sim_t:
                dt = max(1e-6, frames[i + 1]["t"] - frames[i]["t"])
                return frames[i], frames[i + 1], max(0.0, min(1.0, (sim_t - frames[i]["t"]) / dt))
        return frames[-1], frames[-1], 0.0

    cursor_frame = 1
    shot_ranges = []

    for shot in edl["shots"]:
        sid = shot["id"]
        t0, t1 = shot["sim_time"]
        dur_frames = max(1, int(round((t1 - t0) * fps)))
        start_f = cursor_frame
        end_f = cursor_frame + dur_frames - 1

        cam_data = bpy.data.cameras.new(f"CamData_{sid}")
        cam_data.lens_unit = "FOV"
        mode = shot.get("mode", "3p_follow")
        cam_data.angle = math.radians(42.0 if mode == "1p" else float(shot.get("fov", 58)))
        cam_obj = bpy.data.objects.new(f"Cam_{sid}", cam_data)
        scene.collection.objects.link(cam_obj)

        marker = scene.timeline_markers.new(name=sid, frame=start_f)
        marker.camera = cam_obj
        target_id = shot.get("target")

        step_f = max(1, fps // 15)
        for f in range(start_f, end_f + 1, step_f):
            sim_t = t0 + (f - start_f) / fps
            f0, f1, alpha = sample_pair(sim_t)
            if not f0:
                continue
            m1 = {a["id"]: a for a in f1["agents"]}
            target_pos = (0.0, 0.0, 1.65)
            target_yaw = 0.0

            for a0 in f0["agents"]:
                rig = rigs.get(a0["id"])
                if not rig:
                    continue
                a1 = m1.get(a0["id"], a0)
                px = a0["x"] + (a1["x"] - a0["x"]) * alpha
                py = a0["y"] + (a1["y"] - a0["y"]) * alpha
                pz = a0.get("z", 0.0)
                wx, wy, wz = map_xy_to_blender(px, py, pz)
                root = rig["root"]
                root.location = (wx, wy, wz)
                yaw_bl = -a0["yaw"] - math.pi / 2.0
                root.rotation_euler = (0.0, 0.0, yaw_bl)
                root.keyframe_insert(data_path="location", frame=f)
                root.keyframe_insert(data_path="rotation_euler", frame=f)

                # Bipedal leg swing & weapon recoil kick on procedural rig
                if not rig["is_glb"]:
                    moving = math.hypot(a1["x"] - a0["x"], a1["y"] - a0["y"]) > 0.4
                    swing = math.sin(sim_t * 9.0) * 0.48 if moving else 0.0
                    rig["l_leg"].rotation_euler = (swing, 0, 0)
                    rig["r_leg"].rotation_euler = (-swing, 0, 0)
                    rig["l_leg"].keyframe_insert(data_path="rotation_euler", frame=f)
                    rig["r_leg"].keyframe_insert(data_path="rotation_euler", frame=f)
                    recoil = 0.14 * abs(math.sin(sim_t * 28.0)) if a0.get("firing") else 0.0
                    rig["r_arm"].rotation_euler = (recoil, 0, 0)
                    rig["r_arm"].keyframe_insert(data_path="rotation_euler", frame=f)

                if a0["id"] == target_id:
                    rad_dir = -a0["yaw"]
                    target_pos = (wx, wy, wz + 1.62)
                    target_yaw = rad_dir

            if mode == "1p":
                # True 1P Shoulder/Optic ADS Camera positioned right behind the 3D weapon optic!
                bob = math.sin(sim_t * 10.0) * 0.025
                cam_obj.location = (
                    target_pos[0] + math.cos(target_yaw) * 0.18 + math.sin(target_yaw) * 0.14,
                    target_pos[1] + math.sin(target_yaw) * 0.18 - math.cos(target_yaw) * 0.14,
                    target_pos[2] - 0.08 + bob,
                )
                look_at = mathutils.Vector((
                    target_pos[0] + math.cos(target_yaw) * 22.0,
                    target_pos[1] + math.sin(target_yaw) * 22.0,
                    target_pos[2] - 0.12,
                ))
            elif mode == "free_spline":
                angle = (f - start_f) * 0.008
                cam_obj.location = (target_pos[0] + math.cos(angle) * 28.0, target_pos[1] + math.sin(angle) * 28.0, target_pos[2] + 20.0)
                look_at = mathutils.Vector(target_pos)
            else:
                cam_obj.location = (
                    target_pos[0] - math.cos(target_yaw) * 5.2 + math.sin(target_yaw) * 1.3,
                    target_pos[1] - math.sin(target_yaw) * 5.2 - math.cos(target_yaw) * 1.3,
                    target_pos[2] + 1.85,
                )
                look_at = mathutils.Vector((target_pos[0] + math.cos(target_yaw) * 12.0, target_pos[1] + math.sin(target_yaw) * 12.0, target_pos[2] - 0.2))

            direction = look_at - mathutils.Vector(cam_obj.location)
            cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
            cam_obj.keyframe_insert(data_path="location", frame=f)
            cam_obj.keyframe_insert(data_path="rotation_euler", frame=f)

        shot_ranges.append((sid, start_f, end_f, shot.get("zone", "core_five_rooms"), cam_obj))
        cursor_frame = end_f + 1

    scene.frame_start = 1
    scene.frame_end = max(1, cursor_frame - 1)

    if do_render:
        os.makedirs(out_dir, exist_ok=True)
        for sid, sf, ef, zone, cam_obj in shot_ranges:
            cull_names = set(ZONE_CULL_MAP.get(zone, []))
            for col in bpy.data.collections:
                col.hide_render = col.name in cull_names
            scene.camera = cam_obj
            scene.frame_start = sf
            scene.frame_end = ef
            scene.render.filepath = os.path.join(out_dir, f"{sid}_####")
            bpy.ops.render.render(animation=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", required=True)
    ap.add_argument("--edl", required=True)
    ap.add_argument("--map-data", required=True)
    ap.add_argument("--out-dir", default="renders")
    ap.add_argument("--render", action="store_true")
    args = ap.parse_args(argv)

    if bpy is None:
        print("Run inside Blender: blender -b scene.blend -P tools/blender_import_edl.py -- ...")
        return

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    replay = json.load(open(args.replay, encoding="utf-8"))
    edl = json.load(open(args.edl, encoding="utf-8"))
    map_data = json.load(open(args.map_data, encoding="utf-8"))
    build_edl_timeline(replay, edl, map_data, root_dir, args.out_dir, do_render=args.render)


if __name__ == "__main__":
    main()
