# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime

import lxml.etree
import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login
from bkr.server.database import session
from bkr.server.model import (
    Cpu,
    Disk,
    Key_Value_Int,
    Key_Value_String,
    Numa,
    SystemPermission,
    SystemStatus,
    SystemType,
)


class SystemSearchTestCase(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
        self.s = requests.Session()
        login(self.s, user=self.user.user_name, password="password")

    def search(self, criteria, path=""):
        params = {"tg_format": "atom", "list_tgp_limit": "0"}
        for i, fields in enumerate(criteria):
            if fields[0] == "Key/Value":
                table, keyvalue, operation, value = fields
                params["systemsearch-%d.keyvalue" % i] = keyvalue
            else:
                table, operation, value = fields
            params["systemsearch-%d.table" % i] = table
            params["systemsearch-%d.operation" % i] = operation
            params["systemsearch-%d.value" % i] = value
        response = self.s.get(get_server_base() + path, params=params)
        response.raise_for_status()
        feed = lxml.etree.fromstring(response.content)
        return feed.xpath(
            "/atom:feed/atom:entry/atom:title/text()",
            namespaces={"atom": "http://www.w3.org/2005/Atom"},
        )

    def assert_search(self, criteria, present=(), absent=(), path=""):
        results = self.search(criteria, path=path)
        for system in present:
            self.assertIn(system.fqdn, results)
        for system in absent:
            self.assertNotIn(system.fqdn, results)


class SystemSearchHTTPTest(SystemSearchTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            self.system.loaned = self.user
            self.another_system = data_setup.create_system(
                lab_controller=data_setup.create_labcontroller()
            )
            self.another_system.loaned = self.user

    def test_multiple_cpu_flags(self):
        with session.begin():
            self.system.cpu = Cpu(flags=["flag1", "flag2"])
            self.another_system.cpu = Cpu(flags=["flag3"])
        self.assert_search(
            [("CPU/Flags", "is", "flag1"), ("CPU/Flags", "is", "flag2")],
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_device(self):
        with session.begin():
            self.system.devices.append(
                data_setup.create_device(
                    device_class="testclass", subsys_vendor_id="1111", subsys_device_id="1112"
                )
            )
            self.another_system.devices.append(
                data_setup.create_device(
                    device_class="testclass", subsys_vendor_id="2223", subsys_device_id="2224"
                )
            )
        self.assert_search(
            [("Devices/Subsys_device_id", "is", "1112")],
            present=[self.system],
            absent=[self.another_system],
        )
        self.assert_search(
            [
                ("Devices/Subsys_vendor_id", "is not", "1111"),
                ("Devices/Subsys_device_id", "is", "2224"),
            ],
            present=[self.another_system],
            absent=[self.system],
        )

    def test_by_name(self):
        self.assert_search(
            [("System/Name", "is", self.system.fqdn)],
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_type(self):
        with session.begin():
            self.system.type = SystemType.laptop
        self.assert_search(
            [("System/Type", "is", "Laptop")],
            path="mine",
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_status(self):
        with session.begin():
            self.system.status = SystemStatus.manual
        self.assert_search(
            [("System/Status", "is", "Manual")],
            path="mine",
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_reserved_since(self):
        with session.begin():
            s1 = data_setup.create_system()
            data_setup.create_manual_reservation(
                s1, start=datetime.datetime(2003, 1, 21, 11, 30, 0)
            )
            s2 = data_setup.create_system()
            data_setup.create_manual_reservation(
                s2, start=datetime.datetime(2005, 1, 21, 11, 30, 0)
            )
        self.assert_search([("System/Reserved", "is", "2003-01-21")], present=[s1], absent=[s2])
        self.assert_search([("System/Reserved", "before", "2005-1-21")], present=[s1], absent=[s2])
        self.assert_search([("System/Reserved", "after", "2005-1-21")], absent=[s1, s2])
        self.assert_search([("System/Reserved", "after", "2005-1-1")], present=[s2], absent=[s1])

    def test_by_date_added(self):
        with session.begin():
            new_system = data_setup.create_system()
            new_system.date_added = datetime.datetime(2099, 6, 21, 11, 30, 0)
            old_system = data_setup.create_system()
            old_system.date_added = datetime.datetime(2001, 1, 15, 14, 12, 0)
        self.assert_search(
            [("System/Added", "is", "2001-01-15")], present=[old_system], absent=[new_system]
        )
        self.assert_search(
            [("System/Added", "before", "2001-01-16")], present=[old_system], absent=[new_system]
        )
        self.assertEqual([], self.search([("System/Added", "after", "2099-12-31")]))
        self.assert_search(
            [("System/Added", "after", "2099-06-20")], present=[new_system], absent=[old_system]
        )
        self.assert_search(
            [("System/Added", "after", "2099-06-20"), ("System/Added", "before", "2099-06-22")],
            present=[new_system],
            absent=[old_system],
        )

    def test_by_notes(self):
        with session.begin():
            owner = data_setup.create_user()
            self.system.add_note("Note1", owner)
            self.another_system.add_note("Note2", owner)
        self.assert_search(
            [("System/Notes", "contains", "nOTe1")],
            present=[self.system],
            absent=[self.another_system],
        )
        self.assert_search(
            [("System/Notes", "is", "Note2")], present=[self.another_system], absent=[self.system]
        )
        self.assert_search([("System/Notes", "is", "")], absent=[self.system, self.another_system])
        self.assert_search(
            [("System/Notes", "is not", "")], present=[self.system, self.another_system]
        )
        self.assertEqual([], self.search([("System/Notes", "is", "foobar")]))

    def test_by_key_value_is(self):
        with session.begin():
            self.system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("CPUMODEL"), "foocodename")
            )
        self.assert_search(
            [("Key/Value", "CPUMODEL", "is", "foocodename")],
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_key_value_is_on_removed_systems_page(self):
        with session.begin():
            removed_system = data_setup.create_system(status=SystemStatus.removed)
            removed_system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("CPUMODEL"), "foocodename")
            )
        self.assert_search(
            [("Key/Value", "CPUMODEL", "is", "foocodename")],
            path="removed",
            present=[removed_system],
            absent=[self.system],
        )

    def test_by_key_value_is_not(self):
        with session.begin():
            self.another_system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("CPUMODEL"), "foocodename")
            )
        self.assert_search(
            [("Key/Value", "CPUMODEL", "is not", "foocodename")],
            path="mine",
            present=[self.system],
            absent=[self.another_system],
        )

    def test_by_multiple_key_values(self):
        with session.begin():
            self.system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("CPUMODEL"), "foocodename")
            )
            self.system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("HVM"), "1")
            )
            self.system.key_values_int.append(
                Key_Value_Int(data_setup.get_key_type("DISKSPACE"), 1024)
            )
        self.assert_search(
            [
                ("Key/Value", "HVM", "is", "1"),
                ("Key/Value", "CPUMODEL", "is", "foocodename"),
                ("Key/Value", "DISKSPACE", "greater than", "1000"),
            ],
            present=[self.system],
            absent=[self.another_system],
        )

    def test_can_search_by_numa_node_count(self):
        with session.begin():
            self.system.numa = Numa(nodes=1)
            self.another_system.numa = Numa(nodes=2)
        self.assert_search(
            [("System/NumaNodes", "greater than", "1")],
            present=[self.another_system],
            absent=[self.system],
        )
        self.assert_search(
            [("System/NumaNodes", "less than", "2")],
            present=[self.system],
            absent=[self.another_system],
        )


