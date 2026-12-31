# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import requests

from bkr.inttest import DatabaseTestCase, get_server_base
from bkr.inttest.server.requests_utils import login


class ErrorsHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.s = requests.Session()

    def assert_problem(self, response, status, title, detail):
        self.assertEqual(status, response.status_code)
        self.assertEqual("application/problem+json", response.headers["Content-Type"])
        problem = response.json()
        self.assertEqual({"title", "status", "detail"}, set(problem))
        self.assertEqual((title, status), (problem["title"], problem["status"]))
        self.assertIn(detail, problem["detail"])

    def test_error_from_beaker(self):
        response = self.s.get(get_server_base() + "retention-tags/missing")
        self.assert_problem(response, 404, "Not Found", "Retention tag missing does not exist")

    def test_unknown_url(self):
        response = self.s.get(get_server_base() + "retention-tags/a/b/c")
        self.assert_problem(response, 404, "Not Found", "not found on the server")

    def test_wrong_method(self):
        response = self.s.put(get_server_base() + "retention-tags")
        self.assert_problem(response, 405, "Method Not Allowed", "not allowed")
        self.assertIn("POST", response.headers["Allow"])

    def test_broken_json(self):
        login(self.s)
        response = self.s.post(
            get_server_base() + "retention-tags",
            data="{broken",
            headers={"Content-Type": "application/json"},
        )
        self.assert_problem(response, 400, "Bad Request", "could not understand")

    def test_browser_gets_text(self):
        response = self.s.get(
            get_server_base() + "retention-tags/missing",
            headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        )
        self.assertEqual(404, response.status_code)
        self.assertEqual("Retention tag missing does not exist", response.text)
