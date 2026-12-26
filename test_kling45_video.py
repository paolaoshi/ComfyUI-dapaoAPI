"""Offline Kling 4.5 contract and durable submission tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import torch

from test_direct_media_nodes import v, response, URL, FRESH


class Kling45Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DAPAO_DREAMBRUSH_RUNTIME_DB": str(Path(tmp) / "q.sqlite")}))
        self.enterContext(patch.object(v.requests.sessions.Session, "request", side_effect=AssertionError("network")))
        self.quote = self.enterContext(patch.object(v.requests, "post", return_value=response(
            {"mode": "amount", "currency": "CNY", "total": 1.35})))
        self.client = self.enterContext(patch.object(v, "Wan30RelayClient")).return_value
        self.send = self.enterContext(patch.object(v.runtime, "_request_with_retry", return_value=response({"id": "task_new"})))
        self.upload = self.enterContext(patch.object(v.runtime, "ensure_asset_references", return_value=["asset://file-a", "asset://file-b"]))
        self.node = v.DIRECT_MEDIA_NODES["DapaoKling45VideoNode"]()
        self.kw = {"🔑 API密钥": "offline", "操作": "生成", "🎲 随机种": 4, "模式": "文生或图生", "分辨率": "480P",
                   "输出秒数": 3, "提示词": "纸船", "比例": "16:9", "水印": False}
        self.client.poll.return_value = {"status": "completed", "model": self.node.MODEL_ID, "seconds": "3",
                                         "metadata": {"url": URL, "resolution": "480p", "draft_task_id": "task_new",
                                                      "draft_expires_at": 1234, "watermark_url": FRESH}}

    async def test_text_and_draft(self):
        spec = self.node.INPUT_TYPES()["required"]
        self.assertEqual(spec["分辨率"][0], ["480P", "1080P"])
        self.assertEqual(spec["输出秒数"][1]["default"], 5)
        for index, ratio in enumerate(["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]):
            sec = 3 if index % 2 else 45
            result = await self.node.generate(**dict(self.kw, 输出秒数=sec, 比例=ratio, 水印=True))
            self.assertEqual((len(result), result[1], *result[3:]), (5, "task_new", URL, FRESH))
            self.assertEqual(json.loads(result[2])["样片任务ID"], "task_new")
            self.assertEqual(self.send.call_args.kwargs["json"], {"model": self.node.MODEL_ID, "ratio": ratio,
                "seconds": sec, "resolution": "480p", "prompt": "纸船", "watermark": True})
        kw = dict(self.kw, 模式="样片转正片", 样片任务ID="task_abc", 首帧=None, 提示词=None)
        self.assertEqual(self.node.check_lazy_status(**kw), [])
        await self.node.generate(**kw)
        self.assertEqual(self.quote.call_args.kwargs["json"], dict(kind="video", model=self.node.MODEL_ID, count=1, draft_task_id="task_abc"))
        self.assertEqual(self.send.call_args.kwargs["json"], dict(model=self.node.MODEL_ID, draft_task_id="task_abc", watermark=False))
        self.upload.assert_not_called()

    async def test_frames_and_retry(self):
        kw = dict(self.kw, 首帧=torch.zeros(1, 300, 500, 3), 尾帧=torch.ones(1, 300, 500, 3), 分辨率="1080P")
        for _ in range(2):
            await self.node.generate(**kw)
        self.upload.assert_called_once()
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.kwargs["json"], dict(model=self.node.MODEL_ID, first_frame="asset://file-a",
                         last_frame="asset://file-b", seconds=3, prompt="纸船", resolution="1080p", watermark=False))
        for link in (URL, "asset://file-input"):
            await self.node.generate(**dict(self.kw, 首帧链接=link))
            self.assertEqual(self.send.call_args.kwargs["json"]["first_frame"], link)
            self.assertNotIn("ratio", self.send.call_args.kwargs["json"])
        self.assertEqual(self.upload.call_count, 1)

    async def test_validation(self):
        for parts in [dict(输出秒数=i) for i in (0, 2, 46, 3.5, -1)] + [
            dict(尾帧链接=URL), dict(首帧链接="http://example.org/1"), dict(分辨率="720P"), dict(比例="4:5"),
            dict(提示词="云"*22001), dict(提示词="x"*52001), dict(样片任务ID="task_abc"), dict(原任务ID="task_abc"),
            dict(首帧=torch.zeros(1, 299, 500, 3)), dict(模式="样片转正片"), dict(模式="样片转正片", 样片任务ID=URL),
            dict(prompt_mode="precision"), dict(水印="false"), dict(模式="新模式")]:
            with self.subTest(case=list(parts)), self.assertRaises(RuntimeError):
                await self.node.generate(**dict(self.kw, **parts))
        self.upload.assert_not_called()
        self.send.assert_not_called()

    async def test_quote_and_resume_no_submission(self):
        kw = dict(self.kw, 操作="仅报价", 首帧=None, 提示词=None)
        self.assertEqual(self.node.check_lazy_status(**kw), [])
        result = await self.node.generate(**kw)
        self.assertEqual((len(result), result[1], result[-1]), (5, "", ""))
        self.client.poll.assert_not_called()
        self.quote.reset_mock()
        result = await self.node.generate(**dict(kw, 操作="恢复原任务", 原任务ID="task_new"))
        self.assertEqual(result[1], "task_new")
        self.client.poll.assert_called_once_with("task_new", 3600, 5, endpoint="/v1/videos")
        self.quote.assert_not_called()
        self.upload.assert_not_called()
        self.send.assert_not_called()

    async def test_indeterminate_submit_no_repeat(self):
        for index, issue in enumerate([v.requests.Timeout(), response({}, 502), response({}, 202), response({}, 307)]):
            self.send.reset_mock()
            self.send.side_effect = [issue]
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    await self.node.generate(**{**self.kw, "🎲 随机种": index})
            self.send.assert_called_once()
