# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientTestCase, run_client


class SystemDetailsTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.system = data_setup.create_system()

    def test_system_details_prints_json_by_default(self):
        out = run_client(["bkr", "system-details", self.system.fqdn])
        self.assertEqual(json.loads(out)["fqdn"], self.system.fqdn)

    def test_system_details_json(self):
        out = run_client(["bkr", "system-details", "--format", "json", self.system.fqdn])
        self.assertTrue(len(out) > 0)

        # Make sure you got what you asked for
        payload = json.loads(out)
        self.assertEqual(payload["fqdn"], self.system.fqdn)
