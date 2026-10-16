"""Prepare a closing summary locally. Sending is an explicit user action."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from flask import Blueprint, abort, render_template, request
from .db import get_db
from .i18n import interface_language

bp=Blueprint('closing_notes',__name__)


def _line(value, limit=180):
    return ' '.join(str(value or '').split())[:limit]


def closing_summary(day, language):
    db=get_db()
    rows=db.execute("""SELECT r.*,u.name AS technician FROM repairs r
        LEFT JOIN users u ON u.id=r.assigned_user_id
        WHERE r.status NOT IN ('Remis','Annulé') ORDER BY r.due,r.id LIMIT 101""").fetchall()
    orders=db.execute("""SELECT o.*,r.model,r.client,COALESCE(NULLIF(o.label,''),NULLIF(o.reference,''),s.name,'Article') AS item_name FROM orders o
        LEFT JOIN repairs r ON r.id=o.repair_id LEFT JOIN stock s ON s.id=o.stock_id WHERE o.state<>'Reçue'
        ORDER BY o.created_at,o.id LIMIT 101""").fetchall()
    english=language=='en'
    title=('Closing notes for ' if english else 'Notes de fermeture du ')+day.isoformat()
    lines=[title,'', 'Repairs to follow up' if english else 'Dossiers à suivre']
    from .i18n import ENGLISH
    for index,row in enumerate(rows[:100],1):
        status=ENGLISH.get(row['status'],row['status']) if english else row['status']
        text=f"{index}. #{row['id']} · {_line(row['client'],80)} · {_line(row['brand']+' '+row['model'],100)} — {status}"
        if row['technician']:
            text+=f" · {_line(row['technician'],80)}"
        text+=f" · {_line(row['location'],80)} · "+('due ' if english else 'échéance ')+row['due']
        lines.append(text)
        if row['problem']:
            lines.append('   '+_line(row['problem']))
    if not rows:
        lines.append('No open repair.' if english else 'Aucun dossier en cours.')
    if len(rows)>100:
        lines.append('First 100 repairs shown.' if english else 'Les 100 premiers dossiers sont affichés.')
    lines+=['', 'Orders to follow up' if english else 'Commandes à suivre']
    for index,row in enumerate(orders[:100],1):
        detail=_line(row['item_name'])
        suffix=f" · #{row['repair_id']} · {_line(row['model'],80)}" if row['repair_id'] else (' · stock' if english else ' · stock')
        state=ENGLISH.get(row['state'],row['state']) if english else row['state']
        lines.append(f"{index}. {detail} × {row['qty']} — {_line(state)}{suffix}")
    if not orders:
        lines.append('No pending order.' if english else 'Aucune commande en attente.')
    if len(orders)>100:
        lines.append('First 100 orders shown.' if english else 'Les 100 premières commandes sont affichées.')
    return '\n'.join(lines)


@bp.get('/closing-notes')
def index():
    current=datetime.now(ZoneInfo('America/Toronto')).date()
    try:
        day=date.fromisoformat(request.args.get('date',current.isoformat()))
        if not 1900<=day.year<=2200:
            raise ValueError()
    except ValueError:
        abort(400)
    language=request.args.get('language',interface_language())
    if language not in ('fr','en'):
        abort(400)
    return render_template('closing_notes.html',title='Notes de fermeture',day=day.isoformat(),
                           note_language=language,notes=closing_summary(day,language))
