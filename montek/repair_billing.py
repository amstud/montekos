"""Separate workshop payment records; no card is charged by these controls."""
from flask import Blueprint, abort, flash, redirect, request, url_for
from .auth import current_user, require_access
from .db import get_db
from .services import cents, event, now, one, quote

bp = Blueprint("repair_billing", __name__)


@bp.post('/repairs/<int:repair_id>/estimate')
def estimate(repair_id):
    require_access('quotes.manage')
    connection = get_db()
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        repair = one('repairs', repair_id)
        if repair['status'] in ('Remis','Annulé'):
            raise ValueError('Ce dossier est clôturé.')
        expected = '' if repair['estimated_price'] is None else str(repair['estimated_price'])
        if request.form.get('expected_estimate', '') != expected:
            raise ValueError('Cette estimation a changé. Rechargez le dossier.')
        # Estimation permissions never grant the ability to mark a payment paid.
        if any(key in request.form for key in ('diagnostic_paid','repair_paid','final_price','diagnostic_waived')):
            from flask import abort
            abort(403)
        value = request.form.get('estimated_price','').strip()
        entered = cents(value) if value else None
        previous = billing_summary(repair)['repair_amount']
        amount = billing_summary({**dict(repair),'estimated_price':entered})['repair_amount']
        connection.execute('UPDATE repairs SET estimated_price=? WHERE id=?',(entered,repair_id))
        if previous != amount:
            connection.execute("UPDATE repairs SET repair_paid=0,repair_paid_at='',repair_paid_amount=NULL WHERE id=?",(repair_id,))
        actor = current_user()
        event(repair_id, f"Estimation manuelle modifiée · {actor['name'] if actor else 'Équipe'}")
    flash('Estimation enregistrée.', 'success')
    if request.form.get('return_to'):
        from .repairs import status_return
        return redirect(status_return(repair_id,request.form['return_to']))
    return redirect(url_for('repairs.detail',repair_id=repair_id)+'#repair-billing')


def billing_summary(repair):
    repair = dict(repair)
    calculated = quote(repair)
    estimate = repair.get("estimated_price")
    if estimate is None and calculated["items"]:
        estimate = calculated["total"]
    payable = repair.get("final_price")
    if payable is None:
        payable = estimate
    eligible = repair.get('status') != 'Annulé' and payable is not None and payable > 0
    selected = bool(repair.get('diagnostic_waived'))
    waived = selected and eligible and not repair.get('diagnostic_paid')
    return {"estimated_total": estimate, "diagnostic_fee": 0 if waived else 3500,
            "diagnostic_waived": waived, "diagnostic_waiver_selected": selected,
            "diagnostic_waiver_eligible": eligible,
            "diagnostic_paid": bool(repair.get("diagnostic_paid")),
            "repair_paid": bool(repair.get("repair_paid") and payable is not None and repair.get("repair_paid_amount") == payable),
            "repair_amount": payable}


@bp.post('/repairs/<int:repair_id>/diagnostic-fee')
def diagnostic_fee(repair_id):
    """Select a fee waiver; this never charges, refunds or changes a payment."""
    require_access('billing.manage')
    if any(key in request.form for key in ('estimated_price','final_price','diagnostic_paid','repair_paid')):
        abort(403)
    desired = request.form.get('waived')
    if desired not in ('0','1'):
        raise ValueError('État du diagnostic offert invalide.')
    connection = get_db()
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        repair = one('repairs', repair_id)
        summary = billing_summary(repair)
        expected = {
            'expected_waived': str(int(bool(repair['diagnostic_waived']))),
            'expected_amount': '' if summary['repair_amount'] is None else str(summary['repair_amount']),
            'expected_diagnostic_paid': str(int(bool(repair['diagnostic_paid']))),
            'expected_diagnostic_paid_at': repair['diagnostic_paid_at'],
        }
        if any(request.form.get(key) != value for key,value in expected.items()):
            raise ValueError('Le prix ou le paiement du diagnostic a changé. Rechargez le dossier.')
        if desired == '1':
            if not summary['diagnostic_waiver_eligible']:
                raise ValueError('Renseignez un prix de réparation positif avant d’offrir le diagnostic. Un dossier annulé ne bénéficie pas de cette offre.')
            if repair['diagnostic_paid']:
                raise ValueError('Le diagnostic est déjà payé. Corrigez le suivi de paiement avant de l’offrir.')
        if bool(repair['diagnostic_waived']) != (desired == '1'):
            connection.execute('UPDATE repairs SET diagnostic_waived=? WHERE id=?',(int(desired),repair_id))
            actor = current_user()
            action = 'Diagnostic offert avec la réparation' if desired == '1' else 'Diagnostic payant rétabli'
            event(repair_id, f"{action} · {actor['name'] if actor else 'Équipe'}")
    flash('Diagnostic offert avec la réparation.' if desired == '1' else 'Diagnostic payant rétabli.', 'success')
    return redirect(url_for('repairs.detail',repair_id=repair_id)+'#repair-billing')


