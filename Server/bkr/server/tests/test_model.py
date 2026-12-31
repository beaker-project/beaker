# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

# These are unit tests which don't need a MySQL database. Tests which need to
# talk to external services belong in the IntegrationTests subdir.

import os
import unittest
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from shutil import copy, rmtree
from tempfile import mkdtemp
from unittest.mock import patch

from rpmrepo_metadata import RepositoryReader
from sqlalchemy.dialects.mysql.base import MySQLDialect
from sqlalchemy.dialects.sqlite.base import SQLiteDialect
from sqlalchemy.schema import Column, MetaData, Table
from sqlalchemy.types import Integer, Unicode

from bkr.server.bexceptions import BX
from bkr.server.model.sql import conditional_insert
from bkr.server.model.tasklibrary import Task, TaskLibrary


class ConditionalInsertTest(unittest.TestCase):
    # We want conditional_insert to work with both MySQL (for real code) and
    # SQLite (for unit tests) so each test case needs to check both versions of
    # the compiled statement.

    def test_unique_params_only(self):
        metadata = MetaData()
        table = Table(
            "table",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("name", Unicode(16), nullable=False, unique=True),
        )
        clause = conditional_insert(table, {table.c.name: "asdf"})

        compiled = clause.compile(dialect=MySQLDialect())
        self.assertEqual(
            str(compiled),
            "INSERT INTO `table` (name) SELECT %s AS anon_1 FROM DUAL \n"
            "WHERE NOT (EXISTS (SELECT 1 \n"
            "FROM `table` \n"
            "WHERE `table`.name = %s FOR UPDATE))",
        )
        self.assertEqual(compiled.positiontup, ["param_1", "name_1"])
        self.assertEqual(compiled.params, {"param_1": "asdf", "name_1": "asdf"})

        compiled = clause.compile(dialect=SQLiteDialect())
        self.assertEqual(
            str(compiled),
            'INSERT INTO "table" (name) SELECT ? AS anon_1 \n'
            "WHERE NOT (EXISTS (SELECT 1 \n"
            'FROM "table" \n'
            'WHERE "table".name = ?))',
        )
        self.assertEqual(compiled.positiontup, ["param_1", "name_1"])
        self.assertEqual(compiled.params, {"param_1": "asdf", "name_1": "asdf"})

    def test_with_extra_params(self):
        metadata = MetaData()
        table = Table(
            "table",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("name", Unicode(16), nullable=False, unique=True),
            Column("extra", Unicode(16), nullable=False),
        )
        clause = conditional_insert(table, {table.c.name: "asdf"}, {table.c.extra: "something"})

        compiled = clause.compile(dialect=MySQLDialect())
        self.assertEqual(
            str(compiled),
            "INSERT INTO `table` (name, extra) SELECT %s AS anon_1, %s AS anon_2 FROM DUAL \n"
            "WHERE NOT (EXISTS (SELECT 1 \n"
            "FROM `table` \n"
            "WHERE `table`.name = %s FOR UPDATE))",
        )
        self.assertEqual(compiled.positiontup, ["param_1", "param_2", "name_1"])
        self.assertEqual(
            compiled.params, {"param_1": "asdf", "param_2": "something", "name_1": "asdf"}
        )

        compiled = clause.compile(dialect=SQLiteDialect())
        self.assertEqual(
            str(compiled),
            'INSERT INTO "table" (name, extra) SELECT ? AS anon_1, ? AS anon_2 \n'
            "WHERE NOT (EXISTS (SELECT 1 \n"
            'FROM "table" \n'
            'WHERE "table".name = ?))',
        )
        self.assertEqual(compiled.positiontup, ["param_1", "param_2", "name_1"])
        self.assertEqual(
            compiled.params, {"param_1": "asdf", "param_2": "something", "name_1": "asdf"}
        )


