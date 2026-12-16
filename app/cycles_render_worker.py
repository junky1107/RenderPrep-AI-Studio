"""Blender 4.5 worker. Invoked as: blender -b --python this_file.py -- request.json"""

import json
import math
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))
from app.material_lighting import rotate_light_position


SHADER_BALL_GLB = Path(__file__).resolve().parent / "static" / "libs" / "USDShaderBall.glb"


def args_after_separator():
    if "--" not in sys.argv:
        raise RuntimeError("Missing request JSON argument")
    return sys.argv[sys.argv.index("--") + 1:]


def choose_cycles_device(scene):
    preferences = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            preferences.compute_device_type = backend
            preferences.get_devices()
            devices = list(preferences.devices)
            gpu_devices = [device for device in devices if device.type != "CPU"]
            if not gpu_devices:
                continue
            for device in devices:
                device.use = device.type != "CPU"
            scene.cycles.device = "GPU"
            names = list(dict.fromkeys(device.name for device in gpu_devices))
            return "GPU", ", ".join(names), []
        except Exception:
            continue
    scene.cycles.device = "CPU"
    return "CPU", "CPU fallback (không tìm thấy GPU tương thích)", [
        "Không phát hiện được backend Cycles GPU tương thích; render chạy trên CPU."
    ]


def load_image(path, label, warnings):
    if not path:
        return None
    try:
        # Color interpretation is an image datablock setting in Blender. Load
        # role-specific copies so the same file can safely serve (for example)
        # as both sRGB base color and Non-Color height without mutation leaks.
        image = bpy.data.images.load(path, check_existing=False)
        image.name = label
        return image
    except Exception as exc:
        warnings.append("Không tải được map %s: %s" % (label, exc))
        return None


def image_node(nodes, image, name, color_space="non_color", warnings=None, interpolation="Linear"):
    if image is None:
        return None
    node = nodes.new("ShaderNodeTexImage")
    node.name = name
    node.label = name
    node.image = image
    node.interpolation = interpolation
    node.extension = "REPEAT"
    colorspace_names = {
        "srgb": ("sRGB",),
        "linear": ("Linear Rec.709", "Linear"),
        "non_color": ("Non-Color",),
    }
    candidates = colorspace_names.get(color_space, ())
    try:
        available = image.colorspace_settings.bl_rna.properties["name"].enum_items.keys()
        selected = next((candidate for candidate in candidates if candidate in available), None)
        if selected is None:
            if warnings is not None:
                warnings.append("Color space '%s' is not available for %s; Blender default retained." % (color_space, name))
        else:
            image.colorspace_settings.name = selected
    except Exception as exc:
        if warnings is not None:
            warnings.append("Could not set color space for %s: %s" % (name, exc))
    return node


