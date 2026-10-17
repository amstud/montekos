"""Local workshop accounts. Customers continue using their isolated intake session."""
import hashlib
import ipaddress
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .i18n import ENGLISH
from .auth_i18n import AUTH_ENGLISH

ENGLISH.update(AUTH_ENGLISH)

bp = Blueprint("auth", __name__)


@bp.after_request
def account_private_headers(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


ROLE_LABELS = {"admin": "Administrateur", "manager": "Manager", "front_desk": "Accueil / réception", "technician": "Technicien"}
PASSWORD_METHOD = "scrypt:16384:8:1"
WORK_PERMISSIONS = {"workshop.view", "repairs.work", "clients.view", "tasks.work", "daily.view", "daily.check",
                    "inventory.view", "account.self", "quotes.manage"}
FRONT_DESK_PERMISSIONS = WORK_PERMISSIONS | {"repairs.create", "repairs.edit", "clients.manage", "tasks.manage",
    "daily.manage", "inventory.manage", "price.scan", "reports.view", "settings", "billing.manage"}
ROLE_PERMISSIONS = {
    "admin": {"*"},
    "manager": FRONT_DESK_PERMISSIONS | {"accounts.manage", "repairs.delete"},
    "front_desk": FRONT_DESK_PERMISSIONS,
    "technician": WORK_PERMISSIONS,
}
PUBLIC_ENDPOINTS = {"static", "core.camera_setup", "core.camera_certificate", "core.session_state",
                    "core.login", "auth.login", "auth.setup", "auth.forgot", "auth.reset"}
_dummy_hash = None


def init_auth_schema(connection):
    connection.executescript(Path(__file__).with_name("auth_schema.sql").read_text(encoding="utf-8"))
    # Rebuild only the role constraint; account IDs, hashes, revocations and all
    # child references stay intact. SQLite cannot alter a CHECK in place.
    definition = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()[0]
    if "front_desk" not in definition:
        connection.commit()
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        connection.execute("PRAGMA foreign_keys=OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DROP TRIGGER IF EXISTS users_two_roles_insert")
            connection.execute("DROP TRIGGER IF EXISTS users_two_roles_update")
            connection.execute("""CREATE TABLE users_v022 (
                id INTEGER PRIMARY KEY,name TEXT NOT NULL,username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                email TEXT NOT NULL DEFAULT '' COLLATE NOCASE,password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','manager','front_desk','technician')),
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),auth_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""")
            connection.execute("INSERT INTO users_v022 SELECT id,name,username,email,password_hash,role,active,auth_version,created_at,updated_at FROM users")
            connection.execute("DROP TABLE users")
            connection.execute("ALTER TABLE users_v022 RENAME TO users")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute(f"PRAGMA foreign_keys={int(foreign_keys)}")
    connection.execute("DROP TRIGGER IF EXISTS users_two_roles_insert")
    connection.execute("DROP TRIGGER IF EXISTS users_two_roles_update")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users(email) WHERE email<>''")
    if 'ui_language' not in {row[1] for row in connection.execute('PRAGMA table_info(users)')}:
        connection.execute("ALTER TABLE users ADD COLUMN ui_language TEXT NOT NULL DEFAULT '' CHECK(ui_language IN ('','fr','en'))")
    connection.commit()


def init_default_accounts(connection):
    """Provision once per workshop, without resetting passwords on later starts."""
    if current_app.config.get("SKIP_DEFAULT_ACCOUNTS") or (current_app.testing and not current_app.config.get("DEFAULT_ACCOUNTS")):
        return
    now = _now()
    connection.execute("BEGIN IMMEDIATE")
    try:
        user = connection.execute("SELECT * FROM users WHERE username='admin' COLLATE NOCASE").fetchone()
        upgraded = connection.execute("SELECT 1 FROM auth_meta WHERE key='default_admin_v013'").fetchone()
        if not user:
            connection.execute("""INSERT INTO users(name,username,email,password_hash,role,active,created_at,updated_at)
                VALUES('admin','admin','',?,'admin',1,?,?)""", (generate_password_hash("3416", method=PASSWORD_METHOD), now, now))
        elif not upgraded:
            connection.execute("""UPDATE users SET role='admin',active=1,password_hash=?,
                auth_version=auth_version+1,updated_at=? WHERE id=?""", (generate_password_hash("3416", method=PASSWORD_METHOD), now, user["id"]))
            connection.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (user["id"],))
        elif user["role"] != "admin" or not user["active"]:
            connection.execute("UPDATE users SET role='admin',active=1,auth_version=auth_version+1,updated_at=? WHERE id=?", (now, user["id"]))
        connection.execute("INSERT OR IGNORE INTO auth_meta(key,value) VALUES('default_admin_v013','1')")
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def auth_required():
    if current_app.config.get("AUTH_REQUIRED", True) or current_app.config.get("OWNER_BILLING_ENABLED"):
        return True
    # A legacy open workshop must never expose operator data or let visitors
    # create an administrator to access it. Retain protection after disabling
    # the operator feature when its records are still in the database.
    from .owner_billing import has_private_billing_data
    return has_private_billing_data()


