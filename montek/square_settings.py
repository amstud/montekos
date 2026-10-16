"""Private, atomic Square settings. Credentials never enter SQLite or templates."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from flask import current_app

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,255}")
DEFAULTS = {"environment": "sandbox", "enabled": False, "access_token": "",
            "location_id": "", "device_id": "", "device_name": ""}


def settings_path():
    # The database parent also makes temporary test applications fully isolated.
    return Path(current_app.config.get("SQUARE_SETTINGS_FILE") or
                Path(current_app.config["DATABASE"]).resolve().parent / "square-settings.json")


def read_settings():
    path = settings_path()
    if not path.exists():
        return dict(DEFAULTS)
    try:
        if path.is_symlink() or path.stat().st_size > 16384:
            raise ValueError()
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or set(value) != set(DEFAULTS):
            raise ValueError()
        if value["environment"] not in ("sandbox", "production") or type(value["enabled"]) is not bool:
            raise ValueError()
        token = value["access_token"]
        if not isinstance(token, str) or len(token) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError()
        for name in ("location_id", "device_id"):
            if not isinstance(value[name], str) or value[name] and not IDENTIFIER.fullmatch(value[name]):
                raise ValueError()
        if not isinstance(value["device_name"], str) or len(value["device_name"]) > 100 or any(ord(c) < 32 for c in value["device_name"]):
            raise ValueError()
        return value
    except (OSError, ValueError, TypeError):
        raise ValueError("Les réglages Square sont illisibles. Vérifiez le fichier privé de configuration.") from None


def write_settings(value):
    path = settings_path()
    if path.is_symlink():
        raise ValueError("Le fichier de configuration Square doit être un fichier local.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="square-settings-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def credential_hash(value):
    return hashlib.sha256((value["environment"] + "\0" + value["access_token"]).encode("utf-8")).hexdigest()


def public_settings(value=None):
    value = read_settings() if value is None else value
    return {name: value[name] for name in ("environment", "enabled", "location_id", "device_id", "device_name")} | {
        "token_saved": bool(value["access_token"]),
        "configured": bool(value["access_token"] and value["location_id"] and value["device_id"]),
    }
