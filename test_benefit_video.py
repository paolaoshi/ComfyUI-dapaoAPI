import asyncio
import importlib
import inspect
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

package = types.ModuleType("benefit_video_test")
package.__path__ = [str(Path(__file__).parent)]
sys.modules[package.__name__] = package
v = importlib.import_module(package.__name__ + ".benefit_video_node")


class BenefitVideoContract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.args = {"🔑 API密钥": "fixture", "操作": "生成", "提示词": "boat", "分辨率": "720P",
                     "比例": "16:9", "输出秒数": 5, "🎲 随机种": 12}
        self.req = self.enterContext(patch.object(v.requests, "post"))
        self.req.return_value.json.return_value = {"mode": "amount", "currency": "CNY", "total": 6.0}
        self.client = self.enterContext(patch.object(v, "Wan30RelayClient")).return_value
        self.client.upload_many.side_effect = lambda blobs: [f"asset://file-{i}" for i in range(len(blobs))]
        self.client.poll.return_value = {"status":"completed", "metadata": {"url": "https://example.com/test.mp4"}}
        self.submit = self.enterContext(patch.object(v, "submit_json_task", return_value={"id": "task-abc", "_dapao_queue":{"job_id":"job-1"}}))

    async def test_resolutions(self):
        for cls, resolutions, low, high in [
            (v.DapaoSeedance25BenefitVideo, ["720P"], 5, 30),
            (v.DapaoSeedance26BenefitVideo, ["720P"], 4, 30),
            (v.DapaoWan4BenefitVideo, ["720P", "1080P"], 4, 45),
        ]:
            self.assertTrue(inspect.iscoroutinefunction(getattr(cls, cls.FUNCTION)))
            schema = cls.INPUT_TYPES()["required"]
            self.assertEqual(schema["分辨率"][0], resolutions)
            self.assertEqual(schema["输出秒数"][1]["default"], 5)
            for res in resolutions:
                for sec in (low, high):
                    result = await cls().generate(**{**self.args, "分辨率":res, "输出秒数":sec})
                    self.assertEqual(len(result), 4)
                    self.assertEqual(result[1], "task-abc")
                    quote = self.req.call_args.kwargs["json"]
                    call = self.submit.call_args.kwargs
                    self.assertEqual(call["recovery_salt"], 12)
                    self.assertTrue(call["reuse_succeeded"])
                    self.assertEqual(call["payload"]["model"], cls.MODEL_ID)
                    for k in ("model", "resolution", "seconds"):
                        self.assertEqual(quote[k], call["payload"][k])

    async def test_paused_wan4_requires_new_selection_or_explicit_task_id(self):
        node = v.DapaoWan4BenefitVideo()
        old = dict(self.args, 分辨率="480P", 视频1=True)
        self.assertIsNot(node.VALIDATE_INPUTS(操作="生成", 分辨率="480P"), True)
        for mode in ["仅报价", "生成"]:
            with self.assertRaisesRegex(RuntimeError, "480P"):
                await node.generate(**dict(old, 操作=mode))
        self.assertIs(node.VALIDATE_INPUTS(操作="恢复原任务", 分辨率="480P"), True)
        for fields in [dict(操作="恢复原任务", 原任务ID=""), dict(原任务ID="task_123")]:
            with self.assertRaisesRegex(RuntimeError, "任务 ID"):
                await node.generate(**dict(self.args, **fields))
        result = await node.generate(**dict(old, 操作="恢复原任务", 原任务ID="task_123"))
        self.assertEqual(result[1], "task_123")
        self.client.poll.assert_called_once_with("task_123", 3600, 5, endpoint="/v1/videos")
        self.client.upload_many.assert_not_called()
        self.req.assert_not_called()
        self.submit.assert_not_called()

    async def test_media(self):
        with patch.object(v, "prepare_image_tensor", return_value=[(b"png","i.png","image/png")]), \
             patch.object(v, "prepare_video", return_value=(b"mov","v.mp4","video/mp4",4)), \
             patch.object(v, "prepare_audio", return_value=(b"aac","a.aac","audio/aac",4)):
            await v.DapaoWan4BenefitVideo().generate(**self.args, 参考图批次=Mock(shape=(1,)), 视频4=True, 音频1=True)
        self.assertTrue(self.req.call_args.kwargs["json"]["has_reference_video"])
        data = self.submit.call_args.kwargs["payload"]
        self.assertEqual(data["images"], ["asset://file-0"])
        self.assertEqual(data["reference_videos"], ["asset://file-1"])
        self.assertEqual(data["reference_audios"], ["asset://file-2"])

    async def test_invalid_and_quote(self):
        node = v.DapaoSeedance25BenefitVideo()
        for fields in [{"分辨率":"1080P"}, {"输出秒数":4}, {"输出秒数":31}, {"音频1":"bad"}, {"参考图批次":Mock(shape=(31,))}]:
            with self.assertRaises(RuntimeError):
                await node.generate(**{**self.args, **fields})
        self.req.assert_not_called()
        await node.generate(**{**self.args, "操作":"仅报价", "视频1":True})
        self.client.upload_many.assert_not_called()
        self.submit.assert_not_called()

    async def test_failure_no_resubmit(self):
        self.client.poll.side_effect = TimeoutError("查询超时")
        with self.assertRaisesRegex(RuntimeError, "task-abc"):
            await v.DapaoSeedance26BenefitVideo().generate(**self.args)
        self.submit.assert_called_once()

    async def test_list_mapping(self):
        barrier = threading.Barrier(2,timeout=6)
        def wait_for_peer(**kw):
            barrier.wait()
            return (None, "task", "", "")
        node = v.DapaoWan4BenefitVideo()
        with patch.object(node, "_generate_sync", side_effect=wait_for_peer):
            results = await asyncio.gather(node.generate(**self.args), node.generate(**self.args))
        self.assertEqual(len(results), 2)
