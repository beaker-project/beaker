# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as send_login
from bkr.inttest.server.requests_utils import patch_json, post_json, put_json
from bkr.server.database import session
from bkr.server.model import Activity, SystemPermission, SystemPool


class SystemPoolHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the pool editing page.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.system = data_setup.create_system(owner=self.owner, shared=False)
            self.pool = data_setup.create_system_pool(owning_user=self.owner)
            self.user = data_setup.create_user(password="password")
            self.group = data_setup.create_group()
            self.pool.systems[:] = [self.system]

    def test_create_system_pool(self):
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        data = {
            "name": "newtest",
            "description": "newtestdesciprtion",
        }
        response = post_json(get_server_base() + "pools/", session=s, data=data)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], data["name"])
        self.assertEqual(response.json()["description"], data["description"])
        self.assertEqual(response.headers["Location"], get_server_base() + "pools/newtest/")
        with session.begin():
            pool = SystemPool.by_name("newtest")
            self.assertEqual(pool.name, "newtest")
            self.assertEqual(pool.description, "newtestdesciprtion")
            self.assertEqual(pool.owner.user_name, self.owner.user_name)
            self.assertEqual(pool.access_policy.rules[0].everybody, True)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1498374
    def test_cannot_create_system_pool_owned_by_deleted_user(self):
        with session.begin():
            self.owner.removed = utcnow()
        s = requests.Session()
        send_login(s)
        response = post_json(
            get_server_base() + "pools/",
            session=s,
            data={"name": "asdf", "owner": {"user_name": self.owner.user_name}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "System pool cannot be owned by deleted user %s" % self.owner.user_name,
        )

    def test_get_system_pool(self):
        response = requests.get(
            get_server_base() + "pools/%s/" % self.pool.name, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.pool.id)
        self.assertEqual(json["name"], self.pool.name)
        self.assertEqual(json["description"], self.pool.description)

    def test_update_system_pool(self):
        group_name = self.group.group_name
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "pools/%s/" % self.pool.name,
            session=s,
            data={
                "name": "newname",
                "description": "newdescription",
                "owner": {"user_name": self.user.user_name},
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.pool.name, "newname")
            self.assertEqual(self.pool.description, "newdescription")
            self.assertEqual(self.pool.owner.user_name, self.user.user_name)

        s = requests.Session()
        send_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "pools/%s/" % self.pool.name,
            session=s,
            data={
                "name": "newname",
                "description": "newdescription",
                "owner": {"group_name": group_name},
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.pool.owner, self.group)
            self.assertFalse(self.pool.owning_user)

    def test_cannot_update_system_pool_with_empty_name(self):
        """Verify that updating a system pool with an empty name returns an error."""
        self.assertTrue(self.pool.name, "Cannot run test with empty pool name in fixture")

        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "pools/%s/" % self.pool.name, session=s, data={"name": ""}
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Pool name cannot be empty", response.json()["detail"])
        with session.begin():
            session.refresh(self.pool)
            self.assertTrue(self.pool.name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1498374
    def test_cannot_change_system_pool_owner_to_deleted_user(self):
        with session.begin():
            self.user.removed = utcnow()
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "pools/%s/" % self.pool.name,
            session=s,
            data={"owner": {"user_name": self.user.user_name}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "System pool cannot be owned by deleted user %s" % self.user.user_name,
        )

    def test_add_system_to_pool(self):
        with session.begin():
            other_system = data_setup.create_system(owner=self.owner)
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "pools/%s/systems/" % self.pool.name,
            session=s,
            data={"fqdn": other_system.fqdn},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertCountEqual(self.pool.systems, [self.system, other_system])
            self.assertEqual(self.pool.activity[-1].field_name, "System")
            self.assertEqual(self.pool.activity[-1].action, "Added")
            self.assertEqual(self.pool.activity[-1].new_value, str(other_system))
            self.assertEqual(other_system.activity[-1].field_name, "Pool")
            self.assertEqual(other_system.activity[-1].action, "Added")
            self.assertEqual(other_system.activity[-1].new_value, str(self.pool))

        # adding to a pool that doesn't exist is a 404
        response = post_json(
            get_server_base() + "pools/nosuchpool/systems/",
            session=s,
            data={"fqdn": other_system.fqdn},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "System pool nosuchpool does not exist")

        # adding a system that doesn't exist is a 400
        response = post_json(
            get_server_base() + "pools/%s/systems/" % self.pool.name,
            session=s,
            data={"fqdn": "nosuchsystem"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "System 'nosuchsystem' does not exist")

    # https://bugzilla.redhat.com/show_bug.cgi?id=917745
    def test_add_system_to_pool_twice(self):
        orig_date_modified = datetime.datetime(2020, 1, 1)
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
            system.date_modified = orig_date_modified
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "pools/%s/systems/" % self.pool.name,
            session=s,
            data={"fqdn": system.fqdn},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(system.pools, [self.pool])
            self.assertGreater(system.date_modified, orig_date_modified)
            system.date_modified = orig_date_modified
        # add again, this is a no-op
        response = post_json(
            get_server_base() + "pools/%s/systems/" % self.pool.name,
            session=s,
            data={"fqdn": system.fqdn},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(system.pools, [self.pool])
            self.assertEqual(system.date_modified, orig_date_modified)

    def test_remove_system_from_pool(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
            pool = data_setup.create_system_pool(systems=[system])
            pool.access_policy.add_rule(user=self.user, permission=SystemPermission.edit_system)
            system.active_access_policy = pool.access_policy

        self.assertIn(system, pool.systems)
        self.assertTrue(system.active_access_policy.grants(self.user, SystemPermission.edit_system))

        s = requests.Session()

        # A system owner or a pool owner can remove a system from a pool
        send_login(s, user=self.owner.user_name, password="theowner")
        response = s.delete(
            get_server_base() + "pools/%s/systems?fqdn=%s" % (pool.name, system.fqdn)
        )
        response.raise_for_status()

        with session.begin():
            session.expire_all()
            self.assertNotIn(system, pool.systems)
            self.assertEqual(pool.activity[-1].field_name, "System")
            self.assertEqual(pool.activity[-1].action, "Removed")
            self.assertEqual(pool.activity[-1].old_value, str(system))
            self.assertEqual(system.activity[-2].field_name, "Pool")
            self.assertEqual(system.activity[-2].action, "Removed")
            self.assertEqual(system.activity[-2].old_value, str(pool))
            self.assertEqual(system.activity[-1].field_name, "Active Access Policy")
            self.assertEqual(system.activity[-1].action, "Changed")
            self.assertEqual(system.activity[-1].old_value, "Pool policy: %s" % str(pool))
            self.assertEqual(system.activity[-1].new_value, "Custom access policy")

        self.assertFalse(
            system.active_access_policy.grants(self.user, SystemPermission.edit_system)
        )

    def test_delete_system_pool(self):
        with session.begin():
            system = data_setup.create_system()
            random_user = data_setup.create_user(password="password")
            pool_owner = data_setup.create_user(password="password")
            pool_name = data_setup.unique_name("mypool%s")
            pool = data_setup.create_system_pool(
                name=pool_name, owning_user=pool_owner, systems=[system]
            )
            pool.access_policy.add_rule(user=self.user, permission=SystemPermission.edit_system)
            system.active_access_policy = pool.access_policy

        with session.begin():
            unicode_pool = str(pool)
            self.assertIn(pool, system.pools)
            self.assertTrue(
                system.active_access_policy.grants(self.user, SystemPermission.edit_system)
            )
        # first as a random user
        s = requests.Session()
        send_login(s, user=random_user.user_name, password="password")
        response = s.delete(get_server_base() + "pools/%s/" % pool_name)
        self.assertEqual(response.status_code, 403)

        # now as the pool owner
        s = requests.Session()
        send_login(s, user=pool_owner.user_name, password="password")
        response = s.delete(get_server_base() + "pools/%s/" % pool_name)
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            with self.assertRaises(NoResultFound):
                SystemPool.by_name(pool_name)

            self.assertNotIn(pool, system.pools)
            self.assertFalse(
                system.active_access_policy.grants(self.user, SystemPermission.edit_system)
            )

            self.assertEqual(system.activity[-1].field_name, "Pool")
            self.assertEqual(system.activity[-1].action, "Removed")
            self.assertEqual(system.activity[-1].old_value, unicode_pool)

            self.assertEqual(system.activity[-2].field_name, "Active Access Policy")
            self.assertEqual(system.activity[-2].old_value, "Pool policy: %s" % pool_name)
            self.assertEqual(system.activity[-2].new_value, "Custom access policy")

            self.assertEqual(
                1,
                Activity.query.filter(Activity.field_name == "Pool")
                .filter(Activity.action == "Deleted")
                .filter(Activity.old_value == pool_name)
                .count(),
                "Expected to find activity record for pool deletion",
            )

    def login_as_owner(self):
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        return s

    def login_as_user(self):
        s = requests.Session()
        send_login(s, user=self.user.user_name, password="password")
        return s

    def get_pools(self, **params):
        return requests.get(
            get_server_base() + "pools/", params=params, headers={"Accept": "application/json"}
        )

    def get_pool_json(self, pool, session=requests):
        response = session.get(
            get_server_base() + pool.href.lstrip("/"), headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def test_list_filters_by_name_and_owner(self):
        with session.begin():
            group_pool = data_setup.create_system_pool(owning_group=self.group)
        for q, expected in [
            ("name:%s" % self.pool.name, self.pool.name),
            ("owner.user_name:%s" % self.owner.user_name, self.pool.name),
            ("owner.group_name:%s" % self.group.group_name, group_pool.name),
        ]:
            with self.subTest(q=q):
                response = self.get_pools(q=q, page_size=10)
                response.raise_for_status()
                self.assertEqual(response.json()["count"], 1)
                self.assertEqual(
                    [entry["name"] for entry in response.json()["entries"]], [expected]
                )

    def test_list_is_sorted_and_paged(self):
        with session.begin():
            names = [data_setup.unique_name("sorted%s") for _ in range(3)]
            for name in names:
                data_setup.create_system_pool(name=name, owning_user=self.user)
        response = self.get_pools(
            q="owner.user_name:%s" % self.user.user_name,
            sort_by="name",
            order="desc",
            page_size=2,
            page=2,
        )
        response.raise_for_status()
        self.assertEqual(response.json()["count"], 3)
        self.assertEqual([entry["name"] for entry in response.json()["entries"]], [min(names)])

    def test_get_returns_all_fields(self):
        with session.begin():
            self.pool.description = None
            self.pool.systems[:] = [data_setup.create_system(private=True)]
        self.assertEqual(
            self.get_pool_json(self.pool),
            {
                "id": self.pool.id,
                "name": self.pool.name,
                "description": None,
                "owner": {
                    "user_name": self.owner.user_name,
                    "display_name": self.owner.display_name,
                    "email_address": self.owner.email_address,
                    "disabled": False,
                    "removed": None,
                },
                "access_policy": requests.get(
                    get_server_base() + "pools/%s/access-policy/" % self.pool.name
                ).json(),
                "systems": ["<restricted>"],
                "can_edit": False,
                "can_edit_policy": False,
            },
        )

    def test_get_pool_owned_by_group(self):
        with session.begin():
            pool = data_setup.create_system_pool(owning_group=self.group)
        self.assertEqual(
            self.get_pool_json(pool)["owner"],
            {
                "id": self.group.group_id,
                "group_name": self.group.group_name,
                "display_name": self.group.display_name,
                "description": self.group.description,
                "membership_type": "normal",
                "ldap": False,
            },
        )

    def test_get_shows_systems_and_permissions_of_the_user(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner, private=True)
            self.pool.systems[:] = [system]
        as_user = self.get_pool_json(self.pool, self.login_as_user())
        self.assertEqual(as_user["systems"], ["<restricted>"])
        self.assertFalse(as_user["can_edit"])
        as_owner = self.get_pool_json(self.pool, self.login_as_owner())
        self.assertEqual(as_owner["systems"], [system.fqdn])
        self.assertTrue(as_owner["can_edit"])
        self.assertTrue(as_owner["can_edit_policy"])

    def test_anonymous_cannot_change_pools(self):
        pool_url = get_server_base() + "pools/%s/" % self.pool.name
        for method, url, data in [
            ("POST", get_server_base() + "pools/", {"name": "anonymous"}),
            ("PATCH", pool_url, {"description": "anonymous"}),
            ("DELETE", pool_url, None),
            ("POST", pool_url + "systems/", {"fqdn": self.system.fqdn}),
            ("DELETE", pool_url + "systems/?fqdn=" + self.system.fqdn, None),
        ]:
            with self.subTest(method=method, url=url):
                self.assertEqual(requests.request(method, url, json=data).status_code, 401)

    def test_other_users_cannot_change_a_pool(self):
        s = self.login_as_user()
        pool_url = get_server_base() + "pools/%s/" % self.pool.name
        for method, url, data in [
            ("PATCH", pool_url, {"description": "other"}),
            ("POST", pool_url, {"description": "other"}),
            ("DELETE", pool_url, None),
            ("DELETE", pool_url + "systems/?fqdn=" + self.system.fqdn, None),
        ]:
            with self.subTest(method=method, url=url):
                self.assertEqual(s.request(method, url, json=data).status_code, 403)

    def test_create_rejects_bad_names(self):
        s = self.login_as_owner()
        for name, status in [("", 400), ("a/b", 400), (" a", 400), (self.pool.name, 409)]:
            with self.subTest(name=name):
                response = s.post(get_server_base() + "pools/", json={"name": name})
                self.assertEqual(response.status_code, status)

    def test_create_with_owner(self):
        s = self.login_as_user()
        url = get_server_base() + "pools/"
        for owner in (
            {"user_name": self.owner.user_name},
            {"group_name": self.group.group_name},
        ):
            with self.subTest(owner=owner):
                name = data_setup.unique_name("owned%s")
                response = s.post(url, json={"name": name, "description": None, "owner": owner})
                self.assertEqual(response.status_code, 201)
                self.assertLessEqual(owner.items(), response.json()["owner"].items())
        for owner in ({"user_name": "nosuchuser"}, {"group_name": "nosuchgroup"}):
            with self.subTest(owner=owner):
                response = s.post(url, json={"name": "notcreated", "owner": owner})
                self.assertEqual(response.status_code, 400)
                self.assertIn("No such", response.json()["detail"])

    def test_create_records_activity(self):
        name = data_setup.unique_name("recorded%s")
        s = self.login_as_owner()
        s.post(get_server_base() + "pools/", json={"name": name}).raise_for_status()
        with session.begin():
            (entry,) = SystemPool.by_name(name).activity
            self.assertEqual(
                (entry.user, entry.service, entry.action, entry.field_name, entry.new_value),
                (self.owner, "HTTP", "Created", "Pool", name),
            )

    def test_rename_returns_the_new_location(self):
        with session.begin():
            other_pool = data_setup.create_system_pool()
        s = self.login_as_owner()
        url = get_server_base() + "pools/%s/" % self.pool.name
        response = s.patch(url, json={"name": other_pool.name})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("Location", s.patch(url, json={"description": None}).headers)
        new_name = data_setup.unique_name("renamed%s")
        response = s.patch(url, json={"name": new_name})
        self.assertEqual(response.headers["Location"], get_server_base() + "pools/%s/" % new_name)
        self.assertIsNone(response.json()["description"])

    def test_post_updates_a_pool(self):
        response = self.login_as_owner().post(
            get_server_base() + "pools/%s/" % self.pool.name, json={"description": "posted"}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["description"], "posted")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1206011
    def test_delete_pool_with_uri_chars_in_name(self):
        with session.begin():
            pool = data_setup.create_system_pool(name="$@$#@!", owning_user=self.owner)
        url = get_server_base() + pool.href.lstrip("/")
        s = self.login_as_owner()
        self.assertEqual(s.delete(url).status_code, 204)
        response = s.delete(url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "System pool $@$#@! does not exist")

    def test_remove_system_which_is_not_in_the_pool(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
        url = get_server_base() + "pools/%s/systems/" % self.pool.name
        s = self.login_as_owner()
        self.assertEqual(s.delete(url, params={"fqdn": system.fqdn}).status_code, 400)
        self.assertEqual(s.delete(url, params={"fqdn": "nosuchsystem"}).status_code, 404)

    def test_list_returns_the_same_fields_as_get(self):
        with session.begin():
            group_pool = data_setup.create_system_pool(owning_group=self.group)
        for pool in (self.pool, group_pool):
            with self.subTest(pool=pool.name):
                response = self.get_pools(q="name:%s" % pool.name)
                response.raise_for_status()
                self.assertEqual(response.json()["entries"], [self.get_pool_json(pool)])

    def test_invalid_requests_are_rejected(self):
        s = self.login_as_owner()
        url = get_server_base() + "pools/"
        pool_url = url + "%s/" % self.pool.name
        for params in ({"sort_by": "description"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
            with self.subTest(params=params):
                self.assertEqual(self.get_pools(**params).status_code, 400)
        both_owners = {
            "user_name": self.user.user_name,
            "group_name": self.group.group_name,
        }
        for method, request_url, data in [
            ("POST", url, {"description": "no name"}),
            ("POST", url, {"name": "invalid", "color": "red"}),
            ("POST", url, {"name": "invalid", "owner": both_owners}),
            ("PATCH", pool_url, {"name": None}),
            ("PATCH", pool_url, {"owner": None}),
            ("PATCH", pool_url, {"owner": {}}),
            ("PATCH", pool_url, {"owner": both_owners}),
            ("POST", pool_url + "systems/", {"system": self.system.fqdn}),
            ("DELETE", pool_url + "systems/", None),
        ]:
            with self.subTest(method=method, url=request_url, data=data):
                response = s.request(method, request_url, json=data)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.headers["Content-Type"], "application/problem+json")
        self.assertEqual(s.post(url, data={"name": "form"}).status_code, 415)


class SystemPoolAccessPolicyHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the access policy widget.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.pool = data_setup.create_system_pool(owning_user=self.owner)
            self.user = data_setup.create_user()
            self.pool.access_policy.add_rule(
                user=self.user, permission=SystemPermission.edit_system
            )

    def test_get_access_policy(self):
        response = requests.get(get_server_base() + "pools/%s/access-policy" % self.pool.name)
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.pool.access_policy.id)
        self.assertEqual(
            [p["value"] for p in json["possible_permissions"]],
            [
                "view",
                "view_power",
                "edit_policy",
                "edit_system",
                "loan_any",
                "loan_self",
                "control_system",
                "reserve",
            ],
        )
        self.assertCountEqual(
            json["rules"],
            [
                {
                    "id": self.pool.access_policy.rules[0].id,
                    "permission": "view",
                    "everybody": True,
                    "user": None,
                    "group": None,
                },
                {
                    "id": self.pool.access_policy.rules[1].id,
                    "permission": "edit_system",
                    "everybody": False,
                    "user": self.user.user_name,
                    "group": None,
                },
            ],
        )

    def test_get_access_policy_for_nonexistent_pool(self):
        response = requests.get(get_server_base() + "pools/notexist/access-policy")
        self.assertEqual(response.status_code, 404)

    def test_save_access_policy(self):
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = put_json(
            get_server_base() + "pools/%s/access-policy/" % self.pool.name,
            session=s,
            data={
                "rules": [
                    # keep one existing rules, drop the other
                    {
                        "id": self.pool.access_policy.rules[0].id,
                        "permission": "view",
                        "everybody": True,
                        "user": None,
                        "group": None,
                    },
                    # .. and add a new rule
                    {
                        "permission": "control_system",
                        "everybody": True,
                        "user": None,
                        "group": None,
                    },
                ]
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.pool.access_policy.rules), 2)
            self.assertEqual(self.pool.access_policy.rules[0].permission, SystemPermission.view)
            self.assertEqual(
                self.pool.access_policy.rules[1].permission, SystemPermission.control_system
            )
            self.assertEqual(self.pool.access_policy.rules[1].everybody, True)

    def test_anonymous_cannot_add_delete_policy_rule(self):
        # attempt to add
        response = post_json(
            get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name, data={"rule": []}
        )
        self.assertEqual(response.status_code, 401)
        # attempt to remove
        response = requests.delete(
            get_server_base() + "systems/%s/access-policy/rules/" % self.pool.name
        )
        self.assertEqual(response.status_code, 401)

    def test_unprivileged_user_cannot_add_remove_policy_rule(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        # attempt to add
        s = requests.Session()
        send_login(s, user=user.user_name, password="password")
        response = post_json(
            get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name,
            session=s,
            data={"permission": "view", "everybody": True},
        )
        self.assertEqual(response.status_code, 403)
        # attempt to remove
        response = s.delete(
            get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name,
            params={"permission": "view", "everybody": "1"},
        )
        self.assertEqual(response.status_code, 403)

    def test_add_policy_rule(self):
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name,
            session=s,
            data={"permission": "control_system", "everybody": True, "user": None, "group": None},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(
                self.pool.access_policy.rules[-1].permission, SystemPermission.control_system
            )
            self.assertEqual(self.pool.access_policy.rules[-1].everybody, True)

    def test_delete_policy_rule(self):
        with session.begin():
            user = data_setup.create_user()
            self.pool.access_policy.add_rule(user=user, permission=SystemPermission.edit_system)
            session.flush()
            self.assertTrue(self.pool.access_policy.grants(user, SystemPermission.edit_system))
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        response = s.delete(
            get_server_base() + "pools/%s/access-policy/rules/"
            "?user=%s"
            "&permission=edit_system" % (self.pool.name, user.user_name)
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertFalse(self.pool.access_policy.grants(user, SystemPermission.edit_system))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_add_deleted_user_to_access_policy(self):
        with session.begin():
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
            bad_rule = {"user": deleted_user.user_name, "permission": "edit_system"}
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        # Two different APIs for manipulating access policy rules
        response = put_json(
            get_server_base() + "pools/%s/access-policy/" % self.pool.name,
            session=s,
            data={"rules": [bad_rule]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot add deleted user %s to access policy" % deleted_user.user_name,
        )
        response = post_json(
            get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name,
            session=s,
            data=bad_rule,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot add deleted user %s to access policy" % deleted_user.user_name,
        )

    def login_as_owner(self):
        s = requests.Session()
        send_login(s, user=self.owner.user_name, password="theowner")
        return s

    def get_rules(self):
        response = requests.get(get_server_base() + "pools/%s/access-policy/" % self.pool.name)
        response.raise_for_status()
        return [
            (rule["permission"], rule["user"], rule["group"], rule["everybody"])
            for rule in response.json()["rules"]
        ]

    def test_only_pool_editors_can_save_the_policy(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        url = get_server_base() + "pools/%s/access-policy/" % self.pool.name
        self.assertEqual(requests.put(url, json={"rules": []}).status_code, 401)
        s = requests.Session()
        send_login(s, user=user.user_name, password="password")
        self.assertEqual(s.put(url, json={"rules": []}).status_code, 403)

    def test_save_returns_the_policy(self):
        url = get_server_base() + "pools/%s/access-policy/" % self.pool.name
        rule = {"permission": "reserve", "user": None, "group": None, "everybody": True}
        s = self.login_as_owner()
        for method in ("PUT", "POST"):
            with self.subTest(method=method):
                response = s.request(method, url, json={"rules": [rule]})
                response.raise_for_status()
                self.assertEqual(response.json(), requests.get(url).json())
                self.assertEqual(self.get_rules(), [("reserve", None, None, True)])

    def test_save_rejects_unknown_users_and_groups(self):
        url = get_server_base() + "pools/%s/access-policy/" % self.pool.name
        s = self.login_as_owner()
        before = self.get_rules()
        for user, group in [("nosuchuser", None), (None, "nosuchgroup")]:
            with self.subTest(user=user, group=group):
                rule = {"permission": "view", "user": user, "group": group, "everybody": False}
                response = s.put(url, json={"rules": [rule]})
                self.assertEqual(response.status_code, 400)
                self.assertIn("No such", response.json()["detail"])
        self.assertEqual(self.get_rules(), before)

    def test_user_can_remove_their_own_edit_policy_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.pool.access_policy.add_rule(SystemPermission.edit_policy, user=user)
        s = requests.Session()
        send_login(s, user=user.user_name, password="password")
        pool_url = get_server_base() + "pools/%s/" % self.pool.name
        accept_json = {"Accept": "application/json"}
        self.assertTrue(s.get(pool_url, headers=accept_json).json()["can_edit_policy"])
        s.put(pool_url + "access-policy/", json={"rules": []}).raise_for_status()
        self.assertFalse(s.get(pool_url, headers=accept_json).json()["can_edit_policy"])

    def test_add_rule_rejects_unknown_names(self):
        url = get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name
        s = self.login_as_owner()
        rule = {"permission": "view", "user": None, "group": None, "everybody": False}
        for change in ({"user": "nosuchuser"}, {"group": "nosuchgroup"}):
            with self.subTest(change=change):
                response = s.post(url, json={**rule, **change})
                self.assertEqual(response.status_code, 400)
                self.assertIn("does not exist", response.json()["detail"])
        response = s.post(url, json={**rule, "permission": "fly", "everybody": True})
        self.assertEqual(response.status_code, 400)

    def test_delete_rules_by_group_and_everybody(self):
        with session.begin():
            group = data_setup.create_group()
            policy = self.pool.access_policy
            policy.add_rule(SystemPermission.reserve, group=group)
            policy.add_rule(SystemPermission.loan_self, group=group)
            policy.add_rule(SystemPermission.control_system, group=group)
        url = get_server_base() + "pools/%s/access-policy/rules/" % self.pool.name
        s = self.login_as_owner()
        params = {"permission": ["reserve", "loan_self"], "group": group.group_name}
        self.assertEqual(s.delete(url, params=params).status_code, 204)
        params = {"permission": "view", "everybody": "1"}
        self.assertEqual(s.delete(url, params=params).status_code, 204)
        self.assertCountEqual(
            self.get_rules(),
            [
                ("edit_system", self.user.user_name, None, False),
                ("control_system", None, group.group_name, False),
            ],
        )
        with session.begin():
            session.expire_all()
            self.assertCountEqual(
                [entry.old_value for entry in self.pool.activity if entry.action == "Removed"],
                [
                    "Group:%s:reserve" % group.group_name,
                    "Group:%s:loan_self" % group.group_name,
                    "Everybody::view",
                ],
            )

    def test_invalid_rules_are_rejected(self):
        url = get_server_base() + "pools/%s/access-policy/" % self.pool.name
        s = self.login_as_owner()
        before = self.get_rules()
        for rule in (
            {"everybody": True},
            {"permission": "fly", "everybody": True},
            {"permission": "view"},
            {"permission": "view", "user": "someone", "group": "somegroup"},
            {"permission": "view", "user": "someone", "everybody": True},
        ):
            with self.subTest(rule=rule):
                self.assertEqual(s.put(url, json={"rules": [rule]}).status_code, 400)
                self.assertEqual(s.post(url + "rules/", json=rule).status_code, 400)
        for params in (
            {},
            {"everybody": "1"},
            {"permission": "view"},
            {"permission": "fly", "everybody": "1"},
        ):
            with self.subTest(params=params):
                self.assertEqual(s.delete(url + "rules/", params=params).status_code, 400)
        self.assertEqual(self.get_rules(), before)