def make_uv_material(spec, image, bump_image, normal_image, noise_image, repeat_u, repeat_v, wall=False, rotation=0.0, geometry_role="material", warnings=None):
    warnings = warnings if warnings is not None else []
    name_suffix = "_Wall" if wall else ""
    material = bpy.data.materials.new((spec["name"] + name_suffix)[:120])
    material.diffuse_color = (0.45, 0.28, 0.16, 1.0)
    material.use_nodes = True
    if spec["noise_target"] == "displacement" and hasattr(material, "cycles"):
        try:
            material.cycles.displacement_method = "BUMP"
        except Exception:
            pass
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()

    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (820, 80)
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (560, 100)
    principled.inputs["Roughness"].default_value = spec.get("cycles_roughness", spec["roughness"])
    principled.inputs["IOR"].default_value = spec["ior"]
    principled.inputs["Metallic"].default_value = spec["metalness"]
    principled.inputs["Coat Weight"].default_value = spec["clearcoat"]
    principled.inputs["Coat Roughness"].default_value = spec["clearcoat_rough"]
    transmission_socket = principled.inputs.get("Transmission Weight") or principled.inputs.get("Transmission")
    if transmission_socket:
        has_refraction_map = noise_image is not None and spec["noise_target"] == "refraction"
        transmission_socket.default_value = 0.0 if has_refraction_map else spec["refract_amount"]
    if "Alpha" in principled.inputs:
        principled.inputs["Alpha"].default_value = spec["opacity"]
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])

    coordinates = nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-1080, 200)
    uv_by_geometry = (spec.get("map_uv") or {}).get(geometry_role, {})
    warned_channels = set()

    def mapped_vector(role, y):
        uv = uv_by_geometry.get(role) or {
            "repeat_u": repeat_u * float(spec.get("tiling_u", 1.0)) / float(spec.get("texture_scale", 1.0)),
            "repeat_v": repeat_v * float(spec.get("tiling_v", 1.0)) / float(spec.get("texture_scale", 1.0)),
            "rotation_degrees": math.degrees(rotation) + float(spec.get("rotation_degrees", 0.0)),
            "crop_center_u": float(spec.get("uv_crop_center_u", 0.5)),
            "crop_center_v": float(spec.get("uv_crop_center_v", 0.5)),
            "crop_size_u": float(spec.get("uv_crop_size_u", 1.0)),
            "crop_size_v": float(spec.get("uv_crop_size_v", 1.0)),
            "uv_channel": 1,
        }
        channel = int(uv.get("uv_channel", 1))
        if channel != 1 and channel not in warned_channels:
            warned_channels.add(channel)
            warnings.append("UV channel %d requested for %s is not mapped to a named Blender UV layer; active UV channel 1 is used for this preview." % (channel, geometry_role))
        scale_u = float(uv["repeat_u"]) * float(uv["crop_size_u"])
        scale_v = float(uv["repeat_v"]) * float(uv["crop_size_v"])
        angle = math.radians(float(uv["rotation_degrees"]))
        cosine = math.cos(angle)
        sine = math.sin(angle)
        center_u = float(uv["crop_center_u"])
        center_v = float(uv["crop_center_v"])
        mapping = nodes.new("ShaderNodeMapping")
        mapping.label = "%s UV • ch %d" % (role, channel)
        mapping.location = (-820, y)
        mapping.inputs["Scale"].default_value = (scale_u, scale_v, 1.0)
        mapping.inputs["Rotation"].default_value[2] = angle
        mapping.inputs["Location"].default_value = (
            center_u - (cosine * scale_u * 0.5 - sine * scale_v * 0.5),
            center_v - (sine * scale_u * 0.5 + cosine * scale_v * 0.5),
            0.0,
        )
        links.new(coordinates.outputs["UV"], mapping.inputs["Vector"])
        return mapping.outputs["Vector"]

    colors = spec.get("map_color_space") or {}
    base_node = image_node(nodes, image, "Base Color • %s" % colors.get("base_color", "srgb"), colors.get("base_color", "srgb"), warnings)
    if base_node:
        base_node.location = (-560, 340)
        links.new(mapped_vector("base_color", 340), base_node.inputs["Vector"])
        multiply = nodes.new("ShaderNodeMixRGB")
        multiply.blend_type = "MULTIPLY"
        multiply.inputs["Fac"].default_value = 1.0
        multiply.inputs["Color2"].default_value = (spec["level"], spec["level"], spec["level"], 1.0)
        multiply.location = (-280, 340)
        links.new(base_node.outputs["Color"], multiply.inputs["Color1"])
        links.new(multiply.outputs["Color"], principled.inputs["Base Color"])

    height_image = bump_image if spec.get("bump_kind") != "normal" else None
    effective_normal_image = normal_image or (bump_image if spec.get("bump_kind") == "normal" else None)
    bump_node = image_node(
        nodes, height_image, "Bump / Height", colors.get("height", "non_color"), warnings,
        interpolation="Cubic",
    )
    normal_node = image_node(nodes, effective_normal_image, "Normal • Tangent Space", colors.get("normal", "non_color"), warnings)
    bump_normal_output = None
    if normal_node:
        normal_node.location = (-560, -190)
        links.new(mapped_vector("normal", -190), normal_node.inputs["Vector"])
        normal = nodes.new("ShaderNodeNormalMap")
        normal.location = (-270, -190)
        normal.inputs["Strength"].default_value = float(spec["bump_amount"]) * float(spec.get("normal_strength", 1.0))
        normal_color = normal_node.outputs["Color"]
        if spec.get("normal_convention") == "directx":
            try:
                separate = nodes.new("ShaderNodeSeparateColor")
                separate.mode = "RGB"
                separate.location = (-360, -260)
                invert_green = nodes.new("ShaderNodeMath")
                invert_green.operation = "SUBTRACT"
                invert_green.inputs[0].default_value = 1.0
                invert_green.location = (-170, -360)
                combine = nodes.new("ShaderNodeCombineColor")
                combine.mode = "RGB"
                combine.location = (-20, -220)
                links.new(normal_color, separate.inputs["Color"])
                links.new(separate.outputs["Green"], invert_green.inputs[1])
                links.new(separate.outputs["Red"], combine.inputs["Red"])
                links.new(invert_green.outputs["Value"], combine.inputs["Green"])
                links.new(separate.outputs["Blue"], combine.inputs["Blue"])
                normal_color = combine.outputs["Color"]
            except Exception as exc:
                warnings.append("Could not flip DirectX normal green channel: %s" % exc)
        links.new(normal_color, normal.inputs["Color"])
        bump_normal_output = normal.outputs["Normal"]
    if bump_node:
        bump_node.location = (-560, -20)
        links.new(mapped_vector("height", -20), bump_node.inputs["Vector"])
        height_scale = nodes.new("ShaderNodeMath")
        height_scale.operation = "MULTIPLY"
        height_scale.location = (-300, -20)
        height_scale.inputs[1].default_value = float(spec["bump_amount"]) * float(spec.get("height_amount", 1.0))
        links.new(bump_node.outputs["Color"], height_scale.inputs[0])
        bump = nodes.new("ShaderNodeBump")
        bump.location = (0, -30)
        bump.inputs["Strength"].default_value = 1.0
        bump.inputs["Distance"].default_value = (
            float(spec.get("bump_distance_mm", 0.8))
            * float(spec.get("cycles_height_distance_multiplier", 1.0))
            / 1000.0
        )
        links.new(height_scale.outputs["Value"], bump.inputs["Height"])
        if bump_normal_output:
            links.new(bump_normal_output, bump.inputs["Normal"])
        links.new(bump.outputs["Normal"], principled.inputs["Normal"])
    elif bump_normal_output:
        links.new(bump_normal_output, principled.inputs["Normal"])

    noise_node = image_node(nodes, noise_image, "Noise Map", colors.get("noise", "non_color"), warnings)
    if noise_node:
        noise_node.location = (-560, -340)
        links.new(mapped_vector("noise", -340), noise_node.inputs["Vector"])
        grayscale = nodes.new("ShaderNodeRGBToBW")
        grayscale.location = (-300, -340)
        links.new(noise_node.outputs["Color"], grayscale.inputs["Color"])
        target = spec["noise_target"]
        if target == "roughness":
            multiply = nodes.new("ShaderNodeMath")
            multiply.operation = "MULTIPLY"
            multiply.location = (-40, -340)
            multiply.inputs[1].default_value = spec["roughness"]
            links.new(grayscale.outputs["Val"], multiply.inputs[0])
            links.new(multiply.outputs["Value"], principled.inputs["Roughness"])
        elif target == "refraction" and "Transmission Weight" in principled.inputs:
            multiply = nodes.new("ShaderNodeMath")
            multiply.operation = "MULTIPLY"
            multiply.location = (-40, -340)
            multiply.inputs[1].default_value = spec["refract_amount"]
            links.new(grayscale.outputs["Val"], multiply.inputs[0])
            links.new(multiply.outputs["Value"], principled.inputs["Transmission Weight"])
        elif target == "refraction" and "Transmission" in principled.inputs:
            multiply = nodes.new("ShaderNodeMath")
            multiply.operation = "MULTIPLY"
            multiply.location = (-40, -340)
            multiply.inputs[1].default_value = spec["refract_amount"]
            links.new(grayscale.outputs["Val"], multiply.inputs[0])
            links.new(multiply.outputs["Value"], principled.inputs["Transmission"])
        elif target == "ior" and "IOR" in principled.inputs:
            map_range = nodes.new("ShaderNodeMapRange")
            map_range.location = (-270, -340)
            map_range.inputs["From Min"].default_value = 0.0
            map_range.inputs["From Max"].default_value = 1.0
            map_range.inputs["To Min"].default_value = 1.0
            map_range.inputs["To Max"].default_value = 3.0
            links.new(grayscale.outputs["Val"], map_range.inputs["Value"])
            links.new(map_range.outputs["Result"], principled.inputs["IOR"])
        elif target == "opacity" and "Alpha" in principled.inputs:
            multiply = nodes.new("ShaderNodeMath")
            multiply.operation = "MULTIPLY"
            multiply.location = (-40, -340)
            multiply.inputs[1].default_value = spec["opacity"]
            links.new(grayscale.outputs["Val"], multiply.inputs[0])
            links.new(multiply.outputs["Value"], principled.inputs["Alpha"])
        elif target == "displacement":
            displacement = nodes.new("ShaderNodeDisplacement")
            displacement.location = (300, -340)
            displacement.inputs["Scale"].default_value = 0.01
            links.new(noise_node.outputs["Color"], displacement.inputs["Height"])
            links.new(displacement.outputs["Displacement"], output.inputs["Displacement"])
        elif target not in ("none", "refraction"):
            pass

    return material


