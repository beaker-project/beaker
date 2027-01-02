# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.database import session
from bkr.server.model import Command, CommandStatus, SystemStatus


class SystemCommandsHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for system commands:
    /systems/<fqdn>/commands/.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.system = data_setup.create_system(
                owner=self.owner, shared=True, lab_controller=data_setup.create_labcontroller()
            )
            data_setup.configure_system_power(self.system)
            self.unprivileged = data_setup.create_user(password="unprivileged")
            data_setup.create_running_job(system=self.system)

    def check_cannot_run_command(self, action, user, password, system, error_message):
        s = requests.Session()
        requests_login(s, user.user_name, password)
        response = post_json(
            get_server_base() + "systems/%s/commands/" % system.fqdn,
            session=s,
            data={"action": action},
        )
        self.assertGreaterEqual(response.status_code, 400)
        self.assertIn(error_message, response.text)

    def test_cannot_power_when_not_logged_in(self):
        response = post_json(
            get_server_base() + "systems/%s/commands/" % self.system.fqdn, data={"action": "on"}
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Authenticated user required")

    def test_cannot_power_without_permission(self):
        self.check_cannot_run_command(
            "on",
            self.unprivileged,
            "unprivileged",
            self.system,
            "You do not have permission to control this system",
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=740321
    def test_cannot_power_system_without_lc(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
            self.assertEqual(system.status, SystemStatus.manual)
        self.check_cannot_run_command(
            "on", self.owner, "owner", system, "System is not attached to a lab controller"
        )

    def test_cannot_clear_netboot_without_permission(self):
        self.check_cannot_run_command(
            "clear_netboot",
            self.unprivileged,
            "unprivileged",
            self.system,
            "You do not have permission to control this system",
        )

    def check_filter(self, query, expected_actions):
        response = requests.get(
            get_server_base() + "systems/%s/commands/" % self.system.fqdn,
            params={"q": query},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(
            [entry["action"] for entry in response.json()["entries"]], expected_actions
        )

    def test_can_filter_commands_by_start_time(self):
        with session.begin():
            self.system.command_queue.extend(
                [
                    Command(action="interrupt", service="testdata", status=CommandStatus.queued),
                    Command(
                        action="off",
                        service="testdata",
                        status=CommandStatus.completed,
                        start_time=datetime.datetime(2016, 9, 7, 0, 0, 1),
                        finish_time=datetime.datetime(2016, 9, 7, 0, 0, 2),
                    ),
                    Command(
                        action="on",
                        service="testdata",
                        status=CommandStatus.completed,
                        start_time=datetime.datetime(2016, 9, 6, 0, 0, 1),
                        finish_time=datetime.datetime(2016, 9, 6, 0, 0, 2),
                    ),
                ]
            )
        self.check_filter("start_time:2016-09-06", ["on"])

    def test_can_filter_commands_by_finish_time(self):
        with session.begin():
            self.system.command_queue.extend(
                [
                    Command(
                        action="interrupt",
                        service="testdata",
                        status=CommandStatus.running,
                        start_time=datetime.datetime(2015, 12, 7, 0, 0, 0),
                    ),
                    Command(
                        action="off",
                        service="testdata",
                        status=CommandStatus.completed,
                        start_time=datetime.datetime(2015, 12, 6, 0, 0, 2),
                        finish_time=datetime.datetime(2015, 12, 7, 0, 0, 0),
                    ),
                    Command(
                        action="on",
                        service="testdata",
                        status=CommandStatus.completed,
                        start_time=datetime.datetime(2015, 12, 6, 0, 0, 1),
                        finish_time=datetime.datetime(2015, 12, 6, 0, 0, 2),
                    ),
                ]
            )
        self.check_filter("finish_time:2015-12-06", ["on"])

    def get_url(self, system=None):
        return get_server_base() + "systems/%s/commands/" % (system or self.system).fqdn

    def login_as_owner(self):
        s = requests.Session()
        requests_login(s, self.owner.user_name, "owner")
        return s

    def test_returns_the_queued_command(self):
        s = self.login_as_owner()
        for action in ("on", "off", "interrupt", "clear_netboot"):
            with self.subTest(action=action):
                data = {"action": action, "only_if_current_user_matches": False}
                response = s.post(self.get_url(), json=data)
                self.assertEqual(200, response.status_code)
                command = response.json()
                self.assertEqual(
                    {
                        "id",
                        "user",
                        "service",
                        "submitted",
                        "start_time",
                        "finish_time",
                        "action",
                        "message",
                        "status",
                    },
                    set(command),
                )
                self.assertEqual(self.owner.user_name, command["user"]["user_name"])
                self.assertEqual("HTTP", command["service"])
                self.assertEqual(action, command["action"])
                self.assertEqual("Queued", command["status"])
                self.assertIsNone(command["start_time"])
                self.assertIsNone(command["finish_time"])
                self.assertIsNone(command["message"])
                [queued] = requests.get(
                    self.get_url(), params={"q": "id:%s" % command["id"]}
                ).json()["entries"]
                self.assertEqual(command, queued)

    def test_rejects_wrong_commands(self):
        s = self.login_as_owner()
        count = requests.get(self.get_url()).json()["count"]
        for data in ({"action": "reboot"}, {"action": "explode"}, {"action": None}, {"x": "on"}):
            with self.subTest(data=data):
                self.assertEqual(400, s.post(self.get_url(), json=data).status_code)
        self.assertEqual(415, s.post(self.get_url()).status_code)
        self.assertEqual(count, requests.get(self.get_url()).json()["count"])

    def test_accepts_a_form(self):
        s = self.login_as_owner()
        response = s.post(self.get_url(), data={"action": "off"})
        self.assertEqual(200, response.status_code)
        self.assertEqual("off", response.json()["action"])
        for data in ({"action": "explode"}, {"x": "on"}):
            with self.subTest(data=data):
                self.assertEqual(400, s.post(self.get_url(), data=data).status_code)

    def test_cannot_power_system_without_power_support(self):
        with session.begin():
            system = data_setup.create_system(
                owner=self.owner, lab_controller=data_setup.create_labcontroller(), with_power=False
            )
        self.check_cannot_run_command(
            "on", self.owner, "owner", system, "System is not configured for power support"
        )

    def test_can_require_to_be_the_current_user(self):
        data = {"action": "on", "only_if_current_user_matches": True}
        response = self.login_as_owner().post(self.get_url(), json=data)
        self.assertEqual(403, response.status_code)
        self.assertIn("You are not the current user of the system", response.text)

    def test_form_can_require_to_be_the_current_user(self):
        data = {"action": "on", "only_if_current_user_matches": "true"}
        response = self.login_as_owner().post(self.get_url(), data=data)
        self.assertEqual(403, response.status_code)

    def test_unknown_system(self):
        url = get_server_base() + "systems/notexist.invalid/commands/"
        self.assertEqual(404, requests.get(url).status_code)
        response = self.login_as_owner().post(url, json={"action": "on"})
        self.assertEqual(404, response.status_code)

    def test_lists_commands(self):
        with session.begin():
            system = data_setup.create_system()
            for minute, action, user, status in (
                (1, "on", self.owner, CommandStatus.completed),
                (3, "off", None, CommandStatus.failed),
                (2, "interrupt", self.unprivileged, CommandStatus.completed),
            ):
                command = Command(user=user, service="testdata", action=action, status=status)
                command.queue_time = datetime.datetime(2016, 9, 7, 0, minute)
                system.command_queue.append(command)
        for params, expected in (
            ({}, ["off", "interrupt", "on"]),
            ({"page_size": 2}, ["off", "interrupt"]),
            ({"page_size": 2, "page": 2}, ["on"]),
            ({"sort_by": "action"}, ["interrupt", "off", "on"]),
            ({"sort_by": "submitted", "order": "asc"}, ["on", "interrupt", "off"]),
            ({"q": "status:Failed"}, ["off"]),
            ({"q": "user:%s" % self.owner.user_name}, ["on"]),
            ({"q": "user.user_name:%s" % self.unprivileged.user_name}, ["interrupt"]),
            ({"q": "service:testdata action:on"}, ["on"]),
            ({"q": "action:explode"}, []),
        ):
            with self.subTest(params=params):
                response = requests.get(self.get_url(system), params=params)
                self.assertEqual(200, response.status_code)
                entries = response.json()["entries"]
                self.assertEqual(expected, [entry["action"] for entry in entries])
        commands = requests.get(self.get_url(system), params={"page_size": 1}).json()
        self.assertEqual(3, commands["count"])
        self.assertIsNone(commands["entries"][0]["user"])