def current_user():
    """Never trust a role saved in the browser cookie; revocations apply next request."""
    if not hasattr(g, "account_user"):
        account_id = session.get("user_id")
        version = session.get("auth_version")
        row = get_db().execute("SELECT * FROM users WHERE id=? AND active=1", (account_id,)).fetchone() if isinstance(account_id, int) else None
        g.account_user = row if row and row["auth_version"] == version else None
        if not g.account_user:
            session.pop("user_id", None)
            session.pop("auth_version", None)
    return g.account_user


def can(permission):
    if not auth_required():
        return True
    user = current_user()
    permissions = ROLE_PERMISSIONS.get(user["role"], set()) if user else set()
    return "*" in permissions or permission in permissions


def endpoint_permission(endpoint, method=None):
    method = method or request.method
    if endpoint and endpoint.startswith("owner_billing."):
        return "accounts.admin"
    if endpoint in {"repairs.reception", "intake.index", "intake.complete", "intake.form", "intake.review", "intake.assign"}:
        return "repairs.create"
    if endpoint == "intake.start":
        return "repairs.work" if request.form.get("kind") == "exit" else "repairs.create"
    if endpoint and endpoint.startswith("database."):
        return "database.manage"
    if endpoint in {"operations.database", "operations.database_check", "operations.database_download"}:
        return "database.manage"
    if endpoint in {"operations.preferences", "operations.backup", "operations.restore"}:
        return "settings" if endpoint == "operations.preferences" else "database.manage"
    if endpoint in {"auth.mail_settings", "auth.mail_check"}:
        return "accounts.admin"
    if endpoint and endpoint.startswith("auth."):
        return "account.self" if endpoint in {"auth.password", "auth.logout", "auth.language"} else "accounts.manage"
    if endpoint and endpoint.startswith("operations."):
        return "reports.view"
    if endpoint in {"daily.create", "daily.edit", "daily.archive"}:
        return "daily.manage"
    if endpoint and endpoint.startswith("daily."):
        return "daily.check"
    if endpoint and endpoint.startswith("inventory."):
        return "inventory.view" if method in {"GET", "HEAD"} else "inventory.manage"
    if endpoint and endpoint.startswith("square_terminal."):
        return "price.scan" if endpoint in {"square_terminal.checkout", "square_terminal.checkout_refresh", "square_terminal.checkout_cancel", "square_terminal.checkout_current"} else "accounts.admin"
    if endpoint and endpoint.startswith(("price_scan.","sales.")):
        return "price.scan"
    if endpoint == 'repair_billing.estimate':
        return 'quotes.manage'
    if endpoint and endpoint.startswith("repair_billing."):
        return "billing.manage"
    if endpoint in {"people.clients", "people.client"}:
        return "clients.view" if method in {"GET", "HEAD"} else "clients.manage"
    if endpoint and endpoint.startswith("people."):
        return "tasks.work"
    if endpoint in {"repairs.delete", "repairs.delete_repair"}:
        return "repairs.delete"
    if endpoint == "repairs.signatures":
        exit_only = request.form.get("kind") == "exit" and not any(key.startswith("acceptance") for key in request.form)
        return "repairs.work" if method in {"GET", "HEAD"} or exit_only else "repairs.edit"
    if endpoint in {"repairs.item", "repairs.remove", "repairs.approve", "repair_billing.estimate"}:
        return "quotes.manage"
    if endpoint == 'repairs.change_priority':
        return 'repairs.work'
    if endpoint in {"repairs.update", "repairs.change_price", "repairs.change_due"}:
        return "repairs.edit"
    if endpoint and (endpoint.startswith("repairs.") or endpoint.startswith("intake.") or endpoint.startswith("receipts.")):
        return "repairs.work"
    return "workshop.view"


