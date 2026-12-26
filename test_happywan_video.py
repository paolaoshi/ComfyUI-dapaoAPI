import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

package = types.ModuleType("happywan_node_test")
package.__path__ = [str(Path(__file__).parent)]
sys.modules[package.__name__] = package
node = importlib.import_module(package.__name__+".happywan_video_node")


class HappyWanContract(unittest.TestCase):
    def test_new_nodes_quote_and_submit_five_seconds_and_keep_saved_durations(self):
        request = {"🔑 API密钥": "fixture", "操作": "生成", "玩法": "文生视频", "提示词": "test",
                   "分辨率": "1080P", "比例": "16:9", "生成声音": False, "水印": False,
                   "返回尾帧": False, "格式": "mp4", "🎲 随机种": 0}
        with patch.object(node, "Wan30RelayClient") as factory, patch.object(node.requests, "post") as quote:
            client = factory.return_value
            client.base_url = "https://example.invalid"
            client.submit.return_value = {"id":"test-order", "metadata":{"url":"https://example.invalid/test.mp4"}}
            for cls, model in [(node.DapaoHappyWanVideo, "happywan"), (node.DapaoHappyWanPrimeVideo, "happywan-prime")]:
                choices, options = cls.INPUT_TYPES()["required"]["输出秒数"]
                self.assertEqual(options["default"], "5")
                self.assertIn(options["default"], choices)
                self.assertIn("-1", choices)
                for fields, expected in [({"输出秒数": options["default"]}, 5), ({}, 5),
                                         ({"输出秒数":"-1"}, -1), ({"输出秒数":"12"}, 12)]:
                    with self.subTest(model=model, fields=fields):
                        quote.return_value.json.return_value = {
                            "mode": "range" if expected == -1 else "amount", "currency": "CNY"}
                        cls()._generate_sync(**request, **fields)
                        query = quote.call_args.kwargs["json"]
                        body = client.submit.call_args.args[0]
                        self.assertEqual((query["model"], query["seconds"]), (model, expected))
                        self.assertEqual((body["model"], body["metadata"]["parameters"]["duration"]),
                                         (model, expected))

    def test_fixed_default_does_not_turn_into_automatic_edit_without_a_selection(self):
        for cls in (node.DapaoHappyWanVideo, node.DapaoHappyWanPrimeVideo):
            with self.subTest(model=cls.MODEL_ID), patch.object(node, "Wan30RelayClient") as factory, patch.object(node.requests, "post") as quote:
                with self.assertRaisesRegex(ValueError, "-1"):
                    cls()._generate_sync(**{"🔑 API密钥":"fixture", "玩法":"视频编辑", "提示词":"test",
                                            "分辨率":"720P", "比例":"自适应", "格式":"mp4"})
                quote.assert_not_called()
                factory.return_value.submit.assert_not_called()

    def test_modes_and_video_seconds(self):
        image = Mock(shape=(1, 256, 256, 3))
        cases = [
            ("文生视频", {}, []), ("首帧", {"首帧": image}, ["first_frame"]),
            ("仅尾帧", {"尾帧": image}, ["last_frame"]),
            ("首尾帧", {"首帧":image,"尾帧":image}, ["first_frame","last_frame"]),
            ("全能参考", {"参考图批次":image,"视频1":1,"视频2":2,"音频1":1},
             ["reference_image","reference_video","reference_video","reference_audio"]),
            ("视频编辑", {"视频1":1}, ["reference_video"]), ("视频延长", {"视频1":1}, ["reference_video"])]
        with patch.object(node,"Wan30RelayClient") as cls, patch.object(node.requests,"post") as quote, \
             patch.object(node,"prepare_image_tensor",return_value=[(b"x","i.jpg","image/jpeg")]), \
             patch.object(node,"prepare_video",return_value=(b"x","v.mp4","video/mp4",2.5)), \
             patch.object(node,"prepare_audio",return_value=(b"x","a.mp3","audio/mpeg",3)):
            client=cls.return_value
            client.base_url="https://example.invalid"
            client.upload_many.side_effect=lambda blobs:["asset://test"]*len(blobs)
            client.submit.return_value={"id":"original-job"}
            client.poll.return_value={"metadata":{"url":"https://example.invalid/v.mov","last_frame_url":"frame","usage":{"duration":7}}}
            quote.return_value.json.return_value={"mode":"range","currency":"CNY"}
            for mode,inputs,roles in cases:
                with self.subTest(mode=mode):
                    result=node.DapaoHappyWanVideo()._generate_sync(**{"🔑 API密钥":"fixture","操作":"生成","玩法":mode,
                        "提示词":"测试","分辨率":"720P","比例":"自适应","输出秒数":"-1","生成声音":False,"水印":True,
                        "返回尾帧":True,"格式":"mov","🎲 随机种":0,**inputs})
                    self.assertEqual(quote.call_args.kwargs["json"]["model"], "happywan")
                    self.assertEqual(client.submit.call_args.args[0]["model"], "happywan")
                    metadata=client.submit.call_args.args[0]["metadata"]
                    self.assertEqual([m["type"] for m in metadata.get("input",{}).get("media",[])],roles)
                    self.assertEqual(quote.call_args.kwargs["json"]["reference_video_seconds"],roles.count("reference_video")*2.5)
                    self.assertIs(metadata["parameters"]["audio"], False)
                    self.assertEqual(metadata["parameters"]["output_format"],"mov")
                    self.assertEqual(result[-1],"frame")
                    client.poll.assert_called_with("original-job",3600,5,endpoint="/v1/videos")


    def test_prime_4k_quote_and_recovery(self):
        req = {"🔑 API密钥":"fixture", "操作":"生成", "玩法":"文生视频", "提示词":"test",
               "分辨率":"4K", "比例":"16:9", "输出秒数":"2", "生成声音":False, "水印":False,
               "返回尾帧":False, "格式":"mp4", "🎲 随机种":17}
        prime = node.DapaoHappyWanPrimeVideo()
        standard = node.DapaoHappyWanVideo()
        self.assertIn("4K", prime.INPUT_TYPES()["required"]["分辨率"][0])
        self.assertNotIn("4K", standard.INPUT_TYPES()["required"]["分辨率"][0])
        with patch.object(node, "Wan30RelayClient") as factory, patch.object(node.requests, "post") as quote:
            client = factory.return_value
            client.base_url = "https://example.invalid"
            for model, change in [(standard, {}), (prime, {"格式":"mov"}), (prime, {"输出秒数":"46"}),
                                  (prime, {"输出秒数":1}), (prime, {"输出秒数":2.5})]:
                with self.assertRaises(ValueError):
                    model._generate_sync(**{**req, **change})
            quote.assert_not_called()
            quote.return_value.json.return_value = {"mode":"amount", "currency":"CNY", "total":6.534}
            report = prime._generate_sync(**{**req, "操作":"仅报价"})
            self.assertIn("6.534", report[2])
            client.submit.assert_not_called()
            client.upload_many.assert_not_called()
            self.assertEqual(quote.call_args.kwargs["json"]["model"], "happywan-prime")
            self.assertEqual(quote.call_args.kwargs["json"]["resolution"], "4K")
            client.submit.return_value = {"id":"prime-original"}
            client.poll.return_value = {"metadata":{"url":"https://example.invalid/4k.mp4",
                                        "usage":{"input_video_duration":0, "output_video_duration":2}}}
            result = prime._generate_sync(**req)
            self.assertEqual(result[1], "prime-original")
            self.assertIn("output_video_duration", result[2])
            self.assertEqual(client.submit.call_args.args[0]["model"], "happywan-prime")
            self.assertEqual(client.submit.call_args.args[0]["metadata"]["parameters"]["resolution"], "4K")
            self.assertEqual(client.submit.call_args.kwargs["recovery_salt"], 17)
            client.poll.assert_called_once_with("prime-original", 3600, 5, endpoint="/v1/videos")


