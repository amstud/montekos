"""Validated multi-person assignments with compatibility for earlier clients."""
from flask import abort, request
from .auth import auth_required, can, current_user
from .db import get_db


def selected_members(field, legacy, permission):
    values = request.form.getlist(field)
    if not values and field + "_configured" not in request.form:
        values = request.form.getlist(legacy)
    values = [value.strip() for value in values if value.strip()]
    if len(values) > 200 or len(set(values)) != len(values):
        raise ValueError("Choisissez chaque membre une seule fois.")
    if any(not value.isdecimal() or not 1 <= int(value) <= 2**63-1 for value in values):
        raise ValueError("Choisissez un membre de l’équipe.")
    if len({int(value) for value in values}) != len(values):
        raise ValueError("Choisissez chaque membre une seule fois.")
    members = []
    for value in values:
        member = get_db().execute("SELECT id,name FROM users WHERE id=? AND active=1", (int(value),)).fetchone()
        if not member:
            raise ValueError("Choisissez un compte actif de l’équipe.")
        if auth_required() and not can(permission) and member["id"] != current_user()["id"]:
            abort(403)
        members.append(dict(member))
    return members


def replace_assignments(connection, table, parent_key, parent_id, members):
    if (table, parent_key) not in {("task_assignees", "task_id"), ("daily_assignees", "template_id")}:
        raise ValueError("Invalid assignment table")
    connection.execute(f"DELETE FROM {table} WHERE {parent_key}=?", (parent_id,))
    connection.executemany(f"INSERT INTO {table}({parent_key},user_id) VALUES(?,?)", ((parent_id, member["id"]) for member in members))


def assignment_rows(rows, table, parent_key, legacy_key, manage_permission):
    if (table, parent_key) not in {("task_assignees", "task_id"), ("daily_assignees", "template_id")}:
        raise ValueError("Invalid assignment table")
    assignments = {}
    for member in get_db().execute(f"SELECT a.{parent_key} AS parent_id,u.id,u.name FROM {table} a JOIN users u ON u.id=a.user_id ORDER BY u.name COLLATE NOCASE,u.id"):
        assignments.setdefault(member["parent_id"], []).append(dict(member))
    actor = current_user()
    result = []
    for source in rows:
        row = dict(source)
        people = assignments.get(row["id"], [])
        if not people and row.get(legacy_key):
            member = get_db().execute("SELECT id,name FROM users WHERE id=?", (row[legacy_key],)).fetchone()
            people = [dict(member)] if member else []
        row["assigned_ids"] = [member["id"] for member in people]
        row["assigned_name"] = ", ".join(member["name"] for member in people)
        row["can_work"] = not auth_required() or can(manage_permission) or not people or bool(actor and actor["id"] in row["assigned_ids"])
        result.append(row)
    return result
