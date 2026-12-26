
# vim: set fileencoding=utf-8:

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from six.moves import range
from bkr.inttest import data_setup, get_server_base, DatabaseTestCase
from bkr.inttest.server.requests_utils import login as requests_login, patch_json
from bkr.server.database import session
from bkr.server.model import SystemStatus

class SystemStatusHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by bkr system-status.
    """

    def test_it(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=data_setup.create_labcontroller(),
                                              status=SystemStatus.manual)
            reserved_by = data_setup.create_user(u'dracula')
            loaned_to = data_setup.create_user(u'wolfman')
            system.reserve_manually(user=reserved_by, service=u'testdata')
            system.loaned = loaned_to
            system.loan_comment = u'For evil purposes'
        response = requests.get(get_server_base() + 'systems/%s/status' % system.fqdn)
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json['condition'], 'Manual')
        reservation_info = json['current_reservation']
        self.assertEqual(reservation_info['user_name'], u'dracula') # Beaker 0.15.3
        self.assertEqual(reservation_info['user']['user_name'], 'dracula') # Beaker 19
        loan_info = json['current_loan']
        self.assertEqual(loan_info['recipient'], u'wolfman') # Beaker 0.15.3
        self.assertEqual(loan_info['recipient_user']['user_name'], 'wolfman') # Beaker 19
        self.assertEqual(loan_info['comment'], u'For evil purposes')

class SystemActivityHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for system activity.
    """

    # https://bugzilla.redhat.com/show_bug.cgi?id=1193746
    def test_enforced_pagination_redirect(self):
        with session.begin():
            system = data_setup.create_system()
            # need >500 activity rows to trigger forced pagination
            for _ in range(501):
                system.record_activity(service=u'testdata',
                        field=u'nonsense', action=u'poke')
        original_url = (get_server_base() +
                'systems/%s/activity/?q=action:poke' % system.fqdn)
        expected_redirect = (get_server_base() +
                'systems/%s/activity/?q=action:poke&page_size=20' % system.fqdn)
        response = requests.get(original_url, allow_redirects=False,
                headers={'Accept': 'application/json'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers['Location'], expected_redirect)
        # For completeness, the same thing with no query params.
        original_url = (get_server_base() +
                'systems/%s/activity/' % system.fqdn)
        expected_redirect = (get_server_base() +
                'systems/%s/activity/?page_size=20' % system.fqdn)
        response = requests.get(original_url, allow_redirects=False,
                headers={'Accept': 'application/json'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers['Location'], expected_redirect)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1401964
    def test_filter_by_activity_id_range(self):
        with session.begin():
            system = data_setup.create_system()
            excluded_activity = system.record_activity(service=u'testdata',
                    field=u'nonsense', action=u'fire')
            included_activity = system.record_activity(service=u'testdata',
                    field=u'nonsense', action=u'fire')
        url = (get_server_base() +
                'systems/%s/activity/?q=id:[%s TO *]' %
                (system.fqdn, included_activity.id))
        response = requests.get(url, allow_redirects=False,
                headers={'Accept': 'application/json'})
        results = [activity['id'] for activity in response.json()['entries']]
        self.assertIn(included_activity.id, results)
        self.assertNotIn(excluded_activity.id, results)

class SystemRenameHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for renaming a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system()

    def check_rejects_fqdn(self, fqdn):
        s = requests.Session()
        requests_login(s)
        response = patch_json(get_server_base() + 'systems/%s/' % self.system.fqdn,
                session=s, data=dict(fqdn=fqdn))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.text, u'Invalid FQDN for system: %s' % fqdn)

    def test_rejects_malformed_fqdn(self):
        self.check_rejects_fqdn(u'lol...?')

    def test_rejects_non_ascii_chars_in_fqdn(self):
        self.check_rejects_fqdn(u'löööööl')

class SystemExecutedTasksHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for tasks executed on a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system(
                    lab_controller=data_setup.create_labcontroller())

    def get_task_ids(self, **params):
        response = requests.get(get_server_base() +
                'systems/%s/executed-tasks/' % self.system.fqdn,
                params=params, headers={'Accept': 'application/json'})
        response.raise_for_status()
        return [entry['id'] for entry in response.json()['entries']]

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_sort_executed_tasks(self):
        with session.begin():
            jobs = [data_setup.create_completed_job(system=self.system),
                    data_setup.create_completed_job(system=self.system),
                    data_setup.create_running_job(system=self.system)]
            ids = [task.id for job in jobs
                    for task in job.recipesets[0].recipes[0].tasks]
        self.assertEqual(self.get_task_ids(), sorted(ids, reverse=True))
        self.assertEqual(self.get_task_ids(sort_by='id', order='asc'), sorted(ids))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_filter_executed_tasks(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
            job = data_setup.create_completed_job(system=self.system,
                    distro_tree=distro_tree)
            data_setup.create_completed_job(system=self.system,
                    distro_tree=data_setup.create_distro_tree())
            ids = [task.id for task in job.recipesets[0].recipes[0].tasks]
        self.assertEqual(sorted(self.get_task_ids(q='"%s"' % distro_tree.distro.name)),
                sorted(ids))

class SystemNotifyCcHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for the notify CC list of a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system()
        self.requests_session = requests.Session()
        requests_login(self.requests_session)

    def change_cc(self, method, email):
        response = self.requests_session.request(method, get_server_base() +
                'systems/%s/cc/%s' % (self.system.fqdn, email))
        response.raise_for_status()
        return response.json()['notify_cc']

    def check_activity(self, activity, action, old, new):
        self.assertEqual(activity.field_name, u'Cc')
        self.assertEqual(activity.service, u'HTTP')
        self.assertEqual(activity.action, action)
        self.assertEqual(activity.old_value, old)
        self.assertEqual(activity.new_value, new)

    def test_add_cc(self):
        with session.begin():
            self.system.cc = []
        self.change_cc('PUT', 'roy.baty@pkd.com')
        self.assertEqual(set(self.change_cc('PUT', 'deckard@police.gov')),
                set([u'roy.baty@pkd.com', u'deckard@police.gov']))
        with session.begin():
            session.expire_all()
            self.assertEqual(set(self.system.cc),
                    set([u'roy.baty@pkd.com', u'deckard@police.gov']))
            self.check_activity(self.system.activity[0], u'Added',
                    None, u'deckard@police.gov')
            self.check_activity(self.system.activity[1], u'Added',
                    None, u'roy.baty@pkd.com')

    def test_remove_cc(self):
        with session.begin():
            self.system.cc = [u'roy.baty@pkd.com', u'deckard@police.gov']
        self.change_cc('DELETE', 'roy.baty@pkd.com')
        self.assertEqual(self.change_cc('DELETE', 'deckard@police.gov'), [])
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.cc, [])
            self.check_activity(self.system.activity[0], u'Removed',
                    u'deckard@police.gov', None)
            self.check_activity(self.system.activity[1], u'Removed',
                    u'roy.baty@pkd.com', None)
