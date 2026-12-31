# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, patch_json, post_json
from bkr.server.key_types.repository import KeyRepository
from bkr.server.model import Key, Key_Value_String, session


class KeyTypesHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.key_name = data_setup.unique_name("KEY%s")
        with session.begin():
            session.add(Key(self.key_name))
            self.user = data_setup.create_user(password="notadmin")
        self.s = requests.Session()

    def test_lists_key_types(self):
        response = self.s.get(
            get_server_base() + "key-types", headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        names = [entry["key_name"] for entry in response.json()["entries"]]
        self.assertIn(self.key_name, names)

    def test_filters_key_types_by_query(self):
        response = self.s.get(
            get_server_base() + "key-types",
            params={"q": "key_name:%s" % self.key_name},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        names = [entry["key_name"] for entry in response.json()["entries"]]
        self.assertEqual([self.key_name], names)

    def test_sorted_pages_have_every_key_type_once(self):
        prefix = data_setup.unique_name("PAGING%s_")
        names = ["%s%02d" % (prefix, number) for number in range(40)]
        with session.begin():
            session.add_all([Key(name) for name in names])
        found = []
        for page in range(1, 9):
            response = self.s.get(
                get_server_base() + "key-types",
                params={
                    "q": "key_name:%s*" % prefix,
                    "sort_by": "numeric",
                    "page_size": 5,
                    "page": page,
                },
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            found += [entry["key_name"] for entry in response.json()["entries"]]
        self.assertEqual(names, found)

    def test_gets_one_key_type(self):
        response = self.s.get(get_server_base() + "key-types/" + self.key_name)
        response.raise_for_status()
        self.assertEqual({"key_name": self.key_name, "numeric": False}, response.json())

    def test_unknown_key_type_is_not_found(self):
        response = self.s.get(get_server_base() + "key-types/NOSUCHKEY")
        self.assertEqual(404, response.status_code)

    def test_creates_key_type(self):
        login(self.s)
        new_name = data_setup.unique_name("NEW%s")
        response = post_json(
            get_server_base() + "key-types", session=self.s, data={"key_name": new_name}
        )
        self.assertEqual(201, response.status_code)
        self.assertEqual({"key_name": new_name, "numeric": False}, response.json())
        self.assertEqual(get_server_base() + "key-types/" + new_name, response.headers["Location"])
        with session.begin():
            self.assertFalse(data_setup.get_key_type(new_name).numeric)

    def test_creates_numeric_key_type(self):
        login(self.s)
        new_name = data_setup.unique_name("NUM%s")
        response = post_json(
            get_server_base() + "key-types",
            session=self.s,
            data={"key_name": new_name, "numeric": True},
        )
        self.assertEqual(201, response.status_code)
        self.assertTrue(response.json()["numeric"])
        with session.begin():
            self.assertTrue(data_setup.get_key_type(new_name).numeric)

    def test_cannot_create_duplicate_key_type(self):
        login(self.s)
        response = post_json(
            get_server_base() + "key-types", session=self.s, data={"key_name": self.key_name}
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Key type %s already exists" % self.key_name, response.json()["detail"])

    def test_cannot_create_key_type_with_unsafe_name(self):
        login(self.s)
        response = post_json(
            get_server_base() + "key-types", session=self.s, data={"key_name": "bad name"}
        )
        self.assertEqual(400, response.status_code)

    def test_anonymous_cannot_create_key_type(self):
        response = post_json(
            get_server_base() + "key-types", session=self.s, data={"key_name": "ANON"}
        )
        self.assertEqual(401, response.status_code)

    def test_anonymous_cannot_update_key_type(self):
        response = patch_json(
            get_server_base() + "key-types/" + self.key_name, session=self.s, data={"numeric": True}
        )
        self.assertEqual(401, response.status_code)

    def test_anonymous_cannot_delete_key_type(self):
        response = self.s.delete(get_server_base() + "key-types/" + self.key_name)
        self.assertEqual(401, response.status_code)

    def test_non_admin_cannot_create_key_type(self):
        login(self.s, user=self.user.user_name, password="notadmin")
        response = post_json(
            get_server_base() + "key-types", session=self.s, data={"key_name": "NOTADMIN"}
        )
        self.assertEqual(403, response.status_code)

    def test_renames_key_type(self):
        login(self.s)
        new_name = data_setup.unique_name("RENAMED%s")
        response = patch_json(
            get_server_base() + "key-types/" + self.key_name,
            session=self.s,
            data={"key_name": new_name},
        )
        response.raise_for_status()
        self.assertEqual(new_name, response.json()["key_name"])
        with session.begin():
            self.assertEqual(new_name, data_setup.get_key_type(new_name).key_name)

    def test_sets_numeric(self):
        login(self.s)
        response = patch_json(
            get_server_base() + "key-types/" + self.key_name, session=self.s, data={"numeric": True}
        )
        response.raise_for_status()
        self.assertTrue(response.json()["numeric"])
        with session.begin():
            self.assertTrue(data_setup.get_key_type(self.key_name).numeric)

    def test_cannot_rename_onto_existing_key_type(self):
        with session.begin():
            other = data_setup.unique_name("OTHER%s")
            session.add(Key(other))
        login(self.s)
        response = patch_json(
            get_server_base() + "key-types/" + self.key_name,
            session=self.s,
            data={"key_name": other},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Key type %s already exists" % other, response.json()["detail"])

    def test_non_admin_cannot_update_key_type(self):
        login(self.s, user=self.user.user_name, password="notadmin")
        response = patch_json(
            get_server_base() + "key-types/" + self.key_name, session=self.s, data={"numeric": True}
        )
        self.assertEqual(403, response.status_code)

    def test_deletes_key_type(self):
        login(self.s)
        response = self.s.delete(get_server_base() + "key-types/" + self.key_name)
        self.assertEqual(204, response.status_code)
        with session.begin():
            self.assertIsNone(KeyRepository(session).get_by_name(self.key_name))

    def test_deleting_key_type_also_deletes_its_values(self):
        with session.begin():
            system = data_setup.create_system()
            key = data_setup.get_key_type(self.key_name)
            system.key_values_string.append(Key_Value_String(key, "somevalue"))
            system_id = system.id
        login(self.s)
        response = self.s.delete(get_server_base() + "key-types/" + self.key_name)
        self.assertEqual(204, response.status_code)
        with session.begin():
            self.assertEqual(0, Key_Value_String.query.filter_by(system_id=system_id).count())

    def test_rejects_invalid_values(self):
        login(self.s)
        url = get_server_base() + "key-types"
        for data in [
            {"numeric": True},
            {"key_name": ""},
            {"key_name": "x" * 51},
            {"key_name": "INVALID", "numeric": "yes"},
            {"key_name": "INVALID", "color": "red"},
        ]:
            response = post_json(url, session=self.s, data=data)
            self.assertEqual(400, response.status_code, data)
        response = patch_json(url + "/" + self.key_name, session=self.s, data={"key_name": None})
        self.assertEqual(400, response.status_code)
        self.assertEqual(400, self.s.get(url, params={"sort_by": "color"}).status_code)

    def test_non_admin_cannot_delete_key_type(self):
        login(self.s, user=self.user.user_name, password="notadmin")
        response = self.s.delete(get_server_base() + "key-types/" + self.key_name)
        self.assertEqual(403, response.status_code)
