#!/usr/bin/env python3
"""
DeltaSim v3.0 — Blender 4.x / 5.x Pro Esports EDL Importer & Cinematic Render Pipeline
(`tools/blender_import_edl.py`)

Compatible with Blender 4.2+ and Blender 5.x (including Blender 5.4.0 Alpha on RTX 4080 SUPER).
Features:
  1. Full CLI workflow: `--models-dir`, `--save-blend`, `--engine` (CYCLES / EEVEE auto-resolved
     across Blender 4.x & 5.x), `--samples`, `--res`, `--fps`, `--shot`, `--format`, `--render`,
     plus automatic NVIDIA OptiX / CUDA / Metal GPU acceleration.
  2. Cinematic Atmosphere & Post: Nishita Sky + Golden-Dusk Sun + Bounded Coastal Volume Fog
     (Principled Volume domain), AgX Medium-High Contrast color management, Motion Blur,
     Camera DoF tracking observed operator, and version-safe Compositor Fog-Glow Glare.
  3. Space City 3D Stage: Auto-loads `models/map/space_city.glb` when present; otherwise builds
     1:1 aerial-textured Space City terrain (`data/space_city_base.jpg`), rippled ocean plane,
     PBR weathered concrete buildings, CEO 4F skybridges (+12m), Central Control 2F terrace (+6m),
     Sea-Crossing Launch Bridge (+4.5m ambush containers, piers, guardrails), and Launch Gantry + Rocket.
  4. Materialized 3D Combat & Skill VFX: Muzzle flash cones + dynamic point lights + high-speed
     emissive bullet tracers, Uluru concrete walls & winged loitering missiles, Vyron magnetic bomb
     & blast fireball, Luna cyan electric dome, Hackclaw scan ring & red tracking beams, Stinger
     Principled-Volume smoke clouds, Boss Desmoulins M700 red sniper laser & shielded battle tanks,
     and Ascension Rocket ignition plume + liftoff.
  5. GLB Skeletal NLA State Machine & Pro Camera Grammar: Auto-slices `Idle / Run / Fire / Heal / Death`
     actions onto NLA tracks when rigged `.glb` operators exist, falls back to 16-part articulated
     humanoid rig, and supports `3p_follow`, `1p` (with 3D viewmodel rifle, breathing, sway & recoil),
     `free_spline` drone orbit, `rocket_cinematic` liftoff tracking, and `slowmo_window` speed ramps.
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
    mathutils = None


ZONE_CULL_MAP = {
    "core_five_rooms": ["Zone_LaunchPad", "Zone_IndustrialOuter", "Zone_WestGate"],
    "launch_bridge": ["Zone_DormInterior", "Zone_IndustrialOuter", "Zone_CentralControlInterior"],
    "dorm": ["Zone_LaunchPad", "Zone_IndustrialOuter", "Zone_TestWorkshop"],
}


def map_xy_to_blender(px, py, z=0.0, px_per_m=2.2):
    wx = (float(px) - 700.0) / px_per_m
    wy = -(float(py) - 925.0) / px_per_m
    return (wx, wy, float(z))


def hex_to_rgba(hex_rgb, alpha=1.0):
    h = hex_rgb.lstrip("#")
    if len(h) != 6:
        return (0.22, 0.74, 0.97, alpha)
    r, g, b = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    return (r, g, b, alpha)


def set_bsdf_input(bsdf, names, val):
    for n in names:
        if n in bsdf.inputs:
            bsdf.inputs[n].default_value = val
            return True
    return False


def make_mat(name, hex_rgb, roughness=0.55, metallic=0.15, emission=0.0, alpha=1.0, noise_bump=0.0):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    rgba = hex_to_rgba(hex_rgb, alpha)
    if bsdf:
        set_bsdf_input(bsdf, ["Base Color"], rgba)
        set_bsdf_input(bsdf, ["Roughness"], roughness)
        set_bsdf_input(bsdf, ["Metallic"], metallic)
        if emission > 0.0:
            set_bsdf_input(bsdf, ["Emission Color", "Emission"], (rgba[0], rgba[1], rgba[2], 1.0))
            set_bsdf_input(bsdf, ["Emission Strength"], emission)
        if alpha < 1.0:
            set_bsdf_input(bsdf, ["Alpha"], alpha)
            if hasattr(mat, "blend_method"):
                try:
                    mat.blend_method = "BLEND"
                except Exception:
                    pass
            if hasattr(mat, "surface_render_method"):
                try:
                    mat.surface_render_method = "BLENDED"
                except Exception:
                    pass

        if noise_bump > 0.0:
            tex_coord = nt.nodes.new("ShaderNodeTexCoord")
            noise = nt.nodes.new("ShaderNodeTexNoise")
            noise.inputs["Scale"].default_value = 16.0
            noise.inputs["Detail"].default_value = 6.0
            ramp = nt.nodes.new("ShaderNodeValToRGB")
            ramp.color_ramp.elements[0].color = (max(0.1, roughness - 0.18),) * 3 + (1.0,)
            ramp.color_ramp.elements[1].color = (min(0.98, roughness + 0.18),) * 3 + (1.0,)
            bump = nt.nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = noise_bump
            bump.inputs["Distance"].default_value = 0.08
            nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
            nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
            nt.links.new(ramp.outputs["Color"], bsdf.inputs["Roughness"])
            nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
            nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_volume_smoke_mat(name, hex_rgb="#cbd5e1", density=0.45, emission=0.0):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    rgba = hex_to_rgba(hex_rgb, 1.0)
    vol.inputs["Color"].default_value = rgba
    vol.inputs["Density"].default_value = density
    if "Anisotropy" in vol.inputs:
        vol.inputs["Anisotropy"].default_value = 0.52
    if emission > 0.0 and "Emission Strength" in vol.inputs:
        vol.inputs["Emission Strength"].default_value = emission
        vol.inputs["Emission Color"].default_value = rgba
    nt.links.new(vol.outputs["Volume"], out.inputs["Volume"])
    return mat


def make_ground_image_mat(img_path):
    mat = bpy.data.materials.get("Mat_SpaceCity_AerialGround")
    if mat:
        return mat
    if not img_path or not os.path.isfile(img_path):
        return make_mat("Mat_SpaceCity_AerialGround", "#111923", roughness=0.86, metallic=0.08, noise_bump=0.18)

    mat = bpy.data.materials.new(name="Mat_SpaceCity_AerialGround")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(img_path, check_existing=True)
    tex.extension = "CLIP"

    # Darken/grade slightly for realistic PBR contrast under sun + Nishita sky
    bc = nt.nodes.new("ShaderNodeBrightContrast")
    bc.inputs["Bright"].default_value = -0.05
    bc.inputs["Contrast"].default_value = 0.14

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.16
    bump.inputs["Distance"].default_value = 0.12

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.45, 0.45, 0.45, 1.0)
    ramp.color_ramp.elements[1].color = (0.92, 0.92, 0.92, 1.0)

    nt.links.new(tex.outputs["Color"], bc.inputs["Color"])
    nt.links.new(bc.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Color"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(tex.outputs["Color"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    set_bsdf_input(bsdf, ["Metallic"], 0.06)
    return mat


def link_exclusively(obj, target_col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    target_col.objects.link(obj)


def add_box(name, loc, scale, mat, col, rot=(0.0, 0.0, 0.0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    # Bake dimensions directly into mesh vertices so object.scale remains (1, 1, 1) — child joints never distort!
    sx, sy, sz = float(scale[0]), float(scale[1]), float(scale[2])
    for v in o.data.vertices:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    o.data.update()
    if mat:
        o.data.materials.append(mat)
    if parent:
        o.parent = parent
    link_exclusively(o, col)
    return o


def add_cyl(name, loc, radius, depth, mat, col, rot=(0.0, 0.0, 0.0), vertices=16, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    if mat:
        o.data.materials.append(mat)
    if parent:
        o.parent = parent
    link_exclusively(o, col)
    return o


def add_cone(name, loc, r1, r2, depth, mat, col, rot=(0.0, 0.0, 0.0), vertices=14, parent=None):
    bpy.ops.mesh.primitive_cone_add(vertices=vertices, radius1=r1, radius2=r2, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    if mat:
        o.data.materials.append(mat)
    if parent:
        o.parent = parent
    link_exclusively(o, col)
    return o


def add_sphere(name, loc, radius, mat, col, segments=16, ring_count=10, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=ring_count, radius=radius, location=loc)
    o = bpy.context.active_object
    o.name = name
    if mat:
        o.data.materials.append(mat)
    if parent:
        o.parent = parent
    link_exclusively(o, col)
    return o


def configure_render_and_gpu(scene, engine_req, samples, res_str, fps):
    # Resolve render engine dynamically across Blender 4.x (`BLENDER_EEVEE_NEXT`) and 5.x (`BLENDER_EEVEE`)
    req = (engine_req or "CYCLES").upper()
    candidates = (
        ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"]
        if req in ("EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE")
        else [req, "CYCLES", "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"]
    )
    for cand in candidates:
        try:
            scene.render.engine = cand
            if scene.render.engine == cand:
                break
        except Exception:
            continue

    print(f"[DeltaSim Blender v3.0] Selected Render Engine: {scene.render.engine}")

    if "x" in res_str.lower():
        rw, rh = [int(x) for x in res_str.lower().split("x", 1)]
    else:
        rw, rh = 1920, 1080
    scene.render.resolution_x = rw
    scene.render.resolution_y = rh
    scene.render.resolution_percentage = 100
    scene.render.fps = int(fps)
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = 0.45

    if scene.render.engine == "CYCLES":
        scene.cycles.samples = int(samples)
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.025
        has_oidn = bool(getattr(getattr(bpy.app, "build_options", None), "openimagedenoise", False))
        scene.cycles.use_denoising = has_oidn
        scene.cycles.max_bounces = 6
        scene.cycles.volume_bounces = 1
        # Auto-enable NVIDIA OptiX / CUDA / HIP / Metal GPU!
        try:
            prefs = bpy.context.preferences
            cprefs = prefs.addons["cycles"].preferences
            chosen_backend = None
            for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
                try:
                    cprefs.compute_device_type = backend
                    if hasattr(cprefs, "refresh_devices"):
                        cprefs.refresh_devices()
                    elif hasattr(cprefs, "get_devices"):
                        cprefs.get_devices()
                    gpu_devs = [d for d in cprefs.devices if d.type != "CPU"]
                    if gpu_devs:
                        for d in cprefs.devices:
                            d.use = (d.type != "CPU")
                        chosen_backend = backend
                        print(f"[DeltaSim Blender v3.0] GPU Enabled via {backend}: {[d.name for d in gpu_devs]}")
                        break
                except Exception:
                    continue
            if chosen_backend:
                scene.cycles.device = "GPU"
                for d in cprefs.devices:
                    if d.type != "CPU" and hasattr(scene.cycles, "denoiser"):
                        try:
                            if chosen_backend == "OPTIX":
                                scene.cycles.use_denoising = True
                                scene.cycles.denoiser = "OPTIX"
                        except Exception:
                            pass
            else:
                print("[DeltaSim Blender v3.0] No dedicated GPU backend detected; using CPU.")
        except Exception as exc:
            print(f"[DeltaSim Blender v3.0] GPU auto-config warning: {exc}")
    else:
        if hasattr(scene, "eevee"):
            for attr in ("taa_render_samples", "samples"):
                if hasattr(scene.eevee, attr):
                    try:
                        setattr(scene.eevee, attr, int(samples))
                    except Exception:
                        pass
            if hasattr(scene.eevee, "use_raytracing"):
                try:
                    scene.eevee.use_raytracing = True
                except Exception:
                    pass


def configure_world_lighting_and_post(scene, stage_col):
    # Remove default Cube / Light if starting from factory startup scene
    for default_name in ("Cube", "Light"):
        o = bpy.data.objects.get(default_name)
        if o and o.type in ("MESH", "LIGHT") and (o.data.users if o.data else 0) <= 1:
            bpy.data.objects.remove(o, do_unlink=True)

    # 1. Nishita Physical Sky World
    world = scene.world or bpy.data.worlds.new("SpaceCity_World")
    scene.world = world
    world.use_nodes = True
    wnt = world.node_tree
    wnt.nodes.clear()
    w_out = wnt.nodes.new("ShaderNodeOutputWorld")
    w_bg = wnt.nodes.new("ShaderNodeBackground")
    w_bg.inputs["Strength"].default_value = 0.16
    try:
        w_sky = wnt.nodes.new("ShaderNodeTexSky")
        sky_enums = [it.identifier for it in w_sky.bl_rna.properties["sky_type"].enum_items]
        for cand in ("NISHITA", "MULTIPLE_SCATTERING", "HOSEK_WILKIE", "PREETHAM"):
            if cand in sky_enums:
                w_sky.sky_type = cand
                break
        if hasattr(w_sky, "sun_disc"):
            w_sky.sun_disc = False
        for attr, val in [("sun_elevation", math.radians(19.0)), ("sun_rotation", math.radians(62.0)), ("air_density", 1.35), ("dust_density", 1.2), ("ozone_density", 1.8)]:
            if hasattr(w_sky, attr):
                setattr(w_sky, attr, val)
        wnt.links.new(w_sky.outputs["Color"], w_bg.inputs["Color"])
    except Exception:
        w_bg.inputs["Color"].default_value = (0.12, 0.18, 0.28, 1.0)
    wnt.links.new(w_bg.outputs["Background"], w_out.inputs["Surface"])

    # 2. Golden-Dusk Tactical Sun + Cool Rim Sun
    if not bpy.data.objects.get("SpaceCity_KeySun"):
        sun_data = bpy.data.lights.new(name="SpaceCity_KeySunData", type="SUN")
        sun_data.energy = 2.6
        sun_data.color = (1.0, 0.88, 0.74)
        if hasattr(sun_data, "angle"):
            sun_data.angle = math.radians(1.6)
        sun_obj = bpy.data.objects.new("SpaceCity_KeySun", sun_data)
        sun_obj.rotation_euler = (math.radians(68.0), math.radians(12.0), math.radians(52.0))
        stage_col.objects.link(sun_obj)

        rim_data = bpy.data.lights.new(name="SpaceCity_FillSunData", type="SUN")
        rim_data.energy = 0.9
        rim_data.color = (0.58, 0.78, 1.0)
        rim_obj = bpy.data.objects.new("SpaceCity_FillSun", rim_data)
        rim_obj.rotation_euler = (math.radians(52.0), 0.0, math.radians(-128.0))
        stage_col.objects.link(rim_obj)

    # 3. Bounded Coastal Atmospheric Fog Domain (gives coastal haze & light shafts without blackening sky!)
    if not bpy.data.objects.get("SpaceCity_CoastalFogDomain"):
        fog_mat = make_volume_smoke_mat("Mat_CoastalHazeVolume", "#94a3b8", density=0.00075, emission=0.0)
        fog_box = add_box("SpaceCity_CoastalFogDomain", (0.0, 0.0, 26.0), (740.0, 960.0, 62.0), fog_mat, stage_col)
        fog_box.display_type = "WIRE"
        for vis_attr in ("visible_shadow", "visible_diffuse", "visible_glossy"):
            if hasattr(fog_box, vis_attr):
                try:
                    setattr(fog_box, vis_attr, False)
                except Exception:
                    pass
        if hasattr(fog_box, "cycles_visibility") and hasattr(fog_box.cycles_visibility, "shadow"):
            try:
                fog_box.cycles_visibility.shadow = False
            except Exception:
                pass

    # 4. AgX Cinematic Color Management
    try:
        vt_items = [it.identifier for it in scene.view_settings.bl_rna.properties["view_transform"].enum_items]
        if "AgX" in vt_items:
            scene.view_settings.view_transform = "AgX"
            look_items = [it.identifier for it in scene.view_settings.bl_rna.properties["look"].enum_items]
            for lk in ("AgX - Medium High Contrast", "Medium High Contrast"):
                if lk in look_items:
                    scene.view_settings.look = lk
                    break
        elif "Filmic" in vt_items:
            scene.view_settings.view_transform = "Filmic"
        scene.view_settings.exposure = -0.25
    except Exception as exc:
        print(f"[DeltaSim Blender v3.0] Color management note: {exc}")

    # 5. Version-Safe Compositor Fog-Glow Glare (supports Blender 4.x `scene.node_tree` & Blender 5.x `compositing_node_group`)
    try:
        nt = None
        if hasattr(scene, "use_nodes"):
            scene.use_nodes = True
            nt = getattr(scene, "node_tree", None)
        if nt is None and hasattr(scene, "compositing_node_group"):
            if scene.compositing_node_group is None:
                scene.compositing_node_group = bpy.data.node_groups.new("SpaceCity_Comp", "CompositorNodeTree")
            nt = scene.compositing_node_group
        if nt is not None:
            rl = next((n for n in nt.nodes if n.bl_idname == "CompositorNodeRLayers"), None)
            comp = next((n for n in nt.nodes if n.bl_idname in ("CompositorNodeComposite", "NodeGroupOutput")), None)
            if rl and comp and not any(n.bl_idname == "CompositorNodeGlare" for n in nt.nodes):
                glare = nt.nodes.new("CompositorNodeGlare")
                if hasattr(glare, "glare_type"):
                    glare.glare_type = "FOG_GLOW"
                if hasattr(glare, "threshold"):
                    glare.threshold = 1.1
                elif "Threshold" in glare.inputs:
                    glare.inputs["Threshold"].default_value = 1.1
                out_sock = rl.outputs.get("Image") or rl.outputs[0]
                in_sock = comp.inputs.get("Image") or comp.inputs[0]
                nt.links.new(out_sock, glare.inputs[0])
                nt.links.new(glare.outputs[0], in_sock)
    except Exception as exc:
        print(f"[DeltaSim Blender v3.0] Compositor glare skipped cleanly on this Blender build: {exc}")



REAL_ELEV_CACHE = {"loaded": False, "data": None, "active": False}


def load_real_elevation_data(root_dir):
    if REAL_ELEV_CACHE["loaded"]:
        return REAL_ELEV_CACHE["data"]
    REAL_ELEV_CACHE["loaded"] = True
    p = os.path.join(root_dir, "data", "space_city_real_elevation.json")
    if os.path.isfile(p):
        try:
            REAL_ELEV_CACHE["data"] = json.load(open(p, encoding="utf-8"))
        except Exception as exc:
            print(f"[DeltaSim v3.4] Warning: failed to parse {p}: {exc}")
    return REAL_ELEV_CACHE["data"]


def sample_real_ground_z(px, py):
    ed = REAL_ELEV_CACHE.get("data")
    if not ed or not REAL_ELEV_CACHE.get("active"):
        return 0.0
    gw, gh = int(ed.get("grid_w", 140)), int(ed.get("grid_h", 185))
    cell = float(ed.get("grid_cell_px", 10.0))
    grid = ed.get("ground_z_decimeters")
    if not grid:
        return 0.0
    fx = max(0.0, min(gw - 1.001, float(px) / cell - 0.5))
    fy = max(0.0, min(gh - 1.001, float(py) / cell - 0.5))
    x0, y0 = int(fx), int(fy)
    tx, ty = fx - x0, fy - y0
    x1, y1 = min(gw - 1, x0 + 1), min(gh - 1, y0 + 1)
    z00 = grid[y0][x0] * 0.1
    z10 = grid[y0][x1] * 0.1
    z01 = grid[y1][x0] * 0.1
    z11 = grid[y1][x1] * 0.1
    return (z00 * (1 - tx) + z10 * tx) * (1 - ty) + (z01 * (1 - tx) + z11 * tx) * ty


def resolve_sim_z_on_map(px, py, sim_z, already_grounded=False):
    if not REAL_ELEV_CACHE.get("active"):
        return max(0.0, float(sim_z)) if already_grounded else float(sim_z)
    sz = float(sim_z)
    if sz < -20.0:
        return sz
    want_z = sz
    if not already_grounded:
        base_z = sample_real_ground_z(px, py)
        if float(py) > 1085.0 and float(px) < 710.0:
            want_z = base_z + max(0.0, sz - 1.4) * 0.78
        else:
            blend = max(0.0, min(1.0, 1.0 - sz / 9.5))
            want_z = base_z * blend + sz

    # Live downward Blender raycast against mounted map geometry (works for BOTH Proxy GLB and High-Res `.blend`!)
    try:
        scene = bpy.context.scene
        deps = bpy.context.evaluated_depsgraph_get()
        wx, wy, _ = map_xy_to_blender(px, py, 0.0)
        is_rocket = (420 <= float(px) <= 630 and 1250 <= float(py) <= 1490)
        is_ceo = (615 <= float(px) <= 760 and 695 <= float(py) <= 845)
        max_wz = 15.4 if is_rocket else (13.5 if is_ceo else 9.4)
        cands = []
        cur_z = max_wz + 0.5
        for _ in range(7):
            hit, loc, norm, _, hobj, _ = scene.ray_cast(deps, (wx, wy, cur_z), (0.0, 0.0, -1.0), distance=cur_z + 10.0)
            if not hit:
                break
            is_map = hobj and ("RoofsCutaway" not in hobj.name) and (
                hobj.get("is_map_geometry") or (hobj.parent and hobj.parent.get("is_map_geometry"))
            )
            if is_map and abs(norm.z) >= 0.54 and -4.5 <= loc.z <= max_wz:
                cands.append(float(loc.z))
            cur_z = loc.z - 0.28
            if cur_z < -5.0:
                break
        if cands:
            return min(cands, key=lambda fz: abs(fz - want_z))
    except Exception:
        pass
    return want_z


MAP_KEYWORDS_BL = ("space_city", "spacecity", "map", "航天", "基地", "熟图", "场景", "hangtian", "umap")


def discover_map_assets(models_dir):
    exts = (".blend", ".glb", ".gltf", ".fbx", ".obj")
    proxy_p = os.path.join(models_dir, "space_city_real_proxy.glb")
    if not os.path.isfile(proxy_p):
        proxy_p = None

    map_sub = os.path.join(models_dir, "map")
    if os.path.isdir(map_sub):
        for fn in sorted(os.listdir(map_sub)):
            low = fn.lower()
            if os.path.splitext(low)[1] in exts and "real_proxy" not in low:
                return os.path.join(map_sub, fn), proxy_p

    if os.path.isdir(models_dir):
        for fn in sorted(os.listdir(models_dir)):
            full = os.path.join(models_dir, fn)
            if not os.path.isfile(full):
                continue
            low = fn.lower()
            if "real_proxy" in low:
                continue
            if os.path.splitext(low)[1] in exts and any(k in low for k in MAP_KEYWORDS_BL):
                if not any(sk in low for kws in SKIN_KEYWORDS_BL.values() for sk in kws):
                    return full, proxy_p
    return None, proxy_p


def import_and_align_highres_map(map_path, models_dir, stage_col, cli_args=None):
    import numpy as np

    ext = os.path.splitext(map_path)[1].lower()
    before = set(bpy.data.objects)
    if ext == ".blend":
        with bpy.data.libraries.load(map_path, link=False) as (d_from, d_to):
            d_to.objects = [name for name in d_from.objects if not name.startswith("Cam_")]
        for o in d_to.objects:
            if o is not None and o.type not in ("CAMERA",):
                stage_col.objects.link(o)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=map_path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=map_path)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=map_path)
        else:
            bpy.ops.import_scene.obj(filepath=map_path)

    new_objs = [o for o in (set(bpy.data.objects) - before) if o.type != "CAMERA"]
    map_root = bpy.data.objects.new("HighRes_SpaceCity_Root", None)
    map_root["is_map_geometry"] = True
    stage_col.objects.link(map_root)
    for o in new_objs:
        link_exclusively(o, stage_col)
        o["is_map_geometry"] = True
        if o.parent is None:
            o.parent = map_root

    bpy.context.view_layer.update()
    cal_path = os.path.join(models_dir, "map_calibration.json")
    cal = None
    if os.path.isfile(cal_path):
        try:
            cal = json.load(open(cal_path, encoding="utf-8"))
            if cal.get("source_file") != os.path.basename(map_path):
                cal = None
        except Exception:
            cal = None

    has_cli_override = cli_args and (
        getattr(cli_args, "map_scale", 0.0) > 0.0
        or getattr(cli_args, "map_offset", "") != ""
        or getattr(cli_args, "map_rot_z", 0.0) != 0.0
        or getattr(cli_args, "map_flip_y", False)
    )

    if cal and not has_cli_override:
        sx, sy, sz = cal.get("scale", [1.0, 1.0, 1.0])
        ox, oy, oz = cal.get("offset", [0.0, 0.0, 0.0])
        rz = math.radians(float(cal.get("rot_z_deg", 0.0)))
        map_root.scale = (sx, sy, sz)
        map_root.rotation_euler = (0.0, 0.0, rz)
        map_root.location = (ox, oy, oz)
        print(f"[DeltaSim v3.4] Applied saved map_calibration.json for {os.path.basename(map_path)}: scale={map_root.scale[:]}, offset={map_root.location[:]}")
        return map_root

    pts = []
    meshes = [o for o in new_objs if o.type == "MESH" and len(o.data.vertices) > 0]
    per_m = max(4, 60000 // max(1, len(meshes)))
    for m in meshes:
        nv = len(m.data.vertices)
        step = max(1, nv // per_m)
        mw = m.matrix_world
        for vi in range(0, nv, step):
            wc = mw @ m.data.vertices[vi].co
            if abs(wc.x) < 1e7 and abs(wc.y) < 1e7 and abs(wc.z) < 1e7:
                pts.append((wc.x, wc.y, wc.z))

    sx = sy = sz = 1.0
    ox = oy = oz = 0.0
    rz_deg = 0.0
    mode_detected = "identity"

    if len(pts) >= 50:
        P = np.array(pts, dtype=np.float64)
        xp5, xp95 = np.percentile(P[:, 0], [5, 95])
        yp5, yp95 = np.percentile(P[:, 1], [5, 95])
        zp15 = float(np.percentile(P[:, 2], 15))
        x_span = max(1e-3, float(xp95 - xp5))
        y_span = max(1e-3, float(yp95 - yp5))

        if x_span > 12000.0:
            mode_detected = "ue_centimeters"
            s = 1.81 / 220.0
            sx, sy, sz = s, -s, s
            ox, oy, oz = -8.6364, 44.0909, 27.6848
        elif 260.0 <= x_span <= 520.0 and -45.0 <= zp15 <= -22.0:
            mode_detected = "ue_meters"
            s = 1.81 / 2.2
            sx, sy, sz = s, s, s
            ox, oy, oz = -8.6364, 44.0909, 27.6848
        else:
            mode_detected = "community_blend_envelope_fit"
            target_x_p5, target_x_p95 = -156.8, 169.8
            target_y_p5, target_y_p95 = -147.2, 232.1
            s = 0.5 * ((target_x_p95 - target_x_p5) / x_span + (target_y_p95 - target_y_p5) / y_span)
            sx = sy = sz = float(s)
            ox = float(0.5 * (target_x_p5 + target_x_p95) - 0.5 * (xp5 + xp95) * s)
            oy = float(0.5 * (target_y_p5 + target_y_p95) - 0.5 * (yp5 + yp95) * s)
            oz = float(-zp15 * s)

    if has_cli_override:
        if getattr(cli_args, "map_scale", 0.0) > 0.0:
            ms = float(cli_args.map_scale)
            sx = ms
            sy = -ms if getattr(cli_args, "map_flip_y", False) else ms
            sz = ms
        elif getattr(cli_args, "map_flip_y", False):
            sy = -abs(sy)
        if getattr(cli_args, "map_rot_z", 0.0) != 0.0:
            rz_deg = float(cli_args.map_rot_z)
        if getattr(cli_args, "map_offset", ""):
            parts = [float(x.strip()) for x in cli_args.map_offset.split(",")]
            if len(parts) == 3:
                ox, oy, oz = parts
        mode_detected += "+cli_override"

    map_root.scale = (sx, sy, sz)
    map_root.rotation_euler = (0.0, 0.0, math.radians(rz_deg))
    map_root.location = (ox, oy, oz)

    saved_cal = {
        "source_file": os.path.basename(map_path),
        "detected_mode": mode_detected,
        "scale": [round(sx, 7), round(sy, 7), round(sz, 7)],
        "offset": [round(ox, 4), round(oy, 4), round(oz, 4)],
        "rot_z_deg": round(rz_deg, 3),
        "note": "Edit offset [x, y, z] (meters) or rot_z_deg here to fine-tune alignment without re-exporting EDL.",
    }
    try:
        os.makedirs(models_dir, exist_ok=True)
        with open(cal_path, "w", encoding="utf-8") as f:
            json.dump(saved_cal, f, indent=2, ensure_ascii=False)
    except Exception:
        pass
    print(f"[DeltaSim v3.4] Auto-aligned High-Res Map ({mode_detected}): scale={saved_cal['scale']}, offset={saved_cal['offset']} -> {cal_path}")
    return map_root


def ensure_map_and_platforms(map_data, models_dir, base_map_img, cli_args=None):
    existing_col = bpy.data.collections.get("SpaceCity_Stage")
    if existing_col:
        return existing_col, bpy.data.objects.get("Ascension_RocketRoot")

    col = bpy.data.collections.new("SpaceCity_Stage")
    bpy.context.scene.collection.children.link(col)

    configure_world_lighting_and_post(bpy.context.scene, col)

    px_per_m = float(map_data.get("px_per_meter", 2.2))
    map_w_m = float(map_data.get("size", {}).get("w", 1400)) / px_per_m
    map_h_m = float(map_data.get("size", {}).get("h", 1850)) / px_per_m

    # Coastal Ocean Surround Plane
    mat_ocean = make_mat("Mat_SpaceCity_Ocean", "#061523", roughness=0.16, metallic=0.35, noise_bump=0.22)
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, -6.5))
    ocean = bpy.context.active_object
    ocean.name = "SpaceCity_Ocean"
    ocean.scale = (1800.0, 1800.0, 1.0)
    ocean.data.materials.append(mat_ocean)
    link_exclusively(ocean, col)

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    load_real_elevation_data(root_dir)
    highres_map, proxy_glb = discover_map_assets(models_dir)
    use_proxy_only = False

    if highres_map and os.path.isfile(highres_map):
        print(f"[DeltaSim Blender v3.4] Stage-2 High-Res Textured Map detected: {highres_map}")
        REAL_ELEV_CACHE["active"] = True
        import_and_align_highres_map(highres_map, models_dir, col, cli_args=cli_args)
    elif proxy_glb and os.path.isfile(proxy_glb):
        print(f"[DeltaSim Blender v3.4] Stage-1 Real 1:1 Architectural Proxy loaded: {proxy_glb}")
        REAL_ELEV_CACHE["active"] = True
        use_proxy_only = True
        before_p = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=proxy_glb)
        proxy_objs = list(set(bpy.data.objects) - before_p)
        proxy_root = bpy.data.objects.new("RealProxy_SpaceCity_Root", None)
        proxy_root["is_map_geometry"] = True
        col.objects.link(proxy_root)
        for po in proxy_objs:
            link_exclusively(po, col)
            po["is_map_geometry"] = True
            if po.parent is None:
                po.parent = proxy_root

    if not (highres_map and os.path.isfile(highres_map)):
        # 1:1 Aerial-Textured Space City Terrain Ground (3D Deformed Relief so -1.9m coastal roads are never buried!)
        mat_ground = make_ground_image_mat(base_map_img)
        ed_relief = REAL_ELEV_CACHE.get("data") if REAL_ELEV_CACHE.get("active") else None
        tp_dm = ed_relief.get("terrain_plane_decimeters") if ed_relief else None
        if tp_dm:
            gw_r, gh_r = len(tp_dm[0]), len(tp_dm)
            g_verts, g_uvs, g_faces = [], [], []
            for r_i in range(gh_r):
                v_frac = r_i / float(gh_r - 1)
                py_r = v_frac * 1850.0
                wy_r = -(py_r - 925.0) / px_per_m
                for c_i in range(gw_r):
                    u_frac = c_i / float(gw_r - 1)
                    px_r = u_frac * 1400.0
                    wx_r = (px_r - 700.0) / px_per_m
                    wz_r = float(tp_dm[r_i][c_i]) * 0.1
                    g_verts.append((wx_r, wy_r, wz_r))
                    g_uvs.append((u_frac, 1.0 - v_frac))
            for r_i in range(gh_r - 1):
                for c_i in range(gw_r - 1):
                    i0 = r_i * gw_r + c_i
                    g_faces.append((i0, i0 + 1, i0 + gw_r + 1, i0 + gw_r))
            g_mesh = bpy.data.meshes.new("SpaceCity_AerialGround_Mesh")
            g_mesh.from_pydata(g_verts, [], g_faces)
            uv_lay = g_mesh.uv_layers.new(name="UVMap")
            for poly in g_mesh.polygons:
                for li, vi in zip(poly.loop_indices, poly.vertices):
                    uv_lay.data[li].uv = g_uvs[vi]
            g_mesh.update()
            grd = bpy.data.objects.new("SpaceCity_AerialGround", g_mesh)
            grd.data.materials.append(mat_ground)
            col.objects.link(grd)
        else:
            bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 0.0, 0.0))
            grd = bpy.context.active_object
            grd.name = "SpaceCity_AerialGround"
            for v in grd.data.vertices:
                v.co.x *= map_w_m
                v.co.y *= map_h_m
            grd.data.update()
            grd.data.materials.append(mat_ground)
            link_exclusively(grd, col)

        mat_bldg = make_mat("Mat_SpaceCity_Concrete", "#263241", roughness=0.74, metallic=0.12, noise_bump=0.28)
        mat_core = make_mat("Mat_SpaceCity_CoreTower", "#2d3f58", roughness=0.52, metallic=0.32, noise_bump=0.18)
        mat_glass = make_mat("Mat_SpaceCity_WindowBand", "#0c192c", roughness=0.14, metallic=0.65, emission=0.25)
        mat_steel = make_mat("Mat_SpaceCity_Steel", "#475569", roughness=0.38, metallic=0.72, noise_bump=0.10)
        mat_asphalt = make_mat("Mat_SpaceCity_BridgeDeck", "#1e242b", roughness=0.84, metallic=0.06, noise_bump=0.25)
        mat_cont_orange = make_mat("Mat_Container_Orange", "#b45309", roughness=0.55, metallic=0.42, noise_bump=0.20)
        mat_cont_blue = make_mat("Mat_Container_Blue", "#1d4ed8", roughness=0.55, metallic=0.42, noise_bump=0.20)
        mat_jam = make_mat("Mat_Haavk_Jammer", "#a855f7", roughness=0.3, metallic=0.5, emission=3.5)

        mat_trim2f = make_mat("Mat_2F_CyanTrim", "#38bdf8", roughness=0.2, emission=3.5)

        def add_staircase_bl(name_prefix, x1, y1, z1, x2, y2, z2, width=2.4):
            dx, dy, dz = x2 - x1, y2 - y1, z2 - z1
            hlen = max(0.5, math.hypot(dx, dy))
            steps = max(6, min(18, int(round(abs(dz) / 0.35))))
            ang = math.atan2(dy, dx)
            for s_i in range(steps):
                frac = (s_i + 0.5) / steps
                sx = x1 + dx * frac
                sy = y1 + dy * frac
                sz = z1 + dz * frac
                add_box(f"{name_prefix}_St_{s_i}", (sx, sy, sz), (hlen / steps * 1.08, width, abs(dz) / steps * 0.9), mat_steel, col, rot=(0, 0, ang))

        # 12 Open-Cutaway Multi-Story Buildings (skipped automatically when real 1:1 Space City proxy is mounted!)
        for idx, pts in ([] if use_proxy_only else list(enumerate(map_data.get("buildings", [])))):
            if len(pts) < 3:
                continue
            verts_b = [map_xy_to_blender(p[0], p[1], 0.0, px_per_m) for p in pts]
            cx = sum(v[0] for v in verts_b) / len(verts_b)
            cy = sum(v[1] for v in verts_b) / len(verts_b)
            bw = max(8.0, max(v[0] for v in verts_b) - min(v[0] for v in verts_b))
            bh = max(8.0, max(v[1] for v in verts_b) - min(v[1] for v in verts_b))
            h2f = 6.0 if idx == 0 else 4.5
            roof_h = 16.0 if idx == 8 else (11.2 if idx == 0 else 9.2)

            # 1F slab + corner/mid structural columns + waist-high cover walls
            add_box(f"Bldg1F_Pad_{idx:02d}", (cx, cy, 0.1), (bw, bh, 0.2), mat_bldg, col)
            for ox, oy in [(-0.47, -0.47), (0, -0.47), (0.47, -0.47), (-0.47, 0.47), (0, 0.47), (0.47, 0.47), (-0.47, 0), (0.47, 0)]:
                add_box(f"BldgCol_{idx:02d}_{ox}_{oy}", (cx + bw * ox, cy + bh * oy, roof_h * 0.5), (0.65, 0.65, roof_h), mat_steel, col)
            for wx_o, wy_o, sw, sh in [(-0.32, -0.48, bw * 0.32, 0.35), (0.32, -0.48, bw * 0.32, 0.35), (-0.32, 0.48, bw * 0.32, 0.35), (0.32, 0.48, bw * 0.32, 0.35)]:
                add_box(f"BldgLowWall_{idx:02d}_{wx_o}_{wy_o}", (cx + bw * wx_o, cy + bh * wy_o, 0.75), (sw, sh, 1.35), mat_core, col)

            # 2F Cutaway Mezzanine Deck + Cyan Rim + 1F->2F Stepped Staircase
            cy2 = cy + bh * 0.08
            add_box(f"Bldg2F_Deck_{idx:02d}", (cx, cy2, h2f - 0.22), (bw * 0.86, bh * 0.72, 0.44), mat_core, col)
            add_box(f"Bldg2F_Rim_{idx:02d}", (cx, cy2 - bh * 0.36, h2f), (bw * 0.86, 0.14, 0.16), mat_trim2f, col)
            add_box(f"Bldg2F_Rail_{idx:02d}", (cx, cy2 - bh * 0.36, h2f + 0.55), (bw * 0.86, 0.10, 1.05), mat_glass, col)
            add_staircase_bl(f"BldgStair_{idx:02d}", cx + bw * 0.32, cy - bh * 0.42, 0.15, cx + bw * 0.32, cy2 - bh * 0.32, h2f, 2.3)

        lms = map_data.get("landmarks", {})

        # CEO 4F Elevated Skybridges (+12.0m connecting CEO Tower to Centrifuge, Blue, Buoyancy, Black)
        if (not use_proxy_only) and "poi_ceo" in lms:
            cx, cy, _ = map_xy_to_blender(lms["poi_ceo"]["x"], lms["poi_ceo"]["y"], 0.0, px_per_m)
            add_box("CEO_4F_Deck", (cx, cy, 11.8), (16.5, 16.5, 0.55), mat_steel, col)
            for nb_key in ("poi_centrifuge", "poi_blue", "poi_buoyancy", "poi_black"):
                if nb_key in lms:
                    nx, ny, _ = map_xy_to_blender(lms[nb_key]["x"], lms[nb_key]["y"], 0.0, px_per_m)
                    mx, my = (cx + nx) * 0.5, (cy + ny) * 0.5
                    dist = math.hypot(nx - cx, ny - cy)
                    ang = math.atan2(ny - cy, nx - cx)
                    add_box(f"Skybridge_{nb_key}", (mx, my, 11.7), (dist * 0.72, 3.6, 0.45), mat_steel, col, rot=(0, 0, ang))
                    add_box(f"SkybridgeRailL_{nb_key}", (mx - math.sin(ang) * 1.7, my + math.cos(ang) * 1.7, 12.45), (dist * 0.72, 0.15, 1.1), mat_glass, col, rot=(0, 0, ang))
                    add_box(f"SkybridgeRailR_{nb_key}", (mx + math.sin(ang) * 1.7, my - math.cos(ang) * 1.7, 12.45), (dist * 0.72, 0.15, 1.1), mat_glass, col, rot=(0, 0, ang))

        # Central Control 2F Overhanging Terrace (+6.0m) & Central Suspension Bridge
        if (not use_proxy_only) and "poi_ctrl_in" in lms:
            tx, ty, _ = map_xy_to_blender(lms["poi_ctrl_in"]["x"], lms["poi_ctrl_in"]["y"], 0.0, px_per_m)
            add_box("Ctrl_2F_Terrace", (tx, ty, 5.85), (22.0, 11.5, 0.45), mat_steel, col)
            add_box("Ctrl_2F_Parapet", (tx, ty - 5.5, 6.6), (22.0, 0.28, 1.1), mat_bldg, col)
            for px_off in (-8.5, 0.0, 8.5):
                add_cyl(f"Ctrl_2F_Pillar_{px_off}", (tx + px_off, ty - 4.8, 2.9), 0.35, 5.8, mat_steel, col)

        # Sea-Crossing Launch Bridge (Deck + Sea Piers + Guardrails + Overhead Trusses + +4.5m Ambush Containers)
        if (not use_proxy_only) and "ascension_take" in lms and "ascension_terminal" in lms:
            b1x, b1y, _ = map_xy_to_blender(608.0, 1106.0, 0.0, px_per_m)
            b2x, b2y, _ = map_xy_to_blender(548.0, 1304.0, 0.0, px_per_m)
            bmx, bmy = (b1x + b2x) * 0.5, (b1y + b2y) * 0.5
            blen = math.hypot(b2x - b1x, b2y - b1y)
            bang = math.atan2(b2y - b1y, b2x - b1x)
            add_box("LaunchBridge_Deck", (bmx, bmy, 1.15), (blen, 15.5, 0.65), mat_asphalt, col, rot=(0, 0, bang))
            for side in (-1, 1):
                rx = bmx - math.sin(bang) * 7.4 * side
                ry = bmy + math.cos(bang) * 7.4 * side
                add_box(f"LaunchBridge_Guard_{side}", (rx, ry, 2.05), (blen, 0.32, 1.2), mat_steel, col, rot=(0, 0, bang))
            for frac in (-0.35, -0.12, 0.12, 0.35):
                px_i = bmx + math.cos(bang) * blen * frac
                py_i = bmy + math.sin(bang) * blen * frac
                add_cyl(f"LaunchBridge_Pier_{frac}", (px_i, py_i, -0.4), 1.4, 3.2, mat_bldg, col)
                add_box(f"LaunchBridge_Portal_{frac}", (px_i, py_i, 7.2), (0.6, 15.6, 0.6), mat_steel, col, rot=(0, 0, bang))

        if not use_proxy_only:
            nbcx, nbcy, _ = map_xy_to_blender(658.0, 1162.0, 0.0, px_per_m)
            add_box("BridgeHead_ContainerA", (nbcx, nbcy, 2.25), (2.8, 6.4, 2.2), mat_cont_orange, col, rot=(0, 0, -1.18))
            add_box("BridgeHead_ContainerTop", (nbcx, nbcy, 3.85), (2.8, 6.4, 1.3), mat_cont_blue, col, rot=(0, 0, -1.18))

        if (not use_proxy_only) and "bridge_camp" in lms:
            ccx, ccy, _ = map_xy_to_blender(lms["bridge_camp"]["x"], lms["bridge_camp"]["y"], 0.0, px_per_m)
            add_box("Bridge_Container_LowerA", (ccx, ccy, 2.65), (2.6, 6.2, 2.3), mat_cont_orange, col, rot=(0, 0, -1.18))
            add_box("Bridge_Container_LowerB", (ccx + 2.8, ccy - 1.2, 2.65), (2.6, 6.2, 2.3), mat_cont_blue, col, rot=(0, 0, -1.15))
            add_box("Bridge_Container_Top45m", (ccx + 0.4, ccy - 0.2, 4.15), (2.6, 6.2, 0.8), mat_cont_orange, col, rot=(0, 0, -1.18))

        # Blue Room & Centrifuge Interior Switch Platforms (+3.5m)
        for sw_key in (() if use_proxy_only else ("poi_blue", "poi_centrifuge")):
            if sw_key in lms:
                sx, sy, _ = map_xy_to_blender(lms[sw_key]["x"], lms[sw_key]["y"], 0.0, px_per_m)
                add_box(f"Platform_{sw_key}", (sx, sy, 3.3), (11.0, 9.0, 0.4), mat_steel, col)

        # Iconic Delta Force: Space City Interior & Courtyard Setpieces!
        mat_yellow_ind = make_mat("Mat_CentrifugeYellow", "#eab308", roughness=0.35, metallic=0.55)
        mat_red_safe = make_mat("Mat_RedSafeBox", "#dc2626", roughness=0.32, metallic=0.65)
        mat_gold_trim = make_mat("Mat_GoldTrim", "#fbbf24", roughness=0.22, metallic=0.85, emission=1.2)
        mat_holo_blue = make_mat("Mat_HoloGlobe", "#38bdf8", roughness=0.1, emission=8.0, alpha=0.55)
        mat_server_led = make_mat("Mat_ServerLED", "#06b6d4", roughness=0.2, emission=6.5)
        mat_pool_water = make_mat("Mat_BuoyancyPool", "#0284c7", roughness=0.12, metallic=0.3, emission=1.8)
        mat_green_smoke = make_mat("Mat_ExtractGreen", "#10b981", roughness=0.2, emission=7.5)

        # A) Centrifuge Facility (`poi_centrifuge`): Twin Giant Yellow Industrial Centrifuge Rotors
        if "poi_centrifuge" in lms:
            cfx, cfy, _ = map_xy_to_blender(lms["poi_centrifuge"]["x"], lms["poi_centrifuge"]["y"], 0.0, px_per_m)
            for off_x in (-3.6, 3.6):
                add_cyl(f"Centrifuge_Rotor_{off_x}", (cfx + off_x, cfy, 2.2), 1.65, 3.8, mat_yellow_ind, col, vertices=20)
                add_cyl(f"Centrifuge_Cap_{off_x}", (cfx + off_x, cfy, 4.25), 1.80, 0.35, mat_steel, col, vertices=20)

        # B) Black Room (`poi_black`): 4 Rows of Haavk Supercomputer Server Racks with Glowing Cyan LEDs
        if "poi_black" in lms:
            bkx, bky, _ = map_xy_to_blender(lms["poi_black"]["x"], lms["poi_black"]["y"], 0.0, px_per_m)
            for rx_i in (-3.2, -1.1, 1.1, 3.2):
                add_box(f"BlackRoom_ServerRack_{rx_i}", (bkx + rx_i, bky, 1.35), (0.85, 4.2, 2.4), mat_bldg, col)
                add_box(f"BlackRoom_ServerLED_{rx_i}", (bkx + rx_i, bky, 1.75), (0.90, 3.9, 0.18), mat_server_led, col)

        # C) Buoyancy Lab (`poi_buoyancy`): Deep Circular Glowing Cyan Water Test Tank
        if "poi_buoyancy" in lms:
            byx, byy, _ = map_xy_to_blender(lms["poi_buoyancy"]["x"], lms["poi_buoyancy"]["y"], 0.0, px_per_m)
            add_cyl("Buoyancy_TankRim", (byx, byy, 0.55), 4.4, 1.1, mat_steel, col, vertices=24)
            add_cyl("Buoyancy_WaterCore", (byx, byy, 0.95), 3.9, 0.35, mat_pool_water, col, vertices=24)

        # D) CEO 4F Penthouse (`poi_ceo`): Strategic Holographic Globe Table + Master Red Safe + Gold Haavk Monolith
        if "poi_ceo" in lms:
            cex, cey, _ = map_xy_to_blender(lms["poi_ceo"]["x"], lms["poi_ceo"]["y"], 0.0, px_per_m)
            add_cyl("CEO_HoloTable", (cex, cey, 12.45), 1.8, 0.75, mat_bldg, col, vertices=20)
            add_sphere("CEO_HoloGlobe", (cex, cey, 13.75), 1.15, mat_holo_blue, col)
            add_box("CEO_RedMasterSafe", (cex - 3.6, cey + 3.2, 12.75), (1.2, 1.0, 1.45), mat_red_safe, col)
            add_box("CEO_RedSafeDial", (cex - 3.6, cey + 2.66, 12.85), (0.35, 0.08, 0.35), mat_gold_trim, col)

        # E) Iconic Red Safes & Yellow Weapon Crates in Blue Room, Garden & Central Control 2F + Green Heli Extract Flare
        for safe_k, sz_z in [("poi_blue", 4.5), ("poi_garden", 0.15), ("poi_ctrl_in", 6.1)]:
            if safe_k in lms:
                sx_i, sy_i, _ = map_xy_to_blender(lms[safe_k]["x"], lms[safe_k]["y"], 0.0, px_per_m)
                add_box(f"RedSafe_{safe_k}", (sx_i + 2.4, sy_i - 1.8, sz_z + 0.65), (1.05, 0.95, 1.3), mat_red_safe, col)
                add_box(f"WeaponCrate_{safe_k}", (sx_i - 2.6, sy_i + 1.6, sz_z + 0.38), (1.65, 0.85, 0.65), mat_yellow_ind, col)
        if "extract_heli" in lms:
            hx_i, hy_i, _ = map_xy_to_blender(lms["extract_heli"]["x"], lms["extract_heli"]["y"], 0.0, px_per_m)
            add_cyl("Heli_PadRing", (hx_i, hy_i, 0.08), 5.8, 0.08, mat_green_smoke, col, vertices=28)

        # Haavk Core Signal Jamming Perimeter Beacons
        jz = map_data.get("core_jam_zone")
        if jz:
            jx1, jy1, _ = map_xy_to_blender(jz["x1"], jz["y1"], 0.0, px_per_m)
            jx2, jy2, _ = map_xy_to_blender(jz["x2"], jz["y2"], 0.0, px_per_m)
            for c_idx, (px_c, py_c) in enumerate([(jx1, jy1), (jx2, jy1), (jx2, jy2), (jx1, jy2)]):
                add_cyl(f"Haavk_JamBeacon_{c_idx}", (px_c, py_c, 3.0), 0.35, 6.0, mat_jam, col)

    # Rocket Launch Pad, Lattice Gantry Tower & Animated Ascension Rocket (built even with external map unless already present)
    rocket_root = bpy.data.objects.get("Ascension_RocketRoot")
    lms = map_data.get("landmarks", {})
    if not rocket_root and "extract_rocket" in lms:
        rk_px, rk_py = lms["extract_rocket"]["x"], lms["extract_rocket"]["y"]
        rk_base_z = resolve_sim_z_on_map(rk_px, rk_py, 3.0)
        rx, ry, _ = map_xy_to_blender(rk_px, rk_py, 0.0, px_per_m)
        mat_pad = make_mat("Mat_LaunchPad", "#334155", roughness=0.7, metallic=0.35, noise_bump=0.2)
        mat_gantry = make_mat("Mat_GantryTruss", "#64748b", roughness=0.42, metallic=0.78)
        mat_rocket_white = make_mat("Mat_RocketHull", "#f1f5f9", roughness=0.28, metallic=0.45)
        mat_rocket_red = make_mat("Mat_RocketNose", "#dc2626", roughness=0.34, metallic=0.30)
        mat_plume = make_mat("Mat_RocketPlume", "#f97316", roughness=0.1, emission=24.0)

        if not REAL_ELEV_CACHE.get("active"):
            add_box("Rocket_LaunchPadBase", (rx, ry, 1.5), (22.0, 22.0, 3.0), mat_pad, col)
            gx, gy = rx + 6.2, ry + 2.5
            for dx, dy in [(-1.6, -1.6), (1.6, -1.6), (-1.6, 1.6), (1.6, 1.6)]:
                add_cyl(f"Gantry_Leg_{dx}_{dy}", (gx + dx, gy + dy, 19.0), 0.28, 34.0, mat_gantry, col)
            for lv in range(6, 35, 6):
                add_box(f"Gantry_Deck_{lv}", (gx, gy, float(lv)), (3.8, 3.8, 0.28), mat_gantry, col)
            add_box("Gantry_UmbilicalArm", (rx + 3.1, ry + 1.2, 24.0), (5.6, 0.9, 0.8), mat_gantry, col)

        rocket_root = bpy.data.objects.new("Ascension_RocketRoot", None)
        col.objects.link(rocket_root)
        rocket_root.location = (rx, ry, rk_base_z)

        add_cyl("Rocket_CoreStage", (0, 0, 14.0), 2.3, 28.0, mat_rocket_white, col, vertices=24, parent=rocket_root)
        add_cone("Rocket_NoseFairing", (0, 0, 31.5), 2.3, 0.05, 7.0, mat_rocket_red, col, vertices=24, parent=rocket_root)
        for b_ang in (0, 90, 180, 270):
            rad = math.radians(b_ang)
            bx, by = math.cos(rad) * 2.9, math.sin(rad) * 2.9
            add_cyl(f"Rocket_Booster_{b_ang}", (bx, by, 8.0), 0.85, 15.0, mat_rocket_white, col, vertices=16, parent=rocket_root)
            add_cone(f"Rocket_BoosterCone_{b_ang}", (bx, by, 16.8), 0.85, 0.05, 2.6, mat_rocket_red, col, vertices=16, parent=rocket_root)

        plume = add_cone("Rocket_ExhaustPlume", (0, 0, -5.5), 0.6, 4.2, 11.0, mat_plume, col, vertices=16, parent=rocket_root)
        plume_l_data = bpy.data.lights.new("Rocket_IgnitionLightData", type="POINT")
        plume_l_data.color = (1.0, 0.55, 0.15)
        plume_l_data.energy = 0.0
        plume_light = bpy.data.objects.new("Rocket_IgnitionLight", plume_l_data)
        plume_light.parent = rocket_root
        plume_light.location = (0, 0, -2.5)
        col.objects.link(plume_light)

    return col, rocket_root


def discover_glb_armature_and_actions(imported_objs):
    """Finds Armature and matches skeletal Actions (`idle`, `run`, `fire`, `heal`, `death`)."""
    arm = next((o for o in imported_objs if o.type == "ARMATURE"), None)
    if not arm:
        return None, {}

    action_map = {}
    patterns = {
        "death": ("death", "dead", "die", "down"),
        "fire": ("fire", "shoot", "attack", "aim", "rifle_fire"),
        "heal": ("heal", "med", "stim", "use", "reload"),
        "run": ("run", "sprint", "walk", "jog", "move"),
        "idle": ("idle", "stand", "ready", "rifle_idle"),
    }
    for act in bpy.data.actions:
        low = act.name.lower()
        for state_key, kws in patterns.items():
            if state_key not in action_map and any(kw in low for kw in kws):
                action_map[state_key] = act
    return arm, action_map


def bind_glb_nla_state_machine(rig_info, state_samples):
    """Slices frame-by-frame `(frame, state_name)` into smooth NLA Action strips on the GLB Armature."""
    arm = rig_info.get("armature")
    amap = rig_info.get("actions") or {}
    if not arm or not amap or not state_samples:
        return

    if not arm.animation_data:
        arm.animation_data_create()
    # Clear active action so NLA track drives playback cleanly
    arm.animation_data.action = None
    track = arm.animation_data.nla_tracks.new()
    track.name = f"DeltaSim_AI_StateMachine_{rig_info['id']}"

    # Group contiguous state runs
    segments = []
    cur_state = state_samples[0][1]
    seg_start = state_samples[0][0]
    prev_f = seg_start
    for f, st in state_samples[1:]:
        if st != cur_state or (f - prev_f) > 12:
            segments.append((seg_start, max(seg_start + 1, prev_f), cur_state))
            cur_state = st
            seg_start = f
        prev_f = f
    segments.append((seg_start, max(seg_start + 1, prev_f), cur_state))

    for sf, ef, st in segments:
        act = amap.get(st) or amap.get("idle") or next(iter(amap.values()), None)
        if not act:
            continue
        try:
            strip = track.strips.new(name=f"{st}_{sf}", start=int(sf), action=act)
            strip.frame_end = int(max(sf + 1, ef))
            act_len = max(1.0, act.frame_range[1] - act.frame_range[0])
            if st in ("run", "idle", "fire"):
                strip.repeat = max(1.0, (strip.frame_end - strip.frame_start) / act_len)
            strip.use_auto_blend = True
        except Exception:
            continue


SKIN_KEYWORDS_BL = {
    "deepseek_vyron":  ("deepseek_vyron", "vyron", "威龙", "凌霄"),
    "claude_hackclaw": ("claude_hackclaw", "hackclaw", "骇爪", "麦晓雯", "水墨"),
    "gemini_luna":     ("gemini_luna", "luna", "露娜", "黑天鹅"),
    "gpt_dwolf":       ("gpt_dwolf", "dwolf", "红狼", "蚀金玫瑰"),
    "qwen_uluru":      ("qwen_uluru", "uluru", "乌鲁鲁"),
    "kimi_nox":        ("kimi_nox", "nox", "无名"),
    "doubao_stinger":  ("doubao_stinger", "stinger", "蜂医"),
    "boss_desmoulins": ("boss_desmoulins", "desmoulins", "德穆兰", "老太"),
}


def find_external_skin_file(aid, models_dir):
    kws = SKIN_KEYWORDS_BL.get(aid, (aid.lower(),))
    exts = (".glb", ".gltf", ".fbx", ".blend", ".obj")
    for search_dir in (os.path.join(models_dir, "operators"), models_dir):
        if not os.path.isdir(search_dir):
            continue
        for fn in sorted(os.listdir(search_dir)):
            full = os.path.join(search_dir, fn)
            if not os.path.isfile(full):
                continue
            low = fn.lower()
            if "real_proxy" in low:
                continue
            if os.path.splitext(low)[1] in exts and any(k in low for k in kws):
                return full
    return None


def animate_external_armature_fallback(rig, sim_t, moving, firing, frame, pose="", cc=""):
    arm = rig.get("armature")
    if not arm or rig.get("actions"):
        return
    pb = getattr(arm, "pose", None)
    if not pb:
        return
    bones = pb.bones

    def find_b(cands):
        for b in bones:
            bn = b.name.lower()
            if any(c in bn for c in cands):
                return b
        return None

    swing = math.sin(sim_t * 9.2) * 0.45 if moving else 0.0
    recoil = 0.14 * abs(math.sin(sim_t * 32.0)) if firing else 0.0
    tl = find_b(("thigh_l", "leftupleg", "upleg_l", "左足"))
    tr = find_b(("thigh_r", "rightupleg", "upleg_r", "右足"))
    ar = find_b(("upperarm_r", "rightarm", "arm_r", "右腕"))
    al = find_b(("upperarm_l", "leftarm", "arm_l", "左腕"))
    r_pitch = -0.55 + recoil if firing else -0.25
    l_pitch = -0.35 if firing else -0.15
    if cc == "blind":
        l_pitch = -1.55
    elif pose == "throw":
        r_pitch = -2.05 + 1.1 * ((sim_t * 2.5) % 1.0)
    elif pose == "bow_draw":
        l_pitch = -1.50; r_pitch = -1.35
    elif pose == "launcher":
        l_pitch = -1.20; r_pitch = -1.30
    elif pose in ("left_cannon", "point_drone"):
        l_pitch = -1.42
    for b_obj, pitch in ((tl, swing), (tr, -swing), (ar, r_pitch), (al, l_pitch)):
        if b_obj:
            b_obj.rotation_mode = "XYZ"
            b_obj.rotation_euler = (pitch, 0.0, 0.0)
            b_obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def import_and_normalize_external_skin(skin_path, root_name, stage_col, target_h=1.80):
    ext = os.path.splitext(skin_path)[1].lower()
    before = set(bpy.data.objects)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=skin_path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=skin_path)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=skin_path)
        else:
            bpy.ops.import_scene.obj(filepath=skin_path)
    elif ext == ".blend":
        with bpy.data.libraries.load(skin_path, link=False) as (d_from, d_to):
            d_to.objects = list(d_from.objects)
        for o in d_to.objects:
            if o is not None:
                stage_col.objects.link(o)

    new_objs = list(set(bpy.data.objects) - before)
    root = bpy.data.objects.new(root_name, None)
    stage_col.objects.link(root)
    root["is_glb"] = True

    wrap = bpy.data.objects.new(f"NormWrap_{root_name}", None)
    stage_col.objects.link(wrap)
    wrap.parent = root
    for o in new_objs:
        link_exclusively(o, stage_col)
        if o.parent is None:
            o.parent = wrap

    bpy.context.view_layer.update()
    meshes = [o for o in new_objs if o.type == "MESH"]
    if meshes:
        min_x = min_y = min_z = 1e9
        max_x = max_y = max_z = -1e9
        for m in meshes:
            for c in m.bound_box:
                wc = m.matrix_world @ mathutils.Vector(c)
                min_x, max_x = min(min_x, wc.x), max(max_x, wc.x)
                min_y, max_y = min(min_y, wc.y), max(max_y, wc.y)
                min_z, max_z = min(min_z, wc.z), max(max_z, wc.z)
        cur_h = max(1e-4, max_z - min_z)
        sf = target_h / cur_h
        cx, cy = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5
        wrap.scale = (sf, sf, sf)
        wrap.location = (-cx * sf, -cy * sf, -min_z * sf)
    return root, new_objs


def build_articulated_operator_rig(ag_meta, models_dir, stage_col):
    """
    Loads external `.glb/.fbx/.blend/.obj` operator skin from `models/operators/` (auto-normalized to 1.80m);
    when absent, builds signature stylized Delta Force Operator Hero Skins:
      - 威龙「凌霄戍卫」(蓝白金航天胸甲 + 琥珀飞行面罩 + 冰蓝双联矢量喷气包)
      - 骇爪「水墨云图」(银白斜刘海短发 + 黑金高领风衣兜帽 + 青金单目战术镜 + 水墨风衣下摆)
      - 红狼「蚀金玫瑰」(黑金骷髅半面罩 + 暗红鎏金玫瑰肩甲 + 双腿黑金外骨骼 + 左臂三联手炮)
      - 露娜「黑天鹅侦察」(金色高马尾 + 战术耳机 + 暗紫侦察披肩 + 背挎反曲复合弓)
      - 乌鲁鲁「荒漠重装」(浓密络腮胡下颌 + 墨绿重型防爆盔 + 宽厚防爆护肩 + 右肩巡飞弹发射筒)
      - 无名「暗影潜袭」(哑光黑幽灵全面罩 + 猩红双目微光 + 潜行披风领 + 肩挂旋刃无人机)
      - 蜂医「战地白衣」(白绿医疗十字头盔 + 透明面罩 + 荧光绿激素枪套 + 悬浮十字医疗无人机)
      - 哈夫克卫队 (极地白企业护甲 + 紫色护目镜 + 防暴盾/喷火燃料罐/RPG火箭筒)
    """
    aid = ag_meta["id"]
    existing = bpy.data.objects.get(f"AgentRoot_{aid}")
    if existing:
        return {"id": aid, "root": existing, "is_glb": existing.get("is_glb", False)}

    mat_flash = make_mat(f"Mat_MuzzleFlash_{aid}", "#fb923c", roughness=0.1, emission=18.0)
    mat_tracer = make_mat(f"Mat_Tracer_{aid}", "#fde047", roughness=0.1, emission=22.0)

    skin_file = find_external_skin_file(aid, models_dir)
    if skin_file:
        print(f"[DeltaSim Blender v3.3] Loading external operator skin: {skin_file}")
        root, new_objs = import_and_normalize_external_skin(skin_file, f"AgentRoot_{aid}", stage_col, 1.80)
        arm, amap = discover_glb_armature_and_actions(new_objs)
        flash = add_cone(f"MuzzleFlash_{aid}", (0.12, 0.75, 1.32), 0.14, 0.01, 0.42, mat_flash, stage_col, rot=(-math.pi / 2, 0, 0), parent=root)
        flash.scale = (0.001, 0.001, 0.001)
        flash.hide_render = True
        flash_ld = bpy.data.lights.new(f"MuzzleLightData_{aid}", type="POINT")
        flash_ld.color = (1.0, 0.62, 0.2)
        flash_ld.energy = 0.0
        flash_l = bpy.data.objects.new(f"MuzzleLight_{aid}", flash_ld)
        flash_l.parent = root
        flash_l.location = (0.12, 0.85, 1.32)
        stage_col.objects.link(flash_l)
        tracer = add_cyl(f"TracerBolt_{aid}", (0, 0, -50), 0.035, 2.4, mat_tracer, stage_col, rot=(math.pi / 2, 0, 0))
        return {"id": aid, "root": root, "is_glb": True, "armature": arm, "actions": amap, "flash": flash, "flash_light": flash_l, "tracer": tracer}

    op_name = ag_meta.get("operator", "")
    is_haavk = aid.startswith("hv_") or "哈夫克" in op_name
    mat_skin = make_mat("Mat_HumanSkin", "#d6a78a", roughness=0.62, metallic=0.02)
    mat_gold = make_mat("Mat_HeroGold", "#eab308", roughness=0.24, metallic=0.88)
    mat_gun = make_mat("Mat_WeaponSteel", "#1e293b", roughness=0.30, metallic=0.82)
    mat_dark = make_mat("Mat_TacCharcoal", "#111827", roughness=0.72, metallic=0.18)

    # Per-Operator Signature Skin Palettes!
    if "威龙" in op_name or "vyron" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#1e3a8a", roughness=0.52, metallic=0.32)   # 凌霄戍卫深空蓝
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#f1f5f9", roughness=0.28, metallic=0.55) # 航天珠光白胸甲
        trim_mat = mat_gold
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#f59e0b", roughness=0.12, metallic=0.8, emission=2.2)
    elif "骇爪" in op_name or "hackclaw" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#0f172a", roughness=0.62, metallic=0.18)   # 水墨玄黑风衣
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#e2e8f0", roughness=0.45, metallic=0.22) # 云图素白内衬
        trim_mat = mat_gold
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#38bdf8", roughness=0.1, emission=4.5)
    elif "红狼" in op_name or "dwolf" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#18181b", roughness=0.48, metallic=0.42)   # 蚀金玫瑰碳黑
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#991b1b", roughness=0.34, metallic=0.58) # 暗红玫瑰胸肩甲
        trim_mat = mat_gold
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#ef4444", roughness=0.15, emission=3.8)
    elif "露娜" in op_name or "luna" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#1e1b4b", roughness=0.58, metallic=0.22)
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#4c1d95", roughness=0.42, metallic=0.38)
        trim_mat = make_mat(f"Mat_Trim_{aid}", "#c084fc", roughness=0.3, emission=1.5)
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#e879f9", roughness=0.15, emission=3.0)
    elif "乌鲁鲁" in op_name or "uluru" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#3f3f46", roughness=0.75, metallic=0.15)
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#365314", roughness=0.55, metallic=0.35) # 荒漠重装军绿
        trim_mat = make_mat(f"Mat_Trim_{aid}", "#d97706", roughness=0.4, metallic=0.5)
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#10b981", roughness=0.2, emission=1.8)
    elif "无名" in op_name or "nox" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#09090b", roughness=0.45, metallic=0.48)
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#18181b", roughness=0.35, metallic=0.62)
        trim_mat = make_mat(f"Mat_Trim_{aid}", "#be123c", roughness=0.25, emission=2.2)
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#f43f5e", roughness=0.1, emission=5.0)
    elif "蜂医" in op_name or "stinger" in aid:
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#134e4a", roughness=0.58, metallic=0.20)
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#f8fafc", roughness=0.35, metallic=0.25) # 战地白衣医疗甲
        trim_mat = make_mat(f"Mat_Trim_{aid}", "#10b981", roughness=0.25, emission=2.5)
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#34d399", roughness=0.12, emission=2.8)
    else:
        # Haavk Corporate Guard Squad (Arctic White + Haavk Violet Visor!)
        suit_mat = make_mat(f"Mat_Suit_{aid}", "#334155", roughness=0.65, metallic=0.22)
        armor_mat = make_mat(f"Mat_Armor_{aid}", "#e2e8f0", roughness=0.38, metallic=0.42)
        trim_mat = make_mat(f"Mat_Trim_{aid}", "#a855f7", roughness=0.25, emission=2.0)
        visor_mat = make_mat(f"Mat_Visor_{aid}", "#c084fc", roughness=0.1, emission=4.2)

    root = bpy.data.objects.new(f"AgentRoot_{aid}", None)
    stage_col.objects.link(root)

    # Articulated Hips + Tactical Belt & Holster
    hips = add_box(f"Hips_{aid}", (0, 0, 0.88), (0.35, 0.23, 0.15), suit_mat, stage_col, parent=root)
    add_box(f"TacBelt_{aid}", (0, 0, 0.06), (0.38, 0.26, 0.06), trim_mat, stage_col, parent=hips)

    # Sculpted Upper Torso + Layered Plate Carrier + Mag Pouches + Shoulder Pauldrons
    torso = add_box(f"Torso_{aid}", (0, 0, 0.33), (0.41, 0.25, 0.50), suit_mat, stage_col, parent=hips)
    add_box(f"ChestRig_{aid}", (0, 0.025, 0.03), (0.37, 0.27, 0.35), armor_mat, stage_col, parent=torso)
    add_box(f"ChestTrim_{aid}", (0, 0.165, 0.11), (0.28, 0.02, 0.08), trim_mat, stage_col, parent=torso)
    for mp_x in (-0.11, 0.0, 0.11):
        add_box(f"MagPouch_{aid}_{mp_x}", (mp_x, 0.165, -0.05), (0.075, 0.045, 0.12), mat_dark, stage_col, parent=torso)
    add_box(f"PauldronL_{aid}", (-0.25, 0, 0.18), (0.12, 0.22, 0.14), armor_mat, stage_col, rot=(0, -0.22, 0), parent=torso)
    add_box(f"PauldronR_{aid}", ( 0.25, 0, 0.18), (0.12, 0.22, 0.14), armor_mat, stage_col, rot=(0,  0.22, 0), parent=torso)
    pack = add_box(f"Backpack_{aid}", (0, -0.19, 0.03), (0.31, 0.16, 0.39), mat_dark, stage_col, parent=torso)

    # Sculpted Head (Flesh Face/Jaw + Operator Signature Hair/Hood/Mask/Helmet!)
    head = add_sphere(f"Head_{aid}", (0, 0, 0.41), 0.135, mat_skin, stage_col, parent=torso)
    add_cyl(f"Neck_{aid}", (0, 0, 0.28), 0.065, 0.10, mat_skin, stage_col, parent=torso)

    # Operator-Specific Iconic Skin Features!
    if "骇爪" in op_name or "hackclaw" in aid:
        # 水墨云图：银白斜刘海短发 + 玄黑高领风衣兜帽 + 青金单目战术镜 + 水墨风衣下摆
        mat_silver_hair = make_mat("Mat_HackclawHair", "#f1f5f9", roughness=0.38, metallic=0.12)
        add_sphere(f"Hood_{aid}", (0, -0.02, 0.03), 0.158, suit_mat, stage_col, parent=head)
        add_box(f"SilverBangs_{aid}", (-0.03, 0.11, 0.05), (0.17, 0.07, 0.09), mat_silver_hair, stage_col, rot=(0, 0.22, 0), parent=head)
        add_box(f"MonoEye_{aid}", (0.05, 0.135, 0.01), (0.10, 0.035, 0.045), visor_mat, stage_col, parent=head)
        add_box(f"CoatSkirtL_{aid}", (-0.15, -0.03, -0.22), (0.16, 0.25, 0.42), suit_mat, stage_col, rot=(0.08, -0.1, 0), parent=hips)
        add_box(f"CoatSkirtR_{aid}", ( 0.15, -0.03, -0.22), (0.16, 0.25, 0.42), armor_mat, stage_col, rot=(0.08,  0.1, 0), parent=hips)
        add_box(f"DataKnife_{aid}", (0.21, 0.04, -0.02), (0.03, 0.18, 0.05), trim_mat, stage_col, rot=(0.4, 0, 0), parent=hips)
    elif "红狼" in op_name or "dwolf" in aid:
        # 蚀金玫瑰：黑金骷髅半面罩 + 战术盔 + 双腿黑金液压外骨骼 + 左臂三联手炮
        add_sphere(f"TacHelm_{aid}", (0, -0.01, 0.04), 0.152, suit_mat, stage_col, parent=head)
        add_box(f"GoldSkullMask_{aid}", (0, 0.115, -0.03), (0.17, 0.08, 0.11), mat_dark, stage_col, parent=head)
        add_box(f"RoseGoldTrim_{aid}", (0, 0.15, -0.03), (0.15, 0.02, 0.035), mat_gold, stage_col, parent=head)
        add_box(f"Visor_{aid}", (0, 0.135, 0.03), (0.19, 0.04, 0.045), visor_mat, stage_col, parent=head)
    elif "威龙" in op_name or "vyron" in aid:
        # 凌霄戍卫：蓝白金飞行头盔 + 琥珀金面罩 + 双联矢量喷气推进器 + 冰蓝尾焰喷口
        mat_jet_glow = make_mat("Mat_VyronJet", "#38bdf8", roughness=0.1, emission=8.0)
        add_sphere(f"FlightHelm_{aid}", (0, -0.01, 0.03), 0.155, armor_mat, stage_col, parent=head)
        add_box(f"AmberVisor_{aid}", (0, 0.125, 0.015), (0.21, 0.06, 0.085), visor_mat, stage_col, parent=head)
        for jx in (-0.12, 0.12):
            add_cyl(f"JetThruster_{aid}_{jx}", (jx, -0.27, 0.05), 0.068, 0.40, armor_mat, stage_col, rot=(0.14, 0, 0), parent=torso)
            add_cone(f"JetNozzle_{aid}_{jx}", (jx, -0.30, -0.16), 0.058, 0.025, 0.10, mat_jet_glow, stage_col, parent=torso)
    elif "露娜" in op_name or "luna" in aid:
        # 金色高马尾 + 降噪战术耳机 + 背挎反曲复合弓
        mat_blonde = make_mat("Mat_LunaBlonde", "#facc15", roughness=0.42, metallic=0.10)
        add_sphere(f"HairCap_{aid}", (0, -0.01, 0.04), 0.148, mat_blonde, stage_col, parent=head)
        add_cone(f"Ponytail_{aid}", (0, -0.17, -0.03), 0.065, 0.015, 0.28, mat_blonde, stage_col, rot=(0.65, 0, 0), parent=head)
        add_box(f"HeadsetL_{aid}", (-0.14, 0, 0.01), (0.04, 0.09, 0.10), mat_dark, stage_col, parent=head)
        add_box(f"HeadsetR_{aid}", ( 0.14, 0, 0.01), (0.04, 0.09, 0.10), mat_dark, stage_col, parent=head)
        add_box(f"CompoundBow_{aid}", (-0.06, -0.28, 0.10), (0.04, 0.05, 0.98), trim_mat, stage_col, rot=(0, 0.35, 0), parent=torso)
    elif "乌鲁鲁" in op_name or "uluru" in aid:
        # 荒漠重装：重型防爆半盔 + 浓密棕黑络腮胡 + 肩扛巡飞弹筒
        mat_beard = make_mat("Mat_UluruBeard", "#27272a", roughness=0.85)
        add_sphere(f"AltynHelm_{aid}", (0, -0.01, 0.05), 0.162, armor_mat, stage_col, parent=head)
        add_box(f"FullBeard_{aid}", (0, 0.095, -0.065), (0.16, 0.09, 0.10), mat_beard, stage_col, parent=head)
        add_cyl(f"LoiterLauncher_{aid}", (0.21, -0.24, 0.20), 0.078, 0.66, trim_mat, stage_col, rot=(0.22, 0, 0), parent=torso)
    elif "无名" in op_name or "nox" in aid:
        # 暗影潜袭：哑光黑幽灵全面罩 + 猩红双目发光点
        add_sphere(f"GhostMask_{aid}", (0, 0.01, 0.01), 0.150, suit_mat, stage_col, parent=head)
        add_sphere(f"RedEyeL_{aid}", (-0.045, 0.14, 0.02), 0.018, visor_mat, stage_col, parent=head)
        add_sphere(f"RedEyeR_{aid}", ( 0.045, 0.14, 0.02), 0.018, visor_mat, stage_col, parent=head)
    elif "蜂医" in op_name or "stinger" in aid:
        # 战地白衣：白绿医疗头盔 + 悬浮十字医疗无人机
        add_sphere(f"MedHelm_{aid}", (0, -0.01, 0.04), 0.154, armor_mat, stage_col, parent=head)
        add_box(f"MedCross_{aid}", (0, 0.145, 0.08), (0.07, 0.02, 0.07), trim_mat, stage_col, parent=head)
        add_box(f"MedVisor_{aid}", (0, 0.13, 0.01), (0.20, 0.04, 0.07), visor_mat, stage_col, parent=head)
        add_cyl(f"MedDrone_{aid}", (-0.34, -0.10, 0.42), 0.14, 0.06, trim_mat, stage_col, parent=torso)
    else:
        # Haavk Soldier Helmet & Glowing Violet Visor + Role Gear!
        add_sphere(f"HaavkHelm_{aid}", (0, -0.01, 0.03), 0.154, armor_mat, stage_col, parent=head)
        add_box(f"HaavkVisor_{aid}", (0, 0.13, 0.015), (0.20, 0.05, 0.065), visor_mat, stage_col, parent=head)
        if "喷火" in op_name or "asc_wave_0" in aid:
            mat_fuel = make_mat("Mat_FlamerTank", "#ea580c", roughness=0.35, metallic=0.55)
            add_cyl(f"FuelTankL_{aid}", (-0.10, -0.26, 0.05), 0.08, 0.42, mat_fuel, stage_col, parent=torso)
            add_cyl(f"FuelTankR_{aid}", ( 0.10, -0.26, 0.05), 0.08, 0.42, mat_fuel, stage_col, parent=torso)
        elif "火箭" in op_name or "bridge" in aid:
            add_cyl(f"RpgTube_{aid}", (0.20, -0.22, 0.18), 0.065, 0.78, mat_gun, stage_col, rot=(0.3, 0, 0), parent=torso)

    # 2-Segment Arms + Sculpted Tactical Rifle (Receiver + Stock + Curved Mag + Barrel + Suppressor + Holo Sight!)
    r_arm = add_box(f"RightArm_{aid}", (0.26, 0.13, 0.13), (0.11, 0.40, 0.11), suit_mat, stage_col, parent=torso)
    l_arm = add_box(f"LeftArm_{aid}", (-0.23, 0.17, 0.12), (0.10, 0.38, 0.10), suit_mat, stage_col, parent=torso)
    if is_haavk and ("盾" in op_name or "garden" in aid or "blue_1f" in aid):
        add_box(f"RiotShield_{aid}", (-0.12, 0.25, -0.10), (0.56, 0.06, 1.12), mat_dark, stage_col, parent=l_arm)
        add_box(f"ShieldGlass_{aid}", (-0.12, 0.27, 0.22), (0.38, 0.07, 0.16), visor_mat, stage_col, parent=l_arm)

    gun = add_box(f"WeaponReceiver_{aid}", (0.0, 0.30, 0.02), (0.06, 0.44, 0.11), mat_gun, stage_col, parent=r_arm)
    add_box(f"WeaponStock_{aid}", (0.0, -0.02, 0.01), (0.05, 0.22, 0.10), mat_dark, stage_col, parent=gun)
    add_box(f"WeaponMag_{aid}", (0.0, 0.08, -0.11), (0.045, 0.08, 0.18), trim_mat if "红狼" in op_name else mat_dark, stage_col, rot=(0.24, 0, 0), parent=gun)
    add_cyl(f"WeaponBarrel_{aid}", (0.0, 0.42, 0.03), 0.018, 0.44, mat_gun, stage_col, rot=(math.pi / 2, 0, 0), parent=gun)
    add_box(f"WeaponHolo_{aid}", (0.0, 0.06, 0.09), (0.052, 0.09, 0.065), mat_dark, stage_col, parent=gun)

    flash = add_cone(f"MuzzleFlash_{aid}", (0.0, 0.68, 0.03), 0.14, 0.01, 0.44, mat_flash, stage_col, rot=(-math.pi / 2, 0, 0), parent=gun)
    flash.scale = (0.001, 0.001, 0.001)
    flash.hide_render = True
    flash_ld = bpy.data.lights.new(f"MuzzleLightData_{aid}", type="POINT")
    flash_ld.color = (1.0, 0.62, 0.2)
    flash_ld.energy = 0.0
    flash_l = bpy.data.objects.new(f"MuzzleLight_{aid}", flash_ld)
    flash_l.parent = gun
    flash_l.location = (0.0, 0.74, 0.03)
    stage_col.objects.link(flash_l)

    # Articulated Legs + Knee Pads + Boots (+ D-Wolf Gold Exoskeleton Struts!)
    l_leg = add_box(f"LeftLeg_{aid}", (-0.115, 0, -0.43), (0.135, 0.145, 0.76), suit_mat, stage_col, parent=hips)
    r_leg = add_box(f"RightLeg_{aid}", ( 0.115, 0, -0.43), (0.135, 0.145, 0.76), suit_mat, stage_col, parent=hips)
    add_box(f"KneePadL_{aid}", (0, 0.08, 0.04), (0.14, 0.04, 0.11), armor_mat, stage_col, parent=l_leg)
    add_box(f"KneePadR_{aid}", (0, 0.08, 0.04), (0.14, 0.04, 0.11), armor_mat, stage_col, parent=r_leg)
    if "红狼" in op_name or "dwolf" in aid:
        add_box(f"ExoStrutL_{aid}", (-0.08, 0, 0.02), (0.03, 0.06, 0.72), mat_gold, stage_col, parent=l_leg)
        add_box(f"ExoStrutR_{aid}", ( 0.08, 0, 0.02), (0.03, 0.06, 0.72), mat_gold, stage_col, parent=r_leg)

    tracer = add_cyl(f"TracerBolt_{aid}", (0, 0, -50), 0.035, 2.4, mat_tracer, stage_col, rot=(math.pi / 2, 0, 0))
    return {
        "id": aid, "root": root, "is_glb": False,
        "hips": hips, "torso": torso, "l_leg": l_leg, "r_leg": r_leg,
        "r_arm": r_arm, "l_arm": l_arm, "pack": pack,
        "flash": flash, "flash_light": flash_l, "tracer": tracer,
    }


def build_boss_and_vfx_pool(stage_col, models_dir):
    """Creates Boss Desmoulins (Crimson Beret + Silver Bun + Black-Gold Haavk Director Trenchcoat + M700) + 2 Shielded Tanks + VFX."""
    pool = {}
    mat_coat = make_mat("Mat_BossCoat", "#111827", roughness=0.45, metallic=0.28)
    mat_crimson = make_mat("Mat_BossBeret", "#b91c1c", roughness=0.42, metallic=0.15)
    mat_gold = make_mat("Mat_BossGold", "#eab308", roughness=0.25, metallic=0.85)
    mat_skin = make_mat("Mat_HumanSkin", "#d6a78a", roughness=0.62, metallic=0.02)
    mat_hair = make_mat("Mat_BossSilverHair", "#cbd5e1", roughness=0.45)
    mat_laser = make_mat("Mat_SniperLaser", "#ef4444", roughness=0.1, emission=25.0)
    mat_tank = make_mat("Mat_BattleTank", "#334155", roughness=0.45, metallic=0.75)
    mat_shield = make_mat("Mat_TankImmuneShield", "#f59e0b", roughness=0.15, emission=3.0, alpha=0.28)

    boss_skin = find_external_skin_file("boss_desmoulins", models_dir)
    if boss_skin:
        boss_root, _ = import_and_normalize_external_skin(boss_skin, "Boss_Desmoulins", stage_col, 1.78)
    else:
        boss_root = bpy.data.objects.new("Boss_Desmoulins", None)
        stage_col.objects.link(boss_root)
        add_box("Boss_TrenchcoatLower", (0, 0, 0.55), (0.44, 0.30, 0.85), mat_coat, stage_col, parent=boss_root)
        add_box("Boss_DirectorJacket", (0, 0, 1.18), (0.40, 0.25, 0.52), mat_coat, stage_col, parent=boss_root)
        add_box("Boss_GoldEpauletL", (-0.21, 0, 1.42), (0.11, 0.18, 0.05), mat_gold, stage_col, parent=boss_root)
        add_box("Boss_GoldEpauletR", ( 0.21, 0, 1.42), (0.11, 0.18, 0.05), mat_gold, stage_col, parent=boss_root)
        add_sphere("Boss_Head", (0, 0, 1.58), 0.13, mat_skin, stage_col, parent=boss_root)
        add_sphere("Boss_SilverBun", (0, -0.11, 1.56), 0.075, mat_hair, stage_col, parent=boss_root)
        add_cyl("Boss_CrimsonBeret", (0.02, 0.01, 1.68), 0.15, 0.06, mat_crimson, stage_col, rot=(0.12, 0.18, 0), parent=boss_root)
        add_cyl("Boss_M700_Rifle", (0.18, 0.38, 1.24), 0.024, 1.12, mat_gold, stage_col, rot=(math.pi / 2, 0, 0), parent=boss_root)
    pool["boss"] = boss_root
    pool["boss_laser"] = add_cyl("Boss_M700_Laser", (0, 0, -50), 0.022, 1.0, mat_laser, stage_col)

    pool["tanks"] = []
    for ti in range(2):
        tr = bpy.data.objects.new(f"Boss_Tank_{ti}", None)
        stage_col.objects.link(tr)
        add_box(f"TankHull_{ti}", (0, 0, 0.55), (2.1, 3.0, 0.9), mat_tank, stage_col, parent=tr)
        add_box(f"TankTurret_{ti}", (0, 0, 1.25), (1.3, 1.5, 0.55), mat_tank, stage_col, parent=tr)
        add_sphere(f"TankShield_{ti}", (0, 0, 0.9), 2.1, mat_shield, stage_col, parent=tr)
        pool["tanks"].append(tr)

    mat_cement = make_mat("Mat_UluruCement", "#94a3b8", roughness=0.92, metallic=0.05, noise_bump=0.35)
    mat_blast = make_mat("Mat_BlastFireball", "#f97316", roughness=0.1, emission=28.0, alpha=0.85)
    mat_volt = make_mat("Mat_LunaVoltDome", "#22d3ee", roughness=0.1, emission=14.0, alpha=0.32)
    mat_scan = make_mat("Mat_HackclawScan", "#f59e0b", roughness=0.1, emission=16.0)
    mat_smoke_vol = make_volume_smoke_mat("Mat_StingerSmokeVol", "#cbd5e1", density=0.55)

    pool["cements"] = [add_box(f"VFX_UluruCement_{i}", (0, 0, -50), (3.4, 0.65, 1.75), mat_cement, stage_col) for i in range(2)]
    pool["blast_ball"] = add_sphere("VFX_BlastFireball", (0, 0, -50), 1.0, mat_blast, stage_col)
    blast_ld = bpy.data.lights.new("VFX_BlastLightData", type="POINT")
    blast_ld.color = (1.0, 0.5, 0.12)
    blast_ld.energy = 0.0
    blast_l = bpy.data.objects.new("VFX_BlastLight", blast_ld)
    stage_col.objects.link(blast_l)
    pool["blast_light"] = blast_l

    pool["volt_dome"] = add_sphere("VFX_LunaVoltDome", (0, 0, -50), 4.2, mat_volt, stage_col)
    bpy.ops.mesh.primitive_torus_add(major_radius=1.0, minor_radius=0.06, location=(0, 0, -50))
    scan_ring = bpy.context.active_object
    scan_ring.name = "VFX_HackclawScanRing"
    scan_ring.data.materials.append(mat_scan)
    link_exclusively(scan_ring, stage_col)
    pool["scan_ring"] = scan_ring
    pool["scan_beams"] = [add_cyl(f"VFX_ScanBeam_{i}", (0, 0, -50), 0.035, 1.0, mat_laser, stage_col) for i in range(2)]
    pool["missile"] = add_cone("VFX_UluruMissile", (0, 0, -50), 0.22, 0.02, 1.1, mat_blast, stage_col)
    pool["smokes"] = [add_sphere(f"VFX_StingerSmoke_{i}", (0, 0, -50), 3.6 + i * 0.7, mat_smoke_vol, stage_col) for i in range(3)]

    # v3.6 Complete Delta Force Sub-Skill 3D VFX Objects!
    mat_fire_sea = make_mat("Mat_UluruFireSea", "#ea580c", roughness=0.15, emission=20.0, alpha=0.78)
    mat_knock = make_mat("Mat_VyronKnockWave", "#67e8f9", roughness=0.1, emission=22.0, alpha=0.75)
    mat_flash_b = make_mat("Mat_HackclawFlashBurst", "#fef08a", roughness=0.05, emission=36.0, alpha=0.88)
    mat_knife = make_mat("Mat_HackclawDataKnife", "#c084fc", roughness=0.08, emission=26.0)
    mat_rotor = make_mat("Mat_NoxWhirlwindBlade", "#f43f5e", roughness=0.12, emission=24.0)
    mat_ystrike = make_mat("Mat_BossYellowStrike", "#facc15", roughness=0.1, emission=18.0, alpha=0.45)

    pool["fire_disc"] = add_cyl("VFX_UluruFireZone", (0, 0, -55), 3.8, 0.22, mat_fire_sea, stage_col, vertices=24)
    fire_ld = bpy.data.lights.new("VFX_FireZoneLightData", type="POINT")
    fire_ld.color = (1.0, 0.42, 0.08)
    fire_ld.energy = 0.0
    fire_l = bpy.data.objects.new("VFX_FireZoneLight", fire_ld)
    stage_col.objects.link(fire_l)
    pool["fire_light"] = fire_l

    bpy.ops.mesh.primitive_torus_add(major_radius=1.8, minor_radius=0.10, location=(0, 0, -55))
    kw_ring = bpy.context.active_object
    kw_ring.name = "VFX_VyronKnockdownRing"
    kw_ring.data.materials.append(mat_knock)
    link_exclusively(kw_ring, stage_col)
    pool["knockdown_ring"] = kw_ring

    pool["flash_burst"] = add_sphere("VFX_HackclawFlashBurst", (0, 0, -55), 1.4, mat_flash_b, stage_col)
    pool["knife_beam"] = add_cyl("VFX_HackclawDataKnife", (0, 0, -55), 0.05, 1.0, mat_knife, stage_col)
    pool["rotor_disc"] = add_cyl("VFX_NoxRotorBlade", (0, 0, -55), 0.55, 0.06, mat_rotor, stage_col, vertices=16)
    pool["strike_pillar"] = add_cyl("VFX_BossYellowPillar", (0, 0, -55), 2.2, 10.0, mat_ystrike, stage_col, vertices=18)

    mat_arm_shatter = make_mat("Mat_ArmorBreakShard", "#38bdf8", roughness=0.08, metallic=0.85, emission=28.0)
    mat_red_beam = make_mat("Mat_RedLootBeam", "#fbbf24", roughness=0.05, emission=32.0, alpha=0.55)
    pool["armor_shards"] = [
        add_box(f"VFX_ArmorShard_{si}", (0, 0, -55), (0.16, 0.04, 0.22), mat_arm_shatter, stage_col)
        for si in range(6)
    ]
    pool["red_pillar"] = add_cyl("VFX_RedInspectBeam", (0, 0, -55), 0.65, 5.5, mat_red_beam, stage_col, vertices=18)
    return pool


def attach_1p_viewmodel_rifle(cam_obj, stage_col, accent_hex="#38bdf8"):
    """Attaches a true see-through 3D tactical rifle + hollow Holo/Reflex optic frame & gloved hands in camera space (-Z forward)."""
    mat_gun = make_mat("Mat_1P_GunMetal", "#1e293b", roughness=0.30, metallic=0.82)
    mat_rail = make_mat("Mat_1P_DarkAlloy", "#0f172a", roughness=0.42, metallic=0.70)
    mat_glove = make_mat(f"Mat_1P_Glove_{cam_obj.name}", accent_hex, roughness=0.65, metallic=0.20)
    mat_ret = make_mat("Mat_1P_HoloReticle", "#ef4444", roughness=0.05, emission=22.0)

    vm_root = bpy.data.objects.new(f"VM1P_{cam_obj.name}", None)
    stage_col.objects.link(vm_root)
    vm_root.parent = cam_obj
    vm_root.location = (0.065, -0.115, -0.34)

    # Upper/lower receiver + handguard + forward barrel along camera -Z axis (`rot=(0,0,0)` since Blender cylinder axis is Z!)
    add_box(f"VM_Receiver_{cam_obj.name}", (0.0, -0.015, -0.04), (0.048, 0.065, 0.34), mat_gun, stage_col, parent=vm_root)
    add_box(f"VM_Handguard_{cam_obj.name}", (0.0, -0.008, -0.28), (0.042, 0.052, 0.24), mat_rail, stage_col, parent=vm_root)
    add_cyl(f"VM_Barrel_{cam_obj.name}", (0.0, -0.004, -0.48), 0.011, 0.26, mat_gun, stage_col, rot=(0.0, 0.0, 0.0), parent=vm_root)

    # Open See-Through Holographic / Tactical Sight Window Frame (never blocks center sightline!)
    add_box(f"VM_SightBase_{cam_obj.name}", (0.0, 0.026, -0.05), (0.042, 0.014, 0.09), mat_rail, stage_col, parent=vm_root)
    add_box(f"VM_SightPostL_{cam_obj.name}", (-0.022, 0.056, -0.05), (0.005, 0.048, 0.06), mat_rail, stage_col, parent=vm_root)
    add_box(f"VM_SightPostR_{cam_obj.name}", ( 0.022, 0.056, -0.05), (0.005, 0.048, 0.06), mat_rail, stage_col, parent=vm_root)
    add_box(f"VM_SightHood_{cam_obj.name}",  ( 0.0,   0.082, -0.05), (0.049, 0.005, 0.06), mat_rail, stage_col, parent=vm_root)
    add_sphere(f"VM_ReticleDot_{cam_obj.name}", (0.0, 0.056, -0.06), 0.0024, mat_ret, stage_col, parent=vm_root)

    # Gloved tactical support arm & trigger hand
    add_box(f"VM_LeftArm_{cam_obj.name}", (-0.065, -0.055, -0.16), (0.055, 0.055, 0.28), mat_glove, stage_col, rot=(0.18, 0.34, 0.0), parent=vm_root)
    add_box(f"VM_RightHand_{cam_obj.name}", (0.015, -0.065, 0.06), (0.052, 0.055, 0.12), mat_glove, stage_col, parent=vm_root)

    # 1P Big-Red Inspect Showcase Trophy (Glowing Heart-of-Africa Diamond + Gold-Trimmed Red Card)
    mat_diamond = make_mat(f"Mat_1P_HeartDiamond_{cam_obj.name}", "#fde047", roughness=0.04, metallic=0.90, emission=18.0)
    mat_redcard = make_mat(f"Mat_1P_RedKeycard_{cam_obj.name}", "#dc2626", roughness=0.18, metallic=0.65, emission=8.0)
    trophy_root = bpy.data.objects.new(f"VM_Trophy_{cam_obj.name}", None)
    stage_col.objects.link(trophy_root)
    trophy_root.parent = cam_obj
    trophy_root.location = (-0.05, -0.45, -0.38)
    add_sphere(f"VM_HeartGem_{cam_obj.name}", (0.0, 0.02, 0.0), 0.052, mat_diamond, stage_col, parent=trophy_root)
    add_box(f"VM_RedCardPlaque_{cam_obj.name}", (0.0, -0.045, 0.0), (0.095, 0.062, 0.006), mat_redcard, stage_col, parent=trophy_root)
    add_box(f"VM_InspectHand_{cam_obj.name}", (-0.02, -0.095, 0.04), (0.065, 0.055, 0.14), mat_glove, stage_col, rot=(0.35, 0.12, 0.0), parent=trophy_root)
    vm_root["trophy_name"] = trophy_root.name
    return vm_root


def orient_cylinder_between(obj, p1, p2):
    v1 = mathutils.Vector(p1)
    v2 = mathutils.Vector(p2)
    diff = v2 - v1
    dist = diff.length
    if dist < 0.05:
        obj.location = (0, 0, -60)
        return
    obj.location = (v1 + v2) * 0.5
    obj.scale = (1.0, 1.0, dist)
    obj.rotation_euler = diff.to_track_quat("Z", "Y").to_euler()


def build_edl_timeline(replay, edl, map_data, models_dir, base_map_img, args):
    scene = bpy.context.scene
    fps = int(args.fps) if args.fps and args.fps > 0 else int(edl.get("fps", 60))
    configure_render_and_gpu(scene, args.engine, args.samples, args.res, fps)

    px_per_m = float(map_data.get("px_per_meter", 2.2))
    stage_col, rocket_root = ensure_map_and_platforms(map_data, models_dir, base_map_img, cli_args=args)
    vfx_pool = build_boss_and_vfx_pool(stage_col, models_dir)
    scene.timeline_markers.clear()

    roster_map = {ag["id"]: ag for ag in replay["roster"]}
    rigs = {ag["id"]: build_articulated_operator_rig(ag, models_dir, stage_col) for ag in replay["roster"]}
    npc_rigs = {
        n["id"]: build_articulated_operator_rig(
            {"id": n["id"], "operator": n.get("name", "哈夫克卫兵"), "color": "#c084fc"},
            models_dir, stage_col
        )
        for n in replay.get("npc_roster", [])
    }
    state_history = {ag["id"]: [] for ag in replay["roster"]}
    frames = replay["frames"]
    is_grounded_rep = bool(replay.get("grounded_v35"))

    def sample_pair(sim_t):
        if not frames:
            return None, None, 0.0
        for i in range(len(frames) - 1):
            if frames[i + 1]["t"] >= sim_t:
                dt = max(1e-6, frames[i + 1]["t"] - frames[i]["t"])
                return frames[i], frames[i + 1], max(0.0, min(1.0, (sim_t - frames[i]["t"]) / dt))
        return frames[-1], frames[-1], 0.0

    filter_shots = set(s.strip() for s in args.shot.split(",") if s.strip()) if args.shot else None
    cursor_frame = 1
    shot_ranges = []
    lms = map_data.get("landmarks", {})
    rk_lm_x = lms.get("extract_rocket", {}).get("x", 515.0)
    rk_lm_y = lms.get("extract_rocket", {}).get("y", 1345.0)
    rk_pad_z = resolve_sim_z_on_map(rk_lm_x, rk_lm_y, 3.0)
    rocket_xy = map_xy_to_blender(rk_lm_x, rk_lm_y, rk_pad_z, px_per_m)

    for shot in edl["shots"]:
        sid = shot["id"]
        if filter_shots and sid not in filter_shots:
            continue

        t0, t1 = float(shot["sim_time"][0]), float(shot["sim_time"][1])
        base_scale = max(0.15, float(shot.get("time_scale", 1.0)))
        slow_win = shot.get("slowmo_window")

        # Build frame-by-frame simulation clock curve supporting smooth `0.5x` kill slow-motion windows!
        sim_times = []
        cur_t = t0
        base_dt = 1.0 / fps
        while cur_t < t1 and len(sim_times) < fps * 45:
            sim_times.append(cur_t)
            if slow_win and slow_win[0] <= cur_t <= slow_win[1]:
                cur_t += base_dt * min(base_scale, 0.45)
            else:
                cur_t += base_dt * min(1.0, base_scale * 1.25 if slow_win else base_scale)
        if not sim_times:
            sim_times = [t0]

        start_f = cursor_frame
        end_f = cursor_frame + len(sim_times) - 1

        cam_data = bpy.data.cameras.new(f"CamData_{sid}")
        cam_data.lens_unit = "FOV"
        mode = shot.get("mode", "3p_follow")
        cam_data.angle = math.radians(38.0 if mode == "1p" else float(shot.get("fov", 56)))
        cam_data.clip_start = 0.04
        cam_data.clip_end = 1600.0
        cam_obj = bpy.data.objects.new(f"Cam_{sid}", cam_data)
        stage_col.objects.link(cam_obj)

        # Depth of Field Focus Target for cinematic 3P shots
        dof_focus = bpy.data.objects.new(f"DoF_Focus_{sid}", None)
        stage_col.objects.link(dof_focus)
        if mode == "3p_follow":
            cam_data.dof.use_dof = True
            cam_data.dof.focus_object = dof_focus
            cam_data.dof.aperture_fstop = 5.6

        target_id = shot.get("target")
        target_color = roster_map.get(target_id, {}).get("color", "#38bdf8")
        vm_1p = attach_1p_viewmodel_rifle(cam_obj, stage_col, target_color) if mode == "1p" else None

        marker = scene.timeline_markers.new(name=sid, frame=start_f)
        marker.camera = cam_obj

        step_f = max(1, fps // 20)
        indices = list(range(0, len(sim_times), step_f))
        if indices[-1] != len(sim_times) - 1:
            indices.append(len(sim_times) - 1)

        for idx_i in indices:
            f = start_f + idx_i
            sim_t = sim_times[idx_i]
            f0, f1, alpha = sample_pair(sim_t)
            if not f0:
                continue

            m1 = {a["id"]: a for a in f1["agents"]}
            agent_world = {}
            target_pos = (0.0, 0.0, 1.62)
            target_yaw = 0.0
            target_firing = False
            target_inspecting = ("red_inspect" in sid)
            target_lean = 0

            for a0 in f0["agents"]:
                aid = a0["id"]
                rig = rigs.get(aid)
                if not rig:
                    continue
                a1 = m1.get(aid, a0)
                alive = a0.get("alive", True) and not a0.get("extracted", False)
                px = a0["x"] + (a1["x"] - a0["x"]) * alpha
                py = a0["y"] + (a1["y"] - a0["y"]) * alpha
                pz_raw = float(a0.get("z", 0.0)) + (float(a1.get("z", 0.0)) - float(a0.get("z", 0.0))) * alpha
                pz = resolve_sim_z_on_map(px, py, pz_raw, already_grounded=is_grounded_rep)
                wx, wy, wz = map_xy_to_blender(px, py, pz if alive else -45.0, px_per_m)
                agent_world[aid] = (wx, wy, wz)

                root = rig["root"]
                hide_op = (not alive) or (mode == "1p" and aid == target_id)
                wx_clean, wy_clean, wz_clean = map_xy_to_blender(px, py, pz, px_per_m)
                root.location = (wx_clean, wy_clean, wz_clean)
                root.hide_render = hide_op
                root.hide_viewport = hide_op
                root.keyframe_insert(data_path="hide_render", frame=f)
                root.keyframe_insert(data_path="hide_viewport", frame=f)
                pose_tag = a0.get("pose") or ""
                cc_tag = a0.get("cc") or ""
                lean_val = int(a0.get("lean") or 0)
                is_crouch = bool(a0.get("crouch"))
                yaw_bl = -float(a0["yaw"]) - math.pi / 2.0
                if cc_tag == "knockdown" and alive:
                    root.location = (wx_clean, wy_clean, wz_clean + 0.18)
                    root.rotation_euler = (-1.32, 0.0, yaw_bl)
                else:
                    crouch_dz = -0.24 if (is_crouch and alive) else 0.0
                    root.location = (wx_clean, wy_clean, wz_clean + crouch_dz)
                    root.rotation_euler = (0.0, lean_val * 0.24 if alive else 0.0, yaw_bl)
                root.keyframe_insert(data_path="location", frame=f)
                root.keyframe_insert(data_path="rotation_euler", frame=f)

                moving = math.hypot(a1["x"] - a0["x"], a1["y"] - a0["y"]) > 0.35 and cc_tag != "knockdown"
                firing = bool(a0.get("firing")) and alive and cc_tag != "knockdown"
                healing = bool(a0.get("healing")) and alive
                st_name = "death" if not a0.get("alive", True) else ("fire" if firing else ("heal" if healing else ("run" if moving else "idle")))
                state_history[aid].append((f, st_name))

                if rig["is_glb"]:
                    animate_external_armature_fallback(rig, sim_t, moving and alive, firing, f, pose=pose_tag, cc=cc_tag)
                else:
                    swing = math.sin(sim_t * 9.5) * 0.52 if (moving and alive) else (0.35 if cc_tag == "knockdown" else 0.0)
                    rig["l_leg"].rotation_euler = (swing, 0.0, 0.0)
                    rig["r_leg"].rotation_euler = (-swing, 0.0, 0.0)
                    rig["l_leg"].keyframe_insert(data_path="rotation_euler", frame=f)
                    rig["r_leg"].keyframe_insert(data_path="rotation_euler", frame=f)

                    recoil = 0.16 * abs(math.sin(sim_t * 32.0)) if firing else 0.0
                    r_rot = [recoil, 0.0, 0.0]
                    l_rot = [0.0, 0.0, 0.0]
                    if cc_tag == "blind":
                        l_rot = [1.45, 0.0, -0.45]
                    elif pose_tag == "throw":
                        r_rot = [1.85 - 1.2 * ((sim_t * 2.4) % 1.0), 0.0, 0.15]
                    elif pose_tag == "bow_draw":
                        l_rot = [1.35, 0.0, 0.0]; r_rot = [1.18, 0.0, -0.32]
                    elif pose_tag == "launcher":
                        l_rot = [1.05, 0.0, 0.0]; r_rot = [1.15, 0.0, 0.0]
                    elif pose_tag == "inspect_red":
                        l_rot = [1.22, 0.0, 0.25]; r_rot = [1.18, 0.0, -0.25]
                    elif pose_tag in ("left_cannon", "point_drone") or healing:
                        l_rot = [1.28, 0.0, 0.0]
                    rig["r_arm"].rotation_euler = tuple(r_rot)
                    rig["l_arm"].rotation_euler = tuple(l_rot)
                    rig["r_arm"].keyframe_insert(data_path="rotation_euler", frame=f)
                    rig["l_arm"].keyframe_insert(data_path="rotation_euler", frame=f)

                # Muzzle Flash + Dynamic Light + Emissive Bullet Tracer keyframes
                fl_on = firing and (int(sim_t * 24) % 2 == 0)
                rig["flash"].hide_render = not fl_on
                rig["flash"].scale = (1.0, 1.0, 1.0) if fl_on else (0.001, 0.001, 0.001)
                rig["flash"].keyframe_insert(data_path="hide_render", frame=f)
                rig["flash"].keyframe_insert(data_path="scale", frame=f)
                rig["flash_light"].data.energy = 160.0 if fl_on else 0.0
                rig["flash_light"].data.keyframe_insert(data_path="energy", frame=f)

                if firing:
                    rad_dir = -float(a0["yaw"])
                    t_start = (wx + math.cos(rad_dir) * 1.2, wy + math.sin(rad_dir) * 1.2, wz + 1.35)
                    travel = ((sim_t * 38.0) % 18.0) + 1.5
                    rig["tracer"].location = (
                        t_start[0] + math.cos(rad_dir) * travel,
                        t_start[1] + math.sin(rad_dir) * travel,
                        t_start[2],
                    )
                    rig["tracer"].rotation_euler = (math.pi / 2.0, 0.0, rad_dir - math.pi / 2.0)
                else:
                    rig["tracer"].location = (0.0, 0.0, -55.0)
                rig["tracer"].keyframe_insert(data_path="location", frame=f)
                rig["tracer"].keyframe_insert(data_path="rotation_euler", frame=f)

                if aid == target_id:
                    eye_h = 1.32 if is_crouch else 1.58
                    target_pos = (wx, wy, (pz if alive else 0.0) + eye_h)
                    target_yaw = -float(a0["yaw"])
                    target_firing = firing
                    target_lean = lean_val
                    if pose_tag == "inspect_red":
                        target_inspecting = True

            # Animate 14 Haavk Guard Squad PvE AI Soldiers across 1F, 2F & 4F
            m1_npc = {n["id"]: n for n in (f1.get("npcs") or []) if isinstance(n, dict)}
            for n0 in (f0.get("npcs") or []):
                if not isinstance(n0, dict):
                    continue
                nrig = npc_rigs.get(n0["id"])
                if not nrig:
                    continue
                n1 = m1_npc.get(n0["id"], n0)
                nalive = n0.get("alive", True)
                npx = n0["x"] + (n1["x"] - n0["x"]) * alpha
                npy = n0["y"] + (n1["y"] - n0["y"]) * alpha
                npz = resolve_sim_z_on_map(npx, npy, float(n0.get("z", 0.0)), already_grounded=is_grounded_rep)
                nwx, nwy, nwz = map_xy_to_blender(npx, npy, npz if nalive else -48.0, px_per_m)
                nrig["root"].location = (nwx, nwy, nwz)
                nrig["root"].rotation_euler = (0.0, 0.0, -float(n0.get("yaw", 0.0)) - math.pi / 2.0)
                nrig["root"].keyframe_insert(data_path="location", frame=f)
                nrig["root"].keyframe_insert(data_path="rotation_euler", frame=f)

            # Boss Desmoulins + Shielded Battle Tanks + M700 Red Sniper Laser (handles both int tank count and dict list!)
            boss_st = f0.get("boss") or {}
            g_lm = lms.get("poi_garden", {"x": 686.0, "y": 875.0})
            bx_px = float(boss_st.get("x", g_lm["x"]))
            by_px = float(boss_st.get("y", g_lm["y"]))
            bz_ground = resolve_sim_z_on_map(bx_px, by_px, 0.0)
            bx, by, bz = map_xy_to_blender(bx_px, by_px, bz_ground, px_per_m)
            boss_alive = bool(boss_st.get("alive"))
            vfx_pool["boss"].location = (bx, by, bz)
            vfx_pool["boss"].hide_render = not boss_alive
            vfx_pool["boss"].hide_viewport = not boss_alive
            if boss_alive:
                orient_cylinder_between(vfx_pool["boss_laser"], (bx, by, bz + 1.45), (target_pos[0], target_pos[1], target_pos[2] - 0.2))
            vfx_pool["boss_laser"].hide_render = not boss_alive
            vfx_pool["boss_laser"].hide_viewport = not boss_alive
            for kp in ("location", "hide_render", "hide_viewport"):
                vfx_pool["boss"].keyframe_insert(data_path=kp, frame=f)
                vfx_pool["boss_laser"].keyframe_insert(data_path=kp, frame=f)
            vfx_pool["boss_laser"].keyframe_insert(data_path="rotation_euler", frame=f)
            vfx_pool["boss_laser"].keyframe_insert(data_path="scale", frame=f)

            raw_tanks = boss_st.get("tanks", 0)
            for ti, t_obj in enumerate(vfx_pool["tanks"]):
                tk_alive = False
                if isinstance(raw_tanks, int):
                    tk_alive = boss_alive and (ti < raw_tanks)
                    ang_tk = sim_t * (0.45 if ti == 0 else -0.45) + ti * math.pi
                    tx, ty, _ = map_xy_to_blender(bx_px + math.cos(ang_tk) * 24.0, by_px + math.sin(ang_tk) * 20.0, 0.0, px_per_m)
                elif isinstance(raw_tanks, list) and ti < len(raw_tanks) and raw_tanks[ti].get("alive", True):
                    tk_alive = boss_alive
                    tx, ty, _ = map_xy_to_blender(raw_tanks[ti]["x"], raw_tanks[ti]["y"], 0.0, px_per_m)
                else:
                    tx, ty = bx, by
                t_obj.location = (tx, ty, bz_ground)
                t_obj.hide_render = not tk_alive
                t_obj.hide_viewport = not tk_alive
                for kp in ("location", "hide_render", "hide_viewport"):
                    t_obj.keyframe_insert(data_path=kp, frame=f)

            # Materialized 3D Operator Skill VFX (`cements`, `smokes`, `fires`, `strikes` & all 16 `skills` grounded to real 3D floors!)
            cements = f0.get("cements") or []
            for ci, c_obj in enumerate(vfx_pool["cements"]):
                if ci < len(cements):
                    cz_g = resolve_sim_z_on_map(cements[ci]["x"], cements[ci]["y"], cements[ci].get("z", 0.0), already_grounded=is_grounded_rep)
                    cx, cy, cz = map_xy_to_blender(cements[ci]["x"], cements[ci]["y"], cz_g, px_per_m)
                    c_obj.location = (cx, cy, cz + 0.88)
                    c_obj.rotation_euler = (0.0, 0.0, -float(cements[ci].get("yaw", 0.0)))
                else:
                    c_obj.location = (0, 0, -55)
                c_obj.keyframe_insert(data_path="location", frame=f)
                c_obj.keyframe_insert(data_path="rotation_euler", frame=f)

            # Reset transient VFX off-stage before populating active skills for this frame
            for sh_o in vfx_pool["armor_shards"]: sh_o.location = (0, 0, -55)
            for rst_k in ("blast_ball", "volt_dome", "scan_ring", "missile", "fire_disc", "knockdown_ring", "flash_burst", "knife_beam", "rotor_disc", "strike_pillar", "red_pillar"):
                vfx_pool[rst_k].location = (0, 0, -55)
            vfx_pool["blast_light"].data.energy = 0.0
            vfx_pool["fire_light"].data.energy = 0.0
            for sb in vfx_pool["scan_beams"]:
                sb.location = (0, 0, -55)
            for sm in vfx_pool["smokes"]:
                sm.location = (0, 0, -55)

            # Grounded Volumetric Smokes (`f0.smokes`)
            for si_m, sm_d in enumerate((f0.get("smokes") or [])[:len(vfx_pool["smokes"])]):
                sz_g = resolve_sim_z_on_map(sm_d["x"], sm_d["y"], sm_d.get("z", 0.0), already_grounded=is_grounded_rep)
                sx_m, sy_m, _ = map_xy_to_blender(sm_d["x"], sm_d["y"], sz_g, px_per_m)
                vfx_pool["smokes"][si_m].location = (sx_m, sy_m, sz_g + 1.85)

            # Grounded Uluru Incendiary Fire Sea (`f0.fires`)
            fires_list = f0.get("fires") or []
            if fires_list:
                fz0 = fires_list[0]
                fzg = resolve_sim_z_on_map(fz0["x"], fz0["y"], fz0.get("z", 0.0), already_grounded=is_grounded_rep)
                fx_m, fy_m, _ = map_xy_to_blender(fz0["x"], fz0["y"], fzg, px_per_m)
                vfx_pool["fire_disc"].location = (fx_m, fy_m, fzg + 0.14)
                fpulse = 0.92 + 0.18 * abs(math.sin(sim_t * 9.0))
                vfx_pool["fire_disc"].scale = (fpulse, fpulse, 1.0)
                vfx_pool["fire_light"].location = (fx_m, fy_m, fzg + 1.6)
                vfx_pool["fire_light"].data.energy = 1800.0

            # Grounded Boss Yellow-Smoke Missile Target Pillar (`f0.strikes`)
            strikes_list = f0.get("strikes") or []
            if strikes_list:
                ys0 = strikes_list[0]
                yzg = resolve_sim_z_on_map(ys0["x"], ys0["y"], ys0.get("z", 0.0), already_grounded=is_grounded_rep)
                yx_m, yy_m, _ = map_xy_to_blender(ys0["x"], ys0["y"], yzg, px_per_m)
                vfx_pool["strike_pillar"].location = (yx_m, yy_m, yzg + 5.0)

            for sk in (f0.get("skills") or []):
                k = sk.get("k", "")
                if k in ("vyron_bomb", "dwolf_cannon", "haavk_rpg", "haavk_grenade", "haavk_flame", "uluru_incendiary") and sk.get("x2") is not None:
                    ez_g = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", sk.get("z", 0.0)), already_grounded=is_grounded_rep)
                    ex, ey, ez = map_xy_to_blender(sk["x2"], sk["y2"], ez_g, px_per_m)
                    pulse = 1.4 + 2.2 * abs(math.sin(sim_t * 4.5))
                    vfx_pool["blast_ball"].location = (ex, ey, ez + 1.15)
                    vfx_pool["blast_ball"].scale = (pulse, pulse, pulse)
                    vfx_pool["blast_light"].location = (ex, ey, ez + 2.0)
                    vfx_pool["blast_light"].data.energy = 2400.0
                elif k == "vyron_knockdown" and sk.get("x2") is not None:
                    kz_g = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", sk.get("z", 0.0)), already_grounded=is_grounded_rep)
                    kx, ky, kz = map_xy_to_blender(sk["x2"], sk["y2"], kz_g, px_per_m)
                    kw_sc = 0.8 + ((sim_t * 3.5) % 1.0) * 2.4
                    vfx_pool["knockdown_ring"].location = (kx, ky, kz + 0.35)
                    vfx_pool["knockdown_ring"].scale = (kw_sc, kw_sc, 1.0)
                elif k == "hackclaw_flash" and sk.get("x2") is not None:
                    flz_g = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", sk.get("z", 0.0)), already_grounded=is_grounded_rep)
                    flx, fly, flz = map_xy_to_blender(sk["x2"], sk["y2"], flz_g, px_per_m)
                    fsc = 0.9 + 0.9 * abs(math.sin(sim_t * 12.0))
                    vfx_pool["flash_burst"].location = (flx, fly, flz + 1.55)
                    vfx_pool["flash_burst"].scale = (fsc, fsc, fsc)
                elif k == "hackclaw_knife" and sk.get("x1") is not None and sk.get("x2") is not None:
                    z1_k = resolve_sim_z_on_map(sk["x1"], sk["y1"], sk.get("z1", 0.0), already_grounded=is_grounded_rep)
                    z2_k = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", 0.0), already_grounded=is_grounded_rep)
                    p1_k = map_xy_to_blender(sk["x1"], sk["y1"], z1_k + 1.38, px_per_m)
                    p2_k = map_xy_to_blender(sk["x2"], sk["y2"], z2_k + 1.25, px_per_m)
                    orient_cylinder_between(vfx_pool["knife_beam"], p1_k, p2_k)
                elif k == "nox_blade" and sk.get("x1") is not None and sk.get("x2") is not None:
                    frac_n = (sim_t * 1.1) % 1.0
                    nx_p = sk["x1"] + (sk["x2"] - sk["x1"]) * frac_n
                    ny_p = sk["y1"] + (sk["y2"] - sk["y1"]) * frac_n
                    z1_n = resolve_sim_z_on_map(sk["x1"], sk["y1"], sk.get("z1", 0.0), already_grounded=is_grounded_rep)
                    z2_n = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", 0.0), already_grounded=is_grounded_rep)
                    nz_i = z1_n * (1.0 - frac_n) + z2_n * frac_n + 1.35 + math.sin(frac_n * math.pi) * 0.8
                    nwx, nwy, _ = map_xy_to_blender(nx_p, ny_p, nz_i, px_per_m)
                    vfx_pool["rotor_disc"].location = (nwx, nwy, nz_i)
                    vfx_pool["rotor_disc"].rotation_euler = (0.15, 0.0, sim_t * 22.0)
                elif k == "luna_volt" and sk.get("x2") is not None:
                    vz_g = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", sk.get("z", 0.0)), already_grounded=is_grounded_rep)
                    vx, vy, vz = map_xy_to_blender(sk["x2"], sk["y2"], vz_g, px_per_m)
                    vfx_pool["volt_dome"].location = (vx, vy, vz + 1.35)
                elif k in ("hackclaw_scan", "luna_recon") and sk.get("x") is not None:
                    sz_g = resolve_sim_z_on_map(sk["x"], sk["y"], sk.get("z", 0.0), already_grounded=is_grounded_rep)
                    sx, sy, sz = map_xy_to_blender(sk["x"], sk["y"], sz_g, px_per_m)
                    rad_s = 3.0 + ((sim_t * 9.0) % 18.0)
                    vfx_pool["scan_ring"].location = (sx, sy, sz + 0.45)
                    vfx_pool["scan_ring"].scale = (rad_s, rad_s, 1.0)
                    for bi, tgt in enumerate((sk.get("targets") or [])[:2]):
                        tz_g = resolve_sim_z_on_map(tgt[0], tgt[1], tgt[2] if len(tgt) > 2 else 0.0, already_grounded=is_grounded_rep)
                        tx, ty, tz = map_xy_to_blender(tgt[0], tgt[1], tz_g, px_per_m)
                        orient_cylinder_between(vfx_pool["scan_beams"][bi], (sx, sy, sz + 1.3), (tx, ty, tz + 1.2))
                elif k == "uluru_missile" and sk.get("x1") is not None and sk.get("x2") is not None:
                    frac = (sim_t * 0.7) % 1.0
                    mx_p = sk["x1"] + (sk["x2"] - sk["x1"]) * frac
                    my_p = sk["y1"] + (sk["y2"] - sk["y1"]) * frac
                    z1_m = resolve_sim_z_on_map(sk["x1"], sk["y1"], sk.get("z1", 0.0), already_grounded=is_grounded_rep)
                    z2_m = resolve_sim_z_on_map(sk["x2"], sk["y2"], sk.get("z2", 0.0), already_grounded=is_grounded_rep)
                    arc_z = z1_m * (1.0 - frac) + z2_m * frac + 1.5 + math.sin(frac * math.pi) * 8.2
                    mx, my, mz = map_xy_to_blender(mx_p, my_p, arc_z, px_per_m)
                    vfx_pool["missile"].location = (mx, my, mz)
                elif k == "armor_break" and sk.get("x") is not None:
                    abz_g = resolve_sim_z_on_map(sk["x"], sk["y"], sk.get("z", 0.0), already_grounded=is_grounded_rep)
                    abx, aby, _ = map_xy_to_blender(sk["x"], sk["y"], abz_g, px_per_m)
                    burst_r = 0.35 + ((sim_t * 2.4) % 1.0) * 1.45
                    for si_b, sh_o in enumerate(vfx_pool["armor_shards"]):
                        ang_b = si_b * (math.pi / 3.0) + sim_t * 5.0
                        sh_o.location = (abx + math.cos(ang_b) * burst_r, aby + math.sin(ang_b) * burst_r, abz_g + 1.25 + math.sin(si_b + sim_t * 6.0) * 0.32)
                        sh_o.rotation_euler = (sim_t * 8.0, ang_b, sim_t * 6.0)
                elif k == "red_inspect" and sk.get("x") is not None:
                    riz_g = resolve_sim_z_on_map(sk["x"], sk["y"], sk.get("z", 0.0), already_grounded=is_grounded_rep)
                    rix, riy, _ = map_xy_to_blender(sk["x"], sk["y"], riz_g, px_per_m)
                    vfx_pool["red_pillar"].location = (rix, riy, riz_g + 2.75)
                elif k == "stinger_heal" and sk.get("x") is not None and not f0.get("smokes"):
                    smz_g = resolve_sim_z_on_map(sk["x"], sk["y"], sk.get("z", 0.0), already_grounded=is_grounded_rep)
                    smx, smy, smz = map_xy_to_blender(sk["x"], sk["y"], smz_g, px_per_m)
                    vfx_pool["smokes"][0].location = (smx, smy, smz + 1.5)

            for v_obj in [
                vfx_pool["blast_ball"], vfx_pool["volt_dome"], vfx_pool["scan_ring"], vfx_pool["missile"],
                vfx_pool["fire_disc"], vfx_pool["knockdown_ring"], vfx_pool["flash_burst"],
                vfx_pool["rotor_disc"], vfx_pool["strike_pillar"], vfx_pool["red_pillar"]
            ] + vfx_pool["smokes"] + vfx_pool["armor_shards"]:
                v_obj.keyframe_insert(data_path="location", frame=f)
                v_obj.keyframe_insert(data_path="scale", frame=f)
            vfx_pool["rotor_disc"].keyframe_insert(data_path="rotation_euler", frame=f)
            for sb in vfx_pool["scan_beams"] + [vfx_pool["knife_beam"]]:
                sb.keyframe_insert(data_path="location", frame=f)
                sb.keyframe_insert(data_path="rotation_euler", frame=f)
                sb.keyframe_insert(data_path="scale", frame=f)
            for l_k in ("blast_light", "fire_light"):
                vfx_pool[l_k].keyframe_insert(data_path="location", frame=f)
                vfx_pool[l_k].data.keyframe_insert(data_path="energy", frame=f)

            # Ascension Rocket Ignition & Liftoff Animation (driven dynamically by `asc.st == "launch_countdown"` & `tm <= 12s`!)
            rocket_lift_z = rk_pad_z
            if rocket_root:
                plume_obj = bpy.data.objects.get("Rocket_ExhaustPlume")
                plume_l = bpy.data.objects.get("Rocket_IgnitionLight")
                asc_st = f0.get("asc") or {}
                asc_tm = float(asc_st.get("tm", 60.0)) + (float((f1.get("asc") or asc_st).get("tm", 60.0)) - float(asc_st.get("tm", 60.0))) * alpha
                if asc_st.get("st") == "launch_countdown" and asc_tm <= 12.0:
                    dt_lift = max(0.0, 12.0 - asc_tm)
                    rocket_lift_z = rk_pad_z + 1.35 * (dt_lift ** 2.05)
                    if plume_obj:
                        plume_obj.scale = (1.0, 1.0, 1.1 + 0.25 * math.sin(sim_t * 25.0))
                    if plume_l:
                        plume_l.data.energy = 18000.0
                else:
                    if plume_obj:
                        plume_obj.scale = (0.001, 0.001, 0.001)
                    if plume_l:
                        plume_l.data.energy = 0.0
                rocket_root.location = (rocket_xy[0], rocket_xy[1], rocket_lift_z)
                rocket_root.keyframe_insert(data_path="location", frame=f)
                if plume_obj:
                    plume_obj.keyframe_insert(data_path="scale", frame=f)
                if plume_l:
                    plume_l.data.keyframe_insert(data_path="energy", frame=f)

            # Camera Placement & Pro Broadcast Framing
            dof_focus.location = (target_pos[0], target_pos[1], target_pos[2] - 0.15)
            dof_focus.keyframe_insert(data_path="location", frame=f)

            if mode == "1p":
                breath = math.sin(sim_t * 2.6) * 0.008 + math.sin(sim_t * 9.5) * 0.016
                kick = (0.045 * abs(math.sin(sim_t * 36.0))) if target_firing else 0.0
                cam_obj.location = (
                    target_pos[0] + math.cos(target_yaw) * (0.22 - kick),
                    target_pos[1] + math.sin(target_yaw) * (0.22 - kick),
                    target_pos[2] + breath,
                )
                look_at = mathutils.Vector((
                    target_pos[0] + math.cos(target_yaw) * 26.0,
                    target_pos[1] + math.sin(target_yaw) * 26.0,
                    target_pos[2] - 0.08 + kick * 0.8,
                ))
                if vm_1p:
                    tr_obj = bpy.data.objects.get(vm_1p.get("trophy_name", ""))
                    if target_inspecting:
                        vm_1p.location = (0.11, -0.22, -0.34)
                        vm_1p.rotation_euler = (-0.34, 0.18, 0.0)
                        if tr_obj:
                            tr_obj.location = (-0.035, -0.015 + math.sin(sim_t * 3.2) * 0.012, -0.36)
                            tr_obj.rotation_euler = (0.22 * math.sin(sim_t * 2.0), sim_t * 2.4, 0.12)
                    else:
                        vm_1p.location = (0.002 if target_firing else 0.055, -0.056 if target_firing else -0.105, -0.30 + kick * 0.45)
                        vm_1p.rotation_euler = (kick * 0.6, math.sin(sim_t * 3.1) * 0.012 - target_lean * 0.14, 0.0)
                        if tr_obj:
                            tr_obj.location = (-0.05, -0.52, -0.38)
                            tr_obj.rotation_euler = (0.0, 0.0, 0.0)
                    vm_1p.keyframe_insert(data_path="location", frame=f)
                    vm_1p.keyframe_insert(data_path="rotation_euler", frame=f)
                    if tr_obj:
                        tr_obj.keyframe_insert(data_path="location", frame=f)
                        tr_obj.keyframe_insert(data_path="rotation_euler", frame=f)
            elif mode == "rocket_cinematic":
                cam_obj.location = (rocket_xy[0] + 34.0, rocket_xy[1] - 32.0, rk_pad_z + 2.5)
                look_at = mathutils.Vector((rocket_xy[0], rocket_xy[1], rocket_lift_z + 15.0))
            elif mode == "free_spline":
                base_ang = -0.55 if shot.get("zone") == "launch_bridge" else 0.65
                angle = base_ang + (f - start_f) * 0.008
                rad_d = 20.0 if shot.get("zone") == "launch_bridge" else 26.0
                h_d = 11.5 if shot.get("zone") == "launch_bridge" else 17.5
                cam_obj.location = (
                    target_pos[0] + math.cos(angle) * rad_d,
                    target_pos[1] + math.sin(angle) * rad_d,
                    target_pos[2] + h_d,
                )
                look_at = mathutils.Vector((target_pos[0], target_pos[1], target_pos[2] - 0.4))
            else:
                des_cam = mathutils.Vector((
                    target_pos[0] - math.cos(target_yaw) * 4.2 + math.sin(target_yaw) * 1.05,
                    target_pos[1] - math.sin(target_yaw) * 4.2 - math.cos(target_yaw) * 1.05,
                    target_pos[2] + 0.88,
                ))
                if REAL_ELEV_CACHE.get("active"):
                    chest = mathutils.Vector((target_pos[0], target_pos[1], target_pos[2] - 0.22))
                    ray_vec = des_cam - chest
                    ray_len = ray_vec.length
                    if ray_len > 0.5:
                        try:
                            deps = bpy.context.evaluated_depsgraph_get()
                            hit, hit_loc, _, _, hit_obj, _ = scene.ray_cast(deps, chest, ray_vec.normalized(), distance=ray_len)
                            if hit and hit_obj and (hit_obj.get("is_map_geometry") or (hit_obj.parent and hit_obj.parent.get("is_map_geometry"))):
                                safe_d = max(0.22, min(ray_len, (hit_loc - chest).length - 0.34))
                                des_cam = chest + ray_vec.normalized() * safe_d
                                if safe_d < 0.95:
                                    des_cam.z += (0.95 - safe_d) * 0.42
                        except Exception:
                            pass
                cam_obj.location = (des_cam.x, des_cam.y, des_cam.z)
                look_at = mathutils.Vector((
                    target_pos[0] + math.cos(target_yaw) * 9.5,
                    target_pos[1] + math.sin(target_yaw) * 9.5,
                    target_pos[2] - 0.18,
                ))

            direction = look_at - mathutils.Vector(cam_obj.location)
            cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
            cam_obj.keyframe_insert(data_path="location", frame=f)
            cam_obj.keyframe_insert(data_path="rotation_euler", frame=f)

        shot_ranges.append((sid, start_f, end_f, shot.get("zone", "core_five_rooms"), cam_obj))
        cursor_frame = end_f + 1

    # Bind GLB Skeletal NLA State Machines across the assembled timeline
    for aid, rig in rigs.items():
        if rig.get("is_glb"):
            bind_glb_nla_state_machine(rig, state_history.get(aid, []))

    # Prevent Cycles Motion Blur ghost streaks across shot cut boundaries by setting CONSTANT hold on last frame of each shot!
    cut_end_frames = {ef for _, _, ef, _, _ in shot_ranges}
    for act in bpy.data.actions:
        fcurves = getattr(act, "fcurves", None)
        if not fcurves:
            continue
        for fc in fcurves:
            is_vis = "hide_" in fc.data_path
            for kp in fc.keyframe_points:
                if is_vis or int(round(kp.co[0])) in cut_end_frames:
                    kp.interpolation = "CONSTANT"

    scene.frame_start = 1
    scene.frame_end = max(1, cursor_frame - 1)
    if shot_ranges:
        scene.camera = shot_ranges[0][4]

    if args.save_blend:
        save_abs = os.path.abspath(args.save_blend)
        os.makedirs(os.path.dirname(save_abs), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=save_abs)
        print(f"[DeltaSim Blender v3.0] Saved complete .blend project to: {save_abs}")

    if args.render:
        os.makedirs(args.out_dir, exist_ok=True)
        if args.format.upper() == "FFMPEG":
            scene.render.image_settings.file_format = "FFMPEG"
            scene.render.ffmpeg.format = "MPEG4"
            scene.render.ffmpeg.codec = "H264"
            scene.render.ffmpeg.constant_rate_factor = "HIGH"
        else:
            scene.render.image_settings.file_format = "PNG"

        for sid, sf, ef, zone, cam_obj in shot_ranges:
            cull_names = set(ZONE_CULL_MAP.get(zone, []))
            for col_c in bpy.data.collections:
                col_c.hide_render = col_c.name in cull_names
            scene.camera = cam_obj
            scene.frame_start = sf
            scene.frame_end = ef
            if args.format.upper() == "FFMPEG":
                scene.render.filepath = os.path.join(args.out_dir, f"{sid}.mp4")
            else:
                scene.render.filepath = os.path.join(args.out_dir, f"{sid}_####")
            print(f"[DeltaSim Blender v3.0] Rendering Shot {sid} (frames {sf}..{ef}) -> {scene.render.filepath}")
            try:
                bpy.ops.render.render(animation=True)
            except RuntimeError as render_err:
                if "Denois" in str(render_err) or "denois" in str(render_err):
                    print(f"[DeltaSim Blender] Denoiser unavailable ({render_err}); retrying cleanly with use_denoising=False...")
                    scene.cycles.use_denoising = False
                    bpy.ops.render.render(animation=True)
                else:
                    raise


def parse_cli_args(argv):
    root_d = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    def_rep = os.path.join(root_d, "replays", "gemini_7p_trial_replay.json")
    def_edl = os.path.join(root_d, "replays", "gemini_7p_pro_edl.json")
    def_map = os.path.join(root_d, "data", "space_city_map_data.json")

    ap = argparse.ArgumentParser(description="DeltaSim v3.4 Blender 4.x/5.x Proxy-to-HighRes EDL Importer & Render Pipeline")
    ap.add_argument("--replay", default=def_rep, help="Path to replay.json (default: replays/gemini_7p_trial_replay.json)")
    ap.add_argument("--edl", default=def_edl, help="Path to EDL json (default: replays/gemini_7p_pro_edl.json)")
    ap.add_argument("--map-data", default=def_map, help="Path to space_city_map_data.json")
    ap.add_argument("--models-dir", "--models", dest="models_dir", default="", help="Directory holding high-res .blend map & operator skins (default: <repo>/models)")
    ap.add_argument("--base-map", default="", help="Aerial ground texture image (default: <repo>/data/space_city_base.jpg)")
    ap.add_argument("--save-blend", "--save", dest="save_blend", default="", help="Save assembled .blend file (e.g. renders/space_city_v34.blend)")
    ap.add_argument("--map-scale", type=float, default=0.0, help="Optional manual uniform scale override for external high-res .blend map")
    ap.add_argument("--map-offset", default="", help="Optional manual x,y,z meter offset override for external high-res .blend map")
    ap.add_argument("--map-rot-z", type=float, default=0.0, help="Optional manual Z rotation (degrees) for external high-res .blend map")
    ap.add_argument("--map-flip-y", action="store_true", help="Mirror Y axis for raw UE4 left-handed map exports")
    ap.add_argument("--engine", default="CYCLES", help="Render engine: CYCLES | BLENDER_EEVEE_NEXT | EEVEE")
    ap.add_argument("--samples", type=int, default=64, help="Render samples per frame (default: 64)")
    ap.add_argument("--res", default="1920x1080", help="Output resolution WxH (default: 1920x1080)")
    ap.add_argument("--fps", type=int, default=0, help="Override FPS (0 = use EDL fps, typically 60)")
    ap.add_argument("--shot", default="", help="Render only specific shot ID(s), comma-separated (great for 10s lighting test!)")
    ap.add_argument("--format", default="PNG", choices=["PNG", "FFMPEG", "png", "ffmpeg"], help="Output PNG frame sequence or FFMPEG mp4 per shot")
    ap.add_argument("--out-dir", default="renders", help="Output directory for rendered frames/clips")
    ap.add_argument("--render", action="store_true", help="Execute offline batch render across EDL shots")
    return ap.parse_args(argv)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    args = parse_cli_args(argv)

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    models_dir = os.path.abspath(args.models_dir) if args.models_dir else os.path.join(root_dir, "models")
    base_map_img = os.path.abspath(args.base_map) if args.base_map else os.path.join(root_dir, "data", "space_city_base.jpg")

    if bpy is None:
        print(
            "[DeltaSim Blender v3.0] CLI validated outside Blender.\n"
            "Run inside Blender 4.x / 5.x:\n"
            f"  blender -b -P tools/blender_import_edl.py -- --replay {args.replay} --edl {args.edl} "
            f"--map-data {args.map_data} --models-dir {models_dir} --save-blend renders/space_city_pro.blend --render"
        )
        return

    replay = json.load(open(args.replay, encoding="utf-8"))
    edl = json.load(open(args.edl, encoding="utf-8"))
    map_data = json.load(open(args.map_data, encoding="utf-8"))
    build_edl_timeline(replay, edl, map_data, models_dir, base_map_img, args)


if __name__ == "__main__":
    main()
