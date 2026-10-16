"""Durable Square Terminal pairing and payment reconciliation.

Payment intent and a frozen cart are committed before any external request.
Network retries use exactly the same Square idempotency key and request body.
Only a matching, completed Payments API result can produce a paid invoice.
"""
import json
import re
import socket
import sqlite3
import ssl
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from .auth import current_user, require_access
from .db import get_db, settings
from .i18n import ENGLISH, translate
from .services import now
from .square_settings import (DEFAULTS, IDENTIFIER, credential_hash, public_settings,
                              read_settings, write_settings)

bp = Blueprint("square_terminal", __name__)
API_VERSION = "2026-09-16"
HOSTS = {"sandbox": "https://connect.squareupsandbox.com", "production": "https://connect.squareup.com"}
# Official CAD-only Sandbox Interac test device; no physical terminal is paired.
SANDBOX_CAD_DEVICE = "388b5a08-a77c-48ef-ad2a-4a790e6f2789"
RESOLVED = ("CANCELED", "REJECTED", "COMPLETED")
STATES = ("PENDING", "IN_PROGRESS", "CANCEL_REQUESTED", "CANCELED", "COMPLETED")
MESSAGES = {
    "UNKNOWN": "Connexion interrompue. Actualisez pour vérifier le paiement sans le doubler.",
    "PENDING": "Montant envoyé au Square Terminal. Attendez le paiement du client.",
    "IN_PROGRESS": "Paiement en cours sur le Square Terminal.",
    "CANCEL_REQUESTED": "Annulation demandée. Attendez la confirmation de Square.",
    "VERIFYING": "Square a terminé le paiement. Vérification de la confirmation en cours.",
    "CANCELED": "Paiement annulé. Le panier est conservé.",
    "REJECTED": "Square a refusé la demande. Le panier est conservé.",
    "COMPLETED": "Paiement confirmé par Square. La facture est prête.",
}
ENGLISH.update(dict(zip(MESSAGES.values(), (
    "Connection interrupted. Refresh to check the payment without duplicating it.",
    "Amount sent to the Square Terminal. Wait for the customer's payment.",
    "Payment in progress on the Square Terminal.",
    "Cancellation requested. Wait for Square's confirmation.",
    "Square completed the payment. Verifying its confirmation.",
    "Payment cancelled. The cart is preserved.",
    "Square rejected the request. The cart is preserved.",
    "Payment confirmed by Square. The invoice is ready.",
))))
ENGLISH.update({
    "Terminez ou annulez le paiement Square avant de modifier le panier.": "Complete or cancel the Square payment before changing the cart.",
    "Un paiement est déjà en cours sur ce terminal.": "A payment is already in progress on this terminal.",
    "Activez et associez Square Terminal dans les réglages avant de payer par carte.": "Enable and pair Square Terminal in settings before paying by card.",
    "Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.": "A Square payment is awaiting confirmation. Refresh it before changing settings.",
    "Square est momentanément inaccessible. Actualisez pour vérifier avant de réessayer.": "Square is temporarily unavailable. Refresh to check before retrying.",
    "La confirmation Square ne correspond pas à ce panier. Le paiement reste à vérifier.": "Square's confirmation does not match this cart. The payment still needs verification.",
    "Square est configuré pour un autre compte ou terminal. Rétablissez les réglages du paiement.": "Square is configured for a different account or terminal. Restore the payment's settings.",
    "Choisissez un établissement canadien actif en dollars canadiens.": "Choose an active Canadian location in Canadian dollars.",
    "Vérifiez le jeton Square et ses autorisations.": "Check the Square token and its permissions.",
    "Square a refusé cette demande.": "Square rejected this request.",
    "Les réglages Square ont été enregistrés.": "Square settings were saved.",
    "Référence Square invalide.": "Invalid Square reference.",
    "Square requiert un montant supérieur à zéro.": "Square requires an amount greater than zero.",
    "Le code Square a expiré. Générez un nouveau code.": "The Square code expired. Generate a new code.",
    "Le terminal de test Square est prêt. Aucun encaissement réel en mode test.": "The Square test terminal is ready. No real funds are collected in test mode.",
    "Le terminal de test est disponible uniquement en mode test Square.": "The test terminal is available only in Square test mode.",
    "Rétablissez la connexion Square d’origine dans les réglages avant de vérifier les paiements en attente.": "Restore the original Square connection in settings before checking pending payments.",
    "Les identifiants saisis ne correspondent pas aux paiements Square en attente.": "The entered credentials do not match the pending Square payments.",
    "Les paiements en attente utilisent plusieurs connexions Square. Une récupération automatique est impossible.": "Pending payments use multiple Square connections. Automatic recovery is not possible.",
    "La connexion Square d’origine est rétablie. Vérifiez le paiement en attente avant tout nouvel encaissement.": "The original Square connection has been restored. Check the pending payment before collecting another payment.",
    "Square vérifie la fin du paiement après l’expiration du délai. Vérifiez le terminal ; aucun nouvel encaissement ne sera lancé.": "Square is checking the payment after its timeout. Check the terminal; no new payment will be started.",
    "Les réglages Square sont illisibles. Vérifiez le fichier privé de configuration.": "Square settings cannot be read. Check the private configuration file.",
    "Le fichier de configuration Square doit être un fichier local.": "The Square configuration file must be a local file.",
})


