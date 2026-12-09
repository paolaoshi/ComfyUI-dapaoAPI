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
                    metadata=client.submit.call_args.args[0]["metadata"]
                    self.assertEqual([m["type"] for m in metadata.get("input",{}).get("media",[])],roles)
                    self.assertEqual(quote.call_args.kwargs["json"]["reference_video_seconds"],roles.count("reference_video")*2.5)
                    self.assertIs(metadata["parameters"]["audio"], False)
                    self.assertEqual(metadata["parameters"]["output_format"],"mov")
                    self.assertEqual(result[-1],"frame")
                    client.poll.assert_called_with("original-job",3600,5,endpoint="/v1/videos")
