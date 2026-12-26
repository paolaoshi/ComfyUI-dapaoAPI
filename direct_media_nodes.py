"""Video and voice nodes on Miaobi's asynchronous media API."""

import asyncio
from functools import partial
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import weakref
from urllib.parse import urlsplit

import requests

from . import dreambrush_runtime as runtime
from .benefit_video_node import QuotedVideoNode, media_error, quote_media
from .happywan_video_node import (
    API_BASE_URL, DapaoHappyWanMiaobiVideo, DapaoVideoAdapter, PromptServer, Wan30RelayClient,
    _task_id, _task_state, prepare_image_tensor,
)
from .image_input_utils import tensor_to_png_bytes
from .media_preprocess_utils import _probe
from .seedance20_allround_video_node import NODE_CATEGORY, _audio_to_wav_bytes, _video_to_bytes

OPERATIONS = ["生成", "仅报价", "恢复原任务"]
RESTORE_FIELD = ("STRING", {"default": "", "tooltip": "选择「恢复原任务」并填入妙笔任务 ID。只查询原单。"})
LINK_FIELD = ("STRING", {"forceInput": True, "tooltip": "连接公网文件链接，每行一个。先用本地输入，再按行加入链接。"})


def _quote_only(report):
    # Skip downstream SaveVideo / SaveAudio when there is only a price.
    try:
        from comfy_execution.graph_utils import ExecutionBlocker
        empty = ExecutionBlocker(None)
    except ImportError:
        empty = None
    return empty, "", json.dumps(report, ensure_ascii=False), ""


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


def _public_link(value, *, secure=False):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        raise ValueError("素材地址无效，请使用可公开读取的文件链接。")
    parsed = urlsplit(value)
    host = (parsed.hostname or "").rstrip(".").lower()
    if (not host or parsed.scheme not in (("https",) if secure else ("https", "http"))
            or parsed.username is not None or host == "localhost" or host.endswith(".localhost")
            or "\\" in parsed.netloc):
        raise ValueError("请使用无登录信息的公网文件链接。")
    try:
        address = ip_address(host)
    except ValueError:
        if "." not in host:
            raise ValueError("请使用公网文件链接。") from None
    else:
        if not address.is_global:
            raise ValueError("请使用公网文件链接。")
    return value


def _links(inputs, name):
    return [_public_link(line.strip()) for line in (inputs.get(name) or "").splitlines() if line.strip()]


def _upload_muse_inputs(key, blobs, payload):
    # A new upload may return a different signed link for identical bytes.
    # Resolve digests only after the durable queue has ruled out recovery.
    urls = {}
    for digest, blob in blobs.items():
        kind = blob.mime_type.split("/", 1)[0]
        gate = runtime._IMAGE_UPLOAD_GATE if kind == "image" else runtime._LARGE_UPLOAD_GATE
        response = runtime._request_with_retry(
            "POST", API_BASE_URL + "/v1/assets/uploads?model=muse2",
            headers={"Authorization": "Bearer " + key},
            files={"file": (blob.filename, blob.content, blob.mime_type)},
            timeout=180, attempts=1, allow_redirects=False, gate=gate,
        )
        if not 200 <= response.status_code < 300:
            message = runtime._friendly_asset_error(
                response.status_code, runtime._response_message(response), kind, retried=False
            )
            raise runtime.DreamBrushHTTPError(response.status_code, message)
        urls[digest] = _public_link(response.json().get("url"), secure=True)
    if "first_frame" in payload:
        payload["first_frame"] = urls.get(payload["first_frame"], payload["first_frame"])
    for field in ("reference_images", "reference_videos", "reference_audios"):
        if field in payload:
            payload[field] = [urls.get(item, item) for item in payload[field]]
    return payload


def _queue(key, payload, seed, prepare=None):
    return runtime.submit_json_task(
        api_key=key, base_url=API_BASE_URL, endpoint="/v1/videos", payload=payload,
        timeout=180, max_poll_seconds=3600, recovery_salt=seed, reuse_succeeded=True,
        prepare_submission=prepare,
    )


class _DirectMedia:
    @classmethod
    def IS_CHANGED(cls, **kw):
        # Recheck the latest price / original job even for unchanged widgets.
        return float("nan") if kw.get("操作") != "生成" else False

    def check_lazy_status(self, **kw):
        # Previewing a price or resuming a task must not execute connected AI
        # nodes just to prepare references or read new text.
        if kw.get("操作") != "生成" or (kw.get("原任务ID") or "").strip():
            return []
        return [name for name, value in kw.items() if value is None]


