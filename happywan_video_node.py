"""HappyWan video generation through the existing Miaobi asset and job runtime."""
import json
import os
import requests

from .wan30_official_allround_video_node import (
    ASPECT_RATIO_OPTIONS, NODE_CATEGORY, DapaoVideoAdapter, DapaoWan30OfficialAllroundVideoNode,
    IO, Wan30RelayClient, _extract_video_url, _task_id, prepare_audio, prepare_image_tensor, prepare_video,
)

MODES = {"文生视频": "auto", "首帧": "auto", "仅尾帧": "auto", "首尾帧": "auto",
         "全能参考": "reference", "视频编辑": "edit", "视频延长": "extend"}


class DapaoHappyWanVideo(DapaoWan30OfficialAllroundVideoNode):
    CATEGORY = NODE_CATEGORY
    DESCRIPTION = "HappyWan 七种玩法。延长方向写在提示词中。价格按输入视频与输出视频的秒数之和计算。"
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
                "分辨率": (["1080P", "720P", "480P"],), "比例": (ASPECT_RATIO_OPTIONS,),
                "输出秒数": (["-1"] + [str(i) for i in range(2, 46)],),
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
        sec = int(kw["输出秒数"])
        ratio = "adaptive" if kw["比例"] == "自适应" else kw["比例"]
        if task == "edit" and sec != -1 or task in ("edit", "extend") and ratio != "adaptive":
            raise ValueError("视频编辑需要智能时长，编辑或延长需要自适应比例")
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
        res = kw["分辨率"]
        quote = requests.post(client.base_url.rstrip("/") + "/v1/pricing/quote", headers={"Authorization": "Bearer " + key},
                              json={"kind":"video","model":"happywan","count":1,"seconds":sec,"resolution":res,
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
        payload = {"model":"happywan", "prompt":prompt, "metadata":{"parameters":params}}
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
