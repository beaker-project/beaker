# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import json
from datetime import timedelta

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.model import SystemActivity


class SystemHistoryListTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.user = data_setup.create_user()
        self.system = data_setup.create_system()
        self.now = utcnow().replace(microsecond=0)

    def add_activity(self, created, new_value, user=None):
        activity = SystemActivity(user, "HTTP", "Changed", "Lender", "old", new_value)
        activity.created = created
        self.system.activity.append(activity)

    def get_history(self, *args):
        history = json.loads(run_client(["bkr", "system-history-list", self.system.fqdn, *args]))
        return [history[str(i)] for i in range(len(history))]

    @with_transaction
    def add_old_and_new_activity(self):
        self.add_activity(self.now - timedelta(days=3), "three days old")
        self.add_activity(self.now - timedelta(hours=25), "25 hours old")
        self.add_activity(self.now - timedelta(hours=23), "23 hours old", user=self.user)
        self.add_activity(self.now - timedelta(hours=1), "one hour old")

    def test_lists_the_last_24_hours(self):
        self.add_old_and_new_activity()
        history = self.get_history()
        self.assertEqual(
            ["23 hours old", "one hour old"], [entry["new_value"] for entry in history]
        )
        self.assertEqual(
            {
                "created": (self.now - timedelta(hours=23)).strftime("%Y%m%dT%H:%M:%S"),
                "user": self.user.user_name,
                "service": "HTTP",
                "action": "Changed",
                "field_name": "Lender",
                "old_value": "old",
                "new_value": "23 hours old",
            },
            history[0],
        )
        self.assertIsNone(history[1]["user"])

    def test_since(self):
        self.add_old_and_new_activity()
        since = (self.now - timedelta(days=3)).strftime("%Y-%m-%d")
        self.assertEqual(4, len(self.get_history("--since", since)))
        since = (self.now + timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertEqual([], self.get_history("--since", since))

    def test_long_history(self):
        with_transaction(self.add_long_history)()
        self.assertEqual(
            [str(i) for i in range(1001)], [entry["new_value"] for entry in self.get_history()]
        )

    def add_long_history(self):
        for i in range(1001):
            self.add_activity(self.now, str(i))

    def test_unknown_system(self):
        with self.assertRaises(ClientError) as raised:
            run_client(["bkr", "system-history-list", "no-such-system.invalid"])
        self.assertEqual(1, raised.exception.status)
