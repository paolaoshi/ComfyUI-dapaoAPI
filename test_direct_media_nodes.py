"""Offline Muse 2 / Seed Audio 1.5 tests, including the real durable outbox."""

import asyncio
import importlib
import inspect
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import torch

package = types.ModuleType("direct_media_fixture")
package.__path__ = [str(Path(__file__).parent)]
sys.modules[package.__name__] = package
v = importlib.import_module(package.__name__ + ".direct_media_nodes")
media = importlib.import_module(package.__name__ + ".media_preprocess_utils")
URL = "https://cdn.example.org/clip?t=fixture"
FRESH = "https://cdn.example.org/new?t=fixture2"
UPLOAD = "https://cdn.example.org/input?x=%2B&sign=key%3D"


def response(data, status=200):
    result = v.requests.Response()
    result.status_code = status
    result._content = data if isinstance(data, bytes) else json.dumps(data).encode()
    result._content_consumed = True
    return result


def sample_audio(fmt):
    return subprocess.check_output([
        media._ffmpeg_tool("ffmpeg"), "-v", "error", "-f", "lavfi",
        "-i", "sine=frequency=440:sample_rate=44100:duration=0.12", "-f", fmt, "pipe:1",
    ])


class DirectMediaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"DAPAO_DREAMBRUSH_RUNTIME_DB": str(self.tmp / "runtime.sqlite")}))
        self.enterContext(patch.object(v.requests.sessions.Session, "request", side_effect=AssertionError("network")))
        self.quote = self.enterContext(patch.object(v.requests, "post"))
        self.quote.return_value = response({"mode": "amount", "currency": "CNY", "total": 1.125})
        self.download = self.enterContext(patch.object(v.requests, "get"))
        self.client = self.enterContext(patch.object(v, "Wan30RelayClient")).return_value
        self.client.poll.return_value = {"status": "completed", "metadata": {"url": URL}}
        self.send = self.enterContext(patch.object(v.runtime, "_request_with_retry", side_effect=self.dispatch))
        self.uploads, self.posts = [], []
        self.video = v.DapaoMuse2VideoNode()
        self.audio = v.DapaoSeedAudio15Node()
        common = {"🔑 API密钥": "offline-fixture", "操作": "生成", "🎲 随机种": 3}
        self.vid = dict(common, 提示词="boat", 输出秒数=5, 分辨率="720P", 比例="16:9")
        self.aud = dict(common, 正文="小船", 模式="朗读", 音色="", 指令="", 格式="mp3", 采样率="44100")

    def dispatch(self, method, url, **kw):
        self.assertEqual(method, "POST")
        self.assertEqual(kw["attempts"], 1)
        self.assertFalse(kw["allow_redirects"])
        if url == v.API_BASE_URL + "/v1/assets/uploads?model=muse2":
            self.assertEqual(list(kw["files"]), ["file"])
            self.uploads.append(kw["files"]["file"])
            return response({"url": UPLOAD + str(len(self.uploads))})
        self.assertEqual(url, v.API_BASE_URL + "/v1/videos")
        self.posts.append(kw["json"])
        return response({"id": "t-1"})

    async def test_muse2_spec(self):
        schema = self.video.INPUT_TYPES()
        self.assertEqual(schema["required"]["分辨率"][0], ["720P"])
        self.assertEqual(schema["required"]["输出秒数"][1]["default"], 5)
        ratios = schema["required"]["比例"][0]
        self.assertEqual(ratios, "16:9 9:16 1:1 4:3 3:4 3:2 2:3 4:5 5:4 16:10 1:2 9:21".split())
        for index, ratio in enumerate(ratios):
            sec = 1 if index % 2 else 60
            result = await self.video.generate(**dict(self.vid, 比例=ratio, 输出秒数=sec))
            self.assertEqual(result[1::2], ("t-1", URL))
            self.assertEqual(self.posts[-1], dict(model="muse2", seconds=sec, ratio=ratio, prompt="boat", resolution="720p"))
            self.assertEqual(self.quote.call_args.kwargs["json"]["seconds"], sec)

    async def test_only_generation_requires_connected_inputs(self):
        for node, fields in ((self.video, {"提示词": None, "首帧": None, "视频2": None}),
                             (self.audio, {"正文": None, "指令": None})):
            schema = node.INPUT_TYPES()
            inputs = dict(schema["required"], **schema.get("optional", {}))
            self.assertTrue(all(inputs[field][1]["lazy"] for field in fields))
            self.assertEqual(node.check_lazy_status(操作="生成", **fields), list(fields))
            self.assertEqual(node.check_lazy_status(操作="恢复原任务", **fields), [])
            self.assertEqual(node.check_lazy_status(操作="仅报价", **fields), [])
        await self.audio.generate(**dict(self.aud, 操作="仅报价", 正文=None))
        await self.video.generate(**dict(self.vid, 操作="仅报价", 提示词=None, 首帧=None))
        self.send.assert_not_called()

    async def test_only_quote_no_upload_or_generation(self):
        await self.video.generate(**dict(self.vid, 操作="仅报价", 视频1=object(), 参考图批次=Mock(shape=(20,))))
        self.assertEqual(self.quote.call_args.kwargs["json"], dict(
            kind="video", model="muse2", count=1, seconds=5, resolution="720p", references=20, has_reference_video=True))
        data = await self.audio.generate(**dict(self.aud, 操作="仅报价", 正文=""))
        self.assertEqual(self.quote.call_args.kwargs["json"], dict(kind="audio", count=1, model="seed-audio-1.5"))
        self.assertIn("报价", json.loads(data[2]))
        self.send.assert_not_called()
        self.download.assert_not_called()
        self.quote.return_value = response({"mode": "amount", "currency": "USD", "total": 1})
        for node, args in ((self.video, self.vid), (self.audio, self.aud)):
            with self.assertRaisesRegex(RuntimeError, "报价"):
                await node.generate(**args)
        self.send.assert_not_called()

    async def test_muse2_invalid(self):
        for fields in (dict(输出秒数=0), dict(输出秒数=61), dict(输出秒数=1.5), dict(输出秒数=True),
                       dict(分辨率="480P"), dict(比例="21:9"), dict(尾帧="x"), dict(视频6="x"), dict(音频6="x"),
                       dict(首帧=Mock(shape=(2,))), dict(首帧链接=URL, 首帧=Mock(shape=(1,))),
                       dict(参考图批次=Mock(shape=(20,)), 首帧链接=URL), dict(参考视频链接=(URL+"\n") * 6),
                       dict(参考图链接="asset://not-supported"), dict(首帧链接="http://127.0.0.1/img")):
            with self.assertRaises(RuntimeError):
                await self.video.generate(**dict(self.vid, **fields))
        self.send.assert_not_called()
        self.quote.assert_not_called()

    async def test_muse2_direct_upload_recovery_and_image_boundary(self):
        args = dict(self.vid, 首帧=torch.zeros((1, 270, 2700, 3)), 参考图批次=torch.ones((2, 2600, 130, 3)),
                    音频1={"waveform": torch.zeros((1, 1, 8000)), "sample_rate": 8000},
                    视频2=v.DapaoVideoAdapter(URL), 参考视频链接=FRESH, 参考图链接=URL)
        await self.video.generate(**args)
        self.assertEqual([Image.open(io.BytesIO(f[1])).size for f in self.uploads[:2]], [(2048, 205), (102, 2048)])
        self.assertEqual(self.uploads[2][1][:4], b"RIFF")
        self.assertEqual(self.quote.call_args.kwargs["json"]["references"], 4)
        self.assertEqual(self.posts[0]["first_frame"], UPLOAD + "1")
        self.assertEqual(self.posts[0]["reference_images"], [UPLOAD + "2", UPLOAD + "2", URL])
        self.assertEqual(self.posts[0]["reference_videos"], [URL, FRESH])
        self.assertEqual(self.posts[0]["reference_audios"], [UPLOAD + "3"])
        v.runtime._STORE = None
        await self.video.generate(**args)
        self.assertEqual((len(self.uploads), len(self.posts)), (3, 1))
        self.download.assert_not_called()

    async def test_audio_only_reference_and_maximum_references(self):
        await self.video.generate(**self.vid, 参考音频链接=URL)
        self.assertEqual(self.posts[0]["reference_audios"], [URL])
        await self.video.generate(**self.vid, 首帧链接=URL, 参考图链接=(URL+"\n")*19,
                                  参考音频链接=(URL+"\n")*5, 参考视频链接=(URL+"\n")*5)
        self.assertFalse(self.uploads)
        self.assertEqual(self.quote.call_args.kwargs["json"]["references"], 20)

    async def test_failed_upload_does_not_fall_back_or_generate(self):
        self.send.side_effect = [response({"reference": "asset://wrong"}), response({"error": "too many"}, 429)]
        for reason in ("素材地址", "2048"):
            with self.assertRaisesRegex(RuntimeError, reason):
                await self.video.generate(**self.vid, 首帧=torch.zeros((1, 16, 16, 3)))
        self.assertEqual(self.send.call_count, 2)
        self.assertTrue(all(call.args[1].endswith("/v1/assets/uploads?model=muse2") for call in self.send.call_args_list))

    async def test_audio_formats_decode_real_samples(self):
        for fmt in ("wav", "mp3", "opus"):
            self.download.return_value = response(sample_audio(fmt))
            output, ident, report, link = await self.audio.generate(**dict(self.aud, 格式=fmt))
            self.assertEqual((ident, link), ("t-1", URL))
            self.assertNotIn("?t=", report)
            self.assertEqual(output["waveform"].shape[:2], (1, 1))
            self.assertGreater(output["waveform"].abs().max().item(), 0.01)
            self.assertEqual(output["sample_rate"], 48000 if fmt == "opus" else 44100)
            payload = dict(model="seed-audio-1.5", prompt="小船", mode="read", response_format=fmt)
            if fmt != "opus":
                payload["sample_rate"] = 44100
            self.assertEqual(self.posts[-1], payload)
            self.assertNotIn("headers", self.download.call_args.kwargs)

    async def test_script_validation_and_unicode_limits(self):
        for fields in (dict(正文=" "), dict(正文="字"*1401), dict(音色="字"*301), dict(指令="字"*501),
                       dict(模式="other"), dict(格式="aac"), dict(采样率=22050), dict(首帧=object()), dict(draft=True)):
            with self.assertRaises(RuntimeError):
                await self.audio.generate(**dict(self.aud, **fields))
        self.quote.assert_not_called()
        self.send.assert_not_called()
        self.download.return_value = response(sample_audio("wav"))
        await self.audio.generate(**dict(self.aud, 正文="字"*1400, 模式="剧本", 音色="字"*300, 指令="字"*500, 采样率="8000"))
        self.assertEqual(self.posts[-1]["mode"], "script")
        self.assertEqual(self.posts[-1]["sample_rate"], 8000)
        self.assertEqual(len(self.posts[-1]["voice"]), 300)
        self.assertEqual(len(self.posts[-1]["instructions"]), 500)

    async def test_video_upload_and_expired_download(self):
        mp4 = subprocess.check_output([
            media._ffmpeg_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=48x32:d=0.2",
            "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1",
        ])
        local = self.tmp / "local.mp4"
        local.write_bytes(mp4)
        result = await self.video.generate(**self.vid, 视频1=str(local))
        self.assertEqual(self.posts[-1]["reference_videos"], [UPLOAD + "1"])
        self.assertEqual(self.uploads[0][1], mp4)
        self.client.poll.return_value = {"status": "completed", "metadata": {"url": FRESH}}
        self.download.side_effect = [response({}, 403), response(mp4)]
        self.assertEqual(result[0].get_dimensions(), (48, 32))
        self.assertTrue(result[0].save_to(self.tmp / "result.mp4"))
        self.assertEqual(Path(result[0].get_stream_source()).read_bytes(), mp4)
        self.assertEqual((self.tmp / "result.mp4").read_bytes(), mp4)
        self.assertEqual([c.args[0] for c in self.download.call_args_list], [URL, FRESH])
        self.assertTrue(all("headers" not in c.kwargs for c in self.download.call_args_list))
        self.assertEqual(len(self.posts), 1)

    async def test_expired_audio_original_id_only(self):
        self.client.poll.side_effect = [{"metadata": {"url": u}} for u in (URL, FRESH)]
        self.download.side_effect = [response({}, 403), response(sample_audio("mp3"))]
        result = await self.audio.generate(**dict(self.aud, 操作="恢复原任务", 原任务ID="t-2"))
        self.assertEqual(result[1::2], ("t-2", FRESH))
        self.assertEqual([c.args[0] for c in self.client.poll.call_args_list], ["t-2", "t-2"])
        self.send.assert_not_called()
        self.quote.assert_not_called()

    async def test_original_id_only_never_recreates(self):
        for node, args in ((self.video, self.vid), (self.audio, self.aud)):
            for fields in (dict(操作="恢复原任务"), dict(操作="恢复原任务", 原任务ID="../bad"), dict(原任务ID="t-1")):
                with self.assertRaises(RuntimeError):
                    await node.generate(**dict(args, **fields))
            self.client.poll.side_effect = TimeoutError("timed out " + URL)
            with self.assertRaisesRegex(RuntimeError, "t-2") as failure:
                await node.generate(**dict(args, 操作="恢复原任务", 原任务ID="t-2"))
            self.assertNotIn("t=fixture", str(failure.exception))
        self.send.assert_not_called()
        self.quote.assert_not_called()

    async def test_expired_video_no_proxy_or_leaked_url(self):
        result = await self.video.generate(**self.vid)
        self.download.return_value = response({}, 403)
        with self.assertRaisesRegex(RuntimeError, "t-1") as error:
            result[0].save_to(self.tmp / "missing.mp4")
        self.assertNotIn("t=fixture", str(error.exception))
        self.assertFalse((self.tmp / "missing.mp4").exists())
        self.download.assert_called_once()
        self.assertNotIn("headers", self.download.call_args.kwargs)
        self.assertEqual(len(self.posts), 1)

    async def test_confirmed_failure_and_recovery_do_not_submit_twice(self):
        self.client.poll.return_value = {"status": "failed", "error": {"message": "content rejected"}}
        self.send.side_effect = [response({"id": "rejected-1", "status": "failed", "error": {"message": "content rejected"}})]
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "rejected-1") as error:
                await self.video.generate(**self.vid)
            self.assertIn("content rejected", str(error.exception))
        self.send.assert_called_once()

    async def test_concurrent_duplicate_stops_before_second_upload(self):
        entered, leave = threading.Event(), threading.Event()

        def pause_upload(method, url, **kw):
            if "?model=muse2" in url:
                entered.set()
                self.assertTrue(leave.wait(timeout=5))
            return self.dispatch(method, url, **kw)
        self.send.side_effect = pause_upload
        args = dict(self.vid, 首帧=torch.zeros((1, 16, 16, 3)))
        pending = asyncio.create_task(self.video.generate(**args))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, timeout=5))
            with self.assertRaisesRegex(RuntimeError, "相同任务已在运行"):
                await self.video.generate(**args)
        finally:
            leave.set()
        self.assertEqual((await pending)[1], "t-1")
        self.assertEqual((len(self.uploads), len(self.posts)), (1, 1))

    async def test_lost_receipt_or_unknown_status_never_resubmits(self):
        for node, args in ((self.video, self.vid), (self.audio, self.aud)):
            for i, issue in enumerate((v.requests.Timeout(), response({}, 502), response({}, 202), response({}, 307))):
                self.send.reset_mock()
                self.send.side_effect = [issue]
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        await node.generate(**{**args, "🎲 随机种": i})
                self.send.assert_called_once()

    async def test_queue_resume_and_original_video_id(self):
        self.send.side_effect = [
            response({"id": "queued-1", "status": "queued"}, 202),
            v.requests.ConnectionError("lost"),
            response({"status": "succeeded"}),
            response({"id": "media-1"}),
        ]
        with self.assertRaisesRegex(RuntimeError, "queued-1"):
            await self.video.generate(**self.vid)
        result = await self.video.generate(**self.vid)
        self.assertEqual(result[1], "media-1")
        self.assertEqual([c.args[0] for c in self.send.call_args_list], ["POST", "GET", "GET", "GET"])
        self.client.poll.assert_called_once_with("media-1", 3600, 5, endpoint="/v1/videos")

    async def test_expired_queue_and_old_receipt_do_not_reset_generation(self):
        self.send.side_effect = [response({"id": "queue-x", "status": "accepted"}, 202), response({"status": "expired"})]
        with self.assertRaisesRegex(RuntimeError, "expired"):
            await self.video.generate(**self.vid)
        with patch.object(v.runtime, "_JOB_RECOVERY_SECONDS", -1):
            with self.assertRaisesRegex(RuntimeError, "indeterminate"):
                await self.video.generate(**self.vid)
        self.assertEqual([c.args[0] for c in self.send.call_args_list], ["POST", "GET"])

    async def test_mapped_calls_overlap(self):
        for node, args, field in ((self.video, self.vid, "提示词"), (self.audio, self.aud, "正文")):
            self.assertTrue(inspect.iscoroutinefunction(getattr(node, node.FUNCTION)))
            barrier = threading.Barrier(2, timeout=6)
            def accept(method, url, **kw):
                barrier.wait()
                return response({"id": "task-" + kw["json"]["prompt"]})
            self.send.side_effect = accept
            with patch.object(v, "_decode_audio", return_value={"sample_rate": 44100}):
                results = await asyncio.gather(*(node.generate(**dict(args, **{field: item})) for item in ("a", "b")))
            self.assertEqual([r[1] for r in results], ["task-a", "task-b"])
