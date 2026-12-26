"""HappyWan video generation through the existing Miaobi asset and job runtime."""
import asyncio
import json
import math
import re
import tempfile
from pathlib import Path
from urllib.parse import quote as url_quote
import os
import requests

from .wan30_official_allround_video_node import (
    ASPECT_RATIO_OPTIONS, NODE_CATEGORY, DapaoVideoAdapter, DapaoWan30OfficialAllroundVideoNode,
    IO, Wan30RelayClient, _extract_video_url, _task_id, prepare_audio, prepare_image_tensor, prepare_video,
)

from .dreambrush_runtime import submit_json_task
from .node_error_utils import format_node_error
from .media_preprocess_utils import _probe
from .seedance20_allround_video_node import API_BASE_URL, _task_state

MODES = {"文生视频": "auto", "首帧": "auto", "仅尾帧": "auto", "首尾帧": "auto",
         "全能参考": "reference", "视频编辑": "edit", "视频延长": "extend"}


class DapaoHappyWanVideo(DapaoWan30OfficialAllroundVideoNode):
    CATEGORY = NODE_CATEGORY
    MODEL_ID = "happywan"
    DEFAULT_SECONDS = "5"
    DURATION_CHOICES = ["-1"] + [str(i) for i in range(2, 46)]
    RESOLUTIONS = ("1080P", "720P", "480P")
    DESCRIPTION = "Happywan标准版，七种玩法。延长方向写在提示词中。价格按输入视频与输出视频的秒数之和计算。"
    RETURN_TYPES = (IO.VIDEO, "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("视频", "任务ID", "人民币报价及用量", "视频URL", "尾帧JPEG链接")

    @classmethod
    def INPUT_TYPES(cls):
        base = super().INPUT_TYPES()["required"]
        optional = {"首帧": ("IMAGE",), "尾帧": ("IMAGE",), "参考图批次": ("IMAGE",)}
        for i in range(1, 11):
            optional[f"视频{i}"] = (IO.VIDEO,)
            optional[f"音频{i}"] = ("AUDIO",)
        return {"required": {"🔑 API密钥": base["🔑 API密钥"], "操作": (["生成", "仅报价"],),
                "玩法": (list(MODES),), "提示词": ("STRING", {"multiline": True, "default": ""}),
                "分辨率": (list(cls.RESOLUTIONS),), "比例": (ASPECT_RATIO_OPTIONS,),
                "输出秒数": (list(cls.DURATION_CHOICES), {
                    "default": cls.DEFAULT_SECONDS,
                    "tooltip": "默认固定 5 秒，可选 2～45 整秒。选 -1 开启智能时长，按最多 45 秒预留输出费用。视频编辑必须选 -1。",
                }),
                "生成声音": ("BOOLEAN", {"default": True}), "水印": ("BOOLEAN", {"default": False}),
                "返回尾帧": ("BOOLEAN", {"default": False}), "格式": (["mp4", "mov"],),
                "🎲 随机种": base["🎲 随机种"]}, "optional": optional}

    def _generate_sync(self, **kw):
        key = (kw["🔑 API密钥"] or os.getenv("DAPAO_API_KEY", "")).strip()
        if not key:
            raise ValueError("请填写妙笔密钥")
        client = Wan30RelayClient(key, 180, 3600)
        mode = kw["玩法"]
        task = MODES[mode]
        prompt = kw["提示词"].strip()
        selected = str(kw.get("输出秒数", self.DEFAULT_SECONDS))
        if selected not in self.DURATION_CHOICES:
            raise ValueError("输出秒数请选择 2～45 整数秒或 -1（智能时长）")
        sec = int(selected)
        res = kw["分辨率"]
        if res not in self.RESOLUTIONS or kw["格式"] not in ("mp4", "mov"):
            raise ValueError("请检查所选版本支持的分辨率与格式")
        if res == "4K" and kw["格式"] != "mp4":
            raise ValueError("Happywan Prime 的 4K SDR 视频仅支持 mp4 格式")
        ratio = "adaptive" if kw["比例"] == "自适应" else kw["比例"]
        if task == "edit" and sec != -1 or task in ("edit", "extend") and ratio != "adaptive":
            raise ValueError("视频编辑请将输出秒数设为 -1（智能时长），编辑或延长请选择自适应比例")
        blobs, roles = [], []
        for name, role in (("首帧", "first_frame"), ("尾帧", "last_frame"), ("参考图批次", "reference_image")):
            image = kw.get(name)
            if image is None:
                continue
            limit = 50 if role == "reference_image" else 1
            if image.shape[0] > limit:
                raise ValueError(f"{name}最多 {limit} 张")
            images = prepare_image_tensor(image, prefix=role, max_count=limit)
            blobs.extend(images)
            roles.extend([role] * len(images))
        seconds = {"视频": 0.0, "音频": 0.0}
        for name, role in (("视频", "reference_video"), ("音频", "reference_audio")):
            for i in range(1, 11):
                media = kw.get(f"{name}{i}")
                if media is None:
                    continue
                blob = (prepare_video(media, max_seconds=45, target_bytes=16*1024**2)
                        if name == "视频" else prepare_audio(media, max_seconds=45))
                seconds[name] += blob[3]
                if not 2 <= blob[3] <= 45 or seconds[name] > 45 or len(blob[0]) > (200 if name == "视频" else 15)*1024**2:
                    raise ValueError(f"{name}单段须为2–45秒且合计最多45秒，请检查文件大小")
                roles.append(role)
                blobs.append(blob[:3])
        frames = {"文生视频": [], "首帧": ["first_frame"], "仅尾帧": ["last_frame"], "首尾帧": ["first_frame","last_frame"]}
        if mode in frames and frames[mode] != roles or mode not in frames and (not roles or any("frame" in r for r in roles)):
            raise ValueError("当前玩法的素材类型或数量不匹配")
        if task in ("edit","extend") and "reference_video" not in roles or task == "extend" and set(roles) != {"reference_video"}:
            raise ValueError("编辑需要参考视频，延长仅接受视频")
        if len(prompt) > 25000 or not (roles or prompt):
            raise ValueError("至少提供提示词或素材，提示词最多25000字")
        quote = requests.post(client.base_url.rstrip("/") + "/v1/pricing/quote", headers={"Authorization": "Bearer " + key},
                              json={"kind":"video","model":self.MODEL_ID,"count":1,"seconds":sec,"resolution":res,
                                    "reference_video_seconds":seconds["视频"]}, timeout=30)
        quote.raise_for_status()
        price = quote.json()
        if price.get("mode") not in ("amount","range") or price.get("currency") != "CNY":
            raise ValueError("未取得人民币报价")
        report = {"报价": price}
        if kw["操作"] == "仅报价":
            return DapaoVideoAdapter(), "", json.dumps(report, ensure_ascii=False), "", ""
        params = dict(reference_task_type=task, resolution=res, ratio=ratio, duration=sec, audio=kw["生成声音"],
                      watermark=kw["水印"], return_last_frame=kw["返回尾帧"], output_format=kw["格式"])
        payload = {"model":self.MODEL_ID, "prompt":prompt, "metadata":{"parameters":params}}
        if blobs:
            urls = client.upload_many(blobs)
            payload["metadata"]["input"] = {"media":[dict(type=r,url=u) for r,u in zip(roles,urls,strict=True)]}
        submitted = client.submit(payload,recovery_salt=kw["🎲 随机种"])
        ident = _task_id(submitted)
        final = submitted if _extract_video_url(submitted) else client.poll(ident,3600,5,endpoint="/v1/videos")
        url = _extract_video_url(final)
        if not url:
            raise ValueError(f"原任务 {ident} 未返回视频地址，请查询原任务")
        metadata = final.get("metadata", {})
        report["实际用量"] = metadata.get("usage", {})
        return DapaoVideoAdapter(url), ident, json.dumps(report,ensure_ascii=False), url, metadata.get("last_frame_url","")


class DapaoHappyWanPrimeVideo(DapaoHappyWanVideo):
    MODEL_ID = "happywan-prime"
    RESOLUTIONS = (*DapaoHappyWanVideo.RESOLUTIONS, "4K")
    DESCRIPTION = "Happywan Prime 优速版，按输入和输出视频时长分别计费。4K SDR 仅支持 MP4，播放需支持 HEVC。可先选择仅报价。"


LOW_COST_ID = "happywan-miaobi"
LOW_COST_INPUTS = {
    "文生视频": (),
    "单图生视频": ("首帧",),
    "首尾帧": ("首帧", "尾帧"),
    "多图参考": ("参考图批次",),
    "参考视频": ("参考视频",),
}
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4"]
RESOLUTIONS = ["720P", "480P", "1080P"]


def _miaobi_quote(key, sec, res, mode, input_seconds=0):
    if not key:
        raise ValueError("请填写妙笔密钥。")
    if type(sec) is not int or not 4 <= sec <= 45:
        raise ValueError("Happywan低价版时长必须为 4～45 整数秒。")
    if res not in RESOLUTIONS or mode not in LOW_COST_INPUTS:
        raise ValueError("请选择有效的分辨率和玩法。")
    request = dict(kind="video", model=LOW_COST_ID, count=1, seconds=sec,
                   resolution=res.lower(), has_reference_video=mode == "参考视频",
                   reference_video_seconds=input_seconds)
    response = requests.post(API_BASE_URL.rstrip("/") + "/v1/pricing/quote",
                             headers={"Authorization": "Bearer " + key}, json=request,
                             timeout=20, allow_redirects=False)
    response.raise_for_status()
    price = response.json()
    total = price.get("total")
    if (price.get("mode") != "amount" or price.get("currency") != "CNY"
            or type(total) not in (float, int) or not math.isfinite(total) or total <= 0):
        raise ValueError("人民币报价暂不可用，尚未提交生成。")
    return price


class _HappywanOutput(DapaoVideoAdapter):
    """Use the returned direct URL first, then recover the same video by ID."""

    def __init__(self, url, key, ident):
        super().__init__(url or API_BASE_URL.rstrip("/") + "/v1/videos/" + url_quote(ident, safe="") + "/content",
                         api_key=key, task_id=ident)
        self.direct = url

    def save_to(self, output_path, format="auto", codec="auto", metadata=None, **kwargs):
        destination = Path(output_path)
        with tempfile.TemporaryDirectory(dir=destination.parent, prefix="happywan-") as folder:
            temp = Path(folder) / "download.mp4"
            for direct in ([True, False] if self.direct else [False]):
                try:
                    if direct:
                        DapaoVideoAdapter(self.direct).save_to(temp)
                    else:
                        super().save_to(temp)
                    info = _probe(temp)
                    track = next((s for s in info["streams"] if s.get("codec_type") == "video"), {})
                    if (info["size"] <= 0 or not info["duration"] > 0 or "mp4" not in info["format"]
                            or not track.get("width") or not track.get("height")):
                        raise ValueError("未取得完整 MP4 视频。")
                except Exception as error:
                    if direct:
                        continue
                    reason = str(error).replace(self.direct or "https://invalid.invalid", "<视频地址>")
                    reason = re.sub(r"https?://\S+", "<视频地址>", reason)
                    raise RuntimeError(format_node_error(reason, f"视频 {self._task_id} 下载失败，请恢复原任务")) from None
                self.width, self.height = track["width"], track["height"]
                temp.replace(destination)
                return True


class DapaoHappyWanMiaobiVideo(DapaoWan30OfficialAllroundVideoNode):
    DESCRIPTION = "Happywan低价版，4～45 秒。按输出时长计价。多图参考接 1～4 张批次。恢复原任务请保持原输入和随机种。"
    RETURN_TYPES = (IO.VIDEO, "STRING", "STRING", "STRING")
    RETURN_NAMES = ("视频", "任务ID", "人民币报价及用量", "视频URL")

    @classmethod
    def INPUT_TYPES(cls):
        base = super().INPUT_TYPES()["required"]
        seed = dict(base["🎲 随机种"][1], control_after_generate="fixed",
                    tooltip="相同输入和种子复用原任务。主动更换种子才发起同参数的新生成。")
        return {"required": {
            "🔑 API密钥": base["🔑 API密钥"], "操作": (["生成", "仅报价"],),
            "玩法": (list(LOW_COST_INPUTS),), "提示词": ("STRING", {"multiline": True, "default": ""}),
            "分辨率": (RESOLUTIONS,), "比例": (RATIOS,),
            "输出秒数": ("INT", {"min": 4, "max": 45, "step": 1, "default": 5}),
            "生成声音": ("BOOLEAN", {"default": False}), "🎲 随机种": ("INT", seed),
        }, "optional": {"首帧": ("IMAGE",), "尾帧": ("IMAGE",), "参考图批次": ("IMAGE",), "参考视频": (IO.VIDEO,)}}

    def _generate_sync(self, **kw):
        try:
            return self._run(**kw)
        except Exception as error:
            raise RuntimeError(format_node_error(error, "Happywan低价版")) from error

    def _run(self, **kw):
        key = (kw.get("🔑 API密钥") or os.getenv("DAPAO_API_KEY", "")).strip()
        mode, sec, res = kw.get("玩法"), kw.get("输出秒数"), kw.get("分辨率")
        if kw.get("操作") not in ("仅报价", "生成"):
            raise ValueError("请选择生成或仅报价。")
        if kw["操作"] == "仅报价":
            price = _miaobi_quote(key, sec, res, mode)
            return DapaoVideoAdapter(), "", json.dumps({"报价": price}, ensure_ascii=False), ""
        prompt = (kw.get("提示词") or "").strip()
        if not prompt or kw.get("比例") not in RATIOS or type(kw.get("生成声音")) is not bool:
            raise ValueError("请填写提示词并检查比例和生成声音选项。")
        inputs = tuple(k for k in ("首帧", "尾帧", "参考图批次", "参考视频") if kw.get(k) is not None)
        if LOW_COST_INPUTS.get(mode) != inputs:
            raise ValueError("请仅连接当前玩法所需素材。首尾帧必须同时连接，多图参考用一个图片批次。")
        blobs = []
        seconds = 0
        for name in inputs:
            if name == "参考视频":
                if isinstance(kw[name], (tuple, list)):
                    raise ValueError("参考视频只接收一段。")
                video = prepare_video(kw[name], max_seconds=45, target_bytes=16 * 1024**2)
                blobs.append(video[:3])
                seconds = video[3]
            else:
                limit = 4 if name == "参考图批次" else 1
                if not 1 <= kw[name].shape[0] <= limit:
                    raise ValueError(f"{name}需要 1～{limit} 张图片。")
                blobs.extend(prepare_image_tensor(kw[name], prefix="happywan", max_count=limit))
        price = _miaobi_quote(key, sec, res, mode, seconds)
        client = Wan30RelayClient(key, 180, 3600)
        payload = dict(model=LOW_COST_ID, prompt=prompt, duration=sec, resolution=res.lower(),
                       aspect_ratio=kw["比例"], generate_audio=kw["生成声音"])
        if blobs:
            urls = client.upload_many(blobs)
            if len(urls) != len(blobs) or not all(urls):
                raise ValueError("上传的素材不完整，尚未提交。")
            if mode == "首尾帧":
                payload["first_frame_image"], payload["last_frame_image"] = urls
            else:
                field = {"单图生视频": "images", "多图参考": "reference_image_urls", "参考视频": "videos"}[mode]
                payload[field] = urls
        submitted = submit_json_task(api_key=key, base_url=API_BASE_URL, endpoint="/v1/videos",
                                     payload=payload, timeout=180, max_poll_seconds=3600,
                                     recovery_salt=kw["🎲 随机种"], reuse_succeeded=True)
        ident = _task_id(submitted)
        queue = submitted.get("_dapao_queue") or {}
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", ident) or ident in (".", "..") or ident == queue.get("job_id"):
            receipt = queue.get("request_id") or queue.get("job_id") or "见原记录"
            raise RuntimeError(f"没有取得有效视频任务 ID，提交编号 {receipt}，请核对原记录，勿重新生成。")
        try:
            status, _, reason = _task_state(submitted)
            if status == "failed":
                raise RuntimeError(reason or "任务未完成")
            final = submitted if status == "completed" else client.poll(ident, 3600, 5, endpoint="/v1/videos")
            metadata = final.get("metadata") or {}
            url = metadata.get("url") or final.get("video_url") or final.get("url")
            direct = url if isinstance(url, str) and url.startswith("https://") and not url.startswith(API_BASE_URL + "/v1/videos/") else ""
            video = _HappywanOutput(direct, key, ident)
            report = {"报价": price, "实际用量": metadata.get("usage") or final.get("usage") or {},
                      "请求号": queue.get("request_id", "")}
            return video, ident, json.dumps(report, ensure_ascii=False), video.video_url
        except Exception as error:
            raise RuntimeError(f"视频任务 {ident}，请保留原任务 ID。{error}") from error


try:
    from server import PromptServer
    from aiohttp import web
except ImportError:
    PromptServer = None

if getattr(PromptServer, "instance", None) is not None:
    @PromptServer.instance.routes.post("/dapao/happywan-miaobi/quote")
    async def happywan_quote(request):
        try:
            form = await request.json()
            key = (form.get("key") or os.getenv("DAPAO_API_KEY", "")).strip()
            price = await asyncio.to_thread(_miaobi_quote, key, form["seconds"], form["resolution"], form["mode"])
            return web.json_response({"total": price["total"]}, headers={"Cache-Control": "no-store"})
        except Exception:
            return web.json_response({"total": None}, status=400)
