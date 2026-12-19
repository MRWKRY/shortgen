"""空・太陽・レンダー設定と、構図ソルバーの結果を Blender のカメラに反映する処理。"""

from __future__ import annotations

import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from shortgen.blender.boxmodel import Puppet
from shortgen.blender.materials import HAZE_COLOR
from shortgen.direction.framing import SHOT_SIZES, Framing, solve_framing


# 話す人のアップで、頭の中心を置く高さ。2行の字幕が出ても口が隠れない
TALK_ANCHOR_Y = 0.36


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def setup_look(width: int, height: int, samples: int) -> None:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = width, height, 100
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = -0.22
    ee = sc.eevee
    ee.taa_render_samples = samples
    ee.use_shadows = True
    ee.shadow_ray_count = 2
    ee.shadow_step_count = 6
    ee.use_raytracing = True
    ee.use_fast_gi = True
    ee.fast_gi_distance = 6.0

    world = bpy.data.worlds.new("sky")
    sc.world = world
    world.use_nodes = True
    n, link = world.node_tree.nodes, world.node_tree.links.new
    n.clear()
    geo, sep, ramp = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeSeparateXYZ"), n.new("ShaderNodeValToRGB")
    link(geo.outputs["Generated"], sep.inputs[0])
    link(sep.outputs["Z"], ramp.inputs[0])
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[0].color = 0.0, (*HAZE_COLOR, 1)
    ramp.color_ramp.elements[1].position, ramp.color_ramp.elements[1].color = 0.55, (0.07, 0.27, 0.80, 1)
    # 見える空は鮮やかに、光としては少し強めで白っぽく
    seen, light, mix, path, out = (
        n.new("ShaderNodeBackground"), n.new("ShaderNodeBackground"), n.new("ShaderNodeMixShader"),
        n.new("ShaderNodeLightPath"), n.new("ShaderNodeOutputWorld"),
    )
    link(ramp.outputs[0], seen.inputs["Color"])
    light.inputs["Color"].default_value = (0.66, 0.80, 1.0, 1)
    light.inputs["Strength"].default_value = 0.85
    link(path.outputs["Is Camera Ray"], mix.inputs[0])
    link(light.outputs[0], mix.inputs[1])
    link(seen.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])


def add_sun(azimuth_deg: float = -14, elevation_deg: float = 50, strength: float = 3.1) -> None:
    """azimuth は構図と同じ向きの取り方（0 = 手前から奥へ照らす）。"""
    data = bpy.data.lights.new("sun", "SUN")
    data.energy, data.angle, data.color = strength, math.radians(1.2), (1.0, 0.94, 0.84)
    data.shadow_maximum_resolution = 0.005
    ob = bpy.data.objects.new("sun", data)
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    src = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    ob.rotation_euler = (-src).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(ob)


def face_camera(objects: list[bpy.types.Object]) -> None:
    """ランク文字などを、縦軸まわりに回してカメラへ向ける。"""
    bpy.context.view_layer.update()
    cam = bpy.context.scene.camera.matrix_world.translation
    for ob in objects:
        d = cam - ob.matrix_world.translation
        parent = ob.parent.matrix_world.to_euler().z if ob.parent else 0.0
        ob.rotation_euler = (0, 0, math.atan2(d.x, -d.y) - parent)


