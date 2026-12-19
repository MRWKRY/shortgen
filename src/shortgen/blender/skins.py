"""マイクラのスキン（64x64 の .png、またはそれを含む .vrm）からブロック人形を作る。"""

from __future__ import annotations

import json
import struct
import tempfile
from pathlib import Path

import bpy
import numpy as np

from shortgen.blender.boxmodel import Box, Joint, Puppet, build_puppet
from shortgen.blender.materials import make_image, pixel_material


def _load_pixels(path: Path) -> np.ndarray:
    img = bpy.data.images.load(str(path))
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)[::-1]


def _vrm_texture(path: Path) -> bytes:
    data = path.read_bytes()
    json_len = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + json_len])
    body = data[20 + json_len + 8:]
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
    return build_puppet(name, joints, (64, 64), solid, cut, scale)
