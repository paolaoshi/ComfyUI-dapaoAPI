"""Generate a text-only OVI SVG and keep the original vector file."""
import asyncio
import base64
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .gpt_image_2_allround_node import DapaoImage2RelayClient, NODE_CATEGORY
from .gpt_image_26_allround_node import OVI_MODELS
from .node_error_utils import format_node_error


def validated_svg(data):
    """Only save static SVG with local fragment references."""
    if not isinstance(data, str) or len(data) > 44 * 1024 * 1024:
        raise ValueError("没有收到有效的 SVG 原件。")
    raw = base64.b64decode(data, validate=True)
    text = raw.decode("utf-8-sig")
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?(?!xml\s)", text, re.I):
        raise ValueError("SVG 含外部声明。")
    root = ET.fromstring(text)
    ns = "{http://www.w3.org/2000/svg}"
    if root.tag not in ("svg", ns + "svg"):
        raise ValueError("返回文件不是 SVG。")
    allowed = set(("svg g defs title desc path rect circle ellipse line polyline polygon text tspan textPath use symbol "
                   "clipPath mask linearGradient radialGradient stop pattern marker filter style feBlend feColorMatrix "
                   "feComponentTransfer feComposite feConvolveMatrix feDiffuseLighting feDisplacementMap feDistantLight "
                   "feDropShadow feFlood feFuncA feFuncB feFuncG feFuncR feGaussianBlur feMerge feMergeNode "
                   "feMorphology feOffset fePointLight feSpecularLighting feSpotLight feTile feTurbulence").split())
    for element in root.iter():
        tag = element.tag.removeprefix(ns)
        if tag not in allowed:
            raise ValueError("SVG 含无法安全保存的元素。")
        values = list(element.attrib.values())
        if tag == "style":
            values.append("".join(element.itertext()))
        for key, value in element.attrib.items():
            attr = key.rsplit("}", 1)[-1].lower()
            if attr.startswith("on") or attr in ("src", "base") or (attr == "href" and not re.fullmatch(r"#[\w:.-]+", value)):
                raise ValueError("SVG 含活动属性或外部链接。")
        for value in values:
            if re.search(r"@|javascript:|data:|https?:|//|\\|/\*|animation\s*:", value, re.I):
                raise ValueError("SVG 含活动样式或外部资源。")
            for fragment in re.findall(r"url\(([^)]*)\)", value, re.I):
                if not re.fullmatch(r"#[\w:.-]+", fragment.strip().strip(chr(34) + chr(39))):
                    raise ValueError("SVG 引用了外部文件。")
    return raw


class DapaoOviSvgNode:
    CATEGORY = NODE_CATEGORY
    FUNCTION = "generate"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("SVG 源码", "SVG 文件路径")
    OUTPUT_NODE = True
    DESCRIPTION = "使用妙笔默认分组密钥，以文字生成静态矢量图，保存到 ComfyUI 输出目录。绘图和 SVG 代码用量均按 Token 结算。"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "🔑 API密钥": ("STRING", {"default": "", "placeholder": "妙笔 API 密钥"}),
            "🤖 模型": (list(OVI_MODELS),),
            "📝 提示词": ("STRING", {"multiline": True, "default": ""}),
            "尺寸": (["1024x640", "1024x1024"],),
            "画质": (["low", "medium", "high"],),
            "🎲 随机种": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF, "control_after_generate": "randomize"}),
        }}

    async def generate(self, **kwargs):
        try:
            return await asyncio.to_thread(self._generate_sync, **kwargs)
        except Exception as error:
            raise RuntimeError(format_node_error(str(error), context=__name__)) from error

    def _generate_sync(self, **kwargs):
        import folder_paths
        model, size, quality = kwargs["🤖 模型"], kwargs["尺寸"], kwargs["画质"]
        prompt, key = kwargs["📝 提示词"].strip(), kwargs["🔑 API密钥"].strip()
        if not key or not prompt:
            raise ValueError("请填写妙笔 API 密钥和绘图提示词。")
        if model not in OVI_MODELS or size not in ("1024x640", "1024x1024") or quality not in ("low", "medium", "high"):
            raise ValueError("请选择有效的 OVI SVG 模型、画质和尺寸。")
        directory = Path(folder_paths.get_output_directory()) / "dapao_ovi"
        directory.mkdir(parents=True, exist_ok=True)
        response = DapaoImage2RelayClient(key, 900).generate({
            "model": model, "prompt": prompt, "size": size, "quality": quality, "n": 1,
            "response_format": "b64_json", "output_format": "svg", "svg": {"model": "gpt-4.1-mini"},
        })
        raw = validated_svg(response["data"][0].get("b64_json"))
        path = directory / (uuid.uuid4().hex + ".svg")
        with path.open("xb") as stream:
            stream.write(raw)
        return raw.decode("utf-8-sig"), str(path)


NODE_CLASS_MAPPINGS = {"DapaoOviSvgNode": DapaoOviSvgNode}
NODE_DISPLAY_NAME_MAPPINGS = {"DapaoOviSvgNode": "🦁GPT Image 2.6 OVI SVG 文生图@炮老师的小课堂"}
