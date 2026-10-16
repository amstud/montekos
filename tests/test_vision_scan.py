import base64
import io
import json
import re
import unittest
from unittest.mock import Mock,patch
from PIL import Image
from montek.db import get_db
from montek.vision import VisionUnavailable
from tests import test_price_scan as price_helpers
from tests.test_price_scan import picture

class VisionScanIntegrationTests(unittest.TestCase):
    setUp=price_helpers.PriceScanTests.setUp
    tearDown=price_helpers.PriceScanTests.tearDown
    post=price_helpers.PriceScanTests.post
    add=price_helpers.PriceScanTests.add

    @staticmethod
    def fake_engine(available=True):
        engine=Mock()
        engine.status.return_value={"available":available,"installed":available,"state":"ready" if available else "missing",
                                    "percent":100 if available else 0,"message":"","dependencies":True}
        return engine

    def test_semantic_candidates_show_server_prices_and_require_variant_choice(self):
        self.add()
        self.add("Câble USB-C", "14.50", "cable")
        self.add("Protecteur écran", "19.00", "protector")
        model=self.fake_engine()
        model.rank_photo.return_value=[(1,.91),(2,.89),(3,.85)]
        before=set(self.photo_folder.iterdir())
        with patch("montek.price_scan.engine",return_value=model):
            response=self.post("/prices/scan",{"photo":(io.BytesIO(picture()),"scan.png")})
        body=response.get_data(as_text=True)
        self.assertEqual(response.status_code,200)
        self.assertIn("Produits proches",body)
        self.assertIn("Confirmez la référence / variante",body)
        self.assertNotIn("Confirmer ce produit",body,"Close variants must remain choices")
        self.assertIn("34,44 $",body,"The candidate amount includes configured taxes")
        self.assertEqual(body.count('class="price-candidate"'),3)
        self.assertEqual(set(self.photo_folder.iterdir()),before,"Temporary scan photo is deleted")
        response=self.post("/prices/scan",{"action":"select","product_id":"2","price":"0.01"})
        self.assertIn("16,68 $",response.get_data(as_text=True))
        self.assertNotIn("0,01 $",response.get_data(as_text=True))

    def test_unavailable_or_memory_limited_model_uses_local_visual_fallback(self):
        self.add()
        model=self.fake_engine()
        model.rank_photo.side_effect=VisionUnavailable("Not enough memory")
        with patch("montek.price_scan.engine",return_value=model):
            response=self.post("/prices/scan",{"photo":(io.BytesIO(picture()),"scan.png")})
        self.assertEqual(response.status_code,200)
        self.assertIn("Confirmer ce produit",response.get_data(as_text=True))
        self.assertNotIn("Not enough memory",response.get_data(as_text=True))

    def test_blank_photo_never_calls_the_model_and_preview_stays_small(self):
        self.add()
        stream=io.BytesIO()
        Image.new("RGB",(1200,900),"white").save(stream,"JPEG")
        model=self.fake_engine()
        with patch("montek.price_scan.engine",return_value=model):
            response=self.post("/prices/scan",{"photo":(io.BytesIO(stream.getvalue()),"blank.jpg")})
        model.rank_photo.assert_not_called()
        body=response.get_data(as_text=True)
        encoded=re.search(r'data:image/jpeg;base64,([A-Za-z0-9+/=]+)',body).group(1)
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as preview:
            self.assertLessEqual(max(preview.size),480)

    def test_legacy_reference_descriptors_are_rebuilt_from_private_photos(self):
        self.add()
        with self.app.app_context():
            row=get_db().execute("SELECT * FROM price_product_photos").fetchone()
            feature=json.loads(row["feature"])
            feature.pop("robust")
            with get_db():
                get_db().execute("UPDATE price_product_photos SET feature=? WHERE id=?",(json.dumps(feature),row["id"]))
        response=self.post("/prices/scan",{"photo":(io.BytesIO(picture()),"scan.png")})
        self.assertEqual(response.status_code,200)
        with self.app.app_context():
            feature=json.loads(get_db().execute("SELECT feature FROM price_product_photos").fetchone()[0])
            self.assertEqual(feature["v"],1)
            self.assertEqual(feature["robust"]["v"],2)

    def test_model_installation_and_status_do_not_block_and_keep_csrf(self):
        model=self.fake_engine(False)
        model.install_async.return_value=True
        model.status.return_value.update(state="downloading",percent=20)
        with patch("montek.price_scan.engine",return_value=model):
            response=self.client.post("/prices/vision/install",data={"csrf_token":self.csrf},headers={"Accept":"application/json"})
            self.assertEqual(response.status_code,202)
            self.assertEqual(response.json["percent"],20)
            self.assertEqual(self.client.get("/prices/vision/status").json["state"],"downloading")
            self.assertEqual(self.client.post("/prices/vision/install",data={}).status_code,400)
            self.assertEqual(model.install_async.call_count,1)
        response.close()

if __name__=="__main__":
    unittest.main()
