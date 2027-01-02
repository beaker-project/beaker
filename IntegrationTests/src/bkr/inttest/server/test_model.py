# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
import re
import urllib.parse
from collections.abc import Generator
from contextlib import contextmanager
from decimal import Decimal
from importlib.resources import files
from unittest.mock import patch

import lxml.etree
import netaddr
import pytest
import sqlalchemy
from rpmrepo_metadata import RepositoryReader
from sqlalchemy import event, insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.sql import text

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base
from bkr.server import config, model
from bkr.server.app import app
from bkr.server.database import get_engine, session
from bkr.server.installopts import InstallOptions
from bkr.server.jobs.schemas import SubmitInventoryJobRequest
from bkr.server.jobs.service import submit_inventory_job
from bkr.server.model import (
    Arch,
    CommandStatus,
    Device,
    DeviceClass,
    Disk,
    DistroTree,
    Group,
    GroupMembershipType,
    HostRequires,
    Job,
    JobCc,
    Key,
    Key_Value_Int,
    Key_Value_String,
    LabControllerDistroTree,
    LogRecipe,
    LogRecipeTask,
    LogRecipeTaskResult,
    MachineRecipe,
    OSMajor,
    OSMajorInstallOptions,
    Provision,
    RecipeResource,
    RecipeSetComment,
    RecipeTask,
    RecipeTaskResult,
    RecipeVirtStatus,
    System,
    SystemAccessPolicy,
    SystemActivity,
    SystemPermission,
    SystemPool,
    SystemStatus,
    SystemType,
    Task,
    TaskPackage,
    TaskResult,
    TaskStatus,
    TaskType,
    User,
)
from bkr.server.watchdogs.repository import WatchdogRepository


class TestSchemaSanity:
    def test_all_tables_use_innodb(self):
        engine = get_engine()
        if engine.url.drivername != "mysql":
            pytest.skip("not using MySQL")
        for table in sqlalchemy.inspect(engine).get_table_names():
            # We don't control the creation of alembic_version, so if the
            # server default is MyISAM alembic_version will end up using that.
            # It doesn't really matter though.
            if table == "alembic_version":
                continue
            with engine.connect() as connection:
                engine_used = connection.scalar(
                    text(
                        "SELECT engine FROM information_schema.tables "
                        "WHERE table_schema = DATABASE() AND table_name = :table"
                    ),
                    {"table": table},
                )
            assert engine_used == "InnoDB", (
                "MySQL storage engine for table %s should be InnoDB" % table
            )


class TestModelInitialization:
    # We are testing the database creation done by bkr.server.tools.init.
    # However do not actually invoke that here, because it would be too
    # complicated to set up properly. Instead we just test the initialization
    # that was done by bkr.inttest.setup_package for this test run.

    def test_admin_user_owns_admin_group(self):
        admin_user = User.by_user_name(data_setup.ADMIN_USER)
        admin_group = Group.by_name("admin")
        assert admin_group.has_owner(admin_user)


class TestSystem:
    def test_create_system_params(self, lab_controller):
        owner = data_setup.create_user()
        new_system = System(
            fqdn="test-fqdn",
            contact="test@email.com",
            location="Brisbane",
            model="Proliant",
            serial="4534534",
            vendor="Dell",
            type=SystemType.machine,
            status=SystemStatus.automated,
            lab_controller=lab_controller,
            owner=owner,
        )
        session.add(new_system)
        session.flush()
        assert new_system.fqdn == "test-fqdn"
        assert new_system.contact == "test@email.com"
        assert new_system.location == "Brisbane"
        assert new_system.model == "Proliant"
        assert new_system.serial == "4534534"
        assert new_system.vendor == "Dell"
        assert new_system.owner == owner

    def test_add_user_to_system(self):
        user = data_setup.create_user()
        system = data_setup.create_system()
        system.user = user
        session.flush()
        assert system.user == user

    def test_remove_user_from_system(self):
        user = data_setup.create_user()
        system = data_setup.create_system()
        system.user = user
        system.user = None
        session.flush()
        assert system.user is None

    def test_install_options_override(self):
        distro_tree = data_setup.create_distro_tree()
        osmajor = distro_tree.distro.osversion.osmajor
        session.add(
            OSMajorInstallOptions(osmajor=osmajor, arch=distro_tree.arch, kernel_options="serial")
        )
        system = data_setup.create_system()
        system.provisions[distro_tree.arch] = Provision(
            arch=distro_tree.arch, kernel_options="console=ttyS0 ksdevice=eth0 vnc"
        )
        opts = system.manual_provision_install_options(distro_tree).combined_with(
            InstallOptions.from_strings("", "ksdevice=eth1 !vnc", "")
        )
        # ksdevice should be overriden but console should be inherited
        # noverifyssl comes from server-test.cfg
        # serial comes from the osmajor
        # vnc should be removed
        assert opts.kernel_options == {
            "console": "ttyS0",
            "ksdevice": "eth1",
            "noverifyssl": None,
            "serial": None,
            "netbootloader": "pxelinux.0",
        }

    def test_mark_broken_updates_history(self, lab_controller):
        system = data_setup.create_system(
            status=SystemStatus.automated, lab_controller=lab_controller
        )
        system.mark_broken(reason="Attacked by cyborgs")
        session.flush()
        system_activity = system.dyn_activity.filter(SystemActivity.field_name == "Status").first()
        assert system_activity.old_value == "Automated"
        assert system_activity.new_value == "Broken"

    def test_distros(self, lab_controller):
        excluded_osmajor = OSMajor.lazy_create(
            osmajor=data_setup.unique_name("osmajor_test_distros%s")
        )
        tree_excluded = data_setup.create_distro_tree(arch="i386", osmajor=excluded_osmajor.osmajor)
        included_osmajor = OSMajor.lazy_create(
            osmajor=data_setup.unique_name("osmajor_test_distros%s")
        )
        tree_not_in_lab = data_setup.create_distro_tree(
            arch="i386", osmajor=included_osmajor.osmajor, lab_controllers=[]
        )
        tree_in_lab = data_setup.create_distro_tree(
            arch="i386", osmajor=included_osmajor.osmajor, lab_controllers=[lab_controller]
        )
        system = data_setup.create_system(
            arch="i386", lab_controller=lab_controller, exclude_osmajor=[excluded_osmajor]
        )
        session.flush()
        distros = system.distros()
        assert tree_excluded.distro not in distros
        assert tree_not_in_lab.distro not in distros
        assert tree_in_lab.distro in distros

    def test_create_system_multi_arch(self):
        excluded_osmajor = OSMajor.lazy_create(
            osmajor=data_setup.unique_name("osmajor_test_distros%s")
        )
        tree_excluded_1 = data_setup.create_distro_tree(
            arch="i386", osmajor=excluded_osmajor.osmajor
        )
        tree_excluded_2 = data_setup.create_distro_tree(
            arch="x86_64", osmajor=excluded_osmajor.osmajor
        )
        system = data_setup.create_system(
            arch=["i386", "x86_64"], exclude_osmajor=[excluded_osmajor]
        )
        session.flush()
        distros = system.distros()
        assert tree_excluded_1.distro not in distros
        assert tree_excluded_2.distro not in distros

    def test_system_using_pool_access_policy(self):
        system1 = data_setup.create_system(shared=False)
        pool = data_setup.create_system_pool(name="pool-1", systems=[system1])
        pool_policy = pool.access_policy
        perm1 = SystemPermission.reserve
        user = data_setup.create_user()
        pool_policy.add_rule(perm1, user=user)
        user1 = data_setup.create_user()

        pool_policy.add_rule(SystemPermission.edit_policy, user=user1)
        pool_policy.add_rule(SystemPermission.edit_system, user=user1)
        pool_policy.add_rule(SystemPermission.view_power, user=user1)
        pool_policy.add_rule(SystemPermission.loan_any, user=user1)
        pool_policy.add_rule(SystemPermission.loan_self, user=user1)
        pool_policy.add_rule(SystemPermission.reserve, user=user1)
        pool_policy.add_rule(SystemPermission.control_system, user=user1)

        session.flush()

        assert not system1.can_edit(user1)
        assert not system1.can_edit_policy(user1)
        assert not system1.can_view_power(user1)
        assert not system1.can_lend(user1)
        assert not system1.can_borrow(user1)
        assert not system1.can_reserve(user1)
        assert not system1.can_power(user1)
        assert not system1.can_configure_netboot(user1)

        # assign the pool policy
        system1.active_access_policy = pool_policy

        assert system1.can_edit(user1)
        assert system1.can_edit_policy(user1)
        assert system1.can_edit(user1)
        assert system1.can_edit_policy(user1)
        assert system1.can_view_power(user1)
        assert system1.can_lend(user1)
        assert system1.can_borrow(user1)
        assert system1.can_reserve(user1)
        assert system1.can_power(user1)
        assert not system1.can_configure_netboot(user1)


class TestSystemPool:
    def test_create_system_pool(self):
        system1 = data_setup.create_system()
        system2 = data_setup.create_system()
        data_setup.create_system_pool(name="pool-1", systems=[system1, system2])
        session.flush()
        pool = SystemPool.by_name("pool-1")
        assert pool.name == "pool-1"
        assert system1 in pool.systems
        assert system2 in pool.systems

        # invalid pool name should raise ValueError
        with pytest.raises(ValueError):
            data_setup.create_system_pool(name="pool-1/")

    def test_system_pool_owner(self):
        user1 = data_setup.create_user()
        pool = data_setup.create_system_pool(owning_user=user1)
        session.flush()
        assert pool.owner == user1

        # change owner to group
        group = data_setup.create_group()
        pool.owning_user = None
        pool.owning_group = group
        session.flush()
        assert pool.owner == group
        assert not pool.has_owner(user1)

        # check ownership
        group.add_member(user1)
        session.flush()
        assert pool.has_owner(user1)

    def test_pool_permissions(self):
        pool = data_setup.create_system_pool(name="pool-1")
        pool_policy = pool.access_policy
        user1 = data_setup.create_user()
        other_user = data_setup.create_user()
        pool_policy.add_rule(SystemPermission.edit_policy, user=user1)

        session.flush()
        assert (
            SystemAccessPolicy.query.filter(SystemAccessPolicy.id == pool_policy.id)
            .filter(SystemAccessPolicy.grants(user1, SystemPermission.edit_policy))
            .count()
        )
        assert pool.can_edit_policy(user1)
        assert not pool.can_edit_policy(other_user)

    def test_system_pool_access_policy_deletion(self):
        system1 = data_setup.create_system()
        pool = data_setup.create_system_pool(name="pool-1")
        policy = pool.access_policy
        perm = SystemPermission.reserve
        user = data_setup.create_user()
        policy.add_rule(perm, user=user)

        session.flush()
        assert len(policy.rules) == 2
        assert policy.grants(user, perm)
        # assign the pool policy to the system
        system1.active_access_policy = policy
        assert system1.active_access_policy.grants(user, perm)

        # deleting the system should not delete the pool policy
        session.flush()
        session.delete(system1)
        session.flush()
        session.refresh(pool)
        assert pool.access_policy.grants(user, perm)


