# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.model import DistroTreeRepo


class YumConfigHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface which serves yum repo files.
    """

    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.other_lc = data_setup.create_labcontroller()
            self.distro_tree = data_setup.create_distro_tree(
                lab_controllers=[self.lc],
                urls=["nfs://lab.example.invalid:/tree/", "http://lab.example.invalid/tree/"],
            )
            self.distro_tree.repos[:] = [
                DistroTreeRepo(repo_id="Server", repo_type="variant", path="Server")
            ]

    def get_yum_config(self, path, **params):
        return requests.get(get_server_base() + "distrotrees/yum_config/%s" % path, params=params)

    def assert_server_repo(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(
            response.text,
            "[Server]\n"
            "name=Server\n"
            "baseurl=http://lab.example.invalid/tree/Server\n"
            "enabled=1\n"
            "gpgcheck=0\n",
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=811404
    def test_yum_config(self):
        self.assert_server_repo(
            self.get_yum_config("%s/anything.repo" % self.distro_tree.id, lab=self.lc.fqdn)
        )

    def test_filename_and_lab_are_optional(self):
        self.assert_server_repo(self.get_yum_config(self.distro_tree.id))

    def test_multiple_repos(self):
        with session.begin():
            self.distro_tree.repos.append(
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug")
            )
        response = self.get_yum_config(self.distro_tree.id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("[Server]\n", response.text)
        self.assertIn("[debug]\n", response.text)
        self.assertIn("baseurl=http://lab.example.invalid/debug\n", response.text)

    def test_no_repos(self):
        with session.begin():
            self.distro_tree.repos[:] = []
        response = self.get_yum_config(self.distro_tree.id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.text.startswith("# No repos for "), response.text)

    def test_unknown_distro_tree(self):
        self.assertEqual(self.get_yum_config("0/x.repo").status_code, 404)
        self.assertEqual(self.get_yum_config("asdf/x.repo").status_code, 404)

    def test_unknown_lab_controller(self):
        response = self.get_yum_config(self.distro_tree.id, lab="missing.example.invalid")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "No such lab controller missing.example.invalid"
        )

    def test_distro_tree_not_in_given_lab(self):
        response = self.get_yum_config(self.distro_tree.id, lab=self.other_lc.fqdn)
        self.assertEqual(response.status_code, 404)

    def test_distro_tree_not_in_any_lab(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
            distro_tree.lab_controller_assocs[:] = []
        self.assertEqual(self.get_yum_config(distro_tree.id).status_code, 404)


class DistroTreesHTTPTest(DatabaseTestCase):
    def setUp(self):
        self.prefix = data_setup.unique_name("httptree%s")
        with session.begin():
            data_setup.create_labcontroller()
            self.old = self.create_distro_tree(
                "A",
                "AOldLinux1",
                "1",
                datetime(2020, 1, 15),
                variant="Client",
                arch="i386",
                tags=["STABLE", "RELEASED"],
            )
            self.new = self.create_distro_tree(
                "B",
                "BNewLinux2",
                "2",
                datetime(2021, 1, 15),
                variant="Server",
                arch="x86_64",
                tags=["STABLE"],
            )

    def create_distro_tree(self, suffix, osmajor, osminor, date_created, variant, arch, tags):
        distro = data_setup.create_distro(
            name=self.prefix + suffix, osmajor=osmajor, osminor=osminor, tags=tags
        )
        return data_setup.create_distro_tree(
            distro=distro, variant=variant, arch=arch, date_created=date_created
        )

    def get(self, q="", **params):
        params["q"] = ("distro:%s* %s" % (self.prefix, q)).strip()
        response = requests.get(
            get_server_base() + "distrotrees", params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def get_ids(self, q="", **params):
        return [entry["id"] for entry in self.get(q, **params)["entries"]]

    def test_describes_distro_trees_newest_first(self):
        new, old = self.get()["entries"]
        self.assertEqual(
            {
                "id": self.old.id,
                "distro_id": self.old.distro.id,
                "distro": self.old.distro.name,
                "variant": "Client",
                "arch": "i386",
                "osmajor": "AOldLinux1",
                "osminor": "1",
                "created_at": "2020-01-15T00:00:00Z",
                "tags": ["RELEASED", "STABLE"],
            },
            old,
        )
        self.assertEqual(self.new.id, new["id"])

    def test_leaves_out_trees_which_are_not_in_any_lab(self):
        with session.begin():
            self.new.lab_controller_assocs[:] = []
        self.assertEqual([self.old.id], self.get_ids())

    def test_filters_by_every_field(self):
        for q in (
            "id:%s" % self.old.id,
            "distro:%s" % self.old.distro.name,
            "variant:Client",
            "arch:i386",
            "osmajor:AOldLinux1",
            "osminor:1",
            "created_at:2020-01-15",
            "created_at:[* TO 2020-12-31]",
            "tags:RELEASED",
            "RELEASED",
        ):
            self.assertEqual([self.old.id], self.get_ids(q), q)
        self.assertEqual([self.new.id], self.get_ids("-tags:RELEASED"))

    def test_plain_words_match_any_part_of_the_distro_name(self):
        text = self.old.distro.name[2:]
        self.assertEqual([self.old.id], self.get_ids(text))
        self.assertEqual([self.new.id], self.get_ids("-" + text))

    def test_negative_search_includes_trees_without_a_value(self):
        with session.begin():
            self.new.variant = None
        self.assertEqual([self.new.id], self.get_ids("-variant:Client"))

    def test_sorts_by_every_field(self):
        ids = [self.old.id, self.new.id]
        for name in ("id", "distro", "variant", "arch", "osmajor", "osminor", "created_at"):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order="desc"))

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result["count"])
        self.assertEqual([self.old.id], [entry["id"] for entry in result["entries"]])

    def test_rejects_invalid_query_parameters(self):
        for params in ({"sort_by": "tags"}, {"order": "up"}, {"page": 0}, {"color": "red"}):
            with self.subTest(params=params):
                response = requests.get(
                    get_server_base() + "distrotrees/",
                    params=params,
                    headers={"Accept": "application/json"},
                )
                self.assertEqual(400, response.status_code)

    def test_first_page_of_all_trees_has_the_newest_tree(self):
        with session.begin():
            self.new.date_created = datetime(2100, 1, 1)
        response = requests.get(
            get_server_base() + "distrotrees/",
            params={"page_size": 1},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual([self.new.id], [entry["id"] for entry in response.json()["entries"]])


class DistroTreeHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.other_lc = data_setup.create_labcontroller()
            self.distro = data_setup.create_distro(
                osmajor="TreeDetailLinux", osminor="3", tags=["STABLE"]
            )
            self.tree = data_setup.create_distro_tree(
                distro=self.distro,
                variant="Client",
                arch="x86_64",
                date_created=datetime(2020, 1, 15),
                lab_controllers=[self.lc],
                urls=["http://lab.example.invalid/tree/", "nfs://lab.example.invalid:/tree/"],
            )
            self.tree.ks_meta = "no_debug_repos"
            self.tree.repos[:] = [
                DistroTreeRepo(repo_id="Server", repo_type="variant", path="Server")
            ]
        self.url = get_server_base() + "distrotrees/%s" % self.tree.id
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"

    def get(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        return response.json()

    def get_locations(self):
        return [
            (location["lab_controller"], location["url"])
            for location in self.get()["lab_controllers"]
        ]

    def add_location(self, url, lab_controller=None):
        return post_json(
            self.url + "/lab-controllers/",
            session=self.s,
            data={"lab_controller": (lab_controller or self.lc).fqdn, "url": url},
        ).status_code

    def get_activity(self):
        with session.begin():
            session.refresh(self.tree)
            return [
                (
                    activity.service,
                    activity.action,
                    activity.field_name,
                    activity.old_value,
                    activity.new_value,
                )
                for activity in self.tree.activity
            ]

    def test_describes_a_distro_tree(self):
        self.assertEqual(
            {
                "id": self.tree.id,
                "distro_id": self.distro.id,
                "distro": self.distro.name,
                "variant": "Client",
                "arch": "x86_64",
                "osmajor": "TreeDetailLinux",
                "osminor": "3",
                "created_at": "2020-01-15T00:00:00Z",
                "tags": ["STABLE"],
                "can_edit": False,
                "ks_meta": "no_debug_repos",
                "kernel_options": None,
                "kernel_options_post": None,
                "lab_controllers": [
                    {"id": assoc.id, "lab_controller": self.lc.fqdn, "url": assoc.url}
                    for assoc in sorted(
                        self.tree.lab_controller_assocs, key=lambda assoc: assoc.url
                    )
                ],
                "repos": [{"repo_id": "Server", "type": "variant", "path": "Server"}],
                "images": [
                    {"type": "kernel", "kernel_type": "default", "path": "pxeboot/vmlinuz"},
                    {"type": "initrd", "kernel_type": "default", "path": "pxeboot/initrd"},
                ],
            },
            self.get(),
        )

    def test_leaves_out_removed_lab_controllers(self):
        with session.begin():
            self.lc.removed = utcnow()
        self.assertEqual([], self.get_locations())

    def test_unknown_distro_tree(self):
        requests_login(self.s)
        url = get_server_base() + "distrotrees/0"
        self.assertEqual(
            [404] * 5,
            [
                response.status_code
                for response in (
                    self.s.get(url),
                    self.s.get(url + "/executed-tasks/"),
                    patch_json(url, session=self.s, data={"ks_meta": "x"}),
                    post_json(
                        url + "/lab-controllers/",
                        session=self.s,
                        data={"lab_controller": self.lc.fqdn, "url": "http://x/"},
                    ),
                    self.s.delete(url + "/lab-controllers/1"),
                )
            ],
        )

    def test_updates_install_options(self):
        requests_login(self.s)
        response = patch_json(
            self.url,
            session=self.s,
            data={
                "ks_meta": "no_addon_repos",
                "kernel_options": "repo=qwerty",
                "kernel_options_post": "",
            },
        )
        response.raise_for_status()
        self.assertEqual("no_addon_repos", response.json()["ks_meta"])
        self.assertEqual("repo=qwerty", response.json()["kernel_options"])
        self.assertEqual(
            {
                ("HTTP", "Changed", "InstallOption:ks_meta", "no_debug_repos", "no_addon_repos"),
                ("HTTP", "Changed", "InstallOption:kernel_options", None, "repo=qwerty"),
            },
            set(self.get_activity()),
        )

    def test_rejects_invalid_install_options(self):
        requests_login(self.s)
        for data in ({"ks_meta": 1}, {"ks_meta": "x", "variant": "Server"}):
            with self.subTest(data=data):
                response = patch_json(self.url, session=self.s, data=data)
                self.assertEqual(400, response.status_code)
        self.assertEqual("no_debug_repos", self.get()["ks_meta"])

    def test_keeps_install_options_which_are_not_sent(self):
        requests_login(self.s)
        response = patch_json(self.url, session=self.s, data={"kernel_options": "quiet"})
        response.raise_for_status()
        self.assertEqual("no_debug_repos", response.json()["ks_meta"])
        self.assertEqual("quiet", response.json()["kernel_options"])
        self.assertIsNone(response.json()["kernel_options_post"])

    def test_null_removes_an_install_option(self):
        requests_login(self.s)
        response = patch_json(self.url, session=self.s, data={"ks_meta": None})
        response.raise_for_status()
        self.assertIsNone(response.json()["ks_meta"])
        self.assertEqual(
            [("HTTP", "Changed", "InstallOption:ks_meta", "no_debug_repos", None)],
            self.get_activity(),
        )

    def test_rejects_a_body_which_is_not_json(self):
        requests_login(self.s)
        for method, url in (
            ("PATCH", self.url),
            ("POST", self.url + "/lab-controllers/"),
        ):
            with self.subTest(method=method):
                response = self.s.request(method, url, data={"ks_meta": "x"})
                self.assertEqual(415, response.status_code)

    def test_rejects_a_location_with_a_missing_field(self):
        requests_login(self.s)
        for data in (
            {"url": "http://x/"},
            {"lab_controller": self.lc.fqdn},
            {"lab_controller": None, "url": "http://x/"},
            {"lab_controller": self.lc.fqdn, "url": "   "},
        ):
            with self.subTest(data=data):
                response = post_json(self.url + "/lab-controllers/", session=self.s, data=data)
                self.assertEqual(400, response.status_code)
        self.assertEqual([], self.get_activity())

    def test_does_not_remove_a_location_of_another_tree(self):
        with session.begin():
            other_tree = data_setup.create_distro_tree(lab_controllers=[self.lc])
            location_id = other_tree.lab_controller_assocs[0].id
        requests_login(self.s)
        response = self.s.delete(self.url + "/lab-controllers/%s" % location_id)
        self.assertEqual(404, response.status_code)
        with session.begin():
            session.refresh(other_tree)
            self.assertIn(location_id, [assoc.id for assoc in other_tree.lab_controller_assocs])

    def test_adds_a_location(self):
        requests_login(self.s)
        self.assertEqual(204, self.add_location(" http://new.example.invalid/tree ", self.other_lc))
        self.assertIn(
            (self.other_lc.fqdn, "http://new.example.invalid/tree/"), self.get_locations()
        )
        self.assertEqual(
            [
                (
                    "HTTP",
                    "Added",
                    "lab_controller_assocs",
                    None,
                    "%s http://new.example.invalid/tree/" % self.other_lc.fqdn,
                )
            ],
            self.get_activity(),
        )

    def test_replaces_the_location_with_the_same_scheme(self):
        requests_login(self.s)
        self.assertEqual(204, self.add_location("http://new.example.invalid/tree/"))
        self.assertEqual(
            [
                (self.lc.fqdn, "http://new.example.invalid/tree/"),
                (self.lc.fqdn, "nfs://lab.example.invalid:/tree/"),
            ],
            self.get_locations(),
        )

    def test_rejects_an_invalid_location(self):
        requests_login(self.s)
        for location in ("", "lab.example.invalid/tree/", "http://x/" + "x" * 255):
            self.assertEqual(400, self.add_location(location), location)
        response = post_json(
            self.url + "/lab-controllers/",
            session=self.s,
            data={"lab_controller": "nonexistent.invalid", "url": "http://x/"},
        )
        self.assertEqual(400, response.status_code)

    def test_removes_a_location(self):
        requests_login(self.s)
        location = self.get()["lab_controllers"][0]
        url = self.url + "/lab-controllers/%s" % location["id"]
        self.assertEqual(204, self.s.delete(url).status_code)
        self.assertEqual([(self.lc.fqdn, "nfs://lab.example.invalid:/tree/")], self.get_locations())
        self.assertEqual(
            [
                (
                    "HTTP",
                    "Removed",
                    "lab_controller_assocs",
                    "%s http://lab.example.invalid/tree/" % self.lc.fqdn,
                    None,
                )
            ],
            self.get_activity(),
        )
        self.assertEqual(404, self.s.delete(url).status_code)

    def test_only_admins_can_change_a_distro_tree(self):
        with session.begin():
            assoc_id = self.tree.lab_controller_assocs[0].id

        def statuses():
            return [
                patch_json(self.url, session=self.s, data={"ks_meta": "x"}).status_code,
                self.add_location("http://x/"),
                self.s.delete(self.url + "/lab-controllers/%s" % assoc_id).status_code,
            ]

        self.assertEqual([401] * 3, statuses())
        with session.begin():
            user = data_setup.create_user(password="password")
        requests_login(self.s, user, "password")
        self.assertEqual([403] * 3, statuses())
        self.assertIs(self.get()["can_edit"], False)
        requests_login(self.s)
        self.assertIs(self.get()["can_edit"], True)
        self.assertEqual([], self.get_activity())

    def test_lists_executed_tasks(self):
        with session.begin():
            other_tree = data_setup.create_distro_tree(distro=self.distro, variant="Server")
            recipes = [
                data_setup.create_recipe(distro_tree=tree) for tree in (self.tree, other_tree)
            ]
            for recipe in recipes:
                data_setup.create_job_for_recipes([recipe])
                data_setup.mark_recipe_complete(recipe, lab_controller=self.lc)
        response = self.s.get(self.url + "/executed-tasks/")
        response.raise_for_status()
        self.assertEqual(
            [task.id for task in reversed(recipes[0].tasks)],
            [entry["id"] for entry in response.json()["entries"]],
        )
