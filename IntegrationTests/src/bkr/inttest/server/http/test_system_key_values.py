# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.database import session
from bkr.server.model import Key_Value_Int, Key_Value_String


class SystemKeyValuesHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.system = data_setup.create_system(owner=self.owner)
            self.system.date_modified = datetime(2020, 1, 1)
            self.system.key_values_string.extend(
                [
                    Key_Value_String(data_setup.get_key_type("MODULE"), value)
                    for value in ("kvm", "cciss")
                ]
            )
            self.system.key_values_int.append(
                Key_Value_Int(data_setup.get_key_type("NR_DISKS"), 100)
            )
        self.url = get_server_base() + "systems/%s/key-values/" % self.system.fqdn
        self.s = requests.Session()

    def login(self):
        requests_login(self.s, user=self.owner.user_name, password="owner")

    def get(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        return response.json()["entries"]

    def get_pairs(self):
        return [(entry["key_name"], entry["key_value"]) for entry in self.get()]

    def add(self, key_name, key_value):
        return post_json(
            self.url, session=self.s, data={"key_name": key_name, "key_value": key_value}
        )

    def check_activity(self, action, old, new):
        with session.begin():
            session.refresh(self.system)
            entry = self.system.activity[0]
            self.assertEqual(
                (self.owner, "HTTP", action, "Key/Value", old, new),
                (
                    entry.user,
                    entry.service,
                    entry.action,
                    entry.field_name,
                    entry.old_value,
                    entry.new_value,
                ),
            )

    def test_lists_sorted_by_key_and_value(self):
        self.assertEqual(
            [("MODULE", "cciss"), ("MODULE", "kvm"), ("NR_DISKS", 100)], self.get_pairs()
        )
        self.assertEqual(3, len({entry["id"] for entry in self.get()}))

    def test_adds_a_string(self):
        self.login()
        response = self.add("MODULE", "ahci")
        self.assertEqual(201, response.status_code)
        self.assertIn(response.json(), self.get())
        self.assertIn(("MODULE", "ahci"), self.get_pairs())
        self.check_activity("Added", "", "MODULE/ahci")
        self.assertGreater(self.system.date_modified, datetime(2020, 1, 1))

    def test_adds_a_number(self):
        self.login()
        for value in (5, "6"):
            self.assertEqual(201, self.add("NR_DISKS", value).status_code)
        self.assertEqual(
            [("NR_DISKS", 5), ("NR_DISKS", 6), ("NR_DISKS", 100)], self.get_pairs()[2:]
        )

    def test_rejects_bad_values(self):
        self.login()
        for key_name, value in (
            ("NOT_A_KEY", "1"),
            (None, "1"),
            ("NR_DISKS", "many"),
            ("NR_DISKS", 1.5),
            ("NR_DISKS", True),
            ("NR_DISKS", None),
            ("NR_DISKS", 2**31),
            ("MODULE", ""),
            ("MODULE", 1),
            ("MODULE", None),
            ("MODULE", "x" * 65536),
        ):
            self.assertEqual(400, self.add(key_name, value).status_code, (key_name, value))
        self.assertEqual(3, len(self.get()))

    def test_deletes_only_the_given_one(self):
        self.login()
        for entry in self.get()[1:]:
            self.assertEqual(204, self.s.delete(self.url + entry["id"]).status_code)
        self.assertEqual([("MODULE", "cciss")], self.get_pairs())
        self.check_activity("Removed", "NR_DISKS/100", "")
        self.assertEqual(404, self.s.delete(self.url + entry["id"]).status_code)

    def test_only_editors_can_change(self):
        id = self.get()[0]["id"]

        def statuses():
            return [
                self.add("MODULE", "ahci").status_code,
                self.s.delete(self.url + id).status_code,
            ]

        self.assertEqual([401, 401], statuses())
        with session.begin():
            user = data_setup.create_user(password="password")
        requests_login(self.s, user, "password")
        self.assertEqual([403, 403], statuses())
        self.assertEqual(3, len(self.get()))

    def test_unknown_system(self):
        self.assertEqual(
            404, self.s.get(get_server_base() + "systems/notexist.invalid/key-values/").status_code
        )

    def test_rejects_a_missing_field(self):
        self.login()
        for data in ({"key_name": "MODULE"}, {"key_value": "ahci"}):
            response = post_json(self.url, session=self.s, data=data)
            self.assertEqual(400, response.status_code, data)

    def test_rejects_a_body_which_is_not_json(self):
        self.login()
        response = self.s.post(self.url, data={"key_name": "MODULE", "key_value": "ahci"})
        self.assertEqual(415, response.status_code)
