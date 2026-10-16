"""Repair identifiers on QR labels are decimal strings, within SQLite's range."""
import re


MAX_REPAIR_ID = "9223372036854775807"


def normalize_repair_id(value):
    """Keep the full integer precision without accepting signs or exponent notation."""
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,200}", value):
        raise ValueError("Ce QR code n’appartient pas à Montek.")
    canonical = value.lstrip("0")
    if (not canonical or len(canonical) > len(MAX_REPAIR_ID)
            or (len(canonical) == len(MAX_REPAIR_ID) and canonical > MAX_REPAIR_ID)):
        raise ValueError("Ce QR code n’appartient pas à Montek.")
    return canonical


def parse_repair_id(value):
    return int(normalize_repair_id(value))