def init_square_schema(connection=None):
    connection = connection if connection is not None else get_db()
    # A cancelled checkout can complete late. Do not let a status uniqueness
    # constraint discard this financial fact when another intent is active.
    connection.execute("DROP INDEX IF EXISTS square_active_owner")
    connection.execute("DROP INDEX IF EXISTS square_active_device")
    connection.executescript(Path(__file__).with_name("square_schema.sql").read_text(encoding="utf-8"))
    connection.commit()


class SquareError(ValueError):
    def __init__(self, code="NETWORK", definitive=False):
        self.code = code if re.fullmatch(r"[A-Z_]{1,80}", code) else "SQUARE_ERROR"
        self.definitive = definitive
        message = ("Vérifiez le jeton Square et ses autorisations." if self.code in ("UNAUTHORIZED", "FORBIDDEN") else
                   "Square a refusé cette demande." if definitive else
                   "Square est momentanément inaccessible. Actualisez pour vérifier avant de réessayer.")
        super().__init__(message)


class ConfirmationError(ValueError):
    def __init__(self):
        super().__init__("La confirmation Square ne correspond pas à ce panier. Le paiement reste à vérifier.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirected request must never forward the bearer token elsewhere.
        return None


def _request(config, method, path, payload=None):
    if config["environment"] not in HOSTS or not path.startswith("/v2/") or any(c in path for c in ("\r", "\n", "?", "#")):
        raise SquareError("INVALID_ENDPOINT", True)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if payload is not None else None
    outgoing = Request(HOSTS[config["environment"]] + path, data=body, method=method,
        headers={"Authorization": "Bearer " + config["access_token"], "Square-Version": API_VERSION,
                 "Content-Type": "application/json", "Accept": "application/json"})
    opener = build_opener(HTTPSHandler(context=ssl.create_default_context()), NoRedirect())
    try:
        with opener.open(outgoing, timeout=12) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise SquareError("INVALID_RESPONSE")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or parsed.get("errors"):
            raise SquareError("INVALID_RESPONSE")
        return parsed
    except HTTPError as error:
        # Never return Square's detailed error text; it can echo submitted data.
        definitive = error.code in (400, 401, 403, 404, 422)
        code = "UNAUTHORIZED" if error.code == 401 else "FORBIDDEN" if error.code == 403 else "NOT_FOUND" if error.code == 404 else "SQUARE_REJECTED"
        raise SquareError(code, definitive) from None
    except (URLError, TimeoutError, socket.timeout, OSError, ValueError, UnicodeError):
        raise SquareError() from None


@bp.before_request
def square_access():
    require_access("price.scan")


@bp.errorhandler(HTTPException)
def http_error(error):
    if request.method == "POST" or request.endpoint == "square_terminal.checkout_current":
        return jsonify(message=translate(error.description)), error.code
    return render_template("error.html", error=error, title="Une action est nécessaire"), error.code


@bp.errorhandler(ValueError)
def value_error(error):
    get_db().rollback()
    if request.endpoint == "square_terminal.settings_page" and request.method == "POST" and "application/json" not in request.headers.get("Accept", ""):
        flash(str(error), "error")
        return redirect(url_for("square_terminal.settings_page"))
    return jsonify(message=translate(str(error))), 503 if isinstance(error, SquareError) else 409


@bp.errorhandler(sqlite3.OperationalError)
def busy_database(error):
    get_db().rollback()
    if "locked" not in str(error).lower() and "busy" not in str(error).lower():
        raise error
    return jsonify(message=translate("Le panier est occupé. Réessayez dans un instant.")), 503


@bp.after_request
def square_login_response(response):
    if (request.method == "POST" or request.endpoint == "square_terminal.checkout_current") and 300 <= response.status_code < 400:
        # A settings POST deliberately uses PRG for the ordinary HTML form.
        if request.endpoint == "square_terminal.settings_page" and response.headers.get("Location", "") == url_for("square_terminal.settings_page"):
            return response
        response = jsonify(message=translate("Reconnectez-vous pour accéder au panier."))
        response.status_code = 401
    return response


def _id(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ConfirmationError()
    return value


def _active(connection, owner=None):
    sql = "SELECT * FROM square_payment_attempts WHERE status NOT IN ('CANCELED','REJECTED','COMPLETED')"
    return connection.execute(sql + (" AND owner_key=?" if owner else "") + " ORDER BY id DESC LIMIT 1",
                              (owner,) if owner else ()).fetchone()


def assert_cart_unlocked(connection, owner):
    if _active(connection, owner):
        raise ValueError("Terminez ou annulez le paiement Square avant de modifier le panier.")


def assert_restore_safe(connection):
    if _active(connection):
        raise ValueError("Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.")


def should_use_square():
    # Restoring a database without its private file must not silently change a
    # pending Square payment into the manual card invoice path.
    return bool(_active(get_db())) or read_settings()["enabled"]


def _recovery_target(connection, config):
    """A private configuration may be restored only to every pending intent."""
    pending = list(connection.execute("SELECT environment,credential_hash,location_id,device_id FROM square_payment_attempts WHERE status NOT IN ('CANCELED','REJECTED','COMPLETED')"))
    if not pending:
        return None
    frozen = {(row["environment"], row["credential_hash"], row["location_id"], row["device_id"]) for row in pending}
    if len(frozen) != 1:
        return {"consistent": False}
    environment, fingerprint, location, device = next(iter(frozen))
    if (environment not in HOSTS or not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint) or
            not isinstance(location, str) or not IDENTIFIER.fullmatch(location) or len(location) > 64 or
            not isinstance(device, str) or not IDENTIFIER.fullmatch(device)):
        return {"consistent": False}
    if config and config["access_token"] and (credential_hash(config), config["environment"], config["location_id"], config["device_id"]) == (fingerprint, environment, location, device):
        return None
    return {"consistent": True, "environment": environment, "credential_hash": fingerprint,
            "location_id": location, "device_id": device}


def _configuration_context(connection):
    try:
        config = read_settings()
    except ValueError:
        # A corrupt private file is recoverable only when the durable database
        # already supplies the exact account/terminal fingerprint to restore.
        target = _recovery_target(connection, None)
        if not target:
            raise
        config = dict(DEFAULTS)
    else:
        target = _recovery_target(connection, config)
    recovery = {"required": bool(target), "consistent": target.get("consistent", True) if target else True}
    if target and target["consistent"]:
        recovery.update({name: target[name] for name in ("environment", "location_id", "device_id")})
    return config, target, recovery


def _public_attempt(row):
    if row is None:
        return None
    row = dict(row)
    message = ("Square vérifie la fin du paiement après l’expiration du délai. Vérifiez le terminal ; aucun nouvel encaissement ne sera lancé."
               if row["status"] == "VERIFYING" and row["remote_status"] == "CANCELED" else MESSAGES[row["status"]])
    return {"id": row["id"], "status": row["status"], "remote_status": row["remote_status"],
            "amount": json.loads(row["snapshot"])["state"]["total"], "currency": "CAD",
            "environment": row["environment"],
            "invoice_url": url_for("sales.invoice", invoice_id=row["invoice_id"]) if row["invoice_id"] else None,
            "message": translate(message), "error": bool(row["error_code"]),
            "can_cancel": row["status"] in ("UNKNOWN", "PENDING", "IN_PROGRESS")}


def cart_square_state(connection, owner):
    attempt = _active(connection, owner)
    if not attempt:
        cart = connection.execute("SELECT checkout_key FROM shopping_carts WHERE owner_key=?", (owner,)).fetchone()
        if cart:
            attempt = connection.execute("SELECT * FROM square_payment_attempts WHERE owner_key=? AND cart_checkout_key=? AND status IN ('CANCELED','REJECTED') ORDER BY id DESC LIMIT 1",
                                         (owner, cart["checkout_key"])).fetchone()
    config, target, recovery = _configuration_context(connection)
    public = public_settings(config)
    public["recovery_required"] = recovery["required"]
    if target:
        public.update(enabled=True, configured=False)
    return {"square": public, "square_attempt": _public_attempt(attempt)}


def _matching_config(row):
    config = read_settings()
    if (not config["access_token"] or config["environment"] != row["environment"] or
            credential_hash(config) != row["credential_hash"] or config["location_id"] != row["location_id"]):
        raise ValueError("Square est configuré pour un autre compte ou terminal. Rétablissez les réglages du paiement.")
    if "device_id" in row.keys() and row["device_id"] and config["device_id"] != row["device_id"]:
        raise ValueError("Square est configuré pour un autre compte ou terminal. Rétablissez les réglages du paiement.")
    return config


def _saved_locations(config):
    return [dict(row) for row in get_db().execute("SELECT id,name,currency,country FROM square_locations WHERE environment=? AND credential_hash=? ORDER BY name,id",
                                                (config["environment"], credential_hash(config)))]


@bp.route("/square", methods=("GET", "POST"))
def settings_page():
    connection = get_db()
    config, target, recovery = _configuration_context(connection)
    if request.method == "GET":
        pairs = [_public_pair(row) for row in get_db().execute("SELECT * FROM square_device_pairs WHERE environment=? AND credential_hash=? ORDER BY id DESC LIMIT 8",
                                                   (config["environment"], credential_hash(config)))]
        return render_template("square_settings.html", title="Square Terminal", square=public_settings(config),
                               pairs=pairs, saved_locations=_saved_locations(config), recovery=recovery)
    connection.execute("BEGIN IMMEDIATE")
    # Re-read after taking the write lock, so two administrators cannot both
    # replace the file while another request is recovering/creating an intent.
    config, target, recovery = _configuration_context(connection)
    if target:
        if not target["consistent"]:
            raise ValueError("Les paiements en attente utilisent plusieurs connexions Square. Une récupération automatique est impossible.")
        token = request.form.get("access_token", "").strip()
        candidate = {**DEFAULTS, "environment": request.form.get("environment", ""), "access_token": token,
                     "location_id": request.form.get("location_id", ""), "device_id": request.form.get("device_id", ""),
                     "device_name": "Square Terminal", "enabled": True}
        if (request.form.get("action") != "recover" or request.form.get("enabled") != "1" or request.form.get("clear_token") == "1" or
                not token or len(token) > 4096 or any(ord(char) < 33 or ord(char) > 126 for char in token) or
                candidate["environment"] != target["environment"] or candidate["location_id"] != target["location_id"] or
                candidate["device_id"] != target["device_id"] or credential_hash(candidate) != target["credential_hash"]):
            raise ValueError("Les identifiants saisis ne correspondent pas aux paiements Square en attente.")
        # Neither pending rows, snapshots nor checkout keys are modified. The
        # next refresh reuses their original Square ID/idempotency key.
        write_settings(candidate)
        connection.commit()
        message = "La connexion Square d’origine est rétablie. Vérifiez le paiement en attente avant tout nouvel encaissement."
        if "application/json" in request.headers.get("Accept", ""):
            return jsonify(square=public_settings(candidate), recovery={"required": False, "consistent": True}, message=translate(message))
        flash(message, "success")
        return redirect(url_for("square_terminal.settings_page"))
    if _active(connection):
        raise ValueError("Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.")
    environment = request.form.get("environment", "sandbox")
    if environment not in HOSTS:
        raise ValueError("Référence Square invalide.")
    token = request.form.get("access_token", "").strip()
    if len(token) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError("Référence Square invalide.")
    changed = environment != config["environment"] or bool(token and token != config["access_token"]) or request.form.get("clear_token") == "1"
    if changed:
        config.update(environment=environment, access_token=token, location_id="", device_id="", device_name="")
    if request.form.get("clear_token") == "1":
        config["access_token"] = ""
    config["enabled"] = request.form.get("enabled") == "1"
    location = request.form.get("location_id", config["location_id"]).strip()
    if changed:
        location = ""  # Choose again after verifying the new token/environment.
    if location:
        if len(location) > 64 or not IDENTIFIER.fullmatch(location) or not any(row["id"] == location for row in _saved_locations(config)):
            raise ValueError("Choisissez un établissement canadien actif en dollars canadiens.")
    if location != config["location_id"]:
        config.update(location_id=location, device_id="", device_name="")
    write_settings(config)
    connection.commit()
    if "application/json" in request.headers.get("Accept", ""):
        return jsonify(square=public_settings(config), message=translate("Les réglages Square ont été enregistrés."))
    flash("Les réglages Square ont été enregistrés.", "success")
    return redirect(url_for("square_terminal.settings_page"))


@bp.post("/square/locations")
def locations():
    config = read_settings()
    if not config["access_token"]:
        raise ValueError("Vérifiez le jeton Square et ses autorisations.")
    rows = _request(config, "GET", "/v2/locations").get("locations")
    if not isinstance(rows, list) or len(rows) > 1000:
        raise SquareError("INVALID_RESPONSE")
    approved = []
    for row in rows:
        if not isinstance(row, dict):
            raise SquareError("INVALID_RESPONSE")
        if row.get("status") == "ACTIVE" and row.get("currency") == "CAD" and row.get("country") == "CA":
            identifier = _id(row.get("id"))
            if len(identifier) > 64:
                raise SquareError("INVALID_RESPONSE")
            name = row.get("name", identifier)
            if not isinstance(name, str):
                raise SquareError("INVALID_RESPONSE")
            approved.append({"id": identifier, "name": " ".join(name.split())[:100], "currency": "CAD", "country": "CA"})
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    latest = read_settings()
    if credential_hash(latest) != credential_hash(config):
        raise ValueError("Square est configuré pour un autre compte ou terminal. Rétablissez les réglages du paiement.")
    connection.execute("DELETE FROM square_locations WHERE environment=? AND credential_hash=?", (config["environment"], credential_hash(config)))
    for row in approved:
        connection.execute("INSERT INTO square_locations(id,environment,credential_hash,name,currency,country) VALUES(?,?,?,?,?,?)",
                           (row["id"], config["environment"], credential_hash(config), row["name"], "CAD", "CA"))
    connection.commit()
    return jsonify(locations=approved)


@bp.post("/square/test-device")
def test_device():
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    config = read_settings()
    if _active(connection):
        raise ValueError("Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.")
    if config["environment"] != "sandbox":
        raise ValueError("Le terminal de test est disponible uniquement en mode test Square.")
    if not config["access_token"] or not config["location_id"] or not any(row["id"] == config["location_id"] for row in _saved_locations(config)):
        raise ValueError("Choisissez un établissement canadien actif en dollars canadiens.")
    config.update(device_id=SANDBOX_CAD_DEVICE, device_name="Terminal de test CAD")
    write_settings(config)
    connection.commit()
    return jsonify(square=public_settings(config), message=translate("Le terminal de test Square est prêt. Aucun encaissement réel en mode test."))


def _public_pair(row):
    return {key: row[key] for key in ("id", "name", "code", "pair_by", "status", "device_id")}


def _update_pair(row, config):
    if row["remote_id"]:
        try:
            response = _request(config, "GET", "/v2/devices/codes/" + quote(_id(row["remote_id"]), safe=""))
        except SquareError as error:
            if error.code != "NOT_FOUND" or row["status"] not in ("UNKNOWN", "UNPAIRED"):
                raise
            # Expired codes are no longer returned by the Devices API. Their
            # disappearance is unrelated to card payments and allows a fresh
            # code; only a known, unpaired code can take this path.
            connection = get_db()
            connection.execute("UPDATE square_device_pairs SET status='EXPIRED',updated_at=? WHERE id=? AND status IN ('UNKNOWN','UNPAIRED')", (now(), row["id"]))
            connection.commit()
            updated = connection.execute("SELECT * FROM square_device_pairs WHERE id=?", (row["id"],)).fetchone()
            return jsonify(pair=_public_pair(updated), square=public_settings(config))
    else:
        response = _request(config, "POST", "/v2/devices/codes", {"idempotency_key": row["idempotency_key"],
                           "device_code": {"name": row["name"], "product_type": "TERMINAL_API", "location_id": row["location_id"]}})
    code = response.get("device_code")
    if (not isinstance(code, dict) or code.get("product_type") != "TERMINAL_API" or code.get("location_id") != row["location_id"] or
            code.get("status") not in ("UNPAIRED", "PAIRED", "EXPIRED") or row["remote_id"] and code.get("id") != row["remote_id"]):
        raise SquareError("INVALID_RESPONSE")
    remote_id = _id(code.get("id"))
    displayed = code.get("code", "")
    pair_by = code.get("pair_by", "")
    if not isinstance(displayed, str) or not re.fullmatch(r"[A-Z0-9]{0,20}", displayed) or not isinstance(pair_by, str) or len(pair_by) > 50:
        raise SquareError("INVALID_RESPONSE")
    device_id = _id(code.get("device_id")) if code["status"] == "PAIRED" else ""
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    if credential_hash(read_settings()) != credential_hash(config) or read_settings()["location_id"] != row["location_id"]:
        raise ValueError("Square est configuré pour un autre compte ou terminal. Rétablissez les réglages du paiement.")
    if _active(connection):
        raise ValueError("Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.")
    connection.execute("UPDATE square_device_pairs SET remote_id=?,code=?,pair_by=?,status=?,device_id=?,updated_at=? WHERE id=?",
                       (remote_id, displayed, pair_by, code["status"], device_id, now(), row["id"]))
    if device_id:
        config.update(device_id=device_id, device_name=row["name"])
        write_settings(config)
    connection.commit()
    updated = connection.execute("SELECT * FROM square_device_pairs WHERE id=?", (row["id"],)).fetchone()
    return jsonify(pair=_public_pair(updated), square=public_settings(config))


@bp.post("/square/pair")
def pair_create():
    config = read_settings()
    if not config["access_token"] or not config["location_id"]:
        raise ValueError("Choisissez un établissement canadien actif en dollars canadiens.")
    from .sales import _field
    name = _field("name", 100, "Square Terminal") or "Square Terminal"
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    if _active(connection):
        raise ValueError("Un paiement Square attend une confirmation. Actualisez-le avant de changer les réglages.")
    row = connection.execute("SELECT * FROM square_device_pairs WHERE environment=? AND credential_hash=? AND location_id=? AND status='UNKNOWN' ORDER BY id DESC LIMIT 1",
                             (config["environment"], credential_hash(config), config["location_id"])).fetchone()
    if not row:
        record_id = connection.execute("INSERT INTO square_device_pairs(idempotency_key,environment,credential_hash,location_id,name,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                     (uuid.uuid4().hex, config["environment"], credential_hash(config), config["location_id"], name, now(), now())).lastrowid
        row = connection.execute("SELECT * FROM square_device_pairs WHERE id=?", (record_id,)).fetchone()
    connection.commit()
    return _update_pair(row, config)


@bp.post("/square/pair/<int:pair_id>/refresh")
def pair_refresh(pair_id):
    if not 1 <= pair_id <= 2**63 - 1:
        abort(404)
    row = get_db().execute("SELECT * FROM square_device_pairs WHERE id=?", (pair_id,)).fetchone()
    if not row:
        abort(404)
    config = _matching_config(row)
    # A previous paired terminal may have since been replaced; do not overwrite
    # the selected device by refreshing a stale pair row.
    if row["status"] == "PAIRED":
        return jsonify(pair=_public_pair(row), square=public_settings(config))
    return _update_pair(row, config)


def _owned_attempt(attempt_id):
    from .sales import _owner
    if not 1 <= attempt_id <= 2**63 - 1:
        abort(404)
    row = get_db().execute("SELECT * FROM square_payment_attempts WHERE id=? AND owner_key=?", (attempt_id, _owner())).fetchone()
    if not row:
        abort(404)
    return row


def _checkout_body(row):
    total = json.loads(row["snapshot"])["state"]["total"]
    return {"idempotency_key": row["idempotency_key"], "checkout": {
        "amount_money": {"amount": total, "currency": "CAD"}, "reference_id": row["reference_id"],
        "note": "Montek OS", "payment_type": "CARD_PRESENT",
        "device_options": {"device_id": row["device_id"], "tip_settings": {"allow_tipping": False},
                           "skip_receipt_screen": False},
        "payment_options": {"autocomplete": True, "accept_partial_authorization": False},
    }}


def _money_matches(value, amount):
    return isinstance(value, dict) and type(value.get("amount")) is int and value["amount"] == amount and value.get("currency") == "CAD"


def _validate_checkout(row, checkout):
    total = json.loads(row["snapshot"])["state"]["total"]
    if (not isinstance(checkout, dict) or not _money_matches(checkout.get("amount_money"), total) or
            checkout.get("reference_id") != row["reference_id"] or checkout.get("location_id") != row["location_id"] or
            not isinstance(checkout.get("device_options"), dict) or checkout["device_options"].get("device_id") != row["device_id"] or
            checkout.get("status") not in STATES or row["remote_checkout_id"] and checkout.get("id") != row["remote_checkout_id"]):
        raise ConfirmationError()
    _id(checkout.get("id"))


def _verified_payments(row, checkout, config):
    ids = checkout.get("payment_ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 8 or any(not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or len(key) > 192 for key in ids) or len(set(ids)) != len(ids):
        raise ConfirmationError()
    total = json.loads(row["snapshot"])["state"]["total"]
    received = 0
    for key in ids:
        payment = _request(config, "GET", "/v2/payments/" + quote(key, safe="")).get("payment")
        if (not isinstance(payment, dict) or payment.get("id") != key or payment.get("status") != "COMPLETED" or
                payment.get("location_id") != row["location_id"] or payment.get("reference_id") != row["reference_id"] or
                payment.get("terminal_checkout_id") not in (None, checkout["id"]) or payment.get("source_type") != "CARD"):
            raise ConfirmationError()
        money = payment.get("amount_money")
        if not isinstance(money, dict) or type(money.get("amount")) is not int or not 0 < money["amount"] <= total or money.get("currency") != "CAD":
            raise ConfirmationError()
        if not _money_matches(payment.get("total_money"), money["amount"]):
            raise ConfirmationError()
        for optional in ("tip_money", "refunded_money"):
            if optional in payment and not _money_matches(payment[optional], 0):
                raise ConfirmationError()
        # Payment.device_details.device_id is a Square-issued identifier;
        # Terminal device_options can also use a hardware serial number. Square
        # does not promise equality between those namespaces. The device is
        # already bound by the verified checkout, whose payment_ids we fetched.
        received += money["amount"]
    if received != total:
        raise ConfirmationError()
    return ids


def _apply_checkout(row, checkout, config):
    _validate_checkout(row, checkout)
    # Persist Square's ID and completed state before the Payments API lookup.
    # A failed lookup remains safely retryable and keeps the cart locked.
    remote = checkout["status"]
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    saved = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (row["id"],)).fetchone()
    if saved["status"] == "COMPLETED" or saved["status"] == "REJECTED" and remote != "COMPLETED" or saved["status"] == "VERIFYING" and saved["remote_status"] == "COMPLETED" and remote != "COMPLETED":
        connection.commit()
        return saved
    if connection.execute("SELECT 1 FROM square_payment_attempts WHERE remote_checkout_id=? AND id<>?", (checkout["id"], row["id"])).fetchone():
        raise ConfirmationError()
    # Square explicitly documents CANCELED/TIMED_OUT -> COMPLETED races.
    # Missing/unknown reasons are also uncertain. Keep the intent locked until
    # a captured payment or a seller/buyer cancellation is confirmed; elapsed
    # time by itself is never evidence that a customer was not charged.
    uncertain_cancel = remote == "CANCELED" and checkout.get("cancel_reason") not in ("SELLER_CANCELED", "BUYER_CANCELED")
    local_status = "VERIFYING" if remote == "COMPLETED" or uncertain_cancel else remote
    connection.execute("UPDATE square_payment_attempts SET remote_checkout_id=?,status=?,remote_status=?,error_code='',updated_at=? WHERE id=?",
                       (checkout["id"], local_status, remote, now(), row["id"]))
    connection.commit()
    if remote == "COMPLETED":
        row = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (row["id"],)).fetchone()
        ids = _verified_payments(row, checkout, config)
        snapshot = json.loads(row["snapshot"])
        connection.execute("BEGIN IMMEDIATE")
        latest = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (row["id"],)).fetchone()
        if latest["status"] != "COMPLETED":
            from .sales import finalize_invoice
            invoice_id = finalize_invoice(connection, row["owner_key"],
                {"checkout_key": row["cart_checkout_key"], "revision": row["cart_revision"]},
                snapshot["state"], snapshot["customer_name"], provider="square",
                square_checkout_id=checkout["id"], square_payment_ids=ids, square_environment=row["environment"])
            connection.execute("UPDATE square_payment_attempts SET status='COMPLETED',invoice_id=?,payment_ids=?,error_code='',updated_at=? WHERE id=?",
                               (invoice_id, json.dumps(ids), now(), row["id"]))
        connection.commit()
    return connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (row["id"],)).fetchone()


