import unittest
from tests import test_auth_v012 as account_fixture
from montek.db import get_db


class TaskRoleTests(unittest.TestCase):
    post=account_fixture.AccountTests.post
    bootstrap=account_fixture.AccountTests.bootstrap
    create_member=account_fixture.AccountTests.create_member
    login=account_fixture.AccountTests.login
    member=account_fixture.AccountTests.member
    user=account_fixture.AccountTests.user

    def setUp(self):
        account_fixture.AccountTests.setUp(self)
        self.bootstrap()
        self.tech=self.member('tech')
        self.other=self.member('other')
        self.manager=self.member('manager','admin')
        self.tech_id=self.user('tech')['id']
        self.other_id=self.user('other')['id']

    def tearDown(self):
        account_fixture.AccountTests.tearDown(self)

    def task(self,owner='',client=None,title='Shared task'):
        self.post('/tasks',{'title':title,'due':'2030-01-01','priority':'normal',
                           'owner_user_id':str(owner),'created_by':'Spoof'},client=client)
        with self.app.app_context():
            return dict(get_db().execute('SELECT * FROM tasks ORDER BY id DESC LIMIT 1').fetchone())

    def test_creator_is_authenticated_and_assignment_is_stable(self):
        task=self.task(self.tech_id,self.manager)
        self.assertEqual(task['creator_user_id'],self.user('manager')['id'])
        self.assertEqual(task['created_by'],'Member manager')
        self.assertEqual(task['owner_user_id'],self.tech_id)
        self.post(f"/tasks/{task['id']}/edit",{'title':'Changed','due':'2031-01-01','owner_user_id':''},client=self.manager)
        with self.app.app_context():
            row=get_db().execute('SELECT * FROM tasks WHERE id=?',(task['id'],)).fetchone()
            self.assertEqual(row['creator_user_id'],task['creator_user_id'])
            self.assertIsNone(row['owner_user_id'])

    def test_technician_lists_all_team_but_changes_only_own_or_shared(self):
        own=self.task(self.tech_id,title='OWN_VISIBLE')
        shared=self.task(title='SHARED_VISIBLE')
        other=self.task(self.other_id,title='OTHER_HIDDEN')
        for path in ('/tasks','/'):
            body=self.tech.get(path).get_data(as_text=True)
            if path=='/tasks':
                self.assertIn('OWN_VISIBLE',body); self.assertIn('SHARED_VISIBLE',body)
                self.assertIn('OTHER_HIDDEN',body)
                self.assertNotIn(f"action=\"/tasks/{other['id']}/toggle\"",body)
            else:
                self.assertNotIn('OTHER_HIDDEN',body)
                self.assertNotIn('SHARED_VISIBLE',body)
        self.assertEqual(self.post(f"/tasks/{other['id']}/toggle",{'done':'1'},client=self.tech).status_code,404)
        self.assertEqual(self.post(f"/tasks/{other['id']}/edit",{'title':'Bad','due':'2030-01-01'},client=self.tech).status_code,404)
        for task in (own,shared):
            self.assertEqual(self.post(f"/tasks/{task['id']}/toggle",{'done':'1'},client=self.tech).status_code,302)

    def test_technician_cannot_assign_another_member(self):
        response=self.post('/tasks',{'title':'Blocked','due':'2030-01-01','priority':'normal',
                                   'owner_user_id':str(self.other_id)},client=self.tech)
        self.assertEqual(response.status_code,403)
        with self.app.app_context(): self.assertEqual(get_db().execute('SELECT count(*) FROM tasks').fetchone()[0],0)

    def test_toggle_explicit_state_is_idempotent_and_json(self):
        task=self.task(self.tech_id)
        for _ in range(2):
            result=self.post(f"/tasks/{task['id']}/toggle",{'done':'1'},client=self.tech,headers={'Accept':'application/json'})
            self.assertEqual(result.json,{'id':task['id'],'done':True})
        self.assertFalse(self.post(f"/tasks/{task['id']}/toggle",{'done':'0'},client=self.tech,headers={'Accept':'application/json'}).json['done'])
        self.assertEqual(self.post(f"/tasks/{task['id']}/toggle",{'done':'7'},client=self.tech).status_code,400)

    def test_role_views_hide_unavailable_controls(self):
        for client in (self.tech,):
            page=client.get('/tools').get_data(as_text=True)
            self.assertNotIn('href="/accounts"',page)
            self.assertNotIn('href="/database"',page)
            self.assertNotIn('href="/settings"',page)
            self.assertIn('href="/account/password"',page)
        for path in ('/stock','/clients','/tasks'):
            page=self.tech.get(path).get_data(as_text=True)
            self.assertNotIn('name="created_by"',page)
            if path=='/stock': self.assertNotIn('Préparer une commande',page)
            if path=='/clients': self.assertNotIn('Nouveau client',page)
        tools=self.client.get('/tools').get_data(as_text=True)
        self.assertIn('href="/settings"',tools)
        self.assertNotIn('href="/accounts"',tools)
        self.assertNotIn('href="/database"',tools)
        settings=self.client.get('/settings').get_data(as_text=True)
        self.assertIn('href="/accounts"',settings)
        self.assertIn('href="/database"',settings)

    def repair(self):
        result=self.post('/repairs/new',{'client':'Sample','contact':'sample@example.test','model':'MODEL-A',
                                        'problem':'Fault','location':'A1','due':'2030-01-01'})
        self.assertEqual(result.status_code,302)
        with self.app.app_context(): return get_db().execute('SELECT max(id) FROM repairs').fetchone()[0]

    def test_manager_assigns_device_and_technician_filters_own(self):
        repair_id=self.repair()
        path=f'/repairs/{repair_id}/assign'
        self.assertEqual(self.post(path,{'assigned_user_id':str(self.tech_id)},client=self.tech).status_code,403)
        self.assertEqual(self.post(path,{'assigned_user_id':str(self.tech_id),'expected_assignee':''},client=self.manager).status_code,302)
        self.assertIn('MODEL-A',self.tech.get('/repairs?mine=1').get_data(as_text=True))
        self.assertNotIn('MODEL-A',self.other.get('/repairs?mine=1').get_data(as_text=True))
        page=self.tech.get(f'/repairs/{repair_id}').get_data(as_text=True)
        self.assertIn('Member tech',page)
        self.assertNotIn(f'action="{path}"',page)

    def test_oversized_account_ids_are_validation_errors(self):
        result=self.post('/tasks',{'title':'Invalid','due':'2030-01-01','priority':'normal',
                                  'owner_user_id':'99999999999999999999'})
        self.assertEqual(result.status_code,302)
        repair_id=self.repair()
        self.assertEqual(self.post(f'/repairs/{repair_id}/assign',{'assigned_user_id':'99999999999999999999','expected_assignee':''}).status_code,302)


if __name__=='__main__': unittest.main()
