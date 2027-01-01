# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import collections
import datetime
import unittest
from importlib.resources import files

import sqlalchemy
from sqlalchemy import UnicodeText, text
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.exc import NoSuchTableError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from sqlalchemy.sql import func

from bkr.common import __version__
from bkr.common.helpers import ensure_str
from bkr.inttest import DatabaseTestCase
from bkr.server import config
from bkr.server.database import metadata
from bkr.server.model import (
    Activity,
    Command,
    CommandStatus,
    DataMigration,
    Group,
    GroupMembershipType,
    Installation,
    Job,
    LogRecipeTaskResult,
    OSMajor,
    OSMajorInstallOptions,
    Permission,
    Recipe,
    RecipeSet,
    RecipeSetComment,
    RecipeTaskResult,
    System,
    SystemAccessPolicy,
    SystemActivity,
    SystemPool,
    SystemSchedulerStatus,
    User,
)
from bkr.server.tools.init import check_db, doit, downgrade_db, init_db, upgrade_db


def has_initial_sublist(larger, prefix):
    """Return true iff list *prefix* is an initial sublist of list
    *larger*. Like .startswith() for lists."""
    if len(prefix) > len(larger):
        return False
    for i, value in enumerate(prefix):
        if larger[i] != value:
            return False
    return True


def sql_dump(filename):
    return ensure_str(files("bkr.inttest.server").joinpath(filename).read_bytes())


