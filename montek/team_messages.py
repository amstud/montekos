"""Private internal workshop messages; no email or SMS delivery is performed."""
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from zoneinfo import ZoneInfo
from .auth import current_user, require_access
from .db import get_db
from .forms import text

bp = Blueprint("team_messages", __name__)


def init_team_schema(connection):
    connection.executescript(Path(__file__).with_name("team_messages_schema.sql").read_text(encoding="utf-8"))
    connection.commit()


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@bp.route("/team/messages", methods=["GET", "POST"])
def index():
    require_access("team.message")
    actor = current_user()
    if not actor:
        abort(403, "Connectez-vous avec votre compte d’équipe.")
    connection = get_db()
    members = connection.execute("SELECT id,name FROM users WHERE active=1 AND id<>? ORDER BY name COLLATE NOCASE,id", (actor["id"],)).fetchall()
    if request.method == "POST":
        body = text("body", True, 4000)
        values = request.form.getlist("recipients")
        if not values:
            recipient_ids = [member["id"] for member in members]
        else:
            if len(values) > 200 or len(set(values)) != len(values) or any(not value.isdecimal() or not 1 <= int(value) <= 2**63-1 for value in values):
                raise ValueError("Choisissez des destinataires valides.")
            recipient_ids = [int(value) for value in values]
            if len(set(recipient_ids)) != len(recipient_ids):
                raise ValueError("Choisissez des destinataires valides.")
            available = {member["id"] for member in members}
            if not set(recipient_ids).issubset(available):
                raise ValueError("Choisissez un compte actif de l’équipe.")
        if not recipient_ids:
            raise ValueError("Ajoutez un autre membre à l’équipe avant d’envoyer un message.")
        with connection:
            # Validate the account state again inside the write transaction.
            connection.execute("BEGIN IMMEDIATE")
            for recipient_id in recipient_ids:
                if not connection.execute("SELECT 1 FROM users WHERE id=? AND active=1", (recipient_id,)).fetchone():
                    raise ValueError("Choisissez un compte actif de l’équipe.")
            message_id = connection.execute("INSERT INTO team_messages(sender_id,sender_name,body,created_at) VALUES(?,?,?,?)",
                (actor["id"], actor["name"], body, _stamp())).lastrowid
            connection.executemany("INSERT INTO team_message_recipients(message_id,user_id) VALUES(?,?)", ((message_id, recipient_id) for recipient_id in recipient_ids))
        flash("Message envoyé à l’équipe.", "success")
        return redirect(url_for("team_messages.index", show="sent"))
    show = "sent" if request.args.get("show") == "sent" else "inbox"
    if show == "sent":
        rows = connection.execute("""SELECT m.*,1 AS is_read FROM team_messages m WHERE m.sender_id=?
            ORDER BY m.id DESC LIMIT 100""", (actor["id"],)).fetchall()
    else:
        rows = connection.execute("""SELECT m.*,CASE WHEN r.read_at='' THEN 0 ELSE 1 END AS is_read
            FROM team_messages m JOIN team_message_recipients r ON r.message_id=m.id
            WHERE r.user_id=? ORDER BY m.id DESC LIMIT 100""", (actor["id"],)).fetchall()
    messages = []
    for source in rows:
        row = dict(source)
        row["display_at"] = datetime.fromisoformat(row["created_at"]).astimezone(ZoneInfo(current_app.config.get("WORKSHOP_TIMEZONE","America/Toronto"))).strftime("%Y-%m-%d %H:%M")
        names = connection.execute("SELECT u.name FROM team_message_recipients r JOIN users u ON u.id=r.user_id WHERE r.message_id=? ORDER BY u.name COLLATE NOCASE,u.id", (row["id"],)).fetchall()
        row["recipient_names"] = ", ".join(member["name"] for member in names)
        messages.append(row)
    unread = connection.execute("SELECT count(*) FROM team_message_recipients WHERE user_id=? AND read_at=''", (actor["id"],)).fetchone()[0]
    return render_template("team_messages.html", title="Messages de l’équipe", messages=messages, members=members, show=show, unread_count=unread)


@bp.post("/team/messages/<int:message_id>/read")
def mark_read(message_id):
    require_access("team.message")
    actor = current_user()
    if not actor or not 1 <= message_id <= 2**63-1:
        abort(404)
    with get_db():
        row = get_db().execute("UPDATE team_message_recipients SET read_at=CASE WHEN read_at='' THEN ? ELSE read_at END WHERE message_id=? AND user_id=?", (_stamp(), message_id, actor["id"]))
        if not row.rowcount:
            abort(404)
    return redirect(url_for("team_messages.index"))
