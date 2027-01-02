# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit

import requests
from sqlalchemy.sql import func

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json
from bkr.server.database import session
from bkr.server.model import Task


class TaskHTTPTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.my_task = data_setup.create_task()
            self.normal_user = data_setup.create_user(password="secret")

    def _can_disable(self, req_sess):
        response = req_sess.get(
            get_server_base() + "tasks/%s" % self.my_task.id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()["can_disable"]

    def test_only_admin_can_disable_task(self):
        req_sess = requests.Session()
        self.assertIs(self._can_disable(req_sess), False)
        requests_login(req_sess, self.normal_user.user_name, "secret")
        self.assertIs(self._can_disable(req_sess), False)
        requests_login(req_sess, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.assertIs(self._can_disable(req_sess), True)

    def test_task_update_disable_successful(self):
        req_sess = requests.Session()
        requests_login(req_sess, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.assertEqual(self.my_task.valid, True)
        response = patch_json(
            get_server_base() + "tasks/%s" % self.my_task.id,
            session=req_sess,
            data={"disabled": True},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["valid"], False)
        with session.begin():
            session.expire_all()
            self.assertEqual(self.my_task.valid, False)

    def test_task_update_disable_normal_user_fail(self):
        req_sess = requests.Session()
        requests_login(req_sess, self.normal_user.user_name, "secret")
        self.assertEqual(self.my_task.valid, True)
        response = patch_json(
            get_server_base() + "tasks/%s" % self.my_task.id,
            session=req_sess,
            data={"disabled": True},
        )
        self.assertEqual(response.status_code, 403)
        with session.begin():
            session.expire_all()
            self.assertEqual(self.my_task.valid, True)

    def test_task_update_task_not_available_404(self):
        req_sess = requests.Session()
        with session.begin():
            fake_id = session.query(func.max(Task.id)).scalar() + 1
        requests_login(req_sess, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        response = patch_json(
            get_server_base() + "tasks/%s" % fake_id, session=req_sess, data={"disabled": True}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "No such task with ID: %s" % fake_id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1614171
    def test_task_404_by_name(self):
        task_name_without_slash = "no/such/name/exists/in/our/database"
        task_name_with_slash = "/%s" % task_name_without_slash

        # testing name 404 without slash
        response = requests.get(get_server_base() + "tasks/%s/" % task_name_without_slash)
        self.assertEqual(response.status_code, 404)

        # testing name 404 with starting slash
        response = requests.get(get_server_base() + "tasks/%s/" % task_name_with_slash)
        self.assertEqual(response.status_code, 404)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1614171
    # Searching for ID returns human friendly error as well as 404
    def test_task_404_by_id(self):
        task_id = 123456789099999

        response = requests.get(get_server_base() + "tasks/%s" % task_id)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "No such task with ID: %s" % task_id)

    def test_get_task(self):
        with session.begin():
            self.my_task.uploader = self.normal_user
        response = requests.get(
            get_server_base() + "tasks/%s" % self.my_task.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        data = response.json()
        self.assertEqual(self.my_task.id, data["id"])
        self.assertEqual(self.my_task.name, data["name"])
        self.assertEqual(self.normal_user.user_name, data["uploader"])

    def test_plain_words_match_any_part_of_the_name(self):
        response = requests.get(
            get_server_base() + "tasks",
            params={"q": self.my_task.name[2:]},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual([self.my_task.id], [task["id"] for task in response.json()["entries"]])

    def test_get_task_returns_all_fields(self):
        with session.begin():
            uploader = data_setup.create_user()
            task = data_setup.create_task(
                version="1.0-2",
                avg_time=120,
                uploader=uploader,
                type=["Regression"],
                exclude_arches=["ia64"],
                exclude_osmajors=["BlueShoe6"],
                requires=["gcc"],
                runfor=["kernel"],
            )
            task.creation_date = task.update_date = datetime(2026, 1, 31, 12, 0, 0)
        response = requests.get(
            get_server_base() + "tasks/%s" % task.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(
            {
                "id": task.id,
                "name": task.name,
                "rpm": task.rpm,
                "path": task.path,
                "description": task.description,
                "repo": "None",
                "max_time": 120,
                "expected_time": "2 minutes",
                "destructive": None,
                "nda": None,
                "creation_date": "2026-01-31T12:00:00Z",
                "update_date": "2026-01-31T12:00:00Z",
                "owner": task.owner,
                "uploader": uploader.user_name,
                "uploading_user": {
                    "user_name": uploader.user_name,
                    "display_name": uploader.display_name,
                    "email_address": uploader.email_address,
                    "disabled": False,
                    "removed": None,
                },
                "version": "1.0-2",
                "license": task.license,
                "priority": task.priority,
                "valid": True,
                "types": ["Regression"],
                "excluded_osmajor": ["BlueShoe6"],
                "exclusive_osmajor": [],
                "excluded_arch": ["ia64"],
                "exclusive_arch": [],
                "runfor": ["kernel"],
                "required": ["gcc"],
                "bugzillas": [],
                "needs": [],
                "can_disable": False,
            },
            response.json(),
        )

    def get_tasks(self, **params):
        return requests.get(
            get_server_base() + "tasks", params=params, headers={"Accept": "application/json"}
        )

    def test_list_returns_the_fields_of_a_task(self):
        with session.begin():
            self.my_task.creation_date = datetime(2026, 1, 31, 12, 0, 0)
            self.my_task.update_date = datetime(2026, 1, 31, 12, 0, 0)
        (entry,) = self.get_tasks(q="name:%s" % self.my_task.name).json()["entries"]
        self.assertEqual(
            {
                "id": self.my_task.id,
                "name": self.my_task.name,
                "rpm": self.my_task.rpm,
                "path": self.my_task.path,
                "description": self.my_task.description,
                "avg_time": self.my_task.avg_time,
                "destructive": None,
                "nda": None,
                "creation_date": "2026-01-31T12:00:00Z",
                "update_date": "2026-01-31T12:00:00Z",
                "uploader_id": self.my_task.uploader_id,
                "owner": self.my_task.owner,
                "version": self.my_task.version,
                "license": self.my_task.license,
                "priority": self.my_task.priority,
                "valid": True,
            },
            entry,
        )

    def test_list_filters_sorts_and_hides_disabled_tasks(self):
        with session.begin():
            prefix = data_setup.unique_name("/list-%s/")
            first = data_setup.create_task(
                name=prefix + "a", version="1.0-1", type=["ListTest"], exclude_arches=["ia64"]
            )
            second = data_setup.create_task(
                name=prefix + "b", version="1.0-2", exclude_osmajors=["ListShoe1"]
            )
            data_setup.create_task(name=prefix + "c", valid=False)
        for params, expected in (
            ({"q": prefix}, [first.id, second.id]),
            ({"q": prefix, "sort_by": "version", "order": "desc"}, [second.id, first.id]),
            ({"q": prefix, "page_size": 1, "page": 2}, [second.id]),
            ({"q": "name:%s* type:ListTest" % prefix}, [first.id]),
            ({"q": "name:%s* excluded_arch:ia64" % prefix}, [first.id]),
            ({"q": "name:%s* excluded_osmajor:ListShoe1" % prefix}, [second.id]),
        ):
            response = self.get_tasks(**params)
            response.raise_for_status()
            self.assertEqual(expected, [e["id"] for e in response.json()["entries"]], params)

    def test_list_rejects_invalid_parameters(self):
        for params in ({"sort_by": "type"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
            self.assertEqual(400, self.get_tasks(**params).status_code, params)

    def test_update_rejects_everything_except_disabled_true(self):
        req_sess = requests.Session()
        requests_login(req_sess, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        for data in (
            {"disabled": False},
            {"disabled": "true"},
            {"disabled": None},
            {"disabled": True, "valid": False},
        ):
            response = req_sess.patch(get_server_base() + "tasks/%s" % self.my_task.id, json=data)
            self.assertEqual(400, response.status_code, data)
        with session.begin():
            session.expire_all()
            self.assertEqual(self.my_task.valid, True)

    def test_disabling_twice_keeps_the_task_disabled(self):
        req_sess = requests.Session()
        requests_login(req_sess, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        for _ in range(2):
            response = patch_json(
                get_server_base() + "tasks/%s" % self.my_task.id,
                session=req_sess,
                data={"disabled": True},
            )
            response.raise_for_status()
            self.assertIs(response.json()["valid"], False)


class TaskUploadHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="upload")
        self.s = requests.Session()
        requests_login(self.s, self.user.user_name, "upload")

    def upload(self, rpm, filename=None, http=None):
        content = files("bkr.inttest.server").joinpath("task-rpms/" + rpm).read_bytes()
        return (http or self.s).post(
            get_server_base() + "tasks",
            files={"task_rpm": (filename or rpm, content)},
            headers={"Accept": "application/json"},
        )

    def assert_rejected(self, status_code, message, response):
        self.assertEqual(status_code, response.status_code, response.text)
        self.assertEqual(message, response.json()["detail"])

    def test_adds_and_updates_task(self):
        rpm = "tmp-distribution-beaker-task_test-%s.noarch.rpm"
        response = self.upload(rpm % "1.1-0")
        self.assertEqual(201, response.status_code, response.text)
        added = response.json()
        self.assertEqual(get_server_base() + "tasks/%s" % added["id"], response.headers["Location"])
        self.assertEqual("/distribution/beaker/task_test", added["name"])
        self.assertEqual("1.1-0", added["version"])
        self.assertEqual(self.user.user_name, added["uploader"])

        self.assert_rejected(
            409,
            "Failed to import because we already have " + rpm % "1.1-0",
            self.upload(rpm % "1.1-0"),
        )
        self.assert_rejected(
            400,
            "Failed to import task: Failed to import,  1.1-0 is the same version we already have",
            self.upload(rpm % "1.1-0", filename="renamed.rpm"),
        )

        response = self.upload(rpm % "2.0-5")
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(added["id"], response.json()["id"])
        self.assertEqual("2.0-5", response.json()["version"])

    def test_rejects_bad_uploads(self):
        for rpm, message in (
            ("invalid-task_file", "error reading package header"),
            (
                "tmp-distribution-beaker-long-task-RPM-1.0-1.noarch.rpm",
                "Task name should be <= 255 characters",
            ),
            (
                "tmp-distribution-beaker----redundant_slashes-1.0-0.noarch.rpm",
                "Task name must not contain redundant slashes",
            ),
            (
                "tmp-distribution-beaker-trailing_slash--1.0-0.noarch.rpm",
                "Task name must not end with slash",
            ),
        ):
            self.assert_rejected(400, "Failed to import task: " + message, self.upload(rpm))
        self.assertEqual(400, self.upload("empty.rpm").status_code)

    def test_rejects_bad_names(self):
        rpm = "invalid-task_file"
        self.assert_rejected(
            400, "Task RPM name should be <= 255 characters", self.upload(rpm, filename="x" * 256)
        )
        self.assert_rejected(
            400, "Task RPM name must not contain slashes", self.upload(rpm, filename="../x.rpm")
        )
        self.assert_rejected(
            400, "No task RPM specified", self.s.post(get_server_base() + "tasks", data={"x": "y"})
        )

    def test_needs_login(self):
        self.assertEqual(401, self.upload("invalid-task_file", http=requests).status_code)


class TaskExecutedTasksHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.task = data_setup.create_task()
            self.old = self.create_recipe("BlueShoe9")
            self.old.tasks[0].version = "1.0-0"
            self.new = self.create_recipe("BlueShoe10")
            self.new.tasks[0].version = "2.3-4"
            data_setup.create_job_for_recipes([data_setup.create_recipe()])

    def create_recipe(self, osmajor):
        recipe = data_setup.create_recipe(
            task_list=[self.task], distro_tree=data_setup.create_distro_tree(osmajor=osmajor)
        )
        data_setup.create_job_for_recipes([recipe])
        return recipe

    def get(self, **params):
        response = requests.get(
            get_server_base() + "tasks/%s/executed-tasks/" % self.task.id,
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()["entries"]

    def test_lists_only_this_task_newest_first(self):
        self.assertEqual(
            [self.new.tasks[0].id, self.old.tasks[0].id], [entry["id"] for entry in self.get()]
        )

    def test_filters(self):
        distro = self.old.distro_tree.distro.name
        for q in ("version:1.0-*", "osmajor:BlueShoe9", "distro:%s" % distro):
            self.assertEqual([self.old.tasks[0].id], [entry["id"] for entry in self.get(q=q)], q)

    def test_includes_recipes_without_distro_tree(self):
        with session.begin():
            self.old.distro_tree = None
        entry = self.get()[1]
        self.assertEqual(self.old.tasks[0].id, entry["id"])
        for field in ("distro_tree_id", "distro", "variant", "arch"):
            self.assertIsNone(entry[field])

    def test_unknown_task(self):
        self.assertEqual(
            404, requests.get(get_server_base() + "tasks/0/executed-tasks/").status_code
        )


class ExecutedTasksHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.jobs = [data_setup.create_completed_job() for _ in range(3)]
        self.recipes = [job.recipesets[0].recipes[0] for job in self.jobs]

    def get(self, **params):
        return requests.get(
            get_server_base() + "tasks/executed",
            params=params,
            headers={"Accept": "application/json"},
        )

    def get_ids(self, **params):
        response = self.get(**params)
        response.raise_for_status()
        return [entry["id"] for entry in response.json()["entries"]]

    def test_lists_all_newest_first(self):
        self.assertEqual(
            [recipe.tasks[0].id for recipe in reversed(self.recipes)], self.get_ids(page_size=3)
        )

    def test_pages_leave_out_deleted_jobs(self):
        first, second, third = self.recipes
        with session.begin():
            second.recipeset.job.deleted = datetime(2026, 1, 1)
        expected = [third.tasks[0].id, first.tasks[0].id]
        self.assertEqual(expected, self.get_ids(page_size=2))
        self.assertEqual(expected[:1], self.get_ids(page_size=1))
        self.assertEqual(expected[1:], self.get_ids(page_size=1, page=2))
        self.assertEqual(expected, self.get_ids(page_size=2, sort_by="id", order="desc"))

    def test_negative_search_includes_tasks_without_a_value(self):
        with session.begin():
            queued = data_setup.create_job().recipesets[0].recipes[0]
        query = "id:%s -system:" + self.recipes[0].resource.fqdn
        self.assertEqual([queued.tasks[0].id], self.get_ids(q=query % queued.tasks[0].id))
        self.assertEqual([], self.get_ids(q=query % self.recipes[0].tasks[0].id))

    def test_openstack_instance(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe, virt=True)
        (entry,) = self.get(recipe_task_id=recipe.tasks[0].id).json()["entries"]
        self.assertEqual("virt", entry["system_type"])
        self.assertEqual(str(recipe.resource.instance_id), entry["openstack_instance"]["id"])

    def test_filters_by_ids(self):
        first, second, _ = self.recipes
        both = [second.tasks[0].id, first.tasks[0].id]
        job_ids = [first.recipeset.job.id, second.recipeset.job.id]
        self.assertEqual(both, self.get_ids(job_id=job_ids))
        self.assertEqual(both, self.get_ids(job_id="%s,%s" % tuple(job_ids)))
        self.assertEqual(both, self.get_ids(recipe_task_id=both))
        self.assertEqual(
            both[1:], self.get_ids(job_id=job_ids, q="system:%s" % first.resource.fqdn)
        )
        for name, value in (
            ("task_id", first.tasks[0].task_id),
            ("distro_id", first.distro_tree.distro.id),
            ("distro_tree_id", first.distro_tree.id),
        ):
            self.assertIn(both[1], self.get_ids(**{name: value, "job_id": job_ids}))
            self.assertEqual([], self.get_ids(**{name: 0}))

    def test_ids_limit_every_list(self):
        first, second, _ = self.recipes
        with session.begin():
            second.distro_tree = first.distro_tree
            second.tasks[0].task = first.tasks[0].task
        for path in (
            "distros/%s/executed-tasks/" % first.distro_tree.distro.id,
            "distrotrees/%s/executed-tasks/" % first.distro_tree.id,
            "tasks/%s/executed-tasks/" % first.tasks[0].task_id,
        ):
            with self.subTest(path=path):
                response = requests.get(
                    get_server_base() + path,
                    params={"job_id": first.recipeset.job.id},
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                self.assertEqual(
                    [first.tasks[0].id], [entry["id"] for entry in response.json()["entries"]]
                )

    def test_sorts_by_every_field(self):
        ids = [recipe.tasks[0].id for recipe in self.recipes]
        for name in (
            "id",
            "t_id",
            "recipe_id",
            "whiteboard",
            "name",
            "version",
            "distro",
            "osmajor",
            "variant",
            "arch",
            "system",
            "started_at",
            "finished_at",
            "status",
            "result",
        ):
            with self.subTest(name=name):
                found = self.get_ids(recipe_task_id=ids, sort_by=name, order="desc")
                self.assertEqual(sorted(ids), sorted(found))
                if name in ("id", "t_id", "recipe_id"):
                    self.assertEqual(ids[::-1], found)
                    self.assertEqual(ids, self.get_ids(recipe_task_id=ids, sort_by=name))

    def test_old_search_links_keep_the_ids(self):
        response = requests.get(
            get_server_base() + "tasks/executed",
            params={"task": "/x", "job_id": ["", "12", "34"], "task_id": ""},
            headers={"Accept": "text/html"},
            allow_redirects=False,
        )
        self.assertEqual(302, response.status_code)
        query = parse_qs(urlsplit(response.headers["Location"]).query)
        self.assertEqual(["12,34"], query["job_id"])
        self.assertNotIn("task_id", query)

    def test_old_search_links_can_be_empty(self):
        kept = {"q": ["name:/x"], "page": ["2"], "sort_by": ["id"], "job_id": ["12", "34"]}
        for params, expected in (
            ({"task": "", "result": ""}, {}),
            ({"arch_id": "0", "is_failed": "", **kept}, kept),
        ):
            with self.subTest(params=params):
                response = requests.get(
                    get_server_base() + "tasks/executed",
                    params=params,
                    headers={"Accept": "text/html"},
                )
                self.assertEqual(200, response.status_code)
                self.assertEqual([302], [step.status_code for step in response.history])
                query = parse_qs(urlsplit(response.url).query)
                self.assertEqual(expected, query)

    def test_rejects_ids_which_are_not_numbers(self):
        self.assertEqual(400, self.get(job_id="x").status_code)

    def test_rejects_invalid_query_parameters(self):
        for params in ({"sort_by": "color"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
            with self.subTest(params=params):
                self.assertEqual(400, self.get(**params).status_code)

    def test_every_page_has_the_count(self):
        ids = [recipe.tasks[0].id for recipe in self.recipes]
        result = self.get(recipe_task_id=ids, page_size=1).json()
        self.assertEqual((3, 1, 1), (result["count"], result["page"], result["page_size"]))
        everything = self.get(page_size=1).json()["count"]
        with session.begin():
            self.recipes[0].recipeset.job.deleted = datetime(2026, 1, 1)
        self.assertEqual(2, self.get(recipe_task_id=ids, page_size=1).json()["count"])
        self.assertEqual(
            everything - len(self.recipes[0].tasks), self.get(page_size=1).json()["count"]
        )


class TaskByNameHTTPTest(DatabaseTestCase):
    def test_redirects_to_task(self):
        with session.begin():
            task = data_setup.create_task()
        for path in ("tasks%s", "tasks/%s", "tasks%s/"):
            response = requests.get(
                get_server_base() + path % task.name, headers={"Accept": "application/json"}
            )
            response.raise_for_status()
            self.assertEqual(get_server_base() + "tasks/%s" % task.id, response.url)
            self.assertEqual(task.name, response.json()["name"])