class LabControllerSearchHTTPTest(SystemSearchTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.lc1 = data_setup.create_labcontroller()
            self.lc2 = data_setup.create_labcontroller()
            self.s1 = data_setup.create_system(lab_controller=self.lc1, loaned=self.user)
            self.s2 = data_setup.create_system(lab_controller=self.lc2, loaned=self.user)

    def test_by_lab_controller(self):
        self.assert_search(
            [("System/LabController", "is", self.lc1.fqdn)],
            path="mine",
            present=[self.s1],
            absent=[self.s2],
        )

    def test_by_lab_controller_is_not(self):
        self.assert_search(
            [("System/LabController", "is not", self.lc1.fqdn)],
            path="mine",
            present=[self.s2],
            absent=[self.s1],
        )

    def test_by_lab_controller_contains(self):
        self.assert_search(
            [("System/LabController", "contains", self.lc1.fqdn)],
            path="mine",
            present=[self.s1],
            absent=[self.s2],
        )


class SystemVisibilityHTTPTest(SystemSearchTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.secret_system = data_setup.create_system(shared=False, private=True)

    def find_secret_system(self):
        return self.search([("System/Name", "is", self.secret_system.fqdn)])

    def test_secret_system_not_visible(self):
        self.assertEqual([], self.find_secret_system())

    # https://bugzilla.redhat.com/show_bug.cgi?id=582008
    def test_secret_system_visible_when_loaned(self):
        with session.begin():
            self.secret_system.loaned = self.user
        self.assertEqual([self.secret_system.fqdn], self.find_secret_system())

    def test_secret_system_visible_to_users_with_view_permission(self):
        with session.begin():
            self.secret_system.custom_access_policy.add_rule(SystemPermission.view, user=self.user)
        self.assertEqual([self.secret_system.fqdn], self.find_secret_system())


class HypervisorSearchHTTPTest(SystemSearchTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.kvm = data_setup.create_system(loaned=self.user, hypervisor="KVM")
            self.xen = data_setup.create_system(loaned=self.user, hypervisor="Xen")
            self.phys = data_setup.create_system(loaned=self.user, hypervisor=None)

    def test_search_hypervisor_is(self):
        self.assert_search(
            [("System/Hypervisor", "is", "KVM")],
            path="mine",
            present=[self.kvm],
            absent=[self.xen, self.phys],
        )

    def test_search_hypervisor_is_not(self):
        self.assert_search(
            [("System/Hypervisor", "is not", "KVM")],
            path="mine",
            present=[self.xen, self.phys],
            absent=[self.kvm],
        )

    def test_search_hypervisor_is_blank(self):
        self.assert_search(
            [("System/Hypervisor", "is", "")],
            path="mine",
            present=[self.phys],
            absent=[self.kvm, self.xen],
        )


class DiskSearchHTTPTest(SystemSearchTestCase):
    def setUp(self):
        super().setUp()
        with session.begin():
            self.no_disks = data_setup.create_system(loaned=self.user)
            self.no_disks.disks[:] = []
            self.small_disk = data_setup.create_system(loaned=self.user)
            self.small_disk.disks[:] = [
                Disk(size=8000000000, sector_size=512, phys_sector_size=512)
            ]
            self.big_disk = data_setup.create_system(loaned=self.user)
            self.big_disk.disks[:] = [
                Disk(size=2000000000000, sector_size=4096, phys_sector_size=4096)
            ]
            self.two_disks = data_setup.create_system(loaned=self.user)
            self.two_disks.disks[:] = [
                Disk(size=8000000000, sector_size=512, phys_sector_size=512),
                Disk(size=2000000000000, sector_size=4096, phys_sector_size=4096),
            ]

    def test_search_size_greater_than(self):
        self.assert_search(
            [("Disk/Size", "greater than", "10000000000")],
            path="mine",
            present=[self.big_disk, self.two_disks],
            absent=[self.small_disk, self.no_disks],
        )

    def test_sector_size_is_not_for_multiple_disks(self):
        # The search bar special-cases "is not" searches on one-to-many
        # relationships. "Disk/Size is not 1000" does not mean "systems with
        # a disk whose size is not 1000" but rather "systems with no disks of
        # size 1000".
        self.assert_search(
            [("Disk/SectorSize", "is not", "512")],
            path="mine",
            present=[self.big_disk, self.no_disks],
            absent=[self.small_disk, self.two_disks],
        )


# https://bugzilla.redhat.com/show_bug.cgi?id=949777
class InventoriedSearchHTTPTest(SystemSearchTestCase):
    def create_inventoried_system(self, day):
        with session.begin():
            system = data_setup.create_system(loaned=self.user)
            system.date_lastcheckin = datetime.datetime(2001, 1, day, 14, 12, 0)
        return system

    def test_uninventoried_search(self):
        with session.begin():
            system = data_setup.create_system(loaned=self.user)
        self.assert_search([("System/LastInventoried", "is", " ")], path="mine", present=[system])

    def test_inventoried_search_after(self):
        system_one = self.create_inventoried_system(15)
        system_two = self.create_inventoried_system(16)
        self.assert_search(
            [("System/LastInventoried", "after", "2001-01-15")],
            path="mine",
            present=[system_two],
            absent=[system_one],
        )

    def test_inventoried_search_is(self):
        system = self.create_inventoried_system(15)
        self.assert_search(
            [("System/LastInventoried", "is", "2001-01-15")], path="mine", present=[system]
        )

    def test_inventoried_search_before(self):
        system_one = self.create_inventoried_system(15)
        system_two = self.create_inventoried_system(14)
        self.assert_search(
            [("System/LastInventoried", "before", "2001-01-15")],
            path="mine",
            present=[system_two],
            absent=[system_one],
        )

    def test_inventoried_search_range(self):
        system_one = self.create_inventoried_system(15)
        system_two = self.create_inventoried_system(14)
        system_three = self.create_inventoried_system(16)
        self.assert_search(
            [
                ("System/LastInventoried", "after", "2001-01-14"),
                ("System/LastInventoried", "before", "2001-01-16"),
            ],
            path="mine",
            present=[system_one],
            absent=[system_two, system_three],
        )
