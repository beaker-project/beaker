# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import crypt
import datetime
import logging
import time
import unittest
import xmlrpc.client

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.assertions import assert_datetime_within, assert_durations_not_overlapping
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server.database import session
from bkr.server.model import (
    Arch,
    ConfigItem,
    Cpu,
    Hypervisor,
    Key,
    Key_Value_Int,
    Key_Value_String,
    Provision,
    ReleaseAction,
    RenderedKickstart,
    SSHPubKey,
    System,
    SystemActivity,
    SystemStatus,
    User,
)


class ReserveSystemXmlRpcTest(XmlRpcTestCase):
    def test_cannot_reserve_when_not_logged_in(self):
        with session.begin():
            system = data_setup.create_system()
        server = self.get_server()
        try:
            server.systems.reserve(system.fqdn)
            self.fail("should raise")
        except Exception as e:
            self.assertTrue("Anonymous access denied" in e.faultString, e.faultString)

    def test_cannot_reserve_automated_system(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(owner=user, status="Automated", shared=True)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        try:
            server.systems.reserve(system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("Cannot manually reserve automated system", e.faultString)

    def test_cannot_reserve_system_in_use(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(owner=user, status=SystemStatus.manual, shared=True)
            system.user = User.by_user_name(data_setup.ADMIN_USER)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        try:
            server.systems.reserve(system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("already reserved", e.faultString)

    def test_reserve_system(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            self.assertTrue(system.user is None)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.reserve(system.fqdn)
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.user, user)
            self.assertEqual(system.reservations[0].type, "manual")
            self.assertEqual(system.reservations[0].user, user)
            self.assertTrue(system.reservations[0].finish_time is None)
            assert_durations_not_overlapping(system.reservations)
            reserved_activity = system.activity[-1]
            self.assertEqual(reserved_activity.action, "Reserved")
            self.assertEqual(reserved_activity.field_name, "User")
            self.assertEqual(reserved_activity.user, user)
            self.assertEqual(reserved_activity.new_value, user.user_name)
            self.assertEqual(reserved_activity.service, "XMLRPC")

    def test_double_reserve(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            self.assertTrue(system.user is None)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.reserve(system.fqdn)
        try:
            server.systems.reserve(system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertTrue("has already reserved system" in e.faultString)

    def test_reserve_via_external_service(self):
        with session.begin():
            service_group = data_setup.create_group(permissions=["proxy_auth"])
            service_user = data_setup.create_user(password="password")
            service_group.add_member(service_user)
            user = data_setup.create_user(password="notused")
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            self.assertTrue(system.user is None)
        server = self.get_server()
        server.auth.login_password(service_user.user_name, "password", user.user_name)
        server.systems.reserve(system.fqdn)
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.user, user)
            self.assertEqual(system.reservations[0].type, "manual")
            self.assertEqual(system.reservations[0].user, user)
            self.assertTrue(system.reservations[0].finish_time is None)
            assert_durations_not_overlapping(system.reservations)
            reserved_activity = system.activity[0]
            self.assertEqual(reserved_activity.action, "Reserved")
            self.assertEqual(reserved_activity.service, service_user.user_name)


class ReleaseSystemXmlRpcTest(XmlRpcTestCase):
    @with_transaction
    def setUp(self):
        self.lab_controller = data_setup.create_labcontroller()

    def test_cannot_release_when_not_logged_in(self):
        with session.begin():
            system = data_setup.create_system()
        server = self.get_server()
        try:
            server.systems.release(system.fqdn)
            self.fail("should raise")
        except Exception as e:
            self.assertTrue("Anonymous access denied" in e.faultString, e.faultString)

    def test_cannot_release_when_not_current_user(self):
        with session.begin():
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            user = data_setup.create_user(password="password")
            other_user = data_setup.create_user()
            system.reserve_manually(service="testdata", user=other_user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        try:
            server.systems.release(system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("cannot unreserve system", e.faultString)

    def test_release_system(self):
        with session.begin():
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            user = data_setup.create_user(password="password")
            system.reserve_manually(service="testdata", user=user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.release(system.fqdn)
        with session.begin():
            session.refresh(system)
            session.refresh(system.reservations[0])
            self.assertTrue(system.user is None)
            self.assertEqual(system.reservations[0].user, user)
            assert_datetime_within(
                system.reservations[0].finish_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=datetime.datetime.utcnow(),
            )
            assert_durations_not_overlapping(system.reservations)
            released_activity = system.activity[0]
            self.assertEqual(released_activity.action, "Returned")
            self.assertEqual(released_activity.field_name, "User")
            self.assertEqual(released_activity.user, user)
            self.assertEqual(released_activity.old_value, user.user_name)
            self.assertEqual(released_activity.new_value, "")
            self.assertEqual(released_activity.service, "XMLRPC")

    def test_double_release(self):
        with session.begin():
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            user = data_setup.create_user(password="password")
            system.reserve_manually(service="testdata", user=user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.release(system.fqdn)
        try:
            server.systems.release(system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertTrue("System %s is not currently reserved" % system.fqdn in e.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=820779
    def test_release_action_leaveon(self):
        with session.begin():
            system = data_setup.create_system(
                status=SystemStatus.manual, shared=True, lab_controller=self.lab_controller
            )
            system.release_action = ReleaseAction.leave_on
            user = data_setup.create_user(password="password")
            system.reserve_manually(service="testdata", user=user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.release(system.fqdn)
        with session.begin():
            session.expire(system)
            self.assertEqual(system.command_queue[0].action, "on")
            self.assertEqual(system.command_queue[1].action, "clear_netboot")

    # https://bugzilla.redhat.com/show_bug.cgi?id=820779
    def test_release_action_reprovision(self):
        with session.begin():
            system = data_setup.create_system(
                status=SystemStatus.manual, shared=True, lab_controller=self.lab_controller
            )
            system.release_action = ReleaseAction.reprovision
            system.reprovision_distro_tree = data_setup.create_distro_tree(osmajor="Fedora20")
            user = data_setup.create_user(password="password")
            system.reserve_manually(service="testdata", user=user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.release(system.fqdn)
        with session.begin():
            session.expire(system)
            self.assertEqual(system.command_queue[0].action, "on")
            self.assertEqual(system.command_queue[1].action, "off")
            self.assertEqual(system.command_queue[2].action, "configure_netboot")
            self.assertEqual(system.command_queue[3].action, "clear_logs")
            self.assertEqual(system.command_queue[4].action, "clear_netboot")

    # https://bugzilla.redhat.com/show_bug.cgi?id=837710
    def test_reprovision_failure(self):
        with session.begin():
            system = data_setup.create_system(
                status=SystemStatus.manual, shared=True, lab_controller=self.lab_controller
            )
            system.release_action = ReleaseAction.reprovision
            system.reprovision_distro_tree = data_setup.create_distro_tree(osmajor="BrokenDistro")
            # tree has no URLs so cannot actually be provisioned
            system.reprovision_distro_tree.lab_controller_assocs[:] = []
            user = data_setup.create_user(password="password")
            system.reserve_manually(service="testdata", user=user)
        server = self.get_server()
        server.auth.login_password(user.user_name, "password")
        server.systems.release(system.fqdn)
        with session.begin():
            session.expire(system)
            self.assertEqual(system.command_queue[0].action, "clear_netboot")
            self.assertTrue(system.user is None, system.user)


class SystemPowerXmlRpcTest(XmlRpcTestCase):
    @with_transaction
    def setUp(self):
        self.lab_controller = data_setup.create_labcontroller()
        self.server = self.get_server()

    def test_cannot_power_when_not_logged_in(self):
        try:
            self.server.systems.power("on", "fqdn")
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("Anonymous access denied", e.faultString)

    def test_cannot_power_without_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(shared=False)
        self.server.auth.login_password(user.user_name, "password")
        try:
            self.server.systems.power("on", system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("does not have permission to power system", e.faultString)

    def test_cannot_power_system_in_use(self):
        with session.begin():
            owner = data_setup.create_user(password="password")
            user = data_setup.create_user()
            system = data_setup.create_system(owner=owner)
            system.user = user
        self.server.auth.login_password(owner.user_name, "password")
        try:
            self.server.systems.power("on", system.fqdn)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("System is in use", e.faultString)
        with session.begin():
            self.assertEqual(system.command_queue, [])

    def check_power_action(self, action, command_actions):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system()
            data_setup.configure_system_power(system)
            system.lab_controller = self.lab_controller
            system.user = user
        self.server.auth.login_password(user.user_name, "password")
        self.server.systems.power(action, system.fqdn)
        with session.begin():
            for i, a in enumerate(command_actions):
                self.assertEqual(system.command_queue[i].action, a)

    def test_power_on(self):
        self.check_power_action("on", ["on"])

    def test_power_off(self):
        self.check_power_action("off", ["off"])

    def test_reboot(self):
        self.check_power_action("reboot", ["on", "off"])

    def test_can_force_powering_system_in_use(self):
        with session.begin():
            owner = data_setup.create_user(password="password")
            user = data_setup.create_user()
            system = data_setup.create_system(owner=owner)
            data_setup.configure_system_power(system)
            system.lab_controller = self.lab_controller
            system.user = user
        self.server.auth.login_password(owner.user_name, "password")
        self.server.systems.power("on", system.fqdn, False, True)
        with session.begin():
            self.assertEqual(system.command_queue[0].action, "on")

    def test_clear_netboot(self):
        with session.begin():
            owner = data_setup.create_user(password="password")
            system = data_setup.create_system(owner=owner)
            data_setup.configure_system_power(system)
            system.lab_controller = self.lab_controller
            system.user = None
        self.server.auth.login_password(owner.user_name, "password")
        self.server.systems.power("reboot", system.fqdn, True)
        with session.begin():
            self.assertEqual(system.command_queue[0].action, "on")
            self.assertEqual(system.command_queue[1].action, "off")
            self.assertEqual(system.command_queue[2].action, "clear_netboot")


class SystemProvisionXmlRpcTest(XmlRpcTestCase):
    @with_transaction
    def setUp(self):
        self.lab_controller = data_setup.create_labcontroller()
        self.distro_tree = data_setup.create_distro_tree(
            osmajor="Fedora20", arch="i386", lab_controllers=[self.lab_controller]
        )
        self.usable_system = data_setup.create_system(
            arch="i386",
            owner=User.by_user_name(data_setup.ADMIN_USER),
            status=SystemStatus.manual,
            shared=True,
        )
        data_setup.configure_system_power(
            self.usable_system,
            power_type="drac",
            address="nowhere.example.com",
            user="teh_powz0r",
            password="onoffonoff",
            power_id="asdf",
        )
        self.usable_system.lab_controller = self.lab_controller
        self.usable_system.user = data_setup.create_user(password="password")
        self.usable_system.provisions[self.distro_tree.arch] = Provision(
            arch=self.distro_tree.arch, kernel_options="ksdevice=eth0 console=ttyS0"
        )
        self.server = self.get_server()

    def test_cannot_provision_when_not_logged_in(self):
        try:
            self.server.systems.provision("fqdn", "distro")
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertTrue("Anonymous access denied" in e.faultString, e.faultString)

    def test_cannot_provision_automated_system(self):
        with session.begin():
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER), status="Automated", shared=True
            )
            user = data_setup.create_user(password="password")
        self.server.auth.login_password(user.user_name, "password")
        try:
            self.server.systems.provision(system.fqdn, "distro")
        except xmlrpc.client.Fault as e:
            self.assertIn("Reserve a system before provisioning", e.faultString)
        with session.begin():
            self.assertEqual(system.command_queue, [])

    def test_cannot_provision_system_in_use(self):
        with session.begin():
            system = data_setup.create_system(
                owner=User.by_user_name(data_setup.ADMIN_USER),
                status=SystemStatus.manual,
                shared=True,
            )
            user = data_setup.create_user(password="password")
            other_user = data_setup.create_user()
            system.user = other_user
        self.server.auth.login_password(user.user_name, "password")
        try:
            self.server.systems.provision(system.fqdn, "distro")
        except xmlrpc.client.Fault as e:
            self.assertTrue("Reserve a system before provisioning" in e.faultString)
        with session.begin():
            self.assertEqual(system.command_queue, [])

    def test_provision(self):
        kickstart = """
            %pre
            kickstart lol!
            do some stuff etc
            """
        system = self.usable_system
        self.server.auth.login_password(system.user.user_name, "password")
        self.server.systems.provision(
            system.fqdn, self.distro_tree.id, "method=nfs", "noapic", "noapic runlevel=3", kickstart
        )
        with session.begin():
            rendered_kickstart = system.installations[0].rendered_kickstart
            self.assertTrue(kickstart in rendered_kickstart.kickstart)
            self.assertEqual(system.installations[0].distro_tree, self.distro_tree)
            self.assertEqual(
                system.installations[0].kernel_options,
                "console=ttyS0 ks=%s ksdevice=eth0 netbootloader=pxelinux.0 noapic noverifyssl"
                % rendered_kickstart.link,
            )
            self.assertEqual(system.command_queue[0].action, "on")
            self.assertEqual(system.command_queue[1].action, "off")
            self.assertEqual(system.command_queue[2].action, "configure_netboot")
            self.assertEqual(system.command_queue[3].action, "clear_logs")

    def test_provision_without_reboot(self):
        system = self.usable_system
        self.server.auth.login_password(system.user.user_name, "password")
        self.server.systems.provision(
            system.fqdn, self.distro_tree.id, None, None, None, None, False
        )  # this last one is reboot=False
        with session.begin():
            self.assertEqual(system.command_queue[0].action, "configure_netboot")
            self.assertEqual(system.command_queue[1].action, "clear_logs")
            self.assertEqual(len(system.command_queue), 2, system.command_queue)

    def test_refuses_to_provision_distro_with_mismatched_arch(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(arch="x86_64")
        self.server.auth.login_password(self.usable_system.user.user_name, "password")
        try:
            self.server.systems.provision(self.usable_system.fqdn, distro_tree.id)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertTrue("cannot be provisioned on system" in e.faultString)
        with session.begin():
            self.assertEqual(self.usable_system.command_queue, [])

    def test_refuses_to_provision_distro_not_in_lc(self):
        with session.begin():
            self.distro_tree.lab_controller_assocs[:] = []
        self.server.auth.login_password(self.usable_system.user.user_name, "password")
        try:
            self.server.systems.provision(self.usable_system.fqdn, self.distro_tree.id)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("is not available in lab", e.faultString)
        with session.begin():
            self.assertEqual(self.usable_system.command_queue, [])

    def test_kernel_options_inherited_from_defaults(self):
        system = self.usable_system
        self.server.auth.login_password(system.user.user_name, "password")
        self.server.systems.provision(system.fqdn, self.distro_tree.id, None, "ksdevice=eth1")
        with session.begin():
            # console=ttyS0 comes from arch default, created in setUp()
            self.assertIn("console=ttyS0", system.installations[0].kernel_options)
            self.assertIn("ksdevice=eth1", system.installations[0].kernel_options)
            self.assertNotIn("ksdevice=eth0", system.installations[0].kernel_options)

    def test_provision_expired_user_root_password(self):
        system = self.usable_system
        user = system.user
        with session.begin():
            user.root_password = "gyfrinachol"
            user.rootpw_changed = datetime.datetime.utcnow() - datetime.timedelta(days=99)
            ConfigItem.by_name("root_password_validity").set(
                90, user=User.by_user_name(data_setup.ADMIN_USER)
            )
        self.server.auth.login_password(user.user_name, "password")
        try:
            self.server.systems.provision(system.fqdn, self.distro_tree.id)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertTrue("root password has expired" in e.faultString, e.faultString)
        with session.begin():
            self.assertEqual(system.command_queue, [])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1067924
    def test_kernel_options_are_not_quoted(self):
        # ks URL contains ~ which is quoted by pipes.quote
        bad_arg = "ks=http://example.com/~user/kickstart"
        system = self.usable_system
        self.server.auth.login_password(system.user.user_name, "password")
        self.server.systems.provision(system.fqdn, self.distro_tree.id, "method=nfs", bad_arg)
        with session.begin():
            self.assertEqual(
                system.installations[0].kernel_options,
                "console=ttyS0 %s ksdevice=eth0 netbootloader=pxelinux.0 noverifyssl" % bad_arg,
            )


class LegacyPushXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        self.server = self.get_server()

    # https://bugzilla.redhat.com/show_bug.cgi?id=658503
    def test_system_activity_shows_changes(self):
        with session.begin():
            system = data_setup.create_system()
            system.key_values_string.extend(
                [
                    Key_Value_String(Key.by_name("PCIID"), "1022:2000"),
                    Key_Value_String(Key.by_name("PCIID"), "80ee:beef"),
                ]
            )
        self.server.legacypush(system.fqdn, {"PCIID": ["80ee:cafe", "80ee:beef"]})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].field_name, "Key/Value")
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Added")
            self.assertEqual(system.activity[0].old_value, None)
            self.assertEqual(system.activity[0].new_value, "PCIID/80ee:cafe")
            self.assertEqual(system.activity[1].field_name, "Key/Value")
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Removed")
            self.assertEqual(system.activity[1].old_value, "PCIID/1022:2000")
            self.assertEqual(system.activity[1].new_value, None)

    def test_bools_are_coerced_to_ints(self):
        with session.begin():
            system = data_setup.create_system()
            system.key_values_string.append(Key_Value_String(Key.by_name("HVM"), "0"))

        self.server.legacypush(system.fqdn, {"HVM": False})
        with session.begin():
            session.refresh(system)
            self.assertEqual(len(system.activity), 0)  # nothing has changed, yet

        self.server.legacypush(system.fqdn, {"HVM": True})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].field_name, "Key/Value")
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Added")
            self.assertEqual(system.activity[0].old_value, None)
            self.assertEqual(system.activity[0].new_value, "HVM/1")

    # https://bugzilla.redhat.com/show_bug.cgi?id=665441
    def test_existing_keys_are_untouched(self):
        with session.begin():
            system = data_setup.create_system()
            system.key_values_string.extend(
                [
                    Key_Value_String(Key.by_name("PCIID"), "1022:2000"),  # this one gets deleted
                    Key_Value_String(Key.by_name("HVM"), "0"),  # this one gets updated
                    Key_Value_String(
                        Key.by_name("VENDOR"), "Bob"
                    ),  # this one should not be touched
                ]
            )

        self.server.legacypush(system.fqdn, {"PCIID": [], "HVM": True})
        with session.begin():
            session.refresh(system)
            self.assertEqual(len(system.key_values_string), 2, system.key_values_string)
            self.assertEqual(system.key_values_string[0].key.key_name, "VENDOR")
            self.assertEqual(system.key_values_string[0].key_value, "Bob")
            self.assertEqual(system.key_values_string[1].key.key_name, "HVM")
            self.assertEqual(system.key_values_string[1].key_value, "1")


class PushXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        self.server = self.get_server()

    # https://bugzilla.redhat.com/show_bug.cgi?id=658503

    def test_system_activity_shows_changes_for_simple_attributes(self):
        with session.begin():
            system = data_setup.create_system()
            system.vendor = None
            system.model = None
            system.memory = None
        self.server.push(system.fqdn, {"vendor": "Acorn", "model": "Archimedes", "memory": "16"})
        with session.begin():
            session.refresh(system)
            # no way to know in which order the changes will be recorded :-(
            changes = system.activity[:4]
            for change in changes:
                self.assertEqual(change.service, "XMLRPC")
                self.assertEqual(change.action, "Changed")
            changed_fields = set(change.field_name for change in changes)
            self.assertEqual(changed_fields, set(["checksum", "vendor", "model", "memory"]))

    def test_system_activity_shows_changes_for_arches(self):
        with session.begin():
            system = data_setup.create_system(arch="ppc")
        self.server.push(system.fqdn, {"Arch": ["ppc64"]})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Added")
            self.assertEqual(system.activity[0].field_name, "Arch")
            self.assertEqual(system.activity[0].old_value, None)
            self.assertEqual(system.activity[0].new_value, "ppc64")
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Changed")
            self.assertEqual(system.activity[1].field_name, "checksum")

    def test_system_activity_shows_changes_for_devices(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Devices": [
                    {
                        "type": "IDE",
                        "bus": "pci",
                        "driver": "PIIX_IDE",
                        "vendorID": "8086",
                        "deviceID": "7111",
                        "description": "82371AB/EB/MB PIIX4 IDE",
                        "subsysVendorID": "0000",
                        "subsysDeviceID": "0000",
                        "fw_version": None,
                    }
                ]
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Added")
            self.assertEqual(system.activity[0].field_name, "Device")
            self.assertEqual(system.activity[0].old_value, None)
            # the new value will just be some random device id
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Changed")
            self.assertEqual(system.activity[1].field_name, "checksum")

    def test_system_activity_shows_changes_for_cpu(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Cpu": {
                    "modelName": "Intel(R) Core(TM) i7 CPU       M 620  @ 2.67GHz",
                    "vendor": "GenuineIntel",
                    "family": 6,
                    "stepping": 5,
                    "model": 37,
                    "processors": 4,
                    "cores": 4,
                    "sockets": 1,
                    "speed": 2659.708,
                    "CpuFlags": ["fpu", "mmx", "syscall", "ssse3"],
                }
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Changed")
            self.assertEqual(system.activity[0].field_name, "CPU")
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Changed")
            self.assertEqual(system.activity[1].field_name, "checksum")

    def test_system_activity_shows_changes_for_numa(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(system.fqdn, {"Numa": {"nodes": 321}})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Changed")
            self.assertEqual(system.activity[0].field_name, "NUMA")
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Changed")
            self.assertEqual(system.activity[1].field_name, "checksum")

    def test_system_activity_shows_changes_for_disk(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Disk": {
                    "Disks": [
                        {
                            "model": "Virtio Block Device",
                            "phys_sector_size": 512,
                            "sector_size": 512,
                            "size": str(8589934592),
                        }
                    ]
                }
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Added")
            self.assertEqual(system.activity[0].field_name, "Disk:model")
            self.assertEqual(system.activity[0].new_value, "Virtio Block Device")
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Added")
            self.assertEqual(system.activity[1].field_name, "Disk:phys_sector_size")
            self.assertEqual(system.activity[1].new_value, "512")
            self.assertEqual(system.activity[2].service, "XMLRPC")
            self.assertEqual(system.activity[2].action, "Added")
            self.assertEqual(system.activity[2].field_name, "Disk:sector_size")
            self.assertEqual(system.activity[2].new_value, "512")
            self.assertEqual(system.activity[3].service, "XMLRPC")
            self.assertEqual(system.activity[3].action, "Added")
            self.assertEqual(system.activity[3].field_name, "Disk:size")
            self.assertEqual(system.activity[3].new_value, "8589934592")

    # https://bugzilla.redhat.com/show_bug.cgi?id=708172
    def test_memory_is_updated(self):
        with session.begin():
            system = data_setup.create_system()
            system.memory = 4096
        self.server.push(system.fqdn, {"memory": "1024"})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.memory, 1024)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1253103
    def test_disks_are_updated(self):
        with session.begin():
            system = data_setup.create_system()

        # We test with multiple identical disks, because that is very common in
        # real systems and it tickles some corner cases on the server side.
        testdict = dict(
            model="foo", phys_sector_size=4096, sector_size=4096, size=str(500107837440)
        )
        self.server.push(system.fqdn, dict(Disk=dict(Disks=[testdict, testdict])))
        with session.begin():
            session.refresh(system)
            self.assertEqual(len(system.disks), 2)
            self.assertEqual(system.disks[0].model, "foo")
            self.assertEqual(system.disks[0].size, 500107837440)
            self.assertEqual(system.disks[0].sector_size, 4096)
            self.assertEqual(system.disks[0].phys_sector_size, 4096)
            self.assertEqual(system.disks[1].model, "foo")
            self.assertEqual(system.disks[1].size, 500107837440)
            self.assertEqual(system.disks[1].sector_size, 4096)
            self.assertEqual(system.disks[1].phys_sector_size, 4096)

        # make sure we can update a system with existing disks
        testdict["model"] = "newer"
        self.server.push(system.fqdn, dict(Disk=dict(Disks=[testdict, testdict])))
        with session.begin():
            session.refresh(system)
            self.assertEqual(len(system.disks), 2)
            self.assertEqual(system.disks[0].model, "newer")
            self.assertEqual(system.disks[0].size, 500107837440)
            self.assertEqual(system.disks[0].sector_size, 4096)
            self.assertEqual(system.disks[0].phys_sector_size, 4096)
            self.assertEqual(system.disks[1].model, "newer")
            self.assertEqual(system.disks[1].size, 500107837440)
            self.assertEqual(system.disks[1].sector_size, 4096)
            self.assertEqual(system.disks[1].phys_sector_size, 4096)

    def test_hypervisor_none(self):
        with session.begin():
            system = data_setup.create_system()
            system.hypervisor = Hypervisor.by_name("KVM")
        self.server.push(system.fqdn, {"Hypervisor": None})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.hypervisor, None)
            self.assertEqual(system.activity[0].service, "XMLRPC")
            self.assertEqual(system.activity[0].action, "Changed")
            self.assertEqual(system.activity[0].field_name, "Hypervisor")
            self.assertEqual(system.activity[0].old_value, "KVM")
            self.assertEqual(system.activity[0].new_value, None)
            self.assertEqual(system.activity[1].service, "XMLRPC")
            self.assertEqual(system.activity[1].action, "Changed")
            self.assertEqual(system.activity[1].field_name, "checksum")

    def test_hypervisor_kvm(self):
        with session.begin():
            system = data_setup.create_system()
            system.hypervisor = None
        self.server.push(system.fqdn, {"Hypervisor": "KVM"})
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.hypervisor.hypervisor, "KVM")

    # just check we don't raise an exception
    def test_set_bogus_property(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(system.fqdn, {"Bothria": 8})

    # https://bugzilla.redhat.com/show_bug.cgi?id=841398
    def test_device_with_no_class(self):
        with session.begin():
            system1 = data_setup.create_system()
            system2 = data_setup.create_system()
        device_data = {
            "Devices": [
                {
                    "type": None,
                    "bus": "pci",
                    "driver": "noclass",
                    "description": "Oh so very tacky",
                    "vendorID": None,
                    "deviceID": None,
                    "subsysVendorID": None,
                    "subsysDeviceID": None,
                    "fw_version": None,
                }
            ]
        }
        self.server.push(system1.fqdn, device_data)
        # DeviceClass('NONE') already exists now, so do it again
        # and check that nothing blows up
        self.server.push(system2.fqdn, device_data)

    # pass device with no fw_version for backward compatibility.
    def test_device_with_no_firmware(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Devices": [
                    {
                        "type": None,
                        "bus": "pci",
                        "driver": "noclass",
                        "description": "Oh so very tacky",
                        "vendorID": None,
                        "deviceID": None,
                        "subsysVendorID": None,
                        "subsysDeviceID": None,
                    }
                ]
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.devices[0].fw_version, None)

    # verify devices are saved properly.
    def test_device_saved_properly(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Devices": [
                    {
                        "type": None,
                        "bus": "pci",
                        "driver": "noclass",
                        "description": "Oh so very tacky",
                        "vendorID": "1234",
                        "deviceID": "5678",
                        "subsysVendorID": "6543",
                        "subsysDeviceID": "1478",
                        "fw_version": "ABCD",
                    }
                ]
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.devices[0].bus, "pci")
            self.assertEqual(system.devices[0].driver, "noclass")
            self.assertEqual(system.devices[0].description, "Oh so very tacky")
            self.assertEqual(system.devices[0].vendor_id, "1234")
            self.assertEqual(system.devices[0].device_id, "5678")
            self.assertEqual(system.devices[0].subsys_vendor_id, "6543")
            self.assertEqual(system.devices[0].subsys_device_id, "1478")
            self.assertEqual(system.devices[0].fw_version, "ABCD")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1630884
    def test_long_bios_version(self):
        with session.begin():
            system = data_setup.create_system()
        self.server.push(
            system.fqdn,
            {
                "Devices": [
                    {
                        "type": "BUS",
                        "bus": "Unknown",
                        "driver": "Unknown",
                        "description": "BIOS",
                        "vendorID": "0000",
                        "deviceID": "0000",
                        "subsysVendorID": "0000",
                        "subsysDeviceID": "0000",
                        "fw_version": "Hisilicon D06 UEFI RC0 - B051 (V0.51)",
                    }
                ]
            },
        )
        with session.begin():
            session.refresh(system)
            self.assertEqual(system.devices[0].fw_version, "Hisilicon D06 UEFI RC0 - B051 (V0.51)")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1253111
    def test_unrecognised_arches_are_not_automatically_created(self):
        with session.begin():
            system = data_setup.create_system(arch="x86_64")
        with self.assertRaisesRegex(xmlrpc.client.Fault, "No such arch"):
            self.server.push(system.fqdn, {"Arch": ["x86-64"]})
        with session.begin():
            self.assertEqual(Arch.query.filter_by(arch="x86-64").count(), 0)


class SystemHistoryXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        self.server = self.get_server()

    def test_can_fetch_history(self):
        with session.begin():
            owner = data_setup.create_user()
            system = data_setup.create_system(owner=owner)
            system.activity.append(
                SystemActivity(
                    user=owner,
                    service="WEBUI",
                    action="Changed",
                    field_name="fqdn",
                    old_value="oldname.example.com",
                    new_value=system.fqdn,
                )
            )
        result = self.server.systems.history(system.fqdn)
        self.assertEqual(len(result), 1)
        assert_datetime_within(
            result[0]["created"],
            datetime.timedelta(seconds=5),
            reference=datetime.datetime.utcnow(),
        )
        self.assertEqual(result[0]["user"], owner.user_name)
        self.assertEqual(result[0]["service"], "WEBUI")
        self.assertEqual(result[0]["action"], "Changed")
        self.assertEqual(result[0]["field_name"], "fqdn")
        self.assertEqual(result[0]["old_value"], "oldname.example.com")
        self.assertEqual(result[0]["new_value"], system.fqdn)

    def test_fetches_history_since_timestamp(self):
        with session.begin():
            owner = data_setup.create_user()
            system = data_setup.create_system(owner=owner)
            # a recent one, which will be fetched
            system.activity.append(
                SystemActivity(
                    user=owner,
                    service="WEBUI",
                    action="Changed",
                    field_name="fqdn",
                    old_value="oldname.example.com",
                    new_value=system.fqdn,
                )
            )
            # an old one, which will not be fetched
            system.activity.append(
                SystemActivity(
                    user=owner,
                    service="WEBUI",
                    action="Changed",
                    field_name="fqdn",
                    old_value="evenoldername.example.com",
                    new_value="oldname.example.com",
                )
            )
            system.activity[-1].created = datetime.datetime(2005, 8, 16, 12, 23, 34)
        result = self.server.systems.history(
            system.fqdn, xmlrpc.client.DateTime("20060101T00:00:00")
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["old_value"], "oldname.example.com")