class DapaoKling45VideoNode(_DirectMedia, QuotedVideoNode):
    MODEL_ID = "kling-4.5-preview"
    LABEL = "可灵 4.5 Preview"
    DISPLAY_NAME = "🐠可灵 4.5 Preview 全能视频@炮老师的小课堂"
    DESCRIPTION = "文字、首帧、首尾帧，或把本人已完成的 480P 样片转为 1080P。恢复原任务只查询已提交的视频。"
    RESOLUTIONS = ("480P", "1080P")
    ASPECT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]
    MIN_SECONDS, MAX_SECONDS, MAX_IMAGES, MAX_MEDIA = 3, 45, 2, 0
    DURATION_HINT = "3～45 整数秒，默认 5 秒。图生沿用首帧画幅，转正片继承样片时长。"
    RETURN_TYPES = QuotedVideoNode.RETURN_TYPES + ("STRING",)
    RETURN_NAMES = QuotedVideoNode.RETURN_NAMES + ("水印版URL",)

    @classmethod
    def INPUT_TYPES(cls):
        base = super().INPUT_TYPES()["required"]
        base.update({
            "操作": (OPERATIONS,), "原任务ID": RESTORE_FIELD,
            "模式": (["文生或图生", "样片转正片"],),
            "样片任务ID": ("STRING", {"default": "", "tooltip": "填入 480P 样片的妙笔任务 ID。转正片单独创建新任务。"}),
            "分辨率": (list(cls.RESOLUTIONS), {"default": "480P"}),
            "水印": ("BOOLEAN", {"default": False, "tooltip": "同时返回水印版下载链接，主视频不变。"}),
        })
        base["提示词"][1]["lazy"] = True
        fields = {name: ("IMAGE", {"lazy": True}) for name in ("首帧", "尾帧")}
        fields.update({name: ("STRING", {"lazy": True, "forceInput": True})
                       for name in ("首帧链接", "尾帧链接")})
        return {"required": base, "optional": fields}

    def check_lazy_status(self, **kw):
        if kw.get("模式") == "样片转正片" or (kw.get("样片任务ID") or "").strip():
            return []
        return super().check_lazy_status(**kw)

    @staticmethod
    def quote_args(form):
        return form["seconds"], form["resolution"], False, 0, form.get("draft")

    @classmethod
    def quote(cls, key, sec, res, video, images=0, draft=None):
        if draft is None:
            return super().quote(key, sec, res, video, images)
        if not re.fullmatch(r"task_[a-zA-Z0-9_-]{1,123}", draft):
            raise ValueError("请填写尚未过期的 480P 样片任务 ID。")
        return quote_media(key, kind="video", model=cls.MODEL_ID, count=1, draft_task_id=draft)

    def _run(self, **kw):
        key, task = _credentials_and_task(kw)
        client = Wan30RelayClient(key, 180, 3600)
        report = {"模型": self.MODEL_ID, "操作": kw["操作"]}
        if task:
            return _finish(client, {"id": task}, report, kling=True)
        if kw["模式"] not in ("文生或图生", "样片转正片"):
            raise ValueError("请确认生成模式。")
        if kw.keys() - self.INPUT_TYPES()["required"].keys() - self.INPUT_TYPES()["optional"].keys():
            raise ValueError("请仅使用可灵 4.5 支持的参数。")
        if type(kw.get("水印")) is not bool:
            raise ValueError("请选择是否需要水印版。")
        draft = (kw.get("样片任务ID") or "").strip()
        if kw["模式"] != "样片转正片":
            if draft:
                raise ValueError("已填样片任务 ID，请选择样片转正片或清空后再生成。")
            draft = None
        frames = [("首帧", "first_frame"), ("尾帧", "last_frame")]
        count = sum(kw.get(name) is not None or bool(kw.get(name + "链接")) for name, _ in frames)
        report["报价"] = self.quote(key, kw["输出秒数"], kw["分辨率"], False, count, draft)
        if kw["操作"] == "仅报价":
            return _quote_only(report) + ("",)
        payload = {"model": self.MODEL_ID, "watermark": kw["水印"]}
        if draft:
            payload["draft_task_id"] = draft
        else:
            prompt = (kw.get("提示词") or "").strip()
            if not prompt or sum(22 if ch.isascii() else 52 for ch in prompt) > 52000 * 22:
                raise ValueError("请填写有效提示词，最多 22000 个中文或 52000 个英文字符。")
            payload.update(prompt=prompt, seconds=kw["输出秒数"], resolution=kw["分辨率"].lower())
            blobs = {}
            for name, field in frames:
                tensor = kw.get(name)
                link = (kw.get(name + "链接") or "").strip()
                if tensor is not None:
                    if link or tensor.shape[0] != 1:
                        raise ValueError(f"{name}只能提供一张本地图片或一个链接。")
                    h, w = tensor.shape[1:3]
                    if min(w, h) < 300 or not 0.4 <= w / h <= 2.5:
                        raise ValueError(f"{name}宽高均需至少 300 像素，宽高比应在 2:5 至 5:2。")
                    data = tensor_to_png_bytes(tensor)[0]
                    if len(data) > 30 * 1024 ** 2:
                        raise ValueError(f"{name}不能超过 30 MB。")
                    blob = runtime.AssetBlob(data, field + ".png", "image/png")
                    blobs[field] = blob
                    payload[field] = "sha256:" + blob.sha256
                elif link:
                    payload[field] = (link if re.fullmatch(r"asset://file-[A-Za-z0-9_-]{1,128}", link)
                                      else _public_link(link, secure=True))
            if "first_frame" not in payload:
                if "last_frame" in payload:
                    raise ValueError("使用尾帧时请连接首帧。")
                if kw["比例"] not in self.ASPECT_RATIOS:
                    raise ValueError("请选择支持的画面比例。")
                payload["ratio"] = kw["比例"]
            if blobs:
                return _finish(client, _queue(key, payload, kw["🎲 随机种"],
                                              partial(_upload_kling_frames, key, blobs)), report, kling=True)
        return _finish(client, _queue(key, payload, kw["🎲 随机种"]), report, kling=True)


