from datetime import date,timedelta
from . import create_app
from .db import get_db
from .services import create_repair,add_item,item_costs,now

def populate(app):
    with app.app_context():
        if get_db().execute("SELECT count(*) FROM repairs").fetchone()[0]:
            return False
        today=date.today()
        samples=[
            ("Alex Martin","Dell XPS 13","Ne charge plus",(today-timedelta(days=1)).isoformat(),"A1"),
            ("Sam Roy","MacBook Pro","Écran endommagé",(today+timedelta(days=1)).isoformat(),"B2"),
            ("Maya Chen","iPad Air","Vérification de la batterie",(today+timedelta(days=2)).isoformat(),"A2"),
            ("Léo Dubois","Lenovo ThinkPad","Lenteur au démarrage",(today+timedelta(days=3)).isoformat(),"Réception"),
        ]
        for name,model,problem,due,location in samples:
            repair_id=create_repair({"client":name,"contact":"demo@example.com","model":model,
                "problem":problem,"accessories":"Chargeur","location":location,"due":due})
            if repair_id in (1,2,3):
                add_item(repair_id,"Intervention de démonstration",item_costs({
                    "part":"80","shipping":"15","hours":"1","rate":"75"}),
                    "Données fictives de démonstration")
        with get_db():
            get_db().execute("UPDATE repairs SET approved=1,status='Prêt' WHERE id=3")
            get_db().execute("INSERT INTO tasks(repair_id,title,owner,due,priority) VALUES(?,?,?,?,?)",
                (1,"Prévenir Alex du retard","Hashim",today.isoformat(),"urgent"))
            get_db().execute("INSERT INTO tasks(repair_id,title,owner,due,priority) VALUES(?,?,?,?,?)",
                (2,"Confirmer le devis de Sam","Équipe",today.isoformat(),"normal"))
            get_db().execute("INSERT INTO tasks(title,owner,due,priority) VALUES(?,?,?,?)",
                ("Commander un SSD","Équipe",today.isoformat(),"urgent"))
            get_db().execute("INSERT INTO stock(name,sku,location,qty,minimum,cost) VALUES(?,?,?,?,?,?)",
                ("SSD 512 Go","SSD-512","C1",1,2,4500))
            get_db().execute("INSERT INTO stock(name,sku,location,qty,minimum,cost) VALUES(?,?,?,?,?,?)",
                ("Chargeur USB-C 65 W","USB-C65","C2",5,2,3000))
        return True

if __name__=="__main__":
    app=create_app()
    print("Données fictives ajoutées." if populate(app) else
          "La base contient déjà des dossiers : aucune donnée n’a été ajoutée.")
