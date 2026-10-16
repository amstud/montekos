import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for, g
from werkzeug.exceptions import HTTPException
from . import db
from .services import money
from .i18n import translate, interface_language, ENGLISH
from .sales_i18n import SALES_ENGLISH
from .square_i18n import SQUARE_UI_ENGLISH

ENGLISH.update(SALES_ENGLISH)
ENGLISH.update(SQUARE_UI_ENGLISH)

def create_app(test_config=None):
    app = Flask(__name__,instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path)/"montek.sqlite"),
        UPLOAD_FOLDER=str(Path(app.instance_path)/"photos"),
        SECRET_KEY=os.environ.get("SECRET_KEY"), LAN_PIN=None,
        SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=25*1024*1024, AUTH_REQUIRED=True,
        WORKSHOP_TIMEZONE="America/Toronto",
        CUSTOMER_RETURN_CODE="9030",
        OWNER_BILLING_ENABLED=os.environ.get("MONTEK_OWNER_BILLING") == "1",
    )
    if test_config:
        app.config.update(test_config)
        if test_config.get("TESTING") and "AUTH_REQUIRED" not in test_config:
            app.config["AUTH_REQUIRED"] = False
    Path(app.instance_path).mkdir(parents=True,exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True,exist_ok=True)
    if not app.config["SECRET_KEY"]:
        key = Path(app.instance_path)/"secret.key"
        if not key.exists():
            key.write_text(secrets.token_hex(32),encoding="utf-8")
        app.config["SECRET_KEY"] = key.read_text(encoding="utf-8").strip()
    db.init_app(app)
    with app.app_context():
        from .auth import init_auth_schema, init_default_accounts
        from .daily import init_daily_schema
        from .sales import init_sales_schema
        from .square_terminal import init_square_schema
        from .people import init_task_schema
        from .intake_policy import init_intake_schema
        from .team_messages import init_team_schema
        from .owner_billing import init_owner_billing_schema
        init_auth_schema(db.get_db())
        db.initialize()
        init_task_schema(db.get_db())
        init_intake_schema(db.get_db())
        init_team_schema(db.get_db())
        init_daily_schema(db.get_db())
        init_sales_schema(db.get_db())
        init_square_schema(db.get_db())
        init_owner_billing_schema(db.get_db())
        init_default_accounts(db.get_db())

    @app.before_request
    def protect():
        from .auth import auth_required, request_guard
        session.setdefault("csrf_token",secrets.token_hex(32))
        if request.method=="POST":
            if not secrets.compare_digest(request.form.get("csrf_token",""),session["csrf_token"]):
                abort(400,"Formulaire expiré. Rechargez la page.")
        if session.get("customer_mode"):
            allowed={"static","core.session_state","intake.form","intake.receipt","intake.qr_image","intake.photo_image","intake.draft_photo","intake.exit","intake.handover","receipts.customer","photos.normalize"}
            if request.endpoint not in allowed:
                return redirect(customer_target())
        else:
            result = request_guard()
            if result is not None:
                return result
        if not auth_required() and app.config["LAN_PIN"] and request.endpoint not in ("core.login","core.session_state","core.camera_setup","core.camera_certificate","static") and not session.get("lan_access"):
            return redirect(url_for("core.login"))

    @app.context_processor
    def common():
        from datetime import date
        from .services import STATUSES, DEVICE_TYPES, DEVICE_LABELS, DEVICE_ICONS
        from .auth import current_user, can, ROLE_LABELS, endpoint_permission
        from .daily import daily_summary
        from .intake import new_self_completed_count
        return {"today":date.today().isoformat(),"statuses":STATUSES,"config_shop":db.settings(),
                "device_types":DEVICE_TYPES,"device_labels":DEVICE_LABELS,"device_icons":DEVICE_ICONS,
                "ui_language":interface_language(),"client_mode":bool(session.get("customer_mode")),
                "ui_strings":ENGLISH if interface_language()=="en" else {},
                "current_user":None if session.get("customer_mode") else current_user(),
                "can":can,"role_labels":ROLE_LABELS,"endpoint_permission":endpoint_permission,
                "daily_summary":daily_summary(),
                "new_self_completed_count":new_self_completed_count() if not session.get("customer_mode") and can("repairs.create") else 0}

    def customer_target():
        if session.get("customer_handover_repair"):
            return url_for("intake.handover")
        if session.get("customer_receipt_intake"):
            return url_for("intake.receipt")
        return url_for("intake.form")

    @app.after_request
    def private_pages(response):
        if request.endpoint!="static":
            response.headers["Cache-Control"]="private, no-store"
        return response

    @app.errorhandler(ValueError)
    def invalid_form(error):
        db.get_db().rollback()
        flash(str(error),"error")
        if session.get("customer_mode"):
            return redirect(customer_target())
        previous = urlsplit(request.referrer or "")
        target = previous.path if previous.netloc==request.host else url_for("core.dashboard")
        return redirect(target or "/")

    @app.errorhandler(HTTPException)
    def error_page(error):
        return render_template("error.html",error=error,title="Une action est nécessaire"),error.code

    def field_id(name):
        g.field_counter = getattr(g, "field_counter", 0) + 1
        return f"{name}-{g.field_counter}"
    app.jinja_env.globals["field_id"] = field_id
    app.jinja_env.globals["_"] = translate
    def localized_money(value):
        return f"${value/100:,.2f} CAD" if interface_language()=="en" else money(value)
    app.jinja_env.filters["money"] = localized_money
    def date_time(value):
        from datetime import datetime
        try:
            moment=datetime.fromisoformat(value)
        except (TypeError,ValueError):
            return value or "—"
        pattern="%Y-%m-%d · %H:%M" if interface_language()=="en" else "%d/%m/%Y · %H:%M"
        return moment.strftime(pattern)
    app.jinja_env.filters["date_time"] = date_time
    from .signature import signature_paths
    app.jinja_env.filters["signature_paths"] = signature_paths
    from .core import bp as core
    from .repairs import bp as repairs
    from .people import bp as people
    from .inventory import bp as inventory
    from .operations import bp as operations
    from .intake import bp as intake
    from .calendar import bp as calendar
    from .receipts import bp as receipts
    from .photos import bp as photos
    from .price_scan import bp as price_scan
    from .sales import bp as sales
    from .square_terminal import bp as square_terminal
    from .auth import bp as auth
    from .daily import bp as daily
    from .database import bp as database
    from .repair_billing import bp as repair_billing
    from .closing_notes import bp as closing_notes
    from .owner_billing import bp as owner_billing
    from .release_i18n import ENGLISH as RELEASE_ENGLISH
    ENGLISH.update(RELEASE_ENGLISH)
    from .list_i18n import ENGLISH as LIST_ENGLISH
    ENGLISH.update(LIST_ENGLISH)
    from .billing_i18n import ENGLISH as BILLING_ENGLISH
    ENGLISH.update(BILLING_ENGLISH)
    for blueprint in (core,repairs,people,inventory,operations,intake,calendar,receipts,photos,price_scan,sales,square_terminal,auth,daily,database,repair_billing,closing_notes,owner_billing):
        app.register_blueprint(blueprint)
    return app