class HappywanMiaobiContract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.req = {"🔑 API密钥": "fixture", "操作": "生成", "玩法": "文生视频", "提示词": "test",
                    "分辨率": "720P", "比例": "16:9", "输出秒数": 5, "生成声音": False, "🎲 随机种": 1}
        self.node = node.DapaoHappyWanMiaobiVideo()
        self.quote = self.enterContext(patch.object(node.requests, "post"))
        self.quote.return_value.json.return_value = {"mode": "amount", "currency": "CNY", "total": 2.025}
        self.client = self.enterContext(patch.object(node, "Wan30RelayClient")).return_value
        self.client.upload_many.side_effect = lambda blobs: [f"asset://file-{i}" for i in range(len(blobs))]
        self.submit = self.enterContext(patch.object(node, "submit_json_task", return_value={"id": "video-1", "_dapao_queue": {"job_id": "job-1"}}))
        self.client.poll.return_value = {"metadata": {"url": "https://example.invalid/ok.mp4"}}
        self.enterContext(patch.object(node, "prepare_image_tensor", side_effect=lambda image, **kw: [(b"x", "x.png", "image/png")] * image.shape[0]))
        self.enterContext(patch.object(node, "prepare_video", return_value=(b"v", "v.mp4", "video/mp4", 6)))

    async def test_only_selected_inputs_and_output_seconds_reach_videos(self):
        image = Mock(shape=(1, 128, 128, 3))
        urls = [f"asset://file-{i}" for i in range(4)]
        cases = [
            ("文生视频", {}, {}), ("单图生视频", {"首帧": image}, {"images": urls[:1]}),
            ("首尾帧", {"首帧": image, "尾帧": image}, {"first_frame_image": urls[0], "last_frame_image": urls[1]}),
            ("多图参考", {"参考图批次": Mock(shape=(4, 128, 128, 3))}, {"reference_image_urls": urls}),
            ("参考视频", {"参考视频": "video"}, {"videos": urls[:1]}),
        ]
        for i, (mode, inputs, refs) in enumerate(cases):
            res, sec = ["480P", "720P", "1080P"][i % 3], [4, 5, 10, 45, 5][i]
            result = await self.node.generate(**{**self.req, "玩法": mode, "分辨率": res, "输出秒数": sec, **inputs})
            self.assertEqual(len(result), 4)
            self.assertEqual(result[1], "video-1")
            self.client.poll.assert_called_with("video-1", 3600, 5, endpoint="/v1/videos")
            call = self.submit.call_args.kwargs
            self.assertTrue(call["reuse_succeeded"])
            self.assertEqual(call["endpoint"], "/v1/videos")
            self.assertEqual(call["payload"], {"model": "happywan-miaobi", "prompt": "test", "resolution": res.lower(),
                             "duration": sec, "generate_audio": False, "aspect_ratio": "16:9", **refs})
            q = self.quote.call_args.kwargs["json"]
            self.assertEqual(q["seconds"], sec)
            self.assertEqual(q["reference_video_seconds"], 6 if i == 4 else 0)
        self.assertEqual(self.submit.call_count, len(cases))

    async def test_no_paid_call_for_invalid_inputs_or_quote(self):
        image = Mock(shape=(1, 128, 128, 3))
        for changes in [{"输出秒数": v} for v in [-1, 3, 46, 4.5, None]] + [
            {"玩法": "参考视频", "参考视频": [1, 2]}, {"分辨率": None}, {"提示词": " "}, {"尾帧": image}, {"首帧": image, "参考视频": 1},
            {"玩法": "多图参考", "参考图批次": Mock(shape=(5, 1, 1, 3))}, {"玩法": "首尾帧", "尾帧": image},
        ]:
            with self.assertRaises(RuntimeError):
                await self.node.generate(**{**self.req, **changes})
        result = await self.node.generate(**{**self.req, "操作": "仅报价", "提示词": ""})
        self.assertIn("2.025", result[2])
        self.quote.return_value.json.return_value["total"] = 0
        with self.assertRaisesRegex(RuntimeError, "报价"):
            await self.node.generate(**self.req)
        self.client.upload_many.assert_not_called()
        self.submit.assert_not_called()

    async def test_poll_error_preserves_id_without_second_post(self):
        self.client.poll.side_effect = TimeoutError("read timeout")
        with self.assertRaisesRegex(RuntimeError, "video-1"):
            await self.node.generate(**self.req)
        self.submit.assert_called_once()

    async def test_list_calls_overlap_and_content_fallback_uses_video_id(self):
        import threading
        import asyncio
        barrier = threading.Barrier(2, timeout=5)
        def simultaneous(**kw):
            barrier.wait()
            return {"id": "video-" + str(kw["recovery_salt"]), "status": "completed"}
        self.submit.side_effect = simultaneous
        results = await asyncio.gather(*(self.node.generate(**{**self.req, "🎲 随机种": i}) for i in [1, 2]))
        self.assertEqual([r[1] for r in results], ["video-1", "video-2"])
        self.assertTrue(results[0][3].endswith("/v1/videos/video-1/content"))
        self.client.poll.assert_not_called()

    async def test_expired_link_recovers_by_task_without_forwarding_gateway_key(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import MagicMock
        result = await self.node.generate(**self.req)
        first, redirect, final = MagicMock(), MagicMock(), MagicMock()
        first.raise_for_status.side_effect = RuntimeError("Expired")
        redirect.is_redirect = True
        redirect.headers = {"Location": "https://example.invalid/final.mp4"}
        final.iter_content.return_value = [b"test-video"]
        probe = {"size": 10, "duration": 5, "format": "mov,mp4", "streams": [
            {"codec_type": "video", "width": 1280, "height": 720}]}
        with TemporaryDirectory() as folder, patch.object(node, "_probe", return_value=probe), \
             patch.object(node.requests, "get", side_effect=[first, redirect, final]) as get:
            dest = Path(folder) / "file.mp4"
            self.assertTrue(result[0].save_to(dest))
            self.assertEqual(dest.read_bytes(), b"test-video")
            a,b,c = get.call_args_list
            self.assertNotIn("headers", a.kwargs)
            self.assertTrue(b.args[0].endswith("/v1/videos/video-1/content"))
            self.assertFalse(b.kwargs["allow_redirects"])
            self.assertNotIn("headers", c.kwargs)
        self.submit.assert_called_once()
