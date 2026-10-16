import csv
import io
import json
import calendar
import re
from collections import defaultdict
from datetime import date,datetime,timedelta
from decimal import Decimal,ROUND_HALF_UP
from zoneinfo import ZoneInfo
from flask import Blueprint,abort,current_app,flash,redirect,render_template,request,send_file,url_for
from .backup import export_data,restore_data
from .db import get_db,settings
from .forms import text
from .services import amount,quote
from .i18n import ENGLISH,interface_language,translate
from .report_i18n import ENGLISH as REPORT_ENGLISH
ENGLISH.update(REPORT_ENGLISH)
bp=Blueprint("operations",__name__)

def report_today():
    return datetime.now(ZoneInfo(current_app.config.get("WORKSHOP_TIMEZONE","America/Toronto"))).date()

def _local_day(value):
    """Legacy naive timestamps were recorded in the workshop's local time."""
    if not value:
        return None
    try:
        stamp=datetime.fromisoformat(value)
        if stamp.tzinfo:
            stamp=stamp.astimezone(ZoneInfo(current_app.config.get("WORKSHOP_TIMEZONE","America/Toronto")))
        return stamp.date()
    except (TypeError,ValueError):
        return None

def _date_argument(value,today):
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
        abort(400,translate("Choisissez une date valide."))
    try:
        result=date.fromisoformat(value)
    except ValueError:
        abort(400,translate("Choisissez une date valide."))
    if result.year<1900 or result>today:
        abort(400,translate("Choisissez une date entre 1900 et aujourd’hui."))
    return result

def report_period(arguments=None,today=None):
    arguments=arguments if arguments is not None else request.args
    today=today or report_today()
    key=arguments.get("period","month")
    if key not in ("day","week","month","year","custom","all"):
        abort(400,translate("Période de rapport invalide."))
    anchor=_date_argument(arguments["date"],today) if arguments.get("date") else today
    if key=="day":
        start=end=anchor
    elif key=="week":
        start=anchor-timedelta(days=anchor.weekday())
        end=start+timedelta(days=6)
    elif key=="month":
        start=anchor.replace(day=1)
        end=anchor.replace(day=calendar.monthrange(anchor.year,anchor.month)[1])
    elif key=="year":
        start=date(anchor.year,1,1)
        end=date(anchor.year,12,31)
    elif key=="custom":
        start=_date_argument(arguments.get("start"),today)
        end=_date_argument(arguments.get("end"),today)
        if end<start:
            abort(400,translate("La fin de la période doit suivre son début."))
        anchor=start
    else:
        start=end=None
    params={"period":key}
    if key=="custom":
        params.update(start=start.isoformat(),end=end.isoformat())
    elif key!="all":
        params["date"]=anchor.isoformat()
    return {"key":key,"start":start,"end":end,"anchor":anchor,"params":params,"today":today}

def _contains(day,period):
    return day is not None and (period["start"] is None or period["start"]<=day<=period["end"])

def _format_day(day):
    return day.strftime("%b %d, %Y") if interface_language()=="en" else day.strftime("%d/%m/%Y")

