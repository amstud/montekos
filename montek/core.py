from datetime import date, datetime
from zoneinfo import ZoneInfo
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from .db import get_db
from .auth import auth_required,current_user,has_accounts
bp=Blueprint("core",__name__)

@bp.get("/camera/setup")
def camera_setup():
    from local_https import setup_context
    from private_https import status_info
    context=setup_context(current_app.config)
    info=status_info()
    if current_app.config.get("PRIVATE_HTTPS"):
        info.update(url=current_app.config.get("EXTERNAL_HTTPS_URL"),https_enabled=True,
                    serve_ready=True,conflict=False,connected=True)
    if info.get("url") and info.get("https_enabled") and not info.get("conflict"):
        import base64
        from io import BytesIO
        import qrcode
        data=BytesIO()
        qrcode.make(info["url"]).save(data,format="PNG")
        info["qr"]="data:image/png;base64,"+base64.b64encode(data.getvalue()).decode("ascii")
    return render_template("camera_setup.html",private_access=info,**context)

@bp.get("/camera/certificate")
def camera_certificate():
    from local_https import public_certificate
    return public_certificate(current_app.config)

@bp.get("/session-state")
def session_state():
    # A suspended camera form can resume without discarding its pending photo.
    # Return only access state, never client or workshop information.
    if session.get("customer_mode"):
        endpoint="intake.handover" if session.get("customer_handover_repair") else (
            "intake.receipt" if session.get("customer_receipt_intake") else "intake.form")
        return jsonify(staff=False,target=url_for(endpoint))
    if auth_required() and not current_user():
        return jsonify(staff=False,target=url_for("auth.login" if has_accounts() else "auth.setup"))
    if not auth_required() and current_app.config["LAN_PIN"] and not session.get("lan_access"):
        return jsonify(staff=False,target=url_for("core.login"))
    return jsonify(staff=True)

@bp.get("/")
def dashboard():
    db=get_db()
    day=datetime.now(ZoneInfo('America/Toronto')).date().isoformat()
    user=current_user()
    user_id=user['id'] if user else None
    counters=db.execute("""SELECT COUNT(*) AS total,
        SUM(status NOT IN ('Remis','Annulé')) AS active,
        SUM(status NOT IN ('Remis','Annulé') AND assigned_user_id=?) AS mine,
        SUM(status='Prêt') AS ready,
        SUM(status NOT IN ('Remis','Annulé') AND ((due<? AND status<>'Prêt') OR priority='urgent' OR EXISTS (
          SELECT 1 FROM tasks t WHERE t.repair_id=repairs.id AND t.done=0 AND t.priority='urgent'))) AS attention
        FROM repairs""",(user_id,day)).fetchone()
    from .people import task_scope
    scope,params=task_scope()
    tasks=db.execute("""SELECT t.*,r.model,(SELECT group_concat(u.name, ', ') FROM task_assignees a JOIN users u ON u.id=a.user_id WHERE a.task_id=t.id) AS assigned_names
        FROM tasks t LEFT JOIN repairs r ON r.id=t.repair_id
        WHERE t.done=0 AND (t.priority='urgent' OR t.due<=?) AND {scope}
        ORDER BY CASE WHEN t.priority='urgent' THEN 0 ELSE 1 END,t.due LIMIT 5""".format(scope=scope),(day,*params)).fetchall()
    from .intake import assigned_intakes_for_user
    pending_orders=db.execute("""SELECT COUNT(*) AS total,
        SUM(kind='repair') AS parts,SUM(kind='stock') AS stock
        FROM orders WHERE state<>'Reçue'""").fetchone()
    return render_template("dashboard.html",title="Aujourd’hui",repairs=[],
        tasks=tasks,active=counters['active'] or 0,total_repairs=counters['total'],mine_count=counters['mine'] or 0,
        urgent=counters['attention'] or 0,ready=counters['ready'] or 0,
        assigned_intakes=assigned_intakes_for_user(user_id),
        pending_orders={'total':pending_orders['total'],'parts':pending_orders['parts'] or 0,
                        'stock':pending_orders['stock'] or 0},
        task_count=db.execute(f"SELECT count(*) FROM tasks t WHERE done=0 AND {scope}",params).fetchone()[0])

@bp.get("/tools")
def tools():
    return render_template("tools.html",title="Outils de l’atelier")

@bp.route("/login",methods=["GET","POST"])
def login():
    if auth_required():
        return redirect(url_for("auth.login"))
    if not current_app.config["LAN_PIN"]:
        return redirect(url_for("core.dashboard"))
    if request.method=="POST":
        import secrets
        if secrets.compare_digest(request.form.get("pin",""),current_app.config["LAN_PIN"]):
            session["lan_access"]=True
            return redirect(url_for("core.dashboard"))
        flash("Code incorrect. Consultez la fenêtre de lancement sur l’ordinateur.","error")
    return render_template("login.html",title="Accès à l’atelier")