def smooth(obj):
    if obj.type == "MESH":
        for polygon in obj.data.polygons:
            polygon.use_smooth = True


def add_area_light(name, location, target, power, size, color, receiver_objects=None):
    light_data = bpy.data.lights.new(name, "AREA")
    light_data.energy = power
    light_data.shape = "DISK"
    light_data.size = size
    light_data.color = color
    light = bpy.data.objects.new(name, light_data)
    bpy.context.collection.objects.link(light)
    light.location = location
    direction = Vector(target) - light.location
    light.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    if receiver_objects is not None:
        receivers = [obj for obj in receiver_objects if obj is not None]
        receiver_collection = bpy.data.collections.new(name + " Receivers")
        bpy.context.scene.collection.children.link(receiver_collection)
        for receiver in receivers:
            receiver_collection.objects.link(receiver)
        light.light_linking.receiver_collection = receiver_collection
    return light


def orient_camera_y_up(camera, target):
    """Aim a Blender camera using the studio's Y-up coordinate system."""
    direction = Vector(target) - camera.location
    if direction.length_squared < 1e-12:
        raise ValueError("Camera position and target must differ.")
    direction.normalize()

    world_up = Vector((0.0, 1.0, 0.0))
    right = direction.cross(world_up)
    if right.length_squared < 1e-12:
        world_up = Vector((0.0, 0.0, 1.0))
        right = direction.cross(world_up)
    right.normalize()
    up = right.cross(direction).normalized()
    back = -direction
    camera.rotation_mode = "QUATERNION"
    camera.rotation_quaternion = Matrix((right, up, back)).transposed().to_quaternion()


