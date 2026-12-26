"""Offline Seedream 5.5 official contract, durable outbox and image delivery tests."""
import asyncio
import importlib
import inspect
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

import requests
import torch
from PIL import Image


pkg = types.ModuleType("seedream55_official_tests")
pkg.__path__ = [str(Path(__file__).resolve().parent)]
sys.modules[pkg.__name__] = pkg
catalog = importlib.import_module(pkg.__name__ + ".seedream55_image_node")
node = importlib.import_module(pkg.__name__ + ".seedream55_official_node")
runtime, model = node.runtime, node.model


def response(body, status=200):
    res = requests.Response()
    res.status_code = status
    res._content = json.dumps(body).encode()
    return res


def png(size, alpha):
    data = io.BytesIO()
    Image.new("RGBA", size, (100, 150, 200, alpha)).save(data, "PNG")
    return data.getvalue()


class OfficialTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"DAPAO_DREAMBRUSH_RUNTIME_DB": str(Path(folder) / "jobs.db")}))
        self.enterContext(patch.object(requests.Session, "request", side_effect=AssertionError("network disabled")))
        self.enterContext(patch.object(runtime, "_request_with_retry", side_effect=self.service))
        self.upload = self.enterContext(patch.object(runtime, "ensure_asset_references"))
        self.upload.side_effect = lambda key, values, **_: [f"asset://img-{i}" for i in range(len(values))]
        self.client = self.enterContext(patch.object(node, "DapaoImage2RelayClient")).return_value
        self.client.download.return_value = png((18, 21), 128)
        self.node = catalog.NODE_CLASS_MAPPINGS["DapaoSeedream55OfficialImageNode"]()
        self.form = {"🔑 API密钥": "fixture", "📝 提示词": "灯笼", "操作": "生成", "🎲 随机种": 2}
        self.result = {"data": [{"url": "https://example.org/0?secret=not-for-report", "z_index": 0}]}
        self.quotes, self.orders, self.reads = [], [], []
        self.price = {"currency": "CNY", "mode": "amount", "total": 0.12}
        self.status = "succeeded"
        self.accept = response({"id": "job_fixture", "status": "queued"}, 202)

    def service(self, method, url, **kwargs):
        path = url.removeprefix(runtime.DEFAULT_BASE_URL)
        if method == "POST" and path == "/v1/pricing/quote":
            self.quotes.append(kwargs["json"])
            return response(self.price)
        if method == "POST" and path == "/v1/images/generations":
            self.assertEqual(kwargs["attempts"], 1)
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["headers"]["Prefer"], "respond-async")
            self.orders.append(kwargs["json"])
            if isinstance(self.accept, Exception):
                raise self.accept
            return self.accept
        self.assertEqual(method, "GET")
        self.reads.append(path)
        if path == "/v1/queue/jobs/job_fixture":
            if isinstance(self.status, Exception):
                raise self.status
            return response({"status": self.status})
        self.assertEqual(path, "/v1/queue/jobs/job_fixture/result")
        return response(self.result)

    async def run_node(self, **overrides):
        return await self.node.generate(**{**self.form, **overrides})

    async def test_registry_transparent_and_reuse(self):
        self.assertIn("DapaoDolaSeedream55", catalog.NODE_CLASS_MAPPINGS)
        self.assertIn("DapaoSeedream55ImageNode", catalog.NODE_CLASS_MAPPINGS)
        self.assertTrue(inspect.iscoroutinefunction(self.node.generate))
        options = {"背景": "transparent", "水印": False, "🧩 清晰度": "1.5K", "📐 图片尺寸/比例": "16:9"}
        images, masks, info, job_id, report = await self.run_node(**options)
        self.assertEqual(tuple(images[0].shape), (1, 21, 18, 3))
        self.assertAlmostEqual(float(masks[0][0, 0, 0]), 127 / 255)
        self.assertEqual(job_id, "job_fixture")
        self.assertNotIn("not-for-report", info + report)
        self.assertEqual(json.loads(report)["报价"], self.price)
        self.assertEqual(self.quotes, [dict(model="seedream-5.5-official", kind="image", count=1,
                                           size="2048x1152", references=0, layer_decomposition=False)])
        self.assertEqual(self.orders, [dict(model="seedream-5.5-official", size="2048x1152",
                                           prompt="灯笼", response_format="url", output_format="png",
                                           watermark=False, background="transparent",
                                           optimize_prompt_options={"mode": "standard"})])
        await self.run_node(**options)
        self.assertEqual((len(self.quotes), len(self.orders)), (1, 1))

    async def test_input_batch_order_preprocessing_and_maximum_pixel_size(self):
        options = {"🧩 清晰度": "自定义像素", "宽度": 3840, "高度": 2160, "图像格式": "jpeg",
                   "🖼️ 图像10": torch.stack([torch.full((16, 16, 3), n / 10) for n in range(1, 10)]),
                   "🖼️ 图像1": torch.zeros((1, 900, 2250, 3))}
        await self.run_node(**options)
        self.assertEqual(self.quotes[0]["references"], 10)
        self.assertEqual(self.quotes[0]["size"], "3840x2160")
        self.assertEqual(self.orders[0]["size"], "3840x2160")
        self.assertEqual(self.orders[0]["output_format"], "jpeg")
        self.assertEqual(self.orders[0]["image"], [f"asset://img-{i}" for i in range(10)])
        refs = self.upload.call_args.args[1]
        self.assertEqual(Image.open(io.BytesIO(refs[0][0])).size, (2048, 819))
        self.assertEqual(Image.open(io.BytesIO(refs[1][0])).size, (16, 16))
        await self.run_node(**options)
        self.upload.assert_called_once()
        self.assertEqual(len(self.orders), 1)

    async def test_identical_assets_are_quoted_once(self):
        await self.run_node(**{"🖼️ 图像1": torch.ones((2, 16, 16, 3)), "🖼️ 图像2": torch.ones((1, 16, 16, 3))})
        self.assertEqual(self.quotes[0]["references"], 1)
        self.assertEqual(self.orders[0]["image"], ["asset://img-0"])

    async def test_layer_mode_and_rich_text(self):
        self.price = {"currency": "CNY", "mode": "range", "min_total": .1, "max_total": .8}
        self.client.download.side_effect = [png((16, 16), 255), png((11, 13), 0)]
        ocr = {"text": "茶", "font_size": 17}
        self.result["data"].append(dict(url="https://example.org/1", z_index=3, text_recognition=ocr, x=12))
        images, masks, info, _, report = await self.run_node(
            **{"玩法": "图层拆分", "🖼️ 图像2": torch.zeros((1, 512, 512, 3)),
               "📝 提示词": "", "背景": "transparent", "图像格式": "jpeg", "最多输出张数": 100, "文字识别": True})
        self.assertEqual(self.quotes[0], dict(model="seedream-5.5-official", size="auto", kind="image",
                         count=1, references=1, layer_decomposition=True, max_images=100))
        self.assertNotIn("prompt", self.orders[0])
        self.assertNotIn("background", self.orders[0])
        self.assertEqual(self.orders[0]["output_format"], "png")
        self.assertEqual(self.orders[0]["layer_decomposition_options"], dict(max_images=100, text_recognition=True))
        self.assertEqual([tuple(x.shape) for x in images], [(1, 16, 16, 3), (1, 13, 11, 3)])
        self.assertEqual([float(x.mean()) for x in masks], [0., 1.])
        self.assertEqual(json.loads(info)[1], dict(z_index=3, text_recognition=ocr, x=12, width=11, height=13))
        self.assertEqual(json.loads(report)["报价"], self.price)

    async def test_quote_only_and_manual_restore_never_submit(self):
        for op in ("仅报价", "恢复原任务"):
            self.assertEqual(self.node.check_lazy_status(**{"操作": op, "🖼️ 图像1": None}), [])
        report = (await self.run_node(操作="仅报价", 仅报价参考图张数=6))[-1]
        self.assertEqual(json.loads(report)["规格"]["references"], 6)
        result = await self.run_node(操作="恢复原任务", 原任务ID="job_fixture")
        self.assertEqual(result[3], "job_fixture")
        self.assertEqual(self.reads, ["/v1/queue/jobs/job_fixture", "/v1/queue/jobs/job_fixture/result"])
        self.assertEqual(len(self.quotes), 1)
        self.assertFalse(self.orders)
        self.upload.assert_not_called()

    async def test_reject_before_upload(self):
        ref = torch.zeros((1, 16, 16, 3))
        for fields in ({"🧩 清晰度": "4K"}, {"🧩 清晰度": "自定义像素", "宽度": 3841, "高度": 2160},
                       {"🧩 清晰度": "自定义像素", "宽度": 8192, "高度": 200}, {"📝 提示词": " "},
                       {"🖼️ 图像1": ref.repeat(11, 1, 1, 1)}, {"背景": "transparent", "图像格式": "jpeg"},
                       {"玩法": "图层拆分"}, {"玩法": "图层拆分", "🖼️ 图像1": ref},
                       {"玩法": "图层拆分", "🖼️ 图像1": ref.repeat(2, 1, 1, 1)},
                       {"玩法": "图层拆分", "最多输出张数": 101, "🖼️ 图像1": ref},
                       {"操作": "恢复原任务", "原任务ID": "job_../path"}, {"原任务ID": "job_fixture"}):
            with self.assertRaises(RuntimeError):
                await self.run_node(**fields)
        self.assertFalse(self.reads or self.orders or self.quotes)
        self.upload.assert_not_called()
        for p in (dict(mode="amount", currency="CNY", total=0), dict(mode="amount", currency="USD", total=1),
                  dict(mode="range", currency="CNY", min_total=2, max_total=1)):
            self.price = p
            with self.assertRaisesRegex(RuntimeError, "报价"):
                await self.run_node(**{"🖼️ 图像1": ref})
        self.assertFalse(self.orders)
        self.upload.assert_not_called()

    async def test_lost_receipt_cannot_generate_twice(self):
        for seed, failure in enumerate([requests.Timeout(), response({}, 202), response({}, 408),
                                        response({"message": "bad gateway sk-secret"}, 502)]):
            self.accept = failure
            for _ in range(2):
                with self.assertRaises(RuntimeError) as err:
                    await self.run_node(**{"🎲 随机种": seed})
                self.assertNotIn("sk-secret", str(err.exception))
            self.assertEqual(len(self.orders), seed + 1)

    async def test_interrupted_status_late_success_download_failed_and_manual_read(self):
        self.status = requests.Timeout()
        with self.assertRaisesRegex(RuntimeError, "job_fixture"):
            await self.run_node()
        self.status = "succeeded"
        self.client.download.side_effect = RuntimeError("HTTP 403 https://example.org/signed?sig=hidden")
        with self.assertRaisesRegex(RuntimeError, "job_fixture") as err:
            await self.run_node()
        self.assertNotIn("sig=hidden", str(err.exception))
        self.client.download.side_effect = None
        await self.run_node(操作="恢复原任务", 原任务ID="job_fixture")
        self.assertEqual((len(self.orders), len(self.quotes)), (1, 1))

    async def test_mapped_inputs_overlap(self):
        barrier = threading.Barrier(2)
        def load(_):
            barrier.wait(timeout=4)
            return png((4, 4), 255)
        self.client.download.side_effect = load
        results = await asyncio.gather(self.run_node(**{"📝 提示词": "a"}), self.run_node(**{"📝 提示词": "b"}))
        self.assertEqual(len(results), 2)
        self.assertEqual(len(self.orders), 2)

    async def test_status_edge_cases_only_restore_the_original_order(self):
        for seed, status in enumerate(("failed", "expired", "canceled", "indeterminate")):
            self.status = status
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "job_fixture"):
                    await self.run_node(**{"🎲 随机种": seed})
            self.assertEqual(len(self.orders), seed + 1)
            self.status = "succeeded"
            result = await self.run_node(操作="恢复原任务", 原任务ID="job_fixture")
            self.assertEqual(result[3], "job_fixture")
            self.assertEqual(len(self.orders), seed + 1)

    async def test_poll_timeout_and_invalid_202_identity(self):
        args = dict(api_key="fixture", endpoint="/v1/images/generations", payload={"model": model.MODEL_ID},
                    timeout=30, reuse_succeeded=True, recovery_salt="original")
        with self.assertRaisesRegex(runtime.DreamBrushRuntimeError, "job_fixture"):
            runtime.submit_json_task(**args, max_poll_seconds=-1)
        result = runtime.submit_json_task(**args)
        self.assertEqual(runtime.queue_job_metadata(result)["job_id"], "job_fixture")
        self.assertEqual(len(self.orders), 1)
        self.accept = response({"id": "../malformed"}, 202)
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                await self.run_node()
        self.assertEqual(len(self.orders), 2)

    async def test_stopping_a_wait_does_not_cancel_or_resubmit(self):
        args = dict(api_key="fixture", endpoint="/v1/images/generations", payload={"model": model.MODEL_ID},
                    timeout=30, reuse_succeeded=True)
        def stop():
            raise InterruptedError("stop")
        with self.assertRaises(InterruptedError):
            runtime.submit_json_task(**args, interrupt_callback=stop)
        self.assertEqual(self.orders, [])
        with self.assertRaises(InterruptedError):
            runtime.submit_json_task(**args, interrupt_callback=lambda: stop() if self.orders else None)
        self.assertEqual(self.reads, [])
        result = runtime.submit_json_task(**args)
        self.assertEqual(runtime.queue_job_metadata(result)["job_id"], "job_fixture")
        self.assertEqual(len(self.orders), 1)

    async def test_duplicate_submit_while_waiting_for_receipt(self):
        started = threading.Event()
        release = threading.Event()
        def slow(method, url, **kwargs):
            if url.endswith("/images/generations"):
                started.set()
                release.wait(timeout=5)
            return self.service(method, url, **kwargs)
        with patch.object(runtime, "_request_with_retry", side_effect=slow):
            first = asyncio.create_task(self.run_node())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 4))
                with self.assertRaisesRegex(RuntimeError, "相同任务"):
                    await self.run_node()
            finally:
                release.set()
            self.assertEqual((await first)[3], "job_fixture")
        self.assertEqual(len(self.orders), 1)


if __name__ == "__main__":
    unittest.main()
