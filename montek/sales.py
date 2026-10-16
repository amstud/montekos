"""Account-scoped retail carts and durable invoices; no payment processor is called."""
import json
import re
import sqlite3
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

from .auth import current_user, require_access
from .cash import DENOMINATIONS, cash_amounts, cash_snapshot, round_cash, validate_cash_snapshot
from .db import get_db, settings
from .i18n import ENGLISH, translate
from .price_scan import catalogue_tax_rates
from .services import amount, cents, now, rounded

bp = Blueprint("sales", __name__)
MAX_ITEMS = 40
MAX_QUANTITY = 999
MAX_TOTAL = 1000000000000
KEY = re.compile(r"[a-f0-9]{32}")
OWNER = re.compile(r"(?:user:[1-9][0-9]{0,18}|session:[a-f0-9]{32})")

ENGLISH.update({
    "Panier modifié dans une autre fenêtre. Vérifiez son contenu et réessayez.": "The cart changed in another window. Check its contents and try again.",
    "Ajoutez au moins un article au panier.": "Add at least one item to the cart.",
    "Le produit n’existe plus dans le catalogue.": "The product is no longer in the catalogue.",
    "Le panier peut contenir 40 articles différents au maximum.": "The cart can contain up to 40 different products.",
    "La quantité doit être comprise entre 1 et 999.": "Quantity must be between 1 and 999.",
    "Le rabais ne peut pas dépasser le sous-total des articles.": "The discount cannot exceed the items subtotal.",
    "Choisissez Carte ou Espèces.": "Choose Card or Cash.",
    "Factures": "Invoices", "Facture": "Invoice",
    "Montant du panier trop élevé.": "The cart amount is too high.",
    "Le panier est occupé. Réessayez dans un instant.": "The cart is busy. Try again in a moment.",
    "Cet article n’est pas dans le panier.": "This item is not in the cart.",
    "Référence de panier invalide.": "Invalid cart reference.",
    "Rabais invalide.": "Invalid discount.",
    "Montant invalide.": "Invalid amount.",
    "Texte invalide.": "Invalid text.",
    "Reconnectez-vous pour accéder au panier.": "Sign in again to access the cart.",
    "Montant reçu en espèces invalide.": "Invalid cash amount received.",
    "Le montant reçu ne couvre pas le montant à payer.": "The amount received does not cover the amount due.",
    "Le montant reçu en espèces doit être un multiple de 0,05 $.": "The cash amount received must be a multiple of $0.05.",
    "Indiquez les billets et pièces reçus, ou saisissez le montant reçu.": "Select the bills and coins received, or enter the amount received.",
})


def init_sales_schema(connection=None):
    connection = connection if connection is not None else get_db()
    connection.executescript(Path(__file__).with_name("sales_schema.sql").read_text(encoding="utf-8"))
    columns = {row[1] for row in connection.execute("PRAGMA table_info(sales_invoices)")}
    for name in ("cash_payable", "cash_received", "cash_change"):
        if name not in columns:
            connection.execute(f"ALTER TABLE sales_invoices ADD COLUMN {name} INTEGER CHECK({name} BETWEEN 0 AND 1000000000000)")
    if "cash_tender" not in columns:
        connection.execute("ALTER TABLE sales_invoices ADD COLUMN cash_tender TEXT NOT NULL DEFAULT ''")
    for name, definition in (("provider","TEXT NOT NULL DEFAULT 'manual' CHECK(provider IN ('manual','square'))"),
                             ("square_checkout_id","TEXT NOT NULL DEFAULT ''"),
                             ("square_payment_ids","TEXT NOT NULL DEFAULT '[]'"),
                             ("square_environment","TEXT NOT NULL DEFAULT '' CHECK(square_environment IN ('','sandbox','production'))")):
        if name not in columns:
            connection.execute(f"ALTER TABLE sales_invoices ADD COLUMN {name} {definition}")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS sales_square_checkout ON sales_invoices(square_checkout_id) WHERE provider='square'")
    connection.commit()


