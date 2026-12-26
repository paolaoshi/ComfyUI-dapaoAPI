"""Reusable Seedream 5.5 official request, billing preview and delivery contract."""
import hashlib
import io
import math

from PIL import Image

from . import dreambrush_runtime as runtime

MODEL_ID = "seedream-5.5-official"
MAX_REFERENCES = 10
MAX_LAYERS = 100  # Includes the base image.
RESOLUTIONS = ("1K", "1.5K", "2K")
PIXELS = {
    "1:1": ("1024x1024", "1536x1536", "2048x2048"),
    "4:3": ("1152x864", "1792x1344", "2368x1776"),
    "3:4": ("864x1152", "1344x1792", "1776x2368"),
    "16:9": ("1424x800", "2048x1152", "2816x1584"),
    "9:16": ("800x1424", "1152x2048", "1584x2816"),
    "3:2": ("1248x832", "1872x1248", "2496x1664"),
    "2:3": ("832x1248", "1248x1872", "1664x2496"),
    "21:9": ("1568x672", "2352x1008", "3136x1344"),
    "4:5": ("896x1120", "1344x1680", "1792x2240"),
    "5:4": ("1120x896", "1680x1344", "2240x1792"),
}


def resolve_size(*, layers=False, resolution="1K", ratio="自动", width=None, height=None):
    if layers:
        if resolution not in ("auto", *RESOLUTIONS):
            raise ValueError("拆层请选择 auto、1K、1.5K 或 2K。")
        return resolution
    if resolution == "自定义像素":
        if (type(width) is not int or type(height) is not int or min(width, height) <= 0
                or not 921600 <= width * height <= 8294400
                or max(width, height) > 16 * min(width, height)):
            raise ValueError("自定义尺寸须为正整数，总像素 921600～8294400，宽高比 1:16～16:1。")
        return f"{width}x{height}"
    if resolution not in RESOLUTIONS or ratio not in ("自动", *PIXELS):
        raise ValueError("请选择支持的分辨率和图片比例。")
    return resolution if ratio == "自动" else PIXELS[ratio][RESOLUTIONS.index(resolution)]


def quote_spec(size, references, layers, max_images):
    if type(references) is not int or not 0 <= references <= MAX_REFERENCES:
        raise ValueError("图像输入和所有批次合计最多 10 张。")
    body = dict(model=MODEL_ID, kind="image", size=size, count=1, references=references,
                layer_decomposition=layers)
    if layers:
        if references != 1:
            raise ValueError("图层拆分须恰好输入 1 张图片。")
        if type(max_images) is not int or not 2 <= max_images <= MAX_LAYERS:
            raise ValueError("拆层最多输出张数为 2～100 张，包含底图。")
        body["max_images"] = max_images
    return body


def quote(key, spec):
    if not key:
        raise ValueError("请填写妙笔 API 密钥。")
    response = runtime._request_with_retry(
        "POST", runtime.DEFAULT_BASE_URL + "/v1/pricing/quote", attempts=1, allow_redirects=False,
        json=spec, headers={"Authorization": "Bearer " + key}, timeout=20)
    if response.status_code != 200:
        raise runtime.DreamBrushHTTPError(response.status_code, runtime._response_message(response))
    value = runtime._json_response(response, "妙笔报价")
    mode = "range" if spec["layer_decomposition"] else "amount"
    fields = ("min_total", "max_total") if mode == "range" else ("total",)
    prices = [value.get(field) for field in fields]
    if (value.get("mode") != mode or value.get("currency") != "CNY"
            or not all(type(p) in (int, float) and math.isfinite(p) and p > 0 for p in prices)
            or prices[0] > prices[-1]):
        raise ValueError("未取得有效人民币报价，已停止提交。")
    return {"currency": "CNY", "mode": mode, **dict(zip(fields, prices))}


def build_request(spec, prompt, *, output_format="png", background="auto", watermark=False, ocr=False):
    layers = spec["layer_decomposition"]
    if not isinstance(prompt, str) or (not layers and not prompt.strip()):
        raise ValueError("生图或编辑需要填写提示词。")
    if type(watermark) is not bool or type(ocr) is not bool:
        raise ValueError("请使用水印和文字识别开关。")
    payload = dict(model=MODEL_ID, size=spec["size"], response_format="url", watermark=watermark,
                   optimize_prompt_options={"mode": "standard"})
    if prompt.strip():
        payload["prompt"] = prompt.strip()
    if layers:
        payload.update(output_format="png", layer_decomposition=True, layer_decomposition_options={
            "max_images": spec["max_images"], "text_recognition": ocr,
        })
    else:
        if output_format not in {"png", "jpeg"} or background not in {"auto", "opaque", "transparent"}:
            raise ValueError("图片格式或背景设置无效。")
        if background == "transparent" and output_format != "png":
            raise ValueError("透明背景请选择 PNG。")
        payload.update(output_format=output_format, background=background)
    return payload


def generate(key, spec, payload, blobs, *, timeout, max_poll_seconds, execution_key, interrupt_callback=None):
    """Hash the resized bytes so expired asset URLs cannot trigger a second order."""
    if len(blobs) != spec["references"]:
        raise ValueError("参考图数量已变更，请重新核价。")
    for blob in blobs:
        with Image.open(io.BytesIO(blob)) as ref:
            width, height = ref.size
        if min(width, height) <= 14 or max(width, height) > 16 * min(width, height):
            raise ValueError("参考图两边须超过 14 像素，宽高比须在 1:16～16:1。")
        if spec["layer_decomposition"] and width * height < 262144:
            raise ValueError("拆层用图经 2K 预处理后至少需要 262144 像素，请换用更大图片。")
    if blobs:
        payload = dict(payload, image=[hashlib.sha256(b).hexdigest() for b in blobs])
    report = {}

    def prepare(body):
        # Called only for a new job. Recovery needs neither a new price nor live input links.
        if interrupt_callback:
            interrupt_callback()
        report["报价"] = quote(key, spec)
        if blobs:
            body["image"] = runtime.ensure_asset_references(key, [
                (blob, f"seedream-{i}.png", "image/png") for i, blob in enumerate(blobs, 1)
            ], timeout=timeout)
            if len(set(body["image"])) != spec["references"] or len(body["image"]) != spec["references"]:
                raise ValueError("素材回执张数与报价不一致，已停止生成。")
        return body

    result = runtime.submit_json_task(
        api_key=key, endpoint="/v1/images/generations", payload=payload,
        user_agent="ComfyUI-dapaoAPI/Seedream55Official", timeout=timeout,
        max_poll_seconds=max_poll_seconds, reuse_succeeded=True,
        recovery_salt=str(execution_key), prepare_submission=prepare, interrupt_callback=interrupt_callback)
    return result, report
