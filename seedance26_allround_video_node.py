"""Seedance 2.6 fixed-duration video, using the existing Miaobi task runtime."""

from .seedance20_allround_video_node import DapaoSeedance20AllroundVideoNode

NODE_NAME = "DapaoSeedance26AllroundVideoNode"
DISPLAY_NAME = "🐠Seedance2.6 全能视频（标准版 / Flash）@炮老师的小课堂"
MODEL_ID = "doubao-seedance-2-6"
FLASH_ID = "doubao-seedance-2-6-flash"


class DapaoSeedance26AllroundVideoNode(DapaoSeedance20AllroundVideoNode):
    MODEL_ID = MODEL_ID
    STANDARD_UPSTREAM_MODEL = MODEL_ID
    MODEL_OPTIONS = [MODEL_ID, FLASH_ID]
    VERSION_LABEL = "Seedance 2.6"
    DURATION_OPTIONS = [str(value) for value in range(4, 31)]
    MAX_VIDEO_SECONDS = 30
    DESCRIPTION = "标准版可选720P、1080P和4K，Flash可选720P、1080P。默认5秒，按实际视频用量结算。首尾帧自动跟随首帧比例。"

    @classmethod
    def INPUT_TYPES(cls):
        inputs = super().INPUT_TYPES()
        inputs["required"]["🧩 分辨率"] = (
            cls.allowed_resolutions(MODEL_ID),
            {"default": "720P", "tooltip": "4K 仅限标准版。Flash 支持 720P 和 1080P。"},
        )
        return inputs

    @classmethod
    def allowed_resolutions(cls, model_id):
        return ["720P", "1080P"] if model_id == FLASH_ID else ["720P", "1080P", "4K"]


NODE_CLASS_MAPPINGS = {NODE_NAME: DapaoSeedance26AllroundVideoNode}
NODE_DISPLAY_NAME_MAPPINGS = {NODE_NAME: DISPLAY_NAME}
