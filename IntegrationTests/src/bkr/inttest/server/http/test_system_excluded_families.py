# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import put_json
from bkr.server.database import session
from bkr.server.model import Arch, ExcludeOSMajor, ExcludeOSVersion

FAMILY = {"arch": "i386", "osmajor": "ExcludedLinux1", "osminor": None}
VERSION = {"arch": "i386", "osmajor": "ExcludedLinux2", "osminor": "3"}


class SystemExcludedFamiliesHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.system = data_setup.create_system(owner=self.owner, arch="i386")
            family, version = [
                data_setup.create_distro_tree(osmajor=osmajor, osminor="3").distro.osversion
                for osmajor in ("ExcludedLinux1", "ExcludedLinux2")
            ]
            i386 = Arch.by_name("i386")
            self.system.excluded_osmajor.append(ExcludeOSMajor(osmajor=family.osmajor, arch=i386))
            self.system.excluded_osversion.append(ExcludeOSVersion(osversion=version, arch=i386))
        self.url = get_server_base() + "systems/%s/excluded-families" % self.system.fqdn
        self.s = requests.Session()

    def login(self):
        requests_login(self.s, user=self.owner.user_name, password="owner")

    def get(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        return response.json()["entries"]

    def put(self, entries):
        return put_json(self.url, session=self.s, data={"entries": entries})

    def get_activity(self):
        with session.begin():
            session.refresh(self.system)
            return {
                (entry.service, entry.action, entry.field_name, entry.old_value, entry.new_value)
                for entry in self.system.activity
            }

    def test_lists_families_and_versions(self):
        self.assertEqual([FAMILY, VERSION], self.get())

    def test_replaces_the_list_and_records_only_changes(self):
        self.login()
        added = {"arch": "i386", "osmajor": "ExcludedLinux1", "osminor": "3"}
        response = self.put([VERSION, added, added])
        self.assertEqual(200, response.status_code)
        self.assertEqual([added, VERSION], response.json()["entries"])
        self.assertEqual([added, VERSION], self.get())
        self.assertEqual(
            {
                ("HTTP", "Added", "Excluded_families", "", "ExcludedLinux1.3/i386"),
                ("HTTP", "Removed", "Excluded_families", "ExcludedLinux1/i386", ""),
            },
            self.get_activity(),
        )

    def test_empty_list_removes_all(self):
        self.login()
        self.assertEqual([], self.put([]).json()["entries"])
        self.assertEqual([], self.get())
        self.assertEqual([FAMILY], self.put([FAMILY]).json()["entries"])

    def test_keeps_exclusions_of_arches_the_system_does_not_have(self):
        with session.begin():
            i386 = self.system.arch.pop()
            self.system.arch.append(Arch.by_name("x86_64"))
        self.login()
        self.assertEqual([], self.get())
        self.assertEqual([], self.put([]).json()["entries"])
        with session.begin():
            self.system.arch.append(i386)
        self.assertEqual([FAMILY, VERSION], self.get())

    def test_rejects_bad_entries(self):
        self.login()
        for bad in (
            "x",
            {},
            dict(FAMILY, arch="s390x"),
            dict(FAMILY, osmajor="NotExist1"),
            dict(FAMILY, osminor="99"),
            dict(FAMILY, osminor=3),
            dict(FAMILY, arch=None),
        ):
            response = self.put([dict(FAMILY, osminor="3"), bad])
            self.assertEqual(400, response.status_code, bad)
        for data in ({"arch": "i386"}, {"entries": None}, {"entries": {}}):
            self.assertEqual(400, put_json(self.url, session=self.s, data=data).status_code)
        self.assertEqual([FAMILY, VERSION], self.get())
        self.assertEqual(set(), self.get_activity())

    def test_only_editors_can_change(self):
        self.assertEqual(401, self.put([]).status_code)
        with session.begin():
            user = data_setup.create_user(password="password")
        requests_login(self.s, user, "password")
        self.assertEqual(403, self.put([]).status_code)
        self.assertEqual([FAMILY, VERSION], self.get())

    def test_missing_osminor_means_the_whole_family(self):
        self.login()
        response = self.put([{"arch": "i386", "osmajor": "ExcludedLinux2"}])
        self.assertEqual(200, response.status_code)
        self.assertEqual([dict(VERSION, osminor=None)], response.json()["entries"])

    def test_unknown_system(self):
        self.login()
        url = get_server_base() + "systems/notexist.invalid/excluded-families"
        self.assertEqual(404, self.s.get(url).status_code)
        self.assertEqual(404, put_json(url, session=self.s, data={"entries": []}).status_code)

    def test_rejects_a_body_which_is_not_json(self):
        self.login()
        self.assertEqual(415, self.s.put(self.url, data={"entries": "x"}).status_code)

    def test_rejects_unknown_fields(self):
        self.login()
        self.assertEqual(400, self.put([dict(FAMILY, color="red")]).status_code)
