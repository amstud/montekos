import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from flask import template_rendered
from montek import create_app
from montek.db import get_db
from montek.operations import _local_day,_series,report_data,report_period


class ReportPeriodTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"AUTH_REQUIRED":False,"SECRET_KEY":"reports-test",
                             "DATABASE":str(Path(self.temp.name)/"test.sqlite"),
                             "UPLOAD_FOLDER":str(Path(self.temp.name)/"photos")})
        self.client=self.app.test_client()
        self.clock=patch("montek.operations.report_today",return_value=date(2026,10,11))
        self.clock.start()
        with self.app.app_context():
            self.add("Previous intake","2026-09-01T12:00:00-04:00","Remis","2026-10-01T04:00:00+00:00",10000)
            self.add("UTC before midnight","2026-10-01T03:59:59+00:00","Remis","2026-10-02T04:00:00+00:00",2500)
            self.add("=unsafe","2026-10-01T04:00:00+00:00")
            self.add("Zero price","2026-10-01T23:59:59","Remis","2026-10-01T23:59:59",0)
            self.add("Next day","2026-10-02T00:00:00-04:00")
            self.add("Legacy return","2026-08-01T12:00:00","Remis","",9999)
            self.add("Reopened","2026-08-01T12:00:00","En réparation","2026-10-01T12:00:00-04:00",8000)
            self.add("Future import","2026-10-20T12:00:00-04:00","Remis","2026-10-21T12:00:00-04:00",50000)
            get_db().commit()

    def tearDown(self):
        self.clock.stop()
        self.temp.cleanup()

    def add(self,name,intake,status="À diagnostiquer",handed="",price=None):
        return get_db().execute("""INSERT INTO repairs(client,model,problem,due,created_at,intake_at,
            status,handed_over_at,final_price) VALUES(?,?,?,'2026-10-11',?,?,?,?,?)""",
            (name,"Test device","Test","2026-01-01T12:00:00-05:00",intake,status,handed,price)).lastrowid

    def page(self,url):
        contexts=[]
        def capture(sender,template,context,**extra):
            contexts.append(context)
        template_rendered.connect(capture,self.app)
        try:
            response=self.client.get(url)
        finally:
            template_rendered.disconnect(capture,self.app)
        self.assertEqual(response.status_code,200,url)
        return response,contexts[-1]

    def test_day_uses_intake_and_handover_dates_in_toronto(self):
        response,context=self.page("/reports?period=day&date=2026-10-01")
        report=context["report"]
        self.assertEqual(report["arrivals"],2)
        self.assertEqual(report["returned"],2)
        self.assertEqual(report["returned_amount"],10000)
        self.assertEqual(report["average"],5000)
        self.assertEqual([r["id"] for r in report["repairs"]],[4,3,1])
        self.assertEqual(report["days"][date(2026,9,30)]["arrivals"],1)
        self.assertIn("Montant appareils remis",response.get_data(as_text=True))
        self.assertNotIn("Devis avec accord enregistré",response.get_data(as_text=True))

    def test_handover_never_falls_back_to_created_date(self):
        _,context=self.page("/reports?period=month&date=2026-08-01")
        self.assertEqual(context["report"]["returned"],0)
        self.assertEqual(context["report"]["unknown_returns"],1)
        self.assertEqual(context["report"]["returned_amount"],0)

    def test_missing_final_prices_do_not_skew_average(self):
        with self.app.app_context():
            self.add("Unpriced legacy","2026-09-01","Remis","2026-10-01T12:00:00-04:00")
            get_db().commit()
        _,context=self.page("/reports?period=day&date=2026-10-01")
        self.assertEqual(context["report"]["returned"],3)
        self.assertEqual(context["report"]["priced"],2)
        self.assertEqual(context["report"]["missing_prices"],1)
        self.assertEqual(context["report"]["average"],5000)

    def test_default_month_future_imports_are_not_counted(self):
        _,context=self.page("/reports")
        self.assertEqual(context["period"]["key"],"month")
        self.assertEqual(context["period"]["start"],date(2026,10,1))
        self.assertEqual(context["report"]["arrivals"],3)
        self.assertEqual(context["report"]["returned"],3)
        self.assertEqual(context["report"]["returned_amount"],12500)
        self.assertIsNone(context["next_period"])

    def test_week_cross_month_and_leap_year_boundaries(self):
        with self.app.test_request_context():
            week=report_period({"period":"week","date":"2026-10-01"})
            self.assertEqual((week["start"],week["end"]),(date(2026,9,28),date(2026,10,4)))
            month=report_period({"period":"month","date":"2024-02-29"})
            self.assertEqual((month["start"],month["end"]),(date(2024,2,1),date(2024,2,29)))
            self.assertEqual(report_period({"period":"year","date":"2024-02-29"})["end"],date(2024,12,31))

    def test_offset_dst_and_legacy_naive_dates(self):
        with self.app.app_context():
            self.assertEqual(_local_day("2026-03-08T04:59:59+00:00"),date(2026,3,7))
            self.assertEqual(_local_day("2026-03-08T05:00:00+00:00"),date(2026,3,8))
            self.assertEqual(_local_day("2026-03-08T12:00:00Z"),date(2026,3,8))
            self.assertEqual(_local_day("2026-03-08T00:00:00"),date(2026,3,8))
            self.assertIsNone(_local_day("broken"))

    def test_custom_period_is_inclusive_and_export_matches(self):
        query="period=custom&start=2026-10-01&end=2026-10-01"
        _,context=self.page("/reports?"+query)
        response=self.client.get(context["export_url"])
        rows=list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
        self.assertEqual({int(row[0]) for row in rows[1:]},{1,3,4})
        indexed={int(row[0]):row for row in rows[1:]}
        self.assertEqual(indexed[1][7:11],["2026-09-01","2026-10-01","Non","Oui"])
        self.assertEqual(indexed[3][1],"'=unsafe")
        self.assertEqual(indexed[4][-1],"0")
        self.assertIn("2026-10-01_2026-10-01.csv",response.headers["Content-Disposition"])

    def test_calendar_dates_link_to_daily_reports_and_month_maintains_range(self):
        response,context=self.page("/reports?period=month&date=2026-10-01&calendar=2026-09&calendar_open=1")
        calendar=context["report_calendar"]
        self.assertTrue(calendar["open"])
        self.assertEqual(len(calendar["cells"]),42)
        cell=next(c for c in calendar["cells"] if c["date"]=="2026-09-30")
        self.assertEqual(cell["count"],1)
        self.assertIn("period=day",cell["url"])
        self.assertIn("date=2026-09-30",cell["url"])
        self.assertIn("calendar=2026-08",calendar["previous"])
        self.assertIn("period=month",calendar["previous"])
        self.assertIn('data-report-picker open',response.get_data(as_text=True))
        _,current=self.page("/reports?period=day&date=2026-10-11")
        future=next(c for c in current["report_calendar"]["cells"] if c["date"]=="2026-10-12")
        self.assertIsNone(future["url"])

    def test_invalid_or_future_ranges_and_calendar_are_rejected(self):
        queries=["period=nope","period=day&date=2026-02-30","date=2026-1-01",
                 "date=2026-10-12","date=1899-12-31","period=custom",
                 "period=custom&start=2026-10-02&end=2026-10-01",
                 "period=custom&start=2026-10-01&end=2026-10-12",
                 "calendar=broken","calendar=2026-13","calendar=2026-11"]
        for query in queries:
            self.assertEqual(self.client.get("/reports?"+query).status_code,400,query)
        self.assertEqual(self.client.get("/reports/export?period=custom&start=wrong&end=2026-10-01").status_code,400)

    def test_chart_totals_and_monthly_year_grouping(self):
        _,context=self.page("/reports?period=year&date=2026-01-01")
        self.assertEqual(context["grouping"],"month")
        self.assertEqual(len(context["series"]),10)
        self.assertEqual(sum(s["returned"] for s in context["series"]),context["report"]["returned"])
        self.assertEqual(sum(s["amount"] for s in context["series"]),context["report"]["returned_amount"])
        for point in context["series"]:
            self.assertGreaterEqual(point["arrival_height"],0)
            self.assertLessEqual(point["arrival_height"],100)
        with self.app.test_request_context():
            period=report_period({"period":"custom","start":"1900-01-01","end":"2026-10-11"})
            rows,grouping=_series(period,{})
            self.assertEqual(grouping,"year")
            self.assertEqual(len(rows),127)

    def test_all_history_and_legacy_summary_api(self):
        _,context=self.page("/reports?period=all")
        self.assertEqual(len(context["report"]["repairs"]),8)
        self.assertEqual(context["report"]["returned"],3)
        with self.app.app_context():
            old=report_data()
            self.assertEqual(old["completed"],5)
            self.assertEqual(old["active"],3)
            self.assertIn("quotes",old)

    def test_intake_falls_back_only_when_missing_and_english_is_available(self):
        with self.app.app_context():
            get_db().execute("UPDATE repairs SET intake_at='',created_at='2026-10-01T20:00:00-04:00' WHERE id=5")
            get_db().execute("UPDATE settings SET value='en' WHERE key='ui_language'")
            get_db().commit()
        response,context=self.page("/reports?period=day&date=2026-10-01")
        self.assertEqual(context["report"]["arrivals"],3)
        self.assertIn("Handed-over device amount",response.get_data(as_text=True))
        self.assertIn("Custom dates",response.get_data(as_text=True))


if __name__=="__main__":
    unittest.main()
