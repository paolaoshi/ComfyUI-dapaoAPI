"""Shared Miaobi quote and result handling, with per-clip benefit video nodes."""
import asyncio
import json
import math
import os
import re

import requests

from .dreambrush_runtime import DreamBrushHTTPError, _response_message, _transport_options, submit_json_task
from .happywan_video_node import (
    API_BASE_URL, IO, DapaoHappyWanMiaobiVideo, DapaoVideoAdapter, Wan30RelayClient,
    _HappywanOutput, _task_id, _task_state, format_node_error, prepare_audio,
    prepare_image_tensor, prepare_video, PromptServer,
)

RATIOS = ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"]
OPERATIONS = ["生成", "仅报价", "恢复原任务"]
RESTORE_FIELD = ("STRING", {"default": "", "tooltip": "选择「恢复原任务」并填入妙笔任务 ID。只查询原单。"})


def _credentials_and_task(inputs):
    key = (inputs.get("🔑 API密钥") or os.getenv("DAPAO_API_KEY", "")).strip()
    if not key:
        raise ValueError("请填写妙笔 API 密钥。")
    operation = inputs["操作"]
    task = (inputs.get("原任务ID") or "").strip()
    if operation not in OPERATIONS:
        raise ValueError("请选择生成、仅报价或恢复原任务。")
    if operation == "恢复原任务":
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task):
            raise ValueError("请填写原妙笔任务 ID。不能填入链接或其他凭证。")
        return key, task
    if task and operation == "生成":
        raise ValueError("已有任务 ID，请先选择「恢复原任务」。如确需新生成，请清空原任务 ID。")
    return key, ""


def quote_media(key, **parameters):
    if not key:
        raise ValueError("请填写妙笔 API 密钥。")
    response = requests.post(
        API_BASE_URL.rstrip("/") + "/v1/pricing/quote",
        headers={"Authorization": "Bearer " + key}, timeout=20, allow_redirects=False,
        json=parameters, **_transport_options(API_BASE_URL),
    )
    if isinstance(response.status_code, int) and not 200 <= response.status_code < 300:
        raise DreamBrushHTTPError(response.status_code, _response_message(response))
    data = response.json()
    total = data.get("total")
    if (data.get("mode") != "amount" or data.get("currency") != "CNY"
            or type(total) not in (float, int) or not math.isfinite(total) or total <= 0):
        raise ValueError("未取得可靠报价，尚未提交生成。")
    return data


def media_error(error, label):
    message = format_node_error(error, label)
    return re.sub(r"(?:https?://|/[^?\s]*\?)[^\s\"'<>]+", "<媒体地址>", message)


class QuotedVideoNode(DapaoHappyWanMiaobiVideo):
    DURATION_HINT = "固定时长，同档按条计费。"
    ASPECT_RATIOS = RATIOS
    MIN_SECONDS = 4
    MAX_SECONDS = 30
    RESOLUTIONS = ("720P",)
    MAX_MEDIA = 10
    MAX_IMAGES = 30
    RETURN_NAMES = ("视频", "任务ID", "人民币报价及用量", "视频URL")

    @classmethod
    def INPUT_TYPES(cls):
        base = super().INPUT_TYPES()["required"]
        required = {
            "🔑 API密钥": base["🔑 API密钥"], "操作": base["操作"], "提示词": base["提示词"],
            "分辨率": (list(cls.RESOLUTIONS), {"default": "720P"}),
            "比例": (cls.ASPECT_RATIOS,), "输出秒数": ("INT", {"min": cls.MIN_SECONDS, "max": cls.MAX_SECONDS,
                "step": 1, "default": 5, "tooltip": cls.DURATION_HINT}),
            "🎲 随机种": base["🎲 随机种"],
        }
        optional = {"参考图批次": ("IMAGE",)}
        for i in range(1, cls.MAX_MEDIA + 1):
            optional[f"视频{i}"] = (IO.VIDEO,)
            optional[f"音频{i}"] = ("AUDIO",)
        return {"required": required, "optional": optional}

    @staticmethod
    def quote_args(form):
        return form["seconds"], form["resolution"], form["video"]

    @classmethod
    def quote(cls, key, sec, res, video, images=0):
        if type(sec) is not int or not cls.MIN_SECONDS <= sec <= cls.MAX_SECONDS:
            raise ValueError(f"时长应为 {cls.MIN_SECONDS}～{cls.MAX_SECONDS} 整数秒。")
        if res not in cls.RESOLUTIONS or not 0 <= images <= cls.MAX_IMAGES:
            raise ValueError(f"分辨率支持 {'、'.join(cls.RESOLUTIONS)}，最多 {cls.MAX_IMAGES} 张图片。")
        return quote_media(key, model=cls.MODEL_ID, kind="video", seconds=sec, resolution=res.lower(),
                           count=1, references=images, has_reference_video=bool(video))

    def _generate_sync(self, **kw):
        try:
            return self._run(**kw)
        except Exception as exc:
            raise RuntimeError(media_error(exc, self.LABEL)) from None


