# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import (
    ClientError,
    ClientTestCase,
    create_client_config,
    run_client,
    start_client,
)
from bkr.server.database import session


class TaskDeleteTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.task = data_setup.create_task()
        self.other_task = data_setup.create_task(name=self.task.name + "/other")

    def assert_valid(self, expected, task):
        with session.begin():
            session.refresh(task)
            self.assertEqual(expected, task.valid)

    def test_deletes_the_task(self):
        out = run_client(["bkr", "task-delete", self.task.name])
        self.assertEqual("success: %s\n" % self.task.name, out)
        self.assert_valid(False, self.task)
        self.assert_valid(True, self.other_task)

    def test_deletes_the_same_task_twice(self):
        run_client(["bkr", "task-delete", self.task.name])
        out = run_client(["bkr", "task-delete", self.task.name])
        self.assertEqual("success: %s\n" % self.task.name, out)
        self.assert_valid(False, self.task)

    def test_id_is_not_a_task_name(self):
        for name in (str(self.task.id), "/%s" % self.task.id, self.task.name.lstrip("/")):
            with self.assertRaises(ClientError) as raised:
                run_client(["bkr", "task-delete", name])
            self.assertIn("No such task: %s" % name, raised.exception.stderr_output)
        self.assert_valid(True, self.task)

    def test_unknown_task_does_not_stop_the_others(self):
        process = start_client(["bkr", "task-delete", "/no/such/task", self.task.name])
        out, err = process.communicate()
        self.assertEqual("success: %s\n" % self.task.name, out)
        self.assertIn("/no/such/task", err)
        self.assertEqual(1, process.returncode)
        self.assert_valid(False, self.task)

    def test_wildcard_is_not_expanded(self):
        with self.assertRaises(ClientError):
            run_client(["bkr", "task-delete", self.task.name + "*"])
        self.assert_valid(True, self.task)
        self.assert_valid(True, self.other_task)

    def test_only_admins_can_delete_tasks(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        config = create_client_config(username=user.user_name, password="password")
        with self.assertRaises(ClientError):
            run_client(["bkr", "task-delete", self.task.name], config=config)
        self.assert_valid(True, self.task)
