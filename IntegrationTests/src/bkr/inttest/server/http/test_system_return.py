# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json, put_json
from bkr.server.database import session
from bkr.server.model import SystemStatus, TaskStatus


class SystemReturnHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for returning a system:
    /systems/<fqdn>/reservations/+current.
    """

    def test_cannot_return_running_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe)
            system = recipe.resource.system
        s = requests.Session()
        requests_login(s)
        response = put_json(
            get_server_base() + "systems/%s/reservations/+current" % system.fqdn,
            session=s,
            data=dict(finish_time="now"),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Cannot return system with running %s" % recipe.t_id
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=747328
    def test_cant_return_sneakily(self):
        with session.begin():
            system = data_setup.create_system(shared=True, status=SystemStatus.manual)
            user = data_setup.create_user(password="password")
        admin_session = requests.Session()
        requests_login(admin_session)
        response = post_json(
            get_server_base() + "systems/%s/reservations/" % system.fqdn,
            session=admin_session,
            data={},
        )
        response.raise_for_status()

        s = requests.Session()
        requests_login(s, user.user_name, "password")
        response = put_json(
            get_server_base() + "systems/%s/reservations/+current" % system.fqdn,
            session=s,
            data=dict(finish_time="now"),
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot return system", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1102442
    def test_system_reserved_on_recipe(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            lc = data_setup.create_labcontroller()
            system = data_setup.create_system(owner=user, lab_controller=lc)
            recipe = data_setup.create_recipe(reservesys=True)
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe, system=system)
            job.update_status()
        self.assertEqual(recipe.status, TaskStatus.reserved)
        s = requests.Session()
        requests_login(s, user.user_name, "password")
        response = put_json(
            get_server_base() + "systems/%s/reservations/+current" % system.fqdn,
            session=s,
            data=dict(finish_time="now"),
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(job.status, TaskStatus.completed)
            self.assertEqual(system.user, None)