class _BenefitVideo(QuotedVideoNode):
    @staticmethod
    def finish(client, key, submitted, report):
        ident = _task_id(submitted)
        queue = submitted.get("_dapao_queue") or {}
        if not ident or not re.fullmatch(r"[A-Za-z0-9_-]+", ident) or ident == queue.get("job_id"):
            receipt = queue.get("request_id") or queue.get("job_id") or "见原记录"
            raise RuntimeError(f"未获视频任务号，提交编号 {receipt}，请查原记录，勿重新生成。")
        try:
            state, _, reason = _task_state(submitted)
            if state == "failed":
                raise RuntimeError(reason or "视频生成失败")
            final = submitted if state == "completed" else client.poll(ident, 3600, 5, endpoint="/v1/videos")
            meta = final.get("metadata") or {}
            url = meta.get("url") or final.get("video_url") or final.get("result_url") or final.get("url") or ""
            direct = url if url.startswith("https://") and not url.startswith(API_BASE_URL + "/v1/videos/") else ""
            result = _HappywanOutput(direct, key, ident)
            report.update({"用量": meta.get("usage") or final.get("usage") or {}, "请求号": queue.get("request_id", "")})
            return result, ident, json.dumps(report, ensure_ascii=False), result.video_url
        except Exception as error:
            raise RuntimeError(f"请保留视频任务 ID {ident}，只恢复原任务。{error}") from error

    def _run(self, **kw):
        key = (kw.get("🔑 API密钥") or os.getenv("DAPAO_API_KEY", "")).strip()
        sec, res, ratio = kw["输出秒数"], kw["分辨率"], kw["比例"]
        prompt = kw["提示词"].strip()
        if ratio not in RATIOS or kw["操作"] not in ("生成", "仅报价"):
            raise ValueError("请检查画面比例和操作。")
        video = [kw[f"视频{i}"] for i in range(1, self.MAX_MEDIA+1) if kw.get(f"视频{i}") is not None]
        audio = [kw[f"音频{i}"] for i in range(1, self.MAX_MEDIA+1) if kw.get(f"音频{i}") is not None]
        batch = kw.get("参考图批次")
        count = int(batch.shape[0]) if batch is not None else 0
        if audio and not (count or video):
            raise ValueError("参考音频请搭配图片或视频。")
        price = self.quote(key, sec, res, video, count)
        report = {"模型": self.MODEL_ID, "分辨率": res, "输出秒数": sec,
                  "有视频参考": bool(video), "报价": price}
        if kw["操作"] == "仅报价":
            return DapaoVideoAdapter(), "", json.dumps(report, ensure_ascii=False), ""
        if not prompt:
            raise ValueError("请输入提示词。")
        client = Wan30RelayClient(key, 180, 3600)
        blobs = prepare_image_tensor(batch, prefix="reference", max_count=self.MAX_IMAGES) if count else []
        blobs.extend(prepare_video(v, max_seconds=45, target_bytes=16*1024**2)[:3] for v in video)
        blobs.extend(prepare_audio(a, max_seconds=45)[:3] for a in audio)
        urls = client.upload_many(blobs) if blobs else []
        if len(urls) != count + len(video) + len(audio) or not all(urls):
            raise ValueError("参考素材上传不完整，尚未提交生成。")
        payload = dict(model=self.MODEL_ID, prompt=prompt, ratio=ratio, resolution=res.lower(), seconds=sec)
        if count:
            payload["images"] = urls[:count]
        if video:
            payload["reference_videos"] = urls[count:count+len(video)]
        if audio:
            payload["reference_audios"] = urls[count+len(video):]
        submitted = submit_json_task(api_key=key, base_url=API_BASE_URL, endpoint="/v1/videos",
                                     payload=payload, timeout=180, max_poll_seconds=3600,
                                     recovery_salt=kw["🎲 随机种"], reuse_succeeded=True)
        return self.finish(client, key, submitted, report)


