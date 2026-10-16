import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from flask import template_rendered
from montek import create_app
from montek.db import get_db
import montek.calendar as calendar_module


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"calendar-test",
            "DATABASE":str(Path(self.temp.name)/"calendar.sqlite"),
            "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf=session["csrf_token"]
        with self.app.app_context():
            rows=[("Laptop","2032-02-29","À diagnostiquer",None),
                  ("Tablet","2032-02-29","Prêt",10000),
                  ("Phone returned","2032-02-29","Remis",10000),
                  ("Next month","2032-03-01","En réparation",None),
                  ("Previous month","2032-01-31","En attente de pièces",None)]
            get_db().executemany("""INSERT INTO repairs(client,model,problem,due,status,created_at,final_price)
                VALUES('Alex',?,'Tests',?,?, '2032-01-01T12:00:00-05:00',?)""",rows)
            get_db().commit()

    def tearDown(self):
        self.temp.cleanup()

    def page(self,url):
        contexts=[]
        def capture(sender,template,context,**extra):
            contexts.append(context)
        template_rendered.connect(capture,self.app)
        try:
            response=self.client.get(url)
        finally:
            template_rendered.disconnect(capture,self.app)
        return response,contexts[-1] if contexts else None

    def test_leap_month_monday_grid_and_due_counts(self):
        response,context=self.page("/calendar?month=2032-02")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["Cache-Control"],"private, no-store")
        weeks=context["weeks"]
        self.assertTrue(all(len(week)==7 for week in weeks))
        self.assertEqual(date.fromisoformat(weeks[0][0]["date"]).weekday(),0)
        self.assertEqual(date.fromisoformat(weeks[-1][-1]["date"]).weekday(),6)
        days=[day for week in weeks for day in week]
        current=[day for day in days if day["current_month"]]
        self.assertEqual([day["day"] for day in current],list(range(1,30)))
        self.assertEqual(len({day["date"] for day in days}),len(days))
        self.assertEqual(next(day for day in current if day["date"]=="2032-02-29")["count"],2)
        self.assertEqual(context["month_total"],2)
        self.assertTrue(all(day["count"]==0 for day in days if not day["current_month"]))
        html=response.get_data(as_text=True)
        self.assertIn('href="/repairs?due=2032-02-29"',html)
        self.assertRegex(html,r'<time datetime="2032-02-29">29</time>\s*<span class="calendar-day-count">2</span>')

    def test_day_filter_returns_same_active_devices_as_calendar_count(self):
        _,calendar=self.page("/calendar?month=2032-02&fragment=1")
        days=[day for week in calendar["weeks"] for day in week if day["current_month"]]
        for value in ("2032-02-28","2032-02-29"):
            response,filtered=self.page("/repairs?due="+value)
            self.assertEqual(response.status_code,200)
            count=next(day["count"] for day in days if day["date"]==value)
            self.assertEqual(len(filtered["active_repairs"]),count)
            self.assertEqual(filtered["handed_over_repairs"],[])
            self.assertTrue(all(row["due"]==value and row["status"]!="Remis" for row in filtered["active_repairs"]))

    def test_invalid_months_are_rejected(self):
        for value in ("", "2032-2", "2032-00", "2032-13", "1899-12", "2201-01", "2032-02-01", "bad"):
            with self.subTest(month=value):
                self.assertEqual(self.client.get("/calendar",query_string={"month":value}).status_code,400)

    def test_month_navigation_respects_year_boundaries(self):
        _,january=self.page("/calendar?month=2032-01&fragment=1")
        self.assertEqual((january["previous_month"],january["next_month"]),("2031-12","2032-02"))
        _,december=self.page("/calendar?month=2032-12&fragment=1")
        self.assertEqual((december["previous_month"],december["next_month"]),("2032-11","2033-01"))
        _,minimum=self.page("/calendar?month=1900-01&fragment=1")
        _,maximum=self.page("/calendar?month=2200-12&fragment=1")
        self.assertIsNone(minimum["previous_month"])
        self.assertIsNone(maximum["next_month"])

    def test_default_month_and_today_marker(self):
        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2032,2,29)
        with patch.object(calendar_module,"date",FixedDate):
            response,context=self.page("/calendar?fragment=1")
        self.assertEqual(context["calendar_month"],"2032-02")
        self.assertEqual([day["date"] for week in context["weeks"] for day in week if day["today"]],["2032-02-29"])
        self.assertIn("aria-current=date",response.get_data(as_text=True))

    def test_french_and_english_month_and_weekday_labels(self):
        response,_=self.page("/calendar?month=2032-02&fragment=1")
        html=response.get_data(as_text=True)
        self.assertIn("Février 2032",html)
        for short in ("Lun","Mar","Mer","Jeu","Ven","Sam","Dim"):
            self.assertIn("<span>"+short+"</span>",html)
        with self.app.app_context():
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        response,_=self.page("/calendar?month=2032-02&fragment=1")
        html=response.get_data(as_text=True)
        self.assertIn("February 2032",html)
        self.assertNotIn("Février",html)
        for short in ("Mon","Tue","Wed","Thu","Fri","Sat","Sun"):
            self.assertIn("<span>"+short+"</span>",html)

    def test_staff_header_calendar_and_accessible_customer_shortcut(self):
        response,_=self.page("/")
        html=response.get_data(as_text=True)
        self.assertIn('class="icon-button calendar-shortcut" href="/calendar"',html)
        self.assertIn('id="calendar-dialog"',html)
        self.assertEqual(html.count('class="header-client"'),1)
        self.assertRegex(html,r'<a class="header-client" href="/intakes"[^>]*aria-label="Fiche client"[^>]*>'
            r'<svg class="icon" aria-hidden="true"><use href="#i-users"></use></svg><span>Fiche client</span></a>')
        self.assertIn('src="/static/js/calendar.js"',html)

    def test_customer_mode_cannot_access_calendar_or_fragment(self):
        self.client.get("/intakes")
        response=self.client.post("/intake/start",data={"kind":"intake","csrf_token":self.csrf})
        response.request.environ["wsgi.input"].close()
        self.assertEqual(response.status_code,302)
        for url in ("/calendar?month=2032-02","/calendar?month=2032-02&fragment=1"):
            response=self.client.get(url)
            self.assertEqual(response.status_code,302)
            self.assertTrue(response.location.endswith("/intake"))
            self.assertNotIn("calendar-days",response.get_data(as_text=True))


if __name__=="__main__":
    unittest.main()