def _upload_kling_frames(key, blobs, payload):
    refs = runtime.ensure_asset_references(key, list(blobs.values()), base_url=API_BASE_URL)
    if len(refs) != len(blobs):
        raise ValueError("未获得所有首尾帧的素材编号。")
    payload.update(zip(blobs, refs))
    return payload


class DapaoMuse2VideoNode(_DirectMedia, QuotedVideoNode):
    MODEL_ID = "muse2"
    LABEL = "Muse 2"
    DISPLAY_NAME = "🐠Muse 2 全能视频@炮老师的小课堂"
    ASPECT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "16:10", "1:2", "9:21"]
    MIN_SECONDS = 1
    MAX_SECONDS = 60
    MAX_IMAGES = 20
    MAX_MEDIA = 5
    DURATION_HINT = "按请求的整数秒数计费，参考视频不加价。"
    DESCRIPTION = "720P，1～60 秒。可接一张首帧及多模态参考，含首帧最多 20 图、5 视频、5 音频。可单独参考音频。"

    @classmethod
    def INPUT_TYPES(cls):
        schema = super().INPUT_TYPES()
        schema["required"].update({"操作": (OPERATIONS,), "原任务ID": RESTORE_FIELD})
        schema["optional"] = {
            "首帧": ("IMAGE",), **schema["optional"],
            "首帧链接": LINK_FIELD, "参考图链接": LINK_FIELD, "参考视频链接": LINK_FIELD, "参考音频链接": LINK_FIELD,
        }
        schema["required"]["提示词"][1]["lazy"] = True
        for name, (kind, *options) in schema["optional"].items():
            schema["optional"][name] = (kind, dict(options[0] if options else {}, lazy=True))
        return schema

    def _run(self, **kw):
        key, task = _credentials_and_task(kw)
        client = Wan30RelayClient(key, 180, 3600)
        if task:
            return _finish(client, {"id": task}, {"模型": self.MODEL_ID, "操作": "恢复原任务"})
        schema = self.INPUT_TYPES()
        if kw.keys() - schema["required"].keys() - schema["optional"].keys():
            raise ValueError("Muse 2 不支持尾帧、样片或额外参数。")
        ratio, seconds, resolution = kw["比例"], kw["输出秒数"], kw["分辨率"]
        if ratio not in self.ASPECT_RATIOS:
            raise ValueError("请选择 Muse 2 支持的画面比例。")
        first, batch = kw.get("首帧"), kw.get("参考图批次")
        first_urls = _links(kw, "首帧链接")
        image_urls = _links(kw, "参考图链接")
        video_urls = _links(kw, "参考视频链接")
        audio_urls = _links(kw, "参考音频链接")
        videos = [kw[f"视频{i}"] for i in range(1, 6) if kw.get(f"视频{i}") is not None]
        audios = [kw[f"音频{i}"] for i in range(1, 6) if kw.get(f"音频{i}") is not None]
        if batch is not None and batch.shape[0] < 1:
            raise ValueError("参考图批次为空。")
        if len(first_urls) > 1 or (first is not None and (first.shape[0] != 1 or first_urls)):
            raise ValueError("最多一张首帧，请在本地图片和链接中选择一种。")
        if len(videos) + len(video_urls) > self.MAX_MEDIA or len(audios) + len(audio_urls) > self.MAX_MEDIA:
            raise ValueError("本地素材和链接合计最多 5 个视频和 5 个音频。")
        count = len(first_urls) + int(first is not None) + len(image_urls) + (int(batch.shape[0]) if batch is not None else 0)
        price = self.quote(key, seconds, resolution, videos or video_urls, count)
        report = {"模型": self.MODEL_ID, "分辨率": resolution, "输出秒数": seconds, "报价": price}
        if kw["操作"] == "仅报价":
            return _quote_only(report)
        prompt = kw["提示词"].strip()
        if not prompt:
            raise ValueError("请输入提示词。")
        payload = dict(model=self.MODEL_ID, prompt=prompt, ratio=ratio, resolution=resolution.lower(), seconds=seconds)
        blobs = {}

        def add_blob(content, name, mime):
            blob = runtime.AssetBlob(content, name, mime)
            if not content:
                raise ValueError("素材为空，尚未提交生成。")
            runtime.AssetClient._validate_size(blob)
            digest = "sha256:" + blob.sha256
            blobs[digest] = blob
            return digest

        for tensor, field, urls in ((first, "first_frame", first_urls), (batch, "reference_images", image_urls)):
            refs = []
            if tensor is not None:
                for i, data in enumerate(tensor_to_png_bytes(tensor)):
                    if len(data) > 10 * 1024**2:
                        refs.append(add_blob(*prepare_image_tensor(tensor[i:i+1], prefix=field, max_count=1)[0]))
                    else:
                        refs.append(add_blob(data, f"{field}_{i}.png", "image/png"))
            refs.extend(urls)
            if refs:
                payload[field] = refs[0] if field == "first_frame" else refs
        refs = []
        for i, video in enumerate(videos):
            url = getattr(video, "video_url", "")
            if url and not url.startswith(API_BASE_URL + "/"):
                refs.append(_public_link(url))
                continue
            content = _video_to_bytes(video)
            if content[4:8] != b"ftyp":
                raise ValueError("请连接 MP4 格式的参考视频。")
            refs.append(add_blob(content, f"reference_{i}.mp4", "video/mp4"))
        if refs or video_urls:
            payload["reference_videos"] = refs + video_urls
        if audios or audio_urls:
            payload["reference_audios"] = [
                add_blob(_audio_to_wav_bytes(audio), f"reference_{i}.wav", "audio/wav")
                for i, audio in enumerate(audios)
            ] + audio_urls
        submitted = _queue(key, payload, kw["🎲 随机种"], partial(_upload_muse_inputs, key, blobs))
        return _finish(client, submitted, report)