class TaskLibraryTest(unittest.TestCase):
    def setUp(self):
        test_rpmspath = mkdtemp(prefix="beaker-task-library-test-rpms")
        self.addCleanup(rmtree, test_rpmspath)

        # hack to override descriptor for rpmspath
        class TestTaskLibrary(TaskLibrary):
            rpmspath = test_rpmspath

        self.tasklibrary = TestTaskLibrary()
        self.assertEqual(self.tasklibrary.rpmspath, test_rpmspath)

    def _add_rpm(self):
        name = "tmp-distribution-beaker-task_test-2.0-5.noarch.rpm"
        copy(str(files("bkr.server.tests").joinpath(name)), self.tasklibrary.rpmspath)
        return Path(self.tasklibrary.rpmspath, name)

    def _repo_packages(self):
        return list(RepositoryReader(self.tasklibrary.rpmspath).iter_packages())

    def test_update_repo(self):
        rpm = self._add_rpm()
        self.tasklibrary.update_repo()
        (package,) = self._repo_packages()
        self.assertEqual(package.location_href, rpm.name)
        self.assertEqual(package.version, "2.0")
        self.assertEqual(package.checksum, ("sha256", sha256(rpm.read_bytes()).hexdigest()))

    def test_update_repo_reads_only_changed_packages(self):
        self._add_rpm()
        self.tasklibrary.update_repo()
        with patch("bkr.server.util.Package.from_file") as from_file:
            self.tasklibrary.update_repo()
        from_file.assert_not_called()
        self.assertEqual(len(self._repo_packages()), 1)

    def test_update_repo_removes_deleted_packages(self):
        rpm = self._add_rpm()
        self.tasklibrary.update_repo()
        rpm.unlink()
        self.tasklibrary.update_repo()
        self.assertEqual(self._repo_packages(), [])

    def test_update_repo_skips_invalid_rpm(self):
        self._add_rpm()
        Path(self.tasklibrary.rpmspath, "invalid.rpm").write_bytes(b"not an rpm")
        self.tasklibrary.update_repo()
        self.assertEqual(len(self._repo_packages()), 1)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1101402
    def test_update_repo_cleans_stale_dot_repodata(self):
        os.mkdir(os.path.join(self.tasklibrary.rpmspath, ".repodata"))
        self.tasklibrary.update_repo()
        self.assertEqual(os.listdir(self.tasklibrary.rpmspath), ["repodata"])

    def test_read_taskinfo(self):
        rpm_file = files("bkr.server.tests").joinpath(
            "tmp-distribution-beaker-task_test-2.0-5.noarch.rpm"
        )
        with rpm_file.open("rb") as f:
            taskinfo = self.tasklibrary.read_taskinfo(f)
        self.assertEqual(taskinfo["hdr"]["ver"], "2.0-5")
        self.assertIn(b"/distribution/beaker/task_test", taskinfo["desc"])

    def test_read_taskinfo_rejects_invalid_rpm(self):
        with self.assertRaisesRegex(BX, "error reading package header"):
            self.tasklibrary.read_taskinfo(BytesIO(b"not an rpm"))

    def test_read_taskinfo_rejects_truncated_rpm(self):
        rpm_file = files("bkr.server.tests").joinpath(
            "tmp-distribution-beaker-task_test-2.0-5.noarch.rpm"
        )
        with self.assertRaisesRegex(BX, "error reading package payload"):
            self.tasklibrary.read_taskinfo(BytesIO(rpm_file.read_bytes()[:-100]))

    def test_unlink_rpm(self):
        rpm_file = str(
            files("bkr.server.tests").joinpath("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        )
        copy(rpm_file, self.tasklibrary.rpmspath)
        self.tasklibrary.unlink_rpm("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        self.assertTrue(
            not os.path.exists(
                os.path.join(
                    self.tasklibrary.rpmspath, "tmp-distribution-beaker-task_test-2.0-5.noarch.rpm"
                )
            )
        )
        # This tests that it does not throw an exception
        # if the file has been removed
        self.tasklibrary.unlink_rpm("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")

    def test_make_snapshot_repo(self):
        recipe_repo_parent = mkdtemp(prefix="beaker-test_make_snapshot_repo")
        self.addCleanup(rmtree, recipe_repo_parent)
        rpm_file = str(
            files("bkr.server.tests").joinpath("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        )
        copy(rpm_file, self.tasklibrary.rpmspath)
        repo_dir = os.path.join(self.tasklibrary.rpmspath, "repodata")
        # Assert we don't already have a repodata folder
        self.assertFalse(os.path.exists(repo_dir))
        self.tasklibrary.make_snapshot_repo(recipe_repo_parent)
        # It should now be there in the rpmspath
        self.assertTrue(os.path.exists(repo_dir))
        repo_dir_list = os.listdir(repo_dir)
        recipe_repo_dir = os.path.join(recipe_repo_parent, "repodata")
        recipe_repo_dir_list = os.listdir(recipe_repo_dir)
        # Assert the contents at least appear to be the same
        self.assertCountEqual(recipe_repo_dir_list, repo_dir_list)
        # Now test the actual content
        for filename in repo_dir_list:
            self.assertEqual(
                Path(repo_dir, filename).read_bytes(), Path(recipe_repo_dir, filename).read_bytes()
            )


class TaskExpectedTimeTest(unittest.TestCase):
    def test_expected_time(self):
        self.assertEqual(Task(avg_time=300).expected_time(), "5 minutes")
        self.assertEqual(Task(avg_time=5400).expected_time(), "1 hour, 30 minutes")
