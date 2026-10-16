import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.request import Request
from PIL import Image,ImageEnhance,ImageOps
from montek.price_visual import closest_product,feature_distance,feature_text,photo_features
from montek.vision import CACHE_VERSION,MODEL_SHA256,VisionEngine,VisionUnavailable,_HTTPSModelRedirect,normalize_vector,preprocess,rank_embeddings
from tests.test_price_scan import picture

class VisualDescriptorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.folder=Path(self.temp.name)
        self.references=[]
        for record_id,kind in enumerate(("charger","cable","protector"),1):
            path=self.folder/(kind+".png")
            path.write_bytes(picture(kind))
            self.references.append({"product_id":record_id,"feature":feature_text(path)})

    def tearDown(self):
        self.temp.cleanup()

    def test_rotated_object_matches_a_distinct_reference(self):
        with Image.open(self.folder/"charger.png") as image:
            image.rotate(90,expand=True).save(self.folder/"scan.png")
        query=photo_features(self.folder/"scan.png")
        self.assertEqual(closest_product(query,self.references),1)
        self.assertEqual(query["v"],1,"Export/import compatibility is retained")
        self.assertEqual(query["robust"]["v"],2)

    def test_brightness_and_framing_do_not_require_the_exact_reference(self):
        with Image.open(self.folder/"cable.png") as image:
            altered=ImageEnhance.Brightness(image).enhance(.72)
            altered=ImageOps.expand(altered,border=(35,10,55,65),fill=(184,184,184))
            altered.save(self.folder/"scan.png")
        self.assertEqual(closest_product(photo_features(self.folder/"scan.png"),self.references),2)

    def test_unknowns_and_identical_variants_are_not_auto_identified(self):
        path=self.folder/"unknown.png"
        path.write_bytes(picture("unknown"))
        self.assertIsNone(closest_product(photo_features(path),self.references))
        duplicate=[self.references[0],{**self.references[0],"product_id":42}]
        self.assertIsNone(closest_product(photo_features(self.folder/"charger.png"),duplicate))

    def test_malformed_features_cannot_break_scanning(self):
        query=photo_features(self.folder/"charger.png")
        bad=json.loads(json.dumps(query))
        bad["robust"]["samples"][0]["gray"]="not base64"
        self.assertIsNone(feature_distance(query,bad))
        old={key:value for key,value in query.items() if key!="robust"}
        self.assertLess(feature_distance(query,old)["distance"],.01)

class VisionEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.folder=Path(self.temp.name)
        self.engine=VisionEngine(self.folder)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def vector(a,b=0):
        return [a,b]+[0.0]*510

    def test_official_clip_preprocessor_shape_dtype_and_values(self):
        import numpy as np
        image=Image.new("RGB",(400,200),(255,0,127))
        pixels=preprocess(image)
        self.assertEqual(pixels.shape,(1,3,224,224))
        self.assertEqual(pixels.dtype,np.float32)
        self.assertTrue(np.isfinite(pixels).all())
        self.assertAlmostEqual(float(pixels[0,0,0,0]),(1-.48145466)/.26862954,places=5)
        self.assertEqual(image.size,(400,200),"The caller's image is untouched")
        image.close()

    def test_cosine_retrieval_combines_angles_and_preserves_variants(self):
        query=[self.vector(1)]
        ranked=rank_embeddings(query,[{"product_id":7,"vectors":[self.vector(.8,.6),self.vector(1)]},
                                      {"product_id":9,"vectors":[self.vector(0,1)]},
                                      {"product_id":11,"vectors":[self.vector(1)]}])
        self.assertEqual({ranked[0][0],ranked[1][0]},{7,11})
        self.assertAlmostEqual(ranked[-1][1],0)
        self.assertAlmostEqual(sum(x*x for x in normalize_vector(self.vector(9))),1)
        with self.assertRaises(ValueError):
            normalize_vector([float("nan")]*512)
        with self.assertRaises(ValueError):
            normalize_vector([0]*512)

    def test_uninstalled_model_is_explicit_and_keeps_manual_fallback(self):
        self.assertFalse(self.engine.status()["available"])
        with self.assertRaises(VisionUnavailable):
            self.engine._get_session()

    def test_download_checks_fixed_checksum_and_removes_partials(self):
        content=b"verified model fixture"
        opener=Mock()
        opener.open.return_value=io.BytesIO(content)
        with patch("montek.vision.build_opener",return_value=opener),patch("montek.vision.MODEL_BYTES",len(content)),patch("montek.vision.MODEL_SHA256",hashlib.sha256(content).hexdigest()):
            self.engine._download()
            self.assertTrue(self.engine._verified())
        self.assertEqual(self.engine.model.read_bytes(),content)
        opener.open.return_value=io.BytesIO(b"x"*len(content))
        with patch("montek.vision.build_opener",return_value=opener),patch("montek.vision.MODEL_BYTES",len(content)),patch("montek.vision.MODEL_SHA256",hashlib.sha256(content).hexdigest()):
            with self.assertRaises(ValueError):
                self.engine._download()
        self.assertEqual(self.engine.model.read_bytes(),content,"A failed update preserves the verified previous file")
        self.assertEqual(list(self.engine.model.parent.glob("*.part")),[])

    def test_redirects_never_allow_plain_http_or_arbitrary_hosts(self):
        handler=_HTTPSModelRedirect()
        request=Request("https://huggingface.co/pinned-model")
        for url in ("http://huggingface.co/model","https://example.com/model","https://hf.co.evil.invalid/model"):
            with self.assertRaises(ValueError):
                handler.redirect_request(request,None,302,"",{},url)
        allowed=handler.redirect_request(request,None,302,"",{},"https://cas-bridge.xethub.hf.co/file")
        self.assertEqual(allowed.full_url,"https://cas-bridge.xethub.hf.co/file")

    def test_cpu_embeddings_are_cached_and_a_corrupt_cache_is_rebuilt(self):
        import numpy as np
        path=self.folder/"reference.png"
        path.write_bytes(picture())
        session=Mock()
        session.run.return_value=[np.asarray([self.vector(1)],dtype=np.float32)]
        with patch.object(self.engine,"_get_session",return_value=session):
            first=self.engine.embed_photo(path)
            self.assertEqual(session.run.call_count,3)
            self.assertEqual(first,self.engine.embed_photo(path))
            self.assertEqual(session.run.call_count,3,"The same reference is not inferred again")
            entry=next(self.engine.cache.glob("*.json"))
            entry.write_text('{"version":"broken"}',encoding="utf-8")
            self.engine.embed_photo(path)
            self.assertEqual(session.run.call_count,6)
            cached=json.loads(entry.read_text(encoding="utf-8"))
            self.assertEqual(cached["version"],CACHE_VERSION)
            self.assertEqual(cached["model"],MODEL_SHA256)

    def test_asynchronous_install_is_deduplicated_and_progress_finishes(self):
        entered=threading.Event()
        finish=threading.Event()
        def download():
            entered.set()
            self.assertTrue(finish.wait(4))
        with patch.object(self.engine,"dependencies",return_value=True),patch.object(self.engine,"_verified",return_value=False),patch.object(self.engine,"_download",side_effect=download),patch.object(self.engine,"_get_session",return_value=Mock()):
            self.assertTrue(self.engine.install_async([],self.folder))
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.engine.status()["state"],"downloading")
            self.assertFalse(self.engine.install_async([],self.folder))
            finish.set()
            self.engine._worker.join(3)
            self.assertEqual(self.engine._progress["state"],"ready")
            self.assertEqual(self.engine._progress["percent"],100)

    def test_scan_queries_never_write_a_durable_embedding_cache(self):
        import numpy as np
        path=self.folder/"scan.png"
        path.write_bytes(picture())
        session=Mock()
        session.run.return_value=[np.asarray([self.vector(1)],dtype=np.float32)]
        with patch.object(self.engine,"_get_session",return_value=session):
            self.assertEqual(len(self.engine.embed_photo(path,cache=False)),3)
            self.assertFalse(self.engine.cache.exists())
        with patch.object(self.engine,"status",return_value={"available":True}),patch.object(self.engine,"embed_photo",return_value=[self.vector(1)]) as embed:
            self.engine.rank_photo(path,[],self.folder)
            embed.assert_called_once_with(path,cache=False)

    def test_missing_dependencies_are_reported_without_a_download(self):
        with patch.object(self.engine,"dependencies",return_value=False),patch.object(self.engine,"_download") as download:
            self.assertFalse(self.engine.install_async([],self.folder))
            download.assert_not_called()
            self.assertIn("installer.bat",self.engine.status()["message"])

if __name__=="__main__":
    unittest.main()