def _linear_channel_from_srgb(value):
    value = value / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def make_fixed_shader_ball_material(name, srgb_hex, roughness, metallic, ior, clearcoat, clearcoat_roughness):
    """Build the constant core/base finishes used by the browser's USD shader ball."""
    color = tuple(_linear_channel_from_srgb((srgb_hex >> shift) & 0xFF) for shift in (16, 8, 0))
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.diffuse_color = (*color, 1.0)
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["IOR"].default_value = ior
    shader.inputs["Coat Weight"].default_value = clearcoat
    shader.inputs["Coat Roughness"].default_value = clearcoat_roughness
    return material


def import_shader_ball(material, warnings):
    """Use the same archviz GLB as the browser so the accurate preview has matching geometry."""
    if not SHADER_BALL_GLB.is_file():
        warnings.append("Thiếu USDShaderBall.glb; Cycles dùng mô hình quả cầu dự phòng.")
        return False
    before = set(bpy.data.objects)
    created_materials = []
    try:
        bpy.ops.import_scene.gltf(filepath=str(SHADER_BALL_GLB))
        imported = [obj for obj in bpy.context.scene.objects if obj not in before and obj.type == "MESH"]
        by_name = {obj.name: obj for obj in imported}
        required = {"base", "core", "material_surface", "sss_bars"}
        if not required.issubset(by_name):
            warnings.append("Shader Ball GLB thiếu mesh chuẩn; Cycles dùng mô hình quả cầu dự phòng.")
            for obj in imported:
                bpy.data.objects.remove(obj, do_unlink=True)
            return False

        bounds = [obj.matrix_world @ Vector(corner) for obj in imported for corner in obj.bound_box]
        minimum_y = min(point.y for point in bounds)
        maximum_y = max(point.y for point in bounds)
        height = maximum_y - minimum_y
        if height <= 1e-6:
            warnings.append("Shader Ball GLB có kích thước không hợp lệ; Cycles dùng mô hình quả cầu dự phòng.")
            for obj in imported:
                bpy.data.objects.remove(obj, do_unlink=True)
            return False

        core_material = make_fixed_shader_ball_material("Shader Ball Core", 0x111317, 0.06, 0.25, 1.65, 1.0, 0.04)
        created_materials.append(core_material)
        base_material = make_fixed_shader_ball_material("Shader Ball Base", 0x222834, 0.55, 0.08, 1.5, 0.0, 0.2)
        created_materials.append(base_material)
        assignments = {
            "base": base_material,
            "core": core_material,
            "material_surface": material,
            "sss_bars": material,
        }
        root = bpy.data.objects.new("Material Preview Shader Ball Root", None)
        bpy.context.collection.objects.link(root)
        for obj_name, obj in by_name.items():
            obj.parent = root
            obj.data.materials.clear()
            obj.data.materials.append(assignments[obj_name])
        scale = 0.72 / height
        root.location = (0.0, 0.85 - minimum_y * scale, 0.0)
        root.scale = (scale, scale, scale)
        return True
    except Exception as exc:
        warnings.append("Không nạp được Shader Ball GLB vào Cycles: %s" % exc)
        for obj in list(bpy.data.objects):
            if obj not in before:
                bpy.data.objects.remove(obj, do_unlink=True)
        for created_material in created_materials:
            if created_material.users == 0:
                bpy.data.materials.remove(created_material)
        return False