class MigrationTest(DatabaseTestCase):
    maxDiff = None

    def setUp(self):
        # For the database migration tests we use a side database (usually
        # 'beaker_migration_test') separate from the main one used in tests
        # (usually 'beaker_test'). This is to avoid interfering with the schema
        # that is already created and populated at the start of the test run.
        if not config.get("beaker.migration_test_dburi"):
            raise unittest.SkipTest("beaker.migration_test_dburi is not set")
        self.migration_engine = sqlalchemy.create_engine(
            config.get("beaker.migration_test_dburi"), future=True
        )
        self.migration_metadata = sqlalchemy.MetaData()
        self.migration_session = Session(
            self.migration_engine, future=True, autoflush=False, expire_on_commit=False
        )
        with self.migration_engine.connect() as connection:
            db_name = self.migration_engine.url.database
            connection.execute(text("DROP DATABASE IF EXISTS %s" % db_name))
            connection.execute(text("CREATE DATABASE %s" % db_name))
            connection.invalidate()  # can't reuse this one

    def tearDown(self):
        self.migration_session.close()
        # If this assertion fails, it means the previous test (or some code
        # called during the test) leaked a database connection. This can cause
        # deadlocks with other tests in case the leaked connection was holding
        # an open transaction, which is why we force it to be 0.
        # https://bugzilla.redhat.com/show_bug.cgi?id=1356852
        pool = self.migration_engine.pool
        assert isinstance(pool, QueuePool)
        self.assertEqual(pool.checkedout(), 0)

    def test_check_db(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
        self.assertTrue(check_db(self.migration_engine, "171c07fb4970"))
        self.assertFalse(check_db(self.migration_engine, "head"))
        upgrade_db(self.migration_engine)
        self.assertTrue(check_db(self.migration_engine, "head"))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1350302
    def test_empty_check_and_create(self):
        EmptyOpt = collections.namedtuple(
            "EmtpyOpt",
            ["user_name", "password", "display_name", "email_address", "check", "downgrade"],
        )

        opts = EmptyOpt._make(["empty", "empty", "Empty DB Test", "empty@example.com", True, False])
        doit(opts, self.migration_engine)
        try:
            doit(opts._replace(check=False), self.migration_engine)
        except NoSuchTableError:
            # Without the fix in doit() for bug 1350302, an exception will be thrown
            self.fail(
                "doit() raised NoSuchTableError, tried to update a non-existent database schema"
            )

    def test_can_pass_beaker_version_to_downgrade(self):
        # We should be able to give it arbitrary Beaker versions and have it
        # figure out the matching schema version we want.
        # The downgrade process itself will do nothing in this case because we
        # are already on the right version.
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
        downgrade_db(self.migration_engine, "21")
        self.assertTrue(check_db(self.migration_engine, "171c07fb4970"))
        # Should also accept minor versions
        downgrade_db(self.migration_engine, "21.1")
        self.assertTrue(check_db(self.migration_engine, "171c07fb4970"))
        # Should also accept RPM version-releases, this makes our playbooks simpler
        downgrade_db(self.migration_engine, "21.1-1.el6eng")
        self.assertTrue(check_db(self.migration_engine, "171c07fb4970"))

    def test_can_downgrade_to_current_version(self):
        # Downgrading to the current version should just be a no-op.
        # The purpose of this to test is actually to make sure that beaker-init
        # knows about the version number. If this test fails, it means we have
        # tagged a new release but we forgot to record the schema version in
        # the table that lives in beaker-init (and in the docs).
        # It will also ensure that we have remembered to add a corresponding
        # schema dump to the tests here.
        #
        # There is an added wrinkle. During the normal development cycle, on
        # the develop branch our version will look like this:
        #   26.0.git.82.3ffb9167e
        # In this case, the database schema is not yet frozen and we do not
        # expect to be able to downgrade to version 26 yet. Once a release
        # candidate is tagged and the version becomes:
        #   26.0rc1
        # or on a maintenance branch like release-26, where the version is:
        #   26.1.git.9.3ffb9167e
        # the schema should be frozen and we should be able to downgrade to it.
        # Therefore this test will check either the current major version or
        # the previous major version based on the above conditions.
        major, minor = __version__.split(".")[:2]
        if minor == "0" and "git" in __version__:
            # schema is not frozen yet, test the previous major version
            major_version_to_test = str(int(major) - 1)
        else:
            # schema should be frozen now
            major_version_to_test = major
        dump_filename = "database-dumps/%s.sql" % major_version_to_test
        if not files("bkr.inttest.server").joinpath(dump_filename).is_file():
            raise AssertionError(
                "Schema dump for version %s not found "
                "in IntegrationTests/src/bkr/inttest/server/database-dumps" % major_version_to_test
            )
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump(dump_filename))
        downgrade_db(self.migration_engine, major_version_to_test)
        # The dump is frozen at its release revision, so the schema only
        # matches the model once the later migrations have been applied.
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_full_upgrade(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.11.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_full_downgrade_then_upgrade(self):
        # The point is to test that the complete *downgrade* sequence is valid,
        # by then upgrading again and making sure we still have a correct schema.
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.11.sql"))
        upgrade_db(self.migration_engine)
        downgrade_db(self.migration_engine, "base")
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_012(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.12.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_013(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.13.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_014(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.14.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_015(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.15.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_016(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.16.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_017(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.17.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_19(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/19.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_20(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/20.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_21(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_22(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/22.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_23(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_24(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_25(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/25.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_26(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/26.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_from_27(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/27.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    def test_already_upgraded(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/0.17.sql"))
        upgrade_db(self.migration_engine)
        # Upgrading an already-upgraded database should be a no-op.
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()

    # These schema dumps are derived from actual dumps from the Red Hat
    # production Beaker instance at various points in time, which makes
    # them a more realistic test case than the synthetically generated
    # schemas used in the cases above.

    def test_redhat_production_20160120(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/redhat-production-20160120.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()
        downgrade_db(self.migration_engine, "base")

    def test_redhat_production_20140820(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/redhat-production-20140820.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()
        downgrade_db(self.migration_engine, "base")

    def test_redhat_production_20130304(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/redhat-production-20130304.sql"))
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()
        downgrade_db(self.migration_engine, "base")

    def test_redhat_production_20120216(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/redhat-production-20120216.sql"))
        raise unittest.SkipTest(
            "Database migrations are not implemented far enough into the past yet"
        )
        upgrade_db(self.migration_engine)
        self.check_migrated_schema()
        downgrade_db(self.migration_engine, "base")

    def check_migrated_schema(self):
        """
        Compares the schema in the migrated db (self.migration_metadata)
        against the fresh one which was populated for this test run (global TG
        metadata).
        """
        self.migration_metadata.reflect(self.migration_engine)
        # The upgraded schema will not be *completely identical* to the fresh
        # one. There are some exceptions because the migrations intentionally
        # leave behind some structures to avoid destroying data in case the
        # admin wants to downgrade later. So we have to account for those here.
        ignored_tables = [
            # may be left over from 23
            "external_reports",
            # may be left over from 22
            "response",
            "recipe_set_nacked",
            # may be left over from 19
            "system_group",
            # may be left over from 0.16
            "lab_controller_data_center",
        ]
        expected_tables = list(metadata.tables.keys())
        expected_tables.append("alembic_version")  # it exists, just not in metadata
        actual_tables = list(self.migration_metadata.tables.keys())
        for ignored_table in ignored_tables:
            if ignored_table in actual_tables:
                actual_tables.remove(ignored_table)
        self.assertCountEqual(expected_tables, actual_tables)
        for table_name in metadata.tables:
            expected_columns = metadata.tables[table_name].columns.keys()
            actual_columns = list(self.migration_metadata.tables[table_name].columns.keys())
            if table_name == "command_queue":
                # may be left over from 22
                for col in ["callback", "distro_tree_id", "kernel_options"]:
                    if col in actual_columns:
                        actual_columns.remove(col)
            if table_name == "virt_resource":
                # may be left over from 0.16
                if "system_name" in actual_columns:
                    actual_columns.remove("system_name")
                if "mac_address" in actual_columns:
                    actual_columns.remove("mac_address")
            elif table_name == "system":
                # may be left over from 0.15
                if "private" in actual_columns:
                    actual_columns.remove("private")
                # may be left over from 0.14
                if "shared" in actual_columns:
                    actual_columns.remove("shared")
            elif table_name == "system_group":
                # may be left over from 0.14
                if "admin" in actual_columns:
                    actual_columns.remove("admin")
            self.assertCountEqual(expected_columns, actual_columns)
            for column_name in metadata.tables[table_name].columns.keys():
                self.assert_columns_equivalent(
                    metadata.tables[table_name].columns[column_name],
                    self.migration_metadata.tables[table_name].columns[column_name],
                )
            expected_indexes = self.find_expected_indexes_for_table(metadata.tables[table_name])
            actual_indexes = dict(
                (str(index.name), [col.name for col in index.columns])
                for index in self.migration_metadata.tables[table_name].indexes
            )
            if table_name == "command_queue":
                # may be left over from 22
                actual_indexes = dict(
                    (name, cols)
                    for name, cols in actual_indexes.items()
                    if cols != ["distro_tree_id"]
                )
            if table_name == "virt_resource":
                if "ix_virt_resource_mac_address" in actual_indexes:
                    # may be left over from 0.16
                    del actual_indexes["ix_virt_resource_mac_address"]
            # These may exist for unknown hysterical raisins (commit 520b4ddd)
            if table_name == "log_recipe":
                if "recipe_id_id" in actual_indexes:
                    del actual_indexes["recipe_id_id"]
            if table_name == "log_recipe_task":
                if "recipe_task_id_id" in actual_indexes:
                    del actual_indexes["recipe_task_id_id"]
            if table_name == "log_recipe_task_result":
                if "recipe_task_result_id_id" in actual_indexes:
                    del actual_indexes["recipe_task_result_id_id"]
            # This was accidentally created in 0.7.1 upgrade (commit 75a9bea9)
            # but it serves no purpose so we aren't adding it
            if table_name == "task":
                if "priority" in actual_indexes:
                    del actual_indexes["priority"]
            # For now, we are ignoring differences in index names. That's
            # because we have a lot of cases where the SA generated name is
            # ix_<table>_<col> and that will appear in a fresh schema, but an
            # older upgraded schema will have the MySQL generated name <col>.
            self.assertCountEqual(
                expected_indexes.values(),
                actual_indexes.values(),
                "Incorrect indexes on %s" % table_name,
            )
            expected_uniques = []
            for constraint in metadata.tables[table_name].constraints:
                if isinstance(
                    constraint, (sqlalchemy.PrimaryKeyConstraint, sqlalchemy.ForeignKeyConstraint)
                ):
                    # PKs and FKs are checked below on individual columns
                    continue
                if isinstance(constraint, sqlalchemy.CheckConstraint):
                    # SA generates CheckConstraints for ENUM columns but they
                    # are not actually used in MySQL, so we ignore them
                    continue
                if isinstance(constraint, sqlalchemy.UniqueConstraint):
                    expected_uniques.append([col.name for col in constraint.columns])
                else:
                    raise AssertionError("Need code to handle %r" % constraint)
            for index in metadata.tables[table_name].indexes:
                if index.unique:
                    expected_uniques.append([col.name for col in index.columns])
            actual_uniques = []
            # In MySQL, all unique constraints become unique indexes
            for index in self.migration_metadata.tables[table_name].indexes:
                if index.unique:
                    actual_uniques.append([col.name for col in index.columns])
            self.assertCountEqual(
                expected_uniques, actual_uniques, "Incorrect unique constraints on %s" % table_name
            )

    def find_expected_indexes_for_table(self, table):
        # This is not as easy as you might think (thanks MySQL...)
        expected_indexes = {}
        for index in table.indexes:
            expected_indexes[index.name] = [col.name for col in index.columns]
        # If we have defined a column with a unique constraint but it is not
        # explicitly indexed (and is also not the first column in a primary
        # key), then InnoDB will implicitly create an index on that column.
        # So there will be some extra indexes which we never explicitly
        # defined in Python land.
        for constraint in table.constraints:
            if isinstance(constraint, sqlalchemy.UniqueConstraint):
                cols = [col.name for col in constraint.columns]
                if any(
                    has_initial_sublist(index_cols, cols)
                    for index_cols in expected_indexes.values()
                ):
                    continue
                if has_initial_sublist(
                    table.primary_key.columns.values(), constraint.columns.values()
                ):
                    continue
                name = constraint.name or list(constraint.columns.values())[0].name
                expected_indexes[name] = cols
        # Similarly, if we have defined a foreign key without an
        # explicit index, InnoDB creates one implicitly.
        for fk in table.foreign_keys:
            if any(index_cols[0] == fk.parent.name for index_cols in expected_indexes.values()):
                continue
            if list(table.primary_key.columns.values())[0] == fk.parent:
                continue
            expected_indexes[fk.name or fk.parent.name] = [fk.parent.name]
        return expected_indexes

    def assert_columns_equivalent(self, expected, actual):
        self.assertEqual(actual.name, expected.name)
        # actual.type is the dialect-specific type so it will not be identical
        # to expected.type
        if isinstance(actual.type, TINYINT):
            self.assertTrue(
                isinstance(expected.type, sqlalchemy.Boolean),
                "Actual type was TINYINT which is equivalent to Boolean, "
                "but expected type was %r" % expected.type,
            )
        elif isinstance(actual.type, sqlalchemy.Enum):
            self.assertIsInstance(expected.type, sqlalchemy.Enum)
        else:
            self.assertTrue(
                actual.type._compare_type_affinity(expected.type),
                "Actual type %r should be equivalent to expected type %r"
                % (actual.type, expected.type),
            )

        if hasattr(expected.type, "length") and not isinstance(expected.type, UnicodeText):
            self.assertEqual(
                actual.type.length, expected.type.length, "%r has wrong length" % actual
            )
        if hasattr(expected.type, "precision"):
            self.assertEqual(
                actual.type.precision,
                expected.type.precision,
                "%r has wrong numeric precision" % actual,
            )
        if hasattr(expected.type, "scale"):
            self.assertEqual(
                actual.type.scale, expected.type.scale, "%r has wrong numeric scale" % actual
            )
        if hasattr(expected.type, "enums"):
            self.assertCountEqual(actual.type.enums, expected.type.enums)
        self.assertEqual(
            actual.nullable,
            expected.nullable,
            "%r should%s be nullable" % (actual, "" if expected.nullable else " not"),
        )
        self.assertEqual(actual.primary_key, expected.primary_key)
        if expected.server_default:
            self.assertEqual(
                actual.server_default,
                expected.server_default,
                "%r has incorrect database default" % actual,
            )
        elif not actual.nullable and actual.server_default:
            # MySQL forces non-NULLable columns to have a default even if
            # we don't want to specify one, so we just ignore those.
            default_text = str(actual.server_default.arg)
            if default_text not in ["''", "'0'", "0"]:
                raise AssertionError(
                    "%r should not have database default %s" % (actual, default_text)
                )
        else:
            self.assertIsNone(
                actual.server_default, "%r should not have a database default" % actual
            )
        actual_fk_targets = set(fk.target_fullname for fk in actual.foreign_keys)
        expected_fk_targets = set(fk.target_fullname for fk in expected.foreign_keys)
        self.assertCountEqual(
            actual_fk_targets, expected_fk_targets, "%r has incorrect FK targets" % actual
        )

    def assert_indexes_equivalent(self, expected, actual):
        self.assertEqual(expected.name, actual.name)
        self.assertEqual(
            [col.name for col in expected.columns], [col.name for col in actual.columns]
        )
        self.assertEqual(expected.unique, actual.unique)

    def test_migrate_system_groups_to_pools(self):
        with self.migration_engine.begin() as connection:
            # create the DB schema for beaker 19
            connection.exec_driver_sql(sql_dump("database-dumps/19.sql"))
            # populate synthetic data into relevant tables
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (1, "test.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (2, "test1.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (3, "test2.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text('INSERT INTO tg_group(group_id, group_name, ldap) VALUES (3, "group1", FALSE)')
            )
            connection.execute(
                text('INSERT INTO tg_group(group_id, group_name, ldap) VALUES (4, "group2", FALSE)')
            )
            connection.execute(text("INSERT INTO system_group(system_id, group_id) VALUES (1, 3)"))
            connection.execute(text("INSERT INTO system_group(system_id, group_id) VALUES (2, 3)"))
            connection.execute(text("INSERT INTO system_group(system_id, group_id) VALUES (1, 4)"))
            connection.execute(text("INSERT INTO system_group(system_id, group_id) VALUES (3, 4)"))

        # Migrate to system pools
        upgrade_db(self.migration_engine)

        # check data for system_pool
        created_pools = self.migration_session.query(SystemPool).all()
        self.assertCountEqual(["group1", "group2"], [pool.name for pool in created_pools])
        self.assertCountEqual(
            ["Pool migrated from group group1", "Pool migrated from group group2"],
            [pool.description for pool in created_pools],
        )
        expected_system_pool_owners = {
            "group1": "group1",
            "group2": "group2",
        }
        for pool in expected_system_pool_owners.keys():
            p = self.migration_session.query(SystemPool).filter(SystemPool.name == pool).one()
            self.assertEqual(
                p.owning_group,
                self.migration_session.query(Group).filter(Group.group_name == pool).one(),
            )

        expected_system_pools_map = {
            "test.fqdn.name": ["group1", "group2"],
            "test1.fqdn.name": ["group1"],
            "test2.fqdn.name": ["group2"],
        }
        for system in expected_system_pools_map.keys():
            s = self.migration_session.query(System).filter(System.fqdn == system).one()
            self.assertCountEqual([p.name for p in s.pools], expected_system_pools_map[system])

        min_user_id = min([user.id for user in self.migration_session.query(User).all()])
        for pool in created_pools:
            self.assertEqual(pool.activity[-1].action, "Created")
            self.assertEqual(pool.activity[-1].field_name, "Pool")
            self.assertEqual(pool.activity[-1].user.user_id, min_user_id)
            self.assertEqual(pool.activity[-1].new_value, pool.name)
            self.assertEqual(pool.activity[-1].service, "Migration")

    def test_migrate_system_access_policies_to_custom_access_policies(self):
        with self.migration_engine.begin() as connection:
            # create the DB schema for beaker 19
            connection.exec_driver_sql(sql_dump("database-dumps/19.sql"))
            # populate synthetic data into relevant tables
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (1, "test.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (2, "test1.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (3, "test2.fqdn.name", "2015-01-01", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text("INSERT INTO system_access_policy(id, system_id) VALUES (1, 2)")
            )
            connection.execute(
                text("INSERT INTO system_access_policy(id, system_id) VALUES (2, 1)")
            )
            connection.execute(
                text("INSERT INTO system_access_policy(id, system_id) VALUES (3, 3)")
            )

        # Migrate
        upgrade_db(self.migration_engine)

        # check the data has been migrated successfully
        systems = self.migration_session.query(System).all()
        expected_system_policy_map = {
            "test.fqdn.name": 2,
            "test1.fqdn.name": 1,
            "test2.fqdn.name": 3,
        }
        for s in systems:
            self.assertEqual(s.custom_access_policy_id, expected_system_policy_map[s.fqdn])
            self.assertEqual(s.active_access_policy_id, expected_system_policy_map[s.fqdn])

        self.migration_session.close()
        # downgrade test
        downgrade_db(self.migration_engine, "1c444555ea3d")
        # XXX self.metadata.reflect() isn't for some reason detecting
        # the schema changes
        migration_metadata = sqlalchemy.MetaData()
        migration_metadata.reflect(self.migration_engine)
        self.assertIn("system_id", migration_metadata.tables["system_access_policy"].columns.keys())
        self.assertNotIn(
            "system_access_policy_id", migration_metadata.tables["system_pool"].columns.keys()
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1198914
    def test_delete_orphaned_system_access_policies(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/20.sql"))
            # access policy 1 is referenced, access policy 2 is an orphan
            connection.execute(text("INSERT INTO system_access_policy (id) VALUES (1)"))
            connection.execute(
                text(
                    "INSERT INTO system_access_policy_rule "
                    "(policy_id, user_id, group_id, permission) "
                    "VALUES (1, NULL, NULL, 'view')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO system "
                    "(fqdn, date_added, owner_id, type, status, kernel_type_id, "
                    " custom_access_policy_id, active_access_policy_id) "
                    "VALUES ('test.example.invalid', '2015-01-01', 1, 1, 1, 1, 1, 1)"
                )
            )
            connection.execute(text("INSERT INTO system_access_policy (id) VALUES (2)"))
            connection.execute(
                text(
                    "INSERT INTO system_access_policy_rule "
                    "(policy_id, user_id, group_id, permission) "
                    "VALUES (2, NULL, NULL, 'view')"
                )
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that access policy 2 has been deleted
        self.assertEqual(
            self.migration_session.query(SystemAccessPolicy).filter_by(id=2).count(), 0
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1244996
    def test_delete_duplicate_osmajor_install_options(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/20.sql"))
            # RedHatEnterpriseLinux6 has duplicate rows in osmajor_install_options,
            # RedHatEnterpriseLinux7 just has one row
            connection.execute(
                text("INSERT INTO osmajor (id, osmajor) VALUES (1, 'RedHatEnterpriseLinux6')")
            )
            connection.execute(
                text(
                    "INSERT INTO osmajor_install_options (osmajor_id, arch_id, ks_meta) "
                    "VALUES (1, NULL, 'testone'), (1, NULL, 'testtwo')"
                )
            )
            connection.execute(
                text("INSERT INTO osmajor (id, osmajor) VALUES (2, 'RedHatEnterpriseLinux7')")
            )
            connection.execute(
                text(
                    "INSERT INTO osmajor_install_options (osmajor_id, arch_id, ks_meta) "
                    "VALUES (2, NULL, 'testthree')"
                )
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that there is only one row per osmajor-arch combination
        row_counts = self.migration_session.query(
            OSMajorInstallOptions.osmajor_id, OSMajorInstallOptions.arch_id, func.count()
        ).group_by(OSMajorInstallOptions.osmajor_id, OSMajorInstallOptions.arch_id)
        for osmajor_id, arch_id, count in row_counts:
            self.assertEqual(
                count,
                1,
                "Expected to find only one row in osmajor_install_options "
                "for osmajor_id %s, arch_id %s" % (osmajor_id, arch_id),
            )
        # check that the most recent install options are kept, older ones are deleted
        installopts = (
            self.migration_session.query(OSMajorInstallOptions)
            .join(OSMajorInstallOptions.osmajor)
            .filter(OSMajor.osmajor == "RedHatEnterpriseLinux6", OSMajorInstallOptions.arch == None)
            .one()
        )
        self.assertEqual(installopts.ks_meta, "testtwo")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1257020
    def test_clear_removed_users_from_groups(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
            # bob is in the colonel group
            connection.execute(
                text(
                    "INSERT INTO tg_user (user_id, user_name, display_name, email_address, disabled, removed) "
                    "VALUES (2, 'bob', 'Bob', 'bob@example.com', 1, '2015-12-01 15:43:28')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO tg_group (group_id, group_name, display_name, ldap) "
                    "VALUES (3, 'colonel', 'Colonel', 0)"
                )
            )
            connection.execute(
                text("INSERT INTO user_group (user_id, group_id, is_owner) VALUES (2, 3, 1)")
            )
        # run migration
        upgrade_db(self.migration_engine)
        colonel = self.migration_session.get_one(Group, 3)
        # check that bob is removed from the group
        bob = self.migration_session.get_one(User, 2)
        self.assertNotIn(colonel, bob.groups)
        self.assertNotIn(bob, colonel.users)
        self.assertEqual(colonel.activity[0].field_name, "User")
        self.assertEqual(colonel.activity[0].action, "Removed")
        self.assertEqual(colonel.activity[0].old_value, "bob")
        self.assertEqual(colonel.activity[0].service, "Migration")
        self.assertEqual(colonel.activity[0].user.user_name, "admin")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1257020
    def test_clear_removed_users_from_access_policies(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
            # fred is in a custom access policy (1) and a pool access policy (2)
            connection.execute(
                text(
                    "INSERT INTO tg_user (user_id, user_name, display_name, email_address, disabled, removed) "
                    "VALUES (2, 'fred', 'Fred', 'fred@example.com', 1, '2015-12-01 17:18:56')"
                )
            )
            connection.execute(text("INSERT INTO system_access_policy (id) VALUES (1)"))
            connection.execute(
                text(
                    "INSERT INTO system_access_policy_rule (policy_id, user_id, group_id, permission) "
                    "VALUES (1, 2, NULL, 'reserve')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO system "
                    "(id, fqdn, date_added, owner_id, type, status, kernel_type_id, "
                    " custom_access_policy_id, active_access_policy_id) "
                    "VALUES (1, 'test.example.invalid', '2015-01-01', 1, 'Machine', 'Automated', 1, 1, 1)"
                )
            )
            connection.execute(text("INSERT INTO system_access_policy (id) VALUES (2)"))
            connection.execute(
                text(
                    "INSERT INTO system_access_policy_rule (policy_id, user_id, group_id, permission) "
                    "VALUES (2, 2, NULL, 'loan_self')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO system_pool (id, name, owning_user_id, access_policy_id) "
                    "VALUES (1, 'colonel-hard-wear', 1, 2)"
                )
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that fred is removed from the system access policy
        system = self.migration_session.get_one(System, 1)
        self.assertEqual([], system.custom_access_policy.rules)
        self.assertEqual(system.activity[0].field_name, "Access Policy Rule")
        self.assertEqual(system.activity[0].action, "Removed")
        self.assertEqual(system.activity[0].old_value, "<grant reserve to fred>")
        self.assertEqual(system.activity[0].service, "Migration")
        self.assertEqual(system.activity[0].user.user_name, "admin")
        # check that fred is removed from the pool access policy
        pool = self.migration_session.get_one(SystemPool, 1)
        self.assertEqual([], pool.access_policy.rules)
        self.assertEqual(pool.activity[0].field_name, "Access Policy Rule")
        self.assertEqual(pool.activity[0].action, "Removed")
        self.assertEqual(pool.activity[0].old_value, "<grant loan_self to fred>")
        self.assertEqual(pool.activity[0].service, "Migration")
        self.assertEqual(pool.activity[0].user.user_name, "admin")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_migrate_ldap_groups(self):
        group_name = "my_ldap_group"
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
            connection.execute(
                text("INSERT INTO tg_group (group_name, ldap) VALUES ('%s', 1)" % group_name)
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that the group row was created
        group = self.migration_session.query(Group).filter(Group.group_name == group_name).one()
        self.assertEqual(group.group_name, group_name)
        self.assertEqual(group.membership_type, GroupMembershipType.ldap)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_clear_meaningless_system_activities(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/20.sql"))
            connection.execute(
                text(
                    'INSERT INTO system(id, fqdn, date_added, owner_id, type, status, kernel_type_id) VALUES (1, "test.fqdn.name", "2015-12-15", 1, 1, 1, 1)'
                )
            )
            connection.execute(
                text(
                    "INSERT INTO activity "
                    "(id, user_id, created, type, field_name, service, action, old_value, new_value) "
                    "VALUES (1, NULL, '2015-12-15 01:11:56', 'system_activity', 'System Acess Policy', "
                    "'HTTP', 'changed', 'Custom Access Policy', 'Custom access policy')"
                )
            )
            connection.execute(text("INSERT INTO system_activity (id, system_id) VALUES (1, 1)"))
        # run migration
        upgrade_db(self.migration_engine)
        # check that systtem activity and activity have been deleted
        self.assertEqual(self.migration_session.query(SystemActivity).filter_by(id=1).count(), 0)

    def test_migrate_recipe_set_comments_and_waived_from_nacked(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
            # job owned by admin, with a recipe set which has been nacked and commented
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, dirty_version, clean_version) "
                    "VALUES (1, 1, '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, queue_time) VALUES (1, '2015-11-05 16:31:01')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set_nacked (recipe_set_id, response_id, comment, created) "
                    "VALUES (1, 2, 'it broke', '2015-11-05 16:32:40')"
                )
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that the comment row was created
        comments = self.migration_session.query(RecipeSetComment).all()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0].recipe_set_id, 1)
        self.assertEqual(comments[0].comment, "it broke")
        self.assertEqual(comments[0].user.user_name, "admin")
        self.assertEqual(comments[0].created, datetime.datetime(2015, 11, 5, 16, 32, 40))
        # check that the recipe set is waived
        recipeset = self.migration_session.query(RecipeSet).one()
        self.assertEqual(recipeset.waived, True)

    def test_migrate_recipe_reviewed_status_from_nacked(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/21.sql"))
            # job owned by admin, with a recipe set which has been acked
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, dirty_version, clean_version) "
                    "VALUES (1, 1, '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, queue_time) VALUES (1, '2015-11-09 17:03:04')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, autopick_random) "
                    "VALUES ('machine_recipe', 1, FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set_nacked (recipe_set_id, response_id, comment, created) "
                    "VALUES (1, 1, NULL, '2015-11-09 17:32:03')"
                )
            )
        # run migration
        upgrade_db(self.migration_engine)
        # check that the recipe is marked as reviewed by admin
        recipe = self.migration_session.get_one(Recipe, 1)
        self.assertEqual(recipe.get_reviewed_state(User.by_user_name("admin")), True)

    # https://bugzilla.redhat.com/show_bug.cgi?id=991245
    def test_populate_installation_from_recipe_resource(self):
        with self.migration_engine.begin() as connection:
            # Populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/22.sql"))
            # Populate test data for migration
            connection.exec_driver_sql(sql_dump("bz991245-migration-setup.sql"))
        # Run migration
        upgrade_db(self.migration_engine)
        # Check that installation has been populated for recipe 1 (system_resource)
        recipe = self.migration_session.get_one(Recipe, 1)
        self.assertEqual(recipe.installation.distro_tree.distro.name, "distro")
        self.assertEqual(recipe.installation.kernel_options, "")  # populated below
        self.assertEqual(recipe.installation.rendered_kickstart.kickstart, "lol")
        self.assertEqual(recipe.installation.system.fqdn, "test.fqdn.name")
        self.assertEqual(recipe.installation.rebooted, datetime.datetime(2016, 2, 16, 1, 0, 5))
        self.assertEqual(
            recipe.installation.install_started, datetime.datetime(2016, 2, 16, 1, 1, 0)
        )
        self.assertEqual(
            recipe.installation.install_finished, datetime.datetime(2016, 2, 16, 1, 20, 0)
        )
        self.assertEqual(
            recipe.installation.postinstall_finished, datetime.datetime(2016, 2, 16, 1, 21, 0)
        )
        self.assertEqual(recipe.installation.created, datetime.datetime(2016, 2, 16, 1, 0, 0))
        self.migration_session.close()
        # Run online data migration (two batches)
        migration = DataMigration(name="commands-for-recipe-installations")
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertFalse(finished)
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertTrue(finished)
        # Check that commands have been associated with their installation
        recipe = self.migration_session.get_one(Recipe, 1)
        self.assertEqual(recipe.installation.kernel_options, "ks=lol")
        installation_cmd = self.migration_session.get_one(Command, 1)
        self.assertEqual(installation_cmd.installation, recipe.installation)
        manual_cmd = self.migration_session.get_one(Command, 2)
        self.assertEqual(manual_cmd.installation, None)
        reprovision_cmd = self.migration_session.get_one(Command, 3)
        self.assertEqual(reprovision_cmd.installation, None)
        # Check that installation has been populated for recipe 2 (guest_resource)
        recipe = self.migration_session.get_one(Recipe, 2)
        self.assertEqual(recipe.installation.distro_tree.distro.name, "distro")
        self.assertEqual(recipe.installation.kernel_options, "")
        self.assertEqual(recipe.installation.rendered_kickstart.kickstart, "lol2")
        self.assertIsNone(recipe.installation.system)
        self.assertIsNone(recipe.installation.rebooted)
        self.assertEqual(
            recipe.installation.install_started, datetime.datetime(2016, 2, 16, 1, 31, 0)
        )
        self.assertEqual(
            recipe.installation.install_finished, datetime.datetime(2016, 2, 16, 1, 40, 0)
        )
        self.assertEqual(
            recipe.installation.postinstall_finished, datetime.datetime(2016, 2, 16, 1, 41, 0)
        )
        self.assertEqual(recipe.installation.created, datetime.datetime(2016, 2, 16, 1, 0, 0))
        # Check that installation has been populated for recipes 3 and 4
        # (host and guest that never started)
        recipe = self.migration_session.get_one(Recipe, 3)
        self.assertEqual(recipe.installation.created, datetime.datetime(2016, 2, 17, 0, 0, 0))
        recipe = self.migration_session.get_one(Recipe, 4)
        self.assertEqual(recipe.installation.created, datetime.datetime(2016, 2, 17, 0, 0, 0))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1322700
    # https://bugzilla.redhat.com/show_bug.cgi?id=1337790
    def test_delete_recipe_task_results_for_deleted_job(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/22.sql"))
            # populate test jobs
            connection.exec_driver_sql(sql_dump("bz1322700-and-bz1337790-migration-setup.sql"))
        # run migration
        upgrade_db(self.migration_engine)
        # Job one's recipe task results should not be deleted
        self.assertEqual(
            self.migration_session.query(RecipeTaskResult).filter_by(recipe_task_id=1).count(), 1
        )
        # Job one's log recipe task results should not be deleted
        self.assertEqual(
            self.migration_session.query(LogRecipeTaskResult)
            .filter_by(recipe_task_result_id=1)
            .count(),
            1,
        )
        # Job two's recipe task results should be deleted
        self.assertEqual(
            self.migration_session.query(RecipeTaskResult).filter_by(recipe_task_id=2).count(), 0
        )
        # Job two's log recipe task results should be deleted
        self.assertEqual(
            self.migration_session.query(LogRecipeTaskResult)
            .filter_by(recipe_task_result_id=2)
            .count(),
            0,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1346586
    def test_Installing_status_is_mapped_on_downgrade(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/22.sql"))
        upgrade_db(self.migration_engine)
        with self.migration_engine.begin() as connection:
            # create a job in Installing state
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, is_dirty, status) "
                    "VALUES (1, 1, FALSE, 'Installing')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, queue_time, waived, status) "
                    "VALUES (1, '2015-11-09 17:03:04', FALSE, 'Installing')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, autopick_random, status) "
                    "VALUES ('machine_recipe', 1, FALSE, 'Installing')"
                )
            )
        # run the downgrade
        downgrade_db(self.migration_engine, "22")
        # status should be Running so that it works with 22.x
        with self.migration_engine.begin() as connection:
            self.assertEqual(
                connection.scalar(text("SELECT status FROM job WHERE id = 1")), "Running"
            )
            self.assertEqual(
                connection.scalar(text("SELECT status FROM recipe_set WHERE id = 1")), "Running"
            )
            self.assertEqual(
                connection.scalar(text("SELECT status FROM recipe WHERE id = 1")), "Running"
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_command_queue_separated_from_activity(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))
            # set up a test command
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (1, 'example.invalid', '2016-01-01 00:00:00', 1, 'Machine', 'Manual', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO activity (id, user_id, created, type, field_name, "
                    "   service, action, old_value, new_value) "
                    "VALUES (1, 1, '2016-08-11 16:47:56', 'command_activity', 'Command', "
                    "   'Scheduler', 'on', '', "
                    "   'ValueError: Power script /usr/lib/python2.7/site-packages/bk')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO command_queue (id, system_id, status, updated, quiescent_period) "
                    "VALUES (1, 1, 'Failed', '2016-08-11 16:47:56', 5)"
                )
            )
            # add an unrelated system activity (id 2 will conflict with the new command below)
            connection.execute(
                text(
                    "INSERT INTO activity (id, user_id, created, type, field_name, "
                    "   service, action, old_value, new_value) "
                    "VALUES (2, 1, '2016-08-31 00:00:00', 'system_activity', 'Loaned', "
                    "   'HTTP', 'Changed', 'bob', 'fred')"
                )
            )
            connection.execute(text("INSERT INTO system_activity (id, system_id) VALUES (2, 1)"))
        # run migration
        upgrade_db(self.migration_engine)
        # command should be correctly populated
        cmd = self.migration_session.get_one(Command, 1)
        self.assertEqual(cmd.user_id, 1)
        self.assertEqual(cmd.service, "Scheduler")
        self.assertEqual(cmd.system_id, 1)
        self.assertEqual(cmd.queue_time, datetime.datetime(2016, 8, 11, 16, 47, 56))
        self.assertEqual(cmd.action, "on")
        self.assertEqual(cmd.quiescent_period, 5)
        self.assertEqual(cmd.delay_until, None)
        self.assertEqual(cmd.status, CommandStatus.failed)
        self.assertEqual(
            cmd.error_message, "ValueError: Power script /usr/lib/python2.7/site-packages/bk"
        )
        # old activity row should be gone
        self.assertIsNone(self.migration_session.query(Activity).filter_by(id=1).first())
        self.migration_session.close()
        # insert a new command after upgrade, as if Beaker has been running for a while
        # (the downgrade has to cope with this properly:
        # https://bugzilla.redhat.com/show_bug.cgi?id=1376650)
        with self.migration_session.begin():
            new_command = Command(
                user_id=1,
                service="testdata",
                system_id=1,
                action="off",
                status=CommandStatus.running,
                quiescent_period=3,
                queue_time=datetime.datetime(2016, 9, 19, 11, 54, 7),
                start_time=datetime.datetime(2016, 9, 19, 11, 54, 27),
            )
            self.migration_session.add(new_command)
            self.migration_session.flush()
            self.assertEqual(new_command.id, 2)
        # downgrade back to 23
        downgrade_db(self.migration_engine, "23")
        # old activity and command_queue should be correctly populated
        with self.migration_engine.begin() as connection:
            activity_rows = connection.execute(
                text("SELECT * FROM activity ORDER BY id")
            ).fetchall()
            self.assertEqual(len(activity_rows), 3)
            self.assertEqual(activity_rows[0].id, 1)
            self.assertEqual(activity_rows[0].user_id, 1)
            self.assertEqual(activity_rows[0].created, datetime.datetime(2016, 8, 11, 16, 47, 56))
            self.assertEqual(activity_rows[0].type, "command_activity")
            self.assertEqual(activity_rows[0].field_name, "Command")
            self.assertEqual(activity_rows[0].service, "Scheduler")
            self.assertEqual(activity_rows[0].action, "on")
            self.assertEqual(activity_rows[0].old_value, "")
            self.assertEqual(
                activity_rows[0].new_value,
                "ValueError: Power script /usr/lib/python2.7/site-packages/bk",
            )
            self.assertEqual(activity_rows[2].id, 3)
            self.assertEqual(activity_rows[2].user_id, 1)
            self.assertEqual(activity_rows[2].created, datetime.datetime(2016, 9, 19, 11, 54, 7))
            self.assertEqual(activity_rows[2].type, "command_activity")
            self.assertEqual(activity_rows[2].field_name, "Command")
            self.assertEqual(activity_rows[2].service, "testdata")
            self.assertEqual(activity_rows[2].action, "off")
            self.assertEqual(activity_rows[2].old_value, "")
            self.assertEqual(activity_rows[2].new_value, "")
            command_rows = connection.execute(
                text("SELECT * FROM command_queue ORDER BY id")
            ).fetchall()
            self.assertEqual(len(command_rows), 2)
            self.assertEqual(command_rows[0].id, 1)
            self.assertEqual(command_rows[0].system_id, 1)
            self.assertEqual(command_rows[0].status, "Failed")
            self.assertEqual(command_rows[0].delay_until, None)
            self.assertEqual(command_rows[0].quiescent_period, 5)
            self.assertEqual(command_rows[0].updated, datetime.datetime(2016, 8, 11, 16, 47, 56))
            self.assertEqual(command_rows[0].installation_id, None)
            self.assertEqual(command_rows[1].id, 3)  # not 2, due to renumbering
            self.assertEqual(command_rows[1].system_id, 1)
            self.assertEqual(command_rows[1].status, "Running")
            self.assertEqual(command_rows[1].delay_until, None)
            self.assertEqual(command_rows[1].quiescent_period, 3)
            self.assertEqual(command_rows[1].updated, datetime.datetime(2016, 9, 19, 11, 54, 7))
            self.assertEqual(command_rows[1].installation_id, None)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1136748
    def test_email_prefs_set_for_current_users(self):
        with self.migration_engine.begin() as connection:
            # create the DB schema for beaker 23
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))

            # insert synthetic data into tg_user
            connection.execute(
                text(
                    "INSERT INTO tg_user (user_id, user_name, display_name, email_address, disabled, removed, use_old_job_page) "
                    "VALUES (2, 'bob', 'Bob', 'bob@example.com', 1, '2015-12-01 15:43:28', 0)"
                )
            )

        # run migration
        upgrade_db(self.migration_engine)
        # check notifications have been set for bob
        user = self.migration_session.query(User).all()

        self.assertEqual(user[1].user_name, "bob")

        self.assertEqual(user[1].notify_job_completion, True)
        self.assertEqual(user[1].notify_broken_system, True)
        self.assertEqual(user[1].notify_group_membership, True)
        self.assertEqual(user[1].notify_reservesys, True)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1100593
    def test_reserve_condition_is_set_to_always_for_existing_rows(self):
        with self.migration_engine.begin() as connection:
            # create the DB schema for beaker 23
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))
            # existing job with a reservation request
            connection.execute(
                text(
                    "INSERT INTO job (id, owner_id, retention_tag_id, dirty_version, clean_version) "
                    "VALUES (1, 1, 1, '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (id, job_id, queue_time, waived) "
                    "VALUES (1, 1, '2016-10-19 01:09:36', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, autopick_random) "
                    "VALUES (1, 'machine_recipe', 1, FALSE)"
                )
            )
            connection.execute(
                text("INSERT INTO recipe_reservation (id, recipe_id, duration) VALUES (1, 1, 300)")
            )
        # run migration
        upgrade_db(self.migration_engine)
        # condition should be set to 'always' by default
        with self.migration_engine.begin() as connection:
            self.assertEqual(
                connection.scalar(text("SELECT `when` FROM recipe_reservation WHERE id = 1")),
                "always",
            )

    def test_remove_task_arch_and_osmajor_exclude_orphans_duplicates(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))
            # The idea to test all the combinations of orphans
            # that either side of arch, task, osmajor is NULL hence orphaned.
            # as well as duplicates.
            # uses the arch for ppc64
            connection.execute(
                text(
                    "INSERT INTO task (id, name, rpm, path, valid, description, avg_time, "
                    "creation_date, update_date, owner, version, license) "
                    "VALUES (1, 'task1', 'rpm1', '/task1', 1, 'task1', 1, "
                    "'2017-12-13 00:00:00', '2017-12-13 00:00:00', 'owner1', '1.1-1', 'GPLv99+')"
                )
            )
            connection.execute(
                text("INSERT INTO osmajor(id, osmajor) VALUES (1, 'redhat loonix');")
            )
            connection.execute(
                text(
                    "INSERT INTO task_exclude_arch(task_id, arch_id)"
                    "VALUES (1, 5), (NULL, 5), (1, NULL), (1, 5);"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO task_exclude_osmajor(task_id, osmajor_id)"
                    "VALUES (1, 1), (NULL, 1), (1, NULL), (1, 1);"
                )
            )

        upgrade_db(self.migration_engine)

        with self.migration_engine.begin() as connection:
            # we test the case of orphaned on both sides, non-orphaned preserved
            # and duplicates removed
            self.assertEqual(
                connection.scalar(text("SELECT count(*) FROM task_exclude_osmajor")), 1
            )
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM task_exclude_arch")), 1)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1362371
    def test_abort_commands_without_lab_controller(self):
        with self.migration_engine.begin() as connection:
            # populate empty database
            connection.exec_driver_sql(sql_dump("database-dumps/23.sql"))
            connection.exec_driver_sql(sql_dump("bz1362371-migration-setup.sql"))

        upgrade_db(self.migration_engine)

        self.assertEqual(self.migration_session.query(Command).filter_by(system_id=1).count(), 4)

        # Failed Command left in place
        self.assertEqual(
            self.migration_session.query(Command)
            .filter_by(status=CommandStatus.aborted, system_id=2)
            .count(),
            4,
        )

        # Failed Command left in place
        self.assertEqual(
            self.migration_session.query(Command)
            .filter_by(status=CommandStatus.failed, system_id=2)
            .count(),
            1,
        )

        cmd = self.migration_session.get_one(Command, 9)
        self.assertEqual(cmd.status, CommandStatus.failed)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1404054
    def test_marks_all_migrations_as_finished_on_fresh_db(self):
        init_db(self.migration_engine)
        with self.migration_session.begin():
            for name in DataMigration.all_names():
                migration = (
                    self.migration_session.query(DataMigration)
                    .filter(DataMigration.name == name)
                    .one()
                )
                self.assertEqual(migration.is_finished, True)

    def test_values_are_preserved_after_migration(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            # inserting data into openstack_region requires a lab controller
            connection.execute(
                text(
                    "INSERT INTO lab_controller(id, fqdn, disabled, user_id) "
                    "VALUES(1, 'lab.controller', 0, 1);"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO openstack_region (lab_controller_id, ipxe_image_id) VALUES "
                    "(1, 'deadbeef-dead-beef-dead-beefdeadbeef');"
                )
            )

        upgrade_db(self.migration_engine)

        # check ipxe_image_id binary value after upgrade
        with self.migration_engine.begin() as connection:
            self.assertEqual(
                connection.scalar(
                    text("SELECT ipxe_image_id FROM openstack_region WHERE lab_controller_id = 1")
                ),
                b"\xde\xad\xbe\xef\xde\xad\xbe\xef\xde\xad\xbe\xef\xde\xad\xbe\xef",
            )

        downgrade_db(self.migration_engine, "f18df089261")

        # check ipxe_image_id varchar value after downgrade
        with self.migration_engine.begin() as connection:
            self.assertEqual(
                connection.scalar(
                    text("SELECT ipxe_image_id FROM openstack_region WHERE lab_controller_id = 1")
                ),
                "deadbeef-dead-beef-dead-beefdeadbeef",
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1337789
    def test_purged_jobs_are_also_deleted(self):
        # The new invariant is that a job is always deleted *before* it is
        # purged (not one or the other) so any existing purged jobs must also
        # be marked as deleted.
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, dirty_version, clean_version, deleted) "
                    "VALUES (1, 1, '', '', '2017-07-27 14:28:20')"
                )
            )
        upgrade_db(self.migration_engine)
        job = self.migration_session.get_one(Job, 1)
        self.assertEqual(job.purged, datetime.datetime(2017, 7, 27, 14, 28, 20))
        self.assertEqual(job.deleted, datetime.datetime(2017, 7, 27, 14, 28, 20))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1337789
    def test_deleted_jobs_with_logs_are_not_purged(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            # We have a job which beaker-log-delete claims to have purged the
            # logs for (deleted timestamp is set) but there are actually still
            # logs left in it.
            # Note that we are setting the 'deleted' column here which becomes
            # 'purged' after the migration.
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, dirty_version, clean_version, deleted) "
                    "VALUES (1, 1, '', '', '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, queue_time, waived) "
                    "VALUES (1, '2015-11-09 17:03:04', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, autopick_random) "
                    "VALUES ('machine_recipe', 1, FALSE)"
                )
            )
            connection.execute(
                text("INSERT INTO log_recipe (recipe_id, filename) VALUES (1, 'console.log')")
            )
        # Do the schema upgrades
        upgrade_db(self.migration_engine)
        # Do the data migration
        migration = DataMigration(name="re-purge-old-jobs-with-logs")
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertTrue(finished)
        # Job should be deleted, but not purged, so that beaker-log-delete will purge it again
        job = self.migration_session.get_one(Job, 1)
        self.assertEqual(job.purged, None)
        self.assertEqual(job.deleted, datetime.datetime(2017, 7, 27, 14, 28, 20))

    # https://bugzilla.redhat.com/show_bug.cgi?id=800455
    def test_downgrading_task_exclusive_osmajors_converts_to_excluded_osmajors(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            connection.execute(
                text("INSERT INTO osmajor (osmajor) VALUES ('Fedora26'), ('Fedora27'), ('CentOS7')")
            )
        # Upgrade to 25
        upgrade_db(self.migration_engine)
        # We have a task which is exclusive to Fedora26
        with self.migration_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO task (id, name, rpm, path, valid, description, avg_time, "
                    "creation_date, update_date, owner, version, license) "
                    "VALUES (1, '/a', 'a.rpm', '/a', 1, 'task1', 1, "
                    "'2017-12-13 00:00:00', '2017-12-13 00:00:00', 'owner1', '1.1-1', 'GPLv99+')"
                )
            )
            connection.execute(
                text("INSERT INTO task_exclusive_osmajor (task_id, osmajor_id) VALUES (1, 1)")
            )
        # Downgrade back to 24
        downgrade_db(self.migration_engine, "24")
        # Now the task should have excluded all other releases
        with self.migration_engine.begin() as connection:
            osmajor_ids = connection.execute(
                text("SELECT osmajor_id FROM task_exclude_osmajor WHERE task_id = 1")
            ).fetchall()
            self.assertCountEqual(osmajor_ids, [(2,), (3,)])

    def test_downgrading_task_exclusive_arches_converts_to_excluded_arches(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
        # Upgrade to 25
        upgrade_db(self.migration_engine)
        # We have a task which is exclusive to s390(x)
        with self.migration_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO task (id, name, rpm, path, valid, description, avg_time, "
                    "creation_date, update_date, owner, version, license) "
                    "VALUES (1, '/a', 'a.rpm', '/a', 1, 'task1', 1, "
                    "'2017-12-13 00:00:00', '2017-12-13 00:00:00', 'owner1', '1.1-1', 'GPLv99+')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO task_exclusive_arch (task_id, arch_id) "
                    "SELECT 1, arch.id FROM arch WHERE arch.arch IN ('s390', 's390x')"
                )
            )
        # Downgrade back to 24
        downgrade_db(self.migration_engine, "24")
        # Now the task should have excluded all other arches
        with self.migration_engine.begin() as connection:
            arches = connection.execute(
                text(
                    "SELECT arch.arch FROM task_exclude_arch "
                    "INNER JOIN arch ON task_exclude_arch.arch_id = arch.id "
                    "WHERE task_id = 1"
                )
            ).fetchall()
            self.assertCountEqual(
                arches,
                [
                    ("aarch64",),
                    ("arm",),
                    ("armhfp",),
                    ("i386",),
                    ("ia64",),
                    ("ppc",),
                    ("ppc64",),
                    ("ppc64le",),
                    ("x86_64",),
                ],
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1519589
    def test_system_scheduler_status(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            # System 1 is removed
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (1, 'removed.example.com', '2017-12-06', 1, 'Machine', 'Removed', 1)"
                )
            )
            # System 2 is idle with Automated status
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (2, 'automated.example.com', '2017-12-06', 1, 'Machine', 'Automated', 1)"
                )
            )
            # System 3 is idle with Manual status
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (3, 'manual.example.com', '2017-12-06', 1, 'Machine', 'Manual', 1)"
                )
            )
            # System 4 is idle with Broken status
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (4, 'broken.example.com', '2017-12-06', 1, 'Machine', 'Broken', 1)"
                )
            )
            # System 5 is reserved by the scheduler
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id, user_id) "
                    "VALUES (5, 'reserved.example.com', '2017-12-06', 1, 'Machine', 'Automated', 1, 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO reservation (id, system_id, user_id, start_time, type) "
                    "VALUES (1, 5, 1, '2017-12-06 00:00:00', 'recipe')"
                )
            )
        # Do the schema upgrades
        upgrade_db(self.migration_engine)
        # Job should be deleted, but not purged, so that beaker-log-delete will purge it again
        systems = self.migration_session.query(System).order_by(System.id).all()
        # Removed system should be 'idle', we don't want the scheduler to bother looking at it.
        self.assertEqual(systems[0].scheduler_status, SystemSchedulerStatus.idle)
        # Idle systems should be 'pending', so that the scheduler will check if
        # there is a queued recipe for them to start. Note that this includes
        # Manual and Broken systems since they can be scheduled too!
        self.assertEqual(systems[1].scheduler_status, SystemSchedulerStatus.pending)
        self.assertEqual(systems[2].scheduler_status, SystemSchedulerStatus.pending)
        self.assertEqual(systems[3].scheduler_status, SystemSchedulerStatus.pending)
        # Reserved systems should be 'reserved'.
        self.assertEqual(systems[4].scheduler_status, SystemSchedulerStatus.reserved)

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_queued_recipe_has_installation_column_after_upgrade(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            # add a queued job
            connection.execute(text("INSERT INTO osmajor (osmajor) VALUES ('Tiara9')"))
            connection.execute(text("INSERT INTO osversion (osmajor_id, osminor) VALUES (1, 9)"))
            connection.execute(
                text(
                    "INSERT INTO distro (name, osversion_id, date_created) "
                    "VALUES ('Tiara9.9', 1, '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO distro_tree (distro_id, arch_id, variant, date_created) "
                    "VALUES (1, 1, 'Server', '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, status, dirty_version, clean_version) "
                    "VALUES (1, 1, 'Queued', '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, status, queue_time, waived) "
                    "VALUES (1, 'Queued', '2015-11-05 16:31:01', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'New', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Processed', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Queued', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Scheduled', FALSE)"
                )
            )
        # Do the schema upgrades
        upgrade_db(self.migration_engine)
        self.assertEqual(4, self.migration_session.query(Recipe).count())
        for recipe in self.migration_session.query(Recipe).all():
            self.assertIsNotNone(recipe.installation)
            self.assertEqual(recipe.installation.distro_tree_id, 1)
            self.assertEqual(recipe.installation.arch.arch, "i386")
            self.assertEqual(recipe.installation.variant, "Server")
            self.assertEqual(recipe.installation.distro_name, "Tiara9.9")
            self.assertEqual(recipe.installation.osmajor, "Tiara9")
            self.assertEqual(recipe.installation.osminor, "9")
        with self.migration_engine.begin() as connection:
            self.assertEqual(4, connection.scalar(text("SELECT count(*) FROM installation;")))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1159105
    def test_default_retention_tag_is_kept(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/29.sql"))
            connection.execute(text("UPDATE retention_tag SET default_ = (id = 2)"))
        upgrade_db(self.migration_engine)
        with self.migration_engine.begin() as connection:
            rows = connection.execute(
                text("SELECT id, retention_tag_id FROM default_retention_tag")
            )
            self.assertEqual([(1, 2)], rows.all())
        downgrade_db(self.migration_engine, "29")
        with self.migration_engine.begin() as connection:
            rows = connection.execute(text("SELECT id FROM retention_tag WHERE default_ = 1"))
            self.assertEqual([(2,)], rows.all())

    def test_duplicate_power_types_are_merged(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/29.sql"))
            connection.execute(
                text("INSERT INTO power_type (id, name) VALUES (1001, 'dup'), (1002, 'dup')")
            )
            connection.execute(
                text(
                    "INSERT INTO system (id, fqdn, date_added, owner_id, type, status, kernel_type_id) "
                    "VALUES (1001, 'dup.example.com', '2026-01-01', 1, 'Machine', 'Automated', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO power (power_type_id, system_id, power_address, "
                    "power_quiescent_period) VALUES (1002, 1001, 'nowhere', 5)"
                )
            )
        upgrade_db(self.migration_engine)
        with self.migration_engine.begin() as connection:
            rows = connection.execute(text("SELECT id FROM power_type WHERE name = 'dup'"))
            self.assertEqual([(1001,)], rows.all())
            rows = connection.execute(
                text("SELECT power_type_id FROM power WHERE system_id = 1001")
            )
            self.assertEqual([(1001,)], rows.all())

    def test_queue_admin_group_is_granted_permission(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            connection.execute(
                text(
                    "INSERT INTO tg_group (group_id, group_name, display_name, membership_type, created) "
                    "VALUES (41, 'queue_admin', 'queue_admin', 'normal', '2010-05-17 17:23:47')"
                )
            )
        upgrade_db(self.migration_engine)
        group = self.migration_session.get_one(Group, 41)
        change_prio = (
            self.migration_session.query(Permission).filter_by(permission_name="change_prio").one()
        )
        self.assertEqual(group.permissions, [change_prio])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1550361
    def test_downgrading_upgrading_distro_element_will_not_leave_NULL_columns(self):
        init_db(self.migration_engine)
        with self.migration_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO beaker_tag (id, tag, type) VALUES (1, 'scratch', 'retention_tag')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO retention_tag (id, expire_in_days, needs_product) VALUES (1, 0, 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO tg_user (user_id, user_name, display_name, email_address, disabled, removed, use_old_job_page, notify_job_completion, notify_broken_system, notify_system_loan, notify_group_membership, notify_reservesys) "
                    "VALUES (1, 'bob', 'Bob', 'bob@example.com', 1, '2015-12-01 15:43:28', 0, 0, 0, 0, 0, 0)"
                )
            )
            connection.execute(
                text("INSERT INTO job (owner_id, retention_tag_id, is_dirty) VALUES (1, 1, FALSE)")
            )
            connection.execute(text("INSERT INTO arch (id, arch) VALUES (2, 'i386')"))
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, queue_time, waived) "
                    "VALUES (1, '2015-11-05 16:31:01', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, autopick_random) "
                    "VALUES ('machine_recipe', 1, FALSE)"
                )
            )
            connection.execute(
                text("INSERT INTO osmajor (id, osmajor) VALUES (1, 'RedHatEnterpriseLinux6')")
            )
            connection.execute(text("INSERT INTO osversion (osmajor_id, osminor) VALUES (1, 9)"))
            connection.execute(
                text(
                    "INSERT INTO distro (name, osversion_id, date_created) "
                    "VALUES ('RHEL6', 1, '2015-12-01 15:43:28')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO distro_tree (distro_id, arch_id, variant, date_created) "
                    "VALUES (1, 2, 'Server', '2015-12-01 15:43:28')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO installation (id, created, recipe_id, tree_url, initrd_path, kernel_path, osmajor, arch_id) "
                    "VALUES (1, '2018-03-02 05:21:45', 1, 'http://download.test/Fedora-27/os', 'initrd.img', 'vmlinuz', 'Fedora27', 2)"
                )
            )
        downgrade_db(self.migration_engine, "24.5")
        upgrade_db(self.migration_engine)
        installation = self.migration_session.get_one(Installation, 1)
        self.assertEqual("http://download.test/Fedora-27/os", installation.tree_url)
        self.assertEqual(datetime.datetime(2018, 3, 2, 5, 21, 45), installation.created)
        self.assertEqual("initrd.img", installation.initrd_path)
        self.assertEqual("vmlinuz", installation.kernel_path)
        self.assertEqual("Fedora27", installation.osmajor)
        self.assertEqual("i386", installation.arch.arch)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1550361
    def test_upgrade_will_not_insert_duplicate_installation_rows(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/24.sql"))
            # add a queued job
            connection.execute(text("INSERT INTO osmajor (osmajor) VALUES ('Tiara9')"))
            connection.execute(text("INSERT INTO osversion (osmajor_id, osminor) VALUES (1, 9)"))
            connection.execute(
                text(
                    "INSERT INTO distro (name, osversion_id, date_created) "
                    "VALUES ('Tiara9.9', 1, '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO distro_tree (distro_id, arch_id, variant, date_created) "
                    "VALUES (1, 1, 'Server', '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, status, dirty_version, clean_version) "
                    "VALUES (1, 1, 'Queued', '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, status, queue_time, waived) "
                    "VALUES (1, 'Queued', '2015-11-05 16:31:01', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Queued', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Processed', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Aborted', FALSE)"
                )
            )
        # Do the schema upgrades
        upgrade_db(self.migration_engine)
        # Scenario: An error occurred so lets downgrade again to the last stable version
        downgrade_db(self.migration_engine, "24.5")
        # All is fixed upgrade again
        upgrade_db(self.migration_engine)
        with self.migration_engine.begin() as connection:
            self.assertEqual(3, connection.scalar(text("SELECT count(*) FROM installation;")))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1568224
    def test_scheduled_recipe_has_installation_column_after_upgrade(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/25.sql"))
            # add a queued job
            connection.execute(
                text("INSERT INTO osmajor (id, osmajor) VALUES (1, 'RedHatEnterpriseLinux6')")
            )
            connection.execute(text("INSERT INTO osversion (osmajor_id, osminor) VALUES (1, 9)"))
            connection.execute(
                text(
                    "INSERT INTO distro (name, osversion_id, date_created) "
                    "VALUES ('RHEL6', 1, '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO distro_tree (distro_id, arch_id, variant, date_created) "
                    "VALUES (1, 1, 'Server', '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, status, dirty_version, clean_version) "
                    "VALUES (1, 1, 'Scheduled', '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, status, queue_time, waived) "
                    "VALUES (1, 'Scheduled', '2015-11-05 16:31:01', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES ('machine_recipe', 1, 1, 'Scheduled', FALSE)"
                )
            )
        recipe = self.migration_session.get_one(Recipe, 1)
        # Recipe has been missed by past migration and has no installation row
        row_count = self.migration_session.execute(
            text("SELECT COUNT(*) FROM installation WHERE recipe_id = :recipe_id"),
            {"recipe_id": recipe.id},
        ).scalar()
        self.assertEqual(0, row_count)
        self.migration_session.close()

        # This migration has become a NOOP
        migration = DataMigration(name="insert-installation-row-for-scheduled-recipes-before-25")
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertTrue(finished)

        # This is the right data migration
        migration = DataMigration(name="insert-installation-row-for-recipes-before-25-take-2")
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertTrue(finished)

        recipe = self.migration_session.get_one(Recipe, 1)
        row = self.migration_session.execute(
            text("""SELECT
            i.distro_tree_id,
            i.variant,
            i.distro_name,
            i.osmajor,
            i.osminor,
            a.arch
            FROM installation i
            JOIN arch a ON i.arch_id = a.id
            WHERE i.recipe_id = :recipe_id
            """),
            {"recipe_id": recipe.id},
        ).one()

        self.assertEqual(row.distro_tree_id, 1)
        self.assertEqual(row.arch, "i386")
        self.assertEqual(row.variant, "Server")
        self.assertEqual(row.distro_name, "RHEL6")
        self.assertEqual(row.osmajor, "RedHatEnterpriseLinux6")
        self.assertEqual(row.osminor, "9")
        with self.migration_engine.begin() as connection:
            self.assertEqual(1, connection.scalar(text("SELECT count(*) FROM installation;")))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1568224
    def test_scheduled_recipe_has_installation_column_after_upgrade_when_cancelled(self):
        with self.migration_engine.begin() as connection:
            connection.exec_driver_sql(sql_dump("database-dumps/25.sql"))
            # add a queued job
            connection.execute(
                text("INSERT INTO osmajor (id, osmajor) VALUES (1, 'RedHatEnterpriseLinux6')")
            )
            connection.execute(text("INSERT INTO osversion (osmajor_id, osminor) VALUES (1, 9)"))
            connection.execute(
                text(
                    "INSERT INTO distro (name, osversion_id, date_created) "
                    "VALUES ('RHEL6', 1, '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO distro_tree (distro_id, arch_id, variant, date_created) "
                    "VALUES (1, 1, 'Server', '2017-07-27 14:28:20')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO job (owner_id, retention_tag_id, status, dirty_version, clean_version) "
                    "VALUES (1, 1, 'Installing', '', '')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe_set (job_id, status, queue_time, waived) "
                    "VALUES (1, 'Aborted', '2015-11-05 16:31:01', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (1, 'machine_recipe', 1, 1, 'Cancelled', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (2, 'machine_recipe', 1, 1, 'Aborted', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (3, 'machine_recipe', 1, 1, 'Installing', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO installation (created, recipe_id, distro_tree_id, variant, distro_name, initrd_path, kernel_path, osminor, osmajor, arch_id) "
                    "VALUES ('2018-03-02 05:21:45', 3, 1, 'Server', 'RHEL6', 'initrd.img', 'vmlinuz', '9', 'RedHatEnterpriseLinux6', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (4, 'machine_recipe', 1, 1, 'Waiting', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (5, 'machine_recipe', 1, 1, 'Running', FALSE)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO recipe (id, type, recipe_set_id, distro_tree_id, status, autopick_random) "
                    "VALUES (6, 'machine_recipe', 1, 1, 'Scheduled', FALSE)"
                )
            )
        r1, r2, r3, r4, r5, r6 = self.migration_session.query(Recipe).all()
        for recipe in [r1, r2, r4, r5, r6]:
            row_count = self.migration_session.execute(
                text("SELECT COUNT(*) FROM installation WHERE recipe_id = :recipe_id"),
                {"recipe_id": recipe.id},
            ).scalar()
            self.assertEqual(0, row_count)

        row_count = self.migration_session.execute(
            text("SELECT COUNT(*) FROM installation WHERE recipe_id = :recipe_id"),
            {"recipe_id": r3.id},
        ).scalar()
        self.assertEqual(1, row_count)
        self.migration_session.close()

        migration = DataMigration(name="insert-installation-row-for-recipes-before-25-take-2")
        finished = migration.migrate_one_batch(self.migration_engine)
        self.assertTrue(finished)

        for recipe in self.migration_session.query(Recipe).all():
            row = self.migration_session.execute(
                text("""SELECT
                i.distro_tree_id,
                i.variant,
                i.distro_name,
                i.osmajor,
                i.osminor,
                a.arch
                FROM installation i
                JOIN arch a ON i.arch_id = a.id
                WHERE i.recipe_id = :recipe_id
                """),
                {"recipe_id": recipe.id},
            ).one()
            self.assertEqual(row.distro_tree_id, 1)
            self.assertEqual(row.arch, "i386")
            self.assertEqual(row.variant, "Server")
            self.assertEqual(row.distro_name, "RHEL6")
            self.assertEqual(row.osmajor, "RedHatEnterpriseLinux6")
            self.assertEqual(row.osminor, "9")
        with self.migration_engine.begin() as connection:
            self.assertEqual(6, connection.scalar(text("SELECT count(*) FROM installation;")))
