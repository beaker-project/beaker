# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, get_server_base
from bkr.server.model import DistroTag, session
from bkr.server.tests.data_setup import unique_name


class DistroTagsHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.tag_name = unique_name("tag%s")
        with session.begin():
            session.add(DistroTag(tag=self.tag_name))
        self.s = requests.Session()

    def test_lists_tags(self):
        response = self.s.get(get_server_base() + "tags", headers={"Accept": "application/json"})
        response.raise_for_status()
        tags = [entry["tag"] for entry in response.json()["entries"]]
        self.assertIn(self.tag_name, tags)

    def test_filters_tags_by_query(self):
        response = self.s.get(
            get_server_base() + "tags",
            params={"q": "tag:%s" % self.tag_name},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        tags = [entry["tag"] for entry in response.json()["entries"]]
        self.assertEqual([self.tag_name], tags)

    def test_entries_report_the_tag_id(self):
        with session.begin():
            expected_id = DistroTag.by_tag(self.tag_name).id
        response = self.s.get(
            get_server_base() + "tags",
            params={"q": "tag:%s" % self.tag_name},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(expected_id, response.json()["entries"][0]["id"])

    def test_tags_are_paged(self):
        with session.begin():
            session.add(DistroTag(tag=self.tag_name + "-b"))
        response = self.s.get(
            get_server_base() + "tags",
            params={"q": "tag:%s*" % self.tag_name, "page": 2, "page_size": 1},
        )
        response.raise_for_status()
        self.assertEqual(2, response.json()["count"])
        tags = [entry["tag"] for entry in response.json()["entries"]]
        self.assertEqual([self.tag_name + "-b"], tags)

    def test_rejects_unknown_sort_field(self):
        response = requests.get(get_server_base() + "tags", params={"sort_by": "color"})
        self.assertEqual(400, response.status_code)