def create_product_ring_preview(wood_material, center, camera_yaw=0.0):
    """Create the 21006 orb shell with an inset front face and meridian wood grain."""
    radius = 0.48
    opening_radius = 0.205
    latitude_segments = 128
    longitude_segments = 256
    theta_start = math.asin(opening_radius / radius)
    theta_span = math.pi - theta_start
    vertices = []
    uv_coordinates = []
    faces = []

    for latitude_index in range(latitude_segments + 1):
        theta = theta_start + theta_span * latitude_index / latitude_segments
        sin_theta = math.sin(theta)
        cos_theta = math.cos(theta)
        for longitude_index in range(longitude_segments + 1):
            phi = math.pi / 2 + 2.0 * math.pi * longitude_index / longitude_segments
            x = radius * sin_theta * math.cos(phi)
            y = radius * sin_theta * math.sin(phi)
            z = radius * cos_theta
            vertices.append((x, y, z))
            # Bitmap V follows vertical meridians; the U seam stays on the hidden back.
            if longitude_index == 0:
                u = 0.0 if theta > math.pi / 2 else 0.5
            elif longitude_index == longitude_segments:
                u = 1.0 if theta > math.pi / 2 else 0.5
            else:
                u = math.atan2(x, z) / (2.0 * math.pi) + 0.5
            v = math.acos(max(-1.0, min(1.0, y / radius))) / math.pi
            uv_coordinates.append((u, v))

    row_width = longitude_segments + 1
    for latitude_index in range(latitude_segments):
        for longitude_index in range(longitude_segments):
            first = latitude_index * row_width + longitude_index
            next_latitude = first + row_width
            faces.append((first, next_latitude, next_latitude + 1, first + 1))

    mesh = bpy.data.meshes.new("Product Ring Shell Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update(calc_edges=True)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for polygon in mesh.polygons:
        polygon.use_smooth = True
        for loop_index in polygon.loop_indices:
            vertex_index = mesh.loops[loop_index].vertex_index
            uv_layer.data[loop_index].uv = uv_coordinates[vertex_index]

    shell = bpy.data.objects.new("Material Preview Product Ring", mesh)
    bpy.context.collection.objects.link(shell)
    shell.location = center
    shell.data.materials.append(wood_material)

    bpy.ops.mesh.primitive_torus_add(
        major_radius=opening_radius,
        minor_radius=0.025,
        major_segments=192,
        minor_segments=32,
        location=(center[0], center[1], center[2] + math.sqrt(radius ** 2 - opening_radius ** 2)),
    )
    bezel = bpy.context.object
    bezel.name = "Material Preview Product Ring Bezel"
    smooth(bezel)
    bezel.data.materials.append(wood_material)

    face_material = make_fixed_shader_ball_material(
        "Product Ring Center Face", 0xF3F3F1, 0.28, 0.0, 1.52, 0.18, 0.12
    )
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=96,
        radius=0.17,
        depth=0.026,
        location=(center[0], center[1], center[2] + 0.35),
    )
    face = bpy.context.object
    face.name = "Material Preview Product Ring Face"
    smooth(face)
    face.data.materials.append(face_material)
    root = bpy.data.objects.new("Material Preview Product Ring Root", None)
    bpy.context.collection.objects.link(root)
    root.location = center
    root.rotation_euler[1] = float(camera_yaw)
    shell.parent = root
    shell.location = (0.0, 0.0, 0.0)
    bezel.parent = root
    bezel.location = (0.0, 0.0, math.sqrt(radius ** 2 - opening_radius ** 2))
    face.parent = root
    face.location = (0.0, 0.0, 0.35)
    return shell, bezel, face