def has_accounts():
    return get_db().execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def local_setup():
    if request.environ.get("montek.private_proxy"):
        return False
    try:
        address = ipaddress.ip_address(request.remote_addr or "")
        return address.is_loopback or bool(address.version == 6 and address.ipv4_mapped and address.ipv4_mapped.is_loopback)
    except ValueError:
        return False


def request_guard():
    """Call after customer isolation and CSRF validation, before the legacy LAN PIN."""
    if not auth_required() or request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if not current_user():
        target = "auth.login" if has_accounts() else "auth.setup"
        return redirect(url_for(target, next=_safe_next(request.full_path)))
    if not can(endpoint_permission(request.endpoint)):
        abort(403, "Cette fonction est réservée à un autre rôle de l’équipe.")
    return None


def require_access(permission):
    if not can(permission):
        abort(403, "Cette fonction est réservée à un autre rôle de l’équipe.")


def _safe_next(value):
    if not isinstance(value, str) or len(value) > 1000 or "\\" in value or any(ord(c) < 32 for c in value):
        return "/"
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return "/"
    if parsed.path.startswith("/account/") or parsed.path == "/login":
        return "/"
    return value.rstrip("?")


def _password(value):
    if not isinstance(value, str) or len(value) < 10 or len(value) > 128:
        raise ValueError("Le mot de passe doit contenir entre 10 et 128 caractères.")
    return value


def _fields(data, require_email=False):
    name = data.get("name", "").strip()
    username = data.get("username", "").strip().lower()
    email = data.get("email", "").strip().lower()
    role = data.get("role", "technician")
    if not name or len(name) > 80:
        raise ValueError("Renseignez un nom de 80 caractères maximum.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", username):
        raise ValueError("L’identifiant doit contenir de 3 à 64 lettres, chiffres, points, tirets ou traits de soulignement.")
    if email and (len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)):
        raise ValueError("L’adresse courriel est invalide.")
    if require_email and not email:
        raise ValueError("Renseignez un courriel pour permettre la récupération du mot de passe.")
    if role not in ROLE_LABELS:
        raise ValueError("Choisissez un rôle valide.")
    return name, username, email, role


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _sign_in(user):
    session.clear()
    session["user_id"] = user["id"]
    session["auth_version"] = user["auth_version"]
    session["csrf_token"] = secrets.token_hex(32)
    g.account_user = user


def _challenges(identifier):
    # Persist only hashed rate-limit keys, not submitted account names.
    values = ("ip:" + (request.remote_addr or "unknown"), "login:" + identifier.casefold())
    return tuple(hashlib.sha256(value.encode()).hexdigest() for value in values)


def _locked(challenges, now):
    rows = get_db().execute("SELECT failures,first_at FROM auth_attempts WHERE challenge IN (?,?)", challenges).fetchall()
    return any(row["failures"] >= 8 and now - row["first_at"] < 600 for row in rows)


def _failed(challenges, now):
    connection = get_db()
    connection.execute("DELETE FROM auth_attempts WHERE first_at<?", (now - 600,))
    for key in challenges:
        connection.execute("""INSERT INTO auth_attempts(challenge,failures,first_at) VALUES(?,1,?)
            ON CONFLICT(challenge) DO UPDATE SET failures=failures+1""", (key, now))
    connection.commit()


def _check_password(encoded, password):
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = generate_password_hash(secrets.token_urlsafe(32), method=PASSWORD_METHOD)
    try:
        return check_password_hash(encoded or _dummy_hash, password)
    except (ValueError, TypeError):
        return False


