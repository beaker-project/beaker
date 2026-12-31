# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

# These are unit tests which don't need a MySQL database. Tests which need to
# talk to external services belong in the IntegrationTests subdir.

import errno
import gzip
import os
import unittest
from importlib.resources import files
from io import BytesIO
from shutil import copy, rmtree
from tempfile import mkdtemp

from lxml import etree
from sqlalchemy.dialects.mysql.base import MySQLDialect
from sqlalchemy.dialects.sqlite.base import SQLiteDialect
from sqlalchemy.schema import Column, MetaData, Table
from sqlalchemy.types import Integer, Unicode

from bkr.server.bexceptions import BX
from bkr.server.config import update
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

    def tearDown(self):
        # Make sure sane value is left after test run
        update({"beaker.createrepo_command": "createrepo_c"})

    def _hash_repodata_file(self, content, total=0):
        """Returns an int type representation of the XML contents.

        Ordering is not important, as the int representations (returned
        via the hash() function) are all just added together.
        """
        for child in content.getchildren():
            for pck in child.keys():
                pck_k_v_text = "%s%s" % (pck.strip(), child.get(pck).strip())
                total += hash(pck_k_v_text)
            if child.text is not None:
                child_text = child.text.strip()
                if child_text:
                    total += hash(child_text)
            total += hash(child.tag.strip())
            total += self._hash_repodata_file(child, total)
        return total

    def _assert_xml_equivalence(self, file1, file2):
        file1_content = etree.fromstring(file1.read().strip())
        file2_content = etree.fromstring(file2.read().strip())
        hashed_file1 = self._hash_repodata_file(file1_content)
        hashed_file2 = self._hash_repodata_file(file2_content)
        # Assert the contents of the files are indeed the same
        self.assertEqual(hashed_file2, hashed_file1)

    def test_createrepo_c_command(self):
        update({"beaker.createrepo_command": "createrepo_c"})
        rpm_file = str(
            files("bkr.server.tests").joinpath("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        )
        copy(rpm_file, self.tasklibrary.rpmspath)
        try:
            self.tasklibrary.update_repo()
        except OSError as e:
            if e.errno is errno.ENOENT:
                raise unittest.SkipTest("Could not find createrepo_c")

    def test_invalid_createrepo_command_fail(self):
        update({"beaker.createrepo_command": "iamnotarealcommand"})
        rpm_file = str(
            files("bkr.server.tests").joinpath("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        )
        copy(rpm_file, self.tasklibrary.rpmspath)
        with self.assertRaises(OSError):
            self.tasklibrary.update_repo()

    def test_update_repo(self):
        rpm_file = str(
            files("bkr.server.tests").joinpath("tmp-distribution-beaker-task_test-2.0-5.noarch.rpm")
        )
        copy(rpm_file, self.tasklibrary.rpmspath)
        self.tasklibrary.update_repo()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1101402
    def test_update_repo_cleans_stale_dot_repodata(self):
        # createrepo_c refuses to run if .repodata exists
        update({"beaker.createrepo_command": "createrepo_c"})
        os.mkdir(os.path.join(self.tasklibrary.rpmspath, ".repodata"))
        self.tasklibrary.update_repo()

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
            if filename.endswith(".gz"):
                open_file = gzip.open
            elif filename.endswith(".xml"):
                open_file = open
            else:
                raise AssertionError("Expected gzip or xml, not %r" % filename)
            repo_filename = os.path.join(repo_dir, filename)
            recipe_repo_filename = os.path.join(recipe_repo_dir, filename)
            repo_file = open_file(repo_filename, "rb")
            recipe_repo_file = open_file(recipe_repo_filename, "rb")
            self._assert_xml_equivalence(repo_file, recipe_repo_file)


class TaskExpectedTimeTest(unittest.TestCase):
    def test_expected_time(self):
        self.assertEqual(Task(avg_time=300).expected_time(), "5 minutes")
        self.assertEqual(Task(avg_time=5400).expected_time(), "1 hour, 30 minutes")