@bp.before_request
def sales_access():
    require_access("price.scan")


@bp.errorhandler(HTTPException)
def sales_http_error(error):
    if request.endpoint and request.endpoint.startswith("sales.cart_"):
        return jsonify(message=translate(error.description)), error.code
    return render_template("error.html", error=error, title="Une action est nécessaire"), error.code


@bp.after_request
def cart_auth_response(response):
    # The shared account/customer guard normally redirects HTML pages. API
    # callers need a machine-readable session failure, without login HTML.
    if request.endpoint and request.endpoint.startswith("sales.cart_") and 300 <= response.status_code < 400:
        response = jsonify(message=translate("Reconnectez-vous pour accéder au panier."))
        response.status_code = 401
    return response


def _owner():
    user = current_user()
    if user:
        return "user:" + str(user["id"])
    # AUTH_REQUIRED=False is used by local automated tests. A browser-specific
    # server draft still avoids sharing one cart across unrelated sessions.
    token = session.get("sales_cart_owner")
    if not isinstance(token, str) or not KEY.fullmatch(token):
        token = uuid.uuid4().hex
        session["sales_cart_owner"] = token
    return "session:" + token


def _rates():
    return {key + "_rate": format(value.normalize(), "f") for key, value in catalogue_tax_rates().items()}


def _empty():
    return {"items": [], "discount_type": "none", "discount_value": "0", "fee_value": "0", "fee_label": "", **_rates()}


def _load(connection, owner):
    connection.execute("""INSERT OR IGNORE INTO shopping_carts(owner_key,payload,revision,checkout_key,updated_at)
        VALUES(?,?,0,?,?)""", (owner, json.dumps(_empty()), uuid.uuid4().hex, now()))
    row = connection.execute("SELECT * FROM shopping_carts WHERE owner_key=?", (owner,)).fetchone()
    payload = json.loads(row["payload"])
    for item in payload["items"]:
        item.setdefault("line_id", "p" + str(item["product_id"]))
    return dict(row), payload


def _integer(value, minimum, maximum, message):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        raise ValueError(message)
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError(message)
    return value


def _field(name, maximum, default=""):
    value = request.form.get(name, default).strip()
    if len(value) > maximum or any(ord(ch) < 32 for ch in value):
        raise ValueError("Texte invalide.")
    return value


def _snapshot_text(value, maximum):
    # Existing catalogue/settings forms also accept whitespace. Normalize that
    # whitespace when taking a single-line snapshot, without mutating its source.
    return " ".join("".join(" " if ord(ch) < 32 else ch for ch in value).split())[:maximum]


def _decimal(value, maximum):
    if not isinstance(value, str) or len(value) > 30:
        raise ValueError("Montant invalide.")
    # Both decimal separators are accepted for French mobile keyboards.
    normalized = value.strip().replace(",", ".") or "0"
    # Do not accept exponent notation: formatting a tiny malicious exponent
    # could otherwise allocate an enormous decimal string on the server.
    if not re.fullmatch(r"(?:[0-9]{1,12}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})", normalized):
        raise ValueError("Montant invalide.")
    return amount(normalized, maximum)


def _money(value):
    return rounded(_decimal(value, Decimal("1000000")) * 100)


def _money_text(value):
    return format(Decimal(value) / 100, ".2f")


