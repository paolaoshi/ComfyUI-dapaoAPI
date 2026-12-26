"""Seedream 5.5 IMAGE node; reuse shared uploads, receipts, downloads and errors."""
import asyncio
from .dola_seedream55 import DapaoDolaSeedream55
from .seedream55_official_node import DapaoSeedream55OfficialImageNode
from . import seedream55_image as model
from . import gpt_image_2_allround_node as images
from .image_input_utils import tensor_to_png_bytes
from .node_error_utils import format_node_error

NODE_NAME = "DapaoSeedream55ImageNode"
DISPLAY_NAME = "🐠Seedream-5.5全能图像@炮老师的小课堂"


class DapaoSeedream55ImageNode:
    CATEGORY = "🤖dapaoAPI/🍬大炮AI主力维护🍬"
    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("🖼️ 图像", "🔗 图片链接", "📋 响应信息")
    FUNCTION = "generate"
    DESCRIPTION = ("Seedream 5.5文生图、单图编辑及最多六图融合；1K/2K同价0.20元/张，账户倍率另计。"
                   "参考图逐张等比缩至最长边2048。每次1张；列表由ComfyUI并发映射。比例按上游接近档位输出；无蒙版、4K或音视频参考，当前渠道无透明/拆层结果。")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "🔑 API密钥": ("STRING", {"default": "", "password": True}),
            "🤖 模型": ([model.MODEL_ID], {"default": model.MODEL_ID}),
            "📝 提示词": ("STRING", {"multiline": True, "default": "柔和自然光下的陶瓷茶壶，产品摄影"}),
            "📐 图片尺寸/比例": (list(model.RATIOS), {"default": "1:1"}),
            "🧩 清晰度": (list(model.RESOLUTIONS), {"default": "1K"}),
            "🎲 随机种": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF,
                "control_after_generate": "randomize", "tooltip": "仅控制ComfyUI缓存和本次生成身份，不发送给模型。"}),
        }, "optional": {
            "🖼️ 图像1": ("IMAGE", {"tooltip": "所有接口和批次合计最多6张，接入即为图像编辑。"}),
            "🖼️ 图像2": ("IMAGE",),
            "🖼️ 图像3": ("IMAGE",),
            "🖼️ 图像4": ("IMAGE",),
            "🖼️ 图像5": ("IMAGE",),
            "🖼️ 图像6": ("IMAGE",),
            "🔁 最大轮询秒数": ("INT", {"default": 1200, "min": 60, "max": 3600}),
            "⌛ 请求超时": ("INT", {"default": 180, "min": 30, "max": 900}),
        }}

    async def generate(self, **kwargs):
        return await asyncio.to_thread(self._generate_sync, **kwargs)

    def _generate_sync(self, **kwargs):
        try:
            key = str(kwargs.get("🔑 API密钥") or "").strip()
            if not key:
                raise ValueError("请填写妙笔API密钥。")
            if kwargs.get("🤖 模型", model.MODEL_ID) != model.MODEL_ID:
                raise ValueError("请选择seedream-5.5公开模型。")
            tensors = [kwargs.get(f"🖼️ 图像{i}") for i in range(1, 7)]
            if sum(int(t.shape[0]) if len(t.shape) == 4 else 1 for t in tensors if t is not None) > model.MAX_REFERENCES:
                raise ValueError("Seedream 5.5所有输入及批次合计最多6张参考图片。")
            blobs = [b for t in tensors if t is not None for b in tensor_to_png_bytes(t)]
            timeout = int(kwargs.get("⌛ 请求超时", 180))
            result = model.generate_image(key, kwargs.get("📝 提示词", ""), kwargs.get("🧩 清晰度", "1K"),
                kwargs.get("📐 图片尺寸/比例", "1:1"), blobs, timeout=timeout,
                max_poll_seconds=int(kwargs.get("🔁 最大轮询秒数", 1200)), execution_key=str(kwargs.get("🎲 随机种", 0)))
            items = images._extract_image_items(result)
            if len(items) != 1:
                raise RuntimeError("任务完成但未返回单张图片，请根据原任务回执恢复，不要重新提交。")
            client = images.DapaoImage2RelayClient(key, timeout)
            kind, value = items[0]
            image = images._pil_to_tensor(images._image_item_to_pil(client, kind, value))
            task = images._task_id(result)
            info = (f"✅ Seedream 5.5完成\n模型：{model.MODEL_ID}\n参考图：{len(blobs)}张\n"
                    f"实际尺寸：{image.shape[2]}×{image.shape[1]}\n基础价：0.20元/张，账户倍率另计\n任务ID：{task}")
            return image, value if kind == "url" else "", info
        except Exception as error:
            raise RuntimeError(format_node_error(error, context=__name__)) from None


NODE_CLASS_MAPPINGS = {
    NODE_NAME: DapaoSeedream55ImageNode,
    "DapaoDolaSeedream55": DapaoDolaSeedream55,
    "DapaoSeedream55OfficialImageNode": DapaoSeedream55OfficialImageNode,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    NODE_NAME: DISPLAY_NAME,
    "DapaoDolaSeedream55": "Seedream 5.5 国际版 · 生图与图层拆分",
    "DapaoSeedream55OfficialImageNode": DapaoSeedream55OfficialImageNode.DISPLAY_NAME,
}
