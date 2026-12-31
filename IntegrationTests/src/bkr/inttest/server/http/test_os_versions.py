# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, patch_json, put_json
from bkr.server.model import Arch, OSMajor, OSMajorInstallOptions, OSVersion, session


class OSVersionsHTTPTestCase(DatabaseTestCase):
    def setUp(self):
        self.osmajor = data_setup.unique_name("ApiLinux%s")
        self.alias = data_setup.unique_name("al%s")
        with session.begin():
            tree = data_setup.create_distro_tree(osmajor=self.osmajor, osminor="3", arch="ppc64")
            osversion = tree.distro.osversion
            osversion.osmajor.alias = self.alias
            self.id = osversion.id
            osversion.arches = [tree.arch]
            self.user = data_setup.create_user(password="notadmin")
        self.version_url = "%sos-versions/%s" % (get_server_base(), self.id)
        self.major_url = "%sos-majors/%s" % (get_server_base(), self.osmajor)
        self.options_url = self.major_url + "/install-options"
        self.s = requests.Session()


class OSVersionsPermissionsTest(OSVersionsHTTPTestCase):
    def assert_denied(self, status_code):
        for response in [
            patch_json(self.version_url, session=self.s, data={"arches": []}),
            patch_json(self.major_url, session=self.s, data={"alias": None}),
            put_json(self.options_url, session=self.s, data={"entries": []}),
            self.s.get(self.options_url, headers={"Accept": "application/json"}),
        ]:
            self.assertEqual(status_code, response.status_code, response.url)

    def test_anonymous_is_denied(self):
        self.assert_denied(401)

    def test_non_admin_is_denied(self):
        login(self.s, user=self.user.user_name, password="notadmin")
        self.assert_denied(403)


class OSVersionsTest(OSVersionsHTTPTestCase):
    def search(self, query):
        response = self.s.get(get_server_base() + "os-versions", params={"q": query})
        response.raise_for_status()
        return response.json()["entries"]

    def test_lists_os_versions(self):
        with session.begin():
            data_setup.create_distro(osmajor=self.osmajor, osminor="1")
        entries = self.search("osmajor:%s" % self.osmajor)
        self.assertEqual(["1", "3"], [entry["osminor"] for entry in entries])
        self.assertEqual(
            {
                "id": self.id,
                "osmajor": self.osmajor,
                "alias": self.alias,
                "osminor": "3",
                "arches": ["ppc64"],
            },
            entries[1],
        )

    def test_filters_os_versions_by_alias(self):
        entries = self.search("alias:%s" % self.alias)
        self.assertEqual([self.id], [entry["id"] for entry in entries])

    # https://bugzilla.redhat.com/show_bug.cgi?id=972397
    def test_sorts_os_versions_by_alias(self):
        first, last = data_setup.unique_name("aaa%s"), data_setup.unique_name("zzz%s")
        prefix = data_setup.unique_name("Sorted%sLinux")
        with session.begin():
            data_setup.create_distro(osmajor=prefix + "1").osversion.osmajor.alias = last
            data_setup.create_distro(osmajor=prefix + "2").osversion.osmajor.alias = first
        for order, expected in [("asc", [first, last]), ("desc", [last, first])]:
            response = self.s.get(
                get_server_base() + "os-versions",
                params={"q": "osmajor:%s*" % prefix, "sort_by": "alias", "order": order},
            )
            response.raise_for_status()
            self.assertEqual(expected, [entry["alias"] for entry in response.json()["entries"]])

    def test_gets_one_os_version(self):
        response = self.s.get(self.version_url)
        response.raise_for_status()
        self.assertEqual(
            {
                "id": self.id,
                "osmajor": self.osmajor,
                "alias": self.alias,
                "osminor": "3",
                "arches": ["ppc64"],
            },
            response.json(),
        )

    def test_unknown_os_version_is_not_found(self):
        response = self.s.get(get_server_base() + "os-versions/99999999")
        self.assertEqual(404, response.status_code)

    def test_updates_arches(self):
        login(self.s)
        response = patch_json(
            self.version_url, session=self.s, data={"arches": ["x86_64", "ia64", "ia64"]}
        )
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(["ia64", "x86_64"], response.json()["arches"])
        with session.begin():
            session.expire_all()
            self.assertEqual(
                {"ia64", "x86_64"}, {arch.arch for arch in OSVersion.by_id(self.id).arches}
            )

    def test_removes_all_arches(self):
        login(self.s)
        for arches in ([], None):
            patch_json(
                self.version_url, session=self.s, data={"arches": ["ia64"]}
            ).raise_for_status()
            response = patch_json(self.version_url, session=self.s, data={"arches": arches})
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual([], self.s.get(self.version_url).json()["arches"])

    def test_rejects_invalid_arches(self):
        login(self.s)
        for arches in ("ia64", [1], ["nosucharch"]):
            response = patch_json(self.version_url, session=self.s, data={"arches": arches})
            self.assertEqual(400, response.status_code, arches)
        self.assertEqual(["ppc64"], self.s.get(self.version_url).json()["arches"])


