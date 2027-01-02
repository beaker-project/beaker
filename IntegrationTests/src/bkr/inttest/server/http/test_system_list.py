# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login
from bkr.server.model import (
    Cpu,
    Device,
    DeviceClass,
    Disk,
    Hypervisor,
    Key_Value_Int,
    Key_Value_String,
    Note,
    Numa,
    SystemPermission,
    SystemStatus,
    SystemType,
    session,
)


class SystemListHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.vendor = data_setup.unique_name("vendor%s")
            self.lc = data_setup.create_labcontroller()
            self.full = self.create_system(
                fqdn=data_setup.unique_name("a%s.example.invalid"),
                arch=["i386", "x86_64"],
                lab_controller=self.lc,
                model="M1",
                serial="S1",
                location="rack 1",
                lender="Acme",
                memory=2048,
                type=SystemType.laptop,
                status=SystemStatus.manual,
                loaned=data_setup.create_user(),
            )
            self.full.loan_comment = "for testing"
            self.full.hypervisor = Hypervisor.by_name("KVM")
            self.full.date_added = datetime(2020, 1, 2, 3, 4, 5)
            self.full.date_lastcheckin = datetime(2021, 1, 2, 3, 4, 5)
            self.full.numa = Numa(nodes=4)
            self.full.cpu = Cpu(
                vendor="GenuineIntel",
                model=42,
                model_name="Xeon",
                family=6,
                stepping=7,
                speed=2400.0,
                processors=8,
                cores=4,
                sockets=2,
                flags=["vmx", "lm"],
            )
            self.full.disks[:] = [
                Disk(model="big", size=1000, sector_size=4096, phys_sector_size=4096)
            ]
            self.full.devices.append(
                Device.lazy_create(
                    vendor_id="8086",
                    device_id="1234",
                    subsys_vendor_id="0000",
                    subsys_device_id="0000",
                    bus="pci",
                    driver="e1000",
                    description="Network card",
                    fw_version=None,
                    device_class_id=DeviceClass.lazy_create(device_class="NETWORK").id,
                )
            )
            self.full.key_values_int.append(Key_Value_Int(data_setup.get_key_type("MEMORY"), 2048))
            self.full.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("VENDOR"), "Acme")
            )
            self.full.notes.append(Note(text="visible", user=self.user))
            deleted = Note(text="gone", user=self.user)
            deleted.deleted = utcnow()
            self.full.notes.append(deleted)
            self.pool = data_setup.create_system_pool(systems=[self.full])
            data_setup.configure_system_power(self.full, power_type="drac")
            self.borrower = data_setup.create_user()
            data_setup.create_manual_reservation(
                self.full, datetime(2022, 1, 2, 3, 4, 5), user=self.borrower
            )
            self.plain = self.create_system(
                fqdn=data_setup.unique_name("b%s.example.invalid"), with_power=False
            )
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"

    def create_system(self, **kwargs):
        return data_setup.create_system(vendor=self.vendor, **kwargs)

    def get(self, q="", **params):
        params["q"] = ("vendor:%s %s" % (self.vendor, q)).strip()
        return self.s.get(get_server_base() + "systems", params=params)

    def get_entries(self, q="", **params):
        response = self.get(q, **params)
        response.raise_for_status()
        return response.json()["entries"]

    def get_fqdns(self, q="", **params):
        return [entry["fqdn"] for entry in self.get_entries(q, **params)]

    def test_describes_systems(self):
        full, plain = self.get_entries()
        self.assertEqual(
            {
                "id": self.full.id,
                "fqdn": self.full.fqdn,
                "status": "Manual",
                "type": "Laptop",
                "vendor": self.vendor,
                "model": "M1",
                "serial": "S1",
                "location": "rack 1",
                "lender": "Acme",
                "memory": 2048,
                "hypervisor": "KVM",
                "numa_nodes": 4,
                "arches": ["i386", "x86_64"],
                "pools": [self.pool.name],
                "owner": self.full.owner.user_name,
                "user": self.borrower.user_name,
                "loaned_to": self.full.loaned.user_name,
                "loan_comment": "for testing",
                "lab_controller": self.lc.fqdn,
                "power_type": "drac",
                "notes": ["visible"],
                "added_at": "2020-01-02T03:04:05Z",
                "inventoried_at": "2021-01-02T03:04:05Z",
                "reserved_at": "2022-01-02T03:04:05Z",
                "is_free": None,
                "cpu": {
                    "vendor": "GenuineIntel",
                    "model": 42,
                    "model_name": "Xeon",
                    "family": 6,
                    "stepping": 7,
                    "speed": 2400.0,
                    "processors": 8,
                    "cores": 4,
                    "sockets": 2,
                    "hyper": full["cpu"]["hyper"],
                },
            },
            full,
        )
        self.assertEqual(self.plain.fqdn, plain["fqdn"])
        for name in (
            "hypervisor",
            "numa_nodes",
            "user",
            "loaned_to",
            "lab_controller",
            "power_type",
            "inventoried_at",
            "reserved_at",
            "cpu",
        ):
            self.assertIsNone(plain[name], name)
        self.assertEqual(([], []), (plain["pools"], plain["notes"]))

    def test_plain_words_match_any_part_of_the_fqdn(self):
        text = self.full.fqdn[1:-3]
        self.assertEqual([self.full.fqdn], self.get_fqdns(text))
        self.assertEqual([self.plain.fqdn], self.get_fqdns("-" + text))

    def test_filters_by_every_field(self):
        for q in (
            "id:%s" % self.full.id,
            "fqdn:%s*" % self.full.fqdn[:-3],
            "status:Manual type:Laptop",
            "model:M1",
            "serial:S1",
            'location:"rack 1"',
            "lender:Acme",
            "memory:[2000 TO 3000]",
            "hypervisor:KVM",
            "numa_nodes:4",
            "arches:x86_64",
            "pools:%s" % self.pool.name,
            "owner:%s" % self.full.owner.user_name,
            "user:%s" % self.borrower.user_name,
            "loaned_to:%s" % self.full.loaned.user_name,
            "loan_comment:*testing*",
            "lab_controller:%s" % self.lc.fqdn,
            "power_type:drac",
            "notes:visible",
            "added_at:2020-01-02",
            "inventoried_at:[2021-01-01 TO 2021-02-01]",
            "reserved_at:2022-01-02",
            "cpu.vendor:GenuineIntel",
            "cpu.cores:4",
            "cpu.speed:[2000 TO *]",
            "cpu.flags:vmx cpu.flags:lm",
            "devices.id:%s" % self.full.devices[0].id,
            "devices.class:NETWORK devices.driver:e1000",
            "devices.description:Network*",
            "disks.size:[500 TO *]",
            "disks.model:big",
            "key.MEMORY:[2000 TO *]",
            "key.VENDOR:Acme",
        ):
            self.assertEqual([self.full.fqdn], self.get_fqdns(q), q)
        self.assertEqual([], self.get_fqdns("notes:gone"))

    def test_excluding_a_value_keeps_systems_which_have_none(self):
        for q in (
            "-hypervisor:KVM",
            "-cpu.flags:vmx",
            "-user:%s" % self.borrower.user_name,
            "-lab_controller:%s" % self.lc.fqdn,
            "-power_type:drac",
            "-key.VENDOR:Acme",
            "-disks.model:big",
            "-arches:x86_64",
        ):
            self.assertEqual([self.plain.fqdn], self.get_fqdns(q), q)

    def test_term_without_a_field_searches_the_main_ones(self):
        self.assertEqual([self.full.fqdn], self.get_fqdns(self.pool.name))
        self.assertEqual([self.full.fqdn], self.get_fqdns(self.borrower.user_name))
        self.assertEqual([], self.get_fqdns("visible"))

    def test_sorts_by_every_field(self):
        both = [self.full.fqdn, self.plain.fqdn]
        for name in ("fqdn", "id"):
            self.assertEqual(both, self.get_fqdns(sort_by=name))
            self.assertEqual(both[::-1], self.get_fqdns(sort_by=name, order="desc"))
        for name in (
            "hypervisor",
            "numa_nodes",
            "user",
            "loaned_to",
            "lab_controller",
            "power_type",
            "inventoried_at",
            "reserved_at",
            "memory",
            "serial",
            "model",
            "location",
            "loan_comment",
            "cpu.vendor",
            "cpu.cores",
        ):
            self.assertEqual(both, self.get_fqdns(sort_by=name, order="desc"), name)
            self.assertEqual(both[::-1], self.get_fqdns(sort_by=name), name)

    def test_pages(self):
        response = self.get(page_size=1, page=2)
        self.assertEqual(2, response.json()["count"])
        self.assertEqual([self.plain.fqdn], [entry["fqdn"] for entry in response.json()["entries"]])

    def test_removed_systems_have_their_own_scope(self):
        with session.begin():
            self.plain.status = SystemStatus.removed
        self.assertEqual([self.full.fqdn], self.get_fqdns())
        self.assertEqual([self.plain.fqdn], self.get_fqdns(scope="removed"))

    def test_scopes_of_the_current_user(self):
        for scope in ("available", "free", "mine"):
            self.assertEqual(401, self.get(scope=scope).status_code)
        with session.begin():
            closed = self.create_system(
                fqdn=data_setup.unique_name("c%s.example.invalid"), shared=False
            )
            loaned = self.create_system(
                fqdn=data_setup.unique_name("d%s.example.invalid"), shared=False, loaned=self.user
            )
            self.create_system(status=SystemStatus.broken)
        login(self.s, user=self.user.user_name, password="password")
        self.assertEqual(
            [self.full.fqdn, self.plain.fqdn, loaned.fqdn], self.get_fqdns(scope="available")
        )
        self.assertEqual([self.plain.fqdn, loaned.fqdn], self.get_fqdns(scope="free"))
        self.assertEqual([loaned.fqdn], self.get_fqdns(scope="mine"))
        self.assertIn(closed.fqdn, self.get_fqdns())
        self.assertEqual(
            [False, True, True], [entry["is_free"] for entry in self.get_entries(scope="available")]
        )

    def test_hides_systems_the_user_cannot_view(self):
        with session.begin():
            hidden = self.create_system(private=True)
            fqdn = hidden.fqdn
        self.assertNotIn(fqdn, self.get_fqdns())
        login(self.s, user=self.user.user_name, password="password")
        self.assertNotIn(fqdn, self.get_fqdns())
        with session.begin():
            hidden.custom_access_policy.add_rule(SystemPermission.view, user=self.user)
        self.assertIn(fqdn, self.get_fqdns())

    def test_only_systems_which_can_run_the_distro_tree(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(arch="x86_64", lab_controllers=[self.lc])
            osversion = distro_tree.distro.osversion
            compatible = self.create_system(arch="x86_64", lab_controller=self.lc)
            self.create_system(arch="i386", lab_controller=self.lc)
            self.create_system(arch="x86_64", lab_controller=data_setup.create_labcontroller())
            self.create_system(
                arch="x86_64", lab_controller=self.lc, exclude_osmajor=[osversion.osmajor]
            )
            self.create_system(arch="x86_64", lab_controller=self.lc, exclude_osversion=[osversion])
        self.assertEqual(
            sorted([self.full.fqdn, compatible.fqdn]),
            sorted(self.get_fqdns(distro_tree_id=distro_tree.id)),
        )

    def test_rejects_bad_parameters(self):
        self.assertEqual(400, self.get(scope="nonsense").status_code)
        self.assertEqual(400, self.get("key.NONSENSE:1").status_code)
        for id in ("99999999", "nonsense", ""):
            self.assertEqual(400, self.get(distro_tree_id=id).status_code, id)
        for params in (
            {"sort_by": "arches"},
            {"sort_by": "nonsense"},
            {"order": "up"},
            {"page": 0},
            {"page_size": 0},
            {"nonsense": "1"},
        ):
            self.assertEqual(400, self.get(**params).status_code, params)

    def test_returns_the_query(self):
        response = self.get(page_size=1, sort_by="cpu.cores", order="desc").json()
        self.assertEqual("vendor:%s" % self.vendor, response["q"])
        self.assertEqual(("cpu.cores", "desc"), (response["sort_by"], response["order"]))
        self.assertEqual((1, 1, 2), (response["page"], response["page_size"], response["count"]))

    def test_old_pages_ignore_other_parameters(self):
        login(self.s, user=self.user.user_name, password="password")
        for path in ("", "available/", "free/", "mine/", "removed/", "reserve_system/"):
            response = self.s.get(
                get_server_base() + path,
                params={"tgp_no": "2", "q": self.vendor, "distro_tree_id": ""},
                headers={"Accept": "text/html"},
            )
            self.assertEqual(200, response.status_code, path)