class TestSystemFilterMethods:
    """
    Test cases for the hybrid methods/properties used to build system queries.
    """

    def check_hybrid(self, base_query, func, included, excluded):
        session.flush()
        query = base_query.filter(func(System))
        if included:
            # check that the query matches all included systems
            included_ids = sorted(s.id for s in included)
            assert sorted(s.id for s in query.filter(System.id.in_(included_ids))) == included_ids
            # check that the method returns true for all included systems
            for system in included:
                assert func(system)
        if excluded:
            # check that the query matches no excluded systems
            assert query.filter(System.id.in_([s.id for s in excluded])).all() == []
            # check that the method returns false for all excluded systems
            for system in excluded:
                assert not func(system)

    def test_visible_to_anonymous(self):
        private = data_setup.create_system(private=True)
        public = data_setup.create_system(private=False)
        self.check_hybrid(
            System.query.outerjoin(System.custom_access_policy),
            lambda s: s.visible_to_anonymous,
            included=[public],
            excluded=[private],
        )

    def test_visible_to_user(self):
        private = data_setup.create_system(private=True)
        public = data_setup.create_system(private=False)
        self.check_hybrid(
            System.query.outerjoin(System.custom_access_policy),
            lambda s: s.visible_to_user(private.owner),
            included=[public, private],
            excluded=[],
        )
        other_user = data_setup.create_user()
        self.check_hybrid(
            System.query.outerjoin(System.custom_access_policy),
            lambda s: s.visible_to_user(other_user),
            included=[public],
            excluded=[private],
        )

    def test_is_free(self):
        lc = data_setup.create_labcontroller()
        disabled_lc = data_setup.create_labcontroller()
        disabled_lc.disabled = True
        user = data_setup.create_user()
        reserved = data_setup.create_system(lab_controller=lc)
        reserved.user = user
        reserved_by_other = data_setup.create_system(lab_controller=lc)
        reserved_by_other.user = data_setup.create_user()
        loaned = data_setup.create_system(lab_controller=lc)
        loaned.loaned = user
        loaned_to_other = data_setup.create_system(lab_controller=lc)
        loaned_to_other.loaned = data_setup.create_user()
        attached_to_disabled_lc = data_setup.create_system(lab_controller=disabled_lc)
        not_reserved_not_loaned = data_setup.create_system(lab_controller=lc)
        self.check_hybrid(
            System.all(user),
            lambda s: s.is_free(user),
            included=[not_reserved_not_loaned, loaned],
            excluded=[reserved, reserved_by_other, loaned_to_other, attached_to_disabled_lc],
        )

    def test_compatible_with_distro_tree(self):
        distro_tree = data_setup.create_distro_tree(arch="x86_64")
        wrong_arch = data_setup.create_system(arch="i386")
        osmajor_excluded = data_setup.create_system(
            arch="x86_64", exclude_osmajor=[distro_tree.distro.osversion.osmajor]
        )
        osversion_excluded = data_setup.create_system(
            arch="x86_64", exclude_osversion=[distro_tree.distro.osversion]
        )
        compatible = data_setup.create_system(arch="x86_64")
        self.check_hybrid(
            System.query,
            lambda s: s.compatible_with_distro_tree(
                arch=distro_tree.arch,
                osmajor=distro_tree.distro.osversion.osmajor.osmajor,
                osminor=distro_tree.distro.osversion.osminor,
            ),
            included=[compatible],
            excluded=[wrong_arch, osmajor_excluded, osversion_excluded],
        )

    def test_in_lab_with_distro_tree(self):
        lc = data_setup.create_labcontroller()
        distro_tree = data_setup.create_distro_tree(lab_controllers=[lc])
        in_lab = data_setup.create_system(lab_controller=lc)
        in_wrong_lab = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
        in_no_lab = data_setup.create_system()
        in_no_lab.lab_controller = None
        self.check_hybrid(
            System.all(data_setup.create_user()),
            lambda s: s.in_lab_with_distro_tree(distro_tree),
            included=[in_lab],
            excluded=[in_wrong_lab, in_no_lab],
        )

    def test_can_reserve(self):
        user = data_setup.create_user()
        owned = data_setup.create_system(owner=user)
        loaned = data_setup.create_system()
        loaned.loaned = user
        shared = data_setup.create_system(shared=True)
        not_shared = data_setup.create_system(shared=False)
        self.check_hybrid(
            System.all(user),
            lambda s: s.can_reserve(user),
            included=[owned, loaned, shared],
            excluded=[not_shared],
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1216257
    def test_diskcount(self):
        one_disk_system = data_setup.create_system()
        one_disk_system.disks[:] = [Disk(size=8000000000, sector_size=512, phys_sector_size=512)]
        two_disk_system = data_setup.create_system()
        two_disk_system.disks[:] = [
            Disk(size=500000000000, sector_size=512, phys_sector_size=512),
            Disk(size=8000000000, sector_size=4096, phys_sector_size=4096),
        ]
        self.check_hybrid(
            System.query,
            lambda s: s.diskcount >= 2,
            included=[two_disk_system],
            excluded=[one_disk_system],
        )


class TestSystemKeyValue:
    def test_removing_key_type_cascades_to_key_value(self):
        # https://bugzilla.redhat.com/show_bug.cgi?id=647566
        string_key_type = Key("COLOUR", numeric=False)
        int_key_type = Key("FAIRIES", numeric=True)
        system = data_setup.create_system()
        system.key_values_string.append(Key_Value_String(string_key_type, "pretty pink"))
        system.key_values_int.append(Key_Value_Int(int_key_type, 9000))
        session.flush()

        session.delete(string_key_type)
        session.delete(int_key_type)
        session.flush()

        session.expunge_all()
        reloaded_system = session.get_one(System, system.id)
        assert reloaded_system.key_values_string == []
        assert reloaded_system.key_values_int == []


class TestSystemPermissions:
    @pytest.fixture(autouse=True)
    def setup(self, rollback):
        self.owner = data_setup.create_user()
        self.admin = data_setup.create_admin()
        self.system = data_setup.create_system(owner=self.owner, shared=False)
        self.policy = self.system.custom_access_policy
        self.unprivileged = data_setup.create_user()

    def test_can_change_owner(self):
        assert self.system.can_change_owner(self.owner)
        assert self.system.can_change_owner(self.admin)
        assert not self.system.can_change_owner(self.unprivileged)
        # Check policy editing permission implies ability to change owner
        # https://bugzilla.redhat.com/show_bug.cgi?id=1063893
        editor = data_setup.create_user()
        self.policy.add_rule(SystemPermission.edit_policy, user=editor)
        assert self.system.can_change_owner(editor)
        # Check other users are unaffected
        assert self.system.can_change_owner(self.owner)
        assert self.system.can_change_owner(self.admin)
        assert not self.system.can_change_owner(self.unprivileged)

    def test_can_edit_policy(self):
        # Default state
        assert self.system.can_edit_policy(self.owner)
        assert self.system.can_edit_policy(self.admin)
        assert not self.system.can_edit_policy(self.unprivileged)
        # Check policy editing permission
        editor = data_setup.create_user()
        self.policy.add_rule(SystemPermission.edit_policy, user=editor)
        assert self.system.can_edit_policy(editor)
        # Check other users are unaffected
        assert self.system.can_edit_policy(self.owner)
        assert self.system.can_edit_policy(self.admin)
        assert not self.system.can_edit_policy(self.unprivileged)

    def test_can_edit(self):
        # Default state
        assert self.system.can_edit(self.owner)
        assert self.system.can_edit(self.admin)
        assert not self.system.can_edit(self.unprivileged)
        # Check system editing permission
        editor = data_setup.create_user()
        self.policy.add_rule(SystemPermission.edit_system, user=editor)
        assert self.system.can_edit(editor)
        # Check other users are unaffected
        assert self.system.can_edit(self.owner)
        assert self.system.can_edit(self.admin)
        assert not self.system.can_edit(self.unprivileged)

    def check_lending_permissions(self, allow=(), deny=()):
        assert self.system.can_lend(self.owner)
        assert self.system.can_lend(self.admin)
        assert not self.system.can_lend(self.unprivileged)
        for user in allow:
            msg = "%s cannot lend system"
            assert self.system.can_lend(user), msg % user
        for user in deny:
            msg = "%s can lend system"
            assert not self.system.can_lend(user), msg % user

    def test_can_lend(self):
        # Default state
        self.check_lending_permissions()
        # Check loan_any grants permission to lend
        lender = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_any, user=lender)
        self.check_lending_permissions(allow=[lender])
        # Check loan_self *does not* grant permission to lend
        borrower = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_self, user=borrower)
        self.check_lending_permissions(allow=[lender], deny=[borrower])
        # Check loaning the system doesn't grant permission to pass it on
        self.system.loaned = borrower
        self.check_lending_permissions(allow=[lender], deny=[borrower])

    def check_borrowing_permissions(self, allow=(), deny=()):
        assert self.system.can_borrow(self.owner)
        assert self.system.can_borrow(self.admin)
        assert not self.system.can_borrow(self.unprivileged)
        for user in allow:
            msg = "%s cannot borrow system"
            assert self.system.can_borrow(user), msg % user
        for user in deny:
            msg = "%s can borrow system"
            assert not self.system.can_borrow(user), msg % user

    def test_can_borrow(self):
        # Default state
        self.check_borrowing_permissions()
        # Check loan_any grants permission to borrow
        lender = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_any, user=lender)
        self.check_borrowing_permissions(allow=[lender])
        # Check loan_self grants permission to borrow
        borrower = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_self, user=borrower)
        self.check_borrowing_permissions(allow=[lender, borrower])
        # Check loan_self grants permission to update an existing loan
        self.system.loaned = borrower
        self.policy.add_rule(SystemPermission.loan_self, user=borrower)
        self.check_borrowing_permissions(allow=[lender, borrower])
        # Check ordinary users *cannot* update granted loans
        self.system.loaned = self.unprivileged
        self.check_borrowing_permissions(allow=[lender], deny=[borrower])

    def check_loan_return_permissions(self, allow=(), deny=()):
        assert self.system.can_return_loan(self.owner)
        assert self.system.can_return_loan(self.admin)
        assert not self.system.can_return_loan(self.unprivileged)
        for user in allow:
            msg = "%s cannot return loan"
            assert self.system.can_return_loan(user), msg % user
        for user in deny:
            msg = "%s can return loan"
            assert not self.system.can_return_loan(user), msg % user

    def test_can_return_loan(self):
        # Default state
        self.check_loan_return_permissions()
        # Check loan_any grants permission to return loans
        lender = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_any, user=lender)
        self.check_loan_return_permissions(allow=[lender])
        # Check loan_self *does not* grant permission to return loans
        borrower = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_self, user=borrower)
        self.check_loan_return_permissions(allow=[lender], deny=[borrower])
        # Check loaning the system grants permission to return it
        self.system.loaned = borrower
        self.check_loan_return_permissions(allow=[lender, borrower])
        # Check loaning it to someone else does not
        self.system.loaned = lender
        self.check_loan_return_permissions(allow=[lender], deny=[borrower])

    def check_reserve_permissions(self, allow=(), deny=()):
        # Unlike most permissions, Beaker admins can't reserve by default
        # This ensures jobs they submit don't end up running on random systems
        assert self.system.can_reserve(self.owner)
        assert not self.system.can_reserve(self.admin)
        assert not self.system.can_reserve(self.unprivileged)
        for user in allow:
            msg = "%s cannot reserve system"
            assert self.system.can_reserve(user), msg % user
        for user in deny:
            msg = "%s can reserve system"
            assert not self.system.can_reserve(user), msg % user

    def test_can_reserve(self):
        # Default state
        self.check_reserve_permissions()
        # Check "reserve" grants permission to reserve system
        user = data_setup.create_user()
        self.policy.add_rule(SystemPermission.reserve, user=user)
        self.check_reserve_permissions(allow=[user])
        # Check "loan_any" *does not* grant permission to reserve system
        lender = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_any, user=lender)
        self.check_reserve_permissions(allow=[user], deny=[lender])
        # Check "loan_self" *does not* grant permission to reserve system
        borrower = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_self, user=borrower)
        self.check_reserve_permissions(allow=[user], deny=[lender, borrower])
        # Check loans grant the ability to reserve the system and that
        # "can_reserve" *doesn't* enforce loan exclusivity (that's handled
        # where appropriate by a separate call to is_free())
        self.system.loaned = borrower
        self.check_reserve_permissions(allow=[user, borrower], deny=[lender])
        # Check current reservations are also ignored
        self.system.user = self.unprivileged
        self.check_reserve_permissions(allow=[user, borrower], deny=[lender])

    def check_unreserve_permissions(self, allow=(), deny=()):
        assert self.system.can_unreserve(self.owner)
        assert self.system.can_unreserve(self.admin)
        assert not self.system.can_unreserve(self.unprivileged)
        for user in allow:
            msg = "%s cannot unreserve system"
            assert self.system.can_unreserve(user), msg % user
        for user in deny:
            msg = "%s can unreserve system"
            assert not self.system.can_unreserve(user), msg % user

    def test_can_unreserve(self):
        # Default state
        self.check_unreserve_permissions()
        # Check "loan_any" grants permission to unreserve system
        lender = data_setup.create_user()
        self.policy.add_rule(SystemPermission.loan_any, user=lender)
        self.check_unreserve_permissions(allow=[lender])
        # Check "reserve" *does not* grant permission to unreserve system
        user = data_setup.create_user()
        self.policy.add_rule(SystemPermission.reserve, user=user)
        self.check_unreserve_permissions(allow=[lender], deny=[user])
        self.system.user = lender
        self.check_unreserve_permissions(allow=[lender], deny=[user])
        # Check current user can always unreserve system
        self.system.user = user
        self.check_unreserve_permissions(allow=[lender, user])

    def test_can_power(self):
        # owner
        assert self.system.can_power(self.owner)
        # admin
        assert self.system.can_power(self.admin)
        # system's current user
        user = data_setup.create_user()
        assert not self.system.can_power(user)
        self.system.user = user
        assert self.system.can_power(user)
        # granted by policy
        assert not self.system.can_power(self.unprivileged)
        self.policy.add_rule(SystemPermission.control_system, user=self.unprivileged)
        assert self.system.can_power(self.unprivileged)

    def test_can_configure_netboot(self):
        # owner
        assert self.system.can_configure_netboot(self.owner)
        # admin
        assert self.system.can_configure_netboot(self.admin)
        # system's current user
        user = data_setup.create_user()
        assert not self.system.can_configure_netboot(user)
        self.system.user = user
        assert self.system.can_configure_netboot(user)
        # 'control_system' permission DOES NOT grant access to configure_netboot.
        # This is mainly for historical reasons: in the past all Beaker users
        # had access to power any system, but not to "provision" it.
        assert not self.system.can_configure_netboot(self.unprivileged)
        self.policy.add_rule(SystemPermission.control_system, user=self.unprivileged)
        assert not self.system.can_configure_netboot(self.unprivileged)


