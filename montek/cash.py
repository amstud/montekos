"""Canadian cash tender and change, computed entirely in integer cents."""
import json
import re
from decimal import Decimal

DENOMINATIONS = (10000, 5000, 2000, 1000, 500, 200, 100, 25, 10, 5)
MAX_CASH = 1000000000000
MAX_COUNT = 999
INVALID = "Montant reçu en espèces invalide."
INSUFFICIENT = "Le montant reçu ne couvre pas le montant à payer."


def _integer(value, maximum=MAX_CASH):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(INVALID)
    return value


def round_cash(total):
    """Round the final tax-inclusive amount to the nearest five cents."""
    return ((_integer(total) + 2) // 5) * 5


def change_breakdown(change):
    """Suggest the smallest number of currently used Canadian bills/coins."""
    remaining = _integer(change)
    if remaining % 5:
        raise ValueError(INVALID)
    result = []
    for value in DENOMINATIONS:
        count, remaining = divmod(remaining, value)
        if count:
            result.append({"value": value, "count": count,
                           "kind": "bill" if value >= 500 else "coin"})
    return result


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(INVALID)
        result[key] = value
    return result


def _tender(text):
    if not isinstance(text, str) or not text or len(text) > 1000:
        raise ValueError(INVALID)
    try:
        counts = json.loads(text, object_pairs_hook=_object)
    except (ValueError, TypeError, RecursionError):
        raise ValueError(INVALID) from None
    if not isinstance(counts, dict) or any(key not in {str(value) for value in DENOMINATIONS} for key in counts):
        raise ValueError(INVALID)
    for count in counts.values():
        _integer(count, MAX_COUNT)
    normalized = {str(value): counts[str(value)] for value in DENOMINATIONS if counts.get(str(value), 0)}
    received = sum(int(value) * count for value, count in normalized.items())
    _integer(received)
    return received, json.dumps(normalized, separators=(",", ":"))


def _amount(text):
    if not isinstance(text, str) or len(text) > 30:
        raise ValueError(INVALID)
    normalized = text.strip().replace(",", ".")
    if not re.fullmatch(r"(?:[0-9]{1,11}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", normalized):
        raise ValueError(INVALID)
    received = int(Decimal(normalized) * 100)
    _integer(received)
    if received % 5:
        raise ValueError("Le montant reçu en espèces doit être un multiple de 0,05 $.")
    return received


def cash_snapshot(total, mode, tender="", received=""):
    """Validate a checkout request and return a durable, server-owned snapshot."""
    payable = round_cash(total)
    if mode == "counts":
        received, tender = _tender(tender)
    elif mode == "amount":
        received, tender = _amount(received), ""
    else:
        raise ValueError("Indiquez les billets et pièces reçus, ou saisissez le montant reçu.")
    if received < payable:
        raise ValueError(INSUFFICIENT)
    return {"cash_payable": payable, "cash_received": received,
            "cash_change": received - payable, "cash_tender": tender}


def cash_amounts(invoice):
    """Return receipt/API details; legacy cash invoices have no invented tender."""
    if invoice.get("cash_payable") is None:
        return None
    return {"payable": invoice["cash_payable"], "received": invoice["cash_received"],
            "change": invoice["cash_change"], "rounding": invoice["cash_payable"] - invoice["total"],
            "breakdown": change_breakdown(invoice["cash_change"])}


def validate_cash_snapshot(invoice):
    """Reject altered cash arithmetic before restoring a historical invoice."""
    values = [invoice.get(name) for name in ("cash_payable", "cash_received", "cash_change")]
    tender = invoice.get("cash_tender", "")
    if not isinstance(tender, str) or len(tender) > 1000:
        raise ValueError(INVALID)
    # Older invoices recorded the method only. A card invoice must never carry
    # cash tender, and missing fields on a legacy cash invoice remain unknown.
    if all(value is None for value in values) and tender == "":
        return
    if invoice.get("payment_method") != "cash":
        raise ValueError(INVALID)
    payable, received, change = (_integer(value) for value in values)
    if payable != round_cash(invoice["total"]) or received % 5 or received < payable or change != received - payable:
        raise ValueError(INVALID)
    if tender:
        counted, canonical = _tender(tender)
        if counted != received or tender != canonical:
            raise ValueError(INVALID)
