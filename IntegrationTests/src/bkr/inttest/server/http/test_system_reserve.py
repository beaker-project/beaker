# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base, with_transaction
from bkr.inttest.assertions import assert_durations_not_overlapping
from bkr.inttest.server.requests_utils import login, post_json
from bkr.server.database import session
from bkr.server.model import SystemStatus, User


class SystemReserveHTTPTest(DatabaseTestCase):
    @with_transaction
    def setUp(self):
        self.user = data_setup.create_user(password="password")
        self.system = data_setup.create_system(
            owner=User.by_user_name(data_setup.ADMIN_USER),
            status=SystemStatus.manual,
            shared=True,
        )
        self.url = get_server_base() + "systems/%s/reservations/" % self.system.fqdn

    def login(self):
        s = requests.Session()
        login(s, self.user.user_name, "password")
        return s

    def assert_reserved(self, service):
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(self.user, self.system.user)
            self.assertEqual("manual", self.system.reservations[0].type)
            self.assertEqual(self.user, self.system.reservations[0].user)
            self.assertIsNone(self.system.reservations[0].finish_time)
            assert_durations_not_overlapping(self.system.reservations)
            activity = self.system.activity[0]
            self.assertEqual("Reserved", activity.action)
            self.assertEqual("User", activity.field_name)
            self.assertEqual(self.user, activity.user)
            self.assertEqual(self.user.user_name, activity.new_value)
            self.assertEqual(service, activity.service)

    def test_anonymous_cannot_reserve(self):
        response = post_json(self.url, data={})
        self.assertEqual(401, response.status_code)

    def test_cannot_reserve_automated_system(self):
        with session.begin():
            self.system.lab_controller = data_setup.create_labcontroller()
            self.system.status = SystemStatus.automated
        response = post_json(self.url, session=self.login(), data={})
        self.assertEqual(400, response.status_code)
        self.assertIn("Cannot manually reserve automated system", response.text)

    def test_cannot_reserve_system_in_use(self):
        with session.begin():
            self.system.user = User.by_user_name(data_setup.ADMIN_USER)
        response = post_json(self.url, session=self.login(), data={})
        self.assertEqual(400, response.status_code)
        self.assertIn("already reserved", response.text)

    def test_reserve_system(self):
        response = post_json(self.url, session=self.login(), data={})
        response.raise_for_status()
        self.assert_reserved(service="HTTP")

    def test_double_reserve(self):
        s = self.login()
        post_json(self.url, session=s, data={}).raise_for_status()
        response = post_json(self.url, session=s, data={})
        self.assertEqual(400, response.status_code)
        self.assertIn("has already reserved system", response.text)

    def test_reserve_via_external_service(self):
        with session.begin():
            group = data_setup.create_group(permissions=["proxy_auth"])
            service_user = data_setup.create_user(password="password")
            group.add_member(service_user)
        s = requests.Session()
        post_json(
            get_server_base() + "auth/login_password",
            session=s,
            data={
                "username": service_user.user_name,
                "password": "password",
                "proxy_user": self.user.user_name,
            },
        ).raise_for_status()
        post_json(self.url, session=s, data={}).raise_for_status()
        self.assert_reserved(service=service_user.user_name)
