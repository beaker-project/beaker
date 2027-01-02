# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.model import (
    RecipeTaskComment,
    RecipeTaskResult,
    RecipeTaskResultComment,
    TaskResult,
    session,
)


class RecipeTaskHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for recipe tasks.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.job = data_setup.create_job(owner=self.owner)
            self.recipe = self.job.recipesets[0].recipes[0]
            self.recipetask = self.recipe.tasks[0]

    def test_get_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
            task = recipe.tasks[0]
        response = requests.get(
            get_server_base() + "recipes/%s/tasks/%s/logs/tasks/dummy.txt" % (recipe.id, task.id),
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 307)
        self.assertEqual(
            response.headers["Location"], "http://dummy-archive-server/beaker/tasks/dummy.txt"
        )

    def test_404_for_nonexistent_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
            task = recipe.tasks[0]
        response = requests.get(
            get_server_base() + "recipes/%s/tasks/%s/logs/doesnotexist.log" % (recipe.id, task.id),
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 404)
        self.assertRegex(response.text, "Task log .* not found")

    def test_get_recipetask_comments(self):
        with session.begin():
            commenter = data_setup.create_user(user_name="peter")
            self.recipetask.comments.append(
                RecipeTaskComment(
                    user=commenter,
                    created=datetime.datetime(2015, 11, 5, 17, 0, 55),
                    comment="Microsoft and Red Hat to deliver new standard for "
                    "enterprise cloud experiences",
                )
            )
        response = requests.get(
            get_server_base()
            + "recipes/%s/tasks/%s/comments/" % (self.recipe.id, self.recipetask.id),
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(len(json["entries"]), 1)
        self.assertEqual(json["entries"][0]["user"]["user_name"], "peter")
        self.assertEqual(json["entries"][0]["created"], "2015-11-05T17:00:55Z")
        self.assertIn("Microsoft", json["entries"][0]["comment"])

    def test_post_recipetask_comment(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/comments/" % (self.recipe.id, self.recipetask.id),
            session=s,
            data={"comment": "we unite on common solutions"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.recipetask.comments), 1)
            self.assertEqual(self.recipetask.comments[0].user, self.owner)
            self.assertEqual(self.recipetask.comments[0].comment, "we unite on common solutions")
            self.assertEqual(response.json()["id"], self.recipetask.comments[0].id)

    def test_empty_comment_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/comments/" % (self.recipe.id, self.recipetask.id),
            session=s,
            data={"comment": None},
        )
        self.assertEqual(response.status_code, 400)
        # whitespace-only comment also counts as empty
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/comments/" % (self.recipe.id, self.recipetask.id),
            session=s,
            data={"comment": " "},
        )
        self.assertEqual(response.status_code, 400)

    def test_anonymous_can_not_post_comment(self):
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/comments/" % (self.recipe.id, self.recipetask.id),
            data={"comment": "testdata"},
        )
        self.assertEqual(response.status_code, 401)


class RecipeTaskResultHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for recipe task results.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.job = data_setup.create_completed_job(owner=self.owner)
            self.recipe = self.job.recipesets[0].recipes[0]
            self.recipetask = self.recipe.tasks[0]
            self.result = self.recipetask.results[0]

    def test_get_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
            task = recipe.tasks[0]
            result = task.results[0]
        response = requests.get(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/logs/result.txt" % (recipe.id, task.id, result.id),
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 307)
        self.assertEqual(
            response.headers["Location"], "http://dummy-archive-server/beaker/result.txt"
        )

    def test_404_for_nonexistent_log(self):
        with session.begin():
            job = data_setup.create_completed_job(server_log=True)
            recipe = job.recipesets[0].recipes[0]
            task = recipe.tasks[0]
            result = task.results[0]
        response = requests.get(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/logs/doesnotexist.log"
            % (recipe.id, task.id, result.id),
            allow_redirects=False,
        )
        self.assertEqual(response.status_code, 404)
        self.assertRegex(response.text, "Result log .* not found")

    def test_get_results(self):
        with session.begin():
            self.recipetask.results.append(
                RecipeTaskResult(
                    path=self.recipetask.name + "/second", result=TaskResult.fail, score=42
                )
            )
        first, second = self.recipetask.results
        response = requests.get(
            get_server_base()
            + "recipes/%s/tasks/%s/results/" % (self.recipe.id, self.recipetask.id)
        )
        response.raise_for_status()
        entries = response.json()["entries"]
        for entry in entries:
            self.assertTrue(entry.pop("started_at").endswith("Z"))
        self.assertEqual(
            [
                {
                    "id": first.id,
                    "label": "./",
                    "result": "Pass",
                    "score": 0,
                    "logs": [
                        {"id": first.logs[0].id, "path": "result.txt", "href": first.logs[0].href}
                    ],
                },
                {"id": second.id, "label": "second", "result": "Fail", "score": 42, "logs": []},
            ],
            entries,
        )

    def test_404_for_results_of_nonexistent_task(self):
        for recipe_id, task_id in ((self.recipe.id, 0), (0, self.recipetask.id)):
            response = requests.get(
                get_server_base() + "recipes/%s/tasks/%s/results/" % (recipe_id, task_id)
            )
            self.assertEqual(response.status_code, 404)

    def test_get_recipe_task_result_comments(self):
        with session.begin():
            commenter = data_setup.create_user(user_name="adam")
            self.result.comments.append(
                RecipeTaskResultComment(
                    user=commenter,
                    created=datetime.datetime(2015, 11, 5, 17, 0, 55),
                    comment="Microsoft and Red Hat to deliver new standard for "
                    "enterprise cloud experiences",
                )
            )
        response = requests.get(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/comments/"
            % (self.recipe.id, self.recipetask.id, self.result.id),
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(len(json["entries"]), 1)
        self.assertEqual(json["entries"][0]["user"]["user_name"], "adam")
        self.assertEqual(json["entries"][0]["created"], "2015-11-05T17:00:55Z")
        self.assertIn("Microsoft", json["entries"][0]["comment"])

    def test_post_recipe_task_result_comment(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/comments/"
            % (self.recipe.id, self.recipetask.id, self.result.id),
            session=s,
            data={"comment": "we unite on common solutions"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.result.comments), 1)
            self.assertEqual(self.result.comments[0].user, self.owner)
            self.assertEqual(self.result.comments[0].comment, "we unite on common solutions")
            self.assertEqual(response.json()["id"], self.result.comments[0].id)

    def test_empty_comment_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/comments/"
            % (self.recipe.id, self.recipetask.id, self.result.id),
            session=s,
            data={"comment": None},
        )
        self.assertEqual(response.status_code, 400)
        # whitespace-only comment also counts as empty
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/comments/"
            % (self.recipe.id, self.recipetask.id, self.result.id),
            session=s,
            data={"comment": " "},
        )
        self.assertEqual(response.status_code, 400)

    def test_anonymous_can_not_post_comment(self):
        response = post_json(
            get_server_base()
            + "recipes/%s/tasks/%s/results/%s/comments/"
            % (self.recipe.id, self.recipetask.id, self.result.id),
            data={"comment": "testdata"},
        )
        self.assertEqual(response.status_code, 401)

    def test_404_response_to_string_rs_id(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base()
            + "/recipes/thisisnotanint/tasks/%s/comments/" % self.recipe.tasks[0].id,
            session=s,
            data={"comment": "testdata"},
        )
        self.assertEqual(response.status_code, 404)

    def test_comment_with_result_id_only(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for path in ("_/tasks/%s" % self.recipetask.id, "_/tasks/_/results/%s" % self.result.id):
            with self.subTest(path=path):
                url = get_server_base() + "recipes/%s/comments/" % path
                response = post_json(url, session=s, data={"comment": "known bug"})
                response.raise_for_status()
                comment = response.json()
                self.assertEqual(comment["user"]["user_name"], self.owner.user_name)
                [entry] = s.get(url).json()["entries"]
                self.assertEqual(entry["id"], comment["id"])
                self.assertEqual(entry["comment"], "known bug")

    def test_invalid_comment_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for path in ("_/tasks/%s" % self.recipetask.id, "_/tasks/_/results/%s" % self.result.id):
            for data in ({"comment": "x" * 4001}, {"comment": "hello", "user": "someone"}):
                with self.subTest(path=path, data=data):
                    url = get_server_base() + "recipes/%s/comments/" % path
                    self.assertEqual(post_json(url, session=s, data=data).status_code, 400)

    def test_result_of_another_recipe_or_task(self):
        for recipe_id, task_id, result_id in (
            (0, self.recipetask.id, self.result.id),
            (self.recipe.id, 0, self.result.id),
            (self.recipe.id, self.recipetask.id, 0),
            (self.recipe.id, self.recipetask.id, "abc"),
        ):
            for path in ("comments/", "logs/result.txt"):
                with self.subTest(recipe_id=recipe_id, task_id=task_id, path=path):
                    response = requests.get(
                        get_server_base()
                        + f"recipes/{recipe_id}/tasks/{task_id}/results/{result_id}/{path}",
                        allow_redirects=False,
                    )
                    self.assertEqual(response.status_code, 404)
