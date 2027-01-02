# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime
from decimal import Decimal

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json
from bkr.server.database import session
from bkr.server.model import LabInfo


class SystemLabInfoHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.system = data_setup.create_system(owner=self.owner)
            self.system.date_modified = datetime(2020, 1, 1)
            self.system.labinfo = LabInfo(orig_cost=Decimal("1000.50"), dimensions="1U", weight=7)
        self.url = get_server_base() + "systems/%s/lab-info" % self.system.fqdn
        self.s = requests.Session()

    def login(self):
        requests_login(self.s, user=self.owner.user_name, password="owner")

    def update(self, **data):
        return patch_json(self.url, session=self.s, data=data)

    def test_gets_lab_info(self):
        self.assertEqual(
            {
                "orig_cost": 1000.5,
                "curr_cost": None,
                "dimensions": "1U",
                "weight": 7,
                "wattage": None,
                "cooling": None,
            },
            self.s.get(self.url).json(),
        )

    def test_updates_and_records_only_changes(self):
        self.login()
        response = self.update(
            orig_cost=1000.5, curr_cost=19.99, dimensions="2U", weight=7, wattage=None
        )
        self.assertEqual(200, response.status_code)
        self.assertEqual(
            {
                "orig_cost": 1000.5,
                "curr_cost": 19.99,
                "dimensions": "2U",
                "weight": 7,
                "wattage": None,
                "cooling": None,
            },
            response.json(),
        )
        self.assertEqual(response.json(), self.s.get(self.url).json())
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(
                {
                    ("HTTP", "Changed", "curr_cost", None, "19.99"),
                    ("HTTP", "Changed", "dimensions", "1U", "2U"),
                },
                {
                    (
                        entry.service,
                        entry.action,
                        entry.field_name,
                        entry.old_value,
                        entry.new_value,
                    )
                    for entry in self.system.activity
                },
            )
            self.assertGreater(self.system.date_modified, datetime(2020, 1, 1))

    def test_null_clears_a_value(self):
        self.login()
        self.assertIsNone(self.update(dimensions=None).json()["dimensions"])
        self.assertIsNone(self.s.get(self.url).json()["dimensions"])

    def test_system_without_lab_info(self):
        with session.begin():
            self.system.labinfo = None
        self.login()
        self.assertEqual({None}, set(self.s.get(self.url).json().values()))
        self.assertEqual(500, self.update(wattage=500).json()["wattage"])
        self.assertEqual(500, self.s.get(self.url).json()["wattage"])

    def test_rejects_bad_values(self):
        self.login()
        for name, value in (
            ("orig_cost", "100"),
            ("orig_cost", True),
            ("curr_cost", 10**14),
            ("curr_cost", float("nan")),
            ("dimensions", 1),
            ("dimensions", "x" * 256),
            ("weight", 1.5),
            ("wattage", "x"),
            ("cooling", 10**10),
        ):
            response = self.update(**{"wattage": 1, name: value})
            self.assertEqual(400, response.status_code, (name, value))
        self.assertIsNone(self.s.get(self.url).json()["wattage"])

    def test_only_editors_can_change(self):
        self.assertEqual(401, self.update(weight=1).status_code)
        with session.begin():
            user = data_setup.create_user(password="password")
        requests_login(self.s, user, "password")
        self.assertEqual(403, self.update(weight=1).status_code)
        self.assertEqual(7, self.s.get(self.url).json()["weight"])

    def test_rounds_costs(self):
        self.login()
        response = self.update(orig_cost=10, curr_cost=0.126)
        self.assertEqual(200, response.status_code)
        self.assertEqual((10, 0.13), (response.json()["orig_cost"], response.json()["curr_cost"]))
        self.assertEqual(response.json(), self.s.get(self.url).json())

    def test_unknown_system(self):
        self.login()
        url = get_server_base() + "systems/notexist.invalid/lab-info"
        self.assertEqual(404, self.s.get(url).status_code)
        self.assertEqual(404, patch_json(url, session=self.s, data={"weight": 1}).status_code)

    def test_rejects_a_body_which_is_not_json(self):
        self.login()
        self.assertEqual(415, self.s.patch(self.url, data={"weight": 1}).status_code)

    def test_rejects_unknown_fields(self):
        self.login()
        self.assertEqual(400, self.update(weight=1, color="red").status_code)
        self.assertEqual(7, self.s.get(self.url).json()["weight"])
