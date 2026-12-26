
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from bkr.server.database import session
from bkr.server.model import SystemStatus
from bkr.inttest import data_setup, get_server_base, DatabaseTestCase
from bkr.inttest.server.requests_utils import login as requests_login, post_json


class SystemCommandsHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for system commands:
    /systems/<fqdn>/commands/.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password=u'owner')
            self.system = data_setup.create_system(owner=self.owner, shared=True,
                    lab_controller=data_setup.create_labcontroller())
            data_setup.configure_system_power(self.system)
            self.unprivileged = data_setup.create_user(password=u'unprivileged')
            data_setup.create_running_job(system=self.system)

    def check_cannot_run_command(self, action, user, password, system, error_message):
        s = requests.Session()
        requests_login(s, user.user_name, password)
        response = post_json(get_server_base() +
                'systems/%s/commands/' % system.fqdn,
                session=s, data=dict(action=action))
        self.assertGreaterEqual(response.status_code, 400)
        self.assertIn(error_message, response.text)

    def test_cannot_power_when_not_logged_in(self):
        response = post_json(get_server_base() +
                'systems/%s/commands/' % self.system.fqdn,
                data=dict(action='on'))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.text, 'Authenticated user required')

    def test_cannot_power_without_permission(self):
        self.check_cannot_run_command('on', self.unprivileged, 'unprivileged',
                self.system, 'You do not have permission to control this system')

    # https://bugzilla.redhat.com/show_bug.cgi?id=740321
    def test_cannot_power_system_without_lc(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
            self.assertEqual(system.status, SystemStatus.manual)
        self.check_cannot_run_command('on', self.owner, 'owner', system,
                'System is not attached to a lab controller')

    def test_cannot_clear_netboot_without_permission(self):
        self.check_cannot_run_command('clear_netboot', self.unprivileged,
                'unprivileged', self.system,
                'You do not have permission to control this system')
