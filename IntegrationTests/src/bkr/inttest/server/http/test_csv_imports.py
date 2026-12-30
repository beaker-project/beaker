# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.assertions import assert_has_key_with_value
from bkr.inttest.server.requests_utils import login
from bkr.server.model import (
    Arch,
    OSMajor,
    OSVersion,
    System,
    SystemPermission,
    SystemStatus,
    User,
    session,
)


class CSVImportsHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system(arch="i386")
            self.i386 = Arch.by_name("i386")
            data_setup.create_distro_tree(osmajor="CSVLinux1", osminor="3", arch="i386")
            self.osmajor = OSMajor.by_name("CSVLinux1")
            self.osversion = OSVersion.by_name(self.osmajor, "3")
        self.s = requests.Session()
        login(self.s)

    def post(self, data, http=None, content_type="text/csv"):
        return (http or self.s).post(
            get_server_base() + "csv-imports",
            data=data,
            headers={"Content-Type": content_type, "Accept": "application/json"},
        )

    def import_rows(self, *rows):
        response = self.post("\n".join(rows).encode("utf8"))
        response.raise_for_status()
        session.expire_all()
        return response.json()["errors"]

    def test_system(self):
        with session.begin():
            owner = data_setup.create_user()
            lc = data_setup.create_labcontroller()
        self.assertEqual(
            [],
            self.import_rows(
                "csv_type,fqdn,location,memory,arch,cc,owner,lab_controller,status,type",
                'system,%s,"办公桌, ""top""",2048,"i386,x86_64","a@example.com",%s,%s,Manual,Laptop'
                % (self.system.fqdn, owner.user_name, lc.fqdn),
            ),
        )
        with session.begin():
            self.assertEqual('办公桌, "top"', self.system.location)
            self.assertEqual(2048, self.system.memory)
            self.assertEqual(["i386", "x86_64"], sorted(arch.arch for arch in self.system.arch))
            self.assertEqual(["a@example.com"], list(self.system.cc))
            self.assertEqual(owner, self.system.owner)
            self.assertEqual(lc, self.system.lab_controller)
            self.assertEqual(SystemStatus.manual, self.system.status)
            self.assertEqual("Laptop", self.system.type.value)
            self.assertEqual("CSV", self.system.activity[0].service)

    def test_creates_and_renames_a_system(self):
        fqdn = data_setup.unique_name("csv%s.example.invalid")
        self.assertEqual([], self.import_rows("csv_type,fqdn", "system,%s" % fqdn))
        with session.begin():
            system = System.query.filter_by(fqdn=fqdn).one()
            self.assertEqual(SystemStatus.broken, system.status)
            self.assertTrue(system.custom_access_policy.grants_everybody(SystemPermission.view))
        self.assertEqual(
            [], self.import_rows("csv_type,id,fqdn", "system,%s,new-%s" % (system.id, fqdn))
        )
        with session.begin():
            self.assertEqual("new-" + fqdn, system.fqdn)

    def test_hides_a_system(self):
        self.assertEqual(
            [], self.import_rows("csv_type,fqdn,secret", "system,%s,True" % self.system.fqdn)
        )
        with session.begin():
            self.assertFalse(
                self.system.custom_access_policy.grants_everybody(SystemPermission.view)
            )

    def test_power_and_lab_info(self):
        fqdn = self.system.fqdn
        self.assertEqual(
            [],
            self.import_rows(
                "csv_type,fqdn,power_address,power_user,power_passwd,power_id,power_type",
                "power,%s,pdu.example.com,admin,secret,6,drac" % fqdn,
            ),
        )
        self.assertEqual(
            [],
            self.import_rows(
                "csv_type,fqdn,orig_cost,curr_cost,dimensions,weight,wattage,cooling",
                "labinfo,%s,100,50,1U,7.0,300.0,9.0" % fqdn,
            ),
        )
        with session.begin():
            self.assertEqual("pdu.example.com", self.system.power.power_address)
            self.assertEqual("drac", self.system.power.power_type.name)
            self.assertEqual("1U", self.system.labinfo.dimensions)
            self.assertEqual(300.0, self.system.labinfo.wattage)

    def test_excluded_families(self):
        header = "csv_type,fqdn,arch,family,update,excluded"
        rows = (
            "exclude,%s,i386,CSVLinux1,,%%s" % self.system.fqdn,
            "exclude,%s,i386,CSVLinux1,3,%%s" % self.system.fqdn,
        )
        self.assertEqual([], self.import_rows(header, *[row % "True" for row in rows]))
        with session.begin():
            self.assertEqual([self.osmajor], [e.osmajor for e in self.system.excluded_osmajor])
            self.assertEqual(
                [self.osversion], [e.osversion for e in self.system.excluded_osversion]
            )
        self.assertEqual([], self.import_rows(header, *[row % "False" for row in rows]))
        with session.begin():
            self.assertEqual([], list(self.system.excluded_osmajor))
            self.assertEqual([], list(self.system.excluded_osversion))

    def test_install_options(self):
        self.assertEqual(
            [],
            self.import_rows(
                "csv_type,fqdn,arch,family,update,ks_meta,kernel_options,kernel_options_post",
                "install,%s,i386,,,a,," % self.system.fqdn,
                "install,%s,i386,CSVLinux1,,,b," % self.system.fqdn,
                "install,%s,i386,CSVLinux1,3,,,c" % self.system.fqdn,
            ),
        )
        with session.begin():
            provision = self.system.provisions[self.i386]
            family = provision.provision_families[self.osmajor]
            update = family.provision_family_updates[self.osversion]
            self.assertEqual(
                ("a", "b", "c"),
                (provision.ks_meta, family.kernel_options, update.kernel_options_post),
            )

    def test_key_values(self):
        header = "csv_type,fqdn,key,key_value,deleted"
        self.assertEqual(
            [],
            self.import_rows(
                header,
                "keyvalue,%s,COMMENT,UTF 8 –,False" % self.system.fqdn,
                "keyvalue,%s,MEMORY,2048,False" % self.system.fqdn,
            ),
        )
        with session.begin():
            assert_has_key_with_value(self.system, "COMMENT", "UTF 8 –")
            assert_has_key_with_value(self.system, "MEMORY", 2048)
        self.assertEqual(
            [],
            self.import_rows(
                header,
                "keyvalue,%s,COMMENT,UTF 8 –,True" % self.system.fqdn,
                "keyvalue,%s,MEMORY,2048,True" % self.system.fqdn,
            ),
        )
        with session.begin():
            self.assertEqual([], self.system.key_values_string)
            self.assertEqual([], self.system.key_values_int)

    def test_pools_and_groups(self):
        with session.begin():
            pool = data_setup.create_system_pool()
            user = data_setup.create_user()
        fqdn, pool_name, user_name = self.system.fqdn, pool.name, user.user_name
        group_name = data_setup.unique_name("csvgroup%s")
        for deleted, expected in [("False", [True, True]), ("True", [False, False])]:
            self.assertEqual(
                [],
                self.import_rows(
                    "csv_type,fqdn,pool,deleted",
                    "system_pool,%s,%s,%s" % (fqdn, pool_name, deleted),
                ),
            )
            self.assertEqual(
                [],
                self.import_rows(
                    "csv_type,user,group,deleted",
                    "user_group,%s,%s,%s" % (user_name, group_name, deleted),
                ),
            )
            with session.begin():
                self.assertEqual(
                    expected,
                    [
                        pool in self.system.pools,
                        group_name in [group.group_name for group in user.groups],
                    ],
                )

    def test_keeps_good_rows_and_reports_bad_ones(self):
        errors = self.import_rows(
            "csv_type,fqdn,location",
            "system,%s,saved" % self.system.fqdn,
            "system,bad--fqdn,nowhere",
            "system,%s" % self.system.fqdn,
            "system,%s,here,extra" % self.system.fqdn,
            "nonsense,%s,here" % self.system.fqdn,
        )
        self.assertEqual(
            [
                "Error importing line 3: Invalid FQDN for system: bad--fqdn",
                "Missing fields on line 4: location",
                "Too many fields on line 5 (expecting 3)",
                "Error importing line 6: Invalid csv_type nonsense or missing required fields",
            ],
            errors,
        )
        with session.begin():
            self.assertEqual("saved", self.system.location)

    def test_malformed_file_changes_nothing(self):
        with session.begin():
            location = self.system.location
        (error,) = self.import_rows(
            "csv_type,fqdn,location",
            "system,%s,not saved" % self.system.fqdn,
            "system,%s,%s" % (self.system.fqdn, "x" * 200000),
        )
        self.assertIn("Error parsing CSV file: field larger than field limit", error)
        with session.begin():
            self.assertEqual(location, self.system.location)

    def test_empty_file(self):
        for rows in ([""], ["csv_type,fqdn"]):
            self.assertEqual(["Empty CSV file supplied"], self.import_rows(*rows))

    def test_rejects_other_content(self):
        self.assertEqual(415, self.post(b"{}", content_type="application/json").status_code)
        self.assertEqual(400, self.post(b"csv_type,fqdn\nsystem,\xff").status_code)

    def test_only_admins_can_import(self):
        data = ("csv_type,fqdn,location\nsystem,%s,moved" % self.system.fqdn).encode("utf8")
        with session.begin():
            owner = User.by_user_name(self.system.owner.user_name)
            owner.password = "owner"
        self.assertEqual(401, self.post(data, http=requests).status_code)
        http = requests.Session()
        login(http, user=owner.user_name, password="owner")
        self.assertEqual(403, self.post(data, http=http).status_code)
        with session.begin():
            session.expire_all()
            self.assertNotEqual("moved", self.system.location)
