"""Validation and presentation for explicit customer pickup contacts."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import current_app


CONTACT_KINDS = {"call_out": "Appel effectué", "call_in": "Appel reçu", "message": "Message envoyé", "plan": "Passage prévu"}
CHANNELS = {"sms": "SMS", "email": "E-mail", "other": "Autre"}


def workshop_zone():
    return ZoneInfo(current_app.config.get("WORKSHOP_TIMEZONE", "America/Toronto"))


def local_now():
    return datetime.now(workshop_zone()).replace(microsecond=0)


def local_stamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Choisissez une date et une heure valides.")
    try:
        stamp = datetime.fromisoformat(value)
        if not 1900 <= stamp.year <= 2100:
            raise ValueError()
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=workshop_zone())
        local = stamp.astimezone(workshop_zone())
        # A nonexistent local hour during the spring DST change cannot be
        # silently shifted to a different collection appointment.
        if local.astimezone(ZoneInfo("UTC")).astimezone(workshop_zone()).replace(tzinfo=None) != local.replace(tzinfo=None):
            raise ValueError()
        return local
    except (TypeError, ValueError):
        raise ValueError("Choisissez une date et une heure valides.") from None


def contact_values(form, repair):
    kind = str(form.get("kind", "")).strip()
    if kind not in CONTACT_KINDS:
        raise ValueError("Choisissez un type de suivi valide.")
    outcome = str(form.get("outcome", "answered")).strip() if kind == "call_out" else "answered" if kind == "call_in" else ""
    if kind == "call_out" and outcome not in ("answered", "unanswered"):
        raise ValueError("Choisissez le résultat de l’appel.")
    channel = str(form.get("channel", "sms")).strip() if kind == "message" else ""
    if kind == "message" and channel not in CHANNELS:
        raise ValueError("Choisissez le canal du message.")
    notes = str(form.get("notes", "")).strip()
    if len(notes) > 2000 or "\x00" in notes:
        raise ValueError("La note doit contenir au maximum 2 000 caractères.")
    moment = local_now()
    value = str(form.get("contact_at", "")).strip()
    contacted = local_stamp(value) if value else moment
    if contacted > moment + timedelta(minutes=1):
        raise ValueError("L’échange ne peut pas être daté dans le futur.")
    if repair["ready_at"] and contacted < local_stamp(repair["ready_at"]).replace(second=0, microsecond=0):
        raise ValueError("L’échange doit être daté après le passage au statut Prêt.")
    promised = str(form.get("promised_at", "")).strip()
    clear_promise = form.get("clear_promise") == "yes"
    if clear_promise and promised:
        raise ValueError("Retirez la date avant d’annuler le passage prévu.")
    if kind == "plan" and not promised and not clear_promise:
        raise ValueError("Indiquez le passage prévu ou confirmez son annulation.")
    if promised:
        promised = local_stamp(promised).isoformat(timespec="seconds")
    return {"kind": kind, "outcome": outcome, "channel": channel, "notes": notes,
            "promised_at": promised, "promise_updated": int(bool(promised) or clear_promise),
            "contact_at": contacted.isoformat(timespec="seconds"), "created_at": moment.isoformat(timespec="seconds")}


def validate_contact_record(record):
    """Validate backups as strictly as contacts entered through the workshop."""
    kind = record["kind"]
    if kind not in CONTACT_KINDS or record["promise_updated"] not in (0, 1):
        raise ValueError("Suivi client invalide.")
    if kind in ("call_out", "call_in"):
        if record["outcome"] not in (("answered", "unanswered") if kind == "call_out" else ("answered",)) or record["channel"]:
            raise ValueError("Résultat d’appel invalide.")
    elif record["outcome"] or (kind == "message" and record["channel"] not in CHANNELS) or (kind == "plan" and record["channel"]):
        raise ValueError("Message ou passage invalide.")
    if len(record["notes"]) > 2000 or len(record["created_by"]) > 300 or "\x00" in record["notes"]:
        raise ValueError("Note de suivi invalide.")
    local_stamp(record["contact_at"])
    local_stamp(record["created_at"])
    if record["promised_at"]:
        local_stamp(record["promised_at"])
        if not record["promise_updated"]:
            raise ValueError("Passage prévu invalide.")
    if kind == "plan" and not record["promise_updated"]:
        raise ValueError("Passage prévu invalide.")


def contact_description(contact):
    label = CONTACT_KINDS[contact["kind"]]
    if contact["outcome"] == "unanswered":
        label += " · sans réponse"
    if contact["channel"]:
        label += " · " + CHANNELS[contact["channel"]]
    if contact["kind"] == "plan" and not contact["promised_at"]:
        label = "Passage annulé"
    return label
