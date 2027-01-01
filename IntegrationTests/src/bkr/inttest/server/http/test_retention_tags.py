# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, patch_json, post_json
from bkr.server.model import RetentionTag, session
from bkr.server.retention_tags import service as retention_tag_service
from bkr.server.retention_tags.repository import RetentionTagRepository


class RetentionTagsHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.tag = data_setup.unique_name("tag%s")
        with session.begin():
            session.add(RetentionTag(tag=self.tag, expire_in_days=7))
            self.user = data_setup.create_user(password="notadmin")
            self.original_default = data_setup.get_default_retention_tag().tag
        self.addCleanup(self.restore_default)
        self.url = get_server_base() + "retention-tags"
        self.s = requests.Session()

    def restore_default(self):
        with session.begin():
            session.expire_all()
            retention_tag_service.set_default(
                session, data_setup.get_retention_tag(self.original_default)
            )

    def login_as_user(self):
        login(self.s, user=self.user.user_name, password="notadmin")

    def get_from_db(self, tag):
        session.expire_all()
        return data_setup.get_retention_tag(tag)

    def test_lists_retention_tags(self):
        response = self.s.get(self.url, params={"page_size": 500})
        response.raise_for_status()
        tags = [entry["tag"] for entry in response.json()["entries"]]
        self.assertIn(self.tag, tags)
        self.assertIn("scratch", tags)

    def test_filters_retention_tags_by_query(self):
        response = self.s.get(self.url, params={"q": "tag:%s" % self.tag})
        response.raise_for_status()
        self.assertEqual([self.tag], [entry["tag"] for entry in response.json()["entries"]])

    def test_filters_default_retention_tag(self):
        response = self.s.get(self.url, params={"q": "default:true"})
        response.raise_for_status()
        self.assertEqual(
            [self.original_default], [entry["tag"] for entry in response.json()["entries"]]
        )

    def test_sorts_retention_tags(self):
        response = self.s.get(
            self.url, params={"sort_by": "tag", "order": "desc", "page": 1, "page_size": 500}
        )
        response.raise_for_status()
        tags = [entry["tag"] for entry in response.json()["entries"]]
        self.assertEqual(sorted(tags, key=str.lower, reverse=True), tags)

    def test_rejects_invalid_list_parameters(self):
        for params in [
            {"sort_by": "color"},
            {"order": "up"},
            {"page": "first"},
            {"page": 0},
            {"page_size": 0},
            {"sortby": "tag"},
        ]:
            response = self.s.get(self.url, params=params)
            self.assertEqual(400, response.status_code, params)
            self.assertIn(next(iter(params)), response.text)

    def test_gets_one_retention_tag(self):
        response = self.s.get(self.url + "/" + self.tag)
        response.raise_for_status()
        self.assertEqual(
            {"tag": self.tag, "default": False, "expire_in_days": 7, "needs_product": False},
            response.json(),
        )

    def test_unknown_retention_tag_is_not_found(self):
        self.assertEqual(404, self.s.get(self.url + "/nosuchtag").status_code)

    def test_creates_retention_tag(self):
        login(self.s)
        tag = data_setup.unique_name("new%s")
        response = post_json(self.url, session=self.s, data={"tag": tag})
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(
            {"tag": tag, "default": False, "expire_in_days": 0, "needs_product": False},
            response.json(),
        )
        self.assertEqual(self.url + "/" + tag, response.headers["Location"])
        with session.begin():
            self.assertNotEqual(self.get_from_db(tag), data_setup.get_default_retention_tag())

    def test_creates_default_retention_tag(self):
        login(self.s)
        tag = data_setup.unique_name("new%s")
        response = post_json(
            self.url,
            session=self.s,
            data={"tag": tag, "default": True, "expire_in_days": 90},
        )
        self.assertEqual(201, response.status_code, response.text)
        with session.begin():
            created = self.get_from_db(tag)
            self.assertEqual(90, created.expire_in_days)
            self.assertEqual(created, data_setup.get_default_retention_tag())

    def test_cannot_create_duplicate_retention_tag(self):
        login(self.s)
        response = post_json(self.url, session=self.s, data={"tag": self.tag})
        self.assertEqual(409, response.status_code)
        self.assertEqual("Retention tag %s already exists" % self.tag, response.json()["detail"])

    def test_cannot_create_retention_tag_with_invalid_values(self):
        login(self.s)
        for data in [
            {"default": False},
            {"tag": ""},
            {"tag": "bad name"},
            {"tag": "x" * 21},
            {"tag": "invalid", "expire_in_days": -1},
            {"tag": "invalid", "expire_in_days": 2**31},
            {"tag": "invalid", "expire_in_days": "7"},
            {"tag": "invalid", "expire_in_days": True},
            {"tag": "invalid", "default": 1},
            {"tag": "invalid", "needs_product": "yes"},
        ]:
            response = post_json(self.url, session=self.s, data=data)
            self.assertEqual(400, response.status_code, data)
        with session.begin():
            self.assertIsNone(RetentionTagRepository(session).get_by_tag("invalid"))

    def test_updates_retention_tag(self):
        login(self.s)
        new_tag = data_setup.unique_name("renamed%s")
        response = patch_json(
            self.url + "/" + self.tag,
            session=self.s,
            data={"tag": new_tag, "expire_in_days": 14, "needs_product": True},
        )
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(
            {"tag": new_tag, "default": False, "expire_in_days": 14, "needs_product": True},
            response.json(),
        )
        with session.begin():
            updated = self.get_from_db(new_tag)
            self.assertEqual(14, updated.expire_in_days)
            self.assertTrue(updated.needs_product)

    def test_error_names_every_invalid_field(self):
        login(self.s)
        response = post_json(self.url, session=self.s, data={"expire_in_days": "7", "color": 1})
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {
                "title": "Bad Request",
                "status": 400,
                "detail": "Invalid request",
                "errors": [
                    {"field": "tag", "message": "Field required"},
                    {"field": "expire_in_days", "message": "Input should be a valid integer"},
                    {"field": "color", "message": "Extra inputs are not permitted"},
                ],
            },
            response.json(),
        )

    def test_cannot_update_retention_tag_with_invalid_values(self):
        login(self.s)
        for data in [{"tag": None}, {"expire_in_days": "7"}, {"color": "red"}]:
            response = patch_json(self.url + "/" + self.tag, session=self.s, data=data)
            self.assertEqual(400, response.status_code, data)
            self.assertIn(next(iter(data)), response.text)

    def test_can_change_case_of_retention_tag(self):
        login(self.s)
        response = patch_json(
            self.url + "/" + self.tag, session=self.s, data={"tag": self.tag.upper()}
        )
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(self.tag.upper(), response.json()["tag"])

    def test_cannot_rename_onto_existing_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + "/" + self.tag, session=self.s, data={"tag": "scratch"})
        self.assertEqual(409, response.status_code)
        self.assertEqual("Retention tag scratch already exists", response.json()["detail"])

    def test_changes_default_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + "/" + self.tag, session=self.s, data={"default": True})
        self.assertEqual(200, response.status_code, response.text)
        self.assertTrue(response.json()["default"])
        with session.begin():
            self.assertEqual(self.tag, data_setup.get_default_retention_tag().tag)

    def test_default_retention_tag_cannot_require_a_product(self):
        login(self.s)
        new = {"tag": "invalid", "default": True, "needs_product": True}
        response = post_json(self.url, session=self.s, data=new)
        self.assertEqual(400, response.status_code)
        for tag, changes in (
            (self.tag, {"default": True, "needs_product": True}),
            (self.original_default, {"needs_product": True}),
        ):
            response = patch_json(self.url + "/" + tag, session=self.s, data=changes)
            self.assertEqual(400, response.status_code, changes)
        with session.begin():
            self.assertIsNone(RetentionTagRepository(session).get_by_tag("invalid"))
            self.assertFalse(self.get_from_db(self.tag).needs_product)
            default = data_setup.get_default_retention_tag()
            self.assertEqual((self.original_default, False), (default.tag, default.needs_product))

    def test_cannot_unset_default_retention_tag(self):
        login(self.s)
        response = patch_json(
            self.url + "/" + self.original_default, session=self.s, data={"default": False}
        )
        self.assertEqual(400, response.status_code)
        with session.begin():
            self.assertEqual(self.original_default, data_setup.get_default_retention_tag().tag)

    def test_deletes_retention_tag(self):
        login(self.s)
        response = self.s.delete(self.url + "/" + self.tag)
        self.assertEqual(204, response.status_code)
        with session.begin():
            self.assertIsNone(RetentionTagRepository(session).get_by_tag(self.tag))

    def test_cannot_delete_default_retention_tag(self):
        login(self.s)
        response = self.s.delete(self.url + "/" + self.original_default)
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            "Retention tag %s is the default" % self.original_default, response.json()["detail"]
        )

    def test_cannot_delete_used_retention_tag(self):
        with session.begin():
            data_setup.create_job(retention_tag=self.tag)
        login(self.s)
        response = self.s.delete(self.url + "/" + self.tag)
        self.assertEqual(400, response.status_code)
        self.assertEqual("Retention tag %s is used by jobs" % self.tag, response.json()["detail"])

    def assert_cannot_write(self, status_code):
        url = self.url + "/" + self.tag
        self.assertEqual(
            status_code, post_json(self.url, session=self.s, data={"tag": "denied"}).status_code
        )
        self.assertEqual(
            status_code, patch_json(url, session=self.s, data={"expire_in_days": 1}).status_code
        )
        self.assertEqual(status_code, self.s.delete(url).status_code)
        with session.begin():
            self.assertEqual(7, self.get_from_db(self.tag).expire_in_days)

    def test_anonymous_cannot_write(self):
        self.assert_cannot_write(401)

    def test_non_admin_cannot_write(self):
        self.login_as_user()
        self.assert_cannot_write(403)
