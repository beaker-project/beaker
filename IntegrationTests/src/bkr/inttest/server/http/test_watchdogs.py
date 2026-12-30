# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import timedelta

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session


class WatchdogsHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.kill_time = utcnow().replace(microsecond=0) + timedelta(days=2)
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.running = self.create_recipe(data_setup.mark_recipe_running)
            self.running.watchdog.kill_time = self.kill_time
            self.installing = self.create_recipe(data_setup.mark_recipe_installing)
            self.installing.watchdog.kill_time = self.kill_time + timedelta(days=1)

    def create_recipe(self, mark, **kwargs):
        recipe = data_setup.create_recipe()
        data_setup.create_job_for_recipes([recipe])
        mark(recipe, lab_controller=self.lc, **kwargs)
        return recipe

    def get(self, q="", **params):
        params["q"] = ("lab_controller:%s %s" % (self.lc.fqdn, q)).strip()
        response = requests.get(
            get_server_base() + "watchdogs", params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def get_recipe_ids(self, q="", **params):
        return [entry["recipe_id"] for entry in self.get(q, **params)["entries"]]

    def test_describes_watchdogs(self):
        running, installing = self.get()["entries"]
        self.assertEqual(
            {
                "id": self.running.watchdog.id,
                "job_id": self.running.recipeset.job.id,
                "recipe_id": self.running.id,
                "system": self.running.resource.fqdn,
                "system_type": "system",
                "openstack_instance": None,
                "lab_controller": self.lc.fqdn,
                "task": self.running.tasks[0].name,
                "task_id": self.running.tasks[0].task_id,
                "kill_time": self.kill_time.isoformat() + "Z",
            },
            running,
        )
        self.assertEqual(self.installing.id, installing["recipe_id"])
        self.assertIsNone(installing["task"])
        self.assertIsNone(installing["task_id"])

    def test_describes_openstack_instances(self):
        with session.begin():
            recipe = self.create_recipe(data_setup.mark_recipe_running, virt=True)
        (entry,) = self.get("recipe_id:%s" % recipe.id)["entries"]
        self.assertEqual("virt", entry["system_type"])
        self.assertEqual(recipe.resource.fqdn, entry["system"])
        self.assertEqual(str(recipe.resource.instance_id), entry["openstack_instance"]["id"])
        self.assertEqual(
            str(recipe.resource.floating_ip), entry["openstack_instance"]["floating_ip"]
        )

    def test_leaves_out_expired_watchdogs(self):
        with session.begin():
            self.running.watchdog.kill_time = utcnow() - timedelta(days=1)
        self.assertEqual([self.installing.id], self.get_recipe_ids())

    def test_filters_by_every_field(self):
        tomorrow = self.kill_time.date() + timedelta(days=1)
        for q in (
            "id:%s" % self.running.watchdog.id,
            "job_id:%s" % self.running.recipeset.job.id,
            "recipe_id:%s" % self.running.id,
            "system:%s" % self.running.resource.fqdn,
            "task:%s" % self.running.tasks[0].name,
            "kill_time:[* TO %s]" % self.kill_time.date(),
            "-kill_time:%s" % tomorrow,
        ):
            self.assertEqual([self.running.id], self.get_recipe_ids(q), q)

    def test_sorts_by_every_field(self):
        ids = [self.running.id, self.installing.id]
        for name in ("id", "job_id", "recipe_id", "kill_time"):
            self.assertEqual(ids, self.get_recipe_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_recipe_ids(sort_by=name, order="desc"))
        self.assertEqual(ids[::-1], self.get_recipe_ids(sort_by="task"))

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result["count"])
        self.assertEqual([self.installing.id], [entry["recipe_id"] for entry in result["entries"]])