def _totals(items, discount_type, discount_value, fee, rates):
    subtotal = sum(item["unit_price"] * item["quantity"] for item in items)
    if subtotal > MAX_TOTAL:
        raise ValueError("Montant du panier trop élevé.")
    if discount_type == "none":
        discount = 0
    elif discount_type == "fixed":
        discount = _money(discount_value)
    elif discount_type == "percent":
        discount = rounded(Decimal(subtotal) * _decimal(discount_value, Decimal("100")) / 100)
    else:
        raise ValueError("Rabais invalide.")
    if not 0 <= discount <= subtotal:
        raise ValueError("Le rabais ne peut pas dépasser le sous-total des articles.")
    taxable = subtotal - discount + fee
    # Reserve room for both configurable taxes (each up to 100%) so a later
    # settings change never strands a draft that the client cannot even edit.
    if taxable > MAX_TOTAL // 3:
        raise ValueError("Montant du panier trop élevé.")
    tps_rate = amount(rates["tps"], Decimal("100"))
    tvq_rate = amount(rates["tvq"], Decimal("100"))
    tps = rounded(Decimal(taxable) * tps_rate / 100)
    tvq = rounded(Decimal(taxable) * tvq_rate / 100)
    total = taxable + tps + tvq
    if total > MAX_TOTAL:
        raise ValueError("Montant du panier trop élevé.")
    return {"subtotal": subtotal, "discount": discount, "fee": fee, "taxable": taxable,
            "tps": tps, "tvq": tvq, "total": total,
            "tps_rate": format(tps_rate, "f"), "tvq_rate": format(tvq_rate, "f")}


def _state(row, payload):
    items = [{**item, "line_total": item["unit_price"] * item["quantity"]} for item in payload["items"]]
    result = {"revision": row["revision"], "checkout_key": row["checkout_key"],
            **payload, "items": items,
            **_totals(items, payload["discount_type"], payload["discount_value"],
                      _money(payload["fee_value"]),
                      {"tps": payload["tps_rate"], "tvq": payload["tvq_rate"]})}
    result.update(cash_payable=round_cash(result["total"]),
                  cash_rounding=round_cash(result["total"]) - result["total"],
                  cash_denominations=list(DENOMINATIONS))
    return result


class StaleCart(ValueError):
    def __init__(self):
        super().__init__("Panier modifié dans une autre fenêtre. Vérifiez son contenu et réessayez.")


def _revision(row):
    value = _integer(request.form.get("revision", ""), 0, 2**63 - 1, "Référence de panier invalide.")
    if value != row["revision"]:
        raise StaleCart()


def _save(connection, owner, row, payload):
    # Every accepted change invalidates checkout pages carrying the old token.
    payload.update(_rates())
    updated = {**row, "revision": row["revision"] + 1, "checkout_key": uuid.uuid4().hex}
    state = _state(updated, payload)
    connection.execute("""UPDATE shopping_carts SET payload=?,revision=?,checkout_key=?,updated_at=?
        WHERE owner_key=?""", (json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        updated["revision"], updated["checkout_key"], now(), owner))
    return state


def _clamp_discount(payload):
    if payload["discount_type"] == "fixed":
        subtotal = sum(item["unit_price"] * item["quantity"] for item in payload["items"])
        if _money(payload["discount_value"]) > subtotal:
            payload["discount_value"] = _money_text(subtotal)


def _error(error, owner=None):
    get_db().rollback()
    result = {"message": translate(str(error))}
    code = 409 if isinstance(error, StaleCart) else 422
    if isinstance(error, StaleCart) and owner:
        row = get_db().execute("SELECT * FROM shopping_carts WHERE owner_key=?", (owner,)).fetchone()
        if row:
            result["state"] = _state(dict(row), json.loads(row["payload"]))
            from .square_terminal import cart_square_state
            result["state"].update(cart_square_state(get_db(),owner))
    return jsonify(result), code


def _mutate(operation):
    connection = get_db()
    owner = _owner()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row, payload = _load(connection, owner)
        _revision(row)
        from .square_terminal import assert_cart_unlocked,cart_square_state
        assert_cart_unlocked(connection,owner)
        operation(connection, payload)
        state = _save(connection, owner, row, payload)
        state.update(cart_square_state(connection,owner))
        connection.commit()
        return jsonify(state)
    except ValueError as error:
        return _error(error, owner)
    except sqlite3.OperationalError as error:
        connection.rollback()
        if "locked" not in str(error).lower() and "busy" not in str(error).lower():
            raise
        return jsonify(message=translate("Le panier est occupé. Réessayez dans un instant.")), 503


