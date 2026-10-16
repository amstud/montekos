import hashlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.error import URLError

from montek.vision import VisionEngine,VisionUnavailable

class Response(io.BytesIO):
    def __init__(self,content,status=200,content_range=None,interrupt=False):
        super().__init__(content)
        self.status=status
        self.headers={'Content-Range':content_range} if content_range else {}
        self.interrupt=interrupt
        self.reads=0
    def read(self,size=-1):
        self.reads+=1
        if self.interrupt and self.reads>1:
            raise URLError('Connection dropped')
        return super().read(size)

class VisionReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.folder=Path(self.temp.name)
        self.engine=VisionEngine(self.folder)
        self.content=b'public pinned synthetic model fixture'
        self.sha=hashlib.sha256(self.content).hexdigest()
        self.partial=self.engine.model.with_name('clip-'+self.sha[:16]+'.part')
    def tearDown(self):
        self.temp.cleanup()
    def download(self,opener):
        with patch('montek.vision.build_opener',return_value=opener),patch('montek.vision.MODEL_BYTES',len(self.content)),patch('montek.vision.MODEL_SHA256',self.sha),patch('montek.vision.time.sleep'):
            self.engine._download()
    def prefix(self):
        self.partial.parent.mkdir(parents=True,exist_ok=True)
        self.partial.write_bytes(self.content[:8])
    def test_interrupted_transfer_resumes_instead_of_downloading_again(self):
        opener=Mock()
        opener.open.side_effect=[Response(self.content[:8],interrupt=True),Response(self.content[8:],206,f'bytes 8-{len(self.content)-1}/{len(self.content)}')]
        self.download(opener)
        self.assertEqual(opener.open.call_count,2)
        self.assertEqual(opener.open.call_args_list[1].args[0].get_header('Range'),'bytes=8-')
        self.assertEqual(self.engine.model.read_bytes(),self.content)
        self.assertFalse(self.partial.exists())
    def test_server_ignoring_range_restarts_file_without_duplicate_prefix(self):
        self.prefix()
        opener=Mock();opener.open.return_value=Response(self.content)
        self.download(opener)
        self.assertEqual(opener.open.call_args.args[0].get_header('Range'),'bytes=8-')
        self.assertEqual(self.engine.model.read_bytes(),self.content)
    def test_interrupted_partial_survives_retry_and_never_replaces_previous_model(self):
        self.prefix()
        old=b'previous valid model'
        self.engine.model.write_bytes(old)
        opener=Mock();opener.open.side_effect=URLError('Wi-Fi unavailable')
        with self.assertRaises(URLError):self.download(opener)
        self.assertEqual(opener.open.call_count,3)
        self.assertEqual(self.partial.read_bytes(),self.content[:8])
        self.assertEqual(self.engine.model.read_bytes(),old)
        resumed=Mock();resumed.open.return_value=Response(self.content[8:],206,f'bytes 8-{len(self.content)-1}/{len(self.content)}')
        self.download(resumed)
        self.assertEqual(self.engine.model.read_bytes(),self.content)
    def test_wrong_range_or_checksum_is_rejected_and_partial_deleted(self):
        self.prefix()
        old=b'previous valid model';self.engine.model.write_bytes(old)
        opener=Mock();opener.open.return_value=Response(self.content[8:],206,'bytes 0-999/1000')
        with self.assertRaises(ValueError):self.download(opener)
        self.assertFalse(self.partial.exists())
        opener.open.return_value=Response(b'x'*len(self.content))
        with self.assertRaises(ValueError):self.download(opener)
        self.assertFalse(self.partial.exists())
        self.assertEqual(self.engine.model.read_bytes(),old)
    def test_status_during_model_initialization_does_not_wait_for_session_lock(self):
        self.engine._progress={'state':'indexing','percent':90,'message':'Loading'}
        results=[]
        with self.engine._session_lock,patch.object(self.engine,'dependencies',return_value=True):
            worker=threading.Thread(target=lambda:results.append(self.engine.status()))
            worker.start();worker.join(.5)
            self.assertFalse(worker.is_alive(),'Progress stays responsive while ONNX initializes')
        self.assertEqual(results[0]['state'],'indexing')
    def test_one_corrupt_reference_does_not_fail_the_model_install(self):
        name='a'*32+'.jpg';(self.folder/name).write_bytes(b'bad photo')
        with patch.object(self.engine,'dependencies',return_value=True),patch.object(self.engine,'_verified',return_value=True),patch.object(self.engine,'_get_session'),patch.object(self.engine,'embed_photo',side_effect=OSError('corrupt')):
            self.assertTrue(self.engine.install_async([{'photo':name},{'photo':name}],self.folder))
            self.engine._worker.join(2)
            self.assertEqual(self.engine._progress['state'],'ready')
    def test_runtime_repair_instructions_are_not_overwritten_with_network_error(self):
        def runtime_error():
            self.engine._update(state='error',message='Relancez installer.bat pour installer le moteur visuel.')
            raise VisionUnavailable('Runtime unavailable')
        with patch.object(self.engine,'dependencies',return_value=True),patch.object(self.engine,'_verified',return_value=True),patch.object(self.engine,'_get_session',side_effect=runtime_error):
            self.assertTrue(self.engine.install_async([],self.folder));self.engine._worker.join(2)
            self.assertIn('installer.bat',self.engine._progress['message'])

if __name__=='__main__':unittest.main()