class TestBrokenSystemDetection:
    # https://bugzilla.redhat.com/show_bug.cgi?id=637260

    @pytest.fixture(autouse=True)
    def setup(self, rollback, distro_tree, lab_controller):
        an_hour_ago = utcnow() - datetime.timedelta(hours=1)
        self.system = data_setup.create_system(
            status=SystemStatus.automated,
            lab_controller=lab_controller,
            date_added=an_hour_ago,
        )
        self.system.date_modified = an_hour_ago
        data_setup.create_completed_job(
            distro_tree=distro_tree,
            system=self.system,
            start_time=an_hour_ago,
            finish_time=an_hour_ago,
        )
        session.flush()

    def abort_recipe(
        self, distro_tree=None, num_tasks=None, num_tasks_completed=None, start_time=None
    ):
        if distro_tree is None:
            distro_tree = data_setup.create_distro_tree(distro_tags=["RELEASED"])
        recipe = data_setup.create_recipe(num_tasks=num_tasks, distro_tree=distro_tree)
        job = data_setup.create_job_for_recipes([recipe])
        data_setup.mark_recipe_installing(recipe, system=self.system, start_time=start_time)
        if num_tasks_completed is not None:
            data_setup.mark_recipe_installation_finished(recipe)
            data_setup.mark_recipe_tasks_finished(
                recipe, task_status=TaskStatus.completed, num_tasks=num_tasks_completed, only=True
            )
        recipe.abort()
        job.update_status()

    def test_multiple_suspicious_aborts_triggers_broken_system(self):
        # first aborted recipe shouldn't trigger it
        self.abort_recipe()
        assert self.system.status != SystemStatus.broken
        # another recipe with a different stable distro *should* trigger it
        self.abort_recipe()
        assert self.system.status == SystemStatus.broken

    # https://bugzilla.redhat.com/show_bug.cgi?id=1270649
    def test_multiple_non_suspicious_aborts_doesnt_trigger_broken_system(self):
        """This verifies that an aborted recipe is not counted as suspicious if
        some tasks completed."""
        self.abort_recipe(num_tasks=2, num_tasks_completed=1)
        self.abort_recipe(num_tasks=2, num_tasks_completed=1)
        assert self.system.status != SystemStatus.broken

    # https://bugzilla.redhat.com/show_bug.cgi?id=1270649
    def test_aborts_not_suspicious_if_recipe_has_completed_tasks(self):
        """This verifies that a recipe is not counted suspicious if a previous
        recipe had completed tasks."""
        self.abort_recipe()
        self.abort_recipe(num_tasks=2, num_tasks_completed=1)
        self.abort_recipe()
        assert self.system.status != SystemStatus.broken

    def test_status_change_is_respected(self):
        # two aborted recipes should trigger it...
        self.abort_recipe()
        self.abort_recipe()
        assert self.system.status == SystemStatus.broken
        # then the owner comes along and marks it as fixed...
        self.system.status = SystemStatus.automated
        self.system.activity.append(
            SystemActivity(
                user=None,
                service="WEBUI",
                action="Changed",
                field_name="Status",
                old_value="Broken",
                new_value=str(self.system.status),
            )
        )
        session.flush()
        # another recipe aborts...
        after_the_fix = utcnow() + datetime.timedelta(minutes=1)
        self.abort_recipe(start_time=after_the_fix)
        assert self.system.status != SystemStatus.broken  # not broken! yet
        self.abort_recipe(start_time=after_the_fix)
        assert self.system.status == SystemStatus.broken  # now it is

    def test_counts_distinct_stable_distros(self):
        first_distro_tree = data_setup.create_distro_tree(distro_tags=["RELEASED"])
        # two aborted recipes for the same distro shouldn't trigger it
        self.abort_recipe(distro_tree=first_distro_tree)
        self.abort_recipe(distro_tree=first_distro_tree)
        assert self.system.status != SystemStatus.broken
        # .. but a different distro should
        self.abort_recipe()
        assert self.system.status == SystemStatus.broken

    def test_suspicious_abort_updates_modified_date(self):
        orig_date_modified = self.system.date_modified
        self.abort_recipe()
        self.abort_recipe()
        assert self.system.status == SystemStatus.broken
        assert self.system.date_modified > orig_date_modified


class TestSystemAccessPolicy:
    @pytest.fixture(autouse=True)
    def setup(self, rollback):
        self.system = data_setup.create_system()
        self.system.custom_access_policy = SystemAccessPolicy()
        self.policy = self.system.custom_access_policy

    def test_add_rule_for_user(self):
        perm = SystemPermission.reserve
        user = data_setup.create_user()
        self.policy.add_rule(perm, user=user)

        assert len(self.policy.rules) == 1
        assert self.policy.rules[0].permission == perm
        assert self.policy.rules[0].user == user
        assert self.policy.rules[0].group is None

        assert self.policy.grants(user, perm)
        assert (
            SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants(user, perm))
            .count()
        )
        other_user = data_setup.create_user()
        assert not self.policy.grants(other_user, perm)
        assert (
            not SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants(other_user, perm))
            .count()
        )

    def test_add_rule_for_group(self):
        perm = SystemPermission.reserve
        group = data_setup.create_group()
        member = data_setup.create_user()
        group.add_member(member)
        self.policy.add_rule(perm, group=group)

        assert len(self.policy.rules) == 1
        assert self.policy.rules[0].permission == perm
        assert self.policy.rules[0].user is None
        assert self.policy.rules[0].group == group

        assert self.policy.grants(member, perm)
        assert (
            SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants(member, perm))
            .count()
        )
        non_member = data_setup.create_user()
        assert not self.policy.grants(non_member, perm)
        assert (
            not SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants(non_member, perm))
            .count()
        )

    def test_add_rule_for_everybody(self):
        perm = SystemPermission.reserve
        self.policy.add_rule(perm, everybody=True)

        assert len(self.policy.rules) == 1
        assert self.policy.rules[0].permission == perm
        assert self.policy.rules[0].user is None and self.policy.rules[0].group is None
        assert self.policy.rules[0].everybody

        assert self.policy.grants_everybody(perm)
        assert (
            SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants_everybody(perm))
            .count()
        )
        user = data_setup.create_user()
        assert self.policy.grants(user, perm)
        assert (
            SystemAccessPolicy.query.filter(SystemAccessPolicy.id == self.policy.id)
            .filter(SystemAccessPolicy.grants(user, perm))
            .count()
        )


class TestCommandActivity:
    @patch("bkr.server.model.inventory.metrics")
    def test_command_completion_metrics(self, mock_metrics):
        # set up a completed command
        lc = data_setup.create_labcontroller(fqdn="whitehouse.gov")
        system = data_setup.create_system(lab_controller=lc, arch="i386")
        data_setup.configure_system_power(system, power_type="ilo")
        command = system.action_power(action="on", service="testdata")
        session.flush()
        command.change_status(CommandStatus.completed)
        # set up a failed command
        lc = data_setup.create_labcontroller(fqdn="borgen.dk")
        system = data_setup.create_system(lab_controller=lc, arch="x86_64")
        data_setup.configure_system_power(system, power_type="drac")
        command = system.action_power(action="off", service="testdata")
        session.flush()
        command.change_status(CommandStatus.failed)
        # check metrics
        counters = [
            "counters.system_commands_completed.all",
            "counters.system_commands_completed.by_lab.whitehouse_gov",
            "counters.system_commands_completed.by_arch.i386",
            "counters.system_commands_completed.by_power_type.ilo",
            "counters.system_commands_failed.all",
            "counters.system_commands_failed.by_lab.borgen_dk",
            "counters.system_commands_failed.by_arch.x86_64",
            "counters.system_commands_failed.by_power_type.drac",
        ]
        for counter in counters:
            mock_metrics.increment.assert_any_call(counter)