@bp.route("/account/setup", methods=["GET", "POST"])
def setup():
    if has_accounts():
        return redirect(url_for("auth.login"))
    if not local_setup():
        return render_template("auth_wait.html", title="Configuration de l’atelier"), 403
    error = None
    if request.method == "POST":
        try:
            name, username, email, _ = _fields({**request.form, "role": "admin"})
            password = _password(request.form.get("password", ""))
            if password != request.form.get("password_confirm", ""):
                raise ValueError("Les deux mots de passe doivent être identiques.")
            encoded = generate_password_hash(password, method=PASSWORD_METHOD)
            connection = get_db()
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                connection.rollback()
                return redirect(url_for("auth.login"))
            now = _now()
            account_id = connection.execute("""INSERT INTO users(name,username,email,password_hash,role,created_at,updated_at)
                VALUES(?,?,?,?, 'admin',?,?)""", (name, username, email, encoded, now, now)).lastrowid
            connection.commit()
            _sign_in(connection.execute("SELECT * FROM users WHERE id=?", (account_id,)).fetchone())
            flash("Votre compte administrateur est créé. Ajoutez ensuite les membres de l’équipe.", "success")
            return redirect(url_for("auth.accounts"))
        except ValueError as exc:
            get_db().rollback()
            error = str(exc)
        except sqlite3.IntegrityError:
            get_db().rollback()
            error = "Cet identifiant ou ce courriel est déjà utilisé."
    return render_template("auth_setup.html", title="Créer l’administrateur", error=error), 422 if error else 200


@bp.route("/account/login", methods=["GET", "POST"])
def login():
    if not has_accounts():
        return redirect(url_for("auth.setup")) if local_setup() else (render_template("auth_wait.html", title="Configuration de l’atelier"), 403)
    if current_user() and not session.get("customer_mode"):
        return redirect(url_for("core.dashboard"))
    error = None
    next_url = _safe_next(request.form.get("next", request.args.get("next", "/")))
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip().lower()[:254]
        password = request.form.get("password", "")
        now = int(time.time())
        challenges = _challenges(identifier)
        if _locked(challenges, now):
            return render_template("auth_login.html", title="Connexion", error="Trop de tentatives. Réessayez dans 10 minutes.", next_url=next_url), 429
        user = get_db().execute("SELECT * FROM users WHERE username=? COLLATE NOCASE OR (email<>'' AND email=? COLLATE NOCASE)", (identifier, identifier)).fetchone()
        valid = _check_password(user["password_hash"] if user and user["active"] else None, password[:128])
        if valid and len(password) <= 128 and user and user["active"]:
            get_db().execute("DELETE FROM auth_attempts WHERE challenge IN (?,?)", challenges)
            get_db().commit()
            _sign_in(user)
            return redirect(next_url)
        _failed(challenges, now)
        error = "Identifiant ou mot de passe incorrect."
    return render_template("auth_login.html", title="Connexion", error=error, next_url=next_url), 401 if error else 200