def _result_link(result):
    url = (result.get("metadata") or {}).get("url")
    if not isinstance(url, str) or not url or url.startswith(API_BASE_URL + "/"):
        raise ValueError("未取得成品直链，请保留原任务号核对。")
    return _public_link(url, secure=True)


def _read_direct(client, ident, url, reader):
    """Never pass the API key to media hosts. Refresh an expired link only by job ID."""
    try:
        return reader(url), url
    except requests.HTTPError as error:
        if getattr(error.response, "status_code", 0) not in (401, 403, 404, 410):
            raise
    refreshed = _result_link(client.poll(ident, 3600, 5, endpoint="/v1/videos"))
    if refreshed == url:
        raise RuntimeError("直链已失效，原单暂无新链接。请保留任务 ID 核对。")
    return reader(refreshed), refreshed


class _DirectVideoOutput(DapaoVideoAdapter):
    def __init__(self, url, client, ident):
        super().__init__(url)
        self.client = client
        self.ident = ident
        self._lock = threading.Lock()
        self._cache = None

    def _local_file(self):
        # SaveVideo asks for the actual size before saving. Reuse the same
        # verified download for both calls, including simultaneous consumers.
        with self._lock:
            if self._cache:
                return Path(self._cache.name) / "media.mp4"
            folder = tempfile.TemporaryDirectory(prefix="muse2-")
            try:
                temp = Path(folder.name) / "media.mp4"
                _, self.video_url = _read_direct(
                    self.client, self.ident, self.video_url, lambda url: DapaoVideoAdapter(url).save_to(temp)
                )
                info = _probe(temp)
                track = next((s for s in info["streams"] if s.get("codec_type") == "video"), {})
                if ("mp4" not in info["format"] or not info["duration"] > 0
                        or not track.get("width") or not track.get("height")):
                    raise ValueError("视频下载不完整。")
                self.width, self.height = track["width"], track["height"]
                self._cache = folder
                weakref.finalize(self, folder.cleanup)
                return temp
            except Exception as error:
                folder.cleanup()
                raise RuntimeError(
                    f"视频 {self.ident} 下载失败，请恢复原任务。{media_error(error, '视频下载')}"
                ) from None

    def get_dimensions(self):
        self._local_file()
        return self.width, self.height

    def get_stream_source(self):
        return str(self._local_file())

    def save_to(self, output_path, format="auto", codec="auto", metadata=None, **kwargs):
        source = self._local_file()
        destination = Path(output_path)
        with tempfile.TemporaryDirectory(dir=destination.parent, prefix="muse2-") as folder:
            temp = Path(folder) / "media.mp4"
            shutil.copyfile(source, temp)
            temp.replace(destination)
        return True


