import asyncio
import base64
import importlib
import inspect
import io
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import torch
from PIL import Image

pkg = types.ModuleType('seedream55_tests');pkg.__path__=[str(Path(__file__).resolve().parent)];sys.modules[pkg.__name__]=pkg
model=importlib.import_module(pkg.__name__+'.seedream55_image')
node=importlib.import_module(pkg.__name__+'.seedream55_image_node')


class Tests(unittest.TestCase):
    def setUp(self):
        for target in ('requests.request', 'requests.sessions.Session.request'):
            guard=patch(target,side_effect=AssertionError('Network forbidden'));guard.start();self.addCleanup(guard.stop)
        out=io.BytesIO();Image.new('RGB',(16,16),'green').save(out,'PNG')
        self.response={'data':[{'b64_json':base64.b64encode(out.getvalue()).decode()}]}

    def run_node(self, **kw):
        return asyncio.run(node.DapaoSeedream55ImageNode().generate(**{'🔑 API密钥':'offline','📝 提示词':'test',**kw}))

    def test_contract_and_output(self):
        for res in model.RESOLUTIONS:
            for ratio in model.RATIOS:
                with patch.object(model,'submit_json_task',return_value=self.response) as submit:
                    result=self.run_node(**{'🧩 清晰度':res,'📐 图片尺寸/比例':ratio,'🎲 随机种':123})
                    kw=submit.call_args.kwargs
                    self.assertEqual(kw['payload'],{'model':'seedream-5.5','prompt':'test','resolution':res.lower(),'size':ratio,'n':1,'response_format':'url'})
                    self.assertEqual(kw['recovery_salt'],'123');self.assertTrue(kw['reuse_succeeded'])
                    self.assertEqual(tuple(result[0].shape),(1,16,16,3));self.assertIn('0.20',result[2])

    def test_references_preprocess_order_and_boundaries(self):
        with patch.object(model,'ensure_asset_references',return_value=['asset://file-a','asset://file-b']) as upload, patch.object(model,'submit_json_task',return_value=self.response) as submit:
            self.run_node(**{'🖼️ 图像1':torch.zeros((1,2500,1000,3)), '🖼️ 图像2':torch.ones((1,12,12,3))})
            blobs=upload.call_args.args[1]
            self.assertEqual(Image.open(io.BytesIO(blobs[0][0])).size,(819,2048))
            self.assertEqual(submit.call_args.kwargs['payload']['images'],['asset://file-a','asset://file-b'])
            self.assertEqual(submit.call_args.kwargs['endpoint'],'/v1/images/edits')
        for kw in [{'🧩 清晰度':'4K'},{'📐 图片尺寸/比例':'32:1'},{'🖼️ 图像1':torch.zeros((7,10,10,3))}]:
            with patch.object(model,'submit_json_task') as submit,patch.object(model,'ensure_asset_references') as upload:
                with self.assertRaises(RuntimeError):self.run_node(**kw)
                submit.assert_not_called();upload.assert_not_called()

    def test_async_list_mapping_overlaps_and_does_not_retry_paid_errors(self):
        self.assertTrue(inspect.iscoroutinefunction(node.DapaoSeedream55ImageNode.generate))
        barrier=threading.Barrier(2)
        def reply(**kw):barrier.wait(timeout=5);return self.response
        async def both():return await asyncio.gather(*(node.DapaoSeedream55ImageNode().generate(**{'🔑 API密钥':'offline','📝 提示词':str(i)}) for i in range(2)))
        with patch.object(model,'submit_json_task',side_effect=reply) as submit:
            self.assertEqual(len(asyncio.run(both())),2);self.assertEqual(submit.call_count,2)
        with patch.object(model,'submit_json_task',side_effect=RuntimeError('HTTP 502 upstream failed sk-secret')) as submit:
            with self.assertRaisesRegex(RuntimeError,'502') as error:self.run_node()
            self.assertNotIn('sk-secret',str(error.exception));submit.assert_called_once()

    def test_six_optional_inputs_keep_reference_order(self):
        refs=['asset://file-'+str(i) for i in range(1,7)]
        with patch.object(model,'ensure_asset_references',return_value=refs) as upload, patch.object(model,'submit_json_task',return_value=self.response) as submit:
            self.run_node(**{'🖼️ 图像'+str(i):torch.full((1,16,16,3),i/10) for i in range(1,7)})
            blobs=upload.call_args.args[1]
            self.assertEqual(len(blobs),6)
            pixels=[Image.open(io.BytesIO(blob[0])).getpixel((0,0))[0] for blob in blobs]
            self.assertEqual(pixels,sorted(set(pixels)))
            self.assertEqual(submit.call_args.kwargs['payload']['images'],refs)


if __name__=='__main__':unittest.main()
