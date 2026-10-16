from flask import Blueprint,abort,flash,jsonify,redirect,render_template,request,session,url_for
from .db import get_db,settings
from .qr_ids import parse_repair_id
from .forms import text,integer,date_value
from .services import one,personal_info
from .auth import auth_required,can,current_user
from .assignments import selected_members,replace_assignments,assignment_rows
from pathlib import Path
bp=Blueprint("people",__name__)

def init_task_schema(connection):
    connection.executescript(Path(__file__).with_name("task_assignments_schema.sql").read_text(encoding="utf-8"))
    if not connection.execute("SELECT 1 FROM auth_meta WHERE key='task_assignees_v022'").fetchone():
        connection.execute("INSERT OR IGNORE INTO task_assignees(task_id,user_id) SELECT id,owner_user_id FROM tasks WHERE owner_user_id IS NOT NULL")
        connection.execute("INSERT INTO auth_meta(key,value) VALUES('task_assignees_v022','1')")
    connection.commit()

def task_scope():
    if not auth_required():
        return "1=1", ()
    user=current_user()
    return "(EXISTS(SELECT 1 FROM task_assignees a WHERE a.task_id=t.id AND a.user_id=?) OR (t.owner_user_id=? AND NOT EXISTS(SELECT 1 FROM task_assignees a WHERE a.task_id=t.id)))", (user["id"] if user else -1,)*2

def task_work_scope():
    if not auth_required() or can("tasks.manage"):
        return "1=1", ()
    user=current_user()
    return "(EXISTS(SELECT 1 FROM task_assignees a WHERE a.task_id=t.id AND a.user_id=?) OR (NOT EXISTS(SELECT 1 FROM task_assignees a WHERE a.task_id=t.id) AND (t.owner_user_id IS NULL OR t.owner_user_id=?)))", (user["id"] if user else -1,)*2

def task_record(task_id):
    scope,params=task_work_scope()
    row=get_db().execute(f"SELECT t.* FROM tasks t WHERE t.id=? AND {scope}",(task_id,*params)).fetchone()
    if not row:
        abort(404)
    return row

def task_owner():
    if not auth_required():
        return None,text("owner",maximum=100)
    members=selected_members("owner_user_ids","owner_user_id","tasks.manage")
    return (members[0]["id"] if members else None),", ".join(member["name"] for member in members)

@bp.route("/clients",methods=["GET","POST"])
def clients():
    if request.method=="POST":
        language=text("language") or "fr"
        if language not in ("fr","en"):
            raise ValueError("Langue invalide.")
        fields=personal_info(request.form) if any(key in request.form for key in ("last_name","first_name","phone","email")) else {
            "name":text("name",True,300),"contact":text("contact",maximum=300),
            **{key:"" for key in ("last_name","first_name","phone","email","address")}}
        with get_db():
            get_db().execute("""INSERT INTO clients(name,contact,language,notes,last_name,first_name,phone,email,address)
                VALUES(?,?,?,?,?,?,?,?,?)""",(fields["name"],fields["contact"],language,text("notes"),
                *[fields[key] for key in ("last_name","first_name","phone","email","address")]))
        flash("Client ajouté.","success")
        return redirect(url_for("people.clients"))
    search=request.args.get("q","")
    rows=get_db().execute("""SELECT c.*,count(r.id) AS devices FROM clients c
        LEFT JOIN repairs r ON r.client_id=c.id WHERE c.name LIKE ? OR c.contact LIKE ?
        GROUP BY c.id ORDER BY c.name""",(f"%{search}%",f"%{search}%")).fetchall()
    return render_template("clients.html",title="Clients",clients=rows,search=search)

@bp.route("/clients/<int:client_id>",methods=["GET","POST"])
def client(client_id):
    record=one("clients",client_id)
    if request.method=="POST":
        language=text("language")
        if language not in ("fr","en"):
            raise ValueError("Langue invalide.")
        fields=personal_info(request.form) if any(key in request.form for key in ("last_name","first_name","phone","email")) else {
            "name":text("name",True,300),"contact":text("contact",maximum=300),
            **{key:record[key] for key in ("last_name","first_name","phone","email","address")}}
        with get_db():
            get_db().execute("""UPDATE clients SET name=?,contact=?,language=?,notes=?,last_name=?,first_name=?,
                phone=?,email=?,address=? WHERE id=?""",(fields["name"],fields["contact"],language,text("notes"),
                *[fields[key] for key in ("last_name","first_name","phone","email","address")],client_id))
            get_db().execute("UPDATE repairs SET client=?,contact=? WHERE client_id=?",
                             (fields["name"],fields["contact"],client_id))
        flash("Fiche mise à jour.","success")
        return redirect(url_for("people.client",client_id=client_id))
    return render_template("client.html",title=record["name"],client=record,
        repairs=get_db().execute("SELECT * FROM repairs WHERE client_id=? ORDER BY id DESC",(client_id,)).fetchall())

