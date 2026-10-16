import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from montek import create_app
from montek.backup import export_data,restore_data
from montek.db import get_db

def picture(kind="charger",size=(220,180),offset=0):
    image=Image.new("RGB",size,"white")
    draw=ImageDraw.Draw(image)
    if kind=="charger":
        draw.rounded_rectangle((55+offset,50,165+offset,150),radius=12,fill="#202c43")
        draw.rectangle((75+offset,20,90+offset,50),fill="#aeb8c3")
        draw.rectangle((127+offset,20,142+offset,50),fill="#aeb8c3")
        draw.rectangle((90+offset,110,132+offset,120),fill="black")
    elif kind=="cable":
        draw.arc((20,15,190,160),15,340,fill="#202c43",width=10)
        draw.rectangle((165,65,190,95),fill="#202c43")
        draw.rectangle((167,95,187,110),fill="#aeb8c3")
    elif kind=="protector":
        draw.rounded_rectangle((58,15,160,165),radius=8,fill="#bfe8ee",outline="#277f9f",width=6)
        draw.ellipse((100,25,115,32),fill="#277f9f")
    elif kind=="unknown":
        draw.polygon(((110,15),(202,160),(18,160)),fill="#cb382f")
        draw.ellipse((75,65,140,120),fill="#f6cc26")
    stream=io.BytesIO()
    image.save(stream,"PNG")
    return stream.getvalue()

class PriceScanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.photo_folder=Path(self.temp.name)/"photos"
        self.app=create_app({"TESTING":True,"SECRET_KEY":"price-test","DATABASE":str(Path(self.temp.name)/"test.sqlite"),
                             "UPLOAD_FOLDER":str(self.photo_folder)})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
    def tearDown(self):
        self.temp.cleanup()
    def post(self,url,data):
        response=self.client.post(url,data={**data,"csrf_token":self.csrf})
        response.request.environ["wsgi.input"].close()
        return response
    def add(self,name="Chargeur USB-C 30 W",price="29.95",kind="charger",reference=True):
        values={"name":name,"category":"Chargeurs","sku":"CH-30","price":price}
        if reference:
            values["photos"]=(io.BytesIO(picture(kind)),"reference.png")
        return self.post("/prices/catalog",values)
    def test_catalogue_exact_price_and_image_matching(self):
        self.assertEqual(self.add().status_code,302)
        self.add("Câble USB-C", "14.50", "cable")
        with self.app.app_context():
            product=get_db().execute("SELECT * FROM price_products WHERE id=1").fetchone()
            self.assertEqual(product["price"],2995)
            reference=get_db().execute("SELECT * FROM price_product_photos WHERE product_id=1").fetchone()
            self.assertEqual(json.loads(reference["feature"])["v"],1)
            self.assertTrue((self.photo_folder/reference["photo"]).exists())
        existing=set(self.photo_folder.iterdir())
        response=self.post("/prices/scan",{"action":"scan","photo":(io.BytesIO(picture("charger",offset=3)),"taken.png")})
        self.assertEqual(response.status_code,200)
        self.assertIn("Chargeur USB-C 30 W",response.get_data(as_text=True))
        self.assertIn("Confirmer ce produit",response.get_data(as_text=True))
        self.assertIn("29,95 $",response.get_data(as_text=True))
        self.assertIn(b"data:image/jpeg;base64,",response.data)
        self.assertEqual(set(self.photo_folder.iterdir()),existing,"The scan photo must not be retained")
    def test_unknown_and_ambiguous_variants_use_manual_list(self):
        self.add()
        response=self.post("/prices/scan",{"photo":(io.BytesIO(picture("unknown")),"unknown.png")})
        self.assertIn("Aucun produit reconnu avec certitude",response.get_data(as_text=True))
        self.add("Chargeur USB-C 65 W", "49.95")
        response=self.post("/prices/scan",{"photo":(io.BytesIO(picture()),"same-object.png")})
        self.assertIn("Aucun produit reconnu avec certitude",response.get_data(as_text=True))
        self.assertNotIn("Confirmer ce produit",response.get_data(as_text=True))
        response=self.post("/prices/scan",{"action":"select","product_id":"2","price":"0.01"})
        self.assertIn("49,95 $",response.get_data(as_text=True))
        self.assertIn("PRODUIT SÉLECTIONNÉ",response.get_data(as_text=True))
    def test_manual_selection_does_not_need_reference_photos(self):
        self.add("Protecteur écran iPhone", "19.00",reference=False)
        response=self.post("/prices/scan",{"action":"select","product_id":"1"})
        self.assertEqual(response.status_code,200)
        self.assertIn("19,00 $",response.get_data(as_text=True))
        self.assertEqual(list(self.photo_folder.iterdir()),[])
        self.assertEqual(self.post("/prices/scan",{"action":"select","product_id":"999"}).status_code,404)
    def test_no_catalogue_has_no_invented_price(self):
        response=self.post("/prices/scan",{"photo":(io.BytesIO(picture()),"scan.png")})
        self.assertIn("Aucun produit reconnu avec certitude",response.get_data(as_text=True))
        self.assertIn("Votre catalogue est vide.",response.get_data(as_text=True))
        self.assertNotIn(b"price-result-value",response.data)
        self.assertEqual(list(self.photo_folder.iterdir()),[])
    def test_flat_image_cannot_match(self):
        self.add()
        stream=io.BytesIO()
        Image.new("RGB",(220,180),"white").save(stream,"PNG")
        response=self.post("/prices/scan",{"photo":(io.BytesIO(stream.getvalue()),"plain.png")})
        self.assertIn("Aucun produit reconnu avec certitude",response.get_data(as_text=True))
    def test_catalogue_multiple_references_edit_delete_and_private_images(self):
        self.assertEqual(self.add().status_code,302)
        response=self.post("/prices/catalog/1/edit",{"name":"Chargeur compact","category":"USB-C","sku":"new","price":"34.95",
                  "photos":[(io.BytesIO(picture("cable")),"detail.png"),(io.BytesIO(picture("protector")),"other.png")]})
        self.assertEqual(response.status_code,302)
        self.assertEqual(len(list(self.photo_folder.iterdir())),3)
        response=self.client.get("/prices/photos/1")
        self.assertEqual(response.mimetype,"image/jpeg")
        self.assertEqual(response.headers["Cache-Control"],"private, no-store")
        response.close()
        self.assertEqual(self.client.get("/prices/photos/999").status_code,404)
        self.assertEqual(self.post("/prices/catalog/1/photos/1/remove",{}).status_code,302)
        self.assertEqual(len(list(self.photo_folder.iterdir())),2)
        self.assertEqual(self.post("/prices/catalog/1/remove",{}).status_code,302)
        self.assertEqual(list(self.photo_folder.iterdir()),[])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM price_product_photos").fetchone()[0],0)
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM price_products").fetchone()[0],0)
    def test_invalid_catalogue_photo_rolls_back_and_cleans_saved_files(self):
        response=self.post("/prices/catalog",{"name":"Incomplete","price":"20","photos":[
            (io.BytesIO(picture()),"good.png"),(io.BytesIO(b"not an image"),"fake.png")]})
        self.assertEqual(response.status_code,422)
        self.assertEqual(list(self.photo_folder.iterdir()),[])
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM price_products").fetchone()[0],0)
    def test_deleting_reference_preserves_shared_backup_attachment(self):
        self.add()
        self.add("Second reference",reference=False)
        with self.app.app_context():
            existing=get_db().execute("SELECT * FROM price_product_photos WHERE id=1").fetchone()
            name=existing["photo"]
            with get_db():
                get_db().execute("INSERT INTO price_product_photos(product_id,photo,feature,created_at) VALUES(?,?,?,?)",
                                 (2,name,existing["feature"],existing["created_at"]))
        self.post("/prices/catalog/1/remove",{})
        self.assertTrue((self.photo_folder/name).exists())
        self.post("/prices/catalog/2/remove",{})
        self.assertFalse((self.photo_folder/name).exists())
    def test_invalid_prices_cannot_be_saved_or_change_existing_price(self):
        for price in ("", "-1", "NaN", "1000001", "abc"):
            self.assertEqual(self.add(price=price,reference=False).status_code,422)
        self.add(reference=False)
        self.post("/prices/catalog/1/edit",{"name":"bad","price":"-99"})
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT price FROM price_products WHERE id=1").fetchone()[0],2995)
    def test_reference_limit_and_product_text_is_escaped(self):
        values={"name":"<img src=x onerror=alert(1)>","price":"30","photos":[(io.BytesIO(picture()),f"photo-{i}.png") for i in range(5)]}
        self.assertEqual(self.post("/prices/catalog",values).status_code,422)
        self.assertEqual(list(self.photo_folder.iterdir()),[])
        self.add(name="<img src=x onerror=alert(1)>",reference=False)
        response=self.client.get("/prices/scan")
        self.assertNotIn(b"<img src=x onerror=alert(1)>",response.data)
        self.assertIn(b"&lt;img",response.data)
    def test_client_mode_cannot_access_catalogue_or_images_or_prices(self):
        self.add()
        with self.client.session_transaction() as session:
            session["customer_mode"]=True
        for url in ("/prices/scan","/prices/catalog","/prices/photos/1"):
            response=self.client.get(url)
            self.assertEqual(response.status_code,302,url)
            self.assertIn("/intake",response.location)
        response=self.post("/prices/catalog",{"name":"blocked","price":"1"})
        self.assertEqual(response.status_code,302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM price_products").fetchone()[0],1)
    def test_backups_include_prices_and_reference_photos_rebuild_features(self):
        self.add()
        with self.app.app_context():
            data=export_data()
            self.assertEqual(data["tables"]["price_products"][0]["price"],2995)
            old_name=data["tables"]["price_product_photos"][0]["photo"]
            self.assertIn(old_name,data["photos"])
            data["tables"]["price_product_photos"][0]["feature"]='{"v":99}'
            restore_data(data)
            restored=get_db().execute("SELECT * FROM price_product_photos").fetchone()
            self.assertNotEqual(restored["photo"],old_name)
            self.assertEqual(json.loads(restored["feature"])["v"],1)
            self.assertEqual(get_db().execute("SELECT price FROM price_products").fetchone()[0],2995)
    def test_old_backup_without_catalogue_still_restores(self):
        with self.app.app_context():
            data=export_data()
            data["tables"].pop("price_products")
            data["tables"].pop("price_product_photos")
            restore_data(data)
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM price_products").fetchone()[0],0)
    def test_invalid_backup_catalogue_keeps_current_data_and_removes_new_images(self):
        self.add()
        with self.app.app_context():
            original=export_data()
            for change in ("price","missing","link"):
                data=copy.deepcopy(original)
                if change=="price":
                    data["tables"]["price_products"][0]["price"]=-1
                elif change=="missing":
                    data["photos"]={}
                else:
                    data["tables"]["price_product_photos"][0]["product_id"]=999
                names=set(self.photo_folder.iterdir())
                with self.assertRaises(ValueError):
                    restore_data(data)
                self.assertEqual(set(self.photo_folder.iterdir()),names)
                self.assertEqual(get_db().execute("SELECT price FROM price_products").fetchone()[0],2995)

if __name__=="__main__":
    unittest.main()
