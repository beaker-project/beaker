# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session
from bkr.server.model import User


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
