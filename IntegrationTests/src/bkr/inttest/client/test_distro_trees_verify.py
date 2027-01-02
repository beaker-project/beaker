# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientTestCase, run_client


class DistroTreesVerifyTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.dodgy_lc = data_setup.create_labcontroller(fqdn="dodgylc.example.invalid")
        self.distro_tree = data_setup.create_distro_tree()
        for lca in list(self.distro_tree.lab_controller_assocs):
            if lca.lab_controller == self.dodgy_lc:
                self.distro_tree.lab_controller_assocs.remove(lca)

    def test_verify_distro(self):
        output = run_client(["bkr", "distro-trees-verify", "--name", self.distro_tree.distro.name])
        lines = output.splitlines()
        self.assertTrue(self.distro_tree.distro.name in lines[0])
        self.assertEqual(lines[1], "missing from labs ['dodgylc.example.invalid']")