def light_face(p: Puppet) -> None:
    """顔が暗く沈まないよう、その人だけに当たるやわらかい光を足す（背景や床には当てない）。"""
    for ob in [o for o in bpy.data.objects if o.name.startswith("face_light")]:
        bpy.data.objects.remove(ob, do_unlink=True)
    sc = bpy.context.scene
    target = bpy.data.collections.get("face_light_target") or bpy.data.collections.new("face_light_target")
    for ob in list(target.objects):
        target.objects.unlink(ob)
    for name in p.objects:
        target.objects.link(bpy.data.objects[name])
    corners = [Vector(c) for c in p.corners("head")]
    head = sum(corners, Vector()) / len(corners)
    to_cam = sc.camera.matrix_world.translation - head
    to_cam.z = 0
    to_cam.normalize()
    side = to_cam.cross(Vector((0, 0, 1)))
    # 手前からの補助光と、髪の輪郭を背景から浮かせる後ろからの光
    for name, offset, energy, size, color in (
        ("face_light_key", to_cam * 1.5 + side * 0.5 + Vector((0, 0, 0.35)), 11.0, 1.0, (1.0, 0.96, 0.90)),
        ("face_light_rim", -to_cam * 1.1 - side * 0.8 + Vector((0, 0, 0.9)), 32.0, 0.5, (0.85, 0.93, 1.0)),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy, data.size, data.color, data.use_shadow = energy, size, color, False
        ob = bpy.data.objects.new(name, data)
        ob.location = head + offset
        ob.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
        ob.light_linking.receiver_collection = target
        sc.collection.objects.link(ob)


def _visibility(framing: Framing, points: list, own: set[str]) -> float:
    """カメラから見て、障害物に遮られていない点の割合。"""
    sc, dg = bpy.context.scene, bpy.context.evaluated_depsgraph_get()
    origin = Vector(framing.pose.position)
    clear = 0
    for p in points:
        d = Vector(p) - origin
        hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, origin, d.normalized(), distance=d.length * 0.999)
        clear += (not hit) or ob.name in own or bool(ob.get("is_overlay")) or (loc - Vector(p)).length < 0.12
    return clear / len(points)


def _samples(corners: list) -> list:
    """外接箱の角を中心へ寄せた点（角そのものは空中なので少し内側を見る）。"""
    c = sum((Vector(p) for p in corners), Vector()) / len(corners)
    return [c, *(c + (Vector(p) - c) * 0.6 for p in corners)]


def shoot(
    subject: Puppet,
    shot: str,
    *,
    also: list[Puppet] | None = None,
    azimuth: float = 0.0,
    elevation: float = 0.0,
    anchor: tuple[float, float] = (0.0, 0.0),
    fov: float = 45.0,
    size: float | None = None,
    f_stop: float | None = None,
) -> Framing:
    """被写体とショットの種類からカメラを置く。遮られる・入らないときは向きを少しずつ変えて探す。"""
    bpy.context.view_layer.update()
    sc = bpy.context.scene
    part, default = SHOT_SIZES[shot]
    heading = math.degrees(subject.root.rotation_euler.z)
    measure = subject.corners("head") if part == "head" and "head" in subject.joints else subject.corners()
    must = list(measure)
    # 被写体ごとに、自分以外（他の被写体も含む）に隠れていないかを見る
    groups = [(_samples(measure), subject.objects)]
    for p in also or []:
        must += p.corners()
        groups.append((_samples(p.corners()), p.objects))
    aspect = sc.render.resolution_x / sc.render.resolution_y

    best: tuple[float, Framing, float] | None = None
    for da in (0, 8, -8, 16, -16, 26, -26, 40, -40):
        fr = solve_framing(
            measure, size or default, must_see=must, azimuth_deg=heading + azimuth + da,
            elevation_deg=elevation, anchor=anchor, fov_v_deg=fov, aspect=aspect,
        )
        score = min(_visibility(fr, pts, own) for pts, own in groups) + (0 if fr.fits else -1)
        if best is None or score > best[0] + 0.05:
            best = (score, fr, da)
        if best[0] >= 0.88:
            break
    assert best is not None
    score, fr, da = best
    print(f"[camera] {shot}: size={fr.size:.2f} fits={fr.fits} visible={score:.2f} turned={da}", flush=True)
    if not fr.fits or score < 0.5:
        raise RuntimeError(f"構図の条件を満たせません: {shot} (fits={fr.fits}, visible={score:.2f})")

    data = bpy.data.cameras.new("cam")
    data.sensor_fit, data.angle = "VERTICAL", math.radians(fov)
    data.clip_start, data.clip_end = 0.05, 1000
    cam = bpy.data.objects.new("cam", data)
    p = fr.pose
    rot = Matrix((p.right, p.up, tuple(-v for v in p.forward))).transposed().to_4x4()
    cam.matrix_world = Matrix.Translation(p.position) @ rot
    sc.collection.objects.link(cam)
    if f_stop:
        data.dof.use_dof = True
        data.dof.aperture_fstop = f_stop
        center = sum((Vector(c) for c in measure), Vector()) / len(measure)
        data.dof.focus_distance = (center - Vector(p.position)).dot(Vector(p.forward))
    sc.camera = cam
    if part == "head":
        bpy.context.view_layer.update()
        light_face(subject)
    return fr


def render(path: Path) -> None:
    sc = bpy.context.scene
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