class DapaoSeedance25BenefitVideo(_BenefitVideo):
    MODEL_ID = "seedance-2-5-fuli"
    LABEL = "Seedance 2.5 福利版"
    MIN_SECONDS = 5
    DESCRIPTION = "720P，5～30 秒，按条计费。最多 30 图、10 视频、10 音频。"


class DapaoSeedance26BenefitVideo(_BenefitVideo):
    MODEL_ID = "seedance-2-6-fuli"
    LABEL = "Seedance 2.6 福利版"
    MAX_IMAGES = 10
    MAX_MEDIA = 5
    DESCRIPTION = "720P，4～30 秒，最多 10 图、5 视频、5 音频。接入视频参考时整条按视频参考档报价。"


class DapaoWan4BenefitVideo(_BenefitVideo):
    MODEL_ID = "wan4-fuli"
    LABEL = "Wan 4 福利版"
    MAX_IMAGES = 50
    MAX_SECONDS = 45
    RESOLUTIONS = ("720P", "1080P")
    DESCRIPTION = "720P、1080P，4～45 秒。最多 50 图、10 视频、10 音频。视频参考单独计价，成片可能带声。480P 暂停新建，已有任务可凭 ID 恢复。"

    @classmethod
    def INPUT_TYPES(cls):
        schema = super().INPUT_TYPES()
        schema["required"]["操作"] = (OPERATIONS,)
        # Append an optional widget to keep all saved widget positions unchanged.
        schema["optional"]["原任务ID"] = RESTORE_FIELD
        return schema

    @classmethod
    def VALIDATE_INPUTS(cls, 操作=None, 分辨率=None):
        if 操作 is not None and 操作 not in OPERATIONS:
            return "请检查操作。"
        if 操作 == "恢复原任务" or 分辨率 is None or 分辨率 in cls.RESOLUTIONS:
            return True
        return "480P 暂停新建，请手动选择 720P 或 1080P。已有任务请按原任务 ID 恢复。"

    def _run(self, **kw):
        key, task = _credentials_and_task(kw)
        if task:
            return self.finish(Wan30RelayClient(key, 180, 3600), key, {"id": task},
                               {"模型": self.MODEL_ID, "操作": "恢复原任务"})
        valid = self.VALIDATE_INPUTS(kw.get("操作"), kw.get("分辨率"))
        if valid is not True:
            raise ValueError(valid)
        return super()._run(**kw)


BENEFIT_NODES = {cls.__name__: cls for cls in (
    DapaoSeedance25BenefitVideo, DapaoSeedance26BenefitVideo, DapaoWan4BenefitVideo,
)}

if getattr(PromptServer, "instance", None) is not None:
    from aiohttp import web

    async def video_quote_response(request, models):
        try:
            form = await request.json()
            key = (form.get("key") or os.getenv("DAPAO_API_KEY", "")).strip()
            cls = models[form["node"]]
            price = await asyncio.to_thread(cls.quote, key, *cls.quote_args(form))
            return web.json_response({"total": price["total"]}, headers={"Cache-Control": "no-store"})
        except Exception:
            return web.json_response({"total": None}, status=400)

    @PromptServer.instance.routes.post("/dapao/benefit-video/quote")
    async def benefit_quote(request):
        return await video_quote_response(request, BENEFIT_NODES)
