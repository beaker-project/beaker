# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup
from bkr.inttest.client import ClientTestCase, run_client
from bkr.server.database import session


class DistrosEditVersionTest(ClientTestCase):
    def test_edit_distro_version(self):
        with session.begin():
            distro = data_setup.create_distro()
        run_client(["bkr", "distros-edit-version", "--name", distro.name, "SillyVersion2.1"])
        with session.begin():
            session.refresh(distro)
            self.assertEqual(distro.osversion.osmajor.osmajor, "SillyVersion2")
            self.assertEqual(distro.osversion.osminor, "1")
