# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, post_json
from bkr.server.model import Activity, PowerType, session


class PowerTypesHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="notadmin")
            self.power_type = PowerType(data_setup.unique_name("beerpowered%s"))
            session.add(self.power_type)
            session.flush()
            self.power_type_id = self.power_type.id
            self.name = self.power_type.name
        self.url = get_server_base() + "power-types"
        self.s = requests.Session()

    def login_as_user(self):
        login(self.s, user=self.user.user_name, password="notadmin")

    def count_in_db(self, name):
        return session.query(PowerType).filter_by(name=name).count()

    def get_activity(self, action, name):
        return (
            session.query(Activity)
            .filter_by(field_name="PowerType", action=action, old_value=name)
            .one()
        )

    def test_lists_power_types(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        self.assertIn({"id": self.power_type_id, "name": self.name}, response.json()["entries"])

    def test_filters_power_types_by_query(self):
        response = self.s.get(self.url, params={"q": "name:%s" % self.name})
        response.raise_for_status()
        self.assertEqual(
            [{"id": self.power_type_id, "name": self.name}], response.json()["entries"]
        )

    def test_sorts_power_types(self):
        response = self.s.get(self.url, params={"sort_by": "id", "order": "desc"})
        response.raise_for_status()
        ids = [entry["id"] for entry in response.json()["entries"]]
        self.assertEqual(sorted(ids, reverse=True), ids)

    def test_gets_power_type(self):
        response = self.s.get("%s/%s" % (self.url, self.power_type_id))
        response.raise_for_status()
        self.assertEqual({"id": self.power_type_id, "name": self.name}, response.json())

    def test_get_returns_404_for_unknown_power_type(self):
        response = self.s.get(self.url + "/0")
        self.assertEqual(404, response.status_code)

    def test_creates_power_type(self):
        login(self.s)
        name = data_setup.unique_name("newpower%s")
        response = post_json(self.url, session=self.s, data={"name": name})
        self.assertEqual(201, response.status_code)
        self.assertEqual(name, response.json()["name"])
        self.assertEqual("%s/%s" % (self.url, response.json()["id"]), response.headers["Location"])
        with session.begin():
            self.assertEqual(1, self.count_in_db(name))
            activity = self.get_activity("Created", name)
            self.assertEqual("HTTP", activity.service)
            self.assertEqual(data_setup.ADMIN_USER, activity.user.user_name)

    def test_create_rejects_duplicate(self):
        login(self.s)
        response = post_json(self.url, session=self.s, data={"name": self.name})
        self.assertEqual(409, response.status_code)
        self.assertEqual("Power type %s already exists" % self.name, response.json()["detail"])
        with session.begin():
            self.assertEqual(1, self.count_in_db(self.name))

    def test_create_rejects_empty_name(self):
        login(self.s)
        response = post_json(self.url, session=self.s, data={"name": ""})
        self.assertEqual(400, response.status_code)

    def test_create_rejects_unknown_field(self):
        login(self.s)
        name = data_setup.unique_name("newpower%s")
        response = post_json(self.url, session=self.s, data={"name": name, "id": 1})
        self.assertEqual(400, response.status_code)
        with session.begin():
            self.assertEqual(0, self.count_in_db(name))

    def test_anonymous_cannot_create(self):
        name = data_setup.unique_name("newpower%s")
        response = post_json(self.url, session=self.s, data={"name": name})
        self.assertEqual(401, response.status_code)
        with session.begin():
            self.assertEqual(0, self.count_in_db(name))

    def test_non_admin_cannot_create(self):
        self.login_as_user()
        name = data_setup.unique_name("newpower%s")
        response = post_json(self.url, session=self.s, data={"name": name})
        self.assertEqual(403, response.status_code)
        with session.begin():
            self.assertEqual(0, self.count_in_db(name))

    def test_deletes_power_type(self):
        login(self.s)
        response = self.s.delete("%s/%s" % (self.url, self.power_type_id))
        self.assertEqual(204, response.status_code)
        with session.begin():
            self.assertEqual(0, self.count_in_db(self.name))
            activity = self.get_activity("Deleted", self.name)
            self.assertEqual("HTTP", activity.service)
            self.assertEqual(data_setup.ADMIN_USER, activity.user.user_name)

    def test_delete_returns_404_for_unknown_power_type(self):
        login(self.s)
        response = self.s.delete(self.url + "/0")
        self.assertEqual(404, response.status_code)

    def test_delete_rejects_power_type_used_by_a_system(self):
        with session.begin():
            system = data_setup.create_system(with_power=False)
            data_setup.configure_system_power(system, power_type=self.name)
        login(self.s)
        response = self.s.delete("%s/%s" % (self.url, self.power_type_id))
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            "Power type %s still referenced by 1 systems" % self.name, response.json()["detail"]
        )
        with session.begin():
            self.assertEqual(1, self.count_in_db(self.name))

    def test_anonymous_cannot_delete(self):
        response = self.s.delete("%s/%s" % (self.url, self.power_type_id))
        self.assertEqual(401, response.status_code)
        with session.begin():
            self.assertEqual(1, self.count_in_db(self.name))

    def test_non_admin_cannot_delete(self):
        self.login_as_user()
        response = self.s.delete("%s/%s" % (self.url, self.power_type_id))
        self.assertEqual(403, response.status_code)
        with session.begin():
            self.assertEqual(1, self.count_in_db(self.name))


class ParallelPowerTypesHTTPTest(DatabaseTestCase):
    @pytest.mark.real_commits
    def test_parallel_requests_create_one_power_type(self):
        url = get_server_base() + "power-types"
        name = data_setup.unique_name("parallel%s")
        sessions = [requests.Session() for _ in range(8)]
        for s in sessions:
            login(s)
        barrier = threading.Barrier(len(sessions))

        def create(s):
            barrier.wait()
            return post_json(url, session=s, data={"name": name}).status_code

        with ThreadPoolExecutor(len(sessions)) as executor:
            statuses = list(executor.map(create, sessions))
        self.assertEqual([201] + [409] * 7, sorted(statuses))
        with session.begin():
            self.assertEqual(1, session.query(PowerType).filter_by(name=name).count())
