"""Operator invoices for Montek OS subscriptions; no card charges or inferred revenue."""
import calendar
import csv
import io
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, flash, make_response, redirect, render_template, request, url_for

from .auth import current_user
from .db import get_db

bp = Blueprint("owner_billing", __name__, url_prefix="/owner-billing")
MINIMUM = 6900
MAX_CENTS = 100_000_000_000
PAYMENT_HOSTS = frozenset({"square.link", "squareup.com", "checkout.square.site",
                           "buy.stripe.com", "checkout.stripe.com", "invoice.stripe.com"})


def init_owner_billing_schema(connection):
    connection.executescript(Path(__file__).with_name("owner_billing_schema.sql").read_text(encoding="utf-8"))
    connection.commit()


def has_private_billing_data():
    """Retain operator access controls even after the feature switch is disabled."""
    if not get_db().execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_billing_settings'").fetchone():
        return False
    return bool(get_db().execute("""SELECT
        EXISTS(SELECT 1 FROM owner_billing_merchants) OR
        EXISTS(SELECT 1 FROM owner_billing_invoices) OR
        EXISTS(SELECT 1 FROM owner_billing_settings WHERE
            name<>'' OR email<>'' OR address<>'' OR tps_registration<>'' OR tvq_registration<>'')
        """).fetchone()[0])


def billing_today():
    return datetime.now(ZoneInfo(current_app.config["WORKSHOP_TIMEZONE"])).date()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def subscription_amount(receipts_cents):
    """Return one percent rounded to cents, with a $69 floor (not an added fee)."""
    if type(receipts_cents) is not int or not 0 <= receipts_cents <= MAX_CENTS:
        raise ValueError("Le montant des encaissements est invalide.")
    commission = (Decimal(receipts_cents) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return max(MINIMUM, int(commission))


def parse_amount(value, allow_negative=False):
    value = str(value).strip()
    pattern = r"-?[0-9]{1,10}(?:[.,][0-9]{1,2})?" if allow_negative else r"[0-9]{1,10}(?:[.,][0-9]{1,2})?"
    if not re.fullmatch(pattern, value):
        raise ValueError("Saisissez un montant valide, avec au maximum deux décimales.")
    cents = int(Decimal(value.replace(",", ".")) * 100)
    if abs(cents) > MAX_CENTS:
        raise ValueError("Le montant des encaissements est trop élevé.")
    return cents


def _text(value, label, limit=160, required=True, multiline=False):
    value = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if (required and not value) or len(value) > limit:
        raise ValueError(f"{label} : renseignez une valeur de {limit} caractères maximum.")
    if any(ord(c) < 32 and not (multiline and c == "\n") or ord(c) == 127 for c in value):
        raise ValueError(f"{label} contient un caractère non autorisé.")
    return value


def _email(value):
    value = _text(value, "Courriel", 254)
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise ValueError("Renseignez un courriel valide.")
    return value


def _rate(value):
    value = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,3})?", value):
        raise ValueError("Les taux de taxe doivent être compris entre 0 et 20 %, avec trois décimales maximum.")
    rate = Decimal(value)
    if rate > 20:
        raise ValueError("Les taux de taxe doivent être compris entre 0 et 20 %.")
    return format(rate.normalize(), "f")


def _identifier(value):
    try:
        value = int(str(value))
    except (ValueError, TypeError):
        abort(404)
    if not 1 <= value <= 2**63 - 1:
        abort(404)
    return value


def _date(value, label):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(f"{label} : date invalide.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{label} : date invalide.") from None


def _period(value):
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", value) or int(value[:4]) < 2000:
        raise ValueError("Choisissez un mois de facturation valide.")
    if value >= billing_today().strftime("%Y-%m"):
        raise ValueError("Les encaissements doivent concerner un mois terminé.")
    return value


@contextmanager
def _transaction():
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _event(connection, invoice_id, event, detail):
    connection.execute("INSERT INTO owner_billing_events(invoice_id,event,created_at,actor,detail) VALUES(?,?,?,?,?)",
                       (invoice_id, event, _now(), current_user()["username"], detail))