def _decode_audio(url):
    import av
    import torch

    with tempfile.SpooledTemporaryFile(max_size=16 * 1024**2) as file:
        with requests.get(url, timeout=180, stream=True) as response:
            response.raise_for_status()
            for chunk in response.iter_content(chunk_size=1024**2):
                file.write(chunk)
        file.seek(0)
        with av.open(file, mode="r", options={"format_whitelist": "mp3,wav,ogg"}) as media:
            if not media.streams.audio:
                raise ValueError("没有可解码的音频流。")
            stream = media.streams.audio[0]
            rate = stream.codec_context.sample_rate
            converter = av.AudioResampler(format="fltp", layout=stream.layout, rate=rate)
            chunks = [torch.from_numpy(out.to_ndarray())
                      for frame in media.decode(stream) for out in converter.resample(frame)]
            chunks.extend(torch.from_numpy(out.to_ndarray()) for out in converter.resample(None))
            if not chunks or not rate:
                raise ValueError("成品中没有有效音频。")
            return {"waveform": torch.cat(chunks, dim=-1).unsqueeze(0), "sample_rate": rate}


def _finish(client, submitted, report, *, audio=False, kling=False):
    ident = _task_id(submitted)
    queue = runtime.queue_job_metadata(submitted)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", ident) or ident == queue.get("job_id"):
        receipt = queue.get("request_id") or queue.get("job_id") or "见原记录"
        raise RuntimeError(f"未获成品任务号，提交编号 {receipt}，请查原记录，勿重新生成。")
    try:
        state, _, reason = _task_state(submitted)
        if state == "failed":
            raise RuntimeError(reason or "任务未完成")
        final = submitted if state == "completed" else client.poll(ident, 3600, 5, endpoint="/v1/videos")
        meta = final.get("metadata") or {}
        url = _result_link(final)
        if audio:
            result, url = _read_direct(client, ident, url, _decode_audio)
            report["实际采样率"] = result["sample_rate"]
        else:
            result = _DirectVideoOutput(url, client, ident)
        report.update({"用量": meta.get("usage") or final.get("usage") or {}, "请求号": queue.get("request_id", "")})
        if kling:
            if final.get("model") and final["model"] != DapaoKling45VideoNode.MODEL_ID:
                raise ValueError("请填写可灵 4.5 Preview 的原任务 ID。")
            report.update({"分辨率": meta.get("resolution"), "输出秒数": final.get("seconds")})
            if meta.get("draft_task_id"):
                report.update({"样片任务ID": ident, "转正片截止时间戳（毫秒）": meta.get("draft_expires_at")})
            watermarked = meta.get("watermark_url")
            return result, ident, json.dumps(report, ensure_ascii=False), url, (
                _public_link(watermarked, secure=True) if watermarked else ""
            )
        return result, ident, json.dumps(report, ensure_ascii=False), url
    except Exception as error:
        raise RuntimeError(f"请保留任务 ID {ident}，只恢复原任务。{media_error(error, '获取成品')}") from None


