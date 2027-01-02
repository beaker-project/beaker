# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


from datetime import datetime

import lxml.etree
import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.model import (
    LogRecipeTask,
    Recipe,
    RecipeReservationCondition,
    ReservationDuration,
    TaskResult,
)


class RecipeHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for recipes.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.recipe = data_setup.create_recipe()
            self.recipe_with_reservation_request = data_setup.create_recipe(reservesys=True)
            self.recipe_without_reservation_request = data_setup.create_recipe()
            self.job = data_setup.create_job_for_recipes(
                [
                    self.recipe,
                    self.recipe_with_reservation_request,
                    self.recipe_without_reservation_request,
                ],
                owner=self.owner,
            )

    def test_get_missing_recipe(self):
        response = requests.get(
            get_server_base() + "recipes/0", headers={"Accept": "application/json"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Recipe not found")

    def test_get_recipe(self):
        response = requests.get(
            get_server_base() + "recipes/%s" % self.recipe.id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["t_id"], self.recipe.t_id)

    def get_recipe(self, recipe, session=requests):
        response = session.get(
            get_server_base() + "recipes/%s" % recipe.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def test_host_and_guest_recipe(self):
        with session.begin():
            host = data_setup.create_recipe()
            guest = data_setup.create_guestrecipe(host=host)
            data_setup.create_job_for_recipes([host, guest])
            data_setup.mark_recipe_complete(host)
        recipe = self.get_recipe(host)
        self.assertNotIn("hostrecipe", recipe)
        self.assertEqual(recipe["tasks"][0]["results"][0]["id"], host.tasks[0].results[0].id)
        [guest_recipe] = recipe["guest_recipes"]
        self.assertEqual(guest_recipe["id"], guest.id)
        self.assertEqual(guest_recipe["tasks"][0]["id"], guest.tasks[0].id)
        self.assertNotIn("recipeset", guest_recipe)
        recipe = self.get_recipe(guest)
        self.assertEqual(recipe["guestname"], guest.guestname)
        self.assertEqual(recipe["guestargs"], guest.guestargs)
        self.assertEqual(recipe["hostrecipe"]["id"], host.id)
        self.assertNotIn("tasks", recipe["hostrecipe"])
        self.assertNotIn("guest_recipes", recipe["hostrecipe"])
        self.assertEqual(recipe["recipeset"]["id"], host.recipeset.id)

    def test_recipe_set_and_job_of_a_recipe(self):
        with session.begin():
            group = data_setup.create_group()
            self.job.group = group
            self.job.cc = ["someone@example.com"]
        recipeset = self.get_recipe(self.recipe)["recipeset"]
        self.assertEqual(recipeset["t_id"], self.recipe.recipeset.t_id)
        self.assertNotIn("machine_recipes", recipeset)
        job = recipeset["job"]
        self.assertEqual(job["t_id"], self.job.t_id)
        self.assertEqual(job["owner"]["user_name"], self.owner.user_name)
        self.assertEqual(job["group"]["group_name"], group.group_name)
        self.assertEqual(job["group"]["ldap"], False)
        self.assertEqual(job["cc"], ["someone@example.com"])
        self.assertEqual(job["retention_tag"], self.job.retention_tag.tag)
        self.assertNotIn("recipesets", job)
        self.assertNotIn("possible_retention_tags", job)
        self.assertNotIn("possible_products", job)
        self.assertEqual(job["can_edit"], False)

    def test_job_owner_gets_possible_tags_and_products(self):
        with session.begin():
            product = data_setup.create_product()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        job = self.get_recipe(self.recipe, session=s)["recipeset"]["job"]
        self.assertEqual(job["can_edit"], True)
        self.assertIn({"tag": "scratch", "needs_product": False}, job["possible_retention_tags"])
        self.assertIn({"name": product.name}, job["possible_products"])

    def test_opening_a_finished_recipe_marks_it_as_reviewed(self):
        with session.begin():
            data_setup.mark_recipe_complete(self.recipe)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        self.assertEqual(self.get_recipe(self.recipe, session=s)["reviewed"], True)
        other = self.recipe_with_reservation_request
        self.assertEqual(self.get_recipe(other, session=s)["reviewed"], False)

    def test_update_needs_permission(self):
        url = get_server_base() + "recipes/%s" % self.recipe.id
        data = {"whiteboard": "new"}
        self.assertEqual(patch_json(url, data=data).status_code, 401)
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user, password="password")
        self.assertEqual(patch_json(url, session=s, data=data).status_code, 403)
        url = get_server_base() + "recipes/0"
        self.assertEqual(patch_json(url, session=s, data=data).status_code, 404)

    def test_system_and_times_of_a_recipe(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            data_setup.mark_recipe_running(self.recipe, system=system)
            self.recipe.recipeset.queue_time = datetime(2027, 1, 2, 14, 50)
        recipe = self.get_recipe(self.recipe)
        self.assertEqual(
            recipe["resource"],
            {
                "type": "system",
                "fqdn": system.fqdn,
                "system": {"id": system.id, "fqdn": system.fqdn},
            },
        )
        self.assertRegex(recipe["start_time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(recipe["recipeset"]["queue_time"], "2027-01-02T14:50:00Z")
        self.assertEqual(recipe["recipeset"]["job"]["submitted_time"], "2027-01-02T14:50:00Z")

    def test_invalid_update_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data in (
            {"whiteboard": "x" * 4097},
            {"whiteboard": 1},
            {"reviewed": "yes"},
            {"whiteboard": "new", "status": "Cancelled"},
        ):
            with self.subTest(data=data):
                url = get_server_base() + "recipes/%s" % self.recipe.id
                self.assertEqual(patch_json(url, session=s, data=data).status_code, 400)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1361002
    def test_get_virt_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe, virt=True)
        response = requests.get(
            get_server_base() + "recipes/%s" % recipe.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["resource"]["instance_id"], str(recipe.resource.instance_id))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1324305
    def test_get_scheduled_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe)
            self.assertIsNone(recipe.watchdog.kill_time)
        response = requests.get(
            get_server_base() + "recipes/%s" % recipe.id, headers={"Accept": "application/json"}
        )
        json = response.json()
        self.assertEqual(json["t_id"], recipe.t_id)
        # time_remaining_seconds should be None as the recipe sits in Scheduled
        # with no watchdog kill time.
        self.assertIsNone(json["time_remaining_seconds"])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1324401
    def test_set_vary_header(self):
        response = requests.get(
            get_server_base() + "recipes/%s" % self.recipe.id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertIn("Vary", response.headers)

    def test_get_recipe_xml(self):
        response = requests.get(get_server_base() + "recipes/%s.xml" % self.recipe.id)
        response.raise_for_status()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            lxml.etree.tostring(self.recipe.to_xml(), pretty_print=True, encoding="utf8"),
            response.content,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=915319#c6
    def test_get_recipe_xml_without_logs(self):
        response = requests.get(
            get_server_base() + "recipes/%s.xml?include_logs=false" % self.recipe.id
        )
        response.raise_for_status()
        self.assertNotIn("<log", response.text)

    def test_invalid_include_logs(self):
        url = get_server_base() + "recipes/%s.xml" % self.recipe.id
        self.assertEqual(requests.get(url + "?include_logs=maybe").status_code, 400)

    def test_get_junit_xml(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
        response = requests.get(get_server_base() + "recipes/%s.junit.xml" % self.recipe.id)
        response.raise_for_status()
        self.assertEqual(response.status_code, 200)
        junitxml = lxml.etree.fromstring(response.content)
        self.assertEqual(junitxml.tag, "testsuites")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1169838
    def test_trailing_slash_should_return_404(self):
        response = requests.get(get_server_base() + "recipes/%s/" % self.recipe.id)
        self.assertEqual(response.status_code, 404)

    def test_get_recipe_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
        response = requests.get(
            get_server_base() + "recipes/%s/logs/recipe_path/dummy.txt" % recipe.id,
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 307)
        self.assertEqual(
            response.headers["Location"], "http://dummy-archive-server/beaker/recipe_path/dummy.txt"
        )

    def test_404_for_nonexistent_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
        response = requests.get(
            get_server_base() + "recipes/%s/logs/doesnotexist.log" % recipe.id,
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 404)
        self.assertRegex(response.text, "Recipe log .* not found")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1622805
    def test_redirects_testout_log_to_taskout_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
            rt = recipe.tasks[0]
            rt.logs = [LogRecipeTask(server="http://dummy-archive-server/", filename="taskout.log")]
        # Client is looking for TESTOUT.log (old filename)
        # but the task only has taskout.log (filename from Restraint)
        # so we expect to be redirected to that.
        response = requests.get(
            get_server_base() + "recipes/%s/tasks/%s/logs/TESTOUT.log" % (recipe.id, rt.id),
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["Location"], "http://dummy-archive-server/taskout.log")

    def test_anonymous_cannot_update_recipe(self):
        response = patch_json(
            get_server_base() + "recipes/%s" % self.recipe.id, data={"whiteboard": "testwhiteboard"}
        )
        self.assertEqual(response.status_code, 401)

    def test_can_update_recipe_whiteboard(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "recipes/%s" % self.recipe.id,
            session=s,
            data={"whiteboard": "newwhiteboard"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.recipe.whiteboard, "newwhiteboard")
            self.assertEqual(self.recipe.activity[0].field_name, "Whiteboard")
            self.assertEqual(self.recipe.activity[0].action, "Changed")
            self.assertEqual(self.recipe.activity[0].new_value, "newwhiteboard")

    def test_anonymous_cannot_update_reservation_request(self):
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            data={"reserve": True, "duration": 300},
        )
        self.assertEqual(response.status_code, 401)

    def test_cannot_update_reservation_request_on_completed_recipe(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": True, "duration": 300},
        )
        self.assertEqual(response.status_code, 403)

    def test_cannot_update_reservation_request_if_duration_too_long(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": True, "duration": 605000},
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_update_reservation_request_if_duration_below_one_second(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
            old_duration = self.recipe_with_reservation_request.reservation_request.duration
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for duration in (0, -1):
            response = patch_json(
                get_server_base()
                + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
                session=s,
                data={"reserve": True, "duration": duration},
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(
                response.json()["detail"], "Reservation time must be at least 1 second"
            )
        with session.begin():
            session.expire_all()
            self.assertEqual(
                self.recipe_with_reservation_request.reservation_request.duration, old_duration
            )

    def test_cannot_update_reservation_request_with_invalid_values(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data, field in [
            ({"reserve": True, "duration": "abc"}, "duration"),
            ({"reserve": True, "duration": 1.5}, "duration"),
            ({"duration": 300}, "reserve"),
        ]:
            response = patch_json(
                get_server_base()
                + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
                session=s,
                data=data,
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual([error["field"] for error in response.json()["errors"]], [field])

    def test_null_duration_reserves_for_the_default_time(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
            reservation_request = self.recipe_with_reservation_request.reservation_request
            reservation_request.set_duration(ReservationDuration(300))
            reservation_request.when = RecipeReservationCondition.onfail
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": True, "duration": None},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["duration"], 86400)
        self.assertEqual(response.json()["when"], "onfail")

    def test_can_update_reservation_request_to_reserve_system(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
            recipe_id = self.recipe_without_reservation_request.id
        # On a recipe with reservation request
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": True, "duration": 300, "when": "onfail"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(
                self.recipe_with_reservation_request.reservation_request.when,
                RecipeReservationCondition.onfail,
            )
            self.assertEqual(
                self.recipe_with_reservation_request.activity[0].field_name, "Reservation Condition"
            )
            self.assertEqual(self.recipe_with_reservation_request.activity[0].action, "Changed")
            self.assertEqual(self.recipe_with_reservation_request.activity[0].new_value, "onfail")
            self.assertEqual(self.recipe_with_reservation_request.reservation_request.duration, 300)
            self.assertEqual(
                self.recipe_with_reservation_request.activity[1].field_name, "Reservation Request"
            )
            self.assertEqual(self.recipe_with_reservation_request.activity[1].action, "Changed")
            self.assertEqual(self.recipe_with_reservation_request.activity[1].new_value, "300")
        # On a recipe without reservation request
        response = patch_json(
            get_server_base() + "recipes/%s/reservation-request" % recipe_id,
            session=s,
            data={"reserve": True, "duration": 300, "when": "onfail"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(self.recipe_without_reservation_request.reservation_request)
            self.assertEqual(
                self.recipe_without_reservation_request.reservation_request.when,
                RecipeReservationCondition.onfail,
            )
            self.assertEqual(
                self.recipe_without_reservation_request.activity[0].field_name,
                "Reservation Condition",
            )
            self.assertEqual(self.recipe_without_reservation_request.activity[0].action, "Changed")
            self.assertEqual(
                self.recipe_without_reservation_request.activity[0].new_value, "onfail"
            )
            self.assertEqual(
                self.recipe_without_reservation_request.reservation_request.duration, 300
            )
            self.assertEqual(
                self.recipe_without_reservation_request.activity[1].field_name,
                "Reservation Request",
            )
            self.assertEqual(self.recipe_without_reservation_request.activity[1].action, "Changed")
            self.assertEqual(self.recipe_without_reservation_request.activity[1].new_value, "300")

    def test_can_update_reservation_request_to_not_reserve_the_system(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": False},
        )
        response.raise_for_status()

        with session.begin():
            session.expire_all()
            self.assertFalse(self.recipe_with_reservation_request.reservation_request)
            self.assertEqual(
                self.recipe_with_reservation_request.activity[0].field_name, "Reservation Request"
            )
            self.assertEqual(self.recipe_with_reservation_request.activity[0].action, "Changed")
            self.assertEqual(self.recipe_with_reservation_request.activity[0].new_value, None)

    def check_reservation_request(self, recipe_id, data, expected):
        with session.begin():
            data_setup.mark_job_running(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        recipe_url = get_server_base() + "recipes/%s" % recipe_id
        response = patch_json(recipe_url + "/reservation-request", session=s, data=data)
        response.raise_for_status()
        updated = response.json()
        response = s.get(recipe_url, headers={"Accept": "application/json"})
        response.raise_for_status()
        self.assertEqual(updated, response.json()["reservation_request"])
        with session.begin():
            session.expire_all()
            reservation = Recipe.by_id(recipe_id).reservation_request
            self.assertEqual({"id": reservation.id if reservation else None, **expected}, updated)

    def test_returns_reservation_request_when_reserved(self):
        recipe_id = self.recipe_without_reservation_request.id
        self.check_reservation_request(
            recipe_id,
            {"reserve": True, "duration": 300, "when": "onfail"},
            {"recipe_id": recipe_id, "reserve": True, "duration": 300, "when": "onfail"},
        )

    def test_returns_default_reservation_request_when_not_reserved(self):
        self.check_reservation_request(
            self.recipe_with_reservation_request.id,
            {"reserve": False},
            {"recipe_id": None, "reserve": False, "duration": 86400, "when": "always"},
        )

    def test_rejects_unrecognised_reserve_conditions(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base()
            + "recipes/%s/reservation-request" % self.recipe_with_reservation_request.id,
            session=s,
            data={"reserve": True, "when": "slartibartfast"},
        )
        self.assertEqual(response.status_code, 400)
        [error] = response.json()["errors"]
        self.assertEqual(error["field"], "when")

    def test_anonymous_has_no_reviewed_state(self):
        # Reviewed state is per-user so anonymous should get "reviewed": null
        # (neither true nor false, since we don't know).
        response = requests.get(
            get_server_base() + "recipes/%s" % self.recipe.id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["reviewed"], None)

    def test_can_clear_reviewed_state(self):
        with session.begin():
            self.recipe.set_reviewed_state(self.owner, True)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "recipes/%s" % self.recipe.id, session=s, data={"reviewed": False}
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.recipe.get_reviewed_state(self.owner), False)

    def test_missing_recipe(self):
        for path in ("0.xml", "0.junit.xml", "0/logs/console.log"):
            with self.subTest(path=path):
                response = requests.get(get_server_base() + "recipes/" + path)
                self.assertEqual(response.status_code, 404)

    def test_xml_content_type(self):
        for path in ("%s.xml", "%s.junit.xml"):
            with self.subTest(path=path):
                response = requests.get(get_server_base() + "recipes/" + path % self.recipe.id)
                self.assertEqual(response.headers["Content-Type"], "text/xml; charset=utf-8")


class WatchdogHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            self.recipe = data_setup.create_recipe()
            self.queued_recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([self.recipe, self.queued_recipe])
            data_setup.mark_recipe_running(self.recipe, system=self.system)
        self.urls = [
            get_server_base() + "recipes/" + path
            for path in (
                "%s/watchdog" % self.recipe.id,
                "by-taskspec/%s/watchdog" % self.recipe.t_id,
                "by-taskspec/%s/watchdog" % self.recipe.tasks[0].t_id,
                "by-fqdn/%s/watchdog" % self.system.fqdn,
            )
        ]
        self.session = requests.Session()
        requests_login(self.session, user=self.user, password="password")

    def test_extend(self):
        for index, url in enumerate(self.urls):
            with self.subTest(url=url):
                kill_time = 10000 * (index + 1)
                response = post_json(url, session=self.session, data={"kill_time": kill_time})
                response.raise_for_status()
                self.assertEqual(list(response.json()), ["seconds"])
                self.assertAlmostEqual(response.json()["seconds"], kill_time, delta=60)
                with session.begin():
                    session.expire_all()
                    remaining = self.recipe.watchdog.kill_time - utcnow()
                    self.assertAlmostEqual(remaining.total_seconds(), kill_time, delta=60)

    def test_zero_ends_the_recipe(self):
        response = post_json(self.urls[0], session=self.session, data={"kill_time": 0})
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertLessEqual(self.recipe.watchdog.kill_time, utcnow())
            self.assertTrue(self.recipe.recipeset.job.is_dirty)

    def test_anonymous_cannot_extend(self):
        for url in self.urls:
            with self.subTest(url=url):
                self.assertEqual(post_json(url, data={"kill_time": 60}).status_code, 401)

    def test_invalid_kill_time(self):
        for data in ({"kill_time": "60"}, {"seconds": 60}, {"kill_time": 60, "force": True}):
            for url in self.urls:
                with self.subTest(url=url, data=data):
                    response = post_json(url, session=self.session, data=data)
                    self.assertEqual(response.status_code, 400)

    def test_recipe_without_watchdog(self):
        url = get_server_base() + "recipes/%s/watchdog" % self.queued_recipe.id
        response = post_json(url, session=self.session, data={"kill_time": 60})
        self.assertEqual(response.status_code, 400)
        self.assertIn("No watchdog exists", response.text)

    def test_not_found(self):
        for path, status in (
            ("0", 404),
            ("by-taskspec/R:0", 404),
            ("by-taskspec/T:0", 404),
            ("by-taskspec/J:1", 400),
            ("by-fqdn/missing.example.invalid", 404),
        ):
            with self.subTest(path=path):
                url = get_server_base() + "recipes/%s/watchdog" % path
                response = post_json(url, session=self.session, data={"kill_time": 60})
                self.assertEqual(response.status_code, status)


class RecipeListHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.distro_tree = data_setup.create_distro_tree(arch="ppc64le")
            self.recipe = data_setup.create_recipe(
                distro_tree=self.distro_tree, whiteboard=data_setup.unique_name("whiteboard%s")
            )
            data_setup.create_job_for_recipes([self.recipe], owner=self.owner)
            self.other_recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([self.other_recipe])

    def get(self, path="recipes/", session=requests, **params):
        response = session.get(
            get_server_base() + path, params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def get_ids(self, **params):
        return [entry["id"] for entry in self.get(**params)["entries"]]

    def test_entry(self):
        with session.begin():
            system = data_setup.create_system(
                arch="ppc64le", lab_controller=data_setup.create_labcontroller()
            )
            data_setup.mark_recipe_complete(self.recipe, system=system)
            self.recipe.recipeset.job._mark_clean()
            self.recipe.ttasks, self.recipe.ntasks, self.recipe.ptasks = 5, 1, 1
            self.recipe.wtasks, self.recipe.ftasks, self.recipe.ktasks = 1, 1, 0
        (entry,) = self.get(q="id:%s" % self.recipe.id)["entries"]
        self.assertEqual(
            entry,
            {
                "id": self.recipe.id,
                "t_id": "R:%s" % self.recipe.id,
                "recipeset_id": self.recipe.recipeset.id,
                "whiteboard": self.recipe.whiteboard,
                "arch": "ppc64le",
                "system": system.fqdn,
                "system_type": "system",
                "openstack_instance": None,
                "distro_tree_id": self.distro_tree.id,
                "distro_tree": str(self.distro_tree),
                "task_counts": {"total": 5, "none": 1, "pass": 1, "warn": 1, "fail": 1, "panic": 0},
                "is_dirty": False,
                "status": "Completed",
                "result": "Pass",
            },
        )

    def test_openstack_instance(self):
        with session.begin():
            data_setup.mark_recipe_scheduled(self.recipe, virt=True)
        (entry,) = self.get(q="id:%s" % self.recipe.id)["entries"]
        self.assertEqual(entry["system_type"], "virt")
        self.assertEqual(entry["openstack_instance"]["id"], str(self.recipe.resource.instance_id))

    def test_recipe_without_distro_tree(self):
        with session.begin():
            recipe = data_setup.create_recipe(custom_distro=True)
            data_setup.create_job_for_recipes([recipe])
        (entry,) = self.get(q="id:%s" % recipe.id)["entries"]
        self.assertIsNone(entry["distro_tree"])
        self.assertEqual(entry["arch"], recipe.arch.arch)

    def test_search(self):
        for query in [
            "arch:ppc64le",
            "distro:%s" % self.distro_tree.distro.name,
            "status:New",
            "result:New",
            "whiteboard:%s*" % self.recipe.whiteboard[:-1],
        ]:
            ids = self.get_ids(q="id:%s %s" % (self.recipe.id, query))
            self.assertEqual(ids, [self.recipe.id], query)
        self.assertEqual(self.get_ids(q="id:%s status:Running" % self.recipe.id), [])

    def test_negative_search_includes_recipes_without_a_value(self):
        with session.begin():
            system = data_setup.create_system(
                arch="ppc64le", lab_controller=data_setup.create_labcontroller()
            )
            data_setup.mark_recipe_running(self.recipe, system=system)
        query = "id:%s -system:" + system.fqdn
        self.assertEqual(self.get_ids(q=query % self.other_recipe.id), [self.other_recipe.id])
        self.assertEqual(self.get_ids(q=query % self.recipe.id), [])

    def test_number_finds_the_recipe_with_that_id(self):
        self.assertIn(self.recipe.id, self.get_ids(q=self.recipe.id))
        self.assertNotIn(self.other_recipe.id, self.get_ids(q=self.recipe.id))

    def test_newest_first(self):
        ids = self.get_ids(page_size=10)
        self.assertEqual(ids, sorted(ids, reverse=True))

    def test_pages_leave_out_deleted_jobs_and_guest_recipes(self):
        with session.begin():
            host = data_setup.create_recipe()
            guest = data_setup.create_guestrecipe(host=host)
            data_setup.create_job_for_recipes([host, guest])
            deleted = data_setup.create_recipe()
            data_setup.create_job_for_recipes([deleted])
            deleted.recipeset.job.deleted = utcnow()
        expected = [host.id, self.other_recipe.id, self.recipe.id]
        self.assertEqual(self.get_ids(page_size=3), expected)
        self.assertEqual(
            [self.get_ids(page_size=1, page=page) for page in (1, 2, 3)],
            [[recipe_id] for recipe_id in expected],
        )
        self.assertEqual(self.get_ids(page_size=3, sort_by="id", order="desc"), expected)
        result = self.get(page_size=1)
        self.assertEqual(result["count"], self.get(page_size=1, q="id:[1 TO *]")["count"])
        self.assertEqual(result["count"], len(self.get_ids(page_size=500)))
        self.assertEqual(self.get_ids(page_size=1, page=result["count"] + 1), [])

    def test_deleted_jobs_and_guest_recipes_are_left_out(self):
        with session.begin():
            host = data_setup.create_recipe()
            guest = data_setup.create_guestrecipe(host=host)
            data_setup.create_job_for_recipes([host, guest])
            self.other_recipe.recipeset.job.deleted = utcnow()
        self.assertEqual(self.get_ids(q="id:%s" % guest.id), [])
        self.assertEqual(self.get_ids(q="id:%s" % self.other_recipe.id), [])

    def test_my_recipes(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        entries = self.get("recipes/mine", session=s)["entries"]
        self.assertEqual([entry["id"] for entry in entries], [self.recipe.id])

    def test_my_recipes_needs_login(self):
        response = requests.get(
            get_server_base() + "recipes/mine", headers={"Accept": "application/json"}
        )
        self.assertEqual(response.status_code, 401)

    def test_possible_systems(self):
        with session.begin():
            user = data_setup.create_user()
            loaned = data_setup.create_system(fqdn=data_setup.unique_name("a%s.example.com"))
            loaned.loaned = user
            used = data_setup.create_system(fqdn=data_setup.unique_name("b%s.example.com"))
            used.user = user
            data_setup.create_system()
            self.recipe.systems[:] = [used, loaned]
        entries = self.get("recipes/systems", recipe_id=self.recipe.id)["entries"]
        self.assertEqual(
            entries,
            [
                {
                    "id": loaned.id,
                    "fqdn": loaned.fqdn,
                    "loaned_to": user.user_name,
                    "user": None,
                    "user_email": None,
                },
                {
                    "id": used.id,
                    "fqdn": used.fqdn,
                    "loaned_to": None,
                    "user": user.user_name,
                    "user_email": user.email_address,
                },
            ],
        )

    def test_possible_systems_of_unknown_recipe(self):
        for params in [{}, {"recipe_id": 0}, {"recipe_id": "asdf"}]:
            response = requests.get(
                get_server_base() + "recipes/systems",
                params=params,
                headers={"Accept": "application/json"},
            )
            self.assertEqual(response.status_code, 400)


class RecipeTasksHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            tasks = [data_setup.create_task() for _ in range(3)]
            self.recipe = data_setup.create_recipe(task_list=tasks)
            self.job = data_setup.create_job_for_recipes([self.recipe], owner=self.owner)
            data_setup.mark_recipe_complete(
                self.recipe,
                server_log=True,
                system=data_setup.create_system(lab_controller=data_setup.create_labcontroller()),
            )
            self.recipe.tasks[1].result = TaskResult.fail

    def get(self, recipe_id=None, session=requests, **params):
        return session.get(
            get_server_base() + "recipes/%s/tasks/" % (recipe_id or self.recipe.id),
            params=params,
            headers={"Accept": "application/json"},
        )

    def get_ids(self, **params):
        response = self.get(**params)
        response.raise_for_status()
        return [entry["id"] for entry in response.json()["entries"]]

    def test_tasks_are_in_the_order_they_run(self):
        self.assertEqual(self.get_ids(), [task.id for task in self.recipe.tasks])

    def test_only_failed(self):
        self.assertEqual(self.get_ids(only_failed="true"), [self.recipe.tasks[1].id])

    def test_invalid_only_failed(self):
        self.assertEqual(self.get(only_failed="asdf").status_code, 400)

    def test_entry(self):
        task = self.recipe.tasks[0]
        result = task.results[0]
        entry = self.get().json()["entries"][0]
        self.assertEqual(entry["t_id"], task.t_id)
        self.assertEqual(entry["name"], task.name)
        self.assertEqual(entry["status"], "Completed")
        self.assertEqual(entry["result"], "Pass")
        self.assertEqual([log["id"] for log in entry["logs"]], [log.id for log in task.logs])
        self.assertEqual([r["id"] for r in entry["results"]], [result.id])
        self.assertEqual(entry["results"][0]["label"], result.display_label)
        self.assertEqual(
            [log["id"] for log in entry["results"][0]["logs"]], [log.id for log in result.logs]
        )

    def test_does_not_mark_the_recipe_as_reviewed(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        self.get(session=s).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertFalse(self.recipe.get_reviewed_state(self.owner))

    def test_deleted_job_has_no_tasks(self):
        with session.begin():
            self.job.deleted = utcnow()
        self.assertEqual(self.get_ids(), [])

    def test_unknown_recipe(self):
        self.assertEqual(requests.get(get_server_base() + "recipes/0/tasks/").status_code, 404)
