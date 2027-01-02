# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json
from bkr.server.database import session
from bkr.server.model import SystemStatus


class SystemStatusHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by bkr system-status.
    """

    def test_it(self):
        with session.begin():
            system = data_setup.create_system(
                lab_controller=data_setup.create_labcontroller(), status=SystemStatus.manual
            )
            reserved_by = data_setup.create_user("dracula")
            loaned_to = data_setup.create_user("wolfman")
            system.reserve_manually(user=reserved_by, service="testdata")
            system.loaned = loaned_to
            system.loan_comment = "For evil purposes"
        response = requests.get(get_server_base() + "systems/%s/status" % system.fqdn)
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["condition"], "Manual")
        reservation_info = json["current_reservation"]
        self.assertEqual(reservation_info["user_name"], "dracula")  # Beaker 0.15.3
        self.assertEqual(reservation_info["user"]["user_name"], "dracula")  # Beaker 19
        loan_info = json["current_loan"]
        self.assertEqual(loan_info["recipient"], "wolfman")  # Beaker 0.15.3
        self.assertEqual(loan_info["recipient_user"]["user_name"], "wolfman")  # Beaker 19
        self.assertEqual(loan_info["comment"], "For evil purposes")

    def test_free_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.broken)
        response = requests.get(get_server_base() + "systems/%s/status" % system.fqdn)
        self.assertEqual(
            {"condition": "Broken", "current_loan": None, "current_reservation": None},
            response.json(),
        )

    def test_system_reserved_by_a_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe)
            system = recipe.resource.system
            start_time = "%s UTC" % recipe.start_time.replace(microsecond=0)
        response = requests.get(get_server_base() + "systems/%s/status" % system.fqdn)
        reservation = response.json()["current_reservation"]
        self.assertEqual({"user", "user_name", "recipe_id", "start_time"}, set(reservation))
        self.assertEqual(str(recipe.id), reservation["recipe_id"])
        self.assertEqual(start_time, reservation["start_time"])

    def test_unknown_system(self):
        response = requests.get(get_server_base() + "systems/notexist.invalid/status")
        self.assertEqual(404, response.status_code)


class SystemActivityHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for system activity.
    """

    # https://bugzilla.redhat.com/show_bug.cgi?id=1193746
    def test_enforced_pagination_redirect(self):
        with session.begin():
            system = data_setup.create_system()
            # need >500 activity rows to trigger forced pagination
            for _ in range(501):
                system.record_activity(service="testdata", field="nonsense", action="poke")
        original_url = get_server_base() + "systems/%s/activity/?q=action:poke" % system.fqdn
        expected_redirect = (
            get_server_base() + "systems/%s/activity/?q=action:poke&page_size=20" % system.fqdn
        )
        response = requests.get(
            original_url, allow_redirects=False, headers={"Accept": "application/json"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], expected_redirect)
        # For completeness, the same thing with no query params.
        original_url = get_server_base() + "systems/%s/activity/" % system.fqdn
        expected_redirect = get_server_base() + "systems/%s/activity/?page_size=20" % system.fqdn
        response = requests.get(
            original_url, allow_redirects=False, headers={"Accept": "application/json"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], expected_redirect)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1401964
    def test_filter_by_activity_id_range(self):
        with session.begin():
            system = data_setup.create_system()
            excluded_activity = system.record_activity(
                service="testdata", field="nonsense", action="fire"
            )
            included_activity = system.record_activity(
                service="testdata", field="nonsense", action="fire"
            )
        url = get_server_base() + "systems/%s/activity/?q=id:[%s TO *]" % (
            system.fqdn,
            included_activity.id,
        )
        response = requests.get(url, allow_redirects=False, headers={"Accept": "application/json"})
        results = [activity["id"] for activity in response.json()["entries"]]
        self.assertIn(included_activity.id, results)
        self.assertNotIn(excluded_activity.id, results)

    def test_lists_activity(self):
        with session.begin():
            user = data_setup.create_user()
            system = data_setup.create_system()
            other_system = data_setup.create_system()
            other_system.record_activity(service="testdata", field="nonsense", action="other")
            system.record_activity(
                user=user, service="testdata", field="Lender", action="b", new="x"
            )
            system.record_activity(service="testdata", field="nonsense", action="c", old="y")
            system.record_activity(service="testdata", field="nonsense", action="a")
        url = get_server_base() + "systems/%s/activity/" % system.fqdn
        for params, expected in (
            ({}, ["a", "c", "b"]),
            ({"page_size": 2, "page": 2}, ["b"]),
            ({"sort_by": "action"}, ["a", "b", "c"]),
            ({"sort_by": "id", "order": "desc"}, ["a", "c", "b"]),
            ({"q": "user:%s" % user.user_name}, ["b"]),
            ({"q": "user.user_name:%s" % user.user_name}, ["b"]),
            ({"q": "field_name:Lender"}, ["b"]),
            ({"q": "old_value:y"}, ["c"]),
            ({"q": "action:other"}, []),
        ):
            with self.subTest(params=params):
                response = requests.get(url, params=params)
                self.assertEqual(200, response.status_code)
                entries = response.json()["entries"]
                self.assertEqual(expected, [entry["action"] for entry in entries])
        response = requests.get(url, params={"q": "action:b"}).json()
        self.assertEqual(1, response["count"])
        [entry] = response["entries"]
        self.assertEqual(user.user_name, entry["user"]["user_name"])
        self.assertEqual({"fqdn": system.fqdn}, entry["system"])
        self.assertEqual("system_activity", entry["type"])
        self.assertEqual("x", entry["new_value"])

    def test_activity_of_unknown_system(self):
        response = requests.get(get_server_base() + "systems/notexist.invalid/activity/")
        self.assertEqual(404, response.status_code)


class SystemRenameHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for renaming a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system()

    def check_rejects_fqdn(self, fqdn):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn, session=s, data={"fqdn": fqdn}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Invalid FQDN for system: %s" % fqdn)

    def test_rejects_malformed_fqdn(self):
        self.check_rejects_fqdn("lol...?")

    def test_rejects_non_ascii_chars_in_fqdn(self):
        self.check_rejects_fqdn("löööööl")


class SystemExecutedTasksHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for tasks executed on a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())

    def get_task_ids(self, **params):
        response = requests.get(
            get_server_base() + "systems/%s/executed-tasks/" % self.system.fqdn,
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return [entry["id"] for entry in response.json()["entries"]]

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_sort_executed_tasks(self):
        with session.begin():
            jobs = [
                data_setup.create_completed_job(system=self.system),
                data_setup.create_completed_job(system=self.system),
                data_setup.create_running_job(system=self.system),
            ]
            ids = [task.id for job in jobs for task in job.recipesets[0].recipes[0].tasks]
        self.assertEqual(self.get_task_ids(), sorted(ids, reverse=True))
        self.assertEqual(self.get_task_ids(sort_by="id", order="asc"), sorted(ids))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_filter_executed_tasks(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
            job = data_setup.create_completed_job(system=self.system, distro_tree=distro_tree)
            data_setup.create_completed_job(
                system=self.system, distro_tree=data_setup.create_distro_tree()
            )
            ids = [task.id for task in job.recipesets[0].recipes[0].tasks]
        self.assertEqual(sorted(self.get_task_ids(q='"%s"' % distro_tree.distro.name)), sorted(ids))


class SystemNotifyCcHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for the notify CC list of a system.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system()
        self.requests_session = requests.Session()
        requests_login(self.requests_session)

    def change_cc(self, method, email):
        response = self.requests_session.request(
            method, get_server_base() + "systems/%s/cc/%s" % (self.system.fqdn, email)
        )
        response.raise_for_status()
        return response.json()["notify_cc"]

    def check_activity(self, activity, action, old, new):
        self.assertEqual(activity.field_name, "Cc")
        self.assertEqual(activity.service, "HTTP")
        self.assertEqual(activity.action, action)
        self.assertEqual(activity.old_value, old)
        self.assertEqual(activity.new_value, new)

    def test_add_cc(self):
        with session.begin():
            self.system.cc = []
        self.change_cc("PUT", "roy.baty@pkd.com")
        self.assertEqual(
            set(self.change_cc("PUT", "deckard@police.gov")),
            {"roy.baty@pkd.com", "deckard@police.gov"},
        )
        with session.begin():
            session.expire_all()
            self.assertEqual(set(self.system.cc), {"roy.baty@pkd.com", "deckard@police.gov"})
            self.check_activity(self.system.activity[0], "Added", None, "deckard@police.gov")
            self.check_activity(self.system.activity[1], "Added", None, "roy.baty@pkd.com")

    def test_remove_cc(self):
        with session.begin():
            self.system.cc = ["roy.baty@pkd.com", "deckard@police.gov"]
        self.change_cc("DELETE", "roy.baty@pkd.com")
        self.assertEqual(self.change_cc("DELETE", "deckard@police.gov"), [])
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.cc, [])
            self.check_activity(self.system.activity[0], "Removed", "deckard@police.gov", None)
            self.check_activity(self.system.activity[1], "Removed", "roy.baty@pkd.com", None)

    def test_same_change_twice_is_recorded_once(self):
        with session.begin():
            self.system.cc = []
        for method, expected in (
            ("PUT", ["roy.baty@pkd.com"]),
            ("PUT", ["roy.baty@pkd.com"]),
            ("DELETE", []),
            ("DELETE", []),
        ):
            self.assertEqual(expected, self.change_cc(method, "roy.baty@pkd.com"))
        with session.begin():
            session.expire_all()
            self.assertEqual(
                ["Removed", "Added"], [activity.action for activity in self.system.activity]
            )

    def test_only_editors_can_change_cc(self):
        url = get_server_base() + "systems/%s/cc/roy.baty@pkd.com"
        with session.begin():
            user = data_setup.create_user(password="password")
        other_session = requests.Session()
        requests_login(other_session, user, "password")
        for method in ("PUT", "DELETE"):
            self.assertEqual(
                401, requests.request(method, url % self.system.fqdn).status_code, method
            )
            self.assertEqual(
                403, other_session.request(method, url % self.system.fqdn).status_code, method
            )
            self.assertEqual(
                404, self.requests_session.request(method, url % "notexist.invalid").status_code
            )
