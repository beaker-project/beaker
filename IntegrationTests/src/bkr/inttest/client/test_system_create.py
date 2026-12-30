# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.inttest import data_setup
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.model import Arch, PowerType, ReleaseAction, System, SystemPermission, User, session


class CreateSystem(ClientTestCase):
    def test_create_system_defaults(self):
        fqdn = data_setup.unique_name("mysystem%s")
        run_client(["bkr", "system-create", fqdn])
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertTrue(system.owner.user_name, data_setup.ADMIN_USER)
            self.assertTrue(system.custom_access_policy.grants_everybody(SystemPermission.view))
        # duplicate
        try:
            run_client(["bkr", "system-create", fqdn])
            self.fail("Must fail")
        except ClientError as e:
            self.assertIn("System with fqdn %r already exists" % fqdn, e.stderr_output)

    def test_create_system_set_labcontroller(self):
        fqdn = data_setup.unique_name("mysystem%s")
        with session.begin():
            lc = data_setup.create_labcontroller()
        run_client(["bkr", "system-create", "--lab-controller", str(lc.fqdn), fqdn])
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertTrue(system.lab_controller, lc)

    def test_create_system_set_arches(self):
        fqdn = data_setup.unique_name("mysystem%s")
        run_client(["bkr", "system-create", "--arch", "i386", "--arch", "x86_64", fqdn])
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertIn(Arch.by_name("i386"), system.arch)
            self.assertIn(Arch.by_name("x86_64"), system.arch)

    def test_create_system_set_power_settings(self):
        fqdn = data_setup.unique_name("mysystem%s")
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
        run_client(
            [
                "bkr",
                "system-create",
                "--power-type",
                "apc_snmp_then_etherwake",
                "--power-address",
                "dummyaddress",
                "--power-user",
                "dummyuser",
                "--power-password",
                "dummypassword",
                "--power-id",
                "dummyvm",
                "--power-quiescent-period",
                "5",
                "--release-action",
                "LeaveOn",
                "--reprovision-distro-tree",
                str(distro_tree.id),
                fqdn,
            ]
        )
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertEqual(system.power.power_type, PowerType.by_name("apc_snmp_then_etherwake"))
            self.assertEqual(system.power.power_address, "dummyaddress")
            self.assertEqual(system.power.power_user, "dummyuser")
            self.assertEqual(system.power.power_passwd, "dummypassword")
            self.assertEqual(system.power.power_id, "dummyvm")
            self.assertEqual(system.power.power_quiescent_period, 5)
            self.assertEqual(system.release_action, ReleaseAction.leave_on)
            self.assertEqual(system.reprovision_distro_tree, distro_tree)

    def test_create_system_set_host_hypervisor(self):
        fqdn = data_setup.unique_name("mysystem%s")
        run_client(["bkr", "system-create", fqdn, "--host-hypervisor=KVM"])
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertEqual(str(system.hypervisor), "KVM")
            self.assertEqual(system.activity[0].new_value, "KVM")

    def test_create_system_set_condition(self):
        fqdn = data_setup.unique_name("mysystem%s")
        with session.begin():
            lc = data_setup.create_labcontroller()
        run_client(
            [
                "bkr",
                "system-create",
                fqdn,
                "--lab-controller",
                str(lc.fqdn),
                "--condition=Automated",
            ]
        )
        with session.begin():
            system = System.by_fqdn(fqdn, User.by_user_name("admin"))
            self.assertTrue(system.lab_controller, lc)
            self.assertEqual(str(system.status), "Automated")
