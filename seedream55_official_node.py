"""ComfyUI adapter for the official Seedream 5.5 image and layer model."""
import asyncio
import io
import json
import os
import re
import threading

import numpy as np
import torch
from PIL import Image

from . import dreambrush_runtime as runtime
from . import seedream55_official as model
from .gpt_image_2_allround_node import DapaoImage2RelayClient, comfy
from .image_input_utils import IMAGE_429_HINT, tensor_to_png_bytes
from .node_error_utils import format_node_error


def _spec(params, references):
    mode = params.get("玩法", "生图与编辑")
    if mode not in ("生图与编辑", "图层拆分"):
        raise ValueError("请在生图与编辑、图层拆分中选择。")
    layers = mode == "图层拆分"
    size = model.resolve_size(
        layers=layers,
        resolution=params.get("拆层清晰度", "auto") if layers else params.get("🧩 清晰度", "1K"),
        ratio=params.get("📐 图片尺寸/比例", "自动"),
        width=params.get("宽度"), height=params.get("高度"))
    return model.quote_spec(size, references, layers, params.get("最多输出张数", 4))


def _credentials(params):
    key = (params.get("🔑 API密钥") or os.getenv("DAPAO_API_KEY", "")).strip()
    if not key:
        raise ValueError("请填写妙笔 API 密钥。")
    return key