@bp.route("/tasks",methods=["GET","POST"])
def tasks():
    user=current_user()
    operator_name=user["name"] if user else session.get("operator_name") or settings().get("operator_name") or "Équipe"
    if request.method=="POST":
        repair_id=parse_repair_id(text("repair_id",maximum=200)) if text("repair_id") else None
        if repair_id:
            one("repairs",repair_id)
        priority=text("priority")
        if priority not in ("normal","urgent"):
            raise ValueError("Priorité invalide.")
        creator=operator_name if auth_required() else text("created_by",maximum=100) or operator_name
        owner_id,owner=task_owner()
        assignees=selected_members("owner_user_ids","owner_user_id","tasks.manage") if auth_required() else []
        with get_db():
            task_id=get_db().execute("INSERT INTO tasks(repair_id,title,owner,due,priority,created_by,creator_user_id,owner_user_id) VALUES(?,?,?,?,?,?,?,?)",
                             (repair_id,text("title",True,300),owner,date_value(),priority,creator,user["id"] if user else None,owner_id))
            replace_assignments(get_db(),"task_assignees","task_id",task_id.lastrowid,assignees)
        session["operator_name"]=creator
        flash("Tâche créée.","success")
        return redirect(url_for("people.tasks"))
    show=request.args.get("show","active")
    rows=get_db().execute(f"""SELECT t.*,r.model,r.client,u.name AS assigned_name,c.name AS creator_name FROM tasks t
        LEFT JOIN repairs r ON r.id=t.repair_id LEFT JOIN users u ON u.id=t.owner_user_id
        LEFT JOIN users c ON c.id=t.creator_user_id
        WHERE (?='all' OR t.done=0) ORDER BY t.done,CASE WHEN t.priority='urgent' THEN 0 ELSE 1 END,t.due,t.id""",(show,)).fetchall()
    rows=assignment_rows(rows,"task_assignees","task_id","owner_user_id","tasks.manage")
    members=get_db().execute("SELECT id,name FROM users WHERE active=1 ORDER BY name,id").fetchall()
    if auth_required() and not can("tasks.manage"):
        members=[member for member in members if member["id"]==user["id"]]
    return render_template("tasks.html",title="Tâches",tasks=rows,
        repairs=get_db().execute("SELECT * FROM repairs WHERE status NOT IN ('Remis','Annulé')").fetchall(),show=show,
        operator_name=operator_name,members=members)

@bp.post("/tasks/<int:task_id>/toggle")
def toggle(task_id):
    task=task_record(task_id)
    desired=request.form.get("done")
    if desired is not None and desired not in ("0","1"):
        abort(400)
    done=int(desired) if desired is not None else int(not task["done"])
    scope,params=task_work_scope()
    with get_db():
        changed=get_db().execute(f"UPDATE tasks AS t SET done=? WHERE id=? AND {scope}",(done,task_id,*params))
        if not changed.rowcount:
            abort(404)
    if request.accept_mimetypes.best=="application/json":
        return jsonify(id=task_id,done=bool(done))
    return redirect(url_for("people.tasks"))

@bp.post("/tasks/<int:task_id>/edit")
def edit_task(task_id):
    task=task_record(task_id)
    if auth_required() and not can("tasks.manage"):
        record=assignment_rows([task],"task_assignees","task_id","owner_user_id","tasks.manage")[0]
        assignees=[{"id":uid} for uid in record["assigned_ids"]]
        owner_id=task["owner_user_id"]
        owner=task["owner"]
        if any(key in request.form for key in ("owner_user_id","owner_user_ids","owner_user_ids_configured")):
            proposed=selected_members("owner_user_ids","owner_user_id","tasks.manage")
            if {member["id"] for member in proposed} != set(record["assigned_ids"]):
                abort(403)
    else:
        owner_id,owner=task_owner()
        assignees=selected_members("owner_user_ids","owner_user_id","tasks.manage") if auth_required() else []
    scope,params=task_work_scope()
    with get_db():
        changed=get_db().execute(f"UPDATE tasks AS t SET title=?,owner=?,owner_user_id=?,due=? WHERE id=? AND {scope}",
                         (text("title",True,300),owner,owner_id,date_value(),task_id,*params))
        if not changed.rowcount:
            abort(404)
        replace_assignments(get_db(),"task_assignees","task_id",task_id,assignees)
    flash("Tâche mise à jour.","success")
    return redirect(url_for("people.tasks"))