@bp.get("/prices/cart")
def cart_state():
    connection = get_db()
    owner = _owner()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row, payload = _load(connection, owner)
        from .square_terminal import cart_square_state
        square_state=cart_square_state(connection,owner)
        pending=(square_state.get("square_attempt") or {}).get("status") in {"UNKNOWN","PENDING","IN_PROGRESS","CANCEL_REQUESTED","VERIFYING"}
        if not pending and any(payload.get(key) != value for key, value in _rates().items()):
            state = _save(connection, owner, row, payload)
            square_state=cart_square_state(connection,owner)
        else:
            state = _state(row, payload)
        state.update(square_state)
        connection.commit()
        return jsonify(state)
    except ValueError as error:
        return _error(error, owner)
    except sqlite3.OperationalError as error:
        connection.rollback()
        if "locked" not in str(error).lower() and "busy" not in str(error).lower():
            raise
        return jsonify(message=translate("Le panier est occupé. Réessayez dans un instant.")), 503


@bp.post("/prices/cart/add")
def cart_add():
    def add(connection, payload):
        product_id = _integer(request.form.get("product_id", ""), 1, 2**63 - 1, "Référence de panier invalide.")
        quantity = _integer(request.form.get("quantity", "1"), 1, MAX_QUANTITY,
                            "La quantité doit être comprise entre 1 et 999.")
        product = connection.execute("SELECT * FROM price_products WHERE id=?", (product_id,)).fetchone()
        if not product:
            raise ValueError("Le produit n’existe plus dans le catalogue.")
        existing = next((item for item in payload["items"] if item["product_id"] == product_id), None)
        if existing:
            if existing["quantity"] + quantity > MAX_QUANTITY:
                raise ValueError("La quantité doit être comprise entre 1 et 999.")
            existing["quantity"] += quantity
        else:
            if len(payload["items"]) >= MAX_ITEMS:
                raise ValueError("Le panier peut contenir 40 articles différents au maximum.")
            payload["items"].append({"product_id": product_id, "line_id": "p" + str(product_id), "name": _snapshot_text(product["name"], 300), "sku": _snapshot_text(product["sku"], 100),
                                     "unit_price": product["price"], "quantity": quantity})
    return _mutate(add)


@bp.post("/prices/cart/custom")
def cart_custom():
    def add(connection, payload):
        name = _field("name", 300)
        if not name:
            raise ValueError("Indiquez le nom de l’article.")
        if len(payload["items"]) >= MAX_ITEMS:
            raise ValueError("Le panier peut contenir 40 articles différents au maximum.")
        if not request.form.get("unit_price", "").strip():
            raise ValueError("Indiquez le prix de l’article.")
        price = _money(request.form.get("unit_price", ""))
        quantity = _integer(request.form.get("quantity", "1"), 1, MAX_QUANTITY,
                            "La quantité doit être comprise entre 1 et 999.")
        payload["items"].append({"product_id": None, "line_id": "c" + uuid.uuid4().hex,
            "name": name, "sku": "", "unit_price": price, "quantity": quantity})
    return _mutate(add)


def _cart_line(payload):
    line_id = request.form.get("line_id", "")
    if line_id:
        if not re.fullmatch(r"(?:p[1-9][0-9]{0,18}|c[a-f0-9]{32})", line_id):
            raise ValueError("Référence de panier invalide.")
        return next((item for item in payload["items"] if item["line_id"] == line_id), None)
    product_id = _integer(request.form.get("product_id", ""), 1, 2**63 - 1, "Référence de panier invalide.")
    return next((item for item in payload["items"] if item["product_id"] == product_id), None)


@bp.post("/prices/cart/price")
def cart_price():
    def change(connection, payload):
        item = _cart_line(payload)
        if not item:
            raise ValueError("Cet article n’est pas dans le panier.")
        if not request.form.get("unit_price", "").strip():
            raise ValueError("Indiquez le prix de l’article.")
        item["unit_price"] = _money(request.form.get("unit_price", ""))
        _clamp_discount(payload)
    return _mutate(change)