class TestJob:
    def test_cc_property(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree)
        session.flush()
        session.execute(
            insert(JobCc).values(job_id=job.id, email_address="person@nowhere.example.com")
        )
        session.refresh(job)
        assert job.cc == ["person@nowhere.example.com"]

        job.cc.append("korolev@nauk.su")
        session.flush()
        assert JobCc.query.filter_by(job_id=job.id).count() == 2

    # https://bugzilla.redhat.com/show_bug.cgi?id=784237
    def test_mail_exception_doesnt_prevent_status_update(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree)
        job.cc.append("asdf")
        data_setup.mark_job_complete(job)

    def test_stopping_completed_job_doesnt_unreserve_system(self, distro_tree, lab_controller):
        system = data_setup.create_system(lab_controller=lab_controller)
        admin = data_setup.create_admin()
        job = data_setup.create_job(distro_tree=distro_tree, owner=admin)
        data_setup.mark_job_complete(job, system=system)
        # Start a new job, cancel the previously completed job
        job2 = data_setup.create_job(distro_tree=distro_tree)
        data_setup.mark_job_running(job2, system=system)
        session.flush()
        job.cancel()
        job.update_status()
        # Test that the previous cancel did not end
        # the current reservation
        assert system.open_reservation is not None

    def test_cancel_waiting_job(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree)
        data_setup.mark_job_waiting(job)
        job.cancel()
        assert job.is_dirty
        job.update_status()
        assert job.status == TaskStatus.cancelled
        assert job.result == TaskResult.warn

    def test_create_inventory_job(self, lab_controller):
        system = data_setup.create_system(arch=["i386", "x86_64"])
        system.lab_controller = lab_controller
        distro_tree1 = data_setup.create_distro_tree(
            osmajor="RedHatEnterpriseLinux10",
            distro_tags=["RELEASED"],
            lab_controllers=[lab_controller],
        )
        session.flush()
        job = submit_inventory_job(
            session,
            SubmitInventoryJobRequest(fqdn=system.fqdn),
            user=User.by_user_name(data_setup.ADMIN_USER),
        )
        assert job.whiteboard == "Update Inventory for %s" % system.fqdn
        job_xml = lxml.etree.tostring(job.to_xml(clone=True), encoding=str)
        assert (
            "<distroRequires>"
            "<and>"
            '<distro_family op="=" value="RedHatEnterpriseLinux10"/>'
            '<distro_variant op="=" value="Server"/>'
            '<distro_name op="=" value="%s"/>'
            '<distro_arch op="=" value="i386"/>'
            "</and>"
            "</distroRequires>" % distro_tree1.distro.name in job_xml
        )
        assert '<hostRequires force="%s"/>' % system.fqdn in job_xml
        assert '<task name="/distribution/check-install" role="STANDALONE"/>' in job_xml
        assert '<task name="/distribution/inventory" role="STANDALONE"/>' in job_xml

    def test_completed_n_days_ago(self, distro_tree):
        old_completed_job = data_setup.create_completed_job(
            distro_tree=distro_tree, finish_time=utcnow() - datetime.timedelta(days=90)
        )
        recently_completed_job = data_setup.create_completed_job(
            distro_tree=distro_tree, finish_time=utcnow()
        )
        old_running_job = data_setup.create_running_job(
            distro_tree=distro_tree,
            queue_time=utcnow() - datetime.timedelta(days=92),
            start_time=utcnow() - datetime.timedelta(days=91),
        )
        partially_complete_job = data_setup.create_running_job(
            distro_tree=distro_tree,
            num_recipes=2,
            queue_time=utcnow() - datetime.timedelta(days=92),
            start_time=utcnow() - datetime.timedelta(days=91),
        )
        data_setup.mark_recipe_complete(
            partially_complete_job.recipesets[0].recipes[0],
            only=True,
            finish_time=utcnow() - datetime.timedelta(days=90),
        )

        assert old_completed_job.completed_n_days_ago(30)
        assert not recently_completed_job.completed_n_days_ago(30)
        assert not old_running_job.completed_n_days_ago(30)
        assert not partially_complete_job.completed_n_days_ago(30)

        jobs = Job.query.filter(Job.completed_n_days_ago(30)).all()
        assert old_completed_job in jobs
        assert recently_completed_job not in jobs
        assert old_running_job not in jobs
        assert partially_complete_job not in jobs

    def test_is_expired(self, distro_tree):
        job_already_deleted = data_setup.create_completed_job(distro_tree=distro_tree)
        job_already_deleted.deleted = utcnow()
        expired_job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            retention_tag="60days",
            finish_time=utcnow() - datetime.timedelta(days=61),
        )
        unexpired_job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            retention_tag="60days",
            finish_time=utcnow() - datetime.timedelta(days=59),
        )
        archived_job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            retention_tag="audit",
            product=data_setup.create_product(),
            finish_time=utcnow() - datetime.timedelta(days=600),
        )

        assert not job_already_deleted.is_expired
        assert expired_job.is_expired
        assert not unexpired_job.is_expired
        assert not archived_job.is_expired

        expired_jobs = Job.query.filter(Job.is_expired).all()
        assert job_already_deleted not in expired_jobs
        assert expired_job in expired_jobs
        assert unexpired_job not in expired_jobs
        assert archived_job not in expired_jobs


class TestDistroTreeByFilter:
    def test_arch(self):
        excluded = data_setup.create_distro_tree(arch="x86_64")
        included = data_setup.create_distro_tree(arch="i386")
        session.flush()
        distro_trees = DistroTree.by_filter("""
            <distroRequires>
                <distro_arch op="==" value="i386" />
            </distroRequires>
            """).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distro_family(self):
        excluded = data_setup.create_distro_tree(osmajor="PinkFootLinux4")
        included = data_setup.create_distro_tree(osmajor="OrangeArmLinux6")
        session.flush()
        distro_trees = DistroTree.by_filter("""
            <distroRequires>
                <distro_family op="==" value="OrangeArmLinux6" />
            </distroRequires>
            """).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distro_tag_equal(self):
        excluded = data_setup.create_distro_tree(distro_tags=["INSTALLS", "STABLE"])
        included = data_setup.create_distro_tree(distro_tags=["INSTALLS", "STABLE", "RELEASED"])
        session.flush()
        distro_trees = DistroTree.by_filter("""
            <distroRequires>
                <distro_tag op="==" value="RELEASED" />
            </distroRequires>
            """).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distro_tag_notequal(self):
        excluded = data_setup.create_distro_tree(distro_tags=["INSTALLS", "STABLE", "RELEASED"])
        included = data_setup.create_distro_tree(distro_tags=["INSTALLS", "STABLE"])
        session.flush()
        distro_trees = DistroTree.by_filter("""
            <distroRequires>
                <distro_tag op="!=" value="RELEASED" />
            </distroRequires>
            """).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distro_variant(self):
        excluded = data_setup.create_distro_tree(variant="Server")
        included = data_setup.create_distro_tree(variant="ComputeNode")
        session.flush()
        distro_trees = DistroTree.by_filter("""
            <distroRequires>
                <distro_variant op="==" value="ComputeNode" />
            </distroRequires>
            """).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distro_name(self):
        excluded = data_setup.create_distro_tree()
        included = data_setup.create_distro_tree()
        session.flush()
        distro_trees = DistroTree.by_filter(
            """
            <distroRequires>
                <distro_name op="==" value="%s" />
            </distroRequires>
            """
            % included.distro.name
        ).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    def test_distrolabcontroller(self):
        excluded = data_setup.create_distro_tree()
        included = data_setup.create_distro_tree()
        lc = data_setup.create_labcontroller()
        included.lab_controller_assocs.append(
            LabControllerDistroTree(lab_controller=lc, url="http://notimportant")
        )
        session.flush()
        distro_trees = DistroTree.by_filter(
            """
            <distroRequires>
                <distrolabcontroller op="==" value="%s" />
            </distroRequires>
            """
            % lc.fqdn
        ).all()
        assert excluded not in distro_trees
        assert included in distro_trees

    # https://bugzilla.redhat.com/show_bug.cgi?id=831448
    def test_distrolabcontroller_notequal(self):
        excluded = data_setup.create_distro_tree()
        included = data_setup.create_distro_tree()
        lc = data_setup.create_labcontroller()
        excluded.lab_controller_assocs.append(
            LabControllerDistroTree(lab_controller=lc, url="http://notimportant")
        )
        session.flush()
        distro_trees = DistroTree.by_filter(
            """
            <distroRequires>
                <distrolabcontroller op="!=" value="%s" />
            </distroRequires>
            """
            % lc.fqdn
        ).all()
        assert excluded not in distro_trees
        assert included in distro_trees


