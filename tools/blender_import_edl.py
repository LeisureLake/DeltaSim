"""
Blender 4.x Non-Linear EDL Batch Importer & Zone-Culled Renderer for DeltaSim Space City
Usage:
  blender -b your_space_city_scene.blend -P tools/blender_import_edl.py -- \
      --replay replays/sample_replay.json \
      --edl replays/sample_director_edl.json \
      --map-data data/space_city_map_data.json \
      --out-dir renders/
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
    """Converts 1400x1850 Space City tactical pixel coords to metric Z-up Blender world coords."""
    wx = (px - 700.0) / px_per_m
    wy = -(py - 925.0) / px_per_m
    return (wx, wy, z)


def ensure_graybox_map(map_data):
    """Creates extruded 3D tactical graybox buildings if no unpacked Space City mesh is present."""
    if bpy.data.collections.get("SpaceCity_Graybox"):
        return
    col = bpy.data.collections.new("SpaceCity_Graybox")
    bpy.context.scene.collection.children.link(col)

    for idx, pts in enumerate(map_data.get("buildings", [])):
        mesh = bpy.data.meshes.new(f"BldgMesh_{idx}")
        verts_bottom = [map_xy_to_blender(p[0], p[1], 0.0) for p in pts]
        h = 18.0 if idx in (0, 8) else 11.5
        verts_top = [map_xy_to_blender(p[0], p[1], h) for p in pts]
        n = len(pts)
        verts = verts_bottom + verts_top
        faces = [list(range(n)), list(range(n, 2 * n))]
        for i in range(n):
            j = (i + 1) % n
            faces.append([i, j, n + j, n + i])
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(f"SpaceCity_Bldg_{idx:02d}", mesh)
        col.objects.link(obj)


def build_edl_timeline(replay, edl, map_data, out_dir, do_render=False):
    scene = bpy.context.scene
    fps = int(edl.get("fps", 60))
    scene.render.fps = fps
    ensure_graybox_map(map_data)

    # Clear old markers
    scene.timeline_markers.clear()

    # Create or bind 7 AI operator proxies
    agent_objs = {}
    for ag_meta in replay["roster"]:
        aid = ag_meta["id"]
        obj = bpy.data.objects.get(f"Agent_{aid}")
        if obj is None:
            bpy.ops.mesh.primitive_capsule_add(radius=0.42, depth=1.75, location=(0, 0, 0.9))
            obj = bpy.context.active_object
            obj.name = f"Agent_{aid}"
        agent_objs[aid] = obj

    frames_by_t = {f["t"]: f for f in replay["frames"]}
    sorted_ts = sorted(frames_by_t.keys())

    def sample_frame(sim_t):
        if not sorted_ts:
            return None
        nearest_t = min(sorted_ts, key=lambda x: abs(x - sim_t))
        return frames_by_t[nearest_t]

    cursor_frame = 1
    shot_ranges = []

    for shot in edl["shots"]:
        sid = shot["id"]
        t0, t1 = shot["sim_time"]
        dur_frames = max(1, int(round((t1 - t0) * fps)))
        start_f = cursor_frame
        end_f = cursor_frame + dur_frames - 1

        # Dedicated camera per shot -> bound to Timeline Marker to prevent Motion Blur ghosting on cuts!
        cam_data = bpy.data.cameras.new(f"CamData_{sid}")
        cam_data.lens_unit = "FOV"
        cam_data.angle = math.radians(float(shot.get("fov", 60)))
        cam_obj = bpy.data.objects.new(f"Cam_{sid}", cam_data)
        scene.collection.objects.link(cam_obj)

        marker = scene.timeline_markers.new(name=sid, frame=start_f)
        marker.camera = cam_obj

        mode = shot.get("mode", "3p_follow")
        target_id = shot.get("target")

        # Keyframe only the compacted EDL frames (skips 85%+ dead looting time!)
        step_f = max(1, fps // 10)
        for f in range(start_f, end_f + 1, step_f):
            sim_t = t0 + (f - start_f) / fps
            snap = sample_frame(sim_t)
            if not snap:
                continue
            target_pos = (0.0, 0.0, 1.6)
            target_yaw = 0.0
            for ag_s in snap["agents"]:
                obj = agent_objs.get(ag_s["id"])
                if not obj:
                    continue
                wx, wy, wz = map_xy_to_blender(ag_s["x"], ag_s["y"], 0.9)
                obj.location = (wx, wy, wz)
                obj.rotation_euler = (0.0, 0.0, -ag_s["yaw"])
                obj.keyframe_insert(data_path="location", frame=f)
                obj.keyframe_insert(data_path="rotation_euler", frame=f)
                if ag_s["id"] == target_id:
                    target_pos = (wx, wy, 1.65)
                    target_yaw = -ag_s["yaw"]

            if mode == "1p":
                cam_obj.location = (target_pos[0] + math.cos(target_yaw) * 0.25,
                                    target_pos[1] + math.sin(target_yaw) * 0.25,
                                    1.62)
                look_at = mathutils.Vector((target_pos[0] + math.cos(target_yaw) * 18.0,
                                            target_pos[1] + math.sin(target_yaw) * 18.0,
                                            1.52))
            elif mode == "free_spline":
                angle = (f - start_f) * 0.008
                cam_obj.location = (target_pos[0] + math.cos(angle) * 28.0,
                                    target_pos[1] + math.sin(angle) * 28.0,
                                    22.0)
                look_at = mathutils.Vector(target_pos)
            else:  # 3p_follow over-shoulder
                cam_obj.location = (target_pos[0] - math.cos(target_yaw) * 4.8 + math.sin(target_yaw) * 1.1,
                                    target_pos[1] - math.sin(target_yaw) * 4.8 - math.cos(target_yaw) * 1.1,
                                    2.85)
                look_at = mathutils.Vector((target_pos[0] + math.cos(target_yaw) * 12.0,
                                            target_pos[1] + math.sin(target_yaw) * 12.0,
                                            1.4))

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
            # Apply per-shot Zone Collection Culling to save VRAM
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

    replay = json.load(open(args.replay, encoding="utf-8"))
    edl = json.load(open(args.edl, encoding="utf-8"))
    map_data = json.load(open(args.map_data, encoding="utf-8"))
    build_edl_timeline(replay, edl, map_data, args.out_dir, do_render=args.render)


if __name__ == "__main__":
    main()
