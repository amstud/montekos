"""A small shared checklist, with one completion per recurring task and workshop day."""
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for

from .auth import auth_required, can, current_user
from .assignments import selected_members, replace_assignments, assignment_rows
from .db import get_db
from .forms import text

bp = Blueprint("daily", __name__)


def init_daily_schema(connection=None):
    connection = connection if connection is not None else get_db()
    connection.executescript(Path(__file__).with_name("daily_schema.sql").read_text(encoding="utf-8"))
    columns = {row[1] for row in connection.execute("PRAGMA table_info(daily_templates)")}
    if "weekday_mask" not in columns:
        connection.execute("ALTER TABLE daily_templates ADD COLUMN weekday_mask INTEGER NOT NULL DEFAULT 127 CHECK(weekday_mask BETWEEN 1 AND 127)")
    connection.execute("CREATE TABLE IF NOT EXISTS auth_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    if not connection.execute("SELECT 1 FROM auth_meta WHERE key='daily_assignees_v022'").fetchone():
        connection.execute("INSERT OR IGNORE INTO daily_assignees(template_id,user_id) SELECT id,assigned_user_id FROM daily_templates WHERE assigned_user_id IS NOT NULL")
        connection.execute("INSERT INTO auth_meta(key,value) VALUES('daily_assignees_v022','1')")
    connection.commit()


def workshop_day():
    return datetime.now(ZoneInfo(current_app.config.get("WORKSHOP_TIMEZONE", "America/Toronto"))).date().isoformat()


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _day_bit(day):
    """ISO weekdays are based on the workshop's date, including DST changes."""
    return 1 << date.fromisoformat(day).weekday()


def _weekdays(default=127):
    values = request.form.getlist("weekdays")
    # Older clients had no schedule controls; do not change their behavior.
    if not values and "weekdays_configured" not in request.form:
        return default
    if not values or len(values) > 7 or len(set(values)) != len(values):
        raise ValueError("Choisissez au moins un jour de répétition.")
    if any(value not in {str(index) for index in range(7)} for value in values):
        raise ValueError("Jours de répétition invalides.")
    return sum(1 << int(value) for value in values)


def _require(permission):
    if not can(permission):
        abort(403)


def _scope(user):
    if not auth_required():
        return "1=1", ()
    return "(EXISTS(SELECT 1 FROM daily_assignees a WHERE a.template_id=t.id AND a.user_id=?) OR (t.assigned_user_id=? AND NOT EXISTS(SELECT 1 FROM daily_assignees a WHERE a.template_id=t.id)))", (user["id"] if user else -1,)*2


def daily_summary(all_tasks=False):
    day = workshop_day()
    if session.get("customer_mode") or not can("daily.check"):
        return {"date": day, "total": 0, "done": 0, "remaining": 0, "items": []}
    clause, params = ("1=1", ()) if all_tasks else _scope(current_user())
    rows = get_db().execute(f"""SELECT t.*,u.name AS assigned_name,creator.name AS creator_name,
        c.completed_at,c.done_by,checked.name AS checked_name,
        CASE WHEN c.template_id IS NULL THEN 0 ELSE 1 END AS done
        FROM daily_templates t
        LEFT JOIN users u ON u.id=t.assigned_user_id
        LEFT JOIN users creator ON creator.id=t.created_by
        LEFT JOIN daily_completions c ON c.template_id=t.id AND c.work_date=?
        LEFT JOIN users checked ON checked.id=c.done_by
        WHERE t.active=1 AND (t.weekday_mask & ?)!=0 AND {clause} ORDER BY done,t.id""",
        (day, _day_bit(day), *params)).fetchall()
    rows = assignment_rows(rows,"daily_assignees","template_id","assigned_user_id","daily.manage")
    done = sum(row["done"] for row in rows)
    return {"date": day, "total": len(rows), "done": done, "remaining": len(rows)-done, "items": rows}


def _users():
    return get_db().execute("SELECT id,name FROM users WHERE active=1 ORDER BY name,id").fetchall()


def _assignment():
    return selected_members("assigned_user_ids","assigned_user_id","daily.manage")


def _can_check(task, user):
    if can("daily.manage") or not auth_required():
        return True
    ids = [row[0] for row in get_db().execute("SELECT user_id FROM daily_assignees WHERE template_id=?",(task["id"],))]
    if not ids and task["assigned_user_id"]:
        ids = [task["assigned_user_id"]]
    return not ids or bool(user and user["id"] in ids)


def _template(template_id):
    if not 1 <= template_id <= 2**63-1:
        abort(404)
    row = get_db().execute("SELECT * FROM daily_templates WHERE id=?", (template_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@bp.get("/daily")
def index():
    _require("daily.check")
    management = can("daily.manage")
    archived = get_db().execute("""SELECT t.*,u.name AS assigned_name FROM daily_templates t
        LEFT JOIN users u ON u.id=t.assigned_user_id WHERE t.active=0 ORDER BY t.id DESC""").fetchall() if management else []
    templates = get_db().execute("""SELECT t.*,u.name AS assigned_name FROM daily_templates t
        LEFT JOIN users u ON u.id=t.assigned_user_id WHERE t.active=1 ORDER BY t.id DESC""").fetchall() if management else []
    archived=assignment_rows(archived,"daily_assignees","template_id","assigned_user_id","daily.manage")
    templates=assignment_rows(templates,"daily_assignees","template_id","assigned_user_id","daily.manage")
    return render_template("daily.html", title="Aujourd’hui", daily=daily_summary(all_tasks=True),
        daily_management=management, daily_users=_users() if management else [],
        active_daily=templates, archived_daily=archived)


@bp.post("/daily/new")
def create():
    _require("daily.manage")
    title = text("title", True, 300)
    members = _assignment()
    assigned = members[0]["id"] if members else None
    weekdays = _weekdays()
    user = current_user()
    now = _stamp()
    with get_db():
        template_id=get_db().execute("""INSERT INTO daily_templates(title,assigned_user_id,created_by,created_at,updated_at,weekday_mask)
            VALUES(?,?,?,?,?,?)""", (title, assigned, user["id"] if user else None, now, now, weekdays)).lastrowid
        replace_assignments(get_db(),"daily_assignees","template_id",template_id,members)
    flash("Tâche quotidienne ajoutée.", "success")
    return redirect(url_for("daily.index"))


@bp.post("/daily/<int:template_id>/edit")
def edit(template_id):
    _require("daily.manage")
    task = _template(template_id)
    title = text("title", True, 300)
    members = _assignment()
    assigned = members[0]["id"] if members else None
    weekdays = _weekdays(task["weekday_mask"])
    with get_db():
        get_db().execute("UPDATE daily_templates SET title=?,assigned_user_id=?,weekday_mask=?,updated_at=? WHERE id=?",
            (title, assigned, weekdays, _stamp(), template_id))
        replace_assignments(get_db(),"daily_assignees","template_id",template_id,members)
    flash("Tâche quotidienne mise à jour.", "success")
    return redirect(url_for("daily.index"))


@bp.post("/daily/<int:template_id>/archive")
def archive(template_id):
    _require("daily.manage")
    _template(template_id)
    active = text("active")
    if active not in ("0", "1"):
        abort(400, "État de répétition invalide.")
    with get_db():
        get_db().execute("UPDATE daily_templates SET active=?,updated_at=? WHERE id=?", (int(active), _stamp(), template_id))
    flash("Répétition activée." if active == "1" else "Répétition suspendue.", "success")
    return redirect(url_for("daily.index"))


def _wants_json():
    return request.accept_mimetypes.best_match(["application/json", "text/html"]) == "application/json"


def _day_changed(day):
    message = "La journée a changé. Actualisez la liste avant de cocher une tâche."
    if _wants_json():
        return jsonify(error=message, refresh=True, date=day), 409
    flash(message, "error")
    return redirect(url_for("daily.index"))


@bp.post("/daily/<int:template_id>/check")
def check(template_id):
    _require("daily.check")
    task = _template(template_id)
    user = current_user()
    if not task["active"]:
        abort(404)
    if not _can_check(task,user):
        abort(403)
    day = workshop_day()
    if text("work_date") != day:
        return _day_changed(day)
    if not task["weekday_mask"] & _day_bit(day):
        return _schedule_changed()
    done = text("done")
    if done not in ("0", "1"):
        abort(400, "Choisissez un état valide pour cette tâche.")
    with get_db():
        # Recheck the assignment while holding the write lock. A manager can
        # reassign/pause a template between the page read and the submitted check.
        if not get_db().in_transaction:
            get_db().execute("BEGIN IMMEDIATE")
        locked_day = workshop_day()
        if locked_day != day:
            return _day_changed(locked_day)
        task = _template(template_id)
        if not task["active"]:
            abort(404)
        if not _can_check(task,user):
            abort(403)
        if not task["weekday_mask"] & _day_bit(day):
            return _schedule_changed()
        if done == "1":
            get_db().execute("""INSERT OR IGNORE INTO daily_completions(template_id,work_date,done_by,completed_at)
                VALUES(?,?,?,?)""", (template_id, day, user["id"] if user else None, _stamp()))
        else:
            get_db().execute("DELETE FROM daily_completions WHERE template_id=? AND work_date=?", (template_id, day))
    if _wants_json():
        summary = daily_summary()
        team = daily_summary(all_tasks=True)
        return jsonify(id=template_id, date=day, done=done == "1", total=summary["total"],
            checked=summary["done"], remaining=summary["remaining"],
            team={"total":team["total"],"checked":team["done"],"remaining":team["remaining"]})
    return redirect(url_for("daily.index"))


def _schedule_changed():
    message = "Cette tâche n’est pas programmée aujourd’hui. Actualisez la liste."
    if _wants_json():
        return jsonify(error=message, refresh=True), 409
    flash(message, "error")
    return redirect(url_for("daily.index"))
