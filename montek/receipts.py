"""Printable intake receipts, with a customer route restricted to its own session."""
import io

import qrcode
import qrcode.image.svg
from flask import Blueprint, abort, redirect, render_template, request, session, url_for
from markupsafe import Markup

from .db import get_db
from .services import one


bp = Blueprint("receipts", __name__)


def _qr(repair_id):
    """Embed a generated QR so printing does not race a separate image request."""
    stream = io.BytesIO()
    qrcode.make(f"MONTEK:DEVICE:{repair_id}",
                image_factory=qrcode.image.svg.SvgPathImage).save(stream)
    svg = stream.getvalue().decode("utf-8")
    # qrcode gives its unreferenced path a fixed ID. Three printed copies
    # share the document, so omit that implementation ID from the inline SVG.
    svg = svg.replace(' id="qr-path"', '')
    # Only this internally generated SVG is trusted; customer text stays escaped.
    return Markup(svg[svg.index("<svg"):])


def _render(intake=None, repair=None, customer=False):
    paper = request.args.get("paper", "80")
    if paper not in ("56", "58", "80"):
        abort(400)
    if intake:
        contact = dict(intake)
        contact["name"] = f"{intake['first_name']} {intake['last_name']}".strip()
    else:
        contact = dict(one("clients", repair["client_id"]))
        contact["name"] = (f"{contact['first_name']} {contact['last_name']}".strip()
                           or repair["client"])
    device = dict(repair or intake)
    received_at = (device.get("intake_at") or device.get("received_at")
                   or device.get("created_at"))
    signature = device.get("acceptance_signature", "")
    signed_at = device.get("acceptance_signed_at", "")
    if not signature and intake:
        signature = intake["acceptance_signature"]
        signed_at = intake["acceptance_signed_at"]
    if repair:
        from .repair_billing import billing_summary
        billing=billing_summary(repair)
    else:
        billing={"estimated_total":None,"diagnostic_fee":3500,"diagnostic_paid":False,"diagnostic_waived":False,"repair_paid":False,"repair_amount":None}
    return render_template("thermal_receipt.html", title="Reçu de prise en charge",
                           paper=paper, customer=customer, contact=contact,
                           device=device, repair=repair, intake=intake,
                           received_at=received_at, acceptance_signature=signature,
                           acceptance_signed_at=signed_at,
                           exit_signature=device.get("exit_signature", ""),
                           exit_signed_at=device.get("exit_signed_at", ""),
                           qr_svg=_qr(repair["id"]) if repair else None,
                           **billing,
                           back_url=url_for("intake.receipt") if customer else
                           url_for("repairs.detail", repair_id=repair["id"]))


@bp.get("/intake/print")
def customer():
    if not session.get("customer_mode"):
        abort(403)
    intake_id = session.get("customer_receipt_intake")
    if not intake_id:
        return redirect(url_for("intake.form"))
    # No record identifier is accepted from the browser on the customer route.
    intake = one("intakes", intake_id)
    repair = one("repairs", intake["repair_id"]) if intake["repair_id"] else None
    return _render(intake=intake, repair=repair, customer=True)


@bp.get("/repairs/<int:repair_id>/receipt")
def staff(repair_id):
    repair = one("repairs", repair_id)
    intake = get_db().execute("SELECT * FROM intakes WHERE repair_id=? ORDER BY id LIMIT 1",
                              (repair_id,)).fetchone()
    return _render(intake=intake, repair=repair)
