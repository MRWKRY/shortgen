"""空・太陽・レンダー設定と、構図ソルバーの結果を Blender のカメラに反映する処理。"""

from __future__ import annotations

import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from shortgen.blender.boxmodel import Puppet
from shortgen.blender.materials import HAZE_COLOR
from shortgen.direction.framing import SHOT_SIZES, CameraPose, Framing, solve_framing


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


def add_sun(azimuth_deg: float = -14, elevation_deg: float = 50, strength: float = 3.1) -> bpy.types.Object:
    """azimuth は構図と同じ向きの取り方（0 = 手前から奥へ照らす）。"""
    data = bpy.data.lights.new("sun", "SUN")
    data.energy, data.angle, data.color = strength, math.radians(1.2), (1.0, 0.94, 0.84)
    data.shadow_maximum_resolution = 0.005
    ob = bpy.data.objects.new("sun", data)
    bpy.context.scene.collection.objects.link(ob)
    turn_sun(ob, azimuth_deg, elevation_deg, strength)
    return ob


def turn_sun(ob: bpy.types.Object, azimuth: float = -14, elevation: float = 50, strength: float = 3.1) -> None:
    ob.data.energy = strength
    az, el = math.radians(azimuth), math.radians(elevation)
    src = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    ob.rotation_euler = (-src).to_track_quat("-Z", "Y").to_euler()


def set_ambient(indoor: bool) -> None:
    """屋内では空からの光を弱め、青みを足す。"""
    n = next(n for n in bpy.context.scene.world.node_tree.nodes if n.type == "BACKGROUND" and not n.inputs["Color"].is_linked)
    n.inputs["Color"].default_value = (0.50, 0.58, 1.0, 1) if indoor else (0.66, 0.80, 1.0, 1)
    n.inputs["Strength"].default_value = 0.75 if indoor else 0.85


# 時刻ごとの (太陽の色, 太陽の強さの倍率, 高さ, 空の下の色, 空の上の色, 環境光の色, 環境光の強さ)。色はリニア値
TIMES = {
    "day": ((1.0, 0.94, 0.84), 1.0, None, HAZE_COLOR, (0.07, 0.27, 0.80), (0.66, 0.80, 1.0), 0.85),
    "evening": ((1.0, 0.56, 0.28), 0.95, 17, (1.0, 0.42, 0.16), (0.13, 0.12, 0.42), (0.92, 0.66, 0.72), 0.62),
    "night": ((0.50, 0.64, 1.0), 0.34, 46, (0.030, 0.055, 0.17), (0.003, 0.006, 0.035), (0.26, 0.38, 0.85), 0.42),
}


def set_time(sun: bpy.types.Object, time: str) -> None:
    """昼・夕方・夜で、太陽（月）と空、遠くのかすみの色を変える。turn_sun と set_ambient のあとに呼ぶ。"""
    color, power, elevation, low, high, ambient, strength = TIMES[time]
    sun.data.color = color
    nodes = bpy.context.scene.world.node_tree.nodes
    ramp = next(n for n in nodes if n.type == "VALTORGB").color_ramp.elements
    ramp[0].color, ramp[1].color = (*low, 1), (*high, 1)
    haze = bpy.data.node_groups.get("Haze")
    if haze:
        next(n for n in haze.nodes if n.type == "EMISSION").inputs["Color"].default_value = (*low, 1)
    if time == "day":
        return
    sun.data.energy *= power
    src = sun.matrix_basis.to_3x3() @ Vector((0, 0, 1))  # 向きはそのまま、高さだけを変える
    flat, el = Vector((src.x, src.y, 0)).normalized(), math.radians(elevation)
    sun.rotation_euler = (-(flat * math.cos(el) + Vector((0, 0, math.sin(el))))).to_track_quat("-Z", "Y").to_euler()
    light = next(n for n in nodes if n.type == "BACKGROUND" and not n.inputs["Color"].is_linked)
    light.inputs["Color"].default_value, light.inputs["Strength"].default_value = (*ambient, 1), strength


def add_spots() -> list[bpy.types.Object]:
    """闘技場の照明。"""
    out = []
    for x, y, color, energy in ((-9, -10, (1.0, 0.93, 0.82), 15000), (9, -10, (0.82, 0.90, 1.0), 13000), (0, 13, (0.75, 0.70, 1.0), 14000)):
        data = bpy.data.lights.new("spot", "SPOT")
        data.energy, data.color, data.spot_size, data.spot_blend, data.shadow_soft_size = energy, color, math.radians(58), 0.5, 0.3
        ob = bpy.data.objects.new("spot", data)
        ob.location = (x, y, 19)
        ob.rotation_euler = (Vector((0, 0, 1)) - Vector((x, y, 19))).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.collection.objects.link(ob)
        out.append(ob)
    return out


def face_camera(objects: list[bpy.types.Object]) -> None:
    """ランク文字などを、縦軸まわりに回してカメラへ向ける。"""
    bpy.context.view_layer.update()
    cam = bpy.context.scene.camera.matrix_world.translation
    for ob in objects:
        d = cam - ob.matrix_world.translation
        parent = ob.parent.matrix_world.to_euler().z if ob.parent else 0.0
        ob.rotation_euler = (0, 0, math.atan2(d.x, -d.y) - parent)