def _invoice(invoice_id):
    row = get_db().execute("SELECT * FROM owner_billing_invoices WHERE id=?", (_identifier(invoice_id),)).fetchone()
    if row is None:
        abort(404)
    return row


def _issued(row):
    if row["status"] != "issued":
        raise ValueError("Cette facture est déjà réglée ou annulée ; son état ne permet pas cette action.")


@bp.before_request
def require_owner():
    if not current_app.config.get("OWNER_BILLING_ENABLED", False):
        abort(404)
    user = current_user()
    # Operator data never inherits the legacy open-workshop AUTH_REQUIRED=False mode.
    if user is None or user["role"] != "admin":
        abort(403, "La facturation Montek OS est réservée à l’administration de l’éditeur.")


@bp.after_request
def private_headers(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.get("")
def index():
    connection = get_db()
    merchants = connection.execute("SELECT * FROM owner_billing_merchants ORDER BY active DESC,name COLLATE NOCASE,id").fetchall()
    invoices = connection.execute("""SELECT * FROM owner_billing_invoices ORDER BY period DESC,id DESC""").fetchall()
    # Invoice lists use the issued name, even when the merchant is renamed later.
    invoices = [{**dict(row), "merchant_name": json.loads(row["merchant_json"])["name"]} for row in invoices]
    counts = {"open_total": sum(i["total"] for i in invoices if i["status"] == "issued"),
              "paid_total": sum(i["total"] for i in invoices if i["status"] == "paid"),
              "open_count": sum(i["status"] == "issued" for i in invoices)}
    last_month = billing_today().replace(day=1) - timedelta(days=1)
    return render_template("owner_billing.html", title="Facturation Montek OS", merchants=merchants,
                           invoices=invoices, counts=counts, current_period=last_month.strftime("%Y-%m"), today=billing_today().isoformat(),
                           issuer=dict(connection.execute("SELECT * FROM owner_billing_settings WHERE id=1").fetchone()))


@bp.post("/settings")
def settings_save():
    form = request.form
    values = {"name": _text(form.get("name", ""), "Nom de l’éditeur"),
              "email": _email(form.get("email", "")),
              "address": _text(form.get("address", ""), "Adresse", 1000, multiline=True),
              "tps_registration": _text(form.get("tps_registration", ""), "Numéro TPS", 64, required=False),
              "tvq_registration": _text(form.get("tvq_registration", ""), "Numéro TVQ", 64, required=False),
              "tps_rate": _rate(form.get("tps_rate", "0")), "tvq_rate": _rate(form.get("tvq_rate", "0"))}
    for tax in ("tps", "tvq"):
        if Decimal(values[tax + "_rate"]) and not values[tax + "_registration"]:
            raise ValueError("Ajoutez le numéro d’inscription correspondant avant de facturer cette taxe.")
    with _transaction() as connection:
        connection.execute("""UPDATE owner_billing_settings SET name=:name,email=:email,address=:address,
            tps_registration=:tps_registration,tvq_registration=:tvq_registration,
            tps_rate=:tps_rate,tvq_rate=:tvq_rate WHERE id=1""", values)
    flash("Coordonnées de facturation enregistrées. Les factures émises restent inchangées.", "success")
    return redirect(url_for("owner_billing.index"))


@bp.post("/merchants")
def merchant_save():
    form = request.form
    name = _text(form.get("name", ""), "Nom de la boutique")
    email = _email(form.get("email", ""))
    address = _text(form.get("address", ""), "Adresse", 1000, multiline=True)
    merchant_id = _identifier(form["merchant_id"]) if form.get("merchant_id") else None
    with _transaction() as connection:
        old = connection.execute("SELECT * FROM owner_billing_merchants WHERE id=?", (merchant_id,)).fetchone() if merchant_id else None
        if merchant_id and old is None:
            abort(404)
        active = form.get("active", str(old["active"]) if old else "1")
        if active not in {"0", "1"}:
            raise ValueError("État de boutique invalide.")
        if old:
            connection.execute("UPDATE owner_billing_merchants SET name=?,email=?,address=?,active=?,updated_at=? WHERE id=?",
                               (name, email, address, int(active), _now(), merchant_id))
        else:
            connection.execute("INSERT INTO owner_billing_merchants(name,email,address,active,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                               (name, email, address, int(active), _now(), _now()))
    flash("Boutique enregistrée.", "success")
    return redirect(url_for("owner_billing.index"))


@bp.post("/invoices")
def invoice_create():
    form = request.form
    merchant_id = _identifier(form.get("merchant_id", ""))
    period = _period(form.get("period", ""))
    receipts = parse_amount(form.get("receipts", ""), allow_negative=True)
    evidence = _text(form.get("evidence", ""), "Référence du relevé vérifié", 1000, multiline=True)
    today = billing_today()
    year, month = map(int, period.split("-"))
    first_next_month = date(year, month, calendar.monthrange(year, month)[1]) + timedelta(days=1)
    default_due = max(first_next_month.replace(day=15), today + timedelta(days=15))
    due = _date(form["due_date"], "Échéance") if form.get("due_date") else default_due
    if due < today:
        raise ValueError("L’échéance ne peut pas précéder la date d’émission.")
    try:
        with _transaction() as connection:
            merchant = connection.execute("SELECT * FROM owner_billing_merchants WHERE id=?", (merchant_id,)).fetchone()
            if not merchant or not merchant["active"]:
                raise ValueError("Choisissez une boutique active.")
            issuer = dict(connection.execute("SELECT * FROM owner_billing_settings WHERE id=1").fetchone())
            if not all(issuer[key] for key in ("name", "email", "address")):
                raise ValueError("Renseignez d’abord les coordonnées de l’éditeur.")
            subtotal = subscription_amount(max(0, receipts))
            commission = int((Decimal(max(0, receipts)) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            taxes = [int((Decimal(subtotal) * Decimal(issuer[tax + "_rate"]) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                     for tax in ("tps", "tvq")]
            merchant_snapshot = {key: merchant[key] for key in ("name", "email", "address")}
            created = _now()
            issued_id = connection.execute("""INSERT INTO owner_billing_invoices(merchant_id,period,receipts,commission,
                subtotal,tps,tvq,total,evidence,issuer_json,merchant_json,created_at,due_date)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (merchant_id, period, receipts, commission, subtotal,
                *taxes, subtotal + sum(taxes), evidence, json.dumps(issuer, ensure_ascii=False),
                json.dumps(merchant_snapshot, ensure_ascii=False), created, due.isoformat())).lastrowid
            number = f"MTK-{year}-{issued_id:06d}"
            connection.execute("UPDATE owner_billing_invoices SET number=? WHERE id=?", (number, issued_id))
            _event(connection, issued_id, "issued", "Facture émise à partir du relevé fourni ; aucun débit effectué.")
    except sqlite3.IntegrityError as error:
        if "UNIQUE" not in str(error):
            raise
        raise ValueError("Une facture existe déjà pour cette boutique et ce mois. Consultez-la avant d’en émettre une autre.") from None
    flash("Facture émise. Aucun paiement n’a été débité ou envoyé automatiquement.", "success")
    return redirect(url_for("owner_billing.invoice", invoice_id=issued_id))


@bp.get("/invoices/<int:invoice_id>")
def invoice(invoice_id):
    row = dict(_invoice(invoice_id))
    row["issuer"] = json.loads(row["issuer_json"])
    row["merchant"] = json.loads(row["merchant_json"])
    row["issued_date"] = datetime.fromisoformat(row["created_at"]).astimezone(ZoneInfo(current_app.config["WORKSHOP_TIMEZONE"])).date().isoformat()
    events = get_db().execute("SELECT * FROM owner_billing_events WHERE invoice_id=? ORDER BY id", (invoice_id,)).fetchall()
    return render_template("owner_billing_invoice.html", title=row["number"], invoice=row, events=events,
                           print_mode=request.args.get("print") == "1", today=billing_today().isoformat())


def _payment_url(value):
    value = str(value).strip()
    if not value:
        return ""
    if len(value) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise ValueError("Lien de paiement invalide.")
    try:
        parsed = urlsplit(value)
        allowed = (parsed.scheme == "https" and parsed.hostname in PAYMENT_HOSTS and parsed.port in {None, 443}
                   and parsed.username is None and parsed.password is None and not parsed.fragment and parsed.path not in {"", "/"})
    except ValueError:
        allowed = False
    if not allowed:
        raise ValueError("Utilisez un lien HTTPS de paiement Square ou Stripe, sans identifiant ni mot de passe dans l’adresse.")
    return value


@bp.post("/invoices/<int:invoice_id>/payment-link")
def payment_link(invoice_id):
    payment_url = _payment_url(request.form.get("payment_url", ""))
    with _transaction() as connection:
        row = _invoice(invoice_id)
        _issued(row)
        connection.execute("UPDATE owner_billing_invoices SET payment_url=? WHERE id=?", (payment_url, invoice_id))
        _event(connection, invoice_id, "payment_link", "Lien de paiement mis à jour ; le montant et l’encaissement restent à vérifier chez le prestataire.")
    flash("Lien enregistré. Il ne confirme pas un paiement et ne débite aucune carte.", "success")
    return redirect(url_for("owner_billing.invoice", invoice_id=invoice_id))


@bp.post("/invoices/<int:invoice_id>/paid")
def mark_paid(invoice_id):
    form = request.form
    if form.get("confirm") != "CONFIRMER":
        raise ValueError("Confirmez la vérification de l’encaissement.")
    reference = _text(form.get("payment_reference", ""), "Référence d’encaissement", 200)
    paid_date = _date(form.get("paid_date", ""), "Date d’encaissement")
    with _transaction() as connection:
        row = _invoice(invoice_id)
        _issued(row)
        issued_date = datetime.fromisoformat(row["created_at"]).astimezone(ZoneInfo(current_app.config["WORKSHOP_TIMEZONE"])).date()
        if not issued_date <= paid_date <= billing_today():
            raise ValueError("La date d’encaissement doit être comprise entre l’émission et aujourd’hui.")
        connection.execute("UPDATE owner_billing_invoices SET status='paid',paid_at=?,payment_reference=? WHERE id=?",
                           (paid_date.isoformat(), reference, invoice_id))
        _event(connection, invoice_id, "paid", "Encaissement confirmé manuellement après vérification du prestataire ou du relevé bancaire.")
    flash("Encaissement confirmé manuellement et ajouté à l’historique.", "success")
    return redirect(url_for("owner_billing.invoice", invoice_id=invoice_id))


@bp.post("/invoices/<int:invoice_id>/cancel")
def cancel(invoice_id):
    if request.form.get("confirm") != "ANNULER":
        raise ValueError("Confirmez l’annulation de cette facture.")
    reason = _text(request.form.get("reason", ""), "Motif d’annulation", 1000)
    with _transaction() as connection:
        row = _invoice(invoice_id)
        _issued(row)
        connection.execute("UPDATE owner_billing_invoices SET status='cancelled',cancel_reason=? WHERE id=?", (reason, invoice_id))
        _event(connection, invoice_id, "cancelled", reason)
    flash("Facture annulée et conservée dans l’historique. Aucun remboursement n’a été effectué.", "success")
    return redirect(url_for("owner_billing.invoice", invoice_id=invoice_id))


def _csv_text(value):
    value = str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value


@bp.get("/export.csv")
def export_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Numéro", "Mois", "Boutique", "Courriel", "État", "Encaissements HT CAD", "Commission 1 % CAD",
                     "Abonnement HT CAD", "TPS CAD", "TVQ CAD", "Total CAD", "Échéance", "Date encaissement", "Référence", "Relevé", "Motif annulation"))
    for row in get_db().execute("SELECT * FROM owner_billing_invoices ORDER BY id"):
        merchant = json.loads(row["merchant_json"])
        labels = (row["number"], row["period"], merchant["name"], merchant["email"], row["status"])
        amounts = [format(Decimal(row[key]) / 100, ".2f") for key in ("receipts", "commission", "subtotal", "tps", "tvq", "total")]
        references = (row["due_date"], row["paid_at"], row["payment_reference"], row["evidence"], row["cancel_reason"])
        # These amounts are generated from bounded integers, not user text.
        # Preserve negative net receipts as usable numbers in spreadsheets.
        writer.writerow([_csv_text(value) for value in labels] + amounts + [_csv_text(value) for value in references])
    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="montek-abonnements.csv"'
    return response
