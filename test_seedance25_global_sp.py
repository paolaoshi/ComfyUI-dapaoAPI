"""SP is query-only. Never upload or submit from saved workflows."""
import threading
import asyncio
import importlib
import inspect
import unittest
from unittest.mock import patch
import test_seedance25_allround_video as fixture

mod = importlib.import_module(fixture.PACKAGE + ".seedance25_global_sp_video_node")

class GlobalSPTests(unittest.TestCase):
    setUp = fixture.Tests.setUp
    upload = fixture.Tests.upload
    request = fixture.Tests.request

    def args(self, **extra):
        return {"🔑 API密钥": "offline-key", "📝 提示词": "测试", **extra}

    def run_node(self, **extra):
        return asyncio.run(mod.DapaoSeedance25GlobalSPVideoNode().generate(**self.args(**extra)))

    def test_saved_workflows_never_upload_or_submit(self):
        node = mod.DapaoSeedance25GlobalSPVideoNode
        self.assertTrue(node.DEPRECATED)
        self.assertTrue(inspect.iscoroutinefunction(node.generate))
        self.assertIn("🆔 继续任务ID", node.INPUT_TYPES()["optional"])
        for model in (mod.MODEL_ID, "seedance-2.5-global-sp"):
            with self.subTest(model=model), self.assertRaisesRegex(RuntimeError, "已下架"):
                self.run_node(**{"🤖 模型": model, "🖼️ 参考图1": object()})
        with self.assertRaisesRegex(RuntimeError, "格式无效"):
            self.run_node(**{"🆔 继续任务ID": "../bad"})
        fixture.runtime.submit_json_task.assert_not_called()
        fixture.runtime.ensure_asset_references.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_resume_only_queries_the_original_id(self):
        result = {"status": "completed", "metadata": {"url": "https://example.com/result.mp4"}}
        with patch.object(fixture.base.DapaoSeedanceRelayClient, "_request_json", return_value=result) as request, \
             patch.object(mod.dreambrush_runtime, "resume_queue_job", create=True, return_value={"id": "task_old"}) as queue:
            for value in ("task_old", "job_old"):
                out = self.run_node(**{"🆔 继续任务ID": value})
                self.assertEqual(len(out), 4)
                self.assertEqual(out[1], "task_old")
                self.assertEqual(request.call_args.args, ("GET", "/v1/videos/task_old"))
            self.assertEqual(request.call_count, 2)
            self.assertEqual(queue.call_count, 1)
            queue.return_value = {"id": "job_old"}
            with self.assertRaisesRegex(RuntimeError, "缺少视频任务"):
                self.run_node(**{"🆔 继续任务ID": "job_old"})
            self.assertEqual(request.call_count, 2)
        fixture.runtime.submit_json_task.assert_not_called()
        fixture.runtime.ensure_asset_references.assert_not_called()

    def test_concurrent_query_failures_never_resubmit(self):
        barrier = threading.Barrier(2, timeout=4)
        def blocked(task_id, *args):
            barrier.wait()
            raise RuntimeError("HTTP 503")
        async def run():
            node = mod.DapaoSeedance25GlobalSPVideoNode()
            return await asyncio.gather(*(node.generate(**self.args(**{"🆔 继续任务ID": name}))
                                          for name in ("task_a", "task_b")), return_exceptions=True)
        with patch.object(mod.GlobalSPClient, "poll", side_effect=blocked):
            errors = asyncio.run(run())
        for err, name in zip(errors, ("task_a", "task_b")):
            self.assertIsInstance(err, RuntimeError)
            self.assertIn(name, str(err))
            self.assertIn("503", str(err))
        fixture.runtime.submit_json_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()