def _output(key, result, report, timeout):
    items = result.get("data")
    if not isinstance(items, list) or not 1 <= len(items) <= model.MAX_LAYERS:
        raise RuntimeError("原任务没有有效的图片列表。")
    client = DapaoImage2RelayClient(key, timeout)
    images, masks, metadata = [], [], []
    for item in items:
        url = item.get("url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise RuntimeError("图像结果缺少下载地址。")
        with Image.open(io.BytesIO(client.download(url))) as image:
            rgba = np.asarray(image.convert("RGBA"), dtype=np.float32) / 255
        images.append(torch.from_numpy(rgba[:, :, :3].copy()).unsqueeze(0))
        masks.append(torch.from_numpy(1 - rgba[:, :, 3]).unsqueeze(0))
        # Keep original order, geometry and structured OCR. Never include expiring links in reports.
        layer = {k: v for k, v in item.items() if not k.endswith("url") and k != "b64_json"}
        layer["width"], layer["height"] = rgba.shape[1], rgba.shape[0]
        metadata.append(layer)
    report["输出张数"] = len(items)
    report["用量"] = result.get("usage", {})
    return (images, masks, json.dumps(metadata, ensure_ascii=False), report["任务ID"],
            json.dumps(report, ensure_ascii=False))


class DapaoSeedream55OfficialImageNode:
    MODEL_ID = model.MODEL_ID
    DISPLAY_NAME = "🐠Seedream 5.5 官方版 · 生图与图层拆分@炮老师的小课堂"
    CATEGORY = "🤖dapaoAPI/🍬大炮AI主力维护🍬"
    FUNCTION = "generate"
    RETURN_TYPES = ("IMAGE", "MASK", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("图片或图层列表", "透明遮罩列表", "图层和文字识别JSON", "任务ID", "人民币报价及用量")
    OUTPUT_IS_LIST = (True, True, False, False, False)
    DESCRIPTION = ("输入 0～10 张图片，自动识别文生图、单图编辑或多图融合。拆层输入恰好 1 张，可返回文字识别。"
                   "多个输出保留各自尺寸，遮罩值 1 为透明。界面按连线估价，生成前按去重后的参考图张数重新询价。")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "🔑 API密钥": ("STRING", {"default": "", "password": True}),
            "🤖 模型": ([model.MODEL_ID],),
            "操作": (["生成", "仅报价", "恢复原任务"],),
            "原任务ID": ("STRING", {"default": "", "tooltip": "恢复时填 job_ 开头的任务 ID，仅查询原单。"}),
            "玩法": (["生图与编辑", "图层拆分"],),
            "📝 提示词": ("STRING", {"multiline": True, "default": "", "lazy": True,
                                 "tooltip": "生图或编辑必填。拆层留空可自动识别各主体。"}),
            "🧩 清晰度": ([*model.RESOLUTIONS, "自定义像素"],),
            "📐 图片尺寸/比例": (["自动", *model.PIXELS], {"tooltip": "自动由模型按提示词选择比例。"}),
            "宽度": ("INT", {"default": 1024, "min": 1, "max": 11520}),
            "高度": ("INT", {"default": 1024, "min": 1, "max": 11520}),
            "图像格式": (["png", "jpeg"],),
            "背景": (["auto", "transparent", "opaque"], {"tooltip": "自动、透明或不透明。透明需要 PNG。"}),
            "拆层清晰度": (["auto", *model.RESOLUTIONS],),
            "最多输出张数": ("INT", {"default": 4, "min": 2, "max": model.MAX_LAYERS,
                                  "tooltip": "上限包含底图。费用按实际输出逐张结算。"}),
            "文字识别": ("BOOLEAN", {"default": False, "tooltip": "拆层时保留文字图层的富文本 OCR。"}),
            "水印": ("BOOLEAN", {"default": False}),
            "仅报价参考图张数": ("INT", {"default": 0, "min": 0, "max": model.MAX_REFERENCES,
                                     "tooltip": "仅报价时填写参考图总数，无需上传。拆层固定 1 张。"}),
            "🎲 随机种": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF,
                                "control_after_generate": "fixed",
                                "tooltip": "仅标识任务。同参数和随机种复用原单，需要重新生成时再更改。"}),
        }, "optional": {
            **{f"🖼️ 图像{i}": ("IMAGE", {"lazy": True, "tooltip": "按接口编号和批次顺序传入，最长边压至 2048。"})
               for i in range(1, model.MAX_REFERENCES + 1)},
            "🔁 最大轮询秒数": ("INT", {"default": 1200, "min": 60, "max": 3600}),
            "⌛ 请求超时": ("INT", {"default": 180, "min": 30, "max": 900}),
        }}

    @classmethod
    def IS_CHANGED(cls, **params):
        return False if params.get("操作") == "生成" else float("nan")

    def check_lazy_status(self, **params):
        if params.get("操作") != "生成" or (params.get("原任务ID") or "").strip():
            return []
        return [key for key, value in params.items() if value is None]

    async def generate(self, **params):
        stop = threading.Event()
        try:
            return await asyncio.to_thread(self._generate, params, stop)
        except asyncio.CancelledError:
            stop.set()
            raise

    def _generate(self, params, stop):
        def check_interrupt():
            if stop.is_set():
                raise InterruptedError("已停止本地等待。")
            if comfy is not None:
                comfy.model_management.throw_exception_if_processing_interrupted()

        job = (params.get("原任务ID") or "").strip()
        try:
            key = _credentials(params)
            if params.get("🤖 模型", self.MODEL_ID) != self.MODEL_ID:
                raise ValueError("请选择 Seedream 5.5 官方版。")
            operation = params.get("操作", "生成")
            timeout = int(params.get("⌛ 请求超时", 180))
            wait = int(params.get("🔁 最大轮询秒数", 1200))
            report = {"模型": self.MODEL_ID, "操作": operation}
            if operation == "恢复原任务":
                result = runtime.resume_queue_job(key, job, timeout=timeout, max_poll_seconds=wait,
                                                  interrupt_callback=check_interrupt)
            elif operation == "仅报价":
                refs = 1 if params.get("玩法") == "图层拆分" else params.get("仅报价参考图张数", 0)
                spec = _spec(params, refs)
                report.update(规格=spec, 报价=model.quote(key, spec))
                return [], [], "[]", "", json.dumps(report, ensure_ascii=False)
            elif operation == "生成":
                if job:
                    raise ValueError("已填写原任务 ID，请选择恢复原任务。新生成请先清空原任务 ID。")
                inputs = [params[f"🖼️ 图像{i}"] for i in range(1, model.MAX_REFERENCES + 1)
                          if params.get(f"🖼️ 图像{i}") is not None]
                if any(len(t.shape) != 4 or t.shape[0] < 1 for t in inputs):
                    raise ValueError("请输入非空 IMAGE 批次。")
                spec = _spec(params, sum(int(t.shape[0]) for t in inputs))
                payload = model.build_request(
                    spec, params.get("📝 提示词") or "", output_format=params.get("图像格式", "png"),
                    background=params.get("背景", "auto"), watermark=params.get("水印", False),
                    ocr=params.get("文字识别", False))
                # The asset cache reuses identical input bytes; count every distinct asset once.
                blobs = list(dict.fromkeys(blob for t in inputs for blob in tensor_to_png_bytes(t)))
                spec["references"] = len(blobs)
                result, details = model.generate(key, spec, payload, blobs, timeout=timeout,
                                                max_poll_seconds=wait, execution_key=params.get("🎲 随机种", 0),
                                                interrupt_callback=check_interrupt)
                report.update(规格=spec, **details)
                job = runtime.queue_job_metadata(result).get("job_id", "")
            else:
                raise ValueError("请选择生成、仅报价或恢复原任务。")
            report["任务ID"] = job
            return _output(key, result, report, timeout)
        except Exception as error:
            message = format_node_error(error, context=__name__)
            message = re.sub(r"https?://[^\s\"'<>]+", "<媒体地址>", message)
            if "429" in message and "2048" not in message:
                message += "\n" + IMAGE_429_HINT
            if re.fullmatch(r"job_[A-Za-z0-9_-]{1,120}", job):
                message += f"\n请使用「恢复原任务」查询 {job}，不要重新提交。"
            raise RuntimeError(message) from None


try:
    from server import PromptServer
except ImportError:
    PromptServer = None

if getattr(PromptServer, "instance", None) is not None:
    from aiohttp import web

    @PromptServer.instance.routes.post("/dapao/seedream55-official/quote")
    async def official_quote(request):
        try:
            form = await request.json()
            spec = _spec(form, form["references"])
            price = await asyncio.to_thread(model.quote, _credentials(form), spec)
            return web.json_response(price, headers={"Cache-Control": "no-store"})
        except Exception:
            return web.json_response({"mode": "unavailable"}, status=400, headers={"Cache-Control": "no-store"})
