# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session


class TypeaheadHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for search suggestions.
    """

    def get_suggestions(self, path, **params):
        response = requests.get(get_server_base() + path + "/+typeahead", params=params)
        response.raise_for_status()
        return response.json()["data"]

    def check_suggestions(self, path, name, expected):
        self.assertEqual(self.get_suggestions(path, q=name), [expected])
        everything = self.get_suggestions(path)
        self.assertIn(expected, everything)
        self.assertGreater(len(everything), 1)

    def test_systems(self):
        with session.begin():
            system = data_setup.create_system(
                fqdn=data_setup.unique_name("sys%s.typeahead.invalid")
            )
            data_setup.create_system()
        self.check_suggestions(
            "systems", system.fqdn, {"fqdn": system.fqdn, "tokens": [system.fqdn]}
        )

    def test_groups(self):
        with session.begin():
            group = data_setup.create_group(group_name=data_setup.unique_name("typeahead%sgroup"))
            data_setup.create_group()
        self.check_suggestions(
            "groups",
            group.group_name,
            {
                "group_name": group.group_name,
                "display_name": group.display_name,
                "tokens": [group.group_name],
            },
        )

    def test_users(self):
        with session.begin():
            user = data_setup.create_user(user_name=data_setup.unique_name("typeahead%suser"))
            data_setup.create_user()
        self.check_suggestions(
            "users",
            user.user_name,
            {
                "user_name": user.user_name,
                "display_name": user.display_name,
                "tokens": [user.user_name],
            },
        )

    def test_permissions(self):
        self.check_suggestions(
            "permissions", "proxy_auth", {"permission_name": "proxy_auth", "tokens": ["proxy_auth"]}
        )

    def test_pools(self):
        with session.begin():
            pool = data_setup.create_system_pool(name=data_setup.unique_name("type-ahead pool%s"))
            data_setup.create_system_pool()
        self.check_suggestions(
            "pools",
            pool.name,
            {"name": pool.name, "tokens": ["type", "ahead", pool.name.split()[1]]},
        )
