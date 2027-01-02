# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session
from bkr.server.model import Activity, User


class ActivityHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for searching activity: /activity/*.
    """

    def record_activity(self, obj, service="testdata", new="omgwtfbbq"):
        return obj.record_activity(
            service=service,
            user=User.by_user_name(data_setup.ADMIN_USER),
            action="Changed",
            field="Nonsense",
            old="asdf",
            new=new,
        )

    def check_search(self, path, query, present, absent):
        response = requests.get(
            get_server_base() + path,
            params={"q": query, "page_size": 500},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        ids = [entry["id"] for entry in response.json()["entries"]]
        for activity in present:
            self.assertIn(activity.id, ids)
        for activity in absent:
            self.assertNotIn(activity.id, ids)

    def test_can_search_custom_service(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
            act1 = self.record_activity(distro_tree, service="TESTSERVICE")
            act2 = self.record_activity(distro_tree, service="TESTSERVICE2")
        self.check_search(
            "activity/distrotree", "service:TESTSERVICE", present=[act1], absent=[act2]
        )

    def test_can_search_by_distro_tree_specifics(self):
        with session.begin():
            act1 = self.record_activity(data_setup.create_distro_tree(arch="i386"))
            act2 = self.record_activity(data_setup.create_distro_tree(arch="x86_64"))
        self.check_search(
            "activity/distrotree", "distro_tree.arch:i386", present=[act1], absent=[act2]
        )

    def test_can_search_by_system_name(self):
        with session.begin():
            system = data_setup.create_system()
            act1 = self.record_activity(system)
            act2 = self.record_activity(data_setup.create_system())
        self.check_search(
            "activity/system", "system.fqdn:%s" % system.fqdn, present=[act1], absent=[act2]
        )

    def test_can_search_by_lab_controller_name(self):
        with session.begin():
            lab_controller = data_setup.create_labcontroller()
            act1 = self.record_activity(lab_controller)
            act2 = self.record_activity(data_setup.create_labcontroller())
        self.check_search(
            "activity/labcontroller",
            "lab_controller.fqdn:%s" % lab_controller.fqdn,
            present=[act1],
            absent=[act2],
        )

    def test_can_search_by_distro_name(self):
        with session.begin():
            distro = data_setup.create_distro()
            act1 = self.record_activity(distro)
            act2 = self.record_activity(data_setup.create_distro())
        self.check_search(
            "activity/distro", "distro.name:%s" % distro.name, present=[act1], absent=[act2]
        )

    def test_can_search_by_group_name(self):
        with session.begin():
            group = data_setup.create_group()
            act1 = self.record_activity(group)
            act2 = self.record_activity(data_setup.create_group())
        self.check_search(
            "activity/group",
            "group.group_name:%s" % group.group_name,
            present=[act1],
            absent=[act2],
        )

    def test_system_pool_activity(self):
        with session.begin():
            pool1 = data_setup.create_system_pool()
            act1 = self.record_activity(pool1)
            pool2 = data_setup.create_system_pool()
            act2 = self.record_activity(pool2)
        self.check_search(
            "activity/pool", "pool.name:%s" % pool1.name, present=[act1], absent=[act2]
        )
        self.check_search(
            "activity/pool",
            "pool.owner.user_name:%s" % pool2.owner.user_name,
            present=[act2],
            absent=[act1],
        )

        with session.begin():
            pool1.owning_user = None
            pool1.owning_group = data_setup.create_group()
        self.check_search(
            "activity/pool",
            "pool.owner.group_name:%s" % pool1.owner.group_name,
            present=[act1],
            absent=[act2],
        )

    def test_recipe_activity(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            act1 = self.record_activity(recipe, new="newwhiteboard")
            act2 = self.record_activity(recipe, new="otherwhiteboard")
        self.check_search(
            "activity/",
            "field_name:Nonsense new_value:newwhiteboard",
            present=[act1],
            absent=[act2],
        )

    def get_entries(self, path, **params):
        response = requests.get(
            get_server_base() + path, params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()["entries"]

    def test_lists_return_the_changed_object(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(variant="Server", arch="i386")
            distro = distro_tree.distro
            group = data_setup.create_group()
            lab_controller = data_setup.create_labcontroller()
            system = data_setup.create_system()
            user = data_setup.create_user()
            recipe = data_setup.create_recipe(whiteboard="changed")
            job = data_setup.create_job_for_recipes([recipe])
            recipeset = recipe.recipeset
            objects = [distro, distro_tree, group, lab_controller, system, user]
            objects += [job, recipeset, recipe]
            activities = [self.record_activity(obj) for obj in objects]
            session.flush()
        distro_json = {"id": distro.id, "name": distro.name}
        expected = [
            ("distro", "distro_activity", "distro", distro_json),
            (
                "distrotree",
                "distro_tree_activity",
                "distro_tree",
                {
                    "id": distro_tree.id,
                    "distro": distro_json,
                    "variant": "Server",
                    "arch": "i386",
                },
            ),
            (
                "group",
                "group_activity",
                "group",
                {
                    "id": group.group_id,
                    "group_name": group.group_name,
                    "display_name": group.display_name,
                    "description": group.description,
                    "membership_type": "normal",
                    "ldap": False,
                },
            ),
            (
                "labcontroller",
                "lab_controller_activity",
                "lab_controller",
                {"fqdn": lab_controller.fqdn},
            ),
            ("system", "system_activity", "system", {"fqdn": system.fqdn}),
            (
                None,
                "user_activity",
                "object",
                {
                    "user_name": user.user_name,
                    "display_name": user.display_name,
                    "email_address": user.email_address,
                    "disabled": False,
                    "removed": None,
                },
            ),
            (None, "job_activity", "job", {"id": job.id, "t_id": job.t_id}),
            (
                None,
                "recipeset_activity",
                "recipeset",
                {
                    "id": recipeset.id,
                    "t_id": recipeset.t_id,
                    "job": {"id": job.id, "t_id": job.t_id},
                },
            ),
            (
                None,
                "recipe_activity",
                "recipe",
                {
                    "id": recipe.id,
                    "t_id": recipe.t_id,
                    "whiteboard": "changed",
                    "recipeset": {"id": recipeset.id, "t_id": recipeset.t_id},
                },
            ),
        ]
        for activity, (path, type_, key, obj) in zip(activities, expected, strict=True):
            with self.subTest(type=type_):
                (entry,) = self.get_entries("activity/", q="id:%s" % activity.id, page_size=5)
                self.assertEqual(entry["type"], type_)
                self.assertEqual(entry["user"]["user_name"], data_setup.ADMIN_USER)
                self.assertEqual((entry["old_value"], entry["new_value"]), ("asdf", "omgwtfbbq"))
                self.assertEqual(entry[key], obj)
                if path:
                    path = "activity/" + path
                    self.assertEqual(
                        self.get_entries(path, q="id:%s" % activity.id, page_size=5), [entry]
                    )

    def test_activity_without_an_object_or_user(self):
        with session.begin():
            activity = Activity(None, "testdata", "Removed", "Group", "oldgroup")
            session.add(activity)
            session.flush()
        (entry,) = self.get_entries("activity/", q="id:%s" % activity.id, page_size=5)
        self.assertEqual(entry["type"], "activity")
        self.assertIsNone(entry["user"])
        self.assertIsNone(entry["new_value"])

    def test_newest_activity_is_first(self):
        with session.begin():
            system = data_setup.create_system()
            activities = [self.record_activity(system) for _ in range(3)]
            session.flush()
        ids = [activity.id for activity in activities]
        q = "system.fqdn:%s field_name:Nonsense" % system.fqdn
        entries = self.get_entries("activity/system", q=q, page_size=2)
        self.assertEqual([entry["id"] for entry in entries], [ids[2], ids[1]])
        entries = self.get_entries(
            "activity/system", q=q, sort_by="id", order="asc", page_size=2, page=2
        )
        self.assertEqual([entry["id"] for entry in entries], [ids[2]])

    def test_pool_activity_returns_id_and_name_of_the_pool(self):
        with session.begin():
            pool = data_setup.create_system_pool(systems=[data_setup.create_system()])
            activity = self.record_activity(pool)
            session.flush()
        for path in ("activity/", "activity/pool"):
            with self.subTest(path=path):
                (entry,) = self.get_entries(path, q="id:%s" % activity.id)
                self.assertEqual(entry["pool"], {"id": pool.id, "name": pool.name})

    def test_lists_return_count_and_utc_times(self):
        with session.begin():
            system = data_setup.create_system()
            for _ in range(3):
                activity = self.record_activity(system)
            activity.created = datetime.datetime(2026, 1, 31, 12, 30, 5)
            session.flush()
        q = "system.fqdn:%s field_name:Nonsense" % system.fqdn
        response = requests.get(
            get_server_base() + "activity/system",
            params={"q": q, "page_size": 1},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["count"], 3)
        self.assertEqual(response.json()["entries"][0]["created"], "2026-01-31T12:30:05Z")

    def test_invalid_query_parameters_are_rejected(self):
        for path in (
            "",
            "distro",
            "distrotree",
            "group",
            "labcontroller",
            "system",
            "pool",
        ):
            for params in ({"sort_by": "color"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
                with self.subTest(path=path, params=params):
                    response = requests.get(
                        get_server_base() + "activity/" + path,
                        params=params,
                        headers={"Accept": "application/json"},
                    )
                    self.assertEqual(response.status_code, 400)

    def test_count_has_only_the_type_of_the_list(self):
        service = data_setup.unique_name("service%s")
        with session.begin():
            system = data_setup.create_system()
            self.record_activity(system, service=service)
            self.record_activity(system, service=service)
            self.record_activity(data_setup.create_group(), service=service)
        for path, q, count in [
            ("activity/", "service:%s" % service, 3),
            ("activity/system", "service:%s" % service, 2),
            ("activity/system", service, 2),
            ("activity/system", "service:%s system.fqdn:%s" % (service, system.fqdn), 2),
            ("activity/system", "service:%s system.fqdn:other" % service, 0),
            ("activity/group", "service:%s" % service, 1),
            ("activity/pool", "service:%s" % service, 0),
        ]:
            with self.subTest(path=path, q=q):
                response = requests.get(
                    get_server_base() + path,
                    params={"q": q},
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                self.assertEqual(response.json()["count"], count)
                self.assertEqual(len(response.json()["entries"]), count)
