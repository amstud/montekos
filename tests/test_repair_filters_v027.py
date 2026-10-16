"""Priority filtering and contextual estimation preserve scope and financial boundaries."""
import re
import unittest
from html import unescape
from urllib.parse import urlencode
from flask import template_rendered
from montek.db import get_db
from montek.services import create_repair
from tests import test_auth_v012 as accounts


class RepairFiltersV027Tests(unittest.TestCase):
    setUp=accounts.AccountTests.setUp
    tearDown=accounts.AccountTests.tearDown
    bootstrap=accounts.AccountTests.bootstrap
    create_member=accounts.AccountTests.create_member
    member=accounts.AccountTests.member
    user=accounts.AccountTests.user
    login=accounts.AccountTests.login
    post=accounts.AccountTests.post

    def repair(self,**changes):
        with self.app.app_context():
            repair_id=create_repair({'client':'Client filtre','contact':'5145550107','brand':'Apple',
                'model':'iPhone test','problem':'Écran cassé','device_type':'phone','accessories':'',
                'location':'Atelier B3','due':'2099-01-01'})
            if changes:
                get_db().execute('UPDATE repairs SET '+','.join(key+'=?' for key in changes)+' WHERE id=?',
                    (*changes.values(),repair_id))
                get_db().commit()
        return repair_id

    def capture(self,path='/repairs',client=None):
        contexts=[]
        def receive(sender,template,context,**extra): contexts.append(context)
        with template_rendered.connected_to(receive,self.app):
            response=(client or self.client).get(path)
        self.assertEqual(response.status_code,200)
        return response.get_data(as_text=True),contexts[-1]

    def test_urgent_includes_overdue_open_repairs_without_mutating_stored_priority(self):
        self.bootstrap()
        manual=self.repair(priority='urgent')
        overdue=self.repair(priority='low',due='2000-01-01')
        self.repair(priority='normal')
        self.repair(priority='low',due='2000-01-01',status='Prêt')
        self.repair(priority='urgent',due='2000-01-01',status='Remis')
        self.repair(priority='urgent',due='2000-01-01',status='Annulé')
        task_only=self.repair(priority='normal')
        with self.app.app_context():
            get_db().execute("INSERT INTO tasks(repair_id,title,due,priority,done) VALUES(?,'Urgent task','2099-01-01','urgent',0)",(task_only,))
            get_db().commit()
        html,context=self.capture('/repairs?priority=urgent')
        self.assertEqual({row['id'] for row in context['active_repairs']},{manual,overdue})
        self.assertEqual(context['handed_over_repairs'],[])
        self.assertEqual(context['cancelled_repairs'],[])
        row=next(row for row in context['active_repairs'] if row['id']==overdue)
        self.assertEqual(row['priority'],'low')
        self.assertTrue(row['list_overdue'])
        self.assertFalse(row['urgent'],'Derived lateness does not rewrite manual priority')
        self.assertIn('Urgent · en retard',html)
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT priority FROM repairs WHERE id=?',(overdue,)).fetchone()[0],'low')

    def test_each_filter_combines_search_assignee_scope_status_and_sort(self):
        self.bootstrap()
        admin_id=self.user('admin')['id']
        selected={priority:self.repair(priority=priority,assigned_user_id=admin_id) for priority in ('low','normal','high','urgent')}
        self.repair(priority='urgent',client='Another customer')
        for priority,repair_id in selected.items():
            query=urlencode({'priority':priority,'q':'Client filtre','mine':'1','assigned':admin_id,
                'active':'1','status':'À diagnostiquer','sort':'assigned','due':'2099-01-01'})
            html,context=self.capture('/repairs?'+query)
            self.assertEqual([row['id'] for row in context['active_repairs']],[repair_id])
            self.assertEqual(context['priority_filter'],priority)
            self.assertEqual(context['assigned_filter'],str(admin_id))
            self.assertEqual(context['sort_filter'],'assigned')
            self.assertIn('priority='+priority,html)
            self.assertIn('mine=1',html)
            self.assertIn('name="q" value="Client filtre"',html)

    def test_invalid_priority_is_rejected_and_priority_sort_groups_overdue_with_urgent(self):
        self.bootstrap()
        normal=self.repair(priority='normal')
        high=self.repair(priority='high')
        urgent=self.repair(priority='urgent')
        overdue=self.repair(priority='low',due='2000-01-01')
        _,context=self.capture('/repairs?sort=priority')
        self.assertEqual([row['id'] for row in context['active_repairs']],[overdue,urgent,high,normal])
        for bad in ('overdue','highest',"urgent' OR 1=1--"):
            self.assertEqual(self.client.get('/repairs?'+urlencode({'priority':bad})).status_code,302)

    def test_filters_remain_in_one_disclosure_with_labels_and_legacy_filters_preserved(self):
        self.bootstrap()
        html,_=self.capture('/repairs?q=Apple&mine=1&late=1&attention=1&active=1&priority=urgent&sort=priority')
        self.assertIn('data-repair-filters',html)
        self.assertIn('aria-controls="repair-filter-panel"',html)
        self.assertIn('id="repair-filter-panel"',html)
        filter_panel=html.split('id="repair-filter-panel"',1)[1].split('</details>',1)[0]
        for name in ('status','priority','assigned','sort','due'):
            self.assertIn('name="'+name+'"',filter_panel)
        for name in ('late','attention','mine'):
            self.assertIn('name="'+name+'" value="1"',filter_panel)
        self.assertIn('name="active" value="1" checked',filter_panel)
        self.assertIn('name="q" value="Apple"',filter_panel)
        self.assertIn('Urgente inclut les dossiers en retard.',filter_panel)
        priority_options=re.search(r'<select id="filter-repair-priority".*?</select>',filter_panel,re.S).group()
        self.assertEqual(re.findall(r'<option value="([^"]*)"',priority_options),['all','urgent','normal','low','high'])

    def test_estimate_itself_opens_inline_editor_but_never_edits_final_or_closed_amounts(self):
        self.bootstrap()
        technician=self.member('estimate-list-tech')
        new=self.repair()
        estimated=self.repair(estimated_price=12345)
        final=self.repair(final_price=15000,estimated_price=12345,status='Prêt')
        handed=self.repair(estimated_price=12345,status='Remis')
        cancelled=self.repair(estimated_price=12345,status='Annulé')
        html,_=self.capture('/repairs?sort=priority',client=technician)
        for repair_id,expected in ((new,''),(estimated,'12345')):
            row=html.split('data-repair-id="'+str(repair_id)+'"',1)[1].split('</article>',1)[0]
            self.assertIn('data-estimate-editor',row)
            self.assertIn(f'action="/repairs/{repair_id}/estimate"',row)
            self.assertIn('name="expected_estimate" value="'+expected+'"',row)
            self.assertIn('name="return_to" value="/repairs?sort=priority"',unescape(row))
            self.assertNotIn('name="final_price"',row)
            self.assertNotIn('name="repair_paid"',row)
        for repair_id in (final,handed,cancelled):
            row=html.split('data-repair-id="'+str(repair_id)+'"',1)[1].split('</article>',1)[0]
            self.assertNotIn('data-estimate-editor',row)
            self.assertNotIn('name="estimated_price"',row)
            self.assertIn(f'href="/repairs/{repair_id}#repair-billing"',row)


if __name__=='__main__': unittest.main()
