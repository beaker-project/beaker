# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.database import session
from bkr.server.model import LogRecipeTask, Permission


class DistrosHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.prefix = data_setup.unique_name("httpdistro%s")
        with session.begin():
            data_setup.create_labcontroller()
            self.old = self.create_distro(
                "A", "AOldLinux1", "1", datetime(2020, 1, 15), tags=["STABLE", "RELEASED"]
            )
            self.new = self.create_distro(
                "B", "BNewLinux2", "2", datetime(2021, 1, 15), tags=["STABLE"]
            )

    def create_distro(self, suffix, osmajor, osminor, date_created, tags):
        distro = data_setup.create_distro(
            name=self.prefix + suffix,
            osmajor=osmajor,
            osminor=osminor,
            tags=tags,
            date_created=date_created,
        )
        data_setup.create_distro_tree(distro=distro)
        return distro

    def get(self, q="", **params):
        params["q"] = ("name:%s* %s" % (self.prefix, q)).strip()
        response = requests.get(
            get_server_base() + "distros", params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def get_ids(self, q="", **params):
        return [entry["id"] for entry in self.get(q, **params)["entries"]]

    def test_describes_distros_newest_first(self):
        new, old = self.get()["entries"]
        self.assertEqual(
            {
                "id": self.old.id,
                "name": self.old.name,
                "osmajor": "AOldLinux1",
                "osminor": "1",
                "created_at": "2020-01-15T00:00:00Z",
                "tags": ["RELEASED", "STABLE"],
            },
            old,
        )
        self.assertEqual(self.new.id, new["id"])

    def test_leaves_out_distros_which_are_not_in_any_lab(self):
        with session.begin():
            self.new.trees[0].lab_controller_assocs[:] = []
        self.assertEqual([self.old.id], self.get_ids())

    def test_filters_by_every_field(self):
        for q in (
            "id:%s" % self.old.id,
            "name:%s" % self.old.name,
            "osmajor:AOldLinux1",
            "osminor:1",
            "created_at:2020-01-15",
            "created_at:[* TO 2020-12-31]",
            "tags:RELEASED",
            "RELEASED",
        ):
            self.assertEqual([self.old.id], self.get_ids(q), q)
        self.assertEqual([self.new.id], self.get_ids("-tags:RELEASED"))

    def test_plain_words_match_any_part_of_the_name(self):
        text = self.old.name[2:]
        self.assertEqual([self.old.id], self.get_ids(text))
        self.assertEqual([self.new.id], self.get_ids("-" + text))
        self.assertEqual([], self.get_ids("name:" + text))
        self.assertEqual([], self.get_ids(text.replace("t", "_")))

    def test_sorts_by_every_field(self):
        ids = [self.old.id, self.new.id]
        for name in ("id", "name", "osmajor", "osminor", "created_at"):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order="desc"))

    def test_rejects_unknown_query_parameters(self):
        for params in ({"sort_by": "tags"}, {"colour": "red"}):
            response = requests.get(
                get_server_base() + "distros", params=params, headers={"Accept": "application/json"}
            )
            self.assertEqual(400, response.status_code)

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result["count"])
        self.assertEqual([self.old.id], [entry["id"] for entry in result["entries"]])


class DistroHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.distro = data_setup.create_distro(
                osmajor="DetailLinux", osminor="3", tags=["SAD"], date_created=datetime(2020, 1, 15)
            )
            self.tree = data_setup.create_distro_tree(
                distro=self.distro, variant="Client", arch="x86_64", lab_controllers=[self.lc]
            )
        self.url = get_server_base() + "distros/%s" % self.distro.id
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"

    def login_as_tagger(self):
        with session.begin():
            user = data_setup.create_user(password="tagger")
            group = data_setup.create_group()
            group.permissions.append(Permission.by_name("tag_distro"))
            group.add_member(user)
        requests_login(self.s, user, "tagger")
        return user

    def check_activity(self, action, old, new):
        with session.begin():
            session.refresh(self.distro)
            activity = self.distro.activity[0]
            self.assertEqual(
                ("HTTP", "Tag", action, old, new),
                (
                    activity.service,
                    activity.field_name,
                    activity.action,
                    activity.old_value,
                    activity.new_value,
                ),
            )

    def test_describes_a_distro(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        self.assertEqual(
            {
                "id": self.distro.id,
                "name": self.distro.name,
                "osmajor": "DetailLinux",
                "osminor": "3",
                "created_at": "2020-01-15T00:00:00Z",
                "tags": ["SAD"],
                "can_edit": False,
                "trees": [
                    {
                        "id": self.tree.id,
                        "variant": "Client",
                        "arch": "x86_64",
                        "lab_controllers": [self.lc.fqdn],
                    }
                ],
            },
            response.json(),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=830940
    def test_tree_which_is_not_in_any_lab(self):
        with session.begin():
            self.tree.lab_controller_assocs[:] = []
        (tree,) = self.s.get(self.url).json()["trees"]
        self.assertEqual(self.tree.id, tree["id"])
        self.assertEqual([], tree["lab_controllers"])

    def test_unknown_distro(self):
        self.login_as_tagger()
        url = get_server_base() + "distros/0"
        self.assertEqual(404, self.s.get(url).status_code)
        self.assertEqual(404, self.s.get(url + "/executed-tasks/").status_code)
        self.assertEqual(404, self.s.delete(url + "/tags/SAD").status_code)
        self.assertEqual(
            404, post_json(url + "/tags/", session=self.s, data={"tag": "HAPPY"}).status_code
        )

    def test_adds_a_tag(self):
        self.login_as_tagger()
        response = post_json(self.url + "/tags/", session=self.s, data={"tag": " HAPPY "})
        self.assertEqual(204, response.status_code)
        self.assertEqual(["HAPPY", "SAD"], self.s.get(self.url).json()["tags"])
        self.check_activity("Added", None, "HAPPY")

    def test_can_edit_with_the_tag_permission(self):
        self.login_as_tagger()
        self.assertIs(self.s.get(self.url).json()["can_edit"], True)

    def test_adding_a_tag_twice_changes_nothing(self):
        self.login_as_tagger()
        for tag in ("SAD", "sad"):
            response = post_json(self.url + "/tags/", session=self.s, data={"tag": tag})
            self.assertEqual(204, response.status_code)
        self.assertEqual(["SAD"], self.s.get(self.url).json()["tags"])
        with session.begin():
            session.refresh(self.distro)
            self.assertEqual([], self.distro.activity)

    def test_rejects_an_invalid_tag(self):
        self.login_as_tagger()
        for data in (
            {"tag": " "},
            {"tag": 1},
            {"tag": "x" * 256},
            {"name": "HAPPY"},
            {"tag": "HAPPY", "name": "HAPPY"},
        ):
            response = post_json(self.url + "/tags/", session=self.s, data=data)
            self.assertEqual(400, response.status_code)

    def test_removes_a_tag(self):
        self.login_as_tagger()
        self.assertEqual(204, self.s.delete(self.url + "/tags/SAD").status_code)
        self.assertEqual([], self.s.get(self.url).json()["tags"])
        self.check_activity("Removed", "SAD", None)
        self.assertEqual(404, self.s.delete(self.url + "/tags/SAD").status_code)

    def test_same_tag_is_changed_by_parallel_requests(self):
        self.login_as_tagger()
        url = self.url + "/tags/"
        with ThreadPoolExecutor(max_workers=4) as pool:
            for _ in range(5):
                added = pool.map(
                    lambda _: post_json(url, session=self.s, data={"tag": "PARALLEL"}), range(4)
                )
                self.assertEqual([204] * 4, [response.status_code for response in added])
                removed = pool.map(lambda _: self.s.delete(url + "PARALLEL"), range(4))
                self.assertEqual(
                    [204, 404, 404, 404], sorted(response.status_code for response in removed)
                )

    def test_permission_is_needed_to_change_tags(self):
        def statuses():
            return [
                post_json(self.url + "/tags/", session=self.s, data={"tag": "HAPPY"}).status_code,
                self.s.delete(self.url + "/tags/SAD").status_code,
            ]

        self.assertEqual([401, 401], statuses())
        self.assertIs(self.s.get(self.url).json()["can_edit"], False)
        with session.begin():
            user = data_setup.create_user(password="password")
        requests_login(self.s, user, "password")
        self.assertEqual([403, 403], statuses())
        self.assertIs(self.s.get(self.url).json()["can_edit"], False)
        self.assertEqual(["SAD"], self.s.get(self.url).json()["tags"])


class DistroExecutedTasksHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.tree = data_setup.create_distro_tree(variant="Client", arch="x86_64")
            self.done = self.create_recipe(self.tree, "done")
            data_setup.mark_recipe_complete(self.done, lab_controller=self.lc)
            self.running = self.create_recipe(self.tree, "running")
            data_setup.mark_recipe_running(self.running, lab_controller=self.lc)
            self.other = self.create_recipe(data_setup.create_distro_tree(), "done")
            data_setup.mark_recipe_complete(self.other, lab_controller=self.lc)

    def create_recipe(self, distro_tree, whiteboard):
        recipe = data_setup.create_recipe(
            distro_tree=distro_tree,
            whiteboard=whiteboard,
            task_name=data_setup.unique_name("/executed/%s"),
        )
        data_setup.create_job_for_recipes([recipe])
        return recipe

    def get(self, **params):
        response = requests.get(
            get_server_base() + "distros/%s/executed-tasks/" % self.tree.distro.id,
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()["entries"]

    def get_ids(self, **params):
        return [entry["id"] for entry in self.get(**params)]

    def test_describes_executed_tasks_newest_first(self):
        running, done = self.get()
        task = self.done.tasks[0]
        self.assertEqual(self.running.tasks[0].id, running["id"])
        self.assertIsNone(running["finished_at"])
        self.assertTrue(running["kill_time"].endswith("Z"))
        self.assertEqual([], running["logs"])
        self.assertTrue(done.pop("started_at").endswith("Z"))
        self.assertTrue(done.pop("finished_at").endswith("Z"))
        self.assertEqual(
            {
                "id": task.id,
                "t_id": task.t_id,
                "recipe_id": self.done.id,
                "whiteboard": "done",
                "name": task.name,
                "version": task.version,
                "task_id": task.task_id,
                "distro_tree_id": self.tree.id,
                "distro": self.tree.distro.name,
                "variant": "Client",
                "arch": "x86_64",
                "system": self.done.resource.fqdn,
                "system_type": "system",
                "openstack_instance": None,
                "status": "Completed",
                "result": "Pass",
                "kill_time": None,
                "logs": [
                    {"id": log.id, "path": "tasks/dummy.txt", "href": log.href} for log in task.logs
                ],
            },
            done,
        )

    def test_pages_are_full_when_tasks_have_many_logs(self):
        with session.begin():
            for i in range(3):
                self.running.tasks[0].logs.append(LogRecipeTask(filename="%s.log" % i))
        ids = [self.running.tasks[0].id, self.done.tasks[0].id]
        self.assertEqual(ids, self.get_ids(page_size=2))
        self.assertEqual(ids[1:], self.get_ids(page_size=1, page=2))
        self.assertEqual(
            ["0.log", "1.log", "2.log"], sorted(log["path"] for log in self.get()[0]["logs"])
        )

    def test_leaves_out_deleted_jobs(self):
        with session.begin():
            self.done.recipeset.job.deleted = utcnow()
        self.assertEqual([self.running.tasks[0].id], self.get_ids())

    def test_filters(self):
        task = self.done.tasks[0]
        for q in (
            "id:%s" % task.id,
            "recipe_id:%s" % self.done.id,
            "whiteboard:done",
            "name:%s" % task.name,
            "system:%s" % self.done.resource.fqdn,
            "status:Completed",
            "result:Pass",
            "finished_at:*",
        ):
            self.assertEqual([task.id], self.get_ids(q=q), q)
        self.assertEqual(2, len(self.get_ids(q="variant:Client arch:x86_64")))

    def test_sorts(self):
        ids = [self.done.tasks[0].id, self.running.tasks[0].id]
        for name in ("id", "t_id", "recipe_id", "whiteboard"):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order="desc"))