class TestWatchdog:
    def test_not_active_watchdog_is_not_active(self, distro_tree):
        r1 = data_setup.create_recipe(distro_tree)
        r2 = data_setup.create_recipe(distro_tree)
        data_setup.create_job_for_recipes([r1, r2])
        data_setup.mark_recipe_scheduled(r1)
        data_setup.mark_recipe_running(r2)
        # r2 has a kill time hence it's "active", whereas r1 has a watchdog
        # with no kill time so it's not.
        assert r1.watchdog.kill_time is None
        assert r2.watchdog.kill_time is not None
        session.flush()

        active_watchdogs = WatchdogRepository(session).list_active()
        assert r1.watchdog not in active_watchdogs
        assert r2.watchdog in active_watchdogs

    # https://bugzilla.redhat.com/show_bug.cgi?id=1123249
    def test_watchdog_is_not_expired_until_recipeset_is_expired(self, distro_tree):
        job = data_setup.create_running_job(
            distro_tree=distro_tree, num_recipes=1, num_guestrecipes=1
        )
        hostrecipe = job.recipesets[0].recipes[0]
        guestrecipe = job.recipesets[0].recipes[0].guests[0]
        data_setup.mark_recipe_complete(hostrecipe, only=True)
        hostrecipe.extend(0)
        assert hostrecipe.watchdog.kill_time < utcnow()
        assert guestrecipe.watchdog.kill_time > utcnow()
        session.flush()
        active_watchdogs = WatchdogRepository(session).list_active()
        assert hostrecipe.watchdog in active_watchdogs
        assert guestrecipe.watchdog in active_watchdogs
        expired_watchdogs = WatchdogRepository(session).list_expired()
        assert hostrecipe.watchdog not in expired_watchdogs
        assert guestrecipe.watchdog not in expired_watchdogs

    # https://bugzilla.redhat.com/show_bug.cgi?id=1210540
    def test_exclude_dirty_job_from_expired(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        job = data_setup.create_job_for_recipes([recipe])
        data_setup.mark_job_running(job)
        recipe.extend(-1)
        session.flush()
        expired_watchdogs = WatchdogRepository(session).list_expired()
        assert recipe.watchdog in expired_watchdogs
        job._mark_dirty()
        session.flush()
        expired_watchdogs = WatchdogRepository(session).list_expired()
        assert recipe.watchdog not in expired_watchdogs


class TestDistroTree:
    @pytest.fixture(autouse=True)
    def setup(self, rollback, lab_controller):
        self.lc = lab_controller
        session.flush()

    def test_url_in_lab(self):
        distro_tree = data_setup.create_distro_tree(arch="i386")
        distro_tree.lab_controller_assocs[:] = [
            LabControllerDistroTree(lab_controller=self.lc, url="ftp://unimportant"),
            LabControllerDistroTree(lab_controller=self.lc, url="nfs+iso://unimportant"),
        ]
        other_lc = data_setup.create_labcontroller()
        session.flush()

        assert distro_tree.url_in_lab(self.lc) == "ftp://unimportant"
        assert distro_tree.url_in_lab(other_lc) is None
        with pytest.raises(ValueError):
            distro_tree.url_in_lab(other_lc, required=True)
        assert distro_tree.url_in_lab(self.lc, scheme="ftp") == "ftp://unimportant"
        assert distro_tree.url_in_lab(self.lc, scheme="http") is None
        with pytest.raises(ValueError):
            distro_tree.url_in_lab(self.lc, scheme="http", required=True)

        assert distro_tree.url_in_lab(self.lc, scheme=["http", "ftp"]) == "ftp://unimportant"
        assert distro_tree.url_in_lab(self.lc, scheme=["http", "nfs"]) is None
        with pytest.raises(ValueError):
            distro_tree.url_in_lab(self.lc, scheme=["http", "nfs"], required=True)

    def test_url_in_lab_with_only_an_https_url(self):
        distro_tree = data_setup.create_distro_tree()
        distro_tree.lab_controller_assocs[:] = [
            LabControllerDistroTree(lab_controller=self.lc, url="https://unimportant"),
        ]
        session.flush()

        assert distro_tree.url_in_lab(self.lc) == "https://unimportant"

    def provision_distro_tree(self, distro_tree, ks_meta=None):
        recipe = data_setup.create_recipe(distro_tree=distro_tree, ks_meta=ks_meta)
        data_setup.create_job_for_recipes([recipe])
        data_setup.mark_recipe_waiting(recipe, lab_controller=self.lc)
        return recipe

    def test_ksmeta_ks_keyword(self):
        # Test that the 'ks_keyword' variable when put in the ks_meta attribute
        # changes the name of the value used to specify the kickstart.
        distro_rhel6 = data_setup.create_distro(osmajor="RedHatEnterpriseLinux6", osminor="5")
        rhel6_ppc64 = data_setup.create_distro_tree(distro=distro_rhel6, arch="ppc64")
        r1 = self.provision_distro_tree(rhel6_ppc64, ks_meta="ks_keyword=preseed/url")
        assert "preseed/url=http://" in r1.installation.kernel_options
        assert "ks=" not in r1.installation.kernel_options

    def test_ks_option_for_older_systems(self):
        distro_tree = data_setup.create_distro_tree(osmajor="CentOS7")
        recipe = self.provision_distro_tree(distro_tree)
        assert "ks=" in recipe.installation.kernel_options
        assert "inst.ks=" not in recipe.installation.kernel_options

    def test_inst_ks_option_for_newer_systems(self):
        distro_tree = data_setup.create_distro_tree(osmajor="Fedora34")
        recipe = self.provision_distro_tree(distro_tree)
        assert "inst.ks=" in recipe.installation.kernel_options
        assert not re.search(r"(?<!inst\.)ks=", recipe.installation.kernel_options)

    def test_ksdevice_option_for_older_systems(self):
        distro_tree = data_setup.create_distro_tree(osmajor="CentOS7")
        recipe = self.provision_distro_tree(distro_tree)
        assert "ksdevice=bootif" in recipe.installation.kernel_options

    def test_no_ksdevice_option_for_newer_systems(self):
        distro_tree = data_setup.create_distro_tree(osmajor="Fedora34")
        recipe = self.provision_distro_tree(distro_tree)
        assert "ksdevice" not in recipe.installation.kernel_options

    def test_custom_netbootloader(self):
        # ppc64le, RHEL 10
        distro_rhel10 = data_setup.create_distro(osmajor="RedHatEnterpriseLinux10", osminor="3")
        rhel10_ppc64le = data_setup.create_distro_tree(distro=distro_rhel10, arch="ppc64le")
        r1 = self.provision_distro_tree(rhel10_ppc64le)
        assert (
            "netbootloader=boot/grub2/powerpc-ieee1275/core.elf" in r1.installation.kernel_options
        )

        # admin set distro option to override the default netbootloader
        distro_tree = data_setup.create_distro_tree(
            distro=data_setup.create_distro(),
            arch="x86_64",
            osmajor_installopts_arch={"kernel_options": "netbootloader=something/weird"},
        )
        r4 = self.provision_distro_tree(distro_tree)
        assert "netbootloader=something/weird" in r4.installation.kernel_options

        # ppc64, Fedora 21
        distro_f21 = data_setup.create_distro(osmajor="Fedora21", osminor="0")
        f21_ppc64 = data_setup.create_distro_tree(distro=distro_f21, arch="ppc64")
        r5 = self.provision_distro_tree(f21_ppc64)
        assert (
            "netbootloader=boot/grub2/powerpc-ieee1275/core.elf" in r5.installation.kernel_options
        )

        # ppc64, Fedora 21, custom bootloader specified as kernel option
        r6 = data_setup.create_recipe(distro_tree=f21_ppc64)
        data_setup.create_job_for_recipes([r6])
        r6.kernel_options = "netbootloader=a/new/bootloader"
        data_setup.mark_recipe_waiting(r6)
        assert "netbootloader=a/new/bootloader" in r6.installation.kernel_options

        # Manual provision
        system7 = data_setup.create_system(shared=True, lab_controller=self.lc)
        system7.provisions[f21_ppc64.arch] = Provision(
            arch=f21_ppc64.arch, kernel_options="netbootloader=a/new/bootloader"
        )
        opts = system7.manual_provision_install_options(f21_ppc64)
        assert opts.kernel_options["netbootloader"] == "a/new/bootloader"

    # https://bugzilla.redhat.com/show_bug.cgi?id=1172472
    def test_leavebootorder_kernel_option_is_set_by_default_for_ppc(self):
        distro_tree = data_setup.create_distro_tree(arch="ppc64")
        recipe = self.provision_distro_tree(distro_tree)
        assert "inst.leavebootorder" in recipe.installation.kernel_options.split()

    def test_leavebootorder_kernel_option_has_no_prefix_for_older_distro(self):
        distro_tree = data_setup.create_distro_tree(osmajor="CentOS7", arch="ppc64")
        recipe = self.provision_distro_tree(distro_tree)
        assert "leavebootorder" in recipe.installation.kernel_options.split()


class TestOSMajor:
    def test_install_options(self):
        o = OSMajor.lazy_create(osmajor="BlueShoeLinux6")
        ia64 = Arch.lazy_create(arch="ia64")
        session.add(OSMajorInstallOptions(osmajor=o, arch=None, ks_meta="one=two"))
        session.add(OSMajorInstallOptions(osmajor=o, arch=ia64, kernel_options="serial"))
        session.flush()
        assert set(o.install_options_by_arch.keys()) == {None, ia64}, o.install_options_by_arch
        assert o.install_options_by_arch[None].ks_meta == "one=two"
        assert o.install_options_by_arch[ia64].kernel_options == "serial"


@pytest.fixture
def count_queries():
    @contextmanager
    def count() -> Generator[list[str]]:
        queries: list[str] = []

        def record(conn, cursor, statement, parameters, context, executemany):
            queries.append(statement)

        engine = get_engine()
        event.listen(engine, "before_cursor_execute", record)
        try:
            yield queries
        finally:
            event.remove(engine, "before_cursor_execute", record)

    return count


class TestUser:
    @pytest.fixture(autouse=True)
    def setup(self, rollback):
        self.user = data_setup.create_user()
        session.flush()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1121748
    def test_ldap_lookups_are_exact(self):
        # ldap-data.ldif defines 'jgillard' but ' jgillard' should not exist.
        assert User.by_user_name("jgillard").user_name == "jgillard"
        assert User.by_user_name(" jgillard") is None

    def test_user_relationships(self):
        # UserActivity is a tricky one because it has two foreign keys to
        # tg_user. This is just testing that the ORM relationships are defined
        # correctly.
        user = data_setup.create_user()
        admin = data_setup.create_admin()
        user.record_activity(
            user=admin, service="testdata", field="Submission delegate", action="Added", new="asdf"
        )
        session.flush()
        session.expire_all()
        activity = user.user_activity[0]
        assert admin.activity[0] is activity
        assert activity.field_name == "Submission delegate"
        assert activity.object == user
        assert activity.user == admin

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_check_user_groups(self):
        user1 = data_setup.create_user()
        group = data_setup.create_group()
        group.add_member(user1)
        # create an inverted group made up of everyone
        inverted_group = data_setup.create_group(membership_type=GroupMembershipType.inverted)
        user2 = data_setup.create_user()
        group.add_member(user2)
        inverted_group.exclude_user(user2)
        session.flush()
        session.expire_all()
        assert group in user1.groups
        assert inverted_group in user1.groups
        assert group in user2.groups

    def test_is_admin_follows_admin_group_membership(self):
        admin_group = Group.by_name("admin")
        data_setup.create_group().add_member(self.user)
        session.flush()
        assert not self.user.is_admin()
        admin_group.add_member(self.user)
        session.flush()
        assert self.user.is_admin()
        admin_group.remove_member(self.user)
        assert not self.user.is_admin()
        session.flush()
        assert not self.user.is_admin()
        session.expire_all()
        assert not self.user.is_admin()
        assert self.user not in admin_group.users

    def test_is_admin_ignores_inverted_groups(self):
        Group.by_name("admin").membership_type = GroupMembershipType.inverted
        session.flush()
        assert not self.user.is_admin()

    def test_is_admin_ignores_membership_kept_after_exclusion(self):
        admin_group = Group.by_name("admin")
        admin_group.add_member(self.user)
        session.flush()
        assert self.user.is_admin()
        admin_group.membership_type = GroupMembershipType.inverted
        admin_group.exclude_user(self.user)
        session.flush()
        session.expire_all()
        assert [assoc.group for assoc in self.user.group_user_assocs] == [admin_group]
        assert not self.user.is_admin()

    def test_is_admin_runs_one_query(self, count_queries):
        for _ in range(3):
            data_setup.create_group().add_member(self.user)
        session.flush()
        session.expire_all()
        assert self.user.user_id
        with count_queries() as queries:
            for _ in range(5):
                assert not self.user.is_admin()
        assert len(queries) == 1


class TestGroup:
    def test_add_user(self):
        owner = data_setup.create_user()
        member = data_setup.create_user()
        group = data_setup.create_group(owner=owner)
        group.add_member(member)
        session.flush()

        assert group.has_owner(owner)
        assert owner in group.users
        assert not group.has_owner(member)
        assert member in group.users

    def test_populate_ldap_group(self):
        group = Group(
            group_name="beakerdevs",
            display_name="Beaker Developers",
            membership_type=GroupMembershipType.ldap,
        )
        session.add(group)
        session.flush()
        group.refresh_ldap_members()
        session.flush()
        session.expire_all()
        assert group.users == [User.by_user_name("dcallagh")]
        assert group.activity[0].action == "Added"
        assert group.activity[0].field_name == "User"
        assert group.activity[0].old_value is None
        assert group.activity[0].new_value == "dcallagh"
        assert group.activity[0].service == "LDAP"

    def test_add_remove_ldap_members(self):
        # billybob will be removed, dcallagh will be added
        group = Group(
            group_name="beakerdevs",
            display_name="Beaker Developers",
            membership_type=GroupMembershipType.ldap,
        )
        session.add(group)
        old_member = data_setup.create_user(user_name="billybob")
        group.add_member(old_member)
        session.flush()
        assert old_member in group.users
        group.refresh_ldap_members()
        session.flush()
        session.expire_all()
        assert group.users == [User.by_user_name("dcallagh")]
        assert group.activity[1].action == "Removed"
        assert group.activity[1].field_name == "User"
        assert group.activity[1].old_value == "billybob"
        assert group.activity[1].new_value is None
        assert group.activity[1].service == "LDAP"
        assert group.activity[2].action == "Added"
        assert group.activity[2].field_name == "User"
        assert group.activity[2].old_value is None
        assert group.activity[2].new_value == "dcallagh"
        assert group.activity[2].service == "LDAP"

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_add_or_remove_a_normal_group_members(self):
        user = data_setup.create_user()
        user2 = data_setup.create_user()
        group = data_setup.create_group()
        group.add_member(user)
        group.add_member(user2)
        session.flush()
        session.expire_all()
        assert user in group.users
        assert user2 in group.users
        group.remove_member(user2)
        session.flush()
        session.expire_all()
        assert user2 not in group.users

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_check_group_users_in_a_normal_group(self):
        user = data_setup.create_user()
        group = data_setup.create_group()
        group.add_member(user)
        session.flush()
        session.expire_all()
        assert user in group.users

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_check_group_users_in_an_inverted_group(self):
        group = data_setup.create_group(membership_type=GroupMembershipType.inverted)
        user = data_setup.create_user()
        user2 = data_setup.create_user()
        group.exclude_user(user2)
        session.flush()
        session.expire_all()
        assert user in group.users
        assert user2 not in group.users


class TestTaskType:
    # https://bugzilla.redhat.com/show_bug.cgi?id=816553
    def test_lazy_create_does_not_cause_duplicates(self):
        first = TaskType.lazy_create(type="CookieMonster")
        second = TaskType.lazy_create(type="CookieMonster")
        assert first is second
        assert TaskType.query.filter_by(type="CookieMonster").count() == 1


class TestRecipeSet:
    # https://bugzilla.redhat.com/show_bug.cgi?id=853351
    def test_comments_in_xml(self, distro_tree):
        job = data_setup.create_completed_job(distro_tree=distro_tree)
        recipeset = job.recipesets[0]
        commenter = data_setup.create_user(user_name="cpscott")
        recipeset.comments.append(
            RecipeSetComment(
                user=commenter,
                created=datetime.datetime(2015, 11, 13, 11, 54, 26),
                comment="is free",
            )
        )
        xml = lxml.etree.tostring(recipeset.to_xml(clone=False), encoding=str)
        assert (
            "<comments>"
            '<comment user="cpscott" created="2015-11-13 11:54:26">'
            "is free"
            "</comment>"
            "</comments>"
            "</recipeSet>" in xml
        )


class TestRecipe:
    def test_roles_to_xml(self, lab_controller):
        dt = data_setup.create_distro_tree()
        systems = [
            data_setup.create_system(fqdn="server.roles-to-xml", lab_controller=lab_controller),
            data_setup.create_system(fqdn="clientone.roles-to-xml", lab_controller=lab_controller),
            data_setup.create_system(fqdn="clienttwo.roles-to-xml", lab_controller=lab_controller),
        ]
        job = data_setup.create_job_for_recipes(
            [
                data_setup.create_recipe(distro_tree=dt, role="SERVER"),
                data_setup.create_recipe(distro_tree=dt, role="CLIENTONE"),
                data_setup.create_recipe(distro_tree=dt, role="CLIENTTWO"),
            ]
        )
        for i in range(3):
            data_setup.mark_recipe_running(job.recipesets[0].recipes[i], system=systems[i])
        xml = lxml.etree.tostring(job.recipesets[0].recipes[0].to_xml(clone=False), encoding=str)
        assert (
            "<roles>"
            '<role value="CLIENTONE"><system value="clientone.roles-to-xml"/></role>'
            '<role value="CLIENTTWO"><system value="clienttwo.roles-to-xml"/></role>'
            '<role value="SERVER"><system value="server.roles-to-xml"/></role>'
            "</roles>" in xml
        ), xml

    def test_installation_in_xml(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        data_setup.create_job_for_recipes([recipe])
        data_setup.mark_recipe_complete(recipe)
        root = recipe.to_xml(clone=False)
        installation = root.find("recipeSet/recipe/installation")
        assert re.search(
            r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", installation.get("install_started")
        )
        assert re.search(
            r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", installation.get("install_finished")
        )
        assert re.search(
            r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", installation.get("postinstall_finished")
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=999056
    def test_empty_params_element_is_not_added_to_xml(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        data_setup.create_job_for_recipes([recipe])
        recipe.tasks[0].params = []
        root = recipe.to_xml(clone=True)
        task = root.find("recipeSet/recipe/task")
        assert len(task) == 0, "<task/> should have no children"

    # https://bugzilla.redhat.com/show_bug.cgi?id=851354
    def test_hostrequires_force_clone_success(self, distro_tree):
        system = data_setup.create_system()
        system.status = SystemStatus.broken
        job = data_setup.create_job(distro_tree=distro_tree)

        host_requires = '<hostRequires force="{0}"/>'
        job.recipesets[0].recipes[0]._host_requires = host_requires.format(system.fqdn)
        xml = lxml.etree.tostring(job.recipesets[0].recipes[0].to_xml(clone=True), encoding=str)
        assert host_requires.format(system.fqdn) in xml

    def test_recipe_reservesys_clone(self, distro_tree):
        system = data_setup.create_system()
        system.status = SystemStatus.broken
        job = data_setup.create_job(distro_tree=distro_tree)
        recipe1 = data_setup.create_recipe(
            distro_tree,
            task_list=[data_setup.get_task("/distribution/check-install")] * 2,
            reservesys=True,
        )
        recipe2 = data_setup.create_recipe(
            distro_tree,
            task_list=[data_setup.get_task("/distribution/check-install")] * 2,
            reservesys=True,
            reservesys_duration=3600,
        )
        job = data_setup.create_job_for_recipes([recipe1, recipe2])
        xml = lxml.etree.tostring(job.recipesets[0].recipes[0].to_xml(clone=True), encoding=str)
        reservation_string = (
            '<task name="/distribution/check-install" role="STANDALONE"/>'
            '<task name="/distribution/check-install" role="STANDALONE"/>'
            '<reservesys duration="86400" when="always"/>'
        )
        assert reservation_string in xml
        xml = lxml.etree.tostring(job.recipesets[0].recipes[1].to_xml(clone=True), encoding=str)
        reservation_string = (
            '<task name="/distribution/check-install" role="STANDALONE"/>'
            '<task name="/distribution/check-install" role="STANDALONE"/>'
            '<reservesys duration="3600" when="always"/>'
        )
        assert reservation_string in xml

    # https://bugzilla.redhat.com/show_bug.cgi?id=1240809
    def test_get_all_logs(self, distro_tree):
        job = data_setup.create_completed_job(distro_tree=distro_tree, server_log=True)
        all_logs = job.recipesets[0].recipes[0].all_logs()
        assert (
            next(all_logs).absolute_url
            == "http://dummy-archive-server/beaker/recipe_path/dummy.txt"
        )
        assert next(all_logs).absolute_url == "http://dummy-archive-server/beaker/tasks/dummy.txt"
        assert next(all_logs).absolute_url == "http://dummy-archive-server/beaker/result.txt"

    # https://bugzilla.redhat.com/show_bug.cgi?id=915319
    def test_logs_appear_in_results_xml(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        data_setup.create_job_for_recipes([recipe])
        recipe.logs = [LogRecipe(path="asdf", filename="log.txt")]
        root = recipe.to_xml(clone=False)
        logs = root.findall("recipeSet/recipe/logs/log")
        assert logs[0].get("name") == "asdf/log.txt"
        assert (
            urllib.parse.urljoin(logs[0].base, logs[0].get("href"))
            == get_server_base() + "recipes/%s/logs/asdf/log.txt" % recipe.id
        )

    def test_clear_candidate_systems(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        data_setup.create_job_for_recipes([recipe])
        recipe.systems = [data_setup.create_system()]
        session.flush()
        recipe.clear_candidate_systems()
        assert recipe.systems == []


class TestCheckDynamicVirt:
    @pytest.fixture(autouse=True)
    def setup(self, rollback):
        with session.begin():
            self.user = data_setup.create_user()
            self.user.openstack_trust_id = "dummpy_openstack_trust_id_%s" % self.user

    def assertVirtPossible(self, recipe, msg):
        assert recipe.check_virtualisability() == RecipeVirtStatus.possible, msg

    def assertVirtPrecluded(self, recipe, msg):
        assert recipe.check_virtualisability() == RecipeVirtStatus.precluded, msg

    # Virtualisation checks added due to https://bugzilla.redhat.com/show_bug.cgi?id=902659
    def test_virt_precluded_guest_recipes(self):
        for arch in ["i386", "x86_64"]:
            dt = data_setup.create_distro_tree(arch=arch)
            job = data_setup.create_job(num_guestrecipes=1, distro_tree=dt, owner=self.user)
            recipe = job.recipesets[0].recipes[0]
            self.assertVirtPrecluded(recipe, "Guest recipe did not preclude virt")

    def test_virt_precluded_multihost(self):
        for arch in ["i386", "x86_64"]:
            dt = data_setup.create_distro_tree(arch=arch)
            recipe1 = data_setup.create_recipe(dt)
            recipe2 = data_setup.create_recipe(dt)
            data_setup.create_job_for_recipes([recipe1, recipe2], owner=self.user)
            self.assertVirtPrecluded(recipe1, "Multihost recipeset did not preclude virt")
            self.assertVirtPrecluded(recipe2, "Multihost recipeset did not preclude virt")

    def test_virt_precluded_host_requires(self):
        for arch in ["i386", "x86_64"]:
            dt = data_setup.create_distro_tree(arch=arch)
            recipe = data_setup.create_recipe(dt)
            recipe.set_host_requires(
                HostRequires("""
                <hostRequires>
                    <system_type op="=" value="Prototype" />
                </hostRequires>
            """)
            )
            data_setup.create_job_for_recipes([recipe], owner=self.user)
            self.assertVirtPrecluded(recipe, "Host requires did not preclude virt")

    def test_hypervisor_hostrequires_precludes_virt(self):
        recipe = data_setup.create_recipe(arch="x86_64")
        recipe.set_host_requires(
            HostRequires("""
            <hostRequires>
                <hypervisor value="" />
            </hostRequires>
        """)
        )
        data_setup.create_job_for_recipes([recipe], owner=self.user)
        self.assertVirtPrecluded(recipe, "<hypervisor/> did not preclude virt")

    # Additional virt check due to https://bugzilla.redhat.com/show_bug.cgi?id=907307
    def test_virt_possible_arch(self):
        for arch in ["i386", "x86_64"]:
            dt = data_setup.create_distro_tree(arch=arch)
            recipe = data_setup.create_recipe(dt)
            data_setup.create_job_for_recipes([recipe], owner=self.user)
            self.assertVirtPossible(recipe, "virt precluded for %s" % arch)

    def test_virt_precluded_unsupported_arch(self):
        for arch in ["ppc", "ppc64", "s390", "s390x"]:
            dt = data_setup.create_distro_tree(arch=arch)
            recipe = data_setup.create_recipe(dt)
            data_setup.create_job_for_recipes([recipe], owner=self.user)
            msg = "%s did not preclude virt" % arch
            self.assertVirtPrecluded(recipe, msg)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1136144
    def test_hostRequires_force_precludes_virt(self, distro_tree):
        recipe = data_setup.create_recipe(distro_tree)
        recipe.set_host_requires(HostRequires.for_system("somesystem.example.invalid"))
        data_setup.create_job_for_recipes([recipe], owner=self.user)
        self.assertVirtPrecluded(recipe, 'force="" should preclude virt')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1563072
    def test_recipe_with_invalid_custom_distro_should_not_provision(self):
        recipe = data_setup.create_recipe(custom_distro=True)
        # iPXE can only deal with HTTP or FTP URLs
        recipe.installation.tree_url = "nfs://my.custom.distro.test/os/"
        user = data_setup.create_user()
        user.openstack_trust_id = "dummpy_openstack_trust_id_%s" % user
        data_setup.create_job_for_recipes([recipe], owner=user)
        self.assertVirtPrecluded(recipe, "NFS is an invalid URL")


class TestMachineRecipe:
    def _create_demo_recipes(self, arch, num_recipes, whiteboard):
        dt = data_setup.create_distro_tree(arch=arch)
        recipes = [data_setup.create_recipe(dt, whiteboard=whiteboard) for i in range(num_recipes)]
        data_setup.create_job_for_recipes(recipes)
        session.flush()
        return recipes

    def _create_recipe_with_custom_distro(self):
        recipe = data_setup.create_recipe(custom_distro=True)
        data_setup.create_job_for_recipes([recipe])
        session.flush()
        return recipe

    def _advance_recipe_states(self, recipes):
        # Advance some of the recipes through their state machine
        recipes[3].abort()
        for i in range(3):
            recipes[i].process()
        for i in range(2):
            recipes[i].queue()
        recipes[0].schedule()
        recipes[0].recipeset.job.update_status()
        return {
            "new": len(recipes) - 4,
            "processed": 1,
            "queued": 1,
            "scheduled": 1,
            "waiting": 0,
            "installing": 0,
            "running": 0,
            "reserved": 0,
        }

    def test_get_queue_stats(self):
        expected_stats = {
            "new": 0,
            "processed": 0,
            "queued": 0,
            "scheduled": 0,
            "waiting": 0,
            "running": 0,
            "installing": 0,
            "reserved": 0,
        }
        whiteboard = "test_get_queue_stats"

        def _get_queue_stats():
            cls = MachineRecipe
            return cls.get_queue_stats(cls.query.filter(cls.whiteboard == whiteboard))

        # Add some recipes
        recipes = self._create_demo_recipes("x86_64", 5, whiteboard)
        expected_stats["new"] = len(recipes)
        assert _get_queue_stats() == expected_stats
        # Advance recipe states
        expected_stats = self._advance_recipe_states(recipes)
        assert _get_queue_stats() == expected_stats

    def test_get_queue_stats_by_arch(self):
        expected_arches = ["s390x", "x86_64", "ppc"]
        default_stats = {
            "new": 0,
            "processed": 0,
            "queued": 0,
            "scheduled": 0,
            "waiting": 0,
            "installing": 0,
            "running": 0,
            "reserved": 0,
        }

        expected_stats = {arch: default_stats.copy() for arch in expected_arches}
        whiteboard = "test_get_queue_stats_by_arch"

        def _get_queue_stats():
            cls = MachineRecipe
            return cls.get_queue_stats_by_group(
                Arch.arch,
                cls.query.filter(cls.whiteboard == whiteboard).join(DistroTree).join(Arch),
            )

        def _check_queue_stats(expected_stats):
            stats = _get_queue_stats()
            for arch in expected_arches:
                assert stats[arch] == expected_stats[arch]

        # Add some recipes
        s390x = self._create_demo_recipes("s390x", 2, whiteboard)
        expected_stats["s390x"]["new"] = len(s390x)
        ppc = self._create_demo_recipes("ppc", 3, whiteboard)
        expected_stats["ppc"]["new"] = len(ppc)
        x86_64 = self._create_demo_recipes("x86_64", 5, whiteboard)
        expected_stats["x86_64"]["new"] = len(x86_64)
        # Check we get the expected answers
        _check_queue_stats(expected_stats)
        # Advance x86_64 recipe states
        expected_stats["x86_64"] = self._advance_recipe_states(x86_64)
        # Check we get the expected answers
        _check_queue_stats(expected_stats)

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_custom_distro_xml(self):
        recipe = self._create_recipe_with_custom_distro()
        xml = recipe.to_xml()
        assert xml.find("recipeSet/recipe").get("distro") == "MyAwesomeLinux1.0"
        assert xml.find("recipeSet/recipe").get("arch") == "i386"
        assert xml.find("recipeSet/recipe").get("family") == "DansAwesomeLinux6"
        assert xml.find("recipeSet/recipe").get("variant") == "Server"
        assert (
            xml.find("recipeSet/recipe/distro/tree").get("url")
            == "ftp://dummylab.example.com/distros/MyAwesomeLinux1/"
        )
        assert xml.find("recipeSet/recipe/distro/initrd").get("url") == "pxeboot/initrd"
        assert xml.find("recipeSet/recipe/distro/kernel").get("url") == "pxeboot/vmlinuz"
        assert xml.find("recipeSet/recipe/distro/arch").get("value") == "i386"
        assert xml.find("recipeSet/recipe/distro/variant").get("value") == "Server"
        assert xml.find("recipeSet/recipe/distro/name").get("value") == "MyAwesomeLinux1.0"
        assert xml.find("recipeSet/recipe/distro/osversion").get("major") == "DansAwesomeLinux6"
        assert xml.find("recipeSet/recipe/distro/osversion").get("minor") == "0"


class TestGuestRecipe:
    def test_locations(self, lab_controller):
        distro_tree = data_setup.create_distro_tree(
            lab_controllers=[lab_controller],
            urls=["nfs://something:/somewhere", "http://something/somewhere"],
        )
        job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            system=data_setup.create_system(lab_controller=lab_controller),
            num_guestrecipes=1,
        )
        guest_recipe = job.recipesets[0].recipes[0].guests[0]
        session.flush()

        guestxml = guest_recipe.to_xml()
        assert (
            guestxml.find("recipeSet/recipe/guestrecipe").get("location")
            == "nfs://something:/somewhere"
        )
        assert (
            guestxml.find("recipeSet/recipe/guestrecipe").get("nfs_location")
            == "nfs://something:/somewhere"
        )
        assert (
            guestxml.find("recipeSet/recipe/guestrecipe").get("http_location")
            == "http://something/somewhere"
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1410089
    def test_location_attribute_obeys_method(self, lab_controller):
        distro_tree = data_setup.create_distro_tree(
            lab_controllers=[lab_controller],
            urls=[
                "nfs://something:/somewhere",
                "http://something/somewhere",
                "ftp://something/somewhere",
            ],
        )
        job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            system=data_setup.create_system(lab_controller=lab_controller),
            num_guestrecipes=1,
            ks_meta="method=ftp",
        )
        guest_recipe = job.recipesets[0].recipes[0].guests[0]
        root = guest_recipe.to_xml(clone=False)
        expected_location = "ftp://something/somewhere"
        location = root.find("recipeSet/recipe/guestrecipe").get("location")
        assert location == expected_location
        # The point is that it must match the url command in the kickstart.
        assert (
            guest_recipe.installation.rendered_kickstart.kickstart.splitlines()[0]
            == "url --url=%s" % expected_location
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1568238
    def test_location_for_pre_beaker_25_recipes(self, lab_controller):
        distro_tree = data_setup.create_distro_tree(
            lab_controllers=[lab_controller],
            urls=[
                "nfs://something:/somewhere",
                "http://something/somewhere",
                "ftp://something/somewhere",
            ],
        )
        job = data_setup.create_completed_job(
            distro_tree=distro_tree,
            lab_controller=lab_controller,
            num_guestrecipes=1,
            ks_meta="method=ftp",
        )
        guest_recipe = job.recipesets[0].recipes[0].guests[0]
        # Guest recipes prior to Beaker 25 will have a recipe.installation row
        # but missing values for the newer columns.
        guest_recipe.installation.tree_url = None
        guest_recipe.installation.initrd_path = None
        guest_recipe.installation.kernel_path = None
        guest_recipe.installation.distro_name = None
        guest_recipe.installation.osmajor = None
        guest_recipe.installation.osminor = None
        guest_recipe.installation.variant = None
        guest_recipe.installation.arch = None

        root = guest_recipe.to_xml(clone=False)
        expected_location = "ftp://something/somewhere"
        location = root.find("recipeSet/recipe/guestrecipe").get("location")
        assert location == expected_location

    # https://bugzilla.redhat.com/show_bug.cgi?id=691666
    def test_guestname(self, distro_tree):
        job_1 = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        guest_recipe_1 = job_1.recipesets[0].recipes[0].guests[0]
        job_2 = data_setup.create_job(
            distro_tree=distro_tree, num_guestrecipes=1, guestname="blueguest"
        )
        guest_recipe_2 = job_2.recipesets[0].recipes[0].guests[0]
        session.flush()

        guestxml_1 = guest_recipe_1.to_xml()
        guestxml_2 = guest_recipe_2.to_xml()
        assert guestxml_1.find("recipeSet/recipe/guestrecipe").get("guestname") == ""
        assert guestxml_2.find("recipeSet/recipe/guestrecipe").get("guestname") == "blueguest"


class TestMACAddressAllocation:
    def test_lowest_free_mac_none_in_use(self):
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:00")

    def test_lowest_free_mac_one_in_use(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        data_setup.mark_job_running(job)
        assert job.recipesets[0].recipes[0].guests[0].resource.mac_address == netaddr.EUI(
            "52:54:00:00:00:00"
        )
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:01")

    def test_lowest_free_mac_gap_at_start(self, distro_tree):
        first_job = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        data_setup.mark_job_running(first_job)
        assert first_job.recipesets[0].recipes[0].guests[0].resource.mac_address == netaddr.EUI(
            "52:54:00:00:00:00"
        )
        second_job = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        data_setup.mark_job_running(second_job)
        assert second_job.recipesets[0].recipes[0].guests[0].resource.mac_address == netaddr.EUI(
            "52:54:00:00:00:01"
        )
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:02")
        first_job.cancel()
        first_job.update_status()
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:00")

    # https://bugzilla.redhat.com/show_bug.cgi?id=903893#c12
    def test_guestrecipe_complete_but_recipeset_incomplete(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        data_setup.mark_job_running(job)
        assert job.recipesets[0].recipes[0].guests[0].resource.mac_address == netaddr.EUI(
            "52:54:00:00:00:00"
        )
        data_setup.mark_recipe_complete(job.recipesets[0].recipes[0].guests[0], only=True)
        # host recipe may still be running reservesys or some other task,
        # even after the guest recipe is finished...
        assert job.recipesets[0].recipes[0].status == TaskStatus.running
        assert job.recipesets[0].status == TaskStatus.running
        # ... so we mustn't re-use the MAC address yet
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:01")

    # https://bugzilla.redhat.com/show_bug.cgi?id=912159
    def test_in_use_below_base_address(self, distro_tree):
        job = data_setup.create_job(distro_tree=distro_tree, num_guestrecipes=1)
        data_setup.mark_job_running(job)
        # This can happen if the base address was previously set to a lower
        # value, and a guest recipe from then is still running.
        job.recipesets[0].recipes[0].guests[0].resource.mac_address = netaddr.EUI(
            "52:53:FF:00:00:00"
        )
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:00")
        job.cancel()
        job.update_status()
        assert RecipeResource._lowest_free_mac() == netaddr.EUI("52:54:00:00:00:00")


_raise_counter = 0


class TestLogRecipe:
    @pytest.fixture(autouse=True)
    def setup(self, rollback, distro_tree):
        self.recipe = data_setup.create_recipe(distro_tree)
        self.recipe.logs[:] = []
        data_setup.create_job_for_recipes([self.recipe])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1014875
    def test_lazy_create_can_deal_with_deadlocks(self):
        global _raise_counter
        _max_valid_attempts = 6
        orig_conditional_insert = model.base.conditional_insert

        def _raise_deadlock_exception(raise_this_many=0):

            global _raise_counter
            _raise_counter = 0

            def inner(*args, **kwargs):
                global _raise_counter
                if _raise_counter < raise_this_many:
                    _raise_counter += 1
                    raise OperationalError(
                        "statement", {}, Exception("(OperationalError) (1213, blahlbha")
                    )
                model.base.conditional_insert = orig_conditional_insert
                return model.base.conditional_insert(*args, **kwargs)

            return inner

        try:
            # This should raise 3 times and then just work
            model.base.conditional_insert = _raise_deadlock_exception(3)
            lr1 = LogRecipe.lazy_create(path="/", filename="dummy.log", recipe_id=self.recipe.id)
            assert _raise_counter == 3
            assert lr1.id

            # We should have no deadlock exception now
            _raise_counter = 0
            model.base.conditional_insert = _raise_deadlock_exception(0)
            lr2 = LogRecipe.lazy_create(path="/", filename="dummy2.log", recipe_id=self.recipe.id)
            assert _raise_counter == 0
            assert lr2.id

            # We should exhaust our max number of attempts.
            _raise_counter = 0
            model.base.conditional_insert = _raise_deadlock_exception(_max_valid_attempts + 1)
            try:
                LogRecipe.lazy_create(path="/", filename="dummy3.log", recipe_id=self.recipe.id)
                pytest.fail("We should only allow %s attempts" % _max_valid_attempts)
            except OperationalError as e:
                if "(OperationalError) (1213, blahlbha" not in str(e):
                    raise
            assert _raise_counter == _max_valid_attempts
        finally:
            model.base.conditional_insert = orig_conditional_insert

    def test_lazy_create_can_deal_with_deadlocks_reported_as_1467(self):
        errors = [
            OperationalError(
                "statement",
                {},
                Exception("(OperationalError) (1467, Failed to read auto-increment value"),
            )
        ]
        conditional_insert = model.base.conditional_insert

        def insert(*args):
            if errors:
                raise errors.pop()
            return conditional_insert(*args)

        with patch.object(model.base, "conditional_insert", insert):
            log = LogRecipe.lazy_create(path="/", filename="dummy.log", recipe_id=self.recipe.id)
        assert errors == []
        assert log.id

    # https://bugzilla.redhat.com/show_bug.cgi?id=865265
    def test_path_is_normalized(self):
        lr1 = LogRecipe.lazy_create(path="/", filename="dummy.log", recipe_id=self.recipe.id)
        lr2 = LogRecipe.lazy_create(path="", filename="dummy.log", recipe_id=self.recipe.id)
        assert lr1 is lr2, (lr1, lr2)


class TestTaskPackage:
    # https://bugzilla.redhat.com/show_bug.cgi?id=816553
    def test_lazy_create_does_not_cause_duplicates(self):
        first = TaskPackage.lazy_create(package="beaker")
        second = TaskPackage.lazy_create(package="beaker")
        assert first is second
        assert TaskPackage.query.filter_by(package="beaker").count() == 1


class TestDeviceClass:
    # https://bugzilla.redhat.com/show_bug.cgi?id=816553
    def test_lazy_create_does_not_cause_duplicates(self):
        first = DeviceClass.lazy_create(device_class="washing_machine")
        second = DeviceClass.lazy_create(device_class="washing_machine")
        assert first is second
        assert DeviceClass.query.filter_by(device_class="washing_machine").count() == 1


class TestDevice:
    # https://bugzilla.redhat.com/show_bug.cgi?id=816553
    def test_lazy_create_does_not_cause_duplicates(self):
        device_class = DeviceClass.lazy_create(device_class="NETWORK")
        params = {
            "device_class_id": device_class.id,
            "vendor_id": "8086",
            "device_id": "1111",
            "subsys_vendor_id": "8086",
            "subsys_device_id": "1111",
            "bus": "pci",
            "driver": "e1000",
            "description": "lol",
        }
        first = Device.lazy_create(**params)
        second = Device.lazy_create(**params)
        assert first is second
        assert Device.query.filter_by(**params).count() == 1


class TestTask:
    def test_schema_in_task_details_xml_output(self):
        schema_doc = lxml.etree.parse(
            files("bkr.common").joinpath("schema/beaker-task.rng").open("rb")
        )
        schema = lxml.etree.RelaxNG(schema_doc)

        vals = [None, True, False]

        for destructive, nda in [(_, __) for _ in vals for __ in vals]:
            task = data_setup.create_task()
            task.destructive = destructive
            task.nda = nda
            session.flush()

            doc = lxml.etree.fromstring(task.to_xml())
            assert schema.validate(doc) is True

    # https://bugzilla.redhat.com/show_bug.cgi?id=915549
    def test_duplicate_task(self):

        data_setup.create_task(name="Task1")
        session.flush()
        with pytest.raises(IntegrityError):
            data_setup.create_task(name="Task1")
            session.flush()

    def test_compatible_with_osmajor_obeys_excluded_releases(self):
        rhel6 = OSMajor.lazy_create(osmajor="RedHatEnterpriseLinux6")
        incompatible_task = data_setup.create_task(exclude_osmajors=["RedHatEnterpriseLinux6"])
        compatible_task = data_setup.create_task(
            exclude_osmajors=["RedHatEnterpriseLinuxServer5", "RedHatEnterpriseLinuxClient5"]
        )
        session.flush()
        filtered = Task.query.filter(Task.compatible_with_osmajor(rhel6)).all()
        assert incompatible_task not in filtered
        assert compatible_task in filtered

    # https://bugzilla.redhat.com/show_bug.cgi?id=800455
    def test_compatible_with_osmajor_obeys_exclusive_releases(self):
        rhel6 = OSMajor.lazy_create(osmajor="RedHatEnterpriseLinux6")
        compatible_task = data_setup.create_task(exclusive_osmajors=["RedHatEnterpriseLinux6"])
        incompatible_task = data_setup.create_task(
            exclusive_osmajors=["RedHatEnterpriseLinuxServer5", "RedHatEnterpriseLinuxClient5"]
        )
        session.flush()
        filtered = Task.query.filter(Task.compatible_with_osmajor(rhel6)).all()
        assert compatible_task in filtered
        assert incompatible_task not in filtered


class TestTaskLibrary:
    @pytest.fixture(autouse=True)
    def setup(self, rollback, monkeypatch, tmp_path):
        monkeypatch.setitem(app.config, "basepath.rpms", str(tmp_path))
        self.task_rpm_name_new = "tmp-distribution-beaker-task_test-2.1-0.noarch.rpm"
        self.task_rpm_name_old = "tmp-distribution-beaker-task_test-1.1-0.noarch.rpm"
        self.task_rpm_new = str(
            files("bkr.inttest.server").joinpath("task-rpms/" + self.task_rpm_name_new)
        )
        self.task_rpm_old = str(
            files("bkr.inttest.server").joinpath("task-rpms/" + self.task_rpm_name_old)
        )

    def query_task_repo(self, task_name):
        packages = RepositoryReader(config.get("basepath.rpms")).iter_packages()
        return [
            "%s-%s" % (package.version, package.release)
            for package in packages
            if package.name == task_name
        ]

    def write_data_file(self, rpm):
        rpm_data = open(rpm, "rb")

        def write_data(f):
            f.write(rpm_data.read())

        return write_data

    # https://bugzilla.redhat.com/show_bug.cgi?id=1044934
    def test_downgrade_task(self):

        # first add a "newer" task
        Task.update_task(self.task_rpm_name_new, self.write_data_file(self.task_rpm_new))
        # Downgrade now
        Task.update_task(self.task_rpm_name_old, self.write_data_file(self.task_rpm_old))

        # query the task repo and check the version and release
        results = self.query_task_repo("tmp-distribution-beaker-task_test")
        assert len(results) == 1
        assert results[0] == "1.1-0"

    def test_upgrade_task(self):

        Task.update_task(self.task_rpm_name_old, self.write_data_file(self.task_rpm_old))
        Task.update_task(self.task_rpm_name_new, self.write_data_file(self.task_rpm_new))

        # query the task repo and check the version and release
        vr_list = self.query_task_repo("tmp-distribution-beaker-task_test")
        assert len(vr_list) == 2
        assert "1.1-0" in vr_list
        assert "2.1-0" in vr_list


class TestRecipeTask:
    @pytest.fixture(autouse=True)
    def setup(self, rollback, distro_tree):
        recipe = data_setup.create_recipe(distro_tree, task_name="/distribution/check-install")
        data_setup.create_job_for_recipes([recipe])
        data_setup.mark_recipe_running(recipe)
        self.recipetask = recipe.tasks[0]

    def test_version_in_xml(self):
        self.recipetask.version = "1.2-3"
        root = self.recipetask.to_xml(clone=False)
        assert root.get("version") == "1.2-3"

    # https://bugzilla.redhat.com/show_bug.cgi?id=1303023
    def test_results_in_xml(self):
        self.recipetask.pass_("/start", 0, "Install Started")
        self.recipetask.fail("/", 0, "(Fail)")
        root = self.recipetask.to_xml(clone=False)
        results = root.find("results").findall("result")
        assert results[0].get("path") == "/start"
        assert results[0].get("score") == "0"
        assert results[0].get("result") == "Pass"
        assert results[0].text == "Install Started"
        assert results[1].get("path") == "/"
        assert results[1].get("score") == "0"
        assert results[1].get("result") == "Fail"
        assert results[1].text == "(Fail)"

    # https://bugzilla.redhat.com/show_bug.cgi?id=915319
    def test_logs_appear_in_results_xml(self):
        self.recipetask.logs.append(LogRecipeTask(path="asdf", filename="log.txt"))
        root = self.recipetask.to_xml(clone=False)
        logs = root.find("logs").findall("log")
        assert logs[0].get("name") == "asdf/log.txt"
        assert urllib.parse.urljoin(
            logs[0].base, logs[0].get("href")
        ) == get_server_base() + "recipes/%s/tasks/%s/logs/asdf/log.txt" % (
            self.recipetask.recipe.id,
            self.recipetask.id,
        )


class TestRecipeTaskResult:
    @pytest.fixture(autouse=True)
    def setup(self, rollback, distro_tree):
        self.job = data_setup.create_running_job(distro_tree=distro_tree)
        self.recipe = self.job.recipesets[0].recipes[0]
        self.recipe_task = self.recipe.tasks[0]

    # https://bugzilla.redhat.com/show_bug.cgi?id=1586049
    def test_coerces_string_for_score(self):
        task = data_setup.get_task("/distribution/check-install")
        rt = RecipeTask.from_task(task)
        rt.recipe_id = self.recipe.id
        rt._result(TaskResult.pass_, path=".", score="", summary="empty string")
        rt._result(TaskResult.pass_, path=".", score="123foo", summary="numbered string")
        rt._result(TaskResult.pass_, path=".", score="/foo/bar", summary="path")
        rt._result(TaskResult.pass_, path=".", score="8.88", summary="truncated")
        rt._result(TaskResult.pass_, path=".", score="8.8.8", summary="invalid decimal")
        rt._result(TaskResult.pass_, path=".", score="-1", summary="negative")
        rt._result(TaskResult.pass_, path=".", score="10", summary="correct")
        session.flush()

        session.refresh(rt)
        expected = [
            ("empty string", Decimal(0)),
            ("numbered string", Decimal(123)),
            ("path", Decimal(0)),
            ("truncated", Decimal(9)),
            ("invalid decimal", Decimal(9)),
            ("negative", Decimal(-1)),
            ("correct", Decimal(10)),
        ]
        assert expected == [(x.log, x.score) for x in rt.results]

    # https://bugzilla.redhat.com/show_bug.cgi?id=1600281
    def test_caps_very_large_score(self):
        self.recipe_task.pass_(
            path="/distribution/kernelinstall/Sysinfo", score="12345678900", summary=None
        )
        session.refresh(self.recipe_task)
        assert self.recipe_task.results[0].score == 9999999999

    # https://bugzilla.redhat.com/show_bug.cgi?id=915319
    def test_logs_appear_in_results_xml(self):
        rtr_id = self.recipe_task.pass_(path=".", score=None, summary=None)
        rtr = session.get_one(RecipeTaskResult, rtr_id)
        rtr.logs = [LogRecipeTaskResult(path="asdf", filename="log.txt")]
        root = rtr.to_xml(clone=False)
        logs = root.find("logs").findall("log")
        assert logs[0].get("name") == "asdf/log.txt"
        assert urllib.parse.urljoin(
            logs[0].base, logs[0].get("href")
        ) == get_server_base() + "recipes/%s/tasks/%s/results/%s/logs/asdf/log.txt" % (
            self.recipe.id,
            self.recipe_task.id,
            rtr.id,
        )


@pytest.fixture
def inventory_distro_trees(rollback: None) -> dict[tuple[str, str], DistroTree]:
    with session.begin():
        lab_controller = data_setup.create_labcontroller()
        fedora_only = data_setup.create_labcontroller()
        unknown_distro_only = data_setup.create_labcontroller()
        return {
            (osmajor, arch): data_setup.create_distro_tree(
                osmajor=osmajor, arch=arch, distro_tags=tags, lab_controllers=[available_in]
            )
            for osmajor, arch, tags, available_in in [
                ("RedHatEnterpriseLinux9", "i386", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux9", "x86_64", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux10", "ppc64", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux10", "ppc64le", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux9", "s390x", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux9", "s390", ["RELEASED"], lab_controller),
                ("RedHatEnterpriseLinux10", "aarch64", None, lab_controller),
                ("Fedora45", "i386", ["RELEASED"], fedora_only),
                ("MyDistro", "x86_64", ["RELEASED"], unknown_distro_only),
            ]
        }


class TestSystemInventoryDistro:
    @pytest.mark.parametrize(
        ("system_arches", "osmajor", "arch"),
        [
            (["i386", "x86_64"], "RedHatEnterpriseLinux9", "x86_64"),
            (["i386"], "RedHatEnterpriseLinux9", "i386"),
            (["ppc64", "ppc64le"], "RedHatEnterpriseLinux10", "ppc64"),
            (["ppc64le"], "RedHatEnterpriseLinux10", "ppc64le"),
            (["s390", "s390x"], "RedHatEnterpriseLinux9", "s390x"),
            (["s390"], "RedHatEnterpriseLinux9", "s390"),
            pytest.param(["aarch64"], "RedHatEnterpriseLinux10", "aarch64", id="no released tree"),
            pytest.param(["i386", "x86_64"], "Fedora45", "i386", id="only Fedora"),
            pytest.param(["i386", "x86_64"], "MyDistro", "x86_64", id="only an unknown distro"),
        ],
    )
    def test_distro_tree_for_inventory(self, inventory_distro_trees, system_arches, osmajor, arch):
        expected = inventory_distro_trees[osmajor, arch]
        with session.begin():
            system = data_setup.create_system(
                arch=system_arches,
                lab_controller=expected.lab_controller_assocs[0].lab_controller,
            )

        assert system.distro_tree_for_inventory() == expected
