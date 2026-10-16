"""Administrator tools and disk-backed, coherent SQLite snapshots."""
import json
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, send_file, session, url_for

from .auth import can
from .db import get_db

bp = Blueprint("database", __name__)
COUNTS = (("repairs", "Appareils"), ("clients", "Clients"), ("tasks", "Tâches"),
          ("daily_templates", "Répétitions quotidiennes"), ("stock", "Articles en stock"),
          ("price_products", "Produits du catalogue"), ("sales_invoices", "Factures"), ("users", "Comptes de l’équipe"))
PHOTO_TABLES = ("repairs", "intakes", "repair_photos", "price_product_photos")
PHOTO_NAME = re.compile(r"[a-f0-9]{32}\.jpg\Z")


def _require_admin():
    from .auth import current_user
    from .owner_billing import has_private_billing_data
    if current_app.config.get("OWNER_BILLING_ENABLED") or has_private_billing_data():
        user = current_user()
        if user is None or user["role"] != "admin":
            abort(403, "La base contient une facturation d’éditeur réservée à son administrateur.")
    if not can("database.manage"):
        abort(403, "La gestion de la base est réservée à l’administrateur.")


def _utc_now():
    return datetime.now(timezone.utc)


def _photo_names(connection):
    names = set()
    for table in PHOTO_TABLES:
        for row in connection.execute(f"SELECT photo FROM {table} WHERE photo<>''"):
            name = row[0]
            if not isinstance(name, str) or not PHOTO_NAME.fullmatch(name):
                raise ValueError("Une référence de photo est invalide. Vérifiez la base avant de sauvegarder.")
            names.add(name)
    return sorted(names)


def database_status():
    connection = get_db()
    db_path = Path(current_app.config["DATABASE"])
    database_bytes = db_path.stat().st_size if db_path.is_file() else 0
    wal_path = Path(str(db_path)+"-wal")
    wal_bytes = wal_path.stat().st_size if wal_path.is_file() else 0
    return {"engine": "SQLite", "sqlite_version": sqlite3.sqlite_version,
            "schema_version": connection.execute("PRAGMA user_version").fetchone()[0],
            "journal_mode": connection.execute("PRAGMA journal_mode").fetchone()[0].upper(),
            "database_bytes": database_bytes, "wal_bytes": wal_bytes,
            "total_bytes": database_bytes+wal_bytes,
            "counts": [{"label": label, "count": connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]}
                       for table,label in COUNTS]}


@bp.get("/database")
def index():
    _require_admin()
    return render_template("database.html", title="Base de données", database=database_status(),
                           database_check=session.get("database_check"))


@bp.post("/database/check")
def check():
    _require_admin()
    try:
        integrity = [row[0] for row in get_db().execute("PRAGMA integrity_check")]
        relation_errors = len(get_db().execute("PRAGMA foreign_key_check").fetchall()) if integrity == ["ok"] else None
        ok = integrity == ["ok"] and relation_errors == 0
        result = {"ok": ok, "checked_at": _utc_now().isoformat(timespec="seconds"),
                  "relation_errors": relation_errors, "integrity_errors": 0 if integrity == ["ok"] else len(integrity)}
    except sqlite3.Error:
        result = {"ok": False, "checked_at": _utc_now().isoformat(timespec="seconds"),
                  "relation_errors": None, "integrity_errors": None}
    session["database_check"] = result
    flash("Base vérifiée : structure et liens valides." if result["ok"] else
          "Une anomalie a été détectée. Conservez une copie de la base avant toute intervention.",
          "success" if result["ok"] else "error")
    return redirect(url_for("database.index"))


def _build_archive(directory):
    directory = Path(directory)
    snapshot = directory/"montek.sqlite"
    moment = _utc_now()
    archive_path = directory/"sauvegarde.zip"
    with closing(sqlite3.connect(snapshot)) as destination:
        # Connection.backup includes committed WAL pages, unlike copying the
        # live .sqlite file. A separate connection reads the frozen snapshot.
        get_db().backup(destination, pages=128, sleep=0.05)
        destination.execute("DELETE FROM auth_attempts")
        destination.execute("DELETE FROM password_reset_tokens")
        destination.execute("DELETE FROM password_reset_attempts")
        destination.commit()
        destination.execute("PRAGMA journal_mode=DELETE")
        names = _photo_names(destination)
        schema_version = destination.execute("PRAGMA user_version").fetchone()[0]
        if destination.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("La copie de la base n’a pas pu être validée.")
    photo_root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    sources = []
    for name in names:
        source = photo_root/name
        if source.resolve().parent != photo_root or source.is_symlink() or not source.is_file():
            raise ValueError("Une photo référencée manque dans le stockage. La sauvegarde complète n’a pas été créée.")
        sources.append((name, source))
    metadata = {"format": "montek.sqlite-snapshot", "version": 1,
                "created_at": moment.isoformat(timespec="seconds"), "schema_version": schema_version,
                "database": "montek.sqlite", "photos": names, "accounts_included": True}
    instructions = ("MONTEK OS — sauvegarde complète de la base\n\n"
        "Cette archive contient les dossiers, les comptes avec leurs mots de passe hachés et les photos référencées.\n"
        "Conservez-la dans un emplacement privé. Les clés de session et certificats de caméra ne sont pas inclus.\n\n"
        "Pour remettre cette copie en service : arrêtez Montek OS, conservez l’ancien dossier instance,\n"
        "puis utilisez montek.sqlite et le dossier photos dans un nouveau dossier instance.\n"
        "Ne remplacez jamais la base pendant que le serveur tourne. Relancez puis connectez-vous avec votre compte.\n"
        "Pour une restauration depuis l’interface, utilisez la sauvegarde métier JSON dans les réglages.\n")
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.write(snapshot, "montek.sqlite")
        for name, source in sources:
            archive.write(source, "photos/"+name, compress_type=zipfile.ZIP_STORED)
        archive.writestr("sauvegarde.json", json.dumps(metadata, ensure_ascii=False, indent=2))
        archive.writestr("LIRE-MOI.txt", instructions)
    return archive_path, f"montek-base-{moment.strftime('%Y-%m-%d-%H%M%S')}.zip"


@bp.get("/database/download")
def download():
    _require_admin()
    temporary = tempfile.TemporaryDirectory(prefix="montek-base-")
    try:
        archive, name = _build_archive(temporary.name)
        response = send_file(archive, mimetype="application/zip", as_attachment=True,
                             download_name=name, conditional=False, etag=False)
        # Ensure Response.close closes the send_file handle before removing the
        # temporary directory, including when a download is interrupted.
        response.direct_passthrough = False
        response.call_on_close(temporary.cleanup)
        return response
    except (sqlite3.Error, OSError, ValueError) as error:
        temporary.cleanup()
        if isinstance(error, ValueError):
            raise
        raise ValueError("La sauvegarde complète n’a pas pu être créée. Réessayez après la fin des opérations en cours.") from error
