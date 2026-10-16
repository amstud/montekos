"""Repair priorities and post-intake assignment are explicit, scoped and conflict safe."""
import unittest
from flask import template_rendered
from tests import test_auth_v012 as accounts
from montek.db import get_db
from montek.services import create_repair


class PriorityAndAssignmentV026Tests(unittest.TestCase):
    setUp=accounts.AccountTests.setUp
    tearDown=accounts.AccountTests.tearDown
    post=accounts.AccountTests.post
    bootstrap=accounts.AccountTests.bootstrap
    create_member=accounts.AccountTests.create_member
    member=accounts.AccountTests.member
    user=accounts.AccountTests.user
    login=accounts.AccountTests.login

    def prepare(self):
        self.bootstrap()
        self.tech=self.member('tech')
        self.desk=self.member('desk','front_desk')
        self.tech_id=self.user('tech')['id']
        self.desk_id=self.user('desk')['id']

    def repair(self,**changes):
        with self.app.app_context():
            repair_id=create_repair({'client':'Client test','contact':'5145550107','brand':'Lenovo',
                'model':'ThinkPad','problem':'Battery','device_type':'laptop','accessories':'',
                'location':'Atelier','due':'2099-01-01'})
            if changes:
                get_db().execute('UPDATE repairs SET '+','.join(key+'=?' for key in changes)+' WHERE id=?',
                    (*changes.values(),repair_id))
                get_db().commit()
        return repair_id

    def saved(self,repair_id):
        with self.app.app_context():
            return dict(get_db().execute('SELECT * FROM repairs WHERE id=?',(repair_id,)).fetchone())

    def context(self,path='/repairs',client=None):
        contexts=[]
        def receive(sender,template,context,**extra):
            contexts.append(context)
        with template_rendered.connected_to(receive,self.app):
            response=(client or self.client).get(path)
        self.assertEqual(response.status_code,200)
        return response.get_data(as_text=True),contexts[-1]

    def test_technician_can_change_each_priority_without_changing_task_priority(self):
        self.prepare()
        repair_id=self.repair()
        with self.app.app_context():
            get_db().execute("INSERT INTO tasks(repair_id,title,due,priority,done) VALUES(?,'Urgent task','2099-01-01','urgent',0)",(repair_id,))
            get_db().commit()
        previous='normal'
        for priority in ('low','normal','high','urgent'):
            response=self.post(f'/repairs/{repair_id}/priority',{'priority':priority,'expected_priority':previous},client=self.tech)
            self.assertEqual(response.status_code,302)
            self.assertEqual(self.saved(repair_id)['priority'],priority)
            previous=priority
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT priority FROM tasks').fetchone()[0],'urgent')
            self.assertEqual(get_db().execute("SELECT count(*) FROM events WHERE description LIKE 'Priorité : %'").fetchone()[0],4)

    def test_stale_missing_invalid_and_closed_priority_posts_preserve_state(self):
        self.prepare()
        repair_id=self.repair(priority='high')
        for values,expected_code in (({'priority':'low','expected_priority':'normal'},409),({'priority':'low'},409),
            ({'priority':'highest','expected_priority':'high'},302)):
            self.assertEqual(self.post(f'/repairs/{repair_id}/priority',values).status_code,expected_code)
            self.assertEqual(self.saved(repair_id)['priority'],'high')
        for status in ('Remis','Annulé'):
            closed_id=self.repair(status=status,priority='high')
            self.assertEqual(self.post(f'/repairs/{closed_id}/priority',{'priority':'low','expected_priority':'high'}).status_code,409)
            self.assertEqual(self.saved(closed_id)['priority'],'high')

    def test_front_desk_assigns_reassigns_and_unassigns_existing_dossier(self):
        self.prepare()
        repair_id=self.repair()
        expected=''
        for value in (str(self.tech_id),str(self.desk_id),''):
            response=self.post(f'/repairs/{repair_id}/assign',{'assigned_user_id':value,'expected_assignee':expected,
                'return_to':'/repairs?sort=assigned&assigned=all'},client=self.desk)
            self.assertEqual(response.status_code,302)
            self.assertEqual(response.location,'/repairs?sort=assigned&assigned=all')
            self.assertEqual(self.saved(repair_id)['assigned_user_id'],int(value) if value else None)
            expected=value

    def test_assignment_guard_permissions_stale_inactive_and_closed(self):
        self.prepare()
        repair_id=self.repair()
        data={'assigned_user_id':str(self.tech_id),'expected_assignee':''}
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',data,client=self.tech).status_code,403)
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',data,client=self.desk).status_code,302)
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',data,client=self.desk).status_code,409)
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',{'assigned_user_id':''},client=self.desk).status_code,409)
        with self.app.app_context():
            get_db().execute('UPDATE users SET active=0 WHERE id=?',(self.tech_id,))
            get_db().commit()
        other=self.repair()
        self.assertEqual(self.post(f'/repairs/{other}/assign',data,client=self.desk).status_code,302)
        self.assertIsNone(self.saved(other)['assigned_user_id'])
        # Keeping an inactive historical assignee is a no-op; clearing remains possible.
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',{'assigned_user_id':str(self.tech_id),
            'expected_assignee':str(self.tech_id)},client=self.desk).status_code,302)
        for status in ('Remis','Annulé'):
            closed_id=self.repair(status=status)
            self.assertEqual(self.post(f'/repairs/{closed_id}/assign',data,client=self.desk).status_code,409)

    def test_filters_accept_active_inactive_unassigned_and_preserve_search_status_and_mine(self):
        self.prepare()
        admin_id=self.user('admin')['id']
        tech_repair=self.repair(assigned_user_id=self.tech_id)
        mine=self.repair(assigned_user_id=admin_id)
        unassigned=self.repair()
        with self.app.app_context():
            get_db().execute('UPDATE users SET active=0 WHERE id=?',(self.tech_id,))
            get_db().commit()
        _,context=self.context(f'/repairs?assigned={self.tech_id}')
        self.assertEqual([r['id'] for r in context['active_repairs']],[tech_repair])
        self.assertEqual(context['assigned_filter'],str(self.tech_id))
        _,context=self.context('/repairs?assigned=unassigned')
        self.assertEqual([r['id'] for r in context['active_repairs']],[unassigned])
        html,context=self.context('/repairs?mine=1&assigned=all&sort=priority&q=ThinkPad&active=1&late=0')
        self.assertEqual([r['id'] for r in context['active_repairs']],[mine])
        for value in ('q=ThinkPad','sort=priority','assigned=all','active=1','late=0'):
            self.assertIn(value,html)
        self.assertIn('name="assigned"',html)
        self.assertIn('name="sort"',html)

    def test_sort_priority_then_due_then_id_and_assignee_name(self):
        self.prepare()
        normal=self.repair(priority='normal',assigned_user_id=self.tech_id)
        low=self.repair(priority='low')
        high=self.repair(priority='high',assigned_user_id=self.desk_id)
        urgent1=self.repair(priority='urgent',due='2099-01-02',assigned_user_id=self.user('admin')['id'])
        urgent2=self.repair(priority='urgent',due='2099-01-01',assigned_user_id=self.user('admin')['id'])
        _,context=self.context('/repairs?sort=priority')
        self.assertEqual([r['id'] for r in context['active_repairs']],[urgent2,urgent1,high,normal,low])
        _,context=self.context('/repairs?sort=assigned')
        self.assertEqual([r['id'] for r in context['active_repairs']],[urgent2,urgent1,high,normal,low])
        for query in ('assigned=invalid','assigned=-1','assigned=999999','sort=priority;DROP+TABLE+repairs'):
            self.assertEqual(self.client.get('/repairs?'+query).status_code,302)
        self.assertEqual(self.saved(normal)['priority'],'normal')

    def test_list_priority_is_explicit_and_not_inferred_from_live_tasks(self):
        self.prepare()
        explicit=self.repair(priority='low')
        urgent=self.repair(priority='urgent')
        with self.app.app_context():
            get_db().execute("INSERT INTO tasks(repair_id,title,due,priority,done) VALUES(?,'Urgent task','2099-01-01','urgent',0)",(explicit,))
            get_db().commit()
        html,context=self.context()
        rows={r['id']:r for r in context['active_repairs']}
        self.assertFalse(rows[explicit]['urgent'])
        self.assertTrue(rows[urgent]['urgent'])
        self.assertIn('priority-low',html)
        self.assertIn('priority-urgent',html)

    def test_attention_filter_and_home_include_future_explicit_urgent_exclude_closed(self):
        self.prepare()
        urgent=self.repair(priority='urgent')
        self.repair(priority='urgent',status='Remis')
        self.repair(priority='urgent',status='Annulé')
        _,context=self.context('/repairs?attention=1')
        self.assertEqual([r['id'] for r in context['active_repairs']],[urgent])
        self.assertEqual(context['handed_over_repairs'],[])
        self.assertEqual(context['cancelled_repairs'],[])
        _,home=self.context('/')
        self.assertEqual(home['urgent'],1)

    def test_inline_and_detail_controls_are_visible_scoped_and_local_return_only(self):
        self.prepare()
        repair_id=self.repair()
        html,_=self.context(f'/repairs/{repair_id}')
        self.assertIn('class="repair-owner-form"',html)
        self.assertIn('class="repair-priority-form"',html)
        self.assertIn('name="expected_assignee" value=""',html)
        self.assertNotIn('<summary>Attribuée à</summary>',html)
        tech_html,_=self.context('/repairs',client=self.tech)
        self.assertIn(f'action="/repairs/{repair_id}/priority"',tech_html)
        self.assertNotIn(f'action="/repairs/{repair_id}/assign"',tech_html)
        for target in ('https://example.test/steal','//example.test/steal','/account/language'):
            response=self.post(f'/repairs/{repair_id}/priority',{'priority':'normal','expected_priority':'normal','return_to':target})
            self.assertEqual(response.location,f'/repairs/{repair_id}')

    def test_list_diagnostic_waiver_uses_same_effective_amount_rules_as_dossier(self):
        self.prepare()
        valid=self.repair(estimated_price=5000,diagnostic_waived=1)
        no_amount=self.repair(diagnostic_waived=1)
        zero=self.repair(final_price=0,estimated_price=5000,diagnostic_waived=1)
        cancelled=self.repair(final_price=5000,diagnostic_waived=1,status='Annulé')
        already_paid=self.repair(final_price=5000,diagnostic_waived=1,diagnostic_paid=1)
        html,context=self.context()
        rows={r['id']:r for r in context['active_repairs']+context['cancelled_repairs']}
        self.assertTrue(rows[valid]['list_diagnostic_waived'])
        for repair_id in (no_amount,zero,cancelled,already_paid):
            self.assertFalse(rows[repair_id]['list_diagnostic_waived'])
        self.assertIn('Diagnostic · Offert',html)


if __name__=='__main__':
    unittest.main()
