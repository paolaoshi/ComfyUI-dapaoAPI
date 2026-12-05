"""Public Seedream 5.5 contract shared by nodes and future image consumers."""
from .dreambrush_runtime import ensure_asset_references, submit_json_task

MODEL_ID = "seedream-5.5"
RESOLUTIONS = ("1K", "2K")
RATIOS = ('1:1', '2:3', '3:2', '3:4', '4:3', '4:5', '5:4', '9:16', '16:9', '21:9')
MAX_REFERENCES = 6
BASE_PRICE_CNY = 0.20


def build_request(prompt, resolution="1K", ratio="1:1", references=()):
    if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 32000:
        raise ValueError("提示词须为1–32000个字符。")
    if resolution not in RESOLUTIONS or ratio not in RATIOS:
        raise ValueError("Seedream 5.5只支持1K/2K及节点列出的十种比例。")
    if len(references) > MAX_REFERENCES:
        raise ValueError("Seedream 5.5当前上游最多支持6张参考图片。")
    return {"model": MODEL_ID, "prompt": prompt.strip(), "resolution": resolution.lower(),
            "size": ratio, "n": 1, "response_format": "url",
            **({"images": list(references)} if references else {})}


def generate_image(api_key, prompt, resolution, ratio, blobs=(), *, timeout=180,
                   max_poll_seconds=1200, execution_key="0"):
    # Validate before any uploads or paid requests; all callers share this boundary.
    build_request(prompt, resolution, ratio, blobs)
    refs = ensure_asset_references(api_key, [(b, f"seedream55-{i}.png", "image/png")
        for i, b in enumerate(blobs, 1)], timeout=timeout) if blobs else []
    payload = build_request(prompt, resolution, ratio, refs)
    return submit_json_task(api_key=api_key, endpoint="/v1/images/edits" if refs else "/v1/images/generations",
        payload=payload, timeout=timeout, max_poll_seconds=max_poll_seconds,
        user_agent="ComfyUI-dapaoAPI/Seedream55", reuse_succeeded=True, recovery_salt=execution_key)