def _run_attempt(row, cancel=False):
    if row["status"] in ("REJECTED", "COMPLETED"):
        return jsonify(attempt=_public_attempt(row))
    config = _matching_config(row)
    if row["status"] in ("VERIFYING", "CANCEL_REQUESTED", "CANCELED"):
        cancel = False
    try:
        if row["remote_checkout_id"]:
            path = "/v2/terminals/checkouts/" + quote(_id(row["remote_checkout_id"]), safe="")
            response = _request(config, "POST" if cancel else "GET", path + ("/cancel" if cancel else ""), {} if cancel else None)
            saved = _apply_checkout(row, response.get("checkout"), config)
        else:
            response = _request(config, "POST", "/v2/terminals/checkouts", _checkout_body(row))
            saved = _apply_checkout(row, response.get("checkout"), config)
            if cancel and saved["status"] not in RESOLVED and saved["status"] != "VERIFYING":
                return _run_attempt(saved, cancel=True)
        return jsonify(attempt=_public_attempt(saved))
    except (SquareError, ConfirmationError) as error:
        get_db().rollback()
        code = error.code if isinstance(error, SquareError) else "CONFIRMATION_MISMATCH"
        # A definitive rejection only resolves a creation request. A later
        # 404/403 for GET never means that an existing payment did not succeed.
        definitive = isinstance(error, SquareError) and error.definitive and not row["remote_checkout_id"]
        connection = get_db()
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("UPDATE square_payment_attempts SET status=CASE WHEN ? AND remote_checkout_id IS NULL AND status='UNKNOWN' THEN 'REJECTED' WHEN status='CANCELED' THEN 'VERIFYING' ELSE status END,error_code=?,updated_at=? WHERE id=? AND status NOT IN ('REJECTED','COMPLETED')",
                           (definitive, code, now(), row["id"]))
        connection.commit()
        saved = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (row["id"],)).fetchone()
        return jsonify(message=translate(str(error)), attempt=_public_attempt(saved)), 409 if isinstance(error, ConfirmationError) else 503


