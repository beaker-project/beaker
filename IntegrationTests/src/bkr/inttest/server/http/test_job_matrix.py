# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.model import Job, TaskResult, session


class JobMatrixHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.whiteboard = data_setup.unique_name("matrix job %s")
            self.i386 = data_setup.create_distro_tree(arch="i386")
            self.x86_64 = data_setup.create_distro_tree(arch="x86_64")
            self.job = self.create_job(TaskResult.pass_)
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"

    def create_job(self, result, **kwargs):
        options = dict(
            whiteboard=self.whiteboard,
            recipe_whiteboard="first",
            distro_tree=self.i386,
            task_name="/matrix/task",
        )
        options.update(kwargs)
        return data_setup.create_completed_job(result=result, **options)

    def get(self, path, **params):
        return self.s.get(get_server_base() + path, params=params)

    def get_matrix(self, **params):
        response = self.get("job-matrix", **params)
        response.raise_for_status()
        return response.json()

    def get_whiteboards(self, q):
        response = self.get("job-whiteboards", q=q)
        response.raise_for_status()
        return [entry["whiteboard"] for entry in response.json()["entries"]]

    def test_counts_results_by_task_arch_and_recipe_whiteboard(self):
        with session.begin():
            self.create_job(TaskResult.pass_)
            self.create_job(TaskResult.fail)
            self.create_job(TaskResult.warn, recipe_whiteboard=None)
            self.create_job(TaskResult.panic, distro_tree=self.x86_64)
            i386, x86_64 = self.i386.arch_id, self.x86_64.arch_id
        matrix = self.get_matrix(whiteboard=self.whiteboard)
        self.assertEqual(5, matrix["job_count"])
        self.assertEqual(5, len(matrix["job_ids"]))
        self.assertEqual(
            [
                {
                    "task": "/matrix/task",
                    "arch": "i386",
                    "arch_id": i386,
                    "whiteboard": None,
                    "results": {"Warn": 1},
                },
                {
                    "task": "/matrix/task",
                    "arch": "i386",
                    "arch_id": i386,
                    "whiteboard": "first",
                    "results": {"Pass": 2, "Fail": 1},
                },
                {
                    "task": "/matrix/task",
                    "arch": "x86_64",
                    "arch_id": x86_64,
                    "whiteboard": "first",
                    "results": {"Panic": 1},
                },
            ],
            matrix["entries"],
        )

    def test_selects_jobs_by_id(self):
        with session.begin():
            other = self.create_job(TaskResult.fail)
            self.create_job(TaskResult.warn)
        matrix = self.get_matrix(job_id=[self.job.id, other.id])
        self.assertEqual([self.job.id, other.id], matrix["job_ids"])
        self.assertEqual(
            [{"Pass": 1, "Fail": 1}], [entry["results"] for entry in matrix["entries"]]
        )

    def test_skips_deleted_jobs(self):
        with session.begin():
            self.job.deleted = datetime.utcnow()
        empty = {"job_ids": [], "job_count": 0, "entries": []}
        self.assertEqual(empty, self.get_matrix(job_id=self.job.id))
        self.assertEqual(empty, self.get_matrix(whiteboard=self.whiteboard))
        self.assertEqual([], self.get_whiteboards(self.whiteboard))

    def test_filters_waived_recipe_sets(self):
        with session.begin():
            waived = self.create_job(TaskResult.fail)
            waived.recipesets[0].waived = True
        for value, expected in [("false", {"Pass": 1}), ("true", {"Fail": 1})]:
            matrix = self.get_matrix(whiteboard=self.whiteboard, waived=value)
            self.assertEqual([expected], [entry["results"] for entry in matrix["entries"]])

    def test_uses_only_the_newest_jobs_with_the_whiteboard(self):
        with session.begin():
            for _ in range(Job.max_by_whiteboard):
                self.create_job(TaskResult.fail)
        matrix = self.get_matrix(whiteboard=self.whiteboard)
        self.assertEqual(Job.max_by_whiteboard + 1, matrix["job_count"])
        self.assertEqual(Job.max_by_whiteboard, len(matrix["job_ids"]))
        self.assertNotIn(self.job.id, matrix["job_ids"])
        self.assertEqual(
            [{"Fail": Job.max_by_whiteboard}], [entry["results"] for entry in matrix["entries"]]
        )

    def test_rejects_bad_parameters(self):
        for params in (
            {},
            {"job_id": "abc"},
            {"job_id": self.job.id, "whiteboard": self.whiteboard},
            {"job_id": self.job.id, "waived": "maybe"},
        ):
            self.assertEqual(400, self.get("job-matrix", **params).status_code)

    def test_lists_each_whiteboard_once_newest_first(self):
        prefix = data_setup.unique_name("listed%s ")
        with session.begin():
            for name in ("one", "two", "one"):
                self.create_job(TaskResult.pass_, whiteboard=prefix + name)
        self.assertEqual([prefix + "one", prefix + "two"], self.get_whiteboards(prefix))