class FaceLight:
    """顔が暗く沈まないよう、その人だけに当たるやわらかい光（背景や床には当てない）。"""

    # 手前からの補助光と、髪の輪郭を背景から浮かせる後ろからの光。位置は (カメラ側, 横, 上)
    _SETUP = (
        ("key", (1.5, 0.5, 0.35), 11.0, 1.0, (1.0, 0.96, 0.90)),
        ("rim", (-1.1, -0.8, 0.9), 32.0, 0.5, (0.85, 0.93, 1.0)),
    )

    def __init__(self, p: Puppet, power: float = 1.0) -> None:
        self.puppet = p
        self.target = bpy.data.collections.new("face_light_target")
        for name in p.objects:
            self.target.objects.link(bpy.data.objects[name])
        self.lamps = []
        for name, _, energy, size, color in self._SETUP:
            data = bpy.data.lights.new(f"face_light_{name}", "AREA")
            data.energy, data.size, data.color, data.use_shadow = energy * power, size, color, False
            ob = bpy.data.objects.new(data.name, data)
            ob.light_linking.receiver_collection = self.target
            bpy.context.scene.collection.objects.link(ob)
            self.lamps.append(ob)

    def update(self) -> None:
        """カメラの位置に合わせて光を動かす。"""
        bpy.context.view_layer.update()
        corners = [Vector(c) for c in self.puppet.corners("head")]
        head = sum(corners, Vector()) / len(corners)
        to_cam = bpy.context.scene.camera.matrix_world.translation - head
        to_cam.z = 0
        to_cam.normalize()
        side = to_cam.cross(Vector((0, 0, 1)))
        for ob, (_, (f, s, u), *_rest) in zip(self.lamps, self._SETUP):
            offset = to_cam * f + side * s + Vector((0, 0, u))
            ob.location = head + offset
            ob.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()

    def remove(self) -> None:
        for ob in self.lamps:
            bpy.data.lights.remove(ob.data, do_unlink=True)
        bpy.data.collections.remove(self.target)


_still_light: list[FaceLight] = []


def light_face(p: Puppet) -> None:
    """静止画用: 1人だけを照らす（前の人の光は消す）。"""
    while _still_light:
        _still_light.pop().remove()
    _still_light.append(FaceLight(p))
    _still_light[0].update()


def aim(pose: CameraPose, focus: float, f_stop: float | None) -> None:
    """計算済みの位置へカメラを置く。"""
    sc = bpy.context.scene
    if sc.camera is None:
        sc.camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
        sc.collection.objects.link(sc.camera)
    data = sc.camera.data
    data.sensor_fit, data.angle = "VERTICAL", math.radians(pose.fov_v_deg)
    data.clip_start, data.clip_end = 0.05, 1000
    rot = Matrix((pose.right, pose.up, tuple(-v for v in pose.forward))).transposed().to_4x4()
    sc.camera.matrix_world = Matrix.Translation(pose.position) @ rot
    data.dof.use_dof = bool(f_stop)
    if f_stop:
        data.dof.aperture_fstop, data.dof.focus_distance = f_stop, focus


def visibility(pose: CameraPose, points: list, own: set[str], near: float = 1.0) -> float:
    """カメラから見て、障害物に遮られていない点の割合。"""
    sc, dg = bpy.context.scene, bpy.context.evaluated_depsgraph_get()
    origin = Vector(pose.position)
    clear = 0
    for p in points:
        d = Vector(p) - origin
        hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, origin, d.normalized(), distance=d.length * 0.999)
        clear += (not hit) or ob.name in own or bool(ob.get("is_overlay")) or (loc - Vector(p)).length < 0.12 \
            or (near < 1 and (loc - origin).length > d.length * near)
    return clear / len(points)


def sample_points(corners: list) -> list:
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
    groups = [(sample_points(measure), subject.objects)]
    for p in also or []:
        must += p.corners()
        groups.append((sample_points(p.corners()), p.objects))
    aspect = sc.render.resolution_x / sc.render.resolution_y

    best: tuple[float, Framing, float] | None = None
    for da in (0, 8, -8, 16, -16, 26, -26, 40, -40):
        fr = solve_framing(
            measure, size or default, must_see=must, azimuth_deg=heading + azimuth + da,
            elevation_deg=elevation, anchor=anchor, fov_v_deg=fov, aspect=aspect,
        )
        score = min(visibility(fr.pose, pts, own) for pts, own in groups) + (0 if fr.fits else -1)
        if best is None or score > best[0] + 0.05:
            best = (score, fr, da)
        if best[0] >= 0.88:
            break
    assert best is not None
    score, fr, da = best
    print(f"[camera] {shot}: size={fr.size:.2f} fits={fr.fits} visible={score:.2f} turned={da}", flush=True)
    if not fr.fits or score < 0.5:
        raise RuntimeError(f"構図の条件を満たせません: {shot} (fits={fr.fits}, visible={score:.2f})")

    center = sum((Vector(c) for c in measure), Vector()) / len(measure)
    aim(fr.pose, (center - Vector(fr.pose.position)).dot(Vector(fr.pose.forward)), f_stop)
    if part == "head":
        bpy.context.view_layer.update()
        light_face(subject)
    return fr


def render(path: Path) -> None:
    sc = bpy.context.scene
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