def _month_label(day):
    months=("January","February","March","April","May","June","July","August","September","October","November","December") if interface_language()=="en" else ("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
    return f"{months[day.month-1]} {day.year}"

def _period_label(period):
    key=period["key"]
    if key=="all":
        return translate("Tout l’historique")
    if key=="month":
        return _month_label(period["start"])
    if key=="year":
        return str(period["start"].year)
    if period["start"]==period["end"]:
        return _format_day(period["start"])
    return f"{_format_day(period['start'])} — {_format_day(period['end'])}"

def _shift_month(day,delta):
    number=day.year*12+day.month-1+delta
    year,month=divmod(number,12)
    return date(year,month+1,1) if 1900<=year<=2100 else None

def _period_navigation(period):
    key=period["key"]
    start=period["start"]
    if key in ("custom","all"):
        return None,None
    if key in ("day","week"):
        step=timedelta(days=1 if key=="day" else 7)
        previous=start-step
        following=start+step
    elif key=="month":
        previous=_shift_month(start,-1)
        following=_shift_month(start,1)
    else:
        previous=date(start.year-1,1,1) if start.year>1900 else None
        following=date(start.year+1,1,1) if start.year<2100 else None
    previous=url_for("operations.reports",period=key,date=previous.isoformat()) if previous and previous.year>=1900 else None
    following=url_for("operations.reports",period=key,date=following.isoformat()) if following and following<=period["today"] else None
    return previous,following

def report_data(period=None):
    """Keep the historical all-record summary for callers without a period."""
    repairs=get_db().execute("SELECT * FROM repairs ORDER BY id DESC").fetchall()
    if period is None:
        return {"repairs":repairs,"active":sum(r["status"] not in ("Remis","Annulé") for r in repairs),
            "late":sum(r["due"]<date.today().isoformat() and r["status"] not in ("Prêt","Remis","Annulé") for r in repairs),
            "completed":sum(r["status"]=="Remis" for r in repairs),
            "tasks":get_db().execute("SELECT count(*) FROM tasks WHERE done=0").fetchone()[0],
            "low":get_db().execute("SELECT count(*) FROM stock WHERE qty<=minimum").fetchone()[0],
            "quotes":sum(quote(r)["total"] for r in repairs),
            "approved":sum(quote(r)["total"] for r in repairs if r["approved"])}
    arrivals=[]
    returned=[]
    selected=[]
    days=defaultdict(lambda:{"arrivals":0,"returned":0,"amount":0})
    activity=[]
    unknown_returns=0
    for row in repairs:
        entered=_local_day(row["intake_at"] or row["created_at"])
        handed=_local_day(row["handed_over_at"]) if row["status"]=="Remis" else None
        in_range=_contains(entered,period) and entered<=period["today"]
        out_range=_contains(handed,period) and handed<=period["today"]
        if row["status"]=="Remis" and handed is None:
            unknown_returns+=1
        if entered and entered<=period["today"]:
            days[entered]["arrivals"]+=1
        if handed and handed<=period["today"]:
            days[handed]["returned"]+=1
            days[handed]["amount"]+=row["final_price"] or 0
        if in_range:
            arrivals.append(row)
        if out_range:
            returned.append(row)
        if in_range or out_range or period["key"]=="all":
            selected.append(row)
            activity.append({"repair":row,"entered":entered,"handed":handed,
                             "arrived":in_range,"returned":out_range})
    total=sum(row["final_price"] or 0 for row in returned)
    priced=sum(row["final_price"] is not None for row in returned)
    average=int((Decimal(total)/priced).quantize(Decimal("1"),rounding=ROUND_HALF_UP)) if priced else None
    return {"repairs":selected,"arrivals":len(arrivals),"returned":len(returned),
            "returned_amount":total,"average":average,"priced":priced,
            "missing_prices":len(returned)-priced,"unknown_returns":unknown_returns,
            "activity":activity,"days":dict(days)}

def _calendar_data(period,days):
    month_text=request.args.get("calendar",period["anchor"].strftime("%Y-%m"))
    if not re.fullmatch(r"\d{4}-\d{2}",month_text):
        abort(400,translate("Choisissez un mois valide."))
    try:
        month=date.fromisoformat(month_text+"-01")
    except ValueError:
        abort(400,translate("Choisissez un mois valide."))
    if month.year<1900 or month>period["today"].replace(day=1):
        abort(400,translate("Choisissez un mois entre 1900 et le mois actuel."))
    previous=_shift_month(month,-1)
    following=_shift_month(month,1)
    def month_url(day):
        return url_for("operations.reports",**period["params"],calendar=day.strftime("%Y-%m"),calendar_open="1") if day else None
    cells=[]
    first=month-timedelta(days=month.weekday())
    for offset in range(42):
        day=first+timedelta(days=offset)
        counts=days.get(day,{"arrivals":0,"returned":0})
        enabled=day.year>=1900 and day<=period["today"]
        cells.append({"day":day.day,"date":day.isoformat(),"outside":day.month!=month.month,
                      "today":day==period["today"],"selected":_contains(day,period) if period["key"]!="all" else False,
                      "url":url_for("operations.reports",period="day",date=day.isoformat()) if enabled else None,
                      "arrivals":counts["arrivals"],"returned":counts["returned"],
                      "count":counts["arrivals"]+counts["returned"],"label":_format_day(day)})
    return {"month":month.strftime("%Y-%m"),"label":_month_label(month),"cells":cells,
            "previous":month_url(previous),"next":month_url(following) if following and following<=period["today"] else None,
            "month_url":url_for("operations.reports",period="month",date=month.isoformat()),
            "open":request.args.get("calendar_open")=="1"}

def _series(period,days):
    available=[day for day in days if day<=period["today"] and _contains(day,period)]
    start=period["start"] or min(available,default=period["today"])
    end=min(period["end"] or period["today"],period["today"])
    span=(end-start).days+1
    grouping="day" if span<=62 else "month" if span<=1096 else "year"
    bins={}
    cursor=start
    while cursor<=end:
        anchor=cursor if grouping=="day" else cursor.replace(day=1) if grouping=="month" else date(cursor.year,1,1)
        label=_format_day(anchor) if grouping=="day" else _month_label(anchor) if grouping=="month" else str(anchor.year)
        bins[anchor]={"date":anchor.isoformat(),"label":label,"arrivals":0,"returned":0,"amount":0}
        cursor=cursor+timedelta(days=1) if grouping=="day" else _shift_month(anchor,1) if grouping=="month" else date(anchor.year+1,1,1)
    for day,values in days.items():
        if not _contains(day,period) or day>period["today"]:
            continue
        anchor=day if grouping=="day" else day.replace(day=1) if grouping=="month" else date(day.year,1,1)
        if anchor in bins:
            for key in ("arrivals","returned","amount"):
                bins[anchor][key]+=values[key]
    rows=list(bins.values())
    maximum=max((max(row["arrivals"],row["returned"]) for row in rows),default=0) or 1
    for row in rows:
        row["arrival_height"]=round(row["arrivals"]/maximum*100,2)
        row["return_height"]=round(row["returned"]/maximum*100,2)
        row["url"]=url_for("operations.reports",period=grouping,date=row["date"])
    return rows,grouping

@bp.get("/reports")
def reports():
    period=report_period()
    report=report_data(period)
    series,grouping=_series(period,report["days"])
    previous,following=_period_navigation(period)
    return render_template("reports.html",title="Rapports",report=report,period=period,
                           period_label=_period_label(period),report_calendar=_calendar_data(period,report["days"]),
                           series=series,grouping=grouping,previous_period=previous,next_period=following,
                           print_url=url_for("operations.report_print",date=period["anchor"].isoformat()),
                           print_day_label=_format_day(period["anchor"]),
                           today_url=url_for("operations.reports",period=period["key"] if period["key"] in ("day","week","month","year") else "day"),
                           export_url=url_for("operations.export",**period["params"]))

def _daily_sales(day):
    """Use saved invoice totals, without treating test transactions as sales.

    Invoice issue time is the only retail event recorded here. This is not a
    settlement report, and repair final prices are deliberately kept separate.
    """
    rows=get_db().execute("""SELECT id,created_at,payment_method,subtotal,discount,fee,
        taxable,tps,tvq,total,cash_payable,provider,square_environment
        FROM sales_invoices ORDER BY created_at,id""").fetchall()
    invoices=[]
    test_count=0
    for row in rows:
        if _local_day(row["created_at"])!=day:
            continue
        if row["provider"]=="square" and row["square_environment"]=="sandbox":
            test_count+=1
        else:
            invoices.append(row)
    result={key:sum(row[key] for row in invoices) for key in
            ("subtotal","discount","fee","taxable","tps","tvq","total")}
    result.update(invoices=invoices,count=len(invoices),test_count=test_count,
                  card=sum(row["total"] for row in invoices if row["payment_method"]=="card"),
                  cash=sum(row["cash_payable"] if row["cash_payable"] is not None else row["total"]
                           for row in invoices if row["payment_method"]=="cash"),
                  cash_rounding=sum(row["cash_payable"]-row["total"] for row in invoices
                                    if row["payment_method"]=="cash" and row["cash_payable"] is not None))
    return result

@bp.get("/reports/print")
def report_print():
    today=report_today()
    day=_date_argument(request.args.get("date",today.isoformat()),today)
    paper=request.args.get("paper","80")
    if paper not in ("56","58","80"):
        abort(400,translate("Choisissez un format de papier valide."))
    period=report_period({"period":"day","date":day.isoformat()},today)
    return render_template("report_receipt.html",title="Rapport quotidien",
                           report=report_data(period),sales=_daily_sales(day),paper=paper,
                           day=day,day_label=_format_day(day),
                           back_url=url_for("operations.reports",period="day",date=day.isoformat()))

@bp.get("/reports/export")
def export():
    period=report_period()
    report=report_data(period)
    stream=io.StringIO()
    writer=csv.writer(stream)
    writer.writerow(("Dossier","Client","Appareil","Statut","Échéance","Devis estimé CAD","Accord",
                     "Entrée (Toronto)","Remise (Toronto)","Entrée dans la période","Remise dans la période","Prix final CAD TTC"))
    def safe(value):
        value=str(value)
        return "'"+value if value[:1] in ("=","+","-","@","\t","\r") else value
    for item in report["activity"]:
        row=item["repair"]
        writer.writerow((row["id"],safe(row["client"]),safe(row["model"]),safe(row["status"]),row["due"],
                         str(Decimal(quote(row)["total"])/100),"Oui" if row["approved"] else "Non",
                         item["entered"].isoformat() if item["entered"] else "",
                         item["handed"].isoformat() if item["handed"] else "",
                         "Oui" if item["arrived"] else "Non","Oui" if item["returned"] else "Non",
                         str(Decimal(row["final_price"])/100) if row["final_price"] is not None else ""))
    suffix="historique" if period["key"]=="all" else f"{period['start'].isoformat()}_{period['end'].isoformat()}"
    return send_file(io.BytesIO(stream.getvalue().encode("utf-8-sig")),mimetype="text/csv",
                     as_attachment=True,download_name=f"montek-rapport-{suffix}.csv")

@bp.route("/settings",methods=["GET","POST"])
def preferences():
    if request.method=="POST":
        values={"shop":text("shop",True,300),
                "hourly_rate":str(amount(text("hourly_rate",True))),
                "tps":str(amount(text("tps",True),Decimal("100"))),
                "tvq":str(amount(text("tvq",True),Decimal("100"))),
                "language":text("language"),
                "ui_language":text("ui_language") or settings().get("ui_language","fr")}
        if values["language"] not in ("fr","en") or values["ui_language"] not in ("fr","en"):
            raise ValueError("Langue invalide.")
        with get_db():
            for key,value in values.items():
                get_db().execute("UPDATE settings SET value=? WHERE key=?",(value,key))
        flash("Paramètres enregistrés. Les taxes des dossiers existants sont conservées.","success")
        return redirect(url_for("operations.preferences"))
    return render_template("settings.html",title="Réglages et sauvegarde")

@bp.get("/backup")
def backup():
    data=json.dumps(export_data(),ensure_ascii=False).encode("utf-8")
    return send_file(io.BytesIO(data),mimetype="application/json",as_attachment=True,
                     download_name=f"montek-sauvegarde-{date.today().isoformat()}.json")

@bp.post("/restore")
def restore():
    if text("confirm")!="RESTAURER":
        raise ValueError("Tapez RESTAURER pour confirmer le remplacement des données.")
    upload=request.files.get("backup")
    if not upload:
        raise ValueError("Choisissez une sauvegarde JSON.")
    try:
        payload=json.load(upload)
    except (ValueError,UnicodeError):
        raise ValueError("Le fichier n’est pas un JSON valide.") from None
    restore_data(payload)
    flash("Sauvegarde restaurée.","success")
    return redirect(url_for("core.dashboard"))
