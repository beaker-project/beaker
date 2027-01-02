# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.model import Group, LabController, session


class LabcontrollerCreateTest(ClientTestCase):
    def test_lab_controller_create(self):
        fqdn = data_setup.unique_name("mylab%s")
        run_client(
            [
                "bkr",
                "labcontroller-create",
                "--fqdn",
                fqdn,
                "--user",
                "host/%s" % fqdn,
                "--email",
                "lab1@%s.com" % fqdn,
            ]
        )
        with session.begin():
            lc = LabController.by_name(fqdn)
            self.assertEqual(lc.user.user_name, "host/%s" % fqdn)
            self.assertEqual(lc.user.email_address, "lab1@%s.com" % fqdn)
            self.assertIn(Group.by_name("lab_controller"), lc.user.groups)
        # can't create duplicate lab controller
        try:
            run_client(
                [
                    "bkr",
                    "labcontroller-create",
                    "--fqdn",
                    fqdn,
                    "--user",
                    "host/%s" % fqdn,
                    "--email",
                    "lab1@%s.com" % fqdn,
                ]
            )
            self.fail("Must fail")
        except ClientError as e:
            self.assertIn("Lab Controller %s already exists" % fqdn, e.stderr_output)
