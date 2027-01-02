# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import DatabaseTestCase, data_setup
from bkr.server.database import session
from bkr.server.model import LabController, System


class TestLabController(DatabaseTestCase):
    def setUp(self):
        self.lc_fqdn = "lab.domain.com"
        with session.begin():
            lc = data_setup.create_labcontroller(fqdn=self.lc_fqdn)

    def test_lookup_secret_fqdn(self):
        with session.begin():
            system = data_setup.create_system(private=True)
        lab_controller_user = LabController.by_name(self.lc_fqdn).user
        system2 = System.by_fqdn(str(system.fqdn), user=lab_controller_user)
        self.assertEqual(system, system2)
