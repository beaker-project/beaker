# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import threading
import time

import pytest
import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, post_json
from bkr.server.database import session
from bkr.server.model import Key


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

    @pytest.mark.real_commits
    def test_duplicate_saved_by_another_request(self):
        login(self.s)
        name = data_setup.unique_name("KEY%s")
        responses = []

        def create():
            url = get_server_base() + "key-types"
            responses.append(post_json(url, session=self.s, data={"key_name": name}))

        request = threading.Thread(target=create)
        with session.begin():
            session.add(Key(name))
            session.flush()
            request.start()
            time.sleep(2)
            self.assertEqual([], responses)
        request.join()
        self.assert_problem(responses[0], 409, "Conflict", "already exists")