@bp.post("/account/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


def _accounts_page(error=None, status=200):
    users = get_db().execute("SELECT id,name,username,email,role,active,created_at,updated_at FROM users ORDER BY active DESC,name COLLATE NOCASE,id").fetchall()
    actor = current_user()
    assignable_roles = ROLE_LABELS if not auth_required() or (actor and actor["role"] == "admin") else {key: ROLE_LABELS[key] for key in ("manager", "front_desk", "technician")}
    editable_ids = {user["id"] for user in users if not auth_required() or (actor and actor["role"] == "admin") or user["role"] != "admin"}
    return render_template("accounts.html", title="Équipe", accounts=users, roles=ROLE_LABELS,
                           assignable_roles=assignable_roles, editable_account_ids=editable_ids, error=error,
                           mail_ready=_mail_ready(_mail_config())), status


def _require_account_target(role, target=None):
    actor = current_user()
    if not auth_required() or actor and actor["role"] == "admin":
        return
    if not actor or actor["role"] != "manager" or role not in {"manager", "front_desk", "technician"} or target and target["role"] == "admin":
        abort(403, "Seul un administrateur peut gérer ce compte ou attribuer ce rôle.")


@bp.route("/accounts", methods=["GET", "POST"])
def accounts():
    require_access("accounts.manage")
    if request.method == "POST":
        try:
            name, username, email, role = _fields(request.form, require_email=True)
            _require_account_target(role)
            encoded = generate_password_hash(_password(request.form.get("password", "")), method=PASSWORD_METHOD)
            now = _now()
            get_db().execute("INSERT INTO users(name,username,email,password_hash,role,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (name, username, email, encoded, role, now, now))
            get_db().commit()
            flash("Le compte a été créé.", "success")
            return redirect(url_for("auth.accounts"))
        except ValueError as exc:
            get_db().rollback()
            return _accounts_page(str(exc), 422)
        except sqlite3.IntegrityError:
            get_db().rollback()
            return _accounts_page("Cet identifiant ou ce courriel est déjà utilisé.", 422)
    return _accounts_page()


@bp.post("/accounts/<int:user_id>/edit")
def edit(user_id):
    require_access("accounts.manage")
    connection = get_db()
    try:
        name, username, email, role = _fields(request.form)
        active = int(request.form.get("active", "0") == "1")
        password = request.form.get("password", "")
        encoded = generate_password_hash(_password(password), method=PASSWORD_METHOD) if password else None
        connection.execute("BEGIN IMMEDIATE")
        user = connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            abort(404)
        _require_account_target(role, user)
        if user["username"].casefold() == "admin" and (username != "admin" or role != "admin" or not active):
            raise ValueError("Le compte admin doit rester administrateur et actif avec cet identifiant.")
        if user["username"].casefold() != "admin" and not email:
            raise ValueError("Renseignez un courriel pour permettre la récupération du mot de passe.")
        if user["role"] == "admin" and user["active"] and (role != "admin" or not active):
            remaining = connection.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (user_id,)).fetchone()[0]
            if not remaining:
                raise ValueError("Conservez au moins un administrateur actif.")
        # A role change, deactivation or reset revokes every existing session.
        revoke = int(user["role"] != role or user["active"] != active or bool(encoded))
        connection.execute("""UPDATE users SET name=?,username=?,email=?,role=?,active=?,password_hash=?,
            auth_version=auth_version+?,updated_at=? WHERE id=?""", (name, username, email, role, active, encoded or user["password_hash"], revoke, _now(), user_id))
        if revoke or email != user["email"]:
            connection.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (user_id,))
        connection.commit()
        if user_id == session.get("user_id") and revoke:
            session.clear()
            flash("Votre compte a changé. Connectez-vous à nouveau.", "success")
            return redirect(url_for("auth.login"))
        flash("Le compte a été mis à jour.", "success")
        return redirect(url_for("auth.accounts"))
    except ValueError as exc:
        connection.rollback()
        return _accounts_page(str(exc), 422)
    except sqlite3.IntegrityError:
        connection.rollback()
        return _accounts_page("Cet identifiant ou ce courriel est déjà utilisé.", 422)


@bp.post('/account/language')
def language():
    require_access('account.self')
    user = current_user()
    if not user:
        return redirect(url_for('auth.login'))
    value = request.form.get('ui_language', '')
    if value not in ('', 'fr', 'en'):
        raise ValueError('Langue invalide.')
    with get_db():
        get_db().execute('UPDATE users SET ui_language=?,updated_at=? WHERE id=?', (value, _now(), user['id']))
    flash('Langue du compte enregistrée.', 'success')
    return redirect(url_for('auth.password'))


@bp.route("/account/password", methods=["GET", "POST"])
def password():
    require_access("account.self")
    error = None
    user = current_user()
    if not user:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        try:
            previous = request.form.get("current_password", "")
            if len(previous) > 128 or not _check_password(user["password_hash"], previous):
                raise ValueError("Le mot de passe actuel est incorrect.")
            new_password = _password(request.form.get("password", ""))
            if new_password != request.form.get("password_confirm", ""):
                raise ValueError("Les deux mots de passe doivent être identiques.")
            encoded = generate_password_hash(new_password, method=PASSWORD_METHOD)
            get_db().execute("UPDATE users SET password_hash=?,auth_version=auth_version+1,updated_at=? WHERE id=?", (encoded, _now(), user["id"]))
            get_db().execute("DELETE FROM password_reset_tokens WHERE user_id=?", (user["id"],))
            get_db().commit()
            _sign_in(get_db().execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())
            flash("Votre mot de passe a été modifié.", "success")
            return redirect(url_for("core.dashboard"))
        except ValueError as exc:
            error = str(exc)
    return render_template("account_password.html", title="Mon compte", error=error), 422 if error else 200


MAIL_DEFAULTS = {"host": "smtp.gmail.com", "port": "587", "security": "starttls",
                 "username": "", "password": "", "sender": "", "public_url": ""}