@bp.post('/repairs/<int:repair_id>/payment')
def payment(repair_id):
    """Record one payment state without changing the other charge or its amount."""
    require_access('billing.manage')
    if any(key in request.form for key in ('estimated_price', 'final_price', 'diagnostic_paid', 'repair_paid', 'diagnostic_waived')):
        abort(403)
    target = request.form.get('target')
    desired = request.form.get('paid')
    if target not in ('diagnostic', 'repair') or desired not in ('0', '1'):
        raise ValueError('État de paiement invalide.')
    connection = get_db()
    changed = False
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        repair = one('repairs', repair_id)
        if target == 'diagnostic' and repair['diagnostic_waived']:
            raise ValueError('Rétablissez le diagnostic payant avant d’enregistrer son paiement.')
        summary = billing_summary(repair)
        amount = summary['diagnostic_fee'] if target == 'diagnostic' else summary['repair_amount']
        expected_amount = '' if amount is None else str(amount)
        paid = summary[target + '_paid']
        if (request.form.get('expected_amount') != expected_amount
                or request.form.get('expected_paid') != str(int(paid))
                or request.form.get('expected_paid_at') != repair[target + '_paid_at']):
            raise ValueError('Ce paiement ou son montant a changé. Rechargez le dossier.')
        if desired == '1' and amount is None:
            raise ValueError('Renseignez une estimation ou un prix final avant de marquer la réparation payée.')
        if paid != (desired == '1'):
            stamp = now() if desired == '1' else ''
            if target == 'diagnostic':
                connection.execute('UPDATE repairs SET diagnostic_paid=?,diagnostic_paid_at=? WHERE id=?',
                                   (int(desired), stamp, repair_id))
            else:
                connection.execute('UPDATE repairs SET repair_paid=?,repair_paid_at=?,repair_paid_amount=? WHERE id=?',
                                   (int(desired), stamp, amount if desired == '1' else None, repair_id))
            actor = current_user()
            label = 'Diagnostic' if target == 'diagnostic' else 'Réparation'
            event(repair_id, f"{label} : {'payé' if desired == '1' else 'non payé'} · {actor['name'] if actor else 'Équipe'}")
            changed = True
    flash('Paiement enregistré.' if changed else 'Cet état de paiement est déjà enregistré.', 'success')
    return redirect(url_for('repairs.detail', repair_id=repair_id) + '#repair-billing')


@bp.post("/repairs/<int:repair_id>/billing")
def update(repair_id):
    require_access("billing.manage")
    if 'diagnostic_waived' in request.form:
        abort(403)
    connection = get_db()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        repair = one("repairs", repair_id)
        previous = billing_summary(repair)
        expected = request.form.get("expected_amount")
        if expected != ("" if previous["repair_amount"] is None else str(previous["repair_amount"])):
            raise ValueError("Le montant a changé. Rechargez le dossier avant d’enregistrer le paiement.")
        # Old pages may still submit both payments at once. Require a snapshot
        # of both states and dates so they cannot overwrite a more recent
        # independent payment control, including paid -> unpaid -> paid cycles.
        for flag in ("diagnostic_paid", "repair_paid"):
            if (request.form.get("expected_" + flag) != str(int(previous[flag]))
                    or request.form.get("expected_" + flag + "_at") != repair[flag + "_at"]):
                raise ValueError("Ce paiement a changé. Rechargez le dossier avant d’enregistrer le paiement.")
        for flag in ("diagnostic_paid", "repair_paid"):
            if request.form.get(flag, "0") not in ("0", "1"):
                raise ValueError("État de paiement invalide.")
        entered = request.form.get("estimated_price")
        estimate = repair["estimated_price"] if entered is None else cents(entered) if entered.strip() else None
        updated = {**dict(repair), "estimated_price": estimate}
        amount = billing_summary(updated)["repair_amount"]
        diagnostic_paid = request.form.get("diagnostic_paid") == "1"
        if diagnostic_paid and repair['diagnostic_waived']:
            raise ValueError('Rétablissez le diagnostic payant avant d’enregistrer son paiement.')
        repair_paid = request.form.get("repair_paid") == "1"
        if repair_paid and amount is None:
            raise ValueError("Renseignez une estimation ou un prix final avant de marquer la réparation payée.")
        if repair_paid and previous["repair_paid"] and amount != previous["repair_amount"]:
            raise ValueError("Le montant payé change. Enregistrez d’abord la nouvelle estimation comme non payée, puis confirmez son encaissement.")
        stamp = now()
        connection.execute("""UPDATE repairs SET estimated_price=?,diagnostic_paid=?,diagnostic_paid_at=?,
            repair_paid=?,repair_paid_at=?,repair_paid_amount=? WHERE id=?""",
            (estimate, int(diagnostic_paid), repair["diagnostic_paid_at"] or stamp if diagnostic_paid else "",
             int(repair_paid), repair["repair_paid_at"] or stamp if repair_paid else "", amount if repair_paid else None, repair_id))
        actor = current_user()
        event(repair_id, f"Paiements · diagnostic : {'payé' if diagnostic_paid else 'non payé'} · réparation : {'payée' if repair_paid else 'non payée'} · {actor['name'] if actor else 'Équipe'}")
    flash("Estimation et paiements enregistrés.", "success")
    return redirect(url_for("repairs.detail", repair_id=repair_id) + "#repair-billing")
