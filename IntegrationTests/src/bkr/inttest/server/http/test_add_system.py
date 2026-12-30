# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.model import (
    Arch,
    Hypervisor,
    KernelType,
    PowerType,
    ReleaseAction,
    System,
    SystemStatus,
    SystemType,
    session,
)


class CreateSystemHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by bkr system-create.
    """

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.lc = data_setup.create_labcontroller()
            self.distro_tree = data_setup.create_distro_tree()

    def test_creating_a_system_with_hardware_essentials(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")
        fqdn = data_setup.unique_name("newsystem%s")
        data = {
            "fqdn": fqdn,
            "lab_controller_id": self.lc.id,
            "arches": ["i386", "x86_64"],
            "location": "dummylocation",
            "lender": "dummylender",
            "kernel_type": "highbank",
        }
        response = post_json(get_server_base() + "systems/", session=s, data=data)
        with session.begin():
            system = System.by_fqdn(fqdn, self.user)
            self.assertEqual(system.fqdn, fqdn)
            self.assertEqual(system.lab_controller_id, self.lc.id)
            self.assertTrue(Arch.by_name("i386") in system.arch)
            self.assertTrue(Arch.by_name("x86_64") in system.arch)
            self.assertEqual(system.location, "dummylocation")
            self.assertEqual(system.lender, "dummylender")
            self.assertEqual(system.kernel_type, KernelType.by_name("highbank"))

    def test_creating_a_system_with_hardware_details(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")
        fqdn = data_setup.unique_name("newsystem%s")
        data = {
            "fqdn": fqdn,
            "hypervisor": "KVM",
            "vendor": "dummyvendor",
            "location": "dummylocation",
            "model": "dummymodel",
            "serial_number": "dummynumber",
            "mac_address": "dummymacaddress",
            "memory": 111111,
            "numa_nodes": 5,
        }
        response = post_json(get_server_base() + "systems/", session=s, data=data)
        with session.begin():
            system = System.by_fqdn(fqdn, self.user)
            self.assertEqual(system.fqdn, fqdn)
            self.assertEqual(system.hypervisor, Hypervisor.by_name("KVM"))
            self.assertEqual(system.location, "dummylocation")
            self.assertEqual(system.serial, "dummynumber")
            self.assertEqual(system.mac_address, "dummymacaddress")
            self.assertEqual(system.memory, 111111)
            self.assertEqual(system.numa.nodes, 5)

    def test_creating_a_system_with_power_settings(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")
        fqdn = data_setup.unique_name("newsystem%s")
        data = {
            "fqdn": fqdn,
            "lab_controller_id": self.lc.id,
            "power_type": "apc_snmp_then_etherwake",
            "power_address": "dummyaddress",
            "power_user": "dummyuser",
            "power_password": "dummypassword",
            "power_id": "dummyvm",
            "power_quiescent_period": 5,
            "release_action": "LeaveOn",
            "reprovision_distro_tree": {"id": self.distro_tree.id},
        }
        response = post_json(get_server_base() + "systems/", session=s, data=data)
        with session.begin():
            system = System.by_fqdn(fqdn, self.user)
            self.assertEqual(system.power.power_type, PowerType.by_name("apc_snmp_then_etherwake"))
            self.assertEqual(system.power.power_address, "dummyaddress")
            self.assertEqual(system.power.power_user, "dummyuser")
            self.assertEqual(system.power.power_passwd, "dummypassword")
            self.assertEqual(system.power.power_id, "dummyvm")
            self.assertEqual(system.power.power_quiescent_period, 5)
            self.assertEqual(system.release_action, ReleaseAction.leave_on)
            self.assertEqual(system.reprovision_distro_tree, self.distro_tree)

    def test_creating_a_system_with_scheduler_settings(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")
        fqdn = data_setup.unique_name("newsystem%s")
        data = {
            "fqdn": fqdn,
            "status": "Broken",
            "status_reason": "Currently is broken",
            "type": "Laptop",
        }
        response = post_json(get_server_base() + "systems/", session=s, data=data)
        with session.begin():
            system = System.by_fqdn(fqdn, self.user)
            self.assertEqual(system.status, SystemStatus.broken)
            self.assertEqual(system.status_reason, "Currently is broken")
            self.assertEqual(system.type, SystemType.laptop)