@bp.post("/prices/cart/item")
def cart_item():
    def change(connection, payload):
        quantity = _integer(request.form.get("quantity", ""), 0, MAX_QUANTITY,
                            "La quantité doit être comprise entre 1 et 999.")
        item = _cart_line(payload)
        if not item:
            raise ValueError("Cet article n’est pas dans le panier.")
        if quantity:
            item["quantity"] = quantity
        else:
            payload["items"].remove(item)
        _clamp_discount(payload)
    return _mutate(change)


@bp.post("/prices/cart/adjust")
def cart_adjust():
    def adjust(connection, payload):
        kind = request.form.get("discount_type", "none")
        value = request.form.get("discount_value", "0")
        if kind == "none":
            value = "0"
        elif kind == "fixed":
            value = _money_text(_money(value))
        elif kind == "percent":
            value = format(_decimal(value, Decimal("100")), "f")
        else:
            raise ValueError("Rabais invalide.")
        payload.update(discount_type=kind, discount_value=value,
                       fee_value=_money_text(_money(request.form.get("fee_value", "0"))),
                       fee_label=_field("fee_label", 120))
    return _mutate(adjust)


def _payment_identifiers(value):
    if not isinstance(value,list) or not 1<=len(value)<=32 or any(
            not isinstance(item,str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,192}",item) for item in value) or len(set(value))!=len(value):
        raise ValueError("Références de paiement Square invalides.")
    return value


def validate_provider_snapshot(invoice):
    provider=invoice.get("provider")
    checkout=invoice.get("square_checkout_id")
    raw=invoice.get("square_payment_ids")
    if provider=="manual":
        if checkout!="" or raw!="[]" or invoice.get("square_environment")!="":
            raise ValueError("Références de paiement Square invalides.")
        return
    if provider!="square" or invoice.get("square_environment") not in ("sandbox","production") or invoice.get("payment_method")!="card" or not isinstance(checkout,str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,255}",checkout) or not isinstance(raw,str) or len(raw)>6500:
        raise ValueError("Références de paiement Square invalides.")
    try:
        ids=_payment_identifiers(json.loads(raw))
    except (ValueError,TypeError,RecursionError):
        raise ValueError("Références de paiement Square invalides.") from None
    if raw!=json.dumps(ids,separators=(",",":")):
        raise ValueError("Références de paiement Square invalides.")


def finalize_invoice(connection,owner,row,state,customer_name,payment_method="card",provider="manual",
                     square_checkout_id="",square_payment_ids=None,cash_fields=None,square_environment=""):
    """Finalize a validated snapshot inside the caller's SQLite write transaction."""
    if not connection.in_transaction:
        raise RuntimeError("Une transaction est nécessaire pour créer une facture.")
    key=row["checkout_key"]
    if not isinstance(key,str) or not KEY.fullmatch(key) or not isinstance(owner,str) or not OWNER.fullmatch(owner):
        raise ValueError("Référence de panier invalide.")
    saved=connection.execute("SELECT * FROM sales_invoices WHERE checkout_key=?",(key,)).fetchone()
    if saved:
        if saved["owner_key"]!=owner or saved["provider"]!=provider or (provider=="square" and saved["square_checkout_id"]!=square_checkout_id):
            raise StaleCart()
        return saved["id"]
    if not isinstance(customer_name,str) or len(customer_name)>160 or any(ord(ch)<32 for ch in customer_name):
        raise ValueError("Texte invalide.")
    if payment_method not in ("card","cash") or not isinstance(state,dict) or not isinstance(state.get("items"),list):
        raise ValueError("Choisissez Carte ou Espèces.")
    if payment_method=="cash" and cash_fields is None:
        raise ValueError("Indiquez les billets et pièces reçus, ou saisissez le montant reçu.")
    user=current_user()
    creator=state.get("creator_user_id",user["id"] if user else None)
    if creator is not None and (type(creator) is not int or not 1<=creator<=2**63-1):
        raise ValueError("Texte invalide.")
    if creator is not None and not connection.execute("SELECT 1 FROM users WHERE id=?",(creator,)).fetchone():
        creator=None
    fields={"checkout_key":key,"owner_key":owner,"creator_user_id":creator,
            "creator_name":_snapshot_text(state.get("creator_name",user["name"] if user else ""),80),
            "customer_name":customer_name,"shop_name":_snapshot_text(state.get("shop_name",settings()["shop"]),300),
            "created_at":now(),"payment_method":payment_method,
            "discount_type":state["discount_type"],"discount_value":state["discount_value"],
            "fee_label":state["fee_label"],"provider":provider,
            "square_checkout_id":square_checkout_id,
            "square_environment":square_environment,
            "square_payment_ids":json.dumps(square_payment_ids,separators=(",",":")) if square_payment_ids is not None else "[]",
            **(cash_fields if cash_fields is not None else {"cash_payable":None,"cash_received":None,"cash_change":None,"cash_tender":""}),
            **{name:state[name] for name in ("fee","subtotal","discount","taxable","tps","tvq","total","tps_rate","tvq_rate")}}
    lines=[{"id":index,"invoice_id":1,**{name:item[name] for name in ("product_id","name","sku","unit_price","quantity","line_total")}}
           for index,item in enumerate(state["items"],1)]
    validate_invoice_records([{"id":1,**fields}],lines)
    if provider=="square" and connection.execute("SELECT 1 FROM sales_invoices WHERE square_checkout_id=? AND provider='square'",(square_checkout_id,)).fetchone():
        raise ValueError("Ce paiement Square est déjà associé à une facture.")
    names=list(fields)
    invoice_id=connection.execute(f"INSERT INTO sales_invoices({','.join(names)}) VALUES({','.join('?' for _ in names)})",
                                  [fields[name] for name in names]).lastrowid
    for item in state["items"]:
        product_id=item["product_id"] if connection.execute("SELECT 1 FROM price_products WHERE id=?",(item["product_id"],)).fetchone() else None
        connection.execute("INSERT INTO sales_invoice_items(invoice_id,product_id,name,sku,unit_price,quantity,line_total) VALUES(?,?,?,?,?,?,?)",
                           (invoice_id,product_id,item["name"],item["sku"],item["unit_price"],item["quantity"],item["line_total"]))
    current=connection.execute("SELECT * FROM shopping_carts WHERE owner_key=?",(owner,)).fetchone()
    if current and current["checkout_key"]==key and current["revision"]==row["revision"]:
        _save(connection,owner,dict(current),_empty())
    return invoice_id


@bp.post("/prices/cart/checkout")
def cart_checkout():
    connection = get_db()
    owner = _owner()
    try:
        key = request.form.get("checkout_key", "")
        if not KEY.fullmatch(key):
            raise ValueError("Référence de panier invalide.")
        connection.execute("BEGIN IMMEDIATE")
        # Idempotent retries return the original invoice without clearing a new
        # cart. Cross-account token knowledge does not reveal another invoice.
        saved = connection.execute("SELECT * FROM sales_invoices WHERE checkout_key=?", (key,)).fetchone()
        if saved:
            if saved["owner_key"] != owner:
                raise StaleCart()
            connection.commit()
            return jsonify(invoice_url=url_for("sales.invoice", invoice_id=saved["id"]),
                           cash_amounts=cash_amounts(dict(saved)))
        row, payload = _load(connection, owner)
        _revision(row)
        if key != row["checkout_key"]:
            raise StaleCart()
        from .square_terminal import assert_cart_unlocked,should_use_square
        # A pending terminal payment owns this frozen cart. Even a changed tax
        # setting must not rotate its token before reconciliation clears it.
        assert_cart_unlocked(connection,owner)
        if any(payload.get(name) != value for name, value in _rates().items()):
            # Prices/taxes shown for this token must match the final invoice.
            # Publish the new reviewed state, then require an explicit retry.
            _save(connection, owner, row, payload)
            connection.commit()
            raise StaleCart()
        if not payload["items"]:
            raise ValueError("Ajoutez au moins un article au panier.")
        method = request.form.get("payment_method", "")
        if method not in ("card", "cash"):
            raise ValueError("Choisissez Carte ou Espèces.")
        if method=="card" and should_use_square():
            raise ValueError("Utilisez le paiement Square pour encaisser par carte.")
        customer_name = _field("customer_name", 160)
        state = _state(row, payload)
        cash_fields = (cash_snapshot(state["total"], request.form.get("cash_mode", ""),
                                     request.form.get("cash_tender", ""), request.form.get("cash_received", ""))
                       if method == "cash" else
                       {"cash_payable": None, "cash_received": None, "cash_change": None, "cash_tender": ""})
        invoice_id=finalize_invoice(connection,owner,row,state,customer_name,method,cash_fields=cash_fields)
        saved=connection.execute("SELECT * FROM sales_invoices WHERE id=?",(invoice_id,)).fetchone()
        connection.commit()
        return jsonify(invoice_url=url_for("sales.invoice", invoice_id=invoice_id),
                       cash_amounts=cash_amounts(dict(saved))), 201
    except ValueError as error:
        return _error(error, owner)
    except sqlite3.OperationalError as error:
        connection.rollback()
        if "locked" not in str(error).lower() and "busy" not in str(error).lower():
            raise
        return jsonify(message=translate("Le panier est occupé. Réessayez dans un instant.")), 503


@bp.get("/prices/invoices")
def invoices():
    try:
        page = _integer(request.args.get("page", "1"), 1, 2**63 - 1, "Référence de panier invalide.")
    except ValueError:
        abort(404)
    count = get_db().execute("SELECT COUNT(*) FROM sales_invoices").fetchone()[0]
    pages = max(1, (count + 49) // 50)
    if page > pages:
        abort(404)
    rows = [dict(row) for row in get_db().execute("SELECT * FROM sales_invoices ORDER BY id DESC LIMIT 50 OFFSET ?", ((page - 1) * 50,))]
    return render_template("sales_invoices.html", title="Factures", invoices=rows, page=page, pages=pages, total_count=count)


@bp.get("/prices/invoices/<int:invoice_id>")
def invoice(invoice_id):
    if not 1 <= invoice_id <= 2**63 - 1:
        abort(404)
    row = get_db().execute("SELECT * FROM sales_invoices WHERE id=?", (invoice_id,)).fetchone()
    if not row:
        abort(404)
    items = [dict(item) for item in get_db().execute("SELECT * FROM sales_invoice_items WHERE invoice_id=? ORDER BY id", (invoice_id,))]
    details = cash_amounts(dict(row))
    return render_template("sales_invoice.html", title=f"Facture #{invoice_id}", invoice=dict(row), items=items,
                           cash_rounding=details["rounding"] if details else 0,
                           cash_breakdown=details["breakdown"] if details else [])


def validate_invoice_records(invoices, items):
    """Validate exported snapshot arithmetic before any destructive restoration."""
    invalid = "Facture de sauvegarde invalide."
    if not isinstance(invoices, list) or not isinstance(items, list):
        raise ValueError(invalid)
    indexed = {}
    keys = set()
    remote_checkouts=set()
    remote_payments=set()
    for invoice in invoices:
        if not isinstance(invoice, dict) or type(invoice.get("id")) is not int or not 1 <= invoice["id"] <= 2**63 - 1 or invoice["id"] in indexed:
            raise ValueError(invalid)
        key = invoice.get("checkout_key")
        owner = invoice.get("owner_key")
        if not isinstance(key, str) or not KEY.fullmatch(key) or key in keys or not isinstance(owner, str) or not OWNER.fullmatch(owner):
            raise ValueError(invalid)
        if invoice.get("payment_method") not in ("card", "cash") or invoice.get("discount_type") not in ("none", "fixed", "percent"):
            raise ValueError(invalid)
        creator = invoice.get("creator_user_id")
        if creator is not None and (type(creator) is not int or not 1 <= creator <= 2**63 - 1):
            raise ValueError(invalid)
        if owner.startswith("user:") and int(owner[5:]) > 2**63 - 1:
            raise ValueError(invalid)
        for name, maximum in (("creator_name", 80), ("customer_name", 160), ("shop_name", 300), ("fee_label", 120)):
            value = invoice.get(name)
            if not isinstance(value, str) or len(value) > maximum or any(ord(ch) < 32 for ch in value):
                raise ValueError(invalid)
        if not invoice["shop_name"]:
            raise ValueError(invalid)
        try:
            timestamp = datetime.fromisoformat(invoice.get("created_at", ""))
            if timestamp.tzinfo is None:
                raise ValueError(invalid)
        except (ValueError, TypeError):
            raise ValueError(invalid) from None
        for name in ("subtotal", "discount", "fee", "taxable", "tps", "tvq", "total"):
            if type(invoice.get(name)) is not int or not 0 <= invoice[name] <= (100000000 if name == "fee" else MAX_TOTAL):
                raise ValueError(invalid)
        if not isinstance(invoice.get("discount_value"), str) or len(invoice["discount_value"]) > 30:
            raise ValueError(invalid)
        if invoice["discount_type"] == "none" and _decimal(invoice["discount_value"], Decimal("1000000")) != 0:
            raise ValueError(invalid)
        for name in ("tps_rate", "tvq_rate"):
            if not isinstance(invoice.get(name), str) or len(invoice[name]) > 30:
                raise ValueError(invalid)
            _decimal(invoice[name], Decimal("100"))
        indexed[invoice["id"]] = (invoice, [])
        validate_provider_snapshot(invoice)
        if invoice["provider"]=="square":
            if invoice["square_checkout_id"] in remote_checkouts:
                raise ValueError(invalid)
            ids=set(json.loads(invoice["square_payment_ids"]))
            if ids & remote_payments:
                raise ValueError(invalid)
            remote_checkouts.add(invoice["square_checkout_id"])
            remote_payments.update(ids)
        keys.add(key)
    item_ids = set()
    product_ids = {}
    for item in items:
        if not isinstance(item, dict) or type(item.get("id")) is not int or not 1 <= item["id"] <= 2**63 - 1 or item["id"] in item_ids:
            raise ValueError(invalid)
        if type(item.get("invoice_id")) is not int or item["invoice_id"] not in indexed:
            raise ValueError(invalid)
        for name, maximum in (("name", 300), ("sku", 100)):
            if not isinstance(item.get(name), str) or len(item[name]) > maximum or any(ord(ch) < 32 for ch in item[name]):
                raise ValueError(invalid)
        if not item["name"] or type(item.get("unit_price")) is not int or not 0 <= item["unit_price"] <= 100000000 or type(item.get("quantity")) is not int or not 1 <= item["quantity"] <= MAX_QUANTITY:
            raise ValueError(invalid)
        if type(item.get("line_total")) is not int or item["line_total"] != item["unit_price"] * item["quantity"]:
            raise ValueError(invalid)
        product_id = item.get("product_id")
        if product_id is not None:
            if type(product_id) is not int or not 1 <= product_id <= 2**63 - 1 or product_id in product_ids.setdefault(item["invoice_id"], set()):
                raise ValueError(invalid)
            product_ids[item["invoice_id"]].add(product_id)
        indexed[item["invoice_id"]][1].append(item)
        item_ids.add(item["id"])
    for invoice, lines in indexed.values():
        if not 1 <= len(lines) <= MAX_ITEMS:
            raise ValueError(invalid)
        calculated = _totals(lines, invoice["discount_type"], invoice["discount_value"], invoice["fee"],
                             {"tps": invoice["tps_rate"], "tvq": invoice["tvq_rate"]})
        if any(invoice[name] != calculated[name] for name in ("subtotal", "discount", "fee", "taxable", "tps", "tvq", "total")):
            raise ValueError(invalid)
        validate_cash_snapshot(invoice)
