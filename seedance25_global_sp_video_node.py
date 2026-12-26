"""Retired Global SP workflows can only query previously accepted tasks."""

import asyncio
import re
from urllib.parse import quote

from . import seedance20_allround_video_node as shared
from . import dreambrush_runtime
from .node_error_utils import format_node_error

MODEL_ID = "seedance-2.5-sp"
NODE_NAME = "DapaoSeedance25GlobalSPVideoNode"
DISPLAY_NAME = "🐠Seedance2.5-SP（已下架，仅查原单）@炮老师的小课堂"


class GlobalSPClient(shared.DapaoSeedanceRelayClient):
    def submit(self, payload):
        return shared.submit_json_task(
            api_key=self.api_key, base_url=self.base_url, endpoint="/v1/videos",
            payload=payload, timeout=self.timeout,
            user_agent="ComfyUI-dapaoAPI/Seedance25GlobalSP",
            error_factory=shared.DapaoSeedanceAPIError,
            interrupt_callback=(shared.comfy.model_management.throw_exception_if_processing_interrupted if shared.comfy is not None else None),
            max_poll_seconds=self.max_poll_seconds,
            recovery_salt=getattr(self, "recovery_salt", 0), reuse_succeeded=True,
        )

    def _request_json(self, method, path, **kwargs):
        # Reuse task-state/error handling, with this model's documented endpoint.
        path = path.replace("/v1/video/generations/", "/v1/videos/", 1)
        return super()._request_json(method, path, **kwargs)


class DapaoSeedance25GlobalSPVideoNode(shared.DapaoSeedance20AllroundVideoNode):
    DEPRECATED = True
    MODEL_ID = MODEL_ID
    MODEL_OPTIONS = [MODEL_ID]
    MAX_VIDEO_REFERENCES = 0
    MAX_AUDIO_REFERENCES = 0
    DURATION_OPTIONS = ["30"]
    VERSION_LABEL = "Seedance2.5 Global SP"
    USE_ASSET_LIBRARY = False
    DESCRIPTION = "Seedance 2.5 SP 已下架。填写原视频任务 ID 或 job_ 队列 ID 可继续查询，旧输入仅用于保留工作流布局。"

    @classmethod
    def INPUT_TYPES(cls):
        inputs = super().INPUT_TYPES()
        required, optional = inputs["required"], inputs["optional"]
        required["🎛️ 生成模式"] = (["自动识别", "文生视频", "图生视频"], {"default": "自动识别"})
        required["⏱️ 时长(秒)"] = (["30"], {"default": "30", "tooltip": "每次固定30秒。"})
        required["🧩 分辨率"] = (["720P", "480P", "1080P", "2K", "4K"], {"default": "720P", "tooltip": "仅保留旧工作流的显示尺寸。"})
        required["📐 视频比例"] = (["16:9", "9:16", "1:1", "3:4", "4:3", "21:9"], {"default": "16:9"})
        required["📝 提示词"][1]["tooltip"] = "最多3000个字符。"
        required.pop("🔊 生成音频", None)
        for name in ("🎬 首帧图", "🏁 尾帧图", "🎞️ 保留参考视频音轨"):
            optional.pop(name, None)
        optional["⏱️ 轮询间隔"] = ("INT", {"default": 10, "min": 10, "max": 15, "step": 1})
        for index in range(1, 10):
            optional[f"🖼️ 参考图{index}"] = ("IMAGE", {"tooltip": "已下架，查询时不读取或上传图片。"})
        optional["🆔 继续任务ID"] = ("STRING", {"default": "", "tooltip": "只查询原视频或队列任务，不创建新任务。"})
        return inputs

    async def generate(self, **kwargs):
        return await asyncio.to_thread(self._generate_sync, **kwargs)

    def _generate_sync(self, **kwargs):
        task_id = str(kwargs.get("🆔 继续任务ID") or "").strip()
        if not task_id:
            raise RuntimeError("Seedance 2.5 SP 已下架，不能提交新任务。已有订单请填写继续任务ID。")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id):
            raise RuntimeError("原任务 ID 格式无效，未发起请求。")
        api_key = str(kwargs.get("🔑 API密钥") or "").strip()
        if not api_key:
            raise RuntimeError("查询原任务需要填写妙笔API密钥。")
        stage = "查询旧任务"
        try:
            timeout = int(kwargs.get("⌛ 请求超时", 120))
            max_seconds = int(kwargs.get("🔁 最大轮询秒数", 1800))
            interval = int(kwargs.get("⏱️ 轮询间隔", 10))
            if not 10 <= interval <= 15:
                raise ValueError("Global SP轮询间隔必须在10至15秒之间。")
            if task_id.startswith("job_"):
                receipt = dreambrush_runtime.resume_queue_job(
                    api_key, task_id, timeout=timeout, max_poll_seconds=max_seconds,
                    interrupt_callback=(shared.comfy.model_management.throw_exception_if_processing_interrupted
                                        if shared.comfy is not None else None),
                )
                original = shared._task_id(receipt)
                if not original or original.startswith("job_") or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", original):
                    raise ValueError("队列结果缺少视频任务 ID，请保留队列 ID 核对原单。")
                task_id = original
            client = GlobalSPClient(api_key, timeout, max_seconds)
            final = client.poll(task_id, max_seconds, interval)
            resolution = kwargs.get("🧩 分辨率", "720P")
            ratio = kwargs.get("📐 视频比例", "16:9")
            url = shared._extract_video_url(final) or shared.API_BASE_URL + "/v1/videos/" + quote(task_id, safe="") + "/content"
            width, height = self._expected_dimensions(resolution if resolution not in ("2K", "4K") else "1080P", ratio)
            if resolution in ("2K", "4K"):
                scale = (2560 if resolution == "2K" else 3840) / max(width, height)
                width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
            info = f"Seedance 2.5 SP 已下架，本次仅查询原任务 {task_id}，未提交新生成。"
            return shared.DapaoVideoAdapter(url, width, height, api_key=api_key, task_id=task_id), task_id, info, url
        except Exception as error:
            message = format_node_error(error, context=__name__)
            if api_key:
                message = message.replace(api_key, "***")
            raise RuntimeError(f"{message}\n模型：{MODEL_ID}；阶段：{stage}；任务ID：{task_id or '未取得'}") from None


NODE_CLASS_MAPPINGS = {NODE_NAME: DapaoSeedance25GlobalSPVideoNode}
NODE_DISPLAY_NAME_MAPPINGS = {NODE_NAME: DISPLAY_NAME}