@bp.post("/square/checkout")
def checkout():
    from .sales import KEY, StaleCart, _field, _load, _owner, _rates, _revision, _save, _snapshot_text, _state
    connection = get_db()
    config, target, recovery = _configuration_context(connection)
    if target:
        raise ValueError("Rétablissez la connexion Square d’origine dans les réglages avant de vérifier les paiements en attente.")
    owner = _owner()
    key = request.form.get("checkout_key", "")
    if not KEY.fullmatch(key):
        raise ValueError("Référence de panier invalide.")
    retried_from = None
    candidate = connection.execute("SELECT * FROM square_payment_attempts WHERE cart_checkout_key=? AND owner_key=? ORDER BY id DESC LIMIT 1", (key, owner)).fetchone()
    if candidate and candidate["status"] in ("CANCELED", "REJECTED") and request.form.get("retry") == "1":
        retried_from = candidate["id"]
        if candidate["status"] == "CANCELED":
            # The explicit retry must first get a fresh authoritative state;
            # a late completion opens its original invoice instead of sending
            # a second payment to the terminal. Network failure keeps it locked.
            checked = _run_attempt(candidate)
            latest = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (candidate["id"],)).fetchone()
            checked_status = checked.status_code if hasattr(checked, "status_code") else checked[1]
            if checked_status != 200:
                return checked
            if latest["status"] != "CANCELED":
                return checked
    connection.execute("BEGIN IMMEDIATE")
    previous = connection.execute("SELECT * FROM square_payment_attempts WHERE cart_checkout_key=? AND owner_key=? ORDER BY id DESC LIMIT 1", (key, owner)).fetchone()
    if previous and retried_from is not None and previous["id"] != retried_from:
        connection.commit()
        return _run_attempt(previous)
    if previous and (previous["status"] not in ("CANCELED", "REJECTED") or request.form.get("retry") != "1"):
        connection.commit()
        return _run_attempt(previous)
    config, target, recovery = _configuration_context(connection)
    if target:
        raise ValueError("Rétablissez la connexion Square d’origine dans les réglages avant de vérifier les paiements en attente.")
    if not config["enabled"] or not public_settings(config)["configured"]:
        raise ValueError("Activez et associez Square Terminal dans les réglages avant de payer par carte.")
    assert_cart_unlocked(connection, owner)
    occupied = connection.execute("SELECT 1 FROM square_payment_attempts WHERE environment=? AND device_id=? AND status NOT IN ('CANCELED','REJECTED','COMPLETED')",
                                  (config["environment"], config["device_id"])).fetchone()
    if occupied:
        raise ValueError("Un paiement est déjà en cours sur ce terminal.")
    row, payload = _load(connection, owner)
    _revision(row)
    if key != row["checkout_key"] or connection.execute("SELECT 1 FROM sales_invoices WHERE checkout_key=?", (key,)).fetchone():
        raise StaleCart()
    if any(payload.get(name) != value for name, value in _rates().items()):
        _save(connection, owner, row, payload)
        connection.commit()
        raise StaleCart()
    if not payload["items"]:
        raise ValueError("Ajoutez au moins un article au panier.")
    state = _state(row, payload)
    if state["total"] <= 0:
        raise ValueError("Square requiert un montant supérieur à zéro.")
    user = current_user()
    state.update(shop_name=_snapshot_text(settings()["shop"], 300),
                 creator_name=_snapshot_text(user["name"], 80) if user else "",
                 creator_user_id=user["id"] if user else None)
    snapshot = {"state": state, "customer_name": _field("customer_name", 160),
                "shop_name": settings()["shop"], "creator_name": user["name"] if user else "",
                "creator_user_id": user["id"] if user else None}
    record_id = connection.execute("INSERT INTO square_payment_attempts(owner_key,cart_checkout_key,cart_revision,idempotency_key,reference_id,snapshot,environment,credential_hash,location_id,device_id,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,'UNKNOWN',?,?)",
        (owner, key, row["revision"], uuid.uuid4().hex, "montek-" + uuid.uuid4().hex,
         json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), config["environment"],
         credential_hash(config), config["location_id"], config["device_id"], now(), now())).lastrowid
    connection.commit()
    attempt = connection.execute("SELECT * FROM square_payment_attempts WHERE id=?", (record_id,)).fetchone()
    return _run_attempt(attempt)


@bp.get("/square/checkout/current")
def checkout_current():
    from .sales import _owner
    return jsonify(attempt=_public_attempt(_active(get_db(), _owner())))


@bp.post("/square/checkout/<int:attempt_id>/refresh")
def checkout_refresh(attempt_id):
    return _run_attempt(_owned_attempt(attempt_id))


@bp.post("/square/checkout/<int:attempt_id>/cancel")
def checkout_cancel(attempt_id):
    return _run_attempt(_owned_attempt(attempt_id), cancel=True)
