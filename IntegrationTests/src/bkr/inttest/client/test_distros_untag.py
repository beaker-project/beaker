# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup
from bkr.inttest.client import ClientTestCase, run_client
from bkr.server.database import session


class DistrosUntagTest(ClientTestCase):
    def test_untag_distro(self):
        with session.begin():
            self.distro = data_setup.create_distro(tags=["RELEASED", "STABLE"])
        run_client(["bkr", "distros-untag", "--name", self.distro.name, "RELEASED"])
        with session.begin():
            session.refresh(self.distro)
            self.assertEqual(self.distro.tags, ["STABLE"])