MAIL_ENV = {"host": "MONTEK_SMTP_HOST", "port": "MONTEK_SMTP_PORT", "security": "MONTEK_SMTP_SECURITY",
            "username": "MONTEK_SMTP_USERNAME", "password": "MONTEK_SMTP_PASSWORD", "sender": "MONTEK_SMTP_FROM",
            "public_url": "MONTEK_PUBLIC_URL"}
RESET_MESSAGE = "Si un compte actif correspond à ce courriel, la demande de réinitialisation sera traitée. Vérifiez votre boîte de réception."


def _mail_path():
    # Separate from the database so snapshots never contain the mail credential.
    return Path(current_app.config["DATABASE"]).resolve().parent / "mail-settings.json"


def _mail_config():
    values = dict(MAIL_DEFAULTS)
    try:
        saved = json.loads(_mail_path().read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            values.update({key: str(saved[key]) for key in MAIL_DEFAULTS if key in saved})
    except (OSError, ValueError):
        pass
    values.update(current_app.config.get("MAIL_SETTINGS", {}))
    values.update({key: os.environ[name] for key, name in MAIL_ENV.items() if name in os.environ})
    return values


def _valid_mail_config(values):
    values = {key: str(values.get(key, "")).strip() for key in MAIL_DEFAULTS}
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", values["host"]) or ".." in values["host"]:
        raise ValueError("Renseignez un serveur de courriel valide.")
    try:
        if not 1 <= int(values["port"]) <= 65535:
            raise ValueError()
    except ValueError:
        raise ValueError("Le port doit être compris entre 1 et 65535.") from None
    if values["security"] not in {"starttls", "ssl"}:
        raise ValueError("Choisissez une connexion TLS sécurisée.")
    for key in ("username", "sender"):
        if len(values[key]) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", values[key]):
            raise ValueError("Renseignez une adresse courriel pour l’envoi.")
    if not values["password"] or len(values["password"]) > 512:
        raise ValueError("Renseignez le mot de passe d’application du compte courriel.")
    if values["host"].lower() == "smtp.gmail.com":
        values["password"] = values["password"].replace(" ", "")
    parsed = urlsplit(values["public_url"])
    if (len(values["public_url"]) > 500 or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
            or any(char.isspace() or ord(char) < 33 for char in values["public_url"]) or "\\" in values["public_url"]):
        raise ValueError("Renseignez l’adresse HTTPS de l’application accessible à l’équipe.")
    try:
        parsed.port
    except ValueError:
        raise ValueError("Renseignez une adresse HTTPS valide.") from None
    values["public_url"] = values["public_url"].rstrip("/")
    return values


def _mail_ready(values):
    try:
        _valid_mail_config(values)
        return True
    except ValueError:
        return False


def mail_summary():
    """Safe configuration status for administrator settings; no mail secrets."""
    values = _mail_config()
    missing = []
    if not values["username"] or not values["sender"]:
        missing.append("Adresse Gmail")
    if not values["password"]:
        missing.append("Mot de passe d’application Gmail")
    if not values["public_url"]:
        missing.append("Adresse HTTPS de Montek OS")
    if not missing and not _mail_ready(values):
        missing.append("Paramètres de connexion")
    missing_emails = get_db().execute("SELECT count(*) FROM users WHERE active=1 AND email=''").fetchone()[0]
    metadata = dict(get_db().execute("SELECT key,value FROM auth_meta WHERE key IN ('mail_last_status','mail_last_at','mail_check_status','mail_check_at')").fetchall())
    return {"ready": not missing, "missing": missing, "missing_emails": missing_emails,
            "last_status": metadata.get("mail_last_status"), "last_at": metadata.get("mail_last_at"),
            "check_status": metadata.get("mail_check_status"), "check_at": metadata.get("mail_check_at")}


@bp.app_context_processor
def recovery_settings_context():
    if request.endpoint == "operations.preferences":
        return {"recovery": mail_summary() if can("accounts.admin") else {"ready":False,"missing_emails":0,"check_status":None}}
    return {}


@bp.route("/accounts/mail", methods=["GET", "POST"])
def mail_settings():
    require_access("accounts.manage")
    values = _mail_config()
    error = None
    if request.method == "POST":
        proposed = {key: request.form.get(key, "") for key in MAIL_DEFAULTS}
        proposed["sender"] = proposed["sender"] or proposed["username"]
        proposed["password"] = proposed["password"] or values["password"]
        try:
            proposed = _valid_mail_config(proposed)
            temporary = _mail_path().with_name("mail-settings.json.tmp")
            temporary.write_text(json.dumps(proposed, ensure_ascii=False), encoding="utf-8")
            try:
                temporary.chmod(0o600)
            except OSError:
                pass
            temporary.replace(_mail_path())
            get_db().execute("DELETE FROM auth_meta WHERE key IN ('mail_check_status','mail_check_at')")
            get_db().commit()
            flash("Les paramètres de courriel ont été enregistrés. Aucun courriel n’a été envoyé.", "success")
            return redirect(url_for("auth.mail_settings"))
        except ValueError as exc:
            error = str(exc)
        except OSError:
            error = "Impossible d’enregistrer la configuration de courriel."
        values = {**proposed, "password": values["password"]}
    safe = {key: value for key, value in values.items() if key != "password"}
    return render_template("account_mail.html", title="Récupération par courriel", mail=safe,
                           password_saved=bool(values["password"]), ready=_mail_ready(values), error=error,
                           environment_override=any(name in os.environ for name in MAIL_ENV.values()),
                           recovery=mail_summary()), 422 if error else 200


def _mail_status(prefix, result):
    for key, value in ((prefix + "_status", result), (prefix + "_at", _now())):
        get_db().execute("""INSERT INTO auth_meta(key,value) VALUES(?,?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (key, value))
    get_db().commit()


def _smtp_session(values):
    context = ssl.create_default_context()
    transport = smtplib.SMTP_SSL if values["security"] == "ssl" else smtplib.SMTP
    options = {"context": context} if values["security"] == "ssl" else {}
    return transport(values["host"], int(values["port"]), timeout=15, **options), context


def _smtp_authenticate(smtp, values, context):
    if values["security"] == "starttls":
        smtp.ehlo()
        smtp.starttls(context=context)
        smtp.ehlo()
    smtp.login(values["username"], values["password"])


@bp.post("/accounts/mail/check")
def mail_check():
    require_access("accounts.manage")
    values = _mail_config()
    if not _mail_ready(values):
        flash("Complétez et enregistrez les paramètres Gmail avant de vérifier la connexion.", "error")
        return redirect(url_for("auth.mail_settings"))
    try:
        values = _valid_mail_config(values)
        transport, context = _smtp_session(values)
        with transport as smtp:
            _smtp_authenticate(smtp, values, context)
        _mail_status("mail_check", "verified")
        flash("Connexion Gmail vérifiée. Aucun courriel n’a été envoyé.", "success")
    except smtplib.SMTPAuthenticationError:
        _mail_status("mail_check", "authentication_failed")
        flash("Google a refusé la connexion. Vérifiez l’adresse Gmail et son mot de passe d’application.", "error")
    except (OSError, smtplib.SMTPException, ValueError):
        _mail_status("mail_check", "connection_failed")
        flash("Impossible de joindre le serveur de courriel. Vérifiez la connexion et les paramètres SMTP.", "error")
    return redirect(url_for("auth.mail_settings"))


def _reset_allowed(email, now):
    keys = tuple(hashlib.sha256(value.encode()).hexdigest() for value in
                 ("reset-ip:" + (request.remote_addr or "unknown"), "reset-email:" + email.casefold()))
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM password_reset_attempts WHERE first_at<?", (now - 3600,))
    limited = connection.execute("SELECT 1 FROM password_reset_attempts WHERE challenge IN (?,?) AND failures>=3", keys).fetchone()
    if not limited:
        for key in keys:
            connection.execute("""INSERT INTO password_reset_attempts(challenge,failures,first_at) VALUES(?,1,?)
                ON CONFLICT(challenge) DO UPDATE SET failures=failures+1""", (key, now))
    connection.commit()
    return not limited


def _send_reset_email(values, recipient, link):
    """SMTP authentication and message content always travel over verified TLS."""
    message = EmailMessage()
    message["Subject"] = "Montek OS — Réinitialiser votre mot de passe"
    message["From"] = values["sender"]
    message["To"] = recipient
    message.set_content("Pour choisir un nouveau mot de passe Montek OS, ouvrez ce lien :\n\n" + link +
                        "\n\nCe lien personnel expire dans 30 minutes et ne peut être utilisé qu’une fois.\n"
                        "Si vous n’avez pas fait cette demande, vous pouvez ignorer ce courriel.\n")
    transport, context = _smtp_session(values)
    with transport as smtp:
        _smtp_authenticate(smtp, values, context)
        smtp.send_message(message)


def _deliver_reset(app, values, recipient, link, token_hash):
    with app.app_context():
        try:
            _send_reset_email(values, recipient, link)
            result = "sent"
        except (OSError, smtplib.SMTPException, ValueError):
            # Neither addresses nor reset tokens are exposed in logs.
            app.logger.warning("Password reset mail could not be delivered.")
            result = "failed"
            get_db().execute("DELETE FROM password_reset_tokens WHERE token_hash=?", (token_hash,))
        _mail_status("mail_last", result)


@bp.route("/account/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()[:254]
        now = int(time.time())
        allowed = _reset_allowed(email, now)
        values = _mail_config()
        args = None
        ready = _mail_ready(values)
        if not ready:
            return redirect(url_for("auth.forgot"))
        if allowed:
            values = _valid_mail_config(values)
            connection = get_db()
            # An email edit/deactivation cannot race with token issuance to an old address.
            connection.execute("BEGIN IMMEDIATE")
            user = connection.execute("SELECT id,email FROM users WHERE email<>'' AND email=? COLLATE NOCASE AND active=1", (email,)).fetchone()
            if user:
                token = secrets.token_urlsafe(32)
                digest = hashlib.sha256(token.encode()).hexdigest()
                connection.execute("DELETE FROM password_reset_tokens WHERE expires_at<? OR user_id=?", (now, user["id"]))
                connection.execute("INSERT INTO password_reset_tokens(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                                   (digest, user["id"], now + 1800, now))
                link = values["public_url"] + url_for("auth.reset", token=token)
                args = (current_app._get_current_object(), values, user["email"], link, digest)
            connection.commit()
        if args:
            if current_app.testing and not current_app.config.get("RESET_MAIL_ASYNC", True):
                _deliver_reset(*args)
            else:
                threading.Thread(target=_deliver_reset, args=args, name="montek-reset-mail", daemon=True).start()
        flash(RESET_MESSAGE, "success")
        return redirect(url_for("auth.forgot", sent="1"))
    return render_template("auth_forgot.html", title="Mot de passe oublié", sent=request.args.get("sent") == "1",
                           mail_ready=_mail_ready(_mail_config()))


def _reset_token(token, now):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    return get_db().execute("""SELECT r.token_hash,r.user_id FROM password_reset_tokens r JOIN users u ON u.id=r.user_id
        WHERE r.token_hash=? AND r.used_at IS NULL AND r.expires_at>? AND u.active=1""", (digest, now)).fetchone()


@bp.route("/account/reset/<token>", methods=["GET", "POST"])
def reset(token):
    now = int(time.time())
    row = _reset_token(token, now)
    error = None
    if not row:
        return render_template("auth_reset.html", title="Réinitialiser le mot de passe", invalid=True), 410
    if request.method == "POST":
        try:
            new_password = _password(request.form.get("password", ""))
            if new_password != request.form.get("password_confirm", ""):
                raise ValueError("Les deux mots de passe doivent être identiques.")
            encoded = generate_password_hash(new_password, method=PASSWORD_METHOD)
            connection = get_db()
            connection.execute("BEGIN IMMEDIATE")
            row = _reset_token(token, int(time.time()))
            if not row:
                connection.rollback()
                return render_template("auth_reset.html", title="Réinitialiser le mot de passe", invalid=True), 410
            connection.execute("UPDATE users SET password_hash=?,auth_version=auth_version+1,updated_at=? WHERE id=?", (encoded, _now(), row["user_id"]))
            connection.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (row["user_id"],))
            connection.commit()
            session.clear()
            flash("Votre mot de passe est réinitialisé. Connectez-vous avec le nouveau mot de passe.", "success")
            return redirect(url_for("auth.login"))
        except ValueError as exc:
            get_db().rollback()
            error = str(exc)
    response = current_app.make_response((render_template("auth_reset.html", title="Réinitialiser le mot de passe", invalid=False, error=error), 422 if error else 200))
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
