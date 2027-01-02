# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json, put_json
from bkr.server.database import session
from bkr.server.model import SystemPermission


class SystemAccessPolicyHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the access policy widget.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.system = data_setup.create_system(owner=self.owner, shared=False)
            self.policy = self.system.custom_access_policy
            self.policy.add_rule(everybody=True, permission=SystemPermission.reserve)
            self.privileged_group = data_setup.create_group()
            self.policy.add_rule(
                group=self.privileged_group, permission=SystemPermission.edit_system
            )

    def test_get_custom_access_policy(self):
        response = requests.get(get_server_base() + "systems/%s/access-policy" % self.system.fqdn)
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.policy.id)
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
                    "id": self.policy.rules[0].id,
                    "permission": "view",
                    "everybody": True,
                    "user": None,
                    "group": None,
                },
                {
                    "id": self.policy.rules[1].id,
                    "permission": "reserve",
                    "everybody": True,
                    "user": None,
                    "group": None,
                },
                {
                    "id": self.policy.rules[2].id,
                    "permission": "edit_system",
                    "everybody": False,
                    "user": None,
                    "group": self.privileged_group.group_name,
                },
            ],
        )

    def test_get_access_policy_for_nonexistent_system(self):
        response = requests.get(get_server_base() + "systems/notexist/access-policy")
        self.assertEqual(response.status_code, 404)

    def test_mine_filter_needs_authentication(self):
        response = requests.get(
            get_server_base() + "systems/%s/access-policy?mine=1" % self.system.fqdn
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["detail"], "The 'mine' access policy filter requires authentication"
        )

    def test_anonymous_cannot_save_policy(self):
        response = put_json(
            get_server_base() + "systems/%s/access-policy" % self.system.fqdn, data={"rules": []}
        )
        self.assertEqual(response.status_code, 401)

    def test_unprivileged_user_cannot_save_policy(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = put_json(
            get_server_base() + "systems/%s/access-policy" % self.system.fqdn,
            session=s,
            data={"rules": []},
        )
        self.assertEqual(response.status_code, 403)

    def test_save_policy(self):
        with session.begin():
            other_user = data_setup.create_user()
            other_group = data_setup.create_group()
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = put_json(
            get_server_base() + "systems/%s/access-policy" % self.system.fqdn,
            session=s,
            data={
                "rules": [
                    # keep two existing rules, drop the other
                    {
                        "id": self.policy.rules[0].id,
                        "permission": "view",
                        "everybody": True,
                        "user": None,
                        "group": None,
                    },
                    {
                        "id": self.policy.rules[2].id,
                        "permission": "edit_system",
                        "user": None,
                        "group": self.privileged_group.group_name,
                    },
                    # .. and two new rules
                    {
                        "permission": "control_system",
                        "everybody": False,
                        "user": None,
                        "group": other_group.group_name,
                    },
                    {
                        "permission": "reserve",
                        "everybody": False,
                        "user": other_user.user_name,
                        "group": None,
                    },
                ]
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.policy.rules), 4)
            self.assertEqual(self.policy.rules[0].permission, SystemPermission.view)
            self.assertEqual(self.policy.rules[0].everybody, True)
            self.assertEqual(self.policy.rules[1].permission, SystemPermission.edit_system)
            self.assertEqual(self.policy.rules[1].group, self.privileged_group)
            self.assertEqual(self.policy.rules[2].permission, SystemPermission.control_system)
            self.assertEqual(self.policy.rules[2].group, other_group)
            self.assertEqual(self.policy.rules[3].permission, SystemPermission.reserve)
            self.assertEqual(self.policy.rules[3].user, other_user)
            self.assertEqual(self.system.activity[0].action, "Added")
            self.assertEqual(self.system.activity[0].field_name, "Access Policy Rule")
            self.assertEqual(
                self.system.activity[0].new_value, "User:%s:reserve" % other_user.user_name
            )
            self.assertEqual(self.system.activity[1].action, "Added")
            self.assertEqual(self.system.activity[1].field_name, "Access Policy Rule")
            self.assertEqual(
                self.system.activity[1].new_value,
                "Group:%s:control_system" % other_group.group_name,
            )
            self.assertEqual(self.system.activity[2].action, "Removed")
            self.assertEqual(self.system.activity[2].field_name, "Access Policy Rule")
            self.assertEqual(self.system.activity[2].old_value, "Everybody::reserve")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_add_deleted_user_to_access_policy(self):
        with session.begin():
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
            bad_rule = {
                "user": deleted_user.user_name,
                "group": None,
                "everybody": False,
                "permission": "edit_system",
            }
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        # Two different APIs for manipulating access policy rules
        response = put_json(
            get_server_base() + "systems/%s/access-policy" % self.system.fqdn,
            session=s,
            data={"rules": [bad_rule]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot add deleted user %s to access policy" % deleted_user.user_name,
        )
        response = post_json(
            get_server_base() + "systems/%s/access-policy/rules/" % self.system.fqdn,
            session=s,
            data=bad_rule,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot add deleted user %s to access policy" % deleted_user.user_name,
        )

    def test_get_active_access_policy(self):
        response = requests.get(
            get_server_base() + "systems/%s/active-access-policy/" % self.system.fqdn
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.policy.id)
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
                    "id": self.policy.rules[0].id,
                    "permission": "view",
                    "everybody": True,
                    "user": None,
                    "group": None,
                },
                {
                    "id": self.policy.rules[1].id,
                    "permission": "reserve",
                    "everybody": True,
                    "user": None,
                    "group": None,
                },
                {
                    "id": self.policy.rules[2].id,
                    "permission": "edit_system",
                    "everybody": False,
                    "user": None,
                    "group": self.privileged_group.group_name,
                },
            ],
        )

    def login_as_owner(self):
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        return s

    def get_url(self, path="access-policy"):
        return get_server_base() + "systems/%s/%s" % (self.system.fqdn, path)

    def get_rules(self, http=requests, path="access-policy", **params):
        response = http.get(self.get_url(path), params=params)
        response.raise_for_status()
        return [
            (rule["permission"], rule["user"], rule["group"], rule["everybody"])
            for rule in response.json()["rules"]
        ]

    def get_activity(self):
        with session.begin():
            session.expire_all()
            return [
                (entry.service, entry.action, entry.field_name, entry.old_value, entry.new_value)
                for entry in self.system.activity
            ]

    def test_filters_rules(self):
        with session.begin():
            other = data_setup.create_user()
            self.policy.add_rule(SystemPermission.loan_any, user=self.owner)
            self.policy.add_rule(SystemPermission.loan_self, user=other)
        mine = ("loan_any", self.owner.user_name, None, False)
        others = ("loan_self", other.user_name, None, False)
        group_name = self.privileged_group.group_name
        by_group = ("edit_system", None, group_name, False)
        s = self.login_as_owner()
        for path in ("access-policy", "active-access-policy/"):
            with self.subTest(path=path):
                self.assertEqual([mine], self.get_rules(s, path, mine="True"))
                self.assertEqual([others], self.get_rules(path=path, user=other.user_name))
                self.assertCountEqual(
                    [mine, others],
                    self.get_rules(path=path, user=[self.owner.user_name, other.user_name]),
                )
                self.assertEqual([by_group], self.get_rules(path=path, group=group_name))
                self.assertEqual([], self.get_rules(path=path, user="nosuchuser"))
                params = {"user": "someone", "group": group_name}
                response = requests.get(self.get_url(path), params=params)
                self.assertEqual(400, response.status_code)
                response = requests.get(self.get_url(path), params={"mine": "1"})
                self.assertEqual(401, response.status_code)

    def test_system_without_a_custom_policy(self):
        with session.begin():
            pool = data_setup.create_system_pool(systems=[self.system])
            self.system.custom_access_policy = None
            self.system.active_access_policy = pool.access_policy
        response = requests.get(self.get_url())
        self.assertEqual(200, response.status_code)
        self.assertIsNone(response.json()["id"])
        self.assertEqual([], response.json()["rules"])
        self.assertEqual(8, len(response.json()["possible_permissions"]))
        active = requests.get(self.get_url("active-access-policy/")).json()
        self.assertEqual(pool.access_policy.id, active["id"])
        rule = {"permission": "view", "user": None, "group": None, "everybody": True}
        response = self.login_as_owner().post(self.get_url("access-policy/rules/"), json=rule)
        self.assertEqual(204, response.status_code)
        self.assertEqual([("view", None, None, True)], self.get_rules())

    def test_saves_an_empty_policy_for_a_system_without_one(self):
        with session.begin():
            self.system.custom_access_policy = None
        s = self.login_as_owner()
        response = s.put(self.get_url(), json={"rules": []})
        self.assertEqual(200, response.status_code)
        self.assertIsNotNone(response.json()["id"])
        self.assertEqual([], response.json()["rules"])
        self.assertEqual(response.json(), s.get(self.get_url()).json())

    def test_save_returns_the_policy(self):
        s = self.login_as_owner()
        for method, permission in (("PUT", "reserve"), ("POST", "loan_self")):
            with self.subTest(method=method):
                rule = {"permission": permission, "user": None, "group": None, "everybody": True}
                response = s.request(method, self.get_url(), json={"rules": [rule]})
                self.assertEqual(200, response.status_code)
                self.assertEqual(response.json(), s.get(self.get_url()).json())
                self.assertEqual([(permission, None, None, True)], self.get_rules(s))

    def test_rejects_unknown_names(self):
        s = self.login_as_owner()
        before = self.get_rules()
        for change in ({"user": "nosuchuser"}, {"group": "nosuchgroup"}):
            with self.subTest(change=change):
                rule = {"permission": "view", "user": None, "group": None, "everybody": False}
                rule.update(change)
                response = s.put(self.get_url(), json={"rules": [rule]})
                self.assertEqual(400, response.status_code)
                self.assertIn("No such", response.json()["detail"])
                response = s.post(self.get_url("access-policy/rules/"), json=rule)
                self.assertEqual(400, response.status_code)
                self.assertIn("does not exist", response.json()["detail"])
        self.assertEqual(before, self.get_rules())

    def test_adds_a_rule(self):
        rule = {"permission": "loan_any", "user": self.owner.user_name}
        rule.update(group=None, everybody=False)
        response = self.login_as_owner().post(self.get_url("access-policy/rules/"), json=rule)
        self.assertEqual(204, response.status_code)
        self.assertIn(("loan_any", self.owner.user_name, None, False), self.get_rules())
        value = "User:%s:loan_any" % self.owner.user_name
        self.assertEqual(
            ("HTTP", "Added", "Access Policy Rule", None, value), self.get_activity()[0]
        )

    def test_deletes_rules(self):
        with session.begin():
            self.policy.add_rule(SystemPermission.loan_any, user=self.owner)
            self.policy.add_rule(SystemPermission.loan_self, user=self.owner)
        url = self.get_url("access-policy/rules/")
        s = self.login_as_owner()
        group_name = self.privileged_group.group_name
        for params in (
            {"permission": "loan_any", "user": self.owner.user_name},
            {"permission": ["edit_system", "view"], "group": group_name},
            {"permission": ["reserve", "loan_self"], "everybody": "1"},
        ):
            self.assertEqual(204, s.delete(url, params=params).status_code, params)
        self.assertCountEqual(
            [("view", None, None, True), ("loan_self", self.owner.user_name, None, False)],
            self.get_rules(),
        )
        self.assertEqual(
            [
                ("HTTP", "Removed", "Access Policy Rule", "Everybody::reserve", None),
                (
                    "HTTP",
                    "Removed",
                    "Access Policy Rule",
                    "Group:%s:edit_system" % group_name,
                    None,
                ),
                (
                    "HTTP",
                    "Removed",
                    "Access Policy Rule",
                    "User:%s:loan_any" % self.owner.user_name,
                    None,
                ),
            ],
            self.get_activity()[:3],
        )

    def test_only_policy_editors_can_change_rules(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        other = requests.Session()
        requests_login(other, user=user.user_name, password="password")
        url = self.get_url("access-policy/rules/")
        rule = {"permission": "view", "user": None, "group": None, "everybody": True}
        params = {"permission": "view", "everybody": "1"}
        before = self.get_rules()
        for http, status in ((requests, 401), (other, 403)):
            self.assertEqual(status, http.post(url, json=rule).status_code)
            self.assertEqual(status, http.delete(url, params=params).status_code)
        self.assertEqual(before, self.get_rules())

    def test_unknown_system(self):
        url = get_server_base() + "systems/notexist.invalid/"
        s = self.login_as_owner()
        rule = {"permission": "view", "user": None, "group": None, "everybody": True}
        params = {"permission": "view", "everybody": "1"}
        for response in (
            s.get(url + "active-access-policy/"),
            s.put(url + "access-policy", json={"rules": []}),
            s.post(url + "access-policy/rules/", json=rule),
            s.delete(url + "access-policy/rules/", params=params),
        ):
            self.assertEqual(404, response.status_code, response.request.method)

    def test_rejects_invalid_rules(self):
        s = self.login_as_owner()
        before = self.get_rules()
        for rule in (
            {"everybody": True},
            {"permission": "fly", "everybody": True},
            {"permission": "view"},
            {"permission": "view", "user": "someone", "group": "somegroup"},
            {"permission": "view", "everybody": True, "color": "red"},
        ):
            with self.subTest(rule=rule):
                response = s.put(self.get_url(), json={"rules": [rule]})
                self.assertEqual(400, response.status_code)
                response = s.post(self.get_url("access-policy/rules/"), json=rule)
                self.assertEqual(400, response.status_code)
        for params in (
            {},
            {"everybody": "1"},
            {"permission": "view"},
            {"permission": "fly", "everybody": "1"},
        ):
            with self.subTest(params=params):
                response = s.delete(self.get_url("access-policy/rules/"), params=params)
                self.assertEqual(400, response.status_code)
        for path in ("access-policy", "access-policy/rules/"):
            method = "PUT" if path == "access-policy" else "POST"
            response = s.request(method, self.get_url(path), data={"rules": "x"})
            self.assertEqual(415, response.status_code, path)
        self.assertEqual(before, self.get_rules())
