from flask import Blueprint,flash,redirect,render_template,request,url_for
from .db import get_db
from .qr_ids import parse_repair_id
from .forms import text,integer
from .services import cents,one,move_stock,receive_order,now,event
from .i18n import ENGLISH
from .inventory_i18n import INVENTORY_ENGLISH
ENGLISH.update(INVENTORY_ENGLISH)
bp=Blueprint("inventory",__name__)

@bp.route("/stock",methods=["GET","POST"])
def stock():
    if request.method=="POST":
        with get_db():
            get_db().execute("INSERT INTO stock(name,sku,location,qty,minimum,cost) VALUES(?,?,?,?,?,?)",
                (text("name",True,300),text("sku",maximum=100),text("location",maximum=100),
                 integer("qty"),integer("minimum"),cents(text("cost"))))
        flash("Article ajouté.","success")
        return redirect(url_for("inventory.stock"))
    return render_template("stock.html",title="Stock et commandes",
        stock=get_db().execute("SELECT * FROM stock ORDER BY CASE WHEN qty<=minimum THEN 0 ELSE 1 END,name").fetchall(),
        orders=get_db().execute("""SELECT o.*,COALESCE(NULLIF(o.label,''),s.name) AS name,
            r.model AS repair_model,r.brand AS repair_brand,r.client AS repair_client
            FROM orders o LEFT JOIN stock s ON s.id=o.stock_id LEFT JOIN repairs r ON r.id=o.repair_id
            ORDER BY CASE WHEN o.state='Reçue' THEN 1 ELSE 0 END,o.id DESC""").fetchall(),
        repairs=get_db().execute("SELECT id,client,brand,model FROM repairs WHERE status<>'Remis' ORDER BY id DESC").fetchall(),
        moves=get_db().execute("SELECT m.*,s.name FROM stock_moves m JOIN stock s ON s.id=m.stock_id ORDER BY m.id DESC LIMIT 20").fetchall())

@bp.post("/stock/<int:stock_id>/move")
def move(stock_id):
    one("stock",stock_id)
    direction=text("direction")
    if direction not in ("in","out"):
        raise ValueError("Mouvement invalide.")
    move_stock(stock_id,integer("qty",1)*(1 if direction=="in" else -1),text("reason",True,300))
    flash("Stock mis à jour.","success")
    return redirect(url_for("inventory.stock"))

@bp.post("/stock/<int:stock_id>/edit")
def edit(stock_id):
    one("stock",stock_id)
    with get_db():
        get_db().execute("UPDATE stock SET name=?,sku=?,location=?,minimum=?,cost=? WHERE id=?",
            (text("name",True,300),text("sku",maximum=100),text("location",maximum=100),
             integer("minimum"),cents(text("cost")),stock_id))
    return redirect(url_for("inventory.stock"))

@bp.post("/stock/order")
def order():
    kind=text("kind") or "stock"  # Existing shortcuts remain stock replenishments.
    if kind not in ("stock","repair"):
        raise ValueError("Type de commande invalide.")
    qty=integer("qty",1)
    supplier=text("supplier",maximum=300)
    price=text("cost",maximum=100)
    cost=cents(price)
    repair_id=None
    stock_id=None
    with get_db():
        if kind=="stock":
            if text("repair_id"):
                raise ValueError("Un réassort ne peut pas être lié à un dossier.")
            mode=text("stock_mode") or "existing"
            if mode=="existing":
                stock_id=integer("stock_id",1,10**12)
                article=one("stock",stock_id)
                label,reference=article["name"],article["sku"]
                if not price:
                    cost=article["cost"]
            elif mode=="new":
                if text("stock_id"):
                    raise ValueError("Choisissez un article existant ou un nouvel article.")
                label=text("article_name",True,300)
                reference=text("sku",maximum=100)
                location=text("location",maximum=100)
                minimum=integer("minimum") if text("minimum") else 1
                stock_id=get_db().execute("""INSERT INTO stock(name,sku,location,qty,minimum,cost)
                    VALUES(?,?,?,0,?,?)""",(label,reference,location,minimum,cost)).lastrowid
            else:
                raise ValueError("Choix d’article invalide.")
        else:
            if text("stock_id"):
                raise ValueError("Une pièce de réparation ne crée pas de stock.")
            label=text("part_name",True,300)
            reference=text("reference",maximum=100)
            if text("repair_id"):
                repair_id=parse_repair_id(text("repair_id",True,200))
                repair=one("repairs",repair_id)
                if repair["status"]=="Remis":
                    raise ValueError("Ce dossier est clôturé.")
        order_id=get_db().execute("""INSERT INTO orders(kind,stock_id,repair_id,label,reference,unit_cost,qty,supplier,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",(kind,stock_id,repair_id,label,reference,cost,qty,supplier,now())).lastrowid
        if repair_id:
            event(repair_id,f"Commande #{order_id} préparée : {label} × {qty}")
    flash("Commande enregistrée, à transmettre au fournisseur.","success")
    return redirect(url_for("inventory.stock"))

@bp.post("/stock/orders/<int:order_id>/receive")
def receive(order_id):
    kind=receive_order(order_id)
    flash("Commande reçue et stock augmenté." if kind=="stock" else "Pièce reçue.","success")
    return redirect(url_for("inventory.stock"))
