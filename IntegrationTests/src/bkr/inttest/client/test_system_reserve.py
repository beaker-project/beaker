# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientError, ClientTestCase, create_client_config, run_client
from bkr.server.database import session
from bkr.server.model import SystemStatus


class SystemReserveTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.user = data_setup.create_user(password="password")
        self.config = create_client_config(username=self.user.user_name, password="password")
        self.system = data_setup.create_system(status=SystemStatus.manual)

    def test_reserves_the_system(self):
        out = run_client(["bkr", "system-reserve", self.system.fqdn], config=self.config)
        self.assertEqual("", out)
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(self.user, self.system.user)
            self.assertEqual("manual", self.system.open_reservation.type)

    def test_system_which_is_not_manual(self):
        with session.begin():
            self.system.lab_controller = data_setup.create_labcontroller()
            self.system.status = SystemStatus.automated
        with self.assertRaises(ClientError) as raised:
            run_client(["bkr", "system-reserve", self.system.fqdn], config=self.config)
        self.assertIn("Cannot manually reserve", raised.exception.stderr_output)

    def test_unknown_system(self):
        with self.assertRaises(ClientError) as raised:
            run_client(["bkr", "system-reserve", "no-such-system.invalid"], config=self.config)
        self.assertEqual(1, raised.exception.status)
