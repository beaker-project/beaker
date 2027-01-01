# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login
from bkr.server.model import session


class ReservationsHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="reserver")
            self.system = data_setup.create_system()
            self.reserve(self.system, datetime(2012, 10, 31, 23, 0, 0))
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"

    def reserve(self, system, start, finish=None):
        data_setup.create_manual_reservation(system, start, finish, user=self.user)

    def get_entries(self, q, **params):
        response = self.s.get(get_server_base() + "reservations", params=dict(params, q=q))
        response.raise_for_status()
        return response.json()["entries"]

    def get_fqdns(self, q, **params):
        return [entry["fqdn"] for entry in self.get_entries(q, **params)]

    def test_describes_a_manual_reservation(self):
        with session.begin():
            borrower = data_setup.create_user()
            self.system.loaned = borrower
            pools = [data_setup.create_system_pool(systems=[self.system]) for _ in range(2)]
            expected = {
                "id": self.system.open_reservation.id,
                "fqdn": self.system.fqdn,
                "loaned_to": borrower.user_name,
                "pools": sorted(pool.name for pool in pools),
                "started_at": "2012-10-31T23:00:00Z",
                "user": self.user.user_name,
                "type": "manual",
                "recipe_id": None,
            }
        self.assertEqual([expected], self.get_entries("fqdn:%s" % self.system.fqdn))

    def test_describes_a_recipe_reservation(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe], owner=self.user)
            data_setup.mark_recipe_running(recipe)
            fqdn = recipe.resource.system.fqdn
            recipe_id = recipe.id
        (entry,) = self.get_entries("fqdn:%s" % fqdn)
        self.assertEqual("recipe", entry["type"])
        self.assertEqual(recipe_id, entry["recipe_id"])
        self.assertEqual(self.user.user_name, entry["user"])
        self.assertIsNone(entry["loaned_to"])

    def test_skips_systems_which_are_not_reserved(self):
        with session.begin():
            returned = data_setup.create_system()
            self.reserve(returned, datetime(2012, 1, 1), datetime(2012, 1, 2))
            unused = data_setup.create_system()
        self.assertEqual([], self.get_fqdns("fqdn:%s" % returned.fqdn))
        self.assertEqual([], self.get_fqdns("fqdn:%s" % unused.fqdn))

    def test_hides_systems_the_user_cannot_view(self):
        with session.begin():
            other = data_setup.create_user(password="other")
            hidden = data_setup.create_system(private=True)
            self.reserve(hidden, datetime(2012, 1, 1))
        q = "fqdn:%s" % hidden.fqdn
        self.assertEqual([], self.get_fqdns(q))
        login(self.s, user=other.user_name, password="other")
        self.assertEqual([], self.get_fqdns(q))
        self.s.cookies.clear()
        login(self.s, user=self.user.user_name, password="reserver")
        self.assertEqual([hidden.fqdn], self.get_fqdns(q))

    def test_oldest_reservation_is_first(self):
        with session.begin():
            older = data_setup.create_system()
            self.reserve(older, datetime(2011, 1, 1))
        q = "user:%s" % self.user.user_name
        self.assertEqual([older.fqdn, self.system.fqdn], self.get_fqdns(q))
        self.assertEqual(
            [self.system.fqdn, older.fqdn], self.get_fqdns(q, sort_by="started_at", order="desc")
        )

    def test_filters_by_pool_loan_and_date(self):
        with session.begin():
            borrower = data_setup.create_user()
            pool = data_setup.create_system_pool()
            other = data_setup.create_system(loaned=borrower)
            pool.systems.append(other)
            self.reserve(other, datetime(2013, 5, 6, 7, 8, 9))
        user = "user:%s " % self.user.user_name
        for q in (
            "pools:%s" % pool.name,
            "loaned_to:%s" % borrower.user_name,
            "started_at:2013-05-06",
        ):
            self.assertEqual([other.fqdn], self.get_fqdns(user + q))

    def test_pages(self):
        with session.begin():
            newer = data_setup.create_system()
            self.reserve(newer, datetime(2013, 1, 1))
        q = "user:%s" % self.user.user_name
        self.assertEqual([newer.fqdn], self.get_fqdns(q, page_size=1, page=2))

    def test_rejects_invalid_parameters(self):
        for params in ({"sort_by": "pools"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
            response = self.s.get(get_server_base() + "reservations", params=params)
            self.assertEqual(400, response.status_code, params)