class DapaoSeedAudio15Node(_DirectMedia):
    MODEL_ID = "seed-audio-1.5"
    LABEL = "Seed Audio 1.5"
    DISPLAY_NAME = "🎙️Seed Audio 1.5 语音合成@炮老师的小课堂"
    MODES = {"朗读": "read", "剧本": "script"}
    FORMATS = ["mp3", "wav", "opus"]
    RATES = ["8000", "16000", "24000", "32000", "44100", "48000"]
    DESCRIPTION = "每次合成一条语音，按次计费。支持朗读、剧本，正文 1～1400 字。输出可直接连接保存音频节点。"
    CATEGORY = NODE_CATEGORY
    FUNCTION = "generate"
    RETURN_TYPES = ("AUDIO", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("音频", "任务ID", "人民币报价及用量", "音频URL")

    @classmethod
    def INPUT_TYPES(cls):
        base = DapaoHappyWanMiaobiVideo.INPUT_TYPES()["required"]
        return {"required": {
            "🔑 API密钥": base["🔑 API密钥"], "操作": (OPERATIONS,), "模式": (list(cls.MODES),),
            "正文": ("STRING", {"lazy": True, "multiline": True, "default": "", "tooltip": "朗读文本或剧本，1～1400 字。"}),
            "音色": ("STRING", {"lazy": True, "default": "", "tooltip": "可选，最多 300 字。"}),
            "指令": ("STRING", {"lazy": True, "multiline": True, "default": "", "tooltip": "可选，最多 500 字。"}),
            "格式": (cls.FORMATS,), "采样率": (cls.RATES, {"default": "44100", "tooltip": "单位 Hz。Opus 忽略此选项。"}),
            "🎲 随机种": base["🎲 随机种"], "原任务ID": RESTORE_FIELD,
        }}

    @staticmethod
    def quote_args(form):
        return ()

    @classmethod
    def quote(cls, key):
        return quote_media(key, model=cls.MODEL_ID, kind="audio", count=1)

    async def generate(self, **kwargs):
        try:
            return await asyncio.to_thread(self._run, **kwargs)
        except Exception as error:
            raise RuntimeError(media_error(error, self.LABEL)) from None

    def _run(self, **kw):
        key, task = _credentials_and_task(kw)
        client = Wan30RelayClient(key, 180, 3600)
        report = {"模型": self.MODEL_ID, "操作": kw["操作"]}
        if task:
            return _finish(client, {"id": task}, report, audio=True)
        if kw.keys() - self.INPUT_TYPES()["required"].keys():
            raise ValueError("仅接受文字合成，不能附加参考素材或样片。")
        mode = self.MODES.get(kw["模式"])
        fmt, rate = kw["格式"], str(kw["采样率"])
        if not mode or fmt not in self.FORMATS or rate not in self.RATES:
            raise ValueError("请选择支持的模式、音频格式及采样率。")
        prompt, voice, instructions = ((kw.get(name) or "").strip() for name in ("正文", "音色", "指令"))
        if (kw["操作"] == "生成" and not prompt) or len(prompt) > 1400:
            raise ValueError("正文需要 1～1400 字。")
        if len(voice) > 300 or len(instructions) > 500:
            raise ValueError("音色最多 300 字，指令最多 500 字。")
        report["报价"] = self.quote(key)
        if kw["操作"] == "仅报价":
            return _quote_only(report)
        payload = dict(model=self.MODEL_ID, prompt=prompt, mode=mode, response_format=fmt)
        if voice:
            payload["voice"] = voice
        if instructions:
            payload["instructions"] = instructions
        if fmt != "opus":
            payload["sample_rate"] = int(rate)
        submitted = _queue(key, payload, kw["🎲 随机种"])
        return _finish(client, submitted, report, audio=True)


DIRECT_MEDIA_NODES = {cls.__name__: cls for cls in (DapaoMuse2VideoNode, DapaoSeedAudio15Node, DapaoKling45VideoNode)}

if getattr(PromptServer, "instance", None) is not None:
    from .benefit_video_node import video_quote_response

    @PromptServer.instance.routes.post("/dapao/direct-media/quote")
    async def direct_media_quote(request):
        return await video_quote_response(request, DIRECT_MEDIA_NODES)