class OSMajorsTest(OSVersionsHTTPTestCase):
    def test_gets_os_major(self):
        with session.begin():
            for arch in ("ppc64", "ia64"):
                data_setup.create_distro_tree(osmajor=self.osmajor, osminor="4", arch=arch)
        response = self.s.get(self.major_url)
        response.raise_for_status()
        self.assertEqual(
            {"osmajor": self.osmajor, "alias": self.alias, "arches": ["ia64", "ppc64"]},
            response.json(),
        )

    def test_unknown_os_major_is_not_found(self):
        response = self.s.get(get_server_base() + "os-majors/NoSuchLinux1")
        self.assertEqual(404, response.status_code)

    def test_updates_alias(self):
        login(self.s)
        response = patch_json(self.major_url, session=self.s, data={"alias": self.alias.upper()})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(self.alias.upper(), response.json()["alias"])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173362
    def test_clearing_alias_stores_null(self):
        login(self.s)
        for alias in (None, ""):
            with session.begin():
                OSMajor.by_name(self.osmajor).alias = self.alias
            response = patch_json(self.major_url, session=self.s, data={"alias": alias})
            self.assertEqual(200, response.status_code, response.text)
            with session.begin():
                session.expire_all()
                self.assertIsNone(OSMajor.by_name(self.osmajor).alias)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173362
    def test_cannot_save_duplicate_alias(self):
        other = data_setup.unique_name("OtherLinux%s")
        other_alias = data_setup.unique_name("ol%s")
        with session.begin():
            OSMajor.lazy_create(osmajor=other).alias = other_alias
        login(self.s)
        for alias in (other, other_alias):
            response = patch_json(self.major_url, session=self.s, data={"alias": alias})
            self.assertEqual(400, response.status_code)
            self.assertEqual(
                "Cannot save alias %s, it is already used by %s" % (alias, other),
                response.json()["detail"],
            )

    def test_rejects_unknown_field(self):
        login(self.s)
        response = patch_json(self.major_url, session=self.s, data={"osmajor": "Other1"})
        self.assertEqual(400, response.status_code)

    def test_rejects_invalid_alias(self):
        login(self.s)
        for alias in (1, "x" * 26):
            response = patch_json(self.major_url, session=self.s, data={"alias": alias})
            self.assertEqual(400, response.status_code, alias)


class OSMajorInstallOptionsTest(OSVersionsHTTPTestCase):
    def setUp(self):
        super().setUp()
        login(self.s)

    def put(self, entries):
        return put_json(self.options_url, session=self.s, data={"entries": entries})

    def test_no_install_options(self):
        response = self.s.get(self.options_url)
        response.raise_for_status()
        self.assertEqual({"entries": []}, response.json())

    def test_replaces_install_options(self):
        response = self.put(
            [
                {
                    "arch": None,
                    "ks_meta": "one",
                    "kernel_options": "two",
                    "kernel_options_post": "three",
                },
                {"arch": "ia64", "ks_meta": "four"},
            ]
        )
        self.assertEqual(200, response.status_code, response.text)
        entries = [
            {"arch": None, "ks_meta": "five", "kernel_options": "", "kernel_options_post": "three"},
            {"arch": "ppc64", "ks_meta": "", "kernel_options": "six", "kernel_options_post": ""},
        ]
        response = self.put(entries)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({"entries": entries}, response.json())
        self.assertEqual({"entries": entries}, self.s.get(self.options_url).json())
        with session.begin():
            osmajor = OSMajor.by_name(self.osmajor)
            self.assertEqual(
                2, OSMajorInstallOptions.query.filter_by(osmajor_id=osmajor.id).count()
            )
            self.assertEqual("five", osmajor.install_options_by_arch[None].ks_meta)

    def test_returns_install_options_of_arch_without_trees(self):
        with session.begin():
            osmajor = OSMajor.by_name(self.osmajor)
            arch = Arch.by_name("s390x")
            session.add(OSMajorInstallOptions(osmajor=osmajor, arch=arch, ks_meta="kept"))
        self.assertEqual(["ppc64"], self.s.get(self.major_url).json()["arches"])
        self.assertEqual(
            {
                "entries": [
                    {
                        "arch": "s390x",
                        "ks_meta": "kept",
                        "kernel_options": "",
                        "kernel_options_post": "",
                    }
                ]
            },
            self.s.get(self.options_url).json(),
        )

    def test_null_and_missing_install_options_are_the_same(self):
        expected = {
            "entries": [
                {"arch": None, "ks_meta": "one", "kernel_options": "", "kernel_options_post": ""}
            ]
        }
        for entry in ({"ks_meta": "one"}, {"arch": None, "ks_meta": "one", "kernel_options": None}):
            response = self.put([entry])
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual(expected, response.json())

    def test_rejects_invalid_install_options(self):
        self.put([{"arch": None, "ks_meta": "kept"}])
        for entries in (
            None,
            ["ia64"],
            [{"arch": "nosucharch"}],
            [{"arch": 1}],
            [{"arch": "ia64", "ks_meta": 1}],
            [{"arch": "ia64", "ks_meta": "x" * 1025}],
            [{"arch": "ia64"}, {"arch": "ia64"}],
        ):
            response = self.put(entries)
            self.assertEqual(400, response.status_code, entries)
        entries = self.s.get(self.options_url).json()["entries"]
        self.assertEqual(["kept"], [entry["ks_meta"] for entry in entries])
