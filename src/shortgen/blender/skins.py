"""マイクラのスキン（64x64 の .png、またはそれを含む .vrm）からブロック人形を作る。"""

from __future__ import annotations

import json
import struct
import tempfile
from pathlib import Path

import bpy
import numpy as np

from shortgen.blender.boxmodel import PX, Box, Joint, Puppet, build_puppet
from shortgen.blender.materials import make_image, pixel_material


def _load_pixels(path: Path) -> np.ndarray:
    img = bpy.data.images.load(str(path))
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)[::-1]


def _read_vrm(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    json_len = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + json_len]), data[20 + json_len + 8:]


# VRM のモーフ名 → 人形の表情名
_SHAPES = {"Fcl_MTH_A": "a", "Fcl_MTH_I": "i", "Fcl_MTH_U": "u", "Fcl_MTH_E": "e", "Fcl_MTH_O": "o", "Fcl_EYE_Close": "blink"}
_VRM_PX = 0.05      # VRM 内での1ドット（身長 1.6m = 32 ドット）
_VRM_HEAD_Z = 1.2   # あごの高さ


def load_face(path: str | Path) -> list[dict]:
    """口とまぶたの面を読む。単位はドット、原点は首の付け根。

    VRM は Face メッシュのモーフ、PNG は同名の .face.json から。無ければ空。
    """
    p = Path(path)
    if p.suffix.lower() != ".vrm":
        side = p.with_suffix(".face.json")
        return json.loads(side.read_text(encoding="utf-8")) if side.exists() else []
    doc, body = _read_vrm(p)

    def floats(index: int, width: int) -> np.ndarray:
        acc = doc["accessors"][index]
        view = doc["bufferViews"][acc["bufferView"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride") or width * 4
        return np.array([struct.unpack_from(f"<{width}f", body, start + i * stride) for i in range(acc["count"])])

    def to_model(v: np.ndarray) -> np.ndarray:  # VRM は Y が上で -Z が正面、右手が +X
        return np.stack([-v[:, 0], v[:, 2], v[:, 1]], axis=1) / _VRM_PX

    out = []
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            names = (mesh.get("extras") or prim.get("extras") or {}).get("targetNames") or []
            if not prim.get("targets") or not set(names) & set(_SHAPES):
                continue
            base = to_model(floats(prim["attributes"]["POSITION"], 3)) - (0, 0, _VRM_HEAD_Z / _VRM_PX)
            uv = floats(prim["attributes"]["TEXCOORD_0"], 2) * 64
            deltas = {
                _SHAPES[n]: to_model(floats(t["POSITION"], 3))
                for n, t in zip(names, prim["targets"]) if n in _SHAPES
            }
            for i in range(0, len(base), 4):
                shapes = {k: d[i:i + 4].tolist() for k, d in deltas.items() if np.abs(d[i:i + 4]).max() > 1e-4}
                # 使わないときの面はごく薄い帯なので、完全につぶして見えなくする（形ごとの到達点は変えない）
                flat = base[i:i + 4].copy()
                if np.ptp(flat[:, 2]) < 0.05:
                    flat[:, 2] = flat[:, 2].mean()
                out.append({"base": flat.tolist(), "uv": [int(uv[i, 0]), int(uv[i, 1])], "shapes": shapes})
    return out + _lashes(out)


def _lashes(quads: list[dict]) -> list[dict]:
    """まつ毛の線を持たないスキンに、閉じたまぶたの下端の線を髪の色で足す（無いと目が消えて見える）。"""
    if any(q["uv"] == [5, 1] for q in quads):
        return []
    out = []
    for q in quads:
        if "blink" not in q["shapes"]:
            continue
        base = np.array(q["base"])
        closed = base + np.array(q["shapes"]["blink"])
        bottom = closed[:, 2].min()
        goal = closed.copy()
        goal[:, 1] -= 0.02  # まぶたのすぐ手前
        goal[:, 2] = np.where(closed[:, 2] > bottom + 1e-3, bottom + 0.4, bottom)
        out.append({"base": q["base"], "uv": [11, 8], "shapes": {"blink": (goal - base).tolist()}})
    return out


def _attach_face(puppet: Puppet, quads: list[dict], mat: bpy.types.Material, scale: float) -> None:
    k = PX * scale
    me = bpy.data.meshes.new(f"{puppet.name}.face")
    n = len(quads)
    me.from_pydata([tuple(c * k for c in v) for q in quads for v in q["base"]], [], [tuple(range(i * 4, i * 4 + 4)) for i in range(n)])
    uv = [((q["uv"][0] + 0.5) / 64, 1 - (q["uv"][1] + 0.5) / 64) for q in quads for _ in range(4)]
    me.uv_layers.new(name="uv").data.foreach_set("uv", np.array(uv, np.float32).ravel())
    me.materials.append(mat)
    ob = bpy.data.objects.new(me.name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.shape_key_add(name="rest")
    for shape in sorted({s for q in quads for s in q["shapes"]}):
        key = ob.shape_key_add(name=shape)
        key.value = 0.0
        for i, q in enumerate(quads):
            for j, d in enumerate(q["shapes"].get(shape, ())):
                key.data[i * 4 + j].co = [(b + x) * k for b, x in zip(q["base"][j], d)]
    ob.parent = puppet.joints["head"]
    ob.visible_shadow = False
    puppet.face = ob


def _vrm_texture(path: Path) -> bytes:
    doc, body = _read_vrm(path)
    view = doc["bufferViews"][doc["images"][0]["bufferView"]]
    start = view.get("byteOffset", 0)
    return body[start:start + view["byteLength"]]


def load_skin(path: str | Path) -> np.ndarray:
    """64x64 RGBA を返す。拡大されたテクスチャは元のドットに戻し、旧 64x32 形式は左右を複製する。"""
    p = Path(path)
    if p.suffix.lower() == ".vrm":
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "skin.png"
            png.write_bytes(_vrm_texture(p))
            px = _load_pixels(png)
    else:
        px = _load_pixels(p)
    h, w = px.shape[:2]
    if w % 64 or h not in (w, w // 2):
        raise ValueError(f"スキンは 64x64（またはその整数倍）にしてください: {p.name} は {w}x{h}")
    step = w // 64
    px = px[step // 2::step, step // 2::step].copy()
    if px.shape[0] == 32:
        full = np.zeros((64, 64, 4), dtype=np.float32)
        full[:32] = px
        full[48:64, 16:32] = px[16:32, 0:16]   # 左脚 = 右脚
        full[48:64, 32:48] = px[16:32, 40:56]  # 左腕 = 右腕
        px = full
    return px


def is_slim(px: np.ndarray) -> bool:
    """細腕型（Alex）か。右腕テクスチャの右端2列が空なら細腕。"""
    return bool((px[20:32, 54:56, 3] < 0.5).all())


def box_uv(u: int, v: int, w: int, d: int, h: int) -> dict[str, tuple[int, int, int, int]]:
    return {
        "top": (u + d, v, w, d),
        "bottom": (u + d + w, v, w, d),
        "right": (u, v + d, d, h),
        "front": (u + d, v + d, w, h),
        "left": (u + d + w, v + d, d, h),
        "back": (u + 2 * d + w, v + d, w, h),
    }


def build_actor(name: str, skin_path: str | Path, scale: float = 1.0) -> Puppet:
    px = load_skin(skin_path)
    aw = 3 if is_slim(px) else 4

    def part(lo, w, d, h, base, outer, inflate) -> list[Box]:
        return [
            Box(lo, (w, d, h), box_uv(*base, w, d, h)),
            Box(lo, (w, d, h), box_uv(*outer, w, d, h), inflate, cutout=True),
        ]

    joints = [
        Joint("hips", None, (0, 0, 12)),
        Joint("body", "hips", (0, 0, 12), part((-4, -2, 0), 8, 4, 12, (16, 16), (16, 32), 0.28)),
        Joint("head", "body", (0, 0, 24), part((-4, -4, 0), 8, 8, 8, (0, 0), (32, 0), 0.5)),
        Joint("arm_r", "body", (-4, 0, 22), part((-aw, -2, -10), aw, 4, 12, (40, 16), (40, 32), 0.26)),
        Joint("arm_l", "body", (4, 0, 22), part((0, -2, -10), aw, 4, 12, (32, 48), (48, 48), 0.26)),
        Joint("leg_r", "hips", (-2, 0, 12), part((-2, -2, -12), 4, 4, 12, (0, 16), (0, 32), 0.24)),
        Joint("leg_l", "hips", (2, 0, 12), part((-2, -2, -12), 4, 4, 12, (16, 48), (0, 48), 0.22)),
    ]
    # 帽子レイヤーの底面は見えない面。消し残しの点があごの下に浮くので描かない
    next(j for j in joints if j.name == "head").boxes[1].uv.pop("bottom")
    # 真っ黒・真っ白なスキンでも陰影が残るよう、両端を少し詰める
    px[..., :3] = 0.085 + px[..., :3] * 0.79
    base = px.copy()
    base[..., 3] = 1.0
    solid = pixel_material(f"{name}_base", make_image(f"{name}_base", base))
    cut = pixel_material(f"{name}_outer", make_image(f"{name}_outer", px), cutout=True)
    puppet = build_puppet(name, joints, (64, 64), solid, cut, scale)
    quads = load_face(skin_path)
    if quads:
        _attach_face(puppet, quads, solid, scale)
    return puppet