def build_scene(spec):
    warnings = []
    if float(spec.get("ior", 1.52)) < 1.0:
        warnings.append("IOR dưới 1 ít gặp với điện môi thông thường; giá trị vẫn được chuyển trực tiếp vào Cycles.")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for material in list(bpy.data.materials):
        bpy.data.materials.remove(material)

    base_image = load_image(spec["base_color"], "Studio Base Color", warnings)
    bump_image = load_image(spec["bump"], "Studio Bump", warnings)
    noise_image = load_image(spec["noise"], "Studio Noise", warnings)

    normal_image = load_image(spec.get("normal"), "Studio Normal", warnings)
    if noise_image is not None and spec["noise_target"] == "displacement":
        warnings.append("Displacement map được nối vào Cycles ở chế độ bump-only; dịch chuyển silhouette thật cần lưới chia mịn hơn.")
    scene_spec = spec.get("scene") or {}
    room_spec = scene_spec.get("room") or {}
    sphere_spec = scene_spec.get("sphere") or {}
    lights_spec = scene_spec.get("lights") or {}
    floor_y = float(room_spec.get("floor_y", 0.795))
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1.0
    room_repeat_u = float(room_spec.get("room_repeat_u", 5.0))
    room_repeat_v = float(room_spec.get("room_repeat_v", 3.0))
    ball_material = make_uv_material(
        spec, base_image, bump_image, normal_image, noise_image, 1.0, 1.0,
        geometry_role="material", warnings=warnings,
    )
    floor_material = make_uv_material(
        spec, base_image, bump_image, normal_image, noise_image,
        room_repeat_u, room_repeat_v, rotation=math.radians(float(room_spec.get("floor_uv_rotation_degrees", 90.0))),
        geometry_role="room_floor", warnings=warnings,
    )
    wall_material = make_uv_material(
        spec, base_image, bump_image, normal_image, noise_image,
        room_repeat_u, room_repeat_v, wall=True,
        geometry_role="room_wall", warnings=warnings,
    )

    preview_model = spec.get("preview_model", "sphere")
    studio_floor_y = floor_y
    imported_shader_ball = preview_model == "shader_ball" and import_shader_ball(ball_material, warnings)
    if preview_model == "product_ring":
        sphere_position = sphere_spec.get("position", (0.0, studio_floor_y + 0.48, 0.0))
        center = tuple(float(value) for value in sphere_position) if len(sphere_position) == 3 else (0.0, studio_floor_y + 0.48, 0.0)
        default_camera = scene_spec.get("camera") or {}
        camera_position = (spec.get("camera") or {}).get("position", default_camera.get("position", (0.0, 1.25, 2.15)))
        camera_yaw = math.atan2(float(camera_position[0]) - center[0], float(camera_position[2]) - center[2])
        create_product_ring_preview(ball_material, center, camera_yaw)
    if preview_model in ("sphere", "shader_ball") and not imported_shader_ball:
        sphere_position = sphere_spec.get("position", (0.0, studio_floor_y + 0.48, 0.0))
        sphere_y = float(sphere_position[1]) if len(sphere_position) == 3 else studio_floor_y + 0.48
        sphere_x = float(sphere_position[0]) if len(sphere_position) == 3 else 0.0
        sphere_z = float(sphere_position[2]) if len(sphere_position) == 3 else 0.0
        bpy.ops.mesh.primitive_uv_sphere_add(segments=192, ring_count=96, radius=float(sphere_spec.get("radius", 0.48)), location=(sphere_x, sphere_y, sphere_z))
        ball = bpy.context.object
        ball.name = "Material Preview Sphere" if preview_model == "sphere" else "Material Preview Shader Ball"
        # Blender's UV sphere poles point along local Z; Three.js uses local Y.
        # Align the UVs as well as the camera axes so both previews show the same grain flow.
        ball.rotation_euler = (math.pi / 2, 0, 0)
        smooth(ball)
        ball.data.materials.append(ball_material)

        if preview_model == "shader_ball" and room_spec.get("support_ring", True):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.61, minor_radius=0.095, major_segments=192, minor_segments=48, location=(0, 0.94, 0), rotation=(math.pi / 2, 0, 0))
            ring = bpy.context.object
            ring.name = "Material Preview Ring"
            smooth(ring)
            ring.data.materials.append(ball_material)
    elif preview_model == "box":
        bpy.ops.mesh.primitive_cube_add(size=0.92, location=(0, studio_floor_y + 0.46, 0))
        box = bpy.context.object
        box.name = "Material Preview Beveled Box"
        bevel = box.modifiers.new("Soft product edges", "BEVEL")
        bevel.width = 0.025
        bevel.segments = 3
        box.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
        bpy.context.view_layer.objects.active = box
        bpy.ops.object.modifier_apply(modifier=bevel.name)
        smooth(box)
        box.data.materials.append(ball_material)
    elif preview_model == "plank":
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0, studio_floor_y + 0.18, 0))
        plank = bpy.context.object
        plank.name = "Material Preview Wood Plank"
        plank.scale = (1.2, 0.18, 0.78)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        plank.data.materials.append(ball_material)

    if bool(room_spec.get("table", preview_model != "sphere")):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0.82, 0))
        tabletop = bpy.context.object
        tabletop.name = "Material Studio Table"
        tabletop.scale = (1.1, 0.0225, 0.6)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        tabletop.data.materials.append(floor_material)

    bpy.ops.mesh.primitive_plane_add(size=14, location=(0, studio_floor_y, 0), rotation=(-math.pi / 2, 0, 0))
    floor = bpy.context.object
    floor.name = "Wood Studio Floor"
    floor.scale = (float(room_spec.get("floor_size", 14.0)) / 14.0,) * 3
    floor.data.materials.append(floor_material)

    wall_width = float(room_spec.get("wall_width", 10.0))
    wall_height = float(room_spec.get("wall_height", 5.0))
    wall_z = float(room_spec.get("wall_z", -2.2))
    wall_y = float(room_spec.get("wall_center_y", 2.5))
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, wall_y, wall_z))
    wall = bpy.context.object
    wall.name = "Wood Studio Wall"
    wall.scale = (wall_width, wall_height, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    wall.data.materials.append(wall_material)

    baseboard_height = float(room_spec.get("baseboard_height", 0.12))
    if scene_spec and baseboard_height > 0:
        baseboard_depth = float(room_spec.get("baseboard_depth", 0.06))
        bpy.ops.mesh.primitive_cube_add(
            size=1,
            location=(0, studio_floor_y + baseboard_height / 2, float(room_spec.get("baseboard_z", wall_z + baseboard_depth / 2))),
        )
        baseboard = bpy.context.object
        baseboard.name = "Wood Corner Baseboard"
        baseboard.dimensions = (float(room_spec.get("baseboard_width", wall_width)), baseboard_height, baseboard_depth)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        baseboard.data.materials.append(wall_material)

    if room_spec.get("wall_strip", False):
        strip_material = bpy.data.materials.new("Warm wall reveal")
        strip_material.use_nodes = True
        nodes = strip_material.node_tree.nodes
        nodes.clear()
        emission = nodes.new("ShaderNodeEmission")
        emission.inputs["Color"].default_value = (1.0, 0.68, 0.32, 1.0)
        emission.inputs["Strength"].default_value = float(room_spec.get("wall_strip_strength", 6.0))
        output = nodes.new("ShaderNodeOutputMaterial")
        strip_material.node_tree.links.new(emission.outputs[0], output.inputs["Surface"])
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, studio_floor_y + 0.012, wall_z + 0.012))
        strip = bpy.context.object
        strip.name = "Warm wall reveal"
        strip.scale = (wall_width, 0.024, 1.0)
        strip.data.materials.append(strip_material)

    world = bpy.data.worlds.new("Material Studio World") if not bpy.data.worlds else bpy.data.worlds[0]
    bpy.context.scene.world = world
    world.use_nodes = True
    preset = spec.get("environment_preset", "window_sun")
    if preset == "dark_luxury":
        world_color, world_strength = (0.10, 0.09, 0.13, 1.0), 0.16
        key_color, fill_color, rim_color = (0.72, 0.78, 1.0), (0.55, 0.68, 1.0), (1.0, 0.62, 0.32)
        key_power, fill_power, rim_power = 700, 300, 600
    elif preset == "softbox_clean":
        world_color, world_strength = (0.55, 0.60, 0.68, 1.0), 0.32
        key_color, fill_color, rim_color = (1.0, 1.0, 1.0), (0.82, 0.90, 1.0), (1.0, 1.0, 1.0)
        key_power, fill_power, rim_power = 850, 400, 500
    else:
        world_color, world_strength = (0.32, 0.34, 0.38, 1.0), 0.28
        key_color, fill_color, rim_color = (1.0, 0.83, 0.68), (0.78, 0.86, 1.0), (1.0, 0.9, 0.78)
        key_power, fill_power, rim_power = 1100, 450, 700
    background = world.node_tree.nodes["Background"]
    if scene_spec:
        requested_world_color = tuple(lights_spec.get("world_color", world_color))
        if len(requested_world_color) == 3:
            world_color = requested_world_color + (1.0,)
        elif len(requested_world_color) == 4:
            world_color = requested_world_color
        else:
            warnings.append("World color must contain RGB or RGBA; the environment preset color was retained.")
        world_strength = float(lights_spec.get("world_strength", world_strength))
        key_color = tuple(lights_spec.get("key_color", key_color))
        fill_color = tuple(lights_spec.get("fill_color", fill_color))
        rim_color = tuple(lights_spec.get("rim_color", rim_color))
    background.inputs["Color"].default_value = world_color
    background.inputs["Strength"].default_value = world_strength

    light_angle = float(spec.get("light_angle", 75.0))
    reference_angle = float(lights_spec.get("reference_angle_degrees", 75.0))
    preview_light_receivers = None
    if lights_spec.get("link_main_lights_to_preview", False):
        preview_light_receivers = [
            obj for obj in bpy.data.objects if obj.name.startswith("Material Preview ")
        ]
    key_position = rotate_light_position(
        lights_spec.get("key_position", (2.8, 3.8, 2.8)), light_angle, reference_angle
    )
    key_target = rotate_light_position(
        lights_spec.get("key_target", (0.0, 1.2, 0.0)), light_angle, reference_angle
    )
    fill_position = rotate_light_position(
        lights_spec.get("fill_position", (-2.8, 2.7, 2.2)), light_angle, reference_angle
    )
    fill_target = rotate_light_position(
        lights_spec.get("fill_target", (0.0, 1.2, 0.0)), light_angle, reference_angle
    )
    rim_position = rotate_light_position(
        lights_spec.get("rim_position", (-0.6, 3.5, -1.7)), light_angle, reference_angle
    )
    rim_target = rotate_light_position(
        lights_spec.get("rim_target", (0.0, 1.2, 0.0)), light_angle, reference_angle
    )
    add_area_light("Key Softbox", key_position, key_target, float(lights_spec.get("key_power", key_power)), float(lights_spec.get("key_size", 3.0)), key_color, receiver_objects=preview_light_receivers)
    add_area_light("Window Fill", fill_position, fill_target, float(lights_spec.get("fill_power", fill_power)), float(lights_spec.get("fill_size", 2.8)), fill_color, receiver_objects=preview_light_receivers)
    add_area_light("Rim Strip", rim_position, rim_target, float(lights_spec.get("rim_power", rim_power)), float(lights_spec.get("rim_size", 2.0)), rim_color, receiver_objects=preview_light_receivers)
    wall_wash = lights_spec.get("wall_wash")
    if isinstance(wall_wash, dict):
        wash_position = rotate_light_position(
            wall_wash.get("position", (2.5, 2.5, -0.35)), light_angle, reference_angle
        )
        wash_target = rotate_light_position(
            wall_wash.get("target", (0.5, 1.5, -0.65)), light_angle, reference_angle
        )
        receiver_names = wall_wash.get("receivers", ("Wood Studio Wall", "Wood Studio Floor"))
        receiver_objects = [bpy.data.objects.get(name) for name in receiver_names]
        add_area_light(
            "Wall and Floor Wash",
            wash_position,
            wash_target,
            float(wall_wash.get("power", 500.0)),
            float(wall_wash.get("size", 2.0)),
            tuple(wall_wash.get("color", (1.0, 0.92, 0.82))),
            receiver_objects=receiver_objects,
        )
    floor_wash = lights_spec.get("floor_wash")
    if isinstance(floor_wash, dict):
        wash_position = rotate_light_position(
            floor_wash.get("position", (2.5, 3.5, 2.0)), light_angle, reference_angle
        )
        wash_target = rotate_light_position(
            floor_wash.get("target", (0.0, floor_y, 0.0)), light_angle, reference_angle
        )
        receiver_names = floor_wash.get("receivers", ("Wood Studio Floor",))
        receiver_objects = [bpy.data.objects.get(name) for name in receiver_names]
        add_area_light(
            "Floor Fill",
            wash_position,
            wash_target,
            float(floor_wash.get("power", 500.0)),
            float(floor_wash.get("size", 3.0)),
            tuple(floor_wash.get("color", (1.0, 0.92, 0.82))),
            receiver_objects=receiver_objects,
        )

    camera_data = bpy.data.cameras.new("Material Studio Camera")
    camera = bpy.data.objects.new("Material Studio Camera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera_spec = spec.get("camera") or {}
    default_camera = scene_spec.get("camera") or {}
    position = camera_spec.get("position", default_camera.get("position", (0.0, 1.25, 2.15)))
    quaternion = camera_spec.get("quaternion")
    camera.location = tuple(float(value) for value in position)
    camera.rotation_mode = "QUATERNION"
    if isinstance(quaternion, (list, tuple)) and len(quaternion) == 4:
        camera.rotation_quaternion = (float(quaternion[3]), float(quaternion[0]), float(quaternion[1]), float(quaternion[2]))
        camera.rotation_quaternion.normalize()
    else:
        target = Vector(default_camera.get("target", (0.0, 1.22, 0.0)))
        orient_camera_y_up(camera, target)
    fov = max(10.0, min(100.0, float(camera_spec.get("fov", default_camera.get("fov", 32.0)))))
    camera_data.sensor_fit = "VERTICAL"
    camera_data.sensor_height = 36.0
    camera_data.lens = 18.0 / math.tan(math.radians(fov) / 2.0)
    bpy.context.scene.camera = camera
    if (scene_spec.get("material_response") or {}).get("align_sphere_uv_poles_to_camera"):
        sphere_object = bpy.data.objects.get("Material Preview Sphere")
        if sphere_object is not None:
            view_direction = (camera.location - sphere_object.location).normalized()
            world_up = Vector((0.0, 1.0, 0.0))
            pole_axis = world_up - view_direction * view_direction.dot(world_up)
            if pole_axis.length_squared < 1e-8:
                fallback_axis = Vector((1.0, 0.0, 0.0))
                pole_axis = fallback_axis - view_direction * view_direction.dot(fallback_axis)
            sphere_object.rotation_mode = "QUATERNION"
            sphere_object.rotation_quaternion = Vector((0.0, 0.0, 1.0)).rotation_difference(pole_axis.normalized())

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    is_preview = spec.get("quality_profile") == "preview"
    scene.cycles.samples = spec["samples"]
    scene.cycles.use_denoising = bool(spec.get("denoise", True))
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_prefilter = "ACCURATE"
    scene.cycles.denoising_quality = "HIGH"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = float(spec.get("noise_threshold", 0.01 if is_preview else 0.005))
    scene.cycles.adaptive_min_samples = min(int(spec.get("min_samples", 32 if is_preview else 64)), spec["samples"])
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 8
    scene.cycles.transparent_max_bounces = 8
    scene.render.resolution_x = spec["width"]
    scene.render.resolution_y = spec["height"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8" if is_preview else str(int(spec.get("output_depth", 8)))
    scene.render.image_settings.compression = 15
    scene.render.filepath = spec["output_path"]
    color_management = scene_spec.get("color_management") or {}
    try:
        scene.view_settings.view_transform = color_management.get("view_transform", "AgX")
        scene.view_settings.look = color_management.get("look", "AgX - Medium High Contrast")
        scene.view_settings.exposure = float(color_management.get("exposure", 0.0))
    except (TypeError, ValueError, AttributeError) as exc:
        raise RuntimeError("Cấu hình tone mapping không được Blender hiện tại hỗ trợ: %s" % exc) from exc
    scene.camera.data.dof.use_dof = False
    scene.render.film_transparent = False
    scene.render.resolution_percentage = 100

    device, device_name, device_warnings = choose_cycles_device(scene)
    try:
        scene.cycles.denoising_use_gpu = device == "GPU"
    except Exception:
        pass
    warnings.extend(device_warnings)
    return scene, device, device_name, warnings


def main():
    request_path = args_after_separator()[0]
    with open(request_path, "r", encoding="utf-8") as source:
        spec = json.load(source)
    scene, device, device_name, warnings = build_scene(spec)
    try:
        bpy.ops.render.render(write_still=True)
    except Exception as exc:
        if device != "GPU":
            raise
        warnings.append("GPU render lỗi (%s); đang thử lại bằng CPU." % exc)
        scene.cycles.device = "CPU"
        scene.cycles.denoising_use_gpu = False
        device = "CPU fallback"
        device_name = "CPU fallback after GPU failure"
        bpy.ops.render.render(write_still=True)
    with open(spec["metadata_path"], "w", encoding="utf-8") as metadata_file:
        json.dump({
            "device": device,
            "device_name": device_name,
            "blender_version": bpy.app.version_string,
            "warnings": warnings,
        }, metadata_file, ensure_ascii=False)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.stderr.write("Cycles render worker failed: %s\n" % error)
        traceback.print_exc()
        sys.exit(1)
