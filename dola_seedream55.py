"""International Seedream: return original-sized layers, opacity masks and layout."""
import asyncio
import io
import json

import numpy as np
import torch
from PIL import Image

from .dreambrush_runtime import ensure_asset_references, submit_json_task
from .gpt_image_2_allround_node import DapaoImage2RelayClient
from .image_input_utils import tensor_to_png_bytes
from .node_error_utils import format_node_error

MODEL = "dola-seedream-5-5"


class DapaoDolaSeedream55:
    CATEGORY = "🤖dapaoAPI/🍬大炮AI主力维护🍬"
    FUNCTION = "generate"
    RETURN_TYPES = ("IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("图片或图层列表", "透明遮罩列表", "图层信息及文字识别JSON")
    OUTPUT_IS_LIST = (True, True, False)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "api_key": ("STRING", {"default": "", "tooltip": "妙笔普通密钥，default 分组"}),
            "prompt": ("STRING", {"multiline": True, "default": "白底上的蓝色陶瓷杯"}),
            "size": ("STRING", {"default": "1K", "tooltip": "1K、1.5K、2K 或 WIDTHxHEIGHT；拆层可用 auto"}),
            "output_format": (["png", "jpeg"],),
            "background": (["auto", "transparent", "opaque"],),
            "watermark": ("BOOLEAN", {"default": True}),
            "layer_decomposition": ("BOOLEAN", {"default": False}),
            "max_images": ("INT", {"default": 4, "min": 2, "max": 100}),
            "text_recognition": ("BOOLEAN", {"default": False}),
            "execution_key": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF, "control_after_generate": "randomize"}),
        }, "optional": {f"image_{i}": ("IMAGE",) for i in range(1, 11)}}

    async def generate(self, **params):
        return await asyncio.to_thread(self._generate, **params)

    def _generate(self, api_key, prompt, size, output_format, background, watermark,
                  layer_decomposition, max_images, text_recognition, execution_key, **inputs):
        try:
            if not api_key.strip() or (not prompt.strip() and not layer_decomposition):
                raise ValueError("请填写妙笔密钥和提示词。")
            blobs = [blob for i in range(1, 11) if inputs.get(f"image_{i}") is not None
                     for blob in tensor_to_png_bytes(inputs[f"image_{i}"])]
            if len(blobs) > 10 or (layer_decomposition and len(blobs) != 1):
                raise ValueError("参考图片最多 10 张，拆层须恰好一张。")
            if output_format == "jpeg" and background == "transparent" and not layer_decomposition:
                raise ValueError("透明输出请选择 PNG。")
            payload = dict(model=MODEL, size=size.strip(), output_format=output_format,
                           watermark=watermark, response_format="url",
                           optimize_prompt_options={"mode": "standard"})
            if prompt.strip():
                payload["prompt"] = prompt
            if not layer_decomposition:
                payload["background"] = background
            if blobs:
                payload["image"] = ensure_asset_references(api_key, [
                    (blob, f"reference-{i}.png", "image/png") for i, blob in enumerate(blobs)], timeout=180)
            if layer_decomposition:
                payload.update(layer_decomposition=True, layer_decomposition_options={
                    "max_images": max_images, "text_recognition": text_recognition})
            result = submit_json_task(api_key=api_key, endpoint="/v1/images/edits" if blobs else "/v1/images/generations",
                                      payload=payload, timeout=180, max_poll_seconds=1200,
                                      user_agent="ComfyUI-dapaoAPI/DolaSeedream55", reuse_succeeded=True,
                                      recovery_salt=str(execution_key))
            client = DapaoImage2RelayClient(api_key, 180)
            rasters, masks = [], []
            items = result.get("data") or []
            if not items:
                raise ValueError("原任务没有图片结果，请使用任务回执恢复。")
            for item in items:
                with Image.open(io.BytesIO(client.download(item["url"]))) as image:
                    rgba = np.asarray(image.convert("RGBA"), dtype=np.float32) / 255
                rasters.append(torch.from_numpy(rgba[:, :, :3].copy()).unsqueeze(0))
                masks.append(torch.from_numpy(1 - rgba[:, :, 3]).unsqueeze(0))
            return rasters, masks, json.dumps([{k:v for k,v in item.items() if k not in ('url','content_url')} for item in items], ensure_ascii=False)
        except Exception as exc:
            raise RuntimeError(format_node_error(exc, context=__name__)) from None
