from tests.photo_fixtures import device_photo
import copy
import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from montek import create_app
from montek.backup import export_data,restore_data
from montek.db import get_db
from montek.price_scan import price_breakdown


class PriceTaxTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"tax-test",
            "DATABASE":str(Path(self.temp.name)/"test.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
        self.post("/prices/catalog",{"name":"Chargeur USB-C","category":"Chargeurs","sku":"30W","price":"29.95"})

    def tearDown(self):
        self.temp.cleanup()

    def post(self,url,data):
        data=dict(data)
        if url=="/repairs/new" and "photo" not in data:
            data["photo"]=device_photo()
        response=self.client.post(url,data={**data,"csrf_token":self.csrf})
        response.request.environ["wsgi.input"].close()
        return response

    def configure(self,tps="5",tvq="9.975",language="fr"):
        return self.post("/settings",{"shop":"Montek","hourly_rate":"75","tps":tps,
            "tvq":tvq,"language":"fr","ui_language":language})

    def test_quebec_taxes_are_separate_on_pre_tax_cents(self):
        result=price_breakdown(2995,{"tps":"5","tvq":"9.975"})
        self.assertEqual((result["subtotal"],result["tps"],result["tvq"],result["total"]),(2995,150,299,3444))
        self.assertEqual((result["tps_rate"],result["tvq_rate"]),("5","9.975"))

    def test_rounding_zero_and_maximum_rates(self):
        self.assertEqual(price_breakdown(10,{"tps":"5","tvq":"9.975"})["total"],12)
        self.assertEqual(price_breakdown(1,{"tps":"5","tvq":"9.975"})["total"],1)
        self.assertEqual(price_breakdown(2995,{"tps":"0","tvq":"0"})["total"],2995)
        self.assertEqual(price_breakdown(0,{"tps":"5","tvq":"9.975"})["total"],0)
        self.assertEqual(price_breakdown(100000000,{"tps":"100","tvq":"100"})["total"],300000000)

    def test_invalid_rates_and_stored_cents_are_rejected(self):
        for key in ("tps","tvq"):
            for bad in ("-0.1","100.001","NaN","Infinity","invalid"):
                with self.subTest(key=key,bad=bad),self.assertRaises(ValueError):
                    price_breakdown(2995,{"tps":"5","tvq":"9.975",key:bad})
        for price in (-1,100000001,True,"2995",Decimal("2995")):
            with self.subTest(price=price),self.assertRaises(ValueError):
                price_breakdown(price,{"tps":"5","tvq":"9.975"})

    def test_catalogue_and_selected_scan_show_pre_tax_taxes_and_main_total(self):
        for language,total,subtotal,tps,tvq in (("fr","34,44 $","29,95 $","1,50 $","2,99 $"),
                ("en","$34.44 CAD","$29.95 CAD","$1.50 CAD","$2.99 CAD")):
            self.configure(language=language)
            for url in ("/prices/catalog","/prices/scan"):
                with self.subTest(language=language,url=url):
                    page=self.client.get(url).get_data(as_text=True)
                    self.assertIn('lang="'+language+'"',page)
                    self.assertIn(total,page)
                    self.assertIn('class="price-product-amount"',page)
            page=self.post("/prices/scan",{"action":"select","product_id":"1"}).get_data(as_text=True)
            self.assertIn('class="price-result-value">'+total,page)
            for amount in (subtotal,tps,tvq):
                self.assertIn(amount,page)
            self.assertIn("TPS" if language=="fr" else "GST",page)
            self.assertIn("TVQ" if language=="fr" else "QST",page)
            self.assertIn("9.975 %",page)

    def test_catalogue_form_declares_pre_tax_price_and_current_live_preview_rates(self):
        self.configure(tps="7.5",tvq="0")
        page=self.client.get("/prices/catalog").get_data(as_text=True)
        self.assertIn("Prix de vente CAD · hors taxes",page)
        self.assertIn('data-tax-tps="7.5" data-tax-tvq="0"',page)
        self.assertIn("data-price-total",page)
        self.assertIn("price-taxes.js?v=0.9",page)
        self.assertIn("32,20 $",page)
        self.assertIn("2,25 $",page)

    def test_configured_rates_recalculate_display_without_mutating_catalogue_or_backup(self):
        self.configure(tps="3.25",tvq="8.125")
        result=price_breakdown(2995,{"tps":"3.25","tvq":"8.125"})
        self.assertEqual((result["tps"],result["tvq"],result["total"]),(97,243,3335))
        page=self.post("/prices/scan",{"action":"select","product_id":"1"}).get_data(as_text=True)
        self.assertIn('class="price-result-value">33,35 $',page)
        self.assertIn("3.25 %",page)
        self.assertIn("8.125 %",page)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT price FROM price_products WHERE id=1").fetchone()[0],2995)
            self.assertEqual(export_data()["tables"]["price_products"][0]["price"],2995)

    def test_matching_photo_result_also_shows_total_before_manual_confirmation(self):
        stream=io.BytesIO()
        image=Image.new("RGB",(120,90),"blue")
        # A uniform frame is correctly rejected as too poor for recognition.
        image.paste("white",(30,20,90,70))
        image.save(stream,"JPEG")
        image.close()
        with patch("montek.price_scan.closest_product",return_value=1):
            response=self.post("/prices/scan",{"action":"scan","photo":(io.BytesIO(stream.getvalue()),"photo.jpg")})
        self.assertEqual(response.status_code,200)
        page=response.get_data(as_text=True)
        self.assertIn("PHOTO PROCHE",page)
        self.assertIn('class="price-result-value">34,44 $',page)
        self.assertIn("29,95 $",page)
        self.assertIn("1,50 $",page)
        self.assertIn("2,99 $",page)

    def test_posted_price_or_taxes_cannot_replace_catalogue_values(self):
        response=self.post("/prices/scan",{"action":"select","product_id":"1","price":"0.01","tps":"0","tvq":"0","total":"0.01"})
        self.assertIn('class="price-result-value">34,44 $',response.get_data(as_text=True))
        self.assertEqual(self.post("/prices/catalog/1/edit",{"name":"Chargeur USB-C","price":"1.005"}).status_code,302)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT price FROM price_products WHERE id=1").fetchone()[0],101)
        page=self.post("/prices/scan",{"action":"select","product_id":"1"}).get_data(as_text=True)
        self.assertIn('class="price-result-value">1,16 $',page)

    def test_backup_tax_limits_reject_invalid_rates_without_changing_existing_data(self):
        self.post("/repairs/new",{"client":"Client de test","contact":"test@example.com",
            "model":"Portable","problem":"Test","location":"A1","due":"2030-01-01"})
        with self.app.app_context():
            original=export_data()
            for key in ("tps","tvq","tax_tps","tax_tvq"):
                for invalid in ("100.001","1000000"):
                    with self.subTest(key=key,value=invalid):
                        data=copy.deepcopy(original)
                        if key.startswith("tax_"):
                            data["tables"]["repairs"][0][key]=invalid
                        else:
                            next(row for row in data["tables"]["settings"] if row["key"]==key)["value"]=invalid
                        with self.assertRaises(ValueError):
                            restore_data(data)
                        self.assertEqual(export_data(),original)
            boundary=copy.deepcopy(original)
            for row in boundary["tables"]["settings"]:
                if row["key"] in ("tps","tvq"):
                    row["value"]="100"
            boundary["tables"]["repairs"][0].update(tax_tps="100",tax_tvq="100")
            restore_data(boundary)
            self.assertEqual(get_db().execute("SELECT price FROM price_products WHERE id=1").fetchone()[0],2995)
            self.assertEqual(get_db().execute("SELECT value FROM settings WHERE key='tps'").fetchone()[0],"100")


if __name__=="__main__":
    unittest.main()
