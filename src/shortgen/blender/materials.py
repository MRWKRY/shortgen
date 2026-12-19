"""ドット感を保つマテリアル（最近傍補間）と、遠くほど空の色に溶ける霞。"""

from __future__ import annotations

import bpy
import numpy as np

HAZE_COLOR = (0.40, 0.67, 0.97)  # リニア値。空の地平線付近と揃える
HAZE_START = 45.0
HAZE_LENGTH = 330.0


def make_image(name: str, pixels: np.ndarray) -> bpy.types.Image:
    """[行(上から), 列, RGB(A)] の sRGB 配列から画像を作る。"""
    h, w, c = pixels.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[..., :c] = pixels
    img = bpy.data.images.new(name, w, h, alpha=True)
    img.colorspace_settings.name = "sRGB"
    img.alpha_mode = "CHANNEL_PACKED"
    img.pixels.foreach_set(rgba[::-1].ravel())
    img.update()
    img.pack()
    return img


def _haze_group() -> bpy.types.NodeTree:
    g = bpy.data.node_groups.get("Haze")
    if g:
        return g
    g = bpy.data.node_groups.new("Haze", "ShaderNodeTree")
    g.interface.new_socket("Shader", in_out="INPUT", socket_type="NodeSocketShader")
    g.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    n, link = g.nodes, g.links.new
    gi, go = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    cam, path = n.new("ShaderNodeCameraData"), n.new("ShaderNodeLightPath")

    def math(op: str, a, b) -> bpy.types.NodeSocket:
        m = n.new("ShaderNodeMath")
        m.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            elif v is not None:
                link(v, m.inputs[i])
        return m.outputs[0]

    d = math("MAXIMUM", math("SUBTRACT", cam.outputs["View Distance"], HAZE_START), 0.0)
    fac = math("SUBTRACT", 1.0, math("EXPONENT", math("DIVIDE", d, -HAZE_LENGTH), None))
    fac = math("MULTIPLY", fac, path.outputs["Is Camera Ray"])
    em, mix = n.new("ShaderNodeEmission"), n.new("ShaderNodeMixShader")
    em.inputs["Color"].default_value = (*HAZE_COLOR, 1)
    link(fac, mix.inputs[0])
    link(gi.outputs[0], mix.inputs[1])
    link(em.outputs[0], mix.inputs[2])
    link(mix.outputs[0], go.inputs[0])
    return g


def pixel_material(
    name: str,
    image: bpy.types.Image,
    *,
    roughness: float = 0.95,
    metallic: float = 0.0,
    emission: float = 0.0,
    emission_image: bpy.types.Image | None = None,
    cutout: bool = False,
    use_ao: bool = False,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    n, link = nt.nodes, nt.links.new
    bsdf = n["Principled BSDF"]
    out = n["Material Output"]
    tex = n.new("ShaderNodeTexImage")
    tex.image, tex.interpolation = image, "Closest"
    color = tex.outputs["Color"]
    if use_ao:
        attr = n.new("ShaderNodeVertexColor")
        attr.layer_name = "ao"
        mul = n.new("ShaderNodeMix")
        mul.data_type, mul.blend_type = "RGBA", "MULTIPLY"
        mul.inputs["Factor"].default_value = 1.0
        rgba = [s for s in mul.inputs if s.type == "RGBA"]
        link(color, rgba[0])
        link(attr.outputs["Color"], rgba[1])
        color = next(s for s in mul.outputs if s.type == "RGBA")
    link(color, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Specular IOR Level"].default_value = 0.5 if roughness < 0.6 else 0.12
    if emission_image is not None:
        etex = n.new("ShaderNodeTexImage")
        etex.image, etex.interpolation = emission_image, "Closest"
        link(etex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = emission or 1.5
    elif emission > 0:
        link(color, bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = emission

    shader = bsdf.outputs[0]
    haze = n.new("ShaderNodeGroup")
    haze.node_tree = _haze_group()
    link(shader, haze.inputs[0])
    shader = haze.outputs[0]
    if cutout:
        tr, mix, gt = n.new("ShaderNodeBsdfTransparent"), n.new("ShaderNodeMixShader"), n.new("ShaderNodeMath")
        gt.operation = "GREATER_THAN"
        gt.inputs[1].default_value = 0.5
        link(tex.outputs["Alpha"], gt.inputs[0])
        link(gt.outputs[0], mix.inputs[0])
        link(tr.outputs[0], mix.inputs[1])
        link(shader, mix.inputs[2])
        shader = mix.outputs[0]
    link(shader, out.inputs["Surface"])
    return mat
